// A 270° arc gauge: faint track, glowing value arc, the number in the middle, a caption under it
import QtQuick
import QtQuick.Shapes

Item {
    id: g
    property var t
    property real value: 0          // 0..100
    property color colour: t.accent
    property string caption
    property real scale_: 1
    readonly property real k: t.k * scale_
    property real thick: 8 * k
    implicitWidth: 104 * k
    implicitHeight: 104 * k + 12 * k

    property real _v: Math.max(0, Math.min(100, isNaN(value) ? 0 : value))
    Behavior on _v { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
    readonly property real _r: (width - thick * 2.2) / 2

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Qt.rgba(1, 1, 1, 0.08); strokeWidth: g.thick
            fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathAngleArc { centerX: g.width / 2; centerY: g.width / 2; radiusX: g._r; radiusY: g._r
                           startAngle: 135; sweepAngle: 270 }
        }
        ShapePath {
            strokeColor: Qt.rgba(g.colour.r, g.colour.g, g.colour.b, 0.16); strokeWidth: g.thick * 2.2
            fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathAngleArc { centerX: g.width / 2; centerY: g.width / 2; radiusX: g._r; radiusY: g._r
                           startAngle: 135; sweepAngle: Math.max(0.5, 270 * g._v / 100) }
        }
        ShapePath {
            strokeColor: g.colour; strokeWidth: g.thick
            fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathAngleArc { centerX: g.width / 2; centerY: g.width / 2; radiusX: g._r; radiusY: g._r
                           startAngle: 135; sweepAngle: Math.max(0.5, 270 * g._v / 100) }
        }
    }
    Row {
        anchors.horizontalCenter: parent.horizontalCenter
        y: (g.width - height) / 2 - 2 * g.k
        Text {
            id: num
            text: isNaN(g.value) ? "–" : Math.round(g.value)
            color: "#f4f6fa"
            font.family: g.t.font
            font.pixelSize: 27 * g.k
            font.weight: Font.Light
            font.features: { "tnum": 1 }
        }
        Text {
            text: "%"
            color: g.t.dim
            font.family: g.t.font
            font.pixelSize: 15 * g.k
            anchors.baseline: num.baseline
        }
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        text: g.caption
        color: g.t.dim
        font.family: g.t.font
        font.pixelSize: 12 * g.k
        font.letterSpacing: 1.5 * g.k
    }
}
