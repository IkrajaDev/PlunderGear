# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""System tweaks - the part that changes the system (run as root by root_helper "tweaks-apply PLANFILE").

The plan only names tweaks and on/off: every file, value and service is fixed here, nothing comes from the
plan but ids from TWEAK_IDS. Each tweak writes only its own files (plundergear in the name); switching off
removes exactly those. A shared file (pacman.conf, grub) is backed up once before the first change.
Also read (not changed) from the user side: the same paths tell whether a tweak is on.

Plan file: /run/user/<uid>/plundergear-tweaks-<stamp>.json = {"uid": n, "set": {"zram": true, ...}}"""

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin", "LC_ALL": "C", "HOME": "/root"}
STATE = "/var/lib/plundergear/tweaks.json"      # what was there before us (zswap on/off, old timeout...)

# ---- the files each tweak owns
ZRAM_CONF = "/etc/systemd/zram-generator.conf"
ZRAM_SYSCTL = "/etc/sysctl.d/99-plundergear-zram.conf"
ZSWAP_OFF = "/etc/tmpfiles.d/plundergear-zswap-off.conf"
THP_FILE = "/etc/tmpfiles.d/plundergear-thp.conf"
SYSCTL_DIRS = ("/etc/sysctl.d/*.conf", "/run/sysctl.d/*.conf", "/usr/lib/sysctl.d/*.conf")
SPLITLOCK = "/etc/sysctl.d/99-plundergear-splitlock.conf"
SHADER_ENV = "/etc/environment.d/90-plundergear-shader-cache.conf"
DIRTY = "/etc/sysctl.d/99-plundergear-dirty.conf"
DIRTY_DISKS = "/etc/udev/rules.d/61-plundergear-slow-disks.rules"
WIFI_PS = "/etc/NetworkManager/conf.d/99-plundergear-wifi-powersave.conf"
OOMD_FILES = ("/etc/systemd/system/system.slice.d/10-oomd-per-slice-defaults.conf",
              "/etc/systemd/user/slice.d/10-oomd-per-slice-defaults.conf",
              "/etc/systemd/user/session.slice.d/10-ignore-session-slice.conf")
IOSCHED = "/etc/udev/rules.d/60-plundergear-ioschedulers.rules"
JOURNAL = "/etc/systemd/journald.conf.d/99-plundergear-size.conf"
SHUTDOWN = ("/etc/systemd/system.conf.d/99-plundergear-timeout.conf",
            "/etc/systemd/user.conf.d/99-plundergear-timeout.conf")
PACMAN_CONF = "/etc/pacman.conf"
REFLECTOR_CONF = "/etc/xdg/reflector/reflector.conf"
# "Fastest mirrors every week": Dry dock's Rank mirrors (rate-mirrors, every list, from the home country) on a
# weekly timer - the script is copied root-owned out of the app folder, the timer never runs a user's file
WEEKLY_SCRIPT = "/var/lib/plundergear/weekly-mirrors.py"
WEEKLY_UNIT = "plundergear-mirrors"
MIRRORS_BEFORE = "/var/lib/plundergear/mirrors-before"          # the lists as they were at switch-on
MIRRORS_WEEKLY = "/var/lib/plundergear/mirrors-weekly.json"     # {list: sha256 of what the timer wrote}
WEEKLY_FILES = {f"/etc/systemd/system/{WEEKLY_UNIT}.service":
                "# PlunderGear: Tweaks -> Fastest mirrors every week\n[Unit]\n"
                "Description=PlunderGear: rank the mirrors (fastest first)\n"
                "Wants=network-online.target\nAfter=network-online.target\n\n"
                f"[Service]\nType=oneshot\nExecStart=/usr/bin/python3 -I {WEEKLY_SCRIPT}\nNice=10\n"
                "TimeoutStartSec=45min\n",
                f"/etc/systemd/system/{WEEKLY_UNIT}.timer":
                "# PlunderGear: Tweaks -> Fastest mirrors every week\n[Unit]\n"
                "Description=PlunderGear: rank the mirrors every week\n\n"
                "[Timer]\nOnCalendar=weekly\nPersistent=true\nRandomizedDelaySec=12h\n\n"
                "[Install]\nWantedBy=timers.target\n"}
GRUB_DEFAULT = "/etc/default/grub"
LOADER_CONF = "/boot/loader/loader.conf"

TWEAK_IDS = ("ananicy", "zram", "splitlock", "shadercache", "dirty", "wifi", "oomd", "fstrim", "iosched",
             "journal", "pacman", "paccache", "reflector", "shutdown", "waitonline", "bluetooth", "fish", "vram",
             "numlock")
_UID = None          # the user the plan is for (main) - "fish" changes that user's shell

# The fixed files a tweak writes, exactly as this version writes them. A file an older PlunderGear wrote
# differently (an old rule with a known fault) is "outdated": First aid offers to write it again (outdated()).
OWN_FILES = {
    "splitlock": {SPLITLOCK: "# PlunderGear: some Windows games (Proton) slow down with it\n"
                             "kernel.split_lock_mitigate = 0\n"},
    "shadercache": {SHADER_ENV: "# PlunderGear: room for compiled game shaders - less stutter after the first run\n"
                                "MESA_SHADER_CACHE_MAX_SIZE=12G\n__GL_SHADER_DISK_CACHE_SIZE=12000000000\n"},
    # CachyOS' values since 2026-11 (the 256 / 64 MB for every drive before them held fast drives back)
    "dirty": {DIRTY: "# PlunderGear: less unwritten data waits in memory - no freeze while copying\n"
                     "vm.dirty_ratio = 10\nvm.dirty_background_ratio = 3\n",
              DIRTY_DISKS: "# PlunderGear: slow drives get a small share of it, USB ones the smallest (last: it wins)\n" +
                           "".join(f'ACTION=="add|change", SUBSYSTEM=="block", ENV{{DEVTYPE}}=="disk", {which}, '
                                   f'ATTR{{bdi/strict_limit}}="1", ATTR{{bdi/max_bytes}}="{size}"\n'
                                   for which, size in (('ATTR{removable}=="1"', 268435456),
                                                       ('KERNEL=="sd[a-z]*", ATTR{queue/rotational}=="1"', 268435456),
                                                       ('KERNEL=="mmcblk[0-9]*"', 268435456),
                                                       ('ENV{ID_BUS}=="usb"', 16777216)))},
    "wifi": {WIFI_PS: "# PlunderGear: Wi-Fi never naps - steadier ping\n[connection]\nwifi.powersave = 2\n"},
    "oomd": {OOMD_FILES[0]: "[Slice]\nManagedOOMSwap=kill\nManagedOOMMemoryPressure=kill\n"
                            "ManagedOOMMemoryPressureLimit=80%\n",
             OOMD_FILES[1]: "[Slice]\nManagedOOMSwap=kill\nManagedOOMMemoryPressure=kill\n"
                            "ManagedOOMMemoryPressureLimit=80%\n",
             OOMD_FILES[2]: "[Slice]\nManagedOOMPreference=omit\n"},
    "iosched": {IOSCHED: "# PlunderGear: the I/O scheduler each kind of drive likes best (ArchWiki)\n"
                         'ACTION=="add|change", KERNEL=="nvme[0-9]*", ATTR{queue/rotational}=="0", '
                         'ATTR{queue/scheduler}="none"\n'
                         'ACTION=="add|change", KERNEL=="sd[a-z]*|mmcblk[0-9]*", ATTR{queue/rotational}=="0", '
                         'ATTR{queue/scheduler}="mq-deadline"\n'
                         'ACTION=="add|change", KERNEL=="sd[a-z]*", ATTR{queue/rotational}=="1", '
                         'ATTR{queue/scheduler}="bfq"\n'},
    "journal": {JOURNAL: "# PlunderGear: the system log stays small\n[Journal]\nSystemMaxUse=500M\n"},
    "shutdown": {f: "# PlunderGear: a stuck program doesn't hold up shutdown for 90 s\n"
                    "[Manager]\nDefaultTimeoutStopSec=10s\n" for f in SHUTDOWN},
}


def _write_own(tid: str):
    for path, text in OWN_FILES[tid].items():
        _write(path, text)


def _old_reflector() -> bool:
    """Turned on by an older PlunderGear: reflector's own timer with PlunderGear's reflector.conf."""
    return "PlunderGear" in _read(REFLECTOR_CONF) and unit_enabled("reflector.timer")


def _old_reflector_off():
    """The older version's reflector set-up goes: its timer off, the distro's reflector.conf back."""
    if "PlunderGear" not in _read(REFLECTOR_CONF):
        return
    run(["systemctl", "disable", "--now", "reflector.timer"])
    if os.path.isfile(REFLECTOR_CONF + ".plundergear-bak"):
        _put_back(REFLECTOR_CONF)
    else:
        _rm(REFLECTOR_CONF)


def _mirrors_keep():
    from importlib import util
    spec = util.spec_from_file_location("_weekly", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                "weekly_mirrors.py"))
    w = util.module_from_spec(spec)
    spec.loader.exec_module(w)
    for path in w.files():
        _write(os.path.join(MIRRORS_BEFORE, os.path.basename(path)), _read(path))


def _mirrors_back():
    """The lists from before - only where the timer wrote the one in use (a list ranked by hand since stays)."""
    try:
        weekly = json.loads(_read(MIRRORS_WEEKLY) or "{}")
    except ValueError:
        weekly = {}
    for path, sha in weekly.items():
        old = os.path.join(MIRRORS_BEFORE, os.path.basename(path))
        if os.path.isfile(old) and hashlib.sha256(_read(path).encode()).hexdigest() == sha:
            _write(path, _read(old))
    _rm(*glob.glob(MIRRORS_BEFORE + "/*"), MIRRORS_WEEKLY)


def weekly_mirrors(on: bool):
    _old_reflector_off()
    if on:
        if not os.path.isfile(WEEKLY_SCRIPT):
            _mirrors_keep()
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "weekly_mirrors.py")
        with open(src) as f:
            _write(WEEKLY_SCRIPT, f.read())
        _chmod(WEEKLY_SCRIPT, 0o755)
        for path, text in WEEKLY_FILES.items():
            _write(path, text)
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "enable", f"{WEEKLY_UNIT}.timer"])
        run(["systemctl", "start", f"{WEEKLY_UNIT}.timer"])
    else:
        run(["systemctl", "disable", "--now", f"{WEEKLY_UNIT}.timer"])
        _mirrors_back()
        _rm(*WEEKLY_FILES, WEEKLY_SCRIPT)
        run(["systemctl", "daemon-reload"])


def _weekly_outdated() -> bool:
    """On, but set up by an older version (reflector) or with an older copy of the script / units."""
    if _old_reflector():
        return True
    if not os.path.isfile(WEEKLY_SCRIPT):
        return False
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "weekly_mirrors.py")
    return _read(WEEKLY_SCRIPT) != _read(src) or any(_read(p) != t for p, t in WEEKLY_FILES.items())


def outdated() -> list:
    """Tweaks that are on, but with a file an older PlunderGear wrote differently - written again they get this
    version's fixes. Only files with our own mark count (oomd's have none: only when all three are there)."""
    out = []
    for tid, files in OWN_FILES.items():
        there = {p: _read(p) for p in files if os.path.isfile(p)}
        if not there:
            continue
        if tid == "oomd" and len(there) < len(files):
            continue
        if tid != "oomd" and not all("PlunderGear" in t for t in there.values()):
            continue
        if any(there.get(p) != t for p, t in files.items()):
            out.append(tid)
    if _weekly_outdated():
        out.append("reflector")
    return out


def _running(unit: str) -> bool:
    try:
        return subprocess.run(["/usr/bin/systemctl", "is-active", "--quiet", unit], capture_output=True).returncode == 0
    except OSError:
        return True                       # can't tell: never a false alarm


_SERVICE = {"ananicy": "ananicy-cpp.service", "oomd": "systemd-oomd.service", "fstrim": "fstrim.timer",
            "paccache": "paccache.timer"}


def drift(tid: str) -> str:
    """A tweak that should be on (user 01-01: "did an update change it?") - what is wrong with it now: "off", "file"
    (its settings file is gone or different), "value" (the running system has another value), "stopped" (its
    service); "" = as it was set. Only looks."""
    if not is_on(tid):
        return "off"
    for p, text in OWN_FILES.get(tid, {}).items():
        if tid == "oomd" and p == OOMD_FILES[1] and proc_hidden():
            continue
        if _read(p) != text:
            return "file"
    if tid == "reflector" and _weekly_outdated():
        return "file"
    live = {}
    if tid == "dirty":
        live = {DIRTY_VALUES[2]: "10", DIRTY_VALUES[3]: "3"}
    if tid == "zram":
        if not _ours(ZRAM_CONF):
            return ""                     # somebody else's zram: theirs to set
        if not _read(ZRAM_SYSCTL) or not _read(ZSWAP_OFF):
            return "file"
        if not zram_active():
            return "stopped"
        live = {ZRAM_VALUES[0]: "180", ZRAM_VALUES[1]: "0"}
    if any(os.path.exists(p) and _value(p) != v for p, v in live.items()):
        return "value"
    if tid == "iosched":
        for f in _drives():
            have = _read(f).replace("[", "").replace("]", "").split()
            spins = _read(f.replace("scheduler", "rotational")).strip() == "1"
            want = "none" if "/nvme" in f else "bfq" if spins else "mq-deadline"
            if spins and "/sd" not in f:
                continue                  # the rule has no line for it
            if want in have and _value(f) != want:
                return "value"
    if tid in _SERVICE and not _running(_SERVICE[tid]):
        return "stopped"
    return ""


PACMAN_WANT = {"ParallelDownloads": "10", "Color": None, "ILoveCandy": None, "VerbosePkgLists": None}


def say(text: str):
    print(text, flush=True)


def run(argv, check=False) -> int:
    say("$ " + " ".join(argv))
    try:
        p = subprocess.run(argv, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError as e:
        p = subprocess.CompletedProcess(argv, 127, f"{argv[0]}: {e.strerror}", None)
    for line in (p.stdout or "").splitlines()[-15:]:
        say("  " + line)
    return p.returncode


def _write(path: str, text: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".plundergear-tmp"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())                 # pacman.conf goes through here too: whole after a power cut
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    say(f"wrote {path}")


def _sysfs(path: str, value: str):
    with open(path, "w") as f:
        f.write(value)


def _chmod(path: str, mode: int):
    os.chmod(path, mode)


def _put_back(path: str):
    os.replace(path + ".plundergear-bak", path)
    say(f"{path}: back as it was")


def _rm(*paths):
    for p in paths:
        if os.path.isfile(p) and not os.path.islink(p):
            os.unlink(p)
            say(f"removed {p}")


def _read(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _ours(path: str) -> bool:
    """A file PlunderGear wrote (its first line says so)."""
    return "plundergear" in _read(path).lower()


def _backup_once(path: str):
    bak = path + ".plundergear-bak"
    if os.path.isfile(path) and not os.path.exists(bak):
        shutil.copy2(path, bak)
        say(f"kept a copy: {bak}")


def _state() -> dict:
    try:
        return json.loads(_read(STATE) or "{}")
    except ValueError:
        return {}


def _state_set(**kw):
    s = _state()
    s.update(kw)
    _write(STATE, json.dumps(s, indent=1))


def _state_drop(*keys):
    """Switched off: what was kept for it is used up - the next switch-on looks at the system afresh."""
    s = _state()
    if any(k in s for k in keys):
        _write(STATE, json.dumps({k: v for k, v in s.items() if k not in keys}, indent=1))


# ---- the values that were there before a tweak
# Kernels start with different values of their own (read in their sources 12-07, PlunderGearNotes/
# tweaks-research-2026-12.md): "off" puts back what was measured at switch-on. Another kernel runs by then, or an
# older PlunderGear switched it on: that kernel's own start values. Our files are gone either way, so after the next
# start the kernel itself decides.
_SC = "/proc/sys/"
ZRAM_VALUES = tuple(_SC + v for v in ("vm/swappiness", "vm/page-cluster", "vm/watermark_boost_factor",
                                      "vm/watermark_scale_factor"))
DIRTY_VALUES = tuple(_SC + v for v in ("vm/dirty_bytes", "vm/dirty_background_bytes", "vm/dirty_ratio",
                                       "vm/dirty_background_ratio"))
SPLIT_VALUES = (_SC + "kernel/split_lock_mitigate",)
THP_VALUES = tuple("/sys/kernel/mm/transparent_hugepage/" + v for v in ("enabled", "defrag"))
_START = {ZRAM_VALUES[0]: "60", ZRAM_VALUES[1]: "3", ZRAM_VALUES[2]: "15000", ZRAM_VALUES[3]: "10",
          DIRTY_VALUES[0]: "0", DIRTY_VALUES[1]: "0", DIRTY_VALUES[2]: "20", DIRTY_VALUES[3]: "10",
          SPLIT_VALUES[0]: "1", THP_VALUES[0]: "always", THP_VALUES[1]: "madvise"}
_START_OF = {"cachyos": {ZRAM_VALUES[0]: "100", ZRAM_VALUES[1]: "0", ZRAM_VALUES[2]: "0", SPLIT_VALUES[0]: "0",
                         THP_VALUES[1]: "defer+madvise"},
             "zen": {ZRAM_VALUES[1]: "0", SPLIT_VALUES[0]: "0", THP_VALUES[1]: "defer+madvise"},
             "xanmod": {ZRAM_VALUES[0]: "10"},
             "hardened": {THP_VALUES[0]: "madvise"}}


def kernel_family() -> str:
    """Whose start values the running kernel has: "cachyos", "zen" (Liquorix too), "xanmod", "hardened" or ""."""
    rel = os.uname().release.lower()
    if "cachyos" in rel:
        return "cachyos"
    if re.search(r"[-.](zen|lqx)\d*(-|$)|liquorix", rel):
        return "zen"
    return next((k for k in ("xanmod", "hardened") if k in rel), "")


def _value(path: str) -> str:
    """A kernel value; of a choice ("always [madvise] never") the chosen one."""
    v = _read(path).strip()
    m = re.search(r"\[([^\]]+)\]", v)
    return m.group(1) if m else v


def _keep(tid: str, paths):
    """Called only while our file isn't there: the values are the system's own."""
    _state_set(**{"before_" + tid: {"kernel": os.uname().release,
                                    "values": {p: _value(p) for p in paths if os.path.exists(p)}}})


def _before(tid: str, paths) -> dict:
    kept = _state().get("before_" + tid) or {}
    if kept.get("kernel") == os.uname().release:
        return {p: v for p, v in kept.get("values", {}).items() if p in paths and v}
    own = {**_START, **_START_OF.get(kernel_family(), {})}
    return {p: own[p] for p in paths}


def _values_back(tid: str, paths):
    for p, v in _before(tid, paths).items():
        # the byte and the percent limits switch each other off: a 0 belongs to the one not in use
        if os.path.exists(p) and not (p in DIRTY_VALUES and v == "0"):
            _sysfs(p, v)


_ENABLED: dict = {}                   # (unit, user) -> (when, on): the tweaks list asks ~9 at once


def _units_asked() -> list:
    return ["ananicy-cpp.service", "systemd-oomd.service", "fstrim.timer", "paccache.timer", f"{WEEKLY_UNIT}.timer",
            "NetworkManager-wait-online.service", "bluetooth.service", VRAM_UNIT, "reflector.timer"]


def unit_enabled(unit: str, user: bool = False) -> bool:
    """systemctl is-enabled - the system's units the tweaks ask about in ONE run, kept 3 s (9 runs on the
    window's thread when Gaming > Tools opened, 12-09)."""
    import time
    hit = _ENABLED.get((unit, user))
    if hit is not None and time.monotonic() - hit[0] < 3:
        return hit[1]
    units = [unit] if user else list(dict.fromkeys([unit] + _units_asked()))
    try:
        out = subprocess.run(["/usr/bin/systemctl"] + (["--user"] if user else []) + ["is-enabled"] + units,
                             capture_output=True, text=True).stdout.splitlines()
    except OSError:                       # no systemd (Artix): nothing is "on"
        return False
    now = time.monotonic()
    if len(out) == len(units):
        for u, state in zip(units, out):
            # what is-enabled --quiet counts as enabled (exit 0)
            _ENABLED[(u, user)] = (now, state.strip() in ("enabled", "enabled-runtime", "static", "alias",
                                                           "indirect", "generated", "transient"))
        return _ENABLED[(unit, user)][1]
    try:                                  # a unit systemd doesn't know: asked alone
        return subprocess.run(["/usr/bin/systemctl"] + (["--user"] if user else []) + ["is-enabled", "--quiet", unit],
                              capture_output=True).returncode == 0
    except OSError:
        return False


