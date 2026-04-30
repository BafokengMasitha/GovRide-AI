// ── AI — Fleet Manager ──────────────────────────────────────────
async function loadAIHealth(){
  try{
    const h=await api('/ai/health');
    const el=$('ai-health-body'); if(!el)return;
    const mk=(label,val,ok)=>`<div style="background:var(--smoke);border-radius:8px;padding:9px 12px"><div style="font-size:9px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;color:var(--slate);margin-bottom:3px">${label}</div><div style="font-size:13px;font-weight:800;color:${ok?'var(--ok)':'var(--err)'}">${val}</div></div>`;
    el.innerHTML=mk('Demand Model',h.demand_model_loaded?(h.demand_model_version||'Loaded'):'Not Trained',h.demand_model_loaded)
      +mk('Anomaly Model',h.anomaly_model_loaded?(h.anomaly_model_version||'Loaded'):'Not Trained',h.anomaly_model_loaded)
      +mk('MAPE',h.demand_mape!=null?h.demand_mape.toFixed(1)+'%':'—',h.demand_mape!=null)
      +mk('Last Trained',h.last_trained_at?fmtDt(h.last_trained_at,true):'Never',h.last_trained_at!=null);
  }catch(e){const el=$('ai-health-body');if(el)el.innerHTML=`<div style="color:var(--slate);font-size:12px">Model health unavailable — train first via POST /ai/train</div>`}
}

async function loadAIDemandChart(){
  try{
    const fc=await api('/ai/forecast/demand/latest');
    const days=fc.daily_forecasts||[];
    if(!days.length){const el=$('ai-fc-meta');if(el)el.textContent='No forecast yet — run a check first.';return;}
    const el=$('ai-fc-meta');
    if(el)el.textContent=`Fleet capacity: ${fc.government_fleet_capacity} · Shortage days: ${fc.total_shortage_days} · MAPE: ${fc.mape_last_eval!=null?fc.mape_last_eval.toFixed(1)+'%':'—'} · v${fc.model_version}`;
    const canvas=$('ai-fc-chart'); if(!canvas)return;
    if(canvas._chart){canvas._chart.destroy();}
    canvas._chart=new Chart(canvas,{type:'bar',data:{
      labels:days.map(d=>d.date.slice(5)),
      datasets:[
        {label:'Predicted',data:days.map(d=>d.predicted_demand),backgroundColor:days.map(d=>d.shortage_detected?'rgba(239,68,68,.6)':'rgba(26,86,255,.55)'),borderRadius:4},
        {label:'Fleet Cap',data:days.map(()=>fc.government_fleet_capacity),type:'line',borderColor:'rgba(16,185,129,.8)',borderWidth:2,pointRadius:0,fill:false},
      ]
    },options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{labels:{font:{size:10}}}},scales:{y:{beginAtZero:true,ticks:{font:{size:10}}}}}});
  }catch(e){}
}

async function aiRunCheck(){
  const btn=document.querySelector('[onclick="aiRunCheck()"]');
  if(btn){btn.disabled=true;btn.textContent='Running…';}
  try{
    const r=await api('/ai/run-check','POST',{requested_by:_user?.user_id||'FM',forecast_days:7});
    toast(r.message||'Check complete','ok');
    await loadAI(); await loadAIDemandChart(); await loadAIHealth();
    // Show shortage warnings
    const warnings=r.shortage_warnings||[];
    const sb=$('ai-shortage-body'); const ab=$('ai-activate-btn');
    if(sb){
      if(warnings.length){
        if(ab)ab.style.display='';
        sb.innerHTML=`<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;padding:4px 0">`
          +warnings.map(w=>{
            const sc={low:'var(--ok)',moderate:'var(--warn)',high:'var(--err)',critical:'#7C3AED'};
            return `<div style="background:var(--smoke);border-radius:8px;padding:10px 12px;border-left:3px solid ${sc[w.severity]||'var(--slate)'}">
              <div style="font-size:10px;font-weight:700;color:${sc[w.severity]||'var(--slate)'};text-transform:uppercase">${w.severity}</div>
              <div style="font-size:13px;font-weight:800;margin:2px 0">${w.date}</div>
              <div style="font-size:11px;color:var(--slate)">Need <b style="color:var(--err)">${w.private_vehicles_needed}</b> standby · Sm=${w.shortage_magnitude.toFixed(1)}</div>
            </div>`;
          }).join('')+`</div>`;
        // store dates for activation
        window._aiShortageDates=warnings.map(w=>w.date);
      } else {
        if(ab)ab.style.display='none';
        sb.innerHTML=`<div class="al aok">No shortages predicted over the next 7 days.</div>`;
        window._aiShortageDates=[];
      }
    }
  }catch(e){toast(e.message,'err');}
  finally{if(btn){btn.disabled=false;btn.textContent='▶ Run Check';}}
}

async function aiActivateStandby(){
  const dates=window._aiShortageDates||[];
  if(!dates.length){toast('No shortage dates to activate','warn');return;}
  try{
    const r=await api('/ai/shortage/activate-standby','POST',{shortage_dates:dates,activated_by:_user?.user_id||'FM'});
    toast(r.message||`${r.total_providers} providers activated`,'ok');
    $('ai-activate-btn').style.display='none';
  }catch(e){toast(e.message,'err')}
}

