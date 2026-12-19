#!/bin/sh
# Regenerate every generated file from the specs: view contracts, expanded views and all apps.
# Run from the repository root: sh tools/regen.sh
set -e
for s in mastermind/mastermind hmi/hmi hmi/sim blackjack/blackjack watch/watch watch/sim kitchen/kitchen kitchen/timer image/image image/sim editor/editor editor/sim drawing/drawing mail/mail mail/sim platformer/platformer platformer/enemy; do
    python3 -m rcm contract specs/$s.yaml
done
python3 -m rcm expand specs/mastermind/mastermind.yaml neutral specs/mastermind/views/neutral.expanded.json
python3 -m rcm expand specs/blackjack/blackjack.yaml neutral specs/blackjack/views/neutral.expanded.json
python3 -m rcm expand specs/watch/watch.yaml neutral specs/watch/views/neutral.expanded.json
python3 -m rcm expand specs/kitchen/kitchen.yaml neutral specs/kitchen/views/neutral.expanded.json
python3 -m rcm expand specs/drawing/drawing.yaml neutral specs/drawing/views/neutral.expanded.json
python3 -m rcm expand specs/mail/mail.yaml neutral specs/mail/views/neutral.expanded.json
python3 -m rcm expand specs/platformer/platformer.yaml neutral specs/platformer/views/neutral.expanded.json
python3 -m rcm expand specs/image/image.yaml neutral specs/image/views/neutral.expanded.json
for app in mastermind blackjack kitchen drawing platformer; do
    python3 -m rcm gen-qml  specs/$app/$app.yaml neutral apps/$app-qml
    python3 -m rcm gen-cpp  specs/$app/$app.yaml neutral apps/$app-cpp
    python3 -m rcm gen-egui specs/$app/$app.yaml neutral apps/$app-egui
done
python3 -m rcm gen-qml  specs/hmi/hmi.yaml neutral apps/hmi-qml  --sim specs/hmi/sim.yaml
python3 -m rcm gen-cpp  specs/hmi/hmi.yaml neutral apps/hmi-cpp  --sim specs/hmi/sim.yaml
python3 -m rcm gen-egui specs/hmi/hmi.yaml neutral apps/hmi-egui --sim specs/hmi/sim.yaml
for gen in qml cpp egui; do
    python3 -m rcm gen-$gen specs/watch/watch.yaml neutral apps/watch-$gen --sim specs/watch/sim.yaml
done
for gen in qml cpp egui; do
    python3 -m rcm gen-$gen specs/editor/editor.yaml neutral apps/editor-$gen --sim specs/editor/sim.yaml
done
for gen in qml cpp egui; do
    python3 -m rcm gen-$gen specs/mail/mail.yaml neutral apps/mail-$gen --sim specs/mail/sim.yaml
done
for gen in qml cpp egui; do
    python3 -m rcm gen-$gen specs/image/image.yaml neutral apps/image-$gen --sim specs/image/sim.yaml
done
python3 -m rcm gen-qml  specs/mastermind/mastermind.yaml neutral apps/mastermind-qml-native --native specs/mastermind/views/qml-native/map.json
# replay frames for the Views tab of the explainer (content/view-previews.json)
python3 -m rcm preview specs/mastermind/mastermind.yaml specs/mastermind/scripts/win.yaml specs/mastermind/views/preview-win.json
python3 -m rcm preview specs/mastermind/mastermind.yaml specs/mastermind/scripts/lose.yaml specs/mastermind/views/preview-lose.json
python3 -m rcm preview specs/blackjack/blackjack.yaml specs/blackjack/scripts/split.yaml specs/blackjack/views/preview-split.json
python3 -m rcm preview specs/blackjack/blackjack.yaml specs/blackjack/scripts/dealer-busts.yaml specs/blackjack/views/preview-dealer-busts.json
python3 -m rcm preview specs/watch/watch.yaml specs/watch/scripts/set-time.yaml specs/watch/views/preview-set-time.json
python3 -m rcm preview specs/watch/watch.yaml specs/watch/scripts/both-alarms.yaml specs/watch/views/preview-both-alarms.json
# model views (viz/*.html) and the graphs the explainer draws its statecharts from (content/graphs/*.json)
python3 -m rcm viz-all specs viz --graphs content/graphs
