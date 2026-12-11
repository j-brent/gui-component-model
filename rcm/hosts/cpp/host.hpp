// Qt host for generated C++ apps (written once): Bridge for QML, port adapters, clock, replay.
#pragma once

#include <QObject>
#include <QVariantMap>
#include <functional>
#include <map>

#include "engine.hpp"

namespace rcm {

// An adapter turns a command into the port events it produces.
using Adapter = std::function<std::vector<std::pair<std::string, QJsonObject>>(const std::string& cmd, const QJsonObject& payload)>;

class Bridge : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantMap vm READ vm NOTIFY vmChanged)
public:
    Bridge(Engine& engine, std::map<std::string, Adapter> adapters, bool livePorts);
    QVariantMap vm() const { return vm_; }
    Q_INVOKABLE void send(const QString& name, const QVariantMap& payload);
    // An event from a button in a nested component's view, delivered to that component only.
    Q_INVOKABLE void sendTo(const QString& target, const QString& name, const QVariantMap& payload);
    void portEvent(const std::string& port, const std::string& ev, const QJsonObject& payload);
    void advance(int ms);
    void after();
    Engine& engine() { return engine_; }
signals:
    void vmChanged();
private:
    Engine& engine_;
    std::map<std::string, Adapter> adapters_;
    bool live_;
    size_t seen_ = 0;
    QVariantMap vm_;
};

// Runs the app. argv: [--replay SCRIPT.json --trace-out OUT.jsonl --clickmap FILE [--shots N:PNG,...]]
int runApp(int argc, char** argv, Spec spec, std::map<std::string, Adapter> adapters, const QString& qmlUrl);

}  // namespace rcm
