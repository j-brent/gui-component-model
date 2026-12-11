"""Native Python bodies for the Blackjack functions that have no CEL body.
Pure: (data, ctx) -> new data / bool / payload. Data uses the protobuf JSON form (ranks as names)."""

RANKS = ["hidden", "ace", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "jack", "queen", "king"]
SUITS = ["clubs", "diamonds", "hearts", "spades"]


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


def table(d, c):
    """The table as the player may see it; how it looks is the view's business."""
    playing = c.in_("PlayerTurn")
    hole_down = playing and len(d["dealer"]) == 2
    dealer = [{"rank": "hidden", "suit": "clubs"} if hole_down and i == 1 else x
              for i, x in enumerate(d["dealer"])]
    shown = d["dealer"][:1] if hole_down else d["dealer"]
    hands = []
    for i, h in enumerate(d["hands"]):
        total, soft = value(h["cards"])
        hands.append({"cards": h["cards"], "total": total, "soft": soft,
                      "active": playing and i == d["active"], "result": h["result"], "bust": total > 21})
    return {"dealer": dealer, "dealer_total": value(shown)[0], "hands": hands}


def holeCardHidden(d, c):
    t = table(d, c)
    return len(t["dealer"]) == 2 and t["dealer"][1]["rank"] == "hidden"
