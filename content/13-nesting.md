# Nested components: the touch HMI

The HMI is the first spec with a component inside another component. The **Machine** component runs four regions in parallel: session flow, device link, safety and connectivity. Its `Workout` state holds a separate **Workout** component, which counts reps, rests and pauses.

![Choose a program](docs/screens/hmi-qml-choose.png) ![Ready to start](docs/screens/hmi-qml-ready.png) ![Set in progress](docs/screens/hmi-qml-set.png) ![Emergency stop: paused, Resume disabled](docs/screens/hmi-qml-estop.png) ![Summary](docs/screens/hmi-qml-summary.png)

*Generated Python + QML app, screenshots taken by the conformance replay. In the fourth one the emergency stop is pressed: the Workout pauses, and its Resume button is disabled because the parent's `safe` prop is false.*

## What nesting needed

| Part | How |
|---|---|
| **Types** | `specs/hmi/hmi.proto` holds both records (MachineData, WorkoutData), the Workout props and every payload. An unset message field, such as no user signed in, is `null` in the JSON form. |
| **Functions** | 19 of 20 have CEL bodies. CEL bodies may now read `state`, the map of active states that the view-model also has. That is how `workoutProps` computes `safe: state.Normal`. The one native function is `outboxUpload`, which flattens all queued batches. |
| **Composition** | **Props down:** the Machine passes `{program, safe}` to the Workout, recomputed after every Machine step. **Events up:** the Workout's `finished` output arrives at the Machine as the event `Workout.finished`. **Tell:** on a safety stop, the Machine tells the Workout to `Pause`. |
| **Views** | Each component has its own neutral view. The Machine view contains an `Embed` element that shows the Workout's view, with the Workout's view-model, while the `Workout` state is active. Buttons in the embedded view send their events only to the Workout (`target`). The validator checks both views, each against its own component. |
| **QML** | The generator writes `Main.qml` plus `WorkoutView.qml`, a separate QML type with its own `vm` property. Its buttons call `bridge.sendTo("Workout", …)`. Paths are null-safe (`vm?.["data"]?.["user"]?.["name"]`), so a binding through a missing user shows nothing and raises no error. |

## Conformance

All five HMI scripts were replayed through the generated Python + QML app, and all five match their golden traces. The replay clicks the real buttons, including the Workout's Pause and Resume inside the embedded view:

- happy path;
- emergency stop;
- resume pressed during an emergency stop;
- device fault;
- offline upload.

The golden traces were regenerated once for this version, for two deliberate changes: an outbox entry is now a `Batch` message, and the scripts sign in with the demo user's token, as the view's sign-in button does.

## On every target

| Target | Engine change | HMI traces | Mastermind traces | Hand-written |
|---|---|---|---|---|
| Python + QML | none: the reference interpreter already had nesting | 5 of 5 | 2 of 2 | `outboxUpload`, 2 lines |
| C++ + QML | component tree in `engine.cpp`; CEL translator extended (message construction, `?:`, `null`, `state`, payload maps) | 5 of 5 | 2 of 2 | `outboxUpload`, 12 lines of C++ |
| Rust + egui | component tree in `rcm_engine`; the same CEL forms translated to Rust | 5 of 5 | 2 of 2 | `outboxUpload`, 8 lines of Rust |

Every replay clicks the generated buttons, including the Workout's own buttons inside the embedded view. On all three targets, 19 of the 20 HMI functions come from their CEL bodies. Three new Rust engine tests check props, `tell`, `output`, targeted events, and a child's timer being cancelled when the parent leaves the nesting state; their expected traces were produced by the Python interpreter.

**Small differences that do not show in traces:** C++ and Rust pass payload-function results as typed messages, while Python passes plain dictionaries. The only visible effect is that the view-model's `props` lists every field with its default value.

## Playing it live: a simulated environment

