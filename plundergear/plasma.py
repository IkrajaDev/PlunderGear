# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The desktop as Plasma has it right now (panels, their widgets in order, desktop widgets, wallpaper, virtual
desktops, window focus) and the steps that turn it into a changed copy (Rigging -> Desktop).

Read + write go through plasmashell's own scripting (evaluateScript over D-Bus), so it is what Plasma really
shows, not a guess from its files. Only the ORDER of a panel's widgets can't be set by a script: Plasma writes
its own order back when it quits - so for that plasmashell is stopped, AppletOrder written, started again."""

import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
PLASMOID_DIRS = [DATA / "plasma/plasmoids", Path("/usr/share/plasma/plasmoids")]

EDGES = ["bottom", "top", "left", "right"]
HIDING = [("none", "Always shown"), ("autohide", "Auto-hide"), ("dodgewindows", "Dodge windows"),
          ("windowsgobelow", "Windows go over it")]
HIDING_NOTE = {"none": "Always there; windows stop at its edge.",
               "autohide": "Hidden until the mouse touches the edge.",
               "dodgewindows": "Shown, but slides away when a window would cover it.",
               "windowsgobelow": "Always there; windows can cover it."}
ALIGN = ["left", "center", "right"]
OPACITY = [("adaptive", "Adaptive"), ("opaque", "Opaque"), ("translucent", "Translucent")]
LENGTH = [("fill", "Whole edge"), ("fit", "As long as its contents"), ("custom", "Set length")]


@dataclass
class PWidget:
    id: int                 # Plasma's applet id; a new one (not applied yet) has a negative id
    type: str
    expanding: bool = True  # a spacer: fills the free room (True) or keeps a set length


@dataclass
class Panel:
    id: int
    location: str = "bottom"
    height: int = 44
    hiding: str = "none"
    alignment: str = "center"
    floating: bool = True
    opacity: str = "adaptive"
    length_mode: str = "fill"
    min_length: int = 0
    max_length: int = 0
    screen: int = 0
    widgets: List[PWidget] = field(default_factory=list)


@dataclass
class DWidget:
    id: int
    type: str
    x: int
    y: int
    w: int
    h: int
    config: Dict[str, str] = field(default_factory=dict)    # our Dashboard's settings (General group)


@dataclass
class Layout:
    screen_w: int = 1920
    screen_h: int = 1080
    wallpaper: str = ""
    panels: List[Panel] = field(default_factory=list)
    desk_id: int = 0                 # the first screen's desktop containment
    desk_widgets: List[DWidget] = field(default_factory=list)
    vdesks: int = 1
    vrows: int = 1
    focus_mouse: bool = False
    accent: Tuple[int, int, int] = (61, 174, 233)
    panel_rgb: Tuple[int, int, int] = (32, 35, 38)
    known: List[str] = field(default_factory=list)   # every widget type Plasma can add
    ok: bool = True
    error: str = ""


# ------------------------------------------------------------------ talking to Plasma / KWin
def screen_on() -> bool:
    """A monitor is connected and on. With every monitor off (or unplugged) Plasma runs on a placeholder
    screen, and a desktop script asking it about panels / screens CRASHED plasmashell (11-24: four times in a
    row while the user's monitor was off -> systemd gave up, the desktop stayed gone). Thread-safe (sysfs)."""
    import glob
    states = []
    for f in glob.glob("/sys/class/drm/card*-*/status"):
        try:
            states.append(open(f).read().strip())
        except OSError:
            continue
    return not states or "connected" in states       # no DRM info (VM without it): don't block


NO_SCREEN = "ERROR No monitor is on - PlunderGear leaves the desktop alone until one is (Plasma can crash then)."


def _js(script: str, timeout_ms=30000) -> str:
    if not screen_on():
        return NO_SCREEN
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell", "evaluateScript",
                            GLib.Variant("(s)", (script,)), GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE,
                            timeout_ms, None)
        return res.unpack()[0]
    except GLib.Error as e:
        return f"ERROR {e.message}"


def _kwin_prop(name: str):
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.kde.KWin", "/VirtualDesktopManager", "org.freedesktop.DBus.Properties", "Get",
                            GLib.Variant("(ss)", ("org.kde.KWin.VirtualDesktopManager", name)), None,
                            Gio.DBusCallFlags.NONE, 5000, None)
        return res.unpack()[0]
    except GLib.Error:
        return None


def _kwin_call(method: str, sig: str, args: tuple) -> bool:
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.kde.KWin", "/VirtualDesktopManager", "org.kde.KWin.VirtualDesktopManager", method,
                      GLib.Variant(sig, args), None, Gio.DBusCallFlags.NONE, 5000, None)
        return True
    except GLib.Error:
        return False


