// A boxed number with a caption under it (cooling: coolant, pump, fans)
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: tile
    property var t
    property string caption
    property string value
    property color colour: t.fg
    Layout.fillWidth: true
    implicitHeight: col.implicitHeight + 14 * t.k
    radius: 10 * t.k
    color: Qt.rgba(1, 1, 1, 0.04)
    border.color: Qt.rgba(1, 1, 1, 0.05)
    Column {
        id: col
        anchors.centerIn: parent
        width: parent.width - 8 * tile.t.k
        spacing: 1 * tile.t.k
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: tile.value; color: tile.colour
               font.family: tile.t.font; font.pixelSize: 16.5 * tile.t.k; font.weight: Font.DemiBold
               font.features: { "tnum": 1 } }
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight
               text: tile.caption; color: tile.t.dim; font.family: tile.t.font; font.pixelSize: 13 * tile.t.k }
    }
}
