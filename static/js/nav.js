async function enterApp(){
  await loadDistricts();
  buildSidebar();
  buildUser();
  buildPages();
  populateAllSelects();
  routeDefault();
  loadBellCount();
  
  // Force load employee dashboard data if role is employee
  if(_user?.role === 'employee') {
    setTimeout(() => {
      if(typeof loadEmpDash === 'function') loadEmpDash();
      if(typeof loadMyTrips === 'function') loadMyTrips();
    }, 100);
  }
}

(function(){
  const t=localStorage.getItem('gr_t'),u=localStorage.getItem('gr_u');
  if(t&&u){_token=t;_user=JSON.parse(u);enterApp();}
  else{window.location.replace('/app/login.html');}
})();

// ── SIDEBAR ─────────────────────────────────────────────────────
const IC={
  grid:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  map:'<circle cx="12" cy="10" r="3"/><path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7z"/>',
  route:'<path d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4"/>',
  truck:'<rect x="1" y="3" width="15" height="13" rx="1"/><path d="M16 8h4l3 3v4h-7V8z"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/>',
  users:'<path d="M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 00-3-3.87M16 3.13a4 4 0 010 7.75"/>',
  tool:'<path d="M14.7 6.3a1 1 0 000 1.4l1.6 1.6a1 1 0 001.4 0l3.77-3.77a6 6 0 01-7.94 7.94l-6.91 6.91a2.12 2.12 0 01-3-3l6.91-6.91a6 6 0 017.94-7.94l-3.76 3.76z"/>',
  clock:'<circle cx="12" cy="12" r="10"/><path d="M12 8v4l3 3"/>',
  card:'<rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/>',
  brain:'<path d="M21 16V8a2 2 0 00-1-1.73l-7-4a2 2 0 00-2 0l-7 4A2 2 0 003 8v8a2 2 0 001 1.73l7 4a2 2 0 002 0l7-4A2 2 0 0021 16z"/>',
  bell:'<path d="M18 8A6 6 0 006 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 01-3.46 0"/>',
  chart:'<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
  up:'<line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/>',
  plus:'<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/>',
  report:'<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>',
  star:'<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
  db:'<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>',
};

const NAV={
  fleet_manager:[
    {id:'dash',l:'Dashboard',ic:'grid',sec:'Overview'},
    {id:'livemap',l:'Live Map (OSM)',ic:'map',pip:'plive',sec:null},
    {id:'fm-mytrips',l:'My Trips',ic:'route',sec:null},
    {id:'trips-all',l:'All Trips',ic:'route',pip:'ppend',sec:'Operations'},
    {id:'vehicles',l:'Fleet Vehicles',ic:'truck',sec:null},
    {id:'drivers',l:'Drivers',ic:'users',sec:null},
    {id:'maintenance',l:'Maintenance',ic:'tool',sec:null},
    {id:'standby',l:'Standby Providers',ic:'clock',sec:null},
    {id:'fm-fuel',l:'Fuel Management',ic:'card',pip:'pfuel',sec:'Fuel'},
    {id:'reports',l:'Trip Reports',ic:'report',sec:'Analytics'},
    {id:'billing',l:'Billing',ic:'card',sec:null},
    {id:'ai',l:'AI Intelligence',ic:'brain',pip:'panom',sec:null},
    {id:'dbview',l:'Database',ic:'db',sec:'System'},
    {id:'notifications',l:'Notifications',ic:'bell',pip:'pnotif',sec:'Notifications'},
  ],
  admin_manager:[
    {id:'am-dash',l:'Dashboard',ic:'grid',sec:'Overview'},
    {id:'am-mytrips',l:'My Trips',ic:'route',sec:null},
    {id:'am-budget',l:'Spending & Budget',ic:'chart',sec:'Ministry'},
    {id:'am-routine',l:'Routine Trips',ic:'star',sec:null},
    {id:'am-trips',l:'Ministry Trips',ic:'route',pip:'ppend',sec:null},
    {id:'am-elev',l:'Priority Elevation',ic:'up',sec:null},
    {id:'am-ai',l:'AI Intelligence',ic:'brain',pip:'pamai',sec:'Analytics'},
    {id:'am-reports',l:'Trip Reports',ic:'report',sec:null},
    {id:'notifications',l:'Notifications',ic:'bell',pip:'pnotif',sec:'Notifications'},
  ],
  employee:[
    {id:'emp-dash',l:'My Dashboard',ic:'grid',sec:'Overview'},
    {id:'routine-trips',l:'Routine Trips',ic:'star',sec:'Quick Access'},
    {id:'my-trips',l:'My Trips',ic:'route',sec:'Trips'},
    {id:'new-trip',l:'New Request',ic:'plus',sec:null},
    {id:'notifications',l:'Notifications',ic:'bell',pip:'pnotif',sec:'Notifications'},
  ],
  hr_employee:[
    {id:'emp-dash',l:'My Dashboard',ic:'grid',sec:'Overview'},
    {id:'routine-trips',l:'Routine Trips',ic:'star',sec:'Quick Access'},
    {id:'my-trips',l:'My Trips',ic:'route',sec:'Trips'},
    {id:'new-trip',l:'New Request',ic:'plus',sec:null},
    {id:'hr-users',l:'User Management',ic:'users',sec:'HR'},
    {id:'notifications',l:'Notifications',ic:'bell',pip:'pnotif',sec:'Notifications'},
  ],
  driver:[
    {id:'drv-dash',l:'My Dashboard',ic:'grid',sec:'Overview'},
    {id:'my-jobs',l:'My Jobs',ic:'route',sec:'Active'},
    {id:'drv-gps',l:'GPS & Actions',ic:'map',sec:null},
    {id:'drv-fuel',l:'Fuel Refills',ic:'truck',sec:'Fuel'},
    {id:'notifications',l:'Notifications',ic:'bell',pip:'pnotif',sec:'Notifications'},
  ],
  standby_provider:[
    {id:'sp-dash',l:'My Dashboard',ic:'grid',sec:'Overview'},
    {id:'sp-requests',l:'Trip Requests',ic:'route',pip:'pspreq',sec:'Trips'},
    {id:'sp-active',l:'Active Trip',ic:'map',sec:null},
    {id:'sp-billing',l:'My Billing',ic:'card',sec:'Finance'},
    {id:'notifications',l:'Notifications',ic:'bell',pip:'pnotif',sec:'Notifications'},
  ],
};

