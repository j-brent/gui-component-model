# Third target: Rust + egui

`python3 -m rcm gen-egui specs/mastermind/mastermind.yaml neutral apps/mastermind-egui` writes a Cargo project. Build and play it with `cd apps/mastermind-egui && cargo build --release && ./target/release/mastermind-egui`. Building needs only Rust and crates.io; the window needs X11 or Wayland and OpenGL. It was tested with Rust 1.97 and eframe 0.38.

![Rust app, draft complete](docs/screens/mastermind-egui-complete.png) ![Rust app, solved](docs/screens/mastermind-egui-won.png) ![Rust app, out of tries](docs/screens/mastermind-egui-lost.png) ![The same app in a browser](docs/screens/mastermind-egui-web.png)

*The first three: the native app under Xvfb, after playing part of a script (`--show-after`). The last: the WebAssembly build in Chrome, after four clicks on red.*

## What is generated and what is written once

| Part | Per app (generated) | Written once for the target, reused by every app |
|---|---|---|
| Data types | `src/types.rs`: plain structs and enums from the protobuf descriptors, with serde | `pbjson.rs`: enums as names, 64-bit integers as strings, as protobuf JSON does |
| Statechart | `src/spec.rs`: tables (one `State` per node, branches, entry actions) | `engine.rs`: the step rule, trace and view-model, about 540 lines |
| CEL bodies | translated to Rust in `src/spec.rs` | `cel.rs`: checked arithmetic, indexing, list helpers |
| Native bodies | `src/native.rs`: signatures and contracts; the bodies are in `specs/mastermind/native/mastermind.rs` (22 lines, by hand) | — |
| View | `src/view.rs`: an egui function drawn from the neutral view, and the button table | `ui.rs`: Text, Box, Button (with a text or a box inside), centred rows, the eframe app with its clock |
| Host | `src/main.rs`: the adapters the spec's ports need | `host.rs`: adapters (`Random`), replay, command line |

The shared part is the crate `rcm_engine` in `rcm/hosts/rust`. The generated project depends on it by path, so it has no other direct dependency.

## How the pieces differ from C++

- **No protobuf runtime.** The C++ target links protobuf. Here the generator reads the same descriptors and writes plain structs. Serde prints every field, enums as their value names, and parses with unknown fields rejected. That is the protobuf JSON form the traces use, so records and payloads compare equal to the Python ones as JSON values.
- **A payload is a typed enum.** `Payload` has one variant per message used by an event or port. The engine parses every incoming payload into it, and that parse is the run-time type check, as in Python and C++.
- **Errors are values.** A CEL run-time error (index out of range, overflow, a number that is not an enum value) returns `Err`. So do a write conflict and a payload of the wrong type. The engine reports them to the host instead of panicking.
- **The view is immediate mode.** QML binds properties once. egui instead calls the generated `view(ui, vm, out)` every frame. It reads only the view-model and pushes the events of pressed buttons into `out`. The app sends them to the host after the frame.

## How CEL reaches Rust

The method is the one from the C++ target. Google's CEL library parses and type-checks each body, and hands back the checked syntax tree. `rcm/cel_rust.py` prints Rust from that tree, for the same subset as C++:

- identifiers and field selection;
- integer, boolean, string and integer-list literals;
- `size()`;
- arithmetic, comparison and boolean operators;
- list concatenation and indexing;
- for actions, a top-level map literal meaning "set these fields".

Integers are `i64`, as in CEL. Arithmetic uses checked helpers, so an overflow is an error and does not wrap. An action starts from a copy of the record, computes every new value from the old record, then sets the fields.

A function outside the subset becomes a native function. `src/native.rs` lists its signature and contract, and forwards to the hand-written file through `#[path]`, so the compiler checks the signatures. For Mastermind, all 7 CEL bodies translated; `unplace` and `submit` are native, as in the other targets.

## How we know it is the same program

- **Replay through the buttons.** `mastermind-egui --replay SCRIPT.json --trace-out T.jsonl` runs without a window. It presses buttons through the same generated table that the egui view draws from: event plus context gives the button, and the button's `checks` decide whether it is enabled. `tests/test_rust_target.py` compares both traces with the golden traces, as JSON values. **Both match: 16 and 53 steps.**
- **A disabled button must mean the event does nothing.** If the matching button is disabled, the replay sends the event anyway and fails if anything fired. A deliberately wrong `checks` binding on the red button makes the win replay fail at the two steps that place red.
- **Rules the Mastermind traces do not reach.** `cargo test` in `rcm/hosts/rust` builds the `Rules` component of `tests/fixtures/rules.yaml` by hand. Its timer trace equals the Python trace line for line, including a stale timer that must not fire. It also checks the write conflict between parallel regions, invariant violations, ignored events and payload type errors.
- **Live adapters.** `--live-headless` starts the app with the real `Random` adapter and no window, then prints the view-model. The game has a freshly drawn secret, and only `Place` is enabled.

## In a browser

The same crate builds for WebAssembly. On the web, `main` starts the app in a canvas instead of a window, and `Random` takes its seed from the browser.

```
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version 0.2.130   # must equal wasm-bindgen in Cargo.lock
cd apps/mastermind-egui
cargo build --profile web --target wasm32-unknown-unknown
wasm-bindgen --target web --no-typescript --out-dir web/pkg target/wasm32-unknown-unknown/web/mastermind-egui.wasm
python3 -m http.server -d web 8000                  # then open http://localhost:8000
```

`web/` then holds everything a static host needs: `index.html` (generated), plus `pkg/` with 73 kB of JavaScript and a 4.3 MB wasm file. `.github/workflows/pages.yml` runs exactly these steps and publishes the result. **Play it in the browser: [j-brent.github.io/gui-component-model/mastermind-egui/](https://j-brent.github.io/gui-component-model/mastermind-egui/).** `pkg/` is not committed.

## Limits

- **Nesting** (Nest, props, `output`, `tell`, payload functions) was added later; see *Nested: the HMI*. `python3 -m rcm gen-egui specs/hmi/hmi.yaml neutral apps/hmi-egui` builds the HMI, and `python3 tests/test_rust_target.py all` replays both apps.
- **Types.** Proto `oneof`, `map` and `bytes` fields are not supported, and neither are optional 64-bit integers. The generator stops with a message.
- **Parsing is stricter than protobuf JSON.** Payloads must use proto field names, not lowerCamelCase names. A field cannot be `null`, an `int32` cannot be a quoted string, and an enum number must be a defined value. Values that are valid for both pass identically; the golden traces contain only such values.
- **CEL errors on the left of `&&`.** CEL defines `error && false` as `false`. The translated code evaluates left to right and returns the error, as the C++ target does.
- **Layout.** egui lays out in one pass, so a centred row uses its width from the previous frame. A row that changes width is drawn once off-centre, and a second frame is requested at once.
