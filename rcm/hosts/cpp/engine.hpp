// Reference-component-model step engine in C++ (written once, shared by all generated apps).
// Same step rule as rcm/runtime.py: run to completion, inner-first selection, guards on the
// pre-step state, exit deepest-first, enter outermost-first, eventless transitions until stable,
// timers owned by states, region write conflicts are errors.
// Component tree: a state may hold a child component (Nest). The child is created with fresh data
// when the state is entered and stopped (with its exit actions) when it is exited; it receives
// props from the parent, recomputed after each parent macrostep; it talks back through `output`
// (an event "<State>.<output>" in the parent's queue), and the parent talks to it through `tell`.
// Replicate: a state may instead hold one child per item of a list in the data, keyed by a field
// of the item; after every macrostep the children follow the list (start, stop, new props).
#pragma once

#include <algorithm>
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
struct Spec;

// What a function sees: the inputs d, ev, props and state (see content/07-notation.md).
struct Ctx {
    const Msg* d = nullptr;            // the component's record
    const Msg* ev = nullptr;           // the event's typed payload, or null (no payload / eventless)
    const Msg* props = nullptr;        // the props from the parent, or null (top component)
    const Msg* item = nullptr;         // Replicate: the list item a props function is computed for
    std::string key;                   // the key of the replicated child an event came from, or ""
    const Spec* spec = nullptr;
    const std::set<int>* active = nullptr;
    bool state(const std::string& name) const;   // CEL: state.<Name>, true while that state is active
};

using GuardFn = std::function<bool(const Ctx&)>;
using ActionFn = std::function<void(Msg& out, const Ctx&)>;
using PayloadFn = std::function<QJsonObject(const Ctx&)>;
using KeyFn = std::function<std::string(const Ctx&)>;

struct Cond {
    enum Kind { None, Fn, In, All, Any, Not, Implies } kind = None;
    GuardFn fn;
    int state = -1;
    std::vector<Cond> kids;
    std::string ref;                   // In with a path into a child component ("Workout/Set")
};

struct Action {
    enum Kind { Fn, Emit, Raise, Output, Tell, Clear } kind = Fn;
    ActionFn fn;
    std::string port, cmd;             // Emit: port.cmd
    std::string event;                 // Raise / Tell: event name; Output: output name
    int state = -1;                    // Tell: the state holding the child; Clear: the state whose history
                                       // (and that of every state inside it) is forgotten
    QJsonObject literal;               // payload when there is no payload function
    PayloadFn payload;
    KeyFn key;                         // Tell to a replicating state: the one instance; none: all of them
};

struct Branch {
    Cond cond;
    std::vector<Action> actions;
    int target = -1;                   // -1: internal (targetless)
    int ms = 0;                        // for `after` branches
    bool history = false;              // enter the target through its history (`history: true`)
};

struct State {
    std::string name;
    int parent = -1, depth = 0, order = 0, initial = -1;
    enum Kind { Atomic, Xor, And } kind = Atomic;
    enum History { NoHistory, Shallow, Deep } history = NoHistory;
    std::vector<int> children;
    std::vector<Action> entry, exit;
    std::vector<Branch> after, always;
    std::map<std::string, std::vector<Branch>> on;
    std::shared_ptr<const Spec> component;   // Nest: the child component held by this state
    PayloadFn props;                         // Nest: props for the child (payload function of the parent)
    // Replicate: one child per item of the repeated field `over` of the record, keyed by the
    // item's field `keyField`; props from `itemProps` (with Ctx::item), else the item itself
    bool replicate = false;
    std::string over, keyField;
    PayloadFn itemProps;
};

struct Spec {
    std::string component;
    std::vector<State> states;         // index 0 is the root
    const Msg* record = nullptr;       // prototype of the data record
    const Msg* props = nullptr;        // prototype of the props message, or null
    QJsonObject dataInit;
    std::map<std::string, const Msg*> messageTypes;   // event, Port.cmd or <State>.<output> -> payload prototype
    std::vector<std::string> viewEvents;              // declared intents, sorted
    std::set<std::string> accepted;                   // intents + port events this component accepts
    std::vector<std::pair<std::string, Cond>> invariants;
    // view-model /derived/<name>: payload functions of (data, state), computed for the view only
    std::vector<std::pair<std::string, PayloadFn>> derived;
    bool usesHistory = false;                         // some state declares history: traces carry "history"
};

class Engine {
public:
    explicit Engine(Spec spec);
    ~Engine();

    // Delivers to every active component that accepts the event, children first.
    void send(const std::string& name, const QJsonObject& payload, const std::string& source);
    // Delivers only to the component at `target` (a path such as "Workout"; "" is the top component).
    void sendTo(const std::string& target, const std::string& name, const QJsonObject& payload, const std::string& source);
    void advance(int ms);

    const std::vector<QJsonObject>& trace() const { return trace_; }
    // Drops the first n steps of the trace (a long live session keeps only its recent steps).
    void forgetTrace(size_t n) { trace_.erase(trace_.begin(), trace_.begin() + std::min(n, trace_.size())); }
    QJsonObject viewModel();
    bool isIn(const std::string& ref) const;           // "Set" or "Workout/Set"
    QJsonObject data(const std::string& path = "") const;

private:
    struct Event;
    struct Comp;
    struct Timer { long long due; long long seq; std::weak_ptr<Comp> comp; int state; int index; long long gen; };

    void all(Comp& c, std::vector<std::shared_ptr<Comp>>& out) const;
    std::vector<std::shared_ptr<Comp>> all() const;
    void deliver(Comp& c, const std::string& name, const QJsonObject& payload, const std::string& source, bool& hit);
    void drain();
    QJsonObject vmOf(Comp& c);
    void begin(const std::string& name, const QJsonObject& payload, const std::string& source);
    void end();

    std::shared_ptr<const Spec> spec_;
    std::shared_ptr<Comp> root_;
    std::vector<Timer> timers_;
    long long now_ = 0, seq_ = 0;
    std::vector<QJsonObject> trace_;
    QJsonObject step_;
    QJsonObject changed_;
};

// protobuf JSON form, as in the Python host: field names as in the .proto, every scalar printed,
// and an unset singular message field of the top message written as null.
QJsonObject toJson(const Msg& m);
void fromJson(const QJsonObject& o, Msg& m);         // throws std::runtime_error on type errors

}  // namespace rcm
