# Coverage of the recordings

`rcm compare` says whether the model agrees with the recordings (chapter *Recordings and the comparer*). It can't say what nobody recorded. The coverage report does, for step 13 of *Extracting a model from an existing app*:

```
python3 -m rcm coverage SPEC.yaml MAP.yaml RECORDING.jsonl|FOLDER ... [--inventory INVENTORY.yaml] [--json OUT.json]
```

It answers two questions:

- **What does the app have that the model lacks?** Events, commands, observations and configuration values.
- **What does the model have that no recording checks?** Transitions, states and commands.

Only entries that match count. Nothing after a mismatch or an event that is not modelled is counted, and neither is that entry itself.

## The inventory

The recordings hold only the names that somebody recorded. A menu that was never opened is in no recording, and so in no report. The inventory closes that hole: a list of everything the app can receive, send, show and read at launch, made by reading its source.

```yaml
config:
  max_retries: on_reply()          # name: where it is, or any note
events:
  save.clicked: save()
  count.clicked: on_count()
commands: [http.put]               # a plain list is fine too
observe: [text, status, words, save.enabled]
```

It uses the app's names, the same ones as the recordings. The inventory of configuration values from step 2 is its first section. Names that turn up in a recording or the map but not in the inventory are reported, because they show that the inventory is incomplete.

Without an inventory the report still works, but it says that parts of the app may be missing and never reports that nothing is left.

## The report

For the example in `tests/fixtures/recording/`:

```
$ python3 -m rcm coverage app.yaml map.yaml recordings --inventory inventory.yaml
5 recordings: 1 not modelled yet, 4 match
  recordings/count-words.jsonl: not modelled yet; only its first 2 of 4 entries count

THE APP (names from inventory.yaml, the recordings and the map)
                      compared   mapped only  not modelled  out of scope
  configuration              2             0             0             2
  events                     5             0             1             0
  commands                   1             0             0             0
  observations               3             0             1             0
  not modelled:
    events: count.clicked  (on_count())
    observations: words
  configuration values tried:
    max_retries: 0, 2
    read_only: false, true

THE MODEL
  App: 1 of 1 transitions reached, 2 of 2 states
  Notes: 11 of 12 transitions reached, 8 of 8 states, 1 of 1 commands
    not reached: Due: always -> Quiet  [Notes/Due#always:#1]

3 left to cover or put out of scope
```

| Status of a name in the app | Means | What to do |
|---|---|---|
| **compared** | It is mapped and occurs in an entry that matches | Nothing |
| **mapped only** | It is mapped, but no entry that matches has it | Record a scenario that uses it |
| **not modelled** | The map does not mention it | Model it in a later slice, or put it out of scope |
| **out of scope** | The map leaves it out, with a reason | Nothing |

**A transition that is not reached is a guess.** It was read from the source, but no recording has confirmed it. In the example, the four recordings that match look thorough, and the report still finds one: an autosave that comes due after the text was changed back to what is saved. Recording that scenario covers it.

**Configuration values with only one value tried** are marked. Such a value is in the model, but its effect is not tested (step 10).

## When is it finished

The exit code is 0 when nothing is left: every name is compared or out of scope, and every transition is reached or out of scope. A transition is put out of scope in the map by the name in brackets, with a reason:

```yaml
out_of_scope:
  transitions: {"Notes/Due#always:#1": checked by hand}
```

That name contains the position of the branch, so it can change when the statechart does. A name that no longer exists is an error.

| Exit code | Means |
|---|---|
| 0 | Nothing is left |
| 1 | A recording does not match the model |
| 2 | A file can't be used |
| 3 | Something is left, or there is no inventory |

`--json` writes the full report, including which recordings reach each transition and how often.

## Limits

- **Reached is not the same as checked.** A transition counts when it fires in an entry that matches. If nothing it does is mapped, the match says little about it. Few *not modelled* observations and commands make this unlikely.
- **Guards are not covered both ways.** The report shows whether a transition fired, not whether its guard was ever the reason it did not.
- **Combinations are not counted**, neither of configuration values nor of states in parallel regions.
- **The inventory is only as good as the reading of the source.** Nothing checks that it is complete.
