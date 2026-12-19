# A structure theorem for reactive components

Böhm and Jacopini proved in 1966 that every flowchart can be written with sequence, selection and iteration. The theorem is cheap in one direction. The folk version, traced by Harel in 1980, is that one loop and an extra variable simulate any flowchart. It became useful through the opposite question: which structure **can't** be removed without extra variables (Knuth and Floyd, Kosaraju).

This chapter asks the same question of the component model. A statechart has hierarchy, parallel regions and Replicate. Which of these does a program's **behaviour** force, and which are a choice? When there is a choice, what does each option cost? The aim is guidance for shaping a hierarchy and for comparing two hierarchies of the same program, as trade-offs. It is not a canonical form.

Chapter *From a flat statechart to a nested one* covers the structure that only saves writing: grouping states and lifting shared branches. This chapter covers the structure that can't be removed for free. That turns out to be about time. Chapter *Topology* covers how to choose among the nestings that remain.

## Why time

A component remembers things in exactly three places: its **configuration**, its **data** and its **pending timers**. A transition changes the configuration, and the data is a record that no transition loses. So for a program without timers, hierarchy carries nothing that a flat graph over the same data couldn't carry. Flattening always works, at some cost in size.

Timers are different. A timer belongs to a state and is cancelled when that state is left. A timer that must keep running while the program moves between states therefore needs an owner that contains all of those states. That is a constraint on the shape of the hierarchy, and it comes from behaviour, not from taste.

So the whole chapter follows one idea:

> A future moment at which the program must act, and which its data doesn't record, is an **unrecorded deadline**. Each one has to be carried by a pending timer or by the configuration. Hierarchy keeps a carrying timer alive across the program's moves. Parallel regions keep two carriers alive when their lifetimes cross. Replicate keeps an unbounded number alive. The alternatives are to put the deadline in the data or in a port, to relay it between timers, or to count time in leaves. Each alternative has a cost.

| Result | Says | Status |
|---|---|---|
| **T0** Cheap universality | With a port that wakes the program, and its traffic not observed, every component is one state | Proven, trivial |
| **Lemma C** Carriers | Unrecorded deadlines live in timers or in the configuration | Proven |
| **T2** Span | A change of mode while a deadline is pending forces hierarchy, or one of the costs above | Proven |
| **T3a** Cross | Two lifetimes that cross once: Parallel, or a tree with a zombie timer | Proven |
| **T3b** Streams | Two independently timed activities that each renew force Parallel | Proof sketch |
| **T4** Unbounded | Unboundedly many independent deadlines force Replicate, unless the data records their start times | Proven |

Each impossibility holds in dense time. In integer milliseconds it becomes a lower bound on size, because finitely many leaves can count the remaining time.

## Definitions

**Timers.** A timer is written `after: {ms: E, …}` on a state, its owner.
- It is armed when the owner is entered.
- It fires at most once.
- It is cancelled when the owner is exited or re-entered. The root is never exited.

Today the notation requires E to be a literal. The results below also hold if E is computed from the data, the payload, props and `now()` (see *Purity, ports and time*), so they are stated for computed E.

**Time.** Time is either dense (the reals) or discrete (whole milliseconds). Each result says which.
- `now()` is the wall-clock offset w plus the elapsed time.
- A jump of the wall clock counts as an input.

**State.** At a settled moment (after a step, once eventless transitions and internal events are done), a component is in the state σ = (c, d, P, w):
- c is the configuration, including history registers;
- d is the data;
- P is the set of due times of the pending timers;
- w is the wall-clock offset.

Functions are pure, so the future from time t is a function of σ, t and the inputs after t.

**Observation.** The observation is the sequence of settled moments at which the data, the commands or the outputs change. Each entry records:
- the time;
- the input, if there is one;
- the data, the commands and the outputs.

Moments at the same time are kept as separate entries. A step that changes nothing is dropped, and state names are not observed. Two components X and S are **equivalent**, X ≡ S, when every timed input script gives the same observation. Equivalence covers the two questions in turn:
- **Hidden variables.** The data is observed, so X can't hide an extra field. Harel's "extra variable" is excluded by the equivalence itself.
- **Silent data changes.** X can't change its data at a step nobody sees, because a change of data is itself observed.

