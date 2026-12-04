"""Download portátil e rastreável dos microdados públicos de SRAG (OpenDATASUS).

Descobre automaticamente as URLs oficiais vigentes em formato Parquet no Portal
de Dados Abertos do SUS (API CKAN -> página oficial do dataset -> fallback S3),
baixa em streaming com escrita atômica em ``data/raw/`` usando apenas caminhos
relativos via ``pathlib`` e registra os metadados de proveniência da coleta em
``data/raw/metadata_coleta.json``.

Uso:
    python -m src.download_data
    python -m src.download_data --anos 2023 2024 --force
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
METADATA_PATH = RAW_DATA_DIR / "metadata_coleta.json"

CKAN_SEARCH_URLS = (
    "https://dadosabertos.saude.gov.br/api/3/action/package_search?q=srag&rows=20",
    "https://opendatasus.saude.gov.br/api/3/action/package_search?q=srag&rows=20",
)
DATASET_PAGE_URL = "https://dadosabertos.saude.gov.br/dataset/srag-2019-a-2026"

# URLs oficiais conhecidas no S3 do Ministério da Saúde (fallback caso o portal
# esteja temporariamente indisponível para descoberta automática)
FALLBACK_PARQUET_URLS: dict[int, str] = {
    2023: "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/SRAG/2023/INFLUD23-23-03-2026.parquet",
    2024: "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/SRAG/2024/INFLUD24-23-03-2026.parquet",
}

DEFAULT_YEARS = (2023, 2024)
CHUNK_SIZE_BYTES = 1024 * 1024  # 1 MiB por bloco em streaming
REQUEST_TIMEOUT_SECONDS = 60

PARQUET_S3_REGEX = re.compile(
    r"https://s3\.sa-east-1\.amazonaws\.com/ckan\.saude\.gov\.br/SRAG/[^\s\"'<>]+\.parquet",
    re.IGNORECASE,
)


def _extract_date_key_from_url(url: str) -> tuple[int, int, int]:
    """Extrai data DD-MM-YYYY presente no nome do arquivo INFLUDxx-DD-MM-YYYY.parquet."""
    match = re.search(r"(\d{2})-(\d{2})-(\d{4})\.parquet$", url, re.IGNORECASE)
    if not match:
        return (0, 0, 0)
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    return (year, month, day)


def _matches_year(url: str, name: str, year: int) -> bool:
    yy = f"{year % 100:02d}"
    year_str = str(year)
    return (
        f"/{year_str}/" in url
        or re.search(rf"INFLUD{yy}[-_.]", url, re.IGNORECASE) is not None
        or year_str in name
    )


def discover_via_ckan_api(session: requests.Session) -> list[dict[str, Any]]:
    """Tenta descobrir recursos Parquet via API CKAN oficial do Ministério da Saúde."""
    discovered: list[dict[str, Any]] = []
    for api_url in CKAN_SEARCH_URLS:
        try:
            resp = session.get(api_url, timeout=20)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            if not payload.get("success"):
                continue
            for pkg in payload.get("result", {}).get("results", []):
                for res in pkg.get("resources", []):
                    url = (res.get("url") or "").strip()
                    fmt = (res.get("format") or "").strip().lower()
                    if url.lower().endswith(".parquet") or fmt == "parquet":
                        discovered.append(
                            {
                                "url": url,
                                "name": (res.get("name") or "").strip(),
                                "last_modified": res.get("last_modified") or "",
                                "descoberta": f"ckan_api ({api_url})",
                            }
                        )
            if discovered:
                return discovered
        except (requests.RequestException, ValueError):
            continue
    return discovered


def discover_via_dataset_page(session: requests.Session) -> list[dict[str, Any]]:
    """Extrai links oficiais .parquet da página do dataset no Portal de Dados Abertos."""
    discovered: list[dict[str, Any]] = []
    try:
        resp = session.get(DATASET_PAGE_URL, timeout=30)
        if resp.status_code != 200:
            return discovered
        urls = sorted(set(PARQUET_S3_REGEX.findall(resp.text)))
        for url in urls:
            discovered.append(
                {
                    "url": url,
                    "name": Path(url).name,
                    "last_modified": "",
                    "descoberta": f"dataset_page ({DATASET_PAGE_URL})",
                }
            )
    except requests.RequestException:
        pass
    return discovered


def resolve_parquet_resource(
    session: requests.Session, resources: list[dict[str, Any]], year: int
) -> dict[str, Any]:
    """Seleciona o recurso Parquet mais recente para o ano solicitado."""
    candidates = [
        res for res in resources if _matches_year(res["url"], res["name"], year)
    ]
    if candidates:
        candidates.sort(
            key=lambda r: (
                _extract_date_key_from_url(r["url"]),
                r.get("last_modified") or "",
                r["url"],
            ),
            reverse=True,
        )
        return candidates[0]

    fallback_url = FALLBACK_PARQUET_URLS.get(year)
    if fallback_url:
        # Valida disponibilidade do fallback via HEAD antes de usar
        head_resp = session.head(fallback_url, timeout=20, allow_redirects=True)
        if head_resp.status_code == 200:
            return {
                "url": fallback_url,
                "name": Path(fallback_url).name,
                "last_modified": head_resp.headers.get("Last-Modified", ""),
                "descoberta": "fallback_s3_oficial",
            }

    raise LookupError(
        f"Não foi possível localizar recurso Parquet oficial do OpenDATASUS para {year}."
    )


def download_file_streaming(
    session: requests.Session, url: str, dest_path: Path
) -> tuple[int, str, str]:
    """Baixa arquivo em streaming com escrita atômica e retorna (bytes, sha256, last_modified)."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    hasher = hashlib.sha256()
    total_bytes = 0
    last_modified = ""

    try:
        with session.get(url, stream=True, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            resp.raise_for_status()
            last_modified = resp.headers.get("Last-Modified", "")
            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE_BYTES):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    hasher.update(chunk)
                    total_bytes += len(chunk)

        if total_bytes == 0:
            raise RuntimeError(f"Arquivo baixado está vazio: {url}")

        tmp_path.replace(dest_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise

    return total_bytes, hasher.hexdigest(), last_modified


def compute_sha256(file_path: Path) -> str:
    """Calcula o hash SHA-256 de um arquivo local em blocos."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK_SIZE_BYTES), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def load_existing_metadata() -> dict[str, Any]:
    """Carrega metadados existentes, se já houver coleta prévia."""
    if METADATA_PATH.exists():
        return json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    return {}


def download_srag_years(years: list[int], force: bool = False) -> dict[str, Any]:
    """Executa o download dos Parquets de SRAG para os anos solicitados."""
    RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing_meta = load_existing_metadata()
    arquivos_meta: dict[str, Any] = existing_meta.get("arquivos", {})

    with requests.Session() as session:
        session.headers.update(
            {"User-Agent": "srag-analise-hospitalar-sql/1.0 (estudo-portfolio)"}
        )

        print("Descobrindo URLs oficiais de SRAG (Parquet) no Portal de Dados Abertos do SUS...")
        resources = discover_via_ckan_api(session)
        if not resources:
            print("API CKAN indisponível ou sem resultados; consultando página oficial do dataset...")
            resources = discover_via_dataset_page(session)
        print(f"Recursos Parquet descobertos dinamicamente: {len(resources)}")

        for year in years:
            resource = resolve_parquet_resource(session, resources, year)
            url = resource["url"].strip()
            dest_path = RAW_DATA_DIR / f"srag_{year}.parquet"
            rel_path = dest_path.relative_to(PROJECT_ROOT).as_posix()

            if dest_path.exists() and not force:
                size_bytes = dest_path.stat().st_size
                print(
                    f"[{year}] Arquivo já existe ({rel_path}, {size_bytes / 1e6:.2f} MB). "
                    "Use --force para baixar novamente."
                )
                if str(year) not in arquivos_meta:
                    arquivos_meta[str(year)] = {
                        "arquivo_local": rel_path,
                        "url_origem": url,
                        "recurso_nome": resource.get("name"),
                        "metodo_descoberta": resource.get("descoberta"),
                        "ultima_modificacao_fonte": resource.get("last_modified"),
                        "tamanho_bytes": size_bytes,
                        "sha256": compute_sha256(dest_path),
                        "baixado_em_utc": datetime.now(timezone.utc).isoformat(),
                    }
                continue

            print(f"[{year}] Baixando ({resource['descoberta']}): {url}")
            size_bytes, sha256_hex, http_last_mod = download_file_streaming(
                session, url, dest_path
            )
            print(
                f"[{year}] Concluído -> {rel_path} "
                f"({size_bytes / 1e6:.2f} MB | SHA-256: {sha256_hex[:12]}...)"
            )

            arquivos_meta[str(year)] = {
                "arquivo_local": rel_path,
                "url_origem": url,
                "recurso_nome": resource.get("name"),
                "metodo_descoberta": resource.get("descoberta"),
                "ultima_modificacao_fonte": http_last_mod or resource.get("last_modified"),
                "tamanho_bytes": size_bytes,
                "sha256": sha256_hex,
                "baixado_em_utc": datetime.now(timezone.utc).isoformat(),
            }

    metadata = {
        "fonte": "Portal de Dados Abertos do SUS (OpenDATASUS) — SRAG (SIVEP-Gripe)",
        "pagina_oficial": DATASET_PAGE_URL,
        "atualizado_em_utc": datetime.now(timezone.utc).isoformat(),
        "arquivos": arquivos_meta,
    }
    METADATA_PATH.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Metadados registrados em: {METADATA_PATH.relative_to(PROJECT_ROOT).as_posix()}")
    return metadata


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Baixa microdados públicos de SRAG (OpenDATASUS) em Parquet."
    )
    parser.add_argument(
        "--anos",
        type=int,
        nargs="+",
        default=list(DEFAULT_YEARS),
        help="Anos de SRAG para baixar (padrão: 2023 2024).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Sobrescreve arquivos já presentes em data/raw/.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    download_srag_years(years=args.anos, force=args.force)