# ------------------------------------------------------------------ facts (also read from the user side)
def ram_bytes() -> int:
    m = re.search(r"MemTotal:\s+(\d+) kB", _read("/proc/meminfo"))
    return int(m.group(1)) * 1024 if m else 0


def disk_swaps() -> list:
    """[(device or file, priority)] of swap that is not zram."""
    out = []
    for line in _read("/proc/swaps").splitlines()[1:]:
        f = line.split()
        if len(f) >= 5 and not f[0].startswith("/dev/zram"):
            out.append((f[0], int(f[4])))
    return out


def zram_active() -> bool:
    return any(line.startswith("/dev/zram") for line in _read("/proc/swaps").splitlines())


def hibernation() -> bool:
    return "resume=" in _read("/proc/cmdline")


def has_wifi() -> bool:
    return any(os.path.isdir(os.path.join("/sys/class/net", n, "wireless")) for n in os.listdir("/sys/class/net"))


def has_bluetooth() -> bool:
    return os.path.isdir("/sys/class/bluetooth") and bool(os.listdir("/sys/class/bluetooth"))


def has_ssd() -> bool:
    for d in os.listdir("/sys/block"):
        if d.startswith(("loop", "zram", "ram", "sr")):
            continue
        if _read(f"/sys/block/{d}/queue/rotational").strip() == "0":
            return True
    return False