**Classes.** Each class is a single chart, with child components inlined, and recursive Nest is excluded.
- **Flat**: one exclusive root, with atomic leaves and timers on the root.
- **Tree**: exclusive states only.
- **Statechart**: parallel states added.
- **Replicated**: Replicate added.

Charts outside Replicated have a bound on the number of timers pending at once.

**Families.** A family H is a set of reachable histories of S. Every history in it:
- starts from the same initial wall clock;
- ends at the same time t, with the same data and the same w;
- then gets the same continuation of inputs.

A quantity **varies** over H when it takes uncountably many values (dense time), or k values (discrete time).

**Carriers and deadlines.**
- A pending timer of X is a **carrier** of a deadline e if its due time varies with e while everything else is held fixed.
- A deadline is **unrecorded** at t if it varies over a family whose data is fixed.
- A deadline is **never recorded** if no step of any history in H stores a time derived from it.
- A deadline is **isolated** if it varies while S's data and every other deadline of S stay fixed.

## T0: cheap universality

**Theorem.** Allow extra data fields and a port that wakes the program at a time it asks for. If both are left out of the observation, every component equals a component with one state.

**Proof.**
1. Store the configuration in a field.
2. Store each timer as a deadline field, together with a wake-up request to the port. Tag each request with a generation number, so that a stale reply is ignored.
3. Write one branch per event, which runs the step rule on these fields. ∎

**Why it matters.** This is the Redux or Elm form of every program, so "every GUI fits the model" carries no information. The results below hold because the equivalence observes data and commands. T0 needs exactly those observations removed.

## Lemma C: where an unrecorded deadline can live

**Lemma C.** Let X ≡ S. Over a family H, let e_h be S's first effect after t. Then e_h is a function of (c_h, P_h), X's configuration and pending due times at the end of history h.

**Proof.**
1. With the continuation fixed, every step X takes before its first effect is either a fixed input or a timer step.
2. None of these steps changes d, because a change of data would be an effect.
3. A step at time s arms timers due at s + E(c, d, s). ∎

**Corollary.** If e_h varies while P_h is fixed, X needs k configurations. In dense time that is impossible, so some pending timer carries the deadline.

**Lemma C′.** Suppose no step stores a time derived from the deadlines. Then every step time of X after t is a base time plus a sum of durations E(c, d, s):
- the base time is t, or a due time in P_h;
- each duration is computed from a configuration, from data that holds no such time, and from the time s of an earlier step.

So each due time depends on at most one deadline's phase.

## T2: a change of mode during a deadline

**Span.** A span is a family H, together with two continuations i and i′ from the end of each history. One of them may be "no input", and neither is a clock jump. It satisfies two conditions:
1. **Twins.** After i and after i′, S has the same data and the same w, but different futures.
2. **Unrecorded.** S's first effects after i, and after i′, are one-to-one functions of a single parameter of H.

The simplest span has i′ = "no input", and an input i that changes no data while a timer runs on through it, for example opening the find bar while the typing timer runs.

**Theorem T2.** If S has a span, every flat F ≡ S has at least k leaves. In dense time, no flat F exists.

**Proof.**
1. Group the histories by F's leaf just before the input. There are at most L groups.
2. Within a group, suppose F kept its leaf on both i and i′. The data and w are equal after both, so F's states would be equal, and so would its futures. That contradicts the twins condition.
3. So, within the group, F exits its leaf on one of the two continuations, always the same one. The leaf it enters is fixed by the group.
4. F's pending timers are then the new leaf's timers, armed from (d, t), and the root's timers, which are fixed by the initial wall clock.
5. By Lemma C, the first effect is constant on the group. It is one-to-one in the parameter, so the group holds only one history.
6. So k ≤ L. ∎

**The trade-off.** A deadline that outlives a change of mode can live in any of these places:

| Where the deadline lives | Structure | Cost |
|---|---|---|
| One live timer, whose owner contains every state visited meanwhile | Nest or Parallel | Depth. The owner is fixed by the deadline's lifetime |
| A relay: a chain of timers that hand over at their own silent firings | Tree, with lower owners | A silent firing at each handover |
| The data: a `deadline` field, and `after: deadline − now()` on each leaf | Flat | The record changes, so this is a refactoring. The timer is re-armed on every leaf. `now()` jumps with the wall clock. Exact only when durations have the deadline's resolution |
| The configuration: one leaf per remaining time | Flat | k leaves: infinitely many in dense time, about duration/resolution in discrete time |
| A hybrid: a coarse deadline in the data, with the rest in leaves | Flat | Both costs, each smaller |
| A port alarm, "wake me at T", whose reply is an input | Flat | The commands change, so this is a refactoring. The timing leaves the model and the tool |

