"""Early recovery setup ranking, not a calibrated breakout probability."""
import math

def heartbeat_turns(base, threshold):
    direction=0; extreme=base[0]["close"]; turns=0
    for b in base[1:]:
        x=b["close"]
        if direction>=0:
            extreme=max(extreme,x)
            if x<=extreme*(1-threshold):
                turns+=1; direction=-1; extreme=x
        else:
            extreme=min(extreme,x)
            if x>=extreme*(1+threshold):
                turns+=1; direction=1; extreme=x
    return turns

def recovery_setup(bars, technical, relative, small=False, audit=None):
    def reject(reason):
        if audit is not None: audit['first_rejection']=reason
        return None
    if len(bars)<220:
        return reject('insufficient_history')
    c=[b["close"] for b in bars]
    def ma(i): return sum(c[i-149:i+1])/150
    n=len(c)-1
    m=ma(n); prior=ma(n-10); older=ma(n-30)
    slope=100*(m/prior-1); old_slope=100*(prior/older-1)/2
    crosses=[i for i in range(n-30,n+1) if c[i]>ma(i) and c[i-1]<=ma(i-1)]
    if c[-1]<=m:
        return reject('price_below_ma150')
    if slope<=0:
        return reject('ma150_not_rising')
    if not crosses:
        return reject('no_recent_ma150_cross')
    # Evaluate every eligible base, not merely the longest preliminary match.
    candidates=[]
    window_failures={}
    def window_reject(reason):
        window_failures[reason]=window_failures.get(reason,0)+1
    if audit is not None: audit['window_rejections']=window_failures
    for span in (240,220,200,180,150,120,100,80):
        if len(bars)<span+60:
            window_reject('insufficient_window_history')
            continue
        candidate=bars[-span-20:-20]
        high=max(b["high"] for b in candidate)
        low=min(b["low"] for b in candidate)
        if high<=low or high/low-1>(1 if small else .65):
            window_reject('base_width')
            continue
        if any(b["high"]>=high for b in bars[-20:]):
            window_reject('resistance_already_touched')
            continue
        distance=100*(high/c[-1]-1)
        peak=max(b["high"] for b in bars[:-span-20])
        if not 0<distance<=(25 if small else 18):
            window_reject('distance_to_resistance')
            continue
        if 100*(1-low/peak)<15:
            window_reject('prior_decline')
            continue
        if heartbeat_turns(candidate, .07 if small else .045) < 3:
            window_reject('heartbeat_turns')
            continue
        candidates.append(candidate)
    if not candidates:
        return reject('heartbeat_turns' if window_failures.get('heartbeat_turns') else 'no_eligible_base_window')
    # Rank only fully eligible windows; preserve longest-window preference
    # until comparative prospective evidence supports a different policy.
    base=candidates[0]
    pivot=max(b["high"] for b in base)
    floor=min(b["low"] for b in base)
    if pivot<=floor or any(b["high"]>=pivot for b in bars[-20:]):
        return reject('resistance_invalid_or_touched')
    distance=100*(pivot/c[-1]-1)
    if not 0<distance<=(25 if small else 18):
        return reject('distance_to_resistance')
    peak=max(b["high"] for b in bars[:-len(base)-20])
    drawdown=100*(1-floor/peak)
    if drawdown<15:
        return reject('prior_decline')
    width=100*(pivot/floor-1)
    if width>(100 if small else 65):
        return reject('base_width')
    turns=heartbeat_turns(base, .07 if small else .045)
    def clip(x): return max(0,min(1,x))
    parts={"heartbeat":(20,clip(turns/5)),
           "ma150_recovery":(25,.5*clip(slope/.8)+.5*clip((slope-old_slope)/1.2)),
           "resistance_proximity":(15,clip(1-distance/(25 if small else 18))),
           "prior_decline":(10,clip(drawdown/40))}
    for name,key,weight,fn in [
        ("compression","atr14_to_prior46",10,lambda x:clip((1.2-x)/.6)),
        ("volume_drying","volume9_to_prior40",5,lambda x:clip((1.3-x)/.7)),
        ("accumulation","chaikin_money_flow20",10,lambda x:clip((x+.1)/.35))]:
        v=technical.get(key)
        if type(v) in (int,float) and math.isfinite(v): parts[name]=(weight,fn(v))
    v=relative.get("return20_relative_pct")
    if type(v) in (int,float) and math.isfinite(v): parts["relative_strength"]=(5,clip((v+5)/15))
    coverage=sum(w for w,_ in parts.values())
    if coverage<85: return reject('evidence_coverage')
    if audit is not None: audit['first_rejection']=None
    return {"setup_score":round(sum(w*v for w,v in parts.values())/coverage*100,1),
            "evidence_weight_pct":coverage,"probability":None,"score_kind":"heuristic_not_calibrated",
            "components":{k:round(v*100,1) for k,(w,v) in parts.items()},
            "resistance":pivot,"distance_pct":round(distance,2),"ma150":round(m,6),
            "ma150_slope10_pct":round(slope,3),"ma150_previous_slope10_equivalent_pct":round(old_slope,3),
            "sessions_since_cross":n-crosses[-1],"base_reference_sessions":len(base),
            "heartbeat_turns":turns,"prior_drawdown_pct":round(drawdown,2),
            "base_width_pct":round(width,2),"last_session":str(bars[-1]["date"]),
            "close":c[-1],"breakout_already_observed":False}
