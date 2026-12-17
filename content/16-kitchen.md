# Replicate: kitchen timers

![Egg rings while Tea runs](docs/screens/kitchen-qml-egg-rings.png) ![Both ring](docs/screens/kitchen-qml-both-ring.png) ![Pasta runs, Tea waits](docs/screens/kitchen-qml-pasta.png)

*Python + QML replay of `specs/kitchen/scripts/two-timers.yaml`: Egg rings while Tea is still running; both ring; Egg removed, Pasta added and running.*

Until now a state could hold **one** child component (Nest). Many programs need a child **per item of a list**: one enemy per enemy, one row per mail, one shape per shape. That is the second composition, **Replicate**. The kitchen timers are its smallest example: a board of timers, each a `Timer` component with its own statechart (Ready, Running, Paused, Ringing) and its own clock.

## The notation

```yaml
Board:
  replicate: {component: Timer, over: timers, key: id}
```

| Part | Meaning |
|---|---|
| `component` | The child component, as for Nest. |
| `over` | A repeated message field of the parent's record. There is one child per item. |
| `key` | A field of the item that names its child. Keys must be unique in the list. The child's path is `Board[3]`. |
| `props` (optional) | A function from the item (input `item`) to the child's props. Without it, the item itself is the props. |

A replicating state has no child states.

## What happens, step by step

The list in the record decides which children exist. After entering the state, and after every step while it is active, the engine **reconciles**:

1. keys that are gone: their child is stopped (exit actions run, timers are dropped);
2. the children are put in list order;
3. new keys get a child, which is started;
4. every child gets new props from its item.

So adding and removing a timer is just a change to `timers` by a CEL function. Nothing in the spec says "create" or "destroy".

## Talking to the children

- **Up.** A child's output reaches the parent as `Board.<output>`, here `Board.rang`. The handler's functions get the child's key as the input `key`.
- **Down, to one.** `{tell: Board, key: pickedId, event: Reset}`. `pickedId` is a function of the new kind `key`: it returns an int or a string.
- **Down, to all.** `{tell: Board, event: Hush}` without `key` sends to every child, in list order. That is *Hush all*.
- **From the view.** A view embeds the replicating state with `Embed`. Each target draws the child's view once per instance, and each button sends to its own instance. A script names the instance with `target: "Board[1]"`.

The view-model shows the children at `/children/Board` as a list of `{key, path, vm}`. It is `[]` while the board is active with no items.

## Conformance

| | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|
| `two-timers` (32 steps) | same trace | same trace | same trace |

All three engines implement Replicate. The CEL translators to C++ and Rust gained list comprehensions (`filter`, `map`, `all`, `exists`, `exists_one`) on the way, because removing a timer is `d.timers.filter(t, t.id != ev.id)`.

## Decisions I made

1. **Children are ordered by the list, after any other children.** This makes traces and the drawn order the same on every target.
2. **A duplicate key is an error**, not "the last one wins". Silent merging would hide a bug in the parent's functions.
3. **A tell without `key` goes to every instance.** The alternative, an error, would need a separate broadcast action.
4. **Keys are text in paths and traces.** An int key `3` and a string key `"3"` name the same child.
