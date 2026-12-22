"""Early recovery setup ranking, not a calibrated breakout probability."""
import math
from statistics import median
from datetime import date, timedelta

HEARTBEAT_DEMAND_POLICY = "heartbeat_pre_pivot_demand_v2"
HEARTBEAT_SLOT_CAPTURE_POLICY = "fresh_heartbeat_before_display_cap_v1"
HEARTBEAT_CAP_GROUPS = ("small_caps", "mid_large_caps")

# Scope only the closure verified for these US cash equity venues. Neither
# issuer domicile nor a USD quote establishes where the observed series trades.
US_CASH_CLOSURE = date(2026, 12, 25)
US_CASH_CALENDAR = {
    "NYQ": "https://www.nyse.com/trade/hours-calendars",
    "ASE": "https://www.nyse.com/trade/hours-calendars",
    "PCX": "https://www.nyse.com/trade/hours-calendars",
    "NMS": "https://www.nasdaqtrader.com/TraderNews.aspx?id=ETA2026-79",
    "NGM": "https://www.nasdaqtrader.com/TraderNews.aspx?id=ETA2026-79",
    "NCM": "https://www.nasdaqtrader.com/TraderNews.aspx?id=ETA2026-79",
}


def previous_weekday(cutoff):
    latest = cutoff - timedelta(days=1)
    while latest.weekday() >= 5:
        latest -= timedelta(days=1)
    return latest


def heartbeat_us_closure_due(cutoff):
    return previous_weekday(cutoff) == US_CASH_CLOSURE


def heartbeat_us_session_evidence(ticker, currency, chart, directory, now):
    """Match the exact provider listing against a current official directory."""
    if (not heartbeat_us_closure_due(now.date()) or directory is None
            or currency != "USD" or not isinstance(chart, dict)
            or chart.get("symbol") != ticker or chart.get("currency") != "USD"
            or chart.get("instrumentType") != "EQUITY"):
        return None
    exchange = chart.get("exchangeName")
    if not isinstance(exchange, str) or exchange not in US_CASH_CALENDAR:
        return None
    if __package__:
        from .prebreakout_listing_class import verified_directory_common_stock_declaration
    else:
        from prebreakout_listing_class import verified_directory_common_stock_declaration
    listing = directory.lookup(ticker)
    if not verified_directory_common_stock_declaration(listing, ticker, exchange, now):
        return None
    return {"ticker": ticker, "exchange": exchange, "calendar_url": US_CASH_CALENDAR[exchange],
            "scheduled_closure": US_CASH_CLOSURE.isoformat(),
            "expected_completed_session": previous_weekday(US_CASH_CLOSURE).isoformat(),
            "listing_directory_sha256": listing["source_sha256"],
            "listing_directory_created_at": listing["source_created_at"]}


def freeze_heartbeat_slot(rankings, stamp):
    """Freeze same-slot comparison arms and all adjudication counts, not a ranking."""
    by_group = {}
    counts = {}
    for group in HEARTBEAT_CAP_GROUPS:
        arms = []
        outcomes = {}
        for row in rankings.get(group, ()):
            if row.get("verified_at") != stamp:
                continue
            proof = row.get("pre_pivot_demand") or {}
            if proof.get("policy") != HEARTBEAT_DEMAND_POLICY:
                continue
            kind = proof.get("stage")
            outcome = kind if kind == "watch_before_breakout" else proof.get("reason", "unclassified")
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
            if kind == "watch_before_breakout" or (
                    kind == "recovery_only" and outcome == "demand_not_expanding"):
                arms.append(row)
        by_group[group] = sorted(arms, key=lambda row: row["ticker"])
        counts[group] = dict(sorted(outcomes.items()))
    return {"policy": HEARTBEAT_SLOT_CAPTURE_POLICY, "captured_at": stamp,
            "probability_calibrated": False, "adjudication_counts": counts, "by_cap_group": by_group}

def heartbeat_turns(base, threshold):
    direction=0; extreme=base[0]["close"]; turns=0
    for b in base[1:]:
        x=b["close"]
        if direction>=0:
            extreme=max(extreme,x)
            if x<=extreme*(1-threshold):
                turns+=1; direction=-1; extreme=x
        else:
            extreme=min(extreme,x)
            if x>=extreme*(1+threshold):
                turns+=1; direction=1; extreme=x
    return turns


