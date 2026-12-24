#!/usr/bin/env python3
"""Retrieve adjusted *completed* daily closes for archived point-in-time cohorts.

Data come from independent Yahoo Finance historical downloads (auto_adjust=True).
Never backfill scanner signals; never evaluate intraday unfinished bars.
A failed price download is an error, not zero performance.
"""
from __future__ import annotations
import argparse
import json
import math
import os
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from numbers import Real
from build_prebreakout_forward_cohorts import cohorts, build, research_anchor_cases
from prebreakout_negative_controls_forward import archived_cases, compare as compare_negative_controls
from prebreakout_ma_geometry_forward import (
    CERTIFIED_JOINT_CANDIDATE_BUDGET, select as select_ma_geometry, compare as compare_ma_geometry,
)
from nyse_arca_core_calendar import POLICY as SPY_CALENDAR_POLICY, core_sessions, validate_core_sessions
from prebreakout_joint_outcome_forward import TOTAL, plan_pairs, report as report_certified_joint

from prebreakout_emerging_forward import select as select_emerging, compare as compare_emerging
from prebreakout_heartbeat_forward import select as select_heartbeat, report as report_heartbeat

ROOT=Path(__file__).resolve().parents[1]

class BenchmarkUnavailable(ValueError):
    """Full benchmark-dependent evaluation cannot proceed."""

def completed_bars(frame, today):
    """Normalize a Yahoo frame to an unambiguous UTC-date daily close series."""
    if frame is None or getattr(frame,"empty",True):
        raise ValueError("missing price history")
    result=[]; dates=set()
    if "Close" not in frame.columns:raise ValueError("missing adjusted Close")
    for stamp, row in frame.iterrows():
        day=stamp.date()
        if day>=today:continue   # current UTC session may still be forming
        value=float(row["Close"])
        if day in dates or not math.isfinite(value) or value<=0:
            raise ValueError("duplicate or invalid adjusted closing price")
        dates.add(day)
        result.append({"date":day.isoformat(),"close":value})
    if not result:raise ValueError("no completed daily prices")
    return sorted(result,key=lambda x:x["date"])

def retained_prefix_after_terminal_null(frame,today):
    """Reuse only dated prior observations, never replace a missing close."""
    if frame is None or getattr(frame,"empty",True) or "Close" not in frame.columns:
        return None
    try:
        completed=[(stamp.date(),row["Close"]) for stamp,row in frame.iterrows()
                   if stamp.date()<today]
    except (AttributeError,TypeError,ValueError,KeyError,OverflowError):
        return None
    if len(completed)<2 or any(a[0]>=b[0] for a,b in zip(completed,completed[1:])):
        return None
    end, value=completed[-1]
    if value is not None and not (isinstance(value,Real) and math.isnan(value)):
        return None
    try:
        # Interior nulls/invalid values still fail the original strict reader.
        rows=completed_bars(frame,end)
    except (TypeError,ValueError,KeyError,OverflowError):
        return None
    return rows,completed_ohlcv(frame,end),end.isoformat()


def completed_ohlcv(frame,today,*,start=None,end=None):
    """Return complete adjusted OHLCV or None; never synthesize missing fields."""
    if frame is None or getattr(frame,"empty",True):
        return None
    if not all(k in frame.columns for k in ("Close","High","Low","Volume")):
        return None
    result=[];days=set()
    for stamp,row in frame.iterrows():
        day=stamp.date()
        if day>=today or (start is not None and day<start) or (end is not None and day>end):
            continue
        try:
            close,high,low,volume=(float(row[k]) for k in ("Close","High","Low","Volume"))
        except (KeyError,TypeError,ValueError,OverflowError):
            return None
        if (day in days or not all(math.isfinite(v) for v in (close,high,low,volume))
                or not 0<low<=close<=high or volume<=0):
            return None
        days.add(day)
        result.append({"date":day.isoformat(),"close":close,"high":high,"low":low,"volume":volume})
    return sorted(result,key=lambda x:x["date"]) if result else None

