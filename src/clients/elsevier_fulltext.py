from urllib.parse import quote

import requests

from ..config import ELSEVIER_API_KEY

BASE_URL = "https://api.elsevier.com/content/article"


def fetch_fulltext_xml(
    identifier: str,
    id_type: str = "doi",
    session: requests.Session | None = None,
    timeout: int = 30,
) -> bytes:
    if not ELSEVIER_API_KEY:
        raise RuntimeError("ELSEVIER_API_KEY missing")
    if id_type not in {"doi", "pii"}:
        raise ValueError("id_type must be 'doi' or 'pii'")
    if not identifier:
        raise ValueError("identifier is empty")

    client = session or requests
    url = f"{BASE_URL}/{id_type}/{quote(identifier, safe='')}"
    headers = {"X-ELS-APIKey": ELSEVIER_API_KEY, "Accept": "text/xml"}
    try_params = [
        {"httpAccept": "text/xml", "view": "FULL"},
        {"httpAccept": "application/xml", "view": "FULL"},
        {"httpAccept": "text/xml"},
    ]

    last_err = None
    for params in try_params:
        try:
            resp = client.get(url, params=params, headers=headers, timeout=timeout)
            resp.raise_for_status()
            body = resp.content
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if b"<" not in body:
                raise ValueError(f"non-xml payload ({content_type or 'unknown'})")
            return body
        except Exception as e:
            last_err = e
            continue

    if last_err:
        raise last_err
    raise RuntimeError("failed to fetch fulltext XML")
