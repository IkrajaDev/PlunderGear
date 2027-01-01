# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Cargo's install queue: one job after the other, one password for the whole run.

pacman and AUR jobs go through a RootSession (root_helper.py) - pkexec asks for the
password once, when the first job that needs it starts, and the session stays open while
the queue has work. Flatpak installs system-wide without it: Arch's polkit rule lets the
wheel group install and remove Flatpak apps without a password.

The listener's methods are called in the GTK main thread (GLib.idle_add).
"""

import os
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

from gi.repository import GLib

from plundergear.cargo_index import Entry, SourceRef, aur_pkgbase
from plundergear.root_helper import ACTION, RootError, RootSession

FLATHUB_URL = "https://dl.flathub.org/repo/flathub.flatpakrepo"
AUR_SNAPSHOT = "https://aur.archlinux.org/cgit/aur.git/snapshot/{name}.tar.gz"
POST_ACTIONS = {"docker": "docker-setup", "virtmanager": "libvirt-setup", "lact": "lact-setup", "gufw": "ufw-setup",
                "virtualbox": "virtualbox-setup"}
# programs built from their own GitHub repository's PKGBUILD (not in the AUR)
GITHUB_REPOS = {"plunderhub": "IkrajaDev/PlunderHub"}
# dev aid: nothing is installed - every command is replaced by a fake that prints
# pacman-like output (PLUNDERGEAR_DRYRUN=fail makes the last command fail)
DRYRUN = os.environ.get("PLUNDERGEAR_DRYRUN", "")
_FAKE = """
import sys, time
lines = ["resolving dependencies...", "looking for conflicting packages...", "", ":: Retrieving packages...",
         " demo-1.0-1-x86_64 downloading...", "(1/1) checking keys in keyring", "(1/1) checking package integrity",
         "(1/1) loading package files", "(1/2) installing demo-lib", "(2/2) installing demo",
         ":: Running post-transaction hooks...", "(1/1) Arming ConditionNeedsUpdate..."]
if len(sys.argv) > 2:          # an update in the dry run: the packages it was given, one by one
    lines = lines[:6] + sys.argv[2:] + lines[-2:]
for l in lines:
    print(l, flush=True); time.sleep(0.35)
if sys.argv[1] == "fail":
    print("error: failed retrieving file 'demo.pkg.tar.zst' from mirror : Could not resolve host", flush=True)
    sys.exit(1)
"""


class Cancelled(Exception):
    pass


class JobError(Exception):
    pass


class Job:
    def __init__(self, action: str, entry: Entry, source: SourceRef):
        self.action = action            # "install" / "remove"
        self.entry = entry
        self.source = source
        self.state = "waiting"          # waiting / running / done / failed / cancelled
        self.fix = None                 # gaming.Fix for action "fix"
        self.release = None             # proton_store.Release for action "proton"
        self.refs: List[str] = []       # Flatpak runtime refs for action "layers" / "layers-remove"
        self.parts: List[str] = []      # "update": pacman / aur / flatpak; "clean": CleanItem ids
        self.items = []                 # "clean": the drydock.CleanItems picked
        self.keyrings: List[str] = []   # "update": keyring packages among the updates (they go first)
        self.conflicts: List[tuple] = []   # "update" failed: [(package that has to go, the new one replacing it)]
        self.replace_ok: List[str] = []    # "update": packages the user agreed may be removed for it
        self.snapshot = 0               # "snapper-restore": the snapshot's number
        self.changes = {}               # "tweaks": {tweak id: on/off}
        self.stale: List[str] = []      # "update": services still running on replaced files
        self.names: Dict[str, List[str]] = {}   # "update": {kind: package names} it was started for
        self.updated: List[str] = []    # "update": names already put in (the list fades them out, user 12-09)
        self.target = ""                # "service" (unit) / "config" (.pacnew path) / "config" how: keep|new
        self.how = ""
        self.user_unit = False
        self.message = ""
        self.log: List[str] = []

    @property
    def title(self) -> str:
        if self.action == "setup-flathub":
            return "Setting up Flathub"
        if self.action == "fix":
            return f"Fixing: {self.entry.name}"
        if self.action == "proton":
            return f"Installing {self.release.tag}" + (" as Latest" if getattr(self, "latest", True) else "")
        if self.action == "proton-remove":
            return f"Removing {self.entry.name}"
        if self.action == "update":
            return "Updating the system"
        if self.action == "clean":
            return "Cleaning up"
        if self.action == "mirrors":
            return "Finding the fastest mirrors"
        if self.action == "sources":
            return "Changing package sources and servers"
        if self.action == "snapper-setup":
            return "Setting up snapshots"
        if self.action == "snapper-restore":
            return f"Restoring snapshot #{self.snapshot}" if self.snapshot else "Restoring a snapshot"
        if self.action == "firstaid":
            return self.entry.name
        if self.action == "tweaks":
            n = len(self.changes)
            return f"Changing {n} system setting{'s' if n != 1 else ''}"
        if self.action == "snapper-keep":
            return "Setting how many snapshots stay"
        if self.action == "snapper-tidy":
            return "Numbering snapshots on from the newest"
        if self.action == "snapper-part":
            return (f"Adding {self.entry.name} to the snapshots" if self.how == "include" else
                    f"Taking {self.entry.name} out of the snapshots")
        if self.action == "service":
            return f"Restarting {self.target}"
        if self.action == "config":
            return f"Settings file: {self.target.rsplit('/', 1)[-1]}"
        if self.action == "restart-stale":
            return "Restarting services that use old files"
        if self.action == "back":
            return f"Going back: {self.entry.name}"
        if self.action == "let-update":
            return f"Letting {self.target} update again"
        if self.action == "firmware":
            return f"Updating firmware: {self.entry.name}"
        if self.action == "holds":
            return f"Changing drives ({len(self.items)} step{'s' if len(self.items) != 1 else ''})"
        if self.action == "sectors":
            return (f"Fixing bad sectors: {self.entry.name}" if self.how == "fix" else
                    f"Looking for bad sectors: {self.entry.name}")
        if self.action == "drives":                  # Drives > Tools / Settings (user 12-17)
            return self.entry.name
        if self.action == "reinstall":
            return "Putting your programs and settings back"
        if self.action == "layers":
            return f"Adding {self.entry.name} to Flatpak launchers"
        if self.action == "layers-remove":
            return f"Removing {self.entry.name} from Flatpak launchers"
        return f"{'Installing' if self.action == 'install' else 'Removing'} {self.entry.name}"

    @property
    def needs_root(self) -> bool:
        if self.action == "setup-flathub":
            return not shutil.which("flatpak")           # CachyOS comes without Flatpak - it is installed first
        if self.action in ("proton", "proton-remove", "layers", "layers-remove"):
            return False
        if self.action == "fix":
            f = self.fix
            return bool(f.packages or f.actions or f.upgrade)
        if self.action == "update":
            return bool({"pacman", "aur"} & set(self.parts))
        if self.action == "clean":
            return any(i.root for i in self.items)
        if self.action == "reinstall":
            return bool(self.items.get("pacman") or self.items.get("aur") or
                        (self.items.get("flatpak") and not shutil.which("flatpak")))
        if self.action in ("back", "let-update"):
            return True
        if self.action in ("mirrors", "sources", "snapper-setup", "snapper-restore", "snapper-part", "snapper-tidy", "snapper-keep", "config",
                           "holds", "restart-stale", "sectors", "drives"):
            return True
        if self.action == "service":
            return not self.user_unit
        if self.action == "firmware":
            return False
        if self.action == "tweaks":
            if bool(set(self.changes) - {"psd"}) or bool(self.parts):
                return True
            # Browser in RAM alone is the user's own service - but its package may still have to come
            return bool(self.changes.get("psd")) and not shutil.which("psd")
        if self.action == "firstaid":
            return not self.target.startswith("user:")
        if self.source.kind in ("pacman", "aur", "github"):
            return True
        pick = self.entry.pick
        if self.action == "install" and self.source.kind == "flatpak" and not shutil.which("flatpak"):
            return True
        return self.action == "install" and bool(pick and (pick.extra or pick.id in POST_ACTIONS))


def aur_helper() -> str:
    if os.environ.get("PLUNDERGEAR_NO_HELPER"):     # dev aid: act as if neither is installed
        return ""
    return next((h for h in ("paru", "yay") if shutil.which(h)), "")


# ------------------------------------------------------------------ output -> plain steps

_UPGRADED = re.compile(r"^\(\s*\d+/\d+\)\s+(?:upgrading|installing|reinstalling)\s+(\S+)")
_FLATPAK_UPDATED = re.compile(r"^(?:Updating|Installing)\s+(?:app|runtime)/([^/\s]+)/")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def flatpak_scopes(app: str) -> List[str]:
    """Where a Flatpak app is installed: ["--system"], ["--user"] or both."""
    out = []
    for scope in ("--system", "--user"):
        try:
            if subprocess.run(["flatpak", "info", scope, app], capture_output=True, timeout=30).returncode == 0:
                out.append(scope)
        except (OSError, subprocess.SubprocessError):
            pass
    return out or ["--system"]


def updated_name(line: str) -> str:
    """The package an update's output line says is going in now ('' if none): pacman's / the AUR helper's
    '(3/40) upgrading mesa', Flatpak's 'Updating app/org.x.Y/x86_64/stable'. LC_ALL=C keeps them English."""
    line = _ANSI.sub("", line).strip()
    m = _UPGRADED.match(line) or _FLATPAK_UPDATED.match(line)
    return m.group(1) if m else ""


