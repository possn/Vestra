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


SOURCE_BASIS_POLICY = "complete_same_response_raw_basis_v1"
RAW_FIELDS = ("date", "close", "high", "low", "volume")
BASIS_FIELDS = RAW_FIELDS + ("reported_adjusted_close", "adjustment_ratio")


def raw_basis_proof(raw_rows, adjusted_rows, selection):
    """Hash the exact raw input and reported adjustment, not third-party prices.

    Only bind the complete selected window if normalizing the original raw
    response recreates every adjusted selection field exactly. A recovered
    gap, missing original input or a conflicting observation is unknown.
    """
    import hashlib
    import json
    from datetime import date
    try:
        n = selection["sessions"]
        start, end = selection["first_session"], selection["last_session"]
        if (selection.get("normalization_policy") != POLICY or type(n) is not int
                or not 160 <= n <= 300 or not start <= end):
            return None
        raw = [r for r in raw_rows if start <= r["date"] <= end]
        selected = [r for r in adjusted_rows if start <= r["date"] <= end]
        dates = [r["date"] for r in raw]
        if (len(raw) != n or len(selected) != n or dates != [r["date"] for r in selected]
                or dates != sorted(set(dates)) or dates[0] != start or dates[-1] != end
                or not all(date.fromisoformat(d).isoformat() == d for d in dates)):
            return None
        for r in raw:
            if (not all(positive(r.get(k)) for k in ("close", "high", "low", "reported_adjusted_close"))
                    or not r["low"] <= r["close"] <= r["high"]
                    or type(r.get("volume")) not in (int, float)
                    or not math.isfinite(r["volume"]) or r["volume"] < 0):
                return None
        normalized, _ = adjusted_from_raw_bars(raw)
        if any(a[k] != b[k] for a, b in zip(normalized, selected) for k in RAW_FIELDS):
            return None
        values = {k: [r[k] for r in raw] for k in BASIS_FIELDS if k != "adjustment_ratio"}
        values["adjustment_ratio"] = [r["reported_adjusted_close"] / r["close"] for r in raw]
        if not all(positive(v) for v in values["adjustment_ratio"]):
            return None
        return {"policy": SOURCE_BASIS_POLICY, "sessions": n, "first_session": start,
                "last_session": end, "field_sha256": {k: hashlib.sha256(
                    json.dumps(v, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
                    for k, v in values.items()}}
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return None


def valid_raw_basis_proof(proof, selection):
    import re
    try:
        return (selection.get("normalization_policy") == POLICY
                and proof["policy"] == SOURCE_BASIS_POLICY
                and type(proof["sessions"]) is int
                and all(proof[k] == selection[k] for k in ("sessions", "first_session", "last_session"))
                and set(proof["field_sha256"]) == set(BASIS_FIELDS)
                and all(isinstance(v, str) and re.fullmatch(r"[a-f0-9]{64}", v)
                        for v in proof["field_sha256"].values()))
    except (KeyError, TypeError, AttributeError):
        return False


def compare_raw_basis(captured, replay, selection):
    """Diagnostic only: exact adjusted selection/anchor gates still decide outcomes."""
    if captured is None:
        return {"status": "not_captured", "changed_fields": []}
    if not valid_raw_basis_proof(captured, selection):
        return {"status": "invalid_capture_proof", "changed_fields": []}
    if not valid_raw_basis_proof(replay, selection):
        return {"status": "unavailable", "changed_fields": []}
    a, b = captured["field_sha256"], replay["field_sha256"]
    changed = [k for k in BASIS_FIELDS if a[k] != b[k]]
    if not changed:
        status = "exact_raw_and_reported_adjustment_reconciled"
    elif set(changed).isdisjoint(RAW_FIELDS):
        status = "raw_ohlcv_reconciled_reported_adjustment_changed"
    else:
        status = "raw_observations_changed"
    return {"status": status, "changed_fields": changed}


def split_basis_conflicts(raw_rows):
    """Diagnose explicit split events, without guessing or rescaling any price.

    On an explicitly reported split session, a disjoint adjusted range that
    overlaps the preceding adjusted range *only after* dividing by the split
    ratio is inconsistent with a continuous price basis (or ambiguous). The
    event must be observed in the same response. Never infer splits from price
    jumps, and do not claim data is split-verified when actions are absent.
    """
    conflicts=[]
    for i,raw in enumerate(raw_rows):
        ratio=raw.get("stock_splits")
        if not positive(ratio) or ratio==1 or i==0:
            continue
        (previous,current),_=adjusted_from_raw_bars(raw_rows[i-1:i+1])
        fields=(previous.get("low"),previous.get("high"),current.get("low"),current.get("high"))
        if not all(positive(v) for v in fields):
            conflicts.append({"date":raw["date"],"split_ratio":ratio,
                              "reason":"split_adjacent_price_unavailable"})
            continue
        pl,ph,cl,ch=fields
        if pl>ph or cl>ch:
            continue
        overlaps=lambda a,b,c,d:max(a,c)<=min(b,d)
        if not overlaps(pl,ph,cl,ch) and overlaps(pl/ratio,ph/ratio,cl,ch):
            conflicts.append({"date":raw["date"],"split_ratio":ratio,
                              "reason":"reported_split_range_basis_conflict",
                              "previous_adjusted_range":[pl,ph],"event_adjusted_range":[cl,ch]})
    return conflicts
