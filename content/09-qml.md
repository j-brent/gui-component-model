# First target: Python + QML

`python3 -m rcm gen-qml specs/mastermind/mastermind.yaml neutral apps/mastermind-qml` turns the spec plus the neutral view into a playable app. To play it, run `python3 apps/mastermind-qml/main.py`.

![Four guesses in: draft complete](docs/screens/mastermind-qml-complete.png) ![After the first guess](docs/screens/mastermind-qml-guess1.png) ![Solved](docs/screens/mastermind-qml-won.png) ![Out of tries](docs/screens/mastermind-qml-lost.png)

*Screenshots taken by the conformance test itself, from the generated app running headless.*

## What is generated and what is written once

| Part | Per app (generated) | Written once for the target, reused by every app |
|---|---|---|
| View | `Main.qml`, 300 lines from the 35-component neutral view | The generator `rcm/gen_qml.py`: one QML mapping per catalog component |
| Step runner | — | The reference interpreter (`rcm/runtime.py`), with CEL through Google's C++-backed library |
| Event loop, ports | — | `rcm/hosts/qt_host.py`: a `Bridge` object exposing `vm` to QML and `send()` to the view, a real-time clock, and one adapter per port (`Random` so far) |
| Native function bodies | `unplace`, `submit` in `mastermind.py` | — |

The QML binds only to `vm` (the view-model) and calls only `bridge.send(event, payload)`. It contains no game logic. Buttons are enabled from `/enabled/…`, so Submit lights up exactly when the statechart accepts it.

## How we know it is the same program

- **Replay through the buttons.** `main.py --replay SCRIPT --golden TRACE` plays a saved script by *clicking the generated QML buttons* (located through `clickmap.json`), supplies port events from the script, and compares the resulting trace with the golden one. **Both Mastermind traces match.**
- **A disabled button must mean the event does nothing.** In the win script, Submit is pressed once with only two pegs. In the app that button is disabled. The replay checks that sending the event anyway fires nothing, so `/enabled` and the statechart agree.
- **A live-mode smoke test** (`tests/test_qt_host.py`) runs the real `Random` adapter, clicks four reds and Submit through QML, and checks that the buttons enable and disable as the state changes.

## What carries over to C++/QML

`Main.qml` is plain QML with one context object, so a C++ host can load it unchanged. The work left for C++ is a `Bridge` QObject with the same two members, the step rule in C++ (or SCXML for the chart), CEL through `cel-cpp`, and C++ bodies for `unplace` and `submit`. The golden traces are the acceptance test.
