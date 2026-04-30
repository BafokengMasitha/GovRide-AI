// ── FLEET MANAGER ─────────────────────────────────────────
async function loadFMDash(){
  // First check if we're on the right page
  const dashPage = document.getElementById('dash');
  if(!dashPage || !dashPage.classList.contains('on')) {
    console.log('FMDash: Not on dashboard page, skipping');
    return;
  }
  
  // Wait a bit for DOM to be ready
  await new Promise(resolve => setTimeout(resolve, 100));
  
  const chT = document.getElementById('ch-t');
  const chF = document.getElementById('ch-f');
  const fmRec = document.getElementById('fm-rec');
  const fmReady = document.getElementById('fm-ready');
  
  if(!chT) console.log('ch-t not found');
  if(!chF) console.log('ch-f not found');
  if(!fmRec) console.log('fm-rec not found');
  if(!fmReady) console.log('fm-ready not found');
  
  if(!chT || !chF || !fmRec || !fmReady) {
    console.log('FMDash elements not ready, retrying in 1 second...');
    setTimeout(() => loadFMDash(), 1000);
    return;
  }
  
  try{
    const [stats,trips,vehicles]=await Promise.all([api('/api/dashboard/stats'),api('/api/trips/all-detailed'),api('/api/vehicles/all')]);
    const t=stats.trips,f=stats.fleet;
    pip('plive',t.ongoing);pip('ppend',t.pending);
    $('fm-sr').innerHTML=sr([['Total Trips',t.total||0,'All time'],['Active Now',(t.ongoing||0)+(t.allocated||0),'',''],['Pending Approval',t.pending||0,'Awaiting admin','warn'],['Fleet Available',f.available||0,`of ${f.total_vehicles} vehicles`,'ok'],['Completed',t.completed||0,'','ok'],['Drivers Ready',f.drivers_available||0,`of ${f.total_drivers}`,'']]);
    mkChart('ch-t',['Pending','Approved','Allocated','Ongoing','Completed','Cancelled'],[t.pending,t.approved,t.allocated,t.ongoing,t.completed,t.cancelled],['#F59E0B','#3B82F6','#6366F1','#1A56FF','#10B981','#94A3B8']);
    mkChart('ch-f',['Available','On Trip','Maintenance','Drivers OK','Drivers OT','Suspended'],[f.available,f.on_trip,f.maintenance,f.drivers_available,f.drivers_on_trip,f.drivers_suspended],['#10B981','#1A56FF','#EF4444','#34D399','#60A5FA','#FCA5A5']);
    const allT=trips.trips||[];
    $('fm-rec').innerHTML=allT.length?allT.slice(-5).reverse().map(t=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td>
      <td style="max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination}</td>
      <td><span class="dpill">${t.destination_district||'—'}</span></td>
      <td>${badge(t.status)}</td>
      <td>${reportBtn(t.trip_id,t.status)}</td>
    </tr>`).join(''):emr(5,'No trips yet');
    $('fm-ready').innerHTML=(vehicles.vehicles||[]).map(v=>{
      const pct=Math.round(v.readiness_score*100);const col=pct>=70?'var(--ok)':pct>=40?'var(--warn)':'var(--err)';
      return `<div style="margin-bottom:8px"><div style="display:flex;justify-content:space-between;margin-bottom:2px"><span class="mono" style="font-size:10.5px;font-weight:600">${v.registration_number} <span style="color:var(--slate);font-weight:400">${v.vehicle_type}</span></span><span style="font-size:10.5px;font-weight:700;color:${col}">${pct}%</span></div><div class="bar"><div class="barf" style="width:${pct}%;background:${col}"></div></div></div>`;
    }).join('');
    console.log('FMDash loaded successfully');
  }catch(e){
    console.error('FMDash error:', e);
    toast(e.message,'err');
  }
}

async function loadLiveMap(){
  try{
    const [liveData,vehicleData]=await Promise.all([api('/api/dashboard/live-trips'),api('/api/vehicles/all')]);
    const trips=liveData.live_trips||[];const vehicles=vehicleData.vehicles||[];
    pip('plive',trips.length);
    $('live-cnt').textContent=`${trips.length} active · ${vehicles.length} vehicles`;

    // Init map once
    if(!_leafletMap||!_leafletMap._container?.isConnected)initMap('leaflet-map');
    else _leafletMap.invalidateSize();
    if(!_leafletMap)return;

    clearMarkers();

    // === ALL VEHICLES on map ===
    // Available vehicles — stagger around their district or Maseru
    vehicles.forEach((v,i)=>{
      // Try to find district from location field or use offset from Maseru
      const lat=MASERU[0]+(Math.sin(i*1.4)*0.12);
      const lon=MASERU[1]+(Math.cos(i*1.4)*0.12);
      const m=L.marker([lat,lon],{icon:vIcon(v.current_status,v.vehicle_type)})
        .addTo(_leafletMap)
        .bindPopup(`<div style="font-family:Plus Jakarta Sans,sans-serif;min-width:160px">
          <div style="font-family:JetBrains Mono;font-weight:700;color:#1A56FF;font-size:12px">${v.registration_number}</div>
          <div style="margin-top:4px"><b>${v.vehicle_type.toUpperCase()}</b> · ${v.fuel_type}</div>
          <div style="margin-top:4px">Status: <b style="color:${v.current_status==='available'?'#10B981':v.current_status==='on_trip'?'#1A56FF':'#EF4444'}">${v.current_status}</b></div>
          <div>Readiness: <b>${Math.round(v.readiness_score*100)}%</b></div>
          <div>Odometer: <b>${v.odometer_km.toLocaleString()} km</b></div>
          <div style="font-size:10px;color:#64748B;margin-top:4px">${v.km_since_service.toLocaleString()} km since service</div>
        </div>`);
      _mapVMarkers.push(m);
    });

    // === ACTIVE TRIPS on map ===
    trips.forEach(t=>{
      let lat,lon;
      if(t.current_latitude&&t.current_longitude){lat=t.current_latitude;lon=t.current_longitude;}
      else{
        // Use destination district centroid
        const dd=_districts.find(d=>d.name===(t.destination_district||'maseru').toLowerCase());
        lat=dd?dd.lat:MASERU[0]+(Math.random()-.5)*0.3;
        lon=dd?dd.lon:MASERU[1]+(Math.random()-.5)*0.3;
      }
      // Route line from Maseru
      const line=L.polyline([MASERU,[lat,lon]],{color:'#1A56FF',weight:2.5,opacity:.45,dashArray:'6,5'}).addTo(_leafletMap);
      _mapTMarkers.push(line);
      const m=L.marker([lat,lon],{icon:tIcon(t.status)})
        .addTo(_leafletMap)
        .bindPopup(`<div style="font-family:Plus Jakarta Sans,sans-serif;min-width:160px">
          <div style="font-family:JetBrains Mono;font-weight:700;color:#1A56FF;font-size:12px">${t.trip_id}</div>
          <div style="margin-top:4px">→ <b>${t.destination}</b></div>
          <div style="color:#7C3AED;font-size:10.5px">${t.destination_district||'unknown district'}</div>
          <div style="margin-top:4px">Status: <b>${t.status}</b></div>
          ${t.assigned_vehicle_id?`<div>Vehicle: <b>${t.assigned_vehicle_id}</b></div>`:''}
          ${t.current_latitude?`<div style="font-size:10px;color:#64748B;margin-top:4px">GPS: ${lat.toFixed(4)}, ${lon.toFixed(4)}</div>`:'<div style="font-size:10px;color:#64748B;margin-top:4px">Position: estimated from district</div>'}
        </div>`);
      _mapTMarkers.push(m);
    });

    // Table
    $('live-tb').innerHTML=trips.length?trips.map(t=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td>
      <td>${badge(t.status)}</td>
      <td style="max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination}</td>
      <td><span class="dpill">${t.destination_district||'—'}</span></td>
      <td class="mono" style="font-size:10px">${t.assigned_vehicle_id||'—'}</td>
      <td class="mono" style="font-size:10px">${t.current_latitude!=null?`${t.current_latitude.toFixed(3)},${t.current_longitude.toFixed(3)}`:'<span style="color:var(--steel)">District est.</span>'}</td>
      <td style="font-size:10.5px;color:var(--slate)">${t.started_at?new Date(t.started_at).toLocaleTimeString():'—'}</td>
    </tr>`).join(''):emr(7,'No active trips');
  }catch(e){toast(e.message,'err')}
}

