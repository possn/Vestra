"""Frozen first-publication anticipatory base evaluation, no inferred outcomes."""
from datetime import datetime, date, timezone
from collections import Counter
import json
import math
from statistics import median
from prebreakout_forward_events import breakout_event, has_unexplained_calendar_gap
from prebreakout_joint_outcome_forward import _spy_identity_verified

HORIZONS=(5,10,20,60)
POLICY="anticipatory_base_v1"

def select(archive, limit=64):
    selected={}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            snap=json.loads(path.read_text(encoding="utf-8"))
            stamp=datetime.fromisoformat(snap["generated_at"].replace("Z","+00:00"))
            if stamp.tzinfo is None:continue
            stamp=stamp.astimezone(timezone.utc)
            if snap.get("schema")!="vestra_prebreakout_v1" or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json" or snap.get("scan_slot_utc")!=stamp.hour//6:continue
            block=snap["research_observations"]
            if block.get("point_in_time_capture_not_historical_reconstruction") is not True:continue
            for row in block["rows"]:
                a=row.get("anticipatory_base") or {}
                ticker=row.get("ticker")
                if not isinstance(ticker,str) or not ticker or ticker in selected:continue
                if row.get("evaluable") is not True or a.get("policy")!=POLICY or a.get("status")!="observed" or a.get("research_only") is not True or a.get("probability") is not None or a.get("unbroken_recent_pivot") is not True:continue
                close,pivot,span=a["close"],a["pivot"],a["base_sessions"]
                if not all(type(v) in (float,int) and math.isfinite(v) for v in (close,pivot)) or not 0<close<pivot or span not in (80,100,120,150,180,220,240):continue
                if a["last_session"]!=row["last_session"] or date.fromisoformat(a["last_session"])>stamp.date():continue
                selected[ticker]={"ticker":ticker,"published_at":stamp.isoformat(),"initial":a,"classic_structural_pass":row.get("first_rejection")=="passed_structural_gates"}
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return list(selected.values())[:limit],len(selected)

def _observed_prior_breakouts(bars, dates, start, end):
    """Positive contradictions only, after independently reconciling the old pivot."""
    from refresh_prebreakout_scanner import historical_breakout_dates

    # Use only closes known before or on the frozen anchor, with the same
    # 40 reference sessions and exact trigger predicate as the live scanner.
    first=max(0,start-41)
    window=[{**bar,"day":day} for bar,day in zip(bars[first:end+1],dates[first:end+1])]
    if any(not all(type(bar.get(k)) in (int,float) and math.isfinite(bar[k])
                   for k in ("close","high","low","volume"))
           or not 0<bar["low"]<=bar["close"]<=bar["high"]
           or bar["volume"]<=0 for bar in window):
        return []
    if has_unexplained_calendar_gap(dates[first:end+1]):
        return []
    return historical_breakout_dates(window,start-first,len(window))



def _replayed_watch_price_breaks(bars, dates, start, end):
    """Compare only observable, reconciled closed ranges before the capture."""
    from refresh_prebreakout_scanner import closed_range_breakouts

    first = start - 40
    if first < 0 or has_unexplained_calendar_gap(dates[first:end+1]):
        return []
    window = [{**bar, "day": day} for bar, day in zip(bars[first:end+1], dates[first:end+1])]
    if any(not all(type(bar.get(k)) in (int, float) and math.isfinite(bar[k])
                   for k in ("close", "high", "low"))
           or not 0 < bar["low"] <= bar["close"] <= bar["high"] for bar in window):
        return []
    return closed_range_breakouts(window, 40, len(window))


