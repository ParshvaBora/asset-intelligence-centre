'use strict';
/* Asset Intelligence Centre — local UI. No external resources; all data via same-origin /api. */
const S = { f: JSON.parse(localStorage.getItem('aicF') || '{}'), asof: localStorage.getItem('aicAsOf') || '', status: null, opts: null, cache: {} };
const $ = (s, r = document) => r.querySelector(s);
const FIELDS = { site: 'Site', site_status: 'Site status', department: 'Department', family: 'Family', type: 'Type', make: 'Make', model: 'Model',
  allocation_status: 'Allocation', headline: 'Headline status', op_condition: 'Condition', availability: 'Availability', usage: 'Usage',
  ownership: 'Ownership', identity_class: 'Identity', make_class: 'Make evidence' };
const ASSET_VIEWS = new Set(['overview', 'sites', 'trees', 'assets', 'idle']);

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else if (k === 'style') e.setAttribute('style', v);
    else if (k === 'html') { /* never used with data */ }
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat(Infinity)) { if (k == null || k === false) continue; e.append(k instanceof Node ? k : document.createTextNode(String(k))); }
  return e;
}
const svgNS = 'http://www.w3.org/2000/svg';
function sv(tag, attrs, ...kids) { const e = document.createElementNS(svgNS, tag); for (const [k, v] of Object.entries(attrs || {})) { if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v); } for (const k of kids.flat()) if (k != null) e.append(k instanceof Node ? k : document.createTextNode(String(k))); return e; }
const fmtN = (v, d = 0) => v == null || v === '' ? '—' : (typeof v === 'number' ? v.toLocaleString('en-IN', { maximumFractionDigits: d }) : v);
const fmtINR = v => v == null ? '—' : '₹ ' + Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 });
const tagFor = (v) => { const m = { verified_exact: 'ok', user_approved: 'ok', verified_alias: 'ok', allocated: 'ok', active: 'ok', confirmed_working: 'ok', received_complete: 'ok', open: 'warn',
  review: 'warn', probable_review: 'warn', ambiguous: 'warn', conflicting: 'bad', contradictory: 'bad', inactive: 'warn', closed: 'bad', breakdown: 'bad', excess_issued: 'bad', unmatched: 'unk', unknown: 'unk' }; return h('span', { class: 'tag ' + (m[v] || '') }, v ?? '—'); };

async function api(path, params = {}) {
  const q = new URLSearchParams();
  if (S.asof) q.set('as_of', S.asof);
  for (const [k, v] of Object.entries(params)) if (v != null) q.set(k, typeof v === 'object' ? JSON.stringify(v) : v);
  const r = await fetch(path + '?' + q.toString(), { headers: { 'X-AIC': '1' } });
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}
async function post(path, data, raw, headers = {}) {
  const r = await fetch(path, { method: 'POST', headers: { 'X-AIC': '1', 'Content-Type': raw ? 'application/octet-stream' : 'application/json', ...headers }, body: raw ? data : JSON.stringify(data || {}) });
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}
function exportUrl(view, fmt, extra = {}) { const q = new URLSearchParams({ view, fmt, f: JSON.stringify(S.f), ...extra }); if (S.asof) q.set('as_of', S.asof); return '/api/export?' + q; }
function exportBtns(view, extra) { return h('span', {}, h('a', { href: exportUrl(view, 'xlsx', extra), class: 'small' }, '⬇ Excel'), ' · ', h('a', { href: exportUrl(view, 'csv', extra), class: 'small' }, 'CSV')); }

/* ---------------- generic table ---------------- */
function table(rows, cols, opts = {}) {
  let sortK = opts.sort || null, dir = opts.dir || -1, q = '';
  const wrap = h('div', {});
  const tools = h('div', { class: 'tbl-tools' });
  const search = h('input', { type: 'search', placeholder: 'Search table…', oninput: e => { q = e.target.value.toLowerCase(); draw(); } });
  const count = h('span', { class: 'muted small' });
  tools.append(search, count, opts.tools || '');
  const tw = h('div', { class: 'tbl-wrap', style: opts.maxh ? `max-height:${opts.maxh}px` : null });
  wrap.append(tools, tw);
  function draw() {
    let r = rows;
    if (q) r = r.filter(x => cols.some(c => String(c.v ? c.v(x) : x[c.k] ?? '').toLowerCase().includes(q)));
    if (sortK) { const c = cols.find(c => c.k === sortK); const g = c && c.v ? c.v : (x => x[sortK]); r = [...r].sort((a, b) => { const A = g(a), B = g(b); if (A == null) return 1; if (B == null) return -1; return (A > B ? 1 : A < B ? -1 : 0) * dir; }); }
    count.textContent = `${r.length} of ${rows.length} rows`;
    const lim = opts.limit || 1500;
    const t = h('table', {}, h('thead', {}, h('tr', {}, cols.map(c => h('th', { class: c.n ? 'n' : '', title: c.title || '', onclick: () => { dir = sortK === c.k ? -dir : -1; sortK = c.k; draw(); } }, c.label + (sortK === c.k ? (dir > 0 ? ' ▲' : ' ▼') : ''))))),
      h('tbody', {}, r.slice(0, lim).map(x => h('tr', {}, cols.map(c => { const val = c.v ? c.v(x) : x[c.k]; const out = c.f ? c.f(val, x) : (c.n ? fmtN(val, c.d || 0) : (val ?? '')); return h('td', { class: c.n ? 'n' : '' }, out); })))));
    tw.replaceChildren(t, r.length > lim ? h('div', { class: 'muted small' }, `Showing first ${lim}; use search or export for all.`) : '');
  }
  draw();
  return wrap;
}

/* ---------------- charts (SVG, local) ---------------- */
function hbar(items, { top = 15, unit = '', onClick, title } = {}) {
  items = items.filter(x => x.value != null);
  const shown = items.slice(0, top); const rest = items.slice(top);
  if (rest.length) shown.push({ label: `Other (${rest.length})`, value: rest.reduce((s, x) => s + x.value, 0), other: true });
  const W = 520, rowH = 20, lw = 190, H = shown.length * rowH + 8;
  const max = Math.max(1, ...shown.map(x => x.value));
  const g = sv('svg', { viewBox: `0 0 ${W} ${H}`, width: W, style: 'max-width:100%;height:auto', role: 'img', 'aria-label': title || 'bar chart' });
  shown.forEach((x, i) => {
    const w = (W - lw - 60) * x.value / max;
    const row = sv('g', { class: 'bar-row', style: (onClick && !x.other) ? 'cursor:pointer' : '', onclick: () => onClick && !x.other && onClick(x) });
    row.append(sv('title', {}, `${x.label}: ${fmtN(x.value, 1)} ${unit}`),
      sv('text', { x: lw - 6, y: i * rowH + 14, 'text-anchor': 'end', 'font-size': 11, fill: '#1d2733' }, String(x.label).slice(0, 30)),
      sv('rect', { x: lw, y: i * rowH + 3, width: Math.max(w, 1), height: rowH - 6, fill: x.other ? '#9aa6b2' : (x.color || '#2f6fa8'), rx: 2 }),
      sv('text', { x: lw + w + 4, y: i * rowH + 14, 'font-size': 11, fill: '#5d6b7a' }, fmtN(x.value, 1)));
    g.append(row);
  });
  return h('div', {}, title ? h('h3', {}, title) : '', items.length ? g : h('div', { class: 'empty' }, 'No data'), rest.length ? h('div', { class: 'muted small' }, `Top ${top} shown; remaining ${rest.length} grouped as Other (full list in table/export).`) : '');
}
function histogram(values, { bins = 12, unit = 'days', title } = {}) {
  if (!values.length) return h('div', { class: 'empty' }, 'No valid durations');
  const mn = Math.min(...values), mx = Math.max(...values); const bw = Math.max(1, Math.ceil((mx - mn + 1) / bins));
  const counts = []; for (let i = 0; i < bins; i++) counts.push(0); values.forEach(v => counts[Math.min(bins - 1, Math.floor((v - mn) / bw))]++);
  const W = 420, H = 120, cmax = Math.max(...counts); const g = sv('svg', { viewBox: `0 0 ${W} ${H + 20}`, width: '100%' });
  counts.forEach((c, i) => { const bh = H * c / cmax; const x = i * W / bins; g.append(sv('rect', { x: x + 1, y: H - bh, width: W / bins - 2, height: bh, fill: '#4f8fc0' }, sv('title', {}, `${mn + i * bw}–${mn + (i + 1) * bw - 1} ${unit}: ${c}`))); });
  g.append(sv('text', { x: 0, y: H + 14, 'font-size': 10 }, `${mn} ${unit}`), sv('text', { x: W, y: H + 14, 'font-size': 10, 'text-anchor': 'end' }, `${mx} ${unit}`));
  return h('div', {}, title ? h('div', { class: 'small muted' }, title) : '', g);
}
function heatmap(hm, onCell) {
  const mx = Math.max(1, ...hm.cells.flat());
  const col = v => { if (!v) return '#f3f7fb'; const t = Math.sqrt(v / mx); const c = (a, b) => Math.round(a + (b - a) * t); return `rgb(${c(225, 31)},${c(236, 78)},${c(247, 121)})`; };
  return h('div', { class: 'tbl-wrap' }, h('table', { class: 'heat' },
    h('thead', {}, h('tr', {}, h('th', {}, ''), hm.cols.map(c => h('th', { title: c }, c.slice(0, 22))), h('th', {}, 'Total'))),
    h('tbody', {}, hm.rows.map((r, i) => h('tr', {}, h('th', { style: 'text-align:left' }, r), hm.cells[i].map((v, j) => h('td', { style: `background:${col(v)};color:${v / mx > .45 ? '#fff' : '#1d2733'}`, title: `${r} × ${hm.cols[j]}: ${v}`, onclick: () => v && onCell(r, hm.cols[j]) }, v || '')), h('td', { class: 'n' }, hm.row_totals[i]))))),
    (hm.omitted.rows || hm.omitted.cols) ? h('div', { class: 'small muted' }, `Top 25 shown; ${hm.omitted.rows} rows and ${hm.omitted.cols} columns omitted.`) : '');
}

