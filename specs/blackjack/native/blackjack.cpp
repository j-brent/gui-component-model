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

void table(::bj::Table& out, const ::bj::Data& d, const rcm::Ctx& state) {
    bool playing = state.state("PlayerTurn");
    bool holeDown = playing && d.dealer_size() == 2;
    Cards shown;
    for (int i = 0; i < d.dealer_size(); ++i) {
        auto* c = out.add_dealer();
        if (holeDown && i == 1) {
            c->set_rank(::bj::hidden);
            c->set_suit(::bj::clubs);
        } else {
            *c = d.dealer(i);
            *shown.Add() = d.dealer(i);
        }
    }
    out.set_dealer_total(value(shown).first);
    for (int i = 0; i < d.hands_size(); ++i) {
        const auto& h = d.hands(i);
        auto [total, soft] = value(h.cards());
        auto* v = out.add_hands();
        *v->mutable_cards() = h.cards();
        v->set_total(total);
        v->set_soft(soft);
        v->set_active(playing && i == d.active());
        v->set_result(h.result());
        v->set_bust(total > 21);
    }
}

bool holeCardHidden(const ::bj::Data& d, const rcm::Ctx& state) {
    ::bj::Table t;
    table(t, d, state);
    return t.dealer_size() == 2 && t.dealer(1).rank() == ::bj::hidden;
}

}  // namespace blackjack::native