def geometry_history(cases, downloader, today, end, geometry_downloads, *, full_selection=False,replay_basis=None):
    output={}; failed={}
    for case in cases:
        ticker=case["ticker"]
        anchor_date=date.fromisoformat(case["initial"]["last_session"])
        # New daily captures freeze up to 300 sessions, including competing
        # longer bases. Use their exact first captured date instead of the
        # legacy 430-day approximation (which can omit required bars).
        # Do not change any legacy research request window.
        start_date=(case["selection_input"]["first_session"]
                    if full_selection and case.get("selection_input")
                    else (anchor_date-timedelta(days=430)).isoformat())
        from same_response_ohlcv import POLICY as SAME_RESPONSE_POLICY
        policy=(case.get("selection_input") or {}).get("normalization_policy") if full_selection else None
        exact=policy==SAME_RESPONSE_POLICY
        # A normalized new daily series must never borrow the legacy adjusted
        # cache. Older immutable captures retain their original route and hashes.
        key=(ticker,anchor_date,start_date,policy) if exact else (ticker,anchor_date,start_date)
        if key not in geometry_downloads:
            try:
                frame=downloader(ticker,start=start_date,end=end,
                    auto_adjust=not exact,progress=False,threads=False,multi_level_index=False,
                    **({"repair":False} if exact else {}))
                if exact:
                    from refresh_prebreakout_scanner import dataframe_bars,completed_sessions
                    from same_response_ohlcv import adjusted_from_raw_bars,raw_basis_proof
                    raw=completed_sessions(dataframe_bars(frame,include_reported_adjusted_close=True),today)
                    rows,_=adjusted_from_raw_bars(raw)
                    basis=raw_basis_proof(raw,rows,case.get("selection_input") or {})
                    dates=[b["date"] for b in rows]
                    ohlcv=(rows if rows and dates==sorted(set(dates))
                        and all(date.fromisoformat(d).isoformat()==d for d in dates)
                        and all(type(b[k]) in (int,float) and math.isfinite(b[k]) for b in rows for k in ("close","high","low","volume"))
                        and all(0<b["low"]<=b["close"]<=b["high"] and b["volume"]>0 for b in rows) else None)
                else:
                    ohlcv=completed_ohlcv(frame,today)
                geometry_downloads[key]=(ohlcv,None if ohlcv is not None else "incomplete_adjusted_ohlcv",basis) if exact else (ohlcv,None if ohlcv is not None else "incomplete_adjusted_ohlcv")
            except Exception as exc:
                geometry_downloads[key]=(None,type(exc).__name__)
        cached=geometry_downloads[key]
        series,error=cached[:2]
        if exact and replay_basis is not None and len(cached)==3:
            replay_basis[ticker]=cached[2]
        if error is None:output[ticker]=series
        else:failed[ticker]=error
    return output,failed


