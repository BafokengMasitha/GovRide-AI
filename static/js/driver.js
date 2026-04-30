// ── DRIVER ────────────────────────────────────────────────────
async function loadDrvDash(){
  const did=_user?.driver_id;
  if(!did){
    $('drv-sr').innerHTML='<div class="al aw">No driver ID linked to this account. Contact your fleet manager.</div>';
    return;
  }
  // Populate fuel vehicle dropdown on dashboard load
  if(typeof _populateFuelVehicleDropdown === 'function') {
    _populateFuelVehicleDropdown('fuel-vehicle');
  }
  try{
    const [d,allD]=await Promise.all([api(`/api/trips/driver/${did}`),api('/api/drivers/all')]);
    const trips=d.trips||[];
    const active=trips.filter(t=>['allocated','ongoing','arriving'].includes(t.status));
    const drv=allD.drivers?.find(x=>x.driver_id===did)||{};
    const pct=Math.min(100,Math.round((drv.hours_driven_this_period||0)/60*100));
    const col=pct>=83?'var(--err)':pct>=60?'var(--warn)':'var(--ok)';
    $('drv-sr').innerHTML=sr([
      ['Active Jobs',active.length,'','ok'],
      ['Hours Driven',`${(drv.hours_driven_this_period||0).toFixed(1)}h`,'of 60h',''],
      ['Hours Left',`${(drv.hours_remaining||0).toFixed(1)}h`,'This period','ok'],
      ['Status',drv.status||'Ready','',''],
    ]);
    const hbar=$('drv-hours-bar');
    if(hbar)hbar.innerHTML=`<div style="margin-top:8px"><div style="display:flex;justify-content:space-between;font-size:10.5px;color:var(--slate);margin-bottom:3px"><span>Hours this period</span><span style="font-weight:700;color:${col}">${(drv.hours_driven_this_period||0).toFixed(1)} / 60h</span></div><div class="bar" style="height:6px"><div class="barf" style="width:${pct}%;background:${col}"></div></div></div>`;
    window._drvActiveTrips=active;
    updateTripActionsCard();
    populateDriverMapPicker(active);
    renderDriverMap();
    $('drv-active').innerHTML=active.length?active.map(t=>`<div class="tcard">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:8px">
        <div><div class="tcid">${t.trip_id}</div><div class="tcdest">${t.destination}</div></div>${badge(t.status)}
      </div>

      <!-- Employee info — who the driver is picking up -->
      <div style="background:#EFF6FF;border:1px solid #BFDBFE;border-radius:8px;padding:9px 12px;margin-bottom:10px;display:flex;align-items:center;gap:10px">
        <span style="font-size:20px">👤</span>
        <div>
          <div style="font-size:9px;font-weight:700;color:#64748B;text-transform:uppercase;letter-spacing:.5px;margin-bottom:2px">Passenger</div>
          <div style="font-size:13px;font-weight:700;color:#1E40AF">${t.user_name||t.user_id}</div>
          <div style="font-size:10.5px;color:#475569">📍 Pickup: ${t.pickup_location||'—'}</div>
          <div style="font-size:10.5px;color:#475569">🎯 Destination: ${t.destination||'—'}</div>
        </div>
      </div>

      <!-- Inline mini-map showing pickup → destination with OSRM route -->
      <div id="drv-mini-map-${t.trip_id}" style="height:180px;border-radius:8px;overflow:hidden;border:1px solid var(--mist);margin-bottom:10px;background:#F1F5F9;display:flex;align-items:center;justify-content:center">
        <span style="font-size:11px;color:var(--slate)">⏳ Loading map…</span>
      </div>

      <div class="tcmeta">
        <span>🚗 ${t.assigned_vehicle_id||'—'}</span>
        <span>👥 ${t.passengers||1} pax</span>
        ${t.started_at?`<span>🕐 ${new Date(t.started_at).toLocaleTimeString()}</span>`:''}
      </div>
      <div style="display:flex;gap:6px;margin-top:9px;flex-wrap:wrap">
        ${t.status==='allocated'?`<div style="flex:1">
          <div style="display:flex;gap:5px;margin-bottom:5px">
            <input class="fi" id="tok-${t.trip_id}" placeholder="Employee token" style="flex:1;font-size:11.5px">
            <button class="btn bp bsm" onclick="startFromCard('${t.trip_id}')">&#9654; Start</button>
          </div>
          <input class="fi" id="skm-${t.trip_id}" type="number" placeholder="Odometer start (km)" style="width:100%;font-size:11.5px">
        </div>`:''}
        ${t.status==='ongoing'?`<div style="flex:1">
          <input class="fi" id="ekm-${t.trip_id}" type="number" placeholder="Odometer at destination (km)" style="width:100%;font-size:11.5px;margin-bottom:5px">
          <button class="btn bok" style="width:100%;justify-content:center" onclick="arrivedFromCard('${t.trip_id}')">&#10003; Mark Arrived at Destination</button>
        </div>`:''}
        ${t.status==='arriving'?'<div class="al aok" style="font-size:11px;flex:1">&#10003; Arrival confirmed &#8212; waiting for employee sign-off</div>':''}
      </div>
    </div>`).join(''): `<div style="text-align:center;padding:32px 20px;color:var(--slate);font-size:12.5px">
      <div style="font-size:28px;margin-bottom:8px">&#128663;</div>
      <div style="font-weight:700;margin-bottom:4px">No active trips assigned</div>
      <div style="font-size:11px">You will see your next job here when one is allocated to you.</div>
    </div>`;

    // Render a small inline map for each active trip card
    active.forEach(t => _renderMiniTripMap(t));
  }catch(e){
    $('drv-sr').innerHTML=`<div class="al aerr">Dashboard error: ${e.message}</div>`;
    toast(e.message,'err');
  }
}


