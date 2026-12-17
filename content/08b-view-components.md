# View components and neutral views

This is an optional layer on top of the view contract. It is one way of writing a view once and drawing it on every target. A team can skip it and write each view by hand against the contract.

## Two words

- A **component** is always a model component: a statechart with data, such as Mastermind, Machine or Workout.
- A **view component** is a piece of a view. It reads values and may emit events, and that is all it does.

There are two kinds of view component:

- **Built-in view components** are the few that every target draws itself: `Text`, `Row`, `Column`, `List`, `Button`, `Box` and `Embed`.
- **User-defined view components** are made from other view components. They are written once, as a file next to the view, and used like built-in ones. Mastermind's `Peg` and `ColourButton` and Blackjack's `PlayingCard` are user-defined.

A **view** is a tree of view components that reads one component's view-model.

## The neutral format: A2UI

The neutral view files follow **A2UI** (Google, version 1.0), a declarative JSON format from which renderers draw native UI on the web, Android and iOS. [[src:a2ui]] [[src:a2uispec]] We chose it over Microsoft's **Adaptive Cards**, which was designed for content cards in chat and mail. [[src:adaptivecards]] A2UI fits for four reasons:

- it keeps the UI structure separate from a data model, which is exactly our view-model;
- containers refer to children by id, or repeat a template over a list in the data;
- properties bind to data through `{"@path": "/json/pointer"}`;
- buttons send named events with a context.

Our additions to A2UI, each marked as ours in the files:

| Addition | What it does |
|---|---|
| `visible` | Shows a view component only while a binding is true |
| `checks` | A list of boolean bindings that enable a button, usually `/enabled/<Event>` |
| `""` as a path | The current item inside a list template |
| `map` on a binding | A lookup table for presentation, for example from a suit to a colour |
| `Box` | A rectangle with optional fill, border, radius and size. A radius of half the size or more makes a circle. |
| `Text` `color` | An optional, bindable text colour |
| `Embed` | Draws a nested component's own view from `/children/<State>` |
| `imports` | Brings user-defined view components into a view |
| `release`, `key` on `Button` | A button that is held: `action` is sent when it is pressed and `release` when it is let go; `key` is a keyboard key that holds it too (the watch) |
| `gap` on `Row` | The space between its children, in pixels |
| `TextField` | A text input drawn by the toolkit (A2UI has one of that name). It shows `text` and sends its `action` on every change, with `{"@value": true}` in the context standing for the new text; `textFieldType: "longText"` is multi-line (the text editor) |
| `Canvas` | Positioned rectangles and ellipses from a list (bindings read from each item), and the pointer as `press`, `move` (while down) and `release` events with `{x, y}` (the drawing app) |
| `Stage` | An area of fixed size whose children are placed at their own `x`, `y`; a List in it is a layer, an Embed in it lets each child view place itself (the platformer) |
| `${path:02}` | In a `formatString`: the value padded with zeros to two digits |

**Layout** uses Row and Column with `justify`, `align` and `weight`, which is a subset of CSS flexbox. Targets without flexbox can use an existing engine: **Yoga**, a C++ flexbox engine, or **Taffy**, a Rust engine for flexbox and CSS grid. [[src:yoga]] [[src:taffy]]

## Lookup tables: presentation stays in the view

A binding may carry a table. The bound value is turned into a string and looked up; without a match the result is `else`, or the value itself when there is no `else`:

```json
"color": {"@path": "suit", "map": {"hearts": "#c62828", "diamonds": "#c62828"}, "else": "#1a1a1a"}
```

Enum values are looked up by their names, booleans as `true` and `false`, and numbers in decimal. This is what let Blackjack's colours, symbols and words move out of the model: the model says a card is the queen of hearts, and the view decides that hearts are red.

## User-defined view components

A definition declares its **inputs** and its **events**, and builds its body from other view components:

```json
{"name": "ColourButton",
 "imports": {"Peg": "peg.vc.json"},
 "inputs": {"colour": {"type": "colour"}, "enabled": {"type": "bool"}},
 "events": ["press"],
 "root": "button",
 "components": [
  {"id": "button", "component": "Button", "child": "peg", "action": {"emit": "press"},
   "checks": [{"@input": "enabled"}]},
  {"id": "peg", "component": "Peg", "colour": {"@input": "colour"}, "size": 30}]}
```

A view uses it like a built-in view component. It passes values or bindings for the inputs, and says under `on` which model event each of its events sends:

```json
{"id": "pRed", "component": "ColourButton", "colour": "red", "enabled": {"@path": "/enabled/Place"},
 "on": {"press": {"event": {"name": "Place", "context": {"colour": "red"}}}}}
```

**The limits are deliberate.** Inside a definition the body reads only `{"@input": …}` (in a `formatString`: `${@input}`, padded as `${@input:02}`) and sends only `{"emit": …}`. It cannot read the view-model, and it cannot name a model event. So a definition knows nothing about Mastermind and can be reused by any view. Input types are `string`, `number`, `bool`, `colour` or `any`.

**Presentation-only state is allowed in principle and not implemented yet.** A view component may one day keep its own hover, focus, scroll position or text cursor. Anything that changes what the app does belongs in a model component instead. Today's definitions have no state at all.

## How a target draws a user-defined view component

There are two ways, and a target can mix them:

1. **Expand it.** `rcm` replaces each use by the definition's body, with the inputs substituted and the events wired. The use keeps its id on the body's root; the other parts get ids such as `pRed_peg`. After expansion only built-in view components are left, so every generator draws it without knowing it exists. `python3 -m rcm expand SPEC VIEW OUT` writes the expanded view, for example `specs/mastermind/views/neutral.expanded.json`.
2. **Map it to a native component.** `gen-qml --native MAP.json` keeps the named view components and draws each with a hand-written QML type. The type must declare one property per input and one signal per event; the generator checks this. `apps/mastermind-qml-native` is Mastermind with its pegs drawn by `specs/mastermind/views/qml-native/Peg.qml`, which has a gradient the neutral `Box` cannot draw. It passes both golden traces.

The second way is how an existing design system plugs in. Your QML component library would provide the native types; the neutral view would stay the same.

## What is checked

- `python3 -m rcm check` expands the views and then checks them against the contract. It also reports, at the use: an input the definition does not have, a required input that is missing, a literal of the wrong type, an event the definition does not emit, and an event of a button that the use does not wire.
- A definition that reads the view-model, or emits an event it does not declare, is reported.
- `tests/test_rules.py` checks each of these reports. `tests/test_qml_replays.py` replays every golden script through every Python + QML app, including the one with native pegs.

## What exists now

| File | What it is |
|---|---|
| `specs/mastermind/views/components/peg.vc.json` | `Peg`: a round `Box` (replaces the old built-in `Swatch`) |
| `specs/mastermind/views/components/colour-button.vc.json` | `ColourButton`: a `Button` holding a `Peg`, emitting `press` |
| `specs/blackjack/views/components/playing-card.vc.json` | `PlayingCard`: rank and suit to a face, or the back of the card |
| `specs/mastermind/views/qml-native/` | A hand-written QML `Peg` and the mapping for `--native` |

The replay below draws the expanded views with a small renderer, so you can step through whole games.
