# -*- coding: utf-8 -*-
#
# PlunderGear - setup app for Arch Linux + KDE Plasma
# (root helper taken over from PlunderHub, same author)
# Copyright (C) 2026 Ikraja
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
"""One password for a whole Cargo run (installs and removals).

paru, yay and makepkg ask for root once per pacman call - an AUR package with AUR
dependencies meant a password window for every one of them. Instead pkexec starts this
file once, as root ("serve"), and the helpers get a stand-in for sudo ("client") that
hands each call to it.

The root side only runs pacman - and the fixed actions in _ACTIONS, as
"plundergear-action NAME" - and only for processes PlunderGear itself started (checked
through the socket's peer pid). On its stdin it takes:

    cancel   SIGINT to every running command (pacman finishes the package it is on
             and stops cleanly)
    wait     answers IDLE once nothing is running any more
    cleanup  waits likewise, then deletes the package files downloaded since it
             started, and answers CLEANED
    EOF      waits for what's running, then exits - also when PlunderGear dies

Standard library only: it runs as `python3 -I`, as root.
"""

import glob
import json
import re
import os
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import List, Optional

_TOOLS = ("pacman",)
_TOOL_DIRS = ("/usr/bin", "/usr/sbin", "/bin", "/sbin")
# Interrupted whenever their client goes away. The others only on an
# explicit "cancel".
_ALWAYS_INTERRUPTIBLE = ("pacman",)
_ROOT_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C",
             "HOME": "/root", "TERM": "dumb"}
_SOCKET_ENV = "PLUNDERGEAR_ROOT_SOCKET"
ACTION = "plundergear-action"
ROOT_LAUNCHER = "/usr/lib/plundergear/plundergear-root"
# Fixed setup steps after an install. Each takes no arguments from the client: the
# server adds the uid of the user who started PlunderGear (pkexec's PKEXEC_UID), so
# none of them can be pointed at anyone or anything else.
_ACTIONS = ("docker-setup", "libvirt-setup", "enable-multilib", "max-map-count", "load-ntsync", "load-drivetemp", "nofile-limit",
            "lact-setup", "ufw-setup", "clean-pkg-cache", "vacuum-journal", "clean-coredumps", "install-mirrorlist",
            "snapper-setup", "snapper-restore", "snapper-include", "snapper-exclude", "snapper-tidy", "snapper-keep", "clean-old-backups", "clean-old-systems", "restart-service",
            "config-keep", "config-use-new", "config-merge", "stale-services", "restart-stale", "manjaro-mirrors", "holds-apply", "virtualbox-setup", "tweaks-apply", "firstaid-apply", "look-apply", "sources-apply", "sectors-apply", "grub-apply", "drives-apply")
# the only actions that take one word from the client - from a fixed list, or a snapshot number
_ACTION_ARGS = {"install-mirrorlist": ("arch", "endeavouros", "cachyos", "chaotic-aur", "rebornos", "arcolinux",
                                       "blackarch", "archlinuxcn", "artix"), "snapper-restore": "restore",
                "snapper-keep": "keep", "snapper-include": "mount", "snapper-exclude": "mount",
                "restart-service": "unit", "config-keep": "config", "config-use-new": "config", "config-merge": "config",
                "holds-apply": "plan", "tweaks-apply": "tweaksplan", "clean-pkg-cache": ("1", "2", "3", "5", "10"),
                "firstaid-apply": "firstaidplan", "look-apply": "lookplan", "sources-apply": "sourcesplan",
                "sectors-apply": "sectorsplan", "grub-apply": "grubplan",
                "drives-apply": "drivesplan"}


def _arg_ok(name: str, arg: str) -> bool:
    allowed = _ACTION_ARGS.get(name)
    if allowed == "number":
        return arg.isdigit() and 0 < int(arg) < 1_000_000
    if allowed == "restore":                            # "12" or "12,home:40,mnt_data:7" (0 = the system stays)
        return bool(re.fullmatch(r"\d{1,6}(,[a-z][a-z0-9_]{0,30}:\d{1,6}){0,8}", arg))
    if allowed == "keep":                               # how many snapshots stay
        return arg.isdigit() and 5 <= int(arg) <= 200
    if allowed == "mount":                              # a Btrfs mount point (checked again against findmnt)
        return bool(re.fullmatch(r"/[A-Za-z0-9._/-]{1,200}", arg)) and ".." not in arg
    if allowed == "unit":
        return bool(re.fullmatch(r"[A-Za-z0-9@._-]+\.(service|timer|socket|mount)", arg))
    if allowed == "firstaidplan":
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-firstaid-[0-9-]+\.json", arg))
    if allowed == "sourcesplan":                       # Updates > Mirrors > Manage
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-sources-[0-9-]+\.json", arg))
    if allowed == "lookplan":                          # Desktop > Look: the login screen plan
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-look-[0-9-]+\.json", arg))
    if allowed == "tweaksplan":                         # Tweaks: the plan file in the user's runtime dir
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-tweaks-[0-9-]+\.json", arg))
    if allowed == "sectorsplan":                        # Drives > bad sectors: scan / fix plan
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-sectors-[0-9-]+\.json", arg))
    if allowed == "drivesplan":                         # Drives > Tools / Settings: one small fix
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-drives-[0-9-]+\.json", arg))
    if allowed == "grubplan":                           # System > GRUB: read / change / put back the menu
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-grub-[0-9-]+\.json", arg))
    if allowed == "plan":                               # Holds: the plan file in the user's runtime dir
        return bool(re.fullmatch(r"/run/user/\d+/plundergear-holds-[0-9-]+\.json", arg))
    if allowed == "config":
        return bool(re.fullmatch(r"/etc/[A-Za-z0-9@._/+-]+\.(pacnew|pacsave)", arg)) and "/../" not in arg \
            and not arg.count("/.")
    return bool(allowed) and arg in allowed
_MIRRORLISTS = {"endeavouros": "/etc/pacman.d/endeavouros-mirrorlist", "cachyos": "/etc/pacman.d/cachyos-mirrorlist",
                "chaotic-aur": "/etc/pacman.d/chaotic-mirrorlist", "rebornos": "/etc/pacman.d/rebornos-mirrorlist",
                "arcolinux": "/etc/pacman.d/arcolinux-mirrorlist", "blackarch": "/etc/pacman.d/blackarch-mirrorlist",
                "archlinuxcn": "/etc/pacman.d/archlinuxcn-mirrorlist"}
# CachyOS' CPU-level lists: the same servers, another folder ($arch -> x86_64_v3 ...)
# (cachyos-rate-mirrors does the same: copy + sed 's|/$arch/|/$arch_v3/|')
_CACHYOS_COPIES = {"/etc/pacman.d/cachyos-v3-mirrorlist": "$arch_v3", "/etc/pacman.d/cachyos-v4-mirrorlist": "$arch_v4"}


def _os_words() -> List[str]:
    vals = {}
    try:
        for line in open("/etc/os-release"):
            k, _, v = line.strip().partition("=")
            vals[k] = v.strip('"')
    except OSError:
        pass
    return (vals.get("ID", "") + " " + vals.get("ID_LIKE", "")).lower().split()


