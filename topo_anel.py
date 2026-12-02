#!/usr/bin/env python3
"""
Topologia em anel (4 switches, 2 hosts, enlaces de 100 Mbps) no Mininet.
Suporta os cenários:
  - legacy_s1 : STP IEEE 802.1D com S1 como Root Bridge (bloqueia S3-S4, 4 switches no caminho)
  - legacy_s3 : STP IEEE 802.1D com S3 como Root Bridge (controle: S3-S4 ativo, 2 switches no caminho)
  - sdn       : OpenFlow 1.3 sob controle do Ryu (caminho mínimo S3-S4, 2 switches no caminho)
"""

from mininet.net import Mininet
from mininet.node import OVSKernelSwitch, RemoteController
from mininet.link import Link
from mininet.log import setLogLevel, info
from mininet.cli import CLI
import argparse


def criar_rede(cenario: str = "legacy_s1", bw_mbps: int = 100) -> Mininet:
    """Instancia a topologia em anel conforme o cenário escolhido."""
    if cenario == "sdn":
        net = Mininet(
            controller=None,
            switch=OVSKernelSwitch,
            link=Link,
            autoSetMacs=False,
        )
        net.addController("c0", controller=RemoteController, ip="127.0.0.1", port=6653)
        switch_kwargs = {"protocols": "OpenFlow13", "failMode": "secure"}
    else:
        net = Mininet(
            controller=None,
            switch=OVSKernelSwitch,
            link=Link,
            autoSetMacs=False,
        )
        switch_kwargs = {"failMode": "standalone"}

    # Comutadores com DPIDs fixos para determinismo nas eleições STP e descoberta LLDP
    s1 = net.addSwitch("s1", dpid="0000000000000001", **switch_kwargs)
    s2 = net.addSwitch("s2", dpid="0000000000000002", **switch_kwargs)
    s3 = net.addSwitch("s3", dpid="0000000000000003", **switch_kwargs)
    s4 = net.addSwitch("s4", dpid="0000000000000004", **switch_kwargs)

    # Hosts de borda vinculados a S3 e S4
    h1 = net.addHost("h1", ip="10.0.0.1/24", mac="00:00:00:00:00:01")
    h2 = net.addHost("h2", ip="10.0.0.2/24", mac="00:00:00:00:00:02")

    # Enlaces de dados em anel (100 Mbps)
    link_opts = {}
    net.addLink(s1, s2, **link_opts)
    net.addLink(s1, s3, **link_opts)
    net.addLink(s2, s4, **link_opts)
    net.addLink(s3, s4, **link_opts)

    # Enlaces de acesso dos hosts (100 Mbps)
    net.addLink(h1, s3, **link_opts)
    net.addLink(h2, s4, **link_opts)

    net.build()
    net.start()

    # Aplica limitacao HTB calibrada (r2q=100, burst=64k, fila=100 pacotes)
    for node in list(net.hosts) + list(net.switches):
        for intf in node.intfList():
            if intf.name != "lo":
                node.cmd(f"tc qdisc replace dev {intf.name} root handle 1: htb default 1 r2q 100")
                node.cmd(f"tc class add dev {intf.name} parent 1: classid 1:1 htb rate {bw_mbps}mbit ceil {bw_mbps}mbit burst 64k cburst 64k")
                node.cmd(f"tc qdisc add dev {intf.name} parent 1:1 handle 10: pfifo limit 100")

    if cenario in ("legacy_s1", "legacy_s3"):
        configurar_stp(net, raiz="s1" if cenario == "legacy_s1" else "s3")

    return net


def configurar_stp(net: Mininet, raiz: str = "s1") -> None:
    """Ativa IEEE 802.1D STP no Open vSwitch e define explicitamente a Root Bridge."""
    for sw in net.switches:
        prioridade = 4096 if sw.name == raiz else 32768
        sw.cmd(f"ovs-vsctl set bridge {sw.name} stp_enable=true")
        sw.cmd(f"ovs-vsctl set bridge {sw.name} other_config:stp-priority={prioridade}")
        # Custo uniforme de 19 (padrão IEEE 802.1D para enlaces de 100 Mbps)
        sw.cmd(f"ovs-vsctl set bridge {sw.name} other_config:stp-forward-delay=15")
    info(f"*** STP ativado com Root Bridge configurada em {raiz} (prioridade 4096)\n")


if __name__ == "__main__":
    setLogLevel("info")
    parser = argparse.ArgumentParser(description="Topologia em anel Mininet (TCC SDN vs. STP)")
    parser.add_argument(
        "--scenario",
        choices=["legacy_s1", "legacy_s3", "sdn"],
        default="legacy_s1",
        help="Cenário de rede a instanciar",
    )
    args = parser.parse_args()

    rede = criar_rede(cenario=args.scenario)
    CLI(rede)
    rede.stop()