def network_mounts() -> bool:
    """Network drives at start (nfs, smb, _netdev): they need the network before login - keep the wait."""
    for line in _read("/etc/fstab").splitlines():
        f = line.split()
        if len(f) >= 4 and not f[0].startswith("#") and (f[2] in ("nfs", "nfs4", "cifs", "smb3", "sshfs")
                                                         or "_netdev" in f[3]):
            return True
    return False


def splitlock_supported() -> bool:
    return os.path.exists("/proc/sys/kernel/split_lock_mitigate")


LIMINE_CONFS = ("/boot/limine.conf", "/boot/limine/limine.conf", "/boot/EFI/limine/limine.conf", "/efi/limine.conf",
                "/efi/limine/limine.conf", "/boot/efi/limine.conf")


def _efi_loader() -> str:
    """systemd-boot / Limine put their name in the LoaderInfo EFI variable (readable without root,
    unlike CachyOS' /boot)."""
    try:
        raw = open("/sys/firmware/efi/efivars/LoaderInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f", "rb").read()[4:]
        return raw.decode("utf-16-le", "replace").rstrip("\0").lower()
    except OSError:
        return ""


def limine_conf() -> str:
    return next((p for p in LIMINE_CONFS if os.path.isfile(p)), "")


def bootloader() -> str:
    info = _efi_loader()
    if info.startswith("limine") or (not info and (limine_conf() or os.path.isfile("/etc/default/limine"))):
        return "limine"
    if os.path.isfile("/boot/grub/grub.cfg") and os.path.isfile(GRUB_DEFAULT):
        return "grub"
    if os.path.isfile(LOADER_CONF) or info.startswith("systemd-boot"):
        return "systemd-boot"
    if os.path.isfile(GRUB_DEFAULT) and os.path.isfile("/usr/bin/grub-mkconfig") and not os.access("/boot", os.X_OK):
        return "grub"                      # /boot only for root - GRUB set up all the same
    return ""


