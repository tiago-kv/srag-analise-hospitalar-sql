"""Testes automatizados do pipeline SQL (DuckDB) e estatístico com base sintética leve.

Permite validar toda a lógica de limpeza, flags de auditoria, consultas analíticas
e testes de hipótese em segundos (inclusive no GitHub Actions), sem depender do
download dos arquivos brutos de ~43 MB do OpenDATASUS.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config import PROJECT_ROOT
from src.sql_queries import (
    build_processed_dataset,
    get_connection,
    query_monthly_seasonality_brazil,
    query_raw_to_clean_audit,
    query_regional_seasonality,
    query_seasonality_by_etiology,
    query_uti_los_by_group,
    query_uti_missingness_by_evolucao,
    query_uti_missingness_by_uf,
    query_uti_valid_records,
)
from src.stats_tests import (
    bootstrap_ci_summary,
    chi2_independence_with_cramers_v,
    compute_etiology_and_competing_risk,
    compute_regional_sensitivity,
    compute_uti_bed_days_demand,
    kruskal_wallis_with_effect,
    pairwise_mannwhitney_holm,
)


@pytest.fixture()
def synthetic_srag_parquets(tmp_path: Path) -> tuple[Path, Path]:
    """Cria mini-base sintética em Parquet (2023 e 2024) cobrindo casos normais e anomalias."""
    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    raw_dir.mkdir(parents=True)
    proc_dir.mkdir(parents=True)

    rows_2023 = []
    rows_2024 = []

    # Perfis representativos em 5 macrorregiões, estações e etiologias
    specs = [
        # (uf, mes, tp_idade, nu_idade, classi_fin, evolucao, uti, dias_uti, n)
        ("SP", 1, "3", 70, 5, "1", "1", 4, 15),   # Verão, Sudeste, COVID Cura
        ("SP", 1, "3", 72, 5, "2", "1", 8, 10),   # Verão, Sudeste, COVID Óbito
        ("SP", 5, "2", 8, 2, "1", "1", 6, 25),    # Outono, Sudeste, <1 ano (8 meses!), VSR Cura
        ("SP", 5, "2", 6, 2, "2", "1", 4, 5),     # Outono, Sudeste, <1 ano VSR Óbito
        ("PR", 5, "3", 68, 1, "1", "1", 7, 18),   # Outono, Sul, Influenza Cura
        ("PR", 7, "3", 85, 5, "1", "1", 5, 12),   # Inverno, Sul, 80+ Cura
        ("PR", 7, "3", 86, 5, "2", "1", 7, 10),   # Inverno, Sul, 80+ Óbito
        ("AM", 5, "3", 50, 4, "1", "1", 10, 12),  # Outono, Norte, permanência maior
        ("AM", 5, "3", 50, 4, "1", "1", None, 4), # Outono, Norte, UTI só com entrada (75% completude)
        ("BA", 5, "3", 30, 1, "1", "1", 5, 12),   # Outono, Nordeste
        ("BA", 5, "3", 30, 1, "1", "1", None, 12),# Outono, Nordeste, UTI só com entrada (50% completude)
        ("DF", 10, "3", 45, 3, "1", "1", 9, 10),  # Primavera, Centro-Oeste, Outro agente
        ("DF", 10, "3", 45, 3, "2", "1", 12, 6),  # Primavera, Centro-Oeste, Outro agente Óbito
        ("SP", 4, "1", 20, 2, "1", "2", None, 15),  # Enfermaria (sem UTI), 20 dias de vida
        ("BA", 8, "3", 12, 4, "1", "2", None, 10),  # Enfermaria 5-17 anos
        ("PR", 3, "3", 3, 2, "1", "1", 4, 8),       # 1-4 anos Cura
        ("PR", 3, "3", 3, 2, "2", "1", 3, 4),       # 1-4 anos Óbito
        ("SP", 6, "3", 10, 4, "1", "1", 4, 8),      # 5-17 anos Cura
        ("SP", 6, "3", 10, 4, "2", "1", 4, 4),      # 5-17 anos Óbito
        ("DF", 2, "3", 28, 1, "1", "1", 5, 8),      # 18-39 anos Cura
        ("DF", 2, "3", 28, 1, "2", "1", 6, 4),      # 18-39 anos Óbito
    ]

    for year, bucket in [(2023, rows_2023), (2024, rows_2024)]:
        for uf, mes, tp_id, nu_id, cls_fin, evol, uti, d_uti, count in specs:
            dt_sin = datetime(year, mes, 10)
            dt_int = datetime(year, mes, 12)
            dt_ent = dt_int if uti == "1" else None
            dt_sai = (dt_ent + timedelta(days=d_uti)) if (uti == "1" and d_uti is not None) else None
            for _ in range(count):
                bucket.append(
                    {
                        "DT_NOTIFIC": dt_int,
                        "DT_SIN_PRI": dt_sin,
                        "DT_INTERNA": dt_int,
                        "DT_ENTUTI": dt_ent,
                        "DT_SAIDUTI": dt_sai,
                        "DT_EVOLUCA": dt_sai or (dt_int + timedelta(days=5)),
                        "SG_UF": uf,
                        "SG_UF_INTE": uf,
                        "CS_SEXO": "M",
                        "TP_IDADE": tp_id,
                        "NU_IDADE_N": float(nu_id),
                        "CLASSI_FIN": float(cls_fin),
                        "EVOLUCAO": evol,
                        "HOSPITAL": "1",
                        "UTI": uti,
                    }
                )

    # Anomalias controladas para validar regras de auditoria e limpeza em 2023
    anomalies = [
        # 1. Não hospitalizado (deve ser filtrado fora da base limpa)
        {
            "DT_NOTIFIC": datetime(2023, 5, 1),
            "DT_SIN_PRI": datetime(2023, 5, 1),
            "DT_INTERNA": None,
            "DT_ENTUTI": None,
            "DT_SAIDUTI": None,
            "DT_EVOLUCA": datetime(2023, 5, 3),
            "SG_UF": "SP",
            "SG_UF_INTE": "SP",
            "CS_SEXO": "F",
            "TP_IDADE": "3",
            "NU_IDADE_N": 40.0,
            "CLASSI_FIN": 4.0,
            "EVOLUCAO": "1",
            "HOSPITAL": "2",
            "UTI": "2",
        },
        # 2. Data de internação absurda (ano 7202) + UTI só com entrada (sem saída)
        {
            "DT_NOTIFIC": datetime(2023, 5, 5),
            "DT_SIN_PRI": datetime(2023, 5, 1),
            "DT_INTERNA": datetime(7202, 5, 5),
            "DT_ENTUTI": datetime(2023, 5, 6),
            "DT_SAIDUTI": None,
            "DT_EVOLUCA": None,
            "SG_UF": "AC",
            "SG_UF_INTE": "AC",
            "CS_SEXO": "F",
            "TP_IDADE": "3",
            "NU_IDADE_N": 55.0,
            "CLASSI_FIN": 5.0,
            "EVOLUCAO": None,
            "HOSPITAL": "1",
            "UTI": "1",
        },
        # 3. Outlier extremo de UTI (> 180 dias: erro "+1 ano" na saída = 370 dias)
        {
            "DT_NOTIFIC": datetime(2023, 6, 5),
            "DT_SIN_PRI": datetime(2023, 6, 1),
            "DT_INTERNA": datetime(2023, 6, 2),
            "DT_ENTUTI": datetime(2023, 6, 2),
            "DT_SAIDUTI": datetime(2024, 6, 6),
            "DT_EVOLUCA": datetime(2024, 6, 6),
            "SG_UF": "RJ",
            "SG_UF_INTE": "RJ",
            "CS_SEXO": "M",
            "TP_IDADE": "3",
            "NU_IDADE_N": 62.0,
            "CLASSI_FIN": 5.0,
            "EVOLUCAO": "1",
            "HOSPITAL": "1",
            "UTI": "1",
        },
        # 4. Idade negativa (TP_IDADE='2', NU_IDADE_N=-5) + internação antes de sintomas
        {
            "DT_NOTIFIC": datetime(2023, 4, 10),
            "DT_SIN_PRI": datetime(2023, 4, 15),
            "DT_INTERNA": datetime(2023, 4, 10),
            "DT_ENTUTI": None,
            "DT_SAIDUTI": None,
            "DT_EVOLUCA": datetime(2023, 4, 20),
            "SG_UF": "SP",
            "SG_UF_INTE": "SP",
            "CS_SEXO": "F",
            "TP_IDADE": "2",
            "NU_IDADE_N": -5.0,
            "CLASSI_FIN": 2.0,
            "EVOLUCAO": "1",
            "HOSPITAL": "1",
            "UTI": "2",
        },
    ]
    rows_2023.extend(anomalies)

    pd.DataFrame(rows_2023).to_parquet(raw_dir / "srag_2023.parquet", index=False)
    pd.DataFrame(rows_2024).to_parquet(raw_dir / "srag_2024.parquet", index=False)

    raw_glob = raw_dir / "srag_*.parquet"
    processed_path = proc_dir / "srag_hospitalar_2023_2024.parquet"
    build_processed_dataset(raw_glob=raw_glob, output_path=processed_path)
    return raw_glob, processed_path


# ---------------------------------------------------------------------------
# Testes de Engenharia, Limpeza e SQL Analítico (DuckDB)
# ---------------------------------------------------------------------------


def test_portability_no_hardcoded_user_paths():
    """Garante portabilidade: nenhum módulo em src/ pode fixar caminhos absolutos C:\\Users."""
    src_dir = PROJECT_ROOT / "src"
    for py_file in src_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "C:\\Users" not in text, f"Caminho absoluto detectado em {py_file.name}"
        assert "C:/Users" not in text, f"Caminho absoluto detectado em {py_file.name}"


def test_etl_cleaning_and_audit_flags(synthetic_srag_parquets):
    """Valida filtro HOSPITAL='1', normalização de TP_IDADE e flags explícitas de auditoria."""
    raw_glob, proc_path = synthetic_srag_parquets
    con = get_connection()
    try:
        df = con.execute(f"SELECT * FROM read_parquet('{proc_path.as_posix()}')").df()

        # 1 não hospitalizado foi removido; os 3 hospitalizados anômalos permanecem com flags
        assert len(df) == (212 * 2) + 3

        # Validação de TP_IDADE: 8 meses -> ~0.6667 anos (<1 ano); 20 dias -> <1 ano; -5 meses -> NULL
        bebes_meses = df[(df["tp_idade"] == "2") & (df["nu_idade_n"] == 8)]
        assert (bebes_meses["faixa_etaria"] == "<1 ano").all()
        assert np.isclose(bebes_meses["idade_anos"].iloc[0], 8 / 12, atol=1e-3)

        assert int((~df["flag_idade_valida"]).sum()) == 1
        assert int((~df["flag_dt_interna_valida"]).sum()) == 1
        assert int(df["flag_interna_antes_sintomas"].sum()) == 1
        assert int(df["flag_uti_outlier_extremo"].sum()) == 1

        # Outlier >180d e registro sem saída devem ter dias_uti_limpo = NaN
        assert df.loc[df["flag_uti_outlier_extremo"], "dias_uti_limpo"].isna().all()
        assert df.loc[df["padrao_datas_uti"] == "so_entrada", "dias_uti_limpo"].isna().all()

        # Auditoria consolidada roda sem erros
        audit = query_raw_to_clean_audit(con, raw_glob=raw_glob, processed_path=proc_path)
        assert not audit.empty
        assert len(audit) == 14
    finally:
        con.close()


def test_analytical_sql_queries_and_whitelist(synthetic_srag_parquets):
    """Valida queries com CTEs + WINDOW FUNCTIONS e proteção por whitelist."""
    _, proc_path = synthetic_srag_parquets
    con = get_connection()
    try:
        miss_evol = query_uti_missingness_by_evolucao(con, processed_path=proc_path)
        assert np.isclose(miss_evol["pct_do_total_uti"].sum(), 100.0, atol=0.1)

        miss_uf = query_uti_missingness_by_uf(con, processed_path=proc_path)
        assert "rank_menor_completude" in miss_uf.columns
        assert "AC" in set(miss_uf["sg_uf"])

        mensal = query_monthly_seasonality_brazil(con, processed_path=proc_path)
        assert {"media_movel_3m", "var_mom_pct", "var_yoy_pct", "indice_sazonal_ano"}.issubset(
            mensal.columns
        )

        reg = query_regional_seasonality(con, processed_path=proc_path)
        assert "rank_pico_ano" in reg.columns

        etio = query_seasonality_by_etiology(con, processed_path=proc_path)
        assert "share_mes_pct" in etio.columns

        los_reg = query_uti_los_by_group(con, "regiao", processed_path=proc_path)
        assert len(los_reg) == 5

        # Proteção contra SQL injection na coluna de agrupamento
        with pytest.raises(ValueError):
            query_uti_los_by_group(con, "regiao; DROP TABLE x", processed_path=proc_path)
    finally:
        con.close()


# ---------------------------------------------------------------------------
# Testes do Motor Estatístico (src/stats_tests.py)
# ---------------------------------------------------------------------------


def test_exact_cliffs_delta_and_holm_correction():
    """Verifica Cliff's delta exato (+1, -1, 0) e monotonicidade da correção de Holm."""
    df = pd.DataFrame(
        {
            "grupo": ["A"] * 20 + ["B"] * 20 + ["C"] * 20,
            "valor": list(range(100, 120)) + list(range(1, 21)) + list(range(1, 21)),
        }
    )
    pw = pairwise_mannwhitney_holm(df, "grupo", "valor", group_order=["A", "B", "C"])

    ab = pw[(pw["grupo_1"] == "A") & (pw["grupo_2"] == "B")].iloc[0]
    bc = pw[(pw["grupo_1"] == "B") & (pw["grupo_2"] == "C")].iloc[0]

    assert np.isclose(ab["cliffs_delta"], 1.0, atol=1e-9)
    assert bool(ab["sig_holm_005"]) is True
    assert np.isclose(bc["cliffs_delta"], 0.0, atol=1e-9)
    assert bool(bc["sig_holm_005"]) is False
    assert (pw["p_holm"] >= pw["p_bruto"] - 1e-12).all()