A deadline that is a function of (d, `now()`) needs no carrier that survives a move. Every leaf can re-arm it, so it forces no structure.

**Discrete time.** In integer milliseconds a flat F can count the remaining time in its leaves. T2 then says that F needs at least k leaves, where k is the number of distinguishable remaining times.

**Corollary (L4).** Chapter *From a flat statechart to a nested one* moves a timer up to a group only when nothing moves between the group's members. T2 explains the rule. A move between members that is a span has no flat version, unless one of the costs in the table is paid.

## T3: crossing lifetimes, Tree against Parallel

In a tree, the active states form a chain, and a transition exits a suffix of that chain. So if A's owner is an ancestor of B's owner, every step that cancels A also cancels B. Two lifetimes **cross** when each of the two timers can be cancelled while the other survives.

**Theorem T3a (a single cross costs a zombie).** Let H be a two-parameter family in which deadlines A and B vary independently. Both are isolated and never recorded. From the end of every history:
- input 1 cancels A and keeps B;
- input 2 cancels B and keeps A.

Then every tree X ≡ S keeps pending, on input 1 or on input 2, a carrier of the deadline that S cancelled: a **zombie**. Another step must remove it before it fires, or it must fire with no effect, through a guard.

**Proof.** Restrict to a subfamily on which X's configuration is constant. One exists for almost every point, because the configuration is a measurable function of the input times. Then:
1. Suppose input 1 removes every A-carrier and input 2 removes every B-carrier.
2. After input 1, S keeps B, so X must carry it (Lemma C).
3. Timers armed at input 1's time don't vary with B. So some B-carrier that was already pending survives, and its owner O_β is not exited.
4. A transition and its eventless follow-ups exit a suffix of the chain. So every A-carrier's owner lies strictly below O_β.
5. In the same way, every B-carrier's owner lies strictly below the owner O_α of a surviving A-carrier.
6. So O_β lies below O_α, and O_α below O_β, a contradiction. ∎

**Theorem T3b (renewing streams force Parallel). Proof sketch.** Let S have two streams of deadlines, A and B, in dense time:
- each stream is isolated from the other and never recorded;
- each stream has infinitely many deadlines;
- at infinitely many armings of A a B-carrier is live, and the reverse.

Then no finite tree is equivalent to S. Two parallel regions suffice.

**Sketch.**
1. A timer fires once, and an entry arms finitely many timers. So each stream needs infinitely many fresh carriers.
2. A fresh A-carrier is armed at a step whose time is the due time of an A-carrier, or at an input that starts A.
3. By Lemma C′, B can't be recomputed at that step, so the live B-carrier's owner must stay active.
4. In a tree, entering a state while O stays active means entering strictly below O.
5. Each time the upper stream needs a fresh carrier, it is entered below the other stream's live carrier. So the depth grows without bound.

Step 5 still needs writing out with that measure. A batch of carriers armed at once delays the growth but doesn't stop it.

**What this says.**
- **A single cross is a trade-off.** Use Parallel, or a tree with one zombie timer and a guard.
- **Two activities whose timing is independent and renews force Parallel.** Examples: a stopwatch and an hourly chime, a sync interval and a retry backoff, or two countdowns started separately.
- **Neither theorem needs a cancellation.**

## T4: independent deadlines force Replicate

**Theorem T4.** Suppose that over H, S holds n deadlines that vary independently over an open set (dense time) and are never recorded. Then every X ≡ S outside Replicated has at least n timers pending at t. If n has no bound, S needs Replicate.

**Proof.** By Lemma C′, each due time of X depends on one deadline's phase. By Lemma C, applied to each deadline in turn, each of the n deadlines needs its own carrier pending at t. ∎

**Why "never recorded".** Suppose S stores a start time p and erases it later. Then X can pack two deadlines into the due time of one timer, for example `E = 100 + 30·p`, and unpack them with `now()` when it fires. A pair of specs built this way matched on all 465 cases tried, with one timer where S had two.

