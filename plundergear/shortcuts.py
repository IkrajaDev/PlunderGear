# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Global shortcuts (Rigging -> Shortcuts), straight through KDE's own shortcut service (kglobalaccel over
D-Bus): they work at once, no restart, no file editing while KDE runs.

A shortcut of ours is ON when its action has a key KDE didn't give it by default (that extra key is ours);
switching off takes only that key away, KDE's own keys (Alt+F4, Alt+F2...) always stay."""

import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

META, CTRL, ALT, SHIFT = 0x10000000, 0x04000000, 0x08000000, 0x02000000
from plundergear.attempt import attempt
MODS = [(META, "Super"), (CTRL, "Ctrl"), (ALT, "Alt"), (SHIFT, "Shift")]
NAMED = {0x01000092: "Search", 0x20: "Space", 0x01000004: "Enter", 0x01000005: "Enter", 0x01000010: "Home", 0x01000011: "End",
         0x01000000: "Esc", 0x01000001: "Tab", 0x01000003: "Backspace", 0x01000007: "Del",
         0x01000006: "Insert", 0x01000016: "PgUp", 0x01000017: "PgDown", 0x01000012: "Left",
         0x01000013: "Up", 0x01000014: "Right", 0x01000015: "Down", 0x01000009: "Print",
         0x01000071: "Mute", 0x01000113: "MicMute"}
for _i in range(1, 13):
    NAMED[0x01000030 + _i - 1] = f"F{_i}"

DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
OCR_SCRIPT = DATA / "plundergear" / "ocr.sh"
OCR_DESKTOP = DATA / "applications" / "plundergear-ocr.desktop"
OCR_SRC = Path(__file__).resolve().parent / "assets" / "ocr" / "ocr.sh"


def key_parts(code: int) -> List[str]:
    """Meta+Shift+T -> ['Super', 'Shift', 'T'] (the order people say them)."""
    parts = [name for bit, name in MODS if code & bit]
    k = code & 0x01FFFFFF
    parts.append(NAMED.get(k) or (chr(k).upper() if 0x20 < k < 0x7f else f"#{k:x}"))
    return parts


def key_text(code: int) -> str:
    return "+".join(key_parts(code))


def from_gdk(keyval: int, state) -> Optional[int]:
    """A key press in GTK -> Qt's key code, or None for a lone modifier / a key we don't name."""
    from gi.repository import Gdk
    special = {Gdk.KEY_space: 0x20, Gdk.KEY_Return: 0x01000004, Gdk.KEY_KP_Enter: 0x01000005,
               Gdk.KEY_Home: 0x01000010, Gdk.KEY_End: 0x01000011, Gdk.KEY_Tab: 0x01000001,
               Gdk.KEY_BackSpace: 0x01000003, Gdk.KEY_Delete: 0x01000007, Gdk.KEY_Insert: 0x01000006,
               Gdk.KEY_Page_Up: 0x01000016, Gdk.KEY_Page_Down: 0x01000017, Gdk.KEY_Left: 0x01000012,
               Gdk.KEY_Up: 0x01000013, Gdk.KEY_Right: 0x01000014, Gdk.KEY_Down: 0x01000015,
               Gdk.KEY_Print: 0x01000009}
    for i in range(12):
        special[Gdk.KEY_F1 + i] = 0x01000030 + i
    if keyval in special:
        k = special[keyval]
    else:
        ch = Gdk.keyval_to_unicode(Gdk.keyval_to_upper(keyval))
        if not ch or not chr(ch).isalnum() or ch > 0x7f:
            return None
        k = ord(chr(ch).upper())
    code = k
    if state & Gdk.ModifierType.SUPER_MASK or state & Gdk.ModifierType.MOD4_MASK:
        code |= META
    if state & Gdk.ModifierType.CONTROL_MASK:
        code |= CTRL
    if state & Gdk.ModifierType.MOD1_MASK:
        code |= ALT
    if state & Gdk.ModifierType.SHIFT_MASK:
        code |= SHIFT
    return code


# ------------------------------------------------------------------ kglobalaccel
def _call(method, sig, args, reply=None):
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel", method,
                            GLib.Variant(sig, args), GLib.VariantType(reply) if reply else None,
                            Gio.DBusCallFlags.NONE, 5000, None)
        return res.unpack() if res is not None else ()
    except GLib.Error:
        return None


