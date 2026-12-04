# Registro de Decisões Técnicas — SRAG Análise Hospitalar (SQL + Estatística)

Este documento registra o **porquê** das escolhas técnicas de arquitetura, ambiente e modelagem analítica do projeto, facilitando manutenção futura e explicações em entrevistas técnicas.

---

## 1. Estrutura de Pastas e Separação de Responsabilidades
- **Decisão:** Adotar estrutura modular (`data/raw/`, `data/processed/`, `notebooks/`, `src/`, `reports/figures/`, `.github/workflows/`).
- **Por quê:**
  - `data/raw/` guarda os dados brutos exatamente como baixados do OpenDATASUS (princípio da imutabilidade: nunca sobrescrever a fonte original).
  - `data/processed/` guarda dados tratados, filtrados ou agregados prontos para análise/visualização.
  - `notebooks/` fica reservado para exploração (`01_eda.ipynb`) e modelagem/testes (`02_model.ipynb`), enquanto lógica reutilizável (download, limpeza, queries SQL e utilitários) vai para `src/`.
  - `reports/figures/` armazena gráficos exportados em alta resolução para o `README.md` e para o site de portfólio no GitHub Pages.
  - `.gitkeep` é usado em pastas inicialmente vazias porque o Git não rastreia diretórios sem arquivos — assim, ao clonar o projeto em outro computador, a árvore inteira já nasce pronta.

## 2. Governança de Repositório (`.gitignore` antes de dados e dependências)
- **Decisão:** Criar o `.gitignore` antes de baixar qualquer dado ou instalar bibliotecas, bloqueando `.venv/`, `data/raw/*` (preservando apenas `.gitkeep`), `.env` e arquivos pesados de modelo (`.pkl`, `.joblib`, `.h5`, `.pt`, `.safetensors`).
- **Por quê:**
  - Evita poluir o histórico do Git com arquivos grandes ou binários (que inflam o repositório permanentemente mesmo após exclusão posterior).
  - Impede vazamento acidental de credenciais (`.env`).
  - Segue a arquitetura do portfólio: código e documentação no GitHub; artefatos pesados de modelo (quando existirem em projetos futuros) no Hugging Face Hub.

## 3. Portabilidade entre Computadores (`.venv` com Python 3.11 + `pathlib`)
- **Decisão:** Criar ambiente virtual isolado (`.venv`) usando **Python 3.11** (instalação oficial dedicada) em vez do ambiente base do Anaconda (Python 3.13), e usar exclusivamente caminhos relativos com `pathlib` em todo código Python e notebook.
- **Por quê:**
  - Isolar dependências por projeto evita conflitos de versão entre diferentes projetos do portfólio ("funciona na minha máquina").
  - O Python 3.11 possui maturidade máxima de *wheels* pré-compilados no ecossistema de Ciência de Dados no Windows (DuckDB, PyArrow, SciPy, Pandas, Statsmodels), evitando falhas de compilação comuns em versões recém-lançadas.
  - Usar `pathlib` com caminhos relativos a partir da raiz do projeto garante que o repositório rode em qualquer PC (Windows, Linux ou GitHub Actions) sem alterar uma única linha de código.

## 4. Escolha da Stack Analítica (Parquet + DuckDB + Testes de Hipótese)
- **Decisão:** Trabalhar com dados reais do OpenDATASUS (SRAG) em formato **Parquet**, consultados via **SQL analítico no DuckDB** dentro do Python, complementados por **testes estatísticos de hipótese**.
- **Por quê:**
  - **Parquet** é um formato colunar comprimido que preserva tipos de dados e permite *projection pushdown* (ler apenas as colunas necessárias), reduzindo drasticamente memória e tempo de leitura em comparação a CSVs grandes.
  - **DuckDB** é um motor SQL analítico (OLAP) *in-process*: roda direto no Python sem precisar configurar servidor de banco, executa agregações, `WINDOW FUNCTIONS` e filtros diretamente sobre arquivos Parquet e espelha padrões de Data Warehouses modernos (BigQuery, Snowflake, Redshift).
  - **Testes estatísticos de hipótese** garantem que diferenças observadas em sazonalidade e tempo de permanência em UTI não sejam apenas ruído amostral, permitindo traduzir achados em recomendações confiáveis de capacidade hospitalar e gestão de leitos.

