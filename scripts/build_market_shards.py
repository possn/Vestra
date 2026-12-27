"""Build compact market startup payloads plus full dossier shards.

stocks.json remains the validated source/fallback. The startup index contains only
fields required before a dossier opens. Scanner strategy results are emitted to a
separate lazy payload because they are needed only when the Scanner tool opens.
Full evidence/history remains in dossier shards.
"""
from __future__ import annotations

import json
import math
import os
import re
import zlib
from collections import defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "data", "stocks.json")
INDEX = os.path.join(ROOT, "data", "stocks-index.json")
COLUMNAR_INDEX = os.path.join(ROOT, "data", "stocks-startup.json")
SCANNER_INDEX = os.path.join(ROOT, "data", "stocks-scanner.json")
SHARD_DIR = os.path.join(ROOT, "data", "dossiers")
MANIFEST = os.path.join(ROOT, "data", "dossiers-manifest.json")
PORTFOLIO_SECTORS = os.path.join(ROOT, "data", "portfolio-sectors.json")
FUND_AUM_HISTORY = os.path.join(ROOT, "data", "fund-aum-history.json")
SCORE_HISTORY = os.path.join(ROOT, "data", "score-history.json")
SCORE_HISTORY_MAX_QUARTERS = 8
FUND_FLOW_HISTORY_DAYS = 120
FUND_FLOW_MIN_DAYS = 5
FUND_FLOW_MAX_DAYS = 14

# Startup performance budgets. The browser now prefers COLUMNAR_INDEX and falls
# back to INDEX/SRC only when the compact payload is unavailable or invalid.
# Keep both representations bounded: INDEX protects compatibility/fallback cost;
# COLUMNAR_INDEX protects the normal iPhone/PWA startup path. The browser normally
# uses COLUMNAR_INDEX, so a small legacy INDEX overage must not freeze all market
# publication. Keep 7.5 MB as an advisory target and 9 MB as the small-universe
# hard floor. Above that, bound legacy bytes per listed asset and absolutely;
# the independent compact startup budget and relative ratio remain blocking.
# The first canonical production snapshot measured 1,958,111 bytes vs a
# 6,595,930-byte index (29.7%).
MAX_INDEX_BYTES = 7_500_000
MAX_INDEX_HARD_BYTES = 12_000_000
LEGACY_INDEX_BASE_HARD_BYTES = 9_000_000
LEGACY_INDEX_MAX_BYTES_PER_ROW = 2_500
MAX_INDEX_RATIO = 0.15
MAX_COLUMNAR_BYTES = 2_250_000
MAX_COLUMNAR_INDEX_RATIO = 0.35
# Regression floor for the field_rows_v1 columnar codec. Observed savings on the
# current universe are ~0.70; 0.5 leaves headroom before the codec would need
# revisiting (e.g. universe shrinks, or more per-row fields become dense).
MIN_COLUMNAR_SAVING_RATIO = 0.5

# Full dossier payloads used to be grouped only by the first ticker character.
# A/C/M-class shards can reach several MB and JSON.parse then competes with the
# open dossier on Safari/iPhone. Keep the human-readable prefix but distribute
# each prefix across a small deterministic set of buckets. The manifest remains
# authoritative, so the browser loader needs no routing change.
SHARD_BUCKETS = 4

