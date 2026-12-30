"""Reviewed Nasdaq Trader listing evidence for prospective US benchmark identity.

The directory declares a listed security's class and market, not the issuer's
domicile, liquidity, investment type or point-in-time price basis.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

POLICY="nasdaq_trader_exact_common_stock_at_capture_v1"
MAX_BYTES=1_500_000
MAX_AGE=timedelta(hours=72)
# Official layout: https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs
BASE="https://www.nasdaqtrader.com/dynamic/symdir/"
FILES={
    "nasdaqlisted.txt":("Symbol","Security Name","Market Category","Test Issue",
                        "Financial Status","Round Lot Size","ETF","NextShares"),
    "otherlisted.txt":("ACT Symbol","Security Name","Exchange","CQS Symbol","ETF",
                       "Round Lot Size","Test Issue","NASDAQ Symbol"),
}
EXCHANGES={"nasdaqlisted.txt":{"Q":"NMS","G":"NGM","S":"NCM"},
           "otherlisted.txt":{"N":"NYQ","A":"ASE","P":"PCX","Z":"BTS"}}


def _in_time(stamp,observed):
    return (stamp.tzinfo is not None and observed.tzinfo is not None
            and timedelta(0)<=observed-stamp<=MAX_AGE)


# Bounded exact issuer-filing pilot. Directory labels are not legal proof:
# HMC is called Common Stock in the directory yet its filed NYSE class is ADS.
ISSUER_REVIEWED="2026-12-12"
ISSUER_REVIEW_BY="2027-03-12"
# These exact share classes were reviewed after the initial pilot. No
# pre-review capture can inherit a filing certificate from this extension.
# The December 17 batch uses the next full UTC day to avoid backdating it.
ISSUER_ADDITIONAL_REVIEWED={
    "MAR":"2026-12-16","ABNB":"2026-12-16",
    "CTAS":"2026-12-18","RSG":"2026-12-18","WELL":"2026-12-18",
}
ISSUER_CLASS={
    "AAPL":("NMS","Apple Inc. - Common Stock","common_stock",
            "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"),
    "GILD":("NMS","Gilead Sciences, Inc. - Common Stock","common_stock",
            "https://www.sec.gov/Archives/edgar/data/882095/000088209526000039/gild-20260930.htm"),
    "UDR":("NYQ","UDR, Inc. Common Stock","common_stock",
           "https://www.sec.gov/Archives/edgar/data/74208/000007420826000073/R1.htm"),
    "MAR":("NMS","Marriott International - Class A Common Stock","common_stock",
           "https://www.sec.gov/Archives/edgar/data/1048286/000104828626000043/mar-20260930.htm"),
    "ABNB":("NMS","Airbnb, Inc. - Class A Common Stock","common_stock",
            "https://www.sec.gov/Archives/edgar/data/1559720/000155972026000032/abnb-20260930.htm"),
    # Same-context SEC title, ticker and exchange reviewed against the
    # 2026-12-17 07:00 ET directory. WELL c-2 is the common class, not
    # the distinct WELL/28 and WELL/34 debt guarantee contexts.
    # SEC accepted CTAS 2026-10-07T20:17:00Z (c-1).
    "CTAS":("NMS","Cintas Corporation - Common Stock","common_stock",
            "https://www.sec.gov/Archives/edgar/data/723254/000072325426000047/ctas-20260831.htm"),
    # SEC accepted RSG 2026-10-30T01:50:50Z (c-1).
    "RSG":("NYQ","Republic Services, Inc. Common Stock","common_stock",
           "https://www.sec.gov/Archives/edgar/data/1060391/000106039126000327/rsg-20260930.htm"),
    # SEC accepted WELL 2026-10-27T20:05:04Z (c-2).
    "WELL":("NYQ","Welltower Inc. Common Stock","common_stock",
            "https://www.sec.gov/Archives/edgar/data/766704/000076670426000046/well-20260930.htm"),
    "HMC":("NYQ","Honda Motor Company, Ltd. Common Stock","depositary_share",
           "https://www.sec.gov/Archives/edgar/data/715153/000119312526274991/d116494d20f.htm"),
}


# The exact Nasdaq separator distinguishes the issuer from the security label.
# Prospective only: Preferred Bank and Our Bond, Inc. are names, not share classes.
_NASDAQ_ISSUER_LABEL_FROM=datetime(2026,12,26,16,40,tzinfo=timezone.utc)
def _classify(name,source=None,observed=None):
    if (source=="nasdaqlisted.txt" and observed is not None
        and observed>=_NASDAQ_ISSUER_LABEL_FROM):
        parts=name.split(" - ")
        if (len(parts)==2 and parts[0].strip()
            and re.fullmatch(r"(?:class\s+[a-z0-9-]+\s+)?common stock(?:\s*[,]?\s+class\s+[a-z0-9-]+)?\s*",parts[1],re.I)):
            return "directory_declares_common_stock"

    if re.search(r"\b(depositary|depository|ADR|ADS)\b",name,re.I):
        return "depositary_receipt_or_share"
    if re.search(r"\b(warrants?|rights?|units?|preferred|convertible|notes?|debentures?|bonds?)\b",name,re.I):
        return "compound_or_other_security"
    if re.search(r"\bcommon stock(?:\s*[,]?\s+class\s+[a-z0-9-]+)?\s*$",name,re.I):
        return "directory_declares_common_stock"
    return "unverified"


def issuer_filing_evidence(listing,ticker,observed):
    entry=ISSUER_CLASS.get(ticker)
    as_of=observed.astimezone(timezone.utc).date().isoformat()
    reviewed=ISSUER_ADDITIONAL_REVIEWED.get(ticker,ISSUER_REVIEWED)
    if (entry is None or not isinstance(listing,dict)
        or not reviewed<=as_of<ISSUER_REVIEW_BY):
        return None
    exchange,name,kind,source=entry
    if listing.get("ticker")!=ticker or listing.get("exchange")!=exchange or listing.get("security_name")!=name:
        return None
    return {"ticker":ticker,"exchange":exchange,"security_class":kind,"issuer_filing_url":source,
            "reviewed_on":reviewed,"review_by":ISSUER_REVIEW_BY}


def _file(source,data,observed):
    """Require the documented header and exactly one trailing ET creation stamp."""
    if not isinstance(data,bytes) or not data or len(data)>MAX_BYTES:
        raise ValueError("invalid listing file size")
    lines=data.decode("utf-8-sig").splitlines()
    if len(lines)<3 or tuple(lines[0].split("|"))!=FILES[source]:
        raise ValueError("unrecognized directory schema")
    marker=re.fullmatch(r"File Creation Time: (\d{10}:\d{2})\|+",lines[-1])
    if not marker:
        raise ValueError("directory creation time missing")
    local=datetime.strptime(marker.group(1),"%m%d%Y%H:%M").replace(tzinfo=ZoneInfo("America/New_York"))
    if local.utcoffset()!=local.replace(fold=1).utcoffset():
        raise ValueError("ambiguous directory creation clock")
    stamp=local.astimezone(timezone.utc)
    if not _in_time(stamp,observed):
        raise ValueError("directory not current at capture")
    fields=FILES[source]
    date_value=stamp.isoformat()
    digest=sha256(data).hexdigest()
    rows={}
    for line in lines[1:-1]:
        raw=line.split("|")
        if len(raw)!=len(fields) or not raw[0] or raw[0].startswith("File Creation Time"):
            raise ValueError("malformed directory row")
        row=dict(zip(fields,raw))
        ticker=raw[0]
        if ticker in rows:
            rows[ticker]=None
            continue
        exchange=EXCHANGES[source].get(row.get("Market Category",row.get("Exchange")))
        name=row["Security Name"]
        non_test_non_etf=(row["ETF"]=="N" and row["Test Issue"]=="N"
                          and row.get("NextShares","N")=="N")
        security_class=_classify(name,source,observed) if non_test_non_etf else "unverified"
        rows[ticker]={"policy":POLICY,"ticker":ticker,"security_name":name,
                      "security_class":security_class,"exchange":exchange,
                      "directory_non_test_non_etf":non_test_non_etf,
                      "source":source,"source_sha256":digest,"source_created_at":date_value}
    return rows,date_value


def _download(source):
    request=Request(BASE+source,headers={"User-Agent":"Vestra public listed-security identity"})
    with urlopen(request,timeout=5) as response:
        return response.read(MAX_BYTES+1)


class ListingDirectory:
    """Get each of two bounded directory files at most once, only on demand."""
    def __init__(self,now,fetch=_download):
        self.now=now
        self.fetch=fetch
        self._rows=None

    def lookup(self,ticker):
        if self._rows is None:
            self._rows={}
            try:
                first,stamp1=_file("nasdaqlisted.txt",self.fetch("nasdaqlisted.txt"),self.now)
                second,stamp2=_file("otherlisted.txt",self.fetch("otherlisted.txt"),self.now)
                if stamp1==stamp2:
                    self._rows={**first,**second}
                    for conflict in first.keys() & second.keys():
                        self._rows[conflict]=None
            except (OSError,ValueError,TypeError):
                pass
        return self._rows.get(ticker)


def verified_directory_common_stock_declaration(proof,ticker,exchange,observed):
    if (not isinstance(proof,dict) or proof.get("policy")!=POLICY
        or proof.get("ticker")!=ticker or proof.get("exchange")!=exchange
        or proof.get("security_class")!="directory_declares_common_stock"):
        return False
    source=proof.get("source")
    digest=proof.get("source_sha256")
    name=proof.get("security_name")
    if (not isinstance(source,str) or exchange not in EXCHANGES.get(source,{}).values()
        or not isinstance(digest,str) or re.fullmatch(r"[a-f0-9]{64}",digest) is None
        or not isinstance(name,str) or _classify(name,source,observed)!="directory_declares_common_stock"):
        return False
    try:
        return _in_time(datetime.fromisoformat(proof["source_created_at"]),observed)
    except (ValueError,TypeError,KeyError):
        return False


def verified_directory_calendar_listing(proof,ticker,exchange,observed):
    """Exact current listing venue, not proof of common-stock class.

    The official listing exchange sets the cash-equity calendar regardless of
    whether the listed interest is a common share, ADS or partnership unit.
    Keep legal-class and benchmark matching checks separate. Legacy common
    stock records remain auditable; broader proof needs the raw directory
    flags checked at ingestion, never an inferred class name.
    """
    if not isinstance(proof,dict):
        return False
    flags=proof.get("directory_non_test_non_etf")
    if flags is None:
        return verified_directory_common_stock_declaration(proof,ticker,exchange,observed)
    if (flags is not True or proof.get("policy")!=POLICY
        or proof.get("ticker")!=ticker or proof.get("exchange")!=exchange):
        return False
    source=proof.get("source")
    digest=proof.get("source_sha256")
    name=proof.get("security_name")
    if (not isinstance(source,str) or exchange not in EXCHANGES.get(source,{}).values()
        or not isinstance(digest,str) or re.fullmatch(r"[a-f0-9]{64}",digest) is None
        or not isinstance(name,str) or not name.strip()
        or proof.get("security_class") not in
            (_classify(name,source,observed),_classify(name))):
        return False
    try:
        return _in_time(datetime.fromisoformat(proof["source_created_at"]),observed)
    except (ValueError,TypeError,KeyError):
        return False

# Dec30 review: the following exact obsolete canonical listings were absent
# from BOTH official Nasdaq Trader directories at 19:01 UTC (file SHA256s
# 48bfffd5e80ac155809bf4a5ea5d6d1cdf285e6c9c84e9fc38055a5b09c01030 and
# 5e9b01ab837897a183525b33d3ec9dec3bafd389d58bbef1f1acbaa91ca348d2).
# SEC filings independently prove completed retirement/transfer; absence by
# itself is never sufficient. Only scanner membership is changed, prospectively.
_RETIRED_LISTINGS={
    "ATKR":("Atkore Inc.","NYQ","2026-10-19","https://www.sec.gov/Archives/edgar/data/1666138/000166613826000041/atkr-20261019.htm"),
    "WBD":("Warner Bros. Discovery, Inc. - ","NMS","2026-10-06","https://www.sec.gov/Archives/edgar/data/1437107/000119312526415055/d200872d8k.htm"),
    "KVUE":("Kenvue Inc.","NYQ","2026-11-02","https://www.sec.gov/Archives/edgar/data/1944048/000095015726001147/form8-k.htm"),
    "AES":("The AES Corporation","NYQ","2026-12-02","https://www.sec.gov/Archives/edgar/data/874761/000114036126046491/ef20086799_8k.htm"),
    "BKH":("Black Hills Corporation","NYQ","2026-11-16","https://www.sec.gov/Archives/edgar/data/1130464/000110465926127601/tm2629827d1_ex99-1.htm"),
    "BEPC":("Brookfield Renewable Corporatio","NYQ","2026-12-22","https://www.sec.gov/Archives/edgar/data/1791863/000110465926140624/tm2632183d1_ex99-1.htm"),
    "PSKY":("Paramount Skydance Corporation","NMS","2026-10-06","https://www.sec.gov/Archives/edgar/data/2041610/000110465926113913/tm2626659d7_8k.htm"),
}

def reviewed_retired_listing(symbol,row,as_of):
    from datetime import date
    entry=_RETIRED_LISTINGS.get(symbol)
    if entry is None or not isinstance(row,dict) or type(as_of) is not date:return None
    if not date(2026,12,31)<=as_of<date(2027,3,31):return None
    name,venue,ended,source=entry
    if (row.get("ticker"),row.get("name"),row.get("region"),row.get("currency"),row.get("quote_type"))!=(symbol,name,"United States","USD","EQUITY"):return None
    venues={"NYQ":{"NYQ","NYSE","XNYS"},"NMS":{"NMS","NASDAQ","XNAS"}}[venue]
    for field in ("exchange","venue","mic"):
        if row.get(field) is not None and (not isinstance(row[field],str) or row[field] not in venues):return None
    quote=row.get("source_quote")
    if quote is not None and (not isinstance(quote,dict) or (quote.get("ticker"),quote.get("currency"),quote.get("quote_type"),quote.get("exchange"))!=(symbol,"USD","EQUITY",venue)):return None
    return {"ticker":symbol,"last_listing_end":ended,"prior_venue":venue,"source":source,
            "reviewed_from":"2026-12-31","review_by":"2027-03-31"}

def exclude_reviewed_retired_listings(rows,as_of):
    """Preserve conflicts, portfolio records and dated prior research."""
    by={}
    for row in rows:
        if isinstance(row,dict) and isinstance(row.get("ticker"),str):
            by.setdefault(row["ticker"],[]).append(row)
    removals={}
    for ticker,bucket in by.items():
        proofs=[reviewed_retired_listing(ticker,row,as_of) for row in bucket]
        if all(proofs):removals[ticker]=proofs[0]
    return [row for row in rows if not isinstance(row,dict) or not isinstance(row.get("ticker"),str) or row["ticker"] not in removals],removals

# These are prospective vetoes on *unproved* predecessor history, not claims
# that all prior bars are wrong. CASK was previously issued by a different CIK;
# the new CASK's legitimate MGPI predecessor would require an independently
# reconciled dated identity+adjustment bridge. AOMC's completed merger changed
# its economic structure. The provider reports old histories under both symbols.
_REVIEWED_HISTORY_BOUNDARIES={
    # Closing created a materially different operating company; don't
    # infer the predecessor's base/MA history under the new listing.
    "HZN":{"names":("Bright Horizon Energy Corporation",),
           "venue":"NYQ","first_session":"2026-11-16","reviewed_from":"2026-12-31",
           "source":"https://www.sec.gov/Archives/edgar/data/1130464/000110465926127601/tm2629827d1_ex99-1.htm",
           "reason":"combined_company_after_merger"},
    "SKYD":{"names":("Skydance Corporation",),
            "venue":"NYQ","first_session":"2026-10-06","reviewed_from":"2026-12-31",
            "source":"https://www.sec.gov/Archives/edgar/data/2041610/000110465926113913/tm2626659d7_8k.htm",
            "reason":"combined_company_after_merger"},
    # A when-issued TRAXV market was not regular-way TRAX; the completed
    # separation and first regular-way Nasdaq session are independently dated.
    "TRAX":{"names":("First Tracks Biotherapeutics, Inc.",),
            "venue":"NMS","first_session":"2026-04-20","reviewed_from":"2026-12-30",
            "source":"https://www.sec.gov/Archives/edgar/data/1370053/000119312526164330/d120122d8k.htm",
            "reason":"regular_way_after_spin_off"},
    # The long history reported under TLWR includes predecessor JATT, not the
    # operating company after its completed business combination.
    "TLWR":{"names":("Talawar Tx Inc.",),
            "venue":"NCM","first_session":"2026-12-09","reviewed_from":"2026-12-30",
            "source":"https://www.sec.gov/Archives/edgar/data/2140859/000119312526496157/tlwr-20261208.htm",
            "reason":"combined_company_after_merger"},
    "PSQL":{"names":("Pasqal Holding SA",),
            "venue":"NGM","first_session":"2026-08-28","reviewed_from":"2026-12-26",
            "source":"https://www.sec.gov/Archives/edgar/data/2119292/000121390026094393/ea0303667-6k_pasqal.htm",
            "reason":"combined_company_after_merger"},
    "AOMC":{"names":("American Ocean Minerals Corporation","American Ocean Minerals Corpora"),
            "venue":"NCM","first_session":"2026-12-10","reviewed_from":"2026-12-26",
            "source":"https://www.sec.gov/Archives/edgar/data/798528/000119312526493784/d191698d8k.htm",
            "reason":"combined_company_after_merger"},
    "CASK":{"names":("Sempreon, Inc.","Sempreon Inc."),
            "venue":"NMS","first_session":"2026-11-02","reviewed_from":"2026-12-26",
            "source":"https://www.sec.gov/Archives/edgar/data/835011/000114036126047859/xslSCHEDULE_13D_X02/primary_doc.xml",
            "prior_ticker_identity":"https://www.sec.gov/Archives/edgar/data/1788230/000178823025000153/cask-20250918.htm",
            "reason":"reused_ticker_predecessor_unreconciled"},
}

def reviewed_history_boundary(ticker,row,as_of):
    """Match only the reviewed issuer/type/currency; unknown names do not promote."""
    from datetime import date
    entry=_REVIEWED_HISTORY_BOUNDARIES.get(ticker)
    if entry is None or not isinstance(row,dict) or type(as_of) is not date:return None
    if as_of.isoformat()<entry["reviewed_from"] or row.get("ticker")!=ticker or row.get("currency")!="USD" or row.get("quote_type")!="EQUITY" or row.get("name") not in entry["names"]:return None
    if row.get("region")!="United States":return None
    source=row.get("source_quote")
    if source is not None and (not isinstance(source,dict) or source.get("ticker")!=ticker or source.get("currency")!="USD" or source.get("quote_type")!="EQUITY" or source.get("exchange")!=entry["venue"]):return None
    return {k:v for k,v in entry.items() if k!="names"}

def reviewed_quote_history_boundary(ticker,quote,as_of):
    from collections.abc import Mapping
    if not isinstance(quote,Mapping) or quote.get("symbol")!=ticker:return None
    row={"ticker":ticker,"currency":quote.get("currency"),"quote_type":quote.get("instrumentType"),
         "region":"United States","source_quote":{"ticker":ticker,"currency":quote.get("currency"),
             "quote_type":quote.get("instrumentType"),"exchange":quote.get("exchangeName")}}
    for field in ("longName","shortName"):
        proof=reviewed_history_boundary(ticker,{**row,"name":quote.get(field)},as_of)
        if proof:return proof
    return None

def at_or_after_history_boundary(bars,boundary):
    """Only omit earlier dates. Never add, rewrite or infer a candle."""
    if not boundary:return bars
    return [bar for bar in bars if isinstance(bar.get("date"),str) and bar["date"]>=boundary["first_session"]]