/* ---------------- drawer ---------------- */
function openDrawer(...content) { const d = $('#drawer'); d.replaceChildren(h('span', { class: 'x', onclick: closeDrawer }, '×'), ...content); d.hidden = false; d.scrollTop = 0; }
function closeDrawer() { $('#drawer').hidden = true; }
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDrawer(); });

const assetCols = [
  { k: 'display_id', label: 'Asset', f: (v, x) => h('a', { onclick: () => showAsset(x.asset_key) }, v) },
  { k: 'type', label: 'Type' }, { k: 'make', label: 'Make' }, { k: 'model', label: 'Model' }, { k: 'department', label: 'Dept' },
  { k: 'site', label: 'Site' }, { k: 'site_status', label: 'Site status', f: tagFor }, { k: 'allocation_status', label: 'Allocation', f: tagFor },
  { k: 'headline', label: 'Status', f: tagFor }, { k: 'status_raw', label: 'Raw status' }, { k: 'last_observed', label: 'Last observed' },
  { k: 'days_since_observed', label: 'Days since obs.', n: 1 }, { k: 'identity_class', label: 'Identity' }];

async function drill(key, label, extraF) {
  const f = { ...S.f, ...(extraF || {}) };
  const d = await api('/api/drill', { key, f });
  openDrawer(h('h2', {}, label), h('div', { class: 'muted small' }, `${d.total} records · as of ${S.status?.asof || ''} · filters: ${chipsText(f)}`),
    h('div', {}, h('a', { href: exportUrl('drill', 'xlsx', { key }) }, '⬇ Export Excel'), ' · ', h('a', { href: exportUrl('drill', 'csv', { key }) }, 'CSV')),
    table(d.rows, assetCols, { maxh: 700 }));
}
function chipsText(f) { const p = Object.entries(f).filter(([k, v]) => v && v.length).map(([k, v]) => `${FIELDS[k] || k}=${[].concat(v).join('|')}`); return p.length ? p.join('; ') : 'none'; }

async function showAsset(key) {
  const d = await api('/api/asset', { key });
  if (d.error) return openDrawer(h('div', { class: 'errbox' }, d.error));
  const a = d.asset;
  const kv = (o) => h('div', { class: 'kv' }, Object.entries(o).map(([k, v]) => [h('div', {}, k), h('div', {}, v == null || v === '' ? '—' : v)]));
  openDrawer(
    h('h2', {}, `${a.display_id} — ${a.type}`),
    a.conflicts.length ? h('div', { class: 'errbox' }, 'Conflicts: ', a.conflicts.join(' | ')) : '',
    a.verified_identity ? '' : h('div', { class: 'warnbox' }, 'Unresolved identity: this record has no reliable identifier and is not counted as a verified physical asset.'),
    h('div', { class: 'grid two' },
      h('div', { class: 'card' }, h('h3', {}, 'Canonical profile'), kv({ 'Asset ID': a.asset_id, 'Serial': a.serial_no, 'Registration': a.registration_no, 'Chassis': a.chassis_no,
        'Type (canonical)': a.type_canonical, 'Type (raw)': a.type_raw, 'Family': a.family, 'Role': a.entity_role, 'Deployable': a.deployable == null ? 'unknown' : String(a.deployable),
        'Make': a.make, 'Make (raw)': a.make_raw, 'Make evidence': a.make_class, 'Model': a.model, 'Capacity': a.capacity, 'Department': a.department, 'Ownership': a.ownership, 'Description': a.description })),
      h('div', { class: 'card' }, h('h3', {}, 'Allocation & status (as of ' + (S.status?.asof || '') + ')'), kv({ 'Site': a.site, 'Site status': a.site_status, 'Allocation': a.allocation_status,
        'Allocation date': a.allocation_date, 'Allocation age (d)': a.allocation_age_days, 'Raw status': a.status_raw, 'Headline': a.headline, 'Condition': a.op_condition,
        'Availability': a.availability, 'Usage': a.usage, 'In transit': String(a.in_transit), 'Lifecycle': a.lifecycle, 'Idle since (≥)': a.idle_since, 'Last observed': a.last_observed,
        'Days since observation': a.days_since_observed, 'Observations': a.observations, 'Transfers seen': a.transfers, 'Missing from latest snapshot': String(a.missing_from_latest),
        'Acquisition value': a.acquisition_value != null ? fmtINR(a.acquisition_value) + ' (as recorded; not NBV)' : null }))),
    h('div', { class: 'card' }, h('h3', {}, 'Identity evidence'), kv({ 'Identity class': d.identity_evidence.class, 'Identity key': d.identity_evidence.key, 'User-merged keys': (d.identity_evidence.merged_keys || []).join(', ') }),
      d.model_reference ? h('div', { class: 'note' }, `Model reference: ${d.model_reference.brand} ${d.model_reference.model} — ${d.model_reference.equipment_type} (${d.model_reference.evidence_status}) ${d.model_reference.source_url}`) : h('div', { class: 'muted small' }, 'No public model reference for this make/model yet.')),
    h('div', { class: 'card' }, h('h3', {}, 'Movement timeline'), table(a.history.map(x => ({ date: x.date, sites: x.sites.join(' | ') || '(none)', status: x.status })), [{ k: 'date', label: 'Snapshot' }, { k: 'sites', label: 'Site(s)' }, { k: 'status', label: 'Raw status' }])),
    h('div', { class: 'card' }, h('h3', {}, 'PO / DO links'), d.do_links.length ? table(d.do_links, [{ k: 'do_no', label: 'DO' }, { k: 'po_no', label: 'PO' }, { k: 'link_class', label: 'Link', f: tagFor }, { k: 'qty_issued', label: 'Qty', n: 1 }, { k: 'do_date', label: 'DO date' }]) : h('div', { class: 'muted' }, d.transaction_links_note)),
    h('div', { class: 'card' }, h('h3', {}, `Source rows (${d.source_rows.length})`),
      d.source_rows.map(r => h('details', {}, h('summary', {}, `${r.file_name} · ${r.sheet_name} · row ${r.row_num} · as of ${r.as_of_date}`), kv(Object.fromEntries(Object.entries(r.raw).map(([k, v]) => [k, String(v) + (r.meta[k] ? `  [${r.meta[k].join(', ')}]` : '')])))))));
}

/* ---------------- filters ---------------- */
function saveF() { localStorage.setItem('aicF', JSON.stringify(S.f)); }
async function renderFilters(view) {
  const fb = $('#filterbar');
  if (!ASSET_VIEWS.has(view)) { fb.hidden = true; return; }
  fb.hidden = false;
  const opts = await api('/api/filters', { f: S.f });
  fb.replaceChildren();
  const q = h('input', { type: 'search', placeholder: 'Search ID / serial / description…', value: S.f.q || '', style: 'min-width:220px', onchange: e => { S.f.q = e.target.value; saveF(); route(); } });
  fb.append(q);
  for (const [k, label] of Object.entries(FIELDS)) {
    const sel = new Set(S.f[k] || []);
    const btn = h('button', { class: 'ms-btn' + (sel.size ? ' on' : '') }, `${label}${sel.size ? ` (${sel.size})` : ''} ▾`);
    const wrap = h('span', { class: 'ms' }, btn);
    btn.onclick = (ev) => {
      ev.stopPropagation();
      document.querySelectorAll('.ms-pop').forEach(p => p.remove());
      const list = h('div', {});
      const s = h('input', { type: 'search', placeholder: 'filter…', oninput: e => fill(e.target.value) });
      const fill = (t) => list.replaceChildren(...(opts[k] || []).filter(([v]) => !t || v.toLowerCase().includes(t.toLowerCase())).slice(0, 400).map(([v, c]) =>
        h('label', {}, h('input', { type: 'checkbox', checked: sel.has(v), onchange: e => { e.target.checked ? sel.add(v) : sel.delete(v); } }), v, h('span', { class: 'c' }, c))));
      fill('');
      const pop = h('div', { class: 'ms-pop', onclick: e => e.stopPropagation() }, s, list, h('div', { style: 'display:flex;gap:6px;margin-top:6px' },
        h('button', { onclick: () => { S.f[k] = [...sel]; if (!sel.size) delete S.f[k]; saveF(); pop.remove(); route(); } }, 'Apply'),
        h('button', { class: 'sec', onclick: () => { delete S.f[k]; saveF(); pop.remove(); route(); } }, 'Clear')));
      wrap.append(pop); s.focus();
    };
    fb.append(wrap);
  }
  const chips = h('span', { class: 'chips' }, Object.entries(S.f).filter(([k, v]) => v && v.length).map(([k, v]) => h('span', { class: 'chip' }, `${FIELDS[k] || 'Search'}: ${[].concat(v).join(', ').slice(0, 40)}`, h('b', { onclick: () => { delete S.f[k]; saveF(); route(); } }, '×'))));
  fb.append(chips, h('button', { class: 'sec', onclick: () => { S.f = {}; saveF(); route(); } }, 'Clear all'),
    h('span', { class: 'muted small', title: 'Asset filters apply to fleet views only. PO/DO date filters live on the Procurement page so they never exclude existing fleet.' }, 'ⓘ fleet filters'));
}
document.addEventListener('click', () => document.querySelectorAll('.ms-pop').forEach(p => p.remove()));

