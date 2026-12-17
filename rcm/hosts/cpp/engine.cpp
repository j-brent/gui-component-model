#include "engine.hpp"

#include <QJsonDocument>
#include <algorithm>
#include <deque>
#include <google/protobuf/descriptor.h>
#include <google/protobuf/util/json_util.h>

namespace rcm {

QJsonObject toJson(const Msg& m) {
    std::string out;
    google::protobuf::util::JsonPrintOptions o;
    o.always_print_primitive_fields = true;
    o.preserve_proto_field_names = true;
    google::protobuf::util::MessageToJsonString(m, &out, o);
    QJsonObject obj = QJsonDocument::fromJson(QByteArray::fromStdString(out)).object();
    // as rcm/typing_cel.py: an unset singular message field is null, so every field is present
    const auto* desc = m.GetDescriptor();
    for (int i = 0; i < desc->field_count(); ++i) {
        const auto* f = desc->field(i);
        QString name = QString::fromStdString(f->name());
        if (f->cpp_type() == google::protobuf::FieldDescriptor::CPPTYPE_MESSAGE && !f->is_repeated() && !obj.contains(name))
            obj.insert(name, QJsonValue::Null);
    }
    return obj;
}

void fromJson(const QJsonObject& obj, Msg& m) {
    m.Clear();
    auto s = google::protobuf::util::JsonStringToMessage(
        QJsonDocument(obj).toJson(QJsonDocument::Compact).toStdString(), &m);
    if (!s.ok()) throw std::runtime_error("payload does not fit " + m.GetTypeName() + ": " + std::string(s.message()));
}

bool Ctx::state(const std::string& name) const {
    for (int s : *active) if (spec->states[s].name == name) return true;
    return false;
}

// ------------------------------------------------------------------ events and components

struct Engine::Event {
    std::string name;
    std::unique_ptr<Msg> msg;          // typed payload, or null
    std::string source;
    int timerState = -1, timerIndex = -1;
    std::string key;                   // an output of a replicated child: the child's key
};

using Chosen = std::vector<std::pair<int, const Branch*>>;

struct Engine::Comp : std::enable_shared_from_this<Engine::Comp> {
    Engine& rt;
    const Spec& spec;
    Comp* parent;
    int at;                            // the state of the parent that holds this component, or -1
    std::string path;                  // "" for the top component, "Workout", "Workout/Inner", ...
    std::unique_ptr<Msg> data, props;
    std::set<int> active;
    std::map<int, long long> gen;
    std::vector<std::pair<int, std::shared_ptr<Comp>>> children;   // in the order they were entered
    std::deque<std::unique_ptr<Event>> queue;
    bool alive = true;
    std::map<int, std::vector<int>> hist;   // state with history -> what was active in it when it was left
    bool rep = false;                  // made by Replicate
    std::string repKey;                // its key

    Comp(Engine& rt_, const Spec& spec_, Comp* parent_, int at_, const QJsonObject& propsJson,
         const std::string* key = nullptr)
        : rt(rt_), spec(spec_), parent(parent_), at(at_) {
        if (key) { rep = true; repKey = *key; }
        if (parent) {
            const std::string name = label();
            path = parent->path.empty() ? name : parent->path + "/" + name;
        }
        data.reset(spec.record->New());
        fromJson(spec.dataInit, *data);
        setProps(propsJson);
    }

    const std::string& atName() const { return parent->spec.states[at].name; }
    // its name in paths: the parent's state, with the key for a replicated child ("Board[3]")
    std::string label() const { return rep ? atName() + "[" + repKey + "]" : atName(); }
    std::string who() const { return path.empty() ? spec.component : path; }

    void setProps(const QJsonObject& p) {
        if (!spec.props) return;
        props.reset(spec.props->New());
        fromJson(p, *props);
    }

    Ctx ctx(const Event* ev) const {
        Ctx c;
        c.d = data.get();
        c.ev = ev ? ev->msg.get() : nullptr;
        c.props = props.get();
        if (ev) c.key = ev->key;
        c.spec = &spec;
        c.active = &active;
        return c;
    }

    std::unique_ptr<Msg> parse(const std::string& name, const QJsonObject& payload) const {
        auto it = spec.messageTypes.find(name);
        if (it == spec.messageTypes.end()) return nullptr;
        std::unique_ptr<Msg> m(it->second->New());
        fromJson(payload, *m);
        return m;
    }

