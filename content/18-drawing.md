# The drawing app: tools as modes, a canvas as a view

![Drawing an ellipse](docs/screens/drawing-qml-sizing.png) ![Moving the ellipse](docs/screens/drawing-qml-moving.png) ![Overlapping shapes](docs/screens/drawing-qml-z-order.png)

![Rust + egui, the same moment](docs/screens/drawing-egui-z-order.png)

*Python + QML replays of the golden scripts: an ellipse being dragged out (grey outline: the draft); the ellipse being moved (blue outline: selected; the buttons wait while the pointer is down); the selected ellipse lies under the rectangle after To back. Last: the Rust + egui app at the same step of `z-order`.*

The sixth app is a small Inkscape: rectangles and ellipses on a canvas. You choose a tool, drag out a shape, click a shape to select it, drag it to move it, recolour it, delete it, put it on top or at the bottom, and undo or redo every change. `specs/drawing/drawing.yaml` is the spec. The sketch in `content/examples/drawing.json` said it "fits well", because tools as modes is the textbook use of statecharts. It does fit. The work was in the view: no view component could draw shapes or report the pointer.

## The statechart

```
Drawing                      Paint, Delete, Raise, Lower, Undo, Redo, DrawTool  [pointerUp]
├─ Select (initial)          the select tool
│  ├─ Idle                   Press on a shape → Pressed; Press elsewhere: deselect
│  ├─ Pressed                down on a shape: a click so far. Move > 3 px → Moving; Release → Idle
│  └─ Moving                 Move: drag the shape; Release → Idle
└─ Draw                      the draw tool; its kind (rect, ellipse) is data. SelectTool → Select
   ├─ Ready                  Press → Sizing
   └─ Sizing                 Move: size the draft; Release: add it (or drop it if < 4 px) → Ready
```

| Data | Holds |
|---|---|
| `shapes` | The scene: a list of `{id, kind, x, y, w, h, fill}`. **List order is z-order**; the last shape is on top. |
| `selected` | The id of the selected shape, or 0 |
| `kind`, `fill` | What the draw tool makes next |
| `ax, ay`, `ox, oy` | Where the pointer went down, and where the selected shape was then |
| `drafts` | The shape being drawn: one item while `Sizing`, none otherwise |
| `undo`, `redo` | Stacks of whole scenes |

All 30 functions are CEL; no target needed a native body. Hit testing is a CEL guard: the point is inside the box of a rectangle, or inside the curve of an ellipse (`(2x − 2x₀ − w)² h² + (2y − 2y₀ − h)² w² ≤ w² h²`, in integers). The topmost hit is the last item of `shapes.filter(…)`.

## What it took

| Needed by the drawing app | What changed |
|---|---|
| Shapes at positions, and the pointer | **A new built-in view component, `Canvas`.** It draws a list of positioned rectangles and ellipses, bottom to top, and sends the pointer as three events: `press`, `move` (only while the pointer is down) and `release`, each with the payload `{x, y}` in canvas pixels. QML, egui and the view check implement it. |
| Driving the canvas in a replay | A canvas appears in the click map with the context `"pointer"`. The Python and C++ hosts set its `poke` property, which calls the same `pointer(phase, x, y)` function the mouse calls. The Rust replay sends the step's payload, as it does for a button in a list template. |
| A drag in a scrolling window | The QML window is a `ScrollView`, and it took the drag away from the canvas after a few pixels: the canvas never saw the release. The replays could not show this, because they call the canvas directly. Pressing and dragging with real mouse events (`QTest`) found it. The canvas's `MouseArea` now keeps its drag (`preventStealing`), and a lost drag still sends `release`. |
| Whole numbers from QML | JavaScript has only doubles, so the canvas's `Math.round(x)` arrived in Python as `60.0`. The Python host now turns a whole-number double from QML into an int. |
| Undo without list slicing | CEL has no slicing, so each stack entry carries its place `n`; popping is `filter(u, u.n < size(undo))`. An invariant checks the numbering. |

The `Canvas` in the neutral view:

