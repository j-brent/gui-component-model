# Short answers

**Could every program be implemented as a state machine?**
Yes. Formally, any program on a machine with finite memory already is one, and that version tells you nothing. The useful version splits the state in two. *Control state* is a small, finite set of modes, organised as a statechart. *Data* is a typed value of any size. Every GUI program in the test bench below fits this split. The model is a deterministic step function: (control, data, event) → (control′, data′, view, commands).

**What properties do the states have?**
A state has an identity, a kind (atomic, exclusive-or compound, or parallel), an initial child, entry and exit actions, the timers and subscriptions that live exactly as long as it does, an optional view fragment, and an optional invariant over the data. The full list is in *The formalism*.

**Can states be nested?**
Yes, in two ways. *Exclusive* nesting means exactly one child is active (a screen contains sub-screens). *Parallel* nesting means all children are active at once (the workout runs while the device link and the safety monitor run beside it). Nesting gives the model its compactness. It is also the main composition operator for building programs from parts.

**How do we decide what is a state and what is data?**
A distinction becomes a control state only if it changes one of three things: which events are accepted, the *structure* of the view, or which timers and ports are active. Anything that is counted, measured, listed or edited is data. Anything that can be computed from other state is derived and is never stored. This one rule settles a real disagreement between your two Blackjack implementations (see the test bench).

**Is it minimal?**
It has six primitives: event, state, data, transition, view and port. It has one step rule and four ways to compose. Everything else is either a derived pattern or left out: history, choice pseudostates, deferred events, do-activities, SCXML `invoke`. Each item in *Reuse ledger* says where it came from and what was left behind.

**Does it cover 60–80% of programs?**
All nine test programs fit, from a digital watch to a platformer, though three needed a named pattern on top of the core. I can't honestly put a percentage on "programs in the wild" from nine samples. *Coverage and limits* gives the kinds of program it does not handle well, and a cheap way to measure coverage properly.
