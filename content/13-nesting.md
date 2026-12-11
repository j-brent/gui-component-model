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

**Not yet:** none of the HMI's ports (Device, Backend, Net, Storage) has an adapter. A live app therefore stays at "Device: connecting…" until something answers. A simulated device adapter is the natural next step before putting the HMI on the Pages site.
