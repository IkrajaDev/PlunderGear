# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""System tweaks (Rigging -> Tweaks): what each one does in one plain sentence, the Recommended set for a
game ready PC, and their real state. Changing them: tweaks_root.py through the root helper (one password,
one plan); the browser-in-RAM one is the user's own service (no password)."""

import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from plundergear import tweaks_root as R

SAFE, GOOD, ADV = "safe", "good", "advanced"


@dataclass
class Tweak:
    id: str
    group: str
    title: str
    note: str                     # what you notice - one sentence
    changes: str                  # what it changes (the "i" tooltip)
    level: str = SAFE
    recommended: bool = False
    packages: List[str] = field(default_factory=list)
    aur: List[str] = field(default_factory=list)
    restart: bool = False         # takes full effect after a restart / new login
    shown: bool = True            # this computer has what it is for (Wi-Fi, SSD, Bluetooth...)
    why_hidden: str = ""
    on: bool = False
    by_kernel: bool = False       # the running kernel does it by itself (by_distro is set too)
    by_distro: str = ""           # the distro's own settings do it already (and we didn't): what they do


# Said before a change starts (tweaks_dialog): (switched on, switched off), each (what happens, a bit more about it) in
# plain words. What has to be installed is listed there once for all of them.
DOES = {
    "numlock": (
        ("NumLock is on when the computer starts - on the login screen too.",
         "You can type numbers on the number pad straight away."),
        ("NumLock is off when the computer starts.",
         "Press the NumLock key when you need the number pad."),
    ),
    "ananicy": (
        ("A small helper runs in the background and gives your game the CPU first.",
         "It knows thousands of games and programs by name. Updates, downloads and other background work wait"
         " a little while you play."),
        ("The helper stops. All programs share the CPU equally.",
         "Programs already open keep their priority until you close them. The helper stays installed, but "
         "doesn't start."),
    ),
    "splitlock": (
        ("The CPU check that slows some Windows games is turned off.",
         "The check slows a program down on purpose when it uses memory in an unusual way. Some Windows games"
         " do that all the time. SteamOS turns it off too. Most other games run the same."),
        ("The CPU check is turned back on.",
         "Games that trip it may slow down again. Nothing else changes."),
    ),
    "shadercache": (
        ("Games may keep up to 12 GB of shaders on your drive.",
         "Shaders are small programs the graphics card needs. When there is no room, old ones are deleted and"
         " made again while you play, and the game stutters. With more room they stay."),
        ("Games keep fewer shaders again.",
         "Your graphics driver goes back to its own limit and deletes the oldest ones over time. Games may "
         "stutter while they make them again."),
    ),
    "vram": (
        ("The game in front keeps its place in the graphics card's memory.",
         "When that memory is full, the browser and other programs move out of it, not the game. It helps on cards "
         "with 8 GB or less, where games stutter when they run out. It is new and made by a Valve developer."),
        ("All programs share the graphics card's memory equally again.",
         "The programs it needed are removed. It is fully gone after a restart."),
    ),
    "zram": (
        ("Part of your RAM is used compressed, so more fits in it.",
         "When memory gets full, data you haven't used for a while is squeezed together instead of going to "
         "the slow drive. A game and a browser fit side by side more easily. It takes no room until it is "
         "needed."),
        ("Compressed memory is turned off. Close big programs first.",
         "What is in it moves back to normal memory. If it doesn't fit, nothing is changed. The memory "
         "settings from before go back too."),
    ),
    "oomd": (
        ("If memory runs out, the program using the most is closed. Unsaved work in it is lost.",
         "Without this the whole computer can freeze for minutes. The desktop itself is left alone. With "
         "enough free memory it does nothing."),
        ("If memory runs out, the computer may freeze.",
         "The guard stops and its limits are removed. The kernel still closes a program in the end, but often"
         " only after a long freeze."),
    ),
    "dirty": (
        ("Less of a big copy waits in memory, above all for slow drives.",
         "Normally gigabytes collect in memory and are then written all at once, and everything else waits. Hard "
         "disks, memory cards and USB sticks now get a small limit of their own, fast drives keep their speed. A copy "
         "to a stick shows its real progress, and ejecting it takes only a moment."),
        ("Copying works as before.",
         "The limits from before go back right away. Big copies may collect in memory again."),
    ),
    "fstrim": (
        ("Once a week your SSD is told which space is free. Your files aren't touched.",
         "An SSD can't see by itself which files you deleted. When it knows, it writes faster and wears less."
         " It takes a few seconds in the background."),
        ("The weekly SSD care stops.",
         "Nothing happens to your files. Over months a full SSD may write more slowly."),
    ),
    "iosched": (
        ("Each drive gets the setting that suits its type. Your files aren't touched.",
         "It decides in which order reads and writes are done. A fast NVMe drive needs no sorting, a hard "
         "disk needs a lot. Programs open sooner while something is copying."),
        ("Drives go back to the system's own setting.",
         "Each drive gets the setting it had before, right away. Your files aren't touched."),
    ),
    "journal": (
        ("The system log is kept under 500 MB. The oldest entries are deleted.",
         "The log is where the system writes down what happened. It can grow to 4 GB. 500 MB is still plenty "
         "for finding a problem."),
        ("The system log may grow bigger again.",
         "The system's own limit counts again, at most 4 GB. Entries already deleted don't come back."),
    ),
    "wifi": (
        ("Wi-Fi stays fully awake. A laptop uses a bit more battery.",
         "To save power, Wi-Fi naps for a moment between packets. In online games that shows up as sudden "
         "lag. It counts from the next connection."),
        ("Wi-Fi may save power again.",
         "Your Wi-Fi goes back to the system's own setting from the next connection."),
    ),
    "waitonline": (
        ("The computer starts without waiting for the network.",
         "The login screen comes sooner, the network connects in the background. Programs that start with the"
         " computer may be offline for the first seconds."),
        ("The computer waits for the network when it starts.",
         "Needed when a network drive has to be there at login. Starting may take a few seconds longer."),
    ),
    "pacman": (
        ("Updates download 10 packages at once and show a nicer progress bar.",
         "Many small packages arrive sooner this way. In the terminal you also get colours and the old and "
         "new version of every package."),
        ("Updates download and look as before.",
         "The four lines in pacman's settings go back to how they were. Everything else in the file stays."),
    ),
    "paccache": (
        ("Old downloaded packages are deleted every week. The last 3 versions stay.",
         "Every update leaves its package on the drive, and that adds up to many gigabytes. With 3 versions "
         "kept you can still go back to an older one."),
        ("Old downloaded packages stay on your drive.",
         "The weekly cleaning stops. Packages already deleted don't come back, but can be downloaded again."),
    ),
    "reflector": (
        ("Every week the fastest download servers are picked for you.",
         "It measures the servers near you and puts the quickest first. Updates download faster and don't get"
         " stuck on a dead server. The list you have now is kept."),
        ("The weekly measuring stops.",
         "The server list from before goes back, unless you have picked servers yourself since."),
    ),
    "shutdown": (
        ("At shutdown, a stuck program is closed after 10 seconds.",
         "Normally the system waits up to 90 seconds for it. Programs that close properly notice nothing. One"
         " that is still saving a lot of data may be cut off."),
        ("At shutdown, a stuck program gets more time again.",
         "The system's own waiting time counts again, normally up to 90 seconds."),
    ),
    "psd": (
        ("Your browser's data is kept in RAM and saved to the drive regularly.",
         "Bookmarks, history and logins are read from memory, so the browser feels quicker and the SSD is "
         "written less. After a power cut the last hour of history may be missing."),
        ("Your browser's data is kept on the drive again.",
         "Everything is written back first, nothing is lost. Close the browser before it starts."),
    ),
    "fish": (
        ("New terminals open with fish.",
         "It suggests commands as you type, colours mistakes red and completes more with Tab. Scripts written"
         " for bash still run in bash."),
        ("New terminals open with the shell you had before.",
         "Your fish settings and history stay, in case you come back. fish stays installed."),
    ),
    "bluetooth": (
        ("Bluetooth turns on, now and at every start.",
         "You can then connect a headset, controller, mouse or keyboard from the panel."),
        ("Bluetooth turns off. A mouse, keyboard or headset using it disconnects.",
         "It stays off after a restart too. Your paired devices are remembered."),
    ),
}

