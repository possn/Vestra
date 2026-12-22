"""Aggregate four fresh production-only geometry watch partitions, never previews."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import math
import re

from refresh_prebreakout_scanner import (
    GEOMETRY_FIRST_WATCH_POLICY, geometry_first_watch_kind, geometry_first_watch_rank,
)

SCHEMA="vestra_heartbeat_geometry_watch_daily_v1"
PURPOSE="production_daily_geometry_watch_capture"
PARTITIONS=4


def timestamp(value):
    dt=datetime.fromisoformat(value)
    if dt.tzinfo is None:raise ValueError("unqualified timestamp")
    return dt.astimezone(timezone.utc)


def aggregate(parts, now=None):
    now=now or datetime.now(timezone.utc)
    if len(parts)!=PARTITIONS or {x.get("partition") for x in parts}!=set(range(PARTITIONS)):
        raise ValueError("four unique partitions required")
    parts=sorted(parts,key=lambda p:p["partition"])
    first=parts[0]
    commit=first.get("commit");index_hash=first.get("universe_sha256");set_hash=first.get("eligible_ticker_set_sha256")
    if not isinstance(commit,str) or not re.fullmatch(r"[a-f0-9]{40}",commit):
        raise ValueError("invalid code identity")
    if not all(isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v) for v in (index_hash,set_hash)):
        raise ValueError("invalid index/eligible identity")
    n=first.get("eligible_universe")
    if type(n) is not int or n<=0:raise ValueError("invalid eligible denominator")
    memberships=[];stamps=[];fresh=[];fresh_names=set();seen=set()
    ohlcv=0;evals=0;checks=0;fresh_total=0
    for p in parts:
        if (p.get("purpose")!=PURPOSE or p.get("commit")!=commit or p.get("universe_sha256")!=index_hash
                or p.get("eligible_ticker_set_sha256")!=set_hash or p.get("eligible_universe")!=n
                or p.get("probability_calibrated") is not False):
            raise ValueError("partition provenance mismatch or preview input")
        stamp=timestamp(p["generated_at"]);stamps.append(stamp)
        if stamp.date()!=now.date() or not 0<=(now-stamp).total_seconds()<1800:
            raise ValueError("partition not from this half-hour production run")
        roster=p.get("partition_tickers")
        if not isinstance(roster,list) or not all(isinstance(t,str) and re.fullmatch(r"[A-Z0-9.^-]{1,18}",t) for t in roster):
            raise ValueError("invalid roster")
        if len(set(roster))!=len(roster) or set(roster)&seen or len(roster)!=p.get("attempted"):
            raise ValueError("duplicate or unobserved partition member")
        if not (0<len(roster)<=500 and type(p.get("with_ohlcv")) is int and
                0<p["with_ohlcv"]<=len(roster)):raise ValueError("missing provider coverage")
        memberships.append(roster);seen.update(roster);ohlcv+=p["with_ohlcv"]
        valid=(p.get("slot_adjudication") or {}).get("daily_chart_evaluable")
        if type(valid) is not int or not 0<=valid<=p["with_ohlcv"]:raise ValueError("invalid chart coverage")
        evals+=valid
        watch=p.get("heartbeat_geometry_first_watch") or {}
        if (watch.get("policy")!=GEOMETRY_FIRST_WATCH_POLICY or watch.get("captured_at")!=p["generated_at"]
                or watch.get("probability_calibrated") is not False or
                watch.get("scope")!="observed_recent_same_day_research_only" or not isinstance(watch.get("rows"),list)):
            raise ValueError("partition watch envelope invalid")
        check=watch.get("identity_checks")
        if type(check) is not int or not 0<=check<=4:raise ValueError("identity budget violated")
        checks+=check
        fresh_count=watch.get("fresh_verified_count")
        if type(fresh_count) is not int or fresh_count<0 or len(watch["rows"])!=min(fresh_count,12):
            raise ValueError("carried or incomplete fresh watch count")
        fresh_total+=fresh_count
        for row in watch["rows"]:
            t=row.get("ticker");kind=geometry_first_watch_kind(row)
            if (t not in roster or t in fresh_names or row.get("verified_at")!=p["generated_at"]
                    or kind is None or kind!=row.get("watch_kind")
                    or row.get("quote_identity_verified") is not True or row.get("liquidity_floor_met") is not True):
                raise ValueError("invalid watch row or carried preview")
            usd=row.get("usd_turnover20");group=row.get("cap_group_index_units")
            if group not in ("small_caps","mid_large_caps") or type(usd) not in (int,float) or not math.isfinite(usd) or usd<(1e6 if group=="small_caps" else 5e6):
                raise ValueError("unverified liquidity")
            identity=row.get("canonical_identity") or {}
            if identity.get("ticker")!=t or identity.get("quote_type")!="EQUITY" or not identity.get("currency") or not identity.get("name"):
                raise ValueError("incomplete exact listing identity")
            fresh.append({**row,"daily_partition":p["partition"]});fresh_names.add(t)
    universe=sorted(seen)
    if len(universe)!=n or hashlib.sha256("\n".join(universe).encode()).hexdigest()!=set_hash:
        raise ValueError("incomplete eligible union")
    if any(roster!=universe[i::PARTITIONS] for i,roster in enumerate(memberships)):
        raise ValueError("unexpected partition membership")
    if (max(stamps)-min(stamps)).total_seconds()>900:raise ValueError("partitions too far apart")
    # Low coverage is different from zero opportunities. Publishing a misleading
    # empty list after a provider outage is worse than retaining dated evidence.
    if evals/n<.75:raise ValueError("daily chart coverage below 75%")
    publication=max(stamps).isoformat()
    return {"schema":SCHEMA,"generated_at":publication,
            "source_commit":commit,"source_index_sha256":index_hash,
            "eligible_ticker_set_sha256":set_hash,
            "coverage":{"eligible":n,"attempted":len(universe),"distinct":len(universe),
                        "with_ohlcv":ohlcv,"daily_chart_evaluable":evals,"all_partitions_verified":True},
            "partition_captured_at":[p["generated_at"] for p in parts],
            "heartbeat_geometry_first_watch":{"policy":GEOMETRY_FIRST_WATCH_POLICY,
                "captured_at":publication,"scope":"observed_recent_same_day_research_only",
                "probability_calibrated":False,"identity_checks":checks,"identity_check_budget":16,
                "fresh_verified_count":fresh_total,"rows":sorted(fresh,key=geometry_first_watch_rank)[:12]}}


def validate_current_index(feed, source_bytes, current_bytes, now=None):
    """Allow unrelated earnings updates, not changes to the exact eligible roster or watch identities."""
    from refresh_prebreakout_scanner import eligible_universe_tickers
    from equity_fund_identity import exclude_verified_funds
    now=now or datetime.now(timezone.utc)
    if feed.get("schema")!=SCHEMA or hashlib.sha256(source_bytes).hexdigest()!=feed.get("source_index_sha256"):
        raise ValueError("published source index does not match the scan")
    if not 0<=(now-timestamp(feed["generated_at"])).total_seconds()<1800:
        raise ValueError("obsolete aggregate")
    snapshots=[]
    for raw in (source_bytes,current_bytes):
        stocks=json.loads(raw)["stocks"]
        stocks,_=exclude_verified_funds(stocks,now.date())
        eligible=eligible_universe_tickers(stocks)
        digest=hashlib.sha256("\n".join(sorted(eligible)).encode()).hexdigest()
        if digest!=feed["eligible_ticker_set_sha256"] or len(eligible)!=feed["coverage"]["eligible"]:
            raise ValueError("eligible roster changed since capture")
        by={}
        for stock in stocks:
            if isinstance(stock,dict) and stock.get("ticker") in eligible:
                ticker=stock["ticker"]
                by[ticker]=stock if ticker not in by else None
        snapshots.append(by)
    for row in feed["heartbeat_geometry_first_watch"]["rows"]:
        ticker=row["ticker"]
        for by in snapshots:
            record=by.get(ticker)
            if not isinstance(record,dict) or {k:record.get(k) for k in ("ticker","name","currency","quote_type")}!=row["canonical_identity"]:
                raise ValueError("watch identity changed since capture")
            cap=record.get("market_cap")
            if type(cap) not in (int,float) or not math.isfinite(cap) or (
                "small_caps" if cap<2e9 else "mid_large_caps")!=row["cap_group_index_units"]:
                raise ValueError("watch cap/turnover lane changed")
    return {**feed,"publication_index_sha256":hashlib.sha256(current_bytes).hexdigest(),
            "publication_membership_reverified":True}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input-dir",type=Path)
    parser.add_argument("--aggregate",type=Path)
    parser.add_argument("--source-index",type=Path)
    parser.add_argument("--current-index",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if args.aggregate:
        if not args.source_index or not args.current_index:parser.error("both indexes are required")
        result=validate_current_index(json.loads(args.aggregate.read_text()),args.source_index.read_bytes(),args.current_index.read_bytes())
    else:
        if not args.input_dir:parser.error("input directory required")
        files=sorted(args.input_dir.glob("*/summary.json"))
        result=aggregate([json.loads(p.read_text()) for p in files])
    args.output.write_text(json.dumps(result,ensure_ascii=False,separators=(",",":"))+"\n")
    print("Validated daily geometry watch:",result["coverage"],"fresh:",result["heartbeat_geometry_first_watch"]["fresh_verified_count"])


if __name__=="__main__":main()
