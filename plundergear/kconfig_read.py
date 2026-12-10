# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""KDE's settings read as files, the way KConfig cascades them (the user's file, then XDG_CONFIG_DIRS - Plasma
puts ~/.config/kdedefaults there - then /etc/xdg): no kreadconfig6 started on the window's thread (12-09: the
Look and Shortcuts tabs ran 4-6 of them, 0.6 s in a VM). Only plain groups ("General", "Icons"); a nested
group or anything this can't read is asked from kreadconfig6."""
import os
import subprocess
from pathlib import Path
from typing import List, Optional


def _files(name: str) -> List[Path]:
    home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    dirs = [d for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    out = [home / name, home / "kdedefaults" / name] + [Path(d) / name for d in dirs]
    if Path("/etc/xdg") not in [Path(d) for d in dirs]:
        out.append(Path("/etc/xdg") / name)
    seen, uniq = set(), []
    for f in out:
        if f not in seen:
            seen.add(f)
            uniq.append(f)
    return uniq


def _unescape(v: str) -> str:
    if "\\" not in v:
        return v
    out, i = [], 0
    while i < len(v):
        c = v[i]
        if c == "\\" and i + 1 < len(v):
            n = v[i + 1]
            out.append({"s": " ", "t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(n, "\\" + n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _in_file(f: Path, group: str, key: str) -> Optional[str]:
    try:
        lines = f.read_text(errors="replace").splitlines()
    except OSError:
        return None
    cur = None
    found = None
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if ln.startswith("["):
            cur = ln[1:].split("]")[0]
            continue
        if cur != group:
            continue
        if "=" not in ln:
            if ln == key + "[$d]":       # deleted by the user: the defaults below don't count either
                found = _DELETED
            continue
        k, _sep, v = ln.partition("=")
        k = k.strip()
        if k.endswith("[$i]") or k.endswith("[$e]"):
            k = k[:-4]
        if k == key:                     # a localised Key[hu] is not the plain key
            found = _unescape(v.strip())
    return found


_DELETED = "\0deleted"


def read(name: str, group: str, key: str, default: str = "") -> str:
    if "/" in name or "][" in group:
        try:
            return subprocess.run(["kreadconfig6", "--file", name, "--group", group, "--key", key,
                                   "--default", default], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return default
    for f in _files(name):
        v = _in_file(f, group, key)
        if v is not None:
            return default if v == _DELETED else v
    return default