def _kwin_set(name: str, value) -> bool:
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.kde.KWin", "/VirtualDesktopManager", "org.freedesktop.DBus.Properties", "Set",
                      GLib.Variant("(ssv)", ("org.kde.KWin.VirtualDesktopManager", name, value)), None,
                      Gio.DBusCallFlags.NONE, 5000, None)
        return True
    except GLib.Error:
        return False


def _kread(file: str, group: str, key: str, default="") -> str:
    from plundergear import kconfig_read           # read as files: no kreadconfig6 on the window's thread
    return kconfig_read.read(file, group, key, default)


def _rgb(text: str, default):
    try:
        parts = [int(x) for x in text.split(",")[:3]]
        return tuple(parts) if len(parts) == 3 else default
    except ValueError:
        return default


READ = r"""
var out = {panels: [], desktops: [], screen: screenGeometry(0), known: knownWidgetTypes};
panels().forEach(function (p) {
    p.currentConfigGroup = ["General"];
    out.panels.push({id: p.id, location: p.location, height: p.height, hiding: p.hiding, alignment: p.alignment,
                     floating: p.floating, lengthMode: p.lengthMode, min: p.minimumLength, max: p.maximumLength,
                     opacity: p.opacity, screen: p.screen, order: String(p.readConfig("AppletOrder", "")),
                     widgets: p.widgets().map(function (x) {
                         var e = true;
                         if (x.type == "org.kde.plasma.panelspacer") {
                             x.currentConfigGroup = ["General"];
                             e = String(x.readConfig("expanding", "true")) != "false";
                         }
                         return [x.id, x.type, e]; })});
});
desktops().forEach(function (d) {
    d.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    out.desktops.push({id: d.id, screen: d.screen, wallpaper: String(d.readConfig("Image", "")),
                       widgets: d.widgets().map(function (x) { var g = x.geometry;
                           return [x.id, x.type, g.x, g.y, g.width, g.height, {}]; })});
});
print(JSON.stringify(out));
"""


def wallpaper_file(image: str) -> str:
    """The picture file of the wallpaper setting: a file, a wallpaper package (folder / name in
    /usr/share/wallpapers - its picture closest to the screen's shape) or empty = the look-and-feel's default."""
    if image.startswith("file://"):
        image = image[7:]
    if not image:
        lnf = _kread("kdeglobals", "KDE", "LookAndFeelPackage", "org.kde.breeze.desktop")
        for base in (DATA / "plasma/look-and-feel", Path("/usr/share/plasma/look-and-feel")):
            try:
                text = (base / lnf / "contents/defaults").read_text(errors="replace")
            except OSError:
                continue
            sect = text.split("[Wallpaper]", 1)
            if len(sect) == 2:
                for line in sect[1].splitlines():
                    if line.startswith("["):
                        break
                    if line.startswith("Image="):
                        image = line[6:].strip()
            break
        image = image or "Next"
    pkg = Path(image)
    if not pkg.is_absolute():
        pkg = next((d / image for d in (DATA / "wallpapers", Path("/usr/share/wallpapers")) if (d / image).exists()),
                   pkg)
    if pkg.is_dir():
        pics = []
        for f in (pkg / "contents/images").glob("*"):
            try:
                w, h = (int(x) for x in f.stem.split("x")[:2])
            except ValueError:
                w, h = 1920, 1080
            pics.append((abs(w / max(1, h) - 16 / 9), -w, str(f)))
        return sorted(pics)[0][2] if pics else ""
    return str(pkg)


