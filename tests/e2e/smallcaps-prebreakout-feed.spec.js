const {test,expect}=require('@playwright/test');
const fs=require('fs');
const path=require('path');

test('iPhone: verified independent small-cap setup appears in the existing opportunity card',async({page})=>{
  // This journey supplies only legacy/slot fixtures; the independent daily feed
  // has its own integration cases and must not leak real production rows here.
  await page.route('**/data/heartbeat-geometry-watch.json*',route=>route.fulfill({status:404}));
  const index=JSON.parse(fs.readFileSync(path.join(__dirname,'../../data/stocks-index.json'),'utf8'));
  const stock=index.stocks.find(s=>Number(s.market_cap)>=100000000&&Number(s.market_cap)<500000000&&
    !['ETF','FUND','MUTUALFUND','CRYPTO'].includes(String(s.quote_type||'').toUpperCase()));
  expect(stock).toBeTruthy();
  const stamp=new Date().toISOString(),date=stamp.slice(0,10);
  const signal={ticker:stock.ticker,date,stage:'pré-breakout',score:73,widthPct:9.5,
    priorWidthPct:21.2,distancePct:2.1,resistance:12.5,volumeConfirmed:false,
    volumeDry:true,vcpConfirmed:true,goldenCrossRecent:false,
    source:'yahoo:smallcap_daily_ohlcv',currencyVerified:'USD',
    marketCapUSD:stock.market_cap,spreadVerified:false,earningsRiskGate:'unknown'};
  await page.route('**/data/breakout-lab-smallcap-ohlcv-research.json',route=>route.fulfill({
    status:200,contentType:'application/json',body:JSON.stringify({
      schema:'vestra_breakout_lab_smallcap_ohlcv_research_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,
      status:'observed_research_only_not_breakout_signals',
      signals:[signal]})
  }));
  const heartbeat={ticker:stock.ticker,breakout_already_observed:false,probability:null,
    score_kind:'heuristic_not_calibrated',setup_score:75,evidence_weight_pct:100,
    close:10,ma150:9,resistance:11,ma150_slope10_pct:1,sessions_since_cross:5,
    verified_at:stamp,last_session:date,heartbeat_turns:5,distance_pct:10};
  const geometry={policy:'geometry_watch_v1',status:'observed',research_only:true,probability:null,
    geometry_pass:true,alternative_pass:true,quality_policy:'ordinal_experimental_not_calibrated',
    accumulation_strength:'concordant',realized_vol_ratio:.55,unbroken_recent_pivot:true,
    close:10,pivot:11,distance_pct:10,base_sessions:120,atr_ratio:.91,usd_turnover20:2000000,
    cap_group_index_units:'small_caps',last_session:date,risk_gate:'unknown',relative_strength_pct:null,
    watch_base_evidence:{schema:'vestra_watch_pre_pivot_evidence_v1',state:'verified_pre_pivot',
      research_only:true,basis:'yahoo_auto_adjusted_daily_ohlcv_at_capture',
      adjusted_close:10,adjusted_pivot:11,observed_session:date,base_sessions:120,
      closed_bar_sha256:'a'.repeat(64),confirmed_breakout_sessions:[],
      initial_watch_lineage_policy:'no_recent_closed_range_break_v1',initial_watch_price_breakouts:[],
      prior_breakout_history_complete:true,reference_lookback_sessions:40,history_sessions:161}};
  const blocked={...geometry,watch_base_evidence:{...geometry.watch_base_evidence,
    state:'confirmed_prior_breakout',confirmed_breakout_sessions:[date]}};
  await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({
    status:200,contentType:'application/json',body:JSON.stringify({
      schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',
      generated_at:stamp,signals:[],research_observations:{rows:[{ticker:stock.ticker,evaluable:true,last_session:date,first_rejection:'base_width',geometry_watch:geometry},
        {ticker:'BROKE',evaluable:true,last_session:date,geometry_watch:blocked},
        {ticker:'LOWVOL',evaluable:true,last_session:date,geometry_watch:{...geometry,
          watch_base_evidence:{...geometry.watch_base_evidence,initial_watch_price_breakouts:[{session:date}]} }},
        {ticker:'RESET',evaluable:true,last_session:date,geometry_watch:{...geometry,new_base_after_confirmed_breakout:{}}},
        {ticker:'OLDCHECK',evaluable:true,last_session:date,anticipatory_base:{...geometry,policy:'anticipatory_base_v1',
          watch_base_evidence:{...geometry.watch_base_evidence,initial_watch_lineage_policy:undefined}}}]},recovery_setup_rankings:{scope:'rolling_36h_last_observation',
      probability_calibrated:false,small_caps:[heartbeat],mid_large_caps:[]}})}));
  await page.goto('/index.html');
  await page.waitForFunction(()=>typeof window.setView==='function');
  await page.evaluate(()=>window.setView('market'));
  const chip=page.locator('#viewMarket [data-vestra-lens="smallcap_breakout"]');
  await expect(chip).toBeVisible({timeout:20000});
  await chip.click();
  const rows=page.locator('#marketPrimary .market-list .market-row[data-market-ticker]');
  await expect(rows).toHaveCount(1,{timeout:20000});
  await expect(rows.first()).toContainText(stock.ticker);
  const recovery=page.locator('#marketPrimary .vestra-heartbeat-research');
  await expect(recovery).toHaveCount(0); // No empty Heartbeat box above a valid strict setup.
  // General pre-breakout must include small caps, not only the empty larger-cap sleeve.
  const general=page.locator('#viewMarket [data-vestra-lens="breakout"]');
  await general.click();
  const early=page.locator('#marketPrimary .vestra-anticipatory-base');
  await expect(early.locator('[data-market-ticker]')).toHaveCount(1);
  await expect(early).toContainText(stock.ticker);
  await expect(early).toContainText('Acumulação concordante');
  await expect(early).toContainText('Observações para investigação, não sinais de entrada.');
  const experimental=early.locator('[data-market-ticker]').first();
  await expect(experimental).toContainText('Pré-breakout estrito: não passou, porque a amplitude da base não cumpriu o critério.');
  await expect(experimental).toContainText('Risco fundamental por avaliar');
  await expect(experimental).toContainText('Força relativa por confirmar');
  await expect(experimental.locator('.ux453-entry')).toHaveCount(0);
  // The legacy recent-base chart is not current-cycle proof. It must remain
  // accessible, but never appear as an open initial pre-breakout proposal.
  const legacy=early.locator('details').filter({hasText:'Outros padrões · ciclo longo não confirmado'});
  await expect(legacy).toHaveCount(1);
  await expect(experimental).not.toBeVisible();
  await legacy.locator('summary').click();
  await expect(experimental).toBeVisible();
  await legacy.locator('summary').click();
  await expect(experimental).not.toBeVisible();

  await expect(early).toContainText('Pré-pivot observado · Resistência ajustada 11');
  await expect(early).not.toContainText('BROKE');
  await expect(recovery.locator('[data-market-ticker]')).toHaveCount(0);
  await expect(page.locator('#marketPrimary .vestra-rejected-research[open]')).toHaveCount(0);
  await expect(page.locator('#viewMarket [data-market-mode="smallcaps"]')).toHaveCount(0);
});

