'use strict';
/* Operational Asset Management screen (default), Add form, asset profile and Visualize analytics.
   Uses helpers from app.js (h, sv, api, post, openDrawer, closeDrawer, table, hbar, fmtN, tagFor, V). */
const OS = { f: JSON.parse(localStorage.getItem('aicOF') || '{}'), sort: localStorage.getItem('aicOSort') || 'recent', page: 1,
  size: +(localStorage.getItem('aicOSize') || 25), compact: localStorage.getItem('aicOCompact') === '1', adv: false, opts: null };
const OPF = { proc: 'Procurement', log: 'Logistics', op: 'Status', site: 'Site', dept: 'Department', type: 'Type', make: 'Make', vendor: 'Vendor', foc: 'FOC' };
const OPF_ADV = { currency: 'Record currency', po_state: 'PO number', grn_state: 'GRN', model: 'Model', credit: 'Credit period', origin: 'Record origin', site_state: 'Site state', site_status: 'Site status', status: 'Record status' };
const DQF = { any: 'Any data-quality warning', review: 'Flagged for review', placeholder: 'PO/GRN pending', conflict: 'Import conflict', link: 'Possible link to import',
  no_site: 'No site', awaiting_verification: 'Site awaiting verification', eta_passed: 'ETA passed', not_assessed: 'Status not assessed', physical: 'Verified physical', inactive_site: 'At inactive site' };
const SORTS = [['recent', 'Recently added'], ['oldest', 'Oldest added'], ['updated', 'Recently updated'], ['proc', 'Procurement stage'], ['site', 'Site'], ['dept', 'Department'],
  ['proc_pending', 'Longest pending procurement'], ['idle', 'Longest idle'], ['type', 'Type'], ['make', 'Make'], ['model', 'Model'], ['asset_id', 'Asset ID']];
const OPSTAT = [['active', 'Active'], ['inactive', 'Inactive'], ['idle', 'Idle'], ['maintenance', 'Under Maintenance']];
const saveOF = () => { localStorage.setItem('aicOF', JSON.stringify(OS.f)); };
const fmtT = t => t ? String(t).slice(0, 16) : '—';
const err = e => alert(e.message || e);

function drillOps(f) { OS.f = { ...f }; OS.page = 1; saveOF(); if (location.hash === '#ops') route(); else location.hash = 'ops'; }

async function opCall(path, data) {
  const r = await post(path, data);
  if (r && r.error) { if (r.conflict) { alert(r.error); route(); return null; } throw new Error(r.error); }
  return r;
}

/* ---------------- multiselect for ops filters ---------------- */
function msel(k, label, options) {
  const sel = new Set([].concat(OS.f[k] || []));
  const btn = h('button', { class: 'ms-btn' + (sel.size ? ' on' : '') }, label + (sel.size ? ` (${sel.size})` : '') + ' ▾');
  const wrap = h('span', { class: 'ms' }, btn);
  btn.onclick = (ev) => {
    ev.stopPropagation();
    document.querySelectorAll('.ms-pop').forEach(p => p.remove());
    const list = h('div', {});
    const draw = (q) => list.replaceChildren(...(options || []).filter(o => !q || String(o.label).toLowerCase().includes(q)).slice(0, 300).map(o =>
      h('label', {}, h('input', { type: 'checkbox', checked: sel.has(String(o.value)), onchange: e => e.target.checked ? sel.add(String(o.value)) : sel.delete(String(o.value)) }), o.label, h('span', { class: 'c' }, o.count ?? ''))));
    draw('');
    const pop = h('div', { class: 'ms-pop', onclick: e => e.stopPropagation() }, h('input', { type: 'search', placeholder: 'Find…', oninput: e => draw(e.target.value.toLowerCase()) }), list,
      h('div', { class: 'tbl-tools' }, h('button', { onclick: () => { if (sel.size) OS.f[k] = [...sel]; else delete OS.f[k]; OS.page = 1; saveOF(); pop.remove(); route(); } }, 'Apply'),
        h('button', { class: 'sec', onclick: () => { delete OS.f[k]; saveOF(); pop.remove(); route(); } }, 'Clear')));
    wrap.append(pop);
  };
  return wrap;
}
document.addEventListener('click', () => document.querySelectorAll('.ms-pop').forEach(p => p.remove()));

