# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""What Deck's newer cards show (user 12-09), read off the window's thread: the drives' health, the Arch news that
asks for a manual step AND names a package this computer has, how long the computer took to start, the Proton
builds against the newest known release. Temperatures are read live from the monitor's samples (deck_page)."""

import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class DriveLine:
    name: str
    ok: Optional[bool]          # None = not known
    dev: str = ""               # sda, nvme0n1
    temp: Optional[float] = None   # °C from SMART (a hard disk without the drivetemp sensor has only this)
    kind: str = ""              # nvme / ssd / hdd


@dataclass
class Boot:
    total: float                # seconds
    parts: List[Tuple[str, float]] = field(default_factory=list)    # firmware, loader, kernel, initrd, userspace
    slowest: str = ""           # the service that took longest
    slowest_s: float = 0.0


@dataclass
class ProtonState:
    have: List[Tuple[str, str, str]] = field(default_factory=list)    # (family name, tag in, newest known tag)


def drives() -> List[DriveLine]:
    from plundergear import holds
    try:
        ds = [d for d in holds.read_disks() if d.kind not in ("usb", "sd")]
        holds.read_health(ds)
    except Exception:
        return []
    return [DriveLine(d.model or d.name, (d.health or {}).get("ok"), d.name, (d.health or {}).get("temp"), d.kind)
            for d in ds]


_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9+._-]*[A-Za-z0-9+]")


def news_for_me(installed=None, only_new: bool = True) -> list:
    """The manual-step Arch news (since the last full update; only_new=False: all of them) whose title names an
    installed package."""
    from plundergear import drydock
    try:
        items = [n for n in drydock.news() if n.manual and (n.new or not only_new)]
    except Exception:
        return []
    if not items:
        return []
    if installed is None:
        try:
            installed = set(subprocess.run(["pacman", "-Qq"], capture_output=True, text=True,
                                           timeout=20).stdout.split())
        except (OSError, subprocess.SubprocessError):
            return []
    out = []
    for n in items:
        names = {w.lower() for w in _WORD.findall(n.title)}
        if names & installed:
            out.append(n)
    return out


_PART = re.compile(r"([\d.]+)(min|ms|s)\s+\((\w+)\)")


def _secs(num: str, unit: str) -> float:
    v = float(num)
    return v / 1000 if unit == "ms" else v * 60 if unit == "min" else v


def boot() -> Optional[Boot]:
    try:
        out = subprocess.run(["systemd-analyze"], capture_output=True, text=True, timeout=20).stdout
        blame = subprocess.run(["systemd-analyze", "blame", "--no-pager"], capture_output=True, text=True,
                               timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"=\s*(?:(\d+)min\s*)?([\d.]+)(ms|s)\b", out)
    if not m:
        return None
    b = Boot((int(m.group(1)) * 60 if m.group(1) else 0) + _secs(m.group(2), m.group(3)))
    for line in out.splitlines()[:1]:
        for num_min, num, unit, what in re.findall(r"(?:(\d+)min\s*)?([\d.]+)(ms|s)\s+\((\w+)\)", line):
            b.parts.append((what, (int(num_min) * 60 if num_min else 0) + _secs(num, unit)))
    for line in blame.splitlines():
        p = line.split()
        if len(p) >= 2 and not p[-1].endswith((".device", ".mount", ".swap")):
            t = 0.0
            for num, unit in re.findall(r"([\d.]+)(min|ms|s)", " ".join(p[:-1])):
                t += _secs(num, unit)
            b.slowest, b.slowest_s = p[-1].removesuffix(".service"), t
            break
    return b


def proton() -> ProtonState:
    from plundergear import proton_store as P
    st = ProtonState()
    try:
        for fam, f in P.FAMILIES.items():
            got = P.latest_build(fam)
            if got is None:
                continue
            known = P.cached_releases(fam)
            # a list remembered from before the last update must not offer the older one as new
            newer = known and P._tag_key(known[0].tag) > P._tag_key(got.tag)
            st.have.append((f.latest_name.replace(" Latest", ""), got.tag, known[0].tag if newer else got.tag))
    except Exception:
        pass
    return st


def fake_apply(d: dict) -> dict:
    """Dev aid PLUNDERGEAR_FAKE_DECK_EXTRA=1: a bad drive, a news item, a slow start, a newer Proton."""
    if not os.environ.get("PLUNDERGEAR_FAKE_DECK_EXTRA"):
        return d
    from plundergear import drydock, dryrun
    d["drives"] = [DriveLine(n, ok) for n, ok in dryrun.FAKE_DRIVES]
    d["news"] = [drydock.News("linux-firmware >= 20250613 upgrade requires manual intervention",
                              "https://archlinux.org/news/", 0, "", True, True)]
    d["boot"] = Boot(48.2, [("firmware", 8.4), ("loader", 10.1), ("kernel", 2.2), ("initrd", 4.2),
                           ("userspace", 23.3)], "NetworkManager-wait-online", 15.2)
    d["proton"] = ProtonState([("Proton-GE", "GE-Proton11-15", "GE-Proton11-17")])
    return d


def read_all() -> dict:
    return fake_apply({"drives": drives(), "news": news_for_me(), "boot": boot(), "proton": proton()})
