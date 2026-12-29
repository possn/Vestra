"""Conservative long-cycle screen, before presenting an initial pre-breakout.

This is observed context, not a probability or retrospective outcome. A
252-session cap followed by 60 consecutive closes above it (or 60 of an
80-session fully observed retest window, with final close above) and an entirely elevated
active base demonstrates a continuation. A verified 80-session reset below
that cap invalidates the old veto. An incomplete history cannot prove absence.
"""
from datetime import date
import hashlib
import json
import math

POLICY="heartbeat_prior_cycle_v2"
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
                  "prebase_search_sessions":CONTEXT,"follow_through_sessions":FOLLOW,"reset_sessions":RESET,
                  "follow_retest_window_sessions":RESET}
        resets=[]
        for i in range(first,min(start,len(bars)-FOLLOW)):
            window=bars[i-REFERENCE:i+FOLLOW+1]
            if not all(valid(b) for b in window):continue
            ref=bars[i-REFERENCE:i]
            pivot=max(b["high"] for b in ref)
            if not bars[i-1]["close"]<=pivot<bars[i]["close"]:continue
            strict=bars[i]["close"]>pivot*1.005 and all(b["close"]>pivot for b in bars[i+1:i+1+FOLLOW])
            n=FOLLOW if strict else RESET
            follow=bars[i+1:i+n+1]
            if len(follow)!=n or not all(valid(b) for b in follow):continue
            above=sum(b["close"]>pivot for b in follow)
            if (not strict and (above<FOLLOW or follow[-1]["close"]<=pivot
                    or max(b["close"] for b in bars[i:i+n+1])<=pivot*1.005)):continue
            streak=0;reset=None
            for b in bars[i+n+1:start]:
                streak=streak+1 if valid(b) and b["close"]<=pivot else 0
                if streak==RESET:
                    reset=b["date"];break
            record={"breakout_session":days[i],"adjusted_prior_cap":pivot,
                    "cap_session":next(b["date"] for b in ref if b["high"]==pivot),
                    "breakout_close":bars[i]["close"],"follow_through_end":days[i+n],
                    "follow_observed_sessions":n,"follow_above_sessions":above,
                    "retest_sessions":[b["date"] for b in follow if b["close"]<=pivot]}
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


def classify_geometry_cycle(bars,base_start,last_session):
    """Geometry-only guard for a completed rupture at/inside the selected base.

    Do not make a recent, unconfirmed trigger a historical continuation.
    The older-cycle check and its reset proof stay unchanged. A geometry
    spanning an already completed cycle and a later reset is not proof of
    a new base; its start must independently lie beyond that reset.
    """
    prior=classify(bars,base_start,last_session)
    if prior["state"] not in ("no_elevated_prior_breakout","reset_observed"):
        return prior
    try:
        days=[b["date"] for b in bars]
        start=days.index(base_start)
        uncertain=None
        for i in range(max(start,REFERENCE),len(bars)-FOLLOW):
            ref=bars[i-REFERENCE:i]
            if not all(valid(b) for b in ref) or not valid(bars[i]):continue
            cap=max(b["high"] for b in ref)
            if not bars[i-1]["close"]<=cap<bars[i]["close"]:continue
            strict=bars[i]["close"]>cap*1.005 and all(
                valid(b) and b["close"]>cap for b in bars[i+1:i+1+FOLLOW])
            n=FOLLOW if strict else RESET
            follow=bars[i+1:i+n+1]
            if len(follow)!=n or not all(valid(b) for b in follow):continue
            above=sum(b["close"]>cap for b in follow)
            if not strict and (above<FOLLOW or follow[-1]["close"]<=cap
                               or max(b["close"] for b in bars[i:i+n+1])<=cap*1.005):
                continue
            if not all(valid(b) for b in bars[i:]):continue
            record={"breakout_session":days[i],"adjusted_prior_cap":cap,
                    "cap_session":next(b["date"] for b in ref if b["high"]==cap),
                    "breakout_close":bars[i]["close"],"follow_through_end":days[i+n],
                    "follow_observed_sessions":n,"follow_above_sessions":above,
                    "retest_sessions":[b["date"] for b in follow if b["close"]<=cap],
                    "geometry_boundary_scope":"at_base_start" if i==start else "inside_base"}
            streak=0;reset=None
            for b in bars[i+n+1:]:
                streak=streak+1 if b["close"]<=cap else 0
                if streak==RESET:
                    reset=b["date"];break
            if reset is not None:
                uncertain={"state":"unknown","reason":"geometry_base_spans_completed_reset",
                           "prior_breakout":{**record,"reset_end_session":reset}}
                continue
            if bars[-1]["close"]>cap:
                return {**prior,"state":"continuation","prior_breakout":record}
            uncertain={"state":"unknown","reason":"geometry_prior_breakout_lost_reset_unconfirmed",
                       "prior_breakout":record}
        return {**prior,**uncertain} if uncertain else prior
    except (KeyError,ValueError,TypeError,IndexError):
        return {**prior,"state":"unknown","reason":"invalid_geometry_boundary_context"}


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
                and p["follow_retest_window_sessions"]==RESET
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


