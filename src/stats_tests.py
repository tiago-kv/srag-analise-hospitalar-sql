"""Motor estatístico inferencial e análise de capacidade hospitalar (SRAG 2023–2024).

Implementa testes não paramétricos (Kruskal-Wallis, Mann-Whitney U), Qui-quadrado
de independência, correção de Holm para múltiplos testes, tamanhos de efeito
(epsilon², Cliff's delta, Cramér's V), intervalos de confiança via bootstrap (95%)
para medianas/médias, análise de sensibilidade por completude estadual e cálculo
de demanda de leitos-dia de UTI.
"""

from __future__ import annotations

import calendar
from itertools import combinations
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

from src.config import (
    ESTACOES_ORDEM,
    FAIXAS_ETARIAS_ORDEM,
    PROCESSED_PARQUET_PATH,
    REGIOES_ORDEM,
)
from src.sql_queries import query_uti_missingness_by_uf


# ---------------------------------------------------------------------------
# Utilitários estatísticos reutilizáveis
# ---------------------------------------------------------------------------


def classify_epsilon_sq(eps_sq: float) -> str:
    """Classifica magnitude de epsilon² (Kruskal-Wallis)."""
    if eps_sq < 0.01:
        return "negligível"
    if eps_sq < 0.06:
        return "pequeno"
    if eps_sq < 0.14:
        return "médio"
    return "grande"


def classify_cliffs_delta(delta: float) -> str:
    """Classifica magnitude de Cliff's delta (Romano et al., 2006)."""
    ad = abs(delta)
    if ad < 0.147:
        return "negligível"
    if ad < 0.330:
        return "pequeno"
    if ad < 0.474:
        return "médio"
    return "grande"


def classify_cramers_v(v: float, df_min: int) -> str:
    """Classifica magnitude de Cramér's V ajustada por df_min = min(r-1, c-1)."""
    # Limiares clássicos de Cohen (1988) escalados por sqrt(df_min)
    scale = max(1, min(df_min, 5))
    small = 0.10 / np.sqrt(scale)
    medium = 0.30 / np.sqrt(scale)
    large = 0.50 / np.sqrt(scale)
    if v < small:
        return "negligível"
    if v < medium:
        return "pequeno"
    if v < large:
        return "médio"
    return "grande"