/* ---------------- Asset Management screen ---------------- */
V.ops = async (el) => {
  const [opts, data, src, tot] = await Promise.all([api('/api/ops/options'), api('/api/ops/assets', { f: OS.f, sort: OS.sort, page: OS.page, size: OS.size }), api('/api/sources'),
    api('/api/sources/total').catch(() => null)]);
  OS.opts = opts;
  OS.page = data.page;
  if (OS.dim == null) OS.dim = localStorage.getItem('aicDim') || 'site';
  const search = h('input', { type: 'search', class: 'ops-search', placeholder: 'Search asset ID, PO, GRN, model, vendor, site…', value: OS.f.q || '', 'aria-label': 'Search assets',
    onkeydown: e => { if (e.key === 'Enter') { OS.f.q = e.target.value; if (!OS.f.q) delete OS.f.q; OS.page = 1; saveOF(); route(); } } });
  const loaded = SRC_ORDER.filter(r => src.sources[r].current.length).length;
  const showPanel = Object.keys(SRC.staged).length || Object.keys(SRC.busy).length || SRC.analysing || loaded < 3 || SRC.collapsed === '0';
  const openPanel = () => { SRC.collapsed = '0'; localStorage.setItem('aicSrcCollapsed', '0'); route().then(() => document.querySelector('.spanel')?.scrollIntoView({ behavior: 'smooth', block: 'start' })); };
  const asof = document.querySelector('#asof')?.selectedOptions[0]?.textContent || '';
  const top = h('div', { class: 'pg' },
    h('div', {}, h('h1', { class: 'pg-h' }, 'Asset Management'),
      h('div', { class: 'pg-sub' }, `${fmtN(opts.total_current)} assets in the register`, asof ? ` · data ${asof.toLowerCase()}` : '', src.last_analysis ? ` · files analysed ${fmtT(src.last_analysis)}` : '')),
    h('span', { class: 'sp' }),
    h('button', { class: 'btn2', onclick: openPanel }, ico('upload', 16), 'Upload files'),
    h('button', { class: 'btn2 pri', onclick: () => addForm() }, ico('plus', 16), 'Add asset'));
  const tools = h('div', { class: 'reg-tools' },
    h('label', { class: 'srch2' }, ico('search', 17), search),
    h('label', { class: 'sel2' }, 'Sort', h('select', { onchange: e => { OS.sort = e.target.value; localStorage.setItem('aicOSort', OS.sort); route(); } }, SORTS.map(([v, l]) => h('option', { value: v, selected: v === OS.sort }, l)))),
    h('label', { class: 'tgl2' }, h('input', { type: 'checkbox', checked: OS.compact, onchange: e => { OS.compact = e.target.checked; localStorage.setItem('aicOCompact', OS.compact ? '1' : '0'); route(); } }), 'Compact rows'));
  const fb = h('div', { class: 'filterbar' }, Object.entries(OPF).map(([k, l]) => msel(k, l, opts[k])),
    h('button', { class: 'ms-btn' + (OS.adv ? ' on' : ''), onclick: () => { OS.adv = !OS.adv; route(); } }, 'More filters ' + (OS.adv ? '▴' : '▾')));
  const adv = h('div', { class: 'filterbar adv', hidden: !OS.adv },
    Object.entries(OPF_ADV).map(([k, l]) => msel(k, l, opts[k])),
    msel('dq', 'Data quality / match', Object.entries(DQF).map(([v, l]) => ({ value: v, label: l }))),
    ...[['created_from', 'Added from'], ['created_to', 'Added to'], ['updated_from', 'Updated from'], ['updated_to', 'Updated to']].map(([k, l]) =>
      h('label', { class: 'small' }, l + ' ', h('input', { type: 'date', value: OS.f[k] || '', onchange: e => { if (e.target.value) OS.f[k] = e.target.value; else delete OS.f[k]; saveOF(); route(); } }))),
    ...[['min_days_stage', 'Min days in procurement stage'], ['min_days_status', 'Min days in status'], ['min_days_transit', 'Min days in transit']].map(([k, l]) =>
      h('label', { class: 'small' }, l + ' ', h('input', { type: 'number', min: 0, style: 'width:64px', value: OS.f[k] || '', onchange: e => { if (e.target.value) OS.f[k] = e.target.value; else delete OS.f[k]; saveOF(); route(); } }))));
  const lab = { ...OPF, ...OPF_ADV, dq: 'Data quality', q: 'Search', created_from: 'Added from', created_to: 'Added to', updated_from: 'Updated from', updated_to: 'Updated to', min_days_stage: 'Days in stage ≥', min_days_status: 'Days in status ≥', min_days_transit: 'Days in transit ≥' };
  const optLabel = (k, v) => ((opts[k] || []).find(o => String(o.value) === String(v)) || {}).label || DQF[v] || v;
  const chips = h('div', { class: 'chips' }, Object.entries(OS.f).filter(([, v]) => v && v.length !== 0).map(([k, v]) =>
    h('span', { class: 'chip' }, `${lab[k] || k}: ${[].concat(v).map(x => optLabel(k, x)).join(', ').slice(0, 60)}`, h('b', { onclick: () => { delete OS.f[k]; saveOF(); route(); } }, '×'))),
    Object.keys(OS.f).length ? h('a', { class: 'small', onclick: () => { OS.f = {}; saveOF(); route(); } }, 'Clear all') : '');
  const tbody = h('tbody', {});
  const list = h('div', { class: 'ops-list' + (OS.compact ? ' compact' : '') },
    h('table', { class: 'a-tbl' },
      h('colgroup', {}, ['c-x', 'c-id', 'c-eq', 'c-po', 'c-ven', 'c-proc', 'c-log', 'c-st', 'c-site', 'c-act'].map(c => h('col', { class: c }))),
      h('thead', {}, h('tr', {}, ['', 'Asset', 'Equipment', 'PO / GRN', 'Vendor', 'Procurement', 'Logistics', 'Status', 'Site', ''].map(t => h('th', {}, t)))),
      tbody));
  const oldNote = data.old_hidden ? h('div', { class: 'old-note' }, `${fmtN(data.old_hidden)} old record(s) from earlier file versions are hidden. `, h('a', { onclick: () => { location.hash = 'total'; } }, 'View in Total assets'), ' · ', h('a', { onclick: () => drillOps({ currency: ['old'] }) }, 'Show here')) : '';
  if (!data.rows.length) tbody.append(h('tr', {}, h('td', { colspan: 10, class: 'empty' }, data.all_total ? 'No assets match these filters.' : 'No assets yet. Use “+ Add asset” or import the PO, DO and asset master files (Visualize ▸ Import).')));
  data.rows.forEach(r => tbody.append(...assetRow(r)));
  const pager = h('div', { class: 'pager' },
    h('span', { class: 'muted' }, `${fmtN(data.total)} of ${fmtN(data.all_total)} active records`), h('span', { class: 'sp' }),
    h('button', { class: 'sec', disabled: data.page <= 1, onclick: () => { OS.page--; route(); } }, '‹ Prev'),
    h('span', {}, `Page ${data.page} / ${data.pages}`),
    h('button', { class: 'sec', disabled: data.page >= data.pages, onclick: () => { OS.page++; route(); } }, 'Next ›'),
    h('select', { onchange: e => { OS.size = +e.target.value; OS.page = 1; localStorage.setItem('aicOSize', OS.size); route(); } }, [10, 25, 50, 100, 200].map(n => h('option', { value: n, selected: n === OS.size }, n + ' / page'))));
  const nf = Object.keys(OS.f).filter(k => OS.f[k] && OS.f[k].length !== 0).length;
  const reg = h('section', { class: 'cd reg' },
    h('div', { class: 'cd-h' }, h('div', {}, h('div', { class: 'cd-k' }, 'Every asset, one row each'), h('h3', { class: 'cd-t' }, 'Asset register ', h('span', { class: 'cnt2' }, nf ? `${fmtN(data.total)} of ${fmtN(data.all_total)}` : fmtN(data.all_total))))),
    tools, fb, adv, chips, oldNote, list, pager);
  el.append(top, showPanel ? sourcesPanel(src) : '',
    h('div', { class: 'dash' },
      h('div', { class: 'dash-main' }, kpiRow(opts, tot), h('div', { class: 'row2' }, byCard(opts), gaugeCard(opts)), pipelineCard(opts)),
      h('div', { class: 'dash-side' }, sourcesCard(src, openPanel), attentionCard(opts))),
    reg);
};

const ORIGIN = { manual: 'Manual entry', po: 'PO import', do: 'DO import', register: 'Asset master' };
const LOGL = { none: 'Not dispatched', dispatched: 'Dispatched', in_transit: 'In transit', located: 'Located' };
const SITEST = { none: 'No site', intended: 'Intended', awaiting_verification: 'Awaiting verification', confirmed: 'Confirmed' };
const sub = (...k) => h('div', { class: 'sub' }, ...k);
function ddl(cls, options, onpick, attrs = {}) {
  // compact dropdown; options: [value, label, {disabled, selected}]
  const sel = h('select', { class: 'dd ' + cls, ...attrs }, options.map(([v, l, o = {}]) => h('option', { value: v, disabled: o.disabled, selected: o.selected, hidden: o.hidden }, l)));
  const initial = sel.value;
  sel.addEventListener('change', async () => { const v = sel.value; sel.value = initial; await onpick(v, sel); });
  return sel;
}

function setQuick(key, value) {
  const cur = [].concat(OS.f[key] || []);
  if (cur.length === 1 && String(cur[0]) === String(value)) delete OS.f[key]; else OS.f[key] = [value];
  OS.page = 1; saveOF(); route();
}
function quickBar(opts) {
  const isOn = (k, v) => { const c = [].concat(OS.f[k] || []); return c.length === 1 && String(c[0]) === String(v); };
  const item = (k, v, label, n, tone) => h('button', { class: 'qf' + (isOn(k, v) ? ' on' : '') + (n ? '' : ' zero'), title: `Show ${label.toLowerCase()} (${n})`,
    onclick: () => setQuick(k, v) }, tone ? h('i', { class: 'qd ' + tone }) : '', h('span', {}, label), h('b', {}, fmtN(n)));
  const DEF = { proc: { '0': 'PO Initiated', '1': 'PO Done', '2': 'PI Received', '3': 'DO Received', '-1': 'Pre-existing (not tracked)' },
    log: { none: 'Not dispatched', dispatched: 'Dispatched', in_transit: 'In Transit', located: 'Located' },
    op: { active: 'Active', inactive: 'Inactive', idle: 'Idle', maintenance: 'Under Maintenance', not_assessed: 'Not assessed' } };
  const fromOpt = (k, order, tones = {}) => order.map(v => { const o = (opts[k] || []).find(x => String(x.value) === v) || { value: v, label: DEF[k][v], count: 0 };
    return (v === '-1' && !o.count) ? '' : item(k, o.value, o.label, o.count, tones[v]); });
  const cnt = (k, v) => ((opts[k] || []).find(o => String(o.value) === v) || {}).count || 0;
  const dq = opts.dq_counts || {};
  const groups = [
    ['Procurement', fromOpt('proc', ['0', '1', '2', '3', '-1'], { 0: 't-p0', 1: 't-p1', 2: 't-p2', 3: 't-ok', '-1': 't-mute' })],
    ['Logistics', fromOpt('log', ['none', 'dispatched', 'in_transit', 'located'], { none: 't-mute', dispatched: 't-warn', in_transit: 't-warn', located: 't-ok' })],
    ['Status', fromOpt('op', ['active', 'inactive', 'idle', 'maintenance', 'not_assessed'], { active: 't-ok', inactive: 't-mute', idle: 't-warn', maintenance: 't-bad', not_assessed: 't-none' })],
    ['Pending information', [item('po_state', 'pending', 'PO pending', cnt('po_state', 'pending')), item('po_state', 'not_assigned', 'PO not assigned', cnt('po_state', 'not_assigned')),
      item('grn_state', 'pending', 'GRN pending', cnt('grn_state', 'pending')), item('dq', 'no_site', 'No site', dq.no_site || 0), item('dq', 'link', 'Possible links', dq.link || 0),
      item('dq', 'conflict', 'Import conflicts', dq.conflict || 0)]]];
  return h('div', { class: 'qbar' }, groups.map(([t, items]) => h('div', { class: 'qg' }, h('div', { class: 'qg-t' }, t), h('div', { class: 'qg-i' }, items))));
}
const fl = (key, value, text, cls = '') => value == null || value === '' || value === '—' ? h('span', { class: cls }, text) :
  h('a', { class: 'fl ' + cls, title: 'Show all assets with this value', onclick: (e) => { e.stopPropagation(); setQuick(key, value); } }, text);