/* ---------------- views ---------------- */
const V = {};
V.overview = async (el) => {
  const o = await api('/api/overview', { f: S.f });
  if (!o.kpis.some(k => k.id === 'verified_assets' && k.status === 'ok')) el.append(h('div', { class: 'warnbox' }, 'No asset register imported yet. Go to ', h('a', { href: '#import' }, 'Import & data quality'), ' to import your Asset Management, PO and DO exports.'));
  el.append(h('h2', {}, 'Executive overview'), h('div', { class: 'muted small' }, `As of ${o.as_of}. Snapshots available: ${o.snapshot_dates.join(', ') || 'none'}.${o.future_observations_excluded ? ` ${o.future_observations_excluded} observations after the as-of date are excluded.` : ''} Click any KPI to see the exact records.`));
  el.append(h('div', { class: 'grid kpis' }, o.kpis.map(k => k.status === 'unavailable'
    ? h('div', { class: 'kpi unavail', title: k.definition }, h('div', { class: 'l' }, k.label), h('div', { class: 'v' }, k.display))
    : h('div', { class: 'kpi', title: `${k.definition}\nPopulation: ${k.population}`, onclick: () => k.drill && drill(k.drill, k.label) },
      h('div', { class: 'l' }, k.label), h('div', { class: 'v' }, fmtN(k.value, 1), k.unit === '%' ? '%' : ''), h('div', { class: 'c' }, k.coverage || k.unit)))));
  const p = o.procurement;
  el.append(h('div', { class: 'grid two', style: 'margin-top:12px' },
    h('div', { class: 'card' }, hbar(o.top_sites.map(s => ({ label: s.site, value: s.assets, color: s.status === 'active' ? '#2f6fa8' : (s.status === 'unknown' ? '#9aa6b2' : '#c07a16') })), { title: 'Allocated verified assets by site (orange = inactive/closed, grey = unknown status)', onClick: x => { S.f.site = [x.label]; saveF(); location.hash = 'sites'; } })),
    h('div', { class: 'card' }, hbar(o.department.map(([d, c]) => ({ label: d, value: c })), { title: 'Verified assets by owning department', onClick: x => drill('verified_assets', 'Department ' + x.label, { department: [x.label] }) }),
      h('h3', {}, 'Headline status (mutually exclusive)'), hbar(o.headline.map(([k, v]) => ({ label: k, value: v })), { onClick: x => drill('verified_assets', 'Status ' + x.label, { headline: [x.label] }) }), h('div', { class: 'small muted' }, o.headline_doc))));
  el.append(h('div', { class: 'grid two' },
    h('div', { class: 'card' }, h('h3', {}, 'PO / DO pipeline'), p.available ? h('div', {},
      h('div', { class: 'kv' }, h('div', {}, 'PO documents / lines'), h('div', {}, `${p.po_documents} / ${p.po_lines}`), h('div', {}, 'DO documents / lines'), h('div', {}, p.do_available ? `${p.do_documents} / ${p.do_lines}` : 'Unavailable — DO export not imported')),
      h('h3', {}, 'Quantities by unit (never summed across units)'),
      table(Object.entries(p.quantities_by_uom).map(([u, q]) => ({ uom: u, ...q })), [{ k: 'uom', label: 'UOM' }, { k: 'net_ordered', label: 'Net ordered', n: 1 }, { k: 'issued', label: 'Linked issued', n: 1 }, { k: 'dispatched', label: 'Dispatched', n: 1 }, { k: 'received', label: 'Received', n: 1 }, { k: 'pending_issue', label: 'Pending issue', n: 1 }, { k: 'excess_issue', label: 'Excess', n: 1 }]),
      hbar(p.stages.map(([s, n]) => ({ label: s, value: n })), { title: 'PO lines by stage', onClick: () => location.hash = 'procurement' })) : h('div', { class: 'muted' }, `Unavailable — missing ${p.missing}`)),
    h('div', { class: 'card' }, h('h3', {}, 'Data freshness & exceptions'),
      table(o.freshness, [{ k: 'role', label: 'Source' }, { k: 'as_of', label: 'Latest as-of' }, { k: 'age_days', label: 'Age (d)', n: 1 }, { k: 'n', label: 'Batches', n: 1 }, { k: 'imported', label: 'Imported' }]),
      h('div', { class: 'kv', style: 'margin-top:8px' }, h('div', {}, 'Data-quality issues'), h('div', {}, Object.entries(o.exceptions.dq).map(([k, v]) => `${k}: ${v}`).join(' · ') || 'none'),
        h('div', {}, 'Assets with conflicts'), h('div', {}, o.exceptions.conflicting_assets), h('div', {}, 'Vocabulary needing review'), h('div', {}, h('a', { href: '#review' }, o.exceptions.review_vocab))),
      h('div', { style: 'margin-top:8px' }, h('a', { href: '#actions' }, '→ Open the action centre')))));
};

V.sites = async (el) => {
  const rowsSel = localStorage.getItem('aicHmR') || 'site', colsSel = localStorage.getItem('aicHmC') || 'type';
  const d = await api('/api/sites', { f: S.f, rows: rowsSel, cols: colsSel });
  el.append(h('h2', {}, 'Site allocation & department intelligence'), h('div', { class: 'note' }, d.denominator_note + ' Site status is not equipment utilisation; shortage/surplus is not inferred without demand data.'));
  const cmpSel = new Set();
  const cmpBox = h('div', {});
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Ranked sites'), exportBtns('sites'),
    table(d.rows, [{ k: 'cmp', label: '⇄', v: x => '', f: (v, x) => h('input', { type: 'checkbox', onchange: e => { e.target.checked ? cmpSel.add(x.site) : cmpSel.delete(x.site); drawCmp(); } }) },
      { k: 'site', label: 'Site', f: (v, x) => h('a', { onclick: () => drill('verified_assets', 'Site ' + v, { site: [v] }) }, v) }, { k: 'status', label: 'Status', f: tagFor },
      { k: 'assets', label: 'Assets', n: 1 }, { k: 'share_of_allocated_pct', label: '% of allocated', n: 1, d: 1 }, { k: 'top_types', label: 'Top types' }, { k: 'makes', label: 'Makes', n: 1 },
      { k: 'confirmed_working', label: 'Working', n: 1 }, { k: 'confirmed_idle', label: 'Idle', n: 1 }, { k: 'available', label: 'Avail.', n: 1 }, { k: 'maintenance', label: 'Maint./BD', n: 1 },
      { k: 'usage_unknown', label: 'Usage unk.', n: 1 }, { k: 'stale', label: 'Stale', n: 1 }, { k: 'median_allocation_age_days', label: 'Median alloc. age (d)', n: 1 },
      { k: 'pending_po_lines', label: 'Pending PO lines', n: 1, title: 'Open PO lines whose delivery site label matches exactly' }, { k: 'last_observed', label: 'Last obs.' }], { sort: 'assets' }), cmpBox));
  function drawCmp() {
    const r = d.rows.filter(x => cmpSel.has(x.site));
    cmpBox.replaceChildren(r.length >= 2 ? h('div', {}, h('h3', {}, 'Site comparison'), table(r, [{ k: 'site', label: 'Site' }, { k: 'status', label: 'Status' }, { k: 'assets', label: 'Assets', n: 1 }, { k: 'types', label: 'Types', n: 1 }, { k: 'top_types', label: 'Top types' }, { k: 'confirmed_working', label: 'Working', n: 1 }, { k: 'confirmed_idle', label: 'Idle', n: 1 }, { k: 'maintenance', label: 'Maint.', n: 1 }, { k: 'usage_unknown', label: 'Unknown', n: 1 }])) : h('div', { class: 'small muted' }, 'Tick two or more sites to compare.'));
  }
  drawCmp();
  const opt = (v, cur) => h('option', { value: v, selected: v === cur }, FIELDS[v] || v);
  const rs = h('select', { onchange: e => { localStorage.setItem('aicHmR', e.target.value); route(); } }, ['site', 'department', 'family', 'type', 'make'].map(v => opt(v, rowsSel)));
  const cs = h('select', { onchange: e => { localStorage.setItem('aicHmC', e.target.value); route(); } }, ['type', 'department', 'family', 'make', 'headline', 'site'].map(v => opt(v, colsSel)));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Heatmap '), h('span', { class: 'small' }, 'Rows ', rs, ' × Columns ', cs), heatmap(d.heatmap, (r, c) => drill('verified_assets', `${r} × ${c}`, { [rowsSel]: [r], [colsSel]: [c] }))));
  const closing = d.rows.filter(r => r.status === 'inactive' || r.status === 'closed');
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Site closure / demobilisation review'), closing.length ? table(closing, [{ k: 'site', label: 'Site', f: v => h('a', { onclick: () => drill('verified_assets', 'Site ' + v, { site: [v] }) }, v) }, { k: 'status', label: 'Status', f: tagFor }, { k: 'assets', label: 'Equipment still allocated', n: 1 }, { k: 'confirmed_working', label: 'Reported working', n: 1 }, { k: 'confirmed_idle', label: 'Idle', n: 1 }, { k: 'usage_unknown', label: 'Unknown', n: 1 }, { k: 'last_observed', label: 'Last update' }]) : h('div', { class: 'muted' }, 'No allocated assets at sites recorded inactive/closed (or site status unknown).'),
    h('div', { class: 'small muted' }, 'Verification actions: confirm physical presence & condition, check rental/contract commitments, plan demobilisation. See Redeployment.')));
};

