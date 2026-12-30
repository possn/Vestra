"""Immutable observation ledger for the *daily* geometry-first watch.

Separate from slot/legacy cohorts. Match controls before knowing future
outcomes; unknown identity/liquidity cannot become a negative control.
"""
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
import math
import hashlib
import re
import json
from collections import Counter

POLICY = "daily_geometry_transition_capture_v1"
SCHEMA = "vestra_daily_geometry_transition_archive_v1"
STAGES = ("approaching_sma150", "fresh_sma150_reclaim")
IDENTITY_KEYS = ("ticker", "name", "currency", "quote_type")
MATURITY_KEYS = ("fresh_transition", "ma50_rising", "ma150_rising",
                 "ma150_improving", "volatility_contracting", "accumulation",
                 "volume_drying_or_seller_asymmetry")
HORIZONS = (5, 10, 20, 60)
PRICE_BUDGET = 8
SELECTION_INPUT_POLICY = "complete_geometry_selection_input_v1"


def descriptor(stock):
    if (isinstance(stock, dict) and stock.get("quote_type") == "EQUITY"
            and all(isinstance(stock.get(k), str) and stock[k] for k in IDENTITY_KEYS)):
        return {k: stock[k] for k in IDENTITY_KEYS}
    return None


def quote_matches(ticker, identity, quote):
    return (identity is not None and isinstance(quote, dict)
            and (quote.get("symbol"), quote.get("currency"), quote.get("instrumentType"))
            == (ticker, identity["currency"], "EQUITY")
            and isinstance(quote.get("exchangeName"), str) and bool(quote["exchangeName"]))


def control_features_complete(row):
    maturity = row.get("maturity") or {}
    return (all(type(maturity.get(k)) is bool for k in MATURITY_KEYS)
            and all(type(row.get(k)) in (int, float) and math.isfinite(row[k])
                    for k in ("ma150_distance_pct", "distance_pct", "base_width_pct",
                              "ma50_slope5_pct", "ma150_slope10_pct", "atr_ratio",
                              "realized_vol_ratio", "volume_ratio", "obv", "cmf")))


def classify(row):
    from refresh_prebreakout_scanner import geometry_first_watch_kind
    if row.get("watch_qualified") is True:
        return "watch" if row.get("quote_verified") is True and row.get("liquidity_verified") is True and geometry_first_watch_kind(row["initial"]) is not None else "unverified"
    if geometry_first_watch_kind(row["initial"]) is not None:
        return "qualified_not_published"
    if (row.get("quote_verified") is True and row.get("liquidity_verified") is True
            and control_features_complete(row["initial"])):
        return "control"
    return "unverified"


def field_digests(bars, span):
    """Fixed capture window; hashes expose which field changed, without raw redistribution."""
    sample=bars[-(span+41):]
    if len(sample)!=span+41:raise ValueError("incomplete anchor field window")
    return _field_hashes(sample)


def _field_hashes(sample):
    return {k:hashlib.sha256(json.dumps([b[k] for b in sample],separators=(",",":"),allow_nan=False).encode()).hexdigest()
            for k in ("date","close","high","low","volume")}


def valid_field_digests(digests):
    return (isinstance(digests,dict) and set(digests)=={"date","close","high","low","volume"}
            and all(isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v) for v in digests.values()))


def selection_input(bars, initial, *, normalization_policy=None):
    """Freeze every bar used to select the best base AND evaluate transition.

    The selected span + 41 reference bars alone do not cover the competing
    longer bases, SMA150's prior slope (170 bars) or sometimes even SMA150.
    Store hashes, not third-party raw daily prices.
    """
    n=initial["history_sessions_available"]
    if type(n) is not int or not 160<=n<=300 or len(bars)<n:
        raise ValueError("incomplete geometry selection input")
    sample=bars[-n:]
    return {"policy":SELECTION_INPUT_POLICY, "sessions":n,
            "first_session":sample[0]["date"],"last_session":sample[-1]["date"],
            "field_sha256":_field_hashes(sample),
            **({"normalization_policy":normalization_policy} if normalization_policy is not None else {})}