def classify_inner_cycle(bars,base_start,first_transition,last_session):
    """Check a completed structural rise *inside* the frozen pre-transition year.
    A reset before the base is insufficient if a second old cycle already
    occurred within it. Use the same 252-cap/60-follow/80-retest/reset windows.
    No forward bar after the measured transition can confirm an earlier event.
    """
    unknown={"policy":"heartbeat_inner_structural_cycle_v1","state":"unknown",
             "base_start_session":base_start,"first_transition_session":first_transition,"last_session":last_session}
    try:
        days=[b["date"] for b in bars]
        if days!=sorted(set(days)) or days[-1]!=last_session:return {**unknown,"reason":"invalid_sessions"}
        start=days.index(base_start);end=days.index(first_transition)
        if start<REFERENCE or end-start!=REFERENCE:return {**unknown,"reason":"incomplete_prior_cap_history"}
        resets=[];lost=[];pending=[]
        for i in range(start,end):
            ref=bars[i-REFERENCE:i]
            if not all(valid(b) for b in ref) or not valid(bars[i]):continue
            cap=max(b["high"] for b in ref)
            if not bars[i-1]["close"]<=cap<bars[i]["close"]:continue
            pretransition=bars[i:end]
            if not all(valid(b) for b in pretransition) or max(b["close"] for b in pretransition[:RESET+1])<=cap*1.005:continue
            strict=i+FOLLOW<end and bars[i]["close"]>cap*1.005 and all(b["close"]>cap for b in bars[i+1:i+FOLLOW+1])
            n=FOLLOW if strict else RESET
            w=bars[i+1:min(i+n+1,end)]
            above=sum(b["close"]>cap for b in w)
            confirmed=strict or (len(w)==RESET and above>=FOLLOW and w[-1]["close"]>cap)
            if not confirmed:
                streak=0;reset=None
                for item in pretransition[1:]:
                    streak=streak+1 if item["close"]<=cap else 0
                    if streak==RESET:reset=item["date"];break
                if reset:resets.append({"breakout_session":days[i],"adjusted_prior_cap":cap,"reset_end_session":reset})
                else:pending.append({"breakout_session":days[i],"adjusted_prior_cap":cap,
                                     "follow_observed_sessions":len(w),"follow_above_sessions":above})
                continue
            if not all(valid(b) for b in bars[i:]):continue
            rec={"breakout_session":days[i],"adjusted_prior_cap":cap,
                 "cap_session":next(b["date"] for b in ref if b["high"]==cap),
                 "breakout_close":bars[i]["close"],"follow_through_end":days[i+n],
                 "follow_observed_sessions":n,"follow_above_sessions":above,
                 "retest_sessions":[b["date"] for b in w if b["close"]<=cap]}
            streak=0;reset=None
            for b in bars[i+n+1:end]:
                streak=streak+1 if b["close"]<=cap else 0
                if streak==RESET:reset=b["date"];break
            if reset:resets.append({**rec,"reset_end_session":reset});continue
            if bars[-1]["close"]>cap:
                return {**unknown,"state":"prior_breakout_unreset","prior_breakout":rec,
                        "current_close":bars[-1]["close"],"no_independent_reset_before_transition":True}
            lost.append(rec)
        if lost:return {**unknown,"state":"prior_breakout_lost_reset_unconfirmed","prior_breakout":lost[-1]}
        if pending:return {**unknown,"state":"prior_breakout_confirmation_pending","prior_breakout":pending[-1]}
        if not all(valid(b) for b in bars[start-REFERENCE:]):
            return {**unknown,"reason":"incomplete_inner_context"}
        if resets:return {**unknown,"state":"reset_observed","reset_evidence":resets[-1]}
        return {**unknown,"state":"no_confirmed_inner_breakout"}
    except (KeyError,ValueError,TypeError,IndexError):
        return {**unknown,"reason":"invalid_inner_context"}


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
        transition=row.get("first_transition_session") or row["first_reclaim_session"]
        end=days.index(transition)
        inner=classify_inner_cycle(bars,row["base_start_session"],transition,row["last_session"])
        result["inner_cycle_context"]=inner
        result["initial_cycle_context_state"]=(
            "continuation" if result["state"]=="continuation" or inner["state"]=="prior_breakout_unreset" else
            "initial_context_observed" if result["state"] in ("reset_observed","no_elevated_prior_breakout")
                and inner["state"] in ("reset_observed","no_confirmed_inner_breakout") else "unknown")
        prior=bars[end-504:end] if end>=504 else []
        if len(prior)==504 and all(type(b.get("close")) in (int,float) and math.isfinite(b["close"]) and b["close"]>0 for b in prior):
            med=[statistics.median(b["close"] for b in prior[i:i+63]) for i in range(0,504,63)]
            result["prebase_504_median_span_pct"]=100*(max(med)/min(med)-1)
        return result
    except (KeyError,ValueError,TypeError,IndexError):
        return {**unknown,"reason":"invalid_long_history"}


