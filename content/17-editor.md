# The text editor: an opaque leaf and four things in flight

![Find and replace, before Replace all](docs/screens/editor-qml-replace.png) ![Save changes?](docs/screens/editor-qml-confirm.png) ![Saving: the text area is read-only](docs/screens/editor-qml-saving.png)

*Python + QML replays of the golden scripts: two hits for "fish" before Replace all (`type-undo`); "Save changes?" after choosing another file with unsaved edits (`open`); a save in flight, with the text area read-only (`save-as`).*

The sixth app is a small but real plain-text editor: one document, New, Open and Save (as) through a file store, "Save changes?" before unsaved work is dropped, undo and redo, find and replace all. It realises the sketch `content/examples/texteditor.json`, whose verdict was "fits, with two patterns". Both patterns are now built and run on all three targets:

- **Opaque leaf.** The text area is a toolkit widget. The model never sees a keystroke.
- **In-flight state.** Listing, loading and saving each have a state that says what the editor waits for, with a failure path and a timeout.

## What it took

| Needed by the editor | What changed |
|---|---|
| A text area and three one-line fields | **New built-in view component `TextField`** (A2UI has one of that name). It shows a binding and sends its `action` whenever the user changes the text. In the action's context, `{"@value": true}` stands for the whole new text. `textFieldType: "longText"` makes it a multi-line area; `checks` make it read-only. QML draws a `TextArea` or `TextField`, egui a `TextEdit`. All three replays type the step's text into the real widget. |
| A change from the model must not echo back | The widget sends only when its text differs from the bound value. A file that loads, or an undo, changes the binding; the widget shows it and sends nothing. |
| Find and replace | Core CEL has no string search, so `replaceAll` and `textInfo` (hits, lines, characters) are **native**, in Python, C++ and Rust. The other 40 functions are CEL, and so are all 13 of the simulator. |
| A file store to play against | **A simulator, `Disk`** (`specs/editor/sim.yaml`), with two files to start with. It answers every request after 0.6 s. Its panel can make it fail every request, or hang. |
| `list.filter(…)[0].text` in C++ | **A bug in `gen-cpp`, fixed.** A CEL value was bound by reference; here it was a field of a temporary list, gone at the end of the statement, so the C++ simulator sent an empty text. Values are now copied. |

### The opaque leaf

```json
{"id": "area", "component": "TextField", "textFieldType": "longText",
 "text": {"@path": "/data/text"}, "checks": [{"@path": "/enabled/Edit"}],
 "action": {"event": {"name": "Edit", "context": {"text": {"@value": true}}}}}
```

The widget is a leaf in two senses. In the view, it is a built-in view component that no one expands. In the model, the event `Edit{text}` is its whole interface: the new text, not the change. Cursor, selection, input methods, line wrapping, copy and paste all stay inside it. So the statechart has no state per keystroke. It has two: `Quiet` and `Typing`.

### Undo by bursts of typing

| Part | How |
|---|---|
| The stack | `undo` and `redo` hold the text before each step (`Snapshot{n, text}`). `n` is unique, so the top can be removed with `filter`, which CEL has; CEL has no slicing. |
| One step per burst | The first edit in `Quiet` pushes a snapshot and enters `Typing`. Further edits only set the text and re-enter `Typing`, which restarts its 1 s timer. After 1 s without an edit, the burst ends. This is a control state by rule 3 of *The formalism*: a timer is active only while it is. |
| Dirty | `text != saved`. It is derived, never stored. Undo back to the saved text makes the document clean again. |

## The statechart

Two regions. `Find` is the find bar, open or closed beside everything else. `Document` is the main flow:

| State | Waits for | Leaves on |
|---|---|---|
| `Editing` (`Quiet`, `Typing`) | the user | Undo, Redo, Replace all, New, Open, Save, Save as |
| `Listing` (in flight) | `Files.listed` | listed → `Choosing`; listFailed, Cancel, 5 s → `Editing` |
| `Choosing` | a file in the Open panel | dirty → `Confirm`; clean → `Loading`; Cancel |
| `Confirm` | "Save changes?" | Save (untitled → `Naming`), Don't save → `Proceed`, Cancel |
| `Naming` | a name in the Save-as panel | Save when the name is not empty; Cancel |
| `Saving` (in flight) | `Files.written` for this file | written → `Proceed`; writeFailed, 5 s → `Editing` |
| `Proceed` | nothing: it settles at once | New → empty document; Open → `Loading`; else `Editing` |
| `Loading` (in flight) | `Files.loaded` for this file | loaded, readFailed, 5 s → `Editing` |

