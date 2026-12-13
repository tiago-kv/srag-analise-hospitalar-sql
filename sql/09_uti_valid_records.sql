-- Registros validos de permanencia em UTI (projection pushdown nas colunas necessarias).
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
WHERE flag_uti_valida;
