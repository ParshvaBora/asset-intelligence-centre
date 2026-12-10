'use strict';
/* Data Source Management (three primary files), Total Assets and Month-wise views.
   Uses helpers from app.js / ops.js (h, api, post, table, fmtN, fmtT, openDrawer, closeDrawer, flash, err, route, drillOps). */
const SRC = { staged: {}, busy: {}, results: null, dict: null, analysing: false,
  collapsed: localStorage.getItem('aicSrcCollapsed') };
const SRC_ORDER = ['po', 'do', 'asset'];
const LINK_CLS = {
  verified_exact: ['Verified', '#2e7d32'], user_approved: ['Approved', '#43a047'], verified: ['Verified', '#2e7d32'],
  high_confidence: ['High confidence', '#7cb342'], probable_review: ['Probable', '#f9a825'], probable: ['Probable', '#f9a825'],
  ambiguous: ['Ambiguous', '#ef6c00'], contradictory: ['Contradictory', '#c62828'], unmatched: ['Unmatched', '#9aa5b1'],
  transfer: ['Transfer (not fulfilment)', '#607d8b'], no_reference: ['No PO reference', '#d5dbe1'] };
const fmtB = b => b == null ? '—' : b < 1024 ? b + ' B' : b < 1048576 ? (b / 1024).toFixed(1) + ' KB' : (b / 1048576).toFixed(1) + ' MB';
const fmtD = d => d ? String(d).slice(0, 10) : '—';

async function srcDict() { if (!SRC.dict) SRC.dict = (await api('/api/imports')).dictionary; return SRC.dict; }

async function stageFile(role, file) {
  if (!file) return;
  if (!/\.(xlsx|csv)$/i.test(file.name)) { err(new Error('Use an .xlsx or .csv file. (.xlsm/.xls: open in Excel and save as .xlsx)')); return; }
  SRC.busy[role] = `Reading “${file.name}” locally…`; SRC.results = null; route();
  try {
    const r = await post('/api/sources/stage', await file.arrayBuffer(), true, { 'X-Filename': encodeURIComponent(file.name), 'X-Filename-Enc': '1', 'X-Role': role });
    const sel = new Set(r.summary.sheets.filter(s => s.selected).map(s => s.sheet));
    SRC.staged[role] = { token: r.token, summary: r.summary, profile: r.profile, sheets: sel, mapping: null, as_of: r.summary.reporting_date || '' };
  } catch (e) { err(e); }
  delete SRC.busy[role];
  route();
}

async function analyseAll() {
  if (SRC.analysing) return;
  const items = Object.entries(SRC.staged).map(([role, s]) => ({ token: s.token, role, sheets: [...s.sheets], mapping: s.mapping, as_of: s.as_of || null }));
  if (items.some(i => !i.sheets.length)) { err(new Error('Select at least one worksheet for every staged file.')); return; }
  SRC.analysing = true; route();
  try {
    const r = await post('/api/sources/analyse', { items });
    SRC.results = r.results; SRC.staged = {}; SRC.collapsed = '0';
    const ok = r.results.filter(x => x.status === 'committed').length;
    flash(items.length ? `Analysis complete — ${ok} file(s) imported, data reconciled and dashboard updated` : 'Reconciliation re-run and dashboard updated');
  } catch (e) { err(e); }
  SRC.analysing = false; route();
}

