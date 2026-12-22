"""A small note app written the usual way: flags, callbacks and timers, no model. It stands in for the
existing app of content/25-extracting.md and records itself in the format of rcm/recording.schema.json.

  python3 tests/fixtures/recording/app.py OUT_DIR      play every scenario and write its recording
  python3 tests/fixtures/recording/app.py --drive      take inputs from `rcm explore` (content/28-exploring.md)
"""
import json
import sys
from pathlib import Path

DEFAULTS = {"server": "https://notes.example", "theme": "light", "max_retries": 2, "read_only": False}


class Recorder:
    """Called from the app's single dispatch point. Time comes from the app's (virtual) clock."""

    def __init__(self, app, scenario):
        self.app, self.commands, self.last = app, [], {}
        self.lines = [{"recording": 1, "app": "notes", "scenario": scenario, "config": app.config}]

    def command(self, name, **payload):
        self.commands.append({"command": name, "payload": payload})

    def entry(self, source, event, payload):
        seen = self.app.visible()
        changed = {k: v for k, v in seen.items() if k not in self.last or self.last[k] != v}
        e = {"t": self.app.now, "source": source, "event": event}
        e.update({k: v for k, v in (("payload", payload), ("commands", self.commands), ("seen", changed)) if v})
        self.lines.append(e)
        self.commands, self.last = [], seen


class NotesApp:
    AUTOSAVE_MS, RETRY_MS = 3000, 1000

    def __init__(self, scenario, **config):
        self.config = {**DEFAULTS, **config}
        self.now, self.timers = 0, {}
        self.text = self.saved_text = self.sent = ""
        self.is_saving = self.waiting_to_retry = False
        self.failures, self.error, self.word_count = 0, "", None
        self.rec = Recorder(self, scenario)
        self.rec.entry("start", "launch", {})

    # what the widgets show
    def visible(self):
        if self.is_saving:
            status = "Retrying…" if self.waiting_to_retry else "Saving…"
        else:
            status = self.error or ("Edited" if self.text != self.saved_text else "Saved")
        return {"text": self.text, "status": status, "words": self.word_count,
                "save.enabled": not self.is_saving and not self.config["read_only"] and self.text != self.saved_text}

    # the event loop: every input goes through here
    def dispatch(self, source, event, handler, **payload):
        handler(**payload)
        self.rec.entry(source, event, payload)

    def wait(self, ms):
        end = self.now + ms
        while self.timers and min(self.timers.values())[0] <= end:
            name = min(self.timers, key=lambda n: self.timers[n][0])
            self.now, handler = self.timers.pop(name)
            self.dispatch("timer", name, handler)
        self.now = end

    def start_timer(self, name, ms, handler):
        self.timers[name] = (self.now + ms, handler)

    # handlers
    def on_text_changed(self, text):
        if self.config["read_only"]:
            return
        self.text = text
        if not self.is_saving:
            self.error = ""
            self.start_timer("autosave", self.AUTOSAVE_MS, self.save)

    def save(self):
        if self.is_saving or self.config["read_only"] or self.text == self.saved_text:
            return
        self.timers.pop("autosave", None)
        self.is_saving, self.failures, self.error = True, 0, ""
        self.put()

    def put(self):
        self.waiting_to_retry = False
        self.sent = self.text
        self.rec.command("http.put", url=self.config["server"] + "/note", body=self.sent)

    def on_reply(self, status):
        if not self.is_saving or self.waiting_to_retry:
            return
        if status == 200:
            self.saved_text, self.is_saving = self.sent, False
            if self.text != self.saved_text:
                self.start_timer("autosave", self.AUTOSAVE_MS, self.save)
            return
        self.failures += 1
        if self.failures > self.config["max_retries"]:
            self.is_saving, self.error = False, "Could not save"
        else:
            self.waiting_to_retry = True
            self.start_timer("retry", self.RETRY_MS, self.put)

    def on_count(self):
        self.word_count = len(self.text.split())

    # the user and the server
    def type(self, text):
        self.dispatch("view", "text.changed", self.on_text_changed, text=text)

    def click(self, button):
        self.dispatch("view", button + ".clicked", {"save": self.save, "count": self.on_count}[button])

    def reply(self, status):
        self.dispatch("port", "http.reply", self.on_reply, status=status)


def save_and_autosave(a):
    a.click("save")                      # nothing to save yet
    a.type("Buy")
    a.wait(1200)
    a.type("Buy milk")                   # restarts the autosave
    a.wait(500)
    a.click("save")
    a.wait(300)
    a.type("Buy milk and bread")         # typed while the save is on its way
    a.reply(200)
    a.wait(3000)                         # so the rest is saved by itself
    a.click("save")                      # already saving
    a.wait(200)
    a.reply(200)
    a.reply(200)                         # a second reply to the same request
    a.wait(5000)


def retries(a):
    a.type("Call Ana")
    a.click("save")
    for _ in range(a.config["max_retries"] + 1):
        a.wait(150)
        a.reply(503)
        a.wait(1000)
    a.click("save")
    a.wait(100)
    a.reply(200)


def read_only(a):
    a.type("x")
    a.click("save")
    a.wait(4000)


def count_words(a):
    a.type("one two")
    a.click("count")
    a.click("save")


SCENARIOS = {
    "save": (save_and_autosave, {}),
    "retries": (retries, {}),
    "retries-none": (retries, {"max_retries": 0}),
    "read-only": (read_only, {"read_only": True}),
    "count-words": (count_words, {}),
}


def record(name):
    play, config = SCENARIOS[name]
    app = NotesApp(name, **config)
    play(app)
    return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in app.rec.lines)


def drive():
    """One input per line on stdin; the entries it caused, then {"ready": true}, on stdout."""
    app, sent = None, 0
    for line in sys.stdin:
        x = json.loads(line)
        if "play" in x:
            app = NotesApp("driven", **x["config"])
        elif "wait" in x:
            app.wait(x["wait"])
        elif x["event"] == "text.changed":
            app.type(**x["payload"])
        elif x["event"] == "http.reply":
            app.reply(**x["payload"])
        else:
            app.click(x["event"].removesuffix(".clicked"))
        for entry in app.rec.lines[sent:]:
            print(json.dumps(entry))
        sent = len(app.rec.lines)
        print(json.dumps({"ready": True}), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "--drive":
        drive()
        sys.exit()
    for n in SCENARIOS:
        (Path(sys.argv[1]) / f"{n}.jsonl").write_text(record(n), encoding="utf-8")
