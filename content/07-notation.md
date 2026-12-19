# Notation and the reference interpreter

## The notation

A component is one YAML file. Structure is portable and is shared by every implementation. Guards and actions are **named pure functions**. Each has a one-line contract in the spec and one implementation per language, and traces check that the implementations agree.

| Key | Holds |
|---|---|
| `component`, `doc` | Name and one-line purpose |
| `props` | Read-only inputs from the parent (name: type) |
| `data` | The record: `field: {type, init}` |
| `events` | Intents the component accepts, with payload types |
| `outputs` | Events it sends to its parent |
| `ports` | `Port: {commands: {…}, events: {…}}` |
| `internal` | Events raised and handled inside the component |
| `components` | Child components by name and file |
| `functions` | Contract of every guard, action and payload function |
| `implementation` | File implementing the functions, per language |
| `invariants` | Conditions that must hold after every step |
| `root` | The statechart |

A **state** may have `states` (children; exclusive by default), `parallel: true`, `initial`, `entry`, `exit`, `on: {Event: branch or [branches]}`, `always: [branches]`, `after: {ms, …branch}` (`ms` is a whole number written in the spec, never computed), `history: shallow` or `history: deep`, and `component` plus `props` to nest a child component, or `replicate: {component, over, key, props?}` for one child per item of a list (chapter *Replicate: kitchen timers*).

A **branch** is `{if: condition, do: actions, to: Target}`, where every part is optional. A branch without `to` is an internal transition. Branches listed under one event are tried in order. With `history: true` the branch enters its target through the target's history: the states that were active in it when it was last left (only its child for `shallow`, every atomic state inside it for `deep`), or its initial states if it has no history yet.

A **condition** is a function name, `{in: State}`, or `all` / `any` / `not` / `implies` of conditions. Invariants may also refer into a child as `{in: Child/State}`.

An **action** is one of these:

