#!/usr/bin/env python3
"""Build a positive-only CEF review from pinned public files, with no network."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

try:
    from .prebreakout_listing_class import FILES, MAX_BYTES, ListingDirectory
except ImportError:  # direct script invocation
    from prebreakout_listing_class import FILES, MAX_BYTES, ListingDirectory

NS = {"s": "http://www.sec.gov/edgar/ncen"}
ROOT = "https://www.sec.gov/Archives/edgar/data"
SCHEMA = "vestra_sec_cef_review_v1"
MAX_FILINGS = 256
XML_MAX = 512_000
MIC = {"XNYS": "NYQ", "XASE": "ASE", "XNGS": "NMS", "XNMS": "NMS", "XNCM": "NCM"}
MAX_EVIDENCE_AGE_DAYS = 460
REVIEW_TTL_DAYS = 90


def _unique(node, path):
    xs = node.findall(path, NS)
    if len(xs) != 1:
        raise ValueError(f"expected exactly one N-CEN field: {path}")
    return xs[0]


def _txt(node, path):
    return (_unique(node, path).text or "").strip()


def parse_filing(raw):
    """Require a live N-CEN N-2 filing and explicit D.1 listed common class."""
    if len(raw) > XML_MAX:
        raise ValueError("excessive XML")
    decoded=raw.decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", decoded, re.I):
        raise ValueError("unsupported XML declaration")
    root = ET.fromstring(decoded)
    if root.tag != "{http://www.sec.gov/edgar/ncen}edgarSubmission":
        raise ValueError("not a supported SEC N-CEN document")
    h = _unique(root, "s:headerData")
    f = _unique(h, "s:filerInfo")
    if (_txt(h, "s:submissionType") not in {"N-CEN", "N-CEN/A"}
            or _txt(f, "s:liveTestFlag") != "LIVE"
            or _txt(f, "s:investmentCompanyType") != "N-2"):
        raise ValueError("not a live N-2 filer")
    form = _unique(root, "s:formData")
    identity = _unique(form, "s:registrantInfo")
    cik = _txt(identity, "s:registrantCik")
    file_no = _txt(identity, "s:investmentCompFileNo")
    if (re.fullmatch(r"\d{10}", cik) is None
            or cik != _txt(f, "s:filer/s:issuerCredentials/s:cik")
            or re.fullmatch(r"811-\d{5}", file_no) is None
            or file_no != _txt(f, "s:filer/s:fileNumber")):
        raise ValueError("conflicting registrant identity")
    legal_name = _txt(identity, "s:registrantFullName")
    period = date.fromisoformat(_unique(form, "s:generalInfo").attrib["reportEndingPeriod"])
    signature = _unique(root, ".//s:signature")
    signed = date.fromisoformat(signature.attrib["signedDate"])
    if not legal_name or signature.attrib.get("registrantSignedName", "").casefold() != legal_name.casefold():
        raise ValueError("conflicting registrant name")
    section = _unique(form, "s:closedEndManagementInvestment")
    listings = []
    for item in section.findall("s:securityRelatedItems/s:securityRelatedItem", NS):
        if _txt(item, "s:description") != "Common stock":
            continue
        if not _txt(item, "s:securityClassTitle"):
            raise ValueError("missing common stock class title")
        for listing in item.findall("s:commonStocks/s:commonStock", NS):
            ticker = listing.get("commonStockTickerSymbol", "")
            mic = listing.get("commonStockExchange", "")
            if re.fullmatch(r"[A-Z][A-Z0-9.-]{0,11}", ticker) and mic in MIC:
                listings.append((ticker, mic))
    return cik, legal_name, period, signed, listings


def _pinned(path, digest, maximum):
    if re.fullmatch(r"[a-f0-9]{64}", digest or "") is None:
        raise ValueError(f"invalid expected hash: {path}")
    opening = gzip.open if path.suffix == ".gz" else open
    with opening(path, "rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum or sha256(raw).hexdigest() != digest:
        raise ValueError(f"source size/hash mismatch: {path}")
    return raw


def _exchange_row(data, source, ticker):
    columns = FILES[source]
    lines = [line.split("|") for line in data.decode("utf-8-sig").splitlines()[1:-1]
             if line.startswith(ticker + "|")]
    if len(lines) != 1 or len(lines[0]) != len(columns):
        raise ValueError(f"{ticker}: missing or duplicate exchange row")
    row = dict(zip(columns, lines[0]))
    if (row["ETF"] != "N" or row["Test Issue"] != "N" or row.get("NextShares", "N") != "N"
            or row.get("CQS Symbol", ticker) != ticker):
        raise ValueError(f"{ticker}: not an exact live non-ETF listing")
    return row


def generate(manifest, sources_dir, canonical_bytes):
    if sha256(canonical_bytes).hexdigest() != manifest["canonical_index_sha256"]:
        raise ValueError("canonical index hash mismatch")
    reviewed_at = datetime.fromisoformat(manifest["reviewed_at"])
    if reviewed_at.tzinfo is None or reviewed_at.utcoffset() != timedelta(0):
        raise ValueError("review requires a UTC timestamp")
    reviewed = reviewed_at.date()
    files = {f: _pinned(sources_dir / (f + ".gz"), manifest["directory_sha256"][f], MAX_BYTES)
             for f in FILES}
    directory = ListingDirectory(reviewed_at, fetch=files.__getitem__)
    by_ticker = defaultdict(list)
    for row in json.loads(canonical_bytes)["stocks"]:
        if isinstance(row, dict):
            by_ticker[row.get("ticker")].append(row)
    if not 0 < len(manifest["filings"]) <= MAX_FILINGS:
        raise ValueError("empty or unbounded filing review")
    entries = {}
    seen_accessions = set()
    for review in manifest["filings"]:
        ticker, accession = review["ticker"], review["accession"]
        if (ticker in entries or accession in seen_accessions
                or re.fullmatch(r"\d{18}", accession) is None):
            raise ValueError(f"{ticker}: duplicate or invalid reviewed accession")
        seen_accessions.add(accession)
        raw = _pinned(sources_dir / f"{accession}.xml.gz", review["xml_sha256"], XML_MAX)
        cik, legal_name, period, signed, listings = parse_filing(raw)
        filed = date.fromisoformat(review["filed_on"])
        if (cik != review["cik"] or accession[10:12] != str(filed.year)[-2:]
                or not period <= signed <= filed <= reviewed
                or (reviewed - period).days >= MAX_EVIDENCE_AGE_DAYS
                or sum(t == ticker for t, _ in listings) != 1):
            raise ValueError(f"{ticker}: stale, conflicting or unavailable issuer evidence")
        mic = next(m for t, m in listings if t == ticker)
        listing = directory.lookup(ticker)
        if (listing is None or listing["exchange"] != MIC[mic]
                or listing["security_name"] != review["directory_name"]):
            raise ValueError(f"{ticker}: missing, stale or conflicting exchange identity")
        _exchange_row(files[listing["source"]], listing["source"], ticker)
        rows = by_ticker[ticker]
        canonical_name = review["canonical_name"]
        expected_summary = review.get("canonical_summary")
        if (len(rows) != 1 or rows[0].get("name") != canonical_name
                or (expected_summary is not None and rows[0].get("business_summary") != expected_summary)
                or tuple(rows[0].get(k) for k in ("region", "currency", "quote_type"))
                != ("United States", "USD", "EQUITY")):
            raise ValueError(f"{ticker}: missing or conflicting canonical issuer")
        source = f"{ROOT}/{int(cik)}/{accession}/primary_doc.xml"
        binding = review.get("issuer_binding_url") or source
        if (canonical_name.casefold() != legal_name.casefold()
                and canonical_name != listing["security_name"].removesuffix(" Common Stock")
                and re.fullmatch(rf"{ROOT}/{int(cik)}/\d{{18}}/[^/?#]+", binding) is None):
            raise ValueError(f"{ticker}: different canonical name without exact issuer review")
        if (canonical_name.casefold() != legal_name.casefold()
                and canonical_name != listing["security_name"].removesuffix(" Common Stock")
                and binding == source):
            raise ValueError(f"{ticker}: alias requires distinct issuer evidence")
        entries[ticker] = {
            "ticker": ticker, "cik": cik, "accession": accession, "legal_name": legal_name,
            "canonical_name": canonical_name, "canonical_summary": expected_summary,
            "mic": mic, "filed_on": filed.isoformat(), "report_period": period.isoformat(),
            "source_url": source, "xml_sha256": review["xml_sha256"],
            "issuer_binding_url": binding, "directory_name": listing["security_name"],
            "directory_source": listing["source"], "directory_created_at": listing["source_created_at"],
            "reviewed_on": reviewed.isoformat(),
            "effective_on": (reviewed + timedelta(days=1)).isoformat(),
            "review_by": min(reviewed + timedelta(days=REVIEW_TTL_DAYS),
                             period + timedelta(days=MAX_EVIDENCE_AGE_DAYS)).isoformat(),
        }
    return {"schema": SCHEMA, "reviewed_at": reviewed_at.isoformat(),
            "canonical_index_sha256": manifest["canonical_index_sha256"],
            "directory_sha256": manifest["directory_sha256"], "entries": entries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--sources", required=True, type=Path)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = generate(json.loads(args.manifest.read_bytes()), args.sources, args.index.read_bytes())
    args.output.write_text(json.dumps(output, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                           encoding="utf-8")


if __name__ == "__main__":
    main()