def _mirror_target(repo: str) -> str:
    """Which file a ranked list of this kind goes to - "" when it must not go anywhere here
    (Manjaro's and Artix's /etc/pacman.d/mirrorlist hold their own servers, never Arch's)."""
    words = _os_words()
    if repo == "arch":
        if os.path.exists("/etc/pacman.d/mirrorlist-arch"):          # Artix: Arch's repos have their own list
            return "/etc/pacman.d/mirrorlist-arch"
        return "" if ("manjaro" in words or "artix" in words) else "/etc/pacman.d/mirrorlist"
    if repo == "artix":
        return "/etc/pacman.d/mirrorlist" if "artix" in words else ""
    return _MIRRORLISTS.get(repo, "")
# Where each package manager keeps what it downloads.
_CACHE_ROOTS = ()


# --- root side -----------------------------------------------------------------

def _cache_dirs() -> List[str]:
    dirs = [d for d in _CACHE_ROOTS if os.path.isdir(d)]
    if os.path.exists("/usr/bin/pacman-conf"):
        try:
            out = subprocess.run(["/usr/bin/pacman-conf", "CacheDir"], capture_output=True, text=True,
                                 timeout=10, env=_ROOT_ENV).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        dirs += [d.strip() for d in out.splitlines() if d.strip()] or ["/var/cache/pacman/pkg/"]
    return dirs


def _is_package_file(name: str) -> bool:
    return ".pkg.tar" in name or name.endswith(".part")


def _listing(dirs: List[str]) -> set:
    """Package files (and pacman's download-* directories) under dirs."""
    found = set()
    for top in dirs:
        for root, subdirs, files in os.walk(top):
            for d in subdirs:
                if d.startswith("download-"):
                    found.add(os.path.join(root, d))
            found.update(os.path.join(root, f) for f in files if _is_package_file(f))
            subdirs[:] = [d for d in subdirs if not d.startswith("download-")]
    return found


def _resolve_tool(name: str) -> Optional[str]:
    """The tool's real path, for a bare name or for an absolute path
    in one of the system's own directories (makepkg asks for
    /usr/bin/pacman)."""
    if "/" in name:
        directory, base = os.path.split(name)
        if directory not in _TOOL_DIRS or base not in _TOOLS:
            return None
        candidates = [name]
    elif name in _TOOLS:
        candidates = [os.path.join(d, name) for d in _TOOL_DIRS]
    else:
        return None
    return next((c for c in candidates if os.path.isfile(c) and os.access(c, os.X_OK)), None)


# pacman options that point root at other files - never asked for by yay, paru or makepkg (yay names the
# system's own pacman.conf); with them a client could have root write or read anywhere
_PACMAN_PATH_OPTS = ("--root", "--dbpath", "--hookdir", "--logfile", "--gpgdir", "--sysroot", "--cachedir", "-r", "-b")
_PACMAN_SYSTEM_PATHS = {"--config": ("/etc/pacman.conf",), "--dbpath": ("/var/lib/pacman",),
                        "--cachedir": ("/var/cache/pacman/pkg",), "--root": ("/",),
                        "--gpgdir": ("/etc/pacman.d/gnupg",), "--hookdir": ("/etc/pacman.d/hooks",)}


def _pacman_args_ok(args: List[str]) -> bool:
    for i, a in enumerate(args):
        opt = a.split("=", 1)[0]
        # (short options cluster: -Sb x = -S --dbpath x; no operation has an r or b of its own)
        if opt in _PACMAN_SYSTEM_PATHS:              # spelled out, but the system's own: fine
            val = a.split("=", 1)[1] if "=" in a else (args[i + 1] if i + 1 < len(args) else "")
            if os.path.realpath(val) not in _PACMAN_SYSTEM_PATHS[opt]:
                return False
            continue
        if opt in _PACMAN_PATH_OPTS or (a.startswith("-") and not a.startswith("--") and any(c in a[1:] for c in "rb")):
            return False
    return True