## 5. Gestão de Dependências (`requirements.txt` enxuto + `truststore`)
- **Decisão:** Registrar em `requirements.txt` apenas as **11 dependências diretas** do projeto com versões exatas testadas (`requests`, `truststore`, `pyarrow`, `duckdb`, `pandas`, `scipy`, `statsmodels`, `matplotlib`, `seaborn`, `ipykernel`, `jupyter`), em vez de despejar todo o `pip freeze`, e utilizar `truststore` (e `pip --use-feature=truststore`) para HTTPS.
- **Por quê:**
  - Um `requirements.txt` focado nas dependências diretas facilita leitura por recrutadores, manutenção e portabilidade entre Windows e Linux (evitando travar pacotes específicos de sistema operacional como `pywinpty` ou `colorama`).
  - Em ambientes Windows com inspeção TLS corporativa/antivírus, o bundle padrão `certifi` do Python pode rejeitar cadeias de certificados válidas instaladas no sistema operacional. Usar `truststore` delega a verificação ao repositório nativo de certificados do SO — mantendo **segurança TLS ativa** (`verify=True`), nunca recorrendo à prática insegura de desabilitar verificação SSL.

## 6. Ingestão Resiliente, Atômica e Rastreável (`src/download_data.py`)
- **Decisão:** Implementar script portátil em `src/download_data.py` usando exclusivamente `pathlib` (caminhos relativos), descoberta dinâmica das URLs oficiais vigentes no Portal de Dados Abertos do SUS (API CKAN → página oficial do dataset → fallback S3 validado), download em *streaming* (blocos de 1 MiB) com escrita atômica (`.part` → rename final) e log de proveniência em `data/raw/metadata_coleta.json` (URL exata, timestamp UTC e SHA-256).
- **Por quê:**
  - Os arquivos Parquet do SRAG recebem sufixos de data no S3 do Ministério da Saúde (ex.: `INFLUD23-23-03-2026.parquet`); descobrir a URL dinamicamente evita quebra por `404` quando novas revisões forem publicadas.
  - A escrita atômica garante que uma queda de internet no meio do download nunca deixe um arquivo Parquet corrompido em `data/raw/`.
  - O script é **idempotente**: não refaz download de arquivos já presentes localmente salvo se `--force` for informado.

## 7. Recorte 2023–2024 e Achados Iniciais de Validação via DuckDB
- **Decisão:** Iniciar a análise com dois ciclos anuais completos pós-pico pandêmico (**2023 e 2024**), validando integridade e schema diretamente sobre os Parquets via DuckDB antes de qualquer modelagem.
- **Achados da validação (base coletada em `INFLUD23/24-23-03-2026.parquet`):**
  - **Volume:** `279.453` registros em 2023 (`22,12 MB`) e `267.986` em 2024 (`21,22 MB`), totalizando **`547.439` notificações** em apenas `43,34 MB`.
  - **Consistência de schema:** `194` colunas idênticas e `0` divergências de tipo entre 2023 e 2024; campos de data (`DT_NOTIFIC`, `DT_SIN_PRI`, `DT_INTERNA`, `DT_ENTUTI`, `DT_SAIDUTI`, `DT_EVOLUCA`) já vêm tipados nativamente como `TIMESTAMP`.
  - **Alerta de qualidade já mapeado para a EDA:** das `149.887` internações em UTI (`75.007` em 2023 + `74.880` em 2024), `90.791` (~60,6%) possuem `DT_ENTUTI` e `DT_SAIDUTI` completas. Na Etapa 3 investigaremos se os ~39,4% ausentes têm padrão sistemático (ex.: óbito rápido, transferência ou preenchimento desigual por UF/mês) para evitar viés nas conclusões estatísticas.