    std::unique_ptr<Event> event(const std::string& name, const QJsonObject& payload, const std::string& source) const {
        auto e = std::make_unique<Event>();
        e->name = name;
        e->source = source;
        e->msg = parse(name, payload);
        return e;
    }

    bool accepts(const std::string& name) const { return spec.accepted.count(name) > 0; }

    std::shared_ptr<Comp> child(int state) const {
        for (auto& [s, c] : children) if (s == state) return c;
        return nullptr;
    }

    bool isIn(const std::string& ref) const {
        auto slash = ref.find('/');
        if (slash == std::string::npos) {
            for (int s : active) if (spec.states[s].name == ref) return true;
            return false;
        }
        std::string head = ref.substr(0, slash);
        for (auto& [s, c] : children)
            if (c->label() == head) return c->isIn(ref.substr(slash + 1));
        return false;
    }

    // -- conditions and actions
    bool cond(const Cond& c, const Event* ev) const {
        switch (c.kind) {
        case Cond::None: return true;
        case Cond::Fn: return c.fn(ctx(ev));
        case Cond::In: return c.ref.empty() ? active.count(c.state) > 0 : isIn(c.ref);
        case Cond::All: for (auto& k : c.kids) if (!cond(k, ev)) return false; return true;
        case Cond::Any: for (auto& k : c.kids) if (cond(k, ev)) return true; return false;
        case Cond::Not: return !cond(c.kids[0], ev);
        case Cond::Implies: return !cond(c.kids[0], ev) || cond(c.kids[1], ev);
        }
        return false;
    }

    QJsonObject payload(const Action& a, const Event* ev) const {
        return a.payload ? a.payload(ctx(ev)) : a.literal;
    }

    void act(const Action& a, const Event* ev, std::set<std::string>& writes) {
        switch (a.kind) {
        case Action::Fn: {
            QJsonObject before = toJson(*data);
            std::unique_ptr<Msg> out(data->New());
            out->CopyFrom(*data);
            a.fn(*out, ctx(ev));
            data = std::move(out);
            QJsonObject after = toJson(*data);
            for (auto it = after.begin(); it != after.end(); ++it) {
                if (before.value(it.key()) != it.value()) {
                    writes.insert(it.key().toStdString());
                    QString key = QString::fromStdString(path);
                    QJsonObject c = rt.changed_.value(key).toObject();
                    c.insert(it.key(), it.value());
                    rt.changed_.insert(key, c);
                }
            }
            break;
        }
        case Action::Emit: {
            QJsonObject p = payload(a, ev);
            if (auto m = parse(a.port + "." + a.cmd, p)) p = toJson(*m);
            QJsonArray cmds = rt.step_.value("commands").toArray();
            cmds.append(QJsonObject{{"from", QString::fromStdString(who())}, {"port", QString::fromStdString(a.port)},
                                    {"cmd", QString::fromStdString(a.cmd)}, {"payload", p}});
            rt.step_.insert("commands", cmds);
            break;
        }
        case Action::Raise:
            queue.push_back(event(a.event, payload(a, ev), "internal"));
            break;
        case Action::Output: {
            QJsonObject p = payload(a, ev);
            if (parent) {
                auto e = parent->event(atName() + "." + a.event, p, "child:" + label());
                if (rep) e->key = repKey;
                parent->queue.push_back(std::move(e));
            } else {
                QJsonArray outs = rt.step_.value("outputs").toArray();
                outs.append(QJsonObject{{"name", QString::fromStdString(a.event)}, {"payload", p}});
                rt.step_.insert("outputs", outs);
            }
            break;
        }
        case Action::Clear:                 // forget the history of that state and of every state inside it
            for (auto it = hist.begin(); it != hist.end();)
                it = (it->first == a.state || isDesc(it->first, a.state)) ? hist.erase(it) : std::next(it);
            break;
        case Action::Tell:
            if (spec.states[a.state].replicate) {
                // one instance (`key`), or every instance in list order
                std::optional<std::string> k;
                if (a.key) k = a.key(ctx(ev));
                auto kids = children;
                for (auto& [s, ch] : kids)
                    if (s == a.state && (!k || ch->repKey == *k))
                        ch->queue.push_back(ch->event(a.event, payload(a, ev), "parent:" + who()));
            } else if (auto ch = child(a.state)) {
                ch->queue.push_back(ch->event(a.event, payload(a, ev), "parent:" + who()));
            }
            break;
        }
    }

