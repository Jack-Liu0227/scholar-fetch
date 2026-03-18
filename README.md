# Academic Paper Database Downloader

Lightweight Python CLI for collecting alloy and materials-science papers from multiple academic sources into a local `papers/` workspace.

## What It Does

- Searches and downloads from `Elsevier/Scopus`, `Springer Meta`, `Springer Open Access`, and `arXiv`
- Saves PDFs by source and keeps a `download_log.json` for incremental runs
- Supports year filtering, max-result limits, retrying failed items, and basic deduplication
- Can also fetch Elsevier full-text XML through a separate command
- Supports DOI-driven download for Elsevier, Springer, and Wiley
- Uses direct API and publisher-page fallbacks where possible

## Project Layout

```text
database/
├── src/
│   ├── config.py
│   ├── download.py
│   ├── download_arxiv.py
│   ├── download_elsevier.py
│   ├── download_elsevier_xml.py
│   ├── download_springer_meta.py
│   ├── download_springer_oa.py
│   ├── clients/
│   └── stores/
├── papers/
│   ├── arxiv/
│   ├── elsevier/
│   ├── elsevier_xml/
│   ├── springer_meta/
│   └── springer_oa/
├── .env.example
└── requirements.txt
```

## Requirements

- Python 3.10+
- `requests`
- `python-dotenv`
- API keys for the commercial data sources you want to use

Install dependencies:

```bash
pip install -r requirements.txt
```

## Configuration

Copy the example file and fill in only the variables you need:

```powershell
Copy-Item .env.example .env
```

```env
SPRINGER_META_API_KEY=replace_with_springer_meta_v2_key
SPRINGER_OA_API_KEY=replace_with_springer_open_access_key
ELSEVIER_API_KEY=replace_with_elsevier_key
WILEY_TDM_CLIENT_TOKEN=replace_with_wiley_tdm_token
```

Notes:

- `SPRINGER_META_API_KEY` is used by `src.download_springer_meta`
- `SPRINGER_OA_API_KEY` is used by `src.download_springer_oa`
- `ELSEVIER_API_KEY` is required for `src.download_elsevier` and `src.download_elsevier_xml`
- `WILEY_TDM_CLIENT_TOKEN` is only needed for Wiley DOI PDF download

## Usage

Unified multi-source download:

```powershell
python -m src.download "high entropy alloy" ^
  --sources springer_oa springer_meta elsevier arxiv ^
  --max-results 50 ^
  --year-from 2020 ^
  --year-to 2025
```

If `--sources` is omitted, the command runs all four sources.

Download from a single source:

```powershell
python -m src.download_elsevier "high entropy alloy" --max-results 50 --year-from 2020 --year-to 2025
python -m src.download_springer_meta "high entropy alloy" --max-results 50 --year-from 2020 --year-to 2025
python -m src.download_springer_oa "high entropy alloy" --max-results 50 --year-from 2020 --year-to 2025
python -m src.download_arxiv "high entropy alloy" --max-results 50 --year-from 2020 --year-to 2025
```

Download Elsevier full-text XML:

```powershell
python -m src.download_elsevier_xml "high entropy alloy" --max-results 50 --year-from 2020 --year-to 2025
```

Download by DOI:

```powershell
python -m src.download_by_doi --doi 10.1016/j.matlet.2021.130871
python -m src.download_by_doi --file .\dois.txt --fallback-meta
python -m src.download_by_doi --query "high entropy alloy" --year 2024 --max-results 20
```

Retry all records even if they already appear in the logs:

```powershell
python -m src.download "high entropy alloy" --sources elsevier arxiv --retry-all
python -m src.download_elsevier_xml "high entropy alloy" --retry-all
```

## Output

Each downloader writes files under `papers/<source>/` and maintains a `download_log.json` alongside them.

DOI downloads are written under `papers/by_doi/<provider>/<download_type>/`.

Typical statuses in the logs:

- `saved`: file downloaded successfully
- `fail`: request or parsing failed

## Source Notes

- Elsevier search uses the Scopus Search API and may fall back from `COMPLETE` to `STANDARD` view when a key has lower privileges.
- Springer Meta and Springer OA may reject year filters on lower API tiers; the code retries without the year range when that happens.
- arXiv works without API keys.
- `src/stores/` exists in the repository, but the current CLI flow writes directly to the `papers/` folders and JSON logs.

## Limitations

- This project does not bypass publisher access controls.
- PDF availability depends on API permissions, publisher policy, and open-access availability.
- The repository currently contains sample downloaded papers under `papers/`; treat that directory as runtime data, not source code.
