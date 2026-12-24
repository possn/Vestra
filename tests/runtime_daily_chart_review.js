const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const window={};
const context=vm.createContext({document:{readyState:'loading',addEventListener(){}},window,console,Date});
vm.runInContext(fs.readFileSync('vestra-heartbeat-transition.js','utf8'),context);
vm.runInContext(fs.readFileSync('market-opportunities.js','utf8'),context);
const get=window.VestraMarketOpportunities.dailyChartReviewRows;
const now=Date.parse('2026-12-22T12:00:00Z');
const stamp='2026-12-22T09:00:00Z';
const a={ticker:'TEST',policy:'daily_chart_review_v1',status:'observed',source:'yahoo:daily_ohlcv',
research_only:true,probability:null,unbroken_recent_pivot:true,cap_group_index_units:'small_caps',
verified_at:stamp,last_session:'2026-12-21',close:100,pivot:104,distance_pct:4,base_sessions:100,
atr_ratio:.75,realized_vol_ratio:.8,volume_ratio:.7,obv:.15,cmf:.08,ma150_slope10_pct:.5,usd_turnover20:2e6,
watch_base_evidence:{schema:'vestra_watch_pre_pivot_evidence_v1',research_only:true,
basis:'yahoo_auto_adjusted_daily_ohlcv_at_capture',adjusted_close:100,adjusted_pivot:104,observed_session:'2026-12-21',
base_sessions:100,closed_bar_sha256:'a'.repeat(64),confirmed_breakout_sessions:[],initial_watch_lineage_policy:'no_recent_closed_range_break_v1',
initial_watch_price_breakouts:[],state:'verified_pre_pivot',prior_breakout_history_complete:true,reference_lookback_sessions:40,history_sessions:141}};
const feed=rows=>({generated_at:stamp,daily_chart_review:{policy:'daily_chart_review_v1',captured_at:stamp,scope:'rolling_18h_observed_cross_slot',probability_calibrated:false,rows}});
assert.equal(get(feed([a,a]),now).length,1);
for(const patch of [{close:105},{same_session_pivot_evidence:{state:'pivot_touched_or_breached'}},{distance_pct:1},{base_sessions:20},{verified_at:'2026-12-21T12:00:00Z'},{volume_ratio:null},{ma150_slope10_pct:0},{probability:.9},{usd_turnover20:10},{watch_base_evidence:{...a.watch_base_evidence,initial_watch_price_breakouts:[{}]}}])
  assert.equal(get(feed([{...a,...patch}]),now).length,0);
console.log('Daily chart review: fresh, unbroken, evidenced rows only');

assert.equal(context.VestraDailyChartReview.rows(feed([a]),now)[0].ticker,'TEST');

const e={policy:'directional_volume_9_40_v1',recent_up_count:5,recent_down_count:4,prior_up_count:21,prior_down_count:19,up_ratio:1.2,down_ratio:.7};
const alternate={...a,volume_ratio:.97,directional_volume_evidence:e};
assert.equal(get(feed([alternate]),now).length,1);
for(const patch of [{directional_volume_evidence:null},{directional_volume_evidence:{...e,down_ratio:1}},{directional_volume_evidence:{...e,recent_down_count:2}},{volume_ratio:1.01},{cmf:-.01}])
  assert.equal(get(feed([{...alternate,...patch}]),now).length,0);

const short={...a,history_scope:'complete_160_219',history_sessions_available:180};
assert.equal(get(feed([short]),now).length,1);
for(const patch of [{history_sessions_available:159},{history_sessions_available:220},{base_sessions:150},{history_scope:'canonical_220_plus'}])
  assert.equal(get(feed([{...short,...patch}]),now).length,0);

const g={policy:'broad_heartbeat_cap_v1',base_width_pct:48,recent60_width_pct:20,prior40_width_pct:18,recent20_width_pct:8,
 first_contact_offset:2,last_contact_offset:25,contact_count:3,min_contact_ratio:.97,between_contact_min_low_ratio:.90};
const wide={...a,geometry_mode:'broad_heartbeat_base',base_width_pct:48,recent_width_pct:8,broad_geometry_evidence:g};
assert.equal(get(feed([wide]),now).length,1);
for(const patch of [{broad_geometry_evidence:null},{broad_geometry_evidence:{...g,last_contact_offset:10}},{broad_geometry_evidence:{...g,between_contact_min_low_ratio:.99}},{base_width_pct:50}])
  assert.equal(get(feed([{...wide,...patch}]),now).length,0);

