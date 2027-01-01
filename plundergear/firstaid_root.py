# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""First aid - the fixes and the kernels, run as root by root_helper "firstaid-apply PLANFILE".

The plan names ONE fix id from FIX_IDS, or a kernel step: {"kernel": "install" | "remove" | "default",
"name": one of KERNELS}. Every command is fixed here.
Plan file: /run/user/<uid>/plundergear-firstaid-<stamp>.json"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin", "LC_ALL": "C", "HOME": "/root"}
PACMAN_CONF = "/etc/pacman.conf"
DB_LCK = "/var/lib/pacman/db.lck"
CONFLICT_BACKUP = "/var/lib/plundergear/conflict-backup"
CACHYOS_KEY = "F3B607488DB35A47"
CACHYOS_MIRRORLIST = "/etc/pacman.d/cachyos-mirrorlist"
MAINLINE = "linux-mainline"
# its ready-made build: the repository of miffe, who maintains linux-mainline in the AUR (Arch wiki: Unofficial user
# repositories); the packages are signed with this key
MIFFE_KEY = "4A3417224EBB68E0C1F7FE7D18377D81313F5ABD"
MIFFE_REPO = ("\n\n# PlunderGear: miffe (for the mainline kernel) - last, so Arch's own packages stay first\n"
              "[miffe]\nServer = https://arch.miffe.org/$arch/\n")
XANMOD = "linux-xanmod-linux-bin-x64v3"            # XanMod's own ready-made build (AUR, x86-64-v3 CPUs only)
XANMOD_LTS = "linux-xanmod-lts-linux-bin-x64v3"
# kernels from the AUR: built by the user (yay / paru / makepkg), only the boot menu is done here; -> headers package
AUR_KERNELS = {XANMOD: "linux-xanmod-linux-headers-bin-x64v3", XANMOD_LTS: "linux-xanmod-lts-linux-headers-bin-x64v3"}
KERNELS = ("linux", "linux-lts", "linux-zen", "linux-cachyos", "linux-cachyos-lts", "linux-cachyos-deckify",
           MAINLINE, XANMOD, XANMOD_LTS)
# user 12-01: only these are offered to install (Arch, Arch Zen, CachyOS + the two LTS spares; 01-01: mainline); the rest above
# are still recognised when they are already in (shown, kept up to date, removable), never offered
OFFERED = ("linux", "linux-lts", "linux-zen", "linux-cachyos", "linux-cachyos-lts", MAINLINE)


def headers_of(name: str) -> str:
    return AUR_KERNELS.get(name, name + "-headers")
MANJARO_KERNEL = r"linux\d{2,3}(-rt)?"          # Manjaro names its kernels by series: linux612, linux618, linux73


def is_manjaro() -> bool:
    try:
        rel = open("/etc/os-release").read().lower()
    except OSError:
        return False
    return bool(re.search(r"^(id|id_like)=.*manjaro", rel, re.M))


def manjaro_kernels() -> list:
    """Manjaro's kernels in its repository + the installed ones, newest series first (no release candidates)."""
    names = set()
    p = subprocess.run(["pacman", "-Slq"], env=ENV, capture_output=True, text=True)
    names |= {n for n in p.stdout.split() if re.fullmatch(r"linux\d{2,3}", n)}
    q = subprocess.run(["pacman", "-Qq"], env=ENV, capture_output=True, text=True)
    names |= {n for n in q.stdout.split() if re.fullmatch(MANJARO_KERNEL, n)}
    rc = set()
    for n in names:                      # linux74 7.4.0rc2: a test kernel - only if it is installed
        v = subprocess.run(["pacman", "-Si", n], env=ENV, capture_output=True, text=True).stdout
        if re.search(r"^Version\s*:\s*\S*rc\d", v, re.M) and n not in q.stdout.split():
            rc.add(n)
    def series(n):
        d = re.match(r"linux(\d)(\d+)", n)
        return (int(d.group(1)), int(d.group(2)), n) if d else (0, 0, n)
    return sorted(names - rc, key=series, reverse=True)


def kernel_title(name: str) -> str:
    """linux612 -> "Kernel 6.12" (Manjaro)."""
    m = re.fullmatch(r"linux(\d)(\d+)(-rt)?", name)
    return f"Kernel {m.group(1)}.{m.group(2)}" + (" real-time" if m.group(3) else "") if m else name


def kernel_names() -> tuple:
    """The kernels First aid shows here: Manjaro's own series, else Arch's and CachyOS's (+ LTS)."""
    return tuple(manjaro_kernels()) if is_manjaro() else KERNELS


def known_kernel(name: str) -> bool:
    return name in KERNELS or (is_manjaro() and bool(re.fullmatch(MANJARO_KERNEL, name)))


def offered_kernel(name: str) -> bool:
    """Can be installed from the Kernels tab: Arch, Arch Zen, CachyOS and the LTS ones (Manjaro: its own series)."""
    return re.fullmatch(MANJARO_KERNEL, name) is not None if is_manjaro() else name in OFFERED
PKG_CACHE = "/var/cache/pacman/pkg"
_ARCH_ARCHIVE = "https://archive.archlinux.org/packages/{first}/{pkg}/{pkg}-{ver}-x86_64.pkg.tar.zst"
_CACHYOS_ARCHIVE = "https://archive.cachyos.org/archive/cachyos/{pkg}-{ver}-x86_64.pkg.tar.zst"
ARCHIVE = {"linux": _ARCH_ARCHIVE, "linux-lts": _ARCH_ARCHIVE, "linux-zen": _ARCH_ARCHIVE,
           "linux-cachyos": _CACHYOS_ARCHIVE, "linux-cachyos-lts": _CACHYOS_ARCHIVE,
           "linux-cachyos-deckify": _CACHYOS_ARCHIVE}


def is_cachyos_kernel(name: str) -> bool:
    return name.startswith("linux-cachyos")


def kernel_files(name: str) -> tuple:
    """(kernel image, start-up file) of a kernel package in /boot: mkinitcpio's preset says it (Manjaro:
    /boot/vmlinuz-7.1-x86_64 for linux71), else Arch's /boot/vmlinuz-<name> + initramfs-<name>.img."""
    vm, img = f"/boot/vmlinuz-{name}", f"/boot/initramfs-{name}.img"
    try:
        text = open(f"/etc/mkinitcpio.d/{name}.preset").read()
    except OSError:
        return vm, img
    m = re.search(r'^\s*ALL_kver=["\']?([^"\'\s]+)', text, re.M)
    if m and m.group(1).startswith("/"):
        vm = m.group(1)
    m = re.search(r'^\s*default_image=["\']?([^"\'\s]+)', text, re.M)
    if m:
        img = m.group(1)
    return vm, img


def kernel_of_path(path: str) -> str:
    """Which kernel package a boot entry's kernel file belongs to: /vmlinuz-linux-lts, or kernel-install's
    /<machine-id>/7.3.5-arch1-1/linux (the version folder's pkgbase says it)."""
    for preset in glob.glob("/etc/mkinitcpio.d/*.preset"):          # Manjaro: /boot/vmlinuz-7.1-x86_64 = linux71
        name = os.path.basename(preset)[:-len(".preset")]
        if kernel_files(name)[0] == path:
            return name
    base = os.path.basename(path)
    if base.startswith("vmlinuz-"):
        return base[len("vmlinuz-"):]
    for part in path.strip("/").split("/"):
        try:
            return open(f"/usr/lib/modules/{part}/pkgbase").read().strip()
        except OSError:
            continue
    return ""


