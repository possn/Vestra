"""DST-aware US cash timing reference; callers supply an observed session day."""
from datetime import datetime, time
from zoneinfo import ZoneInfo


def us_cash_session_open(session):
    return datetime.combine(session,time(9,30),ZoneInfo("America/New_York"))
