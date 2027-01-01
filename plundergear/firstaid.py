# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""First aid (Rigging -> First aid): looks for the usual Arch troubles by itself (no password), offers the
usual fixes, and the kernels (Arch's own + CachyOS's). Fixes run through firstaid_root.py."""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import List, Optional

from plundergear import firstaid_root as FR


@dataclass
class Problem:
    id: str
    title: str          # what is wrong, plainly
    seen: str           # what the user notices
    fix: str            # what the fix does (shown in the confirm window)
    action: str         # firstaid_root fix id / "user:<id>" / "goto:<page>:<tab>" / "reboot"
    button: str = "Fix"
    level: str = "warn"  # warn / info


@dataclass
class Fix:
    id: str
    title: str
    when: str
    does: str
    action: str


COMMON = [
    Fix("keyring", "Signature errors", "an update says \"signature is invalid\" or \"unknown trust\"",
        "Installs the newest package keys first, then finishes the update.", "keyring"),
    Fix("keyring-reset", "Keys still broken", "the fix above didn't help",
        "Rebuilds the key store (the old one is kept), then gets the newest keys.",
        "keyring-reset"),
    Fix("badpkg", "Broken download", "an update says \"invalid or corrupted package\"",
        "Deletes broken package downloads, then downloads them again.", "badpkg"),
    Fix("update-conflicts", "File conflicts", "an update says \"exists in filesystem\"",
        ("Leftover files no package owns move to a backup folder, then the update runs again. Package files are "
         "never touched."), "update-conflicts"),
    Fix("sound", "No sound", "there is no sound, or a device is missing",
        "Restarts the sound system with fresh settings (your volumes are kept).", "user:sound"),
    Fix("flatpak", "Flatpak apps broken", "a Flatpak app won't start or update",
        "Repairs Flatpak and removes runtimes nothing uses any more.", "flatpak"),
    Fix("clock", "Wrong time", "the clock is wrong, or secure sites and updates fail",
        "Switches on automatic time from the internet.", "clock"),
]


def _run(cmd, timeout=20) -> str:
    try:
        # English output: the words are parsed (a Hungarian pacman says "Verzió")
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              env=dict(os.environ, LC_ALL="C")).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _installed(name: str) -> bool:
    return subprocess.run(["pacman", "-Q", name], capture_output=True).returncode == 0


# ------------------------------------------------------------------ checks (no password)
def check() -> List[Problem]:
    out: List[Problem] = []
    from plundergear.installer import pacman_lock, _LOCK_HOLDERS
    pac_running = any(subprocess.run(["pgrep", "-x", n], capture_output=True).returncode == 0 for n in _LOCK_HOLDERS)
    if pacman_lock() == "stale":              # Discover / Pamac working hold it without a pacman process
        out.append(Problem("dblock", "Updates are blocked", "Installing or updating says \"unable to lock database\".",
                           "Removes the lock a stopped update left (nothing is installing now).",
                           "dblock"))
    # an update that stopped half-way (power cut, window closed)
    try:
        log = open("/var/log/pacman.log", errors="replace").read()[-400000:]
        started = log.rfind("[ALPM] transaction started")
        ended = max(log.rfind("[ALPM] transaction completed"), log.rfind("[ALPM] transaction failed"),
                    log.rfind("[ALPM] transaction interrupted"))
        if started > ended and not pac_running:
            out.append(Problem("interrupted", "An update stopped half-way",
                               "Programs may not start, or the computer may not boot next time.",
                               ("Reinstalls packages with missing files, finishes the update, rebuilds the start-up "
                                "files and boot menu."), "finish-update"))
    except OSError:
        pass
    # updated kernel, not restarted: new USB devices and drivers don't load
    if not os.path.isdir(f"/usr/lib/modules/{os.uname().release}"):
        out.append(Problem("restart", "Restart to finish the update",
                           "The kernel was updated: USB, sound or Wi-Fi may not work until a restart.",
                           "Restarts the computer now.", "reboot", "Restart now", "info"))
    # start-up files of each kernel (GRUB setups keep them in /boot)
    if FR.bootloader() == "grub" and os.access("/boot", os.R_OK | os.X_OK):   # root-only /boot: can't tell
        miss = [k for k in installed_kernels(all_kinds=True)
                if not all(os.path.exists(f) for f in FR.kernel_files(k))]
        if miss:
            out.append(Problem("initramfs", "Start-up files missing", f"{', '.join(miss)} may not start.",
                               "Rebuilds every kernel's start-up files and the boot menu.",
                               "initramfs"))
        else:
            try:
                cfg = open("/boot/grub/grub.cfg", errors="replace").read()
                stale = [k for k in installed_kernels(all_kinds=True)
                         if os.path.basename(FR.kernel_files(k)[0]) not in cfg]
            except OSError:
                stale = []
            if stale:
                out.append(Problem("bootmenu", "Boot menu is out of date", f"{', '.join(stale)} isn't in it.",
                                   "Writes the boot menu again.", "bootmenu"))
    td = _run(["timedatectl", "show", "-p", "NTP", "-p", "NTPSynchronized"])
    if "NTP=no" in td:
        out.append(Problem("clock", "The clock isn't set automatically",
                           "A wrong clock breaks secure sites and updates.", "Switches on automatic time.", "clock",
                           level="info"))
    # AUR programs built for an older Python
    old_py = aur_old_python()
    if old_py:
        out.append(Problem("aur-python", "AUR programs need a rebuild",
                           f"Built for an older Python, they may not start: {', '.join(old_py[:6])}"
                           + (" …" if len(old_py) > 6 else ""),
                           "Builds them again for your Python (as you, with yay or paru).", "user:aur-python"))
    orph = FR.removable(_run(["pacman", "-Qdtq"]).split())
    if orph:
        out.append(Problem("orphans", f"{len(orph)} left-over package{'s' if len(orph) > 1 else ''}",
                           "Left from something you removed - nothing needs them.",
                           "Removes: " + ", ".join(orph[:12]) + (" …" if len(orph) > 12 else ""), "orphans",
                           "Remove", "info"))
    FR.forget_gone_user_units()
    from plundergear import drydock
    failed = [u.name for u in drydock.failed_units()]        # the same ones the Services tab lists
    net = [u for u in FR.net_failed_units() if u in failed] if failed else []
    if net:
        failed = [u for u in failed if u not in net]
        out.append(Problem("netretry", f"{', '.join(net[:3])} ran before the network was up",
                           "It failed at start-up: the internet wasn't ready yet.",
                           "Then it tries again 30 seconds later - and runs once now.", "netretry"))
    if failed:
        out.append(Problem("services", f"{len(failed)} service{'s' if len(failed) > 1 else ''} stopped with an error",
                           ", ".join(failed[:5]), "", "goto:drydock:services", "Open Services"))
    # a tweak an older PlunderGear wrote with a fault since fixed (e.g. the I/O scheduler rule's boot errors)
    old_tw = outdated_tweaks()
    if old_tw:
        out.append(Problem("tweaks-old", "Settings from an older PlunderGear",
                           "Written by an older version with a since-fixed fault: " +
                           ", ".join(t for _i, t in old_tw) + ".",
                           "Writes them again correctly - nothing else changes.",
                           "tweaks-refresh", "Update them"))
    from plundergear import tweaks
    old_ids = [i for i, _t in old_tw]
    moved = [t for t, _w in tweaks.drifted(tweaks.all_tweaks()) if t.id not in old_ids]
    n = len(moved)
    if moved:
        out.append(Problem("tweaks-moved", f"{n} tweaks are no longer as you set them" if n > 1 else
                           "1 tweak is no longer as you set it",
                           ", ".join(t.title for t in moved), "", "goto:rigging:tweaks", "Open Tweaks"))
    from plundergear import drives_root, grub
    if grub.menu_script_old():
        snaps = os.path.exists("/etc/grub.d/41_snapshots-btrfs")
        out.append(Problem("own-old", "The start-up menu misses new snapshots" if snaps else
                           "The start-up menu's script is from an older PlunderGear",
                           "An older PlunderGear left GRUB's own scripts switched off, so snapshots made since then "
                           "aren't in the start-up menu." if snaps else
                           "An older PlunderGear left GRUB's own scripts switched off for other programs.",
                           "Writes PlunderGear's menu script again and makes the menu with it. Your order, names and "
                           "hidden entries stay.", "own-old"))
    elif drives_root.hdd_wake_old():
        out.append(Problem("own-old", "Hard disk settings are lost after sleep",
                           "Head parking and spin down go back to the factory setting when the computer wakes up.",
                           "Sets them again each time it wakes up.", "own-old"))
    pacnew = glob.glob("/etc/**/*.pacnew", recursive=True)
    if pacnew:
        out.append(Problem("pacnew", f"{len(pacnew)} new settings file{'s' if len(pacnew) > 1 else ''} to look at",
                           "Updates brought new versions of settings you changed.", "", "goto:drydock:configs",
                           "Open them", "info"))
    # a mirror list with no server on (all commented out - e.g. an old copy brought back): pacman can't download
    # anything from those repos, updates and installs stop with "no servers configured for repository"
    try:
        empty = [m.name for m in drydock.mirror_lists(all_lists=True) if not m.servers]
    except Exception:                                # noqa: BLE001 - a check must never stop First aid
        empty = []
    if empty:
        out.append(Problem("mirrors-empty", f"No download server for {', '.join(empty)}",
                           ("Updates stop with \"no servers configured for repository\": every server in its mirror "
                            "list is off."),
                           "", "goto:drydock:mirrors", "Open Mirrors"))
    wp = wallet_problem()
    if wp:
        out.append(wp)
    try:
        st = shutil.disk_usage("/")
        if drydock.DiskUse("/", st.total, st.used, st.free).tight:
            out.append(Problem("disk", f"The system drive is {int(st.used * 100 / st.total)}% full",
                               "Updates fail when it is full.", "", "goto:drydock:clean", "Clean up"))
    except OSError:
        pass
    return out


def outdated_tweaks() -> List[tuple]:
    """[(tweak id, its title)] of the tweaks to write again (tweaks_root.outdated)."""
    from plundergear import tweaks, tweaks_root
    if os.environ.get("PLUNDERGEAR_FAKE_OLDTWEAKS"):          # dev aid (screenshots)
        ids = ["iosched"]
    else:
        ids = tweaks_root.outdated()
    if not ids:
        return []
    titles = {t.id: t.title for t in tweaks.all_tweaks()}
    return [(i, titles.get(i, i)) for i in ids]


def aur_old_python() -> List[str]:
    """Foreign (AUR) packages with files in /usr/lib/python3.X of an older Python than the one installed."""
    cur = f"python{sys.version_info.major}.{sys.version_info.minor}"
    old_dirs = [d for d in glob.glob("/usr/lib/python3.*") if os.path.basename(d) != cur and os.path.isdir(d)]
    if not old_dirs:
        return []
    foreign = set(_run(["pacman", "-Qmq"]).split())
    owners = set()
    for d in old_dirs:
        owners |= set(_run(["pacman", "-Qoq", d], timeout=60).split())
    return sorted(owners & foreign)


# ------------------------------------------------------------------ kernels
@dataclass
class Kernel:
    name: str
    title: str
    note: str
    installed: bool
    running: bool
    default: bool
    version: str = ""
    held: bool = False
    eol: bool = False            # installed, but no repository has it any more: no more updates (Manjaro drops
    #                              a series a while after its upstream end)
    group: str = ""              # KERNEL_GROUPS key
    newest: str = ""             # mainline: what its package source has now ("" = no answer)
    aur: bool = False            # built from the AUR (XanMod): no older versions to pick


@dataclass
class KVersion:
    version: str
    newest: bool = False
    installed: bool = False
    running: bool = False
    local: bool = False          # in the package cache: installs without downloading


def _vkey(v: str):
    """7.3.6.zen1-2 -> ([7, 3, 6], [1], 2): 6.18 < 6.18.2 < 6.18.13, the build number last."""
    m = re.match(r"^(\d+(?:\.\d+)*)(.*?)(?:-(\d+)(?:\.\d+)?)?$", v)
    if not m:
        return ([], [], 0)
    return ([int(x) for x in m.group(1).split(".")], [int(x) for x in re.findall(r"\d+", m.group(2))],
            int(m.group(3) or 0))


ARCHIVE_SEEN = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "plundergear",
                            "kernel-archive.json")          # {kernel: [versions]} - the archive's last answer


def _archive_seen() -> dict:
    try:
        st = json.load(open(ARCHIVE_SEEN))
        return {k: [v for v in vs if isinstance(v, str) and re.fullmatch(FR.VERSION_RE, v)]
                for k, vs in st.items() if isinstance(vs, list)}
    except (OSError, ValueError, AttributeError):
        return {}


def _archive_keep(name: str, versions: List[str]):
    st = dict(_archive_seen(), **{name: versions})
    try:
        os.makedirs(os.path.dirname(ARCHIVE_SEEN), exist_ok=True)
        tmp = f"{ARCHIVE_SEEN}.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, ARCHIVE_SEEN)
    except OSError:
        pass


def kernel_versions(name: str, online: bool = True) -> List[KVersion]:
    """What can be installed: the repository's newest, the package cache, the archive - newest first.
    online=False: the archive as it answered last time, without asking (the window opens with this at once)."""
    import urllib.request
    pat = re.compile(rf"^{re.escape(name)}-({FR.VERSION_RE})-x86_64\.pkg\.tar\.zst$")
    found = {}
    for f in os.listdir(FR.PKG_CACHE) if os.path.isdir(FR.PKG_CACHE) else []:
        m = pat.match(f)
        if m:
            found.setdefault(m.group(1), KVersion(m.group(1))).local = True
    from plundergear.cargo_index import repo_list
    arch_repos = "core" in repo_list() and not FR.is_manjaro()     # Artix / Manjaro build their own kernels
    url = ("" if name not in FR.ARCHIVE or (not FR.is_cachyos_kernel(name) and not arch_repos) else
           f"https://archive.archlinux.org/packages/l/{name}/" if not FR.is_cachyos_kernel(name)
           else "https://archive.cachyos.org/archive/cachyos/")
    try:
        if not url or not online:
            raise OSError
        # CachyOS's archive refuses Python's default client name
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "PlunderGear"}),
                                    timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
        seen = sorted({v[0] for v in re.findall(rf'href="{re.escape(name)}-({FR.VERSION_RE})-x86_64\.pkg\.tar\.zst"',
                                                html)})
        if seen:
            _archive_keep(name, seen)
    except OSError:
        seen = _archive_seen().get(name, []) if url else []
    for v in seen:
        found.setdefault(v, KVersion(v))
    newest = _run(["pacman", "-Si", name])
    m = re.search(r"^Version\s*:\s*(\S+)", newest, re.M)
    if m:
        found.setdefault(m.group(1), KVersion(m.group(1))).newest = True
    if m:
        # the archive may already have what the (not yet refreshed) package list doesn't: that would be half an
        # update - those go
        found = {v: k for v, k in found.items() if _vkey(v) <= _vkey(m.group(1)) or k.local}
    q = _run(["pacman", "-Q", name]).split()
    cur = q[1] if len(q) == 2 else ""
    run = FR.running_kernel()
    for v, kv in found.items():
        kv.installed = v == cur
        kv.running = kv.installed and name == run
    out = sorted(found.values(), key=lambda k: _vkey(k.version), reverse=True)
    return out


def short_version(v: str) -> str:
    """7.3.5.arch1-1 -> 7.3.5; 7.3.5.arch1-2 -> 7.3.5 · build 2; 7.2.6.zen2-1 -> 7.2.6 · zen2; 7.3.5-2 -> 7.3.5 · build 2"""
    m = re.match(r"^(\d+\.\d+(?:\.\d+)?)\.(arch|zen|lts)(\d+)-(\d+)$", v)
    if m:
        base, tag, n, rel = m.groups()
    else:
        m = re.match(r"^(\d+\.\d+(?:\.\d+)?)-(\d+)$", v)
        if not m:
            return v
        (base, rel), tag, n = m.groups(), "", "1"
    return base + (f" · {tag}{n}" if n != "1" else "") + (f" · build {rel}" if rel != "1" else "")


def installed_kernels(all_kinds: bool = False) -> List[str]:
    names = FR.kernel_names() + tuple(n for n in ("linux-zen", "linux-hardened", "linux-rt")
                                      if n not in FR.kernel_names()) if all_kinds else FR.kernel_names()
    return [n for n in names if _installed(n)]


KERNEL_TEXT = {
    "linux": ("Arch's kernel", "The standard one - works on every computer."),
    "linux-lts": ("Arch's LTS kernel", "Long-term support: changes rarely - a good spare."),
    "linux-zen": ("Arch's Zen kernel", "Tuned for a snappy desktop and games. From Arch's repository."),
    "linux-cachyos": ("CachyOS kernel", "Tuned for games and a snappy desktop. From CachyOS's repository."),
    "linux-cachyos-lts": ("CachyOS LTS kernel", "CachyOS's tuning on the long-term kernel. From CachyOS's repository."),
    "linux-cachyos-deckify": ("CachyOS handheld kernel", ("CachyOS's kernel for handhelds (Steam Deck, ROG Ally, "
                                                          "Legion Go...). From CachyOS's repository.")),
    FR.MAINLINE: ("Mainline kernel", ("The newest from Linus Torvalds, weeks before Arch has it. Ready-made, from "
                                      "miffe's repository.")),
    FR.XANMOD: ("XanMod kernel", "Tuned for games and low latency. XanMod's ready-made build, from the AUR."),
    FR.XANMOD_LTS: ("XanMod LTS kernel", "XanMod's tuning on the long-term kernel. Ready-made, from the AUR."),
}

# the Kernels tab's groups (user 11-30: one long list got crowded): (key, title, one line)
KERNEL_GROUPS = [
    ("standard", "Standard", "Arch's own kernel - the safe choice."),
    ("games", "Tuned for games", "A snappier desktop and smoother games. Your other kernels stay."),
    ("lts", "Long-term (LTS)", "They change rarely - a good spare when a new kernel misbehaves."),
    ("mainline", "Newest (mainline)", "For trying what comes next."),
    ("manjaro", "Manjaro's kernels", "Manjaro keeps several kernel series side by side."),
]
KERNEL_GROUP = {"linux": "standard", "linux-lts": "lts", "linux-zen": "games", "linux-cachyos": "games",
                "linux-cachyos-lts": "lts", FR.MAINLINE: "mainline", FR.XANMOD: "games", FR.XANMOD_LTS: "lts",
                "linux-cachyos-deckify": "device"}


@dataclass
class Switchable:
    new: str                     # CachyOS's package
    old: List[str]               # the user's own (AUR) package(s) it would replace
    title: str                   # the program's name, as its menu entry says


def _app_entry(pkg: str) -> tuple:
    """A package's program name and icon from its menu entry (Heroic Games Launcher, "heroic"),
    else (the package name, "")."""
    files = _run(["pacman", "-Qlq", pkg]).split()
    for f in files:
        if f.startswith("/usr/share/applications/") and f.endswith(".desktop"):
            try:
                body = open(f, errors="replace").read()
            except OSError:
                continue
            m = re.search(r"^Name=(.+)$", body, re.M)
            if m:
                i = re.search(r"^Icon=(.+)$", body, re.M)
                return m.group(1).strip(), (i.group(1).strip() if i else "")
    return pkg, ""


def _app_name(pkg: str) -> str:
    """A package's program name from its menu entry (Heroic Games Launcher), else the package name."""
    return _app_entry(pkg)[0]


