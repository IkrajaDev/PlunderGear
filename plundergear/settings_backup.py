# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Settings > System > Backup of PlunderGear's settings (user 12-06): ~/.config/plundergear and
~/.local/share/plundergear in one file (.pgsettings = tar.gz), and back. Downloaded Proton builds and logs stay
out (big, made again). After a restore the PlunderOS look's memory is checked against the desktop
(look.reconcile): a file from another computer must not make the switches lie.

The whole computer (programs, desktop, PlunderGear too) is System > Backup (reinstall.py) - this is only the
app's own part, e.g. to carry it to another computer or keep it before trying things."""

import io
import json
import os
import shutil
import tarfile
import tempfile
import time
import zlib
from pathlib import Path
from typing import List

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "plundergear"
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share") / "plundergear"
ROOTS = {"config": CONFIG, "data": DATA}
SKIP = ("proton", "logs", "cache", "run")          # first-level folders that are not settings
MAGIC = "plundergear-settings"
MAX_FILE = 64 * 1024 * 1024


def default_name() -> str:
    return time.strftime("plundergear-settings-%Y-%m-%d.pgsettings")


def _files() -> List[tuple]:
    out = []
    for tag, root in ROOTS.items():
        if not root.is_dir():
            continue
        for dirpath, dirs, files in os.walk(root):
            rel_dir = Path(dirpath).relative_to(root)
            if rel_dir == Path("."):
                dirs[:] = [d for d in dirs if d not in SKIP]
            for f in files:
                p = Path(dirpath) / f
                if p.is_symlink() or not p.is_file() or p.stat().st_size > MAX_FILE or f.endswith((".lock", ".tmp")):
                    continue
                out.append((tag, p, str(rel_dir / f)))
    return out


def save(path: str) -> str:
    """'' = done, else what went wrong (in words)."""
    from plundergear.constants import APP_VERSION
    tmp = path + ".part"
    try:
        with tarfile.open(tmp, "w:gz") as tar:
            head = json.dumps({"magic": MAGIC, "version": APP_VERSION, "made": time.strftime("%Y-%m-%d %H:%M"),
                               "home": str(HOME)}).encode()
            info = tarfile.TarInfo("plundergear-settings.json")
            info.size, info.mtime = len(head), int(time.time())
            tar.addfile(info, io.BytesIO(head))
            for tag, p, rel in _files():
                tar.add(str(p), arcname=f"{tag}/{rel}", recursive=False)
        os.replace(tmp, path)
        return ""
    except OSError as e:
        Path(tmp).unlink(missing_ok=True)
        return f"Couldn't save it: {e.strerror or e}"


def restore(path: str) -> str:
    """'' = done. Only plain files under config/ and data/ are taken (no links, no '..', nothing else)."""
    try:
        tar = tarfile.open(path, "r:gz")
    except (OSError, tarfile.TarError):
        return "This isn't a PlunderGear settings file."
    with tar, tempfile.TemporaryDirectory(prefix="pg-settings-") as tmpd:
        try:
            head = json.loads(tar.extractfile("plundergear-settings.json").read())
        except (KeyError, AttributeError, ValueError, tarfile.TarError):
            return "This isn't a PlunderGear settings file."
        except (OSError, EOFError, zlib.error):
            return "The file is damaged - nothing was changed."
        if head.get("magic") != MAGIC:
            return "This isn't a PlunderGear settings file."
        old_home = head.get("home", "")
        taken = []
        try:
            for m in tar.getmembers():
                if not m.isfile() or m.size > MAX_FILE:
                    continue
                tag, _s, rel = m.name.partition("/")
                parts = Path(rel).parts
                if tag not in ROOTS or not rel or rel.startswith("/") or ".." in parts:
                    continue
                dst = Path(tmpd) / tag / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
                taken.append((tag, rel, dst))
        except (OSError, EOFError, zlib.error, tarfile.TarError):    # cut short: nothing of it was put in place yet
            return "The file is damaged - nothing was changed."
        if not taken:
            return "The file holds no settings."
        for tag, rel, src in taken:
            dst = ROOTS[tag] / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            data = src.read_bytes()
            # another user name: paths in PlunderGear's own files follow the home folder
            if old_home and old_home != str(HOME) and src.suffix in (".json", ".conf", ".txt", ""):
                try:
                    import re
                    text = data.decode()
                    text = re.sub(re.escape(old_home) + r"(?=[/\"'\s:;,=]|$)", lambda _m: str(HOME), text, flags=re.M)
                    data = text.encode()
                except UnicodeDecodeError:
                    pass
            tmp = dst.with_name(dst.name + ".pg-new")
            tmp.write_bytes(data)
            os.replace(tmp, dst)
    try:                                           # the look's memory matched to what this desktop shows
        from plundergear import look
        look.reconcile(wait_plasma=5)
    except Exception:                              # noqa: BLE001 - the files are in either way
        pass
    return ""