STAGE_POLICY="heartbeat_early_cycle_stage_research_v1"

def observe_stage(bars,features,cutoff):
    import statistics
    if not bars or len(bars)<272:return {'status':'insufficient_history'}
    bars=bars[-320:];c=[b.get('close') for b in bars]
    if not all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in c):
        return {'status':'invalid_close_history'}
    recent=bars[-60:]
    if not all(valid({**b,"volume":1.0}) and type(b.get("volume")) in (int,float)
               and math.isfinite(b["volume"]) and b["volume"]>=0 for b in recent):
        return {'status':'invalid_recent_ohlcv'}
    if any(b["volume"]==0 for b in recent):
        return {'status':'zero_volume_recent_history'}
    days=[b['date'] for b in bars]
    try:
        if days!=sorted(set(days)) or not 0<(cutoff-date.fromisoformat(days[-1])).days<=4:
            return {'status':'stale_or_unclosed_history'}
    except (TypeError,ValueError):return {'status':'invalid_dates'}
    def ma(n,o=0):
        end=len(c)-o;return sum(c[end-n:end])/n
    def slope(n,o=0,lookback=5):return 100*(ma(n,o)/ma(n,o+lookback)-1)
    turn=next((o for o in range(19) if slope(50,o)>0 and slope(50,o+1)<=0 and all(slope(50,k)>0 for k in range(o+1))),None)
    reclaim=next((o for o in range(10) if c[-1-o]>ma(150,o) and c[-2-o]<=ma(150,o+1)),None)
    gap=100*(ma(150)/c[-1]-1)
    if c[-1]<=ma(150):
        stage='approach'
        if not 0<=gap<=5 or c[-1]<=ma(50):return {'status':'not_approaching'}
        if turn is None or turn>9:return {'status':'no_recent_true_ma50_turn'}
        if any(c[-1-o]>ma(150,o) for o in range(turn+1)):return {'status':'reclaim_lost_after_turn'}
        first_age=turn
    else:
        stage='synchronized_reclaim'
        if reclaim is None or any(c[-1-o]<=ma(150,o) for o in range(reclaim+1)):
            return {'status':'no_continuous_fresh_reclaim'}
        if turn is None or abs(turn-reclaim)>9:return {'status':'no_synchronized_true_turn'}
        first_age=max(turn,reclaim)
    if not(slope(150,0,10)>0 or slope(150,0,10)>slope(150,10,10)):
        return {'status':'ma150_not_improving'}
    end=len(c)-first_age-1;ref=bars[end-252:end]
    if len(ref)!=252:return {'status':'insufficient_prior_cap'}
    cc=max(b['close'] for b in ref)
    high_verified=all(valid(b) for b in ref)
    hc=max(b['high'] for b in ref) if high_verified else None
    if any(b['close']>=cc for b in bars[end:]) or (high_verified and any(b['high']>=hc for b in bars[end:])):
        return {'status':'prior_cap_touched'}
    keys=('atr14_to_prior46','realized_vol10_to_vol40','normalized_obv_change20','chaikin_money_flow20','volume9_to_prior40')
    f={k:features.get(k) for k in keys}
    if not all(type(v) in (int,float) and math.isfinite(v) for v in f.values()):return {'status':'contraction_accumulation_unmeasured'}
    a,rv,o,m,vr=(f[k] for k in keys)
    if not(0<a<=1.1 and 0<rv<=1.1 and min(a,rv)<=.8 and max(o,m)>=.05 and min(o,m)>=-.05):
        return {'status':'contraction_or_accumulation_missing'}
    med=[statistics.median(c[i:i+63]) for i in range(end-252,end,63)]
    return {'status':'observed_stage' if high_verified else 'close_only_stage_high_cap_unverified',
            'stage':stage,'policy':STAGE_POLICY,'research_only':True,'no_eligibility_effect':True,'probability_calibrated':False,
            'last_session':days[-1],'base_start_session':ref[0]['date'],'prior_cap_last_session':ref[-1]['date'],
            'first_transition_session':days[end],'first_ma50_turn_session':days[-1-turn],
            'ma50_turn_age_sessions':turn,'first_sma150_reclaim_session':days[-1-reclaim] if stage=='synchronized_reclaim' else None,
            'reclaim_age_sessions':reclaim if stage=='synchronized_reclaim' else None,
            'ma50_slope5_pct':slope(50),'ma50_slope_before_actual_turn':slope(50,turn+1),'ma150_slope10_pct':slope(150,0,10),
            'ma150_previous_slope10_pct':slope(150,10,10),'price':c[-1],'ma150':ma(150),'ma50':ma(50),'ma150_distance_pct':100*(c[-1]/ma(150)-1),
            'prior_close_cap':cc,'prior_high_cap':hc,'cap_gap_close_pct':100*(cc/c[-1]-1),
            'cap_gap_high_pct':100*(hc/c[-1]-1) if high_verified else None,
            'prebase_252_median_span_pct':100*(max(med)/min(med)-1),'quarterly_medians':med,
            'features':f,'anchor_sessions':len(bars[end-252:]),
            'anchor_sha256':ignition_anchor(bars[end-252:]) if high_verified else None}

