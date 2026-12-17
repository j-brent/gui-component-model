# Decisions so far

| # | Question | Layer | Decision |
|---|---|---|---|
| 1 | Where does data live? | Model | In the model. A component's record is part of its state; environments only render and run ports. |
| 2 | One view function or one per state? | Environment | Not a model question. The model only says the view is a function of (configuration, data). |
| 3 | SCXML or our own notation? | Notation | Our own minimal notation first (v0); map to SCXML later as one target. |
| 4 | Can components share data? | Model | No. Strict ownership: props down, events up. |

# Done in round two

1. **Notation v0**, with Mastermind and the HMI workout flow written in it.
2. **A Python reference interpreter** for the step rule: statechart selection, eventless transitions, timers scoped to states, Nest and Wire between components, the region write-conflict rule, invariants, and scripted ports.
3. **Golden traces** for both specs, plus a runner that compares a new run with them. A future C++/Qt implementation passes if it produces the same traces.
4. **A 30-program coverage sample**, scored at outline depth.

# Done in round three

1. **Function bodies:** each function has a typed signature and a contract. A CEL body is optional and shared by every target; without one, each target writes a native body.
2. **Types in protobuf**, checked at every boundary.
3. **Mastermind converted:** 7 of 9 functions are CEL. Its golden traces are unchanged.

# Done in round four

1. **Neutral views** in an A2UI-shaped format, read from a view-model (`/data`, `/props`, `/state`, `/enabled`).
2. **A view validator** that checks any view, neutral or custom, against the component.
3. **The Mastermind view**, plus recorded previews of both scripts.

# Done in round five

1. **A QML generator** and a Python + Qt host; Mastermind is playable.
2. **Conformance through the UI:** both golden traces reproduced by clicking the generated buttons.

# Done in round six

1. **A C++ target:** a C++ engine (the same step rule), a C++ Qt host, and CEL translated to typed C++ through the official checked syntax tree.
2. **The same `Main.qml`** runs on both targets; the C++ app reproduces both golden traces by clicking its buttons.

# Done in round seven

1. **The C++/QML app in the browser** through Qt for WebAssembly, deployed with the explainer on GitHub Pages.
2. **A Rust + egui target:** a Rust engine crate, CEL translated to Rust, an egui view generated from the same neutral view, both golden traces matched; it also runs in the browser.

# Done in round eight

1. **Nested components on every target:** the HMI (Machine with a nested Workout) generated for Python + QML, C++ + QML and Rust + egui; each reproduces all five HMI golden traces by clicking its buttons.
2. **Typed HMI**, with CEL reading active states through `state`; **Embed** in the view format.

# Done in round nine

1. **The HMI playable live:** the simulated training machine is itself a component (`Sim`), looped to the Machine's ports on all three targets and on GitHub Pages.
2. **Blackjack** on all three targets, cross-checked against your `j-brent/blackjack` on 9 scripts and 5,000 random decks.

# Done in round ten: views

1. **The view contract** is now the model's only view concern: what a view may read and send, written per component as a JSON Schema and checked against every recorded view-model.
2. **User-defined view components** with declared inputs and events. Generators expand them, or (`gen-qml --native`) draw them with hand-written QML types.
3. **No presentation in the model:** Blackjack's colours and words moved from `derived` into the view, through lookup tables on bindings. `Swatch` left the built-in set; Mastermind's peg is now a user-defined `Peg`.

# Done in round eleven: the watch

1. **Harel's digital watch** (Fig. 31, as in your `j-brent/watch-me`) on all three targets and on the Pages site, with a simulated battery and piezo.
2. **History in the notation** (shallow, deep, and `clear` for `clh`), in all three engines.
3. **CEL integer division and remainder**, and conditional actions, translated to C++ and Rust: every watch function is CEL.
4. **Held buttons** (`release`, `key`), `Row` `gap` and zero-padded numbers in the neutral views.

# Done in round twelve: Replicate

1. **The HMI flaws** found by playing it are fixed (chapter *Nested: the HMI*).
2. **The watch is cross-checked** against watch-me's own walk: 67 of 68 runs agree; the 68th is the Fig. 32 switch.
3. **Replicate** (one child component per list item) in the notation and all three engines, with the kitchen timers as its example.

# Done in round thirteen: the remaining programs

1. **The image app** (chapter *Latest wins: an image app*): a worker on a port with in-flight state, cancel and latest wins, before/after compare and export, on all three targets and on the Pages site, with a simulated file dialog, disk and worker. No engine changes were needed.
2. **The text editor** (chapter *The text editor*) on all three targets and on the Pages site, with a simulated file store that can fail or hang. Listing, loading and saving each wait in a state of their own, give up after 5 s, and do not accept an answer meant for another request.
3. **`TextField`**, a built-in view component for text input: the opaque leaf of the coverage chapter, in QML, egui and every replay.
4. **A `gen-cpp` fix**: CEL values are copied, so `list.filter(…)[0].field` no longer reads a dead temporary.
5. **The drawing app** (rectangles and ellipses, select, move, z-order, undo and redo) on all three targets, with a new built-in view component, **`Canvas`**: positioned shapes and the pointer as events (chapter *The drawing app*).
6. **The mail client** (chapter *The mail client*) on all three targets, with a simulated server and network: in-flight states, latest wins, an outbox, failure and retry, a lost line. CEL `+` on strings in the C++ and Rust translators.
7. **A platformer** (chapter *A platformer*): continuous time as a 50 ms clock region whose action is the physics, player modes as states, enemies as Replicate, all arithmetic in integer sub-pixels. It runs on all three targets; steps per second are measured in the chapter.
8. **`Stage`**, a new built-in view component: an area whose children are placed at their own `x`, `y`.

# Next steps

1. Review the watch decisions (chapter *The watch*) and the Replicate decisions (chapter *Replicate: kitchen timers*), and the decisions of the five new programs (editor, drawing, image, mail, platformer).
2. A mapping of notation v0 to SCXML, listing what SCXML cannot express.