const smallcapCycle = {
  schema:'vestra_breakout_lab_smallcap_ohlcv_research_v1',chart_session_policy:'known_us_core_session_continuity_v1',
  status:'observed_research_only_not_breakout_signals',
  // Frozen fields from 553acfa, 2026-12-13 17:48 UTC. Rolling and cycle counts
  // have different denominators; neither is a count of investable signals.
  universe_100m_2b_count:1346, coverage_window_hours:96, evaluable_ohlcv:609,
  universe_coverage_pct:45.25, provider_tickers_attempted:96,
  provider_attempt_status_counts:{
    evaluable_ohlcv:7, zero_volume_interrupted_history:77,
    currency_not_verified_usd:1, insufficient_ohlcv:2, invalid_ohlcv:9
  },
  validated_prebreakout_setups:0, signals:[],
};

async function openSmallcapCycle(page, fields={}) {
  await page.route('**/data/breakout-lab-smallcap-ohlcv-research.json',route=>route.fulfill({
    json:{...smallcapCycle,generated_at:new Date().toISOString(),...fields},
  }));
  await page.goto('/index.html');
  await page.waitForFunction(()=>window.__vestraAppHydrated===true);
  await page.locator('#navMarket').click();
  await page.locator('#viewMarket [data-vestra-lens="smallcap_breakout"]').click();
  return page.locator('#marketPrimary .market-list > .market-empty');
}