def valid_selection_input(proof, initial):
    try:
        n=proof["sessions"]
        from same_response_ohlcv import POLICY as SAME_RESPONSE_POLICY
        return (proof["policy"]==SELECTION_INPUT_POLICY
                and ("normalization_policy" not in proof or proof["normalization_policy"]==SAME_RESPONSE_POLICY)
                and type(n) is int
                and 160<=n<=300 and n==initial["history_sessions_available"]
                and n>=initial["base_sessions"]+41
                and proof["last_session"]==initial["last_session"]
                and (date.fromisoformat(proof["last_session"])-date.fromisoformat(proof["first_session"])).days>=n-1
                and valid_field_digests(proof["field_sha256"]))
    except (TypeError,KeyError,ValueError,AttributeError):
        return False


def capture(cases, watch, canonical, charts, fx, now, quote_check, *, anchor_fields, selection_inputs, directory_rows=None,raw_basis_proofs=None):
    """Use only the leftover existing four-lookup budget after production watch."""
    from refresh_prebreakout_scanner import (geometry_first_watch_kind, verified_usd_liquidity,
        GEOMETRY_FIRST_MAX_IDENTITY_CHECKS)
    names = {r["ticker"]: r for r in watch["rows"] if r["verified_at"] == now.isoformat()}
    checks = watch["identity_checks"]
    extra = 0
    rows = []
    near = [r for r in cases if r.get("stage") in STAGES]
    for raw in sorted(near, key=lambda r: (r["stage"], abs(r["ma150_distance_pct"]), r["ticker"])):
        ticker = raw["ticker"]
        identity = descriptor(canonical.get(ticker))
        qualified = ticker in names
        initial = names[ticker] if qualified else raw
        if (not qualified and geometry_first_watch_kind(raw) is None
                and control_features_complete(raw) and identity and ticker not in charts
                and checks + extra < GEOMETRY_FIRST_MAX_IDENTITY_CHECKS):
            extra += 1
            quote_check(ticker)
        quote = charts.get(ticker)
        quote_verified = quote_matches(ticker, identity, quote)
        usd = (verified_usd_liquidity(raw.get("local_turnover20"), identity["currency"], fx, now.date())
               if quote_verified else None)
        floor = {"small_caps": 1e6, "mid_large_caps": 5e6}.get(raw.get("cap_group_index_units"))
        row = {"ticker": ticker, "initial": initial, "canonical_identity": identity,
               "provider_quote": quote if quote_verified else None,
               "quote_verified": quote_verified, "usd_turnover20": round(usd, 2) if usd is not None else None,
               "liquidity_verified": usd is not None and floor is not None and usd >= floor,
               "watch_qualified": qualified, "anchor_field_sha256": anchor_fields.get(ticker),
               "selection_input":selection_inputs.get(ticker),
               **({"provider_basis_proof":raw_basis_proofs.get(ticker)} if raw_basis_proofs is not None else {}),
               "directory_evidence": (directory_rows or {}).get(ticker) if quote_verified else None}
        row["arm"] = classify(row)
        rows.append(row)
    return {"policy": POLICY, "selection_input_policy":SELECTION_INPUT_POLICY, "captured_at": now.isoformat(), "research_only": True,
            "probability_calibrated": False, "watch_identity_checks": checks,
            "additional_control_checks": extra, "rows": rows}


def raw_basis_envelope_valid(row):
    from same_response_ohlcv import valid_raw_basis_proof, compare_raw_basis
    proof=row.get("provider_basis_proof")
    selection=row.get("selection_input")
    initial=row.get("initial") or {}
    independently=initial.get("independent_long_geometry")
    if independently is None:
        return proof is None or valid_raw_basis_proof(proof,selection)
    # A remeasured same-response row must keep its own full new raw proof.
    # Validate that the prior proof and the new proof reconcile all raw
    # selection fields; a changed price/volume or missing proof is unknown.
    try:
        prior=independently["prior_selection_input"]
        old=independently["prior_raw_basis_proof"]
        prior_context=independently["prior_frozen_context"]
        stamp=datetime.fromisoformat(initial["verified_at"])
        read_at=datetime.fromisoformat(independently["source_read_at"])
        comparison=compare_raw_basis(old,proof,prior)
        return (independently["policy"]=="fresh_same_response_geometry_v1"
                and stamp.tzinfo is not None and read_at.tzinfo is not None
                and read_at.date()==stamp.date() and 0<=(read_at-stamp).total_seconds()<=900
                and prior.get("sessions")==selection.get("sessions")==300
                and all(prior.get(k)==selection.get(k) for k in ("first_session","last_session","normalization_policy"))
                and valid_selection_input(prior,initial) and valid_raw_basis_proof(proof,selection)
                and isinstance(independently["prior_anchor_sha256"],str)
                and re.fullmatch(r"[a-f0-9]{64}",independently["prior_anchor_sha256"]) is not None
                and prior_context.get("state")=="unknown" and prior_context.get("reason")=="frozen_base_anchor_mismatch"
                and prior_context.get("anchor_raw_basis_diagnostic",{}).get("status")=="raw_ohlcv_reconciled_reported_adjustment_changed"
                and prior_context.get("anchor_raw_basis_diagnostic",{}).get("window_date_count_matches") is True
                and comparison==independently["full_selection_raw_comparison"]
                and comparison["status"]=="raw_ohlcv_reconciled_reported_adjustment_changed"
                and set(comparison["changed_fields"])=={"reported_adjusted_close","adjustment_ratio"})
    except (KeyError,TypeError,ValueError,AttributeError):
        return False


