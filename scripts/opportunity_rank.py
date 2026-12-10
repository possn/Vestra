"""Best Opportunities Now overlay with strict evidence and timing gates.

The ranking is intentionally different from a list of the highest-quality
companies. A strong company that has already run hard can be a poor opportunity
*now*. Best Opportunities therefore combines structural quality with an
"early-momentum" timing layer: improving price/expectations/recovery is rewarded,
while obvious short-term overextension is capped.

This is a prioritisation aid, not an investment recommendation. Missing evidence
stays missing and sparse dossiers are never promoted by renormalising a handful
of favourable inputs.
"""
from __future__ import annotations

import datetime as dt


FEATURED_OPPORTUNITY_MIN_SCORE = 54.0


def _f(v):
    try:
        if v is None or isinstance(v, bool) or (type(v).__module__.startswith("numpy") and type(v).__name__ in ("bool", "bool_")) or v == "":
            return None
        x = float(v)
        return x if x == x and abs(x) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _clip(x):
    return max(0.0, min(100.0, x))


def _weighted(parts):
    vals = [(v, w) for v, w in parts if v is not None]
    if not vals:
        return None
    den = sum(w for _, w in vals)
    return sum(v * w for v, w in vals) / den if den else None


def _fixed_weighted(parts, neutral=50.0):
    """Fixed nominal weights with an explicit neutral prior for missing signals.

    Discovery ranking must not reward sparse dossiers by silently renormalising
    the remaining favourable components. The returned coverage is the fraction
    of nominal ranking weight backed by observed signals.
    """
    total = sum(w for _, w in parts)
    if total <= 0:
        return None, 0.0
    observed = sum(w for v, w in parts if v is not None)
    value = sum((v if v is not None else neutral) * w for v, w in parts) / total
    return value, observed / total


def _gate(name, passed, value=None, threshold=None, detail=None):
    out = {"name": name, "passed": bool(passed)}
    if value is not None:
        out["value"] = value
    if threshold is not None:
        out["threshold"] = threshold
    if detail:
        out["detail"] = detail
    return out


def _closes(row):
    """Fail closed on corrupt daily close histories instead of compressing gaps.

    Dropping a missing/NaN bar silently turns a 20-session return into a
    non-20-session return and can give Discovery fictitious early momentum.
    """
    import math
    history = row.get("price_history_1y") or []
    out = []
    for item in history:
        try:
            value = item.get("close") if isinstance(item, dict) else item
            if isinstance(value, bool):
                return []
            close = float(value)
        except (TypeError, ValueError):
            return []
        if not math.isfinite(close) or close <= 0:
            return []
        out.append(close)
    return out

def _ret(closes, periods):
    if len(closes) <= periods or closes[-periods - 1] <= 0:
        return None
    return (closes[-1] / closes[-periods - 1] - 1.0) * 100.0


def _band_score(v, bands):
    """Piecewise score using inclusive upper bounds."""
    if v is None:
        return None
    for upper, score in bands:
        if v <= upper:
            return float(score)
    return float(bands[-1][1])


