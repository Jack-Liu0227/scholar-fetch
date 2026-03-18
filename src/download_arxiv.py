import argparse
import json
import pathlib
import re
from typing import Dict, List, Optional

import requests

from src.clients.arxiv import search_arxiv

OUT_DIR = pathlib.Path("papers") / "arxiv"
OUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = OUT_DIR / "download_log.json"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)


def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "_", title or "").strip() or "untitled"
    return name[:120] + ".pdf"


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
    index = {(item.get("doi") or item.get("arxiv_id"), item.get("title")): i for i, item in enumerate(logs)}

    def record(entry: Dict):
        key = (entry.get("doi") or entry.get("arxiv_id"), entry.get("title"))
        if key in index:
            logs[index[key]] = entry
        else:
            logs.append(entry)
            index[key] = len(logs) - 1
        _persist_logs(logs)

    return record


def _clean_abstract(text: Optional[str]) -> Optional[str]:
    if not text:
        return text
    cleaned = text.strip()
    cleaned = re.sub(r"^(abstract[:\\s]*)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\\s{2,}", " ", cleaned).strip()
    return cleaned or None


def approx_page_count(data: bytes) -> int:
    match = re.search(rb"/Count\s+(\d+)", data)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return -1
    return -1


def fetch_arxiv(
    keywords: str,
    max_results: int,
    year_from: Optional[int],
    year_to: Optional[int],
) -> List[Dict]:
    results: List[Dict] = []
    start = 0
    page_size = 100  # arXiv allows up to 300 per request; keep modest
    while len(results) < max_results:
        size = min(page_size, max_results - len(results))
        batch = search_arxiv(
            keywords=keywords,
            year_from=year_from,
            year_to=year_to,
            start=start,
            max_results=size,
        )
        if not batch:
            break
        results.extend(batch)
        start += size
        if len(batch) < size:
            break
    return results


def download_arxiv(
    keywords: str,
    max_results: int = 50,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    retry_all: bool = False,
):
    papers = fetch_arxiv(keywords, max_results=max_results, year_from=year_from, year_to=year_to)
    logs = _load_logs()
    record = _make_recorder(logs)

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )

    log_index = {(item.get("doi") or item.get("arxiv_id"), item.get("title")): idx for idx, item in enumerate(logs)}

    for p in papers:
        pdf = p.get("pdf_url")
        title = p.get("title")

        if p.get("abstract"):
            p["abstract"] = _clean_abstract(p["abstract"])

        key = (p.get("doi") or p.get("arxiv_id"), title)
        existing = logs[log_index[key]] if key in log_index else None
        if existing and not retry_all:
            if existing.get("status") in {"saved", "skip"}:
                if existing.get("pdf_url") is None and pdf:
                    updated = dict(existing)
                    updated["pdf_url"] = pdf
                    record(updated)
                continue

        base = dict(p)

        if not pdf or not title:
            record({**base, "pdf_url": pdf, "status": "fail", "reason": "no_pdf_link"})
            continue

        out_file = OUT_DIR / safe_filename(title)
        if out_file.exists():
            record({**base, "pdf_url": pdf, "status": "saved", "reason": "already_downloaded", "path": str(out_file)})
            continue

        try:
            with session.get(pdf, stream=True, timeout=25) as r:
                r.raise_for_status()
                content_type = (r.headers.get("Content-Type") or "").lower()
                body = r.content
                if "pdf" not in content_type or not body.startswith(b"%PDF"):
                    raise ValueError(f"non-pdf response ({content_type or 'unknown'})")
                note = None
                if approx_page_count(body) <= 0:
                    note = "page_count_unavailable"
                out_file.write_bytes(body)
                print(f"saved {out_file}")
                record({**base, "pdf_url": pdf, "status": "saved", "path": str(out_file), **({"note": note} if note else {})})
        except Exception as e:
            print(f"fail {title!r}: {e}")
            record({**base, "pdf_url": pdf, "status": "fail", "reason": str(e)})


def main():
    parser = argparse.ArgumentParser(description="Search arXiv and download PDFs.")
    parser.add_argument("keywords", help="Keywords to search (arXiv all: query)")
    parser.add_argument("--max-results", type=int, default=50, help="Max records to fetch")
    parser.add_argument("--year-from", type=int, help="Start publication year")
    parser.add_argument("--year-to", type=int, help="End publication year")
    parser.add_argument(
        "--retry-all",
        action="store_true",
        help="Retry all records even if already saved or skipped",
    )
    args = parser.parse_args()

    download_arxiv(
        keywords=args.keywords,
        max_results=args.max_results,
        year_from=args.year_from,
        year_to=args.year_to,
        retry_all=args.retry_all,
    )


if __name__ == "__main__":
    main()
