from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import insider_archives_runtime


SAMPLE_SUBMISSION = """
<SEC-DOCUMENT>
<DOCUMENT>
<TYPE>4
<SEQUENCE>1
<FILENAME>ownership.xml
<TEXT>
<XML>
<?xml version="1.0"?>
<ownershipDocument>
  <issuer><issuerCik>0000000001</issuerCik></issuer>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>10</value></transactionShares>
        <transactionPricePerShare><value>12.5</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <transactionDate><value>2026-09-05</value></transactionDate>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
</XML>
</TEXT>
</DOCUMENT>
</SEC-DOCUMENT>
"""

EMPTY_SUBMISSION = """
<SEC-DOCUMENT>
<DOCUMENT>
<TYPE>4
<SEQUENCE>1
<FILENAME>ownership.xml
<TEXT>
<XML>
<?xml version="1.0"?>
<ownershipDocument>
  <issuer><issuerCik>0000000001</issuerCik></issuer>
  <derivativeTable></derivativeTable>
</ownershipDocument>
</XML>
</TEXT>
</DOCUMENT>
</SEC-DOCUMENT>
"""


class Response:
    def __init__(self, text=SAMPLE_SUBMISSION):
        self.text = text


class Logger:
    def __init__(self):
        self.info_rows = []
        self.warning_rows = []

    def info(self, *args): self.info_rows.append(args)
    def warning(self, *args): self.warning_rows.append(args)


class FakeModule:
    def __init__(self, submission=SAMPLE_SUBMISSION, parsed=None):
        self.log = Logger()
        self.cache = {}
        self.api_calls = 0
        self.archive_calls = 0
        self.submission = submission
        self.parsed = parsed

    def _recent_form4_rows(self, cik, days):
        self.api_calls += 1
        return [{"filing_date": "2026-09-05", "accession": "api", "primary_document": "api.xml"}]

    def _cached_filing(self, cik, filing, ticker):
        return self.cache.get((cik, filing.get("accession")))

    def _store_cached_filing(self, cik, filing, transactions, raw_count):
        self.cache[(cik, filing.get("accession"))] = (transactions, raw_count, "cache")

    def _get(self, url):
        self.archive_calls += 1
        return Response(self.submission)

    def _xml_issuer_cik(self, content):
        import xml.etree.ElementTree as ET
        try:
            return ET.fromstring(content).findtext("./issuer/issuerCik")
        except ET.ParseError:
            return None

    def _same_cik(self, a, b):
        try:
            return int(a) > 0 and int(a) == int(b)
        except (TypeError, ValueError):
            return False

    def _parse_ownership_xml(self, content, ticker, accession):
        text = content.decode("utf-8")
        self.assertions.append((ticker, accession, "ownershipDocument" in text))
        if self.parsed is not None:
            return self.parsed
        return ([{"ticker": ticker, "accession": accession, "type": "buy"}], 1)

    def _fetch_structured_filing(self, cik, filing, ticker):
        return ([{"ticker": ticker, "accession": "api"}], 1, "api")

    def annotate(self, tickers, pause=0.0):
        filings = self._recent_form4_rows("0000000001", 365)
        result = []
        for filing in filings:
            result.append(self._fetch_structured_filing("0000000001", filing, tickers[0]))
        return result

    assertions = []


