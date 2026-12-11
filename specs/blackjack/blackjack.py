"""Native Python bodies for the Blackjack functions that have no CEL body.
Pure: (data, ctx) -> new data / bool / payload. Data uses the protobuf JSON form (ranks as names)."""

RANKS = ["hidden", "ace", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "jack", "queen", "king"]
SUITS = ["clubs", "diamonds", "hearts", "spades"]
LABELS = {"blackjack": "Blackjack!", "win": "Win", "lose": "Lose", "push": "Push", "none": ""}


def value(cards):
    """(total, soft) as in the reference's Hand::value/is_soft: aces count 1, then each ace is
    promoted to 11 while that does not bust."""
    total = sum(min(RANKS.index(c["rank"]), 10) for c in cards)
    aces = sum(c["rank"] == "ace" for c in cards)
    soft = False
    while aces and total + 10 <= 21:
        total, aces, soft = total + 10, aces - 1, True
    return total, soft


def natural(cards):
    return len(cards) == 2 and value(cards)[0] == 21


def setDeck(d, c):
    deck = [{"rank": RANKS[i % 13 + 1], "suit": SUITS[i // 13]} for i in c.ev["order"]]
    return {**d, "deck": deck, "next": 0}


def activeBust(d, c):
    return value(d["hands"][d["active"]]["cards"])[0] > 21


def hit(d, c):
    hands = [dict(h) for h in d["hands"]]
    a = d["active"]
    hands[a]["cards"] = hands[a]["cards"] + [d["deck"][d["next"]]]
    return {**d, "hands": hands, "next": d["next"] + 1}


def dealerStands(d, c):
    if all(value(h["cards"])[0] > 21 for h in d["hands"]):
        return True
    total, soft = value(d["dealer"])
    return total > 17 or (total == 17 and not soft)


def settle(d, c):
    dealer_natural = natural(d["dealer"])
    dealer_total = value(d["dealer"])[0]
    split = len(d["hands"]) > 1
    hands = []
    for h in d["hands"]:
        total = value(h["cards"])[0]
        if total > 21:
            r = "lose"
        elif not split and natural(h["cards"]):
            r = "push" if dealer_natural else "blackjack"
        elif dealer_natural:
            r = "lose"
        elif dealer_total > 21:
            r = "win"
        else:
            r = "win" if total > dealer_total else "lose" if total < dealer_total else "push"
        hands.append({**h, "result": r})
    return {**d, "hands": hands}


FACES = ["", "A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
SYMBOLS = {"clubs": "\u2663", "diamonds": "\u2666", "hearts": "\u2665", "spades": "\u2660"}


def card_view(card, up=True):
    if not up:
        return {"face": "", "suit": "", "colour": "black", "fill": "#6d3f8f", "down": True}
    return {"face": FACES[RANKS.index(card["rank"])], "suit": SYMBOLS[card["suit"]],
            "colour": "red" if card["suit"] in ("hearts", "diamonds") else "black", "fill": "#ffffff", "down": False}


def table(d, c):
    playing = c.in_("PlayerTurn")
    hole_down = playing and len(d["dealer"]) == 2
    dealer = [card_view(x, not (hole_down and i == 1)) for i, x in enumerate(d["dealer"])]
    shown = d["dealer"][:1] if hole_down else d["dealer"]
    hands = []
    for i, h in enumerate(d["hands"]):
        total, soft = value(h["cards"])
        active = playing and i == d["active"]
        hands.append({"cards": [card_view(x) for x in h["cards"]], "total": total, "soft": soft,
                      "active": active, "frame": "#6d3f8f" if active else "#d9cfe0",
                      "label": "Bust" if total > 21 else LABELS[h["result"]]})
    return {"dealer": dealer, "dealer_total": value(shown)[0], "hands": hands}


def holeCardHidden(d, c):
    t = table(d, c)
    return len(t["dealer"]) == 2 and t["dealer"][1]["down"]
