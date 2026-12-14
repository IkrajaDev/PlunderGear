# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Settings > System > Uninstall PlunderGear (user 12-06): first everything that would be left without the app
goes, then the package.

Always (they start PlunderGear, so they would break without it):
  - its panel buttons (hu.ikraja.plundergear.* widgets) and their packages
  - the keyboard shortcuts that run PlunderGear (Open PlunderGear, Game mode, Close the game) + their launchers
  - the shell aliases (Dry dock -> Commands) and their line in .bashrc / .zshrc
  - starting with the computer, the per-user menu entries
Chosen in the window:
  - the PlunderOS look off (each part the way its own switch turns it off; the system parts with one password)
  - PlunderGear's settings deleted (~/.config, ~/.local/share, ~/.cache /plundergear) - kept, a later install
    finds them again; deleted: the microphone noise filter goes first (its file is in there)
Stays: programs it installed, tweaks, snapshots, drives set up - they work without PlunderGear (System >
Tweaks turns a tweak off first, for whoever wants that).
Last: `pkexec pacman -R plundergear` when the package is in; a copy run from its source folder only quits."""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache")
OWN_WIDGET = "hu.ikraja.plundergear."
SETTINGS_DIRS = (CONFIG / "plundergear", DATA / "plundergear", CACHE / "plundergear")


def package_installed() -> bool:
    from plundergear import self_update
    return self_update.install_method() == self_update.METHOD_PACMAN and \
        subprocess.run(["pacman", "-Qq", "plundergear"], capture_output=True).returncode == 0


def look_parts_on() -> List[str]:
    """The PlunderOS parts on now (their titles)."""
    from plundergear import tray
    if not tray.on_kde():
        return []
    from plundergear import plunderos_view
    out = []
    for p in plunderos_view.parts():
        try:
            if p.on():
                out.append(p.title)
        except Exception:                          # noqa: BLE001 - a part that can't tell counts as off
            pass
    return out


# ------------------------------------------------------------------ the parts
def _panel_buttons(say):
    from plundergear import tray
    if not tray.available():
        return
    say("Taking PlunderGear's panel buttons away…")
    from plundergear import plasma
    plasma._js("""
var p = panels().concat(desktops());     // the panel buttons and the desktop widgets (12-10: these stayed as broken boxes)
for (var i = 0; i < p.length; i++) { var w = p[i].widgets();
    for (var j = 0; j < w.length; j++) if (String(w[j].type).indexOf("%s") == 0) w[j].remove(); }
print("OK");
""" % OWN_WIDGET)
    in_tray = False
    for t in tray._trays():
        for key in ("extraItems", "shownItems", "hiddenItems"):
            items = tray._read(t, key)
            if any(x.startswith(OWN_WIDGET) for x in items):
                in_tray = True
    if in_tray or tray._tray_copies():
        def clean():
            for t in tray._trays():
                for key in ("extraItems", "shownItems", "hiddenItems"):
                    items = tray._read(t, key)
                    tray._write(t, key, [x for x in items if not x.startswith(OWN_WIDGET)])
            tray._drop_tray_copies()
        tray._restart_shell(clean)
    for d in (DATA / "plasma" / "plasmoids").glob(OWN_WIDGET + "*"):
        subprocess.run(["kpackagetool6", "-t", "Plasma/Applet", "-r", d.name], capture_output=True)
        shutil.rmtree(d, ignore_errors=True)


def _shortcuts(say):
    from plundergear import shortcuts
    if not shortcuts.available():
        return
    say("Taking the keyboard shortcuts that start PlunderGear away…")
    for sc in shortcuts.offered():
        if sc.key not in ("openpg", "gamemode", "closegame"):
            continue
        try:
            if shortcuts.ours(sc) is not None:
                shortcuts.switch_off(sc)
        except Exception:                          # noqa: BLE001 - the launcher file goes anyway
            pass
        shortcuts._launcher_file(sc).unlink(missing_ok=True)
    subprocess.run(["kbuildsycoca6"], capture_output=True)


def _aliases(say):
    from plundergear import aliases
    say("Taking the shell commands away…")
    for sh in aliases.shells():
        aliases._file(sh).unlink(missing_ok=True)
        if sh in ("bash", "zsh"):
            rc = aliases._rc(sh)
            try:
                text = rc.read_text()
            except OSError:
                continue
            if aliases.MARK in text:
                rc.write_text("".join(ln for ln in text.splitlines(True) if aliases.MARK not in ln))
    try:
        aliases._fish_late(False)
    except Exception:                              # noqa: BLE001
        pass


def _start_entries(say):
    from plundergear import settings_page
    say("Taking the start entries away…")
    settings_page.set_autostart(False)
    for f in (DATA / "applications" / "hu.ikraja.PlunderGear.desktop",
              DATA / "applications" / "plundergear-open.desktop"):
        f.unlink(missing_ok=True)


def _look_off(say) -> str:
    from plundergear import look, plunderos_view
    say("Turning the PlunderOS look off…")
    roots, errors = [], []
    # the parts that need another one first go last (glow, title bar need the colours)
    for p in sorted(plunderos_view.parts(), key=lambda p: not p.needs):
        try:
            if not p.on():
                continue
        except Exception:                          # noqa: BLE001
            continue
        if p.root:
            roots.append((p.root, False))
            continue
        say(f"Turning off: {p.title}…")
        try:
            err = p.set(False)
        except Exception as e:                     # noqa: BLE001
            err = str(e)
        if err:
            errors.append(f"{p.title}: {err}")
    if roots:
        say("Turning off the start-up parts (password)…")
        err = look.root_parts(roots)
        if err:
            errors.append(err)
    return "\n".join(errors)


def run(look_off: bool, wipe: bool, say: Callable[[str], None]) -> str:
    """Everything before the package goes; '' when it went well, else what didn't (the uninstall stops)."""
    from plundergear import power
    what = power.busy_with()
    if what:
        return f"PlunderGear is still busy with {what} - uninstall it when that is done."
    if look_off:
        err = _look_off(say)
        if err:
            return "The look couldn't be turned off completely:\n" + err
    _panel_buttons(say)
    _shortcuts(say)
    _aliases(say)
    _start_entries(say)
    if wipe:
        _noise_filter_off(say)
        say("Deleting PlunderGear's settings…")
        for d in SETTINGS_DIRS:
            shutil.rmtree(d, ignore_errors=True)
    return ""


def _noise_filter_off(say):
    """The microphone noise filter reads its file from ~/.local/share/plundergear: with the settings deleted it would
    fail at the next login and leave no microphone - so it goes first, the real microphone the default again.
    Kept settings keep it running without PlunderGear (it is PipeWire's own)."""
    try:
        from plundergear import microphone
        st = microphone.state()
        if st.filter == "ours":
            say("Turning the microphone noise filter off…")
            microphone.filter_off(st.filter_mic)
    except Exception:
        pass


def remove_package(say) -> str:
    say("Removing the package (password)…")
    p = subprocess.run(["pkexec", "pacman", "-R", "--noconfirm", "plundergear"], capture_output=True, text=True)
    if p.returncode in (126, 127):
        return "No password given - the package stays (everything else is already off)."
    if p.returncode != 0:
        return "pacman couldn't remove the package:\n" + (p.stderr or p.stdout).strip()[-400:]
    return ""
