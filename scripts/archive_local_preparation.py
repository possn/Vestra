"""Preserve exact, published daily local-base observations for prospective review.

Only the verified publication step calls this, after the current roster has
been revalidated. Archive the exact public bytes, including an abstention.
Never rewrite first captures, infer a price path, or promote a signal.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from prebreakout_structural_cycle import LOCAL_BASE_POLICY, local_base_watch_valid

SCHEMA = "vestra_heartbeat_geometry_watch_daily_v1"
SESSION_POLICY = "known_us_core_session_continuity_v1"


def stamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("unqualified capture time")
    return dt.astimezone(timezone.utc)


def archive_publication(raw: bytes, root: Path, now: datetime | None = None) -> Path:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("unqualified publication time")
    now = now.astimezone(timezone.utc)
    feed = json.loads(raw)
    if (feed.get("schema") != SCHEMA or feed.get("chart_session_policy") != SESSION_POLICY
            or feed.get("publication_membership_reverified") is not True):
        raise ValueError("not a reverified production daily census")
    for key, width in (("source_commit", 40), ("source_index_sha256", 64),
                       ("eligible_ticker_set_sha256", 64), ("publication_index_sha256", 64)):
        if not isinstance(feed.get(key), str) or not re.fullmatch(rf"[a-f0-9]{{{width}}}", feed[key]):
            raise ValueError("missing publication provenance")
    capture = stamp(feed["generated_at"])
    if not 0 <= (now-capture).total_seconds() < 1800 or now.date() != capture.date():
        raise ValueError("not this half-hour production publication")
    coverage = feed.get("coverage", {})
    n = coverage.get("eligible")
    valid = coverage.get("daily_chart_evaluable")
    ohlcv = coverage.get("with_ohlcv")
    if (type(n) is not int or n <= 0 or type(valid) is not int or type(ohlcv) is not int
            or not 0 < valid <= ohlcv <= n or valid/n < .75
            or coverage.get("attempted") != n or coverage.get("distinct") != n
            or coverage.get("all_partitions_verified") is not True):
        raise ValueError("incomplete chart census")
    parts = feed.get("partition_captured_at")
    if not isinstance(parts, list) or not parts:
        raise ValueError("missing partition provenance")
    dates = [stamp(x) for x in parts]
    if max(dates) != capture or any(x.date() != capture.date() or (capture-x).total_seconds() > 900 for x in dates):
        raise ValueError("mixed capture periods")
    watch = feed.get("heartbeat_local_base_watch")
    if (not isinstance(watch, dict) or watch.get("policy") != LOCAL_BASE_POLICY
            or watch.get("scope") != "observed_recent_same_day_research_only"
            or watch.get("captured_at") != feed["generated_at"]
            or watch.get("research_only") is not True or watch.get("no_eligibility_effect") is not True
            or watch.get("probability_calibrated") is not False or not isinstance(watch.get("rows"), list)
            or len(watch["rows"]) > 4):
        raise ValueError("invalid or absent local preparation envelope")
    geometry = feed.get("heartbeat_geometry_first_watch", {}).get("rows")
    if not isinstance(geometry, list):
        raise ValueError("missing independent geometry envelope")
    seen = {r["ticker"] for r in geometry}
    for row in watch["rows"]:
        partition = row.get("daily_partition")
        if (not local_base_watch_valid(row) or row["ticker"] in seen or type(partition) is not int
                or not 0 <= partition < len(parts) or row["verified_at"] != parts[partition]
                or not dates[partition] <= stamp(row["source_read_at"]) <= now
                or stamp(row["source_read_at"]).date() != capture.date()
                or row["last_session"] >= capture.date().isoformat()):
            raise ValueError("invalid, duplicate or carried local preparation")
        seen.add(row["ticker"])
    digest = hashlib.sha256(raw).hexdigest()
    filename = capture.strftime("%Y%m%dT%H%M%S%fZ") + "-" + digest + ".json"
    path = root / capture.date().isoformat() / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(raw)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ValueError("immutable archive content mismatch")
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publication", type=Path, required=True)
    parser.add_argument("--archive-dir", type=Path, required=True)
    args = parser.parse_args()
    path = archive_publication(args.publication.read_bytes(), args.archive_dir)
    print("Archived exact daily local preparation:", path)


if __name__ == "__main__":
    main()
