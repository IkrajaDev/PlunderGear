# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Holds (drives): what is on each drive, and a plan of changes to it.

Read without root: lsblk (layout, file systems, mount points), /etc/fstab and /etc/crypttab
(what mounts at every start), UDisks2 over D-Bus (SMART health). Changes are collected as a
Plan of Ops - the page shows the drive as it will be after them - and only Apply hands the
plan to the root helper (holds_root.py), which runs them in order and stops at the first
failure. Mount now / unmount / unlock / lock / power off go through UDisks2 at once
(no root, polkit asks if it has to).
"""

import copy
import json
import os
import re
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from plundergear import i18n

MiB = 1024 * 1024
GiB = 1024 * MiB

# Mount points that make a partition part of the running system: it is only shown, never changed.
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/efi", "/home", "/usr", "/var", "/var/log", "/var/cache",
                 "/opt", "/srv", "/root", "[SWAP]")

# The file systems the app can make, in the order of the picker, with plain-words help.
FILESYSTEMS = [
    ("btrfs", "Btrfs", "Linux: games and everyday files. Compression, snapshots."),
    ("ext4", "ext4", "Linux: the classic, very safe choice."),
    ("xfs", "XFS", "Linux: big files. Can grow, but never shrink."),
    ("ntfs", "NTFS", "Shared with Windows. Not for Proton games - they break on it."),
    ("exfat", "exFAT", "USB sticks and cards: works on Windows, macOS, cameras."),
    ("vfat", "FAT32", "Small USB sticks, old devices. Files up to 4 GB."),
    ("swap", "Swap", "Extra memory on the drive."),
    ("", "Unformatted", "Leave it empty."),
]
FS_NAME = {k: n for k, n, _t in FILESYSTEMS}
FS_NAME.update({"crypto_LUKS": "Encrypted", "ntfs3": "NTFS", "ext3": "ext3", "ext2": "ext2", "LVM2_member": "LVM",
                "linux_raid_member": "RAID", "iso9660": "ISO image", "zfs_member": "ZFS", "f2fs": "F2FS"})
# colour of each file system on the bar and the dot (KPM-like, in PlunderGear's tones)
FS_COLOUR = {"btrfs": "#5aa9e6", "ext4": "#4fc39a", "ext3": "#4fc39a", "ext2": "#4fc39a", "xfs": "#b48ce6",
             "ntfs": "#e6a85a", "ntfs3": "#e6a85a", "exfat": "#e6d35a", "vfat": "#d9a0d9", "swap": "#e66a6a",
             "crypto_LUKS": "#9aa6b2", "": "#6b7f7c"}
# what each file system can do (resize: grow / shrink; label: change the name)
# FAT32 / exFAT: no tool resizes them reliably (fatresize refuses volumes mkfs.fat makes) - move only
GROWS = {"btrfs", "ext4", "ext3", "ext2", "xfs", "ntfs", "swap", ""}
SHRINKS = {"btrfs", "ext4", "ext3", "ext2", "ntfs", "swap", ""}
LABEL_MAX = {"vfat": 11, "exfat": 15, "ntfs": 128, "ext4": 16, "ext3": 16, "ext2": 16, "xfs": 12, "btrfs": 255,
             "swap": 16, "crypto_LUKS": 48}
# packages the root side needs per file system (installed before Apply when missing)
FS_PACKAGES = {"ntfs": ("ntfsprogs", "mkntfs"), "exfat": ("exfatprogs", "mkfs.exfat"),
               "vfat": ("dosfstools", "mkfs.fat"), "xfs": ("xfsprogs", "mkfs.xfs"),
               "btrfs": ("btrfs-progs", "mkfs.btrfs"), "ext4": ("e2fsprogs", "mkfs.ext4"),
               "crypto_LUKS": ("cryptsetup", "cryptsetup")}


def human(n: Optional[int]) -> str:
    """Sizes the one way everywhere in PlunderGear: decimal GB / MB / TB, as on the drive's box."""
    if n is None:
        return "—"
    for unit, size in (("TB", 1000 ** 4), ("GB", 1000 ** 3), ("MB", 1000 ** 2), ("KB", 1000)):
        if n >= size:
            v = n / size
            return f"{v:.2f} {unit}" if v < 10 else (f"{v:.1f} {unit}" if v < 100 else f"{v:.0f} {unit}")
    return f"{n} B"


gib = human     # old name (sizes used to be GiB here)


