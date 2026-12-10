# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""What kind of system this is: read-only checks, nothing is changed."""

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List


def _run(cmd: List[str], timeout: float = 5.0) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "LC_ALL": "C.UTF-8"})
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _read(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


@dataclass
class Disk:
    name: str              # nvme0n1p1
    path: str              # /dev/nvme0n1p1
    size: int              # bytes
    kind: str              # disk / part
    fstype: str = ""
    label: str = ""
    uuid: str = ""
    model: str = ""
    mounts: List[str] = field(default_factory=list)
    removable: bool = False
    parent: str = ""


@dataclass
class SystemInfo:
    os_name: str = ""
    os_id: str = ""
    arch_family: bool = False
    systemd: bool = True          # Artix & co. run without systemd - PlunderGear needs it
    desktop: str = ""
    plasma_version: str = ""
    is_kde: bool = False
    session: str = ""          # wayland / x11
    kernel: str = ""
    cpu: str = ""
    cpu_threads: int = 0
    gpus: List[Dict[str, str]] = field(default_factory=list)   # {"vendor": "amd", "name": "..."}
    gpu_driver: str = ""       # "NVIDIA 580.95.05" / "Mesa 26.3.1" (user 12-09: on Deck's hero)
    ram_bytes: int = 0
    disks: List[Disk] = field(default_factory=list)
    aur_helper: str = ""
    flatpak: bool = False
    bootloader: str = ""
    snapshots: str = ""        # snapper / timeshift / ""
    root_fs: str = ""


def _os_release() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in _read("/etc/os-release").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def _gpu_driver(gpus: List[Dict[str, str]]) -> str:
    """The graphics driver's version: NVIDIA's own module when it is loaded, else Mesa (AMD, Intel, nouveau)."""
    nv = _read("/sys/module/nvidia/version").strip()
    if nv:
        return f"NVIDIA {nv}"
    m = re.search(r"^mesa\s+(?:\d+:)?([\d.]+)", _run(["pacman", "-Q", "mesa"]), re.M)
    return f"Mesa {m.group(1)}" if m and gpus else ""


def _amd_exact(slot: str) -> str:
    """The exact model of an AMD card (user 12-09: "RX 9070/9070 XT/9070 GRE" -> "RX 9070 XT"): one PCI id is
    shared by several models, the revision tells them apart - libdrm's own list (amdgpu.ids, every system with
    Mesa has it) names each pair, as Mesa and the games see it."""
    try:
        d = f"/sys/bus/pci/devices/{slot}"
        dev = open(f"{d}/device").read().strip().lower().replace("0x", "")
        rev = open(f"{d}/revision").read().strip().lower().replace("0x", "")
        for f in ("/usr/share/libdrm/amdgpu.ids", "/usr/local/share/libdrm/amdgpu.ids"):
            if not os.path.isfile(f):
                continue
            for line in open(f, errors="replace"):
                p = [x.strip() for x in line.split(",", 2)]
                if len(p) == 3 and p[0].lower() == dev and p[1].lower().zfill(2) == rev.zfill(2):
                    return p[2]
    except (OSError, ValueError):
        pass
    return ""


def _gpus() -> List[Dict[str, str]]:
    gpus = []
    for line in _run(["lspci", "-mm", "-D"]).splitlines():
        slot = line.split(" ", 1)[0]
        parts = re.findall(r'"([^"]*)"', line)
        if len(parts) < 3:
            continue
        cls, vendor, device = parts[0], parts[1], parts[2]
        if not re.search(r"VGA|3D|Display", cls):
            continue
        v = vendor.lower()
        # whole words: "ati" is inside "NVIDIA CorporATIon" (user 12-02: an RTX 3060 showed as AMD)
        kind = ("nvidia" if "nvidia" in v else
                "amd" if re.search(r"\b(amd|ati)\b|advanced micro devices", v) else
                "intel" if "intel" in v else "other")
        # lspci's device text is long: "Navi 48 [Radeon RX 9070/9070 XT/9070 GRE]" -> bracket part
        m = re.search(r"\[([^\]]+)\]", device)
        name = m.group(1) if m else device
        brand = {"amd": "AMD", "nvidia": "NVIDIA", "intel": "Intel"}.get(kind, vendor.split()[0] if vendor else "")
        exact = _amd_exact(slot) if kind == "amd" else ""
        gpus.append({"vendor": kind, "name": exact or f"{brand} {name}".strip()})
    return gpus


def _disks() -> List[Disk]:
    raw = _run(["lsblk", "-J", "-b", "-o",
                "NAME,PATH,SIZE,TYPE,FSTYPE,LABEL,UUID,MODEL,MOUNTPOINTS,RM"])
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return []
    out: List[Disk] = []

    def walk(node, parent=""):
        kind = node.get("type") or ""
        if kind in ("disk", "part", "crypt", "lvm"):
            out.append(Disk(
                name=node.get("name") or "", path=node.get("path") or "",
                size=int(node.get("size") or 0), kind=kind,
                fstype=node.get("fstype") or "", label=node.get("label") or "",
                uuid=node.get("uuid") or "", model=(node.get("model") or "").strip(),
                mounts=[m for m in (node.get("mountpoints") or []) if m],
                removable=bool(node.get("rm")), parent=parent))
        for child in node.get("children") or []:
            walk(child, node.get("name") or "")

    for dev in data.get("blockdevices") or []:
        if (dev.get("name") or "").startswith(("loop", "zram", "sr")):
            continue
        walk(dev)
    return out


def _efi_loader() -> str:
    """The boot loader's own name from its EFI variable (systemd-boot and Limine set LoaderInfo) -
    readable by everyone, unlike /boot (CachyOS mounts the ESP there for root only)."""
    try:
        raw = open("/sys/firmware/efi/efivars/LoaderInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f", "rb").read()[4:]
        return raw.decode("utf-16-le", "replace").rstrip("\0").lower()
    except OSError:
        return ""


def _bootloader() -> str:
    info = _efi_loader()
    if info.startswith("limine"):
        return "Limine"
    if info.startswith("systemd-boot"):
        return "systemd-boot"
    if Path("/boot/loader/loader.conf").exists() or Path("/efi/loader/loader.conf").exists():
        return "systemd-boot"
    if Path("/boot/grub/grub.cfg").exists():
        return "GRUB"
    for p in ("/boot/limine.conf", "/boot/limine/limine.conf", "/boot/EFI/limine/limine.conf"):
        if Path(p).exists():
            return "Limine"
    # /boot not readable as the user: what is set up for the next kernel install says it
    if Path("/etc/default/limine").exists() and Path("/usr/bin/limine").exists():
        return "Limine"
    if Path("/etc/default/grub").exists() and Path("/usr/bin/grub-mkconfig").exists() and \
            not os.access("/boot", os.R_OK | os.X_OK):
        return "GRUB"
    return ""


def detect() -> SystemInfo:
    s = SystemInfo()
    rel = _os_release()
    s.os_name = rel.get("PRETTY_NAME") or rel.get("NAME") or "Linux"
    s.os_id = rel.get("ID", "")
    like = (rel.get("ID_LIKE", "") + " " + s.os_id).split()
    s.arch_family = "arch" in like or Path("/etc/arch-release").exists()
    s.systemd = (Path("/run/systemd/system").is_dir() or Path("/usr/lib/systemd/systemd").exists()) \
        and not os.environ.get("PLUNDERGEAR_FAKE_NOSYSTEMD")

    s.desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    s.is_kde = "KDE" in s.desktop.upper().split(":")
    m = re.search(r"(\d+\.\d+(\.\d+)?)", _run(["plasmashell", "--version"]))
    s.plasma_version = m.group(1) if m else ""
    s.session = os.environ.get("XDG_SESSION_TYPE", "") or ("wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11")
    s.kernel = os.uname().release

    cpuinfo = _read("/proc/cpuinfo")
    m = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.M)
    s.cpu = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    s.cpu_threads = os.cpu_count() or 0
    s.gpus = _gpus()
    s.gpu_driver = _gpu_driver(s.gpus)
    m = re.search(r"^MemTotal:\s*(\d+) kB", _read("/proc/meminfo"), re.M)
    s.ram_bytes = int(m.group(1)) * 1024 if m else 0
    s.disks = _disks()
    s.aur_helper = next((h for h in ("paru", "yay") if shutil.which(h)), "")
    s.flatpak = bool(shutil.which("flatpak"))
    s.bootloader = _bootloader()
    s.snapshots = next((t for t in ("snapper", "timeshift") if shutil.which(t)), "")
    s.root_fs = _run(["findmnt", "-n", "-o", "FSTYPE", "/"]).strip()
    return s


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") or size >= 100 else f"{size:.1f} {unit}"
        size /= 1000
    return f"{n} B"
