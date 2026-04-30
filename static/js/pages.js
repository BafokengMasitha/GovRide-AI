// ══════════════════════════════════════════════════════════
// PAGE BUILDER
// ══════════════════════════════════════════════════════════
function buildPages(){
  const role=_user?.role||'employee';
  const tmr=new Date(Date.now()+86400000);
  const DT=`${tmr.getFullYear()}-${pad(tmr.getMonth()+1)}-${pad(tmr.getDate())}T09:00`;
  const hdract=$('hdract');if(hdract&&['employee','fleet_manager'].includes(role))hdract.style.display='flex';

  if(role==='fleet_manager') buildFMPages(DT);
  else if(role==='admin_manager') buildAMPages(DT);
  else if(role==='director') buildDirectorPages(DT);
  else if(role==='hr_employee') buildHrPages(DT);
  else if(role==='employee') buildEmpPages(DT);
  else if(role==='driver') buildDrvPages();
  else if(role==='standby_provider') buildSpPages();
}

function buildFMPages(DT){
  $('content').innerHTML=`
<div class="pg" id="dash">
  <div class="pghd"><div class="pgtitle">Fleet Command Center</div><div class="pgsub">Real-time overview · Kingdom of Lesotho</div></div>
  <div class="sr" id="fm-sr"></div>
  <div class="g2">
    <div class="card"><div class="chd"><div class="ctitle">Trip Status</div></div><div class="cbd" style="height:185px;display:flex;align-items:center;justify-content:center"><canvas id="ch-t" style="max-height:170px"></canvas></div></div>
    <div class="card"><div class="chd"><div class="ctitle">Fleet Health</div></div><div class="cbd" style="height:185px;display:flex;align-items:center;justify-content:center"><canvas id="ch-f" style="max-height:170px"></canvas></div></div>
  </div>
  <div class="g2">
    <div class="card">
      <div class="chd">
        <div class="ctitle">Recent Trips</div>
        <button class="btn bg bsm" onclick="nav(document.querySelector('[data-pg=trips-all]'))">All →</button>
      </div>
      <div class="cbd">
        <table style="width:100%; border-collapse: collapse;">
          <thead>
            <tr style="border-bottom:1px solid #E8EDF4;">
              <th style="padding:8px 6px; text-align:left">ID</th>
              <th style="padding:8px 6px; text-align:left">Dest</th>
              <th style="padding:8px 6px; text-align:left">District</th>
              <th style="padding:8px 6px; text-align:left">Status</th>
              <th style="padding:8px 6px; text-align:left">Report</th>
            </tr>
          </thead>
          <tbody id="fm-rec">
            <tr><td colspan="5" style="text-align:center;padding:20px">Loading trips...</td></tr>
          </tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <div class="chd">
        <div class="ctitle">Vehicle Readiness</div>
      </div>
      <div class="cbd" id="fm-ready">
        <div style="padding:16px;color:var(--slate);text-align:center">Loading vehicles...</div>
      </div>
    </div>
  </div>
</div>

<div class="pg" id="livemap">
  <div class="pghd"><div class="pgtitle">Live Map · OpenStreetMap</div><div class="pgsub">All fleet vehicles + active trips · District terrain overlays · No API key required</div></div>
  <div class="map-ctrl">
    <button class="btn bp bsm" onclick="mapShowAll()">All Vehicles</button>
    <button class="btn bg bsm" onclick="mapShowTrips()">Active Trips</button>
    <button class="btn bg bsm" onclick="mapShowDistricts()">Districts</button>
    <button class="btn bg bsm" onclick="mapFitAll()">Fit View</button>
    <button class="btn bg bsm" onclick="loadLiveMap()">↺ Refresh</button>
    <span id="live-cnt" style="font-size:11px;color:var(--slate);align-self:center;margin-left:4px"></span>
  </div>
  <div class="card mb11"><div id="map-wrap"><div id="leaflet-map"></div></div></div>
  <div class="card">
    <div class="chd"><div class="ctitle">Active Trips</div></div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Trip ID</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Destination</th>
            <th style="padding:8px 6px">District</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">GPS</th>
            <th style="padding:8px 6px">Started</th>
          </tr>
        </thead>
        <tbody id="live-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="trips-all">
  <div class="pghd"><div class="pgtitle">All Trips</div></div>
  <div class="card">
    <div class="chd">
      <select id="tf" class="fi" style="width:auto;padding:4px 8px;font-size:11px" onchange="filterTrips()">
        <option value="">All Statuses</option>
        <option value="pending">Pending</option>
        <option value="approved">Approved</option>
        <option value="allocated">Allocated</option>
        <option value="ongoing">Ongoing</option>
        <option value="arriving">Arriving</option>
        <option value="completed">Completed</option>
        <option value="cancelled">Cancelled</option>
        <option value="rejected">Rejected</option>
      </select>
      <button class="btn bp bsm" onclick="openTripModal()">+ New Trip</button>
    </div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">ID</th>
            <th style="padding:8px 6px">Employee</th>
            <th style="padding:8px 6px">Destination</th>
            <th style="padding:8px 6px">District</th>
            <th style="padding:8px 6px">Date</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Priority</th>
            <th style="padding:8px 6px">Vehicle/Driver</th>
            <th style="padding:8px 6px">TDS</th>
            <th style="padding:8px 6px">Actions</th>
          </tr>
        </thead>
        <tbody id="at-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="fm-mytrips">
  <div class="pghd"><div class="pgtitle">My Trips</div><div class="pgsub">Your personal trip requests</div></div>
  <div class="sr" id="fm-mt-sr"></div>
  <div class="card">
    <div class="chd"><div class="ctitle">My Requests</div><button class="btn bp bsm" onclick="openTripModal()">+ New Trip</button></div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">ID</th>
            <th style="padding:8px 6px">Destination</th>
            <th style="padding:8px 6px">District</th>
            <th style="padding:8px 6px">Date</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">Action</th>
          </tr>
        </thead>
        <tbody id="fm-mt-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="vehicles">
  <div class="pghd">
    <div class="pgtitle">Fleet Vehicles</div>
    <div class="pgsub">Readiness · Mileage · Status · Fleet Manager CRUD</div>
    <button class="btn bp bsm" style="margin-left:auto" onclick="openVehicleModal()">+ Add Vehicle</button>
  </div>
  <div class="sr" id="v-sr"></div>
  <div class="vgrid" id="v-grid"></div>
</div>

<div class="pg" id="drivers">
  <div class="pghd"><div class="pgtitle">Driver Management</div><div class="pgsub">Biweekly hours · EU 60h/14-day limit · Status toggle</div></div>
  <div class="sr" id="d-sr"></div>
  <div class="dgrid" id="d-grid"></div>
</div>

<div class="pg" id="maintenance">
  <div class="pghd"><div class="pgtitle">Maintenance Scheduling</div><div class="pgsub">Auto-lock at 10,000km · Safety inspections</div></div>
  <div class="g2 mb11">
    <div class="card"><div class="chd"><div class="ctitle">Vehicle Status</div><button class="btn bp bsm" onclick="runHC()">Run Check</button></div><div class="cbd" id="maint-v"></div></div>
    <div class="card"><div class="chd"><div class="ctitle">Driver Wellbeing</div></div><div class="cbd" id="maint-d"></div></div>
  </div>
  <div class="card mb11">
    <div class="chd"><div class="ctitle">Open Tasks</div></div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Task ID</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">Type</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">KM</th>
            <th style="padding:8px 6px">Created</th>
            <th style="padding:8px 6px">Action</th>
          </tr>
        </thead>
        <tbody id="mt-tb"></tbody>
      </table>
    </div>
  </div>
  <div class="card">
    <div class="chd"><div class="ctitle">Record Service</div></div>
    <div class="cbd">
      <div class="irow"><div class="fg"><label>Vehicle</label><select class="fi" id="svc-v"><option value="V001">V001 — A 123-001 (Sedan)</option><option value="V002">V002 — A 456-002 (4x4)</option><option value="V003">V003 — A 789-003 (SUV)</option><option value="V004">V004 — A 321-004 (Minibus)</option></select></div><button class="btn bp" onclick="recordSvc()">Record Service</button></div>
      <div id="svc-res" style="margin-top:8px"></div>
    </div>
  </div>
</div>

<div class="pg" id="standby">
  <div class="pghd"><div class="pgtitle">Standby Providers</div><div class="pgsub">Private Basotho vehicles · Activated when fleet insufficient</div></div>
  <div class="card mb11">
    <div class="chd"><div class="ctitle">Provider Rankings</div><div class="cacts"><input class="fi" id="prov-tid" placeholder="Trip ID" style="width:110px;padding:4px 8px;font-size:11.5px"><button class="btn bp bsm" onclick="loadProviders()">Get Rankings</button></div></div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Rank</th>
            <th style="padding:8px 6px">Provider</th>
            <th style="padding:8px 6px">Driver</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">Reliability</th>
            <th style="padding:8px 6px">Match</th>
            <th style="padding:8px 6px">Score</th>
          </tr>
        </thead>
        <tbody id="prov-tb"><tr class="er"><td colspan="7">Enter a Trip ID above</td></tr></tbody>
      </table>
    </div>
  </div>
  <div class="card">
    <div class="chd"><div class="ctitle">Disruption Handler</div></div>
    <div class="cbd">
      <div class="irow"><div class="fg"><label>Trip ID</label><input class="fi" id="dis-tid" placeholder="TR-XXXXXX"></div><div class="fg"><label>Type</label><select class="fi" id="dis-type"><option value="vehicle_breakdown">Vehicle Breakdown</option><option value="driver_emergency">Driver Emergency</option><option value="trip_cancellation">Trip Cancellation</option><option value="employee_no_show">Employee No-Show</option><option value="route_blocked">Route Blocked</option><option value="vehicle_recalled">Vehicle Recalled</option></select></div><button class="btn berr" id="dis-btn" onclick="reportDis()">Report</button></div>
      <div id="dis-res" style="margin-top:8px"></div>
    </div>
  </div>
</div>

<div class="pg" id="reports">
  <div class="pghd"><div class="pgtitle">Trip Reports</div><div class="pgsub">PDF with OSM route map · Distance from odometer or district estimate</div></div>
  <div class="card mb11"><div class="chd"><div class="ctitle">Generate Report</div></div><div class="cbd">
    <div class="irow"><div class="fg"><label>Trip ID</label><input class="fi" id="rpt-tid" placeholder="TR-XXXXXX"></div><button class="btn bp" onclick="generateReport()">Generate & Download PDF</button></div>
    <div id="rpt-res" style="margin-top:8px"></div>
  </div></div>
  <div class="card">
    <div class="chd"><div class="ctitle">Generated Reports</div><button class="btn bg bsm" onclick="loadReports()">↺</button></div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead><tr><th style="padding:8px 6px">Trip ID</th><th style="padding:8px 6px">Download</th></tr></thead>
        <tbody id="rpt-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="billing">
  <div class="pghd"><div class="pgtitle">Billing</div><div class="pgsub">CPK billing · Smart distance: odometer → GPS track → district estimate</div></div>
  <div class="sr" id="bl-sr"></div>
  <div class="g2 mb11">
    <div class="card"><div class="chd"><div class="ctitle">Process Billing</div></div><div class="cbd">
      <div class="fgrid">
        <div class="fg"><label>Trip ID</label><input class="fi" id="b-trip" placeholder="TR-XXXXXX"></div>
        <div class="fg"><label>Ministry</label><select class="fi" id="b-min"><option value="M001">M001 — Health</option><option value="M002">M002 — Education</option><option value="M003">M003 — Finance</option><option value="M004">M004 — Tourism</option></select></div>
        <div class="fg"><label>Vehicle ID</label><input class="fi" id="b-vid" placeholder="V001"></div>
        <div class="fg"><label>Type</label><select class="fi" id="b-vt"><option value="sedan">Sedan</option><option value="suv">SUV</option><option value="4x4">4x4</option><option value="minibus">Minibus</option></select></div>
        <div class="fg"><label>Driver ID</label><input class="fi" id="b-did" placeholder="D001"></div>
        <div class="fg"><label>Start KM</label><input class="fi" type="number" id="b-sk" placeholder="12000"></div>
        <div class="fg"><label>End KM</label><input class="fi" type="number" id="b-ek" placeholder="12150"></div>
        <div class="fg"><label>Pickup District</label><select class="fi" id="b-pd"></select></div>
        <div class="fg"><label>Dest District</label><select class="fi" id="b-dd"></select></div>
        <div class="fchk"><input type="checkbox" id="b-prv"><label>Private Provider Trip</label></div>
      </div>
      <div id="bl-est" style="margin-top:8px"></div>
      <div id="bl-res" style="margin-top:6px"></div>
      <button class="btn bp" style="width:100%;margin-top:8px;justify-content:center" onclick="processBill()">Calculate & Save →</button>
    </div></div>
    <div class="card"><div class="chd"><div class="ctitle">CPK Rate Table</div><div class="csub">LSL per km</div></div><div class="cbd" id="rate-p"></div></div>
  </div>
  <div class="card">
    <div class="chd"><div class="ctitle">All Billing Records</div></div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Bill ID</th>
            <th style="padding:8px 6px">Trip</th>
            <th style="padding:8px 6px">Ministry</th>
            <th style="padding:8px 6px">District Route</th>
            <th style="padding:8px 6px">Distance</th>
            <th style="padding:8px 6px">Method</th>
            <th style="padding:8px 6px">Cost (LSL)</th>
            <th style="padding:8px 6px">Type</th>
            <th style="padding:8px 6px">Date</th>
            <th style="padding:8px 6px">Report</th>
          </tr>
        </thead>
        <tbody id="bl-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="ai">
  <div class="pghd">
    <div class="pgtitle">AI Intelligence</div>
    <div class="pgsub">Demand forecasting · Shortage warnings · Fuel anomaly detection</div>
    <button class="btn bp bsm" onclick="aiRunCheck()" style="margin-left:auto">▶ Run Check</button>
  </div>
  <div class="card mb11" id="ai-health-card">
    <div class="chd"><div class="ctitle">Model Status</div><button class="btn bg bsm" onclick="loadAIHealth()">↺ Refresh</button></div>
    <div class="cbd" id="ai-health-body" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;padding:4px 0"></div>
  </div>
  <div class="card mb11" id="ai-shortage-card">
    <div class="chd">
      <div><div class="ctitle">Shortage Warnings</div><div class="csub">Based on latest forecast — Sm = (D + 1.96σ) − Cg</div></div>
      <button class="btn berr bsm" id="ai-activate-btn" style="display:none" onclick="aiActivateStandby()">Activate Standby</button>
    </div>
    <div id="ai-shortage-body"><div style="color:var(--slate);font-size:12px;padding:12px 0">Run a check to see shortage predictions.</div></div>
  </div>
  <div class="card mb11">
    <div class="chd"><div><div class="ctitle">7-Day Demand Forecast</div><div class="csub" id="ai-fc-meta"></div></div><button class="btn bg bsm" onclick="loadAIDemandChart()">↺ Refresh</button></div>
    <div class="cbd" style="height:200px;display:flex;align-items:center;justify-content:center"><canvas id="ai-fc-chart" style="max-height:190px"></canvas></div>
  </div>
  <div class="card mb11">
    <div class="chd"><div><div class="ctitle">Fuel Anomaly Checker</div><div class="csub">Manual trip check — E_fuel = Dist × Rate × (1 + α·TDS)</div></div></div>
    <div class="cbd">
      <div class="fgrid">
        <div class="fg"><label>Trip ID</label><input class="fi" id="fa-tid" placeholder="TR-XXXXXX"></div>
        <div class="fg"><label>Vehicle ID</label><input class="fi" id="fa-vid" placeholder="VH-001"></div>
        <div class="fg"><label>Vehicle Type</label><select class="fi" id="fa-vt"><option value="sedan">Sedan</option><option value="suv">SUV</option><option value="4x4">4x4</option><option value="minibus">Minibus</option></select></div>
        <div class="fg"><label>Distance (km)</label><input class="fi" type="number" id="fa-di" placeholder="120"></div>
        <div class="fg"><label>Terrain Score (0–1)</label><input class="fi" type="number" id="fa-td" placeholder="0.3" step="0.01" min="0" max="1"></div>
        <div class="fg"><label>Trip Cost (LSL)</label><input class="fi" type="number" id="fa-cost" placeholder="850"></div>
        <div class="fg"><label>Rate per km (LSL)</label><input class="fi" type="number" id="fa-rate" placeholder="7.5" step="0.1"></div>
      </div>
      <button class="btn bp" style="margin-top:9px" onclick="runAnomalyCheck()">Analyze Trip →</button>
      <div id="fa-res" style="margin-top:8px"></div>
    </div>
  </div>
  <div class="card">
    <div class="chd">
      <div class="ctitle">Flagged Anomalies</div>
      <div class="cacts">
        <span id="ai-pending-badge" style="font-size:10px;color:var(--warn);font-weight:700"></span>
        <button class="btn bg bsm" onclick="loadAI()">↺ Refresh</button>
      </div>
    </div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Trip</th>
            <th style="padding:8px 6px">Z-Score</th>
            <th style="padding:8px 6px">Severity</th>
            <th style="padding:8px 6px">Expected</th>
            <th style="padding:8px 6px">Actual</th>
            <th style="padding:8px 6px">Disc%</th>
            <th style="padding:8px 6px">Detected</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Actions</th>
          </tr>
        </thead>
        <tbody id="an-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="notifications">
  <div class="pghd">
    <div class="pgtitle">Notifications</div>
    <div class="pgsub">In-app notifications from the fleet management system</div>
  </div>
  <div class="card">
    <div class="chd">
      <div class="ctitle">Inbox</div>
      <div class="cacts">
        <button class="btn bg bsm" onclick="markAllRead()">Mark all read</button>
        <button class="btn bg bsm" onclick="loadNotifications()">↺ Refresh</button>
      </div>
    </div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px"></th>
            <th style="padding:8px 6px">Type</th>
            <th style="padding:8px 6px">Message</th>
            <th style="padding:8px 6px">Trip</th>
            <th style="padding:8px 6px">Time</th>
            <th style="padding:8px 6px">Action</th>
          </tr>
        </thead>
        <tbody id="notif-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="dbview">
  <div class="pghd"><div class="pgtitle">Database</div><div class="pgsub">PostgreSQL schema · SQLite dev mode</div></div>
  <div class="card mb11"><div class="chd"><div class="ctitle">Connection Status</div><button class="btn bp bsm" onclick="loadDB()">Check</button></div><div class="cbd" id="db-stat"></div></div>
  <div class="card"><div class="chd"><div class="ctitle">Initialize</div></div><div class="cbd">
    <p style="font-size:11.5px;color:var(--slate);margin-bottom:10px">Creates all 15 PostgreSQL tables and seeds default ministry data. Safe to run multiple times.</p>
    <button class="btn bp" onclick="initDB()">Initialize Database</button>
    <div id="db-init-res" style="margin-top:8px"></div>
  </div></div>
</div>

<div class="mbg" id="mapprove">
  <div class="modal" style="width:440px">
    <div class="mhd"><span class="mttl">Trip Approval</span><button class="mx" onclick="cm('mapprove')"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg></button></div>
    <input type="hidden" id="ma-tid">
    <div class="cbd">
      <div style="margin-bottom:13px">
        <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;color:var(--slate);margin-bottom:5px">Trip Details</div>
        <div id="ma-info" style="font-size:13px;font-weight:600"></div>
      </div>
      <div class="fg" id="ma-reason-wrap" style="display:none;margin-bottom:0">
        <label>Rejection reason <span style="font-weight:400;color:var(--slate)">(optional)</span></label>
        <input class="fi" id="ma-reason" placeholder="Will be shown to the employee">
      </div>
    </div>
    <div class="mft">
      <button class="btn bg" onclick="cm('mapprove')">Cancel</button>
      <button class="btn berr" onclick="submitApprove(false)">✗ Reject</button>
      <button class="btn bok" onclick="submitApprove(true)">✓ Approve</button>
    </div>
  </div>
</div>

<div class="mbg" id="mvehicle">
  <div class="modal" style="width:480px">
    <div class="mhd">
      <span class="mttl" id="mvehicle-title">Edit Vehicle</span>
      <button class="mx" onclick="cm('mvehicle')"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg></button>
    </div>
    <input type="hidden" id="mv-id">
    <div class="cbd">
      <div class="fgrid">
        <div class="fg fc2"><label>Registration Number ★</label><input class="fi" id="mv-reg" placeholder="e.g. LES-GOV-001"></div>
        <div class="fg"><label>Type</label>
          <select class="fi" id="mv-vt">
            <option value="sedan">Sedan</option>
            <option value="suv">SUV</option>
            <option value="4x4">4x4</option>
            <option value="minibus">Minibus</option>
            <option value="truck">Truck</option>
          </select>
        </div>
        <div class="fg"><label>Fuel</label>
          <select class="fi" id="mv-ft">
            <option value="petrol">Petrol</option>
            <option value="diesel">Diesel</option>
            <option value="electric">Electric</option>
            <option value="hybrid">Hybrid</option>
          </select>
        </div>
        <div class="fg"><label>Capacity (pax)</label><input class="fi" type="number" id="mv-cap" min="1" max="60" value="4"></div>
        <div class="fg"><label>Odometer (km)</label><input class="fi" type="number" id="mv-odo" min="0" value="0"></div>
        <div class="fg"><label>Last Service (km)</label><input class="fi" type="number" id="mv-lso" min="0" value="0"></div>
        <div class="fg"><label>Status</label>
          <select class="fi" id="mv-st">
            <option value="available">Available</option>
            <option value="maintenance">Maintenance</option>
            <option value="on_trip">On Trip</option>
          </select>
        </div>
        <div class="fg"><label>Location</label><input class="fi" id="mv-loc" placeholder="e.g. Maseru Depot"></div>
        <div class="fg"><label>Manufacture Date</label><input class="fi" type="date" id="mv-mfg"></div>
        <div class="fg"><label>Last Service Date</label><input class="fi" type="date" id="mv-lsd"></div>
        <div class="fg fc2"><label>Notes</label><input class="fi" id="mv-notes" placeholder="Optional notes"></div>
        <div class="fg fc2"><div class="fchk"><input type="checkbox" id="mv-deluxe"><label>Deluxe vehicle (Category A employees)</label></div></div>
      </div>
    </div>
    <div class="mft">
      <button class="btn berr" id="mv-delete" style="display:none" onclick="deleteVehicleConfirm()">🗑 Remove</button>
      <button class="btn bg" onclick="cm('mvehicle')">Cancel</button>
      <button class="btn bp" id="mv-submit" onclick="submitVehicleModal()">Save Changes →</button>
    </div>
  </div>
</div>
<div class="pg" id="fm-fuel">
  <div class="pghd">
    <div class="pgtitle">Fuel Reports</div>
    <div class="pgsub">All vehicle refuelling records · Receipt status · Anomalies · Price & profile management</div>
  </div>

  <!-- Summary stats -->
  <div class="sr" id="fm-fuel-sr"></div>

  <!-- Filter bar -->
  <div class="card mb11">
    <div class="chd" style="flex-wrap:wrap;gap:8px">
      <div class="ctitle">Filter Refills</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <select class="fi" id="fm-fuel-filter-status" style="width:auto;padding:4px 8px;font-size:11px" onchange="filterFMFuel()">
          <option value="">All Statuses</option>
          <option value="pending_receipt">⏳ Pending Receipt</option>
          <option value="confirmed">✓ Confirmed</option>
          <option value="anomaly_flagged">⚠ Anomaly Flagged</option>
        </select>
        <select class="fi" id="fm-fuel-filter-type" style="width:auto;padding:4px 8px;font-size:11px" onchange="filterFMFuel()">
          <option value="">All Fuel Types</option>
          <option value="petrol">Petrol</option>
          <option value="diesel">Diesel</option>
        </select>
        <button class="btn bg bsm" onclick="loadFMFuel()">↺ Refresh</button>
      </div>
    </div>
  </div>

  <!-- Refill records — the main report -->
  <div class="card mb11">
    <div class="chd">
      <div><div class="ctitle">All Refill Records</div><div class="csub">Every refuel logged by drivers — click receipt to view proof of payment</div></div>
    </div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;" id="fm-fuel-table">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Refill ID</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">Driver</th>
            <th style="padding:8px 6px">Station</th>
            <th style="padding:8px 6px">Fuel</th>
            <th style="padding:8px 6px">Gauge Before</th>
            <th style="padding:8px 6px">Litres</th>
            <th style="padding:8px 6px">Cost (LSL)</th>
            <th style="padding:8px 6px">Odometer km</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Date</th>
            <th style="padding:8px 6px">Receipt</th>
          </tr>
        </thead>
        <tbody id="fm-fuel-tb">
          <tr><td colspan="12"><div class="al aw" style="margin:16px">Loading…</div></td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Anomalies -->
  <div class="card mb11">
    <div class="chd">
      <div><div class="ctitle">⚠ Fuel Anomalies</div><div class="csub">Early refuel · High consumption · Odometer inconsistency</div></div>
    </div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Anomaly ID</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">Driver</th>
            <th style="padding:8px 6px">Type</th>
            <th style="padding:8px 6px">Severity</th>
            <th style="padding:8px 6px">What happened</th>
            <th style="padding:8px 6px">Expected</th>
            <th style="padding:8px 6px">Actual</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Detected</th>
            <th style="padding:8px 6px">Actions</th>
          </tr>
        </thead>
        <tbody id="fm-fuel-anom-tb">
          <tr><td colspan="11"><div class="al aok" style="margin:16px">✓ No anomalies yet</div></td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Fuel price management + vehicle profiles side by side -->
  <div class="g2 mb11">
    <div class="card">
      <div class="chd"><div class="ctitle">Update Fuel Price</div><div class="csub">Date-stamped — past costs are preserved accurately</div></div>
      <div class="cbd">
        <div class="fgrid">
          <div class="fg">
            <label>Fuel Type</label>
            <select class="fi" id="fp-type">
              <option value="petrol">Petrol</option>
              <option value="diesel">Diesel</option>
            </select>
          </div>
          <div class="fg">
            <label>New Price per Litre (LSL)</label>
            <input class="fi" type="number" id="fp-price" placeholder="e.g. 14.95" step="0.01" min="0">
          </div>
          <div class="fg fc2">
            <label>Effective From (date)</label>
            <input class="fi" type="date" id="fp-date">
          </div>
        </div>
        <div id="fp-res" style="margin-top:8px"></div>
        <button class="btn bp" style="margin-top:10px" onclick="saveFuelPrice()">Save Price Change →</button>
      </div>
    </div>

    <div class="card">
      <div class="chd"><div class="ctitle">Vehicle Fuel Profile</div><div class="csub">Rated efficiency and tank size — used for anomaly detection</div></div>
      <div class="cbd">
        <div class="fgrid">
          <div class="fg fc2">
            <label>Vehicle</label>
            <select class="fi" id="fpr-vehicle"><option value="">Loading…</option></select>
          </div>
          <div class="fg">
            <label>Rated km per Litre</label>
            <input class="fi" type="number" id="fpr-kpl" placeholder="e.g. 12.0" step="0.1" min="0">
          </div>
          <div class="fg">
            <label>Tank Capacity (Litres)</label>
            <input class="fi" type="number" id="fpr-tank" placeholder="e.g. 55" step="1" min="0">
          </div>
        </div>
        <div id="fpr-res" style="margin-top:8px"></div>
        <button class="btn bp" style="margin-top:10px" onclick="saveFuelProfile()">Save Vehicle Profile →</button>
      </div>
    </div>
  </div>

  <!-- Price history -->
  <div class="card">
    <div class="chd"><div class="ctitle">Fuel Price History</div><div class="csub">All price changes with effective dates</div></div>
    <div class="cbd">
      <table style="width:100%;border-collapse:collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Fuel Type</th>
            <th style="padding:8px 6px">Price / Litre</th>
            <th style="padding:8px 6px">Effective Date</th>
            <th style="padding:8px 6px">Set By</th>
            <th style="padding:8px 6px">Recorded At</th>
          </tr>
        </thead>
        <tbody id="fm-fuel-price-tb">
          <tr><td colspan="5"><div class="al aw" style="margin:12px">Loading…</div></td></tr>
        </tbody>
      </table>
    </div>
  </div>
</div>`;

  
  // Wire billing district selects
  setTimeout(()=>{ ['b-pd','b-dd'].forEach(id=>{const el=$(id);if(el)el.innerHTML=districtSelect();}); }, 100);
  
  // Call loadFMDash after DOM is fully painted
  if(_user?.role === 'fleet_manager') {
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if(typeof loadFMDash === 'function') {
          loadFMDash();
        }
      });
    });
  }

  setTimeout(()=>{
      const sel = $('fpr-vehicle');
      if(sel && window._vehCache) {
        sel.innerHTML = Object.values(window._vehCache).map(v =>
          `<option value="${v.vehicle_id}">${v.registration_number} — ${v.vehicle_type}</option>`
        ).join('');
      }
    }, 500);
  }