test('iPhone Small Caps separates 96h OHLCV coverage from the latest cycle',async({page})=>{
  const empty=await openSmallcapCycle(page);
  await expect(empty).toContainText('Sem small caps em pré-breakout elegíveis na amostra observada.');
  await expect(empty).toContainText('OHLCV avaliável nas últimas 96 h: 609/1346 ações.');
  await expect(empty).toContainText('Último ciclo: 7/96 avaliáveis; 77 com histórico de volume interrompido.');
  await expect(empty).toContainText('Não representa todo o universo.');
  await expect(page.locator('#marketPrimary .market-list .market-row[data-market-ticker]')).toHaveCount(0);
});

test('iPhone Small Caps quarantines a recent publication without session validation',async({page})=>{
  const empty=await openSmallcapCycle(page,{chart_session_policy:null});
  await expect(empty).toContainText('relatório sem confirmação da sessão de fecho');
  await expect(empty).not.toContainText('Sem small caps em pré-breakout elegíveis');
});
test('iPhone Small Caps reports missing US sessions and zero evaluable charts',async({page})=>{
  const empty=await openSmallcapCycle(page,{provider_attempt_status_counts:{
    known_us_sessions_incomplete:96
  }});
  await expect(empty).toContainText('96/96 históricos com sessões americanas em falta');
  await expect(empty).toContainText('0/96 avaliáveis neste ciclo');
  await expect(empty).not.toContainText('Sem small caps em pré-breakout elegíveis');
});

test('iPhone Small Caps keeps legacy coverage and rejects malformed cycle counts',async({page})=>{
  const empty=await openSmallcapCycle(page,{
    evaluable_ohlcv:'609', provider_attempt_status_counts:{evaluable_ohlcv:7,zero_volume_interrupted_history:97},
  });
  await expect(empty).toContainText('Cobertura OHLCV observada: 45.3%.');
  await expect(empty).toContainText('Último ciclo: 7/96 avaliáveis.');
  await expect(empty).not.toContainText('609/1346');
  await expect(empty).not.toContainText('volume interrompido');
});

test('iPhone Small Caps never shows latest-cycle counts from a stale report',async({page})=>{
  const empty=await openSmallcapCycle(page,{generated_at:'2025-01-01T00:00:00Z'});
  await expect(empty).toContainText('relatório técnico desatualizado');
  await expect(empty).not.toContainText('609/1346');
  await expect(empty).not.toContainText('7/96');
});

