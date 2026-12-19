# A structure theorem for reactive components

Böhm and Jacopini proved in 1966 that every flowchart can be written with sequence, selection and iteration. Their theorem is cheap in one direction, as Harel later showed: one loop and a variable simulate any flowchart. It became useful through the opposite question: which structure **cannot** be removed without extra variables (Knuth and Floyd, Kosaraju).

This chapter asks the same two questions of the component model:

- What does a component's behaviour fix, independently of how its spec is written?
- Which structure can't be removed?

The answers are four results and a tool. They combine three independent proposals, drafted by separate agents from the same brief, and were checked against the specs with the interpreter.

| Result | Says | Status |
|---|---|---|
| **T0** Cheap universality | With a port that wakes the program at a requested time, and extra data, every component is one state | Proven, trivial |
| **T1** Modes | The modes and the moves between them are properties of behaviour | Proven, easy |
| **T2** Span | A timer that outlives a change of mode rules out a flat statechart | Proven (dense time) |
| **T3** Cross | Two timers that can each be cancelled while the other runs rule out a tree | Proven for step-level equivalence; a conjecture for effect-level equivalence |
| **T4** Unbounded | Unboundedly many timers pending at once force Replicate | Proof sketch |

`python3 -m rcm classify SPEC` finds the modes and searches the scripts for witnesses of T2 and T3. It confirms each witness by replaying it.

## Definitions

These follow three decisions:

1. A timer step counts only through its effects.
2. The view is not part of the model.
3. A mode is what the component offers its environment.

**Settled moment.** The state after a step, once eventless transitions and internal events are done. Passing states are never seen.

**Offer, and mode.** At a settled moment, the offer is:
- **the events the component can handle**: a branch exists on an active state, with guards ignored. This covers view events and port events, in every active component.
- **the timers it has running**, by duration.

Guards read data, so whether an event is currently *enabled* is data, not mode. The view is outside the model (chapter *The view contract*), so the offer says nothing about it.

A **mode** is a value of the offer. Two configurations that offer the same are the same mode. A spec is **mode-minimal** when no two reachable configurations offer the same thing.

Handlers and timers belong to states, so the offer is always a function of the configuration. Of the old rule for state vs data, only one test remains: no two states may offer the same thing.

**Two equivalences.**
- **Step-level** (conformance): the golden traces as they are now. Every step counts, including a timer that fires and changes nothing.
- **Effect-level** (the application). At each settled moment the observation is the data, the commands, the outputs and the mode, at their times. A step that changes none of these is dropped. Names of states that own transitions are ignored (`fired`, `after STATE`).

Two specs are the **same application** when every timed input script gives the same effect-level observations.

**Built-in assumptions.** Data and commands are observed, so a spec can't hide an extra field or a clock request: either one would show as a difference. Harel's "extra variable" is excluded by the equivalence itself. Functions are pure and timer durations are literals (see *Purity, ports and time*). Time is **dense**: an input can come at any real time, and the interpreter's integer milliseconds are a sampling of that (see *Discrete time*).

**Lifetimes.** A pending timer has an owner state. It ends in one of two ways:
- **fired**: it expires and its branch runs;
- **cancelled**: its owner is left or re-entered before it expires.

**Witnesses.**
- **Span.** An external input changes the mode while a timer τ, owned by a non-root state, stays pending without restart. τ then fires with an effect, and moving the input a little earlier or later does not move τ's expiry.
- **Cross.** From one configuration, one input cancels timer A and keeps timer B, and another input cancels B and keeps A.

## T0: cheap universality

**Theorem.** Allow extra data fields and a port that wakes the program at a time it asks for, and ignore both in the observation. Then every component equals a component with one state.

**Proof.**
1. Store the configuration in a data field.
2. Store every timer as a deadline field plus a wake-up request to that port, tagged with a generation number. An old reply carries an old generation and is ignored, which is the "latest wins" pattern of the image app.
3. Write one branch per event that runs the step rule on these fields. ∎

A port that only answers "what time is it?" is not enough: it never wakes the program, so it can't stand in for a timer.

