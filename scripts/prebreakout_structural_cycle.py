"""Conservative long-cycle screen, before presenting an initial pre-breakout.

This is observed context, not a probability or retrospective outcome. A
252-session cap followed by 60 closes above it and an entirely elevated
active base demonstrates a continuation. A verified 80-session reset below
that cap invalidates the old veto. An incomplete history cannot prove absence.
"""
from datetime import date
import hashlib
import json
import math

POLICY="heartbeat_prior_cycle_v1"
REFERENCE=252
CONTEXT=504
FOLLOW=60
RESET=80


def valid(bar):
    try:
        return (date.fromisoformat(bar["date"]).isoformat()==bar["date"] and
                all(type(bar[k]) in (int,float) and math.isfinite(bar[k]) for k in ("close","high","low","volume")) and
                0<bar["low"]<=bar["close"]<=bar["high"] and bar["volume"]>0)
    except (KeyError,TypeError,ValueError):return False


def classify(bars,base_start,last_session):
    """Use only dated closes available by the observation (no future labels)."""
    unknown={"policy":POLICY,"state":"unknown","last_session":last_session,"base_start_session":base_start}
    try:
        days=[b["date"] for b in bars]
        if days!=sorted(set(days)) or not days or days[-1]!=last_session:
            return {**unknown,"reason":"unmatched_or_unordered_sessions"}
        start=days.index(base_start)
        if start>=len(bars)-1 or len(bars)-start<80:
            return {**unknown,"reason":"incomplete_active_base"}
        first=max(REFERENCE,start-CONTEXT)
        begin=max(0,first-REFERENCE)
        active=bars[start:]
        if not all(valid(b) for b in active):
            return {**unknown,"reason":"invalid_active_base"}
        floor=min(b["low"] for b in active)
        proof_hash=hashlib.sha256(json.dumps([[b.get(k) for k in ("date","close","high","low","volume")] for b in bars[begin:]],separators=(",",":"),allow_nan=False).encode()).hexdigest()
        evidence={**unknown,"context_first_session":days[begin],"context_sessions":len(bars)-begin,
                  "active_base_floor":floor,"context_sha256":proof_hash,"lookback_sessions":REFERENCE,
                  "prebase_search_sessions":CONTEXT,"follow_through_sessions":FOLLOW,"reset_sessions":RESET}
        resets=[]
        for i in range(first,min(start,len(bars)-FOLLOW)):
            window=bars[i-REFERENCE:i+FOLLOW+1]
            if not all(valid(b) for b in window):continue
            ref=bars[i-REFERENCE:i]
            pivot=max(b["high"] for b in ref)
            if not (bars[i-1]["close"]<=pivot and bars[i]["close"]>pivot*1.005 ):continue
            if not all(b["close"]>pivot for b in bars[i+1:i+1+FOLLOW]):continue
            streak=0;reset=None
            for b in bars[i+FOLLOW+1:start]:
                streak=streak+1 if valid(b) and b["close"]<=pivot else 0
                if streak==RESET:
                    reset=b["date"];break
            record={"breakout_session":days[i],"adjusted_prior_cap":pivot,
                    "cap_session":next(b["date"] for b in ref if b["high"]==pivot),
                    "breakout_close":bars[i]["close"],"follow_through_end":days[i+FOLLOW]}
            if reset is not None:
                resets.append({**record,"reset_end_session":reset});continue
            if floor<=pivot:continue
            # A positive old event survives unrelated older provider defects,
            # but missing sessions between the event and now cannot prove no reset.
            if not all(valid(b) for b in bars[i:]):continue
            return {**evidence,"state":"continuation","prior_breakout":record}
        if start<REFERENCE+CONTEXT or not all(valid(b) for b in bars[begin:]):
            return {**evidence,"reason":"incomplete_prior_cycle_history"}
        return {**evidence,"state":"reset_observed" if resets else "no_elevated_prior_breakout",
                **({"reset_evidence":resets[-1]} if resets else {})}
    except (KeyError,ValueError,TypeError,OverflowError,IndexError):
        return {**unknown,"reason":"invalid_context"}


