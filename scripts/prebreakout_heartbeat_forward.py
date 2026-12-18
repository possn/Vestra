"""Frozen Heartbeat observational cohorts; never a calibrated probability."""
from datetime import datetime, date, timezone
from pathlib import Path
import json
import math
from statistics import median
from prebreakout_forward_events import breakout_event, has_unexplained_calendar_gap

BASELINE="2026-11-28-slot3.json"
HORIZONS=(5,10,20,60)

def width_stratum(width):
    return "<=30" if width<=30 else "30-50" if width<=50 else "50-70" if width<=70 else ">70"

def select(archive:Path):
    """First published observation per ticker, deliberately conservative until
    a stable base identity exists. Rolling repeats are not independent trials."""
    selected={}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        if path.name<BASELINE:
            continue
        try:
            data=json.loads(path.read_text(encoding="utf-8"))
            stamp=datetime.fromisoformat(data["generated_at"]).astimezone(timezone.utc)
            if data["schema"]!="vestra_prebreakout_v1" or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json":
                continue
            rankings=data["recovery_setup_rankings"]
            if rankings["probability_calibrated"] is not False:
                continue
        except (OSError,KeyError,TypeError,ValueError):
            continue
        for group in ("small_caps","mid_large_caps"):
            for row in rankings.get(group,[]):
                try:
                    ticker=row["ticker"]
                    observed=date.fromisoformat(row["last_session"])
                    verified=datetime.fromisoformat(row["verified_at"])
                    if (not isinstance(ticker,str) or not ticker or ticker in selected
                        or row["breakout_already_observed"] is not False
                        or row["probability"] is not None or row["score_kind"]!="heuristic_not_calibrated"
                        or observed>stamp.date() or not 0<row["close"]<row["resistance"]
                        or not 0<row["base_width_pct"]<=100 or not 0<=row["setup_score"]<=100
                        or not 0<row["base_reference_sessions"]<=240
                        or not 0<=(stamp-verified).total_seconds()<=36*3600):
                        continue
                    selected[ticker]={"ticker":ticker,"group":group,"published_at":stamp.isoformat(),
                        "snapshot":path.name,"width_stratum":width_stratum(row["base_width_pct"]),
                        "initial":row}
                except (KeyError,TypeError,ValueError,OverflowError):
                    continue
    return list(selected.values())


