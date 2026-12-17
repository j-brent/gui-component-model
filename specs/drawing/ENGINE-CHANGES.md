# Engine changes made for the drawing app

All changes are additions. Every other app's generated files are byte-identical after
`sh tools/regen.sh` (checked with `git status`: no change outside `apps/drawing-*`).

## 1. A new built-in view component: `Canvas`

**What.** Draws a list of positioned rectangles and ellipses, bottom to top, clipped to its box,
and sends the pointer as events:

| Key | Meaning |
|---|---|
| `width`, `height`, `background` | Its size in pixels and its colour (value or binding) |
| `shapes` | `{path, kind, x, y, w, h, fill, stroke, strokeWidth}`: `path` names a list; the other keys are values or bindings read from each item (as in a `List` template). `kind` `"ellipse"` draws an ellipse in the box, anything else a rectangle. |
| `press`, `move`, `release` | `{"event": {"name": …}}`, without a context. The payload is `{x, y}` in canvas pixels, rounded. `move` is sent only while the pointer is down; `release` also when the grab is lost. |

**Why.** No existing view component can place shapes at positions or report the pointer. The
sketch's first lesson says exactly this: "the view vocabulary needs one primitive for
custom-painted elements". `Canvas` is general: any program with positioned items (a diagram
editor, a board game, a map) can use it.

**Files.**

| File | Change |
|---|---|
| `rcm/view.py` | `Canvas` in `CATALOG`; `validate_view` checks the list path, the shape bindings against the item type, unknown shape keys, that each event exists, has no context and has int fields `x`, `y`; and that `shapes`, `press`, `move` appear only on a Canvas. |
| `rcm/gen_qml.py` (Python + QML and C++ + QML) | `QmlGen.canvas()`: a `Rectangle` with a `Repeater` of shapes and a `MouseArea` (`preventStealing`, so the `ScrollView` does not take the drag). An ellipse is a circle `Rectangle` stretched by a `Scale` (no `QtQuick.Shapes`, which the WebAssembly build would have to link). The click map gets one entry per event with context `"pointer"` and `pointer: press/move/release`. |
| `rcm/gen_egui.py` | A `Canvas` branch: builds `ui::CanvasShape`s from the items and calls `ui::canvas`; its three events go into `BUTTONS` with `top_level: false`. |
| `rcm/hosts/rust/src/ui.rs` | `CanvasShape` and `canvas()`: painter-drawn shapes (an ellipse is a 64-sided polygon) and the pointer from `ui.input` (down on the canvas, moves while down, up anywhere). |

## 2. Replays drive a Canvas

| File | Change |
|---|---|
| `rcm/hosts/qt_host.py` | `_hit` matches a click-map entry with context `"pointer"` for any payload; `_activate` sets the canvas's `poke` property `{phase, x, y, n}`, which calls the same `pointer(phase, x, y)` the `MouseArea` calls. |
| `rcm/hosts/cpp/host.cpp` | The same in `findHit` and `activate`. |
| Rust | No change: `replay` already sends the step's payload for a button with `top_level: false`. |

## 3. Whole numbers from QML (Python host)

**What.** `Bridge.send` and `Bridge.sendTo` in `rcm/hosts/qt_host.py` turn a top-level payload
value that is a whole-number float into an int.
**Why.** JavaScript has only doubles: the canvas's `Math.round(x)` arrived as `60.0`, and the
trace recorded `60.0` where the golden has `60`. The C++ host needs no change (Qt writes `60.0`
as `60` in JSON). No existing app sends floats from QML, and their traces are unchanged.

## 4. Tests

- `tests/test_rules.py`: five new checks for the Canvas view errors (section 7a).
- `tests/test_cpp_target.py`, `tests/test_rust_target.py`: `drawing` added to the APPS tables.

## Tests re-run after the changes

| Test | Result |
|---|---|
| `python3 -m rcm all` | all scripts of all specs match their goldens |
| `python3 tests/test_rules.py` | all ok |
| `QT_QPA_PLATFORM=offscreen python3 tests/test_qml_replays.py` | 30/30 ok (every other app, Python host changed) |
| drawing QML replays (`apps/drawing-qml/main.py --replay`) | 6/6 |
| `tests/test_cpp_target.py` for drawing, kitchen, watch, mastermind, blackjack, hmi (all rebuilt: `host.cpp` changed) | all ok: 6 + 1 + 10 + 2 + 9 + 6 scripts |
| `tests/test_rust_target.py drawing` | 6/6 |
| Other Rust apps | not rebuilt: `ui.rs` only gained items, and their generated `view.rs` is unchanged |
| `cargo test --release` in `rcm/hosts/rust` | not needed: the engine is unchanged; `ui.rs` is behind the `egui` feature |
| Live pointer, QML | checked by hand with `QTest` mouse events (press, two moves, release; then a drag in the select tool): the events reach the model in order. This found the `ScrollView` stealing the drag, fixed by `preventStealing`. |
