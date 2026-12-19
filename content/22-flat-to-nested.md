# From a flat statechart to a nested one

A flat statechart has one exclusive root, and none of its states has children. How easy is it to turn one into a nested statechart with the same behaviour? The answer depends on the kind of nesting:

- **Exclusive nesting** (a state inside a state) is easy. A program can do it, and `python3 -m rcm nest` does.
- **Parallel regions** are hard: the flat machine has to be factored as a product of smaller machines.
- **History** can't be recovered from structure alone.

The nesting is not unique in general. The criteria for choosing between nestings are below, and the tool states which choice it made.

The essay [Is there a structured program theorem for GUIs?](structured-programs.html) puts this result next to Böhm and Jacopini's theorem. It summarises the rules L1–L4 below; this chapter is where they are stated in full.

## What stays the same

Two properties of the formalism make exclusive nesting cheap:

- **States hold no data.** The record belongs to the component, so putting states inside other states never moves a field.
- **Traces name only leaves.** A trace's `config` lists the active atomic states. If the leaves keep their names, `config`, `changed`, `commands`, `outputs` and `history` stay the same in every step. Only the owner of a transition can change name: `fired` names the state where a branch now lives, and a timer step's event is `after STATE` for the state that owns the timer.

So "the same behaviour" has a precise meaning here: every script gives the same trace, except for those owner names. `rcm nest` checks that on the scripts it is given, and only on those. A script exercises the steps it takes, so a passing check shows the rules held on those steps. It does not prove that they hold for every sequence of events. The argument for that is the one below, from the step rule; the scripts test it.

One thing outside the trace does change. CEL bodies may read `state`, the map of active states, and the view-model has the same map (*Nested: the HMI*). Both have one entry for every state, compound ones included, so each new group adds a key. The leaves keep their keys and their values, so functions and views written for the flat statechart still work. But the view contract (`python3 -m rcm contract`) gains a flag for each group and has to be regenerated, and a function that reads the whole map, rather than named entries, sees the new keys.

## Three levels

**1. Grouping alone is always safe.** Put any tree of empty compound states over the leaves and leave every transition where it was. An empty compound state has no entry, exit, timers or transitions, so entering or leaving it does nothing. Grouping alone gains nothing except names.

**2. Lifting is safe under four rules.** The point of nesting is to write a shared branch once, on the group, instead of once per member. The step rule (*The formalism*, and `select` and `execute` in `rcm/runtime.py`) allows that under these conditions:

| Rule | Condition | Why |
|---|---|---|
| **L1** Same branch | Every member has the branch, with the same event, guard, actions and target. | A branch on the group applies to every member, including one that lacked it before. |
| **L2** Last in the list | In each member's ordered list for the event, the lifted branches are the last ones. This includes `always`. | Inner states are tried first. The group's branches only run when no leaf branch is enabled. |
| **L3** Target | A target outside the group exits and enters the same states as before. A target equal to the group's initial may name the group itself. | The domain of the transition is the same, and the group's `initial` leads to the same leaf. |
| **L4** Entry, exit and timers | These move to the group only as whole lists, and only if no branch of a member targets a member. | A leaf's timer restarts on every move between siblings. The group's timer would not. |

L4 is the rule that matters most in this model, because timers belong to states.

**3. Parallel regions and history are hard.** To recover an and-state, the flat machine has to be factored as a product. One flat transition then splits into transitions in several regions, and those transitions must not write the same data fields (the region write-conflict rule). The watch shows the scale: it has 54 atomic states, and written flat it has 14,593 configurations, before counting history and before checking which are reachable. History is not recoverable from structure, because the formalism treats it as a data field written on exit plus a guarded entry branch. It can only be recovered from a flat model that uses that exact pattern. `rcm nest` does neither: it refuses any statechart that is not flat.

## Choosing the groups

Many trees are possible over the same leaves. A group of states becomes a compound state only if it passes the same test as the rule for state vs data, applied to the group:

| Criterion | The group is the scope of |
|---|---|
| **C1** Events | at least one branch that can be lifted to it (L1–L3) |
| **C2** View | a view fragment its members share |
| **C3** Timers and ports | entry, exit or timers that L4 lets it take |
| **C4** Guards | an `any` of `in:` conditions that names exactly its members. The guard becomes `{in: Group}` |

A group that meets none of these is **cosmetic**. It is allowed but carries no behaviour. `rcm nest` drops cosmetic groups it finds itself and keeps cosmetic groups given to it by hand. C2 is not detected automatically, because views live in separate files.

Candidate groups often overlap without one containing the other, but an exclusive tree needs every two groups to be either nested or disjoint. The choice between nestings comes from this overlap. The tool chooses deterministically:

