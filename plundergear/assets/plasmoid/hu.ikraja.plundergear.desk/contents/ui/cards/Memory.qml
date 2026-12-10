import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    readonly property real part: (c.d.memUsed || 0) / Math.max(1, c.d.memTotal || 1)
    title: "Memory"
    note: isNaN(c.d.memTotal) ? "" : c.t.gb(c.d.memTotal, 0) + " RAM"

    ColumnLayout {
        visible: !c.detailed
        Layout.fillWidth: true
        spacing: 6 * c.k
        RowLayout {
            Layout.fillWidth: true
            Readout { t: c.t; caption: "USED"; value: c.t.gb(c.d.memUsed); scale_: 1.35; Layout.fillWidth: true }
            Text { text: Math.round(c.part * 100) + "%"; color: c.t.fg; font.family: c.t.font
                   font.pixelSize: 22 * c.k; font.weight: Font.Light; Layout.alignment: Qt.AlignBottom }
        }
        Bar { Layout.fillWidth: true; t: c.t; part: c.part; colour: c.part < 0.85 ? c.t.accent : c.t.warm }
    }
    RowLayout {
        visible: c.detailed
        spacing: 14 * c.k
        Ring { t: c.t; value: c.part * 100; caption: "USED" }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 8 * c.k
            Row {
                Text { id: big; text: isNaN(c.d.memUsed) ? "–" : (c.d.memUsed / 1073741824).toFixed(1); color: c.t.fg
                       font.family: c.t.font; font.pixelSize: 26 * c.k; font.weight: Font.Light; font.features: { "tnum": 1 } }
                Text { anchors.baseline: big.baseline; text: " / " + c.t.gb(c.d.memTotal); color: c.t.dim
                       font.family: c.t.font; font.pixelSize: 16 * c.k }
            }
            Flow {
                Layout.fillWidth: true
                spacing: 6 * c.k
                Chip { t: c.t; label: "programs"; value: c.t.gb(c.d.memApps); visible: !isNaN(c.d.memApps) }
                Chip { t: c.t; label: "cache"; value: c.t.gb(c.d.memCache); visible: !isNaN(c.d.memCache) }
                Repeater {
                    model: c.d.moduleTemps
                    delegate: Chip { required property var modelData; required property int index
                        t: c.t; label: "module " + (index + 1); value: c.t.deg(modelData); colour: c.t.level(modelData, 50, 65) }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 5 * c.k
                visible: (c.d.swapTotal || 0) > 0
                RowLayout {
                    Layout.fillWidth: true
                    Text { text: "SWAP"; color: c.t.dim; font.family: c.t.font; font.pixelSize: 14.5 * c.k; font.letterSpacing: 1.2 * c.k }
                    Item { Layout.fillWidth: true }
                    Text { text: c.t.gb(c.d.swapUsed) + " / " + c.t.gb(c.d.swapTotal); color: c.t.fg
                           font.family: c.t.font; font.pixelSize: 15.5 * c.k; font.features: { "tnum": 1 } }
                }
                Bar { Layout.fillWidth: true; t: c.t; colour: c.t.accent2; part: (c.d.swapUsed || 0) / Math.max(1, c.d.swapTotal || 1) }
            }
        }
    }
    Graph {
        visible: c.detailed
        Layout.fillWidth: true
        Layout.preferredHeight: 34 * c.k
        t: c.t; maximum: 100; data1: c.d.memHist
    }
}