def get_keys(action: List[str]) -> List[int]:
    r = _call("shortcutKeys", "(as)", (action,), "(a(ai))")
    return [seq[0][0] for seq in r[0] if seq and seq[0] and seq[0][0]] if r else []


def default_keys(action: List[str]) -> List[int]:
    r = _call("defaultShortcutKeys", "(as)", (action,), "(a(ai))")
    return [seq[0][0] for seq in r[0] if seq and seq[0] and seq[0][0]] if r else []


def _known(action: List[str]) -> bool:
    from gi.repository import Gio, GLib
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        r = bus.call_sync("org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel", "allActionsForComponent",
                          GLib.Variant("(as)", ([action[0]],)), GLib.VariantType("(aas)"), Gio.DBusCallFlags.NONE,
                          5000, None).unpack()[0]
        return any(a[:2] == action[:2] for a in r)
    except GLib.Error:
        return False


def set_keys(action: List[str], keys: List[int]) -> bool:
    # doRegister only for an action KDE doesn't know yet: it makes US its owner, and once this process is gone
    # KDE no longer listens for its keys - a changed key then did nothing (user 12-01: Super+G / Super+H)
    if not _known(action):
        _call("doRegister", "(as)", (action,))
    return _call("setForeignShortcutKeys", "(asa(ai))", (action, [([k, 0, 0, 0],) for k in keys])) is not None


def taken_by(code: int, mine: List[str]) -> List[Tuple[List[str], str]]:
    """Who else uses this key: [(their action id, a name to show)]."""
    r = _call("getGlobalShortcutsByKey", "(i)", (code,), "(a(ssssssaiai))")
    out = []
    for act, act_name, comp, comp_name, _ctx, _ctx_name, _keys, _dk in (r[0] if r else []):
        if [comp, act] != mine[:2]:
            same = act_name == comp_name or act == "_launch"
            out.append(([comp, act, comp_name, act_name], act_name if same else f"{act_name} ({comp_name})"))
    return out


def available() -> bool:
    ok = _call("allMainComponents", "()", (), "(aas)") is not None
    _AVAIL.update(at=time.monotonic(), ok=ok)
    return ok


_AVAIL = {"at": -1e9, "ok": None}


def available_known():
    """True / False when asked within the last minute, else None (ask with probe())."""
    return _AVAIL["ok"] if time.monotonic() - _AVAIL["at"] < 60 else None


def probe(done) -> None:
    """available() off the window's thread, done(ok) on it after: KDE's shortcut service starting up (or not
    answering) kept the window still for 2 x 5 s when Shortcuts opened (Manjaro VM, 12-09)."""
    import threading
    from gi.repository import GLib
    if _AVAIL.get("asking"):
        return
    _AVAIL["asking"] = True

    def work():
        ok = attempt(False, available)
        _AVAIL["asking"] = False
        GLib.idle_add(lambda: done(ok) and False)
    threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------------ what we offer
@dataclass
class Shortcut:
    key: str
    title: str
    note: str
    icon: str
    action: List[str]
    combo: int                         # our suggested key
    needs: List[str] = field(default_factory=list)   # packages (OCR)
    legacy: List[str] = field(default_factory=list)  # the user's older own launcher doing the same
    run: str = ""                      # our own hidden launcher runs `plundergear <run>` (Game mode, Close the game...)
    missing_app: str = ""              # set = it can't be switched on: why (PlunderHub not installed)
    kde_own: bool = False              # KDE gives this key by default (Meta+V, Meta+.): shown here, on = it has it
    group: str = ""                    # SHORTCUT_GROUPS key (user 12-01: grouped, many of them now)
    presses: int = 1                   # Close the game: the last key twice - shown "2x" on its key


def _kdeglobals_terminal() -> str:
    """kdeglobals [General] TerminalService (kreadconfig6 ran on the window's thread when Shortcuts opened)."""
    from plundergear import kconfig_read
    return kconfig_read.read("kdeglobals", "General", "TerminalService")