ICONS = {                         # Lucide file names
    "ananicy": "gamepad-2", "splitlock": "cpu", "shadercache": "sparkles", "vram": "monitor",
    "zram": "memory-stick", "oomd": "shield-check", "dirty": "save",
    "fstrim": "gauge", "iosched": "hard-drive", "journal": "scroll-text", "wifi": "wifi", "waitonline": "play",
    "pacman": "download", "paccache": "brush-cleaning", "reflector": "globe", "shutdown": "power",
    "psd": "app-window", "fish": "square-terminal", "bluetooth": "headphones", "numlock": "keyboard",
}

GROUPS = [("speed", "Speed", "speedometer"), ("memory", "Memory", "media-flash"),
          ("disk", "Drives", "drive-harddisk"), ("network", "Network", "network-wireless"),
          ("updates", "Updates", "system-software-update"), ("everyday", "Everyday", "preferences-system")]


def all_tweaks() -> List[Tweak]:
    R._ENABLED.clear()                 # fresh each time (a tweak may have just changed); the 9 asked in one run
    ssd, wifi, bt, netfs = R.has_ssd(), R.has_wifi(), R.has_bluetooth(), R.network_mounts()
    swaps, hib = R.disk_swaps(), R.hibernation()
    ram = R.ram_bytes() >> 30
    if swaps:
        zram_note = "Your disk swap stays as a backup behind it."
    else:
        zram_note = "You have no swap now - this gives you a fast one in RAM."
    t = [
        Tweak("ananicy", "speed", "Games first",
              "The game and active window get the CPU first.",
              "Installs ananicy-cpp + CachyOS's rules (AUR), starts ananicy-cpp.service.",
              SAFE, True, ["ananicy-cpp"], ["cachyos-ananicy-rules-git"]),
        Tweak("splitlock", "speed", "No slowdown in some Windows games",
              "Turns off a CPU check that slows some Proton games.",
              "kernel.split_lock_mitigate = 0 (/etc/sysctl.d/99-plundergear-splitlock.conf).",
              GOOD, True, shown=R.splitlock_supported(), why_hidden="Your processor doesn't have this check."),
        Tweak("shadercache", "speed", "Less stutter in games",
              "Games keep more compiled shaders, so they stutter less after the first run.",
              "MESA_SHADER_CACHE_MAX_SIZE=12G and the NVIDIA one (/etc/environment.d) - from the next login.",
              SAFE, True, restart=True),
        Tweak("vram", "speed", "Video memory for the game first",
              "When the graphics card's memory is full, other programs make room - not the game.",
              "Installs dmemcg-booster + plasma-foreground-booster-dmemcg (AUR); off removes them.",
              ADV, False, [], ["dmemcg-booster", "plasma-foreground-booster-dmemcg"], restart=True,
              shown=R.small_amd_card() and R.vram_supported() or R.is_on("vram"),
              why_hidden="For AMD graphics cards with 8 GB or less, kernel 7.3 or newer."),
        Tweak("zram", "memory", "Compressed memory (zram)",
              f"More room in RAM before anything slows down. {zram_note}",
              f"zram-generator: {'half of your RAM' if ram >= 8 else 'as big as your RAM'}, zstd, used before "
              "any disk swap; zswap off (it would compress twice); zram's memory values from the ArchWiki." +
              (" Hibernation keeps using your disk swap." if hib else ""),
              SAFE, True, ["zram-generator"]),
        Tweak("oomd", "memory", "No frozen PC when memory runs out",
              "When memory runs out, the hungry program closes - the computer doesn't freeze.",
              "systemd-oomd.service + memory limits per app group (drop-ins in /etc/systemd).", SAFE, True),
        Tweak("dirty", "memory", "No freeze while copying",
              "Big copies don't pile up in memory - games don't hitch, USB sticks are ready sooner.",
              "vm.dirty_ratio 10, vm.dirty_background_ratio 3 (/etc/sysctl.d); at most 256 MB for hard disks and memory "
              "cards, 16 MB for USB drives (udev rule).", SAFE, True),
        Tweak("fstrim", "disk", "SSD stays fast",
              "Tells the SSD weekly which space is free, so it stays fast.",
              "fstrim.timer (weekly).", SAFE, True, shown=ssd, why_hidden="No SSD in this computer."),
        Tweak("iosched", "disk", "Best drive settings",
              "The right scheduler per drive: NVMe none, SSD mq-deadline, HDD bfq.",
              "udev rule /etc/udev/rules.d/60-plundergear-ioschedulers.rules.", GOOD, True),
        Tweak("journal", "disk", "Small system log",
              "The system log never grows over 500 MB.",
              "SystemMaxUse=500M (/etc/systemd/journald.conf.d).", SAFE, True),
        Tweak("wifi", "network", "Steadier Wi-Fi ping",
              "Wi-Fi never sleeps - fewer lag spikes online.",
              "wifi.powersave = 2 (NetworkManager conf.d) - from the next connection.", SAFE, True, restart=True,
              shown=wifi, why_hidden="No Wi-Fi in this computer."),
        Tweak("waitonline", "network", "Faster start",
              "No waiting for the network before the login screen.",
              "Disables NetworkManager-wait-online.service.", SAFE, not netfs,
              why_hidden=""),
        Tweak("pacman", "updates", "Faster, nicer updates",
              "10 downloads at once, with colours and a readable progress bar.",
              "/etc/pacman.conf: ParallelDownloads = 10, Color, ILoveCandy, VerbosePkgLists (a copy is kept).",
              SAFE, True),
        Tweak("paccache", "updates", "Old packages cleaned weekly",
              "Keeps the last 3 versions of each package, weekly.",
              "Installs pacman-contrib, paccache.timer.", SAFE, True, ["pacman-contrib"]),
        Tweak("reflector", "updates", "Fastest mirrors every week",
              "The fastest download servers for your country, every week.",
              "Installs rate-mirrors, plundergear-mirrors.timer (weekly; the old list stays as <list>-backup).",
              GOOD, False, ["rate-mirrors"] if "manjaro" not in _os_words() else []),
        Tweak("shutdown", "everyday", "Quick shutdown",
              "A stuck program delays shutdown 10 seconds, not 90.",
              "DefaultTimeoutStopSec=10s (/etc/systemd/system.conf.d + user.conf.d).", SAFE, True, restart=True),
        Tweak("psd", "everyday", "Browser in RAM",
              "Browser profile in RAM: snappier, less SSD writing.",
              "Installs profile-sync-daemon, your own psd.service (close the browser first).", GOOD, False,
              ["profile-sync-daemon"]),
        Tweak("fish", "everyday", "fish as your terminal shell",
              "Terminals use fish: suggestions, colours, smarter Tab. Off: bash again.",
              "Installs fish and makes it your login shell (usermod --shell); off: back to the shell you had. "
              "PlunderGear's terminal commands follow it.", SAFE, True, ["fish"], restart=True),
        Tweak("numlock", "everyday", "NumLock on at start",
              "The number pad works right away, on the login screen too.",
              "KDE's NumLock setting (kcminputrc) for you and the login screen (Plasma Login Manager or SDDM); "
              "off: NumLock off at start. On a laptop with numbers on the letter keys leave it off.",
              SAFE, False, restart=True, shown=R.numlock_supported(), why_hidden="Only with KDE Plasma."),
        Tweak("bluetooth", "everyday", "Bluetooth",
              "Off if you don't use Bluetooth - one service less.",
              "bluetooth.service.", SAFE, False, shown=bt, why_hidden="No Bluetooth in this computer."),
    ]
    if netfs:
        t[[x.id for x in t].index("waitonline")].note += " (Your network drives need it at start - kept off.)"
    for tw in t:
        tw.on = psd_on() if tw.id == "psd" else R.is_on(tw.id)
        if not tw.on or tw.id == "zram":      # zram counts as on whenever any zram runs - theirs too
            # CachyOS' cachyos-settings (and the like) already set it their way: shown as on, left alone -
            # a second setting of ours would only fight theirs
            tw.by_distro = R.distro_does(tw.id)
            tw.on = tw.on or bool(tw.by_distro)
        elif R.kernel_does(tw.id):
            tw.by_kernel, tw.by_distro = True, "kernel"
    return t