## 8. Camada SQL Analítica Modular (`src/config.py` + `src/sql_queries.py`) e Base Tratada em Parquet ZSTD
- **Decisão:** Centralizar caminhos relativos (`pathlib`), constantes de limpeza e dicionários oficiais do SIVEP-Gripe em `src/config.py`, e encapsular todo o ETL e consultas analíticas DuckDB (CTEs + `WINDOW FUNCTIONS`: média móvel 3m, `LAG` MoM/YoY, índice sazonal por partição, `DENSE_RANK` de picos e `PERCENTILE_CONT`) em `src/sql_queries.py`, exportando `data/processed/srag_hospitalar_2023_2024.parquet` com compressão ZSTD.
- **Por quê:**
  - Mantém os notebooks (`01_eda.ipynb`, `02_model.ipynb`) limpos e focados em storytelling/decisão, enquanto a lógica SQL permanece reutilizável, versionável e testável em `src/`.
  - A validação por *whitelist* em consultas parametrizadas (`ALLOWED_GROUP_COLUMNS`) previne injeção SQL.
  - Selecionar apenas as colunas analíticas relevantes e comprimir com ZSTD reduziu o armazenamento de `43,34 MB` (bruto, 194 colunas) para **`7,08 MB`** (`523.554` hospitalizados com flags de auditoria).

## 9. Regras Explícitas de Limpeza e Preservação de Flags de Auditoria
- **Decisão:** Nunca descartar anomalias silenciosamente — criar flags booleanas explícitas na base tratada (`flag_dt_interna_valida`, `flag_interna_antes_sintomas`, `flag_idade_valida`, `flag_uti_datas_completas`, `flag_uti_ano_invalido`, `flag_uti_outlier_extremo`, `flag_uti_valida`).
- **Principais correções aplicadas e auditadas:**
  - **Normalização de idade (`TP_IDADE` + `NU_IDADE_N`):** conversão obrigatória de dias (`'1'` → `/365.25`), meses (`'2'` → `/12`) e anos (`'3'`), evitando o erro clássico de confundir lactentes em meses com crianças em anos; apenas `15` registros (`<0,01%`) apresentaram idade negativa/implausível.
  - **Datas de internação (`DT_INTERNA`):** `515.323` (`98,43%`) são válidas em `2023-01-01` a `2024-12-31`; foram auditados `7.108` nulos (`1,36%`), `1.123` datas fora da janela/erros de digitação (incluindo anos `2102` a `7202`) e `5.058` casos (`0,97%`) com internação anterior ao início dos sintomas (possível infecção nosocomial/digitação).
  - **Permanência em UTI (`dias_uti_limpo`):** intervalo clínico-operacional `0 <= dias_uti <= 180` com `DT_ENTUTI` entre `2023-01-01` e `2025-03-31`, removendo `29` erros de ano na entrada (`2020/2021`) e `42` outliers acima de 180 dias (até `997 dias`, típico erro "+1 ano" na digitação da saída), preservando **`90.146` internações em UTI** (`99,92%` das fichas com ambas as datas).

## 10. Diagnóstico de Viés nos ~39,1% de Datas de UTI Ausentes (`EVOLUCAO` e `SG_UF`)
- **Achado por desfecho (`EVOLUCAO`):** entre casos **encerrados**, a completude é muito estável — **Cura (`63,94%`)**, **Óbito por SRAG (`65,96%`)** e **Óbito outras causas (`64,10%`)**. A ausência concentra-se em fichas **sem encerramento (`9,48%` completas)** e **ignoradas (`23,06%`)**, indicando censura administrativa à direita (falta de digitação da data de saída) e **não** viés severo de sobrevivência entre cura e óbito.
- **Achado por geografia (`SG_UF`):** há **forte viés regional de preenchimento** — **Sul (`82,56%`)**, **DF (`94,51%`)** e **PR (`92,46%`)** contrastam com **Nordeste (`44,91%`)**, **Norte (`47,11%`)**, **AC (`18,83%`)** e **PE (`20,53%`)**.
- **Consequência metodológica para a Etapa 4:** além do panorama nacional, todos os testes de permanência em UTI serão **estratificados por macrorregião** e acompanhados de análise de sensibilidade por completude estadual, evitando atribuir ao Brasil inteiro um padrão dominado por Sul/Sudeste.

## 11. Governança de `data/processed/*.parquet` no `.gitignore`
- **Decisão:** Bloquear `data/processed/*.parquet` no `.gitignore` (mantendo apenas `data/processed/.gitkeep` e eventuais tabelas-resumo leves em CSV).
- **Por quê:** A base limpa (`7,08 MB`, `523.554` hospitalizações, `38` colunas em ZSTD) é 100% determinística e reconstruída em ~2 segundos via `python -m src.sql_queries` a partir de `data/raw/`. Evitar binários intermediários no Git mantém o histórico enxuto, rápido para clonar em qualquer computador e aderente às boas práticas de Engenharia de Dados.

