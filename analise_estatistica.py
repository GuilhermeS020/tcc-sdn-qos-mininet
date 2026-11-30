#!/usr/bin/env python3
"""
Análise estatística do TCC (SDN vs. STP raiz S1 e Controle STP raiz S3):
  - Triagem IQR [Q1 - 1.5*IQR, Q3 + 1.5*IQR]
  - Análise de sensibilidade nos dados brutos (sem remoção de outliers)
  - Teste U de Mann-Whitney bicaudal (U_SDN)
  - Correção de Bonferroni (m = 12 ou m = 24 comparações)
  - Diferença mediana de Hodges-Lehmann (Delta_HL) com IC 95%
  - Tamanho de efeito via correlação posto-bisserial (r_rb)
"""

import argparse
import numpy as np
import pandas as pd
from scipy import stats


METRICAS = [
    ("throughput_mbps", "Throughput (Mbps)"),
    ("perda_pct", "Perda de Pacotes (%)"),
    ("latencia_ms", "Latencia (ms)"),
    ("jitter_ms", "Jitter (ms)"),
]


def filtrar_iqr(arr: np.ndarray):
    q1, q3 = np.percentile(arr, [25, 75])
    iqr = q3 - q1
    mask = (arr >= q1 - 1.5 * iqr) & (arr <= q3 + 1.5 * iqr)
    limpo = arr[mask]
    return limpo, int(len(arr) - len(limpo))


def hodges_lehmann_ic95(x_sdn: np.ndarray, y_ref: np.ndarray, alpha: float = 0.05):
    """Diferença mediana (SDN - Referência) e IC 95% pelo método de Hodges-Lehmann."""
    diffs = np.sort(np.subtract.outer(x_sdn, y_ref).flatten())
    hl = float(np.median(diffs))
    n1, n2 = len(x_sdn), len(y_ref)
    mu = n1 * n2 / 2.0
    sigma = np.sqrt(n1 * n2 * (n1 + n2 + 1) / 12.0)
    z = stats.norm.ppf(1.0 - alpha / 2.0)
    k = max(0, int(np.round(mu - z * sigma)) - 1)
    return hl, float(diffs[k]), float(diffs[len(diffs) - 1 - k])


def comparar_par(df_ref: pd.DataFrame, df_sdn: pd.DataFrame, rotulo: str, alpha_bonf: float):
    print(f"\n==================== {rotulo} (alpha_Bonf = {alpha_bonf:.4f}) ====================")
    cargas = sorted(df_sdn["carga_pct"].unique())

    for col, nome in METRICAS:
        for carga in cargas:
            ref_raw = df_ref.loc[df_ref["carga_pct"] == carga, col].dropna().to_numpy()
            sdn_raw = df_sdn.loc[df_sdn["carga_pct"] == carga, col].dropna().to_numpy()

            ref_c, out_ref = filtrar_iqr(ref_raw)
            sdn_c, out_sdn = filtrar_iqr(sdn_raw)

            u_c, p_c = stats.mannwhitneyu(sdn_c, ref_c, alternative="two-sided")
            n_sdn, n_ref = len(sdn_c), len(ref_c)
            r_rb = 2.0 * (u_c / (n_sdn * n_ref)) - 1.0
            hl, ic_l, ic_h = hodges_lehmann_ic95(sdn_c, ref_c)

            # Análise de sensibilidade (bruto, sem IQR)
            u_raw, p_raw = stats.mannwhitneyu(sdn_raw, ref_raw, alternative="two-sided")

            iqr_ref = np.subtract(*np.percentile(ref_c, [75, 25]))
            iqr_sdn = np.subtract(*np.percentile(sdn_c, [75, 25]))
            sig = "**" if p_c < alpha_bonf else "ns"

            print(
                f"{nome:22s} | {carga:3d}% | n={n_ref}/{n_sdn} (out={out_ref}/{out_sdn}) | "
                f"Ref={np.mean(ref_c):.2f}±{np.std(ref_c, ddof=1):.2f} (Md={np.median(ref_c):.2f}[{iqr_ref:.2f}]) | "
                f"SDN={np.mean(sdn_c):.2f}±{np.std(sdn_c, ddof=1):.2f} (Md={np.median(sdn_c):.2f}[{iqr_sdn:.2f}]) | "
                f"U={u_c:.1f} | dHL={hl:+.2f} [{ic_l:+.2f}; {ic_h:+.2f}] | r_rb={r_rb:+.3f} | "
                f"p={p_c:.4e} ({sig}) | p_bruto={p_raw:.4e}"
            )


def main():
    parser = argparse.ArgumentParser(description="Análise estatística dos resultados do TCC")
    parser.add_argument("--sdn", required=True, help="CSV do cenário SDN")
    parser.add_argument("--legado", help="CSV do cenário Legado (STP raiz S1)")
    parser.add_argument("--controle", help="CSV do cenário de Controle (STP raiz S3)")
    args = parser.parse_args()

    df_sdn = pd.read_csv(args.sdn)
    comparacoes = []
    if args.legado:
        comparacoes.append((pd.read_csv(args.legado), "SDN vs. STP (Raiz S1 - S3-S4 bloqueado)"))
    if args.controle:
        comparacoes.append((pd.read_csv(args.controle), "SDN vs. STP Controle (Raiz S3 - S3-S4 ativo)"))

    n_cargas = df_sdn["carga_pct"].nunique()
    m_total = len(comparacoes) * len(METRICAS) * n_cargas
    alpha_bonf = 0.05 / m_total

    for df_ref, rotulo in comparacoes:
        comparar_par(df_ref, df_sdn, rotulo, alpha_bonf)


if __name__ == "__main__":
    main()
