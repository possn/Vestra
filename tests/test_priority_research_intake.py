from datetime import datetime,timezone,timedelta
from pathlib import Path
import tempfile,json,hashlib,copy,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import priority_research_intake as p
from prebreakout_priority_universe import partition_roster
NOW=datetime(2026,12,25,15,tzinfo=timezone.utc)
HEAD="a"*40
def src(t,venue="NMS"):
    q={"ticker":t,"exchange":venue,"currency":"USD","quote_type":"EQUITY","name":"SBA Communications Corporation" if t=="SBAC" else "Other","observed_cap":20e9}
    return {"ticker":t,"name":q["name"],"currency":"USD","quote_type":"EQUITY","market_cap":20e9,"discovery_source_policy":p.US_SOURCE,"discovery_only":True,"score":None,"research_intake":"outside_canonical","source_quote":q}
def build(root):
    # Positive proof is an actual historical public SBAC watch replayed as a
    # source-only test fixture; this is not a new live candidate or a rank.
    watch=json.loads(Path(__file__).with_name("priority_intake_public_sbac_fixture.json").read_text())
    stamp=watch["verified_at"];rows=[src("OTHER","NYQ"),src("SBAC")];priority=["SBAC"]
    d={"schema":p.SOURCE_POLICY,"research_only":True,"no_eligibility_effect":True,"generated_at":"2026-12-25T14:00:00+00:00","stocks":rows,"priority_research":{"policy":"sp500_nasdaq_priority_research_v1","priority_research_tickers":priority}}
    source=root/"expanded-discovery-source";source.mkdir()
    raw=json.dumps(d).encode();(source/"research-index.json").write_bytes(raw)
    (source/"source-proof.json").write_text(json.dumps([{"policy":p.US_SOURCE,"rows":[{"ticker":r["ticker"],"exchange":r["source_quote"]["exchange"],"source_quote":r["source_quote"]} for r in rows]}]))
    parts=partition_roster({r["ticker"] for r in rows},priority)
    for i,plan in enumerate(parts):
        syms=plan["tickers"];folder=root/f"expanded-discovery-chart-{i}";folder.mkdir()
        local={"captured_at":stamp,"policy":"heartbeat_local_base_preparation_v1","scope":"observed_recent_same_day_research_only","probability_calibrated":False,"research_only":True,"no_eligibility_effect":True,"rows":[watch] if "SBAC" in syms else []}
        geometry={"captured_at":stamp,"policy":"heartbeat_geometry_first_watch_v1","scope":"observed_recent_same_day_research_only","probability_calibrated":False,"structural_cycle_policy":"heartbeat_prior_cycle_v2","fresh_verified_count":0,"rows":[]}
        summary={"policy":p.SOURCE_POLICY,"research_only":True,"no_eligibility_effect":True,"probability_calibrated":False,"source_commit":HEAD,"source_sha256":hashlib.sha256(raw).hexdigest(),
                 "partition":i,"partition_count":len(parts),"research_priority_lane":plan["lane"],"selected_tickers":syms,"attempted":len(syms),"heartbeat_local_base_watch":local,"heartbeat_geometry_first_watch":geometry}
        scan={"generated_at":stamp,"research_observations":{"rows":[{"ticker":t,"daily_chart_evaluable":True,"daily_chart_last_session":"2026-12-24"} for t in syms]},
              "attempted":len(syms),"universe_provenance_audit":{"source_index_sha256":hashlib.sha256(raw).hexdigest()},"heartbeat_local_base_watch":local,"heartbeat_geometry_first_watch":geometry}
        (folder/"summary.json").write_text(json.dumps(summary));(folder/"scan.json").write_text(json.dumps(scan))
    return root
class IntakeTests(unittest.TestCase):
    def test_exact_fresh_local_watch_only(self):
        with tempfile.TemporaryDirectory() as td:
            out=p.review_artifacts(build(Path(td)),HEAD,NOW)
            self.assertEqual([r["ticker"] for r in out["requests"]],["SBAC"])
            self.assertEqual(out["last_session"],"2026-12-24")
    def test_no_partial_or_mixed_source(self):
        with tempfile.TemporaryDirectory() as td:
            r=build(Path(td));f=r/"expanded-discovery-chart-1"/"summary.json";f.unlink()
            with self.assertRaises((ValueError,OSError)):p.review_artifacts(r,HEAD,NOW)
        with tempfile.TemporaryDirectory() as td:
            r=build(Path(td))
            with self.assertRaises(ValueError):p.review_artifacts(r,"b"*40,NOW)
            with self.assertRaises(ValueError):p.review_artifacts(r,HEAD,NOW+timedelta(days=1))
    def test_no_continuation_even_if_envelope_agrees(self):
        with tempfile.TemporaryDirectory() as td:
            r=build(Path(td))
            for filename in ("summary.json","scan.json"):
                f=r/"expanded-discovery-chart-0"/filename;d=json.loads(f.read_text());d["heartbeat_local_base_watch"]["rows"][0]["long_context"]["state"]="continuation";f.write_text(json.dumps(d))
            self.assertEqual(p.review_artifacts(r,HEAD,NOW)["requests"],[])
    def test_current_manifest_and_latest_session_only(self):
        with tempfile.TemporaryDirectory() as td:
            a=p.review_artifacts(build(Path(td)),HEAD,NOW);a["source_run_id"]=123
            f=Path(td)/"intake.json";f.write_text(json.dumps(a))
            self.assertEqual(p.load_requests(f,NOW),["SBAC"])
            self.assertEqual(p.load_requests(f,NOW+timedelta(minutes=16)),[])
            a["status"]="unavailable";f.write_text(json.dumps(a))
            self.assertEqual(p.load_requests(f,NOW),[])
    def test_bounded_and_current_source_only(self):
        self.assertEqual(p.allocate_requests(["A","A","B","C"],{"B","A"},1),["A"])
        self.assertEqual(p.allocate_requests(["A"],{"A"},0),[])
        self.assertEqual(len(p.allocate_requests([f"T{i}" for i in range(20)],{f"T{i}" for i in range(20)},180)),8)
if __name__=="__main__":unittest.main()
