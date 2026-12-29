# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Exactly what a step will do on this computer, for "Exactly what it does" in the question windows (user 12-07).

Not a second description that could get old: the root side's own code (root_helper, firstaid_root) runs here, as
the user, in a private copy whose every change - command, file - is written down instead of made. Only questions
(pacman -Q, snapper list...) really run. tweaks_exact does the same for the tweaks."""

import difflib
import importlib.util
import io
import os
import shutil
import subprocess
from typing import List, Optional, Tuple

# (kind, what, its lines): "run" a command, "write" a file, "edit" lines of a file that is there, "remove", "copy",
# "back", "note" (words: what can't be known before it runs), "removes" (a folder, [how many files of it])
Step = Tuple[str, str, List[str]]

OWN_NOTES = "/var/lib/plundergear/"          # PlunderGear's own notes of the old values: not worth a line
_NOT_HERE = "/plundergear-preview-top"       # stands for the drive's top folder while a snapshot is put back

# what may really run: it only answers
_ASKS = {"pacman": ("-Q", "-Si", "-Sl", "-Sg", "-T"), "snapper": ("list",), "systemctl": ("is-", "--failed", "show"),
         "bootctl": ("status", "list"), "findmnt": ("",), "pgrep": ("",), "sort": ("",), "expac": ("",),
         "vercmp": ("",), "uname": ("",)}


def _only_asks(argv: List[str]) -> bool:
    words = _ASKS.get(os.path.basename(argv[0]))
    if words is None:
        return len(argv) == 1 and argv[0] == "plymouth-set-default-theme"          # without a name it only tells
    if argv[0].endswith("pacman"):
        return argv[1].startswith(words)
    return any(a.startswith(w) for w in words for a in argv[1:] or [""])


class _Stand:
    """A module with some of its functions replaced."""

    def __init__(self, real, **mine):
        self.__dict__.update(mine)
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)


class _Recorder:
    def __init__(self):
        self.out: List[Step] = []
        self.files = {}                      # what a file would hold by now (None = gone)

    # -- files
    def _text(self, path):
        if path in self.files:
            return self.files[path]
        try:
            with open(path, errors="replace") as f:
                return f.read()
        except OSError:
            return None

    def open(self, path, mode="r", *a, **kw):
        path = str(path)
        if not set(mode) & set("wax+"):
            if self.files.get(path, "") is None:
                raise FileNotFoundError(path)
            if path in self.files:
                text = self.files[path]
                return io.BytesIO(text.encode()) if "b" in mode else io.StringIO(text)
            return open(path, mode, *a, **kw)
        rec, start = self, (self._text(path) or "") if "a" in mode else ""

        class Out(io.StringIO):
            def fileno(self):
                return -1

            def close(self):
                if not self.closed:
                    text = start + self.getvalue()
                    if path.endswith((".plundergear-new", ".plundergear-tmp", ".pgtmp", ".tmp")):       # half of an atomic write: os.replace says it
                        rec.files[path] = text
                    else:
                        rec.written(path, text)
                super().close()
        return Out()

    def written(self, path, text):
        old = self._text(path)
        self.files[path] = text
        if path.startswith(OWN_NOTES) or old == text:
            return
        if path.startswith(("/proc/", "/sys/")):
            self.out.append(("run", f"echo {text.strip()} > {path}", []))
        elif old is None:
            self.out.append(("write", path, [x for x in text.splitlines() if x.strip() and not x.startswith("#")]))
        else:
            self.out.append(("edit", path, [
                x for x in difflib.unified_diff(old.splitlines(), text.splitlines(), lineterm="", n=0)
                if x[:1] in "+-" and x[:3] not in ("+++", "---") and x[1:].strip()]))

    def replace(self, src, dst):
        if src in self.files:
            self.written(dst, self.files.pop(src) or "")
        else:
            self.out.append(("run", f"mv {src} {dst}", []))

    def remove(self, path, *_a, **_k):
        path = str(path)
        if _k.get("ignore_errors") and not os.path.lexists(path):
            return
        if self.files.get(path, "") is None or (path not in self.files and not os.path.lexists(path)):
            raise FileNotFoundError(path)
        self.files[path] = None
        if not path.startswith(OWN_NOTES):
            self.out.append(("remove", path, []))

    def copy(self, src, dst, *_a, **_k):
        self.files[dst] = self._text(src) or ""
        self.out.append(("copy", dst, []) if "backup" in dst or dst.endswith("-bak") else ("run", f"cp {src} {dst}", []))

    def copytree(self, src, dst, *_a, **_k):
        self.out.append(("run", f"cp -r {src} {dst}", []))

    # -- commands
    def run(self, argv, *_a, **_k):
        self.out.append(("run", " ".join(argv), []))
        if "cachyos-mirrorlist" in argv and "-Syu" in argv:      # the next step looks for what this one brings
            self.files.setdefault("/etc/pacman.d/cachyos-mirrorlist", "")
        return 0

    def ask(self, argv, *a, **kw):
        """subprocess.run in the private copy."""
        name = os.path.basename(argv[0])
        none = subprocess.CompletedProcess(argv, 0, "" if kw.get("text") else b"", "" if kw.get("text") else b"")
        if name == "bsdtar":                                     # thousands of packages: said as a note
            return none
        if not _only_asks(argv):
            self.run(argv)
            return none
        if name == "snapper":                                    # as the user it answers over D-Bus only
            argv = [x for x in argv if x != "--no-dbus"]
            kw.pop("timeout", None)
            p = subprocess.run(argv, *a, timeout=20, **kw)
            if p.returncode != 0:                                # root's alone here: there are some
                p.stdout = "1\n"
            return p
        return subprocess.run(argv, *a, **kw)


def _refuse(*_a, **_k):
    raise PermissionError("not in a preview")


def _private(name: str, r: Optional[_Recorder] = None) -> Tuple[object, _Recorder]:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
    spec = importlib.util.spec_from_file_location("_plundergear_preview_" + name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    r = r or _Recorder()
    quiet = lambda *_a, **_k: None                               # noqa: E731

    def there(real):
        def look(path):
            if str(path).startswith(_NOT_HERE):
                return True
            return r.files[path] is not None if path in r.files else real(path)
        return look

    def os_open(path, flags, *a, **kw):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            _refuse()
        return os.open(path, flags, *a, **kw)

    paths = _Stand(os.path, exists=there(os.path.exists), isfile=there(os.path.isfile), isdir=there(os.path.isdir),
                   lexists=there(os.path.lexists))
    m.os = _Stand(os, path=paths, geteuid=lambda: 0, open=os_open, unlink=r.remove, remove=r.remove,
                  replace=r.replace, rename=r.replace, listdir=lambda p=".": [] if str(p).startswith(_NOT_HERE)
                  else os.listdir(p), makedirs=quiet, mkdir=quiet, rmdir=quiet, chmod=quiet, chown=quiet, fsync=quiet,
                  symlink=_refuse, link=_refuse, truncate=_refuse, system=_refuse, popen=_refuse, kill=_refuse,
                  removedirs=_refuse, renames=_refuse)
    m.shutil = _Stand(shutil, move=r.replace, rmtree=r.remove, copy=r.copy, copy2=r.copy, copyfile=r.copy,
                      copytree=r.copytree, chown=_refuse)
    m.subprocess = _Stand(subprocess, run=r.ask, Popen=_refuse, call=_refuse, check_call=_refuse,
                          check_output=_refuse)
    m.tempfile = _Stand(None, mkdtemp=lambda *_a, **_k: _NOT_HERE)
    m.open = r.open
    m.print = quiet
    return m, r


def tidy(steps: List[Step]) -> List[Step]:
    """Many files of one folder that go: one line."""
    out: List[Step] = []
    per = {}
    for k, what, _l in steps:
        if k == "remove":
            per.setdefault(os.path.dirname(what), []).append(what)
    for k, what, lines in steps:
        d = os.path.dirname(what)
        if k == "remove" and len(per[d]) > 8:
            if what == per[d][0]:
                out.append(("removes", d, [str(len(per[d]))]))
            continue
        out.append((k, what.replace(_NOT_HERE, "/mnt"), lines))
    return out


def action(name: str, arg: str = "") -> List[Step]:
    """One of root_helper's fixed steps."""
    m, r = _private("root_helper")
    m._run = r.run
    m.run_action(name, str(os.getuid()), arg)
    return tidy(r.out)


