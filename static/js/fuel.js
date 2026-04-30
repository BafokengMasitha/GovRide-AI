// ═══════════════════════════════════════════════════════════════
// FUEL MODULE — Driver refuelling + Fleet Manager fuel reports
// ═══════════════════════════════════════════════════════════════

const GAUGE_LABELS = {
  empty:         'Empty (0%)',
  quarter:       'Quarter (25%)',
  half:          'Half (50%)',
  three_quarter: 'Three Quarter (75%)',
  full:          'Full (100%)',
};

// ── Populate vehicle dropdown from fleet pool ───────────────────
async function _populateFuelVehicleDropdown(selectId) {
  const sel = document.getElementById(selectId);
  if (!sel) return;
  try {
    const res = await api('/fleet/vehicles');
    const vehicles = res.vehicles || [];
    if (vehicles.length) {
      sel.innerHTML = vehicles.map(v =>
        `<option value="${v.vehicle_id}">${v.registration_number} — ${v.vehicle_type}</option>`
      ).join('');
      return;
    }
  } catch(e) { /* fall through to cache */ }
  // Fallback: window cache populated by loadVehicles()
  if (window._vehCache && Object.keys(window._vehCache).length) {
    sel.innerHTML = Object.values(window._vehCache).map(v =>
      `<option value="${v.vehicle_id}">${v.registration_number} — ${v.vehicle_type}</option>`
    ).join('');
  } else {
    sel.innerHTML = '<option value="">No vehicles found</option>';
  }
}

