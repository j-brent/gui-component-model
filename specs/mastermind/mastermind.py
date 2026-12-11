"""Native Python bodies for the Mastermind functions that have no CEL body.
Pure: (data, ctx) -> new data. Data uses the protobuf JSON form (colours as names)."""


def unplace(d, c):
    return {**d, "draft": d["draft"][:-1]}


def score(secret, pegs):
    black = sum(s == p for s, p in zip(secret, pegs))
    common = sum(min(secret.count(x), pegs.count(x)) for x in set(pegs))
    return black, common - black


def submit(d, c):
    b, w = score(d["secret"], d["draft"])
    return {**d, "guesses": d["guesses"] + [{"pegs": d["draft"], "black": b, "white": w}], "draft": []}