function buildAMPages(DT){
  $('content').innerHTML=`
<div class="pg" id="am-dash">
  <div class="pghd"><div class="pgtitle">Ministry Dashboard</div><div class="pgsub">Ministry ${_user?.ministry_id||'—'} · Trips pending your approval</div></div>
  <div class="sr" id="am-sr"></div>
  <div class="g2 mb11">
    <div class="card">
      <div class="chd"><div class="ctitle">Pending Approval</div></div>
      <div class="cbd">
        <table style="width:100%; border-collapse: collapse;">
          <thead>
            <tr style="border-bottom:1px solid #E8EDF4;">
              <th style="padding:8px 6px; text-align:left">ID</th>
              <th style="padding:8px 6px; text-align:left">Employee</th>
              <th style="padding:8px 6px; text-align:left">Destination</th>
              <th style="padding:8px 6px; text-align:left">District</th>
              <th style="padding:8px 6px; text-align:left">Date</th>
              <th style="padding:8px 6px; text-align:left">Actions</th>
            </tr>
          </thead>
          <tbody id="am-pend">
            <tr><td colspan="6" style="text-align:center;padding:20px">Loading pending approvals...</td></tr>
          </tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <div class="chd"><div class="ctitle">Elevation Tokens</div></div>
      <div class="cbd" id="am-elev-panel">
        <div style="padding:16px;text-align:center;color:var(--slate)">Loading token status...</div>
      </div>
    </div>
  </div>
</div>

<div class="pg" id="am-mytrips">
  <div class="pghd"><div class="pgtitle">My Trips</div><div class="pgsub">Your personal trip requests</div></div>
  <div class="sr" id="am-mt-sr"></div>
  <div class="card">
    <div class="chd"><div class="ctitle">My Requests</div><button class="btn bp bsm" onclick="openTripModal()">+ New Trip</button></div>
    <div class="cbd">
      <table style="width:100%; border-collapse: collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">ID</th>
            <th style="padding:8px 6px">Destination</th>
            <th style="padding:8px 6px">District</th>
            <th style="padding:8px 6px">Date</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">Action</th>
          </tr>
        </thead>
        <tbody id="am-mt-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="am-budget">
  <div class="pghd"><div class="pgtitle">Spending & Budget</div><div class="pgsub">Track ministry transport expenditure against budget</div></div>
  <div class="sr" id="bgt-sr"></div>
  <div class="g2 mb11">
    <div class="card"><div class="chd"><div class="ctitle">Budget Utilisation</div><button class="btn bp bsm" onclick="openBudgetModal()">Set Budget</button></div><div class="cbd" id="bgt-util"></div></div>
    <div class="card"><div class="chd"><div class="ctitle">Monthly Spend</div></div><div class="cbd" style="height:200px"><canvas id="ch-spend"></canvas></div></div>
  </div>
  <div class="card"><div class="chd"><div class="ctitle">Billing Records</div></div><div class="cbd"><table style="width:100%"><thead><tr><th>Bill ID</th><th>Trip</th><th>District Route</th><th>Distance</th><th>Cost (LSL)</th><th>Type</th><th>Date</th><th>Report</th></tr></thead><tbody id="am-bl-tb"></tbody></table></div></div>
</div>

<div class="pg" id="am-routine">
  <div class="pghd"><div class="pgtitle">Routine Trips</div><div class="pgsub">Pre-approved trip templates — employees skip admin approval and go straight to fleet allocation</div></div>
  <div class="card mb11">
    <div class="chd"><div class="ctitle">Active Templates</div><button class="btn bpu bsm" onclick="openCreateRoutineModal()">★ Create Template</button></div>
    <div id="am-routine-list" style="padding:11px"></div>
  </div>
</div>

<div class="pg" id="am-trips">
  <div class="pghd"><div class="pgtitle">Ministry Trips</div><div class="pgsub">All trips from Ministry ${_user?.ministry_id||'—'}</div></div>
  <div class="card"><div class="chd"><div class="ctitle">Trip History</div></div><div class="cbd"><table style="width:100%"><thead><tr><th>ID</th><th>Employee</th><th>Destination</th><th>District</th><th>Date</th><th>Status</th><th>Routine</th><th>Report</th><th>Actions</th></tr></thead><tbody id="am-tr-tb"></tbody></table></div></div>
</div>

<div class="pg" id="am-elev">
  <div class="pghd"><div class="pgtitle">Priority Elevation</div><div class="pgsub">3 tokens/biweekly · Applies +0.3 priority boost</div></div>
  <div class="g2">
    <div class="card"><div class="chd"><div class="ctitle">Request Elevation</div></div><div class="cbd">
      <div class="fg" style="margin-bottom:9px"><label>Trip ID</label><input class="fi" id="el-tid" placeholder="TR-XXXXXX"></div>
      <button class="btn bp" style="width:100%;justify-content:center" onclick="reqElevation()">Apply Token →</button>
      <div id="el-res" style="margin-top:8px"></div>
    </div></div>
    <div class="card"><div class="chd"><div class="ctitle">Token Status</div></div><div class="cbd" id="el-panel"></div></div>
  </div>
</div>

<div class="pg" id="notifications">
  <div class="pghd">
    <div class="pgtitle">Notifications</div>
    <div class="pgsub">In-app notifications from the fleet management system</div>
  </div>
  <div class="card">
    <div class="chd">
      <div class="ctitle">Inbox</div>
      <div class="cacts">
        <button class="btn bg bsm" onclick="markAllRead()">Mark all read</button>
        <button class="btn bg bsm" onclick="loadNotifications()">↺ Refresh</button>
      </div>
    </div>
    <div class="cbd">
      <table style="width:100%"><thead><tr><th></th><th>Type</th><th>Message</th><th>Trip</th><th>Time</th><th>Action</th></tr></thead><tbody id="notif-tb"></tbody></table>
    </div>
  </div>
</div>

<div class="pg" id="am-reports">
  <div class="pghd"><div class="pgtitle">Trip Reports</div></div>
  <div class="card mb11"><div class="chd"><div class="ctitle">Generate Report</div></div><div class="cbd">
    <div class="irow"><div class="fg"><label>Trip ID</label><input class="fi" id="am-rpt-tid" placeholder="TR-XXXXXX"></div><button class="btn bp" onclick="amGenerateReport()">Generate & Download PDF</button></div>
    <div id="am-rpt-res" style="margin-top:8px"></div>
  </div></div>
  <div class="card"><div class="chd"><div class="ctitle">Ministry Reports</div></div><div class="cbd"><table style="width:100%"><thead><tr><th>Trip ID</th><th>Destination</th><th>District</th><th>Status</th><th>Completed</th><th>Report</th></tr></thead><tbody id="am-rpt-tb"></tbody></table></div></div>
</div>

<div class="pg" id="am-ai">
  <div class="pghd">
    <div class="pgtitle">AI Intelligence</div>
    <div class="pgsub" id="am-ai-sub">Ministry demand forecast &amp; anomaly overview</div>
  </div>
  <div id="am-ai-banner" style="display:none;margin-bottom:11px"></div>
  <div class="sr" id="am-ai-sr" style="margin-bottom:11px"></div>
  <div class="card mb11">
    <div class="chd">
      <div><div class="ctitle">Demand Forecast — Upcoming Shortages</div><div class="csub" id="am-fc-meta"></div></div>
      <div class="cacts">
        <button class="btn bp bsm" id="am-accept-btn" onclick="amAcceptForecast()" style="display:none">✓ Accept Forecast</button>
        <button class="btn bg bsm" id="am-reject-btn" onclick="amRejectForecast()" style="display:none">✗ Reject</button>
        <button class="btn bg bsm" onclick="loadAMai()">↺ Refresh</button>
      </div>
    </div>
    <div id="am-shortage-body"><div style="color:var(--slate);font-size:12px;padding:10px 0">Loading forecast…</div></div>
  </div>
  <div class="g2 mb11">
    <div class="card"><div class="chd"><div class="ctitle">Anomaly Summary</div></div><div class="cbd" id="am-anom-sum"></div></div>
    <div class="card"><div class="chd"><div class="ctitle">Model Info</div></div><div class="cbd" id="am-model-info"></div></div>
  </div>
  <div class="card">
    <div class="chd"><div class="ctitle">Recent Flagged Trips</div></div>
    <div class="cbd"><table style="width:100%"><thead><tr><th>Trip</th><th>Z-Score</th><th>Severity</th><th>Disc%</th><th>Detected</th><th>Status</th></tr></thead><tbody id="am-anom-tb"></tbody></table></div>
  </div>
</div>

<div class="mbg" id="mapprove">
  <div class="modal" style="width:440px">
    <div class="mhd"><span class="mttl">Trip Approval</span><button class="mx" onclick="cm('mapprove')"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg></button></div>
    <input type="hidden" id="ma-tid">
    <div class="cbd">
      <div style="margin-bottom:13px">
        <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;color:var(--slate);margin-bottom:5px">Trip Details</div>
        <div id="ma-info" style="font-size:13px;font-weight:600"></div>
      </div>
      <div class="fg" id="ma-reason-wrap" style="display:none;margin-bottom:0">
        <label>Rejection reason <span style="font-weight:400;color:var(--slate)">(optional)</span></label>
        <input class="fi" id="ma-reason" placeholder="Will be shown to the employee">
      </div>
    </div>
    <div class="mft">
      <button class="btn bg" onclick="cm('mapprove')">Cancel</button>
      <button class="btn berr" onclick="submitApprove(false)">✗ Reject</button>
      <button class="btn bok" onclick="submitApprove(true)">✓ Approve</button>
    </div>
  </div>
</div>`;
  
  // Call loadAMDash after DOM is fully painted
  if(_user?.role === 'admin_manager') {
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if(typeof loadAMDash === 'function') {
          loadAMDash();
        }
      });
    });
  }
}