def _os_words() -> List[str]:
    from plundergear import drydock
    return drydock.os_id().split()


def psd_on() -> bool:
    return R.unit_enabled("psd.service", user=True)


def recommended(tws: List[Tweak]) -> List[Tweak]:
    return [t for t in tws if t.recommended and t.shown]


# ------------------------------------------------------------------ applying (user side)
def _not_here(want: List[str]) -> List[str]:
    """Which of these packages the system doesn't have. A repository's own build counts for the AUR's "-git" one:
    CachyOS ships cachyos-ananicy-rules, and the tweak looked as if something had taken its package away (VM 01-01)."""
    if not want:
        return []
    def lacks(names):
        return subprocess.run(["pacman", "-T"] + names, capture_output=True, text=True).stdout.split()
    gone = lacks(want)
    plain = {n[:-4]: n for n in gone if n.endswith("-git")}
    here = set(plain) - set(lacks(sorted(plain))) if plain else set()
    return [n for n in gone if n not in {plain[p] for p in here}]


def missing_packages(ids: List[str], tws: List[Tweak]) -> List[str]:
    return _not_here(sorted({p for t in tws if t.id in ids for p in t.packages}))


def missing_aur(ids: List[str], tws: List[Tweak]) -> List[str]:
    return _not_here(sorted({p for t in tws if t.id in ids for p in t.aur}))


