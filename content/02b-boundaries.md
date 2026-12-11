# Boundaries of the model

These points came out of the first discussion round. They say what the model covers and what it leaves to the layers around it.

## Three layers

| Layer | Question it answers | Examples of decisions that belong here |
|---|---|---|
| **Model** | What does the program *do*? | Primitives, the step rule, composition, what is state and what is data |
| **Notation** | How is a model written down? | Our own minimal notation (v0, below); a later mapping to SCXML |
| **Environment** | How does one implementation run it? | Language, toolkit, threads, how views are organised, adapters for each port |

Every question about the project should be placed in one layer first. Questions in the notation or environment layers do not change what the model can describe.

## Components and states

A **state** is a mode *inside* a component (`Editing`, `Saving`). A **component** is the self-contained unit that has modes:

- its own statechart, data record and view;
- an interface: **props** it receives (read-only data), **events** it accepts, **outputs** it emits, and **ports** it needs.

Components contain states. A component can be placed inside a state of another component (*Nest*) or repeated per item of a list (*Replicate*). The whole program is the top component. The component is the unit of reuse and re-implementation; a state on its own is not.

**Ownership is strict.** Each component owns its data. Another component sees it only as props passed down by a common parent, and asks for changes by sending events. There is no store shared between components. Inside one component, all states read and write the component's single record.

## Concurrency

- **Inside the model there is none.** One event is processed completely before the next one starts (run to completion), so there are no data races by construction.
- **Parallel regions are logical, not threads.** All regions react to the same event within one step, in document order, and guards see the state from *before* the step. **Rule:** two transitions taken in the same step must not write the same data field. An implementation should report a conflict as an error, as the reference interpreter does.
- **The world outside is truly concurrent.** Timers, network replies and sensor readings can arrive in any order. The environment puts them in one queue, so their arrival order becomes part of the input. Each order gives a different, still deterministic, trace.
- **Implementations may use threads** (a render thread, a worker pool for filters), but anything they produce re-enters the model as an event through that queue.
- **Not expressible:** two components running truly in parallel on shared memory. Strict ownership already rules this out.

## Where events come from

Inside the model all events are the same kind of thing: a name plus a payload, processed by the same step rule. What matters is their *level*:

- **Intents from the view.** The toolkit turns raw input (a key press, a tap at x, y) into an intent such as `Save` or `Place(red)`. Raw input normally stays in the environment. The exception is when raw input *is* the meaning: the watch's buttons, a game controller.
- **Events through ports.** Timers, network replies, peripherals and the OS ("battery low", "app suspended") each arrive through a named port.
- **Internal events.** Raised by actions, or output by a child component.

Every event carries its source (`view`, `port:<name>`, `timer`, `internal`, `child:<state>`) in the trace. This is what lets tests replace the world with a script. It also gives the classification its "touches the outside world" axis.

## The environment

The environment is everything the model assumes but does not describe. It provides four things:

1. **An event loop with one queue.**
2. **A step runner:** an interpreter of the spec, or code generated from it.
3. **A renderer** that turns the view description into pixels and raw input into intents.
4. **One adapter per port:** how a file is read in Qt, in Python or in a browser.

The test for where a piece of code belongs: **if it decides *what happens*, it is model. If it decides *how something looks* or *how to talk to the platform*, it is environment.** In Qt apps much JavaScript in QML (enabling buttons, choosing the next page) is model logic living in the environment, which is why it would have to be rewritten for a Python version.

Model logic can still exist in several languages. Either one shared spec is interpreted everywhere (watch-me's approach with SCXML), or the logic is re-implemented in each language and checked by comparing traces. In notation v0, structure is shared and portable, and guards and actions are named pure functions with a one-line contract, implemented per language and checked by traces.