function dropZone(role, label) {
  const inp = h('input', { type: 'file', accept: '.xlsx,.csv', hidden: true, onchange: e => stageFile(role, e.target.files[0]) });
  const z = h('div', { class: 'dz', tabindex: 0, role: 'button', 'aria-label': 'Choose ' + label,
    onclick: () => inp.click(), onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); inp.click(); } } },
    h('div', { class: 'dz-t' }, 'Drop file here or ', h('span', { class: 'lnk-t' }, 'browse')), h('div', { class: 'dz-s' }, '.xlsx or .csv · processed on this computer only'), inp);
  return { zone: z, input: inp };
}
function dragTarget(el, role) {
  el.addEventListener('dragover', e => { e.preventDefault(); el.classList.add('drag'); });
  el.addEventListener('dragleave', () => el.classList.remove('drag'));
  el.addEventListener('drop', e => { e.preventDefault(); el.classList.remove('drag'); const f = e.dataTransfer.files[0]; if (f) stageFile(role, f); });
}
const kvr = (k, v) => h('div', { class: 'skv' }, h('span', {}, k), h('span', {}, v == null || v === '' ? '—' : v));
const badge = (t, cls) => h('span', { class: 'sbadge ' + cls }, t);

function sourceCard(role, s) {
  const st = SRC.staged[role];
  const cur = s.current;
  const card = h('div', { class: 'scard' });
  dragTarget(card, role);
  const { zone, input } = dropZone(role, s.label);
  const state = SRC.busy[role] ? badge('Reading…', 'b-info') : st ? badge(st.summary.validation === 'ok' ? 'Ready to analyse' : st.summary.validation === 'error' ? 'Not usable' : 'Ready — review advised', st.summary.validation === 'ok' ? 'b-info' : st.summary.validation === 'error' ? 'b-bad' : 'b-warn')
    : cur.length ? badge('Loaded', 'b-ok') : badge('Not loaded', 'b-mute');
  card.append(h('div', { class: 'sc-h' }, h('div', {}, h('div', { class: 'sc-t' }, s.label), h('div', { class: 'sc-q' }, s.question)), state));
  if (SRC.busy[role]) { card.append(h('div', { class: 'sc-busy' }, h('span', { class: 'spin' }), SRC.busy[role])); return card; }
  if (st) {
    const sm = st.summary;
    const asof = h('input', { type: 'date', value: st.as_of || '', onchange: e => { st.as_of = e.target.value; } });
    card.append(h('div', { class: 'sc-b' },
      kvr('File', h('span', { class: 'trunc', title: sm.file_name }, sm.file_name)), kvr('Size', fmtB(sm.size_bytes)),
      kvr('Worksheets', `${sm.sheets.filter(x => x.usable).length} detected · ${st.sheets.size} selected`),
      kvr('Records', fmtN(sm.sheets.filter(x => st.sheets.has(x.sheet)).reduce((a, x) => a + (x.data_rows || 0), 0))),
      kvr('Reporting date', h('span', {}, asof, sm.reporting_date ? '' : h('span', { class: 'muted small' }, ' not detected'))),
      kvr('Template', sm.template ? (sm.template.matches ? h('span', { class: 'ok-t' }, 'Matches reference layout') : h('span', { class: 'warn-t' }, 'Layout differs from reference — review mapping')) : 'Will become the reference layout'),
      kvr('Validation', sm.validation === 'ok' ? h('span', { class: 'ok-t' }, 'Passed') : h('span', { class: sm.validation === 'error' ? 'bad-t' : 'warn-t' }, sm.validation === 'error' ? 'Failed' : 'Review advised')),
      sm.issues.concat(sm.missing_key_fields.length ? [`Key fields not recognised: ${sm.missing_key_fields.join(', ')} — map them in Review mapping if the file has them.`] : [])
        .concat(sm.warnings).map(w => h('div', { class: 'sc-warn' }, w)),
      h('details', { class: 'sc-sheets' }, h('summary', {}, 'Worksheets'), sm.sheets.map(x => x.usable ?
        h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: st.sheets.has(x.sheet), onchange: e => { e.target.checked ? st.sheets.add(x.sheet) : st.sheets.delete(x.sheet); route(); } }),
          h('span', { class: 'trunc' }, x.sheet), h('span', { class: 'muted' }, `${fmtN(x.data_rows)} rows${x.state && x.state !== 'visible' ? ' · ' + x.state : ''}`))
        : h('div', { class: 'muted small' }, `${x.sheet}: ${x.reason}`)))),
      h('div', { class: 'sc-a' }, h('button', { class: 'sec sm', onclick: () => mappingDrawer(role) }, 'Review mapping'),
        h('button', { class: 'ghost sm', onclick: () => { delete SRC.staged[role]; route(); } }, 'Discard')));
    return card;
  }
  if (!cur.length) { card.append(zone); return card; }
  const c0 = cur[0];
  card.append(h('div', { class: 'sc-b' },
    kvr('File', h('span', { class: 'trunc', title: cur.map(c => c.file_name).join(', ') }, c0.file_name + (cur.length > 1 ? ` +${cur.length - 1}` : ''))), kvr('Size', fmtB(c0.size_bytes)),
    kvr('Worksheets', `${s.sheets.length} used`), kvr('Records', fmtN(s.records) + (s.excluded_rows ? ` (${fmtN(s.excluded_rows)} non-data rows excluded)` : '')),
    kvr('Reporting period', s.period ? (s.period.from === s.period.to ? fmtD(s.period.from) : `${fmtD(s.period.from)} – ${fmtD(s.period.to)}`) : '—'),
    kvr('Last import', fmtT(s.last_import)),
    kvr('Data quality', s.dq.errors || s.dq.warnings ? h('a', { title: s.dq.top.map(t => `${t.code}: ${t.n}`).join('\n'), onclick: () => { location.hash = 'import'; } },
      `${s.dq.errors ? s.dq.errors + ' errors · ' : ''}${fmtN(s.dq.warnings)} warnings`) : h('span', { class: 'ok-t' }, 'No warnings')),
    kvr('Template', s.template ? h('span', { class: 'trunc', title: s.template.file_name }, s.template.file_name) : '—'),
    kvr('Versions', h('a', { onclick: () => versionsDrawer(role, s) }, `${s.versions.filter(v => v.status === 'superseded').length} older` + (s.history_snapshots ? ` · ${s.history_snapshots} dated history` : '') + ' · view'))),
    h('div', { class: 'sc-a' }, h('button', { class: 'sec sm', onclick: () => input.click() }, 'Replace'),
      h('button', { class: 'ghost sm', onclick: () => analyseAll(), title: 'Re-run reconciliation with the current files' }, 'Refresh'),
      h('button', { class: 'ghost sm danger', onclick: () => removeDrawer(role, s) }, 'Remove'), input));
  return card;
}