def bootstrap_ci_summary(
    values: np.ndarray | pd.Series,
    n_resamples: int = 2000,
    alpha: float = 0.05,
    seed: int = 42,
    batch_size: int = 200,
) -> dict[str, float]:
    """Calcula mediana, média, IQR, P90 e IC 95% via bootstrap em lotes (baixo uso de RAM)."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[~np.isnan(arr)]
    n = len(arr)
    if n == 0:
        raise ValueError("Série vazia para cálculo de bootstrap.")

    rng = np.random.default_rng(seed)
    boot_medians = np.empty(n_resamples, dtype=np.float64)
    boot_means = np.empty(n_resamples, dtype=np.float64)

    done = 0
    while done < n_resamples:
        b = min(batch_size, n_resamples - done)
        idx = rng.integers(0, n, size=(b, n), dtype=np.int32)
        sample = arr[idx]
        boot_medians[done : done + b] = np.median(sample, axis=1)
        boot_means[done : done + b] = np.mean(sample, axis=1)
        done += b

    lo_q = 100.0 * (alpha / 2.0)
    hi_q = 100.0 * (1.0 - alpha / 2.0)

    med_lo, med_hi = np.percentile(boot_medians, [lo_q, hi_q])
    mean_lo, mean_hi = np.percentile(boot_means, [lo_q, hi_q])
    p25, p50, p75, p90 = np.percentile(arr, [25, 50, 75, 90])

    return {
        "n": int(n),
        "mediana": float(p50),
        "mediana_ic_inf": float(med_lo),
        "mediana_ic_sup": float(med_hi),
        "media": float(np.mean(arr)),
        "media_ic_inf": float(mean_lo),
        "media_ic_sup": float(mean_hi),
        "p25": float(p25),
        "p75": float(p75),
        "iqr": float(p75 - p25),
        "p90": float(p90),
    }


def normality_diagnostic(values: np.ndarray | pd.Series, sample_size: int = 5000, seed: int = 42) -> dict[str, Any]:
    """Diagnostica assimetria, curtose e teste formal de normalidade (Shapiro-Wilk em subamostra + D'Agostino)."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[~np.isnan(arr)]
    rng = np.random.default_rng(seed)
    sub = rng.choice(arr, size=min(sample_size, len(arr)), replace=False)

    shapiro_stat, shapiro_p = stats.shapiro(sub)
    dagostino_stat, dagostino_p = stats.normaltest(arr)

    return {
        "n_total": int(len(arr)),
        "assimetria_skewness": float(stats.skew(arr)),
        "curtose_excesso": float(stats.kurtosis(arr)),
        "shapiro_w_amostra_5k": float(shapiro_stat),
        "shapiro_p": float(shapiro_p),
        "dagostino_k2": float(dagostino_stat),
        "dagostino_p": float(dagostino_p),
    }


def kruskal_wallis_with_effect(
    df: pd.DataFrame,
    group_col: str,
    value_col: str,
    group_order: list[str] | None = None,
) -> dict[str, Any]:
    """Executa Kruskal-Wallis H e calcula tamanho de efeito epsilon²."""
    clean = df[[group_col, value_col]].dropna()
    groups_names = (
        [g for g in group_order if g in set(clean[group_col])]
        if group_order
        else sorted(clean[group_col].unique().tolist())
    )
    arrays = [clean.loc[clean[group_col] == g, value_col].to_numpy() for g in groups_names]
    h_stat, p_val = stats.kruskal(*arrays)
    n_total = sum(len(a) for a in arrays)
    k = len(arrays)
    eps_sq = max(0.0, float((h_stat - k + 1) / (n_total - k)))

    return {
        "variavel_grupo": group_col,
        "k_grupos": int(k),
        "n_total": int(n_total),
        "h_stat": float(h_stat),
        "p_valor": float(p_val),
        "epsilon_sq": eps_sq,
        "magnitude_efeito": classify_epsilon_sq(eps_sq),
    }


def pairwise_mannwhitney_holm(
    df: pd.DataFrame,
    group_col: str,
    value_col: str,
    group_order: list[str] | None = None,
) -> pd.DataFrame:
    """Executa Mann-Whitney U par a par com correção de Holm e Cliff's delta exato."""
    clean = df[[group_col, value_col]].dropna()
    groups_names = (
        [g for g in group_order if g in set(clean[group_col])]
        if group_order
        else sorted(clean[group_col].unique().tolist())
    )
    arrays = {g: clean.loc[clean[group_col] == g, value_col].to_numpy() for g in groups_names}

    rows: list[dict[str, Any]] = []
    for g1, g2 in combinations(groups_names, 2):
        x, y = arrays[g1], arrays[g2]
        n1, n2 = len(x), len(y)
        res = stats.mannwhitneyu(x, y, alternative="two-sided")
        cliffs_delta = float((2.0 * res.statistic) / (n1 * n2) - 1.0)
        rows.append(
            {
                "grupo_1": g1,
                "grupo_2": g2,
                "n_1": n1,
                "n_2": n2,
                "mediana_1": float(np.median(x)),
                "mediana_2": float(np.median(y)),
                "dif_mediana_g1_g2": float(np.median(x) - np.median(y)),
                "media_1": float(np.mean(x)),
                "media_2": float(np.mean(y)),
                "dif_media_g1_g2": float(np.mean(x) - np.mean(y)),
                "u_stat": float(res.statistic),
                "p_bruto": float(res.pvalue),
                "cliffs_delta": cliffs_delta,
                "magnitude_efeito": classify_cliffs_delta(cliffs_delta),
            }
        )

    out = pd.DataFrame(rows)
    if not out.empty:
        reject, p_adj, _, _ = multipletests(out["p_bruto"], alpha=0.05, method="holm")
        out["p_holm"] = p_adj
        out["sig_holm_005"] = reject
        out = out.sort_values(
            by=["cliffs_delta"], key=lambda s: s.abs(), ascending=False
        ).reset_index(drop=True)
    return out


def chi2_independence_with_cramers_v(
    contingency: pd.DataFrame,
) -> dict[str, Any]:
    """Executa teste Qui-quadrado de independência e calcula Cramér's V."""
    chi2, p_val, dof, _ = stats.chi2_contingency(contingency)
    n = int(contingency.to_numpy().sum())
    r, c = contingency.shape
    df_min = min(r - 1, c - 1)
    cramers_v = float(np.sqrt(chi2 / (n * df_min))) if df_min > 0 else 0.0
    return {
        "n_total": n,
        "linhas": r,
        "colunas": c,
        "chi2": float(chi2),
        "dof": int(dof),
        "p_valor": float(p_val),
        "cramers_v": cramers_v,
        "magnitude_efeito": classify_cramers_v(cramers_v, df_min),
    }


def summarize_groups_with_bootstrap(
    df: pd.DataFrame,
    group_col: str,
    value_col: str,
    group_order: list[str] | None = None,
    n_resamples: int = 2000,
    seed: int = 42,
) -> pd.DataFrame:
    """Gera tabela de resumo por grupo com IC 95% via bootstrap para mediana e média."""
    clean = df[[group_col, value_col]].dropna()
    groups = (
        [g for g in group_order if g in set(clean[group_col])]
        if group_order
        else sorted(clean[group_col].unique().tolist())
    )
    rows = []
    for i, g in enumerate(groups):
        vals = clean.loc[clean[group_col] == g, value_col].to_numpy()
        s = bootstrap_ci_summary(vals, n_resamples=n_resamples, seed=seed + i)
        s["grupo"] = g
        rows.append(s)
    cols = [
        "grupo",
        "n",
        "mediana",
        "mediana_ic_inf",
        "mediana_ic_sup",
        "media",
        "media_ic_inf",
        "media_ic_sup",
        "p25",
        "p75",
        "iqr",
        "p90",
    ]
    return pd.DataFrame(rows)[cols]


# ---------------------------------------------------------------------------
# H1: Sazonalidade, Permanência em UTI e Choque Duplo de Leitos-Dia
# ---------------------------------------------------------------------------


def compute_uti_bed_days_demand(
    con: duckdb.DuckDBPyConnection,
    processed_path: Path = PROCESSED_PARQUET_PATH,
    target_occupancy: float = 0.85,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, float]]:
    """Calcula demanda mensal e sazonal de leitos-dia de UTI e decompõe o Choque Duplo.

    Observação metodológica: pela linearidade da esperança, a demanda agregada de
    leitos-dia é estimada por ``internacoes_uti_totais * media_dias_uti``, enquanto
    a ``mediana_dias_uti`` descreve a permanência típica do paciente individual.
    """
    proc_posix = processed_path.as_posix()

    sql_monthly = f"""
    SELECT
        ano_interna AS ano,
        mes_interna AS mes,
        ano_mes_interna AS ano_mes,
        estacao_interna AS estacao,
        COUNT(*) AS internacoes_hosp,
        SUM(CASE WHEN teve_uti THEN 1 ELSE 0 END) AS internacoes_uti_totais,
        SUM(CASE WHEN flag_uti_valida THEN 1 ELSE 0 END) AS uti_validas,
        AVG(dias_uti_limpo) FILTER (WHERE flag_uti_valida) AS media_dias_uti,
        PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY dias_uti_limpo)
            FILTER (WHERE flag_uti_valida) AS mediana_dias_uti,
        PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY dias_uti_limpo)
            FILTER (WHERE flag_uti_valida) AS p90_dias_uti
    FROM read_parquet('{proc_posix}')
    WHERE flag_dt_interna_valida
    GROUP BY ano_interna, mes_interna, ano_mes_interna, estacao_interna
    ORDER BY ano_mes_interna;
    """
    monthly = con.execute(sql_monthly).df()
    monthly["dias_no_mes"] = [
        calendar.monthrange(int(a), int(m))[1]
        for a, m in zip(monthly["ano"], monthly["mes"])
    ]
    monthly["leitos_dia_estimados"] = (
        monthly["internacoes_uti_totais"] * monthly["media_dias_uti"]
    )
    monthly["leitos_simultaneos_ocupados"] = (
        monthly["leitos_dia_estimados"] / monthly["dias_no_mes"]
    )
    monthly["leitos_necessarios_85pct"] = (
        monthly["leitos_simultaneos_ocupados"] / target_occupancy
    )

    # Agregação sazonal (2023 + 2024 combinados, padronizando por dias-calendário da estação)
    seasonal = (
        monthly.groupby("estacao", as_index=False)
        .agg(
            dias_calendario=("dias_no_mes", "sum"),
            internacoes_hosp=("internacoes_hosp", "sum"),
            internacoes_uti_totais=("internacoes_uti_totais", "sum"),
            uti_validas=("uti_validas", "sum"),
            leitos_dia_estimados=("leitos_dia_estimados", "sum"),
        )
        .set_index("estacao")
        .reindex(ESTACOES_ORDEM)
        .reset_index()
    )
    seasonal["media_dias_uti_efetiva"] = (
        seasonal["leitos_dia_estimados"] / seasonal["internacoes_uti_totais"]
    )
    seasonal["uti_por_dia"] = (
        seasonal["internacoes_uti_totais"] / seasonal["dias_calendario"]
    )
    seasonal["leitos_simultaneos_ocupados"] = (
        seasonal["leitos_dia_estimados"] / seasonal["dias_calendario"]
    )
    seasonal["leitos_necessarios_85pct"] = (
        seasonal["leitos_simultaneos_ocupados"] / target_occupancy
    )

    # Decomposição exata do Choque Duplo: Outono vs Verão (padronizado por dia-calendário)
    outono = seasonal.loc[seasonal["estacao"] == "Outono"].iloc[0]
    verao = seasonal.loc[seasonal["estacao"] == "Verão"].iloc[0]

    razao_vol = float(outono["uti_por_dia"] / verao["uti_por_dia"])
    razao_los = float(outono["media_dias_uti_efetiva"] / verao["media_dias_uti_efetiva"])
    razao_total = float(outono["leitos_simultaneos_ocupados"] / verao["leitos_simultaneos_ocupados"])

    log_total = np.log(razao_total)
    share_volume_pct = float(100.0 * np.log(razao_vol) / log_total)
    share_los_pct = float(100.0 * np.log(razao_los) / log_total)

    # Pico mensal vs Vale mensal
    pico_row = monthly.loc[monthly["leitos_simultaneos_ocupados"].idxmax()]
    vale_row = monthly.loc[monthly["leitos_simultaneos_ocupados"].idxmin()]

    choque_duplo = {
        "outono_vs_verao_razao_leitos_dia_por_dia": razao_total,
        "outono_vs_verao_aumento_pct": float((razao_total - 1.0) * 100.0),
        "efeito_volume_razao": razao_vol,
        "efeito_volume_aumento_pct": float((razao_vol - 1.0) * 100.0),
        "efeito_permanencia_razao": razao_los,
        "efeito_permanencia_aumento_pct": float((razao_los - 1.0) * 100.0),
        "contribuicao_volume_pct": share_volume_pct,
        "contribuicao_permanencia_pct": share_los_pct,
        "leitos_extras_85pct_outono_vs_verao": float(
            outono["leitos_necessarios_85pct"] - verao["leitos_necessarios_85pct"]
        ),
        "mes_pico": str(pico_row["ano_mes"]),
        "leitos_85pct_mes_pico": float(pico_row["leitos_necessarios_85pct"]),
        "mes_vale": str(vale_row["ano_mes"]),
        "leitos_85pct_mes_vale": float(vale_row["leitos_necessarios_85pct"]),
        "razao_pico_vs_vale": float(
            pico_row["leitos_necessarios_85pct"] / vale_row["leitos_necessarios_85pct"]
        ),
    }
    return monthly, seasonal, choque_duplo