_FRACTION = re.compile(r"\((\d+)/(\d+)\)\s+(installing|upgrading|reinstalling|removing)\s")
_PERCENT = re.compile(r"(\d{1,3})%")


def plain_step(line: str, job: Job):
    """(step text or None, fraction 0..1 or None) for one output line."""
    if "only pacman can run as root here" in line:   # an older installed root helper without this action
        job.message = ("The installed PlunderGear is older than this one and can't do this yet - "
                       "it works once PlunderGear is updated.")
        return None, None
    if job.action == "sectors":                      # sectors_root.py
        m = re.match(r"@@SCAN ([\d.]+) (\d+) (\d+) (\d+)", line)
        if m:
            pct, done, total, speed = float(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
            text = f"Reading the drive: {int(pct)}%"
            if speed > 0 and total > done:
                mins = int((total - done) / (speed * 1e6) / 60) + 1
                text += (f" - about {mins // 60} h {mins % 60} min left" if mins >= 60 else
                         f" - about {mins} min left")
            return text, 0.05 + 0.9 * pct / 100
        m = re.match(r"@@STEP (\d+)/(\d+)", line)
        if m:
            n, total = int(m.group(1)), max(int(m.group(2)), 1)
            return f"Fixing sector {n} of {total}", 0.05 + 0.85 * (n - 1) / total
        if line.startswith("@@NOTE repair"):
            return "Its own check rebuilds what was there", None
        if line.startswith("@@NOTE scrub"):
            return "Btrfs puts its second copy back", None
        if line.startswith("@@FAIL "):
            job.message = line[7:].strip()
        return None, None
    if job.action == "drives":                       # drives_root.py: plain text, or ["text {0}", "hole", ...]
        def said(payload: str) -> str:
            import json
            from plundergear.i18n import tr
            payload = payload.strip()
            if payload.startswith("["):
                try:
                    arr = json.loads(payload)
                    return tr(arr[0]).format(*arr[1:])
                except (ValueError, IndexError, KeyError):
                    return payload
            return tr(payload)
        if line.startswith("@@STEP "):
            return said(line[7:]), None
        m = re.match(r"@@PCT (\d+)", line)
        if m:
            return None, 0.05 + 0.9 * int(m.group(1)) / 100
        if line.startswith("@@RESULT "):
            job.result = said(line[9:])
        if line.startswith("@@FAIL "):
            job.message = said(line[7:])
        return None, None
    if job.action == "holds":                        # holds_root.py: "@@STEP 2/5 Formatting"
        m = re.match(r"@@(STEP|FAIL) (\d+)/(\d+) (.*)", line)
        if m:
            n, total = int(m.group(2)), max(int(m.group(3)), 1)
            if m.group(1) == "FAIL":
                job.message = m.group(4)
                return None, None
            return f"{m.group(4)} ({n} of {total})", 0.1 + 0.85 * (n - 1) / total
        m = re.match(r"@@(WRITE|VERIFY) (\d+)", line)
        if m:
            pct = int(m.group(2))
            if m.group(1) == "WRITE":
                return f"Writing the stick: {pct}% - don't pull it out", 0.1 + 0.6 * pct / 100
            return f"Checking the stick: {pct}%", 0.7 + 0.25 * pct / 100
        m = re.match(r"@@MOVE (\d+)", line)
        if m:
            return f"Moving the data: {m.group(1)}% - don't switch off", None
        if line.startswith("Moving the data"):
            return "Moving the data - this can take long, don't switch off", None
        return None, None
    low = line.lower()
    # an update: pacman's part runs between 15 and 70 %, the AUR's between 70 and 90 % (the job's own steps) -
    # its "(12/80) upgrading" lines move the bar inside that part, never past it (user's friend 12-16)
    if job.action == "update":
        lo, hi = (0.7, 0.9) if (getattr(job, "frac", 0.0) or 0.0) >= 0.7 else (0.15, 0.7)
    else:
        lo, hi = 0.0, 1.0
    def span(a: float, b: float):
        return lo + (hi - lo) * a, lo + (hi - lo) * b
    m = re.match(r"\s*packages? \((\d+)\)", low)        # "Packages (80) a-1 ..." / "Package (1)  New Version"
    if m:
        job.pkg_total, job.pkg_dl, job.pkg_done = int(m.group(1)), 0, 0
    m = _FRACTION.search(low)
    if m:
        n, total = int(m.group(1)), int(m.group(2))
        verb = "Removing" if m.group(3) == "removing" else "Installing"
        a, b = span(0.6, 0.95)
        return f"{verb} ({n} of {total})", a + (b - a) * n / max(total, 1)
    # not on a terminal pacman leaves the "(12/80)" out: "upgrading mesa..." - counted here
    m = re.match(r"\s*(installing|upgrading|reinstalling|downgrading|removing) \S+\.\.\.$", low)
    if m and getattr(job, "pkg_total", 0):
        job.pkg_done = min(getattr(job, "pkg_done", 0) + 1, job.pkg_total)
        a, b = span(0.6, 0.95)
        verb = "Removing" if m.group(1) == "removing" else "Installing"
        return f"{verb} ({job.pkg_done} of {job.pkg_total})", a + (b - a) * job.pkg_done / job.pkg_total
    if "resolving dependencies" in low or "looking for conflicting" in low:
        return "Getting ready", (None if job.action == "update" else 0.05)
    if low.rstrip().endswith(" downloading...") and getattr(job, "pkg_total", 0):
        job.pkg_dl = min(job.pkg_dl + 1, job.pkg_total)          # one package's download started
        a, b = span(0.1, 0.5)
        return f"Downloading ({job.pkg_dl} of {job.pkg_total})", a + (b - a) * job.pkg_dl / job.pkg_total
    if ":: retrieving packages" in low or low.startswith("downloading") or "-> downloading" in low:
        return "Downloading", None
    if "checking keyring" in low or "checking package integrity" in low or "loading package files" in low:
        return "Checking the download", span(0.5, 0.5)[0]
    if "running post-transaction hooks" in low:
        return "Finishing", span(0.97, 0.97)[0]
    if "==> making package" in low or "==> starting build" in low or "==> starting package" in low:
        return "Building it on your computer", 0.4
    if "cloning" in low or "==> retrieving sources" in low:
        return "Getting the source", 0.2
    if job.action == "firmware":                       # fwupd: "Writing…: 36.9%"
        m = re.match(r"\s*([A-Z][a-z ]+)…(?::\s*([\d.]+)%)?", line)
        if m:
            return m.group(1), (float(m.group(2)) / 100 if m.group(2) else None)
    if job.source.kind == "flatpak":
        if "installing" in low or "uninstalling" in low or "downloading" in low:
            p = _PERCENT.search(low)
            text = "Removing" if job.action in ("remove", "layers-remove") else "Downloading and installing"
            return text, (int(p.group(1)) / 100.0 if p else None)
    return None, None


_CONFLICT = re.compile(r"::\s*(\S+) and (\S+) are in conflict(?: \([^)]*\))?\. Remove (\S+)\?")


def _pkg_name(name_ver: str) -> str:
    """plasma-workspace-6.8.3-1 -> plasma-workspace (pacman prints name-version-release)."""
    return name_ver.rsplit("-", 2)[0] if name_ver.count("-") >= 2 else name_ver


def pacman_conflicts(lines: List[str]) -> List[tuple]:
    """[(package pacman wants to remove, the package replacing it)] from a failed -Su."""
    out = []
    for line in lines:
        m = _CONFLICT.search(line)
        if m:
            a, b, rm = m.groups()
            other = _pkg_name(a) if _pkg_name(a) != rm else _pkg_name(b)
            if (rm, other) not in out:
                out.append((rm, other))
    return out


DB_LCK = "/var/lib/pacman/db.lck"
# PlunderHub's root helper takes the same file (flock) around every pacman it starts: the two apps queue up
SHARED_LOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "plunder-pacman.lock")
WAITING_TEXT = "Another program is installing right now - waiting for it to finish…"
# what holds pacman's lock while it works: pacman itself (yay / paru run it), and the package tools that use
# libalpm without a pacman process (Discover's PackageKit, Pamac, Octopi)
_LOCK_HOLDERS = ("pacman", "packagekitd", "pamac-daemon", "octopi-helper")


def pacman_lock() -> str:
    """'free', 'busy' (something is installing) or 'stale' (a stopped update left the lock - nothing will ever
    take it away by itself; test 12-09: the panel's update waited 30 minutes for it, the window said 'try again')."""
    if not os.path.exists(DB_LCK):
        return "free"
    for name in _LOCK_HOLDERS:
        try:
            if subprocess.run(["pgrep", "-x", name], capture_output=True, timeout=5).returncode == 0:
                return "busy"
        except (OSError, subprocess.SubprocessError):
            return "busy"
    return "stale"


STALE_LOCK_TEXT = ("A stopped update left the package database locked. Fix it → First aid → "
                   "\"Updates are blocked\" removes the lock.")


