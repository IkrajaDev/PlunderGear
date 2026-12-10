# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Holds, the root side: runs a plan of drive changes (holds.py wrote it) in order.

Started by the root helper as the action "holds-apply PLANFILE". Standard library only (runs as
`python3 -I`, as root). Every step is checked again here, against the drive as it is NOW:
  - the drive still has the size and serial the plan saw (a swapped USB stick stops it),
  - a changed part still starts where it did, with the size and file system the plan saw,
  - nothing of the running system (/, /boot, /home, swap in use ...) is ever touched,
  - file systems / sizes come from fixed lists and whole numbers only.
It stops at the first failure. Progress lines: "@@STEP n/total text" (the app shows them).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Optional, Tuple

MiB = 1024 * 1024
ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "HOME": "/root",
       "TERM": "dumb"}
FS = ("btrfs", "ext4", "xfs", "ntfs", "exfat", "vfat", "swap", "")
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/efi", "/home", "/usr", "/var", "/var/log", "/var/cache", "/opt",
                 "/srv", "/root")
GPT_TYPE = {"linux": "0FC63DAF-8483-4772-8E79-3D69D8477DE4", "swap": "0657FD6D-A4AB-43C4-84E5-0933C84B4F4F",
            "windows": "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7", "luks": "CA7D7CCB-63ED-4C53-861C-1742536059CC"}
DOS_TYPE = {"linux": "83", "swap": "82", "windows": "7", "fat": "c", "luks": "83"}
FSTAB = "/etc/fstab"
CRYPTTAB = "/etc/crypttab"
KEYS_DIR = "/etc/cryptsetup-keys.d"


class Fail(Exception):
    pass


def say(text: str):
    print(text, flush=True)


def run(argv: List[str], stdin: Optional[str] = None, check: bool = True, quiet: bool = False) -> str:
    """One tool, its output shown (never a password: those go on stdin)."""
    if not quiet:
        say("$ " + " ".join(argv))
    try:
        r = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=ENV, errors="replace")
    except OSError as e:
        raise Fail(f"{argv[0]}: {e}")
    out = (r.stdout + r.stderr).strip()
    if out and not quiet:
        for line in out.splitlines()[-40:]:
            say("  " + line)
    if check and r.returncode != 0:
        raise Fail(f"{os.path.basename(argv[0])} stopped with an error (code {r.returncode}).")
    return r.stdout


def settle():
    run(["udevadm", "settle", "--timeout=20"], check=False, quiet=True)


# --- what the drives look like now ------------------------------------------------------------------

def is_block(path: str) -> bool:
    import stat
    try:
        return bool(re.fullmatch(r"/dev/[A-Za-z0-9/_-]+", path)) and stat.S_ISBLK(os.stat(path).st_mode)
    except OSError:
        return False


def sysname(dev: str) -> str:
    return os.path.basename(os.path.realpath(dev))


def read_int(path: str) -> Optional[int]:
    try:
        with open(path) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def disk_size(disk: str) -> int:
    return (read_int(f"/sys/class/block/{sysname(disk)}/size") or 0) * 512


def disk_serial(disk: str) -> str:
    out = run(["lsblk", "-dn", "-o", "SERIAL", disk], check=False, quiet=True)
    return out.strip()


def part_of(disk: str, number: int) -> str:
    name = sysname(disk)
    sep = "p" if name[-1].isdigit() else ""
    return f"/dev/{name}{sep}{number}"


def part_number(part: str) -> int:
    n = read_int(f"/sys/class/block/{sysname(part)}/partition")
    if not n:
        raise Fail(f"{part} is not a partition.")
    return n


def part_start(part: str) -> int:
    return (read_int(f"/sys/class/block/{sysname(part)}/start") or -1) * 512


def part_size(part: str) -> int:
    return (read_int(f"/sys/class/block/{sysname(part)}/size") or 0) * 512


def parent_disk(part: str) -> str:
    real = os.path.realpath(f"/sys/class/block/{sysname(part)}")
    return "/dev/" + os.path.basename(os.path.dirname(real))


def logsec(disk: str) -> int:
    return read_int(f"/sys/class/block/{sysname(disk)}/queue/logical_block_size") or 512


def blkid(dev: str, tag: str) -> str:
    return run(["blkid", "-p", "-o", "value", "-s", tag, dev], check=False, quiet=True).strip()


def holders(dev: str) -> List[str]:
    """Open device-mapper devices on top of dev (an unlocked encrypted part)."""
    try:
        return ["/dev/mapper/" + open(f"/sys/class/block/{h}/dm/name").read().strip()
                for h in os.listdir(f"/sys/class/block/{sysname(dev)}/holders")]
    except OSError:
        return []


def mounts_of(dev: str) -> List[str]:
    out = run(["findmnt", "-rn", "-o", "TARGET", "-S", dev], check=False, quiet=True)
    return [m.replace("\\x20", " ") for m in out.split()]


def swaps() -> List[str]:
    try:
        with open("/proc/swaps") as f:
            return [os.path.realpath(line.split()[0]) for line in f.readlines()[1:] if line.strip()]
    except OSError:
        return []


def stacked_on(dev: str, depth: int = 0) -> List[str]:
    """Every device built on top of dev, all the way up: LUKS, LVM on LUKS, mdraid, dm on md ... (holders()
    gives only the first device-mapper layer - an LVM on LUKS root stood one layer too high for it)."""
    out: List[str] = []
    if depth > 8:
        return out
    try:
        names = os.listdir(f"/sys/class/block/{sysname(dev)}/holders")
    except OSError:
        return out
    for h in names:
        try:
            path = "/dev/mapper/" + open(f"/sys/class/block/{h}/dm/name").read().strip()
        except OSError:
            path = "/dev/" + h                      # md127 and other non-dm layers
        out.append(path)
        out += stacked_on(path, depth + 1)
    return out


def _system_target(m: str) -> bool:
    return m in SYSTEM_MOUNTS or m.startswith(("/boot", "/usr", "/var"))


def in_system(dev: str) -> bool:
    """True when dev, or anything built on top of it (LUKS, LVM, mdraid), is part of the running system -
    a member of a mounted multi-drive Btrfs too (findmnt names only one of its drives)."""
    devs = [dev] + stacked_on(dev)
    sw = swaps()
    for d in devs:
        if os.path.realpath(d) in sw:
            return True
        if any(_system_target(m) for m in mounts_of(d)):
            return True
        try:
            uuid = blkid(d, "UUID") if blkid(d, "TYPE") == "btrfs" else ""
        except Exception:
            uuid = ""
        if uuid:
            out = run(["findmnt", "-rn", "-o", "TARGET,UUID"], check=False, quiet=True)
            if any(len(w) == 2 and w[1] == uuid and _system_target(w[0].replace("\\x20", " "))
                   for w in (ln.split() for ln in out.splitlines())):
                return True
    return False


