#!/usr/bin/env python3
"""Append-only research forecasts, frozen BEFORE future 10-session outcomes exist.

The model output is an experimental research quantity, NOT a calibrated
probability, live bottom/top signal or permission to trade. Inputs use
completed provider bars retrieved at issue time, and provenance is explicit.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from nyse_arca_core_calendar import NY, POLICY as CORE_CALENDAR_POLICY, core_sessions, last_completed_core_end, validate_core_sessions
from us_cash_session_clock import us_cash_session_open

from market_turning_feature_lab import series, feature_row, future_reversal_labels
from market_turning_walkforward import fit, predict
from market_turning_conditional_ablations import KEYS

ROOT=Path(__file__).resolve().parents[1]
ARCHIVE=ROOT/"data/market-turning-prospective"
OUTCOME_ARCHIVE=ROOT/"data/market-turning-prospective-outcome-ledger"
HORIZON=10
EMBARGO=20
MIN_ELIGIBLE_TRAIN=150
SYMBOLS=("SPY","^VIX","^VIX3M","HYG","LQD")
MODEL_VERSION="l2_stress_conditional_10s_v2_matched_spy_sessions"
MINIMUM_SPY_SESSIONS=126+HORIZON+EMBARGO+1008

def eligible(past, side):
    if len(past)<126:
        return False
    close=past[-1]["close"]
    previous=[r["close"] for r in past[-126:]]
    return (close<=max(previous)*.93 if side=="bottom"
            else close>=min(previous)*1.07)

def freeze(raw, generated_at):
    if generated_at.tzinfo is None:
        raise ValueError("UTC-aware generated_at required")
    histories={key:series(raw,key) for key in SYMBOLS}
    spy=histories["SPY"]
    if len(spy)<MINIMUM_SPY_SESSIONS:
        return {"available":False,"reason":"insufficient_historical_spy"}
    asof=spy[-1]["date"]
    if asof>=generated_at.date().isoformat():
        raise ValueError("incomplete_or_future_daily_bar")
    feats=feature_row(histories,asof)
    if feats is None:
        return {"available":False,"reason":"feature_extraction_failed"}
    current={key:feats[key] for key in KEYS}
    nonmissing=all(value is not None for value in current.values())
    digest=hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    output={"schema":"vestra_turning_prospective_shadow_v1",
        "model_version":MODEL_VERSION,
        "observation_date":asof,"created_at":generated_at.isoformat(),
        "research_only":True,"calibrated_probability":False,
        "live_score_changed":False,"eligible_horizon_sessions":HORIZON,
        "source":{"provider":"yahoo_finance","retrieved_now_adjusted_history":True,
          "original_daily_vintage_independently_verified":False,
          "source_history_sha256":digest,
          "spy_observed_close":spy[-1]["close"]},
        "features":current,
        "feature_coverage":{"observed":sum(v is not None for v in current.values()),
            "total":len(KEYS),"complete":nonmissing},
        "training":{"embargo_sessions":EMBARGO,
            "forward_outcome_maturity_sessions":HORIZON,
            "max_training_anchor_index":len(spy)-1-HORIZON-EMBARGO},
        "sides":{}}
    for side in ("bottom","top"):
        active=eligible(spy,side)
        record={"eligible_contemporaneously":active,
                "eligible_condition":"past_126_spy_drawdown_ge_7pct" if side=="bottom"
                else "past_126_spy_rally_ge_7pct",
                "model_output_uncalibrated_not_for_live_display":None,
                "conditional_train_prevalence":None,
                "train_eligible_rows":0,
                "reason":"market_not_eligible" if not active else "training_or_features_unavailable"}
        if active and nonmissing:
            history=[]
            # Full forward maturity plus embargo; no outcome from the current
            # period may affect fitting or standardization.
            for i in range(125,len(spy)-HORIZON-EMBARGO):
                if not eligible(spy[:i+1],side):
                    continue
                day=spy[i]["date"]
                row=feature_row(histories,day)
                if row is None or any(row[key] is None for key in KEYS):
                    continue
                label=future_reversal_labels(spy,i,forward=HORIZON,nearby=5)[side]
                if label is not None:
                    history.append({"date":day,"features":row,"label":int(label)})
            record["train_eligible_rows"]=len(history)
            if len(history)>=MIN_ELIGIBLE_TRAIN:
                model=fit(history,KEYS)
                if model is not None:
                    record["model_output_uncalibrated_not_for_live_display"]=round(predict(model,current,KEYS),6)
                    record["conditional_train_prevalence"]=round(
                        sum(row["label"] for row in history)/len(history),6)
                    record["reason"]="research_forecast_frozen_no_future_outcome"
        output["sides"][side]=record
    return output

def forecast_session_timing(forecast, index, spy):
    """Treat the US cash session as forward only if the forecast was fixed before its open."""
    def stamp(key):
        try:
            value = datetime.fromisoformat(forecast[key])
            return value if value.tzinfo is not None else None
        except (KeyError, TypeError, ValueError):
            return None

    if index is None or index+1 >= len(spy):
        return "next_observed_spy_session_unavailable"
    started = stamp("created_at")
    if started is None or started.astimezone(timezone.utc).date().isoformat() <= forecast["observation_date"]:
        return "invalid_forecast_start_clock"
    next_day = date.fromisoformat(spy[index+1]["date"])
    anchor = date.fromisoformat(forecast["observation_date"])
    try:
        scheduled = core_sessions(anchor, next_day + timedelta(days=1))
    except ValueError:
        return "core_calendar_unavailable"
    if scheduled != [anchor, next_day]:
        return "next_spy_session_disagrees_with_core_calendar"
    if spy[index+1].get("close") is None:
        return "next_observed_spy_session_unavailable"
    session_open = us_cash_session_open(next_day)
    if started >= session_open:
        return "started_at_or_after_first_forward_session_open"
    committed = stamp("freeze_commitment_at")
    if committed is None:
        return ("legacy_preopen_start_without_freeze_proof" if "freeze_commitment_at" not in forecast
                else "invalid_forecast_freeze_clock")
    if committed < started:
        return "invalid_forecast_freeze_clock"
    if committed >= session_open:
        return "frozen_at_or_after_first_forward_session_open"
    return "frozen_before_first_observed_forward_session_open"


PREOPEN = "frozen_before_first_observed_forward_session_open"


def matured_shadow_assessment(archives,spy):
    """Grade only previously frozen forecasts whose forward bars have matured."""
    by_date={row["date"]:i for i,row in enumerate(spy)}
    results=[]
    timing={}
    for path in sorted(archives.glob("*.json")):
        record=json.loads(path.read_text(encoding="utf-8"))
        if record.get("schema")!="vestra_turning_prospective_shadow_v1":continue
        asof=record["observation_date"]
        index=by_date.get(asof)
        sides=record.get("sides",{}).values()
        if not any(side.get("model_output_uncalibrated_not_for_live_display") is not None
                   and side.get("conditional_train_prevalence") is not None for side in sides):
            continue
        timing[asof]=forecast_session_timing(record,index,spy)
        if timing[asof]!=PREOPEN or index+HORIZON>=len(spy):
            continue
        window = spy[index:index+HORIZON+1]
        try:
            validate_core_sessions(window, date.fromisoformat(asof),
                                   date.fromisoformat(window[-1]["date"])+timedelta(days=1))
        except ValueError:
            timing[asof] = "outcome_window_disagrees_with_core_calendar"
            continue
        if any(bar.get("close") is None for bar in window):
            timing[asof] = "outcome_window_spy_close_unavailable"
            continue
        sides={}
        for side in ("bottom","top"):
            record_side=record.get("sides",{}).get(side,{})
            prediction=record_side.get("model_output_uncalibrated_not_for_live_display")
            baseline=record_side.get("conditional_train_prevalence")
            if prediction is None or baseline is None:
                continue
            truth=future_reversal_labels(spy,index,forward=HORIZON,nearby=5)[side]
            if truth is None:continue
            y=int(truth)
            sides[side]={"observed_event_label":y,
                         "frozen_model_squared_error":round((prediction-y)**2,6),
                         "frozen_baseline_squared_error":round((baseline-y)**2,6)}
        if sides:
            results.append({"observation_date":asof,"matured_asof":spy[index+HORIZON]["date"],
                            "sides":sides})
    return {"schema":"vestra_turning_prospective_outcomes_v1",
            "research_only":True,"calibrated_probability":False,
            "original_outcome_vintages_verified":False,
            "total_matured_records":len(results),
            "forecast_timing_by_observation_date":timing,
            "records":results}

def prospective_paired_summary(records):
    """Match the model and frozen prevalence on the same non-overlapping windows.

    Select each side chronologically without looking at outcomes. Windows that
    touch even at the boundary are not counted separately. Non-overlap is not
    proof of independent stress episodes or of original provider vintages.
    The protocol needs at least eight independent prospective episodes; eight
    non-overlapping windows are only a necessary floor for descriptive means.
    """
    sides = {}
    for side in ("bottom", "top"):
        raw = []
        selected = []
        previous_end = None
        for record in sorted(records, key=lambda row: row["observation_date"]):
            observed = record.get("sides", {}).get(side)
            if observed is None:
                continue
            start = date.fromisoformat(record["observation_date"])
            end = date.fromisoformat(record["matured_asof"])
            label = observed.get("observed_event_label")
            scores = (observed.get("frozen_model_squared_error"),
                      observed.get("frozen_baseline_squared_error"))
            if start >= end or type(label) is not int or label not in (0, 1) or any(
                type(score) not in (int, float) or not isfinite(score) or not 0 <= score <= 1
                for score in scores
            ):
                raise ValueError("invalid paired frozen outcome")
            raw.append(label)
            if previous_end is not None and start <= previous_end:
                continue
            previous_end = end
            selected.append((label, *scores))
        n = len(selected)
        positives = sum(row[0] for row in selected)
        status = ("insufficient_nonoverlapping_outcomes" if n < 8 else
                  "insufficient_event_diversity" if not 0 < positives < n else "descriptive_only")
        enough_to_describe = status == "descriptive_only"
        model_mean = sum(row[1] for row in selected) / n if enough_to_describe else None
        baseline_mean = sum(row[2] for row in selected) / n if enough_to_describe else None
        sides[side] = {
            "raw_paired_windows": len(raw),
            "nonoverlapping_paired_windows": n,
            "overlapping_windows_excluded": len(raw) - n,
            "observed_events_nonoverlapping": positives,
            "model_mean_squared_error_descriptive": round(model_mean, 6) if model_mean is not None else None,
            "baseline_mean_squared_error_descriptive": round(baseline_mean, 6) if baseline_mean is not None else None,
            "status": status,
        }
    return {
        "horizon_sessions": HORIZON,
        "pairing": "same_frozen_forecast_and_prevalence_baseline",
        "selection": "first_chronological_closed_window_per_side_next_anchor_strictly_after_maturity",
        "nonoverlap_proves_independent_episodes": False,
        "predictive_validity_established": False,
        "sides": sides,
    }

def paired_by_model_vintage(records, version_by_date):
    by_model={}
    for row in records:
        version=version_by_date.get(row["observation_date"])
        if isinstance(version,str) and version:
            by_model.setdefault(version,[]).append(row)
    by_model.setdefault(MODEL_VERSION,[])
    return {version:prospective_paired_summary(rows) for version,rows in sorted(by_model.items())}


def freeze_matured_outcomes(archives,spy,outcome_archive,generated_at):
    """Create each matured outcome once; later adjusted-history changes cannot rewrite it.

    Newly matured labels use the provider history retrieved at assessment time.
    The source is not original vintage PIT and the evaluation remains research.
    Subsequent runs construct the public summary from frozen outcome records,
    not a fresh relabel of every historical forecast.
    """
    if generated_at.tzinfo is None:
        raise ValueError("UTC-aware generated_at required")
    assessment=matured_shadow_assessment(archives,spy)
    possible=assessment["records"]
    timing=assessment["forecast_timing_by_observation_date"]
    if possible:
        outcome_archive.mkdir(parents=True,exist_ok=True)
    price_digest=hashlib.sha256(json.dumps(
        spy,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    for item in possible:
        day=item["observation_date"]
        target=outcome_archive/(day+".json")
        if target.exists():
            # Do not alter an outcome once frozen, even if Yahoo revises its bars.
            continue
        forecast_file=archives/(day+".json")
        forecast_bytes=forecast_file.read_bytes()
        frozen={
            "schema":"vestra_turning_frozen_outcome_v1",
            **item,
            "frozen_at":generated_at.isoformat(),
            "frozen_forecast_sha256":hashlib.sha256(forecast_bytes).hexdigest(),
            "outcome_provider":"yahoo_finance_adjusted_history",
            "outcome_retrieval_sha256":price_digest,
            "original_outcome_vintage_verified":False,
            "research_only":True,
            "calibrated_probability":False,
        }
        # Exclusive creation protects against accidental same-run overwrite.
        try:
            with target.open("x",encoding="utf-8") as out:
                out.write(json.dumps(frozen,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
        except FileExistsError:
            pass

    records=[]
    version_by_date={}
    for path in sorted(outcome_archive.glob("*.json")):
        row=json.loads(path.read_text(encoding="utf-8"))
        if row.get("schema")!="vestra_turning_frozen_outcome_v1":
            raise ValueError("unexpected_or_unverifiable_frozen_outcome_record")
        if path.stem!=row.get("observation_date"):
            raise ValueError("frozen_outcome_filename_mismatch")
        forecast_bytes = (archives / (path.stem + ".json")).read_bytes()
        if hashlib.sha256(forecast_bytes).hexdigest() != row.get("frozen_forecast_sha256"):
            raise ValueError("frozen_outcome_forecast_hash_mismatch")
        version_by_date[path.stem]=json.loads(forecast_bytes).get("model_version")
        records.append(row)
    for row in records:
        day = row["observation_date"]
        if timing.get(day) != PREOPEN:
            continue
        try:
            sessions = core_sessions(date.fromisoformat(day),
                                     date.fromisoformat(row["matured_asof"])+timedelta(days=1))
        except (KeyError, TypeError, ValueError):
            sessions = []
        if (len(sessions) != HORIZON+1 or sessions[0].isoformat() != day
                or sessions[-1].isoformat() != row["matured_asof"]):
            timing[day] = "archived_outcome_window_disagrees_with_core_calendar"
    comparable=[row for row in records if timing.get(row["observation_date"])==PREOPEN]
    archived_only=[{"observation_date":row["observation_date"],
                    "reason":timing.get(row["observation_date"],"forecast_timing_unavailable")}
                   for row in records if timing.get(row["observation_date"])!=PREOPEN]
    vintage_paired=paired_by_model_vintage(comparable,version_by_date)
    return {
        "schema":"vestra_turning_prospective_outcomes_v2",
        "research_only":True,
        "calibrated_probability":False,
        "original_outcome_vintages_verified":False,
        "outcomes_append_only":True,
        "total_matured_records":len(records),
        "timing_eligible_matured_records":len(comparable),
        "timing_excluded_immutable_outcomes":archived_only,
        "forecast_timing_audit":{
            "cutoff":"freeze_commitment_strictly_before_first_scheduled_core_session_0930_new_york",
            "session_calendar":CORE_CALENDAR_POLICY,
            "does_not_attest_publication_time":True,
            "does_not_imply_previous_close_executable":True,
            "counts_for_archived_forecasts_with_scores":dict(Counter(timing.values())),
            "by_observation_date":timing,
        },
        "paired_research_summary_model_version":MODEL_VERSION,
        "paired_research_summary":vintage_paired[MODEL_VERSION],
        "paired_research_summary_by_model_version":vintage_paired,
        "timing_eligible_unknown_model_vintage":sum(not isinstance(version_by_date.get(row["observation_date"]),str)
            or not version_by_date[row["observation_date"]] for row in comparable),
        "records":records,
    }

def latest_expected_core_session(now):
    """Match the latest completed core session; out-of-calendar clocks fail closed."""
    end = last_completed_core_end(now)
    sessions = core_sessions(end - timedelta(days=7), end)
    return sessions[-1] if sessions else None


def fallback_candidate(now, archive):
    """Trigger on a scheduled core day only, before its opening bell."""
    day=now.astimezone(NY).date()
    try:
        if not core_sessions(day, day+timedelta(days=1)) or now>=us_cash_session_open(day):
            return None
        target=latest_expected_core_session(now)
    except ValueError:
        return None
    return target if target and not (archive/(target.isoformat()+".json")).exists() else None


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--fallback-preflight",action="store_true")
    parser.add_argument("--fallback-observation",type=date.fromisoformat)
    args=parser.parse_args()
    now=datetime.now(timezone.utc)
    target=args.fallback_observation
    if args.fallback_preflight:
        print(day.isoformat() if (day:=fallback_candidate(now,ARCHIVE)) else "")
        return
    if target is not None and fallback_candidate(now,ARCHIVE)!=target:
        return
    from refresh_market_turning_feature_lab import normalize_yahoo
    import yfinance as yf
    raw={}
    for symbol in SYMBOLS:
        data=yf.download(symbol,start="2004-01-01",end=now.date().isoformat(),
                         auto_adjust=True,threads=False,multi_level_index=False,progress=False)
        raw[symbol]=normalize_yahoo(data,now.date())
        if symbol=="SPY":
            spy=series(raw,"SPY")
            latest=spy[-1]["date"] if spy else None
            if target is not None and latest!=target.isoformat():
                print("No matching completed SPY session for fallback; no forecast written")
                return
            if len(spy)<MINIMUM_SPY_SESSIONS:
                raise ValueError(f"insufficient_historical_spy: "
                                 f"{len(spy)}/{MINIMUM_SPY_SESSIONS} completed sessions; "
                                 f"last={latest or 'unavailable'}")
            expected=latest_expected_core_session(now)
            if expected is None or latest!=expected.isoformat():
                raise ValueError(f"SPY latest completed core session unavailable: expected={expected}; "
                                 f"last={latest or 'unavailable'}; no forecast written")
    result=freeze(raw,now)
    if not result.get("schema"):
        raise ValueError("insufficient independent inputs for frozen research record")
    ARCHIVE.mkdir(parents=True,exist_ok=True)
    output=ARCHIVE/(result["observation_date"]+".json")
    if output.exists():
        print("Immutable prospectively frozen snapshot exists:",output)
    else:
        # Capture the completed model's commitment clock, not the pre-download
        # analysis start. Do not rewrite any existing forecast.
        committed=datetime.now(timezone.utc)
        if target is not None and (result["observation_date"]!=target.isoformat()
                                   or fallback_candidate(committed,ARCHIVE)!=target):
            print("Fallback no longer eligible before commit; no forecast written")
            return
        expected=latest_expected_core_session(committed)
        if expected is None or result["observation_date"]!=expected.isoformat():
            raise ValueError("SPY no longer matches latest completed core session; no forecast written")
        result["freeze_commitment_at"]=committed.isoformat()
        with output.open("x",encoding="utf-8") as file:
            file.write(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
        print("Created research-only forecast:",output)
    assessments=freeze_matured_outcomes(ARCHIVE,series(raw,"SPY"),OUTCOME_ARCHIVE,now)
    out=ROOT/"data/market-turning-prospective-outcomes.json"
    out.write_text(json.dumps(assessments,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
