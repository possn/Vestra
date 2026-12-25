"""Research-only Canadian and London issuer discovery with explicit USD cap proof.

The official monthly reports establish exact listed identities, not current
cap, OHLCV, or trading eligibility. Current provider quote-price/shares and a
dated Bank of Canada cross-rate corroborate the cap currency/unit.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
import math
import re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

POLICY="uk_canada_primary_equity_discovery_v1"
TSX_URL="https://www.tsx.com/en/resource/571"
TSX_PAGE="https://www.tsx.com/en/listings/current-market-statistics"
LSE_META="https://docs.londonstockexchange.com/reports/instruments/latest.json"
LSE_PAGE="https://www.londonstockexchange.com/en/reports/issuers-and-instruments"
FX_URL="https://www.bankofcanada.ca/valet/observations"
MIN_CAP_USD=300_000_000
PAGE=250
MAX_SCREEN_ROWS=5000
MAX_REPORT_AGE=45
TSX_NON_COMPANY={"ETP","CDR","Closed-End Funds","SPAC","CPC"}
TICKER=re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,19}")
ISIN=re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")

def number(value):
    return type(value) in (int,float) and math.isfinite(value) and value>0

def _download(url,limit,referer=None):
    headers={"User-Agent":"Vestra public listed-security identity"}
    if referer:headers["Referer"]=referer
    with urlopen(Request(url,headers=headers),timeout=45) as response:
        raw=response.read(limit+1)
    if not 0<len(raw)<=limit:raise ValueError("invalid source size")
    return raw

def _rows(raw,sheet):
    import openpyxl
    book=openpyxl.load_workbook(BytesIO(raw),read_only=True,data_only=True)
    try:return list(book[sheet].values)
    finally:book.close()

def _report_date(text,now):
    stamp=datetime.strptime(text,"%d-%B-%Y").date()
    if not 0<=(now.date()-stamp).days<=MAX_REPORT_AGE:
        raise ValueError("official monthly issuer report not current")
    return stamp

def _valid_isin(value):
    if not isinstance(value,str) or not ISIN.fullmatch(value):return False
    digits="".join(str(ord(c)-55) if c.isalpha() else c for c in value)
    return sum(int(c)*(2 if i%2 else 1)//10+int(c)*(2 if i%2 else 1)%10
               for i,c in enumerate(reversed(digits)))%10==0

def parse_tsx_rows(rows,exchange,now):
    if len(rows)<11 or not isinstance(rows[9],tuple):raise ValueError("invalid issuer sheet")
    header=rows[9]
    cols={v:i for i,v in enumerate(header) if isinstance(v,str)}
    cap_col=[c for c in cols if c.startswith("Market Cap (C$)\n")]
    if len(cap_col)!=1:raise ValueError("missing dated CAD cap column")
    stamp=_report_date(cap_col[0].split("\n",1)[1],now)
    declared=rows[7][2 if exchange=="TSX" else 3]
    body=[r for r in rows[10:] if r[cols["Exchange"]]==exchange]
    if type(declared) is not int or declared!=len(body):raise ValueError("monthly issuer count mismatch")
    exact=defaultdict(list)
    interlisted=[i for c,i in cols.items() if c.startswith("Interlisted")]
    if not interlisted:raise ValueError("missing interlisting identifiers")
    for row in body:
        ticker=row[cols["Root\nTicker"]]
        if isinstance(ticker,str) and TICKER.fullmatch(ticker):
            exact[ticker].append(row)
    result={}
    for ticker,bucket in exact.items():
        if len(bucket)!=1:continue
        row=bucket[0];sector=row[cols["Sector"]]
        if not isinstance(sector,str) or not sector.strip() or sector in TSX_NON_COMPANY:continue
        if any(row[i] is not None and str(row[i]).strip() for i in interlisted):continue
        name=row[cols["Name"]]
        if not isinstance(name,str) or not name.strip():continue
        result[ticker]={"symbol":ticker,"official_issuer":name,"sector":sector,"listing_venue":exchange}
    return result,stamp.isoformat(),declared

def parse_lse_rows(rows,now):
    if len(rows)<10 or rows[2][0]!="Equity Instruments - Shares" or not str(rows[3][0]).startswith("As at "):
        raise ValueError("unrecognized LSE share report")
    stamp=_report_date(str(rows[3][0])[6:].replace(" ","-"),now)
    match=re.fullmatch(r"Number of Instruments: ([0-9,]+)",str(rows[6][0]))
    fields=("TIDM","Issuer Name","Instrument Name","ISIN","MiFIR Identifier Code","Trading Currency","LSE Market","FCA Listing Category")
    cols={v:i for i,v in enumerate(rows[8]) if isinstance(v,str)}
    if not match or any(k not in cols for k in fields):raise ValueError("invalid LSE share columns/count")
    body=[r for r in rows[9:] if isinstance(r[cols["TIDM"]],str)]
    declared=int(match[1].replace(",",""))
    if declared!=len(body):raise ValueError("LSE share report count mismatch")
    exact=defaultdict(list)
    for row in body:exact[row[cols["TIDM"]]].append(row)
    out={}
    for ticker,bucket in exact.items():
        if len(bucket)!=1 or not TICKER.fullmatch(ticker):continue
        r=bucket[0];isin=r[cols["ISIN"]];name=r[cols["Issuer Name"]]
        inst=r[cols["Instrument Name"]]
        if (r[cols["MiFIR Identifier Code"]]!="SHRS" or r[cols["Trading Currency"]]!="GBX"
            or r[cols["LSE Market"]]!="MAIN MARKET" or r[cols["FCA Listing Category"]]!="Equity shares (commercial companies)"
            or not isinstance(inst,str) or not inst.startswith("ORD") or not _valid_isin(isin)
            or not isinstance(name,str) or not name.strip()):continue
        out[ticker]={"symbol":ticker,"official_issuer":name,"isin":isin,"listing_venue":"LSE",
                     "listing_category":"Equity shares (commercial companies)"}
    return out,stamp.isoformat(),declared

def dated_fx(payload,now):
    observations=payload.get("observations")
    if not isinstance(observations,list):raise ValueError("missing BoC observations")
    exact={}
    for row in observations:
        if not isinstance(row,dict):continue
        d=date.fromisoformat(row["d"])
        if d in exact:raise ValueError("duplicate FX date")
        if not 0<=(now.date()-d).days<=7:continue
        try:cad=float(row["FXUSDCAD"]["v"]);gbpcad=float(row["FXGBPCAD"]["v"])
        except (KeyError,ValueError,TypeError):continue
        if number(cad) and number(gbpcad):exact[d]=(cad,gbpcad)
    if not exact:raise ValueError("no fresh same-date BoC FX observation")
    d=max(exact);cad,gbpcad=exact[d]
    return {"reference_date":d.isoformat(),"cad_per_usd":cad,"usd_per_gbp":gbpcad/cad,
            "source":"Bank of Canada Valet FXUSDCAD and FXGBPCAD same date"}

def observed_cap(q,fx,exchange):
    cap,price,shares=(q.get(k) for k in ("marketCap","regularMarketPrice","sharesOutstanding"))
    currency=q.get("currency")
    if not all(number(v) for v in (cap,price,shares)):return None
    if exchange in ("TOR","VAN") and currency=="CAD":
        native=price;usd=cap/fx["cad_per_usd"];unit="CAD"
    elif exchange=="LSE" and currency=="GBp":
        native=price/100;usd=cap*fx["usd_per_gbp"];unit="GBP"
    else:return None
    if not .9<=cap/(native*shares)<=1.1 or usd<MIN_CAP_USD:return None
    return {"observed_cap":cap,"observed_cap_usd":usd,"cap_currency":unit,"observed_price":price,
            "observed_shares":shares,"cap_unit_ratio":cap/(native*shares),"usd_per_native":usd/cap,"fx_reference_date":fx["reference_date"],
            "fx_source":fx["source"]}

def screen(provider,region,exchange,lower):
    q=provider.EquityQuery
    query=q("and",[q("eq",["region",region]),q("eq",["exchange",exchange]),
                        q("btwn",["intradaymarketcap",lower,100_000_000_000_000])])
    total=None;off=0;rows=[]
    while total is None or off<total:
        result=provider.screen(query,sortField="intradaymarketcap",sortAsc=True,size=PAGE,offset=off)
        current=result.get("total");page=result.get("quotes")
        if (type(current) is not int or not 0<=current<=MAX_SCREEN_ROWS or
            (total is not None and current!=total) or result.get("start")!=off or not isinstance(page,list)
            or len(page)!=min(PAGE,current-off)):raise ValueError("incomplete or changing screener page")
        total=current;rows.extend(page);off+=len(page)
        if total==0:break
    return rows

def _exact_issuer_name(q,official_name,exchange):
    def norm(value):
        return re.sub(r"[^a-z0-9]","",value.casefold()) if isinstance(value,str) else ""
    target=norm(official_name)
    if not target:return False
    if target in {norm(q.get("longName")),norm(q.get("shortName"))}:return True
    # Yahoo's UK short label often appends the official ordinary class
    # descriptor. Only the exact issuer prefix before the explicit ORD token.
    if exchange=="LSE" and isinstance(q.get("shortName"),str):
        label=re.split(r"\bORD\b",q["shortName"],maxsplit=1,flags=re.I)
        return len(label)==2 and norm(label[0])==target
    return False

def match_source(quotes,official,fx,exchange):
    suffix={"TOR":".TO","VAN":".V","LSE":".L"}[exchange]
    by_ticker=defaultdict(list)
    for q in quotes:
        if isinstance(q,dict) and isinstance(q.get("symbol"),str):by_ticker[q["symbol"]].append(q)
    result=[]
    for ticker,bucket in by_ticker.items():
        if len(bucket)!=1 or not ticker.endswith(suffix):continue
        q=bucket[0];record=official.get(ticker[:-len(suffix)])
        if (record is None or q.get("exchange")!=exchange or q.get("quoteType")!="EQUITY"
            or not _exact_issuer_name(q,record["official_issuer"],exchange)):continue
        cap=observed_cap(q,fx,exchange)
        if cap is None:continue
        result.append({"ticker":ticker,"exchange":exchange,**record,
            "source_quote":{"ticker":ticker,"exchange":exchange,"currency":q["currency"],
            "quote_type":"EQUITY","name":q.get("longName") or q.get("shortName") or record["official_issuer"],**cap}})
    return sorted(result,key=lambda r:r["ticker"])

def _workbook_rows(raw,prefix):
    import openpyxl
    book=openpyxl.load_workbook(BytesIO(raw),read_only=True,data_only=True)
    try:
        matching=[n for n in book.sheetnames if n.startswith(prefix)]
        if len(matching)!=1:raise ValueError("ambiguous official issuer worksheet")
        return list(book[matching[0]].values)
    finally:book.close()

def _fx_fetch(now,fetch):
    start=(now.date()-timedelta(days=7)).isoformat()
    end=now.date().isoformat()
    url=f"{FX_URL}/FXUSDCAD,FXGBPCAD/json?start_date={start}&end_date={end}"
    raw=fetch(url,256_000)
    return dated_fx(json.loads(raw),now),url,sha256(raw).hexdigest()

def collect_canada(provider,now,fetch=_download,fx=None):
    if fx is None:fx,fx_url,fx_digest=_fx_fetch(now,fetch)
    else:fx,fx_url,fx_digest=fx
    raw=fetch(TSX_URL,2_000_000,TSX_PAGE)
    results=[];markets=[]
    for prefix,venue,exchange in (("TSX Issuers ","TSX","TOR"),("TSXV Issuers ","TSXV","VAN")):
        official,stamp,declared=parse_tsx_rows(_workbook_rows(raw,prefix),venue,now)
        # A conservative source query; actual USD cap eligibility is applied
        # only after the current CAD quote/price/share-unit cross-check.
        quotes=screen(provider,"ca",exchange,min(MIN_CAP_USD,MIN_CAP_USD*fx["cad_per_usd"]))
        picked=match_source(quotes,official,fx,exchange)
        if not picked:raise ValueError("no verified company observations on "+exchange)
        results.extend(picked)
        markets.append({"exchange":exchange,"source_asof":stamp,"declared_issuers":declared,
                        "provider_rows":len(quotes),"exact_matches":len(picked)})
    return {"policy":POLICY+"_canada","observed_at":now.isoformat(),"scope":"research_only",
            "source":TSX_PAGE,"source_url":TSX_URL,"source_sha256":sha256(raw).hexdigest(),
            "fx":fx,"fx_url":fx_url,"fx_sha256":fx_digest,"markets":markets,"rows":results}

def collect_uk(provider,now,fetch=_download,fx=None):
    if fx is None:fx,fx_url,fx_digest=_fx_fetch(now,fetch)
    else:fx,fx_url,fx_digest=fx
    meta_raw=fetch(LSE_META,128_000,LSE_PAGE);meta=json.loads(meta_raw)
    rows=meta.get("Data")
    if meta.get("rowCount")!=1 or not isinstance(rows,list) or len(rows)!=1:raise ValueError("ambiguous LSE report metadata")
    row=rows[0]; url=row.get("downloadLink")
    if row.get("reportType")!="latest-instrument-list" or row.get("fileType")!="xlsx" or not isinstance(url,str):
        raise ValueError("unexpected LSE report")
    u=urlparse(url)
    if u.scheme!="https" or u.netloc!="docs.londonstockexchange.com" or not u.path.startswith("/reports/instruments/") or not u.path.lower().endswith(".xlsx"):
        raise ValueError("unexpected LSE workbook origin")
    published=datetime.strptime(row["publishedDate"],"%d-%m-%Y").date()
    if not 0<=(now.date()-published).days<=MAX_REPORT_AGE:raise ValueError("stale LSE manifest")
    raw=fetch(url,16_000_000,LSE_PAGE)
    official,stamp,declared=parse_lse_rows(_rows(raw,"1.1 Shares"),now)
    if not date.fromisoformat(stamp)<=published:raise ValueError("LSE source dates conflict")
    # Provider filters can be in quote minor units (GBp) while its
    # returned marketCap is GBP. Broad discovery, exact unit cross-check.
    quotes=screen(provider,"gb","LSE",min(200_000_000,MIN_CAP_USD/fx["usd_per_gbp"]))
    picked=match_source(quotes,official,fx,"LSE")
    if not picked:raise ValueError("no verified LSE commercial share observations")
    return {"policy":POLICY+"_uk","observed_at":now.isoformat(),"scope":"research_only",
            "source":LSE_PAGE,"source_url":url,"source_sha256":sha256(raw).hexdigest(),
            "manifest_sha256":sha256(meta_raw).hexdigest(),"fx":fx,"fx_url":fx_url,"fx_sha256":fx_digest,
            "markets":[{"exchange":"LSE","source_asof":stamp,"declared_shares":declared,
                        "provider_rows":len(quotes),"exact_matches":len(picked)}],"rows":picked}

def collect_additional(provider,now,fetch=_download):
    """Report source failures separately; do not erase successful US/EUR research."""
    result=[]
    try:fx=_fx_fetch(now,fetch)
    except Exception as exc:
        return [{"policy":POLICY+"_"+venue,"observed_at":now.isoformat(),"scope":"research_only",
                 "status":"source_unavailable","reason":type(exc).__name__,"rows":[]} for venue in ("canada","uk")]
    for collector,venue in ((collect_canada,"canada"),(collect_uk,"uk")):
        try:result.append(collector(provider,now,fetch,fx))
        except Exception as exc:
            result.append({"policy":POLICY+"_"+venue,"observed_at":now.isoformat(),"scope":"research_only",
                           "status":"source_unavailable","reason":type(exc).__name__,"rows":[]})
    return result