def cachyos_switchable() -> List[Switchable]:
    """The user's own programs CachyOS's package source has its own build of - kept as they are (IgnorePkg,
    firstaid_root.guard_cachyos), the user may switch them."""
    if os.environ.get("PLUNDERGEAR_FAKE_SWITCHABLE"):          # dev aid (screenshots)
        return [Switchable("heroic-games-launcher", ["heroic-games-launcher-bin"], "Heroic Games Launcher"),
                Switchable("protonplus", ["protonplus-git"], "ProtonPlus")]
    try:
        st = json.load(open(FR.CACHYOS_KEEP))
    except (OSError, ValueError):
        return []
    have = set(_run(["pacman", "-Qq"]).split())
    out = []
    for new, old in sorted(st.items()):
        old = [o for o in old if o in have]
        if old and (new not in have or old == [new]):       # [new] = the user's own build under CachyOS's name
            out.append(Switchable(new, old, _app_name(old[0])))
    return out


# ------------------------------------------------------------------ CachyOS's package source out again
def _aur_info(names: List[str]) -> dict:
    """{AUR package: its version} for the names the AUR has (one request; {} offline)."""
    import urllib.parse
    import urllib.request
    from plundergear.cargo_index import AUR_RPC
    if not names:
        return {}
    url = f"{AUR_RPC}/info?" + "&".join("arg[]=" + urllib.parse.quote(n) for n in names)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PlunderGear"})
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.load(r).get("results") or []
    except Exception:
        return {}
    return {x.get("Name"): x.get("Version") for x in res if x.get("Name")}


