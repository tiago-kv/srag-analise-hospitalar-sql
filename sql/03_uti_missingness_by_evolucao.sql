-- Auditoria de completude das datas de UTI por desfecho clinico (EVOLUCAO).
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
