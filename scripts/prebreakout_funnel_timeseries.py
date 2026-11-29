#!/usr/bin/env python3
"""Aggregate per-slot pre-breakout gate funnels into one time series.

Read-only over data/prebreakout-history; writes data/prebreakout-funnel-timeseries.json.
Purpose: show which gate eliminates candidates over time (share of attempted),
so a filter is only questioned on accumulated evidence, not on a single slot.
"""
import glob, json, os, sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


GROUPS = ("small_caps", "mid_large_caps", "unknown_cap")


def recovery_slot(d):
    """A missing or inconsistent capture is not a zero-signal observation."""
    funnel = d.get("recovery_gate_funnel")
    if not isinstance(funnel, dict):
        return None
    groups = funnel.get("by_cap_group")
    if not isinstance(groups, dict):
        return None
    result = {}
    for key in GROUPS:
        b = groups.get(key)
        if not isinstance(b, dict):
            return None
        observed, accepted = b.get("observed"), b.get("accepted")
        counts = b.get("first_rejection_counts")
        if (type(observed) is not int or type(accepted) is not int
                or not 0 <= accepted <= observed or not isinstance(counts, dict)
                or any(type(v) is not int or v < 0 for v in counts.values())
                or sum(counts.values()) + accepted != observed):
            return None
        result[key] = {"observed": observed, "accepted": accepted,
                       "first_rejection_counts": counts}
    if sum(b["observed"] for b in result.values()) != d.get("attempted"):
        return None
    return result


def recovery_summary(rows):
    totals = {}
    for key in GROUPS:
        observed = accepted = 0
        reasons = Counter()
        for row in rows:
            b = row["by_cap_group"][key]
            observed += b["observed"]
            accepted += b["accepted"]
            reasons.update(b["first_rejection_counts"])
        totals[key] = {"observed": observed, "accepted": accepted,
                       "acceptance_share": accepted / observed if observed else None,
                       "first_rejection_totals": dict(reasons),
                       "first_rejection_share": {k: v / observed for k, v in reasons.items()} if observed else {}}
    return totals


def build(history_glob=None):
    # Slot archives supersede the legacy daily snapshot for the same UTC slot.
    if history_glob is None:
        base = os.path.join(ROOT, "data", "prebreakout-history")
        paths = sorted(glob.glob(os.path.join(base, "*", "slots", "*.json")))
    else:
        paths = sorted(glob.glob(history_glob))
    rows, total = [], Counter()
    attempted_total = 0
    recovery_rows = []
    recovery_missing = 0
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        counts = (d.get("gate_funnel") or {}).get("first_rejection_counts")
        attempted = d.get("attempted")
        if not isinstance(counts, dict) or type(attempted) is not int or attempted <= 0:
            continue
        counts = {k: int(v) for k, v in counts.items() if type(v) is int and v >= 0}
        rows.append({"file": os.path.basename(path), "generated_at": d.get("generated_at"),
                     "attempted": attempted, "first_rejection_counts": counts})
        total.update(counts)
        attempted_total += attempted
        recovery = recovery_slot(d)
        if recovery is None:
            recovery_missing += 1
        else:
            recovery_rows.append({"file": os.path.basename(path),
                                  "generated_at": d.get("generated_at"),
                                  "by_cap_group": recovery})
    share = {k: round(v / attempted_total, 4) for k, v in total.items()} if attempted_total else {}
    return {"schema": "vestra_prebreakout_funnel_timeseries_v1", "slots": len(rows),
            "attempted_total": attempted_total, "first_rejection_totals": dict(total),
            "first_rejection_share_of_attempted": share,
            "note": "Descriptive only. A high rejection share is not evidence a gate is too strict; "
                    "see prebreakout-paired-gate-audit / negative-controls for forward outcomes.",
            "rows": rows,
            "heartbeat_recovery": {
                "scope": "captured_slots_only_repeated_ticker_observations",
                "capitalization_basis": "raw_index_units_not_verified_usd",
                "slots_with_valid_capture": len(recovery_rows),
                "slots_missing_or_inconsistent_capture": recovery_missing,
                "by_cap_group": recovery_summary(recovery_rows),
                "rows": recovery_rows,
                "not_forward_performance": True,
            }}


def main():
    out = build()
    path = os.path.join(ROOT, "data", "prebreakout-funnel-timeseries.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1, sort_keys=True)
    print(json.dumps({k: out[k] for k in ("slots", "attempted_total", "first_rejection_share_of_attempted")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
