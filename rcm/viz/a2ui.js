/* A small renderer of neutral (A2UI-shaped) views, for pages that show a screen from a recorded
   view-model (the Screens view of the compare page). It draws every built-in view component:
   Column, Row, List, Text, Box, Button, Embed, TextField, Canvas, Stage. Views must be expanded
   (python3 -m rcm expand): user-defined view components are not resolved here.

   window.RCM_A2UI(views, wires) -> render(comp, viewName, vm) -> HTML
     views  {Component: {viewName: expanded view}}
     wires  {Component: [{state, component, replicate}]}   which component a state holds (Embed)
   Every drawn element carries data-vid="<Component>/<node id>", so two renderings can be compared. */
window.RCM_A2UI = function (views, wires) {
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const COL = { red: '#e5484d', green: '#3dbb6b', blue: '#3e7bfa', yellow: '#f5c84c', white: '#ffffff', black: '#1a1a1a' };
  const paint = v => { v = String(v ?? ''); return v.startsWith('#') ? v : (COL[v] || 'transparent'); };
  const walk = (o, p) => p.split('/').filter(Boolean).reduce((a, k) => a == null ? a : a[k], o);
  const childComp = (comp, state) => ((wires[comp] || []).find(w => w.state === state) || {}).component;

  function render(comp, viewName, vm, stage) {
    const view = (views[comp] || {})[viewName || 'neutral'] || Object.values(views[comp] || {})[0];
    if (!view || !vm) return '';
    const N = Object.fromEntries(view.components.map(c => [c.id, c]));
    const res = (p, sc) => p === '' ? sc : p.startsWith('/') ? walk(vm, p) : walk(sc, p);
    const val = (x, sc) => {
      if (!(x && typeof x === 'object' && '@path' in x)) return x;
      const v = res(x['@path'], sc);
      if (!x.map) return v;
      const r = x.map[String(v)];
      return r !== undefined ? r : ('else' in x ? x.else : v);
    };
    const fmt = (f, sc) => f.replace(/\$\{([^}:]+)(?::0(\d))?\}/g, (_, p, w) => String(res(p, sc) ?? '').padStart(+w || 0, '0'));
    const px = (v, sc) => v == null ? '' : `${+val(v, sc)}px`;
    const id = c => `data-vid="${esc(comp + '/' + c.id)}"`;
    const place = (c, sc) => c.x != null || c.y != null ? `position:absolute;left:${+val(c.x, sc) || 0}px;top:${+val(c.y, sc) || 0}px;` : '';

    function node(nid, sc, inStage) {
      const c = N[nid];
      if (!c) return '';
      if ('visible' in c && !val(c.visible, sc)) return '';
      const kids = st => {
        const ch = c.children;
        if (!ch) return '';
        if (Array.isArray(ch)) return ch.map(k => node(k, sc, st)).join('');
        const items = res(ch.path, sc) || [];
        return items.length ? items.map(it => node(ch.componentId, it, st)).join('') : (c.placeholder ? `<span class="a2-ph">${esc(c.placeholder)}</span>` : '');
      };
      const pos = inStage ? place(c, sc) : '';
      switch (c.component) {
        case 'Column': return `<div class="a2-col" ${id(c)} style="${pos}${c.align ? `align-items:${c.align === 'center' ? 'center' : c.align === 'end' ? 'flex-end' : 'flex-start'}` : ''}">${kids(inStage)}</div>`;
        case 'Row': return `<div class="a2-row" ${id(c)} style="${pos}${c.gap != null ? `gap:${+c.gap}px;` : ''}${c.justify ? `justify-content:${c.justify === 'spaceBetween' ? 'space-between' : c.justify === 'end' ? 'flex-end' : c.justify}` : ''}">${kids(inStage)}</div>`;
        case 'List': return inStage ? kids(true) : `<div class="a2-list" ${id(c)}>${kids(false)}</div>`;
        case 'Text': {
          const t = c.formatString ? fmt(c.formatString, sc) : String(val(c.text, sc) ?? '');
          const st = (c.color ? `color:${esc(paint(val(c.color, sc)))};` : '') + pos;
          const tag = c.variant === 'h1' || c.variant === 'h2' ? 'b class="a2-h2"' : c.variant === 'h3' ? 'b class="a2-h3"' : c.variant === 'caption' ? 'span class="a2-cap"' : 'span';
          return `<${tag} ${id(c)} style="${st}">${esc(t)}</${tag.split(' ')[0]}>`;
        }
        case 'Box': {
          const fixed = c.width != null && c.height != null;
          const st = [pos, c.fill && `background:${paint(val(c.fill, sc))}`, c.border && `border:2px solid ${paint(val(c.border, sc))}`,
            `border-radius:${px(c.radius, sc) || 0}`, c.width != null && `width:${px(c.width, sc)}`, c.height != null && `height:${px(c.height, sc)}`,
            fixed ? 'padding:0;justify-content:center;flex:none' : 'padding:8px 10px'].filter(Boolean).join(';');
          return `<div class="a2-col a2-box" ${id(c)} style="${esc(st)}">${kids(false)}</div>`;
        }
        case 'Button': {
          const ok = (c.checks || []).every(k => val(k, sc));
          return `<button type="button" class="a2-btn" ${id(c)} style="${pos}" ${ok ? '' : 'disabled'} tabindex="-1">${node(c.child, sc)}</button>`;
        }
        case 'TextField': {
          const t = String(val(c.text, sc) ?? '');
          return c.textFieldType === 'longText' ? `<textarea class="a2-tf" ${id(c)} readonly tabindex="-1">${esc(t)}</textarea>` : `<input class="a2-tf" ${id(c)} readonly tabindex="-1" value="${esc(t)}">`;
        }
        case 'Canvas': {
          const W = +c.width || 300, H = +c.height || 200, sh = c.shapes || {};
          const items = res(sh.path, sc) || [];
          const shapes = items.map(it => {
            const g = k => val(sh[k], it), x = +g('x') || 0, y = +g('y') || 0, w = +g('w') || 0, h = +g('h') || 0;
            const style = `fill="${esc(paint(g('fill')) || 'none')}" stroke="${esc(paint(g('stroke')))}" stroke-width="${+g('strokeWidth') || 1}"`;
            return g('kind') === 'ellipse' ? `<ellipse cx="${x + w / 2}" cy="${y + h / 2}" rx="${Math.abs(w / 2)}" ry="${Math.abs(h / 2)}" ${style}/>` : `<rect x="${Math.min(x, x + w)}" y="${Math.min(y, y + h)}" width="${Math.abs(w)}" height="${Math.abs(h)}" ${style}/>`;
          }).join('');
          return `<svg class="a2-canvas" ${id(c)} viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" style="background:${esc(paint(c.background || '#fff'))}">${shapes}</svg>`;
        }
        case 'Stage': {
          const W = +val(c.width, sc) || 300, H = +val(c.height, sc) || 200;
          return `<div class="a2-stage" ${id(c)} style="width:${W}px;height:${H}px;${c.fill ? `background:${esc(paint(c.fill))}` : ''}">${kids(true)}</div>`;
        }
        case 'Embed': {
          const cc = childComp(comp, c.state), cvm = (vm.children || {})[c.state];
          if (!cc || cvm == null) return '';
          const one = x => render(cc, c.view, x, inStage);
          return `<div class="a2-embed" ${id(c)}${inStage ? ' style="display:contents"' : ''}>${Array.isArray(cvm) ? cvm.map(x => one(x.vm)).join('') : one(cvm)}</div>`;
        }
        default: return '';
      }
    }
    return node(view.root, null, !!stage);
  }
  return render;
};
