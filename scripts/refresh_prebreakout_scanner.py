#!/usr/bin/env python3
"""Bounded daily pre-breakout scan: verified Yahoo OHLCV, never an entry recommendation."""
from __future__ import annotations
import json
import hashlib
import math
import time
from collections.abc import Mapping
from datetime import datetime, timezone, date, timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
INDEX=ROOT/"data"/"stocks-index.json"
OUTPUT=ROOT/"data"/"prebreakout-signals.json"
SCAN_BUDGET_PER_SLOT=400
SCANNER_SLOTS_PER_DAY=4
MAX_ADAPTIVE_SCAN_BUDGET_PER_SLOT=500
MAX_WATCH_RECHECKS=25


def slot_scan_budget(eligible: int) -> int:
    """Bounded uplift when four fixed slots cannot cover the eligible universe.

    Reserve capacity for repeated historical watch names without crowding out
    distinct OHLCV observations. Requests are not proof of successful coverage.
    """
    if type(eligible) is not int or eligible < 0:
        raise ValueError("eligible universe must be a nonnegative integer")
    if eligible <= SCAN_BUDGET_PER_SLOT * SCANNER_SLOTS_PER_DAY:
        return SCAN_BUDGET_PER_SLOT
    needed=math.ceil(eligible / SCANNER_SLOTS_PER_DAY) + MAX_WATCH_RECHECKS
    return min(MAX_ADAPTIVE_SCAN_BUDGET_PER_SLOT,needed)

def daily_coverage_capacity(eligible: int)->dict:
    """Honest upper bound, not observed coverage or a performance promise."""
    if type(eligible) is not int or eligible<0:
        raise ValueError("eligible universe must be a nonnegative integer")
    budget=slot_scan_budget(eligible)
    # Above the 1,600-name baseline the adaptive plan intentionally reserves
    # up to 25 recurring watched names on EACH slot. Count the reservation
    # once across the day, not four times as if all rechecks were new.
    reserved=min(MAX_WATCH_RECHECKS,eligible) if eligible>SCAN_BUDGET_PER_SLOT*SCANNER_SLOTS_PER_DAY else 0
    distinct=min(eligible, reserved+(budget-reserved)*SCANNER_SLOTS_PER_DAY)
    return {"max_distinct_daily":distinct,
            "requests_per_slot":budget,
            "maximum_requests_per_slot":MAX_ADAPTIVE_SCAN_BUDGET_PER_SLOT,
            "max_daily_coverage_pct":round(100*distinct/eligible,2) if eligible else None,
            "assumes":("four_slots_all_complete_disjoint_except_25_reserved_watch_rechecks"
                       if reserved else "four_slots_all_complete_disjoint_no_watchlist_overrides"),
            "watchlist_recheck_reservation_per_slot":reserved,
            "planning_capacity_not_verified_ohlcv":True,
            "not_actual_coverage":True}


def sma(values: list[float], end: int, span: int):
    return sum(values[end-span+1:end+1])/span if end-span+1>=0 else None

def strong_breakout_close(current: float, previous: float, resistance: float, high: float, low: float, volume_confirmed: bool) -> bool:
    """Demand an upside break on confirmed volume with a close in the top 25% of the daily range."""
    if not all(math.isfinite(x) for x in (current, previous, resistance, high, low)):
        return False
    return (volume_confirmed and low < high and low <= current <= high
            and current > previous and current > resistance * 1.005
            and (current-low)/(high-low) >= .75)

def historical_breakout_dates(clean: list[dict], start: int, stop: int) -> list[str]:
    """Observed volume-confirmed breaks over a rolling 40-bar high, never an inferred prediction."""
    dates=[]
    for i in range(max(41,start), min(stop,len(clean))):
        ref=clean[i-40:i]
        vols=[b.get("volume") for b in clean[i-20:i+1]]
        if not all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in vols):
            continue
        pivot=max(b["high"] for b in ref)
        bar=clean[i]
        confirmed=vols[-1]>=1.5*(sum(vols[:-1])/20)
        if strong_breakout_close(bar["close"],clean[i-1]["close"],pivot,bar["high"],bar["low"],confirmed):
            dates.append(bar["day"].isoformat())
    return dates

def closed_range_breakouts(clean, start, stop):
    """Material closes beyond the prior 20- or 40-session range, without volume."""
    price_breaks=[]
    for i in range(max(40,start),min(stop,len(clean))):
        close_i=clean[i]["close"]
        # Record the broader breached range first. The shorter range still
        # matters when it was actually broken, even inside a longer base.
        for horizon in (40,20):
            resistance=max(bar["high"] for bar in clean[i-horizon:i])
            if close_i>resistance*1.005:
                price_breaks.append({"session":clean[i]["day"].isoformat(),
                                     "adjusted_close":close_i,"resistance":resistance,
                                     "reference_sessions":horizon})
                break
    return price_breaks


def swing_contraction_shadow(bars: list[dict], *, lookback: int=120, radius: int=3)->dict:
    """Research-only VCP geometry from completed local price swings.

    This is deliberately NOT an eligibility gate: extrema need `radius`
    subsequently observed bars and only use the closed history supplied at
    the evaluation timestamp. Three successive, non-overlapping pullbacks
    are necessary, but they cannot establish a tradable signal on their own.
    """
    if len(bars)<lookback or radius<2:
        return {"status":"insufficient_history","research_only":True}
    sample=bars[-lookback:]
    extremes=[]
    for i in range(radius,len(sample)-radius):
        prev=sample[i-radius:i]
        future=sample[i+1:i+1+radius]
        h=sample[i]["high"];l=sample[i]["low"]
        if h>max(x["high"] for x in prev) and h>=max(x["high"] for x in future):
            extremes.append((i,"peak",h))
        if l<min(x["low"] for x in prev) and l<=min(x["low"] for x in future):
            extremes.append((i,"trough",l))
    # Adjacent identical types are one extremum: keep the most extreme.
    alternating=[]
    for item in sorted(extremes,key=lambda x:(x[0],0 if x[1]=="peak" else 1)):
        if alternating and item[1]==alternating[-1][1]:
            last=alternating[-1]
            if (item[2]>last[2] if item[1]=="peak" else item[2]<last[2]):
                alternating[-1]=item
        else:
            alternating.append(item)
    legs=[]
    for peak,trough in zip(alternating,alternating[1:]):
        if peak[1]!="peak" or trough[1]!="trough":continue
        duration=trough[0]-peak[0]
        depth=(peak[2]/trough[2]-1)*100
        if 4<=duration<=45 and depth>=3:
            legs.append({"peak_index":peak[0],"trough_index":trough[0],
                         "depth_pct":round(depth,3),"duration_sessions":duration})
    latest=legs[-3:]
    depths=[leg["depth_pct"] for leg in latest]
    contracted=(len(depths)==3 and depths[0]>0 and
                depths[1]<=depths[0]*.85 and depths[2]<=depths[1]*.85)
    if latest:
        first=latest[0]["peak_index"]
        base=sample[first:]
        width=(max(x["high"] for x in base)/min(x["low"] for x in base)-1)*100
        resistance=max(x["high"] for x in base[:-1]) if len(base)>1 else None
    else:
        width=None;resistance=None
    close=sample[-1]["close"]
    distance=(resistance/close-1)*100 if resistance and close>0 else None
    near_pivot=(distance is not None and 0<=distance<=8 and
                sample[-1]["high"]<=resistance*1.005)
    narrow=(width is not None and width<=22)
    fresh_pullback=bool(latest and len(sample)-1-latest[-1]["trough_index"]<=25)
    return {"status":"measured","research_only":True,
            "method":"confirmed_radius3_local_extrema_last120_closed_bars",
            "leg_depths_pct":depths,"leg_durations_sessions":[x["duration_sessions"] for x in latest],
            "legs_found":len(legs),"base_width_pct":round(width,3) if width is not None else None,
            "distance_to_resistance_pct":round(distance,3) if distance is not None else None,
            "sequential_contraction_pass":bool(contracted),
            "base_width_pass":bool(narrow),"below_pivot_pass":bool(near_pivot),
            "latest_pullback_recent":fresh_pullback,
            "all_geometry_pass":bool(contracted and narrow and near_pivot and fresh_pullback),
            "not_a_signal_no_volume_liquidity_lineage_or_forward_validation":True}


def directional_volume_evidence(bars):
    """Compare mean volume on down/up closes in disjoint 9/40-session windows.

    Exclude the last session just as the total-volume ratio does. Flat closes
    contribute to total volume but are not classified as buying or selling.
    """
    if len(bars)<51:return None
    sample=bars[-51:]
    if not all(type(b.get("close")) in (int,float) and math.isfinite(b["close"]) and b["close"]>0
               and type(b.get("volume")) in (int,float) and math.isfinite(b["volume"]) and b["volume"]>0
               for b in sample):return None
    def directions(part):
        up,down=[],[]
        for i in part:
            c,prior=sample[i]["close"],sample[i-1]["close"]
            if c>prior:up.append(sample[i]["volume"])
            elif c<prior:down.append(sample[i]["volume"])
        return up,down
    u,d=directions(range(41,50))
    pu,pd=directions(range(1,41))
    if min(len(u),len(d))<3 or min(len(pu),len(pd))<8:return None
    mean=lambda seq:sum(seq)/len(seq)
    return {"policy":"directional_volume_9_40_v1","recent_up_count":len(u),"recent_down_count":len(d),
            "prior_up_count":len(pu),"prior_down_count":len(pd),
            "up_ratio":round(mean(u)/mean(pu),4),"down_ratio":round(mean(d)/mean(pd),4)}


def daily_chart_volume_valid(row):
    """Traditional drying or measured seller contraction without total expansion."""
    vr,obv,cmf=(row.get(k) for k in ("volume_ratio","obv","cmf"))
    if not all(type(v) in (float,int) and math.isfinite(v) for v in (vr,obv,cmf)):return False
    if 0<vr<=.9:return True
    e=row.get("directional_volume_evidence")
    if not isinstance(e,dict) or e.get("policy")!="directional_volume_9_40_v1" or not .9<vr<=1 or min(obv,cmf)<0:return False
    counts=[e.get(k) for k in ("recent_up_count","recent_down_count","prior_up_count","prior_down_count")]
    if not all(type(v) is int for v in counts):return False
    u,d,pu,pd=counts
    if min(u,d)<3 or u+d>9 or min(pu,pd)<8 or pu+pd>40:return False
    up,down=e.get("up_ratio"),e.get("down_ratio")
    return (all(type(v) in (float,int) and math.isfinite(v) for v in (up,down))
            and up>=1 and 0<down<=.8)


def technical_evidence_shadow(bars: list[dict])->dict:
    """Point-in-time technical features even for a rejected price pattern.

    These quantities are descriptive, never a standalone score, eligibility
    override or historical prediction. Missing volumes remain missing.
    """
    if len(bars)<80:
        return {"status":"insufficient_history","research_only":True}
    sample=bars[-80:]
    closes=[b["close"] for b in sample]
    true_ranges=[max(sample[i]["high"]-sample[i]["low"],
                     abs(sample[i]["high"]-closes[i-1]),
                     abs(sample[i]["low"]-closes[i-1]))
                 for i in range(1,len(sample))]
    atr14=sum(true_ranges[-14:])/14
    atr60=sum(true_ranges[-60:])/60
    returns=[math.log(closes[i]/closes[i-1]) for i in range(1,len(closes))]
    def deviation(part):
        mean=sum(part)/len(part)
        return math.sqrt(sum((v-mean)**2 for v in part)/len(part))
    vol10=deviation(returns[-10:]);vol40=deviation(returns[-40:])
    volumes=[b.get("volume") for b in sample]
    volume_complete=all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in volumes[-50:])
    volume_ratio=(sum(volumes[-10:-1])/9)/(sum(volumes[-50:-10])/40) if volume_complete else None
    closes20=closes[-21:]
    direction=abs(closes20[-1]-closes20[0])
    path=sum(abs(b-a) for a,b in zip(closes20,closes20[1:]))
    efficiency=direction/path if path>0 else None
    high20=max(b["high"] for b in sample[-20:]);low20=min(b["low"] for b in sample[-20:])
    # Disjoint volatility windows avoid diluting the prior baseline with the
    # current compression. Volume-weighted measures use only closed sessions.
    previous_atr=sum(true_ranges[-60:-14])/46
    volume20=volumes[-20:]
    complete20=all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in volume20)
    signed_volume=None
    money_flow=None
    if complete20:
        total=sum(volume20)
        signed_volume=sum(v*((b>a)-(b<a)) for a,b,v in zip(closes[-21:-1],closes[-20:],volume20))/total
        # Flat range has no identifiable close-location pressure: do not
        # silently classify the bar as neutral buying/selling.
        if all(b["high"]>b["low"] for b in sample[-20:]):
            money_flow=sum(v*(2*b["close"]-b["high"]-b["low"])/(b["high"]-b["low"])
                           for b,v in zip(sample[-20:],volume20))/total
    return {"status":"measured","research_only":True,
            "atr14_to_prior46":round(atr14/previous_atr,3) if previous_atr>0 else None,
            "normalized_obv_change20":round(signed_volume,4) if signed_volume is not None else None,
            "chaikin_money_flow20":round(money_flow,4) if money_flow is not None else None,
            "atr14_pct":round(100*atr14/closes[-1],3),
            "atr14_to_atr60":round(atr14/atr60,3) if atr60>0 else None,
            "realized_vol10_to_vol40":round(vol10/vol40,3) if vol40>0 else None,
            "volume9_to_prior40":round(volume_ratio,3) if volume_ratio is not None else None,
            "directional_volume_evidence":directional_volume_evidence(bars),
            "return20_pct":round(100*(closes[-1]/closes[-21]-1),3),
            "return60_pct":round(100*(closes[-1]/closes[-61]-1),3),
            "efficiency20":round(efficiency,3) if efficiency is not None else None,
            "close_position20":round((closes[-1]-low20)/(high20-low20),3) if high20>low20 else None,
            "relative_strength_to_index":None,
            "missing_relative_strength_is_not_neutral_or_zero":True,
            "not_signal_or_backtest_or_calibrated_probability":True}


def emerging_base_shadow(clean, lineage, technical):
    """Predeclared Stage-1 transition hypothesis, never a live signal."""
    values = [b["close"] for b in clean]
    end = len(values)-1
    m150, m200 = sma(values,end,150), sma(values,end,200)
    old150, old200 = sma(values,end-20,150), sma(values,end-20,200)
    # Caller supplies validated OHLC; require enough sessions for all averages.
    if any(v is None or v <= 0 for v in (m150,m200,old150,old200)):
        return {"status":"insufficient_history","research_only":True}
    gap = abs(m150/m200-1)
    old_gap = abs(old150/old200-1)
    base = clean[-84:]
    base_width = max(b["high"] for b in base)/min(b["low"] for b in base)-1
    # Fixed 84-session window is a hypothesis, not a proven base start.
    pivot = max(b["high"] for b in base[:-1])
    distance = pivot/values[-1]-1
    fields = ("atr14_to_prior46","volume9_to_prior40","chaikin_money_flow20")
    if any(technical.get(k) is None for k in fields):
        return {"status":"missing_volume_or_volatility_evidence","research_only":True}
    checks = {
        "base84_narrow": 0 < base_width <= .30,
        "ma150_ma200_converging": gap <= .05 and gap <= old_gap,
        "ma150_rising": m150 > old150,
        "price_above_ma150": values[-1] > m150,
        "atr_compression": 0 < technical["atr14_to_prior46"] <= .80,
        "volume_drying": 0 < technical["volume9_to_prior40"] <= .85,
        "positive_money_flow_proxy": technical["chaikin_money_flow20"] > 0,
        "unbroken_local_pivot": lineage.get("unbroken_prebreakout_position") is True,
        "below_84_session_pivot": 0 < distance <= .08 and base[-1]["high"] <= pivot,
    }
    return {"status":"measured","checks":checks,"all_pass":all(checks.values()),
            "base_window_sessions":84,"adjusted_pivot84":round(pivot,6),"adjusted_close84":round(values[-1],6),"pivot84_unbroken":bool(values[-1]<pivot and base[-1]["high"]<=pivot),"base_width_pct":round(base_width*100,3),
            "ma_gap_pct":round(gap*100,3),"distance_to_84_session_pivot_pct":round(distance*100,3),
            "research_only":True,"no_eligibility_or_score_effect":True,
            "relative_strength_not_verified":True}


def scan_bars(ticker: str, bars: list[dict], today: date|None=None, *, strict_quality: bool=True, liquidity_floor: float=5_000_000, audit: dict|None=None):
    """Identify a contracting base, not a prediction of future returns."""
    def reject(reason: str):
        if audit is not None:
            audit['first_rejection'] = reason
        return None
    today=today or datetime.now(timezone.utc).date()
    # All eligibility gates use at most 252 closed sessions (MA200, VCP60,
    # historical pivot100 and high52). Older provider corruption must not
    # veto otherwise complete current evidence. Invalid bars *within* the
    # canonical window remain fatal; never drop or interpolate them.
    bars=bars[-252:]
    clean=[]
    for bar_index, bar in enumerate(bars):
        if not isinstance(bar, dict):
            if audit is not None: audit["invalid_ohlcv_detail"] = "non_mapping_bar"
            return reject("invalid_ohlcv_or_date")
        # Diagnose the first unusable bar only. Never repair missing prices,
        # drop invalid sessions or promote a ticker that fails this check.
        if any(isinstance(bar.get(field), bool) for field in ("close", "high", "low", "volume")):
            if audit is not None: audit["invalid_ohlcv_detail"] = "boolean_price_or_volume"
            return reject("invalid_ohlcv_or_date")
        try:
            day=date.fromisoformat(str(bar["date"])[:10])
        except (KeyError,ValueError,TypeError,OverflowError):
            if audit is not None: audit["invalid_ohlcv_detail"] = "invalid_or_missing_date"
            return reject("invalid_ohlcv_or_date")
        for field in ("close", "high", "low"):
            try:
                value=float(bar[field])
            except (KeyError,ValueError,TypeError,OverflowError):
                if audit is not None:
                    audit["invalid_ohlcv_detail"] = "invalid_or_missing_" + field
                    if field == "close":
                        # Distinguish provider outer-join padding from a genuine
                        # missing in-range close. Diagnostics only: no bars dropped.
                        audit["missing_close_bar_location"] = (
                            "leading" if bar_index == 0 else
                            "trailing" if bar_index == len(bars) - 1 else "interior"
                        )
                        if bar.get("close") is None:
                            if bar.get("high") is None and bar.get("low") is None:
                                audit["missing_close_pattern"] = "all_ohlc_missing"
                            elif bar.get("high") is not None and bar.get("low") is not None:
                                audit["missing_close_pattern"] = "close_only_missing"
                            else:
                                audit["missing_close_pattern"] = "partial_ohlc_missing"
                        else:
                            audit["missing_close_pattern"] = "invalid_nonnull_close"
                return reject("invalid_ohlcv_or_date")
            if not math.isfinite(value):
                if audit is not None:
                    audit["nonfinite_ohlc_detail"] = field
                return reject("nonfinite_ohlc")
            if field == "close": close=value
            elif field == "high": high=value
            else: low=value
        if not all(math.isfinite(v) for v in (close,high,low)):
            return reject('nonfinite_ohlc')
        if not (0<low<=close<=high):
            return reject('inconsistent_ohlc')
        if clean and day<=clean[-1]["day"]:
            return reject('duplicate_or_out_of_order_sessions')
        clean.append({**bar,"day":day,"close":close,"high":high,"low":low})
    if len(clean)<220:return reject('insufficient_daily_sessions')
    latest=clean[-1]["day"]
    age=(today-latest).days
    if not 0<=age<=7:return reject('stale_or_future_daily_session')
    def bounds(part):
        return max(b["high"] for b in part),min(b["low"] for b in part)
    def width(part):
        high,low=bounds(part)
        return high/low-1
    # Research-only independent geometry: a moving-average rejection must not
    # conceal whether a contracting price base exists in the same valid bars.
    prior=clean[-100:-60];first=clean[-60:-40];second=clean[-40:-20];third=clean[-20:]
    old_width=width(prior);w1=width(first);w2=width(second);w3=width(third)
    base_width=width(clean[-40:])
    base_width_ok=old_width>0 and base_width<=.22 and base_width<old_width*.8
    # A zero-width window is not measured volatility contraction: a
    # non-trading/frozen price cannot validate the second and third legs.
    # Require all three independent 20-session spans to have real range.
    vcp_ok=w1>0 and w2>0 and w3>0 and w2<=w1*.85 and w3<=w2*.85
    # The first dated bar belongs to the active 40-session base. The last bar
    # has its own live pivot test and must not be reclassified as historical.
    confirmed_in_base=None
    price_breaks=None
    def in_base_breakouts():
        return historical_breakout_dates(clean,len(clean)-40,len(clean)-1)
    if audit is not None:
        audit["swing_geometry_shadow"]=swing_contraction_shadow(clean)
        audit["technical_evidence_shadow"]=technical_evidence_shadow(clean)
        # A research watch is displayed even when the main scan rejects on
        # moving averages. Independently verify that its base is still below
        # an unbroken pivot; never let a MA rejection hide an earlier breakout.
        prior_pivot=max(b["high"] for b in clean[-40:-1])
        last_bar=clean[-1]
        pivot_distance_pct=100*(prior_pivot/last_bar["close"]-1)
        confirmed_in_base=in_base_breakouts()
        price_breaks=closed_range_breakouts(clean,len(clean)-40,len(clean))
        # Freeze the exact as-of reference used by the observation. Later
        # Yahoo auto-adjustments can revise prices; the archived pivot/close
        # are original observed evidence, not a reconstructed price factor.
        # This never overrides a gate or certifies future price comparability.
        base_bars=clean[-40:]
        compact_bars=[
            [b["day"].isoformat(),b["close"],b["high"],b["low"],
             float(b["volume"]) if type(b.get("volume")) in (int,float)
                 and math.isfinite(b["volume"]) else None]
            for b in base_bars]
        audit["asof_base_price_anchor"]={
            "schema":"vestra_prebreakout_asof_base_anchor_v1",
            "session":last_bar["day"].isoformat(),
            "base_start_session":base_bars[0]["day"].isoformat(),
            "reference_bars":39,
            "window_bars":40,
            "adjusted_close":last_bar["close"],
            "adjusted_pivot_high":prior_pivot,
            "observed_last_high":last_bar["high"],
            "basis":"yahoo_auto_adjusted_daily_ohlcv_at_capture",
            "closed_bar_snapshot_sha256":hashlib.sha256(
                json.dumps(compact_bars,separators=(",",":"),allow_nan=False)
                .encode("utf-8")).hexdigest(),
            "historical_adjustment_factor_verified":False,
            "research_only_no_eligibility_or_score_effect":True}
        # Capture the same pre-base impulse definition before any MA rejection.
        # All 140 prior breakout-test sessions require valid volume history.
        prior_closes=sorted(b["close"] for b in clean[-160:-40])
        prior_reference=prior_closes[int((len(prior_closes)-1)*.15)]
        prior_impulse_pct=(clean[-40]["close"]/prior_reference-1)*100
        prebase_volume_complete=all(
            type(b.get("volume")) in (int,float) and math.isfinite(b["volume"]) and b["volume"]>0
            for b in clean[-200:-40])
        prior_confirmed=historical_breakout_dates(clean,len(clean)-180,len(clean)-40)
        audit["research_prebreakout_lineage"]={
            "prebase_impulse_pct":prior_impulse_pct,
            "prebase_volume_lineage_complete":prebase_volume_complete,
            "prior_confirmed_breakouts_before_base":len(prior_confirmed) if prebase_volume_complete else None,
            "prebase_breakout_lookback_sessions":140,
            "distance_to_pivot_pct":round(pivot_distance_pct,3),
            "prior_confirmed_breakouts_in_base":len(confirmed_in_base),
            "initial_base_closed_range_policy":STRICT_BASE_LINEAGE_REVISION,
            "prior_closed_range_breakout_count_in_base":len(price_breaks),
            "first_closed_range_breakout_session_in_base":price_breaks[0]["session"] if price_breaks else None,
            "unbroken_prebreakout_position":(
                0<=pivot_distance_pct<=8 and
                last_bar["high"]<=prior_pivot*1.005 and
                not confirmed_in_base),
            "research_only_no_eligibility_or_score_effect":True}
        # The canonical signal remains end-anchored. This separate research
        # measurement asks whether the same fixed-window geometry survives a
        # change of window phase by up to ten historical sessions. A pattern
        # that passes only one phase is fragile; extra phase passes NEVER
        # turn a failed canonical signal into a candidate.
        phase_passes=[]
        for lag in range(11):
            sample=clean if lag==0 else clean[:-lag]
            prior_phase=width(sample[-100:-60])
            phase_base=width(sample[-40:])
            phase_w1=width(sample[-60:-40])
            phase_w2=width(sample[-40:-20])
            phase_w3=width(sample[-20:])
            phase_base_ok=(prior_phase>0 and phase_base<=.22
                           and phase_base<prior_phase*.8)
            phase_vcp_ok=(phase_w1>0 and phase_w2>0 and phase_w3>0
                          and phase_w2<=phase_w1*.85
                          and phase_w3<=phase_w2*.85)
            phase_passes.append((phase_base_ok,phase_vcp_ok))
        audit["geometry_phase_shadow"]={
            "phase_offsets_sessions":list(range(11)),
            "base_width_pass_count":sum(a for a,_ in phase_passes),
            "contractions_pass_count":sum(b for _,b in phase_passes),
            "both_pass_count":sum(a and b for a,b in phase_passes),
            "canonical_both_pass":base_width_ok and vcp_ok,
            "research_only_no_eligibility_or_score_effect":True}
        audit["geometry_shadow"]={"base_width_pass":bool(base_width_ok),
                                  "contractions_pass":bool(vcp_ok),
                                  "both_pass":bool(base_width_ok and vcp_ok),
                                  # Raw observed geometry, in percentage points.
                                  # Supports threshold-distance audits without
                                  # altering the canonical eligibility rules.
                                  "prior_width_pct":round(old_width*100,3),
                                  "base_width_pct":round(base_width*100,3),
                                  "w1_pct":round(w1*100,3),
                                  "w2_pct":round(w2*100,3),
                                  "w3_pct":round(w3*100,3),
                                  "all_contraction_windows_nonflat":bool(w1>0 and w2>0 and w3>0),
                                  "research_only_not_eligibility":True}
    if audit is not None:
        audit["recovery_validated_bars"]=clean
    end=len(clean)-1
    values=[b["close"] for b in clean]
    m50=sma(values,end,50);m150=sma(values,end,150);m200=sma(values,end,200)
    slopes=[m50-sma(values,end-10,50),m150-sma(values,end-10,150),m200-sma(values,end-10,200)]
    ma_structure=(values[-1]>m50>m150>m200 if strict_quality else values[-1]>m150 and m50>m200)
    if audit is not None:
        # Measure MA and base geometry on the same observed bars, independently
        # of which gate happens to fail first. This is descriptive only.
        audit["emerging_base_shadow"]=emerging_base_shadow(clean,audit["research_prebreakout_lineage"],audit["technical_evidence_shadow"])
        audit["ma_structure_shadow"]={
            "status":"measured",
            "price_order_pass":bool(ma_structure),
            "three_slopes_rising":bool(all(x>0 for x in slopes)),
            "all_pass":bool(ma_structure and all(x>0 for x in slopes)),
            "research_only_no_eligibility_or_score_effect":True}
    if not (ma_structure and all(x>0 for x in slopes)):
        # Research-only: report *overlapping* reasons for this first failing gate.
        # Do not turn these diagnostics into relaxed eligibility or a prediction.
        if audit is not None:
            checks=({"price_above_ma50":values[-1]>m50,
                     "ma50_above_ma150":m50>m150,
                     "ma150_above_ma200":m150>m200} if strict_quality else
                    {"price_above_ma150":values[-1]>m150,
                     "ma50_above_ma200":m50>m200})
            checks.update({"ma50_rising_10":slopes[0]>0,
                           "ma150_rising_10":slopes[1]>0,
                           "ma200_rising_10":slopes[2]>0})
            audit["moving_average_failed_checks"]=sorted(k for k,ok in checks.items() if not ok)
        return reject('moving_average_structure')
    # Require sequential, non-overlapping contractions, not merely one quieter 40-day window.
    if not base_width_ok:
        return reject('base_width')
    if not vcp_ok:return reject('sequential_vcp_contractions')
    resistance=bounds(clean[-40:-1])[0]
    current=values[-1]
    distance=(resistance/current-1)*100
    if distance>8 or distance<0:return reject('distance_to_pivot')  # PRE-breakout only: last close must remain at/below pivot.
    prior_volumes=[]
    recent_volumes=[]
    for part,target in ((clean[-50:-10],prior_volumes),(clean[-10:],recent_volumes)):
        for bar in part:
            v=bar.get("volume")
            if not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0:
                target.append(None)
            else:
                target.append(float(v))
    # Drying volume is evidence for pre-breakout; never infer it from missing bars.
    baseline=sum(prior_volumes)/len(prior_volumes) if all(v is not None for v in prior_volumes) else None
    quiet=sum(recent_volumes[:-1])/9 if all(v is not None for v in recent_volumes[:-1]) else None
    volume_dry=baseline is not None and quiet is not None and quiet<=baseline*.80
    reference=clean[-21:-1]
    mean_vol=sum(float(b["volume"]) for b in reference)/20 if all(isinstance(b.get("volume"),(int,float)) and math.isfinite(b["volume"]) and b["volume"]>0 for b in reference) else None
    volume_confirmed=mean_vol is not None and recent_volumes[-1] is not None and recent_volumes[-1]>=mean_vol*1.5
    crossed=any(sma(values,i-1,50)<=sma(values,i-1,200) and sma(values,i,50)>sma(values,i,200) for i in range(end-19,end+1))
    # Crossing proximity is only reported once the main MM50 > MM200 eligibility permits it.
    near_cross=False
    # Only a rising closing price with a verified 1.5x volume expansion confirms the breakout.
    breakout=strong_breakout_close(current,values[-2],resistance,clean[-1]["high"],clean[-1]["low"],volume_confirmed)
    # An already-confirmed or intraday-exceeded pivot belongs to a separate breakout
    # follow-up, never the predictive pre-breakout radar. Reject failed breakouts too.
    if breakout or clean[-1]["high"]>resistance*1.005:return reject('already_broken_pivot')
    # A new signal cannot reuse a base after a confirmed breakout inside its 40-bar window.
    # Older confirmed events are reported as lineage context, not as fresh entry signals.
    if confirmed_in_base is None:
        confirmed_in_base=in_base_breakouts()
    if confirmed_in_base:
        return reject('prior_confirmed_breakout_in_base')
    if strict_quality:
        # Keep the existing confirmation semantics for research and the legacy
        # comparison, but do not publish a strict setup after a price-only break.
        if price_breaks is None:
            price_breaks=closed_range_breakouts(clean,len(clean)-40,len(clean))
        if audit is not None:
            audit["strict_base_price_breakouts"]=price_breaks
        if price_breaks:
            return reject('prior_closed_range_break_in_base')
    earlier_breakouts=historical_breakout_dates(clean, len(clean)-100, len(clean)-40)
    stage="pré-breakout" if 0<=distance<=4 and volume_dry else "compressão"
    contraction=1-w3/max(w1,1e-9)
    score=round(max(0,min(100,35+min(20,contraction*30)+
        (12 if volume_dry else 0)+(12 if 0<=distance<=4 else 0)+
        (10 if crossed else 0)-
        (12 if baseline is None else 0))))
    # Diagnostic evidence only: no score, gate, or stage changes.
    close_location=(current-clean[-1]["low"])/(clean[-1]["high"]-clean[-1]["low"]) if clean[-1]["high"]>clean[-1]["low"] else None
    volume_ratio=(recent_volumes[-1]/mean_vol) if mean_vol is not None and recent_volumes[-1] is not None else None
    extension_pct=(current/resistance-1)*100 if resistance>0 else None
    tr=[max(b["high"]-b["low"],abs(b["high"]-clean[i-1]["close"]),abs(b["low"]-clean[i-1]["close"])) for i,b in enumerate(clean) if i>0]
    atr14=sum(tr[-14:])/14
    atr60=sum(tr[-60:])/60
    volumes20=[b.get("volume") for b in clean[-20:]]
    dollar_volume20=(sum(b["close"]*v for b,v in zip(clean[-20:],volumes20))/20 if all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in volumes20) else None)
    # Mandatory liquidity and constructive upper-base location: otherwise
    # a thinly traded or weak base can appear deceptively close to a pivot.
    base_high,base_low=bounds(clean[-40:])
    base_position=(current-base_low)/(base_high-base_low) if base_high>base_low else 0
    if strict_quality and (dollar_volume20 is None or dollar_volume20<liquidity_floor or base_position<.65):
        return reject('local_liquidity_or_base_position')
    # A tight 40-session pause after a major earlier rally is a continuation
    # base, not an early breakout opportunity. Use only closes strictly before
    # the current base, with a robust 15th-percentile reference (not a wick).
    prior_closes=sorted(b['close'] for b in clean[-160:-40])
    prior_reference=prior_closes[int((len(prior_closes)-1)*.15)]
    prior_impulse_pct=(clean[-40]['close']/prior_reference-1)*100
    # Price-only run-up and separately verified historical volume breakouts are
    # complementary lineage evidence. A breakout anywhere in the 180 sessions
    # preceding the current base means this is NOT the initial opportunity.
    prior_confirmed=historical_breakout_dates(clean,len(clean)-180,len(clean)-40)
    phase=('continuation_after_prior_impulse' if prior_impulse_pct>=25 else
           'continuation_after_confirmed_breakout' if prior_confirmed else
           'initial_base_not_extended')
    if audit is not None:
        audit['trend_phase']={'classification':phase,
            'prebase_impulse_pct':round(prior_impulse_pct,2),
            'lookback_sessions':120,'reference':'prior_15th_percentile_adjusted_close',
            'previous_confirmed_breakout_date':prior_confirmed[-1] if prior_confirmed else None,
            'no_future_sessions':True}
    if strict_quality and phase!='initial_base_not_extended':
        return reject('prior_impulse_continuation')
    # The last 10 sessions should not repeatedly close in the weak lower
    # half of the base. Use closed bars only, no forward/market data.
    midpoint=(base_high+base_low)/2
    upper_half_closes=sum(b["close"]>=midpoint for b in clean[-10:])
    support_retention=round(upper_half_closes/10,2)
    # Closed-session high across 252 bars: research diagnostic, not a gate or score.
    high52=max(bar["high"] for bar in clean[-252:]) if len(clean)>=252 else None
    high52_proximity=round(current/high52*100,2) if high52 is not None and high52>0 else None
    # Research-only impulse context: distinguish base geometry from a sharp prior rally.
    # Fixed closed-bar windows, no new provider calls or live eligibility changes.
    prebase_return_pct=(clean[-40]["close"]/clean[-80]["close"]-1)*100
    prebase_range_pct=width(clean[-80:-40])*100
    diagnostics={"preBaseReturn40Pct":round(prebase_return_pct,2),
                 "preBaseRange40Pct":round(prebase_range_pct,2),
                 "contractionWidths20Pct":[round(w*100,2) for w in (w1,w2,w3)],
                 "preBaseContext":"research_only_fixed_closed_bars_no_ranking_gate",
                 "high52Week":round(high52,5) if high52 is not None else None,
                 "closeToHigh52WeekPct":high52_proximity,
                 "high52WeekWindowSessions":252 if high52 is not None else None,
                 "high52WeekBasis":"last_252_closed_ohlcv_bars_asof_signal",
                 "baseUpperHalfCloses10":upper_half_closes,"baseSupportRetention10":support_retention,"atrPct14":round(atr14/current*100,3),"atrContractionRatio":round(atr14/atr60,3) if atr60>0 else None,
                 "averageDollarVolume20":round(dollar_volume20,2) if dollar_volume20 is not None else None,"basePositionPct":round(base_position*100,1),
                 "qualityGates":(["sma50_gt_sma150_gt_sma200","price_above_sma50","dollar_volume20_gte_5m","base_position_gte_65pct"] if strict_quality else [])}
    if audit is not None:
        audit['first_rejection'] = 'passed_structural_gates'
    return {"ticker":ticker,"date":latest.isoformat(),"stage":stage,"score":score,
            "signalClose":round(current,5),"signalPriceBasis":"yahoo_auto_adjusted_asof_publication",
            "widthPct":round(base_width*100,2),"priorWidthPct":round(old_width*100,2),
            "distancePct":round(distance,2),"resistance":round(resistance,5),
            "baseStartDate":clean[-40]["day"].isoformat(),
            "previousConfirmedBreakoutDate":earlier_breakouts[-1] if earlier_breakouts else None,
            "sma50":round(m50,5),"sma150":round(m150,5),"sma200":round(m200,5),
            "volumeConfirmed":bool(volume_confirmed),"volumeDry":bool(volume_dry),
            "breakoutCloseLocationPct":round(close_location*100,1) if close_location is not None else None,
            "breakoutVolumeRatio":round(volume_ratio,2) if volume_ratio is not None else None,
            "breakoutExtensionPct":round(extension_pct,2) if extension_pct is not None else None,
            "vcpConfirmed":True,"goldenCrossRecent":bool(crossed),
            "goldenCrossImminent":bool(near_cross),
            "quantitativeDiagnostics":diagnostics,"source":"yahoo:daily_ohlcv"}

