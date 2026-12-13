-- Resumo estatistico da permanencia em UTI (mediana, IQR, P90, media) por dimensao.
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