function assetRow(r) {
  const tr = h('tr', { class: 'a-row' + (r.status !== 'active' ? ' archived' : '') });
  const det = h('tr', { class: 'a-det', hidden: true }, h('td', { colspan: 10 }));
  const tg = h('button', { class: 'xp', title: 'Show details', 'aria-expanded': 'false' }, '▸');
  tg.onclick = () => {
    const open = det.hidden;
    det.hidden = !open; tg.textContent = open ? '▾' : '▸'; tg.setAttribute('aria-expanded', String(open)); tr.classList.toggle('open', open);
    if (open && !det.firstChild.firstChild) det.firstChild.append(rowDetails(r));
  };
  const warn = r.dq.length ? h('span', { class: 'dq', title: r.dq.join('\n') }, '!') : '';
  tr.append(
    h('td', {}, tg),
    h('td', {}, h('div', { class: 'id' }, h('a', { onclick: () => assetProfile(r.asset_id) }, r.asset_id), warn), sub(ORIGIN[r.origin] || r.origin, r.currency === 'old' ? h('span', { class: 'sbadge b-mute' }, 'Old') : '')),
    h('td', { class: 'eq' }, h('div', { class: 'trunc', title: `${r.model} · ${r.make}` }, fl('model', r.model, h('b', {}, r.model)), h('span', { class: 'muted' }, ' · '), fl('make', r.make, r.make, 'muted')),
      sub(h('span', { class: 'trunc' }, fl('type', r.type, r.type)), r.qty && r.qty !== 1 ? h('span', { class: 'qty' }, `×${fmtN(r.qty, 2)}`) : '')),
    h('td', {}, h('div', { class: 'trunc' }, r.po_state === 'value' ? r.po_display : fl('po_state', r.po_state || 'None', r.po_display, 'ph')),
      sub('GRN ', r.grn_state === 'value' ? r.grn_display : fl('grn_state', r.grn_state || 'None', r.grn_display, 'ph'))),
    h('td', {}, h('div', { class: 'trunc', title: r.vendor }, fl('vendor', r.vendor, r.vendor)), sub(r.credit_raw ? `Credit ${r.credit_days != null ? r.credit_days + ' d' : r.credit_raw}` : 'Credit —')),
    h('td', {}, procCell(r)),
    h('td', {}, logCell(r)),
    h('td', {}, statusCell(r)),
    h('td', {}, siteCell(r)),
    h('td', { class: 'act' }, h('button', { class: 'ico', title: 'Open asset profile', onclick: () => assetProfile(r.asset_id) }, '⋯')));
  return [tr, det];
}

function rowDetails(r) {
  const kv = (k, v) => h('div', { class: 'kv2' }, h('span', {}, k), h('span', {}, v == null || v === '' ? '—' : v));
  const steps = h('ol', { class: 'tl' }, ['PO Initiated', 'PO Done', 'PI Received', 'DO Done'].map((st, i) =>
    h('li', { class: i <= r.proc_stage ? 'done' : '' }, h('span', {}, i === 3 ? 'DO Received' : st), h('span', { class: 'muted' }, fmtT(r.proc_times[st])))));
  return h('div', { class: 'det' },
    h('div', { class: 'det-c' }, h('div', { class: 'det-t' }, 'Commercial'),
      kv('Type', r.type), kv('Vendor', r.vendor), kv('Credit period', r.credit_raw ? `${r.credit_raw}${r.credit_days != null ? ` (${r.credit_days} days)` : ''}` : null), kv('FOC', r.foc_label),
      kv('Remarks', r.remarks ? h('span', { class: 'pre' }, r.remarks) : null)),
    h('div', { class: 'det-c' }, h('div', { class: 'det-t' }, 'Procurement'),
      r.proc_historical ? h('div', { class: 'muted' }, 'Pre-existing asset — procurement not tracked') : steps,
      h('a', { class: 'small', onclick: () => correctProc(r) }, 'Correct stage…')),
    h('div', { class: 'det-c' }, h('div', { class: 'det-t' }, 'Logistics' + (r.log_cycle ? ` · movement ${r.log_cycle + 1}` : '')),
      ...['dispatched', 'in_transit', 'located'].map(k => kv(LOGL[k], fmtT(r.log_times[k]))),
      kv('Transporter', r.log_transporter), kv('Vehicle', r.log_vehicle), kv('ETA', r.log_eta ? r.log_eta + (r.eta_passed ? ' (passed)' : '') : null)),
    h('div', { class: 'det-c' }, h('div', { class: 'det-t' }, 'Site & status'),
      kv('Destination', r.intended_site), kv('Confirmed', r.confirmed_site), kv('Previous', r.previous_site),
      kv('Allocated', fmtT(r.site_allocated_at)), kv('Arrived', fmtT(r.site_arrived_at)),
      kv('Status since', r.op_status === 'not_assessed' ? null : `${fmtT(r.op_since)}${r.days_in_status != null ? ` (${fmtN(r.days_in_status, 0)} d)` : ''}`)),
    r.dq.length ? h('div', { class: 'det-c wide warnbox' }, h('div', { class: 'det-t' }, 'Data-quality notes'), ...r.dq.map(x => h('div', {}, x))) : '');
}

function procCell(r) {
  if (r.proc_final) return h('span', { class: 'pill p-done', title: 'Final procurement state' }, '✓ DO Received');
  if (r.proc_historical) return ddl('p-hist', [['', 'Not tracked', { selected: true, hidden: true }], ['correct', 'Start tracking / correct…']], () => correctProc(r), { title: 'Pre-existing asset — procurement not tracked' });
  return ddl('p-s' + r.proc_stage, [['', r.proc_label, { selected: true, hidden: true }], ['next', `Mark “${r.proc_next}”`], ['correct', 'Correct stage…']], async (v, sel) => {
    if (v === 'correct') return correctProc(r);
    if (!confirm(`${r.asset_id}: record “${r.proc_next}” now?`)) return;
    sel.disabled = true;
    try { await opCall('/api/ops/procure', { asset_id: r.asset_id, expected_stage: r.proc_stage, expected_version: r.version }); flash(`${r.asset_id}: ${r.proc_next} recorded`); route(); } catch (x) { err(x); sel.disabled = false; }
  }, { title: `Current: ${r.proc_label}. Next: ${r.proc_next}` });
}

function logCell(r) {
  if (!r.log_enabled) return h('span', { class: 'pill p-wait', title: 'Available once procurement reaches DO Received' }, 'Awaiting procurement');
  const opts = [['', LOGL[r.log_stage] || r.log_stage, { selected: true, hidden: true }]];
  for (const k of ['dispatched', 'in_transit', 'located']) {
    const reached = !!r.log_times[k] || r.log_stage === k;
    const canNew = k === 'dispatched' && r.log_stage === 'located';
    opts.push([k, canNew ? 'Dispatched (new movement)…' : LOGL[k] + '…', { disabled: reached && !canNew }]);
  }
  const extra = (r.log_stage === 'dispatched' || r.log_stage === 'in_transit') && r.log_eta ? sub('ETA ' + r.log_eta, r.eta_passed ? h('span', { class: 'bad-t' }, ' · passed') : '') : '';
  return h('div', {}, ddl('l-' + r.log_stage, opts, (v) => logForm(r, v)), extra);
}

function statusCell(r) {
  const opts = (r.op_status === 'not_assessed' ? [['', 'Not assessed', { selected: true, hidden: true }]] : []).concat(
    OPSTAT.map(([k, l]) => [k, l, { selected: r.op_status === k }]));
  const sel = ddl('st-' + r.op_status, opts, async (v, s) => {
    if (!v || v === r.op_status) return;
    s.disabled = true;
    try { await opCall('/api/ops/status', { asset_id: r.asset_id, status: v, note: '', expected_version: r.version }); flash(`${r.asset_id}: status set to ${OPSTAT.find(x => x[0] === v)[1]}`); route(); } catch (x) { err(x); s.disabled = false; }
  }, { title: r.op_status === 'not_assessed' ? 'Not assessed yet' : `${r.op_label} since ${fmtT(r.op_since)}${r.op_source === 'import' ? ' (from import)' : ''}` });
  return h('div', {}, sel, r.days_in_status != null && r.op_status !== 'not_assessed' ? sub(`${fmtN(r.days_in_status, 0)} d`) : '');
}

