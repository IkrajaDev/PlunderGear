# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Desktop > Look (user 12-03): the PlunderGear look in PlunderHub's colours, dark only for now.

- KDE colours: one colour scheme (PlunderGear.colors). Plasma, the Breeze window frames and the GTK apps take
  their colours from it, and the Breeze icons recolour themselves from it (the user wants no new icons).
- Terminal colours: the same palette written in every installed terminal's own format.
Everything changed is backed up first (state + copies in ~/.local/share/plundergear/look) and "Back to my
old ..." puts it back exactly. A terminal installed later gets the colours at PlunderGear's next start."""

import json
import os
import re
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
STATE_DIR = DATA / "plundergear" / "look"
STATE_FILE = STATE_DIR / "state.json"
BACKUPS = STATE_DIR / "backups"
SCHEME = "PlunderGear"

# PlunderHub's "plunderhub" palette (theme.P is the same) + what a desktop and a terminal need around it
PAL = {
    "bg": "#071a1b",          # deepest: lists, text fields, terminal background
    "bg_alt": "#0b2426",      # windows
    "bg_raised": "#102f31",   # buttons, title bars, tooltips
    "bg_raised2": "#16393b",  # alternate rows on raised surfaces
    "panel": "#051415",       # Plasma's complementary areas (lock screen, OSDs)
    "accent": "#22d3ac",
    "accent_dim": "#159c80",
    "sel_alt": "#0f4a40",
    "fg": "#eaf6f3",
    "fg_dim": "#7fa39c",
    "on_accent": "#04140f",
    "danger": "#e5534b",
    "warn": "#f0b429",
    "link": "#4fd8ff",
    "visited": "#b39ddb",
}

# the 16 terminal colours: tuned to the dark teal (black/white ends match the background and the text)
TERM = {
    "bg": PAL["bg"], "fg": PAL["fg"], "cursor": PAL["accent"], "cursor_text": PAL["on_accent"],
    "sel_bg": PAL["accent"], "sel_fg": PAL["on_accent"],
    # user 12-04: the mint family the user's own kitty has (made from the KDE colours) - no red, purple or blue
    "ansi": ["#2a4443", "#39dfbb", "#69d369", "#f0b429", "#1cb08f", "#7beabb", "#6ce1e5", "#c1d6d1",
             "#6b8380", "#74e9cf", "#96e096", "#f4ca69", "#60c8b1", "#a3f0cf", "#98eaed", "#eaf6f3"],
}


def _rgb(h: str) -> str:
    return ",".join(str(int(h[i:i + 2], 16)) for i in (1, 3, 5))


# ------------------------------------------------------------------ state + backups
def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(st: dict):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(STATE_FILE)


def _backup_file(st: dict, key: str, path: Path):
    """Keep the file as it was before PlunderGear's first change (once; a missing file is noted as missing)."""
    files = st.setdefault("files", {}).setdefault(key, {})
    if str(path) in files:
        return
    if path.is_file():
        dst = BACKUPS / key / (str(len(files)) + "-" + path.name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dst)
        files[str(path)] = str(dst)
    else:
        files[str(path)] = ""


def _restore_files(st: dict, key: str):
    for orig, saved in st.get("files", {}).pop(key, {}).items():
        p = Path(orig)
        try:
            if saved and Path(saved).is_file():
                p.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(saved, p)
            elif not saved and p.exists():
                p.unlink()
        except OSError:
            pass
    shutil.rmtree(BACKUPS / key, ignore_errors=True)


