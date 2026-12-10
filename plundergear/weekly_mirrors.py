#!/usr/bin/python3 -I
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Tweaks -> "Fastest mirrors every week": what the weekly timer runs (as root, plundergear-mirrors.service).

The same ranking as Dry dock -> Mirrors -> Rank mirrors: rate-mirrors measures every mirror list pacman uses
from the system's own country, the fastest go first. It stands alone (Python's standard library only): the
Tweaks switch copies it to /var/lib/plundergear, root-owned, so the timer never runs a file a user can change.
rate-mirrors refuses root - it runs as 'nobody', only the ranked list is put in place by root, the old one kept
as <file>-backup. Manjaro's own list goes through Manjaro's pacman-mirrors.
The tables match drydock.MIRROR_KINDS / root_helper._MIRRORLISTS (PlunderGearTests/weekly_mirrors_test.py)."""
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile

PACMAN_D = "/etc/pacman.d"
# file name in /etc/pacman.d -> rate-mirrors' name for it
KINDS = {"mirrorlist": "arch", "mirrorlist-arch": "arch", "endeavouros-mirrorlist": "endeavouros",
         "cachyos-mirrorlist": "cachyos", "chaotic-mirrorlist": "chaotic-aur", "rebornos-mirrorlist": "rebornos",
         "arcolinux-mirrorlist": "arcolinux", "blackarch-mirrorlist": "blackarch",
         "archlinuxcn-mirrorlist": "archlinuxcn"}
# CachyOS' CPU-level lists: the same servers, another folder
CACHYOS_COPIES = {"cachyos-v3-mirrorlist": "$arch_v3", "cachyos-v4-mirrorlist": "$arch_v4"}
# what this script wrote (Tweaks off puts the older list back only where this one is still in use)
CHOICE = "/var/lib/plundergear/mirror-choice.json"          # the servers the user picked (sources_root)
WROTE = "/var/lib/plundergear/mirrors-weekly.json"
SERVER = re.compile(r"Server\s*=\s*https://[A-Za-z0-9._~:/?#\[\]@!&'()*+,;=%$-]+")


def say(text: str):
    print(text, flush=True)


def os_words() -> list:
    vals = {}
    try:
        for line in open("/etc/os-release"):
            k, _, v = line.strip().partition("=")
            vals[k] = v.strip('"')
    except OSError:
        pass
    return (vals.get("ID", "") + " " + vals.get("ID_LIKE", "")).lower().split()


def lists(conf: str = "/etc/pacman.conf") -> list:
    """[(rate-mirrors name, file)] of the lists pacman uses, once each, in pacman.conf order."""
    words = os_words()
    out, seen = [], set()
    try:
        text = open(conf, errors="replace").read()
    except OSError:
        return out
    for m in re.finditer(r"^\s*Include\s*=\s*(\S+)", text, re.M):
        path = m.group(1)
        if os.path.dirname(path) != PACMAN_D:
            continue
        base = os.path.basename(path)
        kind = KINDS.get(base, "")
        if base == "mirrorlist" and "manjaro" in words:
            kind = "manjaro"
        elif base == "mirrorlist" and "artix" in words:
            kind = "artix"
        if kind and kind not in seen and os.path.isfile(path):
            seen.add(kind)
            out.append((kind, path))
    return out


def files() -> list:
    """Every list this script may change."""
    out = [p for _k, p in lists()]
    if os.path.join(PACMAN_D, "cachyos-mirrorlist") in out:
        out += [p for p in (os.path.join(PACMAN_D, c) for c in CACHYOS_COPIES) if os.path.isfile(p)]
    return out


def note(path: str):
    """This list (and its CPU-level copies) is ours now."""
    try:
        with open(WROTE) as f:
            seen = json.load(f)
    except (OSError, ValueError):
        seen = {}
    copies = CACHYOS_COPIES if os.path.basename(path) == "cachyos-mirrorlist" else ()
    for p in [path] + [os.path.join(PACMAN_D, c) for c in copies]:
        if os.path.isfile(p):
            with open(p, errors="replace") as f:
                seen[p] = hashlib.sha256(f.read().encode()).hexdigest()
    _write(WROTE, json.dumps(seen, indent=1))


def country() -> str:
    """The country of the system's time zone (no web lookup), as Dry dock's Rank mirrors."""
    try:
        zone = os.path.realpath("/etc/localtime").split("/zoneinfo/", 1)[1]
    except IndexError:
        return "US"
    for tab in ("/usr/share/zoneinfo/zone.tab", "/usr/share/zoneinfo/zone1970.tab"):
        try:
            for line in open(tab):
                parts = line.split("\t")
                if len(parts) >= 3 and parts[2].strip() == zone:
                    return parts[0].split(",")[0].strip().upper()
        except OSError:
            continue
    return "US"


def _write(path: str, text: str):
    """Whole or not at all, owner and mode as before (0644 for a mirror list)."""
    tmp = path + ".plundergear-tmp"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def keep_choice(path: str, lines: list) -> list:
    """The user's own pick of servers (Updates > Mirrors > Manage) put back - as sources_root.keep_choice."""
    try:
        with open(CHOICE) as f:
            c = json.load(f)[path]
        on, own = list(c["on"]), [s for s in c.get("own") or [] if s in c["on"]]
    except (OSError, ValueError, KeyError, TypeError):
        return lines
    if not on:
        return lines
    got = list(dict.fromkeys(l.split("=", 1)[1].strip() for l in lines if l.startswith("Server")))
    picked = own + [s for s in got if s in on and s not in own]
    picked += [s for s in on if s not in picked]
    return [l for l in lines if l.startswith("#") and not re.match(r"#\s*Server\s*=", l)] + \
        [f"Server = {s}" for s in picked] + [f"#Server = {s}" for s in got if s not in picked]


