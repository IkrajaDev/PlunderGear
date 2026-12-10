import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    title: "Busiest programs"
    readonly property int cores: Math.max(1, c.d.threads || 1)

    Text {
        visible: c.d.programs.length === 0
        text: "Looking…"
        color: c.t.dim; font.family: c.t.font; font.pixelSize: 15 * c.k
    }
    Repeater {
        model: c.d.programs
        delegate: RowLayout {
            required property var modelData
            Layout.fillWidth: true
            spacing: 10 * c.k
            readonly property real share: modelData.cpu / c.cores
            Text { Layout.preferredWidth: (c.detailed ? 130 : 150) * c.k; Layout.fillWidth: !c.detailed
                   elide: Text.ElideRight; text: modelData.name; color: c.t.fg; font.family: c.t.font; font.pixelSize: 15.5 * c.k }
            Bar { visible: c.detailed; Layout.fillWidth: true; t: c.t; scale_: 0.8; part: parent.share / 100 }
            Text { Layout.preferredWidth: 46 * c.k; horizontalAlignment: Text.AlignRight
                   text: (parent.share < 10 ? parent.share.toFixed(1) : Math.round(parent.share)) + "%"
                   color: c.t.fg; font.family: c.t.font; font.pixelSize: 15.5 * c.k; font.features: { "tnum": 1 } }
            Text { visible: c.detailed; Layout.preferredWidth: 66 * c.k; horizontalAlignment: Text.AlignRight
                   text: c.t.size(modelData.mem); color: c.t.dim; font.family: c.t.font; font.pixelSize: 15 * c.k
                   font.features: { "tnum": 1 } }
        }
    }
}
