const { test, expect } = require('@playwright/test');

test('iPhone/WebKit: Intelligence 2.0 editorial preview preserves evidence and existing dashboard', async ({page}) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/index.html?vestra2=1');
  // Wait for initial app navigation/hydration rather than racing setView().
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  const home = page.locator('#vestraIntelligenceHome');
  await expect(home).toBeVisible();
  const opening = home.locator('.vi-opening');
  await expect(opening).toBeVisible();
  await expect(opening.locator('.vi-lead')).toHaveCount(1);
  await expect(home.locator('.vi-regime')).toHaveCount(1);
  await expect(opening).toBeVisible();
  // The preview must own the app chrome, not merely insert another card.
  await expect(page.locator('body')).toHaveCSS('background-color', /.+/);
  await expect(page.locator('.topbar')).toHaveCSS('background-color', 'rgb(8, 26, 26)');
  await expect(page.locator('.bottomnav')).toHaveCSS('background-color', 'rgba(9, 28, 28, 0.98)');
  await expect(home.getByText('O que importa hoje.')).toBeVisible();
  await expect(home.getByRole('heading', {name:/Regime de mercado/})).toBeHidden();
  await expect(home.locator('.vi-action')).toHaveCount(3);
  await expect(home.locator('[data-vestra-market-status]')).not.toBeEmpty();
  await expect(home.locator('[data-vestra-portfolio-evidence]')).not.toBeEmpty();
  await expect(home.locator('[data-vestra-decision-state]')).not.toBeEmpty();
  await expect(home.locator('.vi-research-details')).not.toHaveAttribute('open', '');
  await home.locator('.vi-research-details summary').click();
  await expect(home.locator('.vi-research-details')).toHaveAttribute('open', '');
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeHidden();
  await home.locator('.vi-footer-link [data-vestra-go="dashboard"]').click();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeVisible();
  await page.locator('#btnReturnIntelligence').click();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeHidden();
  await expect(home).toBeVisible();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toHaveCount(1);
  await expect(page.locator('#kpiNet')).toHaveCount(1);
  expect(errors).toEqual([]);
});

test('iPhone/WebKit: Intelligence is default with legacy dashboard preserved', async ({page}) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  const home = page.locator('#vestraIntelligenceHome');
  await expect(home).toBeVisible();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeHidden();
  await expect(home.locator('.vi-action')).toHaveCount(3);
  await home.locator('.vi-footer-link [data-vestra-go="dashboard"]').click();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeVisible();
  await expect(page.locator('#kpiNet')).toHaveCount(1);
  await page.locator('#btnReturnIntelligence').click();
  await expect(home).toBeVisible();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeHidden();
});
test('iPhone/WebKit: explicit legacy rollback disables Intelligence and keeps tools', async ({page}) => {
  await page.goto('/index.html?vestra2=0');
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  await expect(page.locator('#vestraIntelligenceHome')).toBeHidden();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeVisible();
  await expect(page.locator('#kpiNet')).toHaveCount(1);
  await expect(page.locator('.vi-entry-link a')).toHaveAttribute('href', '?vestra2=0');
});


test('iPhone/WebKit: default Intelligence actions retain Portfolio and Market navigation', async ({page}) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/index.html');
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  const home = page.locator('#vestraIntelligenceHome');
  await expect(home).toBeVisible();
  await home.locator('[data-vestra-go="portfolio"]').first().click();
  await expect(page.locator('#viewAssets')).toBeVisible();
  await page.evaluate(() => window.setView('dashboard'));
  await expect(home).toBeVisible();
  await home.locator('.vi-action[data-vestra-go="market"]').click();
  await expect(page.locator('#viewMarket')).toBeVisible();
  await page.evaluate(() => window.setView('dashboard'));
  await expect(home).toBeVisible();
  await home.locator('.vi-footer-link [data-vestra-go="dashboard"]').click();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeVisible();
  await expect(page.locator('#kpiNet')).toHaveCount(1);
  await expect(page.locator('#btnReturnIntelligence')).toBeVisible();
  await page.locator('#btnReturnIntelligence').click();
  await expect(home).toBeVisible();
  expect(errors).toEqual([]);
});


test('iPhone/WebKit: new editorial chapters keep real-data hosts and legacy escape', async ({ page }) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  const home = page.locator('#vestraIntelligenceHome');
  await expect(home).toBeVisible();
  await expect(home.locator('.vi-chapter-index')).toHaveCount(3);
  await expect(home.locator('.vi-regime-grid')).toBeHidden();
  await expect(home.locator('.vi-action')).toHaveCount(3);
  await expect(home.locator('[data-vestra-portfolio-evidence]')).toBeAttached();
  await expect(home.locator('[data-vestra-decision-state]')).toBeAttached();
  await expect(home.locator('[data-vestra-coverage]')).toBeAttached();
  const layout = await home.locator('.vi-opening').evaluate(el => ({
    width: el.getBoundingClientRect().width,
    viewport: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth
  }));
  expect(layout.width).toBeGreaterThan(0);
  expect(layout.scroll).toBeLessThanOrEqual(layout.viewport + 1);
  await home.locator('.vi-footer-link [data-vestra-go="dashboard"]').click();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeVisible();
});


test('iPhone/WebKit: canonical Home opens existing market barometer, news and calendar', async ({page}) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  const home = page.locator('#vestraIntelligenceHome');
  await expect(home.locator('.vi-daily-item')).toHaveCount(0);
  for (const id of ['vestraMarketSentimentCard','vestraDailyNewsCard','dashboardWeeklyEventsCard']) {
    await expect(page.locator('#'+id)).toBeAttached();
    await home.locator('[data-vi-canonical-section="'+id+'"]').click();
    await expect(page.locator('#'+id)).toBeVisible();
    await page.locator('#btnReturnIntelligence').click();
    await expect(home).toBeVisible();
    await expect(page.locator('#viewDashboard .v2-home-stage')).toBeHidden();
  }
});


test('iPhone/WebKit: single canonical daily readings expose honest fallbacks', async ({page}) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  const home = page.locator('#vestraIntelligenceHome');
  await expect(home).toBeVisible();
  for (const selector of ['[data-vi-canonical-label]', '[data-vi-canonical-news-list]', '[data-vi-canonical-event-list]']) {
    const reading = home.locator(selector);
    await expect(reading).toHaveCount(1);
    await expect(reading).not.toBeEmpty();
  }
  await home.locator('[data-vi-canonical-section="vestraDailyNewsCard"]').click();
  await expect(page.locator('#vestraDailyNewsCard')).toBeVisible();
  await page.locator('#btnReturnIntelligence').click();
  await expect(home).toBeVisible();
});


