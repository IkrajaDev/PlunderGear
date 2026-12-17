# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Desktop widgets from Deck's Right now cards (user 12-09): one PlunderGear Monitor widget per card, compact or
detailed, put on the KDE desktop through plasmashell's scripting. A new one goes under the ones already there
(the user moves them in KDE as they like); each can be taken off again here.

The widget (assets/plasmoid/hu.ikraja.plundergear.desk) reads the KDE sensors (ksystemstats), lm-sensors and
a few commands; what is missing for a card is installed first (the window says what). The pictures of the two
sizes and their heights come from PlunderGearTests/widget_preview.py (assets/widgets)."""

import glob
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from plundergear import dryrun, plasma

KIND = "hu.ikraja.plundergear.desk"
HWMON = "/sys/class/hwmon"         # the kernel's sensors (a made-up tree in the tests)
PICTURES = Path(__file__).resolve().parent / "assets" / "widgets"
STYLES = ["compact", "detailed"]
WIDTH = {"compact": 300, "detailed": 380}
GAP = 16                 # between widgets one under the other
MARGIN = 32              # from the screen's edge

# Right now's card ids -> the widget's card names, and what a card is called in the window
CARD_OF = {"cpu": "cpu", "gpu": "gpu", "mem": "memory", "net": "network", "disk": "drives", "procs": "programs",
           "space": "space", "cooling": "cooling"}
TITLE = {"cpu": "Processor", "cooling": "Cooling", "gpu": "Graphics", "memory": "Memory", "network": "Network",
         "drives": "Drives", "programs": "Busiest programs", "space": "Disk space", "fans": "Fans"}
SHOWS = {
    ("cpu", "compact"): "Load and temperature",
    ("cpu", "detailed"): "Load, temperatures, clock speed, every thread and the last two minutes",
    ("cooling", "compact"): "Coolant, pump and radiator fans",
    ("cooling", "detailed"): "Coolant, pump, radiator fans and every other fan that turns",
    ("fans", "compact"): "The processor fan and the next two that turn",
    ("fans", "detailed"): "Every fan that turns: processor, pump, case and graphics card",
    ("gpu", "compact"): "Load and temperature",
    ("gpu", "detailed"): "Load, three temperatures, power, clock, fan, video memory and the last two minutes",
    ("memory", "compact"): "How much is used",
    ("memory", "detailed"): "Used, programs, cache, module temperatures, swap and the last two minutes",
    ("network", "compact"): "Download and upload speed",
    ("network", "detailed"): "Connection, ping, address, speeds, a graph and the total since start-up",
    ("drives", "compact"): "Read and write speed, the hottest drive",
    ("drives", "detailed"): "Speeds, a graph and every drive with its size and temperature",
    ("programs", "compact"): "The three busiest programs",
    ("programs", "detailed"): "The six busiest programs with processor share and memory",
    ("space", "compact"): "Free space on every drive",
    ("space", "detailed"): "Every drive: kind, model, temperature, used and free",
}

# what a card needs: (package, a file or command that shows it is there, why - one plain line)
_BASE = [("ksystemstats", "/usr/bin/ksystemstats", "the KDE sensors the widget reads"),
         ("libksysguard", "/usr/lib/qt6/qml/org/kde/ksysguard/sensors", "reading those sensors in a widget"),
         ("plasma5support", "/usr/lib/qt6/qml/org/kde/plasma/plasma5support", "the widget's own small checks")]
_SENSORS = ("lm_sensors", "/usr/bin/sensors", "temperatures and fans")
_NEEDS = {
    "cpu": [_SENSORS], "cooling": [_SENSORS], "memory": [_SENSORS], "gpu": [],
    "network": [("iputils", "/usr/bin/ping", "the ping time")],
    "drives": [], "programs": [("procps-ng", "/usr/bin/top", "finding the busiest programs")],
    "space": [("util-linux", "/usr/bin/lsblk", "which drive a folder is on")],
}


def on_kde() -> bool:
    from plundergear import tray
    return tray.on_kde() and bool(shutil.which("kpackagetool6"))


def missing(card: str) -> List[Tuple[str, str]]:
    """[(package, why)] the card's widget still needs."""
    out = []
    for pkg, there, why in _BASE + _NEEDS.get(card, []):
        if not os.path.exists(there):
            out.append((pkg, why))
    return out


