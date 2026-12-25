"""Additive EUR listing discovery from the official Euronext equities export.

Only exact single regulated-market ticker, currency and ISIN matches are
admitted. No assumptions about ambiguous multi-market / secondary lines and
no capitalization, operating-company or signal claim from the roster.
"""
import csv
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from io import StringIO
import json
import logging
from pathlib import Path
import math
import re
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

log=logging.getLogger(__name__)
POLICY="euronext_exact_eur_equity_discovery_v1"
SOURCE_PAGE="https://live.euronext.com/en/products/equities/list"
# CSV download published by the equities-list UI. The broad download includes
# other venues; only the six exact regulated-market names below are accepted.
SOURCE=(
 "https://live.euronext.com/product_directory/data/stocks-all-places/download?"
 "mics=ALXB%2CALXL%2CALXP%2CBGEM%2CENXB%2CENXL%2CETLX%2CEXGM%2CMERK%2CMIVX%2CMLXB%2CMTAA%2CMTAH%2CTNLA%2CTNLB%2CXACD%2CXAMC%2CXAMS%2CXATL%2CXBRU%2CXESM%2CXLDN%2CXLIS%2CXMLI%2CXMSM%2CXOAS%2CXOSL%2CXPAR%2CXPMC"
)
MARKETS={
 "fr":("PAR",".PA","Euronext Paris"),"it":("MIL",".MI","Euronext Milan"),
 "nl":("AMS",".AS","Euronext Amsterdam"),"be":("BRU",".BR","Euronext Brussels"),
 "pt":("LIS",".LS","Euronext Lisbon"),"ie":("ISE",".IR","Euronext Dublin"),
}
CACHE=Path(__file__).resolve().parents[1]/"data"/"euronext-listed-equity-discovery.json"
MAX_BYTES=2_000_000
MAX_ROWS_PER_MARKET=1000
PAGE=250
ISIN=re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
SYMBOL=re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,19}")

def _download():
    req=Request(SOURCE,headers={"User-Agent":"Vestra public listed-security identity","Referer":SOURCE_PAGE})
    with urlopen(req,timeout=25) as response:
        return response.read(MAX_BYTES+1)

def _valid_isin(value):
    if not isinstance(value,str) or not ISIN.fullmatch(value):return False
    digits="".join(str(ord(c)-55) if c.isalpha() else c for c in value)
    return sum(int(c)*(2 if i%2 else 1)//10+int(c)*(2 if i%2 else 1)%10
               for i,c in enumerate(reversed(digits)))%10==0

def parse_export(data,now):
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_BYTES:
        raise ValueError("invalid Euronext export size")
    reader=csv.DictReader(StringIO(data.decode("utf-8-sig")),delimiter=";")
    if not reader.fieldnames or reader.fieldnames[:5]!=["Name","ISIN","Symbol","Market","Currency"]:
        raise ValueError("unrecognized Euronext export header")
    rows=list(reader)
    if len(rows)<4 or rows[0]["Name"]!="European Equities":
        raise ValueError("unrecognized Euronext export title")
    stamp=datetime.strptime(rows[1]["Name"],"%d %b %Y").date()
    # The export header is a European local calendar date, not a quote
    # timestamp or US trading-session date. At 23 UTC in winter it already
    # rolls over to the next date in Paris.
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone-aware Euronext observation required")
    export_today=now.astimezone(ZoneInfo("Europe/Paris")).date()
    if not 0<=(export_today-stamp).days<=4:
        raise ValueError("Euronext export is not current")
    exact={}
    names={market for _,_,market in MARKETS.values()}
    for row in rows[3:]:
        sym=row["Symbol"]; market=row["Market"]; isin=row["ISIN"]
        if (market not in names or row["Currency"]!="EUR"
            or not isinstance(sym,str) or not SYMBOL.fullmatch(sym) or not _valid_isin(isin)):
            continue
        key=(sym,market)
        # Even two identical returned identities cannot prove a single row.
        exact[key]=None if key in exact else {"symbol":sym,"market":market,"isin":isin,"name":row["Name"]}
    if not exact:
        raise ValueError("no exact regulated-market EUR listings")
    return exact,stamp.isoformat(),sha256(data).hexdigest()

