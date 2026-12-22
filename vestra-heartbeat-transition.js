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

  function validCarry(row,generatedAt,minimumUsd,now=Date.now()){
    const stamp=Date.parse(row?.verified_at),publication=Date.parse(generatedAt);
    const expiry=Date.parse(row?.carry_expires_at), proof=row?.same_session_listing;
    if(![stamp,publication,expiry].every(Number.isFinite)||stamp>publication||publication>now||
       now>=expiry||!verified(row,row.verified_at,minimumUsd,now))return false;
    const day=new Date(stamp).toISOString().slice(0,10);
    if(day!==new Date(publication).toISOString().slice(0,10)||
       expiry!==Date.parse(day+'T17:00:00Z'))return false;
    let session=new Date(day+'T00:00:00Z');
    do{session.setUTCDate(session.getUTCDate()-1);}while(session.getUTCDay()===0||session.getUTCDay()===6);
    let expected=session.toISOString().slice(0,10);
    if(expected==='2026-12-25'){
      const calendar=row.pre_pivot_demand?.session_calendar_evidence;
      if(calendar?.ticker!==row.ticker||calendar.exchange!==proof?.exchange||
        calendar.scheduled_closure!==expected||calendar.expected_completed_session!=='2026-12-24')return false;
      expected='2026-12-24';
    }
    if(row.last_session!==expected)return false;
    const listing=proof?.listing,canonical=proof?.canonical,sourceTime=Date.parse(listing?.source_created_at);
    const venues={nasdaqlisted:['NMS','NGM','NCM'],otherlisted:['NYQ','ASE','PCX']};
    const allowed=venues[String(listing?.source||'').replace(/\.txt$/,'')];
    return proof?.ticker===row.ticker&&proof.currency==='USD'&&
      canonical?.ticker===row.ticker&&canonical.currency==='USD'&&canonical.quote_type==='EQUITY'&&
      typeof canonical.name==='string'&&canonical.name.trim()!==''&&
      listing?.ticker===row.ticker&&listing.exchange===proof.exchange&&allowed?.includes(proof.exchange)===true&&
      listing.policy==='nasdaq_trader_exact_common_stock_at_capture_v1'&&
      listing.security_class==='directory_declares_common_stock'&&
      typeof listing.security_name==='string'&&listing.security_name.trim()!==''&&
      /^[a-f0-9]{64}$/.test(listing.source_sha256)&&Number.isFinite(sourceTime)&&sourceTime<=stamp&&
      stamp-sourceTime<=72*3600000;
  }
  function rows(publication,minimumUsd,now=Date.now()){
    const block=publication?.heartbeat_sma150_transition;
    if(block?.policy!=='heartbeat_sma150_transition_v1'||block.captured_at!==publication.generated_at||
       block.probability_calibrated!==false||!Array.isArray(block.rows))return [];
    const current=block.rows.filter(row=>row?.carry_expires_at==null&&
      verified(row,publication.generated_at,minimumUsd(row),now));
    const carry=publication.heartbeat_sma150_same_session_carry;
    if(carry?.policy!=='heartbeat_same_session_carry_v1'||carry.as_of!==publication.generated_at||
       !Array.isArray(carry.rows))return current;
    // A ticker present in the new slot is not "un-reobserved".
    const observed=new Set(block.rows.map(row=>row?.ticker));
    return [...current,...carry.rows.filter(row=>!observed.has(row?.ticker)&&
      validCarry(row,publication.generated_at,minimumUsd(row),now))];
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
  globalThis.VestraHeartbeatTransition = Object.freeze({verified,validCarry,rows,rank});
})();
