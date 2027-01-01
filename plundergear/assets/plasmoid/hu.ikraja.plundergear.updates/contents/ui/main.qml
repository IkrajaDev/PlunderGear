// The PlunderGear Update (KDE Plasma only; switched on in PlunderGear: Rigging -> Desktop panel).
// Every hour it runs ../code/check.sh (checkupdates, paru/yay -Qua, flatpak remote-ls --updates - installs nothing);
// with updates waiting the icon lights up with the count. Left click: the panel in PlunderGear's look (teal
// palette, Inter) with the list and "Update all"; right click: look again now.
// Update all = ../code/update.sh -> `plundergear --tray update` in its own systemd --user unit (no window, one
// password); its progress is read from ../code/status.sh every second while it runs.
import QtQuick
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Controls as QQC
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents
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
    // PlunderGear's palette (plundergear/theme.py P)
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
    FontLoader { source: Qt.resolvedUrl("../fonts/Inter-SemiBold.ttf") }
    FontLoader { source: Qt.resolvedUrl("../fonts/Inter-Bold.ttf") }

    property var lista: ({ P: [], A: [], F: [] })
    property var hibak: ({})
    readonly property int osszes: lista.P.length + lista.A.length + lista.F.length
    property bool keres: false
    property double keresOta: 0
    readonly property bool hibas: Object.keys(hibak).length > 0
    property bool voltEllenorzes: false
    property string utoljara: ""
    property var nyitva: ({ P: true, A: true, F: true })
    property int ujraproba: 0
    property var ertesitve: ({})
    // the running / last Update all (status.sh): {} when none
    property var allapot: ({})
    readonly property string fut: allapot.state || ""
    readonly property bool frissul: fut === "running"
    property bool naplo: false
    property double inditva: 0           // when Update all was pressed here (s), 0 once its run has spoken
    // the panel stays open while updating (user 12-01: the password window used to close it) - the icon closes it
    hideOnWindowDeactivate: !dolgozik
    property bool biztos: false          // "Restart now" asked once: Restart / Not yet
    // PlunderGear's window running Update everything (../code/stamp.sh line 2): {step, frac}, {} when not
    property var appAllapot: ({})
    readonly property bool appFrissul: appAllapot.step !== undefined
    readonly property bool dolgozik: frissul || appFrissul
    readonly property var hal: frissul ? allapot : appAllapot
    // names the running update already put in (user 12-09): they fade out of the list
    readonly property var keszek: dolgozik ? (hal.done || []) : []
    function marad(elemek) { return elemek.filter(function (e) { return keszek.indexOf(e.nev) < 0 }).length }
    property bool elsoAllapot: true

    readonly property string kodDir: Qt.resolvedUrl("../code/").toString().replace(/^file:\/\//, "")
    readonly property var forrasok: [
        { k: "P", nev: "ARCH", alcim: tr("official packages") },
        { k: "A", nev: "AUR", alcim: tr("community") },
        { k: "F", nev: "FLATPAK", alcim: tr("apps and runtimes") }
    ]

    Plasmoid.icon: "system-software-update"
    toolTipMainText: tr("PlunderGear Update")
    toolTipSubText: {
        if (dolgozik) return (appFrissul && !frissul ? tr("In PlunderGear: ") : "") + tr(hal.step || "Updating") + " – "
                             + Math.round((hal.frac || 0) * 100) + "%"
        if (fut === "done" && allapot.restart) return tr("Updated – restart to start the new kernel")
        if (keres && !voltEllenorzes) return tr("Looking…")
        if (!voltEllenorzes) return tr("Not checked yet")
        var s = osszes > 0
            ? osszes + (osszes === 1 ? tr(" update") : alak(tr(" updates"), osszes)) + " – Arch: " + lista.P.length
              + ", AUR: " + lista.A.length + ", Flatpak: " + lista.F.length
            : hibas ? tr("Couldn't look for updates") : tr("Up to date")
        return s + tr("\nChecked: ") + utoljara + tr("\nRight click: look again")
    }

    P5Support.DataSource {
        id: futtato
        engine: "executable"
        connectedSources: []
        onNewData: (forras, adat) => {
            disconnectSource(forras)
            var ki = adat["stdout"] || ""
            if (forras.indexOf("notify.sh' ") >= 0) {
                var valasz = ki.trim()
                if (valasz === "frissites") root.frissitMind(false)
                else if (valasz === "lista" || valasz === "default") root.expanded = true
            } else if (forras.indexOf("stamp.sh") >= 0) {
                root.olvasBelyeg(ki)
            } else if (forras.indexOf("settings.sh") >= 0) {
                root.olvasBeallitas(ki)
            } else if (forras.indexOf("check.sh") >= 0) {
                root.feldolgoz(ki)
            } else if (forras.indexOf("shared.sh") >= 0) {
                if (!root.keres && !root.frissul) root.feldolgoz(ki)
            } else if (forras.indexOf("appver.sh") >= 0) {
                var u = {}
                try { if (ki.trim()) u = JSON.parse(ki) } catch (e) { u = {} }
                root.ujApp = u
            } else if (forras.indexOf("pg.sh' snapshot ") >= 0) {
                root.pillanat = (adat["exit code"] === 0) ? "done" : "failed"
            } else if (forras.indexOf("status.sh") >= 0) {
                root.olvasAllapot(ki)
            }
        }
    }
    function futtat(parancs) { futtato.connectSource(parancs + " #" + (Math.floor(Date.now() / 1000) % 64)) }

    function ellenoriz() {
        if (keres || frissul) return
        keres = true
        keresOta = Date.now()
        futtat("bash '" + kodDir + "check.sh'")
    }
    function feldolgoz(szoveg) {
        var uj = { P: [], A: [], F: [] }, h = {}
        szoveg.split("\n").forEach(function (sor) {
            var r = sor.split("|")
            if (r[0] === "ERROR") h[r[1]] = r.slice(2).join("|")
            else if (uj[r[0]] !== undefined && r.length >= 4) uj[r[0]].push({ nev: r[1], regi: r[2], ujv: r[3] })
        })
        // a source that could not be asked: what was known from it stays listed
        ;["P", "A", "F"].forEach(function (k) { if (h[k] !== undefined && uj[k].length === 0) uj[k] = lista[k] })
        if (JSON.stringify(uj) !== JSON.stringify(lista)) lista = uj      // the same again: the rows aren't built anew
        hibak = h
        ertesit(uj)
        utoljara = Qt.formatTime(new Date(), "HH:mm")
        ellenorzesIdeje = Date.now()
        voltEllenorzes = true
        keres = false
        if (Object.keys(h).length > 0 && ujraproba < 5) { ujraproba++; ujraIdozito.restart() }
        else ujraproba = 0
    }
    function olvasAllapot(szoveg) {
        var regi = fut
        var a = {}
        try { a = szoveg.trim() ? JSON.parse(szoveg) : {} } catch (e) { return }
        elsoAllapot = false
        // just started here: the new run writes its file a moment later - until then the old (or no) file
        // is not news; the local "Starting" stays (the bar used to stop here and come back only at the end)
        if (inditva > 0) {
            var friss = a.started !== undefined && a.started >= inditva - 5
            if (!friss && Date.now() / 1000 - inditva < 90) return
            inditva = 0
        }
        allapot = a
        // finished just now: the list is looked at again (what is left)
        if (regi === "running" && fut !== "running") { belyeg = "?"; keres = false; ellenoriz() }
    }
    function frissitMind(mindenkepp) {
        if (frissul) return
        allapot = { state: "running", step: "Starting", frac: 0, log: [] }
        inditva = Date.now() / 1000
        naplo = false
        // what the list already says goes with it: no second look before updating (user 12-01)
        var nevek = lista.P.map(function (e) { return e.nev }).filter(function (n) { return /^[A-Za-z0-9@._+-]+$/.test(n) })
        futtat("bash '" + kodDir + "update.sh' update" + (mindenkepp ? " --force" : "")
               + " --pacman '" + nevek.join(",") + "' --aur " + lista.A.length + " --flatpak " + lista.F.length)
    }
    function bezarEredmeny() {
        allapot = {}
        futtat("bash '" + kodDir + "clear.sh'")
    }
    function vedd(t) { return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;") }
    // the differing end of the versions: old red, new green (bold); the common start plain
    function verziok(regi, uj) {
        var i = 0
        while (i < regi.length && i < uj.length && regi[i] === uj[i]) i++
        if (i < regi.length || i < uj.length) {
            while (i > 0 && ".-:+_~".indexOf(regi[i - 1]) < 0) i--
        }
        var reszlet = function (v, szin, vastag) {
            var marad = v.substring(i)
            if (!marad) return vedd(v)
            var k = vedd(marad)
            if (vastag) k = "<b>" + k + "</b>"
            return vedd(v.substring(0, i)) + "<font color='" + szin + "'>" + k + "</font>"
        }
        return reszlet(regi, "#ff7b7b", false) + "&nbsp;&nbsp;→&nbsp;&nbsp;" + reszlet(uj, "#3df58a", true)
    }
    function idez(t) { return "'" + String(t).replace(/'/g, "'\\''") + "'" }
    function ertesit(uj) {
        var most = {}, ujTetel = false
        ;["P", "A", "F"].forEach(function (k) {
            uj[k].forEach(function (e) {
                var kulcs = k + "|" + e.nev + "|" + e.ujv
                most[kulcs] = true
                if (!ertesitve[kulcs]) ujTetel = true
            })
        })
        ertesitve = most
        if (!ujTetel || frissul) return
        var db = uj.P.length + uj.A.length + uj.F.length
        var reszek = []
        if (uj.P.length) reszek.push("Arch: " + uj.P.length)
        if (uj.A.length) reszek.push("AUR: " + uj.A.length)
        if (uj.F.length) reszek.push("Flatpak: " + uj.F.length)
        // once for every copy of this widget (code/notify.sh keeps what was already said)
        futtat("bash '" + kodDir + "notify.sh' " + idez(Object.keys(most).sort().join(" ")) + " "
               + idez(db + (db === 1 ? tr(" update") : alak(tr(" updates"), db))) + " " + idez(reszek.join(", ")) + " "
               + idez(tr("Show")) + " " + idez(tr("Update all")))
    }
    function nyit(k) { var n = Object.assign({}, nyitva); n[k] = !n[k]; nyitva = n }

    // When to look (user 12-01, set in PlunderGear: Desktop -> Panel -> the gear): ../code/settings.sh
    //   start  = once right after the panel starts (login) - goes with any of the next
    //   repeat = hourly | custom (every N minutes / hours) | none;   no start + none = only by hand
    property var beallitas: ({ start: true, repeat: "hourly" })
    property bool beallitasMegvan: false
    property double ellenorzesIdeje: 0
    readonly property double indulasIdeje: Date.now()
    readonly property bool indulaskor: beallitas.start !== false
    readonly property string ismetles: beallitas.repeat || "hourly"
    readonly property bool kezzel: !indulaskor && ismetles === "none"
    readonly property double idokoz: ismetles === "hourly" ? 3600000
        : ismetles === "custom" ? Math.max(1, Number(beallitas.every) || 1) * (beallitas.unit === "minutes" ? 60000 : 3600000)
        : 0
    function olvasBeallitas(szoveg) {
        var b = { start: true, repeat: "hourly" }
        try { if (szoveg.trim()) b = JSON.parse(szoveg) } catch (e) {}
        if (b.repeat === undefined && b.mode !== undefined) {          // the first version's one setting
            b.start = b.mode !== "off"
            b.repeat = b.mode === "hourly" || b.mode === "custom" ? b.mode : "none"
        }
        beallitas = b
        if (!beallitasMegvan) {                // the first read: the look at start (when it is wanted)
            beallitasMegvan = true
            if (indulaskor) ellenoriz()
        }
    }
    function olvasd() { futtat("bash '" + kodDir + "settings.sh'"); futtat("bash '" + kodDir + "appver.sh'") }
    // a newer PlunderGear itself (the app's own update check writes it; user 12-06)
    property var ujApp: ({})
    function menj(hova) { futtat("bash '" + kodDir + "go.sh' " + hova); root.expanded = false; root.tobb = false }
    property string pillanat: ""          // Snapshot now: "" / "run" / "done" / "failed"
    property bool tobb: false             // the "⋯" places shown
    Timer { interval: 6000; running: root.pillanat === "done"; onTriggered: root.pillanat = "" }
    Timer { interval: 1500; running: true; onTriggered: root.olvasd() }
    // once a minute: the settings again (a change in PlunderGear counts at once) + is a look due
    Timer {
        interval: 60 * 1000; running: true; repeat: true
        onTriggered: {
            root.olvasd()
            // a look that never came back: not "Looking…" for ever
            if (root.keres && Date.now() - root.keresOta > 12 * 60 * 1000) root.keres = false
            // a schedule without the look at start counts from when the panel started
            if (root.ellenorzesIdeje === 0) root.ellenorzesIdeje = root.indulasIdeje
            if (root.idokoz > 0 && Date.now() - root.ellenorzesIdeje >= root.idokoz)
                root.ellenoriz()
        }
    }
    // opening the panel looks again when the list is older than 15 minutes - unless looking is off
    onExpandedChanged: if (root.expanded && !kezzel && Date.now() - ellenorzesIdeje > 15 * 60 * 1000) ellenoriz()
    Timer { id: ujraIdozito; interval: 60 * 1000; onTriggered: root.ellenoriz() }
    // an update finished in PlunderGear's window (or anywhere that touches the stamp): the list is looked at
    // again, so it never shows what is already in (user 12-01)
    property string belyeg: "?"
    property double listaLatott: 0
    function olvasBelyeg(ki) {
        var sorok = ki.split("\n")
        // the window found updates (user 12-06): its list here at once, unless a look runs here now
        var lst = sorok.filter(function (x) { return x.indexOf("LIST ") === 0 })
        sorok = sorok.filter(function (x) { return x.indexOf("LIST ") !== 0 })
        if (lst.length) {
            var p = lst[0].trim().split(" ")
            var mikor = Number(p[2]) * 1000
            if (p[1] === "app" && mikor > ellenorzesIdeje && mikor !== listaLatott && !keres && !frissul) {
                listaLatott = mikor
                futtat("bash '" + kodDir + "shared.sh'")
            }
        }
        var b = (sorok[0] || "").trim()
        if (b !== "busy" && !dolgozik && !keres) {       // in the middle of one: looked at once it is over
            if (belyeg !== "?" && b !== belyeg) ellenoriz()
            belyeg = b
        }
        // the window's run: only while it keeps talking (a window that died leaves no endless bar)
        var a = {}
        var m = (sorok[1] || "").match(/^(\d+) (.*)$/)
        if (m && Number(m[1]) < 900) { try { a = JSON.parse(m[2]) } catch (e) { a = {} } }
        appAllapot = a
    }
    Timer {
        interval: root.appFrissul ? 1000 : 5000; running: true; repeat: true; triggeredOnStart: true
        onTriggered: root.futtat("bash '" + root.kodDir + "stamp.sh'")
    }
    // a run in progress (also one started before a panel restart - read once at start): every second
    Timer {
        interval: 1000; repeat: true; triggeredOnStart: true
        running: root.frissul || root.elsoAllapot
        onTriggered: root.futtat("bash '" + root.kodDir + "status.sh'")
    }

    compactRepresentation: MouseArea {
        id: gomb
        hoverEnabled: true
        // left click: the panel; right click: look again now (instead of KDE's own menu)
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onPressed: (eger) => { eger.accepted = true }
        onClicked: (eger) => {
            if (eger.button === Qt.RightButton) root.ellenoriz()
            else root.expanded = !root.expanded
        }
        Layout.minimumWidth: Kirigami.Units.iconSizes.medium
        Layout.preferredWidth: Kirigami.Units.iconSizes.medium
        readonly property bool kiemel: root.osszes > 0 || root.dolgozik
        Rectangle {
            anchors.fill: parent
            anchors.margins: Math.round(Kirigami.Units.smallSpacing / 2)
            radius: Kirigami.Units.cornerRadius
            color: root.kiemelSzin
            opacity: gomb.kiemel ? 0.9 : (gomb.containsMouse || root.expanded ? 0.2 : 0)
        }
        Kirigami.Icon {
            id: ikon
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: Qt.resolvedUrl("../icons/updates.svg")
            color: gomb.kiemel ? root.kiemelSzoveg : root.ikonSzin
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
                running: root.keres || root.dolgozik
                loops: Animation.Infinite
                onRunningChanged: if (!running) ikon.opacity = 1
                NumberAnimation { to: 0.35; duration: 600; easing.type: Easing.InOutQuad }
                NumberAnimation { to: 1; duration: 600; easing.type: Easing.InOutQuad }
            }
        }
        // updating (here or in PlunderGear's window): a thin bar along the bottom shows how far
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
                width: parent.width * Math.max(0.05, root.hal.frac || 0)
                height: parent.height
                radius: 1.5
                color: root.cFg
                Behavior on width { NumberAnimation { duration: 300 } }
            }
        }
        // count (or "!" when a restart is needed) in the bottom right corner
        Rectangle {
            readonly property bool ujra: root.fut === "done" && !!root.allapot.restart
            visible: ((root.osszes > 0 && !root.dolgozik) || ujra)
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 1
            height: Math.round(Kirigami.Units.iconSizes.small * 0.75)
            width: Math.max(height, szam.implicitWidth + 4)
            radius: height / 2
            color: ujra ? root.cWarn : root.kiemelSzoveg
            PlasmaComponents.Label {
                id: szam
                anchors.centerIn: parent
                text: parent.ujra ? "!" : (root.osszes > 99 ? "99+" : root.osszes)
                font.pixelSize: Math.round(parent.height * 0.8)
                font.bold: true
                color: parent.ujra ? root.kiemelSzoveg : root.kiemelSzin
            }
        }
    }

    // ---------------------------------------------------------------- the panel's parts
    component Felirat: Text {
        font.family: root.font
        color: root.cFg
        font.pixelSize: 13
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    component Kartya: Rectangle {
        color: root.cBgAlt
        radius: 12
        border.width: 1
        border.color: Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.14)
        Layout.fillWidth: true
    }
    // PlunderGear's chip button; "fo" = the big filled accent one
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
            font.weight: chip.fo ? Font.Bold : Font.DemiBold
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

    fullRepresentation: Item {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 22
        // exactly as tall as what it shows: Plasma remembers the popup's last size, and one from when there was
        // little to show left no room for the list (user 12-07)
        readonly property real kell: Math.min(Kirigami.Units.gridUnit * 28, oszlop.implicitHeight + 32)
        Layout.preferredHeight: kell
        Layout.minimumHeight: kell
        Layout.maximumHeight: kell
        Layout.minimumWidth: Kirigami.Units.gridUnit * 18

        Rectangle {                    // PlunderGear's own background over Plasma's popup
            anchors.fill: parent
            anchors.margins: -Kirigami.Units.smallSpacing
            color: root.cBg
            radius: 14
        }

        ColumnLayout {
            id: oszlop
            anchors.fill: parent
            anchors.margins: 12
            spacing: 12

            // header: name, count, when
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ColumnLayout {
                    spacing: 2
                    Layout.fillWidth: true
                    Felirat {
                        text: tr("PLUNDERGEAR UPDATE")
                        color: root.cAccent
                        font.pixelSize: 11
                        font.weight: Font.Bold
                        font.letterSpacing: 2
                    }
                    Felirat {
                        Layout.fillWidth: true
                        font.pixelSize: 22
                        font.weight: Font.Bold
                        text: root.frissul ? tr("Updating…") : root.appFrissul ? tr("Updating in PlunderGear…")
                            : root.osszes > 0 ? root.osszes + (root.osszes === 1 ? tr(" update") : alak(tr(" updates"), root.osszes))
                            : root.hibas ? tr("Couldn't look for updates")
                            : root.voltEllenorzes ? tr("Up to date") : tr("Updates")
                        wrapMode: Text.WordWrap
                    }
                    Felirat {
                        Layout.fillWidth: true
                        color: root.cDim
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap          // two lines in most languages
                        text: root.keres ? tr("Looking for updates…")
                            : (root.voltEllenorzes ? tr("Checked at ") + root.utoljara : tr("Not checked yet"))
                              + (root.kezzel ? tr("  ·  automatic looks are off") : "")
                    }
                }
                Chip {
                    text: tr("Check now")
                    tiltott: root.keres || root.dolgozik
                    Layout.alignment: Qt.AlignTop
                    onKattint: root.ellenoriz()
                }
            }

            // looking for updates: a bar that runs back and forth
            Rectangle {
                id: keresSav
                visible: root.keres && !root.dolgozik
                Layout.fillWidth: true
                height: 4
                radius: 2
                color: root.cRaised
                clip: true
                Rectangle {
                    id: futo
                    width: keresSav.width * 0.3
                    height: parent.height
                    radius: 2
                    color: root.cAccent
                    SequentialAnimation on x {
                        running: keresSav.visible
                        loops: Animation.Infinite
                        NumberAnimation { from: -futo.width; to: keresSav.width; duration: 1100; easing.type: Easing.InOutQuad }
                    }
                }
            }

            // a new Arch news item asks for a step by hand: said BEFORE anything is changed
            Kartya {
                visible: root.fut === "news"
                implicitHeight: hirOszlop.implicitHeight + 24
                border.color: root.cWarn
                color: Qt.rgba(240 / 255, 180 / 255, 41 / 255, 0.08)
                ColumnLayout {
                    id: hirOszlop
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8
                    Felirat { text: tr("READ THE ARCH NEWS FIRST"); color: root.cWarn; font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 1.5 }
                    Felirat {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: root.allapot.news ? "“" + root.allapot.news.title + tr("” asks for a step by hand. Nothing was changed yet.") : ""
                    }
                    RowLayout {
                        spacing: 8
                        Chip { text: tr("Read it"); onKattint: Qt.openUrlExternally(root.allapot.news.link) }
                        Chip { text: tr("Update anyway"); onKattint: root.frissitMind(true) }
                        Item { Layout.fillWidth: true }
                        Chip { text: tr("Later"); onKattint: root.bezarEredmeny() }
                    }
                }
            }

            // progress of the running Update all
            Kartya {
                visible: root.dolgozik
                implicitHeight: haladas.implicitHeight + 24
                ColumnLayout {
                    id: haladas
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Felirat { Layout.fillWidth: true; font.weight: Font.DemiBold; text: tr(root.hal.step || "Starting") }
                        Felirat { color: root.cAccent; font.weight: Font.Bold; text: Math.round((root.hal.frac || 0) * 100) + "%" }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 8
                        radius: 4
                        color: root.cRaised
                        Rectangle {
                            width: parent.width * Math.max(0.02, root.hal.frac || 0)
                            height: parent.height
                            radius: 4
                            color: root.cAccent
                            Behavior on width { NumberAnimation { duration: 300 } }
                        }
                    }
                    Felirat {                  // the window's run has its details in the window
                        visible: root.appFrissul && !root.frissul
                        color: root.cDim
                        font.pixelSize: 12
                        text: tr("Running in PlunderGear's window")
                    }
                    Felirat {
                        visible: root.frissul
                        color: root.cDim
                        font.pixelSize: 12
                        text: (root.naplo ? tr("▾  Hide details") : tr("▸  Show details")) + tr("  ·  you can close this, it goes on")
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.naplo = !root.naplo }
                    }
                    Rectangle {
                        visible: root.naplo
                        Layout.fillWidth: true
                        Layout.preferredHeight: 140
                        color: root.cBg
                        radius: 8
                        clip: true
                        ListView {
                            id: naploLista
                            anchors.fill: parent
                            anchors.margins: 8
                            model: root.allapot.log || []
                            onCountChanged: positionViewAtEnd()
                            delegate: Felirat {
                                required property var modelData
                                width: naploLista.width
                                text: modelData
                                font.family: "monospace"
                                font.pixelSize: 11
                                color: root.cDim
                            }
                        }
                    }
                }
            }

            // the finished run: how it went (+ restart when a new kernel came)
            Kartya {
                visible: root.fut === "done" || root.fut === "failed"
                implicitHeight: eredmeny.implicitHeight + 24
                border.color: root.fut === "failed" ? root.cDanger : (root.allapot.restart ? root.cWarn : root.cAccent)
                ColumnLayout {
                    id: eredmeny
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8
                    Felirat {
                        font.pixelSize: 15
                        font.weight: Font.Bold
                        color: root.fut === "failed" ? root.cDanger : (root.allapot.restart ? root.cWarn : root.cAccent)
                        text: root.fut === "failed" ? tr("The update did not finish")
                            : root.allapot.restart ? tr("Updated – restart needed") : tr("All updated")
                    }
                    Felirat { Layout.fillWidth: true; wrapMode: Text.Wrap; text: root.allapot.message || "" }
                    RowLayout {
                        spacing: 8
                        Chip {
                            visible: root.fut === "done" && !!root.allapot.restart && !root.biztos
                            text: tr("Restart now")
                            onKattint: root.biztos = true
                        }
                        Felirat {
                            visible: root.biztos
                            text: tr("Save your work first.")
                            color: root.cWarn
                        }
                        Chip {
                            visible: root.biztos
                            text: tr("Restart")
                            onKattint: root.futtat("systemctl reboot")
                        }
                        Chip {
                            visible: root.biztos
                            text: tr("Not yet")
                            onKattint: root.biztos = false
                        }
                        Chip {
                            visible: root.fut === "failed"
                            text: tr("Open PlunderGear")
                            onKattint: root.futtat("systemd-run --user --collect --quiet --unit=plundergear-open-" + Date.now()
                                                   + " bash '" + root.kodDir + "open.sh'")
                        }
                        Item { Layout.fillWidth: true }
                        Chip { visible: !root.biztos; text: tr("OK"); onKattint: root.bezarEredmeny() }
                    }
                }
            }

            // the list, one card per source
            QQC.ScrollView {
                id: gorgeto
                Layout.fillWidth: true
                Layout.fillHeight: true
                // as tall as the list (the panel grows with it, up to its limit) - it was squeezed to 3 rows
                Layout.preferredHeight: Math.min(contentHeight, Kirigami.Units.gridUnit * 18)
                visible: !root.dolgozik || root.osszes > 0
                QQC.ScrollBar.horizontal.policy: QQC.ScrollBar.AlwaysOff
                contentWidth: availableWidth
                ColumnLayout {
                    width: gorgeto.availableWidth
                    spacing: 8
                    Repeater {
                        model: root.forrasok
                        delegate: Kartya {
                            id: forrasKartya
                            required property var modelData
                            readonly property var elemek: root.lista[modelData.k]
                            readonly property string hiba: root.hibak[modelData.k] || ""
                            readonly property int maradt: root.marad(elemek)
                            readonly property bool nyitott: root.nyitva[modelData.k] && elemek.length > 0
                            visible: maradt > 0 || (hiba !== "" && !root.dolgozik)
                            implicitHeight: belso.implicitHeight + 20
                            ColumnLayout {
                                id: belso
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 6
                                RowLayout {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 20
                                    spacing: 8
                                    Felirat {
                                        text: forrasKartya.modelData.nev
                                        color: forrasKartya.hiba !== "" ? root.cDanger : root.cAccent
                                        font.pixelSize: 11
                                        font.weight: Font.Bold
                                        font.letterSpacing: 1.5
                                    }
                                    Rectangle {            // count pill
                                        visible: forrasKartya.elemek.length > 0
                                        implicitWidth: db.implicitWidth + 14
                                        implicitHeight: 18
                                        radius: 9
                                        color: Qt.rgba(34 / 255, 211 / 255, 172 / 255, 0.16)
                                        Felirat { id: db; anchors.centerIn: parent; text: forrasKartya.maradt; font.pixelSize: 11; font.weight: Font.Bold; color: root.cAccent }
                                    }
                                    Felirat { Layout.fillWidth: true; text: forrasKartya.modelData.alcim; color: root.cDim; font.pixelSize: 12 }
                                    Felirat {
                                        visible: forrasKartya.elemek.length > 0
                                        text: forrasKartya.nyitott ? "▾" : "▸"
                                        color: root.cDim
                                    }
                                }
                                Felirat {
                                    visible: forrasKartya.hiba !== ""
                                    Layout.fillWidth: true
                                    wrapMode: Text.Wrap
                                    color: root.cDanger
                                    text: tr("Could not look: ") + tr(forrasKartya.hiba)
                                }
                                Repeater {
                                    model: forrasKartya.nyitott ? forrasKartya.elemek : []
                                    // name, the versions right under it (user 12-01: side by side they sat too far apart)
                                    delegate: ColumnLayout {
                                        id: sor
                                        required property var modelData
                                        readonly property bool kesz: root.keszek.indexOf(modelData.nev) >= 0
                                        Layout.fillWidth: true
                                        Layout.topMargin: 2
                                        spacing: 1
                                        // put in: fades, then the others close up
                                        opacity: kesz ? 0 : 1
                                        visible: opacity > 0.01
                                        Behavior on opacity { NumberAnimation { duration: 350 } }
                                        Felirat { Layout.fillWidth: true; text: modelData.nev; font.weight: Font.DemiBold }
                                        Felirat {
                                            Layout.fillWidth: true
                                            textFormat: Text.StyledText
                                            text: root.verziok(modelData.regi, modelData.ujv)
                                            font.pixelSize: 12
                                            color: root.cDim
                                        }
                                    }
                                }
                            }
                            MouseArea {                    // the header row folds the card
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                height: 34
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.nyit(forrasKartya.modelData.k)
                            }
                        }
                    }
                    Felirat {                       // nothing waiting
                        visible: root.voltEllenorzes && root.osszes === 0 && Object.keys(root.hibak).length === 0
                        Layout.fillWidth: true
                        Layout.topMargin: 20
                        horizontalAlignment: Text.AlignHCenter
                        color: root.cDim
                        text: tr("Nothing to update – all shipshape.")
                    }
                }
            }

            // a newer PlunderGear: installed from its Settings (user 12-06)
            Kartya {
                visible: !!root.ujApp.version
                implicitHeight: ujAppSor.implicitHeight + 24
                border.color: root.cAccent
                RowLayout {
                    id: ujAppSor
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 10
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Felirat { text: tr("PlunderGear ") + (root.ujApp.version || "") + tr(" is out"); font.weight: Font.Bold; color: root.cAccent }
                        Felirat { text: tr("You have ") + (root.ujApp.current || "") + tr(". See what's new and install it."); color: root.cDim; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.Wrap }
                    }
                    Chip { text: tr("Install…"); onKattint: root.menj("settings:system") }
                }
            }

            // Update all (wide) + Open PlunderGear (user 12-06: Snapshot and the "⋯" places taken out)
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Chip {
                    visible: root.osszes > 0 || root.dolgozik      // nothing to update: no dead button
                    Layout.fillWidth: true
                    fo: true
                    text: root.frissul ? tr("Updating…") : root.appFrissul ? tr("Updating in PlunderGear…") : tr("Update all")
                    tiltott: root.dolgozik || root.keres || root.osszes === 0
                    onKattint: root.frissitMind(false)
                }
                Chip { text: root.osszes > 0 || root.dolgozik ? tr("Open") : tr("Open PlunderGear"); onKattint: root.menj("") }
            }


        }
    }
}