# Explicit pre-dossier contract. Anything not listed here belongs to a lazy
# payload or dossier shard. Keeping this list explicit prevents new enrichment
# scalars from silently bloating startup again.
INDEX_KEYS = {
    # identity / search / filters
    "ticker", "name", "sector", "industry", "region", "country", "currency",
    "quote_type", "market_cap", "current_price", "zombie",
    "zombie_risk_state", "zombie_risk_years",
    # main score / evidence confidence
    "score", "score_raw", "data_confidence", "data_coverage_pct", "confidence_score",
    "score_reliability", "risk_gate",
    "score_model",
    # dimensions used by list/portfolio ranking
    "quality_pct", "growth_pct", "balance_pct", "cashflow_pct", "value_pct",
    "execution_pct", "earnings_quality_pct", "capital_allocation_pct",
    "stability_pct", "profitability_pct", "leverage_pct",
    # compact valuation / portfolio fit
    "trailing_pe", "forward_pe", "price_to_book", "enterprise_to_ebitda",
    "forward_pe_vs_sector_pct", "trailing_pe_vs_sector_pct", "ev_ebitda_vs_sector_pct",
    "dividend_yield", "revenue_growth", "valuation_signal", "valuation_confidence",
    "fair_value_upside_pct", "margin_of_safety_pct",
    # thesis / change signals used by lists and watch snapshots
    "thesis_type", "thesis_confidence", "thesis_direction",
    "thesis_direction_label", "thesis_score_delta_7d",
    "estimate_signal", "estimate_momentum_score", "estimate_revision_score",
    # analyst / events used before dossier hydration
    "analyst_eps_revisions_up_30d", "analyst_eps_revisions_down_30d",
    "analyst_price_target_upside_pct", "analyst_next_earnings_date",
    "catalyst_next_date",
    # insiders / smart-money summaries
    "insider_status", "insider_buy_count_30d", "insider_sell_count_30d",
    "insider_buy_value_30d", "insider_sell_value_30d", "insider_net_value_30d",
    # opportunity summaries used outside the Scanner tool
    "scanner_best", "scanner_best_score", "qarp_score",
    "opportunity_score", "opportunity_score_raw", "opportunity_label",
    "opportunity_upside_support", 
    "opportunity_revision_evidence", 
     
    
    "opportunity_valuation_evidence", 
    
    "opportunity_eligible", "opportunity_featured", "opportunity_signal_count", "opportunity_structural_signal_count",
    "opportunity_timing_score", "opportunity_timing_label", "opportunity_overextended",
    "opportunity_rotation_theme", "opportunity_rotation_signal",
      
    
    "opportunity_market_regime", 
     
     
    "opportunity_event_risk", 
     
    "opportunity_return_5d_pct", "opportunity_return_20d_pct", "opportunity_return_60d_pct",
    "opportunity_drawdown_from_high_pct",
    # low-52 / recovery / sector-relative summaries
    "low52_status", "low52_label", "low52_score", "low52_resilience_score",
    "low52_deterioration_penalty", "low52_above_low_pct",
    "low52_price_low", "low52_price_high",
    "low52_price_basis", "low52_observed_close_sessions", "low52_observed_last_session",
    # Diagnosis status and peer-drawdown prose are read only after the lazy
    # dossier supplies drawdown_diagnosis. Keep list-level driver labels.
    "drawdown_primary_label",
    "drawdown_driver_trend", "sector_relative_peer_count", "return_1y_pct",
    "sector_relative_return_1y_pct",
    "recovery_status", "recovery_label", "recovery_score", "recovery_price_score",
    "recovery_fundamental_score", "recovery_return_20d_pct", "recovery_return_60d_pct",
    "recovery_return_4w_pct", "recovery_return_12w_pct", "recovery_price_basis",
    # structural overlays used by ranking/portfolio UI
    "capital_allocation_intelligence_score",
    "moat_score", "sector_native_score",
    "value_trap_risk_score",
    # fund list
    "expense_ratio", "fund_total_assets", "fund_region", "fund_theme", "fund_style", "fund_ucits",
}

# Human-readable evidence belongs to the hydrated dossier, not the startup
# universe. Keeping this explicit makes the payload boundary testable and avoids
# reintroducing repeated strings for every asset during future enrichments.
DETAIL_ONLY_LIST_KEYS = {
    "data_sources", "opportunity_reasons", "opportunity_cautions",
    "scanner_reasons", "scanner_cautions", "thesis_reasons", "thesis_cautions",
}
DETAIL_ONLY_SCALAR_KEYS = {
    "thesis_slug", "thesis_summary",
    # Persist in the full dossier; no startup, scanner or portfolio consumer.
    "qarp_label", "sector_relative_drawdown_tone", "capital_allocation_intelligence_label",
    "moat_label", "sector_native_label", "value_trap_label",
    # Detailed diagnostics have no startup/legacy scanner consumers. Retain
    # their exact values in the source and hydrated dossier, not both indices.
    "confidence_label", "metric_confidence", "catalyst_risk_count",
    "catalyst_positive_count", "low52_drawdown_from_high_pct",
    "low52_range_position_pct",
    "drawdown_primary_driver", "sector_median_return_1y_pct",
    "recovery_observed_last_session",
}


def shard_for(ticker: str) -> str:
    raw = (ticker or "_").strip().upper() or "_"
    c = raw[:1]
    prefix = c if re.match(r"[A-Z0-9]", c) else "_"
    bucket = zlib.crc32(raw.encode("utf-8")) % SHARD_BUCKETS
    return f"{prefix}{bucket}"


