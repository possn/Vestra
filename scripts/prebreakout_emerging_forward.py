"""Frozen classic/emerging four-arm prospective study, common local pivot."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from prebreakout_ma_geometry_forward import asof_activity_quality, compare as compare_ma

GROUPS = ("classic_only", "emerging_only", "both", "neither")
START = "2026-11-28T14:06:00+00:00"
EXPECTED_CHECKS = {"base84_narrow", "ma150_ma200_converging", "ma150_rising",
    "price_above_ma150", "atr_compression", "volume_drying",
    "positive_money_flow_proxy", "unbroken_local_pivot", "below_84_session_pivot"}

def select(archive, per_group=32):
    first = {}
    excluded = Counter()
    slots = 0
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            snap = json.loads(path.read_text(encoding="utf-8"))
            stamp = datetime.fromisoformat(snap["generated_at"].replace("Z", "+00:00"))
            if stamp < datetime.fromisoformat(START) or snap.get("schema") != "vestra_prebreakout_v1":
                continue
            if snap.get("scan_slot_utc") != stamp.hour // 6 or path.name != f"{stamp.date().isoformat()}-slot{stamp.hour // 6}.json":
                continue
            block = snap["research_observations"]
            if block.get("point_in_time_capture_not_historical_reconstruction") is not True:
                continue
            rows = block["rows"]
            if not isinstance(rows, list):
                continue
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        slots += 1
        for row in rows:
            if not isinstance(row, dict) or row.get("evaluable") is not True:
                continue
            ticker = row.get("ticker")
            if not isinstance(ticker, str) or not ticker or ticker in first:
                continue
            shadow = row.get("emerging_base_shadow")
            anchor = row.get("asof_base_price_anchor")
            lineage = row.get("research_prebreakout_lineage")
            if not all(isinstance(x, dict) for x in (shadow, anchor, lineage)):
                excluded["missing_capture"] += 1
                continue
            checks = shadow.get("checks")
            if (shadow.get("status") != "measured" or shadow.get("research_only") is not True
                or shadow.get("no_eligibility_or_score_effect") is not True
                or not isinstance(checks, dict) or set(checks) != EXPECTED_CHECKS
                or any(type(v) is not bool for v in checks.values())
                or type(shadow.get("all_pass")) is not bool
                or shadow["all_pass"] != all(checks.values())):
                excluded["unmeasured_or_inconsistent_emerging"] += 1
                continue
            if lineage.get("unbroken_prebreakout_position") is not True:
                excluded["not_at_risk"] += 1
                continue
            if (anchor.get("schema") != "vestra_prebreakout_asof_base_anchor_v1"
                or anchor.get("window_bars") != 40 or anchor.get("reference_bars") != 39
                or anchor.get("research_only_no_eligibility_or_score_effect") is not True):
                excluded["invalid_anchor"] += 1
                continue
            reason = row.get("first_rejection")
            if not isinstance(reason, str) or not reason:
                excluded["unknown_classic"] += 1
                continue
            try:
                session = anchor["session"]
                close, pivot = float(anchor["adjusted_close"]), float(anchor["adjusted_pivot_high"])
                if session != row.get("last_session") or session > stamp.date().isoformat() or not (0 < close < pivot and math.isfinite(pivot)):
                    raise ValueError("invalid anchor")
            except (KeyError, TypeError, ValueError, OverflowError):
                excluded["invalid_anchor_values"] += 1
                continue
            if asof_activity_quality(row) != "verified_nonflat_price_and_volume_at_capture":
                excluded["unverified_activity"] += 1
                continue
            pivot84 = shadow.get("adjusted_pivot84")
            close84 = shadow.get("adjusted_close84")
            valid84 = (type(pivot84) in (int,float) and math.isfinite(pivot84)
                and type(close84) in (int,float) and math.isfinite(close84)
                and abs(close84-close)<=0.00002 and pivot84>=pivot
                and shadow.get("pivot84_unbroken") is True)
            classic = reason == "passed_structural_gates"
            emerging = shadow["all_pass"]
            group = "both" if classic and emerging else "classic_only" if classic else "emerging_only" if emerging else "neither"
            rs = row.get("relative_strength_shadow")
            rs20 = rs60 = None
            if isinstance(rs,dict) and rs.get("benchmark")=="SPY" and rs.get("research_only") is True:
                rs20,rs60 = (rs.get(k) for k in ("return20_relative_pct","return60_relative_pct"))
            rs_valid = all(type(v) in (int,float) and math.isfinite(v) for v in (rs20,rs60))
            first[ticker] = {"ticker":ticker,"group":group,"observed_at":stamp.isoformat(),
                "signal_session":session,"signalClose":close,"resistance":pivot,
                "relative_strength_group":("positive_both" if rs20>0 and rs60>0 else "other_measured") if rs_valid else "unknown",
                "resistance84":pivot84 if valid84 else None,"unbroken_at_capture":True,"activity_quality_at_capture":asof_activity_quality(row)}
    groups = {g: [] for g in GROUPS}
    for case in sorted(first.values(), key=lambda c:(c["observed_at"],hashlib.sha256(("emerging-v1:"+c["ticker"]).encode()).hexdigest())):
        if len(groups[case["group"]]) < per_group:
            groups[case["group"]].append(case)
    return {"groups":groups,"at_risk_baseline_only":True,"capture_readiness":"captured_prospective_groups" if first else "awaiting_complete_anchored_observation",
            "not_before":START,"instrumented_slots_observed":slots,"excluded_reasons":dict(excluded),
            "eligible_unique_first_observations":dict(Counter(c["group"] for c in first.values())),
            "per_group_budget":per_group,"common_pivot_sessions":40}

def _paired_relative_return(future, benchmark, asset_return):
    """Match the whole observed close window, not only its endpoints."""
    days = [bar["date"] for bar in future]
    first, last = days[0], days[-1]
    spy = [bar for bar in benchmark if first <= bar["date"] <= last]
    if [bar["date"] for bar in spy] != days:
        return None
    closes = [bar["close"] for bar in spy]
    if not all(type(close) in (int,float) and math.isfinite(close) and close > 0
               for close in closes):
        return None
    return (1 + asset_return) / (closes[-1] / closes[0]) - 1


def compare(selected, event_prices, benchmark=None, *, archive=None):
    # Reuse the exact existing maturity and independently reconciled pivot evaluator.
    from prebreakout_ma_geometry_forward import GROUPS as MA_GROUPS
    mapped = dict(selected, groups=dict(zip(MA_GROUPS, (selected["groups"][g] for g in GROUPS))))
    result = compare_ma(mapped, event_prices)
    result["groups"] = dict(zip(GROUPS, (result["groups"][g] for g in MA_GROUPS)))
    result["schema"] = "vestra_prebreakout_emerging_forward_v1"
    result["common_local_pivot_not_84_session_breakout"] = True
    from prebreakout_forward_events import breakout_event
    from statistics import median
    from prebreakout_joint_outcome_forward import _frozen_identities
    cases = [case for group in GROUPS for case in selected["groups"][group]]
    verified = _frozen_identities(archive, cases) if archive is not None and benchmark else {}
    result["relative_outcome_basis"] = "verified_same_capture_us_usd_identity_and_identical_observed_close_sessions"
    for group in GROUPS:
        for horizon in (5, 10, 20, 60):
            returns, relative, drawdowns, times = [], [], [], []
            held = failed = durability_unknown = 0
            for case in selected["groups"][group]:
                bars = (event_prices or {}).get(case["ticker"])
                if not bars:
                    continue
                signal = {"ticker":case["ticker"], "date":case["signal_session"],
                    "signalClose":case["signalClose"], "resistance":case["resistance"],
                    "signalPriceBasis":"yahoo_auto_adjusted_asof_publication"}
                snap = {"schema":"vestra_prebreakout_v1","generated_at":case["observed_at"],"signals":[signal]}
                try:
                    outcome = breakout_event(snap, case["ticker"], bars, horizon)
                    if not outcome.get("horizon_matured") or outcome["status"] not in ("confirmed","not_confirmed"):
                        continue
                    cutoff = max(case["signal_session"], datetime.fromisoformat(case["observed_at"]).astimezone(timezone.utc).date().isoformat())
                    future = [r for r in bars if r["date"] > cutoff][:horizon]
                    if len(future) != horizon:
                        continue
                    # Use first post-publication close, not a potentially stale signal close.
                    start, end = future[0], future[-1]
                    ret = end["close"]/start["close"]-1
                    returns.append(ret)
                    peak = start["close"]
                    dd = 0.0
                    for bar in future:
                        peak = max(peak, bar["close"])
                        dd = min(dd, bar["close"]/peak-1)
                    drawdowns.append(dd)
                    if verified.get((case["observed_at"], case["ticker"])) is True:
                        try:
                            matched = _paired_relative_return(future, benchmark, ret)
                        except (KeyError, ValueError, TypeError, OverflowError, ZeroDivisionError):
                            matched = None
                        if matched is not None and math.isfinite(matched):
                            relative.append(matched)
                    if outcome["status"] == "confirmed":
                        times.append(outcome["observed_sessions"])
                        d = outcome.get("durability",{}).get("5",{})
                        if d.get("status") != "observed":
                            durability_unknown += 1
                        elif d.get("held_pivot") is True:
                            held += 1
                        else:
                            failed += 1
                except (KeyError, ValueError, TypeError, OverflowError, ZeroDivisionError):
                    continue
            cell = result["groups"][group]["by_horizon"][str(horizon)]
            cell["outcomes"] = {"return_count":len(returns),"median_return":median(returns) if returns else None,
                "relative_return_count":len(relative),"median_relative_to_spy":median(relative) if relative else None,
                "median_max_close_drawdown":median(drawdowns) if drawdowns else None,
                "median_sessions_to_confirmed_breakout":median(times) if times else None,
                "held_pivot_5_sessions":held,"failed_to_hold_pivot_5_sessions":failed,
                "durability_pending_or_unknown":durability_unknown,
                "return_basis":"first_post_publication_close_to_horizon_close"}
    # Stratify existing frozen cohorts; never replace missing or failed cases.
    result["relative_strength_stratification"] = {}
    for label in ("positive_both","other_measured","unknown"):
        subset = dict(selected, groups={g:[c for c in selected["groups"][g]
            if c.get("relative_strength_group","unknown")==label] for g in GROUPS})
        mapped_rs = dict(subset, groups=dict(zip(MA_GROUPS,(subset["groups"][g] for g in GROUPS))))
        study = compare_ma(mapped_rs,event_prices)
        result["relative_strength_stratification"][label] = dict(zip(GROUPS,(study["groups"][g] for g in MA_GROUPS)))
    result["relative_strength_interpretation"] = "descriptive_unmatched_strata_not_incremental_causal_skill"
    # Separate endpoint, same frozen membership; absent anchors abstain.
    extended = dict(selected, groups={g:[dict(c, resistance=c["resistance84"])
        for c in selected["groups"][g] if c.get("resistance84") is not None] for g in GROUPS})
    mapped84 = dict(extended, groups=dict(zip(MA_GROUPS,(extended["groups"][g] for g in GROUPS))))
    study84 = compare_ma(mapped84,event_prices)
    result["pivot84_forward"] = {"groups":dict(zip(GROUPS,(study84["groups"][g] for g in MA_GROUPS))),
        "missing_anchor_by_group":{g:len(selected["groups"][g])-len(extended["groups"][g]) for g in GROUPS},
        "same_frozen_membership_no_reclassification":True,"research_only":True}
    return result
