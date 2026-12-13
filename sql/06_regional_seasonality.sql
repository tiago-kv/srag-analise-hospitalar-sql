-- Sazonalidade mensal por macrorregiao com indice sazonal regional e ranking de picos.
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