def evaluate(case,bars, *, include_sessions=False):
    out={**case,"anchor_status":"unverified","outcomes":{}}
    a=case["initial"]
    is_watch = case.get("capture_type") in (
        "usd_liquidity_gated_geometry_watch", "usd_liquidity_gated_verified_pre_pivot_geometry_watch",
        "daily_chart_review_v1")
    verified_watch = case.get("capture_type") in ("usd_liquidity_gated_verified_pre_pivot_geometry_watch",
                                                  "daily_chart_review_v1")
    reset = a.get("new_base_after_confirmed_breakout") if is_watch else None
    proof = a.get("watch_base_evidence") if is_watch else None
    frozen_dates = set()
    if isinstance(proof, dict) and proof.get("initial_watch_lineage_policy") == "no_recent_closed_range_break_v1":
        breaks = proof.get("initial_watch_price_breakouts")
        if isinstance(breaks, list):
            for breach in breaks:
                try:
                    d = date.fromisoformat(breach["session"])
                    if date.fromisoformat(proof["base_start_session"]) <= d <= date.fromisoformat(a["last_session"]):
                        frozen_dates.add(d.isoformat())
                except (KeyError, ValueError, TypeError):
                    continue
    reset_day = reset.get("last_prior_breakout_session") if isinstance(reset, dict) else None
    if isinstance(reset_day, str):
        frozen_dates.add(reset_day)
    prior = []
    if frozen_dates:
        out["pre_pivot_reconstruction"] = {
            "status": "excluded_frozen_previous_breakout_reset" if reset_day else "contradicted_frozen_recent_range_break",
            "observed_prior_breakout_dates": sorted(frozen_dates),
            "reference_basis": "frozen_at_capture",
            "not_contemporaneous_attestation": False,
            "not_eligible_for_pre_pivot_outcomes": True,
        }
    if not bars:return out
    try:
        dates=[date.fromisoformat(b["date"]) for b in bars]
        i=dates.index(date.fromisoformat(a["last_session"]))
        span=a["base_sessions"]
        if i+1<span or any(x>=y for x,y in zip(dates,dates[1:])):return out
        base=bars[i+1-span:i+1]
        if verified_watch:
            if (not _verified_watch_base(a)
                    or base[0]["date"]!=a["watch_base_evidence"]["base_start_session"]):
                return out
            if reset is not None:
                reset_index=i+1-span-41
                if reset_index<0 or bars[reset_index]["date"]!=reset["reset_start_session"]:
                    return out
        pivot=max(b["high"] for b in base[:-20])
        if abs(pivot-a["pivot"])>0.00002 or abs(bars[i]["close"]-a["close"])>0.00002 or any(b["high"]>=min(pivot,a["pivot"]) for b in base[-20:]):return out
        if case.get("capture_type")=="daily_chart_review_v1" and a.get("geometry_mode")=="broad_heartbeat_base":
            from refresh_prebreakout_scanner import broad_heartbeat_geometry
            replay=broad_heartbeat_geometry(base,pivot)
            original=a.get("broad_geometry_evidence") or {}
            if not replay or any(replay[k]!=original.get(k) for k in
                ("first_contact_offset","last_contact_offset","contact_count","policy")) or any(
                not math.isclose(replay[k],original.get(k,float("nan")),rel_tol=0,abs_tol=.001)
                for k in ("base_width_pct","recent60_width_pct","prior40_width_pct","recent20_width_pct","between_contact_min_low_ratio")):
                return out
        out["anchor_status"]="reconciled"
        if not verified_watch:
            prior=_observed_prior_breakouts(bars,dates,i+1-span,i)
        if "pre_pivot_reconstruction" not in out:
            replayed = _replayed_watch_price_breaks(bars, dates, max(i+1-span, i+1-60), i) if is_watch else []
            if replayed or prior:
                out["pre_pivot_reconstruction"] = {
                    "status": ("contradicted_prior_confirmed_breakout_in_base" if prior
                               else "contradicted_recent_closed_range_break"),
                    "observed_prior_breakout_dates": sorted(set(prior) | {b["session"] for b in replayed}),
                    "reference_basis": "later_same_basis_ohlcv_reconciled_to_frozen_close_and_pivot",
                    "not_contemporaneous_attestation": True,
                    "not_eligible_for_pre_pivot_outcomes": True,
                }
        snapshot={"schema":"vestra_prebreakout_v1","generated_at":case["published_at"],"signals":[{"ticker":case["ticker"],"date":a["last_session"],"signalClose":a["close"],"resistance":a["pivot"],"signalPriceBasis":"yahoo_auto_adjusted_asof_publication"}]}
        cutoff=max(dates[i],datetime.fromisoformat(case["published_at"]).date())
        future=[b for b,d in zip(bars,dates) if d>cutoff]
        for h in HORIZONS:
            event=breakout_event(snapshot,case["ticker"],bars,h)
            result={"event":event,"return_pct":None,"mae_pct":None}
            if (len(future)>=h+1 and event.get("horizon_matured") is True
                    and event.get("status") in ("confirmed","not_confirmed")
                    and not has_unexplained_calendar_gap([date.fromisoformat(b["date"]) for b in future[:h+1]])):
                entry=future[0]["close"]
                window=future[1:h+1]
                result["return_pct"]=100*(window[-1]["close"]/entry-1)
                result["mae_pct"]=100*min(0,min(b["low"]/entry-1 for b in window))
                if include_sessions or "pre_pivot_reconstruction" in out:
                    result["observed_session_dates"]=[future[0]["date"],*(b["date"] for b in window)]
            if "pre_pivot_reconstruction" in out:
                out.setdefault("follow_up_after_prior_breakout",{})[str(h)]=result
            else:
                out["outcomes"][str(h)]=result
    except (ValueError,TypeError,KeyError,ZeroDivisionError,OverflowError):
        out["anchor_status"]="unverified"
        out["outcomes"]={}
    return out

