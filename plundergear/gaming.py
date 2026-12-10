# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Gun deck's Check-up: what games trip over on Arch, each with a plain sentence and a fix.

Taken over from PlunderHub's Ship inspection (core/inspection.py), made Arch-only, so every
check can name the exact package. Read-only; the fixes run through Cargo's queue.
"""

import os
import resource
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from plundergear import sysinfo
from plundergear.cargo_index import load_pacman_installed

OK, WARN, INFO = "ok", "warn", "info"


@dataclass
class Fix:
    packages: List[str] = field(default_factory=list)   # pacman packages to install
    actions: List[str] = field(default_factory=list)    # root_helper fixed actions
    upgrade: bool = False                                # needs a full update (a repo was switched on)
    flatpak: List[str] = field(default_factory=list)    # Flathub runtime refs (Vulkan layers)


@dataclass
class Check:
    id: str
    status: str            # ok / warn / info
    title: str
    text: str
    fix: Optional[Fix] = None
    fix_label: str = "Fix"


# said before a fix starts (the question window): what it does, one short line; "" id part = the check's id start
DOES = {
    "multilib": ("package-plus", "Switches on the 32-bit package source and updates the whole system."),
    "vulkan": ("monitor", "Installs the graphics driver games use."),
    "loader": ("monitor", "Installs the part that finds the graphics driver."),
    "vaapi": ("play", "Installs the video driver of your graphics card."),
    "fonts": ("type", "Installs the missing fonts."),
    "maps": ("memory-stick", "Raises the memory map limit, now and at every start."),
    "nofile": ("file-text", "Raises the open files limit from the next login."),
    "ntsync": ("gauge", "Loads ntsync, now and at every start."),
    "flatpak-layers": ("package", "Installs the same tools from Flathub for your Flatpak launchers."),
}


def does(c: "Check"):
    """(Lucide icon, sentence) of a check's fix."""
    return DOES.get(c.id) or DOES.get(c.id.split("-", 1)[0]) or ("wrench", c.text)


def exact_steps(f: "Fix") -> list:
    """What installer._fix runs for it (exact.Step)."""
    from plundergear import exact
    out = []
    for a in f.actions:
        out += exact.action(a)
    if f.packages or f.upgrade:
        out.append(("run", " ".join(["pacman", "-Syu" if f.upgrade else "-S", "--needed"] + f.packages), []))
    if f.flatpak:
        out.append(("run", " ".join(["flatpak", "install", "--system", "flathub"] + f.flatpak), []))
    return out


def multilib_on() -> bool:
    from plundergear.cargo_index import repo_list
    return "multilib" in repo_list()


def kernel_headers() -> str:
    """The headers package of the running kernel (DKMS drivers need it): linux -> linux-headers."""
    try:
        base = Path(f"/usr/lib/modules/{os.uname().release}/pkgbase").read_text().strip()
    except OSError:
        base = "linux"
    return f"{base}-headers"


def _missing(pkgs: List[str], installed) -> List[str]:
    return [p for p in pkgs if p not in installed]


# the pacman package of each Vulkan layer's tool: installed on the system = wanted in Flatpak launchers too
LAYER_NATIVE = {"mangohud": "mangohud", "gamescope": "gamescope", "vkbasalt": "vkbasalt", "obs": "obs-studio"}


def _flatpak_check(inst) -> List[Check]:
    """Flatpak launchers can't see MangoHud & co. installed with pacman - they need the Flathub layers."""
    from plundergear import flatpak_layers as fl
    st = fl.state()
    if not st.launchers:
        return []
    wanted = [layer for layer in fl.LAYERS if LAYER_NATIVE[layer.id] in inst]
    missing = [(layer, st.missing(layer)) for layer in wanted]
    missing = [(layer, refs) for layer, refs in missing if refs]
    title = f"Game tools in Flatpak {st.names}"
    if missing:
        names = ", ".join(layer.name for layer, _r in missing)
        refs = [r for _l, rs in missing for r in rs]
        return [Check("flatpak-layers", WARN, title,
                      f"{names} {'is' if len(missing) == 1 else 'are'} installed, but Flatpak {st.names} "
                      "can't use the system's copy - it needs its own from Flathub.",
                      Fix(flatpak=refs), "Add")]
    if wanted:
        return [Check("flatpak-layers", OK, title, ", ".join(layer.name for layer in wanted) +
                      (" works" if len(wanted) == 1 else " work") + " there too.")]
    return []


def _pkg_fix(pkgs: List[str], ml: bool) -> Fix:
    """32-bit packages with the 32-bit repo off: the fix switches it on first (and updates)."""
    if not ml and any(p.startswith("lib32-") for p in pkgs):
        return Fix(packages=pkgs, actions=["enable-multilib"], upgrade=True)
    return Fix(packages=pkgs)


def _nvidia_tool_hint() -> str:
    """The distro's own way to set up NVIDIA's driver."""
    import shutil
    if shutil.which("chwd"):
        return "CachyOS sets it up with: sudo chwd -a"
    if shutil.which("nvidia-inst"):
        return "EndeavourOS sets it up with: nvidia-inst"
    if shutil.which("mhwd"):
        return "Manjaro sets it up with: sudo mhwd -a pci nonfree 0300"
    return "The ArchWiki's NVIDIA page shows how to install it."


