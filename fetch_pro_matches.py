#!/usr/bin/env python3
import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "data" / "raw"
BASE_URL = "https://api.opendota.com/api"


class LimitedClient:
    def __init__(self, api_key=None, request_delay=1.0, max_retries=2):
        self.api_key = api_key
        self.request_delay = max(1.0, request_delay)
        self.max_retries = max_retries
        self.last_request_at = 0.0
        self.failures = []

    def get(self, path):
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                return self.get_once(path)
            except Exception as error:
                last_error = error
                if attempt < self.max_retries:
                    print(f"request failed for {path}, retry {attempt + 1}/{self.max_retries}: {error}", flush=True)
        self.failures.append({"path": path, "error": str(last_error), "time": int(time.time())})
        return None

    def get_once(self, path):
        elapsed = time.monotonic() - self.last_request_at
        if self.last_request_at and elapsed < self.request_delay:
            time.sleep(self.request_delay - elapsed)
        url = f"{BASE_URL}{path}"
        separator = "&" if "?" in url else "?"
        if self.api_key:
            url = f"{url}{separator}{urllib.parse.urlencode({'api_key': self.api_key})}"
        request = urllib.request.Request(url, headers={"User-Agent": "bp-pro-match-sync/0.1"})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {error.code}: {detail}") from error
        finally:
            self.last_request_at = time.monotonic()
        return json.loads(body)


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def explorer_match_ids(client, limit):
    sql = f"""
    SELECT match_id
    FROM public_matches
    WHERE lobby_type = 1
      AND game_mode = 2
    ORDER BY match_id DESC
    LIMIT {int(limit)}
    """
    payload = client.get(f"/explorer?{urllib.parse.urlencode({'sql': sql})}")
    rows = (payload or {}).get("rows") or []
    return [row["match_id"] for row in rows if row.get("match_id")]


def pro_match_ids(client):
    payload = client.get("/proMatches") or []
    return [item["match_id"] for item in payload if item.get("match_id")]


def fetch_matches(args):
    client = LimitedClient(args.api_key, args.request_delay, args.max_retries)
    ids = explorer_match_ids(client, args.target)
    source = "explorer"
    if not ids:
        ids = pro_match_ids(client)
        source = "proMatches"
    ids = list(dict.fromkeys(ids))[: args.target]
    write_json(RAW_DIR / "pro_match_ids.json", {"source": source, "target": args.target, "match_ids": ids})
    print(f"selected {len(ids)} match ids from {source}", flush=True)

    synced = skipped = failed = 0
    for index, match_id in enumerate(ids, start=1):
        cache_path = RAW_DIR / "matches" / f"{match_id}.json"
        if cache_path.is_file() and not args.refresh:
            skipped += 1
            continue
        print(f"[{index}/{len(ids)}] syncing match {match_id}", flush=True)
        payload = client.get(f"/matches/{match_id}")
        if not payload:
            failed += 1
            continue
        write_json(cache_path, payload)
        synced += 1

    if client.failures:
        failure_path = RAW_DIR / "failures.jsonl"
        failure_path.parent.mkdir(parents=True, exist_ok=True)
        with failure_path.open("a", encoding="utf-8") as handle:
            for item in client.failures:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    summary = {"selected": len(ids), "synced": synced, "skipped": skipped, "failed": failed}
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


def rebuild(args):
    commands = [
        [sys.executable, "service.py", "--db", args.db, "build-current-roster-analytics"],
        [sys.executable, "service.py", "--db", args.db, "build-bp-matrices"],
        [sys.executable, "service.py", "--db", args.db, "counts"],
    ]
    for command in commands:
        print("\n==>", " ".join(command), flush=True)
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode:
            raise SystemExit(result.returncode)


def main():
    parser = argparse.ArgumentParser(description="Fetch a larger professional match sample for BP analysis.")
    parser.add_argument("--target", type=int, default=2000, help="Target match detail count to fetch.")
    parser.add_argument("--request-delay", type=float, default=1.0, help="Seconds between OpenDota requests.")
    parser.add_argument("--max-retries", type=int, default=2, help="Retries per request.")
    parser.add_argument("--api-key", default=None, help="Optional OpenDota API key.")
    parser.add_argument("--refresh", action="store_true", help="Refetch cached match details.")
    parser.add_argument("--db", default="opendota_bp.db", help="SQLite database path.")
    parser.add_argument("--skip-rebuild", action="store_true", help="Only fetch raw match files.")
    args = parser.parse_args()

    fetch_matches(args)
    if not args.skip_rebuild:
        rebuild(args)


if __name__ == "__main__":
    main()