V.trees = async (el) => {
  const kind = localStorage.getItem('aicTree') || 'dept';
  const d = await api('/api/tree', { kind, f: S.f });
  const tabs = h('div', { class: 'tabs' }, [['dept', 'Department'], ['site', 'Site'], ['family', 'Equipment family'], ['status', 'Site → status']].map(([k, l]) => h('a', { class: k === kind ? 'active' : '', onclick: () => { localStorage.setItem('aicTree', k); route(); } }, l)));
  let term = '';
  const box = h('div', { class: 'tree' });
  const draw = (expandAll) => {
    const mk = (n, depth) => {
      const kids = n.children || [];
      const leafs = n.assets || [];
      const match = term && n.label.toLowerCase().includes(term);
      const li = h('li', {});
      const open = expandAll || depth < 1 || (term && JSON.stringify(n).toLowerCase().includes(term));
      const body = h('ul', { hidden: !open }, kids.map(c => mk(c, depth + 1)), leafs.map(a => h('li', {}, h('a', { class: 'leaf', onclick: () => showAsset(a.k), title: 'raw: ' + a.raw }, a.id, a.v ? '' : ' (unresolved id)'))));
      const tg = h('span', { class: 'tg' }, (kids.length || leafs.length) ? (open ? '▾' : '▸') : '·');
      const node = h('span', { class: 'node' + (match ? ' hl' : '') }, tg, n.label, h('span', { class: 'badge' }, n.count));
      node.onclick = () => { body.hidden = !body.hidden; tg.textContent = body.hidden ? '▸' : '▾'; };
      if (n.level) node.ondblclick = () => drill('verified_assets', n.label, { [n.level]: [n.label] });
      li.append(node, body); return li;
    };
    box.replaceChildren(h('ul', {}, mk(d.root, 0)));
  };
  const s = h('input', { type: 'search', placeholder: 'Search tree…', oninput: e => { term = e.target.value.toLowerCase(); draw(false); } });
  el.append(h('h2', {}, 'Interactive hierarchy trees'), tabs, h('div', { class: 'muted small' }, d.title, '. ', d.note, ' Click to expand; double-click a node to list its assets.'),
    h('div', { class: 'tbl-tools' }, s, h('button', { class: 'sec', onclick: () => draw(true) }, 'Expand all'), h('button', { class: 'sec', onclick: () => draw(false) }, 'Collapse')), h('div', { class: 'card' }, box));
  draw(false);
};

V.assets = async (el) => {
  const d = await api('/api/assets', { f: S.f });
  let cmp = new Set();
  const cmpBox = h('div', {});
  el.append(h('h2', {}, 'Individual asset explorer'), h('div', { class: 'muted small' }, 'Search uses the filter bar search box (ID, serial, registration, description, type, make, model, site, department). One card per identity; possible duplicates are shown in Review, never auto-merged.'),
    h('div', { class: 'card' }, exportBtns('assets'), table(d.rows, [{ k: 'c', label: '⇄', v: x => '', f: (v, x) => h('input', { type: 'checkbox', onchange: e => { e.target.checked ? cmp.add(x) : cmp.delete(x); drawCmp(); } }) }, ...assetCols], { maxh: 560 }), cmpBox));
  function drawCmp() {
    const r = [...cmp];
    cmpBox.replaceChildren(r.length >= 2 ? h('div', {}, h('h3', {}, 'Asset comparison (exact variants preserved)'), h('div', { class: 'tbl-wrap' }, h('table', {}, h('tbody', {},
      ['display_id', 'type', 'type_raw', 'make', 'make_raw', 'model', 'capacity', 'family', 'entity_role', 'department', 'site', 'site_status', 'headline', 'status_raw', 'ownership', 'last_observed', 'allocation_age_days'].map(k => h('tr', {}, h('th', {}, k), r.map(a => h('td', {}, a[k] ?? '—')))))))) : h('div', { class: 'small muted' }, 'Tick two or more assets to compare.'));
  }
  drawCmp();
};

V.procurement = async (el) => {
  const d = await api('/api/procurement');
  el.append(h('h2', {}, 'Procurement & dispatch centre'));
  if (!d.summary.available) { el.append(h('div', { class: 'warnbox' }, `Unavailable — missing ${d.summary.missing}.`)); return; }
  const vendors = [...new Set(d.lines.map(l => l.vendor || '(blank)'))].sort();
  const stages = [...new Set(d.lines.map(l => l.stage))].sort();
  const st = { from: '', to: '', vendor: '', stage: '' };
  const listBox = h('div', {});
  const draw = () => {
    const L = d.lines.filter(l => (!st.from || (l.po_date && l.po_date >= st.from)) && (!st.to || (l.po_date && l.po_date <= st.to)) && (!st.vendor || (l.vendor || '(blank)') === st.vendor) && (!st.stage || l.stage === st.stage));
    listBox.replaceChildren(table(L, [{ k: 'po_no', label: 'PO' }, { k: 'po_line_no', label: 'Line' }, { k: 'revision', label: 'Rev' }, { k: 'po_date', label: 'PO date' }, { k: 'vendor', label: 'Vendor' },
      { k: 'description', label: 'Description' }, { k: 'type_canonical', label: 'Type' }, { k: 'model', label: 'Model' }, { k: 'uom', label: 'UOM' }, { k: 'net_ordered', label: 'Net ordered', n: 1 },
      { k: 'issued', label: 'Issued', n: 1 }, { k: 'dispatched', label: 'Dispatched', n: 1 }, { k: 'received', label: 'Received', n: 1 }, { k: 'pending_issue', label: 'Pending issue', n: 1 },
      { k: 'excess_issue', label: 'Excess', n: 1 }, { k: 'stage', label: 'Stage', f: tagFor }, { k: 'do_numbers', label: 'Linked DOs' }, { k: 'review_links', label: 'Links to review', n: 1 },
      { k: 'due_date', label: 'Due' }, { k: 'overdue', label: 'Overdue', f: v => v == null ? h('span', { class: 'muted' }, 'no due date') : (v ? h('span', { class: 'tag bad' }, 'yes') : 'no') }, { k: 'site_raw', label: 'Site' }], { maxh: 480 }));
  };
  const s = d.summary;
  el.append(h('div', { class: 'grid kpis' },
    [['PO documents', s.po_documents], ['PO lines', s.po_lines], ['DO documents', s.do_available ? s.do_documents : '—'], ['DO lines', s.do_available ? s.do_lines : '—'],
      ...Object.entries(s.link_classes).map(([k, v]) => [`DO links: ${k}`, v])].map(([l, v]) => h('div', { class: 'kpi' }, h('div', { class: 'l' }, l), h('div', { class: 'v' }, fmtN(v)))))
  );
  el.append(h('div', { class: 'note' }, 'Only verified/approved links count toward issued/dispatched/received. Pending is clipped at zero and excess is reported separately. A PO line with no linked DO is "no linked DO within DO data coverage", not definitively pending. DO creation ≠ dispatch ≠ receipt.'));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'PO line reconciliation'), h('div', { class: 'tbl-tools' },
    'PO date ', h('input', { type: 'date', onchange: e => { st.from = e.target.value; draw(); } }), ' to ', h('input', { type: 'date', onchange: e => { st.to = e.target.value; draw(); } }),
    ' Vendor ', h('select', { onchange: e => { st.vendor = e.target.value; draw(); } }, h('option', { value: '' }, 'all'), vendors.map(v => h('option', { value: v }, v))),
    ' Stage ', h('select', { onchange: e => { st.stage = e.target.value; draw(); } }, h('option', { value: '' }, 'all'), stages.map(v => h('option', { value: v }, v))), exportBtns('po_lines')), listBox));
  draw();
  el.append(h('div', { class: 'grid two' },
    h('div', { class: 'card' }, h('h3', {}, 'Lead times (PO-line grain, first linked event)'), d.lead_times.map(lt => h('div', { style: 'margin-bottom:10px' },
      h('b', {}, lt.stage), h('div', { class: 'small muted' }, `n=${lt.n}; missing=${lt.missing}; invalid negative=${lt.invalid_negative}` + (lt.stats ? `; median ${lt.stats.median} d` + (lt.stats.p25 != null ? `, p25 ${lt.stats.p25}, p75 ${lt.stats.p75}, p90 ${lt.stats.p90}` : '') : '')),
      histogram(lt.values)))),
    h('div', { class: 'card' }, h('h3', {}, 'Outstanding PO commitment'), h('div', { class: 'small muted' }, d.commitment.definition),
      Object.keys(d.commitment.by_currency).length ? Object.entries(d.commitment.by_currency).map(([c, v]) => h('div', { class: 'kpi' }, h('div', { class: 'l' }, c), h('div', { class: 'v' }, fmtN(v)))) : h('div', { class: 'muted' }, 'Unavailable — missing PO rate'),
      h('div', { class: 'small muted' }, `Coverage: ${d.commitment.coverage.with_rate}/${d.commitment.coverage.eligible} open lines have a rate.`),
      h('h3', {}, 'Vendor analysis'), table(d.vendors, [{ k: 'vendor', label: 'Vendor' }, { k: 'po_documents', label: 'POs', n: 1 }, { k: 'po_lines', label: 'Lines', n: 1 }, { k: 'lines_pending_issue', label: 'Pending', n: 1 }, { k: 'lines_excess', label: 'Excess', n: 1 }, { k: 'median_po_to_do_days', label: 'Median PO→DO d', n: 1, f: (v, x) => v ?? h('span', { class: 'muted small' }, x.lead_time_note) }], { maxh: 300 }),
      h('div', { class: 'small muted' }, 'Supplier ≠ manufacturer. Delays may be site- or customer-caused; no vendor rating is computed.'))));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'DO lines & link evidence'), exportBtns('do_lines'), table(d.dos, [{ k: 'do_no', label: 'DO' }, { k: 'do_line_no', label: 'Line' }, { k: 'do_date', label: 'DO date' }, { k: 'do_type', label: 'Type' },
    { k: 'po_no', label: 'PO ref' }, { k: 'description', label: 'Description' }, { k: 'qty_issued', label: 'Issued', n: 1 }, { k: 'qty_dispatched', label: 'Dispatched', n: 1 }, { k: 'qty_received', label: 'Received', n: 1 }, { k: 'uom', label: 'UOM' },
    { k: 'dispatch_date', label: 'Dispatch' }, { k: 'receipt_date', label: 'Receipt' }, { k: 'to_site_raw', label: 'To' }, { k: 'is_transfer', label: 'Transfer', f: v => v ? 'yes' : '' }, { k: 'is_reversal', label: 'Return', f: v => v ? 'yes' : '' },
    { k: 'link_class', label: 'Link', f: tagFor }, { k: 'evidence', label: 'Evidence' }], { maxh: 420 })));
};