def disk_in_system(disk: str) -> bool:
    name = sysname(disk)
    try:
        parts = [p for p in os.listdir(f"/sys/class/block/{name}") if p.startswith(name)]
    except OSError:
        parts = []
    return in_system(disk) or any(in_system("/dev/" + p) for p in parts)


RELEASED = {"mounts": [], "mappers": []}     # put back at the end (those that still exist)
PASSWORDS: Dict[str, str] = {}               # LUKS UUID -> password given in the plan (stays after a move)


def release(dev: str):
    """Unmounted, swap off, encrypted part locked - before it is changed."""
    for top in holders(dev) + [dev]:
        for m in sorted(mounts_of(top), key=len, reverse=True):
            RELEASED["mounts"].append(m)
            run(["umount", m])
        if os.path.realpath(top) in swaps():
            run(["swapoff", top])
    for h in holders(dev):
        RELEASED["mappers"].append(os.path.basename(h))
        run(["cryptsetup", "close", os.path.basename(h)])


def put_back():
    """What was mounted before (and still has its line in /etc/fstab / crypttab) is mounted again."""
    if not RELEASED["mounts"] and not RELEASED["mappers"]:
        return
    run(["systemctl", "daemon-reload"], check=False, quiet=True)
    names = set()
    try:
        with open(CRYPTTAB) as f:
            names = {ln.split()[0] for ln in f if ln.split() and not ln.startswith("#")}
    except OSError:
        pass
    # never 'systemctl start systemd-cryptsetup@...': with a password line ('none') it waits for an
    # answer nobody gives and Apply hangs for good. Open it ourselves: key file, else the plan's password.
    for name in dict.fromkeys(RELEASED["mappers"]):
        if name not in names or os.path.exists(f"/dev/mapper/{name}"):
            continue
        dev, key = crypttab_entry(name)
        if not dev:
            continue
        try:
            if key and key not in ("none", "-") and os.path.isfile(key):
                run(["cryptsetup", "open", dev, name, "--key-file", key], check=False)
            elif PASSWORDS.get(blkid(dev, "UUID")):
                run(["cryptsetup", "open", dev, name, "--key-file", "-"], stdin=PASSWORDS[blkid(dev, "UUID")],
                    check=False)
            else:
                say(f"{name} stays locked - unlock it in Drives (it needs its password).")
        except Fail:
            pass
    settle()
    fstab_mounts = set()
    try:
        with open(FSTAB) as f:
            for ln in f:
                w = ln.split("#", 1)[0].split()
                if len(w) > 1:
                    fstab_mounts.add(w[1].replace("\\040", " "))
    except OSError:
        pass
    for m in dict.fromkeys(sorted(RELEASED["mounts"], key=len)):
        if m in fstab_mounts and not os.path.ismount(m):
            run(["mount", m], check=False)


def crypttab_entry(name: str) -> Tuple[str, str]:
    """(device path, key file field) of a crypttab line, '' when there is none."""
    try:
        with open(CRYPTTAB) as f:
            for ln in f:
                w = ln.split("#", 1)[0].split()
                if len(w) >= 2 and w[0] == name:
                    dev = w[1]
                    if dev.startswith("UUID="):
                        dev = run(["blkid", "-U", dev[5:]], check=False, quiet=True).strip()
                    elif dev.startswith("PARTUUID="):
                        dev = run(["blkid", "-t", dev, "-o", "device"], check=False, quiet=True).strip()
                    return (dev if dev and is_block(dev) else ""), (w[2] if len(w) > 2 else "none")
    except OSError:
        pass
    return "", ""


def reread(disk: str):
    """Tell the kernel about the new table; partx works also while another part is mounted."""
    settle()
    run(["blockdev", "--flushbufs", disk], check=False, quiet=True)
    run(["partx", "-u", disk], check=False, quiet=True)
    run(["partx", "-a", disk], check=False, quiet=True)
    settle()


# --- file systems --------------------------------------------------------------------------------

def tool_for(fs: str) -> str:
    return {"btrfs": "mkfs.btrfs", "ext4": "mkfs.ext4", "xfs": "mkfs.xfs", "ntfs": "mkntfs",
            "exfat": "mkfs.exfat", "vfat": "mkfs.fat", "swap": "mkswap"}.get(fs, "")


def mkfs(dev: str, fs: str, label: str):
    if fs == "":
        return
    lab = label or ""
    if fs == "btrfs":
        run(["mkfs.btrfs", "-f"] + (["-L", lab] if lab else []) + [dev])
    elif fs == "ext4":
        run(["mkfs.ext4", "-F", "-q"] + (["-L", lab[:16]] if lab else []) + [dev])
    elif fs == "xfs":
        run(["mkfs.xfs", "-f"] + (["-L", lab[:12]] if lab else []) + [dev])
    elif fs == "ntfs":
        run(["mkntfs", "-f", "-Q"] + (["-L", lab] if lab else []) + [dev])
    elif fs == "exfat":
        run(["mkfs.exfat"] + (["-L", lab[:15]] if lab else []) + [dev])
    elif fs == "vfat":
        run(["mkfs.fat", "-F", "32"] + (["-n", lab.upper()[:11]] if lab else []) + [dev])
    elif fs == "swap":
        run(["mkswap"] + (["-L", lab[:16]] if lab else []) + [dev])


def set_label(dev: str, fs: str, label: str):
    if fs == "btrfs":
        run(["btrfs", "filesystem", "label", dev, label])
    elif fs in ("ext4", "ext3", "ext2"):
        run(["e2label", dev, label[:16]])
    elif fs == "xfs":
        run(["xfs_admin", "-L", label[:12] or "--", dev])
    elif fs == "ntfs":
        run(["ntfslabel", "-f", dev, label])
    elif fs == "exfat":
        run(["exfatlabel", dev, label[:15]])
    elif fs == "vfat":
        run(["fatlabel", dev, label.upper()[:11]])
    elif fs == "swap":
        run(["swaplabel", "-L", label[:16], dev])
    elif fs == "crypto_LUKS":
        run(["cryptsetup", "config", "--label", label[:48], dev])
    else:
        raise Fail("This file system can't get a name here.")


def owner_fix(dev: str, fs: str, uid: int, gid: int):
    """A Linux file system's top folder belongs to the user - Steam and the file manager can write there."""
    if fs not in ("btrfs", "ext4", "xfs"):
        return
    tmp = tempfile.mkdtemp(prefix="plundergear-")
    try:
        run(["mount", dev, tmp])
        try:
            os.chown(tmp, uid, gid)
            os.chmod(tmp, 0o755)
            lost = os.path.join(tmp, "lost+found")
            if os.path.isdir(lost):
                pass                        # stays root's (fsck uses it)
        finally:
            run(["umount", tmp])
    finally:
        os.rmdir(tmp)


