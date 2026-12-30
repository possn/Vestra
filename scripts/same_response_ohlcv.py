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


def raw_basis_proof(raw_rows, adjusted_rows, selection, *, minimum_sessions=160):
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
                or minimum_sessions not in (80, 160) or not minimum_sessions <= n <= 300 or not start <= end):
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

LOCAL_PREPARATION_BASIS_POLICY = "local_preparation_same_response_basis_v1"


def _local_preparation_selections(stage, local):
    """Two original immutable windows, never a later reselected base."""
    end = stage["last_session"]
    span = local["span"]
    stage_n, local_n = stage["anchor_sessions"], local["local_anchor_sessions"]
    if (type(stage_n) is not int or not 253 <= stage_n <= 271
            or type(local_n) is not int or span not in (80,100,120,150,180,220,240)
            or not span + 1 <= local_n <= span + 19
            or local["last_session"] != end
            or local["stage_anchor_sha256"] != stage["anchor_sha256"]
            or not stage["base_start_session"] <= local["start_session"] <= end):
        raise ValueError("invalid frozen local preparation windows")
    return {
        "stage": {"normalization_policy": POLICY, "sessions": stage_n,
                  "first_session": stage["base_start_session"], "last_session": end},
        "local": {"normalization_policy": POLICY, "sessions": local_n,
                  "first_session": local["start_session"], "last_session": end},
    }


def local_preparation_raw_basis_proof(raw_rows, adjusted_rows, stage, local):
    """Bind the raw-field digests to both exact adjusted capture anchors.

    The long response has already been fetched for structural verification.
    Never serialize the raw history, move a pivot, or repair a changed anchor.
    """
    import hashlib
    import json
    try:
        selections = _local_preparation_selections(stage, local)
        anchors = {"stage": stage["anchor_sha256"], "local": local["local_anchor_sha256"]}
        result = {"policy": LOCAL_PREPARATION_BASIS_POLICY}
        for lane, selection in selections.items():
            selected = [r for r in adjusted_rows if selection["first_session"] <= r["date"] <= selection["last_session"]]
            digest = hashlib.sha256(json.dumps([[r[k] for k in RAW_FIELDS] for r in selected],
                          separators=(",", ":"), allow_nan=False).encode()).hexdigest()
            if digest != anchors[lane]:
                return None
            proof = raw_basis_proof(raw_rows, selected, selection, minimum_sessions=80)
            if proof is None:
                return None
            result[lane] = {"adjusted_anchor_sha256": digest, "raw_basis_proof": proof}
        return result
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return None


def valid_local_preparation_basis(proof, stage, local):
    try:
        selections = _local_preparation_selections(stage, local)
        anchors = {"stage": stage["anchor_sha256"], "local": local["local_anchor_sha256"]}
        return (proof["policy"] == LOCAL_PREPARATION_BASIS_POLICY
                and all(proof[k]["adjusted_anchor_sha256"] == anchors[k]
                        and valid_raw_basis_proof(proof[k]["raw_basis_proof"], s)
                        for k, s in selections.items()))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def compare_local_preparation_basis(captured, raw_rows, adjusted_rows, stage, local):
    """Distinguish raw revisions from adjustment changes, never authorize outcomes."""
    if captured is None:
        return {"status": "not_captured"}
    if not valid_local_preparation_basis(captured, stage, local):
        return {"status": "invalid_capture_proof"}
    selections = _local_preparation_selections(stage, local)
    return {"status": "diagnostic_only", **{
        k: compare_raw_basis(captured[k]["raw_basis_proof"],
                             raw_basis_proof(raw_rows, adjusted_rows, s, minimum_sessions=80), s)
        for k, s in selections.items()}}


# Research-only diagnostic for the short scan vs the already-fetched long
# response. Its selection is the actual frozen watch anchor (base plus 41
# pre-base proof bars), not the separate 300-session transition capture.
GEOMETRY_ANCHOR_BASIS_POLICY = "geometry_watch_anchor_raw_basis_v1"


def geometry_anchor_raw_basis(raw_rows, adjusted_rows, watch):
    """Freeze only the exact, independently reproducible adjusted anchor."""
    import hashlib
    import json
    try:
        proof = watch["watch_base_evidence"]
        n = proof["history_sessions"]
        if (proof["state"] != "verified_pre_pivot" or proof["prior_breakout_history_complete"] is not True
                or type(n) is not int or n != watch["base_sessions"] + 41 or not 121 <= n <= 281
                or len(adjusted_rows) < n):
            return None
        sample = adjusted_rows[-n:]
        if sample[41]["date"] != proof["base_start_session"] or sample[-1]["date"] != proof["observed_session"]:
            return None
        digest = hashlib.sha256(json.dumps([[r[k] for k in RAW_FIELDS] for r in sample],
                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        if digest != proof["closed_bar_sha256"]:
            return None
        selection = {"normalization_policy": POLICY, "sessions": n,
                     "first_session": sample[0]["date"], "last_session": sample[-1]["date"]}
        basis = raw_basis_proof(raw_rows, sample, selection, minimum_sessions=80)
        if basis is None:
            return None
        return {"policy": GEOMETRY_ANCHOR_BASIS_POLICY, "anchor_sha256": digest,
                "selection": selection, "raw_basis": basis}
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError, IndexError):
        return None


def compare_geometry_anchor_basis(captured, raw_rows, adjusted_rows, watch):
    """Classify a long-response conflict without changing the frozen watch."""
    if captured is None:
        return {"status": "not_captured", "changed_fields": []}
    try:
        proof=watch["watch_base_evidence"]
        selection=captured["selection"]
        n=selection["sessions"]
        if (captured["policy"] != GEOMETRY_ANCHOR_BASIS_POLICY
                or captured["anchor_sha256"] != proof["closed_bar_sha256"]
                or n != proof["history_sessions"] or n != watch["base_sessions"] + 41
                or selection["last_session"] != proof["observed_session"]
                or not valid_raw_basis_proof(captured["raw_basis"], selection)):
            return {"status": "invalid_capture_proof", "changed_fields": []}
        replay=raw_basis_proof(raw_rows, adjusted_rows, selection, minimum_sessions=80)
        result=compare_raw_basis(captured["raw_basis"], replay, selection)
        # A missing/extra date is not a valid field comparison. Same length
        # but shifted dates appear as a changed date digest rather than a
        # repaired anchor; no missing candle is reconstructed.
        selected=[r["date"] for r in raw_rows if selection["first_session"] <= r["date"] <= selection["last_session"]]
        result["window_sessions"]=n
        result["first_session"]=selection["first_session"]
        result["last_session"]=selection["last_session"]
        result["window_date_count_matches"]=len(selected)==n
        return result
    except (KeyError, TypeError, ValueError, AttributeError):
        return {"status": "invalid_capture_proof", "changed_fields": []}
