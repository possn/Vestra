"""Read verified, bounded official BLS source captures; never substitute result estimates."""
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent / "macro-official-snapshots"
MAX_SCHEDULE_AGE=timedelta(days=2)


def read_bls_monthly_snapshot(url, *, now=None, historical_reference=False):
    """Return original bytes and observed capture time or no evidence.

    Historical reference months can use the exact archived official monthly
    schedule. Future dates require a recent snapshot; transport status is
    explicitly not a live refresh.
    """
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None or not re.fullmatch(r"https://www\.bls\.gov/schedule/\d{4}/\d{2}_sched_list\.htm",url):
        return None
    try:
        manifest=json.loads((ROOT/"manifest.json").read_text())
        if manifest.get("schema")!="vestra_official_macro_source_snapshot_v1":
            return None
        record=manifest["sources"][url]
        capture=datetime.fromisoformat(record["captured_at"])
        if capture.tzinfo is None or capture>now or record.get("http_status")!=200:
            return None
        if not historical_reference and now-capture>MAX_SCHEDULE_AGE:
            return None
        name=record["file"]
        if not re.fullmatch(r"bls-\d{4}-\d{2}\.html\.gz",name):
            return None
        raw=gzip.decompress((ROOT/name).read_bytes())
        if hashlib.sha256(raw).hexdigest()!=record["sha256"]:
            return None
        return raw,record["captured_at"]
    except (OSError,ValueError,TypeError,KeyError,AttributeError,EOFError):
        return None