V.idle = async (el) => {
  const d = await api('/api/idle', { f: S.f });
  const labels = { confirmed_idle: 'Confirmed idle (explicit status)', site_inactive: 'At inactive / closed sites (review)', confirmed_available: 'Confirmed available', maintenance: 'Maintenance / breakdown', in_transit: 'In transit', usage_unknown: 'Usage unknown', stale: 'Stale observation', alloc_unknown: 'Allocation unknown', unallocated: 'Unallocated (per source)' };
  el.append(h('h2', {}, 'Idle, availability & utilisation'), h('div', { class: 'warnbox' }, 'Actual utilisation: Unavailable — missing running/productive hours and scheduled hours. The indicators below are status evidence, not utilisation percentages.'), h('div', { class: 'note' }, d.note));
  el.append(h('div', { class: 'grid kpis' }, Object.entries(labels).map(([k, l]) => h('div', { class: 'kpi', onclick: () => drill(k, l) }, h('div', { class: 'l' }, l), h('div', { class: 'v' }, d.buckets[k].length)))));
  el.append(h('div', { class: 'grid two', style: 'margin-top:10px' }, h('div', { class: 'card' }, hbar(Object.entries(d.idle_ageing).map(([k, v]) => ({ label: k, value: v })), { title: `Confirmed idle — ageing (lower bound; bands ${d.bands.join('/')} d)` })),
    h('div', { class: 'card' }, h('h3', {}, 'Confirmed idle assets'), table(d.buckets.confirmed_idle, [...assetCols.slice(0, 7), { k: 'idle_since', label: 'Idle since (≥)' }, { k: 'idle_days_lower_bound', label: 'Idle days (≥)', n: 1 }], { maxh: 360 }))));
};

V.redeploy = async (el) => {
  const d = await api('/api/redeploy');
  el.append(h('h2', {}, 'Redeployment & purchase-review intelligence'), h('div', { class: 'warnbox' }, d.note));
  el.append(h('div', { class: 'card' }, h('h3', {}, `Candidate pool (${d.pool.length})`), table(d.pool, [{ k: 'display_id', label: 'Asset', f: (v, x) => h('a', { onclick: () => showAsset(x.asset_key) }, v) }, { k: 'type', label: 'Type' }, { k: 'make', label: 'Make' }, { k: 'model', label: 'Model' }, { k: 'capacity', label: 'Capacity' }, { k: 'site', label: 'Site' }, { k: 'site_status', label: 'Site status', f: tagFor }, { k: 'headline', label: 'Status', f: tagFor }, { k: 'pool_basis', label: 'Why in pool' }, { k: 'idle_days_lower_bound', label: 'Idle d (≥)', n: 1 }], { maxh: 320 })));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Open PO lines × pool assets (same canonical type)'), exportBtns('redeployment'), table(d.candidates, [{ k: 'po_no', label: 'PO' }, { k: 'line', label: 'Line' }, { k: 'required', label: 'Required (type/make/model)' }, { k: 'pending_qty', label: 'Pending', n: 1 }, { k: 'po_site', label: 'PO site' },
    { k: 'asset', label: 'Candidate', f: (v, x) => h('a', { onclick: () => showAsset(x.asset_key) }, v) }, { k: 'asset_desc', label: 'Candidate type/make/model' }, { k: 'asset_site', label: 'At' }, { k: 'pool_basis', label: 'Basis' },
    { k: 'compatibility', label: 'Compatibility', f: (v, x) => h('span', { class: 'tag ' + (x.rank <= 2 ? 'ok' : x.rank >= 9 ? 'bad' : 'unk') }, v) }, { k: 'asset_also_candidate_for', label: 'Also candidate for # other lines', n: 1 },
    { k: 'gross_potential_per_unit', label: 'Gross potential / unit (not savings)', n: 1 }], { maxh: 480 })));
};

V.finance = async (el) => {
  const d = await api('/api/readiness');
  el.append(h('h2', {}, 'Inventory, stores & finance — module readiness'), h('div', { class: 'note' }, 'PO/DO and a fleet snapshot are not a stock ledger: no stock quantity, stock valuation (FIFO), depreciation or NBV is calculated without the corresponding ERP exports. ERP valuation configuration (offline FIFO keyed by SBU/TB Group + Location + Item) is context only.'),
    h('div', { class: 'card' }, table(d.modules, [{ k: 'module', label: 'Module' }, { k: 'available', label: 'Status', f: v => v ? h('span', { class: 'tag ok' }, 'available') : h('span', { class: 'tag warn' }, 'unavailable') }, { k: 'requires', label: 'Requires (field / export)' }, { k: 'unlocks', label: 'Decision unlocked' }])));
};

V.actions = async (el) => {
  const d = await api('/api/actions');
  const st = { tier: '', status: 'open', kind: '' };
  const box = h('div', {});
  const draw = () => {
    const L = d.actions.filter(a => (!st.tier || a.tier === st.tier) && (!st.status || a.status === st.status) && (!st.kind || a.kind === st.kind));
    box.replaceChildren(table(L, [{ k: 'action_id', label: 'ID' }, { k: 'tier', label: 'Tier', f: v => h('span', { class: 'tag ' + v }, v) }, { k: 'kind', label: 'Type' },
      { k: 'title', label: 'Issue', f: (v, a) => h('a', { onclick: () => showAction(a) }, v) }, { k: 'impact', label: 'Impact' }, { k: 'department', label: 'Dept' }, { k: 'ref_count', label: 'Refs', n: 1 }, { k: 'status', label: 'Status', f: tagFor }, { k: 'updated_at', label: 'Updated' }], { maxh: 620 }));
  };
  const sel = (k, vals) => h('select', { onchange: e => { st[k] = e.target.value; draw(); } }, h('option', { value: '' }, 'all'), vals.map(v => h('option', { value: v, selected: st[k] === v }, v)));
  el.append(h('h2', {}, 'Management action centre'), h('div', { class: 'note' }, 'P1 verified issue with measurable exposure · P2 verified issue · P3 hypothesis needing verification · P4 data quality. Local workflow only — nothing is written to the ERP, no PO is cancelled.'),
    h('div', { class: 'tbl-tools' }, 'Tier ', sel('tier', ['P1', 'P2', 'P3', 'P4']), ' Status ', sel('status', ['open', 'reviewed', 'resolved', 'dismissed']), ' Type ', sel('kind', ['verified_issue', 'hypothesis', 'data_quality']), exportBtns('actions')), box);
  draw();
};
async function showAction(a) {
  const hist = await api('/api/action_history', { key: a.action_key });
  const note = h('textarea', { rows: 3, style: 'width:100%' }, a.notes || '');
  const s = h('select', {}, ['open', 'reviewed', 'resolved', 'dismissed'].map(v => h('option', { value: v, selected: v === a.status }, v)));
  const refs = a.refs.map(r => a.ref_type === 'asset' ? h('a', { onclick: () => showAsset(r) }, r.replace(/^ID:/, '')) : h('code', {}, r));
  openDrawer(h('h2', {}, `${a.action_id} · ${a.title}`), h('div', { class: 'kv' }, h('div', {}, 'Tier / type'), h('div', {}, `${a.tier} · ${a.kind}`), h('div', {}, 'Reason'), h('div', {}, a.reason), h('div', {}, 'Evidence'), h('div', {}, a.evidence),
    h('div', {}, 'Next step'), h('div', {}, a.next_step), h('div', {}, 'Impact'), h('div', {}, a.impact || '—'), h('div', {}, 'Responsible dept (from data)'), h('div', {}, a.department || '—'), h('div', {}, 'Rule'), h('div', {}, a.rule)),
    h('h3', {}, `References (${a.ref_count})`), h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px' }, refs),
    h('h3', {}, 'Workflow'), s, note, h('button', { onclick: async () => { await post('/api/actions/status', { action_key: a.action_key, status: s.value, note: note.value }); closeDrawer(); route(); } }, 'Save'),
    h('h3', {}, 'History'), table(hist.history, [{ k: 'at', label: 'At' }, { k: 'status', label: 'Status' }, { k: 'note', label: 'Note' }]));
}

