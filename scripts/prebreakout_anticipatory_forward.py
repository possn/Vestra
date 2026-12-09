"""Frozen first-publication anticipatory base evaluation, no inferred outcomes."""
from datetime import datetime, date, timezone
from collections import Counter
import json
import math
from statistics import median
from prebreakout_forward_events import breakout_event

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

def evaluate(case,bars):
    out={**case,"anchor_status":"unverified","outcomes":{}}
    if not bars:return out
    a=case["initial"]
    try:
        dates=[date.fromisoformat(b["date"]) for b in bars]
        i=dates.index(date.fromisoformat(a["last_session"]))
        span=a["base_sessions"]
        if i+1<span or any(x>=y for x,y in zip(dates,dates[1:])):return out
        base=bars[i+1-span:i+1]
        pivot=max(b["high"] for b in base[:-20])
        if abs(pivot-a["pivot"])>0.00002 or abs(bars[i]["close"]-a["close"])>0.00002 or any(b["high"]>=min(pivot,a["pivot"]) for b in base[-20:]):return out
        out["anchor_status"]="reconciled"
        snapshot={"schema":"vestra_prebreakout_v1","generated_at":case["published_at"],"signals":[{"ticker":case["ticker"],"date":a["last_session"],"signalClose":a["close"],"resistance":a["pivot"],"signalPriceBasis":"yahoo_auto_adjusted_asof_publication"}]}
        cutoff=max(dates[i],datetime.fromisoformat(case["published_at"]).date())
        future=[b for b,d in zip(bars,dates) if d>cutoff]
        for h in HORIZONS:
            event=breakout_event(snapshot,case["ticker"],bars,h)
            result={"event":event,"return_pct":None,"mae_pct":None}
            if len(future)>=h+1 and event.get("horizon_matured") is True and event.get("status") in ("confirmed","not_confirmed"):
                entry=future[0]["close"]
                window=future[1:h+1]
                result["return_pct"]=100*(window[-1]["close"]/entry-1)
                result["mae_pct"]=100*min(0,min(b["low"]/entry-1 for b in window))
            out["outcomes"][str(h)]=result
    except (ValueError,TypeError,KeyError,ZeroDivisionError,OverflowError):
        out["anchor_status"]="unverified"
        out["outcomes"]={}
    return out

def report(cases,total,prices):
    records=[evaluate(c,prices.get(c["ticker"])) for c in cases]
    horizons={}
    for h in HORIZONS:
        rows=[r["outcomes"].get(str(h),{}) for r in records]
        events=[r["event"] for r in rows if r.get("event",{}).get("horizon_matured") is True and r["event"].get("status") in ("confirmed","not_confirmed")]
        leads=[e["observed_sessions"] for e in events if e["status"]=="confirmed"]
        returns=[r["return_pct"] for r in rows if r.get("return_pct") is not None]
        risks=[r["mae_pct"] for r in rows if r.get("mae_pct") is not None]
        horizons[str(h)]={"matured":len(events),"confirmed":len(leads),"not_confirmed":len(events)-len(leads),"unknown_or_pending":len(records)-len(events),"median_sessions_to_breakout":median(leads) if leads else None,"return_count":len(returns),"median_return_pct":median(returns) if returns else None,"median_mae_pct":median(risks) if risks else None}
    return {"schema":"vestra_anticipatory_forward_v1","research_only":True,"probability_calibrated":False,"exchange_calendar_verified":False,"control_group_available":False,"sensitivity_not_measured":True,"selected_count":len(cases),"eligible_unique_first_publications":total,"anchor_status_counts":dict(Counter(r["anchor_status"] for r in records)),"horizons":horizons,"records":records}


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


def select_published_geometry_watch(archive, limit=PUBLISHED_GEOMETRY_WATCH_LIMIT, *, as_of=None):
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
                    or shadow.get("policy")!="geometry_first_v1"):
                    continue
                anchor=("last_session","close","pivot","base_sessions")
                if any(watch.get(key)!=shadow.get(key) for key in anchor):continue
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
                selected[ticker]={"ticker":ticker,"published_at":stamp.isoformat(),
                    "snapshot":path.name,"initial":watch,
                    "capture_type":"usd_liquidity_gated_geometry_watch"}
            except (TypeError,ValueError,KeyError,AttributeError):continue
    frozen=list(selected.values())
    if len(frozen)>limit:
        # Keep fresh captures reachable instead of permanently filling the
        # download budget with the oldest tickers. A stable roster is covered
        # over successive UTC days; mutable or missed runs are not cumulative.
        day=as_of or datetime.fromisoformat(frozen[-1]["published_at"]).date()
        start=(day.toordinal()*limit)%len(frozen)
        frozen=frozen[start:]+frozen[:start]
    return frozen[:limit],len(frozen)


def report_published_geometry_watch(cases,total,prices, *, limit=PUBLISHED_GEOMETRY_WATCH_LIMIT):
    return {**report(cases,total,prices),
            "schema":"vestra_published_geometry_watch_forward_v1",
            "cohort_policy":"first_archived_usd_liquidity_gated_geometry_watch_per_ticker",
            "capture_not_ui_card_display":True,
            "max_cases_per_run":limit,
            "not_selected_due_to_budget":max(0,total-len(cases)),
            "overflow_policy":"deterministic_utc_day_round_robin",
            "horizons_describe_current_selected_slice_not_cumulative":True,
            "legacy_structural_comparison_is_separate":True,
            "not_a_trading_signal_or_predictive_validation":True}
