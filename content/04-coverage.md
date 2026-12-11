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

## The 30-program sample

The sample, scored at outline depth, is in the table below. The result:

| Verdict | Programs |
|---|---|
| Fits directly | 10 |
| Fits with a named pattern | 16 |
| Strains (fits, but the substance is elsewhere) | 3 |
| Does not fit | 1 |

So **26 of 30 fit**, with or without a pattern. Treat it as an upper bound. The programs were picked by hand to cover four platforms and many genres, not drawn at random, and they were scored by the same person who wrote the model.

Two missing patterns showed up that the nine-program bench did not reveal:

- **Hosted code:** behaviour loaded at run time. VS Code extensions, Blender scripts, phone apps projected into a car.
- **Collaborative merge:** Google Docs and Figma multiplayer.

Both sit outside the model's scope, in line with the limits listed above.

The patterns used most were in-flight states (13 programs), opaque leaves (11), caches of remote truth (10) and Replicate (8). Replicate is therefore the next thing the interpreter needs.