def read_layout() -> Layout:
    lay = Layout()
    raw = _js(READ)
    try:
        data = json.loads(raw)
    except ValueError:
        lay.ok, lay.error = False, raw.strip()[:300] or "Plasma didn't answer"
        return lay
    g = data.get("screen") or {}
    lay.screen_w, lay.screen_h = int(g.get("width") or 1920), int(g.get("height") or 1080)
    lay.known = list(data.get("known") or [])
    _KNOWN.update(lay.known)
    for p in data.get("panels", []):
        by_id = {int(w[0]): w[1] for w in p["widgets"]}
        exp = {int(w[0]): bool(w[2]) if len(w) > 2 else True for w in p["widgets"]}
        order = [int(x) for x in p.get("order", "").split(";") if x.strip().isdigit()]
        ids = [i for i in order if i in by_id] + sorted(i for i in by_id if i not in order)
        lay.panels.append(Panel(id=int(p["id"]), location=p["location"], height=int(p["height"]),
                                hiding=p["hiding"], alignment=p["alignment"], floating=bool(p["floating"]),
                                opacity=str(p.get("opacity") or "adaptive"),
                                length_mode=p["lengthMode"], min_length=int(p["min"] or 0),
                                max_length=int(p["max"] or 0), screen=int(p["screen"]),
                                widgets=[PWidget(i, by_id[i], exp[i]) for i in ids]))
    desks = sorted(data.get("desktops", []), key=lambda d: (d["screen"] != 0, d["id"]))
    if desks:
        d = desks[0]
        lay.desk_id = int(d["id"])
        lay.wallpaper = d.get("wallpaper", "")
        lay.wallpaper = wallpaper_file(lay.wallpaper)
        lay.desk_widgets = [DWidget(int(r[0]), r[1], int(r[2]), int(r[3]), int(r[4]), int(r[5]),
                                    {k: v for k, v in (r[6] if len(r) > 6 else {}).items() if v != ""})
                            for r in d["widgets"]]
    lay.vdesks = int(_kwin_prop("count") or 1)
    lay.vrows = int(_kwin_prop("rows") or 1)
    lay.focus_mouse = _kread("kwinrc", "Windows", "FocusPolicy", "ClickToFocus").startswith("FocusFollows")
    lay.accent = _rgb(_kread("kdeglobals", "General", "AccentColor"), lay.accent)
    lay.panel_rgb = _rgb(_kread("kdeglobals", "Colors:Window", "BackgroundNormal"), lay.panel_rgb)
    return lay


# ------------------------------------------------------------------ what a widget is
_INFO: Dict[str, Tuple[str, str, str]] = {}

# short, plain names for the usual KDE ones (their own names are fine too, these read better on a card)
PLAIN = {
    "org.kde.plasma.kickoff": ("Application menu", "start-here-kde", "The menu with every program"),
    "org.kde.plasma.kicker": ("Application menu (classic)", "start-here-kde", "A cascading program menu"),
    "org.kde.plasma.kickerdash": ("Application dashboard", "start-here-kde", "Full-screen program menu"),
    "org.kde.plasma.icontasks": ("Running programs", "preferences-system-windows", "Icons of open and pinned programs"),
    "org.kde.plasma.taskmanager": ("Running programs (with names)", "preferences-system-windows",
                                   "Open programs with their titles"),
    "org.kde.plasma.pager": ("Virtual desktops", "virtual-desktops", "One box per desktop - click to switch"),
    "org.kde.plasma.systemtray": ("System tray", "preferences-desktop-notification",
                                  "Sound, network, notifications, clipboard..."),
    "org.kde.plasma.digitalclock": ("Clock", "clock", "Time and date, calendar on click"),
    "org.kde.plasma.showdesktop": ("Show desktop", "user-desktop", "Hides every window at once"),
    "org.kde.plasma.panelspacer": ("Spacer", "distribute-horizontal-x", "Empty room that pushes things apart"),
    "org.kde.plasma.marginsseparator": ("Separator", "distribute-horizontal-margin", "A small gap"),
    "org.kde.plasma.trash": ("Trash", "user-trash", "Deleted files"),
    "org.kde.plasma.systemmonitor": ("System monitor", "utilities-system-monitor", "CPU, memory, network graphs"),
    "org.kde.plasma.weather": ("Weather", "weather-few-clouds", "Forecast for your town"),
    "org.kde.plasma.notes": ("Sticky note", "knotes", "A note on the desktop"),
    "org.kde.plasma.analogclock": ("Analog clock", "clock", "A round clock"),
    "org.kde.plasma.folder": ("Folder view", "folder", "A folder's files on the desktop"),
    "hu.ikraja.plundergear.updates": ("PlunderGear Update", "system-software-update",
                                      "Updates from the panel, without opening PlunderGear"),
    "hu.ikraja.caffeine": ("Keep awake", "caffeine-cup-full", "No sleep, no dark screen while it is on"),
    "hu.ikraja.plundergear.keepawake": ("Keep awake", "caffeine-cup-full", "No sleep, no dark screen while it is on"),
    "hu.ikraja.plundergear.dnd": ("Do not disturb", "notifications-disabled", "Silences notifications while it is on"),
    "hu.ikraja.dnd": ("Do not disturb", "notifications-disabled", "Silences notifications while it is on"),
    "hu.ikraja.rendszerfigyelo": ("System monitor (line)", "utilities-system-monitor", "CPU, GPU, RAM in one line"),
    "hu.ikraja.muszerfal": ("Dashboard", "utilities-system-monitor", "Big system monitor on the desktop"),
    "hu.ikraja.frissites": ("Updates button", "system-software-update", "Checks for updates every hour"),
    "hu.ikraja.plundergear.gamemode": ("Game mode", "speedometer", "Full power, no notifications, no sleep"),
    "hu.ikraja.plundergear.micmute": ("Microphone mute", "microphone-sensitive", "Mutes the microphone"),
    "hu.ikraja.plundergear.audioswitch": ("Sound output", "audio-headphones", "Where the sound goes"),
    "hu.ikraja.plundergear.controllers": ("Controller battery", "input-gamepad", "Game controllers' charge"),
    "hu.ikraja.plundergear.snapshot": ("Snapshot", "camera-photo", "Take a snapshot now"),
    "hu.ikraja.plundergear.cleanup": ("Clean-up", "edit-clear-all", "Free up space"),
}


