const {test,expect}=require('@playwright/test');

test('iPhone/WebKit: turning evidence opens by touch and survives market-card rerender',async({page})=>{
  await page.addInitScript(()=>{
    const today=new Date().toISOString().slice(0,10);
    const yesterday=new Date(Date.now()-86400000).toISOString().slice(0,10);
    localStorage.setItem('vestra-market-sentiment-v6',JSON.stringify({ts:Date.now(),data:{
      current:{score:50,trend:50,momentum:50,participation:50,vol:{score:50,current:25},parts:[]},
      previousDay:null,previousWeek:null,
      priceFreshness:{date:today,coverage:7},generatedAt:new Date().toISOString(),
      turningInputs:{date:yesterday,spyDaily:[],creditContext:{observed:false,value:'Sem observação'},
        factors:[
          {name:'VIX',value:'25',bottom:false,top:false},
          {name:'RSI semanal',value:'45',bottom:false,top:false},
          {name:'S&P 500',value:'Estável',bottom:false,top:false},
          {name:'Participação proxy',value:'6/6',bottom:false,top:false},
        ]},
    }}));
  });
  await page.route('**/data/cnn-fear-greed.json',route=>route.fulfill({
    json:{source:'cnn',score:15,timestamp:new Date(Date.now()-86400000).toISOString()},
  }));
  await page.route('**/data/aaii-sentiment.json',route=>route.fulfill({status:503}));
  // Isolate the actual companion from other Dashboard refreshers: the user
  // interaction must not depend on loading the entire portfolio application.
  await page.route('**/turning-fixture.html',route=>route.fulfill({
    status:200,contentType:'text/html; charset=utf-8',body:`<!doctype html><html lang="pt"><head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width,initial-scale=1"></head><body>
      <div id="viewDashboard"><div id="dashboardTodayBrief"></div></div>
      <script>window.state={settings:{workerUrl:'https://example.invalid'}};</script>
      <script src="/dashboard-market-sentiment.js?v=2.0-turning-tap"></script>
      </body></html>`,
  }));
  await page.goto('/turning-fixture.html');
  await page.waitForFunction(()=>Boolean(window.VestraDashboardMarketSentiment));
  await page.evaluate(()=>window.VestraDashboardMarketSentiment.load(false));
  const card=page.locator('#vestraMarketSentimentCard');
  const toggle=card.locator('[data-dms-turning-toggle]');
  const evidence=card.locator('#dmsTurningEvidence');
  await expect(toggle).toBeVisible({timeout:15000});
  const dates=await page.evaluate(()=>{
    const format=date=>date.toISOString().slice(0,10).split('-').reverse().join('/');
    const snapshot=JSON.parse(localStorage.getItem('vestra-market-sentiment-v6')).data;
    return {quotes:format(new Date(snapshot.priceFreshness.date+'T12:00:00Z')),
            reversal:format(new Date(snapshot.turningInputs.date+'T12:00:00Z'))};
  });
  expect(dates.quotes).not.toBe(dates.reversal);
  await expect(card.getByLabel('Frescura das cotações')).toContainText('Cotações até '+dates.quotes);
  const reference=card.locator('[data-dms-turning-asof]');
  await expect(reference).toHaveText('Sessão de referência: '+dates.reversal);
  await expect(reference).toBeVisible();
  await expect(evidence).toBeHidden();
  await expect(card.locator('[data-dms-turning-confluence]')).toHaveCount(0);
  await expect(toggle).toHaveAttribute('aria-expanded','false');
  await toggle.tap();
  await expect(toggle).toHaveAttribute('aria-expanded','true');
  await expect(evidence).toBeVisible();
  await expect(evidence).toContainText('RSI semanal');
  await expect(evidence).toContainText('CNN Fear & Greed 15 · contexto, sem voto');
  await expect(evidence).toContainText('4/5 famílias disponíveis');
  await page.evaluate(()=>window.VestraDashboardMarketSentiment.render());
  await expect(toggle).toHaveAttribute('aria-expanded','true');
  await expect(evidence).toBeVisible();
  await toggle.tap();
  await expect(toggle).toHaveAttribute('aria-expanded','false');
  await expect(evidence).toBeHidden();
});

for(const scenario of [{side:'bottom',label:'fundo'},{side:'top',label:'topo'}]){
  test(`iPhone/WebKit: visible experimental confluence for ${scenario.side} does not replace the stress regime`,async({page})=>{
    await page.addInitScript(({side})=>{
      const yesterday=new Date(Date.now()-86400000).toISOString().slice(0,10);
      localStorage.setItem('vestra-market-sentiment-v6',JSON.stringify({ts:Date.now(),data:{
        current:{score:50,parts:[]},generatedAt:new Date().toISOString(),
        priceFreshness:{date:yesterday,coverage:7},
        turningInputs:{date:yesterday,spyDaily:Array.from({length:60},()=>({close:100})),
          capitulation:{available:true,level:'not_detected',vix:18,vixPercentile:25,spyDrawdown126:-2,
            qqqDrawdown126:null,exhaustion:{available:true,recentStress:false}},
          factors:['Volatilidade','RSI','Preço','Participação'].map((name,i)=>({name,value:'Observado',
            bottom:side==='bottom'&&i<3,top:side==='top'&&i<3})),
        },
      }}));
    },scenario);
    await page.route('**/data/{aaii-sentiment,cnn-fear-greed,nyse-advance-decline}.json',route=>route.fulfill({status:503}));
    await page.route('**/turning-confluence.html',route=>route.fulfill({
      contentType:'text/html; charset=utf-8',body:`<!doctype html><html lang="pt"><head>
      <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head><body>
      <div id="viewDashboard"><div id="dashboardTodayBrief"></div></div>
      <script>window.state={settings:{workerUrl:'https://example.invalid'}};</script>
      <script src="/dashboard-market-sentiment.js"></script>
      </body></html>`,
    }));
    await page.goto('/turning-confluence.html');
    const card=page.locator('#vestraMarketSentimentCard .dms-turning');
    await expect(card.locator(':scope > strong')).toHaveText('Sem stress relevante ou inversão confirmada');
    await expect(card.locator('[data-dms-turning-confluence]')).toHaveText(`Confluência experimental para ${scenario.label}.`);
    await expect(card.locator('#dmsTurningEvidence')).toBeHidden();
  });
}

test('iPhone/WebKit: full app loads market sentiment CSS before showing the card',async({page})=>{
  await page.goto('/index.html');
  await page.waitForFunction(()=>window.__vestraAppHydrated===true);
  await page.getByRole('button',{name:'Abrir barómetro de mercado'}).click();
  const card=page.locator('#vestraMarketSentimentCard');
  await expect(card).toBeVisible({timeout:15000});
  const appearance=await card.evaluate(el=>{
    const s=getComputedStyle(el);
    const needle=el.querySelector('.dms-needle');
    return {background:s.backgroundColor,borderRadius:s.borderRadius,
      needleColor:needle?getComputedStyle(needle).stroke:null,
      preloaded:!!document.querySelector('head > link#vestraDashboardMarketSentimentStyle[rel="stylesheet"]')};
  });
  expect(appearance.preloaded).toBe(true);
  expect(appearance.borderRadius).not.toBe('0px');
  expect(appearance.background).not.toBe('rgba(0, 0, 0, 0)');
  if(appearance.needleColor)expect(appearance.needleColor).not.toBe('rgb(0, 0, 0)');
});
