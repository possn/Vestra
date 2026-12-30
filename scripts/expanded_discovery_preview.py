"""Isolated OHLCV review of verified source symbols outside canonical eligibility.

Temporary preview rows contain only observed listing/cap data. They are NOT
canonical market data. The scanner output remains an artifact, not a feed, and
any promising row still needs canonical issuer/type/cap enrichment, listing
identity and calendar/source verification before the user sees it in the app.
"""
import argparse
from datetime import date,datetime,timedelta,timezone
import hashlib
import json
import math
import re
from pathlib import Path
import subprocess
from listed_equity_discovery import collect as collect_us, VENUES as US_VENUES
from euronext_listed_discovery import collect as collect_eu
from uk_canada_listed_discovery import collect_additional, POLICY as UK_CA_POLICY
from nordic_listed_discovery import collect as collect_nordic, POLICY as NORDIC_POLICY, VENUES as NORDIC_VENUES, FX_URL as NORDIC_FX_URL
from swiss_listed_discovery import collect as collect_swiss, POLICY as SWISS_POLICY
from prebreakout_priority_universe import collect_spy, priority_proof, partition_roster
from nyse_arca_core_calendar import core_sessions
from equity_fund_identity import exclude_verified_funds,exclude_verified_warrants
from prebreakout_blank_check_identity import exclude_verified_blank_checks, verified_blank_check_listing
from prebreakout_listing_class import exclude_reviewed_retired_listings
import refresh_prebreakout_scanner as scanner

POLICY="expanded_source_discovery_preview_v1"
# Research rows describe the listing venue, not issuer domicile; keep this
# pure and independent of the network-dependent universe builder.
LISTING_REGIONS={**{(v,"USD"):"United States" for v in US_VENUES},
    ("PAR","EUR"):"France",("MIL","EUR"):"Italy",("AMS","EUR"):"Netherlands",
    ("BRU","EUR"):"Belgium",("LIS","EUR"):"Portugal",("ISE","EUR"):"Ireland",
    ("TOR","CAD"):"Canada",("VAN","CAD"):"Canada",("LSE","GBp"):"United Kingdom",("EBS","CHF"):"Switzerland",
    **{(venue,row[0]):row[1] for venue,row in NORDIC_VENUES.items()}}

