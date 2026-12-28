#!/usr/bin/env python3
"""Independent, bounded *observed* OHLCV collector for USD 100m–2b small caps.

Research output only. Never writes production signals or modifies quote engines.
Missing data and uncertain currencies are failures, not zeroes or signals.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from collections import Counter
import math
import sys
from datetime import datetime, timedelta, timezone, date
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from scripts.equity_fund_identity import verified_fund_identity, verified_warrant_identity
from scripts.prebreakout_blank_check_identity import verified_blank_check_identity
from scripts.prebreakout_session_integrity import POLICY as CHART_SESSION_POLICY, session_integrity
from scripts.refresh_prebreakout_scanner import (
    EARLY_SETUP_POLICY_VERSION, STRICT_BASE_LINEAGE_REVISION,
    dataframe_bars, completed_sessions, isolated_missing_close_index, recover_isolated_close,
)
DEFAULT_OUTPUT=ROOT/"data"/"breakout-lab-smallcap-ohlcv-research.json"
MAX_PER_RUN=96
MIN_BARS=220

# Nasdaq ECA2026-910: the old Class A listing stopped trading as OMH at
# the 2026-12-08 open; the successor OMSW has a different CUSIP/domicile.
# Date-only cohorts conservatively apply from the next UTC date. Match the
# exact canonical identity, not a future reuse of the bare ticker.
# https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2026-910
# https://www.sec.gov/Archives/edgar/data/1944902/000121390026126674/ea0314284-6k_ohmyswift.htm
_RETIRED_LISTING_IDENTITIES={
    ("OMH","Ohmyhome Limited","United States","USD"): date(2026,12,9),
}

# The canonical fundamentals loader already uses the mapped current ticker,
# but can keep the historical key. Bind only the reviewed successor issuer;
# e.g. a legacy Bitfarms row is not evidence of Keel's current capitalisation.
# SEC succession + official listing: https://www.sec.gov/Archives/edgar/data/1812477/000121390026038080/ea028450001ex99-1.htm
_REVIEWED_CURRENT_SUCCESSOR_ROWS={
    ("BITF","KEEL"):("Keel Infrastructure Corp.","United States","USD","EQUITY"),
}


# Nasdaq can return predecessor SPAC candles under the post-merger ticker.
# Pasqal's filed 6-K and issuer release identify its distinct ordinary listing.
# https://www.sec.gov/Archives/edgar/data/2119292/000121390026094393/ea0303667-6k_pasqal.htm
# https://www.pasqal.com/newsroom/pasqal-announces-the-board-of-directors-of-the-combined-company-following-its-nasdaq-listing/
_REVIEWED_LISTING_START_IDENTITIES={
    ("PSQL","Pasqal Holding SA","United States","USD","EQUITY"): "2026-08-28",
}


def current_listing_start(ticker, row, as_of=None):
    from scripts.ticker_successors import successor_for
    from scripts.prebreakout_listing_class import reviewed_history_boundary
    boundary=reviewed_history_boundary(ticker,row,as_of)
    if boundary:return boundary["first_session"]

    actual=tuple(row.get(field) for field in ("name","region","currency","quote_type"))
    for identity,listing_start in _REVIEWED_LISTING_START_IDENTITIES.items():
        if (ticker,*actual)==identity:
            return listing_start
    for (predecessor,active),identity in _REVIEWED_CURRENT_SUCCESSOR_ROWS.items():
        if ticker==active and actual==identity:
            successor=successor_for(predecessor)
            if successor is not None and successor["successor"]==ticker:
                return successor["effective_date"]
    return None


def current_listing_rows(rows, as_of, *, rotation_aliases=None):
    from scripts.ticker_successors import successor_for

    counts=Counter(str(row.get("ticker") or "").strip().upper()
                   for row in rows if isinstance(row,dict))
    normalized=[]
    for row in rows:
        if not isinstance(row,dict):
            normalized.append(row)
            continue
        ticker=str(row.get("ticker") or "").strip().upper()
        successor=successor_for(ticker)
        active=successor["successor"] if successor else None
        expected=_REVIEWED_CURRENT_SUCCESSOR_ROWS.get((ticker,active))
        actual=tuple(row.get(field) for field in ("name","region","currency","quote_type"))
        if (counts[ticker]==1 and expected is not None and actual==expected
                and as_of>date.fromisoformat(successor["effective_date"])):
            # An independently represented exact current row wins; duplicates
            # remain ambiguous when cohort() checks them. Never merge histories.
            if not counts[active]:
                normalized.append({**row,"ticker":active})
                if rotation_aliases is not None:
                    rotation_aliases[active]=ticker
            continue
        normalized.append(row)
    return normalized


def cohort(rows, *, as_of=None):
    """Select index-classified EQUITY; fail closed on ambiguous ticker identities.

    A bare ticker cannot establish issuer/listing identity when the source
    index contains multiple records under that name. Do not select a winner
    based on source ordering or on the largest market cap. Preferred issues
    are not ordinary equities; an issuer-level cap is not a class-level cap.
    """
    as_of=as_of or datetime.now(timezone.utc).date()
    found={}
    seen=set()
    ambiguous=set()
    for row in rows:
        if not isinstance(row,dict):continue
        symbol=str(row.get("ticker") or "").strip().upper()
        if not symbol:continue
        if symbol in seen:
            ambiguous.add(symbol)
        seen.add(symbol)
        cap=row.get("market_cap")
        kind=str(row.get("quote_type") or "").strip().upper()
        identity=(symbol,row.get("name"),row.get("region"),row.get("currency"))
        retired_since=(_RETIRED_LISTING_IDENTITIES.get(identity)
                       if all(isinstance(value,str) for value in identity) else None)
        if (kind!="EQUITY" or verified_fund_identity(symbol,row,as_of)
            or verified_warrant_identity(symbol,row,as_of)
            or verified_blank_check_identity(symbol,row,as_of)
            or (retired_since is not None and as_of>=retired_since)
            or type(cap) not in (int,float) or not math.isfinite(cap)
            or not 100_000_000<=cap<=2_000_000_000):continue
        found[symbol]=float(cap)
    return sorted(set(found)-ambiguous)

# Explicit observed quote units that cannot pass this collector's USD-only
# price gate. Do not infer identity or currency from exchange suffixes, and
# keep unknown/unrecognized units in the independently verified queue.
KNOWN_NON_USD_QUOTE_UNITS=frozenset((
    "AED","ARS","AUD","BRL","CAD","CHF","CLP","CNY","CNH","COP","CZK","DKK",
    "EGP","EUR","GBP","GBp","GBX","HKD","HUF","IDR","ILS","INR","ISK","JPY","KRW",
    "KWD","MXN","MYR","NOK","NZD","PEN","PHP","PLN","QAR","RON","SAR","SEK",
    "SGD","THB","TRY","TWD","VND","ZAR",
))


def usd_collection_queue(rows, names):
    """Keep the original nominal cohort; allocate attempts only to USD/unknown units."""
    units={str(row.get("ticker") or "").strip().upper():row.get("currency")
           for row in rows if isinstance(row,dict)}
    incompatible=Counter()
    queue=[]
    for ticker in names:
        currency=units.get(ticker)
        quote=currency.strip() if isinstance(currency,str) else ""
        unit=quote if quote=="GBp" else quote.upper()
        if unit in KNOWN_NON_USD_QUOTE_UNITS:
            incompatible[unit]+=1
        else:
            queue.append(ticker)
    return queue,dict(sorted(incompatible.items()))


def technical_structure_audit(observations):
    """Nonexclusive failed MA checks on evaluable, MA-rejected series only."""
    ma_rows=[row for row in observations
             if row.get("status")=="evaluable_ohlcv" and
             row.get("technical_first_rejection")=="moving_average_structure"]
    examined=[row for row in ma_rows if isinstance(row.get("technical_failed_ma_checks"),list)]
    return {"ma_rejected_rows":len(ma_rows),"diagnosed_ma_rejected_rows":len(examined),
            "nonexclusive_failed_check_counts":dict(sorted(Counter(
                check for row in examined for check in row["technical_failed_ma_checks"]).items())),
            "not_independent_pass_rates":True}

def independent_geometry_audit(observations):
    """Independent geometry on all *current* evaluable, liquidity-qualified rows.

    MA rejection does not prevent counting base/VCP geometry. The counts are
    diagnostic only and cannot qualify a setup or bypass a later risk gate.
    """
    eligible=[row for row in observations if row.get("status")=="evaluable_ohlcv"
              and row.get("technical_first_rejection")!="below_1m_usd_turnover"]
    observed=[row for row in eligible if isinstance(row.get("technical_geometry_shadow"),dict)]
    counts={key:sum(row["technical_geometry_shadow"].get(key) is True for row in observed)
            for key in ("base_width_pass","contractions_pass","both_pass")}
    measures=("prior_width_pct","base_width_pct","w1_pct","w2_pct","w3_pct")
    quantified=sum(all(type(row["technical_geometry_shadow"].get(key)) in (int,float)
                       and math.isfinite(row["technical_geometry_shadow"][key])
                       for key in measures) for row in observed)
    return {"scope":"evaluable_liquid_series_including_ma_rejections",
            "liquid_evaluable_rows":len(eligible),"geometry_diagnosed_rows":len(observed),
            "continuous_geometry_measurement_rows":quantified,
            "legacy_boolean_only_geometry_rows":len(observed)-quantified,
            **counts,"not_eligibility_or_success_probability":True}


def phase_robustness_audit(observations):
    """Measure fixed-window phase sensitivity without qualifying a setup."""
    measured=[]
    for row in observations:
        if row.get("status")!="evaluable_ohlcv" or row.get("technical_first_rejection")=="below_1m_usd_turnover":
            continue
        phase=row.get("technical_geometry_phase_shadow")
        if not isinstance(phase,dict):continue
        counts=[phase.get(k) for k in ("base_width_pass_count","contractions_pass_count","both_pass_count")]
        if not all(type(v) is int and 0<=v<=11 for v in counts):continue
        if type(phase.get("canonical_both_pass")) is not bool:continue
        measured.append(phase)
    return {"scope":"evaluable_liquid_series_with_11_historical_phases",
            "measured_rows":len(measured),
            "canonical_both_pass":sum(p["canonical_both_pass"] for p in measured),
            "any_phase_both_pass":sum(p["both_pass_count"]>0 for p in measured),
            "alternate_phase_only_both_pass":sum(p["both_pass_count"]>0 and not p["canonical_both_pass"] for p in measured),
            "multi_phase_both_pass":sum(p["both_pass_count"]>=3 for p in measured),
            "not_eligibility_or_backtest":True}


def swing_geometry_audit(observations):
    """Compare variable-length price-swing geometry with fixed 20-session bins.

    Only observed, liquid, evaluable historical bars count. The alternative
    geometry never promotes securities into the verified signals list.
    """
    measured=[]
    for row in observations:
        if row.get("status")!="evaluable_ohlcv" or row.get("technical_first_rejection")=="below_1m_usd_turnover":
            continue
        swing=row.get("technical_swing_geometry_shadow")
        if isinstance(swing,dict) and swing.get("status")=="measured":
            measured.append(swing)
    return {"scope":"liquid_evaluable_series_with_confirmed_local_extrema",
            "measured_rows":len(measured),
            "three_pullbacks":sum(x.get("legs_found",0)>=3 for x in measured),
            "sequential_contraction_pass":sum(x.get("sequential_contraction_pass") is True for x in measured),
            "base_width_pass":sum(x.get("base_width_pass") is True for x in measured),
            "all_geometry_pass":sum(x.get("all_geometry_pass") is True for x in measured),
            "research_only_no_signal_promotion_or_performance_claim":True}


def technical_evidence_audit(observations):
    """Feature completeness, not a fitted predictor or feature-weight score."""
    eligible=[row for row in observations if row.get("status")=="evaluable_ohlcv"
              and row.get("technical_first_rejection")!="below_1m_usd_turnover"]
    measured=[row["technical_evidence_shadow"] for row in eligible
              if isinstance(row.get("technical_evidence_shadow"),dict)
              and row["technical_evidence_shadow"].get("status")=="measured"]
    metrics=("atr14_pct","atr14_to_atr60","realized_vol10_to_vol40",
             "volume9_to_prior40","return20_pct","return60_pct",
             "efficiency20","close_position20","atr14_to_prior46",
             "normalized_obv_change20","chaikin_money_flow20")
    available={key:sum(type(r.get(key)) in (int,float) and math.isfinite(r[key])
                       for r in measured) for key in metrics}
    return {"scope":"liquid_evaluable_series_independent_of_first_rejection",
            "eligible_rows":len(eligible),"measured_rows":len(measured),
            "available_by_metric":available,
            "atr_contraction_below_0_8":sum(type(r.get("atr14_to_atr60")) in (int,float)
                and r["atr14_to_atr60"]<.8 for r in measured),
            "volume_dry_below_0_8":sum(type(r.get("volume9_to_prior40")) in (int,float)
                and r["volume9_to_prior40"]<.8 for r in measured),
            "relative_strength_observed_rows":sum(
                type(r.get("relative_return_20_vs_spy_pct")) in (int,float)
                and math.isfinite(r["relative_return_20_vs_spy_pct"]) for r in measured),
            "not_independent_predictive_validation_or_signal":True}


def swing_watch_observations(observations, limit=8):
    """Inspectable price structures, explicitly below signal eligibility."""
    watch=[]
    for row in observations:
        if row.get("status")!="evaluable_ohlcv" or row.get("verified_prebreakout_setup"):
            continue
        g=row.get("technical_swing_geometry_shadow")
        volume=row.get("average_dollar_volume_20_usd")
        if (not isinstance(g,dict) or g.get("all_geometry_pass") is not True or
            type(volume) not in (int,float) or not math.isfinite(volume) or volume<1_000_000 or
            not isinstance(row.get("last_session"),str)):
            continue
        watch.append({"ticker":row["ticker"],"last_session":row["last_session"],
            "leg_depths_pct":g["leg_depths_pct"],
            "base_width_pct":g["base_width_pct"],
            "distance_to_resistance_pct":g["distance_to_resistance_pct"],
            "first_rejection":row.get("technical_first_rejection"),
            "technical_evidence":row.get("technical_evidence_shadow"),
            "status":"swing_geometry_research_not_signal",
            "missing_volume_ma_lineage_and_independent_forward_validation":True})
    return sorted(watch,key=lambda x:(x["distance_to_resistance_pct"],x["ticker"]))[:limit]


def geometry_watch_observations(observations, as_of, limit=12):
    """Observable partial geometry, never a VCP signal or score.

    Only fully quantified, recent, USD-liquid series enter this diagnostic
    watch tier. Passing one geometry test does not override the failed one,
    the moving-average structure or the unverified spread/earnings gates.
    """
    from datetime import date as date_type
    today=as_of.date() if isinstance(as_of,datetime) else as_of
    if not isinstance(today,date_type):raise ValueError("invalid observation date")
    out=[]
    measures=("prior_width_pct","base_width_pct","w1_pct","w2_pct","w3_pct")
    for row in observations:
        if row.get("status")!="evaluable_ohlcv" or row.get("verified_prebreakout_setup"):
            continue
        turnover=row.get("average_dollar_volume_20_usd")
        if type(turnover) not in (int,float) or not math.isfinite(turnover) or turnover<1_000_000:
            continue
        geometry=row.get("technical_geometry_shadow")
        if not isinstance(geometry,dict) or not all(type(geometry.get(k)) in (int,float)
                                                       and math.isfinite(geometry[k]) for k in measures):
            continue
        base=geometry.get("base_width_pass") is True
        contractions=geometry.get("contractions_pass") is True
        if base==contractions:continue
        try:session=date_type.fromisoformat(str(row["last_session"])[:10])
        except (KeyError,TypeError,ValueError):continue
        if not 0<=(today-session).days<=7:continue
        out.append({"ticker":row["ticker"],"last_session":session.isoformat(),
                    "average_dollar_volume_20_usd":turnover,
                    "base_width_pass":base,"contractions_pass":contractions,
                    "base_width_pct":geometry["base_width_pct"],
                    "prior_width_pct":geometry["prior_width_pct"],
                    "contraction_widths_pct":[geometry[k] for k in ("w1_pct","w2_pct","w3_pct")],
                    "technical_first_rejection":row.get("technical_first_rejection"),
                    "technical_evidence":row.get("technical_evidence_shadow"),
                    "moving_average_failed_checks":row.get("technical_failed_ma_checks") or [],
                    "status":"partial_geometry_observation_not_signal"})
    return sorted(out,key=lambda r:r["ticker"])[:limit]

def cohort_churn_audit(current,previous,observations):
    """Reconcile exact small-cap universe membership across canonical slots.

    The old report's fingerprint alone cannot establish which names entered or
    exited. Never infer cohort turnover from changes in the denominator.
    """
    now=current.get("universe_tickers")
    before=previous.get("universe_tickers") if isinstance(previous,dict) else None
    if not isinstance(now,list) or not isinstance(before,list):
        return {"status":"previous_exact_membership_unavailable",
                "added":None,"removed":None,"retained":None,
                "not_market_cap_point_in_time_history":True}
    now_set=set(now);before_set=set(before)
    if len(now_set)!=len(now) or len(before_set)!=len(before):
        raise ValueError("smallcap cohort roster contains duplicate tickers")
    added=now_set-before_set
    retained=now_set&before_set
    evaluable={str(row.get("ticker") or "").upper() for row in observations
               if row.get("status")=="evaluable_ohlcv"}
    return {"status":"exact_roster_compared","added":len(added),
            "removed":len(before_set-now_set),"retained":len(retained),
            "newly_added_evaluable":len(added&evaluable),
            "retained_evaluable":len(retained&evaluable),
            "newly_added_unobserved":len(added-{str(row.get("ticker") or "").upper()
                                                for row in observations}),
            "not_market_cap_point_in_time_history":True}

def benchmark_closes(frame, checked_at):
    """Completed, ordered, adjusted SPY closes; fail closed on provider defects."""
    if frame is None or getattr(frame,"empty",True):return None
    closes={}
    try:
        from collections import deque
        for timestamp,row in deque(frame.iterrows(),maxlen=253):
            day=timestamp.date().isoformat()
            if day>=checked_at.date().isoformat():continue
            close=float(row["Close"])
            if not math.isfinite(close) or close<=0 or day in closes:
                return None
            if closes and day<=next(reversed(closes)):
                return None
            closes[day]=close
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return None
    return closes if len(closes)>=21 else None


def relative_strength_20(stock_bars, spy_closes):
    """20-session stock return minus SPY return on identical observed dates.

    Missing benchmark sessions are missing evidence, not a zero benchmark
    return. No interpolation, future bars, or independently shifted windows.
    """
    if not isinstance(spy_closes,dict) or len(stock_bars)<21:return None
    sample=stock_bars[-21:]
    dates=[bar["date"] for bar in sample]
    if len(set(dates))!=21 or any(day not in spy_closes for day in dates):return None
    try:
        start,end=float(sample[0]["close"]),float(sample[-1]["close"])
        spy_start,spy_end=spy_closes[dates[0]],spy_closes[dates[-1]]
        if min(start,end,spy_start,spy_end)<=0:return None
        value=100*((end/start-1)-(spy_end/spy_start-1))
        return round(value,4) if math.isfinite(value) else None
    except (KeyError,TypeError,ValueError,ZeroDivisionError):
        return None


def heartbeat_pre_pivot_watch(ticker,bars,technical,cap,turnover,checked_at,session_evidence=None):
    # Reuse collected evidence only. Keep the <300M lane disjoint from the
    # general scanner and do not borrow its estimated liquidity or currency.
    if (type(cap) not in (int,float) or not math.isfinite(cap)
            or not 100_000_000 <= cap < 300_000_000 or turnover < 1_000_000):
        return None
    from scripts.prebreakout_recovery_setup import recovery_setup, verified_pre_pivot_demand
    from scripts.refresh_prebreakout_scanner import closed_range_breakouts
    relative={"return20_relative_pct":technical.get("relative_return_20_vs_spy_pct")}
    setup=recovery_setup(bars,technical,relative,small=True)
    if not setup:
        return None
    proof=verified_pre_pivot_demand(bars,setup,closed_range_breakouts,cutoff=checked_at.date(),
                                    session_evidence=session_evidence)
    if proof.get("stage")!="watch_before_breakout":
        return None
    return {**setup,"ticker":ticker,"market_cap_index":cap,"usd_turnover20":round(turnover,2),
            "pre_pivot_demand":proof,"verified_at":checked_at.isoformat(),"risk_gate":"unknown",
            "source":"yahoo:smallcap_daily_ohlcv","currencyVerified":"USD","marketCapUSD":cap}


def heartbeat_transition_watch(ticker,bars,technical,cap,turnover,checked_at,session_evidence=None):
    if (type(cap) not in (int,float) or not math.isfinite(cap)
            or not 100_000_000<=cap<300_000_000 or turnover<1_000_000):
        return None,"outside_independent_heartbeat_lane"
    from scripts.prebreakout_recovery_setup import heartbeat_pre_cross_setup
    from scripts.refresh_prebreakout_scanner import closed_range_breakouts
    audit={}
    watch=heartbeat_pre_cross_setup(bars,technical,closed_range_breakouts,
        cutoff=checked_at.date(),small=True,session_evidence=session_evidence,audit=audit)
    if watch is None:
        return None,audit.get("reason","unknown")
    return ({**watch,"ticker":ticker,"marketCapUSD":cap,"usd_turnover20":round(turnover,2),
              "verified_at":checked_at.isoformat(),"risk_gate":"unknown","cap_group":"small_caps",
              "source":"yahoo:smallcap_daily_ohlcv","currencyVerified":"USD"},audit["reason"])


def smallcap_ohlcv_bar(day,row):
    fields=("Open","High","Low","Close","Volume")
    # Boolean values are not observed trade prices or share volume.
    if any(isinstance(row[k], bool) or (type(row[k]).__module__.startswith("numpy") and type(row[k]).__name__ in ("bool", "bool_")) for k in fields):
        raise ValueError("invalid_ohlcv")
    values=[float(row[k]) for k in fields]
    o,h,l,c,v=values
    if not all(map(math.isfinite,values)) or not (0<l<=min(o,c)<=max(o,c)<=h and v>=0):
        raise ValueError("invalid_ohlcv")
    return {"date":day,"open":o,"high":h,"low":l,"close":c,"volume":v}


def smallcap_heartbeat_history(frame,recent,checked_at,listing_start=None):
    """Reuse a longer suffix already downloaded, without bridging invalid bars."""
    from collections import deque
    suffix=[]
    cutoff=checked_at.date().isoformat()
    try:
        for timestamp,row in reversed(deque(frame.iterrows(),maxlen=321)):
            day=timestamp.date().isoformat()
            if day==cutoff:
                continue
            if (listing_start is not None and day<listing_start) or day>cutoff:
                break
            if suffix and day>=suffix[-1]["date"]:
                break
            bar=smallcap_ohlcv_bar(day,row)
            if bar["volume"]<=0:
                break
            suffix.append(bar)
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        pass
    suffix.reverse()
    if recent and len(suffix)>len(recent) and suffix[-len(recent):]==recent:
        return suffix[-320:]
    return recent


def inspect(ticker,frame,currency,checked_at,*,spy_closes=None,listing_start=None,
            heartbeat_cap=None, heartbeat_session_evidence=None,
            chart_identity=None, listing_directory=None):
    if currency!="USD":
        return {"ticker":ticker,"status":"currency_not_verified_usd","currency":currency}
    if frame is None or getattr(frame,"empty",True):
        return {"ticker":ticker,"status":"no_ohlcv"}
    clean=[]
    full_bars=[]
    zero_volume_sessions=0
    # A no-trade day is a gap in evidence, not a valid liquidity bar.
    # Only a new uninterrupted >=220-session segment may be screened.
    try:
        # The technical engine only consumes the latest 252 closed sessions.
        # Invalid older provider bars cannot affect a current 52-week/VCP
        # setup and must not erase the otherwise usable recent observation.
        from collections import deque
        for timestamp,row in deque(frame.iterrows(),maxlen=253):
            day=timestamp.date().isoformat()
            # A bar stamped today may reflect an unfinished trading session.
            # Exclude it conservatively instead of treating partial volume as final.
            # Provider history under a successor ticker can include old
            # predecessor bars. They are outside the verified listing basis.
            if listing_start is not None and day<listing_start:
                continue
            if day == checked_at.date().isoformat():
                continue
            bar=smallcap_ohlcv_bar(day,row)
            c,v=bar["close"],bar["volume"]
            if full_bars and day<=full_bars[-1]['date']:
                return {"ticker":ticker,"status":"unordered_or_duplicate_sessions"}
            full_bars.append(bar)
            if v==0:
                zero_volume_sessions+=1
                clean=[]  # Do not bridge a zero-volume bar in the VCP window.
            else:
                clean.append((day,c,v))
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return {"ticker":ticker,"status":"invalid_ohlcv"}
    if len(clean)<MIN_BARS:
        return {"ticker":ticker,
                "status":"zero_volume_interrupted_history" if zero_volume_sessions else "insufficient_ohlcv",
                "bars":len(clean),"zero_volume_sessions":zero_volume_sessions,
                "closed_bars":len(full_bars),
                "zero_volume_window_sha256":hashlib.sha256(json.dumps(
                    full_bars,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()
                    if zero_volume_sessions else None,
                "research_only":True,"setup_blocked":True}
    if zero_volume_sessions:
        # The previous segment is not allowed to create an artificial
        # continuity bridge, even though it may be retained for provenance.
        full_bars=full_bars[-len(clean):]
    # Actual USD turnover, not volume in shares or a forecast.
    turnover=sum(c*v for _,c,v in clean[-20:])/20
    last=clean[-1][0]
    age=(checked_at.date()-datetime.fromisoformat(last).date()).days
    if not 0<=age<=7:return {"ticker":ticker,"status":"stale_ohlcv","last_session":last}
    heartbeat_bars=full_bars
    if (type(heartbeat_cap) in (int,float) and 100_000_000<=heartbeat_cap<300_000_000
            and turnover>=1_000_000):
        heartbeat_bars=smallcap_heartbeat_history(frame,full_bars,checked_at,listing_start)
    # A missing entire session (including the most recent prior US session)
    # must not turn a numeric but stale chart into a fresh opportunity.
    # Reuse the exact same bounded calendar and directory proof as General.
    chart_integrity=(session_integrity(heartbeat_bars,ticker,chart_identity,
                                      listing_directory,checked_at)
                     if listing_directory is not None else "calendar_not_verified")
    if chart_integrity=="known_us_sessions_incomplete":
        return {"ticker":ticker,"status":chart_integrity,"last_session":last,
                "chart_session_integrity":chart_integrity,
                "chart_session_policy":CHART_SESSION_POLICY,"setup_blocked":True}
    # Reuse the already-audited VCP/pre-breakout technical engine, not the
    # ordinary Discovery score or the inventory's market capitalization.
    from scripts.refresh_prebreakout_scanner import scan_bars
    setup=None
    technical_audit={}
    if turnover>=1_000_000:
        setup=scan_bars(ticker,full_bars,checked_at.date(),
                        strict_quality=True,liquidity_floor=1_000_000,
                        audit=technical_audit)
        evidence=technical_audit.get("technical_evidence_shadow")
        if isinstance(evidence,dict) and evidence.get("status")=="measured":
            evidence["relative_return_20_vs_spy_pct"]=relative_strength_20(full_bars,spy_closes)
            evidence["relative_strength_benchmark"]="SPY"
            evidence["relative_strength_sessions"]=20
            evidence["relative_strength_price_basis"]="yfinance_auto_adjusted"
            evidence["relative_strength_research_only"] = True
    technical_first_rejection=(technical_audit.get("first_rejection","unresolved")
                               if turnover>=1_000_000 else "below_1m_usd_turnover")
    if setup:
        setup={**setup,"source":"yahoo:smallcap_daily_ohlcv",
               "strict_base_lineage_revision":STRICT_BASE_LINEAGE_REVISION,
               "currencyVerified":"USD","spreadVerified":False,
               "gapRisk":"not_verified","earningsRiskGate":"unknown",
               "observedAt":checked_at.isoformat()}
    transition=heartbeat_transition_watch(ticker,heartbeat_bars,
        technical_audit.get("technical_evidence_shadow") or {},heartbeat_cap,turnover,
        checked_at,heartbeat_session_evidence)
    return {"ticker":ticker,"status":"evaluable_ohlcv","bars":len(clean),
            "chart_session_integrity":chart_integrity,
            "chart_session_policy":CHART_SESSION_POLICY,
            "__heartbeat_sma150_transition":transition,
            "__heartbeat_pre_pivot_watch":heartbeat_pre_pivot_watch(
                ticker,heartbeat_bars,technical_audit.get("technical_evidence_shadow") or {},
                heartbeat_cap,turnover,checked_at,heartbeat_session_evidence),
            "__closed_history":[[bar["date"],round(bar["close"],6)] for bar in full_bars],
            "last_adjusted_close":round(clean[-1][1],6),
            "zero_volume_sessions_before_contiguous_window":zero_volume_sessions,
            "verified_prebreakout_setup":setup,
            "technical_first_rejection":technical_first_rejection,
            "technical_geometry_shadow":technical_audit.get("geometry_shadow")
                if turnover>=1_000_000 else None,
            "technical_geometry_phase_shadow":technical_audit.get("geometry_phase_shadow")
                if turnover>=1_000_000 else None,
            "technical_swing_geometry_shadow":technical_audit.get("swing_geometry_shadow")
                if turnover>=1_000_000 else None,
            "technical_evidence_shadow":technical_audit.get("technical_evidence_shadow")
                if turnover>=1_000_000 else None,
            "technical_prebreakout_lineage":technical_audit.get("research_prebreakout_lineage"),
            "technical_base_anchor":technical_audit.get("asof_base_price_anchor"),
            "technical_failed_ma_checks":technical_audit.get("moving_average_failed_checks",[])
                if technical_first_rejection=="moving_average_structure" else None,
            "first_session":clean[0][0],"last_session":last,
            "average_dollar_volume_20_usd":round(turnover,2),
            "liquidity_5m_usd_verified":turnover>=5_000_000,
            "spread_verified":False,"gap_risk_not_assessed":True,
            "currency":"USD","price_basis":"yfinance_auto_adjusted",
            "ohlcv_observed_at":checked_at.isoformat()}

def pick_research_tickers(names,slot,budget,previous,checked_at,ttl_hours=96,
                          failure_retry_hours=24):
    """Prioritize CURRENT universe names absent from the recent observed window.

    Keep the old cyclic slot order as a deterministic tiebreaker; once every
    eligible name has been observed, revisit the oldest evidence first.
    This changes WHICH names are queried, never the OHLCV eligibility gate.
    """
    from datetime import timedelta
    if not names:return []
    start=(slot*budget)%len(names)
    rotated=names[start:]+names[:start]
    if not isinstance(previous,dict) or previous.get("schema")!="vestra_breakout_lab_smallcap_ohlcv_research_v1":
        return rotated[:min(budget,len(names))]
    cutoff=checked_at-timedelta(hours=ttl_hours)
    last_seen={}
    last_status={}
    needs_geometry={}
    needs_continuous={}
    needs_price={}
    needs_policy={}
    measured_liquidity={}
    structural_zero_volume={}
    for row in previous.get("observations",[]):
        if not isinstance(row,dict):continue
        ticker=str(row.get("ticker") or "").strip().upper()
        if ticker not in names:continue
        raw=row.get("observation_checked_at") or row.get("ohlcv_observed_at") or previous.get("generated_at")
        try:stamp=datetime.fromisoformat(str(raw).replace("Z","+00:00"))
        except (TypeError,ValueError):continue
        if stamp.tzinfo is None:continue
        stamp=stamp.astimezone(timezone.utc)
        if not cutoff<=stamp<=checked_at:continue
        if stamp>=last_seen.get(ticker,cutoff):
            last_seen[ticker]=stamp
            # Older reports omitted status, so preserve their original rotation
            # priority rather than treating legacy evidence as a provider failure.
            last_status[ticker]=row.get("status","evaluable_ohlcv")
            # Once data coverage is addressed, revisit usable but historically
            # unquantified VCP geometry before already quantified OHLCV. Never
            # waste a geometry request on verified sub-$1m daily turnover.
            turnover=row.get("average_dollar_volume_20_usd")
            liquid=(type(turnover) in (int,float) and math.isfinite(turnover)
                    and turnover>=1_000_000)
            measured_liquidity[ticker]=(last_status[ticker]=="evaluable_ohlcv" and liquid
                and row.get("currency")=="USD" and isinstance(row.get("last_session"),str))
            zeros=row.get("zero_volume_sessions")
            closed=row.get("closed_bars")
            structural_zero_volume[ticker]=(last_status[ticker]=="zero_volume_interrupted_history"
                and type(zeros) is int and type(closed) is int and 20<=zeros<=closed and closed>=220)
            needs_policy[ticker]=(last_status[ticker]=="evaluable_ohlcv" and liquid and
                row.get("early_setup_policy_version")!=EARLY_SETUP_POLICY_VERSION)
            price=row.get("last_adjusted_close")
            needs_price[ticker]=(last_status[ticker]=="evaluable_ohlcv" and liquid
                and (type(price) not in (int,float) or not math.isfinite(price)
                     or price<=0))
            needs_continuous[ticker]=(last_status[ticker]=="evaluable_ohlcv"
                and row.get("technical_first_rejection")!="below_1m_usd_turnover"
                and (liquid or turnover is None)
                and (not isinstance(row.get("technical_geometry_shadow"),dict)
                     or not all(type(row["technical_geometry_shadow"].get(k)) in (int,float)
                         and math.isfinite(row["technical_geometry_shadow"][k])
                         for k in ("prior_width_pct","base_width_pct","w1_pct","w2_pct","w3_pct"))))
            phase=row.get("technical_geometry_phase_shadow")
            needs_phase=(not isinstance(phase,dict)
                         or type(phase.get("both_pass_count")) is not int
                         or not 0<=phase["both_pass_count"]<=11)
            needs_geometry[ticker]=(needs_price[ticker] or needs_continuous[ticker] or needs_policy[ticker] or
                (last_status[ticker]=="evaluable_ohlcv" and liquid and needs_phase))
    # Recent failures cannot be cured by immediately requesting the same
    # ticker again every six hours. Allow a bounded retry delay so that the
    # independent VCP geometry backlog makes progress when the unseen cohort
    # is exhausted. After 24h, failures regain priority over geometry.
    retry_cutoff=checked_at-timedelta(hours=failure_retry_hours)
    ordered=sorted(rotated,key=lambda ticker:(
        0 if ticker not in last_seen else
        (1 if last_status.get(ticker)!="evaluable_ohlcv"
              and last_seen[ticker]<=retry_cutoff else
         2 if needs_continuous.get(ticker) else
         3 if needs_price.get(ticker) else
         4 if needs_policy.get(ticker) or needs_geometry.get(ticker) else
         5 if last_status.get(ticker)!="evaluable_ohlcv" else 6),
        last_seen.get(ticker,cutoff)))
    # Reserve one third of the bounded slot for missing adjusted close,
    # continuous geometry or the 11-phase measurement. A legacy, evaluable
    # observation without a dated price cannot enter a prospective outcome
    # cohort; it must be refreshed without displacing the unseen-universe lane.
    # Previously, 70+ unseen tickers could
    # occupy consecutive slots while 100+ valid histories stayed unquantified.
    # Keep the other two thirds available for unseen names and failed retries.
    # A due-failure backlog can also monopolize a slot after every ticker
    # has been attempted. Preserve two thirds for unseen names/retries while
    # guaranteeing independent continuous/phase geometry measurement.
    reserve=min(budget//3,sum(bool(needs_geometry.get(t)) for t in ordered))
    geometry=[t for t in ordered if needs_geometry.get(t)][:reserve]
    # Reserve at most one eighth of each slot for due prospective follow-up.
    # Calendar days are only a request scheduling lower bound, never evidence
    # of completed exchange sessions. Actual outcomes still require bars.
    from research.prebreakout.smallcap_watch_forward import HORIZONS
    due={}
    for key in ("accumulation_episodes","distance_band_episodes","incremental_atr_episodes","atr_comparator_episodes"):
        archive=previous.get(key,[])
        for episode in archive if isinstance(archive,list) else []:
            if not isinstance(episode,dict):continue
            ticker=episode.get("ticker")
            if ticker not in names or not isinstance(episode.get("outcomes"),dict):continue
            try: anchor=datetime.fromisoformat(episode["anchor_session"]).date()
            except (KeyError,ValueError,TypeError):continue
            age=(checked_at.date()-anchor).days
            if not 0<age<=150:continue
            pending=[h for h in HORIZONS if str(h) not in episode["outcomes"]]
            if not pending or age<=min(pending):continue
            stamp=last_seen.get(ticker)
            if stamp is not None and stamp>retry_cutoff:continue
            due[ticker]=max(due.get(ticker,0),age-min(pending))
    reserved=set(geometry)
    followup=sorted((t for t in due if t not in reserved),
                    key=lambda t:(last_seen.get(t,cutoff),-due[t],t))[:budget//8]
    reserved.update(followup)
    # Protect already-valid histories that would expire before the next
    # nominal four-hour slot, ahead of repeated failed-provider requests.
    # Eight hours allows one missed slot; unseen names still come first.
    expiry_guard=cutoff+timedelta(hours=8)
    def coverage_priority(ticker):
        if ticker not in last_seen:return (0,cutoff)
        if last_status.get(ticker)=="evaluable_ohlcv" and last_seen[ticker]<=expiry_guard:
            return (1,last_seen[ticker])
        return (2,positions_before[ticker])
    positions_before={ticker:i for i,ticker in enumerate(ordered)}
    remaining=sorted((t for t in ordered if t not in reserved),key=coverage_priority)
    free=max(0,budget-len(geometry)-len(followup))
    ordinary=remaining[:free]
    # Spend at most one eighth of existing requests refreshing previously
    # evaluable liquid listings instead of repeatedly polling histories with
    # weeks of zero-volume bars. Retain the unseen, geometry, follow-up, and
    # broad failure-retry lanes. This changes scheduling only, not eligibility.
    replacement=[t for t in remaining[free:] if measured_liquidity.get(t)
                 and last_seen[t]<=retry_cutoff]
    replaceable=[t for t in reversed(ordinary) if structural_zero_volume.get(t)]
    swaps=min(budget//8,len(replacement),len(replaceable))
    displaced=set(replaceable[:swaps])
    chosen=geometry+followup+[t for t in ordinary if t not in displaced]+replacement[:swaps]
    positions={ticker:i for i,ticker in enumerate(ordered)}
    return sorted(chosen,key=lambda ticker:positions[ticker])


def verify_zero_volume_recheck(original, replacement, checked_at, *, listing_start=None):
    """Require the same closed dates and prices, and matching positive volume.

    A second same-provider retrieval is not independent exchange evidence.
    Only explicit positive replacement volume on an observed zero-volume
    date can resolve the discrepancy; no missing dates may be bridged.
    """
    from collections import deque
    def closed(frame):
        result={}
        for timestamp,row in deque(frame.iterrows(),maxlen=253):
            day=timestamp.date().isoformat()
            if day>=checked_at.date().isoformat() or (listing_start is not None and day<listing_start):continue
            if day in result or (result and day<=next(reversed(result))):
                raise ValueError("unordered_sessions")
            raw=[row[k] for k in ("Open","High","Low","Close","Volume")]
            if any(isinstance(v,bool) or type(v).__name__ in ("bool","bool_") for v in raw):
                raise ValueError("boolean_ohlcv")
            values=tuple(map(float,raw))
            o,h,l,c,v=values
            if not all(map(math.isfinite,values)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
                raise ValueError("invalid_ohlcv")
            result[day]=values
        return result
    try:
        old,new=closed(original),closed(replacement)
        if not old or set(old)!=set(new):
            return "session_mismatch"
        corrected=0
        for day,a in old.items():
            b=new[day]
            if any(abs(x-y)>max(1e-6,1e-4*max(abs(x),abs(y))) for x,y in zip(a[:4],b[:4])):
                return "price_conflict"
            if a[4]>0 and abs(a[4]-b[4])>max(1e-6,1e-4*max(a[4],b[4])):
                return "positive_volume_conflict"
            if a[4]==0 and b[4]>0:corrected+=1
        return "verified" if corrected else "zero_volume_unresolved"
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):
        return "invalid_recheck"

def plan_zero_volume_rechecks(pending, observations, previous, checked_at, budget):
    """Retry histories with fewer gaps first; skip known-futile identical inputs."""
    prior_rows=previous.get("observations",[]) if isinstance(previous,dict) else []
    prior={row.get("ticker"):row for row in prior_rows
           if isinstance(row,dict)} if isinstance(prior_rows,list) else {}
    skipped=Counter()
    eligible=[]
    for job in pending:
        row=observations[job[0]]
        last=prior.get(row["ticker"],{})
        # The alternate route must match exactly the observed dates. It cannot
        # supply a history of 220 dates from an original window with fewer.
        if row.get("closed_bars",0)<MIN_BARS:
            row["volume_recheck_status"]="too_few_observed_sessions"
            skipped["too_few_observed_sessions"]+=1
            continue
        last_attempt=last.get("volume_recheck_last_attempt_at")
        try:
            last_stamp=datetime.fromisoformat(last_attempt)
            age=checked_at-last_stamp
        except (TypeError,ValueError,OverflowError):
            age=None
        if (row.get("zero_volume_window_sha256")
                and row["zero_volume_window_sha256"]==last.get("zero_volume_window_sha256")
                and last.get("volume_recheck_last_result")=="zero_volume_unresolved"
                and age is not None and timedelta(0)<=age<timedelta(hours=24)):
            row.update(volume_recheck_status="unchanged_recently_rechecked_window",
                       volume_recheck_last_attempt_at=last_attempt,
                       volume_recheck_last_result="zero_volume_unresolved")
            skipped["unchanged_recently_rechecked_window"]+=1
            continue
        eligible.append(job)
    # Magnitude of missing volume, then evidence already contiguous near the
    # present. These rank *requests*, not companies, signals or probabilities.
    def key(job):
        row=observations[job[0]]
        return (row["zero_volume_sessions"],-row["bars"],row["ticker"])
    eligible.sort(key=key)
    for job in eligible[budget:]:
        observations[job[0]]["volume_recheck_status"]="retry_budget_exhausted"
        skipped["retry_budget_exhausted"]+=1
    return eligible[:budget],dict(sorted(skipped.items()))


PRIORITY_CHART_RECHECK_POLICY = "nasdaq_complete_same_response_recovery_v1"
PRIORITY_CHART_RECHECK_MAX = 4


def select_priority_chart_rechecks(observed, identities, directory, checked_at, previous):
    """Reuse a bounded subset of the existing retry budget for listed Nasdaq shares."""
    from scripts.prebreakout_listing_class import verified_directory_calendar_listing
    if directory is None:
        return []
    old_rows = previous.get("observations", []) if isinstance(previous, dict) else []
    prior = {row.get("ticker"): row for row in old_rows if isinstance(row, dict)}
    selected = []
    for index, row in enumerate(observed):
        status = row.get("status")
        if status not in {"known_us_sessions_incomplete", "invalid_ohlcv"}:
            continue
        ticker = row.get("ticker")
        ident = identities.get(ticker, {})
        cap = ident.get("market_cap")
        if (ident.get("currency") != "USD" or ident.get("quote_type") != "EQUITY"
                or type(cap) not in (int, float) or not 300_000_000 <= cap <= 2_000_000_000):
            continue
        prior_retry = prior.get(ticker, {}).get("priority_chart_recheck", {})
        try:
            stamp = datetime.fromisoformat(prior_retry["attempted_at"])
            if prior_retry.get("original_status") == status and timedelta(0) <= checked_at - stamp < timedelta(hours=24):
                # Preserve the dated retry trace, not a new successful observation.
                row["priority_chart_recheck"] = {**prior_retry, "carried_retry_trace": True}
                continue
        except (KeyError, TypeError, ValueError):
            pass
        proof = directory.lookup(ticker)
        if (not isinstance(proof, dict) or proof.get("source") != "nasdaqlisted.txt"
                or proof.get("exchange") not in {"NMS", "NGM", "NCM"}
                or not verified_directory_calendar_listing(proof, ticker, proof["exchange"], checked_at)):
            continue
        selected.append((index, proof))
    # Missing complete sessions before numeric invalidity, deterministic order.
    return sorted(selected, key=lambda x: (observed[x[0]]["status"] != "known_us_sessions_incomplete",
                                           observed[x[0]]["ticker"]))[:PRIORITY_CHART_RECHECK_MAX]


def normalize_priority_chart(frame):
    """Use one raw response; preserve invalid raw rows, correct only exact endpoint ULPs."""
    from scripts.same_response_ohlcv import adjusted_from_raw_bars, positive
    raw = dataframe_bars(frame, include_reported_adjusted_close=True, include_open=True)
    if not raw or len(raw) != len(frame):
        raise ValueError("raw_frame_rows_unverified")
    adjusted, corrections = adjusted_from_raw_bars(raw)
    result = frame.copy()
    for i, (a, b) in enumerate(zip(raw, adjusted)):
        raw_valid = (all(positive(a.get(k)) for k in ("open", "high", "low", "close", "reported_adjusted_close"))
                     and a["low"] <= min(a["open"], a["close"]) <= max(a["open"], a["close"]) <= a["high"]
                     and type(a.get("volume")) in (float, int) and math.isfinite(a["volume"]) and a["volume"] >= 0)
        if not raw_valid:
            # Do not let scaling hide an inconsistent raw candle.
            b["open"] = None
        elif a["open"] == a["close"] and b["open"] != b["close"] and b["open"] in (
                math.nextafter(b["close"], math.inf), math.nextafter(b["close"], -math.inf)):
            b["open"] = b["close"]
            corrections.append({"date": a["date"], "field": "open"})
        for key in ("open", "high", "low", "close"):
            result.iat[i, result.columns.get_loc(key.title())] = b[key]
    return result, corrections


def collect(rows,provider,slot=0,budget=20,checked_at=None,*,previous=None,batch_prices=False,
            listing_directory=None):
    if type(slot)!=int or slot<0 or type(budget)!=int or not 1<=budget<=MAX_PER_RUN:
        raise ValueError(f"slot must be >=0 and budget between 1 and {MAX_PER_RUN}")
    checked_at=checked_at or datetime.now(timezone.utc)
    if checked_at.tzinfo is None:raise ValueError("checked_at must be timezone-aware")
    rotation_aliases={}
    rows=current_listing_rows(rows,checked_at.astimezone(timezone.utc).date(),rotation_aliases=rotation_aliases)
    names=cohort(rows,as_of=checked_at.date())
    # Stable identity of the eligible ticker population; a change in the
    # denominator alone must never be presented as coverage improvement.
    cohort_sha256=hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()
    scan_queue,incompatible_units=usd_collection_queue(rows,names)
    # Keep the canonical alias's place in the rotation, not its old OHLCV,
    # retry priority or observations. Other slots should not be reshuffled
    # merely because the same canonical row now requests the active listing.
    scan_queue.sort(key=lambda ticker:rotation_aliases.get(ticker,ticker))
    selected=pick_research_tickers(scan_queue,slot,budget,previous,checked_at)
    observed=[]
    fresh_histories={}
    volume_recheck_budget=8
    volume_recheck_pending=[]
    isolated_close_pending=[]
    volume_recheck_results=Counter()
    cap_by_ticker={str(row.get("ticker") or "").strip().upper():row.get("market_cap")
                   for row in rows if isinstance(row,dict)}
    heartbeat_cap_by_ticker={str(row.get("ticker") or "").strip().upper():row.get("market_cap")
                             for row in rows if isinstance(row,dict) and row.get("currency")=="USD"}
    listing_start_by_ticker={str(row.get("ticker") or "").strip().upper(): current_listing_start(
        str(row.get("ticker") or "").strip().upper(),row,checked_at.astimezone(timezone.utc).date()) for row in rows if isinstance(row,dict)}
    # Resolve currency independently before fetching prices. Parallelise only
    # metadata; yfinance.download has shared state in older supported versions.
    from concurrent.futures import ThreadPoolExecutor
    from scripts.prebreakout_listing_class import ListingDirectory
    from scripts.prebreakout_recovery_setup import heartbeat_us_closure_due, heartbeat_us_session_evidence
    from scripts.refresh_prebreakout_scanner import _record_scan_chart_metadata
    identity_by_ticker={str(row.get("ticker") or "").strip().upper():row
                        for row in rows if isinstance(row,dict)}
    holiday_directory = (listing_directory if listing_directory is not None else ListingDirectory(checked_at)
                         ) if heartbeat_us_closure_due(checked_at.date()) else None
    holiday_charts = {}

    def resolve_currency(ticker):
        try:
            instrument = provider.Ticker(ticker)
            currency = instrument.fast_info.get("currency")
            cap = heartbeat_cap_by_ticker.get(ticker)
            if (holiday_directory is not None and currency == "USD"
                    and type(cap) in (float,int) and 100_000_000 <= cap < 300_000_000):
                try:
                    # Do not make a per-ticker request or obtain a lazy attribute.
                    history = vars(instrument).get("_price_history")
                    chart = vars(history).get("_history_metadata") if history is not None else None
                    _record_scan_chart_metadata(holiday_charts,ticker,chart,currency)
                except (TypeError,AttributeError):
                    pass
            return currency, None
        except Exception as exc:
            return None, type(exc).__name__
    if batch_prices and selected:
        with ThreadPoolExecutor(max_workers=4) as pool:
            metadata=dict(zip(selected,pool.map(resolve_currency,selected)))
    else:
        metadata={ticker:resolve_currency(ticker) for ticker in selected}
    usd=[ticker for ticker in selected if metadata[ticker]==("USD",None)]
    spy_closes=None
    if usd:
        try:
            benchmark=provider.download("SPY",period="18mo",interval="1d",auto_adjust=True,
                                        threads=False,progress=False,timeout=20,multi_level_index=False)
            spy_closes=benchmark_closes(benchmark,checked_at)
        except Exception:
            spy_closes=None
    frames={}
    if batch_prices:
        # Bounded group requests with provider-owned threading, not concurrent
        # calls to download. Select exact ticker columns; never borrow a peer.
        for offset in range(0,len(usd),12):
            members=usd[offset:offset+12]
            try:
                frame=provider.download(members,period="18mo",interval="1d",
                    auto_adjust=True,threads=4,progress=False,timeout=20,
                    group_by="ticker",multi_level_index=True)
                if getattr(frame.columns,"nlevels",1)==2:
                    for ticker in members:
                        if ticker in frame.columns.get_level_values(0):
                            # Preserve interior gaps; only remove batch alignment
                            # padding at the ends before the existing OHLCV gate.
                            part=frame[ticker]
                            valid=part.dropna(how="all")
                            if not valid.empty:
                                frames[ticker]=part.loc[valid.index[0]:valid.index[-1]]
            except Exception:
                pass
    def session_evidence(ticker,currency):
        return heartbeat_us_session_evidence(
            ticker,currency,holiday_charts.get(ticker),holiday_directory,checked_at)

    for ticker in selected:
        currency,error=metadata[ticker]
        if error:
            observed.append({"ticker":ticker,"status":"provider_error","error_type":error})
            continue
        if currency!="USD":
            observed.append(inspect(ticker,None,currency,checked_at))
            continue
        try:
            frame=frames.get(ticker)
            if frame is None:
                frame=provider.download(ticker,period="18mo",interval="1d",auto_adjust=True,
                                        threads=False,progress=False,timeout=20,multi_level_index=False)
            listing_start=listing_start_by_ticker.get(ticker)
            result=inspect(ticker,frame,currency,checked_at,spy_closes=spy_closes,listing_start=listing_start,
                           heartbeat_cap=heartbeat_cap_by_ticker.get(ticker),
                           heartbeat_session_evidence=session_evidence(ticker,currency),
                           chart_identity=identity_by_ticker.get(ticker),listing_directory=listing_directory)
            if listing_start is not None:
                result["verified_listing_start_session"]=listing_start
            if result["status"]=="zero_volume_interrupted_history":
                volume_recheck_pending.append((len(observed),frame,currency))
            if result["status"]=="invalid_ohlcv" and hasattr(frame,"tail"):
                # The same bounded window and listing boundary as inspect().
                closed=completed_sessions(dataframe_bars(frame.tail(253),include_open=True),
                                          checked_at.date())
                if listing_start is not None:
                    closed=[bar for bar in closed if bar["date"]>=listing_start]
                if (len(closed)>=MIN_BARS and isolated_missing_close_index(closed) is not None):
                    isolated_close_pending.append((len(observed),frame,currency,closed))
            history=result.pop("__closed_history",None)
            if isinstance(history,list):fresh_histories[ticker]=history
            result["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
            if result.get("verified_prebreakout_setup"):
                result["verified_prebreakout_setup"]["marketCapUSD"]=cap_by_ticker[ticker]
                result["verified_prebreakout_setup"]["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
            observed.append(result)
        except Exception as exc:
            observed.append({"ticker":ticker,"status":"provider_error",
                             "error_type":type(exc).__name__})
    priority_jobs=select_priority_chart_rechecks(observed,identity_by_ticker,listing_directory,
                                                  checked_at,previous)
    priority_attempts=[]
    priority_indexes=set()
    for index,proof in priority_jobs:
        original=observed[index]
        ticker=original["ticker"]
        priority_indexes.add(index)
        trace={"policy":PRIORITY_CHART_RECHECK_POLICY,"ticker":ticker,
               "original_status":original["status"],"attempted_at":checked_at.isoformat(),
               "venue":proof["exchange"],"directory_source_sha256":proof["source_sha256"],
               "verified":False,"same_provider_not_exchange_confirmation":True}
        priority_attempts.append(trace)
        original["priority_chart_recheck"]=trace
        try:
            instrument=provider.Ticker(ticker)
            raw=instrument.history(period="18mo",interval="1d",auto_adjust=False,repair=False,timeout=10)
            meta=instrument.get_history_metadata()
            if (meta.get("symbol")!=ticker or meta.get("currency")!="USD"
                    or meta.get("instrumentType")!="EQUITY" or meta.get("exchangeName")!=proof["exchange"]):
                trace["result"]="identity_or_venue_conflict"
                continue
            candidate,corrections=normalize_priority_chart(raw)
            listing_start=listing_start_by_ticker.get(ticker)
            revised=inspect(ticker,candidate,"USD",checked_at,spy_closes=spy_closes,
                            listing_start=listing_start,heartbeat_cap=heartbeat_cap_by_ticker.get(ticker),
                            heartbeat_session_evidence=session_evidence(ticker,"USD"),
                            chart_identity=identity_by_ticker.get(ticker),listing_directory=listing_directory)
            trace.update(result=revised["status"],normalization_policy="same_response_exact_endpoint_v1",
                         normalization_corrections=corrections)
            if (revised["status"]!="evaluable_ohlcv"
                    or revised.get("chart_session_integrity")!="known_us_sessions_complete"):
                continue
            if listing_start is not None:
                revised["verified_listing_start_session"]=listing_start
            history=revised.pop("__closed_history",None)
            if isinstance(history,list):fresh_histories[ticker]=history
            revised["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
            if revised.get("verified_prebreakout_setup"):
                revised["verified_prebreakout_setup"]["marketCapUSD"]=cap_by_ticker[ticker]
                revised["verified_prebreakout_setup"]["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
            trace.update(verified=True,last_session=revised["last_session"],
                         replacement_scope="complete_new_response_no_mixed_bars")
            revised["priority_chart_recheck"]=trace
            observed[index]=revised
        except Exception as exc:
            trace["result"]="provider_or_normalization_"+type(exc).__name__
    remaining_retry_budget=volume_recheck_budget-len(priority_attempts)
    volume_rechecks,volume_recheck_skipped=plan_zero_volume_rechecks(
        volume_recheck_pending,observed,previous,checked_at,remaining_retry_budget)
    for index,frame,currency in volume_rechecks:
        result=observed[index]
        ticker=result["ticker"]
        listing_start=listing_start_by_ticker.get(ticker)
        try:
            instrument=provider.Ticker(ticker)
            alternative=instrument.history(period="18mo",interval="1d",
                                           auto_adjust=True,repair=False,timeout=10)
            meta=instrument.get_history_metadata()
            if meta.get("symbol")!=ticker or meta.get("currency")!=currency:
                verdict="alternative_identity_or_quote_currency_conflict"
            else:
                verdict=verify_zero_volume_recheck(frame,alternative,checked_at,listing_start=listing_start)
            if verdict=="verified":
                revised=inspect(ticker,alternative,currency,checked_at,spy_closes=spy_closes,listing_start=listing_start,
                           heartbeat_cap=heartbeat_cap_by_ticker.get(ticker),
                           heartbeat_session_evidence=session_evidence(ticker,currency),
                           chart_identity=identity_by_ticker.get(ticker),listing_directory=listing_directory)
                if listing_start is not None:
                    revised["verified_listing_start_session"]=listing_start
                if revised["status"]=="evaluable_ohlcv":
                    history=revised.pop("__closed_history",None)
                    if isinstance(history,list):fresh_histories[ticker]=history
                    revised["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
                    if revised.get("verified_prebreakout_setup"):
                        revised["verified_prebreakout_setup"]["marketCapUSD"]=cap_by_ticker[ticker]
                        revised["verified_prebreakout_setup"]["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
                    revised.update(volume_recheck_verified=True,
                                   zero_volume_window_sha256=result["zero_volume_window_sha256"],
                                   zero_volume_sessions_in_original=result["zero_volume_sessions"])
                    observed[index]=result=revised
                else:
                    verdict="replacement_not_evaluable"
        except Exception:
            verdict="retrieval_failed"
        result.update(volume_recheck_status=verdict,
                      volume_recheck_last_attempt_at=checked_at.isoformat(),
                      volume_recheck_last_result=verdict)
        volume_recheck_results[verdict]+=1
    # All three recovery paths share the original eight-request ceiling.
    partial_budget=remaining_retry_budget-len(volume_rechecks)
    isolated_close_attempts=[]
    remaining_isolated=[job for job in isolated_close_pending if job[0] not in priority_indexes]
    for index,frame,currency,closed in remaining_isolated[:partial_budget]:
        result=observed[index]
        ticker=result["ticker"]
        listing_start=listing_start_by_ticker.get(ticker)
        trace={"ticker":ticker}
        isolated_close_attempts.append(trace)
        try:
            repaired=recover_isolated_close(provider,ticker,currency,closed,checked_at.date(),
                                            trace,observed_window_only=True)
            if repaired is None:
                continue
            evidence=trace["verified_close"]
            # Update precisely one missing Close in a copy of the input frame,
            # then run the ordinary USD, OHLCV, 220-session and setup gates.
            matches=[i for i,stamp in enumerate(frame.index)
                     if stamp.date().isoformat()==evidence["date"]]
            if len(matches)!=1:
                trace.update(verified=False,rejection_reason="original_frame_session_not_unique")
                continue
            candidate=frame.copy()
            candidate.iat[matches[0],candidate.columns.get_loc("Close")]=evidence["close"]
            revised=inspect(ticker,candidate,currency,checked_at,spy_closes=spy_closes,
                            listing_start=listing_start,heartbeat_cap=heartbeat_cap_by_ticker.get(ticker),
                            heartbeat_session_evidence=session_evidence(ticker,currency),
                           chart_identity=identity_by_ticker.get(ticker),listing_directory=listing_directory)
            if revised["status"]!="evaluable_ohlcv":
                trace.update(verified=False,rejection_reason="replacement_not_evaluable")
                continue
            if listing_start is not None:
                revised["verified_listing_start_session"]=listing_start
            history=revised.pop("__closed_history",None)
            if isinstance(history,list):fresh_histories[ticker]=history
            revised["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
            if revised.get("verified_prebreakout_setup"):
                revised["verified_prebreakout_setup"]["marketCapUSD"]=cap_by_ticker[ticker]
                revised["verified_prebreakout_setup"]["early_setup_policy_version"]=EARLY_SETUP_POLICY_VERSION
            revised["isolated_close_recheck"]=evidence
            observed[index]=revised
        except (RuntimeError,ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
            trace.update(verified=False,rejection_reason="isolated_close_frame_exception_"+type(exc).__name__)
    evaluable=sum(x["status"]=="evaluable_ohlcv" for x in observed)
    technical_rejections=dict(sorted(Counter(
        x.get("technical_first_rejection","not_recorded_legacy")
        for x in observed if x["status"]=="evaluable_ohlcv").items()))
    attempt_status_counts=dict(sorted(Counter(x["status"] for x in observed).items()))
    provider_error_type_counts=dict(sorted(Counter(x["error_type"] for x in observed
        if x["status"]=="provider_error" and x.get("error_type")).items()))
    signals=[x["verified_prebreakout_setup"] for x in observed if x.get("verified_prebreakout_setup")]
    heartbeat=[watch for row in observed
               if (watch:=row.pop("__heartbeat_pre_pivot_watch",None)) is not None]
    heartbeat.sort(key=lambda row:(-row["setup_score"],row["ticker"]))
    from scripts.prebreakout_recovery_setup import HEARTBEAT_PRE_CROSS_POLICY
    transition=[item for row in observed
                if (item:=row.pop("__heartbeat_sma150_transition",None)) is not None]
    transition_rows=sorted((row for row,_ in transition if row is not None),
        key=lambda row:(row["stage"]!="first_close_above_sma150",abs(row["ma150_distance_pct"]),row["ticker"]))
    return {"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
            "__fresh_histories":fresh_histories,
            "__spy_closes":spy_closes or {},
            "early_setup_policy_version":EARLY_SETUP_POLICY_VERSION,
            "status":"observed_research_only_not_breakout_signals",
            "generated_at":checked_at.isoformat(),"source":"yfinance",
            "universe_100m_2b_count":len(names),
            "universe_cap_range_usd":[100_000_000,2_000_000_000],
            "universe_100m_500m_count":sum(1 for cap in (cap_by_ticker[t] for t in names)
                                            if type(cap) in (int,float) and cap<500_000_000),
            "universe_tickers_sha256":cohort_sha256,
            "universe_tickers":names,"slot":slot,"budget":budget,
            "provider_tickers_attempted":len(observed),
            "quote_unit_allocation_audit":{
                "nominal_cap_roster":len(names),"eligible_for_provider_attempt":len(scan_queue),
                "known_incompatible_quote_units":sum(incompatible_units.values()),
                "by_incompatible_quote_unit":incompatible_units,
                "fresh_attempts":len(observed),"provider_usd_quote_gate_unchanged":True},
            "provider_attempt_status_counts":attempt_status_counts,
            "chart_session_policy":CHART_SESSION_POLICY,
            "chart_session_integrity_counts":dict(sorted(Counter(
                row.get("chart_session_integrity","chart_not_evaluable_before_calendar")
                for row in observed).items())),
            "provider_error_type_counts":provider_error_type_counts,
            "volume_recheck_audit":{"needed":len(volume_recheck_pending),
                "attempted":len(volume_rechecks),"max_per_slot":volume_recheck_budget,
                "available_after_priority":remaining_retry_budget,
                "not_attempted":len(volume_recheck_pending)-len(volume_rechecks),
                "skipped":volume_recheck_skipped,
                "results":dict(volume_recheck_results),"same_provider_not_exchange_confirmation":True},
            "priority_chart_recheck_audit":{"policy":PRIORITY_CHART_RECHECK_POLICY,
                "attempted":len(priority_attempts),"max_per_slot":PRIORITY_CHART_RECHECK_MAX,
                "shared_recheck_cap":volume_recheck_budget,
                "verified":sum(row["verified"] for row in priority_attempts),
                "observations":priority_attempts},
            "isolated_close_recheck_audit":{"needed":len(isolated_close_pending),
                "attempted":len(isolated_close_attempts),
                "verified":sum(row.get("verified") is True for row in isolated_close_attempts),
                "shared_recheck_cap":volume_recheck_budget,"max_from_unused_slots":partial_budget,
                "same_provider_not_exchange_confirmation":True,
                "observations":isolated_close_attempts},
            "evaluable_ohlcv":evaluable,"observed_incomplete":len(observed)-evaluable,
            "technical_first_rejection_counts":technical_rejections,
            "technical_structure_audit":technical_structure_audit(observed),
            "independent_geometry_audit":independent_geometry_audit(observed),
            "phase_robustness_audit":phase_robustness_audit(observed),
            "swing_geometry_audit":swing_geometry_audit(observed),
            "technical_evidence_audit":technical_evidence_audit(observed),
            "cohort_churn_audit":cohort_churn_audit({"universe_tickers":names},previous,observed),
            "not_observed":len(names)-len(observed),
            "universe_coverage_pct":round(100*evaluable/len(names),2) if names else None,
            "point_in_time_caveat":"market_caps_from_current_index_not_historical_asof_snapshots",
            "not_breakout_candidates":True,"no_success_probability":True,
            "validated_prebreakout_setups":len(signals),"signals":signals,
            "heartbeat_pre_pivot_watch":heartbeat,
            "heartbeat_sma150_transition":{"policy":HEARTBEAT_PRE_CROSS_POLICY,
                 "captured_at":checked_at.isoformat(),"probability_calibrated":False,
                 "first_adjudication_counts":dict(sorted(Counter(reason for _,reason in transition).items())),
                 "rows":transition_rows},
            "geometry_watch_observations":geometry_watch_observations(observed,checked_at),
            "swing_watch_observations":swing_watch_observations(observed),
            "observations":observed}


def merge_slots(current, previous, now, ttl_hours=96, *, eligible_tickers=None,
                listing_directory=None, identity_by_ticker=None):
    """Merge only recent, independently collected OHLCV. Never revive stale setups."""
    from datetime import timedelta
    if not isinstance(previous,dict) or previous.get("schema")!=current.get("schema"):
        return current
    cutoff=now-timedelta(hours=ttl_hours)
    eligible=set(eligible_tickers) if eligible_tickers is not None else None
    count=current.get("universe_100m_2b_count",current.get("universe_100m_500m_count")) or 0
    if eligible is not None and len(eligible)!=count:
        raise ValueError("current smallcap universe count and identities disagree")
    excluded_outside_current_universe=0
    observations={}
    for entry in previous.get("observations",[]):
        if not isinstance(entry,dict):continue
        ticker=str(entry.get("ticker") or "").strip().upper()
        timestamp=entry.get("observation_checked_at") or entry.get("ohlcv_observed_at") or previous.get("generated_at")
        try:
            seen=datetime.fromisoformat(str(timestamp).replace("Z","+00:00"))
        except (TypeError,ValueError):
            continue
        if not ticker or seen.tzinfo is None or not cutoff<=seen<=now:
            continue
        if eligible is not None and ticker not in eligible:
            excluded_outside_current_universe+=1
            continue
        # Legacy rows without per-ticker timestamps are anchored to the
        # previous file generation ONCE; never refresh their evidence age merely
        # because a later batch publishes another symbol.
        observations[ticker]={**entry,"observation_checked_at":seen.astimezone(timezone.utc).isoformat()}
    for entry in current.get("observations",[]):
        if isinstance(entry,dict) and entry.get("ticker"):
            ticker=str(entry["ticker"]).strip().upper()
            if eligible is not None and ticker not in eligible:
                raise ValueError("observed smallcap ticker outside current eligible universe")
            observations[ticker]={**entry,"observation_checked_at":now.isoformat()}
    all_rows=list(observations.values())
    # A carry is historical evidence, not proof of the latest session. Exclude
    # stale known-US rows from current visible setup/watch lists without altering
    # their original observation or forward research evidence.
    action_rows=[]
    missing_latest_excluded=0
    for row in all_rows:
        if row.get("status")=="evaluable_ohlcv" and listing_directory is not None:
            current_session=session_integrity([{"date":row.get("last_session")}],
                row["ticker"],(identity_by_ticker or {}).get(row["ticker"]),listing_directory,now)
            if current_session=="known_us_sessions_incomplete":
                missing_latest_excluded+=1
                continue
        action_rows.append(row)
    # Research coverage is a rolling 96h observation window, not proof that a
    # setup is still actionable. A prior setup may only remain in the current
    # signals list within its shorter 18h verification window.
    signal_cutoff=now-timedelta(hours=18)
    signals=[]
    historical_setups_excluded=0
    previous_policy_setups_excluded=0
    for row in action_rows:
        setup=row.get("verified_prebreakout_setup")
        if row.get("status")!="evaluable_ohlcv" or not isinstance(setup,dict):
            continue
        if (row.get("early_setup_policy_version")!=EARLY_SETUP_POLICY_VERSION or
            setup.get("early_setup_policy_version")!=EARLY_SETUP_POLICY_VERSION or
            setup.get("strict_base_lineage_revision")!=STRICT_BASE_LINEAGE_REVISION):
            previous_policy_setups_excluded+=1
            continue
        raw_timestamp=(row.get("observation_checked_at") or
                       row.get("ohlcv_observed_at"))
        try:
            verified=datetime.fromisoformat(str(raw_timestamp).replace("Z","+00:00"))
        except (TypeError,ValueError):
            verified=None
        if (verified is None or verified.tzinfo is None or
            not signal_cutoff<=verified<=now):
            historical_setups_excluded+=1
            continue
        signals.append(setup)
    evaluable=sum(row.get("status")=="evaluable_ohlcv" for row in all_rows)
    technical_rejections=dict(sorted(Counter(
        row.get("technical_first_rejection","not_recorded_legacy")
        for row in all_rows if row.get("status")=="evaluable_ohlcv").items()))
    return {**current,"observations":all_rows,"signals":signals,
            "evaluable_ohlcv":evaluable,"observed_incomplete":len(all_rows)-evaluable,
            "technical_first_rejection_counts":technical_rejections,
            "technical_structure_audit":technical_structure_audit(all_rows),
            "independent_geometry_audit":independent_geometry_audit(all_rows),
            "phase_robustness_audit":phase_robustness_audit(all_rows),
            "swing_geometry_audit":swing_geometry_audit(all_rows),
            "technical_evidence_audit":technical_evidence_audit(all_rows),
            "cohort_churn_audit":cohort_churn_audit(current,previous,all_rows),
            "not_observed":max(0,count-len(all_rows)),
            "universe_coverage_pct":round(100*evaluable/count,2) if count else None,
            "validated_prebreakout_setups":len(signals),
            "geometry_watch_observations":geometry_watch_observations(action_rows,now),
            "swing_watch_observations":swing_watch_observations(action_rows),
            "current_action_rows_excluded_missing_known_us_session":missing_latest_excluded,
            "setup_verification_window_hours":18,
            "historical_setups_excluded_as_stale":historical_setups_excluded,
            "previous_policy_setups_excluded":previous_policy_setups_excluded,
            "coverage_window_hours":ttl_hours,
            "distinct_tickers_observed":len(all_rows),
            "excluded_outside_current_universe":excluded_outside_current_universe}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--slot",type=int,default=0)
    parser.add_argument("--budget",type=int,default=20)
    parser.add_argument("--output",type=Path,default=DEFAULT_OUTPUT)
    args=parser.parse_args()
    import yfinance as yf
    index_path=ROOT/"data/stocks-index.json"
    index_bytes=index_path.read_bytes()
    rows=json.loads(index_bytes).get("stocks",[])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    try:
        previous=json.loads(args.output.read_text(encoding="utf-8"))
    except (FileNotFoundError,ValueError,OSError):
        previous={}
    from scripts.prebreakout_listing_class import ListingDirectory
    checked_at=datetime.now(timezone.utc)
    listing_directory=ListingDirectory(checked_at)
    identity_by_ticker={row["ticker"]:row for row in current_listing_rows(rows,checked_at.date())
                        if isinstance(row,dict) and isinstance(row.get("ticker"),str)}
    result=collect(rows,yf,args.slot,args.budget,checked_at=checked_at,previous=previous,
                   batch_prices=True,listing_directory=listing_directory)
    result["universe_source_index_sha256"]=hashlib.sha256(index_bytes).hexdigest()
    fresh_observations={"observations":result.get("observations",[])}
    result=merge_slots(result,previous,datetime.fromisoformat(result["generated_at"]),
                       eligible_tickers=result["universe_tickers"],listing_directory=listing_directory,
                       identity_by_ticker=identity_by_ticker)
    from research.prebreakout.smallcap_watch_forward import reconcile
    fresh_histories=result.pop("__fresh_histories",{})
    spy_closes=result.pop("__spy_closes",{})
    result.update(reconcile(previous,result,fresh_histories,spy_closes,
                            datetime.fromisoformat(result["generated_at"])))
    from research.prebreakout.smallcap_accumulation_forward import reconcile_accumulation
    result.update(reconcile_accumulation(previous,fresh_observations,fresh_histories,spy_closes,
                                         datetime.fromisoformat(result["generated_at"])))
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="observations"}))

if __name__=="__main__":main()
