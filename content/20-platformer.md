# A platformer: continuous time

![Stomping g1](docs/screens/platformer-qml-stomp.png) ![On the right ledge, three coins](docs/screens/platformer-qml-ledge.png) ![Ouch](docs/screens/platformer-qml-ouch.png) ![Rust: paused in mid-air](docs/screens/platformer-egui-paused.png)

*Python + QML replays: landing on g1 squashes it (`stomp`); on the right ledge with three coins, next to g3 (`win`); running into g1 from the side (`lose-lives`). Last: the Rust app, paused in mid-air (`pause`).*

The coverage chapter called the platformer the one program that strains the model: "not in meaning but in the number of steps per second it requires". This chapter builds a tiny one: one screen, five platforms, five coins, three enemies, a pit, a flag and three lives. You run with A and D and jump with W. Landing on an enemy squashes it; touching one from the side, or falling into the pit, costs a life.

## How the model reads it

The formalism says continuous time fits as a hybrid automaton: modes are states, the continuous values are data, a tick applies the flow, and collisions are guards. The platformer is written exactly that way.

| Hybrid automaton | In `specs/platformer/platformer.yaml` |
|---|---|
| Continuous variables | `x`, `y`, `vx`, `vy` of the player and `x`, `vx` of each enemy, in the record |
| The flow, sampled | The region `Clock`: its state `Ticking` is re-entered every 50 ms, and the transition runs `[steer, walk, fall, land, patrol, collect]` |
| Modes | `Standing`, `Running`, `Jumping`, `Falling`; `Paused` and `Dead` stop the flow, because the clock is not active in them |
| Guards on the values | `onGround`, `rising`, `moving` move the player between modes; `stomping`, `hurt`, `fellOut`, `atFlag` are the collisions |

```
Platformer
  Title
  Game (parallel)
    Run:       Playing (parallel: Clock/Ticking, Player: Standing Running Jumping Falling), Paused, Dead, LifeLost
    Enemies:   replicate Enemy over enemies   (each: Walking, Stomped, Gone)
  GameOver
  Won
```

Each enemy is an `Enemy` component, one per item of `enemies` (Replicate). Its position is the parent's data, because the parent's physics moves every enemy in one pass and checks every collision. The Enemy owns only its modes. When the player lands on it, the collision guard `stomping` fires a transition on `Playing` that tells that one instance `Stomp`, by its key. The Enemy lies flat for 0.6 s, then sends `gone`, and the parent removes its item, which stops the instance.

All arithmetic is on integers, in tenths of a pixel. Every engine therefore computes the same positions, bit for bit. The view gets whole pixels from the derived value `scene` and from the Enemy's props function `enemyProps`.

## What it took

| Needed by the platformer | What changed |
|---|---|
| Boxes at computed positions | **A new built-in view component, `Stage`**: an area of fixed size whose children are placed at their own `x`, `y` instead of being laid out. A `List` in a Stage is a layer (each item placed by its own `x`, `y`); an `Embed` in a Stage draws each child view where its root places itself. In QML (Python and C++ targets) and in egui. |
| A props function whose item type is not a props type | A fix in the Rust generator: the item message of a replicating state is now always a payload type (the kitchen passed by chance). |
| The physics in CEL | Nothing new. List macros, integer division, conditional actions and message construction were all there. All 28 functions are CEL; no target needed a native body. CEL has no unary minus in the translators, so a turn is `0 - e.vx`. |
| A frame clock | Nothing new: an `after` that re-enters its own state, in its own region so that re-entering does not reset the player's mode. |
| A collision that reaches one enemy | Nothing new: `tell` with a `key` function, as in the kitchen. |

`specs/platformer/ENGINE-CHANGES.md` lists the files and the tests re-run. No other app's generated code changed.

## Steps per second

One tick is one step, so the game needs **20 steps per second**. I measured how many each target can do: `Start`, then `advance: 120000` (2,400 ticks: the player stands, the enemies patrol), replayed headless with the full trace written, minus the start-up time of the same run without the advance. The machine has two 2.3 GHz Xeon cores, shared with other jobs; the range is the best and the worst of three runs.

| | Python (reference) | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|---|
| The level: 3 enemies | 180–215 | 185–200 | 740–1,010 | 7,300–9,200 |
| 32 enemies (a test copy of the level) | 53 | | | 1,900–2,000 |

What this shows:

