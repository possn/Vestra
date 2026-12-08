"""Experimental accumulation cohort; no production signal or probability."""
from datetime import date, timedelta
import math
from collections import Counter
from research.prebreakout.smallcap_watch_forward import _outcome, _finite_positive, HORIZONS

POLICY="accumulation_v2"
def _num(v):
    return type(v) in (int,float) and math.isfinite(v)

def candidate_rejection(row, now, *, experimental_max_distance=None, experimental_atr_limit=.8):
    """First exclusion, preserving the v2 selection policy."""
    if row.get("status")!="evaluable_ohlcv":
        return "ohlcv_not_evaluable"
    if row.get("verified_prebreakout_setup"):
        return "already_classic_setup"
    e=row.get("technical_evidence_shadow") or {}
    g=row.get("technical_prebreakout_lineage") or {}
    a=row.get("technical_base_anchor") or {}
    turnover=row.get("average_dollar_volume_20_usd")
    if row.get("currency")!="USD" or not _num(turnover):
        return "liquidity_or_currency_unknown"
    if turnover<1_000_000:
        return "liquidity_below_floor"
    try:
        age=(now.date()-date.fromisoformat(row["last_session"])).days
    except (KeyError,ValueError,TypeError):
        return "session_unknown"
    if not 0<age<=7:
        return "session_not_fresh_closed"
    if a.get("session")!=row["last_session"]:
        return "base_anchor_missing_or_mismatched"
    if type(g.get("prior_confirmed_breakouts_in_base")) is not int:
        return "in_base_lineage_unknown"
    if g["prior_confirmed_breakouts_in_base"]!=0:
        return "prior_breakout_in_base"
    if g.get("unbroken_prebreakout_position") is not True and experimental_max_distance is None:
        # Explain the composite legacy flag without changing eligibility.
        close,pivot,high=(a.get(k) for k in ("adjusted_close","adjusted_pivot_high","observed_last_high"))
        if not all(_num(v) for v in (close,pivot,high)) or not 0<close<=high or pivot<=0:
            return "pivot_evidence_missing_or_invalid"
        if close>=pivot:
            return "close_at_or_above_pivot"
        if high>=pivot:
            return "intraday_pivot_touched"
        if 100*(pivot/close-1)>8:
            return "below_pivot_but_too_distant"
        return "unbroken_position_not_established"
    impulse=g.get("prebase_impulse_pct")
    if (g.get("prebase_volume_lineage_complete") is not True
            or type(g.get("prior_confirmed_breakouts_before_base")) is not int
            or not _num(impulse)):
        return "prebase_lineage_unknown"
    if g["prior_confirmed_breakouts_before_base"]!=0:
        return "prior_breakout_before_base"
    if impulse>=25:
        return "prebase_impulse"
    atr=e.get("atr14_to_prior46")
    obv=e.get("normalized_obv_change20")
    cmf=e.get("chaikin_money_flow20")
    rs=e.get("relative_return_20_vs_spy_pct")
    dist=g.get("distance_to_pivot_pct")
    close=a.get("adjusted_close")
    pivot=a.get("adjusted_pivot_high")
    high=a.get("observed_last_high")
    for name,value in (("atr",atr),("obv",obv),("cmf",cmf),("relative_strength",rs),
                       ("distance",dist),("close",close),("pivot",pivot),("high",high)):
        if not _num(value):
            return name+"_unknown"
    if not 0<atr<experimental_atr_limit:
        return "atr_compression"
    if not 0<obv<=1:
        return "obv_accumulation"
    if not 0<cmf<=1:
        return "cmf_accumulation"
    if not rs>0:
        return "relative_strength"
    if not 0<dist<=(8 if experimental_max_distance is None else experimental_max_distance):
        return "pivot_distance"
    if not (0<close<pivot and close<=high<pivot):
        return "pivot_already_touched_or_invalid"
    if not abs(100*(pivot/close-1)-dist)<.002:
        return "pivot_distance_inconsistent"
    return None

def candidate(row, now):
    return candidate_rejection(row, now) is None