@dataclass
class OffPlan:
    aur: List[tuple]            # (CachyOS's package, the AUR package built in its place)
    arch: List[str]             # back to Arch's (or the system's other repositories') build
    stays: List[str]            # nobody else has it: stays in, without updates
    titles: dict                # package -> program name
    icons: dict = field(default_factory=dict)   # package -> its menu entry's icon ("" = none)


def cachyos_off_plan() -> OffPlan:
    """What happens to CachyOS's builds when its package source goes (slow: asks the AUR)."""
    if os.environ.get("PLUNDERGEAR_FAKE_OFFPLAN"):             # dev aid (screenshots)
        return OffPlan([("heroic-games-launcher", "heroic-games-launcher-bin")], ["pahole"], ["cachyos-settings"],
                       {"heroic-games-launcher": "Heroic Games Launcher", "pahole": "pahole",
                        "cachyos-settings": "cachyos-settings"},
                       {"heroic-games-launcher": "heroic"})
    left = FR.cachyos_leftovers()
    replaces = {}
    if left["rest"]:
        name = ""
        for line in _run(["pacman", "-Si"] + [f"cachyos/{n}" for n in left["rest"]]).splitlines():
            if line.startswith("Name "):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("Replaces ") and name:
                replaces[name] = [FR._strip_ver(x) for x in line.split(":", 1)[1].split() if x != "None"]
    want = sorted({n for n in left["rest"]} | {r for v in replaces.values() for r in v})
    aur = _aur_info(want)
    plan = OffPlan([], list(left["repo"]), [], {})
    for n in left["rest"]:
        # the build it once replaced (heroic-games-launcher-bin), else the AUR's of the same name
        pick = next((r for r in replaces.get(n, []) if r in aur), None) or (n if n in aur else None)
        if pick:
            plan.aur.append((n, pick))
        else:
            plan.stays.append(n)
    for n in left["rest"] + left["repo"]:
        plan.titles[n], plan.icons[n] = _app_entry(n)
    return plan


