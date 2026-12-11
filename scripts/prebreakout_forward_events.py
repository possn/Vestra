#!/usr/bin/env python3
"""Prospective breakout-event observation from immutable published signal metadata.

Research only: excludes signal/publication sessions and demands complete daily OHLCV.
This does not imply executable trades or a calibrated probability.
"""
from datetime import datetime, timezone, date, timedelta
import math

def reconcile_pivot(signal:dict, bars:list[dict], rounding_tolerance:float=0.00002):
    """Verify same-session adjusted close, then rescale the archived pivot.

    The original observation must include its point-in-time adjusted close.
    Only rounding-scale differences are accepted. Any material corporate-action
    re-scaling requires separate independent provenance and abstains here.
    """
    try:
        original=float(signal["signalClose"])
        pivot=float(signal["resistance"])
        day=date.fromisoformat(str(signal["date"])[:10])
        match=[float(bar["close"]) for bar in bars if date.fromisoformat(str(bar["date"])[:10])==day]
    except (KeyError,ValueError,TypeError,OverflowError):
        return None
    if (signal.get("signalPriceBasis")!="yahoo_auto_adjusted_asof_publication" or
        len(match)!=1 or not all(math.isfinite(x) and x>0 for x in (original,pivot,match[0]))):
        return None
    ratio=match[0]/original
    # Scanner archives prices to five decimal places. A percentage tolerance
    # could incorrectly bless small post-publication dividend adjustments.
    if not math.isfinite(ratio) or abs(match[0]-original)>rounding_tolerance:
        return None
    return pivot*ratio


def price_basis_diagnostic(signal:dict,bars:list[dict])->str:
    """Explain non-reconciliation without inventing a price adjustment factor."""
    if signal.get("signalPriceBasis")!="yahoo_auto_adjusted_asof_publication":
        return "unverified_signal_price_basis"
    try:
        original=float(signal["signalClose"])
        pivot=float(signal["resistance"])
        day=date.fromisoformat(str(signal["date"])[:10])
    except (KeyError,TypeError,ValueError,OverflowError):
        return "invalid_or_missing_archived_anchor"
    if not all(math.isfinite(x) and x>0 for x in (original,pivot)):
        return "invalid_or_missing_archived_anchor"
    try:
        matches=[float(row["close"]) for row in bars
                 if date.fromisoformat(str(row["date"])[:10])==day]
    except (KeyError,TypeError,ValueError,OverflowError):
        return "unverifiable_independent_history"
    if len(matches)!=1 or not math.isfinite(matches[0]) or matches[0]<=0:
        return "missing_or_duplicated_anchor_session"
    if abs(matches[0]-original)>0.00002:
        return "adjusted_price_revision_without_verified_factor"
    return "reconciled"


def has_unexplained_calendar_gap(days):
    # This conservative gap guard is not an exchange-calendar certification.
    return any(b-a>timedelta(days=7) for a,b in zip(days,days[1:]))

def breakout_event(snapshot:dict, ticker:str, bars:list[dict], horizon:int=20):
    if type(horizon) is not int or horizon<1:
        raise ValueError("invalid horizon")
    if snapshot.get("schema")!="vestra_prebreakout_v1" or not isinstance(snapshot.get("signals"),list):
        raise ValueError("invalid snapshot")
    published=datetime.fromisoformat(str(snapshot["generated_at"]).replace("Z","+00:00"))
    if published.tzinfo is None:
        raise ValueError("timezone required")
    matches=[r for r in snapshot["signals"] if r.get("ticker")==ticker]
    if len(matches)!=1:
        raise ValueError("missing or duplicate ticker")
    signal=matches[0]
    # Never compare a publisher pivot to a differently adjusted historical price basis.
    # Until a verifiable same-basis adjustment factor is archived, abstain.
    pivot=reconcile_pivot(signal,bars)
    if pivot is None:
        return {"status":"price_basis_unverified","price_basis_diagnostic":price_basis_diagnostic(signal,bars),
                "observed_sessions":0,"event_date":None}
    if not math.isfinite(pivot) or pivot<=0:
        raise ValueError("invalid pivot")
    first_eligible=max(date.fromisoformat(str(signal["date"])[:10]),published.astimezone(timezone.utc).date())
    clean=[]
    for row in bars:
        d=date.fromisoformat(str(row["date"])[:10])
        values=[float(row[k]) for k in ("close","high","low","volume")]
        close,high,low,volume=values
        if not all(math.isfinite(v) for v in values) or not 0<low<=close<=high or volume<=0:
            raise ValueError("invalid daily OHLCV")
        if clean and d<=clean[-1][0]:
            raise ValueError("bars not strictly ordered")
        clean.append((d,close,high,low,volume))
    # Do not silently count sparse data as successive trading sessions.
    # An unexplained gap longer than a calendar week could hide an event
    # or a pivot failure; no exchange-calendar assumptions are fabricated.
    last=next((i for i,row in enumerate(clean) if row[0]>first_eligible),len(clean))
    relevant=clean[max(0,last-20):last+horizon]
    if has_unexplained_calendar_gap([r[0] for r in relevant]):
        return {"status":"gapped_ohlcv","observed_sessions":0,
                "event_date":None,"horizon_matured":False}
    indices=[i for i,r in enumerate(clean) if r[0]>first_eligible]
    if not indices:
        return {"status":"pending","observed_sessions":0,"event_date":None}
    observed=indices[:horizon]
    horizon_matured=len(observed)>=horizon
    for i in observed:
        if i<20:
            return {"status":"missing_history","observed_sessions":0,"event_date":None}
        day,close,high,low,volume=clean[i]
        prior_volume=sum(r[4] for r in clean[i-20:i])/20
        close_location=(close-low)/(high-low) if high>low else 0
        if close>pivot*1.005 and close_location>=.75 and volume>=1.5*prior_volume:
            future=clean[i+1:i+21]
            durability={}
            for window in (3,5,10,20):
                if has_unexplained_calendar_gap([day,*(r[0] for r in future[:window])]):
                    durability[str(window)]={"status":"gapped_ohlcv"}
                elif len(future)<window:
                    durability[str(window)]={"status":"pending","remaining_sessions":window-len(future)}
                else:
                    closes=[r[1] for r in future[:window]]
                    durability[str(window)]={"status":"observed",
                        "held_pivot":all(p>=pivot for p in closes),
                        "end_return_from_breakout":round(closes[-1]/close-1,6),
                        "minimum_close_from_breakout":round(min(closes)/close-1,6)}
            return {"status":"confirmed","observed_sessions":observed.index(i)+1,
                    "horizon_matured":horizon_matured,
                    "event_date":day.isoformat(),"durability":durability}
    return {"status":"not_confirmed" if horizon_matured else "pending",
            "horizon_matured":horizon_matured,
            "observed_sessions":len(observed),"event_date":None}