def widget_info(kind: str) -> Tuple[str, str, str]:
    """(name, icon, description) of a widget type."""
    if kind in _INFO:
        return _INFO[kind]
    name, icon, desc = kind.rsplit(".", 1)[-1].capitalize(), "plasma", ""
    for d in PLASMOID_DIRS:
        try:
            m = json.loads((d / kind / "metadata.json").read_text()).get("KPlugin", {})
        except (OSError, ValueError):
            continue
        name = m.get("Name") or name
        icon = m.get("Icon") or icon
        desc = m.get("Description") or desc
        break
    if kind in PLAIN:
        name, icon2, desc = PLAIN[kind]
        icon = icon if icon != "plasma" else icon2
        if kind.startswith("org.kde.plasma.") and icon2:
            icon = icon2
    _INFO[kind] = (name, icon, desc)
    return _INFO[kind]


_KNOWN: set = set()


def installed(kind: str) -> bool:
    return kind in _KNOWN or any((d / kind / "metadata.json").exists() for d in PLASMOID_DIRS)


# ------------------------------------------------------------------ PlunderGear's own widgets
OWN_DIR = Path(__file__).resolve().parent / "assets" / "plasmoid"
# a role = one panel button; the user's older own copies (from the reinstall script) count as the same
ROLES = {
    "keepawake": ["hu.ikraja.plundergear.keepawake", "hu.ikraja.caffeine"],
    "dnd": ["hu.ikraja.plundergear.dnd", "hu.ikraja.dnd"],
    "updates": ["hu.ikraja.plundergear.updates", "hu.ikraja.frissites"],
    "gamemode": ["hu.ikraja.plundergear.gamemode"],
    "micmute": ["hu.ikraja.plundergear.micmute"],
    "audioswitch": ["hu.ikraja.plundergear.audioswitch"],
    "controllers": ["hu.ikraja.plundergear.controllers"],
    "snapshot": ["hu.ikraja.plundergear.snapshot"],
    "cleanup": ["hu.ikraja.plundergear.cleanup"],
}
# also the order they go next to the tray in (user 12-01: Game mode, Mic, Sound, Controllers, Snapshot added)
PANEL_ROLES = ["updates", "cleanup", "snapshot", "gamemode", "micmute", "audioswitch", "controllers", "keepawake",
               "dnd"]
ROLE_TEXT = {
    "updates": ("PlunderGear Update", "Shows and installs updates without opening PlunderGear"),
    "keepawake": ("Keep awake", "No sleep and no dark screen while it is on"),
    "dnd": ("Do not disturb", "Silences notifications while it is on"),
    "gamemode": ("Game mode", "Full power, no notifications, no sleep - until switched off"),
    "micmute": ("Microphone mute", "One click mutes the microphone - red while it is muted"),
    "audioswitch": ("Sound output", "Headset, speakers or monitor - switch where the sound goes"),
    "controllers": ("Controller battery", "Game controllers' charge - warns when one runs low"),
    "snapshot": ("Snapshot", "Take a snapshot now, see when the last one was"),
    "cleanup": ("Clean-up", "Free up space without opening PlunderGear"),
}


# A distro's own update icon that autostarts with the desktop: two icons that both light up for the same
# updates is one too many - switching ours on hides theirs (an XDG autostart override with Hidden=true, marked
# as ours), switching ours off brings theirs back. (desktop file, distro name)
OTHER_UPDATE_TRAYS = [("arch-update-tray.desktop", "CachyOS")]      # cachy-update (Arch-Update's tray)
_OURS = "X-PlunderGear-Hidden=updates"
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart"


