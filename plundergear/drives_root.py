# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Drives > Tools, the root side (user 12-17): one small fix per plan, each checking again what it touches.

Started by the root helper as "drives-apply PLANFILE UID". Plan: {"do": <name>, ...}. Lines for the app:
  @@STEP text      @@PCT 0-100      @@RESULT text (the result window's sentence)      @@FAIL text
Standard library only (runs as `python3 -I`, as root)."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from typing import List, Optional, Tuple

ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "HOME": "/root",
       "TERM": "dumb"}
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/efi", "/home", "/usr", "/var", "/opt", "/srv", "/root", "/tmp")
DISK_RE = r"/dev/(sd[a-z]{1,2}|vd[a-z]{1,2}|nvme\d+n\d+|mmcblk\d+|xvd[a-z])"
PART_RE = r"/dev/(sd[a-z]{1,2}\d+|vd[a-z]{1,2}\d+|nvme\d+n\d+p\d+|mmcblk\d+p\d+|xvd[a-z]\d+|sd[a-z]{1,2}|mapper/[A-Za-z0-9_.-]+)"
POSIX_FS = ("ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "jfs", "reiserfs", "bcachefs")
UID_FS = ("ntfs", "ntfs3", "fuseblk", "vfat", "exfat", "msdos")
MODPROBE = "/etc/modprobe.d/plundergear-uas.conf"


class Fail(Exception):
    """A plain sentence for the app ({0} holes filled there, after it is translated)."""
    def __init__(self, text: str, *args):
        super().__init__(text)
        self.args_ = [str(a) for a in args]


def say(text: str):
    print(text, flush=True)


def _line(kind: str, text: str, args) -> None:
    say(f"@@{kind} " + (json.dumps([text] + [str(a) for a in args]) if args else text))


def step(text: str, *args):
    _line("STEP", text, args)


def result(text: str, *args):
    _line("RESULT", text, args)


def run(argv: List[str], check: bool = True, timeout: Optional[int] = None) -> Tuple[int, str]:
    p = subprocess.run(argv, capture_output=True, text=True, env=ENV, timeout=timeout)
    out = (p.stdout or "") + (p.stderr or "")
    if check and p.returncode != 0:
        raise Fail("{0} failed: {1}", os.path.basename(argv[0]), (out.strip().splitlines() or ["?"])[-1][:200])
    return p.returncode, out


def findmnt(target: str) -> Tuple[str, str, str]:
    """(source, fstype, options) of a mount point, or ("", "", "")."""
    code, out = run(["findmnt", "-n", "-r", "-o", "SOURCE,FSTYPE,OPTIONS", "--mountpoint", target], check=False)
    parts = out.strip().split(" ") if code == 0 and out.strip() else []
    return (parts[0], parts[1], parts[2]) if len(parts) >= 3 else ("", "", "")


def mounts_of(dev: str) -> List[str]:
    code, out = run(["findmnt", "-n", "-r", "-o", "TARGET", "--source", dev], check=False)
    return [m.replace("\\x20", " ") for m in out.split()] if code == 0 else []


def blk(dev: str, col: str) -> str:
    return run(["lsblk", "-dn", "-o", col, dev], check=False)[1].strip()


def safe_mount_point(m: str) -> bool:
    return bool(re.fullmatch(r"/[^\0\n]{1,300}", m)) and ".." not in m.split("/") and m.rstrip("/") not in SYSTEM_MOUNTS


def in_system(dev: str) -> bool:
    """dev (or anything on it) holds a system folder or is swap in use."""
    code, out = run(["lsblk", "-nr", "-o", "MOUNTPOINTS", dev], check=False)
    for m in out.split():
        if m in SYSTEM_MOUNTS or m == "[SWAP]":
            return True
    return False


def backup(path: str) -> str:
    bak = base = f"{path}.plundergear-{time.strftime('%Y%m%d-%H%M%S')}"
    n = 1
    while os.path.exists(bak):                 # two fixes in one second: the first copy is kept
        n += 1
        bak = f"{base}-{n}"
    shutil.copy2(path, bak)
    return bak


# ------------------------------------------------------------------ the fixes
def do_fstab(plan, uid):
    """A start-up entry for a drive that isn't here: out (commented) or nofail."""
    n, spec, how = int(plan["line"]), str(plan["spec"]), plan.get("how")
    if how not in ("remove", "nofail"):
        raise Fail("Unknown choice.")
    with open("/etc/fstab") as f:
        lines = f.readlines()
    if not (0 < n <= len(lines)) or not lines[n - 1].split() or lines[n - 1].split()[0] != spec:
        raise Fail("/etc/fstab changed since it was looked at - look again.")
    bak = backup("/etc/fstab")
    step("A copy of the old file: {0}", bak)
    line = lines[n - 1].rstrip("\n")
    if how == "remove":
        lines[n - 1] = f"# {line}    # taken out by PlunderGear {time.strftime('%Y-%m-%d')}: the drive was gone\n"
    else:
        f_ = line.split()
        while len(f_) < 4:
            f_.append("defaults" if len(f_) == 3 else "0")
        opts = f_[3].split(",")
        if "nofail" not in opts:
            opts.append("nofail")
        if not any(o.startswith("x-systemd.device-timeout") for o in opts):
            opts.append("x-systemd.device-timeout=5s")
        f_[3] = ",".join(opts)
        lines[n - 1] = "\t".join(f_) + "\n"
    tmp = "/etc/fstab.plundergear-new"
    with open(tmp, "w") as f:
        f.writelines(lines)
    os.chmod(tmp, 0o644)
    code, out = run(["findmnt", "--verify", "--tab-file", tmp], check=False)
    if re.search(r"\b[1-9]\d* parse error", out.lower()):      # it always says "0 parse errors, ..."
        os.unlink(tmp)
        raise Fail("The new file didn't read right - nothing was changed.")
    os.replace(tmp, "/etc/fstab")
    run(["systemctl", "daemon-reload"], check=False)
    result(("The entry is out. The computer starts without waiting for that drive."
                       if how == "remove" else "The computer starts without that drive now, and mounts it when it is there."))


def do_owner(plan, uid):
    mnt = str(plan["mnt"])
    if not safe_mount_point(mnt):
        raise Fail("That folder can't be changed here.")
    src, fs, opts = findmnt(mnt)
    if not src:
        raise Fail("Nothing is mounted at {0}.", mnt)
    gid = int(plan.get("gid", uid))
    if fs in POSIX_FS:
        step("Giving {0} to you", mnt)
        if plan.get("all"):                    # chown has no --one-file-system: find -xdev stays on this drive
            run(["find", mnt, "-xdev", "-exec", "chown", "-h", f"{uid}:{gid}", "{}", "+"])
        else:
            run(["chown", f"{uid}:{gid}", mnt])
        run(["chmod", "u+rwx", mnt])
        result("{0} is yours now - Steam and your programs can write to it.", mnt)
        return
    if fs in UID_FS:
        with open("/etc/fstab") as f:
            lines = f.readlines()
        idx = next((i for i, l in enumerate(lines) if l.split()[1:2] == [mnt.replace(" ", "\\040")]
                    and not l.lstrip().startswith("#")), None)
        if idx is None:
            raise Fail("This drive isn't mounted at start, so it gets its owner when it is opened - open it from the "
                       "Partitions tab or your file manager.")
        bak = backup("/etc/fstab")
        step("A copy of the old file: {0}", bak)
        f_ = lines[idx].split()
        while len(f_) < 4:
            f_.append("defaults")
        o = [x for x in f_[3].split(",") if not x.startswith(("uid=", "gid=", "umask=", "dmask=", "fmask="))]
        o += [f"uid={uid}", f"gid={gid}", "umask=022"]
        f_[3] = ",".join(o)
        lines[idx] = "\t".join(f_) + "\n"
        with open("/etc/fstab", "w") as f:
            f.writelines(lines)
        run(["systemctl", "daemon-reload"], check=False)
        step("Mounting it again")
        run(["umount", mnt])
        run(["mount", mnt])
        result("{0} is yours now - Steam and your programs can write to it.", mnt)
        return
    raise Fail("{0} drives can't be given an owner here.", fs)


def do_ntfs(plan, uid):
    dev = str(plan["dev"])
    if not re.fullmatch(PART_RE, dev) or blk(dev, "FSTYPE") != "ntfs":
        raise Fail("That isn't a Windows (NTFS) part.")
    if not shutil.which("ntfsfix"):
        raise Fail("ntfsfix is missing (package ntfs-3g).")
    code, out = run(["ntfsfix", "-n", dev], check=False)
    if "hibernat" in out.lower():
        raise Fail("Windows is sleeping (hibernated) on it. Start Windows and choose Restart - or shut it down while "
                   "holding Shift - then try again. Unlocking it now would lose what Windows kept open.")
    was = mounts_of(dev)
    for m in was:
        step("Unmounting {0}", m)
        run(["umount", m])
    step("Marking the drive as closed properly")
    run(["ntfsfix", "-d", dev])
    for m in was:
        step("Mounting {0} again", m)
        code, _o = run(["mount", m], check=False)
        if code != 0:
            run(["mount", "-t", "ntfs3", dev, m], check=False)
    say("@@RESULT The Windows drive can be written again. Switch Fast Startup off in Windows so it stays that way "
        "(Control Panel > Power Options > Choose what the power buttons do).")


def do_btrfs_full(plan, uid):
    mnt = str(plan["mnt"])
    src, fs, _o = findmnt(mnt)
    if fs != "btrfs":
        raise Fail("{0} isn't a Btrfs drive.", mnt)
    for n, (label, args) in enumerate((("Freeing empty blocks", ["-dusage=0"]), ("Packing nearly empty blocks", ["-dusage=10"]),
                                       ("Packing half-empty blocks", ["-dusage=30", "-musage=30"])), 1):
        step("{0} ({1} of {2})", label, n, 3)
        say(f"@@PCT {int((n - 1) * 33)}")
        code, out = run(["btrfs", "balance", "start"] + args + [mnt], check=False, timeout=6 * 3600)
        if code != 0 and "no space" in out.lower() and n == 1:
            raise Fail("Not even the first step had room. Delete a few big files (or old snapshots) on it, then "
                       "try again.")
    code, out = run(["btrfs", "filesystem", "usage", "-b", mnt], check=False)
    m = re.search(r"Device unallocated:\s+(\d+)", out)
    free = int(m.group(1)) if m else 0
    result("Done - {0} GB is free for Btrfs's bookkeeping again.", f"{free / 2**30:.1f}")


def do_scrub(plan, uid):
    mnt = str(plan["mnt"])
    if findmnt(mnt)[1] != "btrfs":
        raise Fail("{0} isn't a Btrfs drive.", mnt)
    step("Reading everything on it - this can take a while; you can keep using the computer")
    code, out = run(["btrfs", "scrub", "start", "-B", "-d", mnt], check=False, timeout=48 * 3600)
    low = out.lower()
    m = re.search(r"corrected[=:\s]+(\d+)", low)
    u = re.search(r"uncorrectable[=:\s]+(\d+)", low)
    if "no errors found" in low or (not re.search(r"(csum|read|verify|super)[=:\s]+[1-9]", low)):
        result("Every piece of data read back right - no damage found.")
    elif u and int(u.group(1)) == 0:
        result("Found damage and mended it from the second copy ({0} pieces).", m.group(1) if m else "?")
    else:
        say("@@RESULT Some data is damaged and has no second copy. The system log names the files - copy what "
            "still reads off this drive, and check its health.")
    if code not in (0, 3):
        raise Fail("btrfs scrub stopped early.")


def do_uuid(plan, uid):
    part = str(plan["part"])
    if not re.fullmatch(PART_RE, part):
        raise Fail("That isn't a part.")
    if mounts_of(part):
        raise Fail("{0} is mounted - unmount it first (it should be the copy, not the one in use).", part)
    fs = blk(part, "FSTYPE")
    step("Giving {0} a new ID", part)
    if fs in ("ext2", "ext3", "ext4"):
        run(["e2fsck", "-fy", part], check=False)
        run(["tune2fs", "-U", "random", part])
    elif fs == "xfs":
        run(["xfs_admin", "-U", "generate", part])
    elif fs == "btrfs":
        run(["btrfstune", "-f", "-u", part])
    elif fs == "ntfs":
        run(["ntfslabel", "--new-serial", part])
    elif fs == "swap":
        run(["swaplabel", "-U", run(["uuidgen"])[1].strip(), part])
    else:
        raise Fail("This part's ID can't be changed here ({0}).", fs or "-")
    run(["udevadm", "settle"], check=False)
    result("{0} has its own ID now: {1}.", part, blk(part, "UUID"))


def do_gpt(plan, uid):
    disk = str(plan["disk"])
    if not re.fullmatch(DISK_RE, disk):
        raise Fail("That isn't a drive.")
    if not shutil.which("sgdisk"):
        raise Fail("sgdisk is missing (package gptfdisk).")
    step("Looking at the partition table")
    code, out = run(["sgdisk", "-v", disk], check=False)
    low = out.lower()
    wrong = "backup header" in low and ("not at the end" in low or "end of the disk" in low) \
        or "secondary header" in low or "doesn't reside at the end" in low
    if not plan.get("fix"):
        result(("The table's backup copy isn't at the end of the drive (it was cloned from a smaller one). "
                           "Fix it to use the whole drive." if wrong else
                           "The partition table is fine." if "no problems found" in low else
                           "The table has a problem sgdisk can't name simply - the Partitions tab can make a new one."))
        say("@@NEEDFIX " + ("1" if wrong else "0"))
        return
    step("Moving the backup copy to the end")
    run(["sgdisk", "-e", disk])
    run(["partprobe", disk], check=False)
    result("The partition table reaches the end of the drive now - the free space after it can be used.")


def do_uas(plan, uid):
    ids = [i for i in plan.get("ids", []) if re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{4}", str(i))]
    if plan.get("off"):
        if os.path.exists(MODPROBE):
            os.unlink(MODPROBE)
        result("USB drives use their fast mode again. Unplug them and plug them in again.")
        return
    if not ids:
        raise Fail("No USB drive was named.")
    with open(MODPROBE, "w") as f:
        f.write("# PlunderGear (Drives > Tools): these USB drive cases use the steady mode (no UAS)\n")
        f.write("options usb-storage quirks=" + ",".join(f"{i}:u" for i in ids) + "\n")
    os.chmod(MODPROBE, 0o644)
    result("Done. Unplug the drive and plug it in again - it uses the steady mode from now on.")


def do_erase(plan, uid):
    disk, how = str(plan["disk"]), plan.get("how")
    if not re.fullmatch(DISK_RE, disk) or how not in ("discard", "zero", "nvme"):
        raise Fail("That isn't a drive.")
    size = int(open(f"/sys/class/block/{os.path.basename(disk)}/size").read()) * 512
    if size != int(plan.get("size") or -1) or blk(disk, "SERIAL") != str(plan.get("serial", "")):
        raise Fail("The drive changed since it was picked (another drive in its place?). Pick it again.")
    if in_system(disk):
        raise Fail("The running system is on this drive - it is never erased.")
    code, out = run(["lsblk", "-nr", "-o", "PATH,MOUNTPOINTS", disk], check=False)
    for line in out.splitlines():
        p = line.split(" ", 1)
        if len(p) == 2 and p[1].strip():
            for m in p[1].split("\\x0a"):
                step("Unmounting {0}", m)
                run(["umount", m.replace("\\x20", " ")])
    if how == "nvme" and shutil.which("nvme"):
        step("The drive erases itself (a few seconds)")
        code, _o = run(["nvme", "format", disk, "--ses=1", "--force"], check=False)
        if code == 0:
            run(["blockdev", "--rereadpt", disk], check=False)
            result("The drive erased itself. Nothing on it can be brought back.")
            return
        how = "discard"
    if how == "discard":
        step("The SSD forgets every block")
        code, _o = run(["blkdiscard", "-f", "-s", disk], check=False)
        if code != 0:
            code, _o = run(["blkdiscard", "-f", disk], check=False)
        if code == 0:
            run(["wipefs", "-a", disk], check=False)
            run(["blockdev", "--rereadpt", disk], check=False)      # its old parts gone from the list too
            result("The SSD forgot every block. Nothing on it can be brought back.")
            return
        how = "zero"
    step("Writing zeros over the whole drive")
    p = subprocess.Popen(["dd", "if=/dev/zero", f"of={disk}", "bs=4M", "oflag=direct", "status=progress"],
                         stderr=subprocess.PIPE, text=True, env=ENV)
    buf = ""
    while True:
        ch = p.stderr.read(1)
        if not ch:
            break
        if ch in "\r\n":
            m = re.match(r"(\d+) bytes", buf.strip())
            if m:
                say(f"@@PCT {min(99, int(int(m.group(1)) * 100 / max(size, 1)))}")
            buf = ""
        else:
            buf += ch
    p.wait()
    if p.returncode not in (0, 1):                 # dd ends with "no space left" at the drive's end
        raise Fail("Writing stopped early - the drive may be failing.")
    run(["sync"], check=False)
    run(["blockdev", "--rereadpt", disk], check=False)
    result("Every byte was overwritten. Nothing on it can be brought back.")


def do_rescue(plan, uid):
    src, folder = str(plan["src"]), str(plan["folder"])
    if not (re.fullmatch(DISK_RE, src) or re.fullmatch(PART_RE, src)):
        raise Fail("That isn't a drive or a part.")
    if not os.path.isdir(folder) or not folder.startswith("/") or ".." in folder.split("/"):
        raise Fail("The folder is gone.")
    if not shutil.which("ddrescue"):
        raise Fail("ddrescue is missing (package ddrescue).")
    name = os.path.basename(src) + time.strftime("-rescue-%Y%m%d")
    img, mp = os.path.join(folder, name + ".img"), os.path.join(folder, name + ".map")
    size = int(open(f"/sys/class/block/{os.path.basename(src)}/size").read()) * 512
    st = os.statvfs(folder)
    if st.f_bavail * st.f_frsize < size and not os.path.exists(img):
        raise Fail("Not enough room there: it needs {0} GB.", f"{size / 1e9:.0f}")
    for n, (label, args) in enumerate((("Copying the readable parts first", ["-n"]),
                                       ("Trying the hard parts again", ["-r2"])), 1):
        step("{0} ({1} of {2})", label, n, 2)
        p = subprocess.Popen(["ddrescue", "-d", *args, src, img, mp], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, env=ENV)
        buf = ""
        while True:
            ch = p.stdout.read(1)
            if not ch:
                break
            if ch in "\r\n":
                m = re.search(r"pct rescued:\s+([\d.]+)%", buf)
                if m:
                    say(f"@@PCT {int(float(m.group(1)))}")
                buf = ""
            else:
                buf += ch
        p.wait()
    os.chown(img, int(uid), int(plan.get("gid", uid)))
    os.chown(mp, int(uid), int(plan.get("gid", uid)))
    result("The copy is in {0}. Open it with your file manager (it mounts like a drive), or copy your files out of it.", img)


def do_power(plan, uid):
    """Settings: the drives' power and steadiness rules (each its own small file, gone when switched off)."""
    what, on = plan.get("what"), bool(plan.get("on"))
    if what == "alpm":
        path = "/etc/udev/rules.d/60-plundergear-sata-power.rules"
        rule = ('ACTION=="add", SUBSYSTEM=="scsi_host", KERNEL=="host*", '
                'ATTR{link_power_management_policy}="max_performance"\n')
    elif what in ("apm", "spindown"):
        serial = str(plan.get("serial", ""))
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", serial):
            raise Fail("Unknown drive.")
        val = int(plan.get("value", 0))
        if not shutil.which("hdparm"):
            raise Fail("hdparm is missing (package hdparm).")
        path = f"/etc/udev/rules.d/61-plundergear-hdd-{what}-{serial}.rules"
        flag = "-B" if what == "apm" else "-S"
        rule = (f'ACTION=="add|change", KERNEL=="sd[a-z]*", ENV{{DEVTYPE}}=="disk", ENV{{ID_SERIAL_SHORT}}=="{serial}", '
                f'RUN+="/usr/bin/hdparm {flag} {val} /dev/%k"\n')
        dev = str(plan.get("disk", ""))
        if on and re.fullmatch(DISK_RE, dev):
            run(["hdparm", flag, str(val), dev], check=False)
    elif what == "apst":                          # NVMe power saving off for one drive (it drops out otherwise)
        serial = str(plan.get("serial", ""))
        ctrl = str(plan.get("ctrl", ""))
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", serial) or not re.fullmatch(r"nvme\d+", ctrl):
            raise Fail("Unknown drive.")
        path = f"/etc/udev/rules.d/61-plundergear-nvme-power-{serial}.rules"
        rule = (f'ACTION=="add", SUBSYSTEM=="nvme", KERNEL=="nvme[0-9]*", ATTR{{serial}}=="{serial}*", '
                f'ATTR{{power/pm_qos_latency_tolerance_us}}="0"\n')
        try:
            with open(f"/sys/class/nvme/{ctrl}/power/pm_qos_latency_tolerance_us", "w") as f:
                f.write("0" if on else "100000")
        except OSError:
            pass
    elif what == "trim":
        run(["systemctl", "enable" if on else "disable", "--now", "fstrim.timer"])
        result(("Weekly SSD care is on." if on else "Weekly SSD care is off."))
        return
    elif what == "scrub":
        unit = "btrfs-scrub@-.timer"
        run(["systemctl", "enable" if on else "disable", "--now", unit])
        result(("The monthly Btrfs check is on." if on else "The monthly Btrfs check is off."))
        return
    else:
        raise Fail("Unknown setting.")
    if on:
        with open(path, "w") as f:
            f.write("# PlunderGear (Drives > Settings)\n" + rule)
        os.chmod(path, 0o644)
    elif os.path.exists(path):
        os.unlink(path)
    run(["udevadm", "control", "--reload"], check=False)
    if what == "alpm" and on:
        for h in os.listdir("/sys/class/scsi_host"):
            try:
                with open(f"/sys/class/scsi_host/{h}/link_power_management_policy", "w") as f:
                    f.write("max_performance")
            except OSError:
                pass
    result("Saved.")


def _clone(name):
    """Clone / Image / Restore live in clone_root.py next to this file (they get these helpers)."""
    def go(plan, uid):
        import importlib.util
        import types
        spec = importlib.util.spec_from_file_location(
            "plundergear_clone_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "clone_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.R = types.SimpleNamespace(**globals())
        return getattr(mod, "do_" + name)(plan, uid)
    return go


DO = {"fstab": do_fstab, "owner": do_owner, "ntfs": do_ntfs, "btrfs-full": do_btrfs_full, "scrub": do_scrub,
      "uuid": do_uuid, "gpt": do_gpt, "uas": do_uas, "erase": do_erase, "rescue": do_rescue, "power": do_power,
      "clone": _clone("clone"), "image": _clone("image"), "restore": _clone("restore")}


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
    fn = DO.get(str(plan.get("do")))
    if fn is None:
        say("@@FAIL Unknown job.")
        return 1
    try:
        fn(plan, uid)
        return 0
    except Fail as e:
        _line("FAIL", str(e), e.args_)
        return 1
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
        say(f"@@FAIL {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
