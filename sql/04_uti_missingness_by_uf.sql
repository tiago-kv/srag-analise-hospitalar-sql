-- Completude das datas de UTI por UF e macrorregiao com ranking via WINDOW FUNCTIONS.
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
