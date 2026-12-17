# Integration: what to add to the shared files

The platformer has no ports, so there is no simulator and no `--sim`.

## `index.html`

1. Play links, at the end of `<div class="demos">` in the hero (after the kitchen timers):

```html
<a href="https://j-brent.github.io/gui-component-model/platformer-cpp/platformer_app.html">Play the platformer: C++ + QML</a><a href="https://j-brent.github.io/gui-component-model/platformer-egui/">Play the platformer: Rust + egui</a>
```

2. The section, after the kitchen section and its `<style>`:

```html
<section id="platformer"><div class="wrap md" data-md="content/20-platformer.md"></div></section>
<style>#platformer .md p img{width:min(260px,30%);border-radius:10px;margin:0 8px 8px 0;vertical-align:top}</style>
```

3. The tab entry, in the `targets` group of the tab list, after `['kitchen','Replicate: kitchen timers']`:

```js
['platformer','A platformer: continuous time']
```

(The Views tab's JavaScript renderer does not know `Stage` or `Embed`; do not add platformer
replays to that tab unless the renderer learns them.)

## `.github/workflows/pages.yml`

Append to `APPS`:

```
platformer:
```

so the line reads `APPS: "mastermind: hmi:--sim=specs/hmi/sim.yaml blackjack: watch:--sim=specs/watch/sim.yaml kitchen: platformer:"`.

## `tools/regen.sh`

- Add `platformer/platformer platformer/enemy` to the list of the first `for s in ...` loop (contracts).
- After the kitchen `expand` line:

```sh
python3 -m rcm expand specs/platformer/platformer.yaml neutral specs/platformer/views/neutral.expanded.json
```

- Add `platformer` to `for app in mastermind blackjack kitchen; do` (gen-qml, gen-cpp, gen-egui with no `--sim`).

## `tests/test_qml_replays.py`

Add to `APPS`:

```python
"platformer-qml": "platformer"
```

## `content/05-next.md`

Under a new heading for this round (or the round's existing heading):

```markdown
1. **A platformer** (chapter *A platformer*): continuous time as a 50 ms clock region whose action is
   the physics, player modes as states, enemies as Replicate, all arithmetic in integer sub-pixels.
   It runs on all three targets; steps per second are measured in the chapter.
2. **`Stage`**, a new built-in view component: an area whose children are placed at their own `x`, `y`.
```

In *Next steps*, item 2: remove "platformer" from the list of remaining programs.

## Already done in this branch (easy merges)

- `tests/test_cpp_target.py`: `APPS["platformer"]` and the usage line.
- `tests/test_rust_target.py`: `"platformer"` in `APPS` and the usage line.
