// Native C++ bodies for the Mastermind functions without a CEL body.
// Written by hand against generated/mastermind_native.hpp; checked by the golden traces.
#include <algorithm>
#include <map>

#include "mastermind_native.hpp"

namespace mastermind::native {

void unplace(Data& out, const Data& d) {
    out.mutable_draft()->Truncate(std::max(0, d.draft_size() - 1));
}

void submit(Data& out, const Data& d) {
    int black = 0;
    std::map<int, int> inSecret, inDraft;
    for (int i = 0; i < d.draft_size(); ++i) {
        if (i < d.secret_size() && d.draft(i) == d.secret(i)) ++black;
        ++inDraft[d.draft(i)];
    }
    for (int c : d.secret()) ++inSecret[c];
    int common = 0;
    for (auto [c, n] : inDraft) common += std::min(n, inSecret[c]);
    Guess* g = out.add_guesses();
    *g->mutable_pegs() = d.draft();
    g->set_black(black);
    g->set_white(common - black);
    out.clear_draft();
}

}  // namespace mastermind::native