def experimental_distance_band(row, now, *, atr_limit=.8):
    """Paired research comparison: change distance alone; no live eligibility."""
    reason=candidate_rejection(row,now,experimental_atr_limit=atr_limit)
    if reason is None:
        return "near_0_8"
    if reason!="below_pivot_but_too_distant":
        return None
    a=row.get("technical_base_anchor") or {}
    g=row.get("technical_prebreakout_lineage") or {}
    close,pivot,high=(a.get(k) for k in ("adjusted_close","adjusted_pivot_high","observed_last_high"))
    if not all(_num(v) for v in (close,pivot,high)) or not 0<close<=high<pivot:
        return None
    dist=100*(pivot/close-1)
    reported=g.get("distance_to_pivot_pct")
    if not _num(reported) or abs(reported-dist)>=.002 or not 8<dist<=25:
        return None
    if candidate_rejection(row,now,experimental_max_distance=25,experimental_atr_limit=atr_limit) is not None:
        return None
    return "early_8_15" if dist<=15 else "emerging_15_25"

def atr_comparator_band(row, now):
    """Research comparator: same other gates, ATR ratio in [1, 2)."""
    return (experimental_distance_band(row, now, atr_limit=2.0)
            if experimental_distance_band(row, now, atr_limit=1.0) is None else None)

def reconcile_distance_episodes(previous, fresh_rows, fresh_histories, spy_history, now, *, incremental_atr=False, atr_comparator=False):
    """Separate prospective cohort; first observed band remains immutable."""
    policy="accumulation_atr_incremental_v1" if incremental_atr else "accumulation_distance_bands_v1"
    archive_key="incremental_atr_episodes" if incremental_atr else "distance_band_episodes"
    if atr_comparator:
        policy="accumulation_atr_comparator_v1"
        archive_key="atr_comparator_episodes"
    cutoff=(now-timedelta(days=150)).date().isoformat()
    bands=("near_0_8","early_8_15","emerging_15_25")
    prior=previous.get(archive_key,[]) if isinstance(previous,dict) else []
    episodes={}
    for e in prior if isinstance(prior,list) else []:
        if (isinstance(e,dict) and e.get("policy")==policy and e.get("anchor_band") in bands
                and isinstance(e.get("episode_id"),str) and isinstance(e.get("ticker"),str)
                and isinstance(e.get("anchor_session"),str)
                and cutoff<=e["anchor_session"]<now.date().isoformat()
                and _finite_positive(e.get("anchor_close"))
                and _finite_positive(e.get("anchor_spy_close")) and isinstance(e.get("outcomes"),dict)):
            episodes[e["episode_id"]]={**e,"outcomes":dict(e["outcomes"])}
    dispositions=Counter()
    for row in fresh_rows:
        band=atr_comparator_band(row,now) if atr_comparator else experimental_distance_band(row,now,atr_limit=1.0 if incremental_atr else .8)
        if band is None or (incremental_atr and experimental_distance_band(row,now) is not None): continue
        ticker,day=row["ticker"],row["last_session"]
        history=fresh_histories.get(ticker)
        if not history or history[-1][0]!=day:
            dispositions["fresh_history_missing"]+=1
            continue
        close,spy=history[-1][1],spy_history.get(day)
        a=row["technical_base_anchor"]
        if not _finite_positive(close) or not _finite_positive(spy) or abs(close/a["adjusted_close"]-1)>.001:
            dispositions["anchor_or_benchmark_invalid"]+=1
            continue
        if any(e["ticker"]==ticker and e["anchor_session"]>=(now-timedelta(days=95)).date().isoformat() for e in episodes.values()):
            dispositions["existing_episode"]+=1
            continue
        key=f"{policy}:{ticker}:{day}"
        episodes[key]={"episode_id":key,"policy":policy,"ticker":ticker,
            "anchor_atr_limit":2.0 if atr_comparator else (1.0 if incremental_atr else .8),
            "anchor_band":band,"anchor_session":day,"captured_at":now.isoformat(),
            "anchor_close":close,"anchor_spy_close":spy,"anchor_pivot":a["adjusted_pivot_high"],
            "anchor_lineage":dict(row["technical_prebreakout_lineage"]),
            "anchor_technical_evidence":dict(row["technical_evidence_shadow"]),
            "outcomes":{},"research_only_not_signal":True}
        dispositions["new_episode"]+=1
    for e in episodes.values():
        for h in HORIZONS:
            if str(h) not in e["outcomes"]:
                result=_outcome(e,fresh_histories.get(e["ticker"]),spy_history,h,now)
                if result is not None: e["outcomes"][str(h)]=result
    ordered=sorted(episodes.values(),key=lambda e:(e["anchor_session"],e["ticker"]))[-400:]
    by_band={}
    for band in bands:
        cohort=[e for e in ordered if e["anchor_band"]==band]
        by_band[band]={"episodes":len(cohort),"horizons":{}}
        for h in HORIZONS:
            observed=[e["outcomes"][str(h)] for e in cohort if str(h) in e["outcomes"]]
            values=[r.get("excess_return_pct_points") for r in observed]
            drawdowns=[r["max_drawdown_pct"] for r in observed if _num(r.get("max_drawdown_pct"))]
            values=[v for v in values if _num(v)]
            from statistics import median
            by_band[band]["horizons"][str(h)]={"observed":len(values),
                "median_excess_return_pct_points":median(values) if values else None,
                "median_max_drawdown_pct":median(drawdowns) if drawdowns else None,
                "positive_excess_count":sum(v>0 for v in values)}
    return ordered,{"policy":policy,"by_band":by_band,"anchor_dispositions":dict(dispositions),
        "research_only_not_signal":True,"no_predictive_validation":True,
        "no_control_group_or_executable_entry_or_calendar_verification":True}