def gather(archive:Path, downloader, now=None, *, require_core_calendar=False):
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError("UTC clock required")
    today=now.astimezone(timezone.utc).date()
    items=cohorts(archive)
    if not items:raise ValueError("no immutable historical cohorts")
    earliest=min(datetime.fromisoformat(c["published_at"]).date() for c in items)
    # A forward breakout needs 20 *prior* completed volume sessions; preserve a full historical buffer.
    start_day=earliest-timedelta(days=90)
    if require_core_calendar:
        core_sessions(start_day,today)  # Reject uncovered schedule before price requests.
    start=start_day.isoformat()
    end=(today+timedelta(days=1)).isoformat()
    # Query only a bounded research subset in addition to already-qualified
    # cohorts. These names remain a separate observational study, never
    # additional published signals or a claim of whole-universe coverage.
    research=research_anchor_cases(archive,limit=25)
    controls=archived_cases(archive,per_group=16)
    control_tickers={case["ticker"] for group in controls["groups"].values() for case in group}
    ma_geometry=select_ma_geometry(archive,per_group=32)
    # Distinct prospective v2: only snapshots after its precommitted start
    # and only genuinely below unbroken resistance at initial observation.
    at_risk=select_ma_geometry(archive,per_group=32,at_risk_only=True)
    ma_geometry_tickers={case["ticker"] for group in ma_geometry["groups"].values() for case in group}
    at_risk_tickers={case["ticker"] for group in at_risk["groups"].values() for case in group}
    joint = select_ma_geometry(archive, per_group=32, at_risk_only=True, joint_only=True)
    _, joint_candidates, joint_pairs = plan_pairs(archive, joint)
    # The generic v2 quotas can omit the exact control selected by joint_only.
    # Request only the frozen matched arms and standalone candidates, not an
    # alternate control picked based on availability or eventual outcomes.
    scoped_cases = [case for group in at_risk["groups"].values() for case in group]
    joint_cases = joint_candidates + [control for _, control in joint_pairs]
    joint_tickers = {case["ticker"] for case in joint_cases}
    scoped_cases += joint_cases
    certified_joint=select_ma_geometry(
        archive,per_group=CERTIFIED_JOINT_CANDIDATE_BUDGET,
        at_risk_only=True,joint_only=True,certified_joint=True)
    _, certified_candidates, certified_pairs=plan_pairs(archive,certified_joint)
    certified_tickers={c["ticker"] for c in certified_candidates}
    certified_tickers.update(control["ticker"] for _,control in certified_pairs)
    emerging=select_emerging(archive)
    emerging_tickers={case['ticker'] for group in emerging['groups'].values() for case in group}
    tickers=sorted(set(c["ticker"] for c in items)
                   |set(c["ticker"] for c in research)|control_tickers|ma_geometry_tickers|at_risk_tickers|joint_tickers|emerging_tickers)
    certified_extra=sorted(certified_tickers-set(tickers)-{"SPY"})
    tickers=sorted(set(tickers)|certified_tickers)
    prices={}; event_prices={}; failures={}
    recovered_after_retry=[]
    retained_prices={}; retained_events={}; retained_terminal_null={}
    # Price evidence cannot be built without its reference calendar. Fail
    # before any asset requests if both benchmark attempts are unusable.
    for ticker in ("SPY", *(t for t in tickers if t!="SPY")):
        # One bounded retry for intermittent Yahoo empty/error frames.
        # Identical source, date range, adjustment rules; no substitute data.
        for attempt in (1,2):
            frame=None
            try:
                frame=downloader(ticker,start=start,end=end,auto_adjust=True,
                                 progress=False,threads=False,multi_level_index=False)
                close_rows=completed_bars(frame,today)
                if ticker=="SPY" and require_core_calendar:
                    validate_core_sessions(close_rows,start_day,today)
                ohlcv=completed_ohlcv(frame,today)
                prices[ticker]=close_rows
                if ohlcv is not None:event_prices[ticker]=ohlcv
                if attempt==2:recovered_after_retry.append(ticker)
                break
            except Exception as exc:
                if attempt==2:
                    if ticker=="SPY":
                        raise BenchmarkUnavailable("benchmark SPY adjusted closes unavailable: "+str(exc)) from exc
                    failures[ticker]=type(exc).__name__
                    retained=retained_prefix_after_terminal_null(frame,today)
                    if retained is not None:
                        rows,candles,missing=retained
                        retained_prices[ticker]=rows
                        if candles is not None:
                            retained_events[ticker]=candles
                        retained_terminal_null[ticker]={
                            "missing_session":missing,
                            "last_verified_close_session":rows[-1]["date"],
                            "ohlcv_prefix_retained":candles is not None,
                        }

    # A single invalid OLD daily bar can invalidate an entire long downloaded
    # frame. For v2 ONLY, make one additional bounded, same-provider probe
    # around the original frozen at-risk observation. It may rescue complete
    # adjusted OHLCV without reclassifying the ticker or weakening the
    # independent same-session pivot reconciliation in breakout_event().
    # Never feed this shorter price series into legacy returns/cohorts.
    v2_event_prices=dict(event_prices)
    joint_window_recovered={}
    joint_by_ticker={}
    for case in joint_cases:
        joint_by_ticker.setdefault(case["ticker"], []).append(case)
    spy_sessions=[date.fromisoformat(row["date"]) for row in prices["SPY"]]
    scoped_attempted=[]
    scoped_recovered=[]
    scoped_unknown={}
    for ticker in sorted((at_risk_tickers|joint_tickers)-set(event_prices)):
        cases=[case for case in scoped_cases if case["ticker"]==ticker]
        if not cases:
            continue
        try:
            anchor=min(datetime.fromisoformat(c["signal_session"]).date() for c in cases)
            scoped_start=(anchor-timedelta(days=60)).isoformat()
            scoped_attempted.append(ticker)
            frame=downloader(ticker,start=scoped_start,end=end,auto_adjust=True,
                             progress=False,threads=False,multi_level_index=False)
            ohlcv=completed_ohlcv(frame,today)
            if ohlcv is None:
                scoped_unknown[ticker]="incomplete_adjusted_ohlcv"
                windows=joint_by_ticker.get(ticker, [])
                # Never replace a shared ticker input with a slice tied to
                # only one of several independent capture windows.
                if len(windows)==1:
                    case=windows[0]
                    # An invalid bar outside the frozen study window cannot
                    # erase its outcome. No candle inside the study bounds
                    # is altered, and this slice is not used by other cohorts.
                    proof=case.get("frozen_base_window") or {}
                    start_day=proof.get("base_start_session")
                    cutoff=datetime.fromisoformat(case["observed_at"]).astimezone(timezone.utc).date()
                    future=[day for day in spy_sessions if day>cutoff][:TOTAL]
                    if isinstance(start_day,str):
                        joint_slice=completed_ohlcv(
                            frame,today,start=date.fromisoformat(start_day),
                            end=future[-1] if future else cutoff)
                        if joint_slice is not None:
                            joint_window_recovered[ticker]=joint_slice
            else:
                # This is a distinct research-only price input: breakout_event
                # independently checks the archived close/pivot and requires
                # 20 genuine prior valid volume bars for any confirmation.
                v2_event_prices[ticker]=ohlcv
                scoped_recovered.append(ticker)
        except (ValueError,TypeError,KeyError,OverflowError,ConnectionError,TimeoutError) as exc:
            scoped_unknown[ticker]=type(exc).__name__
        except Exception as exc:
            scoped_unknown[ticker]=type(exc).__name__

    # Heartbeat resistance can be 260 sessions old; do not change the
    # existing classic research download window or contaminate its results.
    heartbeat=select_heartbeat(archive)
    heartbeat_prices={}
    heartbeat_failures={}
    for case in heartbeat:
        ticker=case["ticker"]
        anchor=datetime.fromisoformat(case["initial"]["last_session"]).date()
        try:
            frame=downloader(ticker,start=(anchor-timedelta(days=430)).isoformat(),end=end,
                auto_adjust=True,progress=False,threads=False,multi_level_index=False)
            ohlcv=completed_ohlcv(frame,today)
            if ohlcv is None:
                heartbeat_failures[ticker]="incomplete_adjusted_ohlcv"
            else:
                heartbeat_prices[ticker]=ohlcv
        except Exception as exc:
            heartbeat_failures[ticker]=type(exc).__name__
    from prebreakout_anticipatory_forward import select as select_early, report as report_early
    early,early_total=select_early(archive)
    early_prices={}
    early_failures={}
    for case in early:
        ticker=case["ticker"]
        anchor_date=date.fromisoformat(case["initial"]["last_session"])
        try:
            frame=downloader(ticker,start=(anchor_date-timedelta(days=430)).isoformat(),end=end,
                auto_adjust=True,progress=False,threads=False,multi_level_index=False)
            ohlcv=completed_ohlcv(frame,today)
            if ohlcv is None:early_failures[ticker]="incomplete_adjusted_ohlcv"
            else:early_prices[ticker]=ohlcv
        except Exception as exc:
            early_failures[ticker]=type(exc).__name__
    from prebreakout_anticipatory_forward import (
        select_geometry_comparison,report_geometry_comparison,
        select_published_geometry_watch,report_published_geometry_watch,
        select_daily_chart_review,report_daily_chart_review,
    )
    geometry_groups,geometry_totals=select_geometry_comparison(archive)
    watch,watch_total=select_published_geometry_watch(archive,as_of=today)
    verified_watch,verified_watch_total=select_published_geometry_watch(
        archive,as_of=today,verified_on_existing_tickers={c["ticker"] for c in watch})
    geometry_downloads={}
    def geometry_history_cached(cases, *, full_selection=False):
        return geometry_history(cases, downloader, today, end, geometry_downloads, full_selection=full_selection)
    geometry_prices,geometry_failures=geometry_history_cached(
        c for group in geometry_groups.values() for c in group)
    watch_prices,watch_failures=geometry_history_cached(watch)
    chart_review,chart_review_total=select_daily_chart_review(archive,as_of=today)
    chart_prices,chart_failures=geometry_history_cached(chart_review)
    daily_report=daily_transition_report(archive,downloader,today,geometry_downloads)

    # Joint research uses the same bounded at-risk capture set as v2.
    # Do not let its scoped recovery alter the classic breakout results.
    # Only the fixed historical builder receives clipped observations;
    # all separate research, Watch and joint collections keep their inputs.
    results=build(archive,{**prices,**retained_prices},prices["SPY"],
                  event_prices={**event_prices,**retained_events},
                  joint_event_prices={**v2_event_prices,**joint_window_recovered})
    if require_core_calendar:
        joint_report=results["pre_pivot_joint_outcome_forward"]
        joint_report["calendar_is_exact_observed_spy_sessions_not_independently_verified"]=False
        joint_report["benchmark_core_calendar"]=SPY_CALENDAR_POLICY
    certified_result=report_certified_joint(archive,certified_joint,v2_event_prices,prices["SPY"])
    certified_result.update(
        cohort_start_utc=certified_joint["not_before_instrumented_utc"],
        cohort_candidate_budget=CERTIFIED_JOINT_CANDIDATE_BUDGET,
        cohort_price_ticker_budget=2*CERTIFIED_JOINT_CANDIDATE_BUDGET,
        additional_price_tickers_requested=certified_extra,
        archive_capture_readiness=certified_joint["capture_readiness"],
        requires_fresh_published_liquidity_verified_candidate=True,
        structural_candidates_without_fresh_published_signal_excluded=certified_joint[
            "excluded_reasons"].get("candidate_lacks_fresh_published_liquidity_verified_signal",0),
        separate_from_legacy_first_capture_cohort=True,
    )
    if require_core_calendar:
        certified_result["calendar_is_exact_observed_spy_sessions_not_independently_verified"]=False
        certified_result["benchmark_core_calendar"]=SPY_CALENDAR_POLICY
    results["prospective_certified_pre_pivot_joint_outcomes"]=certified_result
    results["geometry_first_forward"]=report_geometry_comparison(geometry_groups,geometry_totals,geometry_prices)
    results["geometry_first_forward"]["download_failures"]=geometry_failures
    results["geometry_watch_forward"]=report_published_geometry_watch(watch,watch_total,watch_prices,benchmark=prices["SPY"])
    results["geometry_watch_forward"]["download_failures"]=watch_failures
    verified_results=report_published_geometry_watch(
        verified_watch,verified_watch_total,watch_prices,benchmark=prices["SPY"])
    verified_results.update(
        cohort_policy="first_archived_verified_pre_pivot_geometry_watch_per_ticker",
        inherited_legacy_watch_download_budget=True,
        frozen_capture_proof_required=True,
        overflow_policy="same_tickers_as_existing_watch_download_slice",
        download_failures={c["ticker"]:watch_failures[c["ticker"]] for c in verified_watch
                           if c["ticker"] in watch_failures})
    results["geometry_watch_forward"]["verified_pre_pivot_cohort"]=verified_results
    results["daily_chart_review_forward"]=report_daily_chart_review(chart_review,chart_review_total,chart_prices)
    results["daily_chart_review_forward"]["download_failures"]=chart_failures
    results["daily_geometry_transition_forward"]=daily_report

    results["anticipatory_forward"]=report_early(early,early_total,early_prices)
    results["anticipatory_forward"]["download_failures"]=early_failures
    results["heartbeat_forward"]=report_heartbeat(heartbeat,heartbeat_prices)
    results["heartbeat_forward"]["download_failures"]=heartbeat_failures
    from train_heartbeat_breakout import prospective_report, retrospective_report
    # Add disjoint long histories already downloaded for the anticipatory cohort.
    # Heartbeat's original series win for shared tickers; never stitch candles.
    replay_prices={**early_prices,**heartbeat_prices}
    results["heartbeat_historical_training"]=retrospective_report(replay_prices,today)
    from heartbeat_production_lineage_audit import audit_production_lineage
    results["heartbeat_production_lineage_audit"]=audit_production_lineage(
        archive,replay_prices,today,benchmark=prices["SPY"],evaluated_at=now.isoformat())
    results["heartbeat_historical_training"]["unique_input_histories"]={
        "heartbeat":len(heartbeat_prices),"additional_anticipatory":len(replay_prices)-len(heartbeat_prices),
    }
    results["heartbeat_prospective_training"]=prospective_report(
        archive,heartbeat_prices,today,reuse_series={**event_prices,**early_prices})
    from prebreakout_heartbeat_forward import select_demand_pairs, report_demand_pairs
    results["heartbeat_forward"]["pre_pivot_demand_validation"]=report_demand_pairs(
        select_demand_pairs(archive), heartbeat_prices)
    results["negative_controls_forward"]=compare_negative_controls(archive,event_prices,per_group=16)
    results["independent_ma_geometry_forward"]=compare_ma_geometry(ma_geometry,event_prices)
    results["independent_ma_geometry_at_risk_forward"]=compare_ma_geometry(at_risk,v2_event_prices)
    results["emerging_base_forward"]=compare_emerging(emerging,event_prices,prices['SPY'],archive=archive)
    results["price_metadata"]={"provider":"yahoo_finance","auto_adjust":True,
        "completed_before_utc_date":today.isoformat(),"benchmark":"SPY",
        "benchmark_core_calendar":SPY_CALENDAR_POLICY if require_core_calendar else None,
        "downloaded":len(prices),"complete_ohlcv":len(event_prices),"failed":failures,
        "historical_prefixes_retained_after_terminal_null":retained_terminal_null,
        "research_anchor_tickers_requested":len(set(c["ticker"] for c in research)),
        "research_subset_limit":25,
        "negative_control_tickers_requested":len(control_tickers),
        "negative_control_budget_max":48,
        "ma_geometry_tickers_requested":len(ma_geometry_tickers),
        "ma_geometry_at_risk_tickers_requested":len(at_risk_tickers),
        "ma_geometry_at_risk_budget_max":128,
        "joint_frozen_arm_tickers_requested":sorted(joint_tickers),
        "joint_arm_downloads_outside_generic_at_risk":sorted(joint_tickers-at_risk_tickers),
        "joint_bounded_input_recovered_only":sorted(joint_window_recovered),
        "v2_scoped_same_provider_probe_attempted":scoped_attempted,
        "v2_scoped_complete_ohlcv_recovered":scoped_recovered,
        "v2_scoped_not_recovered":scoped_unknown,
        "v2_scoped_probe_policy":"one additional same-source auto-adjusted 60-calendar-day pre-anchor request, v2 at-risk and joint outcomes only; original pivot remains independently reconciled",
        "ma_geometry_budget_max":128,
        "recovered_after_single_retry":sorted(recovered_after_retry),
        "retry_policy":"at_most_two_same_source_requests_only_on_download_or_close_failure"}
    return results


