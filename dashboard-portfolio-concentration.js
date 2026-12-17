/* Vestra Portfolio Concentration v2.5 — compact ranked concentration + editorial exposure. */
(() => {
  'use strict';

  const CARD_ID='dashboardPortfolioConcentrationCard';
  const THEME_CARD_ID='portfolioThemeExposureCard';
  const STYLE_ID='dashboardPortfolioConcentrationStyle';
  const MAX_SEGMENTS=6;
  const S={mode:'direct',lookthrough:null,themes:null,details:{},selectedTheme:'',themeView:'top3',holdingsExpanded:false,concentrationMethodOpen:false,themeMethodOpen:false,loading:false,scheduled:false};
  const text=v=>String(v??'').trim();
  const esc=v=>text(v).replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const num=v=>{const n=Number(v);return Number.isFinite(n)?n:null;};

  function getState(){try{return (typeof state!=='undefined'&&state)?state:null;}catch{return null;}}
  function assetValue(asset){return num(asset?.value ?? asset?.currentValue ?? asset?.marketValueEUR ?? asset?.marketValue);}
  function assetTicker(asset){return text(asset?.yahooTicker||asset?.ticker||asset?.symbol).toUpperCase();}
  function quoteKind(row){
    const quote=text(row?.quote_type||row?.quoteType||row?.meta?.quote_type||row?.meta?.quoteType).toUpperCase();
    if(quote==='ETF'||quote==='MUTUALFUND'||quote==='FUND') return 'fund';
    if(quote==='EQUITY') return 'direct';
    return null;
  }

  function assetKind(asset,detail){
    const observed=assetTicker(asset)&&assetTicker(asset)===assetTicker(detail)?quoteKind(detail):null;
    const saved=quoteKind(asset);
    if(observed&&saved&&observed!==saved) return 'unknown';
    if(observed||saved) return observed||saved;
    const cls=normalizedAssetText(asset?.class);
    if(cls==='acoes/etfs'||cls==='acoes+etfs'||cls==='acoes + etfs') return 'unknown';
    return /^(etfs?|fundos?(?: de investimento)?|funds?)$/.test(cls)?'fund':'direct';
  }

  function isFundAsset(asset){return assetKind(asset,S.details[assetTicker(asset)])!=='direct';}

  function directHoldings(){
    const assets=Array.isArray(getState()?.assets)?getState().assets:[];
    return assets.map((asset,index)=>{
      const value=assetValue(asset);
      const label=text(asset?.ticker||asset?.symbol||asset?.name)||`Posição ${index+1}`;
      return {asset,label,value};
    }).filter(x=>x.value!=null&&x.value>0).sort((a,b)=>b.value-a.value);
  }

  function marketHoldings(){
    return directHoldings().filter(row=>isThemeEligibleAsset(row.asset));
  }

  function totalPortfolioValue(){
    return directHoldings().reduce((sum,row)=>sum+row.value,0);
  }

  function concentrationSnapshot(rows=directHoldings(),total=rows.reduce((sum,row)=>sum+row.value,0)){
    if(!(total>0)) return {total:0,count:0,top1:null,top3:null,effective:null,rows:[]};
    const weighted=rows.map(row=>({...row,weight:row.value/total})).sort((a,b)=>b.weight-a.weight);
    const top1=weighted[0]?.weight ?? null;
    const top3=weighted.length?weighted.slice(0,3).reduce((sum,row)=>sum+row.weight,0):null;
    const hhi=weighted.reduce((sum,row)=>sum+row.weight*row.weight,0);
    const effective=hhi>0?1/hhi:null;
    return {total,count:weighted.length,top1,top3,effective,rows:weighted};
  }

  function portfolioShowsAssets(){
    const assetsTab=document.getElementById('segAssets');
    return !assetsTab || assetsTab.classList.contains('seg__btn--active');
  }

  function ratioToFraction(v){
    const x=num(v);
    if(x==null||x<0) return null;
    return x>1 ? x/100 : x;
  }

  function holdingIdentity(holding,index){
    const ticker=text(holding?.symbol||holding?.ticker||holding?.holdingSymbol||holding?.holdingTicker).toUpperCase();
    const name=text(holding?.holdingName||holding?.name||holding?.longName||holding?.shortName);
    const key=ticker ? `ticker:${ticker}` : name ? `name:${name.toLowerCase()}` : `unknown:${index}`;
    return {key,label:ticker||name||`Holding ${index+1}`};
  }

  function holdingFraction(holding){
    return ratioToFraction(holding?.holdingPercent ?? holding?.weight ?? holding?.pct ?? holding?.percentage);
  }

  function buildLookthrough(assets,detailsByTicker={}){
    const rows=Array.isArray(assets)?assets:[];
    const total=rows.reduce((sum,asset)=>sum+Math.max(0,assetValue(asset)||0),0);
    if(!(total>0)) return {total:0,count:0,rows:[],etfCount:0,coveredEtfs:0,etfCoverage:null,knownUnderlyingWeight:0,unidentifiedWeight:0,residuals:[]};

    const exposures=new Map(),residuals=[];
    let etfValue=0, knownEtfValue=0, etfCount=0, coveredEtfs=0, knownUnderlyingValue=0;
    const add=(key,label,value,kind='direct')=>{
      if(!(value>0)) return;
      const prev=exposures.get(key);
      if(prev){prev.value+=value; if(prev.kind!==kind) prev.kind='overlap';}
      else exposures.set(key,{key,label,value,kind});
    };

    rows.forEach((asset,assetIndex)=>{
      const value=assetValue(asset);
      if(!(value>0)) return;
      const ticker=assetTicker(asset);
      const candidate=detailsByTicker[ticker];
      const detail=ticker&&assetTicker(candidate)===ticker?candidate:null;
      const kind=assetKind(asset,detail);
      if(kind==='unknown'){
        residuals.push({label:ticker||text(asset?.name)||'Posição',value,kind:'unknown-instrument'});
        return;
      }
      if(kind==='direct'){
        const label=ticker||text(asset?.name)||`Posição ${assetIndex+1}`;
        add(ticker?`ticker:${ticker}`:`direct:${assetIndex}`,label,value,'direct');
        return;
      }

      etfCount+=1; etfValue+=value;
      const holdings=Array.isArray(detail?.top_holdings)?detail.top_holdings:[];
      const parsed=holdings.map((holding,index)=>{
        const fraction=holdingFraction(holding);
        return fraction!=null&&fraction>0 ? {...holdingIdentity(holding,index),fraction} : null;
      }).filter(Boolean);
      const rawCoverage=parsed.reduce((sum,row)=>sum+row.fraction,0);
      const valid=parsed.length>0&&rawCoverage>0&&rawCoverage<=1.05;

      let identified=0;
      if(valid){
        const scale=rawCoverage>1 ? 1/rawCoverage : 1;
        for(const holding of parsed){
          // Names, missing identifiers and placeholder symbols cannot establish an exposure.
          if(!holding.key.startsWith('ticker:')||!/^[A-Z0-9][A-Z0-9.^=-]*$/.test(holding.label)||/^(CASH|UNKNOWN|NAN|NONE|NULL)$/.test(holding.label)) continue;
          const contribution=value*holding.fraction*scale;
          add(holding.key,holding.label,contribution,'etf-holding');
          identified+=contribution;
        }
      }
      if(identified>0){coveredEtfs+=1; knownEtfValue+=value; knownUnderlyingValue+=identified;}
      const residual=Math.max(0,value-identified);
      if(residual>0) residuals.push({label:ticker||text(asset?.name)||'ETF',value:residual,kind:valid?'etf-residual':'unknown-etf'});
    });

    const exposureRows=[...exposures.values()].sort((a,b)=>b.value-a.value);
    const snapshot=concentrationSnapshot(exposureRows,total);
    const unidentifiedWeight=residuals.reduce((sum,row)=>sum+row.value,0)/total;
    return {
      ...snapshot,
      effective:unidentifiedWeight>1e-10?null:snapshot.effective,
      residuals,
      unidentifiedWeight,
      etfCount,
      coveredEtfs,
      etfCoverage:etfValue>0?knownEtfValue/etfValue:null,
      knownUnderlyingWeight:knownUnderlyingValue/total,
    };
  }

  const THEME_RULES=[
    ['Semicondutores', s => /semiconductor|chip|microprocessor|integrated circuit|foundry/i.test(s.text)],
    ['IA & Robótica', s => /artificial intelligence|machine learning|robotics|robotic|automation|generative ai|neural network|accelerated computing/i.test(s.text)],
    ['Cloud & Data Centers', s => /data center|datacenter|cloud computing|cloud infrastructure|hyperscale|hyperscaler|server infrastructure/i.test(s.text)],
    ['Cibersegurança', s => /cybersecurity|cyber security|information security|network security/i.test(s.text)],
    ['Biotecnologia', s => /biotech|biotechnology|biopharma|biopharmaceutical/i.test(s.text)],
    ['Defesa & Aeroespacial', s => /aerospace|defen[cs]e|military/i.test(s.text)],
    ['Energia limpa', s => /renewable|solar|wind energy|clean energy|hydrogen|fuel cell/i.test(s.text)],
    ['Nuclear & Urânio', s => /nuclear|uranium/i.test(s.text)],
    ['Água', s => /water|wastewater|desalination/i.test(s.text)],
    ['Agricultura', s => /agricultur|farm|fertili[sz]er|crop|seed|grain/i.test(s.text)],
    ['Matérias-primas', s => /mining|metals?|commodit|copper|gold|silver|lithium|steel|basic materials|materiais/i.test(s.text)||s.sector==='Basic Materials'||s.sector==='Materiais'],
    ['Imobiliário', s => /reit|real estate|imobili/i.test(s.text)||s.sector==='Real Estate'||s.sector==='Imobiliário'],
    ['Tecnologia', s => /technology|tecnologia/i.test(s.sector)],
    ['Saúde', s => /healthcare|health care|saúde|saude/i.test(s.sector)],
    ['Financeiro', s => /financial|financeiro|financeiros|bancos/i.test(s.sector)],
    ['Indústria', s => /industrial|industriais|indústria|industria/i.test(s.sector)],
    ['Energia', s => /^energy$|^energia$/i.test(s.sector)],
    ['Consumo', s => /consumer|consumo/i.test(s.sector)],
    ['Utilities', s => /utilities|utilidades/i.test(s.sector)],
    ['Comunicações', s => /communication|comunica/i.test(s.sector)],
  ];

  function themeEvidence(row){
    if(!row) return null;
    const sector=text(row?.sector);
    const blob=[
      row?.sector,row?.industry,row?.category,row?.theme,row?.stock_theme,row?.style,
      row?.description,row?.long_business_summary,row?.business_summary,
      row?.meta?.industry,row?.meta?.category,row?.meta?.fundFamily,row?.meta?.sector
    ].map(text).join(' ');
    if(!sector&&!blob) return null;
    return {sector,text:blob};
  }

  function primaryTheme(row){
    const evidence=themeEvidence(row);
    if(!evidence) return null;
    const found=THEME_RULES.find(([,match])=>match(evidence));
    return found?.[0]||null;
  }

  function universeByTicker(stocks){
    const map=new Map();
    for(const row of Array.isArray(stocks)?stocks:[]){
      const ticker=text(row?.ticker).toUpperCase();
      if(ticker&&!map.has(ticker)) map.set(ticker,row);
    }
    return map;
  }

  function normalizedAssetText(value){
    return text(value).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
  }

  function isExplicitNonMarketAsset(asset){
    const cls=normalizedAssetText(asset?.class);
    const type=normalizedAssetText(asset?.type);
    const name=normalizedAssetText(asset?.name);
    const quoteType=text(asset?.meta?.quoteType||asset?.meta?.quote_type).toUpperCase();

    // Explicit portfolio classes win over stale quote metadata. A traded bond ETF
    // normally carries class ETF/Ações+ETFs and is therefore not caught here.
    if(/deposit|deposito|cash|conta|certificado|aforro|obrigac|bond|ppr|imovel|imobili|crypto|cripto/.test(cls)) return true;
    if(/deposit|deposito|cash|certificado de aforro|certificados de aforro|ppr/.test(type)) return true;
    if(/certificado[s]? de aforro|conta a prazo|deposito/.test(name)) return true;
    if(quoteType==='CRYPTOCURRENCY') return true;
    return false;
  }

  function isThemeEligibleAsset(asset){
    if(!(assetValue(asset)>0)||isExplicitNonMarketAsset(asset)) return false;
    if(typeof window.isPortfolioEquityAsset==='function'){
      try{ if(window.isPortfolioEquityAsset(asset)) return true; }catch(_){}
    }
    const quoteType=text(asset?.meta?.quoteType||asset?.meta?.quote_type).toUpperCase();
    if(quoteType==='EQUITY'||quoteType==='ETF'||quoteType==='MUTUALFUND'||quoteType==='FUND') return true;
    const cls=normalizedAssetText(asset?.class);
    if(/acao|acoes|etf|fundo|fund/.test(cls)) return Boolean(assetTicker(asset));
    return false;
  }

  function assetThemeEvidence(asset,ticker,detailsByTicker,byTicker){
    const detail=detailsByTicker[ticker]||byTicker.get(ticker)||null;
    if(detail) return detail;
    const meta=asset?.meta||{};
    let sector=text(meta.sector);
    if(!sector&&typeof window.portfolioEquitySector==='function'){
      try{
        const resolved=text(window.portfolioEquitySector(asset));
        if(resolved&&resolved!=='Sector por identificar'&&resolved!=='ETF diversificado') sector=resolved;
      }catch(_){}
    }
    if(!sector&&typeof window.getTickerMeta==='function'){
      try{ sector=text(window.getTickerMeta(asset)?.sector); }catch(_){}
    }
    return {
      sector,
      industry:meta.industry,
      category:meta.category,
      fundFamily:meta.fundFamily,
      description:asset?.description||meta.description,
      name:asset?.name,
    };
  }

  function buildThemeExposure(assets,detailsByTicker={},stocks=[]){
    const rows=Array.isArray(assets)?assets:[];
    const portfolioTotal=rows.reduce((sum,asset)=>sum+(assetValue(asset)||0),0);
    const eligible=rows.filter(isThemeEligibleAsset);
    const marketTotal=eligible.reduce((sum,asset)=>sum+(assetValue(asset)||0),0);
    if(!(portfolioTotal>0)||!(marketTotal>0)) return {
      total:portfolioTotal,marketTotal,marketShare:portfolioTotal>0?marketTotal/portfolioTotal:null,
      coverage:null,rows:[],classifiedValue:0
    };

    const byTicker=universeByTicker(stocks);
    const buckets=new Map();
    let classifiedValue=0;

    const add=(theme,value,contributor='')=>{
      if(!(value>0)) return;
      const label=theme||'Não classificado';
      const bucket=buckets.get(label)||{value:0,contributors:new Map()};
      bucket.value+=value;
      const key=text(contributor)||'Exposição sem identificação';
      bucket.contributors.set(key,(bucket.contributors.get(key)||0)+value);
      buckets.set(label,bucket);
      if(theme) classifiedValue+=value;
    };
    const resolve=(ticker,fallback=null)=>detailsByTicker[ticker]||byTicker.get(ticker)||fallback||null;

    eligible.forEach((asset,assetIndex)=>{
      const value=assetValue(asset);
      const ticker=assetTicker(asset);
      if(!/(etf|fund)/.test(text(asset?.class).toLowerCase())){
        const evidence=resolve(ticker,assetThemeEvidence(asset,ticker,detailsByTicker,byTicker));
        add(primaryTheme(evidence),value,ticker||text(asset?.name)||`Posição ${assetIndex+1}`);
        return;
      }

      const detail=detailsByTicker[ticker]||null;
      const holdings=Array.isArray(detail?.top_holdings)?detail.top_holdings:[];
      const parsed=holdings.map((holding,index)=>{
        const fraction=holdingFraction(holding);
        if(fraction==null||fraction<=0) return null;
        const identity=holdingIdentity(holding,index);
        const holdingTicker=text(holding?.symbol||holding?.ticker||holding?.holdingSymbol||holding?.holdingTicker).toUpperCase();
        const evidence=resolve(holdingTicker,holding);
        return {...identity,fraction,theme:primaryTheme(evidence)};
      }).filter(Boolean);
      const rawCoverage=parsed.reduce((sum,row)=>sum+row.fraction,0);
      const valid=parsed.length>0&&rawCoverage>0&&rawCoverage<=1.05;

      if(!valid){
        const fallbackTheme=primaryTheme(assetThemeEvidence(asset,ticker,detailsByTicker,byTicker));
        add(fallbackTheme,value,ticker||text(asset?.name)||'ETF/Fundo');
        return;
      }

      const scale=rawCoverage>1?1/rawCoverage:1;
      let allocated=0;
      for(const holding of parsed){
        const contribution=value*holding.fraction*scale;
        allocated+=contribution;
        add(holding.theme,contribution,`${ticker||text(asset?.name)||'ETF'} → ${holding.label}`);
      }
      const residual=Math.max(0,value-allocated);
      if(residual>.01){
        const residualTheme=primaryTheme(assetThemeEvidence(asset,ticker,detailsByTicker,byTicker));
        add(residualTheme,residual,`${ticker||text(asset?.name)||'ETF'} → restante`);
      }
    });

    const themeRows=[...buckets.entries()].map(([label,bucket])=>({
      label,
      value:bucket.value,
      weight:bucket.value/portfolioTotal,
      marketWeight:bucket.value/marketTotal,
      kind:label==='Não classificado'?'unclassified':'theme',
      contributors:[...bucket.contributors.entries()].map(([name,value])=>({
        name,value,weight:value/portfolioTotal,marketWeight:value/marketTotal
      })).sort((a,b)=>b.value-a.value),
    })).sort((a,b)=>b.value-a.value);

    return {
      total:portfolioTotal,
      marketTotal,
      marketShare:marketTotal/portfolioTotal,
      coverage:classifiedValue/marketTotal,
      rows:themeRows,
      classifiedValue
    };
  }

  function pct(v){return v==null?'—':`${(v*100).toLocaleString('pt-PT',{maximumFractionDigits:1})}%`;}
  function effective(v){return v==null?'—':v.toLocaleString('pt-PT',{maximumFractionDigits:1});}

  function ensureStyles(){
    if(document.getElementById(STYLE_ID)) return;
    const link=document.createElement('link');
    link.id=STYLE_ID; link.rel='stylesheet'; link.href='dashboard-portfolio-concentration.css?v=2.1';
    document.head.appendChild(link);
  }

  function holdingsRankMarkup(rows){
    const ranked=Array.isArray(rows)?rows:[];
    const visible=ranked.slice(0,S.holdingsExpanded?5:3);
    if(!visible.length) return '';
    const max=Math.max(...visible.map(row=>row.weight||0),.001);
    const list=`<div class="dpc-holdings-rank">${visible.map((row,index)=>`<div class="dpc-holding-row">
      <span class="dpc-holding-row__order">${index+1}</span>
      <span class="dpc-holding-row__body"><strong>${esc(row.label)}</strong><span><i style="width:${Math.max(4,(row.weight/max)*100)}%"></i></span></span>
      <b>${pct(row.weight)}</b>
    </div>`).join('')}</div>`;
    const toggle=ranked.length>3?`<button type="button" class="dpc-holdings-more" data-dpc-holdings-toggle aria-expanded="${S.holdingsExpanded?'true':'false'}">${S.holdingsExpanded?'Mostrar top 3':'Ver top 5'}</button>`:'';
    return list+toggle;
  }

  function themeRowsForDisplay(themes){
    const rows=Array.isArray(themes?.rows)?themes.rows:[];
    const classified=rows.filter(row=>row.kind==='theme');
    const unknown=rows.find(row=>row.kind==='unclassified')||null;
    const limit=S.themeView==='all'?classified.length:S.themeView==='top5'?5:3;
    const visible=classified.slice(0,limit);
    return {classified,unknown,visible};
  }

  function themeDetailMarkup(selected){
    if(!selected) return '';
    return `<div class="dpc-theme-detail dpc-theme-detail--inline"><div class="dpc-theme-detail__head"><div><span>O QUE ESTÁS A VER.</span><strong>${esc(selected.label)} · ${pct(selected.weight)} do património</strong></div><button type="button" data-dpc-theme-close aria-label="Fechar detalhe">×</button></div><div class="dpc-theme-detail__rows">${selected.contributors.slice(0,6).map(item=>`<div><span>${esc(item.name)}</span><strong>${pct(item.weight)}</strong></div>`).join('')}</div><small>${pct(selected.marketWeight)} da fatia de mercado. Inclui posições diretas e holdings de ETFs quando existem dados verificáveis.</small></div>`;
  }

  function themeRankMarkup(themes){
    const {classified,visible}=themeRowsForDisplay(themes);
    if(!visible.length) return '<div class="dpc-empty">Ainda sem temas classificados.</div>';
    const max=Math.max(...visible.map(row=>row.marketWeight||0),.001);
    const rows=visible.map((row,index)=>{
      const active=S.selectedTheme===row.label;
      return `<div class="dpc-theme-rank-group${active?' is-active':''}">
        <button type="button" class="dpc-theme-rank${active?' is-active':''}" data-dpc-theme="${esc(row.label)}" aria-expanded="${active?'true':'false'}">
          <span class="dpc-theme-rank__order">${index+1}</span>
          <span class="dpc-theme-rank__body"><span class="dpc-theme-rank__name">${esc(row.label)}</span><span class="dpc-theme-rank__bar"><i style="width:${Math.max(3,(row.marketWeight/max)*100)}%"></i></span><small>${pct(row.marketWeight)} dos ativos de mercado</small></span>
          <strong>${pct(row.weight)}</strong>
        </button>
        ${active?themeDetailMarkup(row):''}
      </div>`;
    }).join('');
    let toggle='';
    if(classified.length>3){
      const label=S.themeView==='top3'
        ? 'Ver top 5'
        : S.themeView==='top5'&&classified.length>5
          ? `Ver todos os temas (${classified.length})`
          : 'Mostrar top 3';
      toggle=`<button type="button" class="dpc-theme-more" data-dpc-themes-toggle aria-expanded="${S.themeView==='all'?'true':'false'}">${label}</button>`;
    }
    return `<div class="dpc-theme-ranking">${rows}</div>${toggle}`;
  }

  function themeExposureMarkup(themes){
    if(!(themes?.marketTotal>0)) return '';
    const {classified,unknown}=themeRowsForDisplay(themes);
    const largest=classified[0]||null;
    const unknownMarket=unknown?.marketWeight||0;
    const top3=classified.slice(0,3).reduce((sum,row)=>sum+(row.marketWeight||0),0);
    const answer=largest
      ? `A maior aposta temática é <b>${esc(largest.label)}</b>. Os 3 principais temas concentram <b>${pct(top3)}</b> dos ativos de mercado.`
      : 'Ainda não há evidência suficiente para identificar temas nesta fatia da carteira.';
    return `<section class="dpc-card dpc-theme-card" id="${THEME_CARD_ID}">
      <div class="dpc-head"><div><span class="dpc-kicker">EXPOSIÇÃO TEMÁTICA</span><h3>Onde estão as tuas apostas de mercado?</h3><p>Ranking das exposições que realmente movem a carteira.</p></div></div>
      <div class="dpc-answer dpc-answer--theme">${answer}</div>
      <div class="dpc-theme-stats">
        <div><span>Ativos de mercado</span><strong>${pct(themes.marketShare)}</strong><small>do património total</small></div>
        <div><span>Top 3 temas</span><strong>${pct(top3)}</strong><small>dos ativos de mercado</small></div>
        <div><span>Cobertura</span><strong>${pct(themes.coverage)}</strong><small>${unknownMarket>0.001?`${pct(unknownMarket)} por classificar`:'fatia classificada'}</small></div>
      </div>
      <div class="dpc-theme-ranking-head"><span>TEMAS PRINCIPAIS</span><small>% grande = património total</small></div>
      ${themeRankMarkup(themes)}
      <details class="dpc-method" data-dpc-method="theme"${S.themeMethodOpen?' open':''}><summary>Como calculamos</summary><p>O ranking usa a fatia de mercado como contexto, mas a percentagem grande mostra sempre o peso no património total. Cada euro entra num único tema principal; temas estreitos têm prioridade sobre sectores amplos e exposição sem evidência fica por classificar.</p></details>
    </section>`;
  }

  function metrics(snapshot,usingLookthrough=false){
    return `<div class="dpc-metrics dpc-metrics--secondary">
      <div><span>${usingLookthrough?'Maior exposição identificada':'Maior posição'}</span><strong>${pct(snapshot.top1)}</strong></div>
      ${usingLookthrough&&snapshot.effective==null?'':`<div><span>Equivalente a</span><strong>${effective(snapshot.effective)}</strong><small>posições iguais</small></div>`}
    </div>`;
  }

  function modeToggle(hasEtfs){
    if(!hasEtfs) return '';
    return `<div class="dpc-mode" role="group" aria-label="Modo de concentração">
      <button type="button" data-dpc-mode="direct" class="${S.mode==='direct'?'is-active':''}">Posições</button>
      <button type="button" data-dpc-mode="lookthrough" class="${S.mode==='lookthrough'?'is-active':''}">Dentro dos ETFs</button>
    </div>`;
  }

  function markup(direct){
    if(!direct.count) return `<section class="dpc-card" id="${CARD_ID}"><div class="dpc-head"><div><span class="dpc-kicker">CONCENTRAÇÃO</span><h3>Concentração dos ativos de mercado</h3></div></div><div class="dpc-empty">Ainda não existem ações, ETFs ou fundos de mercado suficientes para calcular a concentração.</div></section>`;

    const fundCount=direct.rows.filter(row=>isFundAsset(row.asset)).length;
    const usingLookthrough=S.mode==='lookthrough'&&fundCount>0;
    const snapshot=usingLookthrough ? S.lookthrough||concentrationSnapshot([],direct.total) : direct;
    const portfolioTotal=totalPortfolioValue();
    const marketShare=portfolioTotal>0?direct.total/portfolioTotal:null;
    const top3Wealth=snapshot.top3!=null&&marketShare!=null?snapshot.top3*marketShare:null;
    const headline=usingLookthrough?'Top 3 exposições identificadas':'Top 3 posições';
    const answer=`<div class="dpc-concentration-hero"><span>${headline}</span><strong>${pct(snapshot.top3)}</strong><small>${snapshot.top3==null?'Ainda sem exposições identificadas':`dos ativos de mercado · ${pct(top3Wealth)} do património total`}</small></div>`;
    const description=usingLookthrough
      ? 'Abre os ETFs e soma exposições repetidas.'
      : 'Mede apenas a fatia de mercado da carteira.';

    const status=usingLookthrough
      ? S.loading
        ? '<div class="dpc-status">A abrir as holdings dos ETFs…</div>'
        : S.lookthrough
          ? `<div class="dpc-status">${S.lookthrough.etfCoverage==null?'Sem ETFs confirmados':`Dados de composição em ${pct(S.lookthrough.etfCoverage)} do valor dos ETFs confirmados`} · ${pct(S.lookthrough.unidentifiedWeight)} dos ativos de mercado por identificar.</div>`
          : '<div class="dpc-status">Ainda sem holdings suficientes para abrir os ETFs.</div>'
      : `<div class="dpc-status">Ativos de mercado = ${pct(marketShare)} do património total · ${snapshot.count} posições analisadas.</div>`;

    return `<section class="dpc-card" id="${CARD_ID}">
      <div class="dpc-head"><div><span class="dpc-kicker">CONCENTRAÇÃO</span><h3>Concentração dos ativos de mercado</h3><p>${description}</p></div></div>
      ${answer}
      ${modeToggle(fundCount>0)}
      ${holdingsRankMarkup(snapshot.rows)}
      ${metrics(snapshot,usingLookthrough)}
      ${status}
      <details class="dpc-method" data-dpc-method="concentration"${S.concentrationMethodOpen?' open':''}><summary>Como calculamos</summary><p>${usingLookthrough ? 'Dentro dos ETFs, as exposições identificadas são medidas sobre toda a fatia de mercado, sem dupla contagem. A parte por identificar não entra no ranking. O número de posições equivalentes só é apresentado quando não há residual.' : 'A percentagem principal mede apenas ações, ETFs e fundos de mercado. Certificados de Aforro, depósitos, obrigações, PPR, imóveis e cripto ficam de fora; o equivalente sobre o património total aparece no destaque principal.'}</p></details>
    </section>`;
  }

  function mount(){
    const portfolio=document.getElementById('viewAssets');
    if(!portfolio) return null;
    const anchor=document.getElementById('portfolioGlance')||document.getElementById('portfolioSectorCard');
    return {portfolio,anchor};
  }

  function render(){
    ensureStyles();
    const target=mount(); if(!target) return false;
    if(!portfolioShowsAssets()){
      document.getElementById(CARD_ID)?.remove();
      document.getElementById(THEME_CARD_ID)?.remove();
      return true;
    }

    const assets=(Array.isArray(getState()?.assets)?getState().assets:[]).filter(asset=>assetValue(asset)>0);
    S.themes=buildThemeExposure(assets,S.details,window.VestraMarketStaticUniverse?.getStocks?.()||[]);

    const shell=document.createElement('div'); shell.innerHTML=markup(concentrationSnapshot(marketHoldings()));
    const next=shell.firstElementChild; if(!next) return false;
    const existing=document.getElementById(CARD_ID);
    if(existing) existing.replaceWith(next);
    else if(target.anchor) target.anchor.insertAdjacentElement('afterend',next);
    else target.portfolio.appendChild(next);

    const themeShell=document.createElement('div'); themeShell.innerHTML=themeExposureMarkup(S.themes);
    const themeNext=themeShell.firstElementChild;
    const themeExisting=document.getElementById(THEME_CARD_ID);
    if(themeNext){
      if(themeExisting) themeExisting.replaceWith(themeNext);
      else document.getElementById(CARD_ID)?.insertAdjacentElement('afterend',themeNext);
    }else themeExisting?.remove();
    return true;
  }

  function hydrationCandidates(assets){
    const funds=assets.filter(asset=>isFundAsset(asset)&&assetTicker(asset)).sort((a,b)=>assetValue(b)-assetValue(a)).slice(0,18);
    const direct=assets.filter(asset=>!isFundAsset(asset)&&isThemeEligibleAsset(asset)&&assetTicker(asset)).sort((a,b)=>assetValue(b)-assetValue(a)).slice(0,24);
    const seen=new Set();
    return [...funds,...direct].filter(asset=>{
      const ticker=assetTicker(asset);
      if(!ticker||seen.has(ticker)) return false;
      seen.add(ticker); return true;
    }).slice(0,36);
  }

  async function hydrateLookthrough(force=false){
    if(S.loading) return S.lookthrough;
    const assets=(Array.isArray(getState()?.assets)?getState().assets:[]).filter(asset=>assetValue(asset)>0);
    const candidates=hydrationCandidates(assets);
    const marketAssets=assets.filter(isThemeEligibleAsset);
    const funds=marketAssets.filter(isFundAsset);
    if(!candidates.length){
      S.lookthrough=funds.length?buildLookthrough(marketAssets,{}):null;
      S.themes=buildThemeExposure(assets,{},window.VestraMarketStaticUniverse?.getStocks?.()||[]);
      render();
      return S.lookthrough;
    }
    if(Object.keys(S.details).length&&!force){render();return S.lookthrough;}
    S.loading=true;render();
    const details={...S.details};
    try{
      await window.VestraMarketLoader?.ensureHelpers?.();
      const hydrate=window.VestraMarketData?.hydrateTicker;
      if(typeof hydrate==='function'){
        for(let i=0;i<candidates.length;i+=6){
          const batch=candidates.slice(i,i+6);
          const settled=await Promise.allSettled(batch.map(asset=>hydrate(assetTicker(asset))));
          settled.forEach((row,index)=>{if(row.status==='fulfilled'&&row.value)details[assetTicker(batch[index])]=row.value;});
        }
      }
      S.details=details;
      S.lookthrough=funds.length?buildLookthrough(marketAssets,details):null;
      S.themes=buildThemeExposure(assets,details,window.VestraMarketStaticUniverse?.getStocks?.()||[]);
    }catch(_){
      S.details=details;
      S.lookthrough=funds.length?buildLookthrough(marketAssets,details):null;
      S.themes=buildThemeExposure(assets,details,window.VestraMarketStaticUniverse?.getStocks?.()||[]);
    }finally{
      S.loading=false;render();
    }
    return S.lookthrough;
  }

  function scheduleLookthrough(){
    if(S.scheduled) return;
    const assets=Array.isArray(getState()?.assets)?getState().assets:[];
    if(!assets.some(asset=>isThemeEligibleAsset(asset)&&assetTicker(asset))) return;
    S.scheduled=true;
    const run=()=>{S.scheduled=false;void hydrateLookthrough(false);};
    if(typeof requestIdleCallback==='function') requestIdleCallback(run,{timeout:2200});
    else setTimeout(run,1200);
  }

  function boot(){
    render(); scheduleLookthrough();
    window.addEventListener('vestra:app-ready',()=>{S.lookthrough=null;S.themes=null;S.details={};S.selectedTheme='';render();scheduleLookthrough();});
    window.addEventListener('vestra:market-ready',()=>{render();scheduleLookthrough();});
    const net=document.getElementById('kpiNet');
    if(net&&typeof MutationObserver==='function'){
      const observer=new MutationObserver(()=>{S.lookthrough=null;S.themes=null;S.details={};render();scheduleLookthrough();});
      observer.observe(net,{childList:true,subtree:true,characterData:true});
    }
    document.addEventListener('toggle',event=>{
      const details=event.target?.closest?.('.dpc-method[data-dpc-method]');
      if(!details) return;
      const key=details.dataset.dpcMethod;
      if(key==='concentration') S.concentrationMethodOpen=!!details.open;
      if(key==='theme') S.themeMethodOpen=!!details.open;
    },true);
    document.addEventListener('click',event=>{
      const methodSummary=event.target?.closest?.('.dpc-method > summary');
      if(methodSummary){
        const details=methodSummary.parentElement;
        const key=details?.dataset?.dpcMethod;
        const nextOpen=!details?.open;
        if(key==='concentration') S.concentrationMethodOpen=nextOpen;
        if(key==='theme') S.themeMethodOpen=nextOpen;
      }
      const themeTarget=event.target?.closest?.('[data-dpc-theme]');
      if(themeTarget){
        S.selectedTheme=text(themeTarget.dataset.dpcTheme);
        render();
        return;
      }
      if(event.target?.closest?.('[data-dpc-theme-close]')){
        S.selectedTheme='';
        render();
        return;
      }
      if(event.target?.closest?.('[data-dpc-themes-toggle]')){
        const count=Array.isArray(S.themes?.rows)?S.themes.rows.filter(row=>row.kind==='theme').length:0;
        if(S.themeView==='top3') S.themeView='top5';
        else if(S.themeView==='top5'&&count>5) S.themeView='all';
        else S.themeView='top3';
        render();
        return;
      }
      if(event.target?.closest?.('[data-dpc-holdings-toggle]')){
        S.holdingsExpanded=!S.holdingsExpanded;
        render();
        return;
      }
      const mode=event.target?.closest?.('[data-dpc-mode]')?.dataset?.dpcMode;
      if(mode==='direct'||mode==='lookthrough'){
        S.mode=mode;
        S.selectedTheme='';
        render();
        if(mode==='lookthrough') void hydrateLookthrough(false);
        return;
      }
      if(event.target?.closest?.('[data-view="assets"],#segAssets,#segLiabs')) setTimeout(()=>{render();scheduleLookthrough();},60);
    });
  }

  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot,{once:true}); else boot();

  window.VestraDashboardPortfolioConcentration=Object.freeze({
    version:'2.5',directHoldings,marketHoldings,isExplicitNonMarketAsset,concentrationSnapshot,buildLookthrough,buildThemeExposure,primaryTheme,hydrateLookthrough,render
  });
})();