V.review = async (el) => {
  const tab = localStorage.getItem('aicRev') || 'vocab';
  el.append(h('h2', {}, 'Review queue & master-data governance'), h('div', { class: 'tabs' }, [['vocab', 'Vocabulary'], ['dups', 'Possible duplicates'], ['links', 'PO/DO links'], ['decisions', 'Decision log & undo']].map(([k, l]) => h('a', { class: k === tab ? 'active' : '', onclick: () => { localStorage.setItem('aicRev', k); route(); } }, l))));
  const after = async (p) => { try { await p; route(); } catch (e) { alert(e.message); } };
  if (tab === 'vocab') {
    const d = await api('/api/review/vocab');
    el.append(h('div', { class: 'note' }, 'Ordered by review class then source frequency. Fuzzy suggestions are never applied automatically. Approvals are persisted, scoped and reapplied on every refresh; undo in the Decision log.'),
      h('div', { class: 'card' }, h('h3', {}, 'Reference coverage'), table(d.coverage, [{ k: 'field', label: 'Field' }, { k: 'match_class', label: 'Class', f: tagFor }, { k: 'distinct_terms', label: 'Distinct terms', n: 1 }, { k: 'rows', label: 'Rows', n: 1 }], { maxh: 220 })),
      h('div', { class: 'card' }, exportBtns('vocab'), table(d.queue, [{ k: 'field', label: 'Field' }, { k: 'raw', label: 'Raw label', f: v => h('code', {}, JSON.stringify(v)) }, { k: 'rows', label: 'Rows', n: 1 }, { k: 'roles', label: 'Sources' },
        { k: 'match_class', label: 'Class', f: tagFor }, { k: 'semantic_role', label: 'Role' }, { k: 'canonical', label: 'Canonical' }, { k: 'suggestion', label: 'Suggestion', f: (v, x) => v ? `${v} (${x.score ?? ''})` : '' },
        { k: 'act', label: 'Decide', v: () => '', f: (v, x) => vocabActions(x, after) }], { maxh: 600 })));
  } else if (tab === 'dups') {
    const d = await api('/api/review/duplicates');
    el.append(h('div', { class: 'card' }, h('div', { class: 'note' }, 'Shared serial/registration or IDs differing only by punctuation/leading zeros. Same make/model alone is never evidence of the same machine.'), exportBtns('duplicates'),
      table(d.candidates, [{ k: 'a', label: 'Record A' }, { k: 'b', label: 'Record B' }, { k: 'evidence', label: 'Evidence' }, { k: 'contradictions', label: 'Contradictions', f: v => v.join(', ') }, { k: 'x', label: 'Decide', v: () => '', f: (v, x) => h('span', {},
        h('button', { onclick: () => after(post('/api/review/match', { kind: 'asset_same', key_a: x.key_a, key_b: x.key_b })) }, 'Same asset'), ' ', h('button', { class: 'sec', onclick: () => after(post('/api/review/match', { kind: 'asset_different', key_a: x.key_a, key_b: x.key_b })) }, 'Different')) }])));
  } else if (tab === 'links') {
    const d = await api('/api/review/links');
    el.append(h('div', { class: 'card' }, h('div', { class: 'note' }, 'Ambiguous / probable / contradictory DO→PO links. Choose the PO line only with documentary evidence.'),
      table(d.links, [{ k: 'do_no', label: 'DO' }, { k: 'do_line_no', label: 'Line' }, { k: 'po_no', label: 'PO ref' }, { k: 'description', label: 'DO description' }, { k: 'qty_issued', label: 'Qty', n: 1 }, { k: 'link_class', label: 'Class', f: tagFor }, { k: 'evidence', label: 'Evidence' },
        { k: 'x', label: 'Approve link to PO line', v: () => '', f: (v, x) => { const s = h('select', {}, x.candidates.map(c => h('option', { value: c.po_line_key, selected: c.po_line_key === x.po_line_key }, `${c.po_line_no}: ${c.description || ''} (${c.qty} ${c.uom || ''})`))); return h('span', {}, s, ' ', h('button', { onclick: () => after(post('/api/review/match', { kind: 'po_do_link', key_a: x.do_line_key, key_b: s.value })) }, 'Approve'), ' ', x.po_line_key ? h('button', { class: 'sec', onclick: () => after(post('/api/review/match', { kind: 'po_do_reject', key_a: x.do_line_key, key_b: x.po_line_key })) }, 'Reject proposed') : ''); } }])));
  } else {
    const d = await api('/api/review/decisions');
    el.append(h('div', { class: 'card' }, h('h3', {}, 'Value decisions'), table(d.values, [{ k: 'id', label: '#' }, { k: 'field', label: 'Field' }, { k: 'raw_norm', label: 'Raw' }, { k: 'decision', label: 'Decision' }, { k: 'canonical_value', label: 'Canonical' }, { k: 'semantic_role', label: 'Role' }, { k: 'scope_json', label: 'Scope' }, { k: 'decided_at', label: 'At' }, { k: 'active', label: 'Active', f: v => v ? 'yes' : 'undone' },
      { k: 'u', label: '', v: () => '', f: (v, x) => x.active ? h('button', { class: 'sec', onclick: () => after(post('/api/review/undo', { type: 'value', id: x.id })) }, 'Undo') : '' }])),
      h('div', { class: 'card' }, h('h3', {}, 'Match decisions'), table(d.matches, [{ k: 'id', label: '#' }, { k: 'kind', label: 'Kind' }, { k: 'key_a', label: 'A' }, { k: 'key_b', label: 'B' }, { k: 'decided_at', label: 'At' }, { k: 'active', label: 'Active', f: v => v ? 'yes' : 'undone' },
        { k: 'u', label: '', v: () => '', f: (v, x) => x.active ? h('button', { class: 'sec', onclick: () => after(post('/api/review/undo', { type: 'match', id: x.id })) }, 'Undo') : '' }])));
  }
};
function vocabActions(x, after) {
  const field = x.field;
  if (field === 'status') {
    const dims = { usage: ['', 'confirmed_working', 'confirmed_idle'], op_condition: ['', 'operational', 'maintenance', 'breakdown'], availability: ['', 'confirmed_available', 'committed', 'unavailable'], lifecycle: ['', 'retired'] };
    const sels = Object.fromEntries(Object.entries(dims).map(([k, vals]) => [k, h('select', { title: k }, vals.map(v => h('option', { value: v }, v || `${k}: unknown`)))]));
    return h('span', {}, Object.values(sels), ' ', h('button', { onclick: () => { const m = {}; for (const [k, s] of Object.entries(sels)) if (s.value) m[k] = s.value; after(post('/api/review/value', { field, raw: x.raw, decision: 'map', canonical: JSON.stringify(m) })); } }, 'Map'));
  }
  const inp = h('input', { type: 'text', placeholder: 'canonical value', value: x.suggestion || '', style: 'width:120px' });
  const scope = field === 'make' ? h('label', { class: 'small', title: 'Limit this alias to rows of the same type' }, h('input', { type: 'checkbox' }), 'only for type…') : '';
  const typeInp = h('input', { type: 'text', placeholder: 'type', style: 'width:80px' });
  return h('span', {}, inp, ' ', h('button', { onclick: () => { const sc = scope && scope.querySelector('input').checked && typeInp.value ? { type: typeInp.value } : null; after(post('/api/review/value', { field, raw: x.raw, decision: 'map', canonical: inp.value, semantic_role: 'brand', scope: sc })); } }, 'Map'), ' ',
    field === 'make' ? h('select', { onchange: e => e.target.value && after(post('/api/review/value', { field, raw: x.raw, decision: 'not_a_make', semantic_role: e.target.value })) }, h('option', { value: '' }, 'Not a make…'), ['vendor_or_company', 'capacity', 'status', 'placeholder', 'product_family'].map(v => h('option', { value: v }, v))) : '',
    ' ', h('button', { class: 'sec', onclick: () => after(post('/api/review/value', { field, raw: x.raw, decision: 'reject' })) }, 'Reject suggestion'), scope, field === 'make' ? typeInp : '');
}

