/* rcm model viewer. Reads the model from <script id="model" type="application/json">:
   {title, spec, graph: (python3 -m rcm graph), traces: [{name, steps: (python3 -m rcm.viz.graph detail)}]}
   and draws it in seven views that share one selection (the focus lens). No libraries. */
{
const M = JSON.parse(document.getElementById('model').textContent);
const G = M.graph, C = G.components, ROOT = G.root;
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const $ = s => document.querySelector(s);
const NS = 'http://www.w3.org/2000/svg';
// An extension (the compare page, rcm/viz/compare.js) may set window.RCM_EXT before this script:
// {init(api), views: [[key, label]], draw: {key: () => html}, lens: [[key, label]], lit(sel) -> Set|null,
//  after(viewEl), overlay(svg), inspect(key) -> html, keys: [state keys kept in the address]}
const X = window.RCM_EXT || null;

// ------------------------------------------------------------------ the model as linked keys
// s:Comp:State  t:Comp:id  e:Comp:Event  p:Port  f:Comp:field  fn:Comp:function  c:Comp  v:Comp (its view)
const T = {}, ENDS = {}, BY = new Map(), DESC = {};
const kindOf = k => k.split(':')[0];
const link = (tk, k) => { ENDS[tk].add(k); if (!BY.has(k)) BY.set(k, new Set()); BY.get(k).add(tk); };
const compOfState = (cn, s) => { const x = C[cn]._st[s]; return x && (x.component || (x.replicate && x.replicate.component)); };
for (const [cn, c] of Object.entries(C)) {
  c._st = Object.fromEntries(c.states.map(s => [s.name, s]));
  c._ev = Object.fromEntries(c.events.map(e => [e.name, e]));
  c._fn = Object.fromEntries(c.functions.map(f => [f.name, f]));
  for (const s of c.states) {           // descendants, for selecting a compound state
    const out = [], walk = n => { out.push(n); c._st[n].children.forEach(walk); }; walk(s.name);
    DESC[`s:${cn}:${s.name}`] = out;
  }
}
for (const [cn, c] of Object.entries(C)) {
  for (const t of c.transitions) {
    const tk = `t:${cn}:${t.id}`; T[tk] = { ...t, comp: cn }; ENDS[tk] = new Set();
    link(tk, `s:${cn}:${t.source}`); if (t.target) link(tk, `s:${cn}:${t.target}`);
    if (t.event && t.trigger !== 'timer') link(tk, `e:${cn}:${t.event}`);
    t.ports.forEach(p => link(tk, `p:${p}`));
    t.reads.forEach(f => link(tk, `f:${cn}:${f}`)); t.writes.forEach(f => link(tk, `f:${cn}:${f}`));
    t.functions.forEach(f => link(tk, `fn:${cn}:${f}`));
    t.guard_states.filter(s => !s.includes('/')).forEach(s => link(tk, `s:${cn}:${s}`));
    if (t.trigger === 'view') link(tk, `v:${cn}`);
    if (t.trigger === 'child') { const o = c._ev[t.event]; if (o) link(tk, `c:${o.component}`); }
    t.tells.forEach(s => { const k = compOfState(cn, s); if (k) link(tk, `c:${k}`); });
  }
}
const evKind = (cn, name) => (C[cn]._ev[name] || {}).kind || 'internal';

function litSet(sel) {
  if (!sel) return null;
  if (X && X.lit) { const r = X.lit(sel); if (r) return r; }
  const L = new Set();
  if (sel.startsWith('kind:')) {
    const k = sel.slice(5);
    for (const key of KEYS) if (kindOf(key) === k) L.add(key);
    if (!['s', 'c', 't'].includes(k)) for (const key of [...L]) for (const tk of BY.get(key) || []) L.add(tk);
    if (k === 't') Object.keys(T).forEach(tk => L.add(tk));
    return L;
  }
  L.add(sel);
  let ts = [];
  if (sel.startsWith('t:')) ts = [sel];
  else if (sel.startsWith('s:')) { const [, cn] = sel.split(':'); for (const s of DESC[sel] || []) ts.push(...(BY.get(`s:${cn}:${s}`) || [])); }
  else if (sel.startsWith('c:')) {
    const cn = sel.slice(2); ts = [...(BY.get(sel) || [])];
    C[cn].states.forEach(x => L.add(`s:${cn}:${x.name}`)); C[cn].data.forEach(f => L.add(`f:${cn}:${f.name}`)); C[cn].transitions.forEach(t => L.add(`t:${cn}:${t.id}`));
    for (const [pn, p] of Object.entries(C)) for (const w of p.wires) if (w.component === cn) { L.add(`s:${pn}:${w.state}`); w.reads.forEach(f => L.add(`f:${pn}:${f}`)); }
  }
  else ts = [...(BY.get(sel) || [])];
  for (const tk of ts) { L.add(tk); ENDS[tk].forEach(k => L.add(k)); }
  return L;
}

// ------------------------------------------------------------------ state (in the address)
const S = { zoom: 'fit', view: 'chart', sel: null, comp: ROOT, region: null, trace: -1, step: 0, rows: 'targetless', seqFrom: 0, seqHide: true };
try {
  const h = new URLSearchParams(location.hash.slice(1));
  for (const k of ['view', 'sel', 'comp', 'region', 'rows', 'zoom', ...(X && X.keys || [])]) if (h.get(k)) S[k] = h.get(k);
  for (const k of ['trace', 'step', 'seqFrom']) if (h.get(k) != null) S[k] = +h.get(k);
} catch (e) { /* a bad address starts fresh */ }
if (!C[S.comp]) S.comp = ROOT;
if (S.trace >= (M.traces || []).length) S.trace = -1;
const save = () => {
  const h = new URLSearchParams();
  for (const k of ['view', 'sel', 'comp', 'region', 'rows', ...(X && X.keys || [])]) if (S[k]) h.set(k, S[k]);
  if (S.zoom !== 'fit') h.set('zoom', S.zoom);
  if (S.trace >= 0) { h.set('trace', S.trace); h.set('step', S.step); }
  if (S.view === 'sequence') h.set('seqFrom', S.seqFrom);
  history.replaceState(null, '', '#' + h.toString());
};
let KEYS = new Set();

// ------------------------------------------------------------------ text helpers
const short = t => {
  if (t.trigger === 'entry') return '↓ entry';
  if (t.trigger === 'exit') return '↑ exit';
  if (t.trigger === 'always') return '◇';
  return t.label;
};
const actText = t => t.actions.map(a => a.kind === 'emit' ? `<span class="cmd">▸ ${esc(a.cmd)}</span>` : a.kind === 'call' ? `<span class="wr">${esc(a.fn)}</span>` : `<span class="ev-internal">${esc(a.text)}</span>`).join(', ');
const evSpan = t => `<span class="ev-${t.trigger}">${esc(short(t))}</span>`;
const rowHtml = (cn, t) => {
  const g = t.target ? '→' : t.trigger === 'entry' ? '↓' : t.trigger === 'exit' ? '↑' : t.trigger === 'always' ? '◇' : '↺';
  const ev = ['entry', 'exit', 'always'].includes(t.trigger) ? '' : evSpan(t) + ' ';
  return `<div class="row" data-k="t:${esc(cn)}:${esc(t.id)}" title="${esc(tTitle(t))}"><span class="g">${g}</span>${ev}${t.guard ? `[${esc(t.guard)}] ` : ''}${t.actions.length ? '/ ' + actText(t) : ''}${t.target ? ` → ${esc(t.target)}` : ''}</div>`;
};
const tTitle = t => `${t.source} ${t.label}${t.guard ? ' [' + t.guard + ']' : ''}${t.actions.length ? ' / ' + t.actions.map(a => a.text).join(', ') : ''}${t.target ? ' → ' + t.target : ''}`;
const nameOf = k => {
  const p = k.split(':');
  if (p[0] === 't') { const t = T[k]; return t ? `${t.source} ${short(t)}${t.target ? ' → ' + t.target : ''}` : k; }
  if (p[0] === 'p') return p[1];
  if (p[0] === 'c' || p[0] === 'v') return p[0] === 'v' ? `${p[1]} view` : p[1];
  return p.slice(2).join(':');
};
const chip = k => `<button type="button" class="chip c-${kindOf(k)}" data-sel="${esc(k)}">${esc(nameOf(k))}</button>`;

// ------------------------------------------------------------------ view 1: the chart (A1–A6) and trace player (B6)
function chartHtml() {
  const rootC = C[ROOT];
  const ports = new Map();
  for (const c of Object.values(C)) for (const p of c.ports) {
    const x = ports.get(p.name) || { out: 0, inn: 0 }; x.out += p.commands.length; x.inn += p.events.length; ports.set(p.name, x);
  }
  const hasView = Object.values(C).some(c => c.events.some(e => e.kind === 'view'));
  return `${traceBar()}<div class="opts"><label>Transitions inside boxes
    <select id="rowsSel"><option value="none">none</option><option value="targetless">without a target</option><option value="all">all</option></select></label>
    <label>Size <select id="zoomSel">${['fit', '100', '80', '60', '45'].map(z => `<option value="${z}"${S.zoom === z ? ' selected' : ''}>${z === 'fit' ? 'fit the width' : z + '%'}</option>`).join('')}</select></label>
    <span>Click any box, row, pin or field. Arrows and threads show what it touches.</span></div>
  <div class="chart" id="chart" style="zoom:${S.zoom === 'fit' ? 1 : +S.zoom / 100}">
    <div>${hasView ? `<div class="vpin" data-k="v:${esc(ROOT)}">View <i></i></div>` : ''}</div>
    <div>${compBox(ROOT, false)}</div>
    <div class="pins">${[...ports].map(([n, x]) => `<div class="pin" data-k="p:${esc(n)}"><i></i><span>${esc(n)}<small>${x.out} out · ${x.inn} in</small></span></div>`).join('')}</div>
    <svg class="ov" id="ov" aria-hidden="true"></svg>
  </div>`;
}
function compBox(cn, nested, rep) {
  const c = C[cn], root = c._st[c.root];
  const kids = root.children.map(n => stBox(cn, n)).join('');
  const parentWire = nested ? Object.entries(C).flatMap(([pn, p]) => p.wires.filter(w => w.component === cn).map(w => ({ pn, ...w })))[0] : null;
  const wire = parentWire ? `<div class="wire">${parentWire.props_fn ? `<b class="wr">props</b> ${esc(parentWire.props_fn)}${parentWire.reads.length ? ' (' + parentWire.reads.map(esc).join(', ') + ')' : ''}` : ''}${parentWire.replicate ? ` <b class="wr">one per</b> ${esc(parentWire.over)}` : ''}${parentWire.tells.length ? ` · <b class="ev-internal">told</b> ${parentWire.tells.map(esc).join(', ')}` : ''}${parentWire.outputs.length ? ` · <b class="ev-child">outputs</b> ${parentWire.outputs.map(o => esc(o.split('.').pop())).join(', ')}` : ''}</div>` : '';
  const ownRows = rowsFor(cn, c.root);
  return `<div class="comp${nested ? ' nested' : ''}${rep ? ' rep' : ''}" data-k="c:${esc(cn)}">
    <div class="hd">${esc(cn)}<small>component · ${esc(c.file)}</small>${root.timers.length ? `<span class="tmr">⏱</span>` : ''}</div>${wire}
    ${ownRows ? `<div class="st ${root.kind}" data-k="s:${esc(cn)}:${esc(c.root)}" style="border:0;margin:0;padding:0;background:none">${ownRows}</div>` : ''}
    <div class="${c.parallel ? 'regions' : 'flow ' + dir(cn, root)}">${kids}</div>
    ${c.data.length ? `<div class="strip"><b>Data</b>${c.data.map(f => `<span class="fld" data-k="f:${esc(cn)}:${esc(f.name)}">${esc(f.name)}</span>`).join('')}</div>` : ''}
  </div>`;
}
// exclusive children side by side when they are few and simple, else stacked, so arrows have room
const dir = (cn, s) => s.kind === 'and' ? '' : (s.children.length <= 4 && s.children.every(k => C[cn]._st[k].kind === 'atomic' && !C[cn]._st[k].component && !C[cn]._st[k].replicate)) ? 'h' : 'v';
function rowsFor(cn, sn) {
  if (S.rows === 'none') return '';
  const ts = C[cn].transitions.filter(t => t.source === sn && (S.rows === 'all' || !t.target));
  return ts.length ? `<div class="rows">${ts.map(t => rowHtml(cn, t)).join('')}</div>` : '';
}
function stBox(cn, sn) {
  const c = C[cn], s = c._st[sn], par = c._st[s.parent];
  const ini = par && par.kind === 'xor' && par.initial === sn ? '<span class="ini" title="initial"></span>' : '';
  const lbl = `<div class="lbl">${ini}${esc(sn)}${s.history ? `<span class="hist" title="history: ${esc(s.history)}">${s.history === 'deep' ? 'H*' : 'H'}</span>` : ''}${s.timers.length ? `<span class="tmr" title="timers">⏱ ${s.timers.map(ms => ms >= 1000 ? ms / 1000 + ' s' : ms + ' ms').join(', ')}</span>` : ''}</div>`;
  let inner = '';
  if (s.component) inner = compBox(s.component, true);
  else if (s.replicate) inner = compBox(s.replicate.component, true, true);
  const kids = s.children.length ? `<div class="kids ${dir(cn, s)}">${s.children.map(k => stBox(cn, k)).join('')}</div>` : '';
  return `<div class="st ${s.kind}${inner ? ' holds' : ''}" data-k="s:${esc(cn)}:${esc(sn)}">${lbl}${rowsFor(cn, sn)}${inner}${kids}</div>`;
}

function traceBar() {
  const tr = M.traces || [];
  if (!tr.length) return '';
  const cur = tr[S.trace];
  const st = cur ? cur.steps[Math.min(S.step, cur.steps.length - 1)] : null;
  return `<div class="tplayer"><label>Trace <select id="trSel"><option value="-1">none (structure only)</option>${tr.map((t, i) => `<option value="${i}">${esc(t.name)}</option>`).join('')}</select></label>
   ${cur ? `<button class="btn" id="trPrev" type="button" aria-label="Previous step">◀</button><input type="range" id="trRange" min="0" max="${cur.steps.length - 1}" value="${S.step}" aria-label="Step"><button class="btn" id="trNext" type="button" aria-label="Next step">▶</button>
   <div class="now">Step <b>${st.step}</b> of ${cur.steps.length - 1} · t = ${st.t} ms · <b class="ev-${srcKind(st.source)}">${esc(st.event)}</b> from ${esc(st.source)}${st.fired.length ? ' · fired ' + st.fired.map(esc).join(', ') : ' · nothing fired'}${st.commands.length ? ' · <span class="cmd">' + st.commands.map(c => '▸ ' + esc(c.port + '.' + c.cmd)).join(', ') + '</span>' : ''}${Object.keys(st.changed || {}).length ? ' · <span class="wr">changed ' + Object.entries(st.changed).map(([p, o]) => Object.keys(o).map(f => esc((p ? p + '/' : '') + f)).join(', ')).join(', ') + '</span>' : ''}</div>` : '<span class="hint">Pick a golden trace to play it on the chart.</span>'}</div>`;
}
const srcKind = s => s === 'view' ? 'view' : s.startsWith('port') ? 'port' : s === 'timer' ? 'timer' : 'internal';

// instance path ("Workout", "Timers[3]") -> component name
function compAt(path) {
  let cn = ROOT;
  if (!path) return cn;
  for (const seg of path.split('/')) { const k = compOfState(cn, seg.replace(/\[.*\]$/, '')); if (!k) return null; cn = k; }
  return cn;
}
function traceMarks() {
  const tr = (M.traces || [])[S.trace];
  if (!tr) return null;
  const st = tr.steps[Math.min(S.step, tr.steps.length - 1)];
  const on = new Set(), fired = new Set(), ports = new Set(), chg = new Set();
  for (const [p, xs] of Object.entries(st.config || {})) {        // active leaves and every state around them
    const cn = compAt(p); if (!cn) continue;
    for (let x of xs) while (x) { on.add(`s:${cn}:${x}`); x = C[cn]._st[x] && C[cn]._st[x].parent; }
  }
  for (const m of st.msgs || []) {
    if (m.k === 'fire' && m.t) fired.add(`t:${m.comp}:${m.t}`);
    if (m.k === 'emit') ports.add(`p:${m.port}`);
  }
  for (const [p, o] of Object.entries(st.changed || {})) { const cn = compAt(p); if (cn) Object.keys(o).forEach(f => chg.add(`f:${cn}:${f}`)); }
  if (st.source.startsWith('port:')) ports.add(`p:${st.source.slice(5)}`);
  return { on, fired, ports, chg };
}

// geometry: where a line leaves a box toward a point
function edge(r, toward, contained) {
  const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
  if (contained) return { x: r.x + r.w, y: Math.min(r.y + r.h - 4, Math.max(r.y + 8, toward.y)), nx: 1, ny: 0 };
  const dx = toward.x - cx, dy = toward.y - cy;
  if (Math.abs(dx) * r.h > Math.abs(dy) * r.w) {
    const s = Math.sign(dx) || 1; return { x: cx + s * r.w / 2, y: cy + dy * (r.w / 2) / Math.abs(dx || 1), nx: s, ny: 0 };
  }
  const s = Math.sign(dy) || 1; return { x: cx + dx * (r.h / 2) / Math.abs(dy || 1), y: cy + s * r.h / 2, nx: 0, ny: s };
}
const inside = (a, b) => a.x >= b.x - 1 && a.y >= b.y - 1 && a.x + a.w <= b.x + b.w + 1 && a.y + a.h <= b.y + b.h + 1;
function curve(a, b, ra, rb, off = 0) {
  let p, q;
  if (ra === rb) {                                   // self loop on the right
    p = { x: ra.x + ra.w, y: ra.y + 6, nx: 1, ny: 0 }; q = { x: ra.x + ra.w, y: ra.y + Math.min(ra.h - 4, 20), nx: 1, ny: 0 };
    return { d: `M${p.x},${p.y} C${p.x + 26},${p.y - 6} ${q.x + 26},${q.y + 6} ${q.x + 2},${q.y}`, mx: p.x + 22, my: (p.y + q.y) / 2 };
  }
  const ca = { x: rb.x + rb.w / 2, y: rb.y + rb.h / 2 }, cb = { x: ra.x + ra.w / 2, y: ra.y + ra.h / 2 };
  const nest = inside(ra, rb) || inside(rb, ra);
  p = edge(ra, ca, nest); q = edge(rb, nest ? { x: p.x, y: p.y } : cb, nest);
  if (nest) { q = { x: Math.max(ra.x + ra.w, rb.x + rb.w), y: inside(ra, rb) ? rb.y + 10 : rb.y + rb.h / 2, nx: 1, ny: 0 }; if (inside(rb, ra)) q = { x: rb.x + rb.w, y: rb.y + rb.h / 2, nx: 1, ny: 0 }; }
  if (off) { for (const z of [p, q]) { if (z.nx) z.y += off; else z.x += off; } }
  const dist = Math.hypot(q.x - p.x, q.y - p.y), k = Math.min(70, Math.max(24, dist / 2.5));
  const c1 = { x: p.x + p.nx * k, y: p.y + p.ny * k }, c2 = { x: q.x + q.nx * k, y: q.y + q.ny * k };
  if (nest) { c1.x += 20; c2.x += 30; }
  const mx = .125 * p.x + .375 * c1.x + .375 * c2.x + .125 * q.x, my = .125 * p.y + .375 * c1.y + .375 * c2.y + .125 * q.y;
  return { d: `M${p.x},${p.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${q.x},${q.y}`, mx, my };
}
function drawOverlay() {
  const host = $('#chart'), svg = $('#ov');
  if (!host || !svg) return;
  const base = host.getBoundingClientRect(), z = base.width / (host.offsetWidth || base.width) || 1;
  const box = k => { const el = EL.get(k); if (!el) return null; const r = el.getBoundingClientRect(); return { x: (r.left - base.left) / z, y: (r.top - base.top) / z, w: r.width / z, h: r.height / z }; };
  const lit = CUR.lit, marks = CUR.marks;
  let out = `<defs>${[['r', '#ff8fa3'], ['p', '#ffc2cd'], ['t', '#6fd3c4'], ['b', '#9ec5ff'], ['d', '#8f7aa8']].map(([n, c]) => `<marker id="m${n}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="${c}"/></marker>`).join('')}</defs>`;
  const labels = [];
  const ts = new Set();
  if (lit) for (const k of lit) if (k.startsWith('t:')) ts.add(k);
  if (marks) marks.fired.forEach(k => ts.add(k));
  const many = ts.size > 60, pairs = {};
  const sel = S.sel;
  for (const tk of ts) {
    const t = T[tk]; if (!t) continue;
    const cn = t.comp, src = box(`s:${cn}:${t.source}`);
    if (!src) continue;
    const isFired = marks && marks.fired.has(tk);
    if (t.target) {
      const dst = box(`s:${cn}:${t.target}`); if (!dst) continue;
      const incoming = sel && sel.startsWith('s:') && !sel.startsWith('kind') && (DESC[sel] || []).includes(t.target) && !(DESC[sel] || []).includes(t.source);
      const pk = t.source + '>' + t.target, rk = t.target + '>' + t.source, n = (pairs[pk] = (pairs[pk] || 0) + 1);
      const cv = curve(src, dst, src, t.source === t.target ? src : dst, (pairs[rk] ? 9 : 0) + (n - 1) * 7);
      out += `<path class="a${isFired ? ' fired' : incoming ? ' in' : ''}${many && !isFired ? ' kind' : ''}" data-t="${esc(tk)}" d="${cv.d}" marker-end="url(#m${incoming ? 'p' : 'r'})"/>`;
      if (!many || isFired) labels.push([cv.mx, cv.my, short(t) + (t.guard ? ` [${t.guard}]` : ''), t.trigger, tk]);
    }
    if (!many || isFired) {
      // threads: ports, the view, nested components
      for (const p of t.ports) if ((lit && lit.has(`p:${p}`)) || (marks && marks.ports.has(`p:${p}`) && isFired)) {
        const pb = box(`p:${p}`); if (!pb) continue;
        const pr = { x: pb.x, y: pb.y + 6, w: 12, h: 12 }, cv = curve(src, pr, src, pr);
        const em = t.actions.some(a => a.kind === 'emit' && a.port === p);
        out += `<path class="th" d="${cv.d}" ${em ? 'marker-end="url(#mt)"' : 'marker-start="url(#mt)"'}/>`;
      }
      if (t.trigger === 'view' && lit && lit.has(`v:${ROOT}`) && sel !== `kind:s`) {
        const vb = box(`v:${ROOT}`);
        if (vb) { const vr = { x: vb.x + vb.w - 12, y: vb.y + 6, w: 12, h: 12 }, cv = curve(vr, src, vr, src); out += `<path class="tv" d="${cv.d}" marker-end="url(#mb)"/>`; }
      }
      for (const s of t.tells) { const k = compOfState(cn, s); const cb = k && box(`c:${k}`); if (cb) { const cv = curve(src, cb, src, cb); out += `<path class="tc" d="${cv.d}" marker-end="url(#md)"/>`; } }
      if (t.trigger === 'child') { const o = C[cn]._ev[t.event]; const cb = o && box(`c:${o.component}`); if (cb) { const cv = curve(cb, src, cb, src); out += `<path class="tc" d="${cv.d}" marker-end="url(#md)"/>`; } }
    }
  }
  for (const [x, y, s, trig, tk] of labels) out += `<text x="${x}" y="${y}" text-anchor="middle" data-t="${esc(tk)}" class="ev-${trig}" style="fill:${trig === 'view' ? '#9ec5ff' : trig === 'port' ? '#6fd3c4' : trig === 'timer' ? '#f5c84c' : '#f6f1f7'}">${esc(s.length > 46 ? s.slice(0, 45) + '…' : s)}</text>`;
  svg.innerHTML = out;
  if (X && X.overlay) X.overlay(svg);
}

// ------------------------------------------------------------------ view 2: sequence diagram (B4)
function seqHtml() {
  const tr = M.traces || [];
  if (!tr.length) return '<p class="empty">No golden traces for this spec. Pass scripts to <code>python3 -m rcm viz</code>.</p>';
  if (S.trace < 0) S.trace = 0;
  const cur = tr[S.trace];
  const norm = a => a.replace(/\[[^\]]*\]/g, '[*]');
  const lanes = [], laneIx = new Map();
  const addLane = (key, label, kind) => { if (!laneIx.has(key)) { laneIx.set(key, lanes.length); lanes.push({ key, label, kind }); } };
  const hasView = cur.steps.some(s => s.source === 'view');
  if (hasView) addLane('view', 'View', 'v');
  const comps = new Set(), ports = new Set();
  const regionOf = m => (T[`t:${m.comp}:${m.t}`] || {}).region;
  for (const s of cur.steps) for (const m of s.msgs || []) {
    if (m.k === 'fire') comps.add(`${norm(m.at)}|${m.comp}|${regionOf(m) || C[m.comp].root}`);
    if (m.k === 'emit') ports.add(m.port);
    if (m.k === 'recv' && m.source.startsWith('port:')) ports.add(m.source.slice(5));
  }
  // order lanes: component tree order, regions in graph order
  const order = [...comps].map(x => x.split('|')).sort((a, b) => (a[0].split('/').length - b[0].split('/').length) || a[0].localeCompare(b[0]) ||
    C[a[1]].states.findIndex(s => s.name === a[2]) - C[b[1]].states.findIndex(s => s.name === b[2]));
  for (const [at, cn, rg] of order) addLane(`${at}|${rg}`, at ? (C[cn].parallel ? `${at}/${rg}` : at) : (C[cn].parallel ? rg : cn), 'c');
  for (const p of ports) addLane('p:' + p, p, 'p');
  const W = 150, X = i => 70 + i * W + W / 2;
  const firstLane = at => { const n = norm(at); const i = lanes.findIndex(l => l.key.startsWith(n + '|')); return i < 0 ? null : i; };
  // steps shown
  const all = cur.steps.map((s, i) => ({ s, i })).filter(({ s }) => !S.seqHide || (s.msgs || []).some(m => m.k !== 'recv'));
  const PER = 30, from = Math.max(0, Math.min(S.seqFrom, Math.max(0, all.length - PER)));
  const shown = all.slice(from, from + PER);
  const lit = CUR.lit;
  const rows = [];
  let y = 54;
  const col = { v: '#9ec5ff', p: '#6fd3c4', c: '#f6f1f7', t: '#f5c84c', d: '#8f7aa8', r: '#ff8fa3', g: '#f5c84c' };
  let body = '';
  const dim = keys => lit && !keys.some(k => lit.has(k)) ? ' dim' : '';
  for (const { s, i } of shown) {
    const top = y;
    body += `<text x="8" y="${y + 12}" class="stepl"${S.trace >= 0 && i === S.step ? ' style="fill:#ff8fa3;font-weight:600"' : ''}>${s.step}</text><text x="8" y="${y + 25}" class="stepl" style="font-size:10px">${s.t} ms</text>`;
    let cur = {}, lastRaise = {};
    const msgs = s.msgs || [];
    for (let j = 0; j < msgs.length; j++) {
      const m = msgs[j];
      const at = norm(m.at || '');
      if (m.k === 'recv') {
        const nf = msgs.slice(j + 1).find(x => x.k === 'fire' && norm(x.at) === at);
        const nr = msgs.slice(j + 1).find(x => x.k === 'recv');
        const fires = nf && (!nr || msgs.indexOf(nf) < msgs.indexOf(nr));
        const to = fires ? laneIx.get(`${at}|${regionOf(nf) || C[nf.comp].root}`) : firstLane(at);
        if (to == null) continue;
        let fromL = null, c = col.c, lbl = m.event, cls = 'c';
        if (m.source === 'view') { fromL = laneIx.get('view'); c = col.v; }
        else if (m.source.startsWith('port:')) { fromL = laneIx.get('p:' + m.source.slice(5)); c = col.p; lbl = m.event.split('.').slice(1).join('.'); }
        else if (m.source === 'timer') { fromL = null; c = col.t; lbl = fires && T[`t:${nf.comp}:${nf.t}`] ? '⏱ ' + T[`t:${nf.comp}:${nf.t}`].label : m.event.replace('after:', '⏱ after '); }
        else if (m.source === 'internal') { fromL = lastRaise[m.event] ?? to; c = col.d; }
        else if (m.source.startsWith('child:')) { fromL = firstLane((m.at ? m.at + '/' : '') + m.source.slice(6)); c = col.d; lbl = m.event; }
        else if (m.source.startsWith('parent:')) { fromL = cur[norm(m.at.split('/').slice(0, -1).join('/'))] ?? firstLane(m.at.split('/').slice(0, -1).join('/')); c = col.d; lbl = 'tell ' + m.event; }
        const key = fires ? `t:${nf.comp}:${nf.t}` : '';
        const ek = `e:${m.comp}:${m.event}`;
        const d = dim([ek, key, m.source.startsWith('port:') ? 'p:' + m.source.slice(5) : 'v:' + m.comp]);
        if (fromL == null || fromL === to) {
          body += `<path class="msg${d}" d="M${X(to)},${y + 4} c26,-4 26,14 2,12" stroke="${c}" stroke-dasharray="4 3" marker-end="url(#q${c === col.t ? 'g' : 'd'})"/><text x="${X(to) + 30}" y="${y + 14}" style="fill:${c}" class="${d}">${esc(lbl)}</text>`;
        } else {
          const x1 = X(fromL), x2 = X(to) + (to > fromL ? -3 : 3);
          body += `<path class="msg${d}" d="M${x1},${y + 12} L${x2},${y + 12}" stroke="${c}"${c === col.d ? ' stroke-dasharray="3 3"' : ''} marker-end="url(#q${c === col.v ? 'b' : c === col.p ? 'p' : 'd'})"/><text x="${(x1 + x2) / 2}" y="${y + 7}" text-anchor="middle" style="fill:${c}" class="${d}" data-k="${esc(ek)}">${esc(lbl)}</text>`;
        }
        y += 22;
        if (!fires) { body += `<text x="${X(to) + 6}" y="${y + 2}" class="m${d}">(nothing fired)</text>`; y += 16; }
      } else if (m.k === 'fire') {
        const tk = `t:${m.comp}:${m.t}`, L = laneIx.get(`${at}|${regionOf(m) || C[m.comp].root}`);
        if (L == null) continue;
        cur[at] = L;
        const t = T[tk];
        body += `<text x="${X(L) + 6}" y="${y + 10}" class="${dim([tk])}" data-k="${esc(tk)}" style="fill:#ff8fa3">${esc(m.source)} → ${esc(m.target || '↺')}${t && t.guard ? ` [${esc(t.guard)}]` : ''}</text>`;
        y += 16;
      } else if (m.k === 'emit') {
        const L = cur[at] ?? firstLane(at), P = laneIx.get('p:' + m.port);
        if (L == null || P == null) continue;
        const d = dim([`p:${m.port}`]);
        body += `<path class="msg${d}" d="M${X(L)},${y + 12} L${X(P) - 3},${y + 12}" stroke="${col.p}" marker-end="url(#qp)"/><text x="${(X(L) + X(P)) / 2}" y="${y + 7}" text-anchor="middle" style="fill:${col.p}" class="${d}">▸ ${esc(m.cmd)}</text>`;
        y += 20;
      } else if (m.k === 'enter') {
        const st = C[m.comp]._st[m.state];
        if (st && st.region !== C[m.comp].root) { const L = laneIx.get(`${at}|${st.region}`); if (L != null) cur[at] = L; }
      } else if (m.k === 'raise') {
        lastRaise[m.event] = cur[at] ?? firstLane(at);
      } else if (m.k === 'call' && m.writes && m.writes.length) {
        const L = cur[at] ?? firstLane(at); if (L == null) continue;
        const d = dim(m.writes.map(f => `f:${m.comp}:${f}`).concat([`fn:${m.comp}:${m.fn}`]));
        body += `<text x="${X(L) + 6}" y="${y + 10}" style="fill:#f5c84c;font-size:10.5px" class="${d}" data-k="fn:${esc(m.comp)}:${esc(m.fn)}">${esc(m.fn)} → ${m.writes.map(esc).join(', ')}</text>`;
        y += 15;
      }
    }
    y += 10;
    rows.push(`<rect x="0" y="${top - 4}" width="${70 + lanes.length * W}" height="${y - top - 2}" class="${S.trace >= 0 && i === S.step ? 'band' : ''}" fill="${S.trace >= 0 && i === S.step ? '' : 'none'}"/><line x1="0" x2="${70 + lanes.length * W}" y1="${y - 5}" y2="${y - 5}" stroke="#2e1f36"/>`);
  }
  const H = y + 10, Wt = 70 + lanes.length * W + 10;
  const head = lanes.map((l, i) => `<rect x="${X(i) - 66}" y="8" width="132" height="26" rx="7" fill="#1a0f1f" stroke="${l.kind === 'v' ? col.v : l.kind === 'p' ? col.p : '#e6d3ef'}" stroke-width="1.5" ${l.kind === 'p' ? `data-k="p:${esc(l.label)}"` : ''} class="${l.kind === 'p' ? dim(['p:' + l.label]) : ''}"/><text x="${X(i)}" y="25" text-anchor="middle" class="b" style="fill:${l.kind === 'v' ? col.v : l.kind === 'p' ? col.p : '#f6f1f7'}">${esc(l.label.length > 20 ? l.label.slice(0, 19) + '…' : l.label)}</text><line class="lane" x1="${X(i)}" x2="${X(i)}" y1="36" y2="${H}"/>`).join('');
  const mk = Object.entries({ b: col.v, p: col.p, d: col.d, g: col.t }).map(([n, c]) => `<marker id="q${n}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="${c}"/></marker>`).join('');
  return `<div class="opts"><label>Trace <select id="trSel2">${tr.map((t, i) => `<option value="${i}">${esc(t.name)}</option>`).join('')}</select></label>
   <label><input type="checkbox" id="seqHide" ${S.seqHide ? 'checked' : ''}> hide steps where nothing happened</label>
   <button class="btn" id="seqPrev" type="button">◀ earlier</button><span>steps ${shown.length ? shown[0].s.step : 0}–${shown.length ? shown[shown.length - 1].s.step : 0} of ${cur.steps.length - 1}</span><button class="btn" id="seqNext" type="button">later ▶</button></div>
   <svg class="sv" viewBox="0 0 ${Wt} ${H}" width="${Wt}" height="${H}" role="img" aria-label="Sequence diagram of trace ${esc(cur.name)}"><defs>${mk}</defs>${rows.join('')}${head}${body}</svg>
   <p class="hint">Time runs down. Each band is one run-to-completion step. Blue arrows come from the view, teal from or to ports, gold loops are timers, dusk arrows are internal events, child outputs and tells. Rose text is a transition that fired; gold text is an action and the fields it changed.</p>`;
}

