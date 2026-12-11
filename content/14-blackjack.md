# Blackjack: an application with real rules

Blackjack is the third application of the model, after Mastermind and the HMI. It follows the rules of your C++ core, [j-brent/blackjack](https://github.com/j-brent/blackjack) (`blackjack/game.cpp`). Most of its logic is in the data (a deck, the hands, the totals). The statechart is small.

![Split eights, first hand active, hole card face down](docs/screens/blackjack-qml-split.png) ![Round over: one win, one bust](docs/screens/blackjack-qml-split-over.png) ![The dealer reveals a soft 17 and must hit](docs/screens/blackjack-qml-dealer.png) ![Player blackjack](docs/screens/blackjack-qml-blackjack.png)

*Generated Python + QML app. The conformance replay took these screenshots.*

## The spec

`specs/blackjack/` contains:

- `blackjack.yaml`: the statechart, data, events, the Random port, 21 functions and 7 invariants;
- `blackjack.proto`: the types;
- native bodies in `blackjack.py`, `native/blackjack.cpp` and `native/blackjack.rs`;
- the neutral view;
- 9 scripts and their golden traces.

| Part | Content |
|---|---|
| States | `WaitingForDeal`, `Shuffling`, `PlayerTurn`, `DealerTurn`, `RoundOver` |
| Events | `Deal`, `Hit`, `Stand`, `Split` (`Deal` also starts the next round, as `deal()` does in the reference) |
| Data | `deck` (cards), `next` (index of the next card), `hands` (each `{cards, result}`), `active` (index), `dealer` (cards) |
| Port | `Random.shuffle{n}` returns `Random.shuffled{order}`, a permutation of 0…n−1. The core turns card number i into rank i % 13 + 1 of suit i / 13. Randomness stays outside the core. |
| Clock | `DealerTurn` draws one card every 600 ms (`after`), so live play shows each draw. |

```yaml
PlayerTurn:                # the active hand is data (an index), not a state
  always:
    - {if: naturalDealt, to: DealerTurn}     # either natural ends the player's turn
    - {if: allDone, to: DealerTurn}
    - {if: activeBust, do: stand}            # a bust hand is done by itself
  on:
    Hit:   {do: hit}
    Stand: {do: stand}
    Split: {if: maySplit, do: split}
DealerTurn:                # the hole card is shown; the dealer draws one card per 600 ms
  always: {if: dealerStands, do: settle, to: RoundOver}
  after:  {ms: 600, do: dealerDraw, to: DealerTurn}
```

## State or data

The test-bench outline already decided this, and the spec keeps it:

- **Split hands are a list in data, with an active index.** They are not separate states. Splitting does not change which events are accepted.
- **`Shuffling` is a state.** While it is active only the port's answer is accepted, and `Deal` is not (rule 1).
- **`DealerTurn` is a state.** It owns the dealer's timer, and no button is enabled during it (rules 1 and 3).

Applying the rule *derived values are never stored* more strictly than the reference does removed three fields of its `HandState`:

- **`is_stood`.** Hands are played in order, so hand i is done exactly when `i < active`. "All hands done" is `active == size(hands)`.
- **`is_from_split`.** It is true exactly when there are two hands, because only one split is allowed.
- **`is_split_aces`.** Split aces get `active := 2` at once, so they never become active.

Only `result` is stored. It is the settlement made once on the way into `RoundOver`, like a payout.

## Rules chosen

All rules follow `game.cpp`. Where the reference has no answer, or the model needs a decision, the table says so.

| Rule | As in the reference |
|---|---|
| Deck | One fresh 52-card deck per round. The deal order is player, dealer, player, dealer (the hole card). |
| Naturals | A natural on either side ends the player's turn at once. **The dealer still draws to 17 against a player's natural.** The reference does this because `play_dealer()` only skips drawing when every hand is bust. |
| Dealer | Draws below 17, **hits soft 17**, and does not draw when every player hand is bust. |
| Hit | Allowed at any total, including 21. A bust hand stands automatically. |
| Split | Only two cards of the same **rank**, so K and Q cannot be split. Only once (no resplit). Split aces get one card each and stand. A 21 after a split is not a blackjack. |
| Settlement | In this order: bust → lose; unsplit natural → push against a dealer natural, else blackjack; dealer natural → lose; dealer bust → win; otherwise compare totals. |

Choices the reference did not make:

- **Card order.** The reference draws from the back of its vector. In the model, `deck[0]` is the top card.
- **The active index after the last hand.** The model sets it to `size(hands)`. The reference keeps it at the last hand. Results are the same.
- **Clearing the table.** The model clears the table when a new round is dealt. An invariant asked for this; see *What the invariants caught*.
- **Pacing.** The dealer draws every 600 ms. The reference's web front end instead waits 500 ms once and then plays the whole dealer turn.

## CEL or native

13 of the 21 functions have CEL bodies. Every target uses those bodies: Python evaluates them, and the generators translate them to C++ and Rust. The other 8 need the total of a hand. That is a sum over a list in which an ace counts 11 if that does not bust, and core CEL has no sum. Once a function needs a total, CEL cannot call it, so every function that uses one is native. The same applies to an update of one element of a list (`hit`).

| Function | Body | What it does |
|---|---|---|
| `deal`, `split`, `dealerDraw`, `stand`, `clearTable` | CEL | Build the hands from `deck[next]` with message construction and list literals. `split` sets `active := rank == ace ? 2 : 0`. |
| `naturalDealt`, `maySplit`, `allDone` | CEL | A natural without totals: an ace (rank 1) and a ten-valued card (rank ≥ 10). |
| `atMostTwoHands`, `cardsConserved`, `dealerHasTwo`, `unsettled`, `settled` | CEL | Bodies of the invariants. |
| `setDeck` | native | Turns card numbers into cards: needs a `map` over a list. |
| `hit` | native | Appends to one hand inside the list. |
| `activeBust`, `dealerStands`, `settle` | native | Hand totals with the ace rule. |
| `table`, `holeCardHidden` | native | The view's projection (next section). |

Every target translated all 13 CEL bodies; none fell back to native. The native bodies are about 60 lines in each of Python, C++ and Rust. CEL reads an enum field as its number, so the bodies compare ranks with numbers (1 is the ace). A comment in the spec says this.

## The view: one new view-model path, no new catalog element

**`/derived/<name>`.** The view has to show totals, and the hole card has to be face down while the player plays. Neither may be stored. The spec therefore declares `derived: {table: table}`. `table` is a payload function of the data and the active states, and returns a `Table` message: per card its face, suit, text colour, fill (white, or the accent when face down) and whether it is face down; per hand its total, soft flag, label and frame colour; and the dealer's visible total. Every host computes it for the view-model after each step. It is never stored, and it does not appear in traces. This is the model's version of a selector. It is backwards compatible:

- Specs without `derived` get exactly the same view-model as before.
- In C++ it is a new member of `Spec`.
- In Rust it is a new field on the root `State`, so the `Spec` literal in older generated code still compiles.

**The card is built from generic primitives.** The catalog gains only one generic container, **`Box`**: a rectangle with optional `fill`, `border`, `radius`, `width` and `height`, all bindable, holding children like a Column. **`Text`** gains an optional bindable `color`. The playing card is then an ordinary component of the Blackjack view file, defined once:

```json
{"id": "card", "component": "Box", "fill": {"@path": "fill"}, "border": "#3a2a42", "radius": 6,
 "width": 46, "height": 64, "children": ["cardText"]},
{"id": "cardText", "component": "Text", "variant": "h3", "formatString": "${face}${suit}", "color": {"@path": "colour"}}
```

Both the dealer's row and each hand reuse it through a list template, `{"path": "/derived/table/dealer", "componentId": "card"}`, so no new concept was needed. The active hand is highlighted by a `Box` whose `border` is bound to the hand's `frame`. The QML generator, the egui generator and the page's preview renderer all draw `Box` and the Text colour. The generated Mastermind and HMI views are byte for byte unchanged. On egui the card suits need the emoji fonts, so `rcm_engine` now switches on egui's `monochrome_emoji_fonts` (for every app).

**What reaches the view.** The view reads cards only from `/derived/table`. The view-model still contains `/data`, including the deck, so a view that does not follow this convention could show the hole card. Hiding information from the view is therefore a property of the view, not of the core. The invariant `holeCardHidden` checks that the projection turns `dealer[1]` face down in every step of `PlayerTurn`. The colours in the projection (card fill, hand frame) are presentation values in a view-only function. A later palette of named tokens could replace them.

## What the invariants caught

Seven invariants are checked after every step on every target:

- at most two hands;
- every dealt card came from the deck exactly once (`next` equals the number of cards on the table);
- the dealer holds two cards while the player plays;
- nobody holds a natural while the player plays;
- the hole card is face down;
- no results before `RoundOver`;
- every hand is settled in `RoundOver`.

The first draft dealt a new round straight from `RoundOver`, and `resultsAtTheEnd` failed in `Shuffling`: the old round's results were still in the record while the new deck was being shuffled. The fix is `clearTable` on the `Deal` transition out of `RoundOver`. The script `player-busts` plays two rounds, so this stays fixed.

## Conformance

The nine scripts are: player wins, dealer wins, push, player busts (then a second round), player blackjack, dealer blackjack, dealer busts (after hitting soft 17), split, and split aces. Each script supplies the shuffled deck as the port's answer.

| Target | Blackjack traces | Native code | Other apps after the change |
|---|---|---|---|
| Python + QML | 9 of 9, through the QML buttons | `blackjack.py` | Mastermind 2 of 2, HMI 5 of 5 |
| C++ + QML | 9 of 9, through the QML buttons | `native/blackjack.cpp` | Mastermind 2 of 2, HMI 5 of 5 |
| Rust + egui | 9 of 9, through the button table | `native/blackjack.rs` | Mastermind 2 of 2, HMI 5 of 5 |

The scripts also press buttons that are disabled: Split when the cards are not a pair, Split a second time after a split, and Hit after the round is over. In each case the replay checks that the event fires nothing. In live mode every host's `Random` adapter answers `shuffle{n}` with a fresh permutation.

![C++ app, split](docs/screens/blackjack-cpp-split.png) ![C++ app, the dealer reveals soft 17](docs/screens/blackjack-cpp-dealer.png) ![Rust app, split](docs/screens/blackjack-egui-split.png) ![Rust app, round over](docs/screens/blackjack-egui-over.png)

## Cross-check with your implementation

The rules were also checked against your own C++ code, not only against our reading of it. Your `Game` has no way to inject a deck: `deal()` builds `Deck(rng_)` and shuffles. So a small harness (outside the repository) links your `game.cpp`, `hand.cpp` and `types.cpp` unchanged, together with a stand-in `deck.cpp` that implements the same `Deck` class from a scripted card order. Like your web front end, it calls `play_dealer()` whenever the game is in `DealerTurn`. The cross-check then compared the dealer's cards and every hand's cards and result at each `RoundOver`, in two ways:

- **The nine scripts:** all identical.
- **5000 random rounds:** a random full deck and a simple player that splits pairs half the time and otherwise hits below 17. The same commands went to the spec (reference interpreter) and to your `Game`. **0 differences.** The rounds included 243 player blackjacks, 421 pushes and 130 split rounds.

The harness does not cover what a human player might choose beyond that simple strategy, such as hitting a hard 20. The rules involved (hit at any total, bust, compare) are the same code paths.