// ── Mini inline map for each active trip card ─────────────────────────────
// Renders a small Leaflet map (180px tall) directly inside the trip card on
// the driver dashboard showing: green pin = pickup, red pin = destination,
// blue line = OSRM road route (haversine dashed fallback if OSRM unreachable).
// Each map gets its own L.map instance keyed to the trip ID.
const _miniMaps = {};

async function _renderMiniTripMap(trip) {
  const containerId = `drv-mini-map-${trip.trip_id}`;
  const el = document.getElementById(containerId);
  if (!el) return;

  const puLat = trip.pickup_latitude;
  const puLon = trip.pickup_longitude;
  const dsLat = trip.destination_latitude;
  const dsLon = trip.destination_longitude;

  // If we have no coords at all, show a text summary instead of a blank map
  if (puLat == null && dsLat == null) {
    el.innerHTML = `
      <div style="padding:12px;font-size:11px;color:var(--slate);height:100%;display:flex;flex-direction:column;justify-content:center">
        <div style="margin-bottom:4px"><span style="color:#10B981;font-weight:700">● Pickup:</span> ${trip.pickup_location||'—'}</div>
        <div><span style="color:#EF4444;font-weight:700">● Destination:</span> ${trip.destination||'—'}</div>
        <div style="font-size:9.5px;color:var(--slate);margin-top:6px">Map unavailable — no coordinates on this trip</div>
      </div>`;
    return;
  }

  // Destroy any previous map for this trip ID to prevent Leaflet conflicts
  if (_miniMaps[trip.trip_id]) {
    try { _miniMaps[trip.trip_id].remove(); } catch(_) {}
    delete _miniMaps[trip.trip_id];
  }

  el.innerHTML = ''; // clear loading text

  const defaultCenter = [puLat || dsLat, puLon || dsLon];
  const map = L.map(containerId, {
    center: defaultCenter,
    zoom: 11,
    zoomControl: false,
    attributionControl: false,
    dragging: false,
    scrollWheelZoom: false,
    doubleClickZoom: false,
    touchZoom: false,
  });
  _miniMaps[trip.trip_id] = map;

  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19 }).addTo(map);

  const iconFor = (color, letter) => L.divIcon({
    className: '',
    html: `<div style="width:20px;height:20px;border-radius:50% 50% 50% 0;background:${color};transform:rotate(-45deg);border:2px solid #fff;box-shadow:0 2px 4px rgba(0,0,0,.3);display:flex;align-items:center;justify-content:center">
             <span style="transform:rotate(45deg);color:#fff;font-weight:800;font-size:9px">${letter}</span>
           </div>`,
    iconSize: [20, 20], iconAnchor: [10, 20],
  });

  const markers = [];
  if (puLat != null) {
    const m = L.marker([puLat, puLon], { icon: iconFor('#10B981','P') })
      .addTo(map).bindPopup(`<b>Pickup</b><br>${trip.pickup_location||''}`);
    markers.push(m);
  }
  if (dsLat != null) {
    const m = L.marker([dsLat, dsLon], { icon: iconFor('#EF4444','D') })
      .addTo(map).bindPopup(`<b>Destination</b><br>${trip.destination||''}`);
    markers.push(m);
  }

  // Draw OSRM road route — falls back to straight dashed line
  let routeKm = null;
  if (puLat != null && dsLat != null) {
    try {
      const url = `https://router.project-osrm.org/route/v1/driving/${puLon},${puLat};${dsLon},${dsLat}?overview=full&geometries=geojson`;
      const resp = await fetch(url);
      const data = await resp.json();
      if (data.routes && data.routes.length) {
        const coords = data.routes[0].geometry.coordinates.map(c => [c[1], c[0]]);
        const line = L.polyline(coords, { color: '#1A56FF', weight: 3, opacity: 0.8 }).addTo(map);
        routeKm = data.routes[0].distance / 1000;
        map.fitBounds(line.getBounds().pad(0.25));
      }
    } catch(_) {
      // Haversine fallback
      L.polyline([[puLat,puLon],[dsLat,dsLon]], {color:'#1A56FF',weight:2,opacity:.6,dashArray:'6,5'}).addTo(map);
      const R=6371, toRad=x=>x*Math.PI/180;
      const dLat=toRad(dsLat-puLat), dLon=toRad(dsLon-puLon);
      const a=Math.sin(dLat/2)**2+Math.cos(toRad(puLat))*Math.cos(toRad(dsLat))*Math.sin(dLon/2)**2;
      routeKm = 2*R*Math.asin(Math.sqrt(a));
      if (markers.length) {
        const grp = L.featureGroup(markers);
        try { map.fitBounds(grp.getBounds().pad(0.3)); } catch(_) {}
      }
    }
  }

  // Overlay a distance chip on the map
  if (routeKm != null) {
    const chip = L.control({ position: 'bottomleft' });
    chip.onAdd = () => {
      const d = L.DomUtil.create('div');
      d.innerHTML = `<div style="background:rgba(255,255,255,.9);padding:3px 7px;border-radius:5px;font-size:10px;font-weight:700;color:#1E3A8A;border:1px solid #BFDBFE">≈ ${routeKm.toFixed(1)} km</div>`;
      return d;
    };
    chip.addTo(map);
  }

  setTimeout(() => { try { map.invalidateSize(); } catch(_) {} }, 100);
}

