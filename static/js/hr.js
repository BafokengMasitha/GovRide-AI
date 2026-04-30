let _hrMinistries = {};

// not at definition time. This avoids "cannot access before initialization" errors
// when new load functions are added after this definition.
const PL_MAP={
  dash:'loadFMDash',livemap:'loadLiveMap','fm-mytrips':'loadFMMyTrips','trips-all':'loadAllTrips',
  vehicles:'loadVehicles',drivers:'loadDrivers',maintenance:'loadMaint',
  standby:'loadStandby',reports:'loadReports',billing:'loadBilling',ai:'loadAIPage',dbview:'loadDB',
  'sp-dash':'loadSpDash','sp-requests':'loadSpRequests','sp-active':'loadSpActive','sp-billing':'loadSpBilling',
  'hr-users':'loadHrUsers',
  'am-dash':'loadAMDash','am-mytrips':'loadAMMyTrips','am-budget':'loadBudget','am-routine':'loadAMRoutine',
  'am-trips':'loadAMTrips','am-elev':'loadElev','am-reports':'loadAMReports','am-ai':'loadAMai',
  'emp-dash':'loadEmpDash','routine-trips':'loadEmpRoutine',
  'my-trips':'loadMyTrips','new-trip':'noop',
  'drv-dash':'loadDrvDash','my-jobs':'loadMyJobs','drv-gps':'noop','notifications':'loadNotifications',
};
function noop(){}
// ══════════════════════════════════════════════════════
// HR USER MANAGEMENT
// ══════════════════════════════════════════════════════

let _hrAllUsers = [];

async function loadHrUsers(){
  try{
    const [d, mdata] = await Promise.all([
      api('/hr/users'),
      api('/api/ministries/all').catch(()=>({ministries:[]})),
    ]);
    _hrAllUsers = d.users || [];
    _hrMinistries = {};
    (mdata.ministries||[]).forEach(m=>{ _hrMinistries[m.ministry_id]=m.name; });
    const counts = {};
    _hrAllUsers.forEach(u => counts[u.role] = (counts[u.role]||0)+1);
    $('hr-sr').innerHTML = sr([
      ['Total Users', _hrAllUsers.length, '', ''],
      ['Employees', (counts.employee||0)+(counts.hr_employee||0), '', 'ok'],
      ['Drivers', counts.driver||0, '', ''],
      ['Inactive', _hrAllUsers.filter(u=>!u.is_active).length, '', 'warn'],
    ]);
    hrRenderTable(_hrAllUsers);
  }catch(e){toast(e.message,'err')}
}

function hrFilterUsers(){
  const search = ($('hr-search')?.value||'').toLowerCase();
  const role   = $('hr-filter-role')?.value||'';
  const filtered = _hrAllUsers.filter(u =>
    (!role || u.role === role) &&
    (!search || u.name.toLowerCase().includes(search) || u.email.toLowerCase().includes(search))
  );
  hrRenderTable(filtered);
}

function hrRenderTable(users){
  const role_labels = {
    employee:'Employee', hr_employee:'HR', admin_manager:'Admin Mgr',
    fleet_manager:'Fleet Mgr', driver:'Driver',
    standby_provider:'Standby', system_admin:'Sys Admin'
  };
  $('hr-tb').innerHTML = users.length ? users.map(u => `<tr>
    <td class="mono" style="font-size:10px;color:var(--blue2)">${u.user_id}</td>
    <td style="font-size:11.5px;font-weight:600">${u.name}</td>
    <td style="font-size:11px;color:var(--slate)">${u.email}</td>
    <td><span class="bd" style="background:var(--ice);font-size:9.5px">${role_labels[u.role]||u.role}</span></td>
    <td style="font-size:11px">${_hrMinistries[u.ministry_id]||u.ministry_id||'—'}</td>
    <td>${u.category?catBadge(u.category):'—'}</td>
    <td>${u.is_active
      ? '<span class="bd bgg">Active</span>'
      : '<span class="bd brr">Inactive</span>'}</td>
    <td style="white-space:nowrap">
      ${u.role !== 'system_admin' ? `
        <button class="btn bg bxs" onclick="hrOpenEdit('${u.user_id}')">Edit</button>
        <button class="btn bxs" style="background:var(--warn);color:#fff" onclick="hrResetPwd('${u.user_id}','${u.name}')">Reset Pwd</button>
        ${u.is_active
          ? `<button class="btn berr bxs" onclick="hrDeactivate('${u.user_id}','${u.name}')">Deactivate</button>`
          : `<button class="btn bok bxs" onclick="hrReactivate('${u.user_id}','${u.name}')">Reactivate</button>`
        }` : '<span style="font-size:10px;color:var(--slate)">Protected</span>'}
    </td>
  </tr>`).join('') : '<tr class="er"><td colspan="8">No users found</td></tr>';
}

