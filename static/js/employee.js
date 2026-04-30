// ── EMPLOYEE ──────────────────────────────────────────────────

async function loadEmpDash() {
  const uid = _user?.user_id;
  if(!uid) return;
  try {
    const response = await api(`/api/trips/mine/${uid}`);
    const trips = response.trips || [];
    const total     = trips.length;
    const active    = trips.filter(t => ['pending','approved','allocated','ongoing','arriving'].includes(t.status)).length;
    const completed = trips.filter(t => t.status === 'completed').length;
    const pending   = trips.filter(t => t.status === 'pending').length;

    const srEl = document.getElementById('ep-sr');
    if(srEl) srEl.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:20px;">
        <div style="background:white;border-radius:12px;padding:16px;text-align:center;box-shadow:0 1px 2px rgba(0,0,0,.05);border:1px solid #E8EDF4;">
          <div style="font-size:28px;font-weight:700;color:#1A56FF;">${total}</div>
          <div style="font-size:12px;color:#64748B;margin-top:4px;">Total Trips</div>
        </div>
        <div style="background:white;border-radius:12px;padding:16px;text-align:center;box-shadow:0 1px 2px rgba(0,0,0,.05);border:1px solid #E8EDF4;">
          <div style="font-size:28px;font-weight:700;color:#F59E0B;">${active}</div>
          <div style="font-size:12px;color:#64748B;margin-top:4px;">Active</div>
        </div>
        <div style="background:white;border-radius:12px;padding:16px;text-align:center;box-shadow:0 1px 2px rgba(0,0,0,.05);border:1px solid #E8EDF4;">
          <div style="font-size:28px;font-weight:700;color:#10B981;">${completed}</div>
          <div style="font-size:12px;color:#64748B;margin-top:4px;">Completed</div>
        </div>
        <div style="background:white;border-radius:12px;padding:16px;text-align:center;box-shadow:0 1px 2px rgba(0,0,0,.05);border:1px solid #E8EDF4;">
          <div style="font-size:28px;font-weight:700;color:#EF4444;">${pending}</div>
          <div style="font-size:12px;color:#64748B;margin-top:4px;">Pending</div>
        </div>
      </div>`;

    const tbEl = document.getElementById('ep-tb');
    if(tbEl) {
      // Prominent allocation card above the table if a trip is currently allocated
      const allocatedTrip = trips.find(t => t.status === 'allocated');
      const allocBanner = allocatedTrip ? _buildAllocatedTripBanner(allocatedTrip) : '';

      const recentTrips = trips.slice(0, 5);
      tbEl.innerHTML = allocBanner + (recentTrips.length ? recentTrips.map(t => `
        <tr>
          <td style="padding:8px 6px;font-family:monospace;font-size:10px;color:#1A56FF">${t.trip_id||'—'}</td>
          <td style="padding:8px 6px;max-width:100px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination||'—'}</td>
          <td style="padding:8px 6px"><span style="background:#F1F5F9;padding:2px 8px;border-radius:99px;font-size:9.5px">${t.destination_district||'—'}</span></td>
          <td style="padding:8px 6px;font-size:10.5px">${fmtDt(t.trip_date)}</td>
          <td style="padding:8px 6px">${badge(t.status)}</td>
          <td style="padding:8px 6px;white-space:nowrap">
            ${t.status==='allocated' ? `<button style="background:#1A56FF;color:#fff;border:none;padding:4px 10px;border-radius:6px;font-size:10px;cursor:pointer" onclick="getToken('${t.trip_id}')">Get Token</button>` :
              t.status==='arriving' ? `<button style="background:#10B981;color:#fff;border:none;padding:4px 10px;border-radius:6px;font-size:10px;cursor:pointer" onclick="confirmTrip('${t.trip_id}')">Confirm</button>` :
              t.return_status==='waiting_return' ? `<button style="background:#7C3AED;color:#fff;border:none;padding:4px 10px;border-radius:6px;font-size:10px;cursor:pointer" onclick="startReturn('${t.trip_id}')">Return</button>` :
              t.status==='pending' ? `<span style="background:#FEF3C7;color:#D97706;padding:4px 8px;border-radius:6px;font-size:10px">Awaiting approval</span>` :
              t.status==='completed' ? `<span style="background:#D1FAE5;color:#059669;padding:4px 8px;border-radius:6px;font-size:10px">Completed</span>` : '—'}
          </td>
        </tr>`).join('') : `<tr><td colspan="6"><div style="margin:20px;text-align:center;color:#64748B">No trips yet. Click + New Trip Request to get started.</div></td></tr>`);
    }
  } catch(e) {
    console.error('loadEmpDash error:', e);
    toast(e.message, 'err');
  }
}

// Prominent allocation info banner — shown at the top of the recent trips table
// when status === 'allocated'. Tells the employee their car (plate + type) and driver.
function _buildAllocatedTripBanner(t) {
  // vehicle_registration and vehicle_type come from the enriched /api/trips/mine endpoint.
  // Fall back to assigned_vehicle_id (raw ID) if registration not yet surfaced.
  const reg  = t.vehicle_registration || t.assigned_vehicle_id || '—';
  const vtyp = t.vehicle_type ? t.vehicle_type.charAt(0).toUpperCase() + t.vehicle_type.slice(1) : '';
  const drv  = t.assigned_driver_name || t.assigned_driver_id || '—';

  return `
    <tr>
      <td colspan="6" style="padding:0 0 12px 0">
        <div style="background:linear-gradient(135deg,#EFF6FF 0%,#DBEAFE 100%);border:1.5px solid #93C5FD;border-radius:12px;padding:16px 18px;">
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:12px">
            <span style="font-size:20px">🚗</span>
            <span style="font-weight:800;font-size:13px;color:#1E40AF">Your vehicle has been assigned — Trip ${t.trip_id}</span>
            ${badge('allocated')}
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px">
            <div style="background:white;border-radius:9px;padding:12px 14px;border:1px solid #BFDBFE">
              <div style="font-size:9px;font-weight:700;color:#64748B;text-transform:uppercase;letter-spacing:.6px;margin-bottom:5px">🔑 Number Plate &amp; Type</div>
              <div style="font-size:18px;font-weight:800;color:#1E3A8A;font-family:monospace;letter-spacing:2px">${reg}</div>
              ${vtyp ? `<div style="font-size:11px;color:#475569;margin-top:3px">${vtyp}</div>` : ''}
            </div>
            <div style="background:white;border-radius:9px;padding:12px 14px;border:1px solid #BFDBFE">
              <div style="font-size:9px;font-weight:700;color:#64748B;text-transform:uppercase;letter-spacing:.6px;margin-bottom:5px">👤 Driver</div>
              <div style="font-size:15px;font-weight:700;color:#1E3A8A">${drv}</div>
              <div style="font-size:11px;color:#475569;margin-top:3px">Your assigned driver</div>
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
            <button style="background:#1A56FF;color:#fff;border:none;padding:8px 16px;border-radius:8px;font-size:12px;font-weight:700;cursor:pointer" onclick="getToken('${t.trip_id}')">
              🔐 Get Authentication Token
            </button>
            <span style="font-size:10.5px;color:#475569">Show this token to your driver to start the trip</span>
          </div>
        </div>
      </td>
    </tr>`;
}

async function loadEmpRoutine(){
  const uid=_user?.user_id,mid=_user?.ministry_id||'M001';
  try{
    const d=await api(`/api/routine-templates/${mid}`);
    const tmpls=(d.templates||[]).filter(t=>!t.allowed_user_ids.length||t.allowed_user_ids.includes(uid));
    const el=$('routine-list');if(!el)return;
    el.innerHTML=tmpls.length?tmpls.map(t=>`<div class="rtcard">
      <div class="rtname">${t.name}</div>
      <div class="rtdesc">${t.description}</div>
      <div class="rtmeta">
        <span>📍 ${t.pickup_district} → ${t.destination_district}</span>
        <span>🎯 ${t.destination_hint}</span>
        <span>🚗 ${(t.vehicle_hint_override||'Auto').replace(/_/g,' ')}</span>
        <span>👥 Up to ${t.max_passengers} pax</span>
      </div>
      <div style="font-size:10.5px;color:var(--slate);margin-top:7px">${t.purpose_template}</div>
      <button class="btn bpu" style="margin-top:10px" onclick="openRoutineSubmit('${t.template_id}','${t.name}','${t.destination_hint}','${t.max_passengers}')">★ Submit This Trip →</button>
    </div>`).join(''):`<div style="text-align:center;padding:28px;color:var(--slate);font-size:12.5px">No routine trip templates available for you.<br>Contact your Admin Manager to create pre-approved templates.</div>`;
  }catch(e){toast(e.message,'err')}
}

function openRoutineSubmit(tid,name,dest,maxPax){
  $('mrs-tid').value=tid;
  $('mrs-px').value='1';$('mrs-px').max=maxPax;
  $('mrs-notes').value='';
  $('mrs-info').innerHTML=`<b>★ ${name}</b><br><span style="font-size:11.5px">Destination: ${dest}</span>`;
  const tmr=new Date(Date.now()+86400000);
  $('mrs-dt').value=`${tmr.getFullYear()}-${pad(tmr.getMonth()+1)}-${pad(tmr.getDate())}T09:00`;
  om('mroutinesubmit');
}

async function submitRoutineTrip(){
  const tid=$('mrs-tid').value;const dtv=$('mrs-dt').value;
  const p={template_id:tid,user_id:_user?.user_id,trip_date:dtv?new Date(dtv).toISOString():futureDt(),passengers:parseInt($('mrs-px').value)||1,notes:$('mrs-notes').value||null};
  const btn=$('mrs-submit-btn');
  if(btn){btn.disabled=true;btn.innerHTML='<span class="spin"></span> Submitting…';}
  try{
    const r=await api('/fleet/trips/routine','POST',p);
    cm('mroutinesubmit');
    toast(`★ Routine trip ${r.trip_id} submitted & auto-approved → ${r.allocation?.status||r.status}`,'ok');
    loadEmpRoutine();loadMyTrips();loadEmpDash();
  }catch(e){toast(e.message,'err')}
  finally{if(btn){btn.disabled=false;btn.innerHTML='★ Submit Pre-Approved Trip →';}}
}

async function loadMyTrips(){
  try{
    const uid = _user?.user_id;
    let trips = [];
    try {
      const response = await api(`/api/trips/mine/${uid}`);
      trips = response.trips || [];
    } catch(e1) {
      try {
        const response2 = await api(`/api/trips/employee/${uid}`);
        trips = response2.trips || [];
      } catch(e2) {}
    }
    
    const tb = document.getElementById('mt-tb2');
    if(!tb) return;
    
    if(trips.length === 0) {
      tb.innerHTML = '<tr><td colspan="8" style="text-align:center;padding:20px">No trips yet.</td></td>';
    } else {
      tb.innerHTML = trips.map(t => `
        <tr>
          <td class="mono" style="font-size:10px;color:var(--blue2);padding:8px 6px">${t.trip_id}</td>
          <td style="max-width:80px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px;padding:8px 6px">${t.destination}</td>
          <td style="padding:8px 6px"><span class="dpill">${t.destination_district||'—'}</span></td>
          <td style="font-size:10.5px;padding:8px 6px">${fmtDt(t.trip_date)}</td>
          <td style="padding:8px 6px">${badge(t.status)}</td>
          <td style="padding:8px 6px">${t.routine_trip_id ? `<span class="bd bstar">★</span>` : t.is_return_trip ? `<span class="bd bpu" style="font-size:9px">↩ Return</span>` : '—'}</td>
          <td style="padding:8px 6px">
            ${t.status==='allocated'||t.status==='ongoing'||t.status==='arriving' ? `
              <div style="font-size:11.5px;font-weight:700;font-family:monospace;color:#1E3A8A">${t.vehicle_registration||t.assigned_vehicle_id||'—'}</div>
              ${t.vehicle_type ? `<div style="font-size:9.5px;color:var(--slate)">${t.vehicle_type}</div>` : ''}
              ${t.assigned_driver_name ? `<div style="font-size:10px;color:var(--slate);margin-top:2px">👤 ${t.assigned_driver_name}</div>` : ''}
            ` : `<span style="color:var(--slate);font-size:11px">${t.assigned_vehicle_id||'—'}</span>`}
          </td>
          <td style="white-space:nowrap;padding:8px 6px">
            ${t.status==='allocated' ? `<button class="btn bp bxs" onclick="getToken('${t.trip_id}')">Get Token</button>` :
              t.status==='arriving' ? `<button class="btn bok bxs" onclick="confirmTrip('${t.trip_id}')">Confirm</button>` :
              t.return_status==='waiting_return' ? `<button class="btn bpu bxs" onclick="startReturn('${t.trip_id}')">↩ Return</button>` :
              t.return_status==='returning' ? `<span class="bd bstar">Returning…</span>` :
              t.rejection_reason ? `<span style="font-size:9.5px;color:var(--err)">${t.rejection_reason.substring(0,25)}</span>` : '—'}
          </td>
        </tr>`).join('');
    }
  } catch(e){
    console.error('loadMyTrips error:', e);
    toast(e.message, 'err');
  }
}

async function getToken(tid){
  try{
    // Check if this is a standby trip — use confirmation code instead
    const trips=await api(`/api/trips/mine/${_user?.user_id}`);
    const trip=(trips.trips||[]).find(t=>t.trip_id===tid);
    const isStandby=trip?.assigned_vehicle_id?.startsWith('STANDBY-');

    if(isStandby){
      // For standby trips, show the confirmation code from trip data
      const code=trip?.token_id||'—';
      $('mtok-body').innerHTML=`<div style="margin-bottom:11px">${badge('allocated')}</div>
        <div style="background:var(--pearl);border:2px dashed #CBD5E1;border-radius:9px;padding:16px;text-align:center">
          <div style="font-size:9px;font-weight:700;color:var(--slate);margin-bottom:8px;text-transform:uppercase;letter-spacing:.5px">Standby Provider Code</div>
          <div style="font-family:JetBrains Mono;font-size:26px;font-weight:700;color:var(--blue);letter-spacing:5px;padding:12px;background:var(--ice);border-radius:7px;border:1px solid var(--sky)">${code}</div>
          <div style="font-size:10px;color:var(--slate);margin-top:8px">Share this 6-digit code with your standby provider driver.<br>They will use it to start the trip.</div>
        </div>`;
      om('mtoken');
      return;
    }

    const r=await api(`/fleet/trips/${tid}/token`,'POST',{trip_id:tid,mode:'text'});
    const tv=r.token_value||'—';
    $('mtok-body').innerHTML=`
      <div style="margin-bottom:11px">${badge('allocated')}</div>
      <div style="background:var(--pearl);border:2px dashed #CBD5E1;border-radius:9px;padding:16px;text-align:center">
        <div style="font-size:9px;font-weight:700;color:var(--slate);margin-bottom:8px;text-transform:uppercase;letter-spacing:.5px">Authentication Token</div>
        <div id="tok-display" style="font-family:JetBrains Mono;font-size:22px;font-weight:700;color:var(--blue);letter-spacing:3px;padding:12px;background:var(--ice);border-radius:7px;border:1px solid var(--sky);cursor:pointer" onclick="navigator.clipboard.writeText('${tv}');toast('Token copied!','ok')">${tv}</div>
        <div style="font-size:10px;color:var(--slate);margin-top:8px">
          Tap token to copy · Share exact text with driver<br>
          Expires: ${r.expires_at?new Date(r.expires_at).toLocaleString():'—'}
        </div>
        <button class="btn bg bsm" style="margin-top:10px" onclick="navigator.clipboard.writeText('${tv}');toast('Token copied!','ok')">📋 Copy Token</button>
      </div>`;
    om('mtoken');
  }catch(e){toast(e.message,'err')}
}

async function confirmTrip(tid){
  try{
    const r=await api(`/fleet/trips/${tid}/confirm?user_id=${_user?.user_id}`,'POST');
    if(r.return_status==='waiting_return'){
      toast(`Arrived at destination ✓ — vehicle held for return journey`,'ok');
    } else {
      toast(`Trip ${tid} completed ✓`,'ok');
    }
    loadMyTrips();loadEmpDash();
  }catch(e){toast(e.message,'err')}
}

async function startReturn(tid){
  try{
    await api(`/fleet/trips/${tid}/return?user_id=${_user?.user_id}`,'POST');
    toast(`Return journey started ↩`,'ok');
    loadMyTrips();loadEmpDash();
  }catch(e){toast(e.message,'err')}
}

// ===========================================================================
// TRIP CREATION MAP FUNCTIONS (for the modal)
// ===========================================================================

function onDestChange2(){
  const pd=$('nt2-pd')?.value,dd=$('nt2-dd')?.value;
  if(!dd)return;
  const info=_districts.find(d=>d.name===dd);
  if(!info)return;
  const hc={'sedan_ok':'var(--ok)','suv_preferred':'var(--warn)','4x4_required':'var(--err)','specialist_required':'var(--pu)'};
  const hint=info.tds_estimate<=0.3?'sedan_ok':info.tds_estimate<=0.55?'suv_preferred':info.tds_estimate<=0.8?'4x4_required':'specialist_required';
  const ti=$('nt2-terrain-info');
  if(ti)ti.innerHTML=`<div class="al ai">📍 <b>${info.display}</b> — TDS: <b style="color:${tCol(info.tds_estimate)}">${info.tds_estimate.toFixed(3)}</b> · <b style="color:${hc[hint]}">${hint.replace(/_/g,' ')}</b> · ~${info.distance_from_maseru_km||'?'} km from Maseru</div>`;
  const panel=$('nt2-terrain-panel');
  if(panel){
    const hcc={'sedan_ok':'#10B981','suv_preferred':'#F59E0B','4x4_required':'#EF4444','specialist_required':'#7C3AED'};
    panel.innerHTML=`<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px">
      <div style="text-align:center;padding:10px;background:var(--pearl);border-radius:7px;border:1px solid #E8EDF4">
        <div class="sclbl">TDS Score</div><div style="font-size:22px;font-weight:800;color:${tCol(info.tds_estimate)}">${info.tds_estimate.toFixed(3)}</div>
      </div>
      <div style="text-align:center;padding:10px;background:var(--pearl);border-radius:7px;border:1px solid #E8EDF4">
        <div class="sclbl">Vehicle</div><div style="font-size:11px;font-weight:800;color:${hcc[hint]||'var(--blue)'};margin-top:4px">${hint.replace(/_/g,' ').toUpperCase()}</div>
      </div>
    </div>
    <div class="trow"><span style="color:var(--slate);font-size:11.5px">District</span><span style="font-weight:700">${info.display}</span></div>
    <div class="trow"><span style="color:var(--slate);font-size:11.5px">From Maseru</span><span style="font-weight:700">~${info.distance_from_maseru_km||'?'} km</span></div>
    <div class="trow"><span style="color:var(--slate);font-size:11.5px">Area</span><span style="font-weight:700">${info.area_km2||'?'} km²</span></div>
    <div class="trow"><span style="color:var(--slate);font-size:11.5px">Terrain</span><span style="font-weight:700;font-size:11px">${info.description}</span></div>`;
  }
}

async function submitTripPage(){
  const ddv=$('nt2-dd')?.value,pdv=$('nt2-pd')?.value;
  const dtv=$('nt2-dt')?.value;
  const p={user_id:_user?.user_id,
    pickup_location:$('nt2-pu')?.value||pdv+' (district)',
    pickup_district:pdv||null,
    destination:$('nt2-ds')?.value||ddv+' district',
    destination_district:ddv||null,
    trip_date:dtv?new Date(dtv).toISOString():futureDt(),
    purpose:$('nt2-pr')?.value||'',
    passengers:parseInt($('nt2-px')?.value)||1,
    is_return_trip:$('nt2-rt')?.checked||false};
  if(!pdv||!ddv){toast('Select pickup and destination districts','err');return;}
  if(!p.purpose){toast('Enter the official purpose of the trip','err');return;}
  const btn=$('nt2-submit-btn');
  btn.disabled=true;btn.innerHTML='<span class="spin"></span> Submitting…';
  try{
    const r=await api('/fleet/trips','POST',p);
    toast(`Trip ${r.trip_id} submitted ✓`,'ok');
    nav(document.querySelector('[data-pg=my-trips]'));
  }catch(e){toast(e.message,'err')}
  finally{btn.disabled=false;btn.innerHTML='Submit Request →';}
}

async function submitTripModal(){
  const dtv=$('nt-dt').value;
  const puLat=parseFloat($('nt-pu-lat').value);
  const puLon=parseFloat($('nt-pu-lon').value);
  const dsLat=parseFloat($('nt-ds-lat').value);
  const dsLon=parseFloat($('nt-ds-lon').value);
  const puLabel=$('nt-pu').value.trim();
  const dsLabel=$('nt-ds').value.trim();

  if(!puLabel||!dsLabel){
    toast('Enter (or tap) a pickup and destination','err');return;
  }
  if(!$('nt-pr').value.trim()){toast('Enter the official purpose','err');return;}

  const p={
    user_id:_user?.user_id,
    pickup_location:puLabel,
    destination:dsLabel,
    trip_date:dtv?new Date(dtv).toISOString():futureDt(),
    purpose:$('nt-pr').value,
    passengers:parseInt($('nt-px').value)||1,
    is_return_trip:$('nt-rt')?.checked||false,
  };
  if(!isNaN(puLat)&&!isNaN(dsLat)){
    p.pickup_latitude=puLat;p.pickup_longitude=puLon;
    p.destination_latitude=dsLat;p.destination_longitude=dsLon;
  }
  const btn=$('nt-submit-btn');
  btn.disabled=true;btn.innerHTML='<span class="spin"></span> Submitting…';
  try{
    const r=await api('/fleet/trips','POST',p);
    cm('mnewtrip');toast(`Trip ${r.trip_id} submitted`,'ok');
    if(PL['trips-all'])loadAllTrips();if(PL['emp-dash'])loadEmpDash();
    if(PL['my-trips'])loadMyTrips();
  }catch(e){toast(e.message,'err')}
  finally{btn.disabled=false;btn.innerHTML='Submit Request →';}
}

// ── Trip-creation map picker (green=pickup, red=destination) ─────────────
let _ntMap=null,_ntPuMarker=null,_ntDsMarker=null,_ntNext='pickup',_ntRouteLine=null;

function resetTripMapPins(){
  if(_ntPuMarker){try{_ntMap.removeLayer(_ntPuMarker);}catch(e){}_ntPuMarker=null;}
  if(_ntDsMarker){try{_ntMap.removeLayer(_ntDsMarker);}catch(e){}_ntDsMarker=null;}
  if(_ntRouteLine){try{_ntMap.removeLayer(_ntRouteLine);}catch(e){}_ntRouteLine=null;}
  ['nt-pu','nt-ds','nt-pu-lat','nt-pu-lon','nt-ds-lat','nt-ds-lon'].forEach(id=>{const el=$(id);if(el)el.value='';});
  _ntNext='pickup';
  const nt=$('nt-next-tap');if(nt){nt.innerHTML='📍 Pickup pin';nt.style.color='var(--ok)';}
  const km=$('nt-route-km');if(km)km.style.display='none';
}

async function reverseGeo(lat,lon){
  try{
    const url=`https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lon}&format=json&accept-language=en`;
    const r=await fetch(url,{headers:{'Accept-Language':'en'}}).then(r=>r.json());
    return r?.display_name||r?.name||`Location (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
  }catch(e){return `Location (${lat.toFixed(4)}, ${lon.toFixed(4)})`;}
}