def write_plan(changes: Dict[str, bool]) -> str:
    """The root part's plan (no psd - that one is the user's own)."""
    root = {k: v for k, v in changes.items() if k != "psd"}
    if not root:
        return ""
    path = f"/run/user/{os.getuid()}/plundergear-tweaks-{time.strftime('%Y%m%d-%H%M%S')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"uid": os.getuid(), "set": root}, f)
    return path


def browser_running() -> List[str]:
    names = ("firefox", "librewolf", "chromium", "chrome", "brave", "vivaldi-bin", "opera", "zen-bin", "floorp")
    p = subprocess.run(["ps", "-u", str(os.getuid()), "-o", "comm="], capture_output=True, text=True)
    return sorted({n for n in p.stdout.split() for b in names if n.startswith(b[:12])})


def psd_set(on: bool) -> str:
    if on:
        conf = os.path.expanduser("~/.config/psd/psd.conf")
        if not os.path.exists(conf):
            subprocess.run(["psd"], capture_output=True, timeout=30)       # first run writes its config
        p = subprocess.run(["systemctl", "--user", "enable", "--now", "psd.service"], capture_output=True, text=True)
    else:
        p = subprocess.run(["systemctl", "--user", "disable", "--now", "psd.service"], capture_output=True,
                           text=True)
    return "" if p.returncode == 0 else (p.stderr or p.stdout).strip()


