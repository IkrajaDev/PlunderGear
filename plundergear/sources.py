# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Package sources and servers, the user's side (sources_root changes them): what there is, trying an address, and
which sources Programs shows."""

import email.utils
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from plundergear import drydock, settings, sources_root as SR

HIDDEN = "programs_hidden_sources"               # settings.json: the groups Programs doesn't show


# ------------------------------------------------------------------ pacman's sources
@dataclass
class Source:
    name: str
    on: bool
    packages: List[str]                          # installed from it
    lock: str                                    # "" / "system" / "multilib" / "kernel" / "cpu" - why it can't go
    ours: bool                                   # CachyOS's, put in by PlunderGear: goes out its own way
    server: str                                  # its own address ("" = a mirror list)
    unsigned: bool


def all_sources() -> List[Source]:
    from plundergear import firstaid_root as FR
    have = SR.installed_from()
    words = SR.os_words()
    level = SR.cpu_on()
    three = SR.cpu_repos(level) if level else []          # one switch of their own (cpu_builds)
    out = []
    for r in SR.parse(SR.read(SR.PACMAN_CONF)):
        if r.name in three:
            continue
        pk = have.get(r.name, []) if r.on else []
        out.append(Source(r.name, r.on, pk, "system" if SR.protected(r.name, words) else
                          "cpu" if level and r.name == "cachyos" else SR.needed(r.name, pk),
                          r.name == "cachyos" and r.on and FR.cachyos_repo_ours(), (r.servers or [""])[0],
                          "TrustAll" in r.siglevel or "Never" in r.siglevel))
    return out


def cachyos_fits() -> bool:
    """CachyOS's packages go with Arch's versions: not for Manjaro (later) or Artix (no systemd)."""
    return not {"manjaro", "artix"} & set(SR.os_words())


@dataclass
class CpuBuilds:
    on: bool
    level: str                                   # "v3" / "v4" / "znver4"

    @property
    def name(self) -> str:
        return {"v3": "x86-64-v3", "v4": "x86-64-v4", "znver4": "AMD Zen 4"}[self.level]


def cpu_builds() -> Optional[CpuBuilds]:
    """CachyOS's builds for this processor; None = nothing to switch (too old, CachyOS itself, put in by hand)."""
    on = SR.cpu_on()
    if on:
        return CpuBuilds(True, on)
    level = SR.cpu_level()
    if not level or not cachyos_fits() or SR.os_words()[:1] == ["cachyos"] or \
            any(r.on and r.name.startswith("cachyos-") for r in SR.parse(SR.read(SR.PACMAN_CONF))):
        return None
    return CpuBuilds(False, level)


CACHYOS_SERVER = "https://mirror.cachyos.org/repo"


def cpu_preview(on: bool) -> Optional[tuple]:
    """(packages, bytes to download) the switch would take: pacman works it out on a copy of its lists, as the user,
    nothing changes. None = it couldn't be told (offline ...). Slow: ask it in a thread."""
    text = SR.read(SR.PACMAN_CONF)
    tmp = tempfile.mkdtemp(prefix="plundergear-")
    try:
        os.mkdir(f"{tmp}/sync")
        for f in Path(SR.SYNC).glob("*.db"):
            shutil.copy(f, f"{tmp}/sync/")
        os.symlink("/var/lib/pacman/local", f"{tmp}/local")
        names: List[str] = []
        if on:
            level = SR.cpu_level()
            folder = "x86_64_v3" if level == "v3" else "x86_64_v4"
            get = [(r, folder) for r in SR.cpu_repos(level)]
            text = SR.cpu_conf(text, level).replace(f"Include = {SR.PACMAN_D}/{SR.cpu_list(level)}",
                                                    f"Server = {CACHYOS_SERVER}/{folder}/$repo")
            if not any(r.on and r.name == "cachyos" for r in SR.parse(text)):
                get.append(("cachyos", "x86_64"))
                text += f"\n[cachyos]\nServer = {CACHYOS_SERVER}/x86_64/$repo\n"
            for repo, where in get:
                req = urllib.request.Request(f"{CACHYOS_SERVER}/{where}/{repo}/{repo}.db",
                                             headers={"User-Agent": "PlunderGear"})
                with urllib.request.urlopen(req, timeout=30) as r, open(f"{tmp}/sync/{repo}.db", "wb") as f:
                    shutil.copyfileobj(r, f)
        else:
            names = SR.cpu_back()[0]
            text = SR.cpu_conf_off(text, str(SR.cpu_note().get("arch") or ""))
        # only counted here, nothing is installed from these copies
        text = re.sub(r"^\s*SigLevel\s*=.*$", "SigLevel = Never", text, flags=re.M)
        Path(f"{tmp}/pacman.conf").write_text(text)
        p = subprocess.run(["pacman", "-Spu", "--noconfirm", "--ask=4", "--print-format", "@@ %s", "--dbpath", tmp,
                            "--config", f"{tmp}/pacman.conf"] + names, env=dict(os.environ, LC_ALL="C"),
                           capture_output=True, text=True, timeout=120)
        sizes = [int(l[3:]) for l in p.stdout.splitlines() if re.fullmatch(r"@@ \d+", l)]
        return (len(sizes), sum(sizes)) if p.returncode == 0 and sizes else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return None
    finally:
        os.path.islink(f"{tmp}/local") and os.unlink(f"{tmp}/local")
        shutil.rmtree(tmp, ignore_errors=True)