test('iPhone/WebKit: premium Home reads existing patrimonial KPI with privacy control', async ({page}) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => document.getElementById('viewDashboard')?.hidden === false);
  const home = page.locator('#vestraIntelligenceHome');
  await expect(home).toBeVisible();
  await expect(home.locator('[data-vi-wealth]')).toHaveCount(1);
  await expect(home.locator('[data-vi-assets]')).toHaveCount(1);
  await expect(home.locator('.vi-market-reading')).toHaveCount(1);
  const privacy = home.locator('[data-vi-privacy]');
  await privacy.click();
  await expect(home.locator('[data-vi-wealth]')).toHaveText('••• €');
  await privacy.click();
  await expect(page.locator('#btnDashboardPrivacy')).toHaveAttribute('aria-pressed', 'false');
  await expect(home.locator('[data-vi-wealth]')).not.toHaveText('••• €');
  await expect(home.locator('[data-vi-assets]')).not.toHaveText('Valores ocultos');
  await privacy.click();
  await expect(home.locator('[data-vi-wealth]')).toHaveText('••• €');
  await privacy.click();
  await expect(home.locator('[data-vi-wealth]')).not.toHaveText('••• €');
  await expect(privacy).toHaveAttribute('aria-pressed', 'false');
  await home.locator('.vi-wealth-open').click();
  await expect(page.locator('#viewDashboard .v2-home-stage')).toBeVisible();
});

for (const mode of ['exact dossier','independent with General unavailable','mixed stages fail closed','identical cross-lane overlap','existing historical chart']) {
test('iPhone/WebKit: first-screen Heartbeat · '+mode, async ({page}) => {
  // This journey supplies only legacy/slot fixtures; the independent daily feed
  // has its own integration cases and must not leak real production rows here.
  await page.route('**/data/heartbeat-geometry-watch.json*',route=>route.fulfill({status:404}));
  const stamp=new Date().toISOString();
  const day=new Date(Date.now()-86400000).toISOString().slice(0,10);
  const proof={policy:'heartbeat_pre_pivot_demand_v2',stage:'watch_before_breakout',
    probability:null,verified_recent_range_break_count:0,last_session:day,adjusted_close:100.5,adjusted_pivot:104,
    volume_ratio_10_to_30:1.2,up_session_volume_ratio_10_to_30:1.3,up_session_volume_share_10:.65};
  const row={policy:'heartbeat_sma150_transition_v1',stage:'first_close_above_sma150',ticker:'AAPL',
    verified_at:stamp,breakout_already_observed:false,probability:null,close:100.5,resistance:104,
    source:'yahoo:daily_ohlcv',cap_group:'mid_large_caps',ma150:100,
    ma150_distance_pct:-.5,atr14_pct:1.4,recent_below_ma150_sessions:19,ma50:98,ma50_5_sessions_ago:97,
    ma50_turn_levels:[97,96,98],ma50_turn_age_sessions:1,ma50_turn_session:day,
    last_session:day,usd_turnover20:10000000,same_close_price_resistance_break:false,pre_pivot_demand:proof};
  const broken={...row,ticker:'BROKE',resistance:100,same_close_price_resistance_break:true,
    pre_pivot_demand:{...proof,stage:'first_closed_price_resistance_break',adjusted_pivot:100}};
  let marketHistoryRequests=0;
  if(mode==='existing historical chart'){
    await page.route(url=>url.pathname==='/market'&&url.searchParams.get('ticker')==='AAPL',route=>{
      marketHistoryRequests++;
      return route.fulfill({headers:{'access-control-allow-origin':'*'},json:{ticker:'AAPL',provider_symbol:'AAPL',exchange:'NMS',currency:'USD',
        quote_type:'EQUITY',price_history_1y:[
          {date:new Date(Date.now()-2*86400000).toISOString().slice(0,10),close:98},
          {date:day,close:101}
        ]}});
    });
  }
  const independent={...row,source:'yahoo:smallcap_daily_ohlcv',cap_group:'small_caps',
    currencyVerified:'USD',marketCapUSD:200000000};
  const below={...independent,stage:'watch_before_sma150_cross',close:99,ma150_distance_pct:1,
    ma150_distance_10_sessions_ago_pct:2,recent_below_ma150_sessions:20,same_close_price_resistance_break:false,
    pre_pivot_demand:{...proof,stage:'watch_before_breakout',adjusted_close:99}};
  await page.route('**/data/smallcap-research-summary.json*',route=>route.fulfill({json:{
    schema:'vestra_smallcap_research_summary_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,heartbeat_sma150_transition:{
      policy:'heartbeat_sma150_transition_v1',captured_at:stamp,probability_calibrated:false,
      rows:['exact dossier','existing historical chart'].includes(mode)?[]:[mode==='mixed stages fail closed'?below:independent,{...broken,source:'yahoo:smallcap_daily_ohlcv',cap_group:'small_caps',currencyVerified:'USD',marketCapUSD:200000000}]}}}));
  let releaseGeneral;
  const generalBarrier=new Promise(resolve=>{releaseGeneral=resolve;});
  await page.route('**/data/prebreakout-signals.json*',async route=>{
    if(mode==='mixed stages fail closed')await generalBarrier;
    return mode==='independent with General unavailable'
    ? route.fulfill({status:503,body:'Unavailable'}) : route.fulfill({json:{
    schema:'vestra_prebreakout_v1',generated_at:stamp,attempted:100,with_ohlcv:100,
    early_setup_policy_version:'initial_base_lineage_v2',signals:[],daily_focus:{status:'none'},
    heartbeat_sma150_transition:{policy:'heartbeat_sma150_transition_v1',
      captured_at:stamp,probability_calibrated:false,rows:[
        row,broken,{...row,ticker:'ABCD',pre_pivot_demand:{...proof,verified_recent_range_break_count:1}},
        {...row,ticker:'WXYZ',recent_below_ma150_sessions:3}]}
  }});});
  await page.goto('/index.html');
  await page.waitForFunction(()=>document.getElementById('viewDashboard')?.hidden===false);
  const rail=page.getByRole('complementary',{name:'Radar pré-breakout'});
  const action=rail.getByRole('button',{name:'Abrir dossier pré-breakout de AAPL'});
  if(mode==='mixed stages fail closed'){
    await expect(action).toContainText('A aproximar-se');
    releaseGeneral();
    await expect(action).toHaveCount(0);
    await expect(rail.getByRole('button',{name:'Abrir dossier pré-breakout de BROKE'})).toHaveCount(0);
    return;
  }
  await action.scrollIntoViewIfNeeded();
  await expect(action).toBeInViewport();
  await expect(action).toContainText('Primeiro fecho');
  await expect(action).toContainText('até resistência');
  await expect(action).toHaveAttribute('title',/Resistência/);
  await expect(rail.getByRole('button',{name:'Abrir dossier pré-breakout de BROKE'})).toHaveCount(0);
  await expect(rail.locator('.vi-radar-list').getByRole('button')).toHaveCount(1);
  if(mode==='existing historical chart'){
    expect(marketHistoryRequests).toBe(0);
    expect(await page.evaluate(()=>typeof window.VestraNavigation)).toBe('undefined');
    await action.click();
    await expect.poll(()=>page.evaluate(()=>typeof window.VestraNavigation?.openCompany)).toBe('function');
    const sheet=page.locator('#marketSheet');
    await expect(sheet).toHaveAttribute('data-ticker','AAPL');
    const chart=sheet.getByRole('figure',{name:'Gráfico histórico de AAPL'});
    await expect(chart).toBeInViewport();
    await expect(chart).toContainText('Sessão do sinal Heartbeat: '+day);
    await expect(chart).toContainText('sem médias móveis validadas pelo scanner');
    await expect(chart.locator('.market-spark')).toBeVisible();
    await expect(sheet.locator('.market-spark')).toHaveCount(1);
    expect(marketHistoryRequests).toBe(1);
    const earlier=new Date(Date.now()-2*86400000).toISOString().slice(0,10);
    await page.evaluate(session=>window.VestraMarketData.focusHeartbeatPriceChart('AAPL',session),earlier);
    await expect(chart).toContainText('Sessão do sinal Heartbeat: '+earlier);
    await expect(chart).not.toContainText('Sessão do sinal Heartbeat: '+day);
    await expect(sheet.locator('.market-spark')).toHaveCount(1);
    expect(marketHistoryRequests).toBe(1);
    await page.route(url=>url.pathname==='/market'&&url.searchParams.get('ticker')==='MSFT',route=>route.fulfill({headers:{'access-control-allow-origin':'*'},json:{ticker:'MSFT',provider_symbol:'MSFT',currency:'USD',quote_type:'EQUITY'}}));
    await page.evaluate(()=>window.VestraNavigation.openCompany('MSFT',{origin:'market'}));
    await expect(sheet).toHaveAttribute('data-ticker','MSFT');
    await expect(sheet.locator('[data-heartbeat-price-chart]')).toHaveCount(0);
    expect(marketHistoryRequests).toBe(1);
    return;
  }
  await page.evaluate(()=>{
    window.__homeRadarTicker=null;
    const nav=window.VestraNavigation;
    window.VestraNavigation={...nav,openCompany:async ticker=>{window.__homeRadarTicker=ticker;}};
  });
  await action.click();
  await expect.poll(()=>page.evaluate(()=>window.__homeRadarTicker)).toBe('AAPL');
});
}

