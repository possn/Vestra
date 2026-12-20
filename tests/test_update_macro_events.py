import importlib.util
from datetime import date
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEPS_AVAILABLE = all(importlib.util.find_spec(name) is not None for name in ('pandas', 'requests', 'lxml'))
mod = None
if DEPS_AVAILABLE:
    SPEC = importlib.util.spec_from_file_location('update_macro_events', ROOT / 'scripts' / 'update_macro_events.py')
    mod = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(mod)


class _Response:
    def __init__(self, text, status=200):
        self.text = text
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f'HTTP {self.status_code}')


class _Session:
    def __init__(self, text):
        self.text = text

    def get(self, *args, **kwargs):
        return _Response(self.text)


@unittest.skipUnless(DEPS_AVAILABLE, 'macro refresher dependencies are installed only in the dedicated workflow')
class MacroCalendarTests(unittest.TestCase):
    def test_bls_ics_extracts_only_high_signal_releases(self):
        ics = '''BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20261014T083000\nSUMMARY:Consumer Price Index for September 2026\nEND:VEVENT\nBEGIN:VEVENT\nDTSTART:20261015T083000\nSUMMARY:Producer Price Index for September 2026\nEND:VEVENT\nBEGIN:VEVENT\nDTSTART:20261002T083000\nSUMMARY:Employment Situation for September 2026\nEND:VEVENT\nBEGIN:VEVENT\nDTSTART:20261005T100000\nSUMMARY:Minor Statistical Release for September 2026\nEND:VEVENT\nEND:VCALENDAR\n'''
        events = mod.bls_events(_Session(ics))
        self.assertEqual([e['short_title'] for e in events], ['CPI EUA', 'PPI EUA', 'NFP EUA'])
        self.assertEqual(events[0]['date'], '2026-10-14')
        self.assertEqual(events[0]['time_local'], '08:30 ET')
        self.assertEqual(events[2]['importance'], 'critical')


    def test_bls_monthly_rollover_accepts_only_matching_official_release_rows(self):
        class MonthlySession:
            def __init__(self):
                self.urls = []
            def get(self, url, **kwargs):
                self.urls.append(url)
                if "/2026/" in url:
                    return _Response("<table></table>")
                return _Response("""<table>
                  <tr><td class="date-cell">Friday, January 08, 2027</td><td class="time-cell">08:30 AM</td>
                  <td class="desc-cell"><strong>Employment Situation</strong> for December 2026</td></tr>
                  <tr><td class="date-cell">Wednesday, January 13, 2027</td><td class="time-cell">01:00 PM</td>
                  <td class="desc-cell"><strong>Consumer Price Index</strong> for December 2026</td></tr>
                  <tr><td class="date-cell">Thursday, February 01, 2027</td><td class="time-cell">08:30 AM</td>
                  <td class="desc-cell"><strong>Producer Price Index</strong></td></tr>
                  <tr><td class="date-cell">Thursday, January 14, 2027</td><td class="time-cell">08:30 AM</td>
                  <td class="desc-cell"><strong>Metropolitan Employment Situation</strong></td></tr>
                </table>""")

        session = MonthlySession()
        rows = mod.bls_monthly_events(session, date(2026, 12, 19))
        self.assertEqual(len(session.urls), 2)
        self.assertEqual([(r["date"], r["short_title"], r["time_local"]) for r in rows], [
            ("2027-01-08", "NFP EUA", "08:30 ET"),
            ("2027-01-13", "CPI EUA", "13:00 ET"),
        ])
        self.assertEqual(rows[0]["source_url"], "https://www.bls.gov/schedule/2027/01_sched_list.htm")
        self.assertEqual(mod.validate_events("bls", rows, date(2026, 12, 19)), rows)

    def test_fed_parser_stops_at_next_fomc_year_heading(self):
        page = '''<html><body>
        <h4>2026 FOMC Meetings</h4>
        <div>September 15-16*</div> <div>October 27-28</div> <div>December 8-9*</div>
        <h4>2025 FOMC Meetings</h4>
        <div>September 16-17*</div> <div>October 28-29</div> <div>December 9-10*</div>
        <h4>2024 FOMC Meetings</h4>
        <div>September 17-18*</div> <div>December 17-18*</div>
        <h4>2027 FOMC Meetings</h4>
        <div>January 26-27</div> <div>March 16-17*</div>
        <p>Note: dates are tentative.</p>
        </body></html>'''
        events = mod.fed_events(_Session(page))
        pairs = [(e['date'], e['date_end']) for e in events]
        self.assertIn(('2026-09-15', '2026-09-16'), pairs)
        self.assertIn(('2026-10-27', '2026-10-28'), pairs)
        self.assertIn(('2026-12-08', '2026-12-09'), pairs)
        self.assertNotIn(('2026-09-16', '2026-09-17'), pairs,
                         'historical 2025 meetings must never be reinterpreted as 2026')
        self.assertNotIn(('2026-09-17', '2026-09-18'), pairs,
                         'historical 2024 meetings must never be reinterpreted as 2026')
        self.assertIn(('2027-01-26', '2027-01-27'), pairs)

    def test_validate_events_is_fail_closed_and_deduplicates(self):
        today = date(2026, 9, 6)
        event = {
            'date': '2026-09-16', 'title': 'FOMC', 'short_title': 'FOMC',
            'category': 'central_bank', 'region': 'EUA', 'importance': 'critical', 'source': 'fed'
        }
        valid = mod.validate_events('fed', [event, dict(event)], today)
        self.assertEqual(len(valid), 1)
        with self.assertRaises(RuntimeError):
            mod.validate_events('fed', [{**event, 'date': '2026-01-01'}], today)
        with self.assertRaises(RuntimeError):
            mod.validate_events('fed', [{**event, 'source': 'bls'}], today)

    def test_recent_history_survives_a_fresh_schedule_refresh(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        import json
        with TemporaryDirectory() as folder:
            output = Path(folder) / 'macro-events.json'
            old = {'events': [
                {'date':'2026-10-02','title':'Payrolls','short_title':'NFP EUA',
                 'category':'labour','region':'EUA','importance':'critical','source':'bls'},
                {'date':'2026-06-01','title':'Expired','short_title':'NFP EUA',
                 'category':'labour','region':'EUA','importance':'critical','source':'bls'},
                {'date':'2026-09-01','title':'Old','short_title':'NFP EUA',
                 'category':'labour','region':'EUA','importance':'critical','source':'bls'},
            ]}
            output.write_text(json.dumps(old), encoding='utf-8')
            future = {'date':'2026-10-14','title':'CPI EUA','short_title':'CPI EUA',
                      'category':'inflation','region':'EUA','importance':'high','source':'bls'}
            adapters = {source: (lambda _session, source=source: [
                {'date':'2026-11-01','title':source,'short_title':source,
                 'category':'macro','region':'EUA','importance':'high','source':source}
            ]) for source in mod.ADAPTERS}
            adapters['bls'] = lambda _session: [future]
            with patch.object(mod, 'OUTPUT', output), patch.object(mod, 'ADAPTERS', adapters), \
                 patch.object(mod, 'session', return_value=None), patch.object(mod, 'date') as fake_date:
                fake_date.today.return_value = date(2026, 10, 11)
                fake_date.fromisoformat.side_effect = date.fromisoformat
                self.assertEqual(mod.main(), 0)
            result = json.loads(output.read_text(encoding='utf-8'))
            days = {(e['date'], e['short_title']) for e in result['events']}
            self.assertIn(('2026-10-02','NFP EUA'), days)
            self.assertIn(('2026-10-14','CPI EUA'), days)
            self.assertIn(('2026-09-01','NFP EUA'), days)  # 90-day archive retains September
            self.assertNotIn(('2026-06-01','NFP EUA'), days)

    def test_source_catalog_is_official_and_complete(self):
        self.assertEqual(set(mod.ADAPTERS), {'fed', 'bls', 'bea', 'ecb', 'census'})
        for key, (_, url) in mod.SOURCES.items():
            self.assertTrue(url.startswith('https://'), key)
            self.assertIn(key if key != 'fed' else 'federalreserve', url.lower())


class MacroCalendarStaticTests(unittest.TestCase):
    def test_macro_workflow_is_single_owner_with_hourly_baseline_refresh(self):
        workflow = (ROOT / '.github' / 'workflows' / 'update-macro-events.yml').read_text(encoding='utf-8')
        dashboard_workflow = (ROOT / '.github' / 'workflows' / 'update-dashboard-feeds.yml').read_text(encoding='utf-8')
        self.assertIn('cron: "20 * * * *"', workflow)
        self.assertIn('5,15,25,35,45,55 17-20 * * 3', workflow)
        self.assertIn('PYTHONPATH=scripts python scripts/macro_calendar_transport.py', workflow)
        self.assertNotIn('macro_calendar_transport.py', dashboard_workflow)
        self.assertNotIn('enrich_macro_results.py', dashboard_workflow)
        self.assertNotIn('Publish macro calendar', dashboard_workflow)

    def test_refresher_source_declares_official_catalog_and_fail_closed_fallback(self):
        source = (ROOT / 'scripts' / 'update_macro_events.py').read_text(encoding='utf-8')
        for token in ('federalreserve.gov', 'bls.gov', 'bea.gov', 'ecb.europa.eu', 'census.gov'):
            self.assertIn(token, source)
        self.assertIn('no plausible future events', source)
        self.assertIn('refresh failed and no validated fallback exists', source)


if __name__ == '__main__':
    if not DEPS_AVAILABLE:
        print('macro calendar functional tests skipped in dependency-free historical suite')
    unittest.main(verbosity=2)
