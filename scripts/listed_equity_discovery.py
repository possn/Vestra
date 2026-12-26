"""Additive discovery of primary US listed ordinary shares, not eligibility.

The legacy market-cap screeners prioritise small/OTC and the largest
companies. The missing exchange-listed middle is independently paginated,
without intraday-volume constraints. The official current directory must
declare common stock or a verified Nasdaq ordinary-share/common-share label and agree
exactly with the provider's listing venue.
A source snapshot is a research intake roster, never a quote or signal.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import logging
import math
import re
try:
    from .prebreakout_listing_class import ListingDirectory, verified_directory_common_stock_declaration, verified_directory_calendar_listing
except ImportError:
    from prebreakout_listing_class import ListingDirectory, verified_directory_common_stock_declaration, verified_directory_calendar_listing

log = logging.getLogger(__name__)
VENUES = ("NYQ", "NMS", "NGM", "NCM", "ASE")
BANDS = ((300_000_000, 2_000_000_000), (2_000_000_000, 10_000_000_000),
         (10_000_000_000, 100_000_000_000_000))
PAGE = 250
MAX_PER_BAND = 2500
POLICY = "us_listed_common_stock_discovery_v1"
CACHE = Path(__file__).resolve().parents[1] / "data" / "us-listed-equity-discovery.json"
SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9-]{0,14}")

def _number(value):
    return type(value) in (int,float) and math.isfinite(value)

# Separate exact ordinary-share evidence; never broaden the benchmark common-stock
# declaration. Dated exact SEC shell-company exclusions apply prospectively.
_ORDINARY_SHELLS={
    "ARCI":("Archimedes Tech SPAC Partners III Co. - Ordinary Share","https://www.sec.gov/Archives/edgar/data/2083910/000121390026120675/ea0310832-10q_archimedes3.htm"),
    "DMII":("Drugs Made In America Acquisition II Corp. - Ordinary Shares","https://www.sec.gov/Archives/edgar/data/2040475/000147793226007044/dmii_10q.htm"),
    "GUAC":("Berto Acquisition Corp. II - Ordinary Shares","https://www.sec.gov/Archives/edgar/data/2033122/000182912626012795/bertoacquisition_s4.htm"),
    "TACO":("Berto Acquisition Corp. - Ordinary Shares","https://www.sec.gov/Archives/edgar/data/2033122/000182912626012405/bertoacquisition_10q.htm"),
}
def _name_key(name):
    return "".join(c for c in name.casefold() if c.isalnum()) if isinstance(name,str) else ""

def verified_nasdaq_ordinary_quote(proof,row,now):
    if not isinstance(proof,dict) or not isinstance(row,dict):return None
    t=row.get("symbol");venue=row.get("exchange");label=proof.get("security_name")
    if (venue not in ("NMS","NGM","NCM") or proof.get("source")!="nasdaqlisted.txt"
        or proof.get("directory_non_test_non_etf") is not True
        or not verified_directory_calendar_listing(proof,t,venue,now)
        or row.get("quoteType")!="EQUITY" or row.get("currency")!="USD"
        or not isinstance(label,str) or not re.search(r"\bordinary shares?\s*$",label,re.I)
        or re.search(r"\b(warrants?|rights?|units?|preferred|convertible|notes?|debentures?|bonds?|depos[io]tary|ADR|ADS)\b",label,re.I)
        or " - " not in label):return None
    reviewed=_ORDINARY_SHELLS.get(t)
    if reviewed and label==reviewed[0] and "2026-12-26"<=now.date().isoformat()<"2027-01-26":return None
    return _reconciled_share_quote(row,label.rsplit(" - ",1)[0].strip(),"ordinary_share")

def verified_nasdaq_common_shares_quote(proof,row,now):
    """Exact common-share listing label, separate from the benchmark class."""
    if not isinstance(proof,dict) or not isinstance(row,dict):return None
    t=row.get("symbol");venue=row.get("exchange");label=proof.get("security_name")
    if (venue not in ("NMS","NGM","NCM") or proof.get("source")!="nasdaqlisted.txt"
        or proof.get("directory_non_test_non_etf") is not True
        or not verified_directory_calendar_listing(proof,t,venue,now)
        or row.get("quoteType")!="EQUITY" or row.get("currency")!="USD"
        or not isinstance(label,str)):return None
    parts=label.split(" - ")
    if (len(parts)!=2 or not parts[0].strip() or
        re.fullmatch(r"(?:class\s+[a-z0-9-]+\s+)?common shares?(?:\s*[,]?\s+class\s+[a-z0-9-]+)?\s*",parts[1],re.I) is None):
        return None
    return _reconciled_share_quote(row,parts[0].strip(),"common_share")

def verified_nasdaq_other_equity_share_quote(proof,row,now):
    """Exact registered and subordinate voting share labels; no benchmark reclassification."""
    if not isinstance(proof,dict) or not isinstance(row,dict):return None
    t=row.get("symbol");venue=row.get("exchange");label=proof.get("security_name")
    if (venue not in ("NMS","NGM","NCM") or proof.get("source")!="nasdaqlisted.txt"
        or proof.get("directory_non_test_non_etf") is not True
        or not verified_directory_calendar_listing(proof,t,venue,now)
        or row.get("quoteType")!="EQUITY" or row.get("currency")!="USD"
        or not isinstance(label,str)):return None
    parts=label.split(" - ")
    if len(parts)!=2 or not parts[0].strip():return None
    # Deliberately exclude composite classes, depositary receipts, rights, units and debt.
    descriptor=parts[1].strip()
    if re.fullmatch(r"(?:class\s+[a-z0-9-]+\s+)?(?:common\s+)?subordinate voting shares?",descriptor,re.I):
        share_label="subordinate_voting_share"
    elif re.fullmatch(r"registered shares?",descriptor,re.I):
        share_label="registered_share"
    else:return None
    return _reconciled_share_quote(row,parts[0].strip(),share_label)

def _reconciled_share_quote(row,issuer,share_label):
    t=row.get("symbol");venue=row.get("exchange")
    name=next((row.get(k) for k in ("longName","shortName") if _name_key(row.get(k))==_name_key(issuer)),None)
    cap,price,shares=(row.get(k) for k in ("marketCap","regularMarketPrice","sharesOutstanding"))
    if not name or not all(_number(v) and v>0 for v in (cap,price,shares)) or cap<300e6:return None
    ratio=cap/(price*shares)
    if not .9<=ratio<=1.1:return None
    return {"ticker":t,"currency":"USD","quote_type":"EQUITY","exchange":venue,"observed_cap":cap,"name":name,
            "observed_price":price,"observed_shares":shares,"cap_currency":"USD","cap_unit_ratio":ratio,
            "directory_security_class":share_label+"_label_not_legal_operating_proof"}

class ScreenerPageDrift(ValueError):
    """The provider changed its count or returned an incomplete page."""

def _query(provider,low,high):
    q=provider.EquityQuery
    return q("and",[q("eq",["region","us"]),q("btwn",["intradaymarketcap",low,high]),
                    q("or",[q("eq",["exchange",e]) for e in VENUES])])

def _page(provider,query,offset,expected=None):
    result=provider.screen(query,sortField="intradaymarketcap",sortAsc=True,size=PAGE,offset=offset)
    count=result.get("total");rows=result.get("quotes")
    if (type(count) is not int or not 0<=count<=MAX_PER_BAND
        or (expected is not None and count!=expected) or result.get("start")!=offset
        or not isinstance(rows,list) or len(rows)!=min(PAGE,max(0,count-offset))):
        raise ScreenerPageDrift("incomplete or changing screener page")
    return count,rows

def _screen_band(provider,low,high,remaining_fallback_calls):
    """Use strict pagination; on count drift discard the whole affected band.
    A bounded fresh one-response-per-subrange replay does not rely on offset
    stability. Shared inclusive boundaries cannot silently lose fractional caps.
    """
    query=_query(provider,low,high)
    try:
        count=None;off=0;rows=[]
        while count is None or off<count:
            count,page=_page(provider,query,off,count);rows.extend(page);off+=len(page)
            if count==0:break
        return rows,"stable_pagination",{"raw_rows":len(rows),"leaf_exposed_cap_conflicts":0,"quarantined_symbols":[]}
    except ScreenerPageDrift:
        if remaining_fallback_calls[0]<=0:raise
    leaves=[];seen={};conflicts=set();outside=0
    def split(lo,hi):
        nonlocal outside
        if remaining_fallback_calls[0]<=0:raise ScreenerPageDrift("bounded single-page recovery exhausted")
        remaining_fallback_calls[0]-=1
        count,page=_page(provider,_query(provider,lo,hi),0)
        if count>PAGE:
            # Use the first-page boundary to choose a roughly page-sized range;
            # never zip or reuse its partial rows as evidence from either leaf.
            caps=[r.get("marketCap") for r in page if isinstance(r,dict)]
            mid=math.floor(caps[-1]) if caps and _number(caps[-1]) else math.floor(math.sqrt(lo*hi))
            if not lo<mid<hi:mid=(lo+hi)//2
            if not lo<mid<hi:raise ScreenerPageDrift("unsplittable cap range")
            split(lo,mid);split(mid,hi);return
        for r in page:
            t=r.get("symbol") if isinstance(r,dict) else None
            cap=r.get("marketCap") if isinstance(r,dict) else None
            if not isinstance(t,str) or not t:raise ScreenerPageDrift("single-page missing symbol")
            # Yahoo filters on intradaymarketcap but exposes marketCap, which
            # can be null (other security classes) or differ from the filter.
            # The leaf is a complete *request* partition, not cap evidence.
            # Apply the original parent-band cap gate when admitting each row.
            if not _number(cap) or not lo<=cap<=hi:outside+=1
            identity=tuple(r.get(k) for k in ("quoteType","currency","exchange","marketCap","regularMarketPrice","sharesOutstanding","longName","shortName"))
            if t in seen and seen[t]!=identity:conflicts.add(t)
            else:seen[t]=identity
        leaves.extend(page)
    split(low,high)
    if len(seen)>MAX_PER_BAND:raise ScreenerPageDrift("recovered band above bounded capacity")
    return [r for r in leaves if r["symbol"] not in conflicts],"bounded_single_page_recovery",{"raw_rows":len(leaves),"leaf_exposed_cap_conflicts":outside,"quarantined_symbols":sorted(conflicts)}

def collect(provider, now, directory=None):
    """Complete pagination or no replacement. Provider rows are discovery only."""
    directory = directory if directory is not None else ListingDirectory(now)
    accepted = {}
    fallback_calls=[40]
    band_counts = []
    for low, high in BANDS:
        quotes,route,diagnostics=_screen_band(provider,low,high,fallback_calls)
        seen = {}
        duplicate_rows = 0
        count = 0
        for row in quotes:
            ticker = row.get("symbol") if isinstance(row,dict) else None
            if not isinstance(ticker,str) or not ticker:
                raise ValueError("missing screener symbol")
            identity=(row.get("quoteType"),row.get("currency"),row.get("exchange"))
            if ticker in seen:
                if seen[ticker]!=identity:
                    raise ValueError("conflicting duplicate screener identity")
                duplicate_rows += 1
                continue
            seen[ticker]=identity
            if (not SYMBOL.fullmatch(ticker) or row.get("quoteType")!="EQUITY"
                or row.get("currency")!="USD" or row.get("exchange") not in VENUES
                or not _number(row.get("marketCap")) or not low<=row["marketCap"]<=high):
                continue
            proof=directory.lookup(ticker)
            if not isinstance(proof,dict) or proof.get("directory_non_test_non_etf") is not True:
                continue
            common=verified_directory_common_stock_declaration(proof,ticker,row["exchange"],now)
            ordinary=None if common else verified_nasdaq_ordinary_quote(proof,row,now)
            common_share=None if common or ordinary else verified_nasdaq_common_shares_quote(proof,row,now)
            other_share=None if common or ordinary or common_share else verified_nasdaq_other_equity_share_quote(proof,row,now)
            if not common and ordinary is None and common_share is None and other_share is None:continue
            # A directory declaration is not legal/company classification.
            # Fundamental enrichment keeps authority over quote type/cap.
            accepted[ticker] = {"ticker":ticker,"exchange":row["exchange"],
                "security_name":proof["security_name"],"directory_source":proof["source"],
                "directory_sha256":proof["source_sha256"],"directory_created_at":proof["source_created_at"],
                "source_quote":{"ticker":ticker,"currency":"USD","quote_type":"EQUITY",
                                "exchange":row["exchange"],"observed_cap":row["marketCap"],
                                "name":row.get("longName") or row.get("shortName") or proof["security_name"]} if common else (ordinary or common_share or other_share),
                                **({"directory_share_label":"ordinary_share"} if ordinary else
                                   {"directory_share_label":"common_share"} if common_share else
                                   {"directory_share_label":other_share["directory_security_class"].removesuffix("_label_not_legal_operating_proof")} if other_share else {})}
            count += 1
        band_counts.append({"minimum_cap_usd":low,"maximum_cap_usd":high,
                            "provider_rows":diagnostics["raw_rows"],"provider_distinct_symbols":len(seen)+len(diagnostics["quarantined_symbols"]),"page_route":route,
                            "leaf_exposed_cap_conflicts":diagnostics["leaf_exposed_cap_conflicts"],"quarantined_symbols":diagnostics["quarantined_symbols"],
                            "duplicate_rows":duplicate_rows,"matched_directory_rows":count})
    if not accepted:
        raise ValueError("directory or provider returned no matched common stocks")
    return {"policy":POLICY,"observed_at":now.isoformat(),
            "scope":"discovery_only_no_eligibility_effect_until_canonical_enrichment",
            "bands":band_counts,"rows":[accepted[t] for t in sorted(accepted)]}

def _load_cache(path, now):
    try:
        payload=json.loads(path.read_text(encoding="utf-8"))
        stamp=datetime.fromisoformat(payload["observed_at"])
        if (payload.get("policy")!=POLICY or stamp.tzinfo is None
            or not timedelta(0)<=now-stamp<=timedelta(days=7)
            or not isinstance(payload.get("rows"),list)):
            return []
        rows=payload["rows"]
        if not rows or any(not isinstance(r,dict) or not isinstance(r.get("ticker"),str)
            or not SYMBOL.fullmatch(r["ticker"]) or r.get("exchange") not in VENUES
            or not isinstance(r.get("directory_sha256"),str)
            or re.fullmatch(r"[a-f0-9]{64}",r["directory_sha256"]) is None for r in rows):
            return []
        return sorted({r["ticker"] for r in rows})
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return []

def listed_us_equities(provider, *, now=None, path=CACHE, directory=None):
    """Preserve the previous complete discovery roster if a source is down."""
    now=now or datetime.now(timezone.utc)
    path=Path(path)
    try:
        snapshot=collect(provider,now,directory)
        prev=_load_cache(path,now)
        # Directory outage on one exchange or a partial provider response
        # must not silently collapse previously discovered coverage.
        if prev and len(snapshot["rows"])*10 < len(prev)*8:
            raise ValueError("listed discovery roster contracted materially")
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        tmp.replace(path)
        log.info("US listed discovery: %d directory-declared equity listings, not eligibility",len(snapshot["rows"]))
        return [r["ticker"] for r in snapshot["rows"]]
    except Exception as exc:
        previous=_load_cache(path,now)
        log.warning("US listed discovery incomplete (%s); %d previously observed discovery symbols retained",exc,len(previous))
        return previous