test('iPhone/WebKit: Home calendar excludes past earnings and reserves space for official macro', async ({page}) => {
  const relative = n => new Date(Date.now()+n*86400000).toISOString().slice(0,10);
  const generated_at = new Date().toISOString();
  await page.route('**/data/earnings-latest.json*', route => route.fulfill({json:{
    schema:'vestra_earnings_latest_v1', generated_at, stocks:[
      {ticker:'OLD', analyst_next_earnings_date:relative(-1)},
      ...['ACME','BETA','GAMMA','OMEGA'].map(ticker => ({ticker,analyst_next_earnings_date:relative(2)}))
    ]
  }}));
  await page.route('**/data/macro-events.json*', route => route.fulfill({json:{
    schema_version:2, generated_at, source_status:{fed:{state:'fresh'},ecb:{state:'fresh'}}, events:[
      {date:relative(1),title:'Decisão Fed',short_title:'Fed',source:'fed',importance:'critical'},
      {date:relative(3),title:'Decisão BCE',short_title:'BCE',source:'ecb',importance:'critical'},
      {date:relative(3),title:'Decisão BCE',short_title:'BCE',source:'ecb',importance:'critical'}
    ]
  }}));
  await page.goto('/index.html');
  const rail = page.locator('#vestraIntelligenceHome [data-vi-canonical-event-list]');
  await expect(rail.locator('.vi-editorial-tile')).toHaveCount(4);
  await expect(rail).toContainText('Federal Reserve');
  await expect(rail).toContainText('ACME');
  await expect(rail).toContainText('BCE');
  await expect(rail).not.toContainText('OLD');
  await expect(rail).not.toContainText('OMEGA');
  await expect(rail.locator('.vi-editorial-tile .vi-editorial-title')).toHaveText([/Fed$/, /ACME$/, /BETA$/, /BCE$/]);
  const status=page.locator('.vi-events-reading .vi-events-status');
  await expect(status).toHaveText('Cobertura macro parcial · consultar calendário');
  await expect(rail.locator(':scope > :not(.vi-editorial-tile)')).toHaveCount(0);
  const dimensions=await rail.evaluate(el=>({rail:el.getBoundingClientRect().height,
    tiles:[...el.querySelectorAll('.vi-editorial-tile')].map(t=>t.getBoundingClientRect().height)}));
  expect(dimensions.rail).toBeLessThan(200);
  expect(dimensions.tiles.every(h=>h<180)).toBe(true);
  expect((await status.boundingBox()).width).toBeGreaterThan(200);
});

