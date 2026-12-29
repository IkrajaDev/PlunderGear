# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Drives > Overview (user 12-17): what is wrong with the drives, found without a password - each problem says it
in plain words and names the tool that fixes it. Also the counters' daily history (the Health tab's 30-day line and
"it is growing" warnings)."""

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from plundergear import holds

FIX, LOOK = "fix", "look"
NET_FS = ("nfs", "nfs4", "cifs", "smb3", "smbfs", "sshfs", "fuse.sshfs", "davfs", "9p", "virtiofs", "glusterfs", "ceph")
NOT_DEVICES = ("tmpfs", "proc", "sysfs", "devtmpfs", "devpts", "efivarfs", "securityfs", "cgroup", "cgroup2",
               "debugfs", "tracefs", "configfs", "overlay", "none", "bind", "zram")


@dataclass
class Problem:
    id: str                 # unique on the page ("fstab:/mnt/old")
    level: str              # FIX (red) / LOOK (yellow)
    title: str
    why: str
    drive: str = ""         # the drive's name (a tag on the row), "" = the system
    tool: str = ""          # the tool window that fixes it (drive_tools.TOOLS key)
    action: str = "Fix it"  # its button
    args: Dict = field(default_factory=dict)
    dev: str = ""           # the drive itself (/dev/sda): two drives of one model have the same name


# ------------------------------------------------------------------ what exists
def all_devices() -> List[Dict]:
    """Every block device at every level (partitions, LUKS insides, LVM), flat."""
    try:
        out = subprocess.run(["lsblk", "-J", "-b", "-o", "PATH,NAME,TYPE,FSTYPE,UUID,PARTUUID,LABEL,PARTLABEL,MOUNTPOINTS,PKNAME"],
                             capture_output=True, text=True, timeout=20).stdout
        tree = json.loads(out).get("blockdevices") or []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    flat: List[Dict] = []

    def walk(nodes):
        for n in nodes:
            flat.append(n)
            walk(n.get("children") or [])
    walk(tree)
    return flat


def fstab_lines(path: str = "/etc/fstab") -> List[Tuple[int, str, str, str, str]]:
    """(line number, spec, mount point, type, options) of each entry."""
    out = []
    try:
        with open(path) as f:
            for i, line in enumerate(f, 1):
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                parts = s.split()
                if len(parts) >= 3:
                    out.append((i, parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else "defaults"))
    except OSError:
        pass
    return out


def _spec_exists(spec: str, devs: List[Dict]) -> bool:
    key, _sep, val = spec.partition("=")
    val = val.strip('"')
    if spec.startswith("/dev/"):
        if os.path.exists(spec):
            return True
        return any(d.get("path") == spec for d in devs)
    field_name = {"UUID": "uuid", "PARTUUID": "partuuid", "LABEL": "label", "PARTLABEL": "partlabel"}.get(key.upper())
    if field_name is None:
        return True                                  # something we don't know: never call it missing
    return any((d.get(field_name) or "").lower() == val.lower() for d in devs)


def _mounts() -> List[Tuple[str, str, str, str]]:
    """(device, mount point, type, options) from /proc/self/mounts."""
    out = []
    try:
        with open("/proc/self/mounts") as f:
            for line in f:
                p = line.split()
                if len(p) >= 4:
                    out.append((p[0], p[1].replace("\\040", " "), p[2], p[3]))
    except OSError:
        pass
    return out


def kernel_log() -> str:
    """This boot's kernel messages ('' when the journal isn't readable for this user)."""
    try:
        return subprocess.run(["journalctl", "-k", "-b", "--no-pager", "-q", "-o", "cat"], capture_output=True,
                              text=True, timeout=15).stdout[-400000:]
    except (OSError, subprocess.SubprocessError):
        return ""


# ------------------------------------------------------------------ history (one row a day per drive)
def _history_path() -> str:
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "plundergear", "drive-history.json")


KEPT = ("realloc", "pending", "bad", "crc", "wear", "parks", "temp")


def history() -> Dict[str, List]:
    try:
        with open(_history_path()) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def drive_id(disk) -> str:
    return (disk.serial or disk.model or disk.path).strip()


def record(disks) -> Dict[str, List]:
    """Today's counters into the history (once a day, the newest value of the day kept); 120 days kept."""
    data = history()
    today = time.strftime("%Y-%m-%d")
    changed = False
    for d in disks:
        h = d.health or {}
        vals = {k: h.get(k) for k in KEPT if isinstance(h.get(k), (int, float))}
        if not vals:
            continue
        rows = data.setdefault(drive_id(d), [])
        if rows and rows[-1][0] == today:
            if rows[-1][1] != vals:
                rows[-1] = [today, vals]
                changed = True
        else:
            rows.append([today, vals])
            changed = True
        del rows[:-120]
    if changed:
        try:
            path = _history_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError:
            pass
    return data


