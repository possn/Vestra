"""Research-only joint pre-pivot breakout and sustained follow-through outcomes."""
from collections import Counter
from datetime import date, datetime, timezone
import hashlib
import json
import math
import re

from prebreakout_forward_events import breakout_event

TRIGGER = 10
FOLLOW = 10
TOTAL = TRIGGER + FOLLOW
DISTANCE_BREAKS = (0.05, 0.10, 0.15, 0.25)
ACTIVE = "verified_nonflat_price_and_volume_at_capture"
US_EXCHANGES = {"NYQ", "NMS", "NGM", "NCM", "ASE", "PCX", "BTS"}


def _position(case):
    try:
        close, pivot = float(case["signalClose"]), float(case["resistance"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(close) and math.isfinite(pivot) and 0 < close < pivot):
        return None
    distance = 1 - close / pivot
    for band, bound in enumerate(DISTANCE_BREAKS):
        if distance <= bound:
            return band, distance
    return None


def matching_key(case):
    position = _position(case)
    if (case.get("unbroken_at_capture") is not True or position is None
        or case.get("activity_quality_at_capture") != ACTIVE):
        return None
    return (case["observed_at"], case["signal_session"], position[0])


def qualifies_candidate(case):
    return (case.get("group", "geometry_pass_ma_pass") == "geometry_pass_ma_pass"
            and case.get("canonical_quality_at_capture") == "canonical_structural_gates_passed"
            and matching_key(case) is not None)


def match_pairs(selection, verified=None):
    """Same immutable capture/session, positive activity, MA and distance band.

    Matches are fixed before grades, never replace incomplete controls, and
    never reuse a ticker. Same-slot names remain dependent observations.
    """
    groups = selection["groups"]
    controls = {}
    for control in groups["geometry_fail_ma_pass"]:
        key = matching_key(control)
        if key is not None:
            controls.setdefault(key, []).append(control)
    candidates = [case for case in groups["geometry_pass_ma_pass"] if qualifies_candidate(case)]
    pairs = []
    used = set()
    for case in sorted(candidates, key=lambda row: (row["observed_at"], row["ticker"])):
        key = matching_key(case)
        possible = [c for c in controls.get(key, [])
                    if c["ticker"] != case["ticker"] and c["ticker"] not in used]
        if case["ticker"] in used or not possible:
            continue
        distance = _position(case)[1]
        proof = verified or {}
        case_has_proof = proof.get((case["observed_at"], case["ticker"])) is True
        control = min(possible, key=lambda c: (
            case_has_proof and proof.get((c["observed_at"], c["ticker"])) is not True,
            abs(_position(c)[1] - distance), c["ticker"]))
        pairs.append((case, control))
        used.update((case["ticker"], control["ticker"]))
    return candidates, pairs


def _frozen_identities(archive, cases):
    """Read only the exact frozen slot, never current ticker/region metadata."""
    cache, results = {}, {}
    for case in cases:
        stamp = datetime.fromisoformat(case["observed_at"]).astimezone(timezone.utc)
        d = stamp.date().isoformat()
        slot = stamp.hour // 6
        path = archive / d[:4] / "slots" / f"{d}-slot{slot}.json"
        if path not in cache:
            try:
                capture = json.loads(path.read_text(encoding="utf-8"))
                snapshot_stamp = datetime.fromisoformat(capture["generated_at"])
                block = capture["research_observations"]
                if (capture["schema"] != "vestra_prebreakout_v1" or snapshot_stamp != stamp
                    or block["point_in_time_capture_not_historical_reconstruction"] is not True
                    or capture.get("scan_slot_utc") != slot):
                    raise ValueError("unverified capture")
                cache[path] = (capture.get("universe_provenance_audit", {}).get("source_index_sha256"),
                               block["rows"],block.get("benchmark_listing_identity_policy") is not None)
            except (OSError, KeyError, TypeError, ValueError, AttributeError):
                cache[path] = (None, [], False)
        digest, rows, require_listing = cache[path]
        matching = [r for r in rows if isinstance(r, dict) and r.get("ticker") == case["ticker"]]
        if len(matching) != 1 or matching[0].get("last_session") != case["signal_session"]:
            continue
        row = matching[0]
        status = row.get("prebreakout_validation_benchmark_identity_status")
        identity = row.get("prebreakout_validation_benchmark_identity")
        if status is not None and (status != "verified_same_slot" or not isinstance(identity, dict)):
            # An explicit same-slot abstention must not fall through to an
            # older-style watch certificate from a conflicting chart lookup.
            continue
        if not isinstance(identity, dict):
            watch = row.get("geometry_watch")
            identity = watch.get("benchmark_identity") if isinstance(watch, dict) else None
        if _spy_identity_verified(identity, case["ticker"], digest,
                                  observed_at=stamp,require_listing_class=require_listing):
            results[(case["observed_at"], case["ticker"])] = True
    return results


def _spy_identity_verified(identity, ticker, digest, *, observed_at=None, require_listing_class=False):
    """Common reader for strict and Watch; v1 remains historical only."""
    exact=(isinstance(identity,dict) and isinstance(digest,str)
           and re.fullmatch(r"[a-f0-9]{64}",digest) is not None
           and identity.get("source_index_sha256")==digest
           and identity.get("ticker")==ticker and identity.get("benchmark")=="SPY"
           and identity.get("quote_currency")=="USD"
           and identity.get("canonical_region")=="United States"
           and identity.get("quote_type")=="EQUITY"
           and identity.get("provider_chart_listing_exchange") in US_EXCHANGES
           and identity.get("price_basis")=="yahoo_auto_adjusted_daily_close")
    if not exact:
        return False
    if identity.get("policy")=="geometry_watch_us_usd_broad_market_v1":
        return not require_listing_class
    if (identity.get("policy")!="geometry_watch_us_usd_broad_market_v2"
        or identity.get("issuer_domicile_verified") is not False or not isinstance(observed_at,datetime)):
        return False
    from prebreakout_listing_class import issuer_filing_evidence, verified_directory_common_stock_declaration
    listing=identity.get("listing_class_evidence")
    issuer=issuer_filing_evidence(listing,ticker,observed_at)
    return (issuer is not None and issuer.get("security_class")=="common_stock"
            and listing.get("issuer_filing_evidence")==issuer
            and verified_directory_common_stock_declaration(listing,ticker,identity["provider_chart_listing_exchange"],
                                       observed_at))



def _close_path(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("missing daily bars")
    dates, close = [], {}
    for row in rows:
        day = date.fromisoformat(row["date"])
        value = row["close"]
        if (type(value) not in (int, float) or not math.isfinite(value) or value <= 0
            or (dates and day <= dates[-1])):
            raise ValueError("invalid or duplicate daily close")
        dates.append(day)
        close[day] = value
    return dates, close


def _frozen_base_status(case, dates, bars, bench_dates, anchor):
    """Reconcile the frozen pivot and dates; report whole-snapshot identity separately."""
    proof = case.get("frozen_base_window")
    if not isinstance(proof, dict) or proof.get("basis") != "yahoo_auto_adjusted_daily_ohlcv_at_capture":
        return "frozen_base_proof_unavailable", "not_compared"
    digest, start, last_high = (proof.get(k) for k in (
        "closed_bar_snapshot_sha256", "base_start_session", "observed_last_high"))
    if (not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None
        or not isinstance(start, str) or type(last_high) not in (int, float)
        or not math.isfinite(last_high) or last_high <= 0):
        return "frozen_base_proof_unavailable", "not_compared"
    window = [(day, row) for day, row in zip(dates, bars) if day <= anchor][-40:]
    expected = [day for day in bench_dates if day <= anchor][-40:]
    if (len(window) != 40 or len(expected) != 40 or window[0][0].isoformat() != start
        or window[-1][0] != anchor or [day for day, _ in window] != expected):
        return "frozen_base_sessions_mismatched", "not_compared"
    compact = [[day.isoformat(), *(float(row[k]) for k in ("close", "high", "low", "volume"))]
               for day, row in window]
    # Use the same absolute rounding tolerance as the anchor-close check.
    if abs(max(row[2] for row in compact[:-1]) - case["resistance"]) > .00002 or abs(compact[-1][2] - last_high) > .00002:
        return "frozen_base_highs_mismatched", "not_compared"
    current = hashlib.sha256(json.dumps(compact, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    return "frozen_base_dates_and_highs_reconciled", "exact_match" if current == digest else "mismatch"


def assess(case, bars, benchmark, identity_verified=False, *, require_frozen_base=False):
    """Strictly pre-pivot label. Unknown histories or relative identity abstain."""
    out = {"technical_label": None, "joint_label": None}
    if matching_key(case) is None:
        return {**out, "reason": "not_verified_pre_pivot_capture"}
    if not bars:
        return {**out, "reason": "missing_asset_ohlcv"}
    try:
        stamp = datetime.fromisoformat(case["observed_at"])
        if stamp.tzinfo is None:
            raise ValueError("timezone required")
        anchor = date.fromisoformat(case["signal_session"])
        cutoff = stamp.astimezone(timezone.utc).date()
        if anchor > cutoff:
            raise ValueError("anchor after publication")
        dates, price = _close_path(bars)
        bench_dates, bench_price = _close_path(benchmark)
        reference = [d for d in bench_dates if d > cutoff][:TOTAL]
        immature = len(reference) < TOTAL

        def abstain(reason):
            if not immature:
                return {**out, "reason": reason}
            # Preserve the final maturity contract. Context describes why
            # this prefix cannot be used even as an interim observation.
            return {**out, "reason": "reference_window_immature",
                    "trigger_observation": {
                        "status": "unverified_prefix", "reason": reason,
                        "reference_sessions_available": len(reference),
                        "observed_trigger_sessions": None,
                        "event_date": None, "counts_as_final_outcome": False}}

        # Every asset session across the archived anchor, publication and
        # available reference prefix must match SPY, not merely its last date.
        end = reference[-1] if reference else cutoff
        selected = [d for d in dates if anchor <= d <= end]
        clock = [d for d in bench_dates if anchor <= d <= end]
        if not clock or clock[0] != anchor or selected != clock:
            return abstain("asset_reference_sessions_missing_or_mismatched")
        reference_warmup = [d for d in bench_dates if d <= cutoff][-20:]
        asset_warmup = [d for d in dates if d <= cutoff][-20:]
        if len(reference_warmup) != 20 or asset_warmup != reference_warmup:
            return abstain("prior_volume_sessions_missing_or_mismatched")
        # Do not let an actual close above the frozen pivot before the scan
        # was published become a clean pre-pivot training observation.
        if any(price[d] >= case["resistance"] for d in selected if anchor <= d <= cutoff):
            return abstain("not_pre_pivot_at_publication")
        signal = {"ticker": case["ticker"], "date": case["signal_session"],
                  "signalClose": case["signalClose"], "resistance": case["resistance"],
                  "signalPriceBasis": "yahoo_auto_adjusted_asof_publication"}
        snapshot = {"schema": "vestra_prebreakout_v1", "generated_at": case["observed_at"], "signals": [signal]}
        clipped = [row for day, row in zip(dates, bars) if day <= end]
        try:
            event = breakout_event(snapshot, case["ticker"], clipped, TRIGGER)
        except (ValueError, KeyError, TypeError, OverflowError):
            return abstain("invalid_or_unreconciled_forward_observations")
        status = event["status"]
        if status in ("pending", "confirmed", "not_confirmed") and require_frozen_base:
            base_status, digest_status = _frozen_base_status(case, dates, bars, bench_dates, anchor)
            out.update(frozen_base_window_status=base_status, frozen_base_ohlcv_digest_status=digest_status)
            if (base_status in ("frozen_base_sessions_mismatched", "frozen_base_highs_mismatched")
                or (not immature and base_status != "frozen_base_dates_and_highs_reconciled")):
                return abstain(base_status)
        if immature:
            if status not in ("pending", "confirmed", "not_confirmed"):
                return abstain(status)
            return {**out, "reason": "reference_window_immature",
                    "trigger_observation": {
                        "status": ("confirmed_trigger_observed" if status == "confirmed"
                                   else "full_trigger_window_no_confirmation" if status == "not_confirmed"
                                   else "no_confirmation_in_observed_prefix" if reference
                                   else "no_completed_post_publication_session"),
                        "reference_sessions_available": len(reference),
                        "observed_trigger_sessions": min(len(reference), TRIGGER),
                        "event_date": event["event_date"], "counts_as_final_outcome": False}}
        if event.get("horizon_matured") is not True or status not in ("confirmed", "not_confirmed"):
            return {**out, "reason": status}
        if status == "not_confirmed":
            technical = "no_confirmed_breakout"
            return {**out, "technical_label": technical, **(
                {"joint_label": technical} if identity_verified is True
                else {"reason": "benchmark_instrument_identity_unverified"})}
        follow = event.get("durability", {}).get(str(FOLLOW), {})
        if follow.get("status") != "observed" or type(follow.get("held_pivot")) is not bool:
            return {**out, "reason": "followthrough_immature"}
        event_day = date.fromisoformat(event["event_date"])
        time = reference.index(event_day)
        later = reference[time + FOLLOW]
        result = {**out, "event_date": event["event_date"], "followthrough_date": later.isoformat()}
        if not follow["held_pivot"]:
            technical = "false_breakout_lost_pivot"
            return {**result, "technical_label": technical, **(
                {"joint_label": technical} if identity_verified is True
                else {"reason": "benchmark_instrument_identity_unverified"})}
        absolute = price[later] / price[event_day] - 1
        technical = "pivot_held_positive_10" if absolute > 0 else "pivot_held_without_10_session_gain"
        result.update(technical_label=technical, asset_10_session_return=round(absolute, 6))
        if identity_verified is not True:
            return {**result, "reason": "benchmark_instrument_identity_unverified"}
        checks = {}
        for window in (5, FOLLOW):
            day = reference[time + window]
            gross = price[day] / price[event_day]
            relative = gross / (bench_price[day] / bench_price[event_day]) - 1
            checks[window] = relative
        qualified = absolute > 0 and all(value > 0 for value in checks.values())
        return {**result,
                "joint_label": "confirmed_and_sustained_relative_gain" if qualified
                    else "confirmed_pivot_held_without_sustained_relative_gain",
                "spy_relative_5_session": round(checks[5], 6),
                "spy_relative_10_session": round(checks[FOLLOW], 6)}
    except (ValueError, KeyError, TypeError, OverflowError, ZeroDivisionError, IndexError):
        return {**out, "reason": "invalid_or_unreconciled_forward_observations"}


def plan_pairs(archive, selection):
    """Freeze the same controls for collection and evaluation, before observing outcomes."""
    groups = selection["groups"]
    eligible_candidates, _ = match_pairs(selection)
    if eligible_candidates:
        keys = {matching_key(case) for case in eligible_candidates}
        potential = eligible_candidates + [c for c in groups["geometry_fail_ma_pass"] if matching_key(c) in keys]
        verified = _frozen_identities(archive, potential)
    else:
        verified = {}
    candidates, pairs = match_pairs(selection, verified)
    return verified, candidates, pairs


def report(archive, selection, event_prices, benchmark):
    groups = selection["groups"]
    verified, candidates, pairs = plan_pairs(archive, selection)
    # Preserve technical evidence even if a candidate has no suitable control.
    chosen = candidates + [control for _, control in pairs]
    def grade(case):
        proof = verified.get((case["observed_at"], case["ticker"]), False)
        label = assess(case, (event_prices or {}).get(case["ticker"]), benchmark, proof, require_frozen_base=True)
        return {"ticker": case["ticker"], "observed_at": case["observed_at"],
                "signal_session": case["signal_session"], "verified_us_usd_benchmark": proof, **label}
    def capture_key(case):
        return case["observed_at"], case["ticker"]
    grades = {capture_key(case): grade(case) for case in chosen}
    records = []
    for case, control in pairs:
        left, right = grades[capture_key(case)], grades[capture_key(control)]
        # No pair is numerically usable without point-in-time proof for both arms.
        complete = all(x["verified_us_usd_benchmark"] and x["joint_label"] is not None for x in (left, right))
        records.append({"candidate": left, "control": right, "pair_jointly_evaluable": complete})
    complete = [p for p in records if p["pair_jointly_evaluable"]]
    return {
        "schema": "vestra_prebreakout_joint_outcome_research_v1",
        "trigger_sessions": TRIGGER, "followthrough_sessions": FOLLOW, "minimum_full_reference_sessions": TOTAL,
        "success_rule": "existing_confirmed_trigger_then_hold_pivot_all_10_positive_asset_10_and_spy_relative_5_and_10",
        "candidate_rule": selection.get("selection_policy", "first_at_risk_capture_canonical_structural_pass_and_geometry_ma_pass"),
        "available_same_slot_control_captures": len(groups["geometry_fail_ma_pass"]),
        "selected_candidates_missing_frozen_benchmark_identity": sum(
            grades[capture_key(c)]["verified_us_usd_benchmark"] is not True for c in candidates),
        "source_geometry_and_ma_pass_captures": len(groups["geometry_pass_ma_pass"]),
        "excluded_candidate_capture_reasons": dict(Counter(
            reason for case in groups["geometry_pass_ma_pass"] for reason in (
                "canonical_structure_not_passed" if case.get("canonical_quality_at_capture")
                != "canonical_structural_gates_passed" else None,
                "pre_pivot_position_or_activity_unverified" if matching_key(case) is None else None
            ) if reason is not None)),
        "control_preference": "verified_benchmark_identity_if_both_available_then_nearest_frozen_pivot_distance",
        "control_rule": "same_frozen_slot_and_session_nonflat_activity_ma_pass_geometry_fail_same_pivot_distance_band",
        "distance_bands_upper_fraction": list(DISTANCE_BREAKS),
        "matching_uses_future_outcome": False,
        "matched_tickers_not_independent_or_randomized": True,
        "not_matched_on_sector_size_liquidity_or_trading_cost": True,
        "archived_captures_are_not_untouched_out_of_sample_validation": True,
        "calendar_is_exact_observed_spy_sessions_not_independently_verified": True,
        "research_only": True, "probability_calibrated": False, "predictive_validity_established": False,
        "candidate_technical_observation_counts": dict(Counter(
            grades[capture_key(c)]["technical_label"] or "abstain" for c in candidates)),
        "interim_trigger_observations_not_final_outcomes": True,
        "final_outcome_frozen_base_rule": "exact_40_observed_dates_frozen_pivot_and_anchor_high_required",
        "frozen_base_ohlcv_digest_is_separate_provenance_not_a_grade_gate": True,
        "breakout_volume_uses_independently_observed_daily_bars_not_frozen_volume": True,
        "candidate_unknown_reasons": dict(Counter(
            grades[capture_key(c)]["reason"] for c in candidates if grades[capture_key(c)].get("reason"))),
        "eligible_candidates_in_bounded_existing_cohort": len(candidates),
        "matched_pairs_before_outcomes": len(records),
        "matched_pairs_final_jointly_evaluable": len(complete),
        "jointly_evaluable_distinct_capture_dates": len({p["candidate"]["observed_at"][:10] for p in complete}),
        "unmatched_candidates": len(candidates) - len(records),
        "calibrated_success_probability": None,
        "candidate_records": [grades[capture_key(c)] for c in candidates],
        "pairs": records,
    }
