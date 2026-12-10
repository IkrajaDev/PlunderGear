# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Updates > History (user 12-09): what changed day by day, read from pacman's own log, in plain words - and a
package the last update broke put back to the version before, from the package cache (no download)."""

import glob
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

LOG = "/var/log/pacman.log"
PKG_CACHE = "/var/cache/pacman/pkg"
HOLD_STATE = "/var/lib/plundergear/kernel-hold.json"     # firstaid_root's: kernels + packages kept back
HOLD_PREFIX = "pkg:"
NAME_RE = r"[a-z0-9@_+][a-z0-9@._+-]*"
VERSION_RE = r"(\d+:)?[0-9A-Za-z.+_~]+-\d+(\.\d+)?"
_LINE = re.compile(r"^\[([^\]]+)\] \[ALPM\] (upgraded|downgraded|installed|removed|reinstalled) (\S+) "
                   r"\((.+?)(?: -> (.+?))?\)$")
_READ_BYTES = 8 * 1024 ** 2                       # the log's end is enough for weeks of updates

# the packages people know by name: a day's headline (first ones first)
HEADLINE = [("linux", "Kernel"), ("linux-zen", "Zen kernel"), ("linux-lts", "LTS kernel"),
            ("linux-cachyos", "CachyOS kernel"), ("linux-xanmod", "XanMod kernel"), ("plasma-workspace", "KDE Plasma"),
            ("mesa", "Mesa"), ("nvidia-utils", "NVIDIA driver"), ("nvidia-open-dkms", "NVIDIA driver"),
            ("systemd", "systemd"), ("pipewire", "PipeWire"), ("firefox", "Firefox"), ("chromium", "Chromium"),
            ("steam", "Steam"), ("vulkan-radeon", "AMD Vulkan"), ("glibc", "glibc"), ("pacman", "pacman"),
            ("python", "Python"), ("qt6-base", "Qt"), ("wine", "Wine")]


@dataclass
class Change:
    when: float
    action: str                 # upgraded / downgraded / installed / removed / reinstalled
    name: str
    old: str                    # installed / removed: the one version; upgraded: before
    new: str = ""               # upgraded / downgraded: after
    back: str = ""              # the file of the version before, when it can go back now
    with_it: List[str] = field(default_factory=list)   # packages of the same build that go back with it


@dataclass
class Day:
    date: str                   # YYYY-MM-DD (local)
    changes: List[Change]

    def count(self, action: str) -> int:
        return sum(1 for c in self.changes if c.action == action)

    def headline(self) -> List[Tuple[str, str]]:
        """[(what, short version)] of the known ones that changed this day."""
        out, seen = [], set()
        by = {c.name: c for c in self.changes if c.action in ("upgraded", "installed", "downgraded")}
        for pkg, title in HEADLINE:
            c = by.get(pkg)
            if c and title not in seen:
                seen.add(title)
                out.append((title, short_version(c.new or c.old)))
        return out


def short_version(v: str) -> str:
    """1:26.3.2-1 -> 26.3.2 (no epoch, no package release)."""
    v = v.split(":", 1)[-1]
    v = v.rsplit("-", 1)[0] if "-" in v else v
    v = v.split("+", 1)[0]                        # 2.44+r95+ga19add9 (a git build) -> 2.44
    return re.sub(r"\.(arch|zen|lts|hardened)\d*$", "", v)     # the kernel's 7.3.7.arch1 -> 7.3.7


def _read_log() -> List[str]:
    try:
        with open(LOG, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - _READ_BYTES))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    lines = data.splitlines()
    return lines[1:] if size > _READ_BYTES else lines      # the first may be cut


def _installed() -> Dict[str, str]:
    try:
        out = subprocess.run(["pacman", "-Q"], capture_output=True, text=True, timeout=20,
                             env=dict(os.environ, LC_ALL="C")).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(line.split()[:2] for line in out.splitlines() if len(line.split()) >= 2)


def _user_caches(name: str) -> List[str]:
    home = os.path.expanduser("~")
    return [os.path.join(home, ".cache/yay", name), os.path.join(home, ".cache/paru/clone", name)]


def cache_file(name: str, ver: str) -> str:
    """The package file of that version on this computer ('' = not here any more)."""
    if not re.fullmatch(NAME_RE, name) or not re.fullmatch(VERSION_RE, ver):
        return ""
    for d in [PKG_CACHE] + _user_caches(name):
        for f in sorted(glob.glob(os.path.join(glob.escape(d), f"{glob.escape(name)}-{glob.escape(ver)}-*.pkg.tar.*"))):
            if f.endswith(".sig") or os.path.islink(f) or not os.path.isfile(f):
                continue
            if re.fullmatch(rf"{re.escape(name)}-{re.escape(ver)}-(x86_64|any|x86_64_v[234]|znver4)\.pkg\.tar\.(zst|xz|gz)",
                            os.path.basename(f)):
                return f
    return ""


def history(days: int = 60) -> List[Day]:
    """The last `days` days that had changes, newest first. Slow-ish (log + pacman -Q): not on the window's thread."""
    found: List[Change] = []
    since = time.time() - days * 86400
    for line in _read_log():
        m = _LINE.match(line)
        if not m:
            continue
        try:
            when = datetime.fromisoformat(m.group(1)).timestamp()
        except ValueError:
            continue
        if when < since:
            continue
        found.append(Change(when, m.group(2), m.group(3), m.group(4), m.group(5) or ""))
    have = _installed()
    held = {n for names in held_packages().values() for n in names}
    latest: Dict[str, Change] = {}
    for c in found:
        latest[c.name] = c
    # what can go back: the newest change of a package that is still at that version, its old file here
    for c in latest.values():
        if c.action == "upgraded" and have.get(c.name) == c.new and c.name not in held:
            c.back = cache_file(c.name, c.old)
    for c in latest.values():                     # its brothers from the same build go back with it
        if c.back:
            c.with_it = sorted(o.name for o in latest.values() if o is not c and o.back and o.old == c.old
                               and o.new == c.new and abs(o.when - c.when) < 600)
    by_day: Dict[str, List[Change]] = {}
    for c in found:
        by_day.setdefault(time.strftime("%Y-%m-%d", time.localtime(c.when)), []).append(c)
    return [Day(d, sorted(v, key=lambda c: c.name)) for d, v in sorted(by_day.items(), reverse=True)]