def validate_rows(block, roster, stamp, watch):
    """Require the exact full near-transition capture, not just displayed names."""
    if (block.get("policy") != POLICY or block.get("selection_input_policy")!=SELECTION_INPUT_POLICY or block.get("captured_at") != stamp
            or block.get("research_only") is not True or block.get("probability_calibrated") is not False
            or block.get("watch_identity_checks") != watch["identity_checks"]
            or type(block.get("additional_control_checks")) is not int
            or not 0 <= block["additional_control_checks"] <= 4-watch["identity_checks"]
            or not isinstance(block.get("rows"), list)):
        raise ValueError("invalid daily research envelope")
    published = {r["ticker"]: r for r in watch["rows"]}
    observed = set()
    for r in block["rows"]:
        ticker, a = r["ticker"], r["initial"]
        if (ticker not in roster or ticker in observed or a.get("ticker") != ticker
                or a.get("verified_at") != stamp or a.get("stage") not in STAGES
                or not valid_anchor(a, stamp) or not valid_field_digests(r.get("anchor_field_sha256"))
                or not valid_selection_input(r.get("selection_input"),a)
                or not raw_basis_envelope_valid(r)
                or r.get("watch_qualified") is not (ticker in published)
                or (ticker in published and a != published[ticker])
                or r.get("quote_verified") is not quote_matches(ticker, r.get("canonical_identity"), r.get("provider_quote"))
                or r.get("arm") != classify(r)
                or (ticker in published and r["arm"] != "watch")):
            raise ValueError("invalid or duplicate transition observation")
        floor = {"small_caps": 1e6, "mid_large_caps": 5e6}.get(a["cap_group_index_units"])
        usd = r.get("usd_turnover20")
        if (r.get("liquidity_verified") is not (r["quote_verified"] and floor is not None and
                type(usd) in (int, float) and math.isfinite(usd) and usd >= floor)):
            raise ValueError("invalid transition liquidity")
        observed.add(ticker)
    if not set(published) <= observed:
        raise ValueError("daily watch missing from capture")
    return block["rows"]


def valid_anchor(a, stamp):
    from prebreakout_anticipatory_forward import _verified_watch_base
    from refresh_prebreakout_scanner import geometry_first_lineage_valid
    try:
        captured = datetime.fromisoformat(stamp)
        proof = a["watch_base_evidence"]
        return (captured.tzinfo is not None and a["policy"] == "heartbeat_geometry_first_research_v1"
                and a["research_only"] is True and a["probability"] is None
                and a["unbroken_recent_pivot"] is True and a["source"] == "yahoo:daily_ohlcv"
                and a["stage"] in STAGES and 0 < (captured.date()-date.fromisoformat(a["last_session"])).days <= 4
                and 0 < a["close"] < a["pivot"] and _verified_watch_base(a)
                and proof.get("initial_watch_lineage_policy") == "no_recent_closed_range_break_v1"
                and geometry_first_lineage_valid(a)
                and a["same_session_pivot_evidence"]["state"] in ("observed_below_pivot", "unverified"))
    except (TypeError, KeyError, ValueError, AttributeError):
        return False


def make_archive(feed, rows):
    shown = {r["ticker"] for r in feed["heartbeat_geometry_first_watch"]["rows"]}
    return {"schema": SCHEMA, "scope": "complete_same_daily_run_near_transition_cases",
            "policy": POLICY, "research_only": True, "probability_calibrated": False,
            "selection_input_policy":SELECTION_INPUT_POLICY,
            **({"chart_session_policy":feed["chart_session_policy"]} if "chart_session_policy" in feed else {}),
            "generated_at": feed["generated_at"], "source_commit": feed["source_commit"],
            "source_index_sha256": feed["source_index_sha256"],
            "eligible_ticker_set_sha256": feed["eligible_ticker_set_sha256"],
            "coverage": feed["coverage"], "partition_captured_at": feed["partition_captured_at"],
            "rows": [{**r, "displayed": r["ticker"] in shown} for r in sorted(rows,key=lambda a:a["ticker"])]}