def series(data: Dict[str, List], disk, key: str, days: int = 30) -> List[Tuple[str, float]]:
    """The counter's rows of the last `days` DAYS (a day PlunderGear didn't run has no row)."""
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    return [(r[0], r[1][key]) for r in data.get(drive_id(disk), []) if r[0] >= since and key in r[1]]


def span_days(s: List[Tuple[str, float]]) -> int:
    """Days from the first row to the last one, both counted."""
    try:
        a, b = (time.mktime(time.strptime(x[0], "%Y-%m-%d")) for x in (s[0], s[-1]))
        return round((b - a) / 86400) + 1
    except (ValueError, IndexError):
        return len(s)


def grew(data: Dict[str, List], disk, key: str, days: int = 30) -> int:
    """How much a counter grew within the last days (0 = not, or no history yet)."""
    s = series(data, disk, key, days)
    return int(s[-1][1] - s[0][1]) if len(s) >= 2 and s[-1][1] > s[0][1] else 0


def _told_path() -> str:
    return os.path.join(os.path.dirname(_history_path()), "drive-told.json")


# what the daily watch tells about (user 12-17 plan: "Tell me when a drive starts to wear"), as {0}-templates:
# drive, how many more, how many now
WATCHED = (
    ("pending", "{0}: {1} more sectors can't be read ({2} now). Open PlunderGear > Drives to find and fix them."),
    ("realloc", "{0}: {1} more sectors were moved aside ({2} now). Back up what matters on it."),
    ("bad", "{0}: {1} more errors ({2} now). Back up what matters on it."),
    ("crc", "{0}: {1} more transfer errors ({2} now) - usually the cable. Open PlunderGear > Drives."),
)


def watch_news(disks) -> List[Tuple[str, list]]:
    """What grew since the last word about it: [(template, [args])]. The first look only writes the
    counters down (no news about a drive that was always like that); a counter that went down is written
    down too, so it is told again only when it grows past the new value."""
    try:
        with open(_told_path()) as f:
            told = json.load(f)
        if not isinstance(told, dict):
            told = {}
    except (OSError, ValueError):
        told = {}
    news, changed = [], False
    for d in disks:
        h = d.health or {}
        if d.kind in ("usb", "sd") and not h:
            continue
        key = drive_id(d)
        old = told.get(key)
        now = {k: h.get(k) for k, _t in WATCHED if isinstance(h.get(k), (int, float))}
        now["failing"] = bool(h.get("failing"))
        if old is None:
            told[key] = now
            changed = True
            continue
        name = d.model or d.path
        if now["failing"] and not old.get("failing"):
            news.append(("{0} says it is failing. Copy what matters off it now.", [name]))
        for k, text in WATCHED:
            if k in now and now[k] > (old.get(k) or 0):
                news.append((text, [name, int(now[k] - (old.get(k) or 0)), int(now[k])]))
        if now != old:
            told[key] = now
            changed = True
    if changed:
        try:
            path = _told_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w") as f:
                json.dump(told, f)
            os.replace(path + ".tmp", path)
        except OSError:
            pass
    return news


