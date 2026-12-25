from datetime import datetime,timezone
from io import BytesIO
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import prebreakout_priority_universe as p
NOW=datetime(2026,12,25,tzinfo=timezone.utc)

def sheet(date='23-Dec-2026',extra=()):
    import openpyxl
    book=openpyxl.Workbook();w=book.active;w.title='holdings'
    for r in [('Fund Name:','State Street SPDR S&P 500 ETF Trust'),('Ticker Symbol:','SPY'),('Holdings:','As of '+date),(),('Name','Ticker','Identifier','SEDOL','Weight','Sector','Shares Held','Local Currency')]:w.append(r)
    for i in range(500):
        ticker='X'+''.join(chr(65+n) for n in (i//676,(i//26)%26,i%26))
        w.append(['Issuer '+ticker,ticker,'000000001','-',.2,'-',100,'USD'])
    for r in extra:w.append(r)
    b=BytesIO();book.save(b);return b.getvalue()

def us(name,venue='NMS',currency='USD',typ='EQUITY'):
    return {'ticker':name,'exchange':venue,'source_quote':{'ticker':name,'exchange':venue,'currency':currency,'quote_type':typ}}

class FocusTests(unittest.TestCase):
    def test_spy_proxy_not_cash_or_merger_receivables(self):
        raw=sheet(extra=[('Cash','-',None,None,1,'-',100,'USD'),('Contingent','2602335D','123456789','-',.00001,'-',30,'USD'),('Class B','BRK.B','084670702','-',1,'-',20,'USD')])
        d=p.parse_spy(raw,NOW);self.assertEqual(d['as_of'],'2026-12-23');self.assertEqual(len(d['tickers']),501);self.assertIn('BRK-B',d['tickers']);self.assertNotIn('-',d['tickers'])
        with self.assertRaises(ValueError):p.parse_spy(sheet(date='01-Dec-2026'),NOW)
        with self.assertRaises(ValueError):p.parse_spy(sheet(extra=[('Duplicate','XAAA','000000001','-',1,'-',20,'USD')]),NOW)
    def test_exact_nasdaq_and_overlap_proof(self):
        source={'policy':p.US_SOURCE,'rows':[us('NVDA'),us('ABC','NCM'),us('XYZ','NGM'),us('NYSE','NYQ'),us('BAD','NMS','EUR'),us('ETF','NMS','USD','ETF')]}
        spy={'status':'observed','tickers':['NVDA','NYSE','MISSING']}
        a=p.priority_proof(spy,source,{'NVDA','NYSE'},{'ABC','XYZ','OTHER'})
        self.assertEqual(a['union_observed'],5);self.assertEqual(a['priority_research_tickers'],['ABC','XYZ'])
        self.assertEqual(a['spy']['uncovered'],['MISSING']);self.assertEqual(a['nasdaq']['observed_count'],3)
        self.assertEqual(a['nasdaq']['additional_research'],2)
    def test_unknown_spy_does_not_remove_nasdaq(self):
        a=p.priority_proof({'status':'unavailable'},{'policy':p.US_SOURCE,'rows':[us('ABC')]},set(),{'ABC','OTHER'})
        self.assertEqual(a['spy']['status'],'unavailable');self.assertIsNone(a['union_observed']);self.assertEqual(a['priority_research_tickers'],['ABC'])
    def test_all_members_retained_with_priority_first(self):
        names={f'T{i:04d}' for i in range(2630)};focus=sorted(names)[:797]
        parts=p.partition_roster(names,focus)
        self.assertEqual([(i['lane'],len(i['tickers'])) for i in parts],[('priority',399),('priority',398),('complement',459),('complement',458),('complement',458),('complement',458)])
        flat=[t for part in parts for t in part['tickers']];self.assertEqual(len(flat),len(set(flat)));self.assertEqual(set(flat),names)
        self.assertEqual(set(flat[:797]),set(focus));self.assertTrue(all(i['lane']=='complement' for i in p.partition_roster(names,[])))
        with self.assertRaises(ValueError):p.partition_roster(names,['NOT_PRESENT'])
if __name__=='__main__':unittest.main()
