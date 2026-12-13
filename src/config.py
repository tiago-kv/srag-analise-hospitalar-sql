"""Configurações centrais, caminhos relativos (pathlib) e dicionários SRAG/SIVEP-Gripe."""

from __future__ import annotations

from pathlib import Path

# Caminhos 100% relativos à raiz do repositório (portabilidade entre PCs)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DATA_DIR = PROJECT_ROOT / "data" / "processed"
FIGURES_DIR = PROJECT_ROOT / "reports" / "figures"
SQL_DIR = PROJECT_ROOT / "sql"

RAW_PARQUET_GLOB = RAW_DATA_DIR / "srag_*.parquet"
PROCESSED_PARQUET_PATH = PROCESSED_DATA_DIR / "srag_hospitalar_2023_2024.parquet"

# Limiares explícitos de limpeza e auditoria (documentados em DECISOES.md)
VALID_START_DATE = "2023-01-01"
VALID_END_DATE = "2024-12-31"
VALID_UTI_ENTRY_MAX_DATE = "2025-03-31"
MAX_UTI_DAYS = 180
MAX_AGE_YEARS = 120.0

# Mapeamento oficial UF -> Macrorregião (IBGE)
UF_TO_REGIAO: dict[str, str] = {
    "AC": "Norte",
    "AP": "Norte",
    "AM": "Norte",
    "PA": "Norte",
    "RO": "Norte",
    "RR": "Norte",
    "TO": "Norte",
    "AL": "Nordeste",
    "BA": "Nordeste",
    "CE": "Nordeste",
    "MA": "Nordeste",
    "PB": "Nordeste",
    "PE": "Nordeste",
    "PI": "Nordeste",
    "RN": "Nordeste",
    "SE": "Nordeste",
    "DF": "Centro-Oeste",
    "GO": "Centro-Oeste",
    "MT": "Centro-Oeste",
    "MS": "Centro-Oeste",
    "ES": "Sudeste",
    "MG": "Sudeste",
    "RJ": "Sudeste",
    "SP": "Sudeste",
    "PR": "Sul",
    "RS": "Sul",
    "SC": "Sul",
}

REGIOES_ORDEM = ["Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"]

ESTACOES_ORDEM = ["Verão", "Outono", "Inverno", "Primavera"]

FAIXAS_ETARIAS_ORDEM = [
    "<1 ano",
    "1-4 anos",
    "5-17 anos",
    "18-39 anos",
    "40-59 anos",
    "60-79 anos",
    "80+ anos",
]
