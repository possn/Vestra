"""Reproduce the Yahoo adjusted basis, correcting only a proved endpoint ULP.

The raw and adjusted-close columns must come from the same provider response.
No revised standalone history, guessed adjustment, range clamp or imputation.
"""
import math

POLICY = "same_response_exact_endpoint_v1"


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def adjusted_from_raw_bars(raw_bars):
    """Return adjusted bars and exact correction dates/fields (no raw re-publication)."""
    adjusted = []
    corrections = []
    for raw in raw_bars:
        close, high, low, adj = (raw.get(k) for k in ("close", "high", "low", "reported_adjusted_close"))
        ratio = adj / close if positive(adj) and positive(close) else None

        def scale(value):
            if ratio is None or not positive(ratio) or not positive(value):
                return None
            result = value * ratio
            return result if positive(result) else None

        bar = {"date": raw["date"], "close": adj if positive(adj) else None,
               "high": scale(high), "low": scale(low), "volume": raw.get("volume")}
        if "open" in raw:
            bar["open"] = scale(raw["open"])
            # Without an adjusted close, the reported adjustment factor is
            # unknown. Never inferred from the open or valid raw close.
            bar["_close_is_missing"] = False

        raw_ordered = all(positive(v) for v in (close, high, low)) and low <= close <= high
        if raw_ordered and positive(adj):
            for field, endpoint, direction in (("low", low, math.inf), ("high", high, -math.inf)):
                value = bar[field]
                # Equality in the *same* raw candle proves this endpoint
                # is the reported adjusted close, not a separate price.
                if (endpoint == close and value is not None
                        and value != adj and value == math.nextafter(adj, direction)):
                    bar[field] = adj
                    corrections.append({"date": raw["date"], "field": field})
        elif all(positive(v) for v in (close, high, low)):
            # An actually inconsistent raw range cannot become valid by a
            # rounding collapse. Preserve invalidity without inventing a value.
            if low > close and bar["low"] is not None and bar["low"] <= adj:
                bar["low"] = None
            if high < close and bar["high"] is not None and bar["high"] >= adj:
                bar["high"] = None
        adjusted.append(bar)
    return adjusted, corrections