def directory_declaration_verified(r):
    from prebreakout_listing_class import verified_directory_common_stock_declaration
    try:
        quote=r["provider_quote"]
        return verified_directory_common_stock_declaration(
            r.get("directory_evidence"),r["ticker"],quote["exchangeName"],
            datetime.fromisoformat(r["initial"]["verified_at"]))
    except (TypeError,ValueError,KeyError,AttributeError):
        return False


def matches(a, b):
    """Conservative exact stage/reclaim age/venue/currency + fixed calipers."""
    from refresh_prebreakout_scanner import geometry_first_watch_timing
    x,y=a["initial"],b["initial"]
    qa,qb=a.get("provider_quote"),b.get("provider_quote")
    try:
        return (a["arm"] == "watch" and a["displayed"] is True and b["arm"] == "control"
                and a["ticker"] != b["ticker"] and isinstance(qa,dict) and isinstance(qb,dict)
                and directory_declaration_verified(a) and directory_declaration_verified(b)
                and (qa["currency"],qa["exchangeName"]) == (qb["currency"],qb["exchangeName"])
                and all(x[k]==y[k] for k in ("stage","last_session","cap_group_index_units"))
                and geometry_first_watch_timing(x) is not None
                and geometry_first_watch_timing(x)==geometry_first_watch_timing(y)
                and (x["stage"]!="fresh_sma150_reclaim" or x["sma150_cross_age_sessions"]==y["sma150_cross_age_sessions"])
                and control_features_complete(x) and control_features_complete(y)
                and x["same_session_pivot_evidence"].get("state")==y["same_session_pivot_evidence"].get("state")
                and abs(x["ma150_distance_pct"]-y["ma150_distance_pct"]) <= 2
                and abs(x["distance_pct"]-y["distance_pct"]) <= 5
                and abs(x["base_width_pct"]-y["base_width_pct"]) <= 15
                and .25 <= a["usd_turnover20"]/b["usd_turnover20"] <= 4)
    except (KeyError, TypeError, ZeroDivisionError):
        return False


