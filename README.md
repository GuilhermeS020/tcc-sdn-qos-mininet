# Avaliação Comparativa de QoS: SDN (Ryu/OpenFlow 1.3) vs. Redes Legadas (STP IEEE 802.1D)

Repositório oficial dos scripts de emulação, controlador SDN, automação experimental, dados brutos, logs de auditoria e análise estatística desenvolvidos para o Trabalho de Conclusão de Curso (TCC) em Sistemas de Informação — ICEI / PUC Minas (Campus Contagem).

**Autor:** Guilherme Souto Borges da Costa  
**Orientação:** Profa. Maria Inês Lage de Paula

---

## Ambiente Experimental

As especificações abaixo espelham integralmente o **Quadro 1** do artigo e o ambiente calibrado utilizado na coleta oficial:

| Componente / Categoria | Especificação / Ferramenta |
| :--- | :--- |
| **Hardware e Virtualização** | Oracle VirtualBox 7.2 (2 vCPUs, 8 GB RAM, HPET habilitado) sobre CPU física Intel Core i5-7400 (3,0 GHz, 4 núcleos; Hyper-V desativado) |
| **Sistema Operacional** | Linux Ubuntu 22.04 LTS (Kernel 6.8.0-149-generic, 64 bits) |
| **Emulador e Switches Virtuais** | Mininet v2.3.0 (`tc`/HTB 100 Mbps, `r2q=100`, `burst=64k`, `pfifo` 100 pkt) e Open vSwitch v2.17.9 |
| **Controlador e Protocolos** | Ryu v4.34 (`networkx`, Python 3.10.12), OpenFlow 1.3 e STP 802.1D |
| **Geradores e Medidores** | iperf3 v3.9 (`-l 16K` nos regimes limitados de 30% e 60%) e ping (`iputils-ping`) |

### Calibração de Temporização e Controle de Banda
Durante a fase piloto, identificou-se que o temporizador padrão do VirtualBox sob Windows apresentava atraso médio de `12,25 ms` (pico de `160,72 ms`), degradando o `TCLink`/HTB padrão do Mininet. Com o **Hyper-V desativado** no hospedeiro e o **HPET habilitado** na VM (`VBoxManage modifyvm ... --hpet on`), a resolução do temporizador de 1 ms caiu para **`1,71 ms`** (`max=2,90 ms`), permitindo que o `tc`/HTB calibrado (`r2q=100`, `burst=64k`, `pfifo limit 100`) atingisse o teto físico esperado de **`~95,59 Mbps`** úteis em enlaces Ethernet de 100 Mbps sem avisos de *quantum*.

---

## Cenários Avaliados e Estrutura do Repositório

Todos os cenários operam sobre uma topologia em anel de 4 switches (`S1`, `S2`, `S3`, `S4`) e 2 hosts (`H1` em `S3`; `H2` em `S4`) com enlaces de 100 Mbps, submetidos a cargas de **30%**, **60%** e **100%** em **30 repetições independentes de 60 s** por carga (**270 rodadas oficiais** e **81.000 sondagens ICMP**):

1. **`legacy_s1` (STP Raiz em S1):** switches em modo *standalone* L2 executando IEEE 802.1D STP com `S1` como *Root Bridge*, bloqueando a porta `s4-eth2` (enlace `S3–S4`) e forçando percurso de 4 switches (`S3 → S1 → S2 → S4`).
2. **`legacy_s3` (Controle STP Raiz em S3):** mesma pilha STP, com prioridade ajustada para eleger `S3` como *Root Bridge*, deslocando o bloqueio para `s2-eth1` e mantendo o enlace direto `S3–S4` ativo (2 switches).
3. **`sdn` (Ryu + OpenFlow 1.3):** encaminhamento proativo por caminho mínimo (Dijkstra via `networkx` + descoberta LLDP via `--observe-links`), instalando regras diretas (`OFPFlowMod`, `priority=100`) em `S3` e `S4`.

### Arquivos e Pastas

