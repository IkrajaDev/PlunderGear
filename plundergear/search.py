# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The sidebar's search (user 11-30, like PlunderHub's Ship's Controls search; Ctrl+F): what can be done
where. A hit opens its section + tab, scrolls to the line with that title and lights it up for a moment."""

import threading
from dataclasses import dataclass, field
from typing import List

from plundergear import sections


@dataclass
class Hit:
    title: str
    section: str
    tab: str
    find: str = ""             # the text of the line to scroll to and light up ("" = the tab itself)
    words: str = ""            # more words it is found by
    where: str = field(default="")


# (title, section, tab, line to find, more words)
_STATIC = [
    # Updates
    ("Update everything", "updates", "updates", "", "upgrade pacman aur flatpak update system"),
    ("Look for updates again", "updates", "updates", "", "check updates refresh"),
    ("Services still using old files", "updates", "updates", "", "restart services checkservices"),
    ("Restart after a kernel update", "updates", "updates", "", "reboot new kernel"),
    ("Arch news", "updates", "news", "", "manual intervention step news archlinux.org"),
    ("Update history", "updates", "history", "", "what changed log pacman yesterday today versions"),
    ("System messages explained", "fixit", "messages", "", "journal journalctl error errors log dmesg kernel "
     "warning crash freeze"),
    ("Go back to the version before", "updates", "history", "", "downgrade rollback older version broke broken "
     "undo update package cache"),
    ("Firmware updates", "updates", "firmware", "", "bios ssd fwupd uefi secure boot"),
    ("Package sources and servers", "updates", "mirrors", "", "repository repo pacman.conf multilib cachyos chaotic add server mirror manage"),
    ("Where programs come from", "programs", "programs", "", "sources aur flathub flatpak hide show filter"),
    ("Faster download mirrors", "updates", "mirrors", "", "mirror list rank rate-mirrors reflector download speed"),
    # Snapshots
    ("Take a snapshot now", "snapshots", "snapshots", "", "snapper backup restore point"),
    ("Restore a snapshot", "snapshots", "snapshots", "", "go back undo roll back snapper"),
    ("Delete snapshots", "snapshots", "snapshots", "", "remove snapper"),
    ("What a snapshot saves (home folder, drives)", "snapshots", "snapshots", "What a snapshot saves",
     "home include exclude"),
    ("Automatic snapshots before updates", "snapshots", "snapshots", "Automatic snapshots",
     "snap-pac keep at most limit"),
    ("Timeshift", "snapshots", "snapshots", "", "rsync ext4 backup"),
    # Fix it
    ("Look for problems", "fixit", "firstaid", "", "first aid check health"),
    ("Services that failed to start", "fixit", "services", "", "systemd failed unit log start again"),
    ("New settings files (.pacnew)", "fixit", "configs", "", "pacnew pacsave merge compare meld config"),
    # Clean-up
    ("Free up space", "clean", "clean", "", "clean-up disk full cache delete"),
    ("Old package downloads", "clean", "clean", "Old package downloads", "paccache pacman cache"),
    ("Packages nothing needs", "clean", "clean", "", "orphans left-over"),
    ("AUR build files", "clean", "clean", "AUR build files", "yay paru cache"),
    ("Trash and thumbnails", "clean", "clean", "", "trash previews"),
    ("System log size", "clean", "clean", "", "journal journalctl"),
    # Programs
    ("Install programs", "programs", "programs", "", "cargo apps software flatpak aur arch install remove"),
    ("Installed programs", "programs", "programs", "", "remove uninstall list"),
    # Gaming
    ("Gaming check-up", "gaming", "checkup", "", "drivers vulkan 32-bit multilib gpu nvidia amd"),
    ("Game launchers", "gaming", "launchers", "", "steam heroic lutris faugus bottles plunderhub"),
    ("Game tools", "gaming", "tools", "", "mangohud gamemode gamescope vkbasalt goverlay controller"),
    ("Proton versions", "gaming", "proton", "", "proton-ge wine compatibility"),
    # Desktop
    ("Panel buttons", "desktop", "panel", "", "taskbar plasma widgets tray"),
    ("Desktop widgets", "desktop", "widgets", "", "widget monitor processor graphics cooling memory network drives "
     "temperature desktop plasma"),
    ("Keyboard shortcuts", "desktop", "shortcuts", "", "keys hotkeys"),
    ("Window focus", "desktop", "shortcuts", "Focus", "click follows mouse windows"),
    ("Virtual desktops", "desktop", "shortcuts", "Virtual desktops", "workspaces"),
    ("Microphone noise filter", "desktop", "microphone", "", "mic voice noise echo sound"),
    ("PlunderOS: colours, icons, wallpaper, boot menu, splash", "desktop", "look", "", "colours colors theme wallpaper sddm "
     "grub limine login lock screen terminal glow storm plymouth splash plasma"),
    # System
    ("Tweaks", "system", "tweaks", "", "performance speed game ready"),
    ("Backup: save everything", "system", "reinstall", "", "backup restore reinstall fresh install move new "
     "computer programs settings desktop stick usb password"),
    ("Kernels", "system", "kernels", "", "linux lts zen cachyos kernel version install remove"),
    ("GRUB", "system", "grub", "", "boot menu start-up timeout countdown order hide windows dual boot"),
    ("Start with another kernel", "system", "kernels", "", "default kernel boot menu grub"),
    ("Install an older kernel", "system", "kernels", "", "other version downgrade archive"),
    ("Shell commands", "system", "commands", "", "alias fish bash zsh update cleanup mirror terminal"),
    # Drives
    ("Drives and partitions", "drives", "drives", "", "disk partition format resize mount unmount"),
    ("Mount a drive at start-up", "drives", "drives", "", "fstab automount"),
    ("Encrypt a drive", "drives", "drives", "", "luks encryption password"),
    ("Drive health", "drives", "health", "", "smart temperature ssd wear sectors"),
    # Deck
    ("Edit Deck", "deck", "deck", "", "cards layout small large hide move dashboard"),
    ("Right now (live monitor)", "deck", "deck", "Right now", "cpu gpu memory network temperature usage"),
]

_index: List[Hit] = []
_lock = threading.Lock()


def _where(section: str, tab: str) -> str:
    _k, title, _s, _i, tabs = sections.BY_KEY[section]
    ttitle = next((t[1] for t in tabs if t[0] == tab), "")
    return f"{title} › {ttitle}" if ttitle else title


def build():
    """The static list + the fixes and tweaks the pages offer (read once, in a thread)."""
    from plundergear import sections
    tabs = {(k, t[0]) for k, _t, _s, _i, ts in sections.ITEMS for t in ts}
    hits = [Hit(t, s, tab, f, w) for t, s, tab, f, w in _STATIC if (s, tab) in tabs or not tab]
    try:
        from plundergear import firstaid
        for f in firstaid.COMMON:
            hits.append(Hit(f.title, "fixit", "firstaid", f.title, "fix " + f.when))
    except Exception:                                    # noqa: BLE001 - the static list still works
        pass
    try:
        from plundergear import tweaks
        for tw in tweaks.all_tweaks():
            if tw.shown:
                hits.append(Hit(tw.title, "system", "tweaks", tw.title, "tweak " + tw.note + " " + tw.changes))
    except Exception:                                    # noqa: BLE001
        pass
    for h in hits:
        h.where = _where(h.section, h.tab)
    with _lock:
        _index[:] = hits


def language_changed():
    with _lock:
        for h in _index:
            h._hay = None


def find(query: str, limit: int = 12) -> List[Hit]:
    from plundergear.i18n import tr
    words = query.lower().split()
    if not words:
        return []
    with _lock:
        idx = list(_index) or [Hit(t, s, tab, f, w) for t, s, tab, f, w in _STATIC]
    scored = []
    for h in idx:
        if not h.where:
            h.where = _where(h.section, h.tab)
        hay = getattr(h, "_hay", None)
        if hay is None:                                 # English and the chosen language both find it
            en = f"{h.title} {h.words} {h.where}"
            hay = h._hay = f"{en} {tr(h.title)} {tr(h.words) if h.words else ''} {tr(h.where)}".lower()
        if all(w in hay for w in words):
            t = h.title.lower()
            t2 = tr(h.title).lower()
            score = (0 if t.startswith(words[0]) or t2.startswith(words[0]) else
                     1 if words[0] in t or words[0] in t2 else 2)
            scored.append((score, len(h.title), h))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [h for _s, _l, h in scored[:limit]]