def test_bootstrap_kruskal_and_chi2_primitives():
    """Valida IC 95% via bootstrap determinístico, Kruskal-Wallis e Qui-quadrado."""
    vals = np.array([2, 3, 4, 5, 5, 6, 8, 12, 20, 30], dtype=float)
    s1 = bootstrap_ci_summary(vals, n_resamples=400, seed=42)
    s2 = bootstrap_ci_summary(vals, n_resamples=400, seed=42)

    assert s1 == s2
    assert s1["mediana_ic_inf"] <= s1["mediana"] <= s1["mediana_ic_sup"]
    assert s1["media_ic_inf"] <= s1["media"] <= s1["media_ic_sup"]

    df_kw = pd.DataFrame({"g": ["X"] * 30 + ["Y"] * 30, "v": [3.0] * 30 + [15.0] * 30})
    kw = kruskal_wallis_with_effect(df_kw, "g", "v")
    assert kw["p_valor"] < 1e-6
    assert kw["epsilon_sq"] > 0.5

    ct = pd.DataFrame([[90, 10], [10, 90]], index=["G1", "G2"], columns=["Sim", "Nao"])
    chi = chi2_independence_with_cramers_v(ct)
    assert chi["p_valor"] < 1e-6
    assert 0.7 < chi["cramers_v"] <= 1.0


