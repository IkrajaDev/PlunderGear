# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""What has an update waiting: Arch packages (checkupdates - works on a copy of the package
databases, never touches the system's), AUR packages (yay / paru -Qua) and Flathub apps.
Cargo only SHOWS them; installing updates is Dry dock's job."""

import contextlib
import fcntl
import os
import re
import shutil
import signal
import subprocess
import time
from typing import Dict, Tuple

from plundergear.installer import aur_helper

Key = Tuple[str, str]          # (kind, name)
_ARROW = re.compile(r"^(\S+)\s+(\S+)\s+->\s+(\S+)")


def _run(cmd, timeout=120) -> str:
    return _run_rc(cmd, timeout)[1]


def _run_rc(cmd, timeout=120, env=None) -> Tuple[int, str]:
    rc, out, _err = _run_all(cmd, timeout, env)
    return rc, out


def _run_all(cmd, timeout=120, env=None) -> Tuple[int, str, str]:
    """A command that hangs is ended with everything it started: checkupdates' pacman kept the pipe open, so the
    look never came back."""
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             errors="replace", start_new_session=True,
                             env={**os.environ, "LC_ALL": "C.UTF-8", **(env or {})})
    except OSError:
        return -1, "", ""
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out, err
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()
        return -1, "", ""


CHECK_DB = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "plundergear", "checkupdates")


@contextlib.contextmanager
def _one_look():
    """One look at a time, the window's and the panel button's too: two checkupdates at once lock each other out, and
    the second one said "no internet?" (01-01). The package lists are our own copy, kept between looks."""
    f = None
    try:
        os.makedirs(CHECK_DB, exist_ok=True)
        f = open(CHECK_DB + ".lock", "w")      # beside the lists it guards: every session of the user sees it
        for _i in range(300):                            # a look takes seconds; never waits for ever
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                # it is our turn and our own folder: a lock file in it was left by a look that was killed
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(CHECK_DB, "db.lck"))
                break
            except BlockingIOError:
                time.sleep(1)
    except OSError:
        pass
    try:
        yield
    finally:
        if f is not None:
            f.close()


# what could not be asked at the last check: {"pacman" / "flatpak": why} - an empty answer then is NOT
# "up to date" (test 12-09: offline, Deck / Updates / the panel's update all said up to date)
ERRORS: Dict[str, int] = {}            # kind -> the exit code


def failed() -> str:
    """'' when every source answered, else a sentence for the user."""
    if "pacman" in ERRORS:
        return "The package servers could not be reached - no internet? Updates were not checked."
    if "aur" in ERRORS:
        return "The AUR could not be reached - updates of AUR programs were not checked."
    if "flatpak" in ERRORS:
        return "Flathub could not be reached - Flatpak updates were not checked."
    return ""


_OWNER: Dict[str, str] = {}      # package -> who makes it ("Arch", "CachyOS", "EndeavourOS"...), read with check()


def _read_owners():
    """Which repository each package comes from (pacman -Sl, 0.15 s): the first one listed wins, as for pacman."""
    from plundergear.cargo_index import repo_owner
    owners: Dict[str, str] = {}
    for line in _run(["pacman", "-Sl"], timeout=30).splitlines():
        p = line.split()
        if len(p) >= 2 and p[1] not in owners:
            owners[p[1]] = repo_owner(p[0])
    _OWNER.clear()
    _OWNER.update(owners)


def owner(name: str) -> str:
    """Who makes a pacman update (user 12-09: Deck counts them by source); "" before the first check."""
    return _OWNER.get(name, "")


def check() -> Dict[Key, Tuple[str, str]]:
    """{(kind, name): (old version, new version)} - slow (network), run it in a thread."""
    with _one_look():
        return _check()


def kept(found: dict, before: dict) -> dict:
    """A source that could not be asked: what was known from it stays listed (it didn't go anywhere)."""
    return {**{k: v for k, v in before.items() if k[0] in ERRORS}, **found}


