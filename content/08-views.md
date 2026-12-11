# Views

## The view-model: what any view may read and send

A view never touches the component directly. It reads one JSON document, the **view-model**, and sends only events the component declares.

| Path | Holds |
|---|---|
| `/data/…` | The component's record, in protobuf JSON form |
| `/props/…` | Props from the parent |
| `/state/<State>` | `true` while that state is active |
| `/enabled/<Event>` | `true` while that event would fire a transition. Derived, never stored. |

`/enabled/…` is the model's version of the `canHit` / `canSplit` properties in your Blackjack controller. No view has to work out on its own when a button is allowed.

## The format: reuse A2UI instead of inventing one

Several declarative UI formats already exist. Two are cross-platform and widely known:

- **Adaptive Cards** (Microsoft): JSON "cards" rendered natively by several SDKs, with a templating language for binding data. [[src:adaptivecards]] It was designed for content cards in chat and mail, not for whole apps.
- **A2UI** (Google, version 1.0): a declarative JSON format from which renderers draw native UI on the web, Android and iOS. Its basic catalog has 18 components (Text, Row, Column, List, Card, Button, TextField, Slider…). [[src:a2ui]] [[src:a2uispec]]

**A2UI fits us best**, for four reasons:

- it keeps the UI structure separate from a data model, which is exactly our view-model;
- containers refer to children by id, or repeat a template over a list in the data;
- properties bind to data through `{"@path": "/json/pointer"}`;
- buttons send named events with a context.

It was designed for AI agents, but nothing in the format depends on that.

The neutral Mastermind view follows A2UI's shape. It adds four things A2UI lacks or we need, and marks them as ours:

- `visible`, bound to a boolean;
- `checks` as a list of boolean bindings;
- `""` as the path of the current list item;
- one custom catalog component, `Swatch` (a colour peg).

**Layout** uses Row and Column with `justify`, `align` and `weight`, which is a subset of CSS flexbox. Targets without flexbox can use an existing engine: **Yoga**, a C++ flexbox engine with bindings for many languages, or **Taffy**, a Rust engine for flexbox and CSS grid with an egui integration. [[src:yoga]] [[src:taffy]]

## Views are modular

- **A component never names its view.** The spec lists any number of view files under `views:`. A view depends on the component; the component does not depend on the view.
- **Every view is checked against the view-model.** `python3 -m rcm check` reports wrong paths, misspelt fields in format strings, events the component does not accept, and action payloads of the wrong type. The same check applies to a view you or anyone else writes.
- **Three ways to supply a view:**
  1. **Neutral:** an A2UI-shaped file, drawn by each target's renderer.
  2. **Neutral plus a catalog mapping per target:** the same file, but `Swatch` or `Button` map to components from your own design system, for example your QML component library.
  3. **Fully native:** a view written by hand in QML or egui against the generated view-model bindings. The validator can still check the binding names it uses, and the traces check its events.

## What exists now

- `specs/mastermind/views/neutral.view.json`: the complete Mastermind view. It has 35 components and passes validation.
- `python3 -m rcm preview SPEC SCRIPT OUT`: runs a script and records the view-model after every step. The page below replays those frames through a small renderer, so you can step through a whole game.
- Four new rule checks: the neutral view is valid, and a misspelt field, an undeclared event and a wrongly typed payload are each reported.

The preview is a replay, not an interactive app. The renderers for C++/QML, Python and Rust + egui are the next step.