def read_fresh_earnings_overlay(path:Path, as_of:date)->list|None:
    try:
        feed=json.loads(path.read_text(encoding="utf-8"))
        stamp=datetime.fromisoformat(str(feed["generated_at"]).replace("Z","+00:00"))
        if stamp.tzinfo is None or feed.get("schema")!="vestra_earnings_latest_v1" or not isinstance(feed.get("stocks"),list): return None
        if not 0<=(as_of-stamp.date()).days<=2: return None
    except (OSError,ValueError,TypeError,KeyError,AttributeError): return None
    return feed["stocks"]


def earnings_risk_from_latest(path:Path, as_of:date, tickers:list[str])->dict:
    """Conservative research pick embargo: missing future dates are unknown.
    The 17-day calendar buffer intentionally overcovers 10 US market sessions;
    it is not an exact exchange-session count.
    """
    out={t:{'status':'unknown','next_date':None} for t in tickers}
    rows=read_fresh_earnings_overlay(path, as_of)
    if rows is None:
        return out
    for row in rows:
        if not isinstance(row,dict) or row.get('ticker') not in out: continue
        try: day=date.fromisoformat(str(row['analyst_next_earnings_date'])[:10])
        except (KeyError,ValueError,TypeError): continue
        if day<as_of: continue
        out[row['ticker']]={'status':'near_term' if (day-as_of).days<=17 else 'dated_beyond_buffer',
            'next_date':day.isoformat(),'method':'conservative_17_calendar_day_proxy'}
    return out

def daily_focus(signals:list[dict], as_of:date, earnings_risks:dict|None=None)->dict:
    """One evidence-led candidate, or an explicit abstention; never a success probability."""
    eligible=[]
    developing=[]
    for row in signals:
        if earnings_risks is not None and earnings_risks.get(row.get("ticker"),{}).get("status")!="dated_beyond_buffer": continue
        if row.get("stage") not in ("pré-breakout","compressão") or row.get("source")!="yahoo:daily_ohlcv":
            continue
        if row.get("vcpConfirmed") is not True:
            continue
        if row.get("volumeConfirmed") is True:
            continue  # This slot is for setups still awaiting a breakout.
        try:
            day=date.fromisoformat(str(row["date"])[:10])
            distance=float(row["distancePct"])
            score=float(row["score"])
        except (KeyError,ValueError,TypeError):
            continue
        if not (0 <= (as_of-day).days <= 4 and math.isfinite(distance) and 0<=distance<=8 and math.isfinite(score) and 0<=score<=100):
            continue
        if row.get("stage")=="pré-breakout" and row.get("volumeDry") is True and distance<=4:
            eligible.append(row)
        else:
            developing.append(row)
    if not eligible and not developing:
        return {"status":"no_qualified_setup","ticker":None,
                "success_probability":None,"probability_calibrated":False,
                "reason":"no_current_prebreakout_with_verified_contractions_and_drying_volume"}
    # Rank by verified structural quality, not just the legacy heuristic score.
    # Existing eligibility remains unchanged; unavailable diagnostics never earn a bonus.
    def focus_rank(row):
        q=row.get("quantitativeDiagnostics")
        q=q if isinstance(q,dict) else {}
        def verified(name,lower=None,upper=None):
            v=q.get(name)
            if type(v) not in (int,float) or not math.isfinite(v):
                return None
            if lower is not None and v<lower:return None
            if upper is not None and v>upper:return None
            return float(v)
        pos=verified("basePositionPct",0,100)
        contraction=verified("atrContractionRatio",0.01,5)
        liquidity=verified("averageDollarVolume20",0)
        # Prefer candidates tightly positioned near the base high, with
        # contracting ATR and demonstrable liquidity. Heuristic, not calibrated.
        support=verified("baseSupportRetention10",0,1)
        # Resilience is a tie-breaker within the established three-point
        # quality bucket; avoid overpowering stronger evidence or score.
        # Technical readiness precedes excess liquidity. Liquidity above the
        # scanner's mandatory $5m floor is a tie-break, not another signal
        # of likely breakout direction. Avoid double-counting money volume
        # against genuine contraction and constructive base position.
        structural=int(pos is not None and pos>=80)+int(contraction is not None and contraction<=.75)
        resilience=int(support is not None and support>=.8)
        deep_liquidity=int(liquidity is not None and liquidity>=20_000_000)
        return (-structural,-resilience,-deep_liquidity,
                (as_of-date.fromisoformat(str(row["date"])[:10])).days,
                -float(row["score"]),float(row["distancePct"]),row["ticker"])
    fallback=not eligible
    best=min(eligible if eligible else developing,key=focus_rank)
    shadow=structural_readiness_shadow(best)
    return {"structural_readiness_shadow":shadow,
            "status":"research_candidate","ticker":best["ticker"],
            "signal_date":best["date"],"stage":best["stage"],
            "technical_score":best["score"],"distance_to_pivot_pct":best["distancePct"],
            "success_probability":None,"probability_calibrated":False,
            "selection_tier":"developing_setup" if fallback else "verified_prebreakout",
            "reason":"best_available_developing_base_not_confirmed" if fallback else "ranked_verified_setup_not_a_forecast_or_buy_signal"}

def published_signals_with_focus(signals:list[dict],as_of:date,limit:int=75,earnings_risks:dict|None=None)->tuple[list[dict],dict]:
    """Keep the featured candidate in the public list even when capped."""
    if limit<1:
        raise ValueError("published signal limit must be positive")
    ordered=sorted(signals,key=lambda row:({"pré-breakout":0,"compressão":1}[row["stage"]],-row["score"],row["ticker"]))
    focus=daily_focus(ordered,as_of,earnings_risks)
    visible=ordered[:limit]
    if focus["status"]=="research_candidate" and all(row["ticker"]!=focus["ticker"] for row in visible):
        featured=next(row for row in ordered if row["ticker"]==focus["ticker"])
        visible=sorted(visible[:-1]+[featured],
                       key=lambda row:({"pré-breakout":0,"compressão":1}[row["stage"]],-row["score"],row["ticker"]))
    return visible,focus

def structural_readiness_shadow(signal:dict|None)->dict:
    """As-of research-only classification. Never change live signals or forecast odds."""
    q=signal.get("quantitativeDiagnostics") if isinstance(signal,dict) else None
    if not isinstance(q,dict):
        return {"model":"atr_support_v1_shadow","status":"unverifiable","eligible":None}
    observed=[]
    for key in ("atrContractionRatio","baseSupportRetention10","basePositionPct"):
        value=q.get(key)
        if type(value) not in (float,int) or not math.isfinite(value):
            return {"model":"atr_support_v1_shadow","status":"unverifiable","eligible":None}
        observed.append(float(value))
    atr,support,position=observed
    if not (0<atr<=5 and 0<=support<=1 and 0<=position<=100):
        return {"model":"atr_support_v1_shadow","status":"unverifiable","eligible":None}
    eligible=atr<=.8 and support>=.8 and position>=80
    return {"model":"atr_support_v1_shadow",
            "status":"research_eligible" if eligible else "research_rejected",
            "eligible":eligible}


def quality_shadow_record(legacy:dict, strict:dict|None)->dict:
    """Research-only point-in-time evidence; never a public recommendation."""
    return {"ticker":legacy["ticker"],"date":legacy["date"],"stage":legacy["stage"],
            "baseStartDate":legacy.get("baseStartDate"),
            "previousConfirmedBreakoutDate":legacy.get("previousConfirmedBreakoutDate"),
            "resistance":legacy["resistance"],"signalClose":legacy["signalClose"],
            "signalPriceBasis":legacy.get("signalPriceBasis"),
            "legacy_eligible":True,"strict_eligible":strict is not None,
            "structural_readiness_shadow":structural_readiness_shadow(strict),
            "source":"yahoo:daily_ohlcv"}

def watched_tickers(now:datetime, path:Path=ROOT/"data/prebreakout-observations.json", limit:int=25)->list[str]:
    """Revisit published candidates; historical status alone is never a live signal."""
    try:
        data=json.loads(path.read_text(encoding="utf-8"))
        if data.get("schema")!="vestra_prebreakout_observations_v1" or data.get("historical_only") is not True:
            return []
        checked=datetime.fromisoformat(str(data["generated_at"]).replace("Z","+00:00"))
        if checked.tzinfo is None or not 0<=(now-checked).total_seconds()/86400<=7:return []
        seen=set();result=[]
        for row in data.get("observations",[]):
            ticker=str(row.get("ticker") or "").strip().upper()
            stamp=datetime.fromisoformat(str(row["observed_at"]).replace("Z","+00:00"))
            if (not ticker or ticker in seen or stamp.tzinfo is None or
                not 0<=(now-stamp).total_seconds()/86400<=7 or
                row.get("current") is not False or row.get("stage") not in ("compressão","pré-breakout","confirmado")):
                continue
            seen.add(ticker);result.append(ticker)
            if len(result)>=limit:break
        return result
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return []

def eligible_universe_tickers(stocks: list[dict])->set[str]:
    tickers=set()
    for stock in stocks:
        ticker=str(stock.get("ticker") or "").strip().upper()
        qt=str(stock.get("quote_type") or "").upper()
        cap=stock.get("market_cap")
        if ticker and qt not in ("ETF","FUND","MUTUALFUND","CRYPTO","PREFERRED") and isinstance(cap,(int,float)) and math.isfinite(cap) and cap>=300_000_000:
            tickers.add(ticker)
    return tickers

def universe_provenance_audit(stocks:list[dict], previous:dict, index_bytes:bytes)->dict:
    """Fingerprint the actual eligibility denominator, not forecast coverage."""
    names=sorted(eligible_universe_tickers(stocks))
    current=hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()
    prior_hash=previous.get("universe_provenance_audit",{}).get("eligible_tickers_sha256") if isinstance(previous.get("universe_provenance_audit"),dict) else None
    prior_count=previous.get("eligible_universe")
    prior_valid=isinstance(prior_hash,str) and len(prior_hash)==64 and all(ch in "0123456789abcdef" for ch in prior_hash)
    count_valid=type(prior_count) is int and prior_count>=0
    return {"source_index_sha256":hashlib.sha256(index_bytes).hexdigest(),
            "eligible_tickers_sha256":current,
            "eligible_count":len(names),
            "previous_eligible_count":prior_count if count_valid else None,
            "eligible_count_change":len(names)-prior_count if count_valid else None,
            "membership_changed":current!=prior_hash if prior_valid else None,
            "membership_comparison":"same_identity_fingerprint_or_changed" if prior_valid else "unknown_prior_fingerprint",
            "source_snapshot_comparison":"fingerprint_only_not_member_level_diff",
            "coverage_is_not_signal_performance":True}

def eligible_universe_size(stocks: list[dict])->int:
    return len(eligible_universe_tickers(stocks))

MAX_SHORT_HISTORY_RETRY_DEBT=8


