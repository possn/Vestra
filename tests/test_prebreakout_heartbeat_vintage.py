import copy
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_heartbeat_vintage import POLICY,parse_source,preserve

REF="f"*40
CUTOFF="2026-12-09"


class HistoricalVintageTests(unittest.TestCase):
    def setUp(self):
        self.row={
            "ticker":"X","published_at":"2026-11-30T16:55:04+00:00",
            "snapshot":"2026-11-30-slot2.json","group":"small_caps",
            "initial":{"last_session":"2026-11-27","close":10,"resistance":12},
            "anchor_status":"reconciled",
            "anchor_evidence":{"failure_reasons":[],"adjustment_factor_inferred":False},
            "outcomes":{
                "5":{"status":"observed_sessions_unverified_calendar","return_pct":2,
                     "entry_session":"2026-12-01","exit_session":"2026-12-08",
                     "breakout":{"status":"not_confirmed","horizon_matured":True}},
                "10":{"status":"unknown"},
            },
        }
        self.payload={
            "schema":"vestra_prebreakout_forward_cohorts_v1",
            "evaluation_method":"adjusted_daily_close_after_publication",
            "heartbeat_forward":{"cohort_policy":POLICY,"records":[self.row]},
            "price_metadata":{"provider":"yahoo_finance","auto_adjust":True,"benchmark":"SPY",
                              "completed_before_utc_date":CUTOFF},
        }
        self.now={
            "records":[{**self.row,"anchor_status":"missing_ohlcv","outcomes":{"5":{"status":"unknown"}}}],
            "download_failures":{"X":"incomplete_adjusted_ohlcv"},
            "observed_by_horizon":{"5":0},
        }

    def source(self, payload=None, check=True):
        content=json.dumps(payload or self.payload).encode()
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/"snapshot.json"
            p.write_bytes(content)
            return parse_source(p,REF,sha256(content).hexdigest() if check else "0"*64)

    def test_hash_verification_and_separation_of_original_outcome_from_live_report(self):
        self.assertIsNone(self.source(check=False))
        frozen=self.source()
        original=copy.deepcopy(self.now)
        out=preserve(self.now,CUTOFF,bootstrap=frozen)
        self.assertEqual(self.now,original)
        self.assertEqual(out["preserved_case_count"],1)
        self.assertFalse(out["included_in_current_statistics"])
        self.assertEqual(out["records"][0]["provenance"]["artifact_git_ref"],REF)
        self.assertFalse(out["records"][0]["provenance"]["exchange_calendar_verified"])
        self.assertEqual(out["records"][0]["case"]["outcomes"],{"5":self.row["outcomes"]["5"]})
        self.assertEqual(self.now["observed_by_horizon"],{"5":0})

    def test_never_carries_into_reconciled_or_conflicting_or_different_anchor(self):
        prior=self.source()
        for status in ("reconciled","price_basis_or_resistance_conflict"):
            self.now["records"][0]["anchor_status"]=status
            self.assertEqual(preserve(self.now,CUTOFF,bootstrap=prior)["records"],[])
        self.now["records"][0]["anchor_status"]="missing_ohlcv"
        self.now["records"][0]["initial"]={**self.row["initial"],"resistance":13}
        self.assertEqual(preserve(self.now,CUTOFF,bootstrap=prior)["records"],[])
        self.now["records"][0]["initial"]=self.row["initial"]
        self.assertEqual(preserve(self.now,"2026-12-08",bootstrap=prior)["records"],[])

    def test_repeat_failure_keeps_original_vintage_and_rejects_mutated_frozen_input(self):
        out=preserve(self.now,CUTOFF,bootstrap=self.source())
        payload=copy.deepcopy(self.payload)
        payload["heartbeat_forward"]={**self.now,"cohort_policy":POLICY,"historical_vintage":out}
        prior=self.source(payload)
        repeated=preserve(self.now,CUTOFF,previous=prior)
        self.assertEqual(repeated["records"],out["records"])
        self.assertTrue(repeated["bootstrap_verified"])
        payload["heartbeat_forward"]["historical_vintage"]["records"][0]["case"]["initial"]["close"]=11
        self.assertEqual(preserve(self.now,CUTOFF,previous=self.source(payload))["records"],[])

    def test_nonobserved_horizons_and_unsupported_adjustment_are_not_reused(self):
        self.row["outcomes"]["5"]["breakout"]["horizon_matured"]=False
        self.assertEqual(preserve(self.now,CUTOFF,bootstrap=self.source())["records"],[])
        self.payload["price_metadata"]["auto_adjust"]=False
        self.assertIsNone(self.source())


if __name__=="__main__":
    unittest.main()
