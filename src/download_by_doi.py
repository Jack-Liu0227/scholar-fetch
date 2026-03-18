import argparse
import json
import pathlib
import re
from collections import Counter
from typing import Dict, List, Optional
from urllib.parse import quote

import requests

from src.clients.elsevier_scopus import search_scopus
from src.config import ELSEVIER_API_KEY, SPRINGER_META_API_KEY, WILEY_TDM_CLIENT_TOKEN

ELSEVIER_ARTICLE_URL = "https://api.elsevier.com/content/article"
SPRINGER_META_URL = "https://api.springernature.com/meta/v2/json"
WILEY_TDM_URL = "https://api.wiley.com/onlinelibrary/tdm/v1/articles"

SPRINGER_PREFIXES = ("10.1007/", "10.1038/", "10.1057/", "10.1186/")
WILEY_PREFIXES = ("10.1002/", "10.1111/")

OUT_DIR = pathlib.Path("papers") / "by_doi"
OUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = OUT_DIR / "download_log.json"


def normalize_doi(doi: str) -> str:
    cleaned = (doi or "").replace("\ufeff", "").replace("\u200b", "").strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi.org/", "doi:"):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix):].strip()
            break

    match = re.search(r"10\.\d{4,9}/\S+", cleaned, flags=re.IGNORECASE)
    if match:
        cleaned = match.group(0)

    return cleaned.strip("<>[](){}\"' ").rstrip(".,;")


def detect_provider_by_doi(doi: str) -> str:
    if doi.startswith("10.1016/"):
        return "elsevier"
    if doi.startswith(SPRINGER_PREFIXES):
        return "springer"
    if doi.startswith(WILEY_PREFIXES):
        return "wiley"
    return "unknown"


def safe_file_stem(doi: str) -> str:
    return doi.replace("/", "_")


