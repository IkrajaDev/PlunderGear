// A horizontal fill bar with a gradient
import QtQuick

Item {
    id: b
    property var t
    property real part: 0      // 0..1
    property color colour: t.accent
    property real scale_: 1
    implicitHeight: 7 * t.k * scale_

    Rectangle { anchors.fill: parent; radius: height / 2; color: Qt.rgba(1, 1, 1, 0.08) }
    Rectangle {
        height: parent.height
        radius: height / 2
        visible: b.part > 0.001
        width: Math.max(height, parent.width * Math.min(1, b.part))
        Behavior on width { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Qt.darker(b.colour, 1.8) }
            GradientStop { position: 1; color: b.colour }
        }
    }
}
