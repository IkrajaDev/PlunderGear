// PlunderGear's Microphone mute button (switched on in PlunderGear: Desktop -> Panel). One click mutes / unmutes
// the default microphone (pactl - PipeWire and PulseAudio alike); muted = the button glows red. The state is read
// every second, so KDE's own mic key and the volume widget are followed too.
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
    property bool nema: false
    property bool van: true            // there is a microphone at all
    property int gen: 0                // a click starts a new generation: older answers are dropped

    preferredRepresentation: fullRepresentation
    toolTipMainText: tr("Microphone")
    toolTipSubText: !van ? tr("No microphone found") : nema ? tr("Muted – click to speak again") : tr("On – click to mute")
    Plasmoid.icon: nema ? "microphone-sensitive-muted" : "microphone-sensitive"

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            if (forras.startsWith("pactl get-source-mute")) {
                if (Number(forras.split("#")[1].split("-")[0]) !== root.gen) return
                var ki = adat["stdout"] || ""
                root.van = adat["exit code"] === 0
                root.nema = /yes/i.test(ki)
            } else {
                root.ellenoriz()
            }
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + gen + "-" + (Math.floor(Date.now() / 1000) % 64)) }
    function ellenoriz() { futtat("pactl get-source-mute @DEFAULT_SOURCE@") }
    function valt() {
        gen++
        nema = !nema
        // KDE's own Microphone Mute (Meta+M): it mutes every microphone, not just the default one (a noise
        // filter's virtual mic) - doing the same keeps this button and the shortcut in step (user 12-01);
        // without KDE's shortcut service: the default microphone through pactl
        futtat("gdbus call --session --dest org.kde.kglobalaccel --object-path /component/kmix "
               + "--method org.kde.kglobalaccel.Component.invokeShortcut mic_mute >/dev/null 2>&1 "
               + "|| pactl set-source-mute @DEFAULT_SOURCE@ toggle")
    }
    Component.onCompleted: ellenoriz()
    Timer { interval: 1000; repeat: true; running: true; onTriggered: root.ellenoriz() }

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
            color: root.nema ? "#e5534b" : root.kiemelSzin
            opacity: root.nema ? 0.9 : (gomb.containsMouse ? 0.2 : 0)
        }
        Kirigami.Icon {
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: root.nema ? "microphone-sensitive-muted" : "microphone-sensitive"
            color: root.nema ? "#ffffff" : root.ikonSzin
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
            opacity: root.van ? 1 : 0.4
            isMask: true
        }
    }
}
