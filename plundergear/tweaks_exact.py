# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Exactly what a tweak will do on this computer - for those who want to know (user 12-07).

Not a second description that could get old: tweaks_root's own code runs in a private copy whose every change
(command, file, /sys value) is written down instead of made."""

import difflib
import getpass
import importlib.util
from typing import List, Tuple

from plundergear import tweaks_root

# (kind, what, its lines): "run" a command, "write" a file, "edit" lines of a shared file, "remove", "copy", "back"
Step = Tuple[str, str, List[str]]


def steps(tid: str, on: bool) -> List[Step]:
    if tid == "psd":
        return [("run", f"systemctl --user {'enable' if on else 'disable'} --now psd.service", [])]
    if tid == "fish" and on:                       # may not be installed yet: the real code would stop there
        return [("run", f"usermod --shell /usr/bin/fish {getpass.getuser()}", [])]
    if tid == "vram" and on:                       # the same: its programs come first
        return [("run", "systemctl enable --now " + tweaks_root.VRAM_UNIT, []),
                ("run", "systemctl --global enable dmemcg-booster-user.service", [])]
    spec = importlib.util.spec_from_file_location("_plundergear_tweaks_preview", tweaks_root.__file__)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    out: List[Step] = []
    real_read, real_isfile = m._read, m.os.path.isfile
    files = {}                                     # what the file would hold by now

    def write(path, text):
        old = files.get(path, real_read(path))
        files[path] = text
        if path == m.STATE:
            return                                 # PlunderGear's own note of the old values
        if path.startswith(m.MIRRORS_BEFORE):
            out.append(("copy", path, []))
        elif path.startswith("/etc/pacman.d/"):
            out.append(("back", path, []))
        elif path == m.WEEKLY_SCRIPT:
            out.append(("write", path, []))
        elif path == m.PACMAN_CONF:
            diff = [x for x in difflib.unified_diff(old.splitlines(), text.splitlines(), lineterm="", n=0)
                    if x[:1] in "+-" and x[:3] not in ("+++", "---")]
            if diff:
                out.append(("edit", path, diff))
        else:
            out.append(("write", path, [x for x in text.splitlines() if x.strip() and not x.startswith("#")]))

    def run(argv, check=False):
        out.append(("run", " ".join(argv), []))
        return 0

    m.say = lambda _t: None
    m.run = run
    m._write = write
    m._read = lambda path: files.get(path, real_read(path))
    m._rm = lambda *paths: out.extend(("remove", p, []) for p in paths if real_isfile(p))
    m._sysfs = lambda path, value: out.append(("run", f"echo {value} > {path}", []))
    m._chmod = lambda path, mode: out.append(("run", f"chmod {mode:o} {path}", []))
    m._put_back = lambda path: out.append(("back", path, []))
    m._backup_once = lambda path: (real_isfile(path) and not real_isfile(path + ".plundergear-bak")
                                   and out.append(("copy", path + ".plundergear-bak", [])))
    m._UID = m.os.getuid()
    m.apply(tid, on)
    return out
