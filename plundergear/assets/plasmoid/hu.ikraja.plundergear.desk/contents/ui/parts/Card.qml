// A glass card: dark see-through background, a glow line on top, a small spaced capital title (right: a dim note)
import QtQuick
import QtQuick.Layouts

Item {
    id: card
    property var t
    property string title
    property string note
    default property alias content: inner.data
    readonly property real k: t.k
    readonly property real pad: 16 * k

    Layout.fillWidth: true
    implicitHeight: head.height + inner.implicitHeight + pad * 1.9

    Rectangle {
        anchors.fill: parent
        radius: 18 * card.k
        color: Qt.rgba(0.035, 0.04, 0.065, 0.68)
        border.color: Qt.rgba(1, 1, 1, 0.07)
        border.width: 1
        Rectangle {
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 1 }
            height: parent.height * 0.5
            radius: parent.radius
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(card.t.accent.r, card.t.accent.g, card.t.accent.b, 0.07) }
                GradientStop { position: 1; color: "transparent" }
            }
        }
    }
    Rectangle {
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        width: parent.width * 0.7
        height: Math.max(1, 2 * card.k)
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 0.5; color: card.t.accent }
            GradientStop { position: 1; color: "transparent" }
        }
    }
    Item {
        id: head
        visible: card.title !== ""
        anchors { left: parent.left; right: parent.right; top: parent.top
                  leftMargin: card.pad; rightMargin: card.pad; topMargin: card.pad * 0.9 }
        height: visible ? titleText.implicitHeight : 0
        Text {
            id: titleText
            text: card.title.toUpperCase()
            color: card.t.accent
            font.family: card.t.font
            font.pixelSize: 14.5 * card.k
            font.weight: Font.DemiBold
            font.letterSpacing: 2.2 * card.k
        }
        Text {
            anchors { right: parent.right; left: titleText.right; leftMargin: 10 * card.k; baseline: titleText.baseline }
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideRight
            text: card.note
            color: card.t.dim
            font.family: card.t.font
            font.pixelSize: 14.5 * card.k
        }
    }
    ColumnLayout {
        id: inner
        anchors { left: parent.left; right: parent.right; top: head.bottom
                  leftMargin: card.pad; rightMargin: card.pad; topMargin: card.pad * 0.7 }
        spacing: 10 * card.k
    }
}
