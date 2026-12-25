import json,subprocess,tempfile,unittest,sys,ast
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import check_staged_data_blob_budget as m
class MarketBlobBudgetTests(unittest.TestCase):
    def test_lossless_serialization_in_both_postprocessing_writers(self):
        payload={'stocks':[{'ticker':'EX','name':'Ação é útil','price':1.234567890123,'nested':[None,True,0,'a  b\n c']}],'unknown':None}
        pretty=json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)
        compact=json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False)
        self.assertEqual(json.loads(pretty),json.loads(compact))
        self.assertLess(len(compact.encode()),len(pretty.encode()))
        for name in ('normalize_market_provenance.py','postprocess_market.py'):
            text=(ROOT/'scripts'/name).read_text()
            self.assertIn('ensure_ascii=False, separators=(",", ":"), allow_nan=False',text)
            self.assertNotIn('ensure_ascii=False, indent=2, allow_nan=False',text)
    def test_exact_staged_blob_not_worktree(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);subprocess.run(['git','init','-q',d],check=True)
            (root/'data').mkdir();p=root/'data'/'stocks with space.json';p.write_bytes(b'a'*20)
            subprocess.run(['git','-C',d,'add','data/'],check=True);p.write_bytes(b'b')
            (root/'unrelated').write_bytes(b'x'*100);subprocess.run(['git','-C',d,'add','unrelated'],check=True)
            self.assertEqual(m.check_staged_data(d,limit=20)['oversized'],[('data/stocks with space.json',20)])
            self.assertEqual(m.check_staged_data(d,limit=21)['oversized'],[])
            self.assertEqual(m.check_staged_data(d,limit=21)['checked'],1)
    def test_workflow_checks_before_commit(self):
        flow=(ROOT/'.github/workflows/update-market-data.yml').read_text();step=flow.split('name: Publish validated market data',1)[1].split('name: Persist blocked-build diagnostics',1)[0]
        self.assertLess(step.index('git add data/'),step.index('python scripts/check_staged_data_blob_budget.py'))
        self.assertLess(step.index('python scripts/check_staged_data_blob_budget.py'),step.index('git commit'))
if __name__=='__main__':unittest.main()
