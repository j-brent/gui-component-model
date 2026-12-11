// Qt host for generated C++ apps (written once): Bridge for QML, port adapters, the loopback to a
// simulator component, clock, replay.
#pragma once

#include <QObject>
#include <QVariantMap>
#include <deque>
#include <functional>
#include <map>
#include <optional>
#include <set>

#include "engine.hpp"

namespace rcm {

// An adapter turns a command into the port events it produces.
using Adapter = std::function<std::vector<std::pair<std::string, QJsonObject>>(const std::string& cmd, const QJsonObject& payload)>;

class Wiring;

// The view's handle on one component tree: its view-model and the events its buttons send.
class Bridge : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantMap vm READ vm NOTIFY vmChanged)
public:
    explicit Bridge(Engine& engine);
    QVariantMap vm() const { return vm_; }
    Q_INVOKABLE void send(const QString& name, const QVariantMap& payload);
    // An event from a button in a nested component's view, delivered to that component only.
    Q_INVOKABLE void sendTo(const QString& target, const QString& name, const QVariantMap& payload);
    void portEvent(const std::string& port, const std::string& ev, const QJsonObject& payload);
    void advance(int ms);
    void after();
    void refresh();
    Engine& engine() { return engine_; }
    Wiring* wiring = nullptr;          // live mode; null in replay
    bool autoPump = true;              // live: deliver port events from the event loop
signals:
    void vmChanged();
private:
    Engine& engine_;
    QVariantMap vm_;
};

// Live wiring, the same as rcm/loopback.py: commands on the simulator's ports go to the other
// component as port events of the same name; other commands go to the app's adapters. One
// first-in-first-out queue; collect the app's commands first, then the simulator's; time in
// slices of at most 50 ms (the app's timers first).
class Wiring {
public:
    Wiring(Bridge& app, Bridge* sim, std::set<std::string> loopPorts, std::map<std::string, Adapter> adapters);
    void collect();
    void pump();
    void advance(int ms);
    // An interactive session can run for hours: once a trace holds more than `limit` steps, keep
    // the last `keep` (only steps already collected are dropped).
    void forgetOldSteps(size_t limit, size_t keep);
    std::vector<std::string> dropped;  // "Component: port.cmd" without a simulator or adapter
private:
    struct Pending { Bridge* to; std::string port, ev; QJsonObject payload; };
    std::vector<Bridge*> bridges_;
    std::map<Bridge*, size_t> seen_;
    std::set<std::string> ports_;
    std::map<std::string, Adapter> adapters_;
    std::deque<Pending> pending_;
    bool pumping_ = false;
};

// A simulator for live mode: its spec and the ports it plays (its own ports).
struct Simulator {
    Spec spec;
    std::set<std::string> ports;
};

// Runs the app. argv: [--replay SCRIPT.json --trace-out OUT.jsonl --clickmap FILE [--shots N:PNG,...]]
// or, with a simulator, [--live-script SCRIPT.json --clickmap FILE --sim-clickmap FILE
//   --trace-out APP.jsonl --sim-trace-out SIM.jsonl [--shots ...] [--screenshot PNG]]
int runApp(int argc, char** argv, Spec spec, std::map<std::string, Adapter> adapters, const QString& qmlUrl,
           std::optional<Simulator> sim = std::nullopt);

}  // namespace rcm
