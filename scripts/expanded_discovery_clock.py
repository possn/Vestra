"""Recover a genuinely missed daily US research clock without repeating chart work."""
from datetime import datetime, timezone, timedelta
import argparse
import json
import os
import subprocess
from pathlib import Path
from nyse_arca_core_calendar import core_sessions

REPO = "possn/Vestra"
WORKFLOW = ".github/workflows/expanded-discovery-preview.yml"
SKIP_ARTIFACT = "expanded-discovery-clock-skip"
POLICY = "expanded_discovery_clock_v1"

def gh_json(path):
    return json.loads(subprocess.check_output(["gh", "api", path], text=True, timeout=30))

def day_runs(repo, now, read=gh_json):
    if repo != REPO or now.tzinfo is None:
        raise ValueError("unverified repository or clock")
    day = now.astimezone(timezone.utc).date()
    result = read(f"repos/{repo}/actions/workflows/expanded-discovery-preview.yml/runs?branch=main&created={day}&per_page=100")
    runs = result["workflow_runs"]
    if result["total_count"] != len(runs):
        raise ValueError("incomplete clock history")
    return [r for r in runs if r.get("event") in ("schedule", "workflow_dispatch")
            and r.get("head_branch") == "main" and (r.get("head_repository") or {}).get("full_name") == repo
            and (r.get("repository") or {}).get("full_name") == repo
            and r.get("path", "").split("@")[0] == WORKFLOW
            and datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).astimezone(timezone.utc).date() == day]

def artifact_names(repo, run_id, read=gh_json):
    r = read(f"repos/{repo}/actions/runs/{int(run_id)}/artifacts?per_page=100")
    rows = r["artifacts"]
    if len(rows) != r["total_count"] or any(a.get("expired") is not False for a in rows):
        raise ValueError("incomplete or expired artifact inventory")
    names = {a["name"] for a in rows}
    if len(names) != len(rows):
        raise ValueError("duplicate artifact name")
    return names

def complete_source_names(names):
    if "expanded-discovery-source" not in names:
        return False
    charts = names - {"expanded-discovery-source"}
    # The source roster is capped at 4,000 with two disjoint lanes.
    return 1 <= len(charts) <= 9 and charts == {f"expanded-discovery-chart-{i}" for i in range(len(charts))}

def previous_complete(repo, runs, current_id=None, read=gh_json):
    for r in runs:
        if r["id"] == current_id or r.get("status") != "completed" or r.get("conclusion") != "success":
            continue
        if complete_source_names(artifact_names(repo, r["id"], read)):
            return r["id"]
    return None

def recovery_due(repo, now, read=gh_json):
    if repo != REPO or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("unverified repository or clock")
    day = now.astimezone(timezone.utc).date()
    minutes = now.astimezone(timezone.utc).hour * 60 + now.astimezone(timezone.utc).minute
    # Recovery is US-first and before the normal US opening. No extra holiday run.
    if not 315 <= minutes < 795 or not core_sessions(day-timedelta(days=1), day):
        return False, "outside_us_recovery_window"
    runs = day_runs(repo, now, read)
    if any(r.get("status") != "completed" for r in runs):
        return False, "source_already_active"
    if previous_complete(repo, runs, read=read) is not None:
        return False, "source_already_complete"
    if any(r["event"] == "workflow_dispatch" for r in runs):
        return False, "daily_dispatch_already_attempted"
    return True, "missing_daily_source"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["recover", "plan"])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    repo = os.environ["GITHUB_REPOSITORY"]
    now = datetime.now(timezone.utc)
    if args.mode == "recover":
        due, reason = recovery_due(repo, now)
        values = {"dispatch": str(due).lower()}
    else:
        previous = previous_complete(repo, day_runs(repo, now), int(os.environ["GITHUB_RUN_ID"]))
        reason = "source_already_complete" if previous is not None else "no_complete_source"
        values = {"skip": str(previous is not None).lower()}
        if previous is not None:
            args.output.mkdir(parents=True, exist_ok=True)
            (args.output/"clock-skip.json").write_text(json.dumps({
                "policy": POLICY, "status": reason, "previous_run_id": previous, "generated_at": now.isoformat()
            }))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        for key, value in values.items():
            f.write(f"{key}={value}\n")
    print(reason)

if __name__ == "__main__":
    main()
