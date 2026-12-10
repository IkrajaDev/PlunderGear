// History graph: smoothed line with a fading fill under it; one or two series
import QtQuick

Canvas {
    id: c
    property var t
    property var data1: []
    property var data2: []
    property real maximum: 0       // 0 = from the data
    property color colour: t.accent
    property color colour2: t.accent2
    property int length: 60

    onData1Changed: requestPaint()
    onData2Changed: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    function rgba(s, a) { return Qt.rgba(s.r, s.g, s.b, a) }
    function line(ctx, a, max, s) {
        if (!a || a.length < 2) return
        var step = width / (length - 1)
        var x0 = width - (a.length - 1) * step
        var lw = Math.max(1, 1.6 * c.t.k)
        var y = function (v) { return lw + (height - 2 * lw) * (1 - Math.min(1, Math.max(0, v) / max)) }
        ctx.beginPath()
        ctx.moveTo(x0, y(a[0]))
        for (var i = 1; i < a.length; i++) {
            var xa = x0 + (i - 1) * step, xb = x0 + i * step, xm = (xa + xb) / 2
            ctx.bezierCurveTo(xm, y(a[i - 1]), xm, y(a[i]), xb, y(a[i]))
        }
        ctx.lineWidth = lw
        ctx.strokeStyle = s
        ctx.lineJoin = "round"
        ctx.stroke()
        ctx.lineTo(width, height)
        ctx.lineTo(x0, height)
        ctx.closePath()
        var gr = ctx.createLinearGradient(0, 0, 0, height)
        gr.addColorStop(0, rgba(s, 0.32))
        gr.addColorStop(1, rgba(s, 0))
        ctx.fillStyle = gr
        ctx.fill()
    }
    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        var max = maximum
        if (max <= 0) {
            max = 1
            var all = (data1 || []).concat(data2 || [])
            for (var i = 0; i < all.length; i++) max = Math.max(max, all[i])
            max *= 1.15
        }
        ctx.strokeStyle = Qt.rgba(1, 1, 1, 0.05)
        ctx.lineWidth = 1
        for (var j = 1; j < 4; j++) {
            var gy = Math.round(height * j / 4) + 0.5
            ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(width, gy); ctx.stroke()
        }
        line(ctx, data2, max, colour2)
        line(ctx, data1, max, colour)
    }
}
