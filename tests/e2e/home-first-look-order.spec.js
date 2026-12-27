const {test,expect}=require('@playwright/test');

test('iPhone/WebKit: first look is wealth, barometer, news, horizontal agenda, portfolio', async ({page})=>{
 await page.setViewportSize({width:390,height:844});
 await page.goto('/index.html');
 const home=page.locator('#vestraIntelligenceHome');
 await expect(home).toBeVisible({timeout:20000});
 const report=await home.evaluate(host=>{
  const names=['.vi-wealth','.vi-market-reading','.vi-news-reading','.vi-events-reading','.vi-priorities','.vi-risk-reading'];
  const sections=names.map(selector=>host.querySelector(selector));
  const rail=host.querySelector('.vi-events-reading .vi-editorial-rail');
  const style=getComputedStyle(rail);
  return {
   present:sections.map(Boolean),
   order:sections.map(el=>el?.getBoundingClientRect().top),
   strip:!!host.querySelector('.vi-signal-strip'),
   overflowX:style.overflowX, snap:style.scrollSnapType,
   railWidth:rail.clientWidth,
   tileWidth:rail.querySelector('.vi-editorial-tile')?.getBoundingClientRect().width??0
  };
 });
 expect(report.present).toEqual([true,true,true,true,true,true]);
 for(let i=1;i<report.order.length;i++)
  expect(report.order[i], 'reading order '+i).toBeGreaterThan(report.order[i-1]);
 expect(report.strip).toBe(false);
 const editorial=await home.evaluate(host=>{
  const cards=Array.from(host.querySelectorAll('.vi-canonical-sections > .vi-canonical-card'));
  const heading=host.querySelector('.vi-headline');
  const wealth=host.querySelector('.vi-wealth');
  return {
   cards:cards.map(el=>({radius:getComputedStyle(el).borderTopLeftRadius,shadow:getComputedStyle(el).boxShadow})),
   wealthWidth:wealth.getBoundingClientRect().width,
   leadWidth:host.querySelector('.vi-lead').getBoundingClientRect().width,
   headingFont:parseFloat(getComputedStyle(heading).fontSize),
   headingFamily:getComputedStyle(heading).fontFamily
  };
 });
 expect(editorial.cards).toHaveLength(3);
 for(const card of editorial.cards){
  expect(card.radius).toBe('0px');
  expect(card.shadow).toBe('none');
 }
 expect(editorial.wealthWidth).toBeGreaterThan(editorial.leadWidth*0.8);
 expect(editorial.headingFont).toBeGreaterThan(20);
 expect(editorial.headingFamily).toContain('Georgia');
 const tokens=await home.evaluate(host=>{
  const cs=getComputedStyle(document.documentElement);
  const first=host.querySelector('.vi-canonical-sections > .vi-canonical-card');
  return {
   divider:cs.getPropertyValue('--vestra-editorial-divider-dark').trim(),
   border:getComputedStyle(first).borderBottomColor,
   focus:cs.getPropertyValue('--vestra-editorial-focus-gold').trim()
  };
 });
 expect(tokens.divider).toBe('rgba(200,223,208,.22)');
 expect(tokens.border).toBe('rgba(200, 223, 208, 0.22)');
 expect(tokens.focus).toBe('#d7bc89');
 const directChildren=await home.evaluate(host=>Array.from(host.querySelector('.vi-canonical-sections')?.children||[]).map(el=>
  el.classList.contains('vi-market-reading')?'market':
  el.classList.contains('vi-news-reading')?'news':
  el.classList.contains('vi-events-reading')?'events':'unexpected'));
 expect(directChildren).toEqual(['market','news','events']);
 expect(report.overflowX).toBe('auto');
 expect(report.snap).toContain('x');
 await expect(home.locator('.vi-events-reading .vi-editorial-rail')).toHaveAttribute('tabindex','0');
 await expect(home.locator('.vi-events-reading .vi-editorial-rail')).toHaveAttribute('role','region');
 // Fixture isolates the horizontal interaction from asynchronous calendar feeds.
 const scroll = await home.evaluate(host=>{
  const rail=host.querySelector('.vi-events-reading .vi-editorial-rail');
  rail.replaceChildren();
  for(let i=0;i<3;i++){
   const card=document.createElement('div');
   card.className='vi-editorial-tile';
   card.textContent='Evento de teste '+(i+1);
   rail.appendChild(card);
  }
  const before=rail.scrollLeft;
  const available=rail.scrollWidth-rail.clientWidth;
  rail.scrollTo({left:available,behavior:'instant'});
  return {before,after:rail.scrollLeft,available};
 });
 expect(scroll.available).toBeGreaterThan(0);
 expect(scroll.after).toBeGreaterThan(scroll.before);
 await expect(home.locator('.vi-priorities .vi-action')).toHaveCount(3);
});