**Why it matters.** This is the Redux or Elm form of every program. Because it always exists, the fact that "every GUI fits the model" carries no information. The results below hold only because the equivalence observes data and commands. Ignoring them is exactly what T0 needs.

## T1: modes are a property of behaviour

**Theorem.**
1. Equivalent components reach the same modes and the same moves between modes, (mode, event, mode).
2. A mode-minimal component has exactly one reachable configuration per mode.

So every mode-minimal spec of a behaviour has the same control states, up to renaming, and the same mode graph.

**Proof.**
1. The mode is part of the observation, so equivalent components produce the same sequences of modes. Both their sets of modes and their edges between modes are read off those sequences.
2. Mode-minimal means the map from configuration to mode is injective on reachable configurations. ∎

**Why it matters.** The proof is trivial; the content is the definition. The mode graph is a description of an application above its code. It can be compared across applications and checked against an implementation.

When a spec is not mode-minimal, the configurations that share a mode hold a distinction that changes nothing the environment can do. The rule says that distinction belongs in data. Moving it there changes the record, so the result is a refactoring of the spec rather than an equivalent spec.

**Example: Blackjack.** `rcm classify` finds 5 reachable configurations and 4 modes.

| Mode | Offers | Runs |
|---|---|---|
| WaitingForDeal, RoundOver | Deal | – |
| Shuffling | `Random.shuffled` | – |
| PlayerTurn | Hit, Stand, Split | – |
| DealerTurn | – | 600 ms |

`WaitingForDeal` and `RoundOver` offer the same thing. The only difference is whether a finished round is on the table, and a flag could carry that: Deal clears the table only if there is one. Blackjack's mode graph is a four-node cycle: deal, shuffle, play, the dealer plays, back.

## T2: a span rules out a flat statechart

**Theorem.** Let a component S have a **recurrent** span: one that can happen after any amount of time, for example because the program returns to the same state. Then no flat statechart (one exclusive root with atomic children) is equivalent to S.

**Proof.** Suppose a flat F is equivalent to S. Fix a span late enough that every timer F's root ever starts has already fired. The root is never left, so each of its timers fires once; there are finitely many, so such a span exists by recurrence.

1. Let τ start at t₀ and be due at t₀ + d. Let the input come at t₁. Pick an open interval I around t₁ that contains no other step of S. By the span condition, moving the input to any t ∈ I changes nothing before it and does not move τ's expiry.
2. At time t, the mode changes. F's mode depends only on its leaf, so F changes leaf. Leaving a leaf cancels its timers, and the root has none left, so **every** timer F has pending afterwards started at t.
3. Take a script with no input after the moved one. Every later step of F is then a timer step. Each of its timers started at t or at a later timer step, and every duration is a literal. So every later step of F happens at t + δ, where δ is a finite sum of F's literal durations. F has finitely many literals, so the set D of these sums is countable.
4. S has an effect at t₀ + d, so F must have a step there: t₀ + d − t ∈ D. That holds for every t in I. I is an interval, so it has uncountably many points, and D is countable: a contradiction. ∎

The proof never looks at F's data, so it holds when functions read `now()` and store the time (see *Purity, ports and time*). It does need the durations to be literals.

**Corollary (L4 is exact).** Chapter *From a flat statechart to a nested one* moves a timer up to a group only when nothing moves between the group's members. T2 shows that condition is not just sufficient. Wherever a member-to-member move is a span, no flat version exists.

**Why it matters.** This is the Kosaraju-type result. A timer that outlives a change of mode is structure that can't be written flat without extra variables. The extra variable is exactly what T0 adds, and the equivalence observes it. It is the first behavioural reason for hierarchy: Nest, or Parallel, which also lets a timer survive changes in another region.

**Discrete time.** In integer milliseconds, a flat F *can* emulate a span. It chains leaves that all offer the same thing, each with a 1 ms timer, and counts time in its configuration; no effect shows. That needs at least as many leaves as the timer has milliseconds. In discrete time, T2 becomes a size bound instead of an impossibility. The same holds for timed automata, whose clocks are dense for the same reason. `now()` weakens the bound further for some programs. If S keeps τ's start time in its data, a flat F can poll instead: one leaf with a 1 ms timer back to itself and a guard comparing `now()` with the stored time. The polling steps change nothing, so no effect shows, and the size bound no longer applies to such an S.