def running_kernel() -> str:
    """The package of the kernel running now (its modules folder says it: pkgbase)."""
    try:
        return open(f"/usr/lib/modules/{os.uname().release}/pkgbase").read().strip()
    except OSError:
        rel = os.uname().release
        return ("linux-cachyos-lts" if rel.endswith("-cachyos-lts") else "linux-cachyos" if "cachyos" in rel
                else MAINLINE if rel.endswith("-mainline")
                else "linux-lts" if rel.endswith("-lts") else "linux-zen" if rel.endswith("-zen") else "linux")
VERSION_RE = r"\d[0-9A-Za-z.+_~]*-\d+(\.\d+)?"
HOLD_STATE = "/var/lib/plundergear/kernel-hold.json"
FIX_IDS = ("dblock", "keyring", "keyring-reset", "badpkg", "update-conflicts", "finish-update", "initramfs",
           "bootmenu", "clock", "orphans", "flatpak", "netretry", "own-old")
NET_ERRORS = ("Could not resolve host", "Temporary failure in name resolution", "Network is unreachable",
              "Name or service not known", "Couldn't resolve host", "Failed to connect to")
NETRETRY_DROPIN = "plundergear-retry.conf"


# a failed unit whose file is gone (removed / package uninstalled) or masked: nothing left to start again.
# systemd keeps listing it as failed until reset-failed or the next start (user's friend 12-16: turned a service
# off and deleted it - PlunderGear still said to start it again)
GONE_LOAD = ("not-found", "masked")


def failed_list(user: bool = False, gone: bool = False) -> list:
    """Failed units (systemctl --failed) that still exist - or, with gone=True, only the ones that don't."""
    p = subprocess.run(["systemctl"] + (["--user"] if user else []) + ["--failed", "--no-legend", "--plain"],
                       env=dict(os.environ, LC_ALL="C") if user else ENV, capture_output=True, text=True)
    out = []
    for line in p.stdout.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 2 and (parts[1] in GONE_LOAD) == gone:
            out.append(parts)
    return out


def forget_gone_user_units() -> None:
    """The user's own failed units whose file is gone: clear their failed mark (no password needed)."""
    gone = [p[0] for p in failed_list(user=True, gone=True)]
    if gone:
        subprocess.run(["systemctl", "--user", "reset-failed"] + gone, capture_output=True)


def net_failed_units() -> list:
    """System services that stopped with an error because the network wasn't up yet: their last run's log
    says so (pkgfile-update.service at start-up - its timer fires before the connection is ready)."""
    out = []
    for parts in failed_list():
        unit = parts[0]
        if not re.fullmatch(r"[\w@.:-]+\.service", unit):
            continue
        inv = subprocess.run(["systemctl", "show", "-P", "InvocationID", unit], env=ENV, capture_output=True,
                             text=True).stdout.strip()
        args = ["journalctl", "-q", "-o", "cat", "--no-pager"] + \
            ([f"_SYSTEMD_INVOCATION_ID={inv}"] if re.fullmatch(r"[0-9a-f]{32}", inv) else ["-b", "-n", "60", "-u", unit])
        log = subprocess.run(args, env=ENV, capture_output=True, text=True, timeout=20).stdout
        if any(e in log for e in NET_ERRORS):
            out.append(unit)
    return out



# an orphan by pacman's book, but the computer may not start or get online without it: never offered, never removed
NEVER_ORPHAN = re.compile(r"(linux-firmware.*|(intel|amd)-ucode|grub|limine.*|refind|efibootmgr|mkinitcpio|dracut|booster|"
                          r"base|sudo|networkmanager|iwd|wpa_supplicant|cryptsetup|lvm2|mdadm|btrfs-progs|.*-keyring|"
                          r"nvidia(-open)?(-lts|-dkms)?|nvidia-utils|broadcom-wl(-dkms)?)")


def kernels_here() -> set:
    out = set()
    for f in glob.glob("/usr/lib/modules/*/pkgbase"):
        try:
            out.add(open(f).read().strip())
        except OSError:
            continue
    return out


def removable(orphans: list) -> list:
    """The orphans that may go: no kernel, nothing that belongs to one, nothing the computer starts with."""
    kernels = kernels_here()
    return [n for n in orphans if not NEVER_ORPHAN.fullmatch(n) and
            re.sub(r"-(headers|nvidia(-open)?|docs)$", "", n) not in kernels]


class _AtomicFile:
    """A system file written whole or not at all (a power cut while pacman.conf / GRUB's file was being written
    left it empty - pacman then can't run at all). Same owner and mode as the old file."""

    def __init__(self, path: str):
        self.path, self.tmp, self.f = path, path + ".plundergear-new", None

    def __enter__(self):
        self.f = open(self.tmp, "w")
        return self.f

    def __exit__(self, exc, *_a):
        self.f.flush()
        os.fsync(self.f.fileno())
        self.f.close()
        if exc:
            os.unlink(self.tmp)
            return False
        try:
            st = os.stat(self.path)
            os.chmod(self.tmp, st.st_mode & 0o7777)
            os.chown(self.tmp, st.st_uid, st.st_gid)
        except OSError:
            os.chmod(self.tmp, 0o644)
        os.replace(self.tmp, self.path)
        return False

def say(text: str):
    print(text, flush=True)


