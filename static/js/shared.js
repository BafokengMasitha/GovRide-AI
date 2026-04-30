// Fix the illegal return - wrap in a function or remove the return
function refreshCurrentPage(){
  const on=document.querySelector('.nb.on');
  if(!on) return;
  const pg=on.dataset.pg;
  if(['dash','livemap','am-dash','emp-dash','drv-dash'].includes(pg)&&PL[pg])PL[pg]();
}

// Then call it in the interval instead
setInterval(()=>{
  refreshCurrentPage();
}, 30000);

// ── DIRECTOR SIGNATURE ─────────────────────────────────────────────────────

const DIRECTOR_IDS = ['DIR001', 'DIR002'];

async function loadDirectorPending(){
  if(!_user) return;
  // Only show for directors
  const isDirector = DIRECTOR_IDS.includes(_user.user_id);
  const section = $('dir-pending-section');
  if(!section) return;
  if(!isDirector){ section.style.display='none'; return; }

  try{
    const d = await api('/api/director/pending-signatures');
    const items = d.pending || [];
    // Filter to only this director's pending items
    const mine = items.filter(i => i.director_id === _user.user_id);
    if(!mine.length){ section.style.display='none'; return; }

    section.style.display='block';
    const tb = $('dir-pend-tb');
    if(tb) tb.innerHTML = mine.map(i=>`<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${i.trip_id}</td>
      <td style="font-size:11.5px;max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${i.destination}</td>
      <td><span class="dpill">${i.destination_district||'—'}</span></td>
      <td style="font-size:11px">${i.admin_id}</td>
      <td>${i.priority_score!=null?`<span class="bd bbl">${i.priority_score.toFixed(2)}</span>`:'—'}</td>
      <td><button class="btn berr bxs" onclick="openDirectorApproval('${i.trip_id}','${i.admin_id}','${i.destination}')">📝 Sign</button></td>
    </tr>`).join('');
  }catch(e){}
}

function openDirectorApproval(tid, adminId, dest){
  $('mdir-tid').value = tid;
  $('mdir-admin').value = adminId;
  $('mdir-info').innerHTML = `<b>Trip:</b> ${tid}<br><b>Destination:</b> ${dest}<br><b>Requested by Admin:</b> ${adminId}`;
  om('mdirector');
}

async function submitDirectorApproval(){
  const tid = $('mdir-tid').value;
  const adminId = $('mdir-admin').value;
  try{
    const r = await api(`/fleet/trips/${tid}/director-approve`, 'POST', {
      director_id: _user.user_id,
      admin_id: adminId,
    });
    cm('mdirector');
    toast(`✅ Elevation approved for ${tid}`,'ok');
    loadDirectorPending();
    loadAMDash();
  }catch(e){ toast(e.message,'err'); }
}

// ── NOTIFICATIONS ──────────────────────────────────────────────────────────

const NOTIF_TYPE_LABELS = {
  trip_approved:              '✓ Approved',
  trip_rejected:              '✗ Rejected',
  trip_allocated:             '🚗 Allocated',
  trip_started:               '▶ Started',
  trip_arrived:               '📍 Arrived',
  trip_completed:             '✅ Completed',
  token_issued:               '🔑 Token',
  disruption_reported:        '⚠ Disruption',
  vehicle_breakdown:          '🔧 Breakdown',
  driver_emergency:           '🚨 Emergency',
  reallocation_done:          '↺ Reallocated',
  elevation_granted:          '⬆ Elevated',
  director_signature_required:'📝 Director Req',
  maintenance_due:            '🔩 Maintenance',
  driver_hours_warning:       '⏱ Hours Warning',
  general:                    '💬 General',
};

const NOTIF_TYPE_CLASS = {
  trip_approved:'bgg', trip_allocated:'bbl', trip_completed:'bgg',
  trip_started:'bbl', trip_arrived:'bgg',
  trip_rejected:'brr', disruption_reported:'byy', vehicle_breakdown:'brr',
  driver_emergency:'brr', elevation_granted:'bpu2',
  director_signature_required:'brr', general:'bgr',
};