## T3: a cross rules out a tree

**Theorem (step-level equivalence).** If S has a cross, no statechart with exclusive states only (a tree) is step-level equivalent to S, however many states it has.

**Proof.** Take the cross: from configuration x, input 1 cancels A and keeps B, and input 2 cancels B and keeps A. Suppose a tree T is equivalent.
1. At step level every timer step is observed, so a timer that S cancels must be cancelled in T too. Otherwise T would show a firing that S doesn't have. A timer that S keeps must be kept in T, by the argument of T2.
2. In T, the timers realising A and B have owners that are both active at x. In a tree the active states form a chain, so one owner is an ancestor of the other. Say A's owner is above B's.
3. Input 1 cancels A, so it leaves A's owner, and so also B's owner, which is below it. That cancels B, which input 1 keeps: a contradiction. The other order fails on input 2 in the same way. ∎

**Effect-level equivalence: a conjecture.** At effect level, step 1 fails. T may keep a timer pending and let it fire later with no effect, using a guard that checks where it now is. A single cross can then be absorbed by a few more states. The conjecture is that a **repeatable** cross still rules out every finite tree. Each repetition seems to force a new owner below the previous one, which would need unbounded depth. This is open.

**Why it matters.** It gives a behavioural reason for Parallel: two activities whose lifetimes cross. The mail client's sync and retry timers are an example. Without a cross, parallel regions are a matter of economy: they make the spec smaller, which is the size result of Drusinsky and Harel (from memory), not a matter of what can be expressed.

## T4: unbounded lifetimes force Replicate

**Theorem (sketch).** If the number of timers that can be pending at once, each later firing with an effect, has no bound, then no component without Replicate is equivalent.

**Proof idea.** Without Replicate, a component has finitely many (state, timer) pairs, each with at most one live instance, so it has a bound K. Now start K + 1 timers at freely chosen times. Their expiries are K + 1 effects at independent times. As in T2, data and finitely many configurations can't remember K + 1 real numbers, so K + 1 timers would have to be pending. ∎

**Why it matters.** It is the behavioural reason for Replicate, such as the kitchen's timers. No script can show unboundedness, so the tool only reports the largest number it saw.

## The hierarchy

Let Flat be one exclusive root with atomic children, Tree have exclusive states only, Statechart add parallel states, and Replicated add Replicate. Then:

- **Effect level:** T2 gives Flat ⊊ Tree, and T4 gives Statechart ⊊ Replicated.
- **Step level:** T3 also gives Tree ⊊ Statechart.
- **With T0's extra data and wake-up port:** all four classes are equal.

This is the same picture as Kosaraju's hierarchy of goto-free programs: strict without auxiliary variables, collapsed with them.