def verified_source_cap(q,source,now):
    policy=source.get("policy")
    native=q.get("observed_cap")
    if type(native) not in (int,float) or not math.isfinite(native) or native<=0:return None
    if policy in (NORDIC_POLICY,SWISS_POLICY):
        venue=q.get("exchange");currency=q.get("currency")
        official_currency=(NORDIC_VENUES.get(venue,(None,))[0] if policy==NORDIC_POLICY else ('CHF' if venue=='EBS' else None))
        if currency is None or official_currency!=currency or q.get("cap_currency")!=currency:return None
        usd=q.get("observed_cap_usd");ratio=q.get("cap_unit_ratio");fx=q.get("usd_per_native")
        price=q.get("observed_price");shares=q.get("observed_shares")
        reference=source.get("fx") or {};rates=reference.get("dkk_per_100") or {}
        denominator=rates.get("USD");numerator=100 if currency=="DKK" else rates.get(currency)
        if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (usd,ratio,fx,price,shares,denominator,numerator)):return None
        observed_ratio=native/(price*shares);rate=numerator/denominator
        if not .9<=observed_ratio<=1.1 or not math.isclose(observed_ratio,ratio,rel_tol=1e-9) or not math.isclose(rate,fx,rel_tol=1e-9) or not math.isclose(native*rate,usd,rel_tol=1e-9):return None
        try:day=date.fromisoformat(q["fx_reference_date"])
        except (KeyError,ValueError,TypeError):return None
        if not 0<=(now.date()-day).days<=7:return None
        if q.get("fx_source")!=NORDIC_FX_URL or reference.get("source")!=NORDIC_FX_URL or reference.get("reference_date")!=q["fx_reference_date"]:return None
        return usd,"verified_source_quote_cap_usd"
    if policy not in (UK_CA_POLICY+"_canada",UK_CA_POLICY+"_uk"):
        return (native,"source_index_units") if q.get("currency") in ("USD","EUR") else None
    expected={("TOR","CAD"):"CAD",("VAN","CAD"):"CAD",("LSE","GBp"):"GBP"}.get((q.get("exchange"),q.get("currency")))
    if expected is None or q.get("cap_currency")!=expected:return None
    usd=q.get("observed_cap_usd");ratio=q.get("cap_unit_ratio");fx=q.get("usd_per_native")
    price=q.get("observed_price");shares=q.get("observed_shares")
    if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (usd,ratio,fx,price,shares)):return None
    local_price=price/100 if expected=="GBP" else price
    derived_ratio=native/(local_price*shares)
    if not .9<=derived_ratio<=1.1 or not math.isclose(derived_ratio,ratio,rel_tol=1e-9):return None
    # Bind the row to the dated FX proof collected alongside its listing.
    reference=source.get("fx") or {}
    rate=reference.get("usd_per_gbp") if expected=="GBP" else reference.get("cad_per_usd")
    if type(rate) not in (int,float) or not math.isfinite(rate) or rate<=0:return None
    expected_fx=rate if expected=="GBP" else 1/rate
    if not math.isclose(expected_fx,fx,rel_tol=1e-9) or not math.isclose(native*fx,usd,rel_tol=1e-9):return None
    try:day=date.fromisoformat(q["fx_reference_date"])
    except (KeyError,ValueError,TypeError):return None
    if not 0<=(now.date()-day).days<=7:return None
    if (q.get("fx_source")!="Bank of Canada Valet FXUSDCAD and FXGBPCAD same date"
        or reference.get("source")!=q["fx_source"] or reference.get("reference_date")!=q["fx_reference_date"]):return None
    return usd,"verified_source_quote_cap_usd"

def _exact_name(value):
    return "".join(c for c in value.casefold() if c.isalnum()) if isinstance(value,str) else ""


def canonical_cap_gap(records,source,record,q):
    """An existing listing is not covered if its canonical cap is missing or low.

    This grants chart research only, not canonical market-cap correction. A
    duplicate, uncertain identity, explicit non-equity or currency mismatch
    remains excluded; an already eligible canonical listing is never repeated.
    """
    if len(records)!=1:return False
    current=records[0]
    if current.get("quote_type")!="EQUITY" or current.get("currency")!=q.get("currency"):return False
    if scanner.eligible_universe_tickers(records):return False
    cap=current.get("market_cap")
    if cap is not None and (type(cap) not in (int,float) or not math.isfinite(cap) or cap<0 or cap>=300_000_000):return False
    policy=source.get("policy")
    if policy=="us_listed_common_stock_discovery_v1":official=record.get("security_name")
    elif policy=="euronext_exact_eur_equity_discovery_v1":official=record.get("name")
    elif policy in (UK_CA_POLICY+"_canada",UK_CA_POLICY+"_uk",NORDIC_POLICY,SWISS_POLICY):official=record.get("official_issuer")
    else:return False
    observed={_exact_name(official),_exact_name(q.get("name"))}-{ "" }
    label=current.get("name")
    if not observed or not _exact_name(label):return False
    if _exact_name(label) in observed:return True
    if q.get("exchange")=="LSE" and isinstance(label,str):
        parts=re.split(r"\bORD\b",label,maxsplit=1,flags=re.I)
        return len(parts)==2 and _exact_name(parts[0]) in observed
    return False


