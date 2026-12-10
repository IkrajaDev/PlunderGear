import QtQuick
import QtQuick.Layouts
import "../parts"

// Every fan the kernel can read (user 12-09: for air-cooled machines too): processor fan, pump, radiator,
// case fans, the graphics card's. Compact: the first three as tiles; detailed: all of them, one line each.
Card {
    id: c
    property var d
    property bool detailed
    title: "Fans"
    note: c.detailed && !isNaN(c.d.cpuTemp) ? "processor " + c.t.deg(c.d.cpuTemp) : ""

    Text {
        visible: !c.d.sensRead
        text: "Reading the fans…"
        color: c.t.dim; font.family: c.t.font; font.pixelSize: 15 * c.k
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: c.d.sensRead && c.d.allFans.length === 0
        spacing: 2 * c.k
        Text { text: "No fan speed can be read"; color: c.t.fg; font.family: c.t.font; font.pixelSize: 15 * c.k
               font.weight: Font.DemiBold }
        Text { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: c.t.dim; font.family: c.t.font
               font.pixelSize: 13 * c.k
               text: "The motherboard's sensor chip has no driver loaded (lm-sensors' sensors-detect finds it)." }
    }
    GridLayout {
        Layout.fillWidth: true
        visible: !c.detailed && c.d.allFans.length > 0
        columns: Math.min(3, Math.max(1, c.d.allFans.length))
        uniformCellWidths: true
        columnSpacing: 8 * c.k
        Repeater {
            model: c.d.allFans.slice(0, 3)
            delegate: Tile {
                required property var modelData
                t: c.t; caption: modelData.short; value: modelData.value
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: c.detailed && c.d.allFans.length > 0
        spacing: 7 * c.k
        Repeater {
            model: c.d.allFans
            delegate: RowLayout {
                required property var modelData
                Layout.fillWidth: true
                Text { Layout.fillWidth: true; elide: Text.ElideRight; text: modelData.caption; color: c.t.fg
                       font.family: c.t.font; font.pixelSize: 15 * c.k }
                Text { text: modelData.value; font.family: c.t.font; font.pixelSize: 15 * c.k
                       color: modelData.value === "stopped" ? c.t.dim : c.t.fg
                       font.weight: Font.DemiBold; font.features: { "tnum": 1 } }
            }
        }
    }
}
