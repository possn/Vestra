import sys,unittest
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import nordic_listed_discovery as m
NOW=datetime(2026,12,25,tzinfo=timezone.utc)
FX=b'''<exchangerates author="Danmarks Nationalbank" refcur="DKK"><dailyrates id="2026-12-23"><currency code="USD" rate="700"/><currency code="EUR" rate="750"/><currency code="SEK" rate="70"/><currency code="ISK" rate="5.5"/></dailyrates></exchangerates>'''
class NordicDiscovery(unittest.TestCase):
    def test_same_reference_fx_units(self):
        x=m.parse_fx(FX,NOW); self.assertAlmostEqual(x['usd_per_native']['DKK'],1/7); self.assertAlmostEqual(x['usd_per_native']['SEK'],.1)
        with self.assertRaises(ValueError):m.parse_fx(FX.replace(b'2026-12-23',b'2026-12-01'),NOW)
    def test_exact_source_and_provider_identity_and_cap(self):
        r={'ticker':'TEST-B.ST','issuer':'TEST','official_issuer':'Test AB','instrument_name':'Test AB ser. B','exchange':'STO','currency':'SEK','reported_turnover':8}
        p={'symbol':'TEST-B.ST','exchange':'STO','currency':'SEK','quoteType':'EQUITY','longName':'Test AB (publ)','regularMarketPrice':100,'sharesOutstanding':50_000_000,'marketCap':5_000_000_000}
        x,rejected=m.verified_matches([r],[p],m.parse_fx(FX,NOW),{'stocks':[]});self.assertEqual(len(x),1);self.assertEqual(x[0]['source_quote']['observed_cap_usd'],500_000_000)
        for bad in [p|{'marketCap':5e11},p|{'currency':'DKK'},p|{'longName':'Different issuer'},p|{'quoteType':'ETF'}]:self.assertEqual(m.verified_matches([r],[bad],m.parse_fx(FX,NOW),{'stocks':[]})[0],[])
        other=r|{'ticker':'TEST-A.ST'};self.assertEqual(m.verified_matches([r,other],[p],m.parse_fx(FX,NOW),{'stocks':[{'ticker':'TEST-A.ST'}]})[0],[])
    def test_pinned_month_stale_fails_before_book_import(self):
        with self.assertRaisesRegex(ValueError,'expired'):m.report_rows(b'', 'main',m.REPORTS['main'],datetime(2027,2,1,tzinfo=timezone.utc))
    def test_expanded_preview_preserves_verified_usd_not_native_cap(self):
        import expanded_discovery_preview as preview
        r={'ticker':'TEST-B.ST','issuer':'TEST','official_issuer':'Test AB','instrument_name':'Test AB ser. B','exchange':'STO','currency':'SEK','reported_turnover':8}
        p={'symbol':'TEST-B.ST','exchange':'STO','currency':'SEK','quoteType':'EQUITY','longName':'Test AB (publ)','regularMarketPrice':100,'sharesOutstanding':50_000_000,'marketCap':5_000_000_000}
        fx=m.parse_fx(FX,NOW);rows,_=m.verified_matches([r],[p],fx,{'stocks':[]}); source={'policy':m.POLICY,'rows':rows,'fx':fx}
        result=preview.research_index({'stocks':[]},[source],NOW);self.assertEqual(result['stocks'][0]['market_cap'],500_000_000)
        q=rows[0]['source_quote']; self.assertIsNone(preview.verified_source_cap(q|{'observed_cap_usd':50_000_000_000},source,NOW))
        self.assertIsNone(preview.verified_source_cap(q,source|{'fx':fx|{'reference_date':'2026-12-01'}},NOW))
    def test_calendar_veto_is_research_only_and_exact_venue_dates(self):
        from datetime import date
        from extended_cash_calendar import expected_sessions,source_research_nordic_calendar
        i={'ticker':'TEST.CO','discovery_only':True,'quote_type':'EQUITY','currency':'DKK','discovery_source_policy':m.POLICY,'source_quote':{'ticker':'TEST.CO','exchange':'CPH','quote_type':'EQUITY','currency':'DKK'}}
        start=date(2026,3,19);cutoff=date(2026,3,27)
        dates=expected_sessions('CPH',start,cutoff);self.assertIn(date(2026,3,23),dates)
        bars=[{'date':d.isoformat()} for d in dates if d!=date(2026,3,23)]
        x=source_research_nordic_calendar(bars,'TEST.CO',i,cutoff);self.assertEqual(x['state'],'known_nordic_sessions_incomplete');self.assertEqual(x['missing'],['2026-03-23'])
        self.assertIsNone(source_research_nordic_calendar(bars,'TEST.CO',i|{'discovery_only':False},cutoff))
        self.assertEqual(source_research_nordic_calendar(bars,'TEST.CO',i|{'source_quote':i['source_quote']|{'exchange':'STO'}},cutoff)['state'],'calendar_not_verified')
        self.assertIn(date(2026,4,2),expected_sessions('STO',date(2026,4,1),date(2026,4,4)))
        self.assertNotIn(date(2026,4,2),expected_sessions('ICE',date(2026,4,1),date(2026,4,4)))
if __name__=='__main__':unittest.main()
