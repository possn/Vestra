"""Research-only breadth; ETF ratios are not exchange advance-decline data."""
import math
from datetime import date

def breadth_features(rows, asof, expected_sessions=None):
    """Input: independently sourced NYSE daily advances, declines, unchanged.
    No synthetic counts, no forward filling. Require ordered unique sessions.
    """
    out = dict.fromkeys(("ad_net_20", "ad_ratio_10", "ad_thrust_10", "ad_oscillator_19_39"))
    try:
        if date.fromisoformat(asof).isoformat()!=asof:
            return out
        data = [r for r in rows if r["date"] <= asof]
        days = [date.fromisoformat(r["date"]) for r in data]
        if not data or data[-1]["date"] != asof:
            return out
        # Exchange calendar must be independently supplied; gaps cannot be inferred.
        if expected_sessions is None:
            return out
        expected = [d for d in expected_sessions if data[0]["date"]<=d<=asof]
        if expected != [r["date"] for r in data]:
            return out
    except (ValueError, TypeError, KeyError, AttributeError):
        return out
    if any(a >= b or (b-a).days > 7 for a,b in zip(days,days[1:])):
        return out
    ratios = []
    nets = []
    for r in data:
        a,d,u = (r.get(k) for k in ("advances","declines","unchanged"))
        if any(type(v) is not int or v < 0 for v in (a,d,u)) or a+d == 0:
            return out
        ratios.append(a/(a+d))
        nets.append((a-d)/(a+d))
    def ema(xs,n):
        if len(xs)<n:
            return []
        result = [sum(xs[:n])/n]
        for x in xs[n:]:
            result.append(result[-1]+2/(n+1)*(x-result[-1]))
        return result
    if len(nets)>=20:
        out["ad_net_20"] = sum(nets[-20:])/20
    if len(ratios)>=10:
        out["ad_ratio_10"] = sum(ratios[-10:])/10
    e = ema(ratios,10)
    if len(e)>=11:
        out["ad_thrust_10"] = bool(min(e[-11:-1])<.40 and e[-2]<=.615 and e[-1]>.615)
    fast,slow = ema(nets,19),ema(nets,39)
    if slow:
        out["ad_oscillator_19_39"] = 1000*(fast[-1]-slow[-1])
    return out

def relative_performance(asset, benchmark, asof, window):
    """Exact matching sessions, positive adjusted closes; no future bars."""
    if type(window) is not int or window<1:
        return None
    try:
        a = [r for r in asset if r["date"]<=asof][-window-1:]
        b = [r for r in benchmark if r["date"]<=asof][-window-1:]
    except (TypeError, KeyError, AttributeError):
        return None
    if len(a)!=window+1 or len(b)!=window+1:
        return None
    days = [r["date"] for r in a]
    if days!=[r["date"] for r in b] or days[-1]!=asof or any(x>=y for x,y in zip(days,days[1:])):
        return None
    if any(type(r.get("close")) not in (int,float) or not math.isfinite(r["close"]) or r["close"]<=0 for r in a+b):
        return None
    return 100*((a[-1]["close"]/a[0]["close"])/(b[-1]["close"]/b[0]["close"])-1)
