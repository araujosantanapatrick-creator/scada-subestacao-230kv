\# SCADA de Subestação 230 kV — Plataforma Experimental IEC 61850



\[!\[Download do Instalador](https://img.shields.io/badge/DOWNLOAD-DO\_INSTALADOR-blue?style=for-the-badge\&logo=github)](https://github.com/araujosantanapatrick-creator/scada-subestacao-230kv/releases)



\*\*Plataforma experimental de supervisão, automação e comunicação para uma subestação de 230 kV, com implementação e integração de recursos baseados no padrão IEC 61850.\*\*



O projeto reúne uma interface supervisória desenvolvida em Python, um servidor MMS implementado em C com a biblioteca libiec61850 e um módulo GOOSE Subscriber desenvolvido em C#. A plataforma permite explorar a integração entre supervisão, modelo de dados IEC 61850, comunicação Ethernet e ferramentas utilizadas em atividades de engenharia, testes e comissionamento.



> \*\*Aviso:\*\* este projeto possui finalidade exclusivamente educacional, experimental e de desenvolvimento. Não é um sistema certificado para operação de subestações reais e não deve ser utilizado para comandar, controlar ou proteger instalações elétricas em serviço.



\---



\## 1. Visão geral



O SCADA de Subestação 230 kV foi desenvolvido para representar, em ambiente experimental, recursos encontrados em sistemas de supervisão e automação de subestações de transmissão.



A aplicação integra:



\- Interface gráfica de supervisão e diagrama unifilar.

\- Representação de estados de equipamentos de manobra.

\- Visualização de grandezas elétricas.

\- Comunicação MMS baseada em IEC 61850.

\- Publicação e recepção experimental de mensagens GOOSE.

\- Recursos experimentais relacionados a Sampled Values (SV).

\- Modelo de dados com nós lógicos IEC 61850.

\- Exportação de arquivos SCL.

\- Simulação de comandos, intertravamentos e condições operacionais.

\- Integração com ferramentas externas de análise e testes.



\## 2. Arquitetura do sistema



A solução utiliza componentes desenvolvidos em linguagens distintas, integrados para executar funções específicas.



\### 2.1. Supervisório — Python



Responsável pela interface gráfica e pela camada de supervisão da plataforma.



Principais recursos:



\- Diagrama unifilar da subestação.

\- Representação dos equipamentos e respectivos estados.

\- Apresentação de grandezas elétricas.

\- Painel de alarmes e reconhecimento.

\- Registro de eventos e sequência de eventos (SOE).

\- Gráficos de tendências.

\- Interface para comandos de equipamentos.

\- Seleção de adaptadores de rede.

\- Configuração do endereço IP utilizado pelo serviço MMS.

\- Integração com os módulos de comunicação.



\### 2.2. Servidor MMS — C / libiec61850



O servidor MMS foi implementado em C utilizando a biblioteca libiec61850.



Sua função é disponibilizar um modelo de dados IEC 61850 para comunicação com clientes externos.



Recursos implementados e testados:



\- Modelo de dados da subestação.

\- Exposição de objetos IEC 61850.

\- Comunicação MMS com clientes externos.

\- Operação de objetos de controle.

\- Supervisão de estados.

\- Estrutura de Reports, incluindo URCB e BRCB.

\- Integração com o OMICRON IEDScout para testes de comunicação e operação.



A comunicação entre o servidor C e o supervisório Python utiliza uma interface de integração baseada em UDP, com canais separados para comandos e respostas.



\### 2.3. GOOSE Subscriber — C#



O módulo GOOSE Subscriber foi desenvolvido em C# para recepção e análise de mensagens GOOSE transmitidas em redes Ethernet.



Entre seus recursos estão:



\- Seleção de interfaces de rede.

\- Recepção de mensagens GOOSE.

\- Identificação de parâmetros de comunicação.

\- Acompanhamento de StNum e SqNum.

\- Registro de mensagens recebidas.

\- Apoio à análise do tráfego GOOSE.

\- Integração com ferramentas de captura de pacotes.



A validação experimental inclui a utilização do IEDScout Simulator e de arquivos SCL exportados pelo próprio supervisório.



\### 2.4. Integração entre os componentes



A arquitetura separa as responsabilidades de supervisão, comunicação e recepção de mensagens.



Essa organização permite estudar a interação entre diferentes componentes de um sistema de automação de subestações, mantendo os módulos de comunicação independentes da interface gráfica.



\## 3. Funcionalidades



\### 3.1. Supervisão e diagrama unifilar



\- Representação gráfica de uma subestação de 230 kV.

\- Visualização de estados de disjuntores e seccionadoras.

\- Indicação de condições operacionais.

\- Apresentação de grandezas elétricas.

\- Supervisão de barramentos e equipamentos.

\- Interface para comandos e intertravamentos.



\### 3.2. Grandezas elétricas



O projeto contempla a representação de grandezas elétricas associadas ao modelo de dados, incluindo:



\- Tensão.

\- Corrente.

\- Frequência.

\- Outras informações disponibilizadas pelos objetos de medição do modelo experimental.



A estrutura inclui o nó lógico MMXU1 para representação de informações de medição.



\### 3.3. Comunicação MMS



A implementação MMS permite explorar a comunicação entre o servidor IEC 61850 e clientes externos.



Foram realizados testes com o OMICRON IEDScout, incluindo:



\- Acesso ao modelo de dados.

\- Navegação pelos nós lógicos.

\- Leitura de informações.

\- Operação de objetos de controle.

\- Recepção de mensagens de Reports.

\- Verificação de estados após operações.



\### 3.4. Comunicação GOOSE



O projeto contempla recursos de publicação e recepção experimental de mensagens GOOSE.



São explorados:



\- Comunicação multicast em Ethernet.

\- Identificação de mensagens GOOSE.

\- Parâmetros StNum e SqNum.

\- Seleção da interface de rede.

\- Monitoramento de mensagens recebidas.

\- Análise de tráfego com Wireshark.



A validação inclui a utilização do IEDScout Simulator como fonte de mensagens GOOSE, com configuração baseada em arquivo SCL exportado pelo supervisório.



\### 3.5. Sampled Values (SV)



O projeto inclui recursos experimentais relacionados à comunicação Sampled Values, permitindo explorar a estrutura e os parâmetros associados ao protocolo.



A presença desse módulo não representa uma implementação certificada de uma cadeia completa de aquisição, processamento e utilização de SV em proteção ou controle.



\### 3.6. Intertravamentos e lógica CILO



A plataforma contempla lógica experimental de intertravamento para simulação de condições de manobra.



Uma das condições implementadas envolve o seccionador de transferência 89P:



\- O fechamento de 89P é permitido somente quando o disjuntor 52L1 está aberto e o barramento de transferência está desenergizado.

\- Se 52L1 estiver fechado, o fechamento de 89P deve ser bloqueado.

\- A abertura dos equipamentos de manobra permanece permitida independentemente dessas condições, considerando a lógica de atuação em situação de trip.



A finalidade é representar condições de segurança operacional e demonstrar a aplicação de intertravamentos em um modelo experimental.



\### 3.7. Proteções ANSI



A interface contempla recursos de representação e supervisão de funções de proteção identificadas por códigos ANSI, incluindo funções de subfrequência e sobrefrequência.



Esses recursos têm finalidade de simulação e visualização, não substituindo relés de proteção ou sistemas de proteção certificados.



\### 3.8. Alarmes, SOE e tendências



A plataforma reúne recursos de acompanhamento operacional:



\- Painel de alarmes.

\- Reconhecimento de alarmes.

\- Registro de eventos.

\- Logger SOE.

\- Gráficos de tendências multivariáveis.

\- Visualização de informações de supervisão.



\## 4. Modelo de dados IEC 61850



O servidor utiliza um modelo experimental organizado em níveis de subestação, bay e nós lógicos.



Entre os elementos utilizados estão:



| Elemento | Finalidade |

|---|---|

| E230kV\_Substation | Identificação do modelo da subestação |

| Bay\_L1\_TR1 | Organização dos elementos do bay |

| LLN0 | Nó lógico de supervisão do dispositivo lógico |

| XCBR | Representação de disjuntores |

| XSWI | Representação de seccionadoras |

| MMXU | Informações de medição elétrica |



O modelo é disponibilizado pelo servidor MMS e pode ser explorado por clientes IEC 61850, como o OMICRON IEDScout.



\## 5. Exportação SCL



O supervisório possui recurso de exportação de arquivos SCL (Substation Configuration Language).



A exportação permite gerar uma representação estruturada do modelo experimental, utilizada como referência em ferramentas externas de engenharia e testes.



O arquivo exportado também é utilizado como base para configurar testes de comunicação GOOSE no IEDScout Simulator.



\## 6. Tecnologias e ferramentas utilizadas



| Tecnologia / ferramenta | Aplicação |

|---|---|

| Python | Interface gráfica e supervisão |

| C | Servidor MMS |

| C# | GOOSE Subscriber |

| IEC 61850 | Modelo de dados e protocolos |

| libiec61850 | Implementação do servidor MMS |

| PyInstaller | Empacotamento do supervisório |

| .NET SDK | Compilação do GOOSE Subscriber |

| MSYS2 UCRT64 | Ambiente de compilação C |

| Wireshark / TShark | Captura e análise de tráfego |

| OMICRON IEDScout | Cliente IEC 61850 e simulador para testes |

| SCL | Exportação e configuração de modelos |



\## 7. Estrutura do projeto



```text

SCADA-230kV-IEC61850/

│

├── scada\_subestacao\_230kv.py

├── iec61850\_mms\_server.c

├── iec61850\_mms\_server.exe

├── libiec61850.dll

├── goose\_subscriber\_bridge.py

├── scl\_export.py

├── gerar\_SCADA\_230kV.ps1

│

├── Configuration/

│   └── goose-config.json

│

├── dist/

│   ├── SCADA\_230kV.exe

│   └── goose\_subscriber\_config.json

│

├── assets/

│   └── capturas de tela do projeto

│

├── docs/

│   └── arquitetura.md

│

├── captures/

│   └── README.md

│

├── LICENSE

├── .gitignore

└── README.md

```



\## 8. Requisitos do ambiente de desenvolvimento



O ambiente utilizado para desenvolvimento e compilação contempla:



\- Windows.

\- Python.

\- PyInstaller.

\- .NET SDK.

\- MSYS2 com ambiente UCRT64.

\- Biblioteca libiec61850.

\- Wireshark com TShark.

\- Projeto GOOSE Subscriber em C#.



O script `gerar\_SCADA\_230kV.ps1` automatiza etapas de compilação e empacotamento dos componentes.



\*\*Observação sobre dependências externas:\*\* a configuração atual do script utiliza o projeto GOOSE Subscriber localizado em `C:\\GOOSE\_Subscriber\\GOOSE\_Subscriber\\GOOSE\_Subscriber.csproj`. Esse caminho deverá ser adaptado para reproduzir o processo de compilação em outros computadores.



As dependências e os caminhos específicos do ambiente de desenvolvimento devem ser considerados antes de executar o processo de compilação em outra máquina.



\## 9. Capturas de tela do projeto



As imagens a seguir documentam a interface supervisória, os recursos de comunicação e os testes realizados com ferramentas externas.



\### 9.1. Interface e supervisão



\*\*01 — Tela principal e diagrama unifilar\*\*



!\[Tela principal do SCADA](assets/01-scada-tela-principal.png)



\*\*02 — Seleção do adaptador de rede\*\*



!\[Seleção de placa de rede](assets/02-selecao-placa-rede.png)



\*\*03 — Comunicação MMS com o disjuntor 52L1\*\*



!\[Comunicação MMS](assets/03-comunicacao-mms.png)



\*\*04 — Reports MMS: URCB e BRCB\*\*



!\[Reports MMS](assets/04-reports-mms.png)



\*\*05 — Indicação de comunicação GOOSE no supervisório\*\*



!\[Comunicação GOOSE](assets/05-comunicacao-goose.png)



\*\*06 — Recursos de exportação SCL, SV e MMS\*\*



!\[Exportação SCL SV MMS](assets/06-exportacao-scl-sv-mms.png)



\*\*07 — Exportação do arquivo SCL\*\*



!\[Exportação SCL](assets/07-exportacao-scl.png)



\### 9.2. Modelo IEC 61850 e grandezas elétricas



\*\*08 — Modelo de dados IEC 61850 no IEDScout\*\*



!\[Modelo IEC 61850](assets/08-modelo-iec61850.png)



\*\*09 — Grandezas elétricas\*\*



!\[Grandezas elétricas](assets/09-grandezas-eletricas.png)



\*\*10 — Barramento principal desenergizado\*\*



!\[Barramento principal desenergizado](assets/10-barra-principal-desenergizada.png)



\*\*11 — Telecomando e intertravamentos Inter-Bays\*\*



!\[Telecomando Inter-Bays](assets/11-telecomando-inter-bays.png)



\*\*12 — Funções de proteção ANSI\*\*



!\[Proteções ANSI](assets/12-protecoes-ansi.png)



\*\*13 — Painel de alarmes e reconhecimento\*\*



!\[Painel de alarmes](assets/13-painel-alarmes-reconhecimento.png)



\*\*14 — Gráfico de tendência multivariável\*\*



!\[Gráfico de tendência](assets/14-grafico-tendencia-multivariavel.png)



\*\*15 — Nós IEC 61850\*\*



!\[Nós IEC 61850](assets/15-nos-iec61850.png)



\*\*16 — Logger SOE\*\*



!\[Logger SOE](assets/16-logger-soe.png)



\### 9.3. Comunicação GOOSE e análise de tráfego



\*\*17 — GOOSE Subscriber\*\*



!\[GOOSE Subscriber](assets/17-goose-subscriber.png)



\*\*18 — Seleção de interfaces de rede do GOOSE Subscriber\*\*



!\[Seleção de placas GOOSE Subscriber](assets/18-selecao-placas-goose-subscriber.png)



\*\*19 — IEDScout Simulator transmitindo GOOSE com SCL exportado\*\*



!\[IEDScout Simulator GOOSE](assets/19-iedscout-simulator-goose-scl.png)



\*\*20 — Tráfego GOOSE no log do assinante\*\*



!\[Tráfego GOOSE no log](assets/20-trafego-goose-log-assinante.png)



\*\*21 — Análise do tráfego GOOSE no Wireshark\*\*



!\[Wireshark GOOSE](assets/21-wireshark-goose-scl-exportado.png)



\## 10. Limitações e escopo experimental



O projeto foi desenvolvido como plataforma de estudo, integração e experimentação.



Alguns pontos importantes:



\- Não possui certificação para operação em instalações elétricas reais.

\- Não substitui sistemas SCADA industriais, IEDs ou relés de proteção.

\- Os comandos e intertravamentos representam uma lógica experimental.

\- A comunicação MMS foi testada com clientes externos, incluindo operações e Reports no IEDScout.

\- Os testes GOOSE demonstram recepção e análise de mensagens em ambiente experimental.

\- Os recursos de SV devem ser considerados experimentais, não equivalentes a uma cadeia de proteção baseada em Sampled Values validada.

\- O funcionamento em outra infraestrutura depende da configuração de interfaces de rede, dependências e caminhos de compilação.



\## 11. Documentação complementar



A pasta `docs/` contém documentação da arquitetura e da organização dos componentes.



A pasta `captures/` reúne orientações e informações relacionadas às capturas de tráfego utilizadas durante os testes.



\## 12. Licença



Este projeto está disponibilizado sob a licença \*\*GNU General Public License v3.0 (GPL-3.0)\*\*.



Consulte o arquivo `LICENSE` incluído no repositório para conhecer os termos completos de utilização, modificação e distribuição.



\## 13. Objetivo do projeto



O objetivo do SCADA de Subestação 230 kV é demonstrar, em ambiente experimental, a integração de tecnologias e protocolos empregados em sistemas de automação de subestações.



O desenvolvimento reúne conhecimentos de supervisão, comunicação IEC 61850, programação em diferentes linguagens, integração de ferramentas de engenharia e análise de tráfego Ethernet.



A plataforma também serve como laboratório para estudos de comunicação MMS, GOOSE, estruturação de modelos IEC 61850, exportação SCL e integração entre aplicações de supervisão e dispositivos externos.



\---



\*\*Projeto experimental independente — SCADA de Subestação 230 kV / IEC 61850.\*\*
