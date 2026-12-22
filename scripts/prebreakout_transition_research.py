"""Research-only, separate SMA150 transition cohort with frozen anchor lineage.

No extra price requests and no user-facing ranking, probability or fit. The
first structural trigger at capture is not a forecast of the trigger itself.
"""
from datetime import datetime,date,timedelta
from hashlib import sha256
from statistics import median
import json
import math

POLICY="heartbeat_sma150_transition_research_v1"
HORIZONS=(5,10,20,60)
DIAGNOSTIC_FIELDS=("ticker","reason","last_session","ma150_distance_pct",
    "ma150_distance_10_sessions_ago_pct","prior_touch_count","prior_above_count",
    "ma50_turn_age_sessions","ma50_rising")

def diagnostic(ticker,reason,audit):
    shadow=audit.get("shadow",{})
    return [ticker,reason]+[shadow.get(k) for k in DIAGNOSTIC_FIELDS[2:]]

def prefix_digest(bars):
    rows=[]
    for b in bars:
        day=date.fromisoformat(b["date"])
        if any(type(b[k]) not in (int,float) for k in ("close","high","low","volume")):
            raise ValueError("non-numeric prefix")
        c,h,l,v=(float(b[k]) for k in ("close","high","low","volume"))
        if not (all(math.isfinite(x) for x in (c,h,l,v)) and 0<l<=c<=h and v>0):
            raise ValueError("invalid prefix")
        rows.append([day.isoformat(),c,h,l,v])
    if not rows or any(a[0]>=b[0] for a,b in zip(rows,rows[1:])):
        raise ValueError("unordered prefix")
    return sha256(json.dumps(rows,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def demand_shadow(bars):
    if len(bars)<41:return None
    sample=bars[-41:]
    pairs=[(b["close"]-p["close"],b["volume"]) for p,b in zip(sample,sample[1:])]
    if not all(math.isfinite(v) and v>0 for _,v in pairs):return None
    old,new=pairs[:30],pairs[30:]
    up_old=[v for d,v in old if d>0];up_new=[v for d,v in new if d>0]
    if len(up_old)<6 or len(up_new)<3:return None
    total=median(v for _,v in new)/median(v for _,v in old)
    up=median(up_new)/median(up_old)
    share=sum(up_new)/sum(v for _,v in new)
    return {"price_progress":sample[-1]["close"]>sample[-11]["close"],
        "expanding_volume":total>=1.05 and up>=1.05 and share>.5,
        "total_ratio":total,"up_ratio":up,"up_share":share}

def capture_case(case,bars,*,ticker,group,usd,stamp,identity,index_digest):
    if (not case or group not in ("small_caps","mid_large_caps") or
            type(usd) not in (int,float) or not math.isfinite(usd) or
            usd<(1_000_000 if group=="small_caps" else 5_000_000)):
        return None
    try:
        proof=case["pre_pivot_demand"];shadow=demand_shadow(bars)
        if not shadow or not shadow["price_progress"]:return None
        desired="first_closed_price_resistance_break" if case["same_close_price_resistance_break"] else "watch_before_breakout"
        treatment=proof["stage"]==desired and shadow["expanding_volume"]
        control=(proof["stage"]=="recovery_only" and proof.get("reason")=="demand_not_expanding"
                 and not shadow["expanding_volume"])
        if (not (treatment or control) or proof["last_session"]!=case["last_session"]
                or bars[-1]["date"]!=case["last_session"] or proof.get("verified_recent_range_break_count")!=0
                or proof.get("probability") is not None or case.get("probability") is not None
                or case.get("policy")!="heartbeat_sma150_transition_v1"
                or proof.get("policy")!="heartbeat_pre_pivot_demand_v2"
                or case.get("stage") not in ("first_close_above_sma150","watch_before_sma150_cross")
                or (case.get("same_close_price_resistance_break") and case["stage"]!="first_close_above_sma150")):
            return None
        n=max(220,case["base_reference_sessions"]+60)
        if len(bars)<n:return None
        return {**case,"ticker":ticker,"cap_group":group,"role":"treatment" if treatment else "control",
            "verified_at":stamp,"usd_turnover20":usd,"prefix_sessions":n,
            "prefix_sha256":prefix_digest(bars[-n:]),"demand_shadow":shadow,
            "preceding_demand_shadow":demand_shadow(bars[:-1]),"benchmark_identity":identity,
            "source_index_sha256":index_digest}
    except (ValueError,TypeError,KeyError,OverflowError,ZeroDivisionError):return None

def stratum(row):
    return "same_close_structural_trigger" if row["same_close_price_resistance_break"] else row["stage"]

def select_pairs(archive):
    if __package__:
        from .prebreakout_joint_outcome_forward import _spy_identity_verified
    else:
        from prebreakout_joint_outcome_forward import _spy_identity_verified
    pairs=[];used=set()
    counts={"slots_instrumented":0,"structural_cases":0,"certified_capture_cases":0,"slots_not_instrumented":0}
    for path in sorted(archive.glob("*/slots/*-slot*.json")):
        try:
            d=json.loads(path.read_text());stamp=datetime.fromisoformat(d["generated_at"])
            if stamp.tzinfo is None or stamp.utcoffset()!=timedelta(0) or path.name!=f"{stamp.date()}-slot{stamp.hour//6}.json":continue
            block=d.get("heartbeat_sma150_transition_research")
            if not isinstance(block,dict):
                counts["slots_not_instrumented"]+=1
                continue
            if (block.get("policy")!=POLICY or block.get("captured_at")!=d["generated_at"] or
                    block.get("probability_calibrated") is not False or not isinstance(block.get("rows"),list)):
                continue
            counts["slots_instrumented"]+=1
            cases={};duplicates=set()
            for row in block["rows"]:
                t=row["ticker"]
                if t in cases:duplicates.add(t)
                cases[t]=row
            def certified(row):
                return (row.get("role") in ("treatment","control") and row["verified_at"]==d["generated_at"]
                    and row["source_index_sha256"]==d["universe_provenance_audit"]["source_index_sha256"]
                    and _spy_identity_verified(row.get("benchmark_identity"),row["ticker"],row["source_index_sha256"],
                        observed_at=stamp,require_listing_class=True))
            counts["structural_cases"]+=len(cases)
            counts["certified_capture_cases"]+=sum(certified(c) for t,c in cases.items() if t not in duplicates)
            for t,row in sorted(cases.items()):
                if not certified(row) or t in used or t in duplicates or row["role"]!="treatment":continue
                peers=[b for k,b in cases.items() if k not in used and k not in duplicates and k!=t
                    and b["role"]=="control" and certified(b) and b["last_session"]==row["last_session"]
                    and b["cap_group"]==row["cap_group"] and stratum(b)==stratum(row)
                    and b["benchmark_identity"]["provider_chart_listing_exchange"]==row["benchmark_identity"]["provider_chart_listing_exchange"]
                    and abs(b["ma150_distance_pct"]-row["ma150_distance_pct"])<=2
                    and abs(b["distance_pct"]-row["distance_pct"])<=2
                    and abs(b["base_width_pct"]-row["base_width_pct"])<=15]
                if peers:
                    peer=min(peers,key=lambda b:(abs(b["ma150_distance_pct"]-row["ma150_distance_pct"]),
                        abs(b["distance_pct"]-row["distance_pct"]),abs(b["base_width_pct"]-row["base_width_pct"]),b["ticker"]))
                    pairs.append((row,peer));used.update((t,peer["ticker"]))
        except (ValueError,TypeError,KeyError,OverflowError,OSError):continue
    return pairs,counts

def outcomes(row,bars,today):
    """Exact frozen-anchor observational labels, not endpoint issuer certification."""
    if not bars:return {}
    if __package__:
        from .nyse_arca_core_calendar import core_sessions,core_close
    else:
        from nyse_arca_core_calendar import core_sessions,core_close
    try:
        if row["benchmark_identity"]["provider_chart_listing_exchange"] not in ("NYQ","PCX"):return {}
        dates=[date.fromisoformat(b["date"]) for b in bars]
        if any(a>=b for a,b in zip(dates,dates[1:])):return {}
        anchor=date.fromisoformat(row["last_session"]);i=dates.index(anchor);n=row["prefix_sessions"]
        if i+1<n or prefix_digest(bars[i+1-n:i+1])!=row["prefix_sha256"]:return {}
        stamp=datetime.fromisoformat(row["verified_at"])
        if not core_close(anchor) or core_close(anchor)>stamp:return {}
        expected=list(core_sessions(anchor+timedelta(days=1),today))
        if expected and core_close(expected[0])<=stamp:return {}
        future=bars[i+1:];fd=dates[i+1:]
        if fd!=expected[:len(fd)]:return {}
        pivot=row["resistance"];out={}
        if type(pivot) not in (int,float) or not math.isfinite(pivot) or pivot<=0:return {}
        for h in HORIZONS:
            if len(expected)<h or len(future)<h:continue
            prefix_digest(future[:h]);result={}
            if stratum(row)=="same_close_structural_trigger":
                result["continuation_held_pivot"]=all(b["close"]>pivot for b in future[:h])
            else:
                result["future_volume_confirmed_break"]=False
                if row["stage"]=="watch_before_sma150_cross":result["future_sma150_transition"]=False
                for j in range(i+1,i+1+h):
                    c=bars[j]["close"];hi=bars[j]["high"];lo=bars[j]["low"]
                    base=median(b["volume"] for b in bars[j-20:j])
                    if hi>lo and c>pivot*1.005 and (c-lo)/(hi-lo)>=.75 and bars[j]["volume"]>=1.5*base:
                        result["future_volume_confirmed_break"]=True
                    if "future_sma150_transition" in result:
                        def sma(k,o):return sum(b["close"] for b in bars[j+1-o-k:j+1-o])/k
                        m=sma(150,0)
                        tr=[max(bars[k]["high"]-bars[k]["low"],abs(bars[k]["high"]-bars[k-1]["close"]),
                            abs(bars[k]["low"]-bars[k-1]["close"])) for k in range(j-13,j+1)]
                        atr=round(100*sum(tr)/14/c,3)
                        if (c>m and 100*(c/m-1)<=min(2,atr) and all(bars[j-o]["close"]<sma(150,o) for o in range(1,20))
                                and sma(50,0)>sma(50,5) and any(sma(50,o)>sma(50,o+5) and sma(50,o+5)<=sma(50,o+10) for o in range(5))):
                            result["future_sma150_transition"]=True
            out[str(h)]=result
        return out
    except (ValueError,TypeError,KeyError,OverflowError,ZeroDivisionError):return {}

def existing_series(*sources):
    """Reuse only when existing overlapping OHLCV rows agree exactly."""
    result={};conflicts=set()
    for source in sources:
        for ticker,bars in source.items():
            if ticker in conflicts or not isinstance(bars,list) or not bars:continue
            previous=result.get(ticker)
            if previous:
                a={b["date"]:b for b in previous};b={r["date"]:r for r in bars}
                keys=a.keys()&b.keys()
                if not keys or any(any(a[d].get(k)!=b[d].get(k) for k in ("close","high","low","volume")) for d in keys):
                    conflicts.add(ticker);result.pop(ticker,None);continue
                if len(previous)>=len(bars):continue
            result[ticker]=bars
    return result

def report(archive,series,today,*,calendar_verified):
    pairs,counts=select_pairs(archive);groups={}
    for s in ("watch_before_sma150_cross","first_close_above_sma150","same_close_structural_trigger"):
        group=[(a,b) for a,b in pairs if stratum(a)==s]
        records=[(outcomes(a,series.get(a["ticker"]),today),outcomes(b,series.get(b["ticker"]),today))
                 for a,b in group] if calendar_verified else []
        horizons={}
        for h in HORIZONS:
            observed=[(a[str(h)],b[str(h)]) for a,b in records if str(h) in a and str(h) in b]
            keys=("continuation_held_pivot",) if s=="same_close_structural_trigger" else (
                ("future_sma150_transition","future_volume_confirmed_break") if s=="watch_before_sma150_cross" else ("future_volume_confirmed_break",))
            horizons[str(h)]={"paired_exact_anchor_observational":len(observed),
                "certified_endpoint_pairs":0,"pending_or_unverified":len(group)-len(observed),
                "observational_counts":{k:{"treatment":sum(a[k] for a,b in observed),"control":sum(b[k] for a,b in observed)} for k in keys}}
        groups[s]={"pairs":len(group),"horizons":horizons}
    return {"policy":POLICY,"research_only":True,"probability_calibrated":False,
        "reuse_existing_histories_only":True,"endpoint_listing_continuity_verified":False,
        "future_sma150_transition_is_sma_only_not_full_heartbeat":True,**counts,
        "recorded_pairs":len(pairs),"groups":groups}
