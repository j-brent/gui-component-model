# How this relates to Redux

Close relatives. At its core, our step function *is* a Redux reducer. Around that core, the model adds what Redux leaves to the programmer or to add-on libraries.

## What we share

- **The central equation.** A Redux reducer has the signature `(previousState, action) => newState` and must be pure and predictable. Ours is `(configuration, data, event) → (configuration′, data′, commands)`. [[src:reduxreducers]]
- **No hidden inputs.** Reducers must not do asynchronous work, calculate random values or cause other side effects. That is the same reason Random and Clock are ports in our model, not function calls. [[src:reduxconcepts]]
- **A common ancestor.** Redux was inspired by the Elm Architecture, which is also one of our sources. [[src:elm]]
- **History you get for free.** Redux keeps old state objects, which immutability makes cheap. We record the sequence of events and the fields each one changed: the trace. Both give the same thing: the same inputs produce the same history, and a run can be replayed. Our replays are what let us check Python, C++ and Rust against each other.

## Where we differ

| | Redux | This model |
|---|---|---|
| **Modes** | One undifferentiated state object. The official style guide advises treating reducers as state machines, where current state *and* action decide what happens. [[src:reduxstyle]] | A statechart for modes and a record for data. The state-machine advice is the structure itself. |
| **Effects** | Kept out of reducers and handled in middleware (redux-thunk, redux-saga), so some behaviour lives outside the reducer. | Commands to ports are outputs of the step and appear in the trace. This is the "state + event = new state + effects" form, which David Khourshid contrasts with Redux's "half a pattern". [[src:halfpattern]] |
| **Time** | No built-in notion of "2 seconds in this state". | Timers owned by states, cancelled automatically when the state is left. |
| **"Can I do this now?"** | Any action can be dispatched at any time; a reducer that does not care returns the state unchanged. | `/enabled` is derived from the statechart, so the Submit button greys itself out. |
| **Ownership** | One global store, split into slices; every action passes through every reducer. | Strict ownership: each component owns its data, props go down and events go up, so components can be replaced one at a time. |
| **Scope** | A JavaScript library. | A language-neutral spec, with a view format, types and conformance traces across Python, C++ and Rust. |

## In one line

This model is roughly **Redux's reducer**, plus four things: the modes pulled out into a **statechart** (the XState idea), effects returned as **outputs** (the Elm idea), I/O behind **ports**, and **strict ownership** instead of a global store.
