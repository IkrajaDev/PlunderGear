# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""What PlunderGear's panel buttons ask for, without a window: `plundergear --panel <command>`.

    closegame                       the Close the game shortcut: 1st press says which game, a 2nd within 4 s
                                    closes it (Steam's game tree, Proton / Wine processes)
    gamemode on | off | toggle | status      Game mode: the performance power profile + Do not disturb + Keep awake (the
                                    same units as those buttons), all put back as they were when it goes off
    snapshot-info                   JSON for the Snapshot button: {on, allowed, timeshift, count, last, when}
    snapshot <name>                 takes one (the system + every ticked place), like Snapshots -> Take one now
    clean-list                      JSON for the Clean-up button: what can go and how much it frees
    clean id,id,...                 cleans those (one password if a part needs it); progress in clean.json
    desk-tidy ANCHOR | all          a desktop widget's place closes its gaps (the widget asks: height changed /
                                    taken off)
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

RUN = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "plundergear"
GAME = RUN / "gamemode.json"
CLEAN = RUN / "clean.json"
UNITS = {"dnd": ("plundergear-dnd", ["kde-inhibit", "--notifications", "sleep", "infinity"]),
         "awake": ("plundergear-keepawake", ["kde-inhibit", "--power", "--screenSaver", "sleep", "infinity"])}


def _run(cmd) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def _active(unit: str) -> bool:
    return _run(["systemctl", "--user", "is-active", "--quiet", unit]).returncode == 0


def _profile() -> str:
    return _run(["powerprofilesctl", "get"]).stdout.strip() if shutil.which("powerprofilesctl") else ""


def gamemode(cmd: str) -> int:
    if cmd == "status":
        return 0 if GAME.exists() else 1
    if cmd == "toggle":                      # the shortcut: says what it did (no button to look at)
        on = not GAME.exists()
        gamemode("on" if on else "off")
        # KDE's on-screen sign (like the volume's), not a notification: Do not disturb held the "on" one back
        # and let it out together with the "off" one (user 12-01)
        if _osd("speedometer", "Game mode on" if on else "Game mode off"):
            return 0
        if not on:
            _notify("Game mode off", "Everything is back as it was", "speedometer")
        return 0
    if cmd == "on":
        if GAME.exists():
            return 0
        state = {"profile": _profile(), "started": []}
        if state["profile"] and state["profile"] != "performance":
            if "performance" in _run(["powerprofilesctl", "list"]).stdout:
                _run(["powerprofilesctl", "set", "performance"])
        for key, (unit, argv) in UNITS.items():
            if not _active(unit) and shutil.which(argv[0]):
                if _run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}"] + argv).returncode == 0:
                    state["started"].append(key)
        RUN.mkdir(parents=True, exist_ok=True)
        GAME.write_text(json.dumps(state))
        return 0
    if cmd == "off":
        try:
            state = json.loads(GAME.read_text())
        except (OSError, ValueError):
            state = {}
        before = state.get("profile", "")
        if before and before != _profile():
            _run(["powerprofilesctl", "set", before])
        for key in state.get("started", []):         # only what game mode switched on goes off
            _run(["systemctl", "--user", "stop", UNITS[key][0]])
        try:
            GAME.unlink()
        except OSError:
            pass
        return 0
    return 2


