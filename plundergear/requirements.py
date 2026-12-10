# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""What PlunderGear itself needs on the system (the same list as the package's depends -
see PlunderGearNotes/packaging.md). Running from source, Cargo offers the missing ones."""

import shutil
from pathlib import Path
from typing import List, Tuple

from plundergear.cargo_index import FLATHUB_APPSTREAM, load_pacman_installed

# (package, what it is for - one plain line)
PARTS: List[Tuple[str, str]] = [
    ("archlinux-appstream-data", "pictures and descriptions of Arch programs"),
    ("libjxl", "showing those pictures"),
    ("flatpak", "programs from Flathub"),
    ("pacman-contrib", "finding updates"),
    ("git", "programs from the AUR"),
]


def missing_parts() -> List[Tuple[str, str]]:
    installed = load_pacman_installed()
    return [(p, why) for p, why in PARTS if p not in installed]


def flathub_missing() -> bool:
    """Flatpak is there but Flathub isn't set up (no app list from it yet)."""
    return bool(shutil.which("flatpak")) and not (Path(FLATHUB_APPSTREAM) / "appstream.xml.gz").is_file()