function _coloredIcon(color){
  return L.divIcon({className:'',html:`<div style="width:22px;height:22px;border-radius:50% 50% 50% 0;background:${color};transform:rotate(-45deg);border:2.5px solid #fff;box-shadow:0 2px 5px rgba(0,0,0,.3)"></div>`,iconSize:[22,22],iconAnchor:[11,22]});
}

async function _osrmTripRoute(puLat,puLon,dsLat,dsLon){
  try{
    const url=`https://router.project-osrm.org/route/v1/driving/${puLon},${puLat};${dsLon},${dsLat}?overview=full&geometries=geojson`;
    const r=await fetch(url);if(!r.ok)return null;
    const j=await r.json();
    if(!j.routes||!j.routes.length)return null;
    return {coords:j.routes[0].geometry.coordinates.map(c=>[c[1],c[0]]),distance_km:j.routes[0].distance/1000};
  }catch(e){return null;}
}

async function _refreshTripRoute(){
  if(!_ntMap)return;
  if(_ntRouteLine){try{_ntMap.removeLayer(_ntRouteLine);}catch(e){}_ntRouteLine=null;}
  const puLat=parseFloat($('nt-pu-lat')?.value),puLon=parseFloat($('nt-pu-lon')?.value);
  const dsLat=parseFloat($('nt-ds-lat')?.value),dsLon=parseFloat($('nt-ds-lon')?.value);
  if(isNaN(puLat)||isNaN(dsLat))return;
  const route=await _osrmTripRoute(puLat,puLon,dsLat,dsLon);
  let km=null;
  if(route){
    _ntRouteLine=L.polyline(route.coords,{color:'#1A56FF',weight:4,opacity:.7}).addTo(_ntMap);
    km=route.distance_km;
    try{_ntMap.fitBounds(_ntRouteLine.getBounds().pad(.2));}catch(e){}
  }else{
    _ntRouteLine=L.polyline([[puLat,puLon],[dsLat,dsLon]],{color:'#1A56FF',weight:3,opacity:.5,dashArray:'8,6'}).addTo(_ntMap);
    const R=6371,toRad=x=>x*Math.PI/180;
    const dLat=toRad(dsLat-puLat),dLon=toRad(dsLon-puLon);
    const a=Math.sin(dLat/2)**2+Math.cos(toRad(puLat))*Math.cos(toRad(dsLat))*Math.sin(dLon/2)**2;
    km=2*R*Math.asin(Math.sqrt(a));
  }
  const kmEl=$('nt-route-km');
  if(kmEl){kmEl.style.display='block';kmEl.innerHTML=`≈ ${km.toFixed(1)} km between pickup and destination`;}
}

