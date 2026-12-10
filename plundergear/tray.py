# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The tray icon (Dry dock -> Updates switch): PlunderGear's own Plasma widget in the system tray.

Built on the user's hu.ikraja.frissites panel button: checks every hour, lights up with the count, a click
lists the updates (old version red, new green), "Update in PlunderGear" opens Dry dock -> Updates.
On = the widget installed for this user (kpackagetool6) + its id in the tray's extraItems / shownItems;
off = taken out of the tray and uninstalled. Plasma reads the tray's list only when it starts, so the
panel restarts once (the reinstall script did the same)."""

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Tuple

ID = "hu.ikraja.plundergear.updates"
SRC = Path(__file__).resolve().parent / "assets" / "plasmoid" / ID
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
INSTALLED = DATA / "plasma" / "plasmoids" / ID
APPLETSRC = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "plasma-org.kde.plasma.desktop-appletsrc"
LAUNCH = DATA / "plundergear" / "launch"


def available() -> bool:
    return bool(shutil.which("kpackagetool6") and shutil.which("kwriteconfig6"))


def on_kde() -> bool:
    """This session is KDE Plasma (the widget lives on its panel). PLUNDERGEAR_FAKE_DESKTOP=GNOME: dev aid."""
    desk = os.environ.get("PLUNDERGEAR_FAKE_DESKTOP") or os.environ.get("XDG_CURRENT_DESKTOP", "")
    return "KDE" in desk.upper().split(":") and available()


def _trays() -> List[Tuple[str, str]]:
    """(containment, applet) of every system tray in the panels' config."""
    try:
        text = APPLETSRC.read_text(errors="replace")
    except OSError:
        return []
    out = []
    for m in re.finditer(r"^\[Containments\]\[(\d+)\]\[Applets\]\[(\d+)\]\n((?:[^\[\n].*\n?)*)", text, re.M):
        if re.search(r"^plugin=org\.kde\.plasma\.systemtray$", m.group(3), re.M):
            out.append((m.group(1), m.group(2)))
    return out


def _read(tray, key) -> List[str]:
    out = subprocess.run(["kreadconfig6", "--file", APPLETSRC.name, "--group", "Containments", "--group", tray[0],
                          "--group", "Applets", "--group", tray[1], "--group", "General", "--key", key],
                         capture_output=True, text=True).stdout.strip()
    return [x for x in out.split(",") if x]


def _write(tray, key, items: List[str]):
    subprocess.run(["kwriteconfig6", "--file", APPLETSRC.name, "--group", "Containments", "--group", tray[0],
                    "--group", "Applets", "--group", tray[1], "--group", "General", "--key", key, ",".join(items)])


def _js(script: str) -> str:
    """Runs a Plasma desktop script (adds / removes / orders panel widgets); its print() output."""
    from plundergear.plasma import NO_SCREEN, screen_on
    if not screen_on():                 # Plasma on a placeholder screen can crash on a script
        return NO_SCREEN
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell", "evaluateScript",
                            GLib.Variant("(s)", (script,)), GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE,
                            30000, None)
        return res.unpack()[0]
    except GLib.Error as e:
        return f"ERROR {e.message}"


# Our widget goes right before the system tray, on the first panel that has one: always the left edge of
# the tray icons, never squeezed between them (in the tray itself it overlapped its neighbours).
PLACE = """
var id = "%s"; var done = false; var p = panels();
for (var i = 0; i < p.length && !done; i++) {
    var w = p[i].widgets(); var tray = -1, have = null;
    for (var j = 0; j < w.length; j++) {
        if (w[j].type == "org.kde.plasma.systemtray") tray = w[j].id;
        if (w[j].type == id) have = w[j];
    }
    if (tray < 0) continue;
    if (!have) have = p[i].addWidget(id);
    p[i].currentConfigGroup = ["General"];
    var order = String(p[i].readConfig("AppletOrder", "")).split(";").filter(function (x) { return x != ""; });
    if (order.length == 0) order = p[i].widgets().map(function (x) { return String(x.id); });
    order = order.filter(function (x) { return x != String(have.id); });
    var at = order.indexOf(String(tray)); if (at < 0) at = order.length;
    // Updates comes first of the panel buttons: in front of Keep awake / Do not disturb sitting by the tray
    var kind = {}; p[i].widgets().forEach(function (x) { kind[String(x.id)] = x.type; });
    var ours = /^hu\\.ikraja\\.(plundergear\\.keepawake|plundergear\\.dnd|caffeine|dnd)$/;
    while (at > 0 && ours.test(kind[order[at - 1]] || "")) at--;
    order.splice(at, 0, String(have.id));
    print("ORDER " + p[i].id + " " + order.join(";") + "\\n");
    done = true;
}
if (!done) print("NOTRAY");
""" % ID
REMOVE = """
var p = panels();
for (var i = 0; i < p.length; i++) { var w = p[i].widgets();
    for (var j = 0; j < w.length; j++) if (w[j].type == "%s") w[j].remove(); }
print("OK");
""" % ID