- **Every target keeps up with this level.** Even the Python reference has about ten times the steps it needs.
- **The strain is real for the reference interpreter.** A step costs it about 4 ms plus about 0.5 ms per enemy (each enemy is also a child component that the engine reconciles after every step). At about 100 enemies it would fall below 20 steps per second.
- **The compiled targets have room.** Rust does 2,000 steps per second with 32 enemies, a hundred times the need. The C++ engine is only about four to five times faster than Python here; I did not profile why.
- **The trace is the other cost.** Every tick is a trace step, and each one carries the whole changed `enemies` list. The five golden traces are 16–92 KB. Live apps keep only recent steps, as for the watch's stopwatch.
- The web builds (WebAssembly) were not measured.

## Conformance

| | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|
| 5 golden scripts, 439 steps | 5/5 | 5/5 | 5/5 |

The scripts: `modes` (standing, running, both keys held, the edge of the screen, a short jump), `pause` (pausing in mid-air, keys released while paused, resuming through history), `stomp` (Replicate: tell one instance, its output, its removal), `lose-lives` (hurt, the pit twice, game over), and `win` (up both ledges, a hop over g3, the flag, and a new game). Together they enter every state and fire every transition but one: `Standing → Falling`. This level cannot reach it, because a standing player does not move and platforms do not move; it is there for a level where they do. Two invariants are checked after every step: in `Standing` or `Running` the player is on the ground, and in the game the player has a life left.

After the engine changes, all 33 golden scripts still pass in the reference, all 30 QML replays of the other apps pass, and all 33 Rust replays pass (every egui app rebuilt).

## Where it departs from the sketch

The sketch in the coverage sample (`content/examples/platformer.json`) has more. I left out sizes and power-ups (`Small`, `Big`, `Fire`), invulnerability, a scrolling camera, the time limit, tiles, and the `Audio` port. With no ports there is no simulator. The sketch's `Grounded` is split into `Standing` and `Running`, `Rising` is called `Jumping`, and `Dying` and `Cleared` are `Dead` and `Won`. The sketch's tick is a `Clock` port with `tick{dt}`; here it is a timer with a fixed `dt` of 50 ms (decision 1).

## Decisions I made

1. **The clock is a region with a 50 ms `after`, not a port.** A fixed `dt` keeps the physics integer and deterministic, and scripts drive it with `advance` like every other timer. A port would let a host vary `dt`, at the price of traces that depend on the host's frame rate.
2. **The tick is six small actions in a row**, each seeing the record the one before left: steer, walk, fall, land, patrol, collect. CEL has no `let`, so a condition used twice is written twice (`land`, `stomp`). Six short functions read better than one long one.
3. **Platforms are solid only from above.** There are no walls and no head bumps. That keeps collisions to one landing rule.
4. **The parent keeps `squashed` in each enemy's item**, besides the Enemy's state `Stomped`. The parent's physics must stop moving a squashed enemy, and it cannot read a child's configuration. Both change in the same step. Invariants cannot name an instance by its key yet, so this is not checked.
5. **Collisions are eventless transitions on `Playing`**, in priority order: stomp, then hurt or fall, then the flag. A stomp tells one instance, the first found; a second enemy stomped in the same tick is handled one microstep later.
6. **Held keys are data, handled on the root.** A key released while paused, dead or on the title is not lost. The first version handled them in `Game`, and the `win` script found the bug: a key released in `Won` stayed held, and the next game started running.
7. **Pause leaves `Playing`; resuming enters `Player` through its shallow history.** The Enemies region is outside `Run`, so an Enemy's own 0.6 s timer keeps running while paused: a squashed enemy can vanish during a pause.
8. **`LifeLost` is a decision state**, left at once: game over or respawn. Two `after` branches with opposite guards would also work, but leave an empty trace step.
9. **`Stage` is the new view component**, not a "draw these rectangles" list in `derived`. With a list, the enemies would no longer draw their own views, and Replicate would disappear from the view.
10. **Start and Pause have no keys.** The egui generator supports `key` only on held buttons.

## Try it

- In the browser: C++ + QML at `platformer-cpp/platformer_app.html`, Rust + egui at `platformer-egui/`.
- Hold A or D to run and W to jump; a short tap of W is a short jump. The buttons can be held with the mouse too.
- Things to try: land on an enemy; hop over the pit coin; pause in mid-air and resume; reach the flag without losing a life.