// ── Driver visual map (pickup → current → destination) ─────────────────────
// Hoisted to top-level so onchange / onclick handlers in the HTML can see them.
// (Previously nested inside loadDrvDash, which made the select onchange a no-op.)
let _drvMap=null,_drvMapMarkers=[],_drvMapLine=null,_drvRouteLine=null;
function populateDriverMapPicker(trips){
  const sel=document.getElementById('drv-map-trip');if(!sel)return;
  const prev=sel.value;
  sel.innerHTML='<option value="">— Select a trip —</option>'+
    (trips||[]).map(t=>`<option value="${t.trip_id}">${t.trip_id} — ${(t.destination||'').substring(0,30)}</option>`).join('');
  if(prev && (trips||[]).some(t=>t.trip_id===prev))sel.value=prev;
  else if(trips && trips.length)sel.value=trips[0].trip_id;
}
function _clearDrvMap(){
  if(!_drvMap)return;
  _drvMapMarkers.forEach(m=>{try{_drvMap.removeLayer(m);}catch(e){}});_drvMapMarkers=[];
  if(_drvMapLine){try{_drvMap.removeLayer(_drvMapLine);}catch(e){}_drvMapLine=null;}
  if(_drvRouteLine){try{_drvMap.removeLayer(_drvRouteLine);}catch(e){}_drvRouteLine=null;}
}
function _drvPinIcon(color,letter){
  return L.divIcon({className:'',html:`<div style="width:26px;height:26px;border-radius:50% 50% 50% 0;background:${color};transform:rotate(-45deg);border:2.5px solid #fff;box-shadow:0 2px 5px rgba(0,0,0,.3);display:flex;align-items:center;justify-content:center"><span style="transform:rotate(45deg);color:#fff;font-weight:800;font-size:11px">${letter}</span></div>`,iconSize:[26,26],iconAnchor:[13,26]});
}

