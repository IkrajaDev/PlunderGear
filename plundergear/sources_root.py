# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Updates > Mirrors > Manage: pacman's package sources (the [repositories] of pacman.conf) and the servers of its
mirror lists, changed as root by root_helper "sources-apply PLANFILE".

The plan is a list of steps from STEPS; every name, address and file in it is checked here again. A source is tried
(its package list downloaded with a config of its own) before pacman.conf is touched - that also never leaves the
other lists newer than the system (Arch: no -Sy alone). Arch's core and extra, and what the distro itself is made of,
can't be switched off.
Plan file: /run/user/<uid>/plundergear-sources-<stamp>.json"""

import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin", "LC_ALL": "C", "HOME": "/root"}
PACMAN_CONF = "/etc/pacman.conf"
PACMAN_D = "/etc/pacman.d"
SYNC = "/var/lib/pacman/sync"
NOTES = "/var/lib/plundergear/sources.json"          # {"off": {repo: [packages it had in]}, "keys": {repo: key},
                                                     #  "rings": {repo: its keyring package}}
CHOICE = "/var/lib/plundergear/mirror-choice.json"   # {list file: {"on": [servers], "own": [typed in by the user]}}
KEYSERVER = "hkps://keyserver.ubuntu.com"
STEPS = ("mirrors", "cpu-off", "off", "remove", "on", "add", "cachyos", "cpu-on")          # in this order
CPU_NOTE = "/var/lib/plundergear/cachyos-cpu.json"   # {"level", "arch": the old Architecture line, "gone", "new"}
CPU_MARK = "# PlunderGear: CachyOS's builds for this processor - before Arch's, so they are used first"
CPU_END = "# PlunderGear: end of CachyOS's builds for this processor"
CACHYOS_COPIES = {"cachyos-v3-mirrorlist": "$arch_v3", "cachyos-v4-mirrorlist": "$arch_v4"}
URL = r"https?://[A-Za-z0-9\[][A-Za-z0-9._~:/?@!&'()*+,;=%$\[\]-]*"
NAME = r"[A-Za-z0-9][A-Za-z0-9@._+-]{0,59}"
KEY = r"(?:[0-9A-F]{40}|[0-9A-F]{16})"
_BODY = r"(?:Include|Server|CacheServer|SigLevel|Usage)\s*="


def say(text: str):
    print(text, flush=True)


def run(argv: List[str]) -> int:
    say("$ " + " ".join(argv))
    try:
        p = subprocess.run(argv, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError as e:
        say(f"  {argv[0]}: {e.strerror}")
        return 127
    for line in (p.stdout or "").splitlines()[-25:]:
        say("  " + line)
    return p.returncode


def stream(argv: List[str], shown: str = "") -> int:
    """A long step: every line as it comes."""
    say("$ " + (shown or " ".join(argv)))
    try:
        p = subprocess.Popen(argv, env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace")
    except OSError as e:
        say(f"  {argv[0]}: {e.strerror}")
        return 127
    for line in p.stdout:
        say(line.rstrip())
    return p.wait()


def _firstaid():
    """firstaid_root.py next to this file: CachyOS's source goes in the way its kernel brings it."""
    spec = importlib.util.spec_from_file_location(
        "plundergear_firstaid_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "firstaid_root.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------ reading
@dataclass
class Repo:
    name: str
    on: bool
    first: int                                   # its lines in pacman.conf: [first, last)
    last: int
    include: List[str] = field(default_factory=list)
    servers: List[str] = field(default_factory=list)
    siglevel: str = ""


def read(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def parse(text: str) -> List[Repo]:
    """Every repository of pacman.conf in its order, the commented-out ones too (on = False). Not the examples of
    the file's own comments, and no testing / staging ones that are off (nobody should be led there)."""
    lines = text.splitlines()
    out: List[Repo] = []
    i = 0
    while i < len(lines):
        m = re.match(rf"\s*\[({NAME})\]\s*(?:#.*)?$", lines[i])
        off = re.match(rf"#\s?\[({NAME})\]\s*$", lines[i]) if not m else None
        name = (m or off).group(1) if m or off else ""
        if not name or name == "options":
            i += 1
            continue
        r = Repo(name, bool(m), i, i + 1)
        j = i + 1
        while j < len(lines):
            if m:
                if re.match(r"\s*\[", lines[j]) or re.match(rf"#\s?\[{NAME}\]\s*$", lines[j]):
                    break
                body = re.match(rf"\s*({_BODY})\s*(.*)$", lines[j])
            else:
                body = re.match(rf"#\s?({_BODY})\s*(.*)$", lines[j])
                if not body:
                    break
            if body:
                key, val = body.group(1).split("=")[0].strip(), body.group(2).strip()
                if key == "Include":
                    r.include.append(val)
                elif key == "Server":
                    r.servers.append(val)
                elif key == "SigLevel":
                    r.siglevel = val
                r.last = j + 1
            j += 1
        if m or ((r.include or r.servers) and
                 not re.search(r"testing|staging|unstable", name) and name not in ("custom", "repo-name")):
            out.append(r)
        i = max(i + 1, r.last)
    on = {r.name for r in out if r.on}
    seen, keep = set(), []
    for r in out:                                # a commented-out twin of one that is on: an old leftover
        if r.on or (r.name not in on and r.name not in seen):
            keep.append(r)
            seen.add(r.name)
    return keep


def os_words() -> List[str]:
    vals = {}
    for line in read("/etc/os-release").splitlines():
        k, _, v = line.strip().partition("=")
        vals[k] = v.strip('"')
    return (vals.get("ID", "") + " " + vals.get("ID_LIKE", "")).lower().split()


def protected(name: str, words: Optional[List[str]] = None) -> bool:
    """What the system itself is made of: never off."""
    words = os_words() if words is None else words
    if name in ("core", "extra"):
        return True
    own = words[0] if words else ""
    return (own == "cachyos" and name.startswith("cachyos")) or \
        (own == "garuda" and name in ("garuda", "chaotic-aur")) or \
        (own == "artix" and name in ("system", "world", "galaxy"))


def installed_from() -> Dict[str, List[str]]:
    """{repository: the installed packages pacman would update from it} - the first one that has a package counts."""
    def out(*a):
        return subprocess.run(["pacman", *a], env=ENV, capture_output=True, text=True).stdout
    have = set(out("-Qq").split())
    got: Dict[str, List[str]] = {}
    for line in out("-Sl").splitlines():
        p = line.split()
        if len(p) >= 2 and p[1] in have:
            have.discard(p[1])
            got.setdefault(p[0], []).append(p[1])
    return got


def needed(name: str, packages: List[str]) -> str:
    """Why this source can't go now ("" = it can): "multilib" - its 32-bit parts must keep step with the 64-bit
    ones, the next update would stop; "kernel" - its kernel would get no updates."""
    if name == "multilib" and packages:
        return "multilib"
    if name.startswith("cachyos") and any(re.fullmatch(r"linux-cachyos[a-z-]*", p) for p in packages):
        return "kernel"
    if name == "miffe" and "linux-mainline" in packages:
        return "kernel"
    return ""


def notes() -> dict:
    try:
        st = json.loads(read(NOTES) or "{}")
    except ValueError:
        st = {}
    st = st if isinstance(st, dict) else {}
    for k in ("off", "keys", "rings"):
        if not isinstance(st.get(k), dict):
            st[k] = {}
    return st


def choices() -> dict:
    try:
        st = json.loads(read(CHOICE) or "{}")
    except ValueError:
        return {}
    return {k: v for k, v in st.items() if isinstance(v, dict) and v.get("on")} if isinstance(st, dict) else {}


def servers_of(text: str) -> List[tuple]:
    """[(address, on)] of a mirror list, in its order, each once (on wins)."""
    out: Dict[str, bool] = {}
    for line in text.splitlines():
        m = re.match(r"\s*(#?)\s*Server\s*=\s*(\S+)\s*$", line)
        if m:
            out[m.group(2)] = out.get(m.group(2), False) or not m.group(1)
    return list(out.items())


def keep_choice(path: str, lines: List[str]) -> List[str]:
    """A freshly measured list with the user's own pick put back: their own servers first, then the picked ones,
    fastest first (one that didn't answer now: last), the others commented out. No pick: as it is.
    weekly_mirrors.py stands alone and has the same (PlunderGearTests/sources_test.py compares them)."""
    c = choices().get(path)
    if not c:
        return lines
    on, own = c["on"], [s for s in c.get("own") or [] if s in c["on"]]
    got = [s for s, _on in servers_of("\n".join(l for l in lines if not l.startswith("#")))]
    picked = own + [s for s in got if s in on and s not in own]
    picked += [s for s in on if s not in picked]
    return [l for l in lines if l.startswith("#") and not re.match(r"#\s*Server\s*=", l)] + \
        [f"Server = {s}" for s in picked] + [f"#Server = {s}" for s in got if s not in picked]


# ------------------------------------------------------------------ writing
def _write(path: str, text: str):
    """Whole or not at all."""
    tmp = path + ".plundergear-new"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def _note(path: str, data: dict):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _write(path, json.dumps(data, indent=1))


def _backup(path: str):
    """As root_helper's: <file>-backup-<time>, the newest three stay."""
    shutil.copy2(path, f"{path}-backup-{time.strftime('%Y%m%d-%H%M%S')}")
    for old in sorted(glob.glob(glob.escape(path) + "-backup*"), key=os.path.getmtime, reverse=True)[3:]:
        os.unlink(old)


def _write_conf(text: str):
    """pacman.conf - put back at once if pacman can't read the new one."""
    old = read(PACMAN_CONF)
    bak = PACMAN_CONF + ".plundergear-bak"
    if not os.path.exists(bak):
        shutil.copy2(PACMAN_CONF, bak)
    _write(PACMAN_CONF, text.rstrip("\n") + "\n")
    p = subprocess.run(["pacman-conf", "--repo-list"], env=ENV, capture_output=True, text=True)
    if p.returncode != 0:
        _write(PACMAN_CONF, old)
        raise RuntimeError("pacman can't read the new settings - the old ones are back: " + (p.stderr or "").strip())


def _try(name: str, section: List[str]):
    """The source's package list is downloaded with a config of its own: it works, and only this list is new."""
    opts, inside = [], False
    for line in read(PACMAN_CONF).splitlines():
        if re.match(r"\s*\[", line):
            inside = line.strip().startswith("[options]")
        if inside and line.strip() and not line.lstrip().startswith("#"):
            opts.append(line)
    tmp = f"/run/plundergear-source-{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(opts or ["[options]", "Architecture = auto"]) + "\n\n" + "\n".join(section) + "\n")
    try:
        if run(["pacman", "-Sy", "--noconfirm", "--config", tmp]) != 0:
            raise RuntimeError(f"{name} doesn't answer - nothing was changed for it")
    finally:
        os.unlink(tmp)


def _find(name: str, on: Optional[bool] = None) -> Repo:
    r = next((r for r in parse(read(PACMAN_CONF)) if r.name == name and (on is None or r.on == on)), None)
    if r is None:
        raise RuntimeError(f"{name} is not in pacman.conf" + ("" if on is None else " (switched on)" if on else
                                                             " (switched off)"))
    return r


def mirrors(file: str, on: List[str], off: List[str], own: List[str]):
    used = [p for r in parse(read(PACMAN_CONF)) if r.on for p in r.include]
    if file not in used or os.path.dirname(file) != PACMAN_D or os.path.islink(file) or not os.path.isfile(file):
        raise RuntimeError(f"{file} is not one of pacman's mirror lists")
    if "manjaro" in os_words() and os.path.basename(file) == "mirrorlist":
        raise RuntimeError("Manjaro's pacman-mirrors looks after this list")
    if not on or not all(re.fullmatch(URL, s) for s in on + off + own):
        raise RuntimeError("at least one good server address is needed - the list stays")
    off = [s for s in off if s not in on]
    own = [s for s in own if s in on]
    text = "# Set in PlunderGear: Updates > Mirrors > Manage\n" + "".join(f"Server = {s}\n" for s in on) + \
        "".join(f"#Server = {s}\n" for s in off)
    _backup(file)
    _write(file, text)
    if os.path.basename(file) == "cachyos-mirrorlist":
        for copy, part in CACHYOS_COPIES.items():
            c = os.path.join(PACMAN_D, copy)
            if os.path.exists(c):
                _backup(c)
                _write(c, text.replace("/$arch/", f"/{part}/"))
    st = choices()
    st.pop(file, None)
    if off or own:
        st[file] = {"on": on, "own": own}
    _note(CHOICE, st)
    say(f"{file}: {len(on)} servers in use")


def switch(name: str, on: bool):
    r = _find(name, not on)
    lines = read(PACMAN_CONF).splitlines()
    part = lines[r.first:r.last]
    st = notes()
    if on:
        part = [re.sub(r"^#\s?", "", l) for l in part]
        _try(name, part)
        st["off"].pop(name, None)
    else:
        pk = _may_go(name)
        # its lines together (that is how it is found again), comments and empty lines between them after
        own = [l for l in part if l.strip() and not l.lstrip().startswith("#")]
        part = ["#" + l.strip() for l in own] + [l for l in part if l not in own]
        st["off"][name] = pk
    _write_conf("\n".join(lines[:r.first] + part + lines[r.last:]))
    if not on:
        _forget_list(name)
    _note(NOTES, st)
    say(f"{name}: {'on' if on else 'off'}")


def _may_go(name: str) -> List[str]:
    if protected(name):
        raise RuntimeError(f"{name} is part of the system - it stays")
    if cpu_on() and (name == "cachyos" or name in cpu_repos(cpu_on())):
        raise RuntimeError("CachyOS's builds for the processor have to go first")
    pk = installed_from().get(name, [])
    why = needed(name, pk)
    if why:
        raise RuntimeError(f"{name} is still needed by: " + ", ".join(pk[:12]))
    return pk


def _forget_list(name: str):
    for ext in ("db", "db.sig", "files", "files.sig"):
        f = os.path.join(SYNC, f"{name}.{ext}")
        if os.path.exists(f):
            os.unlink(f)


def remove(name: str):
    r = _find(name)
    st = notes()
    pk = _may_go(name) if r.on else st["off"].get(name, [])
    lines = read(PACMAN_CONF).splitlines()
    first = r.first
    if first and lines[first - 1].startswith("# PlunderGear:"):
        first -= 1
    while first and not lines[first - 1].strip() and (r.last >= len(lines) or not lines[r.last].strip()):
        first -= 1
    _write_conf("\n".join(lines[:first] + lines[r.last:]))
    _forget_list(name)
    ring = st["rings"].pop(name, "")
    if ring and ring in _ask("pacman", "-Qq").split():
        run(["pacman", "-Rn", "--noconfirm", ring])
        pk = [p for p in pk if p != ring]
    key = st["keys"].pop(name, "")
    if key and key not in st["keys"].values():
        run(["pacman-key", "--delete", key])
    st["off"][name] = pk                         # Clean-up must not call them dropped by their makers
    if not pk:
        st["off"].pop(name)
    _note(NOTES, st)
    say(f"{name}: removed")


def _keyring(name: str) -> str:
    """The source's own keyring package, not in yet: its packages may be signed by more people than the one key
    says (Chaotic-AUR: chaotic-keyring, VM test 12-07). It is signed with that key itself."""
    has = [l.split()[1] for l in _ask("pacman", "-Sl", name).splitlines() if len(l.split()) >= 2]
    ring = next((r for r in (f"{name}-keyring", re.split(r"[-_.]", name)[0] + "-keyring") if r in has), "")
    return "" if ring in _ask("pacman", "-Qq").split() else ring


def add(name: str, server: str, key: str = "", unsigned: bool = False):
    key = key.upper()
    if not re.fullmatch(NAME, name) or name in ("options", "local") or not re.fullmatch(URL, server) or \
            (key and not re.fullmatch(KEY, key)):
        raise RuntimeError("not a good name, address or key")
    if any(r.name == name for r in parse(read(PACMAN_CONF))):
        raise RuntimeError(f"{name} is there already")
    new_key = bool(key) and subprocess.run(["pacman-key", "--list-keys", key], env=ENV,
                                           capture_output=True).returncode != 0
    try:
        if key and (run(["pacman-key", "--recv-keys", key, "--keyserver", KEYSERVER]) != 0 or
                    run(["pacman-key", "--lsign-key", key]) != 0):
            raise RuntimeError(f"the key {key} could not be fetched - nothing was changed")
        section = [f"[{name}]"] + (["SigLevel = Optional TrustAll"] if unsigned else []) + [f"Server = {server}"]
        _try(name, section)
        _write_conf(read(PACMAN_CONF).rstrip("\n") +
                    "\n\n# PlunderGear: added by you - last, so the system's own packages stay first\n" +
                    "\n".join(section))
    except Exception:
        if new_key:
            run(["pacman-key", "--delete", key])
        raise
    st = notes()
    st["off"].pop(name, None)
    if new_key:
        st["keys"][name] = key
    ring = _keyring(name) if key else ""
    if ring and run(["pacman", "-S", "--needed", "--noconfirm", f"{name}/{ring}"]) == 0:
        st["rings"][name] = ring
    _note(NOTES, st)
    say(f"{name}: added")


def cachyos():
    if "manjaro" in os_words() or "artix" in os_words():
        raise RuntimeError("CachyOS's packages are built for Arch's versions - not for this system")
    _firstaid().add_cachyos_repo()


# ------------------------------------------------------------------ CachyOS's builds for this processor (v3 / v4 / Zen 4)
# what the levels need, as /proc/cpuinfo calls it (the x86-64 psABI; Zen 4: what gcc's znver4 adds and packages use)
_V3 = {"avx", "avx2", "bmi1", "bmi2", "f16c", "fma", "abm", "movbe", "xsave"}
_V4 = _V3 | {"avx512f", "avx512bw", "avx512cd", "avx512dq", "avx512vl"}
_ZEN4 = _V4 | {"avx512_bf16", "avx512_bitalg", "avx512_vbmi2", "avx512_vnni", "avx512_vpopcntdq", "avx512ifma",
               "avx512vbmi", "clwb", "clzero", "gfni", "sha_ni", "sse4a", "vaes", "vpclmulqdq", "wbnoinvd"}


def cpu_level(text: Optional[str] = None) -> str:
    """"znver4" / "v4" / "v3" / "" (too old for any): the builds EVERY core of this processor can run."""
    text = read("/proc/cpuinfo") if text is None else text
    cores = [set(f.split()) for f in re.findall(r"^flags\s*:\s*(.*)$", text, re.M)]
    if not cores:
        return ""
    flags = set.intersection(*cores)
    if "AuthenticAMD" in text and _ZEN4 <= flags:
        return "znver4"
    return "v4" if _V4 <= flags else "v3" if _V3 <= flags else ""


def cpu_repos(level: str) -> List[str]:
    return [f"cachyos-{level}", f"cachyos-core-{level}", f"cachyos-extra-{level}"]


def cpu_list(level: str) -> str:
    """The mirror list (and its package): Zen 4's builds lie beside v4's."""
    return "cachyos-v3-mirrorlist" if level == "v3" else "cachyos-v4-mirrorlist"


def cpu_on(text: Optional[str] = None) -> str:
    """The level PlunderGear switched on ("" = none)."""
    text = read(PACMAN_CONF) if text is None else text
    m = re.search(re.escape(CPU_MARK) + r"\n\[cachyos-(v3|v4|znver4)\]\n", text)
    return m.group(1) if m and CPU_END in text else ""


def cpu_conf(text: str, level: str) -> str:
    """pacman.conf with the three repositories before [core], and their kind of package allowed (Arch's pacman takes
    only x86_64 with "auto"; the first word is what $arch stands for)."""
    arch = "x86_64 x86_64_v3" + ("" if level == "v3" else " x86_64_v4")
    core = next((r for r in parse(text) if r.name == "core" and r.on), None)
    if core is None:
        raise RuntimeError("[core] is not in pacman.conf")
    lines = text.splitlines()
    part = [CPU_MARK]
    for r in cpu_repos(level):
        part += [f"[{r}]", f"Include = {PACMAN_D}/{cpu_list(level)}"]
    lines[core.first:core.first] = part + [CPU_END, ""]
    text = "\n".join(lines) + "\n"
    if re.search(r"^\s*Architecture\s*=", text, re.M):
        return re.sub(r"^\s*Architecture\s*=.*$", f"Architecture = {arch}", text, count=1, flags=re.M)
    return re.sub(r"^\s*\[options\].*$", lambda m: m.group(0) + f"\nArchitecture = {arch}", text, count=1, flags=re.M)


def cpu_conf_off(text: str, arch: str) -> str:
    """arch: the old Architecture line ("" = there was none)."""
    text = re.sub(re.escape(CPU_MARK) + r"\n.*?" + re.escape(CPU_END) + r"\n\n?", "", text, flags=re.S)
    return re.sub(r"^Architecture = x86_64 x86_64_v3.*\n", lambda _m: arch + "\n" if arch else "", text, count=1,
                  flags=re.M)


def _ask(*argv) -> str:
    return subprocess.run(list(argv), env=ENV, capture_output=True, text=True).stdout


def _info(*argv) -> Dict[str, Dict[str, str]]:
    """{package: {field: its value}} of pacman -Qi / -Si (the first one of a name counts)."""
    out: Dict[str, Dict[str, str]] = {}
    for block in _ask("pacman", *argv).split("\n\n"):
        d = {m.group(1).strip(): m.group(2).strip() for m in re.finditer(r"^(\S[^:\n]*?)\s*: (.*)$", block, re.M)}
        if d.get("Name"):
            out.setdefault(d["Name"], d)
    return out


def cpu_note() -> dict:
    try:
        st = json.loads(read(CPU_NOTE) or "{}")
    except ValueError:
        st = {}
    return st if isinstance(st, dict) else {}


def cpu_back() -> tuple:
    """(to put in again from the other repositories, what nobody else has) when the processor's builds go: every
    package built for a level or taken from the three repositories; what they replaced (zlib) comes back for what
    replaced it (zlib-ng-compat)."""
    level, st = cpu_on(), cpu_note()
    three = cpu_repos(level)
    rows = [l.split()[:2] for l in _ask("pacman", "-Sl").splitlines() if len(l.split()) >= 2]
    theirs = {n for r, n in rows if r in three}
    other = {n for r, n in rows if r not in three}
    have = _info("-Qi")
    built = {n for n, d in have.items() if d.get("Architecture", "").startswith("x86_64_v") or
             (n in theirs and "cachyos" in d.get("Packager", "").lower())}
    gone = [n for n in _words(st.get("gone")) if n not in have and n in other]
    stand_in = {n for n in _words(st.get("new")) if n in have and
                {re.split(r"[<>=]", x)[0] for x in (have[n].get("Conflicts With", "") + " " +
                                                    have[n].get("Replaces", "")).split()} & set(gone)}
    back = sorted((built & other) - stand_in) + gone
    return back, sorted(built - other - stand_in)


def cpu_switch_on():
    text, level = read(PACMAN_CONF), cpu_level()
    words = os_words()
    if not words or words[0] == "cachyos" or {"manjaro", "artix"} & set(words):
        raise RuntimeError("CachyOS's builds for the processor are not for this system")
    if not level:
        raise RuntimeError("this processor is too old for them")
    if any(r.on and r.name.startswith("cachyos-") for r in parse(text)):
        raise RuntimeError("CachyOS's builds for the processor are on already")
    if not any(r.on and r.name == "cachyos" for r in parse(text)):
        raise RuntimeError("CachyOS's package source has to be on first")
    ml = cpu_list(level)
    path = os.path.join(PACMAN_D, ml)
    if run(["pacman", "-S", "--needed", "--noconfirm", ml]) != 0:
        raise RuntimeError(f"{ml} could not be installed - nothing was changed")
    base = os.path.join(PACMAN_D, "cachyos-mirrorlist")
    if base in choices() and read(base):          # the servers the user picked
        _write(path, read(base).replace("/$arch/", f"/{CACHYOS_COPIES[ml]}/"))
    for r in cpu_repos(level):
        _try(r, [f"[{r}]", f"Include = {path}"])
    m = re.search(r"^\s*Architecture\s*=.*$", text, re.M)
    before = _ask("pacman", "-Q")
    _note(CPU_NOTE, {"level": level, "arch": m.group(0).strip() if m else "", "gone": [], "new": []})
    _write_conf(cpu_conf(text, level))
    _firstaid().guard_cachyos()                   # the user's own AUR programs stay theirs
    rc = stream(["pacman", "-Syu", "--noconfirm"])
    after = _ask("pacman", "-Q")
    had, has = ({l.split()[0] for l in t.splitlines() if l.strip()} for t in (before, after))
    st = dict(cpu_note(), gone=sorted(had - has), new=sorted(has - had))
    if rc != 0:
        if after == before:                       # nothing came in: as it was
            _cpu_out(st)
            raise RuntimeError("the update with CachyOS's builds didn't work - nothing was changed")
        _note(CPU_NOTE, st)
        raise RuntimeError("the update with CachyOS's builds stopped halfway - run Updates again")
    _note(CPU_NOTE, st)
    say(f"CachyOS's builds for this processor ({level}): on")


def _cpu_out(st: dict):
    """The lines, lists and notes go."""
    level = cpu_on()
    _write_conf(cpu_conf_off(read(PACMAN_CONF), str(st.get("arch") or "")))
    for r in cpu_repos(level):
        _forget_list(r)
    if cpu_list(level) in _ask("pacman", "-Qq").split():
        run(["pacman", "-Rn", "--noconfirm", cpu_list(level)])
    if os.path.exists(CPU_NOTE):
        os.unlink(CPU_NOTE)


def cpu_switch_off():
    if not cpu_on():
        raise RuntimeError("CachyOS's builds for the processor were not switched on here")
    st, old = cpu_note(), read(PACMAN_CONF)
    back, rest = cpu_back()
    # one step for all of it, with the updates there are: no mix of the two in between. The old settings stay in
    # place until it worked. --ask=4: yes to "zlib and zlib-ng-compat are in conflict, remove zlib-ng-compat?"
    _write_conf(cpu_conf_off(old, str(st.get("arch") or "")))
    argv = ["pacman", "-Syu", "--noconfirm", "--ask=4"]
    if stream(argv + back, " ".join(argv) + f" ({len(back)} packages)") != 0:
        _write_conf(old)
        raise RuntimeError("the packages could not be put back - CachyOS's builds stay on")
    _write_conf(old)
    _cpu_out(st)
    alone = set(_ask("pacman", "-Qdtq").split()) & set(_words(st.get("new")))
    if alone:
        run(["pacman", "-Rn", "--noconfirm"] + sorted(alone))
    if rest:
        say("still CachyOS's build, nobody else has them: " + ", ".join(rest))
    say("CachyOS's builds for this processor: off")


def _words(v) -> List[str]:
    return [str(x) for x in v][:2000] if isinstance(v, list) else []


def apply(steps: List[dict]) -> int:
    """One that fails doesn't stop the others; 1 = something did."""
    bad = 0
    for s in sorted((s for s in steps if isinstance(s, dict) and s.get("do") in STEPS),
                    key=lambda s: STEPS.index(s["do"])):
        do, name = s["do"], str(s.get("repo") or "")
        try:
            if do == "mirrors":
                mirrors(str(s.get("file")), _words(s.get("on")), _words(s.get("off")), _words(s.get("own")))
            elif do in ("on", "off"):
                switch(name, do == "on")
            elif do == "remove":
                remove(name)
            elif do == "add":
                add(name, str(s.get("server") or ""), str(s.get("key") or ""), s.get("unsigned") is True)
            elif do == "cpu-on":
                cpu_switch_on()
            elif do == "cpu-off":
                cpu_switch_off()
            else:
                cachyos()
        except Exception as e:                   # noqa: BLE001 - shown in the job's log
            say(f"@@FAILED {e}")
            bad = 1
    return bad


def main(plan_path: str, uid: str) -> int:
    if os.geteuid() != 0 or not re.fullmatch(rf"/run/user/{int(uid)}/plundergear-sources-[0-9-]+\.json", plan_path):
        return 2
    try:
        fd = os.open(plan_path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as f:
            if os.fstat(f.fileno()).st_uid != int(uid):
                raise OSError("not the user's own file")
            plan = json.loads(f.read(4_000_000))
        os.unlink(plan_path)
    except (OSError, ValueError) as e:
        say(f"The plan could not be read ({e}).")
        return 2
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        return 2
    return apply(plan["steps"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
