"""Deferred publishes must preserve the earliest archived bytes, never relabel them."""
import io
import json
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from restore_market_turning_prospective import (
    CUMULATIVE, FORECAST, OUTCOME, SUMMARY, WORKFLOW, clock,
    archive_rows, restore, run_archives,
)

DAY = "2026-11-20"
FORECAST_KEY = (FORECAST, DAY)
OUTCOME_KEY = (OUTCOME, DAY)


def encode(value):
    return (json.dumps(value, indent=2) + "\n").encode()


def fixture():
    forecast = encode({
        "observation_date": DAY, "schema": "vestra_turning_prospective_shadow_v1",
        "created_at": "2026-11-21T20:33:00+00:00", "research_only": True, "calibrated_probability": False,
    })
    outcome = encode({
        "observation_date": DAY, "schema": "vestra_turning_frozen_outcome_v1",
        "matured_asof": "2026-12-07", "frozen_at": "2026-12-08T19:34:57+00:00",
        "frozen_forecast_sha256": sha256(forecast).hexdigest(),
        "research_only": True, "calibrated_probability": False,
    })
    return {FORECAST_KEY: forecast, OUTCOME_KEY: outcome}


def pack(rows, extra=()):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        for (kind, day), raw in rows.items():
            z.writestr(f"{kind}/{day}.json", raw)
        z.writestr(SUMMARY, b"derived, not to be restored")
        for name, value in extra:
            z.writestr(name, value)
    raw = f.getvalue()
    return raw, "sha256:" + sha256(raw).hexdigest()


class RestoreTests(unittest.TestCase):
    def test_exact_bytes_and_idempotent_restore(self):
        rows = fixture()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertEqual(restore(root, [archive_rows(*pack(rows))]), 2)
            self.assertEqual(restore(root, [archive_rows(*pack(rows))]), 0)
            for (kind, day), raw in rows.items():
                self.assertEqual((root / kind / f"{day}.json").read_bytes(), raw)
            self.assertFalse((root / SUMMARY).exists())

    def test_fails_before_writing_if_outcome_anchor_differs(self):
        rows = fixture()
        rows[FORECAST_KEY] += b" "
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaisesRegex(ValueError, "hash does not match"):
                restore(root, [rows])
            self.assertFalse(list(root.iterdir()))

    def test_existing_immutable_row_not_replaced(self):
        rows = fixture()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            restore(root, [rows])
            with self.assertRaisesRegex(ValueError, "immutable"):
                restore(root, [{FORECAST_KEY: rows[FORECAST_KEY] + b" "}])
            self.assertEqual((root / FORECAST / f"{DAY}.json").read_bytes(), rows[FORECAST_KEY])

    def test_invalid_archive_or_unexpected_path_is_rejected(self):
        raw, digest = pack(fixture())
        with self.assertRaisesRegex(ValueError, "digest"):
            archive_rows(raw, digest[:-1] + ("0" if digest[-1] != "0" else "1"))
        with self.assertRaisesRegex(ValueError, "freeze after artifact creation"):
            archive_rows(raw, digest, not_after=clock("2026-12-08T19:34:56Z"))
        with self.assertRaisesRegex(ValueError, "unexpected archive member"):
            archive_rows(*pack(fixture(), [("../unsafe.json", b"{}")]))

    def test_cumulative_artifact_and_run_must_match_exactly(self):
        rows = fixture()
        blob, digest = pack(rows)
        repo = "possn/Vestra"
        root = f"repos/{repo}/actions"
        run = {
            "id": 101, "run_attempt": 2, "path": f".github/workflows/{WORKFLOW}",
            "head_branch": "main", "conclusion": "success", "head_sha": "abc123",
            "event": "schedule", "repository": {"id": 12}, "head_repository": {"id": 12, "full_name": repo},
        }
        artifact = {
            "expired": False, "id": 201, "digest": digest, "size_in_bytes": len(blob),
            "created_at": "2026-12-09T15:00:00+00:00",
            "name": CUMULATIVE + "2",
            "workflow_run": {"id": 101, "head_branch": "main", "head_sha": "abc123", "head_repository_id": 12, "repository_id": 12},
        }
        def read(endpoint):
            if endpoint.startswith(f"{root}/workflows/"):
                return encode({"total_count": 100, "workflow_runs": [run]})
            if endpoint.startswith(f"{root}/runs/101/artifacts?"):
                return encode({"artifacts": [artifact]})
            if endpoint == f"{root}/artifacts/201/zip":
                return blob
            self.fail(f"unexpected API call: {endpoint}")
        self.assertEqual(list(run_archives(repo, 102, read)), [rows])
        artifact["workflow_run"]["head_sha"] = "different"
        with self.assertRaisesRegex(ValueError, "provenance"):
            list(run_archives(repo, 102, read))

    def test_same_run_retry_keeps_successful_prior_attempt(self):
        rows = fixture()
        blob, digest = pack(rows)
        repo = "possn/Vestra"
        root = f"repos/{repo}/actions"
        metadata = {
            "id": 101, "run_attempt": 1, "path": f".github/workflows/{WORKFLOW}",
            "head_branch": "main", "conclusion": "success", "head_sha": "abc123",
            "event": "schedule", "repository": {"id": 12}, "head_repository": {"id": 12, "full_name": repo},
        }
        artifact = {
            "expired": False, "id": 201, "digest": digest, "size_in_bytes": len(blob),
            "created_at": "2026-12-09T15:00:00+00:00",
            "name": CUMULATIVE + "1",
            "workflow_run": {"id": 101, "head_branch": "main", "head_sha": "abc123", "head_repository_id": 12, "repository_id": 12},
        }
        def read(endpoint):
            if endpoint.startswith(f"{root}/workflows/"):
                return encode({"total_count": 0, "workflow_runs": []})
            if endpoint.startswith(f"{root}/runs/101/artifacts?"):
                return encode({"artifacts": [artifact]})
            if endpoint == f"{root}/runs/101/attempts/1":
                return encode(metadata)
            if endpoint == f"{root}/artifacts/201/zip":
                return blob
            self.fail(f"unexpected API call: {endpoint}")
        self.assertEqual(list(run_archives(repo, 101, read, current_attempt=2)), [rows])
        metadata["conclusion"] = "failure"
        with self.assertRaisesRegex(ValueError, "unexpected workflow archive source"):
            list(run_archives(repo, 101, read, current_attempt=2))

    def test_future_or_same_day_source_cannot_pass(self):
        record = json.loads(fixture()[FORECAST_KEY])
        record["created_at"] = "2026-11-20T14:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "invalid frozen forecast"):
            archive_rows(*pack({FORECAST_KEY: encode(record)}))


if __name__ == "__main__":
    unittest.main()