// Fetch a road-following route between pickup and destination using the
// public OSRM demo server. We surface the distance back to the driver and
// note that the *billing distance* is still derived from odometer readings
// (see fuel_anomaly_engine.py and update_vehicle_odometer for that logic).
async function _osrmRoute(puLat,puLon,dsLat,dsLon){
  try{
    const url=`https://router.project-osrm.org/route/v1/driving/${puLon},${puLat};${dsLon},${dsLat}?overview=full&geometries=geojson`;
    const r=await fetch(url);if(!r.ok)return null;
    const j=await r.json();
    if(!j.routes||!j.routes.length)return null;
    return {coords:j.routes[0].geometry.coordinates.map(c=>[c[1],c[0]]),distance_km:j.routes[0].distance/1000};
  }catch(e){return null;}
}

async function renderDriverMap(){
  const mapEl=document.getElementById('drv-map');if(!mapEl)return;
  if(!_drvMap){
    _drvMap=L.map('drv-map',{center:[-29.3167,27.4833],zoom:11,zoomControl:true});
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© OpenStreetMap'}).addTo(_drvMap);
    setTimeout(()=>_drvMap.invalidateSize(),80);
  }else{
    setTimeout(()=>_drvMap.invalidateSize(),80);
  }
  _clearDrvMap();
  const tid=document.getElementById('drv-map-trip')?.value;
  if(!tid){const info=document.getElementById('drv-map-info');if(info)info.style.display='none';return;}

  let trip=null;
  try{const r=await api(`/fleet/trips/${tid}`);trip=r.trip||r;}catch(_e){}
  if(!trip){trip=(window._drvActiveTrips||[]).find(t=>t.trip_id===tid);}
  if(!trip){toast('Trip details not available','err');return;}

  const puLat=trip.pickup_latitude, puLon=trip.pickup_longitude;
  const dsLat=trip.destination_latitude, dsLon=trip.destination_longitude;
  const curLat=trip.current_latitude, curLon=trip.current_longitude;

  const pts=[];
  if(puLat!=null&&puLon!=null){
    const m=L.marker([puLat,puLon],{icon:_drvPinIcon('#10B981','P')}).addTo(_drvMap).bindPopup(`<b>Pickup</b><br>${trip.pickup_location||''}`);
    _drvMapMarkers.push(m);pts.push([puLat,puLon]);
  }
  if(curLat!=null&&curLon!=null){
    const m=L.circleMarker([curLat,curLon],{radius:9,color:'#1A56FF',fillColor:'#1A56FF',fillOpacity:.6,weight:3}).addTo(_drvMap).bindPopup('<b>Your position</b>');
    _drvMapMarkers.push(m);pts.push([curLat,curLon]);
  }
  if(dsLat!=null&&dsLon!=null){
    const m=L.marker([dsLat,dsLon],{icon:_drvPinIcon('#EF4444','D')}).addTo(_drvMap).bindPopup(`<b>Destination</b><br>${trip.destination||''}`);
    _drvMapMarkers.push(m);pts.push([dsLat,dsLon]);
  }
  // Try OSRM for a road-following route between pickup and destination.
  // Falls back to a straight dashed line if OSRM is unreachable.
  let routeKm=null;
  if(puLat!=null&&dsLat!=null){
    const route=await _osrmRoute(puLat,puLon,dsLat,dsLon);
    if(route){
      _drvRouteLine=L.polyline(route.coords,{color:'#1A56FF',weight:4,opacity:.75}).addTo(_drvMap);
      routeKm=route.distance_km;
    }else if(pts.length>=2){
      _drvMapLine=L.polyline([[puLat,puLon],[dsLat,dsLon]],{color:'#1A56FF',weight:3,opacity:.5,dashArray:'8,6'}).addTo(_drvMap);
      // Straight-line fallback distance (haversine)
      const R=6371,toRad=x=>x*Math.PI/180;
      const dLat=toRad(dsLat-puLat),dLon=toRad(dsLon-puLon);
      const a=Math.sin(dLat/2)**2+Math.cos(toRad(puLat))*Math.cos(toRad(dsLat))*Math.sin(dLon/2)**2;
      routeKm=2*R*Math.asin(Math.sqrt(a));
    }
  }
  const info=document.getElementById('drv-map-info');
  if(info){
    info.style.display='block';
    info.innerHTML=`
      <div style="font-weight:700;font-size:11px;margin-bottom:4px">${trip.trip_id}</div>
      <div style="color:var(--ok);margin-bottom:2px">● Pickup: ${trip.pickup_location||'—'}</div>
      <div style="color:var(--err);margin-bottom:2px">● Destination: ${trip.destination||'—'}</div>
      ${routeKm!=null?`<div style="color:var(--blue);font-size:10.5px">≈ ${routeKm.toFixed(1)} km · Bill from your odometer</div>`:''}
      <div style="color:var(--blue);font-size:10px">Status: ${trip.status||'—'}</div>`;
  }
  if(pts.length){
    const grp=L.featureGroup(_drvMapMarkers.filter(m=>m instanceof L.Marker||m.getLatLng));
    try{_drvMap.fitBounds(grp.getBounds().pad(.25));}catch(e){_drvMap.setView(pts[0],12);}
  }
}
function centerDriverOnMe(){
  if(!navigator.geolocation){toast('Geolocation unavailable','err');return;}
  navigator.geolocation.getCurrentPosition(
    pos=>{
      if(!_drvMap)return;
      _drvMap.setView([pos.coords.latitude,pos.coords.longitude],14);
      L.circleMarker([pos.coords.latitude,pos.coords.longitude],{radius:7,color:'#1A56FF',fillColor:'#1A56FF',fillOpacity:.3}).addTo(_drvMap).bindPopup('You').openPopup();
    },
    err=>toast(`Location: ${err.message}`,'err'),
    {enableHighAccuracy:true,timeout:7000}
  );
}