def held_packages() -> Dict[str, List[str]]:
    """Packages a Go back kept at their version: {first name: [all its names]} (kernels are Kernels' own)."""
    try:
        st = json.load(open(HOLD_STATE))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, names in st.items():
        if key.startswith(HOLD_PREFIX) and isinstance(names, list):
            out[key[len(HOLD_PREFIX):]] = [str(n) for n in names]
    return out


def day_title(date: str) -> str:
    today = time.strftime("%Y-%m-%d")
    yest = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
    return "Today" if date == today else "Yesterday" if date == yest else date


def plan_pairs(c: Change, latest: Optional[Dict[str, Change]] = None) -> List[Tuple[str, str]]:
    """(name, version before) for the package and its brothers."""
    pairs = [(c.name, c.old)]
    for n in c.with_it:
        o = (latest or {}).get(n)
        pairs.append((n, o.old if o else c.old))
    return pairs


# Deck's version chips open History showing one thing alone (user 12-09)
_GROUP_RE = {"mesa": re.compile(r"(lib32-)?(mesa.*|vulkan-(radeon|intel|nouveau|swrast|virtio|gfxstream|asahi|"
                                r"freedreno|broadcom|panfrost|powervr|dzn)|opencl-mesa|libva-mesa-driver)"),
             "nvidia": re.compile(r"(lib32-)?(nvidia.*|opencl-nvidia|libxnvctrl)"),
             "plasma": re.compile(r"plasma.*|kwin.*|breeze.*|kscreen.*|libplasma|libkscreen|powerdevil|"
                                  r"systemsettings|kde-.*|kwallet-pam|kdecoration|kglobalacceld|ksystemstats|"
                                  r"kinfocenter|kmenuedit|kpipewire|milou|bluedevil|aurorae|sddm-kcm|"
                                  r"kactivitymanagerd|layer-shell-qt|libksysguard|polkit-kde-agent|xdg-desktop-portal-kde")}


def belongs(kind: str, name: str) -> bool:
    rx = _GROUP_RE.get(kind)
    return bool(rx and rx.fullmatch(name))


def only(days: List[Day], kind: str) -> List[Day]:
    """The days the chip's packages changed, with only those changes."""
    out = []
    for d in days:
        cs = [c for c in d.changes if belongs(kind, c.name)]
        if cs:
            out.append(Day(d.date, cs))
    return out
