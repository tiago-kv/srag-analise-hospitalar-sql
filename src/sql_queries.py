"""Camada SQL analítica via DuckDB (CTEs + WINDOW FUNCTIONS) sobre Parquets do OpenDATASUS.

Todas as consultas utilizam caminhos relativos resolvidos via ``pathlib`` em
``src.config``, permitindo execução idêntica em qualquer computador ou CI.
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
    VALID_END_DATE,
    VALID_START_DATE,
    VALID_UTI_ENTRY_MAX_DATE,
)


def get_connection() -> duckdb.DuckDBPyConnection:
    """Abre conexão DuckDB in-memory para consultas OLAP sobre arquivos Parquet."""
    return duckdb.connect(database=":memory:")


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
    raw_posix = raw_glob.as_posix()
    out_posix = output_path.as_posix()

    etl_sql = f"""
    COPY (
        WITH base_bruta AS (
            SELECT
                CASE
                    WHEN filename LIKE '%2023%' THEN 2023
                    WHEN filename LIKE '%2024%' THEN 2024
                    ELSE NULL
                END AS ano_arquivo,
                CAST(DT_NOTIFIC AS DATE) AS dt_notific,
                CAST(DT_SIN_PRI AS DATE) AS dt_sin_pri,
                CAST(DT_INTERNA AS DATE) AS dt_interna,
                CAST(DT_ENTUTI AS DATE) AS dt_entuti,
                CAST(DT_SAIDUTI AS DATE) AS dt_saiduti,
                CAST(DT_EVOLUCA AS DATE) AS dt_evoluca,
                TRIM(SG_UF) AS sg_uf,
                TRIM(SG_UF_INTE) AS sg_uf_inte,
                TRIM(CS_SEXO) AS cs_sexo,
                TRIM(TP_IDADE) AS tp_idade,
                CAST(NU_IDADE_N AS DOUBLE) AS nu_idade_n,
                CAST(CLASSI_FIN AS INTEGER) AS classi_fin,
                TRIM(EVOLUCAO) AS evolucao,
                TRIM(UTI) AS uti
            FROM read_parquet('{raw_posix}', filename=true, union_by_name=true)
            WHERE TRIM(HOSPITAL) = '1'
        ),
        enriquecida AS (
            SELECT
                *,
                -- Normalização da idade para anos considerando TP_IDADE (1=dias, 2=meses, 3=anos)
                CASE
                    WHEN nu_idade_n IS NULL OR nu_idade_n < 0 THEN NULL
                    WHEN tp_idade = '1' AND nu_idade_n <= 31 THEN ROUND(nu_idade_n / 365.25, 4)
                    WHEN tp_idade = '2' AND nu_idade_n <= 24 THEN ROUND(nu_idade_n / 12.0, 4)
                    WHEN tp_idade = '3' AND nu_idade_n <= {MAX_AGE_YEARS} THEN nu_idade_n
                    ELSE NULL
                END AS idade_anos,
                -- Macrorregião IBGE via SG_UF
                CASE
                    WHEN sg_uf IN ('AC','AP','AM','PA','RO','RR','TO') THEN 'Norte'
                    WHEN sg_uf IN ('AL','BA','CE','MA','PB','PE','PI','RN','SE') THEN 'Nordeste'
                    WHEN sg_uf IN ('DF','GO','MT','MS') THEN 'Centro-Oeste'
                    WHEN sg_uf IN ('ES','MG','RJ','SP') THEN 'Sudeste'
                    WHEN sg_uf IN ('PR','RS','SC') THEN 'Sul'
                    ELSE 'Não informada'
                END AS regiao,
                -- Classificação etiológica oficial SIVEP-Gripe
                CASE classi_fin
                    WHEN 1 THEN 'Influenza'
                    WHEN 2 THEN 'Outro vírus respiratório'
                    WHEN 3 THEN 'Outro agente etiológico'
                    WHEN 4 THEN 'SRAG não especificado'
                    WHEN 5 THEN 'COVID-19'
                    ELSE 'Sem classificação'
                END AS etiologia,
                -- Desfecho clínico oficial SIVEP-Gripe
                CASE evolucao
                    WHEN '1' THEN 'Cura'
                    WHEN '2' THEN 'Óbito por SRAG'
                    WHEN '3' THEN 'Óbito outras causas'
                    WHEN '9' THEN 'Ignorado'
                    ELSE 'Sem encerramento (NULL)'
                END AS desfecho,
                -- Indicadores de UTI e padrão de preenchimento das datas
                (uti = '1') AS teve_uti,
                CASE
                    WHEN uti <> '1' OR uti IS NULL THEN 'nao_uti'
                    WHEN dt_entuti IS NOT NULL AND dt_saiduti IS NOT NULL THEN 'ambas_datas'
                    WHEN dt_entuti IS NOT NULL AND dt_saiduti IS NULL THEN 'so_entrada'
                    WHEN dt_entuti IS NULL AND dt_saiduti IS NOT NULL THEN 'so_saida'
                    ELSE 'nenhuma_data'
                END AS padrao_datas_uti,
                CASE
                    WHEN uti = '1' AND dt_entuti IS NOT NULL AND dt_saiduti IS NOT NULL
                    THEN DATEDIFF('day', dt_entuti, dt_saiduti)
                    ELSE NULL
                END AS dias_uti_bruto,
                -- Flags explícitas de auditoria de datas
                (dt_interna BETWEEN DATE '{VALID_START_DATE}' AND DATE '{VALID_END_DATE}') AS flag_dt_interna_valida,
                (dt_interna IS NOT NULL AND dt_sin_pri IS NOT NULL AND dt_interna < dt_sin_pri) AS flag_interna_antes_sintomas,
                (uti = '1' AND dt_entuti IS NOT NULL AND dt_saiduti IS NOT NULL) AS flag_uti_datas_completas,
                (
                    uti = '1'
                    AND dt_entuti IS NOT NULL
                    AND (dt_entuti < DATE '{VALID_START_DATE}' OR dt_entuti > DATE '{VALID_UTI_ENTRY_MAX_DATE}')
                ) AS flag_uti_ano_invalido
            FROM base_bruta
        ),
        final AS (
            SELECT
                ano_arquivo,
                dt_notific,
                dt_sin_pri,
                dt_interna,
                dt_entuti,
                dt_saiduti,
                dt_evoluca,
                EXTRACT(YEAR FROM dt_interna)::INTEGER AS ano_interna,
                EXTRACT(MONTH FROM dt_interna)::INTEGER AS mes_interna,
                CASE
                    WHEN flag_dt_interna_valida
                    THEN STRFTIME(dt_interna, '%Y-%m')
                    ELSE NULL
                END AS ano_mes_interna,
                -- Estação meteorológica (Hemisfério Sul) pela data de internação válida
                CASE
                    WHEN NOT flag_dt_interna_valida THEN NULL
                    WHEN EXTRACT(MONTH FROM dt_interna) IN (12, 1, 2) THEN 'Verão'
                    WHEN EXTRACT(MONTH FROM dt_interna) IN (3, 4, 5) THEN 'Outono'
                    WHEN EXTRACT(MONTH FROM dt_interna) IN (6, 7, 8) THEN 'Inverno'
                    ELSE 'Primavera'
                END AS estacao_interna,
                EXTRACT(YEAR FROM dt_sin_pri)::INTEGER AS ano_sin_pri,
                EXTRACT(MONTH FROM dt_sin_pri)::INTEGER AS mes_sin_pri,
                STRFTIME(dt_sin_pri, '%Y-%m') AS ano_mes_sin_pri,
                sg_uf,
                sg_uf_inte,
                regiao,
                cs_sexo,
                tp_idade,
                nu_idade_n,
                idade_anos,
                (idade_anos IS NOT NULL) AS flag_idade_valida,
                CASE
                    WHEN idade_anos IS NULL THEN 'Não informada/Inválida'
                    WHEN idade_anos < 1 THEN '<1 ano'
                    WHEN idade_anos < 5 THEN '1-4 anos'
                    WHEN idade_anos < 18 THEN '5-17 anos'
                    WHEN idade_anos < 40 THEN '18-39 anos'
                    WHEN idade_anos < 60 THEN '40-59 anos'
                    WHEN idade_anos < 80 THEN '60-79 anos'
                    ELSE '80+ anos'
                END AS faixa_etaria,
                classi_fin,
                etiologia,
                evolucao,
                desfecho,
                uti,
                teve_uti,
                padrao_datas_uti,
                dias_uti_bruto,
                (dias_uti_bruto IS NOT NULL AND dias_uti_bruto > {MAX_UTI_DAYS}) AS flag_uti_outlier_extremo,
                (
                    teve_uti
                    AND flag_uti_datas_completas
                    AND NOT flag_uti_ano_invalido
                    AND dias_uti_bruto BETWEEN 0 AND {MAX_UTI_DAYS}
                ) AS flag_uti_valida,
                CASE
                    WHEN teve_uti
                         AND flag_uti_datas_completas
                         AND NOT flag_uti_ano_invalido
                         AND dias_uti_bruto BETWEEN 0 AND {MAX_UTI_DAYS}
                    THEN dias_uti_bruto
                    ELSE NULL
                END AS dias_uti_limpo,
                flag_dt_interna_valida,
                flag_interna_antes_sintomas,
                flag_uti_datas_completas,
                flag_uti_ano_invalido
            FROM enriquecida
        )
        SELECT * FROM final
    ) TO '{out_posix}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """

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
    raw_posix = raw_glob.as_posix()
    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    WITH bruto AS (
        SELECT
            COUNT(*) AS total_notificacoes_brutas,
            SUM(CASE WHEN TRIM(HOSPITAL) = '1' THEN 1 ELSE 0 END) AS hospitalizados
        FROM read_parquet('{raw_posix}', union_by_name=true)
    ),
    proc AS (
        SELECT
            COUNT(*) AS n_hospitalizados,
            SUM(CASE WHEN flag_dt_interna_valida THEN 1 ELSE 0 END) AS dt_interna_valida_2023_2024,
            SUM(CASE WHEN dt_interna IS NULL THEN 1 ELSE 0 END) AS dt_interna_nula,
            SUM(CASE WHEN dt_interna IS NOT NULL AND NOT flag_dt_interna_valida THEN 1 ELSE 0 END) AS dt_interna_fora_janela_ou_absurda,
            SUM(CASE WHEN flag_interna_antes_sintomas THEN 1 ELSE 0 END) AS dt_interna_antes_sintomas,
            SUM(CASE WHEN NOT flag_idade_valida THEN 1 ELSE 0 END) AS idade_invalida_ou_nula,
            SUM(CASE WHEN sg_uf IS NULL THEN 1 ELSE 0 END) AS sg_uf_nula,
            SUM(CASE WHEN teve_uti THEN 1 ELSE 0 END) AS total_uti,
            SUM(CASE WHEN teve_uti AND flag_uti_datas_completas THEN 1 ELSE 0 END) AS uti_datas_completas,
            SUM(CASE WHEN teve_uti AND NOT flag_uti_datas_completas THEN 1 ELSE 0 END) AS uti_datas_incompletas,
            SUM(CASE WHEN teve_uti AND flag_uti_datas_completas AND flag_uti_ano_invalido THEN 1 ELSE 0 END) AS uti_ano_entrada_invalido,
            SUM(CASE WHEN teve_uti AND flag_uti_outlier_extremo THEN 1 ELSE 0 END) AS uti_outlier_acima_180d,
            SUM(CASE WHEN flag_uti_valida THEN 1 ELSE 0 END) AS uti_validas_para_permanencia
        FROM read_parquet('{proc_posix}')
    )
    SELECT 'Notificações brutas SRAG (2023-2024)' AS metrica, total_notificacoes_brutas AS registros, 100.0 AS pct_referencia FROM bruto
    UNION ALL
    SELECT 'Hospitalizados (HOSPITAL = 1)', hospitalizados, ROUND(100.0 * hospitalizados / total_notificacoes_brutas, 2) FROM bruto
    UNION ALL
    SELECT 'Internações com DT_INTERNA válida (2023-2024)', dt_interna_valida_2023_2024, ROUND(100.0 * dt_interna_valida_2023_2024 / n_hospitalizados, 2) FROM proc
    UNION ALL
    SELECT 'DT_INTERNA nula (entre hospitalizados)', dt_interna_nula, ROUND(100.0 * dt_interna_nula / n_hospitalizados, 2) FROM proc
    UNION ALL
    SELECT 'DT_INTERNA fora de 2023-2024 / erro digitação', dt_interna_fora_janela_ou_absurda, ROUND(100.0 * dt_interna_fora_janela_ou_absurda / n_hospitalizados, 2) FROM proc
    UNION ALL
    SELECT 'DT_INTERNA anterior a DT_SIN_PRI (nosocomial/digitação)', dt_interna_antes_sintomas, ROUND(100.0 * dt_interna_antes_sintomas / n_hospitalizados, 2) FROM proc
    UNION ALL
    SELECT 'Idade inválida/negativa ou fora do intervalo', idade_invalida_ou_nula, ROUND(100.0 * idade_invalida_ou_nula / n_hospitalizados, 2) FROM proc
    UNION ALL
    SELECT 'SG_UF ausente (entre hospitalizados)', sg_uf_nula, ROUND(100.0 * sg_uf_nula / n_hospitalizados, 2) FROM proc
    UNION ALL
    SELECT 'Internações em UTI (UTI = 1, % sobre hospitalizados)', total_uti, ROUND(100.0 * total_uti / n_hospitalizados, 2) FROM proc
    UNION ALL
    SELECT 'UTI com DT_ENTUTI e DT_SAIDUTI completas (% sobre UTI)', uti_datas_completas, ROUND(100.0 * uti_datas_completas / total_uti, 2) FROM proc
    UNION ALL
    SELECT 'UTI com datas incompletas (% sobre UTI)', uti_datas_incompletas, ROUND(100.0 * uti_datas_incompletas / total_uti, 2) FROM proc
    UNION ALL
    SELECT 'UTI com ano de entrada fora da janela (% sobre UTI)', uti_ano_entrada_invalido, ROUND(100.0 * uti_ano_entrada_invalido / total_uti, 2) FROM proc
    UNION ALL
    SELECT 'UTI com permanência > 180 dias / outlier (% sobre UTI)', uti_outlier_acima_180d, ROUND(100.0 * uti_outlier_acima_180d / total_uti, 2) FROM proc
    UNION ALL
    SELECT 'UTI válidas para análise de permanência (% sobre UTI)', uti_validas_para_permanencia, ROUND(100.0 * uti_validas_para_permanencia / total_uti, 2) FROM proc;
    """
    return con.execute(sql).df()


def query_uti_missingness_by_evolucao(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Investiga viés nos ~39% de datas de UTI ausentes por desfecho (EVOLUCAO)."""
    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    WITH uti_por_desfecho AS (
        SELECT
            desfecho,
            COUNT(*) AS total_uti,
            SUM(CASE WHEN padrao_datas_uti = 'ambas_datas' THEN 1 ELSE 0 END) AS ambas_datas,
            SUM(CASE WHEN padrao_datas_uti = 'so_entrada' THEN 1 ELSE 0 END) AS so_entrada,
            SUM(CASE WHEN padrao_datas_uti = 'so_saida' THEN 1 ELSE 0 END) AS so_saida,
            SUM(CASE WHEN padrao_datas_uti = 'nenhuma_data' THEN 1 ELSE 0 END) AS nenhuma_data
        FROM read_parquet('{proc_posix}')
        WHERE teve_uti
        GROUP BY desfecho
    )
    SELECT
        desfecho,
        total_uti,
        ROUND(100.0 * total_uti / SUM(total_uti) OVER (), 2) AS pct_do_total_uti,
        ambas_datas,
        so_entrada,
        so_saida,
        nenhuma_data,
        ROUND(100.0 * ambas_datas / total_uti, 2) AS pct_completas,
        ROUND(100.0 * (total_uti - ambas_datas) / total_uti, 2) AS pct_incompletas,
        ROUND(
            100.0 * ambas_datas / total_uti
            - 100.0 * SUM(ambas_datas) OVER () / SUM(total_uti) OVER (),
            2
        ) AS desvio_pp_media_nacional
    FROM uti_por_desfecho
    ORDER BY total_uti DESC;
    """
    return con.execute(sql).df()


def query_uti_missingness_by_uf(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Audita completude das datas de UTI por SG_UF e macrorregião com ranking via WINDOW FUNCTIONS."""
    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    WITH uti_por_uf AS (
        SELECT
            sg_uf,
            regiao,
            COUNT(*) AS total_uti,
            SUM(CASE WHEN flag_uti_datas_completas THEN 1 ELSE 0 END) AS datas_completas,
            SUM(CASE WHEN padrao_datas_uti = 'so_entrada' THEN 1 ELSE 0 END) AS so_entrada,
            SUM(CASE WHEN flag_uti_valida THEN 1 ELSE 0 END) AS uti_validas
        FROM read_parquet('{proc_posix}')
        WHERE teve_uti AND sg_uf IS NOT NULL
        GROUP BY sg_uf, regiao
    )
    SELECT
        sg_uf,
        regiao,
        total_uti,
        datas_completas,
        so_entrada,
        uti_validas,
        ROUND(100.0 * datas_completas / total_uti, 2) AS pct_completas,
        ROUND(
            100.0 * datas_completas / total_uti
            - 100.0 * SUM(datas_completas) OVER () / SUM(total_uti) OVER (),
            2
        ) AS desvio_pp_brasil,
        ROUND(
            100.0 * SUM(datas_completas) OVER (PARTITION BY regiao)
            / SUM(total_uti) OVER (PARTITION BY regiao),
            2
        ) AS pct_completas_regiao,
        DENSE_RANK() OVER (ORDER BY (1.0 * datas_completas / total_uti) ASC) AS rank_menor_completude
    FROM uti_por_uf
    ORDER BY pct_completas ASC, total_uti DESC;
    """
    return con.execute(sql).df()


def query_monthly_seasonality_brazil(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Série mensal Brasil (2023-2024) com média móvel, MoM, YoY e índice sazonal via WINDOW FUNCTIONS."""
    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    WITH mensal AS (
        SELECT
            ano_interna AS ano,
            mes_interna AS mes,
            ano_mes_interna AS ano_mes,
            COUNT(*) AS internacoes,
            SUM(CASE WHEN teve_uti THEN 1 ELSE 0 END) AS internacoes_uti,
            SUM(CASE WHEN evolucao = '2' THEN 1 ELSE 0 END) AS obitos_srag,
            ROUND(
                PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY dias_uti_limpo)
                FILTER (WHERE flag_uti_valida),
                2
            ) AS mediana_dias_uti,
            ROUND(
                PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY dias_uti_limpo)
                FILTER (WHERE flag_uti_valida),
                2
            ) AS p90_dias_uti,
            ROUND(AVG(dias_uti_limpo) FILTER (WHERE flag_uti_valida), 2) AS media_dias_uti
        FROM read_parquet('{proc_posix}')
        WHERE flag_dt_interna_valida
        GROUP BY ano_interna, mes_interna, ano_mes_interna
    )
    SELECT
        ano,
        mes,
        ano_mes,
        internacoes,
        internacoes_uti,
        ROUND(100.0 * internacoes_uti / internacoes, 2) AS taxa_uti_pct,
        ROUND(100.0 * obitos_srag / internacoes, 2) AS taxa_obito_srag_pct,
        ROUND(
            AVG(internacoes) OVER (
                ORDER BY ano_mes
                ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
            ),
            1
        ) AS media_movel_3m,
        ROUND(
            100.0 * (internacoes - LAG(internacoes, 1) OVER (ORDER BY ano_mes))
            / NULLIF(LAG(internacoes, 1) OVER (ORDER BY ano_mes), 0),
            2
        ) AS var_mom_pct,
        ROUND(
            100.0 * (internacoes - LAG(internacoes, 12) OVER (ORDER BY ano_mes))
            / NULLIF(LAG(internacoes, 12) OVER (ORDER BY ano_mes), 0),
            2
        ) AS var_yoy_pct,
        ROUND(
            internacoes / AVG(internacoes) OVER (PARTITION BY ano),
            3
        ) AS indice_sazonal_ano,
        mediana_dias_uti,
        media_dias_uti,
        p90_dias_uti
    FROM mensal
    ORDER BY ano_mes;
    """
    return con.execute(sql).df()


def query_regional_seasonality(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Sazonalidade mensal por macrorregião com índice sazonal regional e ranking de picos."""
    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    WITH reg_mensal AS (
        SELECT
            regiao,
            ano_interna AS ano,
            mes_interna AS mes,
            ano_mes_interna AS ano_mes,
            COUNT(*) AS internacoes,
            SUM(CASE WHEN teve_uti THEN 1 ELSE 0 END) AS internacoes_uti,
            ROUND(
                PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY dias_uti_limpo)
                FILTER (WHERE flag_uti_valida),
                2
            ) AS mediana_dias_uti
        FROM read_parquet('{proc_posix}')
        WHERE flag_dt_interna_valida AND regiao <> 'Não informada'
        GROUP BY regiao, ano_interna, mes_interna, ano_mes_interna
    )
    SELECT
        regiao,
        ano,
        mes,
        ano_mes,
        internacoes,
        internacoes_uti,
        ROUND(100.0 * internacoes_uti / internacoes, 2) AS taxa_uti_pct,
        ROUND(
            100.0 * internacoes / SUM(internacoes) OVER (PARTITION BY ano_mes),
            2
        ) AS share_brasil_mes_pct,
        ROUND(
            internacoes / AVG(internacoes) OVER (PARTITION BY regiao, ano),
            3
        ) AS indice_sazonal_regiao,
        DENSE_RANK() OVER (
            PARTITION BY regiao, ano
            ORDER BY internacoes DESC
        ) AS rank_pico_ano,
        mediana_dias_uti
    FROM reg_mensal
    ORDER BY regiao, ano_mes;
    """
    return con.execute(sql).df()


def query_seasonality_by_etiology(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Série mensal por etiologia (CLASSI_FIN) com participação percentual via WINDOW FUNCTION."""
    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    WITH etio_mensal AS (
        SELECT
            ano_mes_interna AS ano_mes,
            etiologia,
            COUNT(*) AS internacoes,
            SUM(CASE WHEN teve_uti THEN 1 ELSE 0 END) AS internacoes_uti
        FROM read_parquet('{proc_posix}')
        WHERE flag_dt_interna_valida
        GROUP BY ano_mes_interna, etiologia
    )
    SELECT
        ano_mes,
        etiologia,
        internacoes,
        internacoes_uti,
        ROUND(
            100.0 * internacoes / SUM(internacoes) OVER (PARTITION BY ano_mes),
            2
        ) AS share_mes_pct
    FROM etio_mensal
    ORDER BY ano_mes, internacoes DESC;
    """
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

    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    WITH global_ref AS (
        SELECT
            PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY dias_uti_limpo) AS mediana_brasil
        FROM read_parquet('{proc_posix}')
        WHERE flag_uti_valida
    ),
    agrupado AS (
        SELECT
            CAST({group_col} AS VARCHAR) AS grupo,
            COUNT(*) AS n_uti_validas,
            ROUND(AVG(dias_uti_limpo), 2) AS media_dias,
            ROUND(STDDEV_SAMP(dias_uti_limpo), 2) AS dp_dias,
            ROUND(PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY dias_uti_limpo), 2) AS p25_dias,
            ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY dias_uti_limpo), 2) AS mediana_dias,
            ROUND(PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY dias_uti_limpo), 2) AS p75_dias,
            ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY dias_uti_limpo), 2) AS p90_dias,
            ROUND(100.0 * SUM(CASE WHEN evolucao = '2' THEN 1 ELSE 0 END) / COUNT(*), 2) AS taxa_obito_srag_pct
        FROM read_parquet('{proc_posix}')
        WHERE flag_uti_valida
          AND {group_col} IS NOT NULL
          AND CAST({group_col} AS VARCHAR) NOT IN ('Não informada', 'Não informada/Inválida')
        GROUP BY {group_col}
    )
    SELECT
        a.grupo,
        a.n_uti_validas,
        ROUND(100.0 * a.n_uti_validas / SUM(a.n_uti_validas) OVER (), 2) AS share_pct,
        a.media_dias,
        a.dp_dias,
        a.p25_dias,
        a.mediana_dias,
        a.p75_dias,
        ROUND(a.p75_dias - a.p25_dias, 2) AS iqr_dias,
        a.p90_dias,
        ROUND(a.mediana_dias - g.mediana_brasil, 2) AS dif_mediana_brasil,
        a.taxa_obito_srag_pct
    FROM agrupado a
    CROSS JOIN global_ref g
    ORDER BY a.mediana_dias DESC, a.n_uti_validas DESC;
    """
    return con.execute(sql).df()


def query_uti_valid_records(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
) -> pd.DataFrame:
    """Retorna registros válidos de permanência em UTI (apenas colunas necessárias) para visualização/testes."""
    proc_posix = _ensure_processed_exists(processed_path)

    sql = f"""
    SELECT
        ano_interna,
        mes_interna,
        ano_mes_interna,
        estacao_interna,
        sg_uf,
        regiao,
        faixa_etaria,
        idade_anos,
        etiologia,
        desfecho,
        dias_uti_limpo
    FROM read_parquet('{proc_posix}')
    WHERE flag_uti_valida
    """
    return con.execute(sql).df()


if __name__ == "__main__":
    out = build_processed_dataset()
    size_mb = out.stat().st_size / 1e6
    print(f"Base tratada gerada com sucesso: {out.relative_to(out.parents[2]).as_posix()} ({size_mb:.2f} MB)")
