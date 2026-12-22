"""Carry only independently identified, un-reobserved same-session setups.

A carry is never a new scanner observation and cannot enter forward cohorts.
No provider or directory lookup is initiated by this module.
"""
from datetime import datetime, timezone
if __package__:
    from .prebreakout_recovery_setup import (US_CASH_CALENDAR,US_CASH_CLOSURE,
        HEARTBEAT_PRE_CROSS_POLICY,previous_weekday)
    from .prebreakout_listing_class import verified_directory_common_stock_declaration
else:
    from prebreakout_recovery_setup import (US_CASH_CALENDAR,US_CASH_CLOSURE,
        HEARTBEAT_PRE_CROSS_POLICY,previous_weekday)
    from prebreakout_listing_class import verified_directory_common_stock_declaration

POLICY="heartbeat_same_session_carry_v1"

def parse(value):
    try:
        stamp=datetime.fromisoformat(value)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError,ValueError):
        return None

def descriptor(row,ticker):
    if (not isinstance(row,dict) or row.get("ticker")!=ticker or
            row.get("quote_type")!="EQUITY" or row.get("currency")!="USD" or
            not isinstance(row.get("name"),str) or not row["name"].strip()):
        return None
    return {**{k:row[k] for k in ("ticker","name","quote_type","currency")},
            **{k:row[k] for k in ("region","exchange") if isinstance(row.get(k),str) and row[k]}}

def canonical_rows(rows):
    result={}
    for row in rows:
        if isinstance(row,dict) and isinstance(row.get("ticker"),str):
            ticker=row["ticker"]
            result[ticker]=row if ticker not in result else None
    return result

def chart_matches(chart,ticker,exchange):
    return isinstance(chart,dict) and tuple(chart.get(k) for k in (
        "symbol","currency","instrumentType","exchangeName"))==(ticker,"USD","EQUITY",exchange)

def valid_session(row,stamp,exchange):
    expected=previous_weekday(stamp.date())
    if expected==US_CASH_CLOSURE:
        p=(row.get("pre_pivot_demand") or {}).get("session_calendar_evidence")
        if (not isinstance(p,dict) or p.get("ticker")!=row.get("ticker") or
                p.get("exchange")!=exchange or p.get("calendar_url")!=US_CASH_CALENDAR[exchange] or
                p.get("scheduled_closure")!=expected.isoformat() or
                p.get("expected_completed_session")!=previous_weekday(expected).isoformat()):
            return False
        expected=previous_weekday(expected)
    return row.get("last_session")==expected.isoformat()

def certify(row,chart,directory,now,canonical):
    ticker=row.get("ticker")
    exchange=chart.get("exchangeName") if isinstance(chart,dict) else None
    identity=descriptor(canonical,ticker)
    listing=(getattr(directory,"_rows",None) or {}).get(ticker)
    if (not identity or exchange not in US_CASH_CALENDAR or not chart_matches(chart,ticker,exchange) or
            not valid_session(row,now,exchange) or
            not verified_directory_common_stock_declaration(listing,ticker,exchange,now)):
        return None
    return {"ticker":ticker,"exchange":exchange,"currency":"USD","listing":listing,"canonical":identity}

def retained(current,previous,attempted,eligible,now,canonical_by_ticker,charts=None,directory=None):
    now=now.astimezone(timezone.utc)
    # Earliest normal US half-day close in UTC (EDT). This conservative
    # cutoff deliberately ends carry early; fresh observations are unaffected.
    expiry=now.replace(hour=17,minute=0,second=0,microsecond=0)
    result={"policy":POLICY,"as_of":current,"rows":[]}
    if not isinstance(previous,dict) or parse(current)!=now:
        return result
    prior=parse(previous.get("generated_at"))
    old=previous.get("heartbeat_sma150_transition")
    carried=previous.get("heartbeat_sma150_same_session_carry")
    if (not prior or prior.date()!=now.date() or not prior<=now<expiry or
            not isinstance(old,dict) or old.get("policy")!=HEARTBEAT_PRE_CROSS_POLICY or
            old.get("captured_at")!=previous.get("generated_at") or
            old.get("probability_calibrated") is not False or not isinstance(old.get("rows"),list)):
        return result
    candidates=[(row,False) for row in old["rows"]]
    if (isinstance(carried,dict) and carried.get("policy")==POLICY and
            carried.get("as_of")==previous.get("generated_at") and isinstance(carried.get("rows"),list)):
        candidates.extend((row,True) for row in carried["rows"])
    seen=set(attempted); allowed=set(eligible); out={}; conflicts=set()
    cached=getattr(directory,"_rows",None) or {}
    charts=charts or {}
    for row,was_carried in candidates:
        if not isinstance(row,dict):continue
        ticker=row.get("ticker")
        if not isinstance(ticker,str) or ticker in seen or ticker not in allowed:continue
        stamp=parse(row.get("verified_at"))
        proof=row.get("same_session_listing")
        if (not stamp or stamp.date()!=now.date() or stamp>prior or
                (not was_carried and stamp!=prior) or not isinstance(proof,dict) or
                proof.get("ticker")!=ticker or proof.get("currency")!="USD" or
                proof.get("exchange") not in US_CASH_CALENDAR or
                row.get("policy")!=HEARTBEAT_PRE_CROSS_POLICY):continue
        if row.get("carry_expires_at")!=(expiry.isoformat() if was_carried else None):continue
        exchange=proof["exchange"]
        if (descriptor(canonical_by_ticker.get(ticker),ticker)!=proof.get("canonical") or
                not proof.get("canonical") or not valid_session(row,stamp,exchange) or
                not verified_directory_common_stock_declaration(proof.get("listing"),ticker,exchange,stamp)):continue
        if ticker in charts and not chart_matches(charts[ticker],ticker,exchange):continue
        if ticker in cached:
            newer=cached[ticker]
            if (not verified_directory_common_stock_declaration(newer,ticker,exchange,now) or
                    newer.get("security_name")!=proof["listing"].get("security_name")):continue
        if ticker in out:
            conflicts.add(ticker)
        else:
            out[ticker]={**row,"carry_expires_at":expiry.isoformat()}
    result["rows"]=[row for ticker,row in out.items() if ticker not in conflicts]
    return result