function linkBar(title, counts) {
  const tot = Object.values(counts || {}).reduce((a, b) => a + b, 0);
  const segs = Object.entries(counts || {}).sort((a, b) => b[1] - a[1]);
  return h('div', { class: 'lbar' }, h('div', { class: 'lbar-h' }, h('span', {}, title), h('span', { class: 'muted' }, tot ? fmtN(tot) + ' records' : 'No data')),
    h('div', { class: 'lbar-b' }, tot ? segs.map(([k, n]) => h('i', { style: `flex:${n};background:${(LINK_CLS[k] || [k, '#bbb'])[1]}`, title: `${(LINK_CLS[k] || [k])[0]}: ${n}` })) : h('i', { style: 'flex:1;background:#eef0f3' })),
    h('div', { class: 'lbar-l' }, segs.map(([k, n]) => h('span', {}, h('b', { style: `background:${(LINK_CLS[k] || [k, '#bbb'])[1]}` }), `${(LINK_CLS[k] || [k])[0]} ${fmtN(n)}`))));
}

function sourcesPanel(d) {
  const S_ = d.sources;
  const loaded = SRC_ORDER.filter(r => S_[r].current.length).length;
  const staged = Object.keys(SRC.staged).length;
  const collapsed = staged || Object.keys(SRC.busy).length || SRC.analysing ? false : SRC.collapsed == null ? loaded === 3 : SRC.collapsed === '1';
  const toggle = h('button', { class: 'ghost sm', onclick: () => { SRC.collapsed = collapsed ? '0' : '1'; localStorage.setItem('aicSrcCollapsed', SRC.collapsed); route(); } }, collapsed ? 'Show' : 'Hide');
  const run = h('button', { class: 'primary', disabled: SRC.analysing || (!staged && !loaded), onclick: analyseAll },
    SRC.analysing ? 'Analysing…' : staged ? `Analyse & Reconcile All Files (${staged} new)` : 'Analyse & Reconcile All Files');
  const head = h('div', { class: 'sp-h' },
    h('div', { class: 'sp-ti' }, h('span', { class: 'sp-t' }, 'Data sources'),
      h('span', { class: 'sp-s' }, `${loaded} of 3 loaded`, d.last_analysis ? ` · last analysed ${fmtT(d.last_analysis)}` : ''),
      collapsed ? h('span', { class: 'sp-chips' }, SRC_ORDER.map(r => h('span', { class: 'sp-chip ' + (S_[r].current.length ? 'on' : '') }, S_[r].short))) : ''),
    h('span', { class: 'sp' }), run, toggle);
  const panel = h('section', { class: 'spanel' + (collapsed ? ' collapsed' : '') }, head);
  if (collapsed) return panel;
  if (SRC.analysing) panel.append(h('div', { class: 'sp-run' }, h('span', { class: 'spin' }), 'Importing, reconciling the three sources and updating the asset register locally… large files can take a minute.'));
  panel.append(h('div', { class: 'sp-grid' }, SRC_ORDER.map(r => sourceCard(r, S_[r]))));
  if (SRC.results && SRC.results.length) panel.append(h('div', { class: 'sp-res' }, SRC.results.map(x => h('div', { class: x.status === 'error' ? 'bad-t' : x.status === 'duplicate' ? 'muted' : '' },
    `${(S_[x.role] || {}).label || x.role}: `, x.status === 'committed' ? `imported (${Object.values(x.rows || {}).reduce((a, k) => a + (k.data || 0), 0)} data rows, report date ${x.as_of})${x.superseded && x.superseded.length ? ' · previous version kept as older version' : ''}${x.kept_as_history && x.kept_as_history.length ? ' · earlier-dated files kept as history' : ''}`
      : x.status === 'duplicate' ? 'this exact file is already the current data — nothing changed' : x.error))));
  if (loaded) {
    const m = d.measures, rc = d.reconciliation;
    const tile = (l, v, note) => h('div', { class: 'mt', title: note || '' }, h('div', { class: 'mt-v' }, v == null ? '—' : fmtN(v, 2)), h('div', { class: 'mt-l' }, l));
    panel.append(h('div', { class: 'sp-sum' },
      h('div', { class: 'sp-st' }, 'Reconciliation summary', h('span', { class: 'muted' }, ' · measures are counted separately and never added together')),
      h('div', { class: 'mts' }, tile('Purchase orders', m.purchase_orders), tile('PO lines', m.po_lines, m.po_lines_unnumbered ? `${m.po_lines_unnumbered} planning lines without a PO number` : ''), tile('Ordered qty', m.ordered_qty, 'Excludes cancelled lines'),
        tile('Delivery orders', m.delivery_orders), tile('DO lines', m.do_lines), tile('DO issued qty', m.issued_qty), tile('Dispatched qty', m.dispatched_qty), tile('Received qty', m.received_qty),
        tile('Register assets', m.register_assets, 'Distinct identities in the master asset file(s)'), tile('Planned records', m.planned_records), tile('Verified physical', m.verified_physical, 'Located and site confirmed')),
      h('div', { class: 'lbars' }, linkBar('PO → DO', rc.po_do), linkBar('DO → Asset', rc.do_asset), linkBar('Asset → PO', rc.asset_po)),
      rc.open_link_reviews ? h('div', { class: 'sp-rev' }, `${fmtN(rc.open_link_reviews)} possible record links need confirmation. `, h('a', { onclick: () => drillOps({ dq: ['link'] }) }, 'Show affected assets'), ' · ', h('a', { onclick: () => { location.hash = 'review'; } }, 'PO/DO review queue')) : ''));
  }
  return panel;
}

