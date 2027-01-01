# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Dry dock in a terminal: `plundergear --cli update | mirror | cleanup` - what the shell aliases run
(Dry dock -> Commands). The same steps as the app (drydock.py, the root helper's fixed actions), asked and
shown in plain text. Built from the 11-19 reinstall scripts (rendszer-frissites.sh, mirrorok-rangsorolasa.sh,
rendszer-takaritas.sh). Runs as the user; sudo asks for the password when root is needed."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from plundergear import drydock

HELPER = str(Path(__file__).resolve().parent / "root_helper.py")
B, G, Y, R, C, DIM, X = "\033[1m", "\033[1;32m", "\033[1;33m", "\033[1;31m", "\033[1;36m", "\033[2m", "\033[0m"


def step(t): print(f"\n{C}==>{X} {B}{t}{X}", flush=True)
def ok(t): print(f"{G}==>{X} {t}", flush=True)
def warn(t): print(f"{Y}==>{X} {t}", flush=True)
def fail(t): print(f"{R}==> {t}{X}", file=sys.stderr, flush=True)


def ask(q: str, default: bool = True) -> bool:
    try:
        a = input(f"{Y}::{X} {q} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    except EOFError:
        return default
    return default if not a else a.startswith("y")


def run(argv, quiet_out=False) -> int:
    print(f"{DIM}$ {' '.join(argv)}{X}", flush=True)
    return subprocess.run(argv, stdout=subprocess.DEVNULL if quiet_out else None).returncode


def root_action(name, *arg) -> int:
    """One of the root helper's fixed, checked actions - through sudo instead of PlunderGear's session."""
    return run(["sudo", sys.executable, "-I", HELPER, "action", name, str(os.getuid())] + list(arg))


def colour_versions(old, new):
    i = 0
    while i < min(len(old), len(new)) and old[i] == new[i]:
        i += 1
    if i < min(len(old), len(new)):
        while i > 0 and old[i - 1] not in ".-:+_~":
            i -= 1
    return f"{old[:i]}{R}{old[i:]}{X}  ->  {new[:i]}{G}{new[i:]}{X}"


# ------------------------------------------------------------------ update
def update() -> int:
    from plundergear import updates
    from plundergear.installer import aur_helper
    step("Looking for updates (Arch, AUR, Flatpak)…")
    ups = updates.check()
    by = {"pacman": [], "aur": [], "flatpak": []}
    for (kind, name), (old, new) in sorted(ups.items(), key=lambda kv: kv[0][1]):
        by.setdefault(kind, []).append((name, old, new))
    for kind, title in (("pacman", drydock.system_name()), ("aur", "AUR"), ("flatpak", "Flatpak")):
        if by[kind]:
            print(f"\n  {B}{title} ({len(by[kind])}){X}")
            for name, old, new in by[kind]:
                print(f"    {name:<34} {colour_versions(old, new)}")
    news = [n for n in drydock.news() if n.new]
    if news:
        step("Arch news since your last update")
        for n in news:
            print(f"  {(R + 'MANUAL STEP ' + X) if n.manual else ''}{n.title}\n    {DIM}{n.link}{X}")
        if any(n.manual for n in news):
            warn("Read the marked news before updating!")
    if not ups:
        if updates.failed():
            warn(updates.failed())
            return 1
        ok("Up to date.")
        return 0
    if not ask(f"Update {len(ups)} package(s) now?"):
        return 0
    rc = 0
    if by["pacman"]:
        keys = [n for n, _o, _n in by["pacman"] if n in drydock.KEYRINGS]
        step(f"{drydock.system_name()} packages")
        if keys:
            rc |= run(["sudo", "pacman", "-Sy", "--needed", "--noconfirm"] + keys)
            rc |= run(["sudo", "pacman", "-Su", "--noconfirm"])
        else:
            rc |= run(["sudo", "pacman", "-Syu", "--noconfirm"])
    helper = aur_helper()
    if by["aur"] and helper:
        step("AUR programs (built on your computer)")
        rc |= run([helper, "-Sua", "--noconfirm"])
    if by["flatpak"]:
        step("Flatpak apps")
        rc |= run(["flatpak", "update", "-y", "--noninteractive"])
    configs = drydock.config_leftovers()
    if configs:
        warn(f"{len(configs)} settings file(s) came with a new version - PlunderGear: Fix it -> Settings files.")
    if drydock.restart_needed():
        warn(f"{R}A new kernel is in - restart to finish.{X}")
    (ok if rc == 0 else fail)("Done." if rc == 0 else "Something did not work - look above.")
    return rc


# ------------------------------------------------------------------ mirror
def mirror() -> int:
    lists = drydock.mirror_lists()
    if not lists:
        fail("PlunderGear doesn't know how to rank this system's mirror lists - they stay as they are.")
        return 1
    if any(ml.repo != "manjaro" for ml in lists) and not shutil.which("rate-mirrors"):
        warn("rate-mirrors is missing - installing it (official Arch package)")
        if run(["sudo", "pacman", "-S", "--needed", "rate-mirrors"]):
            return 1
    country = drydock.home_country()
    print(f"  Measuring from {country} (your time zone's country)")
    rc = 0
    for ml in lists:
        step(f"{ml.name} mirrors (a minute or two)")
        if ml.repo == "manjaro":
            rc |= root_action("manjaro-mirrors")
            continue
        out = drydock.mirror_file(ml.repo)
        # rate-mirrors prints the whole new list too: it goes to the file, the top 3 are shown below
        if run(["rate-mirrors", "--protocol", "https", "--entry-country", country, "--save", str(out), ml.repo],
               quiet_out=True):
            fail(f"rate-mirrors did not work for {ml.name} - the old list stays.")
            rc = 1
            continue
        rc |= root_action("install-mirrorlist", ml.repo)
        try:
            out.unlink()
        except OSError:
            pass
        for srv in [m for m in drydock.mirror_lists() if m.repo == ml.repo][0].servers[:3]:
            print(f"    {srv}")
    (ok if rc == 0 else fail)("Done - the last 3 lists are kept as backups." if rc == 0 else "Not everything worked.")
    return rc


# ------------------------------------------------------------------ cleanup
def cleanup() -> int:
    step("Measuring…")
    items = drydock.measure()
    for i, it in enumerate(items, 1):
        size = drydock.human(it.size) if it.size >= 0 else "?"
        extra = f" {DIM}(asks separately){X}" if not it.default else ""
        print(f"  {i:>2}  {size:>9}  {it.title}{extra}")
    safe = sum(max(it.size, 0) for it in items if it.default)
    print(f"\n  {B}About {drydock.human(safe)} can go from the safe items.{X}")
    print(f"  {DIM}Shader caches (games), PlunderHub covers and browser logins always stay.{X}")
    try:
        a = input(f"{Y}::{X} Clean what? [Enter = the safe items, c = choose one by one, q = nothing] ").strip().lower()
    except EOFError:
        a = "q"
    if a == "q":
        return 0
    picked = []
    for it in items:
        if a == "c" or not it.default:
            if a != "c" and it.size == 0:
                continue
            q = f"{it.title} ({drydock.human(it.size) if it.size >= 0 else '?'})" + (f" - {it.warn}" if it.warn else "")
            if ask(q + "?", it.default):
                picked.append(it)
        else:
            picked.append(it)
    ids = {it.id for it in picked}
    before = drydock.footprint(ids)
    for it in filter(None, map(drydock.still_right, picked)):
        step(it.title)
        if it.id == "pkgcache":
            root_action("clean-pkg-cache", str(drydock.keep_versions()))
        elif it.id in ("orphans", "dropped"):
            run(["sudo", "pacman", "-Rns", "--noconfirm"] + it.names)
        elif it.id == "journal":
            root_action("vacuum-journal")
        elif it.id == "coredump":
            root_action("clean-coredumps")
        elif it.id == "old-systems":
            root_action("clean-old-systems")
        elif it.id == "flatpak-unused":
            run(["flatpak", "uninstall", "--unused", "-y", "--noninteractive"])
        else:
            if it.id == "backups" and it.root:
                root_action("clean-old-backups")
            for p in drydock.remove_paths(it.paths):
                warn(f"could not be deleted: {p}")
    freed = max(0, before - drydock.footprint(ids))
    ok(f"Done. Freed {B}{drydock.human(freed)}{X} - {drydock.human(drydock.free_space())} free now.")
    return 0


COMMANDS = {"update": update, "mirror": mirror, "cleanup": cleanup}


def main(argv) -> int:
    name = argv[0] if argv else ""
    if name not in COMMANDS:
        print("plundergear --cli update | mirror | cleanup")
        return 2
    if os.geteuid() == 0:
        fail("Run it as yourself, not with sudo - it asks for the password when needed.")
        return 1
    try:
        return COMMANDS[name]()
    except KeyboardInterrupt:
        print()
        warn("Stopped.")
        return 130