def _load_logs() -> List[Dict]:
    if not LOG_PATH.exists():
        return []
    try:
        data = json.loads(LOG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _persist_logs(logs: List[Dict]):
    LOG_PATH.write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf-8")


def _make_recorder(logs: List[Dict]):
    index = {
        (item.get("doi"), item.get("provider"), item.get("download_type")): i
        for i, item in enumerate(logs)
    }

    def record(entry: Dict):
        key = (entry.get("doi"), entry.get("provider"), entry.get("download_type"))
        if key in index:
            logs[index[key]] = entry
        else:
            logs.append(entry)
            index[key] = len(logs) - 1
        _persist_logs(logs)

    return record


def _target_dir(provider: str, download_type: str) -> pathlib.Path:
    path = OUT_DIR / provider / download_type
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save_text_payload(doi: str, text: str, provider: str, download_type: str, suffix: str) -> pathlib.Path:
    output_path = _target_dir(provider, download_type) / f"{safe_file_stem(doi)}.{suffix}"
    output_path.write_text(text, encoding="utf-8")
    return output_path


def _save_binary_payload(
    doi: str, content: bytes, provider: str, download_type: str, suffix: str
) -> pathlib.Path:
    output_path = _target_dir(provider, download_type) / f"{safe_file_stem(doi)}.{suffix}"
    output_path.write_bytes(content)
    return output_path


def _is_pdf_response(response: requests.Response) -> bool:
    content_type = (response.headers.get("Content-Type") or "").lower()
    if "application/pdf" in content_type:
        return True
    return response.content[:4] == b"%PDF"


def _fetch_url_pdf(doi: str, url: str, provider_label: str) -> tuple[bool, str, Optional[pathlib.Path]]:
    try:
        response = requests.get(url, allow_redirects=True, timeout=45)
        if response.status_code != 200:
            return False, f"{provider_label}_http_{response.status_code}", None
        if not _is_pdf_response(response):
            return False, f"{provider_label}_non_pdf_response", None
        output_path = _save_binary_payload(doi, response.content, provider_label, "pdf", "pdf")
        return True, "saved", output_path
    except requests.exceptions.RequestException:
        return False, f"{provider_label}_request_exception", None


def fetch_elsevier_by_doi(
    doi: str,
    download_type: str = "pdf",
    view_type: str = "META",
    output_format: str = "application/json",
) -> tuple[bool, str, Optional[pathlib.Path]]:
    if not ELSEVIER_API_KEY:
        return False, "elsevier_no_key", None

    url = f"{ELSEVIER_ARTICLE_URL}/doi/{quote(doi, safe='')}"
    headers = {"X-ELS-APIKey": ELSEVIER_API_KEY}

    if download_type == "pdf":
        params = {"httpAccept": "application/pdf"}
        headers["Accept"] = "application/pdf"
    else:
        params = {"httpAccept": output_format}
        headers["Accept"] = output_format

    if view_type:
        params["view"] = view_type

    try:
        response = requests.get(url, headers=headers, params=params, timeout=30)
        if response.status_code != 200:
            return False, f"elsevier_http_{response.status_code}", None

        if download_type == "pdf":
            if not _is_pdf_response(response):
                return False, "elsevier_non_pdf_response", None
            output_path = _save_binary_payload(doi, response.content, "elsevier", "pdf", "pdf")
            return True, "saved", output_path

        suffix = "json" if "json" in output_format.lower() else "txt"
        output_path = _save_text_payload(doi, response.text, "elsevier", "metadata", suffix)
        return True, "saved", output_path
    except requests.exceptions.RequestException:
        return False, "elsevier_request_exception", None


def _query_springer_meta(doi: str) -> tuple[bool, Optional[Dict], Optional[str], str]:
    if not SPRINGER_META_API_KEY:
        return False, None, None, "springer_no_key"

    params = {"q": f'doi:"{doi}"', "api_key": SPRINGER_META_API_KEY}
    try:
        response = requests.get(SPRINGER_META_URL, params=params, timeout=30)
        if response.status_code != 200:
            return False, None, None, f"springer_http_{response.status_code}"
        try:
            data = response.json()
        except ValueError:
            return False, None, None, "springer_invalid_json"

        records = data.get("records", [])
        if not records:
            return False, data, response.text, "springer_not_found"
        return True, data, response.text, "ok"
    except requests.exceptions.RequestException:
        return False, None, None, "springer_request_exception"


def fetch_springer_by_doi(doi: str, download_type: str = "pdf") -> tuple[bool, str, Optional[pathlib.Path]]:
    ok, data, raw_text, reason = _query_springer_meta(doi)
    if not ok:
        return False, reason, None

    if download_type == "metadata":
        output_path = _save_text_payload(doi, raw_text or "", "springer", "metadata", "json")
        return True, "saved", output_path

    record = (data or {}).get("records", [{}])[0]
    pdf_url = None
    for item in record.get("url") or []:
        fmt = str(item.get("format", "")).lower()
        value = item.get("value")
        if fmt == "pdf" and value:
            pdf_url = value
            break

    if not pdf_url:
        return False, "springer_no_pdf_link", None
    return _fetch_url_pdf(doi, pdf_url, "springer")


def fetch_wiley_by_doi(doi: str) -> tuple[bool, str, Optional[pathlib.Path]]:
    if not WILEY_TDM_CLIENT_TOKEN:
        return False, "wiley_no_key", None

    encoded_doi = quote(doi, safe="")
    url = f"{WILEY_TDM_URL}/{encoded_doi}"
    headers = {
        "Wiley-TDM-Client-Token": WILEY_TDM_CLIENT_TOKEN,
        "Accept": "application/pdf",
    }
    try:
        response = requests.get(url, headers=headers, timeout=45)
        if response.status_code != 200:
            return False, f"wiley_http_{response.status_code}", None
        if not _is_pdf_response(response):
            return False, "wiley_non_pdf_response", None
        output_path = _save_binary_payload(doi, response.content, "wiley", "pdf", "pdf")
        return True, "saved", output_path
    except requests.exceptions.RequestException:
        return False, "wiley_request_exception", None


def get_article_by_doi(
    doi: str,
    view_type: str = "META",
    output_format: str = "application/json",
    provider: str = "auto",
    download_type: str = "pdf",
    fallback_meta: bool = False,
) -> tuple[bool, str, Optional[pathlib.Path], str]:
    normalized = normalize_doi(doi)
    if not normalized:
        return False, "empty_doi", None, "unknown"

    selected_provider = provider if provider != "auto" else detect_provider_by_doi(normalized)
    providers = ("elsevier", "springer", "wiley") if selected_provider == "unknown" else (selected_provider,)

    last_reason = "provider_not_matched"
    current_provider = selected_provider
    for current_provider in providers:
        if current_provider == "elsevier":
            ok, reason, path = fetch_elsevier_by_doi(
                normalized,
                download_type=download_type,
                view_type=view_type,
                output_format=output_format,
            )
        elif current_provider == "springer":
            ok, reason, path = fetch_springer_by_doi(normalized, download_type=download_type)
        elif current_provider == "wiley":
            if download_type != "pdf":
                ok, reason, path = False, "wiley_metadata_not_supported", None
            else:
                ok, reason, path = fetch_wiley_by_doi(normalized)
        else:
            ok, reason, path = False, "provider_not_supported", None

        if ok:
            return True, reason, path, current_provider

        last_reason = reason
        if download_type == "pdf" and fallback_meta and current_provider != "wiley":
            meta_ok, meta_reason, meta_path, _ = get_article_by_doi(
                normalized,
                view_type=view_type,
                output_format=output_format,
                provider=current_provider,
                download_type="metadata",
                fallback_meta=False,
            )
            if meta_ok:
                return True, meta_reason, meta_path, current_provider
            last_reason = f"{reason}|fallback:{meta_reason}"

    return False, last_reason, None, current_provider


def load_dois(file_path: str) -> List[str]:
    path = pathlib.Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"DOI file not found: {file_path}")

    dois: List[str] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            doi = normalize_doi(line)
            if not doi or doi.startswith("#"):
                continue
            dois.append(doi)
    return dois


