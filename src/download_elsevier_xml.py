import argparse
import json
import pathlib
import re
from typing import Dict, List, Optional

from .clients.elsevier_fulltext import fetch_fulltext_xml
from .clients.elsevier_scopus import search_scopus
from .config import ELSEVIER_API_KEY

OUT_DIR = pathlib.Path("papers") / "elsevier_xml"
OUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = OUT_DIR / "download_log.json"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)


def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "_", title or "").strip() or "untitled"
    return name[:120] + ".xml"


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
    index = {(item.get("doi"), item.get("title")): i for i, item in enumerate(logs)}

    def record(entry: Dict):
        key = (entry.get("doi"), entry.get("title"))
        if key in index:
            logs[index[key]] = entry
        else:
            logs.append(entry)
            index[key] = len(logs) - 1
        _persist_logs(logs)

    return record


def fetch_scopus_papers(
    keywords: str, max_results: int, year_from: Optional[int], year_to: Optional[int]
) -> List[Dict]:
    results: List[Dict] = []
    start = 0
    page_size = 25
    while len(results) < max_results:
        size = min(page_size, max_results - len(results))
        batch = search_scopus(
            keywords,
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
    return results


def _download_one_xml(paper: Dict) -> tuple[bytes, str, str]:
    doi = paper.get("doi")
    pii = paper.get("pii")
    errors = []

    if doi:
        try:
            return fetch_fulltext_xml(doi, id_type="doi"), "doi", doi
        except Exception as e:
            errors.append(f"doi: {e}")
    if pii:
        try:
            return fetch_fulltext_xml(pii, id_type="pii"), "pii", pii
        except Exception as e:
            errors.append(f"pii: {e}")
    raise RuntimeError("; ".join(errors) or "no valid identifier")


def download_elsevier_xml(
    keywords: str,
    max_results: int = 50,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    retry_all: bool = False,
):
    if not ELSEVIER_API_KEY:
        print("ELSEVIER_API_KEY missing. Set it in .env.")
        return

    papers = fetch_scopus_papers(keywords, max_results=max_results, year_from=year_from, year_to=year_to)
    logs = _load_logs()
    record = _make_recorder(logs)
    log_index = {(item.get("doi"), item.get("title")): idx for idx, item in enumerate(logs)}

    for p in papers:
        title = p.get("title")
        doi = p.get("doi")
        pii = p.get("pii")
        key = (doi, title)
        existing = logs[log_index[key]] if key in log_index else None
        if existing and not retry_all and existing.get("status") in {"saved", "skip"}:
            continue

        if not title:
            record({**p, "status": "fail", "reason": "no_title"})
            continue
        if not doi and not pii:
            record({**p, "status": "fail", "reason": "no_doi_or_pii"})
            continue

        out_file = OUT_DIR / safe_filename(title)
        if out_file.exists() and not retry_all:
            record({**p, "status": "saved", "reason": "already_downloaded", "path": str(out_file)})
            continue

        try:
            xml_body, id_type, identifier = _download_one_xml(p)
            out_file.write_bytes(xml_body)
            print(f"saved {out_file}")
            record(
                {
                    **p,
                    "status": "saved",
                    "path": str(out_file),
                    "identifier_type": id_type,
                    "identifier": identifier,
                }
            )
        except Exception as e:
            print(f"fail {title!r}: {e}")
            record({**p, "status": "fail", "reason": str(e)})


def main():
    parser = argparse.ArgumentParser(description="Search Scopus and download Elsevier fulltext XML.")
    parser.add_argument("keywords", help="Keywords (handled as TITLE-ABS-KEY phrase by client)")
    parser.add_argument("--max-results", type=int, default=50, help="Max records to fetch")
    parser.add_argument("--year-from", type=int, help="Start publication year")
    parser.add_argument("--year-to", type=int, help="End publication year")
    parser.add_argument(
        "--retry-all", action="store_true", help="Retry all records even if already saved or skipped"
    )
    args = parser.parse_args()

    download_elsevier_xml(
        keywords=args.keywords,
        max_results=args.max_results,
        year_from=args.year_from,
        year_to=args.year_to,
        retry_all=args.retry_all,
    )


if __name__ == "__main__":
    main()