def select_demand_pairs(archive:Path):
    """Match fresh, intact captures against the same-slot non-expansion controls."""
    from prebreakout_recovery_setup import HEARTBEAT_DEMAND_POLICY, HEARTBEAT_SLOT_CAPTURE_POLICY

    pairs=[]
    used=set()
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            data=json.loads(path.read_text(encoding="utf-8"))
            stamp=datetime.fromisoformat(data["generated_at"])
            if stamp.tzinfo is None:
                continue
            stamp=stamp.astimezone(timezone.utc)
            if (data["schema"]!="vestra_prebreakout_v1" or data["scan_slot_utc"]!=stamp.hour//6
                    or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json"):
                continue
            rankings=data["recovery_setup_rankings"]
            if rankings["probability_calibrated"] is not False:
                continue
            # Legacy slots remain immutable. A versioned capture, even empty,
            # is authoritative; never substitute from the display ranking.
            if "heartbeat_same_slot_capture" in data:
                capture = data["heartbeat_same_slot_capture"]
                if (not isinstance(capture, dict)
                        or capture.get("policy") != HEARTBEAT_SLOT_CAPTURE_POLICY
                        or capture.get("captured_at") != data["generated_at"]
                        or capture.get("probability_calibrated") is not False):
                    continue
                rankings = capture.get("by_cap_group")
                if not isinstance(rankings, dict) or not all(
                        isinstance(rankings.get(group), list) for group in ("small_caps", "mid_large_caps")):
                    continue
        except (OSError,ValueError,TypeError,KeyError):
            continue
        for group in ("small_caps","mid_large_caps"):
            cases={}
            duplicates=set()
            for row in rankings.get(group,[]):
                try:
                    ticker=row["ticker"]
                    proof=row["pre_pivot_demand"]
                    observed=date.fromisoformat(row["last_session"])
                    if (not isinstance(ticker,str) or not ticker or ticker in used
                            or row["verified_at"]!=data["generated_at"] or observed>=stamp.date()
                            or row["breakout_already_observed"] is not False or row["probability"] is not None
                            or proof["policy"]!=HEARTBEAT_DEMAND_POLICY):
                        continue
                    close,pivot,width,usd=[row[k] for k in ("close","resistance","base_width_pct","usd_turnover20")]
                    if (not all(type(v) in (int,float) and math.isfinite(v) for v in (close,pivot,width,usd))
                            or not 0<close<pivot or not 0<width<=100
                            or not 80<=row["base_reference_sessions"]<=240
                            or usd<(1_000_000 if group=="small_caps" else 5_000_000)):
                        continue
                    distance=100*(pivot/close-1)
                    if distance>8:
                        continue
                    treatment=(proof["stage"]=="watch_before_breakout" and proof.get("probability") is None
                               and proof.get("verified_recent_range_break_count")==0
                               and proof.get("last_session")==row["last_session"]
                               and proof.get("adjusted_close")==close and proof.get("adjusted_pivot")==pivot)
                    if not treatment and not (proof["stage"]=="recovery_only" and proof.get("reason")=="demand_not_expanding"):
                        continue
                    if ticker in cases:
                        duplicates.add(ticker)
                    cases[ticker]={"ticker":ticker,"group":group,"published_at":stamp.isoformat(),
                        "snapshot":path.name,"initial":row,"demand_expands":treatment,
                        "distance_pct":distance}
                except (KeyError,ValueError,TypeError,OverflowError):
                    continue
            for ticker in sorted(set(cases)-duplicates):
                a=cases[ticker]
                if not a["demand_expands"] or ticker in used:
                    continue
                peers=[c for t,c in cases.items() if t not in used and t not in duplicates and
                       not c["demand_expands"] and c["initial"]["last_session"]==a["initial"]["last_session"] and
                       abs(c["distance_pct"]-a["distance_pct"])<=2 and
                       abs(c["initial"]["base_width_pct"]-a["initial"]["base_width_pct"])<=15]
                if not peers:
                    continue
                b=min(peers,key=lambda c:(abs(c["distance_pct"]-a["distance_pct"]),
                    abs(c["initial"]["base_width_pct"]-a["initial"]["base_width_pct"]),c["ticker"]))
                pairs.append((a,b))
                used.update((ticker,b["ticker"]))
    return pairs


def report_demand_pairs(pairs, prices):
    """Describe paired outcomes, never extrapolate a probability from the sample."""
    evaluated=[(evaluate(a,prices.get(a["ticker"])),evaluate(b,prices.get(b["ticker"])))
               for a,b in pairs]
    out={}
    for h in HORIZONS:
        events=[(a["outcomes"][str(h)].get("breakout",{}), b["outcomes"][str(h)].get("breakout",{}))
                for a,b in evaluated]
        mature=[(a,b) for a,b in events if all(e.get("horizon_matured") is True
                and e.get("status") in ("confirmed","not_confirmed") for e in (a,b))]
        out[str(h)]={"paired_mature":len(mature),"pending_or_unverified":len(pairs)-len(mature),
            "demand_confirmed":sum(a["status"]=="confirmed" for a,_ in mature),
            "control_confirmed":sum(b["status"]=="confirmed" for _,b in mature)}
    return {"policy":"fresh_same_slot_heartbeat_expansion_pairs_v1","recorded_pairs":len(pairs),
        "probability_calibrated":False,"exchange_calendar_verified":False,
        "reuse_existing_heartbeat_downloads_only":True,"horizons":out,
        "members":[{"snapshot":a["snapshot"],"demand":a["ticker"],"control":b["ticker"],
                    "last_session":a["initial"]["last_session"]} for a,b in pairs]}


def evaluate(case,bars):
    """Reconcile the actual frozen Heartbeat base, not the classical VCP pivot.
    Observed asset sessions are not exchange-calendar verified."""
    out={**case,"anchor_status":"missing_ohlcv","outcomes":{str(h):{"status":"unknown"} for h in HORIZONS}}
    if not bars:
        return out
    row=case["initial"]
    try:
        days=[date.fromisoformat(b["date"]) for b in bars]
        if any(a>=b for a,b in zip(days,days[1:])):
            raise ValueError("unordered bars")
        i=days.index(date.fromisoformat(row["last_session"]))
        span=row["base_reference_sessions"]
        if i+1<span+20:
            out["anchor_status"]="missing_frozen_base_history"
            return out
        base=bars[i+1-span-20:i+1-20]
        observed_close=float(bars[i]["close"])
        observed_resistance=max(float(b["high"]) for b in base)
        recent_high=max(float(b["high"]) for b in bars[i+1-20:i+1])
        close_delta=observed_close-row["close"]
        resistance_delta=observed_resistance-row["resistance"]
        if not all(math.isfinite(v) and v>0 for v in (observed_close, observed_resistance, recent_high, row["close"], row["resistance"])):
            raise ValueError("invalid anchor prices")
        # Permit only sub-ppm resistance differences with an identical close.
        # Never infer a corporate-action adjustment or move the frozen pivot.
        resistance_tolerance=0.00002
        if close_delta==0:
            resistance_tolerance=max(resistance_tolerance, min(0.0002, row["resistance"]*0.00000025))
        failures=[]
        if abs(close_delta)>0.00002:
            failures.append("close_mismatch")
        if abs(resistance_delta)>resistance_tolerance:
            failures.append("resistance_mismatch")
        if recent_high>=min(row["resistance"], observed_resistance):
            failures.append("prior_resistance_touch")
        out["anchor_evidence"]={
            "observed_close":observed_close,
            "observed_resistance":observed_resistance,
            "recent_high":recent_high,
            "close_delta":close_delta,
            "resistance_delta":resistance_delta,
            "resistance_tolerance":resistance_tolerance,
            "resistance_precision_exception":0.00002<abs(resistance_delta)<=resistance_tolerance,
            "failure_reasons":failures,
            "adjustment_factor_inferred":False,
        }
        if failures:
            out["anchor_status"]="price_basis_or_resistance_conflict"
            return out
        out["anchor_status"]="reconciled"
        cutoff=max(days[i],datetime.fromisoformat(case["published_at"]).date())
        future=[b for b,d in zip(bars,days) if d>cutoff]
        signal={"ticker":case["ticker"],"date":row["last_session"],"signalClose":row["close"],
            "signalPriceBasis":"yahoo_auto_adjusted_asof_publication","resistance":row["resistance"]}
        snapshot={"schema":"vestra_prebreakout_v1","generated_at":case["published_at"],"signals":[signal]}
        # Keep the legacy field nullable for readers. Neither currency identity
        # nor an exact benchmark calendar is established by a Heartbeat ranking.
        for h in HORIZONS:
            event=breakout_event(snapshot,case["ticker"],bars,h)
            result={"status":"pending","breakout":event,"return_pct":None,"mfe_pct":None,
                "mae_pct":None,"drawdown_pct":None,"spy_relative_local_currency_pct":None,
                "false_breakout_5_sessions":None}
            durability=event.get("durability",{}).get("5",{})
            if durability.get("status")=="observed":
                result["false_breakout_5_sessions"]=not durability["held_pivot"]
            if (len(future)>=h+1 and event.get("horizon_matured") is True
                    and event["status"] in ("confirmed","not_confirmed")):
                if has_unexplained_calendar_gap([date.fromisoformat(b["date"]) for b in future[:h+1]]):
                    result["status"]="unverifiable"
                    out["outcomes"][str(h)]=result
                    continue
                entry=future[0]; window=future[1:h+1]; p=float(entry["close"])
                values=[float(b[k]) for b in window for k in ("close","high","low")]
                if not all(math.isfinite(v) and v>0 for v in values+[p]):
                    raise ValueError("invalid forward prices")
                peak=p; dd=0
                for b in window:
                    close=float(b["close"]);peak=max(peak,close);dd=min(dd,close/peak-1)
                ret=float(window[-1]["close"])/p-1
                result.update(status="observed_sessions_unverified_calendar",entry_session=entry["date"],
                    exit_session=window[-1]["date"],return_pct=round(100*ret,4),
                    mfe_pct=round(100*(max(float(b["high"]) for b in window)/p-1),4),
                    mae_pct=round(100*(min(float(b["low"]) for b in window)/p-1),4),
                    drawdown_pct=round(100*dd,4))
            elif event["status"] not in ("pending","confirmed","not_confirmed"):
                result["status"]="unverifiable"
            out["outcomes"][str(h)]=result
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):
        out["anchor_status"]="invalid_or_missing_history"
        out["outcomes"]={str(h):{"status":"unknown"} for h in HORIZONS}
    return out

