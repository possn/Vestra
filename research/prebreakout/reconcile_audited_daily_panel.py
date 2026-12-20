#!/usr/bin/env python3
"""Compare a declared unadjusted daily panel with an exact qualified trade packet."""
import argparse
import csv
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path

from audited_panel_preflight import preflight, timestamp

KEY = ("listing_id", "venue", "session")
VALUES = ("open", "high", "low", "close", "volume")
FLAGS = ("eligible_open_close", "eligible_high_low", "eligible_volume")


def number(value):
    # Decimal strings only. Shared arithmetic must not round binary floats.
    if not isinstance(value, str) or not value.isascii() or not value.replace(".", "", 1).isdigit():
        raise ValueError("invalid_decimal_string")
    return Decimal(value)


def exact_volume(values):
    scale = max(-v.as_tuple().exponent for v in values)
    units = 0
    for v in values:
        parts = v.as_tuple()
        units += int("".join(map(str, parts.digits))) * 10 ** (scale + parts.exponent)
    return Decimal((0, tuple(map(int, str(units))), -scale))


def reconcile(evidence, raw, daily, *, evaluation_utc):
    initial = preflight(evidence, raw, evaluation_utc=evaluation_utc)
    failures = set(initial["failures"])
    if failures:
        return result(failures)
    try:
        if evidence["adjustment_basis"] != "unadjusted" or evidence.get("daily_price_basis") != "unadjusted":
            failures.add("unadjusted_panel_required")
        if evidence.get("daily_sha256") != hashlib.sha256(daily).hexdigest():
            failures.add("daily_checksum_mismatch")
        declared_rows = evidence["expected_daily_keys"]
        if not isinstance(declared_rows,list) or not declared_rows:
            raise ValueError("missing_expected_daily_keys")
        declared = {tuple(r[k] for k in KEY) for r in declared_rows}
        if len(declared) != len(declared_rows) or any(
                any(not isinstance(x,str) or not x for x in k) for k in declared):
            raise ValueError("invalid_expected_daily_keys")
        groups = {}
        order_seen = set()
        for row in json.loads(raw)["trades"]:
            key = tuple(row[k] for k in KEY)
            order = (timestamp(row["event_at"]), row["sequence"])
            if type(row["sequence"]) is not int or row["sequence"] < 0:
                raise ValueError("invalid_sequence")
            if (key, order) in order_seen or row.get("event_kind") != "trade" or row.get("revision_of") is not None:
                failures.add("ambiguous_or_nonfinal_trade_event")
            order_seen.add((key, order))
            if any(type(row[k]) is not bool for k in FLAGS):
                raise ValueError("missing_explicit_eligibility")
            price, size = number(row["price"]), number(row["size"])
            if price <= 0 or size <= 0:
                raise ValueError("nonpositive_price_or_size")
            groups.setdefault(key, []).append((order, row, price, size))

        expected = {}
        for key, trades in groups.items():
            ordered = sorted(trades, key=lambda x:x[0])
            if sum(row["phase"] == "eligible_closing_auction" and row[FLAGS[0]]
                   for _,row,_,_ in ordered) > 1:
                failures.add("ambiguous_closing_auction")
            oc = [price for _, row, price, _ in ordered if row[FLAGS[0]]]
            hl = [price for _, row, price, _ in ordered if row[FLAGS[1]]]
            vol = [size for _, row, _, size in ordered if row[FLAGS[2]]]
            if not (oc and hl and vol):
                failures.add("no_complete_qualified_session")
                continue
            value = (oc[0], max(hl), min(hl), oc[-1], exact_volume(vol))
            if value[1] < max(value[0],value[3]) or value[2] > min(value[0],value[3]):
                failures.add("inconsistent_qualified_ohlc")
            expected[key] = value

        reader = csv.DictReader(io.StringIO(daily.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(reader.fieldnames or ()) != KEY + VALUES:
            raise ValueError("invalid_daily_columns")
        observed = {}
        for row in reader:
            key = tuple(row[k] for k in KEY)
            if None in row or not all(key):
                raise ValueError("invalid_daily_identity")
            if key in observed:
                failures.add("duplicate_daily_key")
            observed[key] = tuple(number(row[k]) for k in VALUES)
        if declared - expected.keys():
            failures.add("unobservable_declared_sessions")
        if expected.keys() - declared:
            failures.add("undeclared_trade_sessions")
        if (expected.keys() | declared) - observed.keys():
            failures.add("missing_daily_keys")
        if observed.keys() - declared or observed.keys() - expected.keys():
            failures.add("extra_daily_keys")
        if any(expected[k] != observed[k] for k in expected.keys() & observed.keys()):
            failures.add("ohlcv_mismatch")
    except (AttributeError, KeyError, TypeError, ValueError, UnicodeError, csv.Error):
        failures.add("invalid_reconciliation_input")
    return result(failures)


def result(failures):
    return {"status":"REJECTED_INPUT" if failures else "UNADJUSTED_PANEL_RECONCILED_NOT_PIT_CERTIFIED",
            "failures":sorted(failures), "empirical_validated":False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence","raw","daily"):
        parser.add_argument("--"+name, required=True,type=Path)
    parser.add_argument("--evaluation-utc",required=True)
    args = parser.parse_args()
    try:
        audit = reconcile(json.loads(args.evidence.read_bytes()), args.raw.read_bytes(),
                          args.daily.read_bytes(), evaluation_utc=args.evaluation_utc)
    except (OSError, ValueError):
        audit = result({"cannot_read_packet"})
    print(json.dumps(audit,sort_keys=True))
    return 2 if audit["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