def research_index(canonical,sources,now):
    existing={}
    for r in canonical["stocks"]:existing.setdefault(r.get("ticker"),[]).append(r)
    result={}
    for source in sources:
        for record in source["rows"]:
            q=record.get("source_quote") or {}
            ticker=record.get("ticker")
            verified=verified_source_cap(q,source,now)
            cap,basis=verified if verified else (None,None)
            if (ticker in result or not isinstance(ticker,str)
                or q.get("ticker")!=ticker or q.get("quote_type")!="EQUITY"
                or q.get("exchange")!=record.get("exchange")
                or (q.get("exchange"),q.get("currency")) not in LISTING_REGIONS
                or type(cap) not in (int,float) or not math.isfinite(cap) or cap<300_000_000
                or not isinstance(q.get("name"),str) or not q["name"].strip()):
                continue
            if verified_blank_check_listing(ticker,record,q,now.date()):continue
            gap=ticker in existing
            if gap and not canonical_cap_gap(existing[ticker],source,record,q):continue
            result[ticker]={"ticker":ticker,"name":q["name"],"quote_type":"EQUITY",
                "currency":q["currency"],"market_cap":cap,"region":LISTING_REGIONS[(q["exchange"],q["currency"])],
                "discovery_only":True,"score":None,"data_confidence":"metadata_only",
                "research_cap_basis":basis,"research_intake":"canonical_cap_gap" if gap else "outside_canonical",
                "source_quote":q,"discovery_source_policy":source["policy"]}
    stocks,removed=exclude_verified_funds(list(result.values()),now.date())
    stocks,warrants=exclude_verified_warrants(stocks,now.date())
    stocks,_=exclude_reviewed_retired_listings(stocks,now.date())
    return {"schema":POLICY,"research_only":True,"no_eligibility_effect":True,
            "generated_at":now.isoformat(),"canonical_index_count":len(existing),
            "canonical_cap_gap_count":sum(r.get("research_intake")=="canonical_cap_gap" for r in stocks),
            "source_observations":[{"policy":s["policy"],"status":s.get("status","observed"),"rows":len(s["rows"])} for s in sources],
            "stocks":sorted(stocks,key=lambda r:r["ticker"])}

# Dates on which ALL six Euronext cash-equity markets are closed.
# This is only an aggregate scheduling guard; it does not certify price
# continuity for any individual European venue or session.
EURONEXT_CASH_SOURCE="https://live.euronext.com/en/resources/trading-hours-holidays"
EURONEXT_ALL_CLOSED=frozenset(map(date.fromisoformat,(
    "2026-01-01","2026-04-03","2026-04-06","2026-05-01","2026-12-25",
    "2027-01-01","2027-03-26","2027-03-29",
)))

