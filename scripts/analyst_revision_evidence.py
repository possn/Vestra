"""Pure shared evidence contract for analyst estimate revisions."""


def finite_number(v):
    try:
        if v is None or isinstance(v, bool) or (type(v).__module__.startswith("numpy") and type(v).__name__ in ("bool", "bool_")) or v == "":
            return None
        x = float(v)
        return x if x == x and abs(x) != float("inf") else None
    except (TypeError, ValueError):
        return None


def revision_evidence_status(row: dict) -> str:
    """Shared analyst revision contract for upside and Discovery strategies."""
    age = finite_number(row.get("analyst_snapshot_age_days"))
    refresh = str(row.get("analyst_refresh_state") or "").lower()
    coverage = finite_number(row.get("analyst_coverage_pct"))
    confidence = str(row.get("estimate_confidence") or "").lower()
    if age is None:
        return "unavailable"
    if refresh == "cached_after_refresh_failure" or age > 7:
        return "stale"
    if coverage is None or coverage < 50 or confidence != "high":
        return "limited"
    return "current"