def terminal_action() -> Tuple[List[str], str]:
    """The user's default terminal (KDE's setting), else Konsole."""
    svc = _kdeglobals_terminal() or "org.kde.konsole.desktop"
    name = svc.removesuffix(".desktop").rsplit(".", 1)[-1].capitalize()
    for d in (DATA / "applications", Path("/usr/share/applications")):
        try:
            lines = (d / svc).read_text(errors="replace").splitlines()
        except OSError:
            continue
        name = next((ln[5:].strip() for ln in lines if ln.startswith("Name=")), name)
        break
    return [svc, "_launch", name, name], name


# tesseract's language codes and the languages' own names (Text from the screen; English is always read)
OCR_NAMES = {
    "ces": "Čeština", "dan": "Dansk", "deu": "Deutsch", "ell": "Ελληνικά", "spa": "Español", "fra": "Français",
    "ita": "Italiano", "hun": "Magyar", "nld": "Nederlands", "nor": "Norsk", "pol": "Polski", "por": "Português",
    "ron": "Română", "slk": "Slovenčina", "fin": "Suomi", "swe": "Svenska", "tur": "Türkçe", "rus": "Русский",
    "ukr": "Українська", "jpn": "日本語", "chi_sim": "简体中文"}
_OCR_LANG = {"hu": "hun", "de": "deu", "fr": "fra", "es": "spa", "it": "ita", "pl": "pol", "pt": "por", "nl": "nld",
             "cs": "ces", "sk": "slk", "ro": "ron", "ru": "rus", "uk": "ukr", "sv": "swe", "fi": "fin", "da": "dan",
             "nb": "nor", "nn": "nor", "no": "nor", "tr": "tur", "el": "ell", "ja": "jpn", "zh": "chi_sim"}
_OCR_KEYS = {"hu": "hun", "de": "deu", "at": "deu", "fr": "fra", "es": "spa", "latam": "spa", "it": "ita", "pl": "pol",
             "pt": "por", "br": "por", "nl": "nld", "cz": "ces", "sk": "slk", "ro": "ron", "ru": "rus", "ua": "ukr",
             "se": "swe", "fi": "fin", "dk": "dan", "no": "nor", "tr": "tur", "gr": "ell", "jp": "jpn",
             "cn": "chi_sim"}
OCR_LANG_FILE = OCR_SCRIPT.parent / "ocr-langs"          # what ocr.sh reads: "hun+deu"


def _ocr_guess() -> List[str]:
    """The languages this user writes in: PlunderGear's and the system's language, the formats (an English system
    with Hungarian dates: user 12-14, the accents were lost) and the keyboard layouts. At most 3."""
    import re
    from plundergear import settings

    def text(p):
        try:
            return Path(p).read_text(errors="replace")
        except OSError:
            return ""
    langs = [str(settings.get("language") or ""), os.environ.get("LC_ALL", ""), os.environ.get("LANG", "")]
    langs += os.environ.get("LANGUAGE", "").split(":")
    for ln in text(CONFIG / "plasma-localerc").splitlines():          # KDE's Region and language
        k, eq, v = ln.partition("=")
        if eq and (k.startswith("LC_") or k in ("LANG", "LANGUAGE")):
            langs += v.split(":")
    langs += [v for k, v in sorted(os.environ.items()) if k.startswith("LC_")]
    found = [_OCR_LANG.get(re.split(r"[_.@-]", x.strip().lower())[0], "") for x in langs]
    keys = []
    m = re.search(r"^LayoutList=(.*)$", text(CONFIG / "kxkbrc"), re.M)
    if m:
        keys += m.group(1).split(",")
    m = re.search(r'"XkbLayout"\s+"([^"]*)"', text("/etc/X11/xorg.conf.d/00-keyboard.conf"))
    if m:
        keys += m.group(1).split(",")
    found += [_OCR_KEYS.get(k.strip().lower(), "") for k in keys]
    return list(dict.fromkeys(x for x in found if x))[:3]


def ocr_languages() -> List[str]:
    """tesseract languages besides English: the ones picked (the gear on the tile), else the ones guessed."""
    from plundergear import settings
    picked = settings.get("ocr_langs")
    if isinstance(picked, list):
        return [x for x in picked if x in OCR_NAMES]
    return _ocr_guess()


