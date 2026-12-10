# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""How popular a program is, so Cargo can put well-used programs first.

Two public sources, fetched at most once a day and kept in ~/.cache/plundergear/popularity.json:
- Arch pkgstats: on how many reporting Arch machines a package is installed (top 10 000 packages).
- Flathub: installs in the last month of the 2 000 most popular apps.
Nothing about this computer is sent - the requests are plain list downloads.
"""

import json
import math
import re
import os
import time
import urllib.request
from pathlib import Path
from typing import Dict, Optional

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plundergear" / "popularity.json"
MAX_AGE = 24 * 3600
PKGSTATS = "https://pkgstats.archlinux.de/api/packages?limit=10000&offset=0"
FLATHUB = "https://flathub.org/api/v2/collection/popular?page={page}&per_page=1000"
FLATHUB_PAGES = 2


def _get_json(url: str, timeout: float = 30.0):
    req = urllib.request.Request(url, headers={"User-Agent": "PlunderGear", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def load_cached() -> Optional[dict]:
    try:
        data = json.loads(CACHE.read_text())
        if isinstance(data.get("arch"), dict) and isinstance(data.get("flathub"), dict):
            return data
    except (OSError, ValueError):
        pass
    return None


def is_fresh(data: Optional[dict]) -> bool:
    return bool(data) and time.time() - float(data.get("fetched", 0)) < MAX_AGE


def fetch() -> dict:
    """Download both lists (blocking; run in a thread). Raises on network errors."""
    arch: Dict[str, int] = {}
    d = _get_json(PKGSTATS)
    for p in d.get("packagePopularities") or []:
        if p.get("name"):
            arch[p["name"]] = int(p.get("count") or 0)
    flathub: Dict[str, int] = {}
    for page in range(1, FLATHUB_PAGES + 1):
        d = _get_json(FLATHUB.format(page=page))
        for h in d.get("hits") or []:
            if h.get("app_id"):
                flathub[h["app_id"]] = int(h.get("installs_last_month") or 0)
        if page >= int(d.get("totalPages") or 1):
            break
    data = {"fetched": time.time(), "arch": arch, "flathub": flathub}
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(CACHE)
    except OSError:
        pass
    return data


# Arch packages that are on many machines because OTHER programs need them, not because people
# chose them - their desktop entries (Java console, Qt Designer, Avahi browser...) would
# otherwise top every list. Their Arch number counts half.
PULLED_IN = re.compile(r"^(j(dk|re)\d*(-openjdk)?(-headless)?|.*-openjdk.*|avahi|qt\d-tools|qt\d-base|"
                       r"python|python-.*|perl|ruby|tk|lshw|v4l-utils|glib2-devel|gtk[34]-demos|"
                       r"electron\d*|nvtop|htop|btop|xorg-.*|mesa-utils|vulkan-tools|wireshark-cli)$")
PULLED_IN_FACTOR = 0.5
FLATHUB_WEIGHT = 0.75     # an app on both: Flathub installs are a person's choice, so they count most


class Scores:
    """0..1 per source, on a log scale against that source's most popular entry,
    so 'on every Arch machine' and 'most installed on Flathub' both come out near 1."""

    def __init__(self, data: Optional[dict]):
        self.arch = (data or {}).get("arch") or {}
        self.flathub = (data or {}).get("flathub") or {}
        self._arch_max = math.log10(max(self.arch.values(), default=1) + 1)
        self._fh_max = math.log10(max(self.flathub.values(), default=1) + 1)

    def pacman(self, name: str) -> float:
        n = self.arch.get(name, 0)
        s = math.log10(n + 1) / self._arch_max if n and self._arch_max else 0.0
        return s * PULLED_IN_FACTOR if PULLED_IN.match(name) else s

    def combined(self, pacman_names, flatpak_ids) -> float:
        a = max((self.pacman(n) for n in pacman_names), default=0.0)
        f = max((self.flatpak(i) for i in flatpak_ids), default=0.0)
        if f and a:
            return FLATHUB_WEIGHT * f + (1 - FLATHUB_WEIGHT) * a
        return f or a

    def flatpak(self, app_id: str) -> float:
        n = self.flathub.get(app_id, 0)
        return math.log10(n + 1) / self._fh_max if n and self._fh_max else 0.0
