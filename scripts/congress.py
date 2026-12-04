"""US Congressional stock-trade context for Vestra dossiers.

The market build no longer calls Bargo (or any third-party Congress API) on a
per-build basis. A dedicated scheduled job builds data/politicians.json from
fresh disclosure sources, prioritising the official U.S. House Clerk archive.
This module only reads that validated local snapshot and maps it onto the Vestra
US universe.

Congress activity is contextual evidence only; it never changes the core
fundamental company score.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("congress")

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "data" / "politicians.json"
MAX_STALE_DAYS = 60
MAX_PER_TICKER = 100


def _amount_mid(range_str: str | None) -> float | None:
    """Only estimate a midpoint for a fully specified, positive finite range."""
    import math
    if not isinstance(range_str, str):
        return None
    number = r"\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*([KMB])?"
    match = re.fullmatch(number + r"\s*[-–—]\s*" + number, range_str.strip(), re.I)
    if not match:
        return None
    def endpoint(integer, fraction, unit):
        value = float(integer.replace(",", "") + ("." + fraction if fraction else ""))
        return value * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[(unit or "").upper()]
    low = endpoint(*match.groups()[:3])
    high = endpoint(*match.groups()[3:])
    if not (math.isfinite(low) and math.isfinite(high) and 0 < low <= high):
        return None
    return low / 2 + high / 2


def _slug(name: str) -> str:
    return "-".join(re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).split())


def _is_fresh(payload: dict) -> bool:
    try:
        version = int(payload.get("schema_version") or 0)
    except (TypeError, ValueError, OverflowError):
        return False
    if version < 2:
        return False
    if payload.get("data_current") is False:
        return False
    newest = str(payload.get("newest_disclosure") or payload.get("source_last_updated") or "")[:10]
    try:
        age = (dt.date.today() - dt.date.fromisoformat(newest)).days
    except (TypeError, ValueError):
        return False
    # Future-dated disclosures must never be treated as fresh evidence.
    return 0 <= age <= MAX_STALE_DAYS


def _load_snapshot() -> dict | None:
    if not SNAPSHOT.exists():
        log.warning("congress: canonical politicians snapshot missing")
        return None
    try:
        payload = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("congress: invalid politicians snapshot (%s: %s)", type(exc).__name__, exc)
        return None
    if not isinstance(payload, dict) or not _is_fresh(payload):
        log.warning("congress: politicians snapshot is stale or invalid; contextual layer omitted")
        return None
    trades = payload.get("trades")
    if not isinstance(trades, list):
        log.warning("congress: politicians snapshot has no trade list")
        return None
    return payload


def _us_ticker_identity(value: str) -> str:
    """Preserve share classes; remove only an explicit US market suffix."""
    ticker = str(value or "").strip().upper().replace("-", ".")
    return ticker[:-3] if ticker.endswith(".US") else ticker


def _trusted_filing_url(value) -> str:
    """Return only verifiable official disclosure portal links for display.

    An unsupported or malformed link is withheld, without rewriting the
    transaction or inventing a replacement filing.
    """
    if not isinstance(value, str):
        return ""
    raw = value.strip()
    try:
        parts = urlsplit(raw)
        if (parts.scheme != "https" or parts.username is not None
                or parts.password is not None or parts.port is not None
                or parts.query or parts.fragment):
            return ""
        host = (parts.hostname or "").lower()
    except ValueError:
        return ""
    if host == "disclosures-clerk.house.gov":
        if re.fullmatch(r"/public_disc/ptr-pdfs/20\d{2}/\d+\.pdf", parts.path, re.I):
            return raw
    elif host == "efdsearch.senate.gov":
        if parts.path.startswith("/search/view/") and len(parts.path) > len("/search/view/"):
            return raw
    return ""


def _normalize_one(x: dict) -> tuple[str, dict] | None:
    ticker = _us_ticker_identity(x.get("ticker"))
    transaction_date = str(x.get("transaction_date") or "").strip()
    member = str(x.get("member") or "Membro do Congresso").strip()
    if not ticker or not transaction_date:
        return None
    # Validate individual provenance even when the upstream aggregate appears
    # fresh. A malformed or future-dated filing cannot become Smart Money proof.
    today = dt.datetime.now(dt.timezone.utc).date()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", transaction_date) or dt.date.fromisoformat(transaction_date) > today:
            return None
        disclosure = x.get("disclosure_date")
        if disclosure:
            disclosure = str(disclosure).strip()
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", disclosure) or dt.date.fromisoformat(disclosure) > today:
                return None
            # Disclosure cannot chronologically precede its transaction.
            if dt.date.fromisoformat(disclosure) < dt.date.fromisoformat(transaction_date):
                return None
    except (TypeError, ValueError):
        return None
    raw_type = str(x.get("type") or "trade").lower()
    if "purchase" in raw_type or "buy" in raw_type:
        tx_type = "buy"
    elif "sale" in raw_type or "sell" in raw_type:
        tx_type = "sell"
    else:
        tx_type = raw_type or "trade"
    amount_range = x.get("amount") or x.get("amount_range") or "—"
    trade = {
        "member": member,
        "member_slug": _slug(member),
        "chamber": str(x.get("chamber") or "").lower(),
        "state": x.get("state") or "",
        "party": x.get("party") or "",
        "type": tx_type,
        "amount_range": amount_range,
        "transaction_date": transaction_date,
        "disclosure_date": x.get("disclosure_date") or None,
        "value_mid": _amount_mid(str(amount_range)),
        "asset": x.get("asset") or "",
        "filing_portal": _trusted_filing_url(x.get("filing_url")),
    }
    return ticker, trade


def _trade_key(ticker: str, trade: dict) -> tuple:
    return (
        str(trade.get("member") or "").lower(),
        ticker,
        str(trade.get("transaction_date") or ""),
        str(trade.get("disclosure_date") or ""),
        str(trade.get("type") or "").lower(),
        str(trade.get("amount_range") or ""),
        str(trade.get("asset") or ""),
    )


def fetch_congress_for_universe(us_tickers: list[str]) -> dict[str, list[dict]]:
    """Map the already-validated canonical snapshot onto Vestra's US universe."""
    universe = {_us_ticker_identity(t) for t in us_tickers if _us_ticker_identity(t)}
    if not universe:
        return {}
    payload = _load_snapshot()
    if not payload:
        return {}

    grouped: dict[str, list[dict]] = {}
    seen: set[tuple] = set()
    source_rows = 0
    for item in payload.get("trades") or []:
        if not isinstance(item, dict):
            continue
        normalized = _normalize_one(item)
        if not normalized:
            continue
        source_rows += 1
        ticker, trade = normalized
        if ticker not in universe:
            continue
        key = _trade_key(ticker, trade)
        if key in seen:
            continue
        seen.add(key)
        grouped.setdefault(ticker, []).append(trade)

    for ticker, trades in grouped.items():
        trades.sort(
            key=lambda x: str(x.get("disclosure_date") or x.get("transaction_date") or ""),
            reverse=True,
        )
        grouped[ticker] = trades[:MAX_PER_TICKER]

    log.info(
        "congress: mapped %d canonical disclosures from %s onto %d Vestra tickers",
        source_rows,
        payload.get("source") or "politicians snapshot",
        len(grouped),
    )
    return grouped
