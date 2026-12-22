# Recordings and the comparer

Chapter *Extracting a model from an existing app* builds a model slice by slice and checks it against the real app after every one. This chapter describes the three files that make the check possible, and the command that runs it:

```
python3 -m rcm compare SPEC.yaml MAP.yaml RECORDING.jsonl|FOLDER ... [--script OUT.yaml]
```

| File | Says | Written by |
|---|---|---|
| **Recording** | What the app did, in the app's own names | A recorder inside the app |
| **Map** | What those names are in the model | You, growing with the model |
| **Spec** | The model so far | You |

A recording never mentions the model. So it stays valid while the model is renamed, split and restructured, and only the map changes.

## The recording

A recording is a JSON Lines file. The first line is a header, and every other line is one event the app handled:

```json
{"recording": 1, "app": "notes", "scenario": "save", "config": {"max_retries": 2, "read_only": false}}
{"t": 0, "source": "start", "event": "launch", "seen": {"text": "", "status": "Saved"}}
{"t": 0, "source": "view", "event": "text.changed", "payload": {"text": "Buy milk"}, "seen": {"text": "Buy milk", "status": "Edited"}}
{"t": 500, "source": "view", "event": "save.clicked", "commands": [{"command": "http.put", "payload": {"body": "Buy milk"}}], "seen": {"status": "Saving…"}}
```

| Key | Holds |
|---|---|
| `config` (header) | Every configuration value read at launch; `{}` if there are none |
| `clock`, `version`, `scenario` (header, optional) | The date and time at `t` = 0, the app's version, what was done |
| `t` | Whole milliseconds since launch. It never goes back |
| `source` | `start` (the first entry, the launch), `view`, `port` or `timer`. An optional last entry with `end` says that nothing more happened until then |
| `event`, `payload` | What arrived |
| `commands` | What the app asked of the outside world while it handled the event, in order |
| `seen` | What the user can see afterwards. A name keeps its value until it is reported again, so an entry may hold everything or only what changed. `null` means not shown |

`rcm/recording.schema.json` is the exact definition, and every recording is checked against it when it is read.

**What the recorder must get right:**

- Record *every* change that shows, including those no user caused. A change without an entry looks like a difference in the next one.
- Write the entry after the event is handled, so that `commands` and `seen` belong to it.
- Record the app's own timers when they fire.
- Leave out passwords and personal data. Recordings are committed.

## The map

```yaml
config: {event: Config.loaded, with: {max_retries: $.max_retries, read_only: $.read_only}}

events:
  text.changed: Edit                       # the payload is passed on as it is
  autosave: {timer: Edited}                # the app's timer is the `after` of this state
  http.reply:                              # the first rule that fits
    - {when: {$.status: 200}, event: Server.stored, with: {}}
    - {event: Server.refused, with: {}}

commands:
  http.put: {command: Server.put, with: {text: $.body}}

observe:
  text: /children/Running/data/text        # a path in the view-model
  dialog: {in: {Confirm: save-changes, Choosing: open-file}, else: null}     # by active state

out_of_scope:                              # name: why
  config: {theme: looks only}
  events: {http.reply.status: only success or failure matters}
```

*An excerpt of the example's map, with an invented `dialog`.*

| Part | Forms |
|---|---|
| `config` | The event that carries the launch configuration (chapter *Extracting*). It is sent right after the start |
| `events` | A model event, or a record with `event`, `with`, `when`, and for a nested component `target` (and `key` for one of a replicated state). Or `{timer: State}`. Or a list of these |
| `commands` | A model command, or `{command, with}` |
| `observe` | A view-model path; `*` takes the rest of the path from every item of a list. Or `{path, values, else}`, to translate a value. Or `{in: {State: value}, else}`, where the first active state wins |
| `with` | `$.a.b` reads the app's payload and `{from: $.a.b, values: {…}, else: …}` translates it. Anything else is literal. Without `with`, the whole payload is passed on |
| `out_of_scope` | Names left out on purpose, with the reason. A payload field is written `event.field`. Transitions can be listed too, for `rcm coverage` |
| `tolerance_ms` | How far a timer may be off; 1 if not given |

Every model name in the map is checked against the spec, so a misspelt state or event is an error and not a silent gap.

**A name in neither place is not modelled yet.** The comparer lists it after every run. The list holds only what was recorded; chapter *Coverage of the recordings* finds the rest.

## The three results

| Result | Means | Exit code |
|---|---|---|
| **match** | Every entry was compared and agrees | 0 |
| **mismatch** | The model did something else. The comparer reports the recording's line, the difference and the model's last step, and stops there | 1 |
| **not modelled yet** | Everything agrees up to an event the map does not name | 3, if nothing mismatches |

Exit code 2 means that a file can't be used. A recording in which nothing was compared at all counts as *not modelled yet*, not as a match.

After every entry the comparer checks:

- **Commands**, with their payloads: the same ones in the same order on each port. The order between two ports is not compared.
- **Observations:** everything the app has shown so far that the map names, not only what changed.
- **Time.** The app's timers must fire when the model's do. If a model timer fires that the app did not record, nothing that is compared may change.
- **The model's invariants.**

An event that is out of scope is still checked: nothing that is compared may change because of it.

`--script OUT.yaml` writes the inputs as an ordinary script, so the recording can be stepped through with `rcm run` or drawn with `rcm viz SPEC OUT.html --scripts OUT.yaml`.

## The example

`tests/fixtures/recording/` holds a whole round. `app.py` is a small note app written the usual way, with flags, callbacks and timers: it saves by button and by itself after three seconds, retries a failed save, and can be read-only. It has no user interface. Its recorder is about 20 lines, called from the one place where every event passes.

The model has no flags. `is_saving` became the state `Busy`, `waiting_to_retry` became `Waiting`, and a running autosave timer became `Edited`.

```
$ python3 -m rcm compare app.yaml map.yaml recordings       # in tests/fixtures/recording
part recordings/count-words.jsonl: not modelled yet, 2 of 4 entries match (6 observations, 0 commands compared)
     line 4, t=0: count.clicked
     the event count.clicked is not in the map
ok   recordings/read-only.jsonl: match, 3 entries (9 observations, 0 commands compared)
ok   recordings/retries-none.jsonl: match, 6 entries (18 observations, 2 commands compared)
ok   recordings/retries.jsonl: match, 10 entries (30 observations, 4 commands compared)
ok   recordings/save.jsonl: match, 11 entries (33 observations, 2 commands compared)

not compared, because the map does not mention them:
  observations: words

4 match, 1 not modelled yet
```

The word count is the next slice. `tests/test_compare.py` also plants nine faults in the model, such as a timer that is 100 ms off or a missing guard, and checks that each one is found.

The app and the model were written by the same author at the same time, so the example shows that the tools work, not that the method finds the model of a real application.

## Limits

- **A match covers what was recorded and mapped, nothing else.** The number of observations and commands compared is printed so that a thin comparison is visible.
- **Only the first difference per recording is reported.**
- **Configurable delays need a clock port.** `after` takes a fixed number of milliseconds. If the app reads a delay from its configuration, model it as a command that starts the timer and an event when it is due.
- **`int64` fields are strings** in protobuf's JSON form, so observe them as strings or use `int32`.
- **A tolerance hides real differences** up to its size. Controlling the app's clock is better than raising it.