def _options_lines(text: str) -> list:
    out, inside = [], False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            inside = s == "[options]"
            continue
        if inside:
            out.append(s)
    return out


def pacman_conf_tuned() -> bool:
    opts = _options_lines(_read(PACMAN_CONF))
    for k, v in PACMAN_WANT.items():
        if not any(re.fullmatch(rf"{k}\s*=\s*{v}" if v else k, l) for l in opts):
            return False
    return True


def _size_bytes(v: str) -> float:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([KMGT]?)i?B?\s*", v, re.I)
    if not m:
        return float("inf")
    return float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2).upper()]


def _distro_lines(pattern: str) -> list:
    """Lines of the distro's own config files (packages put them in /usr/lib; ours live in /etc)."""
    out = []
    for f in sorted(glob.glob(pattern)):
        try:
            out += [l.strip() for l in open(f, errors="replace") if l.strip() and not l.lstrip().startswith("#")]
        except OSError:
            continue
    return out


def distro_does(tid: str) -> str:
    """What the distro's own settings package (CachyOS: cachyos-settings) already does for this tweak -
    "" when nothing. Then PlunderGear leaves it alone instead of writing a second, competing setting."""
    if tid == "shutdown":
        for l in _distro_lines("/usr/lib/systemd/system.conf.d/*.conf"):
            m = re.match(r"DefaultTimeoutStopSec\s*=\s*(\d+)\s*s?$", l)
            if m and int(m.group(1)) <= 15:
                return f"programs get {m.group(1)} seconds at shutdown"
    if tid == "journal":
        for l in _distro_lines("/usr/lib/systemd/journald.conf.d/*.conf"):
            m = re.match(r"SystemMaxUse\s*=\s*(\S+)", l)
            if m and _size_bytes(m.group(1)) <= 500 * 1024 ** 2:
                return f"the system log is kept under {m.group(1)}"
    if tid == "iosched":
        if glob.glob("/usr/lib/udev/rules.d/*iosched*.rules"):
            return "each drive gets its own scheduler"
    if tid == "dirty":
        if any(re.match(r"vm\.dirty_(background_)?(ratio|bytes)\s*=", l)
               for l in _distro_lines("/usr/lib/sysctl.d/*.conf")):
            return "big copies are written in smaller steps"
    if tid == "zram":
        if os.path.isfile("/usr/lib/systemd/zram-generator.conf") and not os.path.isfile(ZRAM_CONF):
            return "compressed memory (zram) is on"
    return ""