function initTripMap(defaultLat,defaultLon){
  setTimeout(()=>{
    const el=document.getElementById('nt-map');if(!el)return;
    if(_ntMap){try{_ntMap.remove();}catch(e){}_ntMap=null;}
    _ntMap=L.map('nt-map',{center:[defaultLat,defaultLon],zoom:13,zoomControl:true});
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© OpenStreetMap'}).addTo(_ntMap);
    L.circleMarker([defaultLat,defaultLon],{radius:7,color:'#1A56FF',fillColor:'#1A56FF',fillOpacity:.5,weight:2}).addTo(_ntMap).bindPopup('<b>Your current location</b>');
    _ntMap.on('click',async ev=>{
      const {lat,lng}=ev.latlng;
      const label=await reverseGeo(lat,lng);
      if(_ntNext==='pickup'){
        if(_ntPuMarker){try{_ntMap.removeLayer(_ntPuMarker);}catch(e){}}
        _ntPuMarker=L.marker([lat,lng],{icon:_coloredIcon('#10B981'),draggable:true}).addTo(_ntMap).bindPopup(`<b>Pickup</b><br>${label}`).openPopup();
        _ntPuMarker.on('dragend',async e=>{const p=e.target.getLatLng();const l=await reverseGeo(p.lat,p.lng);$('nt-pu').value=l;$('nt-pu-lat').value=p.lat;$('nt-pu-lon').value=p.lng;e.target.setPopupContent(`<b>Pickup</b><br>${l}`);_refreshTripRoute();});
        $('nt-pu').value=label;$('nt-pu-lat').value=lat;$('nt-pu-lon').value=lng;
        _ntNext='destination';
        const nt=$('nt-next-tap');if(nt){nt.innerHTML='📍 Destination pin';nt.style.color='var(--err)';}
      }else{
        if(_ntDsMarker){try{_ntMap.removeLayer(_ntDsMarker);}catch(e){}}
        _ntDsMarker=L.marker([lat,lng],{icon:_coloredIcon('#EF4444'),draggable:true}).addTo(_ntMap).bindPopup(`<b>Destination</b><br>${label}`).openPopup();
        _ntDsMarker.on('dragend',async e=>{const p=e.target.getLatLng();const l=await reverseGeo(p.lat,p.lng);$('nt-ds').value=l;$('nt-ds-lat').value=p.lat;$('nt-ds-lon').value=p.lng;e.target.setPopupContent(`<b>Destination</b><br>${l}`);_refreshTripRoute();});
        $('nt-ds').value=label;$('nt-ds-lat').value=lat;$('nt-ds-lon').value=lng;
        const nt=$('nt-next-tap');if(nt){nt.innerHTML='✓ Both set — submit';nt.style.color='var(--blue)';}
      }
      _refreshTripRoute();
    });
  },60);
}

