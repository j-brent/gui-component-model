"""Checks of the step rule that the golden traces do not cover. Run: python3 tests/test_rules.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rcm.runtime import Runtime, RunError, SpecError, ComponentDef  # noqa: E402

F = Path(__file__).parent / "fixtures"
ok = True


def check(name, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + name)
    ok &= bool(cond)


# 1. A state's timer fires while the state is active ...
rt = Runtime(F / "rules.yaml")
rt.advance(1000)
check("timer owned by A1 fires after 1000 ms", rt.is_in(rt.root, "A2") and rt.data()["m"] == 1)

# 2. ... and is cancelled when the state is left early, even if re-entered before the old due time.
rt = Runtime(F / "rules.yaml")
rt.advance(600)
rt.send("Leave")
rt.send("Go")              # re-enter A1 at t=600: new timer due at 1600
rt.advance(500)            # t=1100: the old timer (due 1000) must not fire
check("stale timer is ignored after exit and re-entry", rt.is_in(rt.root, "A1") and rt.data()["m"] == 0)
rt.advance(500)
check("the new timer fires at its own time", rt.is_in(rt.root, "A2") and rt.data()["m"] == 1)

# 3. Two regions writing the same field in one step is an error.
rt = Runtime(F / "rules.yaml")
try:
    rt.send("Clash")
    check("write conflict between parallel regions is reported", False)
except RunError as e:
    check("write conflict between parallel regions is reported", "wrote ['n']" in str(e))

# 4. The validator rejects undeclared events and unknown targets.
try:
    ComponentDef(F / "bad.yaml")
    check("validator rejects bad spec", False)
except SpecError as e:
    msg = str(e)
    check("validator reports undeclared event", "'Typo' is not declared" in msg)
    check("validator reports unknown target", "'Nowhere' does not exist" in msg)

sys.exit(0 if ok else 1)