def set_ocr_languages(langs: List[str]) -> None:
    from plundergear import settings
    settings.set("ocr_langs", list(langs))
    if OCR_SCRIPT.exists():
        _write_ocr_langs()


def _write_ocr_langs() -> None:
    text = "+".join(ocr_languages()) + "\n"
    try:
        if not OCR_LANG_FILE.exists() or OCR_LANG_FILE.read_text() != text:
            OCR_LANG_FILE.write_text(text)
    except OSError:
        pass


def ocr_packages() -> List[str]:
    return ["tesseract", "tesseract-data-eng", "imagemagick", "libnotify", "spectacle"] + \
        [f"tesseract-data-{x}" for x in ocr_languages()]


def ocr_missing_names() -> str:
    """The languages whose data isn't installed ("Magyar, Deutsch"), '' = all in."""
    lack = set(missing([f"tesseract-data-{x}" for x in ocr_languages()]))
    return ", ".join(OCR_NAMES[x] for x in ocr_languages() if f"tesseract-data-{x}" in lack)


def missing(packages: List[str]) -> List[str]:
    from plundergear import pkgdb          # pacman's record read: no pacman -T on the window's thread
    return pkgdb.missing(packages)


# ------------------------------------------------------------------ our own launchers (user 12-01)
def _launcher_file(sc: "Shortcut") -> Path:
    return DATA / "applications" / sc.action[0]


def prepare_launcher(sc: "Shortcut", combo: int) -> str:
    """A hidden launcher KDE ties the shortcut to: it runs PlunderGear (the way it was started) with sc.run."""
    import shlex
    from plundergear import tray
    if sc.key == "openhub":                  # PlunderHub's own command, not PlunderGear's
        cmd = sc.run
    else:
        cmd = " ".join(shlex.quote(c) for c in tray._launch_command()) + (" " + sc.run if sc.run else "")
    keys = "+".join("Meta" if p == "Super" else p for p in key_parts(combo))
    f = _launcher_file(sc)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"[Desktop Entry]\nType=Application\nName={sc.action[2]}\nComment={sc.note}\n"
                 f"Exec={cmd}\nIcon={'plundergear' if sc.key == 'openpg' else sc.icon.removesuffix('-symbolic')}\nNoDisplay=true\n"
                 f"X-KDE-Shortcuts={keys}\n")
    subprocess.run(["kbuildsycoca6"], capture_output=True)
    return ""


def plunderhub_exec() -> str:
    """The command PlunderHub's own menu entry starts it with (field codes off), '' when it isn't installed."""
    import re
    for d in (DATA / "applications", Path("/usr/share/applications"),
              Path("/var/lib/flatpak/exports/share/applications"), DATA / "flatpak/exports/share/applications"):
        try:
            text = (d / "io.github.ikraja.PlunderHub.desktop").read_text(errors="replace")
        except OSError:
            continue
        m = re.search(r"^Exec\s*=\s*(.+)$", text, re.M)
        if m:
            return re.sub(r"\s+%[a-zA-Z]", "", m.group(1)).strip()
    return ""


SHORTCUT_GROUPS = [
    ("windows", "Windows", "Close, size and keep them where you want"),
    ("games", "Games", "While you play"),
    ("tools", "Find and type", "Search, terminal, text from the screen, clipboard, emoji"),
    ("apps", "Open", "Bring an app up from anywhere"),
    ("power", "Restart and shut down", "No question asked - save your work first"),
]
_GROUP = {"close": "windows", "maximize": "windows", "fullscreen": "windows", "keeptop": "windows",
          "closegame": "games", "gamemode": "games", "micmute": "games",
          "search": "tools", "terminal": "tools", "ocr": "tools", "clipboard": "tools", "emoji": "tools",
          "openpg": "apps", "openhub": "apps", "reboot": "power", "halt": "power"}


