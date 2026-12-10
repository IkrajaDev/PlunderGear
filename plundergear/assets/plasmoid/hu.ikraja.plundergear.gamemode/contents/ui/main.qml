// PlunderGear's Game mode button (switched on in PlunderGear: Desktop -> Panel). On: the performance power profile,
// Do not disturb and Keep awake (the same units as those buttons); off: everything back as it was - what was on
// before stays on. The work is `plundergear --panel gamemode on|off` (../code/pg.sh); state read every 3 s.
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
    property bool aktiv: false
    property bool dolgozik: false
    property int gen: 0
    readonly property string kodDir: Qt.resolvedUrl("../code/").toString().replace(/^file:\/\//, "")

    preferredRepresentation: fullRepresentation
    toolTipMainText: tr("Game mode")
    toolTipSubText: aktiv ? tr("On – full power, no notifications, no sleep\nClick to put everything back")
                          : tr("Off – click for full power, no notifications, no sleep")
    Plasmoid.icon: "speedometer"

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            if (forras.indexOf("gamemode status") >= 0) {
                if (Number(forras.split("#")[1].split("-")[0]) !== root.gen || root.dolgozik) return
                root.aktiv = adat["exit code"] === 0
            } else {
                root.dolgozik = false
                root.ellenoriz()
            }
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + gen + "-" + (Math.floor(Date.now() / 1000) % 64)) }
    // the state is a file - read without starting Python every 3 s
    function ellenoriz() {
        futtat("bash -c 'test -f \"${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear/gamemode.json\"' gamemode status")
    }
    function valt() {
        if (dolgozik) return
        gen++
        dolgozik = true
        aktiv = !aktiv
        futtat("bash '" + kodDir + "pg.sh' gamemode " + (aktiv ? "on" : "off"))
    }
    Component.onCompleted: ellenoriz()
    Timer { interval: 3000; repeat: true; running: true; onTriggered: root.ellenoriz() }

    fullRepresentation: MouseArea {
        id: gomb
        hoverEnabled: true
        onClicked: root.valt()
        Layout.minimumWidth: Kirigami.Units.iconSizes.medium
        Layout.preferredWidth: Kirigami.Units.iconSizes.medium
        Rectangle {
            anchors.fill: parent
            anchors.margins: Math.round(Kirigami.Units.smallSpacing / 2)
            radius: Kirigami.Units.cornerRadius
            color: root.kiemelSzin
            opacity: root.aktiv ? 0.9 : (gomb.containsMouse ? 0.2 : 0)
        }
        Kirigami.Icon {
            id: ikon
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: "speedometer"
            color: root.aktiv ? root.kiemelSzoveg : root.ikonSzin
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
            SequentialAnimation on opacity {
                running: root.dolgozik
                loops: Animation.Infinite
                onRunningChanged: if (!running) ikon.opacity = 1
                NumberAnimation { to: 0.4; duration: 400 }
                NumberAnimation { to: 1; duration: 400 }
            }
        }
    }
}