# ------------------------------------------------------------------ "restart to finish" (kept until the next boot)
_RESTART = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "plundergear",
                        "restart-needed.json")


def _boot_id() -> str:
    try:
        return open("/proc/sys/kernel/random/boot_id").read().strip()
    except OSError:
        return ""


def restart_needed() -> List[str]:
    """The titles of the changes that wait for a restart - empty after the computer has started again."""
    try:
        data = json.load(open(_RESTART))
    except (OSError, ValueError):
        return []
    return list(data.get("items", [])) if data.get("boot") == _boot_id() else []


def mark_restart(titles: List[str]):
    if not titles:
        return
    items = restart_needed()
    items += [x for x in titles if x not in items]
    os.makedirs(os.path.dirname(_RESTART), exist_ok=True)
    with open(_RESTART, "w") as f:
        json.dump({"boot": _boot_id(), "items": items}, f)



# ------------------------------------------------------------------ still as the user set them? (user 01-01)
_WANTED = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "plundergear",
                       "tweaks-wanted.json")      # {"on": [ids the user has on], "told": [ids a notification was about]}
DRIFT = {"off": "Something switched it off.", "file": "Its settings file was changed or is gone.",
         "value": "The system uses another value now.", "stopped": "Its service isn't running.",
         "package": "A package it needs is gone."}