@dataclass
class Part:
    key: str                      # the device path, or "new:N" for one the plan makes
    path: str
    number: Optional[int]
    start: int                    # bytes from the drive's start
    size: int
    fstype: str = ""
    label: str = ""
    uuid: str = ""
    partuuid: str = ""
    partlabel: str = ""
    mounts: List[str] = field(default_factory=list)
    used: Optional[int] = None
    system: bool = False          # part of the running system: only shown
    busy: str = ""                # why it can't be changed (LVM / RAID member ...)
    # encrypted (LUKS): unlocked = its open mapper; inner = what is inside when unlocked
    mapper: str = ""
    inner_fstype: str = ""
    inner_label: str = ""
    inner_uuid: str = ""
    at_start: str = ""            # mount point from /etc/fstab
    at_start_crypt: str = ""      # crypttab name, when it unlocks at start
    on_click: bool = False        # encrypted with a password: opened + mounted when clicked (not at start)
    new: bool = False             # made by the plan
    changed: str = ""             # what the plan does to it (shown on the row)

    @property
    def end(self) -> int:
        return self.start + self.size

    @property
    def encrypted(self) -> bool:
        return self.fstype == "crypto_LUKS"

    @property
    def unlocked(self) -> bool:
        return bool(self.mapper)

    @property
    def shown_fs(self) -> str:
        """The file system people care about: the one inside an unlocked encrypted part."""
        return self.inner_fstype if self.encrypted and self.inner_fstype else self.fstype

    @property
    def shown_label(self) -> str:
        name = self.inner_label if self.encrypted and self.inner_label else (self.label or self.partlabel)
        i18n.keep(name)                                 # the user's own name: "Games" is never translated
        return i18n.Raw(name)

    @property
    def mounted(self) -> bool:
        return bool(self.mounts)


MIN_GAP = 16 * 1024 * 1024    # smaller gaps hold no useful partition


@dataclass
class Free:
    start: int
    size: int

    @property
    def end(self) -> int:
        return self.start + self.size


