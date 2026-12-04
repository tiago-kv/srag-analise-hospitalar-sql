# Análise de Sazonalidade Hospitalar e Permanência em UTI no Brasil (OpenDATASUS — SRAG 2023–2024)

[![CI — Pipeline SRAG](https://github.com/tiago-kv/srag-analise-hospitalar-sql/actions/workflows/ci.yml/badge.svg)](https://github.com/tiago-kv/srag-analise-hospitalar-sql/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![DuckDB](https://img.shields.io/badge/SQL-DuckDB%20OLAP-FFF000?logo=duckdb&logoColor=black)
![Dados Públicos](https://img.shields.io/badge/Fonte-OpenDATASUS%20(SUS)-006633)

Estudo de Ciência de Dados com **dados públicos reais do SUS** (microdados de Síndrome Respiratória Aguda Grave — **SIVEP-Gripe / OpenDATASUS 2023–2024**), combinando **arquitetura colunar em Parquet**, consultas **SQL analíticas via DuckDB** (CTEs + `WINDOW FUNCTIONS`), **auditoria formal de viés de dados faltantes** e **testes estatísticos não paramétricos** traduzidos para **dimensionamento de leitos de UTI**.

> **Portfólio & Entrevistas:** todo o racional técnico das escolhas de engenharia, limpeza e estatística está documentado em [`DECISOES.md`](DECISOES.md).

---

## Resumo Executivo & Impacto de Negócio

Analisamos **`547.439` notificações oficiais de SRAG** (`523.554` hospitalizações e `148.187` internações em UTI em todo o Brasil entre 2023 e 2024):

| Dimensão | Achado Principal | Impacto Operacional / Decisão Hospitalar |
|---|---|---|
| **H1 — Sazonalidade & Leitos-Dia** | O pico hospitalar ocorre no **Outono (abr–jun)**, com amplitude **> 2,3×** entre pico e vale. A demanda diária de **leitos-dia de UTI sobe `+65,4%`** frente ao Verão (**`+1.154` leitos ativos** a 85% de ocupação: `2.918` vs `1.764`; pico abr/2023 = `3.267`). | **`92,1%`** do choque vem do **volume de entradas (`+59,0%`)** e apenas **`7,9%`** da permanência (`+4,0%`). Planos de contingência devem ativar leitos flexíveis **já em março**, com calendário antecipado no Sudeste/CO e reforço agudo em maio no Nordeste (`1,87×`) e Norte (`1,72×`). |
| **H2 — Desigualdade Regional & Sensibilidade** | **Norte** (`mediana 7d`, `média 11,04d`) e **Sul** (`mediana 6d`, `média 10,44d`) superam **Sudeste** (`5d`, `8,88d`) e **Nordeste** (`5d`, `8,97d`) com *Cliff's* $\delta$ pequeno em Norte vs Nordeste (`+0,175`) e Norte vs Sudeste (`+0,147`). | A desigualdade **persiste na sensibilidade** (UFs $\ge 60\%$ completude). Não há correlação entre completude estadual e permanência (**Spearman $\rho = +0{,}097$, $p = 0{,}630$**), e o viés pós-estratificado na média nacional é de apenas **`-0,043 dias` (~1 hora)**. |
| **H3 — Etiologia & Risco Competitivo** | **COVID-19 (`33,2%`)** e **Outro agente (`34,2%`)** têm letalidade na UTI **6,6× maior** que **Outro vírus respiratório (`5,0%`, onda pediátrica de Outono)** (Cramér's $V = 0{,}248$). Em adultos `40+`, óbitos ficam **`+1` a `+2` dias a mais** na UTI que curados. | Separar o planejamento de **UTI Pediátrica/Neonatal** (`<1 ano` = **`26,1%` das UTIs**, letalidade `2,8%`, pico abrupto no Outono) da **UTI Adulto** (`60+` = **`33,2%`**, letalidade `34–35%`). Entre idosos, `80+` ficam `-1d` na mediana que `60–79` **tanto em curados quanto em óbitos**. |
| **Auditoria de Dados Públicos** | **`39,1%`** das internações em UTI não têm ambas as datas (`DT_ENTUTI`/`DT_SAIDUTI`), variando de **`18,8%` (AC)** a **`94,5%` (DF)**; entre casos encerrados (`Cura 63,9%` vs `Óbito SRAG 66,0%`), a completude é homogênea. | A lacuna é **censura administrativa** (fichas sem encerramento têm apenas `9,5%` de datas completas) e desigualdade operacional estadual — priorizar alertas de fechamento de ficha na saída de UTI no Norte/Nordeste. |

---

## Principais Resultados Visuais

### 1. Auditoria de Qualidade e Investigação de Viés (`EVOLUCAO` e `SG_UF`)
Antes de qualquer teste estatístico, auditamos erros reais do SIVEP-Gripe (anos digitados como `2102`–`7202` em `DT_INTERNA`, a armadilha de `TP_IDADE` em dias/meses/anos e outliers de até `997 dias` em UTI por erro "+1 ano" na saída) e investigamos o mecanismo de ausência das datas de UTI:

![Auditoria de completude das datas de UTI por desfecho e UF](reports/figures/01_auditoria_completude_uti.png)

### 2. Sazonalidade Hospitalar, Demanda Regional e Composição Etiológica
O Brasil apresenta um padrão contra-cíclico marcante: o volume explode no Outono impulsionado por vírus respiratórios pediátricos (VSR) e Influenza, enquanto no Verão a queda do denominador eleva a taxa proporcional de UTI (`31–32,5%`) e a letalidade (`10–13%`):

![Sazonalidade hospitalar e em UTI no Brasil](reports/figures/02_sazonalidade_hospitalar_uti_brasil.png)

![Índice sazonal por macrorregião e composição etiológica](reports/figures/03_sazonalidade_regioes_etiologia.png)

### 3. Distribuição da Permanência em UTI e Testes Estatísticos (H1, H2 e H3)
A permanência em UTI (`N = 90.146` válidas entre 0 e 180 dias) apresenta forte assimetria à direita (**assimetria `+4,28`**, **curtose `+29,18`**, **Shapiro-Wilk $W = 0{,}628$, $p = 7{,}3 \times 10^{-74}$**, **Mediana `5d` vs Média `9,46d` vs P90 `21d`**), exigindo testes não paramétricos (**Kruskal-Wallis**, **Mann-Whitney U + correção de Holm**, **Qui-quadrado**), **tamanhos de efeito** e **IC 95% via bootstrap (2.000×)**:

![Distribuição da permanência em UTI e perfil etário](reports/figures/04_permanencia_uti_distribuicao.png)

#### H1 — Sazonalidade e Decomposição do Choque Duplo de Leitos-Dia
![H1 — Choque duplo de leitos de UTI](reports/figures/05_h1_choque_duplo_leitos_uti.png)

#### H2 — Desigualdade Regional e Análise de Sensibilidade por Completude da UF
![H2 — Desigualdade regional e sensibilidade estadual](reports/figures/06_h2_desigualdade_regional_sensibilidade.png)

#### H3 — Matriz de Risco Etiológico e Risco Competitivo por Faixa Etária × Desfecho
![H3 — Etiologia e risco competitivo por faixa etária](reports/figures/07_h3_etiologia_risco_competitivo.png)

---

## Tabela Consolidada das Hipóteses Testadas

| Hipótese | Teste Principal | Estatística e p-valor | Tamanho de Efeito | Conclusão Prática |
|---|---|---|---|---|
| **H1a:** Permanência em UTI difere entre estações? | Kruskal-Wallis + Mann-Whitney (Holm) | $H = 84{,}65$, $p = 3{,}1 \times 10^{-18}$ | $\varepsilon^2 = 0{,}0009$ (*negligível*); $\delta_{\max} = 0{,}042$ | Estatisticamente real (+1d na mediana no Outono/Inverno), porém efeito individual pequeno. |
| **H1b:** Choque Duplo em leitos-dia (Outono vs Verão) | Decomposição logarítmica + meta 85% ocupação | `+65,4%` leitos-dia/dia (`+1.154` leitos ativos) | Volume: **`92,1%`** / Permanência: **`7,9%`** | Operacionalmente, a pressão de capacidade é dominada pelo volume de entradas (+59%). |
| **H2:** Permanência difere entre macrorregiões? | Kruskal-Wallis + Holm + sensibilidade UFs $\ge 60\%$ | $H = 812{,}65$, $p = 1{,}4 \times 10^{-174}$ (sensib.: $H = 1.218{,}8$) | $\delta = +0{,}175$ (Norte vs NE) e $+0{,}147$ (Norte vs SE) — *pequeno* | Norte (11,0d) e Sul (10,4d) superam Sudeste (8,9d); robusto ao viés de completude ($\rho = +0{,}097$, $p = 0{,}630$). |
| **H3a:** Etiologia se associa a uso de UTI e letalidade? | Qui-quadrado de independência (Cramér's $V$) | UTI: $\chi^2 = 2.723$; Óbito UTI: $\chi^2 = 8.016$ ($p < 10^{-300}$) | $V = 0{,}076$ (UTI) e **$V = 0{,}248$** (Óbito UTI) | Forte diferenciação de gravidade: COVID-19 (`33,2%`) vs Outros vírus (`5,0%`). |
| **H3b:** Menor estadia em `80+` vs `60–79` é só óbito precoce? | Mann-Whitney U estratificado por desfecho (Holm) | Cura: $p = 1{,}9 \times 10^{-28}$; Óbito: $p = 1{,}8 \times 10^{-11}$ | $\delta = -0{,}103$ (Cura) e $-0{,}079$ (Óbito) | **Refutada hipótese simplista:** `80+` ficam `-1d` na mediana em **ambos** os desfechos; em `40+`, óbitos consomem mais dias que curas. |

---

## Arquitetura, Stack e Estrutura do Projeto

```text
srag-analise-hospitalar-sql/
├── .github/workflows/
│   └── ci.yml                 # CI automático em Python 3.11 (pytest a cada push/PR)
├── data/
│   ├── raw/                   # Parquets brutos do OpenDATASUS (ignorados no Git)
│   └── processed/             # Camada Silver em Parquet ZSTD (reconstruível via DuckDB)
├── notebooks/
│   ├── 01_eda.ipynb           # Auditoria de qualidade, viés de ausência e EDA completa
│   └── 02_model.ipynb         # Testes H1–H3, sensibilidade e capacidade de leitos-dia
├── reports/figures/           # 7 figuras executivas em 300 DPI (prontas para portfólio)
├── src/
│   ├── config.py              # Caminhos relativos (pathlib) e dicionários SIVEP-Gripe
│   ├── download_data.py       # Ingestão resiliente em streaming + escrita atômica + SHA-256
│   ├── sql_queries.py         # ETL DuckDB (Bronze → Silver) + queries CTE/WINDOW FUNCTIONS
│   └── stats_tests.py         # Motor estatístico não paramétrico, bootstrap e leitos-dia
├── tests/
│   └── test_pipeline.py       # Suíte pytest com mini-base sintética + teste de portabilidade
├── DECISOES.md                # Registro completo das decisões técnicas para entrevistas
├── requirements.txt           # Dependências diretas com versões fixadas
└── README.md
```

- **Portabilidade total:** zero caminhos absolutos no código (validado automaticamente no `pytest`), ambiente isolado `.venv` em Python 3.11 e reconstrução integral da base limpa em ~2 segundos via DuckDB.
- **Governança de dados:** `data/raw/*` e `data/processed/*.parquet` permanecem fora do Git (`.gitignore`), preservando o repositório leve e reprodutível.

---

## Como Reproduzir em Qualquer Computador

### 1. Clonar e configurar o ambiente virtual (Python 3.11)

**Windows (PowerShell):**
```powershell
git clone https://github.com/tiago-kv/srag-analise-hospitalar-sql.git
cd srag-analise-hospitalar-sql
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --use-feature=truststore -r requirements.txt
```

**Linux / macOS:**
```bash
git clone https://github.com/tiago-kv/srag-analise-hospitalar-sql.git
cd srag-analise-hospitalar-sql
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Executar testes automatizados (sem precisar baixar dados)
```bash
pytest -v
```

### 3. Baixar os dados públicos reais (SRAG 2023–2024) e gerar a camada tratada
```bash
python -m src.download_data --anos 2023 2024
python -m src.sql_queries
```

### 4. Explorar ou reexecutar os notebooks
```bash
python -m ipykernel install --sys-prefix --name srag-venv --display-name "Python 3.11 (.venv)"
jupyter lab
```
Abra [`notebooks/01_eda.ipynb`](notebooks/01_eda.ipynb) e [`notebooks/02_model.ipynb`](notebooks/02_model.ipynb) selecionando o kernel `Python 3.11 (.venv)`.

---

## Fonte dos Dados
- **Ministério da Saúde / Portal de Dados Abertos do SUS (OpenDATASUS):** Banco de Dados de Síndrome Respiratória Aguda Grave (SRAG / SIVEP-Gripe), arquivos oficiais `INFLUD23` e `INFLUD24` em formato Parquet ([dadosabertos.saude.gov.br](https://dadosabertos.saude.gov.br/dataset/srag-2019-a-2026)).