// SINGLE buildEmpPages function
function buildEmpPages(DT){
  $('content').innerHTML=`
<div class="pg" id="emp-dash">
  <div class="pghd"><div class="pgtitle">My Dashboard</div><div class="pgsub">Welcome, ${_user?.name||''}. Your trip requests and active transport.</div></div>
  <div class="sr" id="ep-sr"></div>
  <div class="card mb11">
    <div class="chd"><div class="ctitle">Recent Trips</div><button class="btn bg bsm" onclick="nav(document.querySelector('[data-pg=my-trips]'))">All →</button></div>
    <div class="tw">
      <table>
        <thead>
          <tr><th>ID</th><th>Destination</th><th>District</th><th>Date</th><th>Status</th><th>Action</th></tr>
        </thead>
        <tbody id="ep-tb"></tbody>
      </table>
    </div>
  </div>
  <div class="card"><div class="chd"><div class="ctitle">Quick Actions</div></div><div class="cbd"><div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn bp" onclick="openTripModal()">+ New Trip Request</button><button class="btn bpu" onclick="nav(document.querySelector('[data-pg=routine-trips]'))">★ Use Routine Trip</button></div></div></div>
</div>

<div class="pg" id="routine-trips">
  <div class="pghd"><div class="pgtitle">Routine Trips</div><div class="pgsub">Pre-approved templates — submit and go straight to fleet allocation, no admin approval needed</div></div>
  <div class="al apu mb11">★ These trips are <b>pre-approved by your Admin Manager</b>. Once submitted, the fleet management system immediately assigns a vehicle and driver.</div>
  <div id="routine-list"></div>
</div>

<div class="pg" id="my-trips">
  <div class="pghd"><div class="pgtitle">My Trips</div></div>
  <div class="card">
    <div class="chd"><div class="ctitle">All My Requests</div><button class="btn bp bsm" onclick="openTripModal()">+ New Trip</button></div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead>
          <tr><th>ID</th><th>Destination</th><th>District</th><th>Date</th><th>Status</th><th>Routine</th><th>Vehicle</th><th>Action</th></tr>
        </thead>
        <tbody id="mt-tb2"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="notifications">
  <div class="pghd">
    <div class="pgtitle">Notifications</div>
    <div class="pgsub">In-app notifications from the fleet management system</div>
  </div>
  <div class="card">
    <div class="chd">
      <div class="ctitle">Inbox</div>
      <div class="cacts">
        <button class="btn bg bsm" onclick="markAllRead()">Mark all read</button>
        <button class="btn bg bsm" onclick="loadNotifications()">↺ Refresh</button>
      </div>
    </div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead>
          <tr><th></th><th>Type</th><th>Message</th><th>Trip</th><th>Time</th><th>Action</th></tr>
        </thead>
        <tbody id="notif-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="hr-users">
  <div class="pghd"><div class="pgtitle">User Management</div><div class="pgsub">Add, edit and manage all system users</div></div>
  <div class="sr" id="hr-sr"></div>
  <div class="g2 mb11">
    <div class="card">
      <div class="chd"><div class="ctitle">Add New User</div></div>
      <div class="cbd">
        <div class="fgrid">
          <div class="fg"><label>Full Name ★</label><input class="fi" id="hr-name" placeholder="e.g. Nthabiseng Mokoena"></div>
          <div class="fg"><label>Email ★</label><input class="fi" id="hr-email" type="email" placeholder="user@gov.ls"></div>
          <div class="fg"><label>Password ★</label><input class="fi" id="hr-pwd" type="password" placeholder="Min 6 characters"></div>
          <div class="fg"><label>Role ★</label>
            <select class="fi" id="hr-role" onchange="onHrRoleChange()">
              <option value="employee">Employee</option>
              <option value="hr_employee">HR Employee</option>
              <option value="admin_manager">Admin Manager</option>
              <option value="fleet_manager">Fleet Manager</option>
              <option value="driver">Driver</option>
              <option value="standby_provider">Standby Provider</option>
            </select>
          </div>
          <div class="fg" id="hr-fg-category"><label>Category</label>
            <select class="fi" id="hr-category">
              <option value="C">C — General Staff</option>
              <option value="B">B — Middle Management</option>
              <option value="A">A — Senior Official (Deluxe vehicles)</option>
            </select>
          </div>
          <div class="fg" id="hr-fg-licence" style="display:none"><label>Licence Number</label><input class="fi" id="hr-licence" placeholder="LS-DRV-XXX"></div>
          <div class="fg" id="hr-fg-provname" style="display:none"><label>Provider/Company Name</label><input class="fi" id="hr-provname" placeholder="e.g. Maseru Express Transport"></div>
          <div class="fg" id="hr-fg-vtype" style="display:none"><label>Vehicle Type</label>
            <select class="fi" id="hr-vtype">
              <option value="sedan">Sedan</option>
              <option value="suv">SUV</option>
              <option value="4x4">4x4</option>
              <option value="minibus">Minibus</option>
            </select>
          </div>
          <div class="fg" id="hr-fg-phone"><label>Phone</label><input class="fi" id="hr-phone" placeholder="+26650000000"></div>
        </div>
        <div id="hr-add-res" style="margin-top:8px"></div>
        <div style="margin-top:10px"><button id="hr-add-btn" class="btn bp" onclick="hrAddUser()">+ Add User</button></div>
      </div>
    </div>
    <div class="card">
      <div class="chd"><div class="ctitle">Filter Users</div></div>
      <div class="cbd">
        <div class="fgrid">
          <div class="fg"><label>Search</label><input class="fi" id="hr-search" placeholder="Name or email…" oninput="hrFilterUsers()"></div>
          <div class="fg"><label>Role</label>
            <select class="fi" id="hr-filter-role" onchange="hrFilterUsers()">
              <option value="">All Roles</option>
              <option value="employee">Employee</option>
              <option value="hr_employee">HR Employee</option>
              <option value="admin_manager">Admin Manager</option>
              <option value="fleet_manager">Fleet Manager</option>
              <option value="driver">Driver</option>
              <option value="standby_provider">Standby Provider</option>
            </select>
          </div>
        </div>
      </div>
    </div>
  </div>
  <div class="card">
    <div class="chd"><div class="ctitle">All Users</div><button class="btn bg bsm" onclick="loadHrUsers()">↺ Refresh</button></div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse">
        <thead>
          <tr><th>ID</th><th>Name</th><th>Email</th><th>Role</th><th>Ministry</th><th>Cat</th><th>Status</th><th>Actions</th></tr>
        </thead>
        <tbody id="hr-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="new-trip">
  <div class="pghd"><div class="pgtitle">New Trip Request</div><div class="pgsub">Tap the map for pickup &amp; destination, or type addresses below — the map finds them.</div></div>
  <div class="card"><div class="cbd" style="text-align:center;padding:30px">
    <div style="font-size:13px;color:var(--slate);margin-bottom:14px">
      The map-based trip request form is in the dialog below.<br>
      Pickup &amp; destination can be set by tapping pins, dragging them, or typing an address and hitting <b>Find</b>.
    </div>
    <button class="btn bp" onclick="openTripModal()" style="padding:11px 28px;font-size:13px">Open Trip Request →</button>
  </div></div>
</div>

<div class="mbg" id="mroutinesubmit">
  <div class="modal" style="width:420px">
    <div class="mhd"><span class="mttl">Submit Routine Trip</span><button class="mx" onclick="cm('mroutinesubmit')"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg></button></div>
    <input type="hidden" id="mrs-tid">
    <div class="cbd">
      <div class="al apu" style="margin-bottom:13px" id="mrs-info"></div>
      <div class="fgrid">
        <div class="fg fc2"><label>Trip Date &amp; Time</label><input class="fi" type="datetime-local" id="mrs-dt"></div>
        <div class="fg"><label>Passengers</label><input class="fi" type="number" id="mrs-px" min="1" max="4" value="1"></div>
        <div class="fg fc2"><label>Notes <span style="font-weight:400;color:var(--slate)">(optional)</span></label><input class="fi" id="mrs-notes" placeholder="Any notes for this trip"></div>
      </div>
    </div>
    <div class="mft">
      <button class="btn bg" onclick="cm('mroutinesubmit')">Cancel</button>
      <button class="btn bpu" id="mrs-submit-btn" onclick="submitRoutineTrip()">★ Submit Pre-Approved Trip →</button>
    </div>
  </div>
</div>`;

  setTimeout(()=>{
    ['nt-pd','nt-dd','cr-pd','cr-dd'].forEach(id=>{const el=$(id);if(el)el.innerHTML=districtSelect();});
    ['nt2-pd','nt2-dd'].forEach(id=>{const el=$(id);if(el)el.innerHTML=districtSelect();});
    $('nt2-dd')?.addEventListener('change',onDestChange2);
    $('nt2-pd')?.addEventListener('change',onDestChange2);
  },100);
  
  // Force load employee dashboard data after DOM is ready
  setTimeout(() => {
    if(_user && (_user.role === 'employee' || _user.role === 'hr_employee')) {
      loadEmpDash();
      loadMyTrips();
      loadEmpRoutine();
    }
  }, 300);
}

