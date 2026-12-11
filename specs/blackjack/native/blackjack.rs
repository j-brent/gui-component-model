// Native Rust bodies for the Blackjack functions without a CEL body (they need hand totals).
// Written by hand against the signatures in the generated src/native.rs; checked by the golden traces.
use rcm_engine::pbjson::ProtoEnum;

use crate::types::{Card, Data, HandView, Outcome, Rank, Suit, Table};

type State<'a> = &'a dyn Fn(&str) -> Result<bool, String>;

/// (total, soft) as in the reference's Hand::value/is_soft: aces count 1, then each ace is
/// promoted to 11 while that does not bust.
fn value(cards: &[Card]) -> (i32, bool) {
    let mut total: i32 = cards.iter().map(|c| c.rank.number().min(10)).sum();
    let mut aces = cards.iter().filter(|c| c.rank == Rank::Ace).count();
    let mut soft = false;
    while aces > 0 && total + 10 <= 21 {
        total += 10;
        aces -= 1;
        soft = true;
    }
    (total, soft)
}

fn natural(cards: &[Card]) -> bool {
    cards.len() == 2 && value(cards).0 == 21
}

pub fn setDeck(d: &Data, ev: &crate::types::Shuffled) -> Data {
    let mut out = d.clone();
    out.deck = ev
        .order
        .iter()
        .map(|&i| Card {
            rank: Rank::from_number(i % 13 + 1).expect("a rank"),
            suit: Suit::from_number(i / 13).expect("a suit (card numbers are below 52)"),
        })
        .collect();
    out.next = 0;
    out
}

pub fn activeBust(d: &Data) -> bool {
    value(&d.hands[d.active as usize].cards).0 > 21
}

pub fn hit(d: &Data) -> Data {
    let mut out = d.clone();
    out.hands[d.active as usize].cards.push(d.deck[d.next as usize].clone());
    out.next = d.next + 1;
    out
}

pub fn dealerStands(d: &Data) -> bool {
    if d.hands.iter().all(|h| value(&h.cards).0 > 21) {
        return true;
    }
    let (total, soft) = value(&d.dealer);
    total > 17 || (total == 17 && !soft)
}

pub fn settle(d: &Data) -> Data {
    let dealer_natural = natural(&d.dealer);
    let dealer_total = value(&d.dealer).0;
    let split = d.hands.len() > 1;
    let mut out = d.clone();
    for h in &mut out.hands {
        let total = value(&h.cards).0;
        h.result = if total > 21 {
            Outcome::Lose
        } else if !split && natural(&h.cards) {
            if dealer_natural { Outcome::Push } else { Outcome::Blackjack }
        } else if dealer_natural {
            Outcome::Lose
        } else if dealer_total > 21 || total > dealer_total {
            Outcome::Win
        } else if total < dealer_total {
            Outcome::Lose
        } else {
            Outcome::Push
        };
    }
    out
}

/// The table as the player may see it; how it looks is the view's business.
pub fn table(d: &Data, state: State) -> Table {
    let playing = state("PlayerTurn").unwrap_or(false);
    let hole_down = playing && d.dealer.len() == 2;
    let shown: Vec<Card> = if hole_down { d.dealer[..1].to_vec() } else { d.dealer.clone() };
    let hands = d
        .hands
        .iter()
        .enumerate()
        .map(|(i, h)| {
            let (total, soft) = value(&h.cards);
            HandView {
                cards: h.cards.clone(),
                total,
                soft,
                active: playing && i as i32 == d.active,
                result: h.result,
                bust: total > 21,
            }
        })
        .collect();
    Table {
        dealer: d
            .dealer
            .iter()
            .enumerate()
            .map(|(i, c)| if hole_down && i == 1 { Card { rank: Rank::Hidden, suit: Suit::Clubs } } else { c.clone() })
            .collect(),
        dealer_total: value(&shown).0,
        hands,
    }
}

pub fn holeCardHidden(d: &Data, state: State) -> bool {
    let t = table(d, state);
    t.dealer.len() == 2 && t.dealer[1].rank == Rank::Hidden
}
