"""Camada SQL analítica via DuckDB (CTEs + WINDOW FUNCTIONS) sobre Parquets do OpenDATASUS.

As consultas ficam versionadas em arquivos ``.sql`` dedicados na pasta ``sql/`` e são
carregadas usando caminhos relativos resolvidos via ``pathlib`` em ``src.config``.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from src.config import (
    MAX_AGE_YEARS,
    MAX_UTI_DAYS,
    PROCESSED_DATA_DIR,
    PROCESSED_PARQUET_PATH,
    RAW_PARQUET_GLOB,
    SQL_DIR,
    VALID_END_DATE,
    VALID_START_DATE,
    VALID_UTI_ENTRY_MAX_DATE,
)


def get_connection() -> duckdb.DuckDBPyConnection:
    """Abre conexão DuckDB in-memory para consultas OLAP sobre arquivos Parquet."""
    return duckdb.connect(database=":memory:")


def _load_sql(filename: str, **params: object) -> str:
    """Lê um arquivo SQL em ``SQL_DIR`` e aplica parâmetros nomeados."""
    sql_path = SQL_DIR / filename
    template = sql_path.read_text(encoding="utf-8")
    return template.format(**params) if params else template


def _ensure_processed_exists(processed_path: Path = PROCESSED_PARQUET_PATH) -> str:
    if not processed_path.exists():
        raise FileNotFoundError(
            f"Base tratada não encontrada em {processed_path.name}. "
            "Execute build_processed_dataset() primeiro."
        )
    return processed_path.as_posix()


def build_processed_dataset(
    raw_glob: Path = RAW_PARQUET_GLOB,
    output_path: Path = PROCESSED_PARQUET_PATH,
) -> Path:
    """Constrói a base analítica limpa (hospitalizados SRAG 2023-2024) em Parquet via DuckDB.

    Preserva flags explícitas de auditoria para que nenhuma exclusão ocorra de forma
    silenciosa e a qualidade dos dados possa ser inspecionada a qualquer momento.
    """
    PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)
    etl_sql = _load_sql(
        "01_etl_silver.sql",
        raw_posix=raw_glob.as_posix(),
        out_posix=output_path.as_posix(),
        max_age_years=MAX_AGE_YEARS,
        max_uti_days=MAX_UTI_DAYS,
        valid_start_date=VALID_START_DATE,
        valid_end_date=VALID_END_DATE,
        valid_uti_entry_max_date=VALID_UTI_ENTRY_MAX_DATE,
    )

    con = get_connection()
    try:
        con.execute(etl_sql)
    finally:
        con.close()

    return output_path


def query_raw_to_clean_audit(
    con: duckdb.DuckDBPyConnection,
    raw_glob: Path = RAW_PARQUET_GLOB,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Resumo executivo de auditoria de qualidade dos dados (bruto -> base limpa)."""
    sql = _load_sql(
        "02_raw_to_clean_audit.sql",
        raw_posix=raw_glob.as_posix(),
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


def query_uti_missingness_by_evolucao(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Investiga viés nos ~39% de datas de UTI ausentes por desfecho (EVOLUCAO)."""
    sql = _load_sql(
        "03_uti_missingness_by_evolucao.sql",
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


def query_uti_missingness_by_uf(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Audita completude das datas de UTI por SG_UF e macrorregião com ranking via WINDOW FUNCTIONS."""
    sql = _load_sql(
        "04_uti_missingness_by_uf.sql",
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


def query_monthly_seasonality_brazil(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Série mensal Brasil (2023-2024) com média móvel, MoM, YoY e índice sazonal via WINDOW FUNCTIONS."""
    sql = _load_sql(
        "05_monthly_seasonality_brazil.sql",
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


def query_regional_seasonality(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Sazonalidade mensal por macrorregião com índice sazonal regional e ranking de picos."""
    sql = _load_sql(
        "06_regional_seasonality.sql",
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


def query_seasonality_by_etiology(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Série mensal por etiologia (CLASSI_FIN) com participação percentual via WINDOW FUNCTION."""
    sql = _load_sql(
        "07_seasonality_by_etiology.sql",
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


ALLOWED_GROUP_COLUMNS = {
    "regiao",
    "estacao_interna",
    "etiologia",
    "faixa_etaria",
    "ano_interna",
    "desfecho",
    "sg_uf",
}


def query_uti_los_by_group(
    con: duckdb.DuckDBPyConnection,
    group_col: str,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Resumo estatístico da permanência em UTI (mediana, IQR, P90, média) por dimensão."""
    if group_col not in ALLOWED_GROUP_COLUMNS:
        raise ValueError(
            f"Coluna '{group_col}' não permitida. Use uma de: {sorted(ALLOWED_GROUP_COLUMNS)}"
        )

    sql = _load_sql(
        "08_uti_los_by_group.sql",
        group_col=group_col,
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


def query_uti_valid_records(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Retorna registros válidos de permanência em UTI (apenas colunas necessárias) para visualização/testes."""
    sql = _load_sql(
        "09_uti_valid_records.sql",
        proc_posix=_ensure_processed_exists(processed_path),
    )
    return con.execute(sql).df()


if __name__ == "__main__":
    out = build_processed_dataset()
    size_mb = out.stat().st_size / 1e6
    print(f"Base tratada gerada com sucesso: {out.relative_to(out.parents[2]).as_posix()} ({size_mb:.2f} MB)")
