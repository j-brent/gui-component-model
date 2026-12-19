# The formalism

Working name: **reactive component model**. A program is one *component*. A component is built from six primitives and may contain other components.

## The six primitives

| Primitive | What it is | Taken from |
|---|---|---|
| **Event** | A named message with a typed payload, stamped with the wall-clock time it happened. The *only* way anything reaches the program: taps, key presses, timer expiries, network replies, sensor readings. | Statecharts, Elm messages |
| **State** | A node in a statechart: the finite control part. The set of active states is the *configuration*. | Harel statecharts |
| **Data** | One typed value (a record) holding everything that is not a mode: text, lists, numbers, positions. | Extended state machines, Elm `Model` |
| **Transition** | `source --event [guard] / action--> target`. The guard reads data, payload, configuration and the event's time (`now()`). The action is a pure function from data, payload and the event's time to new data plus a list of commands. | Statecharts, SCXML |
| **View** | A pure function from (configuration, data) to a tree of elements. Elements carry bindings that emit events. | Elm `view`, declarative UI |
| **Port** | A named boundary to the outside world: *commands* go out, *events* come back. An *adapter* implements a port for one platform. | Ports & adapters, Elm `Cmd`/`Sub` |

Randomness, files, network, hardware and the clipboard are all ports. Time comes in two ways. Timers run on elapsed time, scoped to states. The wall-clock time of each event is stamped on it, and functions read it with `now()`. The core never reads the system clock or rolls a die itself, and the trace records every event and its time. That is what makes it deterministic. [[src:cockburn]] [[src:elmfx]]

## Properties of a state

| Property | Meaning |
|---|---|
| `id` | Unique path name, e.g. `alive/main/displays/stopwatch`. |
| `kind` | `atomic` (no children), `xor` (exactly one child active) or `and` (all children active, called *regions*). |
| `initial` | For `xor`: which child is entered by default. |
| `entry`, `exit` | Actions run when the state becomes active or inactive. |
| `timers`, `subscriptions` | Port activity scoped to the state: started on entry, cancelled on exit, automatically. "2 min in date" is a timer owned by `date`. |
| `view` | Optional fragment, composed into the parent's view where the state is active. |
| `invariant` | Optional predicate over data that must hold while the state is active. Used for testing, not for behaviour. |
| `transitions` | Outgoing transitions, in priority order. |

That is the whole list. In particular, a state holds no data of its own. Data lives in one place, the component's record. This keeps the "what is true now" question answerable from a single value.

## The rule for state vs data

Make a distinction a **control state** only if it changes at least one of these:

1. **Which events are accepted.** For example, *Pause* is only meaningful while running.
2. **The structure of the view.** Which screens or panels exist, not what text they show.
3. **Which timers, subscriptions or ports are active.** For example, telemetry is only subscribed during a workout.

Otherwise it is **data**. Two further rules:

- *Unbounded or large sets are data.* The number of split hands, enemies or open documents is data, even when each item has modes of its own (see *Replicate* below).
- *Derived values are never stored.* `dirty = buffer ≠ saved`, `canHit`, `available_actions()` are computed from state. In the formalism they are the set of transitions currently enabled.

## One step (run to completion)

1. Take the next event. Internal events raised by actions come before external ones.
2. **Select.** Starting from each active atomic state and moving outward, pick the first transition whose event matches and whose guard holds. An inner state takes priority over its ancestors. Each parallel region may contribute one transition. Guards are evaluated on the state *before* the step.
3. **Fire.** Exit states innermost first, run the transition actions, then enter target states outermost first. Exiting a state cancels its timers and subscriptions; entering starts them.
4. **Settle.** Take *eventless* transitions (guard only) until none is enabled. They are how decisions are written, such as "after dealing, if blackjack go to RoundOver".
5. **Render** `view(configuration, data)`. The toolkit diffs it against the screen.
6. **Emit** the collected commands to the adapters. Their results arrive later as new events (back to step 1).

No event is processed in the middle of another. With the same initial state and the same event sequence, every conforming implementation produces the same sequence of configurations, data, views and commands. **That trace is the specification.** Your watch-me repo already checks its hosts this way, by replaying a walk and comparing the event log. [[src:scxml]] [[src:watchme]]

## Composition: four operators

| Operator | Statechart meaning | Typical use |
|---|---|---|
| **Nest** | A component becomes the inside of an `xor` state. It is active only while that state is. | A screen within the app, a dialog within a screen |
| **Parallel** | A component becomes a region of an `and` state. It is always active alongside its siblings. | Device link beside the session, light beside the watch display |
| **Replicate** | One instance per element of a collection in data, each with its own configuration. | Enemies, tabs, split hands, list rows with their own modes |
| **Wire** | Map a child's outgoing events to the parent's events and pass the child read-only *props*. | Every parent–child connection |

A component's **interface** is therefore: props in, events out, ports required. Its statechart, data and view are private. Components never share data; they talk through events. This is the PAC agent idea, with Elm's message passing as the only channel. [[src:pac87]] [[src:elm]]

## The mathematical core

- The whole program is a deterministic **Mealy machine**: states `S = Config × Data`, inputs `Event`, outputs `View × Command*`, and one step function `δ : S × Event → S × Output`.
- The set of configurations is finite. A statechart is a compact way to write it: an `xor` state is a **sum** (disjoint union) of its children's configurations, an `and` state is a **product**. Nest and Parallel are therefore sum and product. Replicate is a finite map from keys to configurations, so its size is not fixed in advance, and for that reason it lives in Data.
- **Continuous time** fits as a hybrid automaton: control states are its modes, data holds the continuous variables, and a `tick(dt)` event applies a per-mode *flow* function (physics). Collisions and thresholds are guards. Henzinger's hybrid automata have exactly this structure; the step rule samples it at frame rate. [[src:henzinger96]]
- **History** (`H`, `H*`) is not primitive. It desugars to a data field written on exit plus a guarded initial transition. watch-me's `hv_*` flags for `clh(main*)` are exactly this desugaring, done by hand. [[src:watchme]]
