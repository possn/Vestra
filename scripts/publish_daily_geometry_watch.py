"""Aggregate all bounded fresh production-only geometry watch partitions, never previews."""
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
from daily_geometry_watch_due import partition_count
ATTEMPT_SCHEMA="vestra_heartbeat_geometry_attempt_v1"


class IncompleteChartCoverage(ValueError):
    def __init__(self,status):
        super().__init__("daily chart coverage below 75%")
        self.status=status
from daily_geometry_transition_research import validate_rows,make_archive
from prebreakout_structural_cycle import POLICY as CYCLE_POLICY, verified_initial_context, LOCAL_BASE_POLICY, local_base_watch_valid
from prebreakout_session_integrity import POLICY as CHART_SESSION_POLICY,publication_policy_valid,verified_us_capture_has_latest_session


def timestamp(value):
    dt=datetime.fromisoformat(value)
    if dt.tzinfo is None:raise ValueError("unqualified timestamp")
    return dt.astimezone(timezone.utc)


def aggregate(parts, now=None, *, require_research=False):
    now=now or datetime.now(timezone.utc)
    if not parts:raise ValueError("missing partitions")
    count=partition_count(parts[0].get("eligible_universe"))
    if len(parts)!=count or {x.get("partition") for x in parts}!=set(range(count)):
        raise ValueError("complete unique bounded partitions required")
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
    session_counts={}
    require_cycle=now.date().isoformat()>="2026-12-25"
    cycle_checks=0
    ohlcv=0;evals=0;checks=0;fresh_total=0;research_rows=[];local_rows=[];local_partitions=0
    for p in parts:
        if (p.get("purpose")!=PURPOSE or p.get("commit")!=commit or p.get("universe_sha256")!=index_hash
                or p.get("eligible_ticker_set_sha256")!=set_hash or p.get("eligible_universe")!=n
                or p.get("partition_count",4)!=count
                or p.get("probability_calibrated") is not False):
            raise ValueError("partition provenance mismatch or preview input")
        stamp=timestamp(p["generated_at"]);stamps.append(stamp)
        if not publication_policy_valid(p):raise ValueError("chart session policy missing")
        if p.get("chart_session_policy")==CHART_SESSION_POLICY:
            counts=(p.get("slot_adjudication") or {}).get("chart_session_integrity_counts")
            if (not isinstance(counts,dict) or any(type(v) is not int or v<0 for v in counts.values())
                    or set(counts)-{"known_us_sessions_complete","known_us_sessions_incomplete","calendar_not_verified"}
                    or sum(counts.values())>p.get("attempted",-1)):
                raise ValueError("invalid chart session integrity census")
            for key,value in counts.items():session_counts[key]=session_counts.get(key,0)+value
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
        if p.get("chart_session_policy")==CHART_SESSION_POLICY and valid>p["attempted"]-counts.get("known_us_sessions_incomplete",0):
            raise ValueError("missing US sessions counted in chart coverage")
        evals+=valid
        watch=p.get("heartbeat_geometry_first_watch") or {}
        if (watch.get("policy")!=GEOMETRY_FIRST_WATCH_POLICY or watch.get("captured_at")!=p["generated_at"]
                or watch.get("probability_calibrated") is not False or
                watch.get("scope")!="observed_recent_same_day_research_only" or not isinstance(watch.get("rows"),list)):
            raise ValueError("partition watch envelope invalid")
        if require_cycle:
            cycle_count=watch.get("structural_cycle_checks")
            if (watch.get("structural_cycle_policy")!=CYCLE_POLICY or watch.get("structural_cycle_check_budget")!=4
                    or type(cycle_count) is not int or not 0<=cycle_count<=4):
                raise ValueError("unverified structural cycle check budget or policy")
            cycle_checks+=cycle_count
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
                    or row.get("quote_identity_verified") is not True or row.get("liquidity_floor_met") is not True
                    or (require_cycle and not verified_initial_context(row))):
                raise ValueError("invalid watch row or carried preview")
            independent=row.get("independent_long_geometry")
            if independent is not None and (not isinstance(independent,dict)
                    or not stamp<=timestamp(independent["source_read_at"])<=now
                    or timestamp(independent["source_read_at"]).date()!=stamp.date()):
                raise ValueError("unverified independent geometry read clock")
            usd=row.get("usd_turnover20");group=row.get("cap_group_index_units")
            if group not in ("small_caps","mid_large_caps") or type(usd) not in (int,float) or not math.isfinite(usd) or usd<(1e6 if group=="small_caps" else 5e6):
                raise ValueError("unverified liquidity")
            identity=row.get("canonical_identity") or {}
            if identity.get("ticker")!=t or identity.get("quote_type")!="EQUITY" or not identity.get("currency") or not identity.get("name"):
                raise ValueError("incomplete exact listing identity")
            fresh.append({**row,"daily_partition":p["partition"]});fresh_names.add(t)
        local=p.get("heartbeat_local_base_watch")
        if p.get("heartbeat_early_cycle_stage") is not None and local is None:
            raise ValueError("missing local-base watch for measured stage")
        if local is not None:
            if (local.get("policy")!=LOCAL_BASE_POLICY or local.get("captured_at")!=p["generated_at"]
                    or local.get("scope")!="observed_recent_same_day_research_only"
                    or local.get("research_only") is not True or local.get("no_eligibility_effect") is not True
                    or local.get("probability_calibrated") is not False or not isinstance(local.get("rows"),list)):
                raise ValueError("invalid local-base watch envelope")
            local_partitions+=1
            names=set()
            for row in local["rows"]:
                t=row.get("ticker")
                if (t not in roster or t in names or row.get("verified_at")!=p["generated_at"]
                        or not local_base_watch_valid(row)
                        or not stamp<=timestamp(row["source_read_at"])<=now
                        or timestamp(row["source_read_at"]).date()!=stamp.date()):
                    raise ValueError("invalid or carried local-base research row")
                local_rows.append({**row,"daily_partition":p["partition"]});names.add(t)
        if require_research:
            block=p.get("daily_geometry_transition_capture") or {}
            captured=validate_rows(block,roster,p["generated_at"],watch)
            if p.get("chart_session_policy")==CHART_SESSION_POLICY and any(
                    not verified_us_capture_has_latest_session(row) for row in captured):
                raise ValueError("US session missing in near-transition capture")
            # Counts are independent of candidate display or identity checks.
            stages=p.get("heartbeat_geometry_first_research",{}).get("stage_counts",{})
            if any(sum(r["initial"]["stage"]==stage for r in captured)!=stages.get(stage,0)
                   for stage in ("approaching_sma150","fresh_sma150_reclaim")):
                raise ValueError("incomplete near-transition research capture")
            research_rows.extend({**r,"daily_partition":p["partition"]} for r in captured)
    if local_partitions not in (0,count):raise ValueError("incomplete local-base watch partitions")
    universe=sorted(seen)
    if len(universe)!=n or hashlib.sha256("\n".join(universe).encode()).hexdigest()!=set_hash:
        raise ValueError("incomplete eligible union")
    if any(roster!=universe[i::count] for i,roster in enumerate(memberships)):
        raise ValueError("unexpected partition membership")
    if (max(stamps)-min(stamps)).total_seconds()>900:raise ValueError("partitions too far apart")
    # Low coverage is different from zero opportunities. Publishing a misleading
    # empty list after a provider outage is worse than retaining dated evidence.
    publication=max(stamps).isoformat()
    policy_fields={"chart_session_policy":CHART_SESSION_POLICY,"chart_session_integrity_counts":session_counts} if all(
        p.get("chart_session_policy")==CHART_SESSION_POLICY for p in parts) else {}
    if evals/n<.75:
        raise IncompleteChartCoverage({"schema":ATTEMPT_SCHEMA,"status":"incomplete_chart_coverage",
            "generated_at":publication,**policy_fields,"source_commit":commit,"source_index_sha256":index_hash,
            "eligible_ticker_set_sha256":set_hash,
            "coverage":{"eligible":n,"attempted":len(universe),"distinct":len(universe),
                        "with_ohlcv":ohlcv,"daily_chart_evaluable":evals,"all_partitions_verified":True},
            "partition_captured_at":[p["generated_at"] for p in parts]})
    result={"schema":SCHEMA,"generated_at":publication,**policy_fields,
            "source_commit":commit,"source_index_sha256":index_hash,
            "eligible_ticker_set_sha256":set_hash,
            "coverage":{"eligible":n,"attempted":len(universe),"distinct":len(universe),
                        "with_ohlcv":ohlcv,"daily_chart_evaluable":evals,"all_partitions_verified":True},
            "partition_captured_at":[p["generated_at"] for p in parts],
            "heartbeat_geometry_first_watch":{"policy":GEOMETRY_FIRST_WATCH_POLICY,
                "captured_at":publication,"scope":"observed_recent_same_day_research_only",
                "probability_calibrated":False,"identity_checks":checks,"identity_check_budget":4*count,
                **({"structural_cycle_policy":CYCLE_POLICY,"structural_cycle_checks":cycle_checks,"structural_cycle_check_budget":4*count} if require_cycle else {}),
                "fresh_verified_count":fresh_total,"rows":sorted(fresh,key=geometry_first_watch_rank)[:12]}}
    if local_partitions==count:
        # Keep the canonical daily watch distinct. One chart per ticker;
        # never promote a research row to a strict VCP signal.
        local_rows=[r for r in local_rows if r["ticker"] not in fresh_names]
        local_rows.sort(key=lambda r:(r["local_base_evidence"]["gap_pct"],r["local_base_evidence"]["median_span_pct"],r["ticker"]))
        result["heartbeat_local_base_watch"]={"policy":LOCAL_BASE_POLICY,"scope":"observed_recent_same_day_research_only",
            "captured_at":publication,"research_only":True,"probability_calibrated":False,"no_eligibility_effect":True,
            "rows":local_rows[:4]}
    if require_research:
        result["daily_transition_archive"]=make_archive(result,research_rows)
    return result