def other_update_tray() -> Tuple[str, bool]:
    """(distro name, hidden by us) of a distro update icon on this system, ('', False) when there is none
    (or the user switched it off themselves)."""
    for name, distro in OTHER_UPDATE_TRAYS:
        if not Path("/etc/xdg/autostart", name).exists():
            continue
        try:
            mine = (AUTOSTART / name).read_text(errors="replace")
        except OSError:
            return distro, False
        if _OURS in mine:
            return distro, True
        if re.search(r"^\s*(Hidden\s*=\s*true|X-GNOME-Autostart-enabled\s*=\s*false)", mine, re.M | re.I):
            return "", False
        return distro, False
    return "", False


def _stop_program(stem: str):
    """Ends this user's processes whose program (or the script an interpreter runs) is named `stem`
    (arch-update-tray -> /usr/lib/arch-update/arch-update-tray, a Python script) - not anything that only
    mentions the name in its arguments."""
    import signal
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == os.getpid():
            continue
        try:
            if d.stat().st_uid != os.getuid():
                continue
            argv = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(os.path.basename(a.decode(errors="replace")) == stem for a in argv[:2] if a):
            try:
                os.kill(int(d.name), signal.SIGTERM)
            except OSError:
                pass


def set_other_update_tray(hide: bool):
    for name, _distro in OTHER_UPDATE_TRAYS:
        sysfile = Path("/etc/xdg/autostart", name)
        if not sysfile.exists():
            continue
        user = AUTOSTART / name
        text = sysfile.read_text(errors="replace")
        m = re.search(r"^Exec\s*=\s*(.+)$", text, re.M)
        cmd = shlex.split(m.group(1)) if m else []
        if hide:
            try:
                if user.exists() and _OURS not in user.read_text(errors="replace"):
                    continue                         # the user's own override: theirs to keep
            except OSError:
                continue
            AUTOSTART.mkdir(parents=True, exist_ok=True)
            user.write_text("[Desktop Entry]\nType=Application\nName=Update icon (hidden by PlunderGear)\n"
                            f"Hidden=true\n{_OURS}\n")
            _stop_program(name.removesuffix(".desktop"))
        else:
            try:
                if user.exists() and _OURS in user.read_text(errors="replace"):
                    user.unlink()
                    if cmd and shutil.which(cmd[0]):
                        subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
            except OSError:
                pass


def role_of(kind: str) -> Optional[str]:
    for r, kinds in ROLES.items():
        if kind in kinds:
            return r
    return None


def ensure_installed(kind: str) -> str:
    """Our widget into ~/.local/share/plasma/plasmoids (new or newer). '' = fine, else what went wrong."""
    src = OWN_DIR / kind
    if not src.is_dir():
        return ""
    flag = "-u" if (DATA / "plasma/plasmoids" / kind).is_dir() else "-i"
    p = subprocess.run(["kpackagetool6", "-t", "Plasma/Applet", flag, str(src)], capture_output=True, text=True)
    if p.returncode != 0 and "already" not in (p.stderr + p.stdout).lower():
        return f"{kind}: " + (p.stderr or p.stdout).strip()[:200]
    if kind in ("hu.ikraja.plundergear.updates", "hu.ikraja.plundergear.gamemode", "hu.ikraja.plundergear.snapshot",
                "hu.ikraja.plundergear.cleanup", "hu.ikraja.plundergear.desk"):
        from plundergear import tray
        tray.LAUNCH.parent.mkdir(parents=True, exist_ok=True)
        tray.LAUNCH.write_text("\n".join(tray._launch_command()) + "\n")
    return ""


def update_installed() -> None:
    """Our installed widgets older than the ones PlunderGear carries are updated (the running Plasma uses
    the new files from its next start)."""
    import json
    for src in OWN_DIR.glob("hu.ikraja.plundergear.*"):
        have = DATA / "plasma/plasmoids" / src.name / "metadata.json"
        try:
            old = json.loads(have.read_text())["KPlugin"].get("Version", "")
            new = json.loads((src / "metadata.json").read_text())["KPlugin"].get("Version", "")
        except (OSError, ValueError, KeyError):
            continue
        if old != new:
            ensure_installed(src.name)