function buildHrPages(DT){
  buildEmpPages(DT);
}

function buildSpPages(){
  $('content').innerHTML=`
<div class="pg" id="sp-dash">
  <div class="pghd"><div class="pgtitle">Provider Dashboard</div><div class="pgsub" id="sp-sub">Welcome</div></div>
  <div class="sr" id="sp-sr"></div>
  <div class="g2 mb11">
    <div class="card"><div class="chd"><div class="ctitle">Active Trip</div></div><div id="sp-active-trip" class="cbd" style="padding:16px;color:var(--slate);font-size:12.5px">No active trip assigned.</div></div>
    <div class="card"><div class="chd"><div class="ctitle">My Vehicle</div></div><div id="sp-vehicle" class="cbd" style="padding:16px;font-size:12.5px"></div></div>
  </div>
</div>

<div class="pg" id="sp-requests">
  <div class="pghd"><div class="pgtitle">Trip Requests</div><div class="pgsub">Standby requests from GovRide Fleet System</div></div>
  <div id="sp-pending-banner"></div>
  <div class="card mb11">
    <div class="chd"><div class="ctitle">Incoming Requests</div><button class="btn bg bsm" onclick="loadSpRequests()">↺</button></div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead><tr><th>Request ID</th><th>Trip ID</th><th>Destination</th><th>Trip Date</th><th>Code</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody id="sp-req-tb"></tbody>
      </table>
    </div>
  </div>
  <div class="card">
    <div class="chd"><div class="ctitle">All Request History</div></div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead><tr><th>Request ID</th><th>Trip</th><th>Status</th><th>Date</th></tr></thead>
        <tbody id="sp-hist-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="sp-active">
  <div class="pghd"><div class="pgtitle">Active Trip</div><div class="pgsub">Manage your current trip</div></div>
  <div id="sp-active-banner" class="mb11"></div>
  <div class="card mb11">
    <div class="chd"><div class="ctitle">Trip Actions</div></div>
    <div class="cbd">
      <div class="al ai mb11" style="font-size:12px">Enter the Authentication Token provided to the employee to start the trip. Enter odometer at arrival to complete.</div>
      <div class="fgrid">
        <div class="fg"><label>Trip ID</label><input class="fi" id="sp-act-tid" placeholder="TR-XXXXXX"></div>
        <div class="fg"><label>Authentication Token</label><input class="fi" id="sp-act-code" placeholder="6-digit code"></div>
        <div class="fg"><label>Odometer at Start (km)</label><input class="fi" type="number" id="sp-act-skm" placeholder="e.g. 45000"></div>
        <div class="fg" id="sp-ekm-wrap" style="display:none"><label>Odometer at Arrival (km)</label><input class="fi" type="number" id="sp-act-ekm" placeholder="e.g. 45120"></div>
      </div>
      <div id="sp-act-res" style="margin-top:8px"></div>
      <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">
        <button class="btn bp" onclick="spStartTrip()">▶ Start Trip</button>
        <button class="btn bok" onclick="spMarkArrived()">✓ Mark Arrived</button>
      </div>
    </div>
  </div>
  <div class="card">
    <div class="chd"><div class="ctitle">My Current Trips</div><button class="btn bg bsm" onclick="loadSpActive()">↺</button></div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead><tr><th>Trip ID</th><th>Destination</th><th>Status</th><th>Code</th><th>Started</th></tr></thead>
        <tbody id="sp-active-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="sp-billing">
  <div class="pghd"><div class="pgtitle">My Billing</div><div class="pgsub">CPK earnings + standing charges</div></div>
  <div class="sr" id="sp-bl-sr"></div>
  <div class="card">
    <div class="chd"><div class="ctitle">Billing Records</div></div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead><tr><th>Trip</th><th>Distance</th><th>CPK Rate</th><th>CPK Earnings</th><th>Waiting Charge</th><th>Total</th><th>Date</th></tr></thead>
        <tbody id="sp-bl-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="notifications">
  <div class="pghd"><div class="pgtitle">Notifications</div><div class="pgsub">In-app notifications from GovRide</div></div>
  <div class="card">
    <div class="chd"><div class="ctitle">Inbox</div>
      <div class="cacts">
        <button class="btn bg bsm" onclick="markAllRead()">Mark all read</button>
        <button class="btn bg bsm" onclick="loadNotifications()">↺</button>
      </div>
    </div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead><tr><th></th><th>Type</th><th>Message</th><th>Trip</th><th>Time</th><th>Action</th></tr></thead>
        <tbody id="notif-tb"></tbody>
      </table>
    </div>
  </div>
</div>`;

  setTimeout(()=>{
    if(_user?.role==='standby_provider'){
      loadSpDash();
      loadSpRequests();
    }
  }, 300);
}