function siteCell(r) {
  const name = r.confirmed_site || r.intended_site;
  const acts = ddl('site-act', [['', '▾', { selected: true, hidden: true }], ['assign', r.intended_site ? 'Change destination…' : 'Assign site…'], ['confirm', 'Confirm site…'], ['transfer', 'Transfer…'], ['remove', 'Remove…']],
    (v) => siteForm(r, v), { title: 'Site actions' });
  return h('div', { class: 'site' },
    h('div', { class: 'site-l' }, h('div', { class: 'trunc' + (name ? '' : ' muted'), title: name || '' }, fl('site', r.site, name || 'Unallocated')),
      sub(h('span', { class: 'dot s-' + r.site_state }), SITEST[r.site_state] || r.site_state, r.site_status && r.site_status !== 'n/a' && r.site_status !== 'active' ? ` · site ${r.site_status}` : '')),
    acts);
}

function correctProc(r) {
  const sel = h('select', {}, [[-1, 'Pre-existing (not tracked)'], [0, 'PO Initiated'], [1, 'PO Done'], [2, 'PI Received'], [3, 'DO Received']].map(([v, l]) => h('option', { value: v, selected: v === r.proc_stage }, l)));
  const reason = h('textarea', { rows: 3, placeholder: 'Reason (required, kept in the audit trail)' });
  openDrawer(h('h2', {}, `Correct procurement — ${r.asset_id}`), h('div', { class: 'note' }, 'A correction never deletes history: earlier milestones are kept and marked as reverted.'),
    h('label', {}, 'Set stage to ', sel), reason,
    h('div', { class: 'tbl-tools' }, h('button', { onclick: async () => { try { await opCall('/api/ops/correct_procurement', { asset_id: r.asset_id, target_stage: +sel.value, reason: reason.value, expected_version: r.version }); closeDrawer(); route(); } catch (x) { err(x); } } }, 'Save correction'),
      h('button', { class: 'sec', onclick: closeDrawer }, 'Cancel')));
}

function siteInput(initial = '') {
  const inp = h('input', { type: 'text', value: initial, placeholder: 'Start typing a site…', autocomplete: 'off' });
  const box = h('div', { class: 'ac' }, inp);
  const hint = h('div', { class: 'small' });
  const confirmNew = h('label', { class: 'small', hidden: true }, h('input', { type: 'checkbox' }), ' Yes, this is a new site (not a spelling of an existing one)');
  attachSuggest(inp, 'site', () => ({}), (s) => {
    if (!inp.value) { hint.textContent = ''; confirmNew.hidden = true; return; }
    const m = s.site || {};
    if (m.existing) { hint.textContent = '✓ Existing site: ' + m.existing; confirmNew.hidden = true; }
    else if ((m.similar || []).length) { hint.textContent = '⚠ New site name, similar to: ' + m.similar.join(', '); confirmNew.hidden = false; }
    else { hint.textContent = 'New site will be created'; confirmNew.hidden = true; }
  });
  box.append(hint, confirmNew);
  return { el: box, get value() { return inp.value.trim(); }, get confirm() { return confirmNew.querySelector('input').checked; }, input: inp };
}

function logForm(r, action) {
  const f = {};
  const field = (k, l, type = 'text', val = '') => { f[k] = h('input', { type, value: val || '' }); return h('label', { class: 'fld' }, l, f[k]); };
  const note = h('textarea', { rows: 2, placeholder: 'Note (optional)' });
  let site, awaiting;
  const body = [];
  if (action === 'dispatched') {
    body.push(r.log_stage === 'located' ? h('div', { class: 'note' }, 'This starts a new movement. The previous movement stays in the history.') : '',
      field('origin', 'Origin', 'text', r.confirmed_site), field('destination', 'Destination', 'text', r.intended_site), field('transporter', 'Transporter'), field('vehicle', 'Vehicle / LR no.'), field('eta', 'ETA', 'date'));
  } else if (action === 'in_transit') {
    body.push(field('transporter', 'Transporter', 'text', r.log_transporter), field('vehicle', 'Vehicle / LR no.', 'text', r.log_vehicle), field('eta', 'ETA', 'date', r.log_eta));
  } else {
    site = siteInput(r.intended_site || '');
    awaiting = h('input', { type: 'checkbox' });
    body.push(h('label', { class: 'fld' }, 'Actual site (required)', site.el), h('label', { class: 'small' }, awaiting, ' Arrived, but the site is awaiting verification'));
  }
  const go = h('button', {}, 'Save');
  go.onclick = async () => {
    go.disabled = true;
    const d = { asset_id: r.asset_id, action, expected_version: r.version, note: note.value };
    for (const [k, e] of Object.entries(f)) d[k] = e.value;
    if (site) { d.site = awaiting.checked ? '' : site.value; d.awaiting_verification = awaiting.checked; d.confirm_new_site = site.confirm; }
    try { await opCall('/api/ops/logistics', d); closeDrawer(); route(); } catch (x) { err(x); go.disabled = false; }
  };
  openDrawer(h('h2', {}, `${{ dispatched: 'Dispatched', in_transit: 'In Transit', located: 'Located' }[action]} — ${r.asset_id}`), h('div', { class: 'muted' }, `${r.type} · ${r.model} · ${r.make}`), ...body, note,
    h('div', { class: 'tbl-tools' }, go, h('button', { class: 'sec', onclick: closeDrawer }, 'Cancel')));
}

function siteForm(r, action) {
  const site = action === 'remove' ? null : siteInput(action === 'confirm' ? (r.intended_site || r.confirmed_site || '') : '');
  const note = h('textarea', { rows: 2, placeholder: action === 'remove' ? 'Reason (required)' : 'Note (optional)' });
  const txt = { assign: 'Set the intended destination site.', confirm: 'Confirm the site where the asset currently is.', transfer: 'Set a new destination for a later move (record the physical movement with Logistics).', remove: 'Clear the site allocation. History is kept.' }[action];
  const go = h('button', {}, 'Save');
  go.onclick = async () => { go.disabled = true; try { await opCall('/api/ops/site', { asset_id: r.asset_id, action, site: site && site.value, confirm_new_site: site && site.confirm, note: note.value, expected_version: r.version }); closeDrawer(); route(); } catch (x) { err(x); go.disabled = false; } };
  openDrawer(h('h2', {}, `Site — ${r.asset_id}`), h('div', { class: 'note' }, txt), site ? h('label', { class: 'fld' }, 'Site', site.el) : '', note,
    h('div', { class: 'tbl-tools' }, go, h('button', { class: 'sec', onclick: closeDrawer }, 'Cancel')));
}

/* ---------------- autocomplete (local knowledge base only) ---------------- */
function attachSuggest(inp, field, ctxFn, onInfo) {
  const list = h('div', { class: 'ac-list', hidden: true });
  inp.after(list);
  let t = null, seq = 0;
  const run = async () => {
    const my = ++seq;
    try {
      const s = await api('/api/ops/suggest', { field, q: inp.value, f: ctxFn() });
      if (my !== seq) return;
      onInfo && onInfo(s);
      list.replaceChildren(...s.items.map(it => h('div', { class: 'ac-it', onmousedown: (e) => { e.preventDefault(); inp.value = it.value; list.hidden = true; inp.dispatchEvent(new Event('change')); run(); } },
        it.value, h('span', { class: 'muted small' }, ` ${it.note || ''} · ${it.source}`))));
      list.hidden = document.activeElement !== inp || !s.items.length;
    } catch (e) { /* suggestions are optional */ }
  };
  inp.addEventListener('input', () => { clearTimeout(t); t = setTimeout(run, 160); });
  inp.addEventListener('focus', run);
  inp.addEventListener('blur', () => setTimeout(() => { list.hidden = true; }, 120));
  inp.addEventListener('change', () => { clearTimeout(t); t = setTimeout(run, 50); });
  return run;
}