def run_checks() -> List[Check]:
    """Every check, in order (pacman-conf and modinfo take a moment - call it off the GTK thread)."""
    inst = load_pacman_installed()
    ml = multilib_on()
    checks: List[Check] = []

    if ml:
        checks.append(Check("multilib", OK, "32-bit packages are on",
                            "Steam and most Windows games need them - they're here."))
    else:
        checks.append(Check("multilib", WARN, "32-bit packages are off",
                            "Steam and most Windows games need them. Switching them on also updates the system.",
                            Fix(actions=["enable-multilib"], upgrade=True), "Switch on"))

    # graphics driver (Vulkan), per card
    info = sysinfo.detect()
    for gpu in info.gpus or [{"vendor": "other", "name": "graphics card"}]:
        v, name = gpu["vendor"], gpu["name"]
        if v == "amd":
            need64, need32 = ["vulkan-radeon"], ["lib32-vulkan-radeon"]
        elif v == "intel":
            need64, need32 = ["vulkan-intel"], ["lib32-vulkan-intel"]
        elif v == "nvidia":
            if "nvidia-utils" in inst:
                need64, need32 = [], ["lib32-nvidia-utils"]
            else:
                need64, need32 = ["vulkan-nouveau"], ["lib32-vulkan-nouveau"]
                checks.append(Check(f"nvidia-{name}", INFO, "NVIDIA's own driver isn't used",
                                    "Games run, but slower. " + _nvidia_tool_hint()))
        else:
            continue
        miss = _missing(need64 + need32, inst)
        if miss:
            checks.append(Check(f"vulkan-{name}", WARN, f"Game graphics driver for {name}",
                                "Without it most games won't start" +
                                ("." if _missing(need64, inst) else " (32-bit games)."),
                                _pkg_fix(miss, ml), "Install"))
        else:
            checks.append(Check(f"vulkan-{name}", OK, f"Game graphics driver for {name}",
                                "Vulkan is ready, also for 32-bit games."))

    loader = _missing(["vulkan-icd-loader", "lib32-vulkan-icd-loader"], inst)
    if loader:
        checks.append(Check("loader", WARN, "Vulkan loader", "Games use it to find the graphics driver.",
                             _pkg_fix(loader, ml), "Install"))

    # video playback in hardware (cutscenes, streaming)
    vendors = {g["vendor"] for g in info.gpus}
    va = []
    if "intel" in vendors:
        va.append("intel-media-driver")
    if "nvidia" in vendors and "nvidia-utils" in inst:
        va.append("libva-nvidia-driver")
    va_miss = _missing(["libva"] + va, inst)
    if va_miss:
        checks.append(Check("vaapi", INFO, "Video played by the graphics card",
                            "Smoother videos and cutscenes, less CPU work.",
                            Fix(packages=va_miss), "Install"))
    else:
        checks.append(Check("vaapi", OK, "Video played by the graphics card", "Videos and cutscenes run smoothly."))

    # fonts Windows games and launchers expect
    fonts = _missing(["ttf-liberation", "noto-fonts-cjk"], inst)
    if fonts:
        checks.append(Check("fonts", WARN, "Fonts for games and launchers",
                            "Without them some text shows as boxes.",
                            Fix(packages=fonts), "Install"))
    else:
        checks.append(Check("fonts", OK, "Fonts for games and launchers", "Text shows correctly."))

    # memory map limit (CS2, Hogwarts Legacy, Star Citizen...)
    try:
        maps = int(Path("/proc/sys/vm/max_map_count").read_text().strip())
    except (OSError, ValueError):
        maps = 0
    if maps >= 1048576:
        checks.append(Check("maps", OK, "Big games have room", f"Memory map limit {maps:,}."))
    else:
        checks.append(Check("maps", WARN, "Some big games crash",
                            "CS2, Hogwarts Legacy and others need a higher memory map limit.",
                            Fix(actions=["max-map-count"]), "Fix"))

    # open files (Wine's esync)
    try:
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    except (ValueError, OSError):
        hard = 0
    if hard == resource.RLIM_INFINITY or hard >= 524288:
        checks.append(Check("nofile", OK, "Open files limit", "High enough for Windows games."))
    elif Path("/etc/systemd/user.conf.d/80-plundergear-nofile.conf").exists():
        checks.append(Check("nofile", INFO, "Open files limit is set",
                            "Raised - it takes effect after you log out and back in."))
    else:
        checks.append(Check("nofile", WARN, "Open files limit is low",
                            "Some Windows games stutter or stop. Works after the next login.",
                            Fix(actions=["nofile-limit"]), "Fix"))

    # ntsync: faster Windows games on new kernels
    if Path("/dev/ntsync").exists():
        checks.append(Check("ntsync", OK, "Faster Windows games (ntsync)", "Your kernel has it switched on."))
    else:
        try:
            has = subprocess.run(["modinfo", "ntsync"], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            has = False
        if has:
            checks.append(Check("ntsync", WARN, "Faster Windows games (ntsync)",
                                "Your kernel has it, it just isn't switched on.",
                                Fix(actions=["load-ntsync"]), "Switch on"))
        else:
            checks.append(Check("ntsync", INFO, "Faster Windows games (ntsync)",
                                f"Kernel {os.uname().release} doesn't have it yet - a newer kernel will."))
    checks += _flatpak_check(inst)
    if os.environ.get("PLUNDERGEAR_FAKE_WARN"):     # dev aid: show the fixing side on a healthy system
        checks.append(Check("maps", WARN, "Some big games crash",
                            "CS2, Hogwarts Legacy and others need a higher memory map limit.",
                            Fix(actions=["max-map-count"]), "Fix"))
        checks.append(Check("fonts", WARN, "Fonts for games and launchers",
                            "Without them some text shows as boxes.",
                            Fix(packages=["ttf-liberation", "noto-fonts-cjk"]), "Install"))
    return checks
