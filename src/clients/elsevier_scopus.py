import requests
from datetime import datetime
from typing import List, Dict, Optional
from ..config import ELSEVIER_API_KEY

BASE_URL = "https://api.elsevier.com/content/search/scopus"


def build_query(keywords: str, year_from: Optional[int], year_to: Optional[int]) -> str:
    # wrap keywords in quotes to preserve phrases; Scopus expects TITLE-ABS-KEY("foo bar")
    base = f'TITLE-ABS-KEY("{keywords}")' if keywords else "ALL(*)"
    if year_from and year_to:
        base += f" AND PUBYEAR > {year_from - 1} AND PUBYEAR < {year_to + 1}"
    elif year_from:
        base += f" AND PUBYEAR > {year_from - 1}"
    elif year_to:
        base += f" AND PUBYEAR < {year_to + 1}"
    return base


def search_scopus(
    keywords: str,
    year_from: int = None,
    year_to: int = None,
    start: int = 0,
    count: int = 25,
    view: str = "COMPLETE",
    session: requests.Session | None = None,
) -> List[Dict]:
    query = build_query(keywords, year_from, year_to)
    # Elsevier free keys often cap count at 25; enforce to avoid 400
    page_count = min(count, 25)
    params = {"query": query, "start": start, "count": page_count, "view": view}
    headers = {"X-ELS-APIKey": ELSEVIER_API_KEY, "Accept": "application/json"}
    client = session or requests
    try:
        resp = client.get(BASE_URL, params=params, headers=headers, timeout=20)
        resp.raise_for_status()
    except requests.HTTPError as e:
        # Free keys may reject COMPLETE; retry once with STANDARD
        if view != "STANDARD" and e.response is not None and e.response.status_code in (401, 403):
            params["view"] = "STANDARD"
            resp = client.get(BASE_URL, params=params, headers=headers, timeout=20)
            resp.raise_for_status()
        else:
            raise
    data = resp.json().get("search-results", {})
    entries = data.get("entry", []) or []
    papers = []
    for rec in entries:
        links = rec.get("link", []) or []
        pdf_link = None
        for ln in links:
            href = ln.get("@href")
            ref = ln.get("@ref") or ln.get("@rel")
            if href and ref and any(k in ref for k in ["scidir", "full-text", "pdf"]):
                pdf_link = href
                break
        papers.append(
            {
                "source": "elsevier",
                "title": rec.get("dc:title"),
                "doi": rec.get("prism:doi"),
                "pii": rec.get("pii"),
                "abstract": rec.get("dc:description"),
                "authors": [a.get("authname") for a in rec.get("author", []) if a.get("authname")],
                "journal": rec.get("prism:publicationName"),
                "year": (rec.get("prism:coverDate", "") or "")[:4],
                "publication_date": rec.get("prism:coverDate"),
                "url": rec.get("prism:url") or (links[0].get("@href") if links else None),
                "pdf_url": pdf_link,
                "open_access": rec.get("openaccess") == "1",
                "keywords": rec.get("authkeywords") if isinstance(rec.get("authkeywords"), list) else [],
                "subject_area": [s.get("@abbrev") for s in rec.get("subject-area", []) if s.get("@abbrev")],
                "retrieved_at": datetime.utcnow().isoformat(),
            }
        )
    return papers