def report(cases,total,prices, *, include_sessions=False):
    records=[evaluate(c,prices.get(c["ticker"]),include_sessions=include_sessions) for c in cases]
    excluded_prior=sum(r.get("pre_pivot_reconstruction",{}).get("not_eligible_for_pre_pivot_outcomes") is True
                       for r in records)
    horizons={}
    for h in HORIZONS:
        rows=[r["outcomes"].get(str(h),{}) for r in records]
        events=[r["event"] for r in rows if r.get("event",{}).get("horizon_matured") is True and r["event"].get("status") in ("confirmed","not_confirmed")]
        leads=[e["observed_sessions"] for e in events if e["status"]=="confirmed"]
        returns=[r["return_pct"] for r in rows if r.get("return_pct") is not None]
        risks=[r["mae_pct"] for r in rows if r.get("mae_pct") is not None]
        horizons[str(h)]={"matured":len(events),"confirmed":len(leads),"not_confirmed":len(events)-len(leads),"unknown_or_pending":len(records)-len(events)-excluded_prior,"excluded_prior_breakout":excluded_prior,"median_sessions_to_breakout":median(leads) if leads else None,"return_count":len(returns),"median_return_pct":median(returns) if returns else None,"median_mae_pct":median(risks) if risks else None}
    return {"schema":"vestra_anticipatory_forward_v1","research_only":True,"probability_calibrated":False,"exchange_calendar_verified":False,"control_group_available":False,"sensitivity_not_measured":True,"selected_count":len(cases),"eligible_unique_first_publications":total,"contradicted_prior_breakout_excluded_from_outcomes":excluded_prior,"anchor_status_counts":dict(Counter(r["anchor_status"] for r in records)),"horizons":horizons,"records":records}


GROUPS=("both","alternative_only","original_only","neither")

def select_geometry_comparison(archive,per_group=24):
    """First complete at-risk geometry capture per ticker, before outcomes.
    Controls share the same structural eligibility, not matched liquidity.
    """
    import hashlib
    first={}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            snap=json.loads(path.read_text(encoding="utf-8"))
            stamp=datetime.fromisoformat(snap["generated_at"].replace("Z","+00:00"))
            if stamp.tzinfo is None:continue
            stamp=stamp.astimezone(timezone.utc)
            if snap.get("schema")!="vestra_prebreakout_v1" or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json" or snap.get("scan_slot_utc")!=stamp.hour//6:continue
            block=snap["research_observations"]
            if block.get("point_in_time_capture_not_historical_reconstruction") is not True:continue
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
        for row in block.get("rows",[]):
            try:
                ticker=row["ticker"]
                a=row["anticipatory_geometry_shadow"]
                v1=row["anticipatory_base"]
                if not isinstance(ticker,str) or not ticker or ticker in first:continue
                if row.get("evaluable") is not True or a.get("policy")!="geometry_first_v1" or a.get("status")!="measured" or a.get("research_only") is not True or a.get("probability") is not None or a.get("geometry_pass") is not True:continue
                checks=a["checks"]
                if checks.get("features_complete") is not True or checks.get("volume_complete") is not True or type(a.get("alternative_pass")) is not bool:continue
                if a["alternative_pass"]!=all(checks.values()):continue
                if v1.get("status") not in ("observed","rejected"):continue
                # Liquidity is not consistently known across experimental arms.
                # Preserve actual v1 acceptance, do not infer structural passes
                # from failed or missing USD checks.
                original=v1.get("status")=="observed"
                if v1.get("reason")=="usd_liquidity_unverified_or_below_floor":continue
                alternative=a["alternative_pass"]
                group="both" if original and alternative else "original_only" if original else "alternative_only" if alternative else "neither"
                close,pivot,span=a["close"],a["pivot"],a["base_sessions"]
                if not all(type(v) in (float,int) and math.isfinite(v) for v in (close,pivot)) or not 0<close<pivot or span not in (80,100,120,150,180,220,240):continue
                if a["last_session"]!=row["last_session"] or date.fromisoformat(a["last_session"])>stamp.date():continue
                if original and (v1.get("policy")!=POLICY or v1.get("pivot")!=pivot or v1.get("close")!=close or v1.get("base_sessions")!=span):continue
                first[ticker]={"ticker":ticker,"published_at":stamp.isoformat(),"initial":a,"group":group}
            except (TypeError,ValueError,KeyError,AttributeError):continue
    groups={g:[] for g in GROUPS}
    for case in sorted(first.values(),key=lambda x:(x["published_at"],hashlib.sha256(("vestra-geometry-first-v1:"+x["ticker"]).encode()).hexdigest())):
        bucket=groups[case["group"]]
        if len(bucket)<per_group:bucket.append(case)
    return groups,dict(Counter(c["group"] for c in first.values()))

