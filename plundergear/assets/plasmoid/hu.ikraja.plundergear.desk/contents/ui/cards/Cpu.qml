import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    title: "Processor"
    note: d.cpuName.replace(/\(R\)|\(TM\)/g, "").replace(/\s+\d+-Core.*$/i, "").replace(/\s+Processor.*$/i, "").trim()

    // compact: the load and the temperature
    RowLayout {
        visible: !c.detailed
        spacing: 10 * c.k
        Readout { t: c.t; caption: "LOAD"; value: c.t.pct(c.d.cpuLoad); scale_: 1.35; Layout.fillWidth: true }
        Chip { t: c.t; value: c.t.deg(c.d.cpuTemp); colour: c.t.level(c.d.cpuTemp, 70, 85); scale_: 1.1 }
    }
    // detailed: ring, temperatures, clock, every thread, the last two minutes
    RowLayout {
        visible: c.detailed
        spacing: 14 * c.k
        Ring { t: c.t; value: c.d.cpuLoad; caption: "LOAD" }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 8 * c.k
            Flow {
                Layout.fillWidth: true
                spacing: 6 * c.k
                Chip { t: c.t; value: c.t.deg(c.d.cpuTemp); colour: c.t.level(c.d.cpuTemp, 70, 85) }
                Chip { t: c.t; label: "max"; value: c.t.deg(c.d.cpuTempMax); colour: c.t.level(c.d.cpuTempMax, 75, 88)
                       visible: !isNaN(c.d.cpuTempMax) && c.d.cpuTempMax > 0 }
                Chip { t: c.t; value: c.t.ghz(c.d.cpuMhz); visible: !isNaN(c.d.cpuMhz) }
                Chip { t: c.t; label: "threads"; value: String(c.d.threads); visible: c.d.threads > 0 }
            }
            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: 38 * c.k
                visible: c.d.threadLoads.length > 0
                Row {
                    id: bars
                    anchors.fill: parent
                    spacing: (c.d.threadLoads.length > 24 ? 1.5 : 3) * c.k
                    readonly property int n: Math.max(1, c.d.threadLoads.length)
                    Repeater {
                        model: c.d.threadLoads
                        delegate: Item {
                            required property var modelData
                            width: (bars.width - bars.spacing * (bars.n - 1)) / bars.n
                            height: bars.height
                            Rectangle { anchors.fill: parent; radius: Math.min(width / 2, 3 * c.k); color: Qt.rgba(1, 1, 1, 0.07) }
                            Rectangle {
                                anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                                radius: Math.min(width / 2, 3 * c.k)
                                height: Math.max(radius * 2, parent.height * Math.min(1, modelData / 100))
                                Behavior on height { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
                                gradient: Gradient {
                                    GradientStop { position: 0; color: c.t.accent2 }
                                    GradientStop { position: 1; color: Qt.darker(c.t.accent, 1.7) }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    Graph {
        visible: c.detailed
        Layout.fillWidth: true
        Layout.preferredHeight: 34 * c.k
        t: c.t; maximum: 100; data1: c.d.cpuHist
    }
}