def _write(st: dict, key: str, path: Path, text: str):
    _backup_file(st, key, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _run(cmd: List[str], timeout=20) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def _kread(file: str, group: str, key: str) -> str:
    from plundergear import kconfig_read           # read as files: no kreadconfig6 on the window's thread
    return kconfig_read.read(file, group, key)


def _kwrite(file: str, group: str, key: str, value: Optional[str]):
    if value is None or value == "":
        _run(["kwriteconfig6", "--file", file, "--group", group, "--key", key, "--delete"])
    else:
        _run(["kwriteconfig6", "--file", file, "--group", group, "--key", key, value])


# ------------------------------------------------------------------ KDE colour scheme
def colors_file_text() -> str:
    P = PAL

    def group(name, bg, bg_alt, fg=P["fg"], fg_inactive=P["fg_dim"], active=P["accent"]):
        return (f"[{name}]\nBackgroundAlternate={_rgb(bg_alt)}\nBackgroundNormal={_rgb(bg)}\n"
                f"DecorationFocus={_rgb(P['accent'])}\nDecorationHover={_rgb(P['accent'])}\n"
                f"ForegroundActive={_rgb(active)}\nForegroundInactive={_rgb(fg_inactive)}\n"
                f"ForegroundLink={_rgb(P['link'])}\nForegroundNegative={_rgb(P['danger'])}\n"
                f"ForegroundNeutral={_rgb(P['warn'])}\nForegroundNormal={_rgb(fg)}\n"
                f"ForegroundPositive={_rgb(P['accent'])}\nForegroundVisited={_rgb(P['visited'])}\n\n")
    text = ("# PlunderGear - PlunderHub's colours for KDE Plasma (written by PlunderGear, Desktop > Look)\n\n"
            "[ColorEffects:Disabled]\nColor=7,26,27\nColorAmount=0\nColorEffect=0\nContrastAmount=0.65\n"
            "ContrastEffect=1\nIntensityAmount=0.1\nIntensityEffect=2\n\n"
            "[ColorEffects:Inactive]\nChangeSelectionColor=true\nColor=11,36,38\nColorAmount=0.025\nColorEffect=2\n"
            "ContrastAmount=0.1\nContrastEffect=2\nEnable=false\nIntensityAmount=0\nIntensityEffect=0\n\n")
    text += group("Colors:Button", P["bg_raised"], P["sel_alt"])
    text += group("Colors:Complementary", P["panel"], P["sel_alt"])
    mint_bar = bool(load_state().get("titlebar"))      # user 12-04: the active window's title bar in mint
    text += group("Colors:Header", TITLE_BG if mint_bar else P["bg_raised"], P["bg_alt"],
                  fg=TITLE_FG if mint_bar else P["fg"])
    text += group("Colors:Header][Inactive", P["bg_alt"], P["bg_raised"])
    # selection: mint with dark text, as PlunderHub's accent buttons
    text += (f"[Colors:Selection]\nBackgroundAlternate={_rgb(P['sel_alt'])}\nBackgroundNormal={_rgb(P['accent'])}\n"
             f"DecorationFocus={_rgb(P['accent'])}\nDecorationHover={_rgb(P['accent'])}\n"
             f"ForegroundActive={_rgb(P['on_accent'])}\nForegroundInactive=21,70,60\n"
             f"ForegroundLink=4,60,90\nForegroundNegative=150,30,30\nForegroundNeutral=110,70,0\n"
             f"ForegroundNormal={_rgb(P['on_accent'])}\nForegroundPositive=4,70,50\n"
             f"ForegroundVisited=80,50,120\n\n")
    text += group("Colors:Tooltip", P["bg_raised"], P["bg_alt"])
    text += group("Colors:View", P["bg"], P["bg_alt"])
    text += group("Colors:Window", P["bg_alt"], P["bg_raised"])
    text += (f"[General]\nColorScheme={SCHEME}\nName={SCHEME}\nshadeSortColumn=true\n\n[KDE]\ncontrast=4\n\n"
             f"[WM]\nactiveBackground={_rgb(TITLE_BG if mint_bar else P['bg_raised'])}\n"
             f"activeBlend={_rgb(P['accent'] if mint_bar else P['fg'])}\n"
             f"activeForeground={_rgb(TITLE_FG if mint_bar else P['fg'])}\ninactiveBackground={_rgb(P['bg_alt'])}\n"
             f"inactiveBlend={_rgb(P['fg_dim'])}\ninactiveForeground={_rgb(P['fg_dim'])}\n")
    return text


COLORS_PATH = DATA / "color-schemes" / f"{SCHEME}.colors"
TITLE_BG = "#0f4038"      # the active title bar: deep mint (PlunderHub's selected-row tone, a shade lighter)
TITLE_FG = "#a7f3e0"


def titlebar_on() -> bool:
    return colors_on() and bool(load_state().get("titlebar"))


def titlebar_set(on: bool) -> str:
    """Mint title bar on the active window (KDE apps' toolbars join it - Breeze paints both from the header
    colours); the other windows stay dark, so the one you work in stands out. Part of our colour scheme."""
    st = load_state()
    st["titlebar"] = bool(on)
    save_state(st)
    return colors_apply() if colors_on() else ""
_ACCENT_KEYS = ("AccentColor", "LastUsedCustomAccentColor", "accentColorFromWallpaper")


# the glow PlunderHub has round its scrollbars: the Breeze window shadow in mint (the active window shines)
GLOW = {"ShadowColor": _rgb(PAL["accent"]), "ShadowSize": "ShadowLarge", "ShadowStrength": "160"}


def _kwin_reconfigure():
    for q in ("qdbus6", "qdbus"):
        if shutil.which(q):
            _run([q, "org.kde.KWin", "/KWin", "reconfigure"])
            return
    _run(["dbus-send", "--session", "--dest=org.kde.KWin", "--type=method_call", "/KWin", "org.kde.KWin.reconfigure"])


def colors_on() -> bool:
    return _kread("kdeglobals", "General", "ColorScheme") == SCHEME


def plasma_style() -> str:
    """The Plasma style in use ('default' = Breeze); a global theme may have set it in kdedefaults only."""
    name = _kread("plasmarc", "Theme", "name")
    if not name:
        m = re.search(r"^\[Theme\][^\[]*?^name=(.+)$", _read(CONFIG / "kdedefaults" / "plasmarc"), re.M)
        name = m.group(1).strip() if m else ""
    return name or "default"


def style_follows_scheme(name: str) -> bool:
    """False when the style paints its own colours (a 'colors' file, or highlight pictures with fixed colours
    instead of the colour scheme's): our mint would not show through (user 12-03: red Kickoff highlight)."""
    if name in ("default", "breeze-dark", "breeze-light", "oxygen"):
        return True
    for base in (DATA / "plasma" / "desktoptheme", Path("/usr/share/plasma/desktoptheme")):
        d = base / name
        if not d.is_dir():
            continue
        if (d / "colors").is_file():
            return False
        for w in ("viewitem", "tabbar"):
            for f in (d / "widgets" / f"{w}.svgz", d / "widgets" / f"{w}.svg"):
                if f.is_file():
                    try:
                        raw = f.read_bytes()
                        if raw[:2] == b"\x1f\x8b":
                            import gzip
                            raw = gzip.decompress(raw)
                    except OSError:
                        continue
                    if b"ColorScheme-" not in raw:
                        return False
        return True
    return True


def colors_apply() -> str:
    """'' when it worked, else what went wrong (in words)."""
    if not shutil.which("plasma-apply-colorscheme"):
        return "This needs KDE Plasma (plasma-apply-colorscheme wasn't found)."
    st = load_state()
    if "colors" not in st:
        old = _current_scheme()
        st["colors"] = {"scheme": "" if old == SCHEME else old,
                        "accent": {k: _kread("kdeglobals", "General", k) for k in _ACCENT_KEYS},
                        "glow": {k: _kread("breezerc", "Common", k) for k in GLOW}}
    COLORS_PATH.parent.mkdir(parents=True, exist_ok=True)
    COLORS_PATH.write_text(colors_file_text())
    save_state(st)
    # the scheme's own mint, not a picked accent (a custom accent recolours the selection over ours)
    _kwrite("kdeglobals", "General", "AccentColor", None)
    _kwrite("kdeglobals", "General", "LastUsedCustomAccentColor", None)
    _kwrite("kdeglobals", "General", "accentColorFromWallpaper", "false")
    if colors_on():           # the same name again is "already set": switch away once so the new file is read
        _run(["plasma-apply-colorscheme", "BreezeDark"])
    p = _run(["plasma-apply-colorscheme", SCHEME])
    if not colors_on():
        return (p.stderr or p.stdout).strip() or "Plasma didn't take the colour scheme."
    # a Plasma style with its own fixed colours: Breeze's style (follows the scheme) while ours is on
    style = plasma_style()
    if not style_follows_scheme(style) and shutil.which("plasma-apply-desktoptheme"):
        if "style" not in st["colors"]:
            st["colors"]["style"] = style
            st["colors"]["style_key"] = _kread("plasmarc", "Theme", "name")   # '' = it came from kdedefaults
            save_state(st)
        # applied FIRST: the tool skips (no reload, the running panel stays red) when plasmarc already names it
        _run(["plasma-apply-desktoptheme", "default"])
        # written out: an empty key falls back to the global theme's kdedefaults (the fixed-colour style again)
        _kwrite("plasmarc", "Theme", "name", "default")
    if st.get("glow_off"):
        return ""
    for k, v in GLOW.items():
        _kwrite("breezerc", "Common", k, v)
    _kwin_reconfigure()
    return ""


def glow_on() -> bool:
    return colors_on() and not load_state().get("glow_off")


def glow_set(on: bool) -> str:
    """The mint window glow on/off (with PlunderGear colours in use); off = the window shadow as it was before."""
    st = load_state()
    st["glow_off"] = not on
    save_state(st)
    saved = st.get("colors", {}).get("glow", {})
    for k, v in GLOW.items():
        _kwrite("breezerc", "Common", k, v if on else (saved.get(k) or None))
    _kwin_reconfigure()
    return ""


# user 12-04: no computer restart after the colours. KDE/Qt programs, the panel, Firefox and GTK3 programs
# (KDE's colorreload module) take new colours at once (VM-checked); GTK4 programs read their colours only when
# they start, and nothing from outside makes them read again - so those few get named and reopened.
def stale_colour_apps() -> List[dict]:
    """Open GTK4 programs of this user (they keep the old colours until they are opened again)."""
    me = os.getuid()
    out, seen = [], set()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == os.getpid():
            continue
        try:
            if d.stat().st_uid != me:
                continue
            if "libgtk-4.so" not in (d / "maps").read_text(errors="replace"):
                continue
            argv = [a for a in (d / "cmdline").read_bytes().split(b"\0") if a]
            exe = os.path.basename(os.readlink(d / "exe"))
            cwd = os.readlink(d / "cwd")
        except OSError:
            continue
        if not argv or exe.startswith(("xdg-", "python")) or exe in seen:   # portals; PlunderGear itself
            continue
        seen.add(exe)
        out.append({"pid": int(d.name), "exe": exe, "argv": [a.decode(errors="replace") for a in argv],
                    "cwd": cwd, "name": _app_name(exe)})
    return out


def _app_name(exe: str) -> str:
    """The program's name as the menu shows it (its .desktop file), else the file name."""
    dirs = [DATA] + [Path(x) for x in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
                     if x]
    for d in dirs:
        for f in (d / "applications").glob("*.desktop"):
            try:
                text = f.read_text(errors="replace")
            except OSError:
                continue
            m = re.search(r"^Exec=(\S+)", text, re.M)
            if m and os.path.basename(m.group(1)) == exe and "NoDisplay=true" not in text:
                n = re.search(r"^Name=(.+)$", text, re.M)
                if n:
                    return n.group(1).strip()
    return exe


def reopen_apps(apps: List[dict]) -> str:
    """Close each program the normal way, then start it again as it was started."""
    import time
    for a in apps:
        try:
            os.kill(a["pid"], signal.SIGTERM)
        except OSError:
            pass
    for a in apps:
        for _ in range(50):
            if not Path(f"/proc/{a['pid']}").exists():
                break
            time.sleep(0.1)
    failed = []
    for a in apps:
        if Path(f"/proc/{a['pid']}").exists():
            failed.append(a["name"])            # it didn't close (maybe asks to save): left alone
            continue
        cwd = a["cwd"] if os.path.isdir(a["cwd"]) else str(HOME)
        # a unit of its own: not a child of PlunderGear (closing PlunderGear would take it along)
        cmd = (["systemd-run", "--user", "--collect", "-q", f"--working-directory={cwd}", "--"] + a["argv"]
               if shutil.which("systemd-run") else a["argv"])
        try:
            subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError:
            failed.append(a["name"])
    return ("Didn't reopen: " + ", ".join(failed) + ".") if failed else ""


def _scheme_here(name: str) -> bool:
    return any((b / "color-schemes" / f"{name}.colors").is_file()
               for b in (DATA, Path("/usr/share"), Path("/usr/local/share")))


def _default_scheme() -> str:
    """The scheme KDE uses with none picked: the global theme's (kdedefaults) - KDE leaves the key out of
    kdeglobals for its default, so Breeze Light read back as '' and came back as Breeze Dark (VM 12-06)."""
    m = re.search(r"^\[General\][^\[]*?^ColorScheme=(.+)$", _read(CONFIG / "kdedefaults" / "kdeglobals"), re.M)
    name = m.group(1).strip() if m else ""
    return name if name and name != SCHEME and _scheme_here(name) else "BreezeLight"


def _current_scheme() -> str:
    """The scheme in use. KDE leaves the name out of kdeglobals for Breeze Light (its built-in default) - read
    back as '' it came back as Breeze Dark (VM 12-06); the ColorSchemeHash KDE keeps is the sha1 of the
    scheme's file, so the file with that hash names it."""
    name = _kread("kdeglobals", "General", "ColorScheme")
    if name:
        return name
    want = _kread("kdeglobals", "General", "ColorSchemeHash")
    if want:
        import hashlib
        for b in (DATA, Path("/usr/share"), Path("/usr/local/share")):
            for f in sorted((b / "color-schemes").glob("*.colors")):
                try:
                    if hashlib.sha1(f.read_bytes()).hexdigest() == want:
                        return f.stem
                except OSError:
                    continue
    return _default_scheme()


def _pstyle_here(name: str) -> bool:
    return name in ("default", "breeze-dark", "breeze-light", "oxygen") or any(
        (b / "plasma" / "desktoptheme" / name).is_dir() for b in (DATA, Path("/usr/share"), Path("/usr/local/share")))


def colors_restore() -> str:
    """Back to the colours before ours. No saved 'before' (a reinstall's backup brought the desktop's look
    without PlunderGear's own settings): KDE's Breeze Dark, the window shadow back to Breeze's own; a saved
    scheme / style this system doesn't have (another distro's own) falls back the same way."""
    st = load_state()
    saved = st.get("colors") or {}
    if not saved and not colors_on():
        return ""
    if saved.get("style") and not _pstyle_here(saved["style"]):
        saved["style"], saved["style_key"] = "default", ""
    for k, v in saved.get("accent", {}).items():
        _kwrite("kdeglobals", "General", k, v or None)
    glow_saved = saved.get("glow") or {k: "" for k in GLOW}
    for k, v in glow_saved.items():
        _kwrite("breezerc", "Common", k, v or None)
    _kwin_reconfigure()
    if saved.get("style") and plasma_style() == "plundergear" and "icons" in st:
        # the glowing icons' Plasma style stays: the old style comes back when those are switched off
        st["icons"]["style"], st["icons"]["style_key"] = saved["style"], saved.get("style_key") or ""
        save_state(st)
    elif saved.get("style"):
        # applied before the key is put back: with plasmarc already naming it the tool skips the reload
        if shutil.which("plasma-apply-desktoptheme"):
            _run(["plasma-apply-desktoptheme", saved["style"]])
        _kwrite("plasmarc", "Theme", "name", saved.get("style_key") or None)
    old = saved.get("scheme") or _default_scheme()
    if not _scheme_here(old):
        old = _default_scheme()
    p = _run(["plasma-apply-colorscheme", old])
    if colors_on():
        return (p.stderr or p.stdout).strip() or f"Plasma didn't go back to {old}."
    st.pop("colors", None)
    save_state(st)
    return ""


# ------------------------------------------------------------------ glowing icons
# user 12-04: the one-colour (symbolic) icons of places, categories and devices (Dolphin's Places, Kickoff's
# sidebar, the file dialogs) in glowing mint. Still the user's Breeze icons, only recoloured: an icon theme
# "PlunderGear" that mirrors Breeze Dark (links) and holds recoloured copies of those icons. They use the
# scheme's Highlight class, which KDE swaps to the dark highlighted text on a selected line (no mint on mint).
ICONS_NAME = "PlunderGear"
ICONS_DST = DATA / "icons" / ICONS_NAME
ICONS_BASE = Path("/usr/share/icons/breeze-dark")
# user 12-04 round 3: EVERY one-colour icon of every group (toolbar actions, emblems, emotes ... too) - with the
# switch on no white icon is left anywhere in KDE; full-colour icons stay as they are (_mono_icon)
ICONS_CONTEXTS = None
# + the ones the application menu and Dolphin's Places show from other groups (Kickoff's own: plasma-desktop
# applets/kickoff + the kicker models; Recent in Dolphin); a toolbar showing one of these gets the mint too
ICONS_EXTRA = {"bookmarks", "applications-all", "view-list-icons", "help-about", "compass", "document-open-recent",
               "folder-open-recent", "system-suspend", "system-reboot", "system-shutdown", "system-log-out",
               "system-switch-user", "system-lock-screen", "view-history", "system-suspend-hibernate",
               "system-hibernate", "system-suspend-hybrid", "speedometer", "configure", "window-pin"}
# full-colour icons that look white (greys only, a dot of colour): their greys tinted mint (the tray's popup)
ICONS_TINT = {"device-notifier", "kdeconnect", "preferences-kde-connect"}
_STYLE_RE = re.compile(r"<style[^>]*>.*?</style>", re.S)
_HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def _menu_icons() -> set:
    """Every icon the application menu's categories name (.directory files: the system's, the apps' own and
    the user's own menu edits) - whatever group Breeze keeps them in (user 12-04: all of them in mint)."""
    dirs = [DATA] + [Path(d) for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
                     if d]
    names = set()
    for d in dirs:
        for f in (d / "desktop-directories").glob("*.directory"):
            try:
                m = re.search(r"^Icon=(.+)$", f.read_text(errors="replace"), re.M)
            except OSError:
                continue
            if m and "/" not in m.group(1):
                names.add(m.group(1).strip())
    return names


_EXTRA_NOW: set = set()


# the tray's icons that Breeze keeps among the toolbar actions (brightness, volume, notifications ...)
ICONS_EXTRA_PREFIX = ("brightness-", "high-brightness", "low-brightness", "audio-", "notification", "network-",
                      "media-playback-", "media-skip-", "media-seek-", "media-eject", "media-mount",
                      "input-keyboard-virtual", "night-light", "redshift", "edit-paste", "arrow-up", "arrow-down")


def _extra_icon(stem: str) -> bool:
    base = stem[:-9] if stem.endswith("-symbolic") else stem
    return (stem in ICONS_EXTRA or base in ICONS_EXTRA or stem in _EXTRA_NOW or base in _EXTRA_NOW
            or base.startswith(ICONS_EXTRA_PREFIX))


# colours a one-colour Breeze icon may still hold: invisible black placeholder rects, faint dark-grey overlays
_NEUTRAL = {"#000", "#000000", "#232629", "#2a2e32", "#31363b"}


def _mono_icon(text: str) -> bool:
    """A Breeze one-colour icon: painted with the scheme's text colour, no colour of its own."""
    if "ColorScheme-Text" not in text or "<image" in text:
        return False
    # an icon that also uses the scheme's other colours (the accent-coloured folders) is a full-colour one;
    # the dark Background class is fine (a shaded disc under a sign: the tray's monitor)
    if set(re.findall(r'class="[^"]*?(ColorScheme-[A-Za-z]+)', text)) - {"ColorScheme-Text",
                                                                          "ColorScheme-Background"}:
        return False
    return all(h.lower() in _NEUTRAL or _grey(h) for h in _HEX_RE.findall(_STYLE_RE.sub("", text)))


def _grey(h: str) -> bool:
    h = h[1:]
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) not in (6, 8):
        return False
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    # near-black counts too: Breeze's invisible placeholder rects are often #00000f-ish (the tray's monitor)
    return max(r, g, b) - min(r, g, b) <= 12 or max(r, g, b) <= 0x20


def _tint_icon(text: str) -> str:
    """The light greys and whites of a full-colour icon in mint (darker greys a deeper mint, the darkest stay);
    real colours (blue, orange ...) are kept."""
    ar, ag, ab = (int(PAL["accent"][i:i + 2], 16) for i in (1, 3, 5))

    def tint(m):
        h = m.group(0)[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) != 6:
            return m.group(0)
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
        if max(r, g, b) - min(r, g, b) > 28 or lum < 0.35:
            return m.group(0)
        k = 0.45 + 0.55 * lum
        return "#%02x%02x%02x" % (min(255, int(ar * k)), min(255, int(ag * k)), min(255, int(ab * k)))
    return _HEX_RE.sub(tint, text)


def _glow_icon(text: str) -> str:
    """A Breeze icon theme icon in mint (scheme Highlight) with the soft mint glow under it."""
    text = _STYLE_RE.sub('<style type="text/css" id="current-color-scheme">.ColorScheme-Highlight { color: %s; }'
                         '</style>' % PAL["accent"], text, count=1)
    m = re.search(r"<svg\b[^>]*>", text)
    vb = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)', m.group(0)) if m else None
    wd = re.search(r'\swidth="([\d.]+)', m.group(0)) if m else None
    size = float(vb.group(1)) if vb else float(wd.group(1)) if wd else 16.0
    return _halo_svg(text, size)


_SVGNS = "http://www.w3.org/2000/svg"


def _no_paint(el) -> bool:
    """An element that paints nothing (a placeholder frame, a dark overlay): it gets no glow."""
    style = (el.get("style") or "").replace(" ", "").lower()
    fill = el.get("fill") or (re.search(r"(?:^|;)fill:([^;]+)", style) or [None, ""])[1]
    stroke = el.get("stroke") or (re.search(r"(?:^|;)stroke:([^;]+)", style) or [None, ""])[1]
    if (fill or "").lower() in _NEUTRAL or re.search(r"opacity:0(?:\.0+)?(?:;|$)", style):
        return True
    return (fill or "").lower() == "none" and (not stroke or stroke.lower() == "none")