def kept_aur_outdated() -> dict:
    """The user's own AUR builds kept under CachyOS's name (IgnorePkg): yay / paru see them as repository
    packages and never update them from the AUR - here they are, {name: (installed, AUR)} when the AUR is newer."""
    try:
        st = json.load(open(FR.CACHYOS_KEEP))
    except (OSError, ValueError):
        return {}
    names = [n for n, old in st.items() if old == [n]]
    have = dict(line.split()[:2] for line in _run(["pacman", "-Q"] + names).splitlines()
                if len(line.split()) == 2) if names else {}
    out = {}
    for n, v in _aur_info(sorted(have)).items():
        cmp = _run(["vercmp", v or "", have.get(n, "")]).strip()
        if n in have and re.fullmatch(r"-?\d+", cmp) and int(cmp) > 0:
            out[n] = (have[n], v)
    return out


_mainline = {"at": 0.0, "v": ""}


def mainline_version() -> str:
    """The mainline kernel's version in its package source ("" = no answer). Asked at most once an hour (no answer:
    again after 5 minutes); works before the source is in pacman.conf."""
    import io
    import tarfile
    import urllib.request
    if _mainline["at"] and time.monotonic() - _mainline["at"] < (3600 if _mainline["v"] else 300):
        return _mainline["v"]
    v = ""
    try:
        req = urllib.request.Request("https://arch.miffe.org/x86_64/miffe.db", headers={"User-Agent": "PlunderGear"})
        with urllib.request.urlopen(req, timeout=5) as r:
            data = r.read(4 << 20)
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            for n in t.getnames():
                m = re.fullmatch(rf"{FR.MAINLINE}-({FR.VERSION_RE})(/desc)?", n)
                if m:
                    v = m.group(1)
    except (OSError, ValueError, EOFError, tarfile.TarError):
        pass
    _mainline.update(at=time.monotonic(), v=v)
    return v


