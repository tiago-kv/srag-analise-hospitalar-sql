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
