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

    def test_monthly_official_list_uses_exact_release_names_and_year(self):
        def row(day, name, reference, time="08:30 AM"):
            return (f'<tr><td class="date-cell">{day}</td>'
                    f'<td class="time-cell">{time}</td>'
                    f'<td class="desc-cell"><strong>{name}</strong> for {reference}</td></tr>')
        jan = '<table>' + ''.join([
            row("Tuesday, January 05, 2027", "Job Openings and Labor Turnover Survey", "November 2026", "10:00 AM"),
            row("Friday, January 08, 2027", "Employment Situation", "December 2026"),
            row("Wednesday, January 13, 2027", "Consumer Price Index", "December 2026"),
            row("Thursday, January 14, 2027", "Producer Price Index", "December 2026"),
            row("Wednesday, January 13, 2027", "Real Earnings", "December 2026"),
            row("Wednesday, January 13, 2027", "Metro Employment Situation", "December 2026"),
            row("Wednesday, January 13, 2026", "Consumer Price Index", "December 2025"),
            row("Wednesday, February 03, 2027", "Consumer Price Index", "January 2027"),
        ]) + '</table>'
        from unittest.mock import patch
        with patch.object(mod, 'fetch_text', side_effect=lambda _, url: jan if '/2027/01_' in url else '<table/>'):
            rows = mod.bls_monthly_events(None, date(2026, 12, 27))
        self.assertEqual([(r['date'], r['short_title'], r['time_local']) for r in rows], [
            ('2027-01-05', 'JOLTS', '10:00 ET'),
            ('2027-01-08', 'NFP EUA', '08:30 ET'),
            ('2027-01-13', 'CPI EUA', '08:30 ET'),
            ('2027-01-14', 'PPI EUA', '08:30 ET'),
        ])
        self.assertTrue(all(r['schedule_transport'] == 'official_monthly' for r in rows))

    def test_transport_tries_monthly_after_stale_or_failed_primary(self):
        import sys
        from unittest.mock import patch
        with patch.dict(sys.modules, {'update_macro_events': mod}):
            spec = importlib.util.spec_from_file_location('macro_calendar_transport', ROOT / 'scripts' / 'macro_calendar_transport.py')
            transport = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(transport)
        fresh = {'date':'2027-01-05', 'short_title':'JOLTS', 'source':'bls'}
        stale = {**fresh, 'date':'2026-12-01'}
        for error in (False, True):
            with self.subTest(error=error), patch.object(transport, 'date') as clock, \
                 patch.object(mod, 'bls_events', side_effect=RuntimeError('403') if error else None, return_value=[stale]), \
                 patch.object(mod, 'bls_monthly_events', return_value=[fresh, fresh]) as monthly, \
                 patch.object(transport, '_bls_html_events') as annual, \
                 patch.object(transport, '_fred_bls_events') as fred:
                clock.today.return_value = date(2026, 12, 27)
                self.assertEqual(transport.bls_events(None), [fresh])
                monthly.assert_called_once_with(None, date(2026, 12, 27))
                annual.assert_not_called()
                fred.assert_not_called()
        with patch.object(transport, 'date') as clock, \
             patch.object(mod, 'bls_events', return_value=[fresh]), \
             patch.object(mod, 'bls_monthly_events') as monthly:
            clock.today.return_value = date(2026, 12, 27)
            self.assertEqual(transport.bls_events(None), [fresh])
            monthly.assert_not_called()
        # Stale and wrong-source records must not make any fallback look fresh.
        with patch.object(transport, 'date') as clock, \
             patch.object(mod, 'bls_events', return_value=[stale]), \
             patch.object(mod, 'bls_monthly_events', return_value=[stale]), \
             patch.object(transport, '_bls_html_events', return_value=[{**fresh, 'source':'bea'}]), \
             patch.object(transport, '_fred_bls_events', return_value=[stale]), \
             patch.object(transport, '_official_monthly_snapshot_events', return_value=[]):
            clock.today.return_value = date(2026, 12, 27)
            with self.assertRaisesRegex(RuntimeError, 'no usable future schedule'):
                transport.bls_events(None)

    def test_bea_explicit_schedule_year_no_implicit_rollover(self):
        def table(year, month):
            def row(title):
                return (f'<tr><td class="scheduled-date no-wrap"><div class="release-date">{month} 28</div>'
                        f'<small>8:30 AM</small></td><td class="release-title">{title}</td></tr>')
            return (f'<table id="release-schedule-table"><thead><tr><th>Year {year}</th></tr></thead><tbody>'
                    + row('GDP (Advance Estimate), 4th Quarter and Year 2026')
                    + row('Personal Income and Outlays, December 2026')
                    + row('GDP by County and Personal Income by County, 2026')
                    + '</tbody></table>')
        from unittest.mock import patch
        with patch.object(mod, 'date') as clock, patch.object(mod, 'fetch_text', side_effect=[
            table(2026, 'January'), table(2027, 'January')
        ]):
            clock.today.return_value = date(2026, 12, 27)
            clock.side_effect = date
            rows = mod.bea_events(None)
        self.assertEqual([(r['date'], r['short_title'], r['time_local']) for r in rows], [
            ('2026-01-28', 'GDP EUA', '08:30 ET'), ('2026-01-28', 'PCE EUA', '08:30 ET'),
            ('2027-01-28', 'GDP EUA', '08:30 ET'), ('2027-01-28', 'PCE EUA', '08:30 ET'),
        ])
        self.assertEqual(len(mod.validate_events('bea', rows, date(2026, 12, 27))), 2)
        with patch.object(mod, 'date') as clock, patch.object(mod, 'fetch_text', side_effect=[
            '<html/>', table(2026, 'January')
        ]):
            clock.today.return_value = date(2026, 12, 27)
            clock.side_effect = date
            self.assertEqual(mod.bea_events(None), [])

    def test_verified_official_snapshot_expiry_and_exact_provenance(self):
        from datetime import datetime, timezone
        from unittest.mock import patch
        import sys
        with patch.object(sys, 'path', [str(ROOT/'scripts'), *sys.path]):
            import macro_official_snapshot as snapshots
            url='https://www.bls.gov/schedule/2027/01_sched_list.htm'
            now=datetime(2026,12,27,13,tzinfo=timezone.utc)
            raw,captured=snapshots.read_bls_monthly_snapshot(url,now=now)
            self.assertEqual(captured,'2026-12-27T12:25:39Z')
            self.assertIn(b'January 05, 2027',raw)
            self.assertIsNone(snapshots.read_bls_monthly_snapshot(url,now=datetime(2026,12,30,13,tzinfo=timezone.utc)))
            self.assertIsNone(snapshots.read_bls_monthly_snapshot(url,now=datetime(2026,12,26,13,tzinfo=timezone.utc)))
            self.assertIsNone(snapshots.read_bls_monthly_snapshot('https://example.com/schedule/2027/01_sched_list.htm',now=now))
            from tempfile import TemporaryDirectory
            import shutil
            with TemporaryDirectory() as folder:
                root=Path(folder)
                shutil.copytree(snapshots.ROOT,root/'snapshots')
                with patch.object(snapshots,'ROOT',root/'snapshots'):
                    (snapshots.ROOT/'bls-2027-01.html.gz').write_bytes(b'corrupt')
                    self.assertIsNone(snapshots.read_bls_monthly_snapshot(url,now=now))

    def test_snapshot_schedule_status_is_not_mislabeled_fresh(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        import json
        with TemporaryDirectory() as folder:
            output=Path(folder)/'macro-events.json'
            adapters={source:(lambda _,source=source:[{'date':'2027-01-05','short_title':'test','source':source}]) for source in mod.ADAPTERS}
            adapters['bls']=lambda _:[{'date':'2027-01-05','short_title':'JOLTS','source':'bls','schedule_transport':'official_monthly_snapshot','schedule_snapshot_read_at':'2026-12-27T12:25:39Z'}]
            with patch.object(mod,'OUTPUT',output),patch.object(mod,'ADAPTERS',adapters),patch.object(mod,'session',return_value=None),patch.object(mod,'date') as clock:
                clock.today.return_value=date(2026,12,27)
                clock.fromisoformat.side_effect=date.fromisoformat
                self.assertEqual(mod.main(),0)
            status=json.loads(output.read_text())['source_status']['bls']
            self.assertEqual(status,{'state':'fallback','count':1,'transport':'official_monthly_snapshot','source_read_at':'2026-12-27T12:25:39Z'})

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
        from unittest.mock import patch
        expected_2026 = [('2026-09-15', '2026-09-16'), ('2026-10-27', '2026-10-28'),
                         ('2026-12-08', '2026-12-09')]
        expected_2027 = [('2027-01-26', '2027-01-27'), ('2027-03-16', '2027-03-17')]
        # Explicit dates make this fixture independent of CI's wall clock.
        # Also prove that January 1 includes the new year, not prior headings.
        for today, expected in [(date(2026, 12, 31), expected_2026 + expected_2027),
                                (date(2027, 1, 1), expected_2027)]:
            with self.subTest(today=today), patch.object(mod, 'date', wraps=date) as clock:
                clock.today.return_value = today
                pairs = [(e['date'], e['date_end']) for e in mod.fed_events(_Session(page))]
                self.assertEqual(pairs, expected)

    def test_fed_strategy_meeting_is_not_a_scheduled_decision(self):
        page = """<h4>2027 FOMC Meetings</h4>
        <div>January 26-27</div> <div>March 16-17*</div>
        <div>April 27-28</div> <div>June 8-9*</div>
        <div>July 27-28</div> <div>September 14-15*</div>
        <div class="row fomc-meeting"><div>October</div> <div>26-27</div>
        <div class="fomc-meeting__minutes"><p>Monetary Policy Strategy Meeting</p></div></div>
        <div>November 16-17*</div> <p>Note: meeting dates are tentative.</p>"""
        from unittest.mock import patch
        with patch.object(mod, 'date', wraps=date) as clock:
            clock.today.return_value = date(2027, 1, 1)
            rows = mod.fed_events(_Session(page))
        self.assertEqual([e['date_end'] for e in rows], [
            '2027-01-27', '2027-03-17', '2027-04-28', '2027-06-09',
            '2027-07-28', '2027-09-15', '2027-11-17',
        ])
        self.assertIn('projeções', rows[-1]['title'])

    def test_ecb_description_stays_with_its_own_date(self):
        def row(day, description):
            return f'<dt>\n{day}\n</dt>\n<dd>\n{description}\n</dd>\n'
        policy = 'Governing Council of the ECB: monetary policy meeting '
        page = '<dl>' + ''.join(row(d, desc) for d, desc in [
            ('21/07/2027', policy + '(Day 1)'), ('22/07/2027', policy + '(Day 2)'),
            ('08/09/2027', policy + '(Day 1)'), ('09/09/2027', policy + '(Day 2)'),
            ('24/11/2027', 'Governing Council of the ECB: non-monetary policy meeting (Day 2)'),
            ('25/11/2027', 'General Council meeting of the ECB'),
            ('15/12/2027', policy + '(Day 1)'), ('16/12/2027', policy + '(Day 2)'),
            ('02/02/2028', policy + '(Day 1)'), ('03/02/2028', policy + '(Day 2)'),
            ('11/10/2028', policy + 'in Frankfurt'), ('12/10/2028', policy + '(Day 2)'),
            ('07/12/2028', policy + '(Day 2)'),
        ]) + '</dl>'
        rows = mod.ecb_events(_Session(page))
        self.assertEqual([(r['date'], r.get('date_end')) for r in rows], [
            ('2027-07-21', '2027-07-22'), ('2027-09-08', '2027-09-09'),
            ('2027-12-15', '2027-12-16'), ('2028-02-02', '2028-02-03'),
            ('2028-10-11', '2028-10-12'), ('2028-12-07', None),
        ])
        self.assertNotIn('meeting_start', rows[-1])
        self.assertEqual(rows[-1]['title'], 'BCE · decisão de política monetária')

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
    def test_calendar_only_pr_does_not_depend_on_live_fred_match(self):
        spec = importlib.util.spec_from_file_location('macro_pr_live_proof', ROOT / 'scripts' / 'macro_pr_live_proof.py')
        scope = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scope)
        self.assertFalse(scope.requires_fred_live_proof(['tests/test_update_macro_events.py']))
        self.assertFalse(scope.requires_fred_live_proof(['tests/test_update_macro_events.py', '.github/workflows/update-macro-events.yml', 'scripts/macro_pr_live_proof.py']))
        for path in ('scripts/update_macro_events.py', 'scripts/macro_calendar_transport.py',
                     'scripts/enrich_macro_results_fred.py', 'tests/test_enrich_macro_results_fred.py',
                     'scripts/requirements-macro.txt', 'data/macro-events.json', 'unrecognized/path'):
            with self.subTest(path=path):
                self.assertTrue(scope.requires_fred_live_proof(['tests/test_update_macro_events.py', path]))
        self.assertTrue(scope.requires_fred_live_proof([]))
        workflow = (ROOT / '.github' / 'workflows' / 'update-macro-events.yml').read_text(encoding='utf-8')
        self.assertIn('git diff --name-only --no-renames -z "$PR_BASE_SHA" HEAD', workflow)
        self.assertIn("steps.fred_scope.outputs.required != 'false'", workflow)
        self.assertIn("github.event_name == 'pull_request' && '1' || '0'", workflow)

    def test_source_specific_fed_scope_retains_strict_fred_gate(self):
        spec = importlib.util.spec_from_file_location('macro_pr_live_proof', ROOT / 'scripts' / 'macro_pr_live_proof.py')
        scope = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scope)
        before = 'def bls_events(s):\n    return []\n\ndef fed_events(s):\n    return []\n'
        after = before.replace('def fed_events(s):\n    return []', 'def fed_events(s):\n    return [1]')
        paths = [scope.PARSER, scope.FED_PROOF, 'tests/test_update_macro_events.py',
                 'scripts/macro_pr_live_proof.py', '.github/workflows/update-macro-events.yml']
        self.assertEqual(scope.proof_scope(paths, before, after), 'fed')
        self.assertFalse(scope.requires_fred_live_proof(paths, before, after))
        for changed in (after.replace('def bls_events(s):\n    return []', 'def bls_events(s):\n    return [2]'),
                        'import os\n' + after, after.replace('def fed_events(s):', 'def fed_events(s=None):'),
                        after + '\ninvalid(', before, None):
            with self.subTest(changed=changed):
                self.assertEqual(scope.proof_scope(paths, before, changed), 'fred')
        for path in ('scripts/enrich_macro_results_fred.py', 'data/macro-events.json',
                     'scripts/requirements-macro.txt', 'unrecognized/path'):
            self.assertEqual(scope.proof_scope(paths + [path], before, after), 'fred')
        self.assertEqual(scope.proof_scope([scope.FED_PROOF], before, after), 'fred')
        workflow = (ROOT / '.github' / 'workflows' / 'update-macro-events.yml').read_text(encoding='utf-8')
        self.assertIn("steps.fred_scope.outputs.scope == 'fed'", workflow)
        self.assertIn('PYTHONPATH=scripts python scripts/check_fed_calendar_live.py', workflow)

    def test_ecb_scope_does_not_exempt_mixed_or_unknown_production_changes(self):
        spec = importlib.util.spec_from_file_location('macro_pr_live_proof', ROOT / 'scripts' / 'macro_pr_live_proof.py')
        scope = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scope)
        before = 'def fed_events(s):\n    return []\n\ndef ecb_events(s):\n    return []\n'
        after = before.replace('def ecb_events(s):\n    return []', 'def ecb_events(s):\n    return [1]')
        paths = [scope.PARSER, scope.ECB_PROOF, 'tests/test_update_macro_events.py',
                 'scripts/macro_pr_live_proof.py', '.github/workflows/update-macro-events.yml']
        self.assertEqual(scope.proof_scope(paths, before, after), 'ecb')
        for changed in (after.replace('def fed_events(s):\n    return []', 'def fed_events(s):\n    return [2]'),
                        'import os\n' + after, after.replace('def ecb_events(s):', 'def ecb_events(s=None):'),
                        after + '\ninvalid(', before, None):
            self.assertEqual(scope.proof_scope(paths, before, changed), 'fred')
        for path in (scope.FED_PROOF, 'scripts/enrich_macro_results_fred.py', 'data/macro-events.json',
                     'scripts/requirements-macro.txt', 'unrecognized/path'):
            self.assertEqual(scope.proof_scope(paths + [path], before, after), 'fred')
        self.assertEqual(scope.proof_scope([scope.ECB_PROOF], before, after), 'fred')
        workflow = (ROOT / '.github' / 'workflows' / 'update-macro-events.yml').read_text(encoding='utf-8')
        self.assertIn("steps.fred_scope.outputs.scope == 'ecb'", workflow)
        self.assertIn('PYTHONPATH=scripts python scripts/check_ecb_calendar_live.py', workflow)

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