async function mappingDrawer(role) {
  const st = SRC.staged[role];
  const dict = (await srcDict())[role] || {};
  const fields = Object.entries(dict);
  st.mapping = st.mapping || {};
  const body = st.profile.sheets.filter(s => st.sheets.has(s.sheet)).map(s => {
    st.mapping[s.sheet] = st.mapping[s.sheet] || Object.fromEntries(s.columns.map(c => { const m = s.mapping[c.column] || {}; return [c.column, { target: m.target || null, options: m.options || {}, method: m.method }]; }));
    return h('div', { class: 'mapsheet' }, h('div', { class: 'det-t' }, `Worksheet: ${s.sheet}`, h('span', { class: 'muted' }, ` · header row ${s.header_row}, ${fmtN(s.data_rows)} data rows`)),
      s.schema_drift ? h('div', { class: 'warnbox' }, s.schema_drift) : '',
      h('table', { class: 'maptbl' }, h('thead', {}, h('tr', {}, ['Source column', 'Meaning in this application', 'Filled', 'Examples'].map(t => h('th', {}, t)))),
        h('tbody', {}, s.columns.map(c => {
          const cur = st.mapping[s.sheet][c.column];
          return h('tr', {}, h('td', {}, c.column, c.hidden ? h('span', { class: 'muted' }, ' (hidden)') : ''),
            h('td', {}, h('select', { onchange: e => { cur.target = e.target.value || null; cur.method = 'user'; } }, h('option', { value: '' }, 'Keep as extra information'),
              fields.map(([k, v]) => h('option', { value: k, selected: k === cur.target, title: v.description }, `${k.replace(/_/g, ' ')}`))), cur.method && cur.method !== 'user' ? h('div', { class: 'muted small' }, 'suggested: ' + cur.method) : ''),
            h('td', { class: 'n' }, fmtN(c.filled)), h('td', { class: 'small muted trunc', style: 'max-width:260px' }, (c.examples || []).join(' · ')));
        }))));
  });
  openDrawer(h('h2', {}, `Review mapping — ${role === 'asset' ? 'Master asset' : role.toUpperCase()} file`),
    h('div', { class: 'note' }, 'Suggestions come from the column titles and the values they contain, using the local equipment knowledge base. Confirmed mappings are remembered for future files with the same layout. Unmapped columns are kept as extra information — nothing is discarded. Example values are shown on this computer only.'),
    ...body, h('div', { class: 'tbl-tools' }, h('button', { class: 'primary', onclick: () => { closeDrawer(); flash('Mapping saved for this analysis'); } }, 'Save mapping'), h('button', { class: 'sec', onclick: closeDrawer }, 'Cancel')));
}

