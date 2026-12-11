// Native C++ bodies for the Blackjack functions without a CEL body (they need hand totals).
// Written by hand against generated/blackjack_native.hpp; checked by the golden traces.
#include <utility>

#include "blackjack_native.hpp"

namespace blackjack::native {
namespace {

using Cards = google::protobuf::RepeatedPtrField<::bj::Card>;

// (total, soft) as in the reference's Hand::value/is_soft: aces count 1, then each ace is
// promoted to 11 while that does not bust.
std::pair<int, bool> value(const Cards& cards) {
    int total = 0, aces = 0;
    for (const auto& c : cards) {
        if (c.rank() == ::bj::hidden) continue;
        total += c.rank() >= 10 ? 10 : int(c.rank());
        if (c.rank() == ::bj::ace) ++aces;
    }
    bool soft = false;
    while (aces > 0 && total + 10 <= 21) { total += 10; --aces; soft = true; }
    return {total, soft};
}

bool natural(const Cards& cards) { return cards.size() == 2 && value(cards).first == 21; }

const char* label(::bj::Outcome r) {
    switch (r) {
        case ::bj::blackjack: return "Blackjack!";
        case ::bj::win: return "Win";
        case ::bj::lose: return "Lose";
        case ::bj::push: return "Push";
        default: return "";
    }
}

}  // namespace

void setDeck(::bj::Data& out, const ::bj::Data&, const ::bj::Shuffled& ev) {
    out.clear_deck();
    for (int i : ev.order()) {
        auto* c = out.add_deck();
        c->set_rank(::bj::Rank(i % 13 + 1));
        c->set_suit(::bj::Suit(i / 13));
    }
    out.set_next(0);
}

bool activeBust(const ::bj::Data& d) { return value(d.hands(d.active()).cards()).first > 21; }

void hit(::bj::Data& out, const ::bj::Data& d) {
    *out.mutable_hands(d.active())->add_cards() = d.deck(d.next());
    out.set_next(d.next() + 1);
}

bool dealerStands(const ::bj::Data& d) {
    bool allBust = true;
    for (const auto& h : d.hands()) allBust &= value(h.cards()).first > 21;
    if (allBust) return true;
    auto [total, soft] = value(d.dealer());
    return total > 17 || (total == 17 && !soft);
}

void settle(::bj::Data& out, const ::bj::Data& d) {
    bool dealerNatural = natural(d.dealer());
    int dealerTotal = value(d.dealer()).first;
    bool split = d.hands_size() > 1;
    for (auto& h : *out.mutable_hands()) {
        int total = value(h.cards()).first;
        ::bj::Outcome r;
        if (total > 21) r = ::bj::lose;
        else if (!split && natural(h.cards())) r = dealerNatural ? ::bj::push : ::bj::blackjack;
        else if (dealerNatural) r = ::bj::lose;
        else if (dealerTotal > 21) r = ::bj::win;
        else r = total > dealerTotal ? ::bj::win : total < dealerTotal ? ::bj::lose : ::bj::push;
        h.set_result(r);
    }
}

static void cardView(::bj::CardView& v, const ::bj::Card& c, bool up) {
    static const char* faces[] = {"", "A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"};
    static const char* symbols[] = {"\u2663", "\u2666", "\u2665", "\u2660"};
    bool red = c.suit() == ::bj::hearts || c.suit() == ::bj::diamonds;
    v.set_face(up ? faces[c.rank()] : "");
    v.set_suit(up ? symbols[c.suit()] : "");
    v.set_colour(up && red ? "red" : "black");
    v.set_fill(up ? "#ffffff" : "#6d3f8f");
    v.set_down(!up);
}

void table(::bj::Table& out, const ::bj::Data& d, const rcm::Ctx& state) {
    bool playing = state.state("PlayerTurn");
    bool holeDown = playing && d.dealer_size() == 2;
    Cards shown;
    for (int i = 0; i < d.dealer_size(); ++i) {
        bool up = !(holeDown && i == 1);
        cardView(*out.add_dealer(), d.dealer(i), up);
        if (up) *shown.Add() = d.dealer(i);
    }
    out.set_dealer_total(value(shown).first);
    for (int i = 0; i < d.hands_size(); ++i) {
        const auto& h = d.hands(i);
        auto [total, soft] = value(h.cards());
        bool active = playing && i == d.active();
        auto* v = out.add_hands();
        for (const auto& c : h.cards()) cardView(*v->add_cards(), c, true);
        v->set_total(total);
        v->set_soft(soft);
        v->set_active(active);
        v->set_frame(active ? "#6d3f8f" : "#d9cfe0");
        v->set_label(total > 21 ? "Bust" : label(h.result()));
    }
}

bool holeCardHidden(const ::bj::Data& d, const rcm::Ctx& state) {
    ::bj::Table t;
    table(t, d, state);
    return t.dealer_size() == 2 && t.dealer(1).down();
}

}  // namespace blackjack::native
