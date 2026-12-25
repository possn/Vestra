"""Cash-equity core-session dates from official Euronext, TMX Nasdaq Nordic and SIX schedules.

Calendar checks cover dates only, not auction timestamps, price adjustment,
issuer identity or historical trading eligibility. Half-days remain sessions.
No venue inference from ticker suffix and no calendar extrapolation.
"""
from datetime import date,timedelta
from collections.abc import Mapping

EURONEXT_SOURCE='https://live.euronext.com/en/resources/trading-hours-holidays'
TMX_SOURCE='https://www.tsx.com/en/trading/calendars-and-trading-hours/calendar?lang=en'
TMX_2025_SOURCE='https://www.tsx.com/en/resource/3243/'
FIRST=date(2025,1,1)
END=date(2028,1,1)
EURONEXT_VENUES=frozenset(('AMS','BRU','ISE','LIS','MIL','PAR'))
TMX_VENUES=frozenset(('TOR','VAN'))
NORDIC_SOURCE='https://www.nasdaq.com/european-market-activity/trading-hours'
NORDIC_CURRENCIES={'STO':'SEK','CPH':'DKK','HEL':'EUR','ICE':'ISK'}
SIX_SOURCE='https://www.six-group.com/en/market-data/news-tools/trading-currency-holiday-calendar.html'
# SIX official Trading Calendar 2025, 2026 and Trading Guide p.38 (2027).

def days(text):return frozenset(date.fromisoformat(x) for x in text.split())

SIX_CLOSED=days('''2025-01-01 2025-01-02 2025-04-18 2025-04-21 2025-05-01 2025-05-29 2025-06-09 2025-08-01 2025-12-24 2025-12-25 2025-12-26 2025-12-31
2026-01-01 2026-01-02 2026-04-03 2026-04-06 2026-05-01 2026-05-14 2026-05-25 2026-12-24 2026-12-25 2026-12-31
2027-01-01 2027-03-26 2027-03-29 2027-05-06 2027-05-17 2027-12-24 2027-12-31''')
EURONEXT_ALL=days('''2025-01-01 2025-04-18 2025-04-21 2025-05-01 2025-12-25 2025-12-26
2026-01-01 2026-04-03 2026-04-06 2026-05-01 2026-12-25
2027-01-01 2027-03-26 2027-03-29''')
EURONEXT_DUBLIN=days('2025-05-05 2026-05-04 2026-12-28 2027-05-03 2027-12-27 2027-12-28')
EURONEXT_MILAN=days('2025-12-24 2025-12-31 2026-12-24 2026-12-31')
TMX_CLOSED=days('''2025-01-01 2025-02-17 2025-04-18 2025-05-19 2025-07-01 2025-08-04 2025-09-01 2025-10-13 2025-12-25 2025-12-26
2026-01-01 2026-02-16 2026-04-03 2026-05-18 2026-07-01 2026-08-03 2026-09-07 2026-10-12 2026-12-25 2026-12-28
2027-01-01 2027-02-15 2027-03-26 2027-05-24 2027-07-01 2027-08-02 2027-09-06 2027-10-11 2027-12-27 2027-12-28''')


NORDIC_CLOSED={
'STO':days('''2025-01-01 2025-01-06 2025-04-18 2025-04-21 2025-05-01 2025-05-29 2025-06-06 2025-06-20 2025-12-24 2025-12-25 2025-12-26 2025-12-31
2026-01-01 2026-01-06 2026-04-03 2026-04-06 2026-05-01 2026-05-14 2026-06-19 2026-12-24 2026-12-25 2026-12-31
2027-01-01 2027-01-06 2027-03-26 2027-03-29 2027-05-06 2027-06-25 2027-12-24 2027-12-31'''),
'CPH':days('''2025-01-01 2025-04-17 2025-04-18 2025-04-21 2025-05-29 2025-05-30 2025-06-05 2025-06-09 2025-12-24 2025-12-25 2025-12-26 2025-12-31
2026-01-01 2026-04-02 2026-04-03 2026-04-06 2026-05-14 2026-05-15 2026-05-25 2026-06-05 2026-12-24 2026-12-25 2026-12-31
2027-01-01 2027-03-25 2027-03-26 2027-03-29 2027-05-06 2027-05-07 2027-05-17 2027-12-24 2027-12-31'''),
'HEL':days('''2025-01-01 2025-01-06 2025-04-18 2025-04-21 2025-05-01 2025-05-29 2025-06-20 2025-12-24 2025-12-25 2025-12-26 2025-12-31
2026-01-01 2026-01-06 2026-04-03 2026-04-06 2026-05-01 2026-05-14 2026-06-19 2026-12-24 2026-12-25 2026-12-31
2027-01-01 2027-01-06 2027-03-26 2027-03-29 2027-05-06 2027-06-25 2027-12-06 2027-12-24 2027-12-31'''),
'ICE':days('''2025-01-01 2025-04-17 2025-04-18 2025-04-21 2025-04-24 2025-05-01 2025-05-29 2025-06-09 2025-06-17 2025-08-04 2025-12-24 2025-12-25 2025-12-26 2025-12-31
2026-01-01 2026-04-02 2026-04-03 2026-04-06 2026-04-23 2026-05-01 2026-05-14 2026-05-25 2026-06-17 2026-08-03 2026-12-24 2026-12-25 2026-12-31
2027-01-01 2027-03-25 2027-03-26 2027-03-29 2027-04-22 2027-05-06 2027-05-17 2027-06-17 2027-08-02 2027-12-24 2027-12-31'''),
}