def enabled() -> bool:
    return INSTALLED.is_dir() and re.search(rf"^plugin={re.escape(ID)}$", APPLETSRC.read_text(errors="replace")
                                            if APPLETSRC.exists() else "", re.M) is not None


def _tray_copies() -> List[str]:
    """The group names of our widget's copies inside a system tray ("[Containments][2][Applets][7][Applets][35]"):
    an earlier version sat there, and taking it out of the tray's lists left the copy running - it looked for
    updates and spoke at login next to the panel's one (user 12-10: two notifications)."""
    try:
        text = APPLETSRC.read_text(errors="replace")
    except OSError:
        return []
    return [m.group(1) for m in re.finditer(
        r"^(\[Containments\]\[\d+\]\[Applets\]\[\d+\]\[Applets\]\[\d+\])\n((?:[^\[\n].*\n?)*)", text, re.M)
        if re.search(rf"^plugin={re.escape(ID)}$", m.group(2), re.M)]


def _drop_tray_copies():
    """Our copies inside a tray out of the panels' config, with their own groups (only while Plasma is stopped:
    it writes the file back when it quits)."""
    heads = _tray_copies()
    if not heads:
        return
    out, skip = [], False
    for line in APPLETSRC.read_text(errors="replace").splitlines(keepends=True):
        if line.startswith("["):
            skip = any(line.startswith(h) for h in heads)
        if not skip:
            out.append(line)
    tmp = APPLETSRC.with_name(APPLETSRC.name + ".plundergear-tmp")
    tmp.write_text("".join(out))
    os.chmod(tmp, APPLETSRC.stat().st_mode & 0o777)
    os.replace(tmp, APPLETSRC)


def _clean_tray_lists():
    """An earlier version sat inside the tray - take it out of the tray's lists, and its copy out of the tray."""
    for t in _trays():
        for key in ("extraItems", "shownItems", "hiddenItems"):
            items = _read(t, key)
            if ID in items:
                _write(t, key, [x for x in items if x != ID])
    _drop_tray_copies()


def _restart_shell(change):
    """Plasma writes its config back when it quits - so: stop it, change the file, start it again."""
    subprocess.run(["systemctl", "--user", "reset-failed", "plasma-plasmashell.service"], capture_output=True)
    if subprocess.run(["systemctl", "--user", "stop", "plasma-plasmashell.service"]).returncode != 0:
        subprocess.run(["kquitapp6", "plasmashell"], capture_output=True)
    time.sleep(2)
    change()
    if subprocess.run(["systemctl", "--user", "start", "plasma-plasmashell.service"]).returncode != 0:
        subprocess.Popen(["plasmashell"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)


def _launch_command() -> List[str]:
    """How the icon starts PlunderGear: the installed command, else this very copy (Development)."""
    if shutil.which("plundergear") and not os.environ.get("PLUNDERGEAR_APPID"):
        return ["plundergear"]
    # this very copy's start script, wherever it is run from (not argv[0]: "-c" when a tool imports us)
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "plundergear.py")]


def enable() -> str:
    """"" when it worked, else what went wrong (in words)."""
    if not available():
        return "This needs KDE Plasma 6."
    LAUNCH.parent.mkdir(parents=True, exist_ok=True)
    LAUNCH.write_text("\n".join(_launch_command()) + "\n")
    flag = "-u" if INSTALLED.is_dir() else "-i"
    p = subprocess.run(["kpackagetool6", "-t", "Plasma/Applet", flag, str(SRC)], capture_output=True, text=True)
    if p.returncode != 0:
        return "The tray icon could not be installed: " + (p.stderr or p.stdout).strip()[:200]
    out = _js(PLACE)
    if "NOTRAY" in out or "ORDER " not in out:
        return "No panel with a system tray found."
    orders = re.findall(r"ORDER (\d+) ([0-9;]+)", out)

    def change():
        _clean_tray_lists()
        for panel, order in orders:
            subprocess.run(["kwriteconfig6", "--file", APPLETSRC.name, "--group", "Containments", "--group", panel,
                            "--group", "General", "--key", "AppletOrder", order])
    _restart_shell(change)
    return ""