for(const watchSource of ['slot','full daily','first close','dated internal 20-day','follow-up','pending MM50','pending MM50 refreshed','daily follow-up expiry']){
test('iPhone/WebKit: geometry-first research watch visible on Home and Market · '+watchSource, async ({page})=>{
  const stamp='2026-12-22T12:00:00Z',day='2026-12-21',ticker='AAPL';
  const proof={schema:'vestra_watch_pre_pivot_evidence_v1',research_only:true,basis:'yahoo_auto_adjusted_daily_ohlcv_at_capture',
    adjusted_close:100,adjusted_pivot:108,observed_session:day,base_sessions:120,closed_bar_sha256:'a'.repeat(64),
    confirmed_breakout_sessions:[],initial_watch_lineage_policy:'no_recent_closed_range_break_v1',initial_watch_price_breakouts:[],
    state:'verified_pre_pivot',prior_breakout_history_complete:true,reference_lookback_sessions:40,history_sessions:161};
  const item={ticker,verified_at:stamp,last_session:day,policy:'heartbeat_geometry_first_research_v1',research_only:true,
    probability:null,unbroken_recent_pivot:true,source:'yahoo:daily_ohlcv',stage:'approaching_sma150',
    watch_kind:'compression_and_accumulation',base_sessions:120,history_scope:'canonical_220_plus',history_sessions_available:252,
    geometry_mode:'narrow_base',base_width_pct:22,heartbeat_turns:5,
    close:100,pivot:108,distance_pct:8,ma150:101,ma150_distance_pct:-.9901,prior_ma150_distance_pct:-2,
    ma150_slope10_pct:-.2,prior_ma150_slope10_pct:-.5,ma50_slope5_pct:.4,prior_ma50_slope5_pct:watchSource==='full daily'?.1:-.2,
    cap_group_index_units:'mid_large_caps',usd_turnover20:10000000,quote_identity_verified:true,liquidity_floor_met:true,
    canonical_identity:{ticker,name:'Apple Inc.',currency:'USD',quote_type:'EQUITY'},
    maturity:{fresh_transition:true,ma50_rising:true,ma150_rising:false,ma150_improving:true,volatility_contracting:true,accumulation:true,volume_drying_or_seller_asymmetry:false},
    atr_ratio:.75,realized_vol_ratio:.81,obv:.12,cmf:.02,volume_ratio:1.04,
    same_session_pivot_evidence:{state:'observed_below_pivot',session:'2026-12-22',adjusted_high:102,adjusted_close:101},
    watch_base_evidence:proof};
  const datedSwing=watchSource==='dated internal 20-day',firstClose=watchSource==='first close'||datedSwing;
  if(firstClose||watchSource==='follow-up'||watchSource==='daily follow-up expiry')Object.assign(item,{stage:'fresh_sma150_reclaim',ma150:99,ma150_distance_pct:1.0101,sma150_cross_age_sessions:firstClose?0:3});
  if(datedSwing){
    const minor={session:'2026-11-02',adjusted_close:99,resistance:97,reference_sessions:20};
    item.watch_base_evidence={...proof,base_start_session:'2026-07-01',initial_watch_price_breakouts:[minor]};
    item.dated_internal_swing_proof={policy:'dated_cap_internal_20day_swing_v1',cap_session:'2026-09-10',adjusted_cap:108,after_cap_price_breakouts:[minor],research_only:true};
  }
  const invalid={...item,ticker:'BROKE',canonical_identity:{...item.canonical_identity,ticker:'BROKE'},same_session_pivot_evidence:{...item.same_session_pivot_evidence,adjusted_high:108}};
  if(datedSwing){ // A 40-day break must be rejected even with a valid present-session observation.
    invalid.same_session_pivot_evidence=item.same_session_pivot_evidence;
    const broken={...item.watch_base_evidence.initial_watch_price_breakouts[0],reference_sessions:40};
    invalid.watch_base_evidence={...item.watch_base_evidence,initial_watch_price_breakouts:[broken]};
    invalid.dated_internal_swing_proof={...item.dated_internal_swing_proof,after_cap_price_breakouts:[broken]};
  }
  const refreshed=watchSource==='pending MM50 refreshed';
  const pending=watchSource==='pending MM50'||refreshed;
  const expiryCase=watchSource==='daily follow-up expiry';
  const fullDaily=watchSource==='full daily'||pending||expiryCase;
  if(pending){Object.assign(item,{stage:'fresh_sma150_reclaim',ma150:99,ma150_distance_pct:1.0101,sma150_cross_age_sessions:0,ma50_slope5_pct:-.11,prior_ma50_slope5_pct:-.49});item.maturity.ma50_rising=false;}
  const fullStamp='2026-12-22T12:03:00Z';
  let reobserved=false;
  await page.clock.install({time:new Date(fullDaily?'2026-12-22T12:05:00Z':'2026-12-22T12:01:00Z')});
  const watchBlock=(captured_at,rows)=>({policy:'heartbeat_geometry_first_watch_v1',captured_at,
      scope:'observed_recent_same_day_research_only',probability_calibrated:false,rows});
  await page.route('**/data/prebreakout-signals.json*',route=>{
    const scanStamp=fullDaily?'2026-12-22T12:04:00Z':stamp;
    return route.fulfill({json:{
      schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',generated_at:scanStamp,
      attempted:500,with_ohlcv:450,signals:[],daily_focus:{status:'none'},
      research_observations:{rows:[{ticker:reobserved?'AAPL':'OTHER',evaluable:false}]},
      heartbeat_geometry_first_watch:watchBlock(scanStamp,fullDaily?[]:[item,invalid])}});
  });
  const dailyPartition=refreshed?4:0;
  const dailyFixture={
    schema:'vestra_heartbeat_geometry_watch_daily_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:fullStamp,
    source_commit:'a'.repeat(40),source_index_sha256:'b'.repeat(64),eligible_ticker_set_sha256:'c'.repeat(64),
    publication_membership_reverified:true,publication_index_sha256:'d'.repeat(64),
    coverage:refreshed?{eligible:2044,attempted:2044,distinct:2044,with_ohlcv:2043,daily_chart_evaluable:1900,all_partitions_verified:true}:{eligible:1928,attempted:1928,distinct:1928,with_ohlcv:1926,daily_chart_evaluable:1796,all_partitions_verified:true},
    partition_captured_at:[stamp,'2026-12-22T12:01:00Z','2026-12-22T12:02:00Z',fullStamp,...(refreshed?[stamp]:[])],
    heartbeat_geometry_first_watch:{...watchBlock(fullStamp,pending?[]:expiryCase?[{...item,daily_partition:0}]:[{...item,daily_partition:0},{...invalid,daily_partition:0}]),fresh_verified_count:pending?0:expiryCase?1:2}
  };
  await page.route('**/data/heartbeat-geometry-watch.json*',route=>fullDaily?route.fulfill({json:dailyFixture}):route.fulfill({status:404}));
  if(pending){
    const research={...dailyFixture,
    schema:'vestra_daily_geometry_transition_archive_v1',scope:'complete_same_daily_run_near_transition_cases',policy:'daily_geometry_transition_capture_v1',
    research_only:true,probability_calibrated:false,selection_input_policy:'complete_geometry_selection_input_v1',
    rows:[{ticker,initial:item,arm:'control',displayed:false,watch_qualified:false,quote_verified:true,liquidity_verified:true,
      usd_turnover20:item.usd_turnover20,canonical_identity:item.canonical_identity,provider_quote:{symbol:ticker,currency:'USD',instrumentType:'EQUITY',exchangeName:'NMS'},
      daily_partition:dailyPartition,selection_input:{policy:'complete_geometry_selection_input_v1',sessions:item.history_sessions_available,last_session:day,
      field_sha256:Object.fromEntries(['date','close','high','low','volume'].map(k=>[k,'f'.repeat(64)]))}}]};
    await page.route('**/data/heartbeat-daily-current-research.json*',route=>refreshed?route.fulfill({json:research}):route.fulfill({status:404}));
    await page.route('**/data/heartbeat-daily-research/2026-12-22.json*',route=>route.fulfill({json:refreshed?{...research,generated_at:stamp,rows:[]}:research}));
  }
  await page.route('**/data/smallcap-research-summary.json*',route=>route.fulfill({json:{
    schema:'vestra_smallcap_research_summary_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,heartbeat_sma150_transition:{
      policy:'heartbeat_sma150_transition_v1',captured_at:stamp,probability_calibrated:false,rows:[]}}}));
  await page.goto('/index.html');
  const rail=page.getByRole('complementary',{name:'Radar pré-breakout'});
  const action=rail.getByRole('button',{name:'Abrir dossier pré-breakout de AAPL'});
  if(expiryCase){
    await expect(rail).toContainText('1 em seguimento no Mercado');
    await expect(action).toHaveCount(0);
    await page.clock.fastForward(6*3600000);
    await expect(rail).toContainText('Rastreio diário concluído');
    await expect(rail).not.toContainText('em seguimento no Mercado');
    return;
  }
  if(pending){
    await expect(action).toHaveCount(0);
    await page.route(url=>url.pathname==='/market'&&url.searchParams.get('ticker')===ticker,route=>
      route.fulfill({headers:{'access-control-allow-origin':'*'},json:{ticker,provider_symbol:ticker,exchange:'NMS',currency:'USD',
        quote_type:'EQUITY',price_history_1y:[{date:'2026-12-18',close:98},{date:day,close:100}]}}));
    await page.locator('#navMarket').click();
    await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
    const panel=page.locator('#marketPrimary .vestra-anticipatory-base');
    const row=panel.locator('[data-market-ticker="AAPL"]');
    await expect(panel).toContainText('A aguardar confirmação · não elegíveis');
    await expect(row).toBeVisible();
    await expect(row).toContainText('MM50 ainda descendente');
    await row.click();
    const sheet=page.locator('#marketSheet');
    await expect(sheet).toHaveAttribute('data-ticker',ticker);
    await expect(sheet.getByRole('figure',{name:'Gráfico histórico de AAPL'})).toBeInViewport();
    return;
  }
  if(watchSource==='follow-up'){
    await expect(page.locator('[data-vi-prebreakout-spotlight]')).toContainText('Sem candidato canónico validado');
    await expect(action).toHaveCount(0);
    await page.locator('#navMarket').click();
    await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
    const panel=page.locator('#marketPrimary .vestra-anticipatory-base');
    const followup=panel.locator('details');
    await expect(followup.locator('summary')).toContainText('não são primeiros fechos');
    await expect(panel.locator(':scope > [data-market-ticker="AAPL"]')).toHaveCount(0);
    await expect(followup).toHaveAttribute('open','');
    await expect(followup.locator('[data-market-ticker="AAPL"]')).toBeVisible();
    await expect(followup.locator('[data-market-ticker="AAPL"]')).toContainText('MM150 recuperada há 3 sessões');
    return;
  }
  await action.scrollIntoViewIfNeeded();
  await expect(action).toBeInViewport();
  await expect(action).toContainText('Vigilância');
  await expect(action).toContainText(firstClose?'Primeiro fecho acima da MM150':'A aproximar-se da MM150');
  const turnLabel=fullDaily?'ascendente nos dois períodos':'Inflexão recente da MM50';
  await expect(action).toHaveAttribute('title',new RegExp(turnLabel));
  if(datedSwing)await expect(action).toHaveAttribute('title',/resistência anterior intacta/);
  if(datedSwing){
    // Historical fixtures exercise old captures; current initial rows require
    // a separately bound five-year structural-cycle observation.
    const result=await page.evaluate(item=>{
      const w=globalThis.VestraHeartbeatGeometryWatch,stamp='2026-12-25T12:00:00Z',session='2026-12-24';
      const row={...item,verified_at:stamp,last_session:session,
        same_session_pivot_evidence:{...item.same_session_pivot_evidence,session:'2026-12-25'},
        watch_base_evidence:{...item.watch_base_evidence,observed_session:session}};
      const block={policy:'heartbeat_geometry_first_watch_v1',captured_at:stamp,scope:'observed_recent_same_day_research_only',
        probability_calibrated:false,rows:[row]};
      const payload={schema:'vestra_prebreakout_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,heartbeat_geometry_first_watch:block};
      const now=Date.parse('2026-12-25T12:01:00Z'),missing=w.rows(payload,now).length;
      block.structural_cycle_policy='heartbeat_prior_cycle_v1';
      row.structural_cycle_context={policy:'heartbeat_prior_cycle_v1',state:'no_elevated_prior_breakout',anchor_verified:true,
        anchor_sha256:row.watch_base_evidence.closed_bar_sha256,ticker:row.ticker,provider_currency:row.canonical_identity.currency,
        provider_exchange:'NMS',provider_instrument_type:'EQUITY',last_session:session,
        base_start_session:row.watch_base_evidence.base_start_session,lookback_sessions:252,prebase_search_sessions:504,
        follow_through_sessions:60,reset_sessions:80,context_sessions:756+row.base_sessions,context_sha256:'a'.repeat(64)};
      const obsolete=w.rows(payload,now).length;
      block.structural_cycle_policy='heartbeat_prior_cycle_v2';
      row.structural_cycle_context.policy='heartbeat_prior_cycle_v2';
      row.structural_cycle_context.follow_retest_window_sessions=80;
      const valid=w.rows(payload,now).length;
      row.structural_cycle_context.state='continuation';
      return {missing,obsolete,valid,continuation:w.rows(payload,now).length};
    },item);
    expect(result).toEqual({missing:0,obsolete:0,valid:1,continuation:0});
    const preopen=await page.evaluate(item=>{
      const w=globalThis.VestraHeartbeatGeometryWatch,stamp='2026-12-30T00:05:00Z',session='2026-12-29';
      const row={...item,verified_at:stamp,last_session:session,daily_partition:0,
        same_session_pivot_evidence:{state:'unverified',session:'2026-12-30'},
        watch_base_evidence:{...item.watch_base_evidence,observed_session:session}};
      row.structural_cycle_context={policy:'heartbeat_prior_cycle_v2',state:'no_elevated_prior_breakout',anchor_verified:true,
        anchor_sha256:row.watch_base_evidence.closed_bar_sha256,ticker:row.ticker,provider_currency:'USD',provider_exchange:'NMS',provider_instrument_type:'EQUITY',last_session:session,
        base_start_session:row.watch_base_evidence.base_start_session,lookback_sessions:252,prebase_search_sessions:504,
        follow_through_sessions:60,reset_sessions:80,follow_retest_window_sessions:80,context_sessions:756+row.base_sessions,context_sha256:'a'.repeat(64)};
      const block={policy:'heartbeat_geometry_first_watch_v1',captured_at:stamp,scope:'observed_recent_same_day_research_only',
        probability_calibrated:false,structural_cycle_policy:'heartbeat_prior_cycle_v2',fresh_verified_count:1,rows:[row]};
      const daily={schema:'vestra_heartbeat_geometry_watch_daily_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,
        source_commit:'a'.repeat(40),source_index_sha256:'b'.repeat(64),eligible_ticker_set_sha256:'c'.repeat(64),publication_index_sha256:'d'.repeat(64),
        publication_membership_reverified:true,coverage:{eligible:100,attempted:100,distinct:100,with_ohlcv:100,daily_chart_evaluable:100,all_partitions_verified:true},
        partition_captured_at:[stamp,stamp,stamp,stamp],heartbeat_geometry_first_watch:block};
      const now=Date.parse('2026-12-30T08:20:00Z'),rows=w.rows(daily,now);
      const ordinary={schema:'vestra_prebreakout_v1',chart_session_policy:daily.chart_session_policy,generated_at:stamp,heartbeat_geometry_first_watch:block};
      const slot={generated_at:'2026-12-30T07:15:00Z',research_observations:{rows:[{ticker:row.ticker,evaluable:false}]}};
      const follow={...daily,heartbeat_geometry_first_watch:{...block,rows:[{...row,sma150_cross_age_sessions:3}]}};
      return {visible:rows.length,expiry:new Date(w.expiry(rows[0])).toISOString(),ordinary:w.rows(ordinary,now).length,
        followup:w.rows(follow,now).length,opening:w.rows(daily,Date.parse('2026-12-30T14:30:00Z')).length,veto:w.combine(slot,daily,now).length};
    },item);
    expect(preopen).toEqual({visible:1,expiry:'2026-12-30T14:30:00.000Z',ordinary:0,followup:0,opening:0,veto:0});
  }
  await expect(rail).toContainText('não é uma previsão');
  await expect(rail.getByRole('button',{name:'Abrir dossier pré-breakout de BROKE'})).toHaveCount(0);
  await page.route(url=>url.pathname==='/market'&&url.searchParams.get('ticker')===ticker,route=>
    route.fulfill({headers:{'access-control-allow-origin':'*'},json:{ticker,provider_symbol:ticker,exchange:'NMS',currency:'USD',
      quote_type:'EQUITY',price_history_1y:[{date:'2026-12-18',close:98},{date:day,close:100}]}}));
  await action.click();
  const sheet=page.locator('#marketSheet');
  await expect(sheet).toHaveAttribute('data-ticker',ticker);
  await expect(sheet.getByRole('figure',{name:'Gráfico histórico de AAPL'})).toBeInViewport();
  await page.goto('/index.html');
  await page.locator('#navMarket').click();
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  const panel=page.locator('#marketPrimary .vestra-anticipatory-base');
  const market=panel.locator('[data-market-ticker="AAPL"]');
  await expect(market).toBeVisible();
  await expect(market).toContainText('Vigilância técnica');
  await expect(market).toContainText(turnLabel);
  await expect(market).toContainText('Sem probabilidade calibrada');
  await expect(panel.locator('[data-market-ticker="BROKE"]')).toHaveCount(0);
  if(fullDaily){
    reobserved=true;
    await page.goto('/index.html');
    await expect(action).toHaveCount(0);
    return;
  }
  await page.clock.fastForward(6*3600000);
  await expect(market).toHaveCount(0);
  await page.goto('/index.html');
  await expect(action).toHaveCount(0);
});
}