def scheduled_due(now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone-aware scheduling clock required")
    utc_day=now.astimezone(timezone.utc).date()
    preceding=utc_day-timedelta(days=1)
    if not date(2026,1,1)<=preceding<date(2028,1,1):
        raise ValueError("official discovery scheduling calendar exhausted")
    return preceding.weekday()<5 and (
        bool(core_sessions(preceding,utc_day)) or preceding not in EURONEXT_ALL_CLOSED
    )

def plan(out,scheduled=False):
    now=datetime.now(timezone.utc)
    out.mkdir(parents=True,exist_ok=True)
    if scheduled and not scheduled_due(now):
        (out/"status.json").write_text(json.dumps({
            "policy":POLICY,"research_only":True,"generated_at":now.isoformat(),
            "status":"no_new_completed_market_session","calendar_source":EURONEXT_CASH_SOURCE}))
        return []
    import yfinance as yf
    canonical=json.loads(scanner.INDEX.read_text())
    sources=(collect_us(yf,now),collect_eu(yf,now),*collect_additional(yf,now),collect_nordic(yf,now,canonical),collect_swiss(yf,now,canonical))
    out.mkdir(parents=True,exist_ok=True)
    index=research_index(canonical,sources,now)
    expected=sorted(scanner.eligible_universe_tickers(index["stocks"]))
    # The priority proof affects only research scheduling, never score or eligibility.
    spy=collect_spy(now)
    canonical_stocks,_=exclude_verified_funds(canonical["stocks"],now.date())
    canonical_stocks,_=exclude_verified_warrants(canonical_stocks,now.date())
    canonical_stocks,_=exclude_verified_blank_checks(canonical_stocks,now.date())
    canonical_stocks,_=exclude_reviewed_retired_listings(canonical_stocks,now.date())
    focus=priority_proof(spy,sources[0],scanner.eligible_universe_tickers(canonical_stocks),set(expected))
    index["priority_research"]=focus
    partitions=partition_roster(set(expected),focus["priority_research_tickers"]) if expected else []
    (out/"partition-plan.json").write_text(json.dumps({"priority":[i for i,p in enumerate(partitions) if p["lane"]=="priority"],"complement":[i for i,p in enumerate(partitions) if p["lane"]=="complement"],"count":len(partitions)},separators=(",",":")))
    (out/"research-index.json").write_text(json.dumps(index,separators=(",",":")))
    (out/"source-proof.json").write_text(json.dumps(sources,separators=(",",":")))
    if not expected:
        # Both independent sources returned complete observations but their
        # exact eligible research listings are already in the canonical index.
        (out/"status.json").write_text(json.dumps({
            "policy":POLICY,"research_only":True,"generated_at":now.isoformat(),
            "status":"no_additional_source_observations"}))
        return []
    return list(range(len(partitions)))

def run(out,source,partition,count):
    now=datetime.now(timezone.utc)
    index=source/"research-index.json"
    payload=json.loads(index.read_text())
    if payload.get("schema")!=POLICY or payload.get("research_only") is not True:
        raise ValueError("not a research-only roster")
    out.mkdir(parents=True,exist_ok=True)
    scanner.INDEX=index
    scanner.OUTPUT=out/"scan.json"
    original=scanner.candidates
    chosen=[]
    def select(stocks,*args,**kwargs):
        if "recently_verified" not in kwargs:return original(stocks,*args,**kwargs)
        symbols=scanner.eligible_universe_tickers(stocks)
        focus=payload.get("priority_research") or {}
        partitions=partition_roster(symbols,focus.get("priority_research_tickers",[]))
        if count!=len(partitions) or not 0<=partition<count:
            raise ValueError("research membership changed")
        chosen[:]=partitions[partition]["tickers"]
        if len(chosen)>500:raise ValueError("preview partition exceeds bounded capacity")
        return list(chosen)
    scanner.candidates=select
    scanner.main(capture_daily_transition_research=True)
    scan=json.loads(scanner.OUTPUT.read_text())
    actual={r["ticker"] for r in scan["research_observations"]["rows"]}
    assert scan["attempted"]==len(chosen) and actual==set(chosen)
    summary={"policy":POLICY,"research_only":True,"no_eligibility_effect":True,
             "probability_calibrated":False,"partition":partition,"partition_count":count,
             "research_priority_lane":partition_roster(scanner.eligible_universe_tickers(payload["stocks"]),payload["priority_research"]["priority_research_tickers"])[partition]["lane"],
             "source_sha256":hashlib.sha256(index.read_bytes()).hexdigest(),
             "source_commit":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
             "attempted":scan["attempted"],"with_ohlcv":scan["with_ohlcv"],
             "daily_chart_review":scan["daily_chart_review"],
             "heartbeat_early_cycle_stage":scan["heartbeat_early_cycle_stage"],
             "heartbeat_local_base_watch":scan["heartbeat_local_base_watch"],
             "heartbeat_geometry_first_watch":scan["heartbeat_geometry_first_watch"],
             "selected_tickers":chosen,"source_observations":payload.get("source_observations",[])}
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    if scan["with_ohlcv"]<=0:raise RuntimeError("no live OHLCV observed")
    return summary

if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("mode",choices=("plan","run"))
    args.add_argument("--output",type=Path,required=True)
    args.add_argument("--source",type=Path)
    args.add_argument("--partition",type=int)
    args.add_argument("--count",type=int)
    args.add_argument("--scheduled",action="store_true")
    a=args.parse_args()
    if a.mode=="plan":print(json.dumps(plan(a.output,scheduled=a.scheduled)))
    else:run(a.output,a.source,a.partition,a.count)
