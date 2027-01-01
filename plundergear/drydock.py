# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Dry dock: keeping the ship sound - updates with the Arch news, snapshots, clean-up, mirrors.

Built from the 11-19 reinstall scripts (rendszer-frissites.sh = Arch-Update's steps,
rendszer-takaritas.sh, mirrorok-rangsorolasa.sh). Everything here only READS; the changes are
installer jobs (installer.py), the root parts fixed actions of root_helper.py."""

import glob
import html
import json
import os
import re
import shutil
import stat
import subprocess
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

HOME = Path.home()
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "plundergear"
NEWS_URL = "https://archlinux.org/feeds/news/"
MANJARO_NEWS_URL = "https://forum.manjaro.org/c/announcements/stable-updates/12"
NEWS_TTL_S = 3600
# Mirror lists PlunderGear can rank: file name in /etc/pacman.d -> (key, shown name). The key is
# rate-mirrors' name for it, and the only word the root side takes (it maps it to the file itself).
# Which ones a system has comes from pacman.conf's Include lines - every Arch-family distro differs.
MIRROR_KINDS = {"mirrorlist": ("arch", "Arch"), "mirrorlist-arch": ("arch", "Arch"),
                "endeavouros-mirrorlist": ("endeavouros", "EndeavourOS"), "cachyos-mirrorlist": ("cachyos", "CachyOS"),
                "chaotic-mirrorlist": ("chaotic-aur", "Chaotic-AUR"), "rebornos-mirrorlist": ("rebornos", "RebornOS"),
                "arcolinux-mirrorlist": ("arcolinux", "ArcoLinux"), "blackarch-mirrorlist": ("blackarch", "BlackArch"),
                "archlinuxcn-mirrorlist": ("archlinuxcn", "Arch Linux CN")}
# CachyOS' CPU-level lists are copies of cachyos-mirrorlist with another path part - written with it
CACHYOS_COPIES = ("cachyos-v3-mirrorlist", "cachyos-v4-mirrorlist")
MIRRORLISTS = [("arch", "Arch", Path("/etc/pacman.d/mirrorlist")),          # the fallback without pacman.conf
               ("endeavouros", "EndeavourOS", Path("/etc/pacman.d/endeavouros-mirrorlist"))]


# every Arch-family distro's own signing keys - updated first, so the rest's signatures check out
KEYRINGS = ("archlinux-keyring", "endeavouros-keyring", "cachyos-keyring", "manjaro-keyring", "chaotic-keyring",
            "artix-keyring", "rebornos-keyring", "arcolinux-keyring", "blackarch-keyring", "archlinuxcn-keyring")


def keyrings_here(known: List[str]) -> List[str]:
    """The installed key packages the package sources have (a distro's left-over one would stop pacman)."""
    have = [k for k in KEYRINGS if k in known or glob.glob(f"/var/lib/pacman/local/{k}-[0-9]*")]
    return [k for k in have if k in known or _run(["pacman", "-Si", k]).strip()]


def system_name() -> str:
    """The distro's short name for its packages ("Arch", "CachyOS", "EndeavourOS", "Manjaro" ...)."""
    name = ""
    try:
        for line in open("/etc/os-release"):
            if line.startswith("NAME="):
                name = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    name = re.sub(r"\s*(GNU/)?Linux$", "", name).strip()
    return name or "Arch"


def os_id() -> str:
    """ID (and ID_LIKE) from os-release, lower case: "cachyos arch", "manjaro arch", "artix" ..."""
    vals = {}
    try:
        for line in open("/etc/os-release"):
            k, _, v = line.strip().partition("=")
            vals[k] = v.strip('"')
    except OSError:
        pass
    return (vals.get("ID", "") + " " + vals.get("ID_LIKE", "")).strip().lower()


def pacman_includes(conf: str = "/etc/pacman.conf") -> List[Path]:
    """The mirror list files the switched-on repositories use, in pacman.conf order."""
    out: List[Path] = []
    try:
        lines = open(conf, errors="replace").read().splitlines()
    except OSError:
        return [p for _k, _n, p in MIRRORLISTS if p.exists()]
    for line in lines:
        m = re.match(r"\s*Include\s*=\s*(\S+)", line)
        if m:
            p = Path(m.group(1))
            if p not in out and p.parent == Path("/etc/pacman.d"):
                out.append(p)
    return out


def _run(cmd: List[str], timeout: int = 60) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def dropped_packages() -> List[tuple]:
    """[(name, installed bytes)] of packages installed from the distro's own repositories (Arch, EndeavourOS,
    CachyOS, Manjaro...) that the
    repositories don't have any more (pacman -Qm + an official packager) and that nothing else needs.
    After Plasma 6.8 e.g. kwin-x11 and kgamma - yay would otherwise build them from the AUR at every update."""
    foreign = _run(["pacman", "-Qmq"]).split()
    from plundergear import sources_root                # the user switched their source off: not dropped by anyone
    kept = {p for v in sources_root.notes()["off"].values() for p in v}
    foreign = [p for p in foreign if p not in kept]
    if not foreign:
        return []
    cand = {}                       # name -> (size, required by)
    for block in _run(["pacman", "-Qi"] + foreign).split("\n\n"):
        f = {}
        key = ""
        for line in block.splitlines():
            k, sep, v = line.partition(":")
            if sep and not line.startswith(" "):
                key = k.strip()
                f[key] = v.strip()
            elif key:                                   # wrapped long lists
                f[key] += " " + line.strip()
        name, packager = f.get("Name"), f.get("Packager", "")
        if not name or not re.search(r"@(archlinux\.org|endeavouros\.com|cachyos\.org|manjaro\.org|"
                                     r"garudalinux\.org|artixlinux\.org)>", packager):
            continue
        m = re.match(r"([\d.,]+)\s*(\w+)", f.get("Installed Size", ""))
        size = int(float(m.group(1).replace(",", ".")) * _UNITS.get(m.group(2), 1)) if m else 0
        req = set(f.get("Required By", "None").split()) - {"None"}
        cand[name] = (size, req)
    # never a kernel (Manjaro drops a series from its repo while it still runs the computer), nor its parts
    kernels = _kernels()
    for n in list(cand):
        base = re.sub(r"-(headers|nvidia(-open)?|docs)$", "", n)
        if n in kernels or base in kernels:
            del cand[n]
    # keep the ones nothing needs - or only other dropped ones (kwin-x11 under plasma-x11-session)
    keep = set(cand)
    changed = True
    while changed:
        changed = False
        for n in list(keep):
            if not cand[n][1] <= keep:
                keep.discard(n)
                changed = True
    return [(n, cand[n][0]) for n in sorted(keep)]


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def du(*paths, frees: bool = False) -> int:
    """Bytes under paths (files not followed through symlinks; unreadable ones skipped). A hard-linked file
    counts once (PlunderHub links one Proton into Steam, Heroic and Bottles). frees=True: only what deleting
    these paths would really give back - a file that also has a name somewhere else stays on the disk."""
    total = 0
    seen = set()

    def add(st):
        nonlocal total
        key = (st.st_dev, st.st_ino)
        if key in seen:
            return
        seen.add(key)
        if frees and st.st_nlink > 1:
            return
        total += st.st_size
    for p in paths:
        p = Path(p)
        try:
            if p.is_symlink():
                continue
            if p.is_file():
                add(p.stat())
                continue
        except OSError:
            continue
        for root, _dirs, files in os.walk(p, onerror=lambda e: None):
            for f in files:
                try:
                    add(os.lstat(os.path.join(root, f)))
                except OSError:
                    pass
    return total


# ------------------------------------------------------------------ Arch news

@dataclass
class News:
    title: str
    link: str
    when: float             # unix time
    text: str               # plain, shortened
    manual: bool            # asks for a manual step at the next update
    new: bool = False       # came out after the last full update


_LAST_UP = {"key": "not yet", "when": 0.0}


def last_upgrade_known():
    """The last full update's time if it was worked out for the pacman log / package list as they are now,
    else None (then last_upgrade() works it out - pacman -Q, not on the window's thread)."""
    return _LAST_UP["when"] if _LAST_UP["key"] == _last_up_key() else None


def _last_up_key():
    try:
        st = os.stat("/var/log/pacman.log")
        return (st.st_mtime_ns, st.st_size, os.stat("/var/lib/pacman/local").st_mtime_ns)
    except OSError:
        return None


def last_upgrade() -> float:
    key = _last_up_key()
    if _LAST_UP["key"] == key:
        return _LAST_UP["when"]
    try:
        when = _last_upgrade()
    except Exception:                              # noqa: BLE001 - remembered as unknown, never asked in a loop
        when = 0.0
    _LAST_UP.update(key=key, when=when)
    return when


def _last_upgrade() -> float:
    """When pacman last ran a full system upgrade (0 = never / can't tell)."""
    try:
        with open("/var/log/pacman.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 2_000_000))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return 0.0
    # an upgrade that got through: "starting full system upgrade" followed by a finished transaction
    # before pacman's next command (a refused one - conflicts, no space - logs the start line too)
    starts = list(re.finditer(r"^\[([0-9T:+-]+)\] \[PACMAN\] starting full system upgrade", text, re.M))
    # the log lives outside the system snapshot: after going back to a snapshot it still lists upgrades the
    # system no longer has -> an upgrade counts only if (a sample of) what it put in is still installed
    for m in reversed(starts):
        try:
            when = time.mktime(time.strptime(m.group(1)[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            continue
        nxt = re.search(r"^\[[^]]+\] \[PACMAN\] ", text[m.end():], re.M)
        part = text[m.end():m.end() + nxt.start()] if nxt else text[m.end():]
        if "there is nothing to do" in part:
            return when
        if "[ALPM] transaction completed" not in part:
            continue
        ups = re.findall(r"\[ALPM\] upgraded (\S+) \(\S+ -> (\S+)\)", part)
        sample = ups[:: max(1, len(ups) // 5)][:5]
        if sample:
            have = dict(l.split()[:2] for l in _run(["pacman", "-Q"] + [n for n, _v in sample]).splitlines()
                        if len(l.split()) >= 2)
            if any(have.get(n) != v for n, v in sample):
                continue                                # gone back to a snapshot from before it
        return when
    return 0.0


def _plain(markup: str, limit: int = 420) -> str:
    text = re.sub(r"<(br|/p|/li)\s*/?>", "\n", markup, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


_MANUAL = re.compile(r"manual intervention|requires? (manual|user) |intervention required|must be (done|run)",
                     re.I)


NEWS_INDEX = "https://archlinux.org/news/"
NEWS_COUNT = 30           # ~2-3 years of Arch news: every manual step that can still matter
_ROW = re.compile(r'<td>(\d{4}-\d{2}-\d{2})</td>\s*<td class="wrap"><a href="(/news/[^"]+)"[^>]*>([^<]+)</a>', re.S)


def _fetch(url: str, cache: Path, ttl: float) -> Optional[bytes]:
    """url's body, from the cache when it's younger than ttl; the stale copy when offline."""
    try:
        if time.time() - cache.stat().st_mtime < ttl:
            return cache.read_bytes()
    except OSError:
        pass
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PlunderGear"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(4_000_000)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(data)
        return data
    except OSError:
        try:
            return cache.read_bytes()
        except OSError:
            return None


def news(refresh: bool = False, ttl: Optional[float] = None) -> List[News]:
    """The last NEWS_COUNT Arch news, newest first: titles and dates from archlinux.org/news, the text
    of the newest ten from the RSS feed (the rest is read when opened). Network - off the GTK thread."""
    ttl = 0 if refresh else (NEWS_TTL_S if ttl is None else ttl)
    since = last_upgrade()
    texts = {}
    rss = _fetch(NEWS_URL, CACHE / "arch-news.xml", ttl)
    if rss:
        try:
            for item in ET.fromstring(rss).iter("item"):
                link = (item.findtext("link") or "").strip().rstrip("/")
                texts[link.rsplit("/", 1)[-1]] = item.findtext("description") or ""
        except ET.ParseError:
            pass
    page = _fetch(NEWS_INDEX, CACHE / "arch-news-index.html", ttl)
    out: List[News] = []
    for date, href, title in _ROW.findall(page.decode("utf-8", "replace") if page else "")[:NEWS_COUNT]:
        title = html.unescape(title).strip()
        try:
            when = time.mktime(time.strptime(date, "%Y-%m-%d")) + 12 * 3600
        except ValueError:
            when = 0.0
        slug = href.strip("/").rsplit("/", 1)[-1]
        body = texts.get(slug, "")
        out.append(News(title, "https://archlinux.org" + href, when, _plain(body),
                        bool(_MANUAL.search(title + " " + _plain(body, 5000))),
                        bool(since and when > since + 86400 / 2 and when > time.time() - 120 * 86400)))
    return out


def news_text(n: "News") -> str:
    """The whole article as Pango markup (fetched once, then kept)."""
    slug = n.link.rstrip("/").rsplit("/", 1)[-1]
    data = _fetch(n.link, CACHE / "news" / f"{slug}.html", 30 * 86400)
    m = re.search(r'<div class="article-content"[^>]*>(.*?)</div>\s*</div>', data.decode("utf-8", "replace"), re.S) \
        if data else None
    return html_to_markup(m.group(1)) if m else html.escape(n.text or "The article could not be read - open it on archlinux.org.")


def html_to_markup(src: str) -> str:
    """The little HTML Arch news use (p, ul/ol/li, code, pre, a, strong/em, h2-h4) as Pango markup."""
    blocks = []

    def keep_pre(m):                       # code blocks keep their line breaks
        body = re.sub(r"</?code[^>]*>", "", m.group(1))
        blocks.append("<tt>" + body.strip("\n") + "</tt>")
        return f"\x00{len(blocks) - 1}\x00"
    s = re.sub(r"<pre[^>]*>(.*?)</pre>", keep_pre, src, flags=re.S)
    s = re.sub(r"\s*\n\s*", " ", s)
    s = re.sub(r"<h\d[^>]*>(.*?)</h\d>", r"\n\n<b>\1</b>\n", s, flags=re.S)
    s = re.sub(r"<li[^>]*>", "\n  •  ", s)
    s = re.sub(r"</(p|ul|ol)>", "\n\n", s)
    s = re.sub(r"<br\s*/?>", "\n", s)
    for a, b in (("strong", "b"), ("em", "i"), ("code", "tt")):
        s = re.sub(rf"<{a}[^>]*>", f"<{b}>", s).replace(f"</{a}>", f"</{b}>")
    s = re.sub(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>',
               lambda m: '<a href="{}">{}</a>'.format(
                   html.escape(urllib.parse.urljoin("https://archlinux.org/", html.unescape(m.group(1)))),
                   m.group(2)), s, flags=re.S)
    s = re.sub(r"<(?!/?(b|i|tt|a)\b)[^>]*>", "", s)
    s = re.sub(r"\x00(\d+)\x00", lambda m: "\n" + blocks[int(m.group(1))] + "\n", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n[ \t]+(?!•)", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", s)


# ------------------------------------------------------------------ after an update

def restart_needed() -> bool:
    """The running kernel's modules are gone = a new kernel was installed."""
    return not Path(f"/usr/lib/modules/{os.uname().release}").is_dir()


def config_leftovers() -> List[str]:
    """.pacnew / .pacsave files under /etc (a new default config next to the one in use)."""
    found = []
    for root, _dirs, files in os.walk("/etc", onerror=lambda e: None):
        found += [os.path.join(root, f) for f in files if f.endswith((".pacnew", ".pacsave"))]
    return sorted(found)


# files the plain new copy would wipe out: only Keep / Merge is offered (the root side refuses the new copy too)
NEVER_NEW = {
    "/etc/passwd": "It holds your user accounts - the new copy has none of them. Keep yours.",
    "/etc/shadow": "It holds your passwords - the new copy has none of them. Keep yours.",
    "/etc/group": "It holds your groups (who is administrator) - the new copy has none. Keep yours.",
    "/etc/gshadow": "It holds your groups - the new copy has none of them. Keep yours.",
    "/etc/fstab": "It tells the computer where your drives go - the new copy is empty. Keep yours.",
    "/etc/crypttab": "It unlocks your encrypted drives - the new copy is empty. Keep yours.",
}


def config_risk(path: str) -> str:
    """Why taking the new copy would break something here ("" = nothing known). A distro (CachyOS,
    EndeavourOS, Manjaro...) ships its own pacman.conf / mirror lists - the plain new copy from Arch's
    package lacks their repositories or has every server switched off."""
    if not path.endswith(".pacnew"):
        return ""
    cur = path[:-len(".pacnew")]
    if cur in NEVER_NEW:                     # first: a user can't even read some of them
        return NEVER_NEW[cur]
    try:
        new_text = open(path, errors="replace").read()
        cur_text = open(cur, errors="replace").read()
    except OSError:
        return ""
    base = os.path.basename(cur)
    if base == "sudoers" or cur.startswith("/etc/sudoers.d/"):
        if re.search(r"(?m)^\s*%wheel\s", cur_text) and not re.search(r"(?m)^\s*%wheel\s", new_text):
            return "The new one doesn't let administrators (wheel) use sudo - you would lose sudo. Keep yours."
    if os.path.basename(cur) == "resolv.conf" and (os.path.islink(cur) or re.search(
            r"(?i)generated by|managed by|systemd-resolved|NetworkManager", cur_text)):
        return "Your network program writes this file itself - keep yours, or the internet may stop working."
    if os.path.basename(cur) == "pacman.conf":
        def repos(t):
            return {m for m in re.findall(r"(?m)^\s*\[([^\]]+)\]", t) if m != "options"}
        gone = sorted(repos(cur_text) - repos(new_text))
        if gone:
            lost = ", ".join(gone[:3]) + (" …" if len(gone) > 3 else "")
            return f"The new one lacks {lost} - updates from there would stop. Keep yours."
    if "mirrorlist" in os.path.basename(cur):
        def active(t):
            return any(l.strip().startswith("Server") for l in t.splitlines())
        if active(cur_text) and not active(new_text):
            return "The new one has every server switched off. Keep yours (Mirrors can rank a fresh one)."
    return ""


# which button is the better one (user 01-01: "Keep mine" was always the green one)
ADVICE = {
    "same": "The two are the same - the copy can go.",
    "closed": "Only root can read it, so the two can't be compared here - yours works, keep it.",
    "notext": "It isn't a text file - yours works, keep it.",
    "words": "Your settings are all in the new one - only its explanations changed.",
    "untouched": "You changed no setting in it - the new one brings the update's changes.",
    "adds": "All your settings are in the new one - the update only adds to them.",
    "nothing": "The update changed no setting - yours has everything.",
    "both": "You and the update both changed settings - Merge keeps yours and brings in the new ones.",
    "unsure": "The settings differ, and the old default isn't here to tell who changed what - look at them with Merge.",
    "gone": "Its program is gone. Delete it only if you won't need those settings again.",
    "oldsame": "The same as the one in use - the old copy can go.",
    "old": "You removed the program once and it is back with other settings - Compare shows what yours were.",
}


def _settings(text: str) -> List[str]:
    """A settings file's lines that do something, in order, spaces evened out (no comments, no empty lines).
    sudo's #include is a setting."""
    out = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if line and (line[0] not in "#;" or re.match(r"#include(dir)?\s", line)):
            out.append(re.sub(r"^([\w.-]+) ?= ?", r"\1=", line))
    return out


def _only_adds(old: List[str], new: List[str]) -> bool:
    """Everything of `old` is in `new`, in the same order."""
    it = iter(new)
    return all(line in it for line in old)


def config_base(cur: str, new_text: str) -> Optional[str]:
    """The default the user's file began as: the file in the newest cached package older than the installed one
    where it differs from the new default. None = no such package on this computer."""
    q = _run(["pacman", "-Qo", cur]).split()
    if len(q) < 2:
        return None
    name, ver = q[-2], q[-1]
    from plundergear import history
    found = {}
    for d in [history.PKG_CACHE] + history._user_caches(name):
        try:
            files = os.listdir(d)
        except OSError:
            continue
        for f in files:
            m = re.fullmatch(rf"{re.escape(name)}-({history.VERSION_RE})-[a-z0-9_]+\.pkg\.tar\.(zst|xz|gz)", f)
            if m:
                found[m.group(1)] = os.path.join(d, f)
    older = [v for v in found if _run(["vercmp", v, ver]).strip().startswith("-")]
    import functools
    older.sort(key=functools.cmp_to_key(lambda a, b: int(_run(["vercmp", a, b]).strip() or 0)), reverse=True)
    for v in older[:4]:
        try:
            p = subprocess.run(["bsdtar", "-xOqf", found[v], cur.lstrip("/")], capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        text = p.stdout.decode("utf-8", "replace")
        if p.returncode == 0 and text != new_text:
            return text
    return None


def config_advice(path: str) -> Tuple[str, str]:
    """(the better choice: "keep" / "new" / "merge" / "" = neither, why). The new one only when nothing of the user's
    is lost with it. Slow-ish (reads a cached package): not on the window's thread."""
    cur = path.rsplit(".", 1)[0]
    if path.endswith(".pacsave"):
        if not os.path.exists(cur):
            return "", ADVICE["gone"]
        try:
            same = open(cur, "rb").read() == open(path, "rb").read()
        except OSError:
            return "", ""
        return ("keep", ADVICE["oldsame"]) if same else ("", ADVICE["old"])
    risk = config_risk(path)
    if risk:
        return "keep", risk
    try:
        mine_b, new_b = open(cur, "rb").read(), open(path, "rb").read()
    except OSError:
        return "keep", ADVICE["closed"]
    if mine_b == new_b:
        return "keep", ADVICE["same"]
    if b"\0" in mine_b + new_b:
        return "keep", ADVICE["notext"]
    new_text = new_b.decode("utf-8", "replace")
    mine, new = _settings(mine_b.decode("utf-8", "replace")), _settings(new_text)
    if mine == new:
        return "new", ADVICE["words"]
    base_text = config_base(cur, new_text)
    if base_text is None:
        return "merge", ADVICE["unsure"]
    base = _settings(base_text)
    if mine == base:
        return "new", ADVICE["untouched"]
    if new == base:
        return "keep", ADVICE["nothing"]
    # a default the user took out on purpose would come back with the new one: then it isn't "only adds"
    if _only_adds(mine, new) and _only_adds(base, mine):
        return "new", ADVICE["adds"]
    if _only_adds(new, mine) and _only_adds(base, new):
        return "keep", ADVICE["nothing"]
    return "merge", ADVICE["both"]


# ------------------------------------------------------------------ clean-up

@dataclass
class CleanItem:
    id: str
    title: str
    text: str
    size: int                 # bytes it frees (-1 = can't tell before)
    default: bool = True      # ticked at first
    warn: str = ""            # said when ticked (saves, files you may want)
    root: bool = False        # needs the password
    names: List[str] = field(default_factory=list)   # what exactly (orphan packages, left-over apps)
    paths: List[str] = field(default_factory=list)   # what is deleted as the user


# never in ~/.cache: in use, slow to build again (shader caches = stutter in games)
KEEP_CACHE = ("mesa_shader_cache", "mesa_shader_cache_db", "radv_builtin_shaders", "nvidia", "nv_vulkan_cache",
              "plunderhub", "plunderhub-venv", "plundergear", "fontconfig", "kitty", "fish", "kioexec", "krunner",
              "plasmashell", "spectacle")
DEV_CACHE = ("uv", "pip", "pipx", "go-build", "node-gyp", "yarn", "pnpm", "typescript",
             "ProtonPlus")
BROWSER_CACHE = ("zen", "mozilla", "chromium", "google-chrome", "BraveSoftware", "vivaldi", "microsoft-edge",
                 "librewolf")
FLATPAK_BROWSERS = ("org.mozilla.firefox", "app.zen_browser.zen", "com.google.Chrome", "org.chromium.Chromium",
                    "com.brave.Browser", "com.vivaldi.Vivaldi", "com.microsoft.Edge", "io.gitlab.librewolf-community",
                    "io.github.ungoogled_software.ungoogled_chromium")
_SIZE = re.compile(r"disk space saved:\s*([\d.]+)\s*([KMGT]?i?B)")
_UNITS = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4}


KEEP_CHOICES = (1, 2, 3, 5, 10)


def keep_versions() -> int:
    """How many versions of each package Clean-up leaves (to go back to - History). User 12-09: 3 by default."""
    from plundergear import settings
    try:
        n = int(settings.get("keep_versions", 3))
    except (TypeError, ValueError):
        n = 3
    return n if n in KEEP_CHOICES else 3


def set_keep_versions(n: int):
    from plundergear import settings
    if n in KEEP_CHOICES:
        settings.set("keep_versions", n)


def _kept_back_args() -> List[str]:
    from plundergear import history
    names = sorted({n for v in history.held_packages().values() for n in v})
    return ["-i", ",".join(names)] if names else []


def _paccache_bytes(args: List[str]) -> int:
    m = _SIZE.search(_run(["paccache"] + args, timeout=120))
    return int(float(m.group(1)) * _UNITS.get(m.group(2), 1)) if m else 0


def _browser_cache_dirs() -> List[str]:
    """Only the cache folders inside the browsers' cache (logins, cookies and filter lists stay)."""
    out = []
    tops = [HOME / ".cache" / name for name in BROWSER_CACHE] + \
        [HOME / ".var/app" / a / "cache" for a in FLATPAK_BROWSERS]
    for top in tops:
        if not top.is_dir():
            continue
        for root, dirs, _files in os.walk(top):
            depth = Path(root).relative_to(top).parts
            for d in list(dirs):
                if d.lower() in ("cache2", "cache", "code cache", "gpucache", "startupcache"):
                    out.append(os.path.join(root, d))
                    dirs.remove(d)
            if len(depth) >= 3:
                dirs[:] = []
    return out


def _kernels() -> set:
    from plundergear import firstaid_root as FR
    return FR.kernels_here()


_DESKTOP = ("sddm", "plasma-login-manager", "gdm", "lightdm", "ly", "greetd", "plasma-desktop", "plasma-workspace", "kwin",
            "gnome-shell", "mutter", "hyprland", "pipewire", "systemd", "pacman")


def vital(name: str) -> bool:
    """Without it the computer may not start, show the desktop or get online."""
    return name in _DESKTOP or bool(_never_orphan().fullmatch(name)) or name in _kernels()


def _never_orphan():
    from plundergear import firstaid_root as FR
    return FR.NEVER_ORPHAN


def orphans() -> List[str]:
    """Packages that came in for another one and nothing needs now - without a kernel, its parts and the like."""
    from plundergear import firstaid_root as FR
    return FR.removable(_run(["pacman", "-Qtdq"]).split())


def flatpak_apps() -> Optional[set]:
    """The installed Flatpak apps; None = flatpak didn't say (then nobody's data counts as left behind)."""
    try:
        p = subprocess.run(["flatpak", "list", "--app", "--columns=application"], capture_output=True, text=True,
                           timeout=60, env={**os.environ, "LC_ALL": "C.UTF-8"})
    except (OSError, subprocess.SubprocessError):
        return None
    return set(p.stdout.split()) if p.returncode == 0 else None


def flatpak_unused() -> Optional[List[tuple]]:
    """[(name, branch, bytes)] `flatpak uninstall --unused` would take - asked without a terminal it lists them and
    answers its own question with no. None = can't tell."""
    out = []
    for scope, top in (("--system", Path("/var/lib/flatpak")), ("--user", HOME / ".local/share/flatpak")):
        try:
            p = subprocess.run(["flatpak", "uninstall", scope, "--unused"], stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=60, env={**os.environ, "LC_ALL": "C.UTF-8"})
        except (OSError, subprocess.SubprocessError):
            return None
        rows = re.findall(r"(?m)^\s*\d+\.\s+(?:\[.\]\s+)?([\w-]+(?:\.[\w-]+)+)\s+(\S+)", p.stdout)
        if not rows and "Nothing unused" not in p.stdout:
            return None
        out += [(n, b, du(*top.glob(f"runtime/{n}/*/{b}"))) for n, b in rows]
    return out


def _old_journal() -> int:
    """Bytes of the system log's closed files older than two weeks - what journalctl --vacuum-time=2weeks deletes."""
    total, cutoff = 0, time.time() - 14 * 86400
    for top in ("/var/log/journal", "/run/log/journal"):
        for f in Path(top).glob("*/*@*.journal*"):
            try:
                st = f.stat()
            except OSError:
                continue
            total += st.st_blocks * 512 if st.st_mtime < cutoff else 0
    return total


def still_right(item: CleanItem) -> Optional[CleanItem]:
    """Looked at again right before it is deleted: the list can be hours old. What is needed / installed again since
    stays. None = nothing left of it."""
    import copy
    it = copy.copy(item)
    if item.id in ("orphans", "dropped"):
        now = set(orphans()) if item.id == "orphans" else {n for n, _sz in dropped_packages()}
        it.names = [n for n in item.names if n in now]
        return it if it.names else None
    if item.id == "flatpak-leftover":
        apps = flatpak_apps()
        it.paths = [] if apps is None else [p for p in item.paths if os.path.basename(p) not in apps]
        it.names = [os.path.basename(p) for p in it.paths]
        return it if it.paths else None
    return it


def clean_needs_snapshot(items: List[CleanItem]) -> bool:
    """A system snapshot only helps with what it holds: packages and /etc. Before emptying caches it only kept the
    deleted files' room taken."""
    return any(i.id in ("orphans", "dropped") or (i.id == "backups" and i.root) for i in items)


def measure(only=None) -> List[CleanItem]:
    """What could go, and how much room each gives back. Slow-ish (sizes) - off the GTK thread. only: these ids."""
    items: List[CleanItem] = []

    def want(i):
        return only is None or i in only
    if want("pkgcache") and shutil.which("paccache"):
        k, ign = keep_versions(), _kept_back_args()
        size = _paccache_bytes([f"-dk{k}"] + ign) + _paccache_bytes(["-duk0"] + ign) + \
            du(*Path("/var/cache/pacman/pkg").glob("download-*"))
        items.append(CleanItem("pkgcache", "Old package downloads",
                               ("Earlier versions of your programs. The last one stays - to go back to." if k == 1 else
                                f"Earlier versions of your programs. The last {k} stay - to go back to."),
                               size, root=True))
    lone = orphans() if want("orphans") else []
    if lone:
        size = 0
        for m in re.finditer(r"Installed Size\s*:\s*([\d.,]+)\s*(\w+)", _run(["pacman", "-Qi"] + lone)):
            size += int(float(m.group(1).replace(",", ".")) * _UNITS.get(m.group(2), 1))
        items.append(CleanItem("orphans", f"Packages nothing needs ({len(lone)})",
                               "Left behind by removed programs or by updates.",
                               size, root=True, names=lone))
    gone = dropped_packages() if want("dropped") else []
    if gone:
        names = [n for n, _sz in gone]
        x11 = (os.environ.get("XDG_SESSION_TYPE") == "x11" and
               any(n in ("kwin-x11", "plasma-x11-session", "xorg-server") for n in names))
        who = system_name()
        items.append(CleanItem("dropped", f"Programs {who} stopped shipping ({len(gone)})",
                               f"No longer in {who}: they get no more updates. Nothing else needs them.",
                               sum(sz for _n, sz in gone), default=False, root=True, names=names,
                               warn="You are in an X11 session - keep these if you use it."
                               if x11 else "Keep the ones you still use."))
    aur = [str(p) for p in (HOME / ".cache/yay", HOME / ".cache/paru") if p.exists()]
    if aur and want("aurcache"):
        items.append(CleanItem("aurcache", "AUR build files", "Downloaded by yay / paru. Fetched again if needed.",
                               du(*aur), paths=aur))
    dev = [str(HOME / ".cache" / d) for d in DEV_CACHE if (HOME / ".cache" / d).exists()]
    dev += [str(p) for p in (HOME / ".npm/_cacache", HOME / ".cargo/registry/cache", HOME / ".gradle/caches") if p.exists()]
    if dev and want("devcache"):
        items.append(CleanItem("devcache", "Download caches of tools",
                               "pip, npm, cargo, ProtonPlus… Fetched again if needed.",
                               du(*dev), paths=dev))
    own = [str(HOME / ".cache" / d) for d in ("spotify", "ms-playwright") if (HOME / ".cache" / d).exists()]
    if own and want("owncache"):
        items.append(CleanItem("owncache", "Downloads of Spotify and Playwright",
                               "These don't come back by themselves.", du(*own), paths=own, default=False,
                               warn="Songs saved for offline listening go too."))
    browser = _browser_cache_dirs() if want("browser") else []
    if browser:
        # not ticked by default: pages load slower again until the browser has refilled it
        items.append(CleanItem("browser", "Browser caches", "Saved web pages. Logins and bookmarks stay.",
                               du(*browser), paths=browser, default=False))
    thumbs = []
    cutoff = time.time() - 30 * 86400
    for root, _d, files in os.walk(HOME / ".cache/thumbnails") if want("thumbs") else ():
        for f in files:
            p = os.path.join(root, f)
            try:
                if os.lstat(p).st_mtime < cutoff:
                    thumbs.append(p)
            except OSError:
                pass
    if thumbs:
        items.append(CleanItem("thumbs", "Old picture previews", "Made more than a month ago.",
                               du(*thumbs), paths=thumbs))
    old_log = _old_journal() if want("journal") else 0
    if old_log:
        total = journal_total()
        items.append(CleanItem("journal", "System log older than 2 weeks",
                               f"The log keeps the last two weeks (now {human(total)} in all).", old_log, root=True))
    core = du("/var/lib/systemd/coredump") if want("coredump") else 0
    if core:
        items.append(CleanItem("coredump", "Crash reports", "Memory dumps of programs that crashed.", core, root=True))
    if shutil.which("flatpak"):
        unused = flatpak_unused() if want("flatpak-unused") else []
        if unused is None or unused:
            items.append(CleanItem("flatpak-unused", "Flatpak parts no app uses",
                                   "Left behind by removed or updated apps.",
                                   -1 if unused is None else sum(sz for _n, _b, sz in unused),
                                   names=[f"{n} {b}" for n, b, _sz in unused or []]))
        apps = flatpak_apps() if want("flatpak-leftover") else None
        left = sorted(p for p in (HOME / ".var/app").glob("*")
                      if p.is_dir() and p.name not in apps and not _only_browser_bridge(p)) if apps is not None else []
        if left:
            items.append(CleanItem("flatpak-leftover", f"Data of removed Flatpak apps ({len(left)})",
                                   "Settings and files they left behind.", du(*left, frees=True), default=False,
                                   warn="May hold game saves - check the list.",
                                   names=[p.name for p in left], paths=[str(p) for p in left]))
    backups = _old_backups() if want("backups") else []
    if backups:
        items.append(CleanItem("backups", f"Old backup copies ({len(backups)})",
                               "Settings copies older than a month.",
                               du(*backups), default=False, warn="You can't get those settings back afterwards.",
                               root=any(not b.startswith(str(HOME)) for b in backups),
                               names=[os.path.basename(b) for b in backups[:12]],
                               paths=[b for b in backups if b.startswith(str(HOME))]))
    old = old_systems() if want("old-systems") else []
    if old:
        items.append(CleanItem("old-systems", f"Systems put aside by Restore ({len(old)})",
                               "The system as it was before you restored a snapshot.", -1, default=False,
                               warn="After this you can't switch back to it.", root=True, names=old))
    trash = [str(HOME / ".local/share/Trash/files"), str(HOME / ".local/share/Trash/info"),
             str(HOME / ".local/share/Trash/expunged")]
    size = du(*trash) if want("trash") else 0
    if size:
        items.append(CleanItem("trash", "Trash", "Files you deleted.", size,
                               default=False, warn="Gone for good.", paths=trash))
    return items


BACKUP_GLOBS = ("*.mentes-*", "*.plundergear-bak")
OLD_SYSTEMS = Path("/var/lib/plundergear/old-systems")


def _old_backups(days: int = 30) -> List[str]:
    """*.mentes-* (the reinstall scripts' copies) and *.plundergear-bak older than a month."""
    import fnmatch
    cutoff = time.time() - days * 86400
    out = []
    for top, depth in ((HOME / ".config", 4), (HOME / "scripts", 4), (HOME / ".local/share", 4), (Path("/etc"), 3)):
        base = len(top.parts)
        for root, dirs, files in os.walk(top, onerror=lambda e: None):
            if len(Path(root).parts) - base >= depth:
                dirs[:] = []
            for name in files + dirs:
                if any(fnmatch.fnmatch(name, g) for g in BACKUP_GLOBS):
                    p = os.path.join(root, name)
                    try:
                        if os.lstat(p).st_mtime < cutoff:
                            out.append(p)
                    except OSError:
                        pass
    return sorted(out)


def old_systems() -> List[str]:
    """Root subvolumes Restore put aside (it notes their names)."""
    try:
        return [l.strip() for l in OLD_SYSTEMS.read_text().splitlines() if l.strip()]
    except OSError:
        return []


def journal_total() -> int:
    m = re.search(r"take up ([\d.]+)\s*([KMGT]?)", _run(["journalctl", "--disk-usage"]))
    return int(float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2)]) \
        if m else 0


def free_space() -> int:
    try:
        st = os.statvfs(str(HOME))
        return st.f_bavail * st.f_frsize
    except OSError:
        return 0


def footprint(ids) -> int:
    """Bytes the picked clean-up items take now - measured before and after, the difference is what was
    freed (the journal and Flatpak runtimes by their totals, as the reinstall script did)."""
    total = 0
    for item in measure([i for i in ids if i not in ("journal", "flatpak-unused")]):
        if item.size > 0:
            total += item.size
    if "journal" in ids:
        total += journal_total()
    if "flatpak-unused" in ids:
        total += du("/var/lib/flatpak/runtime", HOME / ".local/share/flatpak/runtime")
    return total


def _rmtree(top: str):
    """A whole folder. Go's build files come write-protected (also for their owner): made writable first."""
    for root, dirs, _files in os.walk(top):
        for d in [root] + [os.path.join(root, d) for d in dirs]:
            try:
                st = os.lstat(d)
                if stat.S_ISDIR(st.st_mode) and st.st_mode & 0o700 != 0o700:
                    os.chmod(d, st.st_mode | 0o700)
            except OSError:
                pass
    shutil.rmtree(top, ignore_errors=True)


def remove_paths(paths: List[str]) -> List[str]:
    """The user-side deletions of a clean-up: only under the home folder, never through a symlink. What could not be
    deleted comes back."""
    home = os.path.realpath(HOME) + os.sep
    left = []
    for p in paths:
        real = os.path.realpath(p)
        if not real.startswith(home) or os.path.islink(p):
            continue
        if os.path.isdir(real):
            if real.endswith(("/Trash/files", "/Trash/info", "/Trash/expunged")):
                for child in os.listdir(real):       # keep the Trash folders themselves
                    c = os.path.join(real, child)
                    _rmtree(c) if os.path.isdir(c) and not os.path.islink(c) else _unlink(c)
                    left += [c] if os.path.lexists(c) else []
                continue
            _rmtree(real)
        else:
            _unlink(real)
        left += [real] if os.path.lexists(real) else []
    return left


def clean_steps(item: CleanItem) -> list:
    """Exactly what installer._clean does for it (exact.Step)."""
    from plundergear import exact
    if item.id == "pkgcache":
        return exact.action("clean-pkg-cache", str(keep_versions()))
    act = {"pkgcache": "clean-pkg-cache", "journal": "vacuum-journal", "coredump": "clean-coredumps",
           "old-systems": "clean-old-systems"}.get(item.id)
    if act:
        return exact.action(act)
    if item.id in ("orphans", "dropped"):
        return [("run", "pacman -Rns " + " ".join(item.names), [])]
    if item.id == "flatpak-unused":
        return [("run", f"flatpak uninstall {w} --unused", []) for w in ("--system", "--user")]
    out = exact.action("clean-old-backups") if item.id == "backups" and item.root else []
    return out + exact.tidy([("remove", p, []) for p in item.paths])


def _unlink(p):
    try:
        os.unlink(p)
    except OSError:
        pass


# ------------------------------------------------------------------ mirrors

@dataclass
class MirrorList:
    repo: str                 # rate-mirrors' name for it
    name: str
    path: Path
    servers: List[str]
    ranked: float             # when it was last ranked (file time)


def mirror_kind(path: Path, osid: str = "") -> Tuple[str, str]:
    """(key, shown name) of a mirror list - key "" = PlunderGear leaves it alone (shown, not ranked),
    "manjaro" = Manjaro's own pacman-mirrors ranks it."""
    osid = osid or os_id()
    base = path.name
    if base in CACHYOS_COPIES:
        return "", "CachyOS (CPU level)"
    if base == "mirrorlist":
        if "manjaro" in osid.split():
            return ("manjaro", "Manjaro") if shutil.which("pacman-mirrors") else ("", "Manjaro")
        if "artix" in osid.split():
            return "artix", "Artix"
    return MIRROR_KINDS.get(base, ("", base.replace("-mirrorlist", "").replace("mirrorlist", "").strip("-") or base))


def mirror_lists(all_lists: bool = False) -> List[MirrorList]:
    """The mirror lists this system's pacman uses (and PlunderGear can rank; all_lists: also the others)."""
    out = []
    osid = os_id()
    seen = set()
    for path in pacman_includes():
        repo, name = mirror_kind(path, osid)
        if path.name in CACHYOS_COPIES or (not repo and not all_lists) or (repo and repo in seen):
            continue
        seen.add(repo)
        try:
            text = path.read_text(errors="replace")
            ranked = path.stat().st_mtime
        except OSError:
            continue
        servers = [line.split("=", 1)[1].strip() for line in text.splitlines()
                   if line.strip().startswith("Server") and "=" in line]
        out.append(MirrorList(repo, name, path, servers, ranked))
    return out


def home_country() -> str:
    """Where to start measuring: the country of the system's time zone (no web lookup)."""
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


def mirror_steps(lists: List[MirrorList], need_tool: bool) -> list:
    """Exactly what installer._mirrors does (exact.Step)."""
    out = [("run", "pacman -S --needed rate-mirrors", [])] if need_tool else []
    for m in lists:
        if m.repo == "manjaro":
            out.append(("run", "pacman-mirrors --fasttrack 10", []))
            continue
        out += [("run", f"rate-mirrors --protocol https --entry-country {home_country()} {m.repo}", []),
                ("copy", f"{m.path}-backup-<time>", []), ("write", str(m.path), [])]
    return out


def installed(name: str) -> bool:
    return subprocess.run(["pacman", "-Q", name], capture_output=True).returncode == 0


def mirror_file(repo: str) -> Path:
    """Where the user side leaves a ranked list for the root side to put in place."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(run) / f"plundergear-mirrorlist-{repo}"


# ------------------------------------------------------------------ snapshots

@dataclass
class Snapshot:
    number: int
    date: str
    description: str
    kind: str                 # single / pre / post
    userdata: str = ""
    pre: int = 0              # a post snapshot: its pre's number (snap-pac takes the pair around a pacman run)
    parts: Dict[str, int] = field(default_factory=dict)   # taken together with it: {config: its number there}


@dataclass
class SnapState:
    fs: str                   # btrfs / ext4 / ...
    bootloader: str           # GRUB / systemd-boot / Limine / ...
    snapper: bool             # the package
    config: bool              # /etc/snapper/configs/root
    snap_pac: bool            # snapshots before / after every pacman run
    grub_btrfs: bool          # snapshots in the boot menu
    timeshift: bool
    snapshots: List[Snapshot] = field(default_factory=list)
    readable: bool = True     # the list could be read (ALLOW_USERS set)
    allowed: bool = True      # this user is in the root config's ALLOW_USERS / ALLOW_GROUPS (CachyOS ships it empty)
    booted: int = 0           # started from this snapshot (boot menu), 0 = the normal system
    parts: List[Tuple[str, str]] = field(default_factory=list)   # more places in the snapshots: (config, folder)
    can_add: List[str] = field(default_factory=list)              # Btrfs places that could be added
    autosnap: Optional[bool] = None   # timeshift-autosnap's hook works here - read with the rest, off the window's
                                      # thread (2 s for two file checks in a busy cold VM, 12-09)

    @property
    def on(self) -> bool:
        return self.config

    @property
    def timeshift_auto(self) -> bool:
        """Timeshift snapshots every update by itself: timeshift-autosnap's pacman hook (Manjaro ships it) on
        Btrfs - on other filesystems it skips by default (skipRsyncAutosnap=true)."""
        if self.autosnap is None:
            self.autosnap = timeshift_autosnap() and (self.fs == "btrfs" or not _autosnap_skips_rsync())
        return self.timeshift and self.autosnap


AUTOSNAP_HOOKS = ("/usr/share/libalpm/hooks/00-timeshift-autosnap.hook",
                  "/usr/share/libalpm/hooks/timeshift-autosnap.hook")


def timeshift_autosnap() -> bool:
    return any(os.path.exists(p) for p in AUTOSNAP_HOOKS)


def timeshift_configured() -> bool:
    """Timeshift's first-run wizard was done: a backup disk is chosen."""
    try:
        with open("/etc/timeshift/timeshift.json") as f:
            return bool(json.load(f).get("backup_device_uuid"))
    except (OSError, ValueError):
        return False


def _autosnap_skips_rsync() -> bool:
    try:
        for line in open("/etc/timeshift-autosnap.conf"):
            if line.strip().startswith("skipRsyncAutosnap="):
                return line.split("=", 1)[1].strip().lower() != "false"
    except OSError:
        pass
    return True


def _only_browser_bridge(d: Path) -> bool:
    """Plasma's browser integration writes its bridge into ~/.var/app/<browser> for every Flatpak browser it
    knows (Firefox, Chrome, Edge, LibreWolf ...) whether or not that browser is installed - such a folder
    holds nothing else, it isn't left over from a removed app (and Plasma would write it again)."""
    try:
        files = [f for f in d.rglob("*") if not f.is_dir()]
    except OSError:
        return False
    return bool(files) and all("plasma-browser-integration" in f.name or "plasma.browser_integration" in f.name
                               for f in files)


def root_fs() -> str:
    return os.environ.get("PLUNDERGEAR_FAKE_FS") or _run(["findmnt", "-no", "FSTYPE", "/"]).strip()


def snap_state() -> SnapState:
    from plundergear import sysinfo
    from plundergear.cargo_index import load_pacman_installed
    inst = load_pacman_installed()
    boot = sysinfo._bootloader()
    # snapshots in the boot menu: grub-btrfs with GRUB, limine-snapper-sync with Limine (CachyOS' default)
    menu = ("grub-btrfs" in inst) if boot == "GRUB" else ("limine-snapper-sync" in inst) if boot == "Limine" else False
    st = SnapState(root_fs(), boot, "snapper" in inst, Path("/etc/snapper/configs/root").exists(),
                   "snap-pac" in inst, menu, "timeshift" in inst)
    st.allowed = snapper_allowed()
    _ = st.timeshift_auto                               # worked out here, in the loading thread
    try:
        m = re.search(r"/\.snapshots/(\d+)/snapshot", open("/proc/cmdline").read())
        st.booted = int(m.group(1)) if m else 0
    except OSError:
        pass
    if os.environ.get("PLUNDERGEAR_FAKE_SNAPPER"):        # dev aid: show the set-up side
        st.snapper = st.config = st.snap_pac = st.grub_btrfs = True
        st.booted = int(os.environ.get("PLUNDERGEAR_FAKE_SNAPPER")) if os.environ["PLUNDERGEAR_FAKE_SNAPPER"] != "1" else 0
        st.snapshots = [Snapshot(1, "2026-11-20 18:02", "PlunderGear: first snapshot", "single"),
                        Snapshot(2, "2026-11-23 09:28", "pacman -Syu", "pre"),
                        Snapshot(3, "2026-11-23 09:31", "mesa vulkan-radeon", "post", "", 2),
                        Snapshot(4, "2026-11-23 15:40", "Before cleaning up", "single")] + [
            Snapshot(5 + i, f"2026-11-{24 + i // 4:02d} 1{i % 10}:00", "pacman -Syu" if i % 2 == 0 else "mesa linux",
                     "pre" if i % 2 == 0 else "post", "", 0 if i % 2 == 0 else 4 + i) for i in range(14)]
        return st
    if st.config:
        from plundergear import root_helper
        confs = root_helper.snapper_configs()
        st.parts = sorted(((n, sub) for n, sub in confs.items() if n != "root"), key=lambda x: (x[1] != "/home", x[1]))
        st.can_add = sorted((p for p in root_helper.btrfs_parts() if p not in confs.values()),
                            key=lambda p: (p != "/home", p))
        linked: Dict[str, Dict[str, int]] = {}          # set id -> {config: number}
        for name, _sub in st.parts:
            try:
                rows = json.loads(_run(["snapper", "--jsonout", "-c", name, "list"], timeout=30)).get(name, [])
            except ValueError:
                rows = []
            for r in rows:
                sid = _set_id(r.get("userdata"))
                if sid and int(r.get("number", 0)):
                    linked.setdefault(sid, {})[name] = int(r["number"])
        out = _run(["snapper", "--jsonout", "-c", "root", "list"], timeout=30)
        try:
            rows = json.loads(out).get("root", [])
        except ValueError:
            rows, st.readable = [], False
        for r in rows:
            if int(r.get("number", 0)) == 0:
                continue          # "current"
            st.snapshots.append(Snapshot(int(r["number"]), (r.get("date") or "")[:16], r.get("description") or "",
                                         r.get("type") or "single", str(r.get("userdata") or ""),
                                         int(r.get("pre-number") or 0),
                                         dict(linked.get(_set_id(r.get("userdata")), {}))))
    return st


SET_KEY = "plundergear"        # userdata plundergear=<id>: the snapshots of one moment in every part


def _set_id(userdata) -> str:
    if isinstance(userdata, dict):
        return str(userdata.get(SET_KEY) or "")
    m = re.search(SET_KEY + r"=([\w.-]+)", str(userdata or ""))
    return m.group(1) if m else ""


def part_label(path: str) -> str:
    return "Home folder" if path == "/home" else path


def part_folder(st: "SnapState", name: str, number: int) -> str:
    """Where the files of a part's snapshot can be looked at (Snapper lets the user read it)."""
    sub = dict(st.parts).get(name, "")
    if not sub:
        return ""
    base = os.path.join(sub, ".snapshots", str(number), "snapshot")
    if sub == "/home":
        own = os.path.join(base, HOME.name)
        if os.path.isdir(own):
            return own
    return base


@dataclass
class SnapRow:
    """One line of the list: a single snapshot, or a pacman run's before + after pair as one."""
    first: Snapshot                # the one Restore goes back to (a pair: the 'before')
    after: Optional[Snapshot] = None
    packages: bool = False

    @property
    def numbers(self) -> List[int]:
        return [self.first.number] + ([self.after.number] if self.after else [])


def snap_rows(snaps: List[Snapshot]) -> List[SnapRow]:
    """Newest first; snap-pac's pre/post of one pacman run joined into one 'package change' line."""
    by_pre = {s.pre: s for s in snaps if s.kind == "post" and s.pre}
    used = set()
    rows: List[SnapRow] = []
    for s in snaps:
        if s.number in used:
            continue
        if s.kind == "pre":
            post = by_pre.get(s.number)
            if post:
                used.add(post.number)
            rows.append(SnapRow(s, post, True))
        elif s.kind == "post":
            rows.append(SnapRow(s, None, True))          # its 'before' is gone already
        else:
            rows.append(SnapRow(s))
    return sorted(rows, key=lambda r: -max(r.numbers))


# --- automatic snapshots (user settings, ~/.config/plundergear/settings.json) ----------------------
SNAP_KEEP_DEFAULT = 50


def _snap_keep() -> int:
    """What Snapper itself goes by (NUMBER_LIMIT, "50" or "2-10"): the distro or the user may have set another number
    than PlunderGear remembers. 0 = can't tell."""
    from plundergear import root_helper
    m = re.fullmatch(r"(?:\d+-)?(\d+)", root_helper._snapper_value("root", "NUMBER_LIMIT").strip())
    return int(m.group(1)) if m else 0


def snap_settings() -> Dict:
    from plundergear import settings
    return {"keep": _snap_keep() or int(settings.get("snap_keep", SNAP_KEEP_DEFAULT) or SNAP_KEEP_DEFAULT),
            "before_update": bool(settings.get("snap_before_update", True)),
            "before_clean": bool(settings.get("snap_before_clean", True)),
            "after_update": bool(settings.get("snap_after_update", False))}


def part_configs() -> List[str]:
    """The Snapper configs besides the system's (the places the user ticked: /home...)."""
    from plundergear import root_helper
    return [n for n in root_helper.snapper_configs() if n != "root"]


def take_snapshot(description: str, parts: bool = True) -> Tuple[bool, str]:
    """A snapshot of the system as the user (Snapper's ALLOW_USERS) - with `parts` also of every ticked place
    (/home...), all marked as one moment. They count toward the kept number, so the oldest go first."""
    sid = time.strftime("%Y%m%d%H%M%S") + f"-{os.getpid() % 1000}"
    errs = []
    for conf in ["root"] + (part_configs() if parts else []):
        try:
            p = subprocess.run(["snapper", "-c", conf, "create", "-d", description, "--cleanup-algorithm", "number",
                                "--userdata", f"{SET_KEY}={sid}"], capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as e:
            errs.append(str(e))
            continue
        if p.returncode != 0:
            errs.append(f"{conf}: {(p.stderr or p.stdout).strip()}")
    _tell_windows()
    return not errs, "; ".join(errs)


def _tell_windows():
    """An open PlunderGear window reads its Snapshots list again (Deck's card too) - whichever process took it:
    the window, the panel's Update / Snapshot button, a notification's action (bug 12-09: an update from the
    panel took its snapshot, but the open window's Deck card still showed the one before and turned yellow)."""
    from plundergear import tray_update
    try:
        tray_update.RUN.mkdir(parents=True, exist_ok=True)
        (tray_update.RUN / "snapshots").touch()
    except OSError:
        pass


def number_markers() -> bool:
    """An empty folder above the newest snapshot (Snapper keeps it so a number is never reused): the next one
    would not go on from the newest left. Readable as the user (Snapper's ACL)."""
    from plundergear import root_helper
    for name, sub in root_helper.snapper_configs().items():
        base = os.path.join(sub, ".snapshots")
        out = _run(["snapper", "--csvout", "-c", name, "list", "--columns", "number"]).split()
        top = max([int(x) for x in out if x.isdigit()] or [0])
        try:
            if any(d.isdigit() and int(d) > top for d in os.listdir(base)):
                return True
        except OSError:
            continue
    return False


def delete_snapshots(rows: List[Tuple[int, Dict[str, int]]]) -> Tuple[bool, str]:
    """System snapshots and the parts taken with them."""
    nums = [str(n) for n, _p in rows]
    by_conf: Dict[str, List[str]] = {}
    for _n, parts in rows:
        for conf, num in parts.items():
            by_conf.setdefault(conf, []).append(str(num))
    errs = []
    for conf, ns in [("root", nums)] + list(by_conf.items()):
        if not ns:
            continue
        try:
            p = subprocess.run(["snapper", "-c", conf, "delete"] + ns, capture_output=True, text=True, timeout=600)
            if p.returncode != 0:
                errs.append((p.stderr or p.stdout).strip())
        except (OSError, subprocess.SubprocessError) as e:
            errs.append(str(e))
    return not errs, "; ".join(errs)


def snapshot_before(what: str) -> Optional[Tuple[bool, str]]:
    """'update' / 'clean': a snapshot first when snapshots are on and the user wants one. None = not asked."""
    if not Path("/etc/snapper/configs/root").exists():
        return None
    if not snap_settings().get("before_" + what, True):
        return None
    desc = "Before updates" if what == "update" else "Before cleaning up"
    if _same_as_last(desc):
        return True, "the one from a few minutes ago still fits"
    return take_snapshot(desc, parts=what == "clean")      # updates change only the system; a clean-up the home too


def snapshot_after_update() -> Optional[Tuple[bool, str]]:
    """'After updates' once the whole update (Arch, AUR, Flatpak) got through - when the user wants one."""
    if not Path("/etc/snapper/configs/root").exists() or not snap_settings().get("after_update"):
        return None
    return take_snapshot("After updates", parts=False)


def _same_as_last(desc: str, minutes: int = 20) -> bool:
    """The newest snapshot is ours with the same name, taken minutes ago (a retry after a refused update):
    nothing changed since, another one would only fill the list."""
    out = _run(["snapper", "-c", "root", "--csvout", "list", "--columns", "number,date,description"])
    rows = [l.split(",", 2) for l in out.splitlines()[1:] if l.count(",") >= 2]
    rows = [r for r in rows if r[0].strip() not in ("", "0")]
    if not rows:
        return False
    num, date, d = rows[-1]
    if d.strip() != desc:
        return False
    try:
        when = time.mktime(time.strptime(date.strip()[:19], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return False
    return time.time() - when < minutes * 60


def snapper_allowed(conf: str = "root") -> bool:
    """May this user list / take snapshots without root? (ALLOW_USERS / ALLOW_GROUPS of the config;
    the config files are world-readable; root itself is always allowed)."""
    if os.getuid() == 0:
        return True
    try:
        text = open(f"/etc/snapper/configs/{conf}").read()
    except OSError:
        return True              # no config (yet) or can't tell - the setup sets it
    vals = {}
    for line in text.splitlines():
        m = re.match(r'\s*(ALLOW_USERS|ALLOW_GROUPS)\s*=\s*"?([^"]*)"?', line)
        if m:
            vals[m.group(1)] = m.group(2).split()
    import grp
    import pwd
    me = pwd.getpwuid(os.getuid()).pw_name
    if me in vals.get("ALLOW_USERS", []):
        return True
    mine = {g.gr_name for g in grp.getgrall() if me in g.gr_mem}
    try:
        mine.add(grp.getgrgid(os.getgid()).gr_name)
    except KeyError:
        pass
    return bool(mine & set(vals.get("ALLOW_GROUPS", [])))


def boot_menu_package(bootloader: str) -> str:
    """The package that puts snapshots into this boot menu - "" when there is none for it (or no repo has it)."""
    name = {"GRUB": "grub-btrfs", "Limine": "limine-snapper-sync"}.get(bootloader, "")
    if not name:
        return ""
    if name == "grub-btrfs":
        return name                                     # in Arch's extra
    p = subprocess.run(["pacman", "-Si", name], capture_output=True)   # limine-snapper-sync: CachyOS repo / AUR
    return name if p.returncode == 0 else ""


def snap_packages(st: SnapState) -> List[str]:
    """What snapshots on this system need: snapper + snap-pac, and the boot menu entries (GRUB / Limine)."""
    pkgs = ["snapper", "snap-pac"]
    menu = boot_menu_package(st.bootloader)
    if menu == "grub-btrfs":
        pkgs += ["grub-btrfs", "inotify-tools"]
    elif menu:
        pkgs.append(menu)
    return pkgs


# ------------------------------------------------------------------ health

@dataclass
class FailedUnit:
    name: str
    description: str
    user: bool                 # a --user unit (restarted without the password)


TIGHT = 50 * 1024 ** 3


@dataclass
class DiskUse:
    target: str
    size: int
    used: int
    avail: int

    @property
    def percent(self) -> int:
        return int(100 * self.used / self.size) if self.size else 0

    @property
    def tight(self) -> bool:
        """Nearly full - a 4 TB drive at 91% still has 360 GB: that is no trouble."""
        return self.percent >= 90 and self.avail < TIGHT


@dataclass
class Firmware:
    device: str
    have: str
    new: str
    summary: str
    id: str = ""
    plugin: str = ""
    needed: bool = True          # False: a Secure Boot key list while Secure Boot is off - changes nothing
    description: str = ""


def failed_units() -> List[FailedUnit]:
    """Failed units that still exist (a removed or masked one has nothing to start again - left out)."""
    from plundergear import firstaid_root as FR
    FR.forget_gone_user_units()
    out = []
    for user in (False, True):
        for parts in FR.failed_list(user=user):
            if parts[0].endswith((".service", ".timer", ".socket", ".mount")):
                out.append(FailedUnit(parts[0], parts[4] if len(parts) > 4 else "", user))
    if os.environ.get("PLUNDERGEAR_FAKE_HEALTH"):          # dev aid
        out.append(FailedUnit("bluetooth-autoconnect.service", "Bluetooth autoconnect", False))
    return out


def unit_log(u: FailedUnit, lines: int = 40) -> str:
    return _run(["journalctl"] + (["--user"] if u.user else []) + ["-u", u.name, "-n", str(lines), "--no-pager",
                                                                   "-o", "short"]).strip()


def disks() -> List[DiskUse]:
    """Real file systems, one row per drive (Btrfs subvolumes share the space - shown once)."""
    out, seen = [], set()
    text = _run(["df", "-B1", "--output=source,fstype,size,used,avail,target", "-x", "tmpfs", "-x", "devtmpfs",
                 "-x", "efivarfs", "-x", "overlay", "-x", "squashfs"])
    for line in text.splitlines()[1:]:
        p = line.split(None, 5)
        if len(p) < 6 or not p[0].startswith("/dev/") or p[0] in seen or p[1].startswith("fuse"):
            continue
        seen.add(p[0])
        out.append(DiskUse(p[5], int(p[2]), int(p[3]), int(p[4])))
    if os.environ.get("PLUNDERGEAR_FAKE_HEALTH"):
        out.append(DiskUse("/mnt/full", 500 * 1024 ** 3, 478 * 1024 ** 3, 22 * 1024 ** 3))
    return out


SECURE_BOOT_PLUGINS = ("uefi_kek", "uefi_db", "uefi_dbx", "uefi_pk")


def secure_boot() -> Optional[bool]:
    """Whether UEFI Secure Boot is on (None: can't tell / not UEFI)."""
    for f in Path("/sys/firmware/efi/efivars").glob("SecureBoot-*"):
        try:
            return f.read_bytes()[-1] == 1
        except OSError:
            return None
    return None


def firmware() -> Optional[List[Firmware]]:
    """Firmware updates fwupd offers (None = fwupd isn't installed). Network - off the GTK thread."""
    if not shutil.which("fwupdmgr"):
        return None
    _run(["fwupdmgr", "refresh"], timeout=90)        # new metadata when it's old; a no-op otherwise
    out = []
    try:
        data = json.loads(_run(["fwupdmgr", "get-updates", "--json"], timeout=90) or "{}")
    except ValueError:
        data = {}
    sb = secure_boot()
    for d in data.get("Devices", []):
        rel = (d.get("Releases") or [{}])[0]
        plugin = d.get("Plugin") or ""
        out.append(Firmware(d.get("Name") or "Device", d.get("Version") or "", rel.get("Version") or "",
                            html.unescape(rel.get("Summary") or ""), d.get("DeviceId") or "", plugin,
                            not (plugin in SECURE_BOOT_PLUGINS and sb is False),
                            html.unescape(re.sub(r"<[^>]+>", " ", rel.get("Description") or "")).strip()))
    if os.environ.get("PLUNDERGEAR_FAKE_HEALTH"):
        out.append(Firmware("SSD 970 EVO Plus 500GB", "2B2QEXM7", "4B2QEXM7", "Firmware for the Samsung 970 EVO Plus"))
    return out


def config_diff(path: str) -> str:
    """The changes between the file in use and its .pacnew / .pacsave, as unified diff lines."""
    import difflib
    orig = path.rsplit(".", 1)[0]
    try:
        a = open(orig, errors="replace").read().splitlines()
        b = open(path, errors="replace").read().splitlines()
    except OSError as e:
        return f"Can't read it without the password ({e.strerror})."
    new_name = "the new default" if path.endswith(".pacnew") else "the old one (.pacsave)"
    diff = list(difflib.unified_diff(a, b, "yours", new_name, lineterm="", n=2))
    return "\n".join(diff) if diff else "The two are the same."


# --- what exactly a clean-up card holds (shown when it is opened; some can be picked one by one) ----
def _pkg_sizes(names: List[str]) -> Dict[str, int]:
    out = {}
    for block in _run(["pacman", "-Qi"] + names).split("\n\n"):
        n = re.search(r"^Name\s*:\s*(\S+)", block, re.M)
        m = re.search(r"Installed Size\s*:\s*([\d.,]+)\s*(\w+)", block)
        if n:
            out[n.group(1)] = int(float(m.group(1).replace(",", ".")) * _UNITS.get(m.group(2), 1)) if m else 0
    return out


def _subdirs(paths: List[str], label_of=None) -> List[dict]:
    parts = []
    for top in paths:
        try:
            kids = sorted(os.scandir(top), key=lambda d: d.name.lower())
        except OSError:
            continue
        for d in kids:
            if d.is_symlink():
                continue
            parts.append({"key": d.path, "label": label_of(top, d.name) if label_of else d.name,
                          "size": du(d.path, frees=True), "paths": [d.path], "names": []})
    return parts


def clean_parts(item: CleanItem):
    """(parts, pickable): parts = [{key, label, size, paths, names}] biggest first. pickable = each can be
    left out; else they only show what the one step (a root action, paccache...) takes with it."""
    i = item.id
    if i in ("orphans", "dropped"):
        sizes = _pkg_sizes(item.names)
        parts = [{"key": n, "label": n, "size": sizes.get(n, 0), "paths": [], "names": [n]} for n in item.names]
        return sorted(parts, key=lambda p: -p["size"]), True
    if i == "flatpak-unused":
        sizes = {f"{n} {b}": sz for n, b, sz in flatpak_unused() or []}
        return sorted(({"key": n, "label": n, "size": sizes.get(n, 0), "paths": [], "names": []} for n in item.names),
                      key=lambda p: -p["size"]), False
    if i in ("aurcache", "devcache", "owncache"):
        return sorted(_subdirs(item.paths, lambda top, n: f"{os.path.basename(top)}: {n}" if i != "aurcache"
                               else n), key=lambda p: -p["size"]), True
    if i == "browser":
        parts = []
        for p in item.paths:
            rel = os.path.relpath(p, HOME / ".cache")
            parts.append({"key": p, "label": rel, "size": du(p), "paths": [p], "names": []})
        return sorted(parts, key=lambda p: -p["size"]), True
    if i == "thumbs":
        groups: Dict[str, List[str]] = {}
        for p in item.paths:
            groups.setdefault(os.path.basename(os.path.dirname(p)), []).append(p)
        parts = [{"key": g, "label": f"{g} previews ({len(ps)})", "size": du(*ps), "paths": ps, "names": []}
                 for g, ps in groups.items()]
        return sorted(parts, key=lambda p: -p["size"]), True
    if i == "flatpak-leftover":
        parts = [{"key": p, "label": os.path.basename(p), "size": du(p, frees=True), "paths": [p],
                  "names": [os.path.basename(p)]} for p in item.paths]
        return sorted(parts, key=lambda p: -p["size"]), True
    if i == "backups":
        parts = [{"key": p, "label": p.replace(str(HOME), "~"), "size": du(p), "paths": [p], "names": []}
                 for p in item.paths]
        return sorted(parts, key=lambda p: -p["size"]), not item.root
    if i == "pkgcache":
        files = []
        ign = _kept_back_args()
        for line in _run(["paccache", f"-dk{keep_versions()}", "-v"] + ign, timeout=120).splitlines() + \
                _run(["paccache", "-duk0", "-v"] + ign, timeout=120).splitlines():
            line = line.strip()
            # paccache -v names the files without their folder (older ones printed the whole path)
            if ".pkg.tar" in line and not line.startswith("==>") and not line.endswith(".sig"):
                files.append(line if line.startswith("/") else os.path.join("/var/cache/pacman/pkg", line))
        parts = [{"key": f, "label": os.path.basename(f).split(".pkg.tar")[0], "size": du(f), "paths": [],
                  "names": []} for f in sorted(set(files))]
        return sorted(parts, key=lambda p: -p["size"]), False
    if i == "coredump":
        parts = []
        try:
            for d in os.scandir("/var/lib/systemd/coredump"):
                parts.append({"key": d.path, "label": d.name.split(".")[1] if d.name.count(".") > 1 else d.name,
                              "size": d.stat().st_size, "paths": [], "names": []})
        except OSError:
            pass
        return sorted(parts, key=lambda p: -p["size"]), False
    if i == "trash":
        parts = _subdirs([str(HOME / ".local/share/Trash/files")])
        return sorted(parts, key=lambda p: -p["size"]), False
    if i == "old-systems":
        return [{"key": n, "label": n, "size": 0, "paths": [], "names": []} for n in item.names], False
    return [], False


def narrowed(item: CleanItem, parts: List[dict], off: set) -> Optional[CleanItem]:
    """The item with only the parts left ticked (None = nothing left)."""
    keep = [p for p in parts if p["key"] not in off]
    if not keep:
        return None
    if len(keep) == len(parts):
        return item
    import copy
    it = copy.copy(item)
    it.names = [n for p in keep for n in p["names"]]
    it.paths = [x for p in keep for x in p["paths"]]
    it.size = sum(p["size"] for p in keep)
    return it
