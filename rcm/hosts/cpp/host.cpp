#include "host.hpp"

#include <QFile>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMetaObject>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickWindow>
#include <QRegularExpression>
#include <QTimer>
#include <QElapsedTimer>
#include <QUrl>
#include <algorithm>
#include <iostream>
#include <memory>

namespace rcm {

Bridge::Bridge(Engine& engine) : engine_(engine) {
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

void Bridge::refresh() {
    vm_ = engine_.viewModel().toVariantMap();
    emit vmChanged();
}

void Bridge::after() {
    refresh();
    if (!wiring) return;
    wiring->collect();
    // deliver later, so the current step finishes first (run to completion)
    if (autoPump) QTimer::singleShot(0, this, [w = wiring] { w->pump(); });
}

Wiring::Wiring(Bridge& app, Bridge* sim, std::set<std::string> loopPorts, std::map<std::string, Adapter> adapters)
    : ports_(std::move(loopPorts)), adapters_(std::move(adapters)) {
    bridges_.push_back(&app);
    if (sim) bridges_.push_back(sim);
    for (auto* b : bridges_) { seen_[b] = 0; b->wiring = this; }
    collect();
}

void Wiring::forgetOldSteps(size_t limit, size_t keep) {
    for (auto* b : bridges_) {
        size_t n = b->engine().trace().size();
        if (n > limit && seen_[b] == n) {
            b->engine().forgetTrace(n - keep);
            seen_[b] = keep;
        }
    }
}

void Wiring::collect() {
    for (auto* b : bridges_) {
        const auto& tr = b->engine().trace();
        std::vector<QJsonObject> fresh(tr.begin() + seen_[b], tr.end());
        seen_[b] = tr.size();
        Bridge* peer = bridges_.size() > 1 ? (b == bridges_[0] ? bridges_[1] : bridges_[0]) : nullptr;
        for (auto& step : fresh)
            for (auto c : step.value("commands").toArray()) {
                auto cmd = c.toObject();
                std::string port = cmd.value("port").toString().toStdString();
                std::string name = cmd.value("cmd").toString().toStdString();
                if (peer && ports_.count(port)) {
                    pending_.push_back({peer, port, name, cmd.value("payload").toObject()});
                    continue;
                }
                auto it = adapters_.find(port);
                if (b == bridges_[0] && it != adapters_.end()) {
                    for (auto& [ev, payload] : it->second(name, cmd.value("payload").toObject()))
                        pending_.push_back({b, port, ev, payload});
                    continue;
                }
                dropped.push_back(port + "." + name);
                std::cerr << "[host] no adapter for port " << port << "; command " << name << " dropped\n";
            }
    }
}

void Wiring::pump() {
    if (pumping_) return;              // a click inside a delivery: the outer loop delivers
    pumping_ = true;
    for (int i = 0; i < 10000 && !pending_.empty(); ++i) {
        Pending p = std::move(pending_.front());
        pending_.pop_front();
        p.to->engine().send(p.port + "." + p.ev, p.payload, "port:" + p.port);
        collect();
    }
    pumping_ = false;
    for (auto* b : bridges_) b->refresh();
}

void Wiring::advance(int ms) {
    while (ms > 0) {
        int k = std::min(ms, 50);
        for (auto* b : bridges_) b->engine().advance(k);
        ms -= k;
        collect();
        pump();
    }
    for (auto* b : bridges_) b->refresh();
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

// Press a generated button: a click, or for a button held down (clickmap phase "press" /
// "release") the signal its handler listens to. Qt >= 6.8 has an invokable click(); older
// versions only the clicked() signal.
// A Canvas (clickmap context "pointer") gets the pointer through its `poke` property.
static void activate(QObject* btn, const QJsonObject& hit, const QJsonObject& ctx = {}) {
    if (hit.contains("input")) {                // a TextField: type the step's text into it
        btn->setProperty("text", ctx[hit["input"].toString()].toString());
        return;
    }
    if (hit.contains("pointer")) {
        static int n = 0;                      // a new value every time, so the change is always seen
        btn->setProperty("poke", QVariantMap{{"phase", hit["pointer"].toString()}, {"x", ctx["x"].toInt()},
                                             {"y", ctx["y"].toInt()}, {"n", ++n}});
        return;
    }
    QString phase = hit["phase"].toString("click");
    if (phase == "press") QMetaObject::invokeMethod(btn, "pressed");
    else if (phase == "release") QMetaObject::invokeMethod(btn, "released");
    else if (btn->metaObject()->indexOfMethod("click()") >= 0) QMetaObject::invokeMethod(btn, "click");
    else QMetaObject::invokeMethod(btn, "clicked");
}

// The object called name: a QObject child, or (items a Repeater made, whose QObject parent is not
// the window) an item anywhere in the visual tree.
static QObject* findObject(QQuickWindow* win, const QString& name) {
    if (auto* o = win->findChild<QObject*>(name)) return o;
    QList<QQuickItem*> stack{win->contentItem()};
    while (!stack.isEmpty()) {
        QQuickItem* it = stack.takeLast();
        if (it->objectName() == name) return it;
        stack.append(it->childItems());
    }
    return nullptr;
}

// The clickmap entry of the button that sends ev with ctx (to target), and its objectName. A
// button of a replicated child has the target pattern "Board[*]" ("Board[3]" at run time); one in
// a list template has context "bound" and the values it sends in its objectName.
static bool findHit(const QJsonArray& clickmap, const QString& ev, const QJsonObject& ctx, const QJsonValue& target,
                    QJsonObject& hit, QString& name) {
    for (auto c : clickmap) {
        auto o = c.toObject();
        if (o["event"].toString() != ev) continue;
        QString t = o["target"].toString();
        name = o["objectName"].toString();
        if (target.isString() && t != target.toString()) {
            if (!t.contains("[*]")) continue;
            QString re = QRegularExpression::escape(t).replace("\\[\\*\\]", "\\[[^\\]]+\\]");
            if (!QRegularExpression("^" + re + "$").match(target.toString()).hasMatch()) continue;
            name.replace(name.indexOf(t), t.size(), target.toString());
        }
        if (o.contains("input")) {
            // a TextField: the step's context gives its new text in the field o["input"]
            QJsonObject rest = ctx, lit = o["context"].toObject();
            rest.remove(o["input"].toString());
            lit.remove(o["input"].toString());
            if (!ctx.contains(o["input"].toString()) || rest != lit) continue;
        } else if (o["context"].isString() && o["context"].toString() == "pointer") {
            // a Canvas: the step gives the pointer position
        } else if (o["context"].isString() && o["context"].toString() == "bound") {
            name += QString::fromUtf8(QJsonDocument(ctx).toJson(QJsonDocument::Compact));
        } else if (o["context"].toObject() != ctx) {
            continue;
        }
        hit = o;
        return true;
    }
    return false;
}

// Live script: press the visible, enabled button that sends ev with ctx.
static bool press(QQuickWindow* win, const QJsonArray& clickmap, const QString& ev, const QJsonObject& ctx, int i,
                  const QJsonValue& target = QJsonValue()) {
    QJsonObject hit;
    QString name;
    if (!findHit(clickmap, ev, ctx, target, hit, name)) {
        std::cerr << "script step " << i << ": no button sends " << ev.toStdString() << "\n";
        return false;
    }
    QObject* btn = findObject(win, name);
    if (!btn || !btn->property("visible").toBool() || !btn->property("enabled").toBool()) {
        std::cerr << "script step " << i << ": button " << name.toStdString() << " is hidden or disabled\n";
        return false;
    }
    activate(btn, hit, ctx);
    return true;
}

static void writeTrace(const QString& path, const Engine& e) {
    QFile out(path);
    out.open(QIODevice::WriteOnly);
    for (auto& s : e.trace()) out.write(QJsonDocument(s).toJson(QJsonDocument::Compact) + "\n");
}

int runApp(int argc, char** argv, Spec spec, std::map<std::string, Adapter> adapters, const QString& qmlUrl,
           std::optional<Simulator> sim) {
    static int appArgc = argc;                  // QGuiApplication keeps a reference to argc
    KEEP(QGuiApplication, app, appArgc, argv);
    QMap<QString, QString> args;
    for (int i = 1; i + 1 < argc; i += 2) args[argv[i]] = argv[i + 1];
    bool replaying = args.contains("--replay");
    bool scripted = args.contains("--live-script");
    KEEP(Engine, engine, std::move(spec));
    KEEP(Bridge, bridge, engine);
    // The simulator (live mode only) outlives main() too: static storage is kept on WebAssembly.
    static std::unique_ptr<Engine> simEngine;
    static std::unique_ptr<Bridge> simBridge;
    static std::unique_ptr<Wiring> wiring;
    std::set<std::string> loopPorts;
    if (sim && !replaying) {
        simEngine = std::make_unique<Engine>(std::move(sim->spec));
        simBridge = std::make_unique<Bridge>(*simEngine);
        loopPorts = sim->ports;
    }
    KEEP(QQmlApplicationEngine, qml);
    qml.rootContext()->setContextProperty("bridge", &bridge);
    qml.rootContext()->setContextProperty("simBridge", simBridge.get());
    qml.load(QUrl(qmlUrl));
    if (qml.rootObjects().isEmpty()) { std::cerr << "QML failed to load\n"; return 2; }
    auto* win = qobject_cast<QQuickWindow*>(qml.rootObjects().first());
    if (!replaying) {
        wiring = std::make_unique<Wiring>(bridge, simBridge.get(), loopPorts, adapters);
        Wiring* w = wiring.get();
        if (scripted) {
            bridge.autoPump = false;
            if (simBridge) simBridge->autoPump = false;
            w->pump();
            QJsonArray clickmap = readJson(args.value("--clickmap")).array();
            QJsonArray simClickmap = readJson(args.value("--sim-clickmap")).array();
            QMap<int, QString> shots;
            for (auto& s : args.value("--shots").split(',', Qt::SkipEmptyParts)) shots[s.section(':', 0, 0).toInt()] = s.section(':', 1);
            QJsonArray script = readJson(args["--live-script"]).array();
            int problems = 0;
            for (int i = 0; i < script.size(); ++i) {
                app.processEvents();
                if (shots.contains(i)) win->grabWindow().save(shots[i]);
                QJsonObject st = script[i].toObject();
                if (st.contains("view")) problems += !press(win, clickmap, st["view"].toString(), st["with"].toObject(), i, st["target"]);
                else if (st.contains("sim")) problems += !press(win, simClickmap, st["sim"].toString(), st["with"].toObject(), i);
                else if (st.contains("advance")) w->advance(st["advance"].toInt());
                w->collect();
                w->pump();
            }
            app.processEvents();
            if (args.contains("--screenshot")) win->grabWindow().save(args["--screenshot"]);
            if (args.contains("--trace-out")) writeTrace(args["--trace-out"], engine);
            if (args.contains("--sim-trace-out") && simEngine) writeTrace(args["--sim-trace-out"], *simEngine);
            problems += int(w->dropped.size());
            std::cout << "live script: " << (problems ? "FAILED" : "played") << "\n";
            return problems ? 1 : 0;
        }
        QTimer::singleShot(0, [w] { w->pump(); });     // the commands of the start step
        KEEP(QElapsedTimer, clock);
        clock.start();
        KEEP(QTimer, timer);
        QObject::connect(&timer, &QTimer::timeout, [w, &clock, last = 0LL]() mutable {
            long long now = clock.elapsed();
            if (now > last) { w->advance(int(now - last)); last = now; }
            w->forgetOldSteps(5000, 200);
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
            QJsonObject hit;
            QString oname;
            // the first button that sends this event (to the step's target), as the Python host
            bool found = findHit(clickmap, ev, ctx, st["target"], hit, oname);
            if (found) {
                btn = findObject(win, oname);
                target = st["target"].isString() ? st["target"] : hit["target"];
            }
            if (btn && btn->property("enabled").toBool()) {
                activate(btn, hit, ctx);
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
