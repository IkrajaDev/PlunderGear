# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Drives > Tools: Clone / Image file / Restore (user 12-17), the root side - loaded by drives_root.py, which
gives it its helpers (R: run, step, result, Fail, say ...).

One engine for all three: a SOURCE is a drive or an image folder, a TARGET is a drive or an image folder.
Each part is carried its own way:
  btrfs      read-only snapshots of every subvolume + btrfs send / receive: a consistent copy of a drive in use,
             even the running system (live); the target may be smaller, only the data has to fit
  files      FAT (the EFI part): its files (tar)
  partclone  any other file system that is NOT mounted: only its used blocks
  raw        no file system / encrypted (locked) / BIOS boot: every byte
  swap       a new swap area, nothing copied
A drive target gets its own partition table (same parts; a last Btrfs / ext4 part fills the drive), new IDs for
every file system (two drives with one ID confuse the computer), and a system on it gets its references moved to the
new IDs (fstab, kernel command line, boot entries) and GRUB put on it again - it starts by itself (also from the
drive-swap fallback path, without the firmware's boot list).
An image folder: layout.json + one zstd file per part / subvolume + README.txt."""

import json
import os
import re
import shutil
import subprocess
import time

R = None                                   # drives_root's helpers, set by drives_root before a job
WORK = "/run/plundergear-clone"
CHUNK = 4 << 20
PARTCLONE = {"ext2": "extfs", "ext3": "extfs", "ext4": "extfs", "xfs": "xfs", "ntfs": "ntfs", "exfat": "exfat",
             "f2fs": "f2fs", "hfsplus": "hfsp", "nilfs2": "nilfs2"}
BIOS_BOOT = "21686148-6449-6E6F-744E-656564454649"
SKIP_SUBVOL = re.compile(r"(^|/)(\.snapshots/|timeshift-btrfs(/|$)|\.plundergear-clone)")
FIX_FILES_ROOT = ("etc/fstab", "etc/kernel/cmdline", "etc/default/grub", "etc/default/limine", "etc/crypttab",
                  "boot/grub/grub.cfg",
                  "boot/limine.conf", "boot/limine/limine.conf", "boot/refind_linux.conf")
FIX_GLOBS = ("boot/loader/entries", "loader/entries")          # under the root / the EFI part


# ------------------------------------------------------------------ small helpers
def _sys_size(dev: str) -> int:
    return int(open(f"/sys/class/block/{os.path.basename(dev)}/size").read()) * 512


def _part_dev(disk: str, n: int) -> str:
    return f"{disk}p{n}" if re.search(r"\d$", disk) else f"{disk}{n}"


def _disk_of(dev: str) -> str:
    out = R.run(["lsblk", "-ndo", "PKNAME", dev], check=False)[1].strip()
    return "/dev/" + out if out else dev


def _lsblk(dev: str) -> dict:
    out = R.run(["lsblk", "-J", "-b", "-o", "PATH,FSTYPE,UUID,LABEL,PARTUUID,MOUNTPOINTS,SIZE", dev])[1]
    flat = {}

    def walk(nodes):
        for n in nodes or []:
            flat[n["path"]] = n
            walk(n.get("children"))
    walk(json.loads(out).get("blockdevices"))
    return flat


def _mounts(node) -> list:
    return [m for m in (node.get("mountpoints") or []) if m]


def _holders(dev: str) -> list:
    try:
        return os.listdir(f"/sys/class/block/{os.path.basename(dev)}/holders")
    except OSError:
        return []


def _mkdir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


class Mounts:
    """Every temporary mount of one job, taken down at the end (also when it fails)."""

    def __init__(self):
        self.points = []
        n = 0
        while os.path.exists(f"{WORK}/{os.getpid()}-{n}"):
            n += 1
        self.base = _mkdir(f"{WORK}/{os.getpid()}-{n}")

    def mount(self, dev: str, name: str, opts: str = "", fstype: str = "") -> str:
        mp = _mkdir(os.path.join(self.base, name))
        argv = ["mount"] + (["-t", fstype] if fstype else []) + (["-o", opts] if opts else []) + [dev, mp]
        R.run(argv)
        self.points.append(mp)
        return mp

    def bind(self, src: str, mp: str):
        _mkdir(mp)
        R.run(["mount", "--bind", src, mp])
        self.points.append(mp)

    def close(self):
        R.run(["sync"], check=False)
        for mp in reversed(self.points):
            if R.run(["umount", mp], check=False)[0] != 0:
                R.run(["umount", "-l", mp], check=False)
        self.points = []
        shutil.rmtree(self.base, ignore_errors=True)


class Meter:
    """Bytes through the pipes against the estimate: @@PCT lines (a part's share of the whole)."""

    def __init__(self, total: int):
        self.total, self.done, self.last = max(1, total), 0, -1

    def add(self, n: int):
        self.done += n
        pct = min(99, int(self.done * 100 / self.total))
        if pct != self.last:
            self.last = pct
            R.say(f"@@PCT {pct}")


def _why(text: str) -> str:
    lines = [ln for ln in text.strip().splitlines() if ln.strip() and "Exiting with failure" not in ln]
    return (lines or ["?"])[-1][:200]


def _pipe(src_argv, dst_argv, meter: Meter, src_file=None, dst_file=None, limit: int = 0):
    """src (a program's output or a file) -> counted -> dst (a program's input or a file)."""
    errs = []
    sp = subprocess.Popen(src_argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=R.ENV) if src_argv else None
    dp = subprocess.Popen(dst_argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=R.ENV) if dst_argv else None
    fin = sp.stdout if sp else open(src_file, "rb", buffering=0)
    fout = dp.stdin if dp else open(dst_file, "r+b" if dst_file.startswith("/dev/") else "wb", buffering=0)
    left = limit
    try:
        while True:
            want = CHUNK if not limit else min(CHUNK, left)
            if want <= 0:
                break
            buf = fin.read(want)
            if not buf:
                break
            view = memoryview(buf)
            while view:
                n = fout.write(view)
                view = view[n:]
            meter.add(len(buf))
            if limit:
                left -= len(buf)
    except BrokenPipeError:
        errs.append("broken pipe")
    finally:
        try:
            fout.close()
        except BrokenPipeError:
            pass
        if sp and errs:                       # the reader stopped: the writer would wait for it forever
            sp.kill()
        if sp:
            sp.stdout.close()
            err = sp.stderr.read().decode(errors="replace")
            if sp.wait() != 0:
                errs.append(f"{os.path.basename(src_argv[0])}: " + _why(err))
        else:
            fin.close()
        if dp:
            out = dp.stdout.read().decode(errors="replace")
            if dp.wait() != 0:
                errs.append(f"{os.path.basename(dst_argv[0])}: " + _why(out))
    if errs:
        raise R.Fail("Copying stopped: {0}", "; ".join(errs))


def _zstd_out(path):
    return ["zstd", "-T0", "-3", "-q", "-f", "-o", path]


def _zstd_in(path):
    return ["zstd", "-dc", "-q", path]


# ------------------------------------------------------------------ reading a source drive
def scan(disk: str, for_image: bool) -> dict:
    """The drive's layout and how each part is carried; refuses what can't be copied right now."""
    sf = json.loads(R.run(["sfdisk", "--json", disk])[1]).get("partitiontable") or {}
    label = sf.get("label")
    if label not in ("gpt", "dos"):
        raise R.Fail("{0} has no partition table this tool knows (GPT or MBR).", disk)
    sec = int(sf.get("sectorsize") or 512)
    info = _lsblk(disk)
    root_src, root_opts = R.findmnt("/")[0], R.findmnt("/")[2]
    parts = []
    for p in sf.get("partitions", []):
        dev = p["node"]
        if label == "dos" and str(p.get("type", "")).lower() in ("5", "f", "85"):
            raise R.Fail("{0} has an extended partition - this tool copies GPT and simple MBR drives only.", disk)
        node = info.get(dev, {})
        fs = (node.get("fstype") or "").lower()
        mounts = _mounts(node)
        size = int(p["size"]) * sec
        e = {"n": int(re.search(r"(\d+)$", dev).group(1)), "dev": dev, "size": size, "start": int(p["start"]) * sec,
             "type": p.get("type", ""), "name": p.get("name", ""), "bootable": bool(p.get("bootable")),
             "partuuid": (node.get("partuuid") or p.get("uuid") or "").lower(), "fs": fs,
             "uuid": node.get("uuid") or "", "label": node.get("label") or "", "mounts": mounts}
        if str(e["type"]).upper() == BIOS_BOOT:
            e["how"] = "raw"
        elif fs == "btrfs":
            e["how"] = "btrfs"
            if root_src.split("[")[0] == dev:
                m = re.search(r"(?:^|,)subvol=/?([^,]*)", root_opts)
                e["root"] = m.group(1) if m else ""
        elif fs == "vfat":
            e["how"] = "files"
        elif fs == "swap":
            if "[SWAP]" in mounts:
                mounts = []
            e["how"] = "swap"
        elif fs == "crypto_luks" or _holders(dev):
            if _holders(dev):
                raise R.Fail("{0} is an unlocked encrypted part (or in use by LVM / RAID) - lock it first.", dev)
            e["how"] = "raw"
        elif fs in PARTCLONE and not mounts:
            e["how"] = "partclone"
        elif not mounts:
            e["how"] = "raw"
        else:
            e["how"] = ""
        if mounts and e["how"] not in ("btrfs", "files"):
            raise R.Fail("{0} is in use ({1}) and isn't Btrfs - it can't be copied while it runs. Unmount it, "
                         "or start the computer from the stick and copy from there.", dev, mounts[0])
        parts.append(e)
    # the last part ON THE DRIVE fills the target - the table's own order can be another one (a part made later
    # in a gap has a higher number but sits before the others)
    last = max(parts, key=lambda e: e["start"]) if parts else None
    for e in parts:
        e["fill"] = bool(e is last and e["how"] in ("btrfs", "partclone") and e["fs"] in ("btrfs", "ext2", "ext3",
                                                                                           "ext4"))
    return {"version": 1, "label": label, "sector": sec, "size": _sys_size(disk), "parts": parts,
            "model": R.blk(disk, "MODEL"), "serial": R.blk(disk, "SERIAL"),
            "uefi": os.path.isdir("/sys/firmware/efi"), "made": time.strftime("%Y-%m-%d %H:%M")}


def _used(e: dict, mnt: Mounts) -> int:
    """Used bytes of a part (the progress' estimate): mounted somewhere, or mounted read-only for a moment."""
    if e["how"] in ("raw",):
        return e["size"]
    if e["how"] == "swap":
        return 0
    path = e["mounts"][0] if e["mounts"] else ""
    if not path:
        try:
            path = mnt.mount(e["dev"], f"peek{e['n']}", "ro" + (",norecovery" if e["fs"] == "xfs" else ""))
        except R.Fail:
            return e["size"]
    st = os.statvfs(path)
    return (st.f_blocks - st.f_bfree) * st.f_frsize


# ------------------------------------------------------------------ the target drive
def _check_target(dst: str, plan: dict, src_disk: str = ""):
    if not re.fullmatch(R.DISK_RE, dst):
        raise R.Fail("That isn't a drive.")
    if src_disk and os.path.realpath(dst) == os.path.realpath(src_disk):
        raise R.Fail("The copy can't go onto the drive it is copied from.")
    if _sys_size(dst) != int(plan.get("dst_size") or -1) or R.blk(dst, "SERIAL") != str(plan.get("dst_serial", "")):
        raise R.Fail("The drive changed since it was picked (another drive in its place?). Pick it again.")
    if R.in_system(dst):
        raise R.Fail("The running system is on this drive - it is never written over.")
    for dev, node in _lsblk(dst).items():
        if _holders(dev) and dev != dst:
            raise R.Fail("{0} is an unlocked encrypted part (or in use by LVM / RAID) - lock it first.", dev)
        for m in _mounts(node):
            R.step("Unmounting {0}", m)
            R.run(["umount", m])


def _need(layout: dict) -> int:
    """Least size of a target drive: where the last part ends (+ the GPT's backup copy at the end); a filling last
    Btrfs part only as big as its data. A drive as big as the source always fits."""
    parts = layout["parts"]
    if not parts:
        return 2 << 20
    last = max(parts, key=lambda e: e["start"])
    sec = int(layout.get("sector", 512))
    tail = 33 * 512 if sec == 512 else 5 * sec        # the GPT's backup copy: header + entries
    if last.get("fill") and last["how"] == "btrfs":
        return last["start"] + min(last["size"], max(int(last.get("used", last["size"]) * 1.15) + (2 << 30), 1 << 30)) \
            + tail
    return max(e["start"] + e["size"] for e in parts) + tail


def make_table(layout: dict, dst: str) -> dict:
    """The same parts on the target (new IDs); a filling last part takes the rest. Returns {n: new dev}."""
    R.step("Partitions on {0}", dst)
    R.run(["wipefs", "-a", dst], check=False)
    lines = [f"label: {layout['label']}", "unit: sectors"]
    sec = int(R.run(["blockdev", "--getss", dst])[1].strip() or 512)
    # the last usable sector (the GPT's backup copy after it): a filling part ends exactly there - sfdisk's own
    # "the rest" rounds the end down to 1 MiB, which made a copied ext4 part 1 MB smaller than its source (12-17)
    last_usable = _sys_size(dst) // sec - (34 if sec == 512 else 6)
    for e in layout["parts"]:
        bits = [f"{_part_dev(dst, e['n'])} : "]
        f = [f"start={e['start'] // sec}"] if e.get("start") else []
        if not e.get("fill"):
            f.append(f"size={(e['size'] + sec - 1) // sec}")
        elif e.get("start"):
            f.append(f"size={last_usable - e['start'] // sec + 1}")
        f.append(f"type={e['type']}")
        if layout["label"] == "gpt" and e.get("name"):
            f.append('name="' + re.sub(r'["\\\n]', "", e["name"])[:36] + '"')
        if layout["label"] == "dos" and e.get("bootable"):
            f.append("bootable")
        lines.append(bits[0] + ", ".join(f))
    p = subprocess.run(["sfdisk", "--no-reread", "-q", "-W", "always", "-w", "always", dst],
                       input="\n".join(lines) + "\n", capture_output=True, text=True, env=R.ENV)
    if p.returncode != 0:
        raise R.Fail("The partitions couldn't be made: {0}", ((p.stderr or p.stdout).strip().splitlines() or ["?"])[-1])
    R.run(["partprobe", dst], check=False)
    R.run(["udevadm", "settle"], check=False)
    devs = {}
    for e in layout["parts"]:
        dev = _part_dev(dst, e["n"])
        for _i in range(50):
            if os.path.exists(dev):
                break
            time.sleep(0.1)
        if not os.path.exists(dev):
            raise R.Fail("The new part {0} didn't show up.", dev)
        devs[e["n"]] = dev
    return devs


# ------------------------------------------------------------------ Btrfs: snapshots + send / receive
def _subvols(top: str) -> list:
    out = R.run(["btrfs", "subvolume", "list", top])[1]
    subs = []
    for line in out.splitlines():
        m = re.match(r"ID (\d+) gen \d+ top level \d+ path (.+)$", line.strip())
        if m:
            subs.append({"id": int(m.group(1)), "path": m.group(2)})
    return subs


def btrfs_read(e: dict, mnt: Mounts, sink, meter: Meter, tag: str):
    """Every subvolume of a Btrfs part as a send stream: sink(index, subvol info, argv of the stream)."""
    top = mnt.mount(e["dev"], f"src{e['n']}", "subvolid=5")
    snapdir = os.path.join(top, f".plundergear-clone-{os.getpid()}")
    made = []
    try:
        default = R.run(["btrfs", "subvolume", "get-default", top])[1]
        dm = re.match(r"ID (\d+)", default.strip())
        default_id = int(dm.group(1)) if dm else 5
        os.mkdir(snapdir)
        swaps = open("/proc/swaps").read()
        subs = []
        for s in sorted(_subvols(top), key=lambda s: s["path"].count("/")):
            if SKIP_SUBVOL.search(s["path"]):
                continue
            ro = R.run(["btrfs", "property", "get", "-ts", os.path.join(top, s["path"]), "ro"], check=False)[1]
            if "ro=true" in ro:
                continue                                           # a snapshot (backups stay on the old drive)
            subs.append(s)
        e["subvols"] = []
        for i, s in enumerate(subs):
            R.step("Snapshot of {0}", "/" + s["path"])
            snap = os.path.join(snapdir, f"s{i}")
            info = {"path": s["path"], "default": s["id"] == default_id, "file": f"{tag}-s{i}.btrfs.zst",
                    "name": f"s{i}", "swapfiles": []}
            code, out = R.run(["btrfs", "subvolume", "snapshot", "-r", os.path.join(top, s["path"]), snap],
                              check=False)
            if code != 0:
                # a subvolume with an active swap file can't be snapshotted: its swap file is made new instead
                src = os.path.join(top, s["path"])
                for f in os.listdir(src):
                    fp = os.path.join(src, f)
                    if os.path.isfile(fp) and (fp in swaps or "swap" in f.lower()):
                        info["swapfiles"].append({"name": f, "size": os.path.getsize(fp)})
                if not info["swapfiles"]:
                    raise R.Fail("A snapshot of {0} couldn't be made: {1}", s["path"], out.strip()[-200:])
                info["empty"] = True
            else:
                made.append(snap)
            e["subvols"].append(info)
        if not e["subvols"]:
            # no subvolumes at all: the top level itself (a plain Btrfs data drive)
            snap = os.path.join(snapdir, "s0")
            R.run(["btrfs", "subvolume", "snapshot", "-r", top, snap])
            made.append(snap)
            e["subvols"].append({"path": "", "default": True, "file": f"{tag}-s0.btrfs.zst", "name": "s0",
                                 "swapfiles": [], "toplevel": True})
        for info in e["subvols"]:
            if info.get("empty"):
                continue
            R.step("Copying {0}", "/" + info["path"])
            sink(info, ["btrfs", "send", "-q", "--compressed-data", os.path.join(snapdir, info["name"])])
    finally:
        for snap in reversed(made):
            R.run(["btrfs", "subvolume", "delete", snap], check=False)
        try:
            os.rmdir(snapdir)
        except OSError:
            pass


def btrfs_write(e: dict, dev: str, mnt: Mounts, source) -> str:
    """A new Btrfs on dev, every subvolume received (source(info, recvdir) feeds btrfs receive), put in place
    writable, the default one set. Returns its top mount."""
    R.step("Making the Btrfs file system")
    R.run(["mkfs.btrfs", "-f", "-q"] + (["-L", e["label"]] if e.get("label") else []) + [dev])
    top = mnt.mount(dev, f"dst{e['n']}", "compress=zstd:1")
    recv = _mkdir(os.path.join(top, ".plundergear-recv"))
    for info in e["subvols"]:
        if not info.get("empty"):
            R.step("Copying {0}", "/" + info["path"])
            source(info, recv)
    _place_subvols(e, top, recv)
    return top


# ------------------------------------------------------------------ the other kinds
def _files_src(e: dict, mnt: Mounts) -> str:
    return e["mounts"][0] if e["mounts"] else mnt.mount(e["dev"], f"src{e['n']}", "ro")


def _files_new(e: dict, dev: str, mnt: Mounts) -> str:
    R.run(["mkfs.fat", "-F", "32"] + (["-n", e["label"][:11]] if e.get("label") else []) + [dev])
    return mnt.mount(dev, f"dst{e['n']}")


TAR_IN = ["-xf", "-", "--no-same-owner", "--no-same-permissions", "-m"]


def _new_ids(e: dict, dev: str):
    """A copied file system gets its own ID (the old drive is usually still in the computer)."""
    fs = e["fs"]
    if fs in ("ext2", "ext3", "ext4"):
        R.run(["e2fsck", "-fy", dev], check=False)
        R.run(["tune2fs", "-U", "random", dev], check=False)
        if e.get("fill"):
            R.run(["resize2fs", dev], check=False)
    elif fs == "xfs":
        R.run(["xfs_admin", "-U", "generate", dev], check=False)
    elif fs == "ntfs":
        R.run(["ntfslabel", "--new-serial", dev], check=False)
    elif fs == "crypto_luks" and shutil.which("cryptsetup"):
        # only the header's ID - no password needed, the encrypted data stays as it is
        R.run(["cryptsetup", "luksUUID", "-q", "--uuid", R.run(["uuidgen"])[1].strip(), dev], check=False)


def _swap(e: dict, dev: str):
    R.run(["mkswap"] + (["-L", e["label"]] if e.get("label") else []) + [dev])


# ------------------------------------------------------------------ after a drive target: the system on it starts
def _maps(layout: dict, devs: dict) -> dict:
    R.run(["udevadm", "settle"], check=False)
    m = {}
    for e in layout["parts"]:
        dev = devs[e["n"]]
        new_uuid = R.blk(dev, "UUID")
        new_pu = R.blk(dev, "PARTUUID").lower()
        if e.get("uuid") and new_uuid and e["uuid"] != new_uuid:
            m[e["uuid"]] = new_uuid
            if e["uuid"].upper() != e["uuid"]:
                m[e["uuid"].upper()] = new_uuid.upper()
        if e.get("partuuid") and new_pu and e["partuuid"] != new_pu:
            m[e["partuuid"]] = new_pu
            m[e["partuuid"].upper()] = new_pu.upper()
    return m


def _remap_file(path: str, m: dict) -> bool:
    try:
        text = open(path, encoding="utf-8", errors="surrogateescape").read()
    except OSError:
        return False
    new = text
    for old, nu in m.items():
        new = new.replace(old, nu)
    if new == text:
        return False
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(new)
    return True


def _remap_tree(base: str, m: dict):
    for rel in FIX_FILES_ROOT:
        _remap_file(os.path.join(base, rel), m)
    for d in FIX_GLOBS:
        dd = os.path.join(base, d)
        if os.path.isdir(dd):
            for f in os.listdir(dd):
                if f.endswith(".conf"):
                    _remap_file(os.path.join(dd, f), m)
    for rel in ("limine.conf", "EFI/BOOT/limine.conf", "EFI/limine/limine.conf", "limine/limine.conf"):
        _remap_file(os.path.join(base, rel), m)


def _fstab_mounts(root: str) -> list:
    out = []
    try:
        for line in open(os.path.join(root, "etc/fstab")):
            f = line.split()
            if len(f) >= 3 and not f[0].startswith("#") and f[1] in ("/boot", "/boot/efi", "/efi"):
                out.append((f[0], f[1], f[2], f[3] if len(f) > 3 else "defaults"))
    except OSError:
        pass
    return sorted(out, key=lambda x: x[1].count("/"))


def _resolve(spec: str, disk: str) -> str:
    """UUID=... / PARTUUID=... / LABEL=... of an fstab line - only on the target drive."""
    key, _, val = spec.partition("=")
    col = {"UUID": "UUID", "PARTUUID": "PARTUUID", "LABEL": "LABEL"}.get(key.upper())
    if not col:
        return ""
    for dev, node in _lsblk(disk).items():
        have = {"UUID": node.get("uuid"), "PARTUUID": node.get("partuuid"), "LABEL": node.get("label")}[col] or ""
        if dev != disk and have.lower() == val.strip('"').lower():
            return dev
    return ""


def make_bootable(layout: dict, devs: dict, dst: str, mnt: Mounts) -> str:
    """Moves the copied system's references to the new IDs and puts its boot loader on the target. Returns
    what it did, for the result ('' when there is no system on it)."""
    m = _maps(layout, devs)
    root = ""
    for e in layout["parts"]:
        dev = devs[e["n"]]
        if e["fs"] == "btrfs":
            names = [e.get("root")] if e.get("root") is not None else []
            names += [s["path"] for s in e.get("subvols", []) if s.get("default")] + ["@", ""]
            for name in names:
                if name is None:
                    continue
                try:                             # a data drive has no such subvolume: nothing to set up there
                    probe = mnt.mount(dev, f"root{e['n']}-{len(mnt.points)}", f"subvol=/{name}" if name else "subvolid=5")
                except R.Fail:
                    continue
                if os.path.isfile(os.path.join(probe, "etc/fstab")):
                    root = probe
                    break
            if root:
                break
        elif e["fs"] in ("ext2", "ext3", "ext4", "xfs", "f2fs"):
            try:
                probe = mnt.mount(dev, f"root{e['n']}")
            except R.Fail:
                continue
            if os.path.isfile(os.path.join(probe, "etc/fstab")):
                root = probe
                break
    if not root:
        return ""
    R.step("The new drive's system: its references to the new IDs")
    _remap_tree(root, m)
    for spec, mp, fstype, _opts in _fstab_mounts(root):
        dev = _resolve(spec, dst)
        if dev:
            R.run(["mount", dev, os.path.join(root, mp.lstrip("/"))])
            mnt.points.append(os.path.join(root, mp.lstrip("/")))
            if mp != "/boot":
                _remap_tree(os.path.join(root, mp.lstrip("/")), m)
    _remap_tree(os.path.join(root, "boot"), m)
    esp = next((mp for _s, mp, fs, _o in _fstab_mounts(root) if fs == "vfat"), "")
    said = "its references moved to the new IDs"
    if os.path.isfile(os.path.join(root, "usr/bin/grub-install")) and os.path.isdir(os.path.join(root, "boot/grub")):
        R.step("GRUB on the new drive")
        for d in ("dev", "dev/pts", "proc", "sys", "run"):
            mnt.bind("/" + d, os.path.join(root, d))
        chroot = ["chroot", root]
        if layout.get("uefi") and esp:
            efi = os.path.join(root, esp.lstrip("/"), "EFI")
            ids = [d for d in (os.listdir(efi) if os.path.isdir(efi) else [])
                   if d.upper() != "BOOT" and os.path.isfile(os.path.join(efi, d, "grubx64.efi"))]
            bid = ids[0] if ids else "GRUB"
            R.run(chroot + ["grub-install", "--target=x86_64-efi", f"--efi-directory={esp}", f"--bootloader-id={bid}",
                            "--no-nvram"])
            R.run(chroot + ["grub-install", "--target=x86_64-efi", f"--efi-directory={esp}", "--removable"])
        else:
            R.run(chroot + ["grub-install", "--target=i386-pc", dst])
        R.run(chroot + ["grub-mkconfig", "-o", "/boot/grub/grub.cfg"])
        said = "GRUB"
    elif esp:
        espdir = os.path.join(root, esp.lstrip("/"))
        efi = os.path.join(espdir, "EFI")
        fallback = os.path.join(efi, "BOOT", "BOOTX64.EFI")
        lim = [os.path.join(efi, "limine", f) for f in ("limine_x64.efi", "BOOTX64.EFI")]
        lim = [f for f in lim if os.path.isfile(f)]
        sdb = os.path.join(efi, "systemd", "systemd-bootx64.efi")
        if lim or os.path.isfile(os.path.join(espdir, "limine.conf")):
            said = "Limine"
            src = lim[0] if lim else ""
            if src and not os.path.isfile(fallback):
                os.makedirs(os.path.dirname(fallback), exist_ok=True)
                shutil.copy2(src, fallback)
            _limine_enroll(root, espdir, lim + ([fallback] if os.path.isfile(fallback) else []))
        elif os.path.isfile(sdb):
            said = "systemd-boot"
            if not os.path.isfile(fallback):
                os.makedirs(os.path.dirname(fallback), exist_ok=True)
                shutil.copy2(sdb, fallback)
    return said


def _limine_enroll(root: str, espdir: str, bins: list):
    """Limine can carry limine.conf's checksum in its own file (ENABLE_ENROLL_CONFIG): the moved IDs changed
    limine.conf, so the checksum is written again - else it refuses to start."""
    try:
        conf = open(os.path.join(root, "etc/default/limine")).read()
    except OSError:
        return
    if not re.search(r'^\s*ENABLE_ENROLL_CONFIG\s*=\s*"?(yes|true|1)', conf, re.M | re.I):
        return
    cfg = os.path.join(espdir, "limine.conf")
    if not (os.path.isfile(cfg) and shutil.which("b2sum") and shutil.which("limine")):
        return
    digest = R.run(["b2sum", cfg])[1].split()[0]
    for b in set(bins):
        R.run(["limine", "enroll-config", b, digest], check=False)


# ------------------------------------------------------------------ the three jobs
def _write_parts(layout, dst, devs, mnt, meter, feed):
    """Each part onto the target drive; feed(kind, e, dev or recv dir, info) brings its data."""
    for e in layout["parts"]:
        dev = devs[e["n"]]
        how = e["how"]
        if how == "btrfs":
            btrfs_write(e, dev, mnt, lambda info, recv, e=e: feed("btrfs", e, recv, info))
        elif how == "files":
            R.step("Copying {0}", e.get("label") or os.path.basename(e["dev"]))
            feed("files", e, _files_new(e, dev, mnt), None)
        elif how == "partclone":
            R.step("Copying {0}", e.get("label") or os.path.basename(e["dev"]))
            feed("partclone", e, dev, None)
            _new_ids(e, dev)
        elif how == "raw":
            R.step("Copying {0}", os.path.basename(e["dev"]))
            feed("raw", e, dev, None)
            _new_ids(e, dev)
        elif how == "swap":
            _swap(e, dev)


def _tools(layout):
    need = {"sfdisk", "zstd"}
    for e in layout["parts"]:
        if e["how"] == "btrfs":
            need.add("btrfs")
        elif e["how"] == "files":
            need |= {"mkfs.fat", "tar"}
        elif e["how"] == "partclone":
            need.add("partclone." + PARTCLONE[e["fs"]])
    missing = sorted(t for t in need if not shutil.which(t))
    if missing:
        raise R.Fail("Missing programs: {0}", ", ".join(missing))


def do_clone(plan, uid):
    src, dst = str(plan["src"]), str(plan["dst"])
    if not re.fullmatch(R.DISK_RE, src):
        raise R.Fail("That isn't a drive.")
    _check_target(dst, plan, src)
    R.step("Looking at {0}", src)
    layout = scan(src, False)
    _tools(layout)
    mnt = Mounts()
    try:
        total = 0
        for e in layout["parts"]:
            e["used"] = _used(e, mnt)
            total += e["used"] if e["how"] != "raw" else e["size"]
        mnt.close()
        mnt = Mounts()
        if _sys_size(dst) < _need(layout):
            raise R.Fail("{0} is too small: it needs at least {1} GB.", dst, f"{_need(layout) / 1e9:.0f}")
        devs = make_table(layout, dst)
        meter = Meter(total)

        def feed(kind, e, where, info):
            if kind == "btrfs":
                return               # filled below, while the snapshots exist
            if kind == "files":
                _pipe(["tar", "-C", _files_src(e, mnt), "-cf", "-", "."], ["tar", "-C", where] + TAR_IN, meter)
            elif kind == "partclone":
                pc = "partclone." + PARTCLONE[e["fs"]]
                _pipe([pc, "-c", "-q", "-L", "/dev/null", "-s", e["dev"], "-o", "-"],
                      [pc, "-r", "-q", "-L", "/dev/null", "-s", "-", "-o", where], meter)
            elif kind == "raw":
                _pipe(None, None, meter, src_file=e["dev"], dst_file=where, limit=e["size"])

        for e in layout["parts"]:
            dev = devs[e["n"]]
            if e["how"] == "btrfs":
                # snapshots are made first (layout["subvols"]), then the target receives them one by one
                btrfs_read(e, mnt, lambda info, argv, e=e, dev=dev: _btrfs_live(e, dev, mnt, meter, info, argv),
                           meter, f"p{e['n']}")
                _btrfs_finish(e, dev, mnt)
            else:
                _write_parts({"parts": [e]}, dst, devs, mnt, meter, feed)
        said = make_bootable(layout, devs, dst, mnt)
    finally:
        mnt.close()
    R.say("@@PCT 100")
    if said in ("GRUB", "systemd-boot", "Limine"):
        R.result("{0} is a copy of {1} that starts by itself ({2} on it). Turn the computer off, then swap the drives "
                 "or put the new one first in the firmware's boot order (F2 / Del at start). The old drive is "
                 "untouched.", dst, src, said)
    elif said:
        R.result("{0} is a copy of {1}. The system on it got the new IDs, but no boot loader was found to put on it - "
                 "it may not start by itself.", dst, src)
    else:
        R.result("{0} is an exact copy of {1}, with its own IDs (the two don't mix).", dst, src)


# live Btrfs clone: each snapshot is received as soon as it is made (no room needed in between)
def _btrfs_live(e, dev, mnt, meter, info, argv):
    st = e.setdefault("_dst", {})
    if "top" not in st:
        R.step("Making the Btrfs file system")
        R.run(["mkfs.btrfs", "-f", "-q"] + (["-L", e["label"]] if e.get("label") else []) + [dev])
        st["top"] = mnt.mount(dev, f"dst{e['n']}", "compress=zstd:1")
        st["recv"] = _mkdir(os.path.join(st["top"], ".plundergear-recv"))
    _pipe(argv, ["btrfs", "receive", "-q", st["recv"]], meter)


def _btrfs_finish(e, dev, mnt):
    st = e.get("_dst") or {}
    if "top" not in st:                        # nothing was received (only an empty swap subvolume)
        R.run(["mkfs.btrfs", "-f", "-q"] + (["-L", e["label"]] if e.get("label") else []) + [dev])
        st["top"] = mnt.mount(dev, f"dst{e['n']}", "compress=zstd:1")
        st["recv"] = _mkdir(os.path.join(st["top"], ".plundergear-recv"))
    top, recv = st["top"], st["recv"]
    _place_subvols(e, top, recv)


def _place_subvols(e, top, recv):
    for info in sorted(e["subvols"], key=lambda i: i["path"].count("/")):
        if info.get("toplevel"):
            R.run(["cp", "-a", "--reflink=always", os.path.join(recv, info["name"]) + "/.", top + "/"])
            for d in os.listdir(top):            # the snapshots' own folder, empty in the copy
                if d.startswith(".plundergear-clone-") and os.path.isdir(os.path.join(top, d)):
                    try:
                        os.rmdir(os.path.join(top, d))
                    except OSError:
                        pass
            continue
        target = os.path.join(top, info["path"])
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(target) and not os.listdir(target):
            os.rmdir(target)
        if info.get("empty"):
            R.run(["btrfs", "subvolume", "create", target])
            for sw in info.get("swapfiles", []):
                R.step("A new swap file ({0})", f"{sw['size'] >> 20} MB")
                R.run(["btrfs", "filesystem", "mkswapfile", "--size", str(sw["size"]),
                       os.path.join(target, sw["name"])], check=False)
        else:
            R.run(["btrfs", "subvolume", "snapshot", os.path.join(recv, info["name"]), target])
        if info.get("default"):
            sid = re.search(r"Subvolume ID:\s+(\d+)", R.run(["btrfs", "subvolume", "show", target])[1])
            if sid:
                R.run(["btrfs", "subvolume", "set-default", sid.group(1), top])
    for info in e["subvols"]:
        if not info.get("empty"):
            R.run(["btrfs", "subvolume", "delete", os.path.join(recv, info["name"])], check=False)
    try:
        os.rmdir(recv)
    except OSError:
        pass


def do_image(plan, uid):
    src, folder = str(plan["src"]), str(plan["folder"])
    if not re.fullmatch(R.DISK_RE, src):
        raise R.Fail("That isn't a drive.")
    if not os.path.isdir(folder) or not folder.startswith("/") or ".." in folder.split("/"):
        raise R.Fail("The folder is gone.")
    fdev = R.run(["findmnt", "-n", "-o", "SOURCE", "-T", folder], check=False)[1].strip().split("[")[0]
    if fdev.startswith("/dev/") and os.path.realpath(_disk_of(fdev)) == os.path.realpath(src):
        raise R.Fail("That folder is on the drive being saved - pick a folder on another drive.")
    R.step("Looking at {0}", src)
    layout = scan(src, True)
    _tools(layout)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", (layout["model"] or os.path.basename(src)).strip())[:40].strip("-")
    out = os.path.join(folder, f"{name}-{time.strftime('%Y-%m-%d-%H%M')}")
    mnt = Mounts()
    ok = False
    try:
        total = 0
        for e in layout["parts"]:
            e["used"] = _used(e, mnt)
            total += e["used"]
        mnt.close()
        mnt = Mounts()
        st = os.statvfs(folder)
        if st.f_bavail * st.f_frsize < total * 0.8 + (1 << 30):
            raise R.Fail("Not enough room there: it needs about {0} GB.", f"{total * 0.8 / 1e9:.0f}")
        os.makedirs(out)
        meter = Meter(total)
        for e in layout["parts"]:
            tag = f"p{e['n']}"
            if e["how"] == "btrfs":
                btrfs_read(e, mnt, lambda info, argv: _pipe(argv, _zstd_out(os.path.join(out, info["file"])), meter),
                           meter, tag)
            elif e["how"] == "files":
                R.step("Saving {0}", e.get("label") or os.path.basename(e["dev"]))
                e["file"] = f"{tag}.tar.zst"
                _pipe(["tar", "-C", _files_src(e, mnt), "-cf", "-", "."], _zstd_out(os.path.join(out, e["file"])), meter)
            elif e["how"] == "partclone":
                R.step("Saving {0}", e.get("label") or os.path.basename(e["dev"]))
                e["file"] = f"{tag}.partclone.zst"
                pc = "partclone." + PARTCLONE[e["fs"]]
                _pipe([pc, "-c", "-q", "-L", "/dev/null", "-s", e["dev"], "-o", "-"],
                      _zstd_out(os.path.join(out, e["file"])), meter)
            elif e["how"] == "raw":
                R.step("Saving {0}", os.path.basename(e["dev"]))
                e["file"] = f"{tag}.raw.zst"
                _pipe(None, _zstd_out(os.path.join(out, e["file"])), meter, src_file=e["dev"], limit=e["size"])
        R.step("Checking the image file")
        for f in sorted(os.listdir(out)):
            if f.endswith(".zst"):
                R.run(["zstd", "-tq", os.path.join(out, f)])
        for e in layout["parts"]:
            e.pop("_dst", None)
        with open(os.path.join(out, "layout.json"), "w") as f:
            json.dump(layout, f, indent=1)
        with open(os.path.join(out, "README.txt"), "w") as f:
            f.write("PlunderGear image of %s (%s), %s.\nRestore it with PlunderGear: Drives > Tools > Restore an "
                    "image file.\nlayout.json: the parts; *.btrfs.zst: btrfs send streams; *.tar.zst: files; "
                    "*.partclone.zst: partclone images; *.raw.zst: every byte. All zstd.\n"
                    % (layout["model"], src, layout["made"]))
        ok = True
    finally:
        mnt.close()
        if not ok:
            shutil.rmtree(out, ignore_errors=True)
    R.run(["chown", "-R", f"{int(uid)}:{int(plan.get('gid', uid))}", out], check=False)
    size = sum(os.path.getsize(os.path.join(out, f)) for f in os.listdir(out))
    R.say("@@PCT 100")
    R.result("The image file is ready: {0} ({1} GB). Restore it with Drives > Tools > Restore an image file.", out,
             f"{size / 1e9:.1f}")


def read_image(folder: str) -> dict:
    try:
        with open(os.path.join(folder, "layout.json")) as f:
            layout = json.load(f)
    except (OSError, ValueError):
        raise R.Fail("That folder holds no PlunderGear image (layout.json is missing).")
    if layout.get("version") != 1 or not isinstance(layout.get("parts"), list):
        raise R.Fail("That folder holds no PlunderGear image (layout.json is missing).")
    for e in layout["parts"]:
        files = [s["file"] for s in e.get("subvols", []) if not s.get("empty")] + ([e["file"]] if e.get("file") else [])
        for fn in files:
            if "/" in fn or not os.path.isfile(os.path.join(folder, fn)):
                raise R.Fail("The image is incomplete: {0} is missing.", fn)
    return layout


def do_restore(plan, uid):
    folder, dst = str(plan["image"]), str(plan["dst"])
    if not folder.startswith("/") or ".." in folder.split("/"):
        raise R.Fail("The folder is gone.")
    _check_target(dst, plan)
    fdev = R.run(["findmnt", "-n", "-o", "SOURCE", "-T", folder], check=False)[1].strip().split("[")[0]
    if fdev.startswith("/dev/") and os.path.realpath(_disk_of(fdev)) == os.path.realpath(dst):
        raise R.Fail("The image is on the drive it would be written onto.")
    layout = read_image(folder)
    _tools(layout)
    if _sys_size(dst) < _need(layout):
        raise R.Fail("{0} is too small: it needs at least {1} GB.", dst, f"{_need(layout) / 1e9:.0f}")
    mnt = Mounts()
    try:
        devs = make_table(layout, dst)
        meter = Meter(sum(e.get("used", e["size"]) for e in layout["parts"]))

        def feed(kind, e, where, info):
            if kind == "btrfs":
                _pipe(_zstd_in(os.path.join(folder, info["file"])), ["btrfs", "receive", "-q", where], meter)
            elif kind == "files":
                _pipe(_zstd_in(os.path.join(folder, e["file"])), ["tar", "-C", where] + TAR_IN, meter)
            elif kind == "partclone":
                pc = "partclone." + PARTCLONE[e["fs"]]
                _pipe(_zstd_in(os.path.join(folder, e["file"])), [pc, "-r", "-q", "-L", "/dev/null", "-s", "-", "-o",
                                                                  where], meter)
            elif kind == "raw":
                _pipe(_zstd_in(os.path.join(folder, e["file"])), None, meter, dst_file=where)

        _write_parts(layout, dst, devs, mnt, meter, feed)
        said = make_bootable(layout, devs, dst, mnt)
    finally:
        mnt.close()
    R.say("@@PCT 100")
    if said in ("GRUB", "systemd-boot", "Limine"):
        R.result("{0} holds the image of {1} now and starts by itself ({2} on it).", dst, layout.get("made", ""), said)
    else:
        R.result("{0} holds the image of {1} now.", dst, layout.get("made", ""))
