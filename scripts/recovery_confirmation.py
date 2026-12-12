from __future__ import annotations

import math
from datetime import date, datetime, timezone

if __package__:
    from .analyst_revision_evidence import revision_evidence_status
else:
    from analyst_revision_evidence import revision_evidence_status

def _n(v):
    try:
        if v is None or isinstance(v, bool) or (type(v).__module__.startswith('numpy') and type(v).__name__ in ('bool', 'bool_')) or v == '': return None
        x=float(v); return x if math.isfinite(x) else None
    except Exception: return None

def _closes(row, audit=None):
    """Preserve session spacing: one invalid bar invalidates returns.

    Silently dropping a malformed close changes the nominal 20/60-session
    windows and can fabricate a recovery inflection.
    """
    history = row.get('price_history_1y') or []
    if not isinstance(history, list):
        return []
    out = []
    dated = []
    for item in history:
        if isinstance(item, dict):
            raw_date = item.get('date') or item.get('timestamp')
            if raw_date is not None:
                try:
                    dated.append(date.fromisoformat(str(raw_date)[:10]))
                except (TypeError, ValueError):
                    return []
        value = item.get('close') if isinstance(item, dict) else item
        close = _n(value)
        if close is None or close <= 0:
            return []
        out.append(close)
    # Do not treat carried-forward provider bars as a current recovery.
    # Historical numeric-only fixtures remain supported, but partial dating,
    # duplicated sessions, future dates and expired last observations fail closed.
    if dated:
        if len(dated) != len(out) or any(b <= a for a, b in zip(dated, dated[1:])):
            return []
        age = (datetime.now(timezone.utc).date() - dated[-1]).days
        if not 0 <= age <= 7:
            return []
    if audit is not None:
        audit['dated_sessions']=dated
    return out

def _ret(c,d):
    return ((c[-1]/c[-d-1]-1)*100) if len(c)>d and c[-d-1]>0 else None

def assess(row):
    if str(row.get('quote_type') or '').upper() in ('ETF','CRYPTO','CRYPTOCURRENCY','FUND','MUTUALFUND'): return {}
    trace={};c=_closes(row,trace)
    dates=trace.get('dated_sessions',[])
    weekly=(45<=len(c)<=54 and len(dates)==len(c)
            and (dates[-1]-dates[0]).days>=300
            and all(4<=(b-a).days<=11 for a,b in zip(dates,dates[1:])))
    # A long dated series is not necessarily daily: reject sparse recent windows.
    daily = len(c)>=61 and (not dates or (
        (dates[-1]-dates[-61]).days <= 100
        and (dates[-1]-dates[-21]).days <= 35
        and all(1 <= (b-a).days <= 7 for a,b in zip(dates[-61:],dates[-60:]))))
    if daily:
        basis='daily_sessions_20_60'
        r20=_ret(c,20);r60=_ret(c,60)
    elif weekly:
        basis='dated_weekly_closes_4_12_weeks'
        r20=_ret(c,4);r60=_ret(c,12)
    else:
        return {'recovery_status':'insufficient','recovery_label':'Dados insuficientes','recovery_score':None}
    est=str(row.get('estimate_signal') or '').lower(); driver=str(row.get('drawdown_driver_trend') or 'stable').lower()
    revenue_accel=_n(row.get('revenue_yoy_acceleration_pp'))
    margin=_n(row.get('net_margin_yoy_change_pp'))
    thesis=str(row.get('thesis_direction') or '').lower(); gate=str(row.get('risk_gate') or 'unknown').lower()
    if gate not in ('clear', 'watch', 'high', 'severe'):
        return {'recovery_status':'insufficient','recovery_label':'Risk Gate por validar','recovery_score':None}
    price=50+(max(-25,min(25,(r20 or 0)*2)))+(max(-15,min(15,(r60 or 0)*0.8)))
    fund=50; reasons=[]
    supported_revision = est=='improving' and revision_evidence_status(row)=='current'
    if supported_revision:
        fund+=16; reasons.append('revisões positivas verificadas')
    elif est=='improving':
        reasons.append('revisões positivas sem evidência suficiente')
    elif est=='deteriorating':
        fund-=18; reasons.append('expectativas a piorar')
    revenue_improving = revenue_accel is not None and revenue_accel>=5
    margin_improving = margin is not None and margin>=1
    if revenue_improving:
        fund+=12; reasons.append('receitas em aceleração')
    elif revenue_accel is not None and revenue_accel<=-8:
        fund-=12
    if margin_improving:
        fund+=10; reasons.append('margem líquida em melhoria')
    elif margin is not None and margin<=-3:
        fund-=10
    if thesis=='up': fund+=8
    elif thesis=='down': fund-=8
    if driver=='improving': fund+=12; reasons.append('causa da queda a melhorar')
    elif driver=='deteriorating': fund-=15; reasons.append('causa da queda a piorar')
    # Relative share-price performance belongs to price context, not to the
    # fundamental leg. Thesis/driver summaries may be informative but cannot
    # substitute for measured operating improvement or supported revisions.
    fundamental_support=supported_revision or revenue_improving or margin_improving
    price=max(0,min(100,price)); fund=max(0,min(100,fund)); score=max(0,min(100,price*.48+fund*.52))
    if gate in ('high','severe') or row.get('low52_status')=='structural_risk': status='failed'; score=min(score,34)
    elif fundamental_support and score>=76 and (r20 or 0)>3 and driver!='deteriorating' and est!='deteriorating': status='confirmed'
    elif fundamental_support and score>=64 and (r20 or 0)>0: status='recovering'
    elif not fundamental_support and (r20 or 0)>3:
        status='bounce_only'
        reasons.insert(0,'subida do preço sem melhoria fundamental verificada')
    elif score>=52: status='stabilizing'
    elif (r20 or 0)>3 and fund<45: status='bounce_only'
    else: status='unconfirmed'
    labels={'confirmed':'Recuperação confirmada','recovering':'Recuperação em curso','stabilizing':'Estabilização','bounce_only':'Ressalto sem confirmação','unconfirmed':'Sem confirmação','failed':'Falha de recuperação'}
    return {'recovery_status':status,'recovery_label':labels[status],'recovery_score':round(score,1),'recovery_price_score':round(price,1),'recovery_fundamental_score':round(fund,1),'recovery_price_basis':basis,'recovery_observed_last_session':dates[-1].isoformat() if dates else None,'recovery_return_20d_pct':round(r20,2) if basis=='daily_sessions_20_60' else None,'recovery_return_60d_pct':round(r60,2) if basis=='daily_sessions_20_60' else None,'recovery_return_4w_pct':round(r20,2) if weekly else None,'recovery_return_12w_pct':round(r60,2) if weekly else None,'recovery_reasons':reasons[:5]}

def assess_universe(rows):
    for row in rows: row.update(assess(row))
    return rows
