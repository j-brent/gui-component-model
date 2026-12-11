"""Python implementation of the Workout functions."""


def trackPeak(d, c): return {**d, "peak": max(d["peak"], c.ev["force"])}
def countRep(d, c): return {**d, "reps": d["reps"] + 1}
def setDone(d, c): return d["reps"] >= c.props["program"]["reps"]
def lastSet(d, c): return setDone(d, c) and d["set"] + 1 >= c.props["program"]["sets"]


def closeSet(d, c):
    entry = {"set": d["set"], "reps": d["reps"], "peak": d["peak"]}
    return {**d, "log": d["log"] + [entry], "set": d["set"] + 1, "reps": 0, "peak": 0}


def finishedPayload(d, c): return {"log": d["log"]}
def safe(d, c): return bool(c.props.get("safe"))
