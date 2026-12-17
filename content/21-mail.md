# The mail client: a cache of remote truth

![The inbox](docs/screens/mail-qml-inbox.png) ![Writing a message](docs/screens/mail-qml-compose.png) ![Offline, two messages in the outbox](docs/screens/mail-qml-offline.png)

*Python + QML replays of the golden scripts: the inbox after the first sync (blue dots are unread); a message being written; offline, with two messages waiting in the outbox.*

The mail client is the first program on the bench whose truth lives somewhere else. The server holds the mailbox; the app holds a **cache** of it. Everything that talks to the server waits for an answer, and the answer can be late, out of date, or never come. The sketch in the coverage table called this the pattern *cache of remote truth*. This chapter writes it out: `specs/mail/mail.yaml`, a nested `compose.yaml`, and `sim.yaml`, which plays the server and the line to it.

## The statechart

```
Mail (parallel)
  Link
    Offline                  ← start here; Net.up
    Online (parallel)        ← entering it syncs and starts the outbox; leaving it drops what is in flight
      Sync:   Syncing | Fresh
      Send:   Idle | Sending | Failed
  Screen
    Browsing:  Folder | Reading | Outbox
    Compose    [component Compose: Editing | Confirming]
```

| Part | What it does |
|---|---|
| `Link` | The connection. `Online` holds everything that talks to the server, so `Net.down` ends every request in flight in one transition, and `Net.up` starts a sync and the outbox again by entering `Online`. |
| `Sync` | `Syncing` is the in-flight state: it sends `Server.fetch{req}` on entry and waits. `Fresh` syncs again after a minute, on a push (`Server.newMail`) and after a message was sent. |
| `Send` | The outbox, one message at a time. `Idle` moves on to `Sending` as soon as the outbox is not empty; `Failed` tries again after 10 s, or at once with Retry. |
| `Screen` | Folders, the message list, the message being read, the outbox, and the compose window. |

The data is the cache (`messages`), the folder shown, the id of the open message, the outbox, and three counters: `next` (the next outgoing id), `req` (the latest sync request) and `stale` (replies dropped as out of date). The view sees one derived value, `/derived/box`: the messages of the folder shown, the message being read, the unread count of the inbox and the length of the outbox.

## What the program needed from the model

| Needed by the mail client | How it is written | New? |
|---|---|---|
| An in-flight request | A state that sends on entry and leaves on the reply: `Syncing`, `Sending`. | no |
| **Latest wins** | `Syncing` sends `req := req + 1` with each request. The guard `isLatest` (`ev.req == d.req`) takes the reply; any other reply is counted in `stale` and dropped. Asking again is re-entering `Syncing`. | no |
| A merge of the server's answer into the cache | One CEL function, `merge`: the server's messages, but one already read here stays read. | no |
| Failure and retry | `Failed` with a 10 s timer and a Retry event; the message stays at the head of the outbox until the server accepts it. | no |
| An outbox when offline | Nothing extra. A written message always goes to the outbox; only `Online/Send` sends it. Offline, it waits. | no |
| Connection lost and restored | `Net.down` leaves `Online`; every in-flight state is left with it, by the statechart, not by code. | no |
| An optimistic move (archive, delete) | The move is made in the cache at once and sent as `Server.move`. If a sync is under way, the internal event `moved` makes `Syncing` ask again: its reply may predate the move. | no |
| Reply: `"Re: " + subject` | String concatenation in CEL. | **yes**: the C++ and Rust translators lacked `+` on strings |
| A string read from a list built on the fly (`messages.filter(…)[0].subject`) | — | **fix**: the C++ translator kept a reference to it after the list was gone (a crash in two scripts) |
| Opening a message (a button in a list row) in a live session | — | **fix**: the Rust host's live mode could only press buttons outside lists; replays and the other hosts already could |

Everything else is notation that already existed: Nest with props and outputs for the compose window, parallel regions, timers, guards on `{in: State}`, internal events, `derived`, and a simulator looped to the ports.

## List or Replicate for the message rows?

**A List over data.** A message row has no behaviour of its own. It has no states (nothing is "expanding" or "loading" per row), no timers and no events that only it accepts. Opening a message is the parent's event with the row's id; "read" is a field of the message. By the rule for state vs data, a row's look is data. Replicate would give every row a component with an empty statechart, and every sync would start and stop instances for nothing.