V.import = async (el) => {
  const d = await api('/api/imports');
  el.append(h('h2', {}, 'Import, data quality & audit'));
  const box = h('div', {});
  const file = h('input', { type: 'file', accept: '.xlsx,.csv' });
  file.onchange = async () => {
    const f = file.files[0]; if (!f) return;
    box.replaceChildren(h('div', { class: 'muted' }, 'Profiling locally…'));
    try { const r = await post('/api/import/upload', await f.arrayBuffer(), true, { 'X-Filename': f.name }); wizard(box, r, d); } catch (e) { box.replaceChildren(h('div', { class: 'errbox' }, e.message, ' — previously imported data is unchanged.')); }
  };
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Import an export (Asset management, PO released, DO issued, optional Site master)'),
    h('div', { class: 'small muted' }, 'Files are read on this computer only. Original bytes are kept read-only with a SHA-256 hash; re-importing the same file is a no-op. You do not need to rename or rearrange exports. .xlsx and .csv accepted; macro workbooks are refused.'),
    file, d.inbox.length ? h('div', { class: 'small' }, 'Or from the private inbox folder: ', d.inbox.map(i => h('a', { onclick: async () => { box.replaceChildren('Profiling…'); try { wizard(box, await post('/api/import/inbox', { name: i.name }), d); } catch (e) { box.replaceChildren(h('div', { class: 'errbox' }, e.message)); } } }, i.name + ' '))) : '', box));
  const q = await api('/api/quality');
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Import history'), table(q.batches, [{ k: 'batch_id', label: '#' }, { k: 'role', label: 'Role' }, { k: 'file_name', label: 'File' }, { k: 'as_of_date', label: 'As of', f: (v, x) => h('span', {}, v, ' ', h('span', { class: 'muted small' }, `(${x.as_of_source})`), ' ', h('a', { class: 'small', onclick: async () => { const nv = prompt('Snapshot/report date (YYYY-MM-DD or DD-MM-YYYY)', v); if (nv) { await post('/api/import/as_of', { batch_id: x.batch_id, as_of: nv }); route(); } } }, 'edit')) },
    { k: 'imported_at', label: 'Imported' }, { k: 'status', label: 'Status', f: tagFor }, { k: 'sha256', label: 'SHA-256', f: v => h('code', { title: v }, v.slice(0, 12)) }, { k: 'parser_version', label: 'Parser' },
    { k: 'x', label: '', v: () => '', f: (v, x) => x.status === 'committed' ? h('button', { class: 'warn', onclick: async () => { const r = prompt('Roll back this batch? It stays stored and can be restored. Reason:'); if (r != null) { await post('/api/import/rollback', { batch_id: x.batch_id, reason: r }); route(); } } }, 'Roll back') : h('button', { class: 'sec', onclick: async () => { try { await post('/api/import/restore', { batch_id: x.batch_id }); route(); } catch (e) { alert(e.message); } } }, 'Restore') }])));
  el.append(h('div', { class: 'grid two' },
    h('div', { class: 'card' }, h('h3', {}, 'Sheet structure'), table(q.sheets, [{ k: 'batch_id', label: '#' }, { k: 'sheet_name', label: 'Sheet' }, { k: 'header_row', label: 'Header row', n: 1 }, { k: 'header_depth', label: 'Header depth', n: 1 }, { k: 'data_rows', label: 'Data rows', n: 1 }, { k: 'excluded_rows', label: 'Excluded', n: 1 }, { k: 'hidden_rows', label: 'Hidden rows', n: 1 }, { k: 'merged_ranges', label: 'Merged', n: 1 }, { k: 'formula_cells', label: 'Formulas', n: 1 }, { k: 'formula_errors', label: 'Errors', n: 1 }], { maxh: 260 }),
      h('h3', {}, 'Excluded rows (explained)'), table(q.row_kinds.filter(r => r.kind !== 'data'), [{ k: 'batch_id', label: '#' }, { k: 'kind', label: 'Kind' }, { k: 'reason', label: 'Reason' }, { k: 'n', label: 'Rows', n: 1 }], { maxh: 220 })),
    h('div', { class: 'card' }, h('h3', {}, 'Data-quality summary'), table(q.issue_summary, [{ k: 'phase', label: 'Phase' }, { k: 'severity', label: 'Severity', f: v => h('span', { class: 'tag ' + (v === 'error' ? 'bad' : v === 'warning' ? 'warn' : '') }, v) }, { k: 'code', label: 'Code' }, { k: 'n', label: 'Count', n: 1 }], { maxh: 260 }),
      h('h3', {}, 'Canonical field fill (asset observations)'), q.field_fill[0] ? h('div', { class: 'kv' }, Object.entries(q.field_fill[0]).map(([k, v]) => [h('div', {}, k), h('div', {}, `${v}${k !== 'n' && q.field_fill[0].n ? ` (${Math.round(100 * v / q.field_fill[0].n)}%)` : ''}`)])) : '')));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'All data-quality issues (with source coordinates)'), exportBtns('dq_issues'), table(q.issues, [{ k: 'severity', label: 'Sev' }, { k: 'code', label: 'Code' }, { k: 'message', label: 'Message' }, { k: 'batch_id', label: 'Batch', n: 1 }, { k: 'sheet_name', label: 'Sheet' }, { k: 'row_num', label: 'Row', n: 1 }, { k: 'column_name', label: 'Column' }], { maxh: 360 })));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Confirmed field mappings (versioned by header signature)'), table(q.mappings, [{ k: 'role', label: 'Role' }, { k: 'signature', label: 'Signature' }, { k: 'source_column', label: 'Source column' }, { k: 'target_field', label: 'Canonical field', f: v => v || h('span', { class: 'muted' }, 'kept as raw') }, { k: 'options_json', label: 'Options' }, { k: 'method', label: 'Method' }, { k: 'updated_at', label: 'Updated' }], { maxh: 300 })));
  const bk = await api('/api/backups');
  el.append(h('div', { class: 'grid two' },
    h('div', { class: 'card' }, h('h3', {}, 'Backup & restore (local only)'), h('button', { onclick: async () => { const r = await post('/api/backup'); alert('Backup created: ' + r.file); route(); } }, 'Create backup'),
      table(bk.backups, [{ k: 'file', label: 'File' }, { k: 'bytes', label: 'Bytes', n: 1 }, { k: 'modified', label: 'Modified' }, { k: 'r', label: '', v: () => '', f: (v, x) => h('button', { class: 'sec', onclick: async () => { if (confirm('Restore ' + x.file + '? A safety backup of the current state is made first.')) { try { const r = await post('/api/restore', { file: x.file }); alert('Restored. Safety copy: ' + r.safety_copy); route(); } catch (e) { alert(e.message); } } } }, 'Restore') }], { maxh: 220 })),
    h('div', { class: 'card' }, h('h3', {}, 'Assumptions / decisions register'), table(q.assumptions, [{ k: 'topic', label: 'Topic' }, { k: 'assumption', label: 'Assumption' }, { k: 'impact', label: 'Impact' }, { k: 'status', label: 'Status' }], { maxh: 200 }), assumptionForm())));
  const au = await api('/api/audit');
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Audit trail & network guard log'), au.blocked_network.length ? h('div', { class: 'errbox' }, `${au.blocked_network.length} outbound network attempts were BLOCKED in this session.`) : h('div', { class: 'small muted' }, 'No outbound network attempts recorded in this session.'),
    table(au.events, [{ k: 'at', label: 'At' }, { k: 'event', label: 'Event' }, { k: 'detail_json', label: 'Detail', f: v => h('code', { class: 'small' }, (v || '').slice(0, 220)) }], { maxh: 320 })));
};
function assumptionForm() {
  const t = h('input', { type: 'text', placeholder: 'topic' }), a = h('input', { type: 'text', placeholder: 'assumption / decision', style: 'width:50%' }), i = h('input', { type: 'text', placeholder: 'impact' });
  return h('div', { class: 'tbl-tools' }, t, a, i, h('button', { onclick: async () => { if (!t.value || !a.value) return; await post('/api/assumption', { topic: t.value, assumption: a.value, impact: i.value }); route(); } }, 'Add'));
}
function wizard(box, r, d) {
  const p = r.profile;
  const state = { role: null, sheets: new Set(), mapping: {} };
  const sheets = p.sheets.filter(s => !s.empty && !s.error);
  const best = sheets.slice().sort((a, b) => Math.max(...Object.values(b.role_fit)) - Math.max(...Object.values(a.role_fit)))[0];
  state.role = best ? best.suggested_role : 'asset';
  if (best) state.sheets.add(best.sheet);
  const asof = h('input', { type: 'text', value: p.detected_as_of || '', placeholder: 'YYYY-MM-DD' });
  const kind = h('select', {}, h('option', { value: 'full_snapshot' }, 'Full snapshot'), h('option', { value: 'incremental' }, 'Incremental / partial'));
  const roleSel = h('select', { onchange: async e => { state.role = e.target.value; box.replaceChildren('Re-profiling for role…'); const rr = await post('/api/import/reprofile', { token: r.token, role: state.role }); rr.profile.file_name = p.file_name; wizard(box, rr, d); setTimeout(() => { const s = box.querySelector('select'); if (s) s.value = state.role; }, 0); } },
    Object.entries(d.roles).map(([k, l]) => h('option', { value: k, selected: k === state.role }, l)));
  const parts = [h('h3', {}, `${p.file_name} — ${(p.size_bytes / 1024).toFixed(1)} KB`), h('div', { class: 'small muted' }, 'SHA-256 ', h('code', {}, p.sha256)),
    p.warnings.map(w => h('div', { class: 'warnbox' }, w)),
    h('div', { class: 'tbl-tools' }, 'Source role ', roleSel, ' Report / snapshot date ', asof, h('span', { class: 'small muted' }, p.detected_as_of ? ` (detected from ${p.as_of_source})` : ' (not detected — enter it, otherwise import date is used)'), ' ', kind)];
  p.sheets.forEach(s => {
    if (s.empty || s.error) { parts.push(h('div', { class: 'muted small' }, `Sheet "${s.sheet}": ${s.error || 'empty'}`)); return; }
    const chk = h('input', { type: 'checkbox', checked: state.sheets.has(s.sheet), onchange: e => e.target.checked ? state.sheets.add(s.sheet) : state.sheets.delete(s.sheet) });
    state.mapping[s.sheet] = {};
    const fieldOpts = Object.entries(d.dictionary[state.role] || {});
    const mrows = s.columns.map(c => {
      const m = s.mapping[c.column] || {};
      state.mapping[s.sheet][c.column] = { target: m.target || null, options: m.options || {}, method: m.method };
      const sel = h('select', { onchange: e => { state.mapping[s.sheet][c.column].target = e.target.value || null; state.mapping[s.sheet][c.column].method = 'user'; } }, h('option', { value: '' }, '— keep as raw only —'), fieldOpts.map(([k, v]) => h('option', { value: k, selected: k === m.target, title: v.description }, `${k} (${v.type})`)));
      const fd = c.merged_cells ? h('label', { class: 'small', title: 'Merged cells: fill value down within the merged group only (verify grouping semantics)' }, h('input', { type: 'checkbox', checked: !!(m.options || {}).fill_down_merged, onchange: e => state.mapping[s.sheet][c.column].options.fill_down_merged = e.target.checked }), ` fill merged (${c.merged_cells})`) : '';
      const mult = h('select', { title: 'Unit multiplier for amounts stated in lakh/crore', onchange: e => { if (e.target.value) state.mapping[s.sheet][c.column].options.multiplier = Number(e.target.value); else delete state.mapping[s.sheet][c.column].options.multiplier; } }, [['', '×1'], ['100000', '×lakh'], ['10000000', '×crore'], ['1000', '×thousand']].map(([v, l]) => h('option', { value: v, selected: String((m.options || {}).multiplier || '') === v }, l)));
      return h('tr', {}, h('td', {}, c.column, c.hidden ? h('span', { class: 'tag warn' }, 'hidden col') : ''), h('td', {}, sel, ' ', h('span', { class: 'small muted' }, m.method || '')), h('td', {}, fd, ' ', mult), h('td', { class: 'n' }, c.filled), h('td', { class: 'n' }, c.missing), h('td', { class: 'n' }, c.distinct), h('td', { class: 'small' }, c.examples.join(' | ')));
    });
    parts.push(h('div', { class: 'card' }, h('label', {}, chk, h('b', {}, ` Sheet "${s.sheet}"`), ` ${s.state !== 'visible' ? '(' + s.state + ')' : ''}`),
      h('div', { class: 'small muted' }, `Header row ${s.header_row} (depth ${s.header_depth}); data rows ${s.data_rows}; rows by kind ${JSON.stringify(s.row_kinds)}; hidden rows ${s.hidden_rows}; merged ranges ${s.merged_ranges}; formulas ${s.formula_cells} (errors ${s.formula_errors}, missing cached ${s.missing_cached}). Role fit: ${JSON.stringify(s.role_fit)}`),
      s.title_text ? h('div', { class: 'small' }, 'Title text: ', s.title_text) : '', s.schema_drift ? h('div', { class: 'warnbox' }, s.schema_drift) : '',
      h('div', { class: 'tbl-wrap', style: 'max-height:340px' }, h('table', {}, h('thead', {}, h('tr', {}, ['Source column', 'Canonical field', 'Options', 'Filled', 'Missing', 'Distinct', 'Examples'].map(x => h('th', {}, x)))), h('tbody', {}, mrows))),
      h('details', {}, h('summary', {}, `Excluded rows (${s.excluded_examples.length} shown)`), table(s.excluded_examples, [{ k: 'row', label: 'Row', n: 1 }, { k: 'kind', label: 'Kind' }, { k: 'reason', label: 'Reason' }])),
      h('details', {}, h('summary', {}, 'Preview (first 15 data rows, local only)'), table(s.preview, Object.keys(s.preview[0] || {}).map(k => ({ k, label: k })), { maxh: 260 }))));
  });
  const res = h('div', {});
  parts.push(h('button', { onclick: async (e) => {
    e.target.disabled = true; res.replaceChildren('Importing and rebuilding…');
    try { const out = await post('/api/import/commit', { token: r.token, role: state.role, sheets: [...state.sheets], mapping: state.mapping, as_of: asof.value, snapshot_kind: kind.value });
      res.replaceChildren(h('div', { class: out.status === 'duplicate' ? 'warnbox' : 'note' }, out.status === 'duplicate' ? out.message : `Committed batch #${out.batch_id} (as of ${out.as_of}). Rows: ${JSON.stringify(out.rows)}. Rebuild: ${JSON.stringify(out.build)}`)); loadStatus();
    } catch (er) { res.replaceChildren(h('div', { class: 'errbox' }, er.message, ' — nothing was committed; previous data retained.')); e.target.disabled = false; }
  } }, 'Validate & commit import'), res);
  box.replaceChildren(...parts);
}

