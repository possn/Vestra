/* Offline market-turning research: no synthetic future bars or success odds. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const script=fs.readFileSync('dashboard-market-sentiment.js','utf8');
const context={window:{},document:{readyState:'loading',addEventListener(){}},console,Date,Intl};
vm.runInNewContext(script,context);
const api=context.window.VestraDashboardMarketSentiment;

const noData=api.turningPointInputs({},new Date('2026-11-19T12:00:00Z'));
assert.equal(noData,null,'without SPY/VIX evidence, do not infer a bottom');
assert.equal(api.turningPointReading(noData,null,null),null);

const rsi=api.weeklyRsi14(Array.from({length:30},(_,i)=>100-i));
assert.ok(rsi.current>=0&&rsi.current<=1,'Wilder RSI on uninterrupted losses is near zero');
assert.equal(api.weeklyRsi14(Array.from({length:15},()=>100)),null,'insufficient completed weeks');

// A verified Friday bar joins the weekly indicator as soon as the existing
// UTC daily cutoff permits it, but a missing Friday cannot be invented.
const sunday=new Date('2026-12-13T12:00:00Z');
const monday=new Date('2026-12-14T00:01:00Z');
const fridayClock=new Date('2026-12-11T23:59:59Z');
const saturday=new Date('2026-12-12T00:01:00Z');
const weekendBars=[];
for(let day=new Date('2026-06-01T00:00:00Z');day<=fridayClock;day=new Date(day.getTime()+86400000)){
  if(day.getUTCDay()===0||day.getUTCDay()===6) continue;
  const date=day.toISOString().slice(0,10);
  weekendBars.push({date,close:date==='2026-12-11'?120:120-weekendBars.length*.2});
}
const weekendDetails={
  SPY:{price_history_1y:weekendBars},
  '^VIX':{price_history_1y:weekendBars.map(bar=>({...bar,close:20}))},
};
const weeklyFactor=(data,clock)=>api.turningPointInputs(data,clock).factors[1];
const priorWeekly=weeklyFactor(weekendDetails,fridayClock);
const saturdayWeekly=weeklyFactor(weekendDetails,saturday);
assert.equal(priorWeekly.bottom,false,'Friday intraday must not affect the weekly evidence');
assert.equal(saturdayWeekly.bottom,true,'Friday recovery may vote once its bar is eligible on Saturday');
assert.deepEqual(weeklyFactor(weekendDetails,sunday),saturdayWeekly);
assert.deepEqual(weeklyFactor(weekendDetails,monday),saturdayWeekly,'no artificial Friday-to-Monday delay');
const missingFriday={...weekendDetails,SPY:{price_history_1y:weekendBars.slice(0,-1)}};
assert.deepEqual(weeklyFactor(missingFriday,sunday),priorWeekly,'missing Friday is not early holiday evidence');

const asOf=new Date('2026-11-19T12:00:00Z');
const days=[];
for(let d=new Date('2025-11-01T00:00:00Z');d<asOf;d=new Date(d.getTime()+86400000)){
  if(d.getUTCDay()!==0&&d.getUTCDay()!==6) days.push(d.toISOString().slice(0,10));
}
const make=(value)=>({price_history_1y:days.map((day,i)=>({date:day,close:value(i)}))});
const details={SPY:make(i=>500-i*.35),'^VIX':make(i=>18+i*.03)};
for(const ticker of ['ACWI','QQQ','IWM','EFA','EEM']) details[ticker]=make(i=>100-i*.08);
const inputs=api.turningPointInputs(details,asOf);
assert.ok(inputs,'completed 1y of SPY/VIX should permit an observational reading');
assert.equal(inputs.factors.length,4);
assert.equal(inputs.creditContext.observed,false,'credit data missing is not a neutral or favorable observation');
assert.equal(inputs.date,days.at(-2),'today is an unfinished bar and must be excluded');
const reading=api.turningPointReading(inputs,{source:'cnn',score:15,timestamp:'2026-11-18T23:00:00Z'},null,asOf);
assert.equal(reading.available,4,'CNN does not inflate independent evidence coverage');
assert.equal(reading.direction,null,'extreme fear alone does not qualify a bottom');
assert.equal(reading.factors[4].bottom,null);
assert.match(reading.sentimentContext,/CNN Fear & Greed 15 · contexto, sem voto/);
const twoFamilies={...inputs,factors:inputs.factors.map((f,i)=>({...f,bottom:i===0||i===2,top:false}))};
const fear={source:'cnn',score:15,timestamp:'2026-11-18T23:00:00Z'};
const survey={weeks:[{date:'2026-11-12',bullish:17,bearish:56}]};
const fearOnly=api.turningPointReading(twoFamilies,fear,null,asOf);
const noSurvey=api.turningPointReading(twoFamilies,null,null,asOf);
assert.equal(fearOnly.bottom,2,'CNN cannot supply the third vote');
assert.equal(fearOnly.proximity.bottom,noSurvey.proximity.bottom,'CNN cannot add heuristic points');
assert.equal(fearOnly.direction,null);
const withSurvey=api.turningPointReading(twoFamilies,fear,survey,asOf);
assert.equal(withSurvey.available,5);
assert.equal(withSurvey.bottom,3);
assert.equal(withSurvey.direction,'bottom','a previously published independent AAII survey can contribute');
assert.match(withSurvey.sentimentContext,/sem voto/);
const afterAnchor=api.turningPointReading({...twoFamilies,date:'2026-11-17'},fear,
  {weeks:[{...survey.weeks[0],date:'2026-11-18'}]},asOf);
assert.equal(afterAnchor.factors[4].bottom,null,'survey published after price anchor cannot vote');
assert.equal(afterAnchor.sentimentContext,null,'do not blend newer CNN with dated context');

// Published values from data/aaii-sentiment.json; the Wed 11 Nov polling
// result is only released Thu morning, after the Wed SPY close.
const november={weeks:[
  {date:'2026-11-11',bullish:30.8,bearish:51.4},
  {date:'2026-11-04',bullish:34.1,bearish:48.4}
]};
const thursdayMorning=new Date('2026-11-12T12:00:00Z');
const wednesday=api.turningPointReading({...twoFamilies,date:'2026-11-11'},null,november,thursdayMorning);
assert.equal(wednesday.factors[4].bottom,false,'use the prior published non-extreme survey');
assert.match(wednesday.factors[4].value,/-14\.3 pp/);
assert.equal(wednesday.bottom,2,'a tomorrow-publication must not supply a third reversal vote');
assert.equal(wednesday.direction,null);
const thursday=api.turningPointReading({...twoFamilies,date:'2026-11-12'},null,november,
  new Date('2026-11-13T12:00:00Z'));
assert.equal(thursday.factors[4].bottom,true,'the new survey can contribute after its release day close');
assert.match(thursday.factors[4].value,/-20\.6 pp/);
const stalePrior=api.turningPointReading({...twoFamilies,date:'2026-11-11'},null,november,
  new Date('2026-11-13T12:00:00Z'));
assert.equal(stalePrior.factors[4].bottom,null,'do not carry the otherwise eligible previous survey past freshness');
assert.equal(reading.unvalidated,true);
assert.equal(Object.hasOwn(reading,'probability'),false);
assert.equal(reading.priceStructure.state,'declining',
  'falling closes must be described as a falling market, not an inferred bottom');
assert.equal(reading.priceStructure.descriptiveOnly,true);
const recovering={...inputs,spyDaily:inputs.spyDaily.map((bar,i)=>({...bar,close:100+i*.4}))};
const recoveryReading=api.turningPointReading(recovering,null,null,asOf);
assert.equal(recoveryReading.priceStructure.state,'technical_recovery');
const risingWithoutStress=api.turningPointReading({...recovering,
  capitulation:{available:true,level:'not_detected',exhaustion:{available:true,recentStress:false}},
  factors:recovering.factors.map(f=>({...f,top:false,bottom:false})),
},null,null,asOf);
assert.equal(risingWithoutStress.phase.state,'NORMAL');
assert.equal(risingWithoutStress.direction,null);
assert.equal(risingWithoutStress.priceStructure.label,'Tendência ascendente observada',
  'an uptrend is not itself a post-stress recovery');
const afterStress=api.turningPointReading({...recovering,
  capitulation:{available:true,level:'not_detected',
                exhaustion:{available:true,recentStress:true,cooling:true,stabilizing:true}},
  factors:recovering.factors.map((f,i)=>({...f,top:false,bottom:i!==1})),
},null,null,asOf);
assert.equal(afterStress.phase.state,'CONFIRMATION');
assert.equal(afterStress.phase.label,'Recuperação estrutural após stress');
assert.equal(recoveryReading.available,4,'price context does not add an independent vote');
assert.equal(recoveryReading.bottom,api.turningPointReading(inputs,null,null,asOf).bottom,
  'price context does not change voting');

const stale=api.turningPointReading(inputs,{source:'cnn',score:5,timestamp:'2026-10-01T00:00:00Z'},null,asOf);
assert.equal(stale.available,4,'stale fear score is missing evidence, not neutral or positive');
assert.equal(stale.factors[4].bottom,null);
assert.equal(stale.sentimentContext,null);

// No NYSE observations are inferred from ETF prices or from a provider label alone.
assert.equal(reading.nyseBreadth.bottom,null);
const nyseSessions=days.filter(day=>day<=inputs.date).slice(-75).map((date,i)=>({date,advancers:1500+i,decliners:1400}));
const nyse={venue:'NYSE',instrument_scope:'listed_common_stocks',method:'issues_advancers_minus_decliners',
  source_url:'https://www.nyse.com/market-data/historical',sessions:nyseSessions};
const observed=api.nyseBreadthFactor(nyse,inputs.spyDaily,inputs.date);
assert.equal(typeof observed.bottom,'boolean');
const supplemented=api.turningPointReading(inputs,null,null,asOf,nyse);
assert.equal(supplemented.factors.length,5,'NYSE must replace proxy, not add a sixth vote');
assert.equal(supplemented.factors[3].name,'NYSE · Advance–Decline');
assert.equal(supplemented.available,4);
const creditDetails={...details,HYG:make(i=>80+i*.02),LQD:make(i=>100-i*.005)};
const withCredit=api.turningPointInputs(creditDetails,asOf);
assert.equal(withCredit.creditContext.observed,true,'aligned HYG/LQD daily prices form observable risk context');
assert.equal(withCredit.creditContext.date,inputs.date);
assert.equal(api.turningPointReading(withCredit,null,null,asOf).factors.length,5,
  'credit context must not create another independent vote');
assert.equal(api.creditStressContext({...creditDetails,LQD:make(i=>i===days.length-2?0:100)},inputs.date,asOf).observed,false,
  'missing or zero quote on anchor date must not create credit evidence');
assert.equal(api.nyseBreadthFactor({...nyse,sessions:nyseSessions.slice(0,-1)},inputs.spyDaily,inputs.date).bottom,null,
  'a feed missing the anchor session cannot participate');
assert.equal(api.nyseBreadthFactor({...nyse,source_url:''},inputs.spyDaily,inputs.date).bottom,null);
assert.equal(api.nyseBreadthFactor({...nyse,sessions:nyseSessions.map(x=>({...x,advancers:null}))},inputs.spyDaily,inputs.date).bottom,null);

// VVIX is an optional risk modifier for VIX, never a sixth independent vote.
const n=days.length;
const spike={...details,'^VIX':make(i=>i===n-11?45:17)};
const vixOnly=api.turningPointInputs(spike,asOf);
assert.equal(vixOnly.factors.length,4);
assert.equal(vixOnly.factors[0].bottom,true,'VIX spike followed by a sharp fall qualifies for research');
assert.equal(vixOnly.vvixContext.observed,false,'missing VVIX is not a neutral measured value');
const withVVIX={...spike,'^VVIX':make(i=>i>=n-8?85+(i-(n-8))*9:85)};
const guarded=api.turningPointInputs(withVVIX,asOf);
assert.equal(guarded.factors.length,4,'VVIX must not be double-counted');
assert.equal(guarded.vvixContext.observed,true);
assert.equal(guarded.vvixContext.risingStress,true);
assert.equal(guarded.factors[0].bottom,false,'rising VVIX stress blocks a premature VIX relief claim');

// An observed NYSE holiday may be absent from every series; a missing bar
// on an observed SPY session may not be shifted to an older baseline instead.
const holidayClock=new Date('2026-12-01T12:00:00Z');
const sessions=[];
for(let d=new Date('2026-04-01T00:00:00Z');d<holidayClock;d=new Date(d.getTime()+86400000)){
  const day=d.toISOString().slice(0,10);
  if(d.getUTCDay()!==0&&d.getUTCDay()!==6&&day!=='2026-11-26'&&day<'2026-12-01')
    sessions.push(day);
}
const dated=(fn)=>({price_history_1y:[
  ...sessions.map((day,i)=>({date:day+'T21:00:00Z',close:fn(i)})),
  {date:'2026-12-01T12:00:00Z',close:1e6}, // Current UTC day is still excluded.
]});
const aligned={
  SPY:dated(i=>480+i*.2),'^VIX':dated(i=>30-i*.02),'^VVIX':dated(i=>100+i*.2),
  '^COR1M':dated(i=>30+i*.1),HYG:dated(i=>80+i*.3),LQD:dated(i=>105+i*.05),
};
for(const ticker of ['ACWI','QQQ','IWM','EFA','EEM'])aligned[ticker]=dated(i=>100+i*.1);
const same=api.turningPointInputs(aligned,holidayClock);
assert.equal(same.date,'2026-11-30');
assert.equal(same.capitulation.available,true);
assert.equal(same.vvixContext.observed,true);
assert.equal(same.impliedCorrelation.observed,true);
assert.equal(same.creditContext.observed,true);
assert.equal(same.factors[3].value,'5/5 ETFs comparáveis');
for(const sign of [-1,1]){
  const side=sign===-1?'top':'bottom';
  const slope=dated(i=>480+sign*i*.2),flat=dated(()=>100);
  const three={...aligned,SPY:slope,ACWI:slope,QQQ:slope,IWM:slope,EFA:flat,EEM:flat};
  const onlyThree=api.turningPointInputs(three,holidayClock);
  assert.equal(onlyThree.factors[2][side],true,'SPY still supplies the price clue');
  assert.equal(onlyThree.factors[3][side],false,'SPY cannot be the fourth ETF supporting its own clue');
  const four=api.turningPointInputs({...three,EFA:slope,EEM:null},holidayClock);
  assert.equal(four.factors[3].value,'4/5 ETFs comparáveis');
  assert.equal(four.factors[3][side],true,'four genuine aligned ETF proxies are still sufficient');
}
const aj=sessions.length-1;
const ratio=i=>(80+i*.3)/(105+i*.05);
assert.ok(Math.abs(same.creditContext.change5-100*(ratio(aj)/ratio(aj-5)-1))<1e-10);
assert.ok(Math.abs(same.creditContext.change20-100*(ratio(aj)/ratio(aj-20)-1))<1e-10);
assert.ok(Math.abs(same.capitulation.vixChange5Pct-100*((30-aj*.02)/(30-(aj-5)*.02)-1))<1e-10);
const withCboeHoliday={
  ...aligned,'^VIX':{price_history_1y:[...aligned['^VIX'].price_history_1y,{date:'2026-11-26',close:250}]},
  '^VVIX':{price_history_1y:[...aligned['^VVIX'].price_history_1y,{date:'2026-11-26',close:1000}]},
};
const holidayExtra=api.turningPointInputs(withCboeHoliday,holidayClock);
assert.equal(JSON.stringify(holidayExtra.capitulation),JSON.stringify(same.capitulation),
  'do not let a Cboe holiday observation shift SPY offsets or manufacture stress');
assert.equal(JSON.stringify(holidayExtra.factors[0]),JSON.stringify(same.factors[0]));
const omit=(series,day)=>({price_history_1y:series.price_history_1y.filter(row=>!row.date.startsWith(day))});
const past=sessions.at(-4);
const different={
  ...aligned,'^VIX':omit(aligned['^VIX'],past),'^VVIX':omit(aligned['^VVIX'],past),
  '^COR1M':omit(aligned['^COR1M'],past),HYG:omit(aligned.HYG,past),LQD:omit(aligned.LQD,past),
  ACWI:omit(aligned.ACWI,past),QQQ:omit(aligned.QQQ,past),
};
const mismatched=api.turningPointInputs(different,holidayClock);
assert.equal(mismatched.date,same.date,'a final-day match alone is insufficient');
assert.equal(mismatched.capitulation.available,false);
assert.equal(mismatched.factors[0].bottom,null);
assert.equal(mismatched.factors[0].top,null);
assert.equal(mismatched.vvixContext.observed,false);
assert.equal(mismatched.impliedCorrelation.observed,false);
assert.equal(mismatched.creditContext.observed,false,'even an identical HYG/LQD gap cannot be filled with an older SPY date');
assert.equal(mismatched.factors[3].value,'3/5 ETFs comparáveis');
assert.equal(mismatched.factors[3].top,null,'absent participation is not a negative vote');
const creditExtra={
  ...aligned,HYG:{price_history_1y:[...aligned.HYG.price_history_1y,{date:'2026-11-26',close:99}]},
};
assert.equal(api.turningPointInputs(creditExtra,holidayClock).creditContext.observed,false,
  'an unmatched extra holiday bar must not become credit evidence');

// Adding a future-looking price row cannot change the as-of snapshot.
details.SPY.price_history_1y.push({date:'2026-11-20',close:900});
const before=JSON.stringify(inputs);
assert.equal(JSON.stringify(api.turningPointInputs(details,asOf)),before);
async function testForegroundAcrossCompletedSessionCutoff(){
  let now=Date.parse('2026-12-01T23:58:00Z');
  class Clock extends Date{
    constructor(...args){super(...(args.length?args:[now]));}
    static now(){return now;}
  }
  const store=new Map(), listeners={}, idle=[];
  const detailsWithNewDay={};
  for(const ticker of Object.keys(aligned)){
    detailsWithNewDay[ticker]={price_history_1y:aligned[ticker].price_history_1y.map(row=>
      row.date.startsWith('2026-12-01')?{date:'2026-12-01',close:row.close/100000}:row)};
  }
  const prior={generatedAt:new Date(now).toISOString(),priceFreshness:{date:'2026-11-30',coverage:7},
    turningInputs:{date:'2026-11-30'}};
  const key='vestra-market-sentiment-v6';
  store.set(key,JSON.stringify({ts:now,data:prior}));
  let calls=0, aaiiCalls=0;
  const register=(name,cb)=>{listeners[name]=cb;};
  const env={window:{addEventListener:register},document:{readyState:'loading',
    getElementById:()=>null,createElement:()=>({}),head:{appendChild(){}},addEventListener:register},
    localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},
    state:{settings:{workerUrl:'https://test.invalid'}},console,Date:Clock,Intl,
    requestIdleCallback:fn=>idle.push(fn),setTimeout:()=>0,clearTimeout(){},
    async fetch(url){
      const market=url.includes('/market?ticker=');
      if(market) calls++;
      if(url.includes('aaii')) aaiiCalls++;
      const payload=market?detailsWithNewDay[decodeURIComponent(url.split('=').at(-1))]:
        url.includes('aaii')?{weeks:[{date:'2026-11-25',bullish:35,bearish:35}]}:
        url.includes('fear')?{source:'cnn',score:40}:{status:'unavailable'};
      return {ok:payload!=null,status:payload==null?404:200,json:async()=>payload};
    }};
  vm.runInNewContext(script,env);
  listeners.DOMContentLoaded();
  idle.shift()();
  const drain=()=>new Promise(resolve=>setImmediate(resolve));
  await drain();
  listeners.focus();
  listeners.visibilitychange();
  assert.equal(idle.length,0,'fresh same-day snapshot causes no new Worker request');
  assert.equal(calls,0);
  now=Date.parse('2026-12-02T00:02:00Z');
  listeners.visibilitychange();
  listeners.focus();
  assert.equal(idle.length,1,'focus and visibility events coalesce at the next UTC session cutoff');
  idle.shift()();
  await drain();
  const updated=JSON.parse(store.get(key)).data;
  assert.equal(updated.turningInputs.date,'2026-12-01','same persisted tab obtains the newly completed SPY session');
  assert.equal(calls,11,'one existing Worker request batch, not two');
  listeners.focus();
  assert.equal(idle.length,0,'repeating focus that day adds no market batch');
  assert.equal(aaiiCalls,1,'unchanged AAII throttle deduplicates immediate foreground events');
  now=Date.parse('2026-12-02T00:20:00Z');
  listeners.focus();
  await drain();
  assert.equal(aaiiCalls,2,'focus still refreshes AAII after the existing interval');
  now=Date.parse('2026-12-02T00:40:00Z');
  env.document.hidden=true;
  listeners.visibilitychange();
  assert.equal(aaiiCalls,2,'background does not refresh AAII');
  env.document.hidden=false;
  listeners.visibilitychange();
  await drain();
  assert.equal(aaiiCalls,3,'visible foreground still refreshes AAII after the interval');
  assert.equal(idle.length,0,'the refreshed AAII does not trigger a market batch');
}
testForegroundAcrossCompletedSessionCutoff().then(
  ()=>console.log('Market turning-point observational invariants passed'),
  error=>{console.error(error);process.exitCode=1;});

 // Phase classifier: context is not a sixth vote, nor proof of a final bottom.
const phase=api.turningPhase;
const neutral={bottom:false,top:false},bull={bottom:true,top:false},bear={bottom:false,top:true};
const structure={state:'technical_recovery'};
const calm={available:true,level:'not_detected',exhaustion:{available:true,recentStress:false}};
const stress={available:true,level:'elevated',exhaustion:{available:true,recentStress:true,cooling:false,stabilizing:false}};
const relief={...stress,level:'not_detected',exhaustion:{available:true,recentStress:true,cooling:true,stabilizing:true}};
assert.equal(phase(calm,structure,[bull,bull,bull,bull,neutral]).state,'NORMAL');
assert.equal(phase(stress,structure,[bull,bull,bull,bull,neutral]).state,'STRESS');
assert.equal(phase({...relief,level:'extreme'},structure,[bull,bull,bull,bull,neutral]).state,'CAPITULATION');
assert.equal(phase(relief,structure,[bull,neutral,neutral,neutral,neutral]).state,'BOTTOM_WATCH');
assert.equal(phase(relief,{state:'early_recovery'},[bull,neutral,bull,bull,neutral]).state,'RECOVERY');
assert.equal(phase(relief,structure,[bull,neutral,bull,bull,neutral]).state,'CONFIRMATION');
assert.equal(phase(relief,structure,[neutral,neutral,bull,bull,neutral]).state,'STRESS');
assert.equal(phase(calm,structure,[neutral,neutral,neutral,neutral,bear]).state,'COMPLACENCY_WATCH');
assert.equal(phase(calm,structure,[neutral,neutral,bear,bear,neutral]).state,'TOP_WATCH');
assert.equal(phase(calm,structure,[bear,neutral,bear,bear,neutral]).state,'TOP_FRAGILITY');
assert.equal(phase(calm,structure,[bull]).state,'UNKNOWN');
assert.equal(phase(null,structure,[bull,bull,bull,bull,bull]).state,'UNKNOWN');
assert.equal(phase(calm,{state:'unavailable'},[bull,bull,bull,bull,bull]).state,'UNKNOWN');