def verified_initial_context(row):
    """Check bound positive context; unknown and continuation are never initial."""
    import re
    p=row.get("structural_cycle_context") or {}
    proof=row.get("watch_base_evidence") or {}
    try:
        return (p["policy"]==POLICY and p["state"] in ("no_elevated_prior_breakout","reset_observed")
                and p["anchor_verified"] is True and p["anchor_sha256"]==proof["closed_bar_sha256"]
                and p["base_start_session"]==proof["base_start_session"] and p["last_session"]==row["last_session"]
                and p["ticker"]==row["ticker"] and p["provider_currency"]==row["canonical_identity"]["currency"]
                and bool(p["provider_exchange"]) and p["provider_instrument_type"]=="EQUITY"
                and p["lookback_sessions"]==REFERENCE and p["prebase_search_sessions"]==CONTEXT
                and p["follow_through_sessions"]==FOLLOW and p["reset_sessions"]==RESET
                and type(p["context_sessions"]) is int and p["context_sessions"]>=REFERENCE+CONTEXT+row["base_sessions"]
                and re.fullmatch(r"[a-f0-9]{64}",p["context_sha256"]) is not None
                and "prior_breakout" not in p and
                (p["state"]!="reset_observed" or p["reset_evidence"]["reset_end_session"]<p["base_start_session"]))
    except (KeyError,ValueError,TypeError,AttributeError):return False

# Distinct measured first-ignition research, not a relaxation of the active-base gate.
IGNITION_POLICY="heartbeat_first_synchronized_reclaim_research_v1"


def ignition_anchor(bars):
    """Freeze the actual same-response daily inputs, including raw OHLCV shape."""
    return hashlib.sha256(json.dumps([[b[k] for k in ("date","close","high","low","volume")]
        for b in bars],separators=(",",":"),allow_nan=False).encode()).hexdigest()