/* ---------------- + Add form ---------------- */
function addForm() {
  const token = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now()) + Math.random();
  const F = {};
  const ctx = () => ({ make: F.make.value, model: F.model.value, type: F.type.value });
  const rows = [];
  const PH = ['Pending', 'Not Assigned', 'Not Applicable'];
  const mk = (k, label, opts = {}) => {
    const inp = opts.multi ? h('textarea', { rows: 3, placeholder: opts.ph || '' }) : h('input', { type: 'text', placeholder: opts.ph || '', autocomplete: 'off' });
    F[k] = inp;
    const hint = h('div', { class: 'small hint' });
    const ac = h('div', { class: 'ac' }, inp);
    const extra = [];
    if (opts.placeholders) extra.push(h('span', { class: 'phs' }, PH.map(p => h('a', { class: 'small', onclick: () => { inp.value = p; inp.dispatchEvent(new Event('input')); } }, p))));
    let choice = null;
    if (opts.std) {
      choice = h('select', { class: 'small', hidden: true }, h('option', { value: 'standardised' }, 'Use standardised'), h('option', { value: 'original' }, 'Keep as typed'));
      F[k + '_choice'] = choice;
      attachSuggest(inp, k, ctx, (s) => {
        const st = s.standard;
        if (st && st.standard && st.standard !== inp.value.trim()) { hint.textContent = `Standardised: ${st.standard} (${st.method.replace(/_/g, ' ')})`; choice.hidden = false; }
        else if (st && st.did_you_mean) { hint.textContent = `Did you mean: ${st.did_you_mean}?`; choice.hidden = true; }
        else { hint.textContent = st && st.needs_review ? 'Not in the knowledge base — kept as typed; you can flag it for review' : ''; choice.hidden = true; }
        if (k === 'model' && s.infer) { for (const [fk, fv] of Object.entries(s.infer)) if (!F[fk].value) { F[fk].placeholder = `Suggested: ${fv}`; } }
      });
    }
    if (k === 'site') {
      F.site_confirm = h('input', { type: 'checkbox' });
      const cn = h('label', { class: 'small', hidden: true }, F.site_confirm, ' Yes, this is a new site');
      extra.push(cn);
      attachSuggest(inp, 'site', () => ({}), (s) => {
        const m = s.site || {};
        if (!inp.value) { hint.textContent = ''; cn.hidden = true; return; }
        if (m.existing) { hint.textContent = '✓ Existing site'; cn.hidden = true; } else if ((m.similar || []).length) { hint.textContent = '⚠ Similar existing: ' + m.similar.join(', '); cn.hidden = false; } else { hint.textContent = 'New site will be added'; cn.hidden = true; }
      });
    }
    if (k === 'credit_period') inp.addEventListener('input', () => { const m = inp.value.match(/(\d{1,3})/); hint.textContent = /advance/i.test(inp.value) ? 'Advance payment' : (m ? `Credit days: ${m[1]}` : ''); });
    if (k === 'foc') inp.addEventListener('input', () => { hint.textContent = 'FOC meaning is pending business confirmation; the text is kept as entered.'; });
    if (opts.placeholders && !opts.std) inp.addEventListener('input', () => { hint.textContent = PH.map(x => x.toLowerCase()).includes(inp.value.trim().toLowerCase()) ? 'Stored as a missing-information state (not a number)' : ''; });
    const flag = opts.std ? h('label', { class: 'small' }, h('input', { type: 'checkbox', 'data-flag': k }), ' flag for review') : '';
    rows.push(h('div', { class: 'frow' }, h('label', {}, label, opts.opt ? h('span', { class: 'muted' }, ' (optional)') : h('span', { class: 'req' }, ' *')), h('div', {}, ac, h('div', { class: 'fx' }, hint, choice || '', flag, ...extra))));
  };
  mk('po_no', 'PO Number', { placeholders: true, ph: 'e.g. 4500012345 or Pending' });
  mk('grn_no', 'GRN Number', { placeholders: true, ph: 'GRN no. or Pending' });
  mk('type', 'Type', { std: true, ph: 'e.g. Milling machine' });
  mk('model', 'Model', { std: true, ph: 'e.g. W 200 XP' });
  mk('make', 'Make', { std: true, ph: 'e.g. Wirtgen' });
  mk('vendor', 'Vendor', { std: true, ph: 'Supplier / dealer' });
  mk('credit_period', 'Credit Period', { placeholders: true, ph: 'e.g. 45 days' });
  mk('foc', 'FOC', { placeholders: true, ph: 'e.g. FOC / Not FOC' });
  mk('remarks', 'Remarks', { multi: true, ph: 'Multiple lines allowed' });
  mk('site', 'Site to be placed', { opt: true, ph: 'Start typing a site' });
  const msg = h('div', {});
  const create = h('button', {}, 'Create Asset');
  const form = h('div', { class: 'addform' }, ...rows);
  const collect = () => {
    const d = { client_token: token, flag_review: [...form.querySelectorAll('[data-flag]')].filter(x => x.checked).map(x => x.dataset.flag) };
    for (const k of ['po_no', 'grn_no', 'type', 'model', 'make', 'vendor', 'credit_period', 'foc', 'remarks', 'site']) d[k] = F[k].value;
    for (const k of ['type', 'model', 'make', 'vendor']) d[k + '_choice'] = F[k + '_choice'].hidden ? 'standardised' : F[k + '_choice'].value;
    d.confirm_new_site = F.site_confirm.checked;
    return d;
  };
  create.onclick = async () => {
    create.disabled = true; create.textContent = 'Creating…';
    const d = collect();
    try {
      const v = await post('/api/ops/validate', d);
      if (v.errors.length) { msg.replaceChildren(h('div', { class: 'errbox' }, h('b', {}, 'Please fix:'), h('ul', {}, v.errors.map(e => h('li', {}, e))))); return; }
      if (v.values._duplicates && v.values._duplicates.length) {
        if (!confirm(v.warnings.filter(w => w.startsWith('Possible duplicate')).join('\n') + '\n\nCreate anyway?')) return;
        d.confirm_duplicate = true;
      }
      const r = await opCall('/api/ops/create', d);
      if (!r) return;
      closeModal();
      OS.sort = 'recent'; OS.page = 1; localStorage.setItem('aicOSort', 'recent');
      if (location.hash !== '#ops') location.hash = 'ops'; else await route();
      flash(`Created ${r.asset_id}` + (r.warnings && r.warnings.length ? ' — ' + r.warnings.join('; ') : '') + (r.sync && r.sync.link_candidates ? ' — possible match with imported records; see the asset profile' : ''));
    } catch (e) { msg.replaceChildren(h('div', { class: 'errbox' }, e.message)); }
    finally { create.disabled = false; create.textContent = 'Create Asset'; }
  };
  const modal = h('div', { class: 'modal-bg', onclick: e => { if (e.target === modal && confirm('Discard this new asset?')) closeModal(); } },
    h('div', { class: 'modal' }, h('h2', {}, 'Add asset'), h('div', { class: 'muted small' }, 'All fields except Site are required. Use Pending / Not Assigned / Not Applicable when a value is not available yet. Suggestions come only from this computer’s knowledge base.'),
      form, msg, h('div', { class: 'tbl-tools' }, create, h('button', { class: 'sec', onclick: () => closeModal() }, 'Cancel'))));
  document.body.append(modal);
  F.po_no.focus();
  function closeModal() { modal.remove(); }
}
function flash(t) { const d = h('div', { class: 'flash' }, t); document.body.append(d); setTimeout(() => d.remove(), 6000); }