def fs_shrink(dev: str, fs: str, size: int):
    if fs in ("ext4", "ext3", "ext2"):
        run(["e2fsck", "-f", "-y", dev], check=False)
        run(["resize2fs", dev, f"{size // 1024}K"])
    elif fs == "btrfs":
        with temp_mount(dev) as m:
            run(["btrfs", "filesystem", "resize", f"{btrfs_devid(dev, m)}:{size}", m])
    elif fs == "ntfs":
        run(["ntfsresize", "--force", "--no-action", "-s", str(size), dev])
        run(["ntfsresize", "--force", "-s", str(size), dev], stdin="y\n")
    elif fs == "swap" or fs == "":
        pass
    else:
        raise Fail(f"{fs} can't be made smaller.")


def fs_grow(dev: str, fs: str):
    if fs in ("ext4", "ext3", "ext2"):
        run(["e2fsck", "-f", "-y", dev], check=False)
        run(["resize2fs", dev])
    elif fs == "btrfs":
        with temp_mount(dev) as m:
            run(["btrfs", "filesystem", "resize", f"{btrfs_devid(dev, m)}:max", m])
    elif fs == "xfs":
        with temp_mount(dev) as m:
            run(["xfs_growfs", m])
    elif fs == "ntfs":
        run(["ntfsresize", "--force", dev], stdin="y\n")
    elif fs in ("swap", ""):
        pass
    else:
        raise Fail(f"{fs} can't be made bigger.")


def btrfs_devid(dev: str, mountpoint: str) -> str:
    """Which drive of the Btrfs this part is: a plain 'resize <size>' changes drive 1 only - on a Btrfs over two
    drives, shrinking the 2nd part shrank the 1st drive's file system and then cut the 2nd part's data off."""
    want = os.path.realpath(dev)
    out = run(["btrfs", "filesystem", "show", "--raw", mountpoint], check=False, quiet=True)
    for line in out.splitlines():
        w = line.split()
        if len(w) >= 2 and w[0] == "devid" and os.path.realpath(w[-1]) == want:
            return w[1]
    raise Fail("Can't tell which drive of the Btrfs this part is - nothing changed.")


class temp_mount:
    def __init__(self, dev):
        self.dev = dev
        self.dir = ""

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="plundergear-")
        run(["mount", self.dev, self.dir])
        return self.dir

    def __exit__(self, *_a):
        run(["umount", self.dir], check=False)
        try:
            os.rmdir(self.dir)
        except OSError:
            pass


def type_for(fs: str, encrypt: bool, gpt: bool) -> str:
    if encrypt:
        kind = "luks"
    elif fs == "swap":
        kind = "swap"
    elif fs in ("ntfs", "exfat"):
        kind = "windows"
    elif fs == "vfat":
        kind = "windows" if gpt else "fat"
    else:
        kind = "linux"
    return GPT_TYPE[kind] if gpt else DOS_TYPE[kind]


def is_gpt(disk: str) -> bool:
    return blkid(disk, "PTTYPE") == "gpt"


def move_data(disk: str, src: int, dst: int, length: int):
    """Copies a part's bytes to its new place on the same drive. Left: from the front; right: from the back -
    so an overlap never overwrites what is still to be copied. Written through (fsync every 256 MiB)."""
    chunk = 8 * MiB
    # the whole drive and its parts keep separate caches: what a tool wrote through the part may not be in the
    # drive's cache yet (and an old read of the drive may still sit there) - write out and drop them all first
    run(["sync"], check=False, quiet=True)
    name = sysname(disk)
    for p in [disk] + ["/dev/" + x for x in os.listdir(f"/sys/class/block/{name}") if x.startswith(name)]:
        run(["blockdev", "--flushbufs", p], check=False, quiet=True)
    fd = os.open(disk, os.O_RDWR)
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError:
        pass
    try:
        order = range(0, length, chunk)
        if dst > src:
            order = reversed(list(order))
        done, last_pct, since_sync = 0, -1, 0
        for off in order:
            n = min(chunk, length - off)
            data = os.pread(fd, n, src + off)
            if len(data) != n:
                raise Fail("Reading the drive stopped early - nothing more done.")
            if os.pwrite(fd, data, dst + off) != n:
                raise Fail("Writing the drive stopped early.")
            done += n
            since_sync += n
            if since_sync >= 256 * MiB:
                os.fsync(fd)
                since_sync = 0
            pct = done * 100 // length
            if pct != last_pct:
                print(f"@@MOVE {pct}", flush=True)
                last_pct = pct
        os.fsync(fd)
    finally:
        os.close(fd)
    run(["blockdev", "--flushbufs", disk], check=False, quiet=True)


# --- boot stick -----------------------------------------------------------------------------------

def is_removable(disk: str) -> bool:
    """A USB stick / card reader: the kernel says removable, or the drive hangs on a USB port."""
    name = sysname(disk)
    if read_int(f"/sys/block/{name}/removable") == 1:
        return True
    try:
        return "/usb" in os.path.realpath(f"/sys/block/{name}")
    except OSError:
        return False


def open_image(path: str, uid: int, size: int) -> int:
    """The picture the user chose, opened safely: a plain file (no link, no device), one the user may read
    themselves - root never copies a file the user couldn't read (like /etc/shadow) onto a stick."""
    if not os.path.isabs(path):
        raise Fail("The picture's place is not a full path.")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e:
        raise Fail(f"The picture can't be opened ({e.strerror}).")
    st = os.fstat(fd)
    import stat as _st
    ok = _st.S_ISREG(st.st_mode) and (st.st_uid == uid or st.st_mode & 0o004)
    # every folder on the way must let the user in too
    d = os.path.dirname(path)
    while ok and d not in ("", "/"):
        try:
            ds = os.stat(d)
        except OSError:
            ok = False
            break
        ok = ds.st_uid == uid or bool(ds.st_mode & 0o001)
        d = os.path.dirname(d)
    if not ok:
        os.close(fd)
        raise Fail("That file is not one of yours - only your own pictures are written to a stick.")
    if st.st_size != size:
        os.close(fd)
        raise Fail("The picture changed since it was picked - pick it again.")
    return fd


