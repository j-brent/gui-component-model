# Integrating the image app into the shared files

The branch `prog/image` adds `specs/image/`, `apps/image-{qml,cpp,egui}/`, `content/19-image.md`
and `docs/screens/image-qml-*.png`. It edits `tests/test_cpp_target.py` and
`tests/test_rust_target.py` (one APPS entry each). It changes nothing in `rcm/`.
The shared files below need these additions.

## index.html

1. The Play links: append to the `<div class="demos">` line (line 57 on `main`), after the
   kitchen timers' links:

```html
<a href="https://j-brent.github.io/gui-component-model/image-cpp/image_app.html">Play the image app: C++ + QML</a><a href="https://j-brent.github.io/gui-component-model/image-egui/">Play the image app: Rust + egui</a>
```

2. The section: after the kitchen section (line 153–154 on `main`):

```html
<section id="image"><div class="wrap md" data-md="content/19-image.md"></div></section>
<style>#image .md p img{width:min(240px,30%);border-radius:10px;margin:0 8px 8px 0;vertical-align:top}</style>
```

   The live screenshot (`image-qml-live.png`, 800 × 680) is wider. If the rule above makes it too
   small, give it its own rule:
   `#image .md p img[src$="live.png"]{width:min(560px,100%)}`

3. The tab entry: in the `targets` tab's `secs` list (line 226 on `main`), after
   `['kitchen','Replicate: kitchen timers']`:

```js
['image','Latest wins: image app']
```

## .github/workflows/pages.yml

Add the app with its simulator to `APPS`:

```yaml
  APPS: "mastermind: hmi:--sim=specs/hmi/sim.yaml blackjack: watch:--sim=specs/watch/sim.yaml kitchen: image:--sim=specs/image/sim.yaml"
```

## tools/regen.sh

- Add `image/image image/sim` to the list of the first `for` loop (the contracts).
- After the kitchen's `expand` line:

```sh
python3 -m rcm expand specs/image/image.yaml neutral specs/image/views/neutral.expanded.json
```

- After the watch's loop:

```sh
for gen in qml cpp egui; do
    python3 -m rcm gen-$gen specs/image/image.yaml neutral apps/image-$gen --sim specs/image/sim.yaml
done
```

## tests/test_qml_replays.py

Add to `APPS`:

```python
"image-qml": "image"
```

## content/05-next.md

Under a heading for this round (for example `# Done in round thirteen`), add:

```markdown
1. **The image app** (chapter *Latest wins: an image app*): a worker on a port with in-flight
   state, cancel and latest wins, before/after compare and export, on all three targets and on
   the Pages site, with a simulated file dialog, disk and worker. No engine changes were needed.
```

In *Next steps*, item 2: remove "image processing" from the list of remaining programs. Item 1 may add:
"and the image app decisions (chapter *Latest wins: an image app*)".

## Live test (optional)

`tests/test_live_sim.py` already works for this app without changes:

```sh
python3 tests/test_live_sim.py --app image ref qml cpp /tmp/image-build rust
```