/* ---------------- asset profile ---------------- */
async function assetProfile(id) {
  const d = await api('/api/ops/asset', { id });
  if (d.error) return alert(d.error);
  const kv = (pairs) => h('table', { class: 'kv' }, pairs.map(([k, v]) => h('tr', {}, h('th', {}, k), h('td', {}, v ?? '—'))));
  const edit = h('div', { hidden: true });
  const ef = {};
  const editable = [['po_no', 'PO Number', d.po_display], ['grn_no', 'GRN Number', d.grn_display], ['type', 'Type', d.type_raw], ['model', 'Model', d.model_raw], ['make', 'Make', d.make_raw],
    ['vendor', 'Vendor', d.vendor_raw], ['credit_period', 'Credit Period', d.credit_raw], ['foc', 'FOC', d.foc_raw], ['remarks', 'Remarks', d.remarks], ['department', 'Department', d.department === '—' ? '' : d.department], ['erp_asset_code', 'ERP asset code', d.erp_asset_code]];
  const reason = h('input', { placeholder: 'Reason for change (recommended)' });
  edit.append(...editable.map(([k, l, v]) => { ef[k] = k === 'remarks' ? h('textarea', { rows: 3 }, v || '') : h('input', { value: v || '' }); return h('label', { class: 'fld' }, l, ef[k]); }), reason,
    h('button', { onclick: async () => { const ch = {}; for (const [k, , v] of editable) if ((ef[k].value || '') !== (v || '')) ch[k] = ef[k].value; if (!Object.keys(ch).length) return; try { await opCall('/api/ops/edit', { asset_id: id, changes: ch, reason: reason.value, expected_version: d.version }); assetProfile(id); route(); } catch (x) { err(x); } } }, 'Save changes'));
  const evs = d.events.slice().reverse();
  openDrawer(
    h('h2', {}, `${d.asset_id} — ${d.type}`), h('div', {}, h('b', {}, d.model), ' · ', d.make, ' ', d.status !== 'active' ? tagFor(d.status) : ''),
    d.dq.length ? h('div', { class: 'note warn' }, h('b', {}, 'Data quality: '), d.dq.join(' · ')) : '',
    h('div', { class: 'tbl-tools' }, h('button', { class: 'sec', onclick: () => { edit.hidden = !edit.hidden; } }, 'Edit details'),
      h('button', { class: 'sec', onclick: async () => { const fl = prompt('Flag for review (comma-separated fields, empty to clear):', d.review_flags.join(', ')); if (fl === null) return; await opCall('/api/ops/review_flags', { asset_id: id, flags: fl.split(',').map(x => x.trim()).filter(Boolean) }); assetProfile(id); route(); } }, 'Review flags'),
      d.status === 'active' ? h('button', { class: 'warn', onclick: async () => { const r = prompt('Archive this record? It is kept and can be restored. Reason:'); if (!r) return; try { await opCall('/api/ops/archive', { asset_id: id, reason: r, expected_version: d.version }); closeDrawer(); route(); } catch (x) { err(x); } } }, 'Archive')
        : h('button', { class: 'sec', onclick: async () => { const r = prompt('Restore this record. Reason:'); if (!r) return; await opCall('/api/ops/archive', { asset_id: id, reason: r, restore: true }); closeDrawer(); route(); } }, 'Restore')),
    edit,
    h('h3', {}, 'Details'),
    kv([['Origin', { manual: 'Added manually', po: 'PO import', do: 'DO import', register: 'Asset master import' }[d.origin]], ['ERP asset code', d.erp_asset_code], ['PO', d.po_display], ['GRN', d.grn_display],
      ['Type', `${d.type}${d.type_raw && d.type_raw !== d.type ? ` (typed: ${d.type_raw})` : ''}`], ['Make', `${d.make}${d.make_raw && d.make_raw !== d.make ? ` (typed: ${d.make_raw})` : ''}`],
      ['Model', `${d.model}${d.model_raw && d.model_raw !== d.model ? ` (typed: ${d.model_raw})` : ''}`], ['Vendor', `${d.vendor}${d.vendor_raw && d.vendor_raw !== d.vendor ? ` (typed: ${d.vendor_raw})` : ''}`],
      ['Credit period', `${d.credit_raw || '—'} → ${d.credit_band}`], ['FOC', `${d.foc_raw || '—'} → ${d.foc_label}`], ['Department', d.department], ['Quantity', d.qty],
      ['Procurement', d.proc_label], ['Logistics', `${d.log_label} (movement ${d.log_cycle + 1})`], ['Status', `${d.op_label}${d.op_since ? ' since ' + fmtT(d.op_since) : ''}`],
      ['Site', `${d.confirmed_site || '—'} (confirmed) · destination ${d.intended_site || '—'} · previous ${d.previous_site || '—'}`], ['Created', fmtT(d.created_at)], ['Updated', fmtT(d.updated_at)],
      ['Fields set by a person', d.manual_fields.join(', ') || '—']]),
    d.remarks ? h('div', {}, h('h3', {}, 'Remarks'), h('pre', { class: 'rem' }, d.remarks)) : '',
    d.conflicts_list.filter(c => c.status === 'open').length ? h('div', {}, h('h3', {}, 'Import conflicts'), h('div', { class: 'note' }, 'A newer import differs from a value a person entered. The manual value stays until you choose.'),
      ...d.conflicts_list.filter(c => c.status === 'open').map(c => h('div', { class: 'card' }, h('b', {}, c.field), `: manual “${c.manual_value ?? '—'}” vs import “${(() => { try { const v = JSON.parse(c.import_value); return typeof v === 'object' && v ? (v.std || v.raw) : v; } catch (e) { return c.import_value; } })()}” (${c.source_ref || ''}) `,
        h('button', { class: 'sec', onclick: async () => { await opCall('/api/ops/conflict', { id: c.id, keep: 'manual' }); assetProfile(id); route(); } }, 'Keep manual'),
        h('button', { class: 'sec', onclick: async () => { await opCall('/api/ops/conflict', { id: c.id, keep: 'import' }); assetProfile(id); route(); } }, 'Use import')))) : '',
    d.link_candidates_list.filter(c => c.status === 'open').length ? h('div', {}, h('h3', {}, 'Possible links to imported records'), h('div', { class: 'note' }, 'Linking prevents counting the same asset twice. Nothing is linked without your approval.'),
      ...d.link_candidates_list.filter(c => c.status === 'open').map(c => h('div', { class: 'card' }, `${c.source_key} — ${c.reason} (score ${c.score}) `,
        h('button', { class: 'sec', onclick: async () => { try { await opCall('/api/ops/link', { id: c.id, approve: true }); assetProfile(id); route(); } catch (x) { err(x); } } }, 'Same asset — link'),
        h('button', { class: 'sec', onclick: async () => { await opCall('/api/ops/link', { id: c.id, approve: false }); assetProfile(id); route(); } }, 'Different — reject')))) : '',
    d.sources.length ? h('div', {}, h('h3', {}, 'Source records'), table(d.sources, [{ k: 'kind', label: 'Kind' }, { k: 'key', label: 'Key' }, { k: 'original_name', label: 'File' }, { k: 'sheet_name', label: 'Sheet' }, { k: 'row_num', label: 'Row' }, { k: 'missing', label: 'Note' }])) : '',
    d.status_durations.length ? h('div', {}, h('h3', {}, 'Time in each status'), table(d.status_durations, [{ k: 'status', label: 'Status' }, { k: 'from', label: 'From', f: fmtT }, { k: 'to', label: 'To', f: fmtT }, { k: 'days', label: 'Days', n: 1, d: 1 }])) : '',
    h('h3', {}, 'Full history'),
    table(evs, [{ k: 'at', label: 'Recorded', f: fmtT }, { k: 'effective_at', label: 'Effective', f: fmtT }, { k: 'category', label: 'Area' }, { k: 'event_type', label: 'Event' },
      { k: 'prev', label: 'Previous' }, { k: 'new', label: 'New' }, { k: 'source', label: 'Source' }, { k: 'ref', label: 'Reference' }, { k: 'note', label: 'Note' },
      { k: 'reverted', label: '', f: v => v ? h('span', { class: 'tag warn' }, 'reverted') : '' }], { maxh: 360 }));
}