def select(archive, as_of, limit=PRICE_BUDGET, *, basis_candidates=None):
    """Freeze first observed ticker across arms; never replace it after outcomes.

    Optionally retain the first separately proved raw-basis observation for
    source diagnostics. This is not a new performance episode or control.
    """
    from prebreakout_session_integrity import publication_policy_valid, POLICY as CHART_SESSION_POLICY
    first = {}
    pairs = []
    snapshots = 0
    unavailable = set()
    for p in sorted(Path(archive).glob("????-??-??*.json")):
        try:
            snap=json.loads(p.read_text())
            stamp=datetime.fromisoformat(snap["generated_at"])
            if (not publication_policy_valid(snap) or stamp.tzinfo is None or stamp.date()>as_of or p.stem not in (stamp.date().isoformat(),stamp.date().isoformat()+"-published",stamp.date().isoformat()+"-session-verified")
                    or snap["schema"]!=SCHEMA or snap["policy"]!=POLICY
                    or snap["probability_calibrated"] is not False
                    or snap["research_only"] is not True
                    or snap.get("publication_membership_reverified") is not True
                    or not re.fullmatch(r"[a-f0-9]{40}",snap.get("source_commit",""))
                    or not all(re.fullmatch(r"[a-f0-9]{64}",snap.get(k,"")) for k in
                               ("source_index_sha256","eligible_ticker_set_sha256","publication_index_sha256"))
                    or snap.get("coverage",{}).get("all_partitions_verified") is not True):continue
            if snap.get("selection_input_policy") not in (None,SELECTION_INPUT_POLICY):continue
            if snap["scope"] not in ("complete_same_daily_run_near_transition_cases","published_watch_only_original_2026_12_22"):
                continue
            rows=snap["rows"]
            if not isinstance(rows,list):continue
            counts=Counter(r.get("ticker") for r in rows if isinstance(r,dict))
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
        snapshots+=1
        new=[]
        for r in rows:
            try:
                ticker=r["ticker"]; a=r["initial"]; row_stamp=a["verified_at"]
                previously_seen=ticker in first
                if (counts[ticker]!=1 or (previously_seen and basis_candidates is None) or not valid_anchor(a,row_stamp)
                        or row_stamp not in snap["partition_captured_at"] or a["ticker"]!=ticker):
                    continue
                # A published-only bootstrap cannot synthesize a control.
                if snap["scope"]=="published_watch_only_original_2026_12_22":
                    if (p.stem!="2026-12-22-published" or
                            snap.get("original_publication_commit")!="df190898f408590464a404dc51ff4d009c1869d9"
                            or snap.get("original_publication_blob")!="45094c2f2704a57bdc5ba3373553bc2a359de45f"
                            or r["arm"]!="watch" or r["displayed"] is not True):continue
                elif (p.stem not in (stamp.date().isoformat(),stamp.date().isoformat()+"-session-verified") or
                      (p.stem.endswith("-session-verified") and snap.get("chart_session_policy")!=CHART_SESSION_POLICY) or not valid_field_digests(r.get("anchor_field_sha256"))
                      or (snap.get("selection_input_policy")==SELECTION_INPUT_POLICY and
                          not valid_selection_input(r.get("selection_input"),a))
                      or (r.get("selection_input") is not None and not valid_selection_input(r.get("selection_input"),a))
                      or not raw_basis_envelope_valid(r)
                      or classify(r)!=r["arm"] or
                      r.get("quote_verified") is not quote_matches(ticker,r.get("canonical_identity"),r.get("provider_quote"))):
                    continue
                floor={"small_caps":1e6,"mid_large_caps":5e6}.get(a["cap_group_index_units"])
                usd=r.get("usd_turnover20")
                if r["arm"] in ("watch","control") and (floor is None or
                        type(usd) not in (int,float) or not math.isfinite(usd) or usd<floor
                        or r.get("liquidity_verified") is not True):
                    continue
                obj={**r,"capture_date":stamp.date().isoformat(),"published_at":snap["generated_at"],
                     "source_commit":snap["source_commit"],
                     "chart_session_policy":snap.get("chart_session_policy")}
                if r["arm"] not in ("watch","control") or (r["arm"]=="watch" and not r["displayed"]):
                    if not previously_seen:unavailable.add(ticker)
                    continue
                if (basis_candidates is not None and r.get("provider_basis_proof") is not None
                        and snap["scope"]=="complete_same_daily_run_near_transition_cases"
                        and snap.get("chart_session_policy")==CHART_SESSION_POLICY
                        and directory_declaration_verified(r)):
                    # Validated above against the exact selection window. Do
                    # NOT use a later capture in place of a first signal.
                    basis_candidates.setdefault(ticker,obj)
                if previously_seen:continue
                first[ticker]=obj
                new.append(obj)
            except (TypeError,ValueError,KeyError,AttributeError):continue
        used=set()
        for a in sorted(new,key=lambda r:r["ticker"]):
            peers=[b for b in new if b["ticker"] not in used and matches(a,b)]
            if not peers:continue
            b=min(peers,key=lambda b:(abs(a["initial"]["ma150_distance_pct"]-b["initial"]["ma150_distance_pct"]),
                                      abs(a["initial"]["distance_pct"]-b["initial"]["distance_pct"]),b["ticker"]))
            pairs.append((a["ticker"],b["ticker"]));used.add(b["ticker"])
    # Budget pairs jointly, then unpaired displayed watches. Stable UTC rotation
    # never substitutes the later capture or reselects from successful downloads.
    pair_limit=min(2,limit//2)
    if len(pairs)>pair_limit and pair_limit:
        start=(as_of.toordinal()*pair_limit)%len(pairs)
        shortlist=(pairs[start:]+pairs[:start])[:pair_limit]
    else: shortlist=pairs[:pair_limit]
    chosen=[first[t] for pair in shortlist for t in pair]
    paired={t for pair in pairs for t in pair}
    solos=[r for t,r in first.items() if r["arm"]=="watch" and r["displayed"] and t not in paired]
    left=limit-len(chosen)
    if left and solos:
        start=(as_of.toordinal()*left)%len(solos) if len(solos)>left else 0
        chosen+=(solos[start:]+solos[:start])[:left]
    # Do not discard unmatched, fully evidenced controls merely because
    # their matched watch is absent. Use the remaining existing price
    # budget; these observations are never paired or used for lift.
    left=limit-len(chosen)
    controls=[r for t,r in first.items() if r["arm"]=="control" and t not in paired
              and r.get("chart_session_policy")==CHART_SESSION_POLICY
              and directory_declaration_verified(r)
              and valid_selection_input(r.get("selection_input"),r["initial"])]
    # Rotate a stable, pre-outcome roster. Never substitute after downloads.
    if left>0 and controls:
        start=(as_of.toordinal()*left)%len(controls) if len(controls)>left else 0
        chosen += [{**r,"unmatched_observational_control":True}
                   for r in (controls[start:]+controls[:start])[:left]]
    from refresh_prebreakout_scanner import geometry_first_watch_timing
    timing_counts=Counter(geometry_first_watch_timing(r["initial"]) or "unknown" for r in first.values() if r["arm"]=="watch" and r["displayed"])
    return chosen,shortlist,{"first_displayed_watches_by_timing":dict(timing_counts),"snapshots":snapshots,"unique_first_eligible_observations":len(first),
                            "first_displayed_watches":sum(r["arm"]=="watch" and r["displayed"] for r in first.values()),
                            "first_controls":sum(r["arm"]=="control" for r in first.values()),
                            "fully_evidenced_unmatched_controls":len(controls),
                            "selected_unmatched_observational_controls":sum(r.get("unmatched_observational_control") is True for r in chosen),
                            "unique_unverified_or_not_displayed_observations":len(unavailable),"matched_pairs":len(pairs)}


def select_basis_diagnostics(basis_candidates, primary, as_of, limit=PRICE_BUDGET):
    """Spend only unused daily slots on first raw-basis observations.

    A newer raw proof for a legacy-selected ticker has its own request
    window. It remains source evidence, never a repeated signal or outcome.
    """
    primary_keys={(c["ticker"],c["source_commit"],c["published_at"]) for c in primary
                  if c.get("provider_basis_proof") is not None}
    candidates=sorted((r for r in basis_candidates.values()
                       if (r["ticker"],r["source_commit"],r["published_at"]) not in primary_keys),
                      key=lambda r:(r["published_at"],r["ticker"]))
    left=max(0,limit-len(primary))
    if not left or not candidates:return [],len(candidates)
    start=(as_of.toordinal()*left)%len(candidates) if len(candidates)>left else 0
    return (candidates[start:]+candidates[:start])[:left],len(candidates)


def basis_diagnostic_report(cases, prices, replay_basis, failures, *, primary_count, available):
    """No outcomes, probabilities or membership changes in this sidecar."""
    from same_response_ohlcv import compare_raw_basis
    records=[]
    for case in cases:
        ticker=case["ticker"]
        frozen=case["selection_input"]
        comparison=compare_raw_basis(case["provider_basis_proof"],replay_basis.get(ticker),frozen)
        status="unavailable"
        bars=prices.get(ticker)
        if bars:
            try:
                through_anchor=[b for b in bars if b["date"]<=frozen["last_session"]]
                if len(through_anchor)>=frozen["sessions"]:
                    actual=selection_input(through_anchor,case["initial"],normalization_policy=frozen.get("normalization_policy"))
                    status="exact" if actual==frozen else "mismatch"
            except (TypeError,KeyError,ValueError,AttributeError):pass
        records.append({"ticker":ticker,"source_commit":case["source_commit"],
                        "published_at":case["published_at"],"last_session":frozen["last_session"],
                        "provider_basis_comparison":comparison,"adjusted_selection_status":status,
                        "download_error":failures.get(ticker)})
    return {"policy":"first_raw_basis_per_ticker_unused_daily_slots_v1",
            "source_diagnostic_only":True,"not_an_outcome_cohort":True,
            "no_endpoint_listing_continuity_proof":True,"not_predictive_validation":True,
            "price_budget":PRICE_BUDGET,"primary_request_slots":primary_count,
            "available_additional_proofs":available,"selected_additional_proofs":len(cases),
            "total_request_slots":primary_count+len(cases),
            "comparison_counts":dict(Counter(r["provider_basis_comparison"]["status"] for r in records)),
            "records":records}


def evaluate(case, bars, *, replay_basis=None):
    from same_response_ohlcv import compare_raw_basis
    from refresh_prebreakout_scanner import watch_base_evidence, dated_internal_swing_proof
    from prebreakout_forward_events import breakout_event
    from nyse_arca_core_calendar import core_sessions
    r={**case,"anchor_status":"missing_or_changed_ohlcv","endpoint_listing_continuity_verified":False,
       "selection_input_status":"legacy_selection_input_not_captured" if case.get("selection_input") is None else "unverified",
       "provider_basis_comparison":compare_raw_basis(case.get("provider_basis_proof"),replay_basis,case.get("selection_input")),
       "outcomes":{str(h):{"status":"unknown"} for h in HORIZONS}}
    if not bars:return r
    a=case["initial"]
    try:
        stamp=datetime.fromisoformat(case["published_at"])
        days=[date.fromisoformat(b["date"]) for b in bars]
        i=days.index(date.fromisoformat(a["last_session"]))
        if any(x>=y for x,y in zip(days,days[1:])):return r
        proof=watch_base_evidence(bars[:i+1],a,stamp.date())
        frozen=case.get("anchor_field_sha256")
        if proof!=a["watch_base_evidence"]:
            if proof.get("state")=="verified_pre_pivot" and all(proof.get(k)==a["watch_base_evidence"].get(k)
                    for k in proof.keys()|a["watch_base_evidence"].keys() if k!="closed_bar_sha256"):
                r["anchor_status"]="frozen_ohlcv_hash_mismatch"
                if valid_field_digests(frozen):
                    replay_fields=field_digests(bars[:i+1],a["base_sessions"])
                    r["changed_anchor_fields"]=[k for k in frozen if frozen[k]!=replay_fields[k]]
            return r
        if a.get("dated_internal_swing_proof") is not None and dated_internal_swing_proof(bars[:i+1],a,proof)!=a["dated_internal_swing_proof"]:
            r["anchor_status"]="dated_internal_swing_proof_conflict"
            return r
        if valid_field_digests(frozen) and field_digests(bars[:i+1],a["base_sessions"])!=frozen:
            r["anchor_status"]="frozen_field_hash_conflict"
            return r
        r["anchor_status"]="exact_frozen_ohlcv_reconciled"
        full=case.get("selection_input")
        if full is not None:
            if not valid_selection_input(full,a):
                r["selection_input_status"]="invalid_captured_selection_input"
                return r
            if len(bars[:i+1])<full["sessions"]:
                r["selection_input_status"]="incomplete_selection_input_history"
                return r
            replay=selection_input(bars[:i+1],a,normalization_policy=full.get("normalization_policy"))
            if replay!=full:
                r["selection_input_status"]="frozen_selection_input_mismatch"
                r["changed_selection_input_fields"]=[k for k in full["field_sha256"]
                                                      if replay["field_sha256"][k]!=full["field_sha256"][k]]
                return r
            r["selection_input_status"]="exact_full_selection_input_reconciled"
        snapshot={"schema":"vestra_prebreakout_v1","generated_at":case["published_at"],"signals":[{
            "ticker":case["ticker"],"date":a["last_session"],"signalClose":a["close"],
            "signalPriceBasis":"yahoo_auto_adjusted_asof_publication","resistance":a["pivot"]}]}
        exchange=(case.get("provider_quote") or {}).get("exchangeName")
        future=[d for d in days if d>stamp.date()]
        for h in HORIZONS:
            event=breakout_event(snapshot,case["ticker"],bars,h)
            calendar=False
            if exchange in ("NYQ","PCX") and len(future)>=h:
                calendar=(future[:h]==core_sessions(stamp.date()+timedelta(days=1),future[h-1]+timedelta(days=1)))
            r["outcomes"][str(h)]={"status":"observational_only","event":event,
                "observed_windows_match_nyse_core_calendar":calendar,"observed_session_dates":[d.isoformat() for d in future[:h]],
                "identity_continuity_unverified":True}
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError):
        r["anchor_status"]="unverified"
        r["outcomes"]={str(h):{"status":"unknown"} for h in HORIZONS}
    return r


