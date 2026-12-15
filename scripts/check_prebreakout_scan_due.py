#!/usr/bin/env python3
"""Allow a live retry only for a due scanner slot without a published immutable snapshot."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from prebreakout_scan_calendar import SLOT_HOURS, scheduled_scan_slots

ROOT=Path(__file__).resolve().parents[1]

def should_scan(now:datetime, archive:Path, *, force_current_slot:bool=False)->bool:
    if now.tzinfo is None:
        raise ValueError("UTC-aware clock required")
    now=now.astimezone(timezone.utc)
    slot=now.hour//6
    # Deploys may start an approved window early, not add weekend windows.
    if slot not in scheduled_scan_slots(now.date()):
        return False
    scheduled_hour=SLOT_HOURS[slot]
    # Never manufacture an earlier slot's snapshot or run ahead of its scheduled time.
    if not force_current_slot and (now.hour,now.minute)<(scheduled_hour,10):
        return False
    file=archive/str(now.year)/"slots"/f"{now.date().isoformat()}-slot{slot}.json"
    # Existing slot is immutable, even if damaged: signal operational alert, not overwrite.
    return not file.exists()

def utc_slot_key(now):
    utc = now.astimezone(timezone.utc)
    return f"{utc.date().isoformat()}-slot{utc.hour // 6}"


def earnings_clock_in_current_slot(now, started, completed):
    """Only use a successful earnings run during its original UTC scanner slot."""
    try:
        begin, end = (datetime.fromisoformat(value.replace("Z", "+00:00"))
                      for value in (started, completed))
        if any(value.tzinfo is None for value in (now, begin, end)):
            return False
    except (AttributeError, ValueError):
        return False
    return begin <= end <= now and utc_slot_key(begin) == utc_slot_key(end) == utc_slot_key(now)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--archive",type=Path,default=ROOT/"data/prebreakout-history")
    parser.add_argument("--force-current-slot",action="store_true",
                        help="allow a code-change scan early in a scheduled slot, never outside the calendar")
    args=parser.parse_args()
    now=datetime.now(timezone.utc)
    enabled=should_scan(now,args.archive,force_current_slot=args.force_current_slot)
    slot_key = utc_slot_key(now)
    expected = os.environ.get("EXPECTED_SCANNER_SLOT")
    if expected:
        enabled = enabled and expected == slot_key
    earnings_clock = os.environ.get("EARNINGS_CLOCK") == "true"
    if earnings_clock:
        enabled = enabled and earnings_clock_in_current_slot(
            now, os.environ.get("EARNINGS_CLOCK_STARTED"),
            os.environ.get("EARNINGS_CLOCK_COMPLETED"))
    output=os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output,"a",encoding="utf-8") as f:
            f.write(f"scan={'true' if enabled else 'false'}\\n".replace("\\n","\n"))
            if enabled and earnings_clock:
                f.write(f"expected_slot={slot_key}\n")
    print(json.dumps({"utc_now":now.isoformat(),"slot":now.hour//6,"scan":enabled}))