def disable() -> str:
    _js(REMOVE)
    if any(ID in _read(t, k) for t in _trays() for k in ("extraItems", "shownItems")) or _tray_copies():
        _restart_shell(_clean_tray_lists)
    if INSTALLED.is_dir():
        subprocess.run(["kpackagetool6", "-t", "Plasma/Applet", "-r", ID], capture_output=True)
    return ""


# ------------------------------------------------------------------ when the widget looks for updates
# user 12-01: the gear on the Desktop panel tile. The widget reads this file once a minute (code/settings.sh).
CHECK_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "plundergear" / "update-check.json"
REPEATS = ("hourly", "custom", "none")
_OLD_MODE = {"start": (True, "none"), "hourly": (True, "hourly"), "custom": (True, "custom"), "off": (False, "none")}


def check_settings() -> dict:
    """{"start": bool (look when the computer starts), "repeat": hourly | custom | none, "every": N,
    "unit": minutes | hours} - at start + hourly when not set; the first version's "mode" is read too."""
    import json
    d = {"start": True, "repeat": "hourly", "every": 3, "unit": "hours"}
    try:
        got = json.loads(CHECK_FILE.read_text())
        if got.get("mode") in _OLD_MODE and "repeat" not in got:
            d["start"], d["repeat"] = _OLD_MODE[got["mode"]]
        if isinstance(got.get("start"), bool):
            d["start"] = got["start"]
        if got.get("repeat") in REPEATS:
            d["repeat"] = got["repeat"]
        if isinstance(got.get("every"), int) and got["every"] > 0:
            d["every"] = got["every"]
        if got.get("unit") in ("minutes", "hours"):
            d["unit"] = got["unit"]
    except (OSError, ValueError, AttributeError):
        pass
    return d


def set_check_settings(start: bool, repeat: str, every: int, unit: str):
    import json
    CHECK_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CHECK_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"start": bool(start), "repeat": repeat if repeat in REPEATS else "hourly",
                               "every": max(1, int(every)),
                               "unit": unit if unit in ("minutes", "hours") else "hours"}) + "\n")
    os.replace(tmp, CHECK_FILE)


def check_summary(d: dict = None) -> str:
    d = d or check_settings()
    again = ""
    if d["repeat"] == "hourly":
        again = "every hour"
    elif d["repeat"] == "custom":
        n = d["every"]
        if d["unit"] == "minutes":
            again = "every minute" if n == 1 else f"every {n} minutes"
        else:
            again = "every hour" if n == 1 else f"every {n} hours"
    if d["start"]:
        return f"Looks when the computer starts and {again}" if again else "Looks when the computer starts"
    return f"Looks {again}" if again else "Looks only when you ask"


# ------------------------------------------------------------------ the panel buttons' colour (user 12-01)
LOOK_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "plundergear" / "panel-look.json"


def button_colours() -> str:
    """'plundergear' (the teal, default) or 'theme' (the desktop theme's highlight) - every panel button reads it."""
    import json
    try:
        return "theme" if json.loads(LOOK_FILE.read_text()).get("colors") == "theme" else "plundergear"
    except (OSError, ValueError, AttributeError):
        return "plundergear"


def _look_file() -> dict:
    import json
    try:
        d = json.loads(LOOK_FILE.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _look_write(**kv):
    import json
    d = _look_file()
    d.update(kv)
    LOOK_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOOK_FILE.write_text(json.dumps(d) + "\n")


COLOURS_JS = """
var key = "%s"; var v = "%s"; var n = 0;
var all = panels().concat(desktops());
for (var i = 0; i < all.length; i++) {
    var ws = all[i].widgets();
    for (var j = 0; j < ws.length; j++) {
        if (ws[j].type.indexOf("hu.ikraja.plundergear.") === 0) {
            ws[j].currentConfigGroup = ["General"];
            ws[j].writeConfig(key, v);
            n++;
        }
    }
}
print(n);
"""


def set_button_colours(which: str):
    """Saved for buttons added later, and written into every PlunderGear button now: they change at once
    (user 12-02: they only changed after being switched off and on - the 30 s file check never came)."""
    v = "theme" if which == "theme" else "plundergear"
    _look_write(colors=v)
    if on_kde():
        from plundergear import plasma
        plasma.update_installed()           # buttons from before this setting existed get it (next Plasma start)
        _js(COLOURS_JS % ("colors", v))


def set_button_icons(mint: bool):
    """PlunderOS > Glowing mint icons (user 12-04): the panel buttons' icons in glowing mint too (or plain)."""
    v = "mint" if mint else ""
    _look_write(icons=v)
    if on_kde():
        from plundergear import plasma
        plasma.update_installed()           # buttons older than this setting: from the next Plasma start
        _js(COLOURS_JS % ("icons", v))
