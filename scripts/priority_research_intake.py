"""One-way, bounded US research → canonical enrichment request (not a signal)."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import argparse,hashlib,json,math,os,re,subprocess,tempfile
POLICY="verified_priority_research_intake_v1"
SOURCE_POLICY="expanded_source_discovery_preview_v1"
SOURCE_WORKFLOW=".github/workflows/expanded-discovery-preview.yml"
US_SOURCE="us_listed_common_stock_discovery_v1"
NASDAQ={"NMS","NGM","NCM"}
MAX_REQUESTS=8
def timestamp(v):
    dt=datetime.fromisoformat(v)
    if dt.tzinfo is None:raise ValueError("naive capture")
    return dt
def latest_session(now):
    from nyse_arca_core_calendar import core_sessions,last_completed_core_end,FIRST
    end=last_completed_core_end(now)
    sessions=core_sessions(max(FIRST,end-timedelta(days=10)),end)
    if not sessions:raise ValueError("unknown completed US session")
    return sessions[-1].isoformat()
def source_row_valid(r,official):
    q=r.get("source_quote") or {};t=r.get("ticker")
    oq=official.get("source_quote") or {}
    return (isinstance(t,str) and r.get("discovery_only") is True and r.get("score") is None
            and r.get("discovery_source_policy")==US_SOURCE and r.get("research_intake") in ("outside_canonical","canonical_cap_gap")
            and r.get("currency")=="USD" and r.get("quote_type")=="EQUITY" and q==oq
            and q.get("ticker")==t==official.get("ticker") and q.get("exchange")==official.get("exchange")
            and q.get("currency")=="USD" and q.get("quote_type")=="EQUITY" and q.get("exchange") in NASDAQ|{"NYQ","ASE"}
            and isinstance(r.get("name"),str) and r.get("name")==q.get("name")
            and type(r.get("market_cap")) in (float,int) and math.isfinite(r["market_cap"]) and r["market_cap"]>=300e6)
def candidate_valid(row,src,observation,stamp,last,kind,now):
    from prebreakout_structural_cycle import local_base_watch_valid,verified_initial_context
    from refresh_prebreakout_scanner import geometry_first_watch_kind
    t=src["ticker"];venue=src["source_quote"]["exchange"]
    if (row.get("ticker")!=t or row.get("verified_at")!=stamp or row.get("last_session")!=last
        or observation.get("daily_chart_evaluable") is not True or observation.get("daily_chart_last_session")!=last
        or row.get("canonical_identity")!={k:src.get(k) for k in ("ticker","name","currency","quote_type")}):return False
    if kind=="local":
        return (local_base_watch_valid(row) and row.get("session_integrity")=="known_us_sessions_complete" and row["provider_quote"]["exchangeName"]==venue
                and timestamp(stamp)<=timestamp(row["source_read_at"])<=now and timestamp(row["source_read_at"]).date()==timestamp(stamp).date())
    ctx=row.get("structural_cycle_context") or {};floor=1e6 if row.get("cap_group_index_units")=="small_caps" else 5e6
    usd=row.get("usd_turnover20")
    return (geometry_first_watch_kind(row) is not None and row.get("watch_kind")==geometry_first_watch_kind(row)
        and verified_initial_context(row) and ctx.get("provider_exchange")==venue
        and ctx.get("provider_currency")=="USD" and row.get("quote_identity_verified") is True
        and row.get("liquidity_floor_met") is True and type(usd) in (float,int) and math.isfinite(usd) and usd>=floor)
def review_artifacts(root,head,now):
    from prebreakout_priority_universe import partition_roster
    root=Path(root);source=root/"expanded-discovery-source"
    raw=(source/"research-index.json").read_bytes();sha=hashlib.sha256(raw).hexdigest();d=json.loads(raw)
    if (d.get("schema")!=SOURCE_POLICY or d.get("research_only") is not True or d.get("no_eligibility_effect") is not True
        or not 0<= (now-timestamp(d["generated_at"])).total_seconds()<=43200):raise ValueError("stale or invalid source")
    rows=d["stocks"];index={r["ticker"]:r for r in rows}
    if len(index)!=len(rows):raise ValueError("duplicate source")
    focus=d["priority_research"]
    if focus.get("policy")!="sp500_nasdaq_priority_research_v1":raise ValueError("invalid priority proof")
    priority=set(focus["priority_research_tickers"])
    parts=partition_roster(set(index),priority)
    official_sources=json.loads((source/"source-proof.json").read_text())
    matches=[s for s in official_sources if s.get("policy")==US_SOURCE]
    if len(matches)!=1:raise ValueError("missing US source")
    official={r["ticker"]:r for r in matches[0]["rows"]}
    if len(official)!=len(matches[0]["rows"]):raise ValueError("duplicate US proof")
    last=latest_session(now);qualified={};seen=set()
    for i,plan in enumerate(parts):
        folder=root/f"expanded-discovery-chart-{i}"
        summary=json.loads((folder/"summary.json").read_text());scan=json.loads((folder/"scan.json").read_text())
        stamp=scan["generated_at"];observations=scan["research_observations"]["rows"];obs={r["ticker"]:r for r in observations}
        selected=summary["selected_tickers"]
        if (summary.get("policy")!=SOURCE_POLICY or summary.get("research_only") is not True or summary.get("no_eligibility_effect") is not True
            or summary.get("probability_calibrated") is not False or summary.get("source_commit")!=head or summary.get("source_sha256")!=sha
            or summary.get("partition")!=i or summary.get("partition_count")!=len(parts) or summary.get("research_priority_lane")!=plan["lane"]
            or selected!=plan["tickers"] or set(selected)&seen or len(obs)!=len(observations) or set(obs)!=set(selected)
            or scan["attempted"]!=len(selected) or summary["attempted"]!=len(selected)
            or scan.get("universe_provenance_audit",{}).get("source_index_sha256")!=sha
            or not timestamp(d["generated_at"])<=timestamp(stamp)<=now):raise ValueError("incomplete or conflicting partitions")
        seen.update(selected)
        for key,kind in (("heartbeat_local_base_watch","local"),("heartbeat_geometry_first_watch","geometry")):
            block=summary[key]
            required_policy="heartbeat_local_base_preparation_v1" if kind=="local" else "heartbeat_geometry_first_watch_v1"
            if (block!=scan[key] or block.get("captured_at")!=stamp or block.get("policy")!=required_policy
                or block.get("scope")!="observed_recent_same_day_research_only" or block.get("probability_calibrated") is not False
                or (kind=="local" and (block.get("research_only") is not True or block.get("no_eligibility_effect") is not True))
                or (kind=="geometry" and (block.get("structural_cycle_policy")!="heartbeat_prior_cycle_v2"
                    or block.get("fresh_verified_count")!=len(block["rows"])))):
                raise ValueError("conflicting watch proof")
            for r in block["rows"]:
                t=r.get("ticker")
                if t not in obs:raise ValueError("watch outside partition")
                if t not in priority or not source_row_valid(index[t],official.get(t,{})):continue
                if candidate_valid(r,index[t],obs[t],stamp,last,kind,now):
                    qualified[t]={"ticker":t,"kind":kind,"last_session":last,"source_verified_at":stamp}
    if seen!=set(index):raise ValueError("incomplete union")
    # Deterministic bounded request order; no ranked probability, no publication.
    requests=sorted(qualified.values(),key=lambda r:(r["kind"]!="local",r["ticker"]))[:MAX_REQUESTS]
    return {"policy":POLICY,"status":"observed","source_commit":head,"source_sha256":sha,"generated_at":now.isoformat(),
            "last_session":last,"priority_covered":len(priority),"universe":len(index),"qualified_count":len(qualified),"requests":requests}
def gh_json(args):
    return json.loads(subprocess.check_output(["gh","api",*args],text=True,timeout=25,stderr=subprocess.DEVNULL))
def fetch_latest(repo,now):
    if repo!="possn/Vestra":raise ValueError("unexpected repository")
    runs=gh_json([f"repos/{repo}/actions/workflows/expanded-discovery-preview.yml/runs?branch=main&status=success&per_page=10"])["workflow_runs"]
    current=subprocess.check_output(["git","rev-parse","HEAD"],text=True,timeout=10).strip()
    for r in runs:
        head=r.get("head_sha")
        if (not isinstance(head,str) or not re.fullmatch(r"[a-f0-9]{40}",head)
            or r.get("head_branch")!="main" or r.get("event") not in ("schedule","workflow_dispatch")
            or r.get("conclusion")!="success" or (r.get("head_repository") or {}).get("full_name")!=repo
            or (r.get("repository") or {}).get("full_name")!=repo or r.get("path","").split("@")[0]!=SOURCE_WORKFLOW
            or not 0<=(now-timestamp(r["created_at"])).total_seconds()<=43200):continue
        comp=gh_json([f"repos/{repo}/compare/{head}...{current}"])
        if comp.get("behind_by")!=0 or (comp.get("merge_base_commit") or {}).get("sha")!=head:continue
        # A serialized late schedule may have deliberately skipped an already
        # complete source. It is not a research run and cannot replace its proof.
        from expanded_discovery_clock import artifact_names, SKIP_ARTIFACT
        if artifact_names(repo, r["id"], lambda path: gh_json([path])) == {SKIP_ARTIFACT}:
            continue
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["gh","run","download",str(r["id"]),"--repo",repo,"--pattern","expanded-discovery-*","--dir",td],
                           timeout=90,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            proof=review_artifacts(td,head,now);proof["source_run_id"]=r["id"]
            return proof
    return {"policy":POLICY,"status":"no_fresh_authorized_source","requests":[]}
def read_intake(path,now):
    """Distinguish verified zero from an unavailable, stale or invalid handoff."""
    def unavailable(status):
        return {"status":status,"requests":[]}
    if not path:return unavailable("manifest_not_configured")
    try:
        d=json.loads(Path(path).read_text())
        if d.get("policy")!=POLICY:return unavailable("invalid_manifest")
        if d.get("status") in ("unavailable","no_fresh_authorized_source"):
            return unavailable(d["status"])
        if (d.get("status")!="observed" or type(d.get("source_run_id")) is not int
            or not re.fullmatch(r"[a-f0-9]{40}",d.get("source_commit",""))
            or not re.fullmatch(r"[a-f0-9]{64}",d.get("source_sha256",""))
            or not isinstance(d["requests"],list) or len(d["requests"])>MAX_REQUESTS
            or type(d.get("qualified_count")) is not int or type(d.get("priority_covered")) is not int
            or not len(d["requests"])==min(d["qualified_count"],MAX_REQUESTS) or not 0<=d["qualified_count"]<=d["priority_covered"]):
            return unavailable("invalid_manifest")
        if not 0<=(now-timestamp(d["generated_at"])).total_seconds()<=900:
            return unavailable("manifest_outside_freshness")
        if d["last_session"]!=latest_session(now):
            return unavailable("manifest_session_mismatch")
        requests=[r["ticker"] for r in d["requests"] if r.get("last_session")==d["last_session"]
                  and isinstance(r.get("ticker"),str) and re.fullmatch(r"[A-Z][A-Z0-9-]{0,15}",r["ticker"])]
        if len(set(requests))!=len(d["requests"]):return unavailable("invalid_manifest_requests")
        return {"status":"observed","source_run_id":d["source_run_id"],"source_commit":d["source_commit"],
                "source_sha256":d["source_sha256"],"last_session":d["last_session"],
                "priority_covered":d["priority_covered"],"qualified_count":d["qualified_count"],"requests":requests}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return unavailable("invalid_or_missing_manifest")
def load_requests(path,now):
    return read_intake(path,now)["requests"]
def allocate_requests(requests,available,budget):
    if budget<=0:return []
    return list(dict.fromkeys(t for t in requests if t in available))[:min(budget,MAX_REQUESTS)]
def allocation_audit(manifest,us_roster,remainder,already_selected,budget):
    """One exact allocation join. No source-only ticker is admitted by this audit."""
    requested=manifest["requests"];us_roster=set(us_roster);remainder=set(remainder);existing=set(already_selected)
    available=(us_roster&remainder)-existing
    allocated=allocate_requests(requested,available,budget)
    outcomes={}
    for t in requested:
        outcomes[t]=("already_selected" if t in existing else "absent_current_us_roster" if t not in us_roster
                     else "outside_remaining_lane" if t not in remainder else "allocated" if t in allocated else "budget_deferred")
    return {**manifest,"allocated":allocated,"allocation_outcomes":outcomes,"ordinary_budget":budget,
            "discovery_only_no_direct_publication":True}
def enrichment_audit(plan,raw_by_symbol,scored_symbols,dossier_tickers):
    """Track fetch and scoring outcomes, not signal/eligibility or publication."""
    selected={t for t,reason in plan["allocation_outcomes"].items() if reason in ("allocated","already_selected")}
    return {t:{"fetch":"missing" if t not in raw_by_symbol else "error" if getattr(raw_by_symbol[t],"error",None) else "returned",
               "scored":t in scored_symbols,"dossier_requested":t in dossier_tickers} for t in sorted(selected)}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    try:out=fetch_latest(os.environ.get("GITHUB_REPOSITORY",""),datetime.now(timezone.utc))
    except Exception as exc:out={"policy":POLICY,"status":"unavailable","reason":type(exc).__name__,"requests":[]}
    a.output.write_text(json.dumps(out,separators=(",",":")));print("Priority enrichment intake:",out["status"],len(out["requests"]))