# what only shows while it runs
_FIX_NOTES = {
    "badpkg": "Every package in /var/cache/pacman/pkg is checked first: the broken ones are deleted.",
    "update-conflicts": ("Files in the way that no package owns move to /var/lib/plundergear/conflict-backup, then "
                         "the update runs again."),
}


def _firstaid(r: Optional[_Recorder] = None):
    m, r = _private("firstaid_root", r)
    m.say = lambda _t: None

    def run(argv, check=False, tail=25):
        r.run(argv)
        return subprocess.CompletedProcess(argv, 0, "", None)
    m.run = run
    return m, r


def firstaid(target: str) -> List[Step]:
    """A First aid job's target (installer._firstaid): a fix, "user:<id>", "kernel:<step>:<name>[...]",
    "cachyos-off", "cachyos-switch:<names>"."""
    if target == "user:sound":
        state = os.path.expanduser("~/.local/state/wireplumber")
        return ([("run", f"mv {state} {state}.plundergear-<time>", [])] if os.path.isdir(state) else []) + [
            ("run", "systemctl --user restart wireplumber.service pipewire.service pipewire-pulse.service", [])]
    if target == "user:wallet":
        return [("note", "KDE's own wallet windows open. PlunderGear changes no file.", [])]
    if target == "own-old":                       # writes files itself: said here, never run for the preview
        from plundergear import drives_root, grub
        out: List[Step] = []
        if grub.menu_script_old():
            out += [("run", "/etc/grub.d/09_plundergear_menu, /etc/grub.d/99_plundergear_end", []),
                    ("run", "grub-mkconfig -o /boot/grub/grub.cfg", [])]
        if drives_root.hdd_wake_old():
            out += [("run", "systemctl enable " + os.path.basename(drives_root.HDD_WAKE), [])]
        return out
    if target == "user:aur-python":
        from plundergear import firstaid as fa
        from plundergear.installer import aur_helper
        pk, helper = fa.aur_old_python(), aur_helper()
        if not helper:
            return [("run", f"makepkg -si   ({p})", []) for p in pk]
        return [("run", " ".join([helper, "-S", "--rebuild" if helper == "paru" else "--rebuildall"] + pk), [])]
    m, r = _firstaid()
    if target == "cachyos-off":
        from plundergear import firstaid as fa
        for new, aur in fa.cachyos_off_plan().aur:
            r.out.append(("run", f"makepkg   ({aur}, in place of {new})", []))
        m.cachyos_off()
    elif target.startswith("cachyos-switch:"):
        m.switch_cachyos(target.split(":", 1)[1].split(","))
    elif target.startswith("kernel:"):
        _k, step, name, *more = target.split(":")
        if step == "install" and name in m.AUR_KERNELS:
            m.kernel("pin", name)
            r.out.append(("run", f"yay -S aur/{name} aur/{m.AUR_KERNELS[name]}", []))
            step = "regen"
        m.kernel(step, name, more[0] if more else "", more[1:] == ["keep"])
    else:
        if target in _FIX_NOTES and target == "badpkg":
            r.out.append(("note", _FIX_NOTES[target], []))
        m.fix(target)
        if target in _FIX_NOTES and target != "badpkg":
            r.out.append(("note", _FIX_NOTES[target], []))
    return tidy(r.out)


def sources(steps: List[dict]) -> List[Step]:
    """Updates > Mirrors > Manage: sources_root's steps."""
    m, r = _private("sources_root")
    fa, _r = _firstaid(r)
    m.say = lambda _t: None
    m.run = r.run
    m.stream = lambda argv, shown="": r.run([shown] if shown else argv)
    m._firstaid = lambda: fa
    m.apply(steps)
    if any(s.get("do") == "add" and s.get("key") for s in steps):
        r.out.append(("note", "If the new source has a keyring package of its own, it is installed too.", []))
    return tidy([s for s in r.out if not s[1].startswith(("pacman-conf", "pacman-key --list-keys",
                                                          "/run/plundergear-source-"))])


def look(part: str, on: bool) -> List[Step]:
    """A system part of the PlunderOS look (look_root: login screen, boot menu, boot splash, packages)."""
    m, r = _private("look_root")
    fa, _r = _firstaid(r)
    m.say = lambda _t: None
    m.run = r.run
    m._firstaid = lambda: fa
    m.PARTS[part][0 if on else 1](m._state())
    return tidy(r.out)