function versionsDrawer(role, s) {
  openDrawer(h('h2', {}, `${s.label} — versions`),
    h('div', { class: 'note' }, role === 'asset' ? 'A new master file becomes the current data. Files with an earlier report date stay as dated history; a file for the same date replaces the earlier version. Older versions are kept and can be restored.' : 'A new file replaces the current one. Older versions are kept and can be restored at any time.'),
    table(s.versions, [{ k: 'file_name', label: 'File' }, { k: 'as_of_date', label: 'Report date' }, { k: 'imported_at', label: 'Imported', f: fmtT }, { k: 'size_bytes', label: 'Size', f: fmtB },
      { k: 'status', label: 'Status', f: v => v === 'committed' ? badge('Current', 'b-ok') : badge('Older version', 'b-mute') },
      { k: 'x', label: '', v: () => '', f: (v, x) => x.status === 'superseded' ? h('button', { class: 'sec sm', onclick: async () => { try { await post('/api/sources/restore', { batch_id: x.batch_id }); closeDrawer(); flash('Version restored and data re-analysed'); route(); } catch (e) { err(e); } } }, 'Restore')
        : h('button', { class: 'ghost sm', onclick: async () => { try { await post('/api/sources/template', { role, batch_id: x.batch_id }); flash('Reference layout updated'); closeDrawer(); route(); } catch (e) { err(e); } } }, 'Use as reference layout') }]));
}

