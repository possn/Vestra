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
  globalThis.VestraHeartbeatTransition = Object.freeze({verified,rank});
})();
