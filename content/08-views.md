# The view contract

The model says almost nothing about views. It says exactly two things, and calls them the **view contract**:

1. **What a view may read:** one JSON document, the *view-model*.
2. **What a view may send:** the events the component declares, each with its payload type.

That is the whole of the model's view concern. A view is anything that reads the view-model and sends those events. How it draws, which toolkit it uses and how it lays things out are outside the model. The next section describes one optional way of writing views; it is not part of the model.

## What a view may read

| Path | Holds |
|---|---|
| `/data/…` | The component's record, in protobuf JSON form |
| `/props/…` | Props from the parent |
| `/state/<State>` | `true` while that state is active |
| `/enabled/<Event>` | `true` while that event would fire a transition. Derived, never stored. |
| `/children/<State>` | The view-model of the component held by that state, while it is active |
| `/derived/<name>` | Values computed from data and state for the view (only when the spec declares `derived`). Never stored. |

`/enabled/…` is the model's version of the `canHit` / `canSplit` properties in your Blackjack controller. No view has to work out on its own when a button is allowed.

## What a view may send

The events under `events:` in the spec, with their payload messages. A view cannot send port events (`Random.drawn`) or another component's events. A nested component's view sends to that component, which is how `Pause` reaches the Workout and not the Machine.

## Derived values: what the player may see, not how it looks

`derived` is for values the model is responsible for but does not store. In Blackjack it is the table as the player may see it: the hand totals, and the dealer's hole card turned face down while the player plays. Hiding the hole card is a rule of the game, so it belongs to the model.

**Rule:** a derived value may compute and may hide, but it carries no presentation. No colours, no display words, no symbols. Blackjack's first version broke this rule: its `table` returned card colours, frame colours and labels such as "Blackjack!". The current `table` returns only cards (rank and suit, with rank `hidden` for a face-down card), totals, the active flag, the result and a bust flag. The view turns those into colours and words.

## The contract as a file

`python3 -m rcm contract SPEC.yaml` writes one JSON Schema per component, for example `specs/blackjack/contract/Blackjack.view-contract.json`. It describes the view-model exactly: every field of the record with its type, every state and event flag, the props, the derived values and the children. Under `x-events` it lists each event with the schema of its payload.

JSON Schema was chosen because almost every language and toolkit can read it. Someone who writes a view by hand, in a toolkit we do not generate for, needs only this file.

Two checks keep the contract honest (`tests/test_rules.py`):

- The checked-in contract file equals the one generated from the spec.
- Every view-model recorded while running every golden script fits the contract: 69 for Mastermind, 72 for the HMI (its nested Workout is checked through `/children`), and 48 for Blackjack.

## Who checks a view

`python3 -m rcm check SPEC.yaml` checks every view of the spec against the contract. It reports a path that does not exist, a misspelt field in a format string, an event the component does not accept, and an action payload of the wrong type. The traces then check that the view sends the right events at the right time: every generated app replays every golden script by clicking its own buttons.
