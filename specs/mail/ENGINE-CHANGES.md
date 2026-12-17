# Engine changes for the mail client

Three small changes: two in the CEL translators (Python code that writes C++ and Rust), one in the
Rust host's live mode. No engine (`rcm/runtime.py`, `rcm/hosts/cpp/engine.*`,
`rcm/hosts/rust/src/engine.rs`) and no view renderer changed.

## 1. `+` on strings, in the C++ and Rust translators

- **What:** CEL `a + b` where both are strings. C++: `(std::string(a) + b)`. Rust: `format!("{}{}", a, b)`.
- **Why:** a reply's subject is `"Re: " + subject` (`replyDraft` in `mail.yaml`). The Python
  interpreter (official CEL) already had it; the translators raised `Unsupported`, so the function
  would have needed native bodies.
- **Files:** `rcm/cel_cpp.py` (`Translator.call`, and the module docstring), `rcm/cel_rust.py` (`Translator.call`).

## 2. C++: a string or message read out of a temporary is copied

- **What:** in `Translator.fill`, a field value whose code builds a temporary (it contains a `[&]`
  lambda, e.g. a `filter` or `map`) and whose type is a string or a message is bound by value
  (`const auto v = …`) instead of by reference (`const auto& v = …`).
- **Why:** `d.messages.filter(m, m.id == d.open)[0].sender` became
  `const auto& v4 = rcm::at([&]{ … return acc; }(), 0).sender();`. The vector is gone at the end of
  that statement, so `v4` dangled, and the C++ app crashed (exit -11) in the `send` and `offline`
  scripts. Values that do not come from a temporary keep the reference, so no other app's
  generated code changes.
- **File:** `rcm/cel_cpp.py` (`Translator.fill`).

## 3. Rust host: a live script may press a button of a list template

- **What:** `live_script` in `rcm/hosts/rust/src/host.rs` now does what `replay` already did: when no
  top-level button matches a `view` (or `sim`) step but a button inside a list template sends that
  event, the step's payload is sent, as if that row's button had been pressed.
- **Why:** the mail client's live script opens messages, and every Open button is a row of the
  message list. The QML and C++ hosts already allowed this in live mode; the Rust host reported
  "no button sends Open {"id":2}". The new branch is taken only where the old code reported that
  problem, so every live script that passed before plays the same.
- **File:** `rcm/hosts/rust/src/host.rs` (`live_script`).

## Tests re-run

- `python3 -m rcm all`: every spec, all goldens match.
- `python3 tests/test_rules.py`: all pass.
- Regenerated every other app with `gen-cpp` and `gen-egui` (mastermind, blackjack, kitchen, hmi
  with its sim, watch with its sim): **no generated file changed**, so their builds and traces are
  unaffected.
- `cargo test --release` in `rcm/hosts/rust`: all pass.
- The mail app on all three targets (see chapter 21), including its live script on each
  (`python3 tests/test_live_sim.py --app mail ref qml cpp BUILD rust`).
- Not re-run: the HMI's and the watch's Rust live scripts (their apps were not rebuilt here). The
  Rust host change only adds a branch where those scripts would have failed before.