def _halo_svg(text: str, size: float) -> str:
    """The one-colour parts (scheme Text -> Highlight: mint, dark on a chosen line) + the glow: KDE's icon
    loader draws no SVG filters (a blur is skipped, VM-checked 12-04), so the glow is each coloured part's
    outline a few times over, wider and fainter each time, in mint written out (Qt leaves an inherited
    currentColor stroke black). Only the coloured parts glow - never an invisible placeholder frame."""
    import copy
    import xml.etree.ElementTree as ET
    text = text.replace("ColorScheme-Text", "ColorScheme-Highlight")
    for prefix, uri in re.findall(r'xmlns:([\w-]+)="([^"]+)"', text):
        ET.register_namespace(prefix, uri)
    ET.register_namespace("", _SVGNS)
    try:
        root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text))
    except ET.ParseError:
        return text
    parent = {c: p for p in root.iter() for c in p}

    def inside(el, tags):
        while el in parent:
            el = parent[el]
            if el.tag.split("}")[-1] in tags or "ColorScheme-Highlight" in (el.get("class") or ""):
                return True
        return False

    tops = [el for el in root.iter() if "ColorScheme-Highlight" in (el.get("class") or "")
            and el.tag.split("}")[-1] not in ("style", "defs") and not inside(el, ("defs", "style", "mask",
                                                                                     "clipPath"))]

    def prep(el):
        for c in list(el):
            if _no_paint(c):
                el.remove(c)
            else:
                prep(c)
        for k in ("id", "class", "fill", "stroke", "stroke-width", "fill-opacity"):
            el.attrib.pop(k, None)
        if el.get("style"):
            st = ";".join(x for x in el.get("style").split(";")
                          if x.split(":")[0].strip() not in ("fill", "stroke", "stroke-width", "fill-opacity"))
            el.set("style", st)

    # an invisible placeholder frame (fill="none") stays invisible in GTK too: GTK's one-colour loader forces a
    # fill on every path, so a 32 px hard disk became a solid mint square (user 12-17, the drive tiles)
    for el in root.iter():
        if (el.tag.split("}")[-1] in ("path", "rect", "circle", "ellipse", "polygon") and not len(el)
                and (el.get("fill") or "").lower() == "none" and not (el.get("stroke") or el.get("style"))):
            el.set("opacity", "0")
    for el in tops:
        if _no_paint(el) and not len(el):
            continue
        p = parent[el]
        at = list(p).index(el)
        for i, (width, alpha) in enumerate(GLOW_RINGS):
            halo = copy.deepcopy(el)
            prep(halo)
            g = ET.Element("{%s}g" % _SVGNS, {
                "opacity": "%.2f" % alpha,
                "style": "fill:none;stroke:%s;stroke-width:%.2f;stroke-linejoin:round;stroke-linecap:round"
                         % (PAL["accent"], width * size / 16)})
            g.append(halo)
            p.insert(at + i, g)
    return ET.tostring(root, encoding="unicode")


# the glow rings, for a 16 px icon (wider ones scale): (outline width, opacity) - wide and faint first
GLOW_RINGS = ((3.2, 0.10), (2.2, 0.16), (1.3, 0.26))


# the panel's own icons (tray: volume, network, battery, notifications ...) come from the Plasma style, not the
# icon theme: a Plasma style "plundergear" = Breeze's (links) with its icons recoloured + glowing the same way
PSTYLE_ID = "plundergear"
PSTYLE_BASE = Path("/usr/share/plasma/desktoptheme/default")
PSTYLE_DST = DATA / "plasma" / "desktoptheme" / PSTYLE_ID
PSTYLE_WIDGETS = ("arrows",)              # the tray's show-more arrow (and the panel's other little arrows)


