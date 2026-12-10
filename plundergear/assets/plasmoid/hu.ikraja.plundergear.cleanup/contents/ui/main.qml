// PlunderGear's Clean-up button (switched on in PlunderGear: Desktop -> Panel). A click opens what can go - the
// same list as Clean-up in PlunderGear (`plundergear --panel clean-list`), ticked as there; "Clean up" runs it as
// its own unit (../code/run.sh -> --panel clean ids; one password when a part needs it) and the panel follows it
// (clean.json, every second). The panel stays open while it works.
import QtQuick
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Controls as QQC
import org.kde.plasma.plasmoid
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root
    // texts in the language picked in PlunderGear (user 12-06): it writes widget-texts.json; none = English
    property var szotar: ({})
    function tr(s) { return (s && szotar[s]) || s }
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
    property var elemek: []               // [{id, title, text, size, default, warn, root}]
    property var pipa: ({})               // id -> ticked
    property bool mer: false              // measuring
    property var allapot: ({})            // clean.json
    property double inditva: 0
    readonly property string fut: allapot.state || ""
    readonly property bool dolgozik: fut === "running"
    readonly property string kodDir: Qt.resolvedUrl("../code/").toString().replace(/^file:\/\//, "")
    readonly property var kijelolt: elemek.filter(function (e) { return pipa[e.id] })
    readonly property double osszeg: kijelolt.reduce(function (a, e) { return a + Math.max(0, e.size) }, 0)
    hideOnWindowDeactivate: !dolgozik

    toolTipMainText: tr("Clean-up")
    toolTipSubText: dolgozik ? tr(allapot.step || "Cleaning") + " – " + Math.round((allapot.frac || 0) * 100) + "%"
                             : tr("Free up space – click to pick what goes")
    Plasmoid.icon: "edit-clear-all"

    function meret(n) {
        if (n < 0) return tr("size unknown")
        var u = ["bytes", "KB", "MB", "GB"], i = 0
        while (n >= 1024 && i < 3) { n /= 1024; i++ }
        return (i < 2 ? Math.round(n) : n.toFixed(1)) + " " + u[i]
    }

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            var ki = (adat["stdout"] || "").trim()
            if (forras.indexOf("clean-list") >= 0) {
                root.mer = false
                var l = []
                try { l = JSON.parse(ki.split("\n").pop()) } catch (e) { l = [] }
                var p = {}
                l.forEach(function (e) { p[e.id] = root.pipa[e.id] !== undefined ? root.pipa[e.id] : e.default })
                root.pipa = p
                root.elemek = l
            } else if (forras.indexOf("status.sh") >= 0) {
                var a = {}
                try { a = ki ? JSON.parse(ki) : {} } catch (e) { return }
                if (root.inditva > 0) {
                    var friss = a.started !== undefined && a.started >= root.inditva - 5
                    if (!friss && Date.now() / 1000 - root.inditva < 90) return
                    root.inditva = 0
                }
                var volt = root.dolgozik
                root.allapot = a
                if (volt && !root.dolgozik) root.olvas()       // measured again: what is left
            }
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + (Math.floor(Date.now() / 1000) % 64)) }
    function olvas() { if (mer) return; mer = true; futtat("bash '" + kodDir + "pg.sh' clean-list") }
    function tisztit() {
        if (dolgozik || kijelolt.length === 0) return
        allapot = { state: "running", step: "Starting", frac: 0 }
        inditva = Date.now() / 1000
        futtat("bash '" + kodDir + "run.sh' '" + kijelolt.map(function (e) { return e.id }).join(",") + "'")
    }
    function lezar() { allapot = {}; futtat("bash '" + kodDir + "pg.sh' clean-clear") }
    function valt(id) { var p = Object.assign({}, pipa); p[id] = !p[id]; pipa = p }

    Component.onCompleted: futtat("bash '" + kodDir + "status.sh'")
    Timer {
        interval: 1000; repeat: true; running: root.dolgozik
        onTriggered: root.futtat("bash '" + root.kodDir + "status.sh'")
    }
    onExpandedChanged: if (root.expanded && !root.dolgozik) olvas()

    compactRepresentation: MouseArea {
        id: gomb
        hoverEnabled: true
        onClicked: root.expanded = !root.expanded
        Layout.minimumWidth: Kirigami.Units.iconSizes.medium
        Layout.preferredWidth: Kirigami.Units.iconSizes.medium
        Rectangle {
            anchors.fill: parent
            anchors.margins: Math.round(Kirigami.Units.smallSpacing / 2)
            radius: Kirigami.Units.cornerRadius
            color: root.kiemelSzin
            opacity: root.dolgozik ? 0.9 : (gomb.containsMouse || root.expanded ? 0.2 : 0)
        }
        Kirigami.Icon {
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: "edit-clear-all"
            color: root.dolgozik ? root.kiemelSzoveg : root.ikonSzin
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
            isMask: true
        }
        Rectangle {
            visible: root.dolgozik
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 2
            height: 3
            radius: 1.5
            color: Qt.rgba(0, 0, 0, 0.45)
            Rectangle {
                width: parent.width * Math.max(0.05, root.allapot.frac || 0)
                height: parent.height
                radius: 1.5
                color: "#eaf6f3"
            }
        }
    }

    fullRepresentation: Item {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 25
        // exactly as tall as what it shows: Plasma remembers the popup's last size, and one from when there was
        // little to show left no room for the list (user 12-07)
        readonly property real kell: Math.min(Kirigami.Units.gridUnit * 34, oszlop.implicitHeight + 28)
        Layout.preferredHeight: kell
        Layout.minimumHeight: kell
        Layout.maximumHeight: kell
        Layout.minimumWidth: Kirigami.Units.gridUnit * 20
        Rectangle { anchors.fill: parent; anchors.margins: -Kirigami.Units.smallSpacing; color: root.cBg; radius: 14 }
        ColumnLayout {
            id: oszlop
            anchors.fill: parent
            anchors.margins: 12
            spacing: 10
            Fejlec {
                felso: tr("CLEAN-UP")
                cim: root.dolgozik ? tr("Cleaning up…") : root.mer && root.elemek.length === 0 ? tr("Measuring…")
                    : root.osszeg > 0 ? root.meret(root.osszeg) + tr(" to free") : tr("Free up space")
                al: root.dolgozik ? tr("You can close this, it goes on") : tr("Tick what goes - the same list as Clean-up in PlunderGear")
            }
            // progress
            Rectangle {
                visible: root.dolgozik
                Layout.fillWidth: true
                implicitHeight: hal.implicitHeight + 24
                radius: 12
                color: root.cBgAlt
                border.width: 1
                border.color: Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.14)
                ColumnLayout {
                    id: hal
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Felirat { Layout.fillWidth: true; font.weight: Font.Bold; text: tr(root.allapot.step || "Starting") }
                        Felirat { color: root.cAccent; font.weight: Font.Bold; text: Math.round((root.allapot.frac || 0) * 100) + "%" }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 8
                        radius: 4
                        color: root.cRaised
                        Rectangle {
                            width: parent.width * Math.max(0.02, root.allapot.frac || 0)
                            height: parent.height
                            radius: 4
                            color: root.cAccent
                            Behavior on width { NumberAnimation { duration: 300 } }
                        }
                    }
                }
            }
            // result
            Rectangle {
                visible: root.fut === "done" || root.fut === "failed"
                Layout.fillWidth: true
                implicitHeight: ered.implicitHeight + 24
                radius: 12
                color: root.cBgAlt
                border.width: 1
                border.color: root.fut === "failed" ? root.cDanger : root.cAccent
                RowLayout {
                    id: ered
                    anchors.fill: parent
                    anchors.margins: 12
                    Felirat {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        font.weight: Font.Bold
                        color: root.fut === "failed" ? root.cDanger : root.cAccent
                        text: root.allapot.message || ""
                    }
                    Chip { text: tr("OK"); onKattint: root.lezar() }
                }
            }
            // the list
            QQC.ScrollView {
                id: gorgeto
                visible: !root.dolgozik
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredHeight: Math.min(contentHeight, Kirigami.Units.gridUnit * 24)
                QQC.ScrollBar.horizontal.policy: QQC.ScrollBar.AlwaysOff
                contentWidth: availableWidth
                ColumnLayout {
                    width: gorgeto.availableWidth
                    spacing: 6
                    Repeater {
                        model: root.elemek
                        delegate: Rectangle {
                            required property var modelData
                            readonly property bool be: !!root.pipa[modelData.id]
                            Layout.fillWidth: true
                            implicitHeight: sor.implicitHeight + 20
                            radius: 12
                            color: be ? Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.08) : root.cBgAlt
                            border.width: 1
                            border.color: be ? Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.45) : Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.14)
                            RowLayout {
                                id: sor
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 10
                                Rectangle {                    // the tick
                                    Layout.alignment: Qt.AlignTop
                                    Layout.topMargin: 1
                                    width: 18; height: 18; radius: 5
                                    color: be ? root.cAccent : "transparent"
                                    border.width: 2
                                    border.color: be ? root.cAccent : root.cDim
                                    Felirat { anchors.centerIn: parent; visible: be; text: "✓"; color: root.cOnAccent; font.weight: Font.Bold; font.pixelSize: 12 }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Felirat { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: modelData.title; font.weight: Font.Bold }
                                        Felirat { text: root.meret(modelData.size); color: root.cAccent; font.weight: Font.Bold; font.pixelSize: 12 }
                                    }
                                    Felirat { Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData.text; color: root.cDim; font.pixelSize: 12 }
                                    Felirat { visible: modelData.warn !== "" && be; Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData.warn; color: root.cWarn; font.pixelSize: 12 }
                                    Felirat { visible: modelData.root; text: tr("needs your password"); color: root.cDim; font.pixelSize: 11 }
                                }
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.valt(modelData.id)
                            }
                        }
                    }
                    Felirat {
                        visible: !root.mer && root.elemek.length === 0
                        Layout.fillWidth: true
                        Layout.topMargin: 16
                        horizontalAlignment: Text.AlignHCenter
                        color: root.cDim
                        text: tr("Nothing to clean – all shipshape.")
                    }
                }
            }
            Chip {
                Layout.fillWidth: true
                fo: true
                text: root.dolgozik ? tr("Cleaning…") : root.kijelolt.length ? tr("Clean up") + (root.osszeg > 0 ? " · " + root.meret(root.osszeg) : "") : tr("Clean up")
                tiltott: root.dolgozik || root.kijelolt.length === 0 || root.mer
                onKattint: root.tisztit()
            }
        }
    }
}