function buildDrvPages(){
  $('content').innerHTML=`
<div class="pg" id="drv-dash">
  <div class="pghd"><div class="pgtitle">Driver Dashboard</div><div class="pgsub">Welcome, ${_user?.name||''}. Your active trips.</div></div>
  <div class="sr" id="drv-sr"></div>
  <div class="card mb11"><div class="chd"><div class="ctitle">Active & Allocated Trips</div></div><div id="drv-active"></div></div>

  <!-- ⛽ FUEL REFILL — right here on the dashboard -->
  <div class="card mb11">
    <div class="chd">
      <div class="ctitle">⛽ Record Fuel Refill</div>
      <div class="csub">Fill in at the station, then upload your PDF receipt to confirm</div>
    </div>
    <div class="cbd">
      <div class="fgrid">
        <div class="fg">
          <label>Vehicle being refuelled</label>
          <select class="fi" id="fuel-vehicle"><option value="">Loading vehicles…</option></select>
        </div>
        <div class="fg">
          <label>Fuel Type</label>
          <select class="fi" id="fuel-type">
            <option value="petrol">Petrol</option>
            <option value="diesel">Diesel</option>
          </select>
        </div>
        <div class="fg fc2">
          <label>Filling Station (free text)</label>
          <input class="fi" id="fuel-station" placeholder="e.g. Engen Maseru Central">
        </div>
        <div class="fg">
          <label>Fuel Gauge BEFORE refill</label>
          <select class="fi" id="fuel-gauge">
            <option value="empty">Empty (0%)</option>
            <option value="quarter">Quarter (25%)</option>
            <option value="half">Half (50%)</option>
            <option value="three_quarter">Three Quarter (75%)</option>
            <option value="full">Full (100%)</option>
          </select>
        </div>
        <div class="fg">
          <label>Litres Filled</label>
          <input class="fi" type="number" id="fuel-litres" placeholder="e.g. 45" min="0.1" step="0.1">
        </div>
        <div class="fg">
          <label>Odometer at Refill (km)</label>
          <input class="fi" type="number" id="fuel-odo" placeholder="e.g. 38500" min="0">
        </div>
      </div>
      <div id="fuel-res" style="margin-top:8px"></div>
      <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">
        <button class="btn bp" id="fuel-submit-btn" onclick="submitRefill()" style="flex:1;justify-content:center">⛽ Record Refill at Station →</button>
      </div>
    </div>
  </div>

  <!-- Receipt upload — shown automatically after a refill is recorded -->
  <div class="card mb11" id="fuel-receipt-section" style="display:none">
    <div class="chd">
      <div class="ctitle">📎 Upload PDF Receipt</div>
      <div class="csub">Required to confirm the refill — fleet manager will review</div>
    </div>
    <div class="cbd">
      <div style="background:var(--pearl);border:1px solid #E8EDF4;border-radius:8px;padding:10px 13px;margin-bottom:10px;font-size:12px">
        Refill <b id="receipt-refill-label">—</b> is <span style="color:var(--warn);font-weight:700">pending receipt</span>.
        Upload the PDF receipt you received at the station to finalise this refill.
      </div>
      <input type="hidden" id="receipt-refill-id">
      <div class="fg" style="margin-bottom:8px">
        <label>PDF Receipt file</label>
        <input class="fi" type="file" id="receipt-file" accept=".pdf">
      </div>
      <div id="receipt-res" style="margin-top:8px"></div>
      <button class="btn bok" id="receipt-submit-btn" style="margin-top:8px" onclick="uploadReceipt()">📎 Upload &amp; Confirm Refill →</button>
    </div>
  </div>
</div>

<div class="pg" id="my-jobs">
  <div class="pghd"><div class="pgtitle">My Jobs</div><div class="pgsub">Your trip history</div></div>
  <div class="card">
    <div class="chd"><div class="ctitle">Trip History</div><button class="btn bg bsm" onclick="loadMyJobs()">↺ Refresh</button></div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead>
          <tr>
            <th>ID</th><th>Destination</th><th>District</th><th>Status</th><th>Started</th><th>Completed</th><th>Action</th>
          </tr>
        </thead>
        <tbody id="mj-tb">
          <tr><td colspan="7"><div class="al aw" style="margin:20px">Loading trips...</div></td></tr>
        </tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="notifications">
  <div class="pghd"><div class="pgtitle">Notifications</div><div class="pgsub">In-app notifications from the fleet management system</div></div>
  <div class="card">
    <div class="chd"><div class="ctitle">Inbox</div>
      <div class="cacts">
        <button class="btn bg bsm" onclick="markAllRead()">Mark all read</button>
        <button class="btn bg bsm" onclick="loadNotifications()">↺ Refresh</button>
      </div>
    </div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead><tr><th></th><th>Type</th><th>Message</th><th>Trip</th><th>Time</th><th>Action</th></tr></thead>
        <tbody id="notif-tb"></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="drv-gps">
  <div class="pghd"><div class="pgtitle">GPS & Actions</div></div>
  <div class="g2">
    <div class="card"><div class="chd"><div class="ctitle">Send GPS Update</div></div><div class="cbd">
      <div class="fgrid" style="margin-bottom:8px">
        <div class="fg"><label>Latitude</label><input class="fi" type="number" id="gps-lat" placeholder="-29.3167" step="0.0001"></div>
        <div class="fg"><label>Longitude</label><input class="fi" type="number" id="gps-lon" placeholder="27.4833" step="0.0001"></div>
      </div>
      <div style="display:flex;gap:6px">
        <button class="btn bg" style="flex:1" onclick="useMaseru()">Use Maseru</button>
        <button class="btn bp" style="flex:1;justify-content:center" onclick="sendGPS()">Send GPS →</button>
      </div>
      <div id="gps-res" style="margin-top:8px"></div>
    </div></div>
    <div class="card"><div class="chd"><div class="ctitle">Trip Actions</div></div><div class="cbd" id="trip-actions-container">
      <div style="text-align:center;padding:24px;color:var(--slate);font-size:12px">⏳ Loading active trip...</div>
    </div></div>
  </div>
</div>

<div class="pg" id="drv-fuel">
  <div class="pghd"><div class="pgtitle">My Fuel History</div><div class="pgsub">All refills you have recorded</div></div>
  <div class="sr" id="drv-fuel-sr"></div>
  <div class="card">
    <div class="chd">
      <div class="ctitle">Refill Records</div>
      <button class="btn bg bsm" onclick="loadDrvFuel()">↺ Refresh</button>
    </div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Refill ID</th>
            <th style="padding:8px 6px">Vehicle</th>
            <th style="padding:8px 6px">Station</th>
            <th style="padding:8px 6px">Fuel</th>
            <th style="padding:8px 6px">Gauge Before</th>
            <th style="padding:8px 6px">Litres</th>
            <th style="padding:8px 6px">Cost (LSL)</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Date</th>
            <th style="padding:8px 6px">Receipt</th>
          </tr>
        </thead>
        <tbody id="fuel-hist-tb">
          <tr><td colspan="10"><div class="al aw" style="margin:16px">Loading…</div></td></tr>
        </tbody>
      </table>
    </div>
  </div>
</div>`;
 

}