def ma50_slope_state(initial):
    current=initial.get("ma50_slope5_pct")
    prior=initial.get("prior_ma50_slope5_pct")
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (current,prior)):
        return "unknown"
    if current<0:
        # Capture rounds the current slope to four decimals; don't claim
        # improvement inside the rounding interval.
        if abs(current-prior)<=.00005:
            return "unknown"
        return "negative_improving" if current>prior else "negative_not_improving"
    if current>0:
        return "positive_after_nonpositive" if prior<=0 else "positive_already"
    # Current slope is rounded at capture; zero is not proof of flatness.
    return "unknown"


def report(cases,pairs,counts,prices, *, replay_basis=None):
    records=[evaluate(c,prices.get(c["ticker"]),replay_basis=(replay_basis or {}).get(c["ticker"])) for c in cases]
    by={r["ticker"]:r for r in records}
    horizons={}
    from refresh_prebreakout_scanner import geometry_first_watch_timing
    for h in HORIZONS:
        def mature(r):
            e=r["outcomes"][str(h)].get("event",{})
            return e.get("status") in ("confirmed","not_confirmed") and e.get("horizon_matured") is True
        watches=[r for r in records if r["arm"]=="watch" and mature(r)]
        observed=[(by[a],by[b]) for a,b in pairs if mature(by[a]) and mature(by[b])
                  and by[a]["outcomes"][str(h)].get("observed_session_dates")==by[b]["outcomes"][str(h)].get("observed_session_dates")]
        solo_controls=[r for r in records if r.get("unmatched_observational_control") is True
                       and r["arm"]=="control" and mature(r)
                       and r["selection_input_status"]=="exact_full_selection_input_reconciled"]
        horizons[str(h)]={"displayed_watch_observed_mature":len(watches),
            "unmatched_control_observed_mature":len(solo_controls),
            "unmatched_control_observed_confirmed":sum(r["outcomes"][str(h)]["event"]["status"]=="confirmed" for r in solo_controls),
            "unmatched_control_observed_by_timing_and_ma50":{
                timing:{state:{"mature":sum(geometry_first_watch_timing(r["initial"])==timing and ma50_slope_state(r["initial"])==state for r in solo_controls),
                               "confirmed":sum(geometry_first_watch_timing(r["initial"])==timing and ma50_slope_state(r["initial"])==state and r["outcomes"][str(h)]["event"]["status"]=="confirmed" for r in solo_controls)}
                        for state in ("negative_improving","negative_not_improving","positive_after_nonpositive","positive_already","unknown")}
                for timing in ("approach","first_close","follow_up")},
            "displayed_watch_observed_confirmed":sum(r["outcomes"][str(h)]["event"]["status"]=="confirmed" for r in watches),
            "displayed_watch_observed_by_timing":{
                timing: {"mature":sum(geometry_first_watch_timing(r["initial"])==timing for r in watches),
                         "confirmed":sum(geometry_first_watch_timing(r["initial"])==timing and r["outcomes"][str(h)]["event"]["status"]=="confirmed" for r in watches)}
                for timing in ("approach","first_close","follow_up")},
            "paired_observed_mature":len(observed),
            "paired_observed_exact_nyse_calendar":sum(a["outcomes"][str(h)]["observed_windows_match_nyse_core_calendar"] and b["outcomes"][str(h)]["observed_windows_match_nyse_core_calendar"] for a,b in observed),
            "displayed_watch_full_selection_input_mature":sum(r["selection_input_status"]=="exact_full_selection_input_reconciled" for r in watches),
            "paired_full_selection_input_mature":sum(a["selection_input_status"]==b["selection_input_status"]=="exact_full_selection_input_reconciled" for a,b in observed),
            "paired_observed_watch_confirmed":sum(a["outcomes"][str(h)]["event"]["status"]=="confirmed" for a,b in observed),
            "paired_observed_control_confirmed":sum(b["outcomes"][str(h)]["event"]["status"]=="confirmed" for a,b in observed),
            "certified_paired_mature":0}
    return {"policy":POLICY,"research_only":True,"probability_calibrated":False,
            "no_endpoint_listing_continuity_proof":True,"not_independent_validation":True,
            "outcome_start_policy":"strictly_after_utc_publication_date_no_same_day_inference",
            "cohort_membership_policy":"first_eligible_observation_per_ticker_across_arms_no_reset_proof",
            "control_pairing_policy":"same_daily_run_stage_reclaim_age_venue_currency_session_and_intraday_evidence_fixed_calipers",
            "pair_requires_same_capture_directory_common_stock_declaration_not_legal_or_endpoint_certification":True,
            "unmatched_control_policy":"remaining_budget_full_capture_directory_and_selection_input_observational_only_no_lift",
            "price_budget":PRICE_BUDGET,"selected_count":len(cases),"counts":counts,
            "selected_pairs":pairs,"horizons":horizons,"records":records,
            "provider_basis_diagnostic_only":True,
            "provider_basis_comparison_counts":dict(Counter(r["provider_basis_comparison"]["status"] for r in records))}