def short_history_retry_inputs(previous, now, archive=ROOT/"data"/"prebreakout-history"):
    """Read two completed immutable slot captures; missing proof disables new deferrals."""
    def stamp(payload):
        try:
            t=datetime.fromisoformat(payload["generated_at"].replace("Z","+00:00"))
            return t.astimezone(timezone.utc) if t.tzinfo else None
        except (AttributeError,KeyError,TypeError,ValueError):
            return None
    def slot(t):
        return t.replace(hour=t.hour//6*6,minute=0,second=0,microsecond=0)
    def shorts(payload):
        observations=payload.get("research_observations")
        rows=observations.get("rows",[]) if isinstance(observations,dict) else []
        if not isinstance(rows,list):return set()
        return {r["ticker"] for r in rows if isinstance(r,dict)
                and isinstance(r.get("ticker"),str) and r.get("evaluable") is False
                and r.get("first_rejection")=="insufficient_daily_sessions"}
    def frozen(payload):
        t=stamp(payload)
        return t if payload.get("schema")=="vestra_prebreakout_v1" else None
    def read_slot(t):
        file=archive/str(t.year)/"slots"/f"{t.date().isoformat()}-slot{t.hour//6}.json"
        try:
            payload=json.loads(file.read_text(encoding="utf-8"))
            t0=frozen(payload)
            return payload if t0 is not None and slot(t0)==t else {}
        except (OSError,ValueError,TypeError,AttributeError):
            return {}
    t=frozen(previous)
    if t is None or t>=now or slot(t)>=slot(now):return set(),[]
    prior=read_slot(slot(t))
    # Do not trust loose or unarchived latest rows as retry evidence.
    if not prior or frozen(prior)!=t:return set(),[]
    selection=prior.get("slot_selection_audit")
    audit=selection.get("short_history_retry") if isinstance(selection,dict) else None
    debt=audit.get("retry_next_reachable_same_lane",[]) if isinstance(audit,dict) else []
    debt=list(dict.fromkeys(t for t in debt if isinstance(t,str)))[:MAX_SHORT_HISTORY_RETRY_DEBT] if isinstance(debt,list) else []
    older=read_slot(slot(t)-timedelta(hours=6))
    # Retry debt survives a missed slot; new postponements do not.
    return (shorts(prior)&shorts(older) if older and slot(t)+timedelta(hours=6)==slot(now) else set()),debt


def short_history_retry_rotation(selected, remainder, universe, reserved, verified, repeat_short, debt, audit):
    """Swap only within the existing cap lane, with no request or watch changes."""
    lane=lambda t: universe[t]<2_000_000_000
    current=set(selected)
    due=[t for t in debt if t in universe]
    due_set=set(due)
    carried=[]
    for t in due:
        if t in current:continue
        pos=next((i for i in range(len(selected)-1,reserved-1,-1)
                  if selected[i] in verified and selected[i] not in due_set and lane(selected[i])==lane(t)),None)
        if pos is None:
            pos=next((i for i in range(len(selected)-1,reserved-1,-1)
                      if selected[i] not in due_set and lane(selected[i])==lane(t)),None)
        if pos is None:
            carried.append(t)
            continue
        outgoing=selected[pos]
        current.remove(outgoing)
        selected[pos]=t
        current.add(t)
        remainder.append(outgoing)
    excluded=repeat_short|due_set|set(verified)
    replacements={cap:iter([t for t in remainder if t not in current and t not in excluded and lane(t)==cap])
                  for cap in (False,True)}
    deferred=[]
    if not carried:
        for i in range(reserved,len(selected)):
            t=selected[i]
            if t not in repeat_short or t in due_set or t in verified:continue
            replacement=next(replacements[lane(t)],None)
            if replacement is None:continue
            selected[i]=replacement
            deferred.append({"ticker":t,"replacement":replacement})
            if len(deferred)>=MAX_SHORT_HISTORY_RETRY_DEBT:break
    audit.update({"deferrals":deferred,"retry_selected":[t for t in due if t not in carried],
                  "retry_waiting_no_same_lane_slot":carried,
                  "retry_no_longer_eligible":[t for t in debt if t not in universe],
                  "retry_next_reachable_same_lane":carried+[r["ticker"] for r in deferred]})




# Only repeat data-integrity failures; never deprioritize provider/network faults.
MAX_STALE_SESSION_REFRESH_SWAPS = 16
SESSION_REFRESH_REJECTIONS = {"insufficient_daily_sessions", "inconsistent_ohlc"}


def same_session_refresh_inputs(previous, now, verified, archive=ROOT/"data"/"prebreakout-history"):
    """Read immutable slots, not the rolling display, to prove repeats and stale coverage."""
    def stamp(payload):
        try:
            t = datetime.fromisoformat(payload["generated_at"].replace("Z", "+00:00"))
            return t.astimezone(timezone.utc) if t.tzinfo else None
        except (AttributeError, KeyError, TypeError, ValueError):
            return None

    def slot(t):
        return t.replace(hour=t.hour//6*6, minute=0, second=0, microsecond=0)

    def prior_weekday(day):
        day -= timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        return day

    def frozen(at):
        file = archive/str(at.year)/"slots"/f"{at.date().isoformat()}-slot{at.hour//6}.json"
        try:
            payload = json.loads(file.read_text(encoding="utf-8"))
            t = stamp(payload)
            observations = payload.get("research_observations")
            if (payload.get("schema") != "vestra_prebreakout_v1" or t is None or t >= now
                    or slot(t) != at or not isinstance(observations, dict)
                    or observations.get("scope") != "current_observed_slot_only"
                    or stamp({"generated_at": observations.get("captured_at")}) != t
                    or not isinstance(observations.get("rows"), list)):
                return None, {}, {}
            rows = {}
            for row in observations["rows"]:
                if not isinstance(row, dict) or type(row.get("ticker")) is not str:
                    return None, {}, {}
                ticker = row["ticker"]
                if ticker in rows:
                    return None, {}, {}
                rows[ticker] = row
            return t, rows, payload
        except (AttributeError, OSError, TypeError, ValueError):
            return None, {}, {}

    res = {"status": "not_enough_frozen_same_day_evidence", "repeat_failures": {},
           "stale_evaluable": {}, "target_session": None}
    current = slot(now)
    if current.hour < 12:
        return res
    earlier = {}
    for hour in range(0, current.hour, 6):
        at = current.replace(hour=hour)
        earlier[at] = frozen(at)
    latest, recent, _ = earlier[current-timedelta(hours=6)]
    older, preceding, _ = earlier[current-timedelta(hours=12)]
    if not latest or not older or stamp(previous) != latest:
        return res

    target = prior_weekday(current.date())
    stale_session = prior_weekday(target).isoformat()
    already_attempted = {ticker for _, rows, _ in earlier.values() for ticker in rows}
    already_deferred = set()
    for _, _, payload in earlier.values():
        selection = payload.get("slot_selection_audit")
        audit = selection.get("stale_session_refresh") if isinstance(selection, dict) else None
        swaps = audit.get("reallocations") if isinstance(audit, dict) else None
        if isinstance(swaps, list):
            already_deferred.update(item["deferred_ticker"] for item in swaps if isinstance(item, dict)
                                    and type(item.get("deferred_ticker")) is str)
    repeat_failures = {}
    for ticker, row in recent.items():
        prior = preceding.get(ticker, {})
        reason = row.get("first_rejection")
        if (row.get("evaluable") is False and prior.get("evaluable") is False
                and type(reason) is str and reason in SESSION_REFRESH_REJECTIONS
                and prior.get("first_rejection") == reason and ticker not in already_deferred
                and ticker not in verified):
            repeat_failures[ticker] = reason
    stale_evaluable = {}
    archive_cache = {}
    for ticker, t in verified.items():
        if ticker in already_attempted or t.date() >= current.date() or not timedelta(0) < now-t <= timedelta(hours=24):
            continue
        at = slot(t)
        if at not in archive_cache:
            archive_cache[at] = frozen(at)
        archived, rows, _ = archive_cache[at]
        row = rows.get(ticker, {})
        if archived == t and row.get("evaluable") is True and row.get("last_session") == stale_session:
            stale_evaluable[ticker] = t
    return {"status": "frozen_evidence_available", "repeat_failures": repeat_failures,
            "stale_evaluable": stale_evaluable, "target_session": target.isoformat()}


def same_session_refresh_rotation(selected, remainder, universe, reserved, protected, inputs, audit):
    """Offer bounded fresh-price attempts, with the original budget and cap mix."""
    failures = inputs["repeat_failures"]
    stale = inputs["stale_evaluable"]
    stale_order = sorted((t for t in remainder if t in stale), key=lambda t: (stale[t], t))
    occupied = set(selected)
    lane = lambda t: universe[t] < 2_000_000_000
    replacements = {cap: iter([t for t in stale_order if t not in occupied and lane(t) == cap])
                    for cap in (False, True)}
    swaps = []
    for pos, outgoing in sorted(enumerate(selected[reserved:], start=reserved), key=lambda row: row[1]):
        if outgoing not in failures or outgoing in protected:
            continue
        incoming = next(replacements[lane(outgoing)], None)
        if incoming is None:
            continue
        selected[pos] = incoming
        swaps.append({"deferred_ticker": outgoing, "replacement_ticker": incoming,
                      "prior_failure": failures[outgoing]})
        if len(swaps) >= MAX_STALE_SESSION_REFRESH_SWAPS:
            break
    audit.update({"status": inputs["status"], "target_session_weekday_proxy": inputs["target_session"],
                  "repeat_integrity_failures": len(failures), "previously_evaluable_stale_prices": len(stale),
                  "max_reallocations": MAX_STALE_SESSION_REFRESH_SWAPS, "reallocations": swaps,
                  "next_slot_deferral_not_provider_exclusion": True,
                  "not_verified_new_history_or_signal": True})


def recovery_near_pivot_rechecks(previous, now):
    """Use only the repeat lane to look for a newer bar near a recorded pivot."""
    if previous.get("schema")!="vestra_prebreakout_v1":
        return []
    ranked=previous.get("recovery_setup_rankings")
    if not isinstance(ranked,dict) or ranked.get("scope")!="rolling_36h_last_observation":
        return []
    ordered={}
    for group in ("small_caps","mid_large_caps"):
        for row in ranked.get(group,[]):
            try:
                ticker=row["ticker"]
                stamp=datetime.fromisoformat(row["verified_at"])
                session=date.fromisoformat(row["last_session"])
                close,pivot=row["close"],row["resistance"]
                if (not isinstance(ticker,str) or not ticker or stamp.tzinfo is None
                        or not 0 <= (now-stamp).total_seconds() <= 24*3600
                        or session>=now.date()-timedelta(days=1)
                        or row.get("breakout_already_observed") is not False
                        or not all(type(v) in (int,float) and math.isfinite(v) for v in (close,pivot))
                        or not 0<close<pivot or 100*(pivot/close-1)>8):
                    continue
                proof=row.get("pre_pivot_demand")
                if (isinstance(proof,dict)
                        and proof.get("policy") in ("heartbeat_pre_pivot_demand_v1","heartbeat_pre_pivot_demand_v2")
                        and proof.get("stage")=="recovery_only"
                        and proof.get("reason")=="prior_closed_range_break"):
                    # This selected base is already invalidated. Do not spend
                    # special repeat priority on it; ordinary roster rotation
                    # still observes the ticker and can find a later new base.
                    continue
                ordered[ticker]=min(ordered.get(ticker,math.inf),pivot/close-1)
            except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
                continue
    return [t for t,_ in sorted(ordered.items(),key=lambda x:(x[1],x[0]))[:12]]


def candidates(stocks: list[dict], when: date, slot: int = 0, watch: list[str]|None=None, *, recently_verified:set[str]|dict[str,datetime]|None=None, retry_inputs=None, retry_audit=None, recovery_rechecks=(),
               stale_refresh_inputs=None, stale_refresh_audit=None):
    universe={}
    for s in stocks:
        ticker=str(s.get("ticker") or "").strip().upper()
        qt=str(s.get("quote_type") or "").upper()
        cap=s.get("market_cap")
        if not ticker or qt in ("ETF","FUND","MUTUALFUND","CRYPTO","PREFERRED") or not isinstance(cap,(int,float)) or not math.isfinite(cap) or cap<300_000_000:
            continue
        universe[ticker]=max(cap,universe.get(ticker,0))
    ordered=sorted(universe,key=lambda t:(-universe[t],t))
    # Four daily slots use a bounded adaptive budget for universes >1,600;\n    # planned requests are not proof of downloaded/evaluable OHLCV.\n    # A daily-bar scanner gains no fresh evidence by rereading fixed anchors
    # on all four slots. Rotate the complete eligible universe instead.
    if not 0<=slot<=3:raise ValueError("invalid six-hour scan slot")
    if not ordered:return []
    budget=slot_scan_budget(len(ordered))
    watchlist=[]
    for ticker in watch or []:
        if ticker in universe and ticker not in watchlist:
            watchlist.append(ticker)
            if len(watchlist)>=MAX_WATCH_RECHECKS:break
    # Adaptive rotation must operate over the NON-WATCH population.
    # Rotating the full population and only THEN removing watchlist names
    # reintroduces overlap across adjacent slots when watch names fall within
    # the rotated segment. Legacy <=1,600 behavior remains unchanged.
    adaptive=budget>SCAN_BUDGET_PER_SLOT
    rotation_universe=([t for t in ordered if t not in watchlist]
                       if adaptive else ordered)
    stride=(budget-len(watchlist) if adaptive else SCAN_BUDGET_PER_SLOT)
    offset=(((when-date(2026,10,13)).days*4+slot)*stride)%len(rotation_universe)
    rotated=rotation_universe[offset:]+rotation_universe[:offset]
    # Historical watch candidates are rechecked, never promoted from cache.
    rotation=(rotated if adaptive else [t for t in rotated if t not in watchlist])
    if recently_verified is not None:
        # Daily OHLCV rarely changes between six-hour slots. When the
        # universe/capitalisation order moves, prioritize names not yet
        # verified in the last 24h; preserve the watchlist reservation.
        unseen=[t for t in rotation if t not in recently_verified]
        repeats=[t for t in rotation if t in recently_verified]
        if isinstance(recently_verified,dict):
            # Keep the original cap-group mix and rotation tie-breaks. Only
            # replace already-verified repeats with older proofs in their lane.
            def small_cap(t):
                return universe[t]<2_000_000_000
            oldest_by_lane={lane:iter(sorted((t for t in repeats if small_cap(t)==lane),
                                              key=recently_verified.__getitem__))
                            for lane in (False,True)}
            repeats=[next(oldest_by_lane[small_cap(t)]) for t in repeats]
        # At most twelve near-pivot observations may replace already-verified
        # repeats, including thinly represented small caps. No unseen name
        # loses its scan and the general breadth/watch budgets stay intact.
        repeat_set=set(repeats)
        focus=list(dict.fromkeys(t for t in recovery_rechecks if t in repeat_set))[:12]
        focus_set=set(focus)
        repeats=focus+[t for t in repeats if t not in focus_set]
        rotation=unseen+repeats
    tail=budget-len(watchlist)
    selected=watchlist+rotation[:tail]
    if retry_inputs is not None and retry_audit is not None:
        short_history_retry_rotation(selected,rotation[tail:],universe,len(watchlist),
                                     recently_verified or (),*retry_inputs,retry_audit)
    if stale_refresh_inputs is not None and stale_refresh_audit is not None:
        protected = set(recovery_rechecks) | set((retry_audit or {}).get("retry_selected", []))
        same_session_refresh_rotation(selected,rotation[tail:],universe,len(watchlist),
                                      protected,stale_refresh_inputs,stale_refresh_audit)
    return selected

def rotation_plan_audit(stocks:list[dict], when:date, watch:list[str]|None=None)->dict:
    """Deterministic four-slot selection plan, not proof any prices were downloaded."""
    slots=[candidates(stocks,when,slot,watch) for slot in range(SCANNER_SLOTS_PER_DAY)]
    flattened=[name for slot in slots for name in slot]
    distinct=len(set(flattened))
    eligible=eligible_universe_size(stocks)
    return {"status":"planned_not_observed","date":when.isoformat(),
            "planned_requests":len(flattened),"planned_distinct":distinct,
            "planned_repeats":len(flattened)-distinct,
            "planned_distinct_pct":round(100*distinct/eligible,2) if eligible else None,
            "eligible_universe":eligible,
            "not_actual_ohlcv_coverage":True}


def dataframe_bars(frame, *, include_reported_adjusted_close=False, include_open=False):
    rows=[]
    if frame is None or getattr(frame,"empty",True):return rows
    for idx,r in frame.iterrows():
        try:
            dt=idx.date().isoformat() if hasattr(idx,"date") else str(idx)[:10]
            # Keep invalid closes as explicit gaps: dropping a daily row
            # would silently compress 20/50/200-session evidence windows.
            def val(key):
                try:
                    raw=r[key]
                    # Python and NumPy Boolean data are not market prices or volume.
                    if isinstance(raw,bool) or (type(raw).__module__.startswith("numpy") and type(raw).__name__ in ("bool", "bool_")):
                        return None
                    n=float(raw)
                    return n if math.isfinite(n) else None
                except (KeyError,TypeError,ValueError,OverflowError):return None
            bar={"date":dt,"close":val("Close"),"high":val("High"),"low":val("Low"),"volume":val("Volume")}
            if include_open:
                from numbers import Real
                bar["open"]=val("Open")
                # Keep literal absence distinct from a boolean, string or
                # infinite source price which normalization also marks None.
                try:
                    raw_close=r["Close"]
                    bar["_close_is_missing"]=(raw_close is None or
                        isinstance(raw_close,Real) and math.isnan(float(raw_close)))
                except (KeyError,TypeError,ValueError,OverflowError):
                    bar["_close_is_missing"]=False
            if include_reported_adjusted_close:
                bar["reported_adjusted_close"]=val("Adj Close")
                # The event belongs to this same provider response. Missing
                # actions remain unknown, not evidence that no split occurred.
                split=val("Stock Splits")
                if split is not None:bar["stock_splits"]=split
            rows.append(bar)
        except (KeyError,ValueError,TypeError):continue
    return rows


def single_ticker_ohlcv_frame(data, ticker):
    """Extract a single ticker from either Yahoo download column layout.

    yfinance may retain MultiIndex columns for a one-symbol list download.
    Never interpret a different ticker's columns as the requested series.
    """
    columns = getattr(data, "columns", None)
    if getattr(columns, "nlevels", 1) <= 1:
        return data
    for level in range(columns.nlevels):
        if ticker in columns.get_level_values(level):
            return data.xs(ticker, axis=1, level=level)
    raise KeyError("ticker_missing_from_ohlcv_columns:" + ticker)

def completed_sessions(bars, utc_today):
    """Only completed UTC daily sessions are eligible for a verified stage."""
    return [bar for bar in bars if str(bar.get("date") or "")[:10] < utc_today.isoformat()]

def trim_leading_provider_padding(bars):
    """Remove only empty leading dates from a multi-ticker outer join.

    Yahoo's shared batch date index can predate an individual listing. Empty
    prefix rows are NOT observed trading sessions. Missing interior/trailing
    prices and partly populated OHLCV rows stay untouched and fail closed.
    """
    first = 0
    while first < len(bars):
        bar = bars[first]
        if not isinstance(bar, dict) or not isinstance(bar.get("date"), str):
            break
        try:
            date.fromisoformat(bar["date"][:10])
        except ValueError:
            break
        if not all(key in bar and bar[key] is None
                   for key in ("close", "high", "low", "volume")):
            break
        first += 1
    return bars[first:], first

def trim_trailing_provider_padding(bars):
    """Remove only fully null terminal dates from batch outer-join alignment.

    Yahoo sometimes encodes an outer-join placeholder as OHLC=None and
    Volume=0. That is not a zero-volume *trading* session because no price
    exists. Require a preceding observed bar; interior/partial rows remain
    fatal, and freshness is still checked against the last real session.
    """
    last=len(bars)
    while last>0:
        bar=bars[last-1]
        if not isinstance(bar,dict) or not isinstance(bar.get("date"),str):
            break
        try: date.fromisoformat(bar["date"][:10])
        except ValueError: break
        volume=bar.get("volume")
        if not (all(key in bar and bar[key] is None
                    for key in ("close","high","low"))
                and "volume" in bar
                and (volume is None or type(volume) in (int,float) and volume==0)):
            break
        last-=1
    # Do not manufacture a valid empty history from provider-wide failure.
    if last==0:return bars,0
    return bars[:last],len(bars)-last


def interior_all_null_gap_diagnostic(bars):
    """Describe fully absent interior OHLCV dates without changing price evidence.

    A multi-market Yahoo outer join may create empty dates for assets whose
    exchange was closed, but identical gaps may be provider failures. Neither
    interpretation is assumed: no rows are removed, repaired, or imputed.
    """
    required = ("close", "high", "low", "volume")
    def observed(row):
        return isinstance(row, dict) and any(row.get(k) is not None for k in required)
    def empty(row):
        return (isinstance(row, dict) and
                all(k in row and row[k] is None for k in required))
    anchors = [i for i, row in enumerate(bars) if observed(row)]
    result = {"gap_runs": 0, "gap_rows": 0, "single_day_runs": 0,
              "multi_day_runs": 0, "max_run_rows": 0,
              "weekday_rows": 0, "weekend_rows": 0,
              "invalid_date_rows": 0}
    if len(anchors) < 2:
        return result
    i = anchors[0] + 1
    while i < anchors[-1]:
        if not empty(bars[i]):
            i += 1
            continue
        j = i
        while j < anchors[-1] and empty(bars[j]):
            j += 1
        span = j - i
        result["gap_runs"] += 1
        result["gap_rows"] += span
        result["single_day_runs" if span == 1 else "multi_day_runs"] += 1
        result["max_run_rows"] = max(result["max_run_rows"], span)
        for row in bars[i:j]:
            try:
                day = date.fromisoformat(str(row["date"]))
                result["weekend_rows" if day.weekday() >= 5 else "weekday_rows"] += 1
            except (KeyError, ValueError, TypeError):
                result["invalid_date_rows"] += 1
        i = j
    return result



def verified_standalone_recovery(batch_bars, standalone_bars, today, audit=None):
    """Fill unobserved sessions without replacing any observed candle.

    Same-basis price tolerance is corroboration, not permission to repair an
    invalid range or to reprice a valid observation. Volume must agree exactly.
    """
    def reject(reason):
        if audit is not None:
            audit["rejection_reason"] = reason
        return None

    if not evaluable_recheck(standalone_bars, today):
        return reject("independent_history_not_evaluable")
    # A positive-volume batch placeholder without ANY OHLC price is ambiguous.
    # It may be skipped only at the terminal boundary, and only if the
    # separately fetched valid series has no session on that date. Never
    # discard a priced bar or an interior / partially priced observation.
    standalone_dates={str(bar.get("date") or "")[:10] for bar in standalone_bars}
    terminal_unpriced=set()
    for bar in reversed(batch_bars):
        if not isinstance(bar,dict):break
        if not all(bar.get(key) is None for key in ("close","high","low")):
            break
        day=str(bar.get("date") or "")[:10]
        try:date.fromisoformat(day)
        except (ValueError,TypeError):break
        if day in standalone_dates:
            return reject("terminal_missing_price_conflicts_with_independent_session")
        terminal_unpriced.add(day)
    observed = {}
    previous_observed = None
    for bar in batch_bars:
        if not isinstance(bar, dict):
            return reject("batch_non_mapping_bar")
        fields = (bar.get("close"), bar.get("high"), bar.get("low"), bar.get("volume"))
        if all(v is None for v in fields):
            continue
        if (str(bar.get("date") or "")[:10] in terminal_unpriced
                and all(v is None for v in fields[:3])
                and not isinstance(fields[3],bool)
                and (fields[3] is None or type(fields[3]) in (int,float)
                     and math.isfinite(fields[3]) and fields[3]>=0)):
            continue
        if any(v is None or isinstance(v, bool) for v in fields):
            return reject("batch_partial_or_boolean_bar")
        key = str(bar.get("date") or "")[:10]
        if not key or key in observed:
            return reject("batch_missing_or_duplicate_date")
        if previous_observed is not None and key <= previous_observed:
            return reject("batch_out_of_order_observed_dates")
        previous_observed = key
        close, high, low, volume = fields
        if not (all(type(v) in (int,float) and math.isfinite(v) for v in fields)
                and 0 < low <= close <= high and volume >= 0):
            return reject("batch_invalid_observed_ohlcv")
        observed[key] = bar
    independent = {bar["date"][:10]: bar for bar in standalone_bars}
    common = set(observed) & set(independent)
    if not common or common != set(observed):
        return reject("independent_history_missing_observed_overlap")
    for key in common:
        for field in ("close", "high", "low", "volume"):
            a, b = float(observed[key][field]), float(independent[key][field])
            if not math.isfinite(a) or not math.isfinite(b):
                return reject("nonfinite_overlap")
            if (a != b if field == "volume"
                    else abs(a-b)>max(1e-6, 1e-4*max(abs(a),abs(b)))):
                return reject("conflicting_observed_ohlcv")
    result = [observed.get(bar["date"][:10], bar) for bar in standalone_bars]
    if not evaluable_recheck(result, today):
        return reject("reconciled_history_not_evaluable")
    if audit is not None:
        audit["verified"] = True
        audit["verified_terminal_unpriced_rows"] = len(terminal_unpriced)
    return result


def isolated_missing_close_index(bars):
    """Recognize one withheld price, not a bad observed candle or a gap."""
    affected = []
    for i, bar in enumerate(bars[-252:], start=max(0, len(bars)-252)):
        if bar.get("close") is not None:
            continue
        low, op, high, volume = (bar.get(k) for k in ("low","open","high","volume"))
        if not (bar.get("_close_is_missing") is True
                and all(type(v) in (float,int) and math.isfinite(v)
                        for v in (low,op,high,volume))
                and 0 < low <= op <= high and volume > 0):
            return None
        affected.append(i)
    return affected[0] if len(affected) == 1 else None


def recover_isolated_close(provider, ticker, expected_currency, batch, today, audit,
                           *, observed_window_only=False):
    """Read an unobserved close only after corroborating the exact instrument and bar.

    The single-symbol adjusted daily response must preserve the batch candle's
    quoted range, open and volume exactly. A missing session or a disagreement
    makes the original series unevaluable. No other recovery route is tried.
    """
    def reject(reason):
        audit["rejection_reason"] = reason
        return None

    i = isolated_missing_close_index(batch)
    if i is None or not isinstance(expected_currency,str) or not expected_currency:
        return reject("partial_close_without_eligible_candle_or_currency")
    try:
        instrument = provider.Ticker(ticker)
        frame = instrument.history(period="18mo",interval="1d",auto_adjust=True,
                                   repair=False,timeout=10)
        metadata = instrument.get_history_metadata()
    except Exception as exc:
        # The provider can raise its own network errors (e.g. curl transport);
        # that is missing evidence for this ticker, not a failed scanner slot.
        return reject("partial_close_provider_exception_"+type(exc).__name__)
    if (not isinstance(metadata,Mapping) or metadata.get("symbol") != ticker
            or metadata.get("currency") != expected_currency
            or metadata.get("instrumentType") != "EQUITY"):
        return reject("partial_close_identity_type_or_currency_conflict")
    try:
        replacement = completed_sessions(dataframe_bars(frame,include_open=True),today)
        if observed_window_only:
            # The collector inspects a bounded original window, possibly
            # truncated at a verified listing boundary. Do not recover earlier dates.
            replacement=[bar for bar in replacement if bar["date"]>=batch[0]["date"]]
        replacement,_ = trim_leading_provider_padding(replacement)
        replacement,_ = trim_trailing_provider_padding(replacement)
    except (RuntimeError,ValueError,TypeError,KeyError,AttributeError) as exc:
        return reject("partial_close_history_exception_"+type(exc).__name__)
    day = batch[i]["date"]
    matching = [bar for bar in replacement if bar.get("date") == day]
    if len(matching) != 1:
        return reject("partial_close_session_missing_or_duplicated")
    fetched = matching[0]
    for field in ("open","low","high","volume"):
        if fetched.get(field) != batch[i][field]:
            return reject("partial_close_observed_candle_conflict")
    close = fetched.get("close")
    if (type(close) not in (int,float) or not math.isfinite(close)
            or not batch[i]["low"] <= close <= batch[i]["high"]):
        return reject("partial_close_missing_or_outside_observed_range")
    patched = list(batch)
    patched[i] = {**batch[i],"close":close}
    overlap_audit = {}
    reconciled = verified_standalone_recovery(patched,replacement,today,overlap_audit)
    if reconciled is None:
        return reject(overlap_audit.get("rejection_reason","partial_close_overlap_unverified"))
    # Retain exactly the original dated series; a missing-close recheck must
    # not also backfill dates or strip a contradiction beyond the proven row.
    if [bar["date"] for bar in reconciled] != [bar["date"] for bar in batch]:
        return reject("partial_close_session_sequence_conflict")
    audit.update(verified_route="ticker_history_exact_partial_close",
                 verified=True, verified_close={"date":day,"close":close,
                 "open":batch[i]["open"],"high":batch[i]["high"],
                 "low":batch[i]["low"],"volume":batch[i]["volume"]})
    return patched


def ohlc_roundoff_candidates(bars):
    """Only finite, positive one-ULP price crossings qualify for a re-read."""
    affected=[]
    for bar in bars[-252:]:
        if not isinstance(bar,dict):
            return []
        close,low,high=(bar.get(key) for key in ("close","low","high"))
        if not all(type(v) in (float,int) and math.isfinite(v) and v>0
                   for v in (close,low,high)):
            return []
        if low<=close<=high:
            continue
        if not (low<=math.nextafter(close,math.inf)
                and high>=math.nextafter(close,-math.inf)):
            return []
        affected.append(bar["date"])
    return affected


def verified_ohlc_roundoff_recovery(batch, raw, today, audit):
    """Confirm a binary64 artifact against exact raw endpoints on the same sessions.

    Yahoo supplies raw OHLC and its adjusted close. When a raw high or low
    equals raw close, the exact adjusted endpoint is the provider's adjusted
    close. Multiplication by Adj Close / Close can otherwise introduce one ULP
    of disagreement. No other original field or session is replaced.
    """
    dates=ohlc_roundoff_candidates(batch)
    if not dates:
        audit["status"]="not_a_roundoff_candidate"
        return None
    recent=batch[-252:]
    raw_by_date={bar["date"]:bar for bar in raw[-252:]}
    if (len(raw_by_date)!=len(recent) or len(raw_by_date)!=len(raw[-252:])
            or list(raw_by_date)!=[bar["date"] for bar in recent]):
        audit["status"]="raw_sessions_do_not_match"
        return None
    changed={}
    evidence=[]
    for bar in recent:
        day=bar["date"]
        other=raw_by_date[day]
        open_basis=tuple(other.get(k) for k in ("close","low","high","reported_adjusted_close","volume"))
        if not all(type(v) in (int,float) and math.isfinite(v) for v in open_basis):
            audit["status"]="raw_ohlcv_or_reported_adjustment_missing"
            return None
        raw_close,raw_low,raw_high,adj,volume=open_basis
        if not (0<raw_low<=raw_close<=raw_high and adj>0 and volume>=0):
            audit["status"]="invalid_raw_ohlcv_or_adjusted_close"
            return None
        ratio=adj/raw_close
        if not (bar["close"]==adj and bar.get("volume")==volume
                and math.isclose(bar["low"],raw_low*ratio,rel_tol=1e-10)
                and math.isclose(bar["high"],raw_high*ratio,rel_tol=1e-10)):
            audit["status"]="price_scale_or_volume_conflict"
            return None
        if day not in dates:
            continue
        fixed=dict(bar)
        for endpoint,raw_endpoint in (("low",raw_low),("high",raw_high)):
            crosses=(bar[endpoint]>adj if endpoint=="low" else bar[endpoint]<adj)
            if not crosses:
                continue
            if raw_endpoint!=raw_close or bar[endpoint]!=raw_endpoint*ratio:
                audit["status"]="raw_endpoint_does_not_prove_roundoff"
                return None
            fixed[endpoint]=adj
            evidence.append({"date":day,"endpoint":endpoint,"batch_original":bar[endpoint],
                             "raw_endpoint":raw_endpoint,"raw_close":raw_close,
                             "provider_adjusted_close":adj})
        changed[day]=fixed
    result=[*batch[:-252],*(changed.get(bar["date"],bar) for bar in recent)]
    if not evaluable_recheck(result,today):
        audit["status"]="rechecked_history_still_not_evaluable"
        return None
    audit.update(status="verified_exact_adjustment_roundoff",changed_fields=evidence)
    return result


def exact_roundoff_retry_budget(gap_needed):
    """Reuse only unneeded gap slots, without raising the combined ticker cap."""
    return min(12, 18 - min(12, gap_needed))


def recover_ohlc_adjustment_roundoff(provider, ticker, expected_currency, batch, today, audit, *, chart_observations=None):
    """Re-fetch exact ticker and quote unit; never use heuristic provider repair."""
    if not isinstance(expected_currency,str) or not expected_currency:
        audit["status"]="canonical_quote_currency_missing"
        return None
    try:
        instrument=provider.Ticker(ticker)
        frame=instrument.history(period="18mo",interval="1d",auto_adjust=False,
                                 repair=False,timeout=10)
        metadata=instrument.get_history_metadata()
        _record_scan_chart_metadata(chart_observations,ticker,metadata)
        if (metadata.get("symbol")!=ticker or metadata.get("currency")!=expected_currency
                or metadata.get("instrumentType")!="EQUITY"):
            audit["status"]="provider_identity_type_or_quote_currency_conflict"
            return None
        raw=completed_sessions(dataframe_bars(frame,include_reported_adjusted_close=True),today)
        return verified_ohlc_roundoff_recovery(batch,raw,today,audit)
    except (RuntimeError,ValueError,TypeError,KeyError,AttributeError) as exc:
        audit["status"]="raw_history_exception_"+type(exc).__name__
        return None


def recovery_history(bars, today, fallback):
    """Extend only the Heartbeat history; never repair invalid older bars."""
    extended=bars[-320:]
    if len(extended)<=252 or not evaluable_recheck(extended,today,window=320):
        return fallback
    return [{**b,"close":float(b["close"]),"high":float(b["high"]),
             "low":float(b["low"]),"volume":float(b["volume"])}
            for b in extended]


def evaluable_recheck(bars, today, *, window=252, minimum_sessions=220):
    """Only a complete, fresh, ordered OHLCV series can invalidate a prior setup."""
    bars=bars[-window:]
    if len(bars)<minimum_sessions:
        return False
    previous=None
    for bar in bars:
        if not isinstance(bar,dict) or any(isinstance(bar.get(k),bool) for k in ("close","high","low","volume")):
            return False
        try:
            day=date.fromisoformat(str(bar["date"])[:10])
            close=float(bar["close"]); high=float(bar["high"]); low=float(bar["low"])
            volume=float(bar["volume"])
        except (KeyError,ValueError,TypeError,OverflowError):
            return False
        if (previous is not None and day<=previous) or not all(map(math.isfinite,(close,high,low,volume))):
            return False
        if not (0<low<=close<=high and volume>=0):
            return False
        previous=day
    return 0 <= (today-previous).days <= 7

def verified_usd_liquidity(local_turnover, currency, fx, today):
    """Normalize quoted cash turnover to USD; unresolved units/rates fail closed."""
    if isinstance(local_turnover,bool) or not isinstance(local_turnover,(int,float)) or not math.isfinite(local_turnover) or local_turnover<=0:
        return None
    if not isinstance(currency,str) or not currency.strip():
        return None
    unit=currency.strip()
    if unit=="USD":
        # The provider already quoted this cash turnover in USD. USD→USD
        # consumes no FX observation and must not depend on ECB availability.
        return local_turnover
    return _turnover_via_fx(local_turnover,unit,fx,today)


def _turnover_via_fx(local_turnover,unit,fx,today):
    """Pure dated conversion; the cap-currency hypothesis audit also uses it."""
    currency_code="GBP" if unit in ("GBP","GBp","GBX") else unit.upper()
    factor=.01 if unit in ("GBp","GBX") else 1.0
    try:
        reference=date.fromisoformat(str(fx["ecb_reference_date"])[:10])
        rates=fx["rates_to_eur"]
        # Boolean exchange rates are not observed FX evidence.
        if any(isinstance(rates[code],bool) for code in (currency_code,"USD")):
            return None
        local=float(rates[currency_code]);usd=float(rates["USD"])
    except (KeyError,ValueError,TypeError,OverflowError):
        return None
    if not 0 <= (today-reference).days <= 7 or not all(math.isfinite(x) and x>0 for x in (local,usd)):
        return None
    converted=local_turnover*factor*local/usd
    return converted if math.isfinite(converted) else None


_NATIVE_USD_LIQUIDITY="verified_native_usd_quote"
_FX_LIQUIDITY="dated_fx_conversion"


def strict_usd_turnover_eligible(usd_turnover):
    """Use the same observed USD floor for new and carried setups."""
    if type(usd_turnover) not in (int,float) or not math.isfinite(usd_turnover) or usd_turnover<5_000_000:
        return False
    return True


def strict_liquidity_diagnostics(local_turnover, currency, fx, today):
    """Apply the unchanged floor and record whether FX was actually used."""
    usd=verified_usd_liquidity(local_turnover,currency,fx,today)
    if not strict_usd_turnover_eligible(usd):
        return None
    quote=currency.strip()
    native=quote=="USD"
    evidence={"averageLocalTurnover20":local_turnover,"quoteCurrency":quote,
              "averageDollarVolume20":round(usd,2),"liquidityCurrencySource":"yahoo_fast_info",
              "liquidityUsdBasis":_NATIVE_USD_LIQUIDITY if native else _FX_LIQUIDITY}
    if not native:
        evidence["liquidityFxReferenceDate"]=fx["ecb_reference_date"]
    return evidence


def has_carried_strict_liquidity(q):
    """Accept legacy dated proof or explicit same-unit provenance."""
    amount=q.get("averageDollarVolume20")
    if not strict_usd_turnover_eligible(amount):
        return False
    basis=q.get("liquidityUsdBasis")
    if basis==_NATIVE_USD_LIQUIDITY:
        local=q.get("averageLocalTurnover20")
        return (q.get("quoteCurrency")=="USD" and q.get("liquidityCurrencySource")=="yahoo_fast_info"
                and not q.get("liquidityFxReferenceDate")
                and strict_usd_turnover_eligible(local) and round(local,2)==amount)
    return (basis in (None,_FX_LIQUIDITY) and bool(q.get("liquidityCurrencySource"))
            and bool(q.get("liquidityFxReferenceDate")))


def capitalization_currency_shadow(stocks, fx, today):
    """Audit hypothetical USD bands, not verified cap currency or eligibility."""
    def band(value):
        return ("below_minimum" if value < 300_000_000 else
                "small_caps" if value < 2_000_000_000 else "mid_large_caps")

    counts = {}
    transitions = {}
    ambiguous = {}
    seen = set()
    for row in stocks:
        if not isinstance(row, dict) or str(row.get("quote_type") or "").upper() != "EQUITY":
            continue
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        cap = row.get("market_cap")
        currency = str(row.get("currency") or "").strip()
        key = currency or "missing"
        bucket = counts.setdefault(key, {"equities": 0, "valid_cap": 0, "fx_scenario_available": 0})
        bucket["equities"] += 1
        if type(cap) not in (int, float) or not math.isfinite(cap) or cap <= 0:
            continue
        bucket["valid_cap"] += 1
        # A pence-denominated quote does not establish cap denomination.
        # Calculate both hypotheses; do not choose one without evidence.
        units = ("GBP", "GBp") if currency in ("GBp", "GBX", "GBX".lower()) else (currency,)
        scenarios = []
        for unit in units:
            code = "GBP" if unit == "GBp" else unit.upper()
            sources = fx.get("sources") or {}
            if code != "EUR" and not str(sources.get(code) or "").startswith("ECB "):
                continue
            if not str(sources.get("USD") or "").startswith("ECB "):
                continue
            normalized = _turnover_via_fx(cap, unit, fx, today)
            if normalized is not None:
                scenarios.append((unit, band(normalized)))
        if not scenarios:
            continue
        bucket["fx_scenario_available"] += 1
        if len(units) > 1:
            if len(scenarios) == 2:
                a, b = (scenario[1] for scenario in scenarios)
                transition = f"{a}|{b}"
                ambiguous[transition] = ambiguous.get(transition, 0) + 1
            continue
        transition = f"{band(cap)}->{scenarios[0][1]}"
        group = transitions.setdefault(key, {})
        group[transition] = group.get(transition, 0) + 1
    return {"research_only": True, "ranking_unchanged": True,
            "cap_currency_verified": False, "method": "quote_currency_hypothesis_not_cap_currency_evidence",
            "fx_reference_date": fx.get("ecb_reference_date"),
            "by_quote_currency": counts, "hypothetical_band_transitions": transitions,
            "pence_quote_scenarios_gbp_then_gbp_minor_unit": ambiguous}


EARLY_SETUP_POLICY_VERSION = "initial_base_lineage_v2"
# Row-level proof for carry-forward only. The public feed contract still accepts
# previously published coverage while awaiting the first scan under this check.
STRICT_BASE_LINEAGE_REVISION = "closed_range_break_v2"


def recent_verified_signals(previous:dict, scanned_tickers:list[str], now:datetime)->list[dict]:
    """Carry forward only per-ticker recently verified candidates, never stale/rechecked rows."""
    if (previous.get("schema")!="vestra_prebreakout_v1" or
        previous.get("quality_model")!="vcp_before_pivot_v3" or
        previous.get("early_setup_policy_version")!=EARLY_SETUP_POLICY_VERSION):
        return []
    try:
        generated=datetime.fromisoformat(previous["generated_at"].replace("Z","+00:00"))
        if generated.tzinfo is None or not 0 <= (now-generated).total_seconds() <= 18*3600:
            return []
    except (KeyError,AttributeError,TypeError,ValueError):
        return []
    observed=set(scanned_tickers)
    retained=[]
    for row in previous.get("signals",[]):
        if not isinstance(row,dict) or row.get("ticker") in observed:
            continue
        try:
            signal_day=date.fromisoformat(row["date"])
            verified=datetime.fromisoformat(row["scanner_verified_at"].replace("Z","+00:00"))
            if verified.tzinfo is None or not 0 <= (now-verified).total_seconds() <= 18*3600:
                continue
            q=row["quantitativeDiagnostics"]
            if (row.get("early_setup_policy_version")!=EARLY_SETUP_POLICY_VERSION or
                row.get("strict_base_lineage_revision")!=STRICT_BASE_LINEAGE_REVISION or
                row.get("source")!="yahoo:daily_ohlcv" or
                signal_day!=now.date() and (now.date()-signal_day).days not in (1,2,3) or
                not has_carried_strict_liquidity(q) or
                row.get("vcpConfirmed") is not True):
                continue
        except (KeyError,TypeError,ValueError,AttributeError):
            continue
        retained.append(row)
    return retained

def scanner_coverage_audit(previous:dict, scanned:list[str], successful:list[str], now:datetime, eligible:int, retained:list[dict], fresh:list[dict], *, eligible_tickers:set[str]|None=None)->dict:
    """24h observed OHLCV coverage; attempted names never count as successful."""
    horizon=24*3600
    old={}
    if previous.get("schema")=="vestra_prebreakout_v1":
        for item in previous.get("coverage_observations_24h",[]):
            if not isinstance(item,dict) or not isinstance(item.get("ticker"),str):
                continue
            try:
                verified=datetime.fromisoformat(item["verified_at"].replace("Z","+00:00"))
                if verified.tzinfo is not None and 0 <= (now-verified).total_seconds() <= horizon:
                    old[item["ticker"]]=verified
            except (KeyError,AttributeError,TypeError,ValueError):
                continue
    prior_verified=set(old)
    successful_distinct=set(successful)
    fresh_verified=successful_distinct-prior_verified
    repeat_verified=successful_distinct&prior_verified
    for ticker in successful_distinct:
        old[ticker]=now
    seen=set(scanned)
    previous_rows=previous.get("signals",[]) if isinstance(previous.get("signals"),list) else []
    prior={r["ticker"]:r for r in previous_rows if isinstance(r,dict) and isinstance(r.get("ticker"),str)}
    present={r["ticker"] for r in retained+fresh if isinstance(r,dict) and isinstance(r.get("ticker"),str)}
    invalidated=sum(t in seen and t not in present for t in prior)
    expired=sum(t not in seen and t not in present for t in prior)
    # Count only observed tickers in the current eligible universe for a
    # percentage. Keep the rolling observations unfiltered for audit/history.
    current_verified = len(set(old) & eligible_tickers) if eligible_tickers is not None else len(old)
    outside_current = len(old) - current_verified
    if eligible_tickers is not None and len(eligible_tickers) != eligible:
        raise ValueError("eligible universe and ticker identities disagree")
    return {"window_hours":24,"distinct_ohlcv_tickers":len(old),
            "current_eligible_verified_distinct":current_verified,
            "outside_current_universe_distinct":outside_current,
            "slot_verified_distinct":len(successful_distinct),
            "slot_new_verified_24h":len(fresh_verified),
            "slot_repeat_verified_24h":len(repeat_verified),
            "slot_repeat_verified_pct":round(100*len(repeat_verified)/len(successful_distinct),2) if successful_distinct else None,
            "eligible_universe":eligible,
            "coverage_pct":round(100*current_verified/eligible,2) if eligible else None,
            "rechecked_removed":invalidated,"not_rechecked_removed":expired,
            "definitions":"OHLCV coverage is observed, not eligible signal coverage; removed counts are previous published rows absent in this scan",
            "observations":[{"ticker":t,"verified_at":v.isoformat()} for t,v in sorted(old.items())]}

def earnings_event_diagnostic(path:Path, as_of:date, tickers:list[str])->dict:
    """Unknown future coverage is not a clean earnings risk gate."""
    result={"status":"unavailable","future_events_in_feed":0,"candidates_with_upcoming_10d":0,
            "candidates_with_no_known_event":None,"interpretation":"unknown_not_clear",
            "source":"earnings-latest.json","date_basis":"provider_listed_not_issuer_confirmed"}
    rows=read_fresh_earnings_overlay(path, as_of)
    if rows is None:
        return result
    future={};future_total=0
    for item in rows:
        if not isinstance(item,dict) or not isinstance(item.get("ticker"),str) or not item["ticker"]:
            continue
        try: day=date.fromisoformat(str(item["analyst_next_earnings_date"])[:10])
        except (KeyError,ValueError,TypeError): continue
        if day<as_of: continue
        future_total+=1
        if (day-as_of).days<=10:
            ticker=item["ticker"];future[ticker]=min(day,future.get(ticker,day))
    if not future_total:
        return {**result,"status":"no_future_event_coverage"}
    known={t:future[t].isoformat() for t in tickers if t in future}
    return {**result,"status":"partial_calendar_evidence","future_events_in_feed":future_total,
            "candidates_with_upcoming_10d":len(known),"upcoming_dates":known,
            "interpretation":"not_listed_does_not_mean_clear"}

def _record_scan_chart_metadata(observations, ticker, metadata, currency=None):
    """Record only complete same-scan observations; contradictions stay unknown."""
    if observations is None or not isinstance(metadata,Mapping):
        return
    # yfinance >=1.9 returns a lazy HistoryMetadata Mapping, not dict.
    # Read only these base fields. Enumerating/copying the entire mapping
    # can materialize tradingPeriods and make an unwanted intraday request.
    keys=("symbol","currency","instrumentType","exchangeName")
    try:
        value={key:metadata.get(key) for key in keys}
    except (RuntimeError,ValueError,TypeError,KeyError,AttributeError):
        return
    if not all(isinstance(field,str) and field for field in value.values()):
        return
    if currency is not None and value["currency"]!=currency:
        observations[ticker]=None
    elif ticker not in observations:
        observations[ticker]=value
    elif observations[ticker]!=value:
        observations[ticker]=None


def safe_quote_currency(provider, ticker, *, chart_observations=None):
    """Keep the original lookup; identity research may only read its local cache."""
    try:
        instrument=provider.Ticker(ticker)
        currency=instrument.fast_info.get("currency")
    except Exception:
        return None
    if chart_observations is not None and isinstance(currency,str) and currency:
        try:
            # FastInfo's currency accessor already obtains chart metadata. Do
            # not invoke a lazy accessor or another provider request here.
            history=vars(instrument).get("_price_history")
            metadata=vars(history).get("_history_metadata") if history is not None else None
            _record_scan_chart_metadata(chart_observations,ticker,metadata,currency)
        except (AttributeError,TypeError):
            pass  # A provider layout change reduces evidence, never scanning coverage.
    return currency


def batch_has_no_usable_close(data, group, *, close_field="Close"):
    """Detect a provider-wide empty/NaN response, not missing individual tickers.

    A successful HTTP/download return does not mean Yahoo supplied valid
    OHLCV. Check every requested ticker before accepting the batch; never
    impute or discard partially missing ticker histories here.
    """
    if data is None or getattr(data, "empty", True):
        return True
    for ticker in group:
        try:
            frame = single_ticker_ohlcv_frame(data, ticker)
            closes = frame[close_field]
            for value in closes:
                try:
                    if not isinstance(value, bool) and math.isfinite(float(value)) and float(value) > 0:
                        return False
                except (TypeError, ValueError, OverflowError):
                    continue
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return True


def fetch_ohlcv_batch(provider, group, *, same_response_exact=False):
    """Retry provider-wide empty/NaN data as well as raised exceptions.

    After two failures mark the *batch unobserved*, never a technical rejection.
    Individual malformed histories remain subject to strict scan_bars checks.
    """
    failures=[]
    for attempt in range(2):
        try:
            data=provider.download(group,period="18mo",interval="1d",group_by="ticker",
                                   auto_adjust=not same_response_exact,threads=False,progress=False,timeout=25,
                                   **({"repair":False,"actions":True} if same_response_exact else {}))
            if batch_has_no_usable_close(data, group, close_field="Adj Close" if same_response_exact else "Close"):
                failures.append("provider_batch_without_usable_close")
                continue
            return data,len(failures)
        except Exception as exc:
            failures.append(type(exc).__name__)
    raise RuntimeError('ohlcv_batch_failed_after_retry:'+','.join(failures))

def recover_independent_history(provider, ticker, bars, today, audit, *, same_response_exact=False, listing_start=None):
    """Try separate single-symbol history path if batch download cannot recover.
    
    Both routes use the same adjusted daily price basis. Acceptance still
    requires complete history and agreement with every observed batch bar.
    """
    for route in ("download", "ticker_history"):
        try:
            if route == "download":
                data,_=fetch_ohlcv_batch(provider,[ticker],same_response_exact=same_response_exact)
                frame=single_ticker_ohlcv_frame(data,ticker)
            else:
                frame=provider.Ticker(ticker).history(
                    period="18mo",interval="1d",auto_adjust=not same_response_exact,
                    repair=False,timeout=10)
            if same_response_exact:
                from same_response_ohlcv import adjusted_from_raw_bars,split_basis_conflicts
                raw=completed_sessions(dataframe_bars(frame,include_reported_adjusted_close=True),today)
                if listing_start is not None:raw=[bar for bar in raw if bar["date"]>=listing_start]
                if split_basis_conflicts(raw[-320:]):
                    audit["rejection_reason"]="explicit_split_basis_conflict"
                    return None
                rows,_=adjusted_from_raw_bars(raw)
            else:
                rows=dataframe_bars(frame)
            replacement=completed_sessions(rows,today)
            if listing_start is not None:replacement=[bar for bar in replacement if bar["date"]>=listing_start]
            replacement,_=trim_leading_provider_padding(replacement)
            replacement,_=trim_trailing_provider_padding(replacement)
            result=verified_standalone_recovery(bars,replacement,today,audit=audit)
            if result is not None:
                audit["verified_route"]=route
                return result
            # A contradiction is evidence, not a reason to shop for a
            # different answer. Only an unusable independent history permits retry.
            if audit.get("rejection_reason")!="independent_history_not_evaluable":
                return None
        except (RuntimeError,ValueError,TypeError,KeyError,AttributeError) as exc:
            audit["rejection_reason"]="standalone_exception_"+type(exc).__name__
    return None

def exact_raw_calendar_overlap(original, replacement, audit):
    """A missing session may be recovered only as a complete new raw response.

    Never blend a revised adjustment, volume or even a single priced candle
    into the original history. Preserve the later response's exact basis.
    """
    fields=("open","high","low","close","volume","reported_adjusted_close")
    def valid(row):
        return (all(type(row.get(k)) in (int,float) and math.isfinite(row[k])
                    for k in fields) and
                0<row["low"]<=min(row["open"],row["close"])<=max(row["open"],row["close"])<=row["high"]
                and row["volume"]>=0 and row["reported_adjusted_close"]>0)
    def ordered(rows):
        dates=[r["date"] for r in rows]
        return bool(dates) and dates==sorted(set(dates)) and all(date.fromisoformat(d).isoformat()==d for d in dates)
    def reject(reason):
        audit["reason"]=reason
        return False
    if not ordered(original) or not ordered(replacement):
        return reject("unordered_or_duplicate_raw_dates")
    if not all(valid(r) for r in replacement):
        return reject("replacement_invalid_raw_candle")
    observed={}
    for row in original:
        if all(row.get(k) is None for k in fields):continue
        if not valid(row):return reject("original_partial_or_invalid_raw_candle")
        observed[row["date"]]=row
    later={r["date"]:r for r in replacement}
    if len(observed)<220 or not observed.keys()<=later.keys():
        return reject("insufficient_exact_overlap")
    if any(any(old[k]!=later[day][k] for k in fields) for day,old in observed.items()):
        return reject("raw_price_volume_or_adjustment_conflict")
    missing=sorted(day for day in later.keys()-observed.keys() if day>=min(observed))
    if not missing:return reject("no_new_observed_session")
    audit.update(raw_overlap_sessions=len(observed),recovered_sessions=missing)
    return True


def recover_known_us_calendar(provider,ticker,canonical,directory,original,now,audit,*,listing_start=None):
    """Single exact-identity request, using the existing daily retry capacity."""
    from prebreakout_session_integrity import session_integrity
    from prebreakout_listing_class import verified_directory_calendar_listing
    from same_response_ohlcv import adjusted_from_raw_bars,split_basis_conflicts
    listing=directory.lookup(ticker)
    exchange=listing.get("exchange") if isinstance(listing,dict) else None
    if not verified_directory_calendar_listing(listing,ticker,exchange,now):
        audit["reason"]="directory_identity_unverified"
        return None
    try:
        instrument=provider.Ticker(ticker)
        frame=instrument.history(period="18mo",interval="1d",auto_adjust=False,
                                  repair=False,keepna=True,timeout=10)
        md=instrument.history_metadata
        quote={k:md.get(k) for k in ("symbol","currency","instrumentType","exchangeName")}
        if quote!={"symbol":ticker,"currency":"USD","instrumentType":"EQUITY","exchangeName":exchange}:
            audit["reason"]="provider_identity_conflict"
            return None
        response=dataframe_bars(frame,include_reported_adjusted_close=True,include_open=True)
        if listing_start is not None:response=[r for r in response if r["date"]>=listing_start]
        raw=completed_sessions(response,now.date())
        raw,_=trim_leading_provider_padding(raw)
        raw,_=trim_trailing_provider_padding(raw)
        if split_basis_conflicts(raw[-320:]):
            audit["reason"]="explicit_split_basis_conflict"
            return None
        if not exact_raw_calendar_overlap(original,raw,audit):
            return None
        adjusted,corrections=adjusted_from_raw_bars(raw)
        if (not evaluable_recheck(adjusted,now.date()) or
                session_integrity(adjusted,ticker,canonical,directory,now)!="known_us_sessions_complete"):
            audit["reason"]="replacement_incomplete_known_us_sessions"
            return None
        session_rows,_=adjusted_from_raw_bars(response[-8:])
        audit.update(verified=True,reason="verified_complete_same_response",provider_quote=quote,
                     exact_endpoint_corrections=len(corrections))
        return raw[-320:],adjusted,session_rows,corrections,quote
    except (RuntimeError,ValueError,TypeError,KeyError,AttributeError) as exc:
        audit["reason"]="calendar_recheck_"+type(exc).__name__
        return None


def provider_calendar_batches(tickers, batch_size=15):
    """Avoid mixing Yahoo quoted-suffix calendars within a batch outer join.

    A suffix is only a calendar proxy, not verified exchange evidence.
    The strict per-ticker OHLCV checks remain unchanged.
    """
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("invalid OHLCV batch size")
    cohorts={}
    for ticker in tickers:
        suffix=ticker.rpartition(".")[2] if "." in ticker else ""
        cohorts.setdefault(suffix,[]).append(ticker)
    return [members[start:start+batch_size]
            for members in cohorts.values()
            for start in range(0,len(members),batch_size)]


def slot_ohlcv_integrity_audit(attempted, first_rejections):
    """Count first hard bar-integrity exclusions, with all attempted rows as denominator."""
    hard_reasons=("invalid_ohlcv_or_date","nonfinite_ohlc","inconsistent_ohlc",
                  "duplicate_or_out_of_order_sessions")
    by_reason={reason:first_rejections.get(reason,0) for reason in hard_reasons}
    hard_invalid=sum(by_reason.values())
    pct=lambda rows: round(100*rows/attempted,2) if attempted else None
    # Keep historical invalid-or-missing field and its alert contract. The
    # broader count is separate; unobserved, short and stale are not corrupt bars.
    legacy_pct=pct(by_reason["invalid_ohlcv_or_date"])
    legacy_alert=legacy_pct is not None and legacy_pct>10
    return {"hard_invalid_ohlcv_slot_rows":hard_invalid,
            "hard_invalid_ohlcv_slot_pct":pct(hard_invalid),
            "hard_invalid_ohlcv_first_rejection_counts":by_reason,
            "hard_invalid_ohlcv_denominator":"attempted_slot_tickers",
            "invalid_ohlcv_slot_pct":legacy_pct,
            "ohlcv_integrity_alert":legacy_alert,
            "ohlcv_integrity_alert_reason":(
                "more_than_10_pct_invalid_ohlcv_in_current_slot" if legacy_alert else None)}


def slot_quality_audit(telemetry:dict, coverage:dict)->dict:
    """Assess observed scan quality, never claim complete coverage from capacity."""
    attempted=telemetry["rows_attempted"]
    evaluable=telemetry["rows_evaluable"]
    missing=telemetry["rows_without_ohlcv"]
    processing=telemetry["rows_with_processing_error"]
    failed=telemetry["batches_failed"]
    count=telemetry["batches_attempted"]
    unique=coverage.get("distinct_ohlcv_tickers",0)
    universe=coverage.get("eligible_universe",0)
    if not all(type(x) is int and x>=0 for x in
               (attempted,evaluable,missing,processing,failed,count,unique,universe)):
        raise ValueError("invalid scanner telemetry")
    if evaluable>attempted or missing>attempted or failed>count:
        raise ValueError("inconsistent scanner telemetry")
    current=coverage.get("current_eligible_verified_distinct",unique)
    if type(current) is not int or current<0 or (universe and current>universe):
        raise ValueError("invalid current universe coverage")
    full=bool(universe and current==universe)
    return {"status":"full_observed_24h" if full else "partial_observed_24h",
            "observed_24h_coverage_pct":coverage.get("coverage_pct"),
            "full_universe_verified":full,
            "slot_evaluable_pct":round(100*evaluable/attempted,2) if attempted else None,
            "slot_missing_ohlcv":missing,"slot_processing_errors":processing,
            "slot_failed_batches":failed,
            "interpretation":"observed_data_only_not_a_quality_or_edge_forecast"}


def relative_strength_shadow(bars, benchmark):
    """Matched daily sessions only; SPY comparison is not FX/sector adjusted."""
    result = {"benchmark":"SPY","research_only":True,"currency_adjusted":False,
              "sector_adjusted":False,"return20_relative_pct":None,"return60_relative_pct":None}
    if not bars or not benchmark:
        return result
    for window in (20,60):
        a,b = bars[-window-1:],benchmark[-window-1:]
        if len(a)!=window+1 or len(b)!=window+1:
            continue
        if [r["date"] for r in a]!=[r["date"] for r in b]:
            continue
        try:
            values = [float(r["close"]) for r in a+b]
            if not all(math.isfinite(v) and v>0 for v in values):
                continue
            if any(x["date"]>=y["date"] for x,y in zip(a,a[1:])):
                continue
            result[f"return{window}_relative_pct"] = round(100*((values[window]/values[0])/(values[-1]/values[window+1])-1),4)
        except (ValueError,TypeError,KeyError,OverflowError):
            continue
    return result


def anticipatory_geometry(bars):
    """Geometry first, independent of MA/volume/ATR. Shared v1 definition."""
    n=len(bars)
    c=[b["close"] for b in bars]
    choices=[]
    rejected={}
    for span in (80,100,120,150,180,220,240):
        if n<span+20:continue
        base=bars[-span:]
        reference=base[:-20]
        pivot=max(b["high"] for b in reference)
        floor=min(b["low"] for b in base)
        if not 0<floor<pivot or pivot/floor-1>.35:
            rejected[str(span)]="base_width"
            continue
        if any(b["high"]>=pivot for b in base[-20:]):
            rejected[str(span)]="recent_pivot_touch"
            continue
        distance=100*(pivot/c[-1]-1)
        if not 0<distance<=12:
            rejected[str(span)]="pivot_distance"
            continue
        if (c[-1]-floor)/(pivot-floor)<.65:
            rejected[str(span)]="base_position"
            continue
        if any(bars[i]["close"]>max(b["high"] for b in bars[i-40:i]) for i in range(n-20,n)):
            rejected[str(span)]="recent_local_breakout"
            continue
        recent=base[-20:]
        previous=base[-60:-20]
        recent_width=max(b["high"] for b in recent)/min(b["low"] for b in recent)-1
        previous_width=max(b["high"] for b in previous)/min(b["low"] for b in previous)-1
        if not 0<recent_width<=.8*previous_width:
            rejected[str(span)]="range_contraction"
            continue
        choices.append((span,pivot,distance,100*(pivot/floor-1),100*recent_width))
    return choices,rejected


def anticipatory_geometry_shadow(bars, technical):
    """Predeclared alternative for prospective research, never a live signal."""
    if len(bars)<220:
        return {"status":"unavailable","reason":"insufficient_history"}
    bars=bars[-300:]
    choices,rejected=anticipatory_geometry(bars)
    result={"policy":"geometry_first_v1","research_only":True,"probability":None,
            "status":"measured","geometry_pass":bool(choices),"window_rejections":rejected,
            "eligible_windows":[x[0] for x in choices],"alternative_pass":False}
    if not choices:return result
    span,pivot,distance,width,recent_width=choices[-1]
    result.update(base_sessions=span,pivot=pivot,close=bars[-1]["close"],
                  distance_pct=round(distance,3),base_width_pct=round(width,3),
                  recent_width_pct=round(recent_width,3),last_session=str(bars[-1]["date"]))
    atr,obv,cmf,vr=(technical.get(k) for k in ("atr14_to_prior46","normalized_obv_change20","chaikin_money_flow20","volume9_to_prior40"))
    complete=all(type(v) in (float,int) and math.isfinite(v) for v in (atr,obv,cmf,vr))
    volume_complete=all(type(b.get("volume")) in (float,int) and math.isfinite(b["volume"]) and b["volume"]>0 for b in bars[-80:])
    c=[b["close"] for b in bars]
    checks={"features_complete":complete,"volume_complete":volume_complete,
            "price_above_ma50":c[-1]>sum(c[-50:])/50,
            "ma150_not_falling_materially":sum(c[-150:])/sum(c[-170:-20])>=.98,
            "recent_extension_pass":c[-1]/c[-21]-1<=.15}
    if complete:
        checks.update(atr_not_expanding=0<atr<=1,
                      accumulation_evidence=(0<obv<=1 and -.05<=cmf<=1) or (0<cmf<=1 and -.05<=obv<=1),
                      volume_not_expanding=0<vr<=1)
    result["checks"]=checks
    result["alternative_pass"]=all(checks.values())
    return result


def watch_base_evidence(bars, watch, closed_before):
    """Freeze this Watch's actual pivot and check its entire selected base."""
    evidence={"schema":"vestra_watch_pre_pivot_evidence_v1",
              "state":"anchor_conflict","research_only":True}
    span=watch.get("base_sessions")
    if type(span) is not int or span not in (80,100,120,150,180,220,240) or len(bars)<span:
        return evidence
    # Match the existing canonical rolling-40 breakout detector. A missing
    # reference or volume cannot silently become proof of zero past breaks.
    sample=bars[-(span+41):]
    base_start=len(sample)-span
    clean=[]
    try:
        for bar in sample:
            d=date.fromisoformat(str(bar["date"]))
            close,high,low=(bar[k] for k in ("close","high","low"))
            if (d>=closed_before or (clean and d<=clean[-1]["day"])
                    or not all(type(v) in (int,float) and math.isfinite(v) for v in (close,high,low))
                    or not 0<low<=close<=high):
                return evidence
            volume=bar.get("volume")
            if type(volume) not in (int,float) or not math.isfinite(volume) or volume<0:volume=None
            clean.append({"day":d,"close":close,"high":high,"low":low,"volume":volume})
        base=clean[base_start:]
        pivot=max(bar["high"] for bar in base[:-20])
        session=base[-1]["day"].isoformat()
        close=base[-1]["close"]
        if (session!=watch.get("last_session") or close!=watch.get("close")
                or pivot!=watch.get("pivot") or any(bar["high"]>=pivot for bar in base[-20:])):
            return evidence
    except (KeyError,ValueError,TypeError,OverflowError):
        return evidence
    price_breaks=closed_range_breakouts(clean,max(41,base_start,len(clean)-60),len(clean))
    confirmed=historical_breakout_dates(clean,base_start,len(clean))
    complete=base_start>=41 and all(bar["volume"] is not None and bar["volume"]>0 for bar in clean)
    state=("confirmed_prior_breakout" if confirmed else
           "verified_pre_pivot" if complete else "incomplete_prior_breakout_history")
    snapshot=[[b["day"].isoformat(),b["close"],b["high"],b["low"],b["volume"]] for b in clean]
    return {**evidence,"state":state,"base_sessions":span,"base_start_session":base[0]["day"].isoformat(),
            "observed_session":session,"adjusted_close":close,"adjusted_pivot":pivot,
            "basis":"yahoo_auto_adjusted_daily_ohlcv_at_capture",
            "closed_bar_sha256":hashlib.sha256(json.dumps(snapshot,separators=(",",":"),allow_nan=False)
                                              .encode("utf-8")).hexdigest(),
            "history_sessions":len(clean),"reference_lookback_sessions":40,
            "prior_breakout_history_complete":complete,"confirmed_breakout_sessions":confirmed,
            "initial_watch_lineage_policy":"no_recent_closed_range_break_v1",
            "initial_watch_price_breakouts":price_breaks,
            "corporate_action_adjustment_verified":False}


def dated_internal_swing_proof(bars, watch, proof):
    """Distinguish a 20-day internal swing from a break of an already dated cap.

    Only useful for a fresh first SMA150 close. Never excuse a 40-day move
    after cap establishment, a volume-confirmed break, or a cap inferred
    retrospectively after the internal swing.
    """
    try:
        if (proof["state"]!="verified_pre_pivot" or proof["prior_breakout_history_complete"] is not True
                or proof["confirmed_breakout_sessions"]!=[] or not proof["initial_watch_price_breakouts"]):
            return None
        span=watch["base_sessions"]
        clean=[{**b,"day":date.fromisoformat(b["date"])} for b in bars[-(span+41):]]
        base=clean[41:]
        pivot=watch["pivot"]
        cap=next(b for b in base[:-20] if b["high"]==pivot)
        after_cap=closed_range_breakouts(clean,clean.index(cap)+1,len(clean))
        recent=proof["initial_watch_price_breakouts"]
        if (not after_cap or not all(r["reference_sessions"]==20 and
                cap["date"]<r["session"] and 0<r["resistance"]<r["adjusted_close"]<pivot for r in after_cap)
                or not all(r in after_cap for r in recent)):
            return None
        return {"policy":"dated_cap_internal_20day_swing_v1","cap_session":cap["date"],
                "adjusted_cap":pivot,"after_cap_price_breakouts":after_cap,"research_only":True}
    except (KeyError,ValueError,TypeError,StopIteration,IndexError):
        return None


def geometry_first_lineage_valid(row):
    """Old strict proof unchanged; dated internal swings only at a true first turn."""
    proof=row.get("watch_base_evidence") or {}
    if proof.get("state")!="verified_pre_pivot" or proof.get("prior_breakout_history_complete") is not True or proof.get("confirmed_breakout_sessions")!=[]:
        return False
    recent=proof.get("initial_watch_price_breakouts")
    minor=row.get("dated_internal_swing_proof")
    if recent==[]:return minor is None
    if not isinstance(recent,list) or not recent or not isinstance(minor,dict):return False
    try:
        cap=date.fromisoformat(minor["cap_session"]);base=date.fromisoformat(proof["base_start_session"]);last=date.fromisoformat(row["last_session"])
        after=minor["after_cap_price_breakouts"]; pivot=row["pivot"]
        mat=row["maturity"]
        prior=row["prior_ma50_slope5_pct"]
        return (minor["policy"]=="dated_cap_internal_20day_swing_v1" and minor["research_only"] is True
                and base<=cap<last and minor["adjusted_cap"]==pivot
                and isinstance(after,list) and bool(after) and all(r in after for r in recent)
                and all(r["reference_sessions"]==20 and cap<date.fromisoformat(r["session"])<=last
                    and 0<r["resistance"]<r["adjusted_close"]<pivot for r in after)
                and row["stage"]=="fresh_sma150_reclaim" and type(row["sma150_cross_age_sessions"]) is int
                and row["sma150_cross_age_sessions"]==0 and type(prior) in (float,int) and math.isfinite(prior) and prior<=0
                and row["ma50_slope5_pct"]>0 and mat["ma50_rising"] is True
                and (mat["ma150_rising"] is True or mat["ma150_improving"] is True)
                and mat["volatility_contracting"] is True and mat["accumulation"] is True)
    except (KeyError,ValueError,TypeError,AttributeError):return False


def select_geometry_watch_base(bars, watch, closed_before):
    """Prefer the original longest base; allow only a verified distinct reset."""
    proof=watch_base_evidence(bars,watch,closed_before)
    if proof["state"]!="confirmed_prior_breakout" or proof.get("prior_breakout_history_complete") is not True:
        return watch,proof
    try:
        last_breakout=max(date.fromisoformat(x) for x in proof["confirmed_breakout_sessions"])
        choices,_=anticipatory_geometry(bars[-300:])
        # An alternative cannot crop a rupture out of its own warm-up. It
        # must contain the same independently validated 41-bar reference
        # entirely after the original base's last volume-confirmed breakout.
        for span,pivot,distance,width,recent_width in reversed(choices):
            if span>=watch["base_sessions"] or span not in watch["eligible_windows"]:
                continue
            reset_index=len(bars)-span-41
            if reset_index<0:
                continue
            reset=date.fromisoformat(bars[reset_index]["date"])
            if reset<=last_breakout:
                continue
            alternative={**watch,"base_sessions":span,"pivot":pivot,
                "distance_pct":round(distance,3),"base_width_pct":round(width,3),
                "recent_width_pct":round(recent_width,3)}
            verified=watch_base_evidence(bars,alternative,closed_before)
            if verified["state"]!="verified_pre_pivot":
                continue
            alternative["new_base_after_confirmed_breakout"]={
                "policy":"verified_41_closed_bar_reset_after_previous_base_breakout",
                "original_longer_base_evidence":proof,
                "reset_start_session":reset.isoformat(),"reset_sessions":41,
                "last_prior_breakout_session":last_breakout.isoformat(),
                "research_only":True}
            return alternative,verified
    except (KeyError,ValueError,TypeError,OverflowError):
        pass
    return watch,proof


def geometry_watch_benchmark_identity(ticker, canonical_row, quote_currency, source_index_sha256,
                                      chart_metadata):
    """Freeze the independently observed USD unit and exact index identity."""
    if (not isinstance(canonical_row,dict) or canonical_row.get("ticker")!=ticker
            or canonical_row.get("quote_type")!="EQUITY" or canonical_row.get("region")!="United States"
            or canonical_row.get("currency")!="USD" or quote_currency!="USD"
            or not isinstance(chart_metadata,dict) or chart_metadata.get("symbol")!=ticker
            or chart_metadata.get("currency")!="USD" or chart_metadata.get("instrumentType")!="EQUITY"
            or chart_metadata.get("exchangeName") not in ("NYQ","NMS","NGM","NCM","ASE","PCX","BTS")
            or not isinstance(source_index_sha256,str) or len(source_index_sha256)!=64
            or any(c not in "0123456789abcdef" for c in source_index_sha256)):
        return None
    return {"policy":"geometry_watch_us_usd_broad_market_v1","ticker":ticker,
            "benchmark":"SPY","quote_currency":"USD","quote_type":"EQUITY",
            "canonical_region":"United States","source_index_sha256":source_index_sha256,
            "provider_chart_listing_exchange":chart_metadata["exchangeName"],
            "price_basis":"yahoo_auto_adjusted_daily_close"}


def prospective_spy_identity(ticker, canonical_row, quote_currency, digest, chart_metadata,
                             directory, now):
    from prebreakout_listing_class import issuer_filing_evidence, verified_directory_common_stock_declaration, reviewed_retired_listing
    from equity_fund_identity import verified_fund_identity, verified_warrant_identity
    from prebreakout_blank_check_identity import verified_blank_check_identity
    if (directory is None or verified_fund_identity(ticker,canonical_row,now.date())
        or verified_warrant_identity(ticker,canonical_row,now.date())
        or verified_blank_check_identity(ticker,canonical_row,now.date())
        or reviewed_retired_listing(ticker,canonical_row,now.date()) or not isinstance(canonical_row,dict)
        or canonical_row.get("ticker")!=ticker or canonical_row.get("quote_type")!="EQUITY"
        or canonical_row.get("region")!="United States" or canonical_row.get("currency")!="USD"):
        return None,None
    listing=directory.lookup(ticker)
    issuer=issuer_filing_evidence(listing,ticker,now)
    if issuer is not None:
        consistency=("directory_issuer_conflict" if
            listing.get("security_class")=="directory_declares_common_stock"
            and issuer["security_class"]!="common_stock" else "consistent_with_issuer_filing")
        listing={**listing,"issuer_filing_evidence":issuer,"listing_class_consistency":consistency}
    identity=geometry_watch_benchmark_identity(ticker,canonical_row,quote_currency,digest,chart_metadata)
    if (identity is None or issuer is None or issuer["security_class"]!="common_stock"
        or not verified_directory_common_stock_declaration(
        listing,ticker,identity["provider_chart_listing_exchange"],now)):
        return None,listing
    return {**identity,"policy":"geometry_watch_us_usd_broad_market_v2",
            "listing_class_evidence":listing,"issuer_domicile_verified":False},listing


def freeze_joint_outcome_benchmark_identities(rows, canonical_rows, chart_observations, digest, now,
                                               *, directory=None):
    """Archive identity for eligible geometry/MA candidates and same-slot controls only."""
    from prebreakout_joint_outcome_forward import matching_key
    from prebreakout_ma_geometry_forward import asof_activity_quality

    def key_and_role(row):
        anchor=row.get("asof_base_price_anchor")
        major=row.get("ma_structure_shadow")
        geometry=row.get("geometry_shadow")
        lineage=row.get("research_prebreakout_lineage")
        if (row.get("evaluable") is not True
            or not all(isinstance(v,dict) for v in (anchor,major,geometry,lineage))):
            return None, None
        shape=(geometry.get("base_width_pass"),geometry.get("contractions_pass"))
        if (any(type(v) is not bool for v in shape)
            or major.get("status")!="measured" or major.get("all_pass") is not True
            or major.get("research_only_no_eligibility_or_score_effect") is not True
            or major.get("price_order_pass") is not True or major.get("three_slopes_rising") is not True
            or anchor.get("schema")!="vestra_prebreakout_asof_base_anchor_v1"
            or anchor.get("window_bars")!=40 or anchor.get("reference_bars")!=39
            or anchor.get("historical_adjustment_factor_verified") is not False
            or anchor.get("research_only_no_eligibility_or_score_effect") is not True
            or anchor.get("session")!=row.get("last_session")):
            return None, None
        try:
            session=date.fromisoformat(row["last_session"])
        except (TypeError,KeyError,ValueError):
            return None, None
        if session>now.date():
            return None, None
        key=matching_key({"observed_at":now.isoformat(),"signal_session":session.isoformat(),
            "signalClose":anchor.get("adjusted_close"),"resistance":anchor.get("adjusted_pivot_high"),
            "unbroken_at_capture":lineage.get("unbroken_prebreakout_position"),
            "activity_quality_at_capture":asof_activity_quality(row)})
        if key is None:
            return None, None
        if all(shape):
            return (key,"candidate") if row.get("first_rejection")=="passed_structural_gates" else (None,None)
        return key,"control"

    classified=[(row,*key_and_role(row)) for row in rows]
    candidate_keys={key for _,key,role in classified if role=="candidate"}
    tally={"candidate_rows":0,"same_slot_control_rows":0,"candidate_identities_frozen":0,
           "control_identities_frozen":0,"extra_provider_requests":0}
    for row,key,role in classified:
        if role is None or (role=="control" and key not in candidate_keys):
            continue
        tally["candidate_rows" if role=="candidate" else "same_slot_control_rows"]+=1
        ticker=row.get("ticker")
        match=chart_observations.get(ticker)
        quote_currency=match.get("currency") if isinstance(match,dict) else None
        certified,listing=prospective_spy_identity(
            ticker,canonical_rows.get(ticker),quote_currency,digest,match,directory,now)
        if listing is not None:
            row["prebreakout_validation_benchmark_listing_class"]=listing
        row["prebreakout_validation_benchmark_identity_status"]=(
            "verified_same_slot" if certified is not None else "unverified_same_slot")
        if certified is not None:
            row["prebreakout_validation_benchmark_identity"]=certified
            tally[role+"_identities_frozen"]+=1
    return tally


def geometry_watch_quality(shadow, technical, relative, turnover_usd, group):
    """Research watch only; ordinal evidence, never a calibrated probability."""
    if shadow.get("alternative_pass") is not True:
        return None
    if group not in ("small_caps","mid_large_caps"):
        return None
    floor=1_000_000 if group=="small_caps" else 5_000_000
    if type(turnover_usd) not in (int,float) or not math.isfinite(turnover_usd) or turnover_usd<floor:
        return None
    obv=technical.get("normalized_obv_change20")
    cmf=technical.get("chaikin_money_flow20")
    atr=technical.get("atr14_to_prior46")
    rv=technical.get("realized_vol10_to_vol40")
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (obv,cmf,atr,rv)):
        return None
    # Fixed exploratory categories, not fitted to realized future returns.
    accumulation=("concordant" if obv>=.10 and cmf>=.05 else
                  "one_sided" if obv>=.10 or cmf>=.05 else "marginal")
    rs=relative.get("return20_relative_pct")
    return {**shadow,"policy":"geometry_watch_v1","status":"observed",
            "unbroken_recent_pivot":True,"usd_turnover20":round(turnover_usd,2),
            "cap_group_index_units":group,"atr_ratio":atr,"realized_vol_ratio":rv,
            "obv":obv,"cmf":cmf,"accumulation_strength":accumulation,
            "relative_strength_pct":rs if type(rs) in (int,float) and math.isfinite(rs) else None,
            "quality_policy":"ordinal_experimental_not_calibrated",
            "risk_gate":"unknown"}


def anticipatory_base(bars, technical, relative):
    """Separate experimental early-base radar on validated closed bars."""
    def reject(reason):
        return {"status":"rejected","reason":reason}
    if len(bars)<220:
        return reject("insufficient_history")
    bars=bars[-300:]
    c=[b["close"] for b in bars]
    if not all(type(b.get("volume")) in (int,float) and math.isfinite(b["volume"]) and b["volume"]>0 for b in bars[-80:]):
        return reject("volume_history_incomplete")
    def ma(end,span):
        return sum(c[end-span:end])/span
    n=len(c)
    if not (c[-1]>ma(n,50) and ma(n,50)>ma(n-10,50) and ma(n,150)>=ma(n-20,150)):
        return reject("trend_transition")
    atr,obv,cmf,vr=(technical.get(k) for k in ("atr14_to_prior46","normalized_obv_change20","chaikin_money_flow20","volume9_to_prior40"))
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (atr,obv,cmf,vr)):
        return reject("missing_accumulation_evidence")
    if not (0<atr<=.85 and 0<obv<=1 and 0<cmf<=1 and 0<vr<=.9):
        return reject("compression_or_accumulation")
    if c[-1]/c[-21]-1>.15:
        return reject("recent_extension")
    choices,_=anticipatory_geometry(bars)
    if not choices:return reject("no_unbroken_contracting_base")
    span,pivot,distance,width,recent_width=choices[-1]
    rs=relative.get("return20_relative_pct")
    return {"status":"observed","policy":"anticipatory_base_v1","research_only":True,
            "probability":None,"base_sessions":span,"pivot":pivot,"close":c[-1],
            "distance_pct":round(distance,3),"base_width_pct":round(width,3),
            "recent_width_pct":round(recent_width,3),"atr_ratio":atr,"obv":obv,"cmf":cmf,
            "relative_strength_pct":rs if type(rs) in (int,float) and math.isfinite(rs) else None,
            "last_session":str(bars[-1]["date"]),"unbroken_recent_pivot":True}