- a function name, which returns the new record;
- `{emit: Port.command, with: …}`;
- `{raise: Event}`;
- `{output: Name, with: …}`;
- `{tell: ChildState, event: E}`; for a replicating state, `key: fn` picks one instance, and without it every instance gets the event;
- `{clear: State}`, which forgets the history of that state and of every state inside it (Harel's `clh`).

`with` is either a function returning the payload or a literal.

> **Functions must be pure.** A guard, action or payload function computes its result from its inputs only: the data, the event payload, props, the configuration and the time of the step. It may not read the system clock, random numbers, files, the environment or the network, and it may not keep state between calls. Reading the clock inside an action (`time.time()`, `Date.now()`) is the most common slip. Use `now()` instead. For anything else, ask a port and store the answer. `rcm` scans native Python implementations and rejects a spec that breaks this rule (chapter *A structure theorem*, section *Purity, ports and time*).

**`now()`** returns the wall-clock time of the current step: the time its event arrived, or a timer's due time. It is Unix time in UTC, to the millisecond, and every function in the step sees the same value.
- **In CEL** it is the built-in function `now()`, of type `timestamp`. It compares with stored times (`now() > d.due`), subtracts to a `duration`, and takes a time zone in calendar functions (`now().getDayOfWeek("Europe/Paris")`).
- **In Python** it is `c.now()`, which returns a UTC `datetime`.
- **In the data** a time is a `google.protobuf.Timestamp` field, kept in its JSON form (`"2026-12-19T09:30:00Z"`). A Python function may return a `datetime`, and `rcm` converts it.
- **The clock can jump.** Timers run on elapsed time and are never moved. Use `after:` to time things, and `now()` for dates.

The Mastermind and HMI specs on this page are the complete examples. The HMI uses all of it: four parallel regions, a nested `Workout` component with props and an output, timers, internal events, ports and invariants.

## v0.2: types in protobuf, function bodies in CEL

A component may declare `types: {proto, package, record}`. Then:

- **Types.** The data record, event payloads and port messages are protobuf messages, so every target gets generated types for free. Values are still kept and traced in protobuf's JSON form (enum values as names), and each one is parsed into its message type at every boundary. That parse is the runtime type check.
- **Functions.** Every function has a signature and a contract. Its body is optional:

```yaml
place:
  kind: action                 # guard → bool, action → fields it changes, payload → a message
  in: {d: Data, ev: Place}      # d = the record, ev = the event payload, props = the parent's props
  contract: "draft := draft + [ev.colour]"
  cel: '{"draft": d.draft + [ev.colour]}'
submit:
  kind: action
  in: {d: Data}
  contract: |
    black := positions where draft and secret agree; white := common colours − black
    guesses += Guess{pegs: draft, black, white}; draft := []
  # no cel: each target writes this one natively
```

- **CEL bodies** are compiled and type-checked against the declared inputs when the spec loads, and every target uses them unchanged. The Python interpreter uses Google's official `cel-expr-python`, which wraps the C++ implementation a Qt target would use.
- **Functions without a CEL body** are written natively by whoever builds that target. `python3 -m rcm check SPEC` lists which functions are `cel` and which need a `native` body, as the implementer's checklist.
- **An action returns only the fields it changes.** Returning the whole record is also fine.

**Mastermind after conversion:** 7 of 9 functions have CEL bodies. The two left native are `unplace` (core CEL has no list slicing) and `submit` (its scoring is index-wise counting). Both golden traces are unchanged byte for byte, so the CEL bodies behave exactly like the Python functions they replaced. Two new rule checks confirm that a type error in a CEL body is caught at load and that an invalid payload (the colour `purple`) is rejected at run time.

The HMI spec is still untyped (v0). Both forms run side by side.

## How it maps to SCXML later

| Notation v0 | SCXML |
|---|---|
| `states`, `parallel`, `initial` | `<state>`, `<parallel>`, `initial` |
| `on`, `always`, `if`, `to` | `<transition event cond target>`; eventless transitions have no `event` |
| `after: {ms}` | `<send delay>` on entry plus `<cancel>` on exit |
| `history: shallow / deep`, `history: true` | `<history type>` as a target; `clear` has no equivalent (watch-me emulates it with flags) |
| `entry`, `exit` | `<onentry>`, `<onexit>` |
| `emit`, `raise` | `<send>` to an I/O processor, `<raise>` |
| Nested `component` | `<invoke>` of another SCXML document |
| `data`, function contracts, `ports` as declarations, `invariants`, `props` | No direct equivalent: the datamodel is untyped and there are no port or invariant declarations |

## The reference interpreter

`rcm/` is about 550 lines of Python plus a 110-line command line. It implements:

- the step rule from *The formalism*, including the region write-conflict rule;
- timers scoped to states, where a stale timer is ignored even if its state was re-entered;
- Nest and Wire: props down, outputs up, `tell` to a child;
- a validator for undeclared events, unknown targets and missing functions;
- invariants checked after every step.

The outside world is a **script**: view intents, port events, `advance: ms` for the virtual clock, and `clock: "2026-12-19T09:30:00Z"` for the wall clock. As the first step, `clock` sets the start date. Later, it makes the wall clock jump. Without one the wall clock starts at the Unix epoch, and traces leave it out. Otherwise every trace step records its wall time as `wall`. Each run produces a JSON-lines **trace**: event, source, fired transitions, commands sent, data changed, and the active configuration of every component. The trace is compared with a stored golden trace.

```
python3 -m rcm all            # run every script, compare with golden traces
python3 -m rcm check SPEC     # validate and print the state tree
python3 tests/test_rules.py   # timers, stale timers, write conflict, validator
```

28 scripts (2 for Mastermind, 6 for the HMI, 9 for Blackjack, 10 for the watch, 1 for the kitchen timers) and the rule checks in `tests/test_rules.py` all pass. A target is conforming when it reproduces the same 28 traces; the C++ and Rust targets do.

## What building it taught us

- **The invariants caught a real spec bug.** In the first HMI draft, pressing Resume while the emergency stop was still pressed restarted the countdown. Three seconds later the machine engaged the motor during a stop. The trace marked the violated invariant `setOnlyWhenSafe` at that step. The fix shows strict ownership working as intended. The Workout component cannot see the parent's Safety region, so the parent passes `safe` down as a prop, and Workout guards Resume with it. The script `estop-early` now keeps this from coming back.
- **Duplicate commands become visible.** On an e-stop, both the Safety region and the paused Workout send `Device.release`. That is harmless if the command is idempotent, but the trace makes the question explicit. Whether a port command may repeat belongs in the port's contract.
- **YAML 1.1 reads `on:` as `true`.** The loader uses YAML 1.2 booleans so that `on`, `off` and `yes` stay plain words. This matters for SCXML-like specs, where `on` and `off` are common state names.

## Limits of v0

- Invariants are checked only on the top component.
- Port events go to every active component that declares them. View intents go to every active component that accepts them. A later version should route an intent to the component that owns the view element it came from.
- The HMI spec does not yet use protobuf types and CEL bodies.
