# Independent SEC closed-end fund review, 2026-12-13

This positive-only review complements the SEC series/class diagnostic. No raw
external datasets are redistributed here; the manifest pins the exact input
hashes, CIK/accession, filed date, issuer aliases and Nasdaq title. The scanner
only reads the small generated file and makes no SEC or Nasdaq request.
Primary evidence: SEC N-CEN filing URLs are derived from the exact CIK and
accession in the manifest, and IGR's former name is established by its linked
N-2 filing. KF's canonical name matches the directory's displayed issuer.
Ticker alone and fuzzy issuer matching are not proof.

## Optional offline reproduction

Obtain the source bytes separately and gzip each file without changing its
contents. Put the snapshots under `/tmp/vestra-cef-sources` with these names:
- `000094040026009672.xml.gz`: [SEC IGR primary XML](https://www.sec.gov/Archives/edgar/data/1268884/000094040026009672/primary_doc.xml).
- `000207169126021349.xml.gz`: [SEC KF primary XML](https://www.sec.gov/Archives/edgar/data/748691/000207169126021349/primary_doc.xml).
- `nasdaqlisted.txt.gz` and `otherlisted.txt.gz`: [Nasdaq Trader symbol directory](https://www.nasdaqtrader.com/Trader.aspx?id=symboldirdefs), exact 2026-12-11 23:01 UTC matched snapshot. These are rolling URLs; today's bytes cannot stand in for the retained vintage.

```sh
git show 1841e3290e4e9c2bf38a5741b81c6eac2a3c299e:data/stocks-index.json >/tmp/vestra-cef-index.json
manifest=research/prebreakout/fixtures/sec_cef_review_20261213/manifest.json
python scripts/build_sec_cef_review.py --manifest "$manifest" \
  --sources /tmp/vestra-cef-sources --index /tmp/vestra-cef-index.json --output /tmp/vestra-sec-cef.json
cmp /tmp/vestra-sec-cef.json scripts/sec_cef_reviewed.json
```

For a new review, preserve both current official directory files from
`https://www.nasdaqtrader.com/dynamic/symdir/`, the exact filed N-CEN XML and
their digests. Verify filing dates, legal class (N-2 + Part D), exact common
ticker + MIC, current exchange issuer name, and aliases against primary
sources. The review applies from the next UTC date and expires after at most
90 days. The SEC quarterly bulk dataset can nominate candidates; absence
is not evidence, e.g. because of schema coverage gaps.
