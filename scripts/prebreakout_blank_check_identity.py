"""Dated SEC shell-company identity evidence, never inferred from industry alone.

Reviewed 2026-12-27 against SEC latest periodic XBRL cover and subsequent
8-K submissions, plus Nasdaq Trader US equity directories created Dec 24.
Date-only application starts next day and expires for re-review. No fund
classification, market-index deletion, or retrospective eligibility change.
"""
from datetime import date

REVIEWED = date(2026, 12, 28)
REVIEW_BY = date(2027, 1, 28)

# Exact canonical name, summary, listing label, venue, SEC source.
_IDENTITIES = {
    'BCSS': ('Bain Capital GSS Investment Cor', None, 'Bain Capital GSS Investment Corp. Class A Ordinary Shares', 'NYQ',
        'https://www.sec.gov/Archives/edgar/data/2064355/000119312526460644/R1.htm'),
    'BIXI': ('Bitcoin Infrastructure Acquisit', None, 'Bitcoin Infrastructure Acquisition Corp Ltd. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2082542/000182912626012396/R1.htm'),
    'BRTM': ('B&R Technology Merger Corp.', None, 'B&R Technology Merger Corp. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2131350/000119312526458720/R1.htm'),
    'APXT': ('Apex Treasury Corporation', 'Apex Treasury Corporation focuses on effecting a merger, amalgamation, share exchange, share…', 'Apex Treasury Corporation - Class A Ordinary Share', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2079253/000121390026118126/R1.htm'),
    'CLBR': ('Colombier Acquisition Corp. III', 'Colombier Acquisition Corp.', 'Colombier Acquisition Corp. III Class A Ordinary Shares', 'NYQ',
        'https://www.sec.gov/Archives/edgar/data/2091024/000121390026118984/R1.htm'),
    'CRAN': ('Crane Harbor Acquisition Corp. ', None, 'Crane Harbor Acquisition Corp. II - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2081358/000121390026116963/R1.htm'),
    'GHXI': ('Gores Holdings XI, Inc.', None, 'Gores Holdings XI, Inc. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2086438/000119312526458672/R1.htm'),
    'GTEN': ('Gores Holdings X, Inc.', None, 'Gores Holdings X, Inc. - Class A ordinary shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/1986817/000119312526453784/R1.htm'),
    'IACO': ('Idea Acquisition Corp.', None, 'Idea Acquisition Corp. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2091176/000110465926127063/R1.htm'),
    'IEAG': ('Infinite Eagle Acquisition Corp', None, 'Infinite Eagle Acquisition Corp. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2084396/000121390026119835/R1.htm'),
    'KBON': ('Karbon Capital Partners Corp.', None, 'Karbon Capital Partners Corp. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2088749/000119312526458839/R1.htm'),
    'KRSP': ('Rice Acquisition Corporation 3', 'Rice Acquisition Corporation 3 does not have significant operations.', 'Rice Acquisition Corporation 3 Class A Ordinary Shares', 'NYQ',
        'https://www.sec.gov/Archives/edgar/data/2074872/000121390026118966/R1.htm'),
    'MBVI': ('M3-Brigade Acquisition VI Corp.', None, 'M3-Brigade Acquisition VI Corp. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2073928/000121390026118945/R1.htm'),
    'MLAA': ('Mountain Lake Acquisition Corp.', None, 'Mountain Lake Acquisition Corp. II - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2094265/000121390026116867/R1.htm'),
    'OSPR': ('Osprey Acquisition Corp. III', 'Osprey Acquisition Corp.', 'Osprey Acquisition Corp. III - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2113481/000121390026116962/R1.htm'),
    'XIII': ('Churchill Capital Corp XIII', 'Churchill Capital Corp XIII focuses on effecting a merger, amalgamation, share exchange, asset…', 'Churchill Capital Corp XIII - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2114229/000121390026119726/R1.htm'),
}

# Dec29 new roster; independently bound Nasdaq directory and SEC 10-Q cover.
# Apply only from the next UTC date; retain the earlier review's exact window.
_DEC29_REVIEWED=date(2026,12,30)
_DEC29_REVIEW_BY=date(2027,1,30)
_DEC29_IDENTITIES={
    'CXII': ('Churchill Capital Corp XII', 'Churchill Capital Corp XII focuses on effecting a merger, amalgamation, share exchange, asset…', 'Churchill Capital Corp XII - Class A Ordinary Shares', "NGM",
        'https://www.sec.gov/Archives/edgar/data/2114227/000121390026119729/R1.htm'),
    'DRDB': ('Roman DBDR Acquisition Corp. II', 'Roman DBDR Acquisition Corp.', 'Roman DBDR Acquisition Corp. II - Ordinary shares', "NGM",
        'https://www.sec.gov/Archives/edgar/data/2032528/000110465926126320/R1.htm'),
}

# Dec30 official Nasdaq directory plus SEC 10-Q shell-company cover.
_DEC30_REVIEWED=date(2026,12,31)
_DEC30_REVIEW_BY=date(2027,1,31)
_DEC30_IDENTITIES={
    'CRAQ': ('Cal Redwood Acquisition Corp.', None, 'Cal Redwood Acquisition Corp. - Class A Ordinary Shares', 'NGM',
        'https://www.sec.gov/Archives/edgar/data/2058359/000205835926000011/R1.htm'),
}

def _evidence(symbol, as_of):
    if symbol in _DEC30_IDENTITIES:
        return _DEC30_IDENTITIES[symbol] if _DEC30_REVIEWED <= as_of < _DEC30_REVIEW_BY else None
    if symbol in _DEC29_IDENTITIES:
        return _DEC29_IDENTITIES[symbol] if _DEC29_REVIEWED <= as_of < _DEC29_REVIEW_BY else None
    return _IDENTITIES.get(symbol) if REVIEWED <= as_of < REVIEW_BY else None


def verified_blank_check_identity(symbol, row, as_of):
    evidence = _evidence(symbol, as_of)
    if evidence is None or not isinstance(row, dict):
        return False
    name, summary, _, venue, _ = evidence
    if ((row.get("ticker"), row.get("name"), row.get("business_summary"),
         row.get("industry"), row.get("region"), row.get("currency"), row.get("quote_type"))
        != (symbol, name, summary, "Shell Companies", "United States", "USD", "EQUITY")):
        return False
    allowed = {"NGM": {"NGM", "XNAS", "NASDAQ"}, "NYQ": {"NYQ", "XNYS", "NYSE"}}[venue]
    for field in ("exchange", "venue", "mic"):
        if field in row and row[field] is not None and (not isinstance(row[field], str) or row[field] not in allowed):
            return False
    return True


def verified_blank_check_listing(symbol, record, quote, as_of):
    """Match the exact source directory security, not an issuer-name heuristic."""
    evidence = _evidence(symbol, as_of)
    if evidence is None or not isinstance(record, dict) or not isinstance(quote, dict):
        return False
    _, _, label, venue, _ = evidence
    directory = "nasdaqlisted.txt" if venue == "NGM" else "otherlisted.txt"
    return ((record.get("ticker"), record.get("security_name"), record.get("exchange"),
             record.get("directory_source"), quote.get("ticker"), quote.get("exchange"),
             quote.get("currency"), quote.get("quote_type"))
            == (symbol, label, venue, directory, symbol, venue, "USD", "EQUITY"))


def exclude_verified_blank_checks(rows, as_of):
    """Retain conflicting duplicate identities; expose exact SEC removal sources."""
    identities = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("ticker"), str):
            identities.setdefault(row["ticker"], []).append(row)
    removals = {symbol: _evidence(symbol, as_of)[-1] for symbol, bucket in identities.items()
                if all(verified_blank_check_identity(symbol, row, as_of) for row in bucket)}
    return ([row for row in rows if not isinstance(row, dict)
             or not isinstance(row.get("ticker"), str) or row["ticker"] not in removals], removals)
