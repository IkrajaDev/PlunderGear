# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""PlunderGear's own updates (user 12-06, like PlunderHub's Auto update; makepkg only).

Looking: GitHub's latest release, at start and every 6 hours while the app runs (Settings > General can turn
it off). A newer one is written to ~/.cache/plundergear/app-update.json - the sidebar, Settings > System and
the tray icon's popup show it from there.

Installing, the same way this copy was installed:
  - /usr/lib/plundergear   the package: the release's source tarball (sha256 checked against GitHub's), its
                           PKGBUILD built with makepkg as the user, `pkexec pacman -U` - one password.
  - a git checkout         `git pull --ff-only`.
Anything else gets no Auto update (guessing how to replace files we didn't put there breaks installs).

PLUNDERGEAR_RELEASES_API=<url> (tests): another place answering like api.github.com/repos/<repo>/releases.
Nothing here touches GTK: run it in a thread, progress goes out through callbacks."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from plundergear.constants import APP_VERSION, GITHUB_REPO

METHOD_PACMAN, METHOD_GIT, METHOD_UNSUPPORTED = "pacman", "git", "unsupported"
STEP_DOWNLOAD, STEP_BUILD, STEP_INSTALL, STEP_PULL = "download", "build", "install", "pull"
STEP_TEXT = {STEP_DOWNLOAD: "Downloading", STEP_BUILD: "Building the package", STEP_INSTALL: "Installing",
             STEP_PULL: "Getting the new version"}
_WEIGHTS = {STEP_DOWNLOAD: 0.25, STEP_BUILD: 0.5, STEP_INSTALL: 0.25, STEP_PULL: 1.0}
_MAKEPKG_MILESTONES = (("Retrieving sources", 0.10), ("Extracting sources", 0.25), ("Entering fakeroot", 0.45),
                       ("Starting package()", 0.55), ("Tidying install", 0.70), ("Creating package", 0.85),
                       ("Finished making", 1.00))
PACMAN_ROOT = Path("/usr/lib/plundergear")
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plundergear" / "app-update.json"
CHECK_EVERY = 6 * 3600
CHECK_OPENED = 10 * 60                       # the window comes to the front: the last answer may be this old


def api_base() -> str:
    return (os.environ.get("PLUNDERGEAR_RELEASES_API") or f"https://api.github.com/repos/{GITHUB_REPO}/releases").rstrip("/")


# ------------------------------------------------------------------ versions
def _key(v: str) -> Optional[Tuple[int, ...]]:
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(remote: str, local: str = APP_VERSION) -> bool:
    r, l = _key(remote), _key(local)
    return bool(r and l and r > l)


limited = ""                                 # "17:03": GitHub refuses this network's requests until then
limited_end = 0.0                            # the same as time.time()


def limited_till(e: BaseException) -> str:
    """GitHub answers 60 requests an hour from one address (everybody behind the same router together), then refuses:
    "HH:MM" when it answers again; "" = the request failed for another reason."""
    if not isinstance(e, urllib.error.HTTPError) or e.code not in (403, 429):
        return ""
    h = e.headers or {}
    try:
        if h.get("Retry-After"):
            till = time.time() + float(h["Retry-After"])
        elif h.get("X-RateLimit-Remaining") == "0" or e.code == 429:
            till = float(h.get("X-RateLimit-Reset") or time.time() + 3600)
        else:
            return ""
    except ValueError:
        till = time.time() + 3600
    global limited_end
    limited_end = till
    return time.strftime("%H:%M", time.localtime(till + 59))      # the next whole minute


def look_due(now: float, answered: float, tried: float, older_than: float) -> bool:
    """Time to look again? answered / tried = when the last look got an answer / was started. No answer yet: again
    after a minute; not while GitHub refuses this network's requests (it would only say no again)."""
    if now < limited_end or 0 <= now - tried < 60:
        return False
    return not 0 <= now - answered <= older_than      # (a clock set back counts as old)


def _get_json(url: str, timeout: int = 10) -> Optional[dict]:
    global limited
    limited = ""
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": "PlunderGear-update-check"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
            return data if isinstance(data, dict) else None
    except (urllib.error.URLError, OSError, ValueError) as e:
        limited = limited_till(e)
        return None


def _asset(data: dict, version: str) -> Tuple[str, str]:
    """The release's source tarball: its address and the sha256 GitHub lists for it ("" = not there)."""
    for a in data.get("assets") or []:
        if a.get("name") == f"plundergear-{version}.tar.gz" and a.get("browser_download_url"):
            d = str(a.get("digest") or "")
            return a["browser_download_url"], d[7:].lower() if d.startswith("sha256:") else ""
    return "", ""


# ------------------------------------------------------------------ looking
reached = True                               # the last look got an answer


def check() -> Optional[dict]:
    """GitHub's latest release; {version, current, notes, url, checked} when it is newer than this copy (also
    written to CACHE), None when not (CACHE cleared) or GitHub can't be reached (CACHE left as it was)."""
    global reached
    data = _get_json(api_base() + "/latest")
    reached = data is not None
    if data is None:
        return cached()
    tag = str(data.get("tag_name") or "")
    if data.get("draft") or data.get("prerelease") or not is_newer(tag):
        CACHE.unlink(missing_ok=True)
        return None
    asset, sha = _asset(data, tag.lstrip("v"))
    info = {"asset": asset, "sha256": sha, "version": tag.lstrip("v"), "tag": tag, "current": APP_VERSION, "notes": str(data.get("body") or ""),
            "url": str(data.get("html_url") or ""), "checked": int(time.time()),
            "date": str(data.get("published_at") or "")[:10]}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(info))
    tmp.replace(CACHE)
    return info