const watch=context.VestraHeartbeatGeometryWatch;
const research={...a,policy:'heartbeat_geometry_first_research_v1',stage:'approaching_sma150',
watch_kind:'compression_and_accumulation',ma150:101,ma150_distance_pct:-.9901,prior_ma150_distance_pct:-2,
ma150_slope10_pct:-.2,prior_ma150_slope10_pct:-.4,ma50_slope5_pct:.3,heartbeat_turns:4,
history_scope:'canonical_220_plus',history_sessions_available:252,geometry_mode:'narrow_base',base_width_pct:20,
quote_identity_verified:true,liquidity_floor_met:true,canonical_identity:{ticker:'TEST',name:'Test Company',currency:'USD',quote_type:'EQUITY'},
maturity:{fresh_transition:true,ma50_rising:true,ma150_rising:false,ma150_improving:true,volatility_contracting:true,accumulation:true},
same_session_pivot_evidence:{state:'observed_below_pivot',session:'2026-12-22',adjusted_high:103,adjusted_close:102}};
const geom=rows=>({generated_at:stamp,heartbeat_geometry_first_watch:{policy:'heartbeat_geometry_first_watch_v1',captured_at:stamp,
scope:'observed_recent_same_day_research_only',probability_calibrated:false,rows}});
assert.equal(watch.rows(geom([research,research]),now).length,1);
assert.match(watch.condition(research),/Inflexão da MM50 por verificar/);
for(const prior of [-.3,0,-1e-10]){
  const row={...research,prior_ma50_slope5_pct:prior};
  assert.match(watch.condition(row),/Inflexão recente da MM50/);
  assert.equal(watch.rows(geom([row]),now).length,1);
}
for(const prior of [.1,1e-10,.5]){
  const row={...research,prior_ma50_slope5_pct:prior};
  assert.match(watch.condition(row),/ascendente nos dois períodos/);
  assert.equal(watch.rows(geom([row]),now).length,1);
}
for(const prior of [null,NaN,'-.3',undefined])
  assert.match(watch.condition({...research,prior_ma50_slope5_pct:prior}),/por verificar/);

for(const patch of [{ma50_slope5_pct:-.1},{prior_ma150_slope10_pct:-.1},{quote_identity_verified:false},
  {liquidity_floor_met:null},{probability:.9},{heartbeat_turns:2},{usd_turnover20:10},
  {same_session_pivot_evidence:{...research.same_session_pivot_evidence,adjusted_high:104}},
  {watch_base_evidence:{...a.watch_base_evidence,confirmed_breakout_sessions:['2026-12-03']}}])
 assert.equal(watch.rows(geom([{...research,...patch}]),now).length,0);
assert.equal(watch.rows(geom([research]),Date.parse('2026-12-22T15:00:00Z')).length,0);
const re={...research,stage:'fresh_sma150_reclaim',watch_kind:'reclaim_with_seller_contraction',ma150:99,ma150_distance_pct:1.0101,
sma150_cross_age_sessions:3,directional_volume_evidence:e,maturity:{...research.maturity,accumulation:false}};
assert.equal(watch.rows(geom([re]),now).length,1);
assert.equal(watch.rows(geom([{...re,directional_volume_evidence:{...e,down_ratio:.9}}]),now).length,0);
console.log('Geometry-first watch: exact evidence, both stages, identity, expiry and pivot veto enforced');

const dailyStamps=['2026-12-22T09:00:00Z','2026-12-22T09:01:00Z','2026-12-22T09:02:00Z','2026-12-22T09:03:00Z'];
const dailyPub=dailyStamps[3];
const daily={...geom([{...research,daily_partition:0}]),schema:'vestra_heartbeat_geometry_watch_daily_v1',
  generated_at:dailyPub,source_commit:'b'.repeat(40),source_index_sha256:'c'.repeat(64),eligible_ticker_set_sha256:'d'.repeat(64),
  publication_membership_reverified:true,publication_index_sha256:'e'.repeat(64),
  coverage:{all_partitions_verified:true,eligible:1928,attempted:1928,distinct:1928,with_ohlcv:1926,daily_chart_evaluable:1790},
  partition_captured_at:dailyStamps};
daily.heartbeat_geometry_first_watch.captured_at=dailyPub;
assert.equal(watch.combine({generated_at:'2026-12-22T08:30:00Z'},daily,now).length,1);
assert.equal(watch.combine({generated_at:'2026-12-22T10:00:00Z',research_observations:{rows:[{ticker:'OTHER'}]}},daily,now).length,1);
assert.equal(watch.combine({generated_at:'2026-12-22T10:00:00Z',research_observations:{rows:[{ticker:'TEST',evaluable:false}]}},daily,now).length,0);
assert.equal(watch.combine(null,{...daily,coverage:{...daily.coverage,distinct:1927}},now).length,0);
assert.equal(watch.rows({...daily,heartbeat_geometry_first_watch:{...daily.heartbeat_geometry_first_watch,rows:[{...research,daily_partition:2}]}},now).length,0);
const beforeOpen={...research,daily_partition:0,same_session_pivot_evidence:{state:'unverified',session:'2026-12-22'}};
assert.equal(watch.rows({...daily,heartbeat_geometry_first_watch:{...daily.heartbeat_geometry_first_watch,rows:[beforeOpen]}},now).length,1);
assert.equal(watch.combine(null,daily,Date.parse('2026-12-22T15:00:00Z')).length,0);
console.log('Full daily coverage preserved; later rotating veto and expiry cannot resurrect a daily watch');