What the question was for (`then`: stay, new, open) is data. It changes no accepted event and no panel; it only picks `Proceed`'s branch. An invariant says that nothing waits behind the editor: `then` is STAY whenever `Editing` is active.

**Late answers.** An answer for another file is not accepted (a guard), and one that arrives after the timeout finds `Editing`, which does not accept it at all. `Files.written` carries the text the store now holds, and the editor sets `saved` to that text, not to its own. So even a late answer for the same file cannot mark unsaved edits as saved. This is "latest wins" without request ids.

## Conformance

| | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|
| `type-undo` (27 steps) | same trace | same trace | same trace |
| `save-as` (18 steps) | same trace | same trace | same trace |
| `open` (23 steps) | same trace | same trace | same trace |
| `confirm-save` (21 steps) | same trace | same trace | same trace |
| `failures` (27 steps) | same trace | same trace | same trace |
| `late-answers` (26 steps) | same trace | same trace | same trace |
| Live script against the simulated store (`specs/editor/live/play.yaml`) | same as reference | same as reference | same as reference |

The six scripts fire every transition of the spec at least once, and every state is entered. Four invariants are checked after every step. Every typing step goes through the real text widget, not around it.

## Departures from the sketch

| Sketch | Spec | Why |
|---|---|---|
| Ports Storage, FileDialog, Clipboard | One port, `Files` (list, read, write) | The web has no file dialog, so the Open and Save-as panels belong to the model. The clipboard is inside the text widget. |
| `ChoosingPath`, `Closed` | `Listing` + `Choosing`, `Naming`; no `Closed` | A page cannot close its window. New is the operation that drops the document. |
| Region `Io` (Idle, Loading) beside `Interaction` | Loading in the main flow; `Find` as the second region | The user waits for a load and cannot edit meanwhile, so it belongs in the flow. The find bar stays open while the user edits. |
| Buffer as a rope, `selection`, undo as commands | A string; no selection; snapshots | The rope and the selection are the widget's business. Snapshots need no inverse operations and are CEL. |
| `savedVersion` | `saved` text | Undo back to the saved text is clean, as in most editors. |

## Decisions I made

1. **`TextField` is built in**, not a user-defined view component. A user-defined one is made of other view components, and no combination of `Text`, `Box` and `Button` takes typing. It is the opaque leaf in the view layer.
2. **The widget reports the whole text**, not a diff. That is the simplest interface every toolkit can give, and it keeps the model independent of cursor positions. The cost: one step and one text copy per change, which is fine for notes and wrong for a large file.
3. **Read-only while busy.** `Edit` fires only in `Editing`, and the text area's `checks` read `/enabled/Edit`. So a save always writes the text the user sees.
4. **No cancel while loading or saving.** Cancelling would leave an operation running that could still answer. The 5 s timeout covers a store that hangs.
5. **A failed save drops what it was for.** "Save changes?" → Save → fails: the editor stays on the document, which is still unsaved, and does not go on to New or Open.
6. **Find counts and replaces; it does not select.** Selecting the next hit needs a selection prop on the leaf. That is a later addition to `TextField`.
7. **Undo is per burst of typing**, 1 s, and unbounded. Replace all is one undo step of its own.
8. **The simulator has three request channels** (list, read, write), so a cancelled listing never holds up a save.

## Try it

![Live, with the simulated file store](docs/screens/editor-qml-live.png)

*Live with the simulated store at the right: `todo.txt` is being saved, and the text area waits.*

- In the browser: C++ + QML at `editor-cpp/editor_app.html`, Rust + egui at `editor-egui/`.
- Open `todo.txt`, change it, then open `notes.txt`: you are asked first.
- Press **Fails** in the panel and save: the error shows and the document stays modified. Press **Hangs** and save: after 5 s the editor gives up.
- Type, wait a second, type again: Undo goes back one burst at a time.
