# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Restarting the computer from PlunderGear - never under a running job (a partition move, an update putting
packages in, a boot file being written would stop halfway: pre-release review 12-05). Busy: the restart waits
until the line is empty (and no other program holds pacman's lock), then goes."""
import subprocess

from gi.repository import GLib

# KDE's own way first (the session closes properly, programs can save), a plain reboot when it isn't there
_REBOOT = ("gdbus call --session --dest org.kde.Shutdown --object-path /Shutdown "
           "--method org.kde.Shutdown.logoutAndReboot >/dev/null 2>&1 || systemctl reboot")


_INSTALLERS = []          # every job line of this process (Installer registers itself)
_SIDE: list = []          # root work running outside the line (Look's system parts): their names


def register(installer):
    _INSTALLERS.append(installer)


class side_job:
    """with power.side_job("the boot splash"): ... - counted as busy (no restart, the app stays open)."""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        _SIDE.append(self.name)
        return self

    def __exit__(self, *_a):
        _SIDE.remove(self.name)
        return False


def jobs_busy() -> str:
    """PlunderGear's own running / waiting work ('' = none)."""
    for inst in _INSTALLERS:
        if inst.current is not None:
            return inst.current.title
        if inst.waiting():
            return "the waiting jobs"
    return _SIDE[0] if _SIDE else ""


def busy_with(_widget=None) -> str:
    """What still runs ('' = nothing): PlunderGear's work, or another program's pacman."""
    what = jobs_busy()
    if what:
        return what
    from plundergear.installer import pacman_lock
    if pacman_lock() == "busy":               # (a lock a stopped update left would be waited for for ever)
        return "a package update in another program"
    return ""


def _go():
    subprocess.Popen(["sh", "-c", _REBOOT], start_new_session=True)


def restart(widget, ask: bool = True, text: str = "Save your work in other programs first.") -> None:
    """The one way to restart: asks (unless ask=False, already asked), and when something still runs, offers to
    restart once it is done."""
    from plundergear import dialogs
    parent = widget.get_toplevel() if widget is not None else None
    what = busy_with(widget)
    if what:
        ok, _i = dialogs.ask(parent, None, "Restart when the work is done?",
                             f"PlunderGear is busy with {what} - stopping it halfway could break the system. "
                             "The computer restarts as soon as it is done.",
                             ok="Restart when done")
        if not ok:
            return

        def look():
            if busy_with(widget):
                return True
            _go()
            return False
        GLib.timeout_add_seconds(2, look)
        return
    if ask:
        ok, _i = dialogs.ask(parent, None, "Restart now?", text, ok="Restart")
        if not ok:
            return
    _go()