![Live, Python + QML: two reps done, the third is due](docs/screens/hmi-qml-live-set.png) ![Live, C++ + QML: a device fault during a set](docs/screens/hmi-cpp-live-fault.png) ![Live, Rust + egui: offline, the results will be saved](docs/screens/hmi-rust-live-offline.png)

*The live apps: the HMI on the left, the simulation panel on the right. Play it in the browser: [C++ + QML](https://j-brent.github.io/gui-component-model/hmi-cpp/hmi_app.html) · [Rust + egui](https://j-brent.github.io/gui-component-model/hmi-egui/).*

The HMI reaches the training machine, the backend, the network and the storage only through its four ports. To play it without any of them, the live apps run a second component next to it: **Sim**, the simulated environment (`specs/hmi/sim.yaml`). It is written in the same notation as the HMI: a statechart with seven parallel regions (cable, auto reps, e-stop button, health, server, network, disk), a small record (load, rep count, uploads), five functions with CEL bodies, and its own neutral view, the simulation panel.

Sim's ports **mirror** the Machine's. A command the Machine (or its Workout) sends on a port arrives at Sim as an event with the same name, and a command Sim sends arrives at the Machine as a port event. For example, when the countdown ends the Workout sends `Device.engage`; Sim moves from Holding to Moving and sends `Device.moving`. Pressing *Do a rep* in the panel sends `Device.telemetry` and `Device.repDone`. The stub backend signs in the demo user 0.7 s after `Backend.login`; *Go offline* sends `Net.offline`.

| Part | Where it lives | Generated or written by hand |
|---|---|---|
| Sim's statechart and functions | `specs/hmi/sim.yaml` | Generated for C++ and Rust, interpreted in Python, like any component |
| The simulation panel | `specs/hmi/views/sim.view.json` | Generated: `SimView.qml` (both QML targets), `sim_view.rs` (egui) |
| The check that the ports mirror each other, with the same message types | `rcm/loopback.py` | Written once; every generator runs it |
| **The loopback** | `rcm/loopback.py` (reference), `rcm/hosts/qt_host.py`, `rcm/hosts/cpp/host.cpp` (`Wiring`), `rcm/hosts/rust/src/host.rs` (`Host::with_sim`) | Host code, written once per host. It knows no port or event names. |
| The panel next to the HMI | `rcm/gen_qml.py`, `rcm/gen_egui.py` | Written once per generator; used when an app is generated with `--sim` |

The loopback is small, but its order is fixed so that every target produces the same traces: one first-in-first-out queue of port events; after each step the Machine's new commands are collected before Sim's; time passes in slices of at most 50 ms, the Machine's timers first.

**Replays do not use Sim.** The conformance scripts still supply every port event, and all five HMI golden traces still match on all three targets.

**Live conformance.** `specs/hmi/live/play.yaml` plays a whole session the way a person would: sign in, two sets (by hand, then with auto reps), rest, summary, upload; then an emergency stop, an offline upload, a device fault and a pulled cable. `tests/test_live_sim.py` plays it through the buttons of the HMI and of the panel on all three targets. The Machine's trace (67 steps) and Sim's trace (53 steps) are the same on every target as in the Python reference.

**What playing found, and how it was fixed.** Two flaws in the HMI spec, neither visible in the golden traces:

- After the cable was pulled and plugged in again, the Machine stayed in its safety stop, because only `estopReleased` or `cleared` led back to Normal. **Fixed:** `Stopped` now remembers why it stopped, in three substates. `EStop` ends when the e-stop is released, `LinkLost` when the device connects again, and `FaultStop` when the fault is cleared. The e-stop outranks the other two causes. This also closes a third gap: before, clearing a fault while the e-stop was still pressed ended the stop. The script `replug` checks all of this.
- When the network returned, the Machine uploaded the saved results and emptied its outbox, but did not save the empty outbox. Storage still held a batch that had already been uploaded. **Fixed:** the upload is now followed by `Storage.persist` with the empty outbox (golden `offline`).
