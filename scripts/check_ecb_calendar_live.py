"""Independent same-response proof of official ECB dates and meeting starts."""
from datetime import datetime
import re
from lxml import html
import update_macro_events as calendar
from enrich_policy_decisions import normalize_decision_days


def prove(page):
    # Independent flattened date-boundary parsing, not the production DOM
    # dt/dd traversal. Dates and descriptions cannot spill into adjacent rows.
    text = '\n'.join(line.strip() for line in html.fromstring(page).text_content().splitlines() if line.strip())
    chunks = re.split(r'^([0-9]{2}/[0-9]{2}/[0-9]{4})$', text, flags=re.M)
    expected = {}
    prior = None
    for day, description in zip(chunks[1::2], chunks[2::2]):
        d = datetime.strptime(day, '%d/%m/%Y').date()
        desc = ' '.join(description.lower().split())
        if ('governing council' not in desc or 'monetary policy meeting' not in desc
                or 'non-monetary policy meeting' in desc):
            prior = None
            continue
        if 'day 2' not in desc:
            prior = d
            continue
        if d.isoformat() in expected:
            raise ValueError(f'duplicate official ECB decision {d}')
        expected[d.isoformat()] = prior.isoformat() if prior and 0 < (d - prior).days <= 2 else None
        prior = None
    if not expected:
        raise ValueError('no official ECB decision dates')
    class Response:
        text = page
        def raise_for_status(self):
            pass
    class Session:
        def get(self, url, **kwargs):
            if url != calendar.SOURCES['ecb'][1]:
                raise ValueError('unexpected ECB source')
            return Response()
    rows = calendar.ecb_events(Session())
    normalize_decision_days({'events': rows})
    actual = {r['date']: r.get('meeting_start') for r in rows}
    if actual != expected or len(actual) != len(rows):
        raise ValueError(f'ECB parse mismatch: missing={expected.keys()-actual.keys()}, extra={actual.keys()-expected.keys()}, meeting_start_conflicts={[k for k in expected.keys() & actual.keys() if expected[k]!=actual[k]]}')
    if any(r.get('time_local') != '14:15 CET' for r in rows):
        raise ValueError('unexpected normalized ECB decision time')
    print(f'Official ECB live proof: {len(expected)} decisions, with row-bounded starts')
    print('ECB decision dates:', ', '.join(sorted(expected)))


if __name__ == '__main__':
    prove(calendar.fetch_text(calendar.session(), calendar.SOURCES['ecb'][1]))