async function loadMyJobs(){
  const did=_user?.driver_id;
  if(!did) return;
  const container = document.getElementById('mj-tb');
  if(!container) return; // Silently exit if My Jobs page not loaded
  
  try{
    const d=await api(`/api/trips/driver/${did}`);
    container.innerHTML=(d.trips||[]).length?(d.trips||[]).map(t=>`<tr><td class="mono" style="font-size:10px;color:var(--blue2)">${t.trip_id}</td><td style="max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px">${t.destination}</td><td><span class="dpill">${t.destination_district||'—'}</span></td><td>${badge(t.status)}</td><td style="font-size:10.5px;color:var(--slate)">${t.started_at?new Date(t.started_at).toLocaleTimeString():'—'}</td><td style="font-size:10.5px;color:var(--slate)">${t.completed_at?new Date(t.completed_at).toLocaleTimeString():'—'}</td><td>${t.status==='ongoing'?`<button class="btn bok bxs" onclick="arrivedFromCard('${t.trip_id}')">Arrived</button>`:'—'}</td></tr>`).join(''):'<tr><td colspan="7"><div class="al aw" style="margin:20px">No trips assigned yet</div></td></tr>';
  } catch(e){
    toast(e.message,'err');
  }
}

function useMaseru(){$('gps-lat').value='-29.3167';$('gps-lon').value='27.4833';}
async function sendGPS(){
  // Auto-resolve trip ID from active trips cache (prefer ongoing), fall back to API
  let tid=null;
  if(window._drvActiveTrips&&window._drvActiveTrips.length){
    const ongoing=window._drvActiveTrips.find(t=>t.status==='ongoing');
    tid=(ongoing||window._drvActiveTrips[0]).trip_id;
  }else{
    const did=_user?.driver_id;
    if(did){try{const d=await api(`/api/trips/driver/${did}`);const active=(d.trips||[]).filter(t=>['allocated','ongoing','arriving'].includes(t.status));if(active.length)tid=(active.find(t=>t.status==='ongoing')||active[0]).trip_id;}catch(_e){}}
  }
  if(!tid){toast('No active trip found','err');return;}
  const lat=parseFloat($('gps-lat').value),lon=parseFloat($('gps-lon').value);
  if(isNaN(lat)||isNaN(lon)){toast('Enter valid coordinates','err');return;}
  try{const r=await api(`/fleet/trips/${tid}/gps`,'POST',{latitude:lat,longitude:lon});$('gps-res').innerHTML=`<div class="al aok">GPS sent — ${lat.toFixed(4)}, ${lon.toFixed(4)} · Point #${r.total_points_recorded} · Trip: ${tid}</div>`;}catch(e){$('gps-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
}
async function startTrip(){
  // Auto-resolve allocated trip ID from cache, fall back to API
  let tid=null;
  if(window._drvActiveTrips&&window._drvActiveTrips.length){
    const t=window._drvActiveTrips.find(t=>t.status==='allocated');
    if(t)tid=t.trip_id;
  }
  if(!tid){
    const did=_user?.driver_id;
    if(did){try{const d=await api(`/api/trips/driver/${did}`);const t=(d.trips||[]).find(t=>t.status==='allocated');if(t)tid=t.trip_id;}catch(_e){}}
  }
  if(!tid){toast('No allocated trip to start','err');return;}
  const tok=$('act-tok').value.trim();
  const skm=parseFloat($('act-skm')?.value)||null;
  if(!tok){toast('Enter employee token','err');return;}
  if(!skm||skm<=0){toast('Enter odometer reading at start (km)','err');return;}
  try{await api(`/fleet/trips/${tid}/start`,'POST',{token_value:tok,start_km:skm});$('act-res').innerHTML=`<div class="al aok">Trip ${tid} started ✓ · Odometer: ${skm} km</div>`;window._drvActiveTrips=null;loadDrvDash();}catch(e){$('act-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
}
async function markArrived(){
  // Auto-resolve ongoing trip ID from cache, fall back to API
  let tid=null;
  if(window._drvActiveTrips&&window._drvActiveTrips.length){
    const t=window._drvActiveTrips.find(t=>t.status==='ongoing');
    if(t)tid=t.trip_id;
  }
  if(!tid){
    const did=_user?.driver_id;
    if(did){try{const d=await api(`/api/trips/driver/${did}`);const t=(d.trips||[]).find(t=>t.status==='ongoing');if(t)tid=t.trip_id;}catch(_e){}}
  }
  if(!tid){toast('No ongoing trip to mark arrived','err');return;}
  const ekm=parseFloat($('act-ekm')?.value)||null;
  if(!ekm||ekm<=0){toast('Enter odometer reading at destination (km)','err');return;}
  try{await api(`/fleet/trips/${tid}/arrived`,'POST',{driver_id:_user?.driver_id,end_km:ekm});$('act-res').innerHTML=`<div class="al aok">Arrived marked for ${tid} ✓ · Odometer: ${ekm} km</div>`;window._drvActiveTrips=null;loadDrvDash();}catch(e){$('act-res').innerHTML=`<div class="al aerr">${e.message}</div>`}
}
async function startFromCard(tid){
  const tok=document.getElementById('tok-'+tid)?.value?.trim();
  const skm=parseFloat(document.getElementById('skm-'+tid)?.value)||null;
  if(!tok){toast('Enter employee token','err');return;}
  if(!skm||skm<=0){toast('Enter odometer reading at start','err');return;}
  const body={token_value:tok,start_km:skm};
  try{await api(`/fleet/trips/${tid}/start`,'POST',body);toast(`Trip ${tid} started ✓ · Odo: ${skm}km`,'ok');loadDrvDash();}catch(e){toast(e.message,'err')}
}
async function arrivedFromCard(tid){
  const ekm=parseFloat($(`ekm-${tid}`)?.value)||null;
  if(!ekm||ekm<=0){toast('Enter odometer reading at destination','err');return;}
  const body={driver_id:_user?.driver_id,end_km:ekm};
  try{await api(`/fleet/trips/${tid}/arrived`,'POST',body);toast(`Arrival marked ✓ · Odo: ${ekm}km`,'ok');loadDrvDash();loadMyJobs();}catch(e){toast(e.message,'err')}
}

async function updateTripActionsCard() {
  const container = document.getElementById('trip-actions-container');
  if(!container) return;
  
  const did = _user?.driver_id;
  if(!did) {
    container.innerHTML = '<div class="al aw">No driver ID linked to this account.</div>';
    return;
  }
  
  try {
    const d = await api(`/api/trips/driver/${did}`);
    const trips = d.trips || [];
    
    let activeTrip = trips.find(t => t.status === 'ongoing');
    if(!activeTrip) activeTrip = trips.find(t => t.status === 'allocated');
    if(!activeTrip) activeTrip = trips.find(t => t.status === 'arriving');
    
    if(!activeTrip) {
      container.innerHTML = `
        <div style="text-align:center;padding:24px;color:var(--slate);font-size:12px">
          🚗 No active trip<br>
          <span style="font-size:11px">When a trip is assigned, it will appear here</span>
        </div>
      `;
      return;
    }
    
    const tid = activeTrip.trip_id;
    const status = activeTrip.status;
    
    if(status === 'allocated') {
      container.innerHTML = `
        <div class="tcard" style="border-left:3px solid var(--warn)">
          <div style="display:flex;justify-content:space-between;margin-bottom:10px">
            <div><span class="mono" style="font-weight:700">${tid}</span><br><span style="font-size:11px;color:var(--slate)">${activeTrip.destination || '—'}</span></div>
            ${badge('allocated')}
          </div>
          <div style="margin-bottom:8px">
            <label style="font-size:11px;color:var(--slate);display:block;margin-bottom:4px">🔐 Employee Token</label>
            <input class="fi" id="main-act-tok" placeholder="Enter employee token" style="width:100%">
          </div>
          <div style="margin-bottom:12px">
            <label style="font-size:11px;color:var(--slate);display:block;margin-bottom:4px">📊 Odometer Start (km)</label>
            <input class="fi" id="main-act-skm" type="number" placeholder="e.g. 12000" step="1" style="width:100%">
          </div>
          <button class="btn bp" style="width:100%;justify-content:center" onclick="startMainTrip('${tid}')">▶ Start Trip</button>
          <div id="main-act-res" style="margin-top:8px"></div>
        </div>
      `;
    } 
    else if(status === 'ongoing') {
      container.innerHTML = `
        <div class="tcard" style="border-left:3px solid var(--ok)">
          <div style="display:flex;justify-content:space-between;margin-bottom:10px">
            <div><span class="mono" style="font-weight:700">${tid}</span><br><span style="font-size:11px;color:var(--slate)">${activeTrip.destination || '—'}</span></div>
            ${badge('ongoing')}
          </div>
          <div style="margin-bottom:12px">
            <label style="font-size:11px;color:var(--slate);display:block;margin-bottom:4px">📊 Odometer at Destination (km)</label>
            <input class="fi" id="main-act-ekm" type="number" placeholder="e.g. 12150" step="1" style="width:100%">
          </div>
          <button class="btn bok" style="width:100%;justify-content:center" onclick="arriveMainTrip('${tid}')">✅ Mark Arrived at Destination</button>
          <div id="main-act-res" style="margin-top:8px"></div>
        </div>
      `;
    } 
    else if(status === 'arriving') {
      container.innerHTML = `
        <div class="tcard" style="border-left:3px solid var(--blue2)">
          <div style="display:flex;justify-content:space-between;margin-bottom:10px">
            <div><span class="mono" style="font-weight:700">${tid}</span><br><span style="font-size:11px;color:var(--slate)">${activeTrip.destination || '—'}</span></div>
            ${badge('arriving')}
          </div>
          <div class="al aok" style="font-size:12px;text-align:center;padding:12px">
            ✓ Arrival confirmed — waiting for employee sign-off<br>
            <span style="font-size:10px;color:var(--slate)">The employee needs to verify and complete the trip</span>
          </div>
        </div>
      `;
    }
  } catch(e) {
    container.innerHTML = `<div class="al aerr">Failed to load: ${e.message}</div>`;
  }
}

async function startMainTrip(tid) {
  const tok = document.getElementById('main-act-tok')?.value?.trim();
  const skm = parseFloat(document.getElementById('main-act-skm')?.value);
  
  if(!tok) { toast('Enter employee token', 'err'); return; }
  if(!skm || skm <= 0) { toast('Enter valid odometer reading at start', 'err'); return; }
  
  const resDiv = document.getElementById('main-act-res');
  try {
    await api(`/fleet/trips/${tid}/start`, 'POST', { token_value: tok, start_km: skm });
    resDiv.innerHTML = '<div class="al aok">✓ Trip started successfully</div>';
    toast(`Trip ${tid} started · Odo: ${skm}km`, 'ok');
    loadDrvDash();
    updateTripActionsCard();
    if(window._drvMap) renderDriverMap();
  } catch(e) {
    resDiv.innerHTML = `<div class="al aerr">${e.message}</div>`;
    toast(e.message, 'err');
  }
}

async function arriveMainTrip(tid) {
  const ekm = parseFloat(document.getElementById('main-act-ekm')?.value);
  
  if(!ekm || ekm <= 0) { toast('Enter valid odometer reading at destination', 'err'); return; }
  
  const resDiv = document.getElementById('main-act-res');
  try {
    await api(`/fleet/trips/${tid}/arrived`, 'POST', { driver_id: _user?.driver_id, end_km: ekm });
    resDiv.innerHTML = '<div class="al aok">✓ Arrival marked — awaiting employee confirmation</div>';
    toast(`Arrival marked · Odo: ${ekm}km`, 'ok');
    loadDrvDash();
    updateTripActionsCard();
    if(window._drvMap) renderDriverMap();
    // Only load My Jobs if that page exists
    if(document.getElementById('mj-tb')) loadMyJobs();
  } catch(e) {
    resDiv.innerHTML = `<div class="al aerr">${e.message}</div>`;
    toast(e.message, 'err');
  }
}

// ── SHARED ───────────────────────────────────────────────────
function openApprove(tid,dest,uid){
  $('mappr-id').value=tid;
  $('mappr-info').innerHTML=`<b>${tid}</b><br><span style="color:var(--slate)">${dest} · Employee: ${uid}</span>`;
  $('mappr-rsn').value='';om('mapprove');
}
async function decideTrip(approve){
  const tid=$('mappr-id').value,admin=_user?.user_id||'A001',rsn=$('mappr-rsn').value;
  try{const r=await api(`/fleet/trips/${tid}/approve?admin_id=${admin}`,'PATCH',{approve,rejection_reason:rsn||null});cm('mapprove');toast(approve?`✓ Approved & allocated`:'Trip rejected','ok');if(PL['am-dash'])loadAMDash();if(PL['trips-all'])loadAllTrips();}catch(e){toast(e.message,'err')}
}
function openOverride(tid,dest){$('ov-tid').value=tid;$('mov-info').innerHTML=`<b>${tid}</b> — ${dest}`;$('ov-vid').value='';$('ov-did').value='';om('moverride');}
async function submitOverride(){
  const tid=$('ov-tid').value;
  try{await api(`/fleet/trips/${tid}/override`,'PATCH',{fleet_manager_id:_user?.user_id||'F001',vehicle_id:$('ov-vid').value||null,driver_id:$('ov-did').value||null});cm('moverride');toast('Override applied','ok');loadAllTrips();}catch(e){toast(e.message,'err')}
}

// ── AUTO-REFRESH ──────────────────────────────────────────────
setInterval(()=>{
  if(!_user)return;
  // Only refresh driver dashboard if it's currently visible/active
  const driverTab = document.getElementById('drv-dash');
  if(driverTab && driverTab.style.display !== 'none'){
    loadDrvDash();
    if(window._drvMap) renderDriverMap();
  }
  // Refresh active trips cache for other functions
  if(_user?.driver_id){
    api(`/api/trips/driver/${_user.driver_id}`).then(d=>{
      window._drvActiveTrips = (d.trips||[]).filter(t=>['allocated','ongoing','arriving'].includes(t.status));
    }).catch(()=>{});
  }
}, 30000); // Refresh every 30 seconds