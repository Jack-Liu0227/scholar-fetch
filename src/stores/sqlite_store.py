import sqlite3
from typing import Iterable, Dict
from .base import PaperStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT,
    title TEXT,
    doi TEXT,
    abstract TEXT,
    authors TEXT,
    journal TEXT,
    year INTEGER,
    publication_date TEXT,
    url TEXT,
    open_access INTEGER,
    keywords TEXT,
    subject_area TEXT,
    retrieved_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_papers_source_doi_url_title
ON papers(source, doi, url, title);
"""

class SqliteStore(PaperStore):
    def __init__(self, path: str = "papers.sqlite"):
        self.conn = sqlite3.connect(path)
        self.conn.execute(_SCHEMA)

    def save(self, papers: Iterable[Dict]) -> None:
        papers = list(papers)
        if not papers:
            return
        rows = [
            (
                p.get("source"),
                p.get("title"),
                p.get("doi"),
                p.get("abstract"),
                "; ".join(p.get("authors", [])),
                p.get("journal"),
                p.get("year"),
                p.get("publication_date"),
                p.get("url"),
                int(bool(p.get("open_access"))),
                "; ".join(p.get("keywords", [])),
                "; ".join(p.get("subject_area", [])),
                p.get("retrieved_at"),
            )
            for p in papers
        ]
        self.conn.executemany(
            """INSERT OR IGNORE INTO papers
            (source,title,doi,abstract,authors,journal,year,publication_date,url,open_access,keywords,subject_area,retrieved_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        self.conn.commit()
