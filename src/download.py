import argparse
from typing import List

from src.download_springer_oa import download_oa
from src.download_springer_meta import download_meta
from src.download_elsevier import download_elsevier
from src.download_arxiv import download_arxiv


def parse_sources(raw: List[str]) -> List[str]:
    all_sources = {"springer_oa", "springer_meta", "elsevier", "arxiv"}
    if not raw:
        return list(all_sources)
    unknown = set(raw) - all_sources
    if unknown:
        raise ValueError(f"Unknown sources: {', '.join(sorted(unknown))}")
    return list(dict.fromkeys(raw))  # keep order, unique


def main():
    parser = argparse.ArgumentParser(
        description="Unified downloader for Springer OA / Springer Meta v2 / Elsevier Scopus / arXiv."
    )
    parser.add_argument("keywords", help="Search keywords")
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=["springer_oa", "springer_meta", "elsevier", "arxiv"],
        help="Which sources to run (default: all)",
    )
    parser.add_argument("--max-results", type=int, default=50, help="Max records per source")
    parser.add_argument("--year-from", type=int, help="Start publication year")
    parser.add_argument("--year-to", type=int, help="End publication year")
    parser.add_argument(
        "--retry-all",
        action="store_true",
        help="Process all records even if already saved or skipped in logs.",
    )
    args = parser.parse_args()

    sources = parse_sources(args.sources)

    if "springer_oa" in sources:
        download_oa(
            keywords=args.keywords,
            max_results=args.max_results,
            year_from=args.year_from,
            year_to=args.year_to,
        )

    if "springer_meta" in sources:
        download_meta(
            keywords=args.keywords,
            max_results=args.max_results,
            year_from=args.year_from,
            year_to=args.year_to,
        )

    if "elsevier" in sources:
        download_elsevier(
            keywords=args.keywords,
            max_results=args.max_results,
            year_from=args.year_from,
            year_to=args.year_to,
            retry_all=args.retry_all,
        )

    if "arxiv" in sources:
        download_arxiv(
            keywords=args.keywords,
            max_results=args.max_results,
            year_from=args.year_from,
            year_to=args.year_to,
            retry_all=args.retry_all,
        )


if __name__ == "__main__":
    main()