# ---------------------------------------------------------------------------
# H2: Desigualdade Regional + Sensibilidade por Completude da UF
# ---------------------------------------------------------------------------


def compute_regional_sensitivity(
    con: duckdb.DuckDBPyConnection,
    uti_df: pd.DataFrame,
    processed_path: Path = PROCESSED_PARQUET_PATH,
    completeness_threshold: float = 60.0,
    n_resamples: int = 2000,
) -> dict[str, Any]:
    """Avalia robustez da desigualdade regional frente ao viés de completude estadual."""
    uf_miss = query_uti_missingness_by_uf(con, processed_path=processed_path)
    proc_posix = processed_path.as_posix()

    # Métricas de permanência por UF para correlação de Spearman com completude
    uf_los = con.execute(
        f"""
        SELECT
            sg_uf,
            COUNT(*) AS n_uti_validas,
            AVG(dias_uti_limpo) AS media_dias_uti,
            PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY dias_uti_limpo) AS mediana_dias_uti,
            PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY dias_uti_limpo) AS p90_dias_uti
        FROM read_parquet('{proc_posix}')
        WHERE flag_uti_valida AND sg_uf IS NOT NULL
        GROUP BY sg_uf
        """
    ).df()
    uf_panel = uf_miss.merge(uf_los, on="sg_uf", how="inner")

    rho_med, p_med = stats.spearmanr(uf_panel["pct_completas"], uf_panel["mediana_dias_uti"])
    rho_mean, p_mean = stats.spearmanr(uf_panel["pct_completas"], uf_panel["media_dias_uti"])

    # Subconjunto de alta completude (UFs >= threshold%)
    high_comp_ufs = set(
        uf_panel.loc[uf_panel["pct_completas"] >= completeness_threshold, "sg_uf"]
    )
    uti_all = uti_df[uti_df["regiao"].isin(REGIOES_ORDEM)].copy()
    uti_high = uti_all[uti_all["sg_uf"].isin(high_comp_ufs)].copy()

    summary_all = summarize_groups_with_bootstrap(
        uti_all, "regiao", "dias_uti_limpo", group_order=REGIOES_ORDEM, n_resamples=n_resamples
    )
    summary_high = summarize_groups_with_bootstrap(
        uti_high, "regiao", "dias_uti_limpo", group_order=REGIOES_ORDEM, n_resamples=n_resamples
    )

    kw_all = kruskal_wallis_with_effect(uti_all, "regiao", "dias_uti_limpo", REGIOES_ORDEM)
    kw_high = kruskal_wallis_with_effect(uti_high, "regiao", "dias_uti_limpo", REGIOES_ORDEM)
    pw_all = pairwise_mannwhitney_holm(uti_all, "regiao", "dias_uti_limpo", REGIOES_ORDEM)

    # Pós-estratificação: média Brasil bruta vs reponderada pelo volume REAL de UTI de cada UF
    media_brasil_bruta = float(uti_all["dias_uti_limpo"].mean())
    media_brasil_reponderada_uf = float(
        np.average(uf_panel["media_dias_uti"], weights=uf_panel["total_uti"])
    )

    return {
        "uf_panel": uf_panel,
        "high_completeness_threshold": completeness_threshold,
        "n_ufs_alta_completude": len(high_comp_ufs),
        "ufs_alta_completude": sorted(high_comp_ufs),
        "spearman_completude_vs_mediana": {"rho": float(rho_med), "p_valor": float(p_med)},
        "spearman_completude_vs_media": {"rho": float(rho_mean), "p_valor": float(p_mean)},
        "summary_all": summary_all,
        "summary_high_completeness": summary_high,
        "kw_all": kw_all,
        "kw_high_completeness": kw_high,
        "pairwise_all": pw_all,
        "media_brasil_bruta": media_brasil_bruta,
        "media_brasil_reponderada_uf": media_brasil_reponderada_uf,
        "vies_estimado_dias": float(media_brasil_bruta - media_brasil_reponderada_uf),
    }