* `topo_anel.py` — Criação da topologia em anel no Mininet com configuração de STP (`legacy_s1`/`legacy_s3`), OpenFlow 1.3 (`sdn`) e aplicação da disciplina `tc`/HTB calibrada.
* `ryu_shortest_path.py` — Aplicação controladora Ryu (OpenFlow 1.3) com descoberta LLDP, árvore de *broadcast* ARP livre de *loops* e cálculo de caminho mínimo.
* `executar_experimentos.py` — Orquestrador automatizado das baterias TCP (`iperf3`), UDP (`iperf3 -u`) e ICMP (`ping -i 0.2`), limpeza de ambiente (`mn -c`) e gravação dos logs de auditoria.
* `analise_estatistica.py` — Triagem IQR, análise de sensibilidade sobre dados brutos ($n = 30$), Teste U de Mann-Whitney bicaudal com correção de Bonferroni ($m = 24$, $\alpha = 0{,}0021$), diferença mediana de Hodges-Lehmann ($\Delta_{\mathrm{HL}}$, IC 95%) e tamanho de efeito posto-bisserial ($r_{rb}$).
* `dados/` — CSVs brutos das 270 rodadas (`resultados_legacy_s1.csv`, `resultados_legacy_s3.csv`, `resultados_sdn.csv`) e saída consolidada da análise (`resumo_estatistico.txt`).
* `logs_verificacao/` — 270 arquivos `.txt` de auditoria gerados antes de cada rodada (`ovs-appctl stp/show` confirmando bloqueio em 90/90 rodadas de `legacy_s1` e 90/90 de `legacy_s3`; `ovs-ofctl dump-flows` confirmando `priority=100` em 90/90 rodadas de `sdn`).

---

## Reprodução dos Experimentos

### 1. Dependências principais (Ubuntu 22.04 LTS)
```bash
sudo apt-get update
sudo apt-get install -y mininet openvswitch-switch iperf3 iputils-ping ethtool python3-pip
sudo pip3 install -r requirements.txt
```
*(Em Python 3.10, o Ryu v4.34 requer `eventlet==0.33.3` e `dnspython==2.2.1` instalados no ambiente acessível ao `sudo`.)*

### 2. Coleta completa (270 rodadas)
```bash
sudo bash -c '
python3 executar_experimentos.py --scenario legacy_s1 --runs 30 --duration 60 --warmup 35 --loads 30 60 100
python3 executar_experimentos.py --scenario legacy_s3 --runs 30 --duration 60 --warmup 35 --loads 30 60 100
python3 executar_experimentos.py --scenario sdn --runs 30 --duration 60 --warmup 10 --loads 30 60 100
'
```

### 3. Análise estatística (Bonferroni $m = 24$, $\alpha = 0{,}0021$)
```bash
python3 analise_estatistica.py \
  --sdn dados/resultados_sdn.csv \
  --legado dados/resultados_legacy_s1.csv \
  --controle dados/resultados_legacy_s3.csv
```

---

## Síntese dos Resultados Oficiais

* **Throughput TCP e Perda UDP:** sem diferença estatisticamente significativa após Bonferroni em nenhuma carga (`29,98`, `59,96` e `95,59 Mbps`; perda pós-IQR de `0,00%`), convergindo ao teto físico do enlace Ethernet de 100 Mbps sob fluxo único.
* **SDN vs. STP Raiz S1 (4 saltos):** a SDN reduziu significativamente a latência em **30%** (`0,08 ± 0,03 ms` vs. `0,12 ± 0,01 ms`; $\Delta_{\mathrm{HL}} = -0{,}02\text{ ms}$; $p < 0{,}0001$) e em **100%** (`14,53 ± 0,15 ms` vs. `14,68 ± 0,15 ms`; $\Delta_{\mathrm{HL}} = -0{,}14\text{ ms}$; $p = 0{,}0007$).
* **SDN vs. Controle STP Raiz S3 (2 saltos):** desempenho estatisticamente equivalente em 30% e 60%, comprovando que o ganho da SDN decorre da eliminação automática dos saltos extras; em **100%**, o controle em kernel apresentou menor latência (`14,14` vs. `14,53 ms`; $\Delta_{\mathrm{HL}} = +0{,}41\text{ ms}$; $p < 0{,}0001$) e menor jitter (`2,09` vs. `2,18 ms`; $\Delta_{\mathrm{HL}} = +0{,}10\text{ ms}$; $p < 0{,}0001$), quantificando o custo residual do plano de controle Ryu/LLDP co-localizado na mesma VM.
* **Sensibilidade do filtro IQR:** 100% das 24 decisões inferenciais permanecem inalteradas na série bruta integral ($n = 30$).