def kernel_does(tid: str) -> bool:
    """The CachyOS, Zen and Liquorix kernels (on any distro) come with the split lock check off: on without a setting
    of ours, and switching it off would last only until the next start."""
    return (tid == "splitlock" and kernel_family() in ("cachyos", "zen") and not os.path.isfile(SPLITLOCK)
            and is_on("splitlock"))


def is_on(tid: str) -> bool:
    """The real state now (not a saved flag)."""
    if tid == "ananicy":
        return unit_enabled("ananicy-cpp.service")
    if tid == "zram":
        return _ours(ZRAM_CONF) or zram_active()
    if tid == "splitlock":
        # 0 alone isn't enough: an old boot image can leave it behind (12-07) - then nothing keeps it on
        return _read("/proc/sys/kernel/split_lock_mitigate").strip() == "0" and (
            kernel_family() in ("cachyos", "zen") or any(
                re.match(r"-?kernel[./]split_lock_mitigate\s*=\s*0", l) for d in SYSCTL_DIRS for l in _distro_lines(d)))
    if tid == "shadercache":
        return os.path.isfile(SHADER_ENV)
    if tid == "dirty":
        return os.path.isfile(DIRTY)
    if tid == "wifi":
        return os.path.isfile(WIFI_PS)
    if tid == "oomd":
        return unit_enabled("systemd-oomd.service")
    if tid == "fstrim":
        return unit_enabled("fstrim.timer")
    if tid == "iosched":
        return os.path.isfile(IOSCHED)
    if tid == "journal":
        return os.path.isfile(JOURNAL)
    if tid == "pacman":
        return pacman_conf_tuned()
    if tid == "paccache":
        return unit_enabled("paccache.timer")
    if tid == "reflector":
        return unit_enabled(f"{WEEKLY_UNIT}.timer") or _old_reflector()
    if tid == "shutdown":
        return os.path.isfile(SHUTDOWN[0])
    if tid == "waitonline":
        return not unit_enabled("NetworkManager-wait-online.service")
    if tid == "bluetooth":
        return unit_enabled("bluetooth.service")
    if tid == "vram":
        return unit_enabled(VRAM_UNIT) and os.path.exists("/usr/bin/foreground_booster")
    if tid == "fish":
        return login_shell(os.getuid() if _UID is None else _UID) == "fish"
    if tid == "numlock":
        return numlock_value(os.path.join(_home(os.getuid() if _UID is None else _UID), ".config", "kcminputrc")) == "0"
    return False


# ------------------------------------------------------------------ NumLock at start (user 12-16, KDE)
# KDE's [Keyboard] NumLock: 0 = on, 1 = off, 2 = left as it is. Your own session (kcminputrc) and the login screen:
# Plasma Login Manager reads its own user's kdedefaults, SDDM its user's kcminputrc + its own Numlock= setting.
DM_NUMLOCK = {"plasmalogin": ("/var/lib/plasmalogin/.config/kdedefaults/kcminputrc", "plasmalogin"),
              "sddm": ("/var/lib/sddm/.config/kcminputrc", "sddm")}
SDDM_NUMLOCK = "/etc/sddm.conf.d/plundergear-numlock.conf"


def _home(uid: int) -> str:
    import pwd
    try:
        return pwd.getpwuid(uid).pw_dir
    except KeyError:
        return os.path.expanduser("~")


def numlock_value(path: str) -> str:
    group, val = "", ""
    for line in _read(path).splitlines():
        line = line.strip()
        if line.startswith("["):
            group = line
        elif group == "[Keyboard]" and line.split("=", 1)[0].strip() == "NumLock":
            val = line.split("=", 1)[1].strip()
    return val


def numlock_supported() -> bool:
    return bool(shutil.which("kwriteconfig6"))


def display_manager() -> str:
    try:
        return os.path.basename(os.readlink("/etc/systemd/system/display-manager.service")).removesuffix(".service")
    except OSError:
        return ""


def _numlock_file(path: str, owner: str, value: str):
    """kwriteconfig6 as the file's owner (so it stays theirs), its folders made first."""
    import pwd
    try:
        pw = pwd.getpwnam(owner)
    except KeyError:
        return
    base = pw.pw_dir
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
        p = d
        while p.startswith(base) and p != base:              # every folder we made: the owner's
            os.chown(p, pw.pw_uid, pw.pw_gid)
            p = os.path.dirname(p)
    if run(["runuser", "-u", owner, "--", "kwriteconfig6", "--file", path, "--group", "Keyboard", "--key", "NumLock",
            value]) != 0 or numlock_value(path) != value:
        raise RuntimeError(f"NumLock couldn't be set in {path}")


def numlock(on: bool):
    import pwd
    value = "0" if on else "1"                               # off: NumLock off at start (user 12-16)
    user = pwd.getpwuid(_UID)
    _numlock_file(os.path.join(user.pw_dir, ".config", "kcminputrc"), user.pw_name, value)
    dm = display_manager()
    if dm in DM_NUMLOCK:
        path, owner = DM_NUMLOCK[dm]
        _numlock_file(path, owner, value)
    if dm == "sddm":
        os.makedirs(os.path.dirname(SDDM_NUMLOCK), exist_ok=True)
        _write(SDDM_NUMLOCK, "# PlunderGear: Tweaks -> NumLock on at start\n[General]\nNumlock="
               + ("on" if on else "off") + "\n")


def login_shell(uid: int) -> str:
    import pwd
    try:
        return os.path.basename(pwd.getpwuid(uid).pw_shell)
    except KeyError:
        return ""


def _shells() -> list:
    return [l.strip() for l in _read("/etc/shells").splitlines() if l.strip().startswith("/")]