# ------------------------------------------------------------------ hardware
# chips that ARE a liquid cooler's (an AIO's pump head, a loop's pump / flow sensor) - not fan hubs or power
# supplies of the same brands (test 12-09: corsairpsu, corsaircpro, nzxtsmart2, octo/quadro fan controllers
# counted as a liquid cooler); hubs used in a loop show up by their coolant / pump labels below
_LIQUID = re.compile(r"^(kraken|d5next|highflownext|highflow|aquastreamult|aquastreamxt|leakshield|asetek|"
                     r"corsair_hydro|hydro_platinum)", re.I)


def has_liquid_cooler() -> bool:
    """An all-in-one / custom loop the kernel reads: a known cooler chip, or a coolant / pump sensor anywhere."""
    for hw in glob.glob(f"{HWMON}/hwmon*"):
        try:
            name = Path(hw, "name").read_text().strip()
        except OSError:
            continue
        if _LIQUID.match(name):
            return True
        for lab in glob.glob(f"{hw}/*_label"):
            try:
                text = Path(lab).read_text().lower()
            except OSError:
                continue
            if "coolant" in text or "pump" in text or "liquid" in text:
                return True
    return False


def fans_readable() -> int:
    """How many fans the kernel reads a speed of (a turning one, or the graphics card's - often stopped at rest):
    the Fans widget is offered only when there is one (user 12-09)."""
    n = 0
    for hw in glob.glob(f"{HWMON}/hwmon*"):
        try:
            name = Path(hw, "name").read_text().strip()
        except OSError:
            continue
        if re.match(r"^(nvme|drivetemp|i915|xe)", name):
            continue
        gpu = bool(re.match(r"^(amdgpu|nouveau|radeon)", name))
        for f in glob.glob(f"{hw}/fan*_input"):
            try:
                rpm = int(Path(f).read_text().strip() or 0)
            except (OSError, ValueError):
                continue
            if rpm > 0 or gpu:
                n += 1
                if gpu:
                    break
    return n


def sata_without_temperature() -> List[str]:
    """SATA drives that show no temperature (the kernel's drivetemp module is off) - their model names."""
    out = []
    for b in glob.glob("/sys/block/sd*"):
        if Path(b, "removable").exists() and Path(b, "removable").read_text().strip() == "1":
            continue
        if glob.glob(f"{b}/device/hwmon/hwmon*") or glob.glob(f"{b}/device/hwmon*"):
            continue
        try:
            out.append(Path(b, "device/model").read_text().strip() or Path(b).name)
        except OSError:
            out.append(Path(b).name)
    return out


def drivetemp_available() -> bool:
    rel = os.uname().release
    return bool(glob.glob(f"/usr/lib/modules/{rel}/kernel/drivers/hwmon/drivetemp.ko*"))


def ksystemstats_gpus() -> List[str]:
    """The graphics cards' names as the KDE sensors number them (gpu/gpu0, gpu/gpu1 ...)."""
    from gi.repository import Gio, GLib
    names = []
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        ids = [f"gpu/gpu{i}/name" for i in range(8)]
        res = bus.call_sync("org.kde.ksystemstats1", "/org/kde/ksystemstats1", "org.kde.ksystemstats1",
                            "sensorData", GLib.Variant("(as)", (ids,)), GLib.VariantType("(a(sv))"),
                            Gio.DBusCallFlags.NONE, 3000, None)
        got = dict(res.unpack()[0])
        for i in range(8):
            if f"gpu/gpu{i}/name" in got:
                names.append(str(got[f"gpu/gpu{i}/name"]))
    except GLib.Error:
        pass
    return names


