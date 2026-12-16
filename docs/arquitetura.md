# Arquitetura do Sistema SCADA 230 kV / IEC 61850

Visão geral dos componentes do ambiente experimental de simulação de subestação de 230 kV.

## 1. Camada de Supervisão e Interface
- Interface gráfica em Python (`src/scada_subestacao_230kv.py`) com diagrama unifilar interativo, estados de disjuntores e seccionadoras, barra principal e grandezas elétricas simuladas.
- Integração com módulos auxiliares de assinante GOOSE (`src/goose_subscriber_bridge.py`) e exportação SCL (`src/scl_export.py`).

## 2. Camada de Comunicação IEC 61850
- **MMS:** servidor nativo em C (`bin/iec61850_mms_server.exe`) comunicando-se localmente com a aplicação Python e acessível por clientes IEC 61850 (como OMICRON IEDScout).
- **Reports (URCB / BRCB):** modelo de relatórios configurado para leitura e subscrição por clientes IEC 61850.
- **GOOSE:** publicação e recepção de quadros Ethernet IEC 61850-8-1 com identificação por MAC, APPID, `StNum`, `SqNum` e `DataSet`.

## 3. Automação, Intertravamento e Configuração
- Regras de intertravamento simuladas (incluindo lógica CILO e condição operacional da seccionadora 89P) e verificação de permissões antes de comandos.
- Definições de parâmetros em `Configuration/goose-config.json`, modelo SCL em `scl/E230kV_Substation.icd` e empacotamento/compilação em `build/gerar_SCADA_230kV.ps1`.