def fish(on: bool):
    """User 12-04: fish or bash, one switch. Off goes back to the shell the user had before (bash when that
    was fish or is gone)."""
    import pwd
    user = pwd.getpwuid(_UID)
    shells = _shells()
    if on:
        new = next((p for p in ("/usr/bin/fish", "/bin/fish") if p in shells and os.path.exists(p)), "")
        if not new:
            raise RuntimeError("fish isn't installed (or not in /etc/shells)")
        if os.path.basename(user.pw_shell) != "fish":
            _state_set(shell_before=user.pw_shell)
    else:
        before = _state().get("shell_before") or ""
        new = before if before in shells and os.path.exists(before) and "fish" not in before else ""
        new = new or next((p for p in ("/bin/bash", "/usr/bin/bash") if p in shells), "/bin/bash")
    if run(["usermod", "--shell", new, user.pw_name]) != 0:
        raise RuntimeError(f"the shell couldn't be changed to {new}")
    if not on:
        _state_drop("shell_before")


# ------------------------------------------------------------------ changing it
def _sysctl_reload():
    run(["sysctl", "--system"])


def zram(on: bool):
    if on:
        if not os.path.isfile(ZRAM_SYSCTL):
            _keep("zram", ZRAM_VALUES)
        ram_gib = max(1, ram_bytes() // (1 << 30))
        size = "min(ram / 2, 16384)" if ram_gib >= 8 else "ram"
        prio = max([100] + [p + 10 for _d, p in disk_swaps()])        # zram always first, disk swap behind it
        if os.path.isfile(ZRAM_CONF) and not _ours(ZRAM_CONF):
            _backup_once(ZRAM_CONF)
        _write(ZRAM_CONF, "# PlunderGear: compressed swap in RAM, used before any disk swap\n"
                          f"[zram0]\nzram-size = {size}\ncompression-algorithm = zstd\nswap-priority = {prio}\n"
                          "fs-type = swap\n")
        # zram's own memory values (ArchWiki): swap to RAM early, no read-ahead
        _write(ZRAM_SYSCTL, "# PlunderGear: zram\nvm.swappiness = 180\nvm.watermark_boost_factor = 0\n"
                            "vm.watermark_scale_factor = 125\nvm.page-cluster = 0\n")
        zs = _read("/sys/module/zswap/parameters/enabled").strip()
        if "zswap" not in _state():
            _state_set(zswap=zs)
        # zswap would compress pages before they reach zram - twice: off now and at every start
        _write(ZSWAP_OFF, "# PlunderGear: zswap off while zram is used\n"
                          "w- /sys/module/zswap/parameters/enabled - - - - N\n")
        if os.path.exists("/sys/module/zswap/parameters/enabled"):
            _sysfs("/sys/module/zswap/parameters/enabled", "N")
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "restart", "systemd-zram-setup@zram0.service"])
        _sysctl_reload()
    else:
        if zram_active() and run(["swapoff", "/dev/zram0"]) != 0:
            # what is in it doesn't fit in the free memory: everything stays as it is
            raise RuntimeError("not enough free memory - close some programs and try again")
        run(["systemctl", "stop", "systemd-zram-setup@zram0.service"])
        if _ours(ZRAM_CONF):
            _rm(ZRAM_CONF)
            if _ours(ZRAM_CONF + ".plundergear-bak"):       # until 12-07 our own file was "backed up" too
                _rm(ZRAM_CONF + ".plundergear-bak")
            elif os.path.isfile(ZRAM_CONF + ".plundergear-bak"):
                _put_back(ZRAM_CONF)
        _rm(ZRAM_SYSCTL, ZSWAP_OFF)
        if _read(ZRAM_CONF) and not _ours(ZRAM_CONF):          # the system's own zram setting came back: on again with it
            run(["systemctl", "daemon-reload"])
            run(["systemctl", "restart", "systemd-zram-setup@zram0.service"])
        old = _state().get("zswap", "")
        if old in ("Y", "1") and os.path.exists("/sys/module/zswap/parameters/enabled"):
            _sysfs("/sys/module/zswap/parameters/enabled", "Y")
        run(["systemctl", "daemon-reload"])
        _values_back("zram", ZRAM_VALUES)
        _sysctl_reload()
        _state_drop("zswap", "before_zram")


def dirty(on: bool):
    if on:
        if not os.path.isfile(DIRTY):
            _keep("dirty", DIRTY_VALUES)
        _write_own("dirty")
        _sysctl_reload()                     # first: the kernel turns a drive's cap into a share of this limit
    else:
        _rm(DIRTY, DIRTY_DISKS)
        _values_back("dirty", DIRTY_VALUES)
        _state_drop("before_dirty")
        _sysctl_reload()
        for d in sorted(glob.glob("/sys/block/*/bdi/strict_limit")):
            if _read(d).strip() == "1":      # capped by our rule: every kernel starts with no cap
                _sysfs(d.replace("strict_limit", "max_ratio"), "100")
                _sysfs(d, "0")
    run(["udevadm", "control", "--reload"])
    run(["udevadm", "trigger", "--subsystem-match=block", "--action=change"])


def thp_gone():
    """"Smoother frame times" was taken out (12-07: no proof it helps, some games lose): what an older PlunderGear
    set goes back to the kernel's own."""
    if not _ours(THP_FILE):
        return
    _rm(THP_FILE)
    _values_back("thp", THP_VALUES)
    _state_drop("thp", "before_thp")


# ---- "The game gets the video memory first": Valve's dmemcg-booster + the KDE part that tells it which window is in front
VRAM_UNIT = "dmemcg-booster-system.service"
VRAM_PKGS = ("dmemcg-booster", "plasma-foreground-booster-dmemcg", "kcgroups-dmemcg")


def small_amd_card() -> bool:
    """An AMD graphics card (not the one inside a processor) with at most 8 GB of its own."""
    for dev in glob.glob("/sys/class/drm/card[0-9]*/device"):
        size = _read(dev + "/mem_info_vram_total").strip()
        if _read(dev + "/vendor").strip() != "0x1002" or not size.isdigit():
            continue
        try:
            with open(dev + "/gpu_metrics", "rb") as f:
                kind = f.read(4)[2]          # the table's format: 1 = a card, 2 and 3 = inside a processor
        except (OSError, IndexError):
            kind = 1 if int(size) >= 3 << 30 else 2          # older cards have no table
        if kind == 1 and int(size) <= 8 << 30:
            return True
    return False


