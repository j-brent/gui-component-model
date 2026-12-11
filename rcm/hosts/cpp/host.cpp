#include "host.hpp"

#include <QFile>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMetaObject>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QTimer>
#include <QElapsedTimer>
#include <QUrl>
#include <iostream>

namespace rcm {

Bridge::Bridge(Engine& engine, std::map<std::string, Adapter> adapters, bool livePorts)
    : engine_(engine), adapters_(std::move(adapters)), live_(livePorts) {
    vm_ = engine_.viewModel().toVariantMap();
}

void Bridge::send(const QString& name, const QVariantMap& payload) {
    engine_.send(name.toStdString(), QJsonObject::fromVariantMap(payload), "view");
    after();
}

void Bridge::sendTo(const QString& target, const QString& name, const QVariantMap& payload) {
    engine_.sendTo(target.toStdString(), name.toStdString(), QJsonObject::fromVariantMap(payload), "view");
    after();
}

void Bridge::portEvent(const std::string& port, const std::string& ev, const QJsonObject& payload) {
    engine_.send(port + "." + ev, payload, "port:" + port);
    after();
}

void Bridge::advance(int ms) { engine_.advance(ms); after(); }

void Bridge::after() {
    const auto& tr = engine_.trace();
    std::vector<QJsonObject> fresh(tr.begin() + seen_, tr.end());
    seen_ = tr.size();
    vm_ = engine_.viewModel().toVariantMap();
    emit vmChanged();
    if (!live_) return;
    for (auto& step : fresh)
        for (auto c : step.value("commands").toArray()) {
            auto cmd = c.toObject();
            std::string port = cmd.value("port").toString().toStdString();
            auto it = adapters_.find(port);
            if (it == adapters_.end()) { std::cerr << "[host] no adapter for port " << port << "\n"; continue; }
            for (auto& [ev, payload] : it->second(cmd.value("cmd").toString().toStdString(), cmd.value("payload").toObject()))
                QTimer::singleShot(0, this, [this, port, ev = ev, payload = payload] { portEvent(port, ev, payload); });
        }
}

static QJsonDocument readJson(const QString& path) {
    QFile f(path);
    f.open(QIODevice::ReadOnly);
    return QJsonDocument::fromJson(f.readAll());
}

// Qt for WebAssembly: app.exec() returns at once and the browser keeps running the event loop
// after main() has returned, so everything the live UI uses must outlive this function.
// KEEP declares such an object: on the heap (never freed) there, on the stack elsewhere.
#ifdef __EMSCRIPTEN__
#define KEEP(T, name, ...) T& name = *new T{__VA_ARGS__}
#else
#define KEEP(T, name, ...) T name{__VA_ARGS__}
#endif

int runApp(int argc, char** argv, Spec spec, std::map<std::string, Adapter> adapters, const QString& qmlUrl) {
    static int appArgc = argc;                  // QGuiApplication keeps a reference to argc
    KEEP(QGuiApplication, app, appArgc, argv);
    QMap<QString, QString> args;
    for (int i = 1; i + 1 < argc; i += 2) args[argv[i]] = argv[i + 1];
    bool replaying = args.contains("--replay");
    KEEP(Engine, engine, std::move(spec));
    KEEP(Bridge, bridge, engine, adapters, !replaying);
    KEEP(QQmlApplicationEngine, qml);
    qml.rootContext()->setContextProperty("bridge", &bridge);
    qml.load(QUrl(qmlUrl));
    if (qml.rootObjects().isEmpty()) { std::cerr << "QML failed to load\n"; return 2; }
    auto* win = qobject_cast<QQuickWindow*>(qml.rootObjects().first());
    bridge.after();
    if (!replaying) {
        KEEP(QElapsedTimer, clock);
        clock.start();
        KEEP(QTimer, timer);
        QObject::connect(&timer, &QTimer::timeout, [&bridge, &clock, last = 0LL]() mutable {
            long long now = clock.elapsed();
            if (now > last) { bridge.advance(int(now - last)); last = now; }
        });
        timer.start(50);
        if (args.contains("--live-for")) {          // smoke test: run live, then report and quit
            QTimer::singleShot(args["--live-for"].toInt(), [&app, &engine, win, shot = args.value("--screenshot")] {
                if (!shot.isEmpty()) win->grabWindow().save(shot);
                QJsonObject vm = engine.viewModel();
                std::cout << QJsonDocument(vm).toJson(QJsonDocument::Compact).toStdString() << "\n";
                app.quit();
            });
        }
        return app.exec();
    }
    // Replay: click the generated buttons; port events and time come from the script.
    QJsonArray clickmap = readJson(args.value("--clickmap")).array();
    QMap<int, QString> shots;
    for (auto& s : args.value("--shots").split(',', Qt::SkipEmptyParts)) shots[s.section(':', 0, 0).toInt()] = s.section(':', 1);
    QJsonArray script = readJson(args["--replay"]).array();
    int problems = 0;
    for (int i = 0; i < script.size(); ++i) {
        app.processEvents();
        if (shots.contains(i)) win->grabWindow().save(shots[i]);
        QJsonObject st = script[i].toObject();
        if (st.contains("view")) {
            QString ev = st["view"].toString();
            QJsonObject ctx = st["with"].toObject();
            QObject* btn = nullptr;
            QJsonValue target;                         // null: the top component's view
            bool found = false;
            for (auto c : clickmap) {                  // the first button that sends this event, as the Python host
                auto o = c.toObject();
                if (o["event"].toString() == ev && o["context"].toObject() == ctx) {
                    btn = win->findChild<QObject*>(o["objectName"].toString());
                    target = o["target"];
                    found = true;
                    break;
                }
            }
            if (btn && btn->property("enabled").toBool()) {
                // Qt >= 6.8 has an invokable click(); older versions only the clicked() signal
                if (btn->metaObject()->indexOfMethod("click()") >= 0) QMetaObject::invokeMethod(btn, "click");
                else QMetaObject::invokeMethod(btn, "clicked");
            } else {
                // no button, or a disabled one: send directly to keep the trace aligned. A disabled
                // button must mean the event does nothing, so check that nothing fired.
                if (!found) std::cerr << "script step " << i << ": no button sends " << ev.toStdString() << "; sent directly\n";
                if (target.isString()) bridge.sendTo(target.toString(), ev, ctx.toVariantMap());
                else bridge.send(ev, ctx.toVariantMap());
                if (btn && !engine.trace().back().value("fired").toArray().isEmpty()) {
                    std::cerr << "script step " << i << ": button was disabled, but " << ev.toStdString() << " fired\n";
                    ++problems;
                }
            }
        } else if (st.contains("port")) {
            QString p = st["port"].toString();
            bridge.portEvent(p.section('.', 0, 0).toStdString(), p.section('.', 1).toStdString(), st["with"].toObject());
        } else if (st.contains("advance")) {
            bridge.advance(st["advance"].toInt());
        }
    }
    app.processEvents();
    if (args.contains("--screenshot")) win->grabWindow().save(args["--screenshot"]);
    QFile out(args.value("--trace-out", "trace.jsonl"));
    out.open(QIODevice::WriteOnly);
    for (auto& s : engine.trace()) out.write(QJsonDocument(s).toJson(QJsonDocument::Compact) + "\n");
    return problems ? 1 : 0;
}

}  // namespace rcm
