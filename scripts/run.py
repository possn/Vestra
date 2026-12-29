"""
run.py — pipeline entry point. Executed daily by GitHub Actions.

US screener -> intl index scrapes -> yfinance fundamentals -> scoring ->
SEC EDGAR insider activity (US only) -> data/stocks.json (committed to repo).

The PWA is a pure static consumer of data/stocks.json — it never calls
any external API directly, which is what keeps the whole thing free and
avoids CORS/rate-limit problems in the browser.
"""
from __future__ import annotations

import dataclasses
import datetime
import io
import json
import logging
import math
import os
import sys
import traceback
import time
from concurrent.futures import ThreadPoolExecutor

from fundamentals import fetch_many
from sec_enrich import enrich as enrich_sec
from esef_enrich import enrich as enrich_esef
from capital_risk import enrich as enrich_capital_risk
from confidence import assess as assess_confidence
from valuation import assess as assess_valuation
from earnings_intelligence import assess as assess_earnings_intelligence
from catalysts import assess as assess_catalysts
from low52_intelligence import assess as assess_low52_intelligence
from peer_drawdown import assess_universe as assess_peer_drawdown
from recovery_confirmation import assess_universe as assess_recovery_confirmation
from drawdown_diagnosis import assess as assess_drawdown_diagnosis
from scanner import assess as assess_scanner
from sector_relative_context import evidence as sector_relative_evidence
from audit_sector_relative_coverage import report as sector_coverage_report
from analyst import fetch_many as fetch_analyst_many
import history as history_mod
import valuation_history as valuation_history_mod
from insiders import annotate as annotate_insiders, insider_from_cache, _load_ticker_cik_map as _load_insider_cik_map
from insider_prices import fetch_many as fetch_insider_prices, fetch_daily_returns
from congress import fetch_congress_for_universe
from metals import build_metals_payload
from metals_brief import build_metals_brief
import metals_history as metals_history_mod
from fx import build_fx_payload
from fx_history import build_fx_history_payload
from news import fetch_news_for_universe
from score_contract import score_universe
from asset_types import is_equity_candidate
from thesis import classify as classify_thesis, evolve as evolve_thesis
import thesis_history as thesis_history_mod
from universe import build_universe, ETF_UNIVERSE, STOCK_DISCOVERY_CATALOG, region_for_equity
import smallcap_identity_ledger as smallcap_ledger
# v1.1 (auditoria): estes 6 módulos já existiam no repositório mas não eram
# chamados por ninguém — construídos, nunca ligados. gap_retrieval e
# quarterly_gap_retrieval dizem no seu próprio docstring quando devem correr
# (depois do enrich_esef; um depois do outro); os 4 "assess" são overlays
# que não substituem o score principal, adicionam contexto.
from gap_retrieval import enrich as enrich_gap_retrieval
from quarterly_gap_retrieval import enrich as enrich_quarterly_gap_retrieval
from derived_fundamentals import enrich as enrich_derived_fundamentals
from capital_allocation_intelligence import assess as assess_capital_allocation
from moat import assess as assess_moat
from sector_native import assess as assess_sector_native
from value_trap import assess as assess_value_trap

OUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "stocks.json")
METALS_OUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "metals.json")
METALS_HISTORY_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "metals_history.json")
METALS_BRIEF_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "metals_brief.json")
FX_OUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "fx.json")
FX_HISTORY_OUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "fx_history.json")
HISTORY_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "history.json")
VALUATION_HISTORY_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "valuation_history.json")
THESIS_HISTORY_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "thesis_history.json")
NEWS_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "news.json")
ERROR_LOG_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "last_error.log")
PIPELINE_LOG_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "pipeline_log.txt")
LEARNED_SNAPSHOT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "learned_tickers.json")

# Every run's log is captured to a string AND committed to the repo as
# data/pipeline_log.txt, in addition to going to stdout for the Actions
# UI. This is the primary debugging channel: GitHub Actions log storage
# is a temporary blob that expires and isn't reachable from every
# environment, but a file in the repo is reachable from anywhere with
# read access to the repo (including the plain REST contents API).
_log_buffer = io.StringIO()
_handler_stream = logging.StreamHandler(_log_buffer)
_handler_console = logging.StreamHandler(sys.stdout)
_fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
_handler_stream.setFormatter(_fmt)
_handler_console.setFormatter(_fmt)
logging.basicConfig(level=logging.WARNING, handlers=[_handler_stream, _handler_console], force=True)
for _name in ("run", "universe", "fundamentals", "sec_enrich", "esef_enrich", "derived_fundamentals", "capital_risk", "confidence", "analyst", "insiders", "insider_prices", "congress", "score", "thesis", "metals", "fx", "fx_history", "history", "valuation_history", "thesis_history", "news"):
    logging.getLogger(_name).setLevel(logging.INFO)
log = logging.getLogger("run")


def _flush_pipeline_log():
    try:
        os.makedirs(os.path.dirname(PIPELINE_LOG_PATH), exist_ok=True)
        with open(PIPELINE_LOG_PATH, "w") as f:
            f.write(_log_buffer.getvalue())
    except Exception:
        pass  # never let log-writing itself break the run

# Reference expense-ratio benchmarks by broad category, used only for the
# fee-audit "vs. category average" comparison. Figures are illustrative
# industry averages (ballpark, low single digits of a percent) roughly in
# line with published ICI Fact Book asset-weighted averages for US funds —
# NOT ticker-specific and NOT re-verified against a live source at run
# time. Treat the fee audit as directional, not authoritative; a user who
# needs an exact figure should check the fund's own prospectus.
CATEGORY_BENCHMARKS = {
    "index_equity": 0.0005,   # broad passive index funds/ETFs, ~5 bps
    "active_equity": 0.0066,  # actively managed equity funds, ~66 bps
    "sector_thematic": 0.0045,  # thematic/sector ETFs
    "bond": 0.0035,
}


def _json_safe(obj):
    """Recursively replaces NaN/Infinity floats with None. Python's json
    module happily writes the literal tokens NaN/Infinity by default
    (allow_nan=True) — those are NOT valid JSON per the spec, and
    browsers' JSON.parse rejects the entire file when it hits one. This
    is a last-line-of-defense sweep so a single bad float anywhere in
    the pipeline can't silently corrupt the whole stocks.json for every
    user, the way it did before this function existed."""
    if isinstance(obj, float):
        return obj if (obj == obj and obj not in (float("inf"), float("-inf"))) else None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj


def _load_learned_tickers() -> list[str]:
    """Return centrally validated search discoveries in stable snapshot order.

    These names must be fetched before the much larger portfolio/universe pools:
    otherwise a late Yahoo throttle can make a newly learned company disappear
    between extra_tickers.json and the scored catalogue even though its identity
    was already validated by the production Worker.
    """
    try:
        with open(LEARNED_SNAPSHOT_PATH, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        rows = payload.get("rows", []) if isinstance(payload, dict) else []
        out=[]
        seen=set()
        for row in rows:
            ticker = str((row or {}).get("ticker") or "").strip().upper() if isinstance(row, dict) else ""
            if ticker and ticker not in seen:
                seen.add(ticker); out.append(ticker)
        return out
    except Exception as exc:
        log.warning("Could not load learned ticker snapshot: %s", exc)
        return []


def _select_nonpriority_refresh(tickers, previous_rows, budget, *, today=None, shadow_priority_slots=0):
    """Select a bounded daily refresh slice while prioritising uncached names.

    Portfolio/search-priority names are handled separately and always refresh.
    This selector is only for the broad non-priority universe. Names without a
    usable prior snapshot are refreshed first; the remaining cached universe is
    covered by a deterministic daily rotation so every name is revisited without
    hammering Yahoo with the full catalogue on every canonical rebuild.
    """
    tickers = list(dict.fromkeys(tickers))
    budget = max(0, int(budget))
    if budget <= 0 or len(tickers) <= budget:
        return tickers

    previous_rows = previous_rows or {}
    today = today or datetime.date.today()
    # A narrow, bounded research queue may request NEW fundamentals for an
    # otherwise suppressed price-led recovery. It must never reinstate a stale
    # opportunity label: the ordinary evidence gates still decide after fetch.
    shadow_slots = min(budget, max(0, int(shadow_priority_slots)))
    def observed_price_context(ticker):
        row=previous_rows.get(ticker) or {}
        if (row.get("pipeline_status")!="equity_carried_forward_rotating" or
                row.get("recovery_label")!="Dados fundamentais não atualizados"):
            return None
        try:
            last=datetime.date.fromisoformat(str(row["recovery_observed_last_session"])[:10])
            r4=float(row["recovery_return_4w_pct"])
            r12=float(row["recovery_return_12w_pct"])
            low_distance=float(row["low52_above_low_pct"])
        except (KeyError,TypeError,ValueError,OverflowError):
            return None
        if (not 0 <= (today-last).days <= 7 or
                not all(math.isfinite(v) for v in (r4,r12,low_distance)) or
                not (r4>0 and r12>0 and 0<=low_distance<=12)):
            return None
        return low_distance
    if shadow_slots:
        context=[(observed_price_context(t),t) for t in tickers]
        shadow=[t for distance,t in sorted((distance,t) for distance,t in context
                                          if distance is not None)[:shadow_slots]]
    else:
        shadow=[]
    missing = [
        t for t in tickers
        if t not in shadow and (t not in previous_rows
        or (previous_rows.get(t) or {}).get("pipeline_status") in {"metadata_only", "equity_catalog_only", "catalog_only"}
        )
    ]
    # Preserve new-name coverage and reserve only a bounded part of the
    # remaining cached rotation for observed near-low evidence gaps.
    missing_slots = budget - len(shadow)
    if len(missing) > missing_slots > 0:
        start = (today.toordinal() * missing_slots) % len(missing)
        missing = missing[start:] + missing[:start]
    selected = shadow + list(missing[:missing_slots])
    gap_slots = min(max(0, budget-len(selected)), budget//6) if shadow_slots else 0
    def gap_context(ticker):
        row = previous_rows.get(ticker) or {}
        if str(row.get("quote_type") or "").upper() != "EQUITY":
            return None
        try:
            last = datetime.date.fromisoformat(str(row["low52_observed_last_session"])[:10])
            distance = float(row["low52_above_low_pct"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        if not (0 <= (today-last).days <= 7 and math.isfinite(distance) and 0 <= distance <= 10):
            return None
        if str(row.get("capital_structure_risk") or "unknown").lower() != "unknown":
            return None
        # Rotate within the targeted sleeve, rather than repeatedly fetching
        # the same closest-to-low issuers.
        return ticker
    if gap_slots:
        used = set(selected)
        gaps = sorted(t for t in tickers if t not in used and gap_context(t) is not None)
        if gaps:
            start = (today.toordinal() * gap_slots) % len(gaps)
            selected.extend((gaps[start:] + gaps[:start])[:gap_slots])
    slots = budget - len(selected)
    if slots <= 0:
        return selected

    cached = [t for t in tickers if t not in set(selected)]
    if len(cached) <= slots:
        selected.extend(cached)
        return selected

    start = ((today.toordinal() * slots) % len(cached)) if cached else 0
    rotated = cached[start:] + cached[:start]
    selected.extend(rotated[:slots])
    return selected



def _canonical_dossier_request_tickers(universe_tickers, previous_rows, fresh_rows,
                                     portfolio_tickers, stock_catalog, etf_catalog):
    """Keep source-only discovery out of the expensive canonical dossier lanes.

    The research scanner deliberately reviews the remaining source roster in
    bounded independent partitions. A newly discovered listing joins normal
    dossier requests once successfully enriched, or when explicitly tracked.
    Existing canonical rows retain their current coverage and refresh lifecycle.
    """
    supported = (set(previous_rows) | set(fresh_rows) | set(portfolio_tickers)
                 | set(stock_catalog) | set(etf_catalog))
    return sorted((set(universe_tickers) & supported) | set(etf_catalog))


def _stage_timer(name: str):
    """Return a monotonic start time and emit a canonical stage marker."""
    log.info("PIPELINE_STAGE start %s", name)
    return time.perf_counter()


def _stage_done(name: str, started: float):
    elapsed = max(0.0, time.perf_counter() - started)
    log.info("PIPELINE_STAGE done %s elapsed=%.1fs", name, elapsed)
    return elapsed


def _timed_pipeline_task(name, fn, *args, **kwargs):
    """Identify slow independent feeds without changing their result or errors."""
    start = time.perf_counter()
    log.info("PIPELINE_TASK start %s", name)
    try:
        result = fn(*args, **kwargs)
    except Exception as exc:
        log.warning("PIPELINE_TASK failed %s elapsed=%.1fs error_type=%s",
                    name, time.perf_counter()-start, type(exc).__name__)
        raise
    log.info("PIPELINE_TASK done %s elapsed=%.1fs",
             name, time.perf_counter()-start)
    return result


def _insider_refresh_selection(tickers, budget, asof):
    """Rotate an explicitly incomplete SEC workload without inventing negatives.

    A run-scoped cap is not full-universe insider coverage. Entries not selected
    receive unknown status in the resulting catalogue, never zero transactions.
    """
    names=sorted(set(tickers))
    if type(budget) is not int or budget < 1:
        raise ValueError("insider refresh budget must be positive")
    if len(names) <= budget:
        return names
    offset=(asof.toordinal()*budget)%len(names)
    return (names[offset:]+names[:offset])[:budget]


def _invalidate_carried_insider_evidence(row):
    """A copied issuer row has no fresh SEC observation in this publication.

    Historical transaction snippets are incomplete (12/40 item caps), so they
    cannot safely reconstruct rolling 30/365-day totals. Fail closed instead.
    Derived prose and alerts must not keep claiming a current 30-day window.
    """
    row["insider_status"] = "unknown"
    row["insider_reason"] = "issuer_not_refreshed_in_current_publication"
    for window in ("30d", "365d"):
        for name in ("form4_count", "buy_count", "sell_count", "buy_value", "sell_value", "net_value"):
            row[f"insider_{name}_{window}"] = None
    row["insider_transactions"] = []
    row["insider_transactions_365d"] = []
    row["insider_detail_filings_parsed"] = None
    for key in ("insider_net_value_delta", "insider_net_value_delta_7d", "insider_net_value_delta_30d"):
        row[key] = None
    if isinstance(row.get("catalyst_events"), list):
        row["catalyst_events"] = [x for x in row["catalyst_events"]
                                  if not isinstance(x, dict) or x.get("kind") != "insiders"]
    if isinstance(row.get("thesis_evidence"), list):
        row["thesis_evidence"] = [x for x in row["thesis_evidence"]
                                  if not isinstance(x, str) or "insider" not in x.lower()]
    if isinstance(row.get("thesis_risks"), list):
        row["thesis_risks"] = [x for x in row["thesis_risks"]
                               if not isinstance(x, str) or "insider" not in x.lower()]
    if isinstance(row.get("thesis_summary"), str) and "insider" in row["thesis_summary"].lower():
        row["thesis_summary"] = None
    if row.get("thesis_slug") == "insider-accumulation" or row.get("thesis_type") == "Insider Accumulation":
        for key in ("thesis_type", "thesis_slug", "thesis_confidence", "thesis_direction",
                    "thesis_direction_label", "thesis_evolution_summary"):
            row[key] = None
    if isinstance(row.get("scanner_results"), dict):
        row["scanner_results"] = {k: v for k, v in row["scanner_results"].items()
                                  if k != "insider_accumulation"}
    if isinstance(row.get("scanner_tags"), list):
        row["scanner_tags"] = [x for x in row["scanner_tags"] if x != "insider_accumulation"]
    return row


def _validate_us_universe_continuity(previous_counts, universe):
    """Refuse an abrupt source contraction before replacing canonical data.

    Counts are source membership, not verified market-cap/price observations.
    A legitimate major universe change requires explicit review rather than
    silently discarding previously published research coverage.
    """
    prior = previous_counts.get("US") if isinstance(previous_counts, dict) else None
    current = len(set(universe.get("US", [])))
    if type(prior) is int and prior >= 500 and current * 10 < prior * 7:
        raise RuntimeError(f"US source universe contracted from {prior} to {current}; refusing destructive rebuild")


def _published_us_smallcap_roster(rows):
    """Previous US-listed USD equity observations, not live eligibility."""
    symbols = set()
    for symbol, row in rows.items():
        cap = row.get("market_cap")
        if (symbol and "." not in symbol and row.get("quote_type") == "EQUITY"
                and row.get("currency") == "USD"
                and type(cap) in (int, float) and math.isfinite(cap)
                and 100_000_000 <= cap <= 2_000_000_000):
            symbols.add(symbol)
    return symbols


def _load_smallcap_recovery_seed():
    """Only historical symbol/name evidence, never today's roster or market cap."""
    path = os.path.join(os.path.dirname(__file__), "smallcap_identity_recovery_seed.json")
    try:
        with open(path, encoding="utf-8") as source:
            names = json.load(source)["names"]
        return {symbol: {"name": name} for symbol, name in names.items()
                if symbol and isinstance(name, str) and name.strip()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("Could not load Small Cap recovery seed: %s", exc)
        return {}


def _fresh_smallcap_continuity_matches(fresh, prior_rows):
    """Accept an exact named USD equity only from a new market-cap observation."""
    matches = {}
    for metrics in fresh:
        prior = prior_rows.get(metrics.ticker, {})
        name = " ".join((metrics.name or "").casefold().split())
        old_name = " ".join((prior.get("name") or "").casefold().split())
        cap = metrics.market_cap
        if (not metrics.error and name and name == old_name
                and name != metrics.ticker.casefold() and not metrics.retrieval_ticker
                and metrics.quote_type == "EQUITY" and metrics.currency == "USD"
                and metrics.market_cap_quote_currency == "USD"
                and metrics.market_cap_source == "yahoo_info_marketCap"
                and type(cap) in (int, float) and math.isfinite(cap)
                and 100_000_000 <= cap <= 2_000_000_000
                and type(metrics.current_price) in (int, float)
                and math.isfinite(metrics.current_price) and metrics.current_price > 0):
            matches[metrics.ticker] = metrics
    return matches


def _validate_published_smallcap_continuity(prior_symbols, current_source, current_rows):
    """Prevent replacement of a sound snapshot by a materially substituted roster."""
    # Do not count cap migration as index loss, but a metadata-only shell
    # does not replace a previously observed equity.
    observed = {row.get("ticker") for row in current_rows
                if row.get("quote_type") == "EQUITY"
                and type(row.get("market_cap")) in (int, float)
                and math.isfinite(row["market_cap"]) and row["market_cap"] > 0}
    missing = prior_symbols - observed
    source_missing = missing - current_source
    if missing:
        log.info("Small Cap roster continuity: prior=%d retained=%d missing=%d "
                 "absent_from_source=%d present_in_source_without_observation=%d sample=%s",
                 len(prior_symbols), len(prior_symbols) - len(missing), len(missing),
                 len(source_missing), len(missing - source_missing),
                 ",".join(sorted(missing)[:12]))
    if len(prior_symbols) >= 400 and 10 * len(missing) > 3 * len(prior_symbols):
        raise RuntimeError(
            f"Published US Small Cap roster lost {len(missing)}/{len(prior_symbols)} "
            "previously observed names; refusing destructive rebuild"
        )


def main():
    # Preserve previously enriched ETF catalogue rows. The wider fund universe is
    # refreshed in rotation, so a name not fetched today should keep yesterday's
    # observed TER/AUM/holdings rather than falling back to metadata-only.
    previous_etfs = {}
    previous_equities = {}
    previous_counts = {}
    previous_snapshot = {}
    try:
        if os.path.exists(OUT_PATH):
            with open(OUT_PATH, "r", encoding="utf-8") as _f:
                _prev = json.load(_f)
            previous_counts = _prev.get("universe_counts") or {}
            previous_snapshot = _prev
            _prev_rows = _prev.get("stocks") or []
            previous_etfs = {
                str(r.get("ticker") or ""): r
                for r in _prev_rows
                if r.get("quote_type") == "ETF" and r.get("ticker")
            }
            previous_equities = {
                str(r.get("ticker") or ""): r
                for r in _prev_rows
                if r.get("quote_type") != "ETF" and r.get("ticker")
            }
    except Exception as exc:
        log.warning("Could not load previous catalogue: %s", exc)
        previous_etfs = {}
        previous_equities = {}

    universe = build_universe()
    _validate_us_universe_continuity(previous_counts, universe)
    all_tickers = sorted({t for tickers in universe.values() for t in tickers})
    portfolio_tickers = list(dict.fromkeys(universe.get("EXTRA", [])))
    portfolio_set = set(portfolio_tickers)
    learned_tickers = [t for t in _load_learned_tickers() if t in portfolio_set]
    learned_set = set(learned_tickers)
    portfolio_remainder = [t for t in portfolio_tickers if t not in learned_set]
    remainder_tickers = [t for t in all_tickers if t not in portfolio_set]
    previous_rows = dict(previous_equities)
    previous_rows.update(previous_etfs)

    # Canonical builds must be bounded. Search-learned names always refresh;
    # persistent EXTRA coverage is not synonymous with "needs full fundamentals
    # every day", so cached portfolio rows rotate on a short cadence. Broad
    # discovery rotates more slowly. Missing/metadata-only rows always win both
    # selectors and carried rows still receive fresh price history later.
    portfolio_budget = max(1, int(os.getenv("FINSCANNER_FUNDAMENTALS_PORTFOLIO_REFRESH", "140")))
    nonpriority_budget = max(1, int(os.getenv("FINSCANNER_FUNDAMENTALS_NONPRIORITY_REFRESH", "180")))
    portfolio_refresh = _select_nonpriority_refresh(
        portfolio_remainder,
        previous_rows,
        portfolio_budget,
        shadow_priority_slots=min(24, portfolio_budget//6),
    )
    current_source = set(all_tickers)
    prior_smallcaps = _published_us_smallcap_roster(previous_equities)
    recovery_identities = _load_smallcap_recovery_seed()
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    bootstrap = smallcap_ledger.load_bootstrap(
        os.path.join(os.path.dirname(__file__), "smallcap_recent_identity_bootstrap.json"))
    recent_records, expired_identities = smallcap_ledger.maintain_ledger(
        previous_snapshot.get(smallcap_ledger.KEY), bootstrap, previous_rows, prior_smallcaps,
        previous_snapshot.get("generated_at"), current_source, recovery_identities, now_utc)
    # A newer canonical observation outside the qualifying cohort supersedes
    # the historical seed; source members stay in the normal refresh lane.
    legacy_candidates = {symbol for symbol in (prior_smallcaps | recovery_identities.keys()) - current_source
                         if symbol not in previous_rows or symbol in prior_smallcaps}
    recent_refresh, legacy_refresh, recent_candidate_count, legacy_candidate_count = smallcap_ledger.plan_refresh(
        legacy_candidates, recent_records, current_source, nonpriority_budget, now_utc)
    continuity_refresh = recent_refresh + legacy_refresh
    recovery_identities.update(previous_equities)
    recovery_identities.update({symbol: recent_records[symbol] for symbol in recent_refresh})
    ordinary_budget = nonpriority_budget - len(continuity_refresh)
    # A verified, fresh source-only US chart may request normal enrichment
    # inside the existing quota; portfolio/continuity budgets are untouched.
    from priority_research_intake import read_intake,allocation_audit,enrichment_audit
    intake=read_intake(os.getenv("FINSCANNER_PRIORITY_RESEARCH_INTAKE"),now_utc)
    intake_plan=allocation_audit(intake,universe.get("US",[]),remainder_tickers,
                                 learned_tickers+portfolio_refresh,ordinary_budget)
    source_priority=intake_plan["allocated"]
    remaining_budget=ordinary_budget-len(source_priority)
    remainder_refresh=source_priority+(_select_nonpriority_refresh(
        [t for t in remainder_tickers if t not in source_priority],
        previous_rows,
        remaining_budget,
        shadow_priority_slots=min(30, nonpriority_budget//6),
    ) if remaining_budget>0 else [])
    log.info("PRIORITY_RESEARCH_ALLOCATION %s",json.dumps(intake_plan,sort_keys=True,separators=(",",":")))
    log.info(
        "Total universe: %d tickers (%d learned always-refresh, portfolio fundamentals %d/%d, "
        "non-priority fundamentals %d/%d)",
        len(all_tickers), len(learned_tickers), len(portfolio_refresh), len(portfolio_remainder),
        len(remainder_refresh), len(remainder_tickers),
    )

    if not all_tickers:
        log.error("Empty universe — aborting without overwriting existing data/stocks.json")
        return

    # Search-discovered names are fetched first in a tiny isolated pool. They are
    # the only group that remains an unconditional fundamentals refresh.
    _stage = _stage_timer("fundamentals")
    raw_learned = fetch_many(learned_tickers, workers_override=1, retries=2, pause=0.10)

    # Persistent portfolio coverage and broad discovery are bounded rotations.
    # Portfolio gets one retry; broad discovery is single-pass so a Yahoo throttle
    # cannot turn one daily build into an hour-long retry storm.
    raw_portfolio = fetch_many(portfolio_refresh, workers_override=2, retries=1, pause=0.05)
    raw_remainder = fetch_many(remainder_refresh, retries=0)
    raw_by_symbol = {r.ticker: r for r in raw_remainder}
    raw_by_symbol.update({r.ticker: r for r in raw_portfolio})
    raw_by_symbol.update({r.ticker: r for r in raw_learned})
    attempted_symbols = set()
    restored = {}
    if continuity_refresh:
        selected_symbols = set(continuity_refresh)
        rechecked = [row for row in fetch_many(continuity_refresh, workers_override=1, retries=0)
                     if row.ticker in selected_symbols]
        attempted_symbols = {row.ticker for row in rechecked}
        restored = _fresh_smallcap_continuity_matches(rechecked, recovery_identities)
        smallcap_ledger.record_attempts(recent_records, attempted_symbols,
                                        datetime.datetime.now(datetime.timezone.utc))
        raw_by_symbol.update(restored)
        all_tickers = sorted(current_source | restored.keys())
    recent_selected = set(recent_refresh)
    recent_attempted = recent_selected & attempted_symbols
    recent_validated = recent_selected & restored.keys()
    log.info("Small Cap continuity refresh: candidates=%d attempted=%d restored=%d selected=%d "
             "recent_candidates=%d recent_selected=%d recent_attempted=%d recent_restored=%d expired=%d",
             recent_candidate_count + legacy_candidate_count, len(attempted_symbols), len(restored),
             len(continuity_refresh), recent_candidate_count, len(recent_selected),
             len(recent_attempted), len(recent_validated), expired_identities)
    raw = [raw_by_symbol[t] for t in all_tickers if t in raw_by_symbol]
    _stage_done("fundamentals", _stage)

    # Slow enrichment lanes are deliberately bounded too. These enrichments fill
    # gaps/context; they do not need to rediscover hundreds of stable issuers on
    # every canonical build.
    _stage = _stage_timer("pre_score_enrichment")
    raw = enrich_sec(raw, priority=portfolio_set)
    raw = enrich_esef(raw, priority=portfolio_set, max_nonpriority=max(20, int(os.getenv("FINSCANNER_ESEF_NONPRIORITY_REFRESH", "60"))))
    raw = enrich_gap_retrieval(raw, priority=portfolio_set, max_rows=max(20, int(os.getenv("FINSCANNER_GAP_REFRESH", "80"))))
    raw = enrich_quarterly_gap_retrieval(raw, priority=portfolio_set, max_rows=max(20, int(os.getenv("FINSCANNER_QUARTERLY_GAP_REFRESH", "80"))))
    raw = enrich_derived_fundamentals(raw)
    # Promote only freshly observed near-low evidence gaps already selected
    # for fundamental refresh into the SEC priority lane, not into rankings.
    capital_gap_priority = set()
    for ticker in dict.fromkeys(portfolio_refresh + remainder_refresh):
        prior = previous_rows.get(ticker) or {}
        if str(prior.get("quote_type") or "").upper() != "EQUITY":
            continue
        if str(prior.get("capital_structure_risk") or "unknown").lower() != "unknown":
            continue
        try:
            last = datetime.date.fromisoformat(str(prior["low52_observed_last_session"])[:10])
            distance = float(prior["low52_above_low_pct"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if 0 <= (datetime.date.today()-last).days <= 7 and math.isfinite(distance) and 0 <= distance <= 10:
            capital_gap_priority.add(ticker)
    # Keep this additional priority bounded independently of portfolio size.
    capital_gap_priority = set(sorted(capital_gap_priority - portfolio_set)[:min(30, nonpriority_budget//6)])
    raw = enrich_capital_risk(raw, priority=portfolio_set | capital_gap_priority)
    log.info("Capital-risk targeted near-low gap priority: %d", len(capital_gap_priority))
    _stage_done("pre_score_enrichment", _stage)

    _stage = _stage_timer("score")
    scored = score_universe(raw)
    _stage_done("score", _stage)
    scored_now = {s.ticker for s in scored}
    missing_learned = [t for t in learned_tickers if t not in scored_now]
    if missing_learned:
        details = {
            t: getattr(raw_by_symbol.get(t), "error", None) or "not scoreable from fetched metrics"
            for t in missing_learned
        }
        log.error("Learned ticker promotion incomplete: %s", details)
    elif learned_tickers:
        log.info("Learned ticker promotion complete: %s", ", ".join(learned_tickers))

    analyst_rows = [dataclasses.asdict(s) for s in scored if is_equity_candidate(s.quote_type)]
    us_tickers = [s.ticker for s in scored if "." not in s.ticker and is_equity_candidate(s.quote_type)]
    insider_budget = max(1, int(os.getenv("FINSCANNER_INSIDER_TICKER_BUDGET", str(len(us_tickers) or 1))))
    insider_refresh = _insider_refresh_selection(us_tickers, insider_budget, datetime.date.today())
    insider_not_observed = set(us_tickers) - set(insider_refresh)
    log.info("INSIDER_REFRESH_SCOPE observed_requested=%d universe=%d not_requested=%d "
             "rotation=day_ordinal_budget_stride_unknown_not_zero",
             len(insider_refresh), len(us_tickers), len(insider_not_observed))

    # These post-score enrichments are independent and use different upstreams:
    # analyst evidence is Yahoo-backed, while insiders are SEC-backed and
    # congressional disclosures use their own official feeds. Running them
    # concurrently preserves exact result semantics while removing avoidable
    # wall-clock serialization from the canonical rebuild.
    _stage = _stage_timer("post_score_intelligence")
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="postscore") as pool:
        analyst_future = pool.submit(
            _timed_pipeline_task, "analyst", fetch_analyst_many,
            analyst_rows,
            priority_tickers=set(universe.get("EXTRA", [])),
        )
        insider_future = pool.submit(_timed_pipeline_task, "insiders", annotate_insiders, insider_refresh)
        congress_future = pool.submit(_timed_pipeline_task, "congress", fetch_congress_for_universe, us_tickers)
        analyst_map = analyst_future.result()
        insider_map = insider_future.result()
        # Tickers outside today's bounded refresh keep verified minimum activity
        # from the immutable issuer-checked Form 4 cache (status "partial", no
        # net value, never a zero); with no cached trade they stay unknown.
        _cik_map = _load_insider_cik_map() if insider_not_observed else {}
        insider_map.update({ticker: (insider_from_cache(ticker, cik_map=_cik_map)
                                     or {"status": "unknown", "reason": "not_observed_in_bounded_refresh"})
                            for ticker in insider_not_observed})
        congress_map = congress_future.result()
    _stage_done("post_score_intelligence", _stage)
    # Dossier observations are separate from newly discovered chart-only names.
    # Preserve the full source roster for bounded fundamental rotation and the
    # independent expanded research workflow, but do not request weekly/daily
    # history or news for thousands of un-enriched, non-publishable identities.
    _stage = _stage_timer("price_history")
    price_history_tickers = _canonical_dossier_request_tickers(
        all_tickers, previous_rows, raw_by_symbol, portfolio_set,
        STOCK_DISCOVERY_CATALOG, ETF_UNIVERSE,
    )
    log.info("Canonical dossier request roster: %d / %d source symbols; %d deferred to research/enrichment",
             len(price_history_tickers), len(set(all_tickers) | set(ETF_UNIVERSE)),
             len(set(all_tickers) - set(price_history_tickers)))
    log.info("PRIORITY_RESEARCH_ENRICHMENT %s",json.dumps({
        "source_run_id":intake_plan.get("source_run_id"),
        "results":enrichment_audit(intake_plan,raw_by_symbol,scored_now,set(price_history_tickers)),
    },sort_keys=True,separators=(",",":")))
    insider_price_map = fetch_insider_prices(price_history_tickers)
    daily_return_map = fetch_daily_returns(price_history_tickers, workers=2)
    from sector_relative_diagnostics import exclusion_summary
    sector_exclusions = exclusion_summary(scored, daily_return_map)
    log.info("SECTOR_RELATIVE_EXCLUSIONS %s", json.dumps(sector_exclusions, sort_keys=True, separators=(",", ":")))
    _stage_done("price_history", _stage)
    raw_by_ticker = {r.ticker: r for r in raw}
    today = datetime.date.today().isoformat()
    thesis_history = thesis_history_mod.load(THESIS_HISTORY_PATH)

    rows = []
    scored_symbols = {s.ticker for s in scored}
    for s in scored:
        row = dataclasses.asdict(s)
        cap_raw = raw_by_ticker.get(s.ticker)
        if cap_raw is not None:
            for field in ("market_cap_source", "market_cap_reported_shares",
                          "market_cap_reported_price", "market_cap_quote_currency"):
                row[field] = getattr(cap_raw, field, None)
        if row.get("quote_type") == "ETF":
            etf_meta = ETF_UNIVERSE.get(s.ticker, {})
            if not row.get("sector"):
                row["sector"] = etf_meta.get("sector")
            row["region"] = etf_meta.get("region", "Global")
            row["fund_region"] = etf_meta.get("region", row.get("region", "Global"))
            row["fund_theme"] = etf_meta.get("theme") or row.get("fund_theme")
            row["fund_style"] = etf_meta.get("style") or row.get("fund_style")
            if etf_meta.get("ucits"):
                row["fund_ucits"] = etf_meta.get("ucits")
        elif row.get("quote_type") == "CRYPTO":
            row["region"] = "Global"
        else:
            row["region"] = region_for_equity(s.ticker)
        analyst = analyst_map.get(s.ticker)
        if analyst:
            for key, value in analyst.items():
                if key != "ticker":
                    row[f"analyst_{key}"] = value
        else:
            row["analyst_status"] = "not_requested"
            row["analyst_coverage_pct"] = 0.0

        insider = insider_map.get(s.ticker, {"status": "not_available"})
        row["insider_status"] = insider.get("status", "not_available")
        row["insider_form4_count_30d"] = insider.get("form4_count_30d", "not_available")
        row["insider_buy_count_30d"] = insider.get("buy_count_30d")
        row["insider_sell_count_30d"] = insider.get("sell_count_30d")
        row["insider_buy_value_30d"] = insider.get("buy_value_30d")
        row["insider_sell_value_30d"] = insider.get("sell_value_30d")
        row["insider_net_value_30d"] = insider.get("net_value_30d")
        row["insider_transactions"] = insider.get("transactions", [])
        row["congress_trades"] = congress_map.get(s.ticker, [])
        row["insider_form4_count_365d"] = insider.get("form4_count_365d")
        row["insider_buy_count_365d"] = insider.get("buy_count_365d")
        row["insider_sell_count_365d"] = insider.get("sell_count_365d")
        row["insider_buy_value_365d"] = insider.get("buy_value_365d")
        row["insider_sell_value_365d"] = insider.get("sell_value_365d")
        row["insider_net_value_365d"] = insider.get("net_value_365d")
        row["insider_transactions_365d"] = insider.get("transactions_365d", [])
        _hist = insider_price_map.get(s.ticker) or (previous_etfs.get(s.ticker, {}) if row.get("quote_type") == "ETF" else previous_equities.get(s.ticker, {})).get("price_history_1y") or []
        row["price_history_1y"] = _hist
        # Removed the "insider_price_history_1y" duplicate alias that used
        # to sit here (identical data, ~4MB of pure waste across the whole
        # file). All frontend call sites now read price_history_1y only.
        if row.get("current_price") is None and _hist:
            row["current_price"] = _hist[-1].get("close")
        if row.get("quote_type") == "ETF" and len(_hist) >= 2:
            try:
                _a=float(_hist[0].get("close")); _b=float(_hist[-1].get("close"))
                row["fund_return_1y_pct"] = round((_b/_a-1)*100, 2) if _a else None
            except Exception:
                row["fund_return_1y_pct"] = None
        row["insider_reason"] = insider.get("reason")
        row["insider_detail_filings_parsed"] = insider.get("detail_filings_parsed")

        rm = raw_by_ticker.get(s.ticker)
        row["data_sources"] = ["Yahoo Finance"]
        _derived_metrics = list(getattr(rm, "derived_metrics", []) or []) if rm is not None else []
        if _derived_metrics:
            row["derived_metrics"] = _derived_metrics
            row["derived_metric_note"] = "Calculated only from observed inputs; never an independent source"
        if rm is not None and getattr(rm, "sec_edgar_enriched", False):
            row["data_sources"].append("SEC EDGAR")
            row["sec_period_end"] = getattr(rm, "sec_period_end", None)
            row["source_agreement_checks"] = getattr(rm, "source_agreement_checks", 0)
            row["source_agreement_pct"] = getattr(rm, "source_agreement_pct", None)
        if rm is not None and getattr(rm, "esef_enriched", False):
            row["data_sources"].append("ESEF / filings.xbrl.org")
            row["identity_source"] = "GLEIF/ANNA ISIN→LEI"
            row["isin"] = getattr(rm, "isin", None)
            row["lei"] = getattr(rm, "lei", None)
            row["esef_period_end"] = getattr(rm, "esef_period_end", None)
        if rm is not None and getattr(rm, "gap_statement_enriched", False):
            row["data_sources"].append("Yahoo Statements (targeted)")
            row["gap_statement_enriched"] = True
            row["gap_coverage_before"] = getattr(rm, "gap_coverage_before", None)
            row["gap_coverage_after"] = getattr(rm, "gap_coverage_after", None)
        if rm is not None and getattr(rm, "quarterly_gap_enriched", False):
            row["data_sources"].append("Yahoo Quarterly Statements (TTM)")
            row["quarterly_gap_enriched"] = True
            row["quarterly_gap_coverage_before"] = getattr(rm, "quarterly_gap_coverage_before", None)
            row["quarterly_gap_coverage_after"] = getattr(rm, "quarterly_gap_coverage_after", None)
        if analyst: row["data_sources"].append("Analyst feed")
        if insider.get("status") not in (None,"not_available","error"): row["data_sources"].append("SEC Form 4")
        if row.get("congress_trades"): row["data_sources"].append("U.S. House Clerk / STOCK Act")
        if rm is not None:
            if getattr(rm, "capital_risk_checked", False):
                row["data_sources"].append("SEC Capital Structure")
                row["capital_structure_flags"] = getattr(rm, "capital_structure_flags", [])
                row["capital_structure_risk"] = getattr(rm, "capital_structure_risk", None) or "unknown"
                row["reverse_split_count_24m"] = getattr(rm, "reverse_split_count_24m", 0)
                row["reverse_split_latest_date"] = getattr(rm, "reverse_split_latest_date", None)
                row["capital_risk_filings_checked"] = getattr(rm, "capital_risk_filings_checked", 0)
            if row.get("quote_type") == "ETF":
                row["top_holdings"] = rm.top_holdings
                row["fund_family"] = rm.fund_family
                row["fund_category"] = rm.fund_category
                row["fund_legal_type"] = rm.fund_legal_type
                row["fund_inception_date"] = rm.fund_inception_date
                row["fund_description"] = rm.fund_description
                row["fund_total_assets"] = rm.fund_total_assets
                row["fund_asset_classes"] = rm.fund_asset_classes
                row["fund_sector_weightings"] = rm.fund_sector_weightings
            row["quarterly_revenue"] = rm.quarterly_revenue
            row["quarterly_net_income"] = rm.quarterly_net_income
            row["quarterly_diluted_shares"] = rm.quarterly_diluted_shares
            row["quarterly_eps"] = rm.quarterly_eps
            row["quarterly_rnd"] = rm.quarterly_rnd
            row["eps_yoy_latest"] = rm.eps_yoy_latest
            row["eps_yoy_prior"] = rm.eps_yoy_prior
            row["eps_yoy_acceleration_pp"] = rm.eps_yoy_acceleration_pp
            row["rnd_latest_quarter"] = rm.rnd_latest_quarter
            row["rnd_yoy"] = rm.rnd_yoy
            row["rnd_to_revenue"] = rm.rnd_to_revenue
            row["roce_proxy"] = rm.roce_proxy
            row["dividend_fcf_coverage"] = rm.dividend_fcf_coverage
            row["annual_quality_history"] = rm.annual_quality_history
            row["annual_dividend_history"] = rm.annual_dividend_history
            row["revenue_yoy_latest"] = rm.revenue_yoy_latest
            row["revenue_yoy_prior"] = rm.revenue_yoy_prior
            row["revenue_yoy_acceleration_pp"] = rm.revenue_yoy_acceleration_pp
            row["net_income_yoy_latest"] = rm.net_income_yoy_latest
            row["net_income_yoy_prior"] = rm.net_income_yoy_prior
            row["net_income_yoy_acceleration_pp"] = rm.net_income_yoy_acceleration_pp
            row["diluted_shares_yoy"] = rm.diluted_shares_yoy
            row["net_margin_latest"] = rm.net_margin_latest
            row["net_margin_yoy_change_pp"] = rm.net_margin_yoy_change_pp
            row["net_margin_yoy_change_prior_pp"] = rm.net_margin_yoy_change_prior_pp
            row["repurchases_last_quarter"] = rm.repurchases_last_quarter
        row.update(assess_earnings_intelligence(row))
        row.update(assess_confidence(row))
        row.update(assess_valuation(row))
        row.update(assess_capital_allocation(row))
        row.update(assess_moat(row))
        row.update(assess_sector_native(row))
        row.update(assess_value_trap(row))
        row.update(classify_thesis(row))
        prev_date, prev_snapshot = thesis_history_mod.previous(thesis_history, s.ticker, today)
        d7_date, d7_snapshot = thesis_history_mod.nearest_days_ago(thesis_history, s.ticker, today, 7)
        d30_date, d30_snapshot = thesis_history_mod.nearest_days_ago(thesis_history, s.ticker, today, 30)
        row.update(evolve_thesis(
            row, prev_snapshot, prev_date,
            d7_snapshot, d7_date, d30_snapshot, d30_date,
        ))
        row.update(assess_catalysts(row))
        row.update(assess_low52_intelligence(row))
        row.update(assess_drawdown_diagnosis(row))
        # Same-dated daily close windows only; no sector guessing or history backfill.
        row.update(sector_relative_evidence(s.ticker, row.get("sector"), daily_return_map))
        row.update(assess_scanner(row))
        rows.append(row)

    portfolio_extra = set(universe.get("EXTRA", []))
    row_tickers = {r.get("ticker") for r in rows}
    portfolio_covered = len(portfolio_extra & row_tickers)
    etf_rows = [r for r in rows if r.get("quote_type") == "ETF"]
    etf_holdings_rows = sum(1 for r in etf_rows if r.get("top_holdings"))
    us_equity_rows = [r for r in rows if is_equity_candidate(r.get("quote_type")) and "." not in (r.get("ticker") or "")]
    insider_ok_rows = sum(1 for r in us_equity_rows if r.get("insider_status") == "ok")
    insider_degraded_rows = sum(1 for r in us_equity_rows if r.get("insider_status") == "degraded")
    # "degraded" means SEC submissions were reached but one or more Form 4 detail
    # documents could not be parsed. It is still a successfully checked issuer and
    # must not be confused with SEC being unavailable/no CIK mapping.
    insider_checked_rows = insider_ok_rows + insider_degraded_rows
    insider_rows_with_form4 = sum(1 for r in us_equity_rows if isinstance(r.get("insider_form4_count_30d"), int) and r.get("insider_form4_count_30d", 0) > 0)
    insider_rows_with_ps = sum(1 for r in us_equity_rows if (r.get("insider_buy_count_30d") or 0) + (r.get("insider_sell_count_30d") or 0) > 0)

    analyst_requested = len(analyst_map)
    analyst_ok = sum(1 for a in analyst_map.values() if a.get("status") == "ok")
    analyst_partial = sum(1 for a in analyst_map.values() if a.get("status") == "partial")
    analyst_with_revisions = sum(1 for a in analyst_map.values() if a.get("eps_next_q_revision_30d_pct") is not None or a.get("eps_next_y_revision_30d_pct") is not None)
    analyst_with_surprise = sum(1 for a in analyst_map.values() if a.get("latest_eps_surprise_pct") is not None)
    analyst_with_next_earnings = sum(1 for a in analyst_map.values() if a.get("next_earnings_date"))
    analyst_earnings_within_14d = sum(1 for a in analyst_map.values() if isinstance(a.get("days_to_earnings"), int) and 0 <= a.get("days_to_earnings") <= 14)

    # Keep the equity discovery universe stable across transient Yahoo failures.
    # A ticker that was successfully enriched on a previous run should not
    # disappear merely because today's quote/fundamental request was throttled.
    present_equities = {str(r.get("ticker") or "") for r in rows if r.get("quote_type") != "ETF"}
    current_equity_universe = set().union(*(set(universe.get(k, [])) for k in ("US", "UK", "EU", "PL", "DISCOVERY", "EXTRA")))
    for ticker in sorted(current_equity_universe):
        if ticker in present_equities or ticker in ETF_UNIVERSE:
            continue
        meta = STOCK_DISCOVERY_CATALOG.get(ticker, {})
        previous = previous_equities.get(ticker)
        if previous:
            carried = dict(previous)
            _invalidate_carried_insider_evidence(carried)
            carried["name"] = meta.get("name") or carried.get("name") or ticker
            carried["sector"] = meta.get("sector") or carried.get("sector")
            carried["industry"] = meta.get("industry") or carried.get("industry")
            carried["stock_theme"] = meta.get("theme") or carried.get("stock_theme")
            carried["region"] = meta.get("region") or carried.get("region") or region_for_equity(ticker)
            _hist = insider_price_map.get(ticker) or carried.get("price_history_1y") or []
            carried["price_history_1y"] = _hist
            if _hist:
                carried["current_price"] = _hist[-1].get("close")
            carried["pipeline_status"] = "equity_carried_forward_rotating"
            rows.append(carried)
            continue
        if meta:
            rows.append({
                "ticker": ticker,
                "name": meta.get("name") or ticker,
                "sector": meta.get("sector"),
                "industry": meta.get("industry"),
                "stock_theme": meta.get("theme"),
                "region": meta.get("region") or region_for_equity(ticker),
                "quote_type": "EQUITY",
                "score": None,
                "quality_pct": None,
                "growth_pct": None,
                "value_pct": None,
                "data_confidence": "metadata_only",
                "data_coverage_pct": 0,
                "pipeline_status": "equity_catalog_only",
            })

    # Keep the curated ETF discovery universe visible even when Yahoo fails to
    # return full fundamentals for a ticker on a given run. These placeholder
    # rows are deliberately metadata-only: no fake price, TER, AUM or holdings.
    # The UI can discover/filter them, while Fee Saver/overlap only use rows
    # with real observed data.
    present = {str(r.get("ticker") or "") for r in rows}
    for ticker, meta in ETF_UNIVERSE.items():
        if ticker in present:
            continue
        previous = previous_etfs.get(ticker)
        if previous:
            carried = dict(previous)
            # Catalogue metadata is authoritative for discovery labels; observed
            # market/fund fields remain whatever Yahoo last returned.
            carried["sector"] = meta.get("sector") or carried.get("sector")
            carried["industry"] = meta.get("sector") or carried.get("industry")
            carried["region"] = meta.get("region", carried.get("region", "Global"))
            carried["fund_region"] = meta.get("region", carried.get("fund_region", "Global"))
            carried["fund_theme"] = meta.get("theme") or carried.get("fund_theme")
            carried["fund_style"] = meta.get("style") or carried.get("fund_style")
            carried["fund_category"] = meta.get("sector") or carried.get("fund_category")
            if meta.get("ucits"):
                carried["fund_ucits"] = meta.get("ucits")
            _hist = insider_price_map.get(ticker) or carried.get("price_history_1y") or carried.get("insider_price_history_1y") or []
            carried["price_history_1y"] = _hist
            carried.pop("insider_price_history_1y", None)
            if carried.get("current_price") is None and _hist:
                carried["current_price"] = _hist[-1].get("close")
            if len(_hist) >= 2:
                try:
                    _a=float(_hist[0].get("close")); _b=float(_hist[-1].get("close"))
                    carried["fund_return_1y_pct"] = round((_b/_a-1)*100, 2) if _a else None
                except Exception:
                    pass
            carried["pipeline_status"] = "catalog_carried_forward"
            rows.append(carried)
            continue
        rows.append({
            "ticker": ticker,
            "name": meta.get("name") or ticker,
            "sector": meta.get("sector"),
            "industry": meta.get("sector"),
            "market_cap": None,
            "currency": None,
            "quote_type": "ETF",
            "score": None,
            "data_confidence": "metadata_only",
            "data_coverage_pct": 0,
            "expense_ratio": None,
            "fund_total_assets": None,
            "top_holdings": [],
            "region": meta.get("region", "Global"),
            "fund_region": meta.get("region", "Global"),
            "fund_theme": meta.get("theme"),
            "fund_style": meta.get("style"),
            "fund_category": meta.get("sector"),
            "fund_ucits": meta.get("ucits"),
            "price_history_1y": insider_price_map.get(ticker, []),
            "fund_return_1y_pct": (round((insider_price_map[ticker][-1]["close"] / insider_price_map[ticker][0]["close"] - 1) * 100, 2) if len(insider_price_map.get(ticker, [])) >= 2 and insider_price_map[ticker][0].get("close") else None),
            "current_price": (insider_price_map[ticker][-1].get("close") if insider_price_map.get(ticker) else None),
            "pipeline_status": "catalog_only",
        })

    rows = assess_peer_drawdown(rows)
    rows = assess_recovery_confirmation(rows)

    # Keep dossier history compact/weekly, but attach true daily-session return
    # windows as scalars for rotation/regime consumers.
    for row in rows:
        ticker = str(row.get("ticker") or "").strip()
        metrics = daily_return_map.get(ticker) or {}
        # Never carry a prior run's daily return observations into a fresh ranking.
        for key in ("market_return_5d_pct", "market_return_20d_pct",
                    "market_return_60d_pct", "market_return_asof_date", "market_daily_close",
                    "market_return_20d_activity"):
            row.pop(key, None)
        if metrics:
            # Preserve the observation date, but not internal session arrays.
            row.update({key: value for key, value in metrics.items()
                        if key != "market_return_20d_dates"})

    payload = {
        "schema_version": 521,
        smallcap_ledger.KEY: smallcap_ledger.payload(
            recent_records, expired=expired_identities, selected=recent_selected,
            attempted=recent_attempted, restored=recent_validated,
            emitted=recent_validated & {row.get("ticker") for row in rows}, active=current_source),
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
        "data_quality": {
            "portfolio_extra_requested": len(portfolio_extra),
            "portfolio_extra_covered": portfolio_covered,
            "portfolio_extra_coverage_pct": round((portfolio_covered / len(portfolio_extra) * 100), 1) if portfolio_extra else 100.0,
            "etf_rows": len(etf_rows),
            "etf_catalog_total": len(ETF_UNIVERSE),
            "etf_rows_with_holdings": etf_holdings_rows,
            "insider_us_equities": len(us_equity_rows),
            "insider_sec_ok": insider_ok_rows,
            "insider_sec_degraded": insider_degraded_rows,
            "insider_sec_checked": insider_checked_rows,
            "insider_sec_checked_coverage_pct": round((insider_checked_rows / len(us_equity_rows) * 100), 1) if us_equity_rows else 100.0,
            "insider_rows_with_form4_30d": insider_rows_with_form4,
            "insider_rows_with_open_market_ps_30d": insider_rows_with_ps,
            "insider_sec_coverage_pct": round((insider_ok_rows / len(us_equity_rows) * 100), 1) if us_equity_rows else 100.0,
            "analyst_rows_requested": analyst_requested,
            "analyst_rows_ok": analyst_ok,
            "analyst_rows_partial": analyst_partial,
            "analyst_rows_with_revisions": analyst_with_revisions,
            "analyst_rows_with_surprise": analyst_with_surprise,
            "analyst_rows_with_next_earnings": analyst_with_next_earnings,
            "analyst_earnings_within_14d": analyst_earnings_within_14d,
            "analyst_coverage_pct": round(((analyst_ok + analyst_partial) / analyst_requested * 100), 1) if analyst_requested else 0.0,
        },
        "universe_counts": {k: len(v) for k, v in universe.items()},
        "category_benchmarks": CATEGORY_BENCHMARKS,
        "methodology_note": (
            "Composite score is an unvalidated, explainable multi-factor blend of public "
            "fundamentals. The factor mix is sector-aware: general companies, banks, REITs "
            "and insurers use distinct score packs. The REIT pack now uses statement-derived "
            "FFO/P-FFO/payout and leverage proxies while explicitly keeping AFFO, NAV and occupancy "
            "unavailable when specialist source data are absent. Other specialist packs omit "
            "industry-native metrics that are not yet available rather than fabricating them. "
            "Valuation context compares positive multiples with same-sector medians and also "
            "accumulates the scanner's own daily valuation observations over time. "
            "Not investment advice. See scripts/score.py for the exact "
            "formula and scripts/insiders.py + scripts/fundamentals.py "
            "for documented data limitations. The thesis taxonomy is deterministic and "
            "explainable (scripts/thesis.py), not a recommendation or forecast. Insider P/S signals are limited to "
            "open-market Form 4 transaction codes and quarterly growth/dilution and acceleration "
            "use up to the latest six Yahoo Finance quarters when available. Analyst estimates, "
            "EPS/revenue revisions, earnings surprises, recommendation counts and price targets are "
            "contextual evidence only and are not included in the core Finscanner score because "
            "coverage is uneven across markets. Upcoming earnings dates and recent beat/miss history are "
            "presented as catalyst/event-risk context and do not alter the core score."
        ),
        "stocks": rows,
    }

    _validate_published_smallcap_continuity(prior_smallcaps, current_source, rows)
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w") as f:
        json.dump(_json_safe(payload), f, separators=(",", ":"))

    log.info("Wrote %d rows to %s", len(rows), OUT_PATH)
    coverage = sector_coverage_report(payload)
    log.info("SECTOR_RELATIVE_COVERAGE %s", json.dumps(coverage, separators=(",", ":"), sort_keys=True))

    _stage = _stage_timer("metals_fx_history_news")
    metals_payload = build_metals_payload()
    metals_history = metals_history_mod.load(METALS_HISTORY_PATH)
    metals_history = metals_history_mod.update(metals_history, metals_payload, today)
    metals_payload = metals_history_mod.enrich(metals_payload, metals_history)
    metals_history_mod.save(metals_history, METALS_HISTORY_PATH)
    with open(METALS_OUT_PATH, "w") as f:
        json.dump(_json_safe(metals_payload), f, separators=(",", ":"))
    log.info("Wrote metals data to %s", METALS_OUT_PATH)

    metals_brief = build_metals_brief(metals_payload)
    with open(METALS_BRIEF_PATH, "w") as f:
        json.dump(_json_safe(metals_brief), f, separators=(",", ":"))
    log.info("Wrote daily metals brief to %s", METALS_BRIEF_PATH)

    previous_fx = None
    try:
        if os.path.exists(FX_OUT_PATH):
            with open(FX_OUT_PATH, "r", encoding="utf-8") as f:
                previous_fx = json.load(f)
    except Exception:
        previous_fx = None
    fx_payload = build_fx_payload(previous=previous_fx)
    with open(FX_OUT_PATH, "w") as f:
        json.dump(_json_safe(fx_payload), f, separators=(",", ":"))

    previous_fx_history = None
    try:
        if os.path.exists(FX_HISTORY_OUT_PATH):
            with open(FX_HISTORY_OUT_PATH) as f:
                previous_fx_history = json.load(f)
    except Exception:
        previous_fx_history = None
    fx_history_payload = build_fx_history_payload(previous=previous_fx_history)
    with open(FX_HISTORY_OUT_PATH, "w") as f:
        json.dump(_json_safe(fx_history_payload), f, separators=(",", ":"))
    log.info("Wrote FX data to %s", FX_OUT_PATH)

    history = history_mod.load(HISTORY_PATH)
    history = history_mod.update(history, rows, today)
    history_mod.save(history, HISTORY_PATH)

    valuation_history = valuation_history_mod.load(VALUATION_HISTORY_PATH)
    valuation_history = valuation_history_mod.update(valuation_history, rows, today)
    valuation_history_mod.save(valuation_history, VALUATION_HISTORY_PATH)

    thesis_history = thesis_history_mod.update(thesis_history, rows, today)
    thesis_history_mod.save(thesis_history, THESIS_HISTORY_PATH)

    news_payload = _timed_pipeline_task(
        "news", fetch_news_for_universe, price_history_tickers,
        {str(r.get("ticker") or ""): str(r.get("name") or "") for r in rows})
    with open(NEWS_PATH, "w") as f:
        json.dump(_json_safe(news_payload), f, separators=(",", ":"))
    log.info("Wrote news for %d tickers to %s", len(news_payload["tickers"]), NEWS_PATH)
    _stage_done("metals_fx_history_news", _stage)


if __name__ == "__main__":
    try:
        main()
        # Clear any stale error log from a previous failed run so success
        # is unambiguous in the repo state.
        if os.path.exists(ERROR_LOG_PATH):
            os.remove(ERROR_LOG_PATH)
        _flush_pipeline_log()
    except Exception:
        os.makedirs(os.path.dirname(ERROR_LOG_PATH), exist_ok=True)
        with open(ERROR_LOG_PATH, "w") as f:
            f.write(f"Failed at {datetime.datetime.utcnow().isoformat()}Z\n\n")
            f.write(traceback.format_exc())
        traceback.print_exc()
        _flush_pipeline_log()
        sys.exit(1)