DAILY_CHART_POLICY = "daily_chart_review_v1"
DAILY_CHART_MAX_AGE_HOURS = 18
DAILY_CHART_MIN_HISTORY = 160  # SMA150 today and 10 closed sessions earlier.


def daily_chart_input(bars, canonical, cutoff):
    """Short listed histories are independent of the SMA200/VCP lane.

    No slicing away invalid bars or imputing dates. Only whole 160-219
    session histories can enter via the extra lane; longer invalid histories
    remain rejected.
    """
    if canonical:
        return canonical, "canonical_220_plus"
    if not DAILY_CHART_MIN_HISTORY<=len(bars)<220:
        return None, "outside_short_history_range"
    if not evaluable_recheck(bars,cutoff,minimum_sessions=DAILY_CHART_MIN_HISTORY):
        return None, "short_history_invalid"
    if not 0<(cutoff-date.fromisoformat(str(bars[-1]["date"]))).days<=4:
        return None, "short_history_stale_or_unclosed"
    if any(type(b.get("volume")) not in (int,float) or not math.isfinite(b["volume"]) or b["volume"]<=0 for b in bars):
        return None, "short_history_volume_incomplete"
    return [{**b,"close":float(b["close"]),"high":float(b["high"]),
             "low":float(b["low"]),"volume":float(b["volume"])} for b in bars], "complete_160_219"


