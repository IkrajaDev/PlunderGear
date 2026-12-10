import QtQuick
import QtQuick.Layouts
import "../parts"

Card {
    id: c
    property var d
    property bool detailed
    title: "Drives"
    note: !c.detailed ? (isNaN(c.hottest) ? "" : "hottest " + c.t.deg(c.hottest))
          : c.d.drives.length > 0 ? c.d.drives.length + (c.d.drives.length === 1 ? " drive" : " drives") : ""
    readonly property real hottest: {
        var h = NaN
        for (var i = 0; i < c.d.drives.length; i++)
            if (!isNaN(c.d.drives[i].temp) && (isNaN(h) || c.d.drives[i].temp > h)) h = c.d.drives[i].temp
        return h
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 10 * c.k
        Readout { Layout.fillWidth: true; Layout.preferredWidth: 1; t: c.t; caption: "READ"; value: c.t.speed(c.d.diskRead) }
        Readout { Layout.fillWidth: true; Layout.preferredWidth: 1; t: c.t; caption: "WRITE"; value: c.t.speed(c.d.diskWrite)
                  colour: c.t.accent2 }
    }
    Graph {
        visible: c.detailed
        Layout.fillWidth: true
        Layout.preferredHeight: 44 * c.k
        t: c.t; data1: c.d.readHist; data2: c.d.writeHist
    }
    // detailed: every drive with its kind, size and temperature
    Repeater {
        model: c.detailed ? c.d.drives : []
        delegate: RowLayout {
            required property var modelData
            Layout.fillWidth: true
            spacing: 8 * c.k
            Text { text: modelData.spinning ? "HDD" : modelData.dev.indexOf("nvme") === 0 ? "NVMe" : "SSD"
                   color: c.t.accent; font.family: c.t.font; font.pixelSize: 13 * c.k; font.weight: Font.DemiBold
                   font.letterSpacing: 1 * c.k; Layout.preferredWidth: 40 * c.k }
            Text { Layout.fillWidth: true; elide: Text.ElideRight; text: modelData.model; color: c.t.fg
                   font.family: c.t.font; font.pixelSize: 15 * c.k }
            Text { text: c.t.size(modelData.size); color: c.t.dim; font.family: c.t.font; font.pixelSize: 14 * c.k }
            Chip { t: c.t; scale_: 0.9; value: isNaN(modelData.temp) ? "–" : c.t.deg(modelData.temp)
                   colour: isNaN(modelData.temp) ? c.t.dim : c.t.level(modelData.temp, modelData.spinning ? 45 : 55, modelData.spinning ? 55 : 70) }
        }
    }
}