def score_strata(records):
    """Fixed descriptive bins; never fit score weights to these observations."""
    groups=("all","small_caps","mid_large_caps")
    bands=("<60","60-70","70-80",">=80","unknown")
    def band(record):
        score=record.get("initial",{}).get("setup_score")
        if type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=100:
            return "unknown"
        return "<60" if score<60 else "60-70" if score<70 else "70-80" if score<80 else ">=80"
    output={}
    for group in groups:
        rows=[r for r in records if group=="all" or r.get("group")==group]
        output[group]={}
        for b in bands:
            cohort=[r for r in rows if band(r)==b]
            reconciled=[r for r in cohort if r.get("anchor_status")=="reconciled"]
            summary={"published":len(cohort),"reconciled":len(reconciled),
                     "unresolved":len(cohort)-len(reconciled),"horizons":{}}
            for h in HORIZONS:
                outcomes=[r.get("outcomes",{}).get(str(h),{}) for r in reconciled]
                events=[o.get("breakout",{}) for o in outcomes]
                mature=[e for e in events if e.get("horizon_matured") is True
                        and e.get("status") in ("confirmed","not_confirmed")]
                confirmed=sum(e["status"]=="confirmed" for e in mature)
                observed=[o for o in outcomes if o.get("status")=="observed_sessions_unverified_calendar"]
                def med(key):
                    values=[o[key] for o in observed if type(o.get(key)) in (int,float) and math.isfinite(o[key])]
                    return median(values) if values else None
                durability=[o["false_breakout_5_sessions"] for o in observed
                            if o.get("breakout",{}).get("horizon_matured") is True
                            and o.get("breakout",{}).get("status")=="confirmed"
                            and type(o.get("false_breakout_5_sessions")) is bool]
                summary["horizons"][str(h)]={
                    "mature_event_count":len(mature),"confirmed_breakouts":confirmed,
                    "not_confirmed":len(mature)-confirmed,
                    "unresolved_or_immature_events":len(cohort)-len(mature),
                    "observed_breakout_fraction":confirmed/len(mature) if mature else None,
                    "return_observed":len(observed),"median_return_pct":med("return_pct"),
                    "median_drawdown_pct":med("drawdown_pct"),
                    "durability_observed":len(durability),"false_breakouts":sum(durability)}
            output[group][b]=summary
    return {"policy":"fixed_score_strata_v1","groups":output,
        "descriptive_only":True,"probability_calibrated":False,
        "exchange_calendar_verified":False,"no_control_group_or_independent_validation":True}

