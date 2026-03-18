import json
import pathlib


DEBUG_PATH = pathlib.Path("papers") / "resolve_debug.json"
LOG_PATH = pathlib.Path("papers") / "download_log.json"


def main():
    if not DEBUG_PATH.exists():
        print("resolve_debug.json not found")
        return
    if not LOG_PATH.exists():
        print("download_log.json not found")
        return

    debug_rows = json.loads(DEBUG_PATH.read_text(encoding="utf-8"))
    logs = json.loads(LOG_PATH.read_text(encoding="utf-8"))

    debug_index = {(d.get("doi"), d.get("title")): d for d in debug_rows}

    updated = 0
    for entry in logs:
        key = (entry.get("doi"), entry.get("title"))
        info = debug_index.get(key)
        if not info:
            continue
        entry["resolve_debug"] = {
            "scopus_id": info.get("scopus_id"),
            "scidir": info.get("scidir"),
            "crossref": info.get("crossref"),
        }
        if info.get("scidir"):
            entry["pdf_url"] = info.get("scidir")
        elif info.get("crossref"):
            entry["pdf_url"] = info.get("crossref")
        updated += 1

    LOG_PATH.write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"updated {updated} entries in download_log.json")


if __name__ == "__main__":
    main()
