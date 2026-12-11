#include "engine.hpp"

#include <QJsonDocument>
#include <algorithm>
#include <google/protobuf/util/json_util.h>

namespace rcm {

QJsonObject toJson(const Msg& m) {
    std::string out;
    google::protobuf::util::JsonPrintOptions o;
    o.always_print_primitive_fields = true;
    o.preserve_proto_field_names = true;
    google::protobuf::util::MessageToJsonString(m, &out, o);
    return QJsonDocument::fromJson(QByteArray::fromStdString(out)).object();
}

void fromJson(const QJsonObject& obj, Msg& m) {
    m.Clear();
    auto s = google::protobuf::util::JsonStringToMessage(
        QJsonDocument(obj).toJson(QJsonDocument::Compact).toStdString(), &m);
    if (!s.ok()) throw std::runtime_error("payload does not fit " + m.GetTypeName() + ": " + std::string(s.message()));
}

Engine::Engine(Spec spec) : spec_(std::move(spec)) {
    data_.reset(spec_.record->New());
    fromJson(spec_.dataInit, *data_);
    begin("start", {}, "init");
    std::vector<int> nodes;
    defaultSet(0, nodes);
    for (int s : nodes) enter(s, nullptr);
    settle();
    drain();
    end();
}

std::unique_ptr<Msg> Engine::parse(const std::string& name, const QJsonObject& payload) const {
    auto it = spec_.messageTypes.find(name);
    if (it == spec_.messageTypes.end()) return nullptr;
    std::unique_ptr<Msg> m(it->second->New());
    fromJson(payload, *m);
    return m;
}

QJsonObject Engine::data() const { return toJson(*data_); }

bool Engine::isIn(const std::string& name) const {
    for (int s : active_) if (spec_.states[s].name == name) return true;
    return false;
}

bool Engine::cond(const Cond& c, const Event* ev) const {
    switch (c.kind) {
    case Cond::None: return true;
    case Cond::Fn: return c.fn(*data_, ev ? ev->msg.get() : nullptr);
    case Cond::In: return active_.count(c.state) > 0;
    case Cond::All: for (auto& k : c.kids) if (!cond(k, ev)) return false; return true;
    case Cond::Any: for (auto& k : c.kids) if (cond(k, ev)) return true; return false;
    case Cond::Not: return !cond(c.kids[0], ev);
    case Cond::Implies: return !cond(c.kids[0], ev) || cond(c.kids[1], ev);
    }
    return false;
}

void Engine::act(const Action& a, const Event* ev, std::set<std::string>& writes) {
    const Msg* p = ev ? ev->msg.get() : nullptr;
    if (a.kind == Action::Fn) {
        QJsonObject before = toJson(*data_);
        std::unique_ptr<Msg> out(data_->New());
        out->CopyFrom(*data_);
        a.fn(*out, *data_, p);
        data_ = std::move(out);
        QJsonObject after = toJson(*data_);
        for (auto it = after.begin(); it != after.end(); ++it) {
            if (before.value(it.key()) != it.value()) {
                writes.insert(it.key().toStdString());
                QJsonObject c = changed_.value("").toObject();
                c.insert(it.key(), it.value());
                changed_.insert("", c);
            }
        }
    } else if (a.kind == Action::Emit) {
        QJsonObject payload = a.payload ? a.payload(*data_, p) : a.literal;
        if (auto m = parse(a.port + "." + a.cmd, payload)) payload = toJson(*m);
        QJsonArray cmds = step_.value("commands").toArray();
        cmds.append(QJsonObject{{"from", QString::fromStdString(spec_.component)}, {"port", QString::fromStdString(a.port)},
                                {"cmd", QString::fromStdString(a.cmd)}, {"payload", payload}});
        step_.insert("commands", cmds);
    } else {
        auto e = std::make_unique<Event>();
        e->name = a.event;
        e->source = "internal";
        e->msg = parse(a.event, {});
        queue_.push_back(std::move(e));
    }
}

void Engine::enter(int s, const Event* ev) {
    active_.insert(s);
    gen_[s] += 1;
    std::set<std::string> w;
    for (auto& a : spec_.states[s].entry) act(a, ev, w);
    const auto& after = spec_.states[s].after;
    for (int i = 0; i < (int)after.size(); ++i)
        timers_.push_back({now_ + after[i].ms, ++seq_, s, i, gen_[s]});
}

void Engine::exitState(int s, const Event* ev) {
    std::set<std::string> w;
    for (auto& a : spec_.states[s].exit) act(a, ev, w);
    active_.erase(s);
    gen_[s] += 1;                                      // invalidates its timers
}

void Engine::defaultSet(int s, std::vector<int>& out) const {
    out.push_back(s);
    const State& st = spec_.states[s];
    if (st.kind == State::Xor) defaultSet(st.initial, out);
    else if (st.kind == State::And) for (int c : st.children) defaultSet(c, out);
}

bool Engine::isDesc(int s, int anc) const {
    for (int p = spec_.states[s].parent; p >= 0; p = spec_.states[p].parent)
        if (p == anc) return true;
    return false;
}

int Engine::domain(int src, int tgt) const {
    for (int a = spec_.states[src].parent; a >= 0; a = spec_.states[a].parent)
        if (spec_.states[a].kind == State::Xor && isDesc(tgt, a)) return a;
    return -1;
}

std::set<int> Engine::exitSet(int src, const Branch& b) const {
    std::set<int> out;
    if (b.target < 0) return out;
    int dom = domain(src, b.target);
    for (int s : active_)
        if ((dom < 0 && s != 0) || (dom >= 0 && isDesc(s, dom))) out.insert(s);
    return out;
}

std::vector<std::pair<int, const Branch*>> Engine::select(const Event* ev) const {
    std::vector<int> atomics;
    for (int s : active_) if (spec_.states[s].kind == State::Atomic) atomics.push_back(s);
    std::sort(atomics.begin(), atomics.end(), [&](int a, int b) { return spec_.states[a].order < spec_.states[b].order; });
    std::vector<std::pair<int, const Branch*>> chosen;
    std::set<int> exits;
    for (int a : atomics) {
        for (int s = a; s >= 0; s = spec_.states[s].parent) {
            const State& st = spec_.states[s];
            std::vector<const Branch*> bs;
            if (!ev) for (auto& b : st.always) bs.push_back(&b);
            else if (ev->timerState >= 0) { if (s == ev->timerState) bs.push_back(&st.after[ev->timerIndex]); }
            else if (auto it = st.on.find(ev->name); it != st.on.end()) for (auto& b : it->second) bs.push_back(&b);
            const Branch* hit = nullptr;
            for (auto* b : bs) if (cond(b->cond, ev)) { hit = b; break; }
            if (hit) {
                bool dup = std::any_of(chosen.begin(), chosen.end(), [&](auto& c) { return c.second == hit; });
                if (!dup) {
                    auto ex = exitSet(s, *hit);
                    bool clash = std::any_of(ex.begin(), ex.end(), [&](int x) { return exits.count(x); });
                    if (!clash) { chosen.push_back({s, hit}); exits.insert(ex.begin(), ex.end()); }
                }
                break;
            }
        }
    }
    return chosen;
}

void Engine::execute(const std::vector<std::pair<int, const Branch*>>& chosen, const Event* ev) {
    std::set<int> exits;
    for (auto& [s, b] : chosen) { auto e = exitSet(s, *b); exits.insert(e.begin(), e.end()); }
    std::vector<int> ex(exits.begin(), exits.end());
    std::sort(ex.begin(), ex.end(), [&](int a, int b) {
        auto &A = spec_.states[a], &B = spec_.states[b];
        return A.depth != B.depth ? A.depth > B.depth : A.order > B.order; });
    for (int s : ex) exitState(s, ev);
    std::set<std::string> all;
    QJsonArray fired = step_.value("fired").toArray();
    for (auto& [s, b] : chosen) {
        std::set<std::string> w;
        for (auto& a : b->actions) act(a, ev, w);
        for (auto& f : w) if (all.count(f)) throw std::runtime_error(spec_.component + ": two transitions in one step wrote " + f);
        all.insert(w.begin(), w.end());
        fired.append(QString::fromStdString(spec_.states[s].name + " -> " +
                     (b->target >= 0 ? spec_.states[b->target].name : std::string("(internal)"))));
    }
    step_.insert("fired", fired);
    std::vector<int> enterList;
    for (auto& [s, b] : chosen) {
        if (b->target < 0) continue;
        int dom = domain(s, b->target);
        std::vector<int> path{b->target};
        for (int a = spec_.states[b->target].parent; a >= 0 && a != dom; a = spec_.states[a].parent) path.insert(path.begin(), a);
        if (dom < 0) path.erase(std::remove(path.begin(), path.end(), 0), path.end());
        for (size_t i = 0; i + 1 < path.size(); ++i) {
            enterList.push_back(path[i]);
            if (spec_.states[path[i]].kind == State::And)
                for (int c : spec_.states[path[i]].children)
                    if (std::find(path.begin(), path.end(), c) == path.end()) defaultSet(c, enterList);
        }
        defaultSet(b->target, enterList);
    }
    std::sort(enterList.begin(), enterList.end(), [&](int a, int b) {
        auto &A = spec_.states[a], &B = spec_.states[b];
        return A.depth != B.depth ? A.depth < B.depth : A.order < B.order; });
    std::set<int> done;
    for (int s : enterList)
        if (!active_.count(s) && !done.count(s)) { done.insert(s); enter(s, ev); }
}

void Engine::settle() {
    for (int i = 0; i < 100; ++i) {
        auto ch = select(nullptr);
        if (ch.empty()) return;
        execute(ch, nullptr);
    }
    throw std::runtime_error("eventless transitions do not settle");
}

void Engine::macrostep(const Event* ev) {
    auto ch = select(ev);
    if (!ch.empty()) execute(ch, ev);
    settle();
}

void Engine::drain() {
    for (int i = 0; i < 1000 && !queue_.empty(); ++i) {
        auto e = std::move(queue_.front());
        queue_.erase(queue_.begin());
        macrostep(e.get());
    }
}

void Engine::send(const std::string& name, const QJsonObject& payload, const std::string& source) {
    begin(name, payload, source);
    if (spec_.accepted.count(name)) {
        Event e;
        e.name = name;
        e.source = source;
        e.msg = parse(name, payload);
        macrostep(&e);
    } else {
        step_.insert("ignored", true);
    }
    drain();
    end();
}

void Engine::advance(int ms) {
    long long target = now_ + ms;
    for (;;) {
        auto it = std::min_element(timers_.begin(), timers_.end(), [](auto& a, auto& b) {
            return a.due != b.due ? a.due < b.due : a.seq < b.seq; });
        if (it == timers_.end() || it->due > target) break;
        Timer t = *it;
        timers_.erase(it);
        now_ = t.due;
        if (active_.count(t.state) && gen_[t.state] == t.gen) {
            begin("after " + spec_.states[t.state].name, {}, "timer");
            Event e;
            e.name = "after:" + spec_.states[t.state].name;
            e.source = "timer";
            e.timerState = t.state;
            e.timerIndex = t.index;
            macrostep(&e);
            drain();
            end();
        }
    }
    now_ = target;
}

QJsonObject Engine::viewModel() {
    QJsonObject state, enabled;
    for (auto& s : spec_.states) state.insert(QString::fromStdString(s.name), false);
    for (int s : active_) state.insert(QString::fromStdString(spec_.states[s].name), true);
    for (auto& e : spec_.viewEvents) {
        Event ev;
        ev.name = e;
        ev.msg = parse(e, {});
        enabled.insert(QString::fromStdString(e), !select(&ev).empty());
    }
    return {{"data", toJson(*data_)}, {"props", QJsonObject{}}, {"state", state}, {"enabled", enabled}};
}

void Engine::begin(const std::string& name, const QJsonObject& payload, const std::string& source) {
    step_ = QJsonObject{{"step", (int)trace_.size()}, {"t", (double)now_}, {"event", QString::fromStdString(name)},
                        {"source", QString::fromStdString(source)}, {"payload", payload},
                        {"fired", QJsonArray{}}, {"commands", QJsonArray{}}, {"outputs", QJsonArray{}}};
    changed_ = {};
}

void Engine::end() {
    step_.insert("changed", changed_);
    std::vector<int> atomics;
    for (int s : active_) if (spec_.states[s].kind == State::Atomic) atomics.push_back(s);
    std::sort(atomics.begin(), atomics.end(), [&](int a, int b) { return spec_.states[a].order < spec_.states[b].order; });
    QJsonArray cfg;
    for (int s : atomics) cfg.append(QString::fromStdString(spec_.states[s].name));
    step_.insert("config", QJsonObject{{"", cfg}});
    QJsonArray bad;
    for (auto& [name, c] : spec_.invariants) if (!cond(c, nullptr)) bad.append(QString::fromStdString(name));
    if (!bad.isEmpty()) step_.insert("violations", bad);
    trace_.push_back(step_);
}

}  // namespace rcm
