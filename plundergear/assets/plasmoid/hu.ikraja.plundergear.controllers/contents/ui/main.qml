// PlunderGear's Controller battery button (switched on in PlunderGear: Desktop -> Panel). Shows the lowest charge
// of the connected game controllers (../code/pads.sh: the kernel's power_supply entries); red under 20 %, and a
// desktop notification once when one drops under 15 %. Nothing connected: a faint pad. A click lists them all.
import QtQuick
import QtQuick.Effects
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root
    // texts in the language picked in PlunderGear (user 12-06): it writes widget-texts.json; none = English
    property var szotar: ({})
    function tr(s) { return (s && szotar[s]) || s }
    // a counted word with three forms ("21, 31…|2-4, 22-24…|the rest"): Polish, Russian, Ukrainian; others have one
    function alak(s, n) {
        const a = s.split("|"), t = n % 10, sz = n % 100
        if (a.length < 3) return s
        return t === 1 && sz !== 11 ? a[0] : t >= 2 && t <= 4 && (sz < 12 || sz > 14) ? a[1] : a[2]
    }
    P5Support.DataSource {
        id: szotarOlvaso
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            try { root.szotar = JSON.parse(adat["stdout"] || "{}") } catch (e) { root.szotar = {} }
        }
    }
    Timer {
        interval: 5; running: true
        onTriggered: szotarOlvaso.connectSource("cat \"${XDG_CONFIG_HOME:-$HOME/.config}/plundergear/widget-texts.json\" 2>/dev/null || echo '{}' #" + (Math.floor(Date.now() / 1000) % 64))
    }

    // the panel button's colour (PlunderGear: Desktop -> Panel -> Button colours): PlunderGear's teal or the
    // desktop theme's highlight. PlunderGear writes it into this button's own setting (colors) the moment it is
    // switched; ~/.config/plundergear/panel-look.json is read once at start for a button that has none yet
    property string fajlSzin: "plundergear"
    readonly property bool pgSzin: (Plasmoid.configuration.colors || fajlSzin) !== "theme"
    readonly property color kiemelSzin: pgSzin ? "#22d3ac" : Kirigami.Theme.highlightColor
    readonly property color kiemelSzoveg: pgSzin ? "#04140f" : Kirigami.Theme.highlightedTextColor
    // PlunderOS > Glowing mint icons on (user 12-04): the button's icon in glowing mint like the desktop's icons;
    // PlunderGear writes 'icons' into the button's setting, panel-look.json is read at start
    property string fajlIkon: ""
    readonly property bool mintIkon: (Plasmoid.configuration.icons || fajlIkon) === "mint"
    readonly property color ikonSzin: mintIkon ? "#22d3ac" : Kirigami.Theme.textColor
    P5Support.DataSource {
        id: szinOlvaso
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            root.fajlSzin = (adat["stdout"] || "").indexOf('"theme"') < 0 ? "plundergear" : "theme"
            root.fajlIkon = /"icons":\s*"mint"/.test(adat["stdout"] || "") ? "mint" : ""
        }
    }
    Timer {
        interval: 10; running: true
        onTriggered: szinOlvaso.connectSource("cat \"${XDG_CONFIG_HOME:-$HOME/.config}/plundergear/panel-look.json\" 2>/dev/null #" + (Math.floor(Date.now() / 1000) % 64))
    }
    // PlunderGear's palette (plundergear/theme.py P) + Inter
    readonly property color cBg: "#071a1b"
    readonly property color cBgAlt: "#0b2426"
    readonly property color cRaised: "#102f31"
    readonly property color cAccent: "#22d3ac"
    readonly property color cFg: "#eaf6f3"
    readonly property color cDim: "#7fa39c"
    readonly property color cOnAccent: "#04140f"
    readonly property color cWarn: "#f0b429"
    readonly property color cDanger: "#e5534b"
    readonly property string font: inter.status === FontLoader.Ready ? inter.name : Kirigami.Theme.defaultFont.family
    FontLoader { id: inter; source: Qt.resolvedUrl("../fonts/Inter-Regular.ttf") }
    FontLoader { source: Qt.resolvedUrl("../fonts/Inter-Bold.ttf") }

    component Felirat: Text {
        font.family: root.font
        color: root.cFg
        font.pixelSize: 13
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    component Chip: Rectangle {
        id: chip
        property string text
        property bool fo: false
        property bool tiltott: false
        signal kattint()
        implicitHeight: fo ? 40 : 30
        implicitWidth: cimke.implicitWidth + (fo ? 36 : 26)
        radius: height / 2
        opacity: tiltott ? 0.4 : 1
        color: fo ? (ter.containsMouse && !tiltott ? "#1cb897" : root.cAccent)
                  : Qt.rgba(34 / 255, 211 / 255, 172 / 255, ter.containsMouse && !tiltott ? 0.16 : 0.08)
        border.width: fo ? 0 : 1
        border.color: Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.22)
        Felirat {
            id: cimke
            anchors.centerIn: parent
            text: chip.text
            font.pixelSize: chip.fo ? 15 : 12
            font.weight: Font.Bold
            color: chip.fo ? root.cOnAccent : root.cFg
        }
        MouseArea {
            id: ter
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: chip.tiltott ? Qt.ArrowCursor : Qt.PointingHandCursor
            onClicked: if (!chip.tiltott) chip.kattint()
        }
    }
    component Fejlec: ColumnLayout {
        property string felso
        property string cim
        property string al
        spacing: 2
        Layout.fillWidth: true
        Felirat { text: parent.felso; color: root.cAccent; font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 2 }
        Felirat { Layout.fillWidth: true; text: parent.cim; wrapMode: Text.WordWrap; font.pixelSize: 22; font.weight: Font.Bold }
        Felirat { Layout.fillWidth: true; visible: parent.al !== ""; text: parent.al; color: root.cDim; font.pixelSize: 12 }
    }
    property var padok: []                // [{name, cap (-1 = unknown), status}]
    property var szolt: ({})              // name -> already warned (until it is charged again)
    readonly property var ismert: padok.filter(function (p) { return p.cap >= 0 })
    readonly property int legkisebb: ismert.length ? Math.min.apply(null, ismert.map(function (p) { return p.cap })) : -1
    readonly property string kodDir: Qt.resolvedUrl("../code/").toString().replace(/^file:\/\//, "")

    toolTipMainText: tr("Controller battery")
    toolTipSubText: padok.length === 0 ? tr("No controller connected")
        : padok.map(function (p) { return p.name + ": " + (p.cap >= 0 ? p.cap + "%" : "?") + (p.status === "Charging" ? tr(" (charging)") : "") }).join("\n")
    Plasmoid.icon: "input-gamepad"

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            if (forras.indexOf("pads.sh") < 0) return
            var l = []
            ;(adat["stdout"] || "").split("\n").forEach(function (sor) {
                var r = sor.split("\t")
                if (r.length >= 3) l.push({ name: r[0], cap: Number(r[1]), status: r[2] })
            })
            root.padok = l
            root.figyel(l)
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + (Math.floor(Date.now() / 1000) % 64)) }
    function olvas() { futtat("bash '" + kodDir + "pads.sh'") }
    function idez(t) { return "'" + String(t).replace(/'/g, "'\\''") + "'" }
    function figyel(l) {
        var uj = Object.assign({}, szolt)
        l.forEach(function (p) {
            if (p.cap >= 0 && p.cap < 15 && p.status !== "Charging" && !uj[p.name]) {
                uj[p.name] = true
                futtat("notify-send -a PlunderGear -i input-gamepad " + idez(p.name + ": " + tr("battery low"))
                       + " " + idez(p.cap + "% - " + tr("time to charge it")))
            } else if (p.cap >= 30 || p.status === "Charging") {
                delete uj[p.name]
            }
        })
        szolt = uj
    }
    Component.onCompleted: olvas()
    Timer { interval: 30 * 1000; repeat: true; running: true; onTriggered: root.olvas() }
    onExpandedChanged: if (root.expanded) olvas()
    function szine(cap) { return cap < 0 ? root.cDim : cap < 20 ? root.cDanger : cap < 40 ? root.cWarn : root.cAccent }

    compactRepresentation: MouseArea {
        id: gomb
        hoverEnabled: true
        onClicked: root.expanded = !root.expanded
        Layout.minimumWidth: Kirigami.Units.iconSizes.medium
        Layout.preferredWidth: Kirigami.Units.iconSizes.medium
        readonly property bool alacsony: root.legkisebb >= 0 && root.legkisebb < 20
        Rectangle {
            anchors.fill: parent
            anchors.margins: Math.round(Kirigami.Units.smallSpacing / 2)
            radius: Kirigami.Units.cornerRadius
            color: gomb.alacsony ? "#e5534b" : root.kiemelSzin
            opacity: gomb.alacsony ? 0.9 : (gomb.containsMouse || root.expanded ? 0.2 : 0)
        }
        Kirigami.Icon {
            anchors.centerIn: parent
            anchors.verticalCenterOffset: root.legkisebb >= 0 ? -3 : 0
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: "input-gamepad"
            color: gomb.alacsony ? "#ffffff" : root.ikonSzin
            // the mint glow (only while the icon is mint, not on a lit button)
            layer.enabled: root.mintIkon && Qt.colorEqual(color, root.ikonSzin)
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowColor: "#22d3ac"
                shadowOpacity: 0.85
                shadowBlur: 0.45
                blurMax: 8
                shadowHorizontalOffset: 0
                shadowVerticalOffset: 0
                autoPaddingEnabled: true
            }
            opacity: root.padok.length ? 1 : 0.35
            isMask: true
        }
        Rectangle {                       // the lowest charge as a bar along the bottom
            visible: root.legkisebb >= 0
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 3
            height: 3
            radius: 1.5
            color: Qt.rgba(0, 0, 0, 0.45)
            Rectangle {
                width: parent.width * Math.max(0.05, root.legkisebb / 100)
                height: parent.height
                radius: 1.5
                color: gomb.alacsony ? "#ffffff" : root.szine(root.legkisebb)
            }
        }
    }

    fullRepresentation: Item {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 20
        // exactly as tall as what it shows: Plasma remembers the popup's last size, and one from when there was
        // little to show left no room for the list (user 12-07)
        readonly property real kell: oszlop.implicitHeight + 28
        Layout.preferredHeight: kell
        Layout.minimumHeight: kell
        Layout.maximumHeight: kell
        Layout.minimumWidth: Kirigami.Units.gridUnit * 16
        Rectangle { anchors.fill: parent; anchors.margins: -Kirigami.Units.smallSpacing; color: root.cBg; radius: 14 }
        ColumnLayout {
            id: oszlop
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 12
            spacing: 8
            Fejlec {
                felso: tr("CONTROLLERS")
                cim: root.padok.length === 0 ? tr("None connected") : root.padok.length === 1 ? tr("1 controller") : root.padok.length + alak(tr(" controllers"), root.padok.length)
                al: root.padok.length === 0 ? tr("Connect one by cable or Bluetooth - it shows up here") : tr("A note comes when one drops under 15%")
            }
            Repeater {
                model: root.padok
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: 62
                    radius: 12
                    color: root.cBgAlt
                    border.width: 1
                    border.color: Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.14)
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            Felirat { Layout.fillWidth: true; text: modelData.name; font.weight: Font.Bold }
                            Felirat {
                                text: (modelData.status === "Charging" ? tr("charging  ·  ") : "") + (modelData.cap >= 0 ? modelData.cap + "%" : "?")
                                color: root.szine(modelData.cap)
                                font.weight: Font.Bold
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            height: 8
                            radius: 4
                            color: root.cRaised
                            Rectangle {
                                width: parent.width * Math.max(0.02, Math.max(0, modelData.cap) / 100)
                                height: parent.height
                                radius: 4
                                color: root.szine(modelData.cap)
                            }
                        }
                    }
                }
            }
        }
    }
}