# ------------------------------------------------------------------ Restart / Shut down: ask first or not (user 12-02)
POWER_FILE = CONFIG / "plundergear" / "power-keys.json"
POWER_ACTIONS = {
    "reboot": {"ask": ["ksmserver", "Reboot", "Session Management", "Reboot"],
               "now": ["ksmserver", "Reboot Without Confirmation", "Session Management", "Reboot Without Confirmation"]},
    "halt": {"ask": ["ksmserver", "Shut Down", "Session Management", "Shut Down"],
             "now": ["ksmserver", "Halt Without Confirmation", "Session Management",
                     "Shut Down Without Confirmation"]},
}


def _power_saved() -> dict:
    import json
    try:
        return json.loads(POWER_FILE.read_text())
    except (OSError, ValueError):
        return {}


def power_mode(key: str) -> str:
    """"ask" (default, user 12-02: a question first) or "now". The first time: a key PlunderGear put on the
    no-question action earlier moves to the asking one."""
    saved = _power_saved()
    if key in saved:
        return saved[key]
    if available():
        set_power_mode(key, "ask")
    return "ask"


def set_power_mode(key: str, mode: str) -> None:
    """The key moves over to KDE's other action (Reboot <-> Reboot Without Confirmation ...)."""
    import json
    new, old = POWER_ACTIONS[key][mode], POWER_ACTIONS[key]["ask" if mode == "now" else "now"]
    moving = [k for k in get_keys(old) if k not in default_keys(old)]
    if moving:
        set_keys(old, [k for k in get_keys(old) if k not in moving])
        set_keys(new, moving + [k for k in get_keys(new) if k not in moving])
    saved = _power_saved()
    saved[key] = mode
    try:
        POWER_FILE.parent.mkdir(parents=True, exist_ok=True)
        POWER_FILE.write_text(json.dumps(saved))
    except OSError:
        pass


def offered() -> List[Shortcut]:
    out = _offered()
    for sc in out:
        sc.group = _GROUP.get(sc.key, "tools")
    return out


def _offered() -> List[Shortcut]:
    term, tname = terminal_action()
    hub = plunderhub_exec()
    return [
        Shortcut("close", "Close a window", "Closes the window you are in", "window-close-symbolic",
                 ["kwin", "Window Close", "KWin", "Close Window"], META | ord("Q")),
        Shortcut("search", "Search", "Finds programs, files and settings",
                 "search-symbolic", ["org.kde.krunner.desktop", "_launch", "KRunner", "KRunner"], META | 0x20),
        Shortcut("terminal", "Terminal", f"Opens {tname}", "utilities-terminal-symbolic", term, META | 0x01000004),
        Shortcut("ocr", "Text from the screen", "Copies the text of a marked area",
                 "scanner-symbolic", ["plundergear-ocr.desktop", "_launch", "Text from the screen",
                                      "Text from the screen"], META | SHIFT | ord("T"), ocr_packages(),
                 ["ocr-szovegfelismeres.desktop", "_launch", "OCR", "OCR"]),
        Shortcut("maximize", "Maximize a window", "Fills the screen, the panel stays", "window-maximize-symbolic",
                 ["kwin", "Window Maximize", "KWin", "Maximize Window"], META | ord("F")),
        Shortcut("fullscreen", "Full screen", "The window takes the whole screen, press again to go back",
                 "view-fullscreen-symbolic", ["kwin", "Window Fullscreen", "KWin", "Make Window Fullscreen"],
                 META | CTRL | ord("F")),
        Shortcut("micmute", "Mute the microphone", "Switches the microphone off and on again",
                 "microphone-sensitivity-muted-symbolic", ["kmix", "mic_mute", "Audio Volume", "Mute Microphone"],
                 META | ord("M")),
        # user 12-01: games, windows, KDE's hidden helpers, opening the two apps
        Shortcut("closegame", "Close the game", ("A frozen game: press twice to close it (with its Proton / Wine "
                                                 "parts)"), "process-stop-symbolic", ["plundergear-closegame.desktop", "_launch", "Close the game",
                                                    "Close the game"], META | SHIFT | ord("Q"), run="--panel closegame",
                 presses=2),
        Shortcut("gamemode", "Game mode", "Full power, no notifications, no sleep - press again to undo",
                 "speedometer", ["plundergear-gamemode.desktop", "_launch", "Game mode", "Game mode"],
                 META | CTRL | ord("G"), run="--panel gamemode toggle"),
        Shortcut("keeptop", "Keep on top", "Keeps the window on top - press again to release",
                 "window-keep-above-symbolic", ["kwin", "Window Above Other Windows", "KWin", "Keep Window Above Others"],
                 META | ord("K")),
        Shortcut("clipboard", "Clipboard history", "What you copied lately - pick one to paste it",
                 "edit-paste-symbolic", ["plasmashell", "show-on-mouse-pos", "plasmashell",
                                         "Show Clipboard Items at Mouse Position"], META | ord("V"), kde_own=True),
        Shortcut("emoji", "Emoji", "Pick an emoji to type", "face-smile-symbolic",
                 ["org.kde.plasma.emojier.desktop", "_launch", "Emoji Selector", "Emoji Selector"], META | ord("."),
                 kde_own=True),
        Shortcut("openpg", "Open PlunderGear", "Brings PlunderGear up from anywhere", "preferences-system-symbolic",
                 ["plundergear-open.desktop", "_launch", "PlunderGear", "PlunderGear"], META | ord("G"), run=""),
        Shortcut("openhub", "Open PlunderHub", "Brings your game library up from anywhere", "input-gamepad-symbolic",
                 # its own hidden launcher like the others (a key set on PlunderHub's menu entry was not heard)
                 ["plundergear-openhub.desktop", "_launch", "PlunderHub", "PlunderHub"],
                 META | ord("H"), run=hub, missing_app="" if hub else "PlunderHub isn't installed"),
        Shortcut("reboot", "Restart", "Asks first, then restarts" if power_mode("reboot") == "ask" else
                 "Restarts right away, without asking", "system-reboot-symbolic",
                 POWER_ACTIONS["reboot"][power_mode("reboot")], META | CTRL | 0x01000010),
        Shortcut("halt", "Shut down", "Asks first, then shuts down" if power_mode("halt") == "ask" else
                 "Shuts down right away, without asking", "system-shutdown-symbolic",
                 POWER_ACTIONS["halt"][power_mode("halt")], META | CTRL | 0x01000011),
    ]


