// PlunderGear's Sound output button (switched on in PlunderGear: Desktop -> Panel). Its icon shows where the sound
// goes now (headset / speakers / monitor); a click opens the list - one more click switches (pactl set-default-sink,
// the playing sounds follow). ../code/sinks.sh lists the outputs; read every 5 s and when the panel opens.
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
    property var kimenetek: []            // [{name, desc, def, kind}]
    readonly property var aktiv: kimenetek.filter(function (k) { return k.def })[0] || null
    readonly property string kodDir: Qt.resolvedUrl("../code/").toString().replace(/^file:\/\//, "")
    function ikonja(kind) { return kind === "headset" ? "audio-headphones" : kind === "hdmi" ? "video-display" : "audio-speakers" }

    toolTipMainText: tr("Sound output")
    toolTipSubText: aktiv ? aktiv.desc + tr("\nClick to pick another") : tr("No sound output found")
    Plasmoid.icon: aktiv ? ikonja(aktiv.kind) : "audio-speakers"

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            if (forras.indexOf("sinks.sh") >= 0) {
                var lista = []
                ;(adat["stdout"] || "").split("\n").forEach(function (sor) {
                    var r = sor.split("\t")
                    if (r.length >= 4) lista.push({ name: r[0], desc: r[1], def: r[2] === "1", kind: r[3] })
                })
                root.kimenetek = lista
            } else {
                root.olvas()
            }
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + (Math.floor(Date.now() / 1000) % 64)) }
    function olvas() { futtat("bash '" + kodDir + "sinks.sh'") }
    function idez(t) { return "'" + String(t).replace(/'/g, "'\\''") + "'" }
    function valaszt(nev) {
        var l = kimenetek.map(function (k) { return Object.assign({}, k, { def: k.name === nev }) })
        kimenetek = l
        futtat("pactl set-default-sink " + idez(nev))
        root.expanded = false
    }
    Component.onCompleted: olvas()
    Timer { interval: 5000; repeat: true; running: true; onTriggered: root.olvas() }
    onExpandedChanged: if (root.expanded) olvas()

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
            opacity: gomb.containsMouse || root.expanded ? 0.2 : 0
        }
        Kirigami.Icon {
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: root.aktiv ? root.ikonja(root.aktiv.kind) : "audio-speakers"
            color: root.ikonSzin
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
            spacing: 8
            Fejlec { felso: tr("SOUND OUTPUT"); cim: tr("Where the sound goes"); al: tr("Click one - what plays now moves over too") }
            Repeater {
                model: root.kimenetek
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: 52
                    radius: 12
                    color: modelData.def ? Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.12)
                                         : (ter2.containsMouse ? root.cRaised : root.cBgAlt)
                    border.width: modelData.def ? 2 : 1
                    border.color: modelData.def ? root.cAccent : Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.14)
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        spacing: 12
                        Kirigami.Icon {
                            source: root.ikonja(modelData.kind)
                            Layout.preferredWidth: 24
                            Layout.preferredHeight: 24
                            color: modelData.def ? root.cAccent : root.cFg
                            isMask: true
                        }
                        Felirat { Layout.fillWidth: true; text: modelData.desc; font.weight: modelData.def ? Font.Bold : Font.Normal }
                        Felirat { visible: modelData.def; text: tr("NOW"); color: root.cAccent; font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 1.5 }
                    }
                    MouseArea {
                        id: ter2
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.valaszt(modelData.name)
                    }
                }
            }
            Felirat { visible: root.kimenetek.length === 0; text: tr("No sound output found."); color: root.cDim }
        }
    }
}