**The trade-off.** Keeping the start times in the data lets one timer, plus decoding, stand in for Replicate. This is a refactoring of the record.

## The hierarchy

- **Effect level, dense time:**
  - T2 separates Flat from Tree: a tree with a span is not flat.
  - T3b separates Tree from Statechart.
  - T4 separates Statechart from Replicated.
- **Discrete time:** each separation becomes a size bound.
- **With T0's unobserved data and wake-up port:** all four classes are equal.

This parallels Kosaraju's hierarchy of goto-free programs: strict without auxiliary variables, collapsed with them. It is only an analogy. Kosaraju's hierarchy is infinite, and here the strictness comes from dense time, not from the depth of loop exits.

**Conjecture: everything else is size.** Shared branches, entry and exit actions, and history compile into a flat chart. History needs duplicated states for this, because a history field would change the record. The conjecture is that this changes only the size of the spec (after Drusinsky and Harel), not what the program can do.

## Guidance: shaping and comparing hierarchies

1. **List the deadlines.** For each timer of the behaviour, determine:
   - its lifetime (the moves made while it is pending);
   - whether the data records its deadline;
   - whether it renews.

   Recorded deadlines force nothing.
2. **Place the owners (Lemma C, T2).** An unrecorded deadline is carried through its lifetime in one of these ways:
   - by a timer whose owner contains every configuration visited meanwhile;
   - by a relay of timers, each covering its own stretch;
   - by the configuration, for finitely many values;
   - or it is moved to the data or to a port.

   Without relays, the lowest possible owner is the least common ancestor of the states visited meanwhile. A higher owner adds zombie firings, which need a guard.
3. **Check the cancellation order (T3).** When two lifetimes cross, use one of:
   - Parallel;
   - a zombie timer, which is not possible if both deadlines renew independently;
   - moving one deadline into the data.
4. **Count the deadlines (T4).** The number pending at once must be bounded for a fixed chart. Otherwise use Replicate, or keep the start times in the data.
5. **Compare two hierarchies.** For each deadline, write down where each hierarchy keeps it (timer, relay, data, configuration or port) and what that costs:
   - zombie firings and guards;
   - relay firings;
   - fields added to the record;
   - leaves that encode time;
   - port traffic.

   The differences between two hierarchies of the same behaviour are exactly these costs, plus the size differences covered by chapter *From a flat statechart to a nested one*.

**Modes as vocabulary.** The *offer* of a configuration is the events it can handle (guards ignored) and the timers it declares. It is a useful way to talk about state against data. Two configurations that offer the same thing usually hold a distinction that belongs in the data. In the watch, 94 configurations offer only 20 different things: the nine set-time states, for example, differ only in which field is being set.

The offer is a property of the spec, not of behaviour, so the results above don't use it. A guard that is always false still adds its event to the offer.

## Purity, ports and time

The results hold for every spec the notation accepts, as long as functions are pure.

**Rule: functions are pure.** Guards, actions and payload functions compute their result only from:
- the data;
- the event payload;
- props;
- the configuration;
- the time of the step, through `now()`.

Everything else reaches the program as an event, from a port or a timer, and the trace records it. A function that reads anything else has an input the trace doesn't show, so replaying a script stops giving the same run.
- **The commonest slip** is reading the clock inside an action. Use `now()` instead.
- **For random numbers, files, the environment or the network,** ask a port and store the answer.

**`now()`: the wall-clock time of the step.** `now()` returns the wall-clock time of the current step, as Unix time in UTC to the millisecond. Every function in a step sees the same value, and the trace records it.
- **Elapsed time and the calendar.** Timers run on elapsed time. `now()` is the calendar, and it can jump.
- **Which to use.** To time something, use `after:`. To compare a date with today, use `now()`.
- **Time zones** arrive through a port or `props`.

**Timer durations.** The notation currently requires `after: ms` to be a literal whole number. That rule was there to protect the theorems, and it doesn't: the results above hold for computed durations too. Allowing them makes the trade-offs visible. For example, row 3 of the table in T2 is only possible with a computed duration. Rejecting it hides the choice instead of explaining it.