test('iPhone: a single radar follows the overview, with rotating evidence inside the collapsed disclosure',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 await page.goto('/index.html');
 const home=page.locator('#vestraIntelligenceHome');
 await expect(home).toBeVisible({timeout:20000});
 const radar=home.locator('[data-vi-opening-radar]');
 await expect(radar).toBeVisible({timeout:20000});
 await expect(home.locator('[data-vi-prebreakout-spotlight]')).toHaveCount(1);
 await expect(radar.locator('[data-vi-prebreakout-spotlight]')).toHaveCount(1);
 await expect(radar.locator('[data-vi-prebreakout-spotlight]')).not.toBeVisible();
 await expect(radar.locator('[data-vi-radar-details]')).not.toHaveAttribute('open','');
 const order=await radar.evaluate(el=>({after:el.previousElementSibling?.classList.contains('vi-opening')&&el.getBoundingClientRect().top>=el.previousElementSibling.getBoundingClientRect().bottom-1}));
 expect(order.after).toBe(true);
});

for (const observed of [
 {at:'2026-12-08T03:34:22.863551+00:00',attempted:400,any:399,evaluable:284,universe:1372,all:1614,scoped:1319,outside:295,coverage:96.14},
 {at:'2026-12-10T20:52:44.798206+00:00',attempted:452,any:450,evaluable:362,universe:1708,all:1651,scoped:1619,outside:32,coverage:94.79},
 {at:'2026-12-15T05:14:09.820264+00:00',attempted:500,any:499,evaluable:365,universe:1916,all:1785,scoped:1781,outside:4,coverage:92.95,badBars:67,badPct:13.4},
 {at:'2026-12-16T03:18:00.273184+00:00',attempted:500,any:500,evaluable:15,universe:1916,all:1132,scoped:1132,outside:0,coverage:59.08,badBars:463,badPct:92.6,trailing:426,missingClose:429},
]) {
 test(`Home radar shows reconciled coverage from ${observed.at.slice(0,10)}`,async({page})=>{
  // Fields from the immutable canonical reports at 1f608ac2 and 5a6a1592.
  await page.clock.setFixedTime(new Date(Date.parse(observed.at)+60*60*1000));
  await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({json:{
   schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',
   generated_at:observed.at,attempted:observed.attempted,with_ohlcv:observed.any,signals:[],
   eligible_universe:observed.universe,coverage_scope:'rotating_single_scan_slot_not_full_universe',
   coverage_audit_24h:{window_hours:24,distinct_ohlcv_tickers:observed.all,
    current_eligible_verified_distinct:observed.scoped,outside_current_universe_distinct:observed.outside,
    eligible_universe:observed.universe,coverage_pct:observed.coverage},
   scan_quality_audit:{observed_24h_coverage_pct:observed.coverage,
    hard_invalid_ohlcv_slot_rows:observed.badBars,hard_invalid_ohlcv_slot_pct:observed.badPct,
    hard_invalid_ohlcv_denominator:'attempted_slot_tickers',ohlcv_integrity_alert:false},
   scan_slot_telemetry:{rows_attempted:observed.attempted,rows_with_any_ohlcv:observed.any,rows_evaluable:observed.evaluable},
   invalid_ohlcv_detail_audit:observed.trailing ? {scope:'first_invalid_bar_in_current_slot',
    first_rejected_rows:observed.missingClose,reason_counts:{invalid_or_missing_close:observed.missingClose},
    missing_close_bar_location_counts:{trailing:observed.trailing}} : undefined,
   daily_focus:{status:'no_qualified_setup',ticker:null,probability_calibrated:false},
  }}));
  await page.goto('/index.html');
  const radar=page.locator('#vestraIntelligenceHome [data-vi-prebreakout-spotlight]');
  await expect(radar).toContainText(`${observed.evaluable}/${observed.attempted} avaliáveis neste ciclo`);
  await expect(radar).toContainText(`Cobertura OHLCV 24h: ${observed.scoped}/${observed.universe} (${String(observed.coverage).replace('.',',')}%)`);
  if (observed.all !== observed.scoped) await expect(radar).not.toContainText(`${observed.all}/${observed.universe}`);
  if(observed.badBars)await expect(radar).toContainText(`${observed.badBars}/${observed.attempted} históricos rejeitados por inconsistências OHLCV`);
  else await expect(radar).not.toContainText('históricos rejeitados');
  await expect(radar.locator('.vi-pb-heading')).toHaveText(observed.trailing ?
    'Pré-breakout: leitura limitada pelos dados' : 'Sem candidato canónico validado');
  if (observed.trailing) await expect(radar).toContainText('Faltaram preços no fim de 426 dos 500 históricos.');
  await expect(radar.locator('.vi-pb-action')).toHaveCount(0);
 });
}