def daily_transition_report(archive,downloader,today,cache=None):
    """Daily research has its own calendar and no SPY-relative return."""
    from daily_geometry_transition_research import select,report,select_basis_diagnostics,basis_diagnostic_report
    basis_candidates={}
    cases,pairs,counts=select(archive.parent/"heartbeat-daily-research",today,basis_candidates=basis_candidates)
    source_basis={}
    shared_cache={} if cache is None else cache
    end=(today+timedelta(days=1)).isoformat()
    prices,failures=geometry_history(cases,downloader,today,end,shared_cache,
        full_selection=True,replay_basis=source_basis)
    result=report(cases,pairs,counts,prices,**({"replay_basis":source_basis} if source_basis else {}))
    result["download_failures"]=failures
    # Keep a separate price map: a later raw proof for the same ticker
    # cannot overwrite the original outcome cohort's frozen history.
    diagnostics,available=select_basis_diagnostics(basis_candidates,cases,today)
    checked_basis={};diag_prices={};diag_failures={}
    # These are source replays only: fetch exactly the captured window, not
    # future observations. A short-window cache can never satisfy a forward
    # outcome request, and the primary case already evaluated is excluded.
    for case in diagnostics:
        diag_end=(date.fromisoformat(case["selection_input"]["last_session"])+timedelta(days=1)).isoformat()
        found,failed=geometry_history([case],downloader,today,diag_end,{},
            full_selection=True,replay_basis=checked_basis)
        diag_prices.update(found);diag_failures.update(failed)
    result["raw_basis_diagnostics"]=basis_diagnostic_report(diagnostics,diag_prices,checked_basis,diag_failures,
        primary_count=len(cases),available=available)
    return result


