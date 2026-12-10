'use strict';
/* Dashboard design system: icons, charts and cards for the Asset Management overview.
   Every number is a count from the local API (nothing estimated); every chart element filters the register. */

// ---- icons: one 24px line set, 1.8 stroke, round joins ------------------------------------------
const IC = {
  box: 'M21 8 12 3 3 8v8l9 5 9-5V8zM3 8l9 5 9-5M12 13v8',
  pin: 'M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21zM12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z',
  pulse: 'M3 12h4l3-7 4 14 3-7h4',
  truck: 'M2.5 6.5h11v9h-11zM13.5 9.5h4l3.5 3.5v2.5h-7.5M6.5 18.5a1.8 1.8 0 1 0 0-3.6 1.8 1.8 0 0 0 0 3.6zM17.5 18.5a1.8 1.8 0 1 0 0-3.6 1.8 1.8 0 0 0 0 3.6z',
  clip: 'M9 3.5h6v3H9zM7.5 5H5v16h14V5h-2.5M8.5 11h7M8.5 15h4.5',
  alert: 'M12 3.5 2.5 20h19L12 3.5zM12 10v4.5M12 17.3v.2',
  file: 'M14 3H6v18h12V7l-4-4zM14 3v4h4M8.5 11.5h7M8.5 15h7M8.5 18.5h4',
  link: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
  nosite: 'M12 21s-7-6.2-7-11.5a7 7 0 0 1 11.9-5M19 9.5c0 5.3-7 11.5-7 11.5M4 4l16 16',
  receipt: 'M6 3h12v18l-3-2-3 2-3-2-3 2V3zM9 8h6M9 12h6',
  shield: 'M12 3 4.5 6v5.5c0 4.6 3.2 8.2 7.5 9.5 4.3-1.3 7.5-4.9 7.5-9.5V6L12 3zM8.8 12l2.3 2.3 4.2-4.6',
  power: 'M12 3v8M6.6 6.6a8 8 0 1 0 10.8 0',
  chev: 'M9.5 6l6 6-6 6',
  up: 'M12 18V6M7 11l5-5 5 5',
  down: 'M12 6v12M7 13l5 5 5-5',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4',
  plus: 'M12 5v14M5 12h14',
  upload: 'M12 15V4M7.5 8.5 12 4l4.5 4.5M4 15v5h16v-5',
  filter: 'M4 5h16l-6 7v6l-4 2v-8L4 5z',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 7.8v.2',
  merge: 'M6 4v6a4 4 0 0 0 4 4h8M14 10l4 4-4 4M6 20v-3',
  grid: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  layers: 'M12 3 3 8l9 5 9-5-9-5zM3 12.5l9 5 9-5M3 17l9 5 9-5',
  cal: 'M4 6h16v14H4zM4 10h16M9 3.5v4M15 3.5v4',
  chart: 'M4 20V10M10 20V4M16 20v-7M22 20H2',
};
function ico(name, size = 20, cls = '') {
  return sv('svg', { viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8,
    'stroke-linecap': 'round', 'stroke-linejoin': 'round', class: 'ic ' + cls, 'aria-hidden': 'true' }, sv('path', { d: IC[name] }));
}