# ---------------------------------------------------------------------------
# H3: Etiologia (CLASSI_FIN) e Risco Competitivo por Idade × Desfecho
# ---------------------------------------------------------------------------


def compute_etiology_and_competing_risk(
    con: duckdb.DuckDBPyConnection,
    uti_df: pd.DataFrame,
    processed_path: Path = PROCESSED_PARQUET_PATH,
    n_resamples: int = 2000,
) -> dict[str, Any]:
    """Executa testes de etiologia (Qui-quadrado + Kruskal-Wallis) e risco competitivo por idade."""
    proc_posix = processed_path.as_posix()

    # 1. Tabela de contingência: Etiologia x Uso de UTI (entre hospitalizados com UTI='1' ou '2')
    ct_uti_raw = con.execute(
        f"""
        SELECT
            etiologia,
            SUM(CASE WHEN uti = '1' THEN 1 ELSE 0 END) AS uti_sim,
            SUM(CASE WHEN uti = '2' THEN 1 ELSE 0 END) AS uti_nao
        FROM read_parquet('{proc_posix}')
        WHERE uti IN ('1', '2') AND etiologia <> 'Sem classificação'
        GROUP BY etiologia
        ORDER BY uti_sim DESC
        """
    ).df().set_index("etiologia")
    chi2_etio_uti = chi2_independence_with_cramers_v(ct_uti_raw)
    ct_uti_raw["total"] = ct_uti_raw["uti_sim"] + ct_uti_raw["uti_nao"]
    ct_uti_raw["taxa_uti_pct"] = (100.0 * ct_uti_raw["uti_sim"] / ct_uti_raw["total"]).round(2)

    # 2. Tabela de contingência: Etiologia x Óbito por SRAG na UTI (entre casos encerrados: Cura vs Óbito SRAG)
    ct_obito_raw = con.execute(
        f"""
        SELECT
            etiologia,
            SUM(CASE WHEN evolucao = '2' THEN 1 ELSE 0 END) AS obito_srag,
            SUM(CASE WHEN evolucao = '1' THEN 1 ELSE 0 END) AS cura
        FROM read_parquet('{proc_posix}')
        WHERE teve_uti AND evolucao IN ('1', '2') AND etiologia <> 'Sem classificação'
        GROUP BY etiologia
        ORDER BY (1.0 * obito_srag / (obito_srag + cura)) DESC
        """
    ).df().set_index("etiologia")
    chi2_etio_obito = chi2_independence_with_cramers_v(ct_obito_raw)
    ct_obito_raw["total_encerrados"] = ct_obito_raw["obito_srag"] + ct_obito_raw["cura"]
    ct_obito_raw["letalidade_uti_pct"] = (
        100.0 * ct_obito_raw["obito_srag"] / ct_obito_raw["total_encerrados"]
    ).round(2)

    # 3. Permanência em UTI por Etiologia (Kruskal-Wallis + Mann-Whitney Holm + bootstrap)
    etio_order = [
        "Outro agente etiológico",
        "SRAG não especificado",
        "COVID-19",
        "Influenza",
        "Outro vírus respiratório",
    ]
    uti_etio = uti_df[uti_df["etiologia"].isin(etio_order)].copy()
    kw_etio = kruskal_wallis_with_effect(uti_etio, "etiologia", "dias_uti_limpo", etio_order)
    pw_etio = pairwise_mannwhitney_holm(uti_etio, "etiologia", "dias_uti_limpo", etio_order)
    summary_etio = summarize_groups_with_bootstrap(
        uti_etio, "etiologia", "dias_uti_limpo", group_order=etio_order, n_resamples=n_resamples
    )

    # 4. Risco Competitivo: dentro de cada faixa etária, Cura vs Óbito por SRAG
    uti_comp = uti_df[
        uti_df["faixa_etaria"].isin(FAIXAS_ETARIAS_ORDEM)
        & uti_df["desfecho"].isin(["Cura", "Óbito por SRAG"])
    ].copy()

    comp_rows: list[dict[str, Any]] = []
    for i, faixa in enumerate(FAIXAS_ETARIAS_ORDEM):
        sub = uti_comp[uti_comp["faixa_etaria"] == faixa]
        cura = sub.loc[sub["desfecho"] == "Cura", "dias_uti_limpo"].to_numpy()
        obito = sub.loc[sub["desfecho"] == "Óbito por SRAG", "dias_uti_limpo"].to_numpy()

        b_cura = bootstrap_ci_summary(cura, n_resamples=n_resamples, seed=100 + i)
        b_obito = bootstrap_ci_summary(obito, n_resamples=n_resamples, seed=200 + i)
        mw = stats.mannwhitneyu(obito, cura, alternative="two-sided")
        delta = float((2.0 * mw.statistic) / (len(obito) * len(cura)) - 1.0)

        comp_rows.append(
            {
                "faixa_etaria": faixa,
                "n_cura": b_cura["n"],
                "mediana_cura": b_cura["mediana"],
                "cura_ic_inf": b_cura["mediana_ic_inf"],
                "cura_ic_sup": b_cura["mediana_ic_sup"],
                "media_cura": b_cura["media"],
                "n_obito": b_obito["n"],
                "mediana_obito": b_obito["mediana"],
                "obito_ic_inf": b_obito["mediana_ic_inf"],
                "obito_ic_sup": b_obito["mediana_ic_sup"],
                "media_obito": b_obito["media"],
                "dif_mediana_obito_menos_cura": b_obito["mediana"] - b_cura["mediana"],
                "dif_media_obito_menos_cura": b_obito["media"] - b_cura["media"],
                "letalidade_pct": round(100.0 * len(obito) / (len(obito) + len(cura)), 2),
                "p_bruto": float(mw.pvalue),
                "cliffs_delta_obito_vs_cura": delta,
                "magnitude_efeito": classify_cliffs_delta(delta),
            }
        )

    comp_df = pd.DataFrame(comp_rows)
    reject, p_adj, _, _ = multipletests(comp_df["p_bruto"], alpha=0.05, method="holm")
    comp_df["p_holm"] = p_adj
    comp_df["sig_holm_005"] = reject

    # 5. Teste direto do paradoxo 60-79 vs 80+ anos estratificado por desfecho
    idosos_rows = []
    for desfecho in ["Cura", "Óbito por SRAG"]:
        sub = uti_comp[uti_comp["desfecho"] == desfecho]
        g60 = sub.loc[sub["faixa_etaria"] == "60-79 anos", "dias_uti_limpo"].to_numpy()
        g80 = sub.loc[sub["faixa_etaria"] == "80+ anos", "dias_uti_limpo"].to_numpy()
        mw = stats.mannwhitneyu(g80, g60, alternative="two-sided")
        delta = float((2.0 * mw.statistic) / (len(g80) * len(g60)) - 1.0)
        idosos_rows.append(
            {
                "estrato_desfecho": desfecho,
                "n_60_79": len(g60),
                "mediana_60_79": float(np.median(g60)),
                "media_60_79": float(np.mean(g60)),
                "n_80_plus": len(g80),
                "mediana_80_plus": float(np.median(g80)),
                "media_80_plus": float(np.mean(g80)),
                "dif_mediana_80_vs_60": float(np.median(g80) - np.median(g60)),
                "dif_media_80_vs_60": float(np.mean(g80) - np.mean(g60)),
                "p_valor": float(mw.pvalue),
                "cliffs_delta_80_vs_60": delta,
                "magnitude_efeito": classify_cliffs_delta(delta),
            }
        )
    idosos_df = pd.DataFrame(idosos_rows)

    return {
        "ct_etiologia_uti": ct_uti_raw.reset_index(),
        "chi2_etiologia_uti": chi2_etio_uti,
        "ct_etiologia_obito": ct_obito_raw.reset_index(),
        "chi2_etiologia_obito": chi2_etio_obito,
        "kw_etiologia_los": kw_etio,
        "pairwise_etiologia_los": pw_etio,
        "summary_etiologia_los": summary_etio,
        "competing_risk_by_age": comp_df,
        "idosos_60_79_vs_80_plus": idosos_df,
    }