test('an open Market expires Heartbeat rows and recovers the published pre-breakout without a reload',async({page})=>{
  const start=Date.UTC(2026,11,13,20,30);
  const hours=60*60*1000;
  const iso=ms=>new Date(ms).toISOString();
  const observation=(ticker,verified)=>({ticker,breakout_already_observed:false,probability:null,
    policy:'heartbeat_sma150_transition_v1',stage:'first_close_above_sma150',source:'yahoo:daily_ohlcv',
    cap_group:'small_caps',close:10,ma150:9.9,resistance:10.4,atr14_pct:2,ma150_distance_pct:-1,
    ma50:9.7,ma50_5_sessions_ago:9.6,ma50_turn_age_sessions:1,ma50_turn_session:'2026-12-10',
    ma50_turn_levels:[9.6,9.5,9.7],recent_below_ma150_sessions:19,same_close_price_resistance_break:false,
    usd_turnover20:2_000_000,verified_at:iso(verified),last_session:'2026-12-11',
    pre_pivot_demand:{policy:'heartbeat_pre_pivot_demand_v2',stage:'watch_before_breakout',
      probability:null,last_session:'2026-12-11',adjusted_close:10,adjusted_pivot:10.4,
      verified_recent_range_break_count:0,volume_ratio_10_to_30:1.2,
      up_session_volume_ratio_10_to_30:1.4,up_session_volume_share_10:.65}});
  const report=(generated,rows)=>({schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',
    generated_at:iso(generated),signals:[],heartbeat_sma150_transition:{policy:'heartbeat_sma150_transition_v1',
      captured_at:iso(generated),probability_calibrated:false,rows}});
  const older=observation('OLDER',start-36*hours+5*60*1000);
  const recent=observation('RECENT',start-35*hours);
  const next=observation('NEW',start+60*60*1000);
  let published=report(start-35*hours,[older,recent]);
  await page.clock.install({time:new Date(start)});
  await page.addInitScript(()=>{
    const fetch=window.fetch;
    window.__marketPrebreakoutRequests=0;
    window.fetch=(url,options)=>{
      // The Home radar requests the same file via './data/…'; count only Market.
      if(url==='data/prebreakout-signals.json')window.__marketPrebreakoutRequests++;
      return fetch.call(window,url,options);
    };
  });
  const requests=()=>page.evaluate(()=>window.__marketPrebreakoutRequests);
  await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({json:published}));
  await page.goto('/index.html');
  await page.waitForFunction(()=>window.__vestraAppHydrated===true);
  await page.locator('#navMarket').click();
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  const heartbeat=page.locator('#marketPrimary .vestra-heartbeat-research');
  await expect(heartbeat.locator('[data-market-ticker]')).toHaveCount(1);
  await expect(heartbeat.locator('[data-market-ticker="OLDER"]')).toHaveCount(0);
  expect(await requests()).toBe(1);

  await page.clock.fastForward(6*60*1000);
  await expect(heartbeat.locator('[data-market-ticker="OLDER"]')).toHaveCount(0);
  await expect(heartbeat.locator('[data-market-ticker="RECENT"]')).toBeVisible();
  expect(await requests()).toBe(1);

  await page.clock.fastForward(55*60*1000);
  await expect(page.locator('#marketPrimary .market-list')).toContainText('último relatório publicado está desatualizado');
  await expect(heartbeat).toHaveCount(0);
  expect(await requests()).toBe(1);

  published=report(start+60*60*1000,[next]);
  await page.evaluate(()=>{
    document.dispatchEvent(new Event('visibilitychange'));
    window.dispatchEvent(new Event('pageshow'));
  });
  await expect(heartbeat.locator('[data-market-ticker="NEW"]')).toBeVisible();
  await expect(heartbeat.locator('[data-market-ticker]')).toHaveCount(1);
  await expect(page.locator('#marketPrimary .market-list')).toContainText('Sem sinais de pré-breakout elegíveis');
  expect(await requests()).toBe(2);
});

test('iPhone Market distinguishes impaired general and Small Caps scans from no signals',async({page})=>{
  const generated_at='2026-12-16T08:45:08.224570+00:00';
  await page.clock.setFixedTime(new Date('2026-12-16T09:26:00Z'));
  await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({json:{
    schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',
    generated_at,signals:[],scan_slot_telemetry:{rows_attempted:500,rows_evaluable:156},
    invalid_ohlcv_detail_audit:{scope:'first_invalid_bar_in_current_slot',first_rejected_rows:337,
      reason_counts:{invalid_or_missing_close:337},missing_close_bar_location_counts:{trailing:335}},
    coverage_audit_24h:{coverage_pct:48.23,current_eligible_verified_distinct:924,eligible_universe:1916},
  }}));
  const empty=await openSmallcapCycle(page,{
    generated_at:'2026-12-16T09:15:14.654563+00:00',universe_100m_2b_count:1433,
    evaluable_ohlcv:482,universe_coverage_pct:33.64,
    provider_attempt_status_counts:{invalid_ohlcv:94,zero_volume_interrupted_history:2},
  });
  await expect(empty).toContainText('Small Caps: leitura limitada pelos dados. 94/96 históricos OHLCV inválidos. 0/96 avaliáveis neste ciclo.');
  await expect(empty).toContainText('OHLCV avaliável nas últimas 96 h: 482/1433 ações.');
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  await expect(empty).toContainText('Pré-breakout: leitura limitada pelos dados. Faltaram preços no fim de 335 dos 500 históricos.');
  await expect(empty).toContainText('Último ciclo: 156/500 avaliáveis.');
  await expect(empty).toContainText('924/1916');
  await expect(page.locator('#marketPrimary .market-list .market-row[data-market-ticker]')).toHaveCount(0);
});