def _finite_positive(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def _finite_number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _finite_score(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0 or value > 100:
        return None
    return value


def score_quarter(day: str) -> str:
    day = str(day or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        return ""
    try:
        month = int(day[5:7])
    except ValueError:
        return ""
    if month < 1 or month > 12:
        return ""
    return f"{day[:4]}-Q{((month - 1) // 3) + 1}"


def load_score_history(path: str = SCORE_HISTORY) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def update_score_history(rows: list[dict], as_of: str, history: dict | None = None) -> dict:
    """Persist only real observed Vestra scores, one latest point per quarter."""
    history = history if isinstance(history, dict) else {}
    day = str(as_of or "")[:10]
    quarter = score_quarter(day)
    if not quarter:
        return history

    for row in rows:
        ticker = str(row.get("ticker") or "").strip().upper()
        score = _finite_score(row.get("score"))
        if not ticker or score is None:
            continue
        previous = history.get(ticker)
        points = previous if isinstance(previous, list) else []
        by_quarter = {}
        for point in points:
            if not isinstance(point, dict):
                continue
            label = str(point.get("quarter") or "").strip()
            old_score = _finite_score(point.get("score"))
            old_day = str(point.get("date") or "")[:10]
            if re.match(r"^\d{4}-Q[1-4]$", label) and old_score is not None:
                by_quarter[label] = {
                    "quarter": label,
                    "date": old_day,
                    "score": round(old_score, 2),
                }
        by_quarter[quarter] = {
            "quarter": quarter,
            "date": day,
            "score": round(score, 2),
        }
        history[ticker] = [by_quarter[key] for key in sorted(by_quarter)[-SCORE_HISTORY_MAX_QUARTERS:]]
    return history


def compact_period_return(row: dict, periods: int):
    """Return a cheap price return for startup rotation without shipping history."""
    hist = row.get("price_history_1y") or []
    closes = []
    for item in hist:
        try:
            value = float(item.get("close") if isinstance(item, dict) else item)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            closes.append(value)
    if len(closes) <= periods:
        return None
    return round((closes[-1] / closes[-periods - 1] - 1.0) * 100.0, 4)



def load_fund_aum_history(path: str = FUND_AUM_HISTORY) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def update_fund_aum_history(rows: list[dict], as_of: str, history: dict | None = None) -> dict:
    history = history if isinstance(history, dict) else {}
    day = str(as_of or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        return history
    for row in rows:
        if str(row.get("quote_type") or "").upper() not in {"ETF", "MUTUALFUND", "FUND"}:
            continue
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        if str(row.get("pipeline_status") or "").strip() in {"catalog_carried_forward", "catalog_only"}:
            # A carried row can inherit old AUM while receiving a new price. If
            # an earlier builder run already persisted that synthetic pair for
            # today, remove it unless it was explicitly tagged as a fresh AUM
            # observation. This repairs same-day contamination fail-closed.
            series = history.get(ticker)
            point = series.get(day) if isinstance(series, dict) else None
            if isinstance(point, dict) and point.get("aum_observed") is not True:
                series.pop(day, None)
            continue
        assets = _finite_positive(row.get("fund_total_assets"))
        price = _finite_positive(row.get("current_price"))
        if assets is None or price is None:
            continue
        series = history.setdefault(ticker, {})
        series[day] = {"assets": round(assets, 2), "price": round(price, 6), "aum_observed": True}
        for old_day in sorted(series)[:-FUND_FLOW_HISTORY_DAYS]:
            del series[old_day]
    return history


def fund_weekly_return(row: dict):
    """Return a true ~1-week price move regardless of history granularity."""
    hist = row.get("price_history_1y") or []
    points = []
    for item in hist:
        if not isinstance(item, dict):
            continue
        close = _finite_positive(item.get("close"))
        day = str(item.get("date") or "")[:10]
        if close is None or not day:
            continue
        try:
            date = __import__("datetime").date.fromisoformat(day)
        except ValueError:
            continue
        points.append((date, close))
    if len(points) < 2:
        return None
    points.sort(key=lambda x: x[0])
    current_date, current_close = points[-1]
    candidates = []
    for prior_date, prior_close in points[:-1]:
        gap = (current_date - prior_date).days
        if FUND_FLOW_MIN_DAYS <= gap <= FUND_FLOW_MAX_DAYS:
            candidates.append((abs(gap - 7), -gap, prior_date, prior_close))
    if not candidates:
        return None
    _, _, _, previous_close = sorted(candidates)[0]
    return round((current_close / previous_close - 1.0) * 100.0, 3)


def fund_flow_metrics(row: dict, history: dict, as_of: str) -> dict:
    result = {}
    week_return = fund_weekly_return(row)
    if week_return is not None:
        result["fund_return_1w_pct"] = week_return
    ticker = str(row.get("ticker") or "").strip().upper()
    day = str(as_of or "")[:10]
    series = history.get(ticker) if isinstance(history, dict) else None
    if not ticker or not day or not isinstance(series, dict) or day not in series:
        return result
    current_point = series.get(day)
    if not isinstance(current_point, dict) or current_point.get("aum_observed") is not True:
        return result
    try:
        current_date = __import__("datetime").date.fromisoformat(day)
    except ValueError:
        return result
    candidates = []
    for prior_day, point in series.items():
        if prior_day == day or not isinstance(point, dict):
            continue
        if point.get("aum_observed") is not True:
            continue
        try:
            prior_date = __import__("datetime").date.fromisoformat(prior_day)
        except ValueError:
            continue
        gap = (current_date - prior_date).days
        if FUND_FLOW_MIN_DAYS <= gap <= FUND_FLOW_MAX_DAYS:
            candidates.append((abs(gap - 7), -gap, prior_day, point))
    if not candidates:
        return result
    _, neg_gap, prior_day, previous = sorted(candidates)[0]
    current = series.get(day) or {}
    current_assets = _finite_positive(current.get("assets"))
    prior_assets = _finite_positive(previous.get("assets"))
    current_price = _finite_positive(current.get("price"))
    prior_price = _finite_positive(previous.get("price"))
    if None in {current_assets, prior_assets, current_price, prior_price}:
        return result
    price_ratio = current_price / prior_price
    expected_assets_without_flow = prior_assets * price_ratio
    flow_usd = current_assets - expected_assets_without_flow
    flow_pct = flow_usd / expected_assets_without_flow * 100.0 if expected_assets_without_flow > 0 else None
    if flow_pct is None or not math.isfinite(flow_pct):
        return result
    result.update({
        "fund_flow_1w_pct": round(flow_pct, 3),
        "fund_flow_1w_usd": round(flow_usd, 2),
        "fund_flow_observation_days": -neg_gap,
        "fund_flow_reference_date": prior_day,
    })
    return result


def index_row(row: dict, fund_history: dict | None = None, as_of: str = "") -> dict:
    out = {k: row.get(k) for k in INDEX_KEYS if k in row}
    ticker = str(row.get("ticker") or "").upper()
    out["ticker"] = ticker
    out["dossier_shard"] = shard_for(ticker)
    # One short, source-derived explanation of the company at list level.
    # Full prose stays in lazy dossier shards; do not generate sector templates
    # or copy multi-paragraph company profiles into the iPhone startup.
    if str(row.get("quote_type") or "").upper() not in {"ETF", "MUTUALFUND", "FUND", "CRYPTO"}:
        def source_explains_business(candidate: str) -> bool:
            candidate = " ".join(candidate.split())
            name = str(row.get("name") or "").strip()
            if len(candidate) < 22:
                return False
            if name:
                # Provider sometimes repeats the corporate name in the
                # "description" field. That is not business activity evidence.
                normalized = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
                description_key = normalized(candidate)
                company_key = normalized(name)
                if company_key and (description_key == company_key or (
                    description_key.startswith(company_key)
                    and len(description_key) - len(company_key) <= 15
                )):
                    return False
            return True

        source = next((str(row.get(key)).strip() for key in (
            "long_business_summary", "business_summary", "longBusinessSummary",
            "business_description", "description"
        ) if isinstance(row.get(key), str) and source_explains_business(row[key])), "")
        if source:
            sentence = " ".join(source.split())
            if len(sentence) > 105:
                snippet = sentence[:102].rsplit(" ", 1)[0].strip()
                sentence = (snippet or sentence[:102]).rstrip(" ,;:.") + "…"
            out["business_summary"] = sentence
    if str(row.get("quote_type") or "").upper() not in {"ETF", "MUTUALFUND", "FUND", "CRYPTO"}:
        r5 = _finite_number(row.get("market_return_5d_pct"))
        r20 = _finite_number(row.get("market_return_20d_pct"))
        if r5 is not None:
            out["market_return_5d_pct"] = round(r5, 4)
        if r20 is not None:
            out["market_return_20d_pct"] = round(r20, 4)
        # Opportunity lenses run against the compact index, not hydrated dossiers.
        # Preserve the actual provider observation date; never substitute the
        # index build date for an absent return timestamp.
        from datetime import date
        asof = row.get("market_return_asof_date")
        try:
            valid_asof = isinstance(asof, str) and date.fromisoformat(asof).isoformat() == asof
        except ValueError:
            valid_asof = False
        if valid_asof:
            out["market_return_asof_date"] = asof
            raw60 = row.get("market_return_60d_pct")
            r60 = _finite_number(raw60) if not isinstance(raw60, bool) else None
            if r60 is not None and r60 > -100:
                out["market_return_60d_pct"] = round(r60, 4)
            # Avoid turning boolean returns into valid dated momentum.
            for key in ("market_return_5d_pct", "market_return_20d_pct"):
                if isinstance(row.get(key), bool) or (key in out and out[key] <= -100):
                    out.pop(key, None)


    # Funds need concentration before dossier hydration, but the complete holdings
    # list remains in the lazy dossier. Keep only the top-10 aggregate in startup.
    holdings = row.get("top_holdings")
    if isinstance(holdings, list) and holdings:
        weights = []
        for holding in holdings[:10]:
            if not isinstance(holding, dict):
                continue
            raw = next((holding.get(k) for k in ("holdingPercent", "weight", "pct", "percentage") if holding.get(k) is not None), None)
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value) or value < 0:
                continue
            weights.append(value * 100 if abs(value) <= 1 else value)
        if weights:
            out["fund_top10_weight_pct"] = round(sum(weights), 6)

    # Preserve explicit provider extrema, never synthesize them from closes.
    provider_low = _finite_number(row.get("fifty_two_week_low"))
    provider_high = _finite_number(row.get("fifty_two_week_high"))
    if (not isinstance(row.get("fifty_two_week_low"), bool)
            and not isinstance(row.get("fifty_two_week_high"), bool)
            and provider_low is not None and provider_high is not None
            and 0 < provider_low <= provider_high):
        out["fifty_two_week_low"] = provider_low
        out["fifty_two_week_high"] = provider_high
    # Canonical low52 extrema are emitted only by the validated overlay.
    # Do not manufacture annual lows from partial/corrupt histories.
    if not row.get("low52_price_basis"):
        out.pop("low52_price_low", None)
        out.pop("low52_price_high", None)
    if str(row.get("quote_type") or "").upper() in {"ETF", "MUTUALFUND", "FUND"}:
        out.update(fund_flow_metrics(row, fund_history or {}, as_of))
    return out


def _compact_startup_value(value):
    """Bound float wire precision in startup only; full dossiers stay lossless.

    Eleven significant decimal digits preserve relative numeric precision
    better than 1e-10 for finite floats while saving recurring wire tails in
    the full startup universe. This is transport-only: the full validated
    market source and dossiers retain the original unrounded values.
    Integer identities, booleans, None and textual evidence stay untouched.
    The 2.25 MB iPhone startup budget remains a hard publication gate.
    """
    if isinstance(value, float) and math.isfinite(value):
        return float(format(value, ".11g"))
    if isinstance(value, list):
        return [_compact_startup_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _compact_startup_value(item) for key, item in value.items()}
    return value


def sparse_legacy_index(index_payload: dict) -> dict:
    """Omit only top-level null row fields in the legacy fallback.
    Keep the original projection for columnar startup, and all source/dossier
    data intact. False, zero, empty values and nested evidence are not elided.
    """
    return {**index_payload, "stocks": [
        {key: value for key, value in row.items() if value is not None}
        for row in index_payload["stocks"]
    ]}


def pack_index_payload(index_payload: dict) -> dict:
    """Compact columnar wire format; dictionary-code repeated categorical strings.

    Preserve every row value (including explicit nulls) and all original source
    precision already determined by _compact_startup_value. Dictionaries are
    scoped to a column so numeric financial values are never confused with codes.
    The full dossier and source remain untouched.
    """
    rows = index_payload.get("stocks") or []
    frequency: dict[str, int] = defaultdict(int)
    for row in rows:
        if not isinstance(row, dict):
            continue
        for key in row:
            frequency[key] += 1

    fields = sorted(frequency, key=lambda key: (-frequency[key], key))
    packed_rows = []
    for row in rows:
        values = [_compact_startup_value(row.get(field)) if field in row else None for field in fields]
        while values and values[-1] is None:
            values.pop()
        packed_rows.append(values)

    # Only use a categorical dictionary if its real serialized savings more
    # than pay for the dictionary itself. Most identifier/name fields remain
    # plain strings; common risk/sector/status labels typically save far more.
    dictionaries = {}
    for idx, field in enumerate(fields):
        present = [r[idx] for r in packed_rows if idx < len(r) and r[idx] is not None]
        if len(present) < 12 or any(not isinstance(value, str) for value in present):
            continue
        counts = defaultdict(int)
        for value in present:
            counts[value] += 1
        options = sorted(counts, key=lambda x: (-counts[x], x))
        positions = {value: i for i, value in enumerate(options)}
        original_bytes = sum(len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                             for value in present)
        coded_bytes = sum(len(str(positions[value])) for value in present)
        dictionary_bytes = len(json.dumps({str(idx): options}, ensure_ascii=False,
                                          separators=(",", ":")).encode("utf-8"))
        if original_bytes - coded_bytes - dictionary_bytes <= 256:
            continue
        dictionaries[str(idx)] = options
        for row in packed_rows:
            if idx < len(row) and isinstance(row[idx], str):
                row[idx] = positions[row[idx]]

    meta = {k: v for k, v in index_payload.items() if k != "stocks"}
    if dictionaries:
        return {**meta, "layout": "field_rows_v2", "fields": fields,
                "string_dictionaries": dictionaries, "rows": packed_rows}
    return {**meta, "layout": "field_rows_v1", "fields": fields, "rows": packed_rows}


def pack_null_mask_payload(packed: dict) -> dict:
    """Lossless v3 wire codec for null-heavy v1/v2 row arrays.

    Set bits correspond to non-null values in field order. The highest set bit
    is the original trimmed row length, so every interior null and omission
    is reconstructed exactly. Preserve the existing categorical dictionaries.
    Only select the new layout when its real UTF-8 bytes are smaller.
    """
    if packed.get("layout") not in ("field_rows_v1", "field_rows_v2"):
        return packed
    fields=packed.get("fields") or [];rows=packed.get("rows") or []
    encoded=[]
    for row in rows:
        if not isinstance(row,list) or len(row)>len(fields) or (row and row[-1] is None):return packed
        bits=bytearray((len(row)+7)//8);values=[]
        for idx,value in enumerate(row):
            if value is not None:
                bits[idx//8]|=1<<(idx%8);values.append(value)
        encoded.append([bits.hex(),*values])
    candidate={**packed,"layout":"field_rows_v3","rows":encoded,
               "string_dictionaries":packed.get("string_dictionaries",{})}
    size=lambda obj:len(json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode("utf-8"))
    return candidate if size(packed)-size(candidate)>256 else packed


def _unmask_startup_row(row,field_count):
    if (not isinstance(row,list) or not row or not isinstance(row[0],str)
            or len(row[0])>2*((field_count+7)//8) or re.fullmatch(r"(?:[a-f0-9]{2})*",row[0]) is None):
        raise ValueError("invalid startup null mask")
    bits=bytes.fromhex(row[0]);positions=[idx for idx in range(len(bits)*8) if bits[idx//8] & (1<<(idx%8))]
    if (bits and not bits[-1]) or (positions and positions[-1]>=field_count) or len(positions)!=len(row)-1 or any(v is None for v in row[1:]):
        raise ValueError("invalid startup null-mask values")
    values=[None]*(positions[-1]+1 if positions else 0)
    for idx,value in zip(positions,row[1:]):values[idx]=value
    return values


def unpack_index_payload(packed: dict) -> dict:
    """Reference decoder for v1–v3; browser mirrors this contract."""
    layout = packed.get("layout")
    if layout not in {"field_rows_v1", "field_rows_v2", "field_rows_v3"}:
        return packed
    fields = packed.get("fields") or []
    rows = packed.get("rows") or []
    dictionaries = packed.get("string_dictionaries", {}) if layout in ("field_rows_v2","field_rows_v3") else {}
    if not isinstance(dictionaries, dict):
        raise ValueError("invalid categorical string dictionaries")
    stocks = []
    for values in rows:
        if layout=="field_rows_v3":values=_unmask_startup_row(values,len(fields))
        if not isinstance(values, list):
            continue
        out = {}
        for idx, field in enumerate(fields[:len(values)]):
            value = values[idx]
            options = dictionaries.get(str(idx))
            if options is not None and value is not None:
                if (not isinstance(options, list) or isinstance(value, bool)
                        or not isinstance(value, int) or value < 0 or value >= len(options)
                        or not isinstance(options[value], str)):
                    raise ValueError("invalid categorical code in market startup")
                value = options[value]
            out[field] = value
        stocks.append(out)
    meta = {k: v for k, v in packed.items()
            if k not in {"layout", "fields", "rows", "string_dictionaries"}}
    return {**meta, "stocks": stocks}


def scanner_results(row: dict) -> dict | None:
    value = row.get("scanner_results")
    return value if isinstance(value, dict) and value else None


def portfolio_sector_row(row: dict) -> dict | None:
    """Return only the identity fields needed by the portfolio sector card."""
    sector = str(row.get("sector") or "").strip()
    if not sector:
        return None
    result = {"sector": sector}
    industry = str(row.get("industry") or "").strip()
    quote_type = str(row.get("quote_type") or "").strip()
    if industry:
        result["industry"] = industry
    if quote_type:
        result["quote_type"] = quote_type
    return result

def load_portfolio_sector_fallback(path: str = PORTFOLIO_SECTORS) -> dict[str, dict]:
    """Load the previous published sector identities for transient enrichment gaps."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    tickers = payload.get("tickers") if isinstance(payload, dict) else None
    if not isinstance(tickers, dict):
        return {}
    result = {}
    for ticker, row in tickers.items():
        if not isinstance(row, dict) or not str(row.get("sector") or "").strip():
            continue
        result[str(ticker).strip().upper()] = row
    return result


def apply_market_identity_fallback(row: dict, fallback: dict | None) -> dict:
    """Preserve known sector/industry across transient metadata gaps only."""
    if not isinstance(fallback, dict):
        return row
    sector = str(row.get("sector") or "").strip()
    industry = str(row.get("industry") or "").strip()
    fallback_sector = str(fallback.get("sector") or "").strip()
    fallback_industry = str(fallback.get("industry") or "").strip()
    if (sector or not fallback_sector) and (industry or not fallback_industry):
        return row
    enriched = dict(row)
    if not sector and fallback_sector:
        enriched["sector"] = fallback_sector
    if not industry and fallback_industry:
        enriched["industry"] = fallback_industry
    return enriched



def choose_duplicate_ticker_row(previous: dict, incoming: dict) -> dict:
    """An untyped enrichment must not erase an explicit security identity."""
    old_type = str(previous.get("quote_type") or "").strip().upper()
    new_type = str(incoming.get("quote_type") or "").strip().upper()
    return previous if old_type and not new_type else incoming


def legacy_index_hard_budget(row_count: int) -> int:
    """Bound fallback growth without capping the number of researched listings."""
    return min(MAX_INDEX_HARD_BYTES, max(
        LEGACY_INDEX_BASE_HARD_BYTES, row_count * LEGACY_INDEX_MAX_BYTES_PER_ROW
    ))


def main() -> None:
    with open(SRC, "r", encoding="utf-8") as f:
        payload = json.load(f)
    source_rows = payload.get("stocks") or []
    generated_at = payload.get("generated_at")
    schema_version = payload.get("schema_version")

    # One canonical row per ticker. Fresher enrichment wins except when an
    # unresolved later record would erase a known ETF/equity identity.
    rows_by_ticker: dict[str, dict] = {}
    duplicate_count = 0
    for row in source_rows:
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        if ticker in rows_by_ticker:
            duplicate_count += 1
            row = choose_duplicate_ticker_row(rows_by_ticker[ticker], row)
        rows_by_ticker[ticker] = row
    rows = list(rows_by_ticker.items())
    fund_history = update_fund_aum_history(
        [row for _, row in rows],
        str(generated_at or "")[:10],
        load_fund_aum_history(),
    )
    score_history = update_score_history(
        [row for _, row in rows],
        str(generated_at or "")[:10],
        load_score_history(),
    )

    shards: dict[str, dict[str, dict]] = defaultdict(dict)
    index_rows = []
    scanner_tickers = {}
    previous_portfolio_sectors = load_portfolio_sector_fallback()
    portfolio_sectors = {}
    manifest = {}
    for ticker, row in rows:
        row = apply_market_identity_fallback(row, previous_portfolio_sectors.get(ticker))
        row = dict(row)
        observed_scores = score_history.get(ticker)
        if isinstance(observed_scores, list) and observed_scores:
            row["score_history_quarterly"] = observed_scores
        key = shard_for(ticker)
        shards[key][ticker] = row
        manifest[ticker] = key
        index_rows.append(index_row(row, fund_history, str(generated_at or "")[:10]))
        results = scanner_results(row)
        if results:
            scanner_tickers[ticker] = results
        sector_row = portfolio_sector_row(row)
        if sector_row:
            portfolio_sectors[ticker] = sector_row
        elif ticker in previous_portfolio_sectors:
            # Keep a known identity only when the ticker is still present in the
            # current canonical universe. This protects the portfolio UI from
            # transient Yahoo/SEC enrichment gaps without reviving removed assets.
            portfolio_sectors[ticker] = previous_portfolio_sectors[ticker]

    os.makedirs(SHARD_DIR, exist_ok=True)
    for name in os.listdir(SHARD_DIR):
        if name.endswith(".json"):
            os.remove(os.path.join(SHARD_DIR, name))

    # Compact diagnostics from the canonical full rows, not reconstructed
    # from the stripped startup index. Preserve the first actual exclusion.
    low52_audit = {"equity_rows":0,"status_counts":{},"insufficient_first_reason_counts":{}}
    for _, row in rows:
        if str(row.get("quote_type") or "").upper() != "EQUITY":
            continue
        low52_audit["equity_rows"] += 1
        status = row.get("low52_status") or "unknown"
        counts = low52_audit["status_counts"]
        counts[status] = counts.get(status,0)+1
        if status == "insufficient":
            reasons = row.get("low52_reasons")
            reason = reasons[0] if isinstance(reasons,list) and reasons and isinstance(reasons[0],str) else "unknown"
            counts = low52_audit["insufficient_first_reason_counts"]
            counts[reason] = counts.get(reason,0)+1

    index_payload = {
        "schema_version": schema_version,
        "generated_at": generated_at,
        "data_quality": {**(payload.get("data_quality") or {}), "low52_evidence_audit": low52_audit},
        "universe_counts": payload.get("universe_counts", {}),
        "category_benchmarks": payload.get("category_benchmarks", {}),
        "stocks": index_rows,
    }
    with open(INDEX, "w", encoding="utf-8") as f:
        json.dump(sparse_legacy_index(index_payload), f, ensure_ascii=False, separators=(",", ":"))

    with open(FUND_AUM_HISTORY, "w", encoding="utf-8") as f:
        json.dump(fund_history, f, ensure_ascii=False, separators=(",", ":"))

    with open(SCORE_HISTORY, "w", encoding="utf-8") as f:
        json.dump(score_history, f, ensure_ascii=False, separators=(",", ":"))

    # Production startup representation. market-static-universe.js prefers this
    # field/rows payload and falls back to INDEX then SRC if it is unavailable or
    # invalid, so the compact file is now the normal transfer path on iPhone/PWA.
    packed_payload = pack_null_mask_payload(pack_index_payload(index_payload))
    with open(COLUMNAR_INDEX, "w", encoding="utf-8") as f:
        json.dump(packed_payload, f, ensure_ascii=False, separators=(",", ":"))

    # Keyed object avoids repeating the ticker field inside every scanner row and
    # can be merged into the already-loaded startup universe in O(n).
    with open(SCANNER_INDEX, "w", encoding="utf-8") as f:
        json.dump({
            "schema_version": schema_version,
            "generated_at": generated_at,
            "ticker_count": len(scanner_tickers),
            "tickers": scanner_tickers,
        }, f, ensure_ascii=False, separators=(",", ":"))

    # Small on-demand identity map for the Carteira sector view. Loading the
    # full Market startup universe here would make a portfolio-only action pay
    # the 2 MB Market bootstrap cost.
    with open(PORTFOLIO_SECTORS, "w", encoding="utf-8") as f:
        json.dump({
            "schema_version": schema_version,
            "generated_at": generated_at,
            "ticker_count": len(portfolio_sectors),
            "tickers": portfolio_sectors,
        }, f, ensure_ascii=False, separators=(",", ":"))

    shard_sizes = {}
    for key, values in sorted(shards.items()):
        path = os.path.join(SHARD_DIR, f"{key}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"schema_version": schema_version, "generated_at": generated_at, "shard": key, "stocks": values}, f, ensure_ascii=False, separators=(",", ":"))
        shard_sizes[key] = os.path.getsize(path)

    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump({
            "schema_version": schema_version,
            "generated_at": generated_at,
            "ticker_count": len(manifest),
            "duplicate_rows_dropped": duplicate_count,
            "shard_buckets_per_prefix": SHARD_BUCKETS,
            "tickers": manifest,
        }, f, ensure_ascii=False, separators=(",", ":"))

    src_size = os.path.getsize(SRC)
    idx_size = os.path.getsize(INDEX)
    columnar_size = os.path.getsize(COLUMNAR_INDEX)
    scanner_size = os.path.getsize(SCANNER_INDEX)
    ratio = (idx_size / src_size) if src_size else 0
    columnar_index_ratio = (columnar_size / idx_size) if idx_size else 0
    saving_ratio = 1 - columnar_index_ratio if idx_size else 0
    max_shard_name, max_shard_size = max(shard_sizes.items(), key=lambda item: item[1], default=("", 0))
    print(
        f"market shards: {len(index_rows)} unique rows, {len(shards)} shards; "
        f"dropped {duplicate_count} duplicate rows; "
        f"largest shard {max_shard_name or 'n/a'} {max_shard_size/1_000_000:.2f} MB; "
        f"index {idx_size/1_000_000:.2f} MB ({ratio:.1%} of source); "
        f"columnar {columnar_size/1_000_000:.2f} MB ({saving_ratio:.1%} smaller); "
        f"lazy scanner {scanner_size/1_000_000:.2f} MB vs source {src_size/1_000_000:.2f} MB"
    )
    if len(index_rows) != len(manifest):
        raise RuntimeError("Market shard manifest/index cardinality mismatch")
    if len(scanner_tickers) > len(index_rows):
        raise RuntimeError("Scanner payload cardinality exceeds market index")
    legacy_budget = legacy_index_hard_budget(len(index_rows))
    if idx_size > legacy_budget:
        raise RuntimeError(
            f"Market startup index exceeds hard absolute budget: {idx_size} > {legacy_budget} bytes for {len(index_rows)} rows"
        )
    if idx_size > MAX_INDEX_BYTES:
        print(
            f"WARNING: legacy market index exceeds advisory budget: "
            f"{idx_size} > {MAX_INDEX_BYTES} bytes; compact startup remains authoritative"
        )
    if src_size > 0 and ratio > MAX_INDEX_RATIO:
        raise RuntimeError(
            f"Market startup index exceeds relative budget: {ratio:.1%} > {MAX_INDEX_RATIO:.1%}"
        )
    if columnar_size > MAX_COLUMNAR_BYTES:
        raise RuntimeError(
            f"Columnar startup payload exceeds absolute budget: {columnar_size} > {MAX_COLUMNAR_BYTES} bytes"
        )
    if idx_size > 0 and columnar_index_ratio > MAX_COLUMNAR_INDEX_RATIO:
        raise RuntimeError(
            f"Columnar startup payload exceeds index-relative budget: "
            f"{columnar_index_ratio:.1%} > {MAX_COLUMNAR_INDEX_RATIO:.1%}"
        )


if __name__ == "__main__":
    main()