def ours(sc: Shortcut) -> Optional[int]:
    """The key of ours on this action now (one KDE didn't give it by default), or None = off."""
    keys = get_keys(sc.action)
    extra = [k for k in keys if k not in default_keys(sc.action)]
    if sc.legacy and not keys:                   # the older own launcher holds it
        old = get_keys(sc.legacy)
        if old:
            return old[0]
    if sc.kde_own:                               # KDE's own key counts as on; a key the user picked too
        return sc.combo if sc.combo in keys else (extra[0] if extra else None)
    if sc.key in ("terminal", "ocr", "closegame", "gamemode", "openpg", "openhub"):   # launchers: no KDE default
        return sc.combo if sc.combo in keys else (extra[0] if extra else None)
    return sc.combo if sc.combo in extra else (extra[0] if extra else None)


def switch_on(sc: Shortcut, combo: Optional[int] = None, steal: bool = False) -> str:
    """'' = done, else why not."""
    combo = combo or sc.combo
    if sc.missing_app:
        return sc.missing_app + "."
    others = taken_by(combo, sc.action)
    # asked first: nothing is written before the user says whether the key may move over (missing parts go before it)
    if others and not steal and not (sc.key == "ocr" and missing(sc.needs)):
        return "taken:" + "; ".join(n for _a, n in others)
    if sc.key in ("closegame", "gamemode", "openpg", "openhub"):
        prepare_launcher(sc, combo)
    if sc.key == "ocr":
        err = prepare_ocr(combo)
        if err:
            return err
        if sc.legacy:
            set_keys(sc.legacy, [])
    before = _taken().get(sc.key)                # a key taken over earlier: free again once this one holds another
    for act, _n in others:                       # the user said yes: the key moves over to this one
        set_keys(act, [k for k in get_keys(act) if k != combo])
    if others:                                   # remembered: switching ours off gives it back
        taken = _taken()
        taken[sc.key] = {"combo": combo, "from": [act for act, _n in others]}
        _taken_write(taken)
    old = ours(sc)
    keys = [k for k in get_keys(sc.action) if k != old and k != combo]
    # a launcher written a moment ago may not be known to KDE yet - it drops the keys without a word:
    # look whether they stuck, try again for a few seconds
    import time
    for _ in range(12):
        if not set_keys(sc.action, [combo] + keys):
            _give_back(sc)
            return "KDE's shortcut service didn't answer."
        if combo in get_keys(sc.action):
            break
        time.sleep(0.5)
    else:
        _give_back(sc)                           # the other action keeps what it had
        return "KDE didn't take the new keys - try once more in a moment."
    if before and before.get("combo") != combo:
        _return_key(before, sc)
        if not others:
            _taken_write({k: v for k, v in _taken().items() if k != sc.key})
    if sc.key == "search":                       # KRunner in the middle of the screen, not on top
        subprocess.run(["kwriteconfig6", "--file", "krunnerrc", "--group", "General", "--key", "FreeFloating",
                        "true"], capture_output=True)
        subprocess.run(["kquitapp6", "krunner"], capture_output=True)
    return ""