def measure_ignition(bars, features, cutoff):
    """Census every evaluated chart; retain a dated prior-year cap BEFORE reclaim.

    Median spans are descriptive, not fitted rejection thresholds. The prior
    close cap and high cap are distinct. No current/future bar enters either.
    """
    import statistics
    if not bars or len(bars)<272:
        return {"status":"insufficient_long_history"}
    bars=bars[-320:]
    # Distinguish older high/low defects from a complete close history.
    # This still cannot establish a high-based pivot or endorse a company.
    if not all(type(b.get("close")) in (int,float) and math.isfinite(b["close"]) and b["close"]>0 for b in bars) or not all(valid(b) for b in bars[-60:]):
        return {"status":"invalid_ohlcv"}
    days=[b["date"] for b in bars]
    if days!=sorted(set(days)) or not 0<(cutoff-date.fromisoformat(days[-1])).days<=4:
        return {"status":"stale_or_unclosed_history"}
    c=[b["close"] for b in bars]
    def ma(span,o=0):
        end=len(c)-o
        return sum(c[end-span:end])/span
    def slope(span,o,lookback):
        return 100*(ma(span,o)/ma(span,o+lookback)-1)
    ages=[o for o in range(10) if c[-1-o]>ma(150,o) and c[-2-o]<=ma(150,o+1)]
    if not ages or any(c[-1-o]<=ma(150,o) for o in range(ages[0]+1)):
        return {"status":"no_continuous_fresh_reclaim"}
    age=ages[0]
    end=len(c)-age-1
    ref=bars[end-REFERENCE:end]
    if len(ref)!=REFERENCE:
        return {"status":"insufficient_long_history"}
    cc=max(b["close"] for b in ref)
    high_verified=all(valid(b) for b in ref)
    hc=max(b["high"] for b in ref) if high_verified else None
    medians=[statistics.median(c[i:i+63]) for i in range(end-REFERENCE,end,63)]
    s50,p50=slope(50,0,5),slope(50,1,5)
    s150,p150=slope(150,0,10),slope(150,10,10)
    keys=("atr14_to_prior46","realized_vol10_to_vol40","normalized_obv_change20",
          "chaikin_money_flow20","volume9_to_prior40")
    metrics={k:features.get(k) for k in keys}
    measured=all(type(v) in (int,float) and math.isfinite(v) for v in metrics.values())
    if not measured:
        metrics={k:v if type(v) in (int,float) and math.isfinite(v) else None for k,v in metrics.items()}
    atr,rv,obv,cmf,vr=(metrics[k] for k in keys)
    compression=measured and 0<atr<=1.1 and 0<rv<=1.1 and min(atr,rv)<=.8
    accumulation=measured and max(obv,cmf)>=.05 and min(obv,cmf)>=-.05
    close_intact=all(b["close"]<cc for b in bars[end:])
    high_intact=all(b["high"]<hc for b in bars[end:]) if high_verified else None
    if not (s50>0 and p50<=0):
        status="ma50_not_first_turn"
    elif not (s150>0 or s150>p150):
        status="ma150_not_improving"
    elif not close_intact or high_intact is False:
        status="prior_cap_touched"
    elif not measured:
        status="contraction_accumulation_unmeasured"
    elif not compression or not accumulation:
        status="contraction_or_accumulation_missing"
    else:
        status="synchronized_transition_measured" if high_verified else "close_only_transition_high_cap_unverified"
    return {"status":status,"policy":IGNITION_POLICY,"research_only":True,
            "probability_calibrated":False,"no_eligibility_effect":True,
            "last_session":days[-1],"first_reclaim_session":days[end],"age_sessions":age,
            "base_start_session":ref[0]["date"],"prior_cap_last_session":ref[-1]["date"],
            "prior_close_cap":cc,"prior_close_cap_session":next(b["date"] for b in ref if b["close"]==cc),
            "prior_high_cap":hc,"prior_high_cap_session":next(b["date"] for b in ref if b["high"]==hc) if high_verified else None,
            "close":c[-1],"close_cap_gap_pct":100*(cc/c[-1]-1),
            "high_cap_gap_pct":100*(hc/c[-1]-1) if high_verified else None,"ma150_distance_pct":100*(c[-1]/ma(150)-1),
            "ma50_slope5_pct":s50,"ma50_previous_day_slope5_pct":p50,
            "ma150_slope10_pct":s150,"ma150_prior_slope10_pct":p150,
            "prebase_252_median_span_pct":100*(max(medians)/min(medians)-1),
            "quarterly_medians":medians,"compression":compression,"accumulation":accumulation,
            "close_cap_intact_since_reclaim":close_intact,"high_cap_intact_since_reclaim":high_intact,
            "cap_intact_since_reclaim":close_intact and high_intact is True,"feature_inputs":metrics,
            "anchor_sessions":len(bars[end-REFERENCE:]),
            "anchor_sha256":ignition_anchor(bars[end-REFERENCE:]) if high_verified else None}


def ignition_long_context(bars,row):
    """Only independent long context with the identical frozen current input.
    Close-cap and high-cap evidence are never substituted for each other.
    """
    import statistics
    unknown={"state":"unknown","anchor_verified":False}
    try:
        days=[b["date"] for b in bars]
        if days!=sorted(set(days)) or days[-1]!=row["last_session"]:
            return {**unknown,"reason":"long_history_session_mismatch"}
        start=days.index(row["base_start_session"])
        anchor=bars[start:]
        if len(anchor)!=row["anchor_sessions"] or ignition_anchor(anchor)!=row["anchor_sha256"]:
            return {**unknown,"reason":"frozen_ignition_anchor_mismatch"}
        result=classify(bars,row["base_start_session"],row["last_session"])
        result["anchor_verified"]=True
        result["anchor_sha256"]=row["anchor_sha256"]
        end=days.index(row["first_reclaim_session"])
        prior=bars[end-504:end] if end>=504 else []
        if len(prior)==504 and all(type(b.get("close")) in (int,float) and math.isfinite(b["close"]) and b["close"]>0 for b in prior):
            med=[statistics.median(b["close"] for b in prior[i:i+63]) for i in range(0,504,63)]
            result["prebase_504_median_span_pct"]=100*(max(med)/min(med)-1)
        return result
    except (KeyError,ValueError,TypeError,IndexError):
        return {**unknown,"reason":"invalid_long_history"}