def _timing_assessment(row):
    """Prefer an emerging move, not a move that is already obviously extended.

    Sweet spot:
    - 20d return mildly positive (roughly 1-10%)
    - 60d return positive but not parabolic (roughly 3-25%)
    - some room below the 52-week high, unless fundamentals are clearly improving
    - improving estimates/recovery can confirm the inflection.
    """
    closes = _closes(row)
    history = row.get("price_history_1y") or []
    dated = any(isinstance(x, dict) and ("date" in x or "timestamp" in x) for x in history)
    # Production dossier histories are weekly. Only the independently fetched
    # daily return feed may provide session-based momentum for dated rows.
    daily = None
    if dated or row.get("market_return_asof_date") is not None:
        try:
            observed = dt.date.fromisoformat(str(row.get("market_return_asof_date")))
            if 0 <= (dt.datetime.now(dt.timezone.utc).date() - observed).days <= 7:
                daily = tuple(_f(row.get(f"market_return_{p}d_pct")) for p in (5, 20, 60))
                if daily[1] is None or any(v is not None and v <= -100 for v in daily):
                    daily = None
        except (ValueError, TypeError):
            pass
    if ((dated or row.get("market_return_asof_date") is not None) and daily is None) or (daily is None and len(closes) < 22):
        return {
            "score": None,
            "label": "Dados de preço insuficientes",
            "reasons": [],
            "cautions": ["Histórico insuficiente para avaliar o timing"],
            "return_5d_pct": None,
            "return_20d_pct": None,
            "return_60d_pct": None,
            "drawdown_from_high_pct": None,
            "overextended": False,
            "severely_overextended": False,
        }

    r5, r20, r60 = daily if daily is not None else tuple(_ret(closes, p) for p in (5, 20, 60))
    high = max(closes) if closes else None
    dd = (closes[-1] / high - 1.0) * 100.0 if high else None
    room = abs(dd) if dd is not None else None

    # Reward the start/middle of a move; penalise a parabolic move or a falling knife.
    s20 = _band_score(r20, [(-12, 20), (-5, 38), (0, 58), (4, 86), (10, 92), (16, 72), (24, 48), (10**9, 28)])
    s60 = _band_score(r60, [(-25, 18), (-10, 35), (0, 55), (8, 82), (20, 90), (30, 75), (45, 50), (10**9, 30)]) if r60 is not None else None

    if room is None:
        s_room = None
    elif room < 2:
        s_room = 48.0
    elif room < 5:
        s_room = 62.0
    elif room <= 20:
        s_room = 88.0
    elif room <= 35:
        s_room = 72.0
    elif room <= 50:
        s_room = 48.0
    else:
        s_room = 28.0

    timing = _weighted([(s20, .42), (s60, .36), (s_room, .22)])
    reasons = []
    cautions = []

    est = str(row.get("estimate_signal") or "").lower()
    recovery = str(row.get("recovery_status") or "").lower()
    thesis = str(row.get("thesis_direction") or "").lower()

    if timing is not None:
        if est == "improving":
            timing += 7
            reasons.append("Revisões/expectativas a melhorar")
        elif est == "deteriorating":
            timing -= 9
            cautions.append("Expectativas a deteriorar")
        if recovery == "confirmed":
            timing += 8
            reasons.append("Recuperação confirmada")
        elif recovery == "recovering":
            timing += 5
            reasons.append("Recuperação em curso")
        elif recovery in ("failed", "bounce_only"):
            timing -= 9
            cautions.append("Preço sem confirmação fundamental")
        if thesis == "up":
            timing += 3
        elif thesis == "down":
            timing -= 4

    if r20 is not None and 1 <= r20 <= 10:
        reasons.append("Momentum de 20 dias ainda em zona inicial")
    if r60 is not None and 3 <= r60 <= 25:
        reasons.append("Momentum de 60 dias positivo sem extensão excessiva")
    if room is not None and 5 <= room <= 25:
        reasons.append("Ainda existe margem face ao máximo de 52 semanas")

    overextended = bool(
        (r20 is not None and r20 > 18)
        or (r60 is not None and r60 > 35)
        or (room is not None and room < 2 and r60 is not None and r60 > 20)
    )
    severely_overextended = bool(
        (r20 is not None and r20 > 28)
        or (r60 is not None and r60 > 50)
    )
    if severely_overextended:
        cautions.append("Movimento recente muito esticado")
        if timing is not None:
            timing -= 18
    elif overextended:
        cautions.append("Preço já bastante esticado no curto prazo")
        if timing is not None:
            timing -= 10

    if r20 is not None and r20 < -8:
        cautions.append("Momentum de curto prazo ainda negativo")
    if r60 is not None and r60 < -15:
        cautions.append("Tendência de 60 dias ainda fraca")

    timing = round(_clip(timing), 1) if timing is not None else None
    if timing is None:
        label = "Dados insuficientes"
    elif timing >= 78:
        label = "Momento emergente"
    elif timing >= 64:
        label = "Momento favorável"
    elif timing >= 50:
        label = "Timing neutro"
    elif overextended:
        label = "Preço esticado"
    else:
        label = "Timing fraco"

    return {
        "score": timing,
        "label": label,
        "reasons": reasons[:4],
        "cautions": cautions[:4],
        "return_5d_pct": round(r5, 2) if r5 is not None else None,
        "return_20d_pct": round(r20, 2) if r20 is not None else None,
        "return_60d_pct": round(r60, 2) if r60 is not None else None,
        "drawdown_from_high_pct": round(dd, 2) if dd is not None else None,
        "overextended": overextended,
        "severely_overextended": severely_overextended,
    }



def _relative_strength_context(timing: dict, row: dict) -> dict:
    """Descriptive 20-session strength relative to the same-period broad market.

    Never infer a market return from a regime label, or count it as alpha.
    Values are in percentage points and become unavailable when either side
    is unverified.
    """
    stock = _f(timing.get("return_20d_pct"))
    market = _f(row.get("opportunity_market_return_20d_pct"))
    if stock is None or market is None:
        return {"status": "unavailable", "excess_20d_pp": None,
                "reason": "Comparação de 20 sessões sem evidência suficiente"}
    excess = round(stock - market, 2)
    return {"status": "outperforming" if excess > 0 else "underperforming" if excess < 0 else "matching",
            "excess_20d_pp": excess,
            "reason": f"Força relativa ao mercado (20 sessões): {excess:+.2f} pp"}