for (const complete of [false,true,'unverified']) test('iPhone/WebKit: diario Heartbeat '+(complete==='unverified'?'sessão ausente':complete?'zero com cobertura':'cobertura incompleta'), async ({page}) => {
  const stamp=complete==='unverified'?'2026-12-23T15:01:44Z':'2026-12-23T11:56:46Z';
  await page.clock.install({time:new Date(complete==='unverified'?'2026-12-23T15:10:00Z':'2026-12-23T12:05:00Z')});
  const common={generated_at:stamp,source_commit:'a'.repeat(40),source_index_sha256:'b'.repeat(64),
    eligible_ticker_set_sha256:'c'.repeat(64),partition_captured_at:[stamp,stamp,stamp,stamp],
    coverage:{eligible:1948,attempted:1948,distinct:1948,with_ohlcv:1947,daily_chart_evaluable:665,all_partitions_verified:true}};
  await page.route('**/data/heartbeat-geometry-attempt.json*',route=>route.fulfill({json:{...common,
    schema:'vestra_heartbeat_geometry_attempt_v1',status:'incomplete_chart_coverage',source_index_reverified:true}}));
  await page.route('**/data/heartbeat-geometry-watch.json*',route=>complete?route.fulfill({json:{...common,
    schema:'vestra_heartbeat_geometry_watch_daily_v1',...(complete==='unverified'?{}:{chart_session_policy:'known_us_core_session_continuity_v1'}),publication_membership_reverified:true,publication_index_sha256:'d'.repeat(64),
    coverage:{...common.coverage,daily_chart_evaluable:1789},heartbeat_geometry_first_watch:{policy:'heartbeat_geometry_first_watch_v1',
      captured_at:stamp,scope:'observed_recent_same_day_research_only',probability_calibrated:false,fresh_verified_count:0,rows:[]}}}):route.fulfill({status:404}));
  await page.route('**/data/prebreakout-signals.json*',route=>route.fulfill({json:{schema:'vestra_prebreakout_v1',
    early_setup_policy_version:'initial_base_lineage_v2',generated_at:stamp,attempted:500,with_ohlcv:450,signals:[],daily_focus:{status:'none'}}}));
  await page.route('**/data/smallcap-research-summary.json*',route=>route.fulfill({status:404}));
  const text=complete==='unverified'?'Rastreio recente sem confirmação da sessão de fecho':complete?'Rastreio diário concluído · 1789/1948':'Rastreio diário incompleto · 665/1948';
  await page.goto('/index.html');
  const rail=page.getByRole('complementary',{name:'Radar pré-breakout'});
  await expect(rail).toContainText(text);
  await expect(rail.locator('.vi-radar-list').getByRole('button')).toHaveCount(0);
  await page.locator('#navMarket').click();
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base')).toContainText(text);
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base [data-market-ticker]')).toHaveCount(0);
  await expect(page.locator('#marketPrimary .vestra-heartbeat-research')).toHaveCount(0);
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base .vestra-radar-status')).toHaveCount(1);
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base .market-empty')).toHaveCount(0);
  await expect(page.locator('#marketPrimary .market-list > .market-empty')).toHaveCount(0);
  expect((await page.locator('#marketPrimary .vestra-anticipatory-base').boundingBox()).height).toBeLessThan(160);
});