def expected_sessions(venue,start,cutoff):
    if type(start) is not date or type(cutoff) is not date or not FIRST<=start<cutoff<=END:return None
    if venue in EURONEXT_VENUES:
        closed=EURONEXT_ALL | (EURONEXT_DUBLIN if venue=='ISE' else EURONEXT_MILAN if venue=='MIL' else frozenset())
    elif venue in TMX_VENUES:closed=TMX_CLOSED
    elif venue in NORDIC_CLOSED:closed=NORDIC_CLOSED[venue]
    elif venue=='EBS':closed=SIX_CLOSED
    else:return None
    return [day for n in range((cutoff-start).days) if (day:=start+timedelta(days=n)).weekday()<5 and day not in closed]


def exact_quote_calendar(bars,quote,cutoff,window=320):
    """Date check on an independently identified source response only."""
    if not isinstance(quote,Mapping) or quote.get('instrumentType')!='EQUITY':return {'state':'calendar_not_verified'}
    venue=quote.get('exchangeName');currency=quote.get('currency')
    group='euronext' if venue in EURONEXT_VENUES and currency=='EUR' else 'tmx' if venue in TMX_VENUES and currency=='CAD' else 'nordic' if NORDIC_CURRENCIES.get(venue)==currency and venue in NORDIC_CURRENCIES else 'swiss' if venue=='EBS' and currency=='CHF' else None
    if group is None or type(cutoff) is not date or not FIRST<cutoff<=END:return {'state':'calendar_not_verified'}
    try:
        observed_all=[date.fromisoformat(b['date']) for b in bars[-window:]]
        if not observed_all or observed_all[-1]<FIRST:return {'state':'known_'+group+'_sessions_incomplete'}
        start=max(FIRST,observed_all[0]); expected=expected_sessions(venue,start,cutoff)
        observed=[day for day in observed_all if day>=FIRST]
        if expected is None:return {'state':'calendar_not_verified'}
        missing=sorted(set(expected)-set(observed));extra=sorted(set(observed)-set(expected))
        return {'state':'known_'+group+'_sessions_'+('complete' if expected and observed==expected else 'incomplete'),
                'venue':venue,'currency':currency,'first':start.isoformat(),'cutoff_exclusive':cutoff.isoformat(),
                'source':EURONEXT_SOURCE if group=='euronext' else TMX_SOURCE if group=='tmx' else NORDIC_SOURCE if group=='nordic' else SIX_SOURCE,
                'expected_count':len(expected),'observed_count':len(observed),'missing':[d.isoformat() for d in missing],
                'extra':[d.isoformat() for d in extra]}
    except (ValueError,TypeError,KeyError,AttributeError):return {'state':'known_'+group+'_sessions_incomplete'}


def source_research_nordic_calendar(bars,ticker,identity,cutoff):
    """Check expected dates against exact observed discovery listing metadata.

    This is a research-only veto, not proof that the OHLCV response came
    from the reported venue. Do not apply it to canonical rows.
    """
    if not isinstance(identity,dict) or identity.get("discovery_only") is not True or identity.get("discovery_source_policy")!="nordic_primary_equity_discovery_v1":return None
    q=identity.get("source_quote")
    if (not isinstance(q,dict) or identity.get("ticker")!=ticker or q.get("ticker")!=ticker
            or q.get("quote_type")!="EQUITY" or identity.get("quote_type")!="EQUITY"
            or q.get("currency")!=identity.get("currency") or q.get("exchange") not in NORDIC_CURRENCIES
            or NORDIC_CURRENCIES[q["exchange"]]!=q.get("currency")):
        return {"state":"calendar_not_verified","scope":"research_source_listing_dates_only"}
    evidence=exact_quote_calendar(bars,{"instrumentType":"EQUITY","exchangeName":q["exchange"],"currency":q["currency"]},cutoff)
    return {**evidence,"scope":"research_source_listing_dates_only"}


def source_research_swiss_calendar(bars,ticker,identity,cutoff):
    """Swiss source-only independent date veto; never establishes canonical identity."""
    if not isinstance(identity,dict) or identity.get("discovery_only") is not True or identity.get("discovery_source_policy")!="swiss_primary_equity_discovery_v1":return None
    q=identity.get("source_quote")
    if (not isinstance(q,dict) or identity.get("ticker")!=ticker or q.get("ticker")!=ticker
            or q.get("quote_type")!="EQUITY" or identity.get("quote_type")!="EQUITY"
            or identity.get("currency")!="CHF" or q.get("currency")!="CHF" or q.get("exchange")!="EBS"):
        return {"state":"calendar_not_verified","scope":"research_source_listing_dates_only"}
    evidence=exact_quote_calendar(bars,{"instrumentType":"EQUITY","exchangeName":"EBS","currency":"CHF"},cutoff)
    return {**evidence,"scope":"research_source_listing_dates_only"}