def run(argv, check=False, tail=25) -> subprocess.CompletedProcess:
    say("$ " + " ".join(argv))
    try:
        p = subprocess.run(argv, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError as e:                                   # not installed here: this step failed, the rest goes on
        p = subprocess.CompletedProcess(argv, 127, f"{argv[0]}: {e.strerror}", None)
    for line in (p.stdout or "").splitlines()[-tail:]:
        say("  " + line)
    if check and p.returncode != 0:
        raise RuntimeError(f"{argv[0]} failed ({p.returncode})")
    return p


def pacman_running() -> bool:
    return subprocess.run(["pgrep", "-x", "pacman"], capture_output=True).returncode == 0


def bootloader() -> str:
    """grub / systemd-boot / limine - the EFI variable first (CachyOS' /boot is for root only)."""
    try:
        raw = open("/sys/firmware/efi/efivars/LoaderInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f", "rb").read()[4:]
        info = raw.decode("utf-16-le", "replace").rstrip("\0").lower()
    except OSError:
        info = ""
    if info.startswith("limine") or (not info and os.path.isfile("/etc/default/limine")):
        return "limine"
    if os.path.isfile("/boot/grub/grub.cfg") and os.path.isfile("/etc/default/grub"):
        return "grub"
    if os.path.isfile("/boot/loader/loader.conf") or info.startswith("systemd-boot"):
        return "systemd-boot"
    if os.path.isfile("/etc/default/grub") and os.path.isfile("/usr/bin/grub-mkconfig") and \
            not os.access("/boot", os.X_OK):
        return "grub"
    return ""


def rebuild_initramfs() -> int:
    """The start-up images made again with what this system uses: mkinitcpio (Arch, CachyOS, Manjaro) or dracut
    (EndeavourOS) - mkinitcpio alone stopped the fix on EndeavourOS ('No such file')."""
    if os.path.exists("/usr/bin/limine-mkinitcpio"):            # CachyOS + Limine: also the menu's copies
        return run(["limine-mkinitcpio"]).returncode
    if os.path.exists("/usr/bin/mkinitcpio"):
        return run(["mkinitcpio", "-P"]).returncode
    if os.path.exists("/usr/bin/reinstall-kernels"):            # EndeavourOS + systemd-boot
        return run(["reinstall-kernels"]).returncode
    if os.path.exists("/usr/bin/dracut-rebuild"):               # EndeavourOS + GRUB
        return run(["dracut-rebuild"]).returncode
    if os.path.exists("/usr/bin/dracut"):
        return run(["dracut", "--regenerate-all", "--force"]).returncode
    say("neither mkinitcpio nor dracut is here")
    return 1


def regen_boot() -> int:
    """The boot menu written again; 0 = it went well."""
    bl = bootloader()
    if bl == "grub":
        return run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"]).returncode
    if bl == "limine":
        if os.path.exists("/usr/bin/limine-update"):            # CachyOS: limine-entry-tool / mkinitcpio hook
            return run(["limine-update"]).returncode
    elif os.path.exists("/usr/bin/reinstall-kernels"):         # EndeavourOS with systemd-boot
        return run(["reinstall-kernels"]).returncode
    elif bl == "systemd-boot":
        sdboot_entries()
    return 0


def _sdboot_dir() -> str:
    p = subprocess.run(["bootctl", "--print-boot-path"], env=ENV, capture_output=True, text=True)
    return p.stdout.strip() or "/boot"


def _read_entry(path: str) -> dict:
    e = {"initrd": []}
    try:
        for line in open(path):
            k, _, v = line.strip().partition(" ")
            if k == "initrd":
                e["initrd"].append(v.strip())
            elif k:
                e[k] = v.strip()
    except OSError:
        pass
    return e


def sdboot_entries(removed: str = ""):
    """Plain Arch's systemd-boot (archinstall / by hand) has no hook that writes boot entries: a kernel added
    later never shows up in the menu. Every installed kernel gets an entry made like the existing one
    (same options, its own kernel + start-up file); ours (plundergear-*.conf) go when their kernel is gone,
    and so does any entry of the kernel just removed (it points at a file that no longer exists)."""
    boot = _sdboot_dir()
    edir = os.path.join(boot, "loader", "entries")
    if not os.path.isdir(edir):
        return

    def rel(path):                                   # /boot/vmlinuz-linux -> /vmlinuz-linux (inside `boot`)
        return "/" + os.path.relpath(path, boot) if path.startswith(boot.rstrip("/") + "/") else ""

    entries = {f: _read_entry(os.path.join(edir, f)) for f in sorted(os.listdir(edir)) if f.endswith(".conf")}
    for f, e in list(entries.items()):
        lin = e.get("linux", "")
        gone = not os.path.exists(os.path.join(boot, lin.lstrip("/")))
        if gone and (f.startswith("plundergear-") or (removed and kernel_of_path(lin) == removed)):
            os.unlink(os.path.join(edir, f))
            say(f"boot menu: took out {f}")
            del entries[f]
    have = set()
    for e in entries.values():
        if e.get("linux"):
            have.add(kernel_of_path(e["linux"]))
    tmpl = None
    for f, e in entries.items():
        lin = e.get("linux", "")
        if lin and "fallback" not in f and os.path.exists(os.path.join(boot, lin.lstrip("/"))) and e.get("options"):
            if tmpl is None or kernel_of_path(lin) == running_kernel():
                tmpl = e
    if tmpl is None:
        return
    t_name = kernel_of_path(tmpl["linux"])
    t_img = rel(kernel_files(t_name)[1])
    title = "Linux"
    try:
        for line in open("/etc/os-release"):
            if line.startswith("NAME="):
                title = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    for d in sorted(glob.glob("/usr/lib/modules/*/pkgbase")):
        try:
            name = open(d).read().strip()
        except OSError:
            continue
        if name in have or not known_kernel(name):
            continue
        vm, img = (rel(p) for p in kernel_files(name))
        if not vm or not os.path.exists(os.path.join(boot, vm.lstrip("/"))):
            continue                                 # its files aren't where the boot loader can read them
        initrd = [img if i == t_img else i for i in tmpl["initrd"]] or [img]
        lines = [f"title   {title} ({name})", f"linux   {vm}"] + [f"initrd  {i}" for i in initrd] + \
                [f"options {tmpl['options']}"]
        with open(os.path.join(edir, f"plundergear-{name}.conf"), "w") as fh:
            fh.write("\n".join(lines) + "\n")
        say(f"boot menu: added {name}")


# ------------------------------------------------------------------ fixes
def _beside(name: str):
    """Another root module of PlunderGear next to this file (python3 -I has no package path)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "plundergear_" + name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def own_refresh() -> int:
    """What an older PlunderGear put on the system and this version does better, written again (choices kept)."""
    code = 0
    grub, drives = _beside("grub_root"), _beside("drives_root")
    if os.path.isfile(grub.PROXY):
        say("The start-up menu's script, then the menu itself")
        why = grub.refresh()
        if why:
            say(why)
            code = 1
    if drives.hdd_wake_old():
        say("Hard disk settings: set again after sleep too")
        drives.hdd_wake()
    return code


def fix(fid: str) -> int:
    say(f"@@FIX {fid}")
    if fid == "dblock":
        if pacman_running():
            say("pacman is running right now - wait until it finishes")
            return 1
        if os.path.exists(DB_LCK):
            os.unlink(DB_LCK)
            say("removed the stuck lock")
        return 0
    if fid == "keyring":
        # the usual cure for "signature is invalid / unknown trust": the newest keys first, then the rest
        # every keyring this system has (Arch's + CachyOS / EndeavourOS / Manjaro / Chaotic-AUR ...), one go
        have = subprocess.run(["pacman", "-Qq"], capture_output=True, text=True).stdout.split()
        rings = sorted(p for p in have if p.endswith("-keyring")) or ["archlinux-keyring"]
        rc = run(["pacman", "-Sy", "--needed", "--noconfirm"] + rings).returncode
        return rc or run(["pacman", "-Su", "--noconfirm"]).returncode
    if fid == "keyring-reset":
        stamp = time.strftime("%Y%m%d-%H%M%S")
        home, old = "/etc/pacman.d/gnupg", f"/etc/pacman.d/gnupg.plundergear-{stamp}"
        if os.path.isdir(home):
            shutil.move(home, old)
            say(f"the old keyring is kept as /etc/pacman.d/gnupg.plundergear-{stamp}")
        rings = [os.path.basename(f)[:-4] for f in glob.glob("/usr/share/pacman/keyrings/*.gpg")]
        try:
            run(["pacman-key", "--init"], check=True)
            run(["pacman-key", "--populate"] + sorted(set(rings)), check=True)
        except RuntimeError:                         # half a key store is worse than the old one: that comes back
            if os.path.isdir(old):
                shutil.rmtree(home, ignore_errors=True)
                shutil.move(old, home)
                say("the new key store could not be made - the old one is back")
            raise
        if os.path.exists(CACHYOS_MIRRORLIST):
            run(["pacman-key", "--recv-keys", CACHYOS_KEY, "--keyserver", "hkps://keyserver.ubuntu.com"])
            run(["pacman-key", "--lsign-key", CACHYOS_KEY])
        return run(["pacman", "-Sy", "--needed", "--noconfirm", "archlinux-keyring"]).returncode
    if fid == "badpkg":
        # half-downloaded and broken package files go, then the update fetches them again
        for f in glob.glob("/var/cache/pacman/pkg/*.part") + glob.glob("/var/cache/pacman/pkg/download-*"):
            shutil.rmtree(f) if os.path.isdir(f) else os.unlink(f)
            say(f"removed {f}")
        bad = []
        for f in glob.glob("/var/cache/pacman/pkg/*.pkg.tar.*"):
            if f.endswith(".sig"):
                continue
            if subprocess.run(["bsdtar", "-tf", f], capture_output=True).returncode != 0:
                bad.append(f)
        for f in bad:
            os.unlink(f)
            if os.path.exists(f + ".sig"):
                os.unlink(f + ".sig")
            say(f"removed broken {os.path.basename(f)}")
        return run(["pacman", "-Syu", "--noconfirm"]).returncode
    if fid == "update-conflicts":
        return update_conflicts()
    if fid == "finish-update":
        # the update that stopped left its lock: nothing below would run
        if os.path.exists(DB_LCK):
            if pacman_running():
                say("pacman is running right now - wait until it finishes")
                return 1
            os.unlink(DB_LCK)
            say("removed the stuck lock")
        # an update stopped half-way: every package whose files are missing is put back, then the update ends
        p = subprocess.run(["pacman", "-Qkq"], env=ENV, capture_output=True, text=True)
        broken = sorted({l.split()[0] for l in p.stdout.splitlines() if l.strip()})
        repo = set(subprocess.run(["pacman", "-Slq"], env=ENV, capture_output=True, text=True).stdout.split())
        aur = [b for b in broken if b not in repo]
        broken = [b for b in broken if b in repo]
        if aur:
            say("not from a package source (put back by hand): " + " ".join(aur[:20]))
        if broken:
            say("packages with missing files: " + " ".join(broken[:40]))
            run(["pacman", "-S", "--noconfirm"] + broken)
        rc = run(["pacman", "-Syu", "--noconfirm"]).returncode
        rc2 = rebuild_initramfs()
        return rc or rc2 or regen_boot()
    if fid == "initramfs":
        if not os.path.ismount("/boot") and _boot_should_be_mounted():
            run(["mount", "/boot"])
        rc = rebuild_initramfs()
        return regen_boot() or rc
    if fid == "bootmenu":
        return regen_boot()
    if fid == "own-old":
        return own_refresh()
    if fid == "clock":
        rc = run(["timedatectl", "set-ntp", "true"]).returncode
        # chrony / ntpd may be the one that keeps the time here: only timesyncd itself is started again
        if subprocess.run(["systemctl", "is-enabled", "-q", "systemd-timesyncd.service"], env=ENV).returncode == 0:
            rc = run(["systemctl", "restart", "systemd-timesyncd.service"]).returncode or rc
        return rc
    if fid == "flatpak":
        if not shutil.which("flatpak"):
            say("Flatpak isn't installed")
            return 0
        run(["flatpak", "repair", "--system"])
        return run(["flatpak", "uninstall", "--system", "--unused", "-y", "--noninteractive"]).returncode
    if fid == "netretry":
        # it tries again 30 s later while the connection comes up (a few times), then runs once now
        units = net_failed_units()
        if not units:
            say("nothing to do - none failed for the network")
            return 0
        for u in units:
            d = f"/etc/systemd/system/{u}.d"
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, NETRETRY_DROPIN), "w") as f:
                f.write("# PlunderGear: at start-up the network may not be up yet - try again a little later\n"
                        "[Unit]\nStartLimitIntervalSec=10min\nStartLimitBurst=6\n\n"
                        "[Service]\nRestart=on-failure\nRestartSec=30s\n")
            say(f"{u}: tries again 30 seconds later when it fails")
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "reset-failed"] + units)
        return run(["systemctl", "start", "--no-block"] + units).returncode
    if fid == "orphans":
        p = subprocess.run(["pacman", "-Qdtq"], env=ENV, capture_output=True, text=True)
        orphans = removable(p.stdout.split())
        if not orphans:
            say("nothing left over")
            return 0
        return run(["pacman", "-Rns", "--noconfirm"] + orphans).returncode
    return 2


def _boot_should_be_mounted() -> bool:
    for line in open("/etc/fstab"):
        f = line.split()
        if len(f) >= 2 and not f[0].startswith("#") and f[1] in ("/boot", "/efi", "/boot/efi"):
            return True
    return False


def update_conflicts() -> int:
    """'exists in filesystem': a file nobody owns (a leftover) moves to a backup folder, then the update again.
    A file another package owns is never touched."""
    p = run(["pacman", "-Syu", "--noconfirm"], tail=40)
    if p.returncode == 0:
        return 0
    files = re.findall(r"^\S+: (/\S+) exists in filesystem", p.stdout or "", re.M)
    if not files:
        say("no file conflicts in the output - see above for the real error")
        return p.returncode
    stamp = time.strftime("%Y%m%d-%H%M%S")
    moved = 0
    for f in sorted(set(files)):
        owner = subprocess.run(["pacman", "-Qoq", f], env=ENV, capture_output=True, text=True)
        if owner.returncode == 0:
            say(f"{f} belongs to {owner.stdout.strip()} - left alone")
            continue
        dst = os.path.join(CONFLICT_BACKUP, stamp, f.lstrip("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.lexists(f):
            shutil.move(f, dst)
            moved += 1
            say(f"moved {f} -> {dst}")
    if not moved:
        return p.returncode
    return run(["pacman", "-Syu", "--noconfirm"]).returncode


# ------------------------------------------------------------------ kernels
def cachyos_repo_on() -> bool:
    try:
        return "[cachyos]" in open(PACMAN_CONF).read()
    except OSError:
        return False


def add_cachyos_repo():
    """Only CachyOS's [cachyos] repo, at the END of pacman.conf: Arch's own packages (pacman too) stay first,
    the kernel comes from CachyOS."""
    if cachyos_repo_on():
        return
    run(["pacman-key", "--recv-keys", CACHYOS_KEY, "--keyserver", "hkps://keyserver.ubuntu.com"], check=True)
    run(["pacman-key", "--lsign-key", CACHYOS_KEY], check=True)
    bak = PACMAN_CONF + ".plundergear-bak"
    if not os.path.exists(bak):
        shutil.copy2(PACMAN_CONF, bak)
    text = open(PACMAN_CONF).read().rstrip("\n")
    # first with the main server; its keyring + mirror list packages make it the usual Include line
    with _AtomicFile(PACMAN_CONF) as f:
        f.write(text + "\n\n# PlunderGear: CachyOS (for its kernel) - last, so Arch's own packages stay first\n"
                "[cachyos]\nServer = https://mirror.cachyos.org/repo/$arch/$repo\n")
    run(["pacman", "-Sy"], check=True)
    guard_cachyos()          # before the first upgrade: none of the user's own (AUR) programs gets replaced
    run(["pacman", "-Syu", "--noconfirm", "--needed", "cachyos-keyring", "cachyos-mirrorlist"], check=True)
    if os.path.exists(CACHYOS_MIRRORLIST):
        t = open(PACMAN_CONF).read().replace("[cachyos]\nServer = https://mirror.cachyos.org/repo/$arch/$repo\n",
                                             f"[cachyos]\nInclude = {CACHYOS_MIRRORLIST}\n")
        with _AtomicFile(PACMAN_CONF) as f:
            f.write(t)


def miffe_repo_on() -> bool:
    try:
        return bool(re.search(r"^\[miffe\]", open(PACMAN_CONF).read(), re.M))
    except OSError:
        return False


def add_miffe_repo():
    """The mainline kernel's package source, at the END of pacman.conf. It goes out again if it doesn't answer
    (a dead source would stop every update)."""
    if miffe_repo_on():
        return
    run(["pacman-key", "--recv-keys", MIFFE_KEY, "--keyserver", "hkps://keyserver.ubuntu.com"], check=True)
    run(["pacman-key", "--lsign-key", MIFFE_KEY], check=True)
    bak = PACMAN_CONF + ".plundergear-bak"
    if not os.path.exists(bak):
        shutil.copy2(PACMAN_CONF, bak)
    text = open(PACMAN_CONF).read().rstrip("\n")
    with _AtomicFile(PACMAN_CONF) as f:
        f.write(text + MIFFE_REPO)
    try:
        run(["pacman", "-Sy"], check=True)
    except Exception:
        drop_miffe_repo()
        raise


def drop_miffe_repo():
    """The mainline kernel is gone: its package source too - only as PlunderGear wrote it, a user's own [miffe]
    (or one with lines added) stays."""
    text = open(PACMAN_CONF).read()
    if MIFFE_REPO not in text + "\n":
        return
    with _AtomicFile(PACMAN_CONF) as f:
        f.write((text + "\n").replace(MIFFE_REPO, "\n").rstrip("\n") + "\n")
    for f in glob.glob("/var/lib/pacman/sync/miffe.*"):
        _unlink_quiet(f)
    run(["pacman-key", "--delete", MIFFE_KEY])
    say("the mainline kernel's package source is out again")


CACHYOS_KEEP = "/var/lib/plundergear/cachyos-keep.json"     # {CachyOS package: [the user's package it would replace]}


def _strip_ver(dep: str) -> str:
    return re.split(r"[<>=]", dep, 1)[0]


def cachyos_replacers() -> dict:
    """CachyOS packages that would replace one of the user's own programs (from the AUR / by hand): pacman
    replaces those at the next upgrade (Heroic's AUR -bin by CachyOS's heroic-games-launcher, 11-30). A package
    from Arch's repositories is never replaced - they are listed before CachyOS."""
    foreign = set(subprocess.run(["pacman", "-Qmq"], env=ENV, capture_output=True, text=True).stdout.split())
    rows = [l.split()[:2] for l in subprocess.run(["pacman", "-Sl"], env=ENV, capture_output=True,
                                                  text=True).stdout.splitlines()] if foreign else []
    names = [f"{r[0]}/{r[1]}" for r in rows if len(r) == 2 and r[0].startswith("cachyos")]    # cachyos-v3 ... too
    info = subprocess.run(["pacman", "-Si"] + names, env=ENV, capture_output=True,
                          text=True).stdout if names else ""
    out, name = {}, ""
    for line in info.splitlines():
        if line.startswith("Name "):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Replaces ") and name:
            hit = [d for d in (_strip_ver(x) for x in line.split(":", 1)[1].split()) if d in foreign and d != name]
            if hit:
                out[name] = hit
    for n in cachyos_same_name():
        out.setdefault(n, [n])
    return out


CACHYOS_MARK = "# PlunderGear: CachyOS"


def cachyos_cpu_on() -> bool:
    """CachyOS's builds for the processor are used (sources_root.cpu_switch_on): [cachyos] can't go before them."""
    try:
        return "# PlunderGear: CachyOS's builds for this processor" in open(PACMAN_CONF).read()
    except OSError:
        return False


def cachyos_repo_ours() -> bool:
    """[cachyos] is there because PlunderGear put it in (for its kernel) - never on CachyOS itself."""
    try:
        return CACHYOS_MARK + " (" in open(PACMAN_CONF).read() and cachyos_repo_on()
    except OSError:
        return False


def _packagers(names) -> dict:
    """{installed package: its Packager line}"""
    if not names:
        return {}
    out, name = {}, ""
    for line in subprocess.run(["pacman", "-Qi"] + list(names), env=ENV, capture_output=True,
                               text=True).stdout.splitlines():
        if line.startswith("Name "):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Packager ") and name:
            out[name] = line.split(":", 1)[1].strip()
    return out


def _built_by_cachyos(packager: str) -> bool:
    return "cachyos" in packager.lower()


def _repo_names(cachyos: bool) -> set:
    """Package names of CachyOS's repositories (True) or of every other one (False)."""
    out = set()
    for line in subprocess.run(["pacman", "-Sl"], env=ENV, capture_output=True, text=True).stdout.splitlines():
        p = line.split()
        if len(p) >= 2 and p[0].startswith("cachyos") == cachyos:
            out.add(p[1])
    return out


def cachyos_same_name() -> list:
    """The user's own AUR programs that CachyOS's repository has under THE SAME name (vesktop-bin, zen-browser-bin
    ...): pacman counts them as CachyOS's from then on (-Qm no longer lists them) and the next upgrade would put
    CachyOS's build in their place without a word (11-30). Only with our own [cachyos] line."""
    if not cachyos_repo_ours():
        return []
    have = set(subprocess.run(["pacman", "-Qq"], env=ENV, capture_output=True, text=True).stdout.split())
    cand = (_repo_names(True) & have) - _repo_names(False)
    return sorted(n for n, pk in _packagers(cand).items() if not _built_by_cachyos(pk))


def _keep_state() -> dict:
    try:
        st = json.load(open(CACHYOS_KEEP))
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_keep(st: dict):
    os.makedirs(os.path.dirname(CACHYOS_KEEP), exist_ok=True)
    with open(CACHYOS_KEEP, "w") as f:
        json.dump(st, f)
    os.chmod(CACHYOS_KEEP, 0o644)          # the app reads it as the user


def _ignore_edit(add: list, drop: list):
    """IgnorePkg in pacman.conf: names added / taken out - the user's own entries stay."""
    text = open(PACMAN_CONF).read()
    m, cur = _ignore_line(text)
    new = [p for p in cur if p not in drop] + [p for p in add if p not in cur]
    if new == cur:
        return
    line = "IgnorePkg = " + " ".join(new) if new else "#IgnorePkg   ="
    if m:
        text = text[:m.start()] + line + text[m.end():]
    elif new:
        text = re.sub(r"^#\s*IgnorePkg\s*=.*$", line, text, count=1, flags=re.M) \
            if re.search(r"^#\s*IgnorePkg\s*=", text, re.M) else text.replace("[options]\n", f"[options]\n{line}\n", 1)
    bak = PACMAN_CONF + ".plundergear-bak"
    if not os.path.exists(bak):
        shutil.copy2(PACMAN_CONF, bak)
    with _AtomicFile(PACMAN_CONF) as f:
        f.write(text)


def guard_cachyos():
    """Every CachyOS package that would replace one of the user's own programs goes into IgnorePkg (pacman then
    skips that replacement, nothing else changes) and is noted - the app offers the switch, the user picks.
    Entries whose program is gone (removed, or switched by hand) go again."""
    if not cachyos_repo_on():
        return
    st = _keep_state()
    found = cachyos_replacers()
    have = set(subprocess.run(["pacman", "-Qq"], env=ENV, capture_output=True, text=True).stdout.split())
    pk = _packagers([r for r, old in st.items() if old == [r] and r in have])
    gone = [r for r, old in st.items()
            if (old == [r] and (r not in have or _built_by_cachyos(pk.get(r, "")))) or
            (old != [r] and (r in have or not any(o in have for o in old)))]
    for r in gone:
        st.pop(r, None)
    for r, old in found.items():
        st[r] = old
    _ignore_edit(list(found), gone)
    _write_keep(st)
    if found:
        say("kept as they are (CachyOS has its own build): " + ", ".join(sorted({o for v in found.values() for o in v})))


def switch_cachyos(names: list) -> int:
    """The user picked these CachyOS builds: out of IgnorePkg, and an upgrade puts them in place of theirs."""
    st = _keep_state()
    names = [n for n in names if n in st]
    if not names:
        return 2
    _ignore_edit([], names)
    rc = run(["pacman", "-Syu", "--noconfirm"], tail=40).returncode
    same = [n for n in names if st.get(n) == [n]]
    if rc == 0 and same:            # the same version would stay the user's own build - CachyOS's on purpose
        rc = run(["pacman", "-S", "--noconfirm"] + same, tail=40).returncode
    for n in names:
        st.pop(n, None)
    _write_keep(st)
    return rc


def nvidia_modules(kernel: str) -> list:
    """The NVIDIA kernel module package that goes with a kernel (DKMS builds itself - only headers)."""
    have = subprocess.run(["pacman", "-Qq"], capture_output=True, text=True).stdout.split()
    if any(p.endswith("-dkms") and p.startswith("nvidia") for p in have):
        return []
    mods = [p for p in have if p in ("nvidia", "nvidia-open", "nvidia-lts", "nvidia-open-lts") or
            re.fullmatch(r"linux-cachyos(-lts)?-nvidia(-open)?", p) or re.fullmatch(r"linux\d{2,3}-nvidia(-open)?", p)]
    if not mods:
        return []
    open_ = any("nvidia-open" in p for p in mods)
    if re.fullmatch(MANJARO_KERNEL, kernel):               # Manjaro: linux612-nvidia(-open)
        return [f"{kernel}-nvidia-open" if open_ else f"{kernel}-nvidia"]
    if kernel == "linux-cachyos-deckify":                # CachyOS builds only the open module for it
        if not open_:
            raise RuntimeError(f"{kernel} has only NVIDIA's open driver (nvidia-open) - you have the other one")
        return [f"{kernel}-nvidia-open"]
    if is_cachyos_kernel(kernel):
        return [f"{kernel}-nvidia-open" if open_ else f"{kernel}-nvidia"]
    if kernel == "linux-lts":
        return ["nvidia-open-lts" if open_ else "nvidia-lts"]
    if kernel != "linux":                   # Arch builds no NVIDIA module for linux-zen: DKMS only
        raise RuntimeError(f"{kernel} needs NVIDIA's DKMS driver ({'nvidia-open-dkms' if open_ else 'nvidia-dkms'}"
                           ") - the ready-made one you have works only with Arch's own kernels")
    return ["nvidia-open" if open_ else "nvidia"]


def kernel_packages(name: str) -> list:
    return [name, headers_of(name)] + nvidia_modules(name)


def repo_version(pkg: str) -> str:
    p = subprocess.run(["pacman", "-Si", pkg], env=ENV, capture_output=True, text=True)
    m = re.search(r"^Version\s*:\s*(\S+)", p.stdout, re.M)
    return m.group(1) if m else ""


def version_files(name: str, ver: str) -> list:
    """The kernel's packages at that version: from the package cache when there, else from the archive."""
    out = []
    for pkg in kernel_packages(name):
        local = os.path.join(PKG_CACHE, f"{pkg}-{ver}-x86_64.pkg.tar.zst")
        if os.path.isfile(local):
            out.append(local)
        else:
            if name not in ARCHIVE:                        # Manjaro has no archive: only what is on the computer
                raise RuntimeError(f"{pkg} {ver} is not in the package cache")
            out.append(ARCHIVE[name].format(first=pkg[0], pkg=pkg, ver=ver))
    return out


def _hold_state() -> dict:
    try:
        return json.load(open(HOLD_STATE))
    except (OSError, ValueError):
        return {}


PKG_FILE_RE = r"/[\w./+@-]+\.pkg\.tar\.(zst|xz|gz)"


def aur_install(files: list, remove: list) -> int:
    """Packages the user just built from the AUR (makepkg, as the user) go in - in place of CachyOS's build of
    the same program. --ask=4: yes to "X and Y are in conflict, remove Y?" (the -bin conflicts with CachyOS's).
    Without a declared conflict (only the same files): CachyOS's goes first, and comes back from the cache if
    the new one fails."""
    files = [f for f in files if re.fullmatch(PKG_FILE_RE, f) and os.path.isfile(f) and not os.path.islink(f)]
    if not files:
        say("nothing built to put in")
        return 2
    rc = run(["pacman", "-U", "--noconfirm", "--ask=4"] + files, tail=40).returncode
    have = set(subprocess.run(["pacman", "-Qq"], env=ENV, capture_output=True, text=True).stdout.split())
    remove = [r for r in remove if r in have]
    if rc == 0 or not remove:
        return rc
    old = []
    for r in remove:
        ver = (subprocess.run(["pacman", "-Q", r], env=ENV, capture_output=True, text=True).stdout.split() + ["", ""])[1]
        old += sorted(glob.glob(f"/var/cache/pacman/pkg/{glob.escape(r)}-{glob.escape(ver)}-*.pkg.tar.*[!g]"))[-1:]
    run(["pacman", "-Rdd", "--noconfirm"] + remove)
    rc = run(["pacman", "-U", "--noconfirm"] + files, tail=40).returncode
    if rc != 0 and old:
        say("the new one did not go in - CachyOS's build back from the package cache")
        run(["pacman", "-U", "--noconfirm"] + old)
    return rc


def cachyos_leftovers() -> dict:
    """Programs CachyOS's repository built that are still in (no CachyOS kernel any more):
    {"repo": [names Arch's / the system's other repositories have], "rest": [the others]}."""
    have = set(subprocess.run(["pacman", "-Qq"], env=ENV, capture_output=True, text=True).stdout.split())
    own = (_repo_names(True) & have) - {"cachyos-keyring", "cachyos-mirrorlist"} - set(KERNELS) - \
        {headers_of(k) for k in KERNELS}
    mine = sorted(n for n, pk in _packagers(own).items() if _built_by_cachyos(pk))
    other = _repo_names(False)
    return {"repo": [n for n in mine if n in other], "rest": [n for n in mine if n not in other]}


def cachyos_off() -> int:
    """CachyOS's package source out again (only the one PlunderGear put in): its builds that Arch has go back to
    Arch's, its line + the programs it guarded out of IgnorePkg, its keyring / mirror list / key out.
    The AUR ones were already built and put in by the app (as the user) before this."""
    if not cachyos_repo_ours():
        say("CachyOS's package source was not put in by PlunderGear - it stays")
        return 2
    if any(k for k in KERNELS if is_cachyos_kernel(k) and
           subprocess.run(["pacman", "-Q", k], env=ENV, capture_output=True).returncode == 0):
        say("a CachyOS kernel is still in - remove it first")
        return 1
    if cachyos_cpu_on():
        say("CachyOS's builds for the processor are still on - turn them off first")
        return 1
    left = cachyos_leftovers()
    if left["repo"]:
        # Arch's repositories come first in pacman.conf: a plain -S takes Arch's build (an older one too)
        rc = run(["pacman", "-S", "--noconfirm"] + left["repo"], tail=40).returncode
        if rc != 0:
            return rc
    st = _keep_state()
    _ignore_edit([], list(st))
    try:
        os.unlink(CACHYOS_KEEP)
    except OSError:
        pass
    text = open(PACMAN_CONF).read()
    text = re.sub(r"\n*# PlunderGear: CachyOS \([^\n]*\n\[cachyos\]\n(?:(?:Include|Server|SigLevel)\s*=[^\n]*\n?)*",
                  "\n", text)
    with _AtomicFile(PACMAN_CONF) as f:
        f.write(text.rstrip("\n") + "\n")
    if cachyos_repo_on():
        say("the [cachyos] lines could not be taken out of pacman.conf")
        return 1
    for f in glob.glob("/var/lib/pacman/sync/cachyos.*"):
        _unlink_quiet(f)
    pk = [p for p in ("cachyos-keyring", "cachyos-mirrorlist")
          if subprocess.run(["pacman", "-Q", p], env=ENV, capture_output=True).returncode == 0]
    if pk:
        run(["pacman", "-Rns", "--noconfirm"] + pk)
    run(["pacman-key", "--delete", CACHYOS_KEY])
    if left["rest"]:
        say("still in, without updates from a package source: " + ", ".join(left["rest"]))
    return 0


def _unlink_quiet(f: str):
    try:
        os.unlink(f)
    except OSError:
        pass


def _ignore_line(text: str):
    m = re.search(r"^IgnorePkg\s*=\s*(.*)$", text, re.M)
    return m, (m.group(1).split() if m else [])


def hold(name: str, on: bool, pkgs: list = None):
    """Keep a kernel at its version: its packages go into pacman.conf's IgnorePkg (ours only, the user's own
    entries stay). pkgs: other packages kept back under the key name (History's Go back: "pkg:<first>")."""
    pk = pkgs if pkgs is not None else kernel_packages(name)
    text = open(PACMAN_CONF).read()
    m, cur = _ignore_line(text)
    st = _hold_state()
    ours = set(st.get(name, []))
    if on:
        add = [p for p in pk if p not in cur]
        new = cur + add
        st[name] = sorted(ours | set(add))
    else:
        new = [p for p in cur if p not in ours]
        st.pop(name, None)
    line = "IgnorePkg = " + " ".join(new) if new else "#IgnorePkg   ="
    if m:
        text = text[:m.start()] + line + text[m.end():]
    elif new:
        text = re.sub(r"^#\s*IgnorePkg\s*=.*$", line, text, count=1, flags=re.M) \
            if re.search(r"^#\s*IgnorePkg\s*=", text, re.M) else text.replace("[options]\n", f"[options]\n{line}\n", 1)
    bak = PACMAN_CONF + ".plundergear-bak"
    if not os.path.exists(bak):
        shutil.copy2(PACMAN_CONF, bak)
    with _AtomicFile(PACMAN_CONF) as f:
        f.write(text)
    os.makedirs(os.path.dirname(HOLD_STATE), exist_ok=True)
    with open(HOLD_STATE, "w") as f:
        json.dump(st, f)
    say(f"{name.removeprefix(BACK_HOLD_PREFIX)}: {'kept at this version (updates skip it)' if on else 'updates again'}")


def held(name: str) -> bool:
    try:
        _m, cur = _ignore_line(open(PACMAN_CONF).read())
    except OSError:
        return False
    return name in cur


def install_version(name: str, ver: str, keep: bool) -> int:
    if not re.fullmatch(VERSION_RE, ver):
        say("not a version")
        return 2
    if is_cachyos_kernel(name):
        add_cachyos_repo()
    if held(name):
        hold(name, False)
    if ver == repo_version(name):
        rc = run(["pacman", "-S", "--noconfirm"] + kernel_packages(name), tail=30).returncode
    else:
        rc = run(["pacman", "-U", "--noconfirm"] + version_files(name, ver), tail=30).returncode
    if rc == 0 and keep:
        hold(name, True)
    regen_boot()
    return rc


def kernel(step: str, name: str, ver: str = "", keep: bool = False) -> int:
    say(f"@@KERNEL {step} {name}")
    if not known_kernel(name):
        return 2
    if is_cachyos_kernel(name) and step in ("install", "version", "unhold") and cachyos_repo_on():
        run(["pacman", "-Sy"], check=True)
        guard_cachyos()
    if step in ("install", "version", "pin"):
        pin_grub_default()
    if step == "pin":                       # before an AUR kernel is built (its file would sort on top)
        return 0
    if step == "regen":                     # an AUR kernel the user just built: only its boot menu line
        regen_boot()
        return 0
    if step == "install":
        if not offered_kernel(name):
            say("this kernel is no longer offered here - Arch's, Arch's Zen, CachyOS's and their LTS ones are")
            return 2
        if name in AUR_KERNELS:
            say("this one comes from the AUR - it is built as the user, not here")
            return 2
        if is_cachyos_kernel(name):
            add_cachyos_repo()
        pk = [name, headers_of(name)] + nvidia_modules(name)     # before a source goes in: it may say no
        if name == MAINLINE:
            add_miffe_repo()
        rc = run(["pacman", "-Syu", "--noconfirm", "--needed"] + pk, tail=40).returncode
        if name == MAINLINE and rc != 0 and \
                subprocess.run(["pacman", "-Q", name], env=ENV, capture_output=True).returncode != 0:
            drop_miffe_repo()
        regen_boot()
        return rc
    if step == "remove":
        if name == running_kernel():
            say("this is the kernel running now - start the other one first")
            return 1
        others = [k for k in kernel_names() if k != name and
                  subprocess.run(["pacman", "-Q", k], capture_output=True).returncode == 0]
        if not others:
            say("it is the only kernel - it stays")
            return 1
        extra = [p for p in [headers_of(name)] + nvidia_modules(name)
                 if subprocess.run(["pacman", "-Q", p], capture_output=True).returncode == 0]
        rc = run(["pacman", "-Rns", "--noconfirm", name] + extra).returncode
        if rc == 0 and held(name):
            hold(name, False)
        if rc == 0 and name == MAINLINE:
            drop_miffe_repo()
        if rc == 0 and default_kernel() == name:
            set_default(others[0])
        regen_boot()
        if rc == 0 and bootloader() == "systemd-boot" and not os.path.exists("/usr/bin/reinstall-kernels"):
            sdboot_entries(removed=name)
        return rc
    if step == "default":
        return set_default(name)
    if step == "version":
        return install_version(name, ver, keep)
    if step == "unhold":
        hold(name, False)
        rc = run(["pacman", "-Syu", "--noconfirm", "--needed"] + kernel_packages(name), tail=30).returncode
        regen_boot()
        return rc
    return 2


def default_kernel() -> str:
    if bootloader() == "grub":
        return default_kernel_user()
    p = subprocess.run(["bootctl", "status"], capture_output=True, text=True)
    m = re.search(r"Default Boot Loader Entry:.*?\n(?:.*\n){0,4}?\s*linux: (\S+)", p.stdout)
    return kernel_of_path(m.group(1)) if m else ""


def default_kernel_user() -> str:
    """The kernel that starts by itself, as far as the user can tell (GRUB: our GRUB_TOP_LEVEL line;
    Limine / systemd-boot: "" - Limine starts the last pick)."""
    if bootloader() == "systemd-boot":
        return _sdboot_default_user()
    if bootloader() != "grub":
        return ""
    try:
        m = re.search(r'^GRUB_TOP_LEVEL=["\']?(/boot/vmlinuz-[\w.-]+)', open("/etc/default/grub").read(), re.M)
    except OSError:
        return ""
    if m:
        return kernel_of_path(m.group(1))
    # no line of ours: with GRUB_DEFAULT=0 the top entry starts - grub-mkconfig's own order
    return grub_first_kernel() if grub_default_setting() == "0" else ""


def grub_default_setting() -> str:
    try:
        m = re.search(r"^GRUB_DEFAULT=(.*)$", open("/etc/default/grub").read(), re.M)
    except OSError:
        return ""
    return m.group(1).strip().strip("'\"") if m else "0"


def grub_first_kernel() -> str:
    """The kernel grub-mkconfig puts on top (without GRUB_TOP_LEVEL): 10_linux reverse version-sorts the FILE
    NAMES, not the kernel versions - /boot/vmlinuz-linux-cachyos comes before /boot/vmlinuz-linux, -zen before
    -lts (11-30: a new CachyOS kernel took over by itself). Same pipeline as 10_linux."""
    files = []
    for pat in ("/boot/vmlinuz-*", "/vmlinuz-*", "/boot/kernel-*"):
        files += [f for f in glob.glob(pat) if os.path.isfile(f) and not f.endswith(".old")
                  and not re.search(r"(\.dpkg-[a-z]+|\.rpm[a-z]+|~|\.sig|\.bak)$", f)]
    if not files:
        return ""
    p = subprocess.run(["sort", "-V", "-r"], input="".join(f + " 2\n" for f in files), env=ENV,
                       capture_output=True, text=True)
    first = (p.stdout.splitlines() or [""])[0]
    return kernel_of_path(first[:-2] if first.endswith(" 2") else first)


def _write_top_level(name: str):
    """GRUB_TOP_LEVEL in /etc/default/grub: that kernel on top of the menu (starts by itself)."""
    path = "/etc/default/grub"
    bak = path + ".plundergear-bak"
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
    t = open(path).read()
    line = f'GRUB_TOP_LEVEL="{kernel_files(name)[0]}"'
    if re.search(r"^#?\s*GRUB_TOP_LEVEL=", t, re.M):
        t = re.sub(r"^#?\s*GRUB_TOP_LEVEL=.*$", line, t, flags=re.M)
    else:
        t = t.rstrip("\n") + f"\n# PlunderGear: the kernel that starts by default\n{line}\n"
    with _AtomicFile(path) as f:
        f.write(t)


def pin_grub_default():
    """Before a new kernel: what starts by itself now gets our GRUB_TOP_LEVEL line, so the new one doesn't
    take the top of the menu by its file name. It becomes the default only when the user says so."""
    if bootloader() != "grub":
        return
    try:
        if re.search(r"^GRUB_TOP_LEVEL=", open("/etc/default/grub").read(), re.M):
            return
    except OSError:
        return
    if grub_default_setting() != "0":
        return
    cur = grub_first_kernel()
    if cur:
        _write_top_level(cur)
        say(f"{cur} keeps starting by itself")


def _sdboot_default_user() -> str:
    """systemd-boot's default entry as the user can see it: the EFI variable `bootctl set-default` writes
    (Start with this) -> our plundergear-<kernel>.conf, or the entry file when /boot is readable."""
    try:
        raw = open("/sys/firmware/efi/efivars/LoaderEntryDefault-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f",
                   "rb").read()[4:]
        entry = raw.decode("utf-16-le", "replace").rstrip("\0")
    except OSError:
        return ""
    if entry.startswith("plundergear-") and entry.endswith(".conf"):
        return entry[len("plundergear-"):-len(".conf")]
    for d in ("/boot", "/efi", "/boot/efi"):
        try:
            for line in open(os.path.join(d, "loader", "entries", entry)):
                if line.startswith("linux"):
                    return kernel_of_path(line.split(None, 1)[1].strip())
        except OSError:
            continue
    return ""


def set_default(name: str) -> int:
    if bootloader() == "grub":
        _write_top_level(name)
        return run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"]).returncode
    if bootloader() == "systemd-boot":
        p = subprocess.run(["bootctl", "list", "--json=short"], capture_output=True, text=True)
        try:
            entries = json.loads(p.stdout or "[]")
        except ValueError:
            entries = []
        for e in entries:
            lin = str(e.get("linux") or "")
            if kernel_of_path(lin) == name and "fallback" not in str(e.get("id")):
                return run(["bootctl", "set-default", e["id"]]).returncode
    say("couldn't find its boot menu entry")
    return 1


# ------------------------------------------------------------------ History: Go back (user 12-09)
# the same as history.py's (this file runs as root on its own: it imports nothing of the app)
BACK_NAME_RE = r"[a-z0-9@_+][a-z0-9@._+-]*"
BACK_VERSION_RE = r"(\d+:)?[0-9A-Za-z.+_~]+-\d+(\.\d+)?"
BACK_HOLD_PREFIX = "pkg:"
def _back_file(name: str, ver: str, home: str) -> str:
    """The cached package file of that version: pacman's cache, or the user's AUR helper's build folder."""
    if not re.fullmatch(BACK_NAME_RE, name) or not re.fullmatch(BACK_VERSION_RE, ver):
        return ""
    for d in (PKG_CACHE, os.path.join(home, ".cache/yay", name), os.path.join(home, ".cache/paru/clone", name)):
        for f in sorted(glob.glob(os.path.join(glob.escape(d), f"{glob.escape(name)}-{glob.escape(ver)}-*.pkg.tar.*"))):
            if not re.fullmatch(rf"{re.escape(name)}-{re.escape(ver)}-(x86_64|any|x86_64_v[234]|znver4)"
                                r"\.pkg\.tar\.(zst|xz|gz)", os.path.basename(f)):
                continue
            st = os.lstat(f)
            if os.path.islink(f) or not os.path.isfile(f) or (d != PKG_CACHE and st.st_uid not in (0, os.stat(home).st_uid)):
                continue
            return f
    return ""


def go_back(pairs: list, keep: bool, uid: int) -> int:
    """The versions before go back in (pacman -U from the cache); keep: updates skip them until let go."""
    import pwd
    home = pwd.getpwuid(uid).pw_dir
    files = []
    for name, ver in pairs:
        f = _back_file(str(name), str(ver), home)
        if not f:
            say(f"{name} {ver} is not on this computer any more")
            return 2
        files.append(f)
    rc = run(["pacman", "-U", "--noconfirm"] + files, tail=40).returncode
    if rc == 0 and keep:
        names = [str(n) for n, _v in pairs]
        hold(BACK_HOLD_PREFIX + names[0], True, names)
    return rc


def let_update(first: str) -> int:
    """A package kept back by Go back updates again."""
    if not re.fullmatch(BACK_NAME_RE, first):
        return 2
    hold(BACK_HOLD_PREFIX + first, False, [])
    return 0


# ------------------------------------------------------------------ entry
def main(plan_path: str, uid: str) -> int:
    if os.geteuid() != 0:
        return 2
    if not re.fullmatch(rf"/run/user/{int(uid)}/plundergear-firstaid-[0-9-]+\.json", plan_path):
        return 2
    try:
        st = os.lstat(plan_path)
        if st.st_uid != int(uid) or os.path.islink(plan_path):
            raise OSError("not the user's own file")
        plan = json.load(open(plan_path))
    except (OSError, ValueError) as e:
        say(f"The plan could not be read ({e}).")
        return 2
    finally:
        try:
            os.unlink(plan_path)
        except OSError:
            pass
    if int(plan.get("uid", -1)) != int(uid):
        return 2
    try:
        if plan.get("fix") in FIX_IDS:
            return fix(plan["fix"])
        if plan.get("cachyos") == "guard":
            run(["pacman", "-Sy"], check=True)
            guard_cachyos()
            return 0
        if plan.get("cachyos") == "aur-install" and isinstance(plan.get("files"), list):
            return aur_install([str(f) for f in plan["files"]][:50],
                               [str(n) for n in plan.get("remove") or []][:50])
        if plan.get("cachyos") == "off":
            return cachyos_off()
        if plan.get("cachyos") == "switch" and isinstance(plan.get("names"), list):
            return switch_cachyos([str(n) for n in plan["names"]][:50])
        if isinstance(plan.get("back"), list) and plan["back"]:
            pairs = [(str(p[0]), str(p[1])) for p in plan["back"][:200] if isinstance(p, list) and len(p) == 2]
            return go_back(pairs, bool(plan.get("keep")), int(uid))
        if isinstance(plan.get("let-update"), str):
            return let_update(plan["let-update"])
        k = plan.get("kernel")
        if k in ("install", "remove", "default", "version", "unhold", "regen", "pin"):
            return kernel(k, str(plan.get("name")), str(plan.get("version") or ""), bool(plan.get("keep")))
    except Exception as e:                                    # noqa: BLE001 - shown in the job's log
        say(f"stopped: {e}")
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
