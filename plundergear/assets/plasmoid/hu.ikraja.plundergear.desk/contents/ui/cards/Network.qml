import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    title: "Network"
    note: c.d.netDev ? c.d.netDev + (c.d.netType === "wifi" ? " · Wi-Fi" : c.d.netType === "ethernet" ? " · wired" : "") : ""
    readonly property color stateColour: c.d.netState === "full" ? c.t.good
                                         : c.d.netState === "" ? c.t.dim : c.d.netState === "none" ? c.t.hot : c.t.warm

    RowLayout {
        Layout.fillWidth: true
        spacing: 8 * c.k
        visible: c.detailed
        Item {
            implicitWidth: 16 * c.k; implicitHeight: 16 * c.k
            Rectangle { anchors.centerIn: parent; width: parent.width; height: width; radius: width / 2; color: c.stateColour; opacity: 0.22 }
            Rectangle { anchors.centerIn: parent; width: parent.width * 0.5; height: width; radius: width / 2; color: c.stateColour }
        }
        Text {
            text: c.d.netState === "full" ? "Online" : c.d.netState === "limited" ? "Limited"
                : c.d.netState === "portal" ? "Sign-in needed" : c.d.netState === "none" ? "No internet" : "…"
            color: c.t.fg; font.family: c.t.font; font.pixelSize: 17.5 * c.k; font.weight: Font.DemiBold
        }
        Item { Layout.fillWidth: true }
        Chip { t: c.t; label: "ping"; visible: !isNaN(c.d.ping)
               value: isNaN(c.d.ping) ? "" : (c.d.ping < 10 ? c.d.ping.toFixed(1) : Math.round(c.d.ping)) + " ms"
               colour: c.t.level(c.d.ping, 30, 80) }
        Chip { t: c.t; label: "signal"; visible: c.d.netType === "wifi" && !isNaN(c.d.wifiSignal); value: Math.round(c.d.wifiSignal || 0) + "%" }
    }
    Text {
        Layout.fillWidth: true
        visible: c.detailed && text !== ""
        elide: Text.ElideRight
        text: [c.d.netName, c.d.ip].filter(function (x) { return x !== "" }).join("  ·  ")
        color: c.t.dim; font.family: c.t.font; font.pixelSize: 15 * c.k
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 10 * c.k
        Readout { Layout.fillWidth: true; Layout.preferredWidth: 1; t: c.t; caption: "↓ DOWNLOAD"; value: c.t.speed(c.d.down) }
        Readout { Layout.fillWidth: true; Layout.preferredWidth: 1; t: c.t; caption: "↑ UPLOAD"; value: c.t.speed(c.d.up)
                  colour: c.t.accent2 }
    }
    Graph {
        visible: c.detailed
        Layout.fillWidth: true
        Layout.preferredHeight: 56 * c.k
        t: c.t; data1: c.d.downHist; data2: c.d.upHist
    }
    Text {
        visible: c.detailed && !isNaN(c.d.totalDown)
        text: "Since start-up:  ↓ " + c.t.size(c.d.totalDown) + "   ↑ " + c.t.size(c.d.totalUp)
        color: c.t.dim; font.family: c.t.font; font.pixelSize: 14.5 * c.k; font.features: { "tnum": 1 }
    }
}
