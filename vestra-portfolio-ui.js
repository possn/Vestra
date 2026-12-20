/* Vestra Portfolio UI v3.5 — exploration focus mode separates analysis from base holdings. */
(() => {
  'use strict';

  const GROUPS = {
    decide: {label:'Prioridades', title:'O que merece atenção', sub:'Research, reforços e posições que merecem atenção.', kinds:['research','priority','reinforce','review']},
    positions:{label:'Posições', title:'As posições da carteira', sub:'Ações, ETFs, fundos e outros ativos.', kinds:[]},
    monitor:{label:'Risco e exposição', title:'Risco e exposição da carteira', sub:'Saúde, objetivos, concentração e resistência da carteira.', kinds:['target','history','risk','stress','inflation','overlap']},
    optimize:{label:'Otimização', title:'Onde posso melhorar', sub:'Compara, simula e só depois decide onde redistribuir.', kinds:['swap','etfopt','scenario','rebalance','map','plan']}
  };
  const SUPPORT_KINDS=new Set(['map','plan','stress','inflation']);
  const t=v=>String(v??'').trim();
  const num=v=>{const m=t(v).replace(',','.').match(/-?\d+(?:\.\d+)?/);return m?Number(m[0]):null;};
  let active='decide', focusing=false;

  function root(){
    const sh=document.getElementById('marketSheet'), c=document.getElementById('marketSheetContent');
    return (!sh || sh.hidden || t(sh.dataset.tool)!=='portfolio' || !c) ? null : c;
  }
  function card(kind,c){ return c?.querySelector(`[data-ux-kind="${kind}"]`) || null; }
  function text(c,rx){ if(!c)return ''; const el=[...c.querySelectorAll('small,strong,b,span,div,p')].find(x=>rx.test(t(x.textContent))); return t(el?.textContent); }
  function countRows(el){ return el ? el.querySelectorAll('.market-row,.market-research-queue-row,.market-fresh-row').length : 0; }
  function decisionCenter(c){ return [...c.querySelectorAll('.market-detail-card,section,div')].find(x=>/Portfolio Decision Center/i.test(t(x.textContent))&&/O que merece atenção agora/i.test(t(x.textContent))); }
  function kpiByLabel(c,label){
    const labels=[...c.querySelectorAll('small,span,div')].filter(x=>t(x.textContent).toLowerCase()===label.toLowerCase());
    for(const l of labels){ const box=l.parentElement; const strong=box?.querySelector('strong,b'); if(strong) return t(strong.textContent); const next=l.nextElementSibling; if(next) return t(next.textContent); }
    return '';
  }
  function metrics(c){
    const summary=c?.querySelector('.market-portfolio-summary');
    const dc=decisionCenter(c), dcTxt=t(dc?.textContent);
    const positions=t(summary?.dataset.vpuPositions)||kpiByLabel(c,'Posições')||'';
    const reviewTotal=num(c?.querySelector('.market-research-queue')?.dataset.queuePending);
    const research=t(summary?.dataset.vpuResearch)||kpiByLabel(c,'Com research')||'';
    const coverageRaw=t(summary?.dataset.vpuCoverage);
    const coverage=summary?(coverageRaw ? coverageRaw+'%' : ''):kpiByLabel(c,'Cobertura')||'';
    const conviction=t(dc?.dataset.vpuConviction)||(dcTxt.match(/CONVICÇÃO\s*([0-9.,]+)/i)||[])[1]||'';
    const risk=t(dc?.dataset.vpuRisk)||(dcTxt.match(/RISK (?:FIT|BUDGET)\s*([0-9.,]+)/i)||[])[1]||'';
    return {
      positions,research,coverage,conviction,risk,reviewTotal,
      reinforce:countRows(card('reinforce',c)), review:countRows(card('review',c)), swaps:countRows(card('swap',c)),
      researchPending:num(text(card('research',c),/\d+\s*pendentes/i))||countRows(card('research',c))
    };
  }
  function status(m){
    const conv=num(m.conviction), riskFit=num(m.risk), cov=num(m.coverage), review=num(m.review);
    if(num(m.positions)===0) return {title:'Carteira sem posições',tone:'neutral',sub:'Sem ativos para analisar.'};
    const materiallyPartial=cov!=null&&cov<80;
    const evidenceAvailable=cov!=null||riskFit!=null||conv!=null||review>0;
    let title=!evidenceAvailable?'Dados insuficientes para avaliar a carteira':materiallyPartial?'Avaliação parcial da carteira':'Carteira com indicadores disponíveis para revisão', tone=materiallyPartial?'warn':'neutral'; const bits=[];
    if(materiallyPartial)bits.push(`${cov}% do valor elegível com research`);
    if(review>0){bits.push(`${review} destaques${m.reviewTotal!=null?` de ${m.reviewTotal} na fila`:''}`);tone='warn';}
    if(riskFit!=null){if(materiallyPartial)bits.push('Risk Fit apenas da parte analisada');else if(riskFit<65){bits.push('Risk Fit baixo');tone='warn';title='A diversificação merece atenção';}else if(riskFit<85){bits.push('Risk Fit intermédio');tone='warn';}else bits.push('Risk Fit sólido');}
    if(conv!=null)bits.push(conv>=70?'convicção forte':conv<45?'convicção frágil':'convicção moderada');
    return {title,tone,sub:bits.slice(0,3).join(' · ')||(evidenceAvailable?'Consultar indicadores e respetiva cobertura.':'Sem indicadores suficientes para uma conclusão fiável.')};
  }
  function nextStep(m){
    const coverage=num(m.coverage), review=num(m.review), risk=num(m.risk);
    // Prioritise evidence quality before recommending portfolio changes.
    if(num(m.positions)===0)return {title:'Ainda não tens posições',detail:'Adiciona ou importa posições na Carteira para começar.',action:'positions'};
    if(coverage==null)return {title:'Sem valor elegível para calcular cobertura',detail:'Consulta as posições e os respetivos valores antes de avaliar o research.',action:'positions'};
    if(coverage<80)return {title:'Primeiro, confirmar a cobertura',detail:`Apenas ${m.coverage} do valor elegível tem research. Não extrapolar os indicadores para toda a carteira.`,action:'positions'};
    if(review>0)return {title:`${review} ${review===1?'posição merece':'posições merecem'} revisão`,detail:'Consulta as prioridades antes de considerar reforços ou trocas.',action:'review'};
    if(risk!=null&&risk<65)return {title:'Rever a diversificação',detail:'O Risk Fit da parte analisada está baixo. Investiga a exposição antes de agir.',action:'risk'};
    return {title:'Sem urgência identificada nos indicadores',detail:'Consulta as posições e acompanha alterações; não é uma recomendação de transação.',action:'positions'};
  }
  function tone(v,reverse=false){ const x=num(v); if(x==null)return'neutral'; if(reverse)return x>=75?'bad':x>=55?'warn':'good'; return x>=70?'good':x>=50?'warn':'bad'; }
  function healthBar(label,value,reverse=false){
    const raw=num(value), available=raw!=null;
    const x=available?Math.max(0,Math.min(100,raw)):0;
    return `<div class="vpu-health-row"><div><span>${label}</span><b>${available?value:'—'}${available&&!String(value).includes('%')?'/100':''}</b></div><div class="vpu-track"><i class="is-${tone(value,reverse)}" style="width:${x}%"></i></div></div>`;
  }
  function ensureHero(c){
    let hero=c.querySelector('.vpu-overview'), created=false; const m=metrics(c), st=status(m), next=nextStep(m);
    if(!hero){ hero=document.createElement('section'); hero.className='vpu-overview'; created=true; const dc=decisionCenter(c); if(dc)dc.insertAdjacentElement('beforebegin',hero); else c.prepend(hero); }
    const cov=num(m.coverage), covText=m.coverage||'—';
    const signature=JSON.stringify([m.positions,m.research,m.coverage,m.conviction,m.risk,m.reinforce,m.review,m.reviewTotal,m.swaps,st.title,st.tone,st.sub,next.title,next.detail]);
    if(hero.dataset.signature!==signature){
      hero.dataset.signature=signature;
      hero.innerHTML=`<div class="vpu-kicker">MINHAS POSIÇÕES</div><div class="vpu-next-step" role="status"><small>O ESSENCIAL</small><strong></strong><span></span></div><div class="vpu-status is-${st.tone}"><div><strong>${st.title}</strong><span>${st.sub}</span></div><button type="button" data-vpu-detail aria-label="Abrir diagnóstico e métricas da carteira">Ver diagnóstico</button></div><div class="vpu-grid"><div><small>Posições</small><strong>${m.positions||'—'}</strong><span>na carteira</span></div><div><small>Em destaque</small><strong>${m.review||0}</strong><span>${m.reviewTotal==null?'para investigar':`de ${m.reviewTotal} na fila`}</span></div><div><small>Cobertura</small><strong>${m.coverage||'—'}</strong><span>do research disponível</span></div></div><p class="vpu-evidence">${m.research||'—'} posições com research · As classificações dependem dos dados disponíveis. Risk Fit: maior é melhor, mas não representa certeza sobre posições sem cobertura.</p><div class="vpu-actions"><button type="button" class="vpu-primary-action" data-vpu-positions>Ver as minhas posições</button><button type="button" data-vpu-open-analysis>Explorar análises</button></div><details class="vpu-snapshot"><summary>Ver saúde e métricas da carteira</summary><div class="vpu-snapshot-head"><div><small>SAÚDE DA CARTEIRA</small><strong>Indicadores das posições analisáveis · Risk Fit: maior é melhor</strong></div></div><div class="vpu-health">${healthBar('Convicção',m.conviction)}${healthBar('Risk Fit',m.risk)}<div class="vpu-health-row"><div><span>Cobertura</span><b>${covText}</b></div><div class="vpu-track"><i class="is-${cov!=null&&cov>=70?'good':cov!=null&&cov>=40?'warn':'bad'}" style="width:${Math.max(0,Math.min(100,cov??0))}%"></i></div></div></div></details>`;
      hero.querySelector('.vpu-next-step strong').textContent=next.title;
      hero.querySelector('.vpu-next-step span').textContent=next.detail;
      // The research count is a number of distinct resolved tickers. Coverage
      // instead measures their value / all research-eligible portfolio value.
      // They have different denominators and must never look interchangeable.
      hero.querySelector('.vpu-grid>div:last-child small').textContent='Cobertura por valor';
      hero.querySelector('.vpu-grid>div:last-child span').textContent=cov==null?'por determinar':'dos ativos elegíveis';
      hero.querySelector('.vpu-evidence').textContent=cov==null?'':`${m.research||'—'} instrumentos com research · A cobertura mede valor, não percentagem de títulos.`;
      hero.querySelector('.vpu-health-row:last-child span').textContent='Cobertura por valor';
    }
    // Older analysis shortcut buttons may still be present in cached markup.
    // Do not offer dead-end actions when the underlying analysis has no rows.
    // Availability is derived from actual rendered cards, not stale headline counts.
    for(const button of hero.querySelectorAll('[data-vpu-jump]')){
      const kind=button.dataset.vpuJump;
      const target=card(kind,c);
      const available=!!target && countRows(target)>0;
      button.disabled=!available;
      button.setAttribute('aria-disabled',available?'false':'true');
      button.title=available?'Abrir análise':'Sem resultados disponíveis nesta análise';
    }
    if(created){const dc=decisionCenter(c); if(dc)dc.hidden=true;}
    return hero;
  }
  function classify(cardEl){
    const kind=t(cardEl.dataset.uxKind); for(const [g,meta] of Object.entries(GROUPS)) if(meta.kinds.includes(kind)) return g;
    const tagged=t(cardEl.dataset.ux455Group||cardEl.dataset.ux454GroupCard); if(tagged&&GROUPS[tagged]&&tagged!=='positions') return tagged;
    const x=t(cardEl.textContent).toLowerCase();
    if(/fila de revisão|prioridades da carteira|candidatos a reforço|posições a rever|capital novo.*reforçar/.test(x))return'decide';
    if(/aderência aos objetivos|evolução da carteira|diversificação da carteira|como reage a parte analisável|como reage a parte classificável à inflação|objetivos da carteira/.test(x))return'monitor';
    if(/concentração e overlap/.test(x))return'monitor';
    if(/alternativas no mesmo setor|substituíres pelo mesmo valor|mapa da carteira|onde melhora mais este capital|plano de rebalanceamento|trocas inteligentes/.test(x))return'optimize';
    return'';
  }
  function ensureExplore(c,hero){
    let reveal=c.querySelector('.vpu-reveal'); if(!reveal){ reveal=document.createElement('div'); reveal.className='vpu-reveal'; reveal.innerHTML='<div><small>ANÁLISE DAS POSIÇÕES</small><strong>O que queres investigar?</strong><span>Prioridades, monitorização ou alternativas — uma área de cada vez.</span></div><button type="button" data-vpu-toggle>Abrir análise</button>'; hero.insertAdjacentElement('afterend',reveal); } return reveal;
  }
  function ensureTabs(c,reveal){
    let shell=c.querySelector('.vpu-tabs-shell'); if(!shell){ shell=document.createElement('section'); shell.className='vpu-tabs-shell'; shell.innerHTML=`<div class="vpu-tabs-head"><div><strong>Explorar a carteira</strong></div><button type="button" data-vpu-toggle aria-label="Fechar análise" hidden>×</button></div><div class="vpu-tabs" role="tablist" aria-label="Análise da carteira">${Object.entries(GROUPS).map(([id,g])=>`<button type="button" role="tab" data-vpu-tab="${id}"><strong>${g.label}</strong><span>${g.sub}</span></button>`).join('')}</div><div class="vpu-tab-intro"><strong></strong><span></span></div><div class="vpu-optimize-guide" hidden><button type="button" data-vpu-guide="swap"><small>1</small><span><b>Encontrar alternativa</b><em>Comparar opções melhores</em></span><i class="vpu-step-state">Comparar</i></button><button type="button" data-vpu-guide="scenario"><small>2</small><span><b>Simular impacto</b><em>Ver antes de trocar</em></span><i class="vpu-step-state">Simular</i></button><button type="button" data-vpu-guide="rebalance"><small>3</small><span><b>Redistribuir capital</b><em>Escolher onde melhora mais</em></span><i class="vpu-step-state">Decidir</i></button></div>`; reveal.insertAdjacentElement('afterend',shell); } return shell;
  }
  function cardCount(el){return countRows(el)||null;}
  function ensureExit(c){
    let exit=c.querySelector(':scope > .vpu-exit');
    const firstBase=c.querySelector(':scope > .market-portfolio-section,:scope > details.market-detail-disclosure');
    if(!exit){
      exit=document.createElement('div');exit.className='vpu-exit';
      exit.innerHTML='<button type="button" data-vpu-exit><span>Terminei esta análise</span><strong>Ver posições da carteira →</strong></button>';
    }
    if(firstBase&&exit.nextElementSibling!==firstBase)firstBase.insertAdjacentElement('beforebegin',exit);
    return exit;
  }
  function syncGroupScan(c,tabs){
    const meta=GROUPS[active]||GROUPS.decide;
    tabs.querySelectorAll('[data-vpu-tab]').forEach(b=>{
      const group=b.dataset.vpuTab, cards=[...c.querySelectorAll('.vpu-section-card')].filter(el=>el.dataset.vpuGroup===group);
      // The tab label is the navigation target. Counts are metadata, never competing text.
      b.querySelector('.vpu-tab-count')?.remove();
      b.setAttribute('aria-label',group==='positions'?'Posições da carteira':`${GROUPS[group].label}: ${cards.length} análises`);
    });
    c.querySelectorAll('.vpu-section-card').forEach(el=>{
      let cue=el.querySelector(':scope > .vpu-card-cue');
      const rows=cardCount(el),kind=t(el.dataset.uxKind);
      if(kind==='overlap')el.dataset.vpuScanTitle='Concentração e overlap';else delete el.dataset.vpuScanTitle;
      const labels={research:'Research pendente',priority:'Prioridade',reinforce:'Possível reforço',review:'Rever',target:'Objetivos',history:'Evolução',risk:'Risco',stress:'Stress test',inflation:'Inflação',swap:'Comparar alternativas',etfopt:'Comparar ETFs',scenario:'Simular impacto',rebalance:'Redistribuir capital',overlap:'Análise de apoio',map:'Mapa de decisões',plan:'Até 3 movimentos'};
      if(!labels[kind]){cue?.remove();return;}
      if(!cue){cue=document.createElement('span');cue.className='vpu-card-cue';el.appendChild(cue);}
      const countable=['research','reinforce','review'].includes(kind);
      const pending=kind==='research'?num(el.dataset.queuePending):null;
      cue.textContent=kind==='research'&&pending!=null?`Fila de revisão · ${pending} pendentes`:countable&&rows?`${labels[kind]} · ${rows}`:labels[kind];
      el.classList.toggle('vpu-support-start',active==='optimize'&&kind==='map');
    });
    const intro=tabs.querySelector('.vpu-tab-intro');if(intro)intro.dataset.vpuMode=active;
  }
  function apply(){
    const c=root(); if(!c)return; c.classList.add('vpu-portfolio');
    const hero=ensureHero(c), reveal=ensureExplore(c,hero), tabs=ensureTabs(c,reveal), exit=ensureExit(c);
    if(c.dataset.vpuExpanded===undefined)c.dataset.vpuExpanded='1';
    if(c.dataset.vpuExpanded!=='1')active='positions';
    else if(active==='positions')active='decide';
    const expanded=c.dataset.vpuExpanded==='1';
    const showSupport=c.dataset.vpuShowSupport==='1';
    exit.hidden=!expanded;
    tabs.hidden=false;
    tabs.querySelector('[data-vpu-toggle]').hidden=true;
    const meta=GROUPS[active]||GROUPS.decide;
    tabs.querySelectorAll('[data-vpu-tab]').forEach(b=>{const on=b.dataset.vpuTab===active;b.classList.toggle('is-active',on);b.setAttribute('aria-selected',on?'true':'false');});
    const introTitle=tabs.querySelector('.vpu-tab-intro strong'),introSub=tabs.querySelector('.vpu-tab-intro span');
    if(introTitle&&introTitle.textContent!==meta.title)introTitle.textContent=meta.title;
    if(introSub){const compact=active==='optimize'?'Segue os três passos abaixo.':'';if(introSub.textContent!==compact)introSub.textContent=compact;}
    const guide=tabs.querySelector('.vpu-optimize-guide'); if(guide)guide.hidden=!expanded||active!=='optimize';
    let supportCount=0;
    c.querySelectorAll('.market-detail-card[data-collapsible="1"],[data-ux-kind]').forEach(el=>{
      const g=classify(el);if(!g)return;
      el.classList.add('vpu-section-card');el.dataset.vpuGroup=g;
      const secondary=SUPPORT_KINDS.has(t(el.dataset.uxKind))&&g===active;
      if(secondary)supportCount++;
      el.classList.toggle('vpu-hidden',!expanded||g!==active||(secondary&&!showSupport));
    });
    let more=tabs.querySelector('[data-vpu-support]');
    if(!more){more=document.createElement('button');more.type='button';more.dataset.vpuSupport='1';more.className='vpu-support-toggle';tabs.appendChild(more);}
    more.hidden=!expanded||supportCount===0;
    const supportLabel=showSupport?'Ocultar análises de apoio':`Ver mais análises (${supportCount})`;
    if(more.textContent!==supportLabel)more.textContent=supportLabel;
    more.setAttribute('aria-expanded',showSupport?'true':'false');
    syncGroupScan(c,tabs);
    syncOptimizeGuide(c,null);
    const btn=reveal.querySelector('[data-vpu-toggle]'),label=expanded?'Fechar análise':'Abrir análise'; if(btn&&btn.textContent!==label)btn.textContent=label;
  }
  function focusCard(c,target){
    if(!target)return null;
    focusing=true;
    try{
      c.querySelectorAll('.vpu-section-card').forEach(el=>{
        if(el.classList.contains('vpu-hidden')||el===target)return;
        if(!el.classList.contains('is-collapsed'))el.querySelector(':scope > [data-collapse-toggle],:scope > .market-collapse-toggle')?.click();
      });
      if(target.classList.contains('is-collapsed'))target.querySelector(':scope > [data-collapse-toggle],:scope > .market-collapse-toggle')?.click();
      return target;
    }finally{focusing=false;}
  }
  function collapseActive(c){
    c.querySelectorAll('.vpu-section-card').forEach(el=>{
      if(el.classList.contains('vpu-hidden')||el.classList.contains('is-collapsed'))return;
      el.querySelector(':scope > [data-collapse-toggle],:scope > .market-collapse-toggle')?.click();
    });
    if(active==='optimize')syncOptimizeGuide(c,null);
  }
  function syncOptimizeGuide(c,target=null){
    const guide=c.querySelector('.vpu-optimize-guide');if(!guide)return;
    const steps=['swap','scenario','rebalance'];
    let current='';
    if(target)current=steps.find(step=>optimizeTarget(c,step)===target)||'';
    guide.querySelectorAll('[data-vpu-guide]').forEach((b,i)=>{
      const available=!!optimizeTarget(c,b.dataset.vpuGuide);
      b.disabled=!available;
      b.title=available?'Abrir esta análise':'Análise indisponível para os dados atuais';
      const on=b.dataset.vpuGuide===current;b.classList.toggle('is-current',on);
      b.setAttribute('aria-current',on?'step':'false');
      const state=b.querySelector('.vpu-step-state');if(state)state.textContent=on?'Agora':i===0?'Comparar':i===1?'Simular':'Decidir';
    });
  }
  function optimizeTarget(c,step){
    // Stable semantic identity first: text headings can change or be localized.
    if(step==='swap')return card('swap',c);
    if(step==='scenario')return card('scenario',c);
    if(step==='rebalance')return card('rebalance',c);
    return null;
  }
  function jump(kind){ const c=root(), target=card(kind,c); if(!target)return; c.dataset.vpuExpanded='1'; if(SUPPORT_KINDS.has(kind))c.dataset.vpuShowSupport='1'; active=classify(target)||active; try{localStorage.setItem('vestra.portfolio.analysisTab',active);}catch{} apply(); focusCard(c,target); setTimeout(()=>target.scrollIntoView({behavior:'smooth',block:'start'}),30); }
  function style(){ if(document.querySelector('link[rel="stylesheet"][href*="vestra-portfolio-ui.css"]') || document.getElementById('vestra-portfolio-ui-style'))return; const link=document.createElement('link'); link.id='vestra-portfolio-ui-style'; link.rel='stylesheet'; link.href='vestra-portfolio-ui.css?v=3.5-guided-v4'; document.head.appendChild(link); }
  // Keep navigation inside the sheet; scrollIntoView can also scroll the
  // document viewport in mobile WebKit, hiding the persistent close control.
  function scrollAnalysisIntoView(target, block='nearest'){
    const sheet=document.getElementById('marketSheet');
    if(!target||!sheet||!sheet.contains(target))return;
    const rect=target.getBoundingClientRect(), bounds=sheet.getBoundingClientRect();
    const top=bounds.top+64, bottom=bounds.bottom-12;
    let delta=0;
    if(block==='start'||rect.top<top)delta=rect.top-top;
    else if(rect.bottom>bottom)delta=Math.min(rect.bottom-bottom,rect.top-top);
    if(delta)sheet.scrollTop+=delta;
  }
  document.addEventListener('click',e=>{
    const toggle=e.target.closest?.('[data-collapse-toggle]');
    if(toggle&&!focusing){
      const target=toggle.closest?.('.vpu-section-card');
      if(target?.classList.contains('is-collapsed')&&!target.classList.contains('vpu-hidden')){
        const c=root();if(!c)return;
        e.preventDefault();e.stopPropagation();focusCard(c,target);
        if(active==='optimize')syncOptimizeGuide(c,target);
        setTimeout(()=>target.scrollIntoView({behavior:'smooth',block:'nearest'}),20);
        return;
      }
    }
    const direct=e.target.closest?.('.vpu-section-card.is-collapsed');
    if(direct&&!e.target.closest?.('a,button,input,select,textarea,[role="button"]')){
      const c=root();if(!c||direct.classList.contains('vpu-hidden'))return;
      e.preventDefault();focusCard(c,direct);
      if(active==='optimize')syncOptimizeGuide(c,direct);
      setTimeout(()=>direct.scrollIntoView({behavior:'smooth',block:'nearest'}),20);
      return;
    }
    const support=e.target.closest?.('[data-vpu-support]');if(support){const c=root();if(!c)return;e.preventDefault();const opening=c.dataset.vpuShowSupport!=='1';c.dataset.vpuShowSupport=opening?'1':'0';apply();if(opening)collapseActive(c);return;}
    const exit=e.target.closest?.('[data-vpu-exit]'); if(exit){const c=root();if(!c)return;e.preventDefault();c.dataset.vpuExpanded='0';apply();setTimeout(()=>c.querySelector(':scope > .market-portfolio-section,:scope > details.market-detail-disclosure')?.scrollIntoView({behavior:'smooth',block:'start'}),20);return;}
    const positions=e.target.closest?.('[data-vpu-positions]'); if(positions){const c=root();if(!c)return;e.preventDefault();c.dataset.vpuExpanded='0';apply();const base=c.querySelector(':scope > .market-portfolio-section,:scope > details.market-detail-disclosure');if(base){if(base.tagName==='DETAILS')base.open=true;base.scrollIntoView({behavior:'smooth',block:'start'});}return;}
    const openAnalysis=e.target.closest?.('[data-vpu-open-analysis]'); if(openAnalysis){const c=root();if(!c)return;e.preventDefault();c.dataset.vpuExpanded='1';apply();collapseActive(c);scrollAnalysisIntoView(c.querySelector('.vpu-tabs-shell'),'start');return;}
    const detail=e.target.closest?.('[data-vpu-detail]'); if(detail){const c=root();if(!c)return;e.preventDefault();const snapshot=c.querySelector('.vpu-snapshot');if(snapshot){snapshot.open=true;snapshot.scrollIntoView({behavior:'smooth',block:'nearest'});}return;}
    const j=e.target.closest?.('[data-vpu-jump]'); if(j){e.preventDefault();jump(j.dataset.vpuJump);return;}
    const q=e.target.closest?.('[data-vpu-toggle]'); if(q){const c=root();if(!c)return;const opening=c.dataset.vpuExpanded!=='1';c.dataset.vpuExpanded=opening?'1':'0';apply();if(opening){collapseActive(c);setTimeout(()=>scrollAnalysisIntoView(c.querySelector('.vpu-tabs-shell'),'start'),20);}return;}
    const tab=e.target.closest?.('[data-vpu-tab]'); if(tab){active=tab.dataset.vpuTab||'decide';const c=root();if(c){c.dataset.vpuShowSupport='0';c.dataset.vpuExpanded=active==='positions'?'0':'1';}try{localStorage.setItem('vestra.portfolio.analysisTab',active);}catch{}apply();if(c){collapseActive(c);setTimeout(()=>scrollAnalysisIntoView(c.querySelector('.vpu-tab-intro')),30);}return;}
    const guide=e.target.closest?.('[data-vpu-guide]'); if(guide){const c=root();if(!c)return;const target=optimizeTarget(c,guide.dataset.vpuGuide);if(!target)return;focusCard(c,target);syncOptimizeGuide(c,target);setTimeout(()=>target.scrollIntoView({behavior:'smooth',block:'start'}),30);return;}
  },true);
  function start(){style();try{const saved=localStorage.getItem('vestra.portfolio.analysisTab');if(GROUPS[saved]&&saved!=='positions')active=saved;}catch{}}
  window.VestraPortfolioUI=Object.freeze({refresh:apply,version:'4.0'});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true}); else start();
})();
