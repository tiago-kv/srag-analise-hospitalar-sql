-- Serie mensal por etiologia (CLASSI_FIN) com participacao percentual via WINDOW FUNCTION.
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