function removeDrawer(role, s) {
  const reason = h('textarea', { rows: 3, placeholder: 'Reason (kept in the audit trail)' });
  openDrawer(h('h2', {}, `Remove ${s.label}`), h('div', { class: 'note warn' }, 'The file’s data is withdrawn from analysis and the dashboard is re-synchronised. The file stays stored locally and can be restored from Versions. Manual entries and decisions are not affected.'),
    reason, h('div', { class: 'tbl-tools' }, h('button', { class: 'danger-b', onclick: async () => { try { await post('/api/sources/remove', { role, reason: reason.value }); closeDrawer(); flash(`${s.label} removed from analysis`); route(); } catch (e) { err(e); } } }, 'Remove from analysis'),
      h('button', { class: 'sec', onclick: closeDrawer }, 'Cancel')));
}

/* ---------------- shared page chrome for the secondary screens ---------------- */
function pageHead(title, sub) {
  return h('div', { class: 'ops-top' }, h('button', { class: 'ghost', onclick: () => { location.hash = 'ops'; } }, '‹ Asset Management'),
    h('div', {}, h('h2', { class: 'pg-t' }, title), sub ? h('div', { class: 'pg-s' }, sub) : ''), h('span', { class: 'sp' }),
    h('button', { class: 'sec', onclick: () => { location.hash = 'total'; } }, 'Total assets'), h('button', { class: 'sec', onclick: () => { location.hash = 'monthwise'; } }, 'Month-wise'),
    h('button', { class: 'sec', onclick: () => { location.hash = 'viz'; } }, 'Visualize'));
}
const ATTR = [{ k: 'id', label: 'Asset ID / serial' }, { k: 'type', label: 'Type' }, { k: 'make', label: 'Make' }, { k: 'model', label: 'Model' }, { k: 'dept', label: 'Department' }, { k: 'site', label: 'Site' }, { k: 'status', label: 'Recorded status' }];

