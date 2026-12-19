# Version diffs

A text diff of two spec files is readable, because the files are well structured. But it shows lines, not parts: a state that moved into a parent shows up as a removal and an addition, and a renamed event shows up everywhere it is used. A model has a fixed set of kinds of part (components, states, transitions, events, ports, fields, functions, views and the evidence that goes with them), and each can only be added, removed or changed. So two versions can be compared part by part, and the result drawn in the model views.

One command does it, for any spec in the notation:

| Command | Writes |
|---|---|
| `python3 -m rcm diff OLD.yaml NEW.yaml` | The outline of the changes, grouped by component and by what they reach (interface, events, data, states and transitions, functions, views, evidence) |
| `python3 -m rcm diff SPEC.yaml --from REV [--to REV]` | The same, for one spec at two git revisions (without `--to`, the working tree) |
| `... --html OUT.html` | A self-contained compare page: every model view with the changes marked, plus three views of its own |
| `... --json OUT.json`, `... --changelog OUT.md` | The change list and union graph as data; the changes in sentences |

`sh tools/diff-examples.sh` regenerates the committed examples in `viz/diff/`, and `tests/test_diff.py` checks they are current.

## How parts are matched

The diff works on the graph export (`rcm graph`), not on the YAML, so it compares what the interpreter loads. Parts are matched by name first. A part that has no match by name is paired with one whose links are mostly the same: a renamed state keeps its transitions, a renamed event keeps the places that raise and handle it, a renamed field or function keeps its body. So a rename is reported once, and a state that moved into a new parent is a move, not a removal and an addition.

Besides add, remove and change, the diff names the changes that a reviewer thinks in: rename, move, retarget (a transition goes elsewhere), reorder (branches tried in a new order), refine (an atomic state gets children), flatten, split (one event becomes several) and retype (a part gains a type without changing its meaning, which is quiet). Each change says what it reaches, and changes to what a parent, a view or an adapter relies on make the verdict *breaking*.

## Behaviour on both versions

The spec's scripts are replayed on both versions, input by input. Each input is *same*, *mapped* (the same once renamed and refined states are read in the old names), *differ* or *error*. The first input that differs is usually where to look first. For the HMI safety fix, the two flaws it fixed show up as the `replug` and `offline` scripts parting from input 10 and 12.

## The compare page

The page has the seven model views, drawn on the union of both versions, with a bar to switch between **Before**, **Diff** and **After**:

| Mark | Means |
|---|---|
| `+` badge, solid outline | added |
| `−` badge, dashed and faded | removed |
| `~` badge, halo | changed (renamed, moved, retargeted and so on) |
| dashed grey arrow | the old form of a changed transition |

Colour is kept for what kind of primitive a part is, so the marks are shapes and badges. **Flick** (`f`) switches back and forth between Before and After in place, and **Morph** animates from the old layout to the new one: removed parts fade out, moved ones slide, added ones fade in. The **Changed** lens lights each change and what it touches, such as the transitions into a renamed state.

| View | Shows |
|---|---|
| **Changes** | The verdict, a correspondence map from old parts to new ones, the outline, and the changelog with a button to copy it as Markdown |
| **Behaviour** | Each script's inputs side by side on both versions; a click opens that step of the trace in the chart |
| **Screens** | The view drawn on both versions after each input, side by side or flicked, with the elements that differ outlined |

Each version is loaded in a process of its own, so a spec whose notation the current interpreter no longer reads cannot be compared; the command says so.
