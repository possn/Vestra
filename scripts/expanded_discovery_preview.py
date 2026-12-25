"""Isolated OHLCV review of source-discovered symbols absent from canonical index.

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
from pathlib import Path
import subprocess
from listed_equity_discovery import collect as collect_us, VENUES as US_VENUES
from euronext_listed_discovery import collect as collect_eu
from daily_geometry_watch_due import partition_count
from nyse_arca_core_calendar import core_sessions
from equity_fund_identity import exclude_verified_funds,exclude_verified_warrants
import refresh_prebreakout_scanner as scanner

POLICY="expanded_source_discovery_preview_v1"
# Research rows describe the listing venue, not issuer domicile; keep this
# pure and independent of the network-dependent universe builder.
LISTING_REGIONS={**{(v,"USD"):"United States" for v in US_VENUES},
    ("PAR","EUR"):"France",("MIL","EUR"):"Italy",("AMS","EUR"):"Netherlands",
    ("BRU","EUR"):"Belgium",("LIS","EUR"):"Portugal",("ISE","EUR"):"Ireland"}

def research_index(canonical,sources,now):
    existing={r.get("ticker") for r in canonical["stocks"]}
    result={}
    for source in sources:
        for record in source["rows"]:
            q=record.get("source_quote") or {}
            ticker=record.get("ticker")
            cap=q.get("observed_cap")
            if (ticker in existing or ticker in result or not isinstance(ticker,str)
                or q.get("ticker")!=ticker or q.get("quote_type")!="EQUITY"
                or q.get("exchange")!=record.get("exchange")
                or (q.get("exchange"),q.get("currency")) not in LISTING_REGIONS
                or type(cap) not in (int,float) or not math.isfinite(cap) or cap<300_000_000
                or not isinstance(q.get("name"),str) or not q["name"].strip()):
                continue
            result[ticker]={"ticker":ticker,"name":q["name"],"quote_type":"EQUITY",
                "currency":q["currency"],"market_cap":cap,"region":LISTING_REGIONS[(q["exchange"],q["currency"])],
                "discovery_only":True,"score":None,"data_confidence":"metadata_only",
                "source_quote":q,"discovery_source_policy":source["policy"]}
    stocks,removed=exclude_verified_funds(list(result.values()),now.date())
    stocks,warrants=exclude_verified_warrants(stocks,now.date())
    return {"schema":POLICY,"research_only":True,"no_eligibility_effect":True,
            "generated_at":now.isoformat(),"canonical_index_count":len(existing),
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
    sources=(collect_us(yf,now),collect_eu(yf,now))
    out.mkdir(parents=True,exist_ok=True)
    index=research_index(canonical,sources,now)
    expected=sorted(scanner.eligible_universe_tickers(index["stocks"]))
    (out/"research-index.json").write_text(json.dumps(index,separators=(",",":")))
    (out/"source-proof.json").write_text(json.dumps(sources,separators=(",",":")))
    if not expected:
        # Both independent sources returned complete observations but their
        # exact eligible research listings are already in the canonical index.
        (out/"status.json").write_text(json.dumps({
            "policy":POLICY,"research_only":True,"generated_at":now.isoformat(),
            "status":"no_additional_source_observations"}))
        return []
    return list(range(partition_count(len(expected))))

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
        symbols=sorted(scanner.eligible_universe_tickers(stocks))
        if count!=partition_count(len(symbols)) or not 0<=partition<count:
            raise ValueError("research membership changed")
        chosen[:]=symbols[partition::count]
        if len(chosen)>500:raise ValueError("preview partition exceeds bounded capacity")
        return list(chosen)
    scanner.candidates=select
    scanner.main(capture_daily_transition_research=True)
    scan=json.loads(scanner.OUTPUT.read_text())
    actual={r["ticker"] for r in scan["research_observations"]["rows"]}
    assert scan["attempted"]==len(chosen) and actual==set(chosen)
    summary={"policy":POLICY,"research_only":True,"no_eligibility_effect":True,
             "probability_calibrated":False,"partition":partition,"partition_count":count,
             "source_sha256":hashlib.sha256(index.read_bytes()).hexdigest(),
             "source_commit":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
             "attempted":scan["attempted"],"with_ohlcv":scan["with_ohlcv"],
             "daily_chart_review":scan["daily_chart_review"],
             "heartbeat_early_cycle_stage":scan["heartbeat_early_cycle_stage"],
             "heartbeat_local_base_watch":scan["heartbeat_local_base_watch"],
             "heartbeat_geometry_first_watch":scan["heartbeat_geometry_first_watch"],
             "selected_tickers":chosen}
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