function mapShowAll(){if(_leafletMap){_leafletMap.setView(MASERU,8);}}
function mapShowTrips(){if(_leafletMap){const t=_mapTMarkers.filter(m=>m instanceof L.Marker);if(t.length){const grp=L.featureGroup(t);_leafletMap.fitBounds(grp.getBounds().pad(.2));}}}
function mapFitAll(){
  if(!_leafletMap)return;
  const all=[..._mapVMarkers,..._mapTMarkers].filter(m=>m instanceof L.Marker);
  if(all.length){const grp=L.featureGroup(all);_leafletMap.fitBounds(grp.getBounds().pad(.15));}
  else _leafletMap.setView(MASERU,8);
}
function mapShowDistricts(){
  if(!_leafletMap)return;
  _mapDMarkers.forEach(m=>{try{m.remove();}catch(e){}});_mapDMarkers=[];
  _districts.forEach(d=>{
    if(!d.lat||!d.lon)return;
    const m=L.marker([d.lat,d.lon],{icon:dIcon(d.tds_estimate||0)})
      .addTo(_leafletMap)
      .bindPopup(`<div style="font-family:Plus Jakarta Sans,sans-serif;min-width:140px">
        <div style="font-weight:700;font-size:12.5px">${d.display||d.name}</div>
        <div style="margin-top:4px">TDS: <b style="color:${tCol(d.tds_estimate||0)}">${(d.tds_estimate||0).toFixed(3)}</b></div>
        <div style="font-size:10.5px;color:#64748B;margin-top:2px">${d.description||''}</div>
        <div style="font-size:10.5px;color:#64748B">~${d.distance_from_maseru_km||'?'} km from Maseru</div>
        <div style="font-size:10px;color:#64748B;margin-top:4px">Area: ${d.area_km2||'?'} km²</div>
      </div>`);
    _mapDMarkers.push(m);
  });
  _leafletMap.setView(MASERU,8);
}