## 12. Inferência Não Paramétrica, Tamanhos de Efeito e Bootstrap (`src/stats_tests.py`)
- **Decisão:** Usar testes não paramétricos (**Kruskal-Wallis**, **Mann-Whitney U**), **Qui-quadrado de independência**, correção de **Holm-Bonferroni** para múltiplos testes, medidas explícitas de **tamanho de efeito** ($\varepsilon^2$, *Cliff's delta* exato a partir de $U$, *Cramér's V*) e **IC 95% via bootstrap (2.000 reamostragens em lotes)**.
- **Por quê:**
  - O diagnóstico formal rejeita normalidade com folga (`assimetria = +4,28`, `curtose = +29,18`, Shapiro-Wilk `W = 0,628`, `p = 7,3e-74`), invalidando ANOVA/teste-t clássicos.
  - Em amostras grandes (`N = 90.146` internações em UTI), diferenças clinicamente irrelevantes geram `p < 0,001`. Reportar **tamanho de efeito** junto ao p-valor ajustado separa relevância estatística de relevância operacional (ex.: H1 tem `p = 3,1e-18`, mas *Cliff's delta* máximo de `0,042` — negligível individualmente).
  - O bootstrap vetorizado em lotes (`batch_size = 200`) calcula 2.000 reamostragens sem alocar centenas de megabytes em RAM.

## 13. Dimensionamento de Leitos-Dia (Média vs Mediana) e Refinamento Científico de H1, H2 e H3
- **Média vs Mediana em capacidade hospitalar (H1):** A **mediana (`5–6 dias`)** descreve o paciente típico (robusta à cauda longa), mas pela **linearidade da esperança** o consumo total de **leitos-dia** é $\text{Volume UTI} \times \text{Média LOS}$. Aplicando o teto operacional de **85% de ocupação**, o Outono exige **`+1.154` leitos ativos de UTI (+65,4%)** frente ao Verão (`2.918` vs `1.764`), e a decomposição logarítmica prova que **`92,1%`** do choque vem do volume (`+59,0%`) e **`7,9%`** da permanência (`+4,0%`).
- **Sensibilidade ao viés geográfico (H2):** Não houve correlação significativa entre completude estadual e permanência média (**Spearman $\rho = +0{,}097$, $p = 0{,}630$**), e a pós-estratificação pelo volume real de UTI de cada UF deslocou a média Brasil em apenas **`-0,043 dias` (~1 hora)**. Ainda assim, no corte $\ge 60\%$ de completude apenas **RR** representa o Norte, reforçando transparência metodológica.
- **Refinamento do risco competitivo em idosos (H3):** Ao estratificar `60–79` vs `80+` anos por desfecho, descobrimos que adultos `40+` que vão a óbito ficam **mais** tempo em UTI que os curados (`+1` a `+2` dias na mediana), e que `80+` ficam `1` dia a menos na mediana (`~2,2–2,4` dias a menos na média) **tanto** entre curados quanto entre óbitos — refutando a hipótese simplista de que o encurtamento seria causado apenas por óbito precoce.

## 14. Testes Automatizados com Base Sintética e CI no GitHub Actions (`tests/test_pipeline.py` + `.github/workflows/ci.yml`)
- **Decisão:** Construir uma suíte `pytest` com uma mini-base sintética em Parquet gerada em `tmp_path` (incluindo anomalias controladas: não hospitalizados, data de internação absurda, idade negativa em meses, UTI sem saída e outlier `>180 dias`) e executá-la automaticamente no GitHub Actions em Python 3.11 a cada `push`/`pull_request`.
- **Por quê:**
  - Evita baixar ~43 MB do servidor governamental a cada commit no CI (o que tornaria os testes lentos e frágeis a instabilidades externas).
  - Garante regressão zero na camada SQL (DuckDB), na proteção por *whitelist* contra SQL injection, nas fórmulas estatísticas (*Cliff's delta* exato, correção de Holm, decomposição logarítmica somando 100%) e na **regra de portabilidade** (teste explícito garantindo ausência de caminhos fixos `C:\Users` em `src/`).




