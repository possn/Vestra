"""Fetch compact 1-year weekly price series for the Finscanner universe.

v0.97: the price series is now generic dossier infrastructure rather than only
an insider-chart helper. yfinance is queried in batches so the daily workflow
can attach a compact weekly history to equities and ETFs without hundreds of
serial requests. The old module name is kept to avoid breaking imports.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
import math
import yfinance as yf
import requests
from urllib.parse import quote

from ticker_successors import retrieval_symbol

log = logging.getLogger("insider_prices")


def _history_symbol(ticker: str) -> str:
    """Return the exact current Yahoo retrieval identity for a canonical ticker."""
    symbol = retrieval_symbol(str(ticker).strip())
    if symbol.endswith(".CC") and len(symbol) > 3:
        return symbol[:-3] + "-USD"
    return symbol


def _clean_close(idx, value):
    try:
        close = float(value)
    except Exception:
        return None
    if not math.isfinite(close):
        return None
    date = getattr(idx, "date", lambda: idx)()
    return {"date": str(date), "close": round(close, 6)}


def _download_batch(batch: list[str]) -> dict[str, list[dict]]:
    out = {t: [] for t in batch}
    if not batch:
        return out
    try:
        df = yf.download(
            tickers=batch,
            period="1y",
            interval="1wk",
            auto_adjust=False,
            progress=False,
            group_by="ticker",
            threads=True,
            timeout=30,
        )
        if df is None or df.empty:
            return out
        if len(batch) == 1:
            t = batch[0]
            if "Close" in df.columns:
                vals = []
                for idx, value in df["Close"].items():
                    row = _clean_close(idx, value)
                    if row:
                        vals.append(row)
                out[t] = vals[-54:]
            return out

        # group_by='ticker' normally yields columns (ticker, field).
        lvl0 = set(map(str, df.columns.get_level_values(0))) if getattr(df.columns, "nlevels", 1) > 1 else set()
        lvl1 = set(map(str, df.columns.get_level_values(1))) if getattr(df.columns, "nlevels", 1) > 1 else set()
        for t in batch:
            series = None
            try:
                if t in lvl0:
                    part = df[t]
                    if "Close" in part.columns:
                        series = part["Close"]
                elif "Close" in lvl0 and t in lvl1:
                    series = df["Close"][t]
            except Exception:
                series = None
            if series is None:
                continue
            vals = []
            for idx, value in series.items():
                row = _clean_close(idx, value)
                if row:
                    vals.append(row)
            out[t] = vals[-54:]
    except Exception as exc:
        log.warning("price history batch failed (%d tickers): %s", len(batch), exc)
    return out


def _download_direct(ticker: str) -> list[dict]:
    """Best-effort Yahoo chart fallback when yfinance batch download is empty.

    The chart endpoint is intentionally used only as a fallback. It returns the
    same public market series and does not require a user credential.
    """
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(ticker, safe='')}"
        r = requests.get(url, params={"range":"1y","interval":"1wk","events":"history","includeAdjustedClose":"true"}, headers={"User-Agent":"Mozilla/5.0 Finscanner/0.98"}, timeout=8)
        if r.status_code != 200:
            return []
        data = r.json()
        result = (((data or {}).get("chart") or {}).get("result") or [None])[0] or {}
        ts = result.get("timestamp") or []
        q = (((result.get("indicators") or {}).get("quote") or [{}])[0] or {})
        closes = q.get("close") or []
        import datetime as _dt
        out=[]
        for t,c in zip(ts, closes):
            if c is None: continue
            try:
                v=float(c)
                if not math.isfinite(v): continue
                d=_dt.datetime.utcfromtimestamp(int(t)).date().isoformat()
                out.append({"date":d,"close":round(v,6)})
            except Exception:
                continue
        return out[-54:]
    except Exception as exc:
        log.debug("direct chart fallback failed for %s: %s", ticker, exc)
        return []


def fetch_many(tickers: list[str], workers: int = 4, batch_size: int = 60) -> dict[str, list[dict]]:
    canonical = sorted(set(str(t).strip() for t in tickers if t and str(t).strip()))
    out: dict[str, list[dict]] = {t: [] for t in canonical}
    if not canonical:
        return out

    retrieval_by_canonical = {t: _history_symbol(t) for t in canonical}
    retrieval = sorted(set(retrieval_by_canonical.values()))
    batches = [retrieval[i:i+batch_size] for i in range(0, len(retrieval), batch_size)]
    retrieved: dict[str, list[dict]] = {t: [] for t in retrieval}

    with ThreadPoolExecutor(max_workers=max(1, min(workers, 5))) as pool:
        futures = {pool.submit(_download_batch, batch): batch for batch in batches}
        done = 0
        for fut in as_completed(futures):
            batch = futures[fut]
            try:
                retrieved.update(fut.result())
            except Exception as exc:
                log.warning("price history batch crashed: %s", exc)
            done += len(batch)
            log.info("price histories batch phase %d/%d", min(done, len(retrieval)), len(retrieval))

    for ticker, symbol in retrieval_by_canonical.items():
        vals = retrieved.get(symbol) or []
        if vals:
            out[ticker] = vals

    # yfinance occasionally returns an empty frame for otherwise valid tickers.
    # Recover those names individually so a transient batch failure does not
    # leave the dossier charts blank for an entire day. The fallback uses the
    # retrieval identity but writes results back under the canonical app ticker.
    missing=[t for t in canonical if len(out.get(t) or []) < 2]
    if missing:
        log.info("price histories direct fallback for %d missing tickers", len(missing))
        with ThreadPoolExecutor(max_workers=16) as pool:
            futures={pool.submit(_download_direct,retrieval_by_canonical[t]):t for t in missing}
            done=0
            for fut in as_completed(futures):
                t=futures[fut]
                try:
                    vals=fut.result()
                    if vals: out[t]=vals
                except Exception as exc:
                    log.debug("price fallback crashed for %s: %s",t,exc)
                done+=1
                if done % 50 == 0 or done == len(missing):
                    log.info("price histories fallback %d/%d",done,len(missing))
    return out

DAILY_RETURN_WINDOWS = (
    (5, "market_return_5d_pct"),
    (20, "market_return_20d_pct"),
    (60, "market_return_60d_pct"),
)


def _compact_daily_returns(closes) -> dict:
    values = []
    for raw in closes or []:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            values.append(value)
    out = {}
    for periods, key in DAILY_RETURN_WINDOWS:
        if len(values) <= periods:
            continue
        base = values[-periods - 1]
        if base <= 0:
            continue
        out[key] = round((values[-1] / base - 1.0) * 100.0, 4)
    return out


def _activity_20d(closes, volumes) -> str | None:
    """Verify positive-volume participation on the same 21 closes as return_20d.

    Zero is observed provider evidence only when every matched session has a
    finite non-negative reported volume; unknown/malformed remains unknown.
    """
    if len(closes) != 21 or len(volumes) != len(closes):
        return None

    def finite_number(raw):
        kind = type(raw)
        if isinstance(raw, (str, bytes, bool)) or (
            kind.__module__.startswith("numpy") and kind.__name__ in ("bool", "bool_")
        ):
            return None
        try:
            value = float(raw)
        except (ValueError, TypeError, OverflowError):
            return None
        return value if math.isfinite(value) else None

    prices = [finite_number(v) for v in closes]
    trades = [finite_number(v) for v in volumes]
    if any(v is None or v <= 0 for v in prices) or any(v is None or v < 0 for v in trades):
        return None
    return "positive_reported_volume" if any(v > 0 for v in trades) else "zero_reported_volume"


def _batch_activity_20d(series, valid, volume):
    # No silent compression around missing closes: the activity proof must
    # cover the exact unbroken Yahoo input range and its aligned volume rows.
    if volume is None or len(valid) < 21 or not series.index.is_unique:
        return None
    try:
        index = valid.index[-21:]
        original = series.loc[index[0]:index[-1]]
        if (len(original) != 21 or not original.index.equals(index)
                or not index.is_monotonic_increasing or not volume.index.is_unique
                or (index[-1] - index[0]).days > 44):
            return None
        return _activity_20d(original.tolist(), volume.reindex(index).tolist())
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None


def _dated_daily_returns(series, volume=None) -> dict:
    """Attach UTC session date to the daily close window to forbid mismatched comparisons."""
    try:
        valid=series.dropna()
        if valid.empty:
            return {}
        metrics=_compact_daily_returns(valid.tolist())
        if metrics:
            metrics["market_return_asof_date"] = str(valid.index[-1])[:10]
            metrics["market_daily_close"] = float(valid.iloc[-1])
            if "market_return_20d_pct" in metrics and len(valid) >= 21:
                metrics["market_return_20d_dates"] = [str(d)[:10] for d in valid.index[-21:]]
                activity = _batch_activity_20d(series, valid, volume)
                if activity is not None:
                    metrics["market_return_20d_activity"] = activity
        return metrics
    except (TypeError, ValueError, IndexError, AttributeError):
        return {}


def _download_daily_return_batch(batch: list[str]) -> dict[str, dict]:
    out = {t: {} for t in batch}
    if not batch:
        return out
    try:
        df = yf.download(
            tickers=batch,
            period="6mo",
            interval="1d",
            auto_adjust=False,
            progress=False,
            group_by="ticker",
            threads=True,
            timeout=30,
        )
        if df is None or df.empty:
            return out

        lvl0 = set(map(str, df.columns.get_level_values(0))) if getattr(df.columns, "nlevels", 1) > 1 else set()
        lvl1 = set(map(str, df.columns.get_level_values(1))) if getattr(df.columns, "nlevels", 1) > 1 else set()
        for t in batch:
            series, volume = None, None
            try:
                if len(batch) == 1 and not lvl0 and "Close" in df.columns:
                    series, volume = df["Close"], df.get("Volume")
                elif t in lvl0:
                    part = df[t]
                    if "Close" in part.columns:
                        series, volume = part["Close"], part.get("Volume")
                elif "Close" in lvl0 and t in lvl1:
                    series = df["Close"][t]
                    if "Volume" in lvl0:
                        volume = df["Volume"].get(t)
            except Exception:
                series = None
            if series is not None:
                out[t] = _dated_daily_returns(series, volume)
    except Exception as exc:
        log.warning("daily return batch failed (%d tickers): %s", len(batch), exc)
    return out


def _download_direct_daily_returns(ticker: str) -> dict:
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(ticker, safe='')}"
        r = requests.get(
            url,
            params={"range":"6mo","interval":"1d","events":"history","includeAdjustedClose":"true"},
            headers={"User-Agent":"Mozilla/5.0 Finscanner/0.98"},
            timeout=8,
        )
        if r.status_code != 200:
            return {}
        data = r.json()
        result = (((data or {}).get("chart") or {}).get("result") or [None])[0] or {}
        q = (((result.get("indicators") or {}).get("quote") or [{}])[0] or {})
        # The chart endpoint must supply matching session timestamps. Do not
        # compress missing prices into fictitious session returns.
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo
        timestamps = result.get("timestamp") or []
        closes = q.get("close") or []
        volumes = q.get("volume") or []
        if not timestamps or len(timestamps) != len(closes):
            return {}
        zone = ZoneInfo(result.get("meta", {}).get("exchangeTimezoneName") or "UTC")
        dates = [datetime.fromtimestamp(ts, timezone.utc).astimezone(zone).date()
                 for ts in timestamps]
        if any(b <= a for a, b in zip(dates, dates[1:])):
            return {}
        age = (datetime.now(zone).date() - dates[-1]).days
        if not 0 <= age <= 7:
            return {}
        out = {}
        for periods, key in DAILY_RETURN_WINDOWS:
            if len(closes) <= periods:
                continue
            window = closes[-periods - 1:]
            days = dates[-periods - 1:]
            if any(isinstance(v, bool) or not isinstance(v, (int, float))
                   or not math.isfinite(v) or v <= 0 for v in window):
                continue
            if (days[-1] - days[0]).days > periods * 2 + 4:
                continue
            out[key] = round((window[-1] / window[0] - 1.0) * 100.0, 4)
            if periods == 20:
                out["market_return_20d_dates"] = [d.isoformat() for d in days]
                if len(volumes) == len(closes):
                    activity = _activity_20d(window, volumes[-periods - 1:])
                    if activity is not None:
                        out["market_return_20d_activity"] = activity
        if out:
            out["market_return_asof_date"] = dates[-1].isoformat()
            out["market_daily_close"] = float(closes[-1])
        return out
    except Exception as exc:
        log.debug("direct daily return fallback failed for %s: %s", ticker, exc)
        return {}


def fetch_daily_returns(tickers: list[str], workers: int = 3, batch_size: int = 60) -> dict[str, dict]:
    canonical = sorted(set(str(t).strip() for t in tickers if t and str(t).strip()))
    out: dict[str, dict] = {t: {} for t in canonical}
    if not canonical:
        return out

    retrieval_by_canonical = {t: _history_symbol(t) for t in canonical}
    retrieval = sorted(set(retrieval_by_canonical.values()))
    batches = [retrieval[i:i+batch_size] for i in range(0, len(retrieval), batch_size)]
    retrieved: dict[str, dict] = {t: {} for t in retrieval}

    with ThreadPoolExecutor(max_workers=max(1, min(workers, 4))) as pool:
        futures = {pool.submit(_download_daily_return_batch, batch): batch for batch in batches}
        done = 0
        for fut in as_completed(futures):
            batch = futures[fut]
            try:
                retrieved.update(fut.result())
            except Exception as exc:
                log.warning("daily return batch crashed: %s", exc)
            done += len(batch)
            log.info("daily returns batch phase %d/%d", min(done, len(retrieval)), len(retrieval))

    for ticker, symbol in retrieval_by_canonical.items():
        metrics = retrieved.get(symbol) or {}
        if metrics:
            out[ticker] = metrics

    missing = [t for t in canonical if "market_return_5d_pct" not in out.get(t, {})]
    if missing:
        log.info("daily returns direct fallback for %d missing tickers", len(missing))
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures = {pool.submit(_download_direct_daily_returns, retrieval_by_canonical[t]): t for t in missing}
            for fut in as_completed(futures):
                ticker = futures[fut]
                try:
                    metrics = fut.result()
                    if metrics:
                        out[ticker] = metrics
                except Exception as exc:
                    log.debug("daily return fallback crashed for %s: %s", ticker, exc)
    return out