def daily_chart_history_valid(row):
    """Backwards-compatible proof validation; short lane never means missing history."""
    scope=row.get("history_scope")
    if scope is None:return "history_sessions_available" not in row
    n=row.get("history_sessions_available");span=row.get("base_sessions")
    if type(n) is not int or type(span) is not int or n<span+41:return False
    return (scope=="complete_160_219" and 160<=n<220) or (scope=="canonical_220_plus" and 220<=n<=300)



def observed_session_pivot(raw_bars, last_closed, pivot, cutoff):
    """Same adjusted feed only; absent or ambiguous current bars remain unknown."""
    unknown={"state":"unverified","session":cutoff.isoformat()}
    if not raw_bars or not last_closed or not isinstance(pivot,(int,float)) or not math.isfinite(pivot) or pivot<=0:
        return unknown
    anchors=[r for r in raw_bars if r.get("date")==last_closed.get("date")]
    current=[r for r in raw_bars if r.get("date")==cutoff.isoformat()]
    if len(anchors)!=1 or len(current)!=1:
        return unknown
    a,b=anchors[0],current[0]
    if not all(type(a.get(k)) in (int,float) and math.isfinite(a[k]) and
               type(last_closed.get(k)) in (int,float) and math.isfinite(last_closed[k]) and
               math.isclose(a[k],last_closed[k],rel_tol=1e-8,abs_tol=1e-8)
               for k in ("close","high","low")):
        return unknown
    if not all(type(b.get(k)) in (int,float) and math.isfinite(b[k]) for k in ("close","high","low")) or not 0<b["low"]<=b["close"]<=b["high"]:
        return unknown
    return {"state":"pivot_touched_or_breached" if b["high"]>=pivot else "observed_below_pivot",
            "session":cutoff.isoformat(),"adjusted_high":b["high"],"adjusted_close":b["close"],
            "basis":"same_yahoo_auto_adjusted_daily_download","not_real_time_quote":True}


def broad_heartbeat_geometry(base,pivot):
    """Broad recovery, but a repeated fixed cap and a contracting recent base.

    An old drawdown may inflate total width. This alternative never changes
    the pivot, distance, trend, liquidity or prior-breakout veto.
    """
    width=lambda part:100*(max(b["high"] for b in part)/min(b["low"] for b in part)-1)
    whole=width(base);recent60=width(base[-60:]);prior40=width(base[-60:-20]);recent20=width(base[-20:])
    hits=[i for i,b in enumerate(base[:-20]) if b["high"]>=.97*pivot]
    if not (35<whole<=60 and 0<recent60<=25 and 0<recent20<=12
            and recent20<=.70*prior40 and len(hits)>=2 and hits[-1]-hits[0]>=15):
        return None
    between=min(b["low"] for b in base[hits[0]+1:hits[-1]])/pivot
    if not 0<between<=.93:return None  # Two distinct visits, not a single flat plateau.
    return {"policy":"broad_heartbeat_cap_v1","base_width_pct":whole,"recent60_width_pct":recent60,
            "between_contact_min_low_ratio":between,
            "prior40_width_pct":prior40,"recent20_width_pct":recent20,
            "first_contact_offset":hits[0],"last_contact_offset":hits[-1],
            "contact_count":len(hits),"min_contact_ratio":.97}


def daily_chart_geometry_valid(row):
    """Validate the additional mode without reinterpreting prior captures."""
    mode=row.get("geometry_mode")
    if mode is None:return "broad_geometry_evidence" not in row
    if mode=="narrow_base":
        w=row.get("base_width_pct")
        return type(w) in (float,int) and math.isfinite(w) and 0<w<=35
    e=row.get("broad_geometry_evidence")
    if mode!="broad_heartbeat_base" or not isinstance(e,dict) or e.get("policy")!="broad_heartbeat_cap_v1":return False
    fields=("base_width_pct","recent60_width_pct","prior40_width_pct","recent20_width_pct")
    if not all(type(e.get(k)) in (int,float) and math.isfinite(e[k]) for k in fields):return False
    whole,w60,p40,w20=(e[k] for k in fields)
    first,last,count=(e.get(k) for k in ("first_contact_offset","last_contact_offset","contact_count"))
    span=row.get("base_sessions")
    if not all(type(v) is int for v in (span,first,last,count)):return False
    return (35<whole<=60 and 0<w60<=25 and 0<w20<=12 and w20<=.70*p40
            and 0<=first<last<span-20 and last-first>=15 and 2<=count<=last-first+1
            and e.get("min_contact_ratio")==.97
            and type(e.get("between_contact_min_low_ratio")) in (float,int)
            and 0<e["between_contact_min_low_ratio"]<=.93
            and type(row.get("base_width_pct")) in (int,float)
            and abs(row["base_width_pct"]-whole)<=.001
            and type(row.get("recent_width_pct")) in (int,float)
            and abs(row["recent_width_pct"]-w20)<=.001)


def heartbeat_turns_for_geometry(base):
    if __package__:
        from .prebreakout_recovery_setup import heartbeat_turns
    else:
        from prebreakout_recovery_setup import heartbeat_turns
    return heartbeat_turns(base, .045)


def daily_chart_structure(bars, cutoff, *, audit=None, session_bars=None, geometry_first=False):
    """Select the fixed geometry before maturity evaluation; no fallback after lineage veto.

    In research-only geometry-first mode, major pivot distance is measured,
    not equated to proximity to the SMA150 transition. The major pivot and
    past-breakout veto are identical to the existing daily chart review.
    """
    def reject(reason):
        if audit is not None:audit["reason"]=reason
        return None
    if len(bars)<DAILY_CHART_MIN_HISTORY:return reject("insufficient_history")
    bars=bars[-300:]
    if not 0<(cutoff-date.fromisoformat(str(bars[-1]["date"]))).days<=4:
        return reject("stale_or_unclosed_session")
    c=[b["close"] for b in bars]
    choices=[]
    broad_choices=[]
    window_reasons={}
    def window_reject(reason):
        window_reasons[reason]=window_reasons.get(reason,0)+1
    for span in (80,100,120,150,180,220,240):
        if len(bars) < span+41:
            window_reject("insufficient_span_history")
            continue
        base=bars[-span:]
        pivot=max(b["high"] for b in base[:-20])
        floor=min(b["low"] for b in base)
        if not 0<floor<pivot:
            window_reject("base_width")
            continue
        broad=None
        if pivot/floor-1>.35:
            broad=broad_heartbeat_geometry(base,pivot)
            if broad is None:
                window_reject("base_width_or_broad_cap_geometry")
                continue
        distance=100*(pivot/c[-1]-1)
        if not (0 < distance and (geometry_first or (distance <= 8 and (c[-1]-floor)/(pivot-floor) >= .70))):
            window_reject("distance_or_position")
            continue
        if any(b["high"] >= pivot for b in base[-20:]):
            window_reject("recent_pivot_touch")
            continue
        recent=base[-20:]
        previous=base[-60:-20]
        width=lambda part: max(b["high"] for b in part)/min(b["low"] for b in part)-1
        if not 0 < width(recent) <= min(.15,.95*width(previous)):
            window_reject("recent_range_contraction")
            continue
        if geometry_first and heartbeat_turns_for_geometry(base)<3:
            window_reject('heartbeat_oscillations_unverified')
            continue
        entry=(span,pivot,distance,100*(pivot/floor-1),100*width(recent),broad)
        (choices if broad is None else broad_choices).append(entry)
    if audit is not None: audit["window_rejections"]=window_reasons
    if not choices and not broad_choices:
        return reject("no_intact_contracting_geometry")
    # Preserve the original narrow-base selection. The wider mode is used
    # only if no narrow geometry exists, never after a failed lineage check.
    span,pivot,distance,width,recent_width,broad=(choices or broad_choices)[-1]
    intraday=observed_session_pivot(session_bars,bars[-1],pivot,cutoff)
    if intraday["state"]=="pivot_touched_or_breached":
        return reject("current_session_pivot_touched_or_breached")
    row={"same_session_pivot_evidence":intraday,"history_scope":"complete_160_219" if len(bars)<220 else "canonical_220_plus",
         "history_sessions_available":len(bars),"geometry_mode":"narrow_base" if broad is None else "broad_heartbeat_base",
         "base_sessions":span,"pivot":pivot,"close":c[-1],"distance_pct":round(distance,3),
         "base_width_pct":round(width,3),"recent_width_pct":round(recent_width,3),
         "last_session":str(bars[-1]["date"]),"unbroken_recent_pivot":True}
    if broad is not None:row["broad_geometry_evidence"]=broad
    if not daily_chart_geometry_valid(row):return reject("geometry_evidence_invalid")
    proof=watch_base_evidence(bars,row,cutoff)
    if (proof["state"]!="verified_pre_pivot" or proof.get("prior_breakout_history_complete") is not True
            or proof.get("confirmed_breakout_sessions") != []):
        return reject("prior_breakout_or_incomplete_lineage")
    if proof.get("initial_watch_price_breakouts") != []:
        minor=dated_internal_swing_proof(bars,row,proof) if geometry_first else None
        if minor is None:return reject("prior_breakout_or_incomplete_lineage")
        row["dated_internal_swing_proof"]=minor
    if audit is not None:audit["reason"]="geometry_pass"
    return {**row,"watch_base_evidence":proof}


def heartbeat_geometry_first(bars, technical, cutoff, *, audit=None, session_bars=None):
    """Research-only geometry-first transition watch, not a probability/ranking."""
    geometry=daily_chart_structure(bars,cutoff,audit=audit,session_bars=session_bars,geometry_first=True)
    if geometry is None:return None
    c=[b["close"] for b in bars[-300:]]
    def ma(span, offset=0):
        end=len(c)-offset
        return sum(c[end-span:end])/span
    m150=ma(150); old150=ma(150,10); m50=ma(50); old50=ma(50,5)
    # Adjacent, non-overlapping five-session slope intervals on the same
    # adjusted close series. Keep the prior slope's sign at full precision:
    # rounding a tiny positive slope to zero would fabricate a turn.
    prior_slope50=100*(old50/ma(50,10)-1)
    distance=100*(c[-1]/m150-1); old_distance=100*(c[-11]/old150-1)
    cross_age=next((o for o in range(10)
        if c[-1-o]>ma(150,o) and c[-2-o]<=ma(150,o+1)),None)
    if -5<=distance<0 and distance>old_distance:
        stage="approaching_sma150"
    elif 0<distance<=5 and cross_age is not None and all(c[-1-o]>ma(150,o) for o in range(cross_age+1)):
        stage="fresh_sma150_reclaim"
    else:
        stage="not_near_fresh_transition"
    atr,rv,vr,obv,cmf=(technical.get(k) for k in ("atr14_to_prior46","realized_vol10_to_vol40",
        "volume9_to_prior40","normalized_obv_change20","chaikin_money_flow20"))
    finite=lambda *values:all(type(v) in (float,int) and math.isfinite(v) for v in values)
    compression=(0<atr<=1.10 and 0<rv<=1.10 and min(atr,rv)<=.80) if finite(atr,rv) else None
    accumulation=(max(obv,cmf)>=.05 and min(obv,cmf)>=-.05) if finite(obv,cmf) else None
    directional=directional_volume_evidence(bars)
    volume=daily_chart_volume_valid({"volume_ratio":vr,"obv":obv,"cmf":cmf,
                                     "directional_volume_evidence":directional}) if finite(vr,obv,cmf) else None
    slope150=100*(m150/old150-1)
    prior_slope150=100*(old150/ma(150,20)-1) if len(c)>=170 else None
    gates={"fresh_transition":stage!="not_near_fresh_transition","ma50_rising":m50>old50,
           "ma150_rising":m150>old150,"ma150_improving":slope150>prior_slope150 if prior_slope150 is not None else None,"volatility_contracting":compression,
           "accumulation":accumulation,"volume_drying_or_seller_asymmetry":volume}
    # These are separately observed attributes, not weights or probability.
    # No automatic readiness criterion is introduced without real validation.
    row={**geometry,"policy":"heartbeat_geometry_first_research_v1","research_only":True,
         "probability":None,"stage":stage,"readiness_not_calibrated":True,"maturity":gates,
         "ma150":m150,"ma150_distance_pct":round(distance,4),"prior_ma150_distance_pct":round(old_distance,4),
         "ma150_slope10_pct":round(slope150,4),"prior_ma150_slope10_pct":round(prior_slope150,4) if prior_slope150 is not None else None,
         "ma50_slope5_pct":round(100*(m50/old50-1),4),
         "prior_ma50_slope5_pct":prior_slope50,
         "sma150_cross_age_sessions":cross_age,"heartbeat_turns":heartbeat_turns_for_geometry(bars[-geometry["base_sessions"]:]),
         "atr_ratio":atr,"realized_vol_ratio":rv,"volume_ratio":vr,"obv":obv,"cmf":cmf,
         "directional_volume_evidence":directional}
    if not geometry_first_lineage_valid(row):
        if audit is not None:audit["reason"]="prior_breakout_or_incomplete_lineage"
        return None
    return row


GEOMETRY_FIRST_WATCH_POLICY="heartbeat_geometry_first_watch_v1"
GEOMETRY_FIRST_MAX_IDENTITY_CHECKS=4

def geometry_first_watch_timing(row):
    """The first close above SMA150 and later follow-up are different stages."""
    stage=row.get("stage")
    if stage=="approaching_sma150":return "approach"
    age=row.get("sma150_cross_age_sessions")
    if stage=="fresh_sma150_reclaim" and type(age) is int and 0<=age<=9:
        return "first_close" if age==0 else "follow_up"
    return None

def geometry_first_watch_kind(row):
    """Two descriptive technical watch types; neither is a calibrated signal."""
    if not isinstance(row,dict) or row.get("policy")!="heartbeat_geometry_first_research_v1":return None
    proof=row.get("watch_base_evidence") or {}
    intraday=row.get("same_session_pivot_evidence") or {}
    if (row.get("research_only") is not True or row.get("probability") is not None
            or row.get("unbroken_recent_pivot") is not True or not daily_chart_history_valid(row)
            or not daily_chart_geometry_valid(row) or proof.get("state")!="verified_pre_pivot"
            or proof.get("prior_breakout_history_complete") is not True
            or not geometry_first_lineage_valid(row)
            or proof.get("adjusted_close")!=row.get("close") or proof.get("adjusted_pivot")!=row.get("pivot")
            or proof.get("observed_session")!=row.get("last_session")
            or intraday.get("state") not in ("observed_below_pivot","unverified")):
        return None
    mat=row.get("maturity") or {}
    stage=row.get("stage")
    if (geometry_first_watch_timing(row) is None or mat.get("fresh_transition") is not True
            or mat.get("ma50_rising") is not True
            or not (mat.get("ma150_rising") is True or mat.get("ma150_improving") is True)):
        return None
    if mat.get("volatility_contracting") is True and mat.get("accumulation") is True:
        return "compression_and_accumulation"
    d=row.get("directional_volume_evidence")
    if stage=="fresh_sma150_reclaim" and isinstance(d,dict) and d.get("policy")=="directional_volume_9_40_v1":
        counts=[d.get(k) for k in ("recent_up_count","recent_down_count","prior_up_count","prior_down_count")]
        up,down=d.get("up_ratio"),d.get("down_ratio")
        if (all(type(v) is int for v in counts) and min(counts[:2])>=3 and sum(counts[:2])<=9
                and min(counts[2:])>=8 and sum(counts[2:])<=40
                and type(up) in (float,int) and math.isfinite(up) and up>=1
                and type(down) in (float,int) and math.isfinite(down) and 0<down<=.8):
            return "reclaim_with_seller_contraction"
    return None

def geometry_first_watch_rank(row):
    return (0 if geometry_first_watch_timing(row) in ("approach","first_close") else 1,
            0 if row.get("watch_kind")=="compression_and_accumulation" else 1,
            abs(row["ma150_distance_pct"]),row["distance_pct"],row["ticker"])

def build_geometry_first_watch(cases,previous,attempted,eligible,canonical,charts,fx,now,quote_check,*,require_structural_cycle=False):
    """Bounded identity checks for the few ready research rows, not full universe.
    Keep only same UTC day, recent, previously observed-below-pivot carry. Any
    re-observation, even failed acquisition, removes the prior watch.
    """
    def descriptor(row):
        if not isinstance(row,dict) or row.get("quote_type")!="EQUITY" or not all(isinstance(row.get(k),str) and row[k] for k in ("ticker","name","currency")):
            return None
        return {k:row[k] for k in ("ticker","name","currency","quote_type")}
    ready=[]
    for row in cases:
        kind=geometry_first_watch_kind(row)
        if kind is not None and row.get("ticker") in eligible:
            ready.append({**row,"watch_kind":kind})
    from prebreakout_structural_cycle import POLICY as CYCLE_POLICY, verified_initial_context
    checks=0; observed={}; rejection_counts={}
    def reject(reason):
        rejection_counts[reason]=rejection_counts.get(reason,0)+1
    for row in sorted(ready,key=geometry_first_watch_rank):
        ticker=row["ticker"];identity=descriptor(canonical.get(ticker))
        if identity is None:
            reject("canonical_identity_missing")
            continue
        if ticker not in charts:
            if checks>=GEOMETRY_FIRST_MAX_IDENTITY_CHECKS:
                reject("identity_check_budget_exhausted")
                continue
            checks+=1
            quote_check(ticker)
        if ticker not in charts:
            reject("provider_metadata_missing_or_incomplete")
            continue
        if not heartbeat_transition_quote_identity(ticker,canonical.get(ticker),identity["currency"],charts):
            reject("provider_identity_conflicting_or_unavailable")
            continue
        usd=verified_usd_liquidity(row.get("local_turnover20"),identity["currency"],fx,now.date())
        minimum=1_000_000 if row["cap_group_index_units"]=="small_caps" else 5_000_000
        if usd is None or usd<minimum:
            reject("usd_liquidity_unverified" if usd is None else "usd_liquidity_below_floor")
            continue
        verified={**row,"quote_identity_verified":True,"liquidity_floor_met":True,
                  "usd_turnover20":round(usd,2),"canonical_identity":identity}
        if require_structural_cycle and not verified_initial_context(verified):
            reject("prior_structural_cycle_"+str((row.get("structural_cycle_context") or {}).get("state","unknown")))
            continue
        observed[ticker]=verified
    prior=previous.get("heartbeat_geometry_first_watch",{})
    if prior.get("policy")==GEOMETRY_FIRST_WATCH_POLICY and isinstance(prior.get("rows"),list):
        for row in prior["rows"]:
            try:
                ticker=row["ticker"]; stamp=datetime.fromisoformat(row["verified_at"])
                if (ticker in attempted or ticker in observed or ticker not in eligible or stamp.date()!=now.date()
                        or not 0<=(now-stamp).total_seconds()<6*3600
                        or row.get("canonical_identity")!=descriptor(canonical.get(ticker))
                        or row.get("same_session_pivot_evidence",{}).get("state")!="observed_below_pivot"
                        or row.get("same_session_pivot_evidence",{}).get("session")!=now.date().isoformat()
                        or row.get("quote_identity_verified") is not True or row.get("liquidity_floor_met") is not True
                        or geometry_first_watch_kind(row)!=row.get("watch_kind")
                        or (require_structural_cycle and not verified_initial_context(row))):
                    continue
                observed[ticker]=row
            except (TypeError,ValueError,KeyError):continue
    return {"policy":GEOMETRY_FIRST_WATCH_POLICY,"captured_at":now.isoformat(),
            "scope":"observed_recent_same_day_research_only","probability_calibrated":False,
            "identity_checks":checks,"identity_check_budget":GEOMETRY_FIRST_MAX_IDENTITY_CHECKS,
            "identity_rejection_counts":rejection_counts,
            **({"structural_cycle_policy":CYCLE_POLICY} if require_structural_cycle else {}),
            "fresh_verified_count":sum(row["verified_at"]==now.isoformat() for row in observed.values()),
            "rows":sorted(observed.values(),key=geometry_first_watch_rank)[:12]}


