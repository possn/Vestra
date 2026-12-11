"""Read-only synthetic tests for the identity-only production queue."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import smallcap_identity_ledger as q

T = dt.datetime(2026, 12, 9, 21, 24, tzinfo=dt.timezone.utc)
SEEN = T - dt.timedelta(hours=6)


class SmallCapLedgerTests(unittest.TestCase):
    def maintain(self, saved=None, bootstrap=None, prior=None, members=None,
                 now=T, source=(), history=()):
        return q.maintain_ledger(saved or {}, bootstrap or {}, prior or {}, set(members or ()),
                                 SEEN.isoformat(), set(source), set(history), now)

    def test_disappearance_becomes_identity_only_after_next_catalogue_omission(self):
        rows = {"ONE": {"name": "First Issuer, Inc.", "market_cap": 1e9, "current_price": 11.0}}
        initial, _ = self.maintain(prior=rows, members={"ONE"})
        self.assertIn("ONE", initial)
        self.assertEqual(set(initial["ONE"]), {"name", "last_canonical_identity_at", "last_attempted_at"})
        persisted = q.payload(initial, expired=0, selected=[], attempted=[], restored=[], emitted=[])
        reread, _ = self.maintain(saved=json.loads(json.dumps(persisted)), now=T+dt.timedelta(days=1))
        self.assertEqual(reread, initial)

    def test_fresh_active_identity_survives_carry_then_enters_existing_queue(self):
        rows={"ONE":{"name":"First Issuer, Inc."}}
        held,_=self.maintain(prior=rows,members={"ONE"},source={"ONE"})
        self.assertEqual(held["ONE"]["last_canonical_identity_at"],SEEN.isoformat())
        self.assertEqual(q.plan_refresh([],held,{"ONE"},180,T)[:2],([],[]))
        snapshot=q.payload(held,expired=0,selected=[],attempted=[],restored=[],emitted=[],active={"ONE"})
        self.assertEqual((snapshot["latest_run"]["queued"],snapshot["latest_run"]["tracked"]),(0,1))
        later=T+dt.timedelta(days=1)
        carried={"ONE":{"name":"First Issuer, Inc.","pipeline_status":"equity_carried_forward_rotating"}}
        held,_=q.maintain_ledger(snapshot,{},carried,{"ONE"},later.isoformat(),set(),set(),later)
        self.assertEqual(held["ONE"]["last_canonical_identity_at"],SEEN.isoformat())
        self.assertEqual(q.plan_refresh([],held,set(),180,later)[0],["ONE"])

    def test_bounded_ledger_keeps_queued_and_most_recent_dormant_identities(self):
        saved={"schema_version":1,"entries":{
            "NEW":{"name":"New Active","last_canonical_identity_at":T.isoformat()},
            "OLDER":{"name":"Older Active","last_canonical_identity_at":SEEN.isoformat()},
            "DUE":{"name":"Missing Issuer","last_canonical_identity_at":SEEN.isoformat()}}}
        with patch.object(q,"MAX_TRACKED_IDENTITIES",2):
            kept,_=self.maintain(saved=saved,source={"NEW","OLDER"})
        self.assertEqual(set(kept),{"DUE","NEW"})

    def test_expiry_does_not_reset_on_attempts_or_carried_rewrites(self):
        initial, _ = self.maintain(prior={"ONE":{"name":"Issuer 1"}},members={"ONE"})
        q.record_attempts(initial, ["ONE"], T)
        saved = q.payload(initial, expired=0, selected=[], attempted=[], restored=[], emitted=[])
        later = T + dt.timedelta(days=12)
        stale_prior = {"ONE":{"name":"Issuer 1","pipeline_status":"equity_carried_forward_rotating"}}
        held, _ = q.maintain_ledger(saved, {}, stale_prior, {"ONE"}, later.isoformat(), set(), set(), later)
        self.assertEqual(held["ONE"], initial["ONE"])
        later_still = T+dt.timedelta(days=15)
        expired, count = self.maintain(saved=saved, now=later_still)
        self.assertEqual(expired,{})
        self.assertEqual(count,1)
        for status in ("equity_carried_forward_rotating", "equity_catalog_only", "metadata_only"):
            with self.subTest(status=status):
                stale_row = {"ONE":{"name":"Issuer 1","pipeline_status":status}}
                reread, count = q.maintain_ledger(saved, {}, stale_row, {"ONE"}, later_still.isoformat(),
                                                  set(), set(), later_still)
                self.assertEqual(reread,{})
                self.assertEqual(count,1)
                self.assertEqual(self.maintain(prior=stale_row,members={"ONE"})[0],{})
        boot = {"source_index_generated_at":SEEN.isoformat(),"names":{"ONE":"Issuer 1"}}
        repeated, count = self.maintain(saved=saved,bootstrap=boot,now=later_still)
        self.assertEqual(repeated,{})
        self.assertEqual(count,1)

    def test_identical_tickers_deduplicate_and_observed_cap_exit_stays_out(self):
        boot = {"source_index_generated_at":(SEEN-dt.timedelta(days=1)).isoformat(),
                "names":{"ONE":"Prior Issuer", "OLD":"Old Seed", "OUT":"Outside Range", "FAKE":"FAKE"}}
        prior = {"ONE":{"name":"Recent Issuer"}, "OUT":{"name":"Outside Range"}}
        records, _ = self.maintain(bootstrap=boot,prior=prior,members={"ONE"},history={"OLD"})
        self.assertEqual(list(records),["ONE"])
        self.assertEqual(records["ONE"]["name"],"Recent Issuer")

    def test_source_active_and_quarantined_never_enter_a_second_refresh_lane(self):
        records={t:{"name":t+" Inc.", "last_canonical_identity_at":SEEN.isoformat(),
                    "last_attempted_at":None} for t in ("ACTIVE","PENDING")}
        recent, legacy, _, _ = q.plan_refresh({"ACTIVE","PENDING","HIST"},records,{"ACTIVE"},180,T)
        self.assertEqual(recent,["PENDING"])
        self.assertEqual(legacy,["HIST"])

    def test_four_builds_cover_21_recent_without_expanding_24_request_budget(self):
        names={f"R{i:02}" for i in range(21)}
        historical={f"H{i:03}" for i in range(447)}
        records={t:{"name":t+" Inc.", "last_canonical_identity_at":SEEN.isoformat(),
                    "last_attempted_at":None} for t in names}
        attempts=[]
        for i in range(4):
            when=T+dt.timedelta(days=i)
            recent, legacy, _, _=q.plan_refresh(historical,records,set(),180,when)
            self.assertEqual(len(recent),[6,6,6,3][i])
            self.assertEqual(len(set(recent+legacy)),24)
            attempts.extend(recent)
            q.record_attempts(records,recent,when)
        self.assertEqual(set(attempts),names)
        self.assertEqual(len(attempts),21)
        recent, legacy, _, _=q.plan_refresh(historical,records,set(),180,T+dt.timedelta(days=4))
        self.assertEqual((len(recent),len(legacy)),(0,24))
        self.assertEqual(q.plan_refresh(historical,records,set(),5,T)[:2],([],[]))

    def test_rewrite_preserves_metadata_shards_do_not_publish_it_as_stock_rows(self):
        import postprocess_market
        import normalize_market_provenance as normalize
        import build_market_shards as shards

        records, _ = self.maintain(prior={"ONE":{"name":"Issuer"}},members={"ONE"})
        ledger = q.payload(records,expired=0,selected=["ONE"],attempted=[],restored=[],emitted=[])
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            source=base/"stocks.json"
            source.write_text(json.dumps({"schema_version":521,"stocks":[{"ticker":"GOOD","quote_type":"EQUITY"}],
                                          "generated_at":T.isoformat(),q.KEY:ledger}))
            with (
                patch.object(postprocess_market,"STOCKS_PATH",source),
                patch.object(postprocess_market,"load_fund_aum_history",return_value={}),
                patch.object(postprocess_market,"update_fund_aum_history",return_value={}),
            ):
                postprocess_market.main()
            with patch.object(normalize,"STOCKS",source):
                normalize.main()
            self.assertEqual(json.loads(source.read_text())[q.KEY],ledger)
            self.assertNotIn(q.KEY, shards.index_row(json.loads(source.read_text())["stocks"][0]))
            self.assertNotIn("ONE",{r["ticker"] for r in json.loads(source.read_text())["stocks"]})

    def test_bootstrap_is_exact_archived_identity_only(self):
        p = ROOT/"scripts/smallcap_recent_identity_bootstrap.json"
        boot=q.load_bootstrap(p)
        self.assertEqual(boot["source_commit"],"91956751ee55d4c22b6d2d4b8fefe610c6781110")
        self.assertEqual(len(boot["names"]),21)
        self.assertTrue(all(isinstance(n,str) and n.strip() for n in boot["names"].values()))
        groups=boot["additional_fresh_sources"]
        self.assertEqual(len(groups),4)
        self.assertTrue(all(set(g)=={"source_commit","source_index_generated_at","names"} for g in groups))
        dated={symbol:g["source_index_generated_at"] for g in groups for symbol in g["names"]}
        self.assertEqual(set(dated),{"APPS","BMRC","BOC","DLMI","CNIKF","COOT","MASS","MATW"})
        loaded,_=self.maintain(bootstrap=boot,now=T+dt.timedelta(days=2))
        self.assertTrue(set(dated)<=set(loaded))
        for symbol,stamp in dated.items():
            self.assertEqual(loaded[symbol]["last_canonical_identity_at"],q._stamp(stamp).isoformat())


if __name__ == "__main__":
    unittest.main()
