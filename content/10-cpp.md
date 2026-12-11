# Second target: C++ + QML

`python3 -m rcm gen-cpp specs/mastermind/mastermind.yaml neutral apps/mastermind-cpp` writes a CMake project. Build it with `cmake -S apps/mastermind-cpp -B build && cmake --build build`. It needs Qt 6 Quick and protobuf; it was tested with Qt 6.4 and protobuf 3.21.

**Play it in the browser: [j-brent.github.io/gui-component-model/mastermind-cpp/mastermind_app.html](https://j-brent.github.io/gui-component-model/mastermind-cpp/mastermind_app.html).** The same generated project, compiled to WebAssembly with Qt 6.8.3 for WebAssembly and Emscripten 3.1.56 by `.github/workflows/pages.yml`. Two things differ from the desktop build: `Main.qml` is compiled in as a Qt resource, because the browser has no file system, and on WebAssembly libprotobuf 3.21 is built from source, while the host's `protoc` 3.21 generates the C++ classes.

![C++ app, draft complete](docs/screens/mastermind-cpp-complete.png) ![C++ app, solved](docs/screens/mastermind-cpp-won.png)

*The same generated `Main.qml` as the Python app, byte for byte, here driven from C++.*

## What changes between the two targets

| Part | Python + QML | C++ + QML |
|---|---|---|
| View | `Main.qml` (generated) | **the same file** |
| Data types | protobuf, Python classes | protobuf, C++ classes from the same `mastermind.proto` |
| Step rule | `rcm/runtime.py` | `rcm/hosts/cpp/engine.cpp`: the same algorithm, about 300 lines, written once |
| Statechart | read from YAML at start-up | compiled into tables in `generated/mastermind_spec.cpp` |
| CEL bodies | evaluated by Google's CEL library | **translated to typed C++** by the generator |
| Native bodies | `mastermind.py` | `specs/mastermind/native/mastermind.cpp`, written by hand (31 lines) |
| Host | `rcm/hosts/qt_host.py` | `rcm/hosts/cpp/host.cpp`: `Bridge` with `vm` and `send()`, clock, adapters, replay |

## How CEL reaches C++

Google's C++ CEL library builds with Bazel and is too heavy to embed here. The generator translates instead, without writing its own CEL parser or type checker:

- **Google's library does the parsing and checking.** It parses and type-checks each body exactly as in the Python target.
- **It hands back the checked syntax tree.** We read that tree through the official `cel.expr` protobuf definitions, vendored under `rcm/third_party`, Apache 2.0.
- **The generator prints typed C++ against the protobuf classes.** For example, `size(d.guesses) > 0 && d.guesses[size(d.guesses) - 1].black == 4` becomes accessor calls on `mastermind::Data`.

The translator covers a deliberate subset:

- identifiers and field selection;
- integer, boolean and string literals, and list literals;
- `size()`;
- arithmetic, comparison and boolean operators;
- list concatenation and indexing;
- for actions, a top-level map literal `{"field": value}` meaning "set these fields".

Anything outside it is reported by `gen-cpp` and becomes a function the implementer writes natively. The generated `mastermind_native.hpp` lists those functions with their contracts as comments. For Mastermind, all 7 CEL bodies translated; `unplace` and `submit` are native, as in Python.

## How we know it is the same program

`tests/test_cpp_target.py` replays both Mastermind scripts by clicking the QML buttons of the built C++ app and compares each trace with the golden trace, as JSON values. **Both match: 16 and 53 steps.** The disabled-button check runs here too.

A live run (`--live-for 400`) confirms the C++ `Random` adapter: the game starts with a freshly drawn secret, and only `Place` is enabled.

**Nesting** was added later (see *Nested: the HMI*): `python3 -m rcm gen-cpp specs/hmi/hmi.yaml neutral apps/hmi-cpp`, then `python3 tests/test_cpp_target.py BUILD_DIR hmi`.