def cycle_history_observation(provider,ticker,currency,now,cache=None):
    """Reuse one same-response long read per ticker and currency in this scan.
    Cache failures too, for an actual bounded request budget."""
    from same_response_ohlcv import adjusted_from_raw_bars,split_basis_conflicts
    from prebreakout_listing_class import reviewed_quote_history_boundary,at_or_after_history_boundary
    key=(ticker,currency)
    if cache is not None and key in cache:return cache[key]
    result={"reason":"long_history_identity_unverified"}
    try:
        instrument=provider.Ticker(ticker)
        frame=instrument.history(period="5y",interval="1d",auto_adjust=False,repair=False,timeout=15)
        quote=instrument.get_history_metadata()
        if (quote.get("symbol")==ticker and quote.get("currency")==currency
                and quote.get("instrumentType")=="EQUITY" and quote.get("exchangeName")):
            raw=dataframe_bars(frame,include_reported_adjusted_close=True)
            boundary=reviewed_quote_history_boundary(ticker,quote,now.date())
            raw=at_or_after_history_boundary(raw,boundary)
            conflicts=split_basis_conflicts(completed_sessions(raw,now.date()))
            if conflicts:
                result={"reason":"explicit_split_basis_conflict","split_basis_conflicts":conflicts}
            else:
                adj,_=adjusted_from_raw_bars(raw)
                result={"closed":completed_sessions(adj,now.date()),"quote":quote,"adjusted":adj,
                        "closed_raw":completed_sessions(raw,now.date())[-320:],
                        "source_read_at":datetime.now(timezone.utc).isoformat()}
    except Exception:
        result={"reason":"provider_long_history_unavailable"}
    if cache is not None:cache[key]=result
    return result


def observe_structural_cycle(provider,row,canonical,now,cache=None,*,anchor_basis=None):
    """At most one 5-year same-response request per shortlisted name.

    Do not merge a revised input into the original capture. Positive
    endorsement requires exact frozen active-base proof; conflicting data
    is explicitly unknown, even when it suggests a continuation.
    """
    from prebreakout_structural_cycle import POLICY, classify_geometry_cycle
    from prebreakout_listing_class import reviewed_history_boundary,at_or_after_history_boundary
    ticker=row["ticker"]
    proof=row["watch_base_evidence"]
    unknown={"policy":POLICY,"state":"unknown","ticker":ticker,
             "last_session":row["last_session"],"base_start_session":proof["base_start_session"]}
    try:
        observed=cycle_history_observation(provider,ticker,canonical.get("currency"),now,cache)
        if "reason" in observed:return {**unknown,"reason":observed["reason"]}
        closed,quote=observed["closed"],observed["quote"]
        closed=at_or_after_history_boundary(closed,reviewed_history_boundary(ticker,canonical,now.date()))
        outcome=classify_geometry_cycle(closed,proof["base_start_session"],row["last_session"])
        same=watch_base_evidence(closed,row,now.date())==proof
        if not same:
            from same_response_ohlcv import compare_geometry_anchor_basis
            diagnostic=compare_geometry_anchor_basis(anchor_basis,observed.get("closed_raw",[]),closed,row)
            return {**unknown,"reason":"frozen_base_anchor_mismatch",
                    "observed_context_state":outcome["state"],
                    "anchor_raw_basis_diagnostic":diagnostic}
        return {**outcome,"ticker":ticker,"provider_currency":quote["currency"],
                "provider_exchange":quote["exchangeName"],"provider_instrument_type":quote["instrumentType"],
                "anchor_verified":True,"anchor_sha256":proof["closed_bar_sha256"]}
    except (KeyError,ValueError,TypeError,AttributeError,RuntimeError,IndexError):
        return {**unknown,"reason":"long_history_unavailable"}
    except Exception:
        return {**unknown,"reason":"provider_long_history_unavailable"}


def independent_long_geometry_capture(observed, original, canonical, directory, charts, fx, now,
                                      original_selection, original_raw_proof):
    """Entirely new same-response geometry observation, never repair the frozen row.

    Require the original raw input to reconcile over ALL 300 selection bars
    (not just the base anchor). Recompute every feature, pivot, lineage and
    long context from the independently adjusted response. The original
    research observation and its unknown context remain unchanged.
    """
    from daily_geometry_transition_research import field_digests, selection_input, valid_selection_input
    from same_response_ohlcv import POLICY, raw_basis_proof, compare_raw_basis, split_basis_conflicts
    from prebreakout_structural_cycle import classify_geometry_cycle, verified_initial_context
    from prebreakout_listing_class import (reviewed_history_boundary, at_or_after_history_boundary,
                                           verified_directory_calendar_listing)
    from prebreakout_session_integrity import session_integrity
    try:
        prior_context=original.get("structural_cycle_context") or {}
        diagnostic=prior_context.get("anchor_raw_basis_diagnostic") or {}
        if (not observed or "reason" in observed or geometry_first_watch_kind(original) is None
                or original.get("history_sessions_available")!=300
                or prior_context.get("state")!="unknown" or prior_context.get("reason")!="frozen_base_anchor_mismatch"
                or diagnostic.get("status")!="raw_ohlcv_reconciled_reported_adjustment_changed"
                or diagnostic.get("window_date_count_matches") is not True
                or not valid_selection_input(original_selection,original)):
            return None
        ticker=original["ticker"];quote=observed["quote"]
        identity={k:canonical.get(k) for k in ("ticker","name","currency","quote_type")}
        directory_row=directory.lookup(ticker)
        if ((identity["ticker"],identity["currency"],identity["quote_type"])!=(ticker,"USD","EQUITY")
                or not identity["name"] or (quote.get("symbol"),quote.get("currency"),quote.get("instrumentType"))!=(ticker,"USD","EQUITY")
                or not verified_directory_calendar_listing(directory_row,ticker,quote.get("exchangeName"),now)):
            return None
        cached=charts.get(ticker)
        if cached is not None and any(cached.get(k)!=quote.get(k) for k in ("symbol","currency","instrumentType","exchangeName")):
            return None
        read_at=datetime.fromisoformat(observed["source_read_at"])
        if (read_at.tzinfo is None or not 0<=(read_at-now).total_seconds()<=900
                or read_at.date()!=now.date()):
            return None
        boundary=reviewed_history_boundary(ticker,canonical,now.date())
        closed=at_or_after_history_boundary(observed["closed"],boundary)
        adjusted=at_or_after_history_boundary(observed["adjusted"],boundary)
        raw=observed["closed_raw"]
        bars=closed[-300:]
        if (len(bars)!=300 or bars[-1]["date"]!=original["last_session"]
                or not evaluable_recheck(bars,now.date(),window=300,minimum_sessions=300)
                or any(b["volume"]<=0 for b in bars) or split_basis_conflicts(raw)
                or session_integrity(bars,ticker,canonical,directory,now)!="known_us_sessions_complete"):
            return None
        # The full selection input includes every competing base and all
        # moving-average/volume inputs. No field from the old chart enters
        # these calculations; matching raw hashes only authorizes a recheck.
        replay=raw_basis_proof(raw,bars,original_selection)
        comparison=compare_raw_basis(original_raw_proof,replay,original_selection)
        if (comparison["status"]!="raw_ohlcv_reconciled_reported_adjustment_changed"
                or set(comparison["changed_fields"])!={"reported_adjusted_close","adjustment_ratio"}):
            return None
        fresh=heartbeat_geometry_first(bars,technical_evidence_shadow(bars[-252:]),now.date(),session_bars=adjusted)
        if fresh is None or geometry_first_watch_kind(fresh) is None:
            return None
        if any(fresh[k]!=original[k] for k in ("stage","base_sessions","last_session","geometry_mode","sma150_cross_age_sessions")):
            return None
        proof=fresh["watch_base_evidence"];old=original["watch_base_evidence"]
        if (proof["base_start_session"]!=old["base_start_session"]
                or (original["same_session_pivot_evidence"]["state"]=="observed_below_pivot"
                    and fresh["same_session_pivot_evidence"]["state"]!="observed_below_pivot")):
            return None
        if watch_base_evidence(closed,fresh,now.date())!=proof:
            return None
        context=classify_geometry_cycle(closed,proof["base_start_session"],fresh["last_session"])
        turnover=sum(b["close"]*b["volume"] for b in bars[-20:])/20
        usd=verified_usd_liquidity(turnover,"USD",fx,now.date())
        group=original["cap_group_index_units"];floor={"small_caps":1e6,"mid_large_caps":5e6}.get(group)
        if floor is None or usd is None or usd<floor:return None
        fresh.update(ticker=ticker,verified_at=now.isoformat(),cap_group_index_units=group,
                     local_turnover20=turnover,usd_turnover20=round(usd,2),liquidity_floor_met=True,
                     quote_identity_verified=True,source="yahoo:daily_ohlcv",canonical_identity=identity,
                     structural_cycle_context={**context,"ticker":ticker,"provider_currency":"USD",
                        "provider_exchange":quote["exchangeName"],"provider_instrument_type":"EQUITY",
                        "anchor_verified":True,"anchor_sha256":proof["closed_bar_sha256"]},
                     independent_long_geometry={"policy":"fresh_same_response_geometry_v1",
                        "source_read_at":observed["source_read_at"],"prior_anchor_sha256":old["closed_bar_sha256"],
                        "prior_frozen_context":original["structural_cycle_context"],"full_selection_raw_comparison":comparison,
                        "prior_selection_input":original_selection,"prior_raw_basis_proof":original_raw_proof})
        if not verified_initial_context(fresh):return None
        selection=selection_input(bars,fresh,normalization_policy=POLICY)
        basis=raw_basis_proof(raw,bars,selection)
        if basis is None or basis!=replay:return None
        return fresh,field_digests(bars,fresh["base_sessions"]),selection,basis
    except (KeyError,ValueError,TypeError,AttributeError,IndexError,OverflowError):
        return None


def observe_ignition_context(provider,row,now,cache=None,*,canonical=None):
    from prebreakout_structural_cycle import ignition_long_context
    from prebreakout_listing_class import reviewed_history_boundary,at_or_after_history_boundary
    try:
        observed=cycle_history_observation(provider,row["ticker"],row["canonical_currency"],now,cache)
        if "reason" in observed:return {"state":"unknown","reason":observed["reason"]}
        closed,quote=observed["closed"],observed["quote"]
        closed=at_or_after_history_boundary(closed,reviewed_history_boundary(row["ticker"],canonical,now.date()))
        result=ignition_long_context(closed,row)
        return {**result,"provider_symbol":quote["symbol"],"provider_currency":quote["currency"],
            "provider_type":quote["instrumentType"],"provider_exchange":quote["exchangeName"]}
    except Exception:
        return {"state":"unknown","reason":"provider_long_history_unavailable"}


def independent_long_stage_capture(observed,row,canonical,fx,directory,now):
    """Research only: never graft a revised input into the original frozen row.
    The separate later read must independently reproduce the stage and all
    recent session, listing, liquidity and structural evidence on its own basis.
    """
    from prebreakout_structural_cycle import observe_stage, ignition_long_context, local_base_evidence, bme_local_session_integrity
    from prebreakout_session_integrity import session_integrity
    from extended_cash_calendar import exact_quote_calendar
    from prebreakout_listing_class import reviewed_history_boundary,at_or_after_history_boundary
    unknown={"research_only":True,"no_eligibility_effect":True,"probability_calibrated":False}
    try:
        if not observed or "reason" in observed:
            return {**unknown,"status":"long_response_unavailable"}
        closed,quote,adjusted=observed["closed"],observed["quote"],observed["adjusted"]
        ticker=row["ticker"]
        boundary=reviewed_history_boundary(ticker,canonical,now.date())
        closed=at_or_after_history_boundary(closed,boundary)
        adjusted=at_or_after_history_boundary(adjusted,boundary)
        if not closed:return {**unknown,"status":"no_current_listing_history"}
        if (quote.get("symbol")!=ticker or quote.get("currency")!=canonical.get("currency")
                or quote.get("instrumentType")!="EQUITY" or canonical.get("quote_type")!="EQUITY"
                or not quote.get("exchangeName") or closed[-1]["date"]!=row["last_session"]):
            return {**unknown,"status":"identity_or_latest_session_mismatch"}
        integrity=session_integrity(closed,ticker,canonical,directory,now)
        if integrity=="calendar_not_verified":
            integrity=bme_local_session_integrity(closed,quote,now.date())
        # A further exact venue calendar can veto missing/extra dates on this
        # independent response, but cannot confer canonical watch eligibility.
        # Preserve the detailed result separately until the UI and USD cap
        # proof contracts support the new venues.
        extended_calendar=None
        if integrity=="calendar_not_verified":
            expected_quote=canonical.get("source_quote")
            if expected_quote is not None and (not isinstance(expected_quote,dict)
                    or expected_quote.get("ticker")!=ticker
                    or expected_quote.get("exchange")!=quote.get("exchangeName")
                    or expected_quote.get("currency")!=quote.get("currency")
                    or expected_quote.get("quote_type")!="EQUITY"):
                return {**unknown,"status":"source_quote_identity_mismatch"}
            extended_calendar=exact_quote_calendar(closed,quote,now.date())
            if extended_calendar["state"] in ("known_euronext_sessions_incomplete","known_tmx_sessions_incomplete","known_nordic_sessions_incomplete","known_swiss_sessions_incomplete"):
                return {**unknown,"status":extended_calendar["state"],"extended_calendar_evidence":extended_calendar}
        if integrity in ("known_us_sessions_incomplete","known_bme_sessions_incomplete"):
            return {**unknown,"status":integrity}
        fresh=observe_stage(closed[-320:],technical_evidence_shadow(closed[-252:]),now.date())
        if fresh["status"]!="observed_stage":
            return {**unknown,"status":"independent_stage_not_reproduced","observed_stage_status":fresh["status"]}
        turnover=sum(b["close"]*b["volume"] for b in closed[-20:])/20
        usd=verified_usd_liquidity(turnover,quote["currency"],fx,now.date())
        floor=1_000_000 if row["cap_group_index_units"]=="small_caps" else 5_000_000
        intraday=observed_session_pivot(adjusted,closed[-1],fresh["prior_high_cap"],now.date())
        context=ignition_long_context(closed,fresh)
        local=local_base_evidence(closed[-320:],fresh)
        from same_response_ohlcv import local_preparation_raw_basis_proof
        local_basis=local_preparation_raw_basis_proof(
            observed.get("closed_raw",()),closed[-320:],fresh,local) if local else None
        local_intraday=observed_session_pivot(adjusted,closed[-1],local["pivot"],now.date()) if local else None
        return {**unknown,"status":"independent_stage_observed","identity_verified":True,
            "local_base_evidence":local,"local_same_session_pivot_evidence":local_intraday,
            **({"local_preparation_raw_basis":local_basis} if local_basis is not None else {}),
            "source":"same_five_year_adjusted_response","observed_at":observed["source_read_at"],
            "session_cutoff":now.date().isoformat(),
            "old_anchor_sha256":row.get("anchor_sha256"),"fresh_stage":fresh,
            "provider_symbol":ticker,"provider_currency":quote["currency"],"provider_exchange":quote["exchangeName"],
            "provider_type":quote["instrumentType"],
            "session_integrity":integrity,"extended_calendar_evidence":extended_calendar,
            "usd_turnover20":usd,"liquidity_floor_met":usd is not None and usd>=floor,
            "same_session_pivot_evidence":intraday,"long_context":context}
    except (KeyError,ValueError,TypeError,IndexError,AttributeError):
        return {**unknown,"status":"independent_observation_invalid"}


def attach_structural_cycles(cases,provider,canonical,now,limit=4,cache=None,*,anchor_bases=None):
    """Budget at most four long histories per ordinary/daily partition.

    Ready geometry-first cases have priority; near-control cases may use
    spare slots to distinguish false negatives from post-breakout cycles.
    """
    from prebreakout_structural_cycle import POLICY
    near=[r for r in cases if geometry_first_watch_timing(r) is not None]
    near.sort(key=lambda r:(geometry_first_watch_kind(r) is None,
                            geometry_first_watch_rank(r)))
    attempted=0
    for row in near:
        ticker=row["ticker"]
        identity=canonical.get(ticker) or {}
        key=(ticker,identity.get("currency"))
        reused=cache is not None and key in cache
        if (attempted<limit or reused) and identity.get("quote_type")=="EQUITY":
            if not reused:attempted+=1
            kwargs={"anchor_basis":anchor_bases.get(ticker)} if anchor_bases is not None else {}
            row["structural_cycle_context"]=observe_structural_cycle(provider,row,identity,now,cache,**kwargs)
        else:
            row["structural_cycle_context"]={"policy":POLICY,"state":"unknown","reason":"cycle_check_budget_or_identity"}
    return attempted


def daily_geometry_watch_rechecks(now,previous,eligible,path=ROOT/"data/heartbeat-geometry-watch.json"):
    """Reserve four current daily watch names for normal budgeted re-observation."""
    try:
        feed=json.loads(path.read_text(encoding="utf-8"))
        cov=feed["coverage"]; block=feed["heartbeat_geometry_first_watch"]
        stamp=datetime.fromisoformat(feed["generated_at"])
        if (feed["schema"]!="vestra_heartbeat_geometry_watch_daily_v1" or stamp.tzinfo is None
                or feed.get("publication_membership_reverified") is not True
                or stamp.date()!=now.date() or stamp>now or cov["all_partitions_verified"] is not True
                or cov["attempted"]!=cov["eligible"] or cov["distinct"]!=cov["eligible"]
                or block["policy"]!=GEOMETRY_FIRST_WATCH_POLICY or block["probability_calibrated"] is not False
                or block["captured_at"]!=feed["generated_at"]):return []
        current_stamp=datetime.fromisoformat(previous.get("generated_at","1970-01-01T00:00:00+00:00"))
        reobserved={r["ticker"] for r in previous.get("research_observations",{}).get("rows",[]) if isinstance(r,dict) and isinstance(r.get("ticker"),str)}
        still_watched={r["ticker"] for r in previous.get("heartbeat_geometry_first_watch",{}).get("rows",[]) if isinstance(r,dict) and isinstance(r.get("ticker"),str)}
        result=[]
        for row in block["rows"]:
            t=row.get("ticker");verified=datetime.fromisoformat(row["verified_at"])
            if (t in eligible and t not in result and verified.date()==now.date() and verified<=stamp
                    and geometry_first_watch_kind(row) is not None and row.get("liquidity_floor_met") is True
                    and row.get("quote_identity_verified") is True and
                    not (current_stamp>=verified and t in reobserved and t not in still_watched)):
                result.append(t)
                if len(result)==4:break
        return result
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return []


def observe_geometry_watch_quote(provider,ticker,observations):
    """One bounded lookup through the provider's actual chart metadata."""
    try:
        metadata=provider.Ticker(ticker).get_history_metadata()
        _record_scan_chart_metadata(observations,ticker,metadata)
    except Exception:
        observations[ticker]=None


def daily_chart_setup(bars, technical, relative, cutoff, *, audit=None, session_bars=None):
    """Early-stage chart review, independent of the late SMA stack and fixed VCP.

    Fixed long-base pivot, complete breakout lineage, upward SMA150, measured
    volatility contraction, dry volume and positive buying pressure. The score
    is ordinal technical evidence, not a probability or confirmed VCP.
    """
    def reject(reason):
        if audit is not None: audit["reason"]=reason
        return None
    if len(bars) < DAILY_CHART_MIN_HISTORY:
        return reject("insufficient_history")
    bars = bars[-300:]
    if not 0 < (cutoff-date.fromisoformat(str(bars[-1]["date"]))).days <= 4:
        return reject("stale_or_unclosed_session")
    c = [b["close"] for b in bars]
    ma150 = sum(c[-150:])/150
    previous_ma150 = sum(c[-160:-10])/150
    if not c[-1]>ma150:return reject("price_below_sma150")
    if not ma150>previous_ma150:return reject("sma150_not_rising")
    if c[-1]/c[-21]>1.15:return reject("recent_price_extension")
    atr, rv, vr, obv, cmf = (technical.get(k) for k in (
        "atr14_to_prior46", "realized_vol10_to_vol40", "volume9_to_prior40",
        "normalized_obv_change20", "chaikin_money_flow20"))
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (atr,rv,vr,obv,cmf)):
        return reject("unknown_technical_evidence")
    # ATR and close-to-close volatility measure different forms of compression.
    # Require real contraction in one, no substantial expansion in the other,
    # and independent volume and demand evidence rather than counting them twice.
    if not (0<atr<=1.10 and 0<rv<=1.10 and min(atr,rv)<=.80):
        return reject("volatility_not_contracting")
    if not (max(obv,cmf)>=.05 and min(obv,cmf)>=-.05):
        return reject("accumulation_not_verified")
    # Overall volume may remain flat if up-session demand persists and down-
    # session volume falls. Do not waive any price, pivot or lineage gate.
    directional=directional_volume_evidence(bars)
    if not daily_chart_volume_valid({"volume_ratio":vr,"obv":obv,"cmf":cmf,
                                     "directional_volume_evidence":directional}):
        return reject("volume_contraction_or_asymmetry_not_verified")
    structure=daily_chart_structure(bars,cutoff,audit=audit,session_bars=session_bars)
    if structure is None:return None
    strength=relative.get("return20_relative_pct")
    if audit is not None:audit["reason"]="technical_pass"
    return {**structure,"policy":DAILY_CHART_POLICY,"status":"observed","research_only":True,
         "probability":None,"atr_ratio":atr,"realized_vol_ratio":rv,"volume_ratio":vr,"obv":obv,"cmf":cmf,
         "volume_evidence_mode":"total_volume_drying" if vr<=.9 else "seller_volume_contracting",
         "directional_volume_evidence":directional,
         "ma150_slope10_pct":round(100*(ma150/previous_ma150-1),4),
         "relative_strength_pct":strength if type(strength) in (int,float) and math.isfinite(strength) else None,
         "risk_gate":"unknown"}


def daily_chart_review(previous, fresh, attempted, eligible, now):
    """Rolling cross-slot shortlist. Any attempted ticker must qualify anew."""
    prior=previous.get("daily_chart_review",{})
    rows={}
    if prior.get("policy")==DAILY_CHART_POLICY:
        for record in prior.get("rows",[]):
            try:
                ticker=record["ticker"]
                stamp=datetime.fromisoformat(record["verified_at"])
                age=(now-stamp).total_seconds()/3600
                session=date.fromisoformat(record["last_session"])
                if (ticker not in attempted and ticker in eligible and 0<=age<DAILY_CHART_MAX_AGE_HOURS
                        and 0<(now.date()-session).days<=4):
                    rows[ticker]=record
            except (KeyError,TypeError,ValueError):
                continue
    for row in fresh:
        rows[row["ticker"]]=row
    def rank(row):
        return (row["distance_pct"]>4, -min(row["obv"],row["cmf"]),
                min(row["atr_ratio"],row["realized_vol_ratio"]),row["volume_ratio"],
                row["distance_pct"],row["ticker"])
    return {"policy":DAILY_CHART_POLICY,"scope":"rolling_18h_observed_cross_slot",
            "probability_calibrated":False,"captured_at":now.isoformat(),
            "fresh_count":len(fresh),"rows":sorted(rows.values(),key=rank)[:50]}


def heartbeat_transition_quote_identity(ticker, canonical, currency, observations):
    """Distinguish never queried from an explicit conflicting chart observation."""
    if (not isinstance(canonical, dict) or canonical.get("ticker") != ticker
            or canonical.get("quote_type") != "EQUITY" or canonical.get("currency") != currency
            or not isinstance(currency, str) or not currency):
        return False
    if ticker not in observations:
        return True
    chart = observations[ticker]
    return (isinstance(chart, dict)
            and (chart.get("symbol"), chart.get("currency"), chart.get("instrumentType"))
                == (ticker, currency, "EQUITY"))


