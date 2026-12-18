import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import thesis_history


class ThesisHistoryArchiveTests(unittest.TestCase):
    def test_lossless_legacy_migration_and_later_update(self):
        history = {"ABC": {"2026-10-12": {"score": 67, "thesis_type": "qualidade"}}, "XYZ": {}}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "thesis_history.json"
            archive = path.with_suffix(".json.gz")
            path.write_text(json.dumps(history), encoding="utf-8")
            self.assertEqual(thesis_history.load(path), history)
            thesis_history.save(history, path)
            self.assertFalse(path.exists())
            self.assertEqual(gzip.decompress(archive.read_bytes()).decode(),
                             json.dumps(history, separators=(",", ":")))
            encoded = archive.read_bytes()
            thesis_history.save(history, path)
            self.assertEqual(archive.read_bytes(), encoded)
            thesis_history.update(history, [{"ticker": "ABC", "score": 70}], "2026-12-18")
            thesis_history.save(history, path)
            loaded = thesis_history.load(path)
            self.assertEqual(loaded, history)
            self.assertEqual(thesis_history.nearest_days_ago(loaded, "ABC", "2026-12-18", 30),
                             ("2026-10-12", {"score": 67, "thesis_type": "qualidade"}))

    def test_failed_migration_leaves_legacy_file_untouched(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "thesis_history.json"
            path.write_text('{"OLD": {}}', encoding="utf-8")
            with patch.object(thesis_history, "_write_archive", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    thesis_history.save({}, path)
            self.assertEqual(thesis_history.load(path), {"OLD": {}})
            self.assertEqual(list(Path(root).iterdir()), [path])

    def test_corrupt_archive_fails_closed_instead_of_overwriting_history(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "thesis_history.json"
            path.with_suffix(".json.gz").write_bytes(b"not gzip")
            with self.assertRaises(gzip.BadGzipFile):
                thesis_history.load(path)


if __name__ == "__main__":
    unittest.main()
