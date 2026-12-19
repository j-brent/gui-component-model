# Is there a structured program theorem for GUIs?

In 1966 Corrado Böhm and Giuseppe Jacopini showed that any flowchart program can be rewritten with three constructs: **sequence**, **selection** (if–then–else) and **iteration** (a while loop). The result became known as the *structured program theorem*. Two years later Edsger Dijkstra's letter *Go To Statement Considered Harmful* turned it into a campaign for structured programming.

The reactive component model on this site makes a claim that sounds similar. Any GUI program can be described with six primitives: events, states, one data record, transitions, a pure view and ports. Those primitives combine with four operators: Nest, Parallel, Replicate and Wire. Modes go in a statechart, everything else goes in the record, the screen is a pure function of both, and the outside world is reached only through ports.

How far does the analogy go? It holds as an analogy about method, and it fails as an analogy about status. The theorem's history also contains a warning that applies directly to the model.

## Where the analogy holds

**Both offer a normal form.** A program of any shape is rewritten into a small set of constructs that compose. The constructs line up loosely:

| Structured program theorem | Component model |
|---|---|
| selection | exclusive (`xor`) state: a sum, exactly one child active |
| iteration | Replicate: one instance per element of a collection in the record |
| sequence | run-to-completion steps, one event after another |
| (no counterpart) | parallel (`and`) state: a product, every region active |

The last row has no counterpart because the theorem is about a single sequential computation.

**Both aim at local reasoning.** Dijkstra's argument was that the position in the program text, together with the loop counters, should tell you how far the computation has gone. The component model makes a similar promise. The active configuration and the record describe everything that is true now. With the same initial state and the same events, every conforming implementation produces the same sequence of configurations, data, views and commands. That trace is the specification.

## The folk-theorem warning

In *On Folk Theorems* (1980), David Harel examined the structured program theorem as it is usually quoted. He showed that its universality is cheap. One while loop around a case statement, driven by a variable that holds the current flowchart node, simulates any flowchart. So "every program can be written with if and while" says very little about whether the program is well structured. Control has simply moved into a variable.

The component model has the same cheap universality. Put a single state at the root, put everything in the record, and write one action per event that updates the record. That is a valid component, and it is exactly how Redux and the Elm architecture work. The model's own formalism says so: the whole program is a deterministic Mealy machine whose state is the configuration and the record together. Every program fits that description, so the fact that the model can express everything is no evidence that it is good.

For the model, as for the theorem, the value is in a rule that stops control from hiding in data. Here that rule is the **state vs data** test. A distinction becomes a control state only if it changes:

- which events are accepted,
- the structure of the view, or
- which timers, subscriptions or ports are active.

Everything else goes in the record. This is the model's answer to Harel's warning. It forbids the "one loop and a variable" encoding wherever the variable would really be a mode.

## Where it breaks

**A theorem vs a discipline.** Böhm and Jacopini proved a result. The component model is a design discipline, tested on nine programs in depth and thirty in outline. Whether it fits real GUIs well is an empirical question, and the evidence is examples, not a proof.

**Statecharts are not structured in Dijkstra's sense.** A transition in a statechart may leave any number of enclosing states and enter another branch of the tree directly. That is a goto across levels. Harel's own digital watch, which this site runs, is full of such transitions. For example, the last field of the alarm-setting display returns straight to the alarm display through its history. Esterel, a synchronous language built on structured control, has no gotos at all, and SyncCharts, its graphical form, does not allow transitions that cross levels. The component model allows them. That makes it closer to "flowcharts with nesting" than to structured programming.

**A different object.** The theorem is about control flow inside one computation that runs to an end. A GUI is reactive. It runs indefinitely, it is driven by events, and it depends on time and the outside world. The parts of the model that matter most have no counterpart in the theorem: ports, determinism, and the trace as the specification.

## The same trade-off, from the other side

The restructuring construction behind the theorem works by adding variables. Later work showed that this cost can't always be avoided. Knuth and Floyd (1971) showed that some flowcharts can't be written with only if and while unless variables are added or code is duplicated. Kosaraju (1974) showed that loops with exits from *n* enclosing levels form a strict hierarchy of expressive power.

The component model meets the same trade-off when a flat statechart, with one exclusive root and no states inside states, is turned into a nested one:

- **Grouping costs nothing.** Any tree of empty compound states can be placed over the flat states. Nothing in a trace changes, because states hold no data and a trace's configuration names only the innermost states.
- **Lifting has conditions.** A branch that several states share can move up to their group, so it is written once. Four rules make that safe. They are stated in full, with the reason for each, in [From a flat statechart to a nested one](index.html#flat), which this summary follows:
  1. **L1** every member has the same branch: event, guard, actions and target;
  2. **L2** it is the last branch for its event in each member, because inner states are tried first;
  3. **L3** its target exits and enters the same states as before. That holds for a target outside the group, and for the group itself when the group's initial is the member the branch went to;
  4. **L4** entry actions, exit actions and timers move only as whole lists, and only when no transition goes between two members of the group.
- **Some structure can't be flattened without paying.** A timer owned by a group keeps running while control moves between the group's members. A timer owned by a member restarts every time that member is entered. A dialog that closes 30 seconds after it opened, whichever of its pages is shown, needs a group timer. A single flat statechart with the same record can't express it. It needs extra data, such as a deadline, or an extra parallel region. Those are the counterparts of Böhm and Jacopini's added variables.

This last point is also the model's version of Harel's warning. Flattening is always possible if you are willing to move control into data. Nesting is what avoids it.

## What a real theorem would look like

The analogy suggests two precise claims that the model could prove rather than illustrate:

1. **A positive result.** Lifting under the four rules above never changes a trace, except for the names of the states that own a transition. It follows from the step rule. `python3 -m rcm nest` already checks it on examples by replaying the same scripts on the flat and the nested statechart ([From a flat statechart to a nested one](index.html#flat)). A check on scripts covers only the steps those scripts take, so it illustrates the result. It does not prove it.
2. **A negative result.** Some nested statecharts have no flat equivalent with the same record. The group timer is the simplest case.

Together they would say what nesting adds, not only that it is possible. That is roughly what Harel asked of the structured program theorem: not "everything can be written this way", but "this structure carries information that the alternatives lose".

## References

- Corrado Böhm and Giuseppe Jacopini, "Flow Diagrams, Turing Machines and Languages with Only Two Formation Rules", *Communications of the ACM* 9(5), 1966, pp. 366–371.
- Edsger W. Dijkstra, "Go To Statement Considered Harmful", *Communications of the ACM* 11(3), 1968.
- Donald E. Knuth and Robert W. Floyd, "Notes on Avoiding 'go to' Statements", *Information Processing Letters* 1(1), 1971.
- S. Rao Kosaraju, "Analysis of Structured Programs", *Journal of Computer and System Sciences* 9(3), 1974.
- David Harel, "On Folk Theorems", *Communications of the ACM* 23(7), 1980.
- David Harel, "Statecharts: A Visual Formalism for Complex Systems", *Science of Computer Programming* 8, 1987.
