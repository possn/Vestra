"""Rolling history of explainable investment-thesis snapshots.

The file is intentionally compact and deterministic.  It stores only the fields
needed to answer a future question: "is the thesis strengthening, stable or
weakening?"  It is not a price-return backtest and must not be treated as one.
"""
from __future__ import annotations

import gzip
import io
import json
import logging
import os
import tempfile

log = logging.getLogger("thesis_history")
MAX_DAYS = 365

SNAPSHOT_FIELDS = (
    "thesis_type", "thesis_slug", "thesis_confidence", "score",
    "quality_pct", "growth_pct", "balance_pct", "cashflow_pct", "value_pct",
    "stability_pct", "revenue_yoy_latest", "revenue_yoy_prior",
    "revenue_yoy_acceleration_pp", "net_income_yoy_latest",
    "net_income_yoy_prior", "net_income_yoy_acceleration_pp",
    "net_margin_yoy_change_pp", "net_margin_yoy_change_prior_pp",
    "diluted_shares_yoy", "insider_net_value_30d", "zombie",
    "analyst_eps_next_y_revision_30d_pct", "analyst_eps_next_q_revision_30d_pct",
    "analyst_price_target_upside_pct", "analyst_latest_earnings_date",
    "analyst_latest_eps_surprise_pct", "analyst_days_to_earnings",
)


def load(path: str) -> dict:
    """Load the compressed archive, or the legacy JSON before first migration."""
    archive = f"{path}.gz"
    if os.path.exists(archive):
        with gzip.open(archive, "rt", encoding="utf-8") as f:
            obj = json.load(f)
    elif os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
    else:
        return {}
    if not isinstance(obj, dict):
        raise ValueError(f"Invalid thesis history object at {path}")
    return obj


def snapshot(row: dict) -> dict:
    return {k: row.get(k) for k in SNAPSHOT_FIELDS if row.get(k) is not None}


def previous(history: dict, ticker: str, before_date: str | None = None) -> tuple[str | None, dict | None]:
    series = history.get(ticker) or {}
    if not isinstance(series, dict) or not series:
        return None, None
    dates = sorted(d for d in series if before_date is None or d < before_date)
    if not dates:
        return None, None
    d = dates[-1]
    v = series.get(d)
    return d, v if isinstance(v, dict) else None


def nearest_days_ago(history: dict, ticker: str, today: str, days: int = 30) -> tuple[str | None, dict | None]:
    """Return the latest observation at least `days` calendar days before today.
    Falls back to the oldest available observation if history exists but is younger.
    """
    import datetime as dt
    try:
        cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=days)).isoformat()
    except Exception:
        return None, None
    series = history.get(ticker) or {}
    dates = sorted(series)
    eligible = [d for d in dates if d <= cutoff]
    if eligible:
        d = eligible[-1]
        return d, series[d]
    if dates:
        d = dates[0]
        return d, series[d]
    return None, None


def update(history: dict, rows: list[dict], today: str) -> dict:
    for row in rows:
        ticker = row.get("ticker")
        if not ticker:
            continue
        series = history.setdefault(ticker, {})
        series[today] = snapshot(row)
        if len(series) > MAX_DAYS:
            for old in sorted(series)[: len(series) - MAX_DAYS]:
                del series[old]
    return history


def _write_archive(history: dict, raw) -> None:
    # Deterministic output prevents a no-op rebuild from changing the archive.
    with gzip.GzipFile(filename="", fileobj=raw, mode="wb", compresslevel=3, mtime=0) as compressed:
        with io.TextIOWrapper(compressed, encoding="utf-8") as text:
            json.dump(history, text, separators=(",", ":"))


def save(history: dict, path: str) -> None:
    archive = f"{path}.gz"
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as raw:
            temp_path = raw.name
            _write_archive(history, raw)
        os.replace(temp_path, archive)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)

    # Remove the oversized legacy file only after the new archive is in place.
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    log.info("Wrote thesis history for %d tickers to %s", len(history), archive)