test('iPhone/WebKit: complete daily local-base preparation opens the chart in Home and Market',async({page})=>{
  const row=structuredClone(require('../fixtures/local-base-watch.json'));
  row.daily_partition=0;
  const stamp='2026-12-25T12:03:00Z',now='2026-12-25T12:05:00Z';
  // The actual daily publisher may complete an independent chart read after
  // the last partition's census timestamp (as observed on 31 December).
  row.source_read_at='2026-12-25T12:04:00Z';
  const geometry={policy:'heartbeat_geometry_first_watch_v1',captured_at:stamp,scope:'observed_recent_same_day_research_only',
    probability_calibrated:false,structural_cycle_policy:'heartbeat_prior_cycle_v2',fresh_verified_count:0,rows:[]};
  const invalid=structuredClone(row);invalid.ticker='BROKE';invalid.canonical_identity.ticker='BROKE';invalid.provider_quote.symbol='BROKE';
  invalid.long_context.initial_cycle_context_state='continuation';
  const daily={schema:'vestra_heartbeat_geometry_watch_daily_v1',chart_session_policy:'known_us_core_session_continuity_v1',
    generated_at:stamp,source_commit:'a'.repeat(40),source_index_sha256:'b'.repeat(64),eligible_ticker_set_sha256:'c'.repeat(64),
    publication_membership_reverified:true,publication_index_sha256:'d'.repeat(64),
    coverage:{eligible:1928,attempted:1928,distinct:1928,with_ohlcv:1926,daily_chart_evaluable:1796,all_partitions_verified:true},
    partition_captured_at:[row.verified_at,'2026-12-25T12:01:00Z','2026-12-25T12:02:00Z',stamp],
    heartbeat_geometry_first_watch:geometry,
    heartbeat_local_base_watch:{policy:row.policy,captured_at:stamp,scope:'observed_recent_same_day_research_only',
      research_only:true,no_eligibility_effect:true,probability_calibrated:false,rows:[row,invalid]}};
  await page.clock.install({time:new Date(now)});
  await page.route('**/data/prebreakout-signals.json*',route=>route.fulfill({json:{
    schema:'vestra_prebreakout_v1',chart_session_policy:'known_us_core_session_continuity_v1',
    early_setup_policy_version:'initial_base_lineage_v2',generated_at:row.verified_at,attempted:500,with_ohlcv:450,signals:[],daily_focus:{status:'none'},
    research_observations:{rows:[{ticker:'OTHER',evaluable:false}]},
    heartbeat_geometry_first_watch:{...geometry,captured_at:row.verified_at}}}));
  await page.route('**/data/heartbeat-geometry-watch.json*',route=>route.fulfill({json:daily}));
  await page.route('**/data/heartbeat-geometry-attempt.json*',route=>route.fulfill({status:404}));
  await page.route('**/data/heartbeat-daily-current-research.json*',route=>route.fulfill({status:404}));
  await page.route('**/data/heartbeat-daily-research/**',route=>route.fulfill({status:404}));
  await page.route('**/data/smallcap-research-summary.json*',route=>route.fulfill({json:{
    schema:'vestra_smallcap_research_summary_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:row.verified_at,
    heartbeat_sma150_transition:{policy:'heartbeat_sma150_transition_v1',captured_at:row.verified_at,probability_calibrated:false,rows:[]}}}));
  await page.route(url=>url.pathname==='/market'&&url.searchParams.get('ticker')==='AAPL',route=>
    route.fulfill({headers:{'access-control-allow-origin':'*'},json:{ticker:'AAPL',provider_symbol:'AAPL',exchange:'NMS',currency:'USD',
      quote_type:'EQUITY',price_history_1y:[{date:'2026-12-18',close:98},{date:row.last_session,close:100}]}}));
  await page.goto('/index.html');
  const rail=page.getByRole('complementary',{name:'Radar pré-breakout'});
  const action=rail.getByRole('button',{name:'Abrir dossier pré-breakout de AAPL'});
  await action.scrollIntoViewIfNeeded();
  await expect(action).toBeInViewport();
  await expect(action).toContainText('Em preparação');
  await expect(action).toHaveAttribute('title',/Resistência local ajustada 106/);
  await expect(action).toHaveAttribute('title',/MM150 ainda descendente/);
  expect(await rail.evaluate(el=>{
    const intro=el.previousElementSibling;
    return el.parentElement?.classList.contains('vi-home-overview')&&intro?.classList.contains('vi-opening')&&el.getBoundingClientRect().top>=intro.getBoundingClientRect().bottom-1;
  })).toBe(true);
  expect((await action.boundingBox()).height).toBeLessThan(75);
  expect((await rail.locator('[data-vi-radar-summary]').boundingBox()).height).toBeLessThan(180);
  await expect(page.locator('[data-vi-prebreakout-spotlight]')).toHaveCount(1);
  await expect(rail.locator('[data-vi-prebreakout-spotlight]')).not.toBeVisible();
  await expect(rail.locator('[data-vi-radar-details]')).not.toHaveAttribute('open','');
  await expect(rail).toContainText('Dados de fecho de 24/12');
  const mobileViewport=page.viewportSize();
  await page.setViewportSize({width:1366,height:900});
  await expect(rail).toBeVisible();
  expect(await rail.evaluate(el=>el.getBoundingClientRect().top>=el.previousElementSibling.getBoundingClientRect().bottom-1)).toBe(true);
  await page.setViewportSize(mobileViewport);
  await action.scrollIntoViewIfNeeded();

  await expect(rail.getByRole('button',{name:'Abrir dossier pré-breakout de BROKE'})).toHaveCount(0);
  await action.click();
  const sheet=page.locator('#marketSheet');
  await expect(sheet).toHaveAttribute('data-ticker','AAPL');
  await expect(sheet.getByRole('figure',{name:'Gráfico histórico de AAPL'})).toBeInViewport();
  await page.goto('/index.html');
  await expect(page.getByRole('complementary',{name:'Radar pré-breakout'}).getByRole('button',{name:'Abrir dossier pré-breakout de AAPL'})).toBeVisible();
  await page.locator('#navMarket').click();
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  const panel=page.locator('#marketPrimary .vestra-anticipatory-base');
  const item=panel.locator('[data-market-ticker="AAPL"]');
  await expect(panel).toContainText('Em preparação · base intacta');
  await expect(item).toBeVisible();
  await expect(item).toContainText('Base de 120 sessões');
  await expect(panel.locator('[data-market-ticker="BROKE"]')).toHaveCount(0);
  await item.click();
  await expect(sheet).toHaveAttribute('data-ticker','AAPL');
  await expect(sheet.getByRole('figure',{name:'Gráfico histórico de AAPL'})).toBeInViewport();
  const stale=await page.evaluate(feed=>{
    const slot={schema:'vestra_prebreakout_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:'2026-12-25T12:04:00Z',research_observations:{rows:[{ticker:'AAPL',evaluable:false}]}};
    return globalThis.VestraHeartbeatGeometryWatch.localBase(slot,feed,null,Date.parse('2026-12-25T12:05:00Z')).length;
  },daily);
  expect(stale).toBe(0);
  // A dated archived observation may be read over a verified closure, never
  // become a new signal or survive into the next scheduled market day.
  const closed=await page.evaluate(feed=>{
    const f=globalThis.VestraHeartbeatGeometryWatch;
    const cases=['2026-12-26T12:05:00Z','2026-12-27T23:59:00Z','2026-12-28T00:00:00Z'];
    const later={schema:'vestra_prebreakout_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:'2026-12-26T10:00:00Z',research_observations:{rows:[{ticker:'AAPL',evaluable:false}]}};
    return {days:cases.map(t=>f.localBase(null,feed,null,Date.parse(t)).map(r=>[r.ticker,r.closed_market_archive===true])),
      failedRecheck:f.localBase(later,feed,null,Date.parse(cases[0])).length,
      pending:f.status(null,feed,Date.parse(cases[2]),later)};
  },daily);
  expect(closed.days).toEqual([[['AAPL',true]],[['AAPL',true]],[]]);
  expect(closed.failedRecheck).toBe(0);
  expect(closed.pending).toMatchObject({pending:true,incomplete:false});
  expect(closed.pending.text).toContain('Nova avaliação integral pendente');
  expect(closed.pending.text).toContain('1796/1928 gráficos avaliáveis nessa leitura');
  const newYear=await page.evaluate(feed=>{
    const f=globalThis.VestraHeartbeatGeometryWatch;
    const shifted=JSON.parse(JSON.stringify(feed).replaceAll('2026-12-25','2027-01-01').replaceAll('2026-12-24','2026-12-31'));
    const read=(d,t,slot=null)=>f.localBase(slot,d,null,Date.parse(t)).map(r=>[r.ticker,r.closed_market_archive===true]);
    const days=['2027-01-01T12:03:30Z','2027-01-01T12:05:00Z','2027-01-02T12:05:00Z','2027-01-03T23:59:00Z','2027-01-04T00:00:00Z'];
    const bad=structuredClone(shifted);bad.heartbeat_local_base_watch.rows[0].source_read_at='2027-01-03T13:00:00Z';
    const wrongDay=structuredClone(shifted);wrongDay.heartbeat_local_base_watch.rows[0].source_read_at='2027-01-02T00:01:00Z';
    const old=JSON.parse(JSON.stringify(shifted).replaceAll('2026-12-31','2026-12-30'));
    const later={schema:'vestra_prebreakout_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:'2027-01-02T10:00:00Z',research_observations:{rows:[{ticker:'AAPL',evaluable:false}]}};
    return {days:days.map(t=>read(shifted,t)),future:read(bad,days[2]),wrongDay:read(wrongDay,days[2]),missedSession:read(old,days[2]),failedRecheck:read(shifted,days[2],later)};
  },daily);
  expect(newYear).toEqual({days:[[],[['AAPL',false]],[['AAPL',true]],[['AAPL',true]],[]],future:[],wrongDay:[],missedSession:[],failedRecheck:[]});
  await page.clock.setFixedTime(new Date('2026-12-26T12:05:00Z'));
  await page.goto('/index.html');
  const weekendRail=page.getByRole('complementary',{name:'Radar pré-breakout'});
  await expect(weekendRail).toContainText('Mercado sem nova sessão');
  await expect(weekendRail).toContainText('Último rastreio integral 25/12/2026');
  await expect(weekendRail).toContainText('Dados de fecho de 24/12');
  await expect(page.getByRole('heading',{name:'Radar pré-breakout',exact:true})).toHaveCount(1);
  await expect(weekendRail.locator('[data-vi-prebreakout-spotlight]')).not.toBeVisible();
  await expect(weekendRail.locator('[data-vi-radar-details]')).not.toHaveAttribute('open','');
  await expect(weekendRail.getByRole('button',{name:'Abrir dossier pré-breakout de AAPL'})).toHaveAttribute('title',/Última observação · mercado sem nova sessão/);
  await page.locator('#navMarket').click();
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base [data-market-ticker="AAPL"]')).toContainText('Última observação · mercado sem nova sessão');
  // A fresh rotating research focus must not duplicate itself in Priorities
  // or erase the earlier archive's verified market-closure context.
  await page.unroute('**/data/prebreakout-signals.json*');
  const focusRow={ticker:'MAR',source:'yahoo:daily_ohlcv',early_setup_policy_version:'initial_base_lineage_v2',
    date:'2026-12-24',stage:'pré-breakout',score:85,distancePct:2,breakoutExtensionPct:0,volumeDry:true,vcpConfirmed:true};
  await page.route('**/data/prebreakout-signals.json*',route=>route.fulfill({json:{
    schema:'vestra_prebreakout_v1',chart_session_policy:'known_us_core_session_continuity_v1',
    early_setup_policy_version:'initial_base_lineage_v2',generated_at:'2026-12-26T11:00:00Z',attempted:500,with_ohlcv:450,
    signals:[focusRow],daily_focus:{status:'research_candidate',ticker:'MAR',signal_date:focusRow.date},
    research_observations:{rows:[{ticker:'OTHER',evaluable:false}]},
    heartbeat_geometry_first_watch:{...geometry,captured_at:'2026-12-26T11:00:00Z'}}}));
  await page.goto('/index.html');
  const mixedRail=page.getByRole('complementary',{name:'Radar pré-breakout'});
  await expect(mixedRail.locator('[data-vi-radar-summary] button[data-vestra-ticker="MAR"]')).toBeVisible();
  await expect(mixedRail.locator('[data-vi-radar-summary] button[data-vestra-ticker="AAPL"]')).toContainText('última sessão');
  await expect(mixedRail).toContainText('Último rastreio integral 25/12/2026');
  await expect(mixedRail).toContainText('Dados de fecho de 24/12');
  await expect(page.locator('.vi-priorities .vi-action[data-vestra-go="market"]')).toContainText('Explorar investigação no Mercado');
  await expect(page.locator('.vi-priorities .vi-action[data-vestra-go="market"]')).not.toContainText('MAR');
  await expect(mixedRail.locator('[data-vi-prebreakout-spotlight]')).not.toBeVisible();
  await expect(page.getByRole('heading',{name:'Radar pré-breakout',exact:true})).toHaveCount(1);
  // Monday's rotating report is fresh but the daily full census is not. The
  // old candidate must expire; the status must not suggest today's census ran.
  await page.unroute('**/data/prebreakout-signals.json*');
  await page.route('**/data/prebreakout-signals.json*',route=>route.fulfill({json:{
    schema:'vestra_prebreakout_v1',chart_session_policy:'known_us_core_session_continuity_v1',
    early_setup_policy_version:'initial_base_lineage_v2',generated_at:'2026-12-28T06:00:00Z',attempted:500,with_ohlcv:450,signals:[],daily_focus:{status:'none'},
    research_observations:{rows:[{ticker:'OTHER',evaluable:false}]},
    heartbeat_geometry_first_watch:{...geometry,captured_at:'2026-12-28T06:00:00Z'}}}));
  await page.clock.setFixedTime(new Date('2026-12-28T07:00:00Z'));
  await page.goto('/index.html');
  const pendingRail=page.getByRole('complementary',{name:'Radar pré-breakout'});
  await expect(pendingRail).toContainText('Nova avaliação integral pendente');
  await expect(pendingRail.getByRole('button',{name:'Abrir dossier pré-breakout de AAPL'})).toHaveCount(0);
  await page.locator('#navMarket').click();
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base')).toContainText('Nova avaliação integral pendente');
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base [data-market-ticker="AAPL"]')).toHaveCount(0);
});

