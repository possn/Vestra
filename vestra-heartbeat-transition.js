(function(){
  'use strict';
  function verified(row,generatedAt,minimumUsd,now=Date.now()){
    const p=row?.pre_pivot_demand, levels=row?.ma50_turn_levels;
    const age=(now-Date.parse(String(row?.last_session||'')+'T23:59:59Z'))/86400000;
    const confirmed=row?.stage==='first_close_above_sma150';
    if(!row||row.policy!=='heartbeat_sma150_transition_v1'||row.verified_at!==generatedAt||
       !(Date.parse(row.verified_at)<=now&&now-Date.parse(row.verified_at)<36*3600000)||
       !(/^[A-Z0-9.-]{1,16}$/.test(row.ticker))||
       row.probability!==null||row.breakout_already_observed!==false||!(age>=-1&&age<=7)||!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(row.last_session)||
       ![row.close,row.resistance,row.ma150,row.ma50,row.ma50_5_sessions_ago,row.usd_turnover20].every(Number.isFinite)||
       !(row.close>0&&row.resistance>0&&row.ma150>0&&row.ma50>row.ma50_5_sessions_ago&&row.usd_turnover20>=minimumUsd)||
       !Array.isArray(levels)||levels.length!==3||!levels.every(Number.isFinite)||
       !(levels[1]<=levels[0]&&levels[2]>levels[1])||
       !(/^\d{4}-\d{2}-\d{2}$/.test(row.ma50_turn_session))|| row.ma50_turn_session>row.last_session||
       !Number.isInteger(row.ma50_turn_age_sessions)||row.ma50_turn_age_sessions<0||row.ma50_turn_age_sessions>4||
       p?.policy!=='heartbeat_pre_pivot_demand_v2'||p.probability!==null||p.last_session!==row.last_session||
       p.adjusted_close!==row.close||p.adjusted_pivot!==row.resistance||p.verified_recent_range_break_count!==0||
       ![p.volume_ratio_10_to_30,p.up_session_volume_ratio_10_to_30,p.up_session_volume_share_10].every(Number.isFinite)||
       !(p.volume_ratio_10_to_30>=1.05&&p.up_session_volume_ratio_10_to_30>=1.05&&p.up_session_volume_share_10>.5&&p.up_session_volume_share_10<=1))return false;
    const both=row.same_close_price_resistance_break===true;
    if(confirmed){
      const ext=100*(row.close/row.ma150-1);
      const max=Math.min(2,row.atr14_pct);
      if(!Number.isFinite(row.atr14_pct)||row.recent_below_ma150_sessions!==19||!(ext>0&&ext<=max))return false;
      if(both)return row.close>row.resistance&&100*(row.close/row.resistance-1)<=max&&p.stage==='first_closed_price_resistance_break';
    }else if(row.stage!=='watch_before_sma150_cross'||row.recent_below_ma150_sessions!==20||
        !(row.close<row.ma150&&100*(row.ma150/row.close-1)<=5&&
          100*(row.ma150/row.close-1)<row.ma150_distance_10_sessions_ago_pct))return false;
    return row.same_close_price_resistance_break===false&&row.close<row.resistance&&
      100*(row.resistance/row.close-1)<=8&&p.stage==='watch_before_breakout';
  }

  function rank(rows){
    const byTicker=new Map();
      const fingerprint=row=>JSON.stringify([row.last_session,row.stage,row.close,row.ma150,row.resistance,
        row.ma50,row.ma50_turn_session,row.ma50_turn_levels,row.same_close_price_resistance_break,
        row.pre_pivot_demand?.adjusted_close,row.pre_pivot_demand?.adjusted_pivot,
        row.pre_pivot_demand?.verified_recent_range_break_count]);

    // Primary source wins only on identical overlapping anchors.
    for(const row of rows){
      if(!byTicker.has(row.ticker))byTicker.set(row.ticker,row);
      else if(byTicker.get(row.ticker)&&fingerprint(byTicker.get(row.ticker))!==fingerprint(row))
        byTicker.set(row.ticker,null);
    }
    return [...byTicker.values()].filter(Boolean).sort((a,b)=>
      Number(b.stage==='first_close_above_sma150')-Number(a.stage==='first_close_above_sma150')||
      Math.abs(a.ma150_distance_pct)-Math.abs(b.ma150_distance_pct)||a.ticker.localeCompare(b.ticker));
  }
  function datedInternalSwingValid(a,e){
    const p=a?.dated_internal_swing_proof,m=a?.maturity,cap=p?.cap_session,recent=e.initial_watch_price_breakouts,after=p?.after_cap_price_breakouts;
    const validDate=d=>typeof d==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(d)&&Number.isFinite(Date.parse(d));
    const validBreak=r=>r?.reference_sessions===20&&validDate(r.session)&&cap<r.session&&r.session<=a.last_session&&
      [r.resistance,r.adjusted_close].every(Number.isFinite)&&0<r.resistance&&r.resistance<r.adjusted_close&&r.adjusted_close<a.pivot;
    return p?.policy==='dated_cap_internal_20day_swing_v1'&&p.research_only===true&&p.adjusted_cap===a.pivot&&validDate(cap)&&
       validDate(e.base_start_session)&&e.base_start_session<=cap&&cap<a.last_session&&
       Array.isArray(recent)&&recent.length>0&&Array.isArray(after)&&after.length>0&&after.every(validBreak)&&
       recent.every(r=>after.some(x=>x.session===r.session&&x.reference_sessions===r.reference_sessions&&x.adjusted_close===r.adjusted_close&&x.resistance===r.resistance))&&
       a.stage==='fresh_sma150_reclaim'&&a.sma150_cross_age_sessions===0&&Number.isFinite(a.prior_ma50_slope5_pct)&&a.prior_ma50_slope5_pct<=0&&a.ma50_slope5_pct>0&&
       m?.ma50_rising===true&&(m.ma150_rising===true||m.ma150_improving===true)&&m.volatility_contracting===true&&m.accumulation===true;
  }
  function watchBaseState(watch,allowDatedInternalSwing=false){
    const evidence=watch?.watch_base_evidence;
    if(evidence==null||watch.new_base_after_confirmed_breakout!=null)return 'blocked';
    if(evidence.schema!=='vestra_watch_pre_pivot_evidence_v1'||evidence.research_only!==true||
       evidence.basis!=='yahoo_auto_adjusted_daily_ohlcv_at_capture'||
       evidence.adjusted_close!==watch.close||evidence.adjusted_pivot!==watch.pivot||
       evidence.observed_session!==watch.last_session||evidence.base_sessions!==watch.base_sessions||
       !/^[a-f0-9]{64}$/.test(evidence.closed_bar_sha256??'')||
       !Array.isArray(evidence.confirmed_breakout_sessions)||evidence.confirmed_breakout_sessions.length||
       evidence.initial_watch_lineage_policy!=='no_recent_closed_range_break_v1'||
       !Array.isArray(evidence.initial_watch_price_breakouts)||
       (evidence.initial_watch_price_breakouts.length>0?!(allowDatedInternalSwing&&datedInternalSwingValid(watch,evidence)):watch.dated_internal_swing_proof!=null))return 'blocked';
    if(evidence.state==='verified_pre_pivot'&&evidence.prior_breakout_history_complete===true&&
       evidence.reference_lookback_sessions===40&&Number.isInteger(evidence.history_sessions)&&
       evidence.history_sessions===watch.base_sessions+41)return 'verified';
    return 'blocked';
  }
  function dailyChartVolumeValid(a){
    if(a.volume_ratio>0&&a.volume_ratio<=.9)return true;
    const e=a.directional_volume_evidence;
    if(!(a.volume_ratio>.9&&a.volume_ratio<=1&&Math.min(a.obv,a.cmf)>=0)||
       e?.policy!=='directional_volume_9_40_v1')return false;
    const [u,d,pu,pd]=[e.recent_up_count,e.recent_down_count,e.prior_up_count,e.prior_down_count];
    return [u,d,pu,pd].every(Number.isInteger)&&Math.min(u,d)>=3&&u+d<=9&&
      Math.min(pu,pd)>=8&&pu+pd<=40&&Number.isFinite(e.up_ratio)&&e.up_ratio>=1&&
      Number.isFinite(e.down_ratio)&&e.down_ratio>0&&e.down_ratio<=.8;
  }
  function dailyChartHistoryValid(a){
    if(a.history_scope===undefined)return a.history_sessions_available===undefined;
    const n=a.history_sessions_available;
    return Number.isInteger(n)&&n>=a.base_sessions+41&&
      ((a.history_scope==='complete_160_219'&&n>=160&&n<220)||
       (a.history_scope==='canonical_220_plus'&&n>=220&&n<=300));
  }
  function dailyChartGeometryValid(a){
    if(a.geometry_mode===undefined)return a.broad_geometry_evidence===undefined;
    if(a.geometry_mode==='narrow_base')return Number.isFinite(a.base_width_pct)&&a.base_width_pct>0&&a.base_width_pct<=35;
    const e=a.broad_geometry_evidence;
    if(a.geometry_mode!=='broad_heartbeat_base'||e?.policy!=='broad_heartbeat_cap_v1')return false;
    const {base_width_pct:whole,recent60_width_pct:w60,prior40_width_pct:p40,recent20_width_pct:w20,
      first_contact_offset:first,last_contact_offset:last,contact_count:count}=e;
    return [whole,w60,p40,w20].every(Number.isFinite)&&[first,last,count].every(Number.isInteger)&&
      whole>35&&whole<=60&&w60>0&&w60<=25&&w20>0&&w20<=12&&w20<=.70*p40&&
      first>=0&&last>first&&last<a.base_sessions-20&&last-first>=15&&count>=2&&count<=last-first+1&&
      e.min_contact_ratio===.97&&Number.isFinite(e.between_contact_min_low_ratio)&&e.between_contact_min_low_ratio>0&&e.between_contact_min_low_ratio<=.93&&Number.isFinite(a.base_width_pct)&&Math.abs(a.base_width_pct-whole)<=.001&&
      Number.isFinite(a.recent_width_pct)&&Math.abs(a.recent_width_pct-w20)<=.001;
  }
  function chartSessionPolicyValid(payload){
    const stamp=Date.parse(payload?.generated_at);
    return Number.isFinite(stamp)&&(stamp<Date.parse('2026-12-23T15:00:00Z')||
      payload.chart_session_policy==='known_us_core_session_continuity_v1');
  }
  function dailyChartReviewRows(payload,now=Date.now()){
    if(!chartSessionPolicyValid(payload))return [];
    const block=payload?.daily_chart_review;
    if(block?.policy!=='daily_chart_review_v1'||block.captured_at!==payload.generated_at||
       block.probability_calibrated!==false||block.scope!=='rolling_18h_observed_cross_slot'||!Array.isArray(block.rows))return [];
    const seen=new Set();
    return block.rows.filter(a=>{
      const verified=Date.parse(a?.verified_at), session=Date.parse(String(a?.last_session||'')+'T23:59:59Z');
      const finite=['close','pivot','distance_pct','atr_ratio','realized_vol_ratio','volume_ratio','obv','cmf','ma150_slope10_pct','usd_turnover20'].every(k=>Number.isFinite(a?.[k]));
      if(!finite||!dailyChartHistoryValid(a)||!dailyChartGeometryValid(a)||!/^[A-Z0-9.^-]{1,18}$/.test(String(a.ticker??''))||seen.has(a.ticker)||
         a.policy!=='daily_chart_review_v1'||a.status!=='observed'||a.source!=='yahoo:daily_ohlcv'||
         a.research_only!==true||a.probability!==null||a.unbroken_recent_pivot!==true||
         a.same_session_pivot_evidence?.state==='pivot_touched_or_breached'||
         !['small_caps','mid_large_caps'].includes(a.cap_group_index_units)||
         !(verified<=now&&now-verified<18*3600000&&verified<=Date.parse(payload.generated_at))||
         !(session<verified&&now-session<4*86400000)||watchBaseState(a)!=='verified'||
         !(a.close>0&&a.pivot>a.close&&a.distance_pct>0&&a.distance_pct<=8&&
           100*(a.pivot/a.close-1)<=8&&Math.abs(100*(a.pivot/a.close-1)-a.distance_pct)<=.001)||
         ![80,100,120,150,180,220,240].includes(a.base_sessions)||
         !(a.ma150_slope10_pct>0&&a.atr_ratio>0&&a.atr_ratio<=1.1&&a.realized_vol_ratio>0&&a.realized_vol_ratio<=1.1&&Math.min(a.atr_ratio,a.realized_vol_ratio)<=.8)||
         !(dailyChartVolumeValid(a)&&Math.max(a.obv,a.cmf)>=.05&&Math.min(a.obv,a.cmf)>=-.05)||
         a.usd_turnover20<(a.cap_group_index_units==='small_caps'?1000000:5000000))return false;
      seen.add(a.ticker);return true;
    }).map(a=>({ticker:a.ticker,evaluable:true,last_session:a.last_session,first_rejection:a.first_rejection,anticipatory_base:a}));
  }
  function geometryWatchExpiry(row,dailyVerified=row?.verified_daily_geometry_view===true){
    const stamp=Date.parse(row?.verified_at);
    if(!Number.isFinite(stamp))return NaN;
    const day=new Date(stamp).toISOString().slice(0,10),midnight=Date.parse(day+'T00:00:00Z');
    let expiry=stamp+6*3600000;
    // A verified, complete daily US census may be collected at UTC midnight.
    // Its previous-close first reclaim/approach is still a dated observation
    // before the next 09:30 New York cash opening. Do not apply a six-hour
    // rotating-slot TTL that can erase it before the user even wakes up.
    // Keep follow-ups, pending MM50, ordinary slots and unknown venues on
    // their existing expiry; later re-observation still vetoes the row.
    const c=row?.structural_cycle_context,timing=geometryWatchTiming(row);
    if(dailyVerified&&(timing==='approach'||timing==='first_close')&&initialCycleVerified(row)&&
       c.provider_currency==='USD'&&['NYQ','ASE','PCX','NMS','NGM','NCM','BTS'].includes(c.provider_exchange)){
      const halfDay=new Date(midnight+12*3600000);
      const parts=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(halfDay);
      const hour=Number(parts.find(p=>p.type==='hour')?.value),minute=Number(parts.find(p=>p.type==='minute')?.value);
      if(Number.isInteger(hour)&&Number.isInteger(minute)){
        const opening=midnight+(9*60+30+12*60-hour*60-minute)*60000;
        if(stamp<opening)expiry=Math.max(expiry,opening);
      }
    }
    return Math.min(expiry,midnight+86400000);
  }
  function dailyPartitionCount(n){
    return Number.isSafeInteger(n)&&n>=1&&n<=4000?Math.max(4,Math.ceil(n/500)):0;
  }
  function validDailyGeometry(payload){
    const c=payload?.coverage,stamps=payload?.partition_captured_at;
    return chartSessionPolicyValid(payload)&&payload?.schema==='vestra_heartbeat_geometry_watch_daily_v1'&&typeof payload.generated_at==='string'&&payload.publication_membership_reverified===true&&/^[a-f0-9]{64}$/.test(payload.publication_index_sha256??'')&&
      /^[a-f0-9]{40}$/.test(payload.source_commit??'')&&/^[a-f0-9]{64}$/.test(payload.source_index_sha256??'')&&
      /^[a-f0-9]{64}$/.test(payload.eligible_ticker_set_sha256??'')&&c?.all_partitions_verified===true&&
      [c.eligible,c.attempted,c.distinct,c.with_ohlcv,c.daily_chart_evaluable].every(Number.isInteger)&&
      c.eligible>0&&c.eligible===c.attempted&&c.eligible===c.distinct&&
      c.daily_chart_evaluable>=.75*c.eligible&&c.daily_chart_evaluable<=c.with_ohlcv&&c.with_ohlcv<=c.eligible&&
      Array.isArray(stamps)&&dailyPartitionCount(c.eligible)>0&&stamps.length===dailyPartitionCount(c.eligible)&&stamps.every(t=>typeof t==='string'&&Number.isFinite(Date.parse(t)))&&
      Math.max(...stamps.map(Date.parse))===Date.parse(payload.generated_at)&&
      Math.max(...stamps.map(Date.parse))-Math.min(...stamps.map(Date.parse))<=15*60000&&
      stamps.every(t=>t.slice(0,10)===payload.generated_at.slice(0,10));
  }
  function geometryWatchTiming(row){
    if(row?.stage==='approaching_sma150')return 'approach';
    const age=row?.sma150_cross_age_sessions;
    if(row?.stage==='fresh_sma150_reclaim'&&Number.isInteger(age)&&age>=0&&age<=9)return age===0?'first_close':'follow_up';
    return null;
  }
  const CYCLE_REQUIRED_FROM=Date.parse('2026-12-25T00:00:00Z'),CYCLE_POLICY='heartbeat_prior_cycle_v2';
  function initialCycleVerified(a){
    const c=a?.structural_cycle_context,p=a?.watch_base_evidence,id=a?.canonical_identity;
    return c?.policy===CYCLE_POLICY&&['no_elevated_prior_breakout','reset_observed'].includes(c.state)&&
      c.anchor_verified===true&&c.anchor_sha256===p?.closed_bar_sha256&&c.ticker===a.ticker&&
      c.base_start_session===p?.base_start_session&&c.last_session===a.last_session&&
      c.provider_currency===id?.currency&&typeof c.provider_exchange==='string'&&!!c.provider_exchange&&c.provider_instrument_type==='EQUITY'&&
      c.lookback_sessions===252&&c.prebase_search_sessions===504&&c.follow_through_sessions===60&&c.reset_sessions===80&&c.follow_retest_window_sessions===80&&
      Number.isInteger(c.context_sessions)&&c.context_sessions>=756+a.base_sessions&&/^[a-f0-9]{64}$/.test(c.context_sha256??'')&&
      c.prior_breakout==null&&(c.state!=='reset_observed'||(typeof c.reset_evidence?.reset_end_session==='string'&&c.reset_evidence.reset_end_session<c.base_start_session));
  }
  function dailyGeometryStatus(attempt,daily,now=Date.now(),slot=null){
    const sameDay=stamp=>Number.isFinite(stamp)&&stamp<=now&&
      new Date(stamp).toISOString().slice(0,10)===new Date(now).toISOString().slice(0,10);
    const complete=Date.parse(daily?.generated_at),stamp=Date.parse(attempt?.generated_at),c=attempt?.coverage;
    const validComplete=validDailyGeometry(daily)&&sameDay(complete);
    const incomplete=attempt?.schema==='vestra_heartbeat_geometry_attempt_v1'&&attempt.status==='incomplete_chart_coverage'&&
      attempt.source_index_reverified===true&&sameDay(stamp)&&/^[a-f0-9]{40}$/.test(attempt.source_commit??'')&&
      /^[a-f0-9]{64}$/.test(attempt.source_index_sha256??'')&&/^[a-f0-9]{64}$/.test(attempt.eligible_ticker_set_sha256??'')&&
      c?.all_partitions_verified===true&&[c.eligible,c.attempted,c.distinct,c.with_ohlcv,c.daily_chart_evaluable].every(Number.isSafeInteger)&&
      c.eligible>0&&c.eligible===c.attempted&&c.eligible===c.distinct&&c.daily_chart_evaluable>=0&&
      c.daily_chart_evaluable<.75*c.eligible&&c.daily_chart_evaluable<=c.with_ohlcv&&c.with_ohlcv<=c.eligible&&
      Array.isArray(attempt.partition_captured_at)&&dailyPartitionCount(c.eligible)>0&&attempt.partition_captured_at.length===dailyPartitionCount(c.eligible)&&
      attempt.partition_captured_at.every(t=>sameDay(Date.parse(t)))&&
      Math.max(...attempt.partition_captured_at.map(Date.parse))===stamp&&
      stamp-Math.min(...attempt.partition_captured_at.map(Date.parse))<=15*60000;
    if(daily?.schema==='vestra_heartbeat_geometry_watch_daily_v1'&&sameDay(complete)&&
        !chartSessionPolicyValid(daily)&&(!incomplete||complete>=stamp))return {
      incomplete:true,text:'Rastreio recente sem confirmação da sessão de fecho. Dados insuficientes para concluir que não há candidatos.'};
    if(incomplete&&(!validComplete||stamp>complete)){
      const census=attempt.chart_session_integrity_counts;
      const missing=census?.known_us_sessions_incomplete;
      const verifiedMissing=chartSessionPolicyValid(attempt)&&census&&
        Object.values(census).every(v=>Number.isSafeInteger(v)&&v>=0)&&
        Object.values(census).reduce((a,b)=>a+b,0)===c.attempted&&
        Number.isSafeInteger(missing)&&missing>0&&missing<=c.eligible-c.daily_chart_evaluable;
      return {incomplete:true,text:'Rastreio diário incompleto · '+c.daily_chart_evaluable+'/'+c.eligible+
        ' gráficos avaliáveis às '+new Date(stamp).toLocaleTimeString('pt-PT',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Lisbon'})+
        (verifiedMissing?'. '+missing+' históricos com sessões americanas em falta':'')+
        '. Dados insuficientes para concluir que não há candidatos.'};
    }
    if(validComplete&&complete>=CYCLE_REQUIRED_FROM&&daily.heartbeat_geometry_first_watch?.structural_cycle_policy!==CYCLE_POLICY)
      return {incomplete:true,text:'A revalidar o ciclo histórico das empresas. A base recente não basta para confirmar um pré-breakout.'};
    if(validComplete&&Array.isArray(daily.heartbeat_geometry_first_watch?.rows)&&
       daily.heartbeat_geometry_first_watch.captured_at===daily.generated_at&&
       daily.heartbeat_geometry_first_watch.probability_calibrated===false&&
       daily.heartbeat_geometry_first_watch.policy==='heartbeat_geometry_first_watch_v1'){
      const published=geometryWatchRows(daily,complete),rows=combineGeometryWatch(slot,daily,now);
      if(!rows.some(r=>geometryWatchTiming(r)!=='follow_up')&&
         (daily.heartbeat_geometry_first_watch.fresh_verified_count===0&&daily.heartbeat_geometry_first_watch.rows.length===0||published.length===daily.heartbeat_geometry_first_watch.rows.length&&published.length>0))return {
        incomplete:false,text:'Rastreio diário concluído · '+daily.coverage.daily_chart_evaluable+'/'+daily.coverage.eligible+
          ' gráficos avaliáveis. Sem aproximações ou primeiros fechos elegíveis nesta lista.'+(rows.length?' '+rows.length+' em seguimento no Mercado.':'')};
    }
    // An older complete census is still evidence of what was actually checked,
    // not evidence that the present market contains no candidates. Keep the
    // pending status distinct from a failed current attempt and from old rows.
    if(validDailyGeometry(daily)&&Number.isFinite(complete)&&complete<=now&&!sameDay(complete)){
      const date=new Date(complete).toLocaleDateString('pt-PT',{day:'2-digit',month:'2-digit',year:'numeric',timeZone:'Europe/Lisbon'});
      return {incomplete:false,pending:true,censusDate:date,evaluable:daily.coverage.daily_chart_evaluable,eligible:daily.coverage.eligible,text:'Nova avaliação integral pendente · última leitura '+date+' · '+
        daily.coverage.daily_chart_evaluable+'/'+daily.coverage.eligible+' gráficos avaliáveis nessa leitura.'};
    }
    return null;
  }
  function geometryWatchRows(payload,now=Date.now(),pending=false){
    if(!chartSessionPolicyValid(payload))return [];
    const daily=payload?.schema==='vestra_heartbeat_geometry_watch_daily_v1';
    if(daily&&!validDailyGeometry(payload))return [];
    const block=payload?.heartbeat_geometry_first_watch;
    if(block?.policy!=='heartbeat_geometry_first_watch_v1'||block.captured_at!==payload.generated_at||
       block.probability_calibrated!==false||block.scope!=='observed_recent_same_day_research_only'||!Array.isArray(block.rows))return [];
    const seen=new Set(),publication=Date.parse(payload.generated_at);
    if(!Number.isFinite(publication)||publication>now||
       (publication>=CYCLE_REQUIRED_FROM&&block.structural_cycle_policy!==CYCLE_POLICY))return [];
    return block.rows.filter(a=>{
      const stamp=Date.parse(a?.verified_at),session=Date.parse(String(a?.last_session||'')+'T23:59:59Z');
      const id=a?.canonical_identity,m=a?.maturity,i=a?.same_session_pivot_evidence;
      if(a?.policy!=='heartbeat_geometry_first_research_v1'||a.research_only!==true||a.probability!==null||
         a.unbroken_recent_pivot!==true||a.source!=='yahoo:daily_ohlcv'||!dailyChartHistoryValid(a)||
         !dailyChartGeometryValid(a)||watchBaseState(a,true)!=='verified'||
         (publication>=CYCLE_REQUIRED_FROM&&!initialCycleVerified(a))||
         !/^[A-Z0-9.^-]{1,18}$/.test(String(a.ticker??''))||seen.has(a.ticker)||
         !(stamp<=publication&&now<geometryWatchExpiry(a,daily&&!pending)&&session<stamp&&now-session<4*86400000)||
         id?.ticker!==a.ticker||id.quote_type!=='EQUITY'||typeof id.name!=='string'||!id.name||
         typeof id.currency!=='string'||!id.currency||a.quote_identity_verified!==true||a.liquidity_floor_met!==true||
         !['mid_large_caps','small_caps'].includes(a.cap_group_index_units)||
         ![a.close,a.pivot,a.ma150,a.distance_pct,a.ma150_distance_pct,a.ma50_slope5_pct,a.ma150_slope10_pct,a.usd_turnover20].every(Number.isFinite)||
         !(a.pivot>a.close&&a.close>0&&a.ma150>0&&a.distance_pct>0&&(pending?(a.ma50_slope5_pct<0&&Number.isFinite(a.prior_ma50_slope5_pct)&&a.prior_ma50_slope5_pct<a.ma50_slope5_pct):a.ma50_slope5_pct>0)&&
           Math.abs(100*(a.pivot/a.close-1)-a.distance_pct)<=.001&&
           Math.abs(100*(a.close/a.ma150-1)-a.ma150_distance_pct)<=.001&&
           a.usd_turnover20>=(a.cap_group_index_units==='small_caps'?1000000:5000000))||
         !Number.isInteger(a.heartbeat_turns)||a.heartbeat_turns<3||
         !((a.ma150_slope10_pct>0&&m?.ma150_rising===true)||(Number.isFinite(a.prior_ma150_slope10_pct)&&
           a.ma150_slope10_pct>a.prior_ma150_slope10_pct&&m?.ma150_improving===true))||
         m?.fresh_transition!==true||m?.ma50_rising!==(pending?false:true))return false;
      const day=new Date(stamp).toISOString().slice(0,10);
      if(daily&&(!Number.isInteger(a.daily_partition)||a.daily_partition<0||a.daily_partition>=payload.partition_captured_at.length||
         a.verified_at!==payload.partition_captured_at[a.daily_partition]))return false;
      if(i?.session!==day)return false;
      if(i.state==='observed_below_pivot'){
        if(!Number.isFinite(i.adjusted_high)||!Number.isFinite(i.adjusted_close)||
           !(i.adjusted_high>=i.adjusted_close&&i.adjusted_close>0&&i.adjusted_high<a.pivot))return false;
      }else if(i.state!=='unverified'||(!daily&&stamp!==publication))return false;
      const distance=a.ma150_distance_pct;
      if(a.stage==='approaching_sma150'){
        if(!(distance>=-5&&distance<0&&Number.isFinite(a.prior_ma150_distance_pct)&&distance>a.prior_ma150_distance_pct))return false;
      }else if(a.stage!=='fresh_sma150_reclaim'||!(distance>0&&distance<=5)||
        !Number.isInteger(a.sma150_cross_age_sessions)||a.sma150_cross_age_sessions<0||a.sma150_cross_age_sessions>9)return false;
      if(pending? (geometryWatchTiming(a)==='approach'||geometryWatchTiming(a)==='first_close'):a.watch_kind==='compression_and_accumulation'){
        if(![a.atr_ratio,a.realized_vol_ratio,a.obv,a.cmf].every(Number.isFinite)||
           !(a.atr_ratio>0&&a.atr_ratio<=1.1&&a.realized_vol_ratio>0&&a.realized_vol_ratio<=1.1&&
             Math.min(a.atr_ratio,a.realized_vol_ratio)<=.8&&Math.max(a.obv,a.cmf)>=.05&&Math.min(a.obv,a.cmf)>=-.05)||
           m.volatility_contracting!==true||m.accumulation!==true)return false;
      }else if(!pending&&a.watch_kind==='reclaim_with_seller_contraction'&&a.stage==='fresh_sma150_reclaim'){
        const d=a.directional_volume_evidence;
        if(d?.policy!=='directional_volume_9_40_v1')return false;
        const [u,v,pu,pv]=[d.recent_up_count,d.recent_down_count,d.prior_up_count,d.prior_down_count];
        if(![u,v,pu,pv].every(Number.isInteger)||Math.min(u,v)<3||u+v>9||Math.min(pu,pv)<8||pu+pv>40||
           !Number.isFinite(d.up_ratio)||d.up_ratio<1||!Number.isFinite(d.down_ratio)||d.down_ratio<=0||d.down_ratio>.8)return false;
      }else return false;
      seen.add(a.ticker);return true;
    }).map(a=>({...a,verified_daily_geometry_view:daily&&!pending}));
  }
  // Separate, non-eligible near miss. Only the exact immutable archive of
  // the complete daily publication can supply it; no positive-slope forgery.
  function pendingMA50Rows(slot,daily,archive,attempt,now=Date.now()){
    if(!validDailyGeometry(daily)||dailyGeometryStatus(attempt,daily,now,slot)?.incomplete||
       archive?.schema!=='vestra_daily_geometry_transition_archive_v1'||
       archive.scope!=='complete_same_daily_run_near_transition_cases'||
       archive.policy!=='daily_geometry_transition_capture_v1'||
       archive.selection_input_policy!=='complete_geometry_selection_input_v1'||
       archive.research_only!==true||archive.probability_calibrated!==false||
       archive.publication_membership_reverified!==true||!Array.isArray(archive.rows)||
       !['generated_at','source_commit','source_index_sha256','eligible_ticker_set_sha256','publication_index_sha256','chart_session_policy'].every(k=>archive[k]===daily[k])||
       !['eligible','attempted','distinct','with_ohlcv','daily_chart_evaluable','all_partitions_verified'].every(k=>archive.coverage?.[k]===daily.coverage[k])||
       !Array.isArray(archive.partition_captured_at)||archive.partition_captured_at.length!==daily.partition_captured_at.length||
       !archive.partition_captured_at.every((x,i)=>x===daily.partition_captured_at[i]))return [];
    const repeated=new Set(),seen=new Set();
    for(const r of archive.rows){if(seen.has(r?.ticker))repeated.add(r?.ticker);seen.add(r?.ticker);}
    const attempted=new Set((Array.isArray(slot?.research_observations?.rows)?slot.research_observations.rows:[]).map(r=>r?.ticker));
    const hash=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
    const candidates=archive.rows.filter(r=>{
      const a=r?.initial,q=r?.provider_quote,id=r?.canonical_identity,p=r?.selection_input;
      return /^[A-Z0-9.^-]{1,18}$/.test(String(r?.ticker??''))&&r?.arm==='control'&&r.displayed===false&&r.watch_qualified===false&&
        r.quote_verified===true&&r.liquidity_verified===true&&id?.ticker===r.ticker&&a?.ticker===r.ticker&&
        q?.symbol===r.ticker&&q.currency===id.currency&&q.instrumentType==='EQUITY'&&typeof q.exchangeName==='string'&&!!q.exchangeName&&
        !repeated.has(r.ticker)&&!(Date.parse(slot?.generated_at)>Date.parse(a.verified_at)&&attempted.has(r.ticker))&&
        p?.policy==='complete_geometry_selection_input_v1'&&p.last_session===a.last_session&&p.sessions===a.history_sessions_available&&
        ['date','close','high','low','volume'].every(k=>hash(p.field_sha256?.[k]));
    }).map(r=>({...r.initial,daily_partition:r.daily_partition,canonical_identity:r.canonical_identity,
         quote_identity_verified:true,liquidity_floor_met:true,usd_turnover20:r.usd_turnover20}));
    const block={...daily.heartbeat_geometry_first_watch,rows:candidates};
    return geometryWatchRows({...daily,heartbeat_geometry_first_watch:block},now,true)
      .sort((a,b)=>Math.abs(a.ma50_slope5_pct)-Math.abs(b.ma50_slope5_pct)||a.ticker.localeCompare(b.ticker)).slice(0,4);
  }
  function geometryWatchLabel(a){
    return a.stage==='fresh_sma150_reclaim'?(a.sma150_cross_age_sessions===0?'Primeiro fecho acima da MM150':'MM150 recuperada há '+a.sma150_cross_age_sessions+' sessões'):'A aproximar-se da MM150';
  }
  function geometryWatchCondition(a){
    const trend=a.ma150_slope10_pct>0?'MM150 ascendente':'MM150 ainda descendente, a melhorar';
    const prior=a.prior_ma50_slope5_pct,current=a.ma50_slope5_pct;
    // The historical feed did not capture the prior five-session slope.
    // Unknown must never be shown as an observed negative-to-positive turn.
    const turn=Number.isFinite(prior)&&Number.isFinite(current)&&current>0
      ?prior<=0?'Inflexão recente da MM50':'MM50 ascendente nos dois períodos'
      :'Inflexão da MM50 por verificar';
    return turn+' · '+trend+(a.dated_internal_swing_proof?' · Oscilações internas de 20 sessões, resistência anterior intacta':'')+' · '+(a.watch_kind==='compression_and_accumulation'?'Compressão e acumulação observadas · '+(a.maturity?.volume_drying_or_seller_asymmetry===true?'volume favorável':'volume por confirmar'):'Pressão vendedora em redução · acumulação/compressão por confirmar');
  }
  function combineGeometryWatch(slot,daily,now=Date.now()){
    const ordinary=geometryWatchRows(slot,now);
    if(!validDailyGeometry(daily))return ordinary;
    const complete=Date.parse(daily.generated_at),slotTime=Date.parse(slot?.generated_at);
    if(!Number.isFinite(complete)||complete>now)return ordinary;
    const attempted=new Set(Array.isArray(slot?.research_observations?.rows)?
      slot.research_observations.rows.map(r=>r?.ticker):[]);
    // A complete daily scan supersedes older rotating observations. A later
    // slot re-observation (also a rejection/unavailable read) vetoes its old row.
    const rows=new Map();
    for(const row of geometryWatchRows(daily,now)){
      if(!(slotTime>Date.parse(row.verified_at)&&attempted.has(row.ticker)))rows.set(row.ticker,row);
    }
    for(const row of ordinary){
      if(Date.parse(row.verified_at)>complete)rows.set(row.ticker,row);
    }
    const rank=a=>a.watch_kind==='compression_and_accumulation'?0:1;
    const timing=a=>geometryWatchTiming(a)==='follow_up'?1:0;
    return [...rows.values()].sort((a,b)=>timing(a)-timing(b)||rank(a)-rank(b)||Math.abs(a.ma150_distance_pct)-Math.abs(b.ma150_distance_pct)||
      a.distance_pct-b.distance_pct||a.ticker.localeCompare(b.ticker));
  }
  const LOCAL_BASE_POLICY='heartbeat_local_base_preparation_v1';
  function localBaseRowValid(r,publication,now){
    const s=r?.stage_evidence,l=r?.local_base_evidence,c=r?.long_context,id=r?.canonical_identity,q=r?.provider_quote,i=r?.same_session_pivot_evidence;
    const day=x=>new Date(x).toISOString().slice(0,10),stamp=Date.parse(r?.verified_at),read=Date.parse(r?.source_read_at);
    if(!Number.isFinite(stamp)||!Number.isFinite(read)||!Number.isFinite(publication)||stamp>publication||stamp>read||read>now||day(stamp)!==day(now)||day(read)!==day(stamp))return false;
    const hash=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
    const finite=(...x)=>x.every(Number.isFinite);
    const f=s?.features;
    if(r?.policy!==LOCAL_BASE_POLICY||r.research_only!==true||r.no_eligibility_effect!==true||r.probability_calibrated!==false||
       !['frozen_original','independent_long_response'].includes(r.basis)||! /^[A-Z0-9.^-]{1,18}$/.test(String(r.ticker??''))||
       id?.ticker!==r.ticker||id.quote_type!=='EQUITY'||typeof id.name!=='string'||!id.name||
       q?.symbol!==r.ticker||q.currency!==id.currency||q.instrumentType!=='EQUITY'||!q.exchangeName||
       !((r.session_integrity==='known_us_sessions_complete'&&q.currency==='USD'&&['NYQ','ASE','PCX','NMS','NGM','NCM'].includes(q.exchangeName))||
         (r.session_integrity==='known_bme_sessions_complete'&&q.currency==='EUR'&&q.exchangeName==='MCE'))||
       !['small_caps','mid_large_caps'].includes(r.cap_group_index_units)||!finite(r.usd_turnover20)||r.usd_turnover20<(r.cap_group_index_units==='small_caps'?1000000:5000000)||
       s?.policy!=='heartbeat_early_cycle_stage_research_v1'||s.status!=='observed_stage'||!['approach','synchronized_reclaim'].includes(s.stage)||
       s.research_only!==true||s.no_eligibility_effect!==true||s.probability_calibrated!==false||
       !hash(s.anchor_sha256)||l?.policy!==LOCAL_BASE_POLICY||l.stage_anchor_sha256!==s.anchor_sha256||!hash(l.local_anchor_sha256)||
       c?.policy!==CYCLE_POLICY||c.anchor_verified!==true||c.anchor_sha256!==s.anchor_sha256||c.initial_cycle_context_state!=='initial_context_observed'||
       !['no_elevated_prior_breakout','reset_observed'].includes(c.state)||!['no_confirmed_inner_breakout','reset_observed'].includes(c.inner_cycle_context?.state)||
       c.base_start_session!==s.base_start_session||c.last_session!==s.last_session||c.inner_cycle_context?.first_transition_session!==s.first_transition_session||
       c.inner_cycle_context?.base_start_session!==s.base_start_session||c.inner_cycle_context?.last_session!==s.last_session||
       !hash(c.context_sha256)||!Number.isInteger(c.context_sessions)||!Number.isInteger(s.anchor_sessions)||c.context_sessions<756+s.anchor_sessions||
       c.follow_retest_window_sessions!==80||c.lookback_sessions!==252||c.prebase_search_sessions!==504||c.follow_through_sessions!==60||c.reset_sessions!==80||
       l.last_session!==r.last_session||s.last_session!==r.last_session||!/^\d{4}-\d{2}-\d{2}$/.test(r.last_session)||r.last_session>=day(stamp)||now-Date.parse(r.last_session+'T23:59:59Z')>=4*86400000||
       l.first_transition_session!==s.first_transition_session||!(s.base_start_session<=l.start_session&&l.start_session<=l.cap_session&&l.cap_session<=l.pretransition_end&&l.pretransition_end<l.first_transition_session&&l.first_transition_session<=r.last_session)||
       ![80,100,120,150,180,220,240].includes(l.span)||!Number.isInteger(l.local_anchor_sessions)||l.local_anchor_sessions<l.span+1||l.local_anchor_sessions>l.span+19||
       !finite(l.pivot,l.floor,l.close,l.width_pct,l.gap_pct,l.position,l.median_span_pct,l.between_contact_min_low_ratio,s.price,s.prior_high_cap,s.ma150,s.ma50_slope5_pct,s.ma50_slope_before_actual_turn,s.ma150_slope10_pct,s.ma150_previous_slope10_pct,s.ma150_distance_pct,f?.atr14_to_prior46,f?.realized_vol10_to_vol40,f?.normalized_obv_change20,f?.chaikin_money_flow20)||
       !(s.prior_high_cap>=l.pivot&&l.pivot>l.close&&l.close>l.floor&&l.floor>0&&l.close===s.price&&l.cap_intact_since_transition===true&&l.gap_pct>0&&l.gap_pct<=12&&l.width_pct>0&&l.width_pct<=35&&l.position>=.70&&l.position<1&&l.between_contact_min_low_ratio>0&&l.between_contact_min_low_ratio<=.93)||
       Math.abs(l.gap_pct-100*(l.pivot/l.close-1))>1e-6||Math.abs(l.width_pct-100*(l.pivot/l.floor-1))>1e-6||Math.abs(l.position-(l.close-l.floor)/(l.pivot-l.floor))>1e-6||
       !Number.isInteger(l.contacts)||l.contacts<2||!Number.isInteger(l.turns)||l.turns<3||!Number.isInteger(l.first_contact_offset)||!Number.isInteger(l.last_contact_offset)||l.first_contact_offset<0||l.last_contact_offset>=l.span||l.last_contact_offset-l.first_contact_offset<15||l.contacts>l.last_contact_offset-l.first_contact_offset+1||
       !Array.isArray(l.quarterly_medians)||l.quarterly_medians.length!==4||!finite(...l.quarterly_medians)||Math.min(...l.quarterly_medians)<=0||
       Math.abs(l.median_span_pct-100*(Math.max(...l.quarterly_medians)/Math.min(...l.quarterly_medians)-1))>1e-6||
       !(s.ma150>0&&s.ma50_slope5_pct>0&&s.ma50_slope_before_actual_turn<=0&&(s.ma150_slope10_pct>0||s.ma150_slope10_pct>s.ma150_previous_slope10_pct))||
       Math.abs(s.ma150_distance_pct-100*(s.price/s.ma150-1))>1e-6||
       !(f.atr14_to_prior46>0&&f.atr14_to_prior46<=1.1&&f.realized_vol10_to_vol40>0&&f.realized_vol10_to_vol40<=1.1&&Math.min(f.atr14_to_prior46,f.realized_vol10_to_vol40)<=.8&&Math.max(f.normalized_obv_change20,f.chaikin_money_flow20)>=.05&&Math.min(f.normalized_obv_change20,f.chaikin_money_flow20)>=-.05)||
       !Number.isInteger(s.ma50_turn_age_sessions)||s.ma50_turn_age_sessions<0||s.ma50_turn_age_sessions>18||
       i?.session!==day(stamp)||!['observed_below_pivot','unverified'].includes(i.state))return false;
    if(s.stage==='approach'){
      if(!(s.ma150_distance_pct>=-5&&s.ma150_distance_pct<0&&s.ma50_turn_age_sessions<=9&&s.reclaim_age_sessions==null&&s.first_transition_session===s.first_ma50_turn_session))return false;
    }else if(!(s.ma150_distance_pct>0&&Number.isInteger(s.reclaim_age_sessions)&&s.reclaim_age_sessions>=0&&s.reclaim_age_sessions<=9&&Math.abs(s.reclaim_age_sessions-s.ma50_turn_age_sessions)<=9&&s.first_transition_session===[s.first_ma50_turn_session,s.first_sma150_reclaim_session].sort()[0]))return false;
    return i.state!=='observed_below_pivot'||(finite(i.adjusted_close,i.adjusted_high)&&0<i.adjusted_close&&i.adjusted_close<=i.adjusted_high&&i.adjusted_high<l.pivot);
  }
  // The archival view is limited to verified US/BME cash sessions. Do not
  // infer closures from provider candles or a weekend without the prior session.
  // Official cash-market schedules, bounded to 2026–27:
  // https://www.nyse.com/trade/hours-calendars
  // https://www.nasdaq.com/market-activity/stock-market-holiday-schedule
  // https://www.bolsasymercados.es/en/bme-exchange/trading/trading-calendar.html
  const CLOSED_VIEW_US=new Set('2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25 2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24'.split(' '));
  const CLOSED_VIEW_BME=new Set('2026-01-01 2026-04-03 2026-04-06 2026-05-01 2026-12-25 2027-01-01 2027-03-26 2027-03-29'.split(' '));
  function localBaseClosedDays(row,now){
    const q=row?.provider_quote,closed=row?.session_integrity==='known_us_sessions_complete'&&q?.currency==='USD'&&['NYQ','ASE','PCX','NMS','NGM','NCM'].includes(q.exchangeName)?CLOSED_VIEW_US:
      row?.session_integrity==='known_bme_sessions_complete'&&q?.currency==='EUR'&&q.exchangeName==='MCE'?CLOSED_VIEW_BME:null;
    const day=86400000,t0=Date.parse(row?.last_session+'T00:00:00Z'),today=Math.floor(now/day)*day;
    if(!closed||!Number.isFinite(t0)||!Number.isFinite(today)||t0<Date.parse('2026-01-01T00:00:00Z')||
       today>=Date.parse('2028-01-01T00:00:00Z')||today<=t0||today-t0>3*day)return false;
    const nonSession=t=>{const d=new Date(t);return [0,6].includes(d.getUTCDay())||closed.has(d.toISOString().slice(0,10));};
    if(nonSession(t0))return false;
    for(let t=t0+day;t<=today;t+=day)if(!nonSession(t))return false;
    return true;
  }
  function localBaseArchiveValid(row,publication,now){
    // Independent long-history evidence can finish after the partition census.
    // Reconstruct validation only once both timestamps existed, never on a
    // future clock, and preserve the original same-day and session checks.
    const replay=Math.max(publication,Date.parse(row?.source_read_at));
    return Number.isFinite(replay)&&replay<=now&&localBaseClosedDays(row,now)&&localBaseRowValid(row,publication,replay);
  }
  function localBaseRows(slot,daily,attempt,now=Date.now()){
    if(!validDailyGeometry(daily)||dailyGeometryStatus(attempt,daily,now,slot)?.incomplete)return [];
    const block=daily.heartbeat_local_base_watch,complete=Date.parse(daily.generated_at);
    const validBlock=(b,p)=>b?.policy===LOCAL_BASE_POLICY&&b.scope==='observed_recent_same_day_research_only'&&b.captured_at===p.generated_at&&
      b.research_only===true&&b.no_eligibility_effect===true&&b.probability_calibrated===false&&Array.isArray(b.rows);
    if(!validBlock(block,daily)||block.rows.length>4||complete>now)return [];
    const attempted=new Set((Array.isArray(slot?.research_observations?.rows)?slot.research_observations.rows:[]).map(r=>r?.ticker));
    const ordinary=slot?.heartbeat_local_base_watch,slotTime=Date.parse(slot?.generated_at);
    const seen=new Set(),out=[];
    for(const row of block.rows){
      if(seen.has(row?.ticker)||!Number.isInteger(row?.daily_partition)||row.daily_partition<0||row.daily_partition>=daily.partition_captured_at.length||
         row.verified_at!==daily.partition_captured_at[row.daily_partition])continue;
      const live=localBaseRowValid(row,complete,now);
      // A closed-market archived view is not a new verification or a signal.
      // Validate the original capture at its actual publication time; never
      // carry beyond a new scheduled trading date or a later failed recheck.
      const archived=!live&&localBaseArchiveValid(row,complete,now);
      if(!live&&!archived)continue;
      let current=row;
      if(slotTime>Date.parse(row.verified_at)&&attempted.has(row.ticker)){
        if(!chartSessionPolicyValid(slot)||!validBlock(ordinary,slot))continue;
        const fresh=ordinary.rows.find(x=>x.ticker===row.ticker);
        if(!fresh||slotTime>now||fresh.verified_at!==slot.generated_at||!(localBaseRowValid(fresh,slotTime,now)||
           (archived&&localBaseArchiveValid(fresh,slotTime,now)&&fresh.last_session===row.last_session))||
           !['ticker','name','currency','quote_type'].every(k=>fresh.canonical_identity[k]===row.canonical_identity[k]))continue;
        current=fresh;
      }
      seen.add(row.ticker);out.push(archived?{...current,closed_market_archive:true}:current);
    }
    return out.sort((a,b)=>a.local_base_evidence.gap_pct-b.local_base_evidence.gap_pct||a.local_base_evidence.median_span_pct-b.local_base_evidence.median_span_pct||a.ticker.localeCompare(b.ticker));
  }
  function localBaseCondition(row){
    const s=row.stage_evidence,l=row.local_base_evidence;
    return (row.closed_market_archive?'Última observação · mercado sem nova sessão · ':'')+'Base de '+l.span+' sessões · MM50 a subir · '+(s.ma150_slope10_pct>0?'MM150 ascendente':'MM150 ainda descendente, a melhorar')+' · Compressão e acumulação observadas';
  }
  globalThis.VestraHeartbeatGeometryWatch=Object.freeze({rows:(payload,now)=>geometryWatchRows(payload,now),pendingMA50:pendingMA50Rows,localBase:localBaseRows,localBaseCondition,combine:combineGeometryWatch,expiry:geometryWatchExpiry,label:geometryWatchLabel,condition:geometryWatchCondition,status:dailyGeometryStatus,timing:geometryWatchTiming});
  globalThis.VestraDailyChartReview = Object.freeze({rows:dailyChartReviewRows});
  globalThis.VestraHeartbeatTransition = Object.freeze({verified,rank,publicationValid:chartSessionPolicyValid});
})();
