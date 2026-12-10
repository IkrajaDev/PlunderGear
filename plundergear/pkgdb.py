# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""What is installed, read from pacman's own record (/var/lib/pacman/local) instead of starting pacman: the
microphone and Shortcuts tabs asked pacman -T on the window's thread (12-09). Names and what they provide are
read once and kept until pacman's record changes. Version conditions ("foo>=2") are left to pacman -T."""
import os
import re
import subprocess
from typing import Dict, Iterable, List, Set

LOCAL = "/var/lib/pacman/local"
_CACHE: Dict[str, object] = {"key": None, "names": set(), "provides": set()}


def _key():
    try:
        st = os.stat(LOCAL)
        return st.st_mtime_ns, st.st_ino
    except OSError:
        return None


def _read() -> bool:
    key = _key()
    if key is None:
        return False
    if _CACHE["key"] == key:
        return True
    names: Set[str] = set()
    provides: Set[str] = set()
    try:
        dirs = os.listdir(LOCAL)
    except OSError:
        return False
    for d in dirs:
        if d == "ALPM_DB_VERSION":
            continue
        names.add(d.rsplit("-", 2)[0])
        try:
            with open(os.path.join(LOCAL, d, "desc"), errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        m = re.search(r"^%PROVIDES%\n(.*?)(?:\n\n|\Z)", text, re.S | re.M)
        if m:
            provides.update(re.split(r"[<>=]", p, 1)[0] for p in m.group(1).split("\n") if p)
    _CACHE.update(key=key, names=names, provides=provides)
    return True


def missing(packages: Iterable[str]) -> List[str]:
    """The ones pacman -T would print: not installed and provided by nothing installed."""
    packages = [p for p in packages if p]
    if not packages:
        return []
    if any(re.search(r"[<>=]", p) for p in packages) or not _read():
        try:
            return [x for x in subprocess.run(["pacman", "-T"] + packages, capture_output=True,
                                              text=True).stdout.split() if x]
        except OSError:
            return packages
    have = _CACHE["names"] | _CACHE["provides"]
    return [p for p in packages if p not in have]