def _pstyle_build() -> str:
    import gzip
    if not (PSTYLE_BASE / "icons").is_dir():
        return "Breeze's Plasma style wasn't found."
    tmp = PSTYLE_DST.with_name(PSTYLE_ID + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for e in sorted(PSTYLE_BASE.iterdir()):
        if e.name == "metadata.json":
            try:
                meta = json.loads(e.read_text())
            except (OSError, ValueError):
                meta = {"KPlugin": {}}
            kp = meta.setdefault("KPlugin", {})
            for k in [k for k in kp if k.startswith(("Name", "Description"))]:
                kp.pop(k)
            kp.update({"Id": PSTYLE_ID, "Name": "PlunderGear",
                       "Description": "Breeze with glowing mint panel icons (PlunderGear)"})
            (tmp / e.name).write_text(json.dumps(meta, indent=4))
        elif e.name in ("icons", "widgets") and e.is_dir():
            (tmp / e.name).mkdir()
            for f in sorted(e.iterdir()):
                if e.name == "widgets" and f.stem not in PSTYLE_WIDGETS:
                    (tmp / e.name / f.name).symlink_to(f.resolve())
                    continue
                try:
                    raw = f.read_bytes()
                    text = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode()
                except (OSError, ValueError):
                    text = ""
                if "ColorScheme-Text" in text:
                    out = _halo_svg(text, 22.0).encode()
                    (tmp / e.name / f.name).write_bytes(gzip.compress(out) if f.suffix == ".svgz" else out)
                else:
                    (tmp / e.name / f.name).symlink_to(f.resolve())
        else:
            (tmp / e.name).symlink_to(e)
    shutil.rmtree(PSTYLE_DST, ignore_errors=True)
    tmp.rename(PSTYLE_DST)
    cache = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache")
    for c in cache.glob("plasma_theme_%s*" % PSTYLE_ID):        # KSvg keeps the old pictures otherwise
        try:
            c.unlink()
        except OSError:
            pass
    return ""


def _pstyle_apply(name: str, key: Optional[str]):
    """The Plasma style switched (the tool first: it skips the reload when plasmarc already names it)."""
    if shutil.which("plasma-apply-desktoptheme"):
        if plasma_style() == name:
            _run(["plasma-apply-desktoptheme", "breeze-dark" if name != "breeze-dark" else "default"])
        _run(["plasma-apply-desktoptheme", name])
    _kwrite("plasmarc", "Theme", "name", key)


def _panel_reload():
    """Plasma keeps drawing the panel's icons from its caches after a style/icon change (VM 12-04): the old
    pictures out and the panel restarted once (a blink of the panel; open windows stay)."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache")
    for pat in ("icon-cache.kcache", "plasma_theme_*.kcache", "plasma-svgelements*", "ksvg-elements*"):
        for c in cache.glob(pat):
            try:
                c.unlink()
            except OSError:
                pass
    if not _run(["pgrep", "-u", str(os.getuid()), "-x", "plasmashell"]).stdout.strip():
        return
    unit = "plasma-plasmashell.service"
    if _run(["systemctl", "--user", "is-active", "--quiet", unit]).returncode == 0:
        # Plasma's unit allows 3 starts a minute: icons on / off / on within a minute left the desktop without
        # its panel for good (VM 12-06) - the count is cleared first, and a failed start started again
        _run(["systemctl", "--user", "reset-failed", unit])
        _run(["systemctl", "--user", "restart", unit], timeout=30)
        if _run(["systemctl", "--user", "is-active", "--quiet", unit]).returncode != 0:
            _run(["systemctl", "--user", "reset-failed", unit])
            _run(["systemctl", "--user", "start", unit], timeout=30)
    elif shutil.which("kquitapp6") and shutil.which("kstart"):
        _run(["kquitapp6", "plasmashell"], timeout=30)
        subprocess.Popen(["kstart", "plasmashell"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    _plasma_wait(20)


def _plasma_wait(seconds: float) -> bool:
    """Wait until the restarted panel takes scripts again (the wheel / wallpaper right after would fail)."""
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if "pg-ok" in _plasma_script("print('pg-ok');").stdout:
            return True
        time.sleep(0.5)
    return False


def icons_on() -> bool:
    return _kread("kdeglobals", "Icons", "Theme") == ICONS_NAME and (ICONS_DST / "index.theme").is_file()


def icons_build() -> str:
    """(Re)make the PlunderGear icon theme from the installed Breeze Dark ('' = done)."""
    base_index = ICONS_BASE / "index.theme"
    if not base_index.is_file():
        return "The Breeze Dark icons aren't installed (breeze-icons)."
    global _EXTRA_NOW
    _EXTRA_NOW = {n[:-9] if n.endswith("-symbolic") else n for n in _menu_icons()}
    tmp = ICONS_DST.with_name(ICONS_NAME + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    idx = base_index.read_text()
    idx = re.sub(r"^(Name|Comment)(\[[^\]]*\])?=.*\n", "", idx, flags=re.M)
    idx = idx.replace("[Icon Theme]\n", "[Icon Theme]\nName=PlunderGear\n"
                      "Comment=Breeze Dark with every one-colour icon in glowing mint\n", 1)
    idx = re.sub(r"^Inherits=.*$", "Inherits=breeze-dark,breeze,hicolor", idx, count=1, flags=re.M)
    (tmp / "index.theme").write_text(idx)
    done = 0
    for top in sorted(ICONS_BASE.iterdir()):
        if top.name in ("index.theme", "icon-theme.cache"):
            continue
        whole = ICONS_CONTEXTS is None or top.name in ICONS_CONTEXTS
        if not top.is_dir() or not (whole or any(_extra_icon(f.stem) for f in top.glob("*/*.svg"))):
            (tmp / top.name).symlink_to(top)
            continue
        for sub in sorted(top.iterdir()):
            dst = tmp / top.name / sub.name
            if not sub.is_dir():
                continue
            if not whole and not any(_extra_icon(f.stem) for f in sub.glob("*.svg")):
                (tmp / top.name).mkdir(exist_ok=True)
                dst.symlink_to(sub)
                continue
            dst.mkdir(parents=True)
            for f in sub.iterdir():
                if f.is_symlink() and not os.readlink(f).startswith("/"):
                    # Breeze's own alias (a link to another icon of the theme): the same link here, so the
                    # recoloured icon is written once (not ~37000 copies, 195 MB)
                    dst_f = dst / f.name
                    dst_f.symlink_to(os.readlink(f))
                    if (dst_f.exists() or (sub / os.readlink(f)).exists()):
                        continue
                    dst_f.unlink()
                real = f.resolve()
                if f.suffix == ".svg" and real.is_file() and (whole or _extra_icon(f.stem)):
                    try:
                        text = real.read_text()
                    except (OSError, UnicodeDecodeError):
                        text = ""
                    if _mono_icon(text):
                        (dst / f.name).write_text(_glow_icon(text))
                        done += 1
                        continue
                    base = f.stem[:-9] if f.stem.endswith("-symbolic") else f.stem
                    if base in ICONS_TINT and "ColorScheme-Text" not in text:
                        (dst / f.name).write_text(_tint_icon(text))
                        continue
                (dst / f.name).symlink_to(real)
    if not done:
        shutil.rmtree(tmp, ignore_errors=True)
        return "No Breeze icon could be recoloured."
    shutil.rmtree(ICONS_DST, ignore_errors=True)
    tmp.rename(ICONS_DST)
    st = load_state()
    st.setdefault("icons", {})["built_from"] = int(base_index.stat().st_mtime)
    st["icons"]["menu"] = sorted(_EXTRA_NOW)
    try:
        st["icons"]["style_from"] = int((PSTYLE_BASE / "icons").stat().st_mtime)
    except OSError:
        pass
    save_state(st)
    return ""


def _change_icons(name: str) -> subprocess.CompletedProcess:
    tool = "/usr/lib/plasma-changeicons"
    if Path(tool).is_file():
        return _run([tool, name])
    _kwrite("kdeglobals", "Icons", "Theme", name)
    return subprocess.CompletedProcess([], 0, "", "")


def _tray_icons(mint: bool):
    """PlunderGear's own panel buttons draw their icon themselves: told to go mint (and glow) too (user 12-04)."""
    try:
        from plundergear import tray
        tray.set_button_icons(mint)
    except Exception:                               # noqa: BLE001 - the desktop's icons are done either way
        pass


def icons_set(on: bool) -> str:
    st = load_state()
    if on:
        if "icons" not in st or "theme" not in st["icons"]:
            old = _kread("kdeglobals", "Icons", "Theme")
            st.setdefault("icons", {})["theme"] = "" if old == ICONS_NAME else old
            save_state(st)
        st = load_state()
        if "style" not in st["icons"]:
            cur = plasma_style()
            st["icons"]["style"] = "" if cur == PSTYLE_ID else cur
            st["icons"]["style_key"] = "" if cur == PSTYLE_ID else _kread("plasmarc", "Theme", "name")
            save_state(st)
        err = icons_build() or _pstyle_build()
        if err:
            return err
        _change_icons(ICONS_NAME)
        _pstyle_apply(PSTYLE_ID, PSTYLE_ID)
        if not icons_on():
            return "Plasma didn't take the icons."
        _panel_reload()
        _tray_icons(True)
        return ""
    saved = dict(st.get("icons", {}))
    if saved.get("style") and not _pstyle_here(saved["style"]):     # another distro's own style
        saved["style"], saved["style_key"] = "", ""
    if saved.get("theme") and not any((b / saved["theme"] / "index.theme").is_file()
                                      for b in (DATA / "icons", HOME / ".icons", Path("/usr/share/icons"))):
        saved["theme"] = ""
    if plasma_style() == PSTYLE_ID:              # the Plasma style it had (colours on: Breeze's, set by them)
        _pstyle_apply(saved.get("style") or "default", saved.get("style_key") or None)
    shutil.rmtree(PSTYLE_DST, ignore_errors=True)
    _change_icons(saved.get("theme") or "breeze-dark")
    if not saved.get("theme"):
        _kwrite("kdeglobals", "Icons", "Theme", None)        # it was never set: the global theme's own again
    shutil.rmtree(ICONS_DST, ignore_errors=True)
    st = load_state()
    st.pop("icons", None)
    save_state(st)
    _panel_reload()
    _tray_icons(False)
    return ""


def icons_refresh():
    """Breeze updated, or a new menu group came, since the theme was made: make it again."""
    try:
        now = int((ICONS_BASE / "index.theme").stat().st_mtime)
    except OSError:
        return
    if not icons_on():
        return
    saved = load_state().get("icons", {})
    menu = sorted({n[:-9] if n.endswith("-symbolic") else n for n in _menu_icons()})
    if saved.get("built_from") != now or saved.get("menu") != menu:   # a program brought a new menu group
        icons_build()
    try:
        pnow = int((PSTYLE_BASE / "icons").stat().st_mtime)
    except OSError:
        return
    if plasma_style() == PSTYLE_ID and saved.get("style_from") != pnow:   # Plasma updated: its icons again
        if not _pstyle_build():
            st = load_state()
            st.setdefault("icons", {})["style_from"] = pnow
            save_state(st)


# ------------------------------------------------------------------ ship's wheel on the menu button
MENU_WHEEL_SRC = Path(__file__).resolve().parent / "assets" / "look" / "menu-wheel.png"
MENU_WHEEL_DST = STATE_DIR / "menu-wheel.png"
_MENUS = ("org.kde.plasma.kickoff", "org.kde.plasma.kicker", "org.kde.plasma.kickerdash")
_MENU_DEFAULT = "start-here-kde-symbolic"


def menu_wheel_on() -> bool:
    return "menu_icon" in load_state()


def menu_wheel_set(on: bool) -> str:
    st = load_state()
    if on:
        if not MENU_WHEEL_SRC.is_file():
            return "The wheel picture is missing from PlunderGear's files."
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(MENU_WHEEL_SRC, MENU_WHEEL_DST)
        js = ("var out=[]; panels().forEach(function(p){ p.widgets().forEach(function(w){ if (%s.indexOf(w.type)"
              " >= 0) { w.currentConfigGroup=['General']; out.push([w.id, w.readConfig('icon', '')]);"
              " w.writeConfig('icon', %s); } }); }); print(JSON.stringify(out));"
              % (json.dumps(list(_MENUS)), json.dumps(str(MENU_WHEEL_DST))))
        p = _plasma_script(js)
        m = re.search(r"\[.*\]", p.stdout, re.S)
        try:
            found = json.loads(m.group(0)) if m else None
        except ValueError:
            found = None
        if found is None:
            return "Plasma's panel didn't answer (is plasmashell running?)."
        if not found:
            return "No application menu button was found on the panels."
        old = dict(st.get("menu_icon", {}))
        for wid, icon in found:
            if icon != str(MENU_WHEEL_DST):
                old.setdefault(str(wid), icon)
        st["menu_icon"] = old
        save_state(st)
        return ""
    saved = st.get("menu_icon", {})
    js = ("var old=%s; panels().forEach(function(p){ p.widgets().forEach(function(w){ if (%s.indexOf(w.type) >= 0)"
          " { w.currentConfigGroup=['General']; if (w.readConfig('icon', '') == %s) w.writeConfig('icon',"
          " old[String(w.id)] || %s); } }); });"
          % (json.dumps(saved), json.dumps(list(_MENUS)), json.dumps(str(MENU_WHEEL_DST)), json.dumps(_MENU_DEFAULT)))
    p = _plasma_script(js)
    if p.returncode != 0:
        return (p.stderr or p.stdout).strip() or "Plasma's panel didn't answer (is plasmashell running?)."
    st.pop("menu_icon", None)
    save_state(st)
    return ""


# ------------------------------------------------------------------ wallpaper
# "Storm" (user 12-03, the only one for now): a KDE wallpaper package, one picture per screen shape (16:9, 16:10,
# 21:9, 32:9 ...) up to 4K/5K - Plasma picks the closest one for each monitor
# (PlunderGearTools/make_storm_wallpaper.py cuts them from the original)
WALL_NAME = "Storm"
WALL_SRC = Path(__file__).resolve().parent / "assets" / "wallpaper" / "PlunderGearStorm"
WALL_DST = DATA / "wallpapers" / "PlunderGearStorm"
_LOCK = ["--file", "kscreenlockerrc", "--group", "Greeter", "--group", "Wallpaper", "--group", "org.kde.image",
         "--group", "General", "--key", "Image"]


def _plasma_script(js: str) -> subprocess.CompletedProcess:
    for q in ("qdbus6", "qdbus"):
        if shutil.which(q):
            return _run([q, "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell.evaluateScript", js])
    return _run(["dbus-send", "--session", "--print-reply", "--dest=org.kde.plasmashell", "/PlasmaShell",
                 "org.kde.PlasmaShell.evaluateScript", "string:" + js])


def _desktop_wallpapers() -> Optional[list]:
    js = ("var out=[]; desktops().forEach(function(d){ d.currentConfigGroup=['Wallpaper', d.wallpaperPlugin, "
          "'General']; out.push([d.id, d.wallpaperPlugin, d.readConfig('Image', '')]); }); print(JSON.stringify(out));")
    p = _plasma_script(js)
    m = re.search(r"\[.*\]", p.stdout, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def wallpaper_on() -> bool:
    return "wallpaper" in load_state()


def wallpaper_apply() -> str:
    if not WALL_SRC.is_dir():
        return "The wallpaper pictures are missing from PlunderGear's files."
    st = load_state()
    if "wallpaper" not in st:
        old = _desktop_wallpapers()
        if old is None:
            return "Plasma's desktop didn't answer (is plasmashell running?)."
        st["wallpaper"] = {"desktops": old, "lock": _run(["kreadconfig6"] + _LOCK).stdout.strip()}
    shutil.rmtree(WALL_DST, ignore_errors=True)
    shutil.copytree(WALL_SRC, WALL_DST)
    save_state(st)
    url = str(WALL_DST) + "/"
    js = ("desktops().forEach(function(d){ d.wallpaperPlugin='org.kde.image'; d.currentConfigGroup=['Wallpaper',"
          "'org.kde.image','General']; d.writeConfig('Image', %s); d.writeConfig('FillMode', 2); });" % json.dumps(url))
    p = _plasma_script(js)
    if p.returncode != 0:
        return (p.stderr or p.stdout).strip() or "Plasma didn't take the wallpaper."
    _run(["kwriteconfig6"] + _LOCK + [url])      # the lock screen too
    return ""


def wallpaper_restore() -> str:
    """Every desktop showing Storm gets its old picture back. After a reinstall the desktops' numbers may differ
    and the old picture may not be on this system: such a desktop gets the first old picture still here, else
    Plasma's own default (also when no 'before' was saved at all)."""
    st = load_state()
    saved = st.get("wallpaper") or {}
    old = {}
    for did, plugin, image in saved.get("desktops", []):
        if plugin == "org.kde.image" and image and not _wall_here(image):
            continue
        old[str(did)] = [plugin, image]
    first = next((v for v in old.values() if v[0] == "org.kde.image" and v[1]), None) or \
        next(iter(old.values()), None) or ["org.kde.image", _default_wallpaper()]
    js = ("var old=%s, first=%s, ours=%s; desktops().forEach(function(d){ d.currentConfigGroup=['Wallpaper',"
          "'org.kde.image','General']; if (d.readConfig('Image','').indexOf(ours) < 0) return;"
          " var o=old[String(d.id)] || first; d.wallpaperPlugin=o[0]; d.currentConfigGroup=['Wallpaper', o[0],"
          " 'General']; d.writeConfig('Image', o[1]); });" % (json.dumps(old), json.dumps(first), json.dumps(str(WALL_DST))))
    p = _plasma_script(js)
    if p.returncode != 0:
        return (p.stderr or p.stdout).strip() or "Plasma's desktop didn't answer (is plasmashell running?)."
    lock = saved.get("lock") or ""
    if str(WALL_DST) in _run(["kreadconfig6"] + _LOCK).stdout:
        _run(["kwriteconfig6"] + _LOCK + ([lock] if lock and _wall_here(lock) else ["--delete"]))
    st.pop("wallpaper", None)
    save_state(st)
    return ""


def _wall_here(image: str) -> bool:
    path = image[7:] if image.startswith("file://") else image
    return os.path.exists(path)


def _default_wallpaper() -> str:
    """Plasma's own default picture (Next), else the first one the system has."""
    base = Path("/usr/share/wallpapers")
    if (base / "Next").is_dir():
        return str(base / "Next") + "/"
    try:
        for d in sorted(base.iterdir()):
            if d.name != "PlunderGearStorm" and (d.is_dir() or d.suffix.lower() in (".jpg", ".png", ".webp")):
                return str(d) + ("/" if d.is_dir() else "")
    except OSError:
        pass
    return ""


# ------------------------------------------------------------------ login screen (root: look_root.py)
def login_screen_kind() -> str:
    """'plasmalogin', 'sddm' or '' (none PlunderGear knows)."""
    from plundergear import look_root as lr
    return "plasmalogin" if lr.has_plasmalogin() else ("sddm" if lr.has_sddm_breeze() else "")


def login_on() -> bool:
    from plundergear import look_root as lr
    if lr.has_plasmalogin():
        return lr.WALL_DST in _read(Path(lr.PLASMALOGIN_CONF))
    return lr.has_sddm_breeze() and lr.WALL_DST in _read(Path(lr.SDDM_USER))


def _root_part(part: str, on: bool) -> str:
    """look_root.py as root (pkexec asks for the password): part = login / grub / limine / splash."""
    return root_parts([(part, on)])


def root_parts(todo) -> str:
    """Several system parts with ONE password (PlunderOS: everything on / off): [(part, on), ...]."""
    from plundergear import power
    what = power.busy_with()
    if what:            # an update putting packages in / building start-up images now: never both at once
        return f"PlunderGear is still busy with {what} - try again when it is done."
    with power.side_job("the look of the system"):
        return _root_parts(todo)


def _root_parts(todo) -> str:
    import time
    uid = os.getuid()
    plan = Path(f"/run/user/{uid}/plundergear-look-{int(time.time())}-{os.getpid()}.json")
    plan.write_text(json.dumps({"uid": uid, "parts": [[p, bool(o)] for p, o in todo]}))
    helper = Path(__file__).resolve().parent / "root_helper.py"
    try:
        p = _run(["pkexec", "/usr/bin/python3", "-I", str(helper), "action", "look-apply", str(uid), str(plan)],
                 timeout=1800)
    finally:
        plan.unlink(missing_ok=True)
    if p.returncode in (126, 127):
        return "The password wasn't given - nothing changed."
    if p.returncode != 0:
        lines = [l for l in (p.stdout + p.stderr).strip().splitlines() if l and not l.startswith("$ ")]
        return lines[-1] if lines else "It didn't change."
    return ""


def login_apply() -> str:
    return _root_part("login", True)


def login_restore() -> str:
    return _root_part("login", False)


# ------------------------------------------------------------------ GRUB theme + boot splash (root) + KSplash (user)
_BOOT: dict = {}


def bootloader() -> str:
    """The boot loader, worked out once a run (it looks into /boot: an ESP mounted on first use took 3 s on the
    window's thread in a cold Manjaro VM, 12-09) - app.py asks it in a thread at start (warm_boot)."""
    if "bl" not in _BOOT:
        from plundergear import look_root as lr
        _BOOT["bl"] = lr._firstaid().bootloader()
    return _BOOT["bl"]


def grub_here() -> bool:
    if "grub" not in _BOOT:
        from plundergear import look_root as lr
        _BOOT["grub"] = os.path.isfile(lr.GRUB_DEFAULT) and os.path.exists("/usr/bin/grub-mkconfig") and \
            bootloader() == "grub"
    return _BOOT["grub"]


def warm_boot() -> None:
    """Thread at start: the boot loader and GRUB's files looked up before a page asks (1.1 s more for the two
    file checks in a cold VM)."""
    grub_here()


def grub_on() -> bool:
    from plundergear import look_root as lr
    return lr.GRUB_THEME_DIR in _read(Path(lr.GRUB_DEFAULT))


def grub_set(on: bool) -> str:
    return _root_part("grub", on)


def limine_here() -> bool:
    """CachyOS' boot menu (its limine.conf is in a root-only /boot: the root side finds it)."""
    return bootloader() == "limine"


def limine_on() -> bool:
    from plundergear import look_root as lr
    try:
        return bool(json.loads(_read(Path(lr.STATE)) or "{}").get("limine", {}).get("on"))
    except ValueError:
        return False


def limine_set(on: bool) -> str:
    return _root_part("limine", on)


def splash_on() -> bool:
    conf = _read(Path("/etc/plymouth/plymouthd.conf"))
    return bool(re.search(r"^\s*Theme\s*=\s*plundergear\s*$", conf, re.M)) and \
        Path("/usr/share/plymouth/themes/plundergear").is_dir()


def splash_set(on: bool) -> str:
    return _root_part("splash", on)


KSPLASH_ID = "org.plundergear.splash"
KSPLASH_SRC = Path(__file__).resolve().parent / "assets" / "boot" / KSPLASH_ID
KSPLASH_DST = DATA / "plasma" / "look-and-feel" / KSPLASH_ID


def ksplash_on() -> bool:
    return _kread("ksplashrc", "KSplash", "Theme") == KSPLASH_ID


def ksplash_set(on: bool) -> str:
    st = load_state()
    if on:
        if not KSPLASH_SRC.is_dir():
            return "The splash pictures are missing from PlunderGear's files."
        if "ksplash" not in st:
            st["ksplash"] = {k: _kread("ksplashrc", "KSplash", k) for k in ("Theme", "Engine")}
            save_state(st)
        shutil.rmtree(KSPLASH_DST, ignore_errors=True)
        shutil.copytree(KSPLASH_SRC, KSPLASH_DST)
        _kwrite("ksplashrc", "KSplash", "Engine", "KSplashQML")
        _kwrite("ksplashrc", "KSplash", "Theme", KSPLASH_ID)
        return ""
    saved = st.pop("ksplash", {})
    if saved.get("Theme") and not any((b / "plasma" / "look-and-feel" / saved["Theme"]).is_dir()
                                      for b in (DATA, Path("/usr/share"))):
        saved = {}                                  # another distro's splash: KDE's own instead
    for k in ("Theme", "Engine"):
        _kwrite("ksplashrc", "KSplash", k, saved.get(k) or None)
    shutil.rmtree(KSPLASH_DST, ignore_errors=True)
    save_state(st)
    return ""


# ------------------------------------------------------------------ terminals
def _konsole_scheme() -> str:
    a = TERM["ansi"]
    out = ""
    for i in range(8):
        out += f"[Color{i}]\nColor={_rgb(a[i])}\n\n[Color{i}Intense]\nColor={_rgb(a[i + 8])}\n\n" \
               f"[Color{i}Faint]\nColor={_rgb(a[i])}\n\n"
    out += (f"[Background]\nColor={_rgb(TERM['bg'])}\n\n[BackgroundIntense]\nColor={_rgb(PAL['bg_alt'])}\n\n"
            f"[BackgroundFaint]\nColor={_rgb(TERM['bg'])}\n\n[Foreground]\nColor={_rgb(TERM['fg'])}\n\n"
            f"[ForegroundIntense]\nColor={_rgb(TERM['fg'])}\n\n[ForegroundFaint]\nColor={_rgb(PAL['fg_dim'])}\n\n"
            f"[General]\nDescription={SCHEME}\nOpacity=1\nWallpaper=\n")
    return out


def _ini_set(text: str, section: str, key: str, value: str) -> str:
    """Set key=value in [section] of an INI text (section and key made when missing)."""
    lines = text.splitlines()
    out, in_sec, done, seen = [], False, False, False
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_sec and not done:
                out.append(f"{key}={value}")
                done = True
            in_sec = s[1:-1] == section
            seen = seen or in_sec
        elif in_sec and not done and re.match(rf"^{re.escape(key)}\s*=", s):
            out.append(f"{key}={value}")
            done = True
            continue
        out.append(line)
    if in_sec and not done:
        out.append(f"{key}={value}")
    elif not seen:
        if out and out[-1].strip():
            out.append("")
        out += [f"[{section}]", f"{key}={value}"]
    return "\n".join(out) + "\n"


def _read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


@dataclass
class Terminal:
    key: str
    name: str
    bins: tuple
    apply: Callable[[dict], str]     # st -> '' or a note (what the user still has to do)
    restore: Optional[Callable[[dict], None]] = None

    def installed(self) -> bool:
        return any(shutil.which(b) for b in self.bins)


# --- Konsole (and Yakuake, which uses Konsole's profiles)
def _konsole_apply(st):
    d = DATA / "konsole"
    _write(st, "konsole", d / f"{SCHEME}.colorscheme", _konsole_scheme())
    rc = CONFIG / "konsolerc"
    prof = _kread("konsolerc", "Desktop Entry", "DefaultProfile")
    if prof and (d / prof).is_file():
        p = d / prof
        _write(st, "konsole", p, _ini_set(_read(p), "Appearance", "ColorScheme", SCHEME))
    else:
        p = d / f"{SCHEME}.profile"
        _write(st, "konsole", p, f"[Appearance]\nColorScheme={SCHEME}\n\n[General]\nName={SCHEME}\nParent=FALLBACK/\n")
        _backup_file(st, "konsole", rc)
        _kwrite("konsolerc", "Desktop Entry", "DefaultProfile", f"{SCHEME}.profile")
    yprof = _kread("yakuakerc", "Desktop Entry", "DefaultProfile")
    if yprof and yprof != prof and (d / yprof).is_file():
        p = d / yprof
        _write(st, "konsole", p, _ini_set(_read(p), "Appearance", "ColorScheme", SCHEME))
    return "Open Konsole windows take it in a new window or tab."


# --- kitty
def _kitty_apply(st):
    d = CONFIG / "kitty"
    a = TERM["ansi"]
    theme = (f"# PlunderGear colours (Desktop > Look)\nforeground {TERM['fg']}\nbackground {TERM['bg']}\n"
             f"cursor {TERM['cursor']}\ncursor_text_color {TERM['cursor_text']}\n"
             f"selection_foreground {TERM['sel_fg']}\nselection_background {TERM['sel_bg']}\n"
             f"url_color {PAL['link']}\nactive_border_color {PAL['accent']}\ninactive_border_color {PAL['bg_raised']}\n"
             f"active_tab_foreground {PAL['on_accent']}\nactive_tab_background {PAL['accent']}\n"
             f"inactive_tab_foreground {PAL['fg_dim']}\ninactive_tab_background {PAL['bg_alt']}\n"
             + "".join(f"color{i} {c}\n" for i, c in enumerate(a)))
    _write(st, "kitty", d / "plundergear.conf", theme)
    conf = d / "kitty.conf"
    text = _read(conf)
    if "include plundergear.conf" not in text:
        _write(st, "kitty", conf, text.rstrip("\n") + ("\n\n" if text.strip() else "")
               + "# PlunderGear colours (Desktop > Look)\ninclude plundergear.conf\n")
    _run(["pkill", "-USR1", "-x", "kitty"])          # running kitty windows reload their config
    return ""


# --- Alacritty
def _alacritty_apply(st):
    d = CONFIG / "alacritty"
    a = TERM["ansi"]
    names = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
    theme = ("# PlunderGear colours (Desktop > Look)\n[colors.primary]\n"
             f"background = \"{TERM['bg']}\"\nforeground = \"{TERM['fg']}\"\n\n[colors.cursor]\n"
             f"text = \"{TERM['cursor_text']}\"\ncursor = \"{TERM['cursor']}\"\n\n[colors.selection]\n"
             f"text = \"{TERM['sel_fg']}\"\nbackground = \"{TERM['sel_bg']}\"\n\n[colors.normal]\n"
             + "".join(f"{n} = \"{a[i]}\"\n" for i, n in enumerate(names)) + "\n[colors.bright]\n"
             + "".join(f"{n} = \"{a[i + 8]}\"\n" for i, n in enumerate(names)))
    _write(st, "alacritty", d / "plundergear.toml", theme)
    conf = d / "alacritty.toml"
    text = _read(conf)
    ours = '"~/.config/alacritty/plundergear.toml"'
    if "plundergear.toml" in text:
        return ""
    m = re.search(r"^(\s*import\s*=\s*\[)(.*?)(\])", text, re.M | re.S)
    if m:            # add ours last in the import list (later files win over earlier ones)
        inner = m.group(2).rstrip().rstrip(",")
        new = text[:m.start()] + m.group(1) + (inner + ", " if inner.strip() else "") + ours + m.group(3) + text[m.end():]
    elif re.search(r"^\[general\]\s*$", text, re.M):
        new = re.sub(r"^\[general\]\s*$", "[general]\nimport = [" + ours + "]", text, count=1, flags=re.M)
    else:
        new = "[general]\nimport = [" + ours + "]\n\n" + text
    _write(st, "alacritty", conf, new)
    return ""


# --- foot
def _foot_apply(st):
    d = CONFIG / "foot"
    a = TERM["ansi"]
    ver = _run(["foot", "--version"]).stdout
    m = re.search(r"(\d+)\.(\d+)", ver)
    sec = "colors-dark" if m and (int(m.group(1)), int(m.group(2))) >= (1, 22) else "colors"
    h = lambda c: c.lstrip("#")  # noqa: E731
    theme = (f"# PlunderGear colours (Desktop > Look)\n[cursor]\ncolor={h(TERM['cursor_text'])} {h(TERM['cursor'])}\n\n"
             f"[{sec}]\nforeground={h(TERM['fg'])}\nbackground={h(TERM['bg'])}\n"
             f"selection-foreground={h(TERM['sel_fg'])}\nselection-background={h(TERM['sel_bg'])}\n"
             + "".join(f"regular{i}={h(a[i])}\n" for i in range(8))
             + "".join(f"bright{i}={h(a[i + 8])}\n" for i in range(8)))
    _write(st, "foot", d / "plundergear.ini", theme)
    conf = d / "foot.ini"
    text = _read(conf)
    if "plundergear.ini" not in text:          # include belongs to the main part: first line
        _write(st, "foot", conf, "include=~/.config/foot/plundergear.ini\n" + text)
    return "New foot windows have it."


# --- WezTerm
def _wezterm_apply(st):
    a = TERM["ansi"]
    q = lambda l: "[" + ", ".join(f'"{c}"' for c in l) + "]"  # noqa: E731
    theme = (f"[metadata]\nname = \"{SCHEME}\"\n\n[colors]\nforeground = \"{TERM['fg']}\"\n"
             f"background = \"{TERM['bg']}\"\ncursor_bg = \"{TERM['cursor']}\"\ncursor_border = \"{TERM['cursor']}\"\n"
             f"cursor_fg = \"{TERM['cursor_text']}\"\nselection_bg = \"{TERM['sel_bg']}\"\n"
             f"selection_fg = \"{TERM['sel_fg']}\"\nansi = {q(a[:8])}\nbrights = {q(a[8:])}\n")
    _write(st, "wezterm", CONFIG / "wezterm" / "colors" / f"{SCHEME}.toml", theme)
    for conf in (HOME / ".wezterm.lua", CONFIG / "wezterm" / "wezterm.lua"):
        if conf.is_file():
            break
    else:
        _write(st, "wezterm", CONFIG / "wezterm" / "wezterm.lua",
               "local wezterm = require 'wezterm'\nlocal config = wezterm.config_builder()\n"
               f"config.color_scheme = '{SCHEME}'\nreturn config\n")
        return ""
    text = _read(conf)
    if re.search(r"color_scheme\s*=", text):
        new = re.sub(r"(color_scheme\s*=\s*)(['\"])[^'\"]*\2", rf"\g<1>'{SCHEME}'", text, count=1)
    elif re.search(r"^return\s+config\s*$", text, re.M):
        new = re.sub(r"^return\s+config\s*$", f"config.color_scheme = '{SCHEME}'\nreturn config", text,
                     count=1, flags=re.M)
    else:
        return f"Your wezterm.lua is your own: add  color_scheme = '{SCHEME}'  to it."
    _write(st, "wezterm", conf, new)
    return ""


# --- Ghostty
def _ghostty_apply(st):
    d = CONFIG / "ghostty"
    a = TERM["ansi"]
    theme = (f"background = {TERM['bg']}\nforeground = {TERM['fg']}\ncursor-color = {TERM['cursor']}\n"
             f"cursor-text = {TERM['cursor_text']}\nselection-background = {TERM['sel_bg']}\n"
             f"selection-foreground = {TERM['sel_fg']}\n" + "".join(f"palette = {i}={c}\n" for i, c in enumerate(a)))
    _write(st, "ghostty", d / "themes" / SCHEME, theme)
    conf = d / "config.ghostty" if (d / "config.ghostty").is_file() or not (d / "config").is_file() else d / "config"
    text = _read(conf)
    if re.search(r"^\s*theme\s*=", text, re.M):
        new = re.sub(r"^\s*theme\s*=.*$", f"theme = {SCHEME}", text, count=1, flags=re.M)
    else:
        new = text.rstrip("\n") + ("\n" if text.strip() else "") + f"theme = {SCHEME}\n"
    _write(st, "ghostty", conf, new)
    return "Ghostty reloads it with Ctrl+Shift+, (or in a new window)."


# --- GNOME-style terminals that keep colours in dconf (GNOME Terminal, Tilix, Ptyxis)
def _gs_get(schema: str, key: str) -> Optional[str]:
    p = _run(["gsettings", "get", schema, key])
    return p.stdout.strip() if p.returncode == 0 else None


def _gs_set(st, key: str, schema: str, name: str, value: str) -> bool:
    saved = st.setdefault("gsettings", {}).setdefault(key, {})
    sk = schema + "|" + name
    if sk not in saved:
        old = _gs_get(schema, name)
        if old is None:
            return False
        saved[sk] = old
    return _run(["gsettings", "set", schema, name, value]).returncode == 0


def _gs_restore(st, key: str):
    for sk, old in st.get("gsettings", {}).pop(key, {}).items():
        schema, name = sk.split("|", 1)
        _run(["gsettings", "set", schema, name, old])


def _uuid(raw: Optional[str], fallback: str) -> str:
    u = (raw or "").strip().strip("'\"")
    return u or fallback


def _vte_profile(st, key, schema):
    pal = "[" + ", ".join(f"'{c}'" for c in TERM["ansi"]) + "]"
    ok = True
    for name, val in (("use-theme-colors", "false"), ("foreground-color", f"'{TERM['fg']}'"),
                      ("background-color", f"'{TERM['bg']}'"), ("palette", pal),
                      ("cursor-colors-set", "true"), ("cursor-background-color", f"'{TERM['cursor']}'"),
                      ("cursor-foreground-color", f"'{TERM['cursor_text']}'"), ("highlight-colors-set", "true"),
                      ("highlight-background-color", f"'{TERM['sel_bg']}'"),
                      ("highlight-foreground-color", f"'{TERM['sel_fg']}'")):
        ok = _gs_set(st, key, schema, name, val) and ok
    return "" if ok else "Some of its colour settings couldn't be changed."


def _gnome_terminal_apply(st):
    uid = _uuid(_gs_get("org.gnome.Terminal.ProfilesList", "default"), "b1dcc9dd-5262-4d8d-a863-c897e6d979b9")
    return _vte_profile(st, "gnome-terminal",
                        f"org.gnome.Terminal.Legacy.Profile:/org/gnome/terminal/legacy/profiles:/:{uid}/")


def _tilix_apply(st):
    uid = _uuid(_gs_get("com.gexperts.Tilix.ProfilesList", "default"), "2b7c4080-0ddd-46c5-8f23-563fd3ba789d")
    return _vte_profile(st, "tilix", f"com.gexperts.Tilix.Profile:/com/gexperts/Tilix/profiles/{uid}/")


def _ptyxis_apply(st):
    a = TERM["ansi"]
    body = (f"Foreground={TERM['fg']}\nBackground={TERM['bg']}\nCursor={TERM['cursor']}\n"
            + "".join(f"Color{i}={c}\n" for i, c in enumerate(a)))
    _write(st, "ptyxis", DATA / "org.gnome.Ptyxis" / "palettes" / "plundergear.palette",
           f"[Palette]\nName={SCHEME}\n\n[Light]\n{body}\n[Dark]\n{body}")
    uid = _uuid(_gs_get("org.gnome.Ptyxis", "default-profile-uuid"), "")
    if not uid:                      # never opened: make its first profile (Ptyxis would make one the same way)
        import uuid as _u
        uid = _u.uuid4().hex
        if not (_gs_set(st, "ptyxis", "org.gnome.Ptyxis", "profile-uuids", f"['{uid}']") and
                _gs_set(st, "ptyxis", "org.gnome.Ptyxis", "default-profile-uuid", f"'{uid}'")):
            return "Open Ptyxis once, then press this again."
    schema = f"org.gnome.Ptyxis.Profile:/org/gnome/Ptyxis/Profiles/{uid}/"
    key = "palette" if _gs_get(schema, "palette") is not None else "palette-id"   # 'palette' since Ptyxis 49
    ok = _gs_set(st, "ptyxis", schema, key, "'plundergear'")
    return "" if ok else f"Pick {SCHEME} in Ptyxis' preferences."


# --- Xfce Terminal (xfconf), QTerminal, LXTerminal, Terminator, xterm/urxvt
def _xfce_apply(st):
    a = TERM["ansi"]
    _write(st, "xfce4-terminal", DATA / "xfce4" / "terminal" / "colorschemes" / "plundergear.theme",
           f"[Scheme]\nName={SCHEME}\nColorForeground={TERM['fg']}\nColorBackground={TERM['bg']}\n"
           f"ColorCursor={TERM['cursor']}\nColorCursorUseDefault=FALSE\nColorSelection={TERM['sel_fg']}\n"
           f"ColorSelectionBackground={TERM['sel_bg']}\nColorSelectionUseDefault=FALSE\n"
           f"ColorPalette={';'.join(a)}\n")
    if not shutil.which("xfconf-query"):
        return f"Pick {SCHEME} in its Preferences > Colors > Presets."
    saved = st.setdefault("xfconf", {})
    for prop, typ, val in (("/color-use-theme", "bool", "false"), ("/color-foreground", "string", TERM["fg"]),
                           ("/color-background", "string", TERM["bg"]), ("/color-cursor", "string", TERM["cursor"]),
                           ("/color-cursor-use-default", "bool", "false"), ("/color-palette", "string", ";".join(a)),
                           ("/color-selection", "string", TERM["sel_fg"]),
                           ("/color-selection-background", "string", TERM["sel_bg"]),
                           ("/color-selection-use-default", "bool", "false")):
        if prop not in saved:
            p = _run(["xfconf-query", "-c", "xfce4-terminal", "-p", prop])
            saved[prop] = p.stdout.strip() if p.returncode == 0 else None
        _run(["xfconf-query", "-c", "xfce4-terminal", "-p", prop, "-n", "-t", typ, "-s", val])
    return ""


def _xfce_restore(st):
    for prop, old in st.pop("xfconf", {}).items():
        if old is None:
            _run(["xfconf-query", "-c", "xfce4-terminal", "-p", prop, "-r"])
        else:
            _run(["xfconf-query", "-c", "xfce4-terminal", "-p", prop, "-s", old])


def _qterminal_apply(st):
    # QTerminal reads <data>/qterminal/color-schemes (qterminal mainwindow.cpp); qtermwidget alone doesn't
    # look in the user's data folder
    for qt in ("qterminal", "qtermwidget6", "qtermwidget5"):
        _write(st, "qterminal", DATA / qt / "color-schemes" / f"{SCHEME}.colorscheme", _konsole_scheme())
    conf = CONFIG / "qterminal.org" / "qterminal.ini"
    _write(st, "qterminal", conf, _ini_set(_read(conf), "General", "colorScheme", SCHEME))
    return "New QTerminal windows have it."


def _lxterminal_apply(st):
    conf = CONFIG / "lxterminal" / "lxterminal.conf"
    text = _read(conf)
    for k, v in [("color_preset", "Custom"), ("bgcolor", TERM["bg"]), ("fgcolor", TERM["fg"])] + \
            [(f"palette_color_{i}", c) for i, c in enumerate(TERM["ansi"])]:
        text = _ini_set(text, "general", k, v)
    _write(st, "lxterminal", conf, text)
    return "New LXTerminal windows have it."


def _terminator_apply(st):
    conf = CONFIG / "terminator" / "config"
    text = _read(conf)
    vals = {"use_theme_colors": "False", "background_color": f'"{TERM["bg"]}"',
            "foreground_color": f'"{TERM["fg"]}"', "cursor_color": f'"{TERM["cursor"]}"',
            "palette": '"' + ":".join(TERM["ansi"]) + '"'}
    if "[[default]]" not in text:
        if "[profiles]" not in text:
            text = text.rstrip("\n") + ("\n" if text.strip() else "") + "[profiles]\n"
        text = text.replace("[profiles]", "[profiles]\n  [[default]]", 1)
    lines = text.splitlines()
    i = next(n for n, l in enumerate(lines) if l.strip() == "[[default]]")
    j = i + 1
    while j < len(lines) and not lines[j].strip().startswith("["):
        j += 1
    block = [l for l in lines[i + 1:j] if l.split("=")[0].strip() not in vals]
    block += [f"    {k} = {v}" for k, v in vals.items()]
    lines[i + 1:j] = block
    _write(st, "terminator", conf, "\n".join(lines) + "\n")
    return "New Terminator windows have it."


def _xterm_apply(st):
    res = HOME / ".Xresources"
    text = _read(res)
    block = ["! PlunderGear colours (Desktop > Look) - begin",
             f"*.foreground: {TERM['fg']}", f"*.background: {TERM['bg']}", f"*.cursorColor: {TERM['cursor']}"]
    block += [f"*.color{i}: {c}" for i, c in enumerate(TERM["ansi"])]
    block.append("! PlunderGear colours - end")
    text = re.sub(r"! PlunderGear colours \(Desktop > Look\) - begin.*?! PlunderGear colours - end\n?", "",
                  text, flags=re.S)
    _write(st, "xterm", res, text.rstrip("\n") + ("\n" if text.strip() else "") + "\n".join(block) + "\n")
    if os.environ.get("DISPLAY") and shutil.which("xrdb"):
        _run(["xrdb", "-merge", str(res)])
    return "New windows have it."


# --- GNOME Console (kgx 49+): a custom livery in dconf (format from kgx-livery.c / kgx-palette.c)
KGX_UUID = "5c1b6a2e-9d0f-4f7e-8b3a-91e0a7d2c4f1"


def _kgx_apply(st):
    if _gs_get("org.gnome.Console", "custom-liveries") is None:
        return "This GNOME Console is older than 49: it has no colour settings."
    f = lambda h: "(%.4f, %.4f, %.4f)" % tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))  # noqa: E731
    pal = ("{'foreground': <" + f(TERM["fg"]) + ">, 'background': <" + f(TERM["bg"]) + ">, "
           "'transparency': <0.0>, 'colours': <[" + ", ".join(f(c) for c in TERM["ansi"]) + "]>}")
    livery = (f"{{'{KGX_UUID}': <{{'uuid': <'{KGX_UUID}'>, 'name': <'{SCHEME}'>, "
              f"'night': <{pal}>, 'day': <{pal}>}}>}}")
    ok = _gs_set(st, "gnome-console", "org.gnome.Console", "custom-liveries", livery)
    ok = _gs_set(st, "gnome-console", "org.gnome.Console", "livery", f"'{KGX_UUID}'") and ok
    return "" if ok else "Its colour settings couldn't be changed."