# ------------------------------------------------------------------ changes
def changes(old: Layout, new: Layout) -> List[str]:
    """Plain lines: what Apply would do."""
    out = []
    had = any(role_of(w.type) == "updates" for p in old.panels for w in p.widgets)
    has = any(role_of(w.type) == "updates" for p in new.panels for w in p.widgets)
    distro, hidden = other_update_tray()
    back = distro and had and not has and hidden     # (going: the Updates tile says it already)
    olds = {p.id: p for p in old.panels}
    for p in new.panels:
        o = olds.get(p.id)
        if o is None:
            continue
        name = "The panel" if len(new.panels) == 1 else f"Panel {p.id}"
        if p.location != o.location:
            out.append(f"{name} moves to the {p.location} edge")
        if p.hiding != o.hiding:
            out.append(f"{name}: {dict(HIDING)[p.hiding].lower()}")
        if p.floating != o.floating:
            out.append(f"{name}: {'floating' if p.floating else 'sticks to the edge'}")
        if p.height != o.height:
            out.append(f"{name}: {p.height} px thick")
        if p.opacity != o.opacity:
            out.append(f"{name}: {dict(OPACITY)[p.opacity].lower()}")
        if p.alignment != o.alignment:
            out.append(f"{name}: lined up {p.alignment}")
        if (p.length_mode, p.max_length) != (o.length_mode, o.max_length):
            out.append(f"{name}: {dict(LENGTH)[p.length_mode].lower()}"
                       + (f" ({p.max_length} px)" if p.length_mode == "custom" else ""))
        oids = [w.id for w in o.widgets]
        nids = [w.id for w in p.widgets]
        for w in p.widgets:
            if w.id < 0:
                out.append(f"Add to the panel: {widget_info(w.type)[0]}")
        for w in o.widgets:
            if w.id not in nids:
                out.append(f"Take off the panel: {widget_info(w.type)[0]}")
        if [i for i in nids if i in oids] != [i for i in oids if i in nids]:
            out.append("New order on the panel")
        oexp = {w.id: w.expanding for w in o.widgets}
        for w in p.widgets:
            if w.id in oexp and w.expanding != oexp[w.id]:
                out.append("A spacer " + ("fills the free room" if w.expanding else "keeps a set length"))
    oldd = {w.id: w for w in old.desk_widgets}
    for w in new.desk_widgets:
        if w.id < 0:
            out.append(f"Put on the desktop: {widget_info(w.type)[0]}")
        elif w.id in oldd and (w.x, w.y, w.w, w.h) != (oldd[w.id].x, oldd[w.id].y, oldd[w.id].w, oldd[w.id].h):
            out.append(f"Move on the desktop: {widget_info(w.type)[0]}")
    for w in new.desk_widgets:
        if w.id in oldd and w.config != oldd[w.id].config:
            out.append(f"New settings: {widget_info(w.type)[0]}")
    nd = {w.id for w in new.desk_widgets}
    for w in old.desk_widgets:
        if w.id not in nd:
            out.append(f"Take off the desktop: {widget_info(w.type)[0]}")
    if new.vdesks != old.vdesks:
        out.append(f"Virtual desktops: {old.vdesks} → {new.vdesks}")
    if new.vrows != old.vrows:
        out.append(f"Virtual desktops in {new.vrows} row{'s' if new.vrows > 1 else ''}")
    if new.focus_mouse != old.focus_mouse:
        out.append("Focus follows the mouse" if new.focus_mouse else "Click a window to focus it")
    if back:
        out.append(f"{distro}'s own update icon comes back")
    return out


def _geom_text(text: str, moves: Dict[int, Tuple[int, int, int, int]]) -> str:
    """ItemGeometries value ("Applet-34:32,32,448,1376,0;...") with the moved applets' boxes replaced."""
    parts = [x for x in text.split(";") if x.strip()]
    seen = set()
    out = []
    for part in parts:
        name, _sep, rest = part.partition(":")
        try:
            aid = int(name.split("-")[1])
        except (IndexError, ValueError):
            out.append(part)
            continue
        if aid in moves:
            x, y, w, h = moves[aid]
            rot = rest.split(",")[4] if len(rest.split(",")) > 4 else "0"
            out.append(f"Applet-{aid}:{x},{y},{w},{h},{rot}")
            seen.add(aid)
        else:
            out.append(part)
    for aid, (x, y, w, h) in moves.items():
        if aid not in seen:
            out.append(f"Applet-{aid}:{x},{y},{w},{h},0")
    return ";".join(out) + ";"


