import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    title: "Disk space"
    function name(where) {
        if (where === "/") return "System"
        if (where === "/home") return "Home folder"
        var n = where.split("/").pop()
        if (/^(hdd|ssd|nvme)$/i.test(n)) return n.toUpperCase()
        return n.charAt(0).toUpperCase() + n.slice(1)
    }

    Repeater {
        model: c.d.mounts
        delegate: ColumnLayout {
            id: row
            required property var modelData
            readonly property real part: modelData.size > 0 ? modelData.used / modelData.size : 0
            Layout.fillWidth: true
            Layout.bottomMargin: (c.detailed ? 4 : 0) * c.k
            spacing: 5 * c.k
            RowLayout {
                Layout.fillWidth: true
                spacing: 7 * c.k
                Text { text: c.name(row.modelData.where); color: c.t.fg; font.family: c.t.font
                       font.pixelSize: 16.5 * c.k; font.weight: Font.DemiBold }
                Text { Layout.fillWidth: true; elide: Text.ElideRight; visible: c.detailed
                       text: (row.modelData.spinning ? "HDD · " : "SSD · ") + row.modelData.model.replace(/\bSSD\s+/, "")
                       color: c.t.dim; font.family: c.t.font; font.pixelSize: 14 * c.k }
                Item { Layout.fillWidth: true; visible: !c.detailed }
                Text { visible: !c.detailed; text: c.t.size(row.modelData.size - row.modelData.used) + " free"
                       color: c.t.dim; font.family: c.t.font; font.pixelSize: 14.5 * c.k; font.features: { "tnum": 1 } }
                Chip { t: c.t; scale_: 0.9; visible: c.detailed && !isNaN(row.modelData.temp); value: c.t.deg(row.modelData.temp)
                       colour: c.t.level(row.modelData.temp, row.modelData.spinning ? 45 : 55, row.modelData.spinning ? 55 : 70) }
            }
            Bar { Layout.fillWidth: true; t: c.t; part: row.part
                  colour: row.part < 0.8 ? c.t.accent : (row.part < 0.92 ? c.t.warm : c.t.hot) }
            RowLayout {
                Layout.fillWidth: true
                visible: c.detailed
                Text { text: c.t.size(row.modelData.used) + " used  ·  " + Math.round(row.part * 100) + "%"
                       color: c.t.fg; font.family: c.t.font; font.pixelSize: 14.5 * c.k; font.features: { "tnum": 1 } }
                Item { Layout.fillWidth: true }
                Text { text: c.t.size(row.modelData.size - row.modelData.used) + " free of " + c.t.size(row.modelData.size)
                       color: c.t.dim; font.family: c.t.font; font.pixelSize: 14.5 * c.k; font.features: { "tnum": 1 } }
            }
        }
    }
}