def _sector_relative_strength_context(timing, row):
    """Sector comparison only when a matched ETF observation is verified."""
    stock = _f(row.get("opportunity_stock_return_20d_pct"))
    sector = _f(row.get("opportunity_sector_return_20d_pct"))
    ticker = str(row.get("opportunity_sector_benchmark_ticker") or "").strip().upper()
    if stock is None or sector is None or not ticker or row.get("opportunity_sector_benchmark_verified") is not True:
        return {"status": "unavailable", "excess_20d_pp": None, "benchmark": None}
    excess = round(stock - sector, 2)
    return {"status": "outperforming" if excess > 0 else "underperforming" if excess < 0 else "matching",
            "excess_20d_pp": excess, "benchmark": ticker}


def _event_risk_context(row: dict) -> dict:
    """Summarise imminent binary-event risk without adding alpha.

    Earnings are inherently uncertain around the print, even when estimates are
    improving. Separately, the Catalyst engine can identify dated high-importance
    risk events. Only dated/explicit events constrain Opportunity priority.
    """
    today = dt.date.today()
    analyst_days = row.get("analyst_days_to_earnings")
    try:
        analyst_days = int(analyst_days) if analyst_days is not None else None
    except (TypeError, ValueError):
        analyst_days = None
    earnings_risk = str(row.get("earnings_event_risk") or "").lower()

    best = {
        "status": "none",
        "days": None,
        "date": None,
        "source": None,
    }

    if (analyst_days is not None and 0 <= analyst_days <= 3) or earnings_risk == "imminent":
        best = {
            "status": "earnings_imminent",
            "days": analyst_days,
            "date": row.get("analyst_next_earnings_date"),
            "source": "earnings",
        }
    elif analyst_days is not None and 0 <= analyst_days <= 14:
        best = {
            "status": "earnings_near",
            "days": analyst_days,
            "date": row.get("analyst_next_earnings_date"),
            "source": "earnings",
        }

    dated_risks = []
    for event in row.get("catalyst_events") or []:
        if not isinstance(event, dict):
            continue
        if str(event.get("tone") or "").lower() != "risk":
            continue
        if str(event.get("importance") or "").lower() != "high":
            continue
        raw_date = str(event.get("date") or "")[:10]
        if not raw_date:
            continue
        try:
            event_date = dt.date.fromisoformat(raw_date)
        except ValueError:
            continue
        days = (event_date - today).days
        if 0 <= days <= 14:
            dated_risks.append((days, raw_date, str(event.get("kind") or "catalyst")))

    if dated_risks:
        days, raw_date, kind = min(dated_risks)
        status = "high_risk_imminent" if days <= 7 else "high_risk_near"
        # A dated high-importance risk event is more constraining than the
        # generic uncertainty of an earnings print.
        best = {
            "status": status,
            "days": days,
            "date": raw_date,
            "source": kind or "catalyst",
        }

    return best


def revision_evidence_status(row: dict) -> str:
    """Shared analyst revision contract for upside and Discovery strategies."""
    age = _f(row.get("analyst_snapshot_age_days"))
    refresh = str(row.get("analyst_refresh_state") or "").lower()
    coverage = _f(row.get("analyst_coverage_pct"))
    confidence = str(row.get("estimate_confidence") or "").lower()
    if age is None:
        return "unavailable"
    if refresh == "cached_after_refresh_failure" or age > 7:
        return "stale"
    if coverage is None or coverage < 50 or confidence != "high":
        return "limited"
    return "current"


