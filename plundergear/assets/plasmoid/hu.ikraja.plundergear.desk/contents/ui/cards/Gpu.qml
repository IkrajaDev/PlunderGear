import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    title: "Graphics"
    note: c.d.gpuName
    readonly property string fan: isNaN(c.d.gpuFanRpm) ? "" : c.d.gpuFanRpm <= 0 ? "stopped"
                                  : !isNaN(c.d.gpuFanPct) ? c.d.gpuFanPct + "%" : Math.round(c.d.gpuFanRpm) + " RPM"

    RowLayout {
        visible: !c.detailed
        spacing: 10 * c.k
        Readout { t: c.t; caption: "LOAD"; value: c.t.pct(c.d.gpuLoad); scale_: 1.35; Layout.fillWidth: true }
        Chip { t: c.t; value: c.t.deg(c.d.gpuTemp); colour: c.t.level(c.d.gpuTemp, 70, 85); scale_: 1.1 }
    }
    RowLayout {
        visible: c.detailed
        spacing: 14 * c.k
        Ring { t: c.t; value: c.d.gpuLoad; caption: "LOAD" }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 8 * c.k
            Flow {
                Layout.fillWidth: true
                spacing: 6 * c.k
                Chip { t: c.t; value: c.t.deg(c.d.gpuTemp); colour: c.t.level(c.d.gpuTemp, 70, 85) }
                Chip { t: c.t; label: "hotspot"; value: c.t.deg(c.d.gpuHot); colour: c.t.level(c.d.gpuHot, 85, 100)
                       visible: !isNaN(c.d.gpuHot) && c.d.gpuHot > 0 }
                Chip { t: c.t; label: "memory"; value: c.t.deg(c.d.gpuMemTemp); colour: c.t.level(c.d.gpuMemTemp, 85, 100)
                       visible: !isNaN(c.d.gpuMemTemp) && c.d.gpuMemTemp > 0 }
                Chip { t: c.t; value: Math.round(c.d.gpuWatts) + " W"; visible: !isNaN(c.d.gpuWatts) && c.d.gpuWatts > 0 }
                Chip { t: c.t; value: c.t.ghz(c.d.gpuMhz); visible: !isNaN(c.d.gpuMhz) && c.d.gpuMhz > 0 }
                Chip { t: c.t; label: "fan"; value: c.fan; visible: c.fan !== "" }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 5 * c.k
                visible: !isNaN(c.d.vramTotal) && c.d.vramTotal > 0
                RowLayout {
                    Layout.fillWidth: true
                    Text { text: "VRAM"; color: c.t.dim; font.family: c.t.font; font.pixelSize: 14.5 * c.k; font.letterSpacing: 1.2 * c.k }
                    Item { Layout.fillWidth: true }
                    Text { text: c.t.gb(c.d.vramUsed) + " / " + c.t.gb(c.d.vramTotal, 0); color: c.t.fg
                           font.family: c.t.font; font.pixelSize: 15.5 * c.k; font.features: { "tnum": 1 } }
                }
                Bar { Layout.fillWidth: true; t: c.t; part: (c.d.vramUsed || 0) / Math.max(1, c.d.vramTotal || 1) }
            }
        }
    }
    Graph {
        visible: c.detailed
        Layout.fillWidth: true
        Layout.preferredHeight: 34 * c.k
        t: c.t; maximum: 100; data1: c.d.gpuHist
    }
}
