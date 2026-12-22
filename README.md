# Reactive component model

A minimal formalism for GUI programs (statecharts for modes, one data record, pure views, ports), tested on nine programs.

- `content/*.md` – the theory, ledger, coverage, open decisions, assumptions
- `content/examples/*.json` – the nine modelled programs (statechart tree, data, ports, transitions, lessons)
- `content/sources.json` – references
- `index.html` – renders the content; holds no content of its own
- `structured-programs.html` – renders the essay `content/essays/structured-programs.md`: the model compared with the structured program theorem
- `content/02b-boundaries.md`, `content/07-notation.md`, `content/coverage-sample.json` – round two
- `specs/<name>/` – specs in notation v0, function implementations, scripts, golden traces
- `rcm/` – Python reference interpreter: `python3 -m rcm all`, `python3 -m rcm check SPEC`
- `tests/test_rules.py` – checks of timers, stale timers, write conflicts, the view validator, user-defined view components and the view contracts
- `specs/<name>/contract/` – each component's view contract (JSON Schema), from `python3 -m rcm contract SPEC`
- `specs/<name>/views/components/` – user-defined view components; `content/08-views.md` and `08b-view-components.md` explain both
- `tools/regen.sh` – regenerates every contract, expanded view, app and replay frame from the specs
- `rcm/viz/graph.py` – `python3 -m rcm graph SPEC` writes every primitive of a spec (states, transitions, events, ports, data, functions with the fields they read and write, nested components) and their links as JSON
- `rcm/viz/` – `python3 -m rcm viz SPEC OUT.html` writes one self-contained page of model views (chart with transitions, ports and data, sequence diagrams of the golden traces, state × event table, ports map, data map, region graph, interfaces, a shared focus lens); `python3 -m rcm viz-all specs viz --graphs content/graphs` does it for every `specs/<name>/<name>.yaml`; see `content/23-model-views.md`
- `viz/` – the generated model views, one page per spec; `content/graphs/` – the graphs the explainer draws its statecharts from
- `tests/test_viz.py` – checks of the graph export and the views (`--browser` also opens every page in Chromium)
- `rcm/nest.py` – `python3 -m rcm nest SPEC` nests a flat statechart and checks that the traces stay the same; rules and criteria in `content/22-flat-to-nested.md`
- `rcm/topology.py` – `python3 -m rcm topology SPEC` reports a flat statechart's entry structure (dominator regions), exit structure (carrier sets that cross) and the cost vector of candidate nestings; see `content/24-topology.md`
- `rcm/classify.py` – `python3 -m rcm classify SPEC` finds a component's modes and the structure its behaviour forces, with witnesses replayed from the scripts; the theorems are in `content/23-structure.md`
- `rcm/compare.py` – `python3 -m rcm compare SPEC MAP RECORDING...` compares recordings of a real app with a model that may cover only part of it; `rcm/recording.schema.json` is the recording format; see `content/25-extracting.md` and `content/26-recordings.md`
- `rcm/coverage.py` – `python3 -m rcm coverage SPEC MAP RECORDING... --inventory INVENTORY` reports which parts of the app are not modelled and which transitions no recording reaches; see `content/27-coverage.md`
- `rcm/explore.py` – `python3 -m rcm explore SPEC MAP EXPLORE --app COMMAND` sends random valid inputs to a real app and compares it with the model; see `content/28-exploring.md`
- `tests/test_compare.py`, `tests/test_coverage.py`, `tests/test_explore.py` – checks of the comparer, the coverage report and the exploration, on a small app, its recordings and its extracted model in `tests/fixtures/recording/`

Setup: `pip install -r requirements.txt`, then `python3 -m rcm all`, `python3 tests/test_rules.py` and `python3 tests/test_viz.py`.

Playable app: `python3 -m rcm gen-qml specs/mastermind/mastermind.yaml neutral apps/mastermind-qml`, then `python3 apps/mastermind-qml/main.py` (needs `PySide6`).
Conformance through the UI: `python3 apps/mastermind-qml/main.py --replay specs/mastermind/scripts/win.yaml --golden specs/mastermind/golden/win.jsonl`.

C++ app: `python3 -m rcm gen-cpp specs/mastermind/mastermind.yaml neutral apps/mastermind-cpp`, `cmake -S apps/mastermind-cpp -B build && cmake --build build`, then `./build/mastermind_app`.
C++ conformance: `python3 tests/test_cpp_target.py build`.
C++ app in the browser: `.github/workflows/pages.yml` builds the same project with Qt 6.8.3 for WebAssembly (`qt-cmake` from `wasm_singlethread`, Emscripten 3.1.56) and publishes it on GitHub Pages under `mastermind-cpp/mastermind_app.html`, next to this explainer.

Rust + egui app: `python3 -m rcm gen-egui specs/mastermind/mastermind.yaml neutral apps/mastermind-egui`, then `cargo build --release` in that folder. Conformance: `python3 tests/test_rust_target.py`.
Live HMI against a simulated environment: generate with `--sim specs/hmi/sim.yaml` (all three generators), e.g. `python3 -m rcm gen-qml specs/hmi/hmi.yaml neutral apps/hmi-qml --sim specs/hmi/sim.yaml`, then `python3 apps/hmi-qml/main.py`. The simulator is a component in the notation (`specs/hmi/sim.yaml`), connected to the HMI's ports by a loopback in each host (`rcm/loopback.py`); see `content/13-nesting.md`. Live conformance on every target: `python3 tests/test_live_sim.py ref qml cpp BUILD_DIR rust`.
Watch (Harel's statechart, as in j-brent/watch-me): `python3 apps/watch-qml/main.py` (with its simulated battery); C++ and Rust as above with `watch`; live on every target: `python3 tests/test_live_sim.py --app watch ref qml cpp BUILD_DIR rust`; see `content/15-watch.md`.
Blackjack (rules of j-brent/blackjack): `python3 apps/blackjack-qml/main.py`; C++ and Rust as above with `blackjack` (`python3 tests/test_cpp_target.py BUILD_DIR blackjack`, `python3 tests/test_rust_target.py blackjack`); see `content/14-blackjack.md`.
Native view components: `python3 -m rcm gen-qml specs/mastermind/mastermind.yaml neutral apps/mastermind-qml-native --native specs/mastermind/views/qml-native/map.json` draws Mastermind's pegs with a hand-written QML type. All Python + QML replays: `python3 tests/test_qml_replays.py`.
Live in the browser (GitHub Pages): Mastermind [C++/QML](https://j-brent.github.io/gui-component-model/mastermind-cpp/mastermind_app.html) · [Rust/egui](https://j-brent.github.io/gui-component-model/mastermind-egui/) · touch HMI [C++/QML](https://j-brent.github.io/gui-component-model/hmi-cpp/hmi_app.html) · [Rust/egui](https://j-brent.github.io/gui-component-model/hmi-egui/) · Blackjack [C++/QML](https://j-brent.github.io/gui-component-model/blackjack-cpp/blackjack_app.html) · [Rust/egui](https://j-brent.github.io/gui-component-model/blackjack-egui/) · Watch [C++/QML](https://j-brent.github.io/gui-component-model/watch-cpp/watch_app.html) · [Rust/egui](https://j-brent.github.io/gui-component-model/watch-egui/) · [explainer](https://j-brent.github.io/gui-component-model/).