    // -- entering and exiting
    void enter(int s, const Event* ev) {
        active.insert(s);
        gen[s] += 1;
        std::set<std::string> w;
        const State& st = spec.states[s];
        for (auto& a : st.entry) act(a, ev, w);
        for (int i = 0; i < (int)st.after.size(); ++i)
            rt.timers_.push_back({rt.now_ + st.after[i].ms, ++rt.seq_, weak_from_this(), s, i, gen[s]});
        if (st.replicate) {
            reconcile(s);
        } else if (st.component) {
            QJsonObject p = st.props ? st.props(ctx(ev)) : QJsonObject{};
            auto ch = std::make_shared<Comp>(rt, *st.component, this, s, p);
            children.push_back({s, ch});
            ch->start();
        }
    }

    void exitState(int s, const Event* ev) {
        for (auto it = children.begin(); it != children.end();) {
            if (it->first == s) {
                auto ch = it->second;
                it = children.erase(it);
                ch->stop();
            } else {
                ++it;
            }
        }
        std::set<std::string> w;
        for (auto& a : spec.states[s].exit) act(a, ev, w);
        active.erase(s);
        gen[s] += 1;                                       // invalidates its timers
    }

    // Before leaving: each state with history remembers its active child (shallow) or its active
    // atomic states (deep), in document order.
    void recordHistory(const std::set<int>& exits) {
        for (int s : exits) {
            const State& st = spec.states[s];
            if (st.history == State::NoHistory) continue;
            std::vector<int> keep;
            for (int a : active)
                if (st.history == State::Shallow ? spec.states[a].parent == s
                                                 : spec.states[a].kind == State::Atomic && isDesc(a, s))
                    keep.push_back(a);
            std::sort(keep.begin(), keep.end(), [&](int x, int y) { return spec.states[x].order < spec.states[y].order; });
            hist[s] = keep;
        }
    }

    // Enter s so that the remembered states `keep` become active again; defaults elsewhere.
    void historySet(int s, const std::vector<int>& keep, std::vector<int>& out) const {
        out.push_back(s);
        const State& st = spec.states[s];
        auto inside = [&](int c) { std::vector<int> r; for (int k : keep) if (isDesc(k, c)) r.push_back(k); return r; };
        if (st.kind == State::Xor) {
            int next = -1;
            for (int c : st.children)
                for (int k : keep) if (k == c || isDesc(k, c)) { next = c; break; }
            if (next < 0) historySet(st.initial, {}, out);
            else historySet(next, inside(next), out);
        } else if (st.kind == State::And) {
            for (int c : st.children) historySet(c, inside(c), out);
        }
    }

    QJsonObject historyJson() const {
        QJsonObject o;
        for (auto& [s, keep] : hist) {
            QJsonArray a;
            for (int k : keep) a.append(QString::fromStdString(spec.states[k].name));
            o.insert(QString::fromStdString(spec.states[s].name), a);
        }
        return o;
    }

    void defaultSet(int s, std::vector<int>& out) const {
        out.push_back(s);
        const State& st = spec.states[s];
        if (st.kind == State::Xor) defaultSet(st.initial, out);
        else if (st.kind == State::And) for (int c : st.children) defaultSet(c, out);
    }

    void start() {
        std::vector<int> nodes;
        defaultSet(0, nodes);
        for (int s : nodes) enter(s, nullptr);
        settle();
    }

    void stop() {
        while (!children.empty()) {
            auto ch = children.front().second;
            children.erase(children.begin());
            ch->stop();
        }
        std::vector<int> act_(active.begin(), active.end());
        std::sort(act_.begin(), act_.end(), [&](int a, int b) {
            auto &A = spec.states[a], &B = spec.states[b];
            return A.depth != B.depth ? A.depth > B.depth : A.order > B.order; });
        for (int s : act_) {
            std::set<std::string> w;
            for (auto& a : spec.states[s].exit) act(a, nullptr, w);
        }
        active.clear();
        alive = false;
    }

    // -- selection and execution
    std::vector<int> atomics() const {
        std::vector<int> out;
        for (int s : active) if (spec.states[s].kind == State::Atomic) out.push_back(s);
        std::sort(out.begin(), out.end(), [&](int a, int b) { return spec.states[a].order < spec.states[b].order; });
        return out;
    }

    bool isDesc(int s, int anc) const {
        for (int p = spec.states[s].parent; p >= 0; p = spec.states[p].parent)
            if (p == anc) return true;
        return false;
    }

    int domain(int src, int tgt) const {
        for (int a = spec.states[src].parent; a >= 0; a = spec.states[a].parent)
            if (spec.states[a].kind == State::Xor && isDesc(tgt, a)) return a;
        return -1;
    }