def _osd(icon: str, text: str) -> bool:
    """KDE Plasma's on-screen display (no notification, no history); False = not there."""
    from plundergear.i18n import tr
    try:
        return subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.plasmashell", "--object-path",
                               "/org/kde/osdService", "--method", "org.kde.osdService.showText", icon, tr(text)],
                              capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _notify(title: str, body: str, icon: str):
    try:
        from plundergear.i18n import tr                     # a notification is no GTK widget: translated here
        subprocess.Popen(["notify-send", "-a", "PlunderGear", "-i", icon, "--", tr(title), tr(body)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def _procs():
    """This user's processes: {pid: (ppid, argv)}."""
    out = {}
    uid = os.getuid()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid:
                continue
            argv = [a.decode(errors="replace") for a in (d / "cmdline").read_bytes().split(b"\0") if a]
            ppid = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        out[int(d.name)] = (ppid, argv)
    return out


def _steam_name(appid: str) -> str:
    for lib in (Path.home() / ".local/share/Steam/steamapps", Path.home() / ".steam/steam/steamapps",
                Path.home() / ".var/app/com.valvesoftware.Steam/data/Steam/steamapps"):
        try:
            for line in (lib / f"appmanifest_{appid}.acf").read_text(errors="replace").splitlines():
                if line.strip().startswith('"name"'):
                    return line.split('"')[3]
        except (OSError, IndexError):
            continue
    return ""


def running_game():
    """(name, pids) of what runs as a game now: a Steam game's tree (its reaper ... SteamLaunch AppId=N) and
    every Proton / Wine process (.exe, wineserver, wine preloaders)."""
    ps = _procs()
    kids = {}
    for pid, (ppid, _a) in ps.items():
        kids.setdefault(ppid, []).append(pid)
    pids, name = set(), ""
    for pid, (_pp, argv) in ps.items():
        line = " ".join(argv)
        if "SteamLaunch" in line and "AppId=" in line and os.path.basename(argv[0]) == "reaper":
            appid = line.split("AppId=", 1)[1].split()[0]
            name = name or _steam_name(appid)
            todo = [pid]
            while todo:
                p = todo.pop()
                pids.add(p)
                todo += kids.get(p, [])
    for pid, (_pp, argv) in ps.items():
        first = os.path.basename(argv[0].replace("\\", "/")) if argv else ""
        if first.lower().endswith(".exe") or first in ("wineserver", "wine64-preloader", "wine-preloader",
                                                       "wine64", "wine"):
            pids.add(pid)
            if not name and first.lower().endswith(".exe") and first.lower() not in (
                    "services.exe", "winedevice.exe", "explorer.exe", "plugplay.exe", "svchost.exe",
                    "rpcss.exe", "conhost.exe", "tabtip.exe", "steam.exe", "start.exe"):
                name = first[:-4]
    pids.discard(os.getpid())
    return name or "the game", sorted(pids)


def closegame() -> int:
    import signal
    stamp = RUN / "closegame"
    name, pids = running_game()
    if not pids:
        _notify("No game is running", "Close the game found nothing to close", "input-gamepad")
        return 0
    try:
        armed = time.time() - stamp.stat().st_mtime < 4
    except OSError:
        armed = False
    if not armed:                            # a first press only asks - a slip of the finger closes nothing
        RUN.mkdir(parents=True, exist_ok=True)
        stamp.touch()
        _notify(f"Close {name}?", "Press the same keys again within 4 seconds to close it", "process-stop")
        return 0
    try:
        stamp.unlink()
    except OSError:
        pass
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in pids:
            try:
                os.kill(p, sig)
            except OSError:
                pass
        if sig == signal.SIGTERM:
            time.sleep(2)
            pids = [p for p in pids if Path(f"/proc/{p}").exists()]
            if not pids:
                break
    _notify(f"{name} closed", "Its Proton / Wine processes too", "process-stop")
    return 0


def snapshot_info() -> int:
    from plundergear import drydock
    st = drydock.snap_state()
    snaps = st.snapshots or []
    last = snaps[-1] if snaps else None
    print(json.dumps({"on": st.on, "allowed": st.allowed, "timeshift": st.timeshift and not st.on,
                      "count": len(snaps), "last": last.description if last else "",
                      "when": last.date if last else ""}))
    return 0


def snapshot(name: str) -> int:
    from plundergear import drydock
    ok, msg = drydock.take_snapshot(name or "Taken from the panel")    # tells an open window by itself
    from plundergear.i18n import tr
    print("OK" if ok else "ERROR " + tr(msg or ""))
    return 0 if ok else 1


def clean_list() -> int:
    from plundergear import drydock
    from plundergear.i18n import tr                     # with sizes and names in them: the button can't look them up
    items = drydock.measure() or []
    print(json.dumps([{"id": i.id, "title": tr(i.title), "text": tr(i.text), "size": i.size, "default": i.default,
                       "warn": tr(i.warn or ""), "root": i.root} for i in items]))
    return 0


def clean(ids) -> int:
    """Clean-up -> Clean up, without a window: the same job, its progress in CLEAN (the widget reads it)."""
    import fcntl
    from gi.repository import GLib
    from plundergear import drydock
    from plundergear.cargo_index import Entry, SourceRef
    from plundergear.installer import Installer, Job
    from plundergear.tray_update import Status, touch_stamp
    RUN.mkdir(parents=True, exist_ok=True)
    lock = open(RUN / "clean.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 3
    st = Status(CLEAN)
    st.set(force=True, step="Measuring")
    items = [i for i in (drydock.measure() or []) if i.id in ids]
    if not items:
        st.set(force=True, state="done", step="Done", frac=1.0, finished=time.time(), message="Nothing to clean.")
        return 0
    before = drydock.footprint({i.id for i in items})
    job = Job("clean", Entry(key="dry:clean", name="clean-up", icon_name="edit-clear-all"),
              SourceRef("pacman", "clean"))
    job.items = items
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
        def job_log(self, j, line): st.log(line)
        def job_finished(self, j): pass
        def queue_changed(self): pass
        def queue_idle(self): loop.quit()

    inst = Installer(Listener())
    inst.add(job)
    loop.run()
    touch_stamp()
    if job.state == "done":
        freed = max(0, before - drydock.footprint({i.id for i in items}))
        msg = f"{_size(freed)} freed." if freed else "Cleaned up."
        st.set(force=True, state="done", step="Done", frac=1.0, finished=time.time(), message=msg)
        return 0
    st.set(force=True, state="failed", finished=time.time(),
           message=job.message or ("Stopped." if job.state == "cancelled" else "The clean-up did not finish."))
    return 1


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def main(argv) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "gamemode" and len(argv) > 1:
        return gamemode(argv[1])
    if cmd == "snapshot-info":
        return snapshot_info()
    if cmd == "closegame":
        return closegame()
    if cmd == "clean-list":
        return clean_list()
    if cmd == "clean" and len(argv) > 1:
        return clean([x for x in argv[1].split(",") if x])
    if cmd == "clean-clear":
        try:
            CLEAN.unlink()
        except OSError:
            pass
        return 0
    if cmd == "snapshot":
        return snapshot(" ".join(argv[1:]).strip())
    if cmd == "desk-tidy":                 # a desktop widget's height changed / one was taken off (user 12-09)
        from plundergear import desk_widgets
        nums = [int(x) for x in argv[2:4] if x.isdigit()]
        return desk_widgets.tidy(argv[1] if len(argv) > 1 else "all", *nums)
    print(__doc__)
    return 2
