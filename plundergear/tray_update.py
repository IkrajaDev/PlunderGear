# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The PlunderGear Update's "Update all", without a window:
`plundergear --tray update [--force] [--pacman a,b --aur N --flatpak N]` (what the widget found - else looked up).

Same steps as Dry dock -> Update everything (installer.Installer, one password through the desktop's own
password window), run as its own systemd --user unit by the tray widget so a panel restart doesn't stop it.
How far it got goes to STATUS (JSON, read by the widget every second):
    state   running | done | failed | news (a new Arch news item asks for a manual step - nothing done) | busy
    step, frac, log (last lines), message, restart (a new kernel is in), stale (services on old files),
    news {title, link}, count (updates it started with), started, finished
At the end a desktop notification says how it went."""

import fcntl
import json
import os
import signal
import subprocess
import time
from pathlib import Path

RUN = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "plundergear"
STATUS = RUN / "tray-update.json"
LOCK = RUN / "tray-update.lock"
APP_STATUS = RUN / "app-update.json"   # PlunderGear's window updating: {"step", "frac"} - the widget shows it
STAMP = RUN / "updated"            # touched after any update (tray or window): the other side looks again
LIST = RUN / "updates-list.txt"    # the last found updates, by either side (user 12-06): "FROM app|widget <epoch>",
                                   # then P|name|old|new (Arch), A|... (AUR), F|... (Flatpak), ERROR|kind|text
_KIND = {"pacman": "P", "aur": "A", "flatpak": "F"}
LOG_LINES = 200


def touch_stamp():
    """An update (or install) just finished: the widget and an open PlunderGear window look again."""
    try:
        RUN.mkdir(parents=True, exist_ok=True)
        STAMP.touch()
    except OSError:
        pass


def share_updates(found: dict, who: str = "app"):
    """The window found these ({(kind, name): (old, new)}): the PlunderGear Update widget shows the same at once."""
    try:
        RUN.mkdir(parents=True, exist_ok=True)
        lines = [" ".join(("FROM", who, str(int(time.time()))))]
        for (kind, name), (old, new) in sorted(found.items()):
            if kind in _KIND:
                lines.append(f"{_KIND[kind]}|{name}|{old}|{new}")
        from plundergear import updates
        for kind in updates.ERRORS:                  # the widget then doesn't say "up to date" either
            lines.append("|".join(["ERROR", _KIND.get(kind, "P"), "could not be checked (no internet?)"]))
        tmp = LIST.with_suffix(f".{os.getpid()}")
        tmp.write_text("\n".join(lines) + "\n")
        tmp.replace(LIST)
    except OSError:
        pass


def look() -> int:
    """`--tray look`, the panel button's look: the same one as the window's (before 01-01 a shell script of its own:
    it missed some AUR programs and didn't notice when the AUR gave no answer). Prints the list, and shares it."""
    from plundergear import updates
    found = updates.check()
    share_updates(found, who="widget")
    print("\n".join(LIST.read_text().splitlines()[1:]))
    return 0


def shared_updates():
    """What the widget found last: (when, {(kind, name): (old, new)}), or None when the newest list is the
    window's own, unreadable, or a source could not be asked (a half list must not say 'up to date')."""
    try:
        lines = LIST.read_text().splitlines()
    except OSError:
        return None
    head = lines[0].split() if lines else []
    if len(head) != 3 or head[0] != "FROM" or head[1] != "widget":
        return None
    kinds = {v: k for k, v in _KIND.items()}
    out = {}
    for ln in lines[1:]:
        r = ln.split("|")
        if r[0] == "ERROR":
            return None
        if r[0] in kinds and len(r) >= 4:
            out[(kinds[r[0]], r[1])] = (r[2], r[3])
    try:
        return float(head[2]), out
    except ValueError:
        return None


_app_last = [0.0]
_app_done: list = []                   # names already put in by the window's run (the widget fades them out)


def app_progress(step: str = None, frac: float = None, done=False):
    """PlunderGear's window runs Update everything: say how far it is for the widget (at most 4x a second).
    done=True: the run is over; done="name": that package went in."""
    try:
        if done is True:
            APP_STATUS.unlink(missing_ok=True)
            _app_done.clear()
            return
        if done:
            _app_done.append(done)
        now = time.time()
        try:
            d = json.loads(APP_STATUS.read_text())
        except (OSError, ValueError):
            d = {"step": "Starting", "frac": 0.0}
        if step:
            from plundergear.i18n import tr
            d["step"] = tr(step)
        if frac is not None:
            d["frac"] = max(0.0, min(1.0, float(frac)))
        d["done"] = list(_app_done)
        if now - _app_last[0] < 0.25 and not step:
            return
        _app_last[0] = now
        RUN.mkdir(parents=True, exist_ok=True)
        tmp = APP_STATUS.with_suffix(".tmp")
        tmp.write_text(json.dumps(d))
        os.replace(tmp, APP_STATUS)
    except OSError:
        pass


def tray_state() -> str:
    """The tray's Update all: running / done / failed / news, '' when none (a dead run counts as none)."""
    try:
        d = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        return ""
    if d.get("state") == "running":
        try:                                          # its lock is free = the process is gone
            with open(LOCK, "w") as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(f, fcntl.LOCK_UN)
            return ""
        except OSError:
            return "running"
    return d.get("state", "")


class Status:
    def __init__(self, path: Path = None):
        self.path = path or STATUS
        self.d = {"state": "running", "step": "Starting", "frac": 0.0, "log": [], "message": "", "restart": False,
                  "stale": 0, "news": None, "count": 0, "started": time.time(), "finished": 0, "done": []}
        self._last = 0.0

    def set(self, force=False, **kw):
        self.d.update(kw)
        now = time.time()
        if force or now - self._last > 0.25:
            self._last = now
            self.write()

    def log(self, line: str):
        self.d["log"] = (self.d["log"] + [line])[-LOG_LINES:]
        self.set()

    def write(self):
        RUN.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        from plundergear.i18n import tr               # the panel button only looks up whole texts (no numbers in them)
        tmp.write_text(json.dumps(dict(self.d, step=tr(self.d["step"] or ""), message=tr(self.d["message"] or ""))))
        os.replace(tmp, self.path)


def _notify(title: str, body: str, icon: str = "system-software-update"):
    try:
        from plundergear.i18n import tr                     # a notification is no GTK widget: translated here
        subprocess.Popen(["notify-send", "-a", "PlunderGear", "-i", icon, "--", tr(title), tr(body)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def _known(argv) -> dict:
    """What the widget already found (user 12-01: no second look before Update all - it took too long):
    --pacman name,name  --aur N  --flatpak N   ->  {"pacman": [names], "aur": N, "flatpak": N}; {} = not given."""
    out = {}
    for i, a in enumerate(argv[:-1]):
        if a == "--pacman":
            out["pacman"] = [n for n in argv[i + 1].split(",") if n]
        elif a in ("--aur", "--flatpak") and argv[i + 1].isdigit():
            out[a[2:]] = int(argv[i + 1])
    return out


def update(force: bool = False, known: dict = None) -> int:
    from gi.repository import GLib
    from plundergear import drydock, updates
    from plundergear.cargo_index import Entry, SourceRef
    from plundergear.installer import Installer, Job, aur_helper, updated_name

    RUN.mkdir(parents=True, exist_ok=True)
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 3                                  # one is running already: the widget shows that one
    st = Status()
    st.set(force=True, step="Looking for updates")

    if not force:
        try:
            # the news PlunderGear / the last run already fetched (a day old at most) - no wait for the network
            manual = [n for n in drydock.news(ttl=86400) if n.new and n.manual]
        except Exception:
            manual = []
        if manual:
            st.set(force=True, state="news", step="", finished=time.time(),
                   news={"title": manual[0].title, "link": manual[0].link},
                   message=f"“{manual[0].title}” asks for a step by hand - read it before updating.")
            return 0

    if known:
        by_kind = {"pacman": known.get("pacman", []), "aur": ["?"] * known.get("aur", 0),
                   "flatpak": ["?"] * known.get("flatpak", 0)}
    else:
        by_kind = {}
        for (kind, name), (old, new) in updates.check().items():
            by_kind.setdefault(kind, []).append(name)
    parts = [k for k in ("pacman", "aur", "flatpak") if by_kind.get(k)]
    if "aur" in parts and not aur_helper():
        parts.remove("aur")
    if not parts:
        if not known and updates.failed():          # nothing found because nothing could be asked
            st.set(force=True, state="failed", finished=time.time(), count=0, message=updates.failed())
            _notify("Updates were not checked", updates.failed(), "dialog-error")
            return 1
        st.set(force=True, state="done", step="Done", frac=1.0, finished=time.time(), count=0,
               message="Everything is up to date.")
        return 0

    job = Job("update", Entry(key="dry:update", name="the system", icon_name="system-software-update"),
              SourceRef("pacman", "update"))
    job.parts = parts
    job.keyrings = [n for n in by_kind.get("pacman", []) if n in drydock.KEYRINGS]
    job.names = {k: [n for n in v if n != "?"] for k, v in by_kind.items()}
    count = sum(len(by_kind.get(k, [])) for k in parts)
    # PlunderGear's window (or anything else) is updating right now: wait for it, don't fail on the lock
    from plundergear.installer import STALE_LOCK_TEXT, pacman_lock
    waited = 0
    while waited < 1800:
        lock_state = pacman_lock()
        if lock_state == "free":
            break
        if lock_state == "stale":                # nothing holds it: it would never go (test 12-09)
            st.set(force=True, state="failed", finished=time.time(), message=STALE_LOCK_TEXT)
            _notify("The update did not start", STALE_LOCK_TEXT, "dialog-error")
            return 1
        st.set(force=waited == 0, step="Waiting for the other update to finish")
        time.sleep(2)
        waited += 2
    st.set(force=True, count=count, step="Waiting for your password")
    loop = GLib.MainLoop()

    class Listener:
        def job_started(self, j): st.set(force=True, step="Starting")
        def job_step(self, j, text, frac):
            kw = {}
            if text:
                kw["step"] = text
            if frac is not None:
                kw["frac"] = max(0.0, min(1.0, float(frac)))
            st.set(**kw)
        def job_log(self, j, line):
            name = updated_name(line)            # a package went in: the widget fades it out (user 12-09)
            if name and name not in st.d["done"]:
                st.d["done"].append(name)
            st.log(line)
        def job_finished(self, j): pass
        def queue_changed(self): pass
        def queue_idle(self): loop.quit()

    inst = Installer(Listener())
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: inst.cancel_current() or True)
    inst.add(job)
    loop.run()

    touch_stamp()
    restart = drydock.restart_needed()
    stale = len(getattr(job, "stale", []) or [])
    if job.state == "done":
        msg = f"{count} update{'s' if count != 1 else ''} installed." + (
            " Restart to start the new kernel." if restart else "")
        st.set(force=True, state="done", step="Done", frac=1.0, restart=restart, stale=stale,
               finished=time.time(), message=msg)
        _notify("System updated", msg)
        return 0
    msg = job.message or ("Stopped." if job.state == "cancelled" else "The update did not finish.")
    if job.conflicts:
        msg += " Open PlunderGear to solve it."
    st.set(force=True, state="failed", restart=restart, finished=time.time(), message=msg)
    _notify("The update did not finish", msg, "dialog-error")
    return 1


def main(argv) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "update":
        return update(force="--force" in argv[1:], known=_known(argv[1:]))
    if cmd == "look":
        return look()
    if cmd == "clear":                     # the widget's "OK" on a finished run
        try:
            STATUS.unlink()
        except OSError:
            pass
        return 0
    print("plundergear --tray update [--force] [--pacman a,b --aur N --flatpak N] | look | clear")
    return 2
