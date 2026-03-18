import argparse
import json
import pathlib
import re
from typing import Dict, List, Optional
from urllib.parse import quote

import requests

from src.clients.elsevier_scopus import search_scopus
from src.config import ELSEVIER_API_KEY

# Output locations
OUT_DIR = pathlib.Path("papers") / "elsevier"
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


def _iter_links(obj):
    if isinstance(obj, dict):
        href = obj.get("@href")
        ref = obj.get("@ref") or obj.get("@rel") or obj.get("rel")
        if href:
            yield {"href": href, "ref": ref}
        for v in obj.values():
            yield from _iter_links(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_links(item)


def _resolve_elsevier_pdf(abstract_url: str) -> Optional[str]:
    if not ELSEVIER_API_KEY:
        return None
    try:
        headers = {"X-ELS-APIKey": ELSEVIER_API_KEY, "Accept": "application/json"}
        resp = requests.get(abstract_url, headers=headers, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        for ln in _iter_links(data):
            ref = (ln.get("ref") or "").lower()
            if any(k in ref for k in ["pdf", "full-text", "scidir"]):
                return ln.get("href")
        return None
    except Exception:
        return None


def _enrich_from_crossref(doi: str) -> dict:
    """Best-effort enrichment via Crossref (abstract/authors)."""
    try:
        url = f"https://api.crossref.org/works/{quote(doi)}"
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        msg = resp.json().get("message", {})
        abstract = msg.get("abstract")
        if abstract and isinstance(abstract, str):
            abstract = re.sub(r"<[^>]+>", "", abstract).strip()
        authors = []
        for a in msg.get("author", []) or []:
            name = " ".join(filter(None, [a.get("given"), a.get("family")])).strip()
            if name:
                authors.append(name)
        return {"abstract": abstract, "authors": authors}
    except Exception:
        return {}


def _clean_abstract(text: Optional[str]) -> Optional[str]:
    if not text:
        return text
    cleaned = text.strip()
    # Remove leading label "Abstract" or similar
    cleaned = re.sub(r"^(abstract[:\\s]*)", "", cleaned, flags=re.IGNORECASE)
    # Collapse excessive whitespace
    cleaned = re.sub(r"\\s{2,}", " ", cleaned).strip()
    return cleaned or None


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
    if "pubs.aip.org" in url:
        m = re.search(r'href="([^"]+\\?download=1[^"]*)"', html, re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def approx_page_count(data: bytes) -> int:
    match = re.search(rb"/Count\s+(\d+)", data)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return -1
    return -1


def fetch_scopus_papers(
    keywords: str, max_results: int, year_from: Optional[int], year_to: Optional[int]
) -> List[Dict]:
    results: List[Dict] = []
    start = 0
    page_size = 25  # API cap for free keys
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


def download_elsevier(
    keywords: str,
    max_results: int = 50,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    include_paywalled: bool = True,
    retry_all: bool = False,
    cookies_path: Optional[str] = None,
):
    if not ELSEVIER_API_KEY:
        print("ELSEVIER_API_KEY missing. Set it in .env.")
        return

    papers = fetch_scopus_papers(keywords, max_results=max_results, year_from=year_from, year_to=year_to)
    logs = _load_logs()
    record = _make_recorder(logs)

    # session with optional cookies
    session = requests.Session()
    if cookies_path:
        try:
            cookie_file = pathlib.Path(cookies_path)
            if cookie_file.exists():
                import http.cookiejar

                cj = http.cookiejar.MozillaCookieJar()
                cj.load(cookie_file.as_posix(), ignore_discard=True, ignore_expires=True)
                session.cookies = cj
        except Exception as e:
            print(f"warn: failed to load cookies: {e}")
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )

    log_index = {(item.get("doi"), item.get("title")): idx for idx, item in enumerate(logs)}

    for p in papers:
        pdf = p.get("pdf_url") or p.get("url")
        title = p.get("title")
        doi = p.get("doi")

        # Try to enrich missing abstract/authors via Crossref if available
        if doi and (not p.get("abstract") or not p.get("authors")):
            extra = _enrich_from_crossref(doi)
            if extra:
                p = {**p, **{k: v for k, v in extra.items() if v}}

        if p.get("abstract"):
            p["abstract"] = _clean_abstract(p["abstract"])

        key = (p.get("doi"), title)
        existing = logs[log_index[key]] if key in log_index else None
        if existing and not retry_all:
            if existing.get("status") in {"saved", "skip"}:
                if existing.get("open_access") is None or existing.get("pdf_url") is None:
                    updated = dict(existing)
                    updated.setdefault("open_access", p.get("open_access"))
                    updated.setdefault("pdf_url", pdf)
                    record(updated)
                continue

        base = dict(p)

        if not pdf or not title:
            record({**base, "pdf_url": pdf, "status": "fail", "reason": "no_pdf_link"})
            continue

        if "api.elsevier.com/content/abstract/" in pdf:
            resolved = _resolve_elsevier_pdf(pdf)
            if resolved:
                pdf = resolved
            else:
                record({**base, "pdf_url": pdf, "status": "fail", "reason": "abstract_endpoint"})
                continue

        if (p.get("open_access") is False) and not include_paywalled:
            record({**base, "pdf_url": pdf, "status": "fail", "reason": "paywalled"})
            continue

        out_file = OUT_DIR / safe_filename(title)
        if out_file.exists():
            existing_bytes = out_file.read_bytes()
            if (p.get("open_access") is False) and approx_page_count(existing_bytes) <= 1:
                out_file.unlink(missing_ok=True)
                record({**base, "pdf_url": pdf, "status": "fail", "reason": "paywalled_preview_only"})
                continue
            record({**base, "pdf_url": pdf, "status": "saved", "reason": "already_downloaded", "path": str(out_file)})
            continue

        headers = {}
        if "api.elsevier.com" in pdf and ELSEVIER_API_KEY:
            headers["X-ELS-APIKey"] = ELSEVIER_API_KEY
            headers["Accept"] = "application/pdf"
            if "httpAccept" not in pdf:
                connector = "&" if "?" in pdf else "?"
                pdf = f"{pdf}{connector}httpAccept=application%2Fpdf"

        try:
            with session.get(pdf, stream=True, timeout=25, headers=headers) as r:
                if r.status_code == 400 and "Accept header value" in (r.text or ""):
                    raise ValueError("accept_header_restricted")
                r.raise_for_status()
                content_type = (r.headers.get("Content-Type") or "").lower()
                body = r.content
                if "pdf" not in content_type or not body.startswith(b"%PDF"):
                    if "text/html" in content_type:
                        html = body.decode(errors="ignore")
                        resolved_pdf = _extract_pdf_from_html(pdf, html)
                        if resolved_pdf:
                            resolved_headers = dict(headers)
                            resolved_headers["Referer"] = pdf
                            with session.get(
                                resolved_pdf, stream=True, timeout=25, headers=resolved_headers
                            ) as pdf_r:
                                pdf_r.raise_for_status()
                                pdf_type = (pdf_r.headers.get("Content-Type") or "").lower()
                                pdf_body = pdf_r.content
                                if "pdf" not in pdf_type or not pdf_body.startswith(b"%PDF"):
                                    raise ValueError(f"non-pdf response ({pdf_type or 'unknown'})")
                                body = pdf_body
                        else:
                            raise ValueError(f"non-pdf response ({content_type or 'unknown'})")
                    else:
                        raise ValueError(f"non-pdf response ({content_type or 'unknown'})")

                if (p.get("open_access") is False) and approx_page_count(body) <= 1:
                    record({**base, "pdf_url": pdf, "status": "fail", "reason": "paywalled_preview_only"})
                    continue

                out_file.write_bytes(body)
                print(f"saved {out_file}")
                record({**base, "pdf_url": pdf, "status": "saved", "path": str(out_file)})
        except Exception as e:
            print(f"fail {title!r}: {e}")
            record({**base, "pdf_url": pdf, "status": "fail", "reason": str(e)})


def main():
    parser = argparse.ArgumentParser(description="Search Elsevier Scopus and download PDFs.")
    parser.add_argument("keywords", help="Keywords (handled as TITLE-ABS-KEY phrase by client)")
    parser.add_argument("--max-results", type=int, default=50, help="Max records to fetch")
    parser.add_argument("--year-from", type=int, help="Start publication year")
    parser.add_argument("--year-to", type=int, help="End publication year")
    parser.add_argument(
        "--include-paywalled",
        action="store_true",
        help="Try downloading non-open_access records; requires your access rights",
    )
    parser.add_argument("--cookies", help="Path to cookies.txt for authenticated downloads")
    parser.add_argument(
        "--retry-all", action="store_true", help="Retry all records even if already saved or skipped"
    )
    args = parser.parse_args()

    download_elsevier(
        keywords=args.keywords,
        max_results=args.max_results,
        year_from=args.year_from,
        year_to=args.year_to,
        include_paywalled=args.include_paywalled,
        retry_all=args.retry_all,
        cookies_path=args.cookies,
    )


if __name__ == "__main__":
    main()