# --- Guake (dconf: 16 colours + foreground + background in one string)
def _guake_apply(st):
    pal = "'" + ":".join(TERM["ansi"] + [TERM["fg"], TERM["bg"]]) + "'"
    ok = _gs_set(st, "guake", "guake.style.font", "palette", pal)
    ok = _gs_set(st, "guake", "guake.style.font", "palette-name", "'Custom'") and ok
    return "" if ok else "Its colour settings couldn't be changed."


# --- MATE Terminal (dconf profile)
def _mate_apply(st):
    prof = _uuid(_gs_get("org.mate.terminal.global", "default-profile"), "default")
    schema = f"org.mate.terminal.profile:/org/mate/terminal/profiles/{prof}/"
    ok = True
    for name, val in (("use-theme-colors", "false"), ("foreground-color", f"'{TERM['fg']}'"),
                      ("background-color", f"'{TERM['bg']}'"), ("bold-color-same-as-fg", "true"),
                      ("palette", "'" + ":".join(TERM["ansi"]) + "'")):
        ok = _gs_set(st, "mate-terminal", schema, name, val) and ok
    return "" if ok else "Some of its colour settings couldn't be changed."


# --- Tilda (writes its config when it quits: changed while it is closed, the open one keeps its own)
def _tilda_apply(st):
    d = CONFIG / "tilda"
    confs = sorted(d.glob("config_*")) or [d / "config_0"]
    c16 = lambda h: [int(h[i:i + 2], 16) * 257 for i in (1, 3, 5)]  # noqa: E731
    pal = "{" + ", ".join(str(v) for c in TERM["ansi"] for v in c16(c)) + "}"
    vals = {"palette_scheme": "0", "scheme": "0", "palette": pal}
    for pre, col in (("back", TERM["bg"]), ("text", TERM["fg"]), ("cursor", TERM["cursor"])):
        for part, v in zip(("red", "green", "blue"), c16(col)):
            vals[f"{pre}_{part}"] = str(v)
    for conf in confs:
        text = _read(conf)
        for k, v in vals.items():
            line = f"{k} = {v}" if k == "palette" else f"{k}={v}"
            if re.search(rf"^{k}\s*=", text, re.M):
                text = re.sub(rf"^{k}\s*=.*$", lambda _m: line, text, count=1, flags=re.M)
            else:
                text = text.rstrip("\n") + ("\n" if text.strip() else "") + line + "\n"
        _write(st, "tilda", conf, text)
    return "Tilda takes it after it is closed and opened again."