function onHrRoleChange(){
  const role = $('hr-role')?.value;
  const showCategory  = ['employee','hr_employee'].includes(role);
  const showLicence   = role === 'driver';
  const showProvider  = role === 'standby_provider';
  $('hr-fg-category').style.display  = showCategory ? '' : 'none';
  $('hr-fg-licence').style.display   = showLicence  ? '' : 'none';
  $('hr-fg-provname').style.display  = showProvider ? '' : 'none';
  $('hr-fg-vtype').style.display     = showProvider ? '' : 'none';
}

async function hrAddUser(){
  const btn = $('hr-add-btn');
  const res = $('hr-add-res');
  const body = {
    name:           $('hr-name').value.trim(),
    email:          $('hr-email').value.trim(),
    password:       $('hr-pwd').value,
    role:           $('hr-role').value,
    ministry_id:    _user?.ministry_id || null,   // always the HR employee's own ministry
    category:       $('hr-category').value || null,
    license_number: $('hr-licence').value.trim() || null,
    provider_name:  $('hr-provname').value.trim() || null,
    vehicle_type:   $('hr-vtype').value || null,
    phone:          $('hr-phone').value.trim() || null,
  };
  if(!body.name||!body.email||!body.password){
    res.innerHTML='<div class="al aerr">Name, email and password are required.</div>';return;
  }
  btn.disabled=true; btn.textContent='Adding…';
  try{
    const r = await api('/hr/users','POST',body);
    res.innerHTML=`<div class="al aok">✓ ${r.message}</div>`;
    ['hr-name','hr-email','hr-pwd','hr-licence','hr-provname','hr-phone'].forEach(id=>{const el=$(id);if(el)el.value='';});
    toast(`${r.name} added successfully`,'ok');
    loadHrUsers();
  }catch(e){res.innerHTML=`<div class="al aerr">${e.message}</div>`;}
  finally{btn.disabled=false; btn.textContent='+ Add User';}
}

function hrOpenEdit(uid){
  const u = _hrAllUsers.find(x=>x.user_id===uid);
  if(!u)return;
  const html = `
    <div style="padding:4px 0 12px;font-size:12px;color:var(--slate)">Editing: <b>${u.name}</b> (${u.role})</div>
    <div class="fgrid">
      <div class="fg"><label>Name</label><input class="fi" id="ed-name" value="${u.name}"></div>
      <div class="fg"><label>Email</label><input class="fi" id="ed-email" value="${u.email}"></div>
      ${['employee','hr_employee','admin_manager'].includes(u.role)?`
      <div class="fg"><label>Ministry</label>
        <div class="fi" style="background:var(--pearl);cursor:default;color:var(--slate);font-size:12px">${_hrMinistries[u.ministry_id]||u.ministry_id||'No ministry assigned'}</div>
        <input type="hidden" id="ed-ministry" value="${u.ministry_id||''}">
      </div>`:''}
      ${['employee','hr_employee'].includes(u.role)?`
      <div class="fg"><label>Category</label><select class="fi" id="ed-category">
        <option value="C" ${u.category==='C'?'selected':''}>C — General Staff</option>
        <option value="B" ${u.category==='B'?'selected':''}>B — Middle Management</option>
        <option value="A" ${u.category==='A'?'selected':''}>A — Senior Official</option>
      </select></div>`:''}
    </div>
    <div id="ed-res" style="margin-top:8px"></div>`;
  $('modal-body').innerHTML=html;
  $('modal-title').textContent='Edit User';
  $('modal-confirm').textContent='Save Changes';
  $('modal-confirm').onclick=()=>hrSaveEdit(uid);
  om('mgeneric');
}

async function hrSaveEdit(uid){
  const body={};
  if($('ed-name'))body.name=$('ed-name').value.trim();
  if($('ed-email'))body.email=$('ed-email').value.trim();
  if($('ed-ministry'))body.ministry_id=$('ed-ministry').value||null;
  if($('ed-category'))body.category=$('ed-category').value;
  try{
    const r=await api(`/hr/users/${uid}`,'PATCH',body);
    cm('mgeneric');toast(r.message,'ok');loadHrUsers();
  }catch(e){$('ed-res').innerHTML=`<div class="al aerr">${e.message}</div>`;}
}

async function hrDeactivate(uid, name){
  if(!confirm(`Deactivate ${name}? They will not be able to log in.`))return;
  try{const r=await api(`/hr/users/${uid}/deactivate`,'POST');toast(r.message,'ok');loadHrUsers();}
  catch(e){toast(e.message,'err')}
}

async function hrReactivate(uid, name){
  try{const r=await api(`/hr/users/${uid}/reactivate`,'POST');toast(r.message,'ok');loadHrUsers();}
  catch(e){toast(e.message,'err')}
}

async function hrResetPwd(uid, name){
  const pwd = prompt(`Set new password for ${name} (min 6 chars):`);
  if(!pwd||pwd.length<6){toast('Password too short','err');return;}
  try{
    const r=await api(`/hr/users/${uid}/reset-password`,'POST',{new_password:pwd});
    toast(r.message,'ok');
  }catch(e){toast(e.message,'err')}
}
