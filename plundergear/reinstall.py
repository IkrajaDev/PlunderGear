# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""System -> Reinstall (user 12-01): everything for a fresh install in one password-locked file.

The password is the user's choice (user 12-01): without one the file is the plain tar.zst.
Save: the programs (repository / AUR / Flatpak), the settings of the programs (PlunderGear and PlunderHub on
top), the KDE desktop's look (panel, theme, wallpaper, shortcuts, windows), the extra drives and PlunderGear's
own settings (tweaks, kernels) go into  plundergear-backup-<computer>-<date>.pgbackup :
    gpg --symmetric AES256 ( tar.zst ( manifest.json + home/<path in the home folder> ) )
gnupg and zstd are on every Arch system (pacman itself needs them), nothing is installed for it.
Restore: the file + its password -> unpacked into a work folder, then installer.Installer's "reinstall" job
puts the programs in, restore_files() the settings (what it overwrites is kept in a .tar.zst first).
Nothing here needs GTK."""

import fnmatch
import json
import os
import re
import shutil
import socket
import subprocess
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

FORMAT = 1
EXT = ".pgbackup"
HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
WORK = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "plundergear" / "restore"
KEEP = DATA / "plundergear" / "before-restore"           # what a restore overwrote, one .tar.zst per restore
ENV = {**os.environ, "LC_ALL": "C"}


class WrongPassword(Exception):
    pass


class BackupError(Exception):
    pass


# gpg's messages in English whatever the desktop's language: "Bad passphrase" is how a wrong password is told
# from a damaged file (a Hungarian system said "damaged" to a wrong password - VM round 12-05)
_GPG_ENV = dict(os.environ, LC_ALL="C", LANGUAGE="C")

def _run(cmd, timeout=120) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=ENV).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def human(n: int) -> str:
    if n < 0:
        return "?"
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


# ====================================================================== what is saved
@dataclass
class Program:
    name: str                  # package name / Flatpak app id
    kind: str                  # pacman / aur / flatpak
    system: bool = False       # a part of the system itself (kernel, drivers, firmware...): the new one has its own
    title: str = ""            # shown name (Cargo's, when it knows it)
    picked: bool = True


@dataclass
class Item:
    """One tick on the Settings / Desktop / Extras steps."""
    id: str
    title: str
    note: str
    group: str                 # SETTING_GROUPS key / "desktop" / "extras"
    paths: List[str] = field(default_factory=list)     # relative to the home folder
    size: int = 0
    picked: bool = True
    warn: str = ""             # said next to it (keys, passwords, big)
    icon: str = ""


SETTING_GROUPS = [
    ("ours", "PlunderGear and PlunderHub", "Their settings, lists and choices"),
    ("apps", "Programs' settings", "Each program's own settings - picked as you left them"),
    ("browsers", "Web browsers", "Bookmarks, passwords, open tabs and add-ons"),
    ("shell", "Terminal and shell", "Commands, prompts, Git"),
    ("keys", "Keys and passwords", "Your SSH and GPG keys, the passwords KDE keeps - the file is locked anyway"),
]

# never saved: caches, the parts that only make sense on this computer, game libraries and prefixes
SKIP_NAMES = {"Cache", "cache", "Cache_Data", "Code Cache", "GPUCache", "GrShaderCache", "ShaderCache",
              "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache", "CacheStorage", "ScriptCache", "cache2",
              "startupCache", "crashes", "Crash Reports", "minidumps", "thumbnails", "SingletonLock",
              "SingletonSocket", "SingletonCookie", "lock", ".parentlock", "parent.lock", "Trash", "logs",
              "__pycache__", "blob_storage", "shader-cache", "VideoDecodeStats", "OptimizationGuidePredictionModels"}
# downloads that come again by themselves (the Proton-GE store: 1.6 GB, the same files hardlinked in both apps)
SKIP_PATHS = (".local/share/plundergear/proton", ".local/share/plunderhub/proton")
_LOG = re.compile(r".*\.log(\.\d+)?$")
SKIP_CONFIG = {"pulse", "session", "dconf", "ibus", "menus", "kde.org", "baloofilerc", "baloofileinformationrc",
               "akonadi", "akonadi_*", "kscreen", "kwinoutputconfig.json", "QtProject.conf", "user-dirs.locale",
               "trashrc", "plasma-localerc", "kdedefaults", "*.lock", "*-lock", "kactivitymanagerd-statsrc",
               "plundergear", "plunderhub", "systemsettingsrc", "kconf_updaterc", "kded*rc", "kdeconnect",
               "procps", "Electron", "cef_user_data", "gtk-2.0", "enchant", "libaccounts-glib", "kioslaverc",
               "kservicemenurc", "xdg-desktop-portal*", "kwalletrc", "KDE", "khotkeysrc", "kglobalshortcutsrc",
               "kdeglobals", "kwinrc", "kwinrulesrc", "plasma*", "kscreenlockerrc", "powerdevilrc",
               "ksmserverrc", "kcminputrc", "kcmfonts", "kxkbrc", "breezerc", "gtk-3.0", "gtk-4.0", "gtkrc*",
               "ksplashrc", "Trolltech.conf", "xsettingsd", "Kvantum", "dolphinrc", "konsolerc", "katerc",
               "spectaclerc", "okularrc", "gwenviewrc", "krunnerrc", "kiorc", "autostart", "mimeapps.list",
               "kded6rc", "kded5rc", "auroraerc", "klipperrc", "kmixrc", "kactivitymanagerdrc"}
BROWSERS = [("firefox", "Firefox", ".mozilla/firefox"), ("firefox-new", "Firefox", ".config/mozilla/firefox"),
            ("zen-new", "Zen Browser", ".config/zen"), ("chromium", "Chromium", ".config/chromium"),
            ("chrome", "Google Chrome", ".config/google-chrome"), ("brave", "Brave", ".config/BraveSoftware"),
            ("vivaldi", "Vivaldi", ".config/vivaldi"), ("zen", "Zen Browser", ".zen"),
            ("librewolf", "LibreWolf", ".librewolf"), ("floorp", "Floorp", ".floorp"),
            ("opera", "Opera", ".config/opera"), ("edge", "Microsoft Edge", ".config/microsoft-edge")]
SHELL = [("bash", "Bash", [".bashrc", ".bash_profile", ".bash_aliases", ".inputrc"]),
         ("zsh", "Zsh", [".zshrc", ".zprofile", ".zshenv", ".oh-my-zsh"]),
         ("fish", "Fish", [".config/fish"]),
         ("git", "Git", [".gitconfig", ".config/git"]),
         ("prompt", "Starship prompt", [".config/starship.toml"]),
         ("terminals", "Terminals (kitty, Alacritty, WezTerm, foot, Ghostty)",
          [".config/kitty", ".config/alacritty", ".config/wezterm", ".wezterm.lua", ".config/foot",
           ".config/ghostty"]),
         ("editors", "Editors (Neovim, Vim, Micro, Helix)", [".config/nvim", ".vimrc", ".vim", ".config/micro",
                                                             ".config/helix"])]
KEYS = [("ssh", "SSH keys", [".ssh"]), ("gnupg", "GPG keys", [".gnupg"]),
        ("wallet", "KDE Wallet (saved passwords)", [".local/share/kwalletd"]),
        ("keyring", "Passwords (GNOME keyring)", [".local/share/keyrings"])]
OURS = [("plundergear", "PlunderGear", [".config/plundergear", ".local/share/plundergear"], "system-software-install"),
        ("plunderhub", "PlunderHub", [".config/plunderhub", ".local/share/plunderhub"], "input-gamepad")]

# the desktop's look (Plasma 6) - not the monitors' layout (another computer may have other screens)
DESKTOP = [
    ("panel", "Panel, desktop and widgets", "Panel layout, desktop, every widget you added and their settings",
     [".config/plasma-org.kde.plasma.desktop-appletsrc", ".config/plasmashellrc", ".local/share/plasma/plasmoids",
      ".config/plasma_calendar_holiday_regions", ".config/plasmanotifyrc", ".config/plasmaparc",
      ".local/share/plasma-systemmonitor", ".config/plasma-systemmonitorrc", ".local/share/kpackage",
      ".config/plasma-workspace", ".local/share/plasmashell"], "user-desktop"),
    ("theme", "Theme, colours, icons, cursor, fonts", "How everything looks",
     [".config/kdeglobals", ".config/plasmarc", ".config/kcminputrc", ".config/kcmfonts", ".config/breezerc",
      ".config/gtk-3.0", ".config/gtk-4.0", ".gtkrc-2.0", ".config/ksplashrc", ".config/Trolltech.conf",
      ".config/xsettingsd", ".config/Kvantum", ".config/auroraerc", ".local/share/color-schemes",
      ".local/share/plasma/desktoptheme", ".local/share/plasma/look-and-feel", ".local/share/aurorae",
      ".local/share/icons", ".icons", ".themes", ".local/share/fonts", ".fonts", ".local/share/konsole",
      ".local/share/flatpak/overrides/global"],     # Flatpak apps reading the colours (PlunderOS 'Flatpak apps too')
     "preferences-desktop-theme"),
    ("wallpaper", "Wallpaper", "The pictures too, wherever they are",
     [".local/share/wallpapers"], "preferences-desktop-wallpaper"),
    ("keys", "Shortcuts and keyboard", "Your shortcuts, keyboard layouts, the launchers they start",
     [".config/kglobalshortcutsrc", ".config/khotkeysrc", ".config/kxkbrc", ".local/share/applications",
      ".local/share/kglobalaccel"], "preferences-desktop-keyboard"),
    ("windows", "Windows and effects", "Window rules, effects, virtual desktops, KWin scripts",
     [".config/kwinrc", ".config/kwinrulesrc", ".local/share/kwin"], "preferences-system-windows"),
    ("session", "Lock screen, power and start-up", "Sleep, lock screen, what starts with the desktop",
     [".config/kscreenlockerrc", ".config/powerdevilrc", ".config/ksmserverrc", ".config/autostart",
      ".config/mimeapps.list", ".config/krunnerrc", ".config/klipperrc"], "preferences-system-power"),
    ("kdeapps", "KDE programs", "Dolphin, Konsole, Kate, Spectacle, Okular, Gwenview",
     [".config/dolphinrc", ".config/konsolerc", ".config/katerc", ".config/spectaclerc", ".config/okularrc",
      ".config/gwenviewrc", ".local/share/dolphin", ".local/share/kxmlgui5", ".local/share/kate"],
     "system-file-manager"),
]
WALLPAPER_KEYS = re.compile(r"^(Image|image|PreviewImage)\s*=\s*(file://)?(/[^\n]+)$", re.M)

# the system's own parts: the new installation brings its own, the right ones for that computer
SYSTEM_PATTERNS = [r"linux(-[a-z0-9]+)*", r"linux\d{2,3}(-.*)?", r".*-headers", r"linux-firmware.*", r".*-ucode",
                   r"base", r"base-devel", r"grub.*", r"efibootmgr", r"os-prober", r"limine.*", r"systemd-boot.*",
                   r"refind.*", r"mkinitcpio.*", r"dracut.*", r"booster", r"nvidia.*", r"lib32-nvidia.*",
                   r"opencl-nvidia", r"mesa.*", r"lib32-mesa.*", r"vulkan-.*", r"lib32-vulkan-.*",
                   r"xf86-video-.*", r"xf86-input-.*", r"(eos|endeavouros|cachyos|manjaro|garuda|arcolinux)-.*",
                   r".*-keyring", r".*-mirrorlist", r"sof-firmware", r"alsa-firmware", r"btrfs-progs",
                   r"dosfstools", r"e2fsprogs", r"xfsprogs", r"ntfs-3g", r"exfatprogs", r"lvm2", r"cryptsetup",
                   r"mdadm", r"networkmanager.*", r"iwd", r"wpa_supplicant", r"dhcpcd", r"sudo", r"doas",
                   r"zram-generator", r"snap-pac", r"snapper", r"grub-btrfs", r"timeshift.*", r"plymouth.*",
                   r"amd-ucode", r"intel-ucode", r"broadcom-wl.*", r"r8168.*", r"virtualbox-guest-utils.*",
                   r"qemu-guest-agent", r"spice-vdagent", r"open-vm-tools", r"hyperv",
                   # a distro's own tools: the new system has its own (or another distro's - then they'd only clash)
                   r"pamac.*", r"libpamac.*", r"mhwd.*", r"bmenu", r"chwd", r"chaotic-.*", r"reflector-simple",
                   r"welcome", r"akm", r"kernel-install-for-dracut", r"dracut-hook", r"snapper-support",
                   r"btrfs-assistant", r"btrfsmaintenance", r"cachy-.*", r"char-white",
                   r"reflector", r"pacman-mirrors", r"rate-mirrors", r"install-grub", r"udev-usb-sync",
                   r"sddm-breath.*", r"manjaro.*", r"garuda.*", r"os-prober.*", r"snapper-tools",
                   r"(audio|bluetooth|input-devices|pipewire|printer|scanner|hardware|firmware|power|samba|network|"
                   r"virtualbox|vmware|qemu)-support"]
_SYSTEM = re.compile("^(" + "|".join(SYSTEM_PATTERNS) + ")$")


def is_system(name: str) -> bool:
    return bool(_SYSTEM.match(name))


def programs() -> List[Program]:
    """What you put on this computer: explicitly installed packages (repository / AUR) + Flatpak apps."""
    explicit = _run(["pacman", "-Qqe"]).split()
    foreign = set(_run(["pacman", "-Qqm"]).split())
    out = [Program(n, "aur" if n in foreign else "pacman", is_system(n)) for n in explicit]
    out = [p for p in out if not p.name.endswith("-debug")]
    if shutil.which("flatpak"):
        for line in _run(["flatpak", "list", "--app", "--columns=application,name"]).splitlines():
            parts = (line.split("\t") + [""])[:2]
            if parts[0] and parts[0] not in ("org.freedesktop.Platform",):
                out.append(Program(parts[0], "flatpak", False, parts[1] or parts[0]))
    for p in out:
        p.picked = not p.system
    # the desktop's look may come from a distro's own package (CachyOS / Garuda themes, icons): it goes along
    # - another distro gets it from its repositories or the AUR when it can, else the look falls back to Breeze
    names = {p.name: p for p in out}
    for kind, name, pkg in look_packages():
        if pkg in names:
            names[pkg].system, names[pkg].picked = False, True
        else:
            names[pkg] = Program(pkg, "aur" if pkg in foreign else "pacman", False, f"{name} ({kind})")
            out.append(names[pkg])
    return out


# ---------------------------------------------------------------- the desktop's look (theme, icons, cursor...)
# (file, section, key, kind, where its files are below a share/ folder, how a name becomes a folder/file)
LOOK_KEYS = [
    ("kdeglobals", "KDE", "LookAndFeelPackage", "Global theme", "plasma/look-and-feel", "{}"),
    ("kdeglobals", "General", "ColorScheme", "Colours", "color-schemes", "{}.colors"),
    ("kdeglobals", "Icons", "Theme", "Icons", "icons", "{}"),
    ("plasmarc", "Theme", "name", "Plasma style", "plasma/desktoptheme", "{}"),
    ("kcminputrc", "Mouse", "cursorTheme", "Cursor", "icons", "{}"),
    ("kwinrc", "org.kde.kdecoration2", "theme", "Window borders", "aurorae/themes", "{}"),
]


def _ini_get(text: str, section: str, key: str) -> str:
    sect = ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            sect = line[1:line.index("]")] if "]" in line else ""
        elif sect == section and "=" in line:
            k, v = line.split("=", 1)
            if re.sub(r"\[\$.*\]$", "", k.strip()) == key:
                return v.strip()
    return ""


def _ini_drop(text: str, section: str, key: str) -> str:
    out, sect = [], ""
    for line in text.splitlines(keepends=True):
        st = line.strip()
        if st.startswith("["):
            sect = st[1:st.index("]")] if "]" in st else ""
        elif sect == section and "=" in st and re.sub(r"\[\$.*\]$", "", st.split("=", 1)[0].strip()) == key:
            continue
        out.append(line)
    return "".join(out)


def _look_name(kind: str, value: str) -> str:
    if kind == "Window borders":            # __aurorae__svg__Name = an Aurorae theme; Breeze's own has no folder
        return value.split("__", 3)[3] if value.startswith("__aurorae__svg__") else ""
    return value


def _look_found(sub: str, pattern: str, name: str, homes: List[Path]) -> Optional[Path]:
    for base in [Path("/usr/share"), Path("/usr/local/share")] + homes:
        p = base / sub / pattern.format(name)
        if p.exists():
            return p
    return None


def look_packages() -> List[Tuple[str, str, str]]:
    """(kind, name, package) of the look in use that a package of the system brings."""
    out = []
    for fname, sect, key, kind, sub, pat in LOOK_KEYS:
        try:
            v = _look_name(kind, _ini_get((CONFIG / fname).read_text(errors="replace"), sect, key))
        except OSError:
            continue
        if not v:
            continue
        p = _look_found(sub, pat, v, [])
        if not p:
            continue
        pkg = _run(["pacman", "-Qqo", str(p)]).strip().split("\n")[0]
        if pkg and not pkg.startswith(("plasma-", "breeze", "kwin", "plasma-workspace")) and " " not in pkg:
            out.append((kind, v, pkg))
    return out


def fix_missing_look(root: Path) -> List[str]:
    """After a restore: a theme / icons / cursor ... the saved settings name but this system doesn't have
    (another distro's own theme): the setting goes, so KDE uses its default (Breeze) instead of a broken look.
    root = where the restored desktop files wait (PENDING). Returns what was let go ("Icons: char-white")."""
    gone = []
    homes = [root / ".local/share", DATA]
    for fname, sect, key, kind, sub, pat in LOOK_KEYS:
        f = root / ".config" / fname
        try:
            t = f.read_text()
        except OSError:
            continue
        raw = _ini_get(t, sect, key)
        v = _look_name(kind, raw)
        if not v or _look_found(sub, pat, v, homes):
            continue
        if sub == "icons":                      # ~/.icons is icons' second home
            if any((h / v).exists() for h in (HOME / ".icons", root / ".icons")):
                continue
        f.write_text(_ini_drop(t, sect, key))
        gone.append(f"{kind}: {v}")
    return gone


def _size(path: Path) -> int:
    total = 0
    try:
        if path.is_symlink() or path.is_file():
            return path.lstat().st_size
        for root, dirs, files in os.walk(path, onerror=lambda e: None):
            dirs[:] = [d for d in dirs if d not in SKIP_NAMES and not _skipped(os.path.join(root, d))]
            for f in files:
                if f in SKIP_NAMES or _LOG.match(f):
                    continue
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _skipped(full: str) -> bool:
    try:
        return os.path.relpath(full, HOME) in SKIP_PATHS
    except ValueError:
        return False


def _exists(rel: str) -> bool:
    return (HOME / rel).exists() or (HOME / rel).is_symlink()


def _rel(p: Path) -> str:
    return str(p.relative_to(HOME))


def setting_items() -> List[Item]:
    """The Settings step: PlunderGear / PlunderHub, every program's ~/.config folder, browsers, shell, keys."""
    items: List[Item] = []
    for iid, title, paths, icon in OURS:
        have = [p for p in paths if _exists(p)]
        if have:
            items.append(Item(iid, title, "Everything you set in it", "ours", have,
                              sum(_size(HOME / p) for p in have), True, icon=icon))
    taken = {p for it in items for p in it.paths}
    for iid, title, rel in BROWSERS:
        if _exists(rel):
            items.append(Item("browser-" + iid, title, "Bookmarks, passwords, tabs, add-ons", "browsers", [rel],
                              _size(HOME / rel), True, icon="internet-web-browser"))
            taken.add(rel)
    for iid, title, rels in SHELL:
        have = [r for r in rels if _exists(r)]
        if have:
            items.append(Item("shell-" + iid, title, "", "shell", have, sum(_size(HOME / r) for r in have), True,
                              icon="utilities-terminal"))
            taken |= set(have)
    for iid, title, rels in KEYS:
        have = [r for r in rels if _exists(r)]
        if have:
            items.append(Item("keys-" + iid, title, "", "keys", have, sum(_size(HOME / r) for r in have), False,
                              warn="Secret - only tick it if you want it on the new system", icon="dialog-password"))
            taken |= set(have)
    desktop = {p for _i, _t, _n, ps, _ic in DESKTOP for p in ps}
    try:
        names = sorted(os.listdir(CONFIG), key=str.lower)
    except OSError:
        names = []
    for name in names:
        rel = _rel(CONFIG / name)
        if rel in taken or rel in desktop or any(fnmatch.fnmatch(name, pat) for pat in SKIP_CONFIG):
            continue
        if any(t.startswith(rel + "/") for t in taken):
            continue
        size = _size(CONFIG / name)
        title = re.sub(r"(rc|\.conf|\.json|\.toml|\.ini)$", "", name).replace("-", " ").replace("_", " ")
        items.append(Item("app-" + name, title[:1].upper() + title[1:], "", "apps", [rel], size,
                          size < 200 * 1024 * 1024, warn="Big" if size >= 200 * 1024 * 1024 else ""))
    # Flatpak apps keep their settings in ~/.var/app/<id> (their cache left out)
    var = HOME / ".var/app"
    if var.is_dir():
        for d in sorted(var.iterdir(), key=lambda x: x.name.lower()):
            rels = [_rel(d / sub) for sub in ("config", "data", ".local", ".mozilla", ".config") if (d / sub).exists()]
            if not rels:
                continue
            size = sum(_size(HOME / r) for r in rels)
            items.append(Item("flatpak-" + d.name, d.name.rsplit(".", 1)[-1], d.name, "apps", rels, size,
                              size < 200 * 1024 * 1024, warn="Big" if size >= 200 * 1024 * 1024 else ""))
    return items


def desktop_items() -> List[Item]:
    out = []
    for iid, title, note, rels, icon in DESKTOP:
        have = [r for r in rels if _exists(r)]
        if iid == "wallpaper":
            have += [w for w in wallpapers() if not w.startswith("/") and not w.startswith(".local/share/wallpapers/")]
        size = sum(_size(HOME / r) for r in have) + (sum(_ext_size(w) for w in wallpapers()) if iid == "wallpaper"
                                                    else 0)
        out.append(Item("desktop-" + iid, title, note, "desktop", have, size, True, icon=icon))
    return out


def _ext_size(path: str) -> int:
    try:
        return os.path.getsize(path) if path.startswith("/") else 0
    except OSError:
        return 0


def wallpapers() -> List[str]:
    """The wallpaper and lock screen pictures in use: home-relative when in the home folder, else absolute
    (the system's own /usr/share/wallpapers are not taken - the new system has them)."""
    found = []
    for f in (CONFIG / "plasma-org.kde.plasma.desktop-appletsrc", CONFIG / "kscreenlockerrc"):
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        for m in WALLPAPER_KEYS.finditer(text):
            p = m.group(3).strip()
            if p.startswith("/usr/") or not os.path.isfile(p):
                continue
            found.append(_rel(Path(p)) if p.startswith(str(HOME) + "/") else p)
    return sorted(set(found))


def extra_items() -> List[Item]:
    out = []
    drives = saved_drives()
    if drives:
        out.append(Item("drives", "Extra drives", ", ".join(d["mountpoint"] for d in drives), "extras", [], 0, True,
                        icon="drive-harddisk"))
    tw = tweaks_on()
    if tw:
        out.append(Item("tweaks", "PlunderGear's tweaks", f"{len(tw)} switched on - switched on again", "extras", [],
                        0, True, icon="preferences-system"))
    ks = kernels_in()
    if ks:
        out.append(Item("kernels", "Kernels", ", ".join(ks), "extras", [], 0, True, icon="cpu"))
    return out


def saved_drives() -> List[dict]:
    """The extra drives mounted at start (/etc/fstab by UUID): not the system's own parts."""
    from plundergear.holds import _fstab
    system = ("/", "/boot", "/boot/efi", "/efi", "/home", "/var", "/tmp", "/usr", "/opt", "/srv", "/root",
              "/var/log", "/var/cache", "/.snapshots", "/home/.snapshots", "/var/cache/pacman/pkg",
              "/var/lib/libvirt", "/var/tmp", "/swap")
    out = []
    for spec, mp, fs, opts in _fstab():
        if not spec.startswith("UUID=") or fs in ("swap", "tmpfs", "none") or mp in system or \
                mp.startswith("/@") or "subvol=" in opts or not mp.startswith("/"):
            continue
        out.append({"uuid": spec[5:], "mountpoint": mp.replace("\\040", " "), "fstype": fs})
    return out


def tweaks_on() -> List[str]:
    try:
        from plundergear import tweaks
        return [t.id for t in tweaks.all_tweaks() if t.on and not t.by_distro]
    except Exception:
        return []


def kernels_in() -> List[str]:
    try:
        from plundergear import firstaid_root as FR
        have = _run(["pacman", "-Qq"]).split()
        return [k for k in FR.OFFERED if k in have] + sorted(k for k in have if re.fullmatch(FR.MANJARO_KERNEL, k))
    except Exception:
        return []


# ---------------------------------------------------------------- another distro (user 12-02: from any to any)
LTS_SERIES = {(5, 4), (5, 10), (5, 15), (6, 1), (6, 6), (6, 12), (6, 18)}     # kernel.org's long-term ones


def distro() -> str:
    """cachyos / manjaro / garuda / endeavouros / arch (the closest one)."""
    try:
        rel = open("/etc/os-release").read().lower()
    except OSError:
        return "arch"
    ids = " ".join(re.findall(r"^(?:id|id_like)=\"?([^\"\n]+)", rel, re.M))
    for d in ("cachyos", "manjaro", "garuda", "endeavouros"):
        if d in ids:
            return d
    return "arch"


DISTRO_NAME = {"cachyos": "CachyOS", "manjaro": "Manjaro", "garuda": "Garuda", "endeavouros": "EndeavourOS",
               "arch": "Arch Linux"}


def _manjaro_series(name: str) -> Optional[Tuple[int, int]]:
    m = re.fullmatch(r"linux(\d)(\d+)", name)
    return (int(m.group(1)), int(m.group(2))) if m else None


def kernel_plan(saved: List[str], target: str = "", have: Optional[set] = None,
                manjaro: Optional[List[str]] = None) -> List[dict]:
    """What each saved kernel becomes here: {"saved", "to" ("" = nothing to do), "note", "cachyos" (needs
    CachyOS's package source, which this system doesn't have)}. Manjaro names its kernels by series (linux612):
    an Arch kernel there is its newest series (an LTS one for -lts), a Manjaro one elsewhere is linux / linux-lts."""
    target = target or distro()
    if have is None:
        have = set(_run(["pacman", "-Qq"]).split())
    out, taken = [], set()
    if target == "manjaro":
        if manjaro is None:
            from plundergear import firstaid_root as FR
            manjaro = FR.manjaro_kernels()
        series = [(s, n) for n in manjaro for s in [_manjaro_series(n)] if s]
        newest = series[0][1] if series else ""
        lts = next((n for s, n in series if s in LTS_SERIES), newest)
    for k in saved:
        lts_kind = k.endswith("-lts") or (_manjaro_series(k) in LTS_SERIES)
        if target == "manjaro":
            to = k if k in (manjaro or []) else (lts if lts_kind else newest)
            note = "" if to == k else f"{k} -> Manjaro's {to}"
            needs = False
        else:
            to = ("linux-lts" if lts_kind else "linux") if _manjaro_series(k) else k
            note = "" if to == k else f"{k} -> {to}"
            needs = to.startswith("linux-cachyos") and target != "cachyos" and to not in have
            if needs:
                note = f"{to} needs CachyOS's package source - it gets added (its programs may then replace some of yours)"
        if to in taken:
            to, note, needs = "", (note or k) + " (same as above)", False
        elif not to or to in have:
            to = ""
            note = note + " - already here" if note else f"{k} - already here"
        taken.add(to)
        out.append({"saved": k, "to": to, "note": note, "cachyos": needs and bool(to)})
    return out


def aur_have(names: List[str], timeout: float = 20.0) -> Optional[set]:
    """Which of these the AUR has (asked in batches); None = no answer (offline)."""
    import urllib.parse
    import urllib.request
    from plundergear.cargo_index import AUR_RPC
    found = set()
    for i in range(0, len(names), 100):
        q = "&".join("arg[]=" + urllib.parse.quote(n) for n in names[i:i + 100])
        try:
            req = urllib.request.Request(f"{AUR_RPC}/info?{q}", headers={"User-Agent": "PlunderGear"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                found |= {p["Name"] for p in json.load(r).get("results") or []}
        except (OSError, ValueError):
            return None
    return found


def repo_names() -> set:
    """What this system's repositories have - without [cachyos] when PlunderGear put it in only for a CachyOS
    kernel: its programs need CachyOS's own libraries (zlib-ng-compat...) that clash with Arch's (VM test 12-02)."""
    rows = [l.split()[:2] for l in _run(["pacman", "-Sl"], timeout=60).splitlines() if len(l.split()) >= 2]
    try:
        from plundergear import firstaid_root as FR
        skip = FR.cachyos_repo_ours()
    except Exception:
        skip = False
    return {n for r, n in rows if not (skip and r.startswith("cachyos"))}


def gpu_vulkan_packages() -> List[str]:
    """The Vulkan driver of THIS computer's graphics, 64 + 32-bit: put in before Steam / 32-bit programs, so
    pacman doesn't pick another provider (on CachyOS lib32-mesa-git, which clashes with mesa - VM test 12-02)."""
    try:
        from plundergear import sysinfo
        gpus = sysinfo.detect().gpus or []
    except Exception:
        gpus = []
    have = set(_run(["pacman", "-Qq"]).split())
    out = ["lib32-mesa"]
    for g in gpus or [{"vendor": "other"}]:
        v = g.get("vendor")
        if v == "amd":
            out += ["vulkan-radeon", "lib32-vulkan-radeon"]
        elif v == "intel":
            out += ["vulkan-intel", "lib32-vulkan-intel"]
        elif v == "nvidia":
            out += ["lib32-nvidia-utils"] if "nvidia-utils" in have else ["vulkan-nouveau", "lib32-vulkan-nouveau"]
        else:                               # a VM / unknown card: Mesa's software one
            out += ["vulkan-swrast", "lib32-vulkan-swrast"]
    return list(dict.fromkeys(out))


def route_programs(pacman: List[str], aur: List[str], repo_names: set, have: set,
                   aur_lookup: Callable[[List[str]], Optional[set]] = aur_have) -> dict:
    """Where each saved package comes from on THIS system (user 12-02: from any Arch distro to any):
    {"repo": [...], "aur": [...], "missing": {name: why}}. A package in this system's repositories comes from
    there (whatever it was before); the old distro's own tools are left out; the rest is looked for in the AUR
    under its name, then as the same program's other package (foo-bin / foo)."""
    from plundergear.cargo_index import aur_base, AUR_VARIANT_SUFFIXES
    repo, rest, missing = [], [], {}

    def have_any(n):                       # foo, foo-bin, foo-git ... the same program (VM test 12-02: Heroic)
        base = aur_base(n)
        return any(v in have for v in [n, base] + [f"{base}-{x}" for x in AUR_VARIANT_SUFFIXES])
    for n in dict.fromkeys(pacman + aur):
        if have_any(n):
            continue
        if n in repo_names:
            repo.append(n)
        elif is_system(n):
            missing[n] = "the old distro's own part - this one has its own"
        else:
            rest.append(n)
    if not rest:
        return {"repo": repo, "aur": [], "missing": missing}
    # a repository program of the old system that has to come from the AUR here: the ready-made -bin first
    # (user rule 11-30; building heroic / shelly from source took ages or failed - VM test 12-02)
    from_repo = {n for n in rest if n in pacman and not n.endswith(("-bin", "-git"))}
    found = aur_lookup(rest + [n + "-bin" for n in from_repo])
    if found is None:                       # no answer: try them as they are, the helper says what's missing
        return {"repo": repo, "aur": rest, "missing": missing}
    out_aur, other = [], {}
    for n in rest:
        if n in from_repo and n + "-bin" in found:
            if n + "-bin" not in have:
                out_aur.append(n + "-bin")
            continue
        if n in found:
            out_aur.append(n)
            continue
        base = aur_base(n)
        if base != n and base in repo_names and base not in have:
            repo.append(base)
            continue
        other[n] = [c for c in dict.fromkeys([n + "-bin", base, base + "-bin"]) if c != n]
    alt = aur_lookup([c for cs in other.values() for c in cs]) if other else set()
    for n, cands in other.items():
        pick = next((c for c in cands if alt and c in alt), "")
        if pick:
            if pick not in have:
                out_aur.append(pick)
        else:
            missing[n] = ("put in by hand on the old system (not from a repository or the AUR) - install it again "
                          "the way you did then" if n in aur else "not in this system's repositories or the AUR")
    return {"repo": list(dict.fromkeys(repo)), "aur": list(dict.fromkeys(out_aur)), "missing": missing}


def tweak_plan(saved: List[str]) -> List[dict]:
    """Each saved tweak here: {"id", "title", "do", "why"} - not when it is on already, the distro's own settings
    do it (CachyOS: a second setting of ours would fight theirs) or this computer has no use for it."""
    try:
        from plundergear import tweaks
        tw = {t.id: t for t in tweaks.all_tweaks()}
    except Exception:
        tw = {}
    out = []
    for tid in saved:
        t = tw.get(tid)
        if not t:
            out.append({"id": tid, "title": tid, "do": False, "why": "this PlunderGear doesn't know it"})
        elif t.by_kernel:
            out.append({"id": tid, "title": t.title, "do": False, "why": "the kernel does it already"})
        elif t.by_distro:
            out.append({"id": tid, "title": t.title, "do": False,
                        "why": f"{DISTRO_NAME.get(distro(), 'this system')} does it already"})
        elif t.on:
            out.append({"id": tid, "title": t.title, "do": False, "why": "on already"})
        elif not t.shown:
            out.append({"id": tid, "title": t.title, "do": False, "why": t.why_hidden or "not for this computer"})
        else:
            out.append({"id": tid, "title": t.title, "do": True, "why": ""})
    return out


# ====================================================================== the file
def default_name() -> str:
    host = re.sub(r"[^A-Za-z0-9_-]", "", socket.gethostname()) or "computer"
    return f"plundergear-backup-{host}-{time.strftime('%Y-%m-%d')}{EXT}"


def removable_places() -> List[Tuple[str, str]]:
    """(folder, name) of the plugged-in sticks and drives the desktop mounted (/run/media/<user>/...)."""
    out = []
    base = Path("/run/media") / os.environ.get("USER", "")
    if base.is_dir():
        for d in sorted(base.iterdir()):
            if d.is_dir() and os.access(d, os.W_OK):
                out.append((str(d), d.name))
    return out


def find_backups() -> List[Path]:
    """Backups on the plugged-in sticks (top level and one folder down) and in Downloads / the home folder."""
    found = []
    places = [Path(p) for p, _n in removable_places()] + [HOME / "Downloads", HOME]
    for base in places:
        try:
            for f in list(base.glob("*" + EXT)) + list(base.glob("*/*" + EXT)):
                if f.is_file():
                    found.append(f)
        except OSError:
            continue
    return sorted(set(found), key=lambda f: f.stat().st_mtime, reverse=True)


def _walk(rel: str):
    """The files of one saved path (home-relative), caches and locks left out."""
    p = HOME / rel
    if p.is_symlink() or p.is_file():
        yield rel
        return
    for root, dirs, files in os.walk(p, onerror=lambda e: None):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_NAMES and not _skipped(os.path.join(root, d)))
        for f in sorted(files):
            if f in SKIP_NAMES or f.endswith((".lock", ".tmp")) or _LOG.match(f):
                continue
            full = os.path.join(root, f)
            if os.path.islink(full) or os.path.isfile(full):
                yield os.path.relpath(full, HOME)


def _gpg_pass_fd(password: str) -> int:
    r, w = os.pipe()
    os.write(w, password.encode() + b"\n")
    os.close(w)
    return r


def pack(out_path: str, password: str, progs: List[Program], items: List[Item],
         progress: Optional[Callable[[str, float], None]] = None) -> dict:
    """Writes the backup. progs / items: only the picked ones go in. Returns the manifest."""
    say = progress or (lambda t, f: None)
    say("Looking at what goes in", 0.01)
    files: List[str] = []
    picked = [i for i in items if i.picked]
    for it in picked:
        for rel in it.paths:
            if not rel.startswith("/"):
                files.extend(_walk(rel))
    ext_walls = [w for w in wallpapers() if w.startswith("/")] if any(i.id == "desktop-wallpaper"
                                                                      for i in picked) else []
    files = list(dict.fromkeys(files))
    total = sum(_lsize(HOME / f) for f in files) + sum(_ext_size(w) for w in ext_walls) or 1
    manifest = {
        "format": FORMAT, "made": time.strftime("%Y-%m-%d %H:%M"), "computer": socket.gethostname(),
        "home": str(HOME), "user": os.environ.get("USER", ""), "system": _os_name(),
        "programs": [{"name": p.name, "kind": p.kind, "title": p.title} for p in progs if p.picked],
        "items": [{"id": i.id, "title": i.title, "group": i.group, "paths": i.paths, "size": i.size}
                  for i in picked],
        "wallpapers": [{"from": w, "to": ".local/share/wallpapers/from-backup/" + os.path.basename(w)}
                       for w in ext_walls],
        "drives": saved_drives() if any(i.id == "drives" for i in picked) else [],
        "tweaks": tweaks_on() if any(i.id == "tweaks" for i in picked) else [],
        "kernels": kernels_in() if any(i.id == "kernels" for i in picked) else [],
        "files": len(files),
    }
    manifest["locked"] = bool(password)
    tmp = out_path + ".part"
    fd = _gpg_pass_fd(password) if password else -1
    try:
        with open(tmp, "wb") as out:
            if password:
                gpg = subprocess.Popen(["gpg", "--batch", "--yes", "--quiet", "--pinentry-mode", "loopback",
                                        "--passphrase-fd", str(fd), "--symmetric", "--cipher-algo", "AES256",
                                        "--compress-algo", "none", "-o", "-"],
                                       stdin=subprocess.PIPE, stdout=out, stderr=subprocess.PIPE, pass_fds=(fd,),
                                       env=_GPG_ENV)
                zst = subprocess.Popen(["zstd", "-q", "-T0", "-6", "-c"], stdin=subprocess.PIPE, stdout=gpg.stdin)
                gpg.stdin.close()
            else:                              # no password: the plain tar.zst (the user's choice)
                gpg = None
                zst = subprocess.Popen(["zstd", "-q", "-T0", "-6", "-c"], stdin=subprocess.PIPE, stdout=out)
            done = 0
            with tarfile.open(fileobj=zst.stdin, mode="w|") as tar:
                data = json.dumps(manifest, indent=1).encode()
                info = tarfile.TarInfo("manifest.json")
                info.size, info.mtime = len(data), int(time.time())
                import io
                tar.addfile(info, io.BytesIO(data))
                for i, rel in enumerate(files):
                    try:
                        tar.add(str(HOME / rel), arcname="home/" + rel, recursive=False)
                    except (OSError, tarfile.TarError):
                        continue
                    done += _lsize(HOME / rel)
                    if i % 50 == 0:
                        say(f"Packing: {rel.split('/')[0] if '/' in rel else rel}", 0.05 + 0.8 * done / total)
                for w in manifest["wallpapers"]:
                    try:
                        tar.add(w["from"], arcname="home/" + w["to"], recursive=False)
                    except OSError:
                        pass
            zst.stdin.close()
            zst.wait()
            err = gpg.stderr.read().decode(errors="replace") if gpg else ""
            if (gpg is not None and gpg.wait() != 0) or zst.returncode != 0:
                raise BackupError("The backup could not be written: " + (err.strip() or "packing failed"))
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    finally:
        if fd >= 0:
            os.close(fd)
    os.replace(tmp, out_path)
    subprocess.run(["sync", "-f", out_path], capture_output=True)
    say("Reading it back to check it", 0.9)
    got = read_manifest(out_path, password, count=True)
    if got.get("format") != FORMAT or got.get("_count", -1) < len(files):
        raise BackupError("The backup was written but reading it back failed - try again or use another drive.")
    say("Done", 1.0)
    return manifest


def _lsize(p: Path) -> int:
    try:
        return p.lstat().st_size
    except OSError:
        return 0


def _os_name() -> str:
    try:
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)', open("/etc/os-release").read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def is_locked(path: str) -> bool:
    """A password-locked backup (gpg) - or the plain tar.zst (zstd's own magic number)."""
    try:
        with open(path, "rb") as f:
            return f.read(4) != b"\x28\xb5\x2f\xfd"
    except OSError:
        return True


def _open_stream(path: str, password: str):
    """(gpg or None, zstd) processes: zstd.stdout is the plain tar."""
    if not is_locked(path):
        zst = subprocess.Popen(["zstd", "-q", "-d", "-c", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return None, zst
    fd = _gpg_pass_fd(password)
    gpg = subprocess.Popen(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase-fd", str(fd),
                            "--decrypt", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(fd,),
                           env=_GPG_ENV)
    os.close(fd)
    zst = subprocess.Popen(["zstd", "-q", "-d", "-c"], stdin=gpg.stdout, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL)
    gpg.stdout.close()
    return gpg, zst


def _gpg_done(gpg) -> None:
    if gpg is None:
        return
    err = gpg.stderr.read().decode(errors="replace")
    code = gpg.wait()
    if code != 0:
        if re.search(r"bad session key|decryption failed|Bad passphrase|wrong passphrase", err, re.I):
            raise WrongPassword()
        raise BackupError("The backup can't be read: " + (err.strip().splitlines() or ["unknown error"])[-1])


def read_manifest(path: str, password: str, count: bool = False) -> dict:
    """The backup's table of contents (WrongPassword when the password is wrong). count: every entry counted
    too - the whole file read through, as the check after writing."""
    gpg, zst = _open_stream(path, password)
    manifest, n = {}, 0
    try:
        with tarfile.open(fileobj=zst.stdout, mode="r|") as tar:
            for m in tar:
                if m.name == "manifest.json":
                    manifest = json.loads(tar.extractfile(m).read().decode())
                    if not count:
                        break
                elif m.name.startswith("home/"):
                    n += 1
    except tarfile.TarError:
        _stop(gpg)
    finally:
        zst.stdout.close()
        _stop(zst)
    if not count:
        if gpg is None:
            if not manifest:
                raise BackupError("This is not a PlunderGear backup, or it is damaged.")
            return manifest
        try:
            gpg.kill()
        except OSError:
            pass
        gpg.wait()
        if not manifest:
            err = gpg.stderr.read().decode(errors="replace")
            if re.search(r"bad session key|decryption failed|Bad passphrase", err, re.I):
                raise WrongPassword()
            raise BackupError("This is not a PlunderGear backup, or it is damaged.")
        return manifest
    _gpg_done(gpg)
    manifest["_count"] = n
    return manifest


def _stop(*procs):
    for p in procs:
        if p is not None and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass


def _safe_rel(rel) -> bool:
    """A path the backup names inside the home folder: relative, no '..' (HOME / "/x" would be /x)."""
    return isinstance(rel, str) and bool(rel) and not rel.startswith("/") and ".." not in Path(rel).parts \
        and "\0" not in rel


def _inside(path: Path, top: Path) -> bool:
    try:
        return os.path.commonpath([os.path.realpath(path), os.path.realpath(top)]) == os.path.realpath(top)
    except ValueError:
        return False


def unpack(path: str, password: str, progress: Optional[Callable[[str, float], None]] = None) -> Path:
    """The whole backup into a fresh work folder; returns it. Links are made here (they may point at the old
    home folder - Python's safe extract refuses those, user 12-01 VM: a stuck 'Opening'). Any trouble stops
    gpg and zstd first, so nothing waits on anything."""
    say = progress or (lambda t, f: None)
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    os.chmod(WORK, 0o700)
    gpg, zst = _open_stream(path, password)
    n, total, err = 0, 0, None
    try:
        with tarfile.open(fileobj=zst.stdout, mode="r|") as tar:
            for m in tar:
                if m.name.startswith("/") or ".." in Path(m.name).parts:
                    continue
                dest = WORK / m.name
                if m.issym():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    # never through a link made earlier in this same file: a link "x" to somewhere else, then
                    # "x/y", would have put (and first deleted) a file outside the work folder
                    if not _inside(dest.parent, WORK):
                        continue
                    if dest.is_symlink() or dest.exists():
                        dest.unlink()
                    os.symlink(m.linkname, dest)
                elif m.isfile() or m.isdir():
                    try:
                        tar.extract(m, WORK, filter="data")
                    except tarfile.FilterError:
                        continue
                else:
                    continue
                if m.name == "manifest.json":
                    try:
                        total = int(json.loads(dest.read_text()).get("files", 0))
                    except (OSError, ValueError):
                        total = 0
                    continue
                n += 1
                if n % 25 == 0:
                    if total:
                        say(f"Opening the backup: {n:,} of {total:,} files", min(0.99, n / total))
                    else:
                        say(f"Opening the backup: {n:,} files", 0.5)
    except (tarfile.TarError, OSError) as e:
        err = e
    finally:
        try:
            zst.stdout.close()
        except OSError:
            pass
        if err is not None:
            _stop(zst, gpg)
    zst.wait()
    if err is not None:
        _gpg_done(gpg) if gpg is not None and gpg.returncode not in (None, -9) else None
        raise BackupError(f"The backup could not be opened: {err}")
    _gpg_done(gpg)
    if not (WORK / "manifest.json").exists():
        raise BackupError("This is not a PlunderGear backup.")
    say("Opened", 1.0)
    return WORK


def manifest_of(work: Path = WORK) -> dict:
    return json.loads((work / "manifest.json").read_text())


# ====================================================================== restore (the settings side)
PENDING = DATA / "plundergear" / "pending-desktop"           # the desktop's files waiting for the next login
ENV_SCRIPT = CONFIG / "plasma-workspace" / "env" / "plundergear-restore-desktop.sh"
_ENV_TEXT = """#!/bin/sh
# PlunderGear (System -> Reinstall): the desktop's look from the backup goes in here, at login, before KWin
# and the panel start - never under a running desktop (a VM froze when it was done live, 12-01). Then this goes.
src="$HOME/.local/share/plundergear/pending-desktop"
if [ -d "$src" ]; then
    cp -a "$src/." "$HOME/" && rm -rf "$src"
fi
rm -f "$HOME/.config/plasma-workspace/env/plundergear-restore-desktop.sh"
"""


def restore_files(work: Path, item_ids: List[str], progress: Optional[Callable[[str, float], None]] = None) -> dict:
    """The picked items' files into the home folder. What they overwrite goes into KEEP/<date>.tar.zst first.
    The desktop's files (KDE look) are NOT put under the running desktop: they wait in PENDING and a Plasma
    start-up script (ENV_SCRIPT) puts them in at the next login, before KWin and the panel start.
    Returns {"files": n, "kept": path, "desktop": bool (= log out and in to finish)}."""
    say = progress or (lambda t, f: None)
    man = manifest_of(work)
    old_home = man.get("home", "")
    by_id = {i["id"]: i for i in man.get("items", [])}
    rels: List[Tuple[str, bool]] = []                 # (home-relative path, a desktop file)
    for iid in item_ids:
        it = by_id.get(iid)
        if not it:
            continue
        dsk = it["group"] == "desktop"
        for rel in it["paths"]:
            if not _safe_rel(rel):
                continue                              # a damaged or made-up backup: never outside the home folder
            src = work / "home" / rel
            if src.is_dir() and not src.is_symlink():
                rels += [(os.path.relpath(os.path.join(r, f), work / "home"), dsk)
                         for r, _d, fs in os.walk(src) for f in fs]
            elif src.exists() or src.is_symlink():
                rels.append((rel, dsk))
    if "desktop-wallpaper" in item_ids:
        rels += [(w["to"], True) for w in man.get("wallpapers", [])
                 if _safe_rel(w.get("to", "")) and (work / "home" / w["to"]).exists()]
    seen, uniq = set(), []
    for r, d in rels:
        if r not in seen:
            seen.add(r)
            uniq.append((r, d))
    rels = uniq
    desktop = any(d for _r, d in rels)
    # what would be overwritten (now or at the next login): kept first
    KEEP.mkdir(parents=True, exist_ok=True)
    kept = KEEP / f"{time.strftime('%Y-%m-%d-%H%M%S')}.tar.zst"
    over = [r for r, _d in rels if (HOME / r).exists() and not (HOME / r).is_dir()]
    if over:
        say("Keeping a copy of the settings it replaces", 0.02)
        with open(kept, "wb") as out:
            zst = subprocess.Popen(["zstd", "-q", "-c"], stdin=subprocess.PIPE, stdout=out)
            with tarfile.open(fileobj=zst.stdin, mode="w|") as tar:
                for r in over:
                    try:
                        tar.add(str(HOME / r), arcname=r, recursive=False)
                    except OSError:
                        pass
            zst.stdin.close()
            zst.wait()
    if desktop:
        shutil.rmtree(PENDING, ignore_errors=True)
    n = 0
    for i, (r, dsk) in enumerate(rels):
        src = work / "home" / r
        dst = (PENDING if dsk else HOME) / r
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.is_symlink() or (dst.exists() and not dst.is_dir()):
                dst.unlink()
            if src.is_symlink():
                link = os.readlink(src)
                if old_home and link.startswith(old_home + "/"):
                    link = str(HOME) + link[len(old_home):]
                os.symlink(link, dst)
            else:
                shutil.copy2(src, dst)
            n += 1
        except OSError:
            continue
        if i % 100 == 0:
            say(f"Putting back: {r.split('/')[0] if '/' in r else r}", 0.1 + 0.8 * i / max(1, len(rels)))
    # another user name / home folder: the old one written in the settings is changed over
    if old_home and old_home != str(HOME):
        for r, dsk in rels:
            f = (PENDING if dsk else HOME) / r
            # + PlunderGear's own state (the PlunderOS look's saved files name them by path - VM 12-06: test ->
            # teszt left the terminal colours unable to go back)
            if r.startswith((".config/", ".local/share/applications/", ".local/share/plundergear/")) and \
                    f.is_file() and not f.is_symlink() and f.stat().st_size < 4 * 1024 * 1024:
                try:
                    t = f.read_text()
                except (OSError, UnicodeDecodeError):
                    continue
                # only the whole folder name: /home/test must not turn /home/tester into /home/teszter
                new = re.sub(re.escape(old_home) + r"(?=[/\"'\s:;,=]|$)", lambda _m: str(HOME), t, flags=re.M)
                if new != t:
                    f.write_text(new)
    # pictures that lived outside the home folder: now in ~/.local/share/wallpapers/from-backup
    if "desktop-wallpaper" in item_ids and man.get("wallpapers"):
        for f in (PENDING / ".config/plasma-org.kde.plasma.desktop-appletsrc", PENDING / ".config/kscreenlockerrc"):
            try:
                t = f.read_text()
            except OSError:
                continue
            for w in man["wallpapers"]:
                t = t.replace(w["from"], str(HOME / w["to"]))
            f.write_text(t)
    # the desktop (wallpaper, desktop widgets) belongs to a KDE activity, and every installation makes its own
    # activity id: with the old one Plasma finds no desktop for this one and makes an empty one (VM test 12-02)
    _adopt_activity(PENDING / ".config/plasma-org.kde.plasma.desktop-appletsrc")
    look_gone = fix_missing_look(PENDING) if desktop else []
    if "plundergear" in item_ids or "desktop-keys" in item_ids:
        _relink_plundergear(PENDING if "desktop-keys" in item_ids else None)
    if desktop:
        ENV_SCRIPT.parent.mkdir(parents=True, exist_ok=True)
        ENV_SCRIPT.write_text(_ENV_TEXT)
        ENV_SCRIPT.chmod(0o755)
    say("Done", 1.0)
    if "wallet" in item_ids and (Path.home() / ".local/share/kwalletd/kdewallet.kwl").is_file():
        # the wallet keeps the old computer's login password: unless it is the same here, KDE asks for it at
        # every login - First aid offers to set it to this login's password (firstaid.wallet_problem)
        from plundergear import firstaid
        firstaid.wallet_mark(man.get("user") or os.path.basename(old_home.rstrip("/")) or "")
    return {"files": n, "kept": str(kept) if over else "", "desktop": desktop, "look_gone": look_gone}


def _activities(text: str) -> List[str]:
    """The activity ids of a kactivitymanagerdrc, the current one first."""
    ids, cur, sect = [], "", ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            sect = line
        elif "=" in line:
            k, v = line.split("=", 1)
            if sect == "[activities]" and re.fullmatch(r"[0-9a-f-]{36}", k):
                ids.append(k)
            elif sect == "[main]" and k == "currentActivity":
                cur = v
    return sorted(ids, key=lambda i: i != cur)


def _adopt_activity(appletsrc: Path, rc: Optional[Path] = None):
    """The saved desktop's activity ids -> this system's: the most used old one becomes the current activity
    here, the others too when this system has as many activities (else they also go to the current one)."""
    try:
        t = appletsrc.read_text()
        new = _activities((rc or CONFIG / "kactivitymanagerdrc").read_text())
    except OSError:
        return
    if not new:
        return
    used = re.findall(r"^activityId=([0-9a-f-]{36})$", t, re.M)
    old = sorted(set(used), key=lambda a: (-used.count(a), used.index(a)))
    for i, a in enumerate(old):
        if a not in new:
            t = t.replace(a, new[i] if i < len(new) and new[i] not in old else new[0])
    appletsrc.write_text(t)


def _relink_plundergear(pending: Optional[Path] = None):
    """The saved panel buttons and shortcut launchers start PlunderGear from where it was on the old system
    (another folder, or not yet installed there): they point at this one now."""
    import shlex
    try:
        from plundergear import tray
        new = tray._launch_command()
    except Exception:
        return
    launch = DATA / "plundergear" / "launch"
    try:
        old = [l for l in launch.read_text().splitlines() if l]
    except OSError:
        old = []
    try:
        launch.parent.mkdir(parents=True, exist_ok=True)
        launch.write_text("\n".join(new) + "\n")
    except OSError:
        pass
    new_s = " ".join(shlex.quote(c) for c in new)
    # on a fresh system there is no old 'launch' file: the launchers' own Exec line says where PlunderGear was
    # (VM test 12-02) - whatever starts plundergear.py / the plundergear command becomes this system's command
    starts = re.compile(r"^(Exec=)(?:\S*python3?\s+)?(?:'[^']*plundergear\.py'|\S*plundergear\.py|\S*/plundergear)(?=\s|$)",
                        re.M)
    dirs = [DATA / "applications"] + ([pending / ".local/share/applications"] if pending else [])
    for f in [f for d in dirs for f in d.glob("plundergear-*.desktop")]:
        try:
            t = f.read_text()
            u = starts.sub(lambda m: m.group(1) + new_s, t)
            if old and old != new:
                u = u.replace(" ".join(shlex.quote(c) for c in old), new_s)
            if u != t:
                f.write_text(u)
        except OSError:
            continue


def drives_found(drives: List[dict]) -> List[Tuple[dict, str]]:
    """(saved drive, its partition's path here) for the drives this computer has; the others are left out."""
    out = []
    lines = _run(["lsblk", "-rno", "PATH,UUID"]).splitlines()
    by_uuid = {l.split()[1]: l.split()[0] for l in lines if len(l.split()) == 2}
    from plundergear.holds import _fstab
    mounted = {mp for _s, mp, _f, _o in _fstab()}
    for d in drives:
        if d["uuid"] in by_uuid and d["mountpoint"] not in mounted:
            out.append((d, by_uuid[d["uuid"]]))
    return out


def clean_work():
    shutil.rmtree(WORK, ignore_errors=True)