function openTripModal(){
  resetTripMapPins();
  const defLat=-29.3167,defLon=27.4833;
  om('mnewtrip');
  if(navigator.geolocation){
    navigator.geolocation.getCurrentPosition(
      pos=>initTripMap(pos.coords.latitude,pos.coords.longitude),
      _err=>initTripMap(defLat,defLon),
      {timeout:5000,maximumAge:60000}
    );
  }else{
    initTripMap(defLat,defLon);
  }
}

async function findOnMap(which){
  const which_ok = which === 'pickup';
  const inputId = which_ok ? 'nt-pu' : 'nt-ds';
  const latId   = which_ok ? 'nt-pu-lat' : 'nt-ds-lat';
  const lonId   = which_ok ? 'nt-pu-lon' : 'nt-ds-lon';
  const text = ($(inputId)?.value || '').trim();
  if(!text){toast('Type an address first', 'err');return;}
  let lat=null, lon=null, label=text;
  try{
    const q = encodeURIComponent(text);
    const url = `https://nominatim.openstreetmap.org/search?q=${q}&format=json&limit=1&countrycodes=ls&accept-language=en`;
    let results = await fetch(url, {headers:{'Accept-Language':'en'}}).then(r=>r.json());
    if(!results || !results.length){
      const url2 = `https://nominatim.openstreetmap.org/search?q=${q}%2C+Lesotho&format=json&limit=1&accept-language=en`;
      results = await fetch(url2, {headers:{'Accept-Language':'en'}}).then(r=>r.json());
    }
    if(results && results.length){
      lat = parseFloat(results[0].lat);
      lon = parseFloat(results[0].lon);
      label = results[0].display_name || text;
    }
  }catch(e){}
  if(lat==null || lon==null){
    toast('Location not found — try clicking the map directly','warn');
    return;
  }
  $(inputId).value = label;
  $(latId).value = lat; $(lonId).value = lon;
  if(_ntMap){
    if(which_ok){
      if(_ntPuMarker){try{_ntMap.removeLayer(_ntPuMarker);}catch(e){}}
      _ntPuMarker = L.marker([lat,lon], {icon:_coloredIcon('#10B981'), draggable:true})
        .addTo(_ntMap).bindPopup(`<b>Pickup</b><br>${label}`).openPopup();
      _ntNext = 'destination';
      const nt=$('nt-next-tap'); if(nt){nt.innerHTML='📍 Destination pin'; nt.style.color='var(--err)';}
    }else{
      if(_ntDsMarker){try{_ntMap.removeLayer(_ntDsMarker);}catch(e){}}
      _ntDsMarker = L.marker([lat,lon], {icon:_coloredIcon('#EF4444'), draggable:true})
        .addTo(_ntMap).bindPopup(`<b>Destination</b><br>${label}`).openPopup();
      const nt=$('nt-next-tap'); if(nt){nt.innerHTML='✓ Both set — submit'; nt.style.color='var(--blue)';}
    }
    _ntMap.setView([lat,lon], 14);
    _refreshTripRoute();
  }
}