# Engine and notation changes made for the editor

## 1. Built-in view component `TextField` (the opaque leaf)

**What.** A text input drawn by the toolkit. It shows its `text` binding (or literal) and sends its
`action` whenever the user changes the text; in the action's context `{"@value": true}` stands for
the field's whole new text. Optional: `textFieldType` (`"shortText"`, the default, or `"longText"`
for a multi-line area), `label` (placeholder), `width`, `height` (longText), `checks` (read-only /
disabled while false). It sends only when its text differs from the bound value, so a change that
comes from the model (a loaded file, an undo) is shown but never echoed back as an event.

**Why.** The editor needs typing; no combination of the other built-ins accepts text. It is the
"opaque leaf" pattern of content/04-coverage.md in the view layer.

**Files.**
- `rcm/view.py`: `TextField` in `CATALOG`; `is_value()`; validator: a TextField's action must pass
  `{"@value": true}`, `textFieldType` must be known, no `release`/`child`/`children`; `@value`
  outside a TextField is reported; the `@value` field is type-checked as a string in the payload.
- `rcm/gen_qml.py`: TextField → QML `TextArea` / `TextField` (`model` property + `onTextChanged`
  guard); `value()` maps `@value` to the field's `text`; clickmap entries for text fields carry
  `"input": <payload field>`. Other apps' generated QML is byte-for-byte unchanged.
- `rcm/hosts/qt_host.py`: `_hit` matches text-field entries (same context apart from the input
  field); `_activate` types the step's text into the widget (`setProperty("text", …)`).
- `rcm/hosts/cpp/host.cpp`: the same in `findHit` / `activate` (replay and live scripts).
- `rcm/gen_egui.py`: TextField → `ui::text_field(…)`, through the button table.
- `rcm/hosts/rust/src/ui.rs`: `text_field` (egui `TextEdit`, singleline or multiline).
- `rcm/hosts/rust/src/view.rs`: `Button::payload_typed`, `input_field`, `fits_step`,
  `step_payload`, `is_value`.
- `rcm/hosts/rust/src/host.rs`: replay and live scripts match steps with `fits_step` and send
  `step_payload` (identical to before for ordinary buttons).
- `tests/test_rules.py`: section 7c, four validator checks.

**Not done (shared file):** the JS renderer of the Views tab in `index.html` has no `TextField`
case. The editor adds no previews, so nothing breaks; see INTEGRATION.md.

## 2. `gen-cpp`: CEL values are copied, not bound by reference (bug fix)

**What.** `rcm/cel_cpp.py` `fill()` now writes `const auto vN = …;` instead of `const auto& vN = …;`.

**Why.** `d.docs.filter(f, f.name == d.reading)[0].text` translated to a reference to a field of
a temporary vector, destroyed at the end of the statement: the C++ simulator sent an empty text
(found by the live script). Copying is always safe; the values are small.

**Effect on other apps.** Their `apps/*-cpp/generated/*_spec.cpp` change in that one token per
value (regenerated in this branch). Behaviour is unchanged.

## 3. Rust live scripts press list-template buttons

**What.** `rcm/hosts/rust/src/host.rs` `live_script`: a view step with no top-level button falls
back to a button inside a list template (as `replay` already did), sending the step's payload.

**Why.** The editor's Open panel lists the files with one `Choose` button per file. The Python and
C++ live scripts already found such buttons by their objectName.

## Tests re-run after these changes

| Test | Result |
|---|---|
| `python3 -m rcm all` (all specs) | all ok |
| `python3 tests/test_rules.py` | all ok (incl. the new 7c) |
| `python3 tests/test_qml_replays.py` (all apps, + editor-qml) | all ok |
| `tests/test_cpp_target.py` for mastermind, hmi, blackjack, watch, kitchen, editor (each rebuilt from the regenerated sources) | all ok |
| `tests/test_rust_target.py` for mastermind, hmi, blackjack, watch, kitchen, editor (rebuilt against the changed engine) | all ok |
| `tests/test_live_sim.py --app editor ref qml cpp rust` | all ok |
| `cargo test --release` in `rcm/hosts/rust` | all ok |
