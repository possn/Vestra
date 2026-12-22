#!/usr/bin/env python3
"""Train an experimental five-session model on frozen legacy recovery observations.

The legacy cohort is not the intact Heartbeat deployment population. This report
is not a scanner signal, calibrator, or source of probabilities for the app.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
import argparse
import json
import math
from pathlib import Path
from statistics import mean, pstdev

ROOT = Path(__file__).resolve().parents[1]
POLICY = "heartbeat_legacy_recovery_h5_purged_logistic_v1"
HORIZON = "5"
FEATURES = ("distance_pct", "base_width_pct", "heartbeat_turns",
            "ma150_slope10_pct", "compression", "accumulation", "relative_strength")
MIN_TRAIN = 50
MIN_TRAIN_EVENTS = 2


def day(raw):
    return date.fromisoformat(raw)


def stamp(raw):
    t = datetime.fromisoformat(raw)
    if t.tzinfo is None:
        raise ValueError("timezone required")
    return t.astimezone(timezone.utc)


def observation(record, cutoff):
    """Select one frozen feature vector and one fully observed outcome."""
    initial = record["initial"]
    ticker = record["ticker"]
    captured = stamp(record["published_at"])
    last = day(initial["last_session"])
    confirmed = record["outcomes"][HORIZON]
    y = confirmed["breakout"]
    end = day(confirmed["exit_session"])
    if (not isinstance(ticker, str) or not ticker or initial["ticker"] != ticker
            or initial["score_kind"] != "heuristic_not_calibrated"
            or initial["breakout_already_observed"] is not False
            or initial["probability"] is not None
            or record["anchor_status"] != "reconciled"
            or confirmed["status"] != "observed_sessions_unverified_calendar"
            or y["horizon_matured"] is not True
            or last > captured.date() or stamp(initial["verified_at"]) > captured
            or not captured.date() < end < cutoff
            or not 0 < initial["close"] < initial["resistance"]
            or y["status"] not in ("confirmed", "not_confirmed")):
        raise ValueError("unusable anchor/outcome")
    positive = int(y["status"] == "confirmed")
    if positive and not captured.date() < day(y["event_date"]) <= end:
        raise ValueError("event outside prospective window")
    if not positive and y.get("event_date") is not None:
        raise ValueError("ambiguous negative")
    raw = [initial[k] if k in initial else initial["components"][k] for k in FEATURES]
    if not all(type(x) in (float,int) and math.isfinite(x) for x in raw):
        raise ValueError("missing or non-finite features")
    return {"ticker":ticker, "day":captured.date(), "matured":end, "x":tuple(raw), "y":positive}


def sigmoid(x):
    return 1/(1+math.exp(-max(-30,min(30,x))))


def base_rate(rows):
    # A finite baseline, trained on precisely the same earlier sample.
    return (sum(r["y"] for r in rows)+.5)/(len(rows)+1)


def fit(rows):
    """Fixed L2-logistic fit, with training-only standardization and no class resampling."""
    columns = list(zip(*(r["x"] for r in rows)))
    centres = [mean(c) for c in columns]
    scales = [pstdev(c) or 1.0 for c in columns]
    matrix = [[(x-c)/s for x,c,s in zip(r["x"],centres,scales)] for r in rows]
    outcomes = [r["y"] for r in rows]
    rate = base_rate(rows)
    intercept = math.log(rate/(1-rate))
    weights = [0.0]*len(centres)
    rate_step, l2 = .1, .02
    for _ in range(500):
        err = [sigmoid(intercept+sum(w*x for w,x in zip(weights,row)))-y
               for row,y in zip(matrix,outcomes)]
        intercept -= rate_step*mean(err)
        weights = [w-rate_step*(mean(e*row[i] for e,row in zip(err,matrix))+l2*w)
                   for i,w in enumerate(weights)]
    def predict(x):
        return sigmoid(intercept+sum(w*(v-c)/s for w,v,c,s in zip(weights,x,centres,scales)))
    predict.parameters = {"intercept":intercept,"weights":weights,"centres":centres,"scales":scales}
    return predict


def walk_forward(rows):
    """Test day cohorts only with strictly earlier, already matured training labels."""
    days=defaultdict(list)
    for row in rows:
        days[row["day"]].append(row)
    events, folds, skipped = [], [], 0
    top3_selected = top3_events = 0
    random_expected_top3_events = 0.0
    for origin in sorted(days):
        test = days[origin]
        test_names = {r["ticker"] for r in test}
        train = [r for r in rows if r["day"] < origin and r["matured"] < origin
                 and r["ticker"] not in test_names]
        positives=sum(r["y"] for r in train)
        if len(train)<MIN_TRAIN or positives<MIN_TRAIN_EVENTS or positives==len(train):
            skipped+=1
            continue
        model, baseline = fit(train), base_rate(train)
        folds.append({"origin":origin.isoformat(),"train":len(train),"train_positive":positives,
                      "latest_training_label":max(r["matured"] for r in train).isoformat(),
                      "test":len(test),"test_positive":sum(r["y"] for r in test)})
        forecasts=[(r["y"],model(r["x"]),baseline,r["ticker"]) for r in test]
        k=min(3,len(forecasts))
        top=sorted(forecasts,key=lambda e:(-e[1],e[3]))[:k]
        top3_selected+=k
        top3_events+=sum(e[0] for e in top)
        random_expected_top3_events+=k*mean(e[0] for e in forecasts)
        events.extend(forecasts)
    def metrics(j):
        if not events:
            return None
        return {"brier":round(mean((e[j]-e[0])**2 for e in events),8),
                "log_loss":round(-mean(math.log(e[j] if e[0] else 1-e[j]) for e in events),8)}
    return {"folds":folds,"skipped_dates":skipped,"tested":len(events),
            "test_events":sum(e[0] for e in events),"logistic":metrics(1),"base_rate":metrics(2),
            "daily_top3":{"selected":top3_selected,"confirmed":top3_events,
                          "random_expected_confirmed":round(random_expected_top3_events,4) if events else None}}


def fitted_digest(rows):
    positives=sum(r["y"] for r in rows)
    if len(rows)<MIN_TRAIN or not 1<=positives<len(rows):
        return None
    fit_model=fit(rows)
    # Prove a reproducible fit was made, without turning its uncalibrated
    # coefficients or in-sample rankings into a public forecast.
    parameters=json.dumps(fit_model.parameters,sort_keys=True,allow_nan=False).encode()
    return sha256(parameters).hexdigest()


REPLAY_FEATURES = ("distance_pct","base_width_pct","base_sessions","atr_ratio",
                   "up_day_volume_ratio","up_day_volume_share","recent_return_pct")


def retrospective_report(series, closes_before):
    """Reuse existing complete downloads to bootstrap a strictly pre-pivot replay.

    Histories were selected by a recent cohort and adjusted by the provider
    today, not from historical universe files. This is a feasibility study,
    never an independently validated dataset for publishing probabilities.
    """
    from prebreakout_forward_events import breakout_event
    from refresh_prebreakout_scanner import anticipatory_geometry, closed_range_breakouts, technical_evidence_shadow
    from statistics import median

    rows=[]
    considered=Counter()
    for ticker,bars in sorted(series.items()):
        if len(bars)<225:
            continue
        try:
            days=[day(b["date"]) for b in bars]
            if (days[-1]>=closes_before or any(a>=b for a,b in zip(days,days[1:]))
                    or any(not all(type(b[k]) in (float,int) and math.isfinite(b[k]) for k in ("close","high","low","volume"))
                           or not 0<b["low"]<=b["close"]<=b["high"] or b["volume"]<=0 for b in bars)):
                continue
        except (ValueError,TypeError,KeyError):
            continue
        dated=[{**b,"day":d} for b,d in zip(bars,days)]
        considered["complete_histories"]+=1
        next_independent=219
        for i in range(219,len(bars)-5):
            if i<next_independent:
                continue
            # At a retrospective decision point, feature construction
            # sees only the prefix. Future candles are used only for labels.
            prefix=dated[max(0,i-299):i+1]
            considered["sampled_decision_points"]+=1
            choices,_=anticipatory_geometry(prefix)
            if not choices:
                continue
            span,pivot,distance,width,_=choices[-1] # do not swap a pivot to erase a break
            if (distance>8 or len(prefix)<span+40
                    or closed_range_breakouts(prefix,len(prefix)-span,len(prefix))):
                continue
            considered["intact_near_pivot"]+=1
            activity=[(b["close"]-a["close"],b["volume"]) for a,b in zip(prefix[-41:-1],prefix[-40:])]
            early=[v for movement,v in activity[:30] if movement>0]
            late=[v for movement,v in activity[30:] if movement>0]
            technical=technical_evidence_shadow(prefix)
            if len(early)<6 or len(late)<3 or technical["atr14_to_prior46"] is None:
                continue
            # Rising buy-side volume is a feature, not a pre-selection
            # veto, so comparable quieter bases become training controls.
            last=bars[i]["close"]
            x=(distance,width,span,technical["atr14_to_prior46"],median(late)/median(early),
               sum(late)/sum(v for _,v in activity[30:]),100*(last/bars[i-10]["close"]-1))
            signal={"ticker":ticker,"date":days[i].isoformat(),"signalClose":last,
                    "resistance":pivot,"signalPriceBasis":"yahoo_auto_adjusted_asof_publication"}
            snapshot={"schema":"vestra_prebreakout_v1","generated_at":days[i].isoformat()+"T23:59:59+00:00",
                      "signals":[signal]}
            outcome=breakout_event(snapshot,ticker,bars[i-20:i+6],5)
            if outcome.get("horizon_matured") is not True or outcome["status"] not in ("confirmed","not_confirmed"):
                continue
            rows.append({"ticker":ticker,"day":days[i],"matured":days[i+5],"x":x,
                         "y":int(outcome["status"]=="confirmed")})
            next_independent=i+60  # cap overlapping episodes for the same instrument
    rows.sort(key=lambda r:(r["day"],r["ticker"]))
    return {"research_only":True,"sample":"cohort_selected_current_adjusted_provider_history",
            "decision_sampling":"every_observed_session_with_nonoverlapping_labelled_episodes",
            "strict_intact_base_required":True,"point_in_time_universe_verified":False,
            "exchange_calendar_verified":False,"features":REPLAY_FEATURES,"counts":dict(considered),
            "usable":len(rows),"positive":sum(r["y"] for r in rows),
            "fit_digest_not_a_published_forecast":fitted_digest(rows),
            "walk_forward":walk_forward(rows)}


PROSPECTIVE_FEATURES=("distance_pct","base_width_pct","base_reference_sessions",
                      "volume_ratio_10_to_30","up_session_volume_ratio_10_to_30",
                      "up_session_volume_share_10","ma150_slope10_pct")


def prospective_h5(case, outcome, bars, cutoff):
    """The breakout event needs H5, not the legacy H6 position-return window."""
    event=outcome["outcomes"][HORIZON]["breakout"]
    if (outcome["anchor_status"]!="reconciled" or event.get("horizon_matured") is not True
            or event.get("status") not in ("confirmed","not_confirmed")):
        raise ValueError("unusable anchor/outcome")
    captured=stamp(case["published_at"]).date()
    future=[d for b in bars if (d:=day(b["date"]))>captured]
    matured=future[int(HORIZON)-1]
    if matured>=cutoff:
        raise ValueError("H5 not complete at cutoff")
    positive=int(event["status"]=="confirmed")
    if positive and not captured<day(event["event_date"])<=matured:
        raise ValueError("breakout outside H5")
    if not positive and event.get("event_date") is not None:
        raise ValueError("ambiguous negative")
    return {"ticker":case["ticker"],"day":captured,"matured":matured,"x":case["x"],"y":positive}


def prospective_report(archive, series, cutoff, *, reuse_series=None):
    """Use frozen same-slot observations; a missing outcome is never a loss."""
    from prebreakout_heartbeat_forward import evaluate
    from prebreakout_recovery_setup import HEARTBEAT_DEMAND_POLICY, HEARTBEAT_SLOT_CAPTURE_POLICY

    captures={}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        if path.name < "2026-12-18-slot3.json":
            continue  # no pre-cap capture existed in earlier vintages
        try:
            d=json.loads(path.read_bytes())
            created=d["generated_at"]
            origin=stamp(created)
            frozen=d["heartbeat_same_slot_capture"]
            if (d["schema"]!="vestra_prebreakout_v1" or origin.date()>=cutoff
                    or path.name!=f"{origin.date()}-slot{origin.hour//6}.json"
                    or d["scan_slot_utc"]!=origin.hour//6 or frozen["captured_at"]!=created
                    or frozen["policy"]!=HEARTBEAT_SLOT_CAPTURE_POLICY
                    or frozen["probability_calibrated"] is not False):
                continue
            candidates=frozen["by_cap_group"]["small_caps"]+frozen["by_cap_group"]["mid_large_caps"]
            counts=Counter(r.get("ticker") for r in candidates if isinstance(r,dict)
                           and isinstance(r.get("ticker"),str))
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue
        for row in candidates:
            try:
                ticker=row["ticker"]
                proof=row["pre_pivot_demand"]
                affirmative=proof["stage"]=="watch_before_breakout"
                if (not isinstance(ticker,str) or not ticker or ticker in captures or counts[ticker]!=1
                        or row["verified_at"]!=created or row["breakout_already_observed"] is not False
                        or row["probability"] is not None or proof["probability"] is not None
                        or proof["policy"]!=HEARTBEAT_DEMAND_POLICY
                        or proof["verified_recent_range_break_count"]!=0
                        or not (affirmative or (proof["stage"]=="recovery_only"
                                                and proof.get("reason")=="demand_not_expanding"))
                        or proof["last_session"]!=row["last_session"] or day(row["last_session"])>=origin.date()
                        or proof["adjusted_close"]!=row["close"] or proof["adjusted_pivot"]!=row["resistance"]
                        or not 0<100*(row["resistance"]/row["close"]-1)<=8
                        or not 80<=row["base_reference_sessions"]<=240):
                    continue
                x=tuple(row[k] if k in row else proof[k] for k in PROSPECTIVE_FEATURES)
                if not all(type(v) in (float,int) and math.isfinite(v) for v in x):
                    continue
                captures[ticker]={"ticker":ticker,"published_at":created,"initial":row,"x":x,
                                  "demand_expands":affirmative}
            except (KeyError,TypeError,ValueError,ZeroDivisionError,AttributeError):
                continue
    samples=[]
    unknown=Counter()
    coverage=Counter()
    for ticker,case in captures.items():
        # A pre-display arm need not be present in the legacy display archive.
        # Only backfill absent series, never replace a contradictory primary anchor.
        bars=series.get(ticker)
        source="heartbeat"
        if bars is None:
            bars=(reuse_series or {}).get(ticker)
            source="reused_history" if bars is not None else "missing"
        coverage[source]+=1
        outcome=evaluate(case,bars)
        try:
            samples.append(prospective_h5(case,outcome,bars,cutoff))
        except (KeyError,ValueError,TypeError,AttributeError,OverflowError,IndexError):
            reason=outcome.get("anchor_status","unknown")
            if reason=="reconciled":
                event=outcome.get("outcomes",{}).get(HORIZON,{}).get("breakout",{})
                reason=event.get("status","unknown")
                if reason in ("confirmed","not_confirmed"):
                    reason="incomplete_at_cutoff"
            unknown[reason]+=1
    samples.sort(key=lambda r:(r["day"],r["ticker"]))
    return {"research_only":True,"exchange_calendar_verified":False,"features":PROSPECTIVE_FEATURES,
            "first_frozen_per_ticker":len(captures),
            "with_expanding_volume":sum(c["demand_expands"] for c in captures.values()),
            "non_expanding_comparators":sum(not c["demand_expands"] for c in captures.values()),
            "unknown_or_pending":len(captures)-len(samples),"unusable_by_anchor_status":dict(unknown),
            "breakout_label_horizon_sessions":int(HORIZON),"price_history_coverage":dict(coverage),
            "usable":len(samples),"positive":sum(r["y"] for r in samples),
            "fit_digest_not_a_published_forecast":fitted_digest(samples),
            "walk_forward":walk_forward(samples)}


def report(payload, raw, *, previous=None):
    cutoff = day(payload["price_metadata"]["completed_before_utc_date"])
    legacy = payload["heartbeat_forward"]["records"]
    counts=Counter(r.get("ticker") for r in legacy if isinstance(r,dict)
                   and isinstance(r.get("ticker"),str))
    rows, skipped = [], 0
    for record in legacy:
        try:
            if counts.get(record["ticker"]) != 1:
                raise ValueError("repeated listing")
            rows.append(observation(record,cutoff))
        except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
            skipped+=1
    rows.sort(key=lambda r:(r["day"],r["ticker"]))
    strict=payload.get("geometry_watch_forward",{}).get("verified_pre_pivot_cohort",{})
    demand=payload.get("heartbeat_forward",{}).get("pre_pivot_demand_validation",{})
    result={"schema":POLICY,
            "prices_completed_before_utc_date":cutoff.isoformat(),
            "target":"volume_confirmed_breakout_within_5_observed_sessions_after_publication",
            "research_only":True,"probability_calibrated":False,"publication_allowed":False,
            "deployment_blockers":["legacy_recovery_not_intact_production_population",
                                   "no_independent_prospective_calibration"],
            "features":FEATURES,"legacy_population":{"archived":len(legacy),
                "usable":len(rows),"excluded_or_pending":skipped,
                "positive":sum(r["y"] for r in rows),"capture_dates":len({r["day"] for r in rows})},
            "strict_reference_only":{"geometry_verified_mature":strict.get("horizons",{}).get("5",{}).get("matured"),
                "same_slot_demand_pairs":demand.get("recorded_pairs"),
                "coverage_is_not_model_training_or_predictive_validity":True},
            "historical_intact_replay":payload.get("heartbeat_historical_training"),
            "prospective_intact_cohort":payload.get("heartbeat_prospective_training"),
            "sma150_transition_cohort":payload.get("heartbeat_sma150_transition_research")}
    # Coverage or write timestamps outside the trainer's inputs cannot trigger
    # another fit. The observed cohort's dated features and labels can.
    inputs={"context":result,"rows":[
        [r["ticker"],r["day"].isoformat(),r["matured"].isoformat(),r["x"],r["y"]] for r in rows]}
    fingerprint=sha256(json.dumps(inputs,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    if previous is not None:
        if previous.get("schema")==POLICY and day(previous["prices_completed_before_utc_date"])>cutoff:
            raise ValueError("refusing to replace model evidence with an older source cutoff")
        if previous.get("schema")==POLICY and previous.get("training_input_sha256")==fingerprint:
            return None
    return {**result,"source_sha256":sha256(raw).hexdigest(),"training_input_sha256":fingerprint,
            "legacy_fit_digest_not_a_published_forecast":fitted_digest(rows),"walk_forward":walk_forward(rows)}


def serialize_report(result):
    return json.dumps(result,indent=2,allow_nan=False)+"\n"


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=ROOT/"data/prebreakout-forward-evidence.json")
    parser.add_argument("--output", type=Path, default=ROOT/"data/heartbeat-model-evidence.json")
    args=parser.parse_args()
    raw=args.input.read_bytes()
    payload=json.loads(raw)
    if payload.get("schema")!="vestra_prebreakout_forward_cohorts_v1":
        raise ValueError("canonical forward evidence required")
    previous=json.loads(args.output.read_bytes()) if args.output.exists() else None
    result=report(payload,raw,previous=previous)
    if result is None:
        print("Unchanged Heartbeat training inputs; preserving the analyzed source and model report.")
    else:
        args.output.write_text(serialize_report(result),encoding="utf-8")
