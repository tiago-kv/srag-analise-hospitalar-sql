-- Auditoria de qualidade dos dados: comparativo bruto -> base tratada.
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
