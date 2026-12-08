"""Frozen first-publication anticipatory base evaluation, no inferred outcomes."""
from datetime import datetime, date, timezone
from collections import Counter
import json
import math
from statistics import median
from prebreakout_forward_events import breakout_event

HORIZONS=(5,10,20,60)
POLICY="anticipatory_base_v1"

def select(archive, limit=64):
    selected={}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            snap=json.loads(path.read_text(encoding="utf-8"))
            stamp=datetime.fromisoformat(snap["generated_at"].replace("Z","+00:00"))
            if stamp.tzinfo is None:continue
            stamp=stamp.astimezone(timezone.utc)
            if snap.get("schema")!="vestra_prebreakout_v1" or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json" or snap.get("scan_slot_utc")!=stamp.hour//6:continue
            block=snap["research_observations"]
            if block.get("point_in_time_capture_not_historical_reconstruction") is not True:continue
            for row in block["rows"]:
                a=row.get("anticipatory_base") or {}
                ticker=row.get("ticker")
                if not isinstance(ticker,str) or not ticker or ticker in selected:continue
                if row.get("evaluable") is not True or a.get("policy")!=POLICY or a.get("status")!="observed" or a.get("research_only") is not True or a.get("probability") is not None or a.get("unbroken_recent_pivot") is not True:continue
                close,pivot,span=a["close"],a["pivot"],a["base_sessions"]
                if not all(type(v) in (float,int) and math.isfinite(v) for v in (close,pivot)) or not 0<close<pivot or span not in (80,100,120,150,180,220,240):continue
                if a["last_session"]!=row["last_session"] or date.fromisoformat(a["last_session"])>stamp.date():continue
                selected[ticker]={"ticker":ticker,"published_at":stamp.isoformat(),"initial":a,"classic_structural_pass":row.get("first_rejection")=="passed_structural_gates"}
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return list(selected.values())[:limit],len(selected)

def evaluate(case,bars):
    out={**case,"anchor_status":"unverified","outcomes":{}}
    if not bars:return out
    a=case["initial"]
    try:
        dates=[date.fromisoformat(b["date"]) for b in bars]
        i=dates.index(date.fromisoformat(a["last_session"]))
        span=a["base_sessions"]
        if i+1<span or any(x>=y for x,y in zip(dates,dates[1:])):return out
        base=bars[i+1-span:i+1]
        pivot=max(b["high"] for b in base[:-20])
        if abs(pivot-a["pivot"])>0.00002 or abs(bars[i]["close"]-a["close"])>0.00002 or any(b["high"]>=min(pivot,a["pivot"]) for b in base[-20:]):return out
        out["anchor_status"]="reconciled"
        snapshot={"schema":"vestra_prebreakout_v1","generated_at":case["published_at"],"signals":[{"ticker":case["ticker"],"date":a["last_session"],"signalClose":a["close"],"resistance":a["pivot"],"signalPriceBasis":"yahoo_auto_adjusted_asof_publication"}]}
        cutoff=max(dates[i],datetime.fromisoformat(case["published_at"]).date())
        future=[b for b,d in zip(bars,dates) if d>cutoff]
        for h in HORIZONS:
            event=breakout_event(snapshot,case["ticker"],bars,h)
            result={"event":event,"return_pct":None,"mae_pct":None}
            if len(future)>=h+1 and event.get("horizon_matured") is True and event.get("status") in ("confirmed","not_confirmed"):
                entry=future[0]["close"]
                window=future[1:h+1]
                result["return_pct"]=100*(window[-1]["close"]/entry-1)
                result["mae_pct"]=100*min(0,min(b["low"]/entry-1 for b in window))
            out["outcomes"][str(h)]=result
    except (ValueError,TypeError,KeyError,ZeroDivisionError,OverflowError):
        out["anchor_status"]="unverified"
        out["outcomes"]={}
    return out

def report(cases,total,prices):
    records=[evaluate(c,prices.get(c["ticker"])) for c in cases]
    horizons={}
    for h in HORIZONS:
        rows=[r["outcomes"].get(str(h),{}) for r in records]
        events=[r["event"] for r in rows if r.get("event",{}).get("horizon_matured") is True and r["event"].get("status") in ("confirmed","not_confirmed")]
        leads=[e["observed_sessions"] for e in events if e["status"]=="confirmed"]
        returns=[r["return_pct"] for r in rows if r.get("return_pct") is not None]
        risks=[r["mae_pct"] for r in rows if r.get("mae_pct") is not None]
        horizons[str(h)]={"matured":len(events),"confirmed":len(leads),"not_confirmed":len(events)-len(leads),"unknown_or_pending":len(records)-len(events),"median_sessions_to_breakout":median(leads) if leads else None,"return_count":len(returns),"median_return_pct":median(returns) if returns else None,"median_mae_pct":median(risks) if risks else None}
    return {"schema":"vestra_anticipatory_forward_v1","research_only":True,"probability_calibrated":False,"exchange_calendar_verified":False,"control_group_available":False,"sensitivity_not_measured":True,"selected_count":len(cases),"eligible_unique_first_publications":total,"anchor_status_counts":dict(Counter(r["anchor_status"] for r in records)),"horizons":horizons,"records":records}
