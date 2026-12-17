# Engine and notation changes made for the platformer

Two changes. Both are small and additive: every other app's generated files are byte for byte the
same after `sh tools/regen.sh`.

## 1. New built-in view component `Stage` (positioned children)

**What.** `Stage` is an area of fixed size (`width`, `height`, optional `fill`). Its children are not
laid out: each is placed at its own `x`, `y` (pixels from the Stage's top-left corner, literal or
bound). A `List` that is a child of a Stage is a layer: each of its items is placed by its own
`x`, `y`. An `Embed` in a Stage draws each child view where the root of that view places itself
(the Enemy view's root has `x`, `y` bound to its props). `x` and `y` count only there.

**Why.** No existing view component could draw boxes at computed positions; Row, Column and Box
always lay their children out.

**Files.**

| File | Change |
|---|---|
| `rcm/view.py` | `Stage` in `CATALOG`; the validator checks a Stage's `width`/`height` and that `x`/`y` are numbers or bindings |
| `rcm/gen_qml.py` (used by the Python + QML and the C++ + QML targets) | `Stage` → a clipped `Rectangle` with an implicit size; `x:`/`y:` on any element that has them (`?? 0` while the view-model is empty); in a Stage, a `List` becomes an `Item` with a `Repeater`, and an `Embed` of a replicating state an `Item` with a `Repeater` (no `ColumnLayout`); `node`/`children` take `staged` |
| `rcm/gen_egui.py` | `Stage` → `ui::stage(...)`; an element with `x`/`y` is wrapped in `ui::place(...)` (new method `placed`) |
| `rcm/hosts/rust/src/ui.rs` | `stage()` allocates the area, paints it, clips, and keeps its corner in the egui context while its children are drawn; `place()` draws a child at corner + (x, y) without moving the cursor |

**Not done.** The JavaScript view renderer of the Views tab in `index.html` (shared file) does not
know `Stage` or `Embed`; it is only needed if a platformer replay is added to that tab. A user-defined
view component cannot take `x`/`y` at its use yet (they are not inputs).

## 2. Rust generator: the item type of a replicating state is a payload type

**What.** `EguiApp.payload_types()` now also collects the item message of every replicating state
and the `item` input of functions.

**Why.** A `replicate: {props: fn}` passes the list item (`EnemyItem`) to a props function. In the
kitchen the item type was also the child's props type, so it was collected by chance; here it is not,
and the generated `spec.rs` did not compile (`as_EnemyItem` missing).

**File.** `rcm/gen_egui.py`.

## Tests re-run

- `python3 -m rcm all`: 33 scripts, all match (28 before + 5 platformer).
- `python3 tests/test_rules.py`: all ok, including the platformer's contract (439 view-models).
- `sh tools/regen.sh`: no generated file of another app changed (checked with `git status`).
- `QT_QPA_PLATFORM=offscreen python3 tests/test_qml_replays.py`: see the chapter's conformance table.
- `python3 tests/test_rust_target.py all`, after rebuilding every egui app against the changed `ui.rs`.
- C++: only `apps/platformer-cpp` was built and tested; the other C++ apps' generated sources are
  unchanged and `rcm/hosts/cpp` was not touched.
- `cargo test --release` in `rcm/hosts/rust`: not needed for the engine (no change to `engine.rs`);
  `ui.rs` is behind the `egui` feature and compiled with every app.
