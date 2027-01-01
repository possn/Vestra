"""Live, independent DOM proof for the official Fed strategy-only classification."""
from datetime import date
import re
from lxml import html
import update_macro_events as calendar
from enrich_policy_decisions import normalize_decision_days


def prove(page, today):
    tree = html.fromstring(page)
    expected = set()
    excluded = set()
    observed_years = set()
    for heading in tree.xpath('//div[contains(concat(" ",normalize-space(@class)," ")," panel-heading ")]'):
        match = re.fullmatch(r"(\d{4}) FOMC Meetings", ' '.join(heading.text_content().split()))
        if not match or not today.year <= int(match[1]) < today.year + 3:
            continue
        year = int(match[1])
        observed_years.add(year)
        for row in heading.getparent().xpath('./div[contains(concat(" ",normalize-space(@class)," ")," fomc-meeting ")]'):
            month = row.xpath('./div[contains(concat(" ",normalize-space(@class)," ")," fomc-meeting__month ")]')
            dates = row.xpath('./div[contains(concat(" ",normalize-space(@class)," ")," fomc-meeting__date ")]')
            if len(month) != 1 or len(dates) != 1:
                raise ValueError("unrecognized official meeting row")
            name = ' '.join(month[0].text_content().split())
            span = ' '.join(dates[0].text_content().split())
            pair = re.fullmatch(r'(\d{1,2})-(\d{1,2})\*?', span)
            if not pair or name not in calendar.MONTHS:
                raise ValueError(f"unrecognized official date range: {year} {name} {span}")
            start = date(year, calendar.MONTHS[name], int(pair[1])).isoformat()
            end = date(year, calendar.MONTHS[name], int(pair[2])).isoformat()
            strategy = any(' '.join(p.text_content().split()).casefold() == 'monetary policy strategy meeting' for p in row.xpath('.//p'))
            (excluded if strategy else expected).add((start, end))
    if today.year not in observed_years or not expected or not excluded:
        raise ValueError('official calendar lacks the expected strategy-only source evidence')
    # Run the real parser on the same response, never a second fetch.
    class Response:
        text = page
        def raise_for_status(self):
            pass
    class Session:
        def get(self, url, **kwargs):
            if url != calendar.SOURCES['fed'][1]:
                raise ValueError('unexpected source')
            return Response()
    rows = calendar.fed_events(Session())
    actual = {(r['date'], r['date_end']) for r in rows}
    if actual != expected or actual & excluded or len(actual) != len(rows):
        raise ValueError(f'Fed parse mismatch: missing={expected-actual}, extra={actual-expected}')
    payload = {'events': rows}
    normalize_decision_days(payload)
    if {r['date'] for r in rows} != {end for _, end in expected}:
        raise ValueError('policy decision date mismatch')
    if any(r.get('time_local') != '2:00 PM ET' for r in rows):
        raise ValueError('unexpected decision time')
    print(f'Official Fed live proof: {len(expected)} ordinary decisions; {len(excluded)} strategy-only meetings excluded')
    print('Ordinary decision days:', ', '.join(sorted(end for _, end in expected)))


if __name__ == '__main__':
    prove(calendar.fetch_text(calendar.session(), calendar.SOURCES['fed'][1]), date.today())