// ---- helpers ----------------------------------------------------------------------------------------
const cnt = (opts, k, v) => ((opts[k] || []).find(o => String(o.value) === String(v)) || {}).count || 0;
const lbl = (opts, k, v, d) => ((opts[k] || []).find(o => String(o.value) === String(v)) || {}).label || d;
const pc = (n, d) => d ? Math.round(1000 * n / d) / 10 : 0;
const pcs = (n, d) => { const p = pc(n, d); return (p % 1 ? p.toFixed(1) : String(p)) + '%'; };
const isF = (k, vals) => { const c = [].concat(OS.f[k] || []).map(String).sort().join('|'); return c && c === [].concat(vals).map(String).sort().join('|'); };
function setF(k, vals, extra) {            // toggle an exact filter; extra = other keys to set together
  const on = isF(k, vals) && (!extra || Object.entries(extra).every(([ek, ev]) => isF(ek, ev)));
  if (on) { delete OS.f[k]; if (extra) Object.keys(extra).forEach(ek => delete OS.f[ek]); }
  else { OS.f[k] = [].concat(vals).map(String); if (extra) Object.entries(extra).forEach(([ek, ev]) => { OS.f[ek] = [].concat(ev).map(String); }); }
  OS.page = 1; saveOF(); route().then(() => document.querySelector('.reg')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
}
const arrowBtn = (title, onclick) => h('button', { class: 'arr', title, 'aria-label': title, onclick }, ico('chev', 18));
function card(cls, kicker, title, right, ...body) {
  return h('section', { class: 'cd ' + cls }, h('div', { class: 'cd-h' }, h('div', {}, kicker ? h('div', { class: 'cd-k' }, kicker) : '', title ? h('h3', { class: 'cd-t' }, title) : ''), right || ''), ...body);
}

// ---- KPI cards ------------------------------------------------------------------------------------------
function kpi(title, iconName, value, sub, extra, onclick) {
  return h('section', { class: 'cd kpi2' + (onclick ? ' click' : ''), onclick, role: onclick ? 'button' : null, tabindex: onclick ? 0 : null },
    h('div', { class: 'cd-h' }, h('div', { class: 'cd-k' }, title), h('span', { class: 'itile' }, ico(iconName, 20))),
    h('div', { class: 'kpi2-b' }, h('div', {}, h('div', { class: 'kpi2-v' }, value), h('div', { class: 'kpi2-s' }, sub)), extra || ''));
}
function delta(n, unit) {
  if (n == null) return h('span', { class: 'dl none' }, 'first file');
  if (n === 0) return h('span', { class: 'dl zero' }, 'no change');
  return h('span', { class: 'dl ' + (n > 0 ? 'pos' : 'neg') }, `${n > 0 ? '+' : ''}${fmtN(n)} ${unit}`, h('i', {}, ico(n > 0 ? 'up' : 'down', 12)));
}
function kpiRow(opts, tot) {
  const all = opts.total_current || 0;
  const prev = tot && tot.previous ? tot.previous.total : null, curT = tot && tot.current ? tot.current.total : null;
  const loc = cnt(opts, 'log', 'located'), way = cnt(opts, 'log', 'dispatched') + cnt(opts, 'log', 'in_transit');
  const st = k => cnt(opts, 'op', k);
  const mini = (k, l, cls) => h('button', { class: 'mini ' + cls + (isF('op', [k]) ? ' on' : ''), onclick: e => { e.stopPropagation(); setF('op', [k]); }, title: `Show ${l.toLowerCase()} assets` },
    h('b', {}, fmtN(st(k))), h('span', {}, l));
  return h('div', { class: 'kpis' },
    kpi('Total assets', 'box', fmtN(all), 'in the register', h('div', { class: 'kpi2-x' }, prev != null && curT != null ? delta(curT - prev, 'vs last file') : delta(null)),
      () => { OS.f = {}; OS.page = 1; saveOF(); route(); }),
    kpi('Deployment', 'pin', fmtN(loc), `located at a site · ${pcs(loc, all)}`,
      h('div', { class: 'kpi2-x' }, h('span', { class: 'dl way' }, `${fmtN(way)} on the way`)), () => setF('log', ['located'])),
    h('section', { class: 'cd kpi2' },
      h('div', { class: 'cd-h' }, h('div', { class: 'cd-k' }, 'Working status'), h('span', { class: 'itile' }, ico('pulse', 20))),
      h('div', { class: 'kpi2-b' }, h('div', {}, h('div', { class: 'kpi2-v' }, fmtN(st('active'))), h('div', { class: 'kpi2-s' }, 'active')),
        h('div', { class: 'minis' }, mini('idle', 'Idle', 'amber'), mini('maintenance', 'Maintenance', 'red'), mini('not_assessed', 'Not assessed', 'grey')))));
}

// ---- pill bars ("by site / department / type") -----------------------------------------------------------
function pillBars(items, key, unit) {
  const mx = Math.max(1, ...items.map(i => i.n));
  const sel = items.find(i => isF(key, [i.v])) || items[0];
  return h('div', { class: 'pb' }, items.map(i => {
    const on = i === sel, hgt = Math.max(6, 100 * i.n / mx);
    return h('button', { class: 'pb-c' + (on ? ' on' : '') + (isF(key, [i.v]) ? ' sel' : ''), onclick: () => setF(key, [i.v]), title: `${i.l}: ${fmtN(i.n)} ${unit}` },
      h('div', { class: 'pb-t' }, h('div', { class: 'pb-f', style: `height:${hgt}%` }, on ? h('span', { class: 'tip' }, `${fmtN(i.n)} ${unit}`) : '')),
      h('div', { class: 'pb-l' }, i.l));
  }));
}
function byCard(opts) {
  const dims = { site: ['site', 'Site'], dept: ['dept', 'Department'], type: ['type', 'Type'] };
  const dim = dims[OS.dim] ? OS.dim : 'site';
  const [key] = dims[dim];
  const items = (opts[key] || []).filter(o => o.count && !['None', 'Unallocated', ''].includes(String(o.value)))
    .sort((a, b) => b.count - a.count).slice(0, 8).map(o => ({ v: o.value, l: o.label, n: o.count }));
  const tabs = h('div', { class: 'tabs2' }, Object.entries(dims).map(([k, [, l]]) => h('button', { class: k === dim ? 'on' : '', onclick: () => { OS.dim = k; localStorage.setItem('aicDim', k); route(); } }, l)));
  return card('c-by', 'Where the assets are', `Assets by ${dims[dim][1].toLowerCase()}`, tabs,
    items.length ? pillBars(items, key, 'assets') : h('div', { class: 'empty2' }, 'Nothing to show yet'),
    h('div', { class: 'cd-f' }, `Top ${items.length} of ${fmtN((opts[key] || []).filter(o => o.count).length)} · click a bar to list those assets`));
}

// ---- segmented gauge (logistics) ------------------------------------------------------------------------
function gaugeCard(opts) {
  const tot = opts.total_current || 0;
  const segs = [
    { k: ['located'], l: 'Located', n: cnt(opts, 'log', 'located'), c: 'var(--blue)' },
    { k: ['dispatched', 'in_transit'], l: 'On the way', n: cnt(opts, 'log', 'dispatched') + cnt(opts, 'log', 'in_transit'), c: 'var(--lime)' },
    { k: ['none'], l: 'Not dispatched', n: cnt(opts, 'log', 'none'), c: 'var(--ink)' }];
  const cx = 120, cy = 118, r = 86, sw = 42, gap = 0.035;
  const P = a => [cx + r * Math.cos(a), cy - r * Math.sin(a)];
  let a = Math.PI;
  const paths = segs.map(s => {
    const span = tot ? Math.PI * s.n / tot : 0;
    if (span <= 0) return null;
    const a0 = a - (a < Math.PI ? gap / 2 : 0), a1 = Math.max(a - span + gap / 2, 0);
    a -= span;
    const [x0, y0] = P(a0), [x1, y1] = P(a1);
    return sv('path', { d: `M${x0} ${y0} A${r} ${r} 0 0 1 ${x1} ${y1}`, stroke: s.c, 'stroke-width': sw, fill: 'none', class: 'gs' + (isF('log', s.k) ? ' on' : ''),
      onclick: () => setF('log', s.k) }, sv('title', {}, `${s.l}: ${s.n}`));
  });
  const svg = sv('svg', { viewBox: '0 0 240 130', class: 'gauge' },
    sv('path', { d: `M${cx - r} ${cy} A${r} ${r} 0 0 1 ${cx + r} ${cy}`, stroke: 'var(--track)', 'stroke-width': sw, fill: 'none' }), ...paths,
    sv('text', { x: cx, y: cy - 8, 'text-anchor': 'middle', class: 'g-v' }, fmtN(tot)),
    sv('text', { x: cx, y: cy + 12, 'text-anchor': 'middle', class: 'g-l' }, 'assets'));
  return card('c-gauge', 'Logistics tracker', 'Delivery status', arrowBtn('Open logistics analytics', () => { location.hash = 'viz'; }),
    svg, h('div', { class: 'lg3' }, segs.map(s => h('button', { class: 'lg-i' + (isF('log', s.k) ? ' on' : ''), onclick: () => setF('log', s.k) },
      h('span', { class: 'lg-h' }, h('i', { style: `background:${s.c}` }), s.l), h('b', {}, pcs(s.n, tot)), h('small', {}, fmtN(s.n))))));
}

// ---- stripes (procurement pipeline) + heat map (status by department) ---------------------------------------
function pipelineCard(opts) {
  const stages = [['0', 'PO initiated'], ['1', 'PO done'], ['2', 'PI received'], ['3', 'DO received'], ['-1', 'Pre-existing']].map(([v, d]) => ({ v, l: lbl(opts, 'proc', v, d), n: cnt(opts, 'proc', v) }));
  const groups = [
    { k: ['0', '1', '2'], l: 'In procurement', n: stages.slice(0, 3).reduce((a, s) => a + s.n, 0), c: 'var(--blue)' },
    { k: ['3'], l: 'DO received', n: stages[3].n, c: 'var(--lime)' },
    { k: ['-1'], l: 'Pre-existing', n: stages[4].n, c: 'var(--ink)' }];
  const tot = groups.reduce((a, g) => a + g.n, 0), N = 36;
  let left = N;
  const stripes = groups.map((g, i) => { const k = i === groups.length - 1 ? left : Math.round(N * g.n / (tot || 1)); left -= k; return { ...g, k: Math.max(0, k), keys: g.k }; });
  const strip = h('div', { class: 'stp' }, stripes.filter(g => g.k).map(g => h('button', { class: 'stp-g' + (isF('proc', g.keys) ? ' on' : ''), style: `flex:${g.k}`, onclick: () => setF('proc', g.keys), title: `${g.l}: ${g.n}` },
    h('div', { class: 'stp-n' }, h('b', {}, fmtN(g.n)), ' assets'), h('div', { class: 'stp-b' }, Array.from({ length: g.k }, () => h('i', { style: `background:${g.c}` }))))));
  const steps = h('div', { class: 'steps' }, stages.slice(0, 4).map((s, i) => h('button', { class: 'step' + (isF('proc', [s.v]) ? ' on' : ''), onclick: () => setF('proc', [s.v]) },
    h('span', { class: 'step-n' }, i + 1), h('span', { class: 'step-l' }, s.l), h('b', {}, fmtN(s.n)))));
  const inner = h('div', { class: 'cd in' }, h('div', { class: 'cd-h' }, h('div', {}, h('div', { class: 'cd-k' }, 'From order to delivery'), h('h3', { class: 'cd-t' }, 'Procurement pipeline'))),
    strip, h('div', { class: 'lg-row' }, groups.map(g => h('button', { class: 'lg-i inl' + (isF('proc', g.k) ? ' on' : ''), onclick: () => setF('proc', g.k) }, h('i', { style: `background:${g.c}` }), g.l))), steps,
    h('div', { class: 'cd-note' }, ico('info', 15), 'Planned assets move from PO initiated to DO received. Pre-existing assets come from the master file and were bought before tracking began.'));
  return h('section', { class: 'cd c-pipe' }, inner, heat(opts));
}
function heat(opts) {
  const m = opts.dept_status;
  if (!m || !m.departments.length) return h('div', { class: 'hm empty2' }, 'No departments recorded');
  const names = { active: 'Active', idle: 'Idle', maintenance: 'Maint.', inactive: 'Inactive', not_assessed: 'N/A' };
  const mx = Math.max(1, ...m.cells.flat());
  const lv = n => n === 0 ? 0 : Math.min(4, 1 + Math.floor(4 * (n - 1) / mx));
  let hot = null;
  m.cells.forEach((row, i) => { const n = row[m.statuses.indexOf('maintenance')]; if (n && (!hot || n > hot.n)) hot = { i, n }; });
  const scale = [0, 1, 2, 3, 4].map(l => h('div', { class: 'hm-sc' }, h('i', { class: 'l' + l }), l === 0 ? '0' : l === 4 ? `${Math.ceil(3 * mx / 4) + 1}+` : `${Math.floor((l - 1) * mx / 4) + 1}+`));
  return h('div', { class: 'hm' },
    h('div', { class: 'hm-h' }, h('div', { class: 'cd-k' }, 'Status by department'), h('div', { class: 'hm-scale' }, scale)),
    h('div', { class: 'hm-g', style: `grid-template-columns:minmax(64px,auto) repeat(${m.statuses.length},1fr)` },
      m.departments.map((d, i) => [h('div', { class: 'hm-r', title: d }, d === 'None' ? 'No dept.' : d),
        ...m.statuses.map((s, j) => { const n = m.cells[i][j], hl = hot && hot.i === i && s === 'maintenance';
          return h('button', { class: `hm-c l${lv(n)}` + (hl ? ' hot' : '') + (isF('dept', [d]) && isF('op', [s]) ? ' on' : ''), title: `${d} · ${names[s]}: ${n}`,
            onclick: () => setF('dept', [d], { op: [s] }) }, n || ''); })]),
      h('div', {}), m.statuses.map(s => h('button', { class: 'hm-x' + (isF('op', [s]) ? ' on' : ''), onclick: () => setF('op', [s]) }, names[s]))),
    hot ? h('div', { class: 'cd-f' }, h('i', { class: 'sw lime' }), `Most under maintenance: ${m.departments[hot.i]} (${hot.n})`) : '');
}

// ---- side column: data sources + needs attention ------------------------------------------------------------
function sourcesCard(src, onOpen) {
  const S_ = src.sources, loaded = SRC_ORDER.filter(r => S_[r].current.length).length;
  const rc = src.reconciliation || {}, sum = {};
  ['po_do', 'do_asset', 'asset_po'].forEach(k => Object.entries(rc[k] || {}).forEach(([c, n]) => { sum[c] = (sum[c] || 0) + n; }));
  const grp = [['Verified', ['verified', 'verified_exact', 'verified_alias', 'user_approved'], 'var(--blue)'],
    ['To review', ['high_confidence', 'probable', 'probable_review', 'ambiguous'], 'var(--lime)'],
    ['Contradictory', ['contradictory', 'conflicting'], 'var(--ink)'],
    ['Unmatched', ['unmatched', 'no_reference'], 'var(--track2)']].map(([l, ks, c]) => ({ l, c, n: ks.reduce((a, k) => a + (sum[k] || 0), 0) }));
  const T = grp.reduce((a, g) => a + g.n, 0);
  return card('c-src', 'Excel files · stored on this computer', 'Data sources', arrowBtn('Upload or manage files', onOpen),
    h('div', { class: 'src-big' }, h('span', { class: 'itile soft' }, ico('file', 22)), h('b', {}, `${loaded}`, h('small', {}, '/3')),
      h('span', { class: 'src-s' }, 'files loaded', h('br'), src.last_analysis ? `analysed ${fmtT(src.last_analysis)}` : 'not analysed yet')),
    h('div', { class: 'src-files' }, SRC_ORDER.map(r => h('span', { class: 'sf' + (S_[r].current.length ? ' on' : '') }, S_[r].short))),
    T ? [h('div', { class: 'cd-k gap' }, 'How records were matched across the files'),
      h('div', { class: 'ratio' }, grp.filter(g => g.n).map(g => h('div', { style: `flex:${g.n}`, title: `${g.l}: ${pcs(g.n, T)} (${fmtN(g.n)})` }, h('span', {}, g.n / T >= 0.12 ? pcs(g.n, T) : ''), h('i', { style: `background:${g.c}` })))),
      h('div', { class: 'lg-2' }, grp.map(g => h('span', { class: 'lg-i inl static' }, h('i', { style: `background:${g.c}` }), g.l, h('b', {}, pcs(g.n, T)))))] : '',
    h('div', { class: 'cd-note' }, ico('info', 15), 'Only verified matches are applied automatically; the rest wait for your review.'),
    h('button', { class: 'btn2 full', onclick: onOpen }, ico('upload', 16), loaded ? 'Upload newer files' : 'Upload your Excel files'));
}
function attentionCard(opts) {
  const dq = opts.dq_counts || {};
  const rows = [
    ['po_state', ['pending'], 'PO pending', 'Procurement', 'clip', cnt(opts, 'po_state', 'pending'), 'blue'],
    ['po_state', ['not_assigned'], 'PO not assigned', 'Procurement', 'clip', cnt(opts, 'po_state', 'not_assigned'), 'blue'],
    ['grn_state', ['pending'], 'GRN pending', 'Goods receipt', 'receipt', cnt(opts, 'grn_state', 'pending'), 'green'],
    ['dq', ['no_site'], 'No site assigned', 'Allocation', 'nosite', dq.no_site || 0, 'purple'],
    ['dq', ['link'], 'Possible duplicates', 'Matching', 'merge', dq.link || 0, 'blue'],
    ['dq', ['conflict'], 'File conflicts', 'Data quality', 'alert', dq.conflict || 0, 'red'],
    ['op', ['maintenance'], 'Under maintenance', 'Working status', 'pulse', cnt(opts, 'op', 'maintenance'), 'green'],
  ].sort((a, b) => b[5] - a[5]);
  const open = rows.filter(r => r[5]).length;
  return card('c-att', 'Things to follow up', `Needs attention`, h('span', { class: 'badge2' }, open),
    h('div', { class: 'att-l' }, rows.map(([k, v, t, cat, icn, n, tone], i) => h('button', { class: 'att-r' + (n ? '' : ' zero') + (isF(k, v) ? ' on' : ''), onclick: () => setF(k, v) },
      h('span', { class: 'av av' + (i % 3) }, ico(icn, 18)), h('span', { class: 'att-t' }, h('b', {}, t), h('small', { class: 'tone-' + tone }, cat)),
      h('span', { class: 'att-n' }, h('b', {}, fmtN(n)), h('small', {}, n ? 'assets' : 'clear')), ico('chev', 16, 'att-c')))));
}

// ---- header navigation ---------------------------------------------------------------------------------------
function renderTopNav(cur) {
  const el = document.getElementById('topnav');
  if (!el) return;
  const tabs = [['ops', 'Assets', 'grid'], ['total', 'Total assets', 'layers'], ['monthwise', 'Month-wise', 'cal'], ['viz', 'Visualize', 'chart']];
  const isViz = !['ops', 'total', 'monthwise'].includes(cur);
  el.replaceChildren(...tabs.map(([k, l, i]) => h('a', { href: '#' + k, class: 'tn' + (k === cur || (k === 'viz' && isViz) ? ' on' : '') }, ico(i, 16), l)));
}
