"""Conservative known-US calendar veto for completed daily chart inputs.

Use a current official exact non-test/non-ETF listing directory row plus canonical USD/EQUITY.
The listed venue owns the calendar even where the legal share class is not common stock.
This is a rejection check, not a certificate of source adjustment or identity.
Unknown listings/calendars are not assumed to be US exchanges.
"""
from datetime import date, datetime, timezone, timedelta
if __package__:
    from .nyse_arca_core_calendar import FIRST, END, core_sessions
    from .prebreakout_listing_class import verified_directory_calendar_listing
else:
    from nyse_arca_core_calendar import FIRST, END, core_sessions
    from prebreakout_listing_class import verified_directory_calendar_listing

POLICY = "known_us_core_session_continuity_v1"
# First actual defective publication, after missing prior-day rows disappeared
# from Yahoo's response. Old immutable research remains readable as historical.
REQUIRED_FROM = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
VENUES = {"NYQ", "ASE", "PCX", "NMS", "NGM", "NCM", "BTS"}
# NYSE, Nasdaq and Cboe BZX publish the same 2026–27 equity core dates.
# Nasdaq Trader otherlisted Exchange Z maps to BTS; require the exact row.
# https://www.cboe.com/about/hours/
# https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs
# https://www.nyse.com/trade/hours-calendars
# https://www.nasdaq.com/market-activity/stock-market-holiday-schedule


def publication_policy_valid(payload):
    try:
        stamp = datetime.fromisoformat(payload["generated_at"])
        return stamp.tzinfo is not None and (
            stamp < REQUIRED_FROM or payload.get("chart_session_policy") == POLICY)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def verified_us_capture_has_latest_session(row):
    """Independent publication veto on the capture's exact quote and directory."""
    try:
        initial=row["initial"]
        quote=row["provider_quote"]
        now=datetime.fromisoformat(initial["verified_at"])
        exchange=quote["exchangeName"]
        ticker=row["ticker"]
        if (row["quote_verified"] is not True or quote["symbol"]!=ticker
                or quote["currency"]!="USD" or quote["instrumentType"]!="EQUITY"
                or exchange not in VENUES
                or not verified_directory_calendar_listing(row.get("directory_evidence"),ticker,exchange,now)):
            return True  # No claim about unknown venue/calendar.
        cutoff=now.date()
        if not FIRST+timedelta(days=7)<=cutoff<=END:return True
        expected=core_sessions(cutoff-timedelta(days=7),cutoff)
        return bool(expected) and initial["last_session"]==expected[-1].isoformat()
    except (KeyError,ValueError,TypeError,AttributeError):
        return True

def session_integrity(bars, ticker, identity, directory, now):
    if (not isinstance(identity, dict) or identity.get("ticker") != ticker
            or identity.get("currency") != "USD" or identity.get("quote_type") != "EQUITY"):
        return "calendar_not_verified"
    listing = directory.lookup(ticker)
    exchange = listing.get("exchange") if isinstance(listing, dict) else None
    if exchange not in VENUES or not verified_directory_calendar_listing(listing, ticker, exchange, now):
        return "calendar_not_verified"
    # Preserve the existing daily input contract: today's UTC bar is never used,
    # even after a local close. Validate every expected date in the covered part
    # of the actual selection history, including a completely absent terminal bar.
    cutoff = now.date()
    if not FIRST < cutoff <= END:
        return "calendar_not_verified"
    try:
        dates = [date.fromisoformat(b["date"]) for b in bars[-300:]]
    except (KeyError, ValueError, TypeError):
        return "known_us_sessions_incomplete"
    if not dates or dates[-1] < FIRST:
        return "known_us_sessions_incomplete"
    observed = [d for d in dates if d >= FIRST]
    expected = core_sessions(max(FIRST, dates[0]), cutoff)
    return ("known_us_sessions_complete" if observed == expected and expected
            else "known_us_sessions_incomplete")
