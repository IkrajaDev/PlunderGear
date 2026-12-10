import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    title: "Cooling"
    note: c.detailed && !isNaN(c.d.cpuTemp) ? "processor " + c.t.deg(c.d.cpuTemp) : ""

    Text {
        visible: !c.d.sensRead
        text: "Reading the cooler…"
        color: c.t.dim; font.family: c.t.font; font.pixelSize: 15 * c.k
    }
    // the liquid cooler is gone (or the kernel can't read it any more): said, not an empty card (user 12-09)
    ColumnLayout {
        Layout.fillWidth: true
        visible: c.d.sensRead && c.d.cooling.length === 0
        spacing: 2 * c.k
        Text { text: "No liquid cooler found"; color: c.t.fg; font.family: c.t.font; font.pixelSize: 15 * c.k
               font.weight: Font.DemiBold }
        Text { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: c.t.dim; font.family: c.t.font
               font.pixelSize: 13 * c.k
               text: "Double-click to open PlunderGear - Desktop › Widgets takes this one off. The Fans widget shows every fan." }
    }
    // coolant, pump, radiator fans (and flow) - the liquid cooler
    GridLayout {
        Layout.fillWidth: true
        visible: c.d.cooling.length > 0
        columns: Math.min(3, Math.max(1, c.d.cooling.length))
        uniformCellWidths: true
        columnSpacing: 8 * c.k
        rowSpacing: 8 * c.k
        Repeater {
            model: c.d.cooling
            delegate: Tile {
                required property var modelData
                t: c.t; caption: c.detailed ? modelData.caption : (modelData.short || modelData.caption); value: modelData.value
                colour: isNaN(modelData.temp) ? c.t.fg : c.t.level(modelData.temp, 35, 40)
            }
        }
    }
    // detailed: every other fan that turns
    ColumnLayout {
        Layout.fillWidth: true
        visible: c.detailed && c.d.fans.length > 0
        spacing: 6 * c.k
        Text { text: "OTHER FANS"; color: c.t.dim; font.family: c.t.font; font.pixelSize: 13.5 * c.k; font.letterSpacing: 1.2 * c.k }
        Repeater {
            model: c.d.fans
            delegate: RowLayout {
                required property var modelData
                Layout.fillWidth: true
                Text { Layout.fillWidth: true; elide: Text.ElideRight; text: modelData.caption; color: c.t.fg
                       font.family: c.t.font; font.pixelSize: 15 * c.k }
                Text { text: modelData.value; color: c.t.fg; font.family: c.t.font; font.pixelSize: 15 * c.k
                       font.weight: Font.DemiBold; font.features: { "tnum": 1 } }
            }
        }
    }
}
