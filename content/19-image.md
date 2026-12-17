# Latest wins: an image app

![Three quick changes: request 3 runs, the late answer to request 1 was dropped](docs/screens/image-qml-latest-wins.png) ![The job failed: the after image is still the last good one](docs/screens/image-qml-failed.png) ![One at a time, holding the button: the original](docs/screens/image-qml-hold-before.png)

*Python + QML replays: `latest-wins` after three quick changes (request 3 runs, the late result of request 1 was dropped); `cancel-retry` after a failed job; `happy` while "Hold to see before" is held.*

The image app is the example for **long work on a port**. You open an image, choose a filter (blur, sharpen or threshold) and step its parameter. Each change sends a request to a worker. The worker answers later, with progress, a result or a failure. Run-to-completion forbids long work inside a step, so the work has to leave the core through a port. That is also what keeps the screen responsive.

It uses two patterns from the coverage chapter:

- **In-flight state.** While the worker runs, the app is in `Busy`, which shows the progress and accepts Cancel.
- **Latest wins.** Every request carries an id. The record keeps the id of the newest one (`latest`). A result is accepted only if its id is `latest`; any other answer is dropped and counted.

The pixels never enter the model. The `Files` port decodes a file into a **handle**, and the `Worker` port turns a handle and parameters into a new handle. The record holds handles, ids and parameters only, so a step stays cheap and a trace stays small.

## The statechart

| State | What it means | Accepts |
|---|---|---|
| `Empty` | no image open | Open |
| `Opening` | the file dialog and the decoder are working | the port's `opened`, `openFailed`, `openCancelled` |
| `OpenFailed` | the file could not be decoded; the reason is shown | Open |
| `Editing` (parallel) | an image is open | Close, and its three regions |
| ↳ `Work`: `Idle`, `Busy`, `Done`, `Cancelled`, `Failed` | the after image and the worker | Choose, More, Less in every state; Cancel in `Busy`; Retry in `Cancelled` and `Failed` |
| ↳ `Compare`: `SideBySide`, `Single` (`After`, `Before`) | how before and after are shown | SideBySide, Single; HoldBefore and LetGo (a held button) |
| ↳ `Export`: `Unsaved`, `Saving`, `Saved`, `SaveFailed` | the last export | Export, only while `Work` is `Done` |

The rule for a change of parameters, in words: change the record, then raise `changed`. Every `Work` state answers `changed` with a new request (`latest += 1`, `Worker.process`) and goes to `Busy`. `Busy` also sends `Worker.cancel` for the request in flight. The answers:

| In `Busy`, the worker says | If its id is `latest` | Otherwise |
|---|---|---|
| `progress` | show it | ignore it |
| `done` | accept the result → `Done` | drop it, `dropped += 1` |
| `failed` | show the reason → `Failed` | drop it, `dropped += 1` |

In the other `Work` states every `done` or `failed` is late, so it is dropped. Close cancels the request in flight. `latest` survives Close, so an answer meant for the previous image can never match a new request.

## What the program needed from the model

| Needed | How |
|---|---|
| Long work off the UI thread | The `Worker` port. Nothing in the notation changed. |
| Stale results | An id in data and a guard `ev.id == d.latest`: the same idea as the watch's stale timers, written by hand. |
| A guarantee that the after image matches the controls | The invariant `doneIsCurrent`: in `Done`, the after image was made with exactly the parameters the controls show. It is checked after every step of every trace. Export is accepted only in `Done`. |
| Steppers | `Button`s with `/enabled/More` and `/enabled/Less`. The limits are guards. |
| The parameter's name and value | The view maps the filter to the label ("Radius (px)"); the model gives the number as `/derived/panel/value`. |
| Showing the images | A user-defined view component `Picture`, built from `Box` and `Text`. It shows the handle, not the pixels (decision 6). |
| A worker and a file dialog to play with on the web | A simulator component, `specs/image/sim.yaml`, as for the watch and the HMI. |

**No engine, notation or renderer changes were needed.** All 26 functions of the app and all 13 of the simulator have CEL bodies, and every target translates them.

## How it departs from the sketch

The sketch (`content/examples/imageproc.json`) had three regions in `Editing`: a panel with tabs (`Adjust`, `Filters`, `Export`), a preview (`Current`, `Rendering`) and a job (`None`, `Running`).

