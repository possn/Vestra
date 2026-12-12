"""Prospective follow-up of *observed* small-cap watch episodes, never signals.

The anchor is frozen at the first publication. Future returns are filled only
from a later independent download; unobserved sessions remain unknown.
"""
from datetime import datetime, timedelta, timezone
import math

HORIZONS=(5,10,20,60)
MAX_AGE_DAYS=150
MAX_EPISODES=400


def _finite_positive(value):
    return type(value) in (int,float) and math.isfinite(value) and value>0


def _capture_timing(anchor, first_session, now):
    """NY cash-clock diagnostic, not proof of the ticker's listing or fill."""
    from scripts.us_cash_session_clock import us_cash_session_open
    stamp=anchor.get("captured_at")
    try:
        captured=datetime.fromisoformat(stamp)
        if captured.tzinfo is None or captured>=now:
            return "invalid_capture"
        ref=datetime.fromisoformat(anchor["anchor_session"]).date()
        first=datetime.fromisoformat(first_session).date()
        if first<=ref or captured.astimezone(timezone.utc).date()<=ref:
            return "invalid_capture"
    except (KeyError,TypeError,ValueError):
        return "invalid_capture"
    return ("before_first_observed_us_cash_open" if captured<us_cash_session_open(first)
            else "at_or_after_first_observed_us_cash_open")


def reference_only_outcome(value):
    """Project earlier values without republishing unproven benchmark fields."""
    if not isinstance(value,dict):
        return value
    projected={k:v for k,v in value.items() if k not in
               ("spy_return_pct","excess_return_pct_points","completed_aligned_sessions")}
    old_count=value.get("completed_aligned_sessions")
    if type(old_count) is int and old_count in HORIZONS:
        projected.setdefault("completed_observed_ticker_sessions",old_count)
    return {**projected,"reference_basis":"frozen_prior_adjusted_close_not_executable",
            "executable_entry":False,
            "benchmark_status":"unproven_frozen_listing_and_issuer_basis",
            "capture_timing":value.get("capture_timing","legacy_timing_not_verified")}


def _outcome(anchor, history, spy_history, horizon, now):
    """Descriptive reference-close return using exactly N later observed closes.

    SPY may corroborate a session date, not instrument market or benchmark
    suitability. No current anchor has independently frozen domestic and listing evidence.
    """
    if not isinstance(history,list):return None
    days=[row[0] for row in history]
    if len(days)!=len(set(days)) or days!=sorted(days):return None
    anchor_day=anchor["anchor_session"]
    if anchor_day not in days:return None
    index=days.index(anchor_day)
    forward=history[index+1:index+horizon+1]
    if len(forward)<horizon or forward[-1][0]>=now.date().isoformat():return None
    first=forward[0][0]
    timing=_capture_timing(anchor,first,now)
    if timing=="invalid_capture":return None
    if not isinstance(spy_history,dict) or not _finite_positive(spy_history.get(first)):
        timing="first_observed_us_reference_session_unverified"
    prices=[row[1] for row in forward]
    if not all(_finite_positive(x) for x in prices):return None
    old_close=history[index][1]
    if (not _finite_positive(old_close) or not _finite_positive(anchor.get("anchor_close"))
            or abs(old_close/anchor["anchor_close"]-1)>.001):
        return None  # Adjusted history changed since capture; cannot compare bases.
    ret=prices[-1]/anchor["anchor_close"]-1
    peak=anchor["anchor_close"]
    max_drawdown=0.0
    for close in prices:
        peak=max(peak,close)
        max_drawdown=min(max_drawdown,close/peak-1)
    return reference_only_outcome({
        "first_observed_session":first,"last_session":forward[-1][0],
        "return_pct":round(100*ret,4),"max_drawdown_pct":round(100*max_drawdown,4),
        "completed_observed_ticker_sessions":horizon,"capture_timing":timing,
        "timing_basis":"new_york_cash_clock_not_verified_ticker_venue",
        "price_basis":"yfinance_auto_adjusted_rechecked_within_0_1pct"})


def reconcile(previous, current, fresh_histories, spy_history, now):
    """Keep immutable anchors; mature outcomes without inventing absent bars."""
    prior=previous.get("prospective_watch_episodes",[]) if isinstance(previous,dict) else []
    episodes={}
    cutoff=(now-timedelta(days=MAX_AGE_DAYS)).date().isoformat()
    for row in prior if isinstance(prior,list) else []:
        if not isinstance(row,dict):continue
        key=row.get("episode_id")
        if (not isinstance(key,str) or key in episodes or
            not isinstance(row.get("anchor_session"),str) or row["anchor_session"]<cutoff or
            not _finite_positive(row.get("anchor_close")) or
            not isinstance(row.get("outcomes"),dict)):continue
        episodes[key]={**row,"outcomes":{h:reference_only_outcome(value)
                                        for h,value in row["outcomes"].items()}}
    for watch in current.get("geometry_watch_observations",[]):
        ticker=watch.get("ticker")
        day=watch.get("last_session")
        history=fresh_histories.get(ticker)
        if (not isinstance(history,list) or not history or history[-1][0]!=day or
            day>=now.date().isoformat()):continue
        close=history[-1][1]
        if not _finite_positive(close):continue
        # One anchor per ticker per 60-session observation cycle. Do not
        # manufacture a fresh episode on every four-hour collection slot.
        if any(e.get("ticker")==ticker and e["anchor_session"]>=
               (now-timedelta(days=95)).date().isoformat() for e in episodes.values()):continue
        key=f"{ticker}:{day}"
        episodes[key]={"episode_id":key,"ticker":ticker,"anchor_session":day,
            "captured_at":now.isoformat(),"anchor_close":round(close,6),
            "anchor_status":watch["status"],
            "anchor_technical_evidence":watch.get("technical_evidence"),
            "anchor_base_width_pass":watch["base_width_pass"],
            "anchor_contractions_pass":watch["contractions_pass"],
            "outcomes":{},"research_only_not_signal":True}
    for episode in episodes.values():
        ticker=episode["ticker"]
        history=fresh_histories.get(ticker)
        if not isinstance(history,list):continue
        for horizon in HORIZONS:
            key=str(horizon)
            if key in episode["outcomes"]:continue
            observed=_outcome(episode,history,spy_history,horizon,now)
            if observed is not None:
                episode["outcomes"][key]=observed
    ordered=sorted(episodes.values(),key=lambda row:(row["anchor_session"],row["ticker"]))[-MAX_EPISODES:]
    mature={str(h):sum(str(h) in row["outcomes"] for row in ordered) for h in HORIZONS}
    return {"prospective_watch_episodes":ordered,
            "prospective_watch_audit":{
                "episodes":len(ordered),"matured_by_horizon":mature,
                "reference_close_not_executable":True,
                "benchmark_status":"unproven_frozen_listing_and_issuer_basis",
                "capture_timing_counts":{tag:sum(value.get("capture_timing")==tag
                    for row in ordered for value in row["outcomes"].values() if isinstance(value,dict))
                    for tag in ("before_first_observed_us_cash_open","at_or_after_first_observed_us_cash_open",
                                "first_observed_us_reference_session_unverified","legacy_timing_not_verified")},
                "pending_by_horizon":{str(h):len(ordered)-mature[str(h)] for h in HORIZONS},
                "no_unobserved_zero_returns_or_success_probability":True,
                "partial_geometry_experimental_not_verified_signal":True,
                "forward_prices_only_from_later_provider_observation":True,
                "not_pit_corporate_action_verified":True}}