def _check() -> Dict[Key, Tuple[str, str]]:
    out: Dict[Key, Tuple[str, str]] = {}
    ERRORS.clear()
    if os.environ.get("PLUNDERGEAR_FAKE_UPDATES", "").isdigit() and int(os.environ["PLUNDERGEAR_FAKE_UPDATES"]) > 1:
        return {("pacman", f"package-{i:04}"): (f"1.{i}-1", f"1.{i}-2") for i in range(int(os.environ["PLUNDERGEAR_FAKE_UPDATES"]))}
    if os.environ.get("PLUNDERGEAR_FAKE_UPDATES"):      # dev aid: something to update on an up-to-date system
        return {("pacman", "archlinux-keyring"): ("20261120-1", "20261204-1"), ("pacman", "linux"): ("7.3.7.arch1-1", "7.3.8.arch1-1"),
                ("pacman", "mesa"): ("1:26.3.1-3", "1:26.3.2-1"), ("pacman", "plasma-workspace"): ("6.8.4-1", "6.8.5-1"),
                ("aur", "heroic-games-launcher-bin"): ("2.22.4-1", "2.22.5-1"),
                ("flatpak", "com.rustdesk.RustDesk"): ("1.4.2", "1.4.3")}
    if shutil.which("checkupdates"):
        rc, text = _run_rc(["checkupdates"], env={"CHECKUPDATES_DB": CHECK_DB})
        if rc not in (0, 2):                     # 0 = some, 2 = none, anything else: the servers didn't answer
            ERRORS["pacman"] = rc
        for line in text.splitlines():
            m = _ARROW.match(line)
            if m:
                out[("pacman", m.group(1))] = (m.group(2), m.group(3))
        if any(k == "pacman" for k, _n in out):
            _read_owners()
    helper = aur_helper()
    if helper:
        rc, text, err = _run_all([helper, "-Qua"])
        # 1 = nothing to update, but also no answer: then it says so on stderr
        if rc < 0 or (rc and re.search(r"(?i)\b(error|failed|failure)\b", err)):
            ERRORS["aur"] = rc
        for line in text.splitlines():
            line = re.sub(r"\x1b\[[0-9;]*m", "", line)
            m = _ARROW.match(line)
            if m and not line.rstrip().endswith("[ignored]"):        # held back on purpose (IgnorePkg)
                out[("aur", m.group(1))] = (m.group(2), m.group(3))
    if helper or shutil.which("makepkg"):
        # the user's own AUR builds that CachyOS's repository has under the same name (kept, IgnorePkg): the
        # helper counts them as repository packages - the AUR is asked here
        try:
            from plundergear import firstaid
            for n, (have, new) in firstaid.kept_aur_outdated().items():
                out[("aur", n)] = (have, new)
        except Exception:
            pass
    if shutil.which("flatpak"):
        # the system's and the user's own (--user) apps AND runtimes (GL drivers, codecs, the Platform): a
        # runtime gets new builds of the same version too - shown as "new build" (the tray counted them, Dry
        # dock didn't: 11-30)
        for scope in ("--system", "--user"):
            old = {}
            for line in _run(["flatpak", "list", scope, "--columns=application,version,branch"]).splitlines():
                p = (line.split("\t") + ["", "", ""])[:3]
                if p[0]:
                    old[(p[0], p[2])] = p[1]
            if not old:
                continue
            rc, text = _run_rc(["flatpak", "remote-ls", "--updates", scope, "--columns=application,version,branch"])
            if rc != 0:
                ERRORS["flatpak"] = rc
            ups = [(line.split("\t") + ["", "", ""])[:3] for line in text.splitlines()]
            names = [u[0] for u in ups if u[0]]
            for app, ver, branch in ups:
                if not app or (app, branch) not in old:
                    continue
                name = app if names.count(app) == 1 else f"{app} ({branch})"
                have = old[(app, branch)] or branch
                new = ver or branch
                if new == have:
                    new += " (new build)"
                out.setdefault(("flatpak", name), (have, new))
    return out