def test_h1_h2_h3_end_to_end_on_synthetic_data(synthetic_srag_parquets):
    """Valida cálculo de leitos-dia, decomposição do choque duplo (soma 100%), H2 e H3."""
    _, proc_path = synthetic_srag_parquets
    con = get_connection()
    try:
        monthly, seasonal, choque = compute_uti_bed_days_demand(
            con, processed_path=proc_path, target_occupancy=0.85
        )
        assert not monthly.empty
        assert set(seasonal["estacao"]) == {"Verão", "Outono", "Inverno", "Primavera"}
        assert np.allclose(
            monthly["leitos_necessarios_85pct"],
            monthly["leitos_simultaneos_ocupados"] / 0.85,
            equal_nan=True,
        )
        assert np.isclose(
            choque["contribuicao_volume_pct"] + choque["contribuicao_permanencia_pct"],
            100.0,
            atol=1e-6,
        )

        uti_df = query_uti_valid_records(con, processed_path=proc_path)
        h2 = compute_regional_sensitivity(
            con, uti_df, processed_path=proc_path, completeness_threshold=60.0, n_resamples=200
        )
        assert h2["kw_all"]["k_grupos"] == 5
        assert "spearman_completude_vs_media" in h2

        h3 = compute_etiology_and_competing_risk(
            con, uti_df, processed_path=proc_path, n_resamples=200
        )
        assert h3["chi2_etiologia_obito"]["cramers_v"] >= 0.0
        assert len(h3["competing_risk_by_age"]) == 7
        assert len(h3["idosos_60_79_vs_80_plus"]) == 2
    finally:
        con.close()
