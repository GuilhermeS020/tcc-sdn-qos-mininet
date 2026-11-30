# Avaliação Comparativa de QoS: SDN (Ryu/OpenFlow 1.3) vs. Redes Legadas (STP IEEE 802.1D)

Repositório oficial dos scripts de emulação, controlador SDN, automação experimental e análise estatística desenvolvidos para o Trabalho de Conclusão de Curso (TCC) em Sistemas de Informação — ICEI / PUC Minas (Campus Contagem).

## Ambiente Experimental
- **Virtualização:** Oracle VirtualBox 7.0 (4 vCPUs, 8 GB RAM)
- **Sistema Operacional:** Ubuntu 22.04 LTS (64 bits, Kernel 5.15)
- **Emulador de Rede:** Mininet v2.3.0 (`TCLink` / HTB em 100 Mbps)
- **Switches Virtuais:** Open vSwitch v2.17.9
- **Controlador SDN:** Ryu v4.34 + NetworkX v2.8 (Python 3.10.12)
- **Geração e Medição de Tráfego:** `iperf3` v3.9 e `iputils-ping`

## Cenários Implementados
1. `legacy_s1`: Rede legada L2 com STP (IEEE 802.1D), ponte raiz em **S1** (`stp-priority=4096`), bloqueando o enlace **S3–S4** (caminho ativo de 4 comutadores: `H1 -> S3 -> S1 -> S2 -> S4 -> H2`).
2. `legacy_s3`: Cenário de controle L2 com STP (IEEE 802.1D), ponte raiz em **S3** (`stp-priority=4096`), mantendo **S3–S4** em `FORWARDING` e bloqueando **S2–S4** (caminho ativo de 2 comutadores: `H1 -> S3 -> S4 -> H2`).
3. `sdn`: Rede SDN com OpenFlow 1.3 e controlador Ryu (`ryu_shortest_path.py`), calculando o caminho mínimo via algoritmo de Dijkstra (`H1 -> S3 -> S4 -> H2`) com árvore geradora lógica exclusiva para quadros de difusão (ARP/broadcast).

## Instalação das Dependências (Ubuntu 22.04)
```bash
sudo apt update
sudo apt install -y mininet openvswitch-switch iperf3 iputils-ping python3-pip
pip3 install -r requirements.txt