def gpu_index(name: str, nth: int) -> int:
    """Which gpu/gpuN of the KDE sensors is PlunderGear's card `name` (the nth one PlunderGear lists): the most
    words of its name in theirs ("RX 9070 XT" in "Navi 48 [Radeon RX 9070/9070 XT/9070 GRE]"), else the nth."""
    ks = ksystemstats_gpus()
    if len(ks) < 2:
        return 0
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if w not in ("amd", "ati", "corporation", "graphics")]
    best, score = nth if nth < len(ks) else 0, 0
    for i, k in enumerate(ks):
        have = set(re.findall(r"[a-z0-9]+", k.lower()))
        s = sum(1 for w in words if w in have)
        if s > score:
            best, score = i, s
    return best


# ------------------------------------------------------------------ sizes
def _sizes() -> Dict[str, List[int]]:
    try:
        return json.loads((PICTURES / "sizes.json").read_text())
    except (OSError, ValueError):
        return {}


def picture(card: str, style: str) -> Optional[Path]:
    p = PICTURES / f"{card}-{style}.png"
    return p if p.exists() else None


def _rows(card: str) -> int:
    """How many rows this machine gives a card that grows with the hardware (the pictures have 3)."""
    if card == "space":
        import subprocess
        try:
            out = subprocess.run(["df", "-B1", "--output=source,fstype,target"], capture_output=True, text=True,
                                 timeout=5).stdout.splitlines()[1:]
        except (OSError, subprocess.SubprocessError):
            return 3
        seen = set()
        for ln in out:
            p = ln.split()
            if len(p) >= 3 and p[0].startswith("/dev/") and p[1] != "vfat" and not re.match(r"^/(boot|efi)", p[2]):
                seen.add(p[0])
        return max(1, len(seen))
    if card == "drives":
        return max(1, len([b for b in glob.glob("/sys/block/*")
                           if re.match(r"(nvme\d+n\d+|sd[a-z]+|vd[a-z]+|mmcblk\d)$", Path(b).name)
                           and Path(b, "removable").exists() and Path(b, "removable").read_text().strip() != "1"]))
    if card == "fans":
        return max(1, fans_readable())
    return 3


_ROW_HEIGHT = {("fans", "detailed"): 25, ("space", "compact"): 42, ("space", "detailed"): 72, ("drives", "detailed"): 34}


def size_of(card: str, style: str) -> Tuple[int, int]:
    w, h = _sizes().get(f"{card}-{style}", [WIDTH[style], 220])
    extra = _ROW_HEIGHT.get((card, style))
    if extra:
        h += (_rows(card) - 3) * extra
    if card == "cooling" and style == "detailed":
        h += 0          # the other fans differ by machine: the widget shrinks to fit, never cut
    return w, max(h, 80)


# ------------------------------------------------------------------ on the desktop
# where a widget goes (user 12-09): the four corners, or the middle of an edge; each place is one column -
# from the top down, from the bottom up, in the middle of a side around its centre
ANCHORS = ["top-left", "top", "top-right", "left", "right", "bottom-left", "bottom", "bottom-right"]
ANCHOR_TEXT = {"top-left": "Top left", "top": "Top middle", "top-right": "Top right", "left": "Left middle",
               "right": "Right middle", "bottom-left": "Bottom left", "bottom": "Bottom middle",
               "bottom-right": "Bottom right"}
DEFAULT_ANCHOR = "top-left"


@dataclass
class Placed:
    wid: int
    card: str
    style: str
    gpu: int
    x: int
    y: int
    w: int
    h: int
    anchor: str = DEFAULT_ANCHOR
    gpu_name: str = ""
    natural: int = 0          # the card's real height, as the widget told it

    @property
    def height(self) -> int:
        return self.natural if self.natural > 0 else self.h


