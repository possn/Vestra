from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import copy
import json
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from refresh_prebreakout_scanner import safe_quote_currency, freeze_joint_outcome_benchmark_identities, observe_geometry_watch_quote, _record_scan_chart_metadata
from prebreakout_joint_outcome_forward import _frozen_identities
from prebreakout_listing_class import POLICY as DIRECTORY_POLICY

DIGEST = "b" * 64
NOW = datetime(2026, 12, 12, 14, tzinfo=timezone.utc)
DAY = "2026-12-11"


def chart(ticker, currency="USD", exchange="NMS"):
    return {"symbol":ticker,"currency":currency,"instrumentType":"EQUITY","exchangeName":exchange}


def row(ticker, shape, *, price=96.0):
    return {"ticker":ticker,"evaluable":True,"last_session":DAY,
            "first_rejection":"passed_structural_gates" if shape else "base_width",
            "ma_structure_shadow":{"status":"measured","all_pass":True,
                                   "price_order_pass":True,"three_slopes_rising":True,
                                   "research_only_no_eligibility_or_score_effect":True},
            "technical_evidence_shadow":{"status":"measured","atr14_pct":.04,"volume9_to_prior40":.8},
            "geometry_shadow":{"base_width_pass":shape,"contractions_pass":shape},
            "research_prebreakout_lineage":{"unbroken_prebreakout_position":True},
            "asof_base_price_anchor":{"schema":"vestra_prebreakout_asof_base_anchor_v1",
                                     "session":DAY,"adjusted_close":price,"adjusted_pivot_high":100.0,
                                     "window_bars":40,"reference_bars":39,
                                     "historical_adjustment_factor_verified":False,
                                     "research_only_no_eligibility_or_score_effect":True}}


def canonical(ticker):
    return {"ticker":ticker,"currency":"USD","region":"United States","quote_type":"EQUITY"}