COMPONENT_WEIGHTS={"heartbeat":20,"ma150_recovery":25,"resistance_proximity":15,
    "prior_decline":10,"compression":10,"volume_drying":5,"accumulation":10,"relative_strength":5}

def component_ablation(records):
    """Fixed leave-one-component-out rank experiments, not production scores.

    Use the archived rounded components and require their original weight
    coverage to reconcile. Compare baseline and ablated ranks on exactly the
    same eligible records per component. No fitted weights or probabilities.
    """
    from statistics import mean, pstdev
    def valid(v):
        return type(v) in (int,float) and math.isfinite(v) and 0<=v<=100
    def ranks(values):
        order=sorted(range(len(values)),key=lambda i:values[i])
        result=[0.0]*len(values)
        i=0
        while i<len(order):
            j=i+1
            while j<len(order) and values[order[j]]==values[order[i]]:j+=1
            for k in range(i,j):result[order[k]]=(i+j-1)/2+1
            i=j
        return result
    def auc(scores, labels):
        positives=sum(labels); negatives=len(labels)-positives
        if not positives or not negatives:return None
        r=ranks(scores)
        return (sum(x for x,y in zip(r,labels) if y)-positives*(positives+1)/2)/(positives*negatives)
    groups={}
    for group in ("all","small_caps","mid_large_caps"):
        rows=[r for r in records if group=="all" or r.get("group")==group]
        result={}
        for key,weight in COMPONENT_WEIGHTS.items():
            raw=[r.get("initial",{}).get("components",{}).get(key) for r in rows]
            measured=[v for v in raw if valid(v)]
            paired=[]
            for row in rows:
                initial=row.get("initial",{})
                components=initial.get("components",{})
                if not isinstance(components,dict) or not valid(components.get(key)):continue
                if any(k not in COMPONENT_WEIGHTS or not valid(v) for k,v in components.items()):continue
                coverage=sum(COMPONENT_WEIGHTS[k] for k in components)
                baseline=initial.get("setup_score")
                if coverage<85 or coverage!=initial.get("evidence_weight_pct") or not valid(baseline):continue
                reconstructed=sum(COMPONENT_WEIGHTS[k]*v for k,v in components.items())/coverage
                if abs(reconstructed-baseline)>.101:continue
                alternative=sum(COMPONENT_WEIGHTS[k]*v for k,v in components.items() if k!=key)/(coverage-weight)
                paired.append((row,baseline,alternative))
            base_ranks=ranks([p[1] for p in paired])
            alt_ranks=ranks([p[2] for p in paired])
            out={"published":len(rows),"measured":len(measured),"missing_or_invalid":len(rows)-len(measured),
                 "at_ceiling":sum(v==100 for v in measured),"at_floor":sum(v==0 for v in measured),
                 "mean":mean(measured) if measured else None,
                 "population_sd":pstdev(measured) if measured else None,
                 "paired_rank_count":len(paired),
                 "mean_absolute_rank_change":mean(abs(a-b) for a,b in zip(base_ranks,alt_ranks)) if paired else None,
                 "horizons":{}}
            for h in HORIZONS:
                events=[]
                for row,b,a in paired:
                    if row.get("anchor_status")!="reconciled":continue
                    event=row.get("outcomes",{}).get(str(h),{}).get("breakout",{})
                    if event.get("horizon_matured") is True and event.get("status") in ("confirmed","not_confirmed"):
                        events.append((b,a,event["status"]=="confirmed"))
                labels=[e[2] for e in events]
                baseline_auc=auc([e[0] for e in events],labels)
                alternative_auc=auc([e[1] for e in events],labels)
                out["horizons"][str(h)]={"paired_mature_events":len(events),"confirmed":sum(labels),
                    "not_confirmed":len(labels)-sum(labels),"baseline_auc":baseline_auc,
                    "ablated_auc":alternative_auc,
                    "auc_delta":alternative_auc-baseline_auc if baseline_auc is not None and alternative_auc is not None else None}
            result[key]=out
        groups[group]=result
    return {"policy":"fixed_leave_one_component_out_v1","groups":groups,
        "research_only":True,"rounded_archived_components":True,"probability_calibrated":False,
        "no_independent_validation_or_control_group":True,"exchange_calendar_verified":False}

def report(cases,prices):
    records=[evaluate(c,prices.get(c["ticker"])) for c in cases]
    widths={k:sum(c["width_stratum"]==k for c in cases) for k in ("<=30","30-50","50-70",">70")}
    return {"baseline":BASELINE,"cohort_policy":"first_publication_per_ticker_no_repeat_until_base_identity",
        "probability_calibrated":False,"exchange_calendar_verified":False,
        "benchmark_note":"Heartbeat comparisons are withheld: the original observations do not prove comparable quote currency and matched benchmark sessions. Historical vintages may contain legacy endpoint-only figures, not verified relative returns.",
        "benchmark_policy":"withheld_without_frozen_currency_identity_and_complete_session_alignment",
        "cohort_count":len(cases),"width_counts":widths,"records":records,
        "score_strata":score_strata(records),
        "component_ablation":component_ablation(records),
        "observed_by_horizon":{str(h):sum(r["outcomes"][str(h)]["status"]=="observed_sessions_unverified_calendar" for r in records) for h in HORIZONS}}