let _allTrips=[];
async function loadAllTrips(){
  try{const d=await api('/api/trips/all-detailed');_allTrips=d.trips||[];renderAllTrips(_allTrips);}catch(e){toast(e.message,'err')}
}
function filterTrips(){const v=$('tf').value;renderAllTrips(v?_allTrips.filter(t=>t.status===v):_allTrips);}
function renderAllTrips(trips){
  $('at-tb').innerHTML=trips.length?trips.map(t=>`<tr>
    <td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td>
    <td style="font-size:11px;font-weight:600">${t.user_name||t.user_id}</td>
    <td style="max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination}</td>
    <td><span class="dpill">${t.destination_district||'—'}</span></td>
    <td style="font-size:10.5px;white-space:nowrap">${fmtDt(t.trip_date)}</td>
    <td>${badge(t.status)}</td>
    <td>${t.priority_score!=null?`<span class="bd bbl">${t.priority_score.toFixed(2)}</span>`:'—'}</td>
    <td style="font-size:10.5px;color:var(--slate)">${[t.assigned_vehicle_id, t.assigned_driver_name||t.assigned_driver_id].filter(Boolean).join(' / ')||'—'}</td>
    <td>${t.terrain_difficulty_score!=null?`<span style="font-size:9.5px;font-weight:700;padding:1px 6px;border-radius:99px;color:white;background:${tCol(t.terrain_difficulty_score)}">${t.terrain_difficulty_score.toFixed(2)}</span>`:'—'}</td>
    <td style="white-space:nowrap">${t.status==='pending'?`<button class="btn bp bxs" data-dest="${(t.destination||'').replace(/"/g,'&quot;')}" data-uname="${(t.user_name||t.user_id).replace(/"/g,'&quot;')}" onclick="openApprove('${t.trip_id}',this.dataset.dest,this.dataset.uname)">Approve</button> `:''}${t.status==='allocated'?`<button class="btn bg bxs" data-dest2="${(t.destination||'').replace(/"/g,'&quot;')}" onclick="openOverride('${t.trip_id}',this.dataset.dest2)">Override</button>`:''}${reportBtn(t.trip_id,t.status)}</td>
  </tr>`).join(''):emr(10,'No trips found');
}

async function loadVehicles(){
  try{
    // Fleet Manager view uses the new /fleet/vehicles endpoint which has
    // full details; fall back to the dashboard endpoint for non-FM roles.
    let vv=[],total=0;
    try{const d=await api('/fleet/vehicles');vv=d.vehicles||[];total=d.total||vv.length;}
    catch(_e){const d=await api('/api/vehicles/all');vv=d.vehicles||[];total=d.total||vv.length;}

    $('v-sr').innerHTML=sr([
      ['Available',vv.filter(v=>v.current_status==='available').length,'','ok'],
      ['On Trip',vv.filter(v=>v.current_status==='on_trip').length,'',''],
      ['Maintenance',vv.filter(v=>v.current_status==='maintenance').length,'','err'],
      ['Total',total,'','']
    ]);
    window._vehCache={};
    $('v-grid').innerHTML=vv.map(v=>{
      window._vehCache[v.vehicle_id]=v;
      const kmSince=(v.km_since_service!=null)?v.km_since_service:(v.odometer_km - (v.last_service_odometer_km||0));
      const pct=Math.round((v.readiness_score||0)*100);
      const col=pct>=70?'var(--ok)':pct>=40?'var(--warn)':'var(--err)';
      const isFM=_user?.role==='fleet_manager';
      const ctrl=isFM?`<div style="display:flex;gap:5px;margin-top:8px"><button class="btn bg bxs" style="flex:1" onclick="openVehicleModal('${v.vehicle_id}')">✎ Edit</button><button class="btn berr bxs" onclick="deleteVehicle('${v.vehicle_id}','${v.registration_number.replace(/'/g,"\\'")}')">🗑</button></div>`:'';
      return `<div class="vc">
        <div style="display:flex;justify-content:space-between;margin-bottom:8px">
          <div><div class="vcreg">${v.registration_number}</div><div class="vctype">${v.vehicle_type} · ${v.fuel_type}${v.is_deluxe?' · <span style="color:var(--blue);font-weight:700">Deluxe</span>':''}</div></div>
          ${badge(v.current_status)}
        </div>
        <div style="display:flex;justify-content:space-between;font-size:10px;margin-bottom:2px"><span style="color:var(--slate)">Readiness</span><span style="font-weight:800;color:${col}">${pct}%</span></div>
        <div class="bar"><div class="barf" style="width:${pct}%;background:${col}"></div></div>
        <div class="vcmet">
          <div><div class="vcml">Odometer</div><div class="vcmv">${(v.odometer_km||0).toLocaleString()} km</div></div>
          <div><div class="vcml">Since Service</div><div class="vcmv" style="color:${kmSince>8000?'var(--err)':kmSince>5000?'var(--warn)':'var(--ok)'}">${kmSince.toLocaleString()} km</div></div>
          <div><div class="vcml">Capacity</div><div class="vcmv">${v.capacity} pax</div></div>
          <div><div class="vcml">ID</div><div class="vcmv mono" style="font-size:9.5px">${v.vehicle_id}</div></div>
        </div>
        ${ctrl}
      </div>`;
    }).join('');
  }catch(e){toast(e.message,'err')}
}

