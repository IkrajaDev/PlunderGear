// A small coloured caption over a big number
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: s
    property var t
    property string caption
    property string value
    property color colour: t.accent
    property real scale_: 1
    spacing: 0
    Text { Layout.fillWidth: true; text: s.caption; color: s.colour; font.family: s.t.font
           font.pixelSize: 14 * s.t.k; font.letterSpacing: 1.5 * s.t.k; font.weight: Font.DemiBold }
    Text { Layout.fillWidth: true; text: s.value; color: s.t.fg; font.family: s.t.font
           font.pixelSize: 22 * s.t.k * s.scale_; font.weight: Font.Light; font.features: { "tnum": 1 } }
}