**What forces structure is only lifetimes.** Shared branches, entry and exit actions, history and cross-level transitions all compile away into a flat statechart with the same data (chapter *From a flat statechart to a nested one*, and Böhm–Jacopini's construction for single entry). Only timers, and the child components that own them, carry structure that behaviour can see.

**What forces structure depends on how time is modelled.** Timers scoped to states give the hierarchy above. With a clock any transition can reset, as in timed automata, a flat chart could reset a clock on entry to a group, and hierarchy would only be economy. With a port that wakes the program, and its traffic left out of the comparison, everything is T0. A port that only tells the time changes nothing.

## Purity, ports and time

The results hold for every spec the notation accepts, as long as two rules hold. Only the second is about time. The first is general; time is just where it is most often broken.

**Rule 1: functions are pure.** Guards, actions and payload functions compute their result from their inputs only: the data, the event payload, props and the configuration. Everything else reaches the program as an event, from a port or a timer, and the trace records it. A function that reads anything else has an input the trace doesn't show. Replaying a script then stops giving the same run, and "the same observations for every script", which every result here compares, stops meaning anything.

The most common slip is reading the clock inside an action, as `time.time()`, `datetime.now()` or `Date.now()`. The fix for that one is `now()`, which returns the time of the current step (below). Other slips are random numbers, files, environment variables, the network, and state kept between calls. The fix for those is to ask a port and store the answer in the data.

**Rule 2: the program's own timing is written as literal timers.** Timers are the only thing that makes a program act when no event arrives, and the structure the theorems detect lives in their lifetimes. A literal duration is the same on every entry, so a state that is entered can't continue a timer that started before it. That is what makes a span impossible for a flat chart (T2).

A duration computed when the timer starts, such as `after: {ms: deadline - now}`, breaks this, even though it is computed only once. Each state can then arm "the time left", and a flat chart can imitate a group timer:

```yaml
TypingA: {entry: setDeadline, after: {ms: deadline - now}, on: {Edit: TypingB}}
TypingB: {after: {ms: deadline - now}, on: {Edit: TypingA}}
```

Moving from A to B 100 ms in arms 200 ms, so the timer fires at 300 ms, as the group's timer would. This needs a start time in the data. Programs may keep one, and any program can be given one, so the classification would then measure what the data holds, not the structure.

**What a port may do.** Anything: what crosses a port is observed, so it can't hide a difference. What a port does is outside the theorems, though.

| Use | Allowed | Effect on the results |
|---|---|---|
| Read the time of the step with `now()` | Yes | None: it is an input, and the trace records it |
| Ask a port for something (a file, a random number) and store the answer | Yes | None: the answer is an input, and the trace records it |
| Keep times, dates and durations in the data | Yes | None |
| A port that sends events later (an alarm, a ticker, polling) | Yes | That timing is outside T2–T4. `rcm classify` sees only `after` timers, so it may report "no witness" for a program whose structure is carried by port events |
| Read the clock, or anything else, inside a function | No | Breaks rule 1 |
| Compute an `after` duration | No | Breaks rule 2 |

**`now()`: the wall-clock time of the step.** Every step happens at one moment: the time its event arrived, or a timer's due time. `now()` returns that moment's wall-clock time, as Unix time in UTC to the millisecond (a `google.protobuf.Timestamp`). Every function in the step sees the same value, and the trace records it, so `now()` is pure. A program that never calls it is unaffected.

- **Why not a clock port.** Asking a port for the time means sending a command and waiting for the reply event. The answer is stale by the time it arrives, and the program needs a state for the wait and has to decide what happens to the events in between. The runtime already knows each step's time, so it simply stamps the step.
- **Wall clock and timers are different clocks.** Timers run on elapsed time. `now()` is the calendar, and it can jump, for example when the user changes the date or a time sync corrects it. A jump moves `now()` and never a timer. To compare a date with today, use `now()`. To time something, use `after:`: the difference between two readings of `now()` is wrong across a jump.
- **Time zones.** `now()` is UTC. "Today" depends on the user's time zone, which belongs to the outside world: it arrives through a port or `props`, and is kept in the data.
- **The results.** T2's proof doesn't depend on the data, and T3's never touches it, so both still hold. Only the discrete-time bound is weaker (see *Discrete time*). T0 needs much more than `now()`: a port that wakes the program at a requested time, *and* its traffic and fields left out of the comparison.

**How `rcm` enforces the rules.** A spec that breaks either rule is rejected when it loads.
- Native Python implementations are scanned. The scan reports:
  - importing `time`, `random`, `os` or a similar module;
  - reading the clock, as `datetime.now()` or `date.today()` (`datetime` itself is allowed, to do arithmetic on `now()`);
  - `global` or `nonlocal`, and calls such as `open` or `eval`.

  This is a scan of the source: it catches the usual slips, not every possible one.
- CEL bodies are pure by construction.
- The C++ and Rust implementations are not scanned. The golden traces catch an impurity once it shows in the data. Those targets don't provide `now()` yet.
- `after: ms` must be a positive whole number.

## What the repository's programs show

`rcm classify` on every spec, with its own scripts. For the editor and the mail client it also uses two small witness scripts in `tests/fixtures/classify/`.

| Program | Modes / configurations | Structure found | Witness |
|---|---|---|---|
| Blackjack | 4 / 5 | no witness | – |
| Mastermind | 4 / 5 | no witness | Won and Lost are one mode |
| Drawing | 4 / 5 | no witness | Pressed and Moving are one mode |
| Image app | 9 / 15 | no witness | e.g. Saved and Unsaved offer the same |
| Editor | 10 / 10 | not flat | the 1 s typing timer outlives opening the find bar |
| HMI | 22 / 22 | not flat | the 60 s login timer outlives signing in; Setup, Rest and Summary likewise |
| Mail | 17 / 17 | not a tree (step level) | Retry cancels the retry and keeps the sync; from the same point Refresh does the opposite |
| Kitchen | 7 / 11 | not flat | one timer's tick outlives another timer starting |
| Platformer | 8 / 15 | not flat | the frame clock outlives a jump |
| Watch | 20 / 94 | not flat | the 2-minute `Inactivity` timer outlives `aUp`; the stopwatch and the quartz tick likewise |

**What this says above the code.**

- **The watch keeps data in control states.** 94 configurations offer only 20 different things. For example, the nine set-time states offer the same buttons and run the same timers. Which field is being set is data, by the model's own rule. Harel's chart uses states for it because statecharts had no record.
- **The editor and the HMI are not flat, and the reason is timing, not layout.** Their parallel regions own no timers that cross, so as far as the scripts show, the regions are economy.
- **The mail client is the one program whose parallelism is behavioural** (at step level): its sync and its retry each run on while the other is cancelled.
- **No witness means only that the scripts did not find one.** The watch probably has a cross (the stopwatch against the hourly chime), but no script plays it.

## The tool

```
python3 -m rcm classify SPEC.yaml [SCRIPT.yaml ...] [--json]
```

It runs the scripts (by default the spec's `scripts/`) with the reference interpreter. After every step it records the configuration, the mode and every pending timer. Then:

- **Modes.** It groups the reachable configurations by mode and lists the groups with more than one configuration, naming the states they differ in.
- **Spans.** It looks for an external step that changes the mode while a non-root timer stays pending. It confirms each one twice:
  1. replay to that step, add no input, and check that the timer fires on time with an effect;
  2. replay with the input 1 ms later, and check that the timer still fires at the same moment.
- **Crosses.** It looks for two configurations, in any scripts, that are the same and from which the two inputs cancel the two timers in opposite ways. It confirms each one by replaying one script to that point and applying the other script's input there.

A confirmed witness proves its result, under the assumptions above. That includes recurrence for T2, which the tool does not check. Finding none proves nothing.

## Proposed changes to the model

Not made yet; each needs a decision.

1. **Restate the rule for state vs data** with the offer: a distinction is a control state only if it changes the events the component can handle or the timers it runs. "Changes the structure of the view" becomes advice to view authors.
2. **Name the two equivalences** in *The formalism*: step-level for conformance, effect-level for "the same application".
3. **Allow guarded initial transitions.** This would make "history = data + guarded initial" literal. It would also give the Böhm–Jacopini construction directly: a compound entered in several places gets one entry register and one guarded initial.
4. **Record timer steps by a timer name** rather than by owner, so traces of restructured specs can be compared directly.

## Open questions

- T3 at effect level: does a repeatable cross rule out every finite tree?
- Does a component with no cross always have an equivalent tree, possibly with more states?
- Is there a mode-minimal equivalent with the same record whenever the merged states differ only in their timers?

## References

All from memory:
- Böhm and Jacopini, *CACM* 9(5), 1966.
- Knuth and Floyd, *Information Processing Letters* 1(1), 1971.
- Kosaraju, *JCSS* 9(3), 1974.
- Harel, "On Folk Theorems", *CACM* 23(7), 1980.
- Harel, "Statecharts", *Science of Computer Programming* 8, 1987.
- Alur and Dill, "A theory of timed automata", *TCS* 126, 1994.
- Drusinsky and Harel, "On the power of bounded concurrency I", *JACM* 41(3), 1994.
