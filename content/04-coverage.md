# Coverage and limits

## What the test bench shows

All nine programs could be written in the model. Five fit directly (watch, Blackjack, Mastermind, drawing, HMI). Three needed a named pattern on top of the core:

| Pattern | Needed by | What it is |
|---|---|---|
| **Opaque leaf** | Text editor, drawing (text tool) | A toolkit widget with a declared interface (props in, events out) whose inside is not modelled |
| **In-flight state** | Text editor, image app, mail, HMI | Every effect the user waits on gets a state that says what it is waiting for |
| **Latest wins** | Image app, watch timeouts | Requests carry an id stored in data; results with an old id are dropped |
| **Cache of remote truth** | Mail, HMI outbox | Data mirrors a server; a pure merge function reconciles it |

One program strained: the platformer, not in meaning but in the number of steps per second it requires.

## Where the model will not help much

- **Programs whose substance is inside one widget.** A word processor's page layout or a 3D modeller's viewport is mostly algorithm, not interaction. The model describes the shell around it and treats the core as an opaque leaf.
- **Hosts of other programs.** A web browser, a plugin host or a scripting environment loads behaviour at run time. Replicate covers a fixed kind of child, not arbitrary code.
- **Hard real-time.** The model says *what* happens on each event, not *how fast*. Deadline guarantees need a timing model on top.
- **Collaborative editing.** Several writers converging on one document need merge semantics (for example CRDTs). These can live in data functions, but the model gives no help in designing them.

## How to measure coverage properly

Nine samples can't support a percentage. A cheap protocol: pick 30 programs at random from a stratified list (desktop, mobile, web, embedded; consumer, professional). For each, write only the statechart outline and the port list, about 15 minutes per program, and score it as *fits*, *fits with a pattern* or *does not fit*. The share in the first two classes is the coverage estimate, and every *does not fit* names a missing pattern.