@dataclass
class Disk:
    path: str
    name: str
    model: str
    size: int
    kind: str                     # nvme / ssd / hdd / usb / sd / disk
    removable: bool
    pttype: str                   # gpt / dos / "" (none)
    logsec: int
    serial: str = ""
    parts: List[Part] = field(default_factory=list)
    whole_fs: Optional[Part] = None   # a file system right on the drive, no partition table (USB sticks)
    health: Dict = field(default_factory=dict)
    changed: bool = False
    stick: bool = False           # a USB stick / drive or memory card (a hot-plug SATA / NVMe bay is not one)

    @property
    def system(self) -> bool:
        return any(p.system for p in self.parts) or bool(self.whole_fs and self.whole_fs.system)

    def usable(self) -> Tuple[int, int]:
        """First and last+1 byte partitions may use (GPT keeps its backup copy at the end)."""
        first = MiB
        last = self.size - (33 * self.logsec if self.pttype == "gpt" else 0)
        return first, (last // MiB) * MiB

    def layout(self) -> List[object]:
        """Parts and the free gaps between them. Gaps under MIN_GAP are alignment, not free space (Manjaro's
        installer leaves 1 MiB before the first partition: offering 'New partition' for it is only noise)."""
        out: List[object] = []
        if self.whole_fs is not None:
            return [self.whole_fs]
        if not self.pttype:
            return []
        first, last = self.usable()
        pos = first
        for p in sorted(self.parts, key=lambda p: p.start):
            if p.start - pos >= MIN_GAP:
                out.append(Free(_up(pos), _down(p.start) - _up(pos)))
            out.append(p)
            pos = max(pos, p.end)
        if last - pos >= MIN_GAP:
            out.append(Free(_up(pos), last - _up(pos)))
        return [s for s in out if not isinstance(s, Free) or s.size >= MIN_GAP]

    def part(self, key: str) -> Optional[Part]:
        if self.whole_fs is not None and self.whole_fs.key == key:
            return self.whole_fs
        return next((p for p in self.parts if p.key == key), None)

    def room(self, p: Part) -> Tuple[int, int]:
        """Where a part could reach if it moved / grew: from the end of the one before it to the start of
        the one after it."""
        first, last = self.usable()
        lo, hi = first, last
        for q in self.parts:
            if q is p:
                continue
            if q.end <= p.start:
                lo = max(lo, _up(q.end))
            elif q.start >= p.end:
                hi = min(hi, _down(q.start))
        return lo, hi


def _up(n: int) -> int:
    return (n + MiB - 1) // MiB * MiB


def _down(n: int) -> int:
    return n // MiB * MiB


# --- reading ------------------------------------------------------------------------------------

_LSBLK_COLS = ("NAME,PATH,TYPE,SIZE,FSTYPE,LABEL,UUID,PARTLABEL,PARTUUID,PARTN,START,MOUNTPOINTS,FSUSED,"
               "MODEL,SERIAL,ROTA,RM,TRAN,PTTYPE,RO,HOTPLUG,LOG-SEC")


def _fstab(path="/etc/fstab") -> List[Tuple[str, str, str, str]]:
    out = []
    try:
        with open(path) as f:
            for line in f:
                line = line.split("#", 1)[0].split()
                if len(line) >= 2:
                    out.append((line[0], line[1], line[2] if len(line) > 2 else "",
                                line[3] if len(line) > 3 else ""))
    except OSError:
        pass
    return out


def _crypttab() -> List[Tuple[str, str]]:
    out = []
    try:
        with open("/etc/crypttab") as f:
            for line in f:
                line = line.split("#", 1)[0].split()
                if len(line) >= 2:
                    out.append((line[0], line[1]))
    except OSError:
        pass
    return out


def _spec_matches(spec: str, p: Part, inner: bool = False) -> bool:
    uuid = p.inner_uuid if inner else p.uuid
    if spec.startswith("UUID="):
        return bool(uuid) and spec[5:].lower() == uuid.lower()
    if spec.startswith("PARTUUID="):
        return not inner and bool(p.partuuid) and spec[9:].lower() == p.partuuid.lower()
    if spec.startswith("LABEL="):
        return spec[6:].strip('"') == (p.inner_label if inner else p.label) and bool(spec[6:])
    if spec.startswith("PARTLABEL="):
        return not inner and bool(p.partlabel) and spec[10:].strip('"') == p.partlabel
    if spec.startswith("/dev/"):
        mine = p.mapper if inner else p.path
        return bool(mine) and (spec == mine or (spec.startswith("/dev/disk/") and
                                                os.path.realpath(spec) == os.path.realpath(mine)))
    return False


def _kind(dev: dict) -> str:
    tran = (dev.get("tran") or "").lower()
    name = dev.get("name") or ""
    if tran == "usb":
        return "usb"
    if name.startswith("mmcblk"):
        return "sd"
    if tran == "nvme" or name.startswith("nvme"):
        return "nvme"
    return "hdd" if dev.get("rota") else "ssd"


def _mounts(dev: dict) -> List[str]:
    return [m for m in (dev.get("mountpoints") or []) if m]


def _all_mounts(dev: dict) -> List[str]:
    """dev's mount points and those of everything built on it (LVM inside LUKS: the root sits two levels up)."""
    out = _mounts(dev)
    for k in dev.get("children") or []:
        out += _all_mounts(k)
    return out


def read_disks() -> List[Disk]:
    try:
        out = subprocess.run(["lsblk", "-J", "-b", "-o", _LSBLK_COLS], capture_output=True, text=True,
                             timeout=20).stdout
        tree = json.loads(out).get("blockdevices") or []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    fstab = _fstab()
    crypttab = _crypttab()
    disks = []
    for d in tree:
        if d.get("type") != "disk" or (d.get("name") or "").startswith(("zram", "loop", "sr", "fd")):
            continue
        if int(d.get("size") or 0) == 0:            # empty card reader slot
            continue
        logsec = int(d.get("log-sec") or 512)
        disk = Disk(path=d["path"], name=d["name"], model=(d.get("model") or "").strip() or d["name"],
                    size=int(d["size"]), kind=_kind(d), removable=bool(d.get("rm") or d.get("hotplug")),
                    pttype=d.get("pttype") or "", logsec=logsec, serial=(d.get("serial") or "").strip())
        disk.stick = disk.kind in ("usb", "sd") or bool(d.get("rm"))
        children = [c for c in (d.get("children") or []) if c.get("type") == "part"]
        if not disk.pttype and not children and (d.get("fstype") or _mounts(d)):
            disk.whole_fs = _part(d, 0, int(d["size"]))
            disk.whole_fs.number = None
        for c in children:
            start = int(c.get("start") or 0) * 512          # lsblk START is in 512-byte units
            disk.parts.append(_part(c, start, int(c.get("size") or 0)))
        for p in disk.parts + ([disk.whole_fs] if disk.whole_fs else []):
            for spec, mnt, _t, _o in fstab:
                if _spec_matches(spec, p) or (p.encrypted and _spec_matches(spec, p, inner=True)):
                    p.at_start = mnt
            if p.encrypted and p.uuid:
                for spec, mnt, _t, opts in fstab:
                    if f"x-plundergear-luks={p.uuid.lower()}" in opts.lower().split(","):
                        p.at_start = mnt
                        p.at_start_crypt = spec.rsplit("/", 1)[-1]
                        p.on_click = "noauto" in opts.split(",")
            if p.encrypted:
                for name, spec in crypttab:
                    if _spec_matches(spec, p):
                        p.at_start_crypt = name
                        if not p.at_start:
                            p.at_start = next((m for s, m, _t, _o in fstab if s == f"/dev/mapper/{name}"), "")
        disks.append(disk)
    # a Btrfs over several drives: lsblk shows the mount on one of them only - the others are the same file
    # system, so the running system's too when that one is
    sys_btrfs = {p.uuid for d in disks for p in d.parts + ([d.whole_fs] if d.whole_fs else [])
                 if p.system and p.fstype == "btrfs" and p.uuid}
    for d in disks:
        for p in d.parts + ([d.whole_fs] if d.whole_fs else []):
            if p.fstype == "btrfs" and p.uuid in sys_btrfs:
                p.system = True
    return disks


def _part(c: dict, start: int, size: int) -> Part:
    p = Part(key=c["path"], path=c["path"], number=c.get("partn"), start=start, size=size,
             fstype=c.get("fstype") or "", label=c.get("label") or "", uuid=c.get("uuid") or "",
             partuuid=c.get("partuuid") or "", partlabel=c.get("partlabel") or "", mounts=_mounts(c),
             used=int(c["fsused"]) if c.get("fsused") else None)
    for k in c.get("children") or []:
        if k.get("type") == "crypt":
            p.mapper = k.get("path") or ""
            p.inner_fstype = k.get("fstype") or ""
            p.inner_label = k.get("label") or ""
            p.inner_uuid = k.get("uuid") or ""
            p.mounts = _mounts(k)
            if any(g.get("type") in ("lvm", "md") or str(g.get("type", "")).startswith("raid")
                   for g in k.get("children") or []):
                p.busy = "Holds an LVM / RAID set inside - change it with its own tools."
                p.mounts += [m for g in k.get("children") or [] for m in _all_mounts(g)]
            p.used = int(k["fsused"]) if k.get("fsused") else None
        elif k.get("type") in ("lvm", "raid0", "raid1", "raid5", "raid6", "raid10", "md"):
            p.busy = "Part of an LVM / RAID set - change it with its own tools."
            p.mounts += _all_mounts(k)
    if any(m in SYSTEM_MOUNTS or m.startswith(("/boot", "/usr", "/var")) for m in p.mounts):
        p.system = True
    if p.fstype in ("LVM2_member", "linux_raid_member", "zfs_member") and not p.busy:
        p.busy = "Part of an LVM / RAID / ZFS set - change it with its own tools."
    return p


# --- health (UDisks2, no root) -------------------------------------------------------------------

# the drive's own counters (moved, waiting sectors) as Bad sectors just read them (smartctl, as root), with when:
# UDisks2 reads SMART only every 10 minutes, so after a fix the drive's card still said "5 waiting" (friend's
# WD drive 12-17). Used until UDisks2 has read it again itself.
FRESH: Dict[str, Tuple[float, int, int]] = {}
HEALTH_HOOKS: List = []         # called (on the window's thread) when a drive's counters changed: pages read again


def nvme_ctrl(name: str) -> str:
    """The controller of an NVMe drive ("nvme1n1" -> "nvme1"). The two numbers can differ (several controllers
    start in any order), so the kernel's own link is asked first."""
    m = re.fullmatch(r"nvme\d+", os.path.basename(os.path.realpath(f"/sys/block/{name}/device")))
    return m.group(0) if m else re.sub(r"n\d+$", "", name)


def _find_drive(objects: Dict, blk: Dict, path: str, serial: str = "") -> str:
    """The UDisks2 drive object of a block device. Its own link can be empty ("/") though the drive is there: when
    the system's device service restarts during an update, UDisks2 loses the link until it is started again (user
    12-20: "no SMART" on both NVMe drives) - then the drive is found by its serial number."""
    drive = blk.get("Drive", "/")
    if drive in objects and drive != "/":
        return drive
    if not serial:
        try:
            serial = open(f"/sys/block/{os.path.basename(path)}/device/serial").read().strip()
        except OSError:
            return "/"
    if serial:
        same = [o for o, i in objects.items()
                if (i.get("org.freedesktop.UDisks2.Drive") or {}).get("Serial", "").strip() == serial]
        if len(same) == 1:
            return same[0]
    return "/"


def _drive_object(bus, path: str) -> Tuple[str, Dict]:
    from gi.repository import Gio
    objects = bus.call_sync("org.freedesktop.UDisks2", "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager",
                            "GetManagedObjects", None, None, Gio.DBusCallFlags.NONE, 8000, None).unpack()[0]
    for _p, ifaces in objects.items():
        blk = ifaces.get("org.freedesktop.UDisks2.Block")
        if blk and bytes(blk.get("Device", b"")).rstrip(b"\0").decode(errors="replace") == path:
            drive = _find_drive(objects, blk, path)
            return drive, objects.get(drive, {})
    return "/", {}


def smart_update(path: str) -> bool:
    """Asks UDisks2 to read the drive's SMART now (a local user may, no password) - worker thread."""
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        drive, ifs = _drive_object(bus, path)
        for iface in ("org.freedesktop.UDisks2.Drive.Ata", "org.freedesktop.UDisks2.NVMe.Controller"):
            if iface in ifs:
                bus.call_sync("org.freedesktop.UDisks2", drive, iface, "SmartUpdate", GLib.Variant("(a{sv})", ({},)),
                              None, Gio.DBusCallFlags.NONE, 30000, None)
                return True
    except Exception:
        pass
    return False


def counters_read(path: str, realloc: int, pending: int):
    """Bad sectors read the drive's counters (window's thread): kept for the cards, UDisks2 asked to read them
    too, and the pages that show drives read again."""
    import time
    FRESH[path] = (time.time(), realloc, pending)

    def work():
        smart_update(path)
        from gi.repository import GLib
        for hook in list(HEALTH_HOOKS):
            GLib.idle_add(hook)
    threading.Thread(target=work, daemon=True).start()

def _sata_own(port: str) -> float:
    """The fastest SATA speed the drive on that port knows (its identify data, word 76), 0 = not known."""
    try:
        words = open(f"/sys/class/ata_device/dev{port}.0/id").read().split()
        cap = int(words[76], 16)
    except (OSError, ValueError, IndexError):
        return 0.0
    return 0.0 if cap in (0, 0xffff) else 6.0 if cap & 8 else 3.0 if cap & 4 else 1.5 if cap & 2 else 0.0


def link_speed(disk: "Disk") -> Dict:
    """How the drive is connected: {"now": "SATA 6 Gb/s", "best": "...", "slow": bool, "why": str} or {}.
    SATA: the link's speed against what the port can do; NVMe: PCIe speed and lanes against the drive's own."""
    name = disk.name
    try:
        real = os.path.realpath(f"/sys/block/{name}/device")
        if name.startswith("nvme"):
            base = real
            for _ in range(4):                       # .../nvme0 -> the PCI device holding the link files
                if os.path.exists(os.path.join(base, "current_link_speed")):
                    break
                base = os.path.dirname(base)
            rd = lambda f: open(os.path.join(base, f)).read().strip()   # noqa: E731
            cs, cw, ms, mw = rd("current_link_speed"), rd("current_link_width"), rd("max_link_speed"), rd("max_link_width")
            gen = {"2.5": "1.0", "5.0": "2.0", "8.0": "3.0", "16.0": "4.0", "32.0": "5.0", "64.0": "6.0"}
            g = lambda v: gen.get(v.split()[0], v.split()[0])            # noqa: E731
            now, best = f"PCIe {g(cs)} x{cw}", f"PCIe {g(ms)} x{mw}"
            slow = int(cw or 0) < int(mw or 0) or float(cs.split()[0]) < float(ms.split()[0])
            return {"now": now, "best": best, "slow": slow}
        m = re.search(r"/ata(\d+)/", real)
        if not m:
            return {}
        link = f"/sys/class/ata_link/link{m.group(1)}"
        spd = open(f"{link}/sata_spd").read().strip()             # "6.0 Gbps" / "<unknown>"
        cap = open(f"{link}/hw_sata_spd_limit").read().strip() if os.path.exists(f"{link}/hw_sata_spd_limit") else ""
        if not spd[:1].isdigit():
            return {}
        f = lambda v: f"SATA {v:g} Gb/s"             # noqa: E731
        now, port = float(spd.split()[0]), float(cap.split()[0]) if cap[:1].isdigit() else 0.0
        own = _sata_own(m.group(1))                  # what the drive itself can do: an old one isn't "slowed down"
        best = own or port
        return {"now": f(now), "best": f(best) if best else "", "slow": bool(best) and now < best}
    except (OSError, ValueError):
        return {}


def read_health(disks: List[Disk]) -> None:
    """SMART values for each drive, from UDisks2 (it polls them itself). Fills disk.health with
    ok (True / False / None), temp (°C), hours, wear (% used, NVMe), bad (bad sectors / media errors),
    spare (% left, NVMe), written (bytes, NVMe), note (one plain sentence)."""
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        res = bus.call_sync("org.freedesktop.UDisks2", "/org/freedesktop/UDisks2",
                            "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None, None,
                            Gio.DBusCallFlags.NONE, 8000, None)
        objects = res.unpack()[0]
    except Exception:
        return
    by_dev = {}
    for path, ifaces in objects.items():
        blk = ifaces.get("org.freedesktop.UDisks2.Block")
        if blk:
            dev = bytes(blk.get("Device", b"")).rstrip(b"\0").decode(errors="replace")
            by_dev[dev] = blk
    for disk in disks:
        if disk.path not in by_dev:
            continue
        drive = _find_drive(objects, by_dev[disk.path], disk.path, disk.serial)
        if drive == "/":
            # a real drive the disk service doesn't know (VM drives have no serial): not "no SMART"
            disk.health = {"ok": None, "lost": bool(disk.serial) and disk.kind in ("nvme", "ssd", "hdd")}
            continue
        ifs = objects[drive]
        h: Dict = {}
        nvme = ifs.get("org.freedesktop.UDisks2.NVMe.Controller")
        ata = ifs.get("org.freedesktop.UDisks2.Drive.Ata")
        if nvme:
            t = nvme.get("SmartTemperature") or 0
            h["temp"] = int(t) - 273 if t else None
            h["hours"] = nvme.get("SmartPowerOnHours")
            warn = nvme.get("SmartCriticalWarning") or []
            try:
                attrs = bus.call_sync("org.freedesktop.UDisks2", drive, "org.freedesktop.UDisks2.NVMe.Controller",
                                      "SmartGetAttributes", GLib.Variant("(a{sv})", ({},)),
                                      None, Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
            except Exception:
                attrs = {}
            h["wear"] = attrs.get("percent_used")
            h["spare"] = attrs.get("avail_spare")
            h["bad"] = attrs.get("media_errors")
            h["written"] = attrs.get("total_data_written")
            h["read"] = attrs.get("total_data_read")
            h["cycles"] = attrs.get("power_cycles")
            h["unsafe"] = attrs.get("unsafe_shutdowns")
            h["failing"] = bool(warn)
            h["ok"] = not warn and not h.get("bad") and (h.get("wear") or 0) < 90
            if not nvme.get("SmartUpdated") and not attrs:       # never read: nothing is known, not "all fine"
                h = {"ok": None}
            if warn:
                h["note"] = "The drive itself reports a problem: " + ", ".join(warn) + ". Back up what's on it."
            elif h.get("bad"):
                h["note"] = f"{h['bad']} read/write errors so far. Back up what's on it."
            elif (h.get("wear") or 0) >= 90:
                h["note"] = "Nearly worn out. Back up what's on it and plan a new drive."
        elif ata and ata.get("SmartSupported") and ata.get("SmartEnabled") and ata.get("SmartUpdated"):
            # UDisks2 gives -1 for "not known" (and SmartUpdated 0 = never read): never count that as bad
            t = ata.get("SmartTemperature") or 0
            h["temp"] = round(t - 273.15) if t > 0 else None
            secs = ata.get("SmartPowerOnSeconds") or 0
            h["hours"] = secs // 3600 if secs > 0 else None
            bad = ata.get("SmartNumBadSectors")
            h["bad"] = bad if isinstance(bad, int) and bad > 0 else None
            failing = ata.get("SmartFailing") or (ata.get("SmartNumAttributesFailing") or 0) > 0
            h["failing"] = bool(failing)
            try:        # the drive's own counters: written (LBAs), power cycles, moved / waiting sectors
                rows = bus.call_sync("org.freedesktop.UDisks2", drive, "org.freedesktop.UDisks2.Drive.Ata",
                                     "SmartGetAttributes", GLib.Variant("(a{sv})", ({},)),
                                     None, Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
                by_id = {r[0]: r for r in rows}
                if 241 in by_id and by_id[241][6] > 0:
                    h["written"] = int(by_id[241][6]) * 512
                if 242 in by_id and by_id[242][6] > 0:
                    h["read"] = int(by_id[242][6]) * 512
                if 12 in by_id:
                    h["cycles"] = int(by_id[12][6])
                if 5 in by_id:
                    h["realloc"] = int(by_id[5][6])
                if 197 in by_id:
                    h["pending"] = int(by_id[197][6])
                if 199 in by_id:                     # transfer (UDMA CRC) errors: the cable / port, not the drive
                    h["crc"] = int(by_id[199][6])
                if 193 in by_id:                     # head load / unload cycles (HDD parking)
                    h["parks"] = int(by_id[193][6])
            except Exception:
                pass
            fresh = FRESH.get(disk.path)
            if fresh and fresh[0] > (ata.get("SmartUpdated") or 0):    # newer than what UDisks2 has
                h["realloc"], h["pending"] = fresh[1], fresh[2]
                h["bad"] = (fresh[1] + fresh[2]) or None
            h["ok"] = not failing and not h.get("bad")
            if failing:
                h["note"] = "The drive says it is failing. Copy what's on it now."
            elif h.get("pending"):
                h["note"] = (f"{h['pending']} sectors can't be read - Bad sectors can fix them. Back up what's on "
                             "it.")
            elif h.get("bad") and h.get("realloc") and h.get("realloc") >= h["bad"]:
                h["note"] = (f"The drive already swapped {h['realloc']} bad sectors for spares - nothing to fix. "
                             "If the number grows, plan a new drive.")
            elif h.get("bad"):
                h["note"] = f"{h['bad']} bad sectors. Back up what's on it."
        else:
            h["ok"] = None
        disk.health = h


# --- the plan ---------------------------------------------------------------------------------

@dataclass
class Op:
    kind: str          # table / create / delete / format / resize / label / mount / check
    disk: str          # the drive's path
    target: str = ""   # a part's key (path or new:N)
    params: Dict = field(default_factory=dict)
    text: str = ""     # what it does, in plain words (the pending list)
    loses: str = ""    # non-empty: what data this one wipes (said in red at Apply)


class Plan:
    """The changes waiting for Apply. The page asks preview() for the drives as they will be."""

    def __init__(self):
        self.ops: List[Op] = []
        self._new = 0

    def new_key(self) -> str:
        self._new += 1
        return f"new:{self._new}"

    def add(self, op: Op):
        self.ops.append(op)

    def undo(self):
        if self.ops:
            self.ops.pop()

    def clear(self):
        self.ops = []

    def preview(self, disks: List[Disk]) -> List[Disk]:
        out = copy.deepcopy(disks)
        by = {d.path: d for d in out}
        for op in self.ops:
            d = by.get(op.disk)
            if d is not None:
                apply_op(d, op)
        return out

    def needs(self) -> List[str]:
        """Packages the root side will need for this plan, by file system."""
        fss = set()
        for op in self.ops:
            fs = op.params.get("fs") or op.params.get("fstype") or ""
            if fs:
                fss.add(fs)
            if op.params.get("encrypt") or op.params.get("luks"):
                fss.add("crypto_LUKS")
        pkgs = []
        for fs in fss:
            pkg, tool = FS_PACKAGES.get(fs, ("", ""))
            if pkg and not _which(tool):
                pkgs.append(pkg)
        return sorted(set(pkgs))


def _which(tool: str) -> bool:
    return any(os.access(os.path.join(d, tool), os.X_OK) for d in ("/usr/bin", "/usr/sbin", "/bin", "/sbin"))


def apply_op(d: Disk, op: Op) -> None:
    """One op on a (copied) drive, so the page shows what Apply will leave."""
    d.changed = True
    if op.kind == "table":
        d.pttype = op.params.get("pttype", "gpt")
        d.parts = []
        d.whole_fs = None
        return
    if op.kind == "image":
        pr = op.params
        d.pttype = ""
        d.parts = []
        d.whole_fs = Part(key="new:image", path="New", number=None, start=0, size=int(pr["size"]),
                          fstype="iso9660", label=pr.get("label") or "Boot stick", new=True, changed="new")
        return
    if op.kind == "create":
        pr = op.params
        p = Part(key=op.target, path="New", number=None, start=pr["start"], size=pr["size"],
                 fstype="crypto_LUKS" if pr.get("encrypt") else pr.get("fs", ""), label=pr.get("label", ""),
                 new=True, changed="new")
        if pr.get("encrypt"):
            p.inner_fstype, p.inner_label = pr.get("fs", ""), pr.get("label", "")
            p.mapper = "(new)"
        p.at_start = pr.get("mountpoint", "")
        p.on_click = bool(pr.get("encrypt")) and pr.get("unlock") != "key"
        d.parts.append(p)
        return
    p = d.part(op.target)
    if p is None:
        return
    if op.kind == "delete":
        d.parts = [q for q in d.parts if q is not p]
        if d.whole_fs is p:
            d.whole_fs = None
    elif op.kind == "format":
        pr = op.params
        p.fstype = "crypto_LUKS" if pr.get("encrypt") else pr.get("fs", "")
        p.label = pr.get("label", "")
        p.inner_fstype = pr.get("fs", "") if pr.get("encrypt") else ""
        p.inner_label = pr.get("label", "") if pr.get("encrypt") else ""
        p.mapper = "(new)" if pr.get("encrypt") else ""
        p.used, p.mounts, p.uuid, p.at_start = None, [], "", pr.get("mountpoint", "")
        p.on_click = bool(pr.get("encrypt")) and pr.get("unlock") != "key"
        p.changed = "format"
    elif op.kind == "resize":
        p.start, p.size = op.params["start"], op.params["size"]
        if p.used is not None:
            p.used = min(p.used, p.size)
        p.changed = p.changed or "resize"
    elif op.kind == "label":
        if p.encrypted and p.inner_fstype:
            p.inner_label = op.params["label"]
        else:
            p.label = op.params["label"]
        p.changed = p.changed or "label"
    elif op.kind == "mount":
        p.at_start = op.params.get("mountpoint", "")
        p.on_click = p.encrypted and op.params.get("unlock") != "key"
        p.changed = p.changed or "mount"


def plan_file(plan: Plan, disks: List[Disk], uid: int, gid: int) -> str:
    """The plan as the root side reads it: every real target with what it must still look like (start,
    size, the drive's serial) - a USB stick swapped meanwhile then stops it instead of hitting another
    drive. Written to the user's runtime dir, mode 600; the root side deletes it after reading."""
    by = {d.path: d for d in disks}
    ops = []
    for op in plan.ops:
        d = by.get(op.disk)
        o = {"kind": op.kind, "disk": op.disk, "target": op.target, "params": op.params}
        if d is not None:
            o["disk_size"] = d.size
            o["disk_serial"] = d.serial
            p = d.part(op.target) if op.target and not op.target.startswith("new:") else None
            if p is not None:
                o["expect"] = {"start": p.start, "size": p.size, "fstype": p.fstype, "uuid": p.uuid}
        ops.append(o)
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    fd_path = os.path.join(run, f"plundergear-holds-{os.getpid()}-{threading.get_ident() % 100000}.json")
    fd = os.open(fd_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"uid": uid, "gid": gid, "ops": ops}, f)
    return fd_path


# --- at once (UDisks2 through udisksctl; polkit asks when it must) ---------------------------------

def _udisks(args: List[str], stdin: Optional[str] = None) -> Tuple[bool, str]:
    try:
        r = subprocess.run(["udisksctl"] + args, input=stdin, capture_output=True, text=True, timeout=120,
                           env={**os.environ, "LC_ALL": "C.UTF-8"})
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    msg = (r.stdout + r.stderr).strip()
    if r.returncode != 0:
        # "Error mounting /dev/sdb1: GDBus.Error:org.freedesktop.UDisks2.Error.Failed: ..." -> the last part
        msg = msg.splitlines()[-1] if msg else "It did not work."
        msg = msg.split(": ", 2)[-1] if "GDBus.Error" in msg else msg
    return r.returncode == 0, msg


def mount_now(p: Part) -> Tuple[bool, str]:
    return _udisks(["mount", "-b", p.mapper if p.encrypted else p.path])


def unmount_now(p: Part) -> Tuple[bool, str]:
    ok, msg = _udisks(["unmount", "-b", p.mapper if p.encrypted else p.path])
    if not ok and "target is busy" in msg.lower():
        msg = "A program is still using it (an open file, or a terminal in that folder)."
    return ok, msg


def unlock_now(p: Part, passphrase: str) -> Tuple[bool, str]:
    ok, msg = _udisks(["unlock", "-b", p.path, "--key-file", "/dev/stdin"], stdin=passphrase)
    if not ok and ("passphrase" in msg.lower() or "no key available" in msg.lower()):
        msg = "Wrong password."
    return ok, msg


_ASKS_OWN: Optional[bool] = None


def asks_own_password() -> bool:
    """True when opening a drive inside the computer asks the user's own password (polkit), checked once
    without asking anything (pkcheck without interaction)."""
    global _ASKS_OWN
    if _ASKS_OWN is None:
        try:
            r = subprocess.run(["pkcheck", "--action-id", "org.freedesktop.udisks2.filesystem-mount-system",
                                "--process", str(os.getpid())], capture_output=True, timeout=10)
            _ASKS_OWN = r.returncode != 0
        except (OSError, subprocess.SubprocessError):
            _ASKS_OWN = False
    return _ASKS_OWN


def forget_password_check():
    global _ASKS_OWN
    _ASKS_OWN = None


def unlock_and_mount(p: Part, passphrase: str) -> Tuple[bool, str]:
    """Unlock, then mount what is inside (at its own folder when it has one in fstab)."""
    ok, msg = unlock_now(p, passphrase)
    if not ok:
        return ok, msg
    # "Unlocked /dev/nvme1n1p3 as /dev/dm-0."
    m = re.search(r" as (/dev/\S+?)\.?$", msg.strip())
    inner = m.group(1) if m else ""
    if not inner:
        return ok, msg
    return _udisks(["mount", "-b", inner])


def lock_now(p: Part) -> Tuple[bool, str]:
    if p.mounted:
        ok, msg = unmount_now(p)
        if not ok:
            return ok, msg
    return _udisks(["lock", "-b", p.path])


def power_off(d: Disk) -> Tuple[bool, str]:
    """Safely remove: every part unmounted, then the drive powered down."""
    for p in d.parts + ([d.whole_fs] if d.whole_fs else []):
        if p.mounted:
            ok, msg = unmount_now(p)
            if not ok:
                return ok, msg
        if p.unlocked:
            _udisks(["lock", "-b", p.path])
    return _udisks(["power-off", "-b", d.path])


# --- boot stick: the picture -------------------------------------------------------------------------

@dataclass
class Image:
    path: str
    size: int
    name: str
    usb_ready: bool        # a "hybrid" picture: starts a computer when copied onto a stick as it is
    label: str             # the ISO's own name (volume id), e.g. EOS_202608
    sum_file: str = ""     # a checksum file next to it (from the same download page)


def find_images() -> List[str]:
    """ISO / IMG pictures in Downloads (and the home folder), newest first."""
    out = []
    for d in dict.fromkeys((downloads_dir(), os.path.expanduser("~/Downloads"), os.path.expanduser("~"))):
        try:
            for n in os.listdir(d):
                p = os.path.join(d, n)
                if n.lower().endswith((".iso", ".img")) and os.path.isfile(p) and p not in out:
                    out.append(p)
        except OSError:
            pass
    return sorted(out, key=lambda p: os.path.getmtime(p), reverse=True)


def read_image(path: str) -> Optional[Image]:
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(512)
            f.seek(0x8000)
            pvd = f.read(2048)
    except OSError:
        return None
    usb_ready = len(head) == 512 and head[510:512] == b"\x55\xaa"
    label = ""
    if pvd[1:6] == b"CD001":
        label = pvd[40:72].replace(b"\0", b" ").decode("ascii", "replace").strip()
    base = os.path.basename(path)
    folder = os.path.dirname(path)
    sum_file = ""
    for ext in (".sha256", ".sha256sum", ".sha512", ".sha512sum", ".sha1", ".md5"):
        if os.path.isfile(path + ext):
            sum_file = path + ext
            break
    if not sum_file:
        for n in ("SHA256SUMS", "sha256sums.txt", "sha256sum.txt", "SHA512SUMS", "CHECKSUM"):
            q = os.path.join(folder, n)
            try:
                if os.path.isfile(q) and base in open(q, errors="replace").read():
                    sum_file = q
                    break
            except OSError:
                pass
    return Image(path=path, size=size, name=base, usb_ready=usb_ready, label=label, sum_file=sum_file)


def downloads_dir() -> str:
    """The user's Downloads folder in their language (XDG: ~/Letöltések, ~/Téléchargements ...)."""
    try:
        from gi.repository import GLib
        d = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if d and os.path.isdir(d):
            return d
    except (ImportError, AttributeError):
        pass
    return os.path.expanduser("~/Downloads")


def check_image_sum(img: Image, progress=None) -> Tuple[Optional[bool], str]:
    """(True / False / None = can't tell, a sentence) - the picture against its checksum file."""
    import hashlib
    if not img.sum_file:
        return None, "No checksum file found - the stick is still checked after writing."
    try:
        text = open(img.sum_file, errors="replace").read()
    except OSError:
        return None, "The checksum file can't be read."
    want = ""
    for line in text.splitlines():
        w = line.replace("*", " ").split()
        if not w:
            continue
        if len(w) == 1 and len(text.split()) == 1:
            want = w[0]
        elif img.name in w[1:] or (len(w) >= 2 and os.path.basename(w[-1]) == img.name):
            want = w[0]
        elif "=" in line and img.name in line:          # BSD style: SHA256 (name) = hash
            want = line.rsplit("=", 1)[1].strip()
        if want:
            break
    want = want.lower()
    algo = {32: "md5", 40: "sha1", 64: "sha256", 128: "sha512"}.get(len(want))
    if not algo:
        return None, "The checksum file has no line for this picture."
    h = hashlib.new(algo)
    done = 0
    try:
        with open(img.path, "rb") as f:
            while True:
                b = f.read(8 * MiB)
                if not b:
                    break
                h.update(b)
                done += len(b)
                if progress:
                    progress(done / max(img.size, 1))
    except OSError as e:
        return None, f"The picture can't be read ({e.strerror})."
    if h.hexdigest() == want:
        return True, f"The download is complete and unchanged ({algo.upper()} matches {os.path.basename(img.sum_file)})."
    return False, "The download is broken (checksum doesn't match) - download it again."


def suggest_mountpoint(p: Part, taken: List[str]) -> str:
    base = "".join(ch for ch in (p.shown_label or "").lower() if ch.isalnum() or ch in "-_") or "data"
    cand, n = f"/mnt/{base}", 2
    while cand in taken or (os.path.ismount(cand)):
        cand, n = f"/mnt/{base}{n}", n + 1
    return cand