class JointIdentityCaptureTests(unittest.TestCase):
    def test_existing_fast_info_lookup_is_used_only_once(self):
        class ExistingTicker:
            def __init__(self):
                self._price_history=SimpleNamespace(_history_metadata=None)
                self.fast_info=self
                self.calls=0
            def get(self, key):
                self.calls+=1
                self._price_history._history_metadata=chart("CAND")
                return "USD"
            def get_history_metadata(self):
                raise AssertionError("identity capture must never call another metadata lookup")
        ticker=ExistingTicker()
        provider=SimpleNamespace(Ticker=lambda _:ticker)
        observed={}
        self.assertEqual(safe_quote_currency(provider,"CAND",chart_observations=observed),"USD")
        self.assertEqual(ticker.calls,1)
        self.assertEqual(observed,{"CAND":chart("CAND")})

    def test_lazy_mapping_reads_only_four_base_fields(self):
        class LazyMetadata(Mapping):
            def __init__(self, value):
                self.value=value
                self.read=[]
            def __getitem__(self,key):
                if key=="tradingPeriods":
                    raise AssertionError("never materialize lazy intraday data")
                self.read.append(key)
                return self.value[key]
            def __iter__(self):
                return iter([*self.value,"tradingPeriods"])
            def __len__(self):
                return len(self.value)+1
        metadata=LazyMetadata(chart("BSX","USD","NYQ"))
        calls=[]
        def lookup(ticker):
            calls.append(ticker)
            return SimpleNamespace(get_history_metadata=lambda:metadata)
        observations={}
        observe_geometry_watch_quote(SimpleNamespace(Ticker=lookup),"BSX",observations)
        self.assertEqual(calls,["BSX"])
        self.assertEqual(metadata.read,["symbol","currency","instrumentType","exchangeName"])
        self.assertEqual(observations,{"BSX":chart("BSX","USD","NYQ")})
        _record_scan_chart_metadata(observations,"BSX",LazyMetadata(chart("OTHER","USD","NYQ")))
        self.assertIsNone(observations["BSX"])
        _record_scan_chart_metadata(observations,"BSX",metadata)
        self.assertIsNone(observations["BSX"])

    def test_conflicting_same_scan_metadata_remains_unknown(self):
        ticker=SimpleNamespace(_price_history=SimpleNamespace(_history_metadata=chart("CAND")),
                               fast_info={"currency":"USD"})
        provider=SimpleNamespace(Ticker=lambda _:ticker)
        observed={}
        safe_quote_currency(provider,"CAND",chart_observations=observed)
        ticker._price_history._history_metadata=chart("CAND",exchange="NYQ")
        safe_quote_currency(provider,"CAND",chart_observations=observed)
        ticker._price_history._history_metadata=chart("CAND")
        safe_quote_currency(provider,"CAND",chart_observations=observed)
        self.assertIsNone(observed["CAND"])

    def test_controls_require_exact_source_fields_and_same_slot_candidate(self):
        rows=[row("AAPL",True),row("GILD",False),row("UNVERIFIED",False),row("WRONG",False),
              row("WRONG_BAND",False,price=85.),row("MISMATCHED_ANCHOR",False)]
        rows[-1]["last_session"]="2026-12-07"
        routes={r["ticker"]:canonical(r["ticker"]) for r in rows}
        observations={r["ticker"]:chart(r["ticker"]) for r in rows if r["ticker"]!="UNVERIFIED"}
        observations["WRONG"]=chart("OTHER")
        before=copy.deepcopy(rows)
        directory=SimpleNamespace(lookup=lambda ticker:{
            "policy":DIRECTORY_POLICY,"ticker":ticker,"exchange":"NMS",
            "source":"nasdaqlisted.txt","source_sha256":"a"*64,
            "source_created_at":"2026-12-11T23:01:00+00:00","security_name":{
                "AAPL":"Apple Inc. - Common Stock","GILD":"Gilead Sciences, Inc. - Common Stock"
            }.get(ticker,ticker+" - Common Stock"),
            "security_class":"directory_declares_common_stock"})
        counts=freeze_joint_outcome_benchmark_identities(rows,routes,observations,DIGEST,NOW,directory=directory)
        self.assertEqual(counts,{"candidate_rows":1,"same_slot_control_rows":3,
                                 "candidate_identities_frozen":1,"control_identities_frozen":1,"extra_provider_requests":0})
        for i,r in enumerate(rows):
            had_identity=r.get("prebreakout_validation_benchmark_identity") is not None
            self.assertEqual(had_identity,r["ticker"] in {"AAPL","GILD"})
            self.assertEqual({k:v for k,v in r.items() if not k.startswith("prebreakout_validation_benchmark_")},before[i])
        snapshot={"schema":"vestra_prebreakout_v1","generated_at":NOW.isoformat(),"scan_slot_utc":2,
                  "universe_provenance_audit":{"source_index_sha256":DIGEST},
                   "research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                                           "benchmark_listing_identity_policy":DIRECTORY_POLICY,"rows":rows}}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            path=root/"2026"/"slots"/"2026-12-12-slot2.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(snapshot))
            cases=[{"ticker":r["ticker"],"signal_session":DAY,"observed_at":NOW.isoformat()} for r in rows]
            proof=_frozen_identities(root,cases)
            self.assertEqual({key[1] for key in proof},{"AAPL","GILD"})
            snapshot["universe_provenance_audit"]["source_index_sha256"]="c"*64
            path.write_text(json.dumps(snapshot))
            self.assertFalse(_frozen_identities(root,cases))

    def test_no_candidate_no_control_identity_and_no_fallback_to_index(self):
        r=row("CTRL",False)
        frozen=freeze_joint_outcome_benchmark_identities(
            [r],{"CTRL":canonical("CTRL")},{"CTRL":chart("CTRL")},DIGEST,NOW)
        self.assertEqual(frozen["same_slot_control_rows"],0)
        self.assertNotIn("prebreakout_validation_benchmark_identity",r)


if __name__=="__main__":
    unittest.main()
