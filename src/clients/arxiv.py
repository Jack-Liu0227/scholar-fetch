import datetime
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

import requests

BASE_URL = "http://export.arxiv.org/api/query"


def _format_date_range(year_from: Optional[int], year_to: Optional[int]) -> Optional[str]:
    """Build submittedDate range filter accepted by arXiv API."""
    if not year_from and not year_to:
        return None
    start = f"{year_from:04d}01010000" if year_from else "000001010000"
    end = f"{year_to:04d}12312359" if year_to else "999912312359"
    return f"submittedDate:[{start} TO {end}]"


def build_query(keywords: str, year_from: Optional[int], year_to: Optional[int]) -> str:
    terms = []
    if keywords:
        cleaned = keywords.replace('"', "").strip()
        terms.append(f'all:"{cleaned}"')
    date_range = _format_date_range(year_from, year_to)
    if date_range:
        terms.append(date_range)
    return " AND ".join(terms) if terms else "all:*"


def _parse_entries(xml_text: str) -> List[Dict]:
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(xml_text)
    papers: List[Dict] = []
    for entry in root.findall("atom:entry", ns):
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip()
        published = entry.findtext("atom:published", default="", namespaces=ns) or ""
        url = entry.findtext("atom:id", default="", namespaces=ns) or None
        doi = entry.findtext("arxiv:doi", default=None, namespaces=ns)

        pdf_url = None
        for ln in entry.findall("atom:link", ns):
            href = ln.attrib.get("href")
            if ln.attrib.get("type") == "application/pdf":
                pdf_url = href
                break
        if not pdf_url and url and "/abs/" in url:
            pdf_url = url.replace("/abs/", "/pdf/") + ".pdf"

        authors = [a.findtext("atom:name", default="", namespaces=ns) for a in entry.findall("atom:author", ns)]
        authors = [a for a in authors if a]

        categories = [c.attrib.get("term") for c in entry.findall("atom:category", ns) if c.attrib.get("term")]

        papers.append(
            {
                "source": "arxiv",
                "title": title,
                "doi": doi,
                "abstract": summary,
                "authors": authors,
                "journal": "arXiv",
                "year": published[:4] if published else None,
                "publication_date": published,
                "url": url,
                "pdf_url": pdf_url,
                "open_access": True,
                "keywords": categories,
                "subject_area": categories,
                "retrieved_at": datetime.datetime.utcnow().isoformat(),
                "arxiv_id": url.split("/")[-1] if url else None,
            }
        )
    return papers


def search_arxiv(
    keywords: str,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    start: int = 0,
    max_results: int = 25,
    session: Optional[requests.Session] = None,
) -> List[Dict]:
    query = build_query(keywords, year_from, year_to)
    params = {
        "search_query": query,
        "start": start,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    client = session or requests
    resp = client.get(BASE_URL, params=params, timeout=20, headers={"User-Agent": "arxiv-downloader/1.0"})
    resp.raise_for_status()
    return _parse_entries(resp.text)