def verified_pre_pivot_demand(bars, setup, closed_range_breakouts, *, cutoff=None, session_evidence=None,
                              latest_trigger=False):
    """Check the selected base and approach on the same completed OHLCV history."""
    span = setup.get("base_reference_sessions")
    if type(span) is not int or span not in (80, 100, 120, 150, 180, 200, 220, 240) or len(bars) < span + 60:
        return pre_pivot_demand(bars, setup, None, cutoff=cutoff)
    # Exact selected base is [-span-20:-20]; the first 40 bars here are
    # references only, not part of the selected base.
    observed = bars[-span-60:]
    try:
        lineage = [{**bar, "day": date.fromisoformat(bar["date"])} for bar in observed]
        if (any(a["day"] >= b["day"] for a, b in zip(lineage, lineage[1:]))
                or setup["last_session"] != lineage[-1]["day"].isoformat()
                or setup["resistance"] != max(b["high"] for b in lineage[40:-20])
                or not all(type(b[k]) in (int, float) and math.isfinite(b[k]) and b[k] > 0
                           for b in lineage for k in ("close", "high"))
                or any(b["close"] > b["high"] for b in lineage)):
            return pre_pivot_demand(bars, setup, None, cutoff=cutoff)
    except (KeyError, TypeError, ValueError):
        return pre_pivot_demand(bars, setup, None, cutoff=cutoff)
    return pre_pivot_demand(bars, setup, closed_range_breakouts(lineage, 40, len(lineage)-int(latest_trigger)),
                            cutoff=cutoff, session_evidence=session_evidence,latest_trigger=latest_trigger)

def pre_pivot_demand(bars, setup, range_breaks, *, cutoff=None, session_evidence=None, latest_trigger=False):
    """Classify a verified recovery, not a forecast or a VCP signal.

    Direction comes from completed closes, not order-flow data. Comparing
    medians across windows prevents one exceptional day creating the badge.
    """
    def reject(reason):
        return {"stage": "recovery_only", "policy": HEARTBEAT_DEMAND_POLICY, "reason": reason}

    if not isinstance(range_breaks, list) or len(bars) < 80:
        return reject("unverified_price_lineage")
    if range_breaks:
        return reject("prior_closed_range_break")
    verified_calendar = None
    if cutoff is not None:
        latest = previous_weekday(cutoff)
        if latest == US_CASH_CLOSURE and isinstance(session_evidence, dict):
            exchange = session_evidence.get("exchange")
            preceding = previous_weekday(latest)
            if (isinstance(exchange, str) and exchange in US_CASH_CALENDAR
                    and session_evidence.get("calendar_url") == US_CASH_CALENDAR[exchange]
                    and session_evidence.get("scheduled_closure") == latest.isoformat()
                    and session_evidence.get("expected_completed_session") == preceding.isoformat()):
                latest = preceding
                verified_calendar = session_evidence
        if setup["last_session"] != latest.isoformat():
            return reject("latest_completed_session_missing" if verified_calendar
                          else "latest_completed_weekday_unverified")
    pivot = setup["resistance"]
    close = bars[-1]["close"]
    if latest_trigger:
        if not close>pivot>0 or any(b["high"]>=pivot for b in bars[-20:-1]):
            return reject("not_first_closed_price_resistance_break")
    elif (not 0 < close < pivot or 100 * (pivot / close - 1) > 8
            or any(b["high"] >= pivot for b in bars[-20:])):
        return reject("not_within_unbroken_pivot_zone")
    sample = bars[-41:]
    if not all(type(b.get("volume")) in (int, float) and math.isfinite(b["volume"])
               and b["volume"] > 0 for b in sample):
        return reject("incomplete_volume")
    pairs = [(b["close"] - prior["close"], b["volume"])
             for prior, b in zip(sample, sample[1:])]
    baseline, recent = pairs[:30], pairs[30:]
    old_up = [volume for change, volume in baseline if change > 0]
    new_up = [volume for change, volume in recent if change > 0]
    if len(new_up) < 3 or len(old_up) < 6:
        return reject("insufficient_up_session_sample")
    total_ratio = median(v for _, v in recent) / median(v for _, v in baseline)
    up_ratio = median(new_up) / median(old_up)
    up_share = sum(new_up) / sum(v for _, v in recent)
    evidence = {"last_session":setup["last_session"],"adjusted_close":close,
                "adjusted_pivot":pivot,"verified_recent_range_break_count":0,
                "volume_ratio_10_to_30":round(total_ratio,4),
                "up_session_volume_ratio_10_to_30":round(up_ratio,4),
                "up_session_volume_share_10":round(up_share,4),
                "recent_up_sessions":len(new_up),"baseline_up_sessions":len(old_up),
                "probability":None,
                **({"session_calendar_evidence": verified_calendar} if verified_calendar else {})}
    if (total_ratio < 1.05 or up_ratio < 1.05 or up_share <= .5
            or close <= sample[-11]["close"]):
        return {**reject("demand_not_expanding"),**evidence}
    return {"stage":"first_closed_price_resistance_break" if latest_trigger else "watch_before_breakout",
            "policy":HEARTBEAT_DEMAND_POLICY,**evidence}