def friendly_error(lines: List[str], code: int) -> str:
    text = "\n".join(lines[-40:]).lower()
    if "unable to lock database" in text:
        if pacman_lock() == "stale":
            return STALE_LOCK_TEXT
        return "Another program is installing or updating right now. Try again when it has finished."
    if "pgp signature" in text or "unknown trust" in text or "required key missing" in text or \
            "signature is invalid" in text:
        return "The packages' signatures could not be checked. Fix it → First aid → \"Signature errors\" refreshes the keys."
    if "returned error: 404" in text and ("failed to retrieve" in text or "failed retrieving" in text):
        return "The server doesn't have some of the files yet or any more. Check again, or pick fresher servers on Mirrors."
    if "could not resolve host" in text or "failed retrieving file" in text or "network" in text and "error" in text:
        return "The download did not work - check the internet connection and try again."
    if "are in conflict" in text or "conflicting files" in text or "conflicting dependencies" in text:
        return "It conflicts with something already installed. The Details show what."
    if "target not found" in text:
        return "It is no longer in the package lists. Updating the system may help."
    if "breaks dependency" in text and "installing" in text:
        return "The system is out of date - update it (Updates page), then try again."
    if "breaks dependency" in text or "required by" in text:
        return "Other programs need it, so it can't be removed on its own."
    if "not enough free disk space" in text or "no space left" in text:
        return "There is not enough free disk space."
    return f"It did not work (code {code}). The Details show what happened."