Replicate would become right if rows gained modes of their own, for example a per-message download of a large attachment with progress and cancel, or several compose windows open at once (the sketch's `Compose[k]`). Neither is in this version.

## Latest wins, step by step

From `specs/mail/scripts/latest-wins.yaml`:

| Step | Event | `req` | Reply used? | `stale` |
|---|---|---|---|---|
| Refresh | `Syncing` re-entered, `fetch{req: 2}` | 2 | | 0 |
| Refresh again | `fetch{req: 3}` | 3 | | 0 |
| `fetched{req: 2}` | not the latest: dropped, still `Syncing` | 3 | no | 1 |
| `Server.newMail` | pushed while syncing: `fetch{req: 4}` | 4 | | 1 |
| `fetched{req: 3}` | dropped | 4 | no | 2 |
| `fetched{req: 4}` | merged, `Fresh` | 4 | **yes** | 2 |
| Archive during a sync | the cache moves the message, `Server.move`, `moved` → `fetch{req: 6}` | 6 | | |
| `fetched{req: 5}` | still has the message in the inbox: dropped, so it cannot undo the move | 6 | no | 4 |

## The simulator

`sim.yaml` (`MailSim`) has five regions: the `Network` (up or down; it sends `Net.up` and `Net.down`), `Fetches` (answers sync requests in order, 0.8 s each, with the whole mailbox), `Sends` (takes one message, answers after 0.7 s), `Policy` (accepts or refuses messages) and `Mailbox` (applies moves and delivers new mail from the panel).

It makes the hard cases playable:

- **A reply lost with the line.** If the line is cut while the server holds a message, the message is delivered but the reply is lost. The app still has it in the outbox and sends it again when the line is back. The server knows the app's id and delivers it once (`known` in `sim.yaml`). The live script checks this: four messages sent, `delivered: [1, 2, 3, 4]`, no duplicate.
- **Requests lost with the line.** Pending sync requests are dropped when the line goes down; the app's `Syncing` was left at the same moment.
- **A refusing server.** "Refuse sends" makes every send fail with `550 mailbox unavailable`.

![Live, with the simulated server](docs/screens/mail-qml-live.png)

*Live with the simulated server at the right: the server refuses messages, the app shows the reason and offers Retry.*

## Conformance

| | Python + QML | C++ + QML | Rust + egui |
|---|---|---|---|
| 6 golden scripts, 119 steps | 6/6 | 6/6 | 6/6 |
| Live script against the simulated server (43 app steps, 36 simulator steps) | same as reference | same as reference | same as reference |

The six scripts are `browse` (folders, reading, archive and delete, a message removed by the server while it is read), `latest-wins`, `send` (compose, send, reply), `send-fails` (failure, timed retry, Retry, cancel), `offline` (the line drops with a send and a sync in flight; the outbox is sent in order when it is back) and `discard` (the compose window's own states). Together they fire every transition of `Mail` and `Compose` except one: `Fresh` on a push. The live script fires that one. Two invariants are checked after every step: `Sending` only with a non-empty outbox, and `Reading` only while the open message is in the cache. All 47 functions of the three components are CEL; no target needs a native body.

## Decisions I made

1. **The whole mailbox per sync.** `Server.fetch{req}` returns every message. A real client asks for changes since a cursor; that would change the merge function and the server, not the statechart. The mailbox here is small.
2. **"Read" lives in the app.** Opening a message marks it read in the cache; the merge keeps it read when the server still says unread. There is no `Server.markRead`; it would be one more command, handled like `Server.move`.
3. **Archive and delete need the connection.** They are guarded by `{in: Online}`, so offline the buttons are disabled. Only sending has an outbox. Queuing moves offline would need a second pending list, or a list of pending operations of several kinds, plus conflict rules for a message that the server changed meanwhile.
4. **Delete moves to the Trash.** There is no "delete forever". In the Trash, Delete is disabled; in the Archive, Archive is.
5. **A local move restarts only a sync under way.** When `Fresh`, the server already has the move when the next sync comes, so a move does not trigger a sync. When `Syncing`, the reply on its way may predate the move, so the app asks again (the internal event `moved`).
6. **No text field.** The view components have none, so the compose window offers two recipients, two subjects and four texts to choose from. A real text field would be an *opaque leaf* (chapter *Coverage*): a toolkit widget that sends `To`, `Subject` and `Body` events with the text. The model's events are already shaped for it.
7. **The outbox is the parent's, not the compose window's.** A message keeps being sent after its window is closed, and a send outlives a lost line. So `Compose` only writes; it sends its draft up as the output `send`, and the parent puts it in the outbox. This is also why the sketch's `Compose/Queued` state is gone: "queued" is the outbox, data.
8. **One compose window, nested, not replicated.** The sketch had one per draft. One is enough to show Nest with props (an empty draft, or a reply) and outputs (`send`, `discarded`); several would be the same as the kitchen timers.
9. **Retry every 10 s, for ever.** No exponential back-off and no limit; the user can cancel a failed message from the outbox. The message in flight cannot be cancelled: the server may already have it.
10. **Sign-in is left out.** The sketch had `SignedOut`, `SigningIn` and `SignedIn`. That is the HMI's login again and adds nothing new here; the app starts signed in.
11. **The app starts `Offline`** and waits for `Net.up`. It never assumes a connection it has not been told about. The simulator's line is up from the start, so the live app syncs at once.
12. **The server answers syncs in order.** Its sync answers are queued, 0.8 s each, so pressing Refresh twice in the live app always shows one dropped reply (`Old sync replies dropped: 1`).

## Try it

- In the browser: C++ + QML at `mail-cpp/mail_app.html`, Rust + egui at `mail-egui/`. The simulated server is the panel on the right.
- Press Refresh twice quickly: the first answer arrives and is dropped.
- Press "Refuse sends", write a message and send it: it fails and is retried every 10 s. Press "Accept sends" and Retry.
- Send a message and press "Cut the line" at once. Write another one offline. Press "Restore it": both are sent, in order; the first one reaches the server only once.
