// PlunderGear's Snapshot button (switched on in PlunderGear: Desktop -> Panel). A click opens: when the last
// snapshot was taken, and "Take one now" (`plundergear --panel snapshot <name>` - the system and every ticked
// place, like Snapshots -> Take one now). Off / not allowed / Timeshift: says so, and opens PlunderGear.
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
    property var info: ({})
    property bool keszul: false
    property string uzenet: ""
    property bool hiba: false
    readonly property string kodDir: Qt.resolvedUrl("../code/").toString().replace(/^file:\/\//, "")

    toolTipMainText: tr("Snapshot")
    toolTipSubText: keszul ? tr("Taking a snapshot…")
        : !info.on ? tr("Snapshots are off") : info.when ? tr("Last one: ") + info.when + tr("\nClick to take one now") : tr("Click to take one now")
    Plasmoid.icon: "camera-photo"

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            var ki = (adat["stdout"] || "").trim()
            if (forras.indexOf("snapshot-info") >= 0) {
                try { root.info = JSON.parse(ki.split("\n").pop()) } catch (e) {}
            } else if (forras.indexOf("pg.sh' snapshot ") >= 0) {
                root.keszul = false
                root.hiba = adat["exit code"] !== 0
                root.uzenet = root.hiba ? tr("It did not work: ") + ki.replace(/^ERROR /, "") : tr("Snapshot taken.")
                root.olvas()
            }
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + (Math.floor(Date.now() / 1000) % 64)) }
    function olvas() { futtat("bash '" + kodDir + "pg.sh' snapshot-info") }
    function idez(t) { return "'" + String(t).replace(/'/g, "'\\''") + "'" }
    function keszit() {
        if (keszul) return
        keszul = true
        uzenet = ""
        futtat("bash '" + kodDir + "pg.sh' snapshot " + idez(nev.text.trim() || "Taken from the panel"))
    }
    function nyitPG() {
        futtat("bash -c 'f=\"${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch\"; if [ -s \"$f\" ]; then mapfile -t c < \"$f\"; else c=(plundergear); fi; "
               + "systemd-run --user --collect --quiet --unit=plundergear-open-$RANDOM \"${c[@]}\" --open snapshots'")
        root.expanded = false
    }
    Component.onCompleted: olvas()
    Timer { interval: 10 * 60 * 1000; repeat: true; running: true; onTriggered: root.olvas() }
    onExpandedChanged: if (root.expanded) { olvas(); uzenet = "" }
    property alias nev: nevMezo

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
            opacity: root.keszul ? 0.9 : (gomb.containsMouse || root.expanded ? 0.2 : 0)
        }
        Kirigami.Icon {
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: "camera-photo"
            color: root.keszul ? root.kiemelSzoveg : root.ikonSzin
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
    }

    QQC.TextField { id: nevMezo; visible: false }

    fullRepresentation: Item {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 22
        // exactly as tall as what it shows: Plasma remembers the popup's last size, and one from when there was
        // little to show left no room for the list (user 12-07)
        readonly property real kell: oszlop.implicitHeight + 28
        Layout.preferredHeight: kell
        Layout.minimumHeight: kell
        Layout.maximumHeight: kell
        Layout.minimumWidth: Kirigami.Units.gridUnit * 18
        Rectangle { anchors.fill: parent; anchors.margins: -Kirigami.Units.smallSpacing; color: root.cBg; radius: 14 }
        ColumnLayout {
            id: oszlop
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 12
            spacing: 10
            Fejlec {
                felso: tr("SNAPSHOT")
                cim: root.keszul ? tr("Taking one…") : root.info.on ? tr("Undo a bad change later") : tr("Snapshots are off")
                al: root.info.on ? (root.info.when ? tr("Last one: ") + root.info.when + "  ·  " + root.info.last : tr("None taken yet"))
                    + "  ·  " + (root.info.count || 0) + tr(" kept")
                    : root.info.timeshift ? tr("This system uses Timeshift - open it to take one")
                    : tr("Switch them on in PlunderGear: Updates -> Snapshots")
            }
            Rectangle {                           // the name
                visible: !!root.info.on && root.info.allowed !== false
                Layout.fillWidth: true
                implicitHeight: 40
                radius: 10
                color: root.cBgAlt
                border.width: 1
                border.color: mezo.activeFocus ? root.cAccent : Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.22)
                TextInput {
                    id: mezo
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    verticalAlignment: TextInput.AlignVCenter
                    font.family: root.font
                    font.pixelSize: 13
                    color: root.cFg
                    selectByMouse: true
                    onTextChanged: nevMezo.text = text
                    onAccepted: root.keszit()
                    Felirat {
                        anchors.verticalCenter: parent.verticalCenter
                        visible: mezo.text === ""
                        text: tr("Name (optional) - for example: Before the new driver")
                        color: root.cDim
                    }
                }
            }
            Felirat {
                visible: root.uzenet !== ""
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: root.uzenet
                color: root.hiba ? root.cDanger : root.cAccent
            }
            Felirat {
                visible: !!root.info.on && root.info.allowed === false
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                color: root.cWarn
                text: tr("PlunderGear may not take snapshots yet - allow it once in Updates -> Snapshots.")
            }
            Chip {
                Layout.fillWidth: true
                fo: true
                visible: !!root.info.on && root.info.allowed !== false
                text: root.keszul ? tr("Taking it…") : tr("Take one now")
                tiltott: root.keszul
                onKattint: root.keszit()
            }
            Chip {
                Layout.alignment: Qt.AlignHCenter
                text: tr("Open Snapshots")
                onKattint: root.nyitPG()
            }
        }
    }
}
