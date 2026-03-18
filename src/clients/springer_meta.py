import requests
from datetime import datetime
from typing import List, Dict, Optional
from ..config import SPRINGER_OA_API_KEY, SPRINGER_META_API_KEY

# Prefer Open Access (free); fall back to Meta v2 if OA key not provided.
OA_URL = "https://api.springernature.com/openaccess/json"
META_URL = "https://api.springernature.com/meta/v2/json"


def build_query(keywords: str, year_from: Optional[int], year_to: Optional[int]) -> str:
    terms = []
    if keywords:
        terms.append(keywords)
    if year_from and year_to:
        terms.append(f"year:{year_from}-{year_to}")
    elif year_from:
        terms.append(f"year:{year_from}-")
    elif year_to:
        terms.append(f"year:-{year_to}")
    return " AND ".join(terms) if terms else "*"


def _call(url: str, api_key: str, query: str, start: int, page_size: int) -> List[Dict]:
    params = {
        "q": query,
        "s": start,
        "p": page_size,
        "api_key": api_key,
    }
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    records = data.get("records", [])
    papers = []
    for rec in records:
        urls = rec.get("url", []) or []
        pdf_url = None
        for u in urls:
            if u.get("format") and "pdf" in u.get("format").lower():
                pdf_url = u.get("value")
                break
        papers.append(
            {
                "source": "springer",
                "title": rec.get("title"),
                "doi": rec.get("doi"),
                "abstract": rec.get("abstract"),
                "authors": [
                    a.get("creator") for a in rec.get("creators", []) if a.get("creator")
                ],
                "journal": rec.get("publicationName"),
                "year": (rec.get("publicationDate", "") or "")[:4],
                "publication_date": rec.get("publicationDate"),
                "url": urls[0].get("value") if urls else None,
                "pdf_url": pdf_url,
                "open_access": bool(rec.get("openaccess")),
                "keywords": rec.get("keyword", []),
                "subject_area": rec.get("subject", []),
                "retrieved_at": datetime.utcnow().isoformat(),
            }
        )
    return papers


def search_springer(
    keywords: str,
    year_from: int = None,
    year_to: int = None,
    start: int = 1,
    page_size: int = 25,
) -> List[Dict]:
    q = build_query(keywords, year_from, year_to)
    # Try Open Access first (publicly accessible); fall back to Meta v2 if OA fails
    try_urls = []
    if SPRINGER_OA_API_KEY:
        try_urls.append((OA_URL, SPRINGER_OA_API_KEY))
    if SPRINGER_META_API_KEY and SPRINGER_META_API_KEY not in {SPRINGER_OA_API_KEY}:
        try_urls.append((META_URL, SPRINGER_META_API_KEY))

    last_err = None
    for url, key in try_urls:
        try:
            return _call(url, key, q, start, page_size)
        except requests.HTTPError as e:
            last_err = e
            # If forbidden, try next
            continue
    if last_err:
        raise last_err
    return []