- **Preview and job are one region, `Work`.** Here every change of a filter is a job, so there is one kind of request, not a fast preview and a slow full-size render. With two kinds, the sketch's two regions are right, and each one would keep its own `latest`.
- **No panel tabs.** Tabs that show one panel or another are presentation. Everything fits on one screen, so they were not needed.
- **New:** `OpenFailed`, `Cancelled` and `Failed`, the `Compare` region and the export states. The sketch did not show its error paths.
- **No history of parameter snapshots** (undo). It belongs to a text editor or drawing app, where it is the main point. Here it would only make the example longer.
- **Ports renamed:** `Storage` became `Files` (`open`, `save`), and `Compute` became `Worker` (`process`, `cancel`). `render{size}` was left out.

## The simulator

`ImageSim` plays the file dialog, the disk and the worker. The worker works on one job at a time, a quarter every 250 ms. A job that has not started yet can be cancelled. **A job that is under way cannot be stopped**, as with many image libraries. So if you press + twice quickly, the first result still arrives. It arrives late, and the app drops it. That makes latest wins visible in live play: watch "Late answers dropped so far".

The panel can also make the next job fail ("out of memory"), offer a file that cannot be decoded, cancel the dialog, and fill the disk so that an export fails.

![Live, with the simulated worker at the right](docs/screens/image-qml-live.png)

*Live with the simulator: the blur is half done.*

## Conformance

| | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|
| 6 golden scripts, 85 steps | 6/6 | 6/6 | 6/6 |
| Live script against the simulator (51 + 51 steps) | same as reference | same as reference | same as reference |

The six scripts, between them, enter every state and take every transition:

| Script | What it checks |
|---|---|
| `happy` | open, blur, step, compare (hold to see before), export, close |
| `latest-wins` | three quick changes; a late progress, a late result and a late failure are dropped; a late result after `Done` too |
| `cancel-retry` | cancel, a late result after it, retry, a failed job, retry again |
| `open-errors` | a file that cannot be decoded, a cancelled dialog, Close while `Busy` (it cancels), a late answer after Close |
| `export-fails` | disk full, then success; the parameters change during an export; Export waits for `Done` |
| `limits` | the stepper stops at each filter's limits; each filter keeps its own value |

Four invariants are checked after every step: `editingHasSource`, `busyHasRequest`, `doneIsCurrent` and `savingHasResult`.

## Decisions I made

1. **The filter is data, not a state.** Choosing a filter changes the stepper's label and number, not which events are accepted or which panels exist. It is also a value that goes to the worker. With a state per filter, the request would have to be built from the configuration.
2. **A new request cancels the one in flight, and the app still drops stale answers.** A cancel is advice: the worker may already have finished. Either half alone is not enough.
3. **Request ids are never reused.** `latest` survives Close. Otherwise request 1 of the second image could accept a late result of request 1 of the first.
4. **Transitions with a target are written on each `Work` and `Export` state, not once on the region.** On the region they leave the region, and so the whole of `Editing`, as in SCXML. My first draft did that, and the scripts caught it: exporting reset `Compare`, and a step of the parameter reset `Export`. Transitions without a target (Choose, More, Less, dropping late answers) are on the region.
5. **Steppers, not sliders.** A slider would be a new built-in view component in three renderers, and a drag would send many requests (latest wins would handle that). Steppers need only `Button`.
6. **A stand-in for the pixels.** `Picture` shows the handle, the file name or the filter, and a fill that hints at the filter (pale for blur, dark blue for sharpen, black for threshold). Drawing real pixels would need an image source in each host (a QML image provider, a texture in egui) and real decoding and filtering in the adapters. The model would stay the same, because it only ever passes handles.
7. **One button per event in the view.** Open and Retry are each accepted in two states. They are drawn once and shown while their event would fire (`visible: /enabled/Open`). In live play, the hosts press the first button in the click map that sends the event. With two Open buttons, that was sometimes a hidden one, and the live script stopped.
8. **Two error fields.** `error` holds why an open or the newest job failed. The two never show at once, because `OpenFailed` and `Editing` are exclusive. An export can fail while a job fails, so `save_error` is separate.
9. **Handles are never released.** A real adapter needs `Files.release` and `Worker.release`, or it leaks one image per request. I left them out to keep the example short. They are two more commands, sent by Close and by `accept` for the replaced result.
10. **The after-image message is called `Edited`.** I first called it `Result`, which broke the Rust build, because it hides Rust's `Result`. The generator could rename such messages. I renamed this one in the spec instead.

## Try it

- In the browser: C++ + QML at `image-cpp/image_app.html`, Rust + egui at `image-egui/`.
- Press Open, then pick `photo.jpg` in the panel on the right. Choose Blur and press + twice quickly: the first result is dropped.
- "One at a time", then hold "Hold to see before".
- "Fail the next job" and "Fill the disk" show the error paths.