function buildDirectorPages(DT){
  $('content').innerHTML=`
<div class="pg on" id="dir-dash">
  <div class="pghd"><div class="pgtitle">Director Dashboard</div><div class="pgsub">Welcome, ${_user?.name||''}. Priority elevation signatures.</div></div>
  <div class="card">
    <div class="chd">
      <div class="ctitle">Pending Signatures</div>
      <button class="btn bg bsm" onclick="loadDirectorPending()">↺ Refresh</button>
    </div>
    <div class="cbd">
      <table style="width:100%;border-collapse:collapse;">
        <thead>
          <tr style="border-bottom:1px solid #E8EDF4;">
            <th style="padding:8px 6px">Trip ID</th>
            <th style="padding:8px 6px">Destination</th>
            <th style="padding:8px 6px">District</th>
            <th style="padding:8px 6px">Employee</th>
            <th style="padding:8px 6px">Date</th>
            <th style="padding:8px 6px">Status</th>
            <th style="padding:8px 6px">Action</th>
          </tr>
        </thead>
        <tbody id="dir-tb"><tr><td colspan="7" style="text-align:center;padding:20px">Loading...</td></tr></tbody>
      </table>
    </div>
  </div>
</div>

<div class="pg" id="notifications">
  <div class="pghd"><div class="pgtitle">Notifications</div></div>
  <div class="card">
    <div class="chd"><div class="ctitle">Inbox</div>
      <div class="cacts">
        <button class="btn bg bsm" onclick="markAllRead()">Mark all read</button>
        <button class="btn bg bsm" onclick="loadNotifications()">↺</button>
      </div>
    </div>
    <div class="tw">
      <table style="width:100%;border-collapse:collapse;">
        <thead><tr><th></th><th>Type</th><th>Message</th><th>Trip</th><th>Time</th><th>Action</th></tr></thead>
        <tbody id="notif-tb"></tbody>
      </table>
    </div>
  </div>
</div>`;

  setTimeout(() => loadDirectorPending(), 300);
}