def main(*, capture_daily_transition_research=False):
    from prebreakout_recovery_setup import (freeze_heartbeat_slot, recovery_setup,
        verified_pre_pivot_demand, heartbeat_us_session_evidence,
        heartbeat_pre_cross_setup, HEARTBEAT_PRE_CROSS_POLICY)
    from equity_fund_identity import exclude_verified_funds, exclude_verified_warrants
    from prebreakout_blank_check_identity import exclude_verified_blank_checks
    from prebreakout_listing_class import exclude_reviewed_retired_listings
    from prebreakout_session_integrity import POLICY as chart_session_policy, session_integrity, publication_policy_valid
    from extended_cash_calendar import source_research_nordic_calendar, source_research_swiss_calendar
    from prebreakout_listing_class import reviewed_history_boundary,at_or_after_history_boundary
    import yfinance as yf
    from prebreakout_structural_cycle import measure_ignition, IGNITION_POLICY, observe_stage, STAGE_POLICY, local_base_evidence, LOCAL_BASE_POLICY, local_base_watch_valid
    now=datetime.now(timezone.utc)
    from prebreakout_listing_class import ListingDirectory, POLICY as listing_identity_policy
    listing_directory=ListingDirectory(now)
    index_bytes=INDEX.read_bytes()
    stocks=json.loads(index_bytes).get("stocks",[])
    stocks,fund_exclusions=exclude_verified_funds(stocks,now.date())
    stocks,warrant_exclusions=exclude_verified_warrants(stocks,now.date())
    stocks,blank_check_exclusions=exclude_verified_blank_checks(stocks,now.date())
    stocks,retired_listing_exclusions=exclude_reviewed_retired_listings(stocks,now.date())
    benchmark_identity_rows={}
    chart_observations={}
    for stock in stocks:
        if not isinstance(stock,dict):continue
        symbol=stock.get("ticker")
        if isinstance(symbol,str) and symbol:
            benchmark_identity_rows[symbol]=stock if symbol not in benchmark_identity_rows else None
    caps={str(s.get("ticker") or "").strip().upper():s.get("market_cap") for s in stocks}
    quote_currencies={str(s.get("ticker") or "").strip().upper():s.get("currency") for s in stocks}
    recovery_rankings={"small_caps":[],"mid_large_caps":[]}
    heartbeat_transition_rows=[]
    chart_review_rows=[]
    chart_review_rejections={}
    chart_review_window_rejections={}
    geometry_first_rejections={}
    daily_transition_anchor_fields={}
    daily_transition_selection_inputs={}
    daily_transition_raw_basis_proofs={}
    geometry_anchor_bases={}
    geometry_first_stages={}
    transition_rejections={}
    recovery_funnel={k:{"observed":0,"accepted":0,"first_rejection_counts":{},"window_rejection_counts":{}} for k in ("small_caps","mid_large_caps","unknown_cap")}
    def count_recovery(bucket,field,key,n=1):
        counts=bucket[field]
        counts[key]=counts.get(key,0)+n
    watch=watched_tickers(now)
    try:
        previous=json.loads(OUTPUT.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        previous={}
    watch_previous=previous if publication_policy_valid(previous) and previous.get("chart_session_policy")==chart_session_policy else {}
    watch=list(dict.fromkeys(daily_geometry_watch_rechecks(now,previous,eligible_universe_tickers(stocks))+watch))[:MAX_WATCH_RECHECKS]
    prior_verified={}
    if previous.get("schema")=="vestra_prebreakout_v1":
        for record in previous.get("coverage_observations_24h",[]):
            if not isinstance(record,dict) or not isinstance(record.get("ticker"),str):
                continue
            try:
                verified=datetime.fromisoformat(str(record["verified_at"]).replace("Z","+00:00"))
                if verified.tzinfo is not None and 0 <= (now-verified).total_seconds() <= 24*3600:
                    ticker=record["ticker"]
                    prior_verified[ticker]=max(verified,prior_verified.get(ticker,verified))
            except (KeyError,TypeError,ValueError,AttributeError):
                continue
    retry_audit={}
    stale_refresh_audit={}
    stale_refresh=same_session_refresh_inputs(previous,now,prior_verified)
    daily_rechecks=[r["ticker"] for r in daily_chart_review(previous,[],set(),eligible_universe_tickers(stocks),now)["rows"]]
    recovery_rechecks=list(dict.fromkeys(daily_rechecks+recovery_near_pivot_rechecks(previous,now)))[:12]
    tickers=candidates(stocks,now.date(),now.hour//6,watch,recently_verified=prior_verified,
                       retry_inputs=short_history_retry_inputs(previous,now),retry_audit=retry_audit,
                       recovery_rechecks=recovery_rechecks,stale_refresh_inputs=stale_refresh,
                       stale_refresh_audit=stale_refresh_audit)
    slot_selection_audit={"status":"planned_not_observed",
        "previous_verified_24h":len(prior_verified),
        "selected_not_verified_24h":sum(t not in prior_verified for t in tickers),
        "selected_repeat_verified_24h":sum(t in prior_verified for t in tickers),
        "not_successful_ohlcv_count":True,"short_history_retry":retry_audit,
        "stale_session_refresh":stale_refresh_audit,
        "near_pivot_repeat_rechecks":[t for t in recovery_rechecks if t in tickers and t in prior_verified]}
    rotation_plan=rotation_plan_audit(stocks,now.date(),watch)
    universe_provenance=universe_provenance_audit(stocks,previous,index_bytes)
    universe_provenance["reviewed_fund_identity_exclusions"] = fund_exclusions
    universe_provenance["reviewed_warrant_identity_exclusions"] = warrant_exclusions
    universe_provenance["reviewed_blank_check_identity_exclusions"] = blank_check_exclusions
    universe_provenance["reviewed_retired_listing_exclusions"] = retired_listing_exclusions
    # Coverage refers to this slot, not the entire eligible investment universe.
    eligible=eligible_universe_size(stocks)
    found=[];shadow_cases=[];research_rows=[];checked=0;successful=[];failures=[]
    session_integrity_counts={}; missing_us_sessions=set()
    gate_exclusions={};ma_gate_failure_counts={};invalid_ohlcv_details={}
    geometry_shadow_counts={"examined":0,"base_width_pass":0,"contractions_pass":0,
                            "both_pass":0,"ma_rejected_both_pass":0}
    phase_shadow_counts={"examined":0,"canonical_both_pass":0,
                         "any_phase_both_pass":0,"alternate_phase_only_both_pass":0,
                         "multi_phase_both_pass":0}
    swing_shadow_counts={"examined":0,"three_pullbacks":0,"contracting":0,
                         "narrow_base":0,"near_unbroken_pivot":0,"all_geometry_pass":0}
    missing_close_locations={};missing_close_patterns={}
    padding_rows_trimmed=0;tickers_with_padding_trimmed=0
    trailing_rows_trimmed=0;tickers_with_trailing_trimmed=0
    interior_null_gap_totals={key:0 for key in interior_all_null_gap_diagnostic([])}
    tickers_with_interior_null_gaps=0
    remaining_interior_gap_totals={key:0 for key in interior_all_null_gap_diagnostic([])}
    tickers_with_remaining_interior_gaps=0
    scan_started=time.monotonic();batch_attempted=0;batch_failed=0;batch_completed=0;batch_retries=0;row_failed=0;row_missing_ohlcv=0
    try:
        fx=json.loads((ROOT/"data/fx.json").read_text(encoding="utf-8"))
    except (OSError,ValueError):
        fx={}  # A missing exchange-rate file may never authorize liquidity.
    currency_checked=0;currency_rejected=0
    # Shadow evaluation only; never route legacy candidates to public signals.
    # Re-query only a bounded number of suspect ticker histories per slot.
    recovery_budget=12
    recovery_routes={}
    roundoff_recovery_needed=0
    roundoff_recovery_attempts=[]
    recovery_attempted=0
    recovery_verified=0
    recovery_rejected=0
    recovery_rejection_reasons={}
    partial_close_attempts=[]
    known_us_calendar_attempts=[]
    shadow={"legacy_eligible":0,"strict_eligible":0,"legacy_only":0,"strict_only":0,"neither":0,"compared":0}
    benchmark_bars=[]
    try:
        benchmark_frame,_=fetch_ohlcv_batch(yf,["SPY"])
        benchmark_bars=completed_sessions(dataframe_bars(single_ticker_ohlcv_frame(benchmark_frame,"SPY")),now.date())
    except (RuntimeError,ValueError,TypeError,KeyError):
        pass
    batches=provider_calendar_batches(tickers)
    # Stage only normalized bars, not provider frames: count gap demand
    # before spending the shared bounded retries on exact roundoff proof.
    prepared=[]
    same_response_corrections={}
    same_response_original={}
    same_response_recovered=[]
    split_basis_observations={}
    session_bars={}  # No current bar enters completed OHLCV history.
    history_boundaries={}  # Exact current issuer, not a bare ticker guess.
    for group in batches:
        batch_attempted+=1
        try:
            data,retries=fetch_ohlcv_batch(yf,group,same_response_exact=True) if capture_daily_transition_research else fetch_ohlcv_batch(yf,group)
            batch_retries+=retries
        except RuntimeError as exc:
            batch_failed+=1
            batch_retries+=1
            failures.append(str(exc));continue
        batch_completed+=1
        for ticker in group:
            try:
                frame=single_ticker_ohlcv_frame(data,ticker)
                boundary=reviewed_history_boundary(ticker,benchmark_identity_rows.get(ticker),now.date())
                if boundary:history_boundaries[ticker]=boundary
                if capture_daily_transition_research:
                    from same_response_ohlcv import adjusted_from_raw_bars,split_basis_conflicts
                    original=dataframe_bars(frame,include_reported_adjusted_close=True,include_open=True)
                    original=at_or_after_history_boundary(original,boundary)
                    conflicts=split_basis_conflicts(completed_sessions(original,now.date())[-320:])
                    if conflicts:split_basis_observations[ticker]=conflicts
                    raw_bars,corrections=adjusted_from_raw_bars(original)
                    # Only the bounded original selection tail is retained in
                    # memory; the archive receives hashes solely for near cases.
                    same_response_original[ticker]=completed_sessions(original,now.date())[-320:]
                    # Count only completed bars; the partial current session
                    # can veto a touched pivot but is never a historical signal.
                    corrections=[c for c in corrections if c["date"]<now.date().isoformat()]
                    if corrections:same_response_corrections[ticker]=corrections
                else:
                    raw_bars=at_or_after_history_boundary(dataframe_bars(frame,include_open=True),boundary)
                session_bars[ticker]=raw_bars[-8:]
                bars=completed_sessions(raw_bars,now.date())
                # Only batch-alignment padding before the first observed bar
                # can be removed. Gaps inside actual trading history remain fatal.
                bars,trimmed=trim_leading_provider_padding(bars)
                bars,trailing_trimmed=trim_trailing_provider_padding(bars)
                if ticker not in split_basis_observations and ticker in same_response_corrections and evaluable_recheck(bars,now.date()):
                    # Reconstruct the unnormalized adjusted endpoint exactly:
                    # the only changed value was one ULP beyond the unchanged
                    # reported adjusted close. This is a same-input comparison.
                    fields={(x["date"],x["field"]) for x in same_response_corrections[ticker]}
                    baseline=[{**b,**{k:math.nextafter(b["close"],d)
                        for k,d in (("low",math.inf),("high",-math.inf)) if (b["date"],k) in fields}} for b in bars]
                    if not evaluable_recheck(baseline,now.date()):same_response_recovered.append(ticker)
                gap_profile=interior_all_null_gap_diagnostic(bars)
                terminal_unpriced=bool(bars and all(bars[-1].get(k) is None
                    for k in ("close","high","low")))
                needs_recovery=ticker not in split_basis_observations and bool(gap_profile["gap_runs"] or terminal_unpriced) and not evaluable_recheck(bars,now.date()) and (boundary is None or len(bars)>=160)
                prepared.append((ticker,bars,trimmed,trailing_trimmed,gap_profile,needs_recovery))
            except (KeyError,ValueError,TypeError) as exc:
                row_failed+=1
                failures.append(f"{ticker}:{type(exc).__name__}")
    recovery_needed=sum(row[-1] for row in prepared)
    roundoff_recovery_budget=exact_roundoff_retry_budget(recovery_needed)
    # Only use slots left over after existing full-gap and roundoff reservations.
    # This never displaces a check from either existing route.
    reserved_full_gaps=min(recovery_budget,recovery_needed)
    remaining_partial_close_budget=min(recovery_budget-reserved_full_gaps,
                                        18-reserved_full_gaps-roundoff_recovery_budget)
    partial_close_needed=sum(row[0] not in split_basis_observations and not row[-1] and isolated_missing_close_index(row[1]) is not None
                             for row in prepared)
    # In same-response daily collection, standalone roundoff retries are not
    # used. Reserve at most six of that existing 18-ticker collective ceiling
    # for otherwise-evaluable exact US listings missing a calendar date.
    calendar_retry_budget=min(6,18-reserved_full_gaps-remaining_partial_close_budget) if capture_daily_transition_research else 0
    calendar_needed=[]
    if calendar_retry_budget:
        for ticker,bars,_,_,_,needs_recovery in prepared:
            if ticker in split_basis_observations or needs_recovery or not evaluable_recheck(bars,now.date()):continue
            canonical=benchmark_identity_rows.get(ticker)
            if session_integrity(bars,ticker,canonical,listing_directory,now)!="known_us_sessions_incomplete":continue
            listing=listing_directory.lookup(ticker)
            venue=listing.get("exchange") if isinstance(listing,dict) else None
            calendar_needed.append((venue not in {"NMS","NGM","NCM"},ticker))
    calendar_selected={t for _,t in sorted(calendar_needed)[:calendar_retry_budget]}
    if prepared:
        for ticker,bars,trimmed,trailing_trimmed,gap_profile,needs_recovery in prepared:
            original_raw=same_response_original.pop(ticker,())
            try:
                boundary=history_boundaries.get(ticker)
                if needs_recovery and recovery_attempted<recovery_budget:
                    recovery_attempted+=1
                    recovery_trace={}
                    try:
                        recovery_options={"listing_start":boundary["first_session"]} if boundary else {}
                        verified=(recover_independent_history(yf,ticker,bars,now.date(),recovery_trace,same_response_exact=True,**recovery_options)
                                  if capture_daily_transition_research else recover_independent_history(yf,ticker,bars,now.date(),recovery_trace,**recovery_options))
                    except (RuntimeError,ValueError,TypeError,KeyError) as exc:
                        verified=None
                        recovery_trace["rejection_reason"]="standalone_exception_"+type(exc).__name__
                        failures.append("standalone_recheck:"+ticker+":"+type(exc).__name__)
                    if verified is not None:
                        bars=verified
                        recovery_verified+=1
                        route=recovery_trace.get("verified_route","unknown")
                        recovery_routes[route]=recovery_routes.get(route,0)+1
                    else:
                        recovery_rejected+=1
                        reason=recovery_trace.get("rejection_reason","unclassified_rejection")
                        recovery_rejection_reasons[reason]=recovery_rejection_reasons.get(reason,0)+1
                if (ticker not in split_basis_observations and not needs_recovery and len(partial_close_attempts)<remaining_partial_close_budget
                        and (boundary is None or len(bars)>=160) and isolated_missing_close_index(bars) is not None):
                    partial_trace={"ticker":ticker}
                    partial_close_attempts.append(partial_trace)
                    repaired=recover_isolated_close(yf,ticker,quote_currencies.get(ticker),
                                                   bars,now.date(),partial_trace,**({"observed_window_only":True} if boundary else {}))
                    if repaired is not None:
                        bars=repaired
                if ticker in calendar_selected:
                    calendar_trace={"ticker":ticker}
                    known_us_calendar_attempts.append(calendar_trace)
                    restored=recover_known_us_calendar(yf,ticker,benchmark_identity_rows.get(ticker),
                        listing_directory,original_raw,now,calendar_trace,
                        listing_start=boundary["first_session"] if boundary else None)
                    if restored is not None:
                        original_raw,bars,session_bars[ticker],_,quote=restored
                        _record_scan_chart_metadata(chart_observations,ticker,quote,"USD")
                # Open is transient corroboration only, not a new feature or
                # a change to the original scanner's OHLCV/archive schema.
                for bar in bars:
                    bar.pop("open",None)
                    bar.pop("_close_is_missing",None)
                if (boundary is None or len(bars)>=160) and ohlc_roundoff_candidates(bars):
                    roundoff_recovery_needed+=1
                    # Same-response raw evidence has already adjudicated the
                    # exact endpoint. Never shop a revised response to repair
                    # an originally inconsistent range.
                    if not capture_daily_transition_research and len(roundoff_recovery_attempts)<roundoff_recovery_budget:
                        roundoff_audit={"ticker":ticker}
                        roundoff_recovery_attempts.append(roundoff_audit)
                        repaired=recover_ohlc_adjustment_roundoff(
                            yf,ticker,quote_currencies.get(ticker),bars,now.date(),roundoff_audit,
                            chart_observations=chart_observations
                        )
                        if repaired is not None:
                            bars=repaired
                # A standalone recovery must never bring predecessor bars back.
                bars=at_or_after_history_boundary(bars,history_boundaries.get(ticker))
                remaining_gap_profile=interior_all_null_gap_diagnostic(bars)
                tickers_with_remaining_interior_gaps+=int(remaining_gap_profile["gap_runs"]>0)
                for key,value in remaining_gap_profile.items():
                    if key=="max_run_rows":
                        remaining_interior_gap_totals[key]=max(remaining_interior_gap_totals[key],value)
                    else:
                        remaining_interior_gap_totals[key]+=value
                tickers_with_interior_null_gaps+=int(gap_profile["gap_runs"]>0)
                for key,value in gap_profile.items():
                    if key=="max_run_rows":
                        interior_null_gap_totals[key]=max(interior_null_gap_totals[key],value)
                    else:
                        interior_null_gap_totals[key]+=value
                padding_rows_trimmed+=trimmed
                tickers_with_padding_trimmed+=int(trimmed>0)
                trailing_rows_trimmed+=trailing_trimmed
                tickers_with_trailing_trimmed+=int(trailing_trimmed>0)
                checked+=bool(bars)
                row_missing_ohlcv+=int(not bool(bars))
                session_status=session_integrity(bars,ticker,benchmark_identity_rows.get(ticker),listing_directory,now)
                session_integrity_counts[session_status]=session_integrity_counts.get(session_status,0)+1
                research_calendar=(source_research_nordic_calendar(bars,ticker,benchmark_identity_rows.get(ticker),now.date())
                                   or source_research_swiss_calendar(bars,ticker,benchmark_identity_rows.get(ticker),now.date()))
                research_session_veto=(research_calendar is not None and research_calendar.get("state") not in ("known_nordic_sessions_complete","known_swiss_sessions_complete"))
                missing_session=session_status=="known_us_sessions_incomplete" or research_session_veto
                missing_reason="research_source_session_incomplete" if research_session_veto else "known_us_sessions_incomplete"
                if missing_session:missing_us_sessions.add(ticker)
                chart_unavailable=missing_session or ticker in split_basis_observations
                unavailable_reason="explicit_split_basis_conflict" if ticker in split_basis_observations else missing_reason
                # Preserve the established complete-session/price gate, then
                # independently veto an explicitly conflicted split basis.
                evaluable=not missing_session and evaluable_recheck(bars,now.date())
                if ticker in split_basis_observations:evaluable=False
                if evaluable:successful.append(ticker)
                trace={}
                if chart_unavailable:
                    signal=None
                    trace["first_rejection"]=unavailable_reason
                else:
                    signal=scan_bars(ticker,bars,now.date(),liquidity_floor=0,audit=trace)
                first=trace.get('first_rejection','unresolved')
                validated=trace.pop("recovery_validated_bars",None)
                if validated and evaluable:
                    validated=recovery_history(bars,now.date(),validated)
                cap=caps.get(ticker)
                cap_known=type(cap) in (int,float) and math.isfinite(cap)
                small=cap_known and cap<2_000_000_000
                group=("small_caps" if small else "mid_large_caps") if cap_known else "unknown_cap"
                bucket=recovery_funnel[group]
                bucket["observed"]+=1
                recovery_audit={}
                recovery_reason="missing_cap" if not cap_known else "ohlcv_not_evaluable" if not evaluable else "missing_validated_history"
                if evaluable and validated and cap_known:
                    setup=recovery_setup(validated,trace.get("technical_evidence_shadow",{}),
                                         relative_strength_shadow(bars,benchmark_bars),small,audit=recovery_audit)
                    recovery_reason=recovery_audit.get("first_rejection") or "unclassified_rejection"
                    for reason,n in recovery_audit.get("window_rejections",{}).items():
                        count_recovery(bucket,"window_rejection_counts",reason,n)
                    if setup:
                        recovery_reason="missing_or_invalid_volume"
                        volumes=[b.get("volume") for b in validated[-20:]]
                        if all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in volumes):
                            turnover=sum(v*b["close"] for v,b in zip(volumes,validated[-20:]))/20
                            currency=safe_quote_currency(yf,ticker,chart_observations=chart_observations)
                            usd=verified_usd_liquidity(turnover,currency,fx,now.date())
                            recovery_reason="unverified_usd_liquidity" if usd is None else "liquidity_below_floor"
                            if usd is not None and usd >= (1_000_000 if small else 5_000_000):
                                # Same observed history, existing USD floors and no extra requests.
                                demand=verified_pre_pivot_demand(
                                    validated,setup,closed_range_breakouts,cutoff=now.date(),
                                    session_evidence=heartbeat_us_session_evidence(
                                        ticker,currency,chart_observations.get(ticker),listing_directory,now))
                                recovery_rankings[group].append(
                                    {**setup,"ticker":ticker,"market_cap_index":cap,"usd_turnover20":round(usd,2),
                                     "pre_pivot_demand":demand,
                                     "verified_at":now.isoformat(),"risk_gate":"unknown"})
                                recovery_reason=None
                if evaluable and validated and cap_known:
                    transition_audit={}
                    technical=trace.get("technical_evidence_shadow") or {}
                    identity=benchmark_identity_rows.get(ticker)
                    currency=quote_currencies.get(ticker)
                    # Use exact unambiguous canonical quote identity and existing OHLCV;
                    # this watch path must not initiate an extra provider lookup.
                    if not heartbeat_transition_quote_identity(ticker,identity,currency,chart_observations):
                        stage_reason="unknown_or_conflicting_quote_identity"
                    else:
                        transition=heartbeat_pre_cross_setup(validated,technical,closed_range_breakouts,
                            cutoff=now.date(),small=small,audit=transition_audit,
                            session_evidence=heartbeat_us_session_evidence(
                                ticker,currency,chart_observations.get(ticker),listing_directory,now))
                        stage_reason=transition_audit.get("reason","unknown")
                        if transition is not None:
                            volumes=[b.get("volume") for b in validated[-20:]]
                            if all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in volumes):
                                turnover=sum(v*b["close"] for v,b in zip(volumes,validated[-20:]))/20
                                usd=verified_usd_liquidity(turnover,currency,fx,now.date())
                            else:
                                usd=None
                            if usd is None or usd<(1_000_000 if small else 5_000_000):
                                stage_reason="unverified_or_below_usd_turnover"
                            elif observed_session_pivot(session_bars.get(ticker),validated[-1],
                                    transition.get("resistance"),now.date())["state"]=="pivot_touched_or_breached":
                                stage_reason="current_session_pivot_touched_or_breached"
                            else:
                                heartbeat_transition_rows.append({**transition,"ticker":ticker,
                                  "verified_at":now.isoformat(),"usd_turnover20":round(usd,2),
                                  "market_cap_index":cap,"cap_group":group,"source":"yahoo:daily_ohlcv",
                                  "quote_currency_basis":"exact_canonical_index_row","risk_gate":"unknown"})
                    transition_rejections[stage_reason]=transition_rejections.get(stage_reason,0)+1
                if recovery_reason is None:
                    bucket["accepted"]+=1
                else:
                    count_recovery(bucket,"first_rejection_counts",recovery_reason)
                # Archive negative controls as well as positive signals. A
                # rejected pattern with valid prices is still a real observed
                # opportunity to test subsequent false negatives. No score or
                # success outcome is assigned at capture time.
                last=bars[-1] if evaluable else None
                early=anticipatory_base(validated,trace.get("technical_evidence_shadow",{}),
                    relative_strength_shadow(bars,benchmark_bars)) if evaluable and validated else {"status":"rejected","reason":"ohlcv_not_evaluable"}
                if early["status"]=="observed":
                    turnover=sum(b["close"]*b["volume"] for b in validated[-20:])/20
                    usd=verified_usd_liquidity(turnover,safe_quote_currency(yf,ticker,chart_observations=chart_observations),fx,now.date())
                    if usd is None or usd<(1_000_000 if small else 5_000_000):
                        early={"status":"rejected","reason":"usd_liquidity_unverified_or_below_floor"}
                    else:
                        early["usd_turnover20"]=round(usd,2)
                        early["cap_group_index_units"]=group
                geometry_early=anticipatory_geometry_shadow(validated,trace.get("technical_evidence_shadow",{})) if evaluable and validated else {"status":"unavailable","reason":"ohlcv_not_evaluable"}
                geometry_watch=None
                if geometry_early.get("alternative_pass") is True and cap_known:
                    local_turnover=sum(b["close"]*b["volume"] for b in validated[-20:])/20
                    geometry_currency=None
                    try:
                        geometry_instrument=yf.Ticker(ticker)
                        geometry_currency=geometry_instrument.fast_info.get("currency")
                    except Exception:
                        pass
                    geometry_usd=verified_usd_liquidity(local_turnover,geometry_currency,fx,now.date())
                    geometry_watch=geometry_watch_quality(geometry_early,trace.get("technical_evidence_shadow",{}),
                        relative_strength_shadow(bars,benchmark_bars),geometry_usd,group)
                    if geometry_watch is not None and geometry_currency=="USD":
                        # FastInfo.currency already reads and caches chart metadata
                        # on this same Ticker. Don't use FastInfo.exchange, whose
                        # distinct accessor can request an extra one-year series.
                        try:
                            chart_metadata=geometry_instrument.get_history_metadata()
                        except Exception:
                            chart_metadata=None
                        _record_scan_chart_metadata(chart_observations,ticker,chart_metadata,geometry_currency)
                        identity,listing=prospective_spy_identity(ticker,benchmark_identity_rows.get(ticker),
                            geometry_currency,universe_provenance["source_index_sha256"],
                            chart_observations.get(ticker),listing_directory,now)
                        if listing is not None:
                            geometry_watch["benchmark_listing_class"]=listing
                        if identity is not None:
                            geometry_watch["benchmark_identity"]=identity
                chart_review=None
                chart_bars,chart_scope=(None,unavailable_reason) if chart_unavailable else daily_chart_input(bars,validated if evaluable else None,now.date())
                chart_features=(trace.get("technical_evidence_shadow",{}) if chart_scope=="canonical_220_plus"
                    else technical_evidence_shadow(chart_bars) if chart_bars else None)
                chart_audit={"reason":chart_scope if not chart_bars else "unknown_cap"}
                if chart_bars and cap_known:
                    chart_review=daily_chart_setup(chart_bars,chart_features,
                        relative_strength_shadow(chart_bars,benchmark_bars),now.date(),audit=chart_audit,
                        session_bars=session_bars.get(ticker))
                    if chart_review:
                        turnover=sum(b["close"]*b["volume"] for b in chart_bars[-20:])/20
                        usd=verified_usd_liquidity(turnover,safe_quote_currency(yf,ticker,
                            chart_observations=chart_observations),fx,now.date())
                        if usd is None or usd<(1_000_000 if small else 5_000_000):
                            chart_audit["reason"]="usd_liquidity_unverified_or_below_floor"
                            chart_review=None
                        else:
                            chart_review.update(ticker=ticker,verified_at=now.isoformat(),
                                usd_turnover20=round(usd,2),cap_group_index_units=group,
                                source="yahoo:daily_ohlcv",first_rejection=first)
                            chart_review_rows.append(chart_review)
                            chart_audit["reason"]="fresh_candidate"
                chart_reason=chart_audit["reason"]
                chart_review_rejections[chart_reason]=chart_review_rejections.get(chart_reason,0)+1
                for reason,count in chart_audit.get("window_rejections",{}).items():
                    chart_review_window_rejections[reason]=chart_review_window_rejections.get(reason,0)+count
                ignition=measure_ignition(chart_bars,chart_features or {},now.date()) if chart_bars else {"status":"chart_unavailable"}
                early_stage=observe_stage(chart_bars,chart_features or {},now.date()) if chart_bars else {"status":"chart_unavailable"}
                if early_stage["status"]=="observed_stage":
                    early_stage["local_base_evidence"]=local_base_evidence(chart_bars,early_stage)
                # Measure the exact-first lane and a separate chronological
                # approach/reclaim window from the same existing chart.
                for observed_row,ready in ((ignition,"synchronized_transition_measured"),(early_stage,"observed_stage")):
                    if observed_row["status"]!=ready:continue
                    canonical=benchmark_identity_rows.get(ticker) or {}
                    currency=canonical.get("currency")
                    turnover=sum(b["close"]*b["volume"] for b in chart_bars[-20:])/20
                    usd=verified_usd_liquidity(turnover,currency,fx,now.date()) if cap_known and canonical.get("quote_type")=="EQUITY" else None
                    intraday=observed_session_pivot(session_bars.get(ticker),chart_bars[-1],observed_row["prior_high_cap"],now.date())
                    observed_row.update(ticker=ticker,local_turnover20=turnover,usd_turnover20=usd,
                        cap_group_index_units=group,canonical_currency=currency,
                        liquidity_floor_met=usd>=(1_000_000 if small else 5_000_000) if usd is not None else None,
                        same_session_pivot_evidence=intraday)
                geometry_first_case=None
                geometry_audit={"reason":chart_scope if not chart_bars else "unknown_cap"}
                if chart_bars and cap_known:
                    geometry_first_case=heartbeat_geometry_first(chart_bars,chart_features,now.date(),
                        audit=geometry_audit,session_bars=session_bars.get(ticker))
                    if geometry_first_case is not None:
                        # Reuse only already cached exact provider identity. Never initiate
                        # a new quote/FX request or imply missing liquidity is zero.
                        currency=quote_currencies.get(ticker)
                        cached_identity=(ticker in chart_observations and heartbeat_transition_quote_identity(
                            ticker,benchmark_identity_rows.get(ticker),currency,chart_observations))
                        turnover=sum(b["close"]*b["volume"] for b in chart_bars[-20:])/20
                        usd=verified_usd_liquidity(turnover,currency,fx,now.date()) if cached_identity else None
                        geometry_first_case.update(ticker=ticker,verified_at=now.isoformat(),
                            cap_group_index_units=group,local_turnover20=turnover,usd_turnover20=round(usd,2) if usd is not None else None,
                            liquidity_floor_met=usd>=(1_000_000 if small else 5_000_000) if usd is not None else None,
                            quote_identity_verified=bool(cached_identity),source="yahoo:daily_ohlcv")
                        stage=geometry_first_case["stage"]
                        if stage in ("approaching_sma150","fresh_sma150_reclaim"):
                            from same_response_ohlcv import geometry_anchor_raw_basis
                            anchor_basis=geometry_anchor_raw_basis(original_raw,chart_bars,geometry_first_case)
                            if anchor_basis is not None:
                                geometry_anchor_bases[ticker]=anchor_basis
                        if stage in ("approaching_sma150","fresh_sma150_reclaim") and (capture_daily_transition_research or geometry_first_watch_kind(geometry_first_case) is not None):
                            from daily_geometry_transition_research import field_digests, selection_input
                            daily_transition_anchor_fields[ticker]=field_digests(chart_bars,geometry_first_case["base_sessions"])
                            from same_response_ohlcv import POLICY as SAME_RESPONSE_POLICY, raw_basis_proof
                            selection=selection_input(chart_bars,geometry_first_case,normalization_policy=SAME_RESPONSE_POLICY)
                            daily_transition_selection_inputs[ticker]=selection
                            daily_transition_raw_basis_proofs[ticker]=raw_basis_proof(original_raw,chart_bars,selection)
                        geometry_first_stages[stage]=geometry_first_stages.get(stage,0)+1
                geometry_reason=geometry_audit["reason"]
                geometry_first_rejections[geometry_reason]=geometry_first_rejections.get(geometry_reason,0)+1
                watch_base_audit={}
                if early.get("status")=="observed" and observed_session_pivot(
                        session_bars.get(ticker),validated[-1] if validated else None,early.get("pivot"),now.date())["state"]=="pivot_touched_or_breached":
                    early={"status":"rejected","reason":"current_session_pivot_touched_or_breached"}
                if geometry_watch is not None and observed_session_pivot(
                        session_bars.get(ticker),validated[-1] if validated else None,geometry_watch.get("pivot"),now.date())["state"]=="pivot_touched_or_breached":
                    geometry_watch=None
                if early.get("status")=="observed":
                    proof=watch_base_evidence(validated,early,now.date())
                    watch_base_audit["anticipatory_base_v1"]=proof
                    if proof["state"] in ("confirmed_prior_breakout","anchor_conflict"):
                        early={"status":"rejected","reason":proof["state"]}
                    else:
                        early["watch_base_evidence"]=proof
                if geometry_watch is not None:
                    geometry_watch,proof=select_geometry_watch_base(validated,geometry_watch,now.date())
                    watch_base_audit["geometry_watch_v1"]=proof
                    if proof["state"] in ("confirmed_prior_breakout","anchor_conflict"):
                        geometry_watch=None
                    else:
                        geometry_watch["watch_base_evidence"]=proof
                research_rows.append({"ticker":ticker,"evaluable":evaluable,
                    **({"research_source_calendar_evidence":research_calendar} if research_calendar is not None else {}),
                    **({"reviewed_history_boundary":history_boundaries[ticker]} if ticker in history_boundaries else {}),
                    **({"split_basis_conflicts":split_basis_observations[ticker]} if ticker in split_basis_observations else {}),
                    "watch_base_audit":watch_base_audit or None,
                    "geometry_watch":geometry_watch,
                    "daily_chart_setup":chart_review,
                    "heartbeat_geometry_first_research":geometry_first_case,
                    "heartbeat_first_ignition_research":ignition,
                    "heartbeat_early_cycle_stage":early_stage,
                    "heartbeat_geometry_first_adjudication":geometry_reason,
                    "daily_chart_evaluable":bool(chart_bars),
                    "daily_chart_history_scope":chart_scope,
                    "daily_chart_history_sessions":min(len(chart_bars),300) if chart_bars else None,
                    "daily_chart_last_session":chart_bars[-1]["date"] if chart_bars else None,
                    "daily_chart_short_history_features":chart_features if chart_scope=="complete_160_219" else None,
                    "daily_chart_first_adjudication":chart_reason,
                    "anticipatory_base":early,
                    "anticipatory_geometry_shadow":geometry_early,
                    "last_session":last["date"] if last else None,
                    "adjusted_close":round(float(last["close"]),6) if last else None,
                    "price_basis":"yahoo_auto_adjusted_daily_close" if last else None,
                    "asof_base_price_anchor":trace.get("asof_base_price_anchor"),
                    "first_rejection":first,
                    "trend_phase":trace.get("trend_phase"),
                    "geometry_shadow":trace.get("geometry_shadow"),
                    "ma_structure_shadow":trace.get("ma_structure_shadow"),
                    "emerging_base_shadow":trace.get("emerging_base_shadow"),
                    "research_prebreakout_lineage":trace.get("research_prebreakout_lineage"),
                    "swing_geometry_shadow":trace.get("swing_geometry_shadow"),
                    "geometry_phase_shadow":trace.get("geometry_phase_shadow"),
                    "technical_evidence_shadow":trace.get("technical_evidence_shadow"),
                    "relative_strength_shadow":relative_strength_shadow(bars,benchmark_bars) if evaluable else None,
                    "ma_failed_checks":trace.get("moving_average_failed_checks",[]),
                    "no_future_outcome_at_capture":True})
                gate_exclusions[first]=gate_exclusions.get(first,0)+1
                geometry=trace.get("geometry_shadow")
                swing=trace.get("swing_geometry_shadow")
                if isinstance(swing,dict) and swing.get("status")=="measured":
                    swing_shadow_counts["examined"]+=1
                    swing_shadow_counts["three_pullbacks"]+=int(swing.get("legs_found",0)>=3)
                    swing_shadow_counts["contracting"]+=int(swing.get("sequential_contraction_pass") is True)
                    swing_shadow_counts["narrow_base"]+=int(swing.get("base_width_pass") is True)
                    swing_shadow_counts["near_unbroken_pivot"]+=int(swing.get("below_pivot_pass") is True)
                    swing_shadow_counts["all_geometry_pass"]+=int(swing.get("all_geometry_pass") is True)
                phase=trace.get("geometry_phase_shadow")
                if isinstance(phase,dict):
                    phase_shadow_counts["examined"]+=1
                    canonical=phase.get("canonical_both_pass") is True
                    both=phase.get("both_pass_count",0)
                    phase_shadow_counts["canonical_both_pass"]+=int(canonical)
                    phase_shadow_counts["any_phase_both_pass"]+=int(both>0)
                    phase_shadow_counts["alternate_phase_only_both_pass"]+=int(both>0 and not canonical)
                    phase_shadow_counts["multi_phase_both_pass"]+=int(both>=3)
                if isinstance(geometry,dict):
                    geometry_shadow_counts["examined"]+=1
                    for key in ("base_width_pass","contractions_pass","both_pass"):
                        geometry_shadow_counts[key]+=int(geometry.get(key) is True)
                    if first=="moving_average_structure" and geometry.get("both_pass") is True:
                        geometry_shadow_counts["ma_rejected_both_pass"]+=1
                if first=="invalid_ohlcv_or_date":
                    detail=trace.get("invalid_ohlcv_detail","unclassified")
                    invalid_ohlcv_details[detail]=invalid_ohlcv_details.get(detail,0)+1
                    if detail=="invalid_or_missing_close":
                        position=trace.get("missing_close_bar_location","unclassified")
                        pattern=trace.get("missing_close_pattern","unclassified")
                        missing_close_locations[position]=missing_close_locations.get(position,0)+1
                        missing_close_patterns[pattern]=missing_close_patterns.get(pattern,0)+1
                if first=="moving_average_structure":
                    for failed_check in trace.get("moving_average_failed_checks",[]):
                        ma_gate_failure_counts[failed_check]=ma_gate_failure_counts.get(failed_check,0)+1
                legacy=None if chart_unavailable else scan_bars(ticker,bars,now.date(),strict_quality=False)
                shadow["compared"]+=1
                shadow["legacy_eligible"]+=int(legacy is not None)
                shadow["strict_eligible"]+=int(signal is not None)
                shadow["legacy_only"]+=int(legacy is not None and signal is None)
                shadow["strict_only"]+=int(signal is not None and legacy is None)
                shadow["neither"]+=int(legacy is None and signal is None)
                if legacy is not None:
                    shadow_cases.append(quality_shadow_record(legacy,signal))
                if signal and observed_session_pivot(session_bars.get(ticker),
                        validated[-1] if validated else None,signal.get("resistance"),now.date())["state"]=="pivot_touched_or_breached":
                    continue
                if signal:
                    # Only after structural screening: avoid per-ticker metadata calls
                    # for the entire rotating universe. Quote currency must come from
                    # the provider, not ticker suffix or a guessed exchange.
                    currency_checked+=1
                    currency=safe_quote_currency(yf,ticker,chart_observations=chart_observations)
                    diagnostics=signal["quantitativeDiagnostics"]
                    local_turnover=diagnostics.get("averageDollarVolume20")
                    liquidity=strict_liquidity_diagnostics(local_turnover,currency,fx,now.date())
                    if liquidity is None:
                        currency_rejected+=1
                        continue
                    diagnostics.update(liquidity)
                    signal["scanner_verified_at"]=now.isoformat()
                    signal["strict_base_lineage_revision"]=STRICT_BASE_LINEAGE_REVISION
                    found.append(signal)
            except (KeyError,ValueError,TypeError) as exc:
                row_failed+=1
                failures.append(f"{ticker}:{type(exc).__name__}")
    # A failed OHLCV download is not an observed rejection. Invalidate only a\n    # ticker whose bars were actually read; per-row 18h expiry still applies.
    # A rechecked ticker which now fails must disappear; never promote stale cache.
    retained=[r for r in recent_verified_signals(watch_previous,successful,now)
              if r["ticker"] not in fund_exclusions and r["ticker"] not in warrant_exclusions
              and r["ticker"] not in missing_us_sessions]
    by={signal["ticker"]:signal for signal in retained}
    by.update({signal["ticker"]:signal for signal in found})
    audit=scanner_coverage_audit(previous,successful,successful,now,eligible,retained,found,
                                 eligible_tickers=eligible_universe_tickers(stocks))
    earnings_risks=earnings_risk_from_latest(ROOT/'data/earnings-latest.json',now.date(),list(by))
    for signal in by.values(): signal['earningsRiskGate']=earnings_risks.get(signal['ticker'],{'status':'unknown'})
    published,focus=published_signals_with_focus(list(by.values()),now.date(),earnings_risks=earnings_risks)
    earnings_audit=earnings_event_diagnostic(ROOT/"data/earnings-latest.json",now.date(),[r["ticker"] for r in published])
    slot_telemetry={"batches_attempted":batch_attempted,"batches_completed":batch_completed,
        "batches_failed":batch_failed,"batches_retried":batch_retries,"rows_attempted":len(tickers),
        "rows_with_any_ohlcv":checked,"rows_without_ohlcv":row_missing_ohlcv,
        "rows_with_processing_error":row_failed,"rows_evaluable":len(set(successful)),
        "duration_seconds":round(time.monotonic()-scan_started,3),
        "measurement":"slot_observed_not_full_universe_or_provider_rate_limit_estimate"}
    observed_names={row["ticker"] for row in research_rows}
    research_rows.extend({"ticker":ticker,"evaluable":False,"last_session":None,
        "adjusted_close":None,"price_basis":None,
        "first_rejection":"provider_batch_unobserved","geometry_shadow":None,
        "ma_failed_checks":[],"no_future_outcome_at_capture":True}
        for ticker in tickers if ticker not in observed_names)
    scan_quality=slot_quality_audit(slot_telemetry,audit)
    scan_quality.update(slot_ohlcv_integrity_audit(len(tickers),gate_exclusions))
    observed_features=[r["technical_evidence_shadow"] for r in research_rows
        if r.get("evaluable") is True and isinstance(r.get("technical_evidence_shadow"),dict)
        and r["technical_evidence_shadow"].get("status")=="measured"]
    feature_fields=("atr14_pct","atr14_to_atr60","realized_vol10_to_vol40",
                    "volume9_to_prior40","return20_pct","return60_pct",
                    "efficiency20","close_position20","atr14_to_prior46",
                    "normalized_obv_change20","chaikin_money_flow20")
    feature_audit={"scope":"current_slot_evaluable_ohlcv_including_rejected_patterns",
        "measured_rows":len(observed_features),
        "available_by_metric":{key:sum(type(f.get(key)) in (int,float)
            and math.isfinite(f[key]) for f in observed_features) for key in feature_fields},
        "atr_contraction_below_0_8":sum(type(f.get("atr14_to_atr60")) in (int,float)
            and f["atr14_to_atr60"]<.8 for f in observed_features),
        "volume_dry_below_0_8":sum(type(f.get("volume9_to_prior40")) in (int,float)
            and f["volume9_to_prior40"]<.8 for f in observed_features),
        "index_relative_strength_unobserved":True,
        "not_an_eligibility_gate_or_predictive_validation":True}
    # A scanner version is part of evidence provenance. Older signals must not
    # be carried into a new model merely because their timestamps are fresh.
    for signal in published:
        signal["early_setup_policy_version"] = EARLY_SETUP_POLICY_VERSION
    # Carry forward only recent, unattempted observations; any attempted
    # ticker is removed unless it independently qualifies again.
    heartbeat_slot=freeze_heartbeat_slot(recovery_rankings,now.isoformat())
    attempted_names={row["ticker"] for row in research_rows}
    prior_rankings=watch_previous.get("recovery_setup_rankings",{})
    for group,items in recovery_rankings.items():
        for item in prior_rankings.get(group,[]):
            try:
                ticker=item["ticker"]
                stamp=datetime.fromisoformat(item["verified_at"])
                age=(now-stamp).total_seconds()/3600
                if ticker in attempted_names or ticker not in caps or not 0<=age<=36:
                    continue
                if item.get("score_kind")!="heuristic_not_calibrated" or item.get("breakout_already_observed") is not False:
                    continue
                items.append(item)
            except (KeyError,TypeError,ValueError):
                continue
    joint_identity_capture=freeze_joint_outcome_benchmark_identities(
        research_rows,benchmark_identity_rows,chart_observations,universe_provenance["source_index_sha256"],
        now,directory=listing_directory)
    geometry_cases=[r["heartbeat_geometry_first_research"] for r in research_rows if r.get("heartbeat_geometry_first_research")]
    long_cache={}
    ready_geometry=[r for r in geometry_cases if geometry_first_watch_kind(r) is not None]
    controls=[r for r in geometry_cases if geometry_first_watch_kind(r) is None]
    cycle_checks=attach_structural_cycles(ready_geometry,yf,benchmark_identity_rows,now,cache=long_cache,anchor_bases=geometry_anchor_bases)
    # Share the pre-existing maximum four unique long reads across all observed
    # research rows. A ticker seen in both lanes gets one same-response read.
    ignition_status={};ignition_rows=[];stage_status={};stage_rows=[]
    for observation in research_rows:
        for key,ready,counts,rows in (
                ("heartbeat_first_ignition_research","synchronized_transition_measured",ignition_status,ignition_rows),
                ("heartbeat_early_cycle_stage","observed_stage",stage_status,stage_rows)):
            row=observation.get(key) or {"status":"chart_unavailable"}
            status=row["status"];counts[status]=counts.get(status,0)+1
            if status==ready:rows.append(row)
    ignition_checks=0;stage_checks=0
    # Closest to true dated resistance first, no forced quota. Exact-first
    # research stays independently measured even if the expanded lane overlaps.
    lanes=[(r,"ignition",r["high_cap_gap_pct"]) for r in ignition_rows]
    lanes.extend((r,"stage",r["cap_gap_high_pct"]) for r in stage_rows)
    def research_priority(item):
        r,lane,gap=item;local=r.get("local_base_evidence") if lane=="stage" else None
        return (r.get("liquidity_floor_met") is not True,local is None,
                local["median_span_pct"] if local else float("inf"),local["gap_pct"] if local else gap,r["ticker"],lane)
    for row,lane,gap in sorted(lanes,key=research_priority):
        key=(row["ticker"],row["canonical_currency"])
        if row.get("liquidity_floor_met") is not True:
            row["long_context"]={"state":"unknown","reason":"liquidity_below_floor_or_unverified"}
        elif row["same_session_pivot_evidence"]["state"]=="pivot_touched_or_breached":
            row["long_context"]={"state":"unknown","reason":"same_session_pivot_touched"}
        elif key not in long_cache and cycle_checks+ignition_checks+stage_checks>=4:
            row["long_context"]={"state":"unknown","reason":"shared_long_history_budget_exhausted"}
        else:
            reused=key in long_cache
            if not reused:
                if lane=="ignition":ignition_checks+=1
                else:stage_checks+=1
            row["long_context"]=observe_ignition_context(yf,row,now,long_cache,canonical=benchmark_identity_rows.get(row["ticker"]))
            row["shared_long_response_reused"]=reused
            if lane=="stage" and (row.get("local_base_evidence") or row["long_context"].get("reason")=="frozen_ignition_anchor_mismatch"):
                row["independent_long_response"]=independent_long_stage_capture(
                    long_cache.get(key),row,benchmark_identity_rows.get(row["ticker"]) or {},fx,listing_directory,now)
    cycle_checks+=attach_structural_cycles(controls,yf,benchmark_identity_rows,now,
        limit=max(0,4-cycle_checks-ignition_checks-stage_checks),cache=long_cache,anchor_bases=geometry_anchor_bases)
    # A local-base watch uses the fresh independent same-response observation
    # only; never splice changed fields from the former frozen stage.
    local_rows=[]
    for row in stage_rows:
        ind=row.get("independent_long_response") or {}
        if ind.get("status")!="independent_stage_observed" or not ind.get("local_base_evidence"):continue
        ticker=row["ticker"];identity=benchmark_identity_rows.get(ticker) or {}
        watch={"policy":LOCAL_BASE_POLICY,"research_only":True,"no_eligibility_effect":True,
            "probability_calibrated":False,"ticker":ticker,"verified_at":now.isoformat(),
            "source_read_at":ind.get("observed_at"),"last_session":ind["fresh_stage"]["last_session"],
            "basis":"frozen_original" if ind["fresh_stage"]["anchor_sha256"]==row["anchor_sha256"] else "independent_long_response",
            "canonical_identity":{k:identity.get(k) for k in ("ticker","name","currency","quote_type")},
            "provider_quote":{"symbol":ind.get("provider_symbol"),"currency":ind.get("provider_currency"),
                "exchangeName":ind.get("provider_exchange"),"instrumentType":ind.get("provider_type")},
            "session_integrity":ind.get("session_integrity"),"cap_group_index_units":row["cap_group_index_units"],
            "usd_turnover20":ind.get("usd_turnover20"),"stage_evidence":ind["fresh_stage"],
            "local_base_evidence":ind["local_base_evidence"],"long_context":ind["long_context"],
            "same_session_pivot_evidence":ind["local_same_session_pivot_evidence"],
            **({"local_preparation_raw_basis":ind["local_preparation_raw_basis"]}
               if "local_preparation_raw_basis" in ind else {})}
        if local_base_watch_valid(watch):local_rows.append(watch)
    local_watch={"policy":LOCAL_BASE_POLICY,"scope":"observed_recent_same_day_research_only",
        "captured_at":now.isoformat(),"research_only":True,"probability_calibrated":False,
        "no_eligibility_effect":True,"rows":local_rows}
    ignition_research={"policy":IGNITION_POLICY,"research_only":True,"probability_calibrated":False,
        "no_eligibility_effect":True,"captured_at":now.isoformat(),"status_counts":ignition_status,
        "shared_long_history_checks":ignition_checks,"rows":ignition_rows}
    stage_research={"policy":STAGE_POLICY,"research_only":True,"probability_calibrated":False,
        "no_eligibility_effect":True,"captured_at":now.isoformat(),"status_counts":stage_status,
        "shared_long_history_checks":stage_checks,"rows":stage_rows}
    # The original frozen observations remain in research_rows. Only a
    # completely remeasured same-response candidate can replace a display
    # candidate and its corresponding forward selection hashes.
    for i,original in enumerate(geometry_cases):
        ticker=original["ticker"]
        canonical=benchmark_identity_rows.get(ticker) or {}
        observed=long_cache.get((ticker,canonical.get("currency")))
        rechecked=independent_long_geometry_capture(observed,original,canonical,listing_directory,
                    chart_observations,fx,now,daily_transition_selection_inputs.get(ticker),
                    daily_transition_raw_basis_proofs.get(ticker))
        if rechecked is None:continue
        fresh,fields,selection,basis=rechecked
        geometry_cases[i]=fresh
        daily_transition_anchor_fields[ticker]=fields
        daily_transition_selection_inputs[ticker]=selection
        daily_transition_raw_basis_proofs[ticker]=basis
        if ticker not in chart_observations:
            chart_observations[ticker]={k:observed["quote"].get(k) for k in ("symbol","currency","exchangeName","instrumentType")}
    geometry_watch=build_geometry_first_watch(
        geometry_cases,watch_previous,set(tickers),eligible_universe_tickers(stocks),benchmark_identity_rows,chart_observations,fx,now,
        lambda ticker:observe_geometry_watch_quote(yf,ticker,chart_observations),require_structural_cycle=True)
    geometry_watch["structural_cycle_checks"]=cycle_checks
    geometry_watch["structural_cycle_check_budget"]=4
    transition_research=None
    if capture_daily_transition_research:
        from daily_geometry_transition_research import capture
        transition_research=capture(
            geometry_cases,
            geometry_watch,benchmark_identity_rows,chart_observations,fx,now,
            lambda ticker:observe_geometry_watch_quote(yf,ticker,chart_observations),
            anchor_fields=daily_transition_anchor_fields,selection_inputs=daily_transition_selection_inputs,
            directory_rows=listing_directory._rows,raw_basis_proofs=daily_transition_raw_basis_proofs)
    payload={"schema":"vestra_prebreakout_v1","generated_at":now.isoformat(),
              "chart_session_policy":chart_session_policy,
             "early_setup_policy_version":EARLY_SETUP_POLICY_VERSION,
             "attempted":len(tickers),"with_ohlcv":checked,"evaluable_ohlcv":len(set(successful)),"eligible_universe":eligible,"universe_provenance_audit":universe_provenance,"coverage_this_slot":round(checked/eligible,4) if eligible else None,"coverage_scope":"rotating_single_scan_slot_not_full_universe","daily_capacity_ceiling":daily_coverage_capacity(eligible),"rotation_plan_audit":rotation_plan,"slot_selection_audit":slot_selection_audit,"scan_unique_tickers":len(set(tickers)),"download_batches_planned":len(batches),"download_batch_size":15,"provider_batch_grouping":"quoted_suffix_calendar_proxy_not_verified_exchange","scan_slot_telemetry":slot_telemetry,"scan_quality_audit":scan_quality,"scan_anchor_duplicates":0,"new_signals":len(found),"retained_verified_signals":len(retained),"ranked_scope":"verified_recent_cross_slot_not_full_universe","coverage_audit_24h":{k:v for k,v in audit.items() if k!="observations"},"coverage_observations_24h":audit["observations"],"liquidity_currency_checked":currency_checked,"liquidity_currency_rejected":currency_rejected,"quality_model":"vcp_before_pivot_v3","scan_slot_utc":now.hour//6,
             "research_observations":{"scope":"current_observed_slot_only","source":"yahoo_auto_adjusted_daily_ohlcv",
                 "captured_at":now.isoformat(),"rows":sorted(research_rows,key=lambda r:r["ticker"]),
                 "joint_outcome_benchmark_identity_capture":joint_identity_capture,
                 "benchmark_listing_identity_policy":listing_identity_policy,
                 "point_in_time_capture_not_historical_reconstruction":True,
                 "no_future_labels_or_success_probabilities":True},
             "heartbeat_geometry_first_research":{"policy":"heartbeat_geometry_first_research_v1",
                 "captured_at":now.isoformat(),"scope":"current_observed_slot_only",
                 "first_adjudication_counts":geometry_first_rejections,"stage_counts":geometry_first_stages,
                 "research_only":True,"probability_calibrated":False,"no_canonical_eligibility_effect":True},
             "heartbeat_geometry_first_watch":geometry_watch,
             "heartbeat_first_ignition_research":ignition_research,
             "heartbeat_early_cycle_stage":stage_research,
             "heartbeat_local_base_watch":local_watch,
             **({"daily_geometry_transition_capture":transition_research} if transition_research is not None else {}),
             "daily_chart_review":{**daily_chart_review(watch_previous,chart_review_rows,set(tickers),eligible_universe_tickers(stocks),now),
                 "slot_adjudication":{"scope":"current_slot_processed_tickers_only",
                   "processed":sum(chart_review_rejections.values()),
                   "first_adjudication_counts":chart_review_rejections,
                   "daily_chart_evaluable":sum(r.get("daily_chart_evaluable") is True for r in research_rows),
                    "chart_session_integrity_counts":session_integrity_counts,
                   "short_complete_history_evaluable":sum(r.get("daily_chart_history_scope")=="complete_160_219" for r in research_rows),
                   "short_complete_history_candidates":sum(r.get("history_scope")=="complete_160_219" for r in chart_review_rows),
                   "fresh_geometry_modes":{mode:sum(r.get("geometry_mode")==mode for r in chart_review_rows)
                       for mode in ("narrow_base","broad_heartbeat_base")},
                   "legacy_vcp_coverage_unchanged":True,
                   "geometry_window_rejection_counts":chart_review_window_rejections,
                   "not_probability_or_performance":True}},
             "errors":failures[:8],"gate_funnel":{"scope":"current_observed_slot_only","method":"first_failing_gate_in_order_not_independent_gate_intersections",
                 "observed_rows":sum(gate_exclusions.values()),"first_rejection_counts":dict(sorted(gate_exclusions.items())),
                 "structurally_passed":gate_exclusions.get("passed_structural_gates",0),
                 "currency_or_usd_liquidity_rejections_after_structural_pass":currency_rejected,
                 "missing_downloads_not_negative_evidence":True,"probability_or_forward_performance":None},
             "provider_padding_audit":{"scope":"boundary_all_four_ohlcv_null_only",
                 "tickers_with_trimmed_prefix":tickers_with_padding_trimmed,
                 "null_prefix_rows_trimmed":padding_rows_trimmed,
                 "tickers_with_trimmed_suffix":tickers_with_trailing_trimmed,
                 "null_suffix_rows_trimmed":trailing_rows_trimmed,
                 "interior_or_partial_rows_never_trimmed":True,
                 "not_eligibility_or_performance":True},
             "vcp_phase_robustness_audit":{**phase_shadow_counts,
                 "method":"fixed_20_session_windows_shifted_0_to_10_past_sessions",
                 "research_only_not_signal_or_backtest":True},
             "vcp_swing_geometry_audit":{**swing_shadow_counts,
                 "method":"confirmed_radius3_local_extrema_last120_closed_bars",
                 "research_only_no_promotion_or_backtest":True},
             "technical_feature_audit":feature_audit,
             "known_us_calendar_recovery_audit":{"policy":"exact_raw_known_us_calendar_recovery_v1",
                 "needed":len(calendar_needed),"attempted":len(known_us_calendar_attempts),
                 "verified":sum(row.get("verified") is True for row in known_us_calendar_attempts),
                 "max_per_slot":calendar_retry_budget,"shared_retry_ticker_ceiling":18,
                 "observations":known_us_calendar_attempts,"no_imputation_or_signal_promotion":True},
             "standalone_gap_recovery_audit":{"method":"independent_single_ticker_ohlcv_with_exact_overlap_checks",
                 "attempted":recovery_attempted,"verified":recovery_verified,
                 "rejected":recovery_rejected,"max_per_slot":recovery_budget,
                 "needed":recovery_needed,"not_attempted":recovery_needed-recovery_attempted,
                 "verified_by_route":recovery_routes,
                 "rejection_reason_counts":dict(sorted(recovery_rejection_reasons.items())),
                 "no_imputation":True,"not_signal_or_performance":True},
             "isolated_close_recovery_audit":{
                 "method":"exact_provider_instrument_session_and_observed_open_range_volume",
                 "needed":partial_close_needed,
                 "max_per_slot":remaining_partial_close_budget,
                 "attempted":len(partial_close_attempts),
                 "verified":sum(row.get("verified") is True for row in partial_close_attempts),
                 "observations":partial_close_attempts,"no_imputation":True},
             **({"same_response_adjustment_audit":{
                 "policy":"same_response_exact_endpoint_v1",
                 "scope":"daily_independent_collection_only",
                 "tickers_with_proved_endpoints":len(same_response_corrections),
                 "endpoints":sum(len(c) for c in same_response_corrections.values()),
                 "observations":same_response_corrections,
                 "same_input_canonical_recovered_tickers":sorted(same_response_recovered),
                 "daily_chart_evaluable_recovered_tickers":sorted(set(same_response_recovered)&
                    {r["ticker"] for r in research_rows if r.get("daily_chart_evaluable") is True}),
                 "no_additional_provider_calls":True,"no_imputation":True}}
                 if capture_daily_transition_research else {}),
             "ohlc_adjustment_roundoff_audit":{
                 "method":"exact_provider_raw_endpoint_equals_raw_close",
                 "needed":roundoff_recovery_needed,"max_per_slot":roundoff_recovery_budget,
                 "combined_recheck_ticker_cap":18,
                 "reserved_gap_attempts":min(recovery_budget,recovery_needed),
                 "extra_exact_capacity_from_unused_gap_budget":roundoff_recovery_budget-6,
                 "attempted":len(roundoff_recovery_attempts),
                 "verified":sum(row["status"]=="verified_exact_adjustment_roundoff"
                                for row in roundoff_recovery_attempts),
                 "observations":roundoff_recovery_attempts,"no_imputation":True},
             "interior_all_null_gap_audit":{"scope":"all_observed_slot_series_diagnostic_only",
                 "measurement_stage":"before_independent_recovery",
                 "tickers_with_gaps":tickers_with_interior_null_gaps,
                 **interior_null_gap_totals,
                 "weekday_is_not_proof_of_trading_session":True,
                 "no_rows_removed_or_imputed":True,
                 "not_strategy_performance":True},
             "remaining_interior_all_null_gap_audit":{"scope":"all_observed_slot_series_after_independent_recovery",
                 "tickers_with_gaps":tickers_with_remaining_interior_gaps,
                 **remaining_interior_gap_totals,
                 "no_rows_removed_or_imputed":True,
                 "not_strategy_performance":True},
             "invalid_ohlcv_detail_audit":{"scope":"first_invalid_bar_in_current_slot",
                 "first_rejected_rows":gate_exclusions.get("invalid_ohlcv_or_date",0),
                 "reason_counts":dict(sorted(invalid_ohlcv_details.items())),
                 "missing_close_bar_location_counts":dict(sorted(missing_close_locations.items())),
                 "missing_close_row_pattern_counts":dict(sorted(missing_close_patterns.items())),
                 "diagnostic_only_no_bar_repair":True,
                 "not_strategy_performance":True},
              "moving_average_failure_audit":{"scope":"first_rejected_by_moving_average_in_current_slot",
                  "method":"nonexclusive_failed_conditions_not_independent_gate_pass_rates",
                  "first_rejected_rows":gate_exclusions.get("moving_average_structure",0),
                  "failed_condition_counts":dict(sorted(ma_gate_failure_counts.items())),
                  "not_signal_or_forward_performance":True},
             "independent_base_geometry_audit":{"scope":"current_slot_valid_fresh_histories_including_ma_rejections",
                 "method":"same_observed_bars_no_ma_eligibility_override",
                 **geometry_shadow_counts,"not_signal_or_forward_performance":True},
             "quality_filter_shadow":{"method":"same_bars_current_slot_counterfactual_not_historical_backtest","not_probability":True,**shadow},
             "quality_shadow_cases":{"purpose":"prospective_same_slot_comparison_not_dashboard_candidates",
                  "outcomes_available":False,"records":sorted(shadow_cases,key=lambda x:(x["ticker"],x["date"]))},
             "daily_focus":focus,"earnings_event_diagnostic":earnings_audit,
             "earnings_pick_gate":{"method":"conservative_17_calendar_day_proxy_not_exact_exchange_sessions",
                 "unknown":sum(v["status"]=="unknown" for v in earnings_risks.values()),
                 "near_term":sum(v["status"]=="near_term" for v in earnings_risks.values()),
                 "dated_beyond_buffer":sum(v["status"]=="dated_beyond_buffer" for v in earnings_risks.values())},
             "capitalization_currency_shadow":capitalization_currency_shadow(stocks,fx,now.date()),
             "recovery_gate_funnel":{"scope":"current_observed_slot_only","method":"first_rejection_per_ticker_window_counts_not_unique_tickers","not_predictive_validation":True,"by_cap_group":recovery_funnel},
             "heartbeat_same_slot_capture":heartbeat_slot,
             "heartbeat_sma150_transition":{"policy":HEARTBEAT_PRE_CROSS_POLICY,
                 "captured_at":now.isoformat(),"probability_calibrated":False,
                 "first_adjudication_counts":transition_rejections,
                 "rows":sorted(heartbeat_transition_rows,key=lambda row:(
                     row["stage"]!="first_close_above_sma150",abs(row["ma150_distance_pct"]),row["ticker"]))},
             "recovery_setup_rankings":{"scope":"rolling_36h_last_observation","capitalization_boundary_index_units":2_000_000_000,
                 "minimum_universe_cap_index_units":300_000_000,"probability_calibrated":False,
                 **{k:sorted(v,key=lambda x:(
                     not (x.get("verified_at")==now.isoformat() and
                          (x.get("pre_pivot_demand") or {}).get("stage")=="watch_before_breakout"),
                     -x["setup_score"],x["ticker"]))[:50] for k,v in recovery_rankings.items()}},
             "signals":published}
    OUTPUT.write_text(json.dumps(payload,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in payload.items() if k!="signals"}))

if __name__=="__main__":main()
