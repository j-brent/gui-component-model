"""Python implementation of the Machine functions."""


def loginReq(d, c): return {"token": c.ev["token"]}
def setUser(d, c): return {**d, "user": c.ev["user"]}
def setProgram(d, c): return {**d, "program": c.ev["program"]}
def loadCmd(d, c): return {"kg": d["program"]["kg"]}
def workoutProps(d, c): return {"program": d["program"], "safe": c.in_("Normal")}
def storeResults(d, c): return {**d, "results": c.ev["log"]}
def uploadReq(d, c): return {"results": d["results"]}
def queueResults(d, c): return {**d, "outbox": d["outbox"] + [d["results"]]}
def outboxReq(d, c): return {"outbox": d["outbox"]}
def clearSession(d, c): return {**d, "user": None, "program": None, "results": []}
def hasOutbox(d, c): return bool(d["outbox"])
def outboxUpload(d, c): return {"results": [s for r in d["outbox"] for s in r]}
def clearOutbox(d, c): return {**d, "outbox": []}