for (const [label, reportPolicy, rowPolicy, candidateVisible] of [
 ['blocks a previous report policy', 'legacy', 'initial_base_lineage_v2', false],
 ['blocks a previous candidate policy in a current report', 'initial_base_lineage_v2', 'legacy', false],
 ['keeps a candidate verified under the current policy', 'initial_base_lineage_v2', 'initial_base_lineage_v2', true],
]) {
 test(`Home radar ${label}`, async ({page})=>{
  const generated = '2026-12-14T22:37:39.077Z';
  await page.clock.setFixedTime(new Date('2026-12-14T22:42:00Z'));
  await page.route('**/data/prebreakout-signals.json', route=>route.fulfill({json:{
   schema:'vestra_prebreakout_v1',early_setup_policy_version:reportPolicy,
   generated_at:generated,attempted:500,with_ohlcv:500,
   signals:[{ticker:'MAR',early_setup_policy_version:rowPolicy,source:'yahoo:daily_ohlcv',
     date:'2026-12-11',stage:'compressão',score:52,breakoutExtensionPct:-4.06,
     distancePct:4.23,vcpConfirmed:true,volumeDry:false}],
   daily_focus:{status:'no_qualified_setup',ticker:null,probability_calibrated:false},
  }}));
  await page.goto('/index.html');
  const radar=page.locator('#vestraIntelligenceHome [data-vi-prebreakout-spotlight]');
  await expect(radar.locator('.vi-pb-heading')).toHaveText(reportPolicy==='legacy'
    ? 'Radar a atualizar' : 'Sem candidato canónico validado');
  await page.locator('[data-vi-radar-details] > summary').click();
  await expect(radar.getByRole('button',{name:'Investigar MAR no Mercado'}))
    .toHaveCount(candidateVisible ? 1 : 0);
  await expect(radar.locator('.vi-pb-action')).toHaveCount(0);
 });
}