function navToInbox(){
  const btn = document.querySelector('[data-pg="notifications"]');
  if(btn) nav(btn);
}

async function loadNotifications(){
  if(!_user) return;
  try{
    const d = await api(`/notifications/inbox/${_user.user_id}`);
    const notifs = d.notifications || [];
    const unread = d.unread || 0;

    // Update bell badge
    const badge = $('bell-badge');
    if(badge){
      badge.textContent = unread > 9 ? '9+' : unread;
      badge.style.display = unread > 0 ? 'block' : 'none';
    }
    pip('pnotif', unread);

    const tb = $('notif-tb');
    if(!tb) return;

    tb.innerHTML = notifs.length ? notifs.map(n => {
      const label = NOTIF_TYPE_LABELS[n.message_type] || n.message_type;
      const cls   = NOTIF_TYPE_CLASS[n.message_type] || 'bgr';
      const time  = fmtDt(n.timestamp, true);
      const unreadDot = !n.is_read
        ? '<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--blue);flex-shrink:0"></span>'
        : '<span style="display:inline-block;width:7px;height:7px"></span>';
      const rowStyle = !n.is_read ? 'background:#F8FAFF' : '';
      return `<tr style="${rowStyle}">
        <td style="width:16px">${unreadDot}</td>
        <td><span class="bd ${cls}" style="white-space:nowrap">${label}</span></td>
        <td style="font-size:11.5px;max-width:340px">${n.message}</td>
        <td class="mono" style="font-size:10px;color:var(--blue2)">${n.trip_id||'—'}</td>
        <td style="font-size:10.5px;color:var(--slate);white-space:nowrap">${time}</td>
        <td>${!n.is_read
          ? `<button class="btn bg bxs" onclick="markOneRead('${n.notification_id}')">Mark read</button>`
          : '<span style="font-size:10px;color:var(--steel)">Read</span>'
        }</td>
      </td>`;
    }).join('') : '<tr><td colspan="6"><div class="al aw" style="margin:20px">No notifications yet — they will appear here as you use the system.</div></td></tr>';
  }catch(e){ toast(e.message,'err'); }
}

async function markOneRead(nid){
  if(!_user) return;
  try{
    await api(`/notifications/inbox/${_user.user_id}/${nid}/read`, 'PATCH');
    loadNotifications();
    loadBellCount();
  }catch(e){ toast(e.message,'err'); }
}

async function markAllRead(){
  if(!_user) return;
  try{
    const d = await api(`/notifications/inbox/${_user.user_id}`);
    const unread = (d.notifications||[]).filter(n=>!n.is_read);
    await Promise.all(unread.map(n =>
      api(`/notifications/inbox/${_user.user_id}/${n.notification_id}/read`, 'PATCH')
    ));
    toast('All notifications marked as read','ok');
    loadNotifications();
    loadBellCount();
  }catch(e){ toast(e.message,'err'); }
}

// ── TRIP APPROVAL (Admin Manager + Fleet Manager) ───────────────
function openApprove(tid, dest, uid){
  const modal = document.getElementById('mapprove');
  if(!modal) {
    toast('Approval modal not found', 'err');
    return;
  }
  
  // Use the IDs that match your modal in pages.js
  const idField = document.getElementById('ma-tid');
  const infoDiv = document.getElementById('ma-info');
  const reasonField = document.getElementById('ma-reason');
  const reasonWrap = document.getElementById('ma-reason-wrap');
  
  if(idField) idField.value = tid;
  if(infoDiv) infoDiv.innerHTML = `<b>${tid}</b><br><span style="color:var(--slate)">${dest} · Employee: ${uid}</span>`;
  if(reasonField) reasonField.value = '';
  if(reasonWrap) reasonWrap.style.display = 'none';
  
  om('mapprove');
}

