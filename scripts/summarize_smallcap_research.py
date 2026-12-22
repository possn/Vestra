"""Compact evidence report derived from the exact published Small Caps snapshot."""
import hashlib
import json
from collections import Counter
import math
import sys
from pathlib import Path
from statistics import median

def _finite(value):
    return type(value) in (int,float) and math.isfinite(value)


def describe_reference_outcomes(episodes):
    if not isinstance(episodes,list):return None
    outcomes={}
    for horizon in ("5","10","20","60"):
        rows=[e.get("outcomes",{}).get(horizon) for e in episodes if isinstance(e,dict)]
        rows=[r for r in rows if isinstance(r,dict)]
        relative=[r["excess_return_pct_points"] for r in rows
                  if r.get("benchmark_status")=="verified_frozen_issuer_and_listing_basis"
                  and _finite(r.get("excess_return_pct_points"))]
        absolute=[r for r in rows if _finite(r.get("return_pct"))]
        timing=Counter(r.get("capture_timing") or "legacy_timing_not_verified" for r in absolute)
        outcomes[horizon]={"observed":len(relative),
            "median_excess_return_pct_points":median(relative) if relative else None,
            "positive_excess_count":sum(v>0 for v in relative) if relative else None,
            "reference_close_observed":len(absolute),
            "median_reference_close_return_pct":median(r["return_pct"] for r in absolute) if absolute else None,
            "capture_timing_counts":dict(sorted(timing.items())),
            "reference_close_not_executable":True}
    return outcomes


def compact_heartbeat_transition(report):
    lane=report.get("heartbeat_sma150_transition")
    if (not isinstance(lane,dict) or lane.get("policy")!="heartbeat_sma150_transition_v1"
            or lane.get("captured_at")!=report.get("generated_at")
            or lane.get("probability_calibrated") is not False
            or not isinstance(lane.get("rows"),list)):
        return None
    return {**lane,"rows":lane["rows"][:12]}


def compact_heartbeat_carry(report):
    lane=report.get("heartbeat_sma150_same_session_carry")
    if (not isinstance(lane,dict) or lane.get("policy")!="heartbeat_same_session_carry_v1"
            or lane.get("as_of")!=report.get("generated_at") or not isinstance(lane.get("rows"),list)):
        return None
    return {**lane,"rows":lane["rows"][:12]}


def summarize(report):
    audit=report.get("accumulation_audit")
    outcomes=describe_reference_outcomes(report.get("accumulation_episodes")) if isinstance(audit,dict) else None
    return {"schema":"vestra_smallcap_research_summary_v1",
            "generated_at":report.get("generated_at"),
            "universe":report.get("universe_100m_2b_count"),
            "fresh_attempts":report.get("provider_tickers_attempted"),
            "fresh_attempt_status_counts":report.get("provider_attempt_status_counts"),
            "quote_unit_allocation_audit":report.get("quote_unit_allocation_audit"),
            "rolling_evaluable":report.get("evaluable_ohlcv"),
            "rolling_coverage_pct":report.get("universe_coverage_pct"),
            "verified_prebreakout_setups":report.get("validated_prebreakout_setups"),
            # Same atomic small-cap publisher, compact Home read. No prices fetched.
            "heartbeat_sma150_transition":compact_heartbeat_transition(report),
            "heartbeat_sma150_same_session_carry":compact_heartbeat_carry(report),
            "technical_first_rejection_counts":report.get("technical_first_rejection_counts"),
            "accumulation_audit":audit,
            "accumulation_forward_descriptive":outcomes,
            "watch_forward_descriptive":describe_reference_outcomes(report.get("prospective_watch_episodes")),
            "atr_forward_descriptive":describe_reference_outcomes(report.get("incremental_atr_episodes")),
            "atr_comparator_forward_descriptive":describe_reference_outcomes(report.get("atr_comparator_episodes")),
            "no_predictive_validation":True,
            "no_control_group_or_executable_entry":True}

def main():
    source,dest=map(Path,sys.argv[1:])
    raw=source.read_bytes()
    result=summarize(json.loads(raw))
    result["source_sha256"]=hashlib.sha256(raw).hexdigest()
    dest.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