const incomplete={schema:'vestra_heartbeat_geometry_attempt_v1',status:'incomplete_chart_coverage',
  source_index_reverified:true,generated_at:dailyPub,source_commit:'b'.repeat(40),source_index_sha256:'c'.repeat(64),
  eligible_ticker_set_sha256:'d'.repeat(64),partition_captured_at:dailyStamps,
  coverage:{all_partitions_verified:true,eligible:1948,attempted:1948,distinct:1948,with_ohlcv:1947,daily_chart_evaluable:665}};
assert.match(watch.status(incomplete,null,now).text,/665\/1948 gráficos avaliáveis/);
const missingSessions={...incomplete,chart_session_policy:'known_us_core_session_continuity_v1',
  chart_session_integrity_counts:{known_us_sessions_incomplete:900,calendar_not_verified:1048}};
assert.match(watch.status(missingSessions,null,now).text,/900 históricos com sessões americanas em falta/);
assert.doesNotMatch(watch.status({...missingSessions,chart_session_integrity_counts:{known_us_sessions_incomplete:900}},null,now).text,/históricos com sessões americanas em falta/);
assert.equal(watch.status(incomplete,null,Date.parse('2026-12-23T00:00:00Z')),null);
assert.equal(watch.status({...incomplete,source_index_reverified:false},null,now),null);
assert.equal(watch.status({...incomplete,coverage:{...incomplete.coverage,distinct:1900}},null,now),null);
assert.equal(watch.status({...incomplete,coverage:{...incomplete.coverage,daily_chart_evaluable:1500}},null,now),null);
assert.equal(watch.status(incomplete,daily,now),null);
const completedEmpty={...daily,heartbeat_geometry_first_watch:{...daily.heartbeat_geometry_first_watch,rows:[],fresh_verified_count:0}};
assert.match(watch.status(incomplete,completedEmpty,now).text,/concluído.*1790\/1928/);
assert.equal(watch.rows(incomplete,now).length,0);
console.log('Daily attempt status is diagnostic; newer valid publication supersedes it and expiration never revives rows');

assert.equal(watch.timing(re),'follow_up');
assert.equal(watch.timing({...re,sma150_cross_age_sessions:0}),'first_close');
assert.equal(watch.timing(research),'approach');
assert.equal(watch.timing({...re,sma150_cross_age_sessions:null}),null);
const olderOnly={...daily,heartbeat_geometry_first_watch:{...daily.heartbeat_geometry_first_watch,
  fresh_verified_count:1,rows:[{...re,daily_partition:0}]}};
assert.equal(watch.rows(olderOnly,now).length,1);
assert.match(watch.status(null,olderOnly,now).text,/Sem aproximações ou primeiros fechos.*1 em seguimento/);
const older={...re,ticker:'OLDER',canonical_identity:{...re.canonical_identity,ticker:'OLDER'},daily_partition:0};
const both={...daily,heartbeat_geometry_first_watch:{...daily.heartbeat_geometry_first_watch,rows:[older,{...research,daily_partition:0}],fresh_verified_count:2}};
assert.deepEqual(Array.from(watch.combine(null,both,now),r=>r.ticker),['TEST','OLDER']);
console.log('Approaches and first closes outrank older reclaims; follow-up still research only');

// The 23 Dec retry reported complete coverage but its US rows skipped 22 Dec.
// A verified publication predating the correction cannot be called fresh.
const defectiveStamp='2026-12-23T15:01:44Z', defectiveNow=Date.parse('2026-12-23T15:10:00Z');
const defective={...daily,generated_at:defectiveStamp,partition_captured_at:Array(4).fill(defectiveStamp),
  heartbeat_geometry_first_watch:{...daily.heartbeat_geometry_first_watch,captured_at:defectiveStamp,
    rows:[{...research,verified_at:defectiveStamp,daily_partition:0}]}};
assert.equal(watch.rows(defective,defectiveNow).length,0);
assert.match(watch.status(null,defective,defectiveNow).text,/sem confirmação da sessão de fecho/);
assert.match(watch.status(null,{...defective,chart_session_policy:'known_us_core_session_continuity_v1',
  heartbeat_geometry_first_watch:{...defective.heartbeat_geometry_first_watch,rows:[],fresh_verified_count:0}},defectiveNow).text,/concluído/);