def _restart_plasma(orders: Dict[int, List[int]], desk: Optional[Tuple[int, str, Dict]] = None,
                    opacity: Optional[Dict[int, int]] = None):
    """Plasma keeps a panel's order and the desktop widgets' places in memory and writes them back when it
    quits: stop it, write, start. desk = (containment id, screen 'WxH', {applet id: (x, y, w, h)})."""
    subprocess.run(["systemctl", "--user", "reset-failed", "plasma-plasmashell.service"], capture_output=True)
    r = subprocess.run(["systemctl", "--user", "stop", "plasma-plasmashell.service"], capture_output=True)
    if r.returncode != 0:
        subprocess.run(["kquitapp6", "plasmashell"], capture_output=True)
    time.sleep(1.5)
    for pid, ids in orders.items():
        subprocess.run(["kwriteconfig6", "--file", "plasma-org.kde.plasma.desktop-appletsrc", "--group",
                        "Containments", "--group", str(pid), "--group", "General", "--key", "AppletOrder",
                        ";".join(str(i) for i in ids)])
    for pid, val in (opacity or {}).items():
        subprocess.run(["kwriteconfig6", "--file", "plasmashellrc", "--group", "PlasmaViews", "--group",
                        f"Panel {pid}", "--key", "panelOpacity", str(val)])
    if desk and desk[2]:
        cid, res, moves = desk
        base = ["--file", "plasma-org.kde.plasma.desktop-appletsrc", "--group", "Containments", "--group", str(cid)]
        for key in (f"ItemGeometries-{res}", "ItemGeometriesHorizontal"):
            cur = subprocess.run(["kreadconfig6"] + base + ["--key", key], capture_output=True, text=True).stdout.strip()
            subprocess.run(["kwriteconfig6"] + base + ["--key", key, _geom_text(cur, moves)])
    r = subprocess.run(["systemctl", "--user", "start", "plasma-plasmashell.service"], capture_output=True)
    if r.returncode != 0:
        subprocess.Popen(["setsid", "-f", "plasmashell"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):                       # wait until it answers scripts again
        time.sleep(0.25)
        if not _js("print('up')", 2000).startswith("ERROR"):
            break


def apply(old: Layout, new: Layout, say=lambda _t: None) -> Tuple[bool, str]:
    """Turns the desktop into `new`. Runs in a thread (no GTK here). (ok, error)."""
    for kind in {w.type for p in new.panels for w in p.widgets if w.id < 0} | \
            {w.type for w in new.desk_widgets if w.id < 0}:
        err = ensure_installed(kind)
        if err:
            return False, err
    olds = {p.id: p for p in old.panels}
    orders: Dict[int, List[int]] = {}
    opacity: Dict[int, int] = {}
    js = []
    for p in new.panels:
        o = olds.get(p.id)
        if o is None:
            continue
        lines = [f"var p = panelById({p.id});"]
        for attr, js_name in (("location", "location"), ("hiding", "hiding"), ("alignment", "alignment"),
                              ("length_mode", "lengthMode")):
            if getattr(p, attr) != getattr(o, attr):
                lines.append(f"p.{js_name} = {json.dumps(getattr(p, attr))};")
        if p.floating != o.floating:
            lines.append(f"p.floating = {'true' if p.floating else 'false'};")
        if p.height != o.height:
            lines.append(f"p.height = {int(p.height)};")
        if p.length_mode == "custom" and (p.max_length != o.max_length or o.length_mode != "custom"):
            lines.append(f"p.maximumLength = {int(p.max_length)}; p.minimumLength = {int(p.max_length)};")
        nids = {w.id for w in p.widgets}
        for w in o.widgets:
            if w.id not in nids:
                lines.append(f"var w = p.widgetById ? p.widgetById({w.id}) : null;"
                             f" if (!w) p.widgets().forEach(function (x) {{ if (x.id == {w.id}) w = x; }});"
                             f" if (w) w.remove();")
        oexp = {w.id: w.expanding for w in o.widgets}
        for w in p.widgets:
            fix = (f'x.currentConfigGroup = ["General"]; x.writeConfig("expanding", '
                   f'{"true" if w.expanding else "false"});' + ("" if w.expanding else ' x.writeConfig("length", 48);'))
            if w.id < 0:
                lines.append(f'var x = p.addWidget({json.dumps(w.type)}); print("NEW {w.id} " + x.id + "\\n");'
                             + (f" {fix}" if w.type == "org.kde.plasma.panelspacer" and not w.expanding else ""))
            elif w.id in oexp and w.expanding != oexp[w.id]:
                lines.append(f"p.widgets().forEach(function (x) {{ if (x.id == {w.id}) {{ {fix} }} }});")
        js.append("\n".join(lines))
        oids = [w.id for w in o.widgets]
        kept_new = [w.id for w in p.widgets if w.id in oids]
        kept_old = [i for i in oids if i in nids]
        if any(w.id < 0 for w in p.widgets) or kept_new != kept_old:
            orders[p.id] = [w.id for w in p.widgets]
        if p.opacity != o.opacity:          # a script can't set it: plasmashellrc, while Plasma is stopped
            opacity[p.id] = {"adaptive": 0, "opaque": 1, "translucent": 2}.get(p.opacity, 0)
    oldd = {w.id: w for w in old.desk_widgets}
    nd = {w.id: w for w in new.desk_widgets}
    dl = [f"var d = null; desktops().forEach(function (x) {{ if (x.id == {new.desk_id}) d = x; }});",
          "if (d) {"]
    for w in old.desk_widgets:
        if w.id not in nd:
            dl.append(f"  d.widgets().forEach(function (x) {{ if (x.id == {w.id}) x.remove(); }});")
    for w in new.desk_widgets:
        cfg = "".join(f" x.writeConfig({json.dumps(k)}, {json.dumps(v)});" for k, v in w.config.items())
        if w.id < 0:
            dl.append(f'  var x = d.addWidget({json.dumps(w.type)}, {w.x}, {w.y}, {w.w}, {w.h});'
                      f' print("NEW {w.id} " + x.id + "\\n");'
                      + (f' x.currentConfigGroup = ["General"];{cfg}' if cfg else ""))
        elif w.id in oldd and w.config != oldd[w.id].config:
            dl.append(f'  d.widgets().forEach(function (x) {{ if (x.id == {w.id}) {{'
                      f' x.currentConfigGroup = ["General"];{cfg} }} }});')
    dl.append("}")
    moves = {w.id: (w.x, w.y, w.w, w.h) for w in new.desk_widgets
             if w.id < 0 or (w.id in oldd and (w.x, w.y, w.w, w.h) != (oldd[w.id].x, oldd[w.id].y, oldd[w.id].w,
                                                                       oldd[w.id].h))}
    if len(dl) > 3:
        js.append("\n".join(dl))
    if js:
        say("Changing the panel and the desktop…")
        out = _js("\n".join(js))
        if out.startswith("ERROR"):
            return False, out[6:]
        made = {}
        for line in out.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] == "NEW":
                made[int(parts[1])] = int(parts[2])
        for pid in orders:
            orders[pid] = [made.get(i, i) for i in orders[pid] if made.get(i, i) >= 0]
        moves = {made.get(i, i): g for i, g in moves.items() if made.get(i, i) >= 0}
    if orders or moves or opacity:
        say("Putting things in their place (the panel blinks once)…")
        _restart_plasma(orders, (new.desk_id, f"{new.screen_w}x{new.screen_h}", moves), opacity)
    if new.vdesks != old.vdesks or new.vrows != old.vrows:
        say("Setting the virtual desktops…")
        have = _kwin_prop("desktops") or []
        count = len(have) or old.vdesks
        while count < new.vdesks:
            if not _kwin_call("createDesktop", "(us)", (count, f"Desktop {count + 1}")):
                break
            count += 1
        while count > new.vdesks and have:
            last = (_kwin_prop("desktops") or [])[-1]
            if not _kwin_call("removeDesktop", "(s)", (last[1],)):
                break
            count -= 1
        from gi.repository import GLib
        _kwin_set("rows", GLib.Variant("u", max(1, new.vrows)))
        if not have:                           # KWin not answering: the file, from the next login
            subprocess.run(["kwriteconfig6", "--file", "kwinrc", "--group", "Desktops", "--key", "Number",
                            str(new.vdesks)])
            subprocess.run(["kwriteconfig6", "--file", "kwinrc", "--group", "Desktops", "--key", "Rows",
                            str(new.vrows)])
    if new.focus_mouse != old.focus_mouse:
        say("Setting window focus…")
        kw = ["kwriteconfig6", "--file", "kwinrc", "--group", "Windows", "--key"]
        if new.focus_mouse:
            # "Focus follows mouse - mouse precedence": the window under the pointer is active, it is not
            # raised (AutoRaise off), 100 ms so a quick pass over a window doesn't grab it
            subprocess.run(kw + ["FocusPolicy", "FocusFollowsMouse"])
            subprocess.run(kw + ["NextFocusPrefersMouse", "true"])
            subprocess.run(kw + ["AutoRaise", "false"])
            subprocess.run(kw + ["DelayFocusInterval", "100"])
        else:
            subprocess.run(kw + ["FocusPolicy", "ClickToFocus"])
            subprocess.run(kw + ["NextFocusPrefersMouse", "false"])
        qd = shutil.which("qdbus6") or shutil.which("qdbus")
        if qd:
            subprocess.run([qd, "org.kde.KWin", "/KWin", "reconfigure"], capture_output=True)
    had = any(role_of(w.type) == "updates" for p in old.panels for w in p.widgets)
    has = any(role_of(w.type) == "updates" for p in new.panels for w in p.widgets)
    if had != has and other_update_tray()[0]:
        set_other_update_tray(hide=has)
    return True, ""


def clone(lay: Layout) -> Layout:
    return copy.deepcopy(lay)