// ── Vehicle CRUD modal helpers ─────────────────────────────────────────────
function openVehicleModal(vehicleId){
  const isEdit=!!vehicleId;
  $('mvehicle-title').textContent=isEdit?'Edit Vehicle':'Add Vehicle';
  $('mv-submit').textContent=isEdit?'Save Changes →':'Register Vehicle →';
  $('mv-delete').style.display=isEdit?'inline-flex':'none';
  $('mv-id').value=vehicleId||'';
  if(isEdit){
    const v=(window._vehCache||{})[vehicleId]||{};
    $('mv-reg').value=v.registration_number||'';
    $('mv-vt').value=v.vehicle_type||'sedan';
    $('mv-ft').value=v.fuel_type||'petrol';
    $('mv-cap').value=v.capacity||4;
    $('mv-odo').value=v.odometer_km||0;
    $('mv-lso').value=v.last_service_odometer_km||0;
    $('mv-loc').value=v.location||'';
    $('mv-st').value=v.current_status||'available';
    $('mv-mfg').value=v.manufacture_date?String(v.manufacture_date).substring(0,10):'';
    $('mv-lsd').value=v.last_service_date?String(v.last_service_date).substring(0,10):'';
    $('mv-notes').value=v.notes||'';
    $('mv-deluxe').checked=!!v.is_deluxe;
  }else{
    ['mv-reg','mv-loc','mv-mfg','mv-lsd','mv-notes'].forEach(id=>{const el=$(id);if(el)el.value='';});
    $('mv-cap').value=4;$('mv-odo').value=0;$('mv-lso').value=0;
    $('mv-vt').value='sedan';$('mv-ft').value='petrol';$('mv-st').value='available';
    $('mv-deluxe').checked=false;
  }
  om('mvehicle');
}
async function submitVehicleModal(){
  const id=$('mv-id').value;
  const isEdit=!!id;
  const body={
    registration_number:$('mv-reg').value.trim(),
    vehicle_type:$('mv-vt').value,
    fuel_type:$('mv-ft').value,
    capacity:parseInt($('mv-cap').value)||1,
    odometer_km:parseFloat($('mv-odo').value)||0,
    last_service_odometer_km:parseFloat($('mv-lso').value)||0,
    location:$('mv-loc').value.trim()||null,
    manufacture_date:$('mv-mfg').value?new Date($('mv-mfg').value).toISOString():null,
    last_service_date:$('mv-lsd').value?new Date($('mv-lsd').value).toISOString():null,
    notes:$('mv-notes').value.trim()||null,
    is_deluxe:$('mv-deluxe').checked,
    fleet_manager_id:_user?.user_id||null,
  };
  if(isEdit)body.current_status=$('mv-st').value;
  if(!body.registration_number){toast('Registration number required','err');return;}
  const btn=$('mv-submit');btn.disabled=true;
  try{
    if(isEdit){
      await api(`/fleet/vehicles/${id}`,'PATCH',body);
      toast('Vehicle updated','ok');
    }else{
      await api('/fleet/vehicles','POST',body);
      toast('Vehicle registered','ok');
    }
    cm('mvehicle');loadVehicles();
  }catch(e){toast(e.message,'err')}
  finally{btn.disabled=false;}
}
function deleteVehicleConfirm(){
  const id=$('mv-id').value;if(!id)return;
  const reg=$('mv-reg').value;
  deleteVehicle(id,reg);
}
async function deleteVehicle(vehicleId,reg){
  if(!confirm(`Remove vehicle ${reg} (${vehicleId}) from the fleet?\n\nVehicles with mid-trip assignments cannot be removed. Vehicles with historical billing will be archived rather than hard-deleted.`))return;
  try{
    const fmId=_user?.user_id||'';
    await api(`/fleet/vehicles/${vehicleId}?fleet_manager_id=${encodeURIComponent(fmId)}`,'DELETE');
    toast('Vehicle removed','ok');
    cm('mvehicle');loadVehicles();
  }catch(e){
    // If it's just an allocated-trip block, offer force option
    if(String(e.message||'').toLowerCase().includes('allocated')){
      if(confirm('This vehicle has an allocated trip. Force-remove anyway?')){
        try{
          await api(`/fleet/vehicles/${vehicleId}?force=true&fleet_manager_id=${encodeURIComponent(_user?.user_id||'')}`,'DELETE');
          toast('Vehicle force-removed','ok');cm('mvehicle');loadVehicles();return;
        }catch(e2){toast(e2.message,'err');return;}
      }
    }
    toast(e.message,'err');
  }
}

async function loadDrivers(){
  // Per-district view (small-seed-set 2026-04-26). The fleet manager spec is
  // "5 active drivers per district + the rest off-duty, toggled by the fleet
  // manager"; the grouped layout makes that intent visible at a glance.
  try{
    const d = await api('/api/drivers/by-district');
    const totals = d.totals || {available:0,on_trip:0,off_duty:0,suspended:0};
    $('d-sr').innerHTML = sr([
      ['Available', totals.available, '5 per district', 'ok'],
      ['On Trip',   totals.on_trip,   '', ''],
      ['Off Duty',  totals.off_duty,  'Standby pool', 'warn'],
      ['Suspended', totals.suspended, '', 'err'],
    ]);

    const districts = Object.keys(d.districts||{}).sort();
    const sc = {available:'var(--ok)', on_trip:'var(--blue2)', off_duty:'var(--warn)', suspended:'var(--err)'};
    $('d-grid').innerHTML = districts.length ? districts.map(district => {
      const b = d.districts[district];
      const drvs = (b.drivers || []);
      // Sort: active first (so they're prominent), then off-duty
      drvs.sort((a,c) => (a.status==='available'?0:1) - (c.status==='available'?0:1));
      return `
        <div class="card" style="margin-bottom:12px">
          <div class="chd" style="border-bottom:1px solid var(--mist)">
            <div class="ctitle">${district}</div>
            <div class="csub">
              <span style="color:var(--ok);font-weight:700">${b.available} active</span>
              · ${b.off_duty} off-duty · ${b.on_trip} on trip · ${b.suspended} suspended
            </div>
          </div>
          <div class="cbd">
            <div class="dgrid" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px">
              ${drvs.map(dr => {
                const init = dr.name.split(' ').map(w => w[0]).join('').slice(0,2);
                const pct = Math.min(100, Math.round((dr.hours_driven_this_period||0)/60*100));
                const col = pct>=83?'var(--err)':pct>=60?'var(--warn)':'var(--ok)';
                return `
                  <div class="dc" style="border:1px solid var(--mist);border-radius:9px;padding:10px">
                    <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px">
                      <div class="dcav" style="background:${sc[dr.status]||'var(--slate)'}22;color:${sc[dr.status]||'var(--slate)'};width:32px;height:32px;border-radius:50%;display:grid;place-items:center;font-weight:700;font-size:11px">${init}</div>
                      <div style="flex:1;min-width:0">
                        <div style="font-size:12px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${dr.name}</div>
                        <div class="mono" style="font-size:9.5px;color:var(--slate)">${dr.driver_id}</div>
                      </div>
                      ${badge(dr.status)}
                    </div>
                    <div style="font-size:10.5px;color:var(--slate);margin-bottom:4px">
                      ${dr.hours_driven_this_period.toFixed(1)}h / 60h
                      ${dr.parking_lot_id?` · ${dr.parking_lot_id}`:''}
                    </div>
                    <div class="bar" style="background:var(--mist);border-radius:4px;height:5px;margin-bottom:8px"><div class="barf" style="width:${pct}%;background:${col};height:100%;border-radius:4px"></div></div>
                    <div class="stgl" style="display:flex;gap:4px">
                      <button class="stgl-b ${dr.status==='available'?'son':''}" style="flex:1;padding:5px;font-size:10px;border:1px solid var(--mist);border-radius:6px;background:${dr.status==='available'?'var(--ok)':'#fff'};color:${dr.status==='available'?'#fff':'var(--slate)'};cursor:pointer" onclick="setDriverStatus('${dr.driver_id}','${dr.name.replace(/'/g,"\\'")}','available')">Active</button>
                      <button class="stgl-b ${dr.status==='off_duty'?'sw':''}" style="flex:1;padding:5px;font-size:10px;border:1px solid var(--mist);border-radius:6px;background:${dr.status==='off_duty'?'var(--warn)':'#fff'};color:${dr.status==='off_duty'?'#fff':'var(--slate)'};cursor:pointer" onclick="setDriverStatus('${dr.driver_id}','${dr.name.replace(/'/g,"\\'")}','off_duty')">Off-duty</button>
                      <button class="stgl-b ${dr.status==='suspended'?'se':''}" style="flex:1;padding:5px;font-size:10px;border:1px solid var(--mist);border-radius:6px;background:${dr.status==='suspended'?'var(--err)':'#fff'};color:${dr.status==='suspended'?'#fff':'var(--slate)'};cursor:pointer" onclick="setDriverStatus('${dr.driver_id}','${dr.name.replace(/'/g,"\\'")}','suspended')">Suspend</button>
                    </div>
                  </div>`;
              }).join('')}
            </div>
          </div>
        </div>`;
    }).join('') : '<div class="al ai">No drivers loaded.</div>';
  }catch(e){toast(e.message, 'err')}
}