V.total = async (el) => {
  const [t, s] = await Promise.all([api('/api/sources/total'), api('/api/sources')]);
  el.append(pageHead('Total assets', t.current.as_of ? `Current master file as of ${t.current.as_of}${t.previous ? ` compared with previous upload as of ${t.previous.as_of}` : ' — upload a newer master file to see changes'}` : 'No master asset file loaded yet'));
  if (!t.current.total && !t.versions.length) { el.append(h('div', { class: 'card empty' }, 'Load the Master Asset file in Data sources on the Asset Management screen.')); return; }
  const ch = (a, b) => b == null ? '' : h('span', { class: a - b > 0 ? 'up' : a - b < 0 ? 'down' : 'muted' }, a - b === 0 ? ' no change' : ` ${a - b > 0 ? '+' : ''}${fmtN(a - b)} vs previous`);
  const m = s.measures;
  const tile = (l, v, sub, onclick) => h('div', { class: 'kt' + (onclick ? ' click' : ''), onclick }, h('div', { class: 'kt-l' }, l), h('div', { class: 'kt-v' }, v == null ? '—' : fmtN(v)), h('div', { class: 'kt-s' }, sub || ''));
  const TAB = localStorage.getItem('aicTotTab') || 'new';
  el.append(h('div', { class: 'kts' },
    tile('Assets in current master file', t.current.total, ch(t.current.total, t.previous && t.previous.total)),
    tile('Previous upload', t.previous ? t.previous.total : null, t.previous ? `as of ${t.previous.as_of}` : 'none yet'),
    tile('New since previous', t.previous ? t.new.length : null, '', () => setTab('new')),
    tile('No longer listed (old)', t.previous ? t.no_longer_listed.length : null, 'kept as old records', () => setTab('gone')),
    tile('Site changed', t.previous ? t.site_changed.length : null, '', () => setTab('site')),
    tile('Status changed', t.previous ? t.status_changed.length : null, '', () => setTab('status')),
    tile('Verified physical (dashboard)', m.verified_physical, 'located and site confirmed', () => drillOps({ dq: ['physical'] })),
    tile('Old records (all files)', m.old_records, 'from earlier PO, DO and master files', () => drillOps({ currency: ['old'] })),
    tile('Planned / incoming records', m.planned_records, `${fmtN(t.po.current ? t.po.current.lines : null)} PO lines${t.po.previous ? ` (previous file ${fmtN(t.po.previous.lines)})` : ''}`, () => drillOps({ origin: ['po', 'do'] }))));
  function setTab(k) { localStorage.setItem('aicTotTab', k); route(); }
  const bd = (title, rows, col) => h('div', { class: 'card' }, h('h3', {}, title), table(rows, [{ k: 'label', label: col }, { k: 'current', label: 'Current', n: 1 }, { k: 'previous', label: 'Previous', n: 1 },
    { k: 'change', label: 'Change', n: 1, f: v => v == null ? '—' : h('span', { class: v > 0 ? 'up' : v < 0 ? 'down' : 'muted' }, (v > 0 ? '+' : '') + fmtN(v)) }], { maxh: 320, sort: 'current' }));
  el.append(h('div', { class: 'grid three' }, bd('By department', t.by_department, 'Department'), bd('By type', t.by_type, 'Type'), bd('By site', t.by_site, 'Site')));
  const tabs = [['new', 'New since previous', t.new, ATTR], ['gone', 'No longer listed (old)', t.no_longer_listed, ATTR],
    ['site', 'Site changed', t.site_changed, [...ATTR.slice(0, 5), { k: 'from_site', label: 'Previous site' }, { k: 'site', label: 'Current site' }]],
    ['status', 'Status changed', t.status_changed, [...ATTR.slice(0, 5), { k: 'from_status', label: 'Previous status' }, { k: 'status', label: 'Current status' }]],
    ['old', 'All old records', t.old_records, ATTR]];
  const cur = tabs.find(x => x[0] === TAB) || tabs[0];
  el.append(h('div', { class: 'card' }, h('div', { class: 'tabs' }, tabs.map(([k, l, rows]) => h('a', { class: k === cur[0] ? 'active' : '', onclick: () => setTab(k) }, `${l} (${fmtN(rows.length)})`))),
    cur[0] === 'old' ? h('div', { class: 'small muted' }, 'Assets seen in an earlier master file but not in the current one. They are kept as old records, never deleted.') : '',
    !t.previous && cur[0] !== 'old' ? h('div', { class: 'empty' }, 'Comparison appears after the next master file upload.') : table(cur[2], cur[3], { maxh: 420 })));
  el.append(h('div', { class: 'grid two' },
    h('div', { class: 'card' }, h('h3', {}, 'Master file versions'), table(t.versions, [{ k: 'file_name', label: 'File' }, { k: 'as_of', label: 'Report date' }, { k: 'imported_at', label: 'Imported', f: fmtT }, { k: 'assets', label: 'Assets', n: 1 },
      { k: 'status', label: 'Status', f: v => badge(v === 'current' ? 'Current' : v === 'previous' ? 'Previous' : v === 'history' ? 'History' : 'Older version', v === 'current' ? 'b-ok' : 'b-mute') }], { maxh: 260 })),
    h('div', { class: 'card' }, h('h3', {}, 'Purchase and delivery orders'), h('table', { class: 'kvt' }, h('thead', {}, h('tr', {}, h('th', {}, ''), h('th', { class: 'n' }, 'Current file'), h('th', { class: 'n' }, 'Previous file'))),
      h('tbody', {}, [['PO lines', t.po, 'lines'], ['Purchase orders', t.po, 'pos'], ['Ordered qty', t.po, 'qty'], ['DO lines', t.do, 'lines'], ['Delivery orders', t.do, 'dos'], ['DO issued qty', t.do, 'qty']].map(([l, o, k]) =>
        h('tr', {}, h('td', {}, l), h('td', { class: 'n' }, fmtN(o.current ? o.current[k] : null, 2)), h('td', { class: 'n' }, fmtN(o.previous ? o.previous[k] : null, 2)))))))));
};

