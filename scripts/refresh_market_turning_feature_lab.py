#!/usr/bin/env python3
"""Bounded historical market turning features; descriptive research only.

Yahoo adjusted histories retrieved today are NOT original archived point-in-
time vintages. Do not use this report for calibrated probability claims.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from market_turning_feature_lab import lab_report, research_feature_rows
from market_turning_walkforward import evaluate
from market_turning_conditional_ablations import conditional_evaluate
from market_turning_protocol_targets import evaluate_protocol

ROOT = Path(__file__).resolve().parents[1]
SYMBOLS = ("SPY", "^VIX", "^VVIX", "^COR1M", "^VIX3M", "HYG", "LQD", "RSP", "IWM")


FIELDS = ("close", "high", "low", "volume")
REPORT = ROOT / "data/market-turning-feature-lab.json"


def _sha(value):
    canonical = json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _span(dates):
    return {"observed": len(dates), "first": dates[0] if dates else None,
            "last": dates[-1] if dates else None}


def research_input_manifest(prices):
    """Fingerprint exact normalized values and dates without emitting price/volume histories."""
    summaries = {}
    for symbol in SYMBOLS:
        rows = prices[symbol]
        dates = [row["date"] for row in rows]
        fields = {}
        for field in FIELDS:
            present = [[row["date"], row[field]] for row in rows if field in row]
            fields[field] = {**_span([point[0] for point in present]), "sha256": _sha(present)}
        summaries[symbol] = {"sessions": {**_span(dates), "sha256": _sha(dates)}, "fields": fields}
    return {"schema": "vestra_turning_normalized_input_manifest_v1",
            "canonical_encoding": "utf8_sorted_compact_json_finite_numbers",
            "snapshot_sha256": _sha(prices),
            "hashes_identify_inputs_not_original_vintage": True, "series": summaries}


def normalize_yahoo(frame, before):
    """Retain completed daily observations only; no bar interpolation."""
    if frame is None or getattr(frame, "empty", True):
        return []
    if "Close" not in frame.columns:
        return []
    rows = []
    seen = set()
    for stamp, data in frame.iterrows():
        try:
            day = stamp.date()
            if day >= before:
                continue
            close = float(data["Close"])
            if day in seen or not math.isfinite(close) or close <= 0:
                return []
            seen.add(day)
            row = {"date": day.isoformat(), "close": close}
            for col, key in (("High", "high"), ("Low", "low"), ("Volume", "volume")):
                if col in frame.columns:
                    try:
                        value = float(data[col])
                        if math.isfinite(value):
                            row[key] = value
                    except (ValueError, TypeError, OverflowError):
                        pass
            rows.append(row)
        except (ValueError, TypeError, OverflowError, AttributeError):
            return []
    return sorted(rows, key=lambda row: row["date"])


def collect(downloader, now=None, start="2004-01-01"):
    """Independent calls per symbol with bounded same-source retry."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("timezone-aware clock required")
    before = now.astimezone(timezone.utc).date()
    prices, failures = {}, {}
    for ticker in SYMBOLS:
        rows = []
        for attempt in (1, 2):
            try:
                frame = downloader(ticker, start=start,
                    end=before.isoformat(), auto_adjust=True,
                    progress=False, threads=False, multi_level_index=False)
                rows = normalize_yahoo(frame, before)
                if rows:
                    break
            except Exception as exc:
                failures[ticker] = type(exc).__name__
        prices[ticker] = rows
        if not rows:
            failures.setdefault(ticker, "missing_or_invalid_completed_bars")
    return _run_research(prices, now, before, start=start, failures=failures, replay=False)


