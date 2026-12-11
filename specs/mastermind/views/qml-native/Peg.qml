// A hand-written peg, standing in for a component of a QML design system. It replaces the
// user-defined view component Peg (../components/peg.vc.json) when the app is generated with
//   python3 -m rcm gen-qml specs/mastermind/mastermind.yaml neutral OUT --native specs/mastermind/views/qml-native/map.json
// Its interface is the definition's: one property per input (colour, size); Peg has no events.
import QtQuick

Rectangle {
    id: peg
    property string colour: "white"
    property real size: 22
    readonly property color base: ({"red": "#e5484d", "green": "#3dbb6b", "blue": "#3e7bfa",
                                    "yellow": "#f5c84c", "white": "#ffffff", "black": "#1a1a1a"})[colour]
                                  || (colour.startsWith("#") ? colour : "#cccccc")
    implicitWidth: size
    implicitHeight: size
    radius: size / 2
    border.color: "#3a2a42"
    border.width: 1.5
    gradient: Gradient {
        GradientStop { position: 0.0; color: Qt.lighter(peg.base, 1.45) }
        GradientStop { position: 1.0; color: peg.base }
    }
}
