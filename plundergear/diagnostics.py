# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""A bug report file (Settings > About > Report a bug, user 12-06): one plain text file to attach to the mail.

What is in it: PlunderGear's version and how it was installed, the system (distribution, kernel, desktop,
CPU / GPU / memory, boot loader, file system, snapshots tool), PlunderGear's own settings and what its look
remembers, the errors PlunderGear met lately (errors.log), the last lines of pacman's log.
What is not: no file names from the home folder, no passwords, no network data. The home folder, the user
name and the computer's name are replaced by ~, <user>, <host>. The file is only written to disk - sending it
is up to the user."""

import json
import os
import platform
import socket
import sys
import time
import traceback
from pathlib import Path

from plundergear.constants import APP_VERSION

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plundergear"
ERRORS = CACHE / "errors.log"
_MAX = 256 * 1024


def catch_errors():
    """Python errors the app doesn't catch itself (PyGObject sends callback errors here too) are kept in
    errors.log as well - the bug report carries the last ones."""
    old = sys.excepthook

    def hook(t, v, tb):
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            if ERRORS.exists() and ERRORS.stat().st_size > _MAX:
                ERRORS.write_text(ERRORS.read_text(errors="replace")[-_MAX // 2:])
            with open(ERRORS, "a") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} PlunderGear {APP_VERSION}\n")
                f.write("".join(traceback.format_exception(t, v, tb)))
        except OSError:
            pass
        old(t, v, tb)
    sys.excepthook = hook


def _tail(path: Path, lines: int) -> str:
    try:
        with open(path, errors="replace") as f:
            return "".join(f.readlines()[-lines:])
    except OSError:
        return "(not readable)\n"


def _json(path: Path) -> str:
    try:
        return json.dumps(json.loads(path.read_text()), indent=1, sort_keys=True)[:20000] + "\n"
    except (OSError, ValueError):
        return "(none)\n"


def _anon(text: str) -> str:
    home = str(Path.home())
    user = os.environ.get("USER") or Path.home().name
    host = socket.gethostname()
    import re
    text = text.replace(home, "~")
    marks = {host: "<host>", user: "<user>"}
    words = sorted((w for w in marks if w), key=len, reverse=True)
    if not words:
        return text
    # whole words only: a user called "ann" leaves "planning" alone. Short names too (the README promises it),
    # even if a word of the log that is the same goes with them
    return re.sub(r"(?<![\w.-])(" + "|".join(map(re.escape, words)) + r")(?![\w-])", lambda m: marks[m.group(1)], text)


def system_lines() -> list:
    """(name, value) lines for the Report a bug window and the GitHub form - no personal details."""
    from plundergear import self_update, sysinfo
    s = sysinfo.detect()
    gpus = ", ".join(g.get("name", "") if g.get("vendor", "").lower() in g.get("name", "").lower()
                     else f"{g.get('vendor', '')} {g.get('name', '')}".strip() for g in s.gpus) or "-"
    session = {"wayland": "Wayland", "x11": "X11"}.get(s.session, s.session)
    desk = (f"{s.desktop or '-'} {s.plasma_version}".strip() + f" ({session})").replace("KDE ", "KDE Plasma ", 1) \
        if s.desktop == "KDE" else f"{s.desktop or '-'} ({session})"
    lines = [("PlunderGear", f"{APP_VERSION} ({self_update.install_method()})"),
             ("System", s.os_name), ("Kernel", s.kernel), ("Desktop", desk),
             ("CPU", f"{s.cpu} ({s.cpu_threads} threads)"), ("GPU", gpus), ("Memory", sysinfo.human_size(s.ram_bytes)),
             ("Boot loader", s.bootloader or "-"), ("Root file system", s.root_fs or "-"),
             ("Snapshots", s.snapshots or "-"), ("AUR helper", s.aur_helper or "-"), ("Flatpak", "installed" if s.flatpak else "-"),
             ("Python", platform.python_version())]
    return [(k, _anon(str(v))) for k, v in lines]


def summary(lines) -> str:
    """One line: the system, the desktop, the GPU."""
    d = dict(lines)
    return " · ".join(x for x in (d.get("System"), d.get("Desktop"), d.get("GPU")) if x and x != "-")


def system_text(lines) -> str:
    return "\n".join(f"{k}: {v}" for k, v in lines)


def issue_url(system: str) -> str:
    """GitHub's bug form with the system filled in (a too long address: without it)."""
    from urllib.parse import urlencode
    from plundergear.constants import GITHUB_URL
    base = f"{GITHUB_URL}/issues/new"
    url = f"{base}?{urlencode({'template': 'bug_report.yml', 'labels': 'bug', 'system': system})}"
    return url if len(url) < 7000 else f"{base}?{urlencode({'template': 'bug_report.yml', 'labels': 'bug'})}"


def report() -> str:
    from plundergear import self_update, sysinfo
    s = sysinfo.detect()
    gpus = ", ".join(f"{g.get('vendor', '')} {g.get('name', '')}".strip() for g in s.gpus) or "-"
    out = [
        f"PlunderGear bug report - {time.strftime('%Y-%m-%d %H:%M')}",
        "",
        "== PlunderGear",
        f"version {APP_VERSION}, installed as: {self_update.install_method()}",
        f"Python {platform.python_version()}",
        "",
        "== System",
        f"{s.os_name} (id {s.os_id}, Arch family: {s.arch_family}, systemd: {s.systemd})",
        f"kernel {s.kernel}",
        f"desktop {s.desktop or '-'} {s.plasma_version} ({s.session})",
        f"CPU {s.cpu} ({s.cpu_threads} threads), RAM {sysinfo.human_size(s.ram_bytes)}",
        f"GPU {gpus}",
        f"boot loader {s.bootloader or '-'}, / on {s.root_fs or '-'}, snapshots {s.snapshots or '-'}, "
        f"AUR helper {s.aur_helper or '-'}, Flatpak {s.flatpak}",
        "",
        "== PlunderGear's settings",
        _json(Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "plundergear" / "settings.json"),
        "== What the look remembers",
        _json(Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "plundergear" / "look"
              / "state.json"),
        "== Errors PlunderGear met (last ones)",
        _tail(ERRORS, 200) if ERRORS.exists() else "(none)\n",
        "== pacman's log (last 120 lines)",
        _tail(Path("/var/log/pacman.log"), 120),
    ]
    return _anon("\n".join(out))


def save(path: str) -> str:
    """'' = written, else why not."""
    try:
        Path(path).write_text(report())
        return ""
    except OSError as e:
        return str(e)