# --- Rio
def _rio_apply(st):
    d = CONFIG / "rio"
    a = TERM["ansi"]
    names = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
    _write(st, "rio", d / "themes" / "plundergear.toml",
           "# PlunderGear colours (PlunderOS)\n[colors]\n"
           f"background = \"{TERM['bg']}\"\nforeground = \"{TERM['fg']}\"\ncursor = \"{TERM['cursor']}\"\n"
           f"selection-background = \"{TERM['sel_bg']}\"\nselection-foreground = \"{TERM['sel_fg']}\"\n"
           + "".join(f"{n} = \"{a[i]}\"\n" for i, n in enumerate(names))
           + "".join(f"light-{n} = \"{a[i + 8]}\"\n" for i, n in enumerate(names)))
    conf = d / "config.toml"
    text = _read(conf)
    if re.search(r"^theme\s*=", text, re.M):                 # a top-level key: before the first [table]
        new = re.sub(r"^theme\s*=.*$", 'theme = "plundergear"', text, count=1, flags=re.M)
    else:
        new = 'theme = "plundergear"\n' + text
    _write(st, "rio", conf, new)
    return ""


# --- COSMIC Terminal (cosmic-config: one RON file per setting)
def _cosmic_term_apply(st):
    d = CONFIG / "cosmic" / "com.system76.CosmicTerm" / "v1"
    a = TERM["ansi"]
    names = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
    ansi = lambda off: "(" + ", ".join(f'{n}: "{a[i + off]}"' for i, n in enumerate(names)) + ")"  # noqa: E731
    scheme = (f'{{ 1: (name: "{SCHEME}", foreground: "{TERM["fg"]}", background: "{TERM["bg"]}", '
              f'cursor: "{TERM["cursor"]}", bright_foreground: "{TERM["fg"]}", dim_foreground: "{PAL["fg_dim"]}", '
              f"normal: {ansi(0)}, bright: {ansi(8)}, dim: {ansi(0)}) }}")
    _write(st, "cosmic-term", d / "color_schemes_dark", scheme)
    _write(st, "cosmic-term", d / "syntax_theme_dark", f'"{SCHEME}"')
    return "New COSMIC Terminal windows have it."


TERMINALS: List[Terminal] = [
    Terminal("konsole", "Konsole", ("konsole", "yakuake"), _konsole_apply),
    Terminal("kitty", "kitty", ("kitty",), _kitty_apply),
    Terminal("alacritty", "Alacritty", ("alacritty",), _alacritty_apply),
    Terminal("foot", "foot", ("foot",), _foot_apply),
    Terminal("wezterm", "WezTerm", ("wezterm",), _wezterm_apply),
    Terminal("ghostty", "Ghostty", ("ghostty",), _ghostty_apply),
    Terminal("gnome-terminal", "GNOME Terminal", ("gnome-terminal",), _gnome_terminal_apply,
             lambda st: _gs_restore(st, "gnome-terminal")),
    Terminal("ptyxis", "Ptyxis", ("ptyxis",), _ptyxis_apply, lambda st: _gs_restore(st, "ptyxis")),
    Terminal("tilix", "Tilix", ("tilix",), _tilix_apply, lambda st: _gs_restore(st, "tilix")),
    Terminal("xfce4-terminal", "Xfce Terminal", ("xfce4-terminal",), _xfce_apply, _xfce_restore),
    Terminal("qterminal", "QTerminal", ("qterminal",), _qterminal_apply),
    Terminal("lxterminal", "LXTerminal", ("lxterminal",), _lxterminal_apply),
    Terminal("terminator", "Terminator", ("terminator",), _terminator_apply),
    Terminal("xterm", "xterm / urxvt", ("xterm", "urxvt", "rxvt"), _xterm_apply),
    Terminal("gnome-console", "GNOME Console", ("kgx", "gnome-console"), _kgx_apply,
             lambda st: _gs_restore(st, "gnome-console")),
    Terminal("guake", "Guake", ("guake",), _guake_apply, lambda st: _gs_restore(st, "guake")),
    Terminal("mate-terminal", "MATE Terminal", ("mate-terminal",), _mate_apply,
             lambda st: _gs_restore(st, "mate-terminal")),
    Terminal("tilda", "Tilda", ("tilda",), _tilda_apply),
    Terminal("rio", "Rio", ("rio",), _rio_apply),
    Terminal("cosmic-term", "COSMIC Terminal", ("cosmic-term",), _cosmic_term_apply),
]
# terminals that have no colour settings of their own (shown so nobody wonders)
NO_COLOURS = [("kgx", "Console (GNOME)"), ("cool-retro-term", "Cool Retro Term"), ("st", "st")]


