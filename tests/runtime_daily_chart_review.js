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
