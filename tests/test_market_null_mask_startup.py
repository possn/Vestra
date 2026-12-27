import sys,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import build_market_shards as m
class NullMaskCodec(unittest.TestCase):
    def test_lossless_dense_nulls_dictionary_and_false_zero(self):
        p={'schema_version':521,'layout':'field_rows_v2','fields':[f'f{i}' for i in range(135)],'string_dictionaries':{'0':['EQUITY','ETF']},'rows':[[0,False,0]+[None]*131+['x'],[1,None,''],[]]*30}
        packed=m.pack_null_mask_payload(p);self.assertEqual(packed['layout'],'field_rows_v3')
        self.assertEqual(m.unpack_index_payload(p),m.unpack_index_payload(packed))
        self.assertLess(len(json.dumps(packed,separators=(',',':'))),len(json.dumps(p,separators=(',',':'))))
    def test_no_trailing_null_semantic_change(self):
        p={'layout':'field_rows_v1','fields':['x','y'],'rows':[[1,None]]};self.assertIs(m.pack_null_mask_payload(p),p)
    def test_legacy_budget_scales_only_with_rows_and_keeps_absolute_cap(self):
        self.assertEqual(m.legacy_index_hard_budget(2000),9_000_000)
        # 27 December production build: 4,124 rows, previously blocked.
        self.assertGreater(m.legacy_index_hard_budget(4124),9_228_986)
        self.assertEqual(m.legacy_index_hard_budget(4124),10_310_000)
        self.assertEqual(m.legacy_index_hard_budget(10000),12_000_000)
        self.assertEqual(m.MAX_COLUMNAR_BYTES,2_250_000)
        self.assertEqual(m.MAX_INDEX_RATIO,.15)

    def test_malformed_masks_fail_closed(self):
        p={'layout':'field_rows_v3','fields':['a','b'],'string_dictionaries':{},'rows':[]}
        for row in (['01'],['01',None],['00'],['80','outside'],['01','one','extra'],['zz',1],['0100','one']):
            with self.assertRaises(ValueError):m.unpack_index_payload(p|{'rows':[row]})
if __name__=='__main__':unittest.main()
