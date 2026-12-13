#!/usr/bin/env python3
"""Research-only descriptive discrimination of pre-breakout features.

Consumes retrospective_feature_outcome_audit records; never fits a model or
interprets observations as independent trials. No production ranking changes.
"""
from __future__ import annotations
import math
from datetime import date, datetime, timezone
from statistics import median

FEATURES=("atr14_pct","recent5_vs_prior15_volume_ratio",
          "stock_return_20_sessions","relative_return_20_vs_spy")
LABELS=("confirmed","not_confirmed")

def compare_features(records:list[dict], min_per_group:int=30)->dict:
    if type(min_per_group) is not int or min_per_group<1:
        raise ValueError("invalid minimum cohort evidence")
    result={"method":"univariate_descriptive_medians_no_independence_claim",
            "predictive_validity_established":False,"probabilities_calibrated":False,
            "out_of_sample_tested":False,"minimum_per_group":min_per_group,
            "by_horizon":{}}
    for h in (5,10,20):
        horizon=[r for r in records if isinstance(r,dict) and r.get("horizon_sessions")==h]
        seen=set()
        usable=[]
        exclusions={"unmatured_or_unlabeled":0,"unverified_point_in_time":0,
                    "missing_episode_identity":0,"duplicate_episode":0}
        for row in horizon:
            if row.get("outcome") not in LABELS or row.get("outcome_matured") is not True:
                exclusions["unmatured_or_unlabeled"]+=1
                continue
            if row.get("features_point_in_time_verified") is not True:
                exclusions["unverified_point_in_time"]+=1
                continue
            episode=row.get("episode_id")
            if not isinstance(episode,str) or not episode.strip():
                exclusions["missing_episode_identity"]+=1
                continue
            if episode in seen:
                exclusions["duplicate_episode"]+=1
                continue
            seen.add(episode)
            usable.append(row)
        cell={"cohorts":len(horizon),"matured_labeled":len(usable),
              "excluded_pending_or_unverified":len(horizon)-len(usable),
              "excluded_reasons":exclusions,"distinct_verified_episodes":len(seen),
              "features":{}}
        for key in FEATURES:
            groups={label:[] for label in LABELS}
            for r in usable:
                val=r.get("features",{}).get(key) if isinstance(r.get("features"),dict) else None
                if type(val) not in (int,float) or not math.isfinite(val):continue
                groups[r["outcome"]].append(val)
            a,b=groups["confirmed"],groups["not_confirmed"]
            enough=len(a)>=min_per_group and len(b)>=min_per_group
            cell["features"][key]={"confirmed_n":len(a),"not_confirmed_n":len(b),
                "confirmed_median":round(median(a),6) if a else None,
                "not_confirmed_median":round(median(b),6) if b else None,
                "median_difference":round(median(a)-median(b),6) if a and b else None,
                "minimum_descriptive_evidence_met":enough,
                "significance_tested":False,"independence_verified":False,
                "selection_effect_validated":False}
        result["by_horizon"][str(h)]=cell
    return result


def feature_study_readiness(records: list[dict]) -> dict:
    """Count actual events and freeze the first capture before reading its label.

    Capture dependence and adjusted-history availability remain unverified.
    Repeated horizons/stages may describe one breakout, not new positive evidence.
    """
    first = {}
    entries = []
    for row in records:
        if not isinstance(row, dict) or type(row.get("horizon_sessions")) is not int:
            continue
        ticker, stage, stamp = (row.get(k) for k in ("ticker", "stage", "published_at"))
        if not all(isinstance(v, str) and v for v in (ticker, stage, stamp)):
            continue
        try:
            published = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if published.tzinfo is None:
                continue
            capture = (published.astimezone(timezone.utc), stage)
        except (ValueError, OverflowError):
            continue
        if ticker not in first or capture < first[ticker]:
            first[ticker] = capture
        entries.append((ticker, capture, row))
    fixed = [{**row, "episode_id": ticker + "@" + capture[0].isoformat()}
             for ticker, capture, row in entries if first[ticker] == capture]
    seen_events = set()
    known_confirmed_rows = 0
    missing_event_identity = 0
    for ticker, _, row in entries:
        if row.get("outcome") != "confirmed" or row.get("outcome_matured") is not True:
            continue
        try:
            event_day = date.fromisoformat(row.get("confirmed_breakout_session", ""))
        except (ValueError, TypeError):
            missing_event_identity += 1
            continue
        known_confirmed_rows += 1
        seen_events.add((ticker, event_day))
    outcome_counts = {str(h): {"mature_confirmed": 0, "mature_not_confirmed": 0,
                               "pending_or_unverified": 0} for h in (5, 10, 20)}
    for row in fixed:
        cell = outcome_counts.get(str(row["horizon_sessions"]))
        if cell is None:
            continue
        outcome = row.get("outcome")
        key = "mature_" + outcome if outcome in LABELS and row.get("outcome_matured") is True else "pending_or_unverified"
        cell[key] += 1
    return {"selection_policy": "earliest_archived_capture_per_exact_ticker_before_reading_any_outcome_or_feature",
            "independence_verified": False,
            "confirmed_rows_with_event_identity": known_confirmed_rows,
            "confirmed_rows_missing_event_identity": missing_event_identity,
            "distinct_confirmed_ticker_sessions": len(seen_events),
            "confirmed_ticker_sessions": [{"ticker": ticker, "session": day.isoformat()}
                                          for ticker, day in sorted(seen_events)],
            "repeated_confirmed_rows": known_confirmed_rows - len(seen_events),
            "first_capture_outcomes_by_horizon": outcome_counts,
            "first_capture_point_in_time_comparison": compare_features(fixed)}