test('Home shows fresh scanner chart-review candidates without promoting a rejected breakout',async({page})=>{
 const generated='2026-12-22T09:00:00Z', session='2026-12-21';
 await page.clock.setFixedTime(new Date('2026-12-22T12:00:00Z'));
 const candidate={ticker:'FRESH',policy:'daily_chart_review_v1',status:'observed',source:'yahoo:daily_ohlcv',
  research_only:true,probability:null,unbroken_recent_pivot:true,cap_group_index_units:'small_caps',
  verified_at:generated,last_session:session,close:100,pivot:104,distance_pct:4,base_sessions:100,
  atr_ratio:.75,realized_vol_ratio:.8,volume_ratio:.7,obv:.15,cmf:.08,ma150_slope10_pct:.5,usd_turnover20:2e6,
  watch_base_evidence:{schema:'vestra_watch_pre_pivot_evidence_v1',research_only:true,
   basis:'yahoo_auto_adjusted_daily_ohlcv_at_capture',adjusted_close:100,adjusted_pivot:104,
   observed_session:session,base_sessions:100,closed_bar_sha256:'a'.repeat(64),confirmed_breakout_sessions:[],
   initial_watch_lineage_policy:'no_recent_closed_range_break_v1',initial_watch_price_breakouts:[],
   state:'verified_pre_pivot',prior_breakout_history_complete:true,reference_lookback_sessions:40,history_sessions:141}};
 await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({json:{
  schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',generated_at:generated,
  attempted:500,with_ohlcv:499,signals:[],daily_focus:{status:'no_qualified_setup',ticker:null},
  daily_chart_review:{policy:'daily_chart_review_v1',captured_at:generated,scope:'rolling_18h_observed_cross_slot',
   probability_calibrated:false,rows:[candidate,{...candidate,ticker:'STALE',verified_at:'2026-12-21T12:00:00Z'},
    {...candidate,ticker:'BROKE',watch_base_evidence:{...candidate.watch_base_evidence,initial_watch_price_breakouts:[{session}]}}]}
 }}));
 await page.goto('/index.html');
 const radar=page.locator('#vestraIntelligenceHome [data-vi-prebreakout-spotlight]');
 await page.locator('[data-vi-radar-details] > summary').click();
 const list=radar.locator('[data-vi-daily-chart-review]');
 await expect(list.getByRole('button',{name:'Investigar FRESH no Mercado'})).toBeVisible();
 await expect(list.locator('button')).toHaveCount(1);
 await expect(list).toContainText('Sem probabilidade calibrada');
 await expect(radar.locator('.vi-pb-heading')).toHaveText('Sem candidato canónico validado');
 await expect(radar.locator('.vi-pb-action')).toHaveCount(0);
});

test('Home keeps a canonical focus in the single compact radar without opening technical details',async({page})=>{
 const generated='2026-12-14T22:37:39.077Z',session='2026-12-11';
 await page.clock.setFixedTime(new Date('2026-12-14T22:42:00Z'));
 await page.route('**/data/heartbeat-geometry-watch.json*',r=>r.fulfill({status:404}));
 await page.route('**/data/heartbeat-geometry-attempt.json*',r=>r.fulfill({status:404}));
 await page.route('**/data/smallcap-research-summary.json*',r=>r.fulfill({status:404}));
 await page.route('**/data/prebreakout-signals.json*',r=>r.fulfill({json:{
   schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',
   generated_at:generated,attempted:400,with_ohlcv:399,
   signals:[{ticker:'MAR',early_setup_policy_version:'initial_base_lineage_v2',source:'yahoo:daily_ohlcv',
     date:session,stage:'compressão',score:52,breakoutExtensionPct:-4.06,distancePct:4.23,vcpConfirmed:true,volumeDry:false}],
   daily_focus:{status:'research_candidate',ticker:'MAR',signal_date:session,selection_tier:'developing_setup'}
 }}));
 await page.goto('/index.html');
 const rail=page.getByRole('complementary',{name:'Radar pré-breakout'});
 await expect(rail.locator('.vi-radar-list button[data-vestra-ticker="MAR"]')).toBeVisible();
 await expect(rail.locator('.vi-radar-list button')).toHaveCount(1);
 await expect(rail.locator('[data-vi-radar-details]')).not.toHaveAttribute('open','');
 await expect(rail.locator('[data-vi-prebreakout-spotlight]')).not.toBeVisible();
});