@dataclass
class KernelBug:
    title: str                   # the kernel developers' own words (English)
    link: str
    reported: float              # time of the first report
    fix: bool                    # a patch for it was posted


REGZBOT = "https://linux-regtracking.leemhuis.info/regzbot/mainline/"     # the kernel's own regression list
_bugs = {"at": 0.0, "list": None}


def parse_regzbot(page: str) -> List[KernelBug]:
    """The open problems that are new in the mainline kernel (the list's current + previous cycle), the one with the
    latest news first. Older ones are in Arch's kernel too - left out, like kernel builds that fail."""
    import html
    out, seen, wanted = [], set(), False
    for m in re.finditer(r'<hr><strong>(.*?)</strong>|<details id="regression-details"[^>]*>(.*?)</summary>', page, re.S):
        if m.group(1) is not None:
            wanted = m.group(1).startswith(("current cycle", "previous cycle"))
            continue
        b = m.group(2)
        t = re.search(r"<strong><i>(.*?)</i></strong>", b, re.S)
        link = re.search(r'</strong>\s*by <a href="(https://[^"\s]+)"', b)
        times = [int(x) / 1000 for x in re.findall(r"timeAgo\((\d{12,14})\)", b)]
        if not wanted or not t or not link or not times:
            continue
        title = html.unescape(re.sub(r"<[^>]+>", "", t.group(1)))
        title = re.sub(r"^(?:(?:re|fwd):\s*|\[[^\]]*(?:regression|patch|bug)[^\]]*\]\s*)+", "", title, flags=re.I)
        title = " ".join(title.split())[:220]
        if not title or title.lower() in seen or "(build)" in title:
            continue
        seen.add(title.lower())
        out.append((times[-1], KernelBug(title, html.unescape(link.group(1)), times[0], "patch (" in b or ">patch" in b)))
    return [b for _t, b in sorted(out, key=lambda x: -x[0])]