```json
{"id": "canvas", "component": "Canvas", "width": 380, "height": 300, "background": "#ffffff",
 "shapes": {"path": "/derived/scene/shapes",
            "kind": {"@path": "kind"}, "x": {"@path": "x"}, "y": {"@path": "y"}, "w": {"@path": "w"}, "h": {"@path": "h"},
            "fill": {"@path": "fill"},
            "stroke": {"@path": "mark", "map": {"selected": "#2563eb", "draft": "#8a7a92"}, "else": "#3a3340"},
            "strokeWidth": {"@path": "mark", "map": {"selected": 3}, "else": 1}},
 "press": {"event": {"name": "Press"}}, "move": {"event": {"name": "Move"}}, "release": {"event": {"name": "Release"}}}
```

`shapes` works like a `List` template: `path` names the list, and the other bindings are read from each item. The model gives the view `/derived/scene`: every shape with a `mark` of `selected`, `draft` or nothing. The view decides that a selected shape gets a thick blue outline. This follows the rule for derived values: it may compute, it carries no presentation.

## Conformance

| | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|
| `draw-shapes` (13 steps) | same trace | same trace | same trace |
| `select-move` (19) | same trace | same trace | same trace |
| `z-order` (24) | same trace | same trace | same trace |
| `paint-delete` (17) | same trace | same trace | same trace |
| `undo-redo` (33) | same trace | same trace | same trace |
| `gestures` (18) | same trace | same trace | same trace |

The six scripts enter every state and fire every transition. They cover a click that wobbles less than 3 px (still a click), a draft too small to keep, a drag right to left, a click in the corner of an ellipse's box (it hits the shape below), a new change after an undo (the redo stack is forgotten), and commands sent while the pointer is down (nothing fires, and their buttons are disabled). Five new rule checks in `tests/test_rules.py` cover the view check of a Canvas (a binding the items do not have, an unknown shape key, an event without `x` and `y`). Five invariants are checked after every step, for example "a draft exists exactly while `Sizing`" and "the selected id is 0 or a shape in the scene".

## Decisions I made

1. **Rectangle and ellipse are one mode, `Draw`, with the kind as data.** The sketch has one state per tool. By our rule for state and data, a distinction is a state only if it changes the accepted events, the structure of the view, or the active timers. Rectangle and ellipse change none of these; they only change what the new shape is. Select and Draw do change the accepted events, so they are states.
2. **No Replicate for shapes.** A shape has no behaviour of its own: no events only it accepts, no timers. Selection belongs to the document (one shape at a time), a drag belongs to the select tool, and hit testing needs the whole list to find the top shape. Shapes as child components would add a component per shape and a message for every click, and gain nothing. Replicate is right when each item has its own modes, as the kitchen timers do.
3. **The pointer is three events, not a gesture.** `Press`, `Move` and `Release` go to the model as they are. The 3 px click-or-drag threshold is a guard (`farEnough`) in the model, so every target decides it the same way. `Move` is only sent while the pointer is down, so hovering does not fill the trace.
4. **One drag is one undo step.** The scene is remembered when the drag starts (`Pressed → Moving`), not on every move. A click that does not move remembers nothing.
5. **Undo keeps whole scenes.** Storing commands (`MoveCommand` in the sketch) would need an inverse for each command. Whole scenes are simpler and correct, and the scenes here are small. The cost is a larger trace.
6. **Commands wait while the pointer is down.** Paint, Delete, To front, To back, Undo, Redo and the tool choice are guarded by `pointerUp`, a CEL guard on the active states. A mouse cannot click a button during a drag, but a keyboard shortcut could, and then an undo in the middle of a move would be confusing.
7. **Left out from the sketch:** the text tool (it needs a text-input view component, the opaque leaf of the text editor), the pen tool, resizing, rubber-band selection, the viewport (pan and zoom), and saving files through a `Storage` port. Each one adds states of the same kind as those here.
8. **An ellipse in QML is a stretched circle.** QML's `Rectangle` with a radius makes a circle; a scale transform stretches it to the box. The outline is an outer shape in the stroke colour under an inner one in the fill colour. This avoids `QtQuick.Shapes`, which the WebAssembly build would have to link. In egui an ellipse is a 64-sided polygon.
9. **The canvas does not keep shapes inside it.** A shape moved past the edge is clipped, as in Inkscape, where the page is not a wall.

## Try it

- In the browser: C++ + QML at `drawing-cpp/drawing_app.html`, Rust + egui at `drawing-egui/`.
- Choose Rectangle or Ellipse and drag on the canvas. Choose Select, click a shape, and drag it.
- Click a colour with a shape selected to recolour it; without one, it sets the colour of the next shape.
