import sys
import unittest
from pathlib import Path
from datetime import date,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_anticipatory_forward import evaluate,report

class AnticipatoryForwardTests(unittest.TestCase):
    def test_frozen_pivot_and_pending_horizon(self):
        bars=[{"date":str(date(2026,1,1)+timedelta(days=i)),"close":100.0,"high":105.0 if i<60 else 101.0,"low":99.0,"volume":100000} for i in range(80)]
        a={"close":100.0,"pivot":105.0,"last_session":bars[-1]["date"],"base_sessions":80}
        case={"ticker":"TEST","initial":a,"published_at":a["last_session"]+"T22:00:00+00:00"}
        r=evaluate(case,bars)
        self.assertEqual(r["anchor_status"],"reconciled")
        self.assertEqual(r["outcomes"]["5"]["event"]["status"],"pending")
        self.assertEqual(report([case],1,{"TEST":bars})["horizons"]["5"]["unknown_or_pending"],1)
        bars[0]["high"]=106
        self.assertEqual(evaluate(case,bars)["anchor_status"],"unverified")


    def test_geometry_controls_are_frozen_at_first_complete_capture(self):
        import json
        import tempfile
        from prebreakout_anticipatory_forward import select_geometry_comparison,report_geometry_comparison
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            slots=root/"2026"/"slots"
            slots.mkdir(parents=True)
            def capture(day,alternative):
                a={"policy":"geometry_first_v1","status":"measured","research_only":True,
                   "probability":None,"geometry_pass":True,"alternative_pass":alternative,
                   "checks":{"features_complete":True,"volume_complete":True,"test":alternative},
                   "close":100.0,"pivot":105.0,"base_sessions":80,"last_session":day}
                snap={"schema":"vestra_prebreakout_v1","generated_at":day+"T06:00:00+00:00",
                      "scan_slot_utc":1,"research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                      "rows":[{"ticker":"TEST","evaluable":True,"last_session":day,
                      "anticipatory_geometry_shadow":a,"anticipatory_base":{"status":"rejected","reason":"trend_transition"}}]}}
                (slots/(day+"-slot1.json")).write_text(json.dumps(snap))
            capture("2026-12-09",False)
            capture("2026-12-10",True)
            groups,totals=select_geometry_comparison(root)
            self.assertEqual(totals,{"neither":1})
            self.assertEqual(len(groups["alternative_only"]),0)
            report=report_geometry_comparison(groups,totals,{})
            self.assertEqual(report["groups"]["neither"]["horizons"]["5"]["unknown_or_pending"],1)