def mainline_bugs() -> Optional[List[KernelBug]]:
    """Asked when the list is opened, at most once an hour. None = no answer, or a page that isn't the list."""
    import urllib.request
    if _bugs["list"] is not None and time.monotonic() - _bugs["at"] < 3600:
        return _bugs["list"]
    try:
        req = urllib.request.Request(REGZBOT, headers={"User-Agent": "PlunderGear", "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(8 << 20)
            if r.headers.get("Content-Encoding") == "gzip":
                import zlib
                data = zlib.decompressobj(31).decompress(data, 32 << 20)
    except Exception:                                # noqa: BLE001 - said in the window as "no answer"
        return None
    page = data.decode("utf-8", "replace")
    if "<hr><strong>current cycle" not in page:      # its layout changed: never "no problems" by mistake
        return None
    _bugs.update(at=time.monotonic(), list=parse_regzbot(page))
    return _bugs["list"]


def kernels() -> List[Kernel]:
    """The installed kernels + the ones offered to install (Arch, Arch Zen, CachyOS, the LTS ones, mainline)."""
    have = installed_kernels()
    run = FR.running_kernel()
    default = FR.default_kernel_user()
    out = []
    for n in FR.kernel_names():
        # to install: Arch's, Arch's Zen, CachyOS's + the LTS ones (user 12-01); an older pick already in still shows
        if n not in have and not FR.offered_kernel(n):
            continue
        ver = (_run(["pacman", "-Q", n]).split() + ["", ""])[1]
        title, text = KERNEL_TEXT.get(n) or (FR.kernel_title(n), "From Manjaro's repository.")
        eol = n in have and subprocess.run(["pacman", "-Si", n], env=FR.ENV, capture_output=True).returncode != 0
        eol = eol and n not in FR.AUR_KERNELS          # the AUR's are never in a repository
        out.append(Kernel(n, title, text, n in have, n == run, default == n, ver, FR.held(n), eol,
                          KERNEL_GROUP.get(n, "manjaro"),
                          mainline_version() if n == FR.MAINLINE else "", n in FR.AUR_KERNELS))
    return out


# ------------------------------------------------------------------ plans + user-side fixes
def write_plan(data: dict) -> str:
    path = f"/run/user/{os.getuid()}/plundergear-firstaid-{time.strftime('%Y%m%d-%H%M%S')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(dict(data, uid=os.getuid()), f)
    return path


# ---------------------------------------------------------------- KDE Wallet from a backup (Reinstall)
# The wallet is locked with a password; at login pam_kwallet opens it with the login password - only when the two
# are the same. A wallet restored from another computer (or a new password) asks at every login (user 12-03).
_KW = ["gdbus", "call", "--session", "--dest", "org.kde.kwalletd6", "--object-path", "/modules/kwalletd6"]
WALLET = os.path.expanduser("~/.local/share/kwalletd/kdewallet.kwl")
WALLET_MARK = os.path.expanduser("~/.local/share/plundergear/wallet-from-backup")


def wallet_mark(old_user: str):
    os.makedirs(os.path.dirname(WALLET_MARK), exist_ok=True)
    with open(WALLET_MARK, "w") as f:
        f.write(old_user + "\n")


def _kw(method: str, *args, timeout: int = 3) -> str:
    """'' = no answer (kwalletd waits on its own password window: it answers nothing until that is closed)."""
    try:
        p = subprocess.run(_KW + ["--timeout", str(timeout), "--method", "org.kde.KWallet." + method] + list(args),
                           capture_output=True, text=True, timeout=timeout + 5)
        return p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _pam_opens_wallet() -> bool:
    for d in ("/etc/pam.d", "/usr/lib/pam.d"):
        for n in ("sddm", "plasmalogin", "lightdm", "gdm-password", "greetd", "login"):
            try:
                if "pam_kwallet" in open(os.path.join(d, n), errors="replace").read():
                    return True
            except OSError:
                continue
    return False


def _ksecretd() -> bool:
    """KWallet 6.x+ (Plasma 6.8): ksecretd is the wallet daemon that gets the login password (PAM); the old
    kwalletd6 is only a separate front for old programs - its password change doesn't reach the PAM unlock."""
    return shutil.which("ksecretd") is not None


def _pam_failed_this_boot() -> bool:
    """The login's password didn't open the wallet (ksecretd / kwalletd log it)."""
    try:
        p = subprocess.run(["journalctl", "--user", "-b", "--no-pager", "-q", "-g", "failed to get opened by PAM"],
                           capture_output=True, text=True, timeout=10)
        return bool(p.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def wallet_problem() -> Optional[Problem]:
    """The KDE Wallet didn't open with the login (or came from a backup): KDE asks for its password each time."""
    if not os.path.isfile(WALLET) or not shutil.which("gdbus") or not _pam_opens_wallet():
        return None
    marked = os.path.isfile(WALLET_MARK)
    if not marked and not _pam_failed_this_boot():
        return None
    old = ""
    try:
        old = open(WALLET_MARK).read().strip()
    except OSError:
        pass
    return Problem("wallet", "Saved passwords ask for a password at login",
                   ("The restored KDE Wallet still uses the old computer's login password" + (f" ({old})" if old else "") + "." if marked else
                    "The KDE Wallet didn't open at login: its password isn't your login password."),
                   ("KDE asks for the wallet's CURRENT password (the old computer's), then a new one: type your "
                    "login password (twice). Then it opens at login. PlunderGear never sees the passwords."), "user:wallet", "Fix", "info")


def wallet_fix() -> str:
    """KDE's own windows: the wallet's current password (when it isn't open), then the new one. '' = done."""
    if _ksecretd():
        p = subprocess.run(["gdbus", "call", "--session", "--timeout", "900", "--dest",
                            "org.kde.secretservicecompat", "--object-path", "/ksecretd", "--method",
                            "org.kde.kwalletcompat.changePassword", "kdewallet", "0", "PlunderGear"],
                           capture_output=True, text=True, timeout=920)
        if p.returncode != 0:
            return "KDE's wallet didn't change the password: " + (p.stderr.strip() or "no answer")
    else:
        h = _kw("open", "kdewallet", "0", "PlunderGear", timeout=600)
        m = re.match(r"\((-?\d+),?\)", h)
        if not m or int(m.group(1)) < 0:
            return "The wallet didn't open (no or wrong password). Nothing changed."
        _kw("changePassword", "kdewallet", "0", "PlunderGear", timeout=900)
        _kw("close", m.group(1), "false", "PlunderGear")
    try:
        os.remove(WALLET_MARK)
    except OSError:
        pass
    return ""


def reset_sound() -> str:
    """PipeWire + WirePlumber again; WirePlumber's remembered routes/devices go (volumes come back from the
    devices themselves)."""
    state = os.path.expanduser("~/.local/state/wireplumber")
    if os.path.isdir(state):
        shutil.move(state, state + f".plundergear-{time.strftime('%Y%m%d-%H%M%S')}")
    p = subprocess.run(["systemctl", "--user", "restart", "wireplumber.service", "pipewire.service",
                        "pipewire-pulse.service"], capture_output=True, text=True)
    return "" if p.returncode == 0 else (p.stderr or p.stdout).strip()