V.knowledge = async (el) => {
  const d = await api('/api/knowledge');
  const tab = localStorage.getItem('aicKn') || 'brand_dictionary';
  el.append(h('h2', {}, 'Equipment & company knowledge centre'),
    h('div', { class: 'note' }, 'Public reference data is versioned in reference/. Internal vocabulary from Types.xlsx is held only in the private DB (', `${d.internal.internal_type_terms} type terms, ${d.internal.internal_make_terms} make terms, ${d.internal.observed_combinations} observed combinations`, '). Grouped catalogue listings are never expanded into make×model pairs.'),
    h('div', { class: 'warnbox' }, 'Public knowledge update runs as a SEPARATE process (sandboxed away from private data). Start it with launch/update_public_knowledge (.command on macOS, .bat on Windows). It only fetches allowlisted public catalogue URLs; it never sends company data or derived search terms. This dashboard keeps working offline.'),
    h('div', { class: 'tabs' }, Object.keys(d.tables).map(k => h('a', { class: k === tab ? 'active' : '', onclick: () => { localStorage.setItem('aicKn', k); route(); } }, k)), h('a', { class: tab === '_research' ? 'active' : '', onclick: () => { localStorage.setItem('aicKn', '_research'); route(); } }, 'public research runs')));
  if (tab === '_research') {
    const pr = d.public_research;
    el.append(pr.error ? h('div', { class: 'muted' }, 'No research run yet.') : h('div', {}, h('div', { class: 'card' }, h('h3', {}, 'Runs'), table(pr.runs || [], Object.keys((pr.runs || [])[0] || {}).map(k => ({ k, label: k })))),
      h('div', { class: 'card' }, h('h3', {}, 'Quarantined evidence (untrusted until reviewed)'), table(pr.evidence || [], Object.keys((pr.evidence || [])[0] || {}).map(k => ({ k, label: k })), { maxh: 400 }))));
  } else {
    const rows = d.tables[tab] || [];
    el.append(h('div', { class: 'card' }, table(rows, Object.keys(rows[0] || {}).map(k => ({ k, label: k, f: v => (typeof v === 'string' && v.startsWith('https://')) ? h('span', { class: 'small' }, v) : v })), { maxh: 600 })));
  }
};

V.metrics = async (el) => {
  const d = await api('/api/metrics');
  el.append(h('h2', {}, 'Metric dictionary & calculation contract'), h('div', { class: 'note' }, 'Every KPI is computed in one tested semantic layer (aic/analytics/engine.py). Unknown is not zero: a KPI that cannot be computed defensibly shows "Unavailable — missing …".'),
    h('div', { class: 'card' }, table(d.kpis, [{ k: 'label', label: 'Metric' }, { k: 'unit', label: 'Unit' }, { k: 'definition', label: 'Definition / evidence requirement' }, { k: 'population', label: 'Population' }, { k: 'status', label: 'Status', f: tagFor }, { k: 'missing', label: 'Missing input' }, { k: 'drill', label: 'Drill key' }])),
    h('div', { class: 'card' }, h('h3', {}, 'Headline status'), h('div', {}, d.headline_doc)));
};

/* ---------------- shell ---------------- */
const NAV = [['Asset management', [['ops', '‹ Asset Management'], ['viz', 'Visualize (operations)'], ['total', 'Total assets'], ['monthwise', 'Month-wise assets']]], ['Management', [['overview', 'Executive overview'], ['sites', 'Sites & departments'], ['trees', 'Hierarchy trees'], ['assets', 'Asset explorer']]],
  ['Operations', [['procurement', 'Procurement & dispatch'], ['idle', 'Idle & availability'], ['redeploy', 'Redeployment'], ['finance', 'Inventory & finance']]],
  ['Governance', [['actions', 'Action centre'], ['review', 'Review queue'], ['import', 'Import & data quality'], ['knowledge', 'Knowledge centre'], ['metrics', 'Metric dictionary']]]];
function renderNav(cur) { $('#nav').replaceChildren(...NAV.map(([g, items]) => h('div', {}, h('div', { class: 'grp' }, g), items.map(([k, l]) => h('a', { href: '#' + k, class: k === cur ? 'active' : '' }, l))))); }

async function loadStatus() {
  const s = await api('/api/status');
  S.status = s;
  $('#demo').hidden = s.mode !== 'demo';
  const p = s.privacy, st = p.selftest || {};
  const ok = p.in_process_guard && st.outbound_blocked && st.dns_blocked;
  const pill = $('#offline');
  pill.className = 'pill ' + (ok ? 'ok' : 'bad');
  pill.textContent = ok ? 'Private · offline' : 'Privacy check failed';
  pill.title = ok ? `Internet access is blocked for this app (${p.os_isolation === 'none' ? 'in-app guard' : 'operating-system sandbox + in-app guard'}). Your data stays on this computer.`
    : 'The privacy self-test did not pass. Details: ' + JSON.stringify(p);
  const ov = await api('/api/overview', { f: {} }).catch(() => null);
  if (ov) {
    S.status.asof = ov.as_of;
    const sel = $('#asof');
    sel.replaceChildren(h('option', { value: '' }, `Latest (${ov.snapshot_dates.slice(-1)[0] || 'today'})`), ...ov.snapshot_dates.slice().reverse().map(d => h('option', { value: d, selected: d === S.asof }, d)), h('option', { value: '_custom' }, 'Custom date…'));
    $('#fresh').textContent = `Last refresh ${s.last_build || '—'}`;
  }
  if (s.warnings.length) $('#fresh').textContent += ' ⚠ ' + s.warnings.join(' ');
}
$('#asof').onchange = (e) => { let v = e.target.value; if (v === '_custom') { v = prompt('Reporting date (YYYY-MM-DD)') || ''; } S.asof = v; localStorage.setItem('aicAsOf', v); loadStatus().then(route); };
$('#shutdown').onclick = async () => { if (confirm('Stop the local Asset Intelligence server?')) { await post('/api/shutdown'); document.body.replaceChildren(h('div', { class: 'empty' }, 'Server stopped. You can close this tab.')); } };

let LAST_VIEW = null;
async function route() {
  const v = (location.hash || '#ops').slice(1).split('?')[0];
  if (LAST_VIEW !== null && v !== LAST_VIEW) window.scrollTo(0, 0);   // a different screen starts at the top
  LAST_VIEW = v;
  document.body.classList.toggle('ops-mode', ['ops', 'total', 'monthwise'].includes(v));
  renderNav(v);
  if (typeof renderTopNav === 'function') renderTopNav(v);
  const el = $('#view');
  el.classList.add('loading');
  try {
    await renderFilters(v);
    const box = h('div', {});
    await (V[v] || V.ops)(box);
    el.replaceChildren(box);
  } catch (e) { el.replaceChildren(h('div', { class: 'errbox' }, 'Error: ' + e.message)); }
  el.classList.remove('loading');
}
window.addEventListener('hashchange', route);
// first render only after every script (ops.js, sources.js, dash.js) has loaded
window.addEventListener('DOMContentLoaded', () => loadStatus().then(route).catch(e => $('#view').replaceChildren(h('div', { class: 'errbox' }, 'Cannot reach local server: ' + e.message))));