1. Score each candidate by what it saves: (|G| − 1) × (lifted branches + moved entry, exit and timer items + rewritten guards).
2. Accept candidates in order of score. Break ties by preferring the larger group, then the one with fewer entry points, then document order.
3. Reject a candidate that crosses one already accepted.
4. Give each group as its `initial` the member most often targeted from outside. The group containing the component's initial state must use that state.

**The result is unique exactly when nothing was rejected.** If a candidate was rejected, the tool says so and names the group it crossed. Greedy choice is a rule rather than an optimum, and the tool doesn't claim more than that.

## The tool

```
python3 -m rcm nest SPEC.yaml [--group NAME=A,B,... ...] [-o OUT.yaml] [--verify SCRIPT.yaml ...]
```

Without `--group` it searches for groups and names them `G1`, `G2` and so on. With `--group` it uses exactly the groups given and still applies L1–L4. To rename the groups it found, or to change them, pass back the `--group` line it prints. It writes the nested spec next to the flat one, with the report as a header comment. It then runs every script (the spec's `scripts/` folder, or `--verify`) on both specs and compares the traces. If there is no script, it says that nothing was compared and that the nesting is unchecked, and it exits with status 3 (1 means a trace differed, 2 a usage error), so a script that calls it can't take the result for a checked one.

**Example: the watch's display cycle, written flat.** `tests/fixtures/flatwatch.yaml` has 11 leaves: Time, Date, three Update fields, Alarm 1 on and off, two alarm-setting fields, and Chime on and off. Every leaf except Time returns to Time after 2 minutes, with its own timer. Two root guards name sets of leaves: the light works in Time or Date, and a tick is counted in Date or while updating. The result is `tests/fixtures/flatwatch.nested.yaml`:

| Group | Members | Why |
|---|---|---|
| G1 | Date, G2 | C4: the tick guard |
| G2 | UpdateSec, UpdateMin, UpdateHr | C1: `b` returns to Time |
| G3 | Alarm1Off, Alarm1On | C1: `a` goes to the chime, `c` sets the alarm |
| G4 | Update1Hr, Update1Min | C1: `b` returns to the alarm |
| G5 | ChimeOff, ChimeOn | C1: `a` returns to Time |
| rejected | Time, Date | C4 (the light guard), but it crosses G1, which saves more |

The flat spec has 41 branches, entry and exit actions and timers; the nested one has 35. The 40-step script gives the same trace. The same groups appear in Harel's watch as Update, Alarm1, Update1 and Chime.

**What the example shows:**

- **Not every group in the watch can be found.** In the watch, `Out` (the alarm and chime displays and their settings) is justified by one shared transition: `idle` returns to the regular display. The `idle` event comes from a separate region, `Inactivity`, whose 2-minute timer restarts on every button press. The flat fixture writes that return as a timer on each leaf instead. Those timers are identical, but the members move between each other, so L4 keeps them on the leaves, and the six states share no branch. So `Out` is not found automatically. Given by hand, it is kept as cosmetic. Moving the timer up would not even match the watch: a group timer keeps running across moves inside `Out`, while the watch restarts it on every button. The opposite case, a timer that must keep running across moves inside a group, is the essay's negative result: a flat statechart can't express it without extra data or an extra region.
- **A crossing guard is the non-unique case.** The watch has the same conflict. Its "2 minutes in Date, Update or Out" set crosses the tree, and the watch handles it with a separate parallel region, `Inactivity`. With `--group Regular=Time,Date` the tool takes the other choice instead, and the tick guard stays as it is.
- **Flat Blackjack has nothing to nest.** Its five states share no branch, so the tool writes it back unchanged, and all nine Blackjack scripts give the same traces.

## How it is tested

`tests/test_rules.py` (section 9) checks:

- the groups found for the flat watch, and the rejected `{Time, Date}`;
- that no group whose members move between each other takes a timer (L4);
- that groups given by hand are kept and crossing ones are refused;
- that an already nested statechart is refused;
- with `tests/fixtures/flatlift.yaml`, that a timer and an entry action do move up when nothing moves between the members, and that a shared branch which is not last in a member's list stays where it is (L2);
- the same traces in every case.

Two negative controls break a rule by hand, one lifting a timer against L4 and one lifting a branch against L2. For both, the trace comparison reports a difference, so the check can tell a correct nesting from a wrong one.

## Limits

- Only exclusive nesting. Recovering parallel regions, history and nested components is not attempted.
- C2 (a shared view fragment) is a criterion, but the tool can't see it. Views are separate files, and they keep working unchanged because every leaf keeps its name.
- Making a group into a separate component (the Nest operator) is a further step. It is only possible when the group's functions read and write fields that nothing outside the group uses, because a component's data is private.