def recovery_setup(bars, technical, relative, small=False, audit=None):
    def reject(reason):
        if audit is not None: audit['first_rejection']=reason
        return None
    if len(bars)<220:
        return reject('insufficient_history')
    c=[b["close"] for b in bars]
    def ma(i): return sum(c[i-149:i+1])/150
    n=len(c)-1
    m=ma(n); prior=ma(n-10); older=ma(n-30)
    slope=100*(m/prior-1); old_slope=100*(prior/older-1)/2
    crosses=[i for i in range(n-30,n+1) if c[i]>ma(i) and c[i-1]<=ma(i-1)]
    if c[-1]<=m:
        return reject('price_below_ma150')
    if slope<=0:
        return reject('ma150_not_rising')
    if not crosses:
        return reject('no_recent_ma150_cross')
    # Evaluate every eligible base, not merely the longest preliminary match.
    candidates=[]
    window_failures={}
    def window_reject(reason):
        window_failures[reason]=window_failures.get(reason,0)+1
    if audit is not None: audit['window_rejections']=window_failures
    for span in (240,220,200,180,150,120,100,80):
        if len(bars)<span+60:
            window_reject('insufficient_window_history')
            continue
        candidate=bars[-span-20:-20]
        high=max(b["high"] for b in candidate)
        low=min(b["low"] for b in candidate)
        if high<=low or high/low-1>(1 if small else .65):
            window_reject('base_width')
            continue
        if any(b["high"]>=high for b in bars[-20:]):
            window_reject('resistance_already_touched')
            continue
        distance=100*(high/c[-1]-1)
        peak=max(b["high"] for b in bars[:-span-20])
        if not 0<distance<=(25 if small else 18):
            window_reject('distance_to_resistance')
            continue
        if 100*(1-low/peak)<15:
            window_reject('prior_decline')
            continue
        if heartbeat_turns(candidate, .07 if small else .045) < 3:
            window_reject('heartbeat_turns')
            continue
        candidates.append(candidate)
    if not candidates:
        return reject('heartbeat_turns' if window_failures.get('heartbeat_turns') else 'no_eligible_base_window')
    # Rank only fully eligible windows; preserve longest-window preference
    # until comparative prospective evidence supports a different policy.
    base=candidates[0]
    pivot=max(b["high"] for b in base)
    floor=min(b["low"] for b in base)
    if pivot<=floor or any(b["high"]>=pivot for b in bars[-20:]):
        return reject('resistance_invalid_or_touched')
    distance=100*(pivot/c[-1]-1)
    if not 0<distance<=(25 if small else 18):
        return reject('distance_to_resistance')
    peak=max(b["high"] for b in bars[:-len(base)-20])
    drawdown=100*(1-floor/peak)
    if drawdown<15:
        return reject('prior_decline')
    width=100*(pivot/floor-1)
    if width>(100 if small else 65):
        return reject('base_width')
    turns=heartbeat_turns(base, .07 if small else .045)
    def clip(x): return max(0,min(1,x))
    parts={"heartbeat":(20,clip(turns/5)),
           "ma150_recovery":(25,.5*clip(slope/.8)+.5*clip((slope-old_slope)/1.2)),
           "resistance_proximity":(15,clip(1-distance/(25 if small else 18))),
           "prior_decline":(10,clip(drawdown/40))}
    for name,key,weight,fn in [
        ("compression","atr14_to_prior46",10,lambda x:clip((1.2-x)/.6)),
        ("volume_drying","volume9_to_prior40",5,lambda x:clip((1.3-x)/.7)),
        ("accumulation","chaikin_money_flow20",10,lambda x:clip((x+.1)/.35))]:
        v=technical.get(key)
        if type(v) in (int,float) and math.isfinite(v): parts[name]=(weight,fn(v))
    v=relative.get("return20_relative_pct")
    if type(v) in (int,float) and math.isfinite(v): parts["relative_strength"]=(5,clip((v+5)/15))
    coverage=sum(w for w,_ in parts.values())
    if coverage<85: return reject('evidence_coverage')
    if audit is not None: audit['first_rejection']=None
    return {"setup_score":round(sum(w*v for w,v in parts.values())/coverage*100,1),
            "evidence_weight_pct":coverage,"probability":None,"score_kind":"heuristic_not_calibrated",
            "components":{k:round(v*100,1) for k,(w,v) in parts.items()},
            "resistance":pivot,"distance_pct":round(distance,2),"ma150":round(m,6),
            "ma150_slope10_pct":round(slope,3),"ma150_previous_slope10_equivalent_pct":round(old_slope,3),
            "sessions_since_cross":n-crosses[-1],"base_reference_sessions":len(base),
            "heartbeat_turns":turns,"prior_drawdown_pct":round(drawdown,2),
            "base_width_pct":round(width,2),"last_session":str(bars[-1]["date"]),
            "close":c[-1],"breakout_already_observed":False}


