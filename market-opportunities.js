/* Vestra Market Opportunities v1.4 — canonical opportunity ranking/rendering + strategy-specific universe lenses. */
(() => {
  'use strict';
  const t=v=>String(v??'').trim();
  const n=v=>{if(v===null||v===undefined||v==='')return null;const x=Number(v);return Number.isFinite(x)?x:null;};
  const clamp=v=>Math.max(0,Math.min(100,v));
  const esc=v=>t(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const LENSES=new Set(['all','low52','emerging','recovery','value','breakout','smallcap_breakout']);
  const expandedOpportunityTickers=new Set();
  let activeLens='all';
  let smallcapFeed=new Map();
  let smallcapGeometryWatch=[];
  let smallcapSwingWatch=[];
  let smallcapFeedStatus='loading';
  let smallcapCoveragePct=null;
  let smallcapCoverageEvidence='';
  let smallcapInvalidCycle=null;
  function smallcapCoverageCopy(payload){
    const count=value=>Number.isSafeInteger(value)&&value>=0;
    const rolling=payload.evaluable_ohlcv, universe=payload.universe_100m_2b_count, hours=payload.coverage_window_hours;
    const parts=[];
    if(count(rolling)&&count(universe)&&universe>0&&rolling<=universe&&count(hours)&&hours>0){
      parts.push(`OHLCV avaliável nas últimas ${hours} h: ${rolling}/${universe} ações.`);
    }else if(smallcapCoveragePct!=null){
      parts.push(`Cobertura OHLCV observada: ${smallcapCoveragePct.toFixed(1)}%.`);
    }
    const attempted=payload.provider_tickers_attempted, statuses=payload.provider_attempt_status_counts;
    const reconciled=statuses&&Object.values(statuses).every(count)&&Object.values(statuses).reduce((a,b)=>a+b,0)===attempted;
    const evaluable=statuses?.evaluable_ohlcv??(reconciled?0:null), interrupted=statuses?.zero_volume_interrupted_history;
    const missing=statuses?.known_us_sessions_incomplete;
    if(count(attempted)&&attempted>0&&count(evaluable)&&evaluable<=attempted){
      const volume=count(interrupted)&&interrupted<=attempted-evaluable?`; ${interrupted} com histórico de volume interrompido`:'';
      const sessions=count(missing)&&missing>0&&missing<=attempted-evaluable?`; ${missing} com sessões americanas em falta`:'';
      parts.push(`Último ciclo: ${evaluable}/${attempted} avaliáveis${volume}${sessions}.`);
    }
    return parts.length?' '+parts.join(' '):'';
  }
  function smallcapInvalidCycleEvidence(payload){
    const attempted=payload.provider_tickers_attempted;
    const counts=payload.provider_attempt_status_counts;
    if(!Number.isSafeInteger(attempted)||attempted<=0||!counts||
       Object.values(counts).some(v=>!Number.isSafeInteger(v)||v<0)||
       Object.values(counts).reduce((a,b)=>a+b,0)!==attempted)return null;
    const invalid=counts.invalid_ohlcv??0,missing=counts.known_us_sessions_incomplete??0,evaluable=counts.evaluable_ohlcv??0;
    if((invalid+missing)*2<=attempted&&evaluable>0)return null;
    return {attempted,invalid,missing,evaluable};
  }
  let smallcapFeedGeneratedAt=null;
  let smallcapHeartbeatWatch=[];
  function smallcapProvenanceLabel(){
    if(smallcapFeedStatus==='loading')return 'OHLCV · a verificar';
    if(smallcapFeedStatus==='unavailable')return 'OHLCV · fonte indisponível';
    if(smallcapFeedStatus==='unverified_sessions')return 'OHLCV · sessões não verificadas';
    const ts=Date.parse(smallcapFeedGeneratedAt||'');
    if(!Number.isFinite(ts))return 'OHLCV · data não verificável';
    const date=new Date(ts).toLocaleDateString('pt-PT',{
      day:'2-digit',month:'2-digit',timeZone:'Europe/Lisbon'
    });
    return 'OHLCV '+date+(smallcapFeedStatus==='outdated'?' · desatualizado':'');
  }
  async function loadSmallcapFeed(){
    try{
      const response=await fetch('data/breakout-lab-smallcap-ohlcv-research.json',{cache:'no-store'});
      if(!response.ok)throw new Error(`smallcap feed HTTP ${response.status}`);
      const payload=await response.json();
      if(payload?.schema!=='vestra_breakout_lab_smallcap_ohlcv_research_v1'||!Array.isArray(payload.signals))throw new Error('smallcap feed invalid schema');
      smallcapFeedGeneratedAt=payload.generated_at;
      smallcapHeartbeatWatch=[];
      const coverage=payload.universe_coverage_pct;
      smallcapCoveragePct=Number.isFinite(coverage)&&coverage>=0&&coverage<=100?coverage:null;
      smallcapCoverageEvidence=smallcapCoverageCopy(payload);
      smallcapInvalidCycle=smallcapInvalidCycleEvidence(payload);
      const age=(Date.now()-Date.parse(payload.generated_at))/3600000;
      if(!Number.isFinite(age)||age< -1||age>96){
        smallcapFeed=new Map();
        smallcapGeometryWatch=[];
        smallcapSwingWatch=[];
        smallcapFeedStatus='outdated';
        if(activeLens==='smallcap_breakout')opportunities();
        return;
      }
      if(globalThis.VestraHeartbeatTransition?.publicationValid(payload)!==true){
        smallcapFeed=new Map();
        smallcapGeometryWatch=[];
        smallcapSwingWatch=[];
        smallcapFeedStatus='unverified_sessions';
        if(activeLens==='smallcap_breakout')opportunities();
        return;
      }
      const found=new Map();
      for(const row of payload.signals){
        const cap=n(row?.marketCapUSD),distance=n(row?.distancePct);
        const ageDays=(Date.now()-Date.parse(String(row?.date||'')+'T23:59:59Z'))/86400000;
        if(row?.source!=='yahoo:smallcap_daily_ohlcv'||row?.currencyVerified!=='USD'||
           !['pré-breakout','compressão'].includes(row?.stage)||
           !(cap>=100000000&&cap<=2000000000)||
           !(distance>=0&&distance<=8)||!(ageDays>=-1&&ageDays<=7)||
           row?.vcpConfirmed!==true||!(n(row?.score)>=0))continue;
        found.set(t(row.ticker).toUpperCase(),row);
      }
      smallcapFeed=found;
      // Partial geometry is research context, never a verified VCP setup.
      smallcapGeometryWatch=(Array.isArray(payload.geometry_watch_observations)?payload.geometry_watch_observations:[])
        .filter(r=>{
          const widths=[r?.base_width_pct,r?.prior_width_pct,...(Array.isArray(r?.contraction_widths_pct)?r.contraction_widths_pct:[])];
          const ageDays=(Date.now()-Date.parse(String(r?.last_session||'')+'T23:59:59Z'))/86400000;
          return r?.status==='partial_geometry_observation_not_signal'&&
            /^[A-Z0-9.^-]{1,18}$/.test(t(r.ticker))&&
            (r.base_width_pass===true)!==(r.contractions_pass===true)&&
            widths.length===5&&widths.every(v=>typeof v==='number'&&Number.isFinite(v)&&v>=0)&&
            n(r.average_dollar_volume_20_usd)>=1000000&&ageDays>=-1&&ageDays<=7;
        }).slice(0,12);
      // Variable-duration price contractions are an independent research
      // watchlist, NOT a verified VCP, score or entry recommendation.
      smallcapSwingWatch=(Array.isArray(payload.swing_watch_observations)?payload.swing_watch_observations:[])
        .filter(r=>{
          const ageDays=(Date.now()-Date.parse(String(r?.last_session||'')+'T23:59:59Z'))/86400000;
          return r?.status==='swing_geometry_research_not_signal'&&
            r.missing_volume_ma_lineage_and_independent_forward_validation===true&&
            /^[A-Z0-9.^-]{1,18}$/.test(t(r.ticker))&&
            Array.isArray(r.leg_depths_pct)&&r.leg_depths_pct.length===3&&
            r.leg_depths_pct.every(v=>typeof v==='number'&&Number.isFinite(v)&&v>=3)&&
            typeof r.base_width_pct==='number'&&Number.isFinite(r.base_width_pct)&&r.base_width_pct>=0&&r.base_width_pct<=22&&
            typeof r.distance_to_resistance_pct==='number'&&Number.isFinite(r.distance_to_resistance_pct)&&r.distance_to_resistance_pct>=0&&r.distance_to_resistance_pct<=8&&
            ageDays>=-1&&ageDays<=7;
        }).slice(0,8);
      smallcapHeartbeatWatch=heartbeatTransitionRows(payload,()=>1000000)
        .filter(row=>row.source==='yahoo:smallcap_daily_ohlcv'&&row.currencyVerified==='USD'&&
          Number.isFinite(row.marketCapUSD)&&row.marketCapUSD>=100000000&&row.marketCapUSD<300000000).slice(0,12);
      smallcapFeedStatus='ready';
      if(isBreakoutLens())opportunities();
    }catch(error){
      smallcapFeedGeneratedAt=null;
      smallcapHeartbeatWatch=[];
      smallcapCoveragePct=null;
      smallcapCoverageEvidence='';
      smallcapInvalidCycle=null;
      smallcapFeed=new Map();
      smallcapGeometryWatch=[];
      smallcapSwingWatch=[];
      smallcapFeedStatus='unavailable';
      if(activeLens==='smallcap_breakout')opportunities();
      console.warn('[Vestra] Small Caps OHLCV unavailable',error);
    }
  }
  let recoveryRankings=null;
  let anticipatoryRows=[];
  let prebreakoutFeed=new Map();
  let prebreakoutFeedAuthoritative=false;
  let prebreakoutFeedStatus='loading';
  let dailyGeometryAttempt=null,dailyGeometryPublication=null,dailyGeometrySlot=null,pendingMA50Rows=[];
  const EARLY_SETUP_POLICY_VERSION='initial_base_lineage_v2';
  let prebreakoutFeedGeneratedAt=null;
  const PREBREAKOUT_MAX_AGE_MS=36*60*60*1000;
  const PREBREAKOUT_RECHECK_MS=20*60*1000;
  let prebreakoutRequest=null,prebreakoutLastCheck=-Infinity,prebreakoutExpiryTimer;
  function isBreakoutLens(){return activeLens==='breakout'||activeLens==='smallcap_breakout';}
  function currentHeartbeatObservation(row,now=Date.now()){
    const verified=Date.parse(row.verified_at);
    return Number.isFinite(verified)&&verified<=now&&now<verified+PREBREAKOUT_MAX_AGE_MS;
  }
  function heartbeatDemandObservation(row,generatedAt,minimumUsd,now=Date.now()){
    const p=row?.pre_pivot_demand;
    if(!row||row.verified_at!==generatedAt||!currentHeartbeatObservation(row,now)||
       !/^[A-Z0-9.^-]{1,18}$/.test(t(row.ticker)))return false;
    const age=(now-Date.parse(String(row.last_session)+'T23:59:59Z'))/86400000;
    return row.breakout_already_observed===false&&row.probability===null&&
      p?.policy==='heartbeat_pre_pivot_demand_v2'&&p.stage==='watch_before_breakout'&&p.probability===null&&
      p.last_session===row.last_session&&age>=-1&&age<=7&&
      p.adjusted_close===row.close&&p.adjusted_pivot===row.resistance&&p.verified_recent_range_break_count===0&&
      Number.isFinite(row.resistance)&&Number.isFinite(row.close)&&row.close>0&&row.resistance>row.close&&
      100*(row.resistance/row.close-1)<=8&&Number.isFinite(row.usd_turnover20)&&row.usd_turnover20>=minimumUsd&&
      Number.isFinite(p.volume_ratio_10_to_30)&&p.volume_ratio_10_to_30>=1.05&&
      Number.isFinite(p.up_session_volume_ratio_10_to_30)&&p.up_session_volume_ratio_10_to_30>=1.05&&
      Number.isFinite(p.up_session_volume_share_10)&&p.up_session_volume_share_10>.5&&p.up_session_volume_share_10<=1&&
      Number.isInteger(p.recent_up_sessions)&&p.recent_up_sessions>=3&&p.recent_up_sessions<=10&&
      Number.isInteger(p.baseline_up_sessions)&&p.baseline_up_sessions>=6&&p.baseline_up_sessions<=30;
  }
  const heartbeatTransitionObservation = (row,...args) => row?.same_close_price_resistance_break===false&&globalThis.VestraHeartbeatTransition?.verified(row,...args) === true;
  function heartbeatTransitionRows(payload,minimumUsd){
    const block=payload.heartbeat_sma150_transition;
    if(block?.policy!=='heartbeat_sma150_transition_v1'||block.captured_at!==payload.generated_at||
       block.probability_calibrated!==false||!Array.isArray(block.rows))return [];
    return block.rows.filter(row=>heartbeatTransitionObservation(row,payload.generated_at,minimumUsd(row)));
  }
  function expirePrebreakoutSnapshot(now=Date.now()){
    if(prebreakoutFeedStatus!=='ready'||now<Date.parse(prebreakoutFeedGeneratedAt)+PREBREAKOUT_MAX_AGE_MS)return false;
    prebreakoutFeedStatus='outdated';
    prebreakoutFeed=new Map();
    recoveryRankings=null;
    anticipatoryRows=[];pendingMA50Rows=[];
    prebreakoutSlotEvidence=null;
    prebreakoutCoverageEvidence=null;
    prebreakoutResearchWatch=[];
    prebreakoutContinuationWatch=[];
    return true;
  }
  function breakoutPanelVisible(){
    return isBreakoutLens()&&document.visibilityState!=='hidden'&&document.body?.dataset.view==='market';
  }
  function schedulePrebreakoutExpiry(){
    clearTimeout(prebreakoutExpiryTimer);
    if(prebreakoutFeedStatus!=='ready')return;
    const now=Date.now(),reportExpiry=Date.parse(prebreakoutFeedGeneratedAt)+PREBREAKOUT_MAX_AGE_MS;
    const rowExpiries=Object.values(recoveryRankings||{}).flat()
      .filter(row=>currentHeartbeatObservation(row,now)).map(row=>Date.parse(row.verified_at)+PREBREAKOUT_MAX_AGE_MS);
    const chartExpiries=anticipatoryRows.filter(r=>r.anticipatory_base?.policy==='daily_chart_review_v1').map(r=>Date.parse(r.anticipatory_base.verified_at)+18*3600000).filter(ts=>ts>now);
    const geometryExpiries=[...anticipatoryRows,...pendingMA50Rows].filter(r=>r.anticipatory_base?.policy==='heartbeat_geometry_first_research_v1')
      .map(r=>globalThis.VestraHeartbeatGeometryWatch?.expiry(r.anticipatory_base)).filter(ts=>Number.isFinite(ts)&&ts>now);
    const localExpiry=globalThis.VestraHeartbeatGeometryWatch?.localBase(dailyGeometrySlot,dailyGeometryPublication,dailyGeometryAttempt,now)?.length
      ?Date.parse(new Date(now).toISOString().slice(0,10)+'T00:00:00Z')+86400000:Infinity;
    const next=Math.min(reportExpiry,...rowExpiries,...chartExpiries,...geometryExpiries,localExpiry);
    prebreakoutExpiryTimer=setTimeout(()=>{
      expirePrebreakoutSnapshot();
      // Expiration only invalidates local UI; fetch on user lens/foreground.
      if(breakoutPanelVisible())opportunities();
      schedulePrebreakoutExpiry();
    },Math.max(1,next-now));
  }
  function requestPrebreakoutFeed(){
    const now=Date.now();
    if(prebreakoutRequest||now-prebreakoutLastCheck<PREBREAKOUT_RECHECK_MS)return prebreakoutRequest;
    prebreakoutLastCheck=now;
    prebreakoutRequest=loadPrebreakoutFeed().finally(()=>{
      prebreakoutRequest=null;
      schedulePrebreakoutExpiry();
    });
    return prebreakoutRequest;
  }
  function onPrebreakoutForeground(){
    if(!breakoutPanelVisible())return;
    opportunities();
    requestPrebreakoutFeed();
  }
  let prebreakoutSlotEvidence=null;
  let prebreakoutCoverageEvidence=null;
  let prebreakoutResearchWatch=[];
  let prebreakoutContinuationWatch=[];
  function marketRangeBreakSession(row){
    const l=row?.research_prebreakout_lineage;
    const day=l?.first_closed_range_breakout_session_in_base;
    const dayStamp=typeof day==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(day)
      ?Date.parse(day+'T00:00:00Z'):NaN;
    return l?.initial_base_closed_range_policy==='closed_range_break_v2'&&
      Number.isSafeInteger(l.prior_closed_range_breakout_count_in_base)&&
      l.prior_closed_range_breakout_count_in_base>0&&l.prior_closed_range_breakout_count_in_base<=40&&
      Number.isFinite(dayStamp)&&day<=row.last_session?day:null;
  }
  function continuationWatchRows(payload){
    const source=payload?.research_observations;
    if(!source||!Array.isArray(source.rows)||source.point_in_time_capture_not_historical_reconstruction!==true)return [];
    return source.rows.filter(r=>{
      const age=(Date.now()-Date.parse(String(r?.last_session||'')+'T23:59:59Z'))/86400000;
      if(r?.evaluable!==true||typeof r.adjusted_close!=='number'||!Number.isFinite(r.adjusted_close)||
         r.adjusted_close<=0||!/^[A-Z0-9.^-]{1,18}$/.test(t(r.ticker))||!(age>=-1&&age<=7))return false;
      const measured=r.geometry_shadow?.research_only_not_eligibility===true&&
        (r.geometry_shadow.base_width_pass===true||r.geometry_shadow.contractions_pass===true);
      if(measured&&marketRangeBreakSession(r))return true;
      return r.first_rejection==='prior_impulse_continuation'&&
        ['continuation_after_prior_impulse','continuation_after_confirmed_breakout'].includes(r.trend_phase?.classification)&&
        typeof r.trend_phase.prebase_impulse_pct==='number'&&
        Number.isFinite(r.trend_phase.prebase_impulse_pct)&&
        (r.trend_phase.prebase_impulse_pct>=25||
          /^\d{4}-\d{2}-\d{2}$/.test(t(r.trend_phase.previous_confirmed_breakout_date)));
    }).sort((a,b)=>(marketRangeBreakSession(b)||'').localeCompare(marketRangeBreakSession(a)||'')||
      (b.trend_phase?.prebase_impulse_pct||0)-(a.trend_phase?.prebase_impulse_pct||0)||
      a.ticker.localeCompare(b.ticker)).slice(0,8);
  }
  function researchWatchRows(payload){
    const source=payload?.research_observations;
    if(!source||!Array.isArray(source.rows)||source.point_in_time_capture_not_historical_reconstruction!==true)return [];
    const now=Date.now();
    return source.rows.filter(r=>{
      const geometry=r?.geometry_shadow;
      const day=Date.parse(String(r?.last_session||'')+'T23:59:59Z');
      return r?.evaluable===true&&/^[A-Z0-9.^-]{1,18}$/.test(t(r.ticker))&&
        typeof r.adjusted_close==='number'&&Number.isFinite(r.adjusted_close)&&r.adjusted_close>0&&
        Number.isFinite(day)&&(now-day)/86400000>=-1&&(now-day)/86400000<=7&&
        geometry?.research_only_not_eligibility===true&&
        r?.research_prebreakout_lineage?.research_only_no_eligibility_or_score_effect===true&&
        r.research_prebreakout_lineage.unbroken_prebreakout_position===true&&
        r.research_prebreakout_lineage.initial_base_closed_range_policy==='closed_range_break_v2'&&
        r.research_prebreakout_lineage.prior_closed_range_breakout_count_in_base===0&&
        r.research_prebreakout_lineage.first_closed_range_breakout_session_in_base===null&&
        (geometry.base_width_pass===true||geometry.contractions_pass===true)&&
        ['moving_average_structure','base_width','sequential_vcp_contractions',
          'distance_to_pivot','local_liquidity_or_base_position'].includes(r.first_rejection);
    }).sort((a,b)=>{
      const quality=r=>Number(r.geometry_shadow.base_width_pass)+Number(r.geometry_shadow.contractions_pass);
      return quality(b)-quality(a)||
        (a.ma_failed_checks||[]).length-(b.ma_failed_checks||[]).length||
        a.ticker.localeCompare(b.ticker);
    }).slice(0,8);
  }
  function prebreakoutProvenanceLabel(){
    if(prebreakoutFeedStatus==='loading')return 'Pré-breakout · a verificar';
    if(prebreakoutFeedStatus==='unavailable')return 'Pré-breakout · fonte indisponível';
    const ts=Date.parse(prebreakoutFeedGeneratedAt||'');
    if(!Number.isFinite(ts))return 'Pré-breakout · data não verificável';
    const date=new Date(ts).toLocaleDateString('pt-PT',{
      day:'2-digit',month:'2-digit',timeZone:'Europe/Lisbon'
    });
    return 'Pré-breakout '+date+(prebreakoutFeedStatus==='outdated'?' · desatualizado':'');
  }
  function prebreakoutEmptyCopy(){
    if(prebreakoutFeedStatus==='loading')return 'A verificar os sinais publicados de pré-breakout…';
    if(prebreakoutFeedStatus==='outdated')return 'Pré-breakout indisponível: o último relatório publicado está desatualizado.';
    if(prebreakoutFeedStatus==='old_policy')return 'Pré-breakout a atualizar: o último relatório foi calculado com critérios anteriores. Os sinais aguardam nova verificação.';
    if(prebreakoutFeedStatus==='unavailable')return 'Pré-breakout indisponível: não foi possível validar o relatório publicado.';
    const sample=prebreakoutSlotEvidence;
    const coverage=prebreakoutCoverageEvidence;
    const denominator=coverage?` Cobertura OHLCV verificada em 24 h: ${coverage.verified}/${coverage.eligible} ações (${coverage.percent.toFixed(1).replace('.',',')}%).`:'';
    if(sample?.missingUsSessions)
      return 'Pré-breakout: leitura limitada pelos dados. '+sample.missingUsSessions+'/'+sample.attempted+
        ' históricos com sessões americanas em falta. Último ciclo: '+sample.evaluable+'/'+sample.attempted+
        ' avaliáveis.'+denominator;
    if(sample?.trailingWithoutClose)
      return 'Pré-breakout: leitura limitada pelos dados. Faltaram preços no fim de '+sample.trailingWithoutClose+
        ' dos '+sample.attempted+' históricos. Último ciclo: '+sample.evaluable+'/'+sample.attempted+
        ' avaliáveis.'+denominator;
    if(sample&&sample.attempted>0&&sample.evaluable===0)
      return 'Pré-breakout inconclusivo: nenhum dos '+sample.attempted+
        ' ativos analisados tinha histórico OHLCV avaliável. Sem evidência suficiente para identificar setups atuais.';
    return 'Sem sinais de pré-breakout elegíveis no último relatório verificado.'+denominator+' Não significa ausência de setups em todo o mercado.';
  }
  function watchBaseState(watch){
    const evidence=watch?.watch_base_evidence;
    if(evidence==null||watch.new_base_after_confirmed_breakout!=null)return 'blocked';
    if(evidence.schema!=='vestra_watch_pre_pivot_evidence_v1'||evidence.research_only!==true||
       evidence.basis!=='yahoo_auto_adjusted_daily_ohlcv_at_capture'||
       evidence.adjusted_close!==watch.close||evidence.adjusted_pivot!==watch.pivot||
       evidence.observed_session!==watch.last_session||evidence.base_sessions!==watch.base_sessions||
       !/^[a-f0-9]{64}$/.test(evidence.closed_bar_sha256??'')||
       !Array.isArray(evidence.confirmed_breakout_sessions)||evidence.confirmed_breakout_sessions.length||
       evidence.initial_watch_lineage_policy!=='no_recent_closed_range_break_v1'||
       !Array.isArray(evidence.initial_watch_price_breakouts)||evidence.initial_watch_price_breakouts.length)return 'blocked';
    if(evidence.state==='verified_pre_pivot'&&evidence.prior_breakout_history_complete===true&&
       evidence.reference_lookback_sessions===40&&Number.isInteger(evidence.history_sessions)&&
       evidence.history_sessions===watch.base_sessions+41)return 'verified';
    return 'blocked';
  }
  function dailyChartReviewRows(payload,now=Date.now()){
    return globalThis.VestraDailyChartReview?.rows(payload,now) || [];
  }
  async function loadPrebreakoutFeed(){
    // Keep an already verified snapshot while checking for a replacement. A
    // failed refresh never extends its lifetime or revives local inference.
    prebreakoutFeedAuthoritative=true;
    try{
      const options={cache:'no-store'};
      if(typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function')options.signal=AbortSignal.timeout(10000);
      const dailyOptions={cache:'no-store'};
      if(typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function')dailyOptions.signal=AbortSignal.timeout(4000);
      const dailyPromise=fetch('data/heartbeat-geometry-watch.json',dailyOptions)
        .then(response=>response.ok?response.json():null).catch(()=>null);
      const attemptPromise=fetch('data/heartbeat-geometry-attempt.json',dailyOptions)
        .then(response=>response.ok?response.json():null).catch(()=>null);
      const response=await fetch('data/prebreakout-signals.json',options);
      if(!response.ok)throw new Error(`prebreakout feed HTTP ${response.status}`);
      const payload=await response.json();
      if(payload?.schema!=='vestra_prebreakout_v1'||!Array.isArray(payload.signals))throw new Error('prebreakout feed invalid schema');
      recoveryRankings=null;
      anticipatoryRows=[];pendingMA50Rows=[];
      prebreakoutFeedStatus='loading';
      prebreakoutFeedGeneratedAt=null;
      prebreakoutSlotEvidence=null;
      prebreakoutCoverageEvidence=null;
      prebreakoutResearchWatch=[];
      prebreakoutContinuationWatch=[];
      // A report from before the lineage filter may look fresh but still
      // classify an already-broken-out share as a new pre-breakout.
      if(payload.early_setup_policy_version!==EARLY_SETUP_POLICY_VERSION){
        prebreakoutFeed=new Map();
        prebreakoutResearchWatch=[];
        prebreakoutContinuationWatch=[];
        prebreakoutFeedGeneratedAt=payload.generated_at;
        prebreakoutFeedStatus='old_policy';
        if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();
        return;
      }
      // Fail closed on impossible producer coverage, including already-published
      // snapshots from the old cross-universe denominator bug.
      const observedCoverage=payload?.coverage_audit_24h?.coverage_pct;
      if(observedCoverage!=null&&(!Number.isFinite(observedCoverage)||observedCoverage<0||observedCoverage>100))
        throw new Error('prebreakout feed impossible OHLCV coverage');
      const auditCoverage=payload?.scan_quality_audit?.observed_24h_coverage_pct;
      if(auditCoverage!=null&&(!Number.isFinite(auditCoverage)||auditCoverage<0||auditCoverage>100))
        throw new Error('prebreakout feed invalid quality coverage');
      if(observedCoverage!=null&&auditCoverage!=null&&Math.abs(observedCoverage-auditCoverage)>0.01)
        throw new Error('prebreakout feed conflicting coverage audits');
      const coverageAudit=payload?.coverage_audit_24h;
      const verified=coverageAudit?.current_eligible_verified_distinct;
      const eligible=coverageAudit?.eligible_universe;
      if(Number.isInteger(verified)&&Number.isInteger(eligible)&&eligible>0&&verified>=0&&verified<=eligible&&
        Number.isFinite(observedCoverage)&&Math.abs(100*verified/eligible-observedCoverage)<=0.02)
        prebreakoutCoverageEvidence={verified,eligible,percent:observedCoverage};
      // A seven-day-old bar may be valid after holidays, but an old publisher
      // snapshot is never fresh technical evidence. Explicit empty published
      // scans remain authoritative; stale snapshots must not revive candidates.
      prebreakoutFeedGeneratedAt=payload.generated_at;
      const generated=Date.parse(payload.generated_at);
      const age=Date.now()-generated;
      if(!Number.isFinite(generated)||age< -3600000||age>=PREBREAKOUT_MAX_AGE_MS){
        prebreakoutFeed=new Map();
        prebreakoutResearchWatch=[];
        prebreakoutContinuationWatch=[];
        prebreakoutFeedStatus='outdated';
        if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();
        return;
      }
      const attempted=n(payload?.scan_slot_telemetry?.rows_attempted);
      const evaluable=n(payload?.scan_slot_telemetry?.rows_evaluable);
      if(Number.isInteger(attempted)&&attempted>0&&Number.isInteger(evaluable)&&evaluable>=0&&evaluable<=attempted)
        prebreakoutSlotEvidence={attempted,evaluable};
      if(prebreakoutSlotEvidence){
        const missingUsSessions=payload.gate_funnel?.first_rejection_counts?.known_us_sessions_incomplete;
        if(payload.gate_funnel?.scope==='current_observed_slot_only'&&payload.gate_funnel.observed_rows===attempted&&Number.isSafeInteger(missingUsSessions)&&missingUsSessions>0&&missingUsSessions<=attempted-evaluable)
          prebreakoutSlotEvidence.missingUsSessions=missingUsSessions;
        const detail=payload.invalid_ohlcv_detail_audit;
        const trailingWithoutClose=detail?.missing_close_bar_location_counts?.trailing;
        const missingClose=detail?.reason_counts?.invalid_or_missing_close;
        if(detail?.scope==='first_invalid_bar_in_current_slot'&&
           [trailingWithoutClose,missingClose,detail.first_rejected_rows].every(Number.isSafeInteger)&&
           trailingWithoutClose*2>attempted&&trailingWithoutClose<=missingClose&&
           missingClose<=detail.first_rejected_rows&&detail.first_rejected_rows<=attempted-evaluable)
          prebreakoutSlotEvidence.trailingWithoutClose=trailingWithoutClose;
      }
      const rows=new Map();
      for(const item of payload.signals){
        if(item.early_setup_policy_version!==EARLY_SETUP_POLICY_VERSION)continue;
        if(item?.source!=='yahoo:daily_ohlcv'||!item.ticker||!item.date||!['compressão','pré-breakout'].includes(item.stage))continue;
        const age=(Date.now()-Date.parse(item.date+'T23:59:59Z'))/86400000;
        if(!(age>=-1&&age<=7))continue;
        if(!Number.isFinite(Number(item.score))||!Number.isFinite(Number(item.widthPct)))continue;
        // Source contract: a pre-breakout candidate is below pivot at last close.
        // Older feeds can contain breakout-confirmed names and must not revive them.
        if(!Number.isFinite(Number(item.distancePct))||Number(item.distancePct)<0||Number(item.distancePct)>8)continue;
        if(Number.isFinite(Number(item.breakoutExtensionPct))&&Number(item.breakoutExtensionPct)>0)continue;
        rows.set(t(item.ticker).toUpperCase(),item);
      }
      const transition=heartbeatTransitionRows(payload,row=>row?.cap_group==='small_caps'?1000000:5000000);
      recoveryRankings={
        small_caps:transition.filter(row=>row.source==='yahoo:daily_ohlcv'&&row.cap_group==='small_caps'),
        mid_large_caps:transition.filter(row=>row.source==='yahoo:daily_ohlcv'&&row.cap_group==='mid_large_caps')
      };
      anticipatoryRows=(Array.isArray(payload.research_observations?.rows)?payload.research_observations.rows:[]).map(r=>{
        const options=[r.anticipatory_base,r.geometry_watch].filter(a=>a?.status==='observed'&&watchBaseState(a)==='verified');
        const a=options[0];
        return {...r,anticipatory_base:a};
      }).filter(r=>{
        const a=r.anticipatory_base;
        const age=(Date.now()-Date.parse(String(r.last_session)+'T23:59:59Z'))/86400000;
        return r.evaluable===true&&/^[A-Z0-9.^-]{1,18}$/.test(t(r.ticker))&&(a?.policy==='anticipatory_base_v1'||(a?.policy==='geometry_watch_v1'&&a.geometry_pass===true&&a.alternative_pass===true&&a.quality_policy==='ordinal_experimental_not_calibrated'&&['concordant','one_sided','marginal'].includes(a.accumulation_strength)&&Number.isFinite(a.realized_vol_ratio)&&a.realized_vol_ratio>0))&&a.status==='observed'&&a.research_only===true&&a.probability===null&&a.unbroken_recent_pivot===true&&a.close>0&&a.pivot>a.close&&a.distance_pct>0&&a.distance_pct<=12&&Number.isFinite(a.usd_turnover20)&&a.usd_turnover20>=(a.cap_group_index_units==='small_caps'?1000000:5000000)&&a.last_session===r.last_session&&age>=-1&&age<=7;
      }).sort((a,b)=>{
        const x=a.anticipatory_base,y=b.anticipatory_base;
        const tier=v=>v.policy==='anticipatory_base_v1'?0:({concordant:1,one_sided:2,marginal:3}[v.accumulation_strength]??4);
        return tier(x)-tier(y)||(x.realized_vol_ratio??x.atr_ratio)-(y.realized_vol_ratio??y.atr_ratio)||x.distance_pct-y.distance_pct||a.ticker.localeCompare(b.ticker);
      });
      [dailyGeometryPublication,dailyGeometryAttempt]=await Promise.all([dailyPromise,attemptPromise]);
      dailyGeometrySlot=payload;
      const geometry=(globalThis.VestraHeartbeatGeometryWatch?.combine(payload,dailyGeometryPublication)||[])
        .map(a=>({ticker:a.ticker,evaluable:true,last_session:a.last_session,anticipatory_base:a}));
      const geometryNames=new Set(geometry.map(r=>r.ticker));
      // Do not let a generic daily base mask a measured Heartbeat timing stage.
      const daily=dailyChartReviewRows(payload).filter(r=>!geometryNames.has(r.ticker));
      const known=new Set([...daily,...geometry].map(r=>r.ticker));
      anticipatoryRows=[...daily,...geometry,...anticipatoryRows.filter(r=>!known.has(r.ticker))];
      prebreakoutFeed=rows;
      prebreakoutResearchWatch=researchWatchRows(payload).filter(r=>!rows.has(t(r.ticker).toUpperCase()));
      prebreakoutContinuationWatch=continuationWatchRows(payload).filter(r=>!rows.has(t(r.ticker).toUpperCase()));
      prebreakoutFeedStatus='ready';
      // The live companion is published atomically with the daily feed.
      // First-capture archives are immutable and may refer to an older run.
      // Never block qualified radar or display mismatched research rows.
      const currentDaily=dailyGeometryPublication,currentSlot=payload;
      const watch=globalThis.VestraHeartbeatGeometryWatch;
      const day=currentDaily?.generated_at?.slice(0,10);
      if(watch?.pendingMA50&&/^\d{4}-\d{2}-\d{2}$/.test(day||'')&&day===new Date().toISOString().slice(0,10)){
        const read=path=>fetch(path,{cache:'no-store',...(typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function'?{signal:AbortSignal.timeout(4000)}:{})})
          .then(r=>r.ok?r.json():null).catch(()=>null);
        const matchesRun=archive=>archive?.generated_at===currentDaily.generated_at&&archive?.chart_session_policy===currentDaily.chart_session_policy;
        read('data/heartbeat-daily-current-research.json').then(async archive=>{
          if(!matchesRun(archive))archive=await read('data/heartbeat-daily-research/'+day+'.json');
          if(!matchesRun(archive))archive=await read('data/heartbeat-daily-research/'+day+'-session-verified.json');
          if(dailyGeometryPublication!==currentDaily||prebreakoutFeedGeneratedAt!==currentSlot.generated_at||prebreakoutFeedStatus!=='ready')return;
          pendingMA50Rows=watch.pendingMA50(currentSlot,currentDaily,archive,dailyGeometryAttempt)
            .map(a=>({ticker:a.ticker,anticipatory_base:a}));
          if(breakoutPanelVisible())opportunities();
          schedulePrebreakoutExpiry();
        }).catch(()=>{});
      }
      if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();
    }catch(error){
      if(expirePrebreakoutSnapshot()||prebreakoutFeedStatus==='ready'||prebreakoutFeedStatus==='outdated'){
        if(isBreakoutLens())opportunities();
        return;
      }
      prebreakoutFeed=new Map();
      anticipatoryRows=[];
      prebreakoutResearchWatch=[];
      prebreakoutContinuationWatch=[];
      prebreakoutFeedStatus='unavailable';
      if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();
      console.warn('[Vestra] pre-breakout feed unavailable',error);
    }
  }


  let prebreakoutObservations=[];
  let prebreakoutHistoryStatus='unavailable';
  async function loadPrebreakoutObservations(){
    try{
      const response=await fetch('data/prebreakout-observations.json',{cache:'no-store'});
      if(!response.ok){prebreakoutHistoryStatus='unavailable';if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();return;}
      const data=await response.json();
      if(data?.schema!=='vestra_prebreakout_observations_v1'||data.historical_only!==true||!Array.isArray(data.observations))return;
      const generated=Date.parse(data.generated_at);
      if(!Number.isFinite(generated)||(Date.now()-generated)/3600000>48||generated>Date.now()+3600000){prebreakoutHistoryStatus='outdated';if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();return;}
      prebreakoutObservations=data.observations.filter(o=>o?.current===false&&
        ['compressão','pré-breakout','confirmado'].includes(o.stage)&&
        /^[A-Z0-9.^-]{1,20}$/.test(t(o.ticker))&&
        Number.isFinite(Date.parse(o.observed_at))&&
        (Date.now()-Date.parse(o.observed_at))/86400000>=-1&&
        (Date.now()-Date.parse(o.observed_at))/86400000<=7).slice(0,30);
      prebreakoutHistoryStatus='ready';
      if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();
    }catch(error){prebreakoutHistoryStatus='unavailable';if(activeLens==='breakout'||activeLens==='smallcap_breakout')opportunities();console.warn('[Vestra] historical prebreakout observations unavailable',error);}
  }
  function renderPrebreakoutHistory(section){
    let container=section.querySelector('.vestra-prebreakout-history');
    if(activeLens!=='breakout'){container?.remove();return;}
    if(!container){container=document.createElement('div');container.className='vestra-prebreakout-history';section.querySelector('.market-list')?.insertAdjacentElement('afterend',container);}
    if(!container)return;
    const current=new Set([...prebreakoutFeed.keys()]);
    const past=prebreakoutObservations.filter(o=>!current.has(t(o.ticker).toUpperCase())).slice(0,12);
    if(prebreakoutHistoryStatus==='ready'&&!past.length){container.innerHTML='';return;}
    const rows=past.map(o=>`<div class="vestra-prebreakout-history-row"><strong>${esc(o.ticker)}</strong> · ${esc(o.stage)} · última observação ${esc(o.observed_at.slice(0,16).replace('T',' ')+' UTC')} · histórico, não validado agora</div>`).join('');
    const unavailable=prebreakoutHistoryStatus==='outdated'?'Histórico não atualizado.':'Histórico ainda não publicado.';
    container.innerHTML=prebreakoutHistoryStatus==='ready'?
      `<details><summary>Observações anteriores (${past.length}) · não são sinais atuais</summary><div class="vestra-prebreakout-history-items">${rows||'Sem observações anteriores verificadas.'}</div></details>`:
      `<div class="vestra-prebreakout-history-items">${unavailable} Os sinais atuais mantêm-se separados.</div>`;
  }

  function stocks(){
    const rows=window.VestraMarketStaticUniverse?.getStocks?.();
    return Array.isArray(rows)?rows:[];
  }

  function stats(s){
    const history=Array.isArray(s?.price_history_1y)?s.price_history_1y:[];
    // Do not compress missing/bool/nonfinite closes into fictitious 20/60d windows.
    const values=history.map(x=>{
      const raw=x&&typeof x==='object'?x.close:x;
      return typeof raw==='boolean'?null:n(raw);
    });
    const c=values.every(x=>x!=null&&x>0)?values:[];
    const ret=d=>c.length>d?(c.at(-1)/c[c.length-d-1]-1)*100:null;
    const hi=c.length?Math.max(...c):null,cur=c.at(-1)||null;
    const dated=history.some(x=>x&&typeof x==='object'&&('date' in x||'timestamp' in x));
    const asof=t(s?.market_return_asof_date);
    const age=(Date.now()-Date.parse(asof+'T00:00:00Z'))/86400000;
    const daily=d=>{
      if(!dated&&!asof&&s?.market_return_asof_date==null)return ret(d);
      if(!/^\d{4}-\d{2}-\d{2}$/.test(asof)||!Number.isFinite(age)||age<0||age>=8)return null;
      const raw=s?.['market_return_'+d+'d_pct'];
      const v=typeof raw==='boolean'?null:n(raw);
      return v!=null&&v> -100?v:null;
    };
    const r5=daily(5),r20=daily(20),r60=daily(60),room=hi&&cur?(1-cur/hi)*100:null;
    // Compare disjoint windows: latest five sessions versus the preceding
    // fifteen, compounded to an equivalent five-session return.
    const prior5=r5!=null&&r20!=null&&r5> -100&&r20> -100
      ? (Math.pow((1+r20/100)/(1+r5/100),1/3)-1)*100:null;
    const accel=prior5!=null?r5-prior5:null;
    return {r5,r20,r60,room,accel};
  }
  // Technical-only setup engine; never infer a future move from a score.
  function breakoutSetup(stock){
    const lens=arguments[1]||'breakout';
    if(lens==='smallcap_breakout')return smallcapFeed.get(t(stock?.ticker).toUpperCase())||null;
    expirePrebreakoutSnapshot();
    const published=prebreakoutFeed.get(t(stock?.ticker).toUpperCase());
    if(published)return published;
    // Once the verified publisher answers, local legacy scoring may not resurrect
    // a rejected (or stale) signal, including after a zero-result scan.
    if(prebreakoutFeedAuthoritative)return null;
    const bars=(Array.isArray(stock?.price_history_1y)?stock.price_history_1y:[])
      .map(x=>({close:n(x?.close),high:n(x?.high),low:n(x?.low),volume:n(x?.volume),date:t(x?.date||x?.timestamp)}))
      .filter(x=>x.close!=null&&x.close>0);
    if(bars.length<220)return null;
    const lastDate=bars[bars.length-1].date.slice(0,10);
    const sourceTime=Date.parse(lastDate+'T23:59:59Z');
    const ageDays=Number.isFinite(sourceTime)?(Date.now()-sourceTime)/86400000:Infinity;
    if(ageDays>7||ageDays< -1)return null; // Stale historical bases are not current setups.
    if(['ETF','FUND','MUTUALFUND','CRYPTO','CRYPTOCURRENCY'].includes(t(stock?.quote_type||stock?.quoteType).toUpperCase()))return null;
    const closes=bars.map(x=>x.close),last=closes.length-1;
    const ma=(length,end=last)=>end-length+1<0?null:closes.slice(end-length+1,end+1).reduce((a,b)=>a+b,0)/length;
    const sma50=ma(50),sma150=ma(150),sma200=ma(200);
    if(sma50==null||sma150==null||sma200==null||last<219)return null;
    const prev50=ma(50,last-10),prev150=ma(150,last-10),prev200=ma(200,last-10);
    const slopes=[sma50-prev50,sma150-prev150,sma200-prev200];
    const current=closes[last];
    if(!(current>sma150&&sma50>sma200&&slopes.every(x=>x>0)))return null;
    const prior50=ma(50,last-20),prior200=ma(200,last-20);
    const goldenCrossRecent=prior50!=null&&prior200!=null&&prior50<=prior200;
    const recent=bars.slice(-40),earlier=bars.slice(-100,-60);
    const range=part=>{
      const highs=part.map(x=>x.high??x.close),lows=part.map(x=>x.low??x.close);
      return {hi:Math.max(...highs),lo:Math.min(...lows)};
    };
    if(recent.length<40||earlier.length<40)return null;
    const nowRange=range(recent),oldRange=range(earlier);
    const width=nowRange.hi/nowRange.lo-1,oldWidth=oldRange.hi/oldRange.lo-1;
    const compression=oldWidth>0&&width<oldWidth*.8&&width<=.22;
    if(!compression)return null;
    const priorBase=range(recent.slice(0,-1)),resistance=priorBase.hi;
    const distance=(resistance/current-1)*100;
    if(distance>8||distance<0)return null;
    const volumes=bars.slice(-41,-1).map(x=>x.volume).filter(x=>x!=null&&x>0);
    const averageVolume=volumes.length>=30?volumes.slice(-20).reduce((a,b)=>a+b,0)/20:null;
    const lastVolume=bars[last].volume;
    const volumeConfirmed=averageVolume!=null&&lastVolume!=null&&lastVolume>=averageVolume*1.5;
    // Align pre-breakout evidence with the OHLCV publisher: drying volume
    // requires complete positive volume observations in both non-overlapping windows.
    const baseVolumes=bars.slice(-50,-10).map(x=>x.volume);
    const quietVolumes=bars.slice(-10,-1).map(x=>x.volume);
    const validVolumes=values=>values.every(v=>v!=null&&Number.isFinite(v)&&v>0);
    const baseline=validVolumes(baseVolumes)?baseVolumes.reduce((a,b)=>a+b,0)/baseVolumes.length:null;
    const quiet=validVolumes(quietVolumes)?quietVolumes.reduce((a,b)=>a+b,0)/quietVolumes.length:null;
    const volumeDry=baseline!=null&&quiet!=null&&quiet<=baseline*.80;
    // Local fallback must enforce the same pre-pivot rule as the publisher.
    if((bars[last].high??current)>resistance*1.005)return null;
    const stage=distance<=4&&volumeDry?'pré-breakout':'compressão';
    // Anticipatory signals earn no bonus for already-expanding breakout volume.
    const score=Math.round(Math.min(100,45+Math.min(18,(1-width/oldWidth)*30)+Math.max(0,8-Math.max(0,distance))*2+(goldenCrossRecent?8:0)+(volumeDry?7:0)));
    return {stage,score,widthPct:width*100,priorWidthPct:oldWidth*100,distancePct:distance,resistance,averageVolume,volumeConfirmed,volumeDry,goldenCrossRecent,date:bars[last].date,sma50,sma150,sma200};
  }
  function confirmed(s){
    const p=stats(s),est=t(s?.estimate_signal),rec=t(s?.recovery_status),dir=t(s?.thesis_direction);
    let signals=0;
    if(est==='improving')signals++;
    if(['confirmed','recovering'].includes(rec))signals++;
    if(p.r20!=null&&p.r20>=0&&p.r20<=12)signals++;
    if(p.accel!=null&&p.accel>0)signals++;
    if(dir==='up')signals++;
    return signals;
  }
  function overextended(s){
    if(typeof s?.opportunity_overextended==='boolean')return s.opportunity_overextended;
    const p=stats(s);return (p.r20!=null&&p.r20>22)||(p.r60!=null&&p.r60>44)||((p.room!=null&&p.room<2)&&(p.r60!=null&&p.r60>18));
  }
  function timing(s){
    const o=n(s?.opportunity_timing_score); if(o!=null)return o;
    // A canonical Discovery snapshot with missing timing cannot receive
    // a synthetic neutral 50 from the legacy browser heuristic.
    if(typeof s?.opportunity_eligible==='boolean'||typeof s?.opportunity_featured==='boolean')return null;
    const p=stats(s);let x=50;
    if(p.r20!=null)x+=p.r20>=1&&p.r20<=9?21:p.r20>-4&&p.r20<1?7:p.r20>18?-16:p.r20<=-12?-15:0;
    if(p.r60!=null)x+=p.r60>=3&&p.r60<=22?13:p.r60>38?-13:p.r60<=-18?-11:0;
    if(p.accel!=null)x+=p.accel>2?7:p.accel>0?3:p.accel<-4?-7:0;
    if(p.room!=null)x+=p.room>=5&&p.room<=28?10:p.room<2?-8:p.room>45?-4:0;
    if(t(s?.estimate_signal)==='improving')x+=8;if(t(s?.estimate_signal)==='deteriorating')x-=10;
    if(['confirmed','recovering'].includes(t(s?.recovery_status)))x+=7;if(['failed','bounce_only'].includes(t(s?.recovery_status)))x-=10;
    return clamp(x);
  }
  const LEGACY_FEATURED_OPPORTUNITY_MIN_SCORE=54;
  function discoveryEligible(s){
    const qt=t(s?.quote_type||s?.quoteType).toUpperCase();
    if(['ETF','FUND','CRYPTO','CRYPTOCURRENCY','MUTUALFUND'].includes(qt))return false;
    const publishedEligible=typeof s?.opportunity_eligible==='boolean'?s.opportunity_eligible:null;
    if(publishedEligible!==null)return publishedEligible;

    // Legacy fallback only: modern payloads publish canonical Discovery
    // eligibility from scripts/opportunity_rank.py.
    const sc=n(s?.score),cov=n(s?.data_coverage_pct),conf=n(s?.confidence_score),crit=n(s?.critical_metric_coverage_pct),rel=t(s?.score_reliability).toLowerCase(),risk=t(s?.risk_gate).toLowerCase();
    if(sc==null||sc<58||cov==null||cov<55||conf==null||conf<50)return false;
    if(crit!=null&&crit<35)return false;
    if(['insufficient','suppressed'].includes(rel)||['high','severe'].includes(risk)||t(s?.zombie).toLowerCase()==='yes'||overextended(s))return false;
    return timing(s)>=48 && confirmed(s)>=2;
  }
  function eligible(s){
    if(!discoveryEligible(s))return false;
    const publishedFeatured=typeof s?.opportunity_featured==='boolean'?s.opportunity_featured:null;
    if(publishedFeatured!==null)return publishedFeatured;

    // Legacy fallback only: older payloads did not publish the canonical
    // featured-shortlist decision. Preserve the historical "Interessante"
    // boundary while those cached snapshots age out.
    const publishedScore=n(s?.opportunity_score);
    return publishedScore!=null&&publishedScore>=LEGACY_FEATURED_OPPORTUNITY_MIN_SCORE;
  }
  function fallbackUpsideSupport(s){
    const published=t(s?.opportunity_upside_support).toLowerCase();
    if(['strong','moderate','weak','negative','unavailable'].includes(published))return published;
    const fv=n(s?.fair_value_upside_pct),mos=n(s?.margin_of_safety_pct),pt=n(s?.analyst_price_target_upside_pct);
    const vc=t(s?.valuation_confidence).toLowerCase(),vs=t(s?.valuation_signal).toLowerCase(),est=t(s?.estimate_signal).toLowerCase(),em=n(s?.estimate_momentum_score);
    const up=n(s?.analyst_eps_revisions_up_30d)||0,down=n(s?.analyst_eps_revisions_down_30d)||0;
    const analystAge=n(s?.analyst_snapshot_age_days),refresh=t(s?.analyst_refresh_state).toLowerCase(),analystCoverage=n(s?.analyst_coverage_pct),estimateConfidence=t(s?.estimate_confidence).toLowerCase();
    const methodCount=n(s?.valuation_method_count),dispersion=n(s?.valuation_dispersion_pct);
    const internal=fv!=null&&mos!=null&&['medium','high'].includes(vc)&&!['uncertain','insufficient'].includes(vs);
    const revisionsPositive=est==='improving'||(em!=null&&em>=60)||up>down;
    const revisionsNegative=est==='deteriorating'||(em!=null&&em<40)||down>up;
    const revisionCurrent=analystAge!=null&&analystAge<=7&&refresh!=='cached_after_refresh_failure'&&analystCoverage!=null&&analystCoverage>=50&&estimateConfidence==='high';
    const revisionsPositiveCurrent=revisionsPositive&&revisionCurrent;
    const revisionsNegativeCurrent=revisionsNegative&&analystAge!=null&&analystAge<=7&&refresh!=='cached_after_refresh_failure';
    const valuationRobust=methodCount!=null&&methodCount>=2&&dispersion!=null&&dispersion<=35;
    const analystPositive=pt!=null&&pt>=12;
    const trap=n(s?.value_trap_risk_score),recovery=t(s?.recovery_status).toLowerCase(),thesis=t(s?.thesis_direction).toLowerCase();
    const durabilityNegative=(trap!=null&&trap>=58)||['failed','bounce_only'].includes(recovery)||thesis==='down';
    if(vs==='overvalued'||(internal&&fv<=0)||(internal&&mos<=-15))return 'negative';
    if(internal&&fv>=18&&mos>=0&&valuationRobust&&revisionsPositiveCurrent&&!revisionsNegativeCurrent&&!durabilityNegative)return 'strong';
    if(internal&&fv>=10&&mos>=-8&&!revisionsNegativeCurrent&&!(trap!=null&&trap>=75))return 'moderate';
    if(internal)return 'weak';
    return 'unavailable';
  }
  function discoveryScore(s){
    const published=n(s?.opportunity_score);
    if(published!=null)return clamp(published);
    // A modern canonical decision with missing opportunity_score must remain
    // unknown; never fabricate a competing client-side financial rank.
    if(typeof s?.opportunity_eligible==='boolean'||typeof s?.opportunity_featured==='boolean')return null;
    const vals=[[n(s?.score),.25],[timing(s),.29],[n(s?.recovery_score),.10],[n(s?.qarp_score),.11],[n(s?.moat_score),.08],[n(s?.capital_allocation_intelligence_score),.06],[n(s?.value_pct),.06],[n(s?.growth_pct),.02],[n(s?.sector_native_score),.03]].filter(([v])=>v!=null);
    if(!vals.length)return null;let x=vals.reduce((a,[v,w])=>a+clamp(v)*w,0)/vals.reduce((a,[,w])=>a+w,0);
    const p=stats(s),fv=n(s?.fair_value_upside_pct);
    if(fv!=null)x+=Math.max(-7,Math.min(8,fv/4.5));
    x+=Math.min(5,confirmed(s)*1.25);
    if(p.accel!=null&&p.accel>2)x+=2;
    if(t(s?.estimate_signal)==='deteriorating')x-=7;if(['failed','bounce_only'].includes(t(s?.recovery_status)))x-=7;if(t(s?.valuation_signal)==='overvalued')x-=7;
    const support=fallbackUpsideSupport(s);
    if(support==='negative')x=Math.min(x,49);
    else if(['weak','unavailable'].includes(support))x=Math.min(x,64);
    else if(support==='moderate')x=Math.min(x,77);
    return clamp(x);
  }
  function low52Above(s){
    const direct=n(s?.low52_above_low_pct);
    if(direct!=null)return direct;
    const current=n(s?.current_price),low=n(s?.low52_price_low)??n(s?.fifty_two_week_low);
    return current!=null&&current>0&&low!=null&&low>0?(current/low-1)*100:null;
  }
  function low52BasisLabel(s){
    const basis=t(s?.low52_price_basis);
    if(basis==='observed_weekly_closes_approximately_52weeks')return 'Mínimo dos fechos semanais observados (~52 semanas); não é mínimo intradiário';
    if(basis==='observed_daily_closes_minimum_200_sessions')return 'Mínimo dos fechos diários observados; não é mínimo intradiário';
    if(basis==='provider_reported_52week_extrema')return 'Extremo de 52 semanas comunicado pelo fornecedor';
    return 'Origem do mínimo não verificada';
  }
  function earningsRiskText(setup){
    const gate=setup?.earningsRiskGate;
    const status=t(typeof gate==='string'?gate:gate?.status).toLowerCase();
    if(status==='near_term'){
      const date=t(gate?.next_date);
      const dated=/^\d{4}-\d{2}-\d{2}$/.test(date)?` · data indicada ${date}`:'';
      return `Risco de resultados próximos${dated} · janela conservadora, confirmar calendário`;
    }
    if(status==='dated_beyond_buffer')return 'Resultados fora da janela conservadora · confirmar calendário';
    return 'Resultados: calendário não verificado';
  }
  function coreCandidate(s,{scoreMin=54,coverageMin=50,confidenceMin=45,criticalMin=30}={}){
    const qt=t(s?.quote_type||s?.quoteType).toUpperCase();if(['ETF','FUND','CRYPTO','CRYPTOCURRENCY','MUTUALFUND'].includes(qt))return false;
    const sc=n(s?.score),cov=n(s?.data_coverage_pct),conf=n(s?.confidence_score),crit=n(s?.critical_metric_coverage_pct),rel=t(s?.score_reliability).toLowerCase(),risk=t(s?.risk_gate).toLowerCase();
    if(sc==null||sc<scoreMin||cov==null||cov<coverageMin||conf==null||conf<confidenceMin)return false;
    if(crit!=null&&crit<criticalMin)return false;
    if(['insufficient','suppressed'].includes(rel)||['high','severe'].includes(risk)||t(s?.zombie).toLowerCase()==='yes')return false;
    return true;
  }
  function lensEligible(s,lens){
    if(lens==='smallcap_breakout')return breakoutSetup(s,'smallcap_breakout')!=null;
    if(lens==='breakout')return breakoutSetup(s)!=null;
    if(lens==='all')return eligible(s);
    if(lens==='low52'){
      const qt=t(s?.quote_type||s?.quoteType).toUpperCase();
      if(['ETF','FUND','CRYPTO','CRYPTOCURRENCY','MUTUALFUND'].includes(qt))return false;
      // Low52 is first a factual price observation, not a Discovery recommendation.
      // Preserve risk/insufficient classifications on the cards; never promote them.
      // A provider-only extreme has no observed session provenance.
      const basis=t(s?.low52_price_basis);
      if(!['observed_weekly_closes_approximately_52weeks','observed_daily_closes_minimum_200_sessions'].includes(basis))return false;
      const low=n(s?.low52_price_low),high=n(s?.low52_price_high);
      // A repeated quote can stamp dozens of dates without measuring a range.
      // Do not turn identical observed extremes into a 0%-above-low badge.
      if(low==null||low<=0||high==null||high<=low)return false;
      const above=low52Above(s);
      const observed=t(s?.low52_observed_last_session);
      const age=observed?((Date.now()-Date.parse(observed.slice(0,10)+'T23:59:59Z'))/86400000):null;
      return above!=null&&above>=0&&above<=5 &&
        Boolean(observed)&&Number.isFinite(age)&&age>=-1&&age<=10;
    }
    // The other strategy lenses remain views over canonical Discovery eligibility.
    if(!discoveryEligible(s))return false;
    const p=stats(s),rec=t(s?.recovery_status),est=t(s?.estimate_signal),dir=t(s?.thesis_direction),val=t(s?.valuation_signal);
    if(lens==='emerging'){
      const tm=timing(s);
      const supportedRevision=est==='improving'&&t(s?.opportunity_revision_evidence)==='current';
      // Improving fundamentals alone do not establish a current price inflection.
      // Avoid treating a decelerating decline as positive momentum.
      return coreCandidate(s)&&!overextended(s)&&tm!=null&&tm>=55&&tm<=82&&
        !['confirmed','recovering'].includes(rec)&&rec!=='failed'&&est!=='deteriorating'&&dir!=='down'&&
        p.r5!=null&&p.r5>0&&p.r20!=null&&p.accel!=null&&p.accel>0&&
        (supportedRevision||dir==='up'||p.r20>=0);
    }
    if(lens==='recovery')return coreCandidate(s)&&!overextended(s)&&timing(s)>=45&&['confirmed','recovering'].includes(rec);
    if(lens==='value'){
      const fv=n(s?.fair_value_upside_pct),support=fallbackUpsideSupport(s);
      return coreCandidate(s)&&!overextended(s)&&timing(s)>=45&&fv!=null&&fv>=10&&['moderate','strong'].includes(support)&&val!=='overvalued';
    }
    return false;
  }
  function sleeveScores(s){
    const published=s?.opportunity_sleeves;
    if(published&&typeof published==='object')return {
      strength:n(published.strength),asymmetry:n(published.asymmetry),inflection:n(published.inflection)
    };
    return {strength:n(s?.score),asymmetry:n(s?.qarp_score)??n(s?.valuation_score),inflection:timing(s)};
  }
  function dominantSleeve(s){
    const sleeves=sleeveScores(s),entries=Object.entries(sleeves).filter(([,v])=>v!=null);
    if(!entries.length)return null;
    return entries.sort((a,b)=>b[1]-a[1])[0][0];
  }
  function sleeveCoverage(s){
    const published=s?.opportunity_sleeve_coverage_pct;
    if(!published||typeof published!=='object')return {};
    return {strength:n(published.strength),asymmetry:n(published.asymmetry),inflection:n(published.inflection)};
  }
  function credibleDominantSleeve(s){
    const dom=dominantSleeve(s),coverage=sleeveCoverage(s);
    if(!dom)return null;
    const cov=coverage[dom];
    // Canonical published sleeves need measured coverage before we describe a
    // dimension as a credible leader. Legacy records have no sleeve evidence.
    if(s?.opportunity_sleeves&&typeof s.opportunity_sleeves==='object')
      return cov!=null&&cov>=70?dom:null;
    return cov==null||cov>=70?dom:null;
  }
  function discoveryCaps(s){
    const caps=Array.isArray(s?.opportunity_caps)?s.opportunity_caps:[];
    return caps.map(cap=>({reason:t(cap?.reason),cap:n(cap?.cap)})).filter(cap=>cap.reason);
  }
  function capSummary(s){
    const caps=discoveryCaps(s);
    if(!caps.length)return '';
    const first=caps[0],extra=caps.length-1;
    return `Limitado: ${first.reason}${first.cap!=null?` ≤ ${Math.round(first.cap)}`:''}${extra>0?` · +${extra}`:''}`;
  }
  function lensScore(s,lens){
    // Lenses are canonical Discovery views: they may filter the universe and
    // apply diversification guardrails, but they must never create a second
    // alpha signal or reweight the canonical opportunity ranking.
    return discoveryScore(s);
  }
  function compareDiscoveryPriority(a,b){
    // Market-wide risk caps can intentionally collapse many valid scores onto
    // 59. Keep that safety cap visible, but recover the *within-cap* ordering
    // from the canonical pre-cap score. Never promote a lower capped score.
    const scored=(discoveryScore(b)??-1)-(discoveryScore(a)??-1);
    if(scored)return scored;
    const rawA=n(a?.opportunity_score_raw),rawB=n(b?.opportunity_score_raw);
    if(rawA!==null&&rawB!==null&&rawA!==rawB)return rawB-rawA;
    return t(a?.ticker).localeCompare(t(b?.ticker));
  }
  function rankedCandidates(universe,lens,sector='all'){
    const source=Array.isArray(universe)?universe:[];
    // Independently verified Small Caps must not disappear merely because
    // the general stocks index does not contain that ticker.
    const byTicker=new Map(source.map(s=>[t(s?.ticker).toUpperCase(),s]));
    const candidates=lens==='smallcap_breakout'
      ? [...smallcapFeed.keys()].map(ticker=>byTicker.get(ticker)||{ticker,name:ticker,sector:'Unknown'})
      : source;
    let ranked=candidates.filter(s=>lensEligible(s,lens));
    if(sector!=='all')ranked=ranked.filter(s=>t(s?.sector)===sector);
    if(lens==='breakout'||lens==='smallcap_breakout')return ranked.sort((a,b)=>(breakoutSetup(b,lens)?.score||0)-(breakoutSetup(a,lens)?.score||0));
    if(lens==='low52'){
      const tier=s=>['opportunity','watch'].includes(t(s?.low52_status).toLowerCase())?0:1;
      return ranked.sort((a,b)=>tier(a)-tier(b) || (low52Above(a)-low52Above(b)));
    }
    ranked.sort(compareDiscoveryPriority);
    return ranked;
  }
  function diversify(rows,limit,{sectorCap=3,industryCap=2,recoveryCap=Infinity}={}){
    const source=Array.isArray(rows)?rows:[],selected=[];
    const sectors=new Map(),industries=new Map();let recoveryCount=0;
    const key=v=>t(v)||'Unknown';
    const canAdd=candidate=>{
      const sector=key(candidate?.sector),industry=key(candidate?.industry);
      const recovery=lensEligible(candidate,'recovery');
      return (sectors.get(sector)||0)<sectorCap&&(industries.get(industry)||0)<industryCap&&(!recovery||recoveryCount<recoveryCap);
    };
    const add=candidate=>{
      const sector=key(candidate?.sector),industry=key(candidate?.industry);
      selected.push(candidate);
      sectors.set(sector,(sectors.get(sector)||0)+1);
      industries.set(industry,(industries.get(industry)||0)+1);
      if(lensEligible(candidate,'recovery'))recoveryCount++;
    };
    for(const candidate of source){
      if(!canAdd(candidate))continue;
      add(candidate);
      if(selected.length>=limit)break;
    }
    // Caps are guardrails, not preferences: never refill with names that were
    // rejected for concentration. A shorter shortlist is more informative than
    // twelve near-duplicates.
    return selected;
  }
  function rankLens(universe,lens,{limit=12,sector='all'}={}){
    if(lens!=='all')return rankedCandidates(universe,lens,sector).slice(0,limit);

    const canonical=(Array.isArray(universe)?universe:[]).filter(s=>eligible(s));
    const scoped=sector==='all'?canonical:canonical.filter(s=>t(s?.sector)===sector);
    const general=scoped.slice().sort(compareDiscoveryPriority);
    const archetypes=['low52','emerging','recovery','value'];
    const buckets=archetypes.map(type=>({
      type,
      rows:general.filter(s=>lensEligible(s,type)).sort(compareDiscoveryPriority),
      index:0
    }));
    const selected=[],seen=new Set();
    const recoveryCap=Math.min(5,limit);
    let recoveryCount=0;

    // The general "Oportunidades agora" surface must remain anchored to the
    // canonical Discovery rank. Archetype round-robin adds diversity, but must
    // not displace the strongest cross-sectional candidates merely because
    // they do not fit low52/emerging/recovery/value labels.
    const anchorCount=Math.min(3,limit);
    for(const candidate of general.slice(0,anchorCount)){
      const key=t(candidate?.ticker).toUpperCase();
      if(!key||seen.has(key))continue;
      const isRecovery=lensEligible(candidate,'recovery');
      selected.push(candidate);seen.add(key);if(isRecovery)recoveryCount++;
    }

    let progressed=true;

    while(selected.length<limit&&progressed){
      progressed=false;
      for(const bucket of buckets){
        while(bucket.index<bucket.rows.length){
          const candidate=bucket.rows[bucket.index++];
          const key=t(candidate?.ticker).toUpperCase();
          if(!key||seen.has(key))continue;
          const isRecovery=lensEligible(candidate,'recovery');
          if(isRecovery&&recoveryCount>=recoveryCap)continue;
          selected.push(candidate);seen.add(key);if(isRecovery)recoveryCount++;
          progressed=true;
          break;
        }
        if(selected.length>=limit)break;
      }
    }

    for(const candidate of general){
      if(selected.length>=limit)break;
      const key=t(candidate?.ticker).toUpperCase();
      if(!key||seen.has(key))continue;
      const isRecovery=lensEligible(candidate,'recovery');
      if(isRecovery&&recoveryCount>=recoveryCap)continue;
      selected.push(candidate);seen.add(key);if(isRecovery)recoveryCount++;
    }

    if(selected.length<limit){
      const fallback=general.slice();
      for(const candidate of fallback){
        if(selected.length>=limit)break;
        const key=t(candidate?.ticker).toUpperCase();
        if(!key||seen.has(key))continue;
        selected.push(candidate);seen.add(key);
      }
    }

    // Diversify over a deeper canonical pool, not only the first twelve
    // archetype picks. This preserves hard concentration caps without shrinking
    // the useful shortlist when equally eligible names exist further down.
    const pool=[],poolSeen=new Set();
    const addPool=candidate=>{const key=t(candidate?.ticker).toUpperCase();if(key&&!poolSeen.has(key)){pool.push(candidate);poolSeen.add(key);}};
    // Preserve the round-robin's archetype priority. Re-sorting this pool by
    // Discovery would collapse the shortlist back toward value/recovery and
    // erase the diversity work above. General/bucket rows only refill names
    // rejected by concentration guardrails.
    selected.forEach(addPool);
    general.forEach(addPool);
    for(const bucket of buckets)bucket.rows.forEach(addPool);
    return diversify(pool,limit,{recoveryCap:Math.min(5,limit)});
  }
  function brief(s){
    // Sector taxonomy alone is not a description of the business.
    const raw=t(s?.long_business_summary||s?.business_summary||s?.longBusinessSummary||s?.business_description||s?.description);
    if(raw)return raw.length>215?raw.slice(0,212).trimEnd()+'…':raw;
    const industry=t(s?.industry);
    return industry?'Atividade por descrever · '+industry:'Atividade da empresa ainda não descrita nos dados disponíveis.';
  }
  function sleeveLabel(key){return key==='strength'?'Força':key==='asymmetry'?'Assimetria':key==='inflection'?'Inflection':'';}
  function opportunityType(s){
    const sleeves=sleeveScores(s),strength=sleeves.strength,inflection=sleeves.inflection;
    if(strength!=null&&strength>=72&&inflection!=null&&inflection<58)return 'boa empresa; timing ainda incompleto';
    if(inflection!=null&&inflection>=70&&strength!=null&&strength<62)return 'setup forte; qualidade estrutural a confirmar';
    if(strength!=null&&strength>=68&&inflection!=null&&inflection>=65)return 'qualidade + oportunidade agora';
    return 'oportunidade para investigar';
  }
  function reason(s){
    const p=stats(s),b=[],dom=credibleDominantSleeve(s),sl=sleeveScores(s);
    if(dom&&sl[dom]!=null)b.push(`${sleeveLabel(dom)} lidera ${Math.round(sl[dom])}`);
    if(t(s?.estimate_signal)==='improving')b.push('estimativas ↑');
    if(['confirmed','recovering'].includes(t(s?.recovery_status)))b.push(t(s?.recovery_status)==='confirmed'?'recuperação confirmada':'recuperação em curso');
    if(p.accel!=null&&p.accel>2)b.push('aceleração recente');
    const fv=n(s?.fair_value_upside_pct);
    if(fv!=null&&fv>8)b.push(`upside +${fv.toFixed(0)}%`);
    return b.slice(0,3).join(' · ')||'Discovery equilibrado';
  }
  function whyNowItems(s){
    const items=[];
    const support=fallbackUpsideSupport(s),fv=n(s?.fair_value_upside_pct),mos=n(s?.margin_of_safety_pct);
    const valEvidence=t(s?.opportunity_valuation_evidence).toLowerCase(),methods=n(s?.opportunity_valuation_method_count)??n(s?.valuation_method_count);
    if(fv!=null){
      const detail=[`fair value ${fv>=0?'+':''}${fv.toFixed(0)}%`];
      if(mos!=null)detail.push(`margem ${mos>=0?'+':''}${mos.toFixed(0)}%`);
      if(methods!=null&&methods>=2)detail.push(`${Math.round(methods)} métodos`);
      items.push({kind:['strong','moderate'].includes(support)?'positive':'neutral',label:'Valuation',text:detail.join(' · ')});
    }

    const rev=t(s?.opportunity_revision_evidence).toLowerCase(),est=t(s?.estimate_signal).toLowerCase();
    const trap=n(s?.value_trap_risk_score),recovery=t(s?.recovery_status).toLowerCase(),thesis=t(s?.thesis_direction).toLowerCase();
    const durabilityNegative=(trap!=null&&trap>=58)||['failed','bounce_only'].includes(recovery)||thesis==='down';
    if(durabilityNegative){
      items.push({kind:'risk',label:'Durabilidade',text:'ainda não confirmada'});
    }else if(est==='improving'&&rev==='current'){
      items.push({kind:'positive',label:'Revisões',text:'positivas e recentes'});
    }else if(est==='improving'&&['stale','limited'].includes(rev)){
      items.push({kind:'watch',label:'Revisões',text:rev==='stale'?'positivas, mas desatualizadas':'positivas, com evidência limitada'});
    }else if(est==='deteriorating'){
      items.push({kind:'risk',label:'Revisões',text:'em deterioração'});
    }

    const regime=t(s?.opportunity_market_regime).toLowerCase(),rotation=t(s?.opportunity_rotation_signal).toLowerCase(),theme=t(s?.opportunity_rotation_theme);
    const timingValue=timing(s),timingParts=[`timing ${timingValue==null?'indisponível':Math.round(timingValue)}`];
    if(regime==='supportive')timingParts.push('mercado favorável');
    else if(regime==='adverse')timingParts.push('mercado adverso');
    else if(regime==='severe_adverse')timingParts.push('mercado muito adverso');
    if(rotation==='inflow'||rotation==='strong_inflow')timingParts.push(`rotação a favor${theme?` · ${theme}`:''}`);
    else if(rotation==='outflow'||rotation==='strong_outflow')timingParts.push(`rotação contra${theme?` · ${theme}`:''}`);
    items.push({kind:['adverse','severe_adverse'].includes(regime)||['outflow','strong_outflow'].includes(rotation)?'watch':'neutral',label:'Timing',text:timingParts.join(' · ')});

    const caps=discoveryCaps(s),event=t(s?.opportunity_event_risk).toLowerCase();
    if(caps.length){
      items.push({kind:'risk',label:'Risco principal',text:caps[0].reason});
    }else if(['high_risk_imminent','high_risk_near','earnings_imminent'].includes(event)){
      const labels={high_risk_imminent:'catalisador de risco alto iminente',high_risk_near:'catalisador de risco alto próximo',earnings_imminent:'resultados iminentes'};
      items.push({kind:'risk',label:'Risco principal',text:labels[event]});
    }
    return items.slice(0,4);
  }
  function whyNowHtml(s){
    const items=whyNowItems(s);
    if(!items.length)return '';
    return `<div class="ux453-why"><div class="ux453-why__title">Porque agora</div>${items.map(x=>`<div class="ux453-why__row is-${esc(x.kind)}"><b>${esc(x.label)}</b><span>${esc(x.text)}</span></div>`).join('')}</div>`;
  }

  function lensReason(s,lens){
    if(lens==='low52'){const x=low52Above(s);return x!=null?`${x.toFixed(1)}% acima do mínimo 52s · Score Vestra ${Math.round(n(s?.score)||0)} · timing ${Math.round(timing(s))}`:reason(s);}
    if(lens==='emerging')return ['setup inicial',t(s?.estimate_signal)==='improving'&&t(s?.opportunity_revision_evidence)==='current'?'estimativas ↑':'',stats(s).accel>0?'aceleração positiva':''].filter(Boolean).join(' · ');
    if(lens==='recovery')return t(s?.recovery_status)==='confirmed'?'recuperação confirmada':'recuperação em curso';
    if(lens==='value'){const fv=n(s?.fair_value_upside_pct);return ['value + timing',fv!=null?`fair value +${fv.toFixed(0)}%`:'',`timing ${Math.round(timing(s))}`].filter(Boolean).join(' · ');}
    return reason(s);
  }
  function row(s,lens){
    if(lens==='breakout'||lens==='smallcap_breakout'){
      const setup=breakoutSetup(s,lens);if(!setup)return '';
      const fmt=x=>x.toFixed(1).replace('.',',');
      return `<div class="market-row ux453-opp" data-market-ticker="${esc(s.ticker)}"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(s.ticker)}</span><span class="market-row__name">${esc(s.name||'')}</span></div><div class="market-row__description">VCP · ${esc(setup.stage)} · Base 40 sessões ${fmt(setup.widthPct)}% (anterior ${fmt(setup.priorWidthPct)}%) · ${fmt(setup.distancePct)}% da resistência</div><div class="ux453-thesis">Preço acima da MM150 · MM50 acima MM200 · três médias ascendentes${setup.goldenCrossRecent?' · cruzamento MM50/MM200 recente':''}</div><div class="ux453-opportunity-type">${setup.volumeConfirmed?'Volume ≥ 1,5× média':setup.volumeDry?'Volume a secar; confirmação pendente':'Sem secagem de volume verificada'} · ${setup.stage==='compressão'?'Apenas em observação · ':''}Dados até ${esc(setup.date||'—')} · ${esc(earningsRiskText(setup))} · Setup técnico, não previsão${lens==='smallcap_breakout'?' · Spread/gap por validar':''}</div></div><div class="ux453-entry"><small>VCP</small><strong>${setup.score}</strong><em>${esc(setup.stage)}</em></div></div>`;
    }
    if(lens==='low52'){
      const above=low52Above(s),status=t(s?.low52_status).toLowerCase();
      const labels={opportunity:'Oportunidade potencial · verificar',watch:'Acompanhar · verificar',structural_risk:'Risco estrutural',value_trap_risk:'Risco de value trap',uncertain:'Diagnóstico incerto',insufficient:'Dados insuficientes'};
      const label=labels[status]||'Sem classificação positiva';
      const stamp=t(s?.low52_observed_last_session)||'data da observação não indicada';
      const reasons=(Array.isArray(s?.low52_reasons)?s.low52_reasons:[]).slice(0,3).map(esc).join(' · ');
      return `<div class="market-row ux453-opp" data-market-ticker="${esc(s.ticker)}"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(s.ticker)}</span><span class="market-row__name">${esc(s.name||'')}</span></div><div class="market-row__description">${above.toFixed(1)}% acima do mínimo observado · ${esc(stamp)}</div><div class="ux453-thesis">${esc(label)} · Observação de preço, não recomendação</div><div class="ux453-opportunity-type">${esc(low52BasisLabel(s))} · ${reasons||'Consultar dossier para evidência e riscos'}</div></div><div class="ux453-entry"><small>MÍNIMO 52S</small><strong>${above.toFixed(1)}%</strong><em>${esc(label)}</em></div></div>`;
    }
    const p=stats(s),sc=lensScore(s,lens),tm=timing(s),sl=sleeveScores(s),coverage=sleeveCoverage(s),dom=credibleDominantSleeve(s),capText=capSummary(s);
    const isExpanded=expandedOpportunityTickers.has(t(s.ticker).toUpperCase());
    const sleevePills=[['Força',sl.strength,'strength'],['Assimetria',sl.asymmetry,'asymmetry'],['Inflection',sl.inflection,'inflection']]
      .filter(([,v])=>v!=null).map(([label,v,key])=>`<span class="${key===dom?'is-driver':''}">${label} ${Math.round(v)}${coverage[key]!=null&&coverage[key]<70?' · evidência limitada':''}</span>`).join('');
    return `<div class="market-row ux453-opp" data-market-ticker="${esc(s.ticker)}"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(s.ticker)}</span><span class="market-row__name">${esc(s.name||'')}</span></div><div class="market-row__description">${esc(brief(s))}</div><div class="ux453-thesis">✦ ${esc(lensReason(s,lens))}</div><div class="ux453-evidence"><button class="ux453-evidence-toggle" type="button" aria-expanded="${isExpanded}">Ver análise e indicadores</button><div class="ux453-evidence-content" ${isExpanded?'':'hidden'}><div class="ux453-opportunity-type">${esc(opportunityType(s))}</div><div class="ux453-detail-grid"><div class="ux453-detail-copy">${whyNowHtml(s)}${capText?`<div class="ux453-cap-note">${esc(capText)}</div>`:''}</div><div class="ux453-card-metrics"><div class="ux453-pills ux453-sleeves">${sleevePills}</div><div class="ux453-pills ux453-core-metrics"><span>Score Vestra ${Math.round(n(s?.score)||0)}</span><span>Timing ${tm==null?'—':Math.round(tm)}</span>${p.r20!=null?`<span>20d ${p.r20>=0?'+':''}${p.r20.toFixed(1)}%</span>`:''}</div></div></div></div></div></div><div class="ux453-entry"><small>DISCOVERY</small><strong>${sc==null?'—':Math.round(sc)}</strong><em>${sc==null?'Score indisponível':`${confirmed(s)} sinais`}</em></div></div>`;
  }

  function decorate(section){
    const list=section?.querySelector('.market-list');if(!list)return;
    const rows=[...list.querySelectorAll('.market-row')];
    rows.forEach((r,i)=>{
      const disclosure=r.querySelector('.ux453-evidence');
      const toggle=disclosure?.querySelector('.ux453-evidence-toggle');
      const content=disclosure?.querySelector('.ux453-evidence-content');
      if(disclosure&&!disclosure.dataset.ux453ClickGuard){
        disclosure.addEventListener('click',event=>event.stopPropagation());
        disclosure.dataset.ux453ClickGuard='1';
      }
      if(toggle&&content&&!toggle.dataset.ux453ToggleBound){
        const flip=()=>{
          content.hidden=!content.hidden;
          const ticker=t(r.dataset.marketTicker).toUpperCase();
          if(content.hidden)expandedOpportunityTickers.delete(ticker);
          else expandedOpportunityTickers.add(ticker);
          toggle.setAttribute('aria-expanded',String(!content.hidden));
        };
        // Some installed iPhone/WebKit journeys deliver pointerdown but suppress
        // synthetic click inside a delegated ticker row. Act once on pointerdown;
        // click with detail=0 remains the keyboard/assistive activation path.
        toggle.addEventListener('pointerdown',event=>{
          if(event.button!==0||event.isPrimary===false)return;
          event.preventDefault();
          event.stopPropagation();
          flip();
        });
        toggle.addEventListener('click',event=>{
          event.preventDefault();
          event.stopPropagation();
          if(event.detail===0)flip();
        });
        toggle.dataset.ux453ToggleBound='1';
      }
      r.classList.toggle('ux454-podium',i<3);
      r.classList.toggle('ux454-podium-1',i===0);
      r.classList.toggle('ux454-podium-2',i===1);
      r.classList.toggle('ux454-podium-3',i===2);
      const old=r.querySelector('.ux454-rank');
      if(i<3){if(!old){const b=document.createElement('span');b.className='ux454-rank';b.textContent=`#${i+1}`;r.prepend(b);}else old.textContent=`#${i+1}`;}else old?.remove();
    });
    if(!section.querySelector('.ux454-opportunity-guide')){
      const g=document.createElement('div');g.className='ux454-opportunity-guide';
      g.innerHTML='';
      section.querySelector('.market-section__head')?.insertAdjacentElement('afterend',g);
    }
    // The opportunity chapter is dark in iPhone mode. Apply ink to the real
    // rendered nodes after each lens update; late dynamic stylesheets can
    // otherwise override static declarations and leave dark-on-dark text.
    const heading=section.querySelector('.market-section__head h3');
    const description=section.querySelector('.market-section__head p');
    if(heading){
      heading.style.setProperty('color','#f5f3ec','important');
      heading.style.setProperty('-webkit-text-fill-color','#f5f3ec','important');
      heading.style.setProperty('opacity','1','important');
    }
    if(description){
      description.style.setProperty('color','#c4d9d1','important');
      description.style.setProperty('-webkit-text-fill-color','#c4d9d1','important');
      description.style.setProperty('opacity','1','important');
    }
    // One canonical strategy bar owns the technical lenses.
    section.querySelector('.vestra-technical-lenses')?.remove();
    section.querySelector('[data-smallcap-prebreakout-lens]')?.remove();
    const guide=section.querySelector('.ux454-opportunity-guide');
    if(guide)guide.innerHTML=activeLens==='low52'
      ? '<span><b>OBSERVAÇÃO</b> até 5% do mínimo 52s</span><span><b>RISCO</b> classificação explícita em cada empresa</span><span><b>≠ DISCOVERY</b> estar nos mínimos não é uma recomendação</span>'
      : activeLens==='breakout'
      ? '<span><b>SETUP TÉCNICO</b> compressão não garante subida</span><span><b>MÉDIAS</b> 50/150/200 ascendentes</span><span><b>BREAKOUT</b> só confirmado com volume</span>'
      : '<span><b>DISCOVERY</b> prioridade para investigar agora</span><span><b>≠ PORTFOLIO FIT</b> adequação à tua carteira só é avaliada na Carteira / Optimizar</span><span><b>Timing</b> evita perseguir preço esticado</span><span><b>Sinais</b> confirmações independentes</span>';
    section.querySelector('.vestra-smallcaps-entry')?.remove();
  }
  function lensMeta(lens){
    if(lens==='smallcap_breakout')return ['Small Caps · Pré-breakout','Heartbeat na transição da MM150; acumulação e VCP clássico separados.'];
    if(lens==='breakout')return ['Pré-breakout','Acumulação antecipada e VCP clássico; Heartbeat como recuperação separada.'];
    if(lens==='low52')return ['Mínimos 52 semanas','Empresas até 5% acima do mínimo observado. A proximidade do mínimo não significa qualidade: verifica o risco indicado em cada empresa.'];
    if(lens==='emerging')return ['A começar','Setups ainda numa fase inicial: timing a melhorar, sem recuperação já madura.'];
    if(lens==='recovery')return ['Recuperação','Recuperação em curso ou confirmada. Consulta a evidência de preço e fundamentos no dossier.'];
    if(lens==='value')return ['Value + timing','Desconto ou upside relevante, mas apenas com timing mínimo aceitável.'];
    return ['Oportunidades agora','Discovery elegível e classificado pelo motor como “Interessante” ou melhor. A shortlist pode ter menos de 12 quando não há nomes suficientes.'];
  }

  function rowEvidenceSignature(s,lens){
    // A stable ticker and unchanged rounded score do not imply unchanged
    // evidence. Re-render the same company when its classification, risk,
    // timing or rationale changes in a refreshed market snapshot.
    const setup=(lens==='breakout'||lens==='smallcap_breakout')?breakoutSetup(s,lens):null;
    return JSON.stringify([
      t(s?.ticker),t(s?.name),s?.score,s?.opportunity_score,s?.opportunity_timing_score,
      s?.recovery_status,s?.estimate_signal,s?.thesis_direction,s?.risk_gate,
      s?.low52_status,s?.low52_above_low_pct,s?.low52_price_basis,s?.low52_observed_last_session,s?.current_price,
      s?.fair_value_upside_pct,s?.margin_of_safety_pct,s?.valuation_signal,
      s?.opportunity_upside_support,s?.opportunity_revision_evidence,
      s?.opportunity_valuation_evidence,s?.opportunity_market_regime,
      s?.opportunity_rotation_signal,s?.opportunity_event_risk,
      s?.opportunity_caps,s?.opportunity_sleeves,
      s?.data_coverage_pct,s?.confidence_score,
      s?.market_return_asof_date,s?.market_return_5d_pct,s?.market_return_20d_pct,s?.market_return_60d_pct,
      s?.opportunity_overextended,setup?.stage,setup?.score,setup?.date,setup?.distancePct
    ]);
  }
  const STRICT_REJECTION_COPY = new Map([
    ['base_width','a amplitude da base não cumpriu o critério'],
    ['moving_average_structure','a estrutura das médias móveis não cumpriu o critério'],
    ['sequential_vcp_contractions','as contrações sucessivas não cumpriram o critério'],
    ['insufficient_daily_sessions','o histórico diário era insuficiente'],
    ['inconsistent_ohlc','os preços diários eram inconsistentes'],
    ['nonfinite_ohlc','faltavam preços diários válidos'],
    ['invalid_ohlcv_or_date','havia preços, volume ou datas inválidos'],
    ['duplicate_or_out_of_order_sessions','havia sessões duplicadas ou fora de ordem'],
    ['stale_or_future_daily_session','não havia uma sessão recente válida'],
    ['distance_to_pivot','a distância à resistência ficou fora dos limites'],
    ['already_broken_pivot','a resistência da base estrita já tinha sido superada'],
    ['prior_confirmed_breakout_in_base','a base estrita já tinha um rompimento confirmado'],
    ['local_liquidity_or_base_position','a liquidez ou a posição na base não cumpriu o critério'],
    ['prior_impulse_continuation','o padrão parecia prolongar um movimento anterior']
  ]);
  const EXPERIMENTAL_RISK_COPY = new Map([
    ['clear','sem alerta no filtro disponível'],
    ['watch','requer atenção'],
    ['high','elevado'],
    ['severe','grave']
  ]);
  function experimentalWatchEvidence(row, observation){
    const reason=STRICT_REJECTION_COPY.get(row.first_rejection);
    const risk=EXPERIMENTAL_RISK_COPY.get(observation.risk_gate)||'por avaliar';
    const rs=observation.relative_strength_pct;
    const relative=Number.isFinite(rs)
      ? 'Força relativa vs. SPY (20 sessões): '+(rs>0?'+':'')+rs.toLocaleString('pt-PT',{maximumFractionDigits:2})+'% · Sem ajuste cambial'
      : 'Força relativa por confirmar';
    return (reason?'<div class="ux453-thesis">'+esc('Pré-breakout estrito: não passou, porque '+reason+'.')+'</div>':'')+
      '<div class="ux453-opportunity-type">'+esc('Risco fundamental '+risk+' · '+relative)+'</div>';
  }
  function opportunities(lens=activeLens,sectorOverride=''){
    activeLens=LENSES.has(t(lens))?t(lens):'all';
    const universe=stocks();
    const section=[...document.querySelectorAll('.market-section')].find(x=>!x.closest('#marketPrimary')&&/Oportunidades (agora|emergentes)|Melhores oportunidades|Mínimos 52 semanas|A começar|Recuperação|Pré-breakout|Compressão|Small Caps|Value \+ timing/.test(t(x.querySelector('h3')?.textContent)))||document.querySelector('#marketPrimary .market-section:has(.ux454-opportunity-guide)')||[...document.querySelectorAll('.market-section')].find(x=>/Oportunidades (agora|emergentes)|Melhores oportunidades|Mínimos 52 semanas|A começar|Recuperação|Pré-breakout|Compressão|Small Caps|Value \+ timing/.test(t(x.querySelector('h3')?.textContent)));if(!section)return [];
    section.classList.toggle('vestra-low52-contrast',activeLens==='low52');
    section.classList.toggle('vestra-breakout-contrast',activeLens==='breakout'||activeLens==='smallcap_breakout');
    const list=section.querySelector('.market-list');if(!list)return[];
    if(!universe.length&&activeLens!=='smallcap_breakout'){
      section.querySelectorAll('.vestra-heartbeat-research,.vestra-anticipatory-base').forEach(el=>el.remove());
      list.innerHTML='';
      list.dataset.ux453=`empty-universe:${activeLens}`;
      decorate(section);
      return [];
    }
    const active=section.querySelector('[data-market-sector].is-active');const sec=t(sectorOverride)||t(active?.dataset.marketSector)||t(section.querySelector('[data-market-sector-select]')?.value)||'all';
    const isBreakout=isBreakoutLens();
    if(isBreakout)expirePrebreakoutSnapshot();
    const generalHeartbeat=isBreakout&&prebreakoutFeedStatus==='ready'&&recoveryRankings
      ? (activeLens==='smallcap_breakout'?recoveryRankings.small_caps:
        [...recoveryRankings.small_caps,...recoveryRankings.mid_large_caps]) : null;
    const demandFor=row=>row.source==='yahoo:smallcap_daily_ohlcv'
      ?heartbeatTransitionObservation(row,smallcapFeedGeneratedAt,1000000)
      :heartbeatTransitionObservation(row,prebreakoutFeedGeneratedAt,row?.cap_group==='small_caps'?1000000:5000000);
    const supplementalHeartbeat=isBreakout&&smallcapFeedStatus==='ready'
      ?smallcapHeartbeatWatch.filter(demandFor):[];
    const heartbeatSource=generalHeartbeat!==null||supplementalHeartbeat.length
      ? (globalThis.VestraHeartbeatTransition?.rank(
          [...(generalHeartbeat||[]).filter(demandFor),...supplementalHeartbeat])||[])
      : null;
    const displayedHeartbeat=heartbeatSource===null?[]:
      heartbeatSource.filter(x=>demandFor(x)&&(sec==='all'||universe.some(s=>t(s.ticker).toUpperCase()===x.ticker&&t(s.sector)===sec))).slice(0,25);
    const demandTickers=new Set(displayedHeartbeat.filter(demandFor).map(r=>r.ticker));
    const qualifiedRows=rankLens(universe,activeLens,{limit:12,sector:sec});
    // Render every verified transition once, in the primary Heartbeat panel.
    const rows=isBreakout?qualifiedRows.filter(s=>!demandTickers.has(t(s.ticker).toUpperCase())):qualifiedRows;
    const eligibleEarly=isBreakout&&prebreakoutFeedStatus==='ready'?anticipatoryRows.filter(r=>!demandTickers.has(r.ticker)&&!qualifiedRows.some(s=>t(s.ticker).toUpperCase()===r.ticker)&&(r.anticipatory_base.policy!=='daily_chart_review_v1'||Date.now()-Date.parse(r.anticipatory_base.verified_at)<18*3600000)&&(r.anticipatory_base.policy!=='heartbeat_geometry_first_research_v1'||Date.now()<globalThis.VestraHeartbeatGeometryWatch?.expiry(r.anticipatory_base))&&(activeLens!=='smallcap_breakout'||r.anticipatory_base.cap_group_index_units==='small_caps')&&(sec==='all'||universe.some(s=>t(s.ticker).toUpperCase()===r.ticker&&t(s.sector)===sec))):[];
    const followup=r=>r.anticipatory_base.policy==='heartbeat_geometry_first_research_v1'&&globalThis.VestraHeartbeatGeometryWatch?.timing(r.anticipatory_base)==='follow_up';
    // Legacy recent-base observations are not evidence of the beginning of a
    // longer structural cycle. Keep their charts available as secondary research.
    const needsCycle=Date.now()>=Date.parse('2026-12-25T00:00:00Z');
    const local=isBreakout&&prebreakoutFeedStatus==='ready'?
      (globalThis.VestraHeartbeatGeometryWatch?.localBase(dailyGeometrySlot,dailyGeometryPublication,dailyGeometryAttempt,Date.now())||[])
      .filter(r=>!demandTickers.has(r.ticker)&&!qualifiedRows.some(s=>t(s.ticker).toUpperCase()===r.ticker)&&
        !eligibleEarly.some(x=>x.ticker===r.ticker&&x.anticipatory_base.policy==='heartbeat_geometry_first_research_v1')&&
        (activeLens!=='smallcap_breakout'||r.cap_group_index_units==='small_caps')&&
        (sec==='all'||universe.some(s=>t(s.ticker).toUpperCase()===r.ticker&&t(s.sector)===sec))):[];
    const localNames=new Set(local.map(r=>r.ticker));
    const unresolvedCycle=needsCycle?eligibleEarly.filter(r=>r.anticipatory_base.policy!=='heartbeat_geometry_first_research_v1'&&!localNames.has(r.ticker)).slice(0,12):[];
    const early=eligibleEarly.filter(r=>!followup(r)&&(!needsCycle||r.anticipatory_base.policy==='heartbeat_geometry_first_research_v1')).slice(0,12);
    const followupRows=eligibleEarly.filter(followup).slice(0,12);
    const pending=activeLens==='breakout'&&prebreakoutFeedStatus==='ready'?pendingMA50Rows.filter(r=>
      Date.now()<globalThis.VestraHeartbeatGeometryWatch?.expiry(r.anticipatory_base)&&
      !demandTickers.has(r.ticker)&&!qualifiedRows.some(s=>t(s.ticker).toUpperCase()===r.ticker)&&
      !eligibleEarly.some(x=>x.ticker===r.ticker)&&!localNames.has(r.ticker)&&(sec==='all'||universe.some(s=>t(s.ticker).toUpperCase()===r.ticker&&t(s.sector)===sec))):[];
    const sig=(rows.map(s=>rowEvidenceSignature(s,activeLens)).join('|')||'empty')+`:${sec}:${activeLens}`;
    if(list.dataset.ux453!==sig){
      list.innerHTML=rows.map(s=>row(s,activeLens)).join('');
      rows.forEach(s=>{const el=list.querySelector(`[data-market-ticker="${CSS.escape(t(s.ticker))}"]`);if(el)el.__vestraStock=s;});
      list.dataset.ux453=sig;
    }
    const [title,subtitle]=lensMeta(activeLens);const h=section.querySelector('.market-section__head h3');if(h)h.textContent=title;const p=section.querySelector('.market-section__head p');if(p)p.textContent=subtitle;
    // The generic market index stamp is not the independent Small Caps OHLCV
    // research timestamp. Restore it when the user leaves this strategy.
    const age=section.querySelector('.market-section__head .market-data-age');
    if(age){
      if(activeLens==='smallcap_breakout'||activeLens==='breakout'){
        if(!section.hasAttribute('data-smallcap-original-market-age'))
          section.setAttribute('data-smallcap-original-market-age',age.textContent);
        age.textContent=activeLens==='smallcap_breakout'?smallcapProvenanceLabel():prebreakoutProvenanceLabel();
      }else if(section.hasAttribute('data-smallcap-original-market-age')){
        age.textContent=section.getAttribute('data-smallcap-original-market-age');
        section.removeAttribute('data-smallcap-original-market-age');
      }
    }
    decorate(section);
    // The user's Heartbeat shortlist is the transition lane, not the
    // old recovery score. Classical VCP remains a separate research lens.
    section.querySelectorAll('.vestra-heartbeat-research').forEach(el=>el.remove());
    if(displayedHeartbeat.length){
      const panel=document.createElement('div');
      panel.className='vestra-heartbeat-research';
      panel.innerHTML='<h4>Heartbeat · Transição da MM150</h4><div class="heartbeat-source">'+esc(prebreakoutProvenanceLabel())+'</div>'+
        displayedHeartbeat.map(x=>{
          const first=x.stage==='first_close_above_sma150',p=x.pre_pivot_demand;
          const label=first?'Primeiro fecho acima da MM150':'A aproximar-se da MM150';
          const pivot=x.same_close_price_resistance_break?'Primeira rutura da resistência no mesmo fecho':'Resistência ainda intacta';
          const price=v=>v.toLocaleString('pt-PT',{maximumFractionDigits:4});
          return `<div class="market-row ux453-opp" data-market-ticker="${esc(x.ticker)}" data-market-heartbeat-session="${esc(x.last_session)}" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(x.ticker)}</span></div><div class="market-row__description">${esc(label)} · MM50 a virar em ${esc(x.ma50_turn_session)}</div><div class="ux453-thesis">${esc(pivot)} · Volume nas subidas ${esc(p.up_session_volume_ratio_10_to_30.toLocaleString('pt-PT',{maximumFractionDigits:2}))}×</div><div class="ux453-opportunity-type">Fecho ${esc(x.last_session)}: ${esc(price(x.close))} · MM150 ${esc(price(x.ma150))} · Resistência ${esc(price(x.resistance))} · Abrir gráfico</div></div><div class="ux453-entry"><small>HEARTBEAT</small><strong>${first?'PRIMEIRO FECHO':'VIGIAR'}</strong><em>Não é uma previsão</em></div></div>`;
        }).join('');
      list.insertAdjacentElement('beforebegin',panel);
    }
    section.querySelectorAll('.vestra-anticipatory-base').forEach(el=>el.remove());
    const rawDailyStatus=activeLens==='breakout'?globalThis.VestraHeartbeatGeometryWatch?.status(dailyGeometryAttempt,dailyGeometryPublication,Date.now(),dailyGeometrySlot):null;
    const dailyStatus=local.length&&rawDailyStatus&&!rawDailyStatus.incomplete?{...rawDailyStatus,text:rawDailyStatus.text.replace('Sem aproximações ou primeiros fechos elegíveis nesta lista.','Sem propostas no filtro estrito. Bases em preparação abaixo.')}:rawDailyStatus;
    if(isBreakout&&(dailyStatus||early.length||followupRows.length||pending.length||unresolvedCycle.length||local.length)){
      const panel=document.createElement('div');
      panel.className='vestra-anticipatory-base';
      const renderRadarRow=r=>{const a=r.anticipatory_base;
        if(a.policy==='heartbeat_geometry_first_research_v1'){
          const watch=globalThis.VestraHeartbeatGeometryWatch;
          return '<div class="market-row ux453-opp" data-market-ticker="'+esc(r.ticker)+'" data-market-heartbeat-session="'+esc(a.last_session)+'" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title">'+esc(r.ticker)+' · Vigilância técnica</div><div class="market-row__description">'+esc(watch.label(a))+' · MM50 a subir · Base '+esc(a.base_sessions)+' sessões</div><div class="ux453-opportunity-type">'+esc(watch.condition(a))+' · '+esc(a.distance_pct)+'% da resistência · Dados '+esc(a.last_session)+'</div><div class="ux453-opportunity-type">'+(a.same_session_pivot_evidence?.state==='observed_below_pivot'?'Abaixo da resistência na observação':'Intradiário por verificar')+(Number.isInteger(a.daily_partition)?' · Pesquisa diária integral':'')+' · Abrir gráfico · Sem probabilidade calibrada</div></div></div>';
        }
        return '<div class="market-row ux453-opp" data-market-ticker="'+esc(r.ticker)+'" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title">'+esc(r.ticker)+'</div><div class="market-row__description">Base '+esc(a.base_sessions)+' sessões · '+esc(a.distance_pct)+'% da resistência · ATR ' +esc(a.atr_ratio)+'</div><div class="ux453-opportunity-type">'+'Pré-pivot observado · Resistência ajustada '+esc(a.pivot.toLocaleString('pt-PT',{maximumFractionDigits:4}))+' · Um fecho nessa resistência ou acima exige reavaliação.'+'</div><div class="ux453-opportunity-type">Dados '+esc(a.last_session)+' · '+(a.policy==='daily_chart_review_v1'?(a.geometry_mode==='broad_heartbeat_base'?'Heartbeat amplo · ':'')+(a.history_scope==='complete_160_219'?'Histórico curto completo · ':'')+'MM150 ascendente · '+(a.volume_ratio>.9?'Volume vendedor '+esc(a.directional_volume_evidence.down_ratio)+'× · ':'Volume '+esc(a.volume_ratio)+'× · ')+'Vol. realizada '+esc(a.realized_vol_ratio)+' · ':a.policy==='geometry_watch_v1'?'Geometry First · Acumulação '+esc(({concordant:'concordante',one_sided:'unilateral',marginal:'marginal'})[a.accumulation_strength])+' · Vol. realizada '+esc(a.realized_vol_ratio)+' · ':'V1 · ')+'Investigação, sem probabilidade calibrada</div>'+experimentalWatchEvidence(r,a)+'</div></div>';};
      const pendingHTML=pending.length?'<h5 class="vestra-radar-subtitle">A aguardar confirmação · não elegíveis</h5>'+pending.map(r=>{
        const a=r.anticipatory_base,watch=globalThis.VestraHeartbeatGeometryWatch;
        return '<div class="market-row ux453-opp" data-market-ticker="'+esc(r.ticker)+'" data-market-heartbeat-session="'+esc(a.last_session)+'" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title">'+esc(r.ticker)+' · '+esc(a.canonical_identity.name)+'</div><div class="market-row__description">'+esc(watch.label(a))+' · Compressão e acumulação</div><div class="ux453-opportunity-type">MM50 ainda descendente, a melhorar ('+esc(a.prior_ma50_slope5_pct.toFixed(2))+'% → '+esc(a.ma50_slope5_pct.toFixed(2))+'%). Não elegível.</div><div class="ux453-opportunity-type">'+esc(a.distance_pct)+'% até à resistência intacta · Dados '+esc(a.last_session)+' · Abrir gráfico</div></div></div>';
      }).join(''):'';
      const localHTML=local.length?'<h5 class="vestra-radar-subtitle">Em preparação · base intacta</h5>'+local.map(r=>{
        const l=r.local_base_evidence,w=globalThis.VestraHeartbeatGeometryWatch;
        const price=x=>x.toLocaleString('pt-PT',{maximumFractionDigits:4});
        return '<div class="market-row ux453-opp" data-market-ticker="'+esc(r.ticker)+'" data-market-heartbeat-session="'+esc(r.last_session)+'" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title">'+esc(r.ticker)+' · '+esc(r.canonical_identity.name)+'</div><div class="market-row__description">'+esc(w.localBaseCondition(r))+'</div><div class="ux453-opportunity-type">Fecho '+esc(price(l.close))+' · Resistência local ajustada '+esc(price(l.pivot))+' · '+esc(l.gap_pct.toFixed(2).replace('.',','))+'% · Dados '+esc(r.last_session)+'</div><div class="ux453-opportunity-type">Vigilância técnica, não recomendação · Abrir gráfico</div></div></div>';
      }).join(''):'';
      panel.innerHTML='<h4>Radar pré-breakout · Analisar gráfico</h4>'+(dailyStatus?'<p class="vestra-radar-status" role="status">'+esc(dailyStatus.text)+'</p>':'')+((early.length||followupRows.length||pending.length||unresolvedCycle.length||local.length)?'<p class="vestra-radar-note">Observações para investigação, não sinais de entrada. Resistência intacta nos dados de fecho; sem probabilidade calibrada.</p>':'')+early.map(renderRadarRow).join('')+localHTML+pendingHTML+(followupRows.length?'<details class="vestra-rejected-research"'+(!early.length?' open':'')+'><summary>Seguimento · MM150 já recuperada (não são primeiros fechos)</summary>'+followupRows.map(renderRadarRow).join('')+'</details>':'')+(unresolvedCycle.length?'<details class="vestra-rejected-research"><summary>Outros padrões · ciclo longo não confirmado</summary><p>Não são propostas de pré-breakout. Falta comprovar o início do ciclo estrutural.</p>'+unresolvedCycle.map(renderRadarRow).join('')+'</details>':'');
      list.insertAdjacentElement('beforebegin',panel);
    }
    if(activeLens==='smallcap_breakout'&&!qualifiedRows.length){
      const message=smallcapFeedStatus==='loading'?'A verificar dados das Small Caps…'
        :smallcapFeedStatus==='outdated'?'Small Caps indisponíveis: relatório técnico desatualizado.'
        :smallcapFeedStatus==='unavailable'?'Small Caps indisponíveis: relatório técnico não verificável.'
        :smallcapFeedStatus==='unverified_sessions'?'Small Caps: relatório sem confirmação da sessão de fecho. A aguardar dados verificados.'
        :smallcapInvalidCycle?'Small Caps: leitura limitada pelos dados. '+
          (smallcapInvalidCycle.invalid?smallcapInvalidCycle.invalid+'/'+smallcapInvalidCycle.attempted+' históricos OHLCV inválidos. ':'')+
          (smallcapInvalidCycle.missing?smallcapInvalidCycle.missing+'/'+smallcapInvalidCycle.attempted+' históricos com sessões americanas em falta. ':'')+
          smallcapInvalidCycle.evaluable+'/'+smallcapInvalidCycle.attempted+' avaliáveis neste ciclo.'+smallcapCoverageEvidence
        :'Sem small caps em pré-breakout elegíveis na amostra observada.'+smallcapCoverageEvidence+' Não representa todo o universo.';
      const watch=smallcapFeedStatus==='ready'?smallcapGeometryWatch:[];
      const watchRows=watch.map(item=>{
        const passed=item.base_width_pass?'Largura da base':'Contrações sequenciais';
        const failed=item.base_width_pass?'Contrações sequenciais':'Largura da base';
        const widths=item.contraction_widths_pct.map(x=>x.toFixed(1)+'%').join(' → ');
        const ma=(item.moving_average_failed_checks||[]).length;
        const e=item.technical_evidence;
        const atr=typeof e?.atr14_to_atr60==='number'&&Number.isFinite(e.atr14_to_atr60)?` · ATR 14/60: ${e.atr14_to_atr60.toFixed(2)}×`:'';
        const vol=typeof e?.volume9_to_prior40==='number'&&Number.isFinite(e.volume9_to_prior40)?` · Volume relativo: ${e.volume9_to_prior40.toFixed(2)}×`:'';
        return `<div class="market-row ux453-opp" data-market-ticker="${esc(item.ticker)}" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(item.ticker)}</span></div><div class="market-row__description">Largura da base ${item.base_width_pct.toFixed(1)}% · Contrações ${esc(widths)}${atr}${vol}</div><div class="ux453-thesis">Critério observado: ${esc(passed)} · Critério não cumprido: ${esc(failed)}</div><div class="ux453-opportunity-type">${ma?`${ma} verificações de médias móveis falharam · `:''}Dados ${esc(item.last_session)} · Apenas observação geométrica, sem setup validado · Abrir dossier</div></div><div class="ux453-entry"><small>OBSERVAÇÃO</small><strong>—</strong><em>Não confirmado</em></div></div>`;
      }).join('');
      const swingRows=(smallcapFeedStatus==='ready'?smallcapSwingWatch:[])
        .filter(item=>!watch.some(existing=>existing.ticker===item.ticker))
        .map(item=>`<div class="market-row ux453-opp" data-market-ticker="${esc(item.ticker)}" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(item.ticker)}</span></div><div class="market-row__description">Três recuos ${item.leg_depths_pct.map(v=>v.toFixed(1)+'%').join(' → ')} · Base ${item.base_width_pct.toFixed(1)}%</div><div class="ux453-thesis">Contrações em movimentos de duração variável · ${item.distance_to_resistance_pct.toFixed(1)}% abaixo da resistência</div><div class="ux453-opportunity-type">Dados ${esc(item.last_session)} · Médias móveis, volume, histórico de breakouts e desempenho ainda não validados · Abrir dossier</div></div><div class="ux453-entry"><small>INVESTIGAÇÃO</small><strong>—</strong><em>Não confirmado</em></div></div>`).join('');
      list.innerHTML='<div class="market-empty">'+esc(message)+'</div>'+
        ((watchRows||swingRows)?'<details class="vestra-rejected-research"><summary>Investigação VCP · padrões não elegíveis</summary>'+watchRows+swingRows+'</details>':'');
    }
    else if(activeLens==='breakout'&&!qualifiedRows.length){
      const message=prebreakoutEmptyCopy();
      const watch=prebreakoutFeedStatus==='ready'?prebreakoutResearchWatch:[];
      const watchRows=watch.map(item=>{
        const g=item.geometry_shadow;
        const passes=g.base_width_pass&&g.contractions_pass?'Base e contrações':
          g.base_width_pass?'Largura da base':'Contrações';
        const missing=g.base_width_pass&&g.contractions_pass?'Liquidez, posição ou confirmação':
          g.base_width_pass?'Contrações sequenciais':'Largura da base';
        const ma=(item.ma_failed_checks||[]).length;
        return `<div class="market-row ux453-opp" data-market-ticker="${esc(item.ticker)}" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(item.ticker)}</span></div><div class="market-row__description">Fecho ajustado ${esc(item.adjusted_close.toFixed(2))} · ${esc(item.last_session)} · Base ${esc(g.base_width_pct)}%</div><div class="ux453-thesis">Observado: ${esc(passes)} · Por confirmar: ${esc(missing)}</div><div class="ux453-opportunity-type">${ma?`${ma} verificações de médias móveis falharam · `:''}Exclusão: ${esc(item.first_rejection)} · Apenas investigação, sem sinal validado · Abrir dossier</div></div><div class="ux453-entry"><small>OBSERVAÇÃO</small><strong>—</strong><em>Não confirmado</em></div></div>`;
      }).join('');
      const continuation=prebreakoutFeedStatus==='ready'?prebreakoutContinuationWatch:[];
      const continuationRows=continuation.map(item=>{
        const priorRangeDay=marketRangeBreakSession(item);
        const reason=priorRangeDay?`Fecho acima da faixa anterior em ${esc(priorRangeDay)} · Não é pré-breakout inicial`
          :`Subida anterior observada: ${esc(item.trend_phase.prebase_impulse_pct.toFixed(1))}% · Consolidação após impulso, não pré-breakout inicial`;
        return `<div class="market-row ux453-opp" data-market-ticker="${esc(item.ticker)}" tabindex="0"><div class="ux453-opp-body"><div class="market-row__title"><span class="market-row__ticker">${esc(item.ticker)}</span></div><div class="market-row__description">Fecho ajustado ${esc(item.adjusted_close.toFixed(2))} · ${esc(item.last_session)}</div><div class="ux453-thesis">${reason}</div><div class="ux453-opportunity-type">Movimento já desenvolvido · Sem score de entrada antecipada · Abrir dossier</div></div><div class="ux453-entry"><small>CONTINUAÇÃO</small><strong>—</strong><em>Não confirmado</em></div></div>`;
      }).join('');
      // The verified full-day status is the conclusion. The ordinary scan
      // is a different denominator and belongs in a compact disclosure.
      list.innerHTML=(dailyStatus?'<details class="vestra-cycle-detail"><summary>Detalhe do último ciclo</summary><p class="vestra-radar-note">'+esc(message)+'</p></details>':'<div class="market-empty">'+esc(message)+'</div>')+
        ((watchRows||continuationRows)?'<details class="vestra-rejected-research"><summary>Investigação VCP · padrões não elegíveis</summary>'+watchRows+continuationRows+'</details>':'');
      renderPrebreakoutHistory(section);
    }else renderPrebreakoutHistory(section);
    return qualifiedRows;
  }
  function selectLens(lens,sectorOverride=''){
    activeLens=LENSES.has(t(lens))?t(lens):'all';
    const rows=opportunities(activeLens,sectorOverride);
    if(breakoutPanelVisible())requestPrebreakoutFeed();
    return rows;
  }

  function style(){if(document.getElementById('vestra-market-opportunities-style'))return;const link=document.createElement('link');link.id='vestra-market-opportunities-style';link.rel='stylesheet';link.href='market-opportunities.css?v=20261224-pending-heartbeat';document.head.appendChild(link);}

  function observerNeedsRefresh(root){
    const section=root.querySelector('.market-section:has(.ux454-opportunity-guide)')||[...root.querySelectorAll('.market-section')].find(x=>/Oportunidades (agora|emergentes)|Melhores oportunidades|Mínimos 52 semanas|A começar|Recuperação|Pré-breakout|Compressão|Small Caps|Value \+ timing/.test(t(x.querySelector('h3')?.textContent)));
    const list=section?.querySelector('.market-list');
    return !!list && !list.dataset.ux453;
  }

  function start(){
    style();
    opportunities();
    requestPrebreakoutFeed();
    document.addEventListener('visibilitychange',onPrebreakoutForeground);
    window.addEventListener('pageshow',onPrebreakoutForeground);
    loadSmallcapFeed();
    loadPrebreakoutObservations();
    const root=document.getElementById('marketPrimary');if(!root)return;
    let pending=false;
    const mo=new MutationObserver(()=>{
      // Direct render handoff already leaves a canonical signature on the list.
      // The observer is now only a recovery path for native/fallback rerenders.
      if(pending||!observerNeedsRefresh(root))return;
      pending=true;
      requestAnimationFrame(()=>{pending=false;if(observerNeedsRefresh(root))opportunities();});
    });
    mo.observe(root,{childList:true,subtree:true});
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();

  window.VestraMarketOpportunities=Object.freeze({stats,confirmed,timing,discoveryEligible,eligible,discoveryScore,score:discoveryScore,low52Above,low52BasisLabel,earningsRiskText,lensEligible,lensScore,sleeveScores,sleeveCoverage,dominantSleeve,credibleDominantSleeve,discoveryCaps,capSummary,diversify,rankLens,selectLens,refresh:opportunities,decorate,breakoutSetup,researchWatchRows,continuationWatchRows,dailyChartReviewRows,heartbeatDemandObservation,get activeLens(){return activeLens;},get prebreakoutFeedStatus(){return prebreakoutFeedStatus;},get smallcapFeedStatus(){return smallcapFeedStatus;},get smallcapCoveragePct(){return smallcapCoveragePct;},version:'1.22'});
})();
