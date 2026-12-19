# Model views

Until now the explainer drew only one primitive as a picture: the states, as nested boxes. Transitions and ports were text tables, events appeared only as rows of a trace, and a nested component was drawn as if it were plain states. The hand-drawn charts had also drifted from the specs.

Every model is now drawn from its spec, by two commands that work on any spec in the notation:

| Command | Writes |
|---|---|
| `python3 -m rcm graph SPEC [OUT.json]` | Every primitive of the spec and the links between them, as JSON: states, transitions (one per branch, plus entry and exit actions), events with where they come from, ports, data fields, functions with the fields they read and write, and the wiring of nested components |
| `python3 -m rcm viz SPEC OUT.html` | One self-contained page of views, with the spec's golden traces replayed into it. No server and no libraries: open it from disk |
| `python3 -m rcm viz-all [SPECS_DIR] [OUT_DIR] [--graphs DIR]` | A page for every `SPECS_DIR/<name>/<name>.yaml`, an index page, and each graph as JSON. A new model in `specs/` is picked up without any change |

Fields read and written come from each function's CEL body. A function without a body is read from its contract text (`field :=`, `field +=`) and is marked "from contract", since that is a guess.

## The seven views

| View | What it is about | How the other primitives appear |
|---|---|---|
| **Chart** | States and their nesting, as before | Transitions as arrows on demand and as rows inside the box when they have no target; ports as pins on the component's edge; the view as a pin on the left; data fields as a strip; nested components as double boxes with their props, outputs and the events told to them |
| **Sequence** | Events over time, from a golden trace | Lifelines for the view, each region, each nested component and each port. Each band is one run-to-completion step, so a single event fanning out into several regions, a child and a port is visible at once |
| **State × event** | Which events each state accepts | Each cell holds the target, guard, commands and raised events; cells inherited from an enclosing state are in italics |
| **Ports** | What the program needs from the platform | Each component's commands out and events in, per port |
| **Data** | Who reads and who writes each field | Guard, action and payload functions, and the props of nested components |
| **Region graph** | The logic inside one state | Its states as a node-and-arrow graph laid out from where it starts; exits are stubs |
| **Interfaces** | Components as reusable parts | The composition tree, and each component's props, events, outputs and ports |

The chart also plays a golden trace: the active states fill, the transitions that fired are drawn, commands light the port pins and changed fields light the data strip.

## The focus lens

One selection is shared by every view. Click anything (a state, an arrow, a row, a pin, a field, a cell, a lifeline) and every view lights what it touches and dims the rest: a state lights its transitions, the ports they use, the fields they read and write and the states their guards test. The lens buttons do the same for a whole kind of primitive, such as every port or every data field. The selection is kept in the page address, so a link can point at one item.
