"""Decide whether an automatic daily Heartbeat collection is still due.

The workflow-level main concurrency lock serializes the decision and the
publisher. A verified same-day feed AND immutable archive suppress duplicates
unless the current eligible membership has actually changed; a recent
verified incomplete attempt imposes a two-hour cooldown. No provider requests here.
"""
from datetime import datetime, time, timezone, timedelta
from pathlib import Path
import json
import hashlib
import re
from prebreakout_session_integrity import publication_policy_valid

# The previous 09:12 cron was absent/delayed on Dec 23–25. The actual
# independent clock at 09:01 on Dec 24 was too early to recover it.
# Start after normal 06:15 market refresh; keep 09:12 as a second clock.
# Same-day immutable coverage, roster fingerprint and cooldown still
# suppress duplicate downloads. No session or eligibility rule changes.
PRIMARY = time(7,47)
RECOVERY = time(8,17)
INCOMPLETE_COOLDOWN = timedelta(hours=2)

def partition_count(eligible):
    """Minimum four deterministic shards; keep every shard within 500 names."""
    if type(eligible) is not int or not 1<=eligible<=4000:
        raise ValueError("eligible denominator outside bounded daily capacity")
    return max(4,(eligible+499)//500)


def eligible_tickers(index, as_of):
    from refresh_prebreakout_scanner import eligible_universe_tickers
    from equity_fund_identity import exclude_verified_funds,exclude_verified_warrants
    from prebreakout_blank_check_identity import exclude_verified_blank_checks
    stocks=json.loads(Path(index).read_text(encoding="utf-8"))["stocks"]
    stocks,_=exclude_verified_funds(stocks,as_of)
    stocks,_=exclude_verified_warrants(stocks,as_of)
    stocks,_=exclude_verified_blank_checks(stocks,as_of)
    return sorted(eligible_universe_tickers(stocks))


def plan_partitions(index, as_of):
    return list(range(partition_count(len(eligible_tickers(index, as_of)))))


def current_membership_changed(root, watch_path, now):
    """Revisit a completed day only when verified eligible membership changes.

    Index byte changes alone (earnings, prices, enrichment) are not a new scan.
    A missing or unreadable roster does not itself justify more provider calls.
    """
    try:
        names=eligible_tickers(root/"data/stocks-index.json",now.date())
        partition_count(len(names))
        fingerprint=hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()
        return json.loads(watch_path.read_text(encoding="utf-8"))["eligible_ticker_set_sha256"]!=fingerprint
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return False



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
        return (publication_policy_valid(payload) and payload["schema"]==schema and stamp.tzinfo is not None
                and stamp.astimezone(timezone.utc).date()==now.date() and stamp<=now
                and payload["publication_membership_reverified"] is True
                and type(n) is int and n>0 and coverage["all_partitions_verified"] is True
                and all(type(coverage[k]) is int and coverage[k]==n for k in ("attempted","distinct"))
                and type(coverage["daily_chart_evaluable"]) is int
                and type(coverage["with_ohlcv"]) is int
                and .75*n<=coverage["daily_chart_evaluable"]<=coverage["with_ohlcv"]<=n
                and len(stamps)==partition_count(n) and all(s.tzinfo is not None and s.astimezone(timezone.utc).date()==now.date() for s in stamps)
                and max(stamps)==stamp and (max(stamps)-min(stamps)).total_seconds()<=900
                and re.fullmatch(r"[a-f0-9]{40}",payload["source_commit"]) is not None
                and all(re.fullmatch(r"[a-f0-9]{64}",payload[k]) is not None for k in
                        ("source_index_sha256","eligible_ticker_set_sha256","publication_index_sha256")))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return False


def incomplete_attempt(path,now):
    try:
        payload=json.loads(path.read_text(encoding="utf-8"))
        stamp=datetime.fromisoformat(payload["generated_at"])
        c=payload["coverage"]; n=c["eligible"]
        stamps=[datetime.fromisoformat(x) for x in payload["partition_captured_at"]]
        if (payload["schema"]=="vestra_heartbeat_geometry_attempt_v1"
            and payload["status"]=="incomplete_chart_coverage"
            and payload["source_index_reverified"] is True
            and stamp.tzinfo is not None and stamp.astimezone(timezone.utc).date()==now.date()
            and stamp<=now and len(stamps)==partition_count(n) and max(stamps)==stamp
            and all(s.tzinfo is not None and s.astimezone(timezone.utc).date()==now.date() for s in stamps)
            and (max(stamps)-min(stamps)).total_seconds()<=900
            and type(n) is int and n>0 and c["all_partitions_verified"] is True
            and all(type(c[k]) is int and c[k]==n for k in ("attempted","distinct"))
            and all(type(c[k]) is int for k in ("daily_chart_evaluable","with_ohlcv"))
            and 0<=c["daily_chart_evaluable"]<.75*n and c["daily_chart_evaluable"]<=c["with_ohlcv"]<=n
            and re.fullmatch(r"[a-f0-9]{40}",payload["source_commit"]) is not None
            and all(re.fullmatch(r"[a-f0-9]{64}",payload[k]) is not None for k in
                    ("source_index_sha256","eligible_ticker_set_sha256"))):
            return stamp
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        pass
    return None


def due(root,event,now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone-aware clock required")
    now=now.astimezone(timezone.utc)
    if event not in ("schedule","workflow_run","push"):
        raise ValueError("only automatic events may use this gate")
    root=Path(root)
    attempt=incomplete_attempt(root/"data/heartbeat-geometry-attempt.json",now)
    if attempt is not None and now-attempt<INCOMPLETE_COOLDOWN:
        return False
    if event=="push":
        # Code updates ordinarily trigger validation, but not repeated full
        # pulls during a recently verified data outage. Manual dispatch is unchanged.
        return True
    if now.weekday()>=5 or now.time()<(RECOVERY if event=="workflow_run" else PRIMARY):
        return False
    watch_path=root/"data/heartbeat-geometry-watch.json"
    complete=(
        completed_publication(watch_path,
                              "vestra_heartbeat_geometry_watch_daily_v1",now)
        and any(completed_publication(root/"data/heartbeat-daily-research"/(now.date().isoformat()+suffix+".json"),
                                  "vestra_daily_geometry_transition_archive_v1",now) for suffix in ("","-session-verified")))
    return not complete or current_membership_changed(root,watch_path,now)


if __name__=="__main__":
    import os
    print("true" if due(Path(__file__).resolve().parents[1],os.environ["GITHUB_EVENT_NAME"],
                        datetime.now(timezone.utc)) else "false")