// ------------------------------------------------------------------ view 3: state × event (B2)
function tableHtml() {
  const cn = S.comp, c = C[cn];
  const cols = [];
  const seen = new Set();
  for (const k of ['view', 'port', 'child', 'internal']) for (const e of c.events.filter(e => e.kind === k)) if (!seen.has(e.name)) { seen.add(e.name); cols.push({ key: e.name, kind: k, label: e.name }); }
  cols.push({ key: '#timer', kind: 'timer', label: 'after (timer)' }, { key: '#always', kind: 'always', label: 'always' }, { key: '#entry', kind: 'entry', label: 'entry / exit' });
  const match = (t, col) => col.key === '#timer' ? t.trigger === 'timer' : col.key === '#always' ? t.trigger === 'always' : col.key === '#entry' ? (t.trigger === 'entry' || t.trigger === 'exit') : t.event === col.key && !['timer', 'always', 'entry', 'exit'].includes(t.trigger);
  const lit = CUR.lit;
  const cell = t => `${t.trigger === 'timer' ? `<span class="ev-timer">${esc(t.label.replace('after ', ''))}</span> ` : ''}${t.guard ? `[${esc(t.guard)}] ` : ''}${t.target ? '→ ' + esc(t.target) : t.trigger === 'entry' ? '↓' : t.trigger === 'exit' ? '↑' : '↺'}${t.actions.filter(a => a.kind === 'emit').map(a => ` <span class="cmd">▸${esc(a.cmd)}</span>`).join('')}${t.actions.filter(a => a.kind === 'raise' || a.kind === 'tell').map(a => ` <span class="ev-internal">${esc(a.text)}</span>`).join('')}`;
  const body = c.states.filter(s => s.name !== c.root).map(s => {
    const anc = []; let p = s.parent; while (p && p !== c.root) { anc.push(p); p = c._st[p].parent; }
    const sk = `s:${cn}:${s.name}`;
    return `<tr class="${lit && lit.has(sk) ? 'lit' : ''}"><th class="sn" data-sel="${esc(sk)}" style="padding-left:${7 + (s.depth - 1) * 14}px">${esc(s.name)}${s.kind !== 'atomic' ? ` <span class="hint">${s.kind === 'and' ? '∥' : '▸'}</span>` : ''}</th>${cols.map(col => {
      const own = c.transitions.filter(t => t.source === s.name && match(t, col));
      if (own.length) return `<td class="go${own.some(t => lit && lit.has(`t:${cn}:${t.id}`)) ? ' lit' : ''}" data-sel="t:${esc(cn)}:${esc(own[0].id)}">${own.map(t => `<span class="tc" data-sel="t:${esc(cn)}:${esc(t.id)}">${cell(t)}</span>`).join('<br>')}</td>`;
      if (col.key.startsWith('#') && col.key !== '#timer') return '<td class="no">·</td>';
      for (const a of anc) { const inh = c.transitions.filter(t => t.source === a && match(t, col)); if (inh.length) return `<td class="inh${inh.some(t => lit && lit.has(`t:${cn}:${t.id}`)) ? ' lit' : ''}" data-sel="t:${esc(cn)}:${esc(inh[0].id)}">↑${esc(a)} ${inh.map(cell).join('<br>')}</td>`; }
      return '<td class="no">·</td>';
    }).join('')}</tr>`;
  }).join('');
  return `${compSelect()}<div style="overflow:auto"><table class="mx${lit ? ' dimmed' : ''}"><thead><tr><th>State</th>${cols.map(col => `<th class="ev ev-${col.kind}${lit && lit.has(`e:${cn}:${col.key}`) ? ' lit' : ''}" ${col.key.startsWith('#') ? '' : `data-sel="e:${esc(cn)}:${esc(col.key)}"`}>${esc(col.label)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>
  <p class="hint">A cell is what the event does in that state: <code>[guard]</code>, <code>→ target</code>, <span class="cmd">▸ commands</span>, raised and told events. <i>↑State</i> cells are inherited from an enclosing state. A dot means the event is ignored there.</p>`;
}
function compSelect() {
  const names = Object.keys(C);
  return names.length > 1 ? `<div class="opts"><label>Component <select id="compSel">${names.map(n => `<option${n === S.comp ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select></label></div>` : '';
}

// ------------------------------------------------------------------ view 4: ports and adapters (B1)
function portsHtml() {
  const comps = Object.keys(C), lit = CUR.lit;
  const portNames = [...new Set(comps.flatMap(cn => C[cn].ports.map(p => p.name)))];
  const dim = keys => lit && !keys.some(k => lit.has(k)) ? ' dim' : '';
  const uses = Object.fromEntries(portNames.map(p => [p, comps.filter(cn => C[cn].ports.some(x => x.name === p))]));
  const CH = 66, cx = 190, cw = 230, ax = 600, aw = 360, RW = 38;
  const cy = i => 20 + i * (CH + 18);
  const py = {}; let y = 20;
  for (const p of portNames) { py[p] = y; y += 34 + uses[p].length * RW + 16; }
  const H = Math.max(y, cy(comps.length), 150) + 10, W = ax + aw + 10;
  const cut = (t, n) => t.length > n ? t.slice(0, n - 1) + '…' : t;
  let s = '';
  const views = comps.filter(cn => C[cn].events.some(e => e.kind === 'view'));
  if (views.length) {
    const vy = Math.min(H / 2, cy(0) + 60);
    s += `<rect x="10" y="${vy - 28}" width="100" height="56" rx="10" fill="none" stroke="#9ec5ff" stroke-width="1.6" data-k="v:${esc(ROOT)}" class="${dim([`v:${ROOT}`])}"/><text x="60" y="${vy + 4}" text-anchor="middle" class="b" style="fill:#9ec5ff">View</text>`;
    views.forEach(cn => { const i = comps.indexOf(cn); const n = C[cn].events.filter(e => e.kind === 'view').length; s += `<path class="msg${dim([`v:${cn}`, `v:${ROOT}`])}" d="M110,${vy} C150,${vy} 150,${cy(i) + CH / 2} ${cx - 3},${cy(i) + CH / 2}" stroke="#9ec5ff" marker-end="url(#pb)"/><text x="${cx - 8}" y="${cy(i) + CH / 2 - 6}" text-anchor="end" style="fill:#9ec5ff;font-size:10.5px">${n} intents</text>`; });
  }
  // lines first, so boxes sit on top of them
  portNames.forEach(p => uses[p].forEach((cn, r) => {
    const i = comps.indexOf(cn), y1 = cy(i) + CH / 2, y2 = py[p] + 34 + r * RW + 8, x = C[cn].ports.find(x => x.name === p);
    s += `<path class="msg${dim([`p:${p}`, `c:${cn}`])}" d="M${cx + cw},${y1} C${cx + cw + 110},${y1} ${ax - 110},${y2} ${ax},${y2}" stroke="#6fd3c4" ${x.commands.length ? 'marker-end="url(#pp)"' : ''} ${x.events.length ? 'marker-start="url(#pp)"' : ''}/>`;
  }));
  comps.forEach((cn, i) => {
    const c = C[cn], parent = Object.entries(C).find(([, p]) => p.wires.some(w => w.component === cn));
    const w = parent && parent[1].wires.find(w => w.component === cn);
    const where = parent ? `in ${parent[0]} › ${w.state}${w.replicate ? ' (one per item)' : ''}` : 'the app';
    s += `<rect x="${cx}" y="${cy(i)}" width="${cw}" height="${CH}" rx="10" fill="#24162b" stroke="#e6d3ef" stroke-width="${parent ? 1.4 : 2}" data-k="c:${esc(cn)}" class="${dim([`c:${cn}`])}"/><text x="${cx + 12}" y="${cy(i) + 24}" class="b">${esc(cn)}</text><text x="${cx + 12}" y="${cy(i) + 42}" class="m" style="font-size:10.5px">${esc(where)}</text><text x="${cx + 12}" y="${cy(i) + 57}" class="m" style="font-size:10.5px">${c.states.length - 1} states · ${c.data.length} fields · ${c.transitions.length} transitions</text>`;
  });
  portNames.forEach(p => {
    const h = 34 + uses[p].length * RW;
    s += `<rect x="${ax}" y="${py[p]}" width="${aw}" height="${h}" rx="9" fill="#24162b" stroke="#6fd3c4" data-k="p:${esc(p)}" class="${dim([`p:${p}`])}"/><text x="${ax + 12}" y="${py[p] + 22}" class="b" style="fill:#6fd3c4">${esc(p)}</text>`;
    uses[p].forEach((cn, r) => {
      const x = C[cn].ports.find(x => x.name === p), yy = py[p] + 34 + r * RW, d = dim([`p:${p}`, `c:${cn}`]);
      s += `<text x="${ax + 12}" y="${yy + 12}" class="m${d}" style="font-size:10.5px">${esc(cn)}</text><text x="${ax + 90}" y="${yy + 12}" style="fill:#6fd3c4;font-size:10.5px" class="${d}">${x.commands.length ? '▸ ' + esc(cut(x.commands.map(c => c.name).join(', '), 42)) : ''}</text><text x="${ax + 90}" y="${yy + 26}" class="m${d}" style="font-size:10.5px">${x.events.length ? '◂ ' + esc(cut(x.events.map(c => c.name).join(', '), 42)) : ''}</text>`;
    });
  });
  const mk = Object.entries({ b: '#9ec5ff', p: '#6fd3c4' }).map(([n, c]) => `<marker id="p${n}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="${c}"/></marker>`).join('');
  return `<svg class="sv" viewBox="0 0 ${W} ${H}" width="${W}" style="max-width:100%;height:auto" role="img" aria-label="Ports and adapters map"><defs>${mk}</defs>${s}</svg>
  ${portNames.length ? '' : '<p class="empty">This spec has no ports: it never reaches the outside world.</p>'}
  <p class="hint">Each component and the platform services (ports) it needs. In each port, the commands a component sends (▸) and the events it gets back (◂). Nested components reach the same adapter through their own ports.</p>`;
}

// ------------------------------------------------------------------ view 5: data read/write map (B5)
function dataHtml() {
  const cn = S.comp, c = C[cn], lit = CUR.lit;
  const fns = c.functions.filter(f => f.reads.length || f.writes.length);
  const wires = c.wires.filter(w => w.reads.length);
  const items = [...fns.map(f => ({ k: `fn:${cn}:${f.name}`, name: f.name, kind: f.kind, reads: f.reads, writes: f.writes, src: f.rw_from })),
    ...wires.map(w => ({ k: `c:${w.component}`, name: `props of ${w.component}`, kind: 'wire', reads: w.reads, writes: [], src: 'wire' }))];
  const RH = 32, H = Math.max(c.data.length, items.length) * RH + 40, fy = i => 24 + i * RH + (H - 40 - c.data.length * RH) / 2, gy = i => 24 + i * RH;
  const fi = Object.fromEntries(c.data.map((f, i) => [f.name, i]));
  const dim = keys => lit && !keys.some(k => lit.has(k)) ? ' dim' : '';
  let s = '';
  items.forEach((it, j) => {
    for (const f of it.reads.filter(f => !it.writes.includes(f))) s += `<path class="msg${dim([it.k, `f:${cn}:${f}`])}" d="M190,${fy(fi[f]) + 12} C330,${fy(fi[f]) + 12} 330,${gy(j) + 12} 458,${gy(j) + 12}" stroke="#bfb0c6" stroke-dasharray="2 3" stroke-width="1.2"/>`;
    for (const f of it.writes) s += `<path class="msg${dim([it.k, `f:${cn}:${f}`])}" d="M190,${fy(fi[f]) + 12} C330,${fy(fi[f]) + 12} 330,${gy(j) + 12} 458,${gy(j) + 12}" stroke="#f5c84c" stroke-width="2.2"/>`;
  });
  c.data.forEach((f, i) => { s += `<rect x="40" y="${fy(i)}" width="150" height="24" rx="12" fill="#24162b" stroke="#f5c84c" data-k="f:${esc(cn)}:${esc(f.name)}" class="${dim([`f:${cn}:${f.name}`])}"/><text x="115" y="${fy(i) + 16}" text-anchor="middle" class="b${dim([`f:${cn}:${f.name}`])}" style="font-size:11px">${esc(f.name)}</text>`; });
  items.forEach((it, j) => { s += `<rect x="460" y="${gy(j)}" width="260" height="24" rx="6" fill="#3d2b48" data-k="${esc(it.k)}" class="${dim([it.k])}"/><text x="472" y="${gy(j) + 16}" class="${dim([it.k])}" style="font-size:11px">${it.kind === 'guard' ? '◇ ' : it.kind === 'payload' ? '→ ' : ''}${esc(it.name)}</text><text x="712" y="${gy(j) + 16}" text-anchor="end" class="m${dim([it.k])}" style="font-size:10.5px">${esc(it.kind)}${it.src === 'contract' ? ' · from contract' : ''}</text>`; });
  return `${compSelect()}${c.data.length ? `<svg class="sv" viewBox="0 0 740 ${H}" width="740" style="max-width:100%;height:auto" role="img" aria-label="Fields and the functions that read and write them">${s}</svg>` : '<p class="empty">This component has no data record.</p>'}
  <p class="hint">Fields on the left; guard, action and payload functions on the right. Gold lines are writes, dotted lines are reads. Reads and writes come from each function's CEL body, or from its contract text where it has no body ("from contract", a best guess).</p>`;
}

// ------------------------------------------------------------------ view 6: interface cards and component tree (B7)
function cardsHtml() {
  const lit = CUR.lit;
  const tree = cn => {
    const c = C[cn];
    const regions = c.parallel ? `<li><span class="op">parallel</span>${c._st[c.root].children.map(r => `<button class="chip c-s" data-sel="s:${esc(cn)}:${esc(r)}">${esc(r)}</button>`).join(' ')}</li>` : '';
    const kids = c.wires.map(w => `<li><span class="op">${w.replicate ? 'replicate over ' + esc(w.over) : 'nest'} in ${esc(w.state)}</span>${tree(w.component)}</li>`).join('');
    return `<button class="chip c-c" data-sel="c:${esc(cn)}">${esc(cn)}</button>${regions || kids ? `<ul>${regions}${kids}</ul>` : ''}`;
  };
  const card = cn => {
    const c = C[cn], parent = Object.entries(C).find(([, p]) => p.wires.some(w => w.component === cn));
    const w = parent && parent[1].wires.find(w => w.component === cn);
    const props = c.props ? Object.keys(c.props) : [];
    return `<div class="card${lit && lit.has(`c:${cn}`) ? ' lit' : ''}" data-sel="c:${esc(cn)}"><h4>${esc(cn)} <span class="hint" style="font-weight:400">${parent ? `in ${esc(parent[0])} › ${esc(w.state)}` : 'the app'} · ${esc(c.file)}</span></h4>${c.doc ? `<div class="hint">${esc(c.doc)}</div>` : ''}
     <div class="iface"><div><b>Props in</b><span class="wr">${c.props_type ? esc(c.props_type) : props.length ? props.map(esc).join(', ') : '—'}</span>${w && w.props_fn ? `<div class="hint">from ${esc(w.props_fn)}</div>` : ''}</div>
     <div><b>Events accepted</b>${c.events.filter(e => e.kind === 'view').map(e => chip(`e:${cn}:${e.name}`)).join(' ') || '—'}</div>
     <div><b>Outputs</b><span class="ev-internal">${c.outputs.map(o => esc(o.name)).join(', ') || '—'}</span></div>
     <div><b>Ports required</b>${c.ports.map(p => `<div>${chip(`p:${p.name}`)} <span class="cmd">${p.commands.map(x => '▸' + esc(x.name)).join(' ')}</span> <span class="hint">${p.events.map(x => esc(x.name)).join(', ')}</span></div>`).join('') || '—'}</div></div></div>`;
  };
  return `<div class="tree"><ul><li>${tree(ROOT)}</li></ul></div><div class="cards">${Object.keys(C).map(card).join('')}</div>
  <p class="hint">A component's interface is props in, events accepted, outputs and ports required. Its statechart, data and view are private, so they are not on the card.</p>`;
}

// ------------------------------------------------------------------ view 7: one region as a graph (B3)
function regionHtml() {
  const cn = S.comp, c = C[cn];
  const cands = c.states.filter(s => s.children.length >= 1);
  if (!cands.length) return compSelect() + '<p class="empty">No compound states in this component.</p>';
  const rg = c._st[S.region] && c._st[S.region].children.length ? S.region : (cands.find(s => s.kind === 'xor' && s.name !== c.root) || cands[0]).name;
  S.region = rg;
  const R = c._st[rg], within = new Set(DESC[`s:${cn}:${rg}`]); within.delete(rg);
  const isLeaf = n => c._st[n].kind === 'atomic';
  const leaves = [...within].filter(isLeaf).sort((a, b) => c.states.findIndex(x => x.name === a) - c.states.findIndex(x => x.name === b));
  const groups = [...within].filter(n => !isLeaf(n));
  const leafOf = n => { let s = c._st[n]; while (s.kind !== 'atomic') s = c._st[s.kind === 'xor' ? s.initial : s.children[0]]; return s.name; };
  const membersOf = n => DESC[`s:${cn}:${n}`].filter(x => isLeaf(x));
  const edges = [], stubs = {}, rows = {}, gnotes = {}, own = [];
  for (const t of c.transitions) {
    if (t.source === rg) { own.push(t); continue; }
    if (!within.has(t.source)) continue;
    const inT = t.target && (within.has(t.target));
    if (inT) edges.push({ from: t.source, to: leafOf(t.target), t });
    else if (t.target) (isLeaf(t.source) ? (stubs[t.source] = stubs[t.source] || []) : (gnotes[t.source] = gnotes[t.source] || [])).push(t);
    else (isLeaf(t.source) ? (rows[t.source] = rows[t.source] || []) : (gnotes[t.source] = gnotes[t.source] || [])).push(t);
  }
  // layers: breadth first from the initial leaf, over edges (a group's edge leaves from each member)
  const out = {}; for (const e of edges) for (const a of isLeaf(e.from) ? [e.from] : membersOf(e.from)) (out[a] = out[a] || []).push(e.to);
  const layer = {}, start = leafOf(R.kind === 'xor' ? R.initial : R.children[0]), q = [start]; layer[start] = 0;
  while (q.length) { const x = q.shift(); for (const y of out[x] || []) if (layer[y] == null) { layer[y] = layer[x] + 1; q.push(y); } }
  let mx = Math.max(0, ...Object.values(layer));
  for (const k of leaves) if (layer[k] == null) layer[k] = ++mx;
  const cols = {}; leaves.forEach(k => (cols[layer[k]] = cols[layer[k]] || []).push(k));
  const parentKey = n => { const path = []; let x = c._st[n].parent; while (x && x !== rg) { path.unshift(c.states.findIndex(s => s.name === x)); x = c._st[x].parent; } return path.join('.'); };
  const NW = 180, colW = 360, pos = {};
  const hOf = k => 34 + ((rows[k] || []).length + (stubs[k] || []).length) * 14;
  let maxH = 0; const topY = 40 + (own.length ? 16 * own.length : 0);
  for (const [l, ks] of Object.entries(cols)) {
    ks.sort((a, b) => parentKey(a).localeCompare(parentKey(b)) || c.states.findIndex(x => x.name === a) - c.states.findIndex(x => x.name === b));
    let y = topY + 30, prev = null;
    ks.forEach(k => { const pk = parentKey(k); if (prev !== null && pk !== prev) y += 30; prev = pk; pos[k] = { x: 40 + l * colW, y, w: NW, h: hOf(k) }; y += hOf(k) + 56; });
    maxH = Math.max(maxH, y);
  }
  // group boxes: the bounding box of their members, padded by depth
  const gbox = {};
  const depthOf = n => c._st[n].depth;
  for (const g of groups.sort((a, b) => depthOf(b) - depthOf(a))) {
    const ms = membersOf(g).map(m => pos[m]).filter(Boolean);
    if (!ms.length) continue;
    const inner = groups.filter(h => h !== g && DESC[`s:${cn}:${g}`].includes(h) && gbox[h]).map(h => gbox[h]);
    const all = ms.concat(inner);
    const x0 = Math.min(...all.map(r => r.x)) - 12, y0 = Math.min(...all.map(r => r.y)) - 24 - (gnotes[g] || []).length * 13;
    const x1 = Math.max(...all.map(r => r.x + r.w)) + 12, y1 = Math.max(...all.map(r => r.y + r.h)) + 10;
    gbox[g] = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  }
  const W = 60 + (mx + 1) * colW, H = Math.max(maxH, ...Object.values(gbox).map(b => b.y + b.h)) + 40, lit = CUR.lit;
  const dim = keys => lit && !keys.some(k => lit.has(k)) ? ' dim' : '';
  const colOf = t => t.trigger === 'view' ? '#9ec5ff' : t.trigger === 'port' ? '#6fd3c4' : t.trigger === 'timer' ? '#f5c84c' : t.trigger === 'internal' || t.trigger === 'child' ? '#8f7aa8' : '#f6f1f7';
  let s = '';
  own.forEach((t, i) => { s += `<text x="40" y="${24 + i * 16}" class="${dim([`t:${cn}:${t.id}`])}" data-k="t:${esc(cn)}:${esc(t.id)}" style="font-size:11px"><tspan class="m">${esc(rg)}: </tspan><tspan style="fill:${colOf(t)}">${esc(short(t))}</tspan> ${esc((t.guard ? '[' + t.guard + '] ' : '') + t.actions.map(a => a.text).join(', ') + (t.target ? ' → ' + t.target : ''))}</text>`; });
  for (const g of Object.keys(gbox).sort((a, b) => depthOf(a) - depthOf(b))) {
    const b = gbox[g], sk = `s:${cn}:${g}`;
    s += `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="12" fill="none" stroke="#8f7aa8" stroke-width="1.4" ${c._st[g].kind === 'and' ? 'stroke-dasharray="5 4"' : ''} data-k="${esc(sk)}" class="${dim([sk])}"/><text x="${b.x + 10}" y="${b.y + 16}" class="b${dim([sk])}" data-k="${esc(sk)}">${esc(g)}${c._st[g].kind === 'and' ? ' ∥' : ''}${c._st[g].history ? ' (H)' : ''}</text>`;
    (gnotes[g] || []).forEach((t, i) => { s += `<text x="${b.x + 10}" y="${b.y + 30 + i * 13}" class="m${dim([`t:${cn}:${t.id}`])}" style="font-size:10.5px" data-k="t:${esc(cn)}:${esc(t.id)}">${esc((short(t) + ' ' + (t.guard ? '[' + t.guard + '] ' : '') + t.actions.map(a => a.text).join(', ') + (t.target ? ' → ' + t.target : '')).slice(0, 60))}</text>`; });
  }
  let lbls = '';
  const pair = {}, placed = Object.values(pos).map(r => ({ x: r.x + r.w / 2, y: r.y + 14, w: r.w }));
  for (const e of edges) {
    const A = pos[e.from] || gbox[e.from], B = pos[e.to];
    if (!A || !B) continue;
    const key = e.from + '|' + e.to, n = (pair[key] = (pair[key] || 0) + 1), back = pair[e.to + '|' + e.from] ? 1 : 0;
    const tk = `t:${cn}:${e.t.id}`;
    let p, q2, c1, c2;
    if (e.from === e.to) { p = { x: A.x + A.w, y: A.y + 8 }; q2 = { x: A.x + A.w, y: A.y + 24 }; c1 = { x: p.x + 40, y: p.y - 10 }; c2 = { x: q2.x + 40, y: q2.y + 10 }; }
    else if (Math.abs(A.x - B.x) < 5) { const dn = B.y > A.y; p = { x: A.x + A.w - 30 - n * 12 - back * 40, y: dn ? A.y + A.h : A.y }; q2 = { x: B.x + B.w - 30 - n * 12 - back * 40, y: dn ? B.y : B.y + B.h }; c1 = { x: p.x + 30, y: p.y + (dn ? 30 : -30) }; c2 = { x: q2.x + 30, y: q2.y + (dn ? -30 : 30) }; }
    else if (A.x < B.x) { p = { x: A.x + A.w, y: Math.min(A.y + A.h - 4, A.y + 12 + (n - 1) * 9) }; q2 = { x: B.x, y: Math.min(B.y + B.h - 4, B.y + 12 + (n - 1) * 9) }; c1 = { x: p.x + 70, y: p.y }; c2 = { x: q2.x - 70, y: q2.y }; }
    else { p = { x: A.x, y: A.y + A.h - 6 - (n - 1) * 9 }; q2 = { x: B.x + B.w, y: B.y + B.h - 6 - (n - 1) * 9 }; c1 = { x: p.x - 70, y: p.y + 30 + n * 12 }; c2 = { x: q2.x + 70, y: q2.y + 30 + n * 12 }; }
    const lx = .125 * p.x + .375 * c1.x + .375 * c2.x + .125 * q2.x, ly = .125 * p.y + .375 * c1.y + .375 * c2.y + .125 * q2.y + (n - 1) * 12;
    const d = dim([tk]), lbl0 = `${short(e.t)}${e.t.guard ? ' [' + e.t.guard + ']' : ''}`, lbl = lbl0.length > 44 ? lbl0.slice(0, 43) + '…' : lbl0;
    const lw = lbl.length * 5.6; let ty = ly - 3;
    for (let k = 0; k < 12 && placed.some(r => Math.abs(r.x - lx) < (r.w + lw) / 2 + 4 && Math.abs(r.y - ty) < 12); k++) ty += k % 2 ? -12 * (k + 1) : 12 * (k + 1);
    placed.push({ x: lx, y: ty, w: lw });
    s += `<path class="msg${d}" d="M${p.x},${p.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${q2.x},${q2.y}" stroke="#ff8fa3" stroke-width="1.8"${e.t.trigger === 'timer' || e.t.trigger === 'always' ? ' stroke-dasharray="4 3"' : ''} marker-end="url(#rr)" data-k="${esc(tk)}"/>`;
    lbls += `<text x="${lx}" y="${ty}" text-anchor="middle" style="fill:${colOf(e.t)};font-size:10.5px;paint-order:stroke;stroke:#1a0f1f;stroke-width:4px" class="${d}" data-k="${esc(tk)}">${esc(lbl)}</text>`;
  }
  for (const k of leaves) {
    const P = pos[k], st = c._st[k], sk = `s:${cn}:${k}`, d = dim([sk]), par = c._st[st.parent];
    s += `<rect x="${P.x}" y="${P.y}" width="${P.w}" height="${P.h}" rx="8" fill="#3d2b48" data-k="${esc(sk)}" class="${d}"/>`;
    s += `${par && par.kind === 'xor' && par.initial === k ? `<circle cx="${P.x + 12}" cy="${P.y + 17}" r="3.5" fill="#ff8fa3"/>` : ''}<text x="${P.x + 22}" y="${P.y + 21}" class="b${d}" data-k="${esc(sk)}">${esc(k)}${st.component || st.replicate ? ' ⧉' : ''}</text>`;
    let y = P.y + 36;
    for (const t of rows[k] || []) { s += `<text x="${P.x + 12}" y="${y}" class="${dim([`t:${cn}:${t.id}`])}" style="font-size:10.5px" data-k="t:${esc(cn)}:${esc(t.id)}"><tspan style="fill:#ff8fa3">${t.trigger === 'entry' ? '↓' : t.trigger === 'exit' ? '↑' : '↺'}</tspan> ${esc(((['entry', 'exit'].includes(t.trigger) ? '' : short(t) + ' ') + t.actions.map(a => a.text).join(', ')).slice(0, 36))}</text>`; y += 14; }
    for (const t of stubs[k] || []) { s += `<text x="${P.x + 12}" y="${y}" class="m${dim([`t:${cn}:${t.id}`])}" style="font-size:10.5px" data-k="t:${esc(cn)}:${esc(t.id)}">${esc((short(t) + ' → ' + t.target).slice(0, 36))} ⇢</text>`; y += 14; }
  }
  return `<div class="opts">${Object.keys(C).length > 1 ? `<label>Component <select id="compSel">${Object.keys(C).map(n => `<option${n === S.comp ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select></label>` : ''}
    <label>State <select id="regSel">${cands.map(x => `<option${x.name === rg ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></label></div>
   <svg class="sv" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="The states inside ${esc(rg)} as a graph"><defs><marker id="rr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="#ff8fa3"/></marker></defs>${s}${lbls}</svg>
   <p class="hint">Every state inside one state, laid out left to right from where it starts. Compound states are outlines around their states (dashed: parallel). An arrow into a compound state goes to the state it starts in. Transitions that leave are stubs (⇢) under the node; transitions with no target are rows.</p>`;
}

// ------------------------------------------------------------------ inspector and index (the lens's controls)
function inspector() {
  const k = S.sel;
  if (!k || k.startsWith('kind:')) return `<div class="insp"><p class="hint">${k ? `Showing every <b>${esc(LENS.find(l => 'kind:' + l[0] === k)?.[1] || '')}</b> and what touches it.` : 'Select anything (a state, transition, pin, field, row, cell or chip below) to see it here, and to light what it touches in every view.'}</p></div>`;
  const p = k.split(':'), kind = p[0], cn = p[1];
  const rel = [...(BY.get(k) || [])];
  const tlist = ts => ts.length ? `<div class="chips">${ts.map(chip).join('')}</div>` : '<span class="hint">none</span>';
  let h = '';
  if (kind === 't') {
    const t = T[k]; if (!t) return '';
    h = `<div class="kind">Transition in ${esc(t.comp)}</div><h2>${esc(t.source)} ${t.target ? '→ ' + esc(t.target) : ''}</h2><dl>
      <dt>Trigger</dt><dd class="ev-${t.trigger}">${esc(t.trigger)}${t.event ? ': ' + esc(t.event) : ''}</dd>
      ${t.guard ? `<dt>Guard</dt><dd>${esc(t.guard)}</dd>` : ''}
      <dt>Actions</dt><dd>${t.actions.length ? t.actions.map(a => esc(a.text)).join('<br>') : '—'}</dd>
      <dt>Reads</dt><dd class="wr">${t.reads.map(esc).join(', ') || '—'}</dd><dt>Writes</dt><dd class="wr">${t.writes.map(esc).join(', ') || '—'}</dd></dl>
      <h3>Touches</h3><div class="chips">${[...ENDS[k]].map(chip).join('')}</div>
      ${t.functions.map(f => { const F = C[t.comp]._fn[f]; return F ? `<h3>${esc(f)} <span class="hint">${esc(F.kind)}</span></h3><pre>${esc(F.contract)}</pre>${F.cel ? `<pre>${esc(F.cel)}</pre>` : ''}` : ''; }).join('')}`;
  } else if (kind === 's') {
    const s = C[cn]._st[p[2]];
    const out = C[cn].transitions.filter(t => t.source === s.name).map(t => `t:${cn}:${t.id}`), inn = C[cn].transitions.filter(t => t.target === s.name && t.source !== s.name).map(t => `t:${cn}:${t.id}`);
    const path = []; let x = s.name; while (x) { path.unshift(x); x = C[cn]._st[x].parent; }
    h = `<div class="kind">State in ${esc(cn)}</div><h2>${esc(s.name)}</h2><dl><dt>Path</dt><dd>${path.map(esc).join(' › ')}</dd><dt>Kind</dt><dd>${s.kind === 'and' ? 'parallel regions' : s.kind === 'xor' ? 'one child active' : 'atomic'}</dd>
      ${s.initial && s.kind === 'xor' ? `<dt>Initial</dt><dd>${esc(s.initial)}</dd>` : ''}${s.history ? `<dt>History</dt><dd>${esc(s.history)}</dd>` : ''}
      ${s.timers.length ? `<dt>Timers</dt><dd class="ev-timer">${s.timers.map(ms => ms + ' ms').join(', ')}</dd>` : ''}
      ${s.component ? `<dt>Holds</dt><dd>${chip('c:' + s.component)}</dd>` : ''}${s.replicate ? `<dt>Replicates</dt><dd>${chip('c:' + s.replicate.component)} per ${esc(s.replicate.over)}</dd>` : ''}</dl>
      <h3>Out (${out.length})</h3>${tlist(out)}<h3>In (${inn.length})</h3>${tlist(inn)}${rel.filter(t => !out.includes(t) && !inn.includes(t)).length ? `<h3>Guards that test it</h3>${tlist(rel.filter(t => !out.includes(t) && !inn.includes(t)))}` : ''}`;
  } else if (kind === 'e') {
    const e = C[cn]._ev[p.slice(2).join(':')] || {};
    h = `<div class="kind">Event of ${esc(cn)}</div><h2>${esc(p.slice(2).join(':'))}</h2><dl><dt>Comes from</dt><dd class="ev-${esc(e.kind)}">${esc(e.kind === 'view' ? 'the view (an intent)' : e.kind === 'port' ? 'the port ' + e.port : e.kind === 'child' ? 'the child ' + e.component : 'inside the component')}</dd>${e.type ? `<dt>Payload</dt><dd>${esc(e.type)}</dd>` : ''}</dl><h3>Handled by</h3>${tlist(rel)}`;
  } else if (kind === 'p') {
    const uses = Object.entries(C).flatMap(([n, c]) => c.ports.filter(x => x.name === cn).map(x => ({ n, x })));
    h = `<div class="kind">Port</div><h2>${esc(cn)}</h2>${uses.map(({ n, x }) => `<h3>${esc(n)}</h3><dl><dt>Commands</dt><dd class="cmd">${x.commands.map(c => esc(c.name) + (c.type ? ` <span class="hint">${esc(c.type)}</span>` : '')).join('<br>') || '—'}</dd><dt>Events</dt><dd>${x.events.map(c => esc(c.name) + (c.type ? ` <span class="hint">${esc(c.type)}</span>` : '')).join('<br>') || '—'}</dd></dl>`).join('')}<h3>Transitions that use it</h3>${tlist(rel)}`;
  } else if (kind === 'f') {
    const f = C[cn].data.find(x => x.name === p[2]) || {};
    const fns = C[cn].functions.filter(F => F.reads.includes(p[2]) || F.writes.includes(p[2]));
    h = `<div class="kind">Data field of ${esc(cn)}</div><h2>${esc(p[2])}</h2><dl><dt>Initial</dt><dd><code>${esc(JSON.stringify(f.init))}</code></dd></dl><h3>Functions</h3><div class="chips">${fns.map(F => chip(`fn:${cn}:${F.name}`)).join('') || '<span class="hint">none</span>'}</div><h3>Transitions</h3>${tlist(rel)}`;
  } else if (kind === 'fn') {
    const F = C[cn]._fn[p[2]] || {};
    h = `<div class="kind">${esc(F.kind)} function of ${esc(cn)}</div><h2>${esc(p[2])}</h2><pre>${esc(F.contract)}</pre>${F.cel ? `<pre>${esc(F.cel)}</pre>` : `<p class="hint">No CEL body: ${F.native ? 'implemented natively per language' : 'no implementation found'}.</p>`}
      <dl><dt>Reads</dt><dd class="wr">${(F.reads || []).map(esc).join(', ') || '—'}</dd><dt>Writes</dt><dd class="wr">${(F.writes || []).map(esc).join(', ') || '—'}</dd><dt>From</dt><dd>${F.rw_from === 'cel' ? 'the CEL body' : 'the contract text (a guess)'}</dd></dl><h3>Used by</h3>${tlist(rel)}`;
  } else if (kind === 'c') {
    const c = C[cn];
    h = `<div class="kind">Component</div><h2>${esc(cn)}</h2><p class="hint">${esc(c.doc || '')}</p><dl><dt>File</dt><dd>${esc(c.file)}</dd><dt>Size</dt><dd>${c.states.length - 1} states, ${c.transitions.length} transitions, ${c.data.length} fields</dd></dl><h3>Wiring in its parent</h3>${tlist(rel)}`;
  } else if (kind === 'v') {
    h = `<div class="kind">The view of ${esc(cn)}</div><h2>View</h2><p class="hint">The view reads the view-model and may send only these intents.</p>${Object.entries(C).map(([n, c]) => { const ev = c.events.filter(e => e.kind === 'view'); return ev.length ? `<h3>${esc(n)}</h3><div class="chips">${ev.map(e => chip(`e:${n}:${e.name}`)).join('')}</div>` : ''; }).join('')}<h3>Transitions</h3>${tlist(rel)}`;
  }
  return `<div class="insp">${h}${X && X.inspect ? X.inspect(k) : ''}</div>`;
}
function indexHtml() {
  return Object.entries(C).map(([cn, c]) => `<h3>${esc(cn)}</h3>
    ${c.events.length ? `<div class="hint">Events</div><div class="chips">${c.events.map(e => `<button type="button" class="chip c-e ev-${esc(e.kind)}" data-sel="e:${esc(cn)}:${esc(e.name)}">${esc(e.name)}</button>`).join('')}</div>` : ''}
    ${c.ports.length ? `<div class="hint" style="margin-top:6px">Ports</div><div class="chips">${c.ports.map(p => chip('p:' + p.name)).join('')}</div>` : ''}
    ${c.data.length ? `<div class="hint" style="margin-top:6px">Data</div><div class="chips">${c.data.map(f => chip(`f:${cn}:${f.name}`)).join('')}</div>` : ''}
    ${c.functions.length ? `<div class="hint" style="margin-top:6px">Functions</div><div class="chips">${c.functions.map(f => chip(`fn:${cn}:${f.name}`)).join('')}</div>` : ''}`).join('');
}

// ------------------------------------------------------------------ shell
const VIEWS = [['chart', 'Chart'], ['sequence', 'Sequence'], ['table', 'State × event'], ['ports', 'Ports'], ['data', 'Data'], ['region', 'Region graph'], ['cards', 'Interfaces'], ...(X && X.views || [])];
const LENS = [['s', 'States'], ['t', 'Transitions'], ['e', 'Events'], ['p', 'Ports'], ['f', 'Data'], ['v', 'View'], ['c', 'Components'], ...(X && X.lens || [])];
const EL = new Map();
const CUR = { lit: null, marks: null };
function render() {
  CUR.lit = litSet(S.sel);
  CUR.marks = S.view === 'chart' ? traceMarks() : null;
  $('#tabs').innerHTML = VIEWS.map(([k, l]) => `<button type="button" data-view="${k}" aria-pressed="${S.view === k}">${l}</button>`).join('');
  $('#lens').innerHTML = `<span>Lens</span>${LENS.map(([k, l]) => `<button type="button" class="k-${k}" data-sel="kind:${k}" aria-pressed="${S.sel === 'kind:' + k}">${l}</button>`).join('')}<button type="button" data-sel="" ${S.sel ? '' : 'disabled'}>Clear</button>`;
  const v = $('#view');
  if (!VIEWS.some(([k]) => k === S.view)) S.view = 'chart';
  v.innerHTML = ({ chart: chartHtml, sequence: seqHtml, table: tableHtml, ports: portsHtml, data: dataHtml, region: regionHtml, cards: cardsHtml, ...(X && X.draw || {}) })[S.view]();
  EL.clear(); KEYS = new Set();
  v.querySelectorAll('[data-k]').forEach(el => { const k = el.dataset.k; KEYS.add(k); if (!EL.has(k)) EL.set(k, el); });
  Object.keys(T).forEach(k => KEYS.add(k));
  for (const [cn, c] of Object.entries(C)) { c.states.forEach(s => KEYS.add(`s:${cn}:${s.name}`)); c.events.forEach(e => KEYS.add(`e:${cn}:${e.name}`)); c.data.forEach(f => KEYS.add(`f:${cn}:${f.name}`)); c.functions.forEach(f => KEYS.add(`fn:${cn}:${f.name}`)); c.ports.forEach(p => KEYS.add('p:' + p.name)); KEYS.add('c:' + cn); if (c.events.some(e => e.kind === 'view')) KEYS.add('v:' + cn); }
  if (S.sel && S.sel.startsWith('kind:')) CUR.lit = litSet(S.sel);
  if (S.view === 'chart') {
    const lit = CUR.lit, mk = CUR.marks, chart = $('#chart');
    chart.classList.toggle('dimmed', !!lit);
    chart.querySelectorAll('[data-k]').forEach(el => {
      const k = el.dataset.k;
      el.classList.toggle('lit', !!lit && lit.has(k));
      el.classList.toggle('sel', k === S.sel);
      if (mk) { el.classList.toggle('on', mk.on.has(k)); el.classList.toggle('chg', mk.chg.has(k)); el.classList.toggle('ping', mk.ports.has(k)); }
      if (k.startsWith('f:') && lit && lit.has(k) && S.sel && !S.sel.startsWith('kind:')) {
        const ts = [...lit].filter(x => x.startsWith('t:') && ENDS[x].has(k)), r = ts.some(t => T[t].reads.includes(k.split(':')[2])), w = ts.some(t => T[t].writes.includes(k.split(':')[2]));
        el.innerHTML = `${esc(k.split(':')[2])}<sup>${r ? 'R' : ''}${w ? 'W' : ''}</sup>`;
      }
    });
    const rs = $('#rowsSel'); if (rs) rs.value = S.rows;
    if (S.zoom === 'fit') { const room = v.clientWidth - 40, need = chart.scrollWidth; chart.style.zoom = need > room ? Math.max(.35, room / need) : 1; }
    requestAnimationFrame(drawOverlay);
  }
  const ts = $('#trSel') || $('#trSel2'); if (ts) ts.value = S.trace;
  $('#side').innerHTML = `${inspector()}<h3>Everything in the model</h3>${indexHtml()}`;
  if (X && X.after) X.after(v);
  save();
}
function select(k) { S.sel = k === S.sel ? null : k; render(); }

document.addEventListener('click', e => {
  const b = e.target.closest('[data-view]');
  if (b) { S.view = b.dataset.view; render(); return; }
  const s = e.target.closest('[data-sel]');
  if (s) { e.stopPropagation(); const k = s.dataset.sel; if (k === '') { S.sel = null; render(); } else select(k); return; }
  const k = e.target.closest('#view [data-k]');
  if (k) { S.sel = k.dataset.k === S.sel ? null : k.dataset.k; render(); }
});
document.addEventListener('change', e => {
  const id = e.target.id;
  if (id === 'rowsSel') S.rows = e.target.value;
  else if (id === 'zoomSel') S.zoom = e.target.value;
  else if (id === 'trSel' || id === 'trSel2') { S.trace = +e.target.value; S.step = 0; S.seqFrom = 0; }
  else if (id === 'compSel') { S.comp = e.target.value; S.region = null; }
  else if (id === 'regSel') S.region = e.target.value;
  else if (id === 'seqHide') { S.seqHide = e.target.checked; S.seqFrom = 0; }
  else return;
  render();
});
document.addEventListener('input', e => { if (e.target.id === 'trRange') { S.step = +e.target.value; render(); } });
const stepBy = d => { const tr = (M.traces || [])[S.trace]; if (!tr) return; S.step = Math.max(0, Math.min(tr.steps.length - 1, S.step + d)); render(); };
document.addEventListener('click', e => {
  if (e.target.id === 'trPrev') stepBy(-1); else if (e.target.id === 'trNext') stepBy(1);
  else if (e.target.id === 'seqPrev') { S.seqFrom = Math.max(0, S.seqFrom - 30); render(); }
  else if (e.target.id === 'seqNext') { S.seqFrom += 30; render(); }
});
document.addEventListener('keydown', e => {
  if (e.target.matches('input,select,textarea')) return;
  if (e.key === 'Escape') { S.sel = null; render(); }
  if (S.view === 'chart' && S.trace >= 0 && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) { stepBy(e.key === 'ArrowRight' ? 1 : -1); e.preventDefault(); }
});
const ro = new ResizeObserver(() => { if (S.view === 'chart') drawOverlay(); });
ro.observe($('#view'));
if (X && X.init) X.init({ M, C, T, ENDS, BY, DESC, S, EL, CUR, esc, chip, nameOf, kindOf, render, select, drawOverlay, litSet, save, $, keys: () => KEYS });
$('#title').textContent = M.title || ROOT;
$('#sub').textContent = M.subtitle || '';
render();
}