def put_in(path: str, ranked: str) -> bool:
    keep = [l for l in ranked.splitlines() if l.startswith("#") or not l.strip() or SERVER.fullmatch(l.strip())]
    if sum(1 for l in keep if l.startswith("Server")) < 3:          # a failed measurement: the old list stays
        say(f"{path}: too few mirrors answered - the old list stays")
        return False
    keep = keep_choice(path, keep)
    text = "\n".join(keep) + "\n"
    shutil.copy2(path, path + "-backup")
    _write(path, text)
    if os.path.basename(path) == "cachyos-mirrorlist":
        for copy, part in CACHYOS_COPIES.items():
            c = os.path.join(PACMAN_D, copy)
            if os.path.isfile(c):
                shutil.copy2(c, c + "-backup")
                _write(c, text.replace("/$arch/", f"/{part}/"))
    say(f"{path}: {sum(1 for l in keep if l.startswith('Server'))} mirrors, fastest first")
    return True


def rank(kind: str, where: str) -> str:
    """rate-mirrors as 'nobody' (it refuses root); the ranked list as text, "" if it failed."""
    try:
        nobody = pwd.getpwnam("nobody")
    except KeyError:
        say("no 'nobody' user - nothing measured")
        return ""
    out = os.path.join(where, kind)
    try:
        r = subprocess.run(["/usr/bin/setpriv", f"--reuid={nobody.pw_uid}", f"--regid={nobody.pw_gid}",
                            "--clear-groups", "--no-new-privs", "--",
                            "/usr/bin/rate-mirrors", "--protocol", "https", "--entry-country", country(),
                            "--save", out, kind],
                           cwd=where, env={"PATH": "/usr/bin", "HOME": where, "LC_ALL": "C"},
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as e:
        say(f"{kind}: rate-mirrors did not run ({e})")
        return ""
    try:
        with open(out, errors="replace") as f:
            return f.read(1_000_000)
    except OSError:
        say(f"{kind}: rate-mirrors gave no list (exit {r.returncode}) {r.stderr.strip()[-300:]}")
        return ""


def main() -> int:
    if os.geteuid() != 0:
        say("runs as root (the weekly timer)")
        return 1
    found = lists()
    if not found:
        say("no mirror list PlunderGear knows how to rank")
        return 0
    bad = 0
    for kind, path in found:
        if kind == "manjaro":
            if shutil.which("pacman-mirrors"):
                if subprocess.run(["pacman-mirrors", "--fasttrack", "10"]).returncode == 0:
                    note(path)
                else:
                    bad += 1
            continue
        if not os.path.exists("/usr/bin/rate-mirrors"):
            say("rate-mirrors is missing (Tweaks -> Fastest mirrors every week installs it)")
            return 1
        where = tempfile.mkdtemp(prefix="plundergear-mirrors-")
        try:
            os.chown(where, pwd.getpwnam("nobody").pw_uid, -1)
            os.chmod(where, 0o700)
            ranked = rank(kind, where)
            if ranked and put_in(path, ranked):
                note(path)
            else:
                bad += 1
        except (OSError, KeyError) as e:
            say(f"{path}: {e}")
            bad += 1
        finally:
            shutil.rmtree(where, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
