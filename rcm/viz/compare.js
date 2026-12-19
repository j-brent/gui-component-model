/* The compare page (python3 -m rcm diff ... --html). It extends the model viewer (viewer.js) through
   window.RCM_EXT. The page's graph is the union of both versions; M.compare holds the changes.

   - Every view marks what changed: + added, − removed (dashed), ~ changed (a halo). The marks are
     shapes and badges, not colours, because colour already says what kind of primitive a thing is.
   - Before / Diff / After: flick between the versions. The layout is the union of both, so nothing
     moves; parts of the other version are hidden in place.
   - Morph (Chart): plays the change: removed parts fade, the old layout slides into the new one,
     added parts fade in.
   - The "Changed" lens selects every change and lights what it touches: the blast radius.
   - Three more views: Changes (verdict, outline, changelog, where each old state went), Behaviour
     (the same scripts on both versions, input by input) and Screens (the view drawn from both). */
window.RCM_EXT = (() => {
  let A, CM, ST, BYKEY, WASOF, R2;
  const DF = ['df-add', 'df-del', 'df-chg', 'df-was', 'df-new'];
  const OPM = { retype: 'τ', add: '+', remove: '−', change: '~', rename: '↦', move: '⇢', retarget: '↪', reorder: '⇅', refine: '⊞', flatten: '⊟', split: '⑂', extract: '⧉' };
  const OPW = { retype: 'typed', add: 'added', remove: 'removed', change: 'changed', rename: 'renamed', move: 'moved', retarget: 'retargeted', reorder: 'reordered', refine: 'refined', flatten: 'flattened', split: 'split', extract: 'extracted' };
  const mode = () => A.S.mode || 'diff';
  const esc = v => A.esc(v);

  function cls(k) {
    const s = ST[k];
    if (!s) return '';
    if (s === 'change' && WASOF[k]) return 'df-chg df-new';
    return { add: 'df-add', remove: 'df-del', change: 'df-chg', was: 'df-was' }[s] || '';
  }
  function setMode(m, compact) {
    A.S.mode = m;
    A.S.compact = compact ? '1' : '';
    A.render();
  }

  // ---------------------------------------------------------------- the Changes view
  function changesHtml() {
    const s = CM.summary, ch = CM.changes;
    const ops = Object.entries(ch.reduce((o, r) => (o[r.op] = (o[r.op] || 0) + 1, o), {}));
    const reachT = { interface: 'Interface', behaviour: 'Behaviour', view: 'View', structure: 'Structure', evidence: 'Evidence' };
    const comps = [...new Set(ch.map(r => r.comp))];
    const log = comps.map(cn => `<h3>${esc(cn)}</h3>${Object.keys(reachT).map(re => {
      const rs = ch.filter(r => r.comp === cn && r.reach === re);
      return rs.length ? `<h4>${reachT[re]}</h4><ul class="cl">${rs.map(r => `<li${r.key ? ` data-sel="${esc(r.key)}"` : ''}><span class="om">${OPM[r.op] || '~'}</span>${esc(r.text)}${r.verdict ? ` <span class="vd vd-${esc(r.verdict)}">${esc(r.verdict)}</span>` : ''}${r.native_work ? ' <span class="vd vd-breaking">native work</span>' : ''}</li>`).join('')}</ul>` : '';
    }).join('')}`).join('');
    const ol = (CM.outline_entries || []).map(e => `<div class="ol" style="padding-left:${e.d * 16}px"${e.k ? ` data-sel="${esc(e.k)}"` : ''}><span class="om">${esc(e.m || '')}</span>${esc(e.t)}</div>`).join('');
    return `<div class="cmp-head"><div class="verdict vd-${esc(s.verdict)}">${s.verdict === 'compatible' ? 'Compatible' : 'Breaking'}</div>
      <div><b>${esc(CM.old.label)}</b> → <b>${esc(CM.new.label)}</b><br><span class="hint">${s.changes} changes: ${ops.map(([o, n]) => `${n} ${OPW[o] || o}`).join(', ')}. ${esc(CM.behaviour_summary)}</span></div></div>
      <div class="cmp-cols">
        <section><h2>Where each old state went</h2>${mapsHtml()}<p class="hint">Old states on the left, new on the right. A line is a match; a fan is a state refined into children; a struck-out state was removed and a <b>+</b> state was added. Click a state to light it in every view.</p></section>
        <section><h2>Outline</h2><div class="outline">${ol || '<p class="empty">No changes.</p>'}</div>
          <h2>Changelog</h2><div class="opts"><button class="btn" type="button" id="cpMd">Copy as Markdown</button><span id="cpOk" class="hint"></span></div><div class="log">${log}</div></section>
      </div>`;
  }
  function mapsHtml() {
    const out = [];
    for (const [cn, olds] of Object.entries(CM.old_states)) {
      const u = A.C[cn]; if (!u) continue;
      const cmap = CM.cmap[cn] || {}, smap = CM.smap[cn] || {};
      const recs = CM.changes.filter(r => r.comp === cn && r.kind === 'state');
      if (!recs.length) continue;
      // the rows worth drawing: changed states, their parents and their children
      const oldP = Object.fromEntries(olds.map(s => [s.name, s.parent])), newS = u.states.filter(s => s.diff !== 'remove');
      const newP = Object.fromEntries(newS.map(s => [s.name, s.parent]));
      const keepO = new Set(), keepN = new Set();
      const up = (P, set, x) => { while (x) { set.add(x); x = P[x]; } };
      for (const r of recs) {
        const o = Object.entries(smap).find(([, n]) => n === r.name)?.[0] || (oldP[r.name] !== undefined ? r.name : null);
        if (o && oldP[o] !== undefined) { up(oldP, keepO, o); (olds.find(s => s.name === o)?.children || []).forEach(k => keepO.add(k)); }
        if (newP[r.name] !== undefined) { up(newP, keepN, r.name); (newS.find(s => s.name === r.name)?.children || []).forEach(k => keepN.add(k)); }
        if (r.parent) { up(oldP, keepO, Object.entries(smap).find(([, n]) => n === r.parent)?.[0]); up(newP, keepN, r.parent); }
      }
      const rowsOf = (list, P, keep) => { const depth = n => { let d = 0, x = P[n]; while (x) { d++; x = P[x]; } return d; }; return list.filter(s => keep.has(s.name)).map(s => ({ name: s.name, d: depth(s.name) })); };
      const L = rowsOf(olds, oldP, keepO), Rr = rowsOf(newS, newP, keepN);
      const RH = 24, H = Math.max(L.length, Rr.length) * RH + 30, W = 560, xl = 10, xr = 330, bw = 200;
      const yl = Object.fromEntries(L.map((r, i) => [r.name, 26 + i * RH])), yr = Object.fromEntries(Rr.map((r, i) => [r.name, 26 + i * RH]));
      const targets = new Set(Object.values(cmap).flat());
      let s = `<text x="${xl}" y="14" class="m">${esc(CM.old.short)}</text><text x="${xr}" y="14" class="m">${esc(CM.new.short)}</text>`;
      for (const r of L) for (const n of cmap[r.name] || []) if (yr[n] != null) {
        const fan = (cmap[r.name] || []).length > 1, ren = smap[r.name] && smap[r.name] !== r.name && n === smap[r.name];
        const y1 = yl[r.name] + 8, y2 = yr[n] + 8;
        s += `<path d="M${xl + bw},${y1} C${xl + bw + 60},${y1} ${xr - 60},${y2} ${xr},${y2}" class="cm-l${fan ? ' fan' : ''}${ren ? ' ren' : ''}"/>`;
        if (ren) s += `<text x="${(xl + bw + xr) / 2}" y="${(y1 + y2) / 2 - 4}" text-anchor="middle" class="m">renamed</text>`;
      }
      for (const r of L) { const gone = !(cmap[r.name] || []).length; s += `<g data-sel="s:${esc(cn)}:${esc(smap[r.name] || r.name)}" class="cm-n${gone ? ' gone' : ''}"><rect x="${xl + r.d * 12}" y="${yl[r.name] - 6}" width="${bw - r.d * 12}" height="20" rx="5"/><text x="${xl + r.d * 12 + 8}" y="${yl[r.name] + 8}">${gone ? '− ' : ''}${esc(r.name)}</text></g>`; }
      for (const r of Rr) { const nw = !targets.has(r.name); s += `<g data-sel="s:${esc(cn)}:${esc(r.name)}" class="cm-n${nw ? ' new' : ''}"><rect x="${xr + r.d * 12}" y="${yr[r.name] - 6}" width="${bw - r.d * 12}" height="20" rx="5"/><text x="${xr + r.d * 12 + 8}" y="${yr[r.name] + 8}">${nw ? '+ ' : ''}${esc(r.name)}</text></g>`; }
      out.push(`<h3>${esc(cn)}</h3><svg class="sv cmap" viewBox="0 0 ${W} ${H}" width="${W}" style="max-width:100%;height:auto" role="img" aria-label="Old states of ${esc(cn)} and the new states that cover them">${s}</svg>`);
    }
    return out.join('') || '<p class="empty">No state was added, removed, renamed, moved or refined.</p>';
  }

  // ---------------------------------------------------------------- the Behaviour view
  function behaviourHtml() {
    const B = CM.behaviour, names = Object.keys(B);
    if (!names.length) return '<p class="empty">No script exists in both versions, so there is nothing to replay.</p>';
    if (!B[A.S.bscript]) A.S.bscript = names.find(n => B[n].first != null) || names[0];
    const b = B[A.S.bscript];
    const list = names.map(n => `<button type="button" class="sc${n === A.S.bscript ? ' on' : ''}" data-bscript="${esc(n)}"><b>${esc(n)}</b><span class="hint">${B[n].first == null ? (B[n].counts.mapped ? 'same once renamed or refined' : 'same') : `differs from input ${B[n].first}`}</span></button>`).join('');
    const side = x => x ? `${x.fired.length ? `<div class="fx">${x.fired.map(esc).join('<br>')}</div>` : '<div class="hint">nothing fired</div>'}${x.commands.length ? `<div class="cmd">${x.commands.map(c => '▸ ' + esc(c)).join('<br>')}</div>` : ''}${Object.keys(x.changed).length ? `<div class="wr">${Object.entries(x.changed).map(([k, v]) => esc(k + ' = ' + JSON.stringify(v))).join('<br>')}</div>` : ''}` : '';
    const hide = A.S.bsame === '1';
    const rows = b.rows.filter(r => !hide || r.verdict === 'differ' || r.verdict === 'error').map(r => `<tr class="v-${esc(r.verdict)}"><td><span class="hint">${r.input}</span> <code>${esc(r.text.length > 60 ? r.text.slice(0, 59) + '…' : r.text)}</code></td>
      <td>${r.verdict === 'error' ? esc(r.error.old || '') : side(r.old)}<div class="cfg">${esc((r.old || {}).config ? r.old.config.join(' · ') : '')}</div></td>
      <td>${r.verdict === 'error' ? esc(r.error.new || '') : side(r.new)}<div class="cfg">${esc((r.new || {}).config ? r.new.config.join(' · ') : '')}</div></td>
      <td><span class="vb vb-${esc(r.verdict)}">${{ same: 'same', mapped: 'same, renamed', differ: 'differs', error: 'cannot run' }[r.verdict]}</span>
      ${r.old && r.old.steps.length ? `<button class="btn sm" type="button" data-goto="old|${r.old.steps[0]}">before</button>` : ''}${r.new && r.new.steps.length ? `<button class="btn sm" type="button" data-goto="new|${r.new.steps[0]}">after</button>` : ''}</td></tr>`).join('');
    return `<div class="bh"><div class="scs">${list}</div><div style="min-width:0">
      <div class="opts"><label><input type="checkbox" id="bSame" ${hide ? 'checked' : ''}> only inputs where the versions differ</label><span>${b.counts.same} same · ${b.counts.mapped} same once renamed · ${b.counts.differ} differ${b.counts.error ? ' · ' + b.counts.error + ' cannot run' : ''}</span></div>
      <div style="overflow:auto"><table class="bt"><thead><tr><th>Input</th><th>${esc(CM.old.short)}</th><th>${esc(CM.new.short)}</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="hint">The script <b>${esc(A.S.bscript)}</b> replayed on both versions, input by input. A version may take more or fewer steps for one input (a timer that exists in only one of them), so inputs are lined up, not steps. "Same, renamed" means the same once old states are named as new ones and a refined state counts as the state it refines. The buttons open that step on the Chart.</p></div></div>`;
  }

  // ---------------------------------------------------------------- the Screens view
  let RO, RN;
  function frameAt(arr, i) { for (let k = Math.min(i, arr.length - 1); k >= 0; k--) if (arr[k]) return arr[k]; return null; }
  function screensHtml() {
    const S = CM.screens, names = Object.keys(S.runs);
    if (!names.length) return '<p class="empty">No script exists in both versions.</p>';
    if (!S.runs[A.S.sscript]) A.S.sscript = names[0];
    const run = S.runs[A.S.sscript];
    const pos = [0, ...run.inputs.map((x, k) => x.kind === 'expect' ? null : k + 1).filter(x => x != null)], n = pos.length - 1;
    const at = Math.max(0, Math.min(+A.S.sstep || 0, n)), i = pos[at];
    RO = RO || window.RCM_A2UI(S.old, S.wires.old);
    RN = RN || window.RCM_A2UI(S.new, S.wires.new);
    const root = A.M.graph.root, flick = A.S.sflick === 'old' || A.S.sflick === 'new';
    const lbl = i === 0 ? 'the start' : `after input ${i - 1}: <code>${esc((run.inputs[i - 1] || {}).text || '')}</code>`;
    const pane = (side, R) => `<div class="pane"><div class="hint">${side === 'old' ? 'Before' : 'After'}: ${esc(CM[side].short)}</div><div class="device" id="dev-${side}">${R(root, 'neutral', frameAt(run[side], i)) || '<span class="hint">no view</span>'}</div></div>`;
    const vn = CM.changes.filter(r => r.kind === 'view-node');
    return `<div class="opts"><label>Script <select id="scrSel">${names.map(x => `<option${x === A.S.sscript ? ' selected' : ''}>${esc(x)}</option>`).join('')}</select></label>
      <button class="btn" id="scrPrev" type="button" aria-label="Previous input">◀</button><input type="range" id="scrRange" min="0" max="${n}" value="${at}" aria-label="Input"><button class="btn" id="scrNext" type="button" aria-label="Next input">▶</button>
      <span>${lbl}</span>
      <span class="seg2"><button type="button" class="btn" data-sflick="" aria-pressed="${!flick}">Side by side</button><button type="button" class="btn" data-sflick="${A.S.sflick === 'old' ? 'new' : 'old'}" aria-pressed="${flick}">Flick${flick ? `: ${A.S.sflick === 'old' ? 'before' : 'after'}` : ''}</button></span></div>
      <div class="screens${flick ? ' one' : ''}">${flick ? pane(A.S.sflick, A.S.sflick === 'old' ? RO : RN) : pane('old', RO) + pane('new', RN)}</div>
      <p class="hint">Both versions' views drawn from the view-model each version had after the same input. Parts drawn differently are outlined. In Flick, press the button (or F) to swap versions in place.</p>
      ${vn.length ? `<h3>View nodes changed</h3><ul class="cl">${vn.map(r => `<li><span class="om">${OPM[r.op] || '~'}</span>${esc(r.text)}</li>`).join('')}</ul>` : '<p class="hint">No view file changed.</p>'}`;
  }
  function markScreens() {
    const a = document.getElementById('dev-old'), b = document.getElementById('dev-new');
    if (!a || !b) return;
    const own = el => { const c = el.cloneNode(false); return c.outerHTML + [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(''); };
    const ia = new Map([...a.querySelectorAll('[data-vid]')].map(e => [e.dataset.vid, e])), ib = new Map([...b.querySelectorAll('[data-vid]')].map(e => [e.dataset.vid, e]));
    for (const [k, e] of ia) if (!ib.has(k) || own(e) !== own(ib.get(k))) e.classList.add('a2-diff');
    for (const [k, e] of ib) if (!ia.has(k) || own(e) !== own(ia.get(k))) e.classList.add('a2-diff');
  }

  // ---------------------------------------------------------------- morph (Chart)
  // The old version is drawn with its own layout (CM.old_graph, named as in the union so that a part
  // has one key in both), its removed parts fade, then the new version's layout replaces it and every
  // part that exists in both slides from its old place to its new one (FLIP), and added parts fade in.
  let morphing = false;
  const prep = c => { c._st = Object.fromEntries(c.states.map(s => [s.name, s])); c._ev = Object.fromEntries(c.events.map(e => [e.name, e])); c._fn = Object.fromEntries(c.functions.map(f => [f.name, f])); return c; };
  function rectsOf(chart, z) {
    const R = new Map();
    chart.querySelectorAll('[data-k]').forEach(e => { if (e.offsetParent === null || R.has(e.dataset.k)) return; const r = e.getBoundingClientRect(); R.set(e.dataset.k, { x: r.left / z, y: r.top / z }); });
    return R;
  }
  async function morph() {
    if (morphing) return;
    morphing = true;
    const wait = ms => new Promise(r => setTimeout(r, ms));
    const frame = () => new Promise(r => requestAnimationFrame(() => r()));
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    A.S.view = 'chart';
    // 1. the old version, in its own layout
    const saved = { ...A.C };
    for (const cn of Object.keys(A.C)) if (!CM.old_graph.components[cn]) delete A.C[cn];
    for (const [cn, c] of Object.entries(CM.old_graph.components)) A.C[cn] = prep(JSON.parse(JSON.stringify(c)));
    A.S.mode = 'before'; A.S.compact = '1';
    try { A.render(); } finally { for (const cn of Object.keys(A.C)) delete A.C[cn]; Object.assign(A.C, saved); }
    await frame();
    let chart = document.getElementById('chart');
    if (!chart) { morphing = false; return; }
    document.getElementById('ov').style.opacity = '0';
    const zf = ch => ch.getBoundingClientRect().width / (ch.offsetWidth || 1) || 1;
    if (!reduce) await wait(350);
    const going = chart.querySelectorAll('.df-del,.df-was');
    going.forEach(e => { e.style.transition = 'opacity .45s'; e.style.opacity = '0'; });
    if (!reduce) await wait(550);
    const R0 = rectsOf(chart, zf(chart));
    // 2. the new version: start every shared part at its old place
    A.S.mode = 'after';
    A.render();
    chart = document.getElementById('chart');
    const ov = document.getElementById('ov'); ov.style.opacity = '0';
    const z = zf(chart), R1 = rectsOf(chart, z);
    const els = [...chart.querySelectorAll('[data-k]')].filter(e => e.offsetParent !== null);
    const delta = new Map();
    for (const e of els) {
      const a = R0.get(e.dataset.k), b = R1.get(e.dataset.k);
      if (a && b) delta.set(e, { x: a.x - b.x, y: a.y - b.y });
      else { e.style.transition = 'none'; e.style.opacity = '0'; }
    }
    for (const e of els) {
      const d = delta.get(e); if (!d) continue;
      let p = e.parentElement && e.parentElement.closest('[data-k]');
      while (p && !delta.has(p)) p = p.parentElement && p.parentElement.closest('[data-k]');
      const pd = p ? delta.get(p) : { x: 0, y: 0 };
      const dx = d.x - pd.x, dy = d.y - pd.y;
      if (Math.abs(dx) < .5 && Math.abs(dy) < .5) continue;
      e.style.transition = 'none';
      e.style.transform = `translate(${dx}px,${dy}px)`;
    }
    chart.offsetWidth;                               // apply the old places before animating
    for (const e of els) if (e.style.transform) { e.style.transition = reduce ? 'none' : 'transform .9s cubic-bezier(.2,.7,.2,1)'; e.style.transform = ''; }
    if (!reduce) await wait(950);
    // 3. added parts fade in, then the arrows come back
    for (const e of els) if (!delta.has(e)) { e.style.transition = reduce ? 'none' : 'opacity .5s'; e.style.opacity = ''; }
    if (!reduce) await wait(550);
    for (const e of els) { e.style.transition = ''; e.style.transform = ''; e.style.opacity = ''; }
    ov.style.opacity = '';
    morphing = false;
    A.render();
  }

  // in Before, a renamed part shows its old name
  function oldNames(v) {
    if (mode() !== 'before') return;
    v.querySelectorAll('[data-k],[data-sel]').forEach(el => {
      const r = (BYKEY[el.dataset.k || el.dataset.sel] || []).find(x => x.op === 'rename');
      if (!r) return;
      const host = el.querySelector(':scope > .lbl') || el;
      for (const n of host.childNodes) if (n.nodeType === 3 && n.textContent.trim() === r.new) { n.textContent = n.textContent.replace(r.new, r.old); break; }
    });
  }

  // ---------------------------------------------------------------- the extension
  return {
    keys: ['mode', 'compact', 'bscript', 'bsame', 'sscript', 'sstep', 'sflick'],
    views: [['changes', 'Changes'], ['behaviour', 'Behaviour'], ['screens', 'Screens']],
    lens: [['changed', 'Changed']],
    init(api) {
      A = api;
      CM = A.M.compare;
      ST = CM.status;
      BYKEY = {}; WASOF = {};
      for (const r of CM.changes) {
        if (r.key) (BYKEY[r.key] = BYKEY[r.key] || []).push(r);
        if (r.was) { WASOF[r.key] = r.was; (BYKEY[r.was] = BYKEY[r.was] || []).push(r); }
      }
      if (!location.hash) { A.S.sel = 'kind:changed'; A.S.mode = 'diff'; }
      A.S.mode = A.S.mode || 'diff';
      document.addEventListener('click', e => {
        const m = e.target.closest('[data-mode]');
        if (m) { setMode(m.dataset.mode, false); return; }
        if (e.target.closest('#morph')) { morph(); return; }
        const bs = e.target.closest('[data-bscript]');
        if (bs) { A.S.bscript = bs.dataset.bscript; A.render(); return; }
        const g = e.target.closest('[data-goto]');
        if (g) {
          const [ver, step] = g.dataset.goto.split('|');
          const ti = (A.M.traces || []).findIndex(t => t.script === A.S.bscript && t.version === ver);
          if (ti >= 0) { A.S.trace = ti; A.S.step = Math.max(0, A.M.traces[ti].steps.findIndex(s => s.step === +step)); A.S.view = 'chart'; A.S.mode = ver === 'old' ? 'before' : 'after'; A.S.compact = ''; A.render(); }
          return;
        }
        const sf = e.target.closest('[data-sflick]');
        if (sf) { A.S.sflick = sf.dataset.sflick; A.render(); return; }
        if (e.target.id === 'scrPrev' || e.target.id === 'scrNext') { A.S.sstep = String(Math.max(0, (+A.S.sstep || 0) + (e.target.id === 'scrNext' ? 1 : -1))); A.render(); return; }
        if (e.target.id === 'cpMd') {
          navigator.clipboard.writeText(`# ${A.M.title}\n\n${A.M.subtitle}\n\n${CM.changelog}`).then(() => { const o = document.getElementById('cpOk'); if (o) o.textContent = 'Copied.'; }, () => {});
        }
      }, true);
      document.addEventListener('change', e => {
        if (e.target.id === 'bSame') { A.S.bsame = e.target.checked ? '1' : ''; A.render(); }
        if (e.target.id === 'scrSel') { A.S.sscript = e.target.value; A.S.sstep = '0'; A.render(); }
      });
      document.addEventListener('input', e => { if (e.target.id === 'scrRange') { A.S.sstep = e.target.value; A.render(); } });
      document.addEventListener('keydown', e => {
        if (e.target.matches('input,select,textarea')) return;
        if (A.S.view === 'screens' && (e.key === 'f' || e.key === 'F') && A.S.sflick) { A.S.sflick = A.S.sflick === 'old' ? 'new' : 'old'; A.render(); }
        else if (e.key === 'b' || e.key === 'B') setMode('before', false);
        else if (e.key === 'a' || e.key === 'A') setMode('after', false);
        else if (e.key === 'd' || e.key === 'D') setMode('diff', false);
      });
    },
    draw: { changes: changesHtml, behaviour: behaviourHtml, screens: screensHtml },
    lit(sel) {
      if (sel !== 'kind:changed') return null;
      const L = new Set();
      // what changed, what the changed transitions touch, and the transitions that use a changed
      // function, field, event or port (a changed state's own transitions are listed when they changed)
      for (const k of Object.keys(ST)) {
        L.add(k);
        const kd = A.kindOf(k);
        if (kd === 't' && A.T[k]) A.ENDS[k].forEach(x => L.add(x));
        else if (kd !== 's' && kd !== 'c' && ST[k] !== 'add') for (const tk of A.BY.get(k) || []) { L.add(tk); A.ENDS[tk].forEach(x => L.add(x)); }
      }
      return L;
    },
    after(v) {
      const b = document.body;
      b.classList.add('cmp');
      for (const m of ['before', 'diff', 'after']) b.classList.toggle('cmp-' + m, mode() === m);
      b.classList.toggle('cmp-compact', A.S.compact === '1');
      v.querySelectorAll('[data-k],[data-sel]').forEach(el => {
        if (el.tagName === 'TD') return;
        const c = cls(el.dataset.k || el.dataset.sel);
        el.classList.remove(...DF);
        if (c) el.classList.add(...c.split(' '));
      });
      v.querySelectorAll('tr').forEach(tr => { const th = tr.querySelector('th.sn'); if (th) for (const c of ['df-add', 'df-del']) tr.classList.toggle(c + '-row', th.classList.contains(c)); });
      const ext = document.getElementById('ext');
      const s = CM.summary;
      ext.innerHTML = `<span class="seg2" role="group" aria-label="Version">${[['before', 'Before'], ['diff', 'Diff'], ['after', 'After']].map(([k, l]) => `<button type="button" class="btn" data-mode="${k}" aria-pressed="${mode() === k && A.S.compact !== '1'}">${l}</button>`).join('')}</span>${A.S.view === 'chart' ? `<button type="button" class="btn" id="morph" title="Play the change">▶ Morph</button>` : ''}<span class="verdict sm vd-${esc(s.verdict)}" title="${esc(CM.old.label)} → ${esc(CM.new.label)}">${esc(s.verdict)} · ${s.changes} changes</span>`;
      if (A.S.view === 'screens') markScreens();
      oldNames(v);
    },
    overlay(svg) {
      svg.querySelectorAll('[data-t]').forEach(el => { const c = cls(el.dataset.t); el.classList.remove(...DF); if (c) el.classList.add(...c.split(' ')); });
    },
    inspect(k) {
      const rs = (BYKEY[k] || []);
      if (!rs.length) return '';
      return `<div class="dfi"><h3>In this version</h3>${rs.map(r => `<div class="dfr"><span class="om">${OPM[r.op] || '~'}</span>${esc(r.text)}${r.verdict ? ` <span class="vd vd-${esc(r.verdict)}">${esc(r.verdict)}</span>` : ''}
        ${typeof r.old === 'string' || typeof r.new === 'string' ? `<dl>${r.old != null ? `<dt>Before</dt><dd>${esc(typeof r.old === 'string' ? r.old : JSON.stringify(r.old))}</dd>` : ''}${r.new != null ? `<dt>After</dt><dd>${esc(typeof r.new === 'string' ? r.new : JSON.stringify(r.new))}</dd>` : ''}</dl>` : ''}
        ${r.kind === 'function' && r.old && r.new ? ['cel', 'contract', 'native'].filter(a => (r.old[a] || '') !== (r.new[a] || '')).map(a => `<div class="hint">${a} before</div><pre>${esc(r.old[a] || '—')}</pre><div class="hint">${a} after</div><pre>${esc(r.new[a] || '—')}</pre>`).join('') : ''}</div>`).join('')}</div>`;
    },
  };
})();