function setDriverStatus(id,name,cur){
  $('mdrvst-id').value=id;$('mdrvst-sel').value=cur;$('mdrvst-rsn').value='';
  $('mdrvst-info').innerHTML=`<b>${name}</b> · Current: ${badge(cur)}`;om('mdrvst');
}
async function submitDriverStatus(){
  const did=$('mdrvst-id').value,st=$('mdrvst-sel').value,rsn=$('mdrvst-rsn').value;
  try{const r=await api(`/fleet/fleet/drivers/${did}/status`,'PATCH',{status:st,reason:rsn||null});cm('mdrvst');toast(`${r.name} → ${st}`,'ok');loadDrivers();}catch(e){toast(e.message,'err')}
}

async function loadMaint(){
  try{
    const tasks=await api('/maintenance/tasks');
    $('mt-tb').innerHTML=(tasks.tasks||[]).length?(tasks.tasks||[]).map(t=>`<tr>
      <td class="mono" style="font-size:9.5px">${t.task_id}</td>
      <td class="mono" style="font-size:9.5px">${t.vehicle_id}</td>
      <td style="font-size:11px">${(t.type||'').replace(/_/g,' ')}</td>
      <td>${badge(t.status||'due')}</td>
      <td>${t.km_at_trigger?.toLocaleString()||'—'} km</td>
      <td style="font-size:10.5px;color:var(--slate)">${fmtDt(t.created_at)}</td>
      <td><button class="btn bok bxs" onclick="completeTask('${t.task_id}')">Complete</button></td>
    </tr>`).join(''):emr(7,'No open tasks');
    $('maint-v').innerHTML='<div style="text-align:center;padding:16px;color:var(--slate);font-size:11.5px">Click "Run Check" to inspect all vehicles</div>';
    $('maint-d').innerHTML='<div style="text-align:center;padding:16px;color:var(--slate);font-size:11.5px">Click "Run Check" to inspect all drivers</div>';
  }catch(e){toast(e.message,'err')}
}
async function runHC(){
  try{
    const r=await api('/fleet/fleet/health-check','POST');
    const vl=[...r.vehicles.locked,...r.vehicles.warnings,...r.vehicles.ok];
    const dl=[...r.drivers.suspended,...r.drivers.warnings,...r.drivers.ok];
    $('maint-v').innerHTML=vl.map(v=>`<div class="trow"><div><div style="font-weight:700;font-family:JetBrains Mono;font-size:11px">${v.registration}</div><div style="font-size:10px;color:var(--slate)">${(v.km_since_service||0).toFixed(0)} km since svc · ${(v.km_until_service||0).toFixed(0)} km to lock</div></div>${badge(v.status)}</div>`).join('');
    $('maint-d').innerHTML=dl.map(d=>`<div class="trow"><div><div style="font-weight:700;font-size:12px">${d.name}</div><div style="font-size:10px;color:var(--slate)">${(d.hours_driven_this_period||0).toFixed(1)}h / 60h</div></div>${badge(d.status)}</div>`).join('');
    toast('Health check complete','ok');
  }catch(e){toast(e.message,'err')}
}
async function completeTask(tid){
  try{await api(`/maintenance/tasks/${tid}/complete`,'POST',{completed_by:_user?.user_id||'F001',notes:'Completed via dashboard'});toast('Task completed','ok');loadMaint();}catch(e){toast(e.message,'err')}
}
async function recordSvc(){
  try{const r=await api('/fleet/fleet/vehicles/service','POST',{vehicle_id:$('svc-v').value});$('svc-res').innerHTML=`<div class="al aok">Service recorded. Readiness: <b>${(r.new_readiness_score*100).toFixed(0)}%</b></div>`;toast('Service recorded','ok');}catch(e){$('svc-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
}
async function loadProviders(){
  const tid=$('prov-tid').value.trim();if(!tid){toast('Enter Trip ID','err');return;}
  const tb=$('prov-tb');
  try{
    const r=await api(`/fleet/trips/${tid}/providers?pickup_latitude=-29.3167&pickup_longitude=27.4833`);
    const pp=r.ranked_providers||[];
    tb.innerHTML=pp.length?pp.map((p,i)=>`<tr><td style="font-weight:800;font-size:12.5px;color:${i===0?'var(--blue2)':'var(--slate)'}">#${i+1}</td><td style="font-weight:600;font-size:11.5px">${p.name}</td><td style="font-size:11px">${p.driver_name}</td><td>${p.vehicle_type}</td><td><span class="bd bgg">${(p.reliability_score*100).toFixed(0)}%</span></td><td>${p.vehicle_type_match?'<span class="bd bgg">✓</span>':'<span class="bd brr">✗</span>'}</td><td style="font-weight:800;color:${i===0?'var(--blue)':'var(--black)'}">${p.score.toFixed(3)}</td></tr>`).join(''):emr(7,'No providers');
  }catch(e){tb.innerHTML=`<tr class="er"><td colspan="7" style="color:var(--err)">${e.message}</td></tr>`}
}
let _disInFlight=false;
async function reportDis(){
  if(_disInFlight){toast('Already processing disruption…','warn');return;}
  const tid=$('dis-tid').value.trim(),type=$('dis-type').value;
  if(!tid){toast('Enter Trip ID','err');return;}
  const btn=$('dis-btn');
  _disInFlight=true;
  if(btn){btn.disabled=true;btn.textContent='Reporting…';}
  try{
    const r=await api(`/fleet/trips/${tid}/disrupt`,'POST',{disruption_type:type});
    $('dis-res').innerHTML=`<div class="al aok">${type.replace(/_/g,' ')} handled. ${r.message||''}</div>`;
    toast('Disruption handled','ok');
  }catch(e){$('dis-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
  finally{
    setTimeout(()=>{
      _disInFlight=false;
      if(btn){btn.disabled=false;btn.textContent='Report';}
    }, 5000); // Keep locked for 5s after response
  }
}
async function generateReport(){
  const tid=$('rpt-tid').value.trim();if(!tid){toast('Enter Trip ID','err');return;}
  const el=$('rpt-res');el.innerHTML=`<div class="al ai">Generating PDF…</div>`;
  const role=_user?.role||'fleet_manager';
  try{const r=await api(`/reports/generate/${tid}?role=${role}`,'POST');el.innerHTML=`<div class="al aok">Ready (${(r.size_bytes/1024).toFixed(1)}KB) <a class="dlbtn" href="${API}/reports/download/${tid}?role=${role}" target="_blank">⬇ Download PDF</a></div>`;loadReports();}catch(e){el.innerHTML=`<div class="al aerr">${e.message}</div>`}
}
// ══════════════════════════════════════════════════════
// STANDBY PROVIDER DASHBOARD JS
// ══════════════════════════════════════════════════════

async function loadStandby(){
  // Fleet manager standby page — provider rankings + disruption handler
  // Nothing extra to load on page open
}

async function loadSpDash(){
  if(_user?.role!=='standby_provider')return;
  const pid=_user?.provider_id;
  if(!pid){$('sp-sr').innerHTML='<div class="al aw">No provider ID linked to this account.</div>';return;}
  try{
    const d=await api(`/api/standby/provider/${pid}`);
    $('sp-sub').textContent=`Welcome, ${d.driver_name} · ${d.name}`;
    const pending=(d.requests||[]).filter(r=>r.status==='pending').length;
    pip('pspreq',pending);
    const totalEarned=(d.billing||[]).reduce((s,b)=>s+(b.provider_payout_lsl||0),0);
    $('sp-sr').innerHTML=sr([
      ['Status',d.is_available?'Available':'On Trip','',d.is_available?'ok':'warn'],
      ['Reliability',`${(d.reliability_score*100).toFixed(0)}%`,'Score','ok'],
      ['Trips Done',(d.billing||[]).length,'',''],
      ['Total Earned',`M${totalEarned.toFixed(2)}`,'LSL','ok'],
    ]);
    if(d.current_trip_id){
      const acc=(d.requests||[]).find(r=>r.status==='accepted'&&r.trip_id===d.current_trip_id);
      $('sp-active-trip').innerHTML=`
        <div class="mono" style="font-size:10px;color:var(--blue2);margin-bottom:6px">${d.current_trip_id}</div>
        <div style="font-size:13px;font-weight:600">${acc?.trip_destination||'—'}</div>
        <div style="font-size:11px;color:var(--slate)">Trip date: ${acc?.trip_date?fmtDt(acc.trip_date):'—'}</div>`;
    } else {
      $('sp-active-trip').innerHTML='<div style="color:var(--slate);font-size:12.5px">No active trip assigned.</div>';
    }
    $('sp-vehicle').innerHTML=`
      <div style="font-size:12.5px"><b>Vehicle type:</b> ${d.vehicle_type}</div>
      <div style="font-size:12.5px"><b>Capacity:</b> ${d.capacity} passengers</div>
      <div style="font-size:12.5px"><b>Provider:</b> ${d.name}</div>`;
  }catch(e){toast(e.message,'err')}
}

async function loadSpRequests(){
  if(_user?.role!=='standby_provider')return;
  const pid=_user?.provider_id;if(!pid)return;
  try{
    const d=await api(`/api/standby/provider/${pid}`);
    const reqs=d.requests||[];
    const pending=reqs.filter(r=>r.status==='pending');
    const history=reqs.filter(r=>r.status!=='pending');
    pip('pspreq',pending.length);
    // Show urgent banner if there are pending requests
    const banner=$('sp-pending-banner');
    if(banner){
      if(pending.length>0){
        banner.innerHTML=`<div class="al aw" style="margin-bottom:12px">⚡ You have <b>${pending.length}</b> pending trip request${pending.length>1?'s':''} — respond within 10 minutes or the request will be sent elsewhere.</div>`;
      } else {
        banner.innerHTML='';
      }
    }
    $('sp-req-tb').innerHTML=pending.length?pending.map(r=>`<tr>
      <td class="mono" style="font-size:10px">${r.request_id}</td>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${r.trip_id}</td>
      <td style="font-size:11.5px">${r.trip_destination||'—'}</td>
      <td style="font-size:11px">${r.trip_date?fmtDt(r.trip_date):'—'}</td>
      <td class="mono" style="font-size:12px;font-weight:600;color:var(--blue)">${r.confirmation_code||'—'}</td>
      <td>${badge('pending')}</td>
      <td style="white-space:nowrap">
        <button class="btn bok bxs" onclick="spAccept('${r.request_id}')">✓ Accept</button>
        <button class="btn berr bxs" onclick="spReject('${r.request_id}')">✗ Reject</button>
      </td>
    </tr>`).join(''):`<tr class="er"><td colspan="7">No pending requests</td></tr>`;
    $('sp-hist-tb').innerHTML=history.length?history.map(r=>`<tr>
      <td class="mono" style="font-size:10px">${r.request_id}</td>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${r.trip_id}</td>
      <td>${badge(r.status)}</td>
      <td style="font-size:11px">${r.accepted_at?fmtDt(r.accepted_at):r.rejected_at?fmtDt(r.rejected_at):'—'}</td>
    </tr>`).join(''):`<tr class="er"><td colspan="4">No history yet</td></tr>`;
  }catch(e){toast(e.message,'err')}
}

async function spAccept(rid){
  const pid=_user?.provider_id;if(!pid)return;
  try{await api(`/api/standby/requests/${rid}/accept?provider_id=${pid}`,'POST');toast('Request accepted ✓','ok');loadSpRequests();loadSpDash();}catch(e){toast(e.message,'err')}
}
async function spReject(rid){
  const pid=_user?.provider_id;if(!pid)return;
  try{await api(`/api/standby/requests/${rid}/reject?provider_id=${pid}`,'POST');toast('Request rejected','ok');loadSpRequests();}catch(e){toast(e.message,'err')}
}

async function loadSpActive(){
  if(_user?.role!=='standby_provider')return;
  const pid=_user?.provider_id;if(!pid)return;
  try{
    const d=await api(`/api/standby/provider/${pid}`);
    const accepted=(d.requests||[]).filter(r=>r.status==='accepted');
    $('sp-active-tb').innerHTML=accepted.length?accepted.map(r=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${r.trip_id}</td>
      <td style="font-size:11.5px">${r.trip_destination||'—'}</td>
      <td>${badge('allocated')}</td>
      <td class="mono" style="font-weight:700;color:var(--blue)">${r.confirmation_code||'—'}</td>
      <td style="font-size:11px">${r.accepted_at?fmtDt(r.accepted_at):'—'}</td>
    </tr>`).join(''):`<tr class="er"><td colspan="5">No active trips</td></tr>`;
    // Auto-fill trip ID if only one active
    if(accepted.length===1){
      $('sp-act-tid').value=accepted[0].trip_id;
    }
  }catch(e){toast(e.message,'err')}
}

async function spStartTrip(){
  const tid=$('sp-act-tid').value.trim();
  const code=$('sp-act-code').value.trim();
  const skm=parseFloat($('sp-act-skm').value)||null;
  const res=$('sp-act-res');
  if(!tid||!code){res.innerHTML='<div class="al aerr">Enter Trip ID and confirmation code</div>';return;}
  if(!skm){res.innerHTML='<div class="al aerr">Enter odometer reading at start</div>';return;}
  try{
    // Standby providers start trip using the confirmation code as token
    const r=await api(`/fleet/trips/${tid}/start`,'POST',{token_value:code,start_km:skm,driver_id:_user?.provider_id});
    res.innerHTML=`<div class="al aok">✓ Trip started. Safe journey!</div>`;
    toast('Trip started ✓','ok');
    document.getElementById('sp-ekm-wrap').style.display = 'block';
    document.getElementById('sp-act-code').closest('.fg').style.display = 'none';
    loadSpActive();loadSpDash();
  }catch(e){res.innerHTML=`<div class="al aerr">${e.message}</div>`}
}

async function spMarkArrived(){
  const tid=$('sp-act-tid').value.trim();
  const ekm=parseFloat($('sp-act-ekm').value)||null;
  const res=$('sp-act-res');
  if(!tid){res.innerHTML='<div class="al aerr">Enter Trip ID</div>';return;}
  if(!ekm){res.innerHTML='<div class="al aerr">Enter odometer reading at destination</div>';return;}
  try{
    const r=await api(`/fleet/trips/${tid}/arrived`,'POST',{driver_id:_user?.provider_id,end_km:ekm});
    res.innerHTML=`<div class="al aok">✓ Arrived marked. Waiting for employee confirmation.</div>`;
    toast('Arrived marked ✓','ok');
    loadSpActive();loadSpDash();
  }catch(e){res.innerHTML=`<div class="al aerr">${e.message}</div>`}
}

async function loadSpBilling(){
  if(_user?.role!=='standby_provider')return;
  const pid=_user?.provider_id;if(!pid)return;
  try{
    const d=await api(`/api/standby/provider/${pid}`);
    const bills=d.billing||[];
    const totalCpk=bills.reduce((s,b)=>s+(b.cpk_payout||0),0);
    const totalWait=bills.reduce((s,b)=>s+(b.waiting_time_lsl||0),0);
    const total=bills.reduce((s,b)=>s+(b.provider_payout_lsl||0),0);
    $('sp-bl-sr').innerHTML=sr([
      ['Trips Completed',bills.length,'',''],
      ['CPK Earnings',`M${totalCpk.toFixed(2)}`,'Distance-based','ok'],
      ['Waiting Charges',`M${totalWait.toFixed(2)}`,'After 30min free',''],
      ['Total Payout',`M${total.toFixed(2)}`,'LSL','ok'],
    ]);
    $('sp-bl-tb').innerHTML=bills.length?bills.map(b=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${b.trip_id||'—'}</td>
      <td style="font-size:11.5px">${(b.distance_km||0).toFixed(1)} km</td>
      <td style="font-size:11.5px">M ${b.rate_per_km||'—'}/km ${b.is_deluxe?deluxeBadge(true):''}</td>
      <td style="font-size:11.5px">M ${(b.cpk_payout||0).toFixed(2)}</td>
      <td style="font-size:11.5px">${(b.waiting_time_lsl||0)>0?`<span style="color:var(--warn)">M ${b.waiting_time_lsl.toFixed(2)}</span>`:'—'}</td>
      <td style="font-size:12px;font-weight:600">M ${(b.provider_payout_lsl||0).toFixed(2)}</td>
      <td style="font-size:10.5px">${b.billed_at?fmtDt(b.billed_at):'—'}</td>
    </tr>`).join(''):`<tr class="er"><td colspan="7">No billing records yet</td></tr>`;
  }catch(e){toast(e.message,'err')}
}

async function loadReports(){
  try{const r=await api('/reports/list');const tb=$('rpt-tb');if(!tb)return;tb.innerHTML=(r.reports||[]).length?(r.reports||[]).map(rp=>`<tr><td class="mono" style="font-size:10.5px;color:var(--blue2)">${rp.trip_id}</td><td><a class="dlbtn" href="${API}/reports/download/${rp.trip_id}" target="_blank">⬇ Download PDF</a></td></tr>`).join(''):emr(2,'No reports generated yet');}catch(e){toast(e.message,'err')}
}
async function loadBilling(){
  try{
    const [all,rates]=await Promise.all([api('/billing/all'),api('/billing/rates')]);
    const rr=all.records||[];
    $('bl-sr').innerHTML=sr([['Total Billed',`M ${(all.total_cost_lsl||0).toLocaleString('en',{minimumFractionDigits:2})}`,rr.length+' records','ok'],['Govt Cost',`M ${(all.government_cost_lsl||0).toFixed(2)}`,all.total_distance_km+'km',''],['Provider',`M ${(all.provider_cost_lsl||0).toFixed(2)}`,rr.filter(r=>r.category==='private_provider').length+' trips','pu'],['Records',rr.length,'','']]);
    const gr=rates.government_rates_lsl_per_km,pr=rates.provider_rates_lsl_per_km;
    $('rate-p').innerHTML=`<table><thead><tr><th>Vehicle</th><th>Govt M/km</th><th>Provider M/km</th></tr></thead><tbody>${Object.keys(gr).map(vt=>`<tr><td style="font-weight:700;text-transform:capitalize">${vt}</td><td style="color:var(--ok);font-weight:700">M ${gr[vt].toFixed(2)}</td><td style="color:var(--blue2);font-weight:700">M ${(pr[vt]||0).toFixed(2)}</td></tr>`).join('')}</tbody></table>`;
    $('bl-tb').innerHTML=rr.length?rr.map(r=>`<tr>
      <td class="mono" style="font-size:9.5px;color:var(--blue2)">${r.billing_id}</td>
      <td class="mono" style="font-size:9.5px">${r.trip_id}</td>
      <td style="font-size:11px">${r.ministry_id}</td>
      <td><span class="dpill">${r.district_route||'—'}</span></td>
      <td style="font-weight:700">${r.distance_km} km</td>
      <td><span class="bd bgr" style="font-size:8.5px">${r.distance_method||'—'}</span></td>
      <td style="font-weight:800;color:var(--ok)">M ${r.trip_cost_lsl.toFixed(2)}</td>
      <td>${r.category==='private_provider'?'<span class="bd bpu2">Provider</span>':'<span class="bd bgr">Govt</span>'}</td>
      <td style="font-size:10.5px;color:var(--slate)">${fmtDt(r.billed_at)}</td>
      <td>${reportBtn(r.trip_id,'completed')}</td>
    </tr>`).join(''):emr(10,'No billing records yet');
  }catch(e){toast(e.message,'err')}
}
async function processBill(){
  // First estimate distance
  const sk=parseFloat($('b-sk').value)||0;const ek=parseFloat($('b-ek').value)||0;
  const pd=$('b-pd').value;const dd=$('b-dd').value;
  let distKm=sk&&ek&&ek>sk?ek-sk:0;let method='odometer';
  if(!distKm){
    try{const est=await api('/api/trips/estimate-distance','POST',{pickup_district:pd,destination_district:dd});distKm=est.distance_km;method=est.method;}catch(e){}
  }
  $('bl-est').innerHTML=distKm?`<div class="al ai">Distance: <b>${distKm} km</b> · Method: <b>${method}</b></div>`:'';
  const p={trip_id:$('b-trip').value,ministry_id:$('b-min').value,vehicle_id:$('b-vid').value,vehicle_type:$('b-vt').value,driver_id:$('b-did').value,start_km:sk,end_km:ek||(sk+distKm),is_private_provider:$('b-prv').checked};
  try{const r=await api('/billing/process','POST',p);$('bl-res').innerHTML=`<div class="al aok"><b>${r.billing_id}</b> — ${r.distance_km} km @ M${r.rate_per_km}/km = <b>M ${r.trip_cost_lsl.toFixed(2)}</b></div>`;loadBilling();}catch(e){$('bl-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
}