test('Market keeps a prior price-only break out of unbroken VCP research',async({page})=>{
  // Bind both independent daily endpoints so the compact-cycle disclosure
  // is exercised deterministically, without inheriting dated production data.
  const stamp='2026-12-24T12:00:00Z',date=stamp.slice(0,10);
  await page.clock.install({time:new Date('2026-12-24T12:05:00Z')});
  await page.route('**/data/heartbeat-geometry-watch.json*',route=>route.fulfill({status:404}));
  await page.route('**/data/heartbeat-geometry-attempt.json*',route=>route.fulfill({json:{
    schema:'vestra_heartbeat_geometry_attempt_v1',status:'incomplete_chart_coverage',
    chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,source_index_reverified:true,
    source_commit:'a'.repeat(40),source_index_sha256:'b'.repeat(64),eligible_ticker_set_sha256:'c'.repeat(64),
    coverage:{eligible:1000,attempted:1000,distinct:1000,with_ohlcv:1000,daily_chart_evaluable:600,all_partitions_verified:true},
    partition_captured_at:[stamp,stamp,stamp,stamp]
  }}));
  const proof={research_only_no_eligibility_or_score_effect:true,
    unbroken_prebreakout_position:true,initial_base_closed_range_policy:'closed_range_break_v2',
    prior_confirmed_breakouts_in_base:0,prior_closed_range_breakout_count_in_base:0,
    first_closed_range_breakout_session_in_base:null};
  const item={evaluable:true,last_session:date,adjusted_close:12.5,
    first_rejection:'moving_average_structure',ma_failed_checks:['ma50'],
    geometry_shadow:{research_only_not_eligibility:true,base_width_pass:true,
      contractions_pass:false,base_width_pct:14},research_prebreakout_lineage:proof};
  await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({json:{
    schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',
    generated_at:stamp,signals:[],research_observations:{
      point_in_time_capture_not_historical_reconstruction:true,rows:[
        {...item,ticker:'INTACT'},
        {...item,ticker:'PRICEONLY',research_prebreakout_lineage:{...proof,
          prior_closed_range_breakout_count_in_base:1,first_closed_range_breakout_session_in_base:date}},
        {...item,ticker:'UNVERIFIED',research_prebreakout_lineage:{...proof,
          initial_base_closed_range_policy:undefined}}
      ]}}}));
  await page.goto('/index.html');
  await page.waitForFunction(()=>window.__vestraAppHydrated===true);
  await page.evaluate(()=>window.setView('market'));
  await page.locator('#viewMarket [data-vestra-lens="breakout"]').click();
  const research=page.locator('#marketPrimary .vestra-rejected-research');
  await expect(page.locator('#marketPrimary .vestra-radar-status')).toContainText('Rastreio diário incompleto · 600/1000');
  await expect(page.locator('#marketPrimary .vestra-cycle-detail')).toHaveCount(1);
  await expect(page.locator('#marketPrimary .vestra-cycle-detail')).not.toHaveAttribute('open','');
  await expect(research).toHaveCount(1);
  await research.locator('summary').click();
  await expect(research.locator('[data-market-ticker="INTACT"]')).toContainText('OBSERVAÇÃO');
  const moved=research.locator('[data-market-ticker="PRICEONLY"]');
  await expect(moved).toContainText('CONTINUAÇÃO');
  await expect(moved).toContainText('Fecho acima da faixa anterior em '+date);
  await expect(research.locator('[data-market-ticker="UNVERIFIED"]')).toHaveCount(0);
  await expect(page.locator('#marketPrimary .vestra-anticipatory-base [data-market-ticker]')).toHaveCount(0);
});

