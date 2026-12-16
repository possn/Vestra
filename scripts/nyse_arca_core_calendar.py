"""Bounded NYSE Arca Equities core calendar for the SPY benchmark.

Scheduled closures and early closes, independent of price feeds. See the
exchange source below. Unscheduled closures must be verified separately;
a mismatch with observed bars stops the consumer, rather than fabricating a
session or a price. Overnight, early and late trading are not core sessions.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


SOURCE = "https://www.nyse.com/trade/hours-calendars"
POLICY = "nyse_arca_equities_published_core_schedule_2026_2027"
FIRST = date(2026, 1, 1)
END = date(2028, 1, 1)
NY = ZoneInfo("America/New_York")
DAY = timedelta(days=1)
CLOSED = frozenset(map(date.fromisoformat, (
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
)))
EARLY = frozenset(map(date.fromisoformat, (
    "2026-11-27", "2026-12-24", "2027-11-26",
)))


def core_sessions(start, end_exclusive):
    """Expected core session dates in [start, end_exclusive), or explicit unknown."""
    if not FIRST <= start <= end_exclusive <= END:
        raise ValueError(f"{POLICY}: uncovered range {start} through {end_exclusive} exclusive")
    window = (start + i * DAY for i in range((end_exclusive - start).days))
    return [day for day in window if day.weekday() < 5 and day not in CLOSED]


def core_close(day):
    """Timezone-aware scheduled core close; None on covered non-session dates."""
    if not core_sessions(day, day + DAY):
        return None
    return datetime.combine(day, time(13 if day in EARLY else 16), tzinfo=NY)


def last_completed_core_end(now):
    """Exclusive ET date boundary for all completed core sessions at now."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone-aware clock required")
    day = now.astimezone(NY).date()
    close = core_close(day)
    return day + DAY if close is not None and now >= close else day


def validate_core_sessions(rows, start, end_exclusive):
    """Validate all supplied rows against the requested interval, not observed endpoints."""
    expected = core_sessions(start, end_exclusive)
    observed = [date.fromisoformat(row["date"]) for row in rows]
    if observed != expected:
        missing = sorted(set(expected) - set(observed))
        unexpected = sorted(set(observed) - set(expected))
        raise ValueError(
            f"{POLICY}: SPY session mismatch (expected={len(expected)}, observed={len(observed)}, "
            f"missing={','.join(map(str, missing[:5])) or '-'}, "
            f"unexpected={','.join(map(str, unexpected[:5])) or '-'})"
        )