def report_geometry_comparison(groups,totals,prices):
    return {"schema":"vestra_geometry_first_forward_v1","research_only":True,
            "first_complete_at_risk_capture_per_ticker":True,
            "control_group_definition":"geometry_pass_both_methods_reject_with_complete_technical_features",
            "groups_not_randomized_or_liquidity_matched":True,
            "sensitivity_outside_geometry_pass_not_measured":True,
            "probability_calibrated":False,
            "groups":{g:report(groups[g],totals.get(g,0),prices) for g in GROUPS}}

PUBLISHED_GEOMETRY_WATCH_LIMIT=24


def _verified_watch_base(watch, *, state="verified_pre_pivot"):
    """Check original capture provenance without inferring a missing proof."""
    proof=watch.get("watch_base_evidence")
    if not isinstance(proof,dict):
        return False
    digest=proof.get("closed_bar_sha256")
    try:
        dates=(date.fromisoformat(proof["base_start_session"]),
               date.fromisoformat(proof["observed_session"]))
    except (KeyError,ValueError,TypeError):
        return False
    span=watch["base_sessions"]
    return (proof.get("schema")=="vestra_watch_pre_pivot_evidence_v1"
            and proof.get("state")==state
            and proof.get("research_only") is True
            and proof.get("basis")=="yahoo_auto_adjusted_daily_ohlcv_at_capture"
            and proof.get("base_sessions")==span
            and proof.get("history_sessions")==span+41
            and proof.get("reference_lookback_sessions")==40
            and proof.get("prior_breakout_history_complete") is True
            and (proof.get("confirmed_breakout_sessions")==[] if state=="verified_pre_pivot"
                 else isinstance(proof.get("confirmed_breakout_sessions"),list)
                 and bool(proof["confirmed_breakout_sessions"]))
            and proof.get("corporate_action_adjustment_verified") is False
            and proof["observed_session"]==watch["last_session"]
            and dates[0]<dates[1]
            and proof.get("adjusted_close")==watch["close"]
            and proof.get("adjusted_pivot")==watch["pivot"]
            and isinstance(digest,str) and len(digest)==64
            and all(c in "0123456789abcdef" for c in digest))


def _watch_matches_frozen_geometry(watch, shadow):
    anchor=("last_session","close","pivot","base_sessions")
    if all(watch.get(key)==shadow.get(key) for key in anchor):
        return "new_base_after_confirmed_breakout" not in watch
    transition=watch.get("new_base_after_confirmed_breakout")
    if (not isinstance(transition,dict) or not _verified_watch_base(watch)
        or transition.get("policy")!="verified_41_closed_bar_reset_after_previous_base_breakout"
        or transition.get("research_only") is not True or transition.get("reset_sessions")!=41
        or any(watch.get(key)!=shadow.get(key) for key in ("last_session","close"))
        or watch.get("base_sessions") not in shadow.get("eligible_windows",[])
        or watch["base_sessions"]>=shadow.get("base_sessions",0)
        or watch["pivot"]>shadow.get("pivot",0)):
        return False
    old=transition.get("original_longer_base_evidence")
    if not isinstance(old,dict):
        return False
    try:
        breaches=old["confirmed_breakout_sessions"]
        latest=transition["last_prior_breakout_session"]
        reset=transition["reset_start_session"]
        return (old.get("state")=="confirmed_prior_breakout"
                and isinstance(breaches,list) and bool(breaches)
                and max(breaches)==latest
                and all(date.fromisoformat(old["base_start_session"])<=date.fromisoformat(day)
                    for day in breaches)
                and date.fromisoformat(latest)<date.fromisoformat(reset)
                <date.fromisoformat(watch["watch_base_evidence"]["base_start_session"])
                and _verified_watch_base({**shadow,"watch_base_evidence":old},
                                         state="confirmed_prior_breakout"))
    except (KeyError,TypeError,ValueError):
        return False


