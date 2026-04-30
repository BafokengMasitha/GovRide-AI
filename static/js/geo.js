// ── DISTRICTS ──────────────────────────────────────────────────
async function loadDistricts(){
  try{const d=await api('/api/districts');_districts=d.districts||[];}
  catch(e){_districts=[
    {name:'maseru',display:'Maseru',lat:-29.3167,lon:27.4833,tds_estimate:0.12,description:'Urban/peri-urban',distance_from_maseru_km:0},
    {name:'leribe',display:'Leribe',lat:-28.8775,lon:28.0378,tds_estimate:0.30,description:'Northern lowlands',distance_from_maseru_km:90},
    {name:'berea',display:'Berea',lat:-29.155,lon:27.758,tds_estimate:0.35,description:'Central hills',distance_from_maseru_km:40},
    {name:'mafeteng',display:'Mafeteng',lat:-29.816,lon:27.243,tds_estimate:0.26,description:'Southern lowlands',distance_from_maseru_km:70},
    {name:"mohale's hoek",display:"Mohale's Hoek",lat:-30.15,lon:27.472,tds_estimate:0.52,description:'Southern highlands',distance_from_maseru_km:105},
    {name:'quthing',display:'Quthing',lat:-30.399,lon:27.708,tds_estimate:0.64,description:'Steep mountain terrain',distance_from_maseru_km:155},
    {name:"qacha's nek",display:"Qacha's Nek",lat:-30.111,lon:28.682,tds_estimate:0.74,description:'Extreme mountain',distance_from_maseru_km:190},
    {name:'mokhotlong',display:'Mokhotlong',lat:-29.257,lon:29.065,tds_estimate:0.78,description:'High altitude extreme',distance_from_maseru_km:200},
    {name:'thaba-tseka',display:'Thaba-Tseka',lat:-29.523,lon:28.612,tds_estimate:0.72,description:'Central mountain',distance_from_maseru_km:130},
    {name:'butha-buthe',display:'Butha-Buthe',lat:-28.762,lon:28.246,tds_estimate:0.45,description:'Northern foothills',distance_from_maseru_km:110},
  ];}
  return _districts;
}

function districtSelect(includeBlank=false){
  const opts=(includeBlank?'<option value="">— Select district —</option>':'')+
    _districts.map(d=>`<option value="${d.name}">${d.display}${d.distance_from_maseru_km?` (~${d.distance_from_maseru_km}km from Maseru)`:''}</option>`).join('');
  return opts;
}
function populateAllSelects(){
  ['nt-pd','nt-dd','cr-pd','cr-dd'].forEach(id=>{const el=$(id);if(el)el.innerHTML=districtSelect();});
}

function onDistrictChange(){
  const dd=$('nt-dd')?.value;
  if(!dd)return;
  const info=_districts.find(d=>d.name===dd);
  if(info){
    const hc={'sedan_ok':'var(--ok)','suv_preferred':'var(--warn)','4x4_required':'var(--err)','specialist_required':'var(--pu)'};
    const hint=info.tds_estimate<=0.3?'sedan_ok':info.tds_estimate<=0.55?'suv_preferred':info.tds_estimate<=0.8?'4x4_required':'specialist_required';
    const el=$('nt-terrain-info');
    if(el)el.innerHTML=`<div class="al ai">📍 <b>${info.display}</b> — TDS: <b style="color:${tCol(info.tds_estimate)}">${info.tds_estimate.toFixed(3)}</b> · Requires: <b style="color:${hc[hint]}">${hint.replace(/_/g,' ')}</b> · ~${info.distance_from_maseru_km||'?'} km from Maseru · ${info.description}</div>`;
  }
}

// ── LEAFLET MAP ─────────────────────────────────────────────────
const LS_BOUNDS=[[-30.7,26.9],[-28.5,29.5]];
const MASERU=[-29.3167,27.4833];

function initMap(containerId){
  const el=$(containerId);if(!el)return null;
  if(_leafletMap){try{_leafletMap.remove();}catch(e){}}_leafletMap=null;
  const m=L.map(containerId,{center:MASERU,zoom:8,maxBounds:LS_BOUNDS,minZoom:7,maxZoom:17,zoomControl:true});
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{
    attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a> contributors',
    subdomains:['a','b','c'],maxZoom:19
  }).addTo(m);
  _leafletMap=m;
  return m;
}

function vIcon(status,type){
  const col=status==='on_trip'?'#1A56FF':status==='available'?'#10B981':status==='maintenance'?'#EF4444':'#94A3B8';
  const em=type==='4x4'?'🚙':type==='minibus'?'🚌':type==='suv'?'🚐':'🚗';
  return L.divIcon({className:'',html:`<div style="background:${col};border:2px solid white;border-radius:50%;width:30px;height:30px;display:flex;align-items:center;justify-content:center;font-size:14px;box-shadow:0 2px 8px rgba(0,0,0,.28)">${em}</div>`,iconSize:[30,30],iconAnchor:[15,15],popupAnchor:[0,-18]});
}
function tIcon(status){
  const col=status==='arriving'?'#10B981':'#1A56FF';
  return L.divIcon({className:'',html:`<div style="background:${col};border:2px solid white;border-radius:50% 50% 0 50%;width:26px;height:26px;display:flex;align-items:center;justify-content:center;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.28);transform:rotate(-45deg)"><span style="transform:rotate(45deg)">📍</span></div>`,iconSize:[26,26],iconAnchor:[13,26],popupAnchor:[0,-28]});
}
function dIcon(tds){
  const col=tds<=0.3?'#10B981':tds<=0.55?'#F59E0B':tds<=0.8?'#EF4444':'#7C3AED';
  return L.divIcon({className:'',html:`<div style="background:${col}22;border:1.5px dashed ${col};border-radius:50%;width:22px;height:22px;display:flex;align-items:center;justify-content:center;font-size:10px">◉</div>`,iconSize:[22,22],iconAnchor:[11,11],popupAnchor:[0,-12]});
}

function clearMarkers(){
  [..._mapVMarkers,..._mapTMarkers,..._mapDMarkers].forEach(m=>{try{m.remove();}catch(e){}});
  _mapVMarkers=[];_mapTMarkers=[];_mapDMarkers=[];
}

// ── ENTER APP ────────────────────────────────────────────────────
