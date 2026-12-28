"""Actual historical publication fixtures, used only to test preservation."""
import copy
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from archive_local_preparation import archive_publication


class LocalPreparationArchiveTests(unittest.TestCase):
    def setUp(self):
        self.raw=(ROOT/"tests/fixtures/local-preparation-published-dec25.json").read_bytes()
        self.later=(ROOT/"tests/fixtures/local-preparation-published-dec25-evening.json").read_bytes()
        self.feed=json.loads(self.raw)
        self.now=max([datetime.fromisoformat(self.feed["generated_at"]), *(datetime.fromisoformat(r["source_read_at"]) for r in self.feed["heartbeat_local_base_watch"]["rows"])])+timedelta(seconds=1)

    def test_exact_original_and_later_distinct_same_day_capture(self):
        later=json.loads(self.later)
        self.assertEqual(self.feed["generated_at"][:10],later["generated_at"][:10])
        self.assertEqual({r["ticker"] for r in self.feed["heartbeat_local_base_watch"]["rows"]},{"TEF.MC","SBAC"})
        later_now=max([datetime.fromisoformat(later["generated_at"]), *(datetime.fromisoformat(r["source_read_at"]) for r in later["heartbeat_local_base_watch"]["rows"])])+timedelta(seconds=1)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            first=archive_publication(self.raw,root,self.now)
            second=archive_publication(self.later,root,later_now)
            self.assertNotEqual(first,second)
            self.assertEqual(first.read_bytes(),self.raw)
            self.assertEqual(second.read_bytes(),self.later)
            self.assertIn(hashlib.sha256(self.raw).hexdigest(),first.name)
            self.assertEqual(archive_publication(self.raw,root,self.now),first)
            self.assertEqual(len(list(root.rglob("*.json"))),2)
            first.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError,"immutable"):
                archive_publication(self.raw,root,self.now)

    def test_zero_rows_is_preserved_as_actual_observation(self):
        no_rows=copy.deepcopy(self.feed)
        no_rows["heartbeat_local_base_watch"]["rows"]=[]
        raw=json.dumps(no_rows).encode()
        with tempfile.TemporaryDirectory() as d:
            path=archive_publication(raw,Path(d),self.now)
            self.assertEqual(path.read_bytes(),raw)

    def test_invalid_inputs_cannot_create_archive(self):
        cases=[
            lambda f:f.update(publication_membership_reverified=False),
            lambda f:f.update(publication_index_sha256="missing"),
            lambda f:f["coverage"].update(daily_chart_evaluable=1),
            lambda f:f["heartbeat_local_base_watch"].update(probability_calibrated=True),
            lambda f:f["heartbeat_local_base_watch"]["rows"][0].update(daily_partition=999),
            lambda f:f["heartbeat_local_base_watch"]["rows"][0].update(source_read_at="2026-12-24T12:00:00Z"),
            lambda f:f["heartbeat_local_base_watch"]["rows"][0]["local_base_evidence"].update(pivot=1),
            lambda f:f["heartbeat_local_base_watch"]["rows"].append(f["heartbeat_local_base_watch"]["rows"][0])
        ]
        for change in cases:
            with self.subTest(change=change),tempfile.TemporaryDirectory() as d:
                feed=copy.deepcopy(self.feed)
                change(feed)
                with self.assertRaises(ValueError):
                    archive_publication(json.dumps(feed).encode(),Path(d),self.now)
                self.assertEqual(list(Path(d).rglob("*.json")),[])
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError,"half-hour"):
                archive_publication(self.raw,Path(d),self.now+timedelta(hours=1))

if __name__=="__main__":unittest.main()
