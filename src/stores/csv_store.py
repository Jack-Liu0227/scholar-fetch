import csv
from pathlib import Path
from typing import Iterable, Dict
from .base import PaperStore

class CsvStore(PaperStore):
    def __init__(self, path: str = "papers.csv"):
        self.path = Path(path)

    def save(self, papers: Iterable[Dict]) -> None:
        papers = list(papers)
        if not papers:
            return
        headers = sorted(papers[0].keys())

        # read existing to build dedup set
        seen = set()
        if self.path.exists():
            with self.path.open("r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    k = (row.get("source"), row.get("doi"), row.get("url"), row.get("title"))
                    seen.add(k)

        write_header = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            if write_header:
                writer.writeheader()
            for p in papers:
                k = (p.get("source"), p.get("doi"), p.get("url"), p.get("title"))
                if k in seen:
                    continue
                seen.add(k)
                writer.writerow(p)
