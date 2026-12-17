#!/usr/bin/env python3
"""Carry forward immutable research artifacts when the main publish guard defers."""
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
import io
import json
import os
import re
import subprocess
import zipfile

WORKFLOW = "market-turning-prospective-shadow.yml"
FORECAST = "market-turning-prospective"
OUTCOME = "market-turning-prospective-outcome-ledger"
SUMMARY = "market-turning-prospective-outcomes.json"
ARTIFACT = "turning-prospective-frozen-shadow"
CUMULATIVE = ARTIFACT + "-v2-"
MAX_ARCHIVES = 30
MAX_ZIP = 8 * 1024 * 1024
MAX_MEMBER = 64 * 1024
MAX_ENTRIES = 4000
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
DIGEST = re.compile(r"[a-f0-9]{64}")


def day(value):
    if not isinstance(value, str) or not DATE.fullmatch(value):
        raise ValueError("invalid archive date")
    return date.fromisoformat(value)


def clock(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("archive timestamp must be timezone aware")
    return stamp.astimezone(timezone.utc)


def validate(key, raw):
    kind, asof = key
    record = json.loads(raw)
    if not isinstance(record, dict) or record.get("observation_date") != asof:
        raise ValueError("archive date does not match filename")
    if record.get("research_only") is not True or record.get("calibrated_probability") is not False:
        raise ValueError("invalid research status")
    if kind == FORECAST:
        if record.get("schema") != "vestra_turning_prospective_shadow_v1" or not day(asof) < clock(record.get("created_at")).date():
            raise ValueError("invalid frozen forecast")
    elif (record.get("schema") != "vestra_turning_frozen_outcome_v1"
          or not day(asof) < day(record.get("matured_asof")) < clock(record.get("frozen_at")).date()
          or not DIGEST.fullmatch(record.get("frozen_forecast_sha256") or "")):
        raise ValueError("invalid frozen outcome")
    return record


def archive_rows(blob, digest, *, not_after=None):
    if not isinstance(digest, str) or len(blob) > MAX_ZIP or digest != "sha256:" + sha256(blob).hexdigest():
        raise ValueError("unexpected archive digest or size")
    found, seen = {}, set()
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        members = archive.infolist()
        if len(members) > MAX_ENTRIES or sum(m.file_size for m in members) > MAX_ZIP:
            raise ValueError("oversized archive")
        for member in members:
            name = member.filename
            if name in seen:
                raise ValueError("duplicate archive member")
            seen.add(name)
            if name == SUMMARY:
                # The summary is rebuilt from the authoritative ledger.
                continue
            parts = name.split("/")
            if len(parts) != 2 or parts[0] not in (FORECAST, OUTCOME) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", parts[1]):
                raise ValueError("unexpected archive member")
            if member.file_size > MAX_MEMBER:
                raise ValueError("oversized archive member")
            key = (parts[0], parts[1][:-5])
            raw = archive.read(member)
            record = validate(key, raw)
            stamp_key = "created_at" if key[0] == FORECAST else "frozen_at"
            if not_after is not None and clock(record[stamp_key]) > not_after:
                raise ValueError("archive claims a freeze after artifact creation")
            found[key] = raw
    if not any(k[0] == FORECAST for k in found):
        raise ValueError("empty forecast archive")
    return found


def restore(root, inputs):
    """Validate all bytes before adding any paths; immutable conflicts are fatal."""
    rows = {}
    for batch in inputs:
        for key, raw in batch.items():
            validate(key, raw)
            if key in rows and rows[key] != raw:
                raise ValueError("conflicting frozen artifact rows")
            rows[key] = raw
    targets = {(kind, asof): root / kind / f"{asof}.json" for kind, asof in rows}
    for key, raw in rows.items():
        path = targets[key]
        if path.exists() and path.read_bytes() != raw:
            raise ValueError(f"refusing to alter existing immutable row: {path.name}")
        if key[0] == OUTCOME:
            forecast_key = (FORECAST, key[1])
            forecast = rows.get(forecast_key)
            if forecast is None:
                forecast = (root / FORECAST / f"{key[1]}.json").read_bytes()
                validate(forecast_key, forecast)
            expected = validate(key, raw)["frozen_forecast_sha256"]
            if sha256(forecast).hexdigest() != expected:
                raise ValueError("frozen outcome hash does not match forecast bytes")
    count = 0
    for key, raw in sorted(rows.items()):
        path = targets[key]
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as writable:
                writable.write(raw)
            count += 1
    return count


def api(endpoint):
    return subprocess.run(["gh", "api", endpoint], capture_output=True, check=True).stdout


def artifacts_for(prefix, run, read):
    return json.loads(read(f"{prefix}/runs/{run['id']}/artifacts?per_page=100"))["artifacts"]


def verify_run(repo, run):
    if (type(run["id"]) is not int or run["id"] <= 0
        or type(run["run_attempt"]) is not int or run["run_attempt"] <= 0
        or run["head_branch"] != "main"
        or run["path"] != f".github/workflows/{WORKFLOW}" or run["conclusion"] != "success"
        or run.get("head_repository", {}).get("full_name") != repo
        or run["event"] not in ("schedule", "workflow_dispatch", "push", "workflow_run")):
        raise ValueError("unexpected workflow archive source")


def fallback_evidence_status(prefix, repo, run, read):
    """Authenticate explicit no-op/producer through the exact GitHub job attempt."""
    verify_run(repo, run)
    if run["event"] != "workflow_run":
        raise ValueError("unexpected fallback event")
    run_id, attempt = run["id"], run["run_attempt"]
    payload = json.loads(read(f"{prefix}/runs/{run_id}/attempts/{attempt}/jobs?per_page=2"))
    if payload["total_count"] != 1 or len(payload["jobs"]) != 1:
        raise ValueError("unexpected fallback job count")
    job = payload["jobs"][0]
    if (job["name"] != "freeze" or job["run_id"] != run_id or job["run_attempt"] != attempt
        or job["head_sha"] != run["head_sha"] or job["conclusion"] != "success"):
        raise ValueError("unexpected fallback job provenance")
    steps = {}
    for step in job["steps"]:
        if step["name"] in steps:
            raise ValueError("ambiguous fallback job step")
        steps[step["name"]] = step["conclusion"]
    if (steps.get("Restore exact forecasts and outcomes from deferred runs") != "success"
        or steps.get("Skip redundant or late fallback before any price requests") != "success"
        or steps.get("Freeze research-only dated forecast and assess previously matured observations")
           not in ("success", "skipped")):
        raise ValueError("unverified fallback job steps")
    status = steps.get("Attach frozen evidence to workflow")
    if status == "skipped" and steps.get("Check automated main publish window") == "skipped" and (
        steps.get("Publish immutable prospective research only") == "skipped"):
        return "intentional_noop"
    if status == "success":
        return "uploaded"
    raise ValueError("unverified fallback evidence upload")


def verified_artifact(prefix, repo, run, artifact, read):
    verify_run(repo, run)
    if run["event"] == "workflow_run" and (
        artifact["name"] != CUMULATIVE + str(run["run_attempt"])
        or fallback_evidence_status(prefix, repo, run, read) != "uploaded"):
        raise ValueError("unverified fallback artifact")
    if artifact["expired"] or type(artifact["id"]) is not int or artifact.get("size_in_bytes", MAX_ZIP + 1) > MAX_ZIP:
        raise ValueError("expired or oversized evidence artifact")
    info = artifact["workflow_run"]
    if (info["id"] != run["id"] or info["head_branch"] != "main" or info["head_sha"] != run["head_sha"]
        or info["head_repository_id"] != run["head_repository"]["id"]
        or info["repository_id"] != run["repository"]["id"]):
        raise ValueError("artifact run provenance mismatch")
    return archive_rows(read(f"{prefix}/artifacts/{artifact['id']}/zip"), artifact["digest"],
                        not_after=clock(artifact["created_at"]))


def run_archives(repo, current_id, read=api, *, current_attempt=1):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repo):
        raise ValueError("invalid repository")
    prefix = f"repos/{repo}/actions"
    payload = json.loads(read(f"{prefix}/workflows/{WORKFLOW}/runs?branch=main&status=success&per_page={MAX_ARCHIVES}"))
    if current_attempt > 1:
        # A GitHub rerun reuses run ID but not attempt. Preserve earlier
        # exact evidence, and refuse a retry if its archive cannot be trusted.
        for artifact in artifacts_for(prefix, {"id": current_id}, read):
            name = artifact["name"]
            attempt = name.removeprefix(CUMULATIVE)
            if name.startswith(CUMULATIVE) and attempt.isdigit() and 0 < int(attempt) < current_attempt:
                run = json.loads(read(f"{prefix}/runs/{current_id}/attempts/{attempt}"))
                if run["id"] != current_id or run["run_attempt"] != int(attempt):
                    raise ValueError("mismatched previous attempt metadata")
                yield verified_artifact(prefix, repo, run, artifact, read)
    for run in payload["workflow_runs"]:
        run_id = run["id"]
        if run_id == current_id:
            continue
        attempt_name = CUMULATIVE + str(run["run_attempt"])
        candidates = [a for a in artifacts_for(prefix, run, read) if a["name"] in (ARTIFACT, attempt_name)]
        if not candidates and run["event"] == "workflow_run" and (
            fallback_evidence_status(prefix, repo, run, read) == "intentional_noop"):
            continue
        if len(candidates) != 1:
            raise ValueError(f"missing or ambiguous evidence artifact in run {run_id}")
        artifact = candidates[0]
        yield verified_artifact(prefix, repo, run, artifact, read)
        if artifact["name"] == attempt_name:
            return  # New format includes all verified older immutable rows.
    if payload["total_count"] > MAX_ARCHIVES:
        raise ValueError("legacy bootstrap exceeds safe bounded search; reconcile manually")

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "data"
    added = restore(root, run_archives(os.environ["GITHUB_REPOSITORY"], int(os.environ["GITHUB_RUN_ID"]),
                                       current_attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])))
    print(f"Restored {added} exact previously frozen research rows before collection.")