test('Heartbeat separates first above close and approaching watch; rejects broken or aged recovery',async({page})=>{
  const now=new Date('2026-12-18T02:25:00Z'), stamp=now.toISOString(), day='2026-12-17';
  await page.clock.install({time:now});
  const index=JSON.parse(fs.readFileSync(path.join(__dirname,'../../data/stocks-index.json'),'utf8'));
  const [overlap,distinct]=index.stocks.filter(s=>Number(s.market_cap)>=100000000&&Number(s.market_cap)<500000000&&
    /^[A-Z0-9.-]{1,16}$/.test(s.ticker)&&!['ETF','FUND','MUTUALFUND','CRYPTO'].includes(String(s.quote_type||'').toUpperCase()))
    .filter((stock,i,rows)=>rows.findIndex(s=>s.ticker===stock.ticker)===i);
  expect(overlap).toBeTruthy();
  expect(distinct).toBeTruthy();
  const strict=stock=>({ticker:stock.ticker,date:day,stage:'pré-breakout',score:73,widthPct:9.5,
    priorWidthPct:21.2,distancePct:2.1,resistance:12.5,volumeConfirmed:false,
    volumeDry:true,vcpConfirmed:true,goldenCrossRecent:false,source:'yahoo:smallcap_daily_ohlcv',
    currencyVerified:'USD',marketCapUSD:stock.market_cap,spreadVerified:false,earningsRiskGate:'unknown'});
  const proof={stage:'watch_before_breakout',policy:'heartbeat_pre_pivot_demand_v2',probability:null,
    last_session:day,adjusted_close:100,adjusted_pivot:104,verified_recent_range_break_count:0,
    volume_ratio_10_to_30:1.2,up_session_volume_ratio_10_to_30:1.4,up_session_volume_share_10:.65,
    recent_up_sessions:6,baseline_up_sessions:14};
  const item={ticker:overlap.ticker,breakout_already_observed:false,probability:null,
    policy:'heartbeat_sma150_transition_v1',stage:'first_close_above_sma150',
    source:'yahoo:daily_ohlcv',cap_group:'small_caps',close:100,ma150:99,resistance:104,
    ma150_distance_pct:-1,atr14_pct:2,ma50:96,ma50_5_sessions_ago:95,
    ma50_turn_levels:[95,94,96],ma50_turn_session:day,ma50_turn_age_sessions:0,
    recent_below_ma150_sessions:19,same_close_price_resistance_break:false,last_session:day,
    verified_at:stamp,usd_turnover20:2_000_000,pre_pivot_demand:proof};
  const transition=rows=>({policy:'heartbeat_sma150_transition_v1',
    captured_at:stamp,probability_calibrated:false,rows});
  await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({json:{
    schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',
    generated_at:stamp,signals:[],heartbeat_sma150_transition:transition([
      {...item,ticker:'OLD',recent_below_ma150_sessions:5},item,
      {...item,ticker:'BROKEN',pre_pivot_demand:{...proof,verified_recent_range_break_count:1}}
    ])}}));
  await page.route('**/data/breakout-lab-smallcap-ohlcv-research.json',route=>route.fulfill({json:{
    schema:'vestra_breakout_lab_smallcap_ohlcv_research_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,signals:[strict(overlap),strict(distinct)],
    heartbeat_sma150_transition:transition([{...item,ticker:'MICRO',marketCapUSD:250_000_000,
      stage:'watch_before_sma150_cross',ma150:102,ma150_distance_pct:2,
      ma150_distance_10_sessions_ago_pct:4,recent_below_ma150_sessions:20,
      source:'yahoo:smallcap_daily_ohlcv',currencyVerified:'USD'}])}}));
  await page.goto('/index.html');
  await page.waitForFunction(()=>window.__vestraAppHydrated===true);
  await page.evaluate(()=>window.setView('market'));
  await page.locator('#viewMarket [data-vestra-lens="smallcap_breakout"]').click();
  const panel=page.locator('#marketPrimary .vestra-heartbeat-research');
  await expect(panel.locator(`[data-market-ticker="${overlap.ticker}"]`)).toContainText('Primeiro fecho acima da MM150');
  await expect(panel.locator(`[data-market-ticker="${overlap.ticker}"]`)).toContainText('Volume nas subidas');
  await expect(panel.locator('[data-market-ticker="MICRO"]')).toContainText('A aproximar-se da MM150');
  await expect(panel.locator('[data-market-ticker="OLD"]')).toHaveCount(0);
  await expect(panel.locator('[data-market-ticker="BROKEN"]')).toHaveCount(0);
  await expect(panel.locator('[data-market-ticker]').first()).toContainText(overlap.ticker);
  const primary=page.locator('#marketPrimary');
  await expect(primary.locator(`.market-section [data-market-ticker="${overlap.ticker}"]`)).toHaveCount(1);
  await expect(primary.locator(`.market-list [data-market-ticker="${distinct.ticker}"]`)).toBeVisible();
});
