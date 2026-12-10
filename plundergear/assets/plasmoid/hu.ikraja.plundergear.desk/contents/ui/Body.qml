// The card the widget shows, at its size (the desktop widget and the preview both use this)
import QtQuick
import QtQuick.Layouts
import "cards"

ColumnLayout {
    id: body
    property var t
    property var d
    property string card: "cpu"
    property bool detailed: true
    spacing: 0
    readonly property string url: ({ cpu: "cards/Cpu.qml", cooling: "cards/Cooling.qml", gpu: "cards/Gpu.qml",
                                     memory: "cards/Memory.qml", network: "cards/Network.qml", drives: "cards/Drives.qml",
                                     programs: "cards/Programs.qml", space: "cards/Space.qml",
                                     fans: "cards/Fans.qml" })[card] || "cards/Cpu.qml"
    function load() {
        if (t && d) loader.setSource(url, { t: body.t, d: body.d, detailed: body.detailed })
    }
    onUrlChanged: load()
    onDetailedChanged: load()
    onTChanged: load()
    onDChanged: load()
    Component.onCompleted: load()
    Loader { id: loader; Layout.fillWidth: true }
}
