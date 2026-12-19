def note(d, c):
    t = c.now()
    return {**d, "log": d["log"] + [t, t.date().isoformat()]}