def vram_supported() -> bool:
    """The kernel can keep a game's video memory in place: 7.3, CachyOS' own since 7.0."""
    m = re.match(r"(\d+)\.(\d+)", os.uname().release)
    need = (7, 0) if kernel_family() == "cachyos" else (7, 3)
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= need and os.path.exists("/sys/fs/cgroup/dmem.capacity")


def vram(on: bool):
    if on:
        if not (os.path.exists("/usr/bin/dmemcg-booster") and os.path.exists("/usr/bin/foreground_booster")):
            raise RuntimeError("its programs couldn't be installed from the AUR")
        run(["systemctl", "enable", "--now", VRAM_UNIT])
        run(["systemctl", "--global", "enable", "dmemcg-booster-user.service"])
    else:
        # removed, not just switched off: the package switches its services on again at every update
        there = [p for p in VRAM_PKGS if glob.glob(f"/var/lib/pacman/local/{p}-[0-9]*")]
        if there and run(["pacman", "-R", "--noconfirm"] + there) != 0:
            raise RuntimeError("its programs couldn't be removed")


def proc_hidden() -> bool:
    """/proc mounted with hidepid=: a user's systemd can't see process 1, and the memory limits on its slices
    would stop the whole desktop session from starting (CachyOS-Settings issue 298)."""
    m = re.search(r"^\S+ /proc proc (\S+)", _read("/proc/mounts"), re.M)
    return bool(m and re.search(r"(^|,)hidepid=(?!0|off)", m.group(1)))


def oomd(on: bool):
    if on:
        for path, text in OWN_FILES["oomd"].items():
            if path != OOMD_FILES[1] or not proc_hidden():
                _write(path, text)
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "enable", "--now", "systemd-oomd.service"])
    else:
        run(["systemctl", "disable", "--now", "systemd-oomd.service", "systemd-oomd.socket"])
        _rm(*OOMD_FILES)
        run(["systemctl", "daemon-reload"])


def _drives() -> list:
    return [f"/sys/block/{d}/queue/scheduler" for d in sorted(os.listdir("/sys/block"))
            if re.match(r"(nvme|sd|mmcblk)", d)]


def _boot() -> str:
    return _read("/proc/sys/kernel/random/boot_id").strip()


def _start_scheduler(f: str) -> str:
    """The scheduler the running kernel gives this drive by itself (its elevator_set_default)."""
    one = len(glob.glob(f.replace("/queue/scheduler", "/mq/*"))) == 1
    have = _read(f).replace("[", "").replace("]", "").split()
    family = kernel_family()
    if family == "cachyos":
        want = ("bfq", "mq-deadline") if one else ("mq-deadline",)
    elif family == "zen":
        want = ("bfq", "mq-deadline") if one else ("kyber",)
    else:
        want = ("mq-deadline",) if one else ()
    return next((w for w in want if w in have), "none")


def iosched(on: bool):
    if on:
        if not os.path.isfile(IOSCHED):
            _state_set(before_iosched={"boot": _boot(), "values": {f: _value(f) for f in _drives()}})
        _write_own("iosched")
    else:
        _rm(IOSCHED)
        # without a rule a drive keeps the scheduler it has until a restart: put back now. The kept ones count in
        # the same start only (sda can be another drive next time); a rule of the distro's still wins in the trigger
        kept = _state().get("before_iosched") or {}
        was = kept.get("values", {}) if kept.get("boot") == _boot() else {}
        for f in _drives():
            new = was.get(f) or _start_scheduler(f)
            if new != _value(f):
                _sysfs(f, new)
        _state_drop("before_iosched")
    run(["udevadm", "control", "--reload"])
    run(["udevadm", "trigger", "--subsystem-match=block", "--action=change"])


def pacman(on: bool):
    text = _read(PACMAN_CONF)
    if not text:
        return
    if on:
        _backup_once(PACMAN_CONF)
        lines = text.splitlines()
        try:
            start = next(i for i, l in enumerate(lines) if l.strip() == "[options]")
        except StopIteration:
            return
        end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        if "before_pacman" not in _state():
            _state_set(before_pacman={k: next((l for l in lines[start + 1:end] if re.match(rf"^\s*#?\s*{k}\b", l)), None)
                                      for k in PACMAN_WANT})
        for k, v in PACMAN_WANT.items():
            want = f"{k} = {v}" if v else k
            idx = next((i for i in range(start + 1, end)
                        if re.match(rf"^\s*#?\s*{k}\b", lines[i])), None)
            if idx is not None:
                lines[idx] = want
            else:
                lines.insert(end, want)
                end += 1
        _write(PACMAN_CONF, "\n".join(lines) + "\n")
    else:
        bak = PACMAN_CONF + ".plundergear-bak"
        lines = text.splitlines()
        was = _state().get("before_pacman")
        if was is None and os.path.isfile(bak):              # switched on by an older PlunderGear
            old = _read(bak)
            was = {k: (re.findall(rf"^\s*#?\s*{k}\b.*$", old, re.M) or [None])[0] for k in PACMAN_WANT}
        if was is not None:
            # only our four lines go back to how they were (repos added since stay)
            for k in PACMAN_WANT:
                idx = next((i for i, l in enumerate(lines) if re.match(rf"^\s*{k}\b", l)), None)
                if idx is not None:
                    if was.get(k) is not None:
                        lines[idx] = was[k]
                    else:
                        del lines[idx]
        # it was set like this before PlunderGear: off still has to mean off - Arch's 5 downloads at once
        want = re.compile(rf"^\s*ParallelDownloads\s*=\s*{PACMAN_WANT['ParallelDownloads']}\s*$")
        if all(any(re.fullmatch(rf"{k}\s*=\s*{v}" if v else k, l) for l in _options_lines("\n".join(lines)))
               for k, v in PACMAN_WANT.items()):
            lines = ["ParallelDownloads = 5" if want.match(l) else l for l in lines]
        if lines != text.splitlines():
            _write(PACMAN_CONF, "\n".join(lines) + "\n")
        _state_drop("before_pacman")


