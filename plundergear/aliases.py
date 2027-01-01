# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Shell aliases for Dry dock (Dry dock -> Commands): type `update`, `mirror` or `cleanup` in a terminal.

The user's shell is found (login shell from passwd, plus every other one that is installed and has a config),
and PlunderGear writes ONE file of its own per shell - nothing else of the user's is edited except a single
line in ~/.bashrc / ~/.zshrc that loads that file:
    fish  ~/.config/fish/conf.d/plundergear.fish   (fish reads conf.d by itself)
    bash  ~/.config/plundergear/aliases.bash        + "source" line in ~/.bashrc
    zsh   ~/.config/plundergear/aliases.zsh         + "source" line in ~/.zshrc
A name that is already a command or one of the user's own aliases is reported, so it can be renamed."""

import json
import os
import pwd
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
STATE = CONFIG / "plundergear" / "aliases.json"
MARK = "# PlunderGear aliases (Dry dock -> Commands)"


@dataclass
class Command:
    id: str            # cli.py command
    default: str       # suggested alias name
    title: str
    text: str


COMMANDS = [
    Command("update", "update", "Update everything", "Arch, AUR and Flatpak, with the Arch news first."),
    Command("mirror", "mirror", "Fastest mirrors", "Measures the servers and puts the quickest first."),
    Command("cleanup", "cleanup", "Clean up", "Shows what can go, then cleans what you pick."),
]


def login_shell() -> str:
    try:
        return os.path.basename(pwd.getpwuid(os.getuid()).pw_shell)
    except KeyError:
        return os.path.basename(os.environ.get("SHELL", "bash"))


def shells() -> List[str]:
    """The login shell first, then the other installed ones (their aliases are written too)."""
    out = [login_shell()]
    for sh in ("fish", "bash", "zsh"):
        if sh not in out and shutil.which(sh):
            out.append(sh)
    return [s for s in out if s in ("fish", "bash", "zsh")]


def _file(shell: str) -> Path:
    return CONFIG / "fish/conf.d/plundergear.fish" if shell == "fish" else CONFIG / f"plundergear/aliases.{shell}"


def _rc(shell: str) -> Path:
    return HOME / (".bashrc" if shell == "bash" else ".zshrc")


def load() -> Dict[str, dict]:
    """{command id: {"name": alias, "on": bool}}"""
    try:
        data = json.loads(STATE.read_text())
    except (OSError, ValueError):
        data = {}
    return {c.id: {"name": data.get(c.id, {}).get("name", c.default), "on": bool(data.get(c.id, {}).get("on"))}
            for c in COMMANDS}


def valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", name))


def taken_by(name: str, cmd_id: str) -> str:
    """What else answers to name in the user's shell ("" = free): a program, or the user's own alias."""
    if shutil.which(name):
        return f"the program {shutil.which(name)}"
    mine = {s: _file(s) for s in shells()}
    for sh in shells():
        if sh == "fish":
            # every conf.d file except ours, and config.fish
            files = [p for p in (CONFIG / "fish/conf.d").glob("*.fish") if p != mine["fish"]] + [CONFIG / "fish/config.fish"]
            pat = re.compile(rf"^\s*(alias\s+{re.escape(name)}[\s=]|function\s+{re.escape(name)}\b)", re.M)
        else:
            files = [_rc(sh), HOME / f".{sh}_aliases" if sh == "bash" else HOME / ".zsh_aliases"]
            pat = re.compile(rf"^\s*(alias\s+{re.escape(name)}=|{re.escape(name)}\s*\(\)\s*\{{|function\s+{re.escape(name)}\b)", re.M)
        for f in files:
            try:
                text = f.read_text(errors="replace")
            except OSError:
                continue
            if pat.search(text):
                return f"your own alias in {str(f).replace(str(HOME), '~')}"
            # files it reads in (CachyOS' config.fish: source /usr/share/cachyos-fish-config/...); fish reads
            # them AFTER conf.d, so their alias would win over ours
            for m in re.finditer(r"^\s*(?:source|\.)\s+(\S+)", text, re.M):
                inc = Path(os.path.expanduser(m.group(1).strip("'\"")))
                try:
                    if inc.is_file() and pat.search(inc.read_text(errors="replace")):
                        who = "your distro's" if str(inc).startswith("/usr/") else "an"
                        return f"{who} alias in {str(inc).replace(str(HOME), '~')}"
                except OSError:
                    continue
    return ""


def distro_alias(taken: str) -> bool:
    """taken_by() named the distro's own alias (CachyOS' fish settings) - ours may replace it."""
    return taken.startswith("your distro's alias")


FISH_LATE = "test -f ~/.config/fish/conf.d/plundergear.fish; and source ~/.config/fish/conf.d/plundergear.fish  " + MARK


def _read_own(path: Path):
    """A start-up file of the user's ("" = there is none yet, None = it can't be read: it stays untouched)."""
    try:
        return path.read_text()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError):
        return None


def _write_own(path: Path, text: str):
    """Whole or not at all (a full disk emptied ~/.bashrc); a link to a dotfiles folder stays a link."""
    real = Path(os.path.realpath(path))
    real.parent.mkdir(parents=True, exist_ok=True)
    tmp = real.with_name(real.name + ".plundergear-new")
    try:
        tmp.write_text(text)
        if real.exists():
            shutil.copymode(real, tmp)
        os.replace(tmp, real)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _fish_late(on: bool):
    """config.fish reads the distro's aliases after conf.d - a line at its end reads ours once more, so ours
    win (only while one of ours replaces a distro alias)."""
    cfg = CONFIG / "fish/config.fish"
    text = _read_own(cfg)
    if text is None:
        return
    lines = [l for l in text.splitlines() if MARK not in l]
    if on:
        lines.append(FISH_LATE)
    new = "\n".join(lines) + ("\n" if lines else "")
    if new != text and (on or MARK in text):
        _write_own(cfg, new)


