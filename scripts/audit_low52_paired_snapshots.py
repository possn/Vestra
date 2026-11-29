"""Compare immutable canonical stocks snapshots; no production classification changes."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

KNOWN = {"clear", "watch", "high", "severe", "moderate", "low"}


def index(payload):
    rows = payload.get("stocks") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected nonempty canonical stocks array")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid row")
        ticker = row.get("ticker")
        if not isinstance(ticker, str) or not ticker.strip():
            raise ValueError("Missing ticker")
        ticker = ticker.strip().upper()
        if ticker in result:
            raise ValueError("Duplicate ticker: " + ticker)
        result[ticker] = row
    return result


def zone(row):
    value = row.get("low52_above_low_pct")
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        return "unknown"
    # Published distance is rounded to two decimal places; 10.00 is ambiguous.
    if value == 10:
        return "boundary"
    return "near" if value < 10 else "outside"


def risk(row):
    value = str(row.get("capital_structure_risk") or "").lower()
    return value if value in KNOWN else "unknown"


def audit(before, after):
    a, b = index(before), index(after)
    common = sorted(a.keys() & b.keys())
    entered = sorted(b.keys() - a.keys())
    exited = sorted(a.keys() - b.keys())
    status = lambda r: r.get("low52_status") or "not_evaluated"
    paired = []
    priority = []
    for ticker in common:
        x, y = a[ticker], b[ticker]
        record = dict(ticker=ticker, before_status=status(x), after_status=status(y),
                      before_zone=zone(x), after_zone=zone(y),
                      before_capital_risk=risk(x), after_capital_risk=risk(y),
                      before_risk_gate=x.get("risk_gate"), after_risk_gate=y.get("risk_gate"),
                      before_reasons=x.get("low52_reasons"), after_reasons=y.get("low52_reasons"))
        paired.append(record)
        if zone(x) == "near" and risk(x) == "unknown" and status(x) != "not_evaluated":
            priority.append(record)
    prior_all = sorted(t for t,x in a.items() if zone(x) == "near" and risk(x) == "unknown" and status(x) != "not_evaluated")
    return dict(schema="low52_paired_snapshot_audit_v1",
                before_generated_at=before.get("generated_at"), after_generated_at=after.get("generated_at"),
                before_count=len(a), after_count=len(b), common_count=len(common),
                entered=entered, exited=exited,
                before_status_counts=dict(Counter(status(x) for x in a.values())),
                after_status_counts=dict(Counter(status(x) for x in b.values())),
                paired_status_transitions=dict(Counter(x["before_status"]+" -> "+x["after_status"] for x in paired)),
                priority_baseline_count=len(prior_all), priority_missing_after=sorted(set(prior_all)-set(b)),
                priority_paired_count=len(priority),
                priority_recovered_count=sum(x["after_capital_risk"] in KNOWN for x in priority),
                priority_risk_outcomes=dict(Counter(x["after_capital_risk"] for x in priority)),
                priority_records=priority, paired_records=paired,
                limitations=["Ticker matching does not verify issuer continuity", "Rounded 10.00% distance excluded from strict near cohort", "Known capital risk does not imply clear risk or opportunity"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.output.resolve() in (args.before.resolve(), args.after.resolve()):
        p.error("Output must not overwrite snapshots")
    result = audit(json.loads(args.before.read_text(encoding="utf-8")),
                   json.loads(args.after.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
