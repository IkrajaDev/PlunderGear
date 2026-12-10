// A small pill: dim label + coloured value
import QtQuick

Rectangle {
    id: ch
    property var t
    property string label
    property string value
    property color colour: t.fg
    property real scale_: 1
    readonly property real k: t.k * scale_
    implicitWidth: row.implicitWidth + 14 * k
    implicitHeight: row.implicitHeight + 7 * k
    radius: height / 2
    color: Qt.rgba(colour.r, colour.g, colour.b, 0.10)
    border.color: Qt.rgba(colour.r, colour.g, colour.b, 0.30)
    border.width: 1
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 5 * ch.k
        Text { visible: ch.label !== ""; text: ch.label; color: ch.t.dim; font.family: ch.t.font
               font.pixelSize: 14 * ch.k; anchors.baseline: v.baseline }
        Text { id: v; text: ch.value; color: ch.colour; font.family: ch.t.font; font.pixelSize: 15.5 * ch.k
               font.weight: Font.DemiBold; font.features: { "tnum": 1 } }
    }
}
