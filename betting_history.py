"""Append timestamped provider odds to the public betting history archive."""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

ARCHIVE_DIR = Path(__file__).resolve().parent / "betting-history"
MAX_FILE_BYTES = 90 * 1024 * 1024
_lock = threading.Lock()


def archive_odds(sport: str, source: str, market: str, data, *, event_id=None) -> None:
    if sport not in ("NFL", "CFB", "CBB") or source not in ("espn", "odds-api", "sportsgameodds"):
        raise ValueError("Invalid betting history sport or source.")
    now = datetime.now(timezone.utc)
    record = {
        "captured_at": now.isoformat(),
        "sport": sport,
        "source": source,
        "market": market,
        "data": data,
    }
    if event_id is not None:
        record["event_id"] = str(event_id)
    encoded = (json.dumps(record, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    folder = ARCHIVE_DIR / sport.lower() / source
    date = now.date().isoformat()
    with _lock:
        if len(encoded) > MAX_FILE_BYTES:
            raise ValueError("A betting history record exceeds the GitHub-safe file size limit.")
        folder.mkdir(parents=True, exist_ok=True)
        part = 0
        while True:
            suffix = f"-{part:03}" if part else ""
            path = folder / f"{date}{suffix}.jsonl"
            size = path.stat().st_size if path.exists() else 0
            if size + len(encoded) <= MAX_FILE_BYTES:
                break
            part += 1
        with path.open("ab") as archive:
            archive.write(encoded)