function buildSidebar(){
  const role=_user?.role||'employee';
  const items=NAV[role]||NAV.employee;
  let html='',last='';
  items.forEach(it=>{
    if(it.sec&&it.sec!==last){html+=`<div class="sbs">${it.sec}</div>`;last=it.sec;}
    const ic=`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">${IC[it.ic]||''}</svg>`;
    const pp=it.pip?`<span class="np pb" id="${it.pip}" style="display:none">0</span>`:'';
    html+=`<button class="nb" data-pg="${it.id}" onclick="nav(this)">${ic}${it.l}${pp}</button>`;
  });
  $('sbnav').innerHTML=html;
}

function buildUser(){
  const role=_user?.role||'';const name=_user?.name||'';
  const init=name.split(' ').map(w=>w[0]).join('').slice(0,2).toUpperCase();
  const rc={fleet_manager:'#1A56FF',admin_manager:'#F59E0B',employee:'#10B981',hr_employee:'#06B6D4',driver:'#8B5CF6',standby_provider:'#EF4444'};
  $('sbav').textContent=init;$('sbav').style.background=rc[role]||'#1A56FF';
  const cat=_user?.category||'';
  const catHtml=cat?`<span style="background:${{'A':'#1A56FF','B':'#10B981','C':'#94A3B8'}[cat]||'#94A3B8'};color:#fff;font-size:8px;font-weight:800;padding:1px 5px;border-radius:3px;margin-left:5px;letter-spacing:.5px">${cat}</span>`:'';
  $('sbnm').innerHTML=name+catHtml;
  $('sbrl').textContent=role.replace(/_/g,' ');
}

const PgT={
  dash:'Dashboard',livemap:'Live Map · OpenStreetMap','trips-all':'All Trips',
  vehicles:'Fleet Vehicles',drivers:'Driver Management',maintenance:'Maintenance',
  standby:'Standby Providers',reports:'Trip Reports',billing:'Billing','fm-fuel':'Fuel Management',
  ai:'AI Intelligence',dbview:'Database',
  'am-dash':'Ministry Dashboard','am-mytrips':'My Trips','fm-mytrips':'My Trips','am-budget':'Spending & Budget',
  'am-routine':'Routine Trips','am-trips':'Ministry Trips',
  'am-elev':'Priority Elevation','am-reports':'Trip Reports','am-ai':'AI Intelligence',
  'emp-dash':'My Dashboard','routine-trips':'Routine Trips',
  'my-trips':'My Trips','new-trip':'New Trip Request',
  'drv-dash':'Driver Dashboard','my-jobs':'My Jobs','drv-gps':'GPS & Actions','drv-fuel':'Fuel Refills','notifications':'Notifications',
  'sp-dash':'Provider Dashboard','sp-requests':'Trip Requests','sp-active':'Active Trip','sp-billing':'My Billing',
  'hr-users':'User Management',
};

function nav(btn){
  const pg=btn.dataset.pg;
  document.querySelectorAll('.nb').forEach(b=>b.classList.remove('on'));btn.classList.add('on');
  document.querySelectorAll('.pg').forEach(p=>p.classList.remove('on'));
  const el=$(pg);if(!el){toast('Page not found','err');return;}
  el.classList.add('on');
  $('httl').textContent=PgT[pg]||pg;
  if(PL[pg])PL[pg]();
}
function refresh(){const on=document.querySelector('.nb.on');if(on)nav(on);}

function routeDefault(){
  const D={fleet_manager:'dash',admin_manager:'am-dash',employee:'emp-dash',hr_employee:'hr-users',driver:'drv-dash',standby_provider:'sp-dash'};
  const pg=D[_user?.role]||'emp-dash';
  const btn=document.querySelector(`[data-pg="${pg}"]`);
  if(btn) {
    nav(btn);
  } else if(PL[pg]) {
    // Fallback: directly call the page loader
    PL[pg]();
    // Also update the active class on sidebar
    const allBtns = document.querySelectorAll('.nb');
    allBtns.forEach(b => b.classList.remove('on'));
    const matchingBtn = Array.from(allBtns).find(b => b.dataset.pg === pg);
    if(matchingBtn) matchingBtn.classList.add('on');
    const pageEl = document.getElementById(pg);
    if(pageEl) pageEl.classList.add('on');
    $('httl').textContent = PgT[pg] || pg;
  }
}

async function loadBellCount() {
  try {
    const res = await api('/notifications/unread');
    const count = res.count || 0;
    const badge = document.getElementById('bell-badge');
    if(badge) {
      if(count > 0) {
        badge.textContent = count > 99 ? '99+' : count;
        badge.style.display = 'block';
      } else {
        badge.style.display = 'none';
      }
    }
  } catch(e) {
    console.log('Failed to load bell count');
  }
}

