
const API=window.location.origin;
let _user=null,_token=null,_charts={},_leafletMap=null,_mapVMarkers=[],_mapTMarkers=[],_mapDMarkers=[],_districts=[];
const $=id=>document.getElementById(id);

// ── AUTH ─────────────────────────────────────────────────────
async function api(path,method='GET',body=null,skip=false){
  const h={'Content-Type':'application/json'};
  if(_token&&!skip)h['Authorization']='Bearer '+_token;
  if(_user&&!skip){h['x-user-id']=_user.user_id;h['x-user-role']=_user.role;}
  const r=await fetch(API+path,{method,headers:h,body:body?JSON.stringify(body):null});
  if(!r.ok){const e=await r.json();throw new Error(typeof e.detail==='string'?e.detail:JSON.stringify(e.detail||e));}
  return r.json();
}
function logout(){
  localStorage.removeItem('gr_t');localStorage.removeItem('gr_u');
  window.location.replace('/app/login.html');
}

// ── TOAST ──────────────────────────────────────────────────────
function toast(msg,type='ok'){
  const el=document.createElement('div');
  el.className=`tst t${type}`;el.textContent=msg;
  $('ts').appendChild(el);setTimeout(()=>el.remove(),4000);
}

// ── MODAL ──────────────────────────────────────────────────────
function om(id){$(id).classList.add('open')}
function cm(id){$(id).classList.remove('open')}
document.querySelectorAll('.mbg').forEach(m=>m.addEventListener('click',e=>{if(e.target===m)m.classList.remove('open')}));

// ── HELPERS ─────────────────────────────────────────────────────
function catBadge(cat){
  if(!cat)return'';
  const c={A:'#1A56FF',B:'#10B981',C:'#94A3B8'}[cat]||'#94A3B8';
  return `<span style="background:${c};color:#fff;font-size:9px;font-weight:700;padding:2px 6px;border-radius:4px;letter-spacing:.5px">${cat}</span>`;
}
function deluxeBadge(isDeluxe){
  if(!isDeluxe)return'';
  return`<span style="background:#F59E0B;color:#fff;font-size:9px;font-weight:700;padding:2px 6px;border-radius:4px;letter-spacing:.5px">★ DELUXE</span>`;
}
function badge(s){
  const m={pending:'byy',approved:'bbl',allocated:'bin',ongoing:'bbl',arriving:'bgg',
    completed:'bgg',cancelled:'bgr',rejected:'brr',available:'bgg',on_trip:'bbl',
    maintenance:'brr',off_duty:'byy',suspended:'brr',normal:'bgg',low:'bgg',medium:'byy',high:'brr',critical:'bpu2'};
  return `<span class="bd ${m[s]||'bgr'}">${(s||'').replace(/_/g,' ')}</span>`;
}
function tCol(v){return v<=0.3?'#10B981':v<=0.55?'#F59E0B':v<=0.8?'#EF4444':'#7C3AED'}
function fmtDt(dt,short=false){
  if(!dt)return'—';const d=new Date(dt);
  return short?d.toLocaleString('en-GB',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}):d.toLocaleDateString('en-GB',{day:'2-digit',month:'short',year:'2-digit'});
}
function futureDt(){return new Date(Date.now()+3600000).toISOString();}
function pad(n){return String(n).padStart(2,'0');}
function emr(cols,msg='No data'){return `<tr class="er"><td colspan="${cols}">${msg}</td></tr>`}
function pip(id,n){const el=$(id);if(el){el.textContent=n;el.style.display=n>0?'flex':'none';}}
function mkChart(id,labels,data,colors){
  const ctx=$(id)?.getContext('2d');if(!ctx)return;
  if(_charts[id])_charts[id].destroy();
  _charts[id]=new Chart(ctx,{type:'doughnut',data:{labels,datasets:[{data,backgroundColor:colors,borderWidth:0,hoverOffset:4}]},
    options:{responsive:true,maintainAspectRatio:true,cutout:'62%',plugins:{legend:{position:'right',labels:{font:{size:10,family:'Plus Jakarta Sans'},padding:7,boxWidth:8}}}}});
}
function mkBarChart(id,labels,data){
  const ctx=$(id)?.getContext('2d');if(!ctx)return;
  if(_charts[id])_charts[id].destroy();
  _charts[id]=new Chart(ctx,{type:'bar',data:{labels,datasets:[{label:'Spend (LSL)',data,backgroundColor:'rgba(26,86,255,.7)',borderRadius:4}]},
    options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,grid:{color:'#F1F5F9'},ticks:{font:{size:10}}},x:{grid:{display:false},ticks:{font:{size:10}}}}}});
}
function sr(items){
  return `<div class="sr">${items.map(([l,v,s,c])=>`<div class="sc ${c||''}"><div class="sclbl">${l}</div><div class="scval">${v}</div>${s?`<div class="scsub">${s}</div>`:''}</div>`).join('')}</div>`;
}
function reportBtn(tripId,status){
  if(!['completed','arriving'].includes(status))return'—';
  const role=_user?.role||'fleet_manager';
  return `<a class="dlbtn" href="${API}/reports/download/${tripId}?role=${role}" target="_blank" onclick="genRpt('${tripId}')">⬇ PDF</a>`;
}
async function genRpt(tid){
  const role=_user?.role||'fleet_manager';
  try{await api(`/reports/generate/${tid}?role=${role}`,'POST');}catch(e){}
}

