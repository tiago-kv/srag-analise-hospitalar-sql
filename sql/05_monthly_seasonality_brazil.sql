-- Serie mensal Brasil (2023-2024): media movel 3m, MoM, YoY, indice sazonal e percentis de UTI.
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
