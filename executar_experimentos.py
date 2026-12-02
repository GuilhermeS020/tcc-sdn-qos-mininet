#!/usr/bin/env python3
"""
Executor automatizado das baterias experimentais (Mininet + iperf3 + ICMP ping).
Gera:
  - dados/resultados_<cenario>.csv (uma linha por rodada concluída)
  - logs_verificacao/<cenario>_load<carga>_run<r>.txt (prova do estado STP/OpenFlow)
"""

import argparse
import csv
import json
import os
import re
import subprocess
import time
import numpy as np
from mininet.log import setLogLevel, info
from topo_anel import criar_rede


def limpar_mininet():
    subprocess.run(["mn", "-c"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["pkill", "-9", "-f", "iperf3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def iniciar_ryu():
    proc = subprocess.Popen(
        ["ryu-manager", "--observe-links", "ryu_shortest_path.py"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(3)
    return proc


def encerrar_ryu(proc):
    if proc is not None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def verificar_e_registrar_estado(net, cenario: str, carga: int, rodada: int) -> None:
    """Registra o estado das portas STP ou tabelas de fluxo OpenFlow antes da carga."""
    os.makedirs("logs_verificacao", exist_ok=True)
    log_path = os.path.join("logs_verificacao", f"{cenario}_load{carga}_run{rodada:02d}.txt")

    linhas = [f"Cenario: {cenario} | Carga: {carga}% | Rodada: {rodada}\n"]
    if cenario in ("legacy_s1", "legacy_s3"):
        for sw in net.switches:
            out = sw.cmd(f"ovs-appctl stp/show {sw.name}")
            linhas.append(f"=== {sw.name} (ovs-appctl stp/show) ===\n{out}\n")
    else:
        # Dispara um ping inicial para popular regras proativas entre H1 e H2
        h1 = net.get("h1")
        h1.cmd("ping -c 2 -W 1 10.0.0.2")
        for sw in net.switches:
            out = sw.cmd(f"ovs-ofctl -O OpenFlow13 dump-flows {sw.name}")
            linhas.append(f"=== {sw.name} (ovs-ofctl dump-flows) ===\n{out}\n")

    with open(log_path, "w", encoding="utf-8") as f:
        f.writelines(linhas)


def parse_ping_rtts(ping_output: str):
    """Extrai todos os RTTs individuais (em ms) sem remoção interna de caudas."""
    valores = [float(x) for x in re.findall(r"time=([0-9.]+)\s*ms", ping_output)]
    if len(valores) < 2:
        return np.nan, np.nan, len(valores)
    arr = np.array(valores, dtype=float)
    latencia_media = float(np.mean(arr))
    jitter_dp = float(np.std(arr, ddof=1))  # Desvio padrão amostral do RTT
    return latencia_media, jitter_dp, len(valores)


def executar_rodada(cenario: str, carga: int, rodada: int, duracao: int, warmup: int):
    limpar_mininet()
    ryu_proc = iniciar_ryu() if cenario == "sdn" else None
    net = None

    try:
        net = criar_rede(cenario=cenario, bw_mbps=100)
        h1, h2 = net.get("h1"), net.get("h2")

        # Fase (b): warm-up de 35s (> 30s do forward delay IEEE 802.1D)
        time.sleep(warmup)

        # Verificação programática ativa e confirmação de conectividade
        verificar_e_registrar_estado(net, cenario, carga, rodada)
        h1.cmd("ping -c 2 -W 1 10.0.0.2")

        # Inicia servidor iperf3 no host destino H2
        srv = h2.popen("iperf3 -s", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)

        # Bateria 1: TCP unicast + ICMP concorrente (0,2s => 300 amostras em 60s)
        n_pings = max(5, int(duracao / 0.2))
        ping_proc = h1.popen(
            f"ping -i 0.2 -c {n_pings} 10.0.0.2",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Em 90-100%, TCP roda sem teto (-b) para saturar naturalmente o enlace de 100 Mbps
        tcp_cmd = (
            f"iperf3 -c 10.0.0.2 -t {duracao} -J"
            if carga >= 90
            else f"iperf3 -c 10.0.0.2 -b {carga}M -l 16K -t {duracao} -J"
        )
        tcp_raw = h1.cmd(tcp_cmd)
        ping_out, _ = ping_proc.communicate(timeout=duracao + 15)

        tcp_json = json.loads(tcp_raw)
        throughput_mbps = tcp_json["end"]["sum_received"]["bits_per_second"] / 1e6
        latencia_ms, jitter_ms, qtd_pings = parse_ping_rtts(ping_out)

        time.sleep(2)

        # Bateria 2 (isolada): UDP na taxa alvo para aferição da perda de pacotes
        udp_bw = 100 if carga >= 90 else carga
        udp_raw = h1.cmd(f"iperf3 -c 10.0.0.2 -u -b {udp_bw}M -t {duracao} -J")
        udp_json = json.loads(udp_raw)
        perda_pct = float(udp_json["end"]["sum"]["lost_percent"])

        srv.terminate()

        return {
            "cenario": cenario,
            "carga_pct": carga,
            "rodada": rodada,
            "throughput_mbps": round(throughput_mbps, 4),
            "perda_pct": round(perda_pct, 4),
            "latencia_ms": round(latencia_ms, 4),
            "jitter_ms": round(jitter_ms, 4),
            "amostras_icmp": qtd_pings,
        }
    finally:
        if net is not None:
            net.stop()
        encerrar_ryu(ryu_proc)
        limpar_mininet()


def main():
    setLogLevel("warning")
    parser = argparse.ArgumentParser(description="Execução experimental TCC SDN vs. STP")
    parser.add_argument("--scenario", choices=["legacy_s1", "legacy_s3", "sdn"], required=True)
    parser.add_argument("--runs", type=int, default=30, help="Repetições independentes por carga")
    parser.add_argument("--duration", type=int, default=60, help="Duração de cada bateria em segundos")
    parser.add_argument("--warmup", type=int, default=35, help="Tempo de warm-up em segundos")
    parser.add_argument("--loads", type=int, nargs="+", default=[30, 60, 100], help="Níveis de carga (%)")
    args = parser.parse_args()

    os.makedirs("dados", exist_ok=True)
    csv_path = os.path.join("dados", f"resultados_{args.scenario}.csv")
    campos = [
        "cenario",
        "carga_pct",
        "rodada",
        "throughput_mbps",
        "perda_pct",
        "latencia_ms",
        "jitter_ms",
        "amostras_icmp",
    ]
    escrever_cabecalho = not os.path.exists(csv_path)

    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=campos)
        if escrever_cabecalho:
            writer.writeheader()

        for carga in args.loads:
            for r in range(1, args.runs + 1):
                print(f"[{args.scenario}] Carga {carga}% | Rodada {r}/{args.runs}...", flush=True)
                res = executar_rodada(args.scenario, carga, r, args.duration, args.warmup)
                writer.writerow(res)
                f.flush()
                print(
                    f"   -> Thr={res['throughput_mbps']:.2f} Mbps | "
                    f"Perda={res['perda_pct']:.2f}% | "
                    f"Lat={res['latencia_ms']:.2f} ms | "
                    f"Jit={res['jitter_ms']:.2f} ms (ICMP={res['amostras_icmp']})",
                    flush=True,
                )

    print(f"Concluído! Resultados salvos em: {csv_path}")


if __name__ == "__main__":
    main()