def legacy_active(sc: Shortcut) -> bool:
    return bool(sc.legacy) and not get_keys(sc.action) and bool(get_keys(sc.legacy))


def switch_off(sc: Shortcut) -> str:
    old = ours(sc)
    if old is None:
        return ""
    if legacy_active(sc):
        set_keys(sc.legacy, [])
    else:
        set_keys(sc.action, [k for k in get_keys(sc.action) if k != old])
    _give_back(sc)
    return ""


TAKEN = DATA / "plundergear" / "shortcuts-taken.json"


def _taken() -> dict:
    try:
        import json
        d = json.loads(TAKEN.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _taken_write(d: dict):
    import json
    try:
        TAKEN.parent.mkdir(parents=True, exist_ok=True)
        TAKEN.write_text(json.dumps(d))
    except OSError:
        pass


def _give_back(sc: Shortcut):
    """The key ours took from another action (KWin's Grid View had Meta+G) goes back to it, if still free."""
    taken = _taken()
    rec = taken.pop(sc.key, None)
    if not rec:
        return
    _taken_write(taken)
    _return_key(rec, sc)


def _return_key(rec: dict, sc: Shortcut):
    combo = rec.get("combo")
    if not combo or taken_by(combo, sc.action):
        return
    for act in rec.get("from") or []:
        if isinstance(act, list) and combo not in get_keys(act):
            set_keys(act, get_keys(act) + [combo])


def refresh_ocr_files():
    """An older copy of our OCR script in place: bring it up to date (switched on earlier)."""
    if OCR_SCRIPT.exists():
        try:
            for src, dst in ((OCR_SRC, OCR_SCRIPT), (OCR_SRC.parent / "ocr_pick.py", OCR_SCRIPT.parent / "ocr_pick.py")):
                if not dst.exists() or dst.read_bytes() != src.read_bytes():
                    shutil.copy2(src, dst)
            OCR_SCRIPT.chmod(0o755)
        except OSError:
            pass
        _write_ocr_langs()


def _ocr_desktop_text(combo: int) -> str:
    keys = "+".join("Meta" if p == "Super" else p for p in key_parts(combo))
    return ("[Desktop Entry]\nType=Application\nName=Text from the screen\n"
            "Comment=Copies the text of a marked area\n"
            f"Exec={OCR_SCRIPT}\nIcon=scanner\nNoDisplay=true\n"
            # the usual KDE way to say "this launcher has a global shortcut" (read again at every login)
            f"X-KDE-Shortcuts={keys}\n")


def prepare_ocr(combo: int = 0) -> str:
    """The script + a hidden launcher KDE ties the shortcut to."""
    if missing(ocr_packages()):
        return "parts"
    OCR_SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OCR_SRC, OCR_SCRIPT)
    OCR_SCRIPT.chmod(0o755)
    shutil.copy2(OCR_SRC.parent / "ocr_pick.py", OCR_SCRIPT.parent / "ocr_pick.py")
    _write_ocr_langs()
    OCR_DESKTOP.parent.mkdir(parents=True, exist_ok=True)
    OCR_DESKTOP.write_text(_ocr_desktop_text(combo or META | SHIFT | ord("T")))
    subprocess.run(["kbuildsycoca6"], capture_output=True)
    return ""