# ------------------------------------------------------------------ the checks
def find(disks, data: Optional[Dict] = None, klog: Optional[str] = None) -> List[Problem]:
    data = history() if data is None else data
    klog = kernel_log() if klog is None else klog
    devs = all_devices()
    out: List[Problem] = []
    out += _fstab(devs)
    out += _writable(disks)
    out += _ntfs(disks, devs, klog)
    out += _health(disks, data)
    out += _btrfs_full()
    out += _dup_uuid(devs)
    out += _klog(disks, klog)
    out += _bitlocker(devs, disks)
    seen, uniq = set(), []
    for p in out:
        if p.id not in seen:
            seen.add(p.id)
            uniq.append(p)
    return sorted(uniq, key=lambda p: p.level != FIX)


def _fstab(devs) -> List[Problem]:
    out = []
    for n, spec, mnt, typ, opts in fstab_lines():
        o = opts.split(",")
        if typ in NET_FS or typ in NOT_DEVICES or "bind" in o or "nofail" in o or "noauto" in o:
            continue
        if spec.startswith(("//",)) or (":" in spec and not spec.startswith("/dev/")) or spec in ("none", "tmpfs"):
            continue
        if _spec_exists(spec, devs):
            continue
        where = "swap" if typ == "swap" else mnt
        out.append(Problem(f"fstab:{n}", FIX, "A missing drive can stop the computer from starting",
                           f"At start it waits for {where} ({spec[:40]}), but that drive isn't here. The next start "
                           "could stop in emergency mode.", "", "fstab", "Fix it", {"line": n, "spec": spec, "mnt": mnt}))
    return out


def _writable(disks) -> List[Problem]:
    """A drive of the user's (mounted outside the system folders) they can't write to - Steam can't use it."""
    out = []
    by_path = {}
    for d in disks:
        for p in d.parts + ([d.whole_fs] if d.whole_fs else []):
            by_path[p.path] = (d, p)
    for dev, mnt, typ, opts in _mounts():
        if typ in NET_FS or not dev.startswith("/dev/"):
            continue
        if not mnt.startswith(("/mnt/", "/media/", "/run/media/", "/data", "/games", "/home/")) or mnt.startswith(
                os.path.expanduser("~") + "/.") or mnt == os.path.expanduser("~"):
            continue
        if mnt.startswith("/home/") and not mnt.startswith(os.path.expanduser("~") + "/"):
            continue
        if "ro" in opts.split(","):
            continue                                       # read-only: the NTFS check says why
        if os.access(mnt, os.W_OK):
            continue
        d, p = by_path.get(dev, (None, None))
        out.append(Problem(f"owner:{mnt}", FIX, f"You can't write to {mnt}",
                           "It belongs to the system administrator (root), so Steam and other programs can't put games "
                           "or files there.", d.model if d else "", "owner", "Make it mine",
                           {"mnt": mnt, "dev": dev, "fs": typ}, dev=d.path if d else ""))
    return out


