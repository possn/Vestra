"""Preserve original Heartbeat research observations without changing fresh statistics."""
from datetime import date, datetime
from hashlib import sha256
import json
import math
from pathlib import Path
import re

BOOTSTRAP_REF = "17bc76be62aa771979d0857f21393a89fc0a935b"
BOOTSTRAP_SHA256 = "41a9f5f2e2b5aed3ffc1c00d03e92062631534ca37acb53137225fa233b34036"
BOOTSTRAP_FILE = "/tmp/vestra-heartbeat-forward-bootstrap.json"
PREVIOUS_FILE = "/tmp/vestra-prebreakout-forward-previous.json"
PREVIOUS_REF = "/tmp/vestra-prebreakout-forward-previous.ref"
SCHEMA = "vestra_heartbeat_historical_vintage_v1"
POLICY = "first_publication_per_ticker_no_repeat_until_base_identity"
HORIZONS = (5, 10, 20, 60)


def parse_source(path, ref, expected_digest=None):
    """Bounded prior report from an exact Git object; a pinned bootstrap also verifies its digest."""
    try:
        if not re.fullmatch(r"[a-f0-9]{40}", ref):
            return None
        path = Path(path)
        if path.stat().st_size > 8_000_000:
            return None
        content = path.read_bytes()
        digest = sha256(content).hexdigest()
        if expected_digest is not None and digest != expected_digest:
            return None
        report = json.loads(content)
        if (report["schema"] != "vestra_prebreakout_forward_cohorts_v1"
                or report["heartbeat_forward"]["cohort_policy"] != POLICY
                or report["evaluation_method"] != "adjusted_daily_close_after_publication"):
            return None
        metadata = report["price_metadata"]
        if (metadata["provider"] != "yahoo_finance" or metadata["auto_adjust"] is not True
                or metadata["benchmark"] != "SPY"):
            return None
        cutoff = date.fromisoformat(metadata["completed_before_utc_date"]).isoformat()
        return report["heartbeat_forward"], {
            "artifact_git_ref": ref, "artifact_sha256": digest,
            "completed_before_utc_date": cutoff, "provider": "yahoo_finance",
            "price_basis": "provider_auto_adjusted_as_recorded_not_recomputed",
            "exchange_calendar_verified": False, "benchmark": "SPY",
        }
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _case_identity(row):
    # Compare all captured input, not merely the ticker or reconstructed pivot.
    frozen = {key:row[key] for key in ("ticker","published_at","snapshot","group","initial")}
    return sha256(json.dumps(frozen,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def _validated_outcomes(row, provenance):
    if (row.get("anchor_status") != "reconciled"
            or row.get("anchor_evidence",{}).get("failure_reasons") != []
            or row.get("anchor_evidence",{}).get("adjustment_factor_inferred") is not False):
        return {}
    outcomes = {}
    cutoff = date.fromisoformat(provenance["completed_before_utc_date"])
    published = datetime.fromisoformat(row["published_at"]).date()
    for horizon in HORIZONS:
        o = row.get("outcomes",{}).get(str(horizon),{})
        e = o.get("breakout",{})
        try:
            if (o.get("status") == "observed_sessions_unverified_calendar"
                    and e.get("horizon_matured") is True
                    and e.get("status") in ("confirmed","not_confirmed")
                    and published < date.fromisoformat(o["entry_session"]) < date.fromisoformat(o["exit_session"]) < cutoff
                    and type(o["return_pct"]) in (int,float) and math.isfinite(o["return_pct"])):
                outcomes[str(horizon)] = o
        except (ValueError,TypeError,KeyError):
            continue
    return outcomes


def preserve(current, cutoff, previous=None, bootstrap=None):
    """Emit separate historical vintages; never fill a fresh result or compare vintages."""
    historical = {}
    # Start with immutable bootstrap, prefer a newer previously published
    # whole case, and retain an already frozen vintage on later failures.
    for source in (bootstrap,previous):
        if not source:
            continue
        report,provenance = source
        if provenance["completed_before_utc_date"] > cutoff:
            continue
        for row in report.get("records",[]):
            try:
                accepted = _validated_outcomes(row,provenance)
                if accepted:
                    identity = _case_identity(row)
                    historical[identity] = {
                        "ticker":row["ticker"], "anchor_sha256":identity, "snapshot":row["snapshot"],
                        "case":{**row,"outcomes":accepted}, "provenance":provenance,
                    }
            except (TypeError,ValueError,KeyError,AttributeError):
                continue
        if source is previous:
            older = report.get("historical_vintage",{})
            if older.get("schema") != SCHEMA:
                continue
            for record in older.get("records",[]):
                try:
                    origin = record["provenance"]
                    anchor = _case_identity(record["case"])
                    if (anchor == record["anchor_sha256"]
                            and record["ticker"] == record["case"]["ticker"]
                            and record["snapshot"] == record["case"]["snapshot"]
                            and origin["completed_before_utc_date"] <= cutoff
                            and re.fullmatch(r"[a-f0-9]{40}",origin["artifact_git_ref"])
                            and re.fullmatch(r"[a-f0-9]{64}",origin["artifact_sha256"])
                            and origin["provider"] == "yahoo_finance"
                            and origin["price_basis"] == "provider_auto_adjusted_as_recorded_not_recomputed"
                            and origin["exchange_calendar_verified"] is False
                            and origin["benchmark"] == "SPY"
                            and _validated_outcomes(record["case"],origin) == record["case"]["outcomes"]):
                        historical[anchor] = record
                except (TypeError,ValueError,KeyError,AttributeError):
                    continue
    records = []
    for row in current.get("records",[]):
        try:
            # Unknown because this run could not obtain a complete series is
            # distinct from an observed price/pivot conflict. Never cover that conflict.
            if (row["anchor_status"] == "missing_ohlcv"
                    and current.get("download_failures",{}).get(row["ticker"]) == "incomplete_adjusted_ohlcv"):
                item = historical.get(_case_identity(row))
                if item:
                    records.append(item)
        except (TypeError,ValueError,KeyError):
            continue
    return {"schema":SCHEMA,"preserved_case_count":len(records),"records":records,
            "included_in_current_statistics":False,"exchange_calendar_verified":False,
            "bootstrap_verified":bool(bootstrap) or bool(previous and previous[0].get(
                "historical_vintage",{}).get("bootstrap_verified"))}