def _limine_set_timeout(conf: str, new: str):
    """CachyOS' limine-snapper-sync / limine-entry-tool rewrite limine.conf (a snapshot taken just before
    us starts one a moment later, from the copy it read before our change). Their boot-partition lock is
    taken while writing, and the change is checked again after they had their turn."""
    import fcntl
    os.makedirs("/run/lock", exist_ok=True)
    for _ in range(4):
        with open("/run/lock/boot-partition.lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            text = _read(conf)
            if re.search(r"^\s*timeout:", text, re.M):
                text = re.sub(r"^\s*timeout:.*$", f"timeout: {new}", text, count=1, flags=re.M)
            else:
                text = f"timeout: {new}\n" + text
            _write(conf, text)
        time.sleep(3)                      # the snapshot watcher waits 0.8 s, then needs its turn
        with open("/run/lock/boot-partition.lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            m = re.search(r"^\s*timeout:\s*(\d+)", _read(conf), re.M)
        if m and m.group(1) == new:
            return
        say("the boot menu file was written again by another tool - once more")


def bootmenu_gone():
    """"Shorter boot menu" was taken out (12-07: a monitor that wakes slowly shows nothing before 2-3 seconds are
    over, so the menu and its snapshots couldn't be reached): the waiting time an older PlunderGear set goes back.
    A time the user changed since stays."""
    st, ours = _state(), ("2", "3")
    if "grub_timeout" in st or "grub_line" in st:
        text = _read(GRUB_DEFAULT)
        m = re.search(r"^GRUB_TIMEOUT=['\"]?(\d+)['\"]?[ \t]*$", text, re.M)
        if m and m.group(1) in ours:
            old = st.get("grub_line") or f"GRUB_TIMEOUT='{st.get('grub_timeout', '5')}'"
            _write(GRUB_DEFAULT, text[:m.start()] + old + text[m.end():])
            run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"])
    if "limine_timeout" in st and limine_conf():
        m = re.search(r"^\s*timeout:\s*(\d+)", _read(limine_conf()), re.M)
        if m and m.group(1) in ours:
            _limine_set_timeout(limine_conf(), str(st["limine_timeout"]))
    if "loader_timeout" in st:
        text = _read(LOADER_CONF)
        m = re.search(r"^timeout\s+(\d+)", text, re.M)
        if m and m.group(1) in ours:
            _write(LOADER_CONF, text[:m.start()] + f"timeout {st['loader_timeout']}" + text[m.end():])
    _state_drop("grub_line", "grub_timeout", "limine_timeout", "limine_now", "loader_timeout", "loader_now")


def apply(tid: str, on: bool):
    say(f"@@TWEAK {tid} {'on' if on else 'off'}")
    if tid == "ananicy":
        run(["systemctl", "enable" if on else "disable", "--now", "ananicy-cpp.service"])
    elif tid == "zram":
        zram(on)
    elif tid == "splitlock":
        if on:
            if not os.path.isfile(SPLITLOCK):
                _keep("splitlock", SPLIT_VALUES)
            _write_own("splitlock")
            run(["sysctl", "-w", "kernel.split_lock_mitigate=0"])
        else:
            _rm(SPLITLOCK)
            _values_back("splitlock", SPLIT_VALUES)
            _state_drop("before_splitlock")
    elif tid == "shadercache":
        if on:
            _write_own("shadercache")
        else:
            _rm(SHADER_ENV)
    elif tid == "dirty":
        dirty(on)
    elif tid == "wifi":
        if on:
            _write_own("wifi")
        else:
            _rm(WIFI_PS)
    elif tid == "oomd":
        oomd(on)
    elif tid == "fstrim":
        run(["systemctl", "enable" if on else "disable", "--now", "fstrim.timer"])
    elif tid == "iosched":
        iosched(on)
    elif tid == "journal":
        if on:
            _write_own("journal")
        else:
            _rm(JOURNAL)
        run(["systemctl", "restart", "systemd-journald.service"])
    elif tid == "pacman":
        pacman(on)
    elif tid == "paccache":
        run(["systemctl", "enable" if on else "disable", "--now", "paccache.timer"])
    elif tid == "reflector":
        weekly_mirrors(on)
    elif tid == "shutdown":
        if on:
            _write_own("shutdown")
        else:
            _rm(*SHUTDOWN)
        run(["systemctl", "daemon-reload"])
    elif tid == "waitonline":
        run(["systemctl", "disable" if on else "enable", "NetworkManager-wait-online.service"])
    elif tid == "bluetooth":
        run(["systemctl", "enable" if on else "disable", "--now", "bluetooth.service"])
    elif tid == "fish":
        fish(on)
    elif tid == "vram":
        vram(on)
    elif tid == "numlock":
        numlock(on)


# ------------------------------------------------------------------ the boot image
# dracut (EndeavourOS) copies /etc/sysctl.d and the udev rules into the initramfs: a tweak switched off came back
# at the next start from the copy in there (12-07). mkinitcpio copies neither.
IN_BOOT_IMAGE = ("zram", "splitlock", "dirty", "iosched")


def boot_image_cmd(changes: dict) -> list:
    """The command that makes the boot image again without the files just removed; [] = not needed."""
    if not any(changes.get(t) is False for t in IN_BOOT_IMAGE):
        return []
    if os.path.exists("/usr/bin/mkinitcpio") or not os.path.exists("/usr/bin/dracut"):
        return []
    if bootloader() == "systemd-boot" and os.path.exists("/usr/bin/reinstall-kernels"):
        return ["reinstall-kernels"]
    if os.path.exists("/usr/bin/dracut-rebuild"):
        return ["dracut-rebuild"]
    return ["dracut", "--regenerate-all", "--force"]


# ------------------------------------------------------------------ entry
def main(plan_path: str, uid: str) -> int:
    if os.geteuid() != 0:
        return 2
    if not re.fullmatch(rf"/run/user/{int(uid)}/plundergear-tweaks-[0-9-]+\.json", plan_path):
        say("The plan file is not where it should be.")
        return 2
    try:
        st = os.lstat(plan_path)
        if st.st_uid != int(uid) or os.path.islink(plan_path):
            raise OSError("not the user's own file")
        with open(plan_path) as f:
            plan = json.load(f)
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
    global _UID
    _UID = int(uid)
    failed = []
    thp_gone()
    try:
        bootmenu_gone()
    except Exception as e:                                          # noqa: BLE001 - the tweaks asked for still run
        say(f"boot menu: {e}")
    for tid, on in (plan.get("set") or {}).items():
        if tid not in TWEAK_IDS or not isinstance(on, bool):
            say(f"unknown tweak {tid!r} - skipped")
            continue
        try:
            apply(tid, on)
        except Exception as e:                                      # noqa: BLE001 - goes on with the others
            say(f"{tid}: {e}")
            failed.append(tid)
    cmd = boot_image_cmd(plan.get("set") or {})              # once, after all of them
    if cmd:
        say("Making the boot image again - this can take a minute or two.")
        if run(cmd) != 0:
            failed.append("boot-image")
    if failed:
        say("@@FAILED " + " ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
