# Reuse ledger

What each existing formalism contributes, and what was deliberately left out to keep the model small.

| Source | Taken | Left out, and why |
|---|---|---|
| **Harel statecharts (1987)** [[src:harel09]] | Hierarchy (`xor`), orthogonality (`and`), guards, entry/exit actions, the `In(state)` condition | History as a primitive: desugared into data. Deep history: same. Broadcast between regions: replaced by explicit internal events. |
| **STATEMATE / SCXML semantics** [[src:harelnaamad]] [[src:scxml]] | Run-to-completion macrosteps, internal-before-external event queue, eventless transitions, innermost-first priority, document order | `<invoke>` (becomes Replicate or a port), event wildcards, the choice of datamodel languages, `<send>` delays (becomes a Clock port timer). The many incompatible statechart variants are the main risk here, so the model fixes *one* semantics and says so. [[src:beeck94]] |
| **UML state machines** | Nothing that statecharts and SCXML don't already give | Junction and choice pseudostates (guards do this), deferred events, do-activities (become state-scoped subscriptions), submachine states (= Nest) |
| **The Elm Architecture** [[src:elm]] [[src:elmfx]] | `update` as a pure step, `view` as a pure function, commands and subscriptions as *data* handed to a runtime | A single flat `Msg` type for everything. Here, events are routed through the statechart, which makes modes explicit instead of hidden in `case` branches. |
| **Ports and adapters (Cockburn, 2005)** [[src:cockburn]] | Every outside thing behind a named port; adapters swappable; tests drive the core through fake adapters | Layering vocabulary (primary/secondary). Here, a port is just a pair: commands out, events in. |
| **PAC (Coutaz, 1987)** [[src:pac87]] | A tree of agents, each with its own control and abstraction, which is the Nest/Replicate structure | The three-part split inside each agent: here a component already has state, data and view. |
| **Hybrid automata (Henzinger, 1996)** [[src:henzinger96]] | Modes plus continuous variables, flows per mode, jump guards: the meaning of `tick(dt)` | Formal verification machinery |
| **Seeheim / Arch** [[src:seeheim]] [[src:arch92]] | The line between toolkit and application. The model describes only the application side; toolkit widgets are *leaf components*. | Their layering into five boxes, which the six primitives replace |
| **Reactive systems (Harel & Pnueli, 1985)** [[src:harel85]] | The justification: GUI programs are reactive, so behaviour is a relation between event sequences and responses | — |

**Net result:** six primitives, one step rule, four composition operators, and two desugarings (history, derived values).
