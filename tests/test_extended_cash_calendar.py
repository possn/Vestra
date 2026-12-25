import sys,unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import extended_cash_calendar as m
class CashSessions(unittest.TestCase):
    def test_december_venue_dates(self):
        f=date(2026,12,24);end=date(2026,12,30)
        self.assertEqual(m.expected_sessions('PAR',f,end),[f,date(2026,12,28),date(2026,12,29)])
        self.assertEqual(m.expected_sessions('MIL',f,end),[date(2026,12,28),date(2026,12,29)])
        self.assertEqual(m.expected_sessions('ISE',f,end),[f,date(2026,12,29)])
        self.assertEqual(m.expected_sessions('TOR',f,end),[f,date(2026,12,29)])
    def test_halfdays_and_venue_calendar_differences(self):
        self.assertEqual(m.expected_sessions('MIL',date(2027,12,24),date(2027,12,25)),[date(2027,12,24)])
        self.assertEqual(m.expected_sessions('VAN',date(2026,11,26),date(2026,11,27)),[date(2026,11,26)])
        self.assertIsNone(m.expected_sessions('LSE',date(2026,1,1),date(2026,12,25)))
        self.assertIsNone(m.expected_sessions('TOR',date(2026,1,1),date(2028,1,2)))
    def test_exact_quote_and_missing_latest_middle(self):
        start=date(2026,12,21);end=date(2026,12,25);q={'instrumentType':'EQUITY','exchangeName':'LIS','currency':'EUR'}
        bars=[{'date':d.isoformat()} for d in m.expected_sessions('LIS',start,end)]
        self.assertEqual(m.exact_quote_calendar(bars,q,end)['state'],'known_euronext_sessions_complete')
        self.assertEqual(m.exact_quote_calendar(bars[:-1],q,end)['missing'],['2026-12-24'])
        self.assertEqual(m.exact_quote_calendar(bars[:1]+bars[2:],q,end)['missing'],['2026-12-22'])
        self.assertEqual(m.exact_quote_calendar(bars,q|{'currency':'USD'},end)['state'],'calendar_not_verified')
        self.assertEqual(m.exact_quote_calendar(bars+[bars[-1]],q,end)['state'],'known_euronext_sessions_incomplete')
if __name__=='__main__':unittest.main()

class IndependentCalendarVeto(unittest.TestCase):
    def test_exact_quote_missing_session_vetoes_independent_stage(self):
        from datetime import datetime,timezone
        from refresh_prebreakout_scanner import independent_long_stage_capture
        closed=[{'date':d.isoformat()} for d in m.expected_sessions('LIS',date(2026,12,21),date(2026,12,24))]
        q={'symbol':'ABC.LS','exchangeName':'LIS','currency':'EUR','instrumentType':'EQUITY'}
        record={'ticker':'ABC.LS','currency':'EUR','quote_type':'EQUITY','source_quote':{'ticker':'ABC.LS','exchange':'LIS','currency':'EUR','quote_type':'EQUITY'}}
        row={'ticker':'ABC.LS','last_session':'2026-12-23'};now=datetime(2026,12,25,tzinfo=timezone.utc)
        observed={'closed':closed,'quote':q,'adjusted':closed}
        result=independent_long_stage_capture(observed,row,record,{},None,now)
        self.assertEqual(result['status'],'known_euronext_sessions_incomplete')
        self.assertEqual(result['extended_calendar_evidence']['missing'],['2026-12-24'])
        self.assertTrue(result['no_eligibility_effect'])
        bad=record|{'source_quote':record['source_quote']|{'exchange':'PAR'}}
        self.assertEqual(independent_long_stage_capture(observed,row,bad,{},None,now)['status'],'source_quote_identity_mismatch')
