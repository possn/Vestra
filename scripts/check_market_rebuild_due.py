#!/usr/bin/env python3
"""Decide whether a fresh canonical market rebuild is needed today (UTC)."""
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from expanded_discovery_clock import (REPO, WORKFLOW as SOURCE_WORKFLOW, gh_json, day_runs,
    artifact_names, complete_source_names, previous_complete)

MARKET_WORKFLOW=".github/workflows/update-market-data.yml"
MACRO_WORKFLOW=".github/workflows/update-macro-events.yml"
SCANNER_WORKFLOW=".github/workflows/refresh-prebreakout-scanner.yml"
MAX_DAILY_DISPATCHES=3
RETRY_INTERVAL=timedelta(hours=1)

ROOT = Path(__file__).resolve().parents[1]

def due(payload, today):
    if not isinstance(payload, dict):
        return True
    stamp = payload.get("generated_at")
    if not isinstance(stamp, str):
        return True
    try:
        observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if observed.tzinfo is None:
            return True
        # Future-dated snapshots cannot prove a genuine rebuild completed today.
        published=observed.astimezone(timezone.utc).date()
        return published != today
    except ValueError:
        return True

def utc_stamp(stamp):
    value=datetime.fromisoformat(stamp.replace("Z","+00:00"))
    if value.tzinfo is None:raise ValueError("unverified clock")
    return value.astimezone(timezone.utc)


def own_main_run(run,repo,workflow,now):
    return ((run.get("repository") or {}).get("full_name")==repo
            and (run.get("head_repository") or {}).get("full_name")==repo
            and run.get("head_branch")=="main"
            and run.get("path","").split("@")[0]==workflow
            and utc_stamp(run["created_at"]).date()==now.date())


def market_runs(repo,now,read=gh_json):
    response=read(f"repos/{repo}/actions/workflows/update-market-data.yml/runs?branch=main&created={now.date()}&per_page=100")
    runs=response["workflow_runs"]
    if len(runs)!=response["total_count"]:
        raise ValueError("incomplete canonical recovery inventory")
    if any(not own_main_run(r,repo,MARKET_WORKFLOW,now) or
           r.get("event") not in ("schedule","workflow_dispatch","push") for r in runs):
        raise ValueError("unverified canonical recovery inventory")
    return runs


def eligible_clock(event,upstream,repo,now,read=gh_json):
    # Existing scheduled checks remain available even if no upstream source
    # completed. The added independent clock cannot trust PR/foreign runs,
    # skip-only artifacts, old days, or assertions embedded in a webhook.
    if event in ("schedule","workflow_dispatch"):return True
    if event=="push":
        if not 10<=now.hour<=14:return False
        # A scoped recovery implementation push may recover today's already
        # completed source; it is not an unconditional market rebuild.
        return previous_complete(repo,day_runs(repo,now,read),read=read) is not None
    if event!="workflow_run" or not upstream:return False
    run=read(f"repos/{repo}/actions/runs/{int(upstream['id'])}")
    if run.get("status")!="completed" or run.get("conclusion")!="success":return False
    path=run.get("path","").split("@")[0]
    if path==MACRO_WORKFLOW:
        return (10<=now.hour<=14 and own_main_run(run,repo,MACRO_WORKFLOW,now) and run.get("event")=="schedule"
                and 10<=utc_stamp(run["created_at"]).hour<=14)
    # The source often finishes before 10 UTC. A separate normal scanner
    # completion also recovers successful reruns that lack a new source event.
    # It is only a clock; a complete own-main source is still mandatory.
    if path==SCANNER_WORKFLOW:
        return (8<=now.hour<=14 and own_main_run(run,repo,SCANNER_WORKFLOW,now)
                and run.get("event")=="schedule"
                and previous_complete(repo,day_runs(repo,now,read),read=read) is not None)
    if not 6<=now.hour<=14:return False
    if path!=SOURCE_WORKFLOW or not own_main_run(run,repo,SOURCE_WORKFLOW,now):return False
    if run.get("event") not in ("schedule","workflow_dispatch"):return False
    return (any(r["id"]==run["id"] for r in day_runs(repo,now,read))
            and complete_source_names(artifact_names(repo,run["id"],read)))


def recovery_due(payload,repo,now,event,upstream=None,read=gh_json):
    if repo!=REPO or now.tzinfo is None:raise ValueError("unverified repo or clock")
    now=now.astimezone(timezone.utc)
    if not due(payload,now.date()):return False,"publication_already_current"
    if not eligible_clock(event,upstream,repo,now,read):return False,"clock_not_authorized_or_outside_window"
    runs=market_runs(repo,now,read)
    if any(r.get("status")!="completed" for r in runs):return False,"canonical_rebuild_active"
    if sum(r["event"]=="workflow_dispatch" for r in runs)>=MAX_DAILY_DISPATCHES:
        return False,"daily_recovery_dispatch_limit"
    if any(now-utc_stamp(r["updated_at"])<RETRY_INTERVAL for r in runs):
        return False,"recent_canonical_rebuild_attempt"
    return True,"missing_current_publication"


def main():
    try:
        payload = json.loads((ROOT / "data/stocks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    event=os.environ["GITHUB_EVENT_NAME"]
    body=json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    needs_rebuild,reason=recovery_due(payload,os.environ["GITHUB_REPOSITORY"],
        datetime.now(timezone.utc),event,body.get("workflow_run"))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"rebuild={'true' if needs_rebuild else 'false'}\n")
    print(f"Canonical rebuild recovery needed: {needs_rebuild} ({reason})")

if __name__ == "__main__":
    main()