NOTES_CACHE = CACHE.with_name("app-notes.json")


def all_notes() -> List[dict]:
    """Every release's Captain's Log, newest first: [{version, notes, date, url}] (user 12-15: Settings opens it
    any time). GitHub once, then what it said last time when it can't be reached."""
    global limited
    limited = ""
    try:
        req = urllib.request.Request(api_base() + "?per_page=30", headers={
            "Accept": "application/vnd.github+json", "User-Agent": "PlunderGear-update-check"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.load(resp)
        out = [{"version": str(r.get("tag_name") or "").lstrip("v"), "notes": str(r.get("body") or ""),
                "date": str(r.get("published_at") or "")[:10], "url": str(r.get("html_url") or "")}
               for r in data if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")
               and _key(str(r.get("tag_name") or ""))]
        out.sort(key=lambda r: _key(r["version"]), reverse=True)
        try:
            NOTES_CACHE.parent.mkdir(parents=True, exist_ok=True)
            NOTES_CACHE.write_text(json.dumps(out))
        except OSError:
            pass
        return out
    except (urllib.error.URLError, OSError, ValueError, TypeError) as e:
        limited = limited_till(e)
        try:
            got = json.loads(NOTES_CACHE.read_text())
            return got if isinstance(got, list) else []
        except (OSError, ValueError):
            return []


def cached() -> Optional[dict]:
    """What the last look found - only while it is still newer than this copy (after an update it isn't)."""
    try:
        info = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict) or not is_newer(str(info.get("version", ""))):
        CACHE.unlink(missing_ok=True)
        return None
    return info


def checking_on() -> bool:
    from plundergear import settings
    return bool(settings.get("update_check", True))


# ------------------------------------------------------------------ how this copy was installed
def package_root() -> Path:
    import plundergear
    return Path(plundergear.__file__).resolve().parent.parent


def install_method() -> str:
    root = package_root()
    if root == PACMAN_ROOT:
        return METHOD_PACMAN
    if (root / ".git").exists():
        return METHOD_GIT
    return METHOD_UNSUPPORTED


def missing_tools(method: str) -> List[str]:
    need = {METHOD_PACMAN: ("makepkg", "fakeroot", "pacman", "pkexec"), METHOD_GIT: ("git",)}.get(method, ())
    return [t for t in need if shutil.which(t) is None]


def steps_for(method: str) -> List[str]:
    return {METHOD_PACMAN: [STEP_DOWNLOAD, STEP_BUILD, STEP_INSTALL], METHOD_GIT: [STEP_PULL]}.get(method, [])


def overall(steps: List[str], step: str, frac: float) -> float:
    total = sum(_WEIGHTS[s] for s in steps) or 1.0
    before = 0.0
    for s in steps:
        if s == step:
            return (before + _WEIGHTS[s] * max(0.0, min(frac, 1.0))) / total
        before += _WEIGHTS[s]
    return 0.0


# ------------------------------------------------------------------ restarting into the new version
_RESTART = """\
import os, sys, time
pid = int(sys.argv[1])
def alive():
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False
end = time.monotonic() + 30
while alive() and time.monotonic() < end:
    time.sleep(0.1)
os.execv(sys.argv[2], sys.argv[2:])
"""


def spawn_restart() -> bool:
    """Starts PlunderGear again once this process is gone (single-instance: a new copy started now would only
    wake this one). The caller quits the app."""
    launcher = Path("/usr/bin/plundergear") if install_method() == METHOD_PACMAN else package_root() / "plundergear.py"
    if not launcher.exists():
        return False
    try:
        subprocess.Popen([sys.executable, "-c", _RESTART, str(os.getpid()), sys.executable, str(launcher)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
    except OSError:
        return False
    return True


# ------------------------------------------------------------------ installing
class UpdateError(Exception):
    def __init__(self, text: str, detail: str = ""):
        super().__init__(text)
        self.text, self.detail = text, detail


class Cancelled(Exception):
    pass


class Updater:
    """One update, start to finish: on_step(step), on_progress(step, fraction or None, status), on_log(line).
    run() returns on success, raises UpdateError / Cancelled. cancel() works until the install starts."""

    def __init__(self, tag: str, on_step: Callable[[str], None],
                 on_progress: Callable[[str, Optional[float], str], None], on_log: Callable[[str], None]):
        self.tag, self.method = tag, install_method()
        self._step, self._progress, self._log = on_step, on_progress, on_log
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self.cancellable = True

    def cancel(self):
        if not self.cancellable:
            return
        self._stop.set()
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                self._proc.terminate()

    def _check(self):
        if self._stop.is_set():
            raise Cancelled()

    def run(self):
        if self.method == METHOD_GIT:
            self._step(STEP_PULL)
            self._run(["git", "-C", str(package_root()), "pull", "--ff-only"], STEP_PULL,
                      "The new version couldn't be fetched.")
            return
        if self.method != METHOD_PACMAN:
            raise UpdateError("This copy wasn't installed from the package - update it the way you installed it.")
        miss = missing_tools(self.method)
        if miss:
            raise UpdateError("Updating needs " + ", ".join(miss) + " (base-devel).")
        work = Path(tempfile.mkdtemp(prefix="plundergear-update-"))
        try:
            self._step(STEP_DOWNLOAD)
            src = self._download(work)
            self._check()
            self._step(STEP_BUILD)
            pkg = self._makepkg(src, work)
            self._check()
            self.cancellable = False                 # pacman must not be cut off halfway
            self._step(STEP_INSTALL)
            self._progress(STEP_INSTALL, None, "")
            from plundergear.installer import pacman_lock
            if pacman_lock() == "busy":
                # PlunderHub (or a terminal) installing: pacman would stop at once - waited for (user 12-10)
                self._log("Another program is installing right now - waiting for it to finish…")
                while pacman_lock() == "busy":
                    self._check()
                    time.sleep(1)
            self._log("Waiting for your password (pkexec)…")
            self._run(["pkexec", "pacman", "-U", "--noconfirm", str(pkg)], STEP_INSTALL,
                      "The new version couldn't be installed.")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _source(self) -> Tuple[str, str]:
        """The tarball attached to the release and its sha256 from GitHub: as the last look noted them, else asked now.
        Never without the checksum (up to 0.4.1 a used-up request limit skipped the check without a word)."""
        version = self.tag.lstrip("v")
        info = cached() or {}
        url, sha = (str(info.get("asset") or ""), str(info.get("sha256") or "")) if info.get("tag") == self.tag else ("", "")
        if not (url and sha):
            url, sha = _asset(_get_json(f"{api_base()}/tags/{self.tag}") or {}, version)
            t = limited
            if t:
                raise UpdateError(f"GitHub has had too many requests from your network - try again after {t}.")
        if not (url and sha):
            raise UpdateError("GitHub's checksum couldn't be read, so nothing was installed - try again later.")
        return url, sha

    def _download(self, work: Path) -> Path:
        url, sha = self._source()
        archive = work / "source.tar.gz"
        self._log(f"GET {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "PlunderGear-updater"})
            with urllib.request.urlopen(req, timeout=30) as resp, open(archive, "wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    self._check()
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    self._progress(STEP_DOWNLOAD, min(done / total, 1.0) if total else None,
                                   f"{done / 1048576:.1f} MB")
        except Cancelled:
            raise
        except Exception as e:                    # noqa: BLE001 - every download failure reads the same
            raise UpdateError("The new version couldn't be downloaded.", str(e))
        h = hashlib.sha256(archive.read_bytes()).hexdigest()
        if h != sha:
            raise UpdateError("The download doesn't match GitHub's checksum - nothing was installed.",
                              f"{h} != {sha}")
        self._log("Checksum OK (sha256, as GitHub lists it)")
        dest = work / "source"
        dest.mkdir()
        try:
            with tarfile.open(archive) as tar:
                tar.extractall(dest, filter="data")     # no absolute paths, '..' or links out
        except Exception as e:                     # noqa: BLE001
            raise UpdateError("The download couldn't be unpacked.", str(e))
        dirs = [p for p in dest.iterdir() if p.is_dir()]
        if len(dirs) != 1:
            raise UpdateError("The download isn't laid out as expected.")
        src = dirs[0]
        m = re.search(r'^APP_VERSION\s*=\s*"([^"]*)"', _read(src / "plundergear" / "constants.py"), re.M)
        if not m or m.group(1) != self.tag.lstrip("v"):
            # a mislabelled release must not offer the same version again and again
            raise UpdateError("The download holds another version than its name says.",
                              f"tag {self.tag}, APP_VERSION {m.group(1) if m else None!r}")
        if not (src / "PKGBUILD").is_file():
            raise UpdateError("The download has no PKGBUILD.")
        self._progress(STEP_DOWNLOAD, 1.0, "")
        return src

    def _makepkg(self, src: Path, work: Path) -> Path:
        out = work / "out"
        out.mkdir()
        env = dict(os.environ, PKGDEST=str(out), SRCDEST=str(work / "srcdest"), BUILDDIR=str(work / "build"),
                   SRCPKGDEST=str(out))
        # --nodeps: pacman -U below brings missing dependencies from the repositories
        self._run(["makepkg", "--force", "--nodeps", "--noconfirm", "--noprogressbar"], STEP_BUILD,
                  "The new version couldn't be built.", cwd=src, env=env, milestones=_MAKEPKG_MILESTONES)
        pkgs = sorted(p for p in out.glob("plundergear-*.pkg.tar.*") if "-debug-" not in p.name
                      and not p.name.endswith(".sig"))
        if not pkgs:
            raise UpdateError("The new version couldn't be built.", "makepkg made no package")
        return pkgs[-1]

    def _run(self, cmd: List[str], step: str, fail: str, cwd=None, env=None, milestones=()):
        self._check()
        self._log("$ " + " ".join(cmd))
        try:
            with self._lock:
                self._proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                              errors="replace", bufsize=1)
            proc = self._proc
        except OSError as e:
            raise UpdateError(fail, str(e))
        frac: Optional[float] = None
        tail: List[str] = []
        for raw in proc.stdout:
            line = raw.rstrip()
            if not line:
                continue
            self._log(line)
            tail = (tail + [line])[-15:]
            for mark, v in milestones:
                if mark in line:
                    frac = v
            self._progress(step, frac, line[4:] if line.startswith("==> ") else line)
        code = proc.wait()
        with self._lock:
            self._proc = None
        if self._stop.is_set() and self.cancellable:
            raise Cancelled()
        if code == 0:
            self._progress(step, 1.0, "")
            return
        if cmd[0] == "pkexec" and code in (126, 127):
            raise UpdateError("The password wasn't given - nothing was installed.", "\n".join(tail))
        raise UpdateError(fail, f"exit code {code}\n" + "\n".join(tail))


def _read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""
