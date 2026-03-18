import json
from pathlib import Path
from typing import Iterable, Dict
from .base import PaperStore

class JsonStore(PaperStore):
    def __init__(self, path: str = "papers.json"):
        self.path = Path(path)

    def save(self, papers: Iterable[Dict]) -> None:
        papers = list(papers)
        if not papers:
            return

        # load existing list
        existing = []
        if self.path.exists():
            try:
                existing = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                existing = []

        def key(item: Dict) -> tuple:
            # prefer DOI, fallback to URL, then title
            return (
                item.get("source"),
                item.get("doi") or "",
                item.get("url") or "",
                item.get("title") or "",
            )

        merged = {key(item): item for item in existing}
        for p in papers:
            merged[key(p)] = p  # newer overwrites older duplicate

        output = list(merged.values())
        self.path.write_text(
            json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
        )
