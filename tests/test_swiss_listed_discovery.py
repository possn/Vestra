from datetime import datetime,date,timezone
from pathlib import Path
import json,sys,unittest,math
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import swiss_listed_discovery as s
from expanded_discovery_preview import research_index,verified_source_cap
from extended_cash_calendar import exact_quote_calendar,source_research_swiss_calendar,expected_sessions

NOW=datetime(2026,12,25,21,tzinfo=timezone.utc)
FX=b'<exchangerates author="Danmarks Nationalbank" refcur="DKK"><dailyrates id="2026-12-23"><currency code="CHF" rate="808.26"/><currency code="USD" rate="700.09"/></dailyrates></exchangerates>'

def official(symbol='ABBN',company='ABB Ltd',isin='CH0012221716'):
    return {'valorSymbol':symbol,'company':company,'isin':isin,'primaryListing':True,'country':'CH','tradingCurrency':'CHF','tradingPlatform':'XSWX','classOfShareCode':'RS','regulatoryStandard':'International Reporting Standard','firstListingDate':20010409,'lastListingDate':99991231}

def quote():return {'symbol':'ABBN.SW','longName':'ABB Ltd','shortName':'ABB N','exchange':'EBS','currency':'CHF','quoteType':'EQUITY','marketCap':500e6,'regularMarketPrice':50,'sharesOutstanding':10e6}

class SwissTest(unittest.TestCase):
    def test_exact_official_primary_filters(self):
        rows=[official('T'+str(i),'Issuer '+str(i)) for i in range(101)]+[official()]
        for k,v in [('primaryListing',False),('country','US'),('tradingCurrency','EUR'),('tradingPlatform','XETR'),('lastListingDate',20261201),('classOfShareCode','PC'),('regulatoryStandard','Standard for Investment Companies')]:rows.append({**official('INVALID'+str(len(rows))),k:v})
        raw=json.dumps({'status':'Ok','totalCount':len(rows),'itemList':rows}).encode()
        selected,active,c=s.parse_source(raw,NOW);self.assertEqual(len(selected),102);self.assertEqual(len(active),104);self.assertEqual(c['ordinary_share_class'],102)
        with self.assertRaises(ValueError):s.parse_source(json.dumps({'status':'Ok','totalCount':len(rows)+1,'itemList':rows}).encode(),NOW)
    def test_fx_and_units_and_research_only(self):
        fx=s.parse_fx(FX,NOW);row={'ticker':'ABBN.SW','official_issuer':'ABB Ltd','isin':'CH0012221716','exchange':'EBS','currency':'CHF'}
        rows,_=s.verified_matches([row],[row],[quote()],fx,{'stocks':[]});self.assertEqual(len(rows),1)
        q=rows[0]['source_quote'];source={'policy':s.POLICY,'rows':rows,'fx':fx}
        self.assertTrue(math.isclose(verified_source_cap(q,source,NOW)[0],500e6*808.26/700.09,rel_tol=1e-12))
        self.assertIsNone(verified_source_cap({**q,'observed_price':5000},source,NOW));self.assertIsNone(verified_source_cap({**q,'currency':'EUR'},source,NOW))
        self.assertIsNone(verified_source_cap(q,{**source,'fx':{**fx,'dkk_per_100':{'CHF':80,'USD':700.09}}},NOW))
        i=research_index({'stocks':[]},[source],NOW);self.assertEqual(i['stocks'][0]['region'],'Switzerland');self.assertTrue(i['stocks'][0]['discovery_only']);self.assertIsNone(i['stocks'][0]['score'])
        self.assertEqual(len(research_index({'stocks':[{'ticker':'ABBN.SW','name':'ABB Ltd','quote_type':'EQUITY','currency':'CHF','market_cap':500e6}]},[source],NOW)['stocks']),0)
        with self.assertRaises(ValueError):s.parse_fx(FX,NOW.replace(day=31))
    def test_duplicate_identity_and_wrong_venue(self):
        fx=s.parse_fx(FX,NOW);r={'ticker':'ABBN.SW','official_issuer':'ABB Ltd','isin':'CH0012221716','exchange':'EBS','currency':'CHF'}
        for rs,qs in [([r,r],[quote()]),([r,{**r,'ticker':'ALT.SW'}],[quote()]),([r],[{**quote(),'longName':'Other','shortName':'Other'}]),([r],[{**quote(),'exchange':'XETR'}])]:
            self.assertEqual(s.verified_matches(rs,rs,qs,fx,{'stocks':[]})[0],[])
        self.assertEqual(s.verified_matches([r],[r,{**r,'ticker':'ALT.SW'}],[quote()],fx,{'stocks':[{'ticker':'ALT.SW'}]})[0],[])
    def test_six_calendar_exact_source_only(self):
        self.assertEqual(expected_sessions('EBS',date(2026,12,23),date(2026,12,26)),[date(2026,12,23)])
        self.assertEqual(expected_sessions('EBS',date(2027,3,25),date(2027,3,30)),[date(2027,3,25)])
        bars=[{'date':'2026-12-21'},{'date':'2026-12-22'},{'date':'2026-12-23'}];cut=date(2026,12,25)
        q={'ticker':'ABBN.SW','currency':'CHF','exchange':'EBS','quote_type':'EQUITY'};identity={**q,'discovery_only':True,'discovery_source_policy':s.POLICY,'source_quote':q}
        self.assertEqual(source_research_swiss_calendar(bars,'ABBN.SW',identity,cut)['state'],'known_swiss_sessions_complete')
        self.assertEqual(source_research_swiss_calendar(bars[::2],'ABBN.SW',identity,cut)['state'],'known_swiss_sessions_incomplete')
        self.assertIsNone(source_research_swiss_calendar(bars,'ABBN.SW',{**identity,'discovery_only':False},cut))
        self.assertEqual(exact_quote_calendar(bars,{'instrumentType':'EQUITY','exchangeName':'EBS','currency':'EUR'},cut)['state'],'calendar_not_verified')
if __name__=='__main__':unittest.main()
