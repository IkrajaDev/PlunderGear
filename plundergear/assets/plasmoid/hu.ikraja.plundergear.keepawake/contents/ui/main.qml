// Caffeine kapcsoló a tálcára (program-telepito.sh "kapcsolok" lépése telepíti).
// Bekapcsolva egy "kde-inhibit --power --screenSaver" fut a háttérben, saját systemd egységként (plundergear-keepawake),
// így a plasmashell újraindulása nem állítja le; kijelentkezéskor megszűnik.
// Az állapotot 3 mp-enként az egységből olvassuk (terminálból: systemctl --user stop plundergear-keepawake).
import QtQuick
import QtQuick.Effects
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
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
    property bool elso: true
    // minden kattintás új "generációt" kezd: a kattintás előtt indított ellenőrzések eredményét eldobjuk,
    // különben egy elavult válasz visszaváltaná a gombot (ez okozta a késést)
    property int gen: 0
    readonly property string egyseg: "plundergear-keepawake"

    // egyszerű gomb: a "teljes" nézet maga a gomb, így közvetlenül a tálcán jelenik meg (nincs felugró ablak)
    preferredRepresentation: fullRepresentation
    toolTipMainText: tr("Keep awake")
    toolTipSubText: aktiv ? tr("On – the computer doesn't sleep, the screen doesn't go dark") : tr("Off – click to switch it on")
    Plasmoid.icon: aktiv ? "system-suspend-inhibited" : "system-suspend-uninhibited"

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            if (forras.startsWith("systemctl --user is-active")) {
                if (Number(forras.split("#")[1].split("-")[0]) !== root.gen) return   // elavult
                root.aktiv = (adat["exit code"] === 0)
                // Induláskor (pl. a plasmashell újraindulása után): ha már be van kapcsolva, újra bejelentjük
                // a tiltást - az értesítéseket maga a plasmashell kezeli, és újraindításkor elfelejti.
                if (root.elso && root.aktiv) futtat("systemctl --user restart " + root.egyseg)
                root.elso = false
            } else if (forras.startsWith("systemd-run") || forras.startsWith("systemctl --user stop")) {
                root.ellenoriz()   // a kapcsolás kész: most már a valódi állapotot kérdezzük
            }
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + gen + "-" + (Math.floor(Date.now() / 1000) % 64)) }
    function ellenoriz() { futtat("systemctl --user is-active --quiet " + egyseg) }
    function valt() {
        if (aktiv) futtat("systemctl --user stop " + egyseg)
        else futtat("systemd-run --user --quiet --collect --unit=" + egyseg + " kde-inhibit --power --screenSaver sleep infinity")
        gen++
        aktiv = !aktiv          // azonnal átvált a gomb
        idozito.restart()       // a következő időzített ellenőrzés 3 mp múlva
    }

    Component.onCompleted: ellenoriz()

    Timer {
        id: idozito
        interval: 3000; repeat: true; running: true
        onTriggered: root.ellenoriz()
    }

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
            opacity: root.aktiv ? 0.85 : (gomb.containsMouse ? 0.2 : 0)
        }
        Kirigami.Icon {
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: root.aktiv ? Qt.resolvedUrl("../icons/cup-steam.svg") : Qt.resolvedUrl("../icons/cup.svg")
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
        }
    }
}