def installed_terminals() -> List[Terminal]:
    return [t for t in TERMINALS if t.installed()]


def terminals_on() -> bool:
    return bool(load_state().get("terminals", {}).get("on"))


def terminal_status() -> Dict[str, str]:
    """key -> note for the terminals coloured so far ('' = fine)."""
    return dict(load_state().get("terminals", {}).get("done", {}))


def terminals_apply(only_new: bool = False) -> Dict[str, str]:
    """Colour every installed terminal (only_new: those not done yet - PlunderGear's start). key -> note."""
    st = load_state()
    tstate = st.setdefault("terminals", {"on": True, "done": {}})
    tstate["on"] = True
    done = tstate.setdefault("done", {})
    out = {}
    for t in installed_terminals():
        if only_new and t.key in done:
            continue
        try:
            out[t.key] = t.apply(st)
        except Exception as e:                    # one terminal's odd config must not stop the others
            out[t.key] = f"Couldn't change it: {e}"
        done[t.key] = out[t.key]
        save_state(st)
    return out


def terminals_restore():
    st = load_state()
    for t in TERMINALS:
        if t.key not in st.get("terminals", {}).get("done", {}):
            continue
        if t.restore:
            try:
                t.restore(st)
            except Exception:
                pass
        _restore_files(st, t.key)
    st.pop("terminals", None)
    save_state(st)
    _run(["pkill", "-USR1", "-x", "kitty"])


# ------------------------------------------------------------------ fastfetch greeting (user 12-04)
# A terminal opens with fastfetch, its logo the ship's wheel in mint. The logo goes in fastfetch's own config
# (so the distro's own greeting - CachyOS' fish - shows the wheel too); a shell that doesn't run fastfetch yet
# gets a small start-up line. Everything restorable: the old config kept as it was, our lines marked.
FF_LOGO_SRC = Path(__file__).resolve().parent / "assets" / "look" / "fastfetch-wheel.txt"
FF_LOGO = DATA / "plundergear" / "fastfetch-wheel.txt"
FF_CONF = CONFIG / "fastfetch" / "config.jsonc"
FF_FISH = CONFIG / "fish" / "conf.d" / "plundergear-fastfetch.fish"
FF_MARK = "# >>> PlunderGear fastfetch >>>"
FF_END = "# <<< PlunderGear fastfetch <<<"
FF_RCS = (HOME / ".bashrc", HOME / ".zshrc")
FF_COLORS = {"1": "38;2;34;211;172", "2": "38;2;167;243;224"}
# fastfetch's default modules (fastfetch --gen-config, 2.72)
FF_MODULES = ("title", "separator", "os", "host", "kernel", "uptime", "packages", "shell", "display", "de", "wm",
              "wmtheme", "theme", "icons", "font", "cursor", "terminal", "terminalfont", "cpu", "gpu", "memory",
              "swap", "disk", "localip", "battery", "poweradapter", "locale", "break", "colors")


def _jsonc_load(text: str) -> dict:
    """fastfetch's config: JSON with // and /* */ comments and trailing commas."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    clean = re.sub(r",(\s*[}\]])", r"\1", "".join(out))
    data = json.loads(clean or "{}")
    return data if isinstance(data, dict) else {}


def fastfetch_on() -> bool:
    try:
        return _jsonc_load(_read(FF_CONF)).get("logo", {}).get("source") == str(FF_LOGO)
    except ValueError:
        return False


def fastfetch_root(want: bool) -> str:
    """The system part this needs: the package in when it is missing. Off leaves it installed (user 12-04:
    fastfetch may stay on the computer) - only the logo and the start-up lines go."""
    return "fastfetch" if want and not shutil.which("fastfetch") else ""


def _ff_runs_already(text: str) -> bool:
    """The shell file starts fastfetch on its own (outside our lines)."""
    text = re.sub(re.escape(FF_MARK) + r".*?" + re.escape(FF_END) + r"\n?", "", text, flags=re.S)
    return any(re.search(r"\bfastfetch\b", l) for l in text.splitlines() if not l.strip().startswith("#"))


def _shells() -> List[str]:
    """The shells on this computer (zsh: its settings file counts too)."""
    return ["bash"] + (["zsh"] if (HOME / ".zshrc").exists() or shutil.which("zsh") else []) + \
        (["fish"] if shutil.which("fish") else [])


def _new_shells(part: str, again: bool = False) -> List[str]:
    """The shells `part` ("fastfetch" / "prompt") wasn't set up for yet, noted as done now (again: all of them).
    A line the user took out of a shell's file later stays out: only a shell that wasn't there before counts."""
    st = load_state()
    had = (st.get("shells") or {}).get(part)
    if had is None:                   # switched on before this was noted (0.1.1): what carries our lines is done
        had = ["bash", "zsh"] + (["fish"] if (FF_FISH if part == "fastfetch" else SS_FISH).exists() else [])
    now = _shells()
    new = now if again else [x for x in now if x not in had]
    done = sorted(set(now if again else had + new))
    if (st.get("shells") or {}).get(part) != done:
        st.setdefault("shells", {})[part] = done
        save_state(st)
    return new


def shells_follow() -> None:
    """A shell installed after PlunderOS was switched on (Tweaks > fish; user 12-14: no Terminal welcome until it
    was switched off and on) gets the welcome and the prompt too, when they are on."""
    if fastfetch_on():
        _ff_shells(_new_shells("fastfetch"))
    if prompt_on():
        _ss_shells(_new_shells("prompt"))


def _ff_shells(shells: List[str]) -> None:
    # the shells: a terminal opens with it (only where it doesn't run already)
    line = "[[ $- == *i* ]] && command -v fastfetch >/dev/null && fastfetch"
    for rc in FF_RCS:
        if rc.name.strip(".").removesuffix("rc") not in shells:
            continue
        text = _read(rc) if rc.exists() else ""
        if FF_MARK in text or _ff_runs_already(text):
            continue
        block = f"{FF_MARK}\n{line}\n{FF_END}\n"
        if "p10k-instant-prompt" in text:      # Powerlevel10k warns about output after its instant prompt
            rc.write_text(block + text)
        else:
            rc.write_text(text + ("" if not text or text.endswith("\n") else "\n") + block)
    if "fish" in shells:
        fish_conf = _read(CONFIG / "fish" / "config.fish")
        if not _ff_runs_already(fish_conf):
            FF_FISH.parent.mkdir(parents=True, exist_ok=True)
            FF_FISH.write_text("# PlunderGear (PlunderOS > Terminal welcome): fastfetch when a terminal opens\n"
                               "if status is-interactive; and command -q fastfetch\n"
                               "    function fish_greeting; fastfetch; end\n"
                               "end\n")


def fastfetch_set(on: bool) -> str:
    st = load_state()
    if on:
        if not FF_LOGO_SRC.is_file():
            return "The wheel logo is missing from PlunderGear's files."
        FF_LOGO.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FF_LOGO_SRC, FF_LOGO)
        keep = st.get("fastfetch")
        if keep is None:
            keep = {"conf": _read(FF_CONF) if FF_CONF.is_file() else None}
            st["fastfetch"] = keep
            save_state(st)
        try:
            conf = _jsonc_load(keep["conf"]) if keep["conf"] else {}
        except ValueError:
            conf = {}                      # a config it can't read: ours instead (the old one is kept)
        conf.setdefault("$schema", "https://github.com/fastfetch-cli/fastfetch/raw/dev/doc/json_schema.json")
        # a config without "modules" shows the logo alone: fastfetch's own default list then (VM 12-04)
        conf.setdefault("modules", list(FF_MODULES))
        conf["logo"] = {"type": "file", "source": str(FF_LOGO), "color": dict(FF_COLORS),
                        "padding": {"top": 1, "left": 2, "right": 4}}
        FF_CONF.parent.mkdir(parents=True, exist_ok=True)
        FF_CONF.write_text(json.dumps(conf, indent=4) + "\n")
        _ff_shells(_new_shells("fastfetch", again=True))
        return ""
    keep = st.pop("fastfetch", None)
    (st.get("shells") or {}).pop("fastfetch", None)
    if keep is not None:
        if keep.get("conf") is None:
            FF_CONF.unlink(missing_ok=True)
        else:
            FF_CONF.write_text(keep["conf"])
    elif fastfetch_on():          # no 'before' saved (a backup brought the config alone): only our logo goes
        try:
            conf = _jsonc_load(_read(FF_CONF))
            conf.pop("logo", None)
            FF_CONF.write_text(json.dumps(conf, indent=4) + "\n")
        except (ValueError, OSError):
            pass
    save_state(st)
    for rc in FF_RCS:
        if rc.exists():
            text = _read(rc)
            if FF_MARK in text:
                rc.write_text(re.sub(re.escape(FF_MARK) + r".*?" + re.escape(FF_END) + r"\n?", "", text,
                                     flags=re.S))
    FF_FISH.unlink(missing_ok=True)
    FF_LOGO.unlink(missing_ok=True)
    for d in (FF_FISH.parent, FF_CONF.parent):           # folders only we made, now empty
        try:
            d.rmdir()
        except OSError:
            pass
    return ""


# ------------------------------------------------------------------ mint prompt: Starship (user 12-04)
SS_CONF = CONFIG / "starship.toml"
SS_MARK = "# PlunderGear (PlunderOS > Mint prompt)"
SS_FISH = CONFIG / "fish" / "conf.d" / "plundergear-starship.fish"
SS_BEGIN = "# >>> PlunderGear starship >>>"
SS_END = "# <<< PlunderGear starship <<<"
SS_TEXT = SS_MARK + """
"$schema" = "https://starship.rs/config-schema.json"
add_newline = true
palette = "plundergear"
format = "$username$hostname$directory$git_branch$git_status$python$cmd_duration$line_break$jobs$character"

[palettes.plundergear]
mint = "#22d3ac"
mint_light = "#a7f3e0"
dim = "#7fa39c"
gold = "#f0b429"
red = "#e5534b"

[username]
style_user = "bold mint_light"
style_root = "bold red"
format = "[$user]($style)[@](dim)"

[hostname]
ssh_only = true
style = "bold mint_light"
format = "[$hostname]($style) "

[directory]
style = "bold mint"
read_only = " (read-only)"
read_only_style = "red"
truncation_length = 3
truncate_to_repo = true
format = "[$path]($style)[$read_only]($read_only_style) "

[git_branch]
symbol = ""
style = "mint_light"
format = "[on](dim) [$branch]($style) "

[git_status]
style = "gold"
format = "([$all_status$ahead_behind]($style) )"

[python]
style = "dim"
format = "[py $version( $virtualenv)]($style) "

[cmd_duration]
min_time = 2000
style = "dim"
format = "[took $duration]($style) "

[jobs]
style = "gold"

[character]
success_symbol = "[❯](bold mint)"
error_symbol = "[❯](bold red)"
vimcmd_symbol = "[❮](bold mint)"
"""


def prompt_on() -> bool:
    return SS_MARK in _read(SS_CONF)


def prompt_root(want: bool) -> str:
    return "starship" if want and not shutil.which("starship") else ""


def _ss_inits_already(text: str) -> bool:
    text = re.sub(re.escape(SS_BEGIN) + r".*?" + re.escape(SS_END) + r"\n?", "", text, flags=re.S)
    return any("starship init" in l for l in text.splitlines() if not l.strip().startswith("#"))


def _ss_shells(shells: List[str]) -> None:
    for sh, rc in (("bash", HOME / ".bashrc"), ("zsh", HOME / ".zshrc")):
        if sh not in shells:
            continue
        text = _read(rc) if rc.exists() else ""
        if SS_BEGIN in text or _ss_inits_already(text):
            continue
        block = (f"{SS_BEGIN}\n[[ $- == *i* ]] && command -v starship >/dev/null && "
                 f"eval \"$(starship init {sh})\"\n{SS_END}\n")
        rc.write_text(text + ("" if not text or text.endswith("\n") else "\n") + block)   # last: wins
    if "fish" in shells and not _ss_inits_already(_read(CONFIG / "fish" / "config.fish")):
        SS_FISH.parent.mkdir(parents=True, exist_ok=True)
        # conf.d runs in name order: 'plundergear-...' after '_pure_...'-style prompt setups, and the prompt
        # function made here wins over one only waiting in functions/
        SS_FISH.write_text("# PlunderGear (PlunderOS > Mint prompt): Starship in mint\n"
                           "if status is-interactive; and command -q starship\n"
                           "    starship init fish | source\n"
                           "end\n")


def prompt_set(on: bool) -> str:
    """Starship in mint for bash, zsh and fish: the folder, the git branch, how long a command took, a mint
    arrow (red after a failed command). The user's own starship.toml is kept and comes back when off."""
    st = load_state()
    if on:
        if "prompt" not in st:
            st["prompt"] = {"conf": _read(SS_CONF) if SS_CONF.is_file() else None}
            save_state(st)
        SS_CONF.parent.mkdir(parents=True, exist_ok=True)
        SS_CONF.write_text(SS_TEXT)
        _ss_shells(_new_shells("prompt", again=True))
        return ""
    keep = st.pop("prompt", None)
    (st.get("shells") or {}).pop("prompt", None)
    if keep is not None:
        if keep.get("conf") is None:
            SS_CONF.unlink(missing_ok=True)
        else:
            SS_CONF.write_text(keep["conf"])
    elif SS_MARK in _read(SS_CONF):
        SS_CONF.unlink(missing_ok=True)
    save_state(st)
    for rc in (HOME / ".bashrc", HOME / ".zshrc"):
        if rc.exists() and SS_BEGIN in _read(rc):
            rc.write_text(re.sub(re.escape(SS_BEGIN) + r".*?" + re.escape(SS_END) + r"\n?", "", _read(rc),
                                 flags=re.S))
    SS_FISH.unlink(missing_ok=True)
    return ""