# Distinct local-base research watch: not the canonical strict VCP signal.
LOCAL_BASE_POLICY="heartbeat_local_base_preparation_v1"

def local_base_evidence(bars,stage):
    if __package__:
        from .prebreakout_recovery_setup import heartbeat_turns
    else:
        from prebreakout_recovery_setup import heartbeat_turns
    import statistics
    try:
        dates=[b["date"] for b in bars]
        if dates!=sorted(set(dates)) or dates[-1]!=stage["last_session"]:return None
        end=dates.index(stage["first_transition_session"]);c=bars[-1]["close"]
        choices=[]
        for span in (80,100,120,150,180,220,240):
            if end<span:continue
            base=bars[end-span:end]
            if not all(valid(b) for b in base+bars[end:]):continue
            pivot=max(b["high"] for b in base);floor=min(b["low"] for b in base)
            if not 0<floor<pivot or pivot/floor-1>.35:continue
            contacts=[i for i,b in enumerate(base) if b["high"]>=.97*pivot]
            if len(contacts)<2 or contacts[-1]-contacts[0]<15:continue
            dip=min(b["low"] for b in base[contacts[0]:contacts[-1]+1])
            turns=heartbeat_turns(base,.045)
            if dip>.93*pivot or turns<3:continue
            if any(b["high"]>=pivot for b in bars[end:]):continue
            gap=100*(pivot/c-1);position=(c-floor)/(pivot-floor)
            if not 0<gap<=12 or position<.70:continue
            quart=[statistics.median(b["close"] for b in base[i*span//4:(i+1)*span//4]) for i in range(4)]
            choices.append({"policy":LOCAL_BASE_POLICY,"span":span,"start_session":base[0]["date"],
                "cap_session":next(b["date"] for b in base if b["high"]==pivot),
                "pretransition_end":base[-1]["date"],"first_transition_session":stage["first_transition_session"],
                "last_session":stage["last_session"],"pivot":pivot,"floor":floor,"close":c,
                "width_pct":100*(pivot/floor-1),"gap_pct":gap,"position":position,
                "contacts":len(contacts),"first_contact_offset":contacts[0],"last_contact_offset":contacts[-1],
                "between_contact_min_low_ratio":dip/pivot,"turns":turns,
                "quarterly_medians":quart,"median_span_pct":100*(max(quart)/min(quart)-1),
                "stage_anchor_sha256":stage["anchor_sha256"],"local_anchor_sha256":ignition_anchor(bars[end-span:]),
                "local_anchor_sessions":len(bars[end-span:]),"cap_intact_since_transition":True})
        return choices[-1] if choices else None
    except (ValueError,TypeError,KeyError,IndexError,ZeroDivisionError):return None


def bme_local_session_integrity(bars,quote,cutoff):
    """Official BME 2026–27 equity core-session calendar, for MCE/EUR only.
    https://www.bolsasymercados.es/es/sala-de-comunicacion/notas-de-prensa/2025/calendario-de-2026-en-los-mercados-financieros-espanoles.html
    https://www.bolsasymercados.es/es/sala-de-comunicacion/notas-de-prensa/2026/calendario-de-2027-en-los-mercados-financieros-espanoles.html
    Dec24 and Dec31 are completed half sessions, not holidays.
    No claim for other venues or unverified future calendars."""
    from datetime import timedelta
    if quote.get("exchangeName")!="MCE" or quote.get("currency")!="EUR" or quote.get("instrumentType")!="EQUITY":
        return "calendar_not_verified"
    first=date(2026,1,1);end=date(2028,1,1)
    if not first<cutoff<=end:return "calendar_not_verified"
    holidays={date(2026,1,1),date(2026,4,3),date(2026,4,6),date(2026,5,1),date(2026,12,25),
              date(2027,1,1),date(2027,3,26),date(2027,3,29)}
    try:
        dates=[date.fromisoformat(b["date"]) for b in bars[-320:]]
        if not dates or dates[-1]<first:return "known_bme_sessions_incomplete"
        start=max(first,dates[0])
        expected=[start+timedelta(days=i) for i in range((cutoff-start).days)
                  if (start+timedelta(days=i)).weekday()<5 and start+timedelta(days=i) not in holidays]
        return "known_bme_sessions_complete" if expected and [d for d in dates if d>=first]==expected else "known_bme_sessions_incomplete"
    except (ValueError,TypeError,KeyError):return "known_bme_sessions_incomplete"


def local_base_watch_valid(row):
    """Fail closed on independent research evidence. This is a technical watch,
    never a calibrated entry or a substitute for the canonical strict signal."""
    import re
    try:
        s=row["stage_evidence"];l=row["local_base_evidence"];c=row["long_context"];id=row["canonical_identity"];q=row["provider_quote"]
        i=row["same_session_pivot_evidence"];span=l["span"]
        finite=lambda *v:all(type(x) in (float,int) and math.isfinite(x) for x in v)
        hash_ok=lambda x: isinstance(x,str) and re.fullmatch(r"[a-f0-9]{64}",x) is not None
        f=s["features"];atr,rv,obv,cmf=(f[k] for k in ("atr14_to_prior46","realized_vol10_to_vol40","normalized_obv_change20","chaikin_money_flow20"))
        if not (row["policy"]==LOCAL_BASE_POLICY and row["research_only"] is True and row["no_eligibility_effect"] is True
                and row["probability_calibrated"] is False and row["basis"] in ("frozen_original","independent_long_response")
                and s["policy"]==STAGE_POLICY and s["status"]=="observed_stage"
                and s["stage"] in ("approach","synchronized_reclaim") and s["research_only"] is True
                and s["last_session"]==row["last_session"]==l["last_session"]
                and l["policy"]==LOCAL_BASE_POLICY and span in (80,100,120,150,180,220,240)
                and l["cap_intact_since_transition"] is True and l["stage_anchor_sha256"]==s["anchor_sha256"]
                and hash_ok(s["anchor_sha256"]) and hash_ok(l["local_anchor_sha256"]) and c["anchor_sha256"]==s["anchor_sha256"]
                and c["anchor_verified"] is True and c["initial_cycle_context_state"]=="initial_context_observed"
                and c["policy"]==POLICY and c["state"] in ("no_elevated_prior_breakout","reset_observed")
                and c["inner_cycle_context"]["state"] in ("no_confirmed_inner_breakout","reset_observed")
                and c["inner_cycle_context"]["base_start_session"]==s["base_start_session"]
                and c["inner_cycle_context"]["first_transition_session"]==s["first_transition_session"]
                and c["inner_cycle_context"]["last_session"]==s["last_session"]
                and c["base_start_session"]==s["base_start_session"] and c["last_session"]==s["last_session"]
                and hash_ok(c["context_sha256"]) and type(c["context_sessions"]) is int
                and c["context_sessions"]>=REFERENCE+CONTEXT+s["anchor_sessions"]
                and c["lookback_sessions"]==REFERENCE and c["prebase_search_sessions"]==CONTEXT
                and c["follow_through_sessions"]==FOLLOW and c["follow_retest_window_sessions"]==RESET and c["reset_sessions"]==RESET
                and l["first_transition_session"]==s["first_transition_session"] and l["pretransition_end"]<l["first_transition_session"]
                and l["start_session"]<=l["cap_session"]<=l["pretransition_end"]
                and s["base_start_session"]<=l["start_session"]<s["first_transition_session"]<=s["last_session"]
                and s["prior_high_cap"]>=l["pivot"]>s["price"]>0
                and type(s["ma50_turn_age_sessions"]) is int and 0<=s["ma50_turn_age_sessions"]<=18
                and s["first_ma50_turn_session"]<=s["last_session"]
                and ((s["stage"]=="approach" and -5<=s["ma150_distance_pct"]<0 and s["reclaim_age_sessions"] is None
                      and s["ma50_turn_age_sessions"]<=9 and s["first_transition_session"]==s["first_ma50_turn_session"])
                     or (s["stage"]=="synchronized_reclaim" and s["ma150_distance_pct"]>0
                         and type(s["reclaim_age_sessions"]) is int and 0<=s["reclaim_age_sessions"]<=9
                         and abs(s["ma50_turn_age_sessions"]-s["reclaim_age_sessions"])<=9
                         and s["first_transition_session"]==min(s["first_ma50_turn_session"],s["first_sma150_reclaim_session"])))
                and l["local_anchor_sessions"]>=span+1 and l["local_anchor_sessions"]<=span+19
                and finite(l["pivot"],l["floor"],l["close"],l["width_pct"],l["gap_pct"],l["position"],l["median_span_pct"],l["between_contact_min_low_ratio"],
                    s["ma50_slope5_pct"],s["ma50_slope_before_actual_turn"],s["ma150_slope10_pct"],s["ma150_previous_slope10_pct"],atr,rv,obv,cmf,row["usd_turnover20"])
                and l["floor"]<l["close"]<l["pivot"] and l["floor"]>0 and l["close"]==s["price"]
                and 0<l["gap_pct"]<=12 and 0<l["width_pct"]<=35 and .70<=l["position"]<1 and 0<l["between_contact_min_low_ratio"]<=.93
                and abs(l["gap_pct"]-100*(l["pivot"]/l["close"]-1))<1e-6 and abs(l["width_pct"]-100*(l["pivot"]/l["floor"]-1))<1e-6
                and abs(l["position"]-(l["close"]-l["floor"])/(l["pivot"]-l["floor"]))<1e-6
                and type(l["contacts"]) is int and l["contacts"]>=2 and type(l["turns"]) is int and l["turns"]>=3
                and type(l["first_contact_offset"]) is int and type(l["last_contact_offset"]) is int
                and 0<=l["first_contact_offset"]<=l["last_contact_offset"]<span and l["last_contact_offset"]-l["first_contact_offset"]>=15
                and l["contacts"]<=l["last_contact_offset"]-l["first_contact_offset"]+1
                and isinstance(l["quarterly_medians"],list) and len(l["quarterly_medians"])==4
                and finite(*l["quarterly_medians"]) and min(l["quarterly_medians"])>0
                and abs(l["median_span_pct"]-100*(max(l["quarterly_medians"])/min(l["quarterly_medians"])-1))<1e-6
                and finite(s["ma150"],s["ma50"],s["ma150_distance_pct"]) and s["ma150"]>0 and s["ma50"]>0
                and abs(s["ma150_distance_pct"]-100*(s["price"]/s["ma150"]-1))<1e-6
                and s["ma50_slope5_pct"]>0>=s["ma50_slope_before_actual_turn"]
                and (s["ma150_slope10_pct"]>0 or s["ma150_slope10_pct"]>s["ma150_previous_slope10_pct"])
                and 0<atr<=1.1 and 0<rv<=1.1 and min(atr,rv)<=.8 and max(obv,cmf)>=.05 and min(obv,cmf)>=-.05
                and q["symbol"]==id["ticker"]==row["ticker"] and q["currency"]==id["currency"] and q["instrumentType"]==id["quote_type"]=="EQUITY"
                and isinstance(id["name"],str) and bool(id["name"]) and bool(q["exchangeName"])
                and ((row["session_integrity"]=="known_us_sessions_complete" and q["currency"]=="USD" and q["exchangeName"] in ("NYQ","ASE","PCX","NMS","NGM","NCM"))
                     or (row["session_integrity"]=="known_bme_sessions_complete" and q["currency"]=="EUR" and q["exchangeName"]=="MCE"))
                and row["cap_group_index_units"] in ("small_caps","mid_large_caps")
                and row["usd_turnover20"]>=(1e6 if row["cap_group_index_units"]=="small_caps" else 5e6)
                and i["session"]==row["verified_at"][:10] and i["state"] in ("observed_below_pivot","unverified")):
            return False
        if i["state"]=="observed_below_pivot" and not (finite(i["adjusted_high"],i["adjusted_close"]) and 0<i["adjusted_close"]<=i["adjusted_high"]<l["pivot"]):return False
        # Older immutable captures did not contain raw-field digests.
        # When present, the additional diagnostic must bind both original anchors.
        if "local_preparation_raw_basis" in row:
            if __package__:
                from .same_response_ohlcv import valid_local_preparation_basis
            else:
                from same_response_ohlcv import valid_local_preparation_basis
            if not valid_local_preparation_basis(row["local_preparation_raw_basis"],s,l):return False
        return True
    except (KeyError,TypeError,ValueError,IndexError,ZeroDivisionError):return False
