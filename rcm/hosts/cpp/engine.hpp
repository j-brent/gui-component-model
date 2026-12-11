// Reference-component-model step engine in C++ (written once, shared by all generated apps).
// Same step rule as rcm/runtime.py: run to completion, inner-first selection, guards on the
// pre-step state, exit deepest-first, enter outermost-first, eventless transitions until stable,
// timers owned by states, region write conflicts are errors. Single component (no Nest yet).
#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QString>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include <google/protobuf/message.h>

namespace rcm {

using Msg = google::protobuf::Message;
using GuardFn = std::function<bool(const Msg& d, const Msg* ev)>;
using ActionFn = std::function<void(Msg& out, const Msg& d, const Msg* ev)>;
using PayloadFn = std::function<QJsonObject(const Msg& d, const Msg* ev)>;

struct Cond {
    enum Kind { None, Fn, In, All, Any, Not, Implies } kind = None;
    GuardFn fn;
    int state = -1;
    std::vector<Cond> kids;
};

struct Action {
    enum Kind { Fn, Emit, Raise } kind = Fn;
    ActionFn fn;
    std::string port, cmd, event;      // Emit: port.cmd; Raise: event
    QJsonObject literal;               // Emit payload when no fn
    PayloadFn payload;
};

struct Branch {
    Cond cond;
    std::vector<Action> actions;
    int target = -1;                   // -1: internal (targetless)
    int ms = 0;                        // for `after` branches
};

struct State {
    std::string name;
    int parent = -1, depth = 0, order = 0, initial = -1;
    enum Kind { Atomic, Xor, And } kind = Atomic;
    std::vector<int> children;
    std::vector<Action> entry, exit;
    std::vector<Branch> after, always;
    std::map<std::string, std::vector<Branch>> on;
};

struct Spec {
    std::string component;
    std::vector<State> states;         // index 0 is the root
    const Msg* record = nullptr;       // prototype of the data record
    QJsonObject dataInit;
    std::map<std::string, const Msg*> messageTypes;   // event or Port.cmd -> payload prototype
    std::vector<std::string> viewEvents;              // declared intents, sorted
    std::set<std::string> accepted;                   // intents + port events this component accepts
    std::vector<std::pair<std::string, Cond>> invariants;
};

class Engine {
public:
    explicit Engine(Spec spec);

    void send(const std::string& name, const QJsonObject& payload, const std::string& source);
    void advance(int ms);

    const std::vector<QJsonObject>& trace() const { return trace_; }
    QJsonObject viewModel();
    bool isIn(const std::string& state) const;
    QJsonObject data() const;

private:
    struct Event {
        std::string name;
        std::unique_ptr<Msg> msg;      // typed payload, or null
        std::string source;
        int timerState = -1, timerIndex = -1;
    };
    struct Timer { long long due; long long seq; int state; int index; long long gen; };

    std::unique_ptr<Msg> parse(const std::string& name, const QJsonObject& payload) const;
    bool cond(const Cond& c, const Event* ev) const;
    void act(const Action& a, const Event* ev, std::set<std::string>& writes);
    void enter(int s, const Event* ev);
    void exitState(int s, const Event* ev);
    void defaultSet(int s, std::vector<int>& out) const;
    int domain(int src, int tgt) const;
    bool isDesc(int s, int anc) const;
    std::set<int> exitSet(int src, const Branch& b) const;
    std::vector<std::pair<int, const Branch*>> select(const Event* ev) const;
    void execute(const std::vector<std::pair<int, const Branch*>>& chosen, const Event* ev);
    void settle();
    void macrostep(const Event* ev);
    void drain();
    void begin(const std::string& name, const QJsonObject& payload, const std::string& source);
    void end();

    Spec spec_;
    std::unique_ptr<Msg> data_;
    std::set<int> active_;
    std::map<int, long long> gen_;
    std::vector<Timer> timers_;
    long long now_ = 0, seq_ = 0;
    std::vector<std::unique_ptr<Event>> queue_;
    std::vector<QJsonObject> trace_;
    QJsonObject step_;
    QJsonObject changed_;
};

QJsonObject toJson(const Msg& m);                   // protobuf JSON form, as in the Python host
void fromJson(const QJsonObject& o, Msg& m);         // throws std::runtime_error on type errors

}  // namespace rcm
