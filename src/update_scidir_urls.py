import argparse
import json
import pathlib
import re
from typing import Optional

import requests

from src.config import ELSEVIER_API_KEY


PAPERS_PATH = pathlib.Path("papers.json")
LOG_PATH = pathlib.Path("papers") / "download_log.json"


def _find_in_json(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in {"pii"} and isinstance(v, str):
                yield v
            if k.lower() in {"@href", "href"} and isinstance(v, str):
                yield v
            yield from _find_in_json(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _find_in_json(item)


def _extract_scidir_from_payload(payload: str) -> Optional[str]:
    # XML: <link href="...sciencedirect.com/science/article/pii/XXX" rel="scidir"/>
    match = re.search(r'rel="scidir"[^>]*href="([^"]+)"', payload, re.IGNORECASE)
    if match:
        return match.group(1)
    # XML: <pii>...</pii>
    match = re.search(r"<pii>([^<]+)</pii>", payload, re.IGNORECASE)
    if match:
        pii = match.group(1).strip()
        return f"https://www.sciencedirect.com/science/article/pii/{pii}"
    return None


def resolve_scidir(scopus_id: str) -> Optional[str]:
    if not ELSEVIER_API_KEY:
        return None
    url = f"https://api.elsevier.com/content/abstract/scopus_id/{scopus_id}"
    headers = {"X-ELS-APIKey": ELSEVIER_API_KEY, "Accept": "application/json"}
    params = {"view": "FULL"}
    resp = requests.get(url, headers=headers, params=params, timeout=20)
    if resp.ok:
        try:
            data = resp.json()
            for v in _find_in_json(data):
                if isinstance(v, str) and "sciencedirect.com/science/article/pii/" in v:
                    return v
                if isinstance(v, str) and v.startswith("S") and len(v) > 10:
                    # heuristic for PII
                    return f"https://www.sciencedirect.com/science/article/pii/{v}"
        except Exception:
            pass
    # fallback to XML
    headers = {"X-ELS-APIKey": ELSEVIER_API_KEY, "Accept": "application/xml"}
    resp = requests.get(url, headers=headers, timeout=20)
    if not resp.ok:
        return None
    return _extract_scidir_from_payload(resp.text)


def resolve_crossref_pdf(doi: str) -> Optional[str]:
    if not doi:
        return None
    url = f"https://api.crossref.org/works/{doi}"
    try:
        resp = requests.get(url, timeout=20)
        if not resp.ok:
            return None
        data = resp.json().get("message", {})
        landing = data.get("URL")
        if not landing:
            return None
        page = requests.get(landing, timeout=20)
        if not page.ok:
            return None
        return _extract_scidir_from_payload(page.text)
    except Exception:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-log", action="store_true", help="Update download_log.json too")
    parser.add_argument("--debug", action="store_true", help="Write resolve debug info")
    args = parser.parse_args()

    if not PAPERS_PATH.exists():
        print("papers.json not found")
        return
    papers = json.loads(PAPERS_PATH.read_text(encoding="utf-8"))
    updated = 0
    debug_rows = []
    for p in papers:
        pdf_url = p.get("pdf_url") or ""
        url = p.get("url") or ""
        doi = p.get("doi") or ""
        source = pdf_url if "content/abstract/scopus_id/" in pdf_url else url
        if "content/abstract/scopus_id/" not in source:
            continue
        scopus_id = source.rsplit("/", 1)[-1]
        scidir = resolve_scidir(scopus_id)
        debug = {
            "title": p.get("title"),
            "doi": doi,
            "scopus_id": scopus_id,
            "scidir": scidir,
            "crossref": None,
        }
        if not scidir:
            scidir = resolve_crossref_pdf(doi)
            debug["crossref"] = scidir
        if scidir:
            p["pdf_url"] = scidir
            updated += 1
        if args.debug:
            debug_rows.append(debug)

    PAPERS_PATH.write_text(json.dumps(papers, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"updated papers.json: {updated}")

    if args.debug:
        debug_path = pathlib.Path("papers") / "resolve_debug.json"
        debug_path.parent.mkdir(exist_ok=True)
        debug_path.write_text(json.dumps(debug_rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {debug_path}")

    if args.update_log and LOG_PATH.exists():
        logs = json.loads(LOG_PATH.read_text(encoding="utf-8"))
        idx = {(d.get("doi"), d.get("title")): d for d in logs}
        for p in papers:
            key = (p.get("doi"), p.get("title"))
            if key in idx:
                idx[key]["pdf_url"] = p.get("pdf_url")
        LOG_PATH.write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf-8")
        print("updated download_log.json")


if __name__ == "__main__":
    main()
