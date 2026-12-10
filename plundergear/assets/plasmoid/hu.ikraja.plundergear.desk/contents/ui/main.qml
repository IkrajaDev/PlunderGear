// PlunderGear Monitor: one of PlunderGear's Right now cards on the desktop, compact or detailed.
// PlunderGear writes which card (and which graphics card) into the widget's settings when it puts it out.
// Everything scales with the widget's width; when the widget is lower than its content, with its height.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root
    preferredRepresentation: fullRepresentation
    Plasmoid.backgroundHints: PlasmaCore.Types.NoBackground

    readonly property string card: Plasmoid.configuration.card || "cpu"
    readonly property bool detailed: Plasmoid.configuration.style !== "compact"
    readonly property real baseWidth: detailed ? 380 : 300

    FontLoader { id: inter; source: Qt.resolvedUrl("../fonts/Inter-Regular.ttf") }
    FontLoader { source: Qt.resolvedUrl("../fonts/Inter-Bold.ttf") }

    Data {
        id: values
        card: root.card
        detailed: root.detailed
        gpuIndex: Plasmoid.configuration.gpu
        gpuNameGiven: Plasmoid.configuration.gpuName
    }
    P5Support.DataSource {
        id: opener
        engine: "executable"
        connectedSources: []
        onNewData: (source) => disconnectSource(source)
    }

    // PlunderGear closes the gaps of this widget's place (the height changed, or it was taken off by hand)
    // `h`: its new height, given along (Plasma saves the settings a little later - PlunderGear would read the old one)
    function tidy(wait, h) {
        opener.connectSource("bash '" + values.codeDir + "tidy.sh' '" + Plasmoid.configuration.anchor + "' " + wait
                             + (h ? " " + Plasmoid.id + " " + h : "") + " #" + (Math.floor(Date.now() / 1000) % 64))
    }
    // taken off by hand (Plasma keeps it a while for Undo, then the signal comes at once) or put back by Undo
    Connections {
        target: Plasmoid
        function onDestroyedChanged(gone) { if (!Plasmoid.configuration.leaving) root.tidy(1) }
    }

    fullRepresentation: Item {
        id: wall
        // the size follows the width only; the height is always the card's own (minimum = maximum), so the
        // desktop's box hugs the card - widgets one under the other have no gaps, and no size loop can start
        readonly property real k: Math.max(0.5, width / root.baseWidth)
        onKChanged: tellLater.restart()
        Layout.minimumWidth: 200
        Layout.preferredWidth: root.baseWidth
        Layout.minimumHeight: 40
        Layout.preferredHeight: Math.max(40, body.implicitHeight)
        // the card's real height, for PlunderGear: the desktop keeps the box it was given, so PlunderGear puts
        // a new widget out again at this height (the desktop's own grid still rounds it up a little)
        // its place is tidied for the new height (user 12-09: no gap, no overlap) - taller at once, lower only
        // once it stayed lower for 20 s (a fan starting and stopping must not move the column every time)
        function tell(sure) {
            var h = Math.round(body.implicitHeight), was = Plasmoid.configuration.naturalHeight
            if (h <= 0 || Math.abs(h - was) <= 2) { shrinkLater.stop(); return }
            // just put out: its values are still coming in (other heights for a moment) - only a first height
            // is told now (PlunderGear waits for it), a change once it settled
            if (was > 0 && settling.running) return
            if (h < was && was > 0 && !sure) { if (!shrinkLater.running) shrinkLater.start(); return }
            shrinkLater.stop()
            Plasmoid.configuration.naturalHeight = h
            if (was > 0) root.tidy(0, h)
        }
        Timer { id: tellLater; interval: 1500; onTriggered: wall.tell(false) }
        Timer { id: settling; interval: 6000; running: true; onTriggered: wall.tell(false) }
        Timer { id: shrinkLater; interval: 20000; onTriggered: wall.tell(true) }
        Connections { target: body; function onImplicitHeightChanged() { tellLater.restart() } }

        Theme {
            id: theme
            // the desktop's accent colour (PlunderGear's mint with PlunderGear's look), lifted when it is dark
            accent: {
                const h = Kirigami.Theme.highlightColor
                return Qt.hsla(h.hslHue, Math.max(h.hslSaturation, 0.55), Math.max(h.hslLightness, 0.6), 1)
            }
            font: inter.status === FontLoader.Ready ? inter.name : Kirigami.Theme.defaultFont.family
            k: wall.k
        }

        Body {
            id: body
            anchors { left: parent.left; right: parent.right; top: parent.top }
            t: theme
            d: values
            card: root.card
            detailed: root.detailed
        }
        // a double click opens PlunderGear
        MouseArea {
            anchors.fill: body
            acceptedButtons: Qt.LeftButton
            onDoubleClicked: opener.connectSource("bash '" + values.codeDir + "open.sh' #" + (Math.floor(Date.now() / 1000) % 64))
        }
    }
}