**What a port may do.** Anything: what crosses a port is observed. But timing that a port provides (an alarm, a ticker, polling) is outside these results, and `rcm classify` doesn't see it.

**How `rcm` enforces purity.**
- **Python implementations are scanned.** The scan reports:
  - imports such as `time`, `random` and `os`;
  - clock reads such as `datetime.now()`;
  - `global` and `nonlocal`;
  - calls such as `open` and `eval`.

  It catches the usual slips, not every one: an aliased import, or module-level state, still gets through.
- **CEL bodies** are pure by construction.
- **The C++ and Rust implementations** are not scanned. The golden traces catch an impurity once it shows in the data.

## What the repository's programs show

`rcm classify` replays each spec's scripts and looks for candidate witnesses. A candidate supports a result only once its hypotheses are checked. The table shows how far that has gone.

| Program | Modes / configurations | Candidate | Status under the results above |
|---|---|---|---|
| Blackjack, Mastermind, Drawing | 4 / 5 | none | – |
| Image app | 9 / 15 | none | – |
| Editor | 10 / 10 | the 1 s typing timer runs on while the find bar opens | Data-silent: T2 applies, if the typing deadline is unrecorded |
| HMI | 22 / 22 | the 60 s login timer runs on through signing in; likewise Rest and Summary | Data-silent: T2 applies. `Choose` changes data and needs a twin |
| Mail | 17 / 17 | sync and retry cross | T3a candidate. Both renew, so possibly T3b. Not checked |
| Kitchen | 7 / 11 | independent countdowns | T4 candidate |
| Platformer | 8 / 15 | the frame clock runs on through a jump | `JumpDown` changes data and needs a twin |
| Watch | 20 / 94 | `Inactivity`, the stopwatch and the quartz tick | Not re-checked. The stopwatch against the chime is a T3b candidate that no script plays |

No candidate means only that the scripts didn't find one. Recurrence and the "never recorded" condition are not checked by the tool.

## The tool

```
python3 -m rcm classify SPEC.yaml [SCRIPT.yaml ...] [--json]
```

The tool replays the scripts with the reference interpreter. After every step it records the configuration, the offer and every pending timer. Then:
- **Offers:** it groups the reachable configurations by offer.
- **Spans:** it looks for an input that changes the offer while a non-root timer stays pending. It confirms the candidate by replay: the timer fires on time with an effect, and it still fires at the same moment when the input is delayed by 1 ms.
- **Crosses:** it looks for two inputs that, from the same configuration, cancel two timers in opposite ways.

Each result is a **candidate**, not a proof. The tool doesn't yet check:
- the twins condition;
- that the deadline is unrecorded;
- recurrence;
- renewing streams.

The next version should do those checks, and report for each deadline where it lives and what that costs.

## Proposed changes to the model

None of these have been made yet. Each needs a decision.

1. **Allow computed timer durations**, from the data, the payload, props and `now()`. Decide what a duration of zero or less means.
2. **Give deadlines an elapsed clock.** A deadline stored with `now()` moves when the wall clock jumps; a timer doesn't. The options:
   - accept that;
   - add an elapsed-time reading;
   - add `after: {at: …}` on the elapsed clock.
3. **Name the equivalences** in *The formalism*:
   - effect level, without state names, for "the same application";
   - golden traces for conformance.
4. **Restate the rule for state against data,** using offers as advice.

## Open questions

- Write out step 5 of T3b.
- Is "everything else is size" true, and by how much?
- Is there a weaker hypothesis than "twins" under which T2 still holds when the input changes data?
- In discrete time, what are the exact size bounds of T3b and T4?

## References

From memory; to be checked.
- Böhm and Jacopini, *CACM* 9(5), 1966.
- Knuth and Floyd, *Information Processing Letters* 1(1), 1971.
- Ashcroft and Manna, *IFIP Congress*, 1971.
- Kosaraju, *JCSS* 9(3), 1974.
- Harel, "On Folk Theorems", *CACM* 23(7), 1980.
- Harel, "Statecharts", *Science of Computer Programming* 8, 1987.
- Alur and Dill, "A theory of timed automata", *TCS* 126, 1994.
- Drusinsky and Harel, "On the power of bounded concurrency I", *JACM* 41(3), 1994.
- Henzinger, Manna and Pnueli, "What good are digital clocks?", *ICALP*, 1992.
