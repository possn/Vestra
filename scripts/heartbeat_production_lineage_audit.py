"""Audit production Heartbeat anchors on already downloaded research histories.

This never creates candidates. Caps and liquidity are the frozen scanner
classification, not a historically complete security master.
"""
from collections import Counter
from hashlib import sha256
import json
from datetime import date
import math

from train_heartbeat_breakout import stamp

MAX_SLOTS = 96
MAX_MISMATCH_DETAILS = 24


def digest(value):
    return sha256(json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def exact_anchors(archive, cutoff, *, diagnostics_asof=None):
    """Eligible comparison arms must predate outcome lookup and come from one slot."""
    from prebreakout_recovery_setup import HEARTBEAT_SLOT_CAPTURE_POLICY, HEARTBEAT_DEMAND_POLICY

    groups = ("small_caps", "mid_large_caps")
    # Published slot names are date-sortable; bound scheduled replay work.
    if diagnostics_asof is None:
        paths = sorted((p for p in archive.glob("*/slots/*-slot*.json")
                        if "2026-12-18-slot3.json" <= p.name < f"{cutoff}-"), key=lambda p:p.name)[-MAX_SLOTS:]
    else:
        paths = sorted(archive.glob(f"*/slots/{cutoff}-slot*.json"), key=lambda p:p.name)[-4:]
    for path in paths:
        try:
            snapshot = json.loads(path.read_bytes())
            created = snapshot["generated_at"]
            origin = stamp(created)
            slot = snapshot["heartbeat_same_slot_capture"]
            if (snapshot["schema"] != "vestra_prebreakout_v1"
                    or (origin.date() >= cutoff if diagnostics_asof is None
                        else origin.date() != cutoff or origin > diagnostics_asof)
                    or path.name != f"{origin.date()}-slot{origin.hour//6}.json"
                    or snapshot["scan_slot_utc"] != origin.hour//6
                    or slot["policy"] != HEARTBEAT_SLOT_CAPTURE_POLICY
                    or slot["probability_calibrated"] is not False or slot["captured_at"] != created):
                continue
            listed = [(group, row, True) for group in groups for row in slot["by_cap_group"][group]]
            # The display ranking is used ONLY to diagnose previously vetoed rows.
            # It can never extend the eligible before-cap cohort.
            displayed = [(group, row, False) for group in groups
                         for row in snapshot["recovery_setup_rankings"][group]
                         if (row.get("pre_pivot_demand") or {}).get("reason") == "prior_closed_range_break"]
            duplicate = Counter(row.get("ticker") for _, row, _ in listed + displayed if isinstance(row, dict))
            yield created, slot.get("adjudication_counts", {}), [
                (group, row, eligible) for group, row, eligible in listed + displayed
                if isinstance(row, dict) and isinstance(row.get("ticker"), str)
                and duplicate[row["ticker"]] == 1 and row.get("verified_at") == created
                and row.get("probability") is None and row.get("breakout_already_observed") is False
                and (row.get("pre_pivot_demand") or {}).get("policy") == HEARTBEAT_DEMAND_POLICY]
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue


def inspect_anchor(row, group, bars, benchmark, published_at):
    """Replay the actual chosen window before computing outcome or alternatives."""
    if not bars:
        return "missing_ohlcv", None

    from prebreakout_recovery_setup import recovery_setup, verified_pre_pivot_demand
    from refresh_prebreakout_scanner import closed_range_breakouts, relative_strength_shadow, technical_evidence_shadow
    try:
        session = date.fromisoformat(row["last_session"])
        origin = stamp(published_at).date()
        if session >= origin:
            return "invalid_closed_session", None
        dated = [dict(bar, day=date.fromisoformat(bar["date"])) for bar in bars]
        if any(a["day"] >= b["day"] for a, b in zip(dated, dated[1:])):
            return "unordered_history", None
        prefix = [bar for bar in dated if bar["day"] <= session]
        if not prefix or prefix[-1]["day"] != session:
            return "missing_anchor_session", None
        if not all(all(type(b[k]) in (int,float) and math.isfinite(b[k]) and b[k] > 0
                       for k in ("close","high","low","volume"))
                   and b["low"] <= b["close"] <= b["high"]
                   for b in prefix):
            return "invalid_ohlcv", None
        benchmark_prefix = [b for b in benchmark if b["date"] <= row["last_session"]]
        audit = {}
        setup = recovery_setup(prefix, technical_evidence_shadow(prefix),
                               relative_strength_shadow(prefix, benchmark_prefix),
                               group == "small_caps", audit)
        if not setup:
            return "legacy_not_replayed:" + (audit.get("first_rejection") or "unknown"), None
        fields = ("base_reference_sessions", "resistance", "close")
        differences = [name for name in fields if setup[name] != row[name]]
        if differences:
            return "frozen_window_or_price_mismatch", {"mismatch": differences,
                "frozen_anchor_sha256": digest([group, row["last_session"], [row[name] for name in fields]]),
                "replay_anchor_sha256": digest([group, setup["last_session"], [setup[name] for name in fields]]),
                "input_prefix_sha256": digest([[b[k] for k in ("date","close","high","low","volume")] for b in prefix])}
        # The frozen capture governs session freshness. The research replay
        # cannot certify a global exchange calendar; it never creates a signal.
        proof = verified_pre_pivot_demand(prefix, setup, closed_range_breakouts)
        if proof.get("reason") == "prior_closed_range_break":
            start = len(prefix) - setup["base_reference_sessions"] - 20
            events = closed_range_breakouts(prefix, start, len(prefix))
            approach = {b["date"] for b in prefix[-20:]}
            return "prior_closed_range_break", {
                "in_base": sum(e["session"] not in approach for e in events),
                "in_approach": sum(e["session"] in approach for e in events),
                "before_window_in_reference": len(closed_range_breakouts(
                    prefix, max(40, start - 40), start)),
            }
        saved = row["pre_pivot_demand"]
        same_state = (proof.get("stage"), proof.get("reason")) == (saved.get("stage"), saved.get("reason"))
        demand_keys = ("volume_ratio_10_to_30", "up_session_volume_ratio_10_to_30",
                       "up_session_volume_share_10")
        if not same_state or any(proof.get(key) != saved.get(key) for key in demand_keys):
            return "frozen_demand_mismatch", None
        if proof.get("stage") == "watch_before_breakout":
            return "expanding", None
        if proof.get("reason") == "demand_not_expanding":
            return "nonexpanding", None
        return proof.get("reason", "not_comparable"), None
    except (ValueError, KeyError, TypeError, ZeroDivisionError, OverflowError):
        return "invalid_anchor", None


def audit_production_lineage(archive, series, cutoff, *, benchmark=(), evaluated_at=None):
    """Observed coverage and matched five-session outcomes; no odds or promotion."""
    from prebreakout_heartbeat_forward import evaluate
    from train_heartbeat_breakout import prospective_h5

    statuses, adjudications, offsets, totals = Counter(), Counter(), Counter(), Counter()
    seen, offsets_by_ticker = set(), set()
    inspected = {}
    same_day = Counter()
    same_day_adjudications = Counter()
    mismatch_counts = Counter()
    mismatch_details = []
    feeds = [(False, exact_anchors(archive, cutoff))]
    if evaluated_at is not None:
        asof = stamp(evaluated_at)
        if asof.date() == cutoff:
            feeds.append((True, exact_anchors(archive, cutoff, diagnostics_asof=asof)))
    for diagnostic_only, created, decisions, rows in ((lane, *row) for lane, feed in feeds for row in feed):
        if diagnostic_only:
            same_day["slots"] += 1
        else:
            totals["slots"] += 1
        for counts in decisions.values():
            if isinstance(counts, dict):
                (same_day_adjudications if diagnostic_only else adjudications).update({key: value for key, value in counts.items()
                                      if type(value) is int and value >= 0})
        teams = {}
        for group, row, eligible in rows:
            ticker = row["ticker"]
            lane_counts = same_day if diagnostic_only else totals
            lane_counts["accessible_anchors"] += 1
            if not eligible:
                lane_counts["accessible_prior_break_anchors"] += 1
            proof = row.get("pre_pivot_demand") or {}
            key = (ticker, group, created[:10], row.get("last_session"), row.get("close"),
                   row.get("resistance"), row.get("base_reference_sessions"), proof.get("stage"),
                   proof.get("reason"), proof.get("volume_ratio_10_to_30"),
                   proof.get("up_session_volume_ratio_10_to_30"), proof.get("up_session_volume_share_10"))
            if not all(type(value) in (str,int,float,type(None)) for value in key):
                (same_day if diagnostic_only else statuses)["invalid_anchor"] += 1
                continue
            if key not in inspected:
                inspected[key] = inspect_anchor(row, group, series.get(ticker), benchmark, created)
            status, details = inspected[key]
            (same_day if diagnostic_only else statuses)[status] += 1
            if details is not None and status == "frozen_window_or_price_mismatch":
                lane_name = "same_day_diagnostic" if diagnostic_only else "before_cutoff"
                for field in details["mismatch"]:
                    mismatch_counts[f"{lane_name}:{field}"] += 1
                if len(mismatch_details) < MAX_MISMATCH_DETAILS:
                    mismatch_details.append({"scope":lane_name, "anchor_id":digest([created,ticker]), **details})
            if diagnostic_only:
                continue  # zero access to pair selection or H5 evaluation
            if details is not None and status == "prior_closed_range_break" and ticker not in offsets_by_ticker:
                offsets_by_ticker.add(ticker)
                offsets.update(details)
                offsets["distinct_reconciled_tickers"] += 1
            turnover = row.get("usd_turnover20")
            if (eligible and status in ("expanding", "nonexpanding") and ticker not in seen
                    and type(turnover) in (int, float) and math.isfinite(turnover)
                    and turnover >= (1_000_000 if group == "small_caps" else 5_000_000)):
                teams.setdefault((group,row["last_session"]), {}).setdefault(status, []).append(row)
        for group_rows in teams.values():
            positive = sorted(group_rows.get("expanding", []), key=lambda r: r["ticker"])
            negative = group_rows.get("nonexpanding", [])
            for p in positive:
                if p["ticker"] in seen:
                    continue
                peers = [(abs(p["distance_pct"] - n["distance_pct"]),
                          abs(p["base_width_pct"] - n["base_width_pct"]), n["ticker"], n)
                         for n in negative if n["ticker"] not in seen
                         and abs(p["distance_pct"] - n["distance_pct"]) <= 2
                         and abs(p["base_width_pct"] - n["base_width_pct"]) <= 15]
                if not peers:
                    continue
                n = min(peers)[-1]
                seen.update((p["ticker"], n["ticker"]))
                totals["matched_outcome_blind_pairs"] += 1
                outcomes = []
                for row in (p, n):
                    bars = series[row["ticker"]]
                    case = {"ticker":row["ticker"], "published_at":created, "initial":row, "x":()}
                    try:
                        outcomes.append(prospective_h5(case, evaluate(case, bars), bars, cutoff))
                    except (KeyError, ValueError, IndexError, TypeError):
                        break
                if len(outcomes) == 2:
                    totals["matched_mature_pairs"] += 1
                    totals["expanding_confirmed"] += outcomes[0]["y"]
                    totals["nonexpanding_confirmed"] += outcomes[1]["y"]
    return {
        "research_only": True, "publication_allowed": False, "probability_calibrated": False,
        "historical_universe_verified": False, "exchange_calendar_verified": False,
        "new_or_independent_holdout": False, "can_estimate_lift": False,
        "lift_status": ("no_mature_matched_pairs" if not totals["matched_mature_pairs"]
                        else "descriptive_counts_only_no_independent_holdout"),
        "method": "frozen_production_recovery_and_demand_replay_v1", "maximum_archived_slots": MAX_SLOTS,
        "reset_policy": "no_alternative_window_is_promoted",
        "counts": dict(totals), "full_capture_adjudications": dict(adjudications),
        "prior_break_adjudications_not_exposed_in_accessible_rankings": max(0,
            adjudications["prior_closed_range_break"] - totals["accessible_prior_break_anchors"]),
        "not_exposed_scope": "adjudications_minus_accessible_unique_in_each_slot_not_distinct_tickers",
        "replay_status": dict(statuses), "reconciled_distinct_ticker_breaks": dict(offsets),
        "breakout_horizon_sessions": 5,
        "exact_mismatch_component_counts": dict(mismatch_counts),
        "bounded_mismatch_details": mismatch_details,
        "same_day_diagnostics_only": {"counts":dict(same_day), "adjudications":dict(same_day_adjudications),
                                     "included_in_H5":False, "published_no_later_than":evaluated_at},
    }