// Near misses use a different lane and are never ordinary watch rows.
const pending={...research,ma50_slope5_pct:-.11,prior_ma50_slope5_pct:-.49,
  maturity:{...research.maturity,ma50_rising:false}};
const entry={ticker:'TEST',initial:pending,arm:'control',displayed:false,watch_qualified:false,
  quote_verified:true,liquidity_verified:true,usd_turnover20:2e6,
  canonical_identity:pending.canonical_identity,provider_quote:{symbol:'TEST',currency:'USD',instrumentType:'EQUITY',exchangeName:'NYQ'},
  daily_partition:0,selection_input:{policy:'complete_geometry_selection_input_v1',last_session:pending.last_session,sessions:pending.history_sessions_available,
    field_sha256:Object.fromEntries(['date','close','high','low','volume'].map(k=>[k,'f'.repeat(64)]))}};
const archive={...completedEmpty,schema:'vestra_daily_geometry_transition_archive_v1',scope:'complete_same_daily_run_near_transition_cases',
 policy:'daily_geometry_transition_capture_v1',selection_input_policy:'complete_geometry_selection_input_v1',research_only:true,probability_calibrated:false,rows:[entry]};
assert.equal(watch.pendingMA50(null,completedEmpty,archive,null,now).length,1);
assert.equal(watch.rows(geom([pending]),now).length,0);
for(const patch of [{displayed:true},{watch_qualified:true},{quote_verified:false},{liquidity_verified:false},{selection_input:null},
 {initial:{...pending,prior_ma50_slope5_pct:-.01}},{initial:{...pending,stage:'fresh_sma150_reclaim',sma150_cross_age_sessions:3}},
 {initial:{...pending,maturity:{...pending.maturity,accumulation:false}}},{initial:{...pending,watch_base_evidence:{...pending.watch_base_evidence,initial_watch_price_breakouts:[{}]}}}]){
 assert.equal(watch.pendingMA50(null,completedEmpty,{...archive,rows:[{...entry,...patch}]},null,now).length,0);
}
assert.equal(watch.pendingMA50(null,completedEmpty,{...archive,source_commit:'1'.repeat(40)},null,now).length,0);
assert.equal(watch.pendingMA50(null,completedEmpty,{...archive,rows:[entry,entry]},null,now).length,0);
assert.equal(watch.pendingMA50({generated_at:'2026-12-22T10:00:00Z',research_observations:{rows:[{ticker:'TEST'}]}},completedEmpty,archive,null,now).length,0);
assert.equal(watch.pendingMA50(null,completedEmpty,archive,null,Date.parse('2026-12-22T16:00:00Z')).length,0);
console.log('Pending MM50: separate non-eligible lane, matching archive, freshness and later observation veto');

assert.doesNotMatch(watch.status(null,olderOnly,Date.parse('2026-12-22T15:00:00Z')).text,/em seguimento/);
assert.doesNotMatch(watch.status(null,olderOnly,now,{generated_at:'2026-12-22T10:00:00Z',research_observations:{rows:[{ticker:'TEST'}]}}).text,/em seguimento/);
assert.match(watch.status(null,olderOnly,now).text,/1 em seguimento/);

// A larger exact universe cannot be silently reduced to four shards.
const expandedStamps=[...dailyStamps,'2026-12-22T09:04:00Z'];
const expanded={...completedEmpty,generated_at:expandedStamps[4],partition_captured_at:expandedStamps,
 coverage:{...completedEmpty.coverage,eligible:2044,attempted:2044,distinct:2044,with_ohlcv:2043,daily_chart_evaluable:1900},
 heartbeat_geometry_first_watch:{...completedEmpty.heartbeat_geometry_first_watch,captured_at:expandedStamps[4]}};
const fifth={...research,verified_at:expandedStamps[4],daily_partition:4};
assert.equal(watch.rows({...expanded,heartbeat_geometry_first_watch:{...expanded.heartbeat_geometry_first_watch,rows:[fifth]}},now).length,1);
const fifthEntry={...entry,daily_partition:4,initial:{...pending,verified_at:expandedStamps[4]}};
const fifthArchive={...archive,generated_at:expanded.generated_at,partition_captured_at:expandedStamps,coverage:expanded.coverage,rows:[fifthEntry]};
assert.equal(watch.pendingMA50(null,expanded,fifthArchive,null,now).length,1);
assert.equal(watch.pendingMA50(null,expanded,{...fifthArchive,partition_captured_at:dailyStamps},null,now).length,0);
assert.equal(watch.status(null,{...expanded,partition_captured_at:dailyStamps},now),null);
assert.match(watch.status(null,expanded,now).text,/1900\/2044/);