// ═══════════════════════════════════════════════════════════════
// DRIVER — submit refill (initiated at the filling station)
// ═══════════════════════════════════════════════════════════════
async function submitRefill() {
  const did       = _user?.driver_id;
  const vehicleId = document.getElementById('fuel-vehicle')?.value?.trim();
  const fuelType  = document.getElementById('fuel-type')?.value;
  const station   = document.getElementById('fuel-station')?.value?.trim();
  const gauge     = document.getElementById('fuel-gauge')?.value;
  const litres    = parseFloat(document.getElementById('fuel-litres')?.value);
  const odo       = parseFloat(document.getElementById('fuel-odo')?.value);
  const resDiv    = document.getElementById('fuel-res');
  const btn       = document.getElementById('fuel-submit-btn');

  if (!did)           { toast('No driver ID on this account', 'err'); return; }
  if (!vehicleId)     { toast('Select the vehicle being refuelled', 'err'); return; }
  if (!station)       { toast('Enter the filling station name', 'err'); return; }
  if (!litres || litres <= 0)  { toast('Enter how many litres were filled', 'err'); return; }
  if (!odo   || odo   <= 0)    { toast('Enter the odometer reading', 'err'); return; }

  btn.disabled = true;
  btn.textContent = 'Recording…';
  resDiv.innerHTML = '';

  try {
    const res = await api('/api/fuel/refills', 'POST', {
      vehicle_id:       vehicleId,
      driver_id:        did,
      fuel_type:        fuelType,
      filling_station:  station,
      gauge_before:     gauge,
      litres_filled:    litres,
      odometer_at_fill: odo,
    });

    if (!res.success) {
      resDiv.innerHTML = `<div class="al aerr">${(res.errors||['Error']).join('<br>')}</div>`;
      return;
    }

    // Show the refill was recorded and prompt for receipt
    resDiv.innerHTML = `
      <div class="al aok">
        ✓ Refill <b>${res.refill_id}</b> recorded — ${litres}L ${fuelType} at ${station}<br>
        Estimated cost: <b>M${(res.estimated_cost_lsl||0).toFixed(2)}</b>
        (M${(res.price_per_litre||0).toFixed(2)}/L current price)<br>
        <b>Now upload the PDF receipt below to confirm this refill.</b>
      </div>`;

    // Reveal receipt upload section directly below on the dashboard
    const sec = document.getElementById('fuel-receipt-section');
    const rid = document.getElementById('receipt-refill-id');
    const lbl = document.getElementById('receipt-refill-label');
    if (sec) sec.style.display = 'block';
    if (rid) rid.value = res.refill_id;
    if (lbl) lbl.textContent = res.refill_id;

    toast(`Refill ${res.refill_id} recorded — upload receipt to confirm`, 'ok');

    // Clear the form fields for next use
    document.getElementById('fuel-station').value = '';
    document.getElementById('fuel-litres').value  = '';
    document.getElementById('fuel-odo').value     = '';

  } catch(e) {
    resDiv.innerHTML = `<div class="al aerr">${e.message}</div>`;
    toast(e.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = '⛽ Record Refill at Station →';
  }
}

// ═══════════════════════════════════════════════════════════════
// DRIVER — upload PDF receipt to confirm a pending refill
// ═══════════════════════════════════════════════════════════════
async function uploadReceipt() {
  const refillId  = document.getElementById('receipt-refill-id')?.value?.trim();
  const fileInput = document.getElementById('receipt-file');
  const resDiv    = document.getElementById('receipt-res');
  const btn       = document.getElementById('receipt-submit-btn');

  if (!refillId) { toast('No refill recorded yet — fill in the form above first', 'err'); return; }
  if (!fileInput?.files?.length) { toast('Select a PDF file', 'err'); return; }

  const file = fileInput.files[0];
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    toast('Only PDF files are accepted', 'err'); return;
  }

  btn.disabled = true;
  btn.textContent = 'Uploading…';

  try {
    const formData = new FormData();
    formData.append('file', file);

    const token = _token || localStorage.getItem('gr_t');
    const response = await fetch(`/api/fuel/refills/${refillId}/receipt`, {
      method: 'POST',
      headers: token ? { 'Authorization': `Bearer ${token}` } : {},
      body: formData,
    });
    const res = await response.json();

    if (!response.ok || !res.success) {
      const msg = (res.errors || [res.detail || 'Upload failed']).join('; ');
      resDiv.innerHTML = `<div class="al aerr">${msg}</div>`;
      return;
    }

    resDiv.innerHTML = `
      <div class="al aok">
        ✓ Receipt uploaded — refill <b>${refillId}</b> confirmed.
        ${res.anomaly ? `<br>⚠ <b>Note:</b> ${res.anomaly.anomaly_type} flagged — fleet manager has been notified.` : ''}
      </div>`;

    toast(`Receipt confirmed for ${refillId}`, 'ok');

    // Hide receipt section, clear file picker
    document.getElementById('fuel-receipt-section').style.display = 'none';
    fileInput.value = '';
    document.getElementById('receipt-refill-id').value = '';
    document.getElementById('fuel-res').innerHTML = '';

  } catch(e) {
    resDiv.innerHTML = `<div class="al aerr">${e.message}</div>`;
    toast(e.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = '📎 Upload & Confirm Refill →';
  }
}

// ═══════════════════════════════════════════════════════════════
// DRIVER — fuel history page (drv-fuel)
// ═══════════════════════════════════════════════════════════════
async function loadDrvFuel() {
  const did = _user?.driver_id;
  const tb  = document.getElementById('fuel-hist-tb');
  const sr  = document.getElementById('drv-fuel-sr');
  if (!tb) return;

  if (!did) {
    tb.innerHTML = '<tr><td colspan="10"><div class="al aw">No driver ID on this account.</div></td></tr>';
    return;
  }

  try {
    const res = await api(`/api/fuel/refills/driver/${did}`);
    const refills = res.refills || [];

    if (sr) {
      const pending  = refills.filter(r => r.status === 'pending_receipt').length;
      const confirmed = refills.filter(r => r.status === 'confirmed').length;
      sr.innerHTML = `
        <div class="sc"><div class="sv">${refills.length}</div><div class="sl">Total Refills</div></div>
        <div class="sc"><div class="sv" style="color:var(--warn)">${pending}</div><div class="sl">Awaiting Receipt</div></div>
        <div class="sc"><div class="sv" style="color:var(--ok)">${confirmed}</div><div class="sl">Confirmed</div></div>
      `;
    }

    if (!refills.length) {
      tb.innerHTML = '<tr><td colspan="10"><div class="al ai" style="margin:16px">No refill records yet. Use the form on the dashboard to record a refill.</div></td></tr>';
      return;
    }

    tb.innerHTML = refills.map(r => `
      <tr>
        <td class="mono" style="font-size:10px;color:var(--blue2)">${r.refill_id}</td>
        <td style="font-size:11px">${r.vehicle_id}</td>
        <td style="font-size:11px">${r.filling_station || '—'}</td>
        <td>${_badgeFuelType(r.fuel_type)}</td>
        <td style="font-size:11px">${GAUGE_LABELS[r.gauge_before] || r.gauge_before || '—'}</td>
        <td style="font-size:11px;font-weight:700">${r.litres_filled || '—'}L</td>
        <td style="font-size:11px;font-weight:700">M${(r.actual_cost_lsl || r.estimated_cost_lsl || 0).toFixed(2)}</td>
        <td>${_badgeRefillStatus(r.status)}</td>
        <td style="font-size:10.5px;color:var(--slate)">${r.refill_at ? new Date(r.refill_at).toLocaleDateString() : '—'}</td>
        <td>${r.receipt_path
          ? `<a href="${r.receipt_path}" target="_blank" class="btn bg bsm" style="font-size:10px">📎 View</a>`
          : `<button class="btn bsm" style="font-size:10px;background:var(--warn);color:#fff"
               onclick="showReceiptUploadForRefill('${r.refill_id}')">Upload</button>`
        }</td>
      </tr>
    `).join('');
  } catch(e) {
    tb.innerHTML = `<tr><td colspan="10"><div class="al aerr">${e.message}</div></td></tr>`;
    toast('Failed to load refill history: ' + e.message, 'err');
  }
}

// Allow uploading a receipt for a pending refill directly from the history page
function showReceiptUploadForRefill(refillId) {
  // Navigate back to dashboard and reveal the receipt section
  const dashBtn = document.querySelector('[data-pg="drv-dash"]');
  if (dashBtn) { nav(dashBtn); }
  setTimeout(() => {
    const sec = document.getElementById('fuel-receipt-section');
    const rid = document.getElementById('receipt-refill-id');
    const lbl = document.getElementById('receipt-refill-label');
    if (sec) { sec.style.display = 'block'; sec.scrollIntoView({behavior:'smooth'}); }
    if (rid) rid.value = refillId;
    if (lbl) lbl.textContent = refillId;
  }, 200);
}

// ═══════════════════════════════════════════════════════════════
// FLEET MANAGER — fuel reports page
// ═══════════════════════════════════════════════════════════════
let _allRefillsCache = [];

async function loadFMFuel() {
  await Promise.all([
    _loadFMFuelStats(),
    _loadFMAllRefills(),
    _loadFuelAnomalies(),
    _loadFuelPriceHistory(),
  ]);
  await _populateFuelVehicleDropdown('fpr-vehicle');
}

async function _loadFMFuelStats() {
  try {
    const res = await api('/api/fuel/refills');
    const refills = res.refills || [];
    const pending   = refills.filter(r => r.status === 'pending_receipt').length;
    const confirmed = refills.filter(r => r.status === 'confirmed').length;
    const totalCost = refills.reduce((s,r) => s + (r.actual_cost_lsl || r.estimated_cost_lsl || 0), 0);

    const sr = document.getElementById('fm-fuel-sr');
    if (sr) sr.innerHTML = `
      <div class="sc"><div class="sv">${refills.length}</div><div class="sl">Total Refills</div></div>
      <div class="sc"><div class="sv" style="color:var(--warn)">${pending}</div><div class="sl">⏳ Awaiting Receipt</div></div>
      <div class="sc"><div class="sv" style="color:var(--ok)">${confirmed}</div><div class="sl">✓ Confirmed</div></div>
      <div class="sc"><div class="sv" style="color:var(--blue2)">M${totalCost.toFixed(0)}</div><div class="sl">Total Fuel Cost</div></div>
    `;
  } catch(e) { /* silent */ }
}

async function _loadFMAllRefills() {
  const tb = document.getElementById('fm-fuel-tb');
  if (!tb) return;
  try {
    const res = await api('/api/fuel/refills');
    _allRefillsCache = res.refills || [];
    _renderFMRefillsTable(_allRefillsCache);
  } catch(e) {
    tb.innerHTML = `<tr><td colspan="12"><div class="al aerr">${e.message}</div></td></tr>`;
  }
}

function _renderFMRefillsTable(refills) {
  const tb = document.getElementById('fm-fuel-tb');
  if (!tb) return;
  if (!refills.length) {
    tb.innerHTML = '<tr><td colspan="12"><div class="al ai" style="margin:16px">No refill records yet.</div></td></tr>';
    return;
  }
  tb.innerHTML = refills.map(r => `
    <tr>
      <td class="mono" style="font-size:10px;color:var(--blue2)">${r.refill_id}</td>
      <td style="font-size:11px">${r.vehicle_id}</td>
      <td style="font-size:11px">${r.driver_id}</td>
      <td style="font-size:11px">${r.filling_station || '—'}</td>
      <td>${_badgeFuelType(r.fuel_type)}</td>
      <td style="font-size:11px">${GAUGE_LABELS[r.gauge_before] || r.gauge_before || '—'}</td>
      <td style="font-size:11.5px;font-weight:700">${r.litres_filled || '—'}L</td>
      <td style="font-size:11.5px;font-weight:700">M${(r.actual_cost_lsl || r.estimated_cost_lsl || 0).toFixed(2)}</td>
      <td style="font-size:11px">${r.odometer_at_fill ? r.odometer_at_fill.toLocaleString() + ' km' : '—'}</td>
      <td>${_badgeRefillStatus(r.status)}</td>
      <td style="font-size:10.5px;color:var(--slate)">${r.refill_at ? new Date(r.refill_at).toLocaleDateString() : '—'}</td>
      <td>${r.receipt_path
        ? `<a href="${r.receipt_path}" target="_blank" class="btn bg bsm" style="font-size:10px">📎 Receipt</a>`
        : `<span style="font-size:10px;color:var(--warn)">Not uploaded</span>`
      }</td>
    </tr>
  `).join('');
}

// Filter refills table by status and fuel type without re-fetching
function filterFMFuel() {
  const statusFilter = document.getElementById('fm-fuel-filter-status')?.value;
  const typeFilter   = document.getElementById('fm-fuel-filter-type')?.value;
  let filtered = _allRefillsCache;
  if (statusFilter) filtered = filtered.filter(r => r.status === statusFilter);
  if (typeFilter)   filtered = filtered.filter(r => r.fuel_type === typeFilter);
  _renderFMRefillsTable(filtered);
}

async function _loadFuelAnomalies() {
  const tb = document.getElementById('fm-fuel-anom-tb');
  if (!tb) return;
  try {
    const res = await api('/api/fuel/anomalies');
    const anomalies = res.anomalies || [];
    if (!anomalies.length) {
      tb.innerHTML = '<tr><td colspan="11"><div class="al aok" style="margin:16px">✓ No fuel anomalies detected.</div></td></tr>';
      return;
    }
    tb.innerHTML = anomalies.map(a => `
      <tr style="${a.status==='unreviewed'?'background:#FFF9EC':''}">
        <td class="mono" style="font-size:10px;color:var(--blue2)">${a.anomaly_id}</td>
        <td style="font-size:11px">${a.vehicle_id}</td>
        <td style="font-size:11px">${a.driver_id}</td>
        <td>${_badgeAnomalyType(a.anomaly_type)}</td>
        <td>${_badgeAnomalySeverity(a.severity)}</td>
        <td style="font-size:11px;max-width:200px;white-space:normal;line-height:1.4">${a.description}</td>
        <td style="font-size:10.5px;color:var(--slate)">${a.expected_value || '—'}</td>
        <td style="font-size:10.5px;color:var(--err);font-weight:700">${a.actual_value || '—'}</td>
        <td>${_badgeAnomalyStatus(a.status)}</td>
        <td style="font-size:10.5px;color:var(--slate)">${a.detected_at ? new Date(a.detected_at).toLocaleDateString() : '—'}</td>
        <td>${a.status === 'unreviewed' ? `
          <div style="display:flex;gap:3px;flex-wrap:wrap">
            <button class="btn bg bsm" style="font-size:10px" onclick="reviewFuelAnomaly('${a.anomaly_id}','dismissed')">Dismiss</button>
            <button class="btn berr bsm" style="font-size:10px" onclick="reviewFuelAnomaly('${a.anomaly_id}','confirmed_fraud')">Fraud</button>
            <button class="btn bsm" style="font-size:10px;background:var(--warn);color:#fff" onclick="reviewFuelAnomaly('${a.anomaly_id}','under_investigation')">Investigate</button>
          </div>` : `<span style="font-size:10px;color:var(--slate)">${a.reviewed_by || '—'}</span>`}
        </td>
      </tr>
    `).join('');
  } catch(e) {
    tb.innerHTML = `<tr><td colspan="11"><div class="al aerr">${e.message}</div></td></tr>`;
  }
}

async function _loadFuelPriceHistory() {
  const tb = document.getElementById('fm-fuel-price-tb');
  if (!tb) return;
  try {
    const res = await api('/api/fuel/prices');
    const history = res.history || [];
    if (!history.length) {
      tb.innerHTML = '<tr><td colspan="5"><div class="al ai" style="margin:10px">No price records yet.</div></td></tr>';
      return;
    }
    // Mark the current (latest per type) price
    const currentPetrol = res.current_prices?.petrol;
    const currentDiesel = res.current_prices?.diesel;
    tb.innerHTML = history.map(p => {
      const isCurrent = (p.fuel_type === 'petrol' && p.price_per_litre === currentPetrol) ||
                        (p.fuel_type === 'diesel' && p.price_per_litre === currentDiesel);
      return `
        <tr ${isCurrent ? 'style="background:#F0FDF4"' : ''}>
          <td>${_badgeFuelType(p.fuel_type)}${isCurrent ? ' <span style="font-size:9px;color:var(--ok);font-weight:700">CURRENT</span>' : ''}</td>
          <td style="font-weight:700;font-size:12px">M${parseFloat(p.price_per_litre).toFixed(4)}/L</td>
          <td>${p.effective_date || '—'}</td>
          <td style="font-size:11px;color:var(--slate)">${p.set_by || '—'}</td>
          <td style="font-size:11px;color:var(--slate)">${p.recorded_at ? new Date(p.recorded_at).toLocaleDateString() : '—'}</td>
        </tr>
      `;
    }).join('');
  } catch(e) {
    tb.innerHTML = '<tr><td colspan="5"><div class="al aerr">Failed to load prices</div></td></tr>';
  }
}

// ── Fleet Manager actions ───────────────────────────────────────

async function saveFuelPrice() {
  const fuelType = document.getElementById('fp-type')?.value;
  const price    = parseFloat(document.getElementById('fp-price')?.value);
  const date     = document.getElementById('fp-date')?.value;
  const resDiv   = document.getElementById('fp-res');

  if (!price || price <= 0) { toast('Enter a valid price', 'err'); return; }
  if (!date) { toast('Enter the effective date', 'err'); return; }

  try {
    const res = await api('/api/fuel/prices', 'POST', {
      fuel_type:       fuelType,
      price_per_litre: price,
      effective_date:  date,
      set_by:          _user?.name || _user?.user_id || 'fleet_manager',
    });
    if (!res.success) { resDiv.innerHTML = `<div class="al aerr">${(res.errors||[]).join('; ')}</div>`; return; }
    resDiv.innerHTML = `<div class="al aok">✓ ${fuelType} price set to M${price.toFixed(4)}/L from ${date}</div>`;
    toast(`Fuel price updated: M${price.toFixed(4)}/L for ${fuelType}`, 'ok');
    document.getElementById('fp-price').value = '';
    _loadFuelPriceHistory();
  } catch(e) {
    resDiv.innerHTML = `<div class="al aerr">${e.message}</div>`;
  }
}

async function saveFuelProfile() {
  const vehicleId = document.getElementById('fpr-vehicle')?.value;
  const kpl       = parseFloat(document.getElementById('fpr-kpl')?.value);
  const tank      = parseFloat(document.getElementById('fpr-tank')?.value);
  const resDiv    = document.getElementById('fpr-res');

  if (!vehicleId)      { toast('Select a vehicle', 'err'); return; }
  if (!kpl || kpl<=0)  { toast('Enter rated km/litre', 'err'); return; }
  if (!tank|| tank<=0) { toast('Enter tank capacity', 'err'); return; }

  try {
    const res = await api(`/api/fuel/profile/${vehicleId}`, 'POST', {
      km_per_litre:         kpl,
      tank_capacity_litres: tank,
      set_by:               _user?.name || _user?.user_id || 'fleet_manager',
    });
    if (!res.success) { resDiv.innerHTML = `<div class="al aerr">${(res.errors||[]).join('; ')}</div>`; return; }
    resDiv.innerHTML = `<div class="al aok">✓ ${vehicleId}: ${kpl} km/L · ${tank}L tank</div>`;
    toast(`Fuel profile saved for ${vehicleId}`, 'ok');
  } catch(e) {
    resDiv.innerHTML = `<div class="al aerr">${e.message}</div>`;
  }
}

async function reviewFuelAnomaly(anomalyId, action) {
  try {
    const res = await api(`/api/fuel/anomalies/${anomalyId}/review`, 'POST', {
      reviewer_id: _user?.user_id || 'fleet_manager',
      action:      action,
    });
    if (!res.success) { toast((res.errors||['Failed']).join('; '), 'err'); return; }
    const labels = { dismissed:'Dismissed', confirmed_fraud:'Marked as Fraud', under_investigation:'Under Investigation' };
    toast(`${anomalyId}: ${labels[action]||action}`, 'ok');
    _loadFuelAnomalies();
  } catch(e) {
    toast(e.message, 'err');
  }
}

// ── Badge helpers ───────────────────────────────────────────────
function _badgeFuelType(type) {
  const c = {petrol:'#F59E0B',diesel:'#6366F1',electric:'#10B981',hybrid:'#06B6D4'}[type]||'#94A3B8';
  return `<span style="background:${c}22;color:${c};font-size:9.5px;font-weight:700;padding:2px 7px;border-radius:4px;text-transform:uppercase">${type||'—'}</span>`;
}
function _badgeRefillStatus(s) {
  const m = {pending_receipt:['#F59E0B','⏳ Pending Receipt'],confirmed:['#10B981','✓ Confirmed'],anomaly_flagged:['#EF4444','⚠ Anomaly']};
  const [c,l] = m[s]||['#94A3B8',s];
  return `<span style="background:${c}22;color:${c};font-size:9.5px;font-weight:700;padding:2px 7px;border-radius:4px">${l}</span>`;
}
function _badgeAnomalyType(t) {
  const m = {EARLY_REFUEL:['#F59E0B','Early Refuel'],HIGH_CONSUMPTION:['#EF4444','High Consumption'],ODOMETER_INCONSISTENCY:['#8B5CF6','Odometer Issue']};
  const [c,l] = m[t]||['#94A3B8',t];
  return `<span style="background:${c}22;color:${c};font-size:9.5px;font-weight:700;padding:2px 7px;border-radius:4px">${l}</span>`;
}
function _badgeAnomalySeverity(s) {
  const c = {high:'#EF4444',medium:'#F59E0B',low:'#10B981'}[s]||'#94A3B8';
  return `<span style="background:${c}22;color:${c};font-size:9.5px;font-weight:700;padding:2px 7px;border-radius:4px;text-transform:uppercase">${s}</span>`;
}
function _badgeAnomalyStatus(s) {
  const m = {unreviewed:['#F59E0B','Unreviewed'],dismissed:['#10B981','Dismissed'],confirmed_fraud:['#EF4444','Fraud'],under_investigation:['#8B5CF6','Investigating']};
  const [c,l] = m[s]||['#94A3B8',s];
  return `<span style="background:${c}22;color:${c};font-size:9.5px;font-weight:700;padding:2px 7px;border-radius:4px">${l}</span>`;
}