def apply(state: Dict[str, dict], launch: List[str]) -> List[str]:
    """Writes the alias files for every shell; returns the shells it wrote for."""
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1))
    base = " ".join(shlex.quote(a) for a in launch) + " --cli"
    done = []
    for sh in shells():
        f = _file(sh)
        lines = [MARK]
        for c in COMMANDS:
            s = state[c.id]
            if s["on"] and valid_name(s["name"]):
                lines.append(f"alias {s['name']} {shlex.quote(base + ' ' + c.id)}" if sh == "fish"
                             else f"alias {s['name']}={shlex.quote(base + ' ' + c.id)}")
        f.parent.mkdir(parents=True, exist_ok=True)
        if len(lines) == 1:
            try:
                f.unlink()          # nothing switched on: no file at all
            except OSError:
                pass
        else:
            f.write_text("\n".join(lines) + "\n")
        if sh == "fish":
            _fish_late(any(state[c.id]["on"] and distro_alias(taken_by(state[c.id]["name"], c.id))
                           for c in COMMANDS))
        if sh in ("bash", "zsh"):
            rc = _rc(sh)
            hook = f'[ -f "{f}" ] && . "{f}"  {MARK}'
            text = _read_own(rc)
            if text is not None and MARK not in text and len(lines) > 1:      # nothing switched on: no line in it
                _write_own(rc, text + ("" if text.endswith("\n") or not text else "\n") + hook + "\n")
        done.append(sh)
    return done


def session_shell() -> str:
    """The shell the desktop session started with ($SHELL of plasmashell / the session) - terminals opened
    from the panel or menu get this one until a new login."""
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                if open(f"/proc/{pid}/comm").read().strip() not in ("plasmashell", "gnome-shell", "xfce4-panel"):
                    continue
                if os.stat(f"/proc/{pid}").st_uid != os.getuid():
                    continue
                env = open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
            except OSError:
                continue
            for e in env:
                if e.startswith(b"SHELL="):
                    return os.path.basename(e[6:].decode(errors="replace"))
    except OSError:
        pass
    return ""


def refresh():
    """After a shell change (fish installed / login shell switched): the switched-on commands written for
    every shell there is now. Nothing on: nothing written."""
    st = load()
    if any(s["on"] for s in st.values()):
        apply(st, launch_command())


def launch_command() -> List[str]:
    from plundergear import tray
    return tray._launch_command()


# --- open terminals: they read the commands only when they start ------------------------------------
_SHELLS = {"bash", "zsh", "fish", "sh", "dash", "nu", "elvish", "xonsh"}
_NOT_TERMINALS = _SHELLS | {"sshd", "login", "su", "sudo", "tmux: server", "screen", "systemd", "python3", "node"}


def _stat(pid: str):
    try:
        with open(f"/proc/{pid}/stat") as f:
            st = f.read()
        comm = st[st.index("(") + 1:st.rindex(")")]
        rest = st[st.rindex(")") + 2:].split()
        return comm, int(rest[1]), int(rest[4]), int(rest[19])     # comm, ppid, tty_nr, start (ticks after boot)
    except (OSError, ValueError, IndexError):
        return None


def since_boot() -> float:
    """Now, in seconds since the computer started (the clock /proc's start times use)."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def open_terminals(started_before: float = 0.0) -> List[dict]:
    """Terminal windows of this user with a shell in them: [{pid, name, exe, busy: [programs running]}].
    A shell that runs something (an editor, a game server, this very session...) makes its terminal busy.
    started_before (seconds since boot): only shells older than that - newer ones already read the change."""
    hz = os.sysconf("SC_CLK_TCK")
    me = os.getuid()
    procs = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            if os.stat(f"/proc/{pid}").st_uid != me:
                continue
        except OSError:
            continue
        s = _stat(pid)
        if s:
            procs[int(pid)] = s
    children: Dict[int, List[int]] = {}
    for pid, (_c, ppid, _t, _s) in procs.items():
        children.setdefault(ppid, []).append(pid)
    terms: Dict[int, dict] = {}
    for pid, (comm, ppid, tty, start) in procs.items():
        if comm not in _SHELLS or tty == 0 or ppid not in procs:
            continue
        if started_before and start / hz >= started_before:
            continue
        host = procs[ppid][0]
        if host in _NOT_TERMINALS:                      # a shell inside a shell / ssh / tmux: not a window
            continue
        t = terms.setdefault(ppid, {"pid": ppid, "name": host, "busy": [], "exe": ""})
        try:
            t["exe"] = os.readlink(f"/proc/{ppid}/exe")
        except OSError:
            pass
        for ch in children.get(pid, []):
            t["busy"].append(procs[ch][0])
    return sorted(terms.values(), key=lambda t: t["pid"])


def restart_terminals(terms: List[dict]) -> int:
    """Closes the given (idle) terminal windows and opens each kind once again. Returns how many."""
    import signal
    again = {}
    n = 0
    for t in terms:
        if t["busy"] or not t["exe"]:
            continue
        try:
            os.kill(t["pid"], signal.SIGTERM)
            n += 1
            again[t["name"]] = t["exe"]
        except OSError:
            pass
    for exe in again.values():
        try:
            subprocess.Popen([exe], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(HOME))
        except OSError:
            pass
    return n
