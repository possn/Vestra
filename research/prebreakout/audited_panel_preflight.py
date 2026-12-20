#!/usr/bin/env python3
"""Opt-in structural evidence preflight for synthetic or privately licensed trade inputs.

Run before local_data_intake.py. No market data is fetched. This does not verify
the truth or completeness of the supplied reference evidence, aggregate prices,
implement CTA/UTP eligibility, or certify point-in-time research readiness.
"""
import argparse
from datetime import date, datetime
import hashlib
import json
from pathlib import Path


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone_required")
    return dt


def visible(row, cutoff):
    known = timestamp(row["known_at"])
    recorded = timestamp(row["recorded_at"])
    return known <= recorded <= cutoff


def preflight(bundle, raw, *, evaluation_utc):
    failures = set()
    try:
        cutoff = timestamp(evaluation_utc)
        if hashlib.sha256(raw).hexdigest() != bundle["raw_sha256"]:
            failures.add("raw_checksum_mismatch")
        listings, sessions, actions = (bundle[k] for k in
            ("listings", "sessions", "applied_corporate_actions"))
        trades = json.loads(raw)["trades"]
        if bundle.get("adjustment_basis") not in ("unadjusted", "asof_actions"):
            failures.add("unknown_adjustment_basis")
        if bundle.get("adjustment_basis") == "unadjusted" and actions:
            failures.add("actions_present_for_unadjusted_panel")
        if any(not isinstance(x, list) for x in (listings,sessions,trades,actions)) or not trades:
            raise ValueError("empty_or_invalid_panel")
        maps = {}
        for row in sessions:
            day = date.fromisoformat(row["session"])
            key = row["venue"], day
            start, end = timestamp(row["open_at"]), timestamp(row["close_at"])
            if key in maps or start >= end or not visible(row, cutoff):
                failures.add("invalid_or_unavailable_session_reference")
            maps[key] = start, end
        for row in listings:
            if date.fromisoformat(row["valid_from"]) >= date.fromisoformat(row["valid_until_exclusive"]):
                failures.add("invalid_listing_interval")

        def listing_for(row, day):
            matches = [r for r in listings if (r["venue"],r["symbol"]) ==
                       (row["venue"],row["symbol"]) and
                       date.fromisoformat(r["valid_from"]) <= day <
                       date.fromisoformat(r["valid_until_exclusive"]) and visible(r,cutoff)]
            if (len(matches) != 1 or not row["listing_id"] or
                    row["listing_id"] != matches[0]["listing_id"]):
                failures.add("listing_identity_missing_ambiguous_or_mismatched")

        seen = set()
        for row in trades:
            day = date.fromisoformat(row["session"])
            listing_for(row, day)
            key = row["venue"], day
            occurrence = timestamp(row["event_at"])
            if not visible(row,cutoff) or occurrence > timestamp(row["known_at"]):
                failures.add("trade_unavailable_at_cutoff")
            event_id = (row["listing_id"],row["event_id"])
            if not row["event_id"] or event_id in seen:
                failures.add("duplicate_or_missing_trade_event_id")
            seen.add(event_id)
            if key not in maps:
                failures.add("missing_exchange_session")
                continue
            start,end = maps[key]
            if end > cutoff:
                failures.add("session_not_completed_at_cutoff")
            if not ((row["phase"] == "regular" and start <= occurrence < end) or
                    (row["phase"] == "eligible_closing_auction" and occurrence == end)):
                failures.add("trade_outside_regular_session")
        for row in actions:
            day = date.fromisoformat(row["effective_session"])
            listing_for(row, day)
            if not visible(row, cutoff) or day > cutoff.date():
                failures.add("corporate_action_unavailable_at_cutoff")
    except (AttributeError, KeyError, TypeError, ValueError):
        failures.add("invalid_or_missing_evidence")
    return {"status": "REJECTED_INPUT" if failures else "EVIDENCE_SHAPE_PASSED_NOT_PIT_CERTIFIED",
            "failures": sorted(failures), "empirical_validated": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--raw", required=True, type=Path, help="Exact normalized trade packet JSON bytes")
    parser.add_argument("--evaluation-utc", required=True)
    args = parser.parse_args()
    try:
        result = preflight(json.loads(args.evidence.read_bytes()), args.raw.read_bytes(),
                           evaluation_utc=args.evaluation_utc)
    except (OSError, ValueError):
        result = {"status":"REJECTED_INPUT","failures":["cannot_read_packet"],"empirical_validated":False}
    print(json.dumps(result,sort_keys=True))
    return 2 if result["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
