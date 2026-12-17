# The watch: Harel's statechart, executed

![Time](docs/screens/watch-qml-time.png) ![Setting the weekday](docs/screens/watch-qml-set-date.png) ![Both alarms beeping](docs/screens/watch-qml-both-beep.png) ![Stopwatch lap](docs/screens/watch-qml-lap.png) ![Rust: the paper's scenario, light on, beep test](docs/screens/watch-egui-paper.png)

*Python + QML replays of the golden scripts: the time; the weekday being set; both alarms beeping at 12:01; a stopwatch lap. Last: the Rust app after the paper's scenario on p. 250 (backlight on, beep test sounding).*

The fourth app is the most famous statechart there is: the Citizen Quartz Multi-Alarm III digital watch from David Harel's 1987 paper, Fig. 31. Your `j-brent/watch-me` runs it as one SCXML document with Qt SCXML and lists every transition as a row `T-01` … `T-83` in `docs/STATECHART-SPEC.md`. `specs/watch/watch.yaml` writes the same statechart in our notation, and each transition carries its row number in a comment.

It is the hardest test of the model so far. It has deep and shallow history, nine orthogonal regions, timers that restart, two buttons held at the same time, and a battery that can die.

## What it took

| Needed by the watch | What changed |
|---|---|
| History: `displays` and `stopwatch` (H\*), `alarm1`, `alarm2`, `chime` (H) | **New in the notation.** A state declares `history: shallow` or `history: deep`; a transition enters through it with `history: true`; the action `{clear: Main}` is Harel's `clh(main*)`. All three engines implement it. Traces of specs that use history carry the store as `history`, so the targets are compared on it step by step. |
| Integer `/` and `%` in CEL | Added to the CEL translators for C++ and Rust (division by zero is an error, as in CEL). |
| An action that is `c ? {…} : {…}` (the midnight rollover) | Added to both translators. All 27 watch functions are CEL; no target needed a native body. |
| Buttons that are held | A `Button` may have `release` as well as `action` (sent on press and on release) and a `key`; QML, egui and the replays all support it. |
| LCD digits | `${path:02}` pads with zeros; a `Row` may set its `gap`; a view component's `formatString` may name its inputs (`${@hour:02}`). |
| A transition that leaves a parallel root (found by the watch's simulator) | **An engine gap, fixed in all three engines.** The other regions are now started again, as SCXML does; before, they were left without an active state. |

The view uses four user-defined view components: `WatchButton` (press and release), `Indicator`, `TimeDigits` and `DateDigits`. The model gives the view only numbers (`/derived/lcd`); the words, colours and which digit is marked while it is set are all in the view.

## Conformance

**Checked against your watch-me.** `tests/xcheck_watchme.py` reads the 68 runs of watch-me's own conformance walk (`tools/verify.py`: one per row T-01 … T-83, plus four scenarios) straight from a watch-me checkout. It plays each run against our watch, and checks the same three things watch-me checks in its event log: the transitions that must fire, the states that must be active at the end, and the ones that must not fire. **67 of 68 agree.** The one left is the known difference: scenario S-4 switches Fig. 32 off, and our watch has no switch for it (decision 5 below). To see that the harness really checks something, I removed the Fig. 32 transitions on purpose, and T-82 and T-83 failed.


| | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|
| 10 golden scripts, 1,337 steps | 10/10 | 10/10 | 10/10 |
| Live script against the simulated battery and piezo | same as reference | same as reference | same as reference |

The ten scripts together fire every transition in the spec at least once (`display-cycle`, `set-time`, `paper-scenario`, `stopwatch`, `alarm`, `both-alarms`, `chime`, `battery`, `beep-test`, `toggles`). Six invariants are checked after every step. Four of them state the lockstep that Harel draws but does not check: `alarm1.on` exactly when `alarm1-status.enabled`, the same for alarm 2 and the chime, and the stopwatch display's `on`/`off` exactly when its counter runs.

## Decisions to review

These are my choices where your watch-me, the paper or our model left room. Each can be changed.

1. **History is part of the notation**, not written out as data. The formalism says history "desugars into data", and that is still how the engines keep it: a store beside the record, cleared by `clear`. Writing it out by hand would have needed one field and one branch per remembered state, about 30 for `displays`.
2. **The values are in the model.** watch-me keeps the time, alarms and stopwatch in the C++ host. Here they are the component's data, as our decision 1 requires, so every target computes them the same way and the traces show them.
3. **Three regions for what the paper leaves to the hardware.**
   - `Inactivity`: one 2-minute timer for date, update and out. A timer belongs to a state, so "restarted by any button" means re-entering `Counting`.
   - `Quartz`: a 1-second tick. "T hits T1" is a guard on its `second` event, not a separate event from the host.
   - `SwCounter`: the stopwatch counts in 10 ms steps, while other displays are shown.
   The cost: a running stopwatch adds 100 steps a second to the trace. Live sessions therefore keep only the latest steps.
4. **The weekday is set on its own** and moves on at midnight, as on the real watch. watch-me derives it from the date plus an offset.
5. **Fig. 32 is always on.** watch-me puts it behind a flag that defaults to on. Its extra guard `!In('time')` on T-82 is not needed here: our selection already lets T-10 win.
6. **Names.** Button events are `aDown`, `aUp`, … because a dot means a port in our notation. The battery arrives through the port `Battery`. The half-second beep is the command `Beeper.short`. Continuous beeping is visible as states.
7. **No blinking.** The field being set is drawn in orange instead of blinking, a weak battery shows `BATT`, and a sounding alarm shows `♪`. Blinking is presentation-only state, which view components do not have yet.
8. **No time controls in the panel.** watch-me can speed up the clock and jump to just before an alarm. Here you set an alarm a minute ahead.


## Try it

![Live, with the simulated hardware](docs/screens/watch-qml-live.png)

*Live with the simulated hardware at the right: the stopwatch has just stopped, and its short beep reached the piezo.*


- In the browser: C++ + QML at `watch-cpp/watch_app.html`, Rust + egui at `watch-egui/`. Insert the battery in the panel on the right.
- Hold a button with the mouse, or hold the keys A, B, C, D. Holding b and d together starts the beep test.
- Things from the paper to try:
  - Hold c for 2 s to set the time.
  - In `update.mon`, press d and then b and keep both held: the month moves on, the light comes on and the beep test sounds.
  - Start the stopwatch, take a lap, go round the displays: it comes back to the lap.