def stay_awake():
    """The computer doesn't go to sleep by itself in the middle of an update. Ends when its stdin closes - also when
    PlunderGear dies. None = no systemd-inhibit."""
    from plundergear.i18n import tr
    try:
        return subprocess.Popen(["systemd-inhibit", "--what=sleep:idle", "--mode=block", "--who=PlunderGear",
                                 "--why=" + tr("Installing or updating programs"), "cat"], stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None


# ------------------------------------------------------------------ the queue

class Installer:
    def __init__(self, listener):
        from plundergear import power
        power.register(self)
        self.listener = listener          # job_started(job), job_step(job, text, frac), job_log(job, line),
        #                                   job_finished(job), queue_changed(), queue_idle()
        self.jobs: List[Job] = []
        self.lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None
        self.session: Optional[RootSession] = None
        self.current: Optional[Job] = None
        self.proc: Optional[subprocess.Popen] = None
        self.cancel_requested = False

    # -- from the main thread
    def add(self, job: Job):
        with self.lock:
            self.jobs.append(job)
            running = self.thread is not None and self.thread.is_alive()
        self._ui(self.listener.queue_changed)
        if not running:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def waiting(self) -> List[Job]:
        with self.lock:
            return [j for j in self.jobs if j.state == "waiting"]

    def find(self, entry: Entry) -> Optional[Job]:
        with self.lock:
            for j in self.jobs:
                if j.entry is entry and j.state in ("waiting", "running"):
                    return j
        return None

    def remove_waiting(self, job: Job):
        with self.lock:
            if job.state == "waiting":
                self.jobs.remove(job)
        self._ui(self.listener.queue_changed)

    def cancel_current(self):
        self.cancel_requested = True
        ev = getattr(self, "proton_cancel", None)
        if ev is not None:
            ev.set()
        if getattr(self, "proc_root_action", False):
            # PlunderGear's own root step (moving a partition, a snapshot restore, a boot file ...) is never cut
            # in the middle - stopped halfway it can leave data or the system broken. It stops after this step
            # (_cmd raises Cancelled once it returns).
            job = self.current
            if job is not None:
                self._step(job, "Stops after this step - it can't be cut in half", None)
            return
        proc, session = self.proc, self.session
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGINT)
            except OSError:
                pass
        if session is not None:
            session.interrupt()

    # -- worker thread
    def _ui(self, fn, *args):
        GLib.idle_add(lambda: fn(*args) and False)

    def _next(self) -> Optional[Job]:
        with self.lock:
            for j in self.jobs:
                if j.state == "waiting":
                    j.state = "running"
                    return j
        return None

    def _run(self):
        awake = None
        try:
            if not DRYRUN:
                awake = stay_awake()
            while True:
                job = self._next()
                if job is None:
                    break
                self.current = job
                self.cancel_requested = False
                self._ui(self.listener.job_started, job)
                from plundergear import power
                while power._SIDE and not self.cancel_requested:    # Look's system part is being changed
                    self._step(job, f"Waiting for {power._SIDE[0]} to finish", 0.0)
                    time.sleep(1)
                try:
                    if job.needs_root and self.session is None and not DRYRUN:
                        self._step(job, "Waiting for your password", 0.0)
                        self.session = RootSession()
                        try:
                            self.session.start()
                        except RootError:
                            self.session.close()
                            self.session = None
                            raise JobError("The password window was closed, so nothing was changed.")
                    if job.action == "install":
                        self._install(job)
                    elif job.action == "fix":
                        self._fix(job)
                    elif job.action == "proton":
                        self._proton(job)
                    elif job.action == "proton-remove":
                        from plundergear import proton_store
                        try:
                            proton_store.remove_any(job.entry.name)
                        except proton_store.ProtonError as e:
                            raise JobError("A game is running on it - close the game, then try again."
                                           if e.kind == "in_use" else f"It did not work: {e}")
                    elif job.action == "update":
                        self._update(job)
                    elif job.action == "clean":
                        self._clean(job)
                    elif job.action == "mirrors":
                        self._mirrors(job)
                    elif job.action == "sources":
                        self._sources(job)
                    elif job.action == "snapper-setup":
                        self._snapper(job)
                    elif job.action == "service":
                        if job.user_unit:
                            self._cmd(job, ["systemctl", "--user", "reset-failed", job.target], check=False)
                            self._cmd(job, ["systemctl", "--user", "restart", job.target])
                        else:
                            self._cmd(job, self._root([ACTION, "restart-service", job.target]))
                        # a service can start and die a moment later - look again before saying it works
                        self._step(job, "Checking it stays up", 0.8)
                        time.sleep(3)
                        state = subprocess.run(["systemctl"] + (["--user"] if job.user_unit else []) +
                                               ["is-failed", job.target], capture_output=True, text=True).stdout.strip()
                        if state == "failed" and not DRYRUN:
                            raise JobError("It stopped again right away - the Log shows why.")
                    elif job.action == "config":
                        self._cmd(job, self._root([ACTION, {"keep": "config-keep", "merge": "config-merge"}.get(
                            job.how, "config-use-new"), job.target]))
                    elif job.action == "restart-stale":
                        self._step(job, "Restarting the services one by one", 0.2)
                        self._cmd(job, self._root([ACTION, "restart-stale"]))
                    elif job.action == "firmware":
                        # fwupd asks polkit itself (KDE's password window, if it needs one)
                        self._step(job, "Updating firmware - don't switch off the computer", 0.2)
                        self._cmd(job, ["fwupdmgr", "update", "--assume-yes", "--no-reboot-check"] +
                                  ([job.target] if job.target else []))
                    elif job.action == "holds":
                        self._holds(job)
                    elif job.action == "sectors":
                        self._sectors(job)
                    elif job.action == "drives":
                        self._drives(job)
                    elif job.action == "snapper-restore":
                        self._step(job, "Putting it back - the current state is saved first", 0.2)
                        self._cmd(job, self._root([ACTION, "snapper-restore", job.target or str(job.snapshot)]))
                        self._step(job, "Done", 1.0)
                    elif job.action == "tweaks":
                        self._tweaks(job)
                    elif job.action == "firstaid":
                        self._firstaid(job)
                    elif job.action in ("back", "let-update"):
                        self._back(job)
                    elif job.action == "snapper-keep":
                        self._cmd(job, self._root([ACTION, "snapper-keep", job.target]))
                        from plundergear import settings
                        settings.set("snap_keep", int(job.target))
                    elif job.action == "snapper-tidy":
                        self._cmd(job, self._root([ACTION, "snapper-tidy"]))
                    elif job.action == "snapper-part":
                        self._cmd(job, self._root([ACTION, "snapper-" + job.how, job.target]))
                    elif job.action in ("layers", "layers-remove"):
                        self._layers(job, job.refs, job.action == "layers")
                    elif job.action == "reinstall":
                        self._reinstall(job)
                    elif job.action == "setup-flathub":
                        self._ensure_flathub(job)
                        self._step(job, "Getting Flathub's list of apps", 0.5)
                        self._cmd(job, ["flatpak", "update", "--appstream", "--system", "-y", "--noninteractive"])
                    else:
                        self._remove(job)
                    job.state = "done"
                except Cancelled:
                    job.state, job.message = "cancelled", "Stopped. Nothing half-done was left behind."
                    if self.session is not None:
                        self.session.cleanup()
                except JobError as e:
                    job.state, job.message = "failed", str(e)
                except Exception as e:       # never leave the queue stuck
                    job.state, job.message = "failed", f"Something unexpected happened: {e}"
                with self.lock:
                    if job in self.jobs:
                        self.jobs.remove(job)
                self.current = None
                self._ui(self.listener.job_finished, job)
        finally:
            if awake is not None:
                awake.stdin.close()
            if self.session is not None:
                self.session.close()
                self.session = None
            self._ui(self.listener.queue_idle)

    def _step(self, job, text, frac):
        self._ui(self.listener.job_step, job, text, frac)

    def _env(self) -> dict:
        env = dict(os.environ)
        env["LC_ALL"] = "C"
        if self.session is not None:
            env.update(self.session.env)
        return env

    def _wait_lock(self, job: Job, argv: List[str]):
        """Another program (PlunderHub, a terminal, Discover) is installing: pacman would stop at once with
        "unable to lock database" - this waits for it instead (user 12-10: both apps open, both working).
        PlunderHub and PlunderGear also queue up on one shared lock file (SHARED_LOCK), so the two never start
        pacman in the same moment. Returns the held lock (closed when the command ends), or None."""
        if DRYRUN or not (ACTION in argv or any(os.path.basename(a) in ("pacman", "yay", "paru", "makepkg")
                                                for a in argv[:4])):
            return None
        import fcntl
        told = False
        held = None
        while True:
            if self.cancel_requested:
                if held is not None:
                    held.close()
                raise Cancelled()
            if held is None:
                try:
                    f = open(SHARED_LOCK, "a")
                    try:
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        held = f
                    except OSError:
                        f.close()
                except OSError:
                    held = False                     # no runtime folder: the pacman lock alone
            if held is not None and pacman_lock() != "busy":
                return held or None
            if not told:
                told = True
                job.log.append(WAITING_TEXT)
                self._ui(self.listener.job_log, job, WAITING_TEXT)
                self._step(job, WAITING_TEXT, None)
            time.sleep(1)

    def _cmd(self, job: Job, argv: List[str], cwd: Optional[str] = None, check: bool = True) -> int:
        for _try in range(5):
            code, out = self._cmd_once(job, argv, cwd)
            if code == 0 or not any("unable to lock database" in x.lower() for x in out[-20:]):
                break
            # the lock was taken between our look and pacman's start (a terminal, Discover - or yay's own
            # pacman mid-run): once its holder is done (or gone), again
            for _s in range(15):
                if pacman_lock() != "busy":
                    break
                time.sleep(1)
            if pacman_lock() == "stale":
                time.sleep(2)                    # a pacman that was just ending: its lock goes a moment later
                if pacman_lock() == "stale":
                    break
        if code != 0 and check:
            raise JobError(friendly_error(out, code))
        return code

    def _cmd_once(self, job: Job, argv: List[str], cwd: Optional[str] = None):
        if self.cancel_requested:
            raise Cancelled()
        held = self._wait_lock(job, argv)
        try:
            return self._run_proc(job, argv, cwd)
        finally:
            if held is not None:
                held.close()

    def _run_proc(self, job: Job, argv: List[str], cwd: Optional[str] = None):
        shown = "$ " + " ".join(argv) + ("   (dry run)" if DRYRUN else "")
        if DRYRUN:
            from plundergear import dryrun
            argv = ["python3", "-c", _FAKE, DRYRUN] + dryrun.fake_update_lines(job, argv)
        job.log.append(shown)
        self._ui(self.listener.job_log, job, shown)
        self.proc_root_action = ACTION in argv
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     text=True, errors="replace", env=self._env(), cwd=cwd, bufsize=1,
                                     start_new_session=True)
        out: List[str] = []
        for raw in self.proc.stdout:
            # progress bars redraw with \r - keep the last state of each line
            line = raw.rstrip("\n").split("\r")[-1].rstrip()
            if not line:
                continue
            out.append(line)
            if not self.proc_root_action and (_FRACTION.search(line) or line.startswith(":: Running pre-transaction")):
                # pacman is putting packages in now: stopped here, half the system would be new, half old -
                # the downloads before this could be stopped, from here it finishes (Stop waits for it)
                self.proc_root_action = True
            job.log.append(line)
            self._ui(self.listener.job_log, job, line)
            text, frac = plain_step(line, job)
            if text or frac is not None:
                self._step(job, text, frac)
        code = self.proc.wait()
        self.proc = None
        self.proc_root_action = False
        if self.cancel_requested:
            raise Cancelled()
        return code, out

    def _root(self, argv: List[str]) -> List[str]:
        if DRYRUN:
            return argv
        if self.session is None:        # a job that thought it needs no password - say so, don't crash
            raise JobError("This step needs your password, but none was asked - try again.")
        return self.session.command(argv)

    @property
    def _sudo(self) -> str:
        return "sudo" if DRYRUN else self.session.sudo

    # -- installing
    def _pacman_install(self, job: Job, pkgs: List[str], upgrade: bool = False):
        """pacman -S, or -Syu when a repository was just switched on (Arch never mixes -Sy with -S)."""
        flag = "-Syu" if upgrade else "-S"
        if upgrade:
            self._step(job, "Updating the system first (Arch needs it with new 32-bit packages)", 0.1)
        start = len(job.log)
        code = self._cmd(job, self._root(["pacman", flag, "--needed", "--noconfirm"] + pkgs), check=upgrade)
        if code == 0:
            return
        tail = "\n".join(job.log[start:]).lower()
        newer_lists = "breaks dependency" in tail or "could not satisfy dependencies" in tail
        if "failed retrieving file" in tail or "failed to retrieve some files" in tail or "404" in tail \
                or newer_lists:
            # the package lists are old: the version they name is gone from the mirrors - or the lists are
            # NEWER than the system (Manjaro's pacman-mirrors refreshes them; a new package would break an
            # installed one). Arch's way either way: the whole system updated together (never -Sy alone)
            self._step(job, "The system is behind its package lists - updating it along with it"
                       if newer_lists else "The package lists were old - updating the system along with it", 0.15)
            self._cmd(job, self._root(["pacman", "-Syu", "--needed", "--noconfirm"] + pkgs))
            return
        raise JobError(friendly_error(job.log[start:], code))

    def _ensure_multilib(self, job: Job) -> bool:
        """Switches the 32-bit repository on if it's off. True = the next pacman must be -Syu."""
        from plundergear.gaming import multilib_on
        if multilib_on() or DRYRUN:
            return False
        self._step(job, "Switching on 32-bit packages", 0.05)
        self._cmd(job, self._root([ACTION, "enable-multilib"]))
        return True

    def _fix(self, job: Job):
        f = job.fix
        upgrade = f.upgrade
        for a in f.actions:
            self._step(job, "Setting it up", 0.2)
            self._cmd(job, self._root([ACTION, a]))
        if f.packages or upgrade:
            self._pacman_install(job, f.packages, upgrade)
        if f.flatpak:
            self._layers(job, f.flatpak, True)
        self._step(job, "Done", 1.0)

    # -- Dry dock
    def _snapshot_first(self, job: Job, what: str):
        """Dry dock's automatic snapshot before updates / clean-ups (when snapshots are on and wanted).
        A failed snapshot doesn't stop the job - it is said in the log."""
        from plundergear import drydock
        if DRYRUN:
            return
        self._step(job, "Taking a snapshot first", 0.02)
        res = drydock.snapshot_before(what)
        if res is not None:
            ok, msg = res
            self._ui(self.listener.job_log, job, "snapshot taken" if ok else f"no snapshot: {msg}")

    def _update(self, job: Job):
        """Everything at once, Arch first (keyrings before the rest, so new packages' signatures check out),
        then the AUR, then Flatpak. snap-pac takes a snapshot around the pacman part by itself."""
        from plundergear import drydock
        self._snapshot_first(job, "update")
        if "pacman" in job.parts:
            self._cachyos_guard(job)
            # new keys first, always: the list this was started from can be an hour old
            job.keyrings = drydock.keyrings_here(job.keyrings)
            # --ask=4 = yes to "X and Y are in conflict. Remove Y?" - only after the user agreed to that list
            ask = ["--ask=4"] if job.replace_ok else []
            start = len(job.log)
            try:
                if job.keyrings:
                    self._step(job, "Updating the package keys first", 0.05)
                    self._cmd(job, self._root(["pacman", "-Sy", "--needed", "--noconfirm"] + job.keyrings))
                    self._step(job, f"Updating {drydock.system_name()} packages", 0.15)
                    self._cmd(job, self._root(["pacman", "-Su", "--noconfirm"] + ask))
                else:
                    self._step(job, f"Updating {drydock.system_name()} packages", 0.1)
                    self._cmd(job, self._root(["pacman", "-Syu", "--noconfirm"] + ask))
            except JobError:
                job.conflicts = pacman_conflicts(job.log[start:])
                if job.conflicts:
                    names = ", ".join(old for old, _new in job.conflicts)
                    raise JobError(f"{names} has to go first - the new version of "
                                   f"{', '.join(new for _old, new in job.conflicts)} replaces it. "
                                   "Nothing was changed.")
                raise
        # one AUR program that can't be built, or Flathub not answering, doesn't hold up the rest: said at the end
        trouble = []

        def part(which, run):
            try:
                run()
            except JobError as e:
                trouble.append((which, str(e)))
                self._ui(self.listener.job_log, job, f"{which}: {e}")

        def aur():
            helper = aur_helper()
            if helper:
                self._step(job, "Updating AUR programs (built on your computer)", 0.7)
                flags = (["--skipreview"] if helper == "paru"
                         else ["--answerdiff", "None", "--answerclean", "None", "--answeredit", "None"])
                self._cmd(job, [helper, "-Sua", "--noconfirm", "--sudo", self._sudo] + flags)
            if not DRYRUN:
                # the user's own AUR builds kept under CachyOS's name: the helper skips them, built here
                from plundergear import firstaid
                kept = sorted(firstaid.kept_aur_outdated())
                if kept:
                    self._aur_put_in(job, kept, [], at=0.75)
        def flatpak(scope):
            self._cmd(job, ["flatpak", "update", scope, "-y", "--noninteractive"])
        if "aur" in job.parts:
            part("AUR", aur)
        if "flatpak" in job.parts:
            self._step(job, "Updating Flatpak apps", 0.9)
            part("Flatpak", lambda: flatpak("--system"))
            user_inst = Path.home() / ".local/share/flatpak"        # apps or only runtimes
            if any(d.is_dir() and any(d.iterdir()) for d in (user_inst / "app", user_inst / "runtime")):
                part("Flatpak", lambda: flatpak("--user"))
        if "pacman" in job.parts and not DRYRUN:
            # programs still running on the files the update replaced (archlinux-contrib's checkservices' check)
            self._step(job, "Looking for services that still use the old files", 0.95)
            start = len(job.log)
            self._cmd(job, self._root([ACTION, "stale-services"]), check=False)
            job.stale = [l.split()[1] for l in job.log[start:] if l.startswith("@@STALE ") and len(l.split()) > 1]
        if not DRYRUN:
            from plundergear import drydock
            res = drydock.snapshot_after_update()
            if res is not None:
                self._step(job, "Taking a snapshot of the updated system", 0.98)
                self._ui(self.listener.job_log, job, "snapshot taken" if res[0] else f"no snapshot: {res[1]}")
        if trouble:
            which = {w for w, _m in trouble}
            raise JobError("Some AUR programs and Flatpak apps were not updated, the rest is in. The Details show why."
                           if len(which) > 1 else
                           "Some AUR programs were not updated, the rest is in. The Details show why." if "AUR" in which
                           else "Some Flatpak apps were not updated, the rest is in. The Details show why.")
        self._step(job, "Done", 1.0)

    def _clean(self, job: Job):
        from plundergear import drydock
        job.items = [i for i in map(drydock.still_right, job.items) if i is not None]
        if drydock.clean_needs_snapshot(job.items):
            self._snapshot_first(job, "clean")
        trouble = []
        ids = {i.id for i in job.items}
        before = drydock.footprint(ids)
        n = len(job.items)
        for i, item in enumerate(job.items):
            self._step(job, item.title, 0.05 + 0.9 * i / max(n, 1))
            try:
                trouble += self._clean_one(job, item)
            except JobError as e:                        # one that doesn't work doesn't hold up the others
                trouble.append(str(e))
        for x in trouble:
            self._ui(self.listener.job_log, job, f"not cleaned: {x}")
        self._step(job, "Measuring what was freed", 0.97)
        freed = max(0, before - drydock.footprint(ids))
        if trouble:
            raise JobError(f"Freed {drydock.human(freed)}, but some of it could not be cleaned. The Details show why.")
        job.message = f"Freed {drydock.human(freed)} · {drydock.human(drydock.free_space())} free now"
        self._step(job, "Done", 1.0)

    def _clean_one(self, job: Job, item) -> list:
        """One card of Clean-up; gives back the paths that could not be deleted."""
        from plundergear import drydock
        if item.id == "pkgcache":
            self._cmd(job, self._root([ACTION, "clean-pkg-cache", str(drydock.keep_versions())]))
        elif item.id == "orphans" and item.names:
            self._cmd(job, self._root(["pacman", "-Rns", "--noconfirm"] + item.names))
        elif item.id == "dropped" and item.names:
            self._cmd(job, self._root(["pacman", "-Rns", "--noconfirm"] + item.names))
        elif item.id == "journal":
            self._cmd(job, self._root([ACTION, "vacuum-journal"]))
        elif item.id == "coredump":
            self._cmd(job, self._root([ACTION, "clean-coredumps"]))
        elif item.id == "old-systems":
            self._cmd(job, self._root([ACTION, "clean-old-systems"]))
        elif item.id == "backups" and item.root:
            self._cmd(job, self._root([ACTION, "clean-old-backups"]))
            if item.paths and not DRYRUN:
                return drydock.remove_paths(item.paths)
        elif item.id == "flatpak-unused":
            self._cmd(job, ["flatpak", "uninstall", "--system", "--unused", "-y", "--noninteractive"], check=False)
            self._cmd(job, ["flatpak", "uninstall", "--user", "--unused", "-y", "--noninteractive"], check=False)
        elif item.paths:
            shown = f"$ delete {len(item.paths)} folder(s): {item.title}" + ("   (dry run)" if DRYRUN else "")
            job.log.append(shown)
            self._ui(self.listener.job_log, job, shown)
            if self.cancel_requested:
                raise Cancelled()
            if not DRYRUN:
                return drydock.remove_paths(item.paths)
        return []

    def _mirrors(self, job: Job):
        """rate-mirrors measures every mirror from here (as the user - it refuses root), the root side
        puts the ranked list in place and keeps the old one as <file>-backup."""
        from plundergear import drydock
        country = drydock.home_country()
        lists = drydock.mirror_lists()
        if not lists:
            raise JobError("PlunderGear doesn't know how to rank this system's mirror lists - they stay as they are.")
        if any(ml.repo != "manjaro" for ml in lists) and not shutil.which("rate-mirrors") and not DRYRUN:
            self._step(job, "Getting the mirror tester (rate-mirrors)", 0.03)
            self._pacman_install(job, ["rate-mirrors"])
        for i, ml in enumerate(lists):
            self._step(job, f"Measuring {ml.name} mirrors from {country} (a minute or two)", 0.1 + 0.85 * i / len(lists))
            if ml.repo == "manjaro":                     # Manjaro's own pacman-mirrors does it as root
                self._cmd(job, self._root([ACTION, "manjaro-mirrors"]))
                continue
            out = drydock.mirror_file(ml.repo)
            try:
                out.unlink()
            except OSError:
                pass
            self._cmd(job, ["rate-mirrors", "--protocol", "https", "--entry-country", country,
                            "--save", str(out), ml.repo])
            self._cmd(job, self._root([ACTION, "install-mirrorlist", ml.repo]))
            try:
                out.unlink()
            except OSError:
                pass
        self._step(job, "Done", 1.0)

    def _sources(self, job: Job):
        """Package sources and servers (Updates > Mirrors > Manage); job.items: sources_root's steps."""
        from plundergear import sources
        if any(str(s.get("do")).startswith("cpu-") for s in job.items):          # most of the system is replaced
            self._snapshot_first(job, "update")
        self._step(job, "Changing package sources and servers", 0.2)
        plan = "/run/user/0/plundergear-sources-0.json" if DRYRUN else sources.write_plan(job.items)
        start = len(job.log)
        code = self._cmd(job, self._root([ACTION, "sources-apply", plan]), check=False)
        if code != 0 and not DRYRUN:
            why = [l.split("@@FAILED ", 1)[1].strip() for l in job.log[start:] if "@@FAILED " in l]
            raise JobError(("Not everything worked: " + "; ".join(why) + ".") if why else
                           "It didn't work all the way - the Log shows where it stopped.")
        self._step(job, "Done", 1.0)

    def _holds(self, job: Job):
        """Drive changes (Holds): missing tools first, then the plan through the root helper."""
        if job.parts:
            self._step(job, "Getting the tools: " + ", ".join(job.parts), 0.03)
            self._pacman_install(job, job.parts)
        self._step(job, "Starting", 0.08)
        code = self._cmd(job, self._root([ACTION, "holds-apply", job.target]), check=False)
        if code != 0 and not DRYRUN:
            raise JobError(job.message or "It stopped - the Log shows where.")
        self._step(job, "Done", 1.0)

    def _sectors(self, job: Job):
        """Bad sectors: the tools that tell what uses a sector first, then the scan / fix plan as root."""
        if job.parts:
            self._step(job, "Getting the tools: " + ", ".join(job.parts), 0.02)
            self._pacman_install(job, job.parts)
        self._step(job, "Starting", 0.04)
        code = self._cmd(job, self._root([ACTION, "sectors-apply", job.target]), check=False)
        if code != 0 and not DRYRUN:
            raise JobError(job.message or "It stopped - the Log shows where.")
        self._step(job, "Done", 1.0)

    def _drives(self, job: Job):
        """Drives > Tools / Settings: the tools it needs, then drives_root.py's one fix (job.target = its plan)."""
        if job.parts:
            self._step(job, "Getting the tools: " + ", ".join(job.parts), 0.02)
            self._pacman_install(job, job.parts)
        self._step(job, "Starting", 0.04)
        code = self._cmd(job, self._root([ACTION, "drives-apply", job.target]), check=False)
        if code != 0 and not DRYRUN:
            raise JobError(job.message or "It stopped - the Log shows where.")
        self._step(job, "Done", 1.0)

    def _cachyos_guard(self, job: Job):
        """CachyOS's package source is on (for its kernel): its builds must not replace the user's own AUR
        programs at this upgrade - they are kept, the Kernels tab offers the switch (firstaid_root.guard_cachyos)."""
        from plundergear import firstaid, firstaid_root as FR
        if DRYRUN or not FR.cachyos_repo_on():
            return
        self._cmd(job, self._root([ACTION, "firstaid-apply", firstaid.write_plan({"cachyos": "guard"})]), check=False)

    def _firstaid(self, job: Job):
        """A First aid fix or a kernel step. job.target: fix id, "user:<id>", or "kernel:<step>:<name>"."""
        from plundergear import firstaid
        t = job.target
        if t == "user:sound":
            self._step(job, "Starting the sound system again", 0.3)
            err = "" if DRYRUN else firstaid.reset_sound()
            if err:
                raise JobError(err)
        elif t == "user:wallet":
            self._step(job, "KDE asks for the wallet's passwords in its own windows", 0.3)
            err = "" if DRYRUN else firstaid.wallet_fix()
            if err:
                raise JobError(err)
        elif t == "user:aur-python":
            pk = firstaid.aur_old_python()
            helper = aur_helper()
            if pk and helper:
                self._step(job, "Building again: " + ", ".join(pk), 0.2)
                flags = (["--rebuild", "--skipreview"] if helper == "paru" else
                         ["--rebuildall", "--answerdiff", "None", "--answerclean", "None", "--answeredit", "None"])
                self._cmd(job, [helper, "-S", "--noconfirm", "--sudo", self._sudo] + flags + pk)
            elif pk:
                for p in pk:
                    self._makepkg(job, p)
        else:
            from plundergear import firstaid_root as FR
            if t.startswith("kernel:install:") and t.split(":")[2] in FR.AUR_KERNELS:
                # XanMod: its own ready-made build from the AUR (unpacked, nothing compiled), as the user;
                # then only the boot menu as root
                name = t.split(":")[2]
                if not DRYRUN:                          # the kernel that starts by itself stays so (GRUB)
                    self._cmd(job, self._root([ACTION, "firstaid-apply",
                                               firstaid.write_plan({"kernel": "pin", "name": name})]), check=False)
                self._step(job, "Getting the kernel from the AUR (a ready-made build)", 0.1)
                helper = aur_helper()
                if helper:
                    flags = (["--skipreview"] if helper == "paru"
                             else ["--answerdiff", "None", "--answerclean", "None", "--answeredit", "None"])
                    self._cmd(job, [helper, "-S", "--needed", "--noconfirm", "--sudo", self._sudo] + flags +
                              ["aur/" + name, "aur/" + FR.AUR_KERNELS[name]])
                else:
                    self._makepkg(job, name)            # makepkg -si puts both (kernel + headers) in
                t = f"kernel:regen:{name}"
            if t == "cachyos-off":
                # CachyOS's package source out: its AUR-only builds first become the AUR's again (as the user),
                # then root takes the rest back to Arch's and the source out
                plan = firstaid.cachyos_off_plan()
                for new_name, aur_name in plan.aur:
                    self._aur_put_in(job, [aur_name], [new_name], at=0.1)
                data = {"cachyos": "off"}
            elif t.startswith("cachyos-switch:"):
                data = {"cachyos": "switch", "names": t.split(":", 1)[1].split(",")}
            elif t.startswith("kernel:"):
                parts = t.split(":")
                data = {"kernel": parts[1], "name": parts[2]}
                if parts[1] == "version":
                    data.update(version=parts[3], keep=parts[4] == "keep")
            else:
                data = {"fix": t}
            self._step(job, "Working on it - the Log shows each step", 0.2)
            plan = "" if DRYRUN else firstaid.write_plan(data)
            code = self._cmd(job, self._root([ACTION, "firstaid-apply", plan or "/run/user/0/plundergear-firstaid-0.json"]),
                             check=False)
            if code != 0 and not DRYRUN:
                raise JobError("It didn't work all the way - the Log shows where it stopped.")
        self._step(job, "Done", 1.0)

    def _back(self, job: Job):
        """History (user 12-09): "back" - the versions before go back in from the cache (job.items: [(name, version)],
        job.how "keep": updates skip them); "let-update" - one kept back updates again (job.target)."""
        from plundergear import firstaid
        if job.action == "back":
            self._snapshot_first(job, "update")
            self._step(job, "Putting the version before back", 0.3)
            data = {"back": [list(p) for p in job.items], "keep": job.how == "keep"}
        else:
            self._step(job, "Letting it update again", 0.3)
            data = {"let-update": job.target}
        plan = "" if DRYRUN else firstaid.write_plan(data)
        code = self._cmd(job, self._root([ACTION, "firstaid-apply", plan or "/run/user/0/plundergear-firstaid-0.json"]),
                         check=False)
        if code != 0 and not DRYRUN:
            raise JobError("It didn't work all the way - the Log shows where it stopped.")
        self._step(job, "Done", 1.0)

    def _tweaks(self, job: Job):
        """System tweaks: a snapshot first (when snapshots are on), their packages, then the settings."""
        from plundergear import tweaks
        tws = tweaks.all_tweaks()
        on_ids = [k for k, v in job.changes.items() if v]
        if not DRYRUN:
            from plundergear import drydock
            if os.path.exists("/etc/snapper/configs/root"):
                self._step(job, "Taking a snapshot first", 0.05)
                ok, err = drydock.take_snapshot("Before tweaks", parts=False)
                self._ui(self.listener.job_log, job, "snapshot taken" if ok else f"no snapshot: {err}")
        pk = tweaks.missing_packages(on_ids, tws)
        if pk:
            self._step(job, "Getting what they need: " + ", ".join(pk), 0.15)
            self._pacman_install(job, pk)
        aur = tweaks.missing_aur(on_ids, tws)
        if aur:
            helper = aur_helper()
            self._step(job, "Getting from the AUR: " + ", ".join(aur), 0.35)
            if helper:
                flags = (["--skipreview"] if helper == "paru"
                         else ["--answerdiff", "None", "--answerclean", "None", "--answeredit", "None"])
                self._cmd(job, [helper, "-S", "--needed", "--noconfirm", "--sudo", self._sudo] + flags +
                          ["aur/" + a for a in aur], check=False)
            else:
                for a in aur:
                    self._makepkg(job, a)
        if "psd" in job.changes:
            self._step(job, "Browser in RAM", 0.5)
            err = "" if DRYRUN else tweaks.psd_set(job.changes["psd"])
            if err:
                self._ui(self.listener.job_log, job, "psd: " + err)
        plan = "" if DRYRUN else tweaks.write_plan(job.changes)
        if plan or DRYRUN:
            self._step(job, "Changing the settings", 0.6)
            code = self._cmd(job, self._root([ACTION, "tweaks-apply", plan or "/run/user/0/plundergear-tweaks-0.json"]),
                             check=False)
            if "fish" in job.changes and not DRYRUN:
                self._shell_changed()
            if not DRYRUN:
                tweaks.changed_by_user(job.changes)          # looked after from now on (tweaks.drifted)
            if code != 0 and not DRYRUN:
                raise JobError("Some settings didn't change - the Log shows which.")
        elif not DRYRUN:
            tweaks.changed_by_user(job.changes)
        self._step(job, "Done", 1.0)

    def _shell_changed(self):
        """fish on/off: the terminal commands written for the shell now in use, and the session's SHELL
        set, so terminals started from now on (Konsole reads $SHELL) open the new one without a new login."""
        from plundergear import aliases
        try:
            aliases.refresh()
        except Exception:                                  # noqa: BLE001 - the setting itself is done
            pass
        try:
            from plundergear import look
            look.shells_follow()                           # PlunderOS' terminal welcome and prompt in fish too
        except Exception:                                  # noqa: BLE001 - the setting itself is done
            pass
        import pwd
        sh = pwd.getpwuid(os.getuid()).pw_shell
        os.environ["SHELL"] = sh
        for cmd in (["systemctl", "--user", "set-environment", f"SHELL={sh}"],
                    ["dbus-update-activation-environment", "--systemd", f"SHELL={sh}"]):
            try:
                subprocess.run(cmd, capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass

    def _snapper(self, job: Job):
        from plundergear import drydock
        st = drydock.snap_state()
        self._step(job, "Getting Snapper", 0.1)
        self._pacman_install(job, drydock.snap_packages(st))
        self._step(job, "Setting it up and taking the first snapshot", 0.7)
        self._cmd(job, self._root([ACTION, "snapper-setup"]))
        self._step(job, "Done", 1.0)

    def _layers(self, job: Job, refs: List[str], add: bool):
        """Vulkan layer extensions for Flatpak launchers (flatpak_layers.py): the versions Flathub has.
        A layer can lag a few days behind a new runtime - then it says so instead of failing."""
        from plundergear import flatpak_layers
        if add:
            self._ensure_flathub(job)
            self._step(job, "Asking Flathub", 0.05)
            there = refs if DRYRUN else [r for r in refs if flatpak_layers.on_flathub(r)]
            if not there:
                raise JobError("Flathub doesn't have it for your launcher's version yet (" +
                               ", ".join(r.rsplit("/", 1)[-1] for r in refs) + ") - try again in a few days.")
            self._cmd(job, ["flatpak", "install", "--system", "-y", "--noninteractive", "flathub"] + there)
            late = [r for r in refs if r not in there]
            if late:
                job.message = ("Flathub doesn't have the " + ", ".join(r.rsplit("/", 1)[-1] for r in late) +
                               " version yet - the rest is in.")
        else:
            self._cmd(job, ["flatpak", "uninstall", "--system", "-y", "--noninteractive"] + refs)
        self._step(job, "Done", 1.0)

    def _install(self, job: Job):
        s, pick = job.source, job.entry.pick
        self._step(job, "Getting ready", 0.02)
        upgrade = self._ensure_multilib(job) if pick and pick.multilib else False
        if pick and pick.headers:
            from plundergear.gaming import kernel_headers
            self._step(job, "Getting your kernel's headers (drivers are built against them)", 0.1)
            self._pacman_install(job, [kernel_headers(), "dkms"], upgrade)
            upgrade = False
        if s.kind == "github":
            self._github(job, s.name)
        elif s.kind == "pacman":
            self._pacman_install(job, [s.name] + (pick.extra if pick else []), upgrade)
            upgrade = False
            if pick and pick.extra_aur:                 # its AUR parts (firmware, 32-bit layer) all the same
                self._extra_aur(job, pick.extra_aur)
        elif s.kind == "flatpak":
            self._ensure_flathub(job)
            self._cmd(job, ["flatpak", "install", "--system", "-y", "--noninteractive", "flathub", s.name])
            if pick and pick.extra:
                self._pacman_install(job, pick.extra, upgrade)
                upgrade = False
        elif s.kind == "aur":
            from plundergear.cargo_index import aur_prefer_bin
            # picked by hand in Cargo's variant window: as picked; else the -bin when there is one
            name = s.name if job.action != "install" or getattr(job, "aur_picked", False) else aur_prefer_bin(s.name)
            if name != s.name:
                job.log.append(f"{name}: the ready-made build of {s.name} - nothing to compile")
                self._ui(self.listener.job_log, job, job.log[-1])
            helper = aur_helper()
            if helper:
                flags = (["--skipreview"] if helper == "paru"
                         else ["--answerdiff", "None", "--answerclean", "None", "--answeredit", "None"])
                if upgrade:
                    self._pacman_install(job, [], True)
                    upgrade = False
                # aur/: the AUR package itself - a bare name lets the helper take a repository package that
                # provides it (plain Arch: pfetch from the AUR became extra's pfetch-rs, VM 11-26)
                self._cmd(job, [helper, "-S", "--needed", "--noconfirm", "--sudo", self._sudo] + flags +
                          ["aur/" + name])
            else:
                self._makepkg(job, name)
            if pick and pick.extra_aur:
                self._extra_aur(job, pick.extra_aur)
            if pick and pick.extra:
                self._pacman_install(job, pick.extra, upgrade)
        if pick and pick.id in POST_ACTIONS:
            self._step(job, "Setting it up", 0.98)
            self._cmd(job, self._root([ACTION, POST_ACTIONS[pick.id]]))
        self._step(job, "Done", 1.0)

    def _extra_aur(self, job: Job, names: List[str]):
        """A pick's AUR extras: from a repository when one has them (CachyOS / Chaotic-AUR build many),
        the rest from the AUR - with yay / paru, else makepkg one by one."""
        repo = [n for n in names if subprocess.run(["pacman", "-Si", n], capture_output=True).returncode == 0]
        if repo:
            self._pacman_install(job, repo)
        rest = [n for n in names if n not in repo]
        if not rest:
            return
        helper = aur_helper()
        if helper:
            flags = (["--skipreview"] if helper == "paru"
                     else ["--answerdiff", "None", "--answerclean", "None", "--answeredit", "None"])
            self._cmd(job, [helper, "-S", "--needed", "--noconfirm", "--sudo", self._sudo] + flags +
                      ["aur/" + n for n in rest])
        else:
            for n in rest:
                self._makepkg(job, n)

    def _proton(self, job: Job):
        """A Proton release into PlunderGear's store, as its family's "Latest" (the name games are set to),
        hardlinked into every launcher's folder - proton_store does the careful part."""
        from plundergear import proton_store
        self.proton_cancel = threading.Event()
        names = {"download": "Downloading", "check": "Checking the download", "unpack": "Unpacking"}

        def progress(stage, done, total):
            frac = None
            if stage == "download" and total:
                frac = 0.05 + 0.75 * done / total
                text = f"Downloading  {done / 2**20:.0f} of {total / 2**20:.0f} MB"
            else:
                text = names.get(stage, stage)
                frac = {"check": 0.82, "unpack": 0.88}.get(stage)
            self._step(job, text, frac)

        if DRYRUN:
            self._cmd(job, ["true"])
            return
        try:
            _build, placed = proton_store.install(job.release, latest=getattr(job, "latest", True),
                                                  progress=progress, cancel=self.proton_cancel)
        except proton_store.Cancelled:
            raise Cancelled()
        except proton_store.ProtonError as e:
            raise JobError({"space": "There is not enough free disk space.",
                            "checksum": "The download came through damaged - try again.",
                            "newer": "A newer version is already your Latest - nothing was changed.",
                            }.get(getattr(e, "kind", ""), f"It did not work: {e}"))
        job.message = "" if placed else "A game is running on the old one - the new one goes in when it ends."
        self._step(job, "Done", 1.0)

    def _ensure_flathub(self, job: Job):
        if not shutil.which("flatpak") and not DRYRUN:        # CachyOS, Arch: not there by default
            self._step(job, "Getting Flatpak", 0.03)
            self._pacman_install(job, ["flatpak"])
        try:
            remotes = subprocess.run(["flatpak", "remotes", "--system", "--columns=name"], capture_output=True,
                                     text=True, timeout=20).stdout.split()
        except (OSError, subprocess.SubprocessError):
            remotes = []
        if "flathub" not in remotes and not DRYRUN:
            self._step(job, "Adding Flathub", 0.05)
            self._cmd(job, ["flatpak", "remote-add", "--system", "--if-not-exists", "flathub", FLATHUB_URL])

    def _github(self, job: Job, name: str):
        """A program from its own GitHub repository: the PKGBUILD of the newest release, built
        with makepkg (the way its README says) - PlunderHub isn't in the AUR."""
        import json
        repo = GITHUB_REPOS[name]
        self._step(job, "Getting the build tools", 0.05)
        self._pacman_install(job, ["base-devel"])
        self._step(job, "Finding the newest version", 0.15)
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                         headers={"User-Agent": "PlunderGear", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                tag = json.load(r)["tag_name"]
        except (OSError, ValueError, KeyError) as e:
            from plundergear.self_update import limited_till
            t = limited_till(e)
            if t:
                raise JobError(f"GitHub has had too many requests from your network - try again after {t}.")
            raise JobError(f"GitHub did not answer - check the internet connection. ({e})")
        work = Path(tempfile.mkdtemp(prefix="plundergear-gh-"))
        try:
            url = f"https://raw.githubusercontent.com/{repo}/{tag}/PKGBUILD"
            job.log.append(f"GET {url}")
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "PlunderGear"}),
                                            timeout=30) as r:
                    (work / "PKGBUILD").write_bytes(r.read())
            except OSError as e:
                raise JobError(f"The download did not work - check the internet connection. ({e})")
            conf = work / "makepkg.conf"
            conf.write_text(f"source /etc/makepkg.conf\nPACMAN_AUTH=({self._sudo})\n")
            self._step(job, f"Building {tag} on your computer", 0.4)
            self._cmd(job, ["makepkg", "-si", "--noconfirm", "--needed", "--config", str(conf)], cwd=str(work))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # -- System -> Reinstall (user 12-01)
    def _reinstall(self, job: Job):
        """job.items = {"pacman": [...], "aur": [...], "flatpak": [...]} from the backup, job.target = its
        unpacked folder, job.parts = the settings' ids to put back. A package the repositories don't have is
        looked for in the AUR; what can't be had is listed in job.missing - the rest goes on."""
        from plundergear import reinstall
        job.missing = []
        job.phases = {}                          # phase -> "wait" / "run" / "done" / "skip" (Reinstall page)
        job.overall = 0.0

        def phase(name, state, overall=None, note=""):
            job.phases[name] = state
            if note:
                job.phases[name + ":note"] = note
            if overall is not None:
                job.overall = overall
        wanted = job.items.get("pacman", []) + job.items.get("aur", [])
        if any(n.startswith("lib32-") for n in wanted):         # the old system had 32-bit packages: on here too
            self._step(job, "Switching on 32-bit packages (multilib)", 0.01)
            self._ensure_multilib(job)
        # a fresh install's package lists are old: installing on them fails (VM test 12-02) - up to date first
        if not DRYRUN:
            self._step(job, "Bringing this system up to date first", 0.01)
            self._cmd(job, self._root(["pacman", "-Syu", "--noconfirm"]), check=False)
        repo_names = reinstall.repo_names()
        have = set(subprocess.run(["pacman", "-Qq"], capture_output=True, text=True).stdout.split())
        if wanted:                          # what an installed package provides counts too (yay-bin gives yay)
            unmet = set(subprocess.run(["pacman", "-T"] + wanted, capture_output=True, text=True).stdout.split())
            have |= {n for n in wanted if n not in unmet}
        # another distro than the saved one (user 12-02): this system's repositories first, the old distro's own
        # tools left out, the AUR asked which it has (another package of the same program too)
        self._step(job, "Looking where each program comes from here", 0.02)
        route = reinstall.route_programs(job.items.get("pacman", []), job.items.get("aur", []), repo_names, have)
        repo, aur = route["repo"], route["aur"]
        if any(n == "steam" or n.startswith("lib32-") for n in repo + aur):
            drv = [n for n in reinstall.gpu_vulkan_packages() if n in repo_names and n not in have]
            repo = drv + [n for n in repo if n not in drv]
        job.missing_why = dict(route["missing"])
        job.missing.extend(route["missing"])
        flat_all = job.items.get("flatpak", [])
        for name, todo in (("repo", repo), ("aur", aur), ("flatpak", flat_all), ("files", job.parts)):
            phase(name, "wait" if todo else "skip")
        if repo:
            phase("repo", "run", 0.02, f"{len(repo)} programs")
            self._step(job, f"Installing {len(repo)} program{'s' if len(repo) != 1 else ''} from the repositories", 0.05)
            code = self._cmd(job, self._root(["pacman", "-S", "--needed", "--noconfirm"] + repo), check=False)
            if code != 0:
                # one that clashes with the new system's own takes the others down with it: one by one then
                for i, n in enumerate(repo):
                    job.overall = 0.02 + 0.33 * i / len(repo)
                    self._step(job, f"Installing {n}", 0.05 + 0.3 * i / len(repo))
                    start = len(job.log)
                    code = self._cmd(job, self._root(["pacman", "-S", "--needed", "--noconfirm", n]), check=False)
                    # it clashes with a package this system only has as a dependency (CachyOS' jack2 for
                    # pipewire-jack, VM test 12-02): that one may go - one the user put in never does
                    m = next((re.search(r":: (\S+) and (\S+) are in conflict", l) for l in job.log[start:]
                              if " are in conflict" in l), None)
                    if code and m:
                        explicit = set(subprocess.run(["pacman", "-Qqe"], capture_output=True, text=True).stdout.split())
                        pair = [re.sub(r"-[^-]+-[^-]+$", "", x) for x in m.groups()]
                        old = [x for x in pair if x in have and x != n]
                        # only when the asked program itself is in the clash - never a dependency it pulls
                        # (mesa-git over mesa would swap the system's graphics driver)
                        if n in pair and old and not any(x in explicit for x in old):
                            start = len(job.log)
                            code = self._cmd(job, self._root(["pacman", "-S", "--needed", "--noconfirm", "--ask", "4",
                                                              n]), check=False)
                    if code:
                        job.missing.append(n)
                        err = [l for l in job.log[start:] if "error:" in l or " are in conflict" in l]
                        job.missing_why[n] = ("pacman: " + err[-1].split("error:", 1)[-1].strip()[:120]
                                              if err else "pacman could not install it here")
            phase("repo", "done", 0.35)
        if aur:
            phase("aur", "run", 0.35, f"0 of {len(aur)}")
            helper = aur_helper()
            if helper:                          # a fresh Manjaro / Garuda may come without the build tools
                self._pacman_install(job, ["base-devel", "git"])
            else:
                self._step(job, "Getting yay (it builds the AUR's programs)", 0.38)
                self._makepkg(job, "yay-bin")
                helper = aur_helper()
            flags = (["--skipreview"] if helper == "paru"
                     else ["--answerdiff", "None", "--answerclean", "None", "--answeredit", "None"])
            for i, n in enumerate(aur):
                phase("aur", "run", 0.35 + 0.4 * i / len(aur), f"{i + 1} of {len(aur)}: {n}")
                self._step(job, f"Building {n} from the AUR ({i + 1}/{len(aur)})", 0.4 + 0.3 * i / len(aur))
                if not helper or self._cmd(job, [helper, "-S", "--needed", "--noconfirm", "--sudo", self._sudo] + flags +
                                           ["aur/" + n], check=False):
                    job.missing.append(n)
                    job.missing_why[n] = ("the AUR build failed" + (" (Manjaro's packages come weeks after Arch's -"
                                          " try again later)" if reinstall.distro() == "manjaro" else ""))
        if aur:
            phase("aur", "done", 0.75, f"{len(aur)} built")
        flat = flat_all
        if flat:
            phase("flatpak", "run", 0.75, f"{len(flat)} apps")
            self._ensure_flathub(job)
            have_flat = set(subprocess.run(["flatpak", "list", "--app", "--columns=application"], capture_output=True,
                                           text=True).stdout.split()) if shutil.which("flatpak") else set()
            for i, n in enumerate(flat):
                if n in have_flat:
                    continue
                self._step(job, f"Installing {n} from Flathub ({i + 1}/{len(flat)})", 0.72 + 0.15 * i / len(flat))
                if self._cmd(job, ["flatpak", "install", "--system", "-y", "--noninteractive", "flathub", n],
                             check=False):
                    job.missing.append(n)
                    job.missing_why[n] = "not on Flathub"
        if flat:
            phase("flatpak", "done", 0.9)
        if job.parts and job.target:
            phase("files", "run", 0.9)
            self._step(job, "Putting your settings back", 0.88)
            if not DRYRUN:
                job.result = reinstall.restore_files(Path(job.target), list(job.parts),
                                                     lambda t, f: self._step(job, t, 0.88 + 0.1 * f))
            phase("files", "done")
        job.overall = 1.0
        self._step(job, "Done", 1.0)

    def _makepkg(self, job: Job, name: str):
        """An AUR package without yay/paru (how yay or paru itself gets installed on plain Arch)."""
        self._step(job, "Getting the build tools", 0.05)
        self._pacman_install(job, ["base-devel", "git"])
        work = Path(tempfile.mkdtemp(prefix="plundergear-aur-"))
        try:
            self._step(job, "Getting the source", 0.2)
            base = aur_pkgbase(name)
            url = AUR_SNAPSHOT.format(name=base)
            job.log.append(f"GET {url}")
            req = urllib.request.Request(url, headers={"User-Agent": "PlunderGear"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r, open(work / "snap.tar.gz", "wb") as f:
                    shutil.copyfileobj(r, f)
            except OSError as e:
                raise JobError(f"The download did not work - check the internet connection. ({e})")
            with tarfile.open(work / "snap.tar.gz") as tar:
                tar.extractall(work, filter="data")
            # makepkg reads PACMAN_AUTH only from its config
            conf = work / "makepkg.conf"
            conf.write_text(f"source /etc/makepkg.conf\nPACMAN_AUTH=({self._sudo})\n")
            self._cmd(job, ["makepkg", "-si", "--noconfirm", "--needed", "--config", str(conf)], cwd=str(work / base))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _aur_put_in(self, job: Job, names: List[str], remove: List[str], at: float = 0.2):
        """AUR packages built here as the user (makepkg, nothing installed yet), then put in as root in one go -
        in place of `remove` (CachyOS's build of the same program): yay / paru can't do that, they see the
        repository's package and keep it (firstaid_root.aur_install)."""
        from plundergear import firstaid
        if DRYRUN:
            return
        self._pacman_install(job, ["base-devel", "git"])
        work = Path(tempfile.mkdtemp(prefix="plundergear-aur-"))
        os.chmod(work, 0o755)                      # root reads the built files
        try:
            conf = work / "makepkg.conf"
            conf.write_text(f"source /etc/makepkg.conf\nPACMAN_AUTH=({self._sudo})\nPKGDEST={work}/out\n")
            (work / "out").mkdir()
            for i, name in enumerate(names):
                self._step(job, f"Building {name} from the AUR", at + 0.5 * i / max(len(names), 1))
                base = aur_pkgbase(name)
                url = AUR_SNAPSHOT.format(name=base)
                job.log.append(f"GET {url}")
                req = urllib.request.Request(url, headers={"User-Agent": "PlunderGear"})
                try:
                    with urllib.request.urlopen(req, timeout=60) as r, open(work / f"{name}.tar.gz", "wb") as f:
                        shutil.copyfileobj(r, f)
                except OSError as e:
                    raise JobError(f"The download did not work - check the internet connection. ({e})")
                with tarfile.open(work / f"{name}.tar.gz") as tar:
                    tar.extractall(work, filter="data")
                self._cmd(job, ["makepkg", "-s", "-f", "--noconfirm", "--needed", "--config", str(conf)],
                          cwd=str(work / base))
            files = sorted(str(f) for f in (work / "out").iterdir() if ".pkg.tar." in f.name
                           and not f.name.endswith(".sig") and "-debug-" not in f.name)
            if not files:
                raise JobError("Nothing was built - the Log shows why.")
            self._step(job, "Putting it in", at + 0.55)
            plan = firstaid.write_plan({"cachyos": "aur-install", "files": files, "remove": remove})
            if self._cmd(job, self._root([ACTION, "firstaid-apply", plan]), check=False) != 0:
                raise JobError("It didn't go in - the Log shows why. Your programs are as they were.")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # -- removing
    def _remove(self, job: Job):
        s = job.source
        self._step(job, "Getting ready", 0.05)
        deps = getattr(job, "with_deps", False)
        if s.kind == "flatpak":
            # for everybody, or only for this user (flatpak install --user): from where it is
            for scope in flatpak_scopes(s.name):
                self._cmd(job, ["flatpak", "uninstall", scope, "-y", "--noninteractive", s.name])
                if deps:
                    self._cmd(job, ["flatpak", "uninstall", scope, "--unused", "-y", "--noninteractive"],
                              check=False)
        else:
            # only the program by default (what it brought along stays - Clean-up shows it later);
            # with_deps: -s takes what only it needed too. Config files it changed stay as .pacsave
            self._cmd(job, self._root(["pacman", "-Rs" if deps else "-R", "--noconfirm", s.name]))
        self._step(job, "Done", 1.0)
