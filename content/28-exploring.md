# Exploring at random

Recordings made by hand hold what somebody thought of. `rcm explore` tries what nobody did, for step 12 of *Extracting a model from an existing app*. It sends random valid inputs to the real app, compares what the app recorded with the model, and cuts each difference down to a few inputs:

```
python3 -m rcm explore SPEC.yaml MAP.yaml EXPLORE.yaml --app "COMMAND"
    [--runs 100] [--length 30] [--seed 1] [--recordings FOLDER] [--out FOLDER]
```

It needs two things besides the spec and the map: a way to drive the app, and a file that says which inputs are valid.

## Driving the app

`COMMAND` starts the app. The app reads one JSON object per line and answers each one with the entries it caused, in the recording format (chapter *Recordings and the comparer*), and then `{"ready": true}`:

| The app reads | It answers with |
|---|---|
| `{"play": 1, "config": {…}}` | The header and the `start` entry, launched with this configuration |
| `{"wait": 500}` | The entries of the timers that fired in these milliseconds |
| `{"source": "view", "event": "save.clicked"}` | The entry of this input, after it was handled |
| `{"source": "port", "event": "http.reply", "payload": {"status": 200}}` | The same. The answer of the outside world comes from the explorer, so nothing real may be connected to the ports |

With a recorder in place this is a short loop: `drive()` in `tests/fixtures/recording/app.py` has about 20 lines. A wait should move a virtual clock and not take real time. Every run starts the app anew.

The explorer checks that the app can be trusted. It plays the first run and every finding twice, and stops if the same inputs give two different recordings. It also stops if the app ignores the configuration or records another input than it was sent.

## What is valid

```yaml
config:                                                # simplest value first
  max_retries: [2, 0, 1]
  read_only: [false, true]
events:
  text.changed: {payload: {text: ["a", "", "b"]}}
  save.clicked: {needs: {save.enabled: true}}          # nobody can click a disabled button
  http.reply: {answers: http.put, payload: {status: [200, 503]}}
```

| Key | Means |
|---|---|
| `payload`, `config` | For each field a list to choose from, `{between: [low, high]}` for a whole number, or one fixed value |
| `needs` | What the app must show for the event to be possible |
| `answers` | The event answers this command. It is sent only while such a request is open, and once per request |
| `{one_of: rows}` in a payload | One element of the list the app shows under this name |
| `{request: id}` in a payload | The field `id` of the request being answered |
| `source` | `view`, or `port`. An event with `answers` is `port` anyway |
| `waits` (top level) | The waits to choose from. If not given: every delay in the model, half of it, and one millisecond more |

What is possible is decided from what the *app* shows and sends, never from the model, so a wrong model can't hide an input. Within a run, the inputs that were tried least in the present situation are the most likely.

Events that the map does not name are not sent, and are listed.

## What it finds

**Differences.** Here the model of the example was changed so that it does not reset the number of failures when a new save begins. No recording made by hand notices, but a random run does. The explorer cuts its 30 inputs down to 8:

```
100 runs (seed 1), 3000 inputs: 93 match, 7 mismatch; 13 of 13 transitions reached

MISMATCH after 8 inputs
    launch {"max_retries": 1, "read_only": false}
    text.changed {"text": "a"}
    wait 3000 ms
    http.reply {"status": 503}
    wait 1000 ms
    text.changed {"text": ""}
    http.reply {"status": 200}
    wait 3000 ms
    http.reply {"status": 503}
    status: the app shows "Retrying…", the model "Could not save"; save.enabled: the app shows false, the model true
```

The same difference is reported once, however many runs show it.

**Crashes.** If the app ends or does not answer within 20 seconds, that is a finding too, cut down in the same way.

**Missing scenarios.** With `--recordings`, a run that matches and reaches a transition that no recording in the folder reaches is cut down and kept. In the example it finds the one that the coverage report was missing: an autosave that comes due when nothing is unsaved.

With `--out`, findings and new scenarios are written as recordings. Put them with the others:

- `covers-…` matches already.
- `mismatch-…` fails `rcm compare` now. It matches once the model is corrected, and keeps the fault from coming back. If the *app* is wrong, the fix is in the app and the scenario has to be recorded again.
- `crash-…` holds what the app did up to the crash.

| Exit code | Means |
|---|---|
| 0 | No difference found |
| 1 | A difference or a crash |
| 2 | A file or the app can't be used |

The same seed gives the same runs, as long as the app and the files stay the same. Use another seed to look further.

## Limits

- **Finding nothing proves nothing.** It says that this many random inputs, from the choices given, showed no difference in what the map compares.
- **A run ends at its first difference**, so a common fault hides rarer ones behind it. Correct it and explore again.
- **Cut down is not minimal.** Inputs are removed in blocks and values are simplified one at a time. A shorter scenario that needs two changes at once is not found.
- **Two faults that show in the same place look like one**: the same event and the same observation, command port or timer.
- **A slow start is paid on every run**, and cutting down one finding takes up to 300 runs. Drive a slow app without its window if you can.