/* ---------------- Visualize ---------------- */
const PAL = ['#1f4e79', '#4f8fc0', '#2e7d4f', '#c07a16', '#b3261e', '#7b5ea7', '#3a9e9e', '#9aa6b2', '#d4a72c', '#5c6bc0', '#8d6e63', '#26a69a'];
const STC = { 'Active': '#2e7d4f', 'Inactive': '#8a96a3', 'Idle': '#c07a16', 'Under Maintenance': '#b3261e', 'Not assessed': '#cfd6de' };
function donut(items, { title, onClick } = {}) {
  const tot = items.reduce((s, x) => s + x.value, 0) || 1;
  const g = sv('svg', { viewBox: '0 0 440 170', width: 440, style: 'max-width:100%;height:auto', role: 'img', 'aria-label': title || 'doughnut chart' });
  let a0 = -Math.PI / 2;
  items.forEach((x, i) => {
    const a1 = a0 + 2 * Math.PI * x.value / tot, large = a1 - a0 > Math.PI ? 1 : 0, R = 70, r = 42, cx = 85, cy = 85;
    const p = (a, rr) => `${cx + rr * Math.cos(a)} ${cy + rr * Math.sin(a)}`;
    const d = x.value === tot ? `M ${cx} ${cy - R} A ${R} ${R} 0 1 1 ${cx - 0.01} ${cy - R} L ${cx - 0.01} ${cy - r} A ${r} ${r} 0 1 0 ${cx} ${cy - r} Z`
      : `M ${p(a0, R)} A ${R} ${R} 0 ${large} 1 ${p(a1, R)} L ${p(a1, r)} A ${r} ${r} 0 ${large} 0 ${p(a0, r)} Z`;
    const col = STC[x.label] || PAL[i % PAL.length];
    if (x.value) g.append(sv('path', { d, fill: col, stroke: '#fff', 'stroke-width': 1.5, style: 'cursor:pointer', onclick: () => onClick && onClick(x) }, sv('title', {}, `${x.label}: ${x.value}`)));
    g.append(sv('rect', { x: 180, y: 12 + i * 18, width: 10, height: 10, fill: col }), sv('text', { x: 196, y: 21 + i * 18, 'font-size': 11, style: 'cursor:pointer', onclick: () => onClick && onClick(x) }, `${x.label} — ${x.value} (${Math.round(100 * x.value / tot)}%)`));
    a0 = a1;
  });
  g.append(sv('text', { x: 85, y: 90, 'text-anchor': 'middle', 'font-size': 16, 'font-weight': 600 }, String(tot === 1 && !items.some(x => x.value) ? 0 : tot)));
  return h('div', {}, title ? h('div', { class: 'ch-t' }, title) : '', g);
}
function stackBars(st, { title, onClick, top = 15 } = {}) {
  if (!st || !st.rows.length) return h('div', { class: 'muted' }, 'No data');
  const rows = st.rows.slice(0, top), W = 560, lw = 170, rh = 20, H = rows.length * rh + 30;
  const max = Math.max(1, ...rows.map(r => r.total));
  const g = sv('svg', { viewBox: `0 0 ${W} ${H}`, width: W, style: 'max-width:100%;height:auto', role: 'img', 'aria-label': title || 'stacked bars' });
  const colOf = (s, i) => STC[s.label] || PAL[i % PAL.length];
  rows.forEach((r, i) => {
    const y = i * rh + 4;
    g.append(sv('text', { x: lw - 6, y: y + 13, 'text-anchor': 'end', 'font-size': 11, style: 'cursor:pointer', onclick: () => onClick && onClick(r.f) }, r.label.length > 26 ? r.label.slice(0, 25) + '…' : r.label, sv('title', {}, r.label)));
    let x = lw;
    r.parts.forEach((p) => {
      const si = st.series.findIndex(s => s.key === p.key);
      const w = (W - lw - 40) * p.value / max;
      if (p.value) g.append(sv('rect', { x, y, width: Math.max(w, 0.5), height: rh - 5, fill: colOf(st.series[si], si), style: 'cursor:pointer', onclick: () => onClick && onClick(p.f) }, sv('title', {}, `${r.label} · ${p.label}: ${p.value}`)));
      x += w;
    });
    g.append(sv('text', { x: x + 4, y: y + 13, 'font-size': 11, fill: '#5d6b7a' }, String(r.total)));
  });
  const leg = h('div', { class: 'legend' }, st.series.map((s, i) => h('span', {}, h('i', { style: `background:${colOf(s, i)}` }), s.label)));
  return h('div', {}, title ? h('div', { class: 'ch-t' }, title) : '', g, leg);
}
function lineChart(series, keys, { title } = {}) {
  const pts = series.filter(s => s.available);
  if (!pts.length) return h('div', { class: 'muted' }, 'Unavailable — no recorded history for this period');
  const W = 600, H = 200, L = 40, B = 24, T = 10;
  const max = Math.max(1, ...pts.flatMap(p => keys.map(([k]) => p[k] || 0)));
  const xOf = i => L + (W - L - 10) * (series.length === 1 ? 0.5 : i / (series.length - 1)), yOf = v => T + (H - T - B) * (1 - v / max);
  const g = sv('svg', { viewBox: `0 0 ${W} ${H}`, width: W, style: 'max-width:100%;height:auto', role: 'img', 'aria-label': title || 'line chart' });
  g.append(sv('line', { x1: L, y1: H - B, x2: W - 5, y2: H - B, stroke: '#ccd' }), sv('text', { x: 4, y: T + 8, 'font-size': 10, fill: '#5d6b7a' }, String(max)));
  series.forEach((s, i) => { g.append(sv('text', { x: xOf(i), y: H - 8, 'font-size': 9, 'text-anchor': 'middle', fill: s.available ? '#5d6b7a' : '#bbb' }, s.month.slice(2))); });
  keys.forEach(([k, l], ki) => {
    let d = '';
    series.forEach((s, i) => { if (!s.available) return; d += (d ? ' L ' : 'M ') + `${xOf(i)} ${yOf(s[k] || 0)}`; });
    g.append(sv('path', { d, fill: 'none', stroke: PAL[ki % PAL.length], 'stroke-width': 2 }));
    series.forEach((s, i) => { if (s.available) g.append(sv('circle', { cx: xOf(i), cy: yOf(s[k] || 0), r: 3, fill: PAL[ki % PAL.length] }, sv('title', {}, `${s.month} · ${l}: ${s[k] || 0}`))); });
  });
  return h('div', {}, title ? h('div', { class: 'ch-t' }, title) : '', g, h('div', { class: 'legend' }, keys.map(([, l], i) => h('span', {}, h('i', { style: `background:${PAL[i % PAL.length]}` }), l))));
}
function treeView(nodes, depth = 0) {
  return h('div', { class: 'tree' }, nodes.map(n => n.children && n.children.length
    ? h('details', { open: depth < 1 }, h('summary', {}, h('a', { onclick: (e) => { e.preventDefault(); drillOps(n.f); } }, n.label), h('span', { class: 'muted' }, ` ${n.value}`)), treeView(n.children, depth + 1))
    : h('div', { class: 'leaf' }, h('a', { onclick: () => drillOps(n.f) }, n.label), h('span', { class: 'muted' }, ` ${n.value}`))));
}

