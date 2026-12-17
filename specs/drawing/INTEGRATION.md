# Integrating the drawing app into the shared files

The branch `prog/drawing` does not edit these files. Add exactly the following.

## `index.html`

1. Play links: append to the `<div class="demos">` line (line 57 on `main`), after the kitchen links:

```html
<a href="https://j-brent.github.io/gui-component-model/drawing-cpp/drawing_app.html">Play the drawing app: C++ + QML</a><a href="https://j-brent.github.io/gui-component-model/drawing-egui/">Play the drawing app: Rust + egui</a>
```

2. Section: after the kitchen section (lines 153–154 on `main`):

```html
<section id="drawing"><div class="wrap md" data-md="content/18-drawing.md"></div></section>
<style>#drawing .md p img{width:min(240px,30%);border-radius:10px;margin:0 8px 8px 0;vertical-align:top}</style>
```

3. Tab entry: in the `Targets` tab's `secs` list (line 226 on `main`), after `['kitchen','Replicate: kitchen timers']`:

```js
['drawing','The drawing app']
```

4. Optional, only if drawing previews are added to the Views tab: the small renderer in
   `index.html` (`switch(c.component)`, around line 341) needs a `Canvas` case. Without it a
   Canvas is drawn as nothing (`default: return ''`). A case that draws it as SVG:

```js
case 'Canvas':{const sh=c.shapes||{},items=res(sh.path,sc)||[],g=(k,d,it)=>sh[k]==null?d:val(sh[k],it);
  const w=+val(c.width,sc)||400,h=+val(c.height,sc)||300;
  const body=items.map(it=>{const x=+g('x',0,it),y=+g('y',0,it),sw=+g('w',0,it),shh=+g('h',0,it),lw=+g('strokeWidth',1,it);
    const st=`fill="${esc(paint(g('fill','#fff',it)))}" stroke="${esc(paint(g('stroke','#1a1a1a',it)))}" stroke-width="${lw}"`;
    return g('kind','rect',it)==='ellipse'?`<ellipse cx="${x+sw/2}" cy="${y+shh/2}" rx="${Math.max(0,(sw-lw)/2)}" ry="${Math.max(0,(shh-lw)/2)}" ${st}/>`
      :`<rect x="${x+lw/2}" y="${y+lw/2}" width="${Math.max(0,sw-lw)}" height="${Math.max(0,shh-lw)}" ${st}/>`}).join('');
  return `<svg width="${w}" height="${h}" style="background:${esc(paint(val(c.background,sc)||'#fff'))};border:1px solid #d9cfe0">${body}</svg>`}
```

## `.github/workflows/pages.yml`

The `APPS` line becomes (append ` drawing:`):

```yaml
  APPS: "mastermind: hmi:--sim=specs/hmi/sim.yaml blackjack: watch:--sim=specs/watch/sim.yaml kitchen: drawing:"
```

The QML uses only `QtQuick`, `QtQuick.Controls` and `QtQuick.Layouts` (no `QtQuick.Shapes`), so
the WebAssembly build needs no extra Qt module.

## `tools/regen.sh`

- Add `drawing/drawing` to the list in the first `for s in …` loop (view contracts).
- After the kitchen `expand` line:

```sh
python3 -m rcm expand specs/drawing/drawing.yaml neutral specs/drawing/views/neutral.expanded.json
```

- Add `drawing` to `for app in mastermind blackjack kitchen; do` (so: `mastermind blackjack kitchen drawing`).

## `tests/test_qml_replays.py`

Add to `APPS`:

```python
"drawing-qml": "drawing"
```

## `content/05-next.md`

Under the newest "Done in round …" heading (or a new one), add:

```markdown
1. **The drawing app** (rectangles and ellipses, select, move, z-order, undo and redo) on all three targets, with a new built-in view component, **`Canvas`**: positioned shapes and the pointer as events (chapter *The drawing app*).
```

In "Next steps", item 2: remove "drawing app" from the list of remaining programs, and item 1 may add
"and the drawing decisions (chapter *The drawing app*)".

## Suggested, not required: `content/08b-view-components.md`

The list of built-in view components ("`Text`, `Row`, `Column`, `List`, `Button`, `Box` and
`Embed`") could add `Canvas`, and the table of additions could get the row:

```markdown
| `Canvas` | Positioned rectangles and ellipses from a list (bindings read from each item), and the pointer as `press`, `move` (while down) and `release` events with `{x, y}` |
```