# ------------------------------------------------------------------ MangoHud in mint (user 12-04)
MH_DIR = CONFIG / "MangoHud"
MH_NOTE = "# PlunderGear colours (PlunderOS)\n"
MH_COLORS = {
    "text_color": "EAF6F3", "gpu_color": "22D3AC", "cpu_color": "22D3AC", "vram_color": "22D3AC",
    "ram_color": "22D3AC", "engine_color": "22D3AC", "io_color": "22D3AC", "frametime_color": "22D3AC",
    "media_player_color": "A7F3E0", "wine_color": "22D3AC", "battery_color": "22D3AC",
    "network_color": "22D3AC", "horizontal_separator_color": "22D3AC", "background_color": "071A1B",
    "fps_color": "E5534B,F0B429,22D3AC", "cpu_load_color": "EAF6F3,F0B429,E5534B",
    "gpu_load_color": "EAF6F3,F0B429,E5534B",
}


MH_FLATPAK = "org.freedesktop.Platform.VulkanLayer.MangoHud"
# game launchers from Flathub that run games with the Flatpak MangoHud layer
MH_FLATPAK_APPS = ("com.valvesoftware.Steam", "com.heroicgameslauncher.hgl", "net.lutris.Lutris",
                   "com.usebottles.bottles", "io.github.Faugus.faugus-launcher", "org.prismlauncher.PrismLauncher",
                   "com.github.Matoking.protontricks", "io.itch.itch", "com.github.mtkennerly.ludusavi")


def _mh_native() -> bool:
    return bool(shutil.which("mangohud")) or Path("/usr/share/vulkan/implicit_layer.d/MangoHud.x86_64.json").exists()


def _mh_flatpak() -> bool:
    """The Flatpak MangoHud layer (user 12-04: MangoHud may be a Flatpak too)."""
    if not shutil.which("flatpak"):
        return False
    for base in (DATA / "flatpak" / "runtime", Path("/var/lib/flatpak/runtime")):
        if (base / MH_FLATPAK).is_dir():
            return True
    return False


def mangohud_here() -> str:
    """'' when MangoHud is installed (normal or Flatpak), else why the tile can't be used (user: inactive)."""
    return "" if _mh_native() or _mh_flatpak() else "MangoHud isn't installed."


def _mh_files() -> List[Path]:
    """Every MangoHud settings file there is. A Flatpak game launcher reads its own
    ~/.var/app/<id>/config/MangoHud (not ~/.config/MangoHud): those are coloured too, and a launcher that has
    none gets one with only the colours (MangoHud keeps its usual layout)."""
    out = []
    if _mh_native():
        out += sorted(MH_DIR.glob("*.conf")) or [MH_DIR / "MangoHud.conf"]
    fp = _mh_flatpak()
    for app in sorted((HOME / ".var" / "app").glob("*")) if (HOME / ".var" / "app").is_dir() else []:
        d = app / "config" / "MangoHud"
        have = sorted(d.glob("*.conf"))
        if have:
            out += have
        elif fp and app.name in MH_FLATPAK_APPS:
            out.append(d / "MangoHud.conf")
    return out


def mangohud_on() -> bool:
    return bool(load_state().get("mangohud"))


def _mh_set_key(text: str, key: str, value: Optional[str]) -> str:
    pat = re.compile(rf"^[ \t]*{re.escape(key)}[ \t]*=.*\n?", re.M)
    if value is None:
        return pat.sub("", text)
    if pat.search(text):
        return pat.sub(lambda _m: f"{key}={value}\n", text, count=1)
    return text + ("" if not text or text.endswith("\n") else "\n") + f"{key}={value}\n"


def mangohud_set(on: bool) -> str:
    """Only the colour lines of the user's MangoHud settings change (every .conf in ~/.config/MangoHud); the
    rest stays theirs. Off: each colour line exactly as it was (gone again where there was none)."""
    st = load_state()
    if on:
        saved = st.get("mangohud") or {}
        for f in _mh_files():
            text = _read(f) if f.is_file() else ""
            if str(f) not in saved:
                old = {}
                for k in MH_COLORS:
                    m = re.search(rf"^[ \t]*{re.escape(k)}[ \t]*=(.*)$", text, re.M)
                    old[k] = m.group(1).strip() if m else None
                saved[str(f)] = {"made": not f.is_file(), "old": old}
            if MH_NOTE not in text:
                text = text + ("" if not text or text.endswith("\n") else "\n") + MH_NOTE
            for k, v in MH_COLORS.items():
                text = _mh_set_key(text, k, v)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        st["mangohud"] = saved
        save_state(st)
        return ""
    saved = st.pop("mangohud", {}) or {}
    for path, info in saved.items():
        f = Path(path)
        if not f.is_file():
            continue
        if info.get("made"):
            f.unlink(missing_ok=True)
            continue
        text = _read(f).replace(MH_NOTE, "")
        for k, v in info.get("old", {}).items():
            text = _mh_set_key(text, k, v)
        f.write_text(text)
    save_state(st)
    return ""


# ------------------------------------------------------------------ Flatpak apps in the colours (user 12-04)
FP_GLOBAL = DATA / "flatpak" / "overrides" / "global"
FP_PATHS = ("xdg-config/gtk-3.0:ro", "xdg-config/gtk-4.0:ro", "xdg-config/kdeglobals:ro")


def flatpak_here() -> str:
    return "" if shutil.which("flatpak") else "Flatpak isn't installed."


def _fp_list(text: str) -> List[str]:
    m = re.search(r"^filesystems=(.*)$", text, re.M)
    return [x for x in (m.group(1).split(";") if m else []) if x]


def flatpak_on() -> bool:
    have = _fp_list(_read(FP_GLOBAL))
    return all(p in have for p in FP_PATHS)


def flatpak_set(on: bool) -> str:
    """Flatpak apps may read the colours (GTK 3/4 settings and KDE's colour file, read-only), so GTK and KDE
    Flatpaks (Lutris, Bottles, ProtonUp-Qt...) follow the theme. Electron apps (Discord, Spotify) draw their
    own colours - nothing changes there. Only our three entries are added / taken away again."""
    text = _read(FP_GLOBAL)
    have = _fp_list(text)
    new = [x for x in have if x not in FP_PATHS] + (list(FP_PATHS) if on else [])
    if new == have:
        return ""
    line = f"filesystems={';'.join(new)};\n" if new else ""
    if re.search(r"^filesystems=", text, re.M):
        text = re.sub(r"^filesystems=.*\n?", lambda _m: line, text, count=1, flags=re.M)
    elif new:
        if re.search(r"^\[Context\]\s*$", text, re.M):
            text = re.sub(r"^\[Context\]\s*\n?", lambda _m: "[Context]\n" + line, text, count=1, flags=re.M)
        else:
            text = text + ("" if not text or text.endswith("\n") else "\n") + "[Context]\n" + line
    if not re.sub(r"^\[Context\]\s*$", "", text, flags=re.M).strip():
        FP_GLOBAL.unlink(missing_ok=True)          # nothing left but our empty group
        return ""
    FP_GLOBAL.parent.mkdir(parents=True, exist_ok=True)
    FP_GLOBAL.write_text(text)
    return ""


def _menu_icons_now() -> Optional[List[str]]:
    """The icons of the application menu buttons on the panels now (None = plasmashell didn't answer)."""
    js = ("var out=[]; panels().forEach(function(p){ p.widgets().forEach(function(w){ if (%s.indexOf(w.type)"
          " >= 0) { w.currentConfigGroup=['General']; out.push(w.readConfig('icon', '')); } }); });"
          " print(JSON.stringify(out));" % json.dumps(list(_MENUS)))
    m = re.search(r"\[.*\]", _plasma_script(js).stdout, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def _ours_in(path: Path) -> bool:
    t = _read(path).lower()
    return PAL["bg"] in t or _rgb(PAL["bg"]) in t


def reconcile(wait_plasma: float = 0) -> List[str]:
    """The saved state made to match what the desktop really shows (user 12-06). A reinstall's backup can bring
    PlunderGear's settings without the desktop's look, or the look without the settings:
    - a part saved as on that isn't (any more): its saved 'before' is dropped - it belongs to the old system, and
      turning the part on again keeps the look in use now;
    - a part that is on with nothing saved: turning it off goes to KDE's own default.
    Returns the parts changed (for the tests)."""
    import time
    # wallpaper + menu wheel: asked from Plasma first (its config file is written a while later; right after
    # login plasmashell may not answer yet) - the state is read only after, so a switch meanwhile isn't undone
    deadline = time.monotonic() + wait_plasma
    walls = menus = None
    while True:
        walls = _desktop_wallpapers() if walls is None else walls
        menus = _menu_icons_now() if menus is None else menus
        if (walls is not None and menus is not None) or time.monotonic() >= deadline:
            break
        time.sleep(3)
    st = load_state()
    changed = []

    def drop(key):
        if key in st:
            st.pop(key, None)
            changed.append(key)

    if "colors" in st and not colors_on():
        drop("colors")
    if colors_on():
        mint = f"activeBackground={_rgb(TITLE_BG)}" in _read(COLORS_PATH)
        if bool(st.get("titlebar")) != mint:
            st["titlebar"] = mint
            changed.append("titlebar")
        glow = _kread("breezerc", "Common", "ShadowColor") == GLOW["ShadowColor"]
        if bool(st.get("glow_off")) == glow:
            st["glow_off"] = not glow
            changed.append("glow")
    if "icons" in st and not icons_on():
        drop("icons")
    if "ksplash" in st and not ksplash_on():
        drop("ksplash")
    if "fastfetch" in st and not fastfetch_on():
        drop("fastfetch")
    if "prompt" in st and not prompt_on():
        drop("prompt")
    # MangoHud: our note in a config = on
    mh = [f for f in set(_mh_files()) | {Path(p) for p in (st.get("mangohud") or {})} if f.is_file()]
    mh_on = [f for f in mh if MH_NOTE in _read(f)]
    if st.get("mangohud") and not mh_on:
        drop("mangohud")
    elif mh_on and not st.get("mangohud"):
        st["mangohud"] = {str(f): {"made": False, "old": {k: None for k in MH_COLORS}} for f in mh_on}
        changed.append("mangohud")
    # terminals: saved as on, but none of the files written then has our colours any more
    term = st.get("terminals") or {}
    if term.get("on"):
        recs = {k: st.get("files", {}).get(k, {}) for k in term.get("done", {})}
        paths = [Path(p) for r in recs.values() for p in r]
        if paths and not any(p.is_file() and _ours_in(p) for p in paths):
            for k in recs:
                st.get("files", {}).pop(k, None)
                shutil.rmtree(BACKUPS / k, ignore_errors=True)
            drop("terminals")
    if walls is not None:
        storm = any(str(WALL_DST) in (img or "") for _d, _p, img in walls)
        if "wallpaper" in st and not storm:
            drop("wallpaper")
        elif storm and "wallpaper" not in st:
            st["wallpaper"] = {"desktops": [], "lock": ""}
            changed.append("wallpaper")
    if menus is not None:
        wheel = str(MENU_WHEEL_DST) in menus
        if "menu_icon" in st and not wheel:
            drop("menu_icon")
        elif wheel and "menu_icon" not in st:
            st["menu_icon"] = {}
            changed.append("menu_icon")
    if changed:
        save_state(st)
    return changed


def _read_bytes(p: Path) -> bytes:
    try:
        return p.read_bytes()
    except OSError:
        return b""


def on_start():
    """PlunderGear's start: the saved state checked against the desktop (a restored backup); a terminal
    installed since gets the colours too (when they are on); the glowing icons follow a Breeze update."""
    try:
        reconcile(wait_plasma=60)
    except Exception:                               # noqa: BLE001 - the rest of the start goes on
        pass
    try:
        icons_refresh()
    except OSError:
        pass
    try:                                            # icons switched on before the panel buttons followed them
        from plundergear import tray
        if icons_on() != (tray._look_file().get("icons") == "mint"):
            _tray_icons(icons_on())
    except Exception:                               # noqa: BLE001
        pass
    # a newer Storm picture in PlunderGear (user 12-10) replaces the copies in the home folder: the wallpaper
    # (lock screen too) and the Plasma splash; the login, GRUB and boot copies need the password - Look re-applies
    for src, dst, mark in ((WALL_SRC, WALL_DST, Path("contents") / "screenshot.jpg"),
                           (KSPLASH_SRC, KSPLASH_DST, Path("contents") / "splash" / "images" / "storm.jpg")):
        try:
            if dst.is_dir() and (src / mark).is_file() and _read_bytes(dst / mark) != _read_bytes(src / mark):
                fresh = dst.with_name(dst.name + ".new")
                shutil.rmtree(fresh, ignore_errors=True)
                shutil.copytree(src, fresh)
                shutil.rmtree(dst, ignore_errors=True)
                fresh.rename(dst)
        except OSError:
            pass
    try:                                            # a newer wheel in PlunderGear (user 12-04: rounder) replaces the copy
        if fastfetch_on() and FF_LOGO_SRC.is_file() and _read(FF_LOGO) != _read(FF_LOGO_SRC):
            shutil.copyfile(FF_LOGO_SRC, FF_LOGO)
    except OSError:
        pass
    try:
        shells_follow()                             # a shell installed outside PlunderGear
    except OSError:
        pass
    if terminals_on():
        new = [t for t in installed_terminals() if t.key not in terminal_status()]
        if new:
            terminals_apply(only_new=True)
