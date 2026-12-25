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
