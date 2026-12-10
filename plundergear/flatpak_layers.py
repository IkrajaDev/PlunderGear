# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# (taken over from PlunderHub's core/flatpak_layers.py, same author)
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""MangoHud, gamescope, vkBasalt and OBS's game capture for Flatpak launchers.

A Flatpak Steam (or Heroic, Lutris...) can't see the ones installed with pacman: they come
from Flathub as Vulkan layer extensions of the launcher's runtime, one per runtime version -
so which ones a launcher needs is read from its runtime. Installed system-wide, like Cargo's
Flatpaks (Arch's polkit rule lets the wheel group do it without a password)."""

import os
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

EXTENSION_POINT = "org.freedesktop.Platform.VulkanLayer"

LAUNCHER_FLATPAK_IDS: Dict[str, List[str]] = {
    "Steam": ["com.valvesoftware.Steam"],
    "Heroic": ["com.heroicgameslauncher.hgl", "io.github.heroicgameslauncher.hgl"],
    "Faugus": ["io.github.Faugus.faugus-launcher"],
    "Lutris": ["net.lutris.Lutris"],
    "Bottles": ["com.usebottles.bottles"],
}


@dataclass(frozen=True)
class Layer:
    id: str         # the Cargo pick it belongs to (its icon too)
    name: str
    text: str
    ext: str        # the extension's id on Flathub


LAYERS: List[Layer] = [
    Layer("mangohud", "MangoHud", "The fps / temperature overlay inside Flatpak launchers' games",
          f"{EXTENSION_POINT}.MangoHud"),
    Layer("gamescope", "gamescope", "Valve's game window: upscaling, fps limit, HDR - for Flatpak launchers",
          f"{EXTENSION_POINT}.gamescope"),
    Layer("vkbasalt", "vkBasalt", "Sharper, more colourful picture in Flatpak launchers' games",
          f"{EXTENSION_POINT}.vkBasalt"),
    Layer("obs", "OBS game capture", "Lets OBS record a game started from a Flatpak launcher",
          f"{EXTENSION_POINT}.OBSVkCapture"),
]
LAYERS_BY_ID: Dict[str, Layer] = {layer.id: layer for layer in LAYERS}


def _run(cmd: List[str], timeout: int = 15) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
        return out.stdout if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _extension_version(metadata: str) -> Optional[str]:
    """The version an [Extension ...VulkanLayer] section asks for."""
    inside = False
    for line in metadata.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == f"[Extension {EXTENSION_POINT}]"
            continue
        if inside and "=" in line:
            key, value = (part.strip() for part in line.split("=", 1))
            if key == "version":
                return value
            if key == "versions":
                return value.split(";")[0].strip()
    return None


def _branch(app_id: str) -> Optional[str]:
    """The VulkanLayer version the app's sandbox loads - its own metadata may name one,
    else its runtime's does."""
    version = _extension_version(_run(["flatpak", "info", "--show-metadata", app_id]))
    if version:
        return version
    runtime = _run(["flatpak", "info", "--show-runtime", app_id]).strip()
    if not runtime:
        return None
    return _extension_version(_run(["flatpak", "info", "--show-metadata", f"runtime/{runtime}"]))


@dataclass
class State:
    launchers: List[Tuple[str, str, str]]     # (launcher name, app id, layer version)
    have: Set[str]                            # installed runtime refs

    def needed(self, layer: Layer) -> List[str]:
        return sorted({ref(layer, branch) for _n, _a, branch in self.launchers})

    def missing(self, layer: Layer) -> List[str]:
        return [r for r in self.needed(layer) if r not in self.have]

    def installed(self, layer: Layer) -> List[str]:
        """Every version of it that's here (also ones no launcher uses any more)."""
        return sorted(r for r in self.have if r.startswith(f"runtime/{layer.ext}/"))

    @property
    def names(self) -> str:
        return ", ".join(sorted({n for n, _a, _b in self.launchers}))


def flatpak_launchers() -> List[Tuple[str, str, str]]:
    installed = set(_run(["flatpak", "list", "--app", "--columns=application"]).split())
    found = []
    for name, ids in LAUNCHER_FLATPAK_IDS.items():
        for app_id in ids:
            if app_id in installed:
                branch = _branch(app_id)
                if branch:
                    found.append((name, app_id, branch))
                break
    return found


def installed_refs() -> Set[str]:
    """System and per-user, as "runtime/<id>/<arch>/<branch>"."""
    out = _run(["flatpak", "list", "--runtime", "--columns=ref"])
    return {f"runtime/{line.strip()}" for line in out.splitlines() if line.strip()}


def state() -> State:
    """Read off the GTK thread (a few flatpak calls)."""
    if os.environ.get("PLUNDERGEAR_FAKE_FLATPAK"):     # dev aid: act as if Flatpak Steam were here
        return State([("Steam", "com.valvesoftware.Steam", "25.08")],
                     {f"runtime/{EXTENSION_POINT}.MangoHud/x86_64/25.08"})
    launchers = flatpak_launchers()
    return State(launchers, installed_refs() if launchers else set())


def ref(layer: Layer, branch: str) -> str:
    return f"runtime/{layer.ext}/x86_64/{branch}"


def on_flathub(full_ref: str) -> bool:
    """Whether Flathub has the ref - a layer may not be built yet for the newest runtime a
    launcher already uses. True when it can't be told (no connection): the install says why."""
    try:
        proc = subprocess.run(["flatpak", "remote-info", "--system", "flathub", full_ref],
                              capture_output=True, text=True, timeout=30, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return True
    return proc.returncode == 0 or "No such ref" not in proc.stderr + proc.stdout