// ══════════════════════════════════════════════════════════
// PAGE LOADER MAP
// ══════════════════════════════════════════════════════════
const PL = {
  'emp-dash': () => loadEmpDash(),
  'routine-trips': () => loadEmpRoutine(),
  'my-trips': () => loadMyTrips(),
  'notifications': () => loadNotifications(),
  'drv-dash': () => loadDrvDash(),
  'my-jobs': () => loadMyJobs(),
  'drv-gps': () => { if(typeof updateTripActionsCard === 'function') updateTripActionsCard(); },
  'am-dash': () => { if(typeof loadAMDash === 'function') loadAMDash(); },
  'am-mytrips': () => { if(typeof loadAMMyTrips === 'function') loadAMMyTrips(); },
  'am-budget': () => { if(typeof loadAMBudget === 'function') loadAMBudget(); },
  'am-routine': () => { if(typeof loadAMRoutine === 'function') loadAMRoutine(); },
  'am-trips': () => { if(typeof loadAMTrips === 'function') loadAMTrips(); },
  'am-elev': () => { if(typeof loadAMElev === 'function') loadAMElev(); },
  'am-reports': () => { if(typeof loadAMReports === 'function') loadAMReports(); },
  'am-ai': () => { if(typeof loadAMai === 'function') loadAMai(); },
  'dash': () => { if(typeof loadFMDash === 'function') loadFMDash(); },
  'livemap': () => { if(typeof loadLiveMap === 'function') loadLiveMap(); },
  'trips-all': () => { if(typeof loadAllTrips === 'function') loadAllTrips(); },
  'fm-mytrips': () => { if(typeof loadFMMyTrips === 'function') loadFMMyTrips(); },
  'vehicles': () => { if(typeof loadVehicles === 'function') loadVehicles(); },
  'drivers': () => { if(typeof loadDrivers === 'function') loadDrivers(); },
  'maintenance': () => { if(typeof loadMaint === 'function') loadMaint(); },
  'standby': () => { if(typeof loadStandby === 'function') loadStandby(); },
  'reports': () => { if(typeof loadReports === 'function') loadReports(); },
  'billing': () => { if(typeof loadBilling === 'function') loadBilling(); },
  'ai': () => { if(typeof loadAI === 'function') loadAI(); },
  'dbview': () => { if(typeof loadDB === 'function') loadDB(); },
  'hr-users': () => { if(typeof loadHrUsers === 'function') loadHrUsers(); },
  'sp-dash': () => { if(typeof loadSpDash === 'function') loadSpDash(); },
  'sp-requests': () => { if(typeof loadSpRequests === 'function') loadSpRequests(); },
  'sp-active': () => { if(typeof loadSpActive === 'function') loadSpActive(); },
  'sp-billing': () => { if(typeof loadSpBilling === 'function') loadSpBilling(); },
  'dir-dash': () => { if(typeof loadDirectorPending === 'function') loadDirectorPending(); },
  'drv-fuel':  () => { if(typeof loadDrvFuel === 'function') loadDrvFuel(); },
  'fm-fuel':   () => { if(typeof loadFMFuel === 'function') loadFMFuel(); },
};