def replay_normalized(prices, before, *, now=None, expected_sha256=None):
    """Run the same research on a caller-supplied snapshot; never download or republish it."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or before > now.astimezone(timezone.utc).date():
        raise ValueError("invalid replay cutoff")
    if not isinstance(prices, dict) or set(prices) != set(SYMBOLS):
        raise ValueError("replay requires exactly the normalized research symbols")
    for symbol, rows in prices.items():
        if not isinstance(rows, list):
            raise ValueError(f"{symbol}: invalid normalized history")
        previous = ""
        for row in rows:
            if not isinstance(row, dict) or not {"date", "close"} <= row.keys() <= {"date", *FIELDS}:
                raise ValueError(f"{symbol}: invalid normalized row")
            date_text = row["date"]
            if not isinstance(date_text, str):
                raise ValueError(f"{symbol}: invalid date")
            day = date.fromisoformat(date_text)
            if day.isoformat() != date_text or date_text <= previous or day >= before:
                raise ValueError(f"{symbol}: duplicate, unordered or not completed")
            previous = date_text
            if (any(type(row[k]) is not float or not math.isfinite(row[k]) for k in row if k != "date")
                or row["close"] <= 0):
                raise ValueError(f"{symbol}: requires finite normalized float values and positive closes")
    manifest = research_input_manifest(prices)
    if expected_sha256 is not None and manifest["snapshot_sha256"] != expected_sha256:
        raise ValueError("normalized replay snapshot SHA-256 mismatch")
    return _run_research(prices, now, before, start=None,
                        failures={s: "missing_in_supplied_snapshot" for s in SYMBOLS if not prices[s]},
                        replay=True, manifest=manifest)


def _run_research(prices, now, before, *, start, failures, replay, manifest=None):
    if len(prices["SPY"]) < 750:
        raise ValueError("SPY history insufficient for long-horizon research")
    manifest = manifest if manifest is not None else research_input_manifest(prices)
    feature_rows = research_feature_rows(prices)
    result = lab_report(prices, feature_rows=feature_rows)
    # Exploratory chronological benchmark; retrospective provider vintages remain unverified.
    result["holdout"] = evaluate(prices, feature_rows=feature_rows)
    # Distinguish recognition of drawdown from prospective turning-point skill.
    result["stress_conditioned_ablation"] = conditional_evaluate(prices, feature_rows=feature_rows)
    result["protocol_targets"] = evaluate_protocol(prices, feature_rows=feature_rows)
    result["generated_at"] = now.isoformat()
    result["normalized_input_manifest"] = manifest
    result["source_provenance"] = {
        "provider": "supplied_normalized_replay" if replay else "yahoo_finance",
        "participation_proxies_not_nyse_advance_decline": ["RSP/SPY", "IWM/SPY"],
        "adjusted_historical_ohlcv_retrieved_now": not replay,
        "point_in_time_original_vintage_verified": False,
        "completed_before_utc_date": before.isoformat(),
        "requested_start": start,
        "optional_symbol_failures": failures,
        "historical_reference": "descriptive_candidate_feature_coverage_only",
        "never_promote_report_to_live_probability_or_risk_gate": True,
    }
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path)
    p.add_argument("--start", default="2004-01-01")
    p.add_argument("--replay-input", type=Path, help="already supplied private normalized OHLCV JSON")
    p.add_argument("--completed-before", type=date.fromisoformat, help="original replay cutoff, UTC date")
    p.add_argument("--expected-input-sha256", help="reject replay if its canonical input hash differs")
    args = p.parse_args()
    output = args.output or REPORT
    if args.replay_input:
        if (args.completed_before is None or args.output is None
            or output.resolve() in (REPORT.resolve(), args.replay_input.resolve())):
            p.error("replay requires --completed-before and a separate, nonproduction --output")
        result = replay_normalized(json.loads(args.replay_input.read_text(encoding="utf-8")),
                                   args.completed_before, expected_sha256=args.expected_input_sha256)
    else:
        if args.completed_before or args.expected_input_sha256:
            p.error("cutoff and expected hash apply only to --replay-input")
        import yfinance as yf
        result = collect(yf.download, start=args.start)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, allow_nan=False,
                                     ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print("Historical research features:", result["sample"]["rows"],
          "sessions; NOT calibrated turning probabilities")


if __name__ == "__main__":
    main()