def collect(provider,now,fetch=_download):
    listings,stamp,digest=parse_export(fetch(),now)
    q=provider.EquityQuery
    accepted={}; counts=[]
    for region,(exchange,suffix,market) in MARKETS.items():
        query=q("and",[q("eq",["region",region]),q("eq",["exchange",exchange]),
                        q("btwn",["intradaymarketcap",300_000_000,100_000_000_000_000])])
        total=None;offset=0;seen={};duplicates=0;count=0
        while total is None or offset<total:
            result=provider.screen(query,sortField="intradaymarketcap",sortAsc=True,size=PAGE,offset=offset)
            current=result.get("total");quotes=result.get("quotes")
            if (type(current) is not int or not 0<=current<=MAX_ROWS_PER_MARKET
                or (total is not None and current!=total) or result.get("start")!=offset
                or not isinstance(quotes,list) or len(quotes)!=min(PAGE,current-offset)):
                raise ValueError("incomplete or changing Euronext screener page")
            total=current
            for row in quotes:
                ticker=row.get("symbol") if isinstance(row,dict) else None
                if not isinstance(ticker,str) or not ticker:raise ValueError("missing screener ticker")
                identity=(row.get("quoteType"),row.get("currency"),row.get("exchange"))
                if ticker in seen:
                    if identity!=seen[ticker]:raise ValueError("conflicting duplicate screener identity")
                    duplicates+=1;continue
                seen[ticker]=identity
                cap=row.get("marketCap")
                if (not ticker.endswith(suffix) or identity!=("EQUITY","EUR",exchange)
                    or type(cap) not in (int,float) or not math.isfinite(cap) or cap<300_000_000):
                    continue
                listing=listings.get((ticker[:-len(suffix)],market))
                if not listing:continue
                accepted[ticker]={"ticker":ticker,"exchange":exchange,**listing,
                    "source_quote":{"ticker":ticker,"currency":"EUR","quote_type":"EQUITY",
                                    "exchange":exchange,"observed_cap":cap,
                                    "name":row.get("longName") or row.get("shortName") or listing["name"]}}
                count+=1
            offset+=len(quotes)
            if total==0:break
        counts.append({"region":region,"market":market,"provider_rows":total,
                       "provider_distinct_symbols":len(seen),"duplicate_rows":duplicates,"exact_rows":count})
    if not accepted:raise ValueError("no exact Euronext discovery matches")
    return {"policy":POLICY,"observed_at":now.isoformat(),"source":SOURCE_PAGE,
            "export_date":stamp,"export_sha256":digest,"markets":counts,
            "scope":"discovery_only_no_eligibility_effect_until_canonical_enrichment",
            "rows":[accepted[k] for k in sorted(accepted)]}

def _cache(path,now):
    try:
        p=json.loads(path.read_text(encoding="utf-8"));stamp=datetime.fromisoformat(p["observed_at"])
        if (p.get("policy")!=POLICY or stamp.tzinfo is None
            or not timedelta(0)<=now-stamp<=timedelta(days=7)
            or not re.fullmatch(r"[a-f0-9]{64}",p["export_sha256"])
            or not isinstance(p["rows"],list)):return []
        rows=p["rows"]
        valid={(ex,suf,mkt) for ex,suf,mkt in MARKETS.values()}
        if any(not isinstance(r,dict) or not _valid_isin(r.get("isin"))
            or not any(r.get("exchange")==ex and r.get("market")==mkt
                       and r.get("ticker")==str(r.get("symbol"))+suf for ex,suf,mkt in valid)
            for r in rows):return []
        return sorted({r["ticker"] for r in rows})
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return []

def listed_euronext_equities(provider,*,now=None,path=CACHE,fetch=_download):
    now=now or datetime.now(timezone.utc);path=Path(path)
    try:
        snapshot=collect(provider,now,fetch)
        old=_cache(path,now)
        if old and len(snapshot["rows"])*10<len(old)*8:raise ValueError("material roster contraction")
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",encoding="utf-8");tmp.replace(path)
        log.info("Euronext discovery: %d exact EUR listed equities, not eligibility",len(snapshot["rows"]))
        return [r["ticker"] for r in snapshot["rows"]]
    except Exception as exc:
        previous=_cache(path,now)
        log.warning("Euronext discovery incomplete (%s); %d prior discovery symbols retained",exc,len(previous))
        return previous