def _parent_pid(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/stat") as f:
            # The command name may contain spaces and parentheses - the
            # fields after it don't.
            return int(f.read().rpartition(")")[2].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def _descends_from(pid: int, ancestor: int) -> bool:
    for _ in range(64):
        if pid == ancestor:
            return True
        if pid <= 1:
            return False
        pid = _parent_pid(pid)
    return False


class _Server:
    def __init__(self, sock_path: str, uid: int):
        self.uid = uid
        # pkexec execs this file rather than forking, so the parent is
        # PlunderGear itself.
        self.owner = os.getppid()
        self.procs = set()
        self.lock = threading.Lock()
        self.idle = threading.Condition(self.lock)
        self.cache_dirs = _cache_dirs()
        self.cache_before = _listing(self.cache_dirs)

        parent = os.lstat(os.path.dirname(sock_path))
        if (not os.path.isdir(os.path.dirname(sock_path)) or os.path.islink(os.path.dirname(sock_path))
                or parent.st_uid != uid or parent.st_mode & 0o077):
            raise SystemExit("PlunderGear root helper: unsafe socket directory")
        self.sock_path = sock_path
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_umask = os.umask(0o177)
        try:
            self.server.bind(sock_path)
        finally:
            os.umask(old_umask)
        # never follow a symlink swapped into the user's own directory
        os.chown(sock_path, uid, -1, follow_symlinks=False)
        self.server.listen(8)

    def interrupt(self, only_safe: bool = False):
        with self.lock:
            for proc in self.procs:
                if only_safe and proc.tool not in _ALWAYS_INTERRUPTIBLE:
                    continue
                if proc.tool not in _TOOLS:
                    continue            # an own action (partitions, snapshots, boot files): never cut halfway
                # Only the tool itself: pacman's hooks and install
                # scriptlets (mkinitcpio, ldconfig...) must never be cut
                # short.
                try:
                    proc.send_signal(signal.SIGINT)
                except OSError:
                    pass

    def wait_idle(self):
        with self.lock:
            while self.procs:
                self.idle.wait()

    def cleanup(self):
        self.wait_idle()
        for path in sorted(_listing(self.cache_dirs) - self.cache_before):
            name = os.path.basename(path)
            try:
                if os.path.islink(path):
                    continue
                if os.path.isdir(path) and name.startswith("download-"):
                    shutil.rmtree(path, ignore_errors=True)
                elif os.path.isfile(path) and _is_package_file(name):
                    os.unlink(path)
            except OSError:
                pass

    def accept_loop(self):
        while True:
            try:
                conn, _addr = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()

    def handle(self, conn: socket.socket):
        with conn:
            cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            pid, uid, _gid = struct.unpack("3i", cred)
            if uid != self.uid or not _descends_from(pid, self.owner):
                return
            try:
                msg, fds, _flags, _addr = socket.recv_fds(conn, 65536, 3)
            except OSError:
                return
            try:
                if len(fds) != 3:
                    return
                try:
                    argv = json.loads(msg.decode())["argv"]
                except (ValueError, KeyError, TypeError, UnicodeDecodeError):
                    argv = None
                ok = isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)
                if ok and argv[0] == ACTION:
                    # this same file, as root, doing one of its own fixes
                    ok = (len(argv) == 2 and argv[1] in _ACTIONS and argv[1] not in _ACTION_ARGS) or (
                        len(argv) == 3 and _arg_ok(argv[1], argv[2]))
                    tool = sys.executable if ok else None
                    argv = ([ACTION, "-I", os.path.abspath(__file__), "action", argv[1], str(self.uid)] + argv[2:]
                            if ok else argv)
                else:
                    tool = _resolve_tool(argv[0]) if ok and _pacman_args_ok(argv[1:]) else None
                if tool is None:
                    os.write(fds[2], b"PlunderGear: only pacman can run as root here\n")
                    conn.sendall(b"1\n")
                    return
                stdbuf = next((p for p in ("/usr/bin/stdbuf", "/bin/stdbuf") if os.path.exists(p)), None)
                with self.lock:
                    proc = subprocess.Popen(([stdbuf, "-oL", "-eL"] if stdbuf else []) + [tool] + argv[1:],
                                            stdin=fds[0], stdout=fds[1], stderr=fds[2],
                                            env=_ROOT_ENV, cwd="/", start_new_session=True)
                    proc.tool = os.path.basename(tool)
                    self.procs.add(proc)
            except OSError as e:
                try:
                    os.write(fds[2], f"PlunderGear: {e}\n".encode())
                    conn.sendall(b"1\n")
                except OSError:
                    pass
                return
            finally:
                for fd in fds:
                    os.close(fd)

            def watch():
                # The client going away (killed on Cancel) interrupts its pacman.
                try:
                    conn.recv(1)
                except OSError:
                    pass
                if proc.poll() is None and proc.tool in _ALWAYS_INTERRUPTIBLE:
                    try:
                        proc.send_signal(signal.SIGINT)
                    except OSError:
                        pass
            threading.Thread(target=watch, daemon=True).start()
            code = proc.wait()
            with self.lock:
                self.procs.discard(proc)
                self.idle.notify_all()
            try:
                conn.sendall(f"{code}\n".encode())
            except OSError:
                pass


def serve(sock_path: str) -> int:
    if os.geteuid() != 0 or "PKEXEC_UID" not in os.environ:
        return 2
    server = _Server(sock_path, int(os.environ["PKEXEC_UID"]))
    threading.Thread(target=server.accept_loop, daemon=True).start()
    print("READY", flush=True)
    try:
        for line in sys.stdin:
            command = line.strip()
            if command == "cancel":
                server.interrupt()
            elif command == "wait":
                server.wait_idle()
                print("IDLE", flush=True)
            elif command == "cleanup":
                server.cleanup()
                print("CLEANED", flush=True)
    finally:
        server.interrupt(only_safe=True)
        server.wait_idle()
        try:
            os.unlink(sock_path)
        except OSError:
            pass
    return 0


# --- the fixed setup steps, run as root ------------------------------------------

def _run(argv: List[str]) -> int:
    exe = next((os.path.join(d, argv[0]) for d in _TOOL_DIRS if os.path.isfile(os.path.join(d, argv[0]))), None)
    if exe is None:
        print(f"{argv[0]} not found", flush=True)
        return 1
    print("$ " + " ".join(argv), flush=True)
    return subprocess.run([exe] + argv[1:], env=_ROOT_ENV).returncode


def _write(path: str, text: str):
    if path.startswith(("/proc/", "/sys/")):   # a kernel value, not a file: no new file can be made beside it
        with open(path, "w") as f:
            f.write(text)
        print(f"set {path}", flush=True)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".plundergear-new"
    with open(tmp, "w") as f:                  # whole or not at all (a power cut left half a file)
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
    except OSError:
        os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    print(f"wrote {path}", flush=True)


def _enable_multilib() -> int:
    """Uncomments the [multilib] section of /etc/pacman.conf (the old file is kept beside it
    as pacman.conf.plundergear-bak). Taken over from PlunderHub."""
    path = "/etc/pacman.conf"
    with open(path) as f:
        lines = f.read().split("\n")
    out, inside, changed = [], False, False
    for line in lines:
        bare = line.strip()
        if bare in ("#[multilib]", "# [multilib]"):
            inside, changed = True, True
            out.append("[multilib]")
            continue
        if inside:
            if bare.startswith("#") and "=" in bare and not bare.lstrip("# ").startswith("["):
                out.append(bare.lstrip("# "))
                continue
            inside = False
        out.append(line)
    if not changed:
        print("[multilib] is already on, or not in pacman.conf", flush=True)
        return 0
    shutil.copy2(path, path + ".plundergear-bak")
    _write(path, "\n".join(out))
    return 0


def _sources_root():
    """sources_root.py next to this file: package sources and the user's pick of servers."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "plundergear_sources_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources_root.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                     # dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod


def _install_mirrorlist(repo: str, uid: int) -> int:
    """The list the user side ranked (rate-mirrors runs as the user) into /etc/pacman.d - only
    "Server = https://..." lines and comments are taken; the old list stays as <file>-backup."""
    target = _mirror_target(repo)
    if not target:
        print(f"no {repo} mirror list belongs here", flush=True)
        return 1
    src = f"/run/user/{uid}/plundergear-mirrorlist-{repo}"
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
        st = os.fstat(fd)
        with os.fdopen(fd, "rb") as f:
            data = f.read(1_000_000).decode("utf-8", "replace")
    except OSError as e:
        print(f"no ranked list: {e}", flush=True)
        return 1
    if st.st_uid != uid or not os.path.exists(target):
        print("not the user's list, or no such mirror list here", flush=True)
        return 1
    lines = [l for l in data.splitlines() if l.startswith("#") or not l.strip()
             or re.fullmatch(r"Server\s*=\s*https://[A-Za-z0-9._~:/?#\[\]@!&'()*+,;=%$-]+", l.strip())]
    if not any(l.startswith("Server") for l in lines):
        print("the ranked list has no mirrors - the old one stays", flush=True)
        return 1
    lines = _sources_root().keep_choice(target, lines)          # only the servers the user picked, if they did
    _backup(target)          # the old list is kept (the newest three copies)
    _write(target, "\n".join(lines) + "\n")
    os.chmod(target, 0o644)
    if repo == "cachyos":
        for copy, part in _CACHYOS_COPIES.items():
            if os.path.exists(copy):
                _backup(copy)
                _write(copy, "\n".join(l.replace("/$arch/", f"/{part}/") for l in lines) + "\n")
                os.chmod(copy, 0o644)
    return 0


def _backup(target: str):
    """<file>-backup-<time>; the newest three copies are kept (a plain <file>-backup counts as one)."""
    shutil.copy2(target, f"{target}-backup-{time.strftime('%Y%m%d-%H%M%S')}")
    d, base = os.path.split(target)
    copies = sorted((os.path.join(d, f) for f in os.listdir(d) if f.startswith(base + "-backup")),
                    key=os.path.getmtime, reverse=True)
    for extra in copies[3:]:
        os.unlink(extra)
        print(f"removed old copy {extra}", flush=True)


def _snapper_value(conf: str, key: str) -> str:
    try:
        for line in open(f"/etc/snapper/configs/{conf}"):
            m = re.match(rf'\s*{key}\s*=\s*"?([^"\n]*)"?', line)
            if m:
                return m.group(1)
    except OSError:
        pass
    return ""


def _snapper_count(conf: str) -> int:
    """How many snapshots the config has (0 = "current" not counted)."""
    try:
        out = subprocess.run(["/usr/bin/snapper", "--no-dbus", "--csvout", "-c", conf, "list", "--columns", "number"],
                             capture_output=True, text=True, env=_ROOT_ENV, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    return sum(1 for x in out.split() if x.isdigit() and int(x) > 0)


def _snapper_setup(user: str) -> int:
    """Snapshots of / with Snapper: the config (if none yet), the user may list / take / delete
    them, no hourly ones (only before + after every pacman run, via snap-pac, and on request),
    old ones cleaned up by the timer; with GRUB the snapshots go into the boot menu."""
    ours = not os.path.exists("/etc/snapper/configs/root")
    if ours:
        rc = _run(["snapper", "--no-dbus", "-c", "root", "create-config", "/"])
        if rc:
            return rc
        rc = _run(["snapper", "--no-dbus", "-c", "root", "set-config", f"ALLOW_USERS={user}", "SYNC_ACL=yes",
                   "TIMELINE_CREATE=no", "NUMBER_LIMIT=50", "NUMBER_LIMIT_IMPORTANT=10"])
    else:
        # a config the distro (CachyOS) or the user made: only the user is added to who may use it -
        # its own limits / timeline stay as they are
        users = _snapper_value("root", "ALLOW_USERS").split()
        rc = 0 if user in users else _run(["snapper", "--no-dbus", "-c", "root", "set-config",
                                            f"ALLOW_USERS={' '.join(users + [user])}", "SYNC_ACL=yes"])
    if rc:
        return rc
    _run(["systemctl", "try-restart", "snapperd.service"])     # a running one reads the new settings
    _run(["systemctl", "enable", "--now", "snapper-cleanup.timer"])
    if os.path.exists("/boot/grub/grub.cfg") and os.path.exists("/usr/lib/systemd/system/grub-btrfsd.service"):
        _run(["systemctl", "enable", "--now", "grub-btrfsd.service"])
    if os.path.exists("/usr/lib/systemd/system/limine-snapper-sync.service"):
        _run(["systemctl", "enable", "--now", "limine-snapper-sync.service"])
    if not ours and _snapper_count("root") > 0:
        return 0                     # they already have snapshots - no "first" one needed
    rc = _run(["snapper", "--no-dbus", "-c", "root", "create", "-d", "PlunderGear: first snapshot"])
    if os.path.exists("/boot/grub/grub.cfg") and os.path.exists("/etc/grub.d/41_snapshots-btrfs"):
        _run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"])
    return rc


def _fstab_root_subvol() -> str:
    """The subvolume fstab mounts at / (EndeavourOS: "@")."""
    try:
        for line in open("/etc/fstab"):
            parts = line.split()
            if len(parts) >= 4 and not parts[0].startswith("#") and parts[1] == "/" and parts[2] == "btrfs":
                for opt in parts[3].split(","):
                    if opt.startswith("subvol="):
                        return opt.split("=", 1)[1].strip("/")
    except OSError:
        pass
    return ""


def _btrfs_device() -> str:
    """The Btrfs device the system lives on (also when booted from a snapshot, where / is an overlay)."""
    for target in ("/", "/home", "/var/log", "/var/cache"):
        out = subprocess.run(["/usr/bin/findmnt", "-no", "SOURCE,FSTYPE", target], capture_output=True, text=True,
                             env=_ROOT_ENV).stdout.split()
        if len(out) >= 2 and out[1] == "btrfs":
            return out[0].split("[", 1)[0]
    return ""


# ---- more parts in the snapshots: /home and other Btrfs places, each a Snapper config of its own
_NOT_PARTS = ("/", "/var/cache", "/var/log", "/var/tmp", "/tmp", "/swap", "/var/lib/machines",
              "/var/lib/portables", "/var/lib/docker", "/var/lib/libvirt/images")


def snapper_configs() -> dict:
    """{config name: the folder it covers} from /etc/snapper/configs."""
    out = {}
    d = "/etc/snapper/configs"
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        try:
            m = re.search(r'^SUBVOLUME="([^"]*)"', open(os.path.join(d, n)).read(), re.M)
        except OSError:
            continue
        if m:
            out[n] = m.group(1)
    return out


def btrfs_parts() -> list:
    """Btrfs mount points that can be a part of the snapshots (the system itself, caches, logs, swap... not)."""
    out = subprocess.run(["/usr/bin/findmnt", "-rn", "-t", "btrfs", "-o", "TARGET"], capture_output=True, text=True,
                         env=_ROOT_ENV).stdout.split()
    seen = []
    for t in out:
        t = t.replace("\\x20", " ")
        if t in _NOT_PARTS or "/.snapshots" in t or t.startswith(("/run/", "/proc", "/sys", "/media/")) or t in seen:
            continue
        seen.append(t)
    return seen


def part_name(path: str) -> str:
    """/home -> home, /mnt/Data Disk -> mnt_data_disk (a Snapper config name)."""
    return re.sub(r"[^a-z0-9]+", "_", path.strip("/").lower()).strip("_")[:30] or "part"


def _snapper_include(path: str, user: str) -> int:
    if path not in btrfs_parts():
        print(f"{path} isn't a Btrfs place that can be in the snapshots", flush=True)
        return 1
    if path in snapper_configs().values():
        return 0
    name = part_name(path)
    if not name[0].isalpha():
        name = "p_" + name
    rc = _run(["snapper", "--no-dbus", "-c", name, "create-config", path])
    if rc:
        return rc
    limit = "50"
    try:
        m = re.search(r'^NUMBER_LIMIT="([^"]*)"', open("/etc/snapper/configs/root").read(), re.M)
        limit = m.group(1) if m else limit
    except OSError:
        pass
    rc = _run(["snapper", "--no-dbus", "-c", name, "set-config", f"ALLOW_USERS={user}", "SYNC_ACL=yes",
               "TIMELINE_CREATE=no", f"NUMBER_LIMIT={limit}", "NUMBER_LIMIT_IMPORTANT=10"])
    _run(["systemctl", "try-restart", "snapperd.service"])
    return rc


def snapper_tidy() -> int:
    """Snapper keeps the empty folder of the newest deleted snapshot so its number is never given again; the
    user wants numbers to go on from the newest snapshot left (all deleted -> #1). Empty number folders above
    the newest snapshot of each config go (never a folder with anything in it)."""
    for name, sub in snapper_configs().items():
        base = os.path.join(sub, ".snapshots")
        out = subprocess.run(["/usr/bin/snapper", "--no-dbus", "--csvout", "-c", name, "list", "--columns", "number"],
                             capture_output=True, text=True, env=_ROOT_ENV).stdout.split()
        have = [int(x) for x in out if x.isdigit()]
        top = max(have or [0])
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for d in names:
            p = os.path.join(base, d)
            if d.isdigit() and int(d) > top and os.path.isdir(p) and not os.path.islink(p) and not os.listdir(p):
                os.rmdir(p)
                print(f"freed number {d} ({sub})", flush=True)
    _run(["systemctl", "try-restart", "snapperd.service"])
    return 0


def _snapper_keep(n: str) -> int:
    """At most n snapshots stay, in every config; the extra ones go right away. Snapper lets only root change a
    config: asked as the user it said "No permissions" and the number was never changed (VM 01-01)."""
    rc = 0
    for name in snapper_configs():
        rc = _run(["snapper", "--no-dbus", "-c", name, "set-config", f"NUMBER_LIMIT={n}",
                   f"NUMBER_LIMIT_IMPORTANT={min(10, int(n))}"]) or rc
        rc = _run(["snapper", "--no-dbus", "-c", name, "cleanup", "number"]) or rc
    _run(["systemctl", "try-restart", "snapperd.service"])
    return rc


def _snapper_exclude(path: str) -> int:
    """That place leaves the snapshots: its Snapper config and ITS snapshots go (the files themselves stay)."""
    names = [n for n, sub in snapper_configs().items() if sub == path and n != "root"]
    if not names:
        return 0
    rc = 0
    for n in names:
        rc = rc or _run(["snapper", "--no-dbus", "-c", n, "delete-config"])
    _run(["systemctl", "try-restart", "snapperd.service"])
    return rc


def _snapper_restore(arg: str) -> int:
    """'12' = the system back to #12; '12,home:40' = and /home back to its #40; '0,home:40' = only /home.
    Every part gets a snapshot of now first (so each step can be undone)."""
    snapper_tidy()                       # numbers of deleted snapshots free again (the "now" ones go on from the newest)
    first, *rest = arg.split(",")
    confs = snapper_configs()
    items = []
    for item in rest:
        name, num = item.split(":")
        if name == "root" or name not in confs:
            print(f"no snapshot part {name}", flush=True)
            return 1
        items.append((name, num))
    # "now" first, of every part that changes - one moment (userdata), so the list shows it as one line
    # and Restore on it undoes this; the system's is taken even when only a part goes back
    mark = ["--userdata", "plundergear=before-" + time.strftime("%Y%m%d%H%M%S")]
    if not _booted_from_snapshot():
        desc = (f"Before going back to #{first}" if first != "0" else
                "Before restoring " + ", ".join("the home folder" if confs[n] == "/home" else confs[n] for n, _ in items))
        rc = _run(["snapper", "--no-dbus", "-c", "root", "create", "-d", desc] + (mark if items else []))
        if rc:
            return rc
        for name, num in items:
            rc = _run(["snapper", "--no-dbus", "-c", name, "create", "-d", desc] + mark)
            if rc:
                return rc
    for name, num in items:
        rc = _run(["snapper", "--no-dbus", "-c", name, "undochange", f"{num}..0"])
        if rc:
            return rc
        print(f"{confs[name]} is back to #{num}", flush=True)
    rc = 0 if first == "0" else _snapper_restore_system(first)
    # the running snapperd keeps its own list: our --no-dbus "Before going back" snapshots show up only after it
    _run(["systemctl", "try-restart", "snapperd.service"])
    return rc


def _drop_restored_lock(root: str):
    """snap-pac takes its snapshots while pacman works: pacman's lock is in them, and after going back every update
    said "unable to lock database". The lock that came back goes (never one of a pacman working now)."""
    lock = os.path.join(root, "var/lib/pacman/db.lck")
    if not os.path.exists(lock) or (root == "/" and
                                    subprocess.run(["/usr/bin/pgrep", "-x", "pacman"], capture_output=True).returncode == 0):
        return
    os.unlink(lock)
    print("removed the package database lock the snapshot was taken with", flush=True)


def _snapper_restore_system(number: str) -> int:
    """Back to snapshot <number>. On the running system: every file it changed since then is put back
    (snapper undochange) - a snapshot of now is taken first. Booted FROM a snapshot (the system would
    not start): the root subvolume is replaced by a copy of the snapshot, the old one is kept beside it
    as <subvol>-before-restore-<time>, and the snapshot list moves over. A restart finishes both."""
    if not os.path.isdir(f"/.snapshots/{number}") and not _booted_from_snapshot():
        print(f"no snapshot #{number}", flush=True)
        return 1
    if not _booted_from_snapshot():               # its "now" snapshot was taken by _snapper_restore
        noted = _old_systems()
        rc = _run(["snapper", "--no-dbus", "-c", "root", "undochange", f"{number}..0"])
        _drop_restored_lock("/")
        _note_old_systems(noted)            # the list went back to the snapshot's too
        return rc or _boot_files_follow()
    sub, dev = _fstab_root_subvol(), _btrfs_device()
    if not sub or not dev:
        print("can't find the root subvolume or its drive", flush=True)
        return 1
    top = tempfile.mkdtemp(prefix="plundergear-top-")
    rc = _run(["mount", "-o", "subvolid=5", dev, top])
    if rc:
        return rc
    try:
        src = os.path.join(top, sub, ".snapshots", number, "snapshot")
        if not os.path.isdir(src):
            print(f"no snapshot #{number} on {dev}", flush=True)
            return 1
        old = f"{sub}-before-restore-{time.strftime('%Y%m%d-%H%M%S')}"
        os.rename(os.path.join(top, sub), os.path.join(top, old))
        rc = _run(["btrfs", "subvolume", "snapshot", os.path.join(top, old, ".snapshots", number, "snapshot"),
                   os.path.join(top, sub)])
        if rc:
            os.rename(os.path.join(top, old), os.path.join(top, sub))       # undo: nothing changed
            return rc
        # the snapshot list (a subvolume of its own inside the old root) moves into the new root
        inner = os.path.join(top, sub, ".snapshots")
        if os.path.isdir(inner) and not os.listdir(inner):
            os.rmdir(inner)
        os.rename(os.path.join(top, old, ".snapshots"), inner)
        _drop_restored_lock(os.path.join(top, sub))
        # noted in the system that starts next: this one's own /var is the snapshot's, gone at the restart
        _note_old_systems(_old_systems(os.path.join(top, old)) + [old], os.path.join(top, sub))
        print(f"restored #{number}; the system before it is kept as {old}", flush=True)
        return 0
    finally:
        _run(["umount", top])
        try:
            os.rmdir(top)
        except OSError:
            pass


def _boot_files_follow() -> int:
    """/boot outside the snapshot (CachyOS + Limine, systemd-boot: the kernel sits on the FAT boot partition):
    after going back the kernel there is the NEW one while the system has the OLD one's modules - it would
    not start. The kernels and start-up files are made again from what the system has now."""
    try:
        same = os.stat("/boot").st_dev == os.stat("/").st_dev
    except OSError:
        same = True
    if same:
        return 0                                    # /boot is in the snapshot (EndeavourOS + GRUB): nothing to do
    print("the boot files are outside the snapshot - making them again for the restored system", flush=True)
    if os.path.exists("/usr/bin/limine-mkinitcpio"):            # CachyOS + Limine (also updates the menu)
        return _run(["limine-mkinitcpio"])
    if os.path.exists("/usr/bin/reinstall-kernels"):            # EndeavourOS + systemd-boot (dracut)
        return _run(["reinstall-kernels"])
    rc = 0
    if os.path.exists("/usr/bin/mkinitcpio"):
        for d in glob.glob("/usr/lib/modules/*/"):
            try:
                base = open(os.path.join(d, "pkgbase")).read().strip()
            except OSError:
                continue
            if re.fullmatch(r"[a-z0-9._+-]+", base) and os.path.isfile(os.path.join(d, "vmlinuz")):
                shutil.copyfile(os.path.join(d, "vmlinuz"), f"/boot/vmlinuz-{base}")
                print(f"/boot/vmlinuz-{base} from {d}", flush=True)
        rc = _run(["mkinitcpio", "-P"])
    elif os.path.exists("/usr/bin/dracut-rebuild"):
        rc = _run(["dracut-rebuild"])
    if os.path.exists("/boot/grub/grub.cfg"):
        rc = rc or _run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"])
    return rc


_OLD_SYSTEMS = "/var/lib/plundergear/old-systems"


def _old_systems(root: str = "/") -> List[str]:
    try:
        with open(os.path.join(root, _OLD_SYSTEMS.lstrip("/"))) as f:
            return [line.strip() for line in f if line.strip()]
    except OSError:
        return []


def _note_old_systems(names: List[str], root: str = "/"):
    """Adds the names to the list of systems put aside that the system in root keeps."""
    have = _old_systems(root)
    new = [n for n in dict.fromkeys(names) if n not in have]
    if not new:
        return
    path = os.path.join(root, _OLD_SYSTEMS.lstrip("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write("".join(n + "\n" for n in new))


def _clean_old_systems() -> int:
    """Deletes the root subvolumes Restore put aside (only names it noted, only *-before-restore-*)."""
    try:
        names = [l.strip() for l in open(_OLD_SYSTEMS) if l.strip()]
    except OSError:
        return 0
    dev = _btrfs_device()
    if not dev:
        return 1
    top = tempfile.mkdtemp(prefix="plundergear-top-")
    rc = _run(["mount", "-o", "subvolid=5", dev, top])
    if rc:
        return rc
    left = []
    try:
        for n in names:
            if "/" in n or "-before-restore-" not in n or not os.path.isdir(os.path.join(top, n)):
                continue
            if _run(["btrfs", "subvolume", "delete", "-R", os.path.join(top, n)]):
                left.append(n)
    finally:
        _run(["umount", top])
        os.rmdir(top)
    _write(_OLD_SYSTEMS, "".join(n + "\n" for n in left))
    return 1 if left else 0


def _booted_from_snapshot() -> bool:
    try:
        return "/.snapshots/" in open("/proc/cmdline").read()
    except OSError:
        return False


# services never restarted for "it uses old files": the login screen (ends the session), D-Bus and logind
# (take the whole desktop with them) - checkservices' way, a restart at the next boot does it
_STALE_NEVER = re.compile(r"(sddm|plasmalogin|gdm|lightdm|lxdm|ly|greetd|dbus|dbus-broker|systemd-logind|"
                          r"display-manager|user@\d+|getty@.*|serial-getty@.*)\.service")


def stale_services() -> List[str]:
    """Running system services with a program or library file the update replaced (still mapped, now
    '(deleted)' in /proc/<pid>/maps) - archlinux-contrib's checkservices looks at the same."""
    out = subprocess.run(["/usr/bin/systemctl", "list-units", "--type=service", "--state=running", "--no-legend",
                          "--plain"], capture_output=True, text=True, env=_ROOT_ENV).stdout
    found = []
    for line in out.splitlines():
        unit = (line.split() or [""])[0]
        if not unit.endswith(".service") or _STALE_NEVER.fullmatch(unit):
            continue
        cg = subprocess.run(["/usr/bin/systemctl", "show", "-P", "ControlGroup", unit], capture_output=True,
                            text=True, env=_ROOT_ENV).stdout.strip()
        try:
            pids = open(f"/sys/fs/cgroup{cg}/cgroup.procs").read().split() if cg else []
        except OSError:
            pids = []
        for pid in pids:
            try:
                maps = open(f"/proc/{pid}/maps").read()
            except OSError:
                continue
            if any(l.endswith(" (deleted)") and (" /usr/" in l or " /lib" in l) for l in maps.splitlines()):
                found.append(unit)
                break
    return found


def _own_plan(path: str, uid: str) -> bool:
    """A plan file (what the user side asks root to do) only from that user's own runtime folder: a regular
    file of theirs, not a link - for every *-apply action at one place, before its module reads it."""
    if not path.startswith(f"/run/user/{int(uid)}/") or "/../" in path:
        return False
    try:
        st = os.lstat(path)
        folder = os.lstat(os.path.dirname(path))
    except OSError:
        return False
    import stat as _stat
    return (_stat.S_ISREG(st.st_mode) and st.st_uid == int(uid) and st.st_nlink == 1
            and _stat.S_ISDIR(folder.st_mode) and folder.st_uid == int(uid))


def run_action(name: str, uid: str, arg: str = "") -> int:
    if os.geteuid() != 0 or name not in _ACTIONS or not uid.isdigit():
        return 2
    if (arg or name in _ACTION_ARGS) and not _arg_ok(name, arg):
        return 2
    if _ACTION_ARGS.get(name) in ("plan", "tweaksplan", "firstaidplan", "lookplan", "sourcesplan", "sectorsplan", "grubplan", "drivesplan") and not _own_plan(arg, uid):
        return 2
    import pwd
    try:
        user = pwd.getpwuid(int(uid)).pw_name
    except KeyError:
        return 2
    if name == "sources-apply":
        return _sources_root().main(arg, uid)
    if name == "firstaid-apply":
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "plundergear_firstaid_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "firstaid_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(arg, uid)
    if name == "look-apply":
        # the login screen: look_root.py next to this file - fixed files only, the plan says on or off
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "plundergear_look_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "look_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(arg, uid)
    if name == "tweaks-apply":
        # system tweaks: tweaks_root.py next to this file - only its own fixed steps, the plan names ids only
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "plundergear_tweaks_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tweaks_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(arg, uid)
    if name == "sectors-apply":
        # bad sectors: sectors_root.py next to this file finds / fixes them (its own checks of the drive)
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "plundergear_sectors_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sectors_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(arg, uid)
    if name == "drives-apply":
        # Drives > Tools / Settings: drives_root.py next to this file (each fix checks again what it touches)
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "plundergear_drives_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "drives_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(arg, uid)
    if name == "grub-apply":
        # System > GRUB: grub_root.py next to this file (the menu checked before it takes the old one's place)
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "plundergear_grub_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "grub_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(arg, uid)
    if name == "holds-apply":
        # drive changes: holds_root.py next to this file checks and runs the plan
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "plundergear_holds_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "holds_root.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(arg, uid)
    if name == "docker-setup":
        # the service starts on first use (socket); the user may use docker without sudo
        # (takes effect at the next login)
        return _run(["systemctl", "enable", "--now", "docker.socket"]) or _run(["usermod", "-aG", "docker", user])
    if name == "libvirt-setup":
        return _run(["systemctl", "enable", "--now", "libvirtd.socket"]) or _run(["usermod", "-aG", "libvirt", user])
    if name == "enable-multilib":
        return _enable_multilib()
    if name == "max-map-count":
        # SteamOS's value - what games built for the Steam Deck expect
        _write("/etc/sysctl.d/80-plundergear-gaming.conf", "vm.max_map_count = 2147483642\n")
        _write("/proc/sys/vm/max_map_count", "2147483642\n")
        return 0
    if name == "load-ntsync":
        _write("/etc/modules-load.d/plundergear-ntsync.conf", "ntsync\n")
        return _run(["modprobe", "ntsync"])
    if name == "load-drivetemp":
        # SATA drives tell their temperature through the kernel's drivetemp module (not loaded by default)
        _write("/etc/modules-load.d/plundergear-drivetemp.conf", "drivetemp\n")
        return _run(["modprobe", "drivetemp"])
    if name == "nofile-limit":
        text = "[Manager]\nDefaultLimitNOFILE=1024:1048576\n"
        _write("/etc/systemd/system.conf.d/80-plundergear-nofile.conf", text)
        _write("/etc/systemd/user.conf.d/80-plundergear-nofile.conf", text)
        return 0
    if name == "virtualbox-setup":
        # the kernel module now (it loads by itself at every start); USB devices in VMs need the group
        # (takes effect at the next login)
        return _run(["modprobe", "vboxdrv"]) or _run(["usermod", "-aG", "vboxusers", user])
    if name == "lact-setup":
        return _run(["systemctl", "enable", "--now", "lactd.service"])
    if name == "ufw-setup":
        # Gufw's switch turns the firewall on; ufw.service brings it back after a restart. Two firewalls
        # fight: with firewalld on (Fedora-style setups) ufw's service stays off
        if subprocess.run(["systemctl", "is-enabled", "--quiet", "firewalld.service"]).returncode == 0:
            print("firewalld is on - ufw's service stays off (two firewalls would fight)", flush=True)
            return 0
        return _run(["systemctl", "enable", "ufw.service"])
    if name == "clean-pkg-cache":
        # the last N versions of what's installed stay (to go back - Clean-up's setting, user 12-09), none of what
        # isn't; a package History's Go back kept at its version is never touched
        for d in [p for p in os.listdir("/var/cache/pacman/pkg") if p.startswith("download-")]:
            shutil.rmtree(os.path.join("/var/cache/pacman/pkg", d), ignore_errors=True)
        try:
            kept = sorted({str(n) for k, v in json.load(open("/var/lib/plundergear/kernel-hold.json")).items()
                           if k.startswith("pkg:") and isinstance(v, list) for n in v
                           if re.fullmatch(r"[a-z0-9@_+][a-z0-9@._+-]*", str(n))})
        except (OSError, ValueError, AttributeError):
            kept = []
        ign = ["-i", ",".join(kept)] if kept else []
        return _run(["paccache", "-rk" + (arg or "3")] + ign) or _run(["paccache", "-ruk0"] + ign)
    if name == "vacuum-journal":
        return _run(["journalctl", "--vacuum-time=2weeks"])
    if name == "clean-coredumps":
        d = "/var/lib/systemd/coredump"
        for f in os.listdir(d) if os.path.isdir(d) else []:
            p = os.path.join(d, f)
            if os.path.isfile(p) and not os.path.islink(p):
                os.unlink(p)
        print("crash reports removed", flush=True)
        return 0
    if name == "install-mirrorlist":
        return _install_mirrorlist(arg, int(uid))
    if name == "manjaro-mirrors":
        # Manjaro's own tool: up-to-date mirrors of the branch in use, fastest first
        if "manjaro" not in _os_words():
            print("not Manjaro", flush=True)
            return 1
        return _run(["pacman-mirrors", "--fasttrack", "10"])
    if name == "snapper-setup":
        return _snapper_setup(user)
    if name == "snapper-restore":
        return _snapper_restore(arg)
    if name == "snapper-include":
        return _snapper_include(arg, user)
    if name == "snapper-exclude":
        return _snapper_exclude(arg)
    if name == "snapper-keep":
        return _snapper_keep(arg)
    if name == "snapper-tidy":
        return snapper_tidy()
    if name == "clean-old-backups":
        # the reinstall scripts' *.mentes-* and our *.plundergear-bak in /etc, older than a month
        cutoff = time.time() - 30 * 86400
        for root, dirs, files in os.walk("/etc"):
            if root.count(os.sep) >= 3:
                dirs[:] = []
            for n in list(files) + list(dirs):
                if ".mentes-" in n or n.endswith(".plundergear-bak"):
                    p = os.path.join(root, n)
                    if os.lstat(p).st_mtime < cutoff and not os.path.islink(p):
                        shutil.rmtree(p) if os.path.isdir(p) else os.unlink(p)
                        print(f"removed {p}", flush=True)
        return 0
    if name == "clean-old-systems":
        return _clean_old_systems()
    if name == "restart-service":
        failed = subprocess.run(["/usr/bin/systemctl", "--failed", "--no-legend", "--plain"], capture_output=True,
                                text=True, env=_ROOT_ENV).stdout.split()
        if arg not in failed:
            print(f"{arg} isn't a failed unit", flush=True)
            return 1
        load = subprocess.run(["/usr/bin/systemctl", "show", "-P", "LoadState", arg], capture_output=True,
                              text=True, env=_ROOT_ENV).stdout.strip()
        if load in ("not-found", "masked"):           # removed / masked since: clear the mark, nothing to start
            print(f"{arg} is {'removed' if load == 'not-found' else 'masked'} - nothing to start", flush=True)
            return _run(["systemctl", "reset-failed", arg])
        _run(["systemctl", "reset-failed", arg])
        return _run(["systemctl", "restart", arg])
    if name == "stale-services":
        for u in stale_services():
            print(f"@@STALE {u}", flush=True)
        return 0
    if name == "restart-stale":
        units = stale_services()
        if not units:
            print("none uses old files any more", flush=True)
            return 0
        rc = 0
        for u in units:                               # one by one: one that fails doesn't stop the rest
            rc |= _run(["systemctl", "restart", u])
        return rc
    if name == "config-merge":
        # the user merged the two in a compare program (as themself) into
        # /run/user/<uid>/plundergear-merge/<name>: that text goes in place, theirs is kept beside it
        orig = arg.rsplit(".", 1)[0]
        src = f"/run/user/{int(uid)}/plundergear-merge/{os.path.basename(orig)}"
        try:
            st = os.lstat(src)
        except OSError:
            print("the merged file is missing", flush=True)
            return 1
        if os.path.islink(src) or st.st_uid != int(uid) or st.st_size > 4 * 1024 * 1024 or not os.path.isfile(orig) \
                or os.path.islink(orig):
            print("the merged file can't be used", flush=True)
            return 1
        text = open(src, "rb").read()
        if os.path.basename(orig) == "sudoers" or orig.startswith("/etc/sudoers.d/"):
            # a mistake in sudoers stops sudo for everyone: checked the way visudo checks it first
            if subprocess.run(["/usr/bin/visudo", "-c", "-q", "-f", src], env=_ROOT_ENV).returncode != 0:
                print("the merged sudoers has a mistake in it - yours stays (visudo -c)", flush=True)
                return 1
        shutil.copy2(orig, orig + ".plundergear-bak")
        tmp = orig + ".plundergear-new"
        with open(tmp, "wb") as f:                    # whole or not at all
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        st0 = os.stat(orig)                           # the same owner and rights as yours
        os.chown(tmp, st0.st_uid, st0.st_gid)
        os.chmod(tmp, st0.st_mode & 0o7777)
        os.replace(tmp, orig)
        if os.path.isfile(arg) and not os.path.islink(arg):
            os.unlink(arg)
        print(f"{orig} merged (yours before: {orig}.plundergear-bak)", flush=True)
        return 0
    if name in ("config-keep", "config-use-new"):
        if not os.path.isfile(arg) or os.path.islink(arg):
            print(f"no {arg}", flush=True)
            return 1
        orig = arg.rsplit(".", 1)[0]
        if name == "config-use-new" and orig in ("/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow",
                                                  "/etc/fstab", "/etc/crypttab"):
            print(f"{orig}: the new copy would wipe out what is in it - kept", flush=True)
            return 1
        if name == "config-keep":                     # yours stays, the other copy goes
            os.unlink(arg)
            print(f"removed {arg}", flush=True)
            return 0
        if os.path.exists(orig):                      # the new one in place, yours kept beside it
            shutil.copy2(orig, orig + ".plundergear-bak")
        os.replace(arg, orig)
        print(f"{orig} replaced (yours: {orig}.plundergear-bak)", flush=True)
        return 0
    return 2


# --- the sudo stand-in ----------------------------------------------------------

def client(args: List[str]) -> int:
    # sudo's own flags first, if any - and a bare `sudo -v` (paru's
    # SudoLoop) only checks that root is still there.
    while args and args[0].startswith("-"):
        args = args[1:]
    if not args:
        return 0
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.connect(os.environ[_SOCKET_ENV])
        socket.send_fds(sock, [json.dumps({"argv": args}).encode()], [0, 1, 2])
        reply = b""
        while not reply.endswith(b"\n"):
            chunk = sock.recv(16)
            if not chunk:
                break
            reply += chunk
    except (OSError, KeyError) as e:
        print(f"PlunderGear: no root helper ({e})", file=sys.stderr)
        return 1
    finally:
        sock.close()
    try:
        return int(reply.strip())
    except ValueError:
        return 1


# --- PlunderGear's side -----------------------------------------------------------

class RootError(Exception):
    def __init__(self, code: int, tail: List[str]):
        super().__init__(f"root helper exited with {code}")
        self.code = code
        self.tail = tail


class RootSession:
    """start() asks for the password; command() turns a pacman command
    into one that runs through the session, given env."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="plundergear-root-")
        self.socket = os.path.join(self.dir, "socket")
        self.sudo = os.path.join(self.dir, "sudo")
        with open(self.sudo, "w") as f:
            f.write(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(os.path.abspath(__file__))}"
                    f" client \"$@\"\n")
        os.chmod(self.sudo, 0o700)
        self.env = {_SOCKET_ENV: self.socket}
        self.proc: Optional[subprocess.Popen] = None
        self.ready = False
        self.lock = threading.Lock()
        self.replies = {}
        self.reply_ready = threading.Condition()

    def start(self):
        # installed: the packaged launcher, so the password window says what it is for (its .policy);
        # from source: python3 + this file (the window then shows that command line)
        if os.access(ROOT_LAUNCHER, os.X_OK):
            argv = ["pkexec", ROOT_LAUNCHER, "serve", self.socket]
        else:
            argv = ["pkexec", sys.executable, "-I", os.path.abspath(__file__), "serve", self.socket]
        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", bufsize=1, start_new_session=True)
        tail = []
        for line in self.proc.stdout:
            line = line.rstrip()
            if line == "READY":
                self.ready = True
                threading.Thread(target=self._read_replies, daemon=True).start()
                return
            if line:
                tail = (tail + [line])[-10:]
        raise RootError(self.proc.wait(), tail)

    def _read_replies(self):
        for line in self.proc.stdout:
            line = line.strip()
            with self.reply_ready:
                self.replies[line] = self.replies.get(line, 0) + 1
                self.reply_ready.notify_all()
        with self.reply_ready:
            self.replies[None] = 1
            self.reply_ready.notify_all()

    def _send(self, command: str) -> bool:
        with self.lock:
            if self.proc is None or self.proc.stdin is None or self.proc.stdin.closed:
                return False
            try:
                self.proc.stdin.write(command + "\n")
                self.proc.stdin.flush()
                return True
            except (OSError, ValueError):
                return False

    def _ask(self, command: str, answer: str):
        if not self._send(command):
            return
        with self.reply_ready:
            while not self.replies.get(answer) and None not in self.replies:
                self.reply_ready.wait()
            if self.replies.get(answer):
                self.replies[answer] -= 1

    def command(self, argv: List[str]) -> List[str]:
        return [self.sudo] + argv

    def interrupt(self):
        """From any thread. Before the password is in, closes its window."""
        proc = self.proc
        if proc is None:
            return
        if self.ready:
            self._send("cancel")
            return
        try:
            proc.terminate()    # still pkexec, waiting for the password
        except OSError:
            pass

    def wait_idle(self):
        self._ask("wait", "IDLE")

    def cleanup(self):
        self._ask("cleanup", "CLEANED")

    def close(self):
        with self.lock:
            if self.proc is not None and self.proc.stdin is not None:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
        if self.proc is not None:
            try:
                self.proc.wait(timeout=120)
            except subprocess.TimeoutExpired:
                pass
        shutil.rmtree(self.dir, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["client"]:
        sys.exit(client(sys.argv[2:]))
    if sys.argv[1:2] == ["serve"] and len(sys.argv) == 3:
        sys.exit(serve(sys.argv[2]))
    if sys.argv[1:2] == ["action"] and len(sys.argv) in (4, 5):
        sys.exit(run_action(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) == 5 else ""))
    sys.exit(2)