def _upside_support(row: dict) -> dict:
    """Classify whether headline upside is backed by sufficiently durable evidence.

    This is deliberately a gate/cap, not another alpha score. Internal fair value
    is primary; analyst targets are only corroboration. A good company with good
    timing may still be worth investigating without valuation support, but it
    must not be promoted into the strongest opportunity labels.
    """
    fv = _f(row.get("fair_value_upside_pct"))
    mos = _f(row.get("margin_of_safety_pct"))
    pt = _f(row.get("analyst_price_target_upside_pct"))
    vconf = str(row.get("valuation_confidence") or "").lower()
    vsig = str(row.get("valuation_signal") or "").lower()
    est = str(row.get("estimate_signal") or "").lower()
    est_score = _f(row.get("estimate_momentum_score"))
    rev_up = _f(row.get("analyst_eps_revisions_up_30d")) or 0.0
    rev_down = _f(row.get("analyst_eps_revisions_down_30d")) or 0.0
    analyst_age = _f(row.get("analyst_snapshot_age_days"))
    analyst_refresh = str(row.get("analyst_refresh_state") or "").lower()
    analyst_coverage = _f(row.get("analyst_coverage_pct"))
    estimate_confidence = str(row.get("estimate_confidence") or "").lower()

    revision_evidence = revision_evidence_status(row)

    internal = (
        fv is not None
        and mos is not None
        and vconf in ("medium", "high")
        and vsig not in ("uncertain", "insufficient")
    )
    revisions_positive = est == "improving" or (est_score is not None and est_score >= 60) or rev_up > rev_down
    revisions_negative = est == "deteriorating" or (est_score is not None and est_score < 40) or rev_down > rev_up
    revisions_positive_current = revisions_positive and revision_evidence == "current"
    revisions_negative_current = revisions_negative and revision_evidence in ("current", "limited")
    analyst_positive = pt is not None and pt >= 12
    valuation_method_count = _f(row.get("valuation_method_count"))
    valuation_dispersion_pct = _f(row.get("valuation_dispersion_pct"))
    if valuation_method_count is None:
        valuation_evidence = "unavailable"
    elif valuation_method_count < 2:
        valuation_evidence = "limited"
    elif valuation_dispersion_pct is None:
        valuation_evidence = "limited"
    elif valuation_dispersion_pct <= 35:
        valuation_evidence = "robust"
    else:
        valuation_evidence = "dispersed"
    trap = _f(row.get("value_trap_risk_score"))
    recovery = str(row.get("recovery_status") or "").lower()
    thesis = str(row.get("thesis_direction") or "").lower()
    durability_negative = (
        (trap is not None and trap >= 58)
        or recovery in ("failed", "bounce_only")
        or thesis == "down"
    )

    reasons = []
    if internal:
        reasons.append(f"Fair value interno {fv:+.0f}% · margem de segurança {mos:+.0f}%")
    if valuation_evidence == "robust":
        reasons.append(f"Valuation suportado por {int(valuation_method_count)} métodos com dispersão controlada")
    elif valuation_evidence in ("limited", "dispersed"):
        reasons.append("Valuation interno com breadth/consistência insuficiente para confirmação forte")
    if analyst_positive:
        reasons.append(f"Consenso analistas {pt:+.0f}%")
    if revisions_positive_current:
        reasons.append("Revisões/expectativas recentes confirmam a tese")
    elif revisions_positive:
        reasons.append("Revisões positivas, mas evidência analista não está suficientemente fresca")
    if revisions_negative_current:
        reasons.insert(0, "Revisões/expectativas recentes em deterioração")
    elif revisions_negative:
        reasons.insert(0, "Revisões negativas sem frescura suficiente para confirmação atual")
    if durability_negative:
        reasons.insert(0, "Durabilidade fundamental ainda não confirmada")

    if vsig == "overvalued" or (internal and fv <= 0) or (internal and mos <= -15):
        status = "negative"
    elif (
        internal
        and fv >= 18
        and mos >= 0
        and valuation_evidence == "robust"
        and revisions_positive_current
        and not revisions_negative_current
        and not durability_negative
    ):
        status = "strong"
    elif internal and fv >= 10 and mos >= -8 and not revisions_negative_current and not (trap is not None and trap >= 75):
        status = "moderate"
    elif internal:
        status = "weak"
    else:
        status = "unavailable"

    return {
        "status": status,
        "fair_value_upside_pct": fv,
        "margin_of_safety_pct": mos,
        "analyst_price_target_upside_pct": pt,
        "revision_evidence": revision_evidence,
        "revision_evidence_age_days": analyst_age,
        "revision_evidence_coverage_pct": analyst_coverage,
        "revision_evidence_confidence": estimate_confidence or None,
        "revision_evidence_refresh_state": analyst_refresh or None,
        "valuation_evidence": valuation_evidence,
        "valuation_method_count": valuation_method_count,
        "valuation_dispersion_pct": valuation_dispersion_pct,
        "reasons": reasons[:4],
    }


def _insufficient(reason, components=None, gates=None, timing=None):
    out = {
        "opportunity_score": None,
        "opportunity_score_raw": None,
        "opportunity_label": "Dados insuficientes",
        "opportunity_reasons": [],
        "opportunity_cautions": [reason],
        "opportunity_components": components or {},
        "opportunity_upside_support": "unavailable",
        "opportunity_upside_reasons": [],
        "opportunity_eligible": False,
        "opportunity_featured": False,
        "opportunity_featured_min_score": FEATURED_OPPORTUNITY_MIN_SCORE,
        "opportunity_suppressed_reason": reason,
        "opportunity_gates": gates or [],
        "opportunity_caps": [],
        "opportunity_sector_relative_strength_20d_pp": None,
        "opportunity_sector_relative_strength_status": "unavailable",
        "opportunity_sector_relative_strength_benchmark": None,
        "opportunity_relative_strength_20d_pp": None,
        "opportunity_relative_strength_status": "unavailable",
    }
    if timing:
        out.update({
            "opportunity_timing_score": timing.get("score"),
            "opportunity_timing_label": timing.get("label"),
            "opportunity_timing_reasons": timing.get("reasons", []),
            "opportunity_timing_cautions": timing.get("cautions", []),
            "opportunity_return_5d_pct": timing.get("return_5d_pct"),
            "opportunity_return_20d_pct": timing.get("return_20d_pct"),
            "opportunity_return_60d_pct": timing.get("return_60d_pct"),
            "opportunity_drawdown_from_high_pct": timing.get("drawdown_from_high_pct"),
            "opportunity_overextended": timing.get("overextended", False),
        })
    return out