WHAT = {"core": "The base of the system.", "extra": "Most programs, and KDE Plasma.",
        "multilib": "32-bit parts for Steam and Windows games.",
        "endeavouros": "EndeavourOS's own tools and settings.",
        "cachyos": "CachyOS's kernels, Proton and ready-made programs.",
        "miffe": "The mainline kernel, ready-made.",
        "chaotic-aur": "AUR programs, ready-made.", "garuda": "Garuda's own tools and settings."}


# ------------------------------------------------------------------ servers
@dataclass
class Servers:
    name: str                                    # Arch / EndeavourOS ...
    path: str
    repo: str                                    # one source that uses the list (to try an address with)
    servers: List[tuple]                         # [(address, on)]
    own: List[str]
    fixed: bool                                  # Manjaro's pacman-mirrors looks after it


def server_lists() -> List[Servers]:
    by_file: Dict[str, str] = {}
    for r in SR.parse(SR.read(SR.PACMAN_CONF)):
        for f in r.include if r.on else []:
            by_file[f] = r.name                  # the last one: extra / multilib change every day
    picks = SR.choices()
    out = []
    for path in drydock.pacman_includes():
        p = str(path)
        if p not in by_file or path.name in drydock.CACHYOS_COPIES:
            continue
        kind, name = drydock.mirror_kind(path)
        sv = SR.servers_of(SR.read(p))
        out.append(Servers(name, p, by_file[p], sv, list(picks.get(p, {}).get("own") or []),
                           kind == "manjaro" or name == "Manjaro"))
    return out


def picked(path: str) -> bool:
    """The user chose this list's servers."""
    return path in SR.choices()


def host(url: str) -> str:
    return url.split("//", 1)[-1].split("/", 1)[0]


def tidy_url(text: str) -> str:
    """What was typed or pasted: "Server = https://…" too, no slash at the end."""
    return re.sub(r"^\s*#?\s*Server\s*=\s*", "", text.strip()).rstrip("/")


def try_server(url: str, repo: str) -> str:
    """"" = it has this source's package list; else what is wrong, in a sentence. Slow: ask it in a thread."""
    if not re.fullmatch(SR.URL, url):
        return "That isn't a web address (https://…)."
    full = url.replace("$repo", repo).replace("$arch", "x86_64") + f"/{repo}.db"
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": "PlunderGear"}),
                                    timeout=12) as r:
            start, changed = r.read(6), r.headers.get("Last-Modified")
    except Exception:                            # noqa: BLE001 - offline, no such host, 404 ...
        return f"No package list of “{repo}” at this address."
    # a package list is a packed archive (gzip / zstd / xz / bzip2) - a "not found" page isn't
    if not start.startswith((b"\x1f\x8b", b"\x28\xb5\x2f\xfd", b"\xfd7zXZ", b"BZh")):
        return f"No package list of “{repo}” at this address."
    when = email.utils.parsedate_tz(changed) if changed else None
    if repo == "extra" and when and time.time() - email.utils.mktime_tz(when) > 7 * 86400:
        return "This server is more than a week behind."
    return ""


def write_plan(steps: List[dict]) -> str:
    path = f"/run/user/{os.getuid()}/plundergear-sources-{time.strftime('%Y%m%d-%H%M%S')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"uid": os.getuid(), "steps": steps}, f)
    return path


# ------------------------------------------------------------------ what Programs shows
def group(kind: str, repo: str = "") -> str:
    """The line of Programs > Sources a package belongs to: "aur" / "flatpak" / "repo:<who makes it>". On CachyOS
    its builds stand in for Arch's own (the same names, listed first): one group there."""
    if kind != "pacman":
        return kind
    from plundergear.cargo_index import repo_owner
    owner = repo_owner(repo)
    if owner in ("Arch", "CachyOS") and _cachyos_system():
        return "repo:CachyOS"
    return f"repo:{owner}"


_words: Optional[List[str]] = None


def _cachyos_system() -> bool:
    """CachyOS itself, or its builds for the processor stand before Arch's."""
    global _words
    if SR.cpu_on():
        return True
    if _words is None:
        _words = SR.os_words()
    return bool(_words) and _words[0] == "cachyos"


def groups(flathub: bool = True) -> List[str]:
    from plundergear.cargo_index import repo_list
    out: List[str] = []
    for r in repo_list():
        g = group("pacman", r)
        if g not in out:
            out.append(g)
    main = next((g for g in ("repo:CachyOS" if _cachyos_system() else "", "repo:Arch", "repo:Manjaro") if g in out), "")
    if main:
        out.remove(main)
        out.insert(0, main)
    return out + ["aur"] + (["flatpak"] if flathub else [])


def hidden() -> set:
    v = settings.get(HIDDEN, [])
    return {str(x) for x in v} if isinstance(v, list) else set()


def set_hidden(names):
    settings.set(HIDDEN, sorted(names))