V.viz = async (el) => {
  const d = await api('/api/ops/visualize');
  const sec = (id, title, ...kids) => h('section', { class: 'card', id: 'viz-' + id }, h('h3', {}, title), ...kids);
  const kp = d.kpis.map(k => h('div', { class: 'kpi', title: k.note || 'Click to see these records', onclick: () => drillOps(k.f) }, h('div', { class: 'l' }, k.label), h('div', { class: 'v' }, fmtN(k.value))));
  const P = d.procurement, L = d.logistics, M = d.monthly, C = d.commercial;
  const cmp = (lab, k) => {
    const c = M.current || {}, p = M.previous || {};
    const cv = c.available ? (c[k] || 0) : null, pv = p.available ? (p[k] || 0) : null;
    return h('div', { class: 'kpi' }, h('div', { class: 'l' }, lab), h('div', { class: 'v' }, cv == null ? 'Unavailable' : fmtN(cv)),
      h('div', { class: 'c' }, pv == null ? 'Previous month unavailable (no recorded history)' : `Previous month ${fmtN(pv)} (${cv - pv >= 0 ? '+' : ''}${cv - pv})`));
  };
  const custom = h('div', {});
  const s1 = h('input', { type: 'date' }), s2 = h('input', { type: 'date' });
  const runCustom = async () => {
    if (!s1.value || !s2.value) return;
    const m = await api('/api/ops/monthly', { start: s1.value, end: s2.value });
    const c = m.custom;
    if (!c || !c.available) { custom.replaceChildren(h('div', { class: 'muted' }, 'Unavailable — the start date is before the first recorded event.')); return; }
    const keys = [['records', 'Records'], ['op_active', 'Active'], ['op_idle', 'Idle'], ['op_maintenance', 'Maintenance'], ['op_inactive', 'Inactive'], ['log_located', 'Located'], ['log_dispatched', 'Dispatched'], ['log_in_transit', 'In transit'], ['proc_3', 'DO Received']];
    custom.replaceChildren(table(keys.map(([k, l]) => ({ m: l, a: c.start_state[k] || 0, b: c.end_state[k] || 0, d: (c.end_state[k] || 0) - (c.start_state[k] || 0) })),
      [{ k: 'm', label: 'Measure' }, { k: 'a', label: c.start, n: 1 }, { k: 'b', label: c.end, n: 1 }, { k: 'd', label: 'Change', n: 1 }]));
  };
  el.append(
    h('div', { class: 'ops-top' }, h('button', { class: 'sec', onclick: () => { location.hash = 'ops'; } }, '◂ Back to Asset Management'), h('h2', { style: 'margin:0' }, 'Visualize — operational analytics'),
      h('span', { class: 'sp' }), h('span', { class: 'muted small' }, `Generated ${fmtT(d.generated_at)} · click any value to open the matching assets`)),
    h('div', { class: 'viz-toc small' }, [['kpi', 'Overview'], ['status', 'Status'], ['sites', 'Sites'], ['dept', 'Departments'], ['proc', 'Procurement'], ['log', 'Logistics'], ['monthly', 'Monthly'], ['mmv', 'Make / model / vendor'], ['comm', 'Commercial'], ['act', 'Actions']].map(([k, l]) => h('a', { onclick: () => document.getElementById('viz-' + k).scrollIntoView({ behavior: 'smooth' }) }, l))),
    sec('kpi', 'A · Executive overview', h('div', { class: 'note small' }, 'Planned records (in procurement) and verified physical assets are counted separately. A PO line counts as one record whatever its quantity.'), h('div', { class: 'grid kpis' }, kp)),
    sec('status', 'B · Status analysis', h('div', { class: 'grid two' }, donut(d.status.doughnut, { title: 'Operational status', onClick: x => drillOps(x.f) }), stackBars(d.status.by_dept, { title: 'Status by department', onClick: drillOps })),
      h('div', { class: 'grid two' }, stackBars(d.status.by_type, { title: 'Status by type', onClick: drillOps }), stackBars(d.status.by_make, { title: 'Status by make', onClick: drillOps })),
      h('div', { class: 'ch-t' }, 'Time in current status'), table(d.status.durations, [{ k: 'status', label: 'Status', f: (v, x) => h('a', { onclick: () => drillOps(x.f) }, v) }, { k: 'n', label: 'Assets with a start date', n: 1 }, { k: 'median_days', label: 'Median days', n: 1, d: 1 }, { k: 'max_days', label: 'Longest days', n: 1, d: 1 }])),
    sec('sites', 'C · Site allocation', h('div', { class: 'small muted' }, `${d.sites.inactive_site_assets} records at inactive sites · ${d.sites.awaiting_verification} awaiting site verification`),
      stackBars(d.status.by_site, { title: 'Assets per site by status', onClick: drillOps, top: 20 }),
      table(d.sites.table, [{ k: 'site', label: 'Site', f: (v, x) => h('a', { onclick: () => drillOps(x.f) }, v) }, { k: 'status', label: 'Site status', f: tagFor }, { k: 'total', label: 'Records', n: 1 }, { k: 'confirmed', label: 'Confirmed', n: 1 }, { k: 'intended_only', label: 'Intended only', n: 1 },
        { k: 'awaiting_verification', label: 'Awaiting verif.', n: 1 }, { k: 'active', label: 'Active', n: 1 }, { k: 'idle', label: 'Idle', n: 1 }, { k: 'maintenance', label: 'Maint.', n: 1 }, { k: 'inactive', label: 'Inactive', n: 1 }, { k: 'not_assessed', label: 'Not assessed', n: 1 }], { maxh: 320 })),
    sec('dept', 'D · Department analysis', stackBars(d.departments.stack, { title: 'Types per department', onClick: drillOps }), h('div', { class: 'ch-t' }, 'Department → type → make → model'), treeView(d.departments.tree)),
    sec('proc', 'E · Procurement pipeline', h('div', { class: 'grid two' }, h('div', {}, hbar(P.stages.map(s => ({ ...s })), { title: 'Records by procurement stage', onClick: x => x.f && drillOps(x.f) })),
      h('div', {}, h('div', { class: 'ch-t' }, 'Milestone durations'), table(P.spans, [{ k: 'from', label: 'From' }, { k: 'to', label: 'To', f: v => v === 'DO Done' ? 'DO Received' : v }, { k: 'n', label: 'Assets', n: 1 }, { k: 'median_days', label: 'Median days', n: 1, d: 1 }, { k: 'p90_days', label: '90th pct days', n: 1, d: 1 }]), h('div', { class: 'muted small' }, P.note))),
      h('div', { class: 'ch-t' }, 'Ageing in current stage'), h('div', { class: 'grid three' }, P.ageing.map(a => hbar(a.bands, { title: a.stage, onClick: x => drillOps(x.f) }))),
      h('div', { class: 'grid two' }, stackBars(P.by_vendor, { title: 'Vendor progress', onClick: drillOps }), stackBars(P.by_dept, { title: 'Department progress', onClick: drillOps }))),
    sec('log', 'F · Dispatch & logistics', h('div', { class: 'grid two' }, hbar(L.stages, { title: 'Logistics stage (procurement complete or pre-existing)', onClick: x => drillOps(x.f) }), hbar(L.transit_ageing, { title: 'Days since dispatch (open movements)', onClick: x => drillOps(x.f) })),
      h('div', { class: 'small' }, `In transit: ${L.in_transit} · past ETA: ${L.eta_passed} · completed later movements: ${L.movements} · dispatch→located median: ${L.dispatch_to_located.median_days ?? 'unavailable'} d (n=${L.dispatch_to_located.n})`),
      L.transporters.length ? hbar(L.transporters, { title: 'Open movements by transporter' }) : ''),
    sec('monthly', 'G · Monthly & historical comparison', M.available ? h('div', {},
      h('div', { class: 'grid kpis' }, cmp('Records (month end)', 'records'), cmp('Active', 'op_active'), cmp('Idle', 'op_idle'), cmp('Under maintenance', 'op_maintenance'), cmp('Located', 'log_located'), cmp('Added in month', 'added'), cmp('Procurement completed in month', 'proc_completed'), cmp('Arrivals (located) in month', 'located_events')),
      lineChart(M.series, [['records', 'Records'], ['op_active', 'Active'], ['op_idle', 'Idle'], ['op_maintenance', 'Maintenance'], ['log_located', 'Located']], { title: 'Month-end position (last 12 months)' }),
      lineChart(M.series, [['added', 'Added'], ['proc_completed', 'Procurement completed'], ['located_events', 'Arrivals'], ['status_changes', 'Status changes']], { title: 'Activity per month' }),
      h('div', { class: 'tbl-tools' }, 'Custom comparison: ', s1, ' vs ', s2, h('button', { class: 'sec', onclick: runCustom }, 'Compare')), custom,
      h('div', { class: 'muted small' }, M.method)) : h('div', { class: 'muted' }, 'Unavailable — ' + M.reason)),
    sec('mmv', 'H · Make, model & vendor', h('div', { class: 'grid two' }, hbar(d.mmv.makes, { title: 'Records by make', onClick: x => x.f && drillOps(x.f) }), hbar(d.mmv.models, { title: 'Top models', onClick: x => x.f && drillOps(x.f) })),
      stackBars(d.mmv.vendors, { title: 'Vendors by procurement stage', onClick: drillOps })),
    sec('comm', 'I · Commercial (credit period & FOC)', h('div', { class: 'grid two' }, hbar(C.credit_bands, { title: `Credit period (median ${C.credit_median_days ?? '—'} days; ${C.credit_coverage})`, onClick: x => drillOps(x.f) }), donut(C.foc, { title: 'FOC classification', onClick: x => drillOps(x.f) })),
      h('div', { class: 'muted small' }, C.note)),
    sec('act', 'J · Action centre', d.actions.length ? table(d.actions, [{ k: 'priority', label: 'Priority', f: v => h('span', { class: 'tag ' + (v === 'P1' ? 'bad' : v === 'P2' ? 'warn' : '') }, v) }, { k: 'title', label: 'Action', f: (v, x) => h('a', { onclick: () => drillOps(x.f) }, v) }, { k: 'count', label: 'Assets', n: 1 }, { k: 'why', label: 'Why' }]) : h('div', { class: 'muted' }, 'Nothing needs attention.')),
    h('div', { class: 'card' }, h('h3', {}, 'More analysis'), h('div', { class: 'small' }, 'Import evidence views (reconciliation, PO/DO quantities, data quality, review queue, knowledge centre) are in the menu on the left.')));
};

window.addEventListener('hashchange', () => document.querySelectorAll('.modal-bg').forEach(m => m.remove()));