def _wanted_read() -> Optional[dict]:
    try:
        st = json.load(open(_WANTED))
        return {k: [x for x in st.get(k, []) if isinstance(x, str)] for k in ("on", "told")}
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def _wanted_write(st: dict):
    if os.environ.get("PLUNDERGEAR_DRYRUN"):
        return
    try:
        os.makedirs(os.path.dirname(_WANTED), exist_ok=True)
        tmp = f"{_WANTED}.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump({k: sorted(set(v)) for k, v in st.items()}, f)
        os.replace(tmp, _WANTED)
    except OSError:
        pass


def _mine(t: Tweak) -> bool:
    """Counts as the user's own choice at the first look (Bluetooth is simply on everywhere)."""
    return t.on and t.shown and not t.by_distro and not t.by_kernel and t.id != "bluetooth"


def wanted(tws: List[Tweak]) -> List[str]:
    """What should be on. The first time: what is on now."""
    st = _wanted_read()
    if st is None:
        st = {"on": [t.id for t in tws if _mine(t)], "told": []}
        _wanted_write(st)
    return st["on"]


def changed_by_user(changes: Dict[str, bool]):
    """Switched here: from now on that is how it should be (on only when it really came on)."""
    st = _wanted_read()
    if st is None:
        st = {"on": [t.id for t in all_tweaks() if _mine(t) and t.id not in changes], "told": []}
    R._ENABLED.clear()
    on = [k for k, v in changes.items() if v and (psd_on() if k == "psd" else R.is_on(k))]
    st["on"] = [x for x in st["on"] if changes.get(x) is not False] + on
    st["told"] = [x for x in st["told"] if x not in changes]
    _wanted_write(st)


def leave(ids: List[str]):
    """"Leave them": as they are now is fine - not looked after until they are switched here again."""
    st = _wanted_read() or {"on": [], "told": []}
    _wanted_write({k: [x for x in v if x not in ids] for k, v in st.items()})


def drifted(tws: List[Tweak]) -> List[tuple]:
    """[(tweak, DRIFT key)]: on by the user's choice, but something (an update, another program) changed it."""
    fake = os.environ.get("PLUNDERGEAR_FAKE_DRIFT")               # dev aid (screenshots): "zram:value,pacman:off"
    if fake:
        by = {t.id: t for t in tws}
        return [(by[i], w) for i, _c, w in (x.partition(":") for x in fake.split(",")) if i in by]
    want, later, out = set(wanted(tws)), restart_needed(), []
    for t in tws:
        if t.id not in want or not t.shown or t.by_distro or t.by_kernel or t.title in later:
            continue
        why = ("" if psd_on() else "off") if t.id == "psd" else R.drift(t.id)
        if not why and (missing_packages([t.id], tws) or missing_aur([t.id], tws)):
            why = "package"
        if why:
            out.append((t, why))
    return out


def news(found: List[tuple]) -> List[Tweak]:
    """The ones no notification was about yet (one that is fine again counts as new the next time)."""
    st = _wanted_read()
    if st is None:
        return []
    ids = [t.id for t, _w in found]
    new = [t for t, _w in found if t.id not in st["told"]]
    if sorted(ids) != sorted(st["told"]):
        _wanted_write({"on": st["on"], "told": ids})
    return new