async function decideTrip(approve){
  const tid = document.getElementById('ma-tid')?.value;
  if(!tid){
    toast('No trip selected', 'err');
    return;
  }
  
  const reason = document.getElementById('ma-reason')?.value.trim() || null;
  
  // If rejecting and reason field is not visible, show it and wait for second click
  if(!approve) {
    const reasonWrap = document.getElementById('ma-reason-wrap');
    if(reasonWrap && reasonWrap.style.display === 'none') {
      reasonWrap.style.display = 'block';
      document.getElementById('ma-reason')?.focus();
      return;
    }
  }
  
  const rejectBtn = document.querySelector('#mapprove .btn.berr');
  const approveBtn = document.querySelector('#mapprove .btn.bok');
  if(rejectBtn) rejectBtn.disabled = true;
  if(approveBtn) approveBtn.disabled = true;
  
  try{
    const admin_id = _user?.user_id || 'A001';
    const r = await api(`/fleet/trips/${tid}/approve?admin_id=${admin_id}`, 'PATCH', {
      approve: approve,
      rejection_reason: approve ? null : reason
    });
    cm('mapprove');
    toast(approve ? `✓ Trip ${tid} approved & allocated` : `✗ Trip ${tid} rejected`, approve ? 'ok' : 'warn');
    
    // Refresh relevant dashboards
    if(typeof loadAMDash === 'function') loadAMDash();
    if(typeof loadAllTrips === 'function') loadAllTrips();
    if(typeof loadFMDash === 'function') loadFMDash();
    if(typeof loadEmpDash === 'function') loadEmpDash();
    
  } catch(e){
    toast(e.message, 'err');
  } finally {
    if(rejectBtn) rejectBtn.disabled = false;
    if(approveBtn) approveBtn.disabled = false;
  }
}

// ── LOAD BELL COUNT (Single version) ─────────────────────────────
async function loadBellCount(){
  if(!_user || !_user.user_id) {
    console.log('loadBellCount: No user, skipping');
    return;
  }
  try{
    const d = await api(`/notifications/inbox/${_user.user_id}`);
    let unread = d.unread || 0;

    // For standby providers — also count pending trip requests as unread
    if(_user.role === 'standby_provider' && _user.provider_id){
      try{
        const sp = await api(`/api/standby/provider/${_user.provider_id}`);
        const pending = (sp.requests||[]).filter(r=>r.status==='pending').length;
        if(typeof pip === 'function') pip('pspreq', pending);
        unread += pending;
        if(pending > 0 && PL['sp-requests']) {
          if(typeof loadSpRequests === 'function') loadSpRequests();
        }
      } catch(e) {
        console.log('Standby provider check failed:', e);
      }
    }

    const badge = document.getElementById('bell-badge');
    if(badge){
      badge.textContent = unread > 9 ? '9+' : unread;
      badge.style.display = unread > 0 ? 'block' : 'none';
    }
    if(typeof pip === 'function') pip('pnotif', unread);
  } catch(e) {
    console.log('Failed to load bell count:', e);
  }
}

async function loadDirectorPending(){
  try{
    const d = await api('/api/director/pending-signatures');
    const items = d.pending || [];
    $('dir-tb').innerHTML = items.length ? items.map(p => `<tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${p.trip_id}</td>
      <td style="font-size:11.5px">${p.destination||'—'}</td>
      <td><span class="dpill">${p.destination_district||'—'}</span></td>
      <td style="font-size:11px">${p.user_id||'—'}</td>
      <td style="font-size:10.5px">${p.trip_date?fmtDt(p.trip_date):'—'}</td>
      <td>${badge(p.status)}</td>
      <td><button class="btn bok bxs" onclick="directorSign('${p.trip_id}','${p.admin_id}')">✍ Sign</button></td>
    </tr>`).join('') : `<tr><td colspan="7" style="text-align:center;padding:20px;color:var(--slate)">No pending signatures — all clear ✓</td></tr>`;
  }catch(e){toast(e.message,'err')}
}

async function directorSign(tripId, adminId){
  try{
    const r = await api('/fleet/trips/director-elevation', 'POST', {
      trip_id: tripId,
      director_id: _user?.user_id,
      admin_id: adminId,
    });
    toast(`Trip ${tripId} elevation approved ✓`, 'ok');
    loadDirectorPending();
  }catch(e){toast(e.message,'err')}
}

// Poll bell count every 15 seconds while logged in
setInterval(()=>{ if(_user) loadBellCount(); }, 15000);