import copy,json,sys,unittest,math
from datetime import date,timedelta,datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_structural_cycle import local_base_evidence,local_base_watch_valid,bme_local_session_integrity,ignition_anchor
import test_publish_daily_geometry_watch as publish_fixture
from publish_daily_geometry_watch import aggregate
ROW=json.loads((Path(__file__).parent/"fixtures/local-base-watch.json").read_text())
class LocalBaseTest(unittest.TestCase):
    def test_prepared_watch_fail_closed(self):
        self.assertTrue(local_base_watch_valid(ROW))
        for key,value in (("session_integrity","calendar_not_verified"),("usd_turnover20",0),
                          ("same_session_pivot_evidence",{"state":"pivot_touched_or_breached","session":"2026-12-25"})):
            r={**ROW,key:value};self.assertFalse(local_base_watch_valid(r))
        for key,value in (("initial_cycle_context_state","continuation"),("anchor_verified",False),("anchor_sha256","x"*64)):
            r=copy.deepcopy(ROW);r["long_context"][key]=value;self.assertFalse(local_base_watch_valid(r))
        r=copy.deepcopy(ROW);r["local_base_evidence"]["pivot"]=100;self.assertFalse(local_base_watch_valid(r))
    def test_local_cap_frozen_before_both_transitions(self):
        c=[100+7*math.sin(2*math.pi*i/30) for i in range(310)]+[102,103,104,105,105]
        b=[dict(date=(date(2024,1,1)+timedelta(days=i)).isoformat(),close=x,high=x+.2,low=x-.2,volume=100_000.) for i,x in enumerate(c)]
        s={"last_session":b[-1]["date"],"first_transition_session":b[310]["date"],"anchor_sha256":ignition_anchor(b[-257:])}
        l=local_base_evidence(b,s);self.assertIsNotNone(l)
        self.assertLess(l["cap_session"],s["first_transition_session"])
        self.assertGreaterEqual(l["contacts"],2)
        self.assertGreaterEqual(l["turns"],3)
        b[-1]["high"]=120
        self.assertIsNone(local_base_evidence(b,s))
    def test_bme_official_weekday_and_half_day(self):
        first=date(2026,1,1);cutoff=date(2026,12,25)
        holidays={date(2026,1,1),date(2026,4,3),date(2026,4,6),date(2026,5,1)}
        bars=[{"date":(first+timedelta(days=i)).isoformat()} for i in range((cutoff-first).days)
              if (first+timedelta(days=i)).weekday()<5 and (first+timedelta(days=i)) not in holidays]
        q={"exchangeName":"MCE","currency":"EUR","instrumentType":"EQUITY"}
        self.assertEqual(len(bars),252)
        self.assertEqual(bme_local_session_integrity(bars,q,cutoff),"known_bme_sessions_complete")
        self.assertEqual(bme_local_session_integrity(bars[:-1],q,cutoff),"known_bme_sessions_incomplete")
        self.assertEqual(bme_local_session_integrity(bars,q,date(2028,2,1)),"calendar_not_verified")
    def test_publisher_dedupes_and_rejects_carried_or_invalid_proof(self):
        f=publish_fixture.DailyWatchPublicationTests();f.setUp()
        now=datetime(2026,12,25,12,10,tzinfo=timezone.utc)
        for i,p in enumerate(f.parts):
            stamp=(now-timedelta(minutes=4-i)).isoformat()
            p["generated_at"]=stamp;p["chart_session_policy"]="known_us_core_session_continuity_v1"
            p["slot_adjudication"]["chart_session_integrity_counts"]={"calendar_not_verified":1}
            p["heartbeat_geometry_first_watch"].update(captured_at=stamp,structural_cycle_policy="heartbeat_prior_cycle_v2",
                structural_cycle_check_budget=4,structural_cycle_checks=1,rows=[],fresh_verified_count=0)
            p["heartbeat_local_base_watch"]={"policy":ROW["policy"],"scope":"observed_recent_same_day_research_only","captured_at":stamp,
                "research_only":True,"probability_calibrated":False,"no_eligibility_effect":True,"rows":[]}
        r=copy.deepcopy(ROW);r["ticker"]="BBB";r["canonical_identity"]["ticker"]="BBB";r["provider_quote"]["symbol"]="BBB"
        r["verified_at"]=f.parts[1]["generated_at"];r["source_read_at"]=(datetime.fromisoformat(r["verified_at"])+timedelta(seconds=5)).isoformat()
        f.parts[1]["heartbeat_local_base_watch"]["rows"]=[r]
        out=aggregate(f.parts,now)
        self.assertEqual(out["heartbeat_local_base_watch"]["rows"][0]["ticker"],"BBB")
        self.assertEqual(out["heartbeat_geometry_first_watch"]["fresh_verified_count"],0)
        r["long_context"]["initial_cycle_context_state"]="continuation"
        with self.assertRaisesRegex(ValueError,"invalid or carried"):aggregate(f.parts,now)
        r["long_context"]["initial_cycle_context_state"]="initial_context_observed";r["verified_at"]=ROW["verified_at"]
        with self.assertRaisesRegex(ValueError,"invalid or carried"):aggregate(f.parts,now)
if __name__=="__main__":unittest.main()
