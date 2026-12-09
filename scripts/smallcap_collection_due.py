"""Choose one ordinary Small Caps budget per 4h slot, with exact input identity."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

INDEX = Path("data/stocks-index.json")
REPORT = Path("data/breakout-lab-smallcap-ohlcv-research.json")
MARKER = ".github/triggers/market-data-rebuild.txt"
CANONICAL = "Update market data"
SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Decision:
    collect: bool
    reason: str


def stamp(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def slot_for(dt):
    dt = dt.astimezone(timezone.utc)
    return 6 * dt.toordinal() + dt.hour // 4


def decide(event, payload, previous, index_hash, index_time, now, marker_changed=False):
    if index_time is None or index_time > now:
        return Decision(False, "invalid-canonical-index-time")
    if event == "push" and marker_changed is not False:
        # Even if main moved past the incoming push, the paired canonical
        # workflow, not this code-triggered job, can attest a fresh rebuild.
        return Decision(False, "await-canonical-rebuild-after-marker")
    if event == "workflow_dispatch":
        return Decision(True, "explicit-manual-collection")

    last = stamp(previous.get("generated_at"))
    observed = last is not None and last <= now
    last_slot = max(slot_for(last), previous["slot"]) if (
        observed and type(previous.get("slot")) is int and 0 <= previous["slot"] <= slot_for(now)
    ) else slot_for(last) if observed else None
    if last_slot == slot_for(now):
        return Decision(False, "current-slot-already-published")

    run = payload.get("workflow_run") or {}
    if event == "workflow_run" and run.get("name") == CANONICAL:
        started = stamp(run.get("run_started_at"))
        ended = stamp(run.get("updated_at"))
        verified_window = (run.get("conclusion") == "success"
                           and run.get("head_branch") == "main"
                           and started is not None and ended is not None
                           and started <= index_time <= ended)
        if not verified_window:
            # Failed/skipped/deferred builds can still leave a green workflow.
            # Do not let its completion claim that stale input was rebuilt.
            return Decision(False, "no-new-canonical-input-from-trigger")
        prior_vintage = stamp(previous.get("universe_source_index_generated_at")) if observed else None
        if prior_vintage is not None and prior_vintage > last:
            prior_vintage = None
        previous_input_time = prior_vintage or (last if observed else None)
        if (previous.get("universe_source_index_sha256") != index_hash
                and (previous_input_time is None or index_time > previous_input_time)):
            return Decision(True, "new-canonical-index-unused-slot")
    if event == "push":
        return Decision(True, "code-push-unused-slot")
    if not observed or now - last >= timedelta(hours=3, minutes=30):
        return Decision(True, "ordinary-refresh-due")
    return Decision(False, "ordinary-refresh-not-due")


def _marker_blob(sha):
    def read():
        result = subprocess.run(["git", "rev-parse", "--verify", f"{sha}:{MARKER}"],
                                capture_output=True, text=True, check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    blob = read()
    if blob is None:
        result = subprocess.run(["git", "fetch", "--quiet", "--filter=blob:none", "--depth=1", "origin", sha],
                                capture_output=True, text=True, check=False)
        if result.returncode == 0:
            blob = read()
    return blob


def marker_change(payload):
    before, after = payload.get("before"), payload.get("after")
    if not all(isinstance(s, str) and SHA.fullmatch(s) and s != "0"*40 for s in (before, after)):
        return None
    old, new = _marker_blob(before), _marker_blob(after)
    return None if old is None or new is None else old != new


def _read_previous():
    try:
        report = json.loads(REPORT.read_text(encoding="utf-8"))
        return report if isinstance(report, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def main():
    event = os.environ["GITHUB_EVENT_NAME"]
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    index_bytes = INDEX.read_bytes()
    index_hash = hashlib.sha256(index_bytes).hexdigest()
    index_time = stamp(json.loads(index_bytes).get("generated_at"))
    now = datetime.now(timezone.utc)
    previous = _read_previous()
    result = decide(event, payload, previous, index_hash, index_time, now,
                    marker_change(payload) if event == "push" else False)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"collect={str(result.collect).lower()}\nreason={result.reason}\n")
        out.write(f"slot={slot_for(now)}\nindex_sha256={index_hash}\n")
        out.write(f"index_generated_at={index_time.isoformat() if index_time else ''}\n")
    print(f"Small Caps collection: {result.reason}; index={index_hash}; generated={index_time}")


if __name__ == "__main__":
    main()
