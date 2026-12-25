"""Additive discovery of primary US listed ordinary shares, not eligibility.

The legacy market-cap screeners prioritise small/OTC and the largest
companies. The missing exchange-listed middle is independently paginated,
without intraday-volume constraints. The official current directory must
declare common stock and agree exactly with the provider's listing venue.
A source snapshot is a research intake roster, never a quote or signal.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import logging
import math
import re
try:
    from .prebreakout_listing_class import ListingDirectory, verified_directory_common_stock_declaration
except ImportError:
    from prebreakout_listing_class import ListingDirectory, verified_directory_common_stock_declaration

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

def collect(provider, now, directory=None):
    """Complete pagination or no replacement. Provider rows are discovery only."""
    directory = directory if directory is not None else ListingDirectory(now)
    query = provider.EquityQuery
    accepted = {}
    band_counts = []
    for low, high in BANDS:
        q = query("and", [query("eq", ["region","us"]),
                          query("btwn", ["intradaymarketcap",low,high]),
                          query("or",[query("eq", ["exchange",e]) for e in VENUES])])
        seen = {}
        duplicate_rows = 0
        total = None
        offset = 0
        count = 0
        while total is None or offset < total:
            result = provider.screen(q, sortField="intradaymarketcap", sortAsc=True,
                                     size=PAGE, offset=offset)
            current = result.get("total")
            quotes = result.get("quotes")
            if (type(current) is not int or not 0 <= current <= MAX_PER_BAND
                or (total is not None and current != total)
                or result.get("start") != offset or not isinstance(quotes,list)
                or len(quotes) != min(PAGE,current-offset)):
                raise ValueError("incomplete or changing screener page")
            total = current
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
                if (not isinstance(proof,dict) or proof.get("directory_non_test_non_etf") is not True
                    or not verified_directory_common_stock_declaration(proof,ticker,row["exchange"],now)):
                    continue
                # A directory declaration is not legal/company classification.
                # Fundamental enrichment keeps authority over quote type/cap.
                accepted[ticker] = {"ticker":ticker,"exchange":row["exchange"],
                    "security_name":proof["security_name"],"directory_source":proof["source"],
                    "directory_sha256":proof["source_sha256"],"directory_created_at":proof["source_created_at"],
                    "source_quote":{"ticker":ticker,"currency":"USD","quote_type":"EQUITY",
                                    "exchange":row["exchange"],"observed_cap":row["marketCap"],
                                    "name":row.get("longName") or row.get("shortName") or proof["security_name"]}}
                count += 1
            offset += len(quotes)
            if total == 0: break
        band_counts.append({"minimum_cap_usd":low,"maximum_cap_usd":high,
                            "provider_rows":total,"provider_distinct_symbols":len(seen),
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
        log.info("US listed discovery: %d directory-declared common stocks, not eligibility",len(snapshot["rows"]))
        return [r["ticker"] for r in snapshot["rows"]]
    except Exception as exc:
        previous=_load_cache(path,now)
        log.warning("US listed discovery incomplete (%s); %d previously observed discovery symbols retained",exc,len(previous))
        return previous
