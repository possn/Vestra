"""Read-only audit of Yahoo market-cap provenance; never changes eligibility."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path


def positive(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) and value > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def audit_row(row):
    cap = positive(row.get("market_cap"))
    shares = positive(row.get("market_cap_reported_shares"))
    price = positive(row.get("market_cap_reported_price"))
    currency = row.get("market_cap_quote_currency")
    source = row.get("market_cap_source")
    out = {"ticker": row.get("ticker"), "source": source,
           "quote_currency": currency, "reported_cap": cap,
           "shares": shares, "price": price, "verified": False,
           "evidence_date": None, "matches": [], "relative_errors": {}}
    if cap is None:
        out["status"] = "missing_cap"
        return out
    if source != "yahoo_info_marketCap" or shares is None or price is None:
        out["status"] = "missing_same_response_inputs"
        return out
    if not isinstance(currency, str) or not currency.strip():
        out["status"] = "missing_quote_currency"
        return out
    if currency in ("GBp", "GBX", "GBx"):
        hypotheses = {"GBP": 0.01, "GBp": 1.0}
    elif currency == "GBP":
        hypotheses = {"GBP": 1.0}
    else:
        hypotheses = {"quote_units": 1.0}
    product = positive(shares * price)
    if product is None:
        out["status"] = "invalid_product"
        return out
    for unit, scale in hypotheses.items():
        expected = positive(product * scale)
        if expected is None:
            continue
        error = abs(cap - expected) / expected
        if not math.isfinite(error):
            continue
        out["relative_errors"][unit] = error
        if error <= 0.05:
            out["matches"].append(unit)
    out["status"] = ("same_provider_concordance" if len(out["matches"]) == 1
                     else "ambiguous" if out["matches"] else "discordant")
    return out


def audit(payload):
    rows = payload.get("stocks") if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError("Expected complete canonical stocks array")
    records = [audit_row(r) for r in rows if str(r.get("quote_type") or "").upper() == "EQUITY"]
    fields = ("market_cap_source", "market_cap_reported_shares",
              "market_cap_reported_price", "market_cap_quote_currency")
    equities = [r for r in rows if str(r.get("quote_type") or "").upper() == "EQUITY"]
    return {"schema": "market_cap_concordance_shadow_v1",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_snapshot_date": payload.get("generated_at") if isinstance(payload, dict) else None,
            "input_rows": len(rows), "equity_rows": len(records),
            "field_presence": {f: sum(r.get(f) is not None for r in equities) for f in fields},
            "status_counts": dict(Counter(r["status"] for r in records)),
            "uk_hypothesis_counts": dict(Counter(
                ",".join(r["matches"]) or "none" for r in records
                if r["quote_currency"] in ("GBp", "GBX", "GBx"))),
            "tolerance_relative": 0.05, "independent_verification": False,
            "production_ranking_changed": False,
            "limitations": ["Same-provider agreement is not independent verification",
                            "ADR ratios, share classes and as-of mismatch can cause discordance",
                            "No currency or USD value is certified", "No per-field evidence date inferred"],
            "records": records}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/stocks.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() == args.input.resolve():
        parser.error("Output must not overwrite input")
    result = audit(json.loads(args.input.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
