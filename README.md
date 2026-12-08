# ⚡ Supervisório para Simulação SCADA 230kV (Diário de um Comissionador - Ep. 18)

[![Download v2.0.0](https://img.shields.io/badge/Download-v2.0.0_(3_partes_.rar)-2ea44f?style=for-the-badge&logo=github)](https://github.com/araujosantanapatrick-creator/scada-subestacao-230kv/releases/tag/v2.0.0)

> **Nota de Instalação (v2.0.0):** Baixe as **3 partes .rar** (SCADA_230kV_v2.0.0.part1.rar, part2.rar e part3.rar) na página da release e extraia a primeira parte com o **WinRAR** para obter SCADA_230kV.zip.

Sistema supervisório totalmente repaginado para simulação SCADA de subestação de alta tensão (230kV) desenvolvido em **Python** e **C (`libiec61850`)**, agora com novos atributos, medição elétrica trifásica (`MMXU1`), relatórios **URCB** (`urcb01`) e **BRCB** (`brcb01`) para os dois disjuntores (**52L1** e **52L2**) e para as duas seccionadoras (**89BP** e **89T1**), detecção automática de placas de rede em qualquer máquina *host* com atribuição manual de IP, lógicas de intertravamento **CILO**, funções de proteção **ANSI** (incluindo **81U** e **81O**), servidor **MMS** em C com ponte **UDP**, publicação **GOOSE** em Layer 2 (`0x88B8`) com envio de **heartbeat** (incluindo **52L2** e as seccionadoras **89BP** e **89T1**) e controle de `stNum`/`sqNum`, transmissão **Sampled Values** (`0x88BA`), telecomando remoto via **OMICRON IEDScout** para os disjuntores e seccionadoras, e diagnóstico de rede via **Scapy / Npcap** e **OMICRON IEDScout**.

Desenvolvido devido ao alto custo de licenciamento de ferramentas comerciais voltadas para envio, simulação e análise de **GOOSE**, **MMS** e **Sampled Values (SV)**, este software SCADA foi criado com o único intuito de auxiliar nas práticas de laboratório e na validação de conceitos dessa área.

## 🚀 Tecnologias e Ferramentas

- **Linguagens:** Python, C (`libiec61850`)
- **Interface Gráfica (GUI):** CustomTkinter, Matplotlib (Modo Escuro / Padrão Industrial)
- **Protocolos e Redes:** IEC 61850 (MMS com detecção automática de placa e IP manual / VMnet8 `192.168.199.10`, URCB/BRCB para `52L1`, `52L2`, `89BP` e `89T1`, comando remoto via IEDScout para disjuntores e seccionadoras, GOOSE `0x88B8` com heartbeat estendido a `52L2` e seccionadoras e controle de `stNum`/`sqNum`, Sampled Values `0x88BA`), ponte UDP (`50102`/`50103`), Scapy / Npcap
- **Ferramentas de Diagnóstico e Build:** OMICRON IEDScout, Wireshark, PyInstaller, PowerShell

## ⚙️ Principais Funcionalidades e Telas do Sistema

### 1. Diagrama Unifilar (Mimic Diagram)
![Diagrama Unifilar](assets/01-diagrama-unifilar.png)

### 2. Seleção de Placa de Rede e Interfaces Npcap
![Seleção de Placa de Rede](assets/02-selecao-placa-rede.png)

### 3. Módulo de Telecomando e Intertravamentos CILO
![Telecomando](assets/03-telecomando-intertravamentos.png)

### 4. Módulo de Proteção ANSI & TR1
![Proteção ANSI](assets/04-protecao-ansi.png)

### 5. Painel de Alertas e Faltas (Annunciator)
![Painel de Alarmes](assets/05-painel-alarmes.png)

### 6. Gráficos de Tendência Multi-Variável
![Gráficos de Tendência](assets/06-graficos-tendencia.png)

### 7. Árvore de Nós Lógicos IEC 61850
![Nodos IEC 61850](assets/07-nos-logicos-iec61850.png)

### 8. Logger de Sequência de Eventos (SOE)
![Logger SOE](assets/08-logger-soe.png)

### 9. Unifilar com Interface Wi-Fi (10.0.0.85) e Servidor MMS (C-LIB) Ativo
![Unifilar Wi-Fi e MMS C-LIB](assets/09-unifilar-wifi-mms-clib.png)

### 10. Nós Lógicos IEC 61850 e Contadores GOOSE (stNum / sqNum)
![Nós IEC 61850 e GOOSE](assets/10-nos-iec61850-goose.png)

### 11. OMICRON IEDScout via MMS na VMnet8 (192.168.199.1) e Comando em 52L1
![IEDScout MMS VMnet8](assets/11-iedscout-mms-vmnet8.png)

### 12. Captura GOOSE no OMICRON IEDScout (stNum e sqNum)
![IEDScout GOOSE stNum e sqNum](assets/12-iedscout-goose-stnum.png)

### 13. Logger SOE (Comandos Remotos IEDScout) e Gráficos de Tendência
Registro cronológico no Logger SOE dos comandos de abertura e fechamento enviados remotamente pelo OMICRON IEDScout via MMS/UDP nos disjuntores (`52L1`, `52L2`) e seccionadoras (`89BP`, `89T1`), acompanhado pelos gráficos de tendência em tempo real.

![SOE e Tendência ANSI](assets/13-soe-tendencia-ansi.png)

### 14. SCADA Repaginado — Detecção de Rede, IP Manual e Medição Trifásica (MMXU1)
Interface repaginada na `VMnet8` (`192.168.199.10`) com servidor MMS (`C-LIB`) ativo, seleção automática de placa, configuração manual de IP e painel de medição elétrica trifásica em tempo real.

![SCADA Repaginado e Medição MMXU1](assets/14-scada-repaginado-mmxu1.png)

### 15. Relatórios Buffered (`brcb01`) e Unbuffered (`urcb01`) no OMICRON IEDScout
Validação de `urcb01` e `brcb01` no `LLN0` (`dsBay`) cobrindo os disjuntores `52L1` e `52L2` e as seccionadoras `89BP` e `89T1`, com *General Interrogation* (`GI`), atualizações espontâneas por `DataChange` e envio contínuo de mensagens **GOOSE** com **heartbeat** (incluindo `52L2` e as seccionadoras).

![Relatórios BRCB e URCB no IEDScout](assets/15-iedscout-brcb-urcb.png)

### 16. Comando Remoto (`Operate`) nos Disjuntores e Seccionadoras via OMICRON IEDScout
Execução e confirmação (`Operate succeeded`) de comandos remotos nos disjuntores (`52L1`, `52L2`) e seccionadoras (`89BP`, `89T1`) via OMICRON IEDScout, com atualização imediata dos relatórios (`URCB`/`BRCB`) e estados do bay.

![Comando Operate 52L1 no IEDScout](assets/16-iedscout-operate-52l1.png)

## 📂 Estrutura do Projeto (`C:\SCADA_230kV`)

- `scada_subestacao_230kv.py` — Supervisório principal repaginado, detecção de placas de rede, IP manual, lógica CILO, proteção ANSI (`81U`/`81O`), GOOSE com heartbeat (incluindo `52L2` e seccionadoras), SV, ponte UDP, comando remoto via IEDScout para disjuntores e seccionadoras e controle do servidor MMS.
- `iec61850_mms_server.c` — Servidor IEC 61850 MMS em C (`libiec61850`) com suporte a `URCB`/`BRCB` para `52L1`, `52L2`, `89BP` e `89T1`, comandos remotos e ponte UDP (`50102`/`50103`).
- `gerar_SCADA_230kV.ps1` — Script de empacotamento com PyInstaller em `C:\SCADA_230kV`.
- `README.md` — Documentação do projeto e registro de alterações.
- `assets/` — Pasta com as imagens de referência do sistema (`01` a `16`).
- `.gitignore` — Regras de exclusão do controle de versão.