def write_image(src_fd: int, disk: str, size: int):
    """The picture byte for byte onto the drive, then read back and compared (sha256 both ways)."""
    import hashlib
    chunk = 4 * MiB
    h_src = hashlib.sha256()
    out = os.open(disk, os.O_WRONLY | os.O_EXCL | os.O_CLOEXEC)
    try:
        done, last, since = 0, -1, 0
        while done < size:
            data = os.read(src_fd, min(chunk, size - done))
            if not data:
                raise Fail("Reading the picture stopped early.")
            h_src.update(data)
            view = memoryview(data)
            while view:
                n = os.write(out, view)
                view = view[n:]
            done += len(data)
            since += len(data)
            if since >= 128 * MiB:
                os.fsync(out)
                since = 0
            pct = done * 100 // size
            if pct != last:
                print(f"@@WRITE {pct}", flush=True)
                last = pct
        os.fsync(out)
    finally:
        os.close(out)
    say("Checking the stick: reading it back")
    run(["blockdev", "--flushbufs", disk], check=False, quiet=True)
    fd = os.open(disk, os.O_RDONLY | os.O_CLOEXEC)
    try:
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass
        h_dst = hashlib.sha256()
        done, last = 0, -1
        while done < size:
            data = os.pread(fd, min(chunk, size - done), done)
            if not data:
                raise Fail("Reading the stick back stopped early - it may be broken.")
            h_dst.update(data)
            done += len(data)
            pct = done * 100 // size
            if pct != last:
                print(f"@@VERIFY {pct}", flush=True)
                last = pct
    finally:
        os.close(fd)
    if h_src.digest() != h_dst.digest():
        raise Fail("The stick does not read back what was written - it may be broken or fake. Try another one.")
    say("The stick reads back exactly the picture.")


# --- LUKS ---------------------------------------------------------------------------------------

def luks_open(part: str, name: str, passphrase: str) -> str:
    run(["cryptsetup", "open", part, name, "--key-file", "-"], stdin=passphrase)
    settle()
    return f"/dev/mapper/{name}"


def luks_format(part: str, passphrase: str, label: str):
    if len(passphrase) < 1:
        raise Fail("No password given for the encryption.")
    run(["cryptsetup", "luksFormat", "--type", "luks2", "--batch-mode"] + (["--label", label[:48]] if label else [])
        + [part, "--key-file", "-"], stdin=passphrase)


def luks_offset(part: str) -> int:
    out = run(["cryptsetup", "luksDump", part], check=False, quiet=True)
    m = re.search(r"offset:\s*(\d+)\s*\[bytes\]", out)
    return int(m.group(1)) if m else 16 * MiB


# --- fstab / crypttab ---------------------------------------------------------------------------

def backup(path: str):
    if not os.path.exists(path):
        return
    stamp = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, f"{path}.plundergear-{stamp}")
    olds = sorted(f for f in os.listdir(os.path.dirname(path)) if f.startswith(os.path.basename(path) + ".plundergear-"))
    for f in olds[:-3]:                                 # the last 3 backups are kept
        try:
            os.unlink(os.path.join(os.path.dirname(path), f))
        except OSError:
            pass


def table_drop(path: str, specs: List[str], mountpoint: str = "") -> bool:
    """Lines naming one of specs (or that mount point) taken out. True if any was."""
    if not os.path.exists(path):
        return False
    with open(path) as f:
        lines = f.readlines()
    keep, dropped = [], False
    for line in lines:
        words = line.split("#", 1)[0].split()
        hit = words and (any(s and s in words for s in specs) or (mountpoint and len(words) > 1
                                                                    and words[1] == mountpoint and path == FSTAB))
        if hit:
            keep.append("# " + line if not line.startswith("#") else line)   # kept as a comment
            dropped = True
        else:
            keep.append(line)
    if dropped:
        backup(path)
        write_atomic(path, "".join(keep))
    return dropped


def write_atomic(path: str, text: str):
    mode = os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o644
    tmp = path + ".plundergear-new"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def fstab_add(line: str):
    with open(FSTAB) as f:
        text = f.read()
    new = text + ("" if text.endswith("\n") else "\n") + line + "\n"
    tmp = FSTAB + ".plundergear-check"
    with open(tmp, "w") as f:
        f.write(line + "\n")                        # only the new line is judged
    try:
        out = subprocess.run(["findmnt", "--verify", "--tab-file", tmp], capture_output=True, text=True,
                             env=ENV).stdout
    finally:
        os.unlink(tmp)
    if "[E]" in out:
        say(out)
        raise Fail("The new /etc/fstab line was refused by findmnt --verify - nothing was written.")
    backup(FSTAB)
    write_atomic(FSTAB, new)


def mount_options(fs: str, uid: int, gid: int) -> (str, str):
    """(type for fstab, options). nofail + a short wait: the computer starts even when the drive is gone."""
    base = "nofail,x-systemd.device-timeout=10s"
    if fs == "btrfs":
        return "btrfs", f"defaults,noatime,compress=zstd,{base}"
    if fs in ("ext4", "xfs", "ext3", "ext2"):
        return fs, f"defaults,noatime,{base}"
    if fs == "ntfs":
        return "ntfs3", f"uid={uid},gid={gid},windows_names,noatime,{base}"
    if fs == "exfat":
        return "exfat", f"uid={uid},gid={gid},umask=022,noatime,{base}"
    if fs == "vfat":
        return "vfat", f"uid={uid},gid={gid},umask=022,noatime,utf8,{base}"
    if fs == "swap":
        return "swap", "defaults,nofail"
    raise Fail(f"{fs or 'An empty part'} can't be mounted.")


def luks_slots(part: str) -> int:
    out = run(["cryptsetup", "luksDump", part], check=False, quiet=True)
    n = len(re.findall(r"^Key Slot \d+: ENABLED", out, re.M))            # LUKS1
    if "Keyslots:" in out:                                                 # LUKS2
        block = out.split("Keyslots:", 1)[1].split("Tokens:", 1)[0]
        n = len(re.findall(r"^\s+\d+: luks2", block, re.M))
    return n


def make_mountpoint(mp: str, uid: int, gid: int):
    """The folders up to the mount point; inside the user's home the new ones are the user's (made by root they
    were root's, and the user could not put anything beside the mounted part in them)."""
    home = ""
    m = re.match(r"(/home/[^/]+)/", mp)
    if m:
        home = m.group(1)
    made = []
    d = mp
    while d and d != "/" and not os.path.lexists(d):
        made.append(d)
        d = os.path.dirname(d)
    os.makedirs(mp, exist_ok=True)
    for d in made:
        if home and d.startswith(home + "/"):
            try:
                os.lchown(d, uid, gid)
            except OSError:
                pass


def safe_mountpoint(mp: str) -> bool:
    # no control characters anywhere (a newline would be a line of its own in /etc/fstab)
    return (bool(re.fullmatch(r"/(mnt|media|srv|data|games|home/[^/\x00-\x1f\x7f]+)(/[A-Za-z0-9._ -]+)*", mp))
            and "/../" not in mp + "/" and not mp.endswith("/..") and mp not in SYSTEM_MOUNTS)


# --- the steps ------------------------------------------------------------------------------------

