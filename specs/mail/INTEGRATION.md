# Integrating the mail client into the shared files

Everything below goes into files this branch does not edit. Add each line next to the kitchen
timers' entry.

## index.html

1. Play links, at the end of `<div class="demos">` (line ~57):

```html
<a href="https://j-brent.github.io/gui-component-model/mail-cpp/mail_app.html">Play the mail client: C++ + QML</a><a href="https://j-brent.github.io/gui-component-model/mail-egui/">Play the mail client: Rust + egui</a>
```

2. The section, after the kitchen section (line ~154):

```html
<section id="mail"><div class="wrap md" data-md="content/21-mail.md"></div></section>
<style>#mail .md p img{width:min(200px,30%);border-radius:10px;margin:0 8px 8px 0;vertical-align:top}#mail .md p img[alt^="Live"]{width:min(560px,100%)}</style>
```

3. The tab entry, in `TABS`, at the end of the `targets` list:

```js
['mail','The mail client']
```

## .github/workflows/pages.yml

Append to `APPS` (it has a simulator):

```
mail:--sim=specs/mail/sim.yaml
```

so the line reads `APPS: "… kitchen: mail:--sim=specs/mail/sim.yaml"`.

## tools/regen.sh

1. In the contract loop (line 5), add `mail/mail mail/sim` (Compose's contract is written with `mail/mail`).
2. After the `expand` lines:

```sh
python3 -m rcm expand specs/mail/mail.yaml neutral specs/mail/views/neutral.expanded.json
```

3. With the apps that have a simulator:

```sh
for gen in qml cpp egui; do
    python3 -m rcm gen-$gen specs/mail/mail.yaml neutral apps/mail-$gen --sim specs/mail/sim.yaml
done
```

## tests/test_qml_replays.py

Add to `APPS`:

```python
"mail-qml": "mail",
```

## content/05-next.md

Under the round in which this is merged ("Done in round …"):

```markdown
N. **The mail client** (chapter *The mail client*) on all three targets, with a simulated server and network: in-flight states, latest wins, an outbox, failure and retry, a lost line. CEL `+` on strings in the C++ and Rust translators.
```

In "Next steps", item 2: remove "mail client" from the list of remaining programs, and add to item 1
"and the mail client decisions (chapter *The mail client*)".

## Already done on this branch

- `tests/test_cpp_target.py`: `"mail"` in `APPS`.
- `tests/test_rust_target.py`: `"mail"` in `APPS`.
- `tests/test_live_sim.py` needs no change: `--app mail` works as it is
  (`python3 tests/test_live_sim.py --app mail ref qml cpp BUILD rust`).