def download_by_doi_file(
    file_path: str,
    view_type: str = "META",
    output_format: str = "application/json",
    provider: str = "auto",
    download_type: str = "pdf",
    fallback_meta: bool = False,
) -> tuple[int, int, Counter]:
    dois = load_dois(file_path)
    success = 0
    reason_counter: Counter = Counter()
    logs = _load_logs()
    record = _make_recorder(logs)

    for doi in dois:
        ok, reason, path, final_provider = get_article_by_doi(
            doi=doi,
            view_type=view_type,
            output_format=output_format,
            provider=provider,
            download_type=download_type,
            fallback_meta=fallback_meta,
        )
        reason_counter[reason] += 1
        record(
            {
                "doi": doi,
                "provider": final_provider,
                "download_type": download_type,
                "status": "saved" if ok else "fail",
                "reason": reason,
                "path": str(path) if path else None,
            }
        )
        if ok:
            success += 1

    return success, len(dois), reason_counter


def download_by_query(
    query: str,
    max_results: int = 50,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    view_type: str = "META",
    output_format: str = "application/json",
    download_type: str = "pdf",
    fallback_meta: bool = False,
) -> tuple[int, int, Counter]:
    results: List[Dict] = []
    start = 0
    page_size = 25
    while len(results) < max_results:
        size = min(page_size, max_results - len(results))
        batch = search_scopus(
            query,
            year_from=year_from,
            year_to=year_to,
            start=start,
            count=size,
            view="COMPLETE",
        )
        if not batch:
            break
        results.extend(batch)
        start += size
        if len(batch) < size:
            break

    success = 0
    reason_counter: Counter = Counter()
    logs = _load_logs()
    record = _make_recorder(logs)

    for item in results:
        doi = normalize_doi(item.get("doi") or "")
        if not doi:
            reason_counter["missing_doi"] += 1
            record(
                {
                    "doi": None,
                    "provider": "elsevier",
                    "download_type": download_type,
                    "status": "fail",
                    "reason": "missing_doi",
                    "title": item.get("title"),
                }
            )
            continue

        ok, reason, path, final_provider = get_article_by_doi(
            doi=doi,
            view_type=view_type,
            output_format=output_format,
            provider="elsevier",
            download_type=download_type,
            fallback_meta=fallback_meta,
        )
        reason_counter[reason] += 1
        record(
            {
                "doi": doi,
                "provider": final_provider,
                "download_type": download_type,
                "status": "saved" if ok else "fail",
                "reason": reason,
                "path": str(path) if path else None,
                "title": item.get("title"),
            }
        )
        if ok:
            success += 1

    return success, len(results), reason_counter


def main():
    parser = argparse.ArgumentParser(description="Download article PDFs or metadata by DOI.")
    parser.add_argument("--doi", type=str, help="Single DOI")
    parser.add_argument("--file", type=str, help="Text file containing one DOI per line")
    parser.add_argument("--query", type=str, help="Search query using the project's Scopus client")
    parser.add_argument("--year", type=int, help="Single publication year filter for --query mode")
    parser.add_argument("--max-results", type=int, default=50, help="Max records to fetch in --query mode")
    parser.add_argument("--view", type=str, default="META", help="Elsevier Article API view")
    parser.add_argument(
        "--format",
        type=str,
        default="application/json",
        choices=["application/json", "text/plain"],
        help="Elsevier metadata output format",
    )
    parser.add_argument(
        "--provider",
        type=str,
        default="auto",
        choices=["auto", "elsevier", "springer", "wiley"],
        help="Force a provider or auto-detect from DOI prefix",
    )
    parser.add_argument(
        "--download-type",
        type=str,
        default="pdf",
        choices=["pdf", "metadata"],
        help="Download PDF or metadata",
    )
    parser.add_argument(
        "--fallback-meta",
        action="store_true",
        help="Save metadata if PDF download fails",
    )
    args = parser.parse_args()

    if args.doi:
        ok, reason, path, provider = get_article_by_doi(
            doi=args.doi,
            view_type=args.view,
            output_format=args.format,
            provider=args.provider,
            download_type=args.download_type,
            fallback_meta=args.fallback_meta,
        )
        status = "saved" if ok else "fail"
        print(
            json.dumps(
                {
                    "status": status,
                    "reason": reason,
                    "provider": provider,
                    "path": str(path) if path else None,
                },
                ensure_ascii=False,
            )
        )
        return

    if args.file:
        success, total, reason_counter = download_by_doi_file(
            file_path=args.file,
            view_type=args.view,
            output_format=args.format,
            provider=args.provider,
            download_type=args.download_type,
            fallback_meta=args.fallback_meta,
        )
        print(f"completed: {success}/{total}")
        for reason, count in reason_counter.most_common():
            print(f"{reason}: {count}")
        return

    if args.query:
        success, total, reason_counter = download_by_query(
            query=args.query,
            max_results=args.max_results,
            year_from=args.year,
            year_to=args.year,
            view_type=args.view,
            output_format=args.format,
            download_type=args.download_type,
            fallback_meta=args.fallback_meta,
        )
        print(f"completed: {success}/{total}")
        for reason, count in reason_counter.most_common():
            print(f"{reason}: {count}")
        return

    parser.error("Provide --doi, --file, or --query.")


if __name__ == "__main__":
    main()