HEARTBEAT_PRE_CROSS_POLICY = "heartbeat_sma150_transition_v1"


def heartbeat_pre_cross_setup(bars, technical, closed_range_breakouts, *, cutoff,
                              small=False, session_evidence=None, audit=None):
    """Below-SMA150 watch or first completed cross, with a still-intact price base."""
    def reject(reason):
        if audit is not None:
            audit["reason"]=reason
        return None

    if len(bars)<220:
        return reject("insufficient_history")
    bars=bars[-300:]
    try:
        dates=[date.fromisoformat(b["date"]) for b in bars]
        if dates[-1]>=cutoff or any(a>=b for a,b in zip(dates,dates[1:])):
            return reject("unclosed_or_unordered_history")
        c=[b["close"] for b in bars]
        if not all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in c):
            return reject("invalid_closes")
    except (KeyError,ValueError,TypeError):
        return reject("unverified_price_lineage")
    def sma(n, offset=0):
        end=len(c)-offset
        return sum(c[end-n:end])/n
    m150=sma(150)
    if audit is not None:
        # Shadow values are observed at capture, never part of eligibility.
        prior_positions=[c[-o-1]-sma(150,o) for o in range(1,20)]
        audit["shadow"]={
            "last_session":dates[-1].isoformat(),
            "ma150_distance_pct":round(100*(m150/c[-1]-1),6),
            "ma150_distance_10_sessions_ago_pct":round(100*(sma(150,10)/c[-11]-1),6),
            "prior_touch_count":sum(v==0 for v in prior_positions),
            "prior_above_count":sum(v>0 for v in prior_positions),
            "ma50_turn_age_sessions":next((o for o in range(20)
                if sma(50,o)>sma(50,o+5) and sma(50,o+5)<=sma(50,o+10)),None),
            "ma50_rising":sma(50)>sma(50,5)}
    if c[-1]==m150:
        return reject("sma150_touch_not_cross")
    if any(c[-offset-1]>=sma(150,offset) for offset in range(1,20)):
        return reject("recent_sma150_touch_or_cross")
    above=c[-1]>m150
    distance=100*(m150/c[-1]-1)
    prior_distance=100*(sma(150,10)/c[-11]-1)
    extension=100*(c[-1]/m150-1) if above else 0
    if above:
        atr_pct=technical.get("atr14_pct")
        if (type(atr_pct) not in (int,float) or not math.isfinite(atr_pct) or atr_pct<=0):
            return reject("missing_completed_atr")
        if extension>min(2,atr_pct):
            return reject("extended_sma150_cross")
    elif distance>5 or distance>=prior_distance:
        return reject("not_approaching_sma150")
    fast, fast5=sma(50),sma(50,5)
    turn=next(((o,sma(50,o),sma(50,o+5),sma(50,o+10)) for o in range(5)
               if sma(50,o)>sma(50,o+5) and sma(50,o+5)<=sma(50,o+10)),None)
    if not fast>fast5 or turn is None:
        return reject("sma50_not_turning")
    offset, turn_fast, turn_prior, turn_older=turn
    atr=technical.get("atr14_to_prior46")
    if not (type(atr) in (float,int) and math.isfinite(atr) and 0<atr<=.85):
        return reject("unverified_volatility_compression")
    try:
        # Choose the longest structurally eligible base once, before the lineage
        # veto. Never try a different window merely to erase an earlier break.
        for span in (240,220,200,180,150,120,100,80):
            if len(bars)<span+60:
                continue
            base=bars[-span-20:-20]
            pivot=max(b["high"] for b in base)
            low=min(b["low"] for b in base)
            peak=max(b["high"] for b in bars[:-span-20])
            if not all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in (pivot,low,peak)):
                continue
            new_price_break=above and c[-1]>pivot
            in_zone=(100*(c[-1]/pivot-1)<=min(2,atr_pct) if new_price_break else
                     0<100*(pivot/c[-1]-1)<=8 and bars[-1]["high"]<pivot)
            if (not 0<low<pivot or pivot/low-1>(1 if small else .65) or not in_zone
                    or any(b["high"]>=pivot for b in bars[-20:-1])
                    or 100*(1-low/peak)<15):
                continue
            turns=heartbeat_turns(base,.07 if small else .045)
            if turns<3:
                continue
            break
        else:
            return reject("no_intact_heartbeat_geometry")
        latest_trigger=above and c[-1]>pivot
        if latest_trigger:
            if 100*(c[-1]/pivot-1)>min(2,atr_pct):
                return reject("extended_price_resistance_break")
        elif not 0<100*(pivot/c[-1]-1)<=8 or bars[-1]["high"]>=pivot:
            return reject("not_within_unbroken_pivot_zone")
        setup={"policy":HEARTBEAT_PRE_CROSS_POLICY,"close":c[-1],"resistance":pivot,
               "ma150":m150,"ma150_distance_pct":distance,"ma150_distance_10_sessions_ago_pct":prior_distance,
               "ma50":fast,"ma50_5_sessions_ago":fast5,
               "ma50_turn_session":dates[-offset-1].isoformat(),"ma50_turn_age_sessions":offset,
               "ma50_turn_levels":[turn_older,turn_prior,turn_fast],
               "recent_below_ma150_sessions":19 if above else 20,
               "ma150_extension_pct":extension,
               "atr14_pct":technical.get("atr14_pct") if above else None,
               "distance_pct":100*(pivot/c[-1]-1),
               "base_reference_sessions":span,"base_width_pct":100*(pivot/low-1),
               "heartbeat_turns":turns,"last_session":dates[-1].isoformat(),
               "breakout_already_observed":False,"same_close_price_resistance_break":latest_trigger,"probability":None}
        proof=verified_pre_pivot_demand(bars,setup,closed_range_breakouts,cutoff=cutoff,
                                      session_evidence=session_evidence,latest_trigger=latest_trigger)
    except (ValueError,KeyError,TypeError,ZeroDivisionError):
        return reject("unverified_price_lineage")
    if audit is not None:
        audit["structural_case"]={**setup,
            "stage":"first_close_above_sma150" if above else "watch_before_sma150_cross",
            "pre_pivot_demand":proof}
    if proof.get("stage")!=("first_closed_price_resistance_break" if latest_trigger else "watch_before_breakout"):
        return reject(proof.get("reason","unverified_pre_pivot_demand"))
    if audit is not None:
        audit["reason"]="qualified"
    return {**setup,"stage":"first_close_above_sma150" if above else "watch_before_sma150_cross",
            "pre_pivot_demand":proof}
