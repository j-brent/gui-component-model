"""Python implementation of the Mastermind functions. Pure: (data, ctx) -> value."""
COLOURS = ["red", "green", "blue", "yellow", "white", "black"]


def setSecret(d, c):
    return {**d, "secret": [COLOURS[v] for v in c.ev["values"]]}


def place(d, c):
    return {**d, "draft": d["draft"] + [c.ev["colour"]]}


def unplace(d, c):
    return {**d, "draft": d["draft"][:-1]}


def score(secret, pegs):
    black = sum(s == p for s, p in zip(secret, pegs))
    common = sum(min(secret.count(x), pegs.count(x)) for x in set(pegs))
    return black, common - black


def submit(d, c):
    b, w = score(d["secret"], d["draft"])
    return {**d, "guesses": d["guesses"] + [{"pegs": d["draft"], "black": b, "white": w}], "draft": []}


def reset(d, c):
    return {"secret": [], "guesses": [], "draft": []}


def draftFull(d, c):
    return len(d["draft"]) == 4


def draftEmpty(d, c):
    return len(d["draft"]) == 0


def won(d, c):
    return bool(d["guesses"]) and d["guesses"][-1]["black"] == 4


def outOfTries(d, c):
    return len(d["guesses"]) == 10
