"""Decide whether an automatic daily Heartbeat collection is still due.

The workflow-level main concurrency lock serializes the decision and the
publisher. Only a verified same-day feed AND immutable archive suppress
a normal schedule or late independent recovery. No provider requests here.
"""
from datetime import datetime, time, timezone
from pathlib import Path
import json
import re

PRIMARY = time(9,12)
RECOVERY = time(10,42)


def completed_publication(path, schema, now):
    try:
        payload=json.loads(path.read_text(encoding="utf-8"))
        stamp=datetime.fromisoformat(payload["generated_at"])
        coverage=payload["coverage"]
        n=coverage["eligible"]
        stamps=[datetime.fromisoformat(x) for x in payload["partition_captured_at"]]
        if schema=="vestra_heartbeat_geometry_watch_daily_v1":
            watch=payload["heartbeat_geometry_first_watch"]
            if (watch["policy"]!="heartbeat_geometry_first_watch_v1" or
                    watch["captured_at"]!=payload["generated_at"] or
                    watch["probability_calibrated"] is not False or
                    not isinstance(watch["rows"],list)):
                return False
        elif (payload["scope"]!="complete_same_daily_run_near_transition_cases"
              or payload["selection_input_policy"]!="complete_geometry_selection_input_v1"
              or payload["research_only"] is not True or payload["probability_calibrated"] is not False
              or not isinstance(payload["rows"],list)):
            return False
        return (payload["schema"]==schema and stamp.tzinfo is not None
                and stamp.astimezone(timezone.utc).date()==now.date() and stamp<=now
                and payload["publication_membership_reverified"] is True
                and type(n) is int and n>0 and coverage["all_partitions_verified"] is True
                and all(type(coverage[k]) is int and coverage[k]==n for k in ("attempted","distinct"))
                and type(coverage["daily_chart_evaluable"]) is int
                and type(coverage["with_ohlcv"]) is int
                and .75*n<=coverage["daily_chart_evaluable"]<=coverage["with_ohlcv"]<=n
                and len(stamps)==4 and all(s.tzinfo is not None and s.astimezone(timezone.utc).date()==now.date() for s in stamps)
                and max(stamps)==stamp and (max(stamps)-min(stamps)).total_seconds()<=900
                and re.fullmatch(r"[a-f0-9]{40}",payload["source_commit"]) is not None
                and all(re.fullmatch(r"[a-f0-9]{64}",payload[k]) is not None for k in
                        ("source_index_sha256","eligible_ticker_set_sha256","publication_index_sha256")))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return False


def due(root,event,now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone-aware clock required")
    now=now.astimezone(timezone.utc)
    if event not in ("schedule","workflow_run"):
        raise ValueError("only automatic events may use this gate")
    if now.weekday()>=5 or now.time()<(RECOVERY if event=="workflow_run" else PRIMARY):
        return False
    root=Path(root)
    return not (
        completed_publication(root/"data/heartbeat-geometry-watch.json",
                              "vestra_heartbeat_geometry_watch_daily_v1",now)
        and completed_publication(root/"data/heartbeat-daily-research"/(now.date().isoformat()+".json"),
                                  "vestra_daily_geometry_transition_archive_v1",now))


if __name__=="__main__":
    import os
    print("true" if due(Path(__file__).resolve().parents[1],os.environ["GITHUB_EVENT_NAME"],
                        datetime.now(timezone.utc)) else "false")
