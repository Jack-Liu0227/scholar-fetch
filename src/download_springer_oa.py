import argparse
import json
import pathlib
import re
from typing import Dict, List, Optional

import requests

from src.clients.springer_meta import build_query, _call, OA_URL
from src.config import SPRINGER_OA_API_KEY

OUT_DIR = pathlib.Path("papers") / "springer_oa"
OUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = OUT_DIR / "download_log.json"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)


def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "_", title or "").strip() or "untitled"
    return name[:120] + ".pdf"


def _extract_pdf_from_html(url: str, html: str) -> Optional[str]:
    patterns = [
        r'<meta name="citation_pdf_url" content="([^"]+)"',
        r'href="([^"]+\\.pdf[^"]*)"',
        r'href="([^"]+/pdf/[^"]*)"',
    ]
    for pat in patterns:
        m = re.search(pat, html, re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def _fallback_pdf_urls(doi: Optional[str], pdf_url: Optional[str], url: Optional[str]) -> List[str]:
    cands = []
    for u in [pdf_url, url]:
        if u and u not in cands:
            cands.append(u)
    if doi:
        # Springer canonical PDF pattern
        cands.append(f"https://link.springer.com/content/pdf/{doi}.pdf")
    return cands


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


def fetch_oa(keywords: str, max_results: int, year_from: Optional[int], year_to: Optional[int]) -> List[Dict]:
    if not SPRINGER_OA_API_KEY:
        raise RuntimeError("SPRINGER_OA_API_KEY missing")
    results: List[Dict] = []
    start = 1
    page_size = 25
    while len(results) < max_results:
        size = min(page_size, max_results - len(results))
        q = build_query(keywords, year_from, year_to)
        try:
            batch = _call(OA_URL, SPRINGER_OA_API_KEY, q, start=start, page_size=size)
        except requests.HTTPError as e:
            # OA endpoint also treats year filters as premium; on 403 drop the year range and retry once
            if e.response is not None and e.response.status_code == 403 and (year_from or year_to):
                print("403 forbidden with year filter; retrying without year range (Springer OA limit).")
                q = build_query(keywords, None, None)
                batch = _call(OA_URL, SPRINGER_OA_API_KEY, q, start=start, page_size=size)
            else:
                raise
        if not batch:
            break
        results.extend(batch)
        start += size
        if len(batch) < size:
            break
    return results


def download_oa(
    keywords: str,
    max_results: int = 50,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
):
    papers = fetch_oa(keywords, max_results=max_results, year_from=year_from, year_to=year_to)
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

    for p in papers:
        title = p.get("title")
        doi = p.get("doi")
        base = dict(p)
        candidates = _fallback_pdf_urls(doi, p.get("pdf_url"), p.get("url"))
        if not candidates or not title:
            record({**base, "pdf_url": None, "status": "fail", "reason": "no_pdf_url"})
            continue
        out_file = OUT_DIR / safe_filename(title)
        if out_file.exists():
            record({**base, "pdf_url": candidates[0], "status": "saved", "reason": "already_downloaded", "path": str(out_file)})
            continue
        success = False
        last_err = None
        for pdf in candidates:
            headers = {"Accept": "application/pdf"}
            try:
                r = session.get(pdf, stream=True, timeout=25, headers=headers)
                r.raise_for_status()
                content_type = (r.headers.get("Content-Type") or "").lower()
                body = r.content
                if "pdf" in content_type and body.startswith(b"%PDF"):
                    out_file.write_bytes(body)
                    print(f"saved {out_file}")
                    record({**base, "pdf_url": pdf, "status": "saved", "path": str(out_file)})
                    success = True
                    break
                if "text/html" in content_type:
                    html = body.decode(errors="ignore")
                    resolved = _extract_pdf_from_html(pdf, html)
                    if resolved:
                        r2 = session.get(resolved, stream=True, timeout=25, headers={"Referer": pdf, **headers})
                        r2.raise_for_status()
                        body2 = r2.content
                        if (r2.headers.get("Content-Type") or "").lower().find("pdf") != -1 and body2.startswith(b"%PDF"):
                            out_file.write_bytes(body2)
                            print(f"saved {out_file}")
                            record({**base, "pdf_url": resolved, "status": "saved", "path": str(out_file)})
                            success = True
                            break
                    last_err = "non-pdf response"
                else:
                    last_err = f"non-pdf response ({content_type or 'unknown'})"
            except Exception as e:
                last_err = str(e)
                continue
        if not success:
            print(f"fail {title!r}: {last_err}")
            record({**base, "pdf_url": candidates[0], "status": "fail", "reason": last_err})


def main():
    parser = argparse.ArgumentParser(description="Download Springer OpenAccess papers.")
    parser.add_argument("keywords")
    parser.add_argument("--max-results", type=int, default=50)
    parser.add_argument("--year-from", type=int)
    parser.add_argument("--year-to", type=int)
    args = parser.parse_args()
    download_oa(
        keywords=args.keywords,
        max_results=args.max_results,
        year_from=args.year_from,
        year_to=args.year_to,
    )


if __name__ == "__main__":
    main()
