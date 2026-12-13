-- ETL Bronze -> Silver: hospitalizados SRAG (2023-2024) com flags explicitas de auditoria.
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
            -- Normalizacao da idade para anos considerando TP_IDADE (1=dias, 2=meses, 3=anos)
            CASE
                WHEN nu_idade_n IS NULL OR nu_idade_n < 0 THEN NULL
                WHEN tp_idade = '1' AND nu_idade_n <= 31 THEN ROUND(nu_idade_n / 365.25, 4)
                WHEN tp_idade = '2' AND nu_idade_n <= 24 THEN ROUND(nu_idade_n / 12.0, 4)
                WHEN tp_idade = '3' AND nu_idade_n <= {max_age_years} THEN nu_idade_n
                ELSE NULL
            END AS idade_anos,
            -- Macrorregiao IBGE via SG_UF
            CASE
                WHEN sg_uf IN ('AC','AP','AM','PA','RO','RR','TO') THEN 'Norte'
                WHEN sg_uf IN ('AL','BA','CE','MA','PB','PE','PI','RN','SE') THEN 'Nordeste'
                WHEN sg_uf IN ('DF','GO','MT','MS') THEN 'Centro-Oeste'
                WHEN sg_uf IN ('ES','MG','RJ','SP') THEN 'Sudeste'
                WHEN sg_uf IN ('PR','RS','SC') THEN 'Sul'
                ELSE 'Não informada'
            END AS regiao,
            -- Classificacao etiologica oficial SIVEP-Gripe
            CASE classi_fin
                WHEN 1 THEN 'Influenza'
                WHEN 2 THEN 'Outro vírus respiratório'
                WHEN 3 THEN 'Outro agente etiológico'
                WHEN 4 THEN 'SRAG não especificado'
                WHEN 5 THEN 'COVID-19'
                ELSE 'Sem classificação'
            END AS etiologia,
            -- Desfecho clinico oficial SIVEP-Gripe
            CASE evolucao
                WHEN '1' THEN 'Cura'
                WHEN '2' THEN 'Óbito por SRAG'
                WHEN '3' THEN 'Óbito outras causas'
                WHEN '9' THEN 'Ignorado'
                ELSE 'Sem encerramento (NULL)'
            END AS desfecho,
            -- Indicadores de UTI e padrao de preenchimento das datas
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
            -- Flags explicitas de auditoria de datas
            (dt_interna BETWEEN DATE '{valid_start_date}' AND DATE '{valid_end_date}') AS flag_dt_interna_valida,
            (dt_interna IS NOT NULL AND dt_sin_pri IS NOT NULL AND dt_interna < dt_sin_pri) AS flag_interna_antes_sintomas,
            (uti = '1' AND dt_entuti IS NOT NULL AND dt_saiduti IS NOT NULL) AS flag_uti_datas_completas,
            (
                uti = '1'
                AND dt_entuti IS NOT NULL
                AND (dt_entuti < DATE '{valid_start_date}' OR dt_entuti > DATE '{valid_uti_entry_max_date}')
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
            -- Estacao meteorologica (Hemisferio Sul) pela data de internacao valida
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
            (dias_uti_bruto IS NOT NULL AND dias_uti_bruto > {max_uti_days}) AS flag_uti_outlier_extremo,
            (
                teve_uti
                AND flag_uti_datas_completas
                AND NOT flag_uti_ano_invalido
                AND dias_uti_bruto BETWEEN 0 AND {max_uti_days}
            ) AS flag_uti_valida,
            CASE
                WHEN teve_uti
                     AND flag_uti_datas_completas
                     AND NOT flag_uti_ano_invalido
                     AND dias_uti_bruto BETWEEN 0 AND {max_uti_days}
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