def assess(row: dict) -> dict:
    quote_type = str(row.get("quote_type") or "").upper()
    if quote_type in ("ETF", "CRYPTO", "CRYPTOCURRENCY", "MUTUALFUND", "FUND", "PREFERRED"):
        return _insufficient("Instrumento fora do ranking de ações", gates=[
            _gate("equity", False, detail="Apenas ações entram no Best Opportunities")
        ])

    score = _f(row.get("score"))
    conf = _f(row.get("confidence_score"))
    coverage = _f(row.get("data_coverage_pct"))
    critical = _f(row.get("critical_metric_coverage_pct"))
    reliability = str(row.get("score_reliability") or "").lower()
    timing = _timing_assessment(row)
    timing_score = timing.get("score")
    upside_support = _upside_support(row)
    event_risk = _event_risk_context(row)
    relative_strength = _relative_strength_context(timing, row)
    sector_relative = _sector_relative_strength_context(timing, row)

    gates = [
        _gate("score_available", score is not None, value=score, detail="Score Vestra não pode estar suprimido"),
        _gate("coverage", coverage is not None and coverage >= 55, value=coverage, threshold=55),
        _gate("critical_coverage", critical is not None and critical >= 45, value=critical, threshold=45),
        _gate("confidence", conf is not None and conf >= 50, value=conf, threshold=50),
        _gate("reliability", reliability in ("robust", "moderate_evidence", "limited_evidence"), detail=reliability or "unspecified"),
        _gate("timing_available", timing_score is not None, value=timing_score, detail="Best Opportunities Now exige histórico de preço suficiente"),
    ]

    if any(v is not None and not 0 <= v <= 100 for v in (score, conf, coverage, critical)):
        return _insufficient("Métricas fundamentais fora da escala 0–100", gates=gates, timing=timing)
    if score is None:
        return _insufficient("Score Vestra suprimido por evidência insuficiente", gates=gates, timing=timing)
    if coverage is None or coverage < 55:
        return _insufficient("Cobertura fundamental inferior a 55%", gates=gates, timing=timing)
    if critical is None or critical < 45:
        return _insufficient("Cobertura de métricas críticas insuficiente", gates=gates, timing=timing)
    if conf is None or conf < 50:
        return _insufficient("Confiança dos dados inferior a 50%", gates=gates, timing=timing)
    if reliability not in ("robust", "moderate_evidence", "limited_evidence"):
        return _insufficient("Fiabilidade insuficiente para ranking", gates=gates, timing=timing)
    if timing_score is None:
        return _insufficient("Histórico de preço insuficiente para avaliar o momento", gates=gates, timing=timing)

    moat = _f(row.get("moat_score"))
    cap = _f(row.get("capital_allocation_intelligence_score"))
    qarp = _f(row.get("qarp_score"))
    trap = _f(row.get("value_trap_risk_score"))
    sector = _f(row.get("sector_native_score"))
    low52 = _f(row.get("low52_opportunity_score"))
    if low52 is None:
        low52 = _f(row.get("low52_score"))
    recovery = _f(row.get("recovery_score"))
    valuation = _f(row.get("valuation_score"))
    trap_inverse = (100.0 - trap) if trap is not None else None

    components = {
        "vestra_score": score,
        "moat": moat,
        "capital_allocation": cap,
        "qarp": qarp,
        "value_trap_inverse": trap_inverse,
        "sector_native": sector,
        "low52": low52,
        "recovery": recovery,
        "valuation": valuation,
        "timing": timing_score,
    }
    if any(v is not None and not 0 <= v <= 100 for v in components.values()):
        return _insufficient("Dimensões de ranking fora da escala 0–100", components, gates, timing)
    observed = [v for v in components.values() if v is not None]
    structural_observed = [v for v in (moat, cap, qarp, trap_inverse, sector) if v is not None]
    gates.extend([
        _gate("independent_signals", len(observed) >= 5, value=len(observed), threshold=5),
        _gate("structural_signals", len(structural_observed) >= 2, value=len(structural_observed), threshold=2),
    ])
    if len(observed) < 5:
        return _insufficient("Poucos sinais independentes para ranking", components, gates, timing)
    if len(structural_observed) < 2:
        return _insufficient("Faltam sinais estruturais suficientes", components, gates, timing)

    # Discovery Score answers "worth investigating now?". Confidence is an
    # evidence gate/cap, not an alpha signal: once minimum evidence is present,
    # a higher confidence value must not mechanically promote an otherwise
    # identical candidate. Risk Gate is likewise applied below as a constraint.
    # Portfolio fit is intentionally absent from this cross-sectional ranking.
    # Compose correlated proxies inside economic sleeves before combining them.
    # This prevents one thesis from receiving several independent votes merely
    # because the same underlying fundamentals appear in multiple derived scores.
    strength, strength_coverage = _fixed_weighted([
        (score, .44), (moat, .24), (cap, .18), (sector, .14),
    ])
    asymmetry, asymmetry_coverage = _fixed_weighted([
        (qarp, .54), (trap_inverse, .38), (valuation, .08),
    ])
    inflection, inflection_coverage = _fixed_weighted([
        (timing_score, .62), (recovery, .24), (low52, .14),
    ])
    sleeve_parts = [
        (strength, .36), (asymmetry, .28), (inflection, .36),
    ]
    raw, _ = _fixed_weighted(sleeve_parts)
    ranking_weight_coverage = (
        strength_coverage * .36
        + asymmetry_coverage * .28
        + inflection_coverage * .36
    )

    gate = str(row.get("risk_gate") or "unknown").lower()
    reasons = list(timing.get("reasons") or [])
    if sector_relative["status"] == "outperforming":
        reasons.append("Força relativa setorial (20 sessões): {:+.2f} pp vs {}".format(sector_relative["excess_20d_pp"], sector_relative["benchmark"]))
    if relative_strength["status"] == "outperforming":
        reasons.append(relative_strength["reason"])
    cautions = list(timing.get("cautions") or [])
    if sector_relative["status"] == "underperforming":
        cautions.append("Fraqueza relativa setorial (20 sessões): {:+.2f} pp vs {}".format(sector_relative["excess_20d_pp"], sector_relative["benchmark"]))
    if relative_strength["status"] == "underperforming":
        cautions.append(relative_strength["reason"])
    caps = []
    upside_status = upside_support["status"]
    reasons.extend(upside_support.get("reasons") or [])
    if score >= 70:
        reasons.append("Score Vestra elevado")
    if conf >= 70:
        reasons.append("Confiança dos dados robusta")
    if moat is not None and moat >= 70:
        reasons.append("Persistência económica forte")
    if cap is not None and cap >= 70:
        reasons.append("Boa disciplina de capital")
    if qarp is not None and qarp >= 70:
        reasons.append("Qualidade a preço razoável")
    if trap is not None and trap <= 35:
        reasons.append("Baixo risco de value trap")
    if sector is not None and sector >= 70:
        reasons.append("Métricas fortes no modelo setorial")
    if low52 is not None and low52 >= 65:
        reasons.append("Queda de preço com contexto favorável")
    if recovery is not None and recovery >= 65:
        reasons.append("Recuperação com confirmação")

    if trap is not None and trap >= 65:
        cautions.append("Risco elevado de value trap")
    if moat is not None and moat < 40:
        cautions.append("Baixa persistência económica")
    if cap is not None and cap < 40:
        cautions.append("Alocação de capital fraca")
    if gate in ("high", "severe"):
        cautions.append("Risk Gate elevado")
    if coverage < 65:
        cautions.append("Cobertura ainda moderada")
    if ranking_weight_coverage < .75:
        cautions.append("Cobertura dos sinais de Discovery ainda moderada")

    opp = raw
    if opp is not None:
        if upside_status == "negative":
            if opp > 49:
                caps.append({"reason": "Upside fundamental não confirmado", "cap": 49.0})
            opp = min(opp, 49.0)
        elif upside_status in ("weak", "unavailable"):
            if opp > 64:
                caps.append({"reason": "Upside fundamental insuficientemente suportado", "cap": 64.0})
            opp = min(opp, 64.0)
        elif upside_status == "moderate":
            if opp > 77:
                caps.append({"reason": "Upside apenas moderadamente confirmado", "cap": 77.0})
            opp = min(opp, 77.0)

        rotation_signal = str(row.get("opportunity_rotation_signal") or "").lower()
        rotation_confirmed = row.get("opportunity_rotation_etf_confirmed")
        rotation_theme = str(row.get("opportunity_rotation_theme") or "")
        if rotation_signal in ("strong_inflow", "inflow"):
            reasons.insert(0, f"Rotação semanal favorável{f' em {rotation_theme}' if rotation_theme else ''}")
        elif rotation_signal == "strong_outflow":
            cap = 59.0 if rotation_confirmed is True else 64.0
            if opp > cap:
                caps.append({"reason": "Rotação semanal fortemente desfavorável", "cap": cap})
            opp = min(opp, cap)
            cautions.append(f"Saída forte de capital{f' em {rotation_theme}' if rotation_theme else ''}")
        elif rotation_signal == "outflow":
            cap = 64.0 if rotation_confirmed is True else 69.0
            if opp > cap:
                caps.append({"reason": "Rotação semanal desfavorável", "cap": cap})
            opp = min(opp, cap)
            cautions.append(f"Rotação setorial a enfraquecer{f' em {rotation_theme}' if rotation_theme else ''}")

        market_regime = str(row.get("opportunity_market_regime") or "").lower()
        if market_regime == "supportive":
            reasons.insert(0, "Regime de mercado favorável")
        elif market_regime == "severe_adverse":
            if opp > 59:
                caps.append({"reason": "Regime de mercado severamente adverso", "cap": 59.0})
            opp = min(opp, 59.0)
            cautions.append("Regime de mercado severamente adverso")
        elif market_regime == "adverse":
            if opp > 69:
                caps.append({"reason": "Regime de mercado adverso", "cap": 69.0})
            opp = min(opp, 69.0)
            cautions.append("Regime de mercado adverso")

        event_status = str(event_risk.get("status") or "none")
        if event_status == "high_risk_imminent":
            if opp > 59:
                caps.append({"reason": "Catalisador de risco alto iminente", "cap": 59.0})
            opp = min(opp, 59.0)
            cautions.append("Catalisador de risco alto nos próximos 7 dias")
        elif event_status == "high_risk_near":
            if opp > 69:
                caps.append({"reason": "Catalisador de risco alto próximo", "cap": 69.0})
            opp = min(opp, 69.0)
            cautions.append("Catalisador de risco alto nos próximos 14 dias")
        elif event_status == "earnings_imminent":
            if opp > 69:
                caps.append({"reason": "Resultados iminentes", "cap": 69.0})
            opp = min(opp, 69.0)
            cautions.append("Resultados nos próximos 3 dias: risco binário elevado")
        elif event_status == "earnings_near":
            cautions.append("Resultados próximos: acompanhar risco de evento")

        if gate not in ("clear", "watch", "high", "severe"):
            if opp > 59:
                caps.append({"reason": "Risk Gate sem avaliação conclusiva", "cap": 59.0})
            opp = min(opp, 59.0)
            cautions.append("Risk Gate não disponível: prioridade limitada")
        if gate == "severe":
            if opp > 35:
                caps.append({"reason": "Risk Gate severe", "cap": 35.0})
            opp = min(opp, 35.0)
        elif gate == "high":
            if opp > 49:
                caps.append({"reason": "Risk Gate high", "cap": 49.0})
            opp = min(opp, 49.0)
        if trap is not None and trap >= 75:
            if opp > 45:
                caps.append({"reason": "Value-trap risk elevado", "cap": 45.0})
            opp = min(opp, 45.0)
        if timing.get("severely_overextended"):
            if opp > 49:
                caps.append({"reason": "Preço muito esticado", "cap": 49.0})
            opp = min(opp, 49.0)
        elif timing.get("overextended"):
            if opp > 59:
                caps.append({"reason": "Preço já esticado", "cap": 59.0})
            opp = min(opp, 59.0)
        elif timing_score < 40:
            if opp > 59:
                caps.append({"reason": "Timing fraco", "cap": 59.0})
            opp = min(opp, 59.0)
        if ranking_weight_coverage < .60:
            if opp > 54:
                caps.append({"reason": "Cobertura insuficiente dos sinais de Discovery", "cap": 54.0})
            opp = min(opp, 54.0)
        elif ranking_weight_coverage < .75:
            if opp > 64:
                caps.append({"reason": "Cobertura moderada dos sinais de Discovery", "cap": 64.0})
            opp = min(opp, 64.0)
        if coverage < 65 or conf < 60:
            if opp > 59:
                caps.append({"reason": "Evidência apenas mínima", "cap": 59.0})
            opp = min(opp, 59.0)
        elif coverage < 75 or conf < 70:
            if opp > 69:
                caps.append({"reason": "Evidência moderada", "cap": 69.0})
            opp = min(opp, 69.0)
        opp = round(_clip(opp), 1)

    if opp is None:
        label = "Dados insuficientes"
    elif opp >= 78 and coverage >= 75 and conf >= 70 and timing_score >= 65:
        label = "Prioridade alta"
    elif opp >= 66 and coverage >= 65 and conf >= 60 and timing_score >= 55:
        label = "Oportunidade forte"
    elif opp >= FEATURED_OPPORTUNITY_MIN_SCORE:
        label = "Interessante"
    elif opp >= 42:
        label = "Acompanhar"
    else:
        label = "Baixa prioridade"

    return {
        "opportunity_score": opp,
        "opportunity_score_raw": round(_clip(raw), 1) if raw is not None else None,
        "opportunity_label": label,
        "opportunity_reasons": reasons[:5],
        "opportunity_cautions": cautions[:5],
        "opportunity_components": components,
        "opportunity_upside_support": upside_status,
        "opportunity_upside_reasons": upside_support.get("reasons", []),
        "opportunity_revision_evidence": upside_support.get("revision_evidence"),
        "opportunity_revision_evidence_age_days": upside_support.get("revision_evidence_age_days"),
        "opportunity_revision_evidence_coverage_pct": upside_support.get("revision_evidence_coverage_pct"),
        "opportunity_revision_evidence_confidence": upside_support.get("revision_evidence_confidence"),
        "opportunity_revision_evidence_refresh_state": upside_support.get("revision_evidence_refresh_state"),
        "opportunity_valuation_evidence": upside_support.get("valuation_evidence"),
        "opportunity_valuation_method_count": upside_support.get("valuation_method_count"),
        "opportunity_valuation_dispersion_pct": upside_support.get("valuation_dispersion_pct"),
        "opportunity_eligible": True,
        "opportunity_featured": bool(opp is not None and opp >= FEATURED_OPPORTUNITY_MIN_SCORE and gate in ("clear", "watch")),
        "opportunity_featured_min_score": FEATURED_OPPORTUNITY_MIN_SCORE,
        "opportunity_signal_count": len(observed),
        "opportunity_structural_signal_count": len(structural_observed),
        "opportunity_ranking_weight_coverage_pct": round(ranking_weight_coverage * 100.0, 1),
        "opportunity_sleeves": {
            "strength": round(_clip(strength), 1) if strength is not None else None,
            "asymmetry": round(_clip(asymmetry), 1) if asymmetry is not None else None,
            "inflection": round(_clip(inflection), 1) if inflection is not None else None,
        },
        "opportunity_sleeve_coverage_pct": {
            "strength": round(strength_coverage * 100.0, 1),
            "asymmetry": round(asymmetry_coverage * 100.0, 1),
            "inflection": round(inflection_coverage * 100.0, 1),
        },
        "opportunity_gates": gates,
        "opportunity_caps": caps,
        "opportunity_timing_score": timing_score,
        "opportunity_timing_label": timing.get("label"),
        "opportunity_timing_reasons": timing.get("reasons", []),
        "opportunity_timing_cautions": timing.get("cautions", []),
        "opportunity_rotation_theme": row.get("opportunity_rotation_theme"),
        "opportunity_rotation_signal": row.get("opportunity_rotation_signal"),
        "opportunity_rotation_breadth_pct": _f(row.get("opportunity_rotation_breadth_pct")),
        "opportunity_rotation_return_5d_pct": _f(row.get("opportunity_rotation_return_5d_pct")),
        "opportunity_rotation_etf_confirmed": row.get("opportunity_rotation_etf_confirmed"),
        "opportunity_market_regime": row.get("opportunity_market_regime"),
        "opportunity_market_regime_source": row.get("opportunity_market_regime_source"),
        "opportunity_market_breadth_20d_pct": _f(row.get("opportunity_market_breadth_20d_pct")),
        "opportunity_market_return_5d_pct": _f(row.get("opportunity_market_return_5d_pct")),
        "opportunity_market_return_20d_pct": _f(row.get("opportunity_market_return_20d_pct")),
        "opportunity_market_regime_evidence_count": _f(row.get("opportunity_market_regime_evidence_count")),
        "opportunity_event_risk": event_risk.get("status"),
        "opportunity_event_risk_days": event_risk.get("days"),
        "opportunity_event_risk_date": event_risk.get("date"),
        "opportunity_event_risk_source": event_risk.get("source"),
        "opportunity_sector_relative_strength_20d_pp": sector_relative["excess_20d_pp"],
        "opportunity_sector_relative_strength_status": sector_relative["status"],
        "opportunity_sector_relative_strength_benchmark": sector_relative["benchmark"],
        "opportunity_relative_strength_20d_pp": relative_strength["excess_20d_pp"],
        "opportunity_relative_strength_status": relative_strength["status"],
        "opportunity_return_20d_pct": timing.get("return_20d_pct"),
        "opportunity_return_60d_pct": timing.get("return_60d_pct"),
        "opportunity_drawdown_from_high_pct": timing.get("drawdown_from_high_pct"),
        "opportunity_overextended": timing.get("overextended", False),
    }
