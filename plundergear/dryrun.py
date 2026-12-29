# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Dry run for the self-test and the quick test (PLUNDERGEAR_DRYRUN=1): every program PlunderGear starts goes
through here first. Only programs that just look (pacman -Q, lsblk, systemctl is-active ...) really run; anything
else - root (pkexec, sudo), installs, systemctl enable, kwriteconfig6, plasma-apply-*, reboot ... - is written to
the record and answered with an empty "done" (exit 0, no output). So a test can open every page without changing
the machine. Default is no: a program not listed here never runs."""

import os
import shlex
import subprocess
import sys
import threading
import time
from typing import List

ON = bool(os.environ.get("PLUNDERGEAR_DRYRUN"))
RECORD = os.environ.get("PLUNDERGEAR_DRYRUN_LOG", "")
blocked: List[str] = []
main_spawns: list = []          # (when, command) started from the main (UI) thread
_lock = threading.Lock()
_installed = False
BIG_DOWNLOAD = 5_000_000

# programs that only read, whatever their arguments
_READ_ONLY = {
    "lsblk", "findmnt", "systemd-analyze", "uname", "lspci", "lsusb", "lsmod", "glxinfo", "eglinfo", "vulkaninfo", "kreadconfig6",
    "kreadconfig5", "pgrep", "mountpoint", "df", "du", "free", "nproc", "which", "id", "whoami", "locale",
    "sensors", "nvidia-smi", "checkupdates", "pacman-conf", "vercmp", "fc-list", "fc-match", "xrandr",
    "kscreen-doctor", "wlr-randr", "xdpyinfo", "wpctl", "pw-dump", "pw-cli", "lscpu", "cat", "ls", "stat",
    "file", "readlink", "realpath", "test", "true", "getent", "groups", "hostname", "wc", "head", "tail", "grep",
    "sort", "uniq", "cut", "tr", "awk", "sed", "basename", "dirname", "echo", "printf", "date",
    "fastfetch", "inxi", "blkid", "zramctl", "ldd", "printenv", "desktop-file-validate", "ps", "dmidecode",
}
# programs that only read with some first arguments (the rest write)
_READ_ARGS = {
    "systemctl": ("is-active", "is-enabled", "is-failed", "is-system-running", "status", "show", "cat",
                  "list-units", "list-unit-files", "list-timers", "list-dependencies", "--version", "get-default"),
    "pacman": ("-Q", "-Si", "-Ss", "-Sl", "-Sg", "-Sp", "-T", "-F", "-Fl", "-Fx", "--version", "-V"),
    "yay": ("-Q", "-Si", "-Ss", "-Ps", "--version", "-G"), "paru": ("-Q", "-Si", "-Ss", "--version"),
    "flatpak": ("list", "info", "remote-ls", "remotes", "search", "--version", "remote-info", "history",
                "ps", "--installations", "config"),
    "snapper": ("list", "list-configs", "get-config", "--version", "-c", "--json"),
    "fwupdmgr": ("get-devices", "get-updates", "get-history", "get-remotes", "--version", "--json"),
    "powerprofilesctl": ("get", "list", "version"),
    "gsettings": ("get", "list-keys", "list-schemas", "list-recursively", "range", "describe", "writable"),
    "pactl": ("list", "info", "get-default-sink", "get-default-source", "get-sink-volume", "get-source-volume",
              "get-sink-mute", "get-source-mute", "--format=json", "-f", "subscribe"),
    "journalctl": ("-b", "-p", "-u", "--user", "-n", "-o", "--no-pager", "-k", "-q", "--since", "-g", "--list-boots",
                   "-t", "--disk-usage", "-r", "--boot"),
    "sysctl": ("-n", "-a", "--values"),
    "bootctl": ("status", "list", "--print-esp-path", "--print-boot-path", "is-installed"),
    "kpackagetool6": ("--list", "-l", "--show", "-s"),
    "xfconf-query": ("-c",),
    "btrfs": ("filesystem", "subvolume", "device"),
    "limine-update": ("--help",),
    "kwriteconfig6": (),
}
# a first argument that never only reads, though the program's first options above say so
_WRITE_WORDS = {"--vacuum-size", "--vacuum-time", "--rotate", "-w", "--write", "set", "reset", "create", "delete",
                "-s", "--set", "--create", "remove", "-r", "--remove", "-d", "--delete", "balance", "scrub",
                "resize", "defragment", "snapshot", "--sync", "-Syu", "-S", "-R", "-U", "install", "uninstall",
                "update", "upgrade", "enable", "disable", "start", "stop", "restart", "mask", "unmask"}


def _allowed(argv: List[str]) -> bool:
    if not argv:
        return False
    prog = os.path.basename(str(argv[0]))
    args = [str(a) for a in argv[1:]]
    if prog in ("python3", "python") or prog.startswith("python3."):
        # the root helper, the tray copy ... never in a test; only the installer's own pretend output (a fixed
        # script that prints pacman-like lines and its arguments - nothing else)
        from plundergear import installer
        return args[:2] == ["-c", installer._FAKE]
    if prog in ("sh", "bash", "fish"):               # a shell runs only a looking command line
        if "-c" not in args and "-lc" not in args:
            return False
        i = args.index("-c") if "-c" in args else args.index("-lc")
        return i + 1 < len(args) and _line_reads(args[i + 1])
    if prog in ("plasmashell", "kwin_wayland", "kwin_x11"):
        return args == ["--version"]
    if prog in ("sed", "awk") and any(a.startswith(("-i", "--in-place")) for a in args):
        return False
    if prog in ("gdbus", "busctl", "dbus-send", "qdbus", "qdbus6"):
        # the test has its own session bus; on the system bus only property reads and introspection
        line = " ".join(args)
        if "--system" in args or "--system" in line:
            return any(w in line for w in ("Properties.Get", "GetManagedObjects", "introspect", "get-property",
                                           "Introspect", "tree"))
        return True
    if prog in ("ld", "ldconfig", "gcc", "cc"):          # ctypes.util.find_library looks a library up
        return any(a in ("-p", "-t", "-Wl,-t") for a in args)
    if prog == "paccache":
        return bool(args) and args[0].startswith("-d")      # -d = only say what it would remove
    if prog in ("systemctl", "snapper"):                    # options first: the command word decides
        words = [a for a in args if not a.startswith("-")]
        if prog == "systemctl" and not words:
            return "--failed" in args or "--version" in args
        if prog == "snapper":
            return bool(words) and words[-1] in ("list", "list-configs", "get-config") or (
                len(words) >= 2 and words[-2] in ("list", "get-config"))
        return words[0] in _READ_ARGS["systemctl"]
    if prog in ("yay", "paru"):
        return bool(args) and args[0].startswith(("-Q", "-Si", "-Ss", "-Ps", "-G", "--version"))
    if prog == "env":                                # env [VAR=x ...] command: the command decides
        i = 0
        while i < len(args) and ("=" in args[i] or args[i].startswith("-")):
            if args[i] in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string"):
                i += 1                               # their value
            i += 1
        return i < len(args) and _allowed(args[i:])
    if prog == "curl":
        return not any(a.startswith(("-o", "-O", "--output", "--remote-name", "-T", "--upload", "-d", "--data",
                                     "-X", "-F", "--form")) for a in args)
    if prog in ("ip", "nmcli", "iw", "rfkill", "bluetoothctl", "efibootmgr", "swapon", "cpupower", "tuned-adm",
                "loginctl", "hostnamectl", "localectl", "timedatectl", "smartctl", "nvme", "hdparm", "fwupdtool",
                "git", "xdg-mime", "zramctl"):
        looks = {"ip": ("addr", "a", "link", "route", "-j", "-br", "-brief"), "nmcli": ("-t", "-g", "-f", "general",
                 "device", "dev"), "iw": ("dev",), "rfkill": ("list", "-J", "--json", "-n"), "bluetoothctl": ("show",
                 "devices", "info", "list"), "efibootmgr": (), "swapon": ("--show", "-s", "--noheadings"),
                 "cpupower": ("frequency-info", "idle-info"), "tuned-adm": ("active", "list"), "loginctl": ("show-session",
                 "show-user", "list-sessions", "session-status", "user-status"), "hostnamectl": ("status", "--json"),
                 "localectl": ("status", "list-keymaps", "list-locales"), "timedatectl": ("status", "show"),
                 "smartctl": ("-a", "-x", "-j", "-i", "-H", "-A", "--json"), "nvme": ("list", "smart-log", "id-ctrl"),
                 "hdparm": ("-I", "-i"), "fwupdtool": ("get-devices", "--version"), "git": ("--version", "rev-parse",
                 "log", "status", "describe", "ls-remote", "-C"), "xdg-mime": ("query",), "zramctl": ()}[prog]
        if prog == "efibootmgr" or prog == "zramctl":
            return not args or all(a in ("-v", "--verbose", "--output", "--raw", "--bytes", "--noheadings") or
                                   a.startswith("--output=") for a in args)
        if prog == "nmcli" and any(a in ("modify", "up", "down", "add", "delete", "connect", "disconnect", "set", "on",
                                         "off", "radio", "reload") for a in args):
            return False
        if prog == "git" and any(a in ("clone", "pull", "push", "fetch", "checkout", "reset", "commit", "clean",
                                       "init", "config", "apply", "am", "merge", "rebase") for a in args):
            return False
        if prog == "smartctl" and any(a.startswith(("-t", "-s", "--test", "--smart", "-X", "-o", "-S")) for a in args):
            return False
        return bool(args) and args[0] in looks
    if prog in ("udevadm",):
        return bool(args) and args[0] in ("info", "--version")
    if prog in _READ_ONLY:
        return True
    if prog in _READ_ARGS:
        firsts = _READ_ARGS[prog]
        if not firsts:
            return False
        if any(a in _WRITE_WORDS for a in args[:3]) and prog not in ("pacman", "journalctl", "pactl"):
            return False
        if prog == "pacman":
            if args and args[0].startswith("-R") and "p" in args[0][2:] and args[0][1:].isalpha():
                return True                      # -Rsp: only prints what a removal would take (Remove windows)
            return bool(args) and args[0].startswith(("-Q", "-Si", "-Ss", "-Sl", "-Sg", "-Sp", "-T", "-F", "-V",
                                                      "--version", "--query"))
        if prog == "journalctl":
            return not any(a.startswith(("--vacuum", "--rotate", "--flush", "--sync", "--relinquish"))
                           for a in args)
        if prog == "pactl":
            return bool(args) and not args[0].startswith(("set-", "load-", "unload-", "move-", "suspend-",
                                                          "kill-", "exit", "send-", "upload-", "play-"))
        if prog == "xfconf-query":
            return not any(a in ("-s", "--set", "-r", "--reset", "-n", "--create") for a in args)
        if prog == "sysctl":
            return not any("=" in a or a == "-w" for a in args)
        if prog == "btrfs":
            return len(args) > 1 and args[1] in ("show", "list", "usage", "df", "stats", "get-default", "du")
        return bool(args) and any(args[0] == f or args[0].startswith(f + "=") for f in firsts)
    return False


def _line_reads(line: str) -> bool:
    """A shell line: every command in it (split at | ; && || and newlines) must be one that only reads;
    no redirect into a file, no command substitution."""
    if any(c in line for c in ("`", "$(", ">", "<(")):
        return False
    try:
        lex = shlex.shlex(line, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        words = list(lex)
    except ValueError:
        return False
    part: List[str] = []
    for w in words + [";"]:
        if w and set(w) <= set("|;&\n()"):
            if part and not _allowed(part):
                return False
            part = []
        else:
            part.append(w)
    return True


def note(what: str) -> None:
    with _lock:
        blocked.append(what)
        if RECORD:
            try:
                with open(RECORD, "a") as f:
                    f.write(what + "\n")
            except OSError:
                pass


def install() -> None:
    """Puts the gate in front of subprocess.Popen (run, check_output, call all go through it)."""
    global _installed
    if not ON or _installed:
        return
    _installed = True
    orig = subprocess.Popen.__init__

    def gated(self, args, *a, **kw):
        shell = kw.get("shell", False)
        argv = ["sh", "-c", args] if shell and isinstance(args, str) else (
            [args] if isinstance(args, (str, bytes)) else list(args))
        if threading.current_thread() is threading.main_thread():
            main_spawns.append((time.monotonic(), " ".join(str(x) for x in argv)[:120]))
            if os.environ.get("PLUNDERGEAR_DRYRUN_WHO") and os.environ["PLUNDERGEAR_DRYRUN_WHO"] in " ".join(map(str, argv)):
                import traceback                  # diagnosis: who starts this from the UI thread
                note("WHO " + " | ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}"
                                         for f in traceback.extract_stack()[-8:-2]))
        if not _allowed([str(x) for x in argv]):
            note("BLOCKED " + " ".join(shlex.quote(str(x)) for x in argv))
            args = [sys.executable, "-I", "-c", "pass"]
            kw["shell"] = False
            kw.pop("executable", None)
        return orig(self, args, *a, **kw)

    subprocess.Popen.__init__ = gated

    # downloads: small answers (APIs, news, lists) come, anything over BIG_DOWNLOAD is refused like a dead link
    import urllib.error
    import urllib.request
    real_urlopen = urllib.request.urlopen

    # tests: api.github.com is answered from this folder (it allows 60 requests an hour from one address - the tests
    # used up the user's own, 12-29); a question without a saved answer counts as no connection
    answers = os.environ.get("PLUNDERGEAR_GITHUB_ANSWERS")

    def urlopen(req, *a, **kw):
        asked = req.full_url if hasattr(req, "full_url") else str(req)
        if answers and asked.startswith("https://api.github.com/"):
            import io
            import re
            import urllib.response
            from email.message import Message
            name = re.sub(r"[^A-Za-z0-9.=-]", "_", asked[len("https://api.github.com/"):]) + ".json"
            try:
                with open(os.path.join(answers, name), "rb") as f:
                    return urllib.response.addinfourl(io.BytesIO(f.read()), Message(), asked, 200)
            except OSError:
                note(f"BLOCKED GitHub question without a saved answer: {name}")
                raise urllib.error.URLError("dry run: no saved answer") from None
        r = real_urlopen(req, *a, **kw)
        size = int(r.headers.get("Content-Length") or 0)
        if size > BIG_DOWNLOAD:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            r.close()
            note(f"BLOCKED download {size // 1_000_000} MB {url}")
            raise urllib.error.URLError("dry run: big download held back")
        return r
    urllib.request.urlopen = urlopen

    # other programs, links, folders: never opened (GIO starts them itself, past subprocess)
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gio, Gtk

        def held(what):
            def f(*a, **_kw):
                note(f"BLOCKED {what} " + " ".join(str(x) for x in a[:2] if isinstance(x, (str, list)))[:160])
                return True
            return f
        Gtk.show_uri_on_window = held("show_uri")
        Gtk.show_uri = held("show_uri")
        for cls in (Gio.AppInfo, Gio.DesktopAppInfo):
            for m in ("launch", "launch_uris", "launch_uris_as_manager", "launch_action", "launch_uris_async"):
                if hasattr(cls, m):
                    setattr(cls, m, held(f"launch {cls.__name__}.{m}"))
        Gio.AppInfo.launch_default_for_uri = held("launch_default_for_uri")
    except (ImportError, ValueError):
        pass
    os.environ["PLUNDERGEAR_DRYRUN"] = "1"           # programs we do start (sh -c ...) know it too


def fake_update_lines(job, argv: List[str]) -> List[str]:
    """Dry run of an update: the lines the real command would print for the packages of this part (the list
    fades them out as they come, user 12-09)."""
    if job.action != "update" or not job.names:
        return []
    if argv and argv[0] == "flatpak" and "update" in argv and "--appstream" not in argv:
        return [f"Updating app/{n}/x86_64/stable" for n in job.names.get("flatpak", [])] if "--user" not in argv else []
    if argv and argv[0] in ("yay", "paru"):
        names = job.names.get("aur", [])
    elif "pacman" in argv and any(a in ("-Syu", "-Su") for a in argv):
        names = job.names.get("pacman", [])
    else:
        return []
    return [f"({i}/{len(names)}) upgrading {n}" for i, n in enumerate(names, 1)]


# Fix it > System messages on a screen without errors (PLUNDERGEAR_FAKE_MESSAGES): one of each kind
FAKE_MESSAGES = [("kernel", "ata3.00: exception Emask 0x0 SAct 0x0 SErr 0x0 action 0x6 frozen"),
                 ("kernel", "amdgpu 0000:03:00.0: amdgpu: ring gfx_0.0.0 timeout, signaled seq=123"),
                 ("systemd", "Failed to start Bluetooth service."), ("kernel", "ACPI BIOS Error (bug): Could not resolve"),
                 ("kernel", "ACPI BIOS Error (bug): Failure creating named object"),
                 ("plasmashell", "qml: TypeError: Cannot read property"), ("someapp", "frobnicator went sideways")]

# Deck's Drive health card on a screen with healthy drives (PLUNDERGEAR_FAKE_DECK_EXTRA)
FAKE_DRIVES = [("Samsung SSD 990 PRO 2TB", True), ("ST2000DM008 Hard disk", False)]


def note_widget(what: str, *parts) -> None:
    """Deck's desktop widgets in a dry run (here: these words are no app text to translate)."""
    note({"put": "desktop widget: ", "off": "desktop widget off: ", "style": "desktop widget size: ",
          "move": "desktop widget moved: "}[what] + " ".join(str(p) for p in parts))