class InsiderArchivesRuntimeTests(unittest.TestCase):
    def setUp(self):
        FakeModule.assertions = []

    @staticmethod
    def rows(accession="0000000001-26-000001"):
        return {"0000000001": [{
            "filing_date": "2026-09-05",
            "accession": accession,
            "primary_document": "",
            "archive_submission_url": "https://www.sec.gov/Archives/edgar/data/1/one.txt",
        }]}

    def test_submission_parser_extracts_only_ownership_document(self):
        xml = insider_archives_runtime._extract_ownership_xml(SAMPLE_SUBMISSION)
        self.assertIsNotNone(xml)
        text = xml.decode("utf-8")
        self.assertIn("<ownershipDocument>", text)
        self.assertNotIn("<SEC-DOCUMENT>", text)

    def test_validated_empty_requires_real_ownership_xml(self):
        self.assertTrue(insider_archives_runtime._is_valid_ownership_xml(
            b"<ownershipDocument><derivativeTable /></ownershipDocument>"
        ))
        self.assertFalse(insider_archives_runtime._is_valid_ownership_xml(b"<html>SEC Form 4</html>"))
        self.assertFalse(insider_archives_runtime._is_valid_ownership_xml(b"<ownershipDocument>"))

    def test_api_path_is_untouched_without_explicit_probe_block(self):
        module = FakeModule()
        state = insider_archives_runtime.install(module=module, environ={})
        self.assertFalse(state["active"])
        result = module.annotate(["AAA"])
        self.assertEqual(module.api_calls, 1)
        self.assertEqual(result[0][2], "api")

    def test_uniform_403_probe_uses_archive_rows_and_full_submission(self):
        module = FakeModule()
        state = insider_archives_runtime.install(
            module=module,
            environ={"SEC_USER_AGENT": ""},
            row_loader=lambda: (self.rows(), 5),
        )
        result = module.annotate(["AAA"])
        self.assertTrue(state["active"])
        self.assertEqual(state["indexes_loaded"], 5)
        self.assertEqual(module.api_calls, 0)
        self.assertEqual(module.archive_calls, 1)
        self.assertEqual(result[0][0][0]["accession"], "0000000001-26-000001")
        self.assertEqual(FakeModule.assertions[-1], ("AAA", "0000000001-26-000001", True))

    def test_archive_mismatched_issuer_never_enters_cache(self):
        module = FakeModule(submission=SAMPLE_SUBMISSION.replace("0000000001", "0000000042"))
        insider_archives_runtime.install(
            module=module, environ={"SEC_USER_AGENT": ""},
            row_loader=lambda: (self.rows(), 5),
        )
        result = module.annotate(["AAA"])
        self.assertEqual(result[0][0:2], ([], 0))
        self.assertEqual(result[0][2], "form4_issuer_cik_missing_or_mismatched")
        self.assertFalse(module.cache)

    def test_cached_accession_avoids_archive_download(self):
        module = FakeModule()
        accession = "0000000001-26-000001"
        module.cache[("0000000001", accession)] = ([{"ticker": "AAA", "accession": accession}], 1, "cache")
        insider_archives_runtime.install(
            module=module,
            environ={"SEC_USER_AGENT": ""},
            row_loader=lambda: (self.rows(accession), 5),
        )
        result = module.annotate(["AAA"])
        self.assertEqual(module.api_calls, 0)
        self.assertEqual(module.archive_calls, 0)
        self.assertEqual(result[0][2], "cache")

    def test_validated_empty_accession_is_persisted_and_reused_without_network(self):
        accession = "0000000001-26-000099"
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "empty-cache.json"
            first = FakeModule(submission=EMPTY_SUBMISSION, parsed=([], 0))
            state1 = insider_archives_runtime.install(
                module=first,
                environ={"SEC_USER_AGENT": ""},
                row_loader=lambda: (self.rows(accession), 5),
                empty_cache_path=cache_path,
            )
            result1 = first.annotate(["AAA"])
            self.assertEqual(first.archive_calls, 1)
            self.assertEqual(result1[0][0], [])
            self.assertEqual(result1[0][1], 0)
            self.assertEqual(state1["empty_cache_stores"], 1)
            self.assertTrue(cache_path.exists())

            second = FakeModule(submission="network must not be needed", parsed=([], 0))
            state2 = insider_archives_runtime.install(
                module=second,
                environ={"SEC_USER_AGENT": ""},
                row_loader=lambda: (self.rows(accession), 5),
                empty_cache_path=cache_path,
            )
            result2 = second.annotate(["AAA"])
            self.assertEqual(second.archive_calls, 0)
            self.assertEqual(result2[0], ([], 0, "validated_empty_cache"))
            self.assertEqual(state2["empty_cache_hits"], 1)
            self.assertEqual(state2["empty_cache_stores"], 0)

    def test_cache_write_preserves_legacy_without_serving_it(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "empty.json"
            day = insider_archives_runtime.dt.date.today().isoformat()
            legacy = {"cik": "1", "accession": "old", "validated_empty": True, "filing_date": day}
            cache.write_text(json.dumps({"schema_version": 1, "filings": {"1:old": legacy}}))
            verified = {"cik": "1", "issuer_cik": "1", "accession": "new",
                        "validated_empty": True, "filing_date": day}
            self.assertEqual(insider_archives_runtime._save_empty_cache({"1:new": verified}, cache), 2)
            self.assertEqual(insider_archives_runtime._load_empty_cache(cache), {"1:new": verified})
            self.assertEqual(json.loads(cache.read_text())["filings"]["1:old"], legacy)

    def test_empty_cache_drops_cross_issuer_and_cross_accession_key_spoofing(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"empty.json"
            payload={
                "schema_version":insider_archives_runtime.EMPTY_CACHE_SCHEMA_VERSION,
                "filings":{
                    "1:proper":{"cik":"1","issuer_cik":"0000000001","accession":"proper","validated_empty":True},
                    "2:wrong":{"cik":"1","issuer_cik":"0000000001","accession":"wrong","validated_empty":True},
                    "1:other":{"cik":"1","issuer_cik":"0000000001","accession":"wrong","validated_empty":True},
                    "1:legacy":{"cik":"1","accession":"legacy","validated_empty":True},
                    "1:foreign":{"cik":"1","issuer_cik":"0000000002","accession":"foreign","validated_empty":True}
                }}
            path.write_text(json.dumps(payload),encoding="utf-8")
            rows=insider_archives_runtime._load_empty_cache(path)
            self.assertEqual(set(rows),{"1:proper"})

    def test_invalid_or_missing_ownership_xml_is_never_persisted_as_empty(self):
        accession = "0000000001-26-000100"
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "empty-cache.json"
            module = FakeModule(submission="<html>SEC FORM 4</html>", parsed=([], 0))
            state = insider_archives_runtime.install(
                module=module,
                environ={"SEC_USER_AGENT": ""},
                row_loader=lambda: (self.rows(accession), 5),
                empty_cache_path=cache_path,
            )
            result = module.annotate(["AAA"])
            self.assertEqual(module.archive_calls, 1)
            self.assertEqual(result[0][0], [])
            self.assertEqual(result[0][1], 0)
            self.assertEqual(state["empty_cache_stores"], 0)
            self.assertFalse(cache_path.exists())

    def test_failed_archive_discovery_falls_back_to_existing_api_transport(self):
        module = FakeModule()
        state = insider_archives_runtime.install(
            module=module,
            environ={"SEC_USER_AGENT": ""},
            row_loader=lambda: ({}, 0),
        )
        result = module.annotate(["AAA"])
        self.assertTrue(state["fallback_failed"])
        self.assertEqual(module.api_calls, 1)
        self.assertEqual(result[0][2], "api")


if __name__ == "__main__":
    unittest.main(verbosity=2)
