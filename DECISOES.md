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