class Runner:
    def __init__(self, plan: Dict):
        self.uid = int(plan["uid"])
        self.gid = int(plan["gid"])
        self.ops = plan["ops"]
        self.new: Dict[str, str] = {}             # "new:N" -> the device the plan made

    def dev(self, target: str) -> str:
        if target.startswith("new:"):
            if target not in self.new:
                raise Fail("A new part this step needs was not made.")
            return self.new[target]
        return target

    def check_disk(self, op: Dict):
        disk = op["disk"]
        if not is_block(disk) or not os.path.isdir(f"/sys/block/{sysname(disk)}"):
            raise Fail(f"{disk} is not a drive.")
        if op.get("disk_size") and disk_size(disk) != int(op["disk_size"]):
            raise Fail(f"{disk} is not the drive it was (other size) - was a drive swapped? Nothing more done.")
        if op.get("disk_serial") and disk_serial(disk) != op["disk_serial"]:
            raise Fail(f"{disk} is not the drive it was (other serial) - was a drive swapped? Nothing more done.")

    def remember_password(self, op: Dict):
        pw = (op.get("params") or {}).get("passphrase")
        if pw and not op.get("target", "new:").startswith("new:"):
            try:
                uuid = blkid(self.dev(op["target"]), "UUID")
            except Exception:
                uuid = ""
            if uuid:
                PASSWORDS[uuid] = pw

    def op_drives_polkit(self, op):
        """Own password no longer asked for drives inside the computer (polkit rule, wheel only)."""
        os.makedirs(os.path.dirname(POLKIT_RULE_PATH), exist_ok=True)
        write_atomic(POLKIT_RULE_PATH, POLKIT_RULE)
        os.chmod(POLKIT_RULE_PATH, 0o644)
        say("Drives inside the computer open without your own password now.")

    def check_part(self, op: Dict, part: str):
        if not is_block(part) or parent_disk(part) != os.path.realpath(op["disk"]) and \
                sysname(parent_disk(part)) != sysname(op["disk"]):
            raise Fail(f"{part} is not on {op['disk']}.")
        if in_system(part):
            raise Fail(f"{part} is part of the running system - it is never changed.")
        exp = op.get("expect")
        if exp and not op["target"].startswith("new:"):
            if part_start(part) != int(exp["start"]) or part_size(part) != int(exp["size"]):
                raise Fail(f"{part} has changed since the plan was made - nothing more done.")
            if exp.get("uuid") and blkid(part, "UUID") and blkid(part, "UUID") != exp["uuid"]:
                raise Fail(f"{part} holds something else than when the plan was made - nothing more done.")

    def go(self) -> int:
        total = len(self.ops)
        for i, op in enumerate(self.ops, 1):
            kind = op.get("kind")
            say(f"@@STEP {i}/{total} {STEP_TEXT.get(kind, kind)}")
            try:
                if kind not in NO_DISK:
                    self.check_disk(op)
                self.remember_password(op)
                getattr(self, "op_" + kind.replace("-", "_"))(op)
            except Fail as e:
                put_back()
                say(f"@@FAIL {i}/{total} {e}")
                return 1
            except (KeyError, ValueError, TypeError) as e:
                put_back()
                say(f"@@FAIL {i}/{total} The plan was not understood ({e}).")
                return 1
            settle()
        put_back()
        say(f"@@DONE {total}")
        return 0

    # each op ------------------------------------------------------------------------------------
    def op_table(self, op):
        disk = op["disk"]
        if disk_in_system(disk):
            raise Fail("This drive holds the running system - its partition table is never replaced.")
        pt = op["params"].get("pttype", "gpt")
        if pt not in ("gpt", "dos"):
            raise Fail("Unknown partition table type.")
        name = sysname(disk)
        for p in sorted(os.listdir(f"/sys/class/block/{name}")):
            if p.startswith(name):
                self.forget("/dev/" + p)
                release("/dev/" + p)
        release(disk)
        run(["wipefs", "-a", disk])
        run(["sfdisk", "--wipe", "always", disk], stdin=f"label: {pt}\n")
        reread(disk)

    def op_image(self, op):
        """Boot stick: an ISO picture written over a whole USB stick."""
        disk, pr = op["disk"], op["params"]
        if disk_in_system(disk):
            raise Fail("This drive holds the running system - nothing is written to it.")
        if not is_removable(disk):
            raise Fail("Boot sticks are made only on USB sticks and memory cards, never on a drive inside the computer.")
        size = int(pr["size"])
        if size <= 0 or size > disk_size(disk):
            raise Fail("The picture is bigger than the stick.")
        src = open_image(pr["image"], self.uid, size)
        try:
            name = sysname(disk)
            for p in sorted(os.listdir(f"/sys/class/block/{name}")):
                if p.startswith(name):
                    self.forget("/dev/" + p)
                    release("/dev/" + p)
            release(disk)
            run(["wipefs", "-a", disk])           # old tables (also the backup GPT at the end) gone
            say(f"Writing {os.path.basename(pr['image'])} - don't pull the stick out.")
            write_image(src, disk, size)
        finally:
            os.close(src)
        reread(disk)

    def op_create(self, op):
        disk, pr = op["disk"], op["params"]
        fs = pr.get("fs", "")
        if fs not in FS:
            raise Fail("Unknown file system.")
        sec = logsec(disk)
        start, size = int(pr["start"]), int(pr["size"])
        if start % MiB or size % MiB or start < MiB or size < MiB or start + size > disk_size(disk):
            raise Fail("The new part's place is not on the drive.")
        enc = bool(pr.get("encrypt"))
        t = type_for(fs, enc, is_gpt(disk))
        before = set(os.listdir(f"/sys/class/block/{sysname(disk)}"))
        line = f"start={start // sec}, size={size // sec}, type={t}"
        if pr.get("label") and is_gpt(disk):
            line += ', name="' + re.sub(r'[^A-Za-z0-9 ._-]', "", pr["label"])[:36] + '"'
        run(["sfdisk", "--append", "--no-reread", "--wipe-partitions", "always", disk], stdin=line + "\n")
        reread(disk)
        made = None
        for p in sorted(set(os.listdir(f"/sys/class/block/{sysname(disk)}")) - before) or \
                os.listdir(f"/sys/class/block/{sysname(disk)}"):
            if p.startswith(sysname(disk)) and part_start("/dev/" + p) == start:
                made = "/dev/" + p
        if not made:
            raise Fail("The new part was made, but the computer doesn't see it yet - restart and look again.")
        self.new[op["target"]] = made
        run(["wipefs", "-a", made], check=False)
        self.make_fs(made, fs, pr.get("label", ""), enc, pr.get("passphrase", ""))
        if pr.get("mountpoint"):
            self.at_start(made, pr)

    def op_delete(self, op):
        part = self.dev(op["target"])
        self.check_part(op, part)
        n = part_number(part)
        self.forget(part)
        release(part)
        run(["wipefs", "-a", part], check=False)
        run(["sfdisk", "--no-reread", "--delete", op["disk"], str(n)])
        run(["partx", "-d", "--nr", str(n), op["disk"]], check=False, quiet=True)
        reread(op["disk"])

    def op_format(self, op):
        part, pr = self.dev(op["target"]), op["params"]
        fs = pr.get("fs", "")
        if fs not in FS:
            raise Fail("Unknown file system.")
        self.check_part(op, part)
        self.forget(part)
        release(part)
        run(["wipefs", "-a", part])
        if op["disk"] != part:                     # a file system right on a USB stick has no part type
            disk = op["disk"]
            run(["sfdisk", "--no-reread", "--part-type", disk, str(part_number(part)),
                 type_for(fs, bool(pr.get("encrypt")), is_gpt(disk))], check=False)
            reread(disk)
        self.make_fs(part, fs, pr.get("label", ""), bool(pr.get("encrypt")), pr.get("passphrase", ""))
        if pr.get("mountpoint"):
            self.at_start(part, pr)

    def make_fs(self, part: str, fs: str, label: str, enc: bool, passphrase: str):
        if enc:
            luks_format(part, passphrase, label)
            settle()
            inner = luks_open(part, "plundergear-new", passphrase)
            try:
                mkfs(inner, fs, label)
                owner_fix(inner, fs, self.uid, self.gid)
            finally:
                run(["cryptsetup", "close", "plundergear-new"], check=False)
        else:
            mkfs(part, fs, label)
            owner_fix(part, fs, self.uid, self.gid)
        settle()

    def op_label(self, op):
        part, label = self.dev(op["target"]), op["params"]["label"]
        if not re.fullmatch(r"[^\x00-\x1f/\\]{0,128}", label):
            raise Fail("That name has characters a drive name can't hold.")
        self.check_part(op, part)
        fs = blkid(part, "TYPE")
        if fs == "crypto_LUKS":
            mapped = holders(part)
            if mapped:
                inner_fs = blkid(mapped[0], "TYPE")
                was = mounts_of(mapped[0])
                if inner_fs in ("ntfs", "exfat", "vfat", "xfs", "swap") and was:
                    release(part)
                    raise Fail("Unmount it first, then rename.")
                set_label(mapped[0], inner_fs, label)
            run(["cryptsetup", "config", "--label", label[:48], part], check=False)
            return
        if fs in ("ntfs", "exfat", "vfat", "xfs") and mounts_of(part):
            for m in sorted(mounts_of(part), key=len, reverse=True):
                run(["umount", m])
        set_label(part, fs, label)

    def op_resize(self, op):
        disk, part, pr = op["disk"], self.dev(op["target"]), op["params"]
        self.check_part(op, part)
        sec = logsec(disk)
        new_start, new_size = int(pr["start"]), int(pr["size"])
        old_start, old_size = part_start(part), part_size(part)
        if new_start % MiB or new_size % MiB or new_size < MiB or new_start < MiB or \
                new_start + new_size > disk_size(disk):
            raise Fail("The new size / place is not on the drive.")
        # the new place may only use this part's own room and free space
        name = sysname(disk)
        for p in os.listdir(f"/sys/class/block/{name}"):
            other = "/dev/" + p
            if p.startswith(name) and other != part and read_int(f"/sys/class/block/{p}/partition"):
                s, z = part_start(other), part_size(other)
                if new_start < s + z and s < new_start + new_size:
                    raise Fail("The new place overlaps another part.")
        fs = blkid(part, "TYPE")
        n = part_number(part)
        enc = fs == "crypto_LUKS"
        release(part)
        inner_fs, off = "", 0
        if enc:
            off = luks_offset(part)
        # 1. smaller: the file system first, then the part
        if new_size < old_size:
            if enc:
                inner = luks_open(part, "plundergear-resize", pr.get("passphrase", ""))
                try:
                    inner_fs = blkid(inner, "TYPE")
                    if inner_fs not in ("btrfs", "ext4", "ext3", "ext2", "ntfs", "swap", ""):
                        raise Fail(f"{inner_fs} inside can't be made smaller.")
                    fs_shrink(inner, inner_fs, new_size - off)
                    run(["cryptsetup", "resize", "plundergear-resize", "--size", str((new_size - off) // 512)],
                        stdin=pr.get("passphrase", ""))
                finally:
                    run(["cryptsetup", "close", "plundergear-resize"], check=False)
            else:
                fs_shrink(part, fs, new_size)
            run(["sfdisk", "--no-reread", "--wipe", "never", "--wipe-partitions", "never", "-N", str(n), disk], stdin=f"start={old_start // sec}, size={new_size // sec}\n")
            reread(disk)
            if fs == "swap":
                run(["mkswap", "-U", blkid(part, "UUID") or "random", part])
            old_size = new_size
        # 2. moved: the data goes with it (sfdisk copies it)
        if new_start != old_start:
            say("Moving the data - this can take a long time. Don't switch off the computer.")
            move_data(disk, old_start, new_start, old_size)
            run(["sfdisk", "--no-reread", "--wipe", "never", "--wipe-partitions", "never", "-N", str(n), disk],
                stdin=f"start={new_start // sec}, size={old_size // sec}\n")
            reread(disk)
        # 3. bigger: the part first, then the file system
        if new_size > old_size:
            run(["sfdisk", "--no-reread", "--wipe", "never", "--wipe-partitions", "never", "-N", str(n), disk], stdin=f"start={new_start // sec}, size={new_size // sec}\n")
            reread(disk)
            if enc:
                inner = luks_open(part, "plundergear-resize", pr.get("passphrase", ""))
                try:
                    run(["cryptsetup", "resize", "plundergear-resize"], stdin=pr.get("passphrase", ""))
                    fs_grow(inner, blkid(inner, "TYPE"))
                finally:
                    run(["cryptsetup", "close", "plundergear-resize"], check=False)
            elif fs == "swap":
                run(["mkswap", "-U", blkid(part, "UUID") or "random", part])
            else:
                fs_grow(part, fs)

    def op_check(self, op):
        """Looks only (nothing is changed) - or, with params.repair, repairs. The outcome goes back to the app as
        one '@@CHECK {json}' line: what was looked at, the problems found, whether a repair here can help."""
        part = self.dev(op["target"])
        self.check_part(op, part)
        fs = blkid(part, "TYPE")
        repair = bool(op.get("params", {}).get("repair"))
        release(part)
        res = {"part": part, "label": blkid(part, "LABEL"), "fs": fs, "repair": repair, "ok": True,
               "fixable": False, "looked": [], "problems": [], "fixed": [], "advice": ""}

        def rc_out(argv):
            say("$ " + " ".join(argv))
            try:
                r = subprocess.run(argv, capture_output=True, text=True, env=ENV, errors="replace")
            except OSError as e:
                raise Fail(f"{argv[0]}: {e}")
            out = (r.stdout + r.stderr).strip()
            for line in out.splitlines()[-40:]:
                say("  " + line)
            return r.returncode, out

        def problem_lines(out, words):
            lines = [l.strip() for l in out.splitlines()
                     if any(w in l.lower() for w in words) and l.strip()]
            return list(dict.fromkeys(lines))[:12]

        if fs in ("ext4", "ext3", "ext2"):
            res["looked"] = ["the file system's structure: inodes, blocks, folders, links, counts (e2fsck, full pass)"]
            rc, out = rc_out(["e2fsck", "-f", "-y" if repair else "-n", part])
            if repair:
                res["ok"] = rc in (0, 1, 2)
                res["fixed"] = ["Errors were found and repaired."] if rc in (1, 2) else []
                if rc >= 4:
                    res["problems"] = problem_lines(out, ("error", "corrupt", "bad", "illegal", "wrong"))
                    res["advice"] = "Some errors could not be repaired. Copy what you need off this part."
            else:
                res["ok"] = rc == 0
                if rc:
                    res["problems"] = problem_lines(out, ("error", "corrupt", "bad", "illegal", "wrong", "fix?",
                                                          "free", "count", "differences")) or ["e2fsck found errors."]
                    res["fixable"] = True
        elif fs == "btrfs":
            res["looked"] = ["the file system's structure (btrfs check, read-only)",
                             "every block against its checksum (btrfs scrub" + ("" if repair else ", read-only") + ")"]
            rc1, out1 = rc_out(["btrfs", "check", "--readonly", part])
            if rc1:
                res["ok"] = False
                res["problems"] += problem_lines(out1, ("error", "corrupt", "mismatch", "bad", "fail")) or \
                    ["The structure check found errors."]
                res["advice"] = ("Structure errors are not repaired here (btrfs check --repair can make things "
                                 "worse). Copy what you need off it and format it again.")
            with temp_mount(part) as m:
                rc2, out2 = rc_out(["btrfs", "scrub", "start", "-B"] + ([] if repair else ["-r"]) + [m])
            errs = re.search(r"Error summary:\s*(.*)", out2)
            summary = errs.group(1).strip() if errs else ""
            if summary and "no errors found" not in summary:
                res["ok"] = False
                res["problems"].append(f"Blocks that don't match their checksum: {summary}")
                res["fixable"] = not repair and not rc1
                if repair:
                    res["fixed"] = ["Scrub rewrote the damaged blocks it had a good second copy of."]
                    if "uncorrectable" in out2 and not re.search(r"uncorrectable:\s*0\b", out2):
                        res["advice"] = ("Some blocks had no good copy - the files using them are damaged. "
                                         "Copy what you need off it.")
        elif fs == "xfs":
            res["looked"] = ["the file system's structure (xfs_repair" + ("" if repair else " -n, look only") + ")"]
            rc, out = rc_out(["xfs_repair"] + ([] if repair else ["-n"]) + [part])
            res["ok"] = rc == 0
            if rc and not repair:
                res["problems"] = problem_lines(out, ("error", "corrupt", "bad", "would", "disconnected")) or \
                    ["xfs_repair found problems."]
                res["fixable"] = True
            elif repair and rc == 0:
                res["fixed"] = ["xfs_repair went through it."]
        elif fs == "ntfs":
            res["looked"] = ["the Windows file system's boot sectors, master file table and its 'dirty' mark (ntfsfix)"]
            rc, out = rc_out(["ntfsfix"] + ([] if repair else ["-n"]) + [part])
            low = out.lower()
            bad = rc != 0 or "failed" in low or "corrupt" in low or "dirty" in low or "inconsistent" in low
            if repair:
                res["ok"] = rc == 0
                res["fixed"] = ["The common errors were fixed; Windows does a full check at its next start."] if rc == 0 else []
            else:
                res["ok"] = not bad
                if bad:
                    res["problems"] = problem_lines(out, ("fail", "corrupt", "dirty", "inconsistent", "error")) or \
                        ["ntfsfix reports a problem."]
                    res["fixable"] = True
                    res["advice"] = "For a full repair start Windows once (it checks the drive itself)."
        elif fs in ("exfat", "vfat"):
            tool = "fsck.exfat" if fs == "exfat" else "fsck.fat"
            res["looked"] = [f"the file system's tables, folders and free space ({tool})"]
            flags = (["-y"] if fs == "exfat" else ["-a", "-w"]) if repair else ["-n"]
            rc, out = rc_out([tool] + flags + [part])
            if repair:
                res["ok"] = rc in (0, 1)
                res["fixed"] = ["Errors were found and repaired."] if rc == 1 else []
            else:
                res["ok"] = rc == 0
                if rc:
                    res["problems"] = problem_lines(out, ("error", "corrupt", "bad", "dirty", "not", "differ",
                                                          "invalid", "fix", "wrong")) or [f"{tool} found errors."]
                    res["fixable"] = True
        else:
            raise Fail("This one can't be checked here.")
        if repair:
            if fs == "vfat":
                self._fat_backup_sector(part)
            # what is left: look once more (look only) and report that
            again = dict(op, params={**op.get("params", {}), "repair": False, "_again": True})
            left = self._look_again(again)
            res["ok"] = left["ok"]
            res["problems"] = left["problems"]
            res["fixable"] = False
            if not left["ok"] and not res["advice"]:
                res["advice"] = "Some of it could not be repaired here. Copy what you need off this part."
        if op.get("params", {}).get("_again"):
            self._last_look = res
            return
        say("@@CHECK " + json.dumps(res))

    def _look_again(self, op) -> dict:
        self._last_look = {"ok": True, "problems": []}
        self.op_check(op)
        return self._last_look

    @staticmethod
    def _fat_backup_sector(part):
        """FAT32 keeps a copy of its start sector (where BPB_BkBootSec says). fsck.fat -a leaves a differing copy
        alone; like its interactive 'copy original to backup', the original is written over the copy."""
        try:
            with open(part, "r+b", buffering=0) as f:
                boot = f.read(512)
                if boot[510:512] != b"\x55\xaa" or boot[82:87] != b"FAT32":
                    return
                bk = int.from_bytes(boot[50:52], "little")
                if not 0 < bk < 32:
                    return
                f.seek(bk * 512)
                if f.read(512) != boot:
                    f.seek(bk * 512)
                    f.write(boot)
                    os.fsync(f.fileno())
                    say("  the backup start sector was replaced by the original")
        except OSError as e:
            say(f"  backup start sector left as it is: {e}")

    def op_mount(self, op):
        part, pr = self.dev(op["target"]), op["params"]
        self.check_part(op, part)
        if not pr.get("mountpoint"):
            self.forget(part)
            return
        self.at_start(part, pr)

    # fstab ----------------------------------------------------------------------------------------
    def forget(self, part: str):
        """Its lines in /etc/fstab and /etc/crypttab out (when it is deleted, formatted or unmounted for good)."""
        specs = []
        uuid, puuid = blkid(part, "UUID"), blkid(part, "PART_ENTRY_UUID")
        if uuid:
            specs.append(f"UUID={uuid}")
        if puuid:
            specs.append(f"PARTUUID={puuid}")
        specs.append(part)
        for h in holders(part):
            specs.append(h)
            iu = blkid(h, "UUID")
            if iu:
                specs.append(f"UUID={iu}")
        if blkid(part, "TYPE") == "crypto_LUKS" and os.path.exists(CRYPTTAB):
            with open(CRYPTTAB) as f:
                for line in f:
                    w = line.split("#", 1)[0].split()
                    if len(w) >= 2 and w[1] in specs:
                        specs.append(f"/dev/mapper/{w[0]}")
                        keyf = os.path.join(KEYS_DIR, f"{w[0]}.key")
                        if os.path.isfile(keyf):
                            # its key slot goes too: each new mount point added one, and a full header
                            # (8 slots in LUKS1) refused the next - never the last slot (the password's stays)
                            if luks_slots(part) > 1:
                                run(["cryptsetup", "luksRemoveKey", part, keyf], check=False)
                            try:
                                os.unlink(keyf)
                            except OSError:
                                pass
            table_drop(CRYPTTAB, specs)
        if table_drop(FSTAB, specs):
            run(["systemctl", "daemon-reload"], check=False)

    def at_start(self, part: str, pr: Dict):
        mp = pr.get("mountpoint", "")
        if not safe_mountpoint(mp):
            raise Fail(f"{mp} can't be used as a mount point (pick one under /mnt, /media or your home).")
        self.forget(part)
        fs = blkid(part, "TYPE")
        spec = f"UUID={blkid(part, 'UUID')}"
        crypt_opts = luks_uuid = ""
        if fs == "crypto_LUKS":
            name = re.sub(r"[^A-Za-z0-9_-]", "", os.path.basename(mp)) or "data"
            name = f"plundergear-{name}"
            luks_uuid = blkid(part, "UUID")
            key = "none"
            # with a password: NOT opened while the computer starts - the boot-time password question is
            # hidden on a KDE desktop (the console agent stops before it is asked) and waits for ever, so
            # the login screen never comes. noauto keeps the name + mount point: clicking it in Dolphin /
            # Holds asks the password (KDE window) and mounts it at its folder.
            crypt_opts = "luks,nofail" if pr.get("unlock") == "key" else "luks,noauto"
            if pr.get("unlock") == "key":
                os.makedirs(KEYS_DIR, mode=0o700, exist_ok=True)
                key = os.path.join(KEYS_DIR, f"{name}.key")
                with open(key, "wb") as f:
                    os.fchmod(f.fileno(), 0o400)
                    f.write(os.urandom(512))
                run(["cryptsetup", "luksAddKey", part, key, "--key-file", "-"], stdin=pr.get("passphrase", ""))
            with open(CRYPTTAB, "a+") as f:
                f.seek(0)
                old = f.read()
            backup(CRYPTTAB)
            write_atomic(CRYPTTAB, old + ("" if not old or old.endswith("\n") else "\n") +
                         f"{name}  UUID={luks_uuid}  {key}  {crypt_opts}\n")
            mapped = holders(part)
            if not mapped:
                mapped = [luks_open(part, name, pr.get("passphrase", ""))]
            inner = mapped[0]
            fs = blkid(inner, "TYPE")
            spec = f"/dev/mapper/{name}" if os.path.basename(inner) == name else f"UUID={blkid(inner, 'UUID')}"
        typ, opts = mount_options(fs, self.uid, self.gid)
        if spec.startswith("/dev/mapper/") and "noauto" in crypt_opts:
            opts = "noauto," + opts      # opened by hand (password): mounted by hand at its folder too
        if spec.startswith("/dev/mapper/"):
            # /etc/crypttab is root-only: this lets the app (as the user) tie the line to its locked part
            opts += f",x-plundergear-luks={luks_uuid}"
        if typ == "swap":
            fstab_add(f"{spec}  none  swap  {opts}  0 0")
            run(["systemctl", "daemon-reload"], check=False)
            run(["swapon", "-a"], check=False)
            return
        make_mountpoint(mp, self.uid, self.gid)
        fstab_add(f"{spec}  {mp.replace(' ', chr(92) + '040')}  {typ}  {opts}  0 {2 if fs in ('ext4', 'xfs') else 0}")
        run(["systemctl", "daemon-reload"], check=False)
        target = holders(part)[0] if fs and holders(part) else part
        for m in mounts_of(target):
            if m != mp:
                run(["umount", m], check=False)
        if mp not in mounts_of(target):
            run(["mount", mp])
        if fs in ("btrfs", "ext4", "xfs"):
            st = os.stat(mp)
            if st.st_uid == 0 and pr.get("owner", True):
                os.chown(mp, self.uid, self.gid)


POLKIT_RULE_PATH = "/etc/polkit-1/rules.d/50-plundergear-drives.rules"
# same text as plundergear/assets/polkit/50-plundergear-drives.rules (written only when the user turns it on)
POLKIT_RULE = """// PlunderGear (Holds): an administrator (wheel) sitting at the computer opens and mounts drives inside
// it without typing their own password again - an encrypted drive still asks for its own password.
// Ubuntu does the same for its admins. Remove this file to be asked again.
polkit.addRule(function(action, subject) {
    var ids = ["org.freedesktop.udisks2.filesystem-mount-system",
               "org.freedesktop.udisks2.encrypted-unlock-system",
               "org.freedesktop.udisks2.encrypted-unlock-crypttab",
               "org.freedesktop.udisks2.filesystem-unmount-others"];
    if (ids.indexOf(action.id) >= 0 && subject.local && subject.active && subject.isInGroup("wheel")) {
        return polkit.Result.YES;
    }
});
"""
NO_DISK = ("drives-polkit",)

STEP_TEXT = {"table": "New partition table", "create": "Making a new part", "delete": "Deleting a part",
             "format": "Formatting", "resize": "Resizing / moving", "label": "Renaming", "check": "Checking",
             "mount": "Mount at every start", "drives-polkit": "One password for drives",
             "image": "Making the boot stick"}


def main(plan_path: str, uid: str) -> int:
    if os.geteuid() != 0:
        return 2
    run_dir = f"/run/user/{int(uid)}/"
    if not re.fullmatch(r"/run/user/\d+/plundergear-holds-[0-9-]+\.json", plan_path) \
            or not plan_path.startswith(run_dir):
        say("@@FAIL 0/0 The plan file is not where it should be.")
        return 2
    try:
        st = os.lstat(plan_path)
        if st.st_uid != int(uid) or not os.path.isfile(plan_path) or os.path.islink(plan_path):
            raise OSError("not the user's own file")
        with open(plan_path) as f:
            plan = json.load(f)
    except (OSError, ValueError) as e:
        say(f"@@FAIL 0/0 The plan could not be read ({e}).")
        return 2
    finally:
        try:
            os.unlink(plan_path)                         # it can hold a password: gone right away
        except OSError:
            pass
    if int(plan.get("uid", -1)) != int(uid):
        return 2
    return Runner(plan).go()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