def validate_current_index(feed, source_bytes, current_bytes, now=None):
    """Allow unrelated earnings updates, not changes to the exact eligible roster or watch identities."""
    from refresh_prebreakout_scanner import eligible_universe_tickers
    from equity_fund_identity import exclude_verified_funds, exclude_verified_warrants
    from prebreakout_blank_check_identity import exclude_verified_blank_checks
    from prebreakout_listing_class import exclude_reviewed_retired_listings
    now=now or datetime.now(timezone.utc)
    if not publication_policy_valid(feed) or feed.get("schema")!=SCHEMA or hashlib.sha256(source_bytes).hexdigest()!=feed.get("source_index_sha256"):
        raise ValueError("published source index does not match the scan")
    if not 0<=(now-timestamp(feed["generated_at"])).total_seconds()<1800:
        raise ValueError("obsolete aggregate")
    snapshots=[]
    for raw in (source_bytes,current_bytes):
        stocks=json.loads(raw)["stocks"]
        stocks,_=exclude_verified_funds(stocks,now.date())
        stocks,_=exclude_verified_warrants(stocks,now.date())
        stocks,_=exclude_verified_blank_checks(stocks,now.date())
        stocks,_=exclude_reviewed_retired_listings(stocks,now.date())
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
    local_rows=feed.get("heartbeat_local_base_watch",{}).get("rows",[])
    for row in local_rows:
        if not local_base_watch_valid(row):raise ValueError("invalid local-base watch at publish")
    for row in [*feed["heartbeat_geometry_first_watch"]["rows"],*local_rows]:
        ticker=row["ticker"]
        for by in snapshots:
            record=by.get(ticker)
            if not isinstance(record,dict) or {k:record.get(k) for k in ("ticker","name","currency","quote_type")}!=row["canonical_identity"]:
                raise ValueError("watch identity changed since capture")
            cap=record.get("market_cap")
            if type(cap) not in (int,float) or not math.isfinite(cap) or (
                "small_caps" if cap<2e9 else "mid_large_caps")!=row["cap_group_index_units"]:
                raise ValueError("watch cap/turnover lane changed")
    research=feed.get("daily_transition_archive")
    if research is not None:
        for row in research["rows"]:
            identity=row.get("canonical_identity")
            # Preserve unavailable observations, but never silently turn a changed
            # listing into a control or treatment.
            if identity is None:
                if row["arm"] in ("watch","control"):raise ValueError("missing research identity")
                continue
            for by in snapshots:
                record=by.get(row["ticker"])
                if not isinstance(record,dict) or {k:record.get(k) for k in ("ticker","name","currency","quote_type")}!=identity:
                    raise ValueError("research identity changed since capture")
                cap=record.get("market_cap")
                if type(cap) not in (int,float) or not math.isfinite(cap) or (
                    "small_caps" if cap<2e9 else "mid_large_caps")!=row["initial"]["cap_group_index_units"]:
                    raise ValueError("research cap lane changed")
        research["publication_index_sha256"]=hashlib.sha256(current_bytes).hexdigest()
        research["publication_membership_reverified"]=True
    return {**feed,"publication_index_sha256":hashlib.sha256(current_bytes).hexdigest(),
            "publication_membership_reverified":True}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input-dir",type=Path)
    parser.add_argument("--aggregate",type=Path)
    parser.add_argument("--source-index",type=Path)
    parser.add_argument("--current-index",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--research-output",type=Path)
    parser.add_argument("--incomplete-status-output",type=Path)
    args=parser.parse_args()
    if args.aggregate:
        if not args.source_index or not args.current_index:parser.error("both indexes are required")
        result=validate_current_index(json.loads(args.aggregate.read_text()),args.source_index.read_bytes(),args.current_index.read_bytes())
    else:
        if not args.input_dir:parser.error("input directory required")
        files=sorted(args.input_dir.glob("*/summary.json"))
        try:
            result=aggregate([json.loads(p.read_text()) for p in files],require_research=True)
        except IncompleteChartCoverage as error:
            if args.incomplete_status_output is None:
                raise
            # Diagnostic only, never an empty Watch feed or archive.
            args.incomplete_status_output.write_text(json.dumps(error.status,separators=(",",":"))+"\n")
            print("Incomplete daily geometry chart coverage:",error.status["coverage"])
            return
    if args.research_output:
        research=result.pop("daily_transition_archive",None)
        if research is None or research.get("publication_membership_reverified") is not True:
            raise ValueError("missing verified daily research archive")
        args.research_output.write_text(json.dumps(research,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n")
    args.output.write_text(json.dumps(result,ensure_ascii=False,separators=(",",":"))+"\n")
    print("Validated daily geometry watch:",result["coverage"],"fresh:",result["heartbeat_geometry_first_watch"]["fresh_verified_count"])


if __name__=="__main__":main()