async function loadAI(){
  try{
    const [pending,history]=await Promise.all([
      api('/ai/anomaly/pending').catch(()=>({total_pending:0,items:[]})),
      api('/ai/anomaly/history?page=1&page_size=20').catch(()=>({total:0,items:[]})),
    ]);
    const rr=history.items||[];
    const pcount=(pending.total_pending||0);
    pip('panom',pcount);
    const pb=$('ai-pending-badge');
    if(pb)pb.textContent=pcount?`${pcount} pending review`:'';
    $('an-tb').innerHTML=rr.length?rr.map(r=>`<tr>
      <td class="mono" style="font-size:9.5px;color:var(--blue2)">${r.trip_id||'—'}</td>
      <td style="font-weight:800;color:${(r.z_score||0)>5?'var(--err)':(r.z_score||0)>3?'var(--warn)':'var(--ok)'}">
        ${r.z_score!=null?r.z_score.toFixed(2):'—'}</td>
      <td>${badge(r.severity||'none')}</td>
      <td style="color:var(--slate)">M ${r.expected_lsl!=null?r.expected_lsl.toFixed(2):'—'}</td>
      <td style="font-weight:700;color:var(--err)">M ${r.actual_lsl!=null?r.actual_lsl.toFixed(2):'—'}</td>
      <td style="font-weight:700">${r.discrepancy_pct!=null?r.discrepancy_pct.toFixed(1)+'%':'—'}</td>
      <td style="font-size:10px;color:var(--slate)">${fmtDt(r.detected_at,true)}</td>
      <td>${r.confirmed?`<span class="bd ${r.label==='true_anomaly'?'brr':'bgg'}">${r.label==='true_anomaly'?'Fraud':'False Positive'}</span>`:'<span class="bd bww">Pending</span>'}</td>
      <td>${!r.confirmed?`<button class="btn berr bxs" onclick="confAnom('${r.trip_id}','true_anomaly')">Fraud</button> <button class="btn bg bxs" onclick="confAnom('${r.trip_id}','false_positive')">FP</button>`:'—'}</td>
    </tr>`).join(''):emr(9,'No anomalies flagged — all fuel usage within expected parameters');
  }catch(e){toast(e.message,'err')}
}