def reconcile_accumulation(previous,current,fresh_histories,spy_history,now):
    prior=previous.get("accumulation_episodes",[]) if isinstance(previous,dict) else []
    if not isinstance(prior,list): prior=[]
    cutoff=(now-timedelta(days=150)).date().isoformat()
    episodes={}
    for row in prior:
        if (isinstance(row,dict) and row.get("policy")==POLICY
                and isinstance(row.get("episode_id"),str)
                and isinstance(row.get("anchor_session"),str)
                and cutoff<=row["anchor_session"]<now.date().isoformat()
                and _finite_positive(row.get("anchor_close"))
                and _finite_positive(row.get("anchor_spy_close"))
                and isinstance(row.get("outcomes"),dict)):
            episodes[row["episode_id"]]={**row,"outcomes":dict(row["outcomes"])}
    matched=[]
    first_rejections=Counter()
    anchor_dispositions=Counter()
    fresh_rows=current.get("observations",[])
    distance_bands=Counter({"near_0_8":0,"early_8_15":0,"emerging_15_25":0})
    distance_examples={k:[] for k in distance_bands}
    atr_comparison={str(limit):Counter({k:0 for k in distance_bands}) for limit in (.8,1.0)}
    extended_rejections=Counter()
    incremental_examples=[]
    for row in fresh_rows:
        for limit in (.8,1.0):
            shadow=experimental_distance_band(row,now,atr_limit=limit)
            if shadow is not None:
                atr_comparison[str(limit)][shadow]+=1
        if experimental_distance_band(row,now,atr_limit=1.0) is not None and experimental_distance_band(row,now) is None:
            if len(incremental_examples)<20:
                incremental_examples.append({"ticker":row["ticker"],"last_session":row["last_session"],
                    "band":experimental_distance_band(row,now,atr_limit=1.0),
                    "atr_ratio":row["technical_evidence_shadow"]["atr14_to_prior46"],
                    "distance_pct":row["technical_prebreakout_lineage"]["distance_to_pivot_pct"]})
        reason=candidate_rejection(row,now)
        if reason=="below_pivot_but_too_distant":
            extended=candidate_rejection(row,now,experimental_max_distance=25)
            extended_rejections[extended or "passed"]+=1
        band=experimental_distance_band(row,now)
        if band is not None:
            distance_bands[band]+=1
            if len(distance_examples[band])<20:
                distance_examples[band].append(row["ticker"])
        reason=candidate_rejection(row,now)
        if reason is not None:
            first_rejections[reason]+=1
            continue
        first_rejections["passed"]+=1
        ticker=row["ticker"]
        day=row["last_session"]
        matched.append(ticker)
        history=fresh_histories.get(ticker)
        if not history or history[-1][0]!=day:
            anchor_dispositions["fresh_history_missing"]+=1
            continue
        close=history[-1][1]
        spy=spy_history.get(day)
        a=row["technical_base_anchor"]
        if not _finite_positive(close) or not _finite_positive(spy) or abs(close/a["adjusted_close"]-1)>.001:
            anchor_dispositions["anchor_or_benchmark_invalid"]+=1
            continue
        if any(e["ticker"]==ticker and e["anchor_session"]>=(now-timedelta(days=95)).date().isoformat() for e in episodes.values()):
            anchor_dispositions["existing_episode"]+=1
            continue
        anchor_dispositions["new_episode"]+=1
        key=f"{POLICY}:{ticker}:{day}"
        episodes[key]={"episode_id":key,"policy":POLICY,"ticker":ticker,
            "anchor_session":day,"captured_at":now.isoformat(),
            "anchor_close":close,"anchor_spy_close":spy,
            "anchor_pivot":a["adjusted_pivot_high"],
            "anchor_lineage":row["technical_prebreakout_lineage"],
            "anchor_technical_evidence":row["technical_evidence_shadow"],
            "outcomes":{},"research_only_not_signal":True}
    for e in episodes.values():
        history=fresh_histories.get(e["ticker"])
        for h in HORIZONS:
            if str(h) not in e["outcomes"]:
                result=_outcome(e,history,spy_history,h,now)
                if result is not None:
                    e["outcomes"][str(h)]=result
    ordered=sorted(episodes.values(),key=lambda e:(e["anchor_session"],e["ticker"]))[-400:]
    band_episodes,band_audit=reconcile_distance_episodes(previous,fresh_rows,fresh_histories,spy_history,now)
    atr_episodes,atr_audit=reconcile_distance_episodes(previous,fresh_rows,fresh_histories,spy_history,now,incremental_atr=True)
    comparator_episodes,comparator_audit=reconcile_distance_episodes(
        previous,fresh_rows,fresh_histories,spy_history,now,atr_comparator=True)
    return {"atr_comparator_episodes":comparator_episodes,
            "accumulation_episodes":ordered,"distance_band_episodes":band_episodes,
            "incremental_atr_episodes":atr_episodes,
            "accumulation_audit":{"policy":POLICY,"matched_tickers":sorted(set(matched)),
            "fresh_rows_evaluated":len(fresh_rows),
            "distance_band_experiment":{"counts":dict(distance_bands),"example_tickers":distance_examples,
                "fresh_rows":len(fresh_rows),"distance_only_hypothesis":True,"prospective":band_audit,
                "paired_atr_experiment":{"counts_by_limit":{k:dict(v) for k,v in atr_comparison.items()},
                    "same_fresh_rows":len(fresh_rows),"strict_less_than":True,"research_only_not_signal":True,
                    "incremental_examples":incremental_examples,"incremental_prospective":atr_audit,
                    "noncontracting_comparator":comparator_audit,
                    "comparator_atr_interval":"[1,2)",
                    "not_matched_or_causal":True},
                "extended_distance_first_rejections":dict(extended_rejections),
                "research_only_not_signal":True,"no_forward_validation":True},
            "first_rejection_counts":dict(sorted(first_rejections.items())),
            "anchor_disposition_counts":dict(sorted(anchor_dispositions.items())),
            "funnel_scope":"fresh_observations_only_first_exclusion_not_independent_gate_rates",
            "episodes":len(ordered),"matured_by_horizon":{str(h):sum(str(h) in e["outcomes"] for e in ordered) for h in HORIZONS},
            "research_only_not_signal":True,"no_predictive_validation":True,
            "not_pit_corporate_action_verified":True,
            "not_executable_entry_or_calendar_verified":True,
            "prebase_lineage_required":True}}