V.monthwise = async (el) => {
  const d = await api('/api/sources/monthly');
  el.append(pageHead('Month-wise assets', 'Each month uses the latest master asset file dated in that month; PO and DO figures use their document dates.'));
  if (!d.months.length) { el.append(h('div', { class: 'card empty' }, 'No dated data yet. Load the three files in Data sources.')); return; }
  const snaps = d.rows.filter(r => r.assets != null);
  const W = 720, H = 180, max = Math.max(1, ...snaps.map(r => r.assets));
  const bw = Math.min(46, (W - 40) / Math.max(1, d.rows.length) - 8);
  const svg = sv('svg', { viewBox: `0 0 ${W} ${H + 28}`, width: W, style: 'max-width:100%;height:auto' });
  d.rows.forEach((r, i) => {
    const x = 30 + i * ((W - 40) / d.rows.length);
    if (r.assets != null) {
      const bh = (H - 20) * r.assets / max;
      svg.append(sv('rect', { x, y: H - bh, width: bw, height: bh, fill: '#1f4e79', rx: 2 }), sv('text', { x: x + bw / 2, y: H - bh - 4, 'text-anchor': 'middle', 'font-size': 11, fill: '#374151' }, fmtN(r.assets)));
    } else svg.append(sv('text', { x: x + bw / 2, y: H - 4, 'text-anchor': 'middle', 'font-size': 10, fill: '#9ca3af' }, '—'));
    svg.append(sv('text', { x: x + bw / 2, y: H + 16, 'text-anchor': 'middle', 'font-size': 11, fill: '#6b7280' }, r.month));
  });
  svg.append(sv('line', { x1: 24, x2: W, y1: H, y2: H, stroke: '#d1d5db' }));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Assets in the master file, by month'), svg,
    h('div', { class: 'small muted' }, `${snaps.length} of ${d.rows.length} months have a master file. Upload each month’s master file (its report date is read from the file name or title, or set it before analysing) to fill the gaps.`)));
  el.append(h('div', { class: 'card' }, h('h3', {}, 'Monthly summary'), table(d.rows, [{ k: 'month', label: 'Month' }, { k: 'master_as_of', label: 'Master file date' }, { k: 'assets', label: 'Assets', n: 1 },
    { k: 'new_vs_prev', label: 'New', n: 1 }, { k: 'gone_vs_prev', label: 'No longer listed', n: 1 }, { k: 'pos', label: 'POs', n: 1 }, { k: 'po_lines', label: 'PO lines', n: 1 }, { k: 'po_qty', label: 'Ordered qty', n: 1 },
    { k: 'do_lines', label: 'DO lines', n: 1 }, { k: 'do_qty', label: 'DO qty', n: 1 }, { k: 'dispatched_qty', label: 'Dispatched', n: 1 }, { k: 'received_qty', label: 'Received', n: 1 },
    { k: 'records_added', label: 'Records added', n: 1 }, { k: 'manual_added', label: 'Added manually', n: 1 }], { sort: 'month', dir: -1 })));
  const piv = (title, rows, col) => h('div', { class: 'card' }, h('h3', {}, title), rows.length ? table(rows, [{ k: 'label', label: col }, ...d.snapshot_months.map(m => ({ k: m, label: m, n: 1 }))], { maxh: 380 }) : h('div', { class: 'muted' }, 'Needs at least one master file.'));
  el.append(h('div', { class: 'grid two' }, piv('Assets by department', d.by_department, 'Department'), piv('Assets by type', d.by_type, 'Type')));
};