def _ntfs(disks, devs, klog) -> List[Problem]:
    out = []
    names, own = {}, {}
    for d in disks:
        for p in d.parts:
            names[p.path], own[p.path] = d.model, d.path
    writable = set()                                       # solved since the kernel said so
    for dev, mnt, typ, opts in _mounts():
        if typ in ("ntfs3", "ntfs", "fuseblk") and "rw" in opts.split(","):
            writable.add(dev)
        if typ in ("ntfs3", "ntfs", "fuseblk") and "ro" in opts.split(","):
            want_ro = any(m == mnt and "ro" in o.split(",") for _n, _s, m, _t, o in fstab_lines())
            if not want_ro:
                out.append(Problem(f"ntfs:{dev}", LOOK, "The Windows drive is read-only",
                                   "Windows didn't close it properly (Fast Startup or hibernation). Switch Fast Startup off "
                                   "in Windows - or unlock it here once, if Windows isn't sleeping.",
                                   names.get(dev, ""), "ntfs", "Solve it", {"dev": dev, "mnt": mnt},
                                   dev=own.get(dev, "")))
    for m in re.finditer(r"ntfs3\(([^)]+)\): .*(volume is dirty|hibernat)", klog, re.I):
        dev = "/dev/" + m.group(1)
        if dev not in writable and not any(p.id == f"ntfs:{dev}" for p in out):
            out.append(Problem(f"ntfs:{dev}", LOOK, "A Windows drive couldn't be opened for writing",
                               "Windows didn't close it properly (Fast Startup or hibernation). Switch Fast Startup off in "
                               "Windows - or unlock it here once, if Windows isn't sleeping.",
                               names.get(dev, ""), "ntfs", "Solve it", {"dev": dev}, dev=own.get(dev, "")))
    return out


def _health(disks, data) -> List[Problem]:
    out = []
    for d in disks:
        n0 = len(out)
        h = d.health or {}
        if h.get("lost"):
            out.append(Problem(f"lost:{d.path}", LOOK, "The disk service lost sight of this drive",
                               "Its health can't be read until the service starts again - this can happen during a "
                               "system update. The drive itself works.", d.model, "diskservice", "Fix it"))
        if h.get("failing"):
            out.append(Problem(f"failing:{d.path}", FIX, "This drive is failing",
                               "The drive itself says it is wearing out. Copy what matters off it now - Rescue copy "
                               "starts with the readable parts.", d.model, "rescue", "Rescue copy"))
        if h.get("pending"):
            out.append(Problem(f"pending:{d.path}", FIX, f"{h['pending']} sectors can't be read",
                               "Files on them may be lost. Bad sectors finds them and fixes the safe ones.",
                               d.model, "sectors", "Find and fix"))
        crc = h.get("crc") or 0
        g = grew(data, d, "crc", 30)
        if g > 0 or crc >= 100:
            out.append(Problem(f"crc:{d.path}", LOOK, f"Cable trouble on {d.model} - not the drive",
                               f"The transfer errors grew by {g} lately ({crc} in all). The drive is fine: change the "
                               "SATA cable, or plug it into another port." if g else
                               f"{crc} transfer errors so far. The drive is fine: change the SATA cable, or plug it into "
                               "another port.",
                               d.model, "cable", "How?"))
        for key in ("realloc", "bad"):
            gk = grew(data, d, key, 30)
            if gk > 0 and not h.get("pending"):
                why = (f"Its moved sectors grew by {gk} in the last 30 days. Back up what matters on it, and plan a new "
                       "drive if it keeps growing." if key == "realloc" else
                       f"Its errors grew by {gk} in the last 30 days. Back up what matters on it, and plan a new drive "
                       "if it keeps growing.")
                out.append(Problem(f"grow-{key}:{d.path}", LOOK, f"{d.model} is getting worse", why, d.model, "rescue",
                                   "Rescue copy"))
        if d.kind == "hdd" and (h.get("parks") or 0) >= 300000:
            out.append(Problem(f"parks:{d.path}", LOOK, f"{d.model} parks its heads very often",
                               f"{h['parks']:,} times so far - it wears the drive. Settings can make it park less.",
                               d.model, "settings", "Settings"))
        for p in out[n0:]:
            p.dev = d.path
    return out


