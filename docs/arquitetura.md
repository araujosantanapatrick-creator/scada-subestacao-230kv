# Arquitetura do Sistema SCADA 230 kV / IEC 61850

Visão geral dos componentes do ambiente experimental de simulação de uma subestação de 230 kV.

## 1. Camada de Supervisão e Interface

- `scada_subestacao_230kv.py`: aplicação principal em Python, com interface gráfica, diagrama unifilar, estados dos equipamentos e grandezas elétricas.
- `goose_subscriber_bridge.py`: módulo auxiliar para recepção e integração de mensagens GOOSE.
- `scl_export.py`: módulo de exportação de arquivos SCL.

## 2. Camada de Comunicação IEC 61850

- `iec61850_mms_server.c`: código-fonte do servidor MMS.
- `iec61850_mms_server.exe`: executável do servidor MMS.
- `libiec61850.dll`: biblioteca de comunicação IEC 61850.
- MMS: comunicação com clientes IEC 61850, incluindo OMICRON IEDScout.
- Reports: suporte a relatórios URCB e BRCB.
- GOOSE: publicação e recepção de mensagens Ethernet IEC 61850, com controle de StNum e SqNum.
- Sampled Values (SV): transmissão de valores amostrados.

## 3. Configuração

- `Configuration/goose-config.json`: configuração do módulo GOOSE.
- `gerar_SCADA_230kV.ps1`: script PowerShell responsável pelo empacotamento da aplicação.

## 4. Dependências externas

O ambiente de desenvolvimento utiliza:

- Python e PyInstaller.
- .NET SDK para publicação do assinante GOOSE.
- MSYS2 UCRT64.
- Wireshark / TShark.
- Projeto GOOSE Subscriber em C#.

As dependências externas devem estar instaladas e configuradas conforme os requisitos do script de empacotamento.

## 5. Organização do repositório

Os arquivos principais de código e compilação estão na raiz do projeto. A documentação está em `docs/`, as imagens demonstrativas em `assets/` e as orientações sobre capturas de rede em `captures/`.
