# Notation v0 and the reference interpreter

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

A **state** may have `states` (children; exclusive by default), `parallel: true`, `initial`, `entry`, `exit`, `on: {Event: branch or [branches]}`, `always: [branches]`, `after: {ms, …branch}`, and `component` plus `props` to nest a child component.

A **branch** is `{if: condition, do: actions, to: Target}`, where every part is optional. A branch without `to` is an internal transition. Branches listed under one event are tried in order.

A **condition** is a function name, `{in: State}`, or `all` / `any` / `not` / `implies` of conditions. Invariants may also refer into a child as `{in: Child/State}`.

An **action** is one of these:

- a function name, which returns the new record;
- `{emit: Port.command, with: …}`;
- `{raise: Event}`;
- `{output: Name, with: …}`;
- `{tell: ChildState, event: E}`.

`with` is either a function returning the payload or a literal.

The Mastermind and HMI specs on this page are the complete examples. The HMI uses all of it: four parallel regions, a nested `Workout` component with props and an output, timers, internal events, ports and invariants.

## How it maps to SCXML later

| Notation v0 | SCXML |
|---|---|
| `states`, `parallel`, `initial` | `<state>`, `<parallel>`, `initial` |
| `on`, `always`, `if`, `to` | `<transition event cond target>`; eventless transitions have no `event` |
| `after: {ms}` | `<send delay>` on entry plus `<cancel>` on exit |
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

The outside world is a **script**: view intents, port events, and `advance: ms` for the virtual clock. Each run produces a JSON-lines **trace**: event, source, fired transitions, commands sent, data changed, and the active configuration of every component. The trace is compared with a stored golden trace.

```
python3 -m rcm all            # run every script, compare with golden traces
python3 -m rcm check SPEC     # validate and print the state tree
python3 tests/test_rules.py   # timers, stale timers, write conflict, validator
```

Seven scripts (two for Mastermind, five for the HMI) and six rule checks all pass. A C++/Qt implementation is conforming when it reproduces the same seven traces.

## What building it taught us

- **The invariants caught a real spec bug.** In the first HMI draft, pressing Resume while the emergency stop was still pressed restarted the countdown. Three seconds later the machine engaged the motor during a stop. The trace marked the violated invariant `setOnlyWhenSafe` at that step. The fix shows strict ownership working as intended. The Workout component cannot see the parent's Safety region, so the parent passes `safe` down as a prop, and Workout guards Resume with it. The script `estop-early` now keeps this from coming back.
- **Duplicate commands become visible.** On an e-stop, both the Safety region and the paused Workout send `Device.release`. That is harmless if the command is idempotent, but the trace makes the question explicit. Whether a port command may repeat belongs in the port's contract.
- **YAML 1.1 reads `on:` as `true`.** The loader uses YAML 1.2 booleans so that `on`, `off` and `yes` stay plain words. This matters for SCXML-like specs, where `on` and `off` are common state names.

## Limits of v0

- Replicate is not implemented yet, so the platformer and mail client cannot be written in v0.
- There is no history; it would be written with data, as the formalism prescribes.
- Invariants are checked only on the top component.
- Port events go to every active component that declares them. View intents go to every active component that accepts them. A later version should route an intent to the component that owns the view element it came from.
- Function bodies are per language. A small portable expression language would remove that, at the cost of a second language to define.
