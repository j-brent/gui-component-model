# Integrating the editor into the shared files

The branch `prog/editor` does not touch these files; add the lines below when merging.
(`tests/test_cpp_target.py`, `tests/test_rust_target.py`, `tests/test_rules.py` and the docstring of
`tests/test_live_sim.py` are already edited in the branch.)

## index.html

1. Tab entry: in the `Targets` tab list (the line with `['kitchen','Replicate: kitchen timers']`), append

   ```js
   ,['editor','The text editor']
   ```

   so the list ends `…,['kitchen','Replicate: kitchen timers'],['editor','The text editor']]},`.

2. Section, after the `kitchen` section and its `<style>` line:

   ```html
   <section id="editor"><div class="wrap md" data-md="content/17-editor.md"></div></section>
   <style>#editor .md p img{width:min(240px,30%);border-radius:10px;margin:0 8px 8px 0;vertical-align:top}#editor .md p img[alt^="Live"]{width:min(560px,100%)}</style>
   ```

3. Play links, appended inside `<div class="demos">` after the two kitchen links:

   ```html
   <a href="https://j-brent.github.io/gui-component-model/editor-cpp/editor_app.html">Play the text editor: C++ + QML</a><a href="https://j-brent.github.io/gui-component-model/editor-egui/">Play the text editor: Rust + egui</a>
   ```

4. Views tab renderer (only if editor previews are ever added to `content/view-previews.json`): the
   JS renderer needs a `TextField` case: draw a text input (a `<textarea>` for
   `textFieldType: "longText"`) showing the bound `text`, disabled when a `checks` binding is false.
   No previews are added by this branch, so nothing is needed now.

## .github/workflows/pages.yml

In `env.APPS`, append ` editor:--sim=specs/editor/sim.yaml`:

```yaml
  APPS: "mastermind: hmi:--sim=specs/hmi/sim.yaml blackjack: watch:--sim=specs/watch/sim.yaml kitchen: editor:--sim=specs/editor/sim.yaml"
```

and in the comment on line 4 mention the editor among the apps generated with `--sim`
("The HMI, the watch and the editor are generated with --sim").

## tools/regen.sh

- In the contract loop, add `editor/editor editor/sim`:

  ```sh
  for s in mastermind/mastermind hmi/hmi hmi/sim blackjack/blackjack watch/watch watch/sim kitchen/kitchen kitchen/timer editor/editor editor/sim; do
  ```

- After the watch generator loop:

  ```sh
  for gen in qml cpp egui; do
      python3 -m rcm gen-$gen specs/editor/editor.yaml neutral apps/editor-$gen --sim specs/editor/sim.yaml
  done
  ```

## tests/test_qml_replays.py

Add to `APPS`:

```python
"editor-qml": "editor",
```

## content/05-next.md

Add a section before "# Next steps" (rename the round as fits the merge order):

```markdown
# Done in round thirteen: the text editor

1. **The text editor** (chapter *The text editor*) on all three targets and on the Pages site, with a simulated file store that can fail or hang.
2. **`TextField`**, a built-in view component for text input: the opaque leaf of the coverage chapter, in QML, egui and every replay.
3. **In-flight states with timeouts and late answers**: listing, loading and saving each wait in a state of their own, give up after 5 s, and do not accept an answer meant for another request.
4. **A `gen-cpp` fix**: CEL values are copied, so `list.filter(…)[0].field` no longer reads a dead temporary.
```

and in "# Next steps":
- item 1: add "and the text editor decisions (chapter *The text editor*)";
- item 2: remove "text editor" from the list of remaining programs.

## Optional: content/08b-view-components.md

In the table "Our additions to A2UI", a row:

```markdown
| `TextField` | A text input drawn by the toolkit (A2UI has one of that name). It shows `text` and sends its `action` on every change, with `{"@value": true}` in the context standing for the new text; `textFieldType: "longText"` is multi-line (the text editor) |
```

and in the sentence listing the built-in view components, add `TextField`.
