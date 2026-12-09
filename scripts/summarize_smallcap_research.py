"""Compact evidence report derived from the exact published Small Caps snapshot."""
import hashlib
import json
import sys
from pathlib import Path
from statistics import median

def summarize(report):
    audit=report.get("accumulation_audit")
    episodes=report.get("accumulation_episodes")
    outcomes={}
    if isinstance(audit,dict) and isinstance(episodes,list):
        for horizon in ("5","10","20","60"):
            rows=[e.get("outcomes",{}).get(horizon) for e in episodes]
            rows=[r for r in rows if isinstance(r,dict)]
            values=[r["excess_return_pct_points"] for r in rows
                    if type(r.get("excess_return_pct_points")) in (int,float)]
            outcomes[horizon]={"observed":len(values),
                "median_excess_return_pct_points":median(values) if values else None,
                "positive_excess_count":sum(v>0 for v in values)}
    return {"schema":"vestra_smallcap_research_summary_v1",
            "generated_at":report.get("generated_at"),
            "universe":report.get("universe_100m_2b_count"),
            "fresh_attempts":report.get("provider_tickers_attempted"),
            "fresh_attempt_status_counts":report.get("provider_attempt_status_counts"),
            "quote_unit_allocation_audit":report.get("quote_unit_allocation_audit"),
            "rolling_evaluable":report.get("evaluable_ohlcv"),
            "rolling_coverage_pct":report.get("universe_coverage_pct"),
            "verified_prebreakout_setups":report.get("validated_prebreakout_setups"),
            "technical_first_rejection_counts":report.get("technical_first_rejection_counts"),
            "accumulation_audit":audit,
            "accumulation_forward_descriptive":outcomes or None,
            "no_predictive_validation":True,
            "no_control_group_or_executable_entry":True}

def main():
    source,dest=map(Path,sys.argv[1:])
    raw=source.read_bytes()
    result=summarize(json.loads(raw))
    result["source_sha256"]=hashlib.sha256(raw).hexdigest()
    dest.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