async function runAnomalyCheck(){
  const p={
    trip_id:$('fa-tid').value||'MANUAL-TEST',
    vehicle_id:$('fa-vid').value||'VH-001',
    vehicle_type:$('fa-vt').value,
    distance_km:parseFloat($('fa-di').value)||100,
    terrain_difficulty_score:parseFloat($('fa-td').value)||0.3,
    trip_cost_lsl:parseFloat($('fa-cost').value)||0,
    rate_per_km:parseFloat($('fa-rate').value)||7.5,
  };
  const sc={none:'aok',mild:'aw',severe:'aerr'};
  try{
    const r=await api('/ai/anomaly/detect','POST',p);
    $('fa-res').innerHTML=`<div class="al ${sc[r.severity]||'aok'}">
      <b>${r.anomaly_detected?'⚠ Anomaly Detected':'✓ Normal'}</b> —
      Expected: <b>M ${r.expected_fuel_lsl.toFixed(2)}</b> ·
      Actual: <b>M ${r.actual_fuel_lsl.toFixed(2)}</b> ·
      Z-score: <b>${r.z_score.toFixed(2)}</b> · Severity: <b>${r.severity}</b><br>
      <span style="font-size:11px;color:var(--slate)">${r.explanation}</span>
    </div>`;
    if(r.anomaly_detected)loadAI();
  }catch(e){$('fa-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
}

async function confAnom(tripId,label){
  try{
    await api('/ai/anomaly/confirm','POST',{trip_id:tripId,label,confirmed_by:_user?.user_id||'FM'});
    toast(label==='true_anomaly'?'Confirmed as fraud':'Dismissed as false positive','ok');
    loadAI();
  }catch(e){toast(e.message,'err')}
}

// ── AI — Admin Manager ──────────────────────────────────────────
let _amForecastDate=null;

async function loadAMai(){
  const mid=_user?.ministry_id;
  if(!mid){$('am-shortage-body').innerHTML=`<div class="al aerr">No ministry assigned to your account.</div>`;return;}
  const sub=$('am-ai-sub'); if(sub)sub.textContent=`Ministry ${mid} · Demand forecast & anomaly overview`;
  try{
    const d=await api(`/ai/dashboard/admin/${mid}`);
    // Stats
    const sr_el=$('am-ai-sr');
    if(sr_el)sr_el.innerHTML=sr([
      ['Shortage Days',d.forecast_summary?.shortage_days||0,'Next 7 days',d.forecast_summary?.shortage_days?'err':'ok'],
      ['Max Vehicles',d.forecast_summary?.max_vehicles_needed||0,'Standby needed','warn'],
      ['Anomalies',d.anomaly_summary?.total_detected||0,'Total flagged',''],
      ['Pending Review',d.anomaly_summary?.pending_review||0,'Awaiting confirm',d.anomaly_summary?.pending_review?'warn':'ok'],
    ]);

    // Forecast status banner
    const status=d.forecast_status;
    const banner=$('am-ai-banner');
    if(banner){
      if(status==='accepted'){
        banner.style.display='';banner.innerHTML=`<div class="al aok">✓ You accepted this forecast. Fleet manager has been notified to activate standby.</div>`;
      } else if(status==='rejected'){
        banner.style.display='';banner.innerHTML=`<div class="al aw">✗ You rejected this forecast. No standby activation will occur.</div>`;
      } else { banner.style.display='none'; }
    }

    // Accept/reject buttons — only show if pending and shortages exist
    const ab=$('am-accept-btn'),rb=$('am-reject-btn');
    const showActions=status==='pending'&&(d.forecast_summary?.shortage_days||0)>0;
    if(ab)ab.style.display=showActions?'':'none';
    if(rb)rb.style.display=showActions?'':'none';
    _amForecastDate=d.forecast_summary?.latest_forecast_date||new Date().toISOString().slice(0,10);

    // Forecast meta
    const fc_meta=$('am-fc-meta');
    if(fc_meta)fc_meta.textContent=`Model: ${d.model_version||'—'} · Status: ${status}`;

    // Shortage cards
    const shortages=d.upcoming_shortages||[];
    const sb=$('am-shortage-body');
    if(sb){
      if(shortages.length){
        sb.innerHTML=`<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;padding:4px 0">`
          +shortages.map(w=>{
            const sc={low:'var(--ok)',moderate:'var(--warn)',high:'var(--err)',critical:'#7C3AED'};
            return `<div style="background:var(--smoke);border-radius:8px;padding:10px 12px;border-left:3px solid ${sc[w.severity]||'var(--slate)'}">
              <div style="font-size:10px;font-weight:700;color:${sc[w.severity]};text-transform:uppercase">${w.severity}</div>
              <div style="font-size:13px;font-weight:800;margin:2px 0">${w.date}</div>
              <div style="font-size:11px;color:var(--slate)">Need <b style="color:var(--err)">${w.private_vehicles_needed}</b> standby</div>
            </div>`;
          }).join('')+`</div>`;
      } else {
        sb.innerHTML=`<div class="al aok">No shortages predicted for your ministry over the next 7 days.</div>`;
      }
    }

    // Anomaly summary
    const as=d.anomaly_summary||{};
    const asum=$('am-anom-sum');
    if(asum)asum.innerHTML=`
      <div class="trow"><span>Total Detected</span><span style="font-weight:800">${as.total_detected||0}</span></div>
      <div class="trow"><span>Confirmed Fraud</span><span style="font-weight:800;color:var(--err)">${as.confirmed_fraud||0}</span></div>
      <div class="trow"><span>False Positives</span><span style="font-weight:800;color:var(--ok)">${as.false_positives||0}</span></div>
      <div class="trow"><span>Pending Review</span><span style="font-weight:800;color:var(--warn)">${as.pending_review||0}</span></div>
      <div class="trow"><span>Avg Discrepancy</span><span style="font-weight:800">${(as.avg_discrepancy_pct||0).toFixed(1)}%</span></div>`;

    // Model info
    const mi=$('am-model-info');
    if(mi)mi.innerHTML=`
      <div class="trow"><span>Version</span><span style="font-weight:800">${d.model_version||'—'}</span></div>
      <div class="trow"><span>Forecast Date</span><span style="font-weight:800">${_amForecastDate||'—'}</span></div>
      <div class="trow"><span>Forecast Status</span><span style="font-weight:800;color:${status==='accepted'?'var(--ok)':status==='rejected'?'var(--err)':'var(--warn)'}">${status}</span></div>`;

    // Recent anomalies table
    const rr=d.recent_anomalies||[];
    const tb=$('am-anom-tb');
    if(tb)tb.innerHTML=rr.length?rr.map(r=>`<tr>
      <td class="mono" style="font-size:9.5px;color:var(--blue2)">${r.trip_id||'—'}</td>
      <td style="font-weight:800;color:${(r.z_score||0)>5?'var(--err)':(r.z_score||0)>3?'var(--warn)':'var(--ok)'}">
        ${r.z_score!=null?r.z_score.toFixed(2):'—'}</td>
      <td>${badge(r.severity||'none')}</td>
      <td style="font-weight:700">${r.discrepancy_pct!=null?r.discrepancy_pct.toFixed(1)+'%':'—'}</td>
      <td style="font-size:10px;color:var(--slate)">${fmtDt(r.detected_at,true)}</td>
      <td>${r.confirmed?`<span class="bd ${r.label==='true_anomaly'?'brr':'bgg'}">${r.label==='true_anomaly'?'Fraud':'False Pos'}</span>`:'<span class="bd bww">Pending</span>'}</td>
    </tr>`).join(''):emr(6,'No anomalies flagged for your ministry');

    // Badge for sidebar
    pip('pamai',(d.anomaly_summary?.pending_review||0)+(d.forecast_summary?.shortage_days>0&&status==='pending'?1:0));

  }catch(e){
    const sb=$('am-shortage-body');
    if(sb)sb.innerHTML=`<div class="al aerr">${e.message}</div>`;
  }
}

async function amAcceptForecast(){
  const mid=_user?.ministry_id; if(!mid)return;
  try{
    await api('/ai/forecast/accept','POST',{
      forecast_reference_date:_amForecastDate||new Date().toISOString().slice(0,10),
      ministry_id:mid, accepted_by:_user?.user_id||mid,
    });
    toast('Forecast accepted — fleet manager notified','ok');
    loadAMai();
  }catch(e){toast(e.message,'err')}
}

async function amRejectForecast(){
  const mid=_user?.ministry_id; if(!mid)return;
  const reason=prompt('Reason for rejection (optional):');
  try{
    await api('/ai/forecast/reject','POST',{
      forecast_reference_date:_amForecastDate||new Date().toISOString().slice(0,10),
      ministry_id:mid, rejected_by:_user?.user_id||mid, reason:reason||null,
    });
    toast('Forecast rejected','ok');
    loadAMai();
  }catch(e){toast(e.message,'err')}
}
async function loadAIPage(){
  await Promise.all([loadAIHealth(), loadAIDemandChart(), loadAI()]);
}
async function loadDB(){try{const r=await api('/db/status');const el=$('db-stat');if(!el)return;el.innerHTML=`<div style="display:grid;grid-template-columns:1fr 1fr;gap:6px"><div style="font-size:11px;color:var(--slate)">Engine</div><div style="font-size:11px;font-weight:700">${r.engine_type}</div><div style="font-size:11px;color:var(--slate)">Database</div><div style="font-size:11px;font-weight:700;font-family:JetBrains Mono">${r.database_url}</div></div><div style="margin-top:9px;font-size:9px;font-weight:700;color:var(--slate);text-transform:uppercase;letter-spacing:.5px;margin-bottom:5px">Table Counts</div>${Object.entries(r.table_counts||{}).map(([k,v])=>`<div class="trow"><span style="font-size:11px;color:var(--slate);text-transform:capitalize">${k}</span><span style="font-weight:700">${v} rows</span></div>`).join('')}`;}catch(e){const el=$('db-stat');if(el)el.innerHTML=`<div class="al aerr">${e.message}</div>`}}
async function initDB(){try{const r=await api('/db/init','POST');$('db-init-res').innerHTML=`<div class="al aok">${r.message}</div>`;loadDB();}catch(e){$('db-init-res').innerHTML=`<div class="al aerr">${e.message}</div>`}}

// ── ADMIN MANAGER ─────────────────────────────────────────────
function _renderMyTripsTable(tbId, srId, trips){
  const active=trips.filter(t=>['allocated','ongoing','arriving'].includes(t.status));
  const el=$(srId);
  if(el) el.innerHTML=sr([
    ['Total',trips.length,'',''],
    ['Active',active.length,'','ok'],
    ['Completed',trips.filter(t=>t.status==='completed').length,'','ok'],
    ['Pending',trips.filter(t=>['pending','approved'].includes(t.status)).length,'','warn'],
  ]);
  $(tbId).innerHTML=trips.length?trips.map(t=>`<tr>
    <td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td>
    <td style="font-size:11.5px;max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${t.destination}</td>
    <td><span class="dpill">${t.destination_district||'—'}</span></td>
    <td style="font-size:10.5px">${fmtDt(t.trip_date)}</td>
    <td>${badge(t.status)}</td>
    <td style="font-size:11px">${t.assigned_vehicle_id||'—'}</td>
    <td style="white-space:nowrap">
      ${t.status==='allocated'
        ?`<button class="btn bp bxs" onclick="getToken('${t.trip_id}')">Get Token</button>`
        :t.status==='arriving'
        ?`<button class="btn bok bxs" onclick="confirmTrip('${t.trip_id}')">Confirm ✓</button>`
        :t.return_status==='waiting_return'
        ?`<button class="btn bpu bxs" onclick="startReturn('${t.trip_id}')">↩ Return</button>`
        :'—'}
    </td>
  </tr>`).join(''):emr(7,'No trips yet. Click "+ New Trip" to request transport.');
}

async function loadAMMyTrips(){
  try{
    const d=await api(`/api/trips/mine/${_user?.user_id}`);
    _renderMyTripsTable('am-mt-tb','am-mt-sr',d.trips||[]);
  }catch(e){toast(e.message,'err')}
}

async function loadFMMyTrips(){
  try{
    const d=await api(`/api/trips/mine/${_user?.user_id}`);
    _renderMyTripsTable('fm-mt-tb','fm-mt-sr',d.trips||[]);
  }catch(e){toast(e.message,'err')}
}

async function loadAMDash(){
  const mid=_user?.ministry_id||'M001';
  try{
    // Load director pending if this user is a director
    loadDirectorPending();
    const [mtrips,elev]=await Promise.all([api(`/api/trips/ministry/${mid}`),api(`/fleet/admin/${_user?.user_id}/elevation-status`)]);
    const trips=mtrips.trips||[];const pend=trips.filter(t=>t.status==='pending');
    pip('ppend',pend.length);
    $('am-sr').innerHTML=sr([['Pending Approval',pend.length,'Need decision','warn'],['Total Trips',trips.length,'',''],['Elevation Tokens',elev.tokens_remaining||0,`${elev.tokens_used||0} of ${elev.quota||3} used`,'ok'],['Days to Reset',elev.days_until_reset||0,'Token quota','']]);
    $('am-pend').innerHTML=pend.length?pend.map(t=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td>
      <td style="font-size:11px;font-weight:600">${t.user_name||t.user_id}</td>
      <td style="max-width:80px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination}</td>
      <td><span class="dpill">${t.destination_district||'—'}</span></td>
      <td style="font-size:10.5px">${fmtDt(t.trip_date)}</td>
      <td style="white-space:nowrap"><button class="btn bok bxs" data-dest="${(t.destination||'').replace(/"/g,'&quot;')}" data-uname="${(t.user_name||t.user_id).replace(/"/g,'&quot;')}" onclick="openApprove('${t.trip_id}',this.dataset.dest,this.dataset.uname)">✓</button> <button class="btn berr bxs" data-dest="${(t.destination||'').replace(/"/g,'&quot;')}" data-uname="${(t.user_name||t.user_id).replace(/"/g,'&quot;')}" onclick="openApprove('${t.trip_id}',this.dataset.dest,this.dataset.uname)">✗</button></td>
    </tr>`).join(''):emr(6,'No pending trips — all clear ✓');
    renderElevPanel(elev,$('am-elev-panel'));
  }catch(e){toast(e.message,'err')}
}
async function loadBudget(){
  const mid=_user?.ministry_id||'M001';
  try{
    const bgt=await api(`/api/budget/${mid}`);
    const spent=bgt.spent_lsl||0,budget=bgt.budget_lsl||0;
    const pct=budget>0?Math.min(100,Math.round(spent/budget*100)):0;
    const col=pct>=90?'var(--err)':pct>=70?'var(--warn)':'var(--ok)';
    $('bgt-sr').innerHTML=sr([['Budget',budget>0?`M ${budget.toLocaleString('en',{minimumFractionDigits:2})}`:'Not set',bgt.period||'—',''],['Total Spent',`M ${spent.toLocaleString('en',{minimumFractionDigits:2})}`,bgt.trip_count+' trips',''],['Remaining',budget>0?`M ${(bgt.remaining_lsl||0).toLocaleString('en',{minimumFractionDigits:2})}`:'—','','ok'],['Utilisation',budget>0?`${pct}%`:'—','of budget','']]);
    $('bgt-util').innerHTML=`<div class="bbar-wrap"><div class="bbar-lbl"><span style="font-size:11px;color:var(--slate)">${bgt.period||'All time'}</span><span style="font-weight:700;font-size:11px">${pct}% used</span></div><div class="bbar"><div class="bbarf" style="width:${pct}%;background:${col}"></div></div><div style="display:flex;justify-content:space-between;font-size:10px;color:var(--slate);margin-top:3px"><span>M 0</span><span style="font-weight:700;color:${col}">M ${spent.toFixed(2)}</span><span>M ${budget.toFixed(2)}</span></div></div>${(bgt.monthly||[]).length?`<div style="font-size:9px;font-weight:700;color:var(--slate);text-transform:uppercase;letter-spacing:.5px;margin:10px 0 6px">Monthly</div>${bgt.monthly.map(m=>{const mp=budget>0?Math.min(100,Math.round(m.total_lsl/budget*100)):50;return`<div style="margin-bottom:6px"><div class="bbar-lbl"><span style="font-size:10.5px">${m.month_year}</span><span style="font-weight:700;font-size:10.5px">M ${m.total_lsl.toFixed(2)} · ${m.trips} trips</span></div><div class="bbar" style="height:4px"><div class="bbarf" style="width:${mp}%;background:var(--blue3)"></div></div></div>`;}).join('')}`:'<div style="text-align:center;padding:14px;color:var(--slate);font-size:11.5px">No spending recorded yet</div>'}`;
    // Chart
    const monthly=bgt.monthly||[];
    if(monthly.length)mkBarChart('ch-spend',monthly.map(m=>m.month_year),monthly.map(m=>m.total_lsl));
    // Billing table
    const bl=await api('/billing/all');
    const recs=(bl.records||[]).filter(r=>r.ministry_id===mid);
    $('am-bl-tb').innerHTML=recs.length?recs.map(r=>`<tr>
      <td class="mono" style="font-size:9.5px;color:var(--blue2)">${r.billing_id}</td>
      <td class="mono" style="font-size:9.5px">${r.trip_id}</td>
      <td><span class="dpill">${r.district_route||'—'}</span></td>
      <td style="font-weight:700">${r.distance_km} km</td>
      <td style="font-weight:800;color:var(--ok)">M ${r.trip_cost_lsl.toFixed(2)}</td>
      <td>${r.category==='private_provider'?'<span class="bd bpu2">Provider</span>':'<span class="bd bgr">Govt</span>'}</td>
      <td style="font-size:10.5px;color:var(--slate)">${fmtDt(r.billed_at)}</td>
      <td>${reportBtn(r.trip_id,'completed')}</td>
    </tr>`).join(''):emr(8,'No billing records for this ministry');
  }catch(e){toast(e.message,'err')}
}
function openBudgetModal(){$('mbgt-mid').value=_user?.ministry_id||'M001';$('mbgt-amt').value='';$('mbgt-period').value='2025';$('mbgt-notes').value='';om('mbudget');}
async function submitBudget(){
  const amt=parseFloat($('mbgt-amt').value);if(!amt||amt<=0){toast('Enter a valid amount','err');return;}
  try{const r=await api(`/api/budget/${$('mbgt-mid').value}`,'POST',{budget_lsl:amt,period:$('mbgt-period').value||'2025',notes:$('mbgt-notes').value||null});cm('mbudget');toast(`Budget of M${amt.toLocaleString()} set`,'ok');loadBudget();}catch(e){toast(e.message,'err')}
}
async function loadAMRoutine(){
  const mid=_user?.ministry_id||'M001';
  try{
    const d=await api(`/api/routine-templates/${mid}`);
    const el=$('am-routine-list');if(!el)return;
    const tmpls=d.templates||[];
    el.innerHTML=tmpls.length?tmpls.map(t=>`<div class="rtcard">
      <div class="rtname">${t.name}</div>
      <div class="rtdesc">${t.description}</div>
      <div class="rtmeta">
        <span>📍 ${t.pickup_district} → ${t.destination_district}</span>
        <span>🚗 ${(t.vehicle_hint_override||'Auto vehicle').replace(/_/g,' ')}</span>
        <span>👥 Max ${t.max_passengers} pax</span>
        <span class="mono">${t.template_id}</span>
      </div>
      <div style="margin-top:10px;font-size:10.5px;color:var(--slate)">
        <b>Destination:</b> ${t.destination_hint} ·
        <b>Allowed:</b> ${t.allowed_user_ids.length?t.allowed_user_ids.map(id=>(_routineUserMap[id]||id)).join(', '):'All ministry employees'}
      </div>
      <div style="margin-top:9px;display:flex;gap:6px">
        <button class="btn bg bxs" onclick="deactivateTemplate('${t.template_id}')">Deactivate</button>
        <span style="font-size:10px;color:var(--slate);align-self:center">${t.is_active?'<span style="color:var(--ok)">● Active</span>':'<span style="color:var(--err)">● Inactive</span>'}</span>
      </div>
    </div>`).join(''):`<div style="text-align:center;padding:28px;color:var(--slate);font-size:12.5px">No routine trip templates yet.<br>Click "★ Create Template" to set up pre-approved recurring trips for your ministry.</div>`;
  }catch(e){toast(e.message,'err')}
}
async function deactivateTemplate(tid){
  try{await api(`/fleet/routine-templates/${tid}?admin_id=${_user?.user_id}`,'DELETE');toast('Template deactivated','ok');loadAMRoutine();}catch(e){toast(e.message,'err')}
}
let _routineUserMap = {}; // user_id → name, populated when modal opens
async function openCreateRoutineModal(){
  // Load ministry employees for the allowed-users multi-select
  const mid = _user?.ministry_id;
  const sel = $('cr-users-sel');
  if(sel && mid){
    try{
      const d = await api(`/api/users/by-role?ministry_id=${encodeURIComponent(mid)}`);
      const users = (d.users||[]).filter(u=>['employee','hr_employee','admin_manager'].includes(u.role));
      _routineUserMap = {};
      users.forEach(u=>{ _routineUserMap[u.user_id]=u.name; });
      sel.innerHTML = users.map(u=>
        `<option value="${u.user_id}">${u.name} <span style="opacity:.6">(${u.role.replace('_',' ')})</span></option>`
      ).join('');
    }catch(e){ sel.innerHTML='<option disabled>Could not load users</option>'; }
  }
  // Also fill district selects if not yet populated
  ['cr-pd','cr-dd'].forEach(id=>{
    const el=$(id); if(el&&!el.options.length) populateDistricts(el);
  });
  om('mcreateroutine');
  // initialise map after the modal is visible
  setTimeout(_crInitMap, 80);
}
async function submitCreateRoutine(){
  const sel=$('cr-users-sel');
  const selectedIds = sel ? Array.from(sel.selectedOptions).map(o=>o.value) : [];
  const payload={
    ministry_id:_user?.ministry_id||'M001',admin_id:_user?.user_id||'A001',
    name:$('cr-name').value,description:$('cr-desc').value,
    pickup_district:$('cr-pd').value,destination_district:$('cr-dd').value,
    destination_hint:$('cr-dhint').value||$('cr-ds').value||'',
    purpose_template:$('cr-purpose').value,
    default_passengers:parseInt($('cr-pax').value)||1,
    max_passengers:parseInt($('cr-maxpax').value)||4,
    vehicle_hint_override:$('cr-vhint').value||null,
    allowed_user_ids:selectedIds,
  };
  if(!payload.name||!payload.destination_district){toast('Name and destination district are required','err');return;}
  try{const r=await api('/fleet/routine-templates','POST',payload);cm('mcreateroutine');toast(`Template '${r.name}' created`,'ok');loadAMRoutine();}catch(e){toast(e.message,'err')}
}
async function loadAMTrips(){
  const mid=_user?.ministry_id||'M001';
  try{
    const d=await api(`/api/trips/ministry/${mid}`);
    $('am-tr-tb').innerHTML=(d.trips||[]).length?(d.trips||[]).map(t=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td>
      <td style="font-size:11px;font-weight:600">${t.user_name||t.user_id}</td>
      <td style="max-width:80px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination}</td>
      <td><span class="dpill">${t.destination_district||'—'}</span></td>
      <td style="font-size:10.5px">${fmtDt(t.trip_date)}</td>
      <td>${badge(t.status)}</td>
      <td>${t.routine_trip_id?`<span class="bd bstar">★ Routine</span>`:'—'}</td>
      <td>${reportBtn(t.trip_id,t.status)}</td>
      <td>${t.status==='pending'?`<button class="btn bok bxs" data-dest="${(t.destination||'').replace(/"/g,'&quot;')}" data-uname="${(t.user_name||t.user_id).replace(/"/g,'&quot;')}" onclick="openApprove('${t.trip_id}',this.dataset.dest,this.dataset.uname)">Approve</button>`:'—'}</td>
    </tr>`).join(''):emr(9,'No trips yet');
  }catch(e){toast(e.message,'err')}
}
async function loadAMReports(){
  const mid=_user?.ministry_id||'M001';
  try{
    const d=await api(`/api/trips/ministry/${mid}`);
    const completed=(d.trips||[]).filter(t=>['completed','arriving'].includes(t.status));
    $('am-rpt-tb').innerHTML=completed.length?completed.map(t=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td>
      <td style="max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination}</td>
      <td><span class="dpill">${t.destination_district||'—'}</span></td>
      <td>${badge(t.status)}</td>
      <td style="font-size:10.5px;color:var(--slate)">${fmtDt(t.completed_at)}</td>
      <td>${reportBtn(t.trip_id,t.status)}</td>
    </tr>`).join(''):emr(6,'No completed trips yet');
  }catch(e){toast(e.message,'err')}
}
async function amGenerateReport(){
  const tid=$('am-rpt-tid').value.trim();if(!tid){toast('Enter Trip ID','err');return;}
  const el=$('am-rpt-res');el.innerHTML=`<div class="al ai">Generating…</div>`;
  const role=_user?.role||'admin_manager';
  try{const r=await api(`/reports/generate/${tid}?role=${role}`,'POST');el.innerHTML=`<div class="al aok">Ready <a class="dlbtn" href="${API}/reports/download/${tid}?role=${role}" target="_blank">⬇ Download PDF</a></div>`;loadAMReports();}catch(e){el.innerHTML=`<div class="al aerr">${e.message}</div>`}
}
async function loadElev(){try{const e=await api(`/fleet/admin/${_user?.user_id}/elevation-status`);renderElevPanel(e,$('el-panel'));}catch(e){toast(e.message,'err')}}
function renderElevPanel(e,el){
  if(!el)return;
  const pct=Math.round((e.tokens_used||0)/(e.quota||3)*100);
  const col=pct>=100?'var(--err)':pct>=66?'var(--warn)':'var(--ok)';
  el.innerHTML=`<div style="display:flex;justify-content:space-between;margin-bottom:6px"><span style="font-size:12px;color:var(--slate)">Tokens used</span><span style="font-weight:800;font-size:13.5px">${e.tokens_used||0} / ${e.quota||3}</span></div><div class="bar" style="height:8px"><div class="barf" style="width:${pct}%;background:${col}"></div></div><div style="font-size:10.5px;color:var(--slate);margin-top:5px">${e.tokens_remaining||0} remaining · Reset in ${e.days_until_reset||0} days</div>`;
}
async function reqElevation(){
  const tid=$('el-tid').value.trim();if(!tid){toast('Enter Trip ID','err');return;}
  try{const r=await api(`/fleet/trips/${tid}/elevate`,'POST',{admin_id:_user?.user_id||'A001',elevation_requested:true});$('el-res').innerHTML=`<div class="al ${r.elevation_applied?'aok':'aw'}"><b>${r.elevation_applied?'Elevation applied':'Quota exhausted'}</b> — Priority: <b>${r.priority_score?.toFixed(2)||'—'}</b> · Tokens left: ${r.tokens_remaining}</div>`;loadElev();}catch(e){$('el-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
}

// ── TRIP APPROVAL (Admin Manager + Fleet Manager) ───────────────
function openApprove(tripId, dest, userId){
  const ma=$('ma-tid'); if(!ma){toast('Approval modal not found','err');return;}
  ma.value=tripId;
  const info=$('ma-info');
  if(info) info.innerHTML=`<span class="mono" style="color:var(--blue2)">${tripId}</span><span style="color:var(--slate);margin:0 6px">·</span>${dest||'—'}<span style="color:var(--slate);font-size:11px;margin-left:6px">by ${userId||'—'}</span>`;
  const rw=$('ma-reason-wrap'); if(rw) rw.style.display='none';
  const ri=$('ma-reason'); if(ri) ri.value='';
  om('mapprove');
}

async function submitApprove(approve){
  const tid=$('ma-tid')?.value; if(!tid){toast('No trip selected','err');return;}
  const reason=$('ma-reason')?.value.trim()||null;
  if(!approve){
    const rw=$('ma-reason-wrap');
    if(rw && rw.style.display==='none'){
      // First click on Reject — reveal the reason field and wait for a second click
      rw.style.display='';
      $('ma-reason')?.focus();
      return;
    }
  }
  const rejectBtn=document.querySelector('#mapprove .btn.berr');
  const approveBtn=document.querySelector('#mapprove .btn.bok');
  if(rejectBtn) rejectBtn.disabled=true;
  if(approveBtn) approveBtn.disabled=true;
  try{
    await api(`/fleet/trips/${tid}/approve?admin_id=${_user?.user_id||'A001'}`, 'PATCH',
      {approve, rejection_reason: approve ? null : reason});
    cm('mapprove');
    toast(approve ? `Trip ${tid} approved ✓` : `Trip ${tid} rejected`, approve?'ok':'warn');
    // Refresh whichever dashboard is loaded
    if(typeof loadAMDash==='function' && document.getElementById('am-pend')) loadAMDash();
    if(typeof loadAllTrips==='function') loadAllTrips();
  }catch(e){toast(e.message,'err');}
  finally{
    if(rejectBtn) rejectBtn.disabled=false;
    if(approveBtn) approveBtn.disabled=false;
  }
}

// ── DIRECTOR PENDING SIGNATURES ─────────────────────────────────
async function loadDirectorPending(){
  const sec=$('dir-pending-section');
  if(!sec) return;
  try{
    const d=await api('/api/director/pending-signatures');
    const items=(d.pending||[]).filter(i=>i.director_id===_user?.user_id);
    if(!items.length){ sec.style.display='none'; return; }
    sec.style.display='';
    const tb=$('dir-pend-tb');
    if(tb) tb.innerHTML=items.map(i=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${i.trip_id}</td>
      <td style="font-size:11.5px;max-width:80px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${i.destination||'—'}</td>
      <td><span class="dpill">${i.destination_district||'—'}</span></td>
      <td style="font-size:11px">${i.admin_id||'—'}</td>
      <td style="font-weight:700">${i.priority_score!=null?i.priority_score.toFixed(2):'—'}</td>
      <td><button class="btn bok bxs" onclick="directorSign('${i.trip_id}','${i.admin_id}')">✍ Sign</button></td>
    </tr>`).join('');
  }catch(e){ sec.style.display='none'; }
}

async function directorSign(tripId, adminId){
  try{
    await api(`/fleet/trips/${tripId}/director-approve`,'POST',{director_id:_user?.user_id,admin_id:adminId});
    toast(`Signature applied for ${tripId} ✓`,'ok');
    loadDirectorPending();
  }catch(e){toast(e.message,'err');}
}

// ── ROUTINE TEMPLATE MAP ─────────────────────────────────────────
let _crMap=null, _crPuMarker=null, _crDsMarker=null, _crLine=null, _crTapMode='pickup';
let _crGeocodeTimer=null;

function _crPinIcon(color,letter){
  return L.divIcon({className:'',html:`<div style="width:26px;height:26px;border-radius:50% 50% 50% 0;background:${color};transform:rotate(-45deg);border:2.5px solid #fff;box-shadow:0 2px 5px rgba(0,0,0,.3);display:flex;align-items:center;justify-content:center"><span style="transform:rotate(45deg);color:#fff;font-weight:800;font-size:11px">${letter}</span></div>`,iconSize:[26,26],iconAnchor:[13,26]});
}

function _crUpdateLegend(){
  const el=document.getElementById('cr-next-tap'); if(!el) return;
  if(_crTapMode==='pickup'){el.style.color='var(--ok)';el.textContent='📍 Pickup pin';}
  else if(_crTapMode==='destination'){el.style.color='var(--err)';el.textContent='🔴 Destination pin';}
  else{el.style.color='var(--slate)';el.textContent='Both pins set';}
}

function _crDrawLine(){
  if(_crLine){ try{_crMap.removeLayer(_crLine);}catch(e){} _crLine=null; }
  if(_crPuMarker && _crDsMarker){
    const pu=_crPuMarker.getLatLng(), ds=_crDsMarker.getLatLng();
    _crLine=L.polyline([[pu.lat,pu.lng],[ds.lat,ds.lng]],{color:'#1A56FF',weight:3,opacity:.6,dashArray:'8,6'}).addTo(_crMap);
    _crMap.fitBounds(L.latLngBounds([[pu.lat,pu.lng],[ds.lat,ds.lng]]).pad(.3));
  }
}

function _crInitMap(){
  if(_crMap){ setTimeout(()=>_crMap.invalidateSize(),80); return; }
  const el=document.getElementById('cr-map'); if(!el) return;
  _crMap=L.map('cr-map',{center:[-29.3167,27.4833],zoom:8});
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© OSM'}).addTo(_crMap);
  setTimeout(()=>_crMap.invalidateSize(),80);
  _crMap.on('click',function(e){
    const {lat,lng}=e.latlng;
    if(_crTapMode==='pickup'){
      if(_crPuMarker) _crMap.removeLayer(_crPuMarker);
      _crPuMarker=L.marker([lat,lng],{icon:_crPinIcon('#10B981','P')}).addTo(_crMap).bindPopup('Pickup');
      $('cr-pu-lat').value=lat; $('cr-pu-lon').value=lng;
      // Reverse geocode
      fetch(`https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lng}&format=json`)
        .then(r=>r.json()).then(d=>{ if($('cr-pu'))$('cr-pu').value=d.display_name||`${lat.toFixed(4)}, ${lng.toFixed(4)}`; }).catch(()=>{});
      _crTapMode='destination';
    } else {
      if(_crDsMarker) _crMap.removeLayer(_crDsMarker);
      _crDsMarker=L.marker([lat,lng],{icon:_crPinIcon('#EF4444','D')}).addTo(_crMap).bindPopup('Destination');
      $('cr-ds-lat').value=lat; $('cr-ds-lon').value=lng;
      fetch(`https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lng}&format=json`)
        .then(r=>r.json()).then(d=>{ if($('cr-ds'))$('cr-ds').value=d.display_name||`${lat.toFixed(4)}, ${lng.toFixed(4)}`; }).catch(()=>{});
      _crTapMode='done';
    }
    _crUpdateLegend(); _crDrawLine();
  });
  _crUpdateLegend();
}

function resetRoutinePins(){
  if(_crPuMarker){ _crMap.removeLayer(_crPuMarker); _crPuMarker=null; }
  if(_crDsMarker){ _crMap.removeLayer(_crDsMarker); _crDsMarker=null; }
  if(_crLine){ _crMap.removeLayer(_crLine); _crLine=null; }
  ['cr-pu','cr-ds','cr-pu-lat','cr-pu-lon','cr-ds-lat','cr-ds-lon'].forEach(id=>{ const el=$(id); if(el) el.value=''; });
  _crTapMode='pickup'; _crUpdateLegend();
}

async function crGeocode(which){
  const inp=$(which==='pickup'?'cr-pu':'cr-ds');
  const q=inp?.value?.trim(); if(!q) return;
  try{
    const r=await fetch(`https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(q)}&format=json&limit=1&countrycodes=ls`);
    const d=await r.json();
    if(!d.length) return toast('Location not found — try a more specific address','warn');
    const {lat,lon}=d[0];
    if(which==='pickup'){
      if(_crPuMarker) _crMap.removeLayer(_crPuMarker);
      _crPuMarker=L.marker([+lat,+lon],{icon:_crPinIcon('#10B981','P')}).addTo(_crMap).bindPopup('Pickup');
      $('cr-pu-lat').value=lat; $('cr-pu-lon').value=lon;
      if(_crTapMode==='pickup') _crTapMode='destination';
    } else {
      if(_crDsMarker) _crMap.removeLayer(_crDsMarker);
      _crDsMarker=L.marker([+lat,+lon],{icon:_crPinIcon('#EF4444','D')}).addTo(_crMap).bindPopup('Destination');
      $('cr-ds-lat').value=lat; $('cr-ds-lon').value=lon;
      _crTapMode='done';
    }
    _crUpdateLegend(); _crDrawLine();
    _crMap.setView([+lat,+lon],12);
  }catch(e){ toast('Geocode error: '+e.message,'err'); }
}

function crGeocodeDelay(which){
  clearTimeout(_crGeocodeTimer);
  _crGeocodeTimer=setTimeout(()=>crGeocode(which),900);
}