    std::set<int> exitSet(int src, const Branch& b) const {
        std::set<int> out;
        if (b.target < 0) return out;
        int dom = domain(src, b.target);
        for (int s : active)
            if ((dom < 0 && s != 0) || (dom >= 0 && isDesc(s, dom))) out.insert(s);
        return out;
    }

    Chosen select(const Event* ev) const {
        Chosen chosen;
        std::set<int> exits;
        for (int a : atomics()) {
            for (int s = a; s >= 0; s = spec.states[s].parent) {
                const State& st = spec.states[s];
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

    void execute(const Chosen& chosen, const Event* ev) {
        std::set<int> exits;
        for (auto& [s, b] : chosen) { auto e = exitSet(s, *b); exits.insert(e.begin(), e.end()); }
        recordHistory(exits);
        std::vector<int> ex(exits.begin(), exits.end());
        std::sort(ex.begin(), ex.end(), [&](int a, int b) {
            auto &A = spec.states[a], &B = spec.states[b];
            return A.depth != B.depth ? A.depth > B.depth : A.order > B.order; });
        for (int s : ex) exitState(s, ev);
        std::set<std::string> all;
        std::string prefix = path.empty() ? "" : path + ": ";
        for (auto& [s, b] : chosen) {
            std::set<std::string> w;
            for (auto& a : b->actions) act(a, ev, w);
            for (auto& f : w) if (all.count(f)) throw std::runtime_error(spec.component + ": two transitions in one step wrote " + f);
            all.insert(w.begin(), w.end());
            QJsonArray fired = rt.step_.value("fired").toArray();
            fired.append(QString::fromStdString(prefix + spec.states[s].name + " -> " +
                         (b->target >= 0 ? spec.states[b->target].name : std::string("(internal)"))));
            rt.step_.insert("fired", fired);
        }
        std::vector<int> enterList;
        for (auto& [s, b] : chosen) {
            if (b->target < 0) continue;
            int dom = domain(s, b->target);
            std::vector<int> p{b->target};
            for (int a = spec.states[b->target].parent; a >= 0 && a != dom; a = spec.states[a].parent) p.insert(p.begin(), a);
            if (dom < 0) {
                p.erase(std::remove(p.begin(), p.end(), 0), p.end());
                if (spec.states[0].kind == State::And)     // every region was left: the others start again
                    for (int c : spec.states[0].children)
                        if (std::find(p.begin(), p.end(), c) == p.end()) defaultSet(c, enterList);
            }
            for (size_t i = 0; i + 1 < p.size(); ++i) {
                enterList.push_back(p[i]);
                if (spec.states[p[i]].kind == State::And)
                    for (int c : spec.states[p[i]].children)
                        if (std::find(p.begin(), p.end(), c) == p.end()) defaultSet(c, enterList);
            }
            if (b->history && hist.count(b->target)) historySet(b->target, hist.at(b->target), enterList);
            else defaultSet(b->target, enterList);
        }
        std::stable_sort(enterList.begin(), enterList.end(), [&](int a, int b) {
            auto &A = spec.states[a], &B = spec.states[b];
            return A.depth != B.depth ? A.depth < B.depth : A.order < B.order; });
        std::set<int> done;
        for (int s : enterList)
            if (!active.count(s) && !done.count(s)) { done.insert(s); enter(s, ev); }
    }

    void settle() {
        for (int i = 0; i < 100; ++i) {
            auto ch = select(nullptr);
            if (ch.empty()) return;
            execute(ch, nullptr);
        }
        throw std::runtime_error(spec.component + ": eventless transitions do not settle");
    }

    void macrostep(const Event* ev) {
        auto ch = select(ev);
        if (!ch.empty()) execute(ch, ev);
        settle();
        for (auto& [s, c] : children)
            if (!c->rep && spec.states[s].props) c->setProps(spec.states[s].props(ctx(nullptr)));
        for (int s = 0; s < (int)spec.states.size(); ++s)
            if (spec.states[s].replicate && active.count(s)) reconcile(s);
    }

    // Replicate: one child per item of the list, keyed by the item's key field, in list order.
    // A new key starts a child, a key that is gone stops one, the others get new props.
    void reconcile(int s) {
        const State& st = spec.states[s];
        const auto* f = data->GetDescriptor()->FindFieldByName(st.over);
        const auto* refl = data->GetReflection();
        std::vector<std::pair<std::string, const Msg*>> want;
        std::set<std::string> seen;
        for (int i = 0; i < refl->FieldSize(*data, f); ++i) {
            const Msg& it = refl->GetRepeatedMessage(*data, f, i);
            const auto* kf = it.GetDescriptor()->FindFieldByName(st.keyField);
            const auto* ir = it.GetReflection();
            std::string k;
            using FD = google::protobuf::FieldDescriptor;
            switch (kf->cpp_type()) {
            case FD::CPPTYPE_STRING: k = ir->GetString(it, kf); break;
            case FD::CPPTYPE_INT32: k = std::to_string(ir->GetInt32(it, kf)); break;
            case FD::CPPTYPE_INT64: k = std::to_string(ir->GetInt64(it, kf)); break;
            case FD::CPPTYPE_UINT32: k = std::to_string(ir->GetUInt32(it, kf)); break;
            case FD::CPPTYPE_UINT64: k = std::to_string(ir->GetUInt64(it, kf)); break;
            case FD::CPPTYPE_BOOL: k = ir->GetBool(it, kf) ? "true" : "false"; break;
            default: throw std::runtime_error(spec.component + "." + st.name + ": key field of unsupported type");
            }
            if (!seen.insert(k).second)
                throw std::runtime_error(spec.component + "." + st.name + ": two items with key '" + k + "' in " + st.over);
            want.push_back({k, &it});
        }
        std::vector<std::shared_ptr<Comp>> gone;
        std::vector<std::pair<int, std::shared_ptr<Comp>>> others;
        std::map<std::string, std::shared_ptr<Comp>> mine;
        for (auto& [cs, c] : children) {
            if (cs == s && c->rep) {
                if (seen.count(c->repKey)) mine[c->repKey] = c;
                else gone.push_back(c);
            } else {
                others.push_back({cs, c});
            }
        }
        children = others;                 // removed ones leave first, in their order
        for (auto& c : gone) c->stop();
        std::vector<std::shared_ptr<Comp>> started;
        for (auto& [k, it] : want) {
            QJsonObject p;
            if (st.itemProps) { Ctx c = ctx(nullptr); c.item = it; p = st.itemProps(c); }
            else p = toJson(*it);
            auto m = mine.find(k);
            std::shared_ptr<Comp> ch;
            if (m == mine.end()) {
                ch = std::make_shared<Comp>(rt, *st.component, this, s, p, &k);
                started.push_back(ch);
            } else {
                ch = m->second;
                ch->setProps(p);
            }
            children.push_back({s, ch});
        }
        for (auto& c : started) c->start();
    }

    QJsonArray config() const {
        QJsonArray cfg;
        for (int s : atomics()) cfg.append(QString::fromStdString(spec.states[s].name));
        return cfg;
    }
};

// ------------------------------------------------------------------ engine

Engine::Engine(Spec spec) : spec_(std::make_shared<const Spec>(std::move(spec))) {
    begin("start", {}, "init");
    root_ = std::make_shared<Comp>(*this, *spec_, nullptr, -1, QJsonObject{});
    root_->start();
    drain();
    end();
}

Engine::~Engine() = default;

void Engine::all(Comp& c, std::vector<std::shared_ptr<Comp>>& out) const {
    out.push_back(c.shared_from_this());
    auto kids = c.children;
    for (auto& [s, ch] : kids) all(*ch, out);
}

std::vector<std::shared_ptr<Engine::Comp>> Engine::all() const {
    std::vector<std::shared_ptr<Comp>> out;
    all(*root_, out);
    return out;
}

QJsonObject Engine::data(const std::string& path) const {
    for (auto& c : all()) if (c->path == path) return toJson(*c->data);
    return {};
}

bool Engine::isIn(const std::string& ref) const { return root_->isIn(ref); }

void Engine::deliver(Comp& c, const std::string& name, const QJsonObject& payload, const std::string& source, bool& hit) {
    auto self = c.shared_from_this();          // keep alive while its children react
    auto kids = c.children;
    for (auto& [s, ch] : kids) deliver(*ch, name, payload, source, hit);
    if (c.alive && c.accepts(name)) {
        hit = true;
        auto e = c.event(name, payload, source);
        c.macrostep(e.get());
    }
}

void Engine::send(const std::string& name, const QJsonObject& payload, const std::string& source) {
    begin(name, payload, source);
    bool hit = false;
    deliver(*root_, name, payload, source, hit);
    if (!hit) step_.insert("ignored", true);
    drain();
    end();
}

void Engine::sendTo(const std::string& target, const std::string& name, const QJsonObject& payload, const std::string& source) {
    begin(name, payload, source);
    bool hit = false;
    for (auto& c : all())
        if (c->path == target) {
            if (c->alive && c->accepts(name)) {
                hit = true;
                auto e = c->event(name, payload, source);
                c->macrostep(e.get());
            }
            break;
        }
    if (!hit) step_.insert("ignored", true);
    drain();
    end();
}

void Engine::drain() {
    for (int i = 0; i < 1000; ++i) {
        std::shared_ptr<Comp> c;
        for (auto& x : all()) if (!x->queue.empty()) { c = x; break; }
        if (!c) return;
        auto e = std::move(c->queue.front());
        c->queue.pop_front();
        c->macrostep(e.get());
    }
    throw std::runtime_error("internal events do not settle");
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
        auto c = t.comp.lock();
        if (c && c->alive && c->active.count(t.state) && c->gen[t.state] == t.gen) {
            begin("after " + c->spec.states[t.state].name, {}, "timer");
            Event e;
            e.name = "after:" + c->spec.states[t.state].name;
            e.source = "timer";
            e.timerState = t.state;
            e.timerIndex = t.index;
            c->macrostep(&e);
            drain();
            end();
        }
    }
    now_ = target;
}

QJsonObject Engine::vmOf(Comp& c) {
    QJsonObject state, enabled, children;
    for (auto& s : c.spec.states) state.insert(QString::fromStdString(s.name), false);
    for (int s : c.active) state.insert(QString::fromStdString(c.spec.states[s].name), true);
    for (auto& e : c.spec.viewEvents) {
        bool on = true;                        // a guard that needs payload fields: leave it to the transition
        try {
            Event ev;
            ev.name = e;
            ev.msg = c.parse(e, {});
            on = !c.select(&ev).empty();
        } catch (const std::exception&) {}
        enabled.insert(QString::fromStdString(e), on);
    }
    for (auto& [s, ch] : c.children) {
        QString name = QString::fromStdString(c.spec.states[s].name);
        if (ch->rep) {                         // a replicating state: [{key, path, vm}] in list order
            QJsonArray a = children.value(name).toArray();
            a.append(QJsonObject{{"key", QString::fromStdString(ch->repKey)}, {"path", QString::fromStdString(ch->path)},
                                 {"vm", vmOf(*ch)}});
            children.insert(name, a);
        } else {
            children.insert(name, vmOf(*ch));
        }
    }
    for (int s : c.active)
        if (c.spec.states[s].replicate && !children.contains(QString::fromStdString(c.spec.states[s].name)))
            children.insert(QString::fromStdString(c.spec.states[s].name), QJsonArray{});
    QJsonObject vm{{"data", toJson(*c.data)}, {"props", c.props ? toJson(*c.props) : QJsonObject{}},
                   {"state", state}, {"enabled", enabled}, {"children", children}};
    if (!c.spec.derived.empty()) {
        QJsonObject derived;
        for (auto& [name, fn] : c.spec.derived) derived.insert(QString::fromStdString(name), fn(c.ctx(nullptr)));
        vm.insert("derived", derived);
    }
    return vm;
}

QJsonObject Engine::viewModel() { return vmOf(*root_); }

void Engine::begin(const std::string& name, const QJsonObject& payload, const std::string& source) {
    step_ = QJsonObject{{"step", (int)trace_.size()}, {"t", (double)now_}, {"event", QString::fromStdString(name)},
                        {"source", QString::fromStdString(source)}, {"payload", payload},
                        {"fired", QJsonArray{}}, {"commands", QJsonArray{}}, {"outputs", QJsonArray{}}};
    changed_ = {};
}

void Engine::end() {
    step_.insert("changed", changed_);
    QJsonObject cfg;
    for (auto& c : all()) cfg.insert(QString::fromStdString(c->path), c->config());
    step_.insert("config", cfg);
    QJsonObject hist;
    for (auto& c : all()) if (c->spec.usesHistory) hist.insert(QString::fromStdString(c->path), c->historyJson());
    if (!hist.isEmpty()) step_.insert("history", hist);
    QJsonArray bad;
    for (auto& [name, c] : spec_->invariants) if (!root_->cond(c, nullptr)) bad.append(QString::fromStdString(name));
    if (!bad.isEmpty()) step_.insert("violations", bad);
    trace_.push_back(step_);
}

}  // namespace rcm
