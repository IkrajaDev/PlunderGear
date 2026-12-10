// Colours, font, size and the number formats every card uses (the desktop widget and the preview both make one)
import QtQuick

QtObject {
    property color accent: "#22d3ac"
    readonly property color accent2: Qt.hsla(accent.hslHue, accent.hslSaturation * 0.6, 0.82, 1)
    readonly property color fg: "#eef1f6"
    readonly property color dim: "#8e97a8"
    readonly property color good: "#3df58a"
    readonly property color warm: "#ffc04d"
    readonly property color hot: "#ff4d6d"
    property string font: ""
    property real k: 1

    function level(v, okBelow, warmBelow) {
        if (v === undefined || v === null || isNaN(v)) return dim
        return v < okBelow ? good : (v < warmBelow ? warm : hot)
    }
    function deg(v) { return v === undefined || isNaN(v) || v <= 0 ? "–" : Math.round(v) + "°C" }
    function gb(b, dec) { return isNaN(b) ? "–" : (b / 1073741824).toFixed(dec === undefined ? 1 : dec) + " GB" }
    function size(b) {
        if (b === undefined || isNaN(b)) return "–"
        if (b >= 1099511627776) return (b / 1099511627776).toFixed(2) + " TB"
        if (b >= 1073741824) return (b / 1073741824).toFixed(1) + " GB"
        if (b >= 1048576) return (b / 1048576).toFixed(0) + " MB"
        return (b / 1024).toFixed(0) + " KB"
    }
    function speed(b) {
        if (b === undefined || isNaN(b)) return "–"
        if (b >= 1048576) return (b / 1048576).toFixed(b >= 104857600 ? 0 : 1) + " MB/s"
        if (b >= 1024) return (b / 1024).toFixed(0) + " KB/s"
        return Math.round(b) + " B/s"
    }
    function ghz(mhz) {
        if (mhz === undefined || isNaN(mhz) || mhz <= 0) return "–"
        return mhz >= 1000 ? (mhz / 1000).toFixed(2) + " GHz" : Math.round(mhz) + " MHz"
    }
    function pct(v) { return v === undefined || isNaN(v) ? "–" : Math.round(v) + "%" }
}