_LIST_JS = """
var o = [];
var ds = desktops();
for (var i = 0; i < ds.length; i++) {
    var ws = ds[i].widgets("%(kind)s");
    for (var j = 0; j < ws.length; j++) {
        var w = ws[j]; var r = w.geometry;
        w.currentConfigGroup = ["General"];
        o.push(JSON.stringify([w.id, w.readConfig("card", "cpu"), w.readConfig("style", "detailed"),
               Number(w.readConfig("gpu", 0)), Math.round(r.x), Math.round(r.y), Math.round(r.width),
               Math.round(r.height), w.readConfig("anchor", ""), w.readConfig("gpuName", ""),
               Number(w.readConfig("naturalHeight", 0))]));
    }
}
print(o.join("\\n"));
"""


def placed() -> List[Placed]:
    """Our widgets on the desktop now."""
    if not on_kde():
        return []
    out = []
    for ln in plasma._js(_LIST_JS % {"kind": KIND}).splitlines():
        try:
            v = json.loads(ln)
            out.append(Placed(int(v[0]), v[1], v[2], int(v[3]), *[int(float(x)) for x in v[4:8]],
                              v[8] or DEFAULT_ANCHOR, v[9] or "", int(float(v[10] or 0))))
        except (ValueError, IndexError, TypeError):
            continue
    return out


_SCREEN_JS = """
var ds = desktops(); var d = ds[0];
for (var i = 0; i < ds.length; i++) if (ds[i].screen === 0) d = ds[i];
var r = typeof availableScreenRect === "function" ? availableScreenRect(d.screen) : screenGeometry(d.screen);
var g = screenGeometry(d.screen);
print("S|" + Math.round(r.x - g.x) + "|" + Math.round(r.y - g.y) + "|" + Math.round(r.width) + "|" + Math.round(r.height));
"""


def _screen() -> Tuple[int, int, int, int]:
    """The free part of the first screen (no panels), in the desktop's own coordinates."""
    res = plasma._js(_SCREEN_JS)
    try:
        x, y, w, h = (int(v) for v in res.split("S|", 1)[1].split()[0].split("|"))
        return x, y, w, h
    except (IndexError, ValueError):
        return 0, 0, 1920, 1040


GRID = 16                # Plasma's desktop puts every widget on a 16 px grid, its box rounded up to it