def refresh_with_daily_fallback(archive,downloader,now):
    """Preserve the full last-good report on benchmark outage; daily only."""
    today=now.astimezone(timezone.utc).date()
    try:
        full=gather(archive,downloader,now,require_core_calendar=True)
        daily=full["daily_geometry_transition_forward"]
        status="full_evaluation_available"
    except BenchmarkUnavailable:
        # gather fails before any asset requests. Daily's fixed eight-name
        # budget, frozen proof, calendar and outcome rules still apply.
        full=None
        daily=daily_transition_report(archive,downloader,today)
        status="benchmark_spy_unavailable_full_report_unchanged"
    sidecar={"schema":"vestra_daily_geometry_transition_forward_v1",
             "generated_at":now.isoformat(),
             "completed_before_utc_date":today.isoformat(),
             "full_evaluation_status":status,
             "daily_geometry_transition_forward":daily}
    return full,sidecar


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--archive",type=Path,default=ROOT/"data/prebreakout-history")
    parser.add_argument("--output",type=Path,default=ROOT/"data/prebreakout-forward-evidence.json")
    parser.add_argument("--daily-output",type=Path,default=ROOT/"data/heartbeat-daily-transition-forward.json")
    args=parser.parse_args()
    import yfinance as yf
    result,daily=refresh_with_daily_fallback(args.archive,yf.download,datetime.now(timezone.utc))
    args.daily_output.write_text(json.dumps(daily,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as fh:
            fh.write("full_evaluation="+("true" if result is not None else "false")+"\n")
    if result is None:
        print("::warning::SPY unavailable; benchmark-dependent evidence preserved; independent daily research only")
        return
    from prebreakout_heartbeat_vintage import (
        BOOTSTRAP_FILE, BOOTSTRAP_REF, BOOTSTRAP_SHA256, PREVIOUS_FILE, PREVIOUS_REF,
        parse_source, preserve,
    )
    try:
        previous_ref=Path(PREVIOUS_REF).read_text(encoding="utf-8").strip()
    except OSError:
        previous_ref=""
    prior=parse_source(PREVIOUS_FILE,previous_ref)
    bootstrap=parse_source(BOOTSTRAP_FILE,BOOTSTRAP_REF,BOOTSTRAP_SHA256)
    result["heartbeat_forward"]["historical_vintage"]=preserve(
        result["heartbeat_forward"],result["price_metadata"]["completed_before_utc_date"],
        prior,bootstrap)
    args.output.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    print(f"Evaluated {result['cohort_count']} archived cohorts")

if __name__=="__main__":
    main()
