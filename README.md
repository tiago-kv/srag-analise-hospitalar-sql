# Análise de Sazonalidade Hospitalar e Permanência em UTI (OpenDATASUS - SRAG)

Projeto de Ciência de Dados com dados públicos reais do **OpenDATASUS (Síndrome Respiratória Aguda Grave — SRAG)**, utilizando **Parquet**, consultas **SQL analíticas via DuckDB** em Python e **testes estatísticos de hipótese** para investigar padrões sazonais de internação e tempo de permanência em UTI.

> **Status:** Etapa 1 — Estrutura inicial e configuração de ambiente concluídas.

## Estrutura do Projeto

```text
srag-analise-hospitalar-sql/
├── .github/workflows/   # Automações leves (CI/validação)
├── data/
│   ├── raw/             # Dados brutos do OpenDATASUS (ignorados no Git)
│   └── processed/       # Bases tratadas e agregadas
├── notebooks/           # 01_eda.ipynb e 02_model.ipynb (próximas etapas)
├── reports/figures/     # Gráficos exportados para relatório e portfólio
├── src/                 # Módulos Python reutilizáveis e consultas SQL
├── DECISOES.md          # Registro de decisões técnicas para entrevistas
├── requirements.txt     # Dependências do projeto
└── README.md
```

## Configuração Local (Portátil)

```powershell
# 1. Criar e ativar o ambiente virtual (Python 3.11)
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Instalar dependências (na etapa de pacotes)
pip install -r requirements.txt
```
