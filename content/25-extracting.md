# Extracting a model from an existing app

Suppose an application already exists. It is large, its behaviour depends on configuration values read at launch, and you have the source and can build, test and run it. This chapter lists the steps to extract a component model from it, a little at a time.

The main idea is to **record what the real app does, replay the same inputs through the model, and compare the two after every small addition**. The source suggests what the model should be. The recordings decide whether it is right.

The method has been tried on a small app written for the purpose (chapter *Recordings and the comparer*), not yet on a real application. The recorder has to be written for each app (see *What exists and what is missing*).

## Set up the feedback loop

**1. Set the boundary.** List everything outside the app: files, network, devices, clock, random numbers and settings. Each becomes a port. Treat a complex widget, such as a text editor or a 3D viewport, as an opaque leaf: model what goes in and out, not the inside.

**2. Inventory the configuration.** Find every value read at launch, its default and where it is used. List them in an inventory file (chapter *Coverage of the recordings*), and sort each one by its effect:

| Effect | Example | In the model |
|---|---|---|
| Looks only | Theme, font | Left out: it belongs to the environment |
| How to reach something | Server address, folder | Left out: the port's adapter uses it |
| A number or limit | Maximum retries, timeout | A read-only value. A configurable timeout needs a clock port, because `after` takes only a fixed number of milliseconds |
| Changes behaviour | Feature flag, user role | A read-only value, used in guards or to choose a state |

**3. Freeze one baseline configuration.** Choose a common one and save it with fixed test data. Use only this one until step 10.

**4. Make the app repeatable.** Control the clock, the random numbers and the replies from outside. Run the same scenario twice. If the two recordings differ, fix that first.

**5. Add a recorder to the app**, preferably at a central point such as the event dispatcher. It logs:

- the configuration, once at launch;
- each event, with its payload, its time and its source (view, port or timer);
- the commands sent out;
- the visible result: current screen, open dialogs, enabled buttons and key values.

The format is in *Recordings and the comparer*.

**6. Write the map and run the comparer.** The map says what the app's names are in the model. `python3 -m rcm compare` replays a recording through the model and reports the first difference. A recording ends as *match*, *mismatch* or *not modelled yet*. Without the third result, a partial model would either fail all the time or hide its gaps.

- It compares only what can be observed in both: commands, and the visible result mapped to states and data. The app cannot supply the model's internal names, such as those in `fired`.
- It stops at the first input that the map does not name. After it the model may be in the wrong state, so later results mean nothing.

## Build the model in small slices

**7. Start with a tiny model:** startup, the main screen and one action. Get it to match a recording before going further. This tests the whole loop while mistakes are cheap.

**8. List the slices and put them in order.** Outline the top-level screens and modes, add the app's events, commands and visible values to the inventory, then rank the user's tasks by importance and risk. A good slice is one task, such as *open a file*, including its failure and cancel paths.

**9. Repeat this loop for each slice:**

1. **Record** the task in the app, including failure, cancel and late replies.
2. **Read** the handlers involved. Look for hidden modes: flags like `isSaving`, conditions on what is enabled or visible, timers and callbacks.
3. **Sort** what you find with the rule for state vs data (*The formalism*). It is a state if it changes which events are accepted, which panels exist, or which timers and ports are active. Otherwise it is data. Values that can be calculated are not stored.
4. **Add** the events, states, transitions, data and port messages. Logic that is hard to translate can stay a native function with a one-line contract.
5. **Check** with `python3 -m rcm check SPEC`, then add the new names to the map and compare *all* recordings, not only the new one.
6. **Explain each mismatch.** Either the model is wrong, the recorder missed something, or the app has a bug. Model the app as it is, and keep a separate list of suspected bugs.
7. **Predict** the result of a scenario you have not recorded, then try it in the app. This catches a model that only fits its examples.
8. **Commit** the model and the recordings together.

**10. Add configuration one value at a time.** Pass the values in at launch as a typed event (see below). Change one value that affects behaviour, record the affected scenarios again and update the model. Then test pairs of values that are used in the same code, and missing and invalid values.

**11. Restructure as the model grows.** Split out a child component when part of the app has modes of its own and a narrow interface. Use parallel regions for independent behaviour and Replicate for list items. The recordings must still match afterwards.

## Finish and keep it correct

**12. Explore at random.** `python3 -m rcm explore` sends random valid events to both the app and the model, and cuts each mismatch down to a short recording. Keep it with the others as a test.

**13. Measure what is missing.** `python3 -m rcm coverage` lists the events, commands, visible values and configuration values that are not modelled, and the transitions that no recording reaches. Stop when the rest is out of scope on purpose and written down.

**14. Run the comparison in CI.** A change to the app that alters its behaviour must then update the model too.

## Launch configuration in the notation

The interpreter cannot pass props to the top component. No engine change is needed, though: a small top component waits for the configuration as a port event, then passes it down as props.

```yaml
component: App
types: {proto: app.proto, package: app, record: AppData}
data: {settings: null}
ports:
  Config: {events: {loaded: Settings}}
components: {Main: main.yaml}
functions:
  keepSettings: {kind: action, in: {ev: Settings}, contract: "settings := ev", cel: '{"settings": ev}'}
  mainProps: {kind: payload, in: {d: AppData}, out: Settings, contract: "-> settings", cel: 'd.settings'}
root:
  initial: Booting
  states:
    Booting: {on: {Config.loaded: {do: keepSettings, to: Running}}}
    Running: {component: Main, props: mainProps}
```

Inside `Main`, a guard reads a value as `props.readOnly`. Every script starts with the configuration it was recorded under, so the same scenario can be replayed under several:

```yaml
- {port: Config.loaded, with: {maxRetries: 3, readOnly: true}}
- view: Edit
```

`Main` cannot change its props, which matches values that are read only at launch. If the app also reads a value again later, that is a second port event.

## What exists and what is missing

| Part | Status |
|---|---|
| Notation, scripts, invariants, `rcm check` | Ready |
| `rcm viz` | Ready. Use it to review the model with people who know the app |
| Recording format, map and `rcm compare` | Ready (chapter *Recordings and the comparer*) |
| Recorder | Write one for each app or toolkit. The example app has one of about 20 lines |
| `rcm coverage` (step 13) | Ready (chapter *Coverage of the recordings*). You write the inventory of the app |
| `rcm explore` (step 12) | Ready (chapter *Exploring at random*). The app needs a way to be driven, about 20 lines on top of the recorder |

**Golden traces are not app recordings.** `rcm` writes golden traces from the model, so they show that the model has changed, not that it matches the app. Keep the recordings in a folder of their own, and never regenerate them from the model.
