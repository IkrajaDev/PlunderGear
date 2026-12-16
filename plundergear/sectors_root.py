# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Bad sectors, the root side: find the unreadable sectors of a drive, tell what uses each, and fix them.

A bad sector can't be mended - but a drive swaps a sector it can't read for a spare one the moment that sector is
WRITTEN ("pending" -> "reallocated"). So fixing = writing that one physical sector again: what of it can still be
read is written back unchanged, only the unreadable part becomes zeros. Then it is read back to see it works.

What decides whether a sector may be written (checked again right before the write, the file system unmounted
first when it isn't part of the running system):
  free        unused space of a file system, the gap between parts, an unused swap part   -> fixed
  file        inside a file: that piece is lost already (it can't be read) - fixed only when ticked; the file keeps
              everything else, the lost piece reads as zeros
  meta-copy   a Btrfs part's own data that has a second copy (DUP / RAID1): written, then scrub puts it back
  boot-copy   an NTFS boot sector whose backup copy (the part's last sector) is fine: the copy is written back,
              as Windows' chkdsk does
  system      a file system's own structure, partition table: never written here - Windows' chkdsk /r, fsck
  unreadable  the file system's tool can't read around it (its own structure is hit): never written - only the
              file system's own repair knows what belongs there
  unknown     can't tell (encrypted, LVM, FAT, no file system): only when ticked
  set-aside   the file system already keeps it out of use (NTFS $BadClus after chkdsk /r, ext's bad block list)
  (repair)    a system / unreadable sector of an ext2/3/4 or XFS part outside the running system, when ticked:
              written, then the part's own check (e2fsck -fy / xfs_repair) rebuilds what was there
The plan names each sector WITH the kind the user agreed to; it is written only when it is still that kind right
before the write (looked at again live, and again after the unmount) - a damaged structure that a tool can no
longer read never becomes "unknown, so write it" (12-16 VM test: that zeroed an ext4 group descriptor).

Works on any file system: NTFS (ntfscluster), ext2/3/4 (debugfs), XFS (xfs_db), Btrfs (chunk tree +
logical-resolve), swap; never changes the file system itself, so Windows sees an NTFS exactly as before.

Started by the root helper as "sectors-apply PLANFILE". Plan: {"mode": "scan", "disk", "size", "serial",
"how": "quick"|"full"|"list" (+ "sectors": [...] to look at again)} or {"mode": "fix", "disk", "size", "serial", "sectors": [[512-byte sector, kind], ...]}.
Lines for the app:
  @@SCAN pct done_bytes total_bytes MB/s        @@BAD sector        @@WHERE sector kind part|- text
  @@FIX sector fixed|fine|still|skipped kind: text   @@SMART realloc pending   @@NOTE text   @@FAIL text
  @@NOMOUNT part target why (it was mounted before and doesn't mount again)    @@REPAIR part ok|failed
Standard library only (runs as `python3 -I`, as root)."""

import errno
import json
import mmap
import os
import re
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple

ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "HOME": "/root",
       "TERM": "dumb"}
CHUNK = 1024 * 1024
MAX_BAD = 4000                     # past this the drive is dying: stop and say so
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/efi", "/home", "/usr", "/var", "/opt", "/srv", "/root")
NTFS_SYSTEM = {"$MFT", "$MFTMirr", "$LogFile", "$Volume", "$AttrDef", "$Bitmap", "$Boot", "$BadClus", "$Secure",
               "$UpCase", "$Extend"}


class Fail(Exception):
    pass


def say(text: str):
    print(text, flush=True)


def out(argv: List[str], timeout: int = 600, stdin: Optional[str] = None) -> Tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, env=ENV, errors="replace", timeout=timeout,
                           input=stdin)
        return r.returncode, r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


# --- the drive --------------------------------------------------------------------------------------

def sysname(dev: str) -> str:
    return os.path.basename(os.path.realpath(dev))


def read_int(path: str) -> int:
    try:
        return int(open(path).read().strip())
    except (OSError, ValueError):
        return 0


class Drive:
    def __init__(self, path: str):
        self.path = path
        n = sysname(path)
        q = f"/sys/class/block/{n}/queue/"
        self.lbs = read_int(q + "logical_block_size") or 512
        self.pbs = max(self.lbs, read_int(q + "physical_block_size") or 512)
        self.size = read_int(f"/sys/class/block/{n}/size") * 512
        self.parts = []                                          # (path, start byte, size bytes)
        try:
            for p in sorted(os.listdir(f"/sys/class/block/{n}")):
                if p.startswith(n) and os.path.exists(f"/sys/class/block/{n}/{p}/partition"):
                    self.parts.append((f"/dev/{p}", read_int(f"/sys/class/block/{n}/{p}/start") * 512,
                                       read_int(f"/sys/class/block/{n}/{p}/size") * 512))
        except OSError:
            pass

    def part_at(self, off: int):
        for p in self.parts:
            if p[1] <= off < p[1] + p[2]:
                return p
        return None


def serial_of(path: str) -> str:
    """The serial as lsblk shows it - what Drives (holds.py) put in the plan (an ATA drive's wwid is a longer
    string with the model in it: comparing that refused every plan, 12-16 VM test)."""
    rc, o = out(["lsblk", "-dn", "-o", "SERIAL", path])
    return o.strip() if rc == 0 else ""


def _buf(n: int) -> mmap.mmap:
    return mmap.mmap(-1, max(n, mmap.PAGESIZE))               # page aligned: what O_DIRECT needs


def read_ok(fd: int, off: int, n: int, buf: mmap.mmap) -> bool:
    try:
        return os.preadv(fd, [memoryview(buf)[:n]], off) == n
    except OSError as e:
        if e.errno == errno.EINVAL:
            raise
        return False


# --- finding the bad ones ---------------------------------------------------------------------------

def scan_range(d: Drive, fd: int, start: int, end: int, found: List[int], buf: mmap.mmap, report=None):
    """Read [start, end) in big pieces; a piece that fails is read again one physical sector at a time."""
    pos = start - start % d.pbs
    last = time.monotonic()
    t0, done0 = last, 0
    while pos < end:
        n = min(CHUNK, end - pos)
        n -= n % d.lbs
        if n <= 0:
            break
        if not read_ok(fd, pos, n, buf):
            for o in range(pos, pos + n, d.pbs):
                if not read_ok(fd, o, d.pbs, buf):
                    sec = o // 512
                    if sec not in found:
                        found.append(sec)
                        say(f"@@BAD {sec}")
                    if len(found) >= MAX_BAD:
                        return
        pos += n
        now = time.monotonic()
        if report and now - last >= 0.5:
            last = now
            report(pos, (pos - start - done0) / max(now - t0, 0.001))


def known_spots(d: Drive) -> List[int]:
    """Sectors the system or the drive already named: the kernel's I/O errors (30 days) and SMART's logs."""
    name = sysname(d.path)
    spots = set()
    rc, log = out(["journalctl", "-k", "--since", "-30d", "--no-pager", "-q", "-o", "cat", "-b", "all"], 120)
    if rc != 0:
        rc, log = out(["journalctl", "_TRANSPORT=kernel", "--since", "-30d", "--no-pager", "-q", "-o", "cat"], 120)
    for m in re.finditer(r"(?:I/O error|medium error|Unrecovered read error)[^\n]*?dev (\w+), sector (\d+)", log, re.I):
        if m.group(1) == name:
            spots.add(int(m.group(2)))
    rc, js = out(["smartctl", "-j", "-l", "xerror", "-l", "selftest", d.path], 60)
    try:
        data = json.loads(js)
    except ValueError:
        data = {}
    k = d.lbs // 512
    for tab in (data.get("ata_smart_self_test_log", {}).get("standard", {}).get("table", []),
                data.get("ata_smart_extended_comprehensive_error_log", {}).get("table", []),
                data.get("nvme_self_test_log", {}).get("table", [])):
        for row in tab or []:
            lba = row.get("lba") if isinstance(row, dict) else None
            if isinstance(lba, int) and lba > 0:
                spots.add(lba * k)
    return sorted(s for s in spots if s * 512 < d.size)


def smart_counts(path: str) -> Optional[Tuple[int, int]]:
    rc, js = out(["smartctl", "-j", "-A", path], 60)
    try:
        table = json.loads(js).get("ata_smart_attributes", {}).get("table", [])
    except ValueError:
        return None
    by = {r.get("id"): r.get("raw", {}).get("value") for r in table}
    if 5 not in by and 197 not in by:
        return None
    return int(by.get(5) or 0), int(by.get(197) or 0)


def scan(d: Drive, how: str, given: Optional[List[int]] = None) -> List[int]:
    found: List[int] = []
    buf = _buf(CHUNK)
    fd = os.open(d.path, os.O_RDONLY | os.O_DIRECT)
    try:
        if how == "list":                     # look again at the ones found before (after a fix)
            small = _buf(d.pbs)
            for i, s in enumerate(given or []):
                o = s * 512 - (s * 512) % d.pbs
                if not read_ok(fd, o, d.pbs, small):
                    found.append(s)
                    say(f"@@BAD {s}")
                say(f"@@SCAN {100 * (i + 1) / max(1, len(given or [])):.1f} {i + 1} {len(given or [])} 0")
        elif how == "quick":
            spots = known_spots(d)
            say(f"@@NOTE {len(spots)} known place(s) to look at")
            win = 256 * 1024
            for i, s in enumerate(spots):
                a = max(0, s * 512 - win)
                a -= a % CHUNK if a > CHUNK else a
                scan_range(d, fd, a, min(d.size, s * 512 + win), found, buf)
                say(f"@@SCAN {100 * (i + 1) / max(1, len(spots)):.1f} {i + 1} {len(spots)} 0")
            if not spots:
                say("@@SCAN 100 0 0 0")
        else:
            def report(pos, speed):
                say(f"@@SCAN {100 * pos / d.size:.2f} {pos} {d.size} {speed / 1e6:.0f}")
            scan_range(d, fd, 0, d.size, found, buf, report)
            say(f"@@SCAN 100 {d.size} {d.size} 0")
    except KeyboardInterrupt:
        say("@@NOTE stopped")
    finally:
        os.close(fd)
    if len(found) >= MAX_BAD:
        say("@@NOTE dying")
    return sorted(found)


# --- what uses a sector -------------------------------------------------------------------------------

def mounts(dev: str) -> List[Tuple[str, str, str]]:
    """(target, fstype, options) of every mount of dev."""
    rc, o = out(["findmnt", "-rn", "-o", "TARGET,FSTYPE,OPTIONS", "-S", dev])
    res = []
    for line in o.splitlines():
        w = line.split()
        if len(w) == 3:
            res.append((w[0].replace("\\x20", " "), w[1], w[2]))
    return res


def swaps() -> List[str]:
    try:
        return [os.path.realpath(l.split()[0]) for l in open("/proc/swaps").readlines()[1:] if l.strip()]
    except OSError:
        return []


def holders(dev: str) -> List[str]:
    try:
        return os.listdir(f"/sys/class/block/{sysname(dev)}/holders")
    except OSError:
        return []


def fstype(part: str) -> str:
    """The file system on part: probed, else what udev saw at start (the probe itself may hit the bad sector)."""
    rc, o = out(["blkid", "-p", "-o", "value", "-s", "TYPE", part])
    if rc == 0 and o.strip():
        return o.strip().splitlines()[0]
    rc, o = out(["lsblk", "-dno", "FSTYPE", part])
    return o.strip() if rc == 0 else ""


def in_system(part: str) -> bool:
    """Part of the running system (it stays mounted while fixed) - or unlocked / in use by a layer above."""
    if holders(part):
        return True
    return any(t in SYSTEM_MOUNTS or t.startswith(("/boot", "/usr", "/var")) for t, _f, _o in mounts(part))


class Where:
    def __init__(self, kind: str, part: str = "", text: str = ""):
        self.kind, self.part, self.text = kind, part, text


def _gpt_size(d: Drive) -> int:
    """Bytes the partition table takes at the start (and again at the end): GPT 34 sectors, MBR 1."""
    fd = os.open(d.path, os.O_RDONLY)
    try:
        hdr = os.pread(fd, 512, d.lbs)
    except OSError:
        hdr = b""
    finally:
        os.close(fd)
    if hdr[:8] == b"EFI PART":
        n = int.from_bytes(hdr[80:84], "little") or 128
        sz = int.from_bytes(hdr[84:88], "little") or 128
        return d.lbs * 2 + n * sz
    return 512


def locate_all(d: Drive, secs: List[int]) -> Dict[int, Where]:
    """What every bad sector is in - grouped by part, so each part's tool runs once where it can."""
    res: Dict[int, Where] = {}
    table = _gpt_size(d)
    by_part: Dict[str, List[int]] = {}
    for s in secs:
        off = s * 512
        p = d.part_at(off)
        if p is None:
            if off < table:
                res[s] = Where("system", "", "the partition table")
            elif d.parts and off >= d.size - table and table > 512:
                res[s] = Where("system", "", "the backup partition table")
            elif not d.parts and off < 1024 * 1024:
                res[s] = Where("unknown", "", "the start of a drive without parts")
            else:
                res[s] = Where("free", "", "space outside the parts")
            continue
        by_part.setdefault(p[0], []).append(s)
    for part, ss in by_part.items():
        start = next(p[1] for p in d.parts if p[0] == part)
        fs = fstype(part)
        try:
            got = LOCATORS.get(fs, _loc_unknown)(part, fs, start, ss)
        except Exception:                  # a damaged file system: say so, never guess "free"
            got = {}
        for s in ss:
            w = got.get(s) or (Where("unreadable", part, UNREADABLE.get(fs, "")) if fs in LOCATORS else
                               Where("unknown", part, fs or "unknown contents"))
            w.part = part
            res[s] = w
    return res


def _loc_unknown(part, fs, start, ss):
    what = {"crypto_LUKS": "an encrypted part", "LVM2_member": "an LVM part", "linux_raid_member": "a RAID part",
            "vfat": "a FAT part", "exfat": "an exFAT part", "": "a part without a known file system"}
    return {s: Where("unknown", part, what.get(fs, "a part without a known file system")) for s in ss}


def _loc_swap(part, fs, start, ss):
    act = os.path.realpath(part) in swaps()
    return {s: Where("free" if not act else "swap-on", part, "swap" + (" (in use)" if act else "")) for s in ss}


def _loc_ntfs(part, fs, start, ss):
    res = {}
    rc, o = out(["ntfsinfo", "-f", "-m", part], 120)
    bps = re.search(r"Sector Size:\s*(\d+)", o)
    sec_size = int(bps.group(1)) if bps else 512
    for s in ss:
        rel = (s * 512 - start) // sec_size
        if rel < 16:
            res[s] = (Where("boot-copy", part, "the Windows file system's boot sector (its copy is fine)")
                      if rel == 0 and ntfs_backup_boot(part) else
                      Where("system", part, "the Windows file system's boot sector"))
            continue
        if "Failed to mount" in o or "Error reading" in o:           # ntfsinfo couldn't open it at all
            continue
        rc, o = out(["ntfscluster", "-f", "-q", "-s", f"{rel}-{rel + max(1, 4096 // sec_size) - 1}", part], 1800)
        names = re.findall(r"^Inode (\d+)\s+(.*?)(?:/\$DATA)?\s*$", o, re.M)
        if rc != 0 and not names:
            continue                                               # -> unreadable
        elif not names:
            res[s] = Where("free", part, "free space")
        else:
            inode, path = int(names[0][0]), names[0][1].strip()
            base = path.split("/")[-1].split(":")[0]
            if inode == 8 or base == "$BadClus":
                res[s] = Where("set-aside", part, "already set aside as bad by Windows (chkdsk)")
            elif inode < 24 or base in NTFS_SYSTEM:
                res[s] = Where("system", part, "the Windows file system's own records")
            else:
                res[s] = Where("file", part, path or f"file #{inode}")
    return res


UNREADABLE = {
    "ntfs": "the Windows file system can't be read around it - start Windows and run chkdsk /r on it",
    "ext2": "the file system's own structure can't be read here - its check (fsck) repairs it",
    "xfs": "the file system's own structure can't be read here - its check (xfs_repair) repairs it",
    "btrfs": "the file system's own structure can't be read here - btrfs check / a backup",
}
UNREADABLE["ext3"] = UNREADABLE["ext4"] = UNREADABLE["ext2"]


def _part_size(part: str) -> int:
    return read_int(f"/sys/class/block/{sysname(part)}/size") * 512


def ntfs_backup_boot(part: str) -> Optional[bytes]:
    """The NTFS backup boot sector (the part's last 512 bytes) when it reads and is a valid one."""
    size = _part_size(part)
    try:
        fd = os.open(part, os.O_RDONLY)
        try:
            b = os.pread(fd, 512, size - 512)
        finally:
            os.close(fd)
    except OSError:
        return None
    if len(b) == 512 and b[3:11] == b"NTFS    " and b[510:512] == b"\x55\xaa":
        return b
    return None


def _debugfs(part: str, cmds: List[str]) -> Tuple[int, str]:
    """Several debugfs commands in one run (-R takes one only; -f wants a file)."""
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".cmd") as f:
        f.write("\n".join(cmds) + "\n")
        f.flush()
        return out(["debugfs", "-f", f.name, part], 1800)      # read-only (no -w); -c would skip the bitmaps


def _loc_ext(part, fs, start, ss):
    rc, o = out(["dumpe2fs", "-h", part], 120)
    m = re.search(r"^Block size:\s*(\d+)", o, re.M)
    if not m:
        raise Fail("dumpe2fs couldn't read it")                  # -> unreadable
    bs = int(m.group(1))
    blocks = {s: (s * 512 - start) // bs for s in ss}
    rc, o = _debugfs(part, [f"testb {b}" for b in sorted(set(blocks.values()))])
    if "bitmaps not loaded" in o or "Bad magic" in o or "Could not" in o:
        raise Fail("debugfs couldn't read it")
    used = {int(b) for b in re.findall(r"Block (\d+) marked in use", o)}
    free = {int(b) for b in re.findall(r"Block (\d+) not in use", o)}
    res, ask = {}, sorted({b for b in blocks.values() if b in used})
    files: Dict[int, str] = {}
    if ask:
        rc, o = _debugfs(part, ["icheck " + " ".join(map(str, ask))])
        inode_of = {}
        for line in o.splitlines():
            w = line.split(None, 1)
            if len(w) == 2 and w[0].isdigit():
                inode_of[int(w[0])] = w[1].strip()
        inodes = sorted({v for v in inode_of.values() if v.isdigit()}, key=int)
        names = {}
        if inodes:
            rc, o = _debugfs(part, ["ncheck " + " ".join(inodes)])
            for line in o.splitlines():
                w = line.split(None, 1)
                if len(w) == 2 and w[0].isdigit():
                    names.setdefault(w[0], w[1].strip())
        for b, v in inode_of.items():
            files[b] = ("#" + v + ":" + names.get(v, f"file #{v}")) if v.isdigit() else ""
    for s, b in blocks.items():
        if b in free:
            res[s] = Where("free", part, "free space")
        elif files.get(b) and files[b].startswith("#1:"):
            res[s] = Where("set-aside", part, "already set aside as bad by the file system")
        elif files.get(b):
            ino, _, name = files[b][1:].partition(":")
            res[s] = Where("file" if int(ino) > 11 else "system", part,
                           name if int(ino) > 11 else "the file system's own records")
        elif b in used:
            res[s] = Where("system", part, "the file system's own records")
    return res


def _inode_path(mnt: str, inode: str) -> str:
    rc, o = out(["find", mnt, "-xdev", "-inum", inode, "-print", "-quit"], 600)
    p = o.strip().splitlines()[0] if rc == 0 and o.strip() else ""
    return p[len(mnt.rstrip("/")):] or p if p.startswith(mnt) else (p or f"file #{inode}")


def _fsmap(mnt: str, part: str, start: int, ss: List[int]) -> Dict[int, "Where"]:
    """Who owns each sector, from the file system's reverse map (GETFSMAP: XFS with rmapbt, ext4)."""
    res = {}
    for s in ss:
        d0 = (s * 512 - start) // 512
        rc, o = out(["xfs_io", "-c", f"fsmap -d {d0} {d0 + 7}", mnt], 300)
        lines = [l for l in o.splitlines() if "]:" in l]
        if rc != 0 or not lines:
            continue
        what = re.sub(r"\s+\d+\s*$", "", lines[0].split("]:", 1)[1].strip())
        im = re.match(r"inode (\d+) data", what)
        if im:
            res[s] = Where("file", part, _inode_path(mnt, im.group(1)))
        elif what.startswith("free space"):
            res[s] = Where("free", part, "free space")
        else:
            res[s] = Where("system", part, "the file system's own records")
    return res


def _with_mount(part: str, fs: str, opts: str, fn):
    """fn(mountpoint) with part mounted: where it is, else a temporary read-only mount (None: it won't mount)."""
    mnt = next((t for t, _f, _o in mounts(part)), "")
    if mnt:
        return fn(mnt)
    import tempfile
    tmp = tempfile.mkdtemp(prefix="plundergear-sectors-")
    try:
        rc, o = out(["mount", "-t", fs, "-o", opts, part, tmp])
        if rc != 0:
            return None
        try:
            return fn(tmp)
        finally:
            out(["umount", tmp])
    finally:
        os.rmdir(tmp)


def _loc_xfs(part, fs, start, ss):
    return _with_mount(part, "xfs", "ro,norecovery", lambda m: _fsmap(m, part, start, ss)) or {}


def _loc_btrfs(part, fs, start, ss):
    """Physical -> logical through the chunk tree; data -> the file (logical-resolve, needs it mounted)."""
    rc, o = out(["btrfs", "inspect-internal", "dump-tree", "-t", "chunk", part], 300)
    rc2, dev = out(["btrfs", "inspect-internal", "dump-super", part], 60)
    m = re.search(r"dev_item\.devid\s+(\d+)", dev)
    devid = m.group(1) if m else "1"
    chunks = []          # (logical, length, type, profile, stripe offset on this device)
    for blk in re.split(r"\n\s*item \d+ key ", o):
        m = re.search(r"\(FIRST_CHUNK_TREE CHUNK_ITEM (\d+)\)[^\n]*\n\s*length (\d+) owner \d+ stripe_len \d+ "
                      r"type ([\w|]+)", blk)
        if not m:
            continue
        for st in re.finditer(r"stripe \d+ devid (\d+) offset (\d+)", blk):
            if st.group(1) == devid:
                chunks.append((int(m.group(1)), int(m.group(2)), m.group(3), int(st.group(2))))
    res = {}
    data = []
    for s in ss:
        rel = s * 512 - start
        hit = next((c for c in chunks if c[3] <= rel < c[3] + c[1]), None)
        if hit is None:
            res[s] = Where("free" if rel >= 1024 * 1024 or rel < 64 * 1024 else "system", part,
                           "free space" if rel >= 1024 * 1024 or rel < 64 * 1024 else "the file system's own records")
            continue
        logical = hit[0] + rel - hit[3]
        kinds = hit[2].split("|")                     # "METADATA|DUP" also holds the letters DATA
        two = any(p in kinds for p in ("DUP", "RAID1", "RAID10", "RAID1C3", "RAID1C4"))
        if "DATA" not in kinds:
            res[s] = Where("meta-copy" if two else "system", part, "the file system's own records" +
                           (" (it keeps a second copy)" if two else ""))
            continue
        data.append((s, logical))

    def resolve(mnt):
        for s, logical in data:
            rc, o = out(["btrfs", "inspect-internal", "logical-resolve", str(logical - logical % 4096), mnt], 300)
            files = [l.strip() for l in o.splitlines() if l.startswith("/")]
            if files:
                f = files[0]
                res[s] = Where("file", part, f[len(mnt.rstrip("/")):] if f.startswith(mnt) else f)
            elif rc == 0 or "No such file" in o or "ENOENT" in o:
                res[s] = Where("free", part, "free space")       # inside a data chunk, no extent there
        return True
    if data and _with_mount(part, "btrfs", "ro", resolve) is None:
        for s, _l in data:
            res[s] = Where("unknown", part, "a Btrfs data area (it doesn't mount, so no file names)")
    return res


LOCATORS = {"ntfs": _loc_ntfs, "ext2": _loc_ext, "ext3": _loc_ext, "ext4": _loc_ext, "xfs": _loc_xfs,
            "btrfs": _loc_btrfs, "swap": _loc_swap}
TOOLS = {"ntfs": "ntfscluster", "ext4": "debugfs", "ext3": "debugfs", "ext2": "debugfs", "xfs": "xfs_io",
         "btrfs": "btrfs"}


# --- fixing -----------------------------------------------------------------------------------------

def rewrite(d: Drive, sec: int, fill: Optional[bytes] = None) -> str:
    """One physical sector written again: its readable logical sectors unchanged, the rest zeros (fill: what goes
    in place of the 512-byte sector `sec` - the NTFS boot sector's copy). fixed / fine (it reads now - nothing
    written) / still (it can't be read even after the write: no spare left)."""
    off = sec * 512 - (sec * 512) % d.pbs
    buf, one = _buf(d.pbs), _buf(d.lbs)
    fd = os.open(d.path, os.O_RDWR | os.O_DIRECT | os.O_DSYNC)
    try:
        if read_ok(fd, off, d.pbs, buf):
            return "fine"
        data = bytearray(d.pbs)
        for i in range(0, d.pbs, d.lbs):
            if read_ok(fd, off + i, d.lbs, one):
                data[i:i + d.lbs] = one[:d.lbs]
        if fill is not None:
            i = sec * 512 - off
            data[i:i + len(fill)] = fill
        buf[:d.pbs] = bytes(data)
        try:
            os.pwritev(fd, [memoryview(buf)[:d.pbs]], off)
        except OSError as e:
            say(f"  write error: {e}")
            return "still"
        os.fsync(fd)
        return "fixed" if read_ok(fd, off, d.pbs, buf) else "still"
    finally:
        os.close(fd)


def _unmount(part: str) -> List[Tuple[str, str, str]]:
    """A part outside the running system: unmounted for the fix (and swap off); what was is given back."""
    was = mounts(part)
    for t, _f, _o in sorted(was, key=lambda w: len(w[0]), reverse=True):
        rc, o = out(["umount", t])
        if rc != 0:
            raise Fail(f"{t} is in use - close what uses it and try again")
    return was


def _remount(part: str, was):
    for t, f, opts in sorted(was, key=lambda w: len(w[0])):
        os.makedirs(t, exist_ok=True)
        rc, o = out(["mount", "-t", f, "-o", opts, part, t])
        say(f"mounted {part} on {t} again" if rc == 0 else f"@@NOMOUNT {part} {t} {o.strip().splitlines()[0] if o.strip() else ''}")


WRITABLE = ("free", "file", "meta-copy", "boot-copy", "unknown", "repair")
REPAIRABLE = ("ext2", "ext3", "ext4", "xfs")          # their own check rebuilds a structure from what's left


def btrfs_mend(mnt: str, rel: str) -> bool:
    """Btrfs keeps a checksum of every block: a block whose sector was written over fails it from then on. The
    file's unreadable blocks are written again as zeros (a new block with its own checksum) - like on any other
    file system. Its dates stay as they were."""
    path = os.path.join(mnt, rel.lstrip("/"))
    try:
        st = os.lstat(path)
        if not os.path.isfile(path) or os.path.islink(path):
            return False
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
        rd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECT)   # block by block: no read-ahead batch
    except OSError:                                                     # failing as a whole (12-16 VM test)
        return False
    mended, buf = 0, _buf(4096)
    try:
        for off in range(0, st.st_size, 4096):
            n = min(4096, st.st_size - off)
            try:
                os.preadv(rd, [memoryview(buf)[:4096]], off)
            except OSError:
                os.pwrite(fd, bytes(n), off)
                mended += 1
        os.fsync(fd)
    finally:
        os.close(rd)
        os.close(fd)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    return mended > 0


def fs_repair(part: str, fs: str):
    """The part's own check, unmounted, answering yes: what the written sectors held is rebuilt."""
    say("@@NOTE repair")
    if fs == "xfs":
        rc, o = out(["xfs_repair", part], 7200)
        if rc != 0 and "log" in o.lower():           # a log that can't be replayed (it was hit): the check needs -L
            rc, o = out(["xfs_repair", "-L", part], 7200)
    else:
        rc, o = out(["e2fsck", "-fy", part], 7200)
        rc = 0 if rc in (0, 1) else rc            # 1 = errors were fixed
    for line in o.splitlines()[-8:]:
        say("  " + line)
    say(f"@@REPAIR {part} {'ok' if rc == 0 else 'failed'}")


def fix(d: Drive, plan: List[Tuple[int, str]]) -> int:
    """Each sector only when it is still the kind the user agreed to - looked at live (mounted) and again after
    the unmount; a part of the running system stays mounted (a free block is looked at once more right before)."""
    before = smart_counts(d.path)
    if before:
        say(f"@@SMART {before[0]} {before[1]}")
    agreed = dict(plan)
    by_part: Dict[str, List[int]] = {}
    for sec, _k in plan:
        p = d.part_at(sec * 512)
        by_part.setdefault(p[0] if p else "", []).append(sec)
    done = 0
    total = len(plan)
    for part, ss in by_part.items():
        was, swap_was, scrub, broke, repair, mend = [], False, False, False, "", []
        system = bool(part) and in_system(part)
        try:
            if part and not system and os.path.realpath(part) in swaps():
                swap_was = out(["swapoff", part])[0] == 0          # a swap part in use: off for the moment
            live = locate_all(d, ss)                              # as the mounted file system sees it now
            if part and not system:
                was = _unmount(part)
                after = locate_all(d, ss)                         # and as it is on the drive, unmounted
            else:
                after = live
            for sec in ss:
                done += 1
                say(f"@@STEP {done}/{total} sector {sec}")
                want, w, w2 = agreed[sec], live[sec], after[sec]
                if want == "repair":
                    fs = fstype(part) if part else ""
                    if (system or fs not in REPAIRABLE or w2.kind not in ("system", "unreadable")
                            or w.kind not in ("system", "unreadable")):
                        say(f"@@FIX {sec} skipped {w2.kind}: {w2.text}")
                        continue
                    r = rewrite(d, sec)
                    repair = repair or (r in ("fixed", "fine") and fs)
                    say(f"@@FIX {sec} {r} repair: {w2.text}")
                    continue
                if want not in WRITABLE or w.kind != want or (w2.kind != want and not (
                        w2.kind == "unreadable" and want in ("free", "file") and w.kind == want)):
                    # unmounted, the tool may not read a damaged neighbour any more: the live look decides
                    # for free / file only; anything else must agree twice
                    cur = w2 if w2.kind != want else w
                    say(f"@@FIX {sec} skipped {cur.kind}: {cur.text}")
                    continue
                if system and want == "free" and w.part:
                    w3 = locate_all(d, [sec])[sec]                # mounted and in use: once more right before
                    if w3.kind != "free":
                        say(f"@@FIX {sec} skipped {w3.kind}: {w3.text}")
                        continue
                fill = ntfs_backup_boot(part) if want == "boot-copy" else None
                if want == "boot-copy" and fill is None:
                    say(f"@@FIX {sec} skipped system: the boot sector's copy can't be read")
                    continue
                r = rewrite(d, sec, fill)
                scrub = scrub or (r == "fixed" and want == "meta-copy")
                if r == "fixed" and want == "file" and part and fstype(part) == "btrfs":
                    mend.append(w.text)
                broke = broke or (r == "fixed" and want == "boot-copy")
                say(f"@@FIX {sec} {r} {want}: {w.text}")
        except Fail as e:
            say(f"@@FAIL {e}")
            for sec in ss:
                say(f"@@FIX {sec} skipped busy: {e}")
        finally:
            out(["blockdev", "--flushbufs", d.path])
            if part:
                out(["blockdev", "--flushbufs", part])
            if repair:
                fs_repair(part, repair)
            if was or broke or repair:
                _remount(part, was)
            if swap_was:
                out(["swapon", part])
        if mend:
            mnt = next((t for t, _f, _o in mounts(part)), "")
            for rel in dict.fromkeys(mend):
                ok = bool(mnt) and btrfs_mend(mnt, rel)
                say(f"@@MEND {rel}" if ok else f"@@NOTE {rel}: Btrfs still marks its lost piece damaged")
        if scrub:
            mnt = next((t for t, _f, _o in mounts(part)), "")
            if mnt:
                say("@@NOTE scrub")
                rc, o = out(["btrfs", "scrub", "start", "-B", mnt], 7200)
                for line in o.splitlines()[-6:]:
                    say("  " + line)
    after_c = smart_counts(d.path)
    if after_c:
        say(f"@@SMART {after_c[0]} {after_c[1]}")
    return 0


# --- the plan ---------------------------------------------------------------------------------------

def main(plan_path: str, uid: str) -> int:
    try:
        with open(plan_path) as f:
            plan = json.load(f)
    except (OSError, ValueError):
        say("@@FAIL The plan couldn't be read.")
        return 1
    finally:
        try:
            os.unlink(plan_path)
        except OSError:
            pass
    disk = str(plan.get("disk", ""))
    if not re.fullmatch(r"/dev/(sd[a-z]{1,2}|hd[a-z]|vd[a-z]{1,2}|nvme\d+n\d+|mmcblk\d+|xvd[a-z])", disk) \
            or not os.path.exists(f"/sys/class/block/{sysname(disk)}/size"):
        say("@@FAIL That isn't a drive.")
        return 1
    d = Drive(disk)
    if d.size != int(plan.get("size") or -1) or (plan.get("serial") and serial_of(disk) != plan["serial"]):
        say("@@FAIL The drive changed since it was looked at (another drive in its place?). Look again.")
        return 1
    mode = plan.get("mode")
    if mode == "scan":
        how = plan.get("how") if plan.get("how") in ("full", "quick", "list") else "quick"
        given = sorted({int(x) for x in plan.get("sectors", []) if isinstance(x, int) and 0 <= x * 512 < d.size})
        bad = scan(d, how, given[:MAX_BAD])
        where = locate_all(d, bad) if bad else {}
        for s in bad:
            w = where[s]
            say(f"@@WHERE {s} {w.kind} {w.part or '-'} {w.text}")
        sc = smart_counts(disk)
        if sc:
            say(f"@@SMART {sc[0]} {sc[1]}")
        say(f"@@DONE {len(bad)}")
        return 0
    if mode == "fix":
        secs = {}
        for item in plan.get("sectors", []):
            if (isinstance(item, list) and len(item) == 2 and isinstance(item[0], int) and item[1] in WRITABLE
                    and 0 <= item[0] * 512 < d.size):
                secs[item[0]] = item[1]
        if not secs:
            say("@@FAIL Nothing to fix.")
            return 1
        return fix(d, sorted(secs.items()))
    say("@@FAIL Unknown plan.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