def _up(v: int) -> int:
    return -(-int(v) // GRID) * GRID


def _snap(v: int) -> int:
    return int(round(v / GRID)) * GRID


def _column(anchor: str, items: List[dict]) -> None:
    """Sets x / y of the widgets of one place, in order: one column at that corner / edge - on Plasma's grid.
    Bug 12-09: the Cooling widget asked for y 263 under the processor's box (213 px tall = 224 on the grid);
    Plasma snapped it to 256, found it touching the box above and moved it to the next free place, 130 px lower."""
    sx, sy, sw, sh = _screen()
    boxes = [_up(i["h"]) for i in items]
    total = sum(boxes) + GAP * max(0, len(items) - 1)
    if anchor.startswith("top"):
        y = _up(sy + MARGIN)
    elif anchor.startswith("bottom"):
        y = _snap(sy + sh - MARGIN - total)
    else:
        y = _snap(sy + max(MARGIN, (sh - total) // 2))
    for i, box in zip(items, boxes):
        w = _up(i["w"])
        if anchor.endswith("left"):
            i["x"] = _up(sx + MARGIN)
        elif anchor.endswith("right"):
            i["x"] = _snap(sx + sw - MARGIN - w)
        else:
            i["x"] = _snap(sx + (sw - w) // 2)
        i["y"] = y
        i["h"] = box       # asked for less, Plasma rounds it to the nearer line (96 for 103), then the widget grows
        y += box + GAP     # to 112 around its middle - into the box above, and Plasma moves it far down (12-09)


# puts the given widgets out again, each at its place (the desktop's boxes can't be moved by a script)
_PUT_JS = """
var items = JSON.parse(%(items)s);
var ds = desktops(); var d = ds[0];
for (var i = 0; i < ds.length; i++) if (ds[i].screen === 0) d = ds[i];
var out = [];
for (var k = 0; k < items.length; k++) {
    var it = items[k];
    var w = d.addWidget("%(kind)s", it.x, it.y, it.w, it.h);
    w.currentConfigGroup = ["General"];
    w.writeConfig("card", it.card); w.writeConfig("style", it.style); w.writeConfig("gpu", it.gpu);
    w.writeConfig("gpuName", it.gpuName); w.writeConfig("anchor", it.anchor);
    w.writeConfig("naturalHeight", it.natural);
    if (typeof w.reloadConfig === "function") w.reloadConfig();
    out.push(w.id);
}
print("PUT|" + out.join(","));
"""


# taking off before putting back: in its own call - a widget removed in the same script still holds its place
# until Plasma's next turn, the ones put back land on it and Plasma moves them to the next free place (bug 12-09)
_TAKE_OFF_JS = """
var ids = %(ids)s; var ds = desktops(); var n = 0;
for (var i = 0; i < ds.length; i++) {
    var ws = ds[i].widgets("%(kind)s");
    for (var j = 0; j < ws.length; j++) if (ids.indexOf(ws[j].id) >= 0) {
        ws[j].currentConfigGroup = ["General"]; ws[j].writeConfig("leaving", %(leaving)s); ws[j].remove(); n++; }
}
print("OFF|" + n);
"""


def _put(items: List[dict]) -> str:
    """The widgets of `items` out at their x / y (the ones with a wid taken off first, in a call of its own)."""
    ids = [i["wid"] for i in items if i.get("wid")]
    if ids:
        plasma._js(_TAKE_OFF_JS % {"kind": KIND, "ids": json.dumps(ids), "leaving": "true"})
    res = plasma._js(_PUT_JS % {"kind": KIND, "items": json.dumps(json.dumps(items))})
    if "PUT|" not in res and ids:
        # they are off already: one more try, so a hiccup of Plasma doesn't lose the user's widgets
        import time
        time.sleep(1.0)
        res = plasma._js(_PUT_JS % {"kind": KIND, "items": json.dumps(json.dumps(items))})
    return res


def _item(p: Placed) -> dict:
    return {"wid": p.wid, "card": p.card, "style": p.style, "gpu": p.gpu, "gpuName": p.gpu_name,
            "anchor": p.anchor, "natural": p.natural, "w": WIDTH.get(p.style, p.w), "h": p.height}


def arrange(anchor: str, now: Optional[List[Placed]] = None) -> Tuple[bool, str]:
    """The widgets of one place put out again as one tidy column (in the order they stand now)."""
    now = placed() if now is None else now
    mine = sorted((p for p in now if p.anchor == anchor), key=lambda p: (p.y, p.x))
    if not mine:
        return True, ""
    items = [_item(p) for p in mine]
    _column(anchor, items)
    # exactly there, with the box its real height needs (a widget that changed its own height stands off the grid)
    if all(p.x == i["x"] and p.y == i["y"] and p.h == _up(i["h"]) for p, i in zip(mine, items)):
        return True, ""                       # already where they belong
    res = _put(items)
    if "PUT|" not in res:
        return False, res.replace("ERROR ", "").strip() or "Plasma did not answer."
    return True, ""


_HEIGHT_JS = """
var ds = desktops();
for (var i = 0; i < ds.length; i++) {
    var ws = ds[i].widgets("%(kind)s");
    for (var j = 0; j < ws.length; j++) if (ws[j].id === %(wid)d) {
        ws[j].currentConfigGroup = ["General"]; print("H|" + ws[j].readConfig("naturalHeight", 0)); }
}
"""


def _read_height(wid: int) -> int:
    res = plasma._js(_HEIGHT_JS % {"kind": KIND, "wid": wid})
    try:
        return int(float(res.split("H|", 1)[1].split()[0]))
    except (IndexError, ValueError):
        return 0


def _wait_height(wid: int, before: int = 0, wait: float = 8.0) -> int:
    """The height the widget tells once its values are in (a changed one when `before` is given)."""
    import time
    end = time.monotonic() + wait
    h = 0
    while time.monotonic() < end:
        time.sleep(0.7)
        h = _read_height(wid)
        if h > 0 and h != before:
            time.sleep(1.6)                     # the values still coming in may make it a little higher
            return _read_height(wid) or h
    return h


def place(card: str, style: str, anchor: str = DEFAULT_ANCHOR, gpu: int = 0, gpu_name: str = "") -> Tuple[bool, str]:
    """Puts a widget out at the end of the place's column; once it told its real height, the column is tidied."""
    if dryrun.ON:
        dryrun.note_widget("put", card, style, anchor)
        return True, ""
    err = plasma.ensure_installed(KIND)
    if err:
        return False, err
    now = placed()
    w, h = size_of(card, style)
    item = {"wid": 0, "card": card, "style": style, "gpu": gpu, "gpuName": gpu_name, "anchor": anchor,
            "natural": 0, "w": w, "h": h}
    col = [_item(p) for p in sorted((p for p in now if p.anchor == anchor), key=lambda p: (p.y, p.x))] + [item]
    _column(anchor, col)
    res = _put([item])
    if "PUT|" not in res:
        return False, res.replace("ERROR ", "").strip() or "Plasma did not answer."
    try:
        wid = int(res.split("PUT|", 1)[1].split()[0])
    except (IndexError, ValueError):
        return True, ""
    _wait_height(wid)
    return arrange(anchor)


def _config_js(wid: int, key: str, value) -> str:
    return ("var ds = desktops(); for (var i = 0; i < ds.length; i++) { var ws = ds[i].widgets(\"%s\"); "
            "for (var j = 0; j < ws.length; j++) if (ws[j].id === %d) { ws[j].currentConfigGroup = [\"General\"]; "
            "ws[j].writeConfig(\"%s\", %s); if (typeof ws[j].reloadConfig === \"function\") ws[j].reloadConfig(); "
            "print(\"SET|\"); } }" % (KIND, wid, key, json.dumps(value)))


def set_style(wid: int, style: str) -> Tuple[bool, str]:
    """Compact <-> detailed: the widget changes at once, its column is tidied for the new height."""
    if dryrun.ON:
        dryrun.note_widget("style", wid, style)
        return True, ""
    me = next((p for p in placed() if p.wid == wid), None)
    if me is None:
        return False, "That widget is not on the desktop any more."
    before = _read_height(wid)
    plasma._js(_config_js(wid, "style", style))
    _wait_height(wid, before, 5.0)
    now = placed()
    for p in now:                             # the new width, too
        if p.wid == wid:
            p.style = style
    return arrange(me.anchor, now)


def move(wid: int, anchor: str) -> Tuple[bool, str]:
    """To another corner / edge: the end of that column; both columns tidied."""
    return move_many([wid], anchor)


def move_many(wids: List[int], anchor: str) -> Tuple[bool, str]:
    """Several at once (user 12-09): to the end of that column in the order they stood; every column they
    left tidied, then the new one."""
    if dryrun.ON:
        dryrun.note_widget("move", ",".join(str(w) for w in wids), anchor)
        return True, ""
    now = placed()
    order = {a: i for i, a in enumerate(ANCHORS)}
    mine = sorted((p for p in now if p.wid in wids), key=lambda p: (order.get(p.anchor, 0), p.y, p.x))
    if not mine:
        return False, "That widget is not on the desktop any more."
    left = {p.anchor for p in mine if p.anchor != anchor}
    for n, p in enumerate(mine):
        if p.anchor == anchor:
            continue                          # already there: stays where it stands in that column
        plasma._js(_config_js(p.wid, "anchor", anchor))
        p.anchor = anchor
        p.y = 10 ** 6 + n                     # the end of its new column, in this order
    # the new place first: until they are put out there they still stand in the old column, and the ones put
    # back there would land on them (Plasma then moves them far away - bug 12-09)
    ok, err = arrange(anchor, [p for p in now if p.anchor == anchor])
    if not ok:
        return ok, err
    rest = [p for p in now if p.anchor != anchor]
    for a in sorted(left, key=lambda a: order.get(a, 0)):
        ok, err = arrange(a, rest)
        if not ok:
            return ok, err
    return True, ""


_REMOVE_JS = """
var ds = desktops(); var n = 0;
for (var i = 0; i < ds.length; i++) {
    var ws = ds[i].widgets("%(kind)s");
    for (var j = 0; j < ws.length; j++) if (ws[j].id === %(wid)d) { ws[j].remove(); n++; }
}
print("REMOVED|" + n);
"""


def remove(wid: int) -> Tuple[bool, str]:
    """Takes it off; the rest of its column closes up."""
    if dryrun.ON:
        dryrun.note_widget("off", wid)
        return True, ""
    me = next((p for p in placed() if p.wid == wid), None)
    res = plasma._js(_REMOVE_JS % {"kind": KIND, "wid": wid})
    if "REMOVED|" not in res:
        return False, res.replace("ERROR ", "").strip() or "Plasma did not answer."
    return arrange(me.anchor) if me else (True, "")


def remove_many(wids: List[int]) -> Tuple[bool, str]:
    """Several off at once (user 12-09), then each column they were in closes up - one by one would not do:
    tidying a column puts its widgets out again under new ids."""
    if dryrun.ON:
        dryrun.note_widget("off", ",".join(str(w) for w in wids))
        return True, ""
    now = placed()
    gone = [p for p in now if p.wid in wids]
    plasma._js(_TAKE_OFF_JS % {"kind": KIND, "ids": json.dumps([p.wid for p in gone]), "leaving": "true"})
    rest = [p for p in now if p.wid not in wids]
    for a in sorted({p.anchor for p in gone}, key=lambda a: ANCHORS.index(a) if a in ANCHORS else 0):
        ok, err = arrange(a, rest)
        if not ok:
            return ok, err
    return True, ""


def _too_often(anchor: str) -> bool:
    """A brake: a place put out again more than 3 times in a minute stops (a widget whose height never settles
    must not keep the desktop rebuilding - bug 12-09 while testing)."""
    from plundergear import tray_update
    f = tray_update.RUN / "desk-tidy-times.json"
    try:
        times = json.loads(f.read_text())
    except (OSError, ValueError):
        times = {}
    import time
    now = time.time()
    mine = [t for t in times.get(anchor, []) if now - t < 60]
    if len(mine) >= 3:
        return True
    times[anchor] = mine + [now]
    try:
        f.write_text(json.dumps(times))
    except OSError:
        pass
    return False


def tidy(anchor: str = "all", wid: int = 0, height: int = 0) -> int:
    """The widget's own call (`plundergear --panel desk-tidy ANCHOR`): its height changed, or one was taken off -
    the place's column closes up (user 12-09: never a gap). One at a time; a call while one runs makes it go
    round once more, so the last change is always seen."""
    import fcntl
    from plundergear import tray_update
    tray_update.RUN.mkdir(parents=True, exist_ok=True)
    again = tray_update.RUN / "desk-tidy-again"
    lock = open(tray_update.RUN / "desk-tidy.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        again.write_text(anchor if not again.exists() or again.read_text() == anchor else "all")
        return 0
    try:
        for _round in range(5):
            if not on_kde():
                return 0
            now = placed()
            for p in now:
                if wid and p.wid == wid and height > 0:
                    p.natural = height        # the widget told it (its saved setting may still be the old one)
            places = [anchor] if anchor in ANCHORS else sorted({p.anchor for p in now})
            for a in places:
                mine = sorted((p for p in now if p.anchor == a), key=lambda p: (p.y, p.x))
                items = [_item(p) for p in mine]
                _column(a, items)
                if all(p.x == i["x"] and p.y == i["y"] and p.h == _up(i["h"]) for p, i in zip(mine, items)):
                    continue
                if _too_often(a):
                    continue
                arrange(a, now)
            wid = 0
            try:
                anchor = again.read_text().strip() or "all"
                again.unlink()
            except OSError:
                break
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    return 0