def _btrfs_full() -> List[Problem]:
    """Btrfs 'full' with free space shown: nothing unallocated left and the metadata nearly full."""
    out = []
    seen, looked = set(), set()
    for dev, mnt, typ, _o in _mounts():
        if typ != "btrfs" or dev in looked:                # each subvolume is a mount of the same drive
            continue
        looked.add(dev)
        try:
            uuid = subprocess.run(["findmnt", "-no", "UUID", mnt], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if not uuid or uuid in seen:
            continue
        seen.add(uuid)
        base = f"/sys/fs/btrfs/{uuid}"
        try:
            rd = lambda p: int(open(os.path.join(base, p)).read().strip())   # noqa: E731
            total_dev = sum(rd(f"devices/{x}/size") * 512 for x in os.listdir(f"{base}/devices"))
            # disk_total: what it takes on the drives (DUP / RAID1 keep two copies of the same byte)
            alloc = sum(rd(f"allocation/{k}/disk_total") for k in ("data", "metadata", "system"))
            meta_t, meta_u = rd("allocation/metadata/total_bytes"), rd("allocation/metadata/bytes_used")
        except (OSError, ValueError):
            continue
        unalloc = total_dev - alloc
        if unalloc < 1 << 30 and meta_t and meta_u / meta_t > 0.85:
            out.append(Problem(f"btrfs-full:{uuid}", FIX, f"{mnt} is about to say \"no space left\"",
                               "Btrfs has no room left for its own bookkeeping, though there is free space for files. "
                               "Updates and saving files can fail. Tidying it frees room.", "", "btrfs-full", "Tidy it",
                               {"mnt": mnt}))
    return out


def _dup_uuid(devs) -> List[Problem]:
    seen: Dict[str, List[str]] = {}
    for d in devs:
        u = d.get("uuid")
        if not u or d.get("type") not in ("part", "disk") or (d.get("fstype") or "") in (
                "btrfs", "linux_raid_member", "LVM2_member", "zfs_member", "iso9660"):
            continue
        seen.setdefault(u, []).append(d.get("path"))
    return [Problem(f"uuid:{u}", FIX, "Two drives have the same name inside",
                    f"{', '.join(p)} share one ID (a cloned drive). The system can mount the wrong one. "
                    "The copy gets a new ID.", "", "uuid", "Fix it", {"parts": p})
            for u, p in seen.items() if len(p) > 1]


def _klog(disks, klog) -> List[Problem]:
    out = []
    if not klog:
        return out
    for m in set(re.findall(r"(nvme\d+)n?\d*:? .*(?:controller is down|timeout, reset controller|Device not ready; aborting reset)", klog)):
        d = next((x for x in disks if x.name.startswith("nvme") and holds.nvme_ctrl(x.name) == m), None)
        out.append(Problem(f"apst:{m}", LOOK, "An NVMe drive stopped answering",
                           "Its power saving can make some drives drop out (the computer freezes). Settings can switch "
                           "it off for it.", d.model if d else m, "settings", "Settings", dev=d.path if d else ""))
    ata = set(re.findall(r"(ata\d+)(?:\.\d+)?: (?:failed command|exception Emask|hard resetting link)", klog))
    for a in ata:
        out.append(Problem(f"ata:{a}", LOOK, f"A SATA drive had connection errors ({a})",
                           "Usually the cable, the port or power saving on the link. Change the cable first; if it "
                           "stays, Settings can switch the link's power saving off.", "", "cable", "How?"))
    if re.search(r"uas_eh_abort_handler|uas: .*(reset|abort)|reset (?:high|super)-speed USB device .* uas", klog):
        out.append(Problem("uas", LOOK, "A USB drive keeps resetting",
                           "Some USB drive cases fail in their fast mode. A slower but steady mode fixes it.",
                           "", "uas", "Fix it"))
    return out


def _bitlocker(devs, disks) -> List[Problem]:
    names = {p.path: d.model for d in disks for p in d.parts}
    own = {p.path: d.path for d in disks for p in d.parts}
    return [Problem(f"bitlocker:{d['path']}", LOOK, "A Windows drive is locked (BitLocker)",
                    "Linux can open it with its recovery key.", names.get(d["path"], ""), "bitlocker", "Open it",
                    {"dev": d["path"]}, dev=own.get(d["path"], ""))
            for d in devs if (d.get("fstype") or "").lower() == "bitlocker" and not d.get("children")]