def select_published_geometry_watch(archive, limit=PUBLISHED_GEOMETRY_WATCH_LIMIT, *, as_of=None,
                                    verified_on_existing_tickers=None):
    """Freeze first explicit USD-liquidity-gated Watch capture, never backfill."""
    if type(limit) is not int or limit<1:
        raise ValueError("Geometry Watch download limit must be positive")
    selected={}
    floors={"small_caps":1_000_000,"mid_large_caps":5_000_000}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            snap=json.loads(path.read_text(encoding="utf-8"))
            stamp=datetime.fromisoformat(snap["generated_at"].replace("Z","+00:00"))
            if stamp.tzinfo is None:continue
            stamp=stamp.astimezone(timezone.utc)
            if (snap.get("schema")!="vestra_prebreakout_v1"
                or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json"
                or snap.get("scan_slot_utc")!=stamp.hour//6):
                continue
            block=snap["research_observations"]
            if block.get("point_in_time_capture_not_historical_reconstruction") is not True:continue
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
        candidates={}
        ambiguous=set()
        for row in block.get("rows",[]):
            try:
                ticker=row["ticker"]
                if not isinstance(ticker,str) or not ticker or ticker in selected:continue
                if ticker in candidates or ticker in ambiguous:
                    ambiguous.add(ticker)
                    continue
                candidates[ticker]=row
            except (TypeError,KeyError):continue
        for ticker in sorted(set(candidates)-ambiguous):
            row=candidates[ticker]
            try:
                watch=row["geometry_watch"]
                shadow=row["anticipatory_geometry_shadow"]
                if (row.get("evaluable") is not True or watch.get("policy")!="geometry_watch_v1"
                    or watch.get("status")!="observed" or watch.get("research_only") is not True
                    or "probability" not in watch or watch["probability"] is not None
                    or watch.get("geometry_pass") is not True
                    or watch.get("alternative_pass") is not True
                    or watch.get("unbroken_recent_pivot") is not True
                        or (watch.get("same_session_pivot_evidence") or {}).get("state")=="pivot_touched_or_breached"
                    or shadow.get("policy")!="geometry_first_v1"):
                    continue
                if not _watch_matches_frozen_geometry(watch,shadow):continue
                turn=watch["usd_turnover20"]
                floor=floors[watch["cap_group_index_units"]]
                if type(turn) not in (int,float) or not math.isfinite(turn) or turn<floor:continue
                close,pivot,span=(watch["close"],watch["pivot"],watch["base_sessions"])
                if (not all(type(v) in (float,int) and math.isfinite(v) for v in (close,pivot))
                    or not 0<close<pivot or span not in (80,100,120,150,180,220,240)):
                    continue
                # Other archived selectors also allow a closed, evaluable
                # same-day bar in a late capture; only future anchors conflict.
                if (watch["last_session"]!=row["last_session"]
                    or date.fromisoformat(watch["last_session"])>stamp.date()):
                    continue
                if verified_on_existing_tickers is not None and not _verified_watch_base(watch):
                    continue
                identity=watch.get("benchmark_identity")
                if not isinstance(identity,dict):identity={}
                source=(snap.get("universe_provenance_audit") or {}).get("source_index_sha256")
                eligible_benchmark=(
                    _spy_identity_verified(identity,ticker,source,observed_at=stamp,
                        require_listing_class=block.get("benchmark_listing_identity_policy") is not None)
                    and identity.get("price_basis")==row.get("price_basis"))
                selected[ticker]={"ticker":ticker,"published_at":stamp.isoformat(),
                    "snapshot":path.name,"initial":watch,
                    "capture_type":("usd_liquidity_gated_verified_pre_pivot_geometry_watch"
                                    if verified_on_existing_tickers is not None
                                    else "usd_liquidity_gated_geometry_watch"),
                    "frozen_benchmark_identity":identity if eligible_benchmark else None}
            except (TypeError,ValueError,KeyError,AttributeError):continue
    frozen=list(selected.values())
    if verified_on_existing_tickers is not None:
        # Membership was frozen independently. Exact ticker reuse comes only
        # from the earlier (or identical) legacy request window; never reroll
        # an unavailable capture or select from successful downloads.
        budgeted=[c for c in frozen if c["ticker"] in verified_on_existing_tickers]
        return budgeted[:limit],len(frozen)
    if len(frozen)>limit:
        # Keep fresh captures reachable instead of permanently filling the
        # download budget with the oldest tickers. A stable roster is covered
        # over successive UTC days; mutable or missed runs are not cumulative.
        day=as_of or datetime.fromisoformat(frozen[-1]["published_at"]).date()
        start=(day.toordinal()*limit)%len(frozen)
        frozen=frozen[start:]+frozen[:start]
    return frozen[:limit],len(frozen)


def _geometry_watch_benchmark(record, prices, benchmark):
    """Keep the original asset entry/exit. Never intersect away a missing session."""
    from prebreakout_forward_evaluation import evaluate as evaluate_matched
    for horizon,outcome in record["outcomes"].items():
        outcome.update(benchmark_return_pct=None, benchmark_excess_return_pct_points=None)
        if not record.get("frozen_benchmark_identity"):
            outcome["benchmark_alignment"]="frozen_us_usd_identity_unverified"
            continue
        observed=outcome.get("observed_session_dates")
        if not observed:
            outcome["benchmark_alignment"]="asset_outcome_pending_or_unverified"
            continue
        try:
            if len(observed)!=int(horizon)+1 or sorted(set(observed))!=observed:
                raise ValueError("invalid observed asset sessions")
            first,last=observed[0],observed[-1]
            spy=[b for b in (benchmark or []) if first<=b["date"]<=last]
            if [b["date"] for b in spy]!=observed:
                outcome["benchmark_alignment"]="closed_sessions_not_exactly_matched"
                continue
            asset=[b for b in prices if first<=b["date"]<=last]
            if [b["date"] for b in asset]!=observed:
                raise ValueError("changed asset session window")
            evaluated=evaluate_matched(
                {"ticker":record["ticker"],"date":record["published_at"][:10]},
                asset,spy,horizons=(int(horizon),))
            result=evaluated["results"].get(int(horizon))
            if evaluated["entry"]!=first or not result or result["exit"]!=last:
                raise ValueError("changed entry or exit")
            outcome.update(benchmark_alignment="matched_all_observed_closed_sessions",
                benchmark_return_pct=100*result["spy_return"],
                benchmark_excess_return_pct_points=100*result["excess_return"])
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            outcome["benchmark_alignment"]="benchmark_price_evidence_unverified"


def report_published_geometry_watch(cases,total,prices, *, limit=PUBLISHED_GEOMETRY_WATCH_LIMIT,
                                    benchmark=None):
    observed=report(cases,total,prices,include_sessions=True)
    for record in observed["records"]:
        _geometry_watch_benchmark(record,prices.get(record["ticker"],[]),benchmark)
    for horizon,summary in observed["horizons"].items():
        excess=[r["outcomes"].get(horizon,{}).get("benchmark_excess_return_pct_points")
                for r in observed["records"]]
        paired=[value for value in excess if value is not None]
        summary.update(benchmark_matched_return_count=len(paired),
                       median_benchmark_excess_return_pct_points=median(paired) if paired else None)
    return {**observed,
            "schema":"vestra_published_geometry_watch_forward_v1",
            "cohort_policy":"first_archived_usd_liquidity_gated_geometry_watch_per_ticker",
            "capture_not_ui_card_display":True,
            "excludes_frozen_resets_and_confirmed_recent_closed_range_breaks":True,
            "benchmark_policy":"SPY_only_for_frozen_US_USD_equity_exact_closed_sessions",
            "benchmark_not_sector_or_risk_adjusted":True,
            "max_cases_per_run":limit,
            "not_selected_due_to_budget":max(0,total-len(cases)),
            "overflow_policy":"deterministic_utc_day_round_robin",
            "horizons_describe_current_selected_slice_not_cumulative":True,
            "legacy_structural_comparison_is_separate":True,
            "not_a_trading_signal_or_predictive_validation":True}


DAILY_CHART_FORWARD_BUDGET=16

def select_daily_chart_review(archive, *, as_of, limit=DAILY_CHART_FORWARD_BUDGET):
    """Freeze first fresh top-12 published radar entries, before outcomes.
    
    No carried, unranked, reconstructed or ambiguous records qualify.
    Membership is separate from classical VCP and existing Geometry Watch.
    """
    if type(limit) is not int or limit<1:
        raise ValueError("positive daily chart sample budget required")
    from refresh_prebreakout_scanner import daily_chart_volume_valid,daily_chart_history_valid,daily_chart_geometry_valid
    selected={}
    floors={"small_caps":1_000_000,"mid_large_caps":5_000_000}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            snap=json.loads(path.read_text(encoding="utf-8"))
            stamp=datetime.fromisoformat(snap["generated_at"].replace("Z","+00:00"))
            if stamp.tzinfo is None:continue
            stamp=stamp.astimezone(timezone.utc)
            if (stamp.date()>as_of or snap.get("schema")!="vestra_prebreakout_v1"
                    or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json"
                    or snap.get("scan_slot_utc")!=stamp.hour//6):continue
            block=snap["daily_chart_review"]
            research=snap["research_observations"]
            if (block.get("policy")!="daily_chart_review_v1"
                    or block.get("scope")!="rolling_18h_observed_cross_slot"
                    or block.get("captured_at")!=snap["generated_at"]
                    or block.get("probability_calibrated") is not False
                    or research.get("point_in_time_capture_not_historical_reconstruction") is not True):continue
            ranked=block["rows"]
            rows=research["rows"]
            if not isinstance(ranked,list) or not isinstance(rows,list):continue
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
        by_ticker={}
        for row in rows:
            if isinstance(row,dict) and isinstance(row.get("ticker"),str):
                by_ticker.setdefault(row["ticker"],[]).append(row)
        names=Counter(row.get("ticker") for row in ranked if isinstance(row,dict) and isinstance(row.get("ticker"),str))
        for rank,watch in enumerate(ranked[:12],1):
            try:
                ticker=watch["ticker"]
                if not isinstance(ticker,str) or not ticker or ticker in selected or names[ticker]!=1:continue
                matches=by_ticker.get(ticker,[])
                if len(matches)!=1:continue
                raw=matches[0]
                dedicated="daily_chart_evaluable" in raw
                if dedicated:
                    if (raw.get("daily_chart_evaluable") is not True
                        or raw.get("daily_chart_history_scope")!=watch.get("history_scope")
                        or raw.get("daily_chart_history_sessions")!=watch.get("history_sessions_available")
                        or raw.get("daily_chart_last_session")!=watch.get("last_session")):continue
                elif raw.get("evaluable") is not True or watch.get("history_scope")=="complete_160_219":
                    continue
                if (not daily_chart_history_valid(watch) or not daily_chart_geometry_valid(watch) or raw.get("daily_chart_setup")!=watch
                        or watch.get("verified_at")!=snap["generated_at"]
                        or watch.get("policy")!="daily_chart_review_v1"
                        or watch.get("source")!="yahoo:daily_ohlcv"
                        or watch.get("status")!="observed" or watch.get("research_only") is not True
                        or "probability" not in watch or watch["probability"] is not None
                        or watch.get("unbroken_recent_pivot") is not True
                        or (watch.get("same_session_pivot_evidence") or {}).get("state")=="pivot_touched_or_breached"
                        or (not dedicated and watch.get("last_session")!=raw.get("last_session"))
                        or watch.get("new_base_after_confirmed_breakout") is not None):continue
                session=date.fromisoformat(watch["last_session"])
                if not 0<(stamp.date()-session).days<=4:continue
                close,pivot,span=watch["close"],watch["pivot"],watch["base_sessions"]
                fields=("close","pivot","distance_pct","atr_ratio","realized_vol_ratio","volume_ratio","obv","cmf","ma150_slope10_pct","usd_turnover20")
                if not all(type(watch.get(k)) in (int,float) and math.isfinite(watch[k]) for k in fields):continue
                if (not 0<close<pivot or not 0<100*(pivot/close-1)<=8
                        or not 0<watch["distance_pct"]<=8
                        or span not in (80,100,120,150,180,220,240)
                        or watch["usd_turnover20"]<floors[watch["cap_group_index_units"]]
                        or not (watch["ma150_slope10_pct"]>0 and 0<watch["atr_ratio"]<=1.1 and 0<watch["realized_vol_ratio"]<=1.1
                                and min(watch["atr_ratio"],watch["realized_vol_ratio"])<=.8
                                and daily_chart_volume_valid(watch) and max(watch["obv"],watch["cmf"])>=.05
                                and min(watch["obv"],watch["cmf"])>=-.05)):continue
                if (not _verified_watch_base(watch)
                        or watch["watch_base_evidence"].get("initial_watch_lineage_policy")!="no_recent_closed_range_break_v1"
                        or watch["watch_base_evidence"].get("initial_watch_price_breakouts")!=[]):continue
                selected[ticker]={"ticker":ticker,"published_at":stamp.isoformat(),
                    "snapshot":path.name,"initial":watch,"publication_rank":rank,
                    "capture_type":"daily_chart_review_v1"}
            except (TypeError,ValueError,KeyError,AttributeError,OverflowError):continue
    frozen=list(selected.values())
    if len(frozen)>limit:
        offset=(as_of.toordinal()*limit)%len(frozen)
        frozen=frozen[offset:]+frozen[:offset]
    return frozen[:limit],len(selected)


def report_daily_chart_review(cases,total,prices, *, limit=DAILY_CHART_FORWARD_BUDGET):
    """Observed outcomes, not predictive confidence or trading returns."""
    observed=report(cases,total,prices,include_sessions=True)
    for h,summary in observed["horizons"].items():
        n=summary["matured"]
        summary["observed_confirmation_pct"]=round(100*summary["confirmed"]/n,2) if n else None
        # Durability is a separate, later-observed outcome: a confirmed
        # breakout that closes below the pivot in five sessions is not success.
        durable=failed=0
        for record in observed["records"]:
            event=record["outcomes"].get(h,{}).get("event",{})
            d=event.get("durability",{}).get("5",{})
            if event.get("horizon_matured") is True and event.get("status")=="confirmed" and d.get("status")=="observed":
                if d.get("held_pivot") is True:durable+=1
                elif d.get("held_pivot") is False:failed+=1
        summary.update(five_session_pivot_hold=durable,five_session_pivot_failure=failed,
                       five_session_durability_observed=durable+failed)
    def slices(modes, key):
        results={}
        for mode in modes:
            records=[r for r in observed["records"] if key(r["initial"])==mode]
            per_horizon={}
            for h in observed["horizons"]:
                events=[r["outcomes"].get(h,{}).get("event",{}) for r in records]
                matured=[e for e in events if e.get("horizon_matured") is True and e.get("status") in ("confirmed","not_confirmed")]
                confirmed=sum(e["status"]=="confirmed" for e in matured)
                excluded=sum(r.get("pre_pivot_reconstruction",{}).get("not_eligible_for_pre_pivot_outcomes") is True for r in records)
                per_horizon[h]={"matured":len(matured),"confirmed":confirmed,
                     "excluded_prior_breakout":excluded,"unknown_or_pending":len(records)-len(matured)-excluded}
            results[mode]={"selected":len(records),"horizons":per_horizon}
        return results
    volume_modes=slices(("total_volume_drying","seller_volume_contracting"),
        lambda a:"total_volume_drying" if a["volume_ratio"]<=.9 else "seller_volume_contracting")
    geometry_modes=slices(("legacy_unspecified","narrow_base","broad_heartbeat_base"),
        lambda a:a.get("geometry_mode","legacy_unspecified"))
    history_modes=slices(("legacy_unspecified","canonical_220_plus","complete_160_219"),
        lambda a:a.get("history_scope","legacy_unspecified"))
    return {**observed,"volume_mode_observed_outcomes":volume_modes,
            "geometry_mode_observed_outcomes":geometry_modes,"history_mode_observed_outcomes":history_modes,
            "schema":"vestra_daily_chart_review_forward_v1",
            "cohort_policy":"first_fresh_top12_feed_publication_per_ticker",
            "capture_not_ui_card_display":True,"max_cases_per_run":limit,
            "not_selected_due_to_budget":max(0,total-len(cases)),
            "overflow_policy":"deterministic_utc_day_round_robin",
            "horizons_describe_current_selected_slice_not_cumulative":True,
            "event_window_excludes_publication_date":True,
            "no_matched_control_or_calibrated_probability":True}
