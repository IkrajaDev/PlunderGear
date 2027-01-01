# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Cargo's search index: every program from pacman, Flathub and the AUR as one list.

Local and fast: the pacman sync databases, Arch's AppStream data (archlinux-appstream-data)
and Flathub's AppStream file are read straight from disk. Only the AUR is asked online.
One program = one Entry, even if it can come from several sources.
"""

import difflib
import gzip
import functools
import json
import os
import pickle
import re
import shutil
import subprocess
import threading
import tarfile
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from urllib.parse import urlparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from plundergear import catalog

PACMAN_SYNC = Path("/var/lib/pacman/sync")
PACMAN_LOCAL = Path("/var/lib/pacman/local")
# PLUNDERGEAR_SWCATALOG: test with an unpacked archlinux-appstream-data without installing it
ARCH_SWCATALOG = Path(os.environ.get("PLUNDERGEAR_SWCATALOG") or "/usr/share/swcatalog")
FLATHUB_APPSTREAM = Path("/var/lib/flatpak/appstream/flathub/x86_64/active")
AUR_RPC = "https://aur.archlinux.org/rpc/v5"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

# what Install takes when there's a choice (user 11-23): Arch first, then the AUR, Flathub last
KIND_ORDER = {"pacman": 0, "aur": 1, "flatpak": 2, "github": 3}


def has_aur_helper() -> bool:
    if os.environ.get("PLUNDERGEAR_NO_HELPER"):     # dev aid: act as if neither is installed
        return False
    return any(shutil.which(h) for h in ("paru", "yay"))


def source_rank(s) -> int:
    """KIND_ORDER, where the AUR's place is for ready-made packages: one that is compiled on this machine comes
    after Flathub (user 12-07), and so does every AUR package without yay / paru (a helper would have to be
    installed first). A program only in the AUR still gets it."""
    if s.kind == "aur" and not has_aur_helper():
        return 5
    if s.kind == "aur" and not catalog.aur_prebuilt(s.name):
        return 4
    return KIND_ORDER.get(s.kind, 9)


@dataclass
class SourceRef:
    kind: str            # pacman / flatpak / aur
    name: str            # package name / Flathub app id
    version: str = ""
    repo: str = ""       # core / extra / multilib / endeavouros ... ; "aur"; "flathub"
    size: int = 0        # installed size in bytes (pacman only)
    installed: bool = False
    votes: int = 0       # AUR
    popularity: float = 0.0
    out_of_date: bool = False
    last_modified: int = 0


@dataclass
class Entry:
    key: str
    name: str
    summary: str = ""
    description: str = ""
    icon: str = ""                  # file path, or "" -> stock icon name in icon_name
    icon_name: str = ""
    categories: List[str] = field(default_factory=list)
    developer: str = ""
    homepage: str = ""
    keywords: str = ""              # extra lower-case text to match
    screenshots: List[str] = field(default_factory=list)   # picture URLs (~750 px wide)
    desktop_ids: List[str] = field(default_factory=list)   # launchers, for "Open"
    sources: List[SourceRef] = field(default_factory=list)
    pick: Optional[catalog.Pick] = None
    repo_builds: List[str] = field(default_factory=list)   # repo packages of a pick's AUR program (CachyOS...)
    is_app: bool = True
    popularity: float = 0.0         # 0..1, see popularity.py
    every: Optional[List[SourceRef]] = None    # all its sources while Programs > Sources hides some (else None)
    hidden: bool = False            # only in sources the user doesn't want to see: not listed in Programs

    @property
    def installed(self) -> Optional[SourceRef]:
        return next((s for s in self.sources if s.installed), None)

    def best_source(self) -> Optional[SourceRef]:
        # only the sources we checked for a pick (VS Code: Arch's "code" is another program)
        cands = [s for s in self.sources if self.pick and ((s.kind, s.name) in self.pick.sources or
                                                          (s.kind == "pacman" and s.name in self.repo_builds))] \
            or self.sources
        return min(cands, key=source_rank, default=None)

    def add_source(self, ref: SourceRef):
        for s in self.sources:
            if s.kind == ref.kind and s.name == ref.name:
                return
        self.sources.append(ref)
        self.sources.sort(key=lambda s: KIND_ORDER.get(s.kind, 9))


# ---------------------------------------------------------------- pacman

def _read_desc(text: str) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    key = None
    for line in text.splitlines():
        if line.startswith("%") and line.endswith("%"):
            key = line[1:-1]
            out[key] = []
        elif line and key:
            out[key].append(line)
    return out


_ARCH_REPO = re.compile(r"(core|extra|multilib|community)(-testing|-staging)?|testing|(kde|gnome)-unstable")


@functools.lru_cache(maxsize=None)
def repo_owner(repo: str) -> str:
    """Who makes the packages of a repository: "Arch", "CachyOS", "EndeavourOS", "Chaotic-AUR" ... - one nobody
    here knows (the user added it): its own name."""
    r = repo.lower()
    if r.startswith("cachyos"):
        return "CachyOS"
    if r.startswith("endeavouros"):
        return "EndeavourOS"
    if r.startswith("chaotic"):
        return "Chaotic-AUR"
    if r.startswith("garuda"):
        return "Garuda"
    if r in ("system", "world", "galaxy", "lib32", "gremlins", "goblins") or r.startswith("artix"):
        return "Artix"
    # user 12-09: every Arch-based system with a repository of its own (names as their pacman.conf writes them)
    for start, who in (("blackarch", "BlackArch"), ("rebornos", "RebornOS"), ("xerolinux", "XeroLinux"),
                       ("archcraft", "Archcraft"), ("mabox", "Mabox"), ("biglinux", "BigLinux"),
                       ("athena", "Athena OS"), ("arcolinux", "ArcoLinux"), ("jupiter", "SteamOS"),
                       ("holo", "SteamOS"), ("alarm", "Arch Linux ARM")):
        if r.startswith(start):
            return who
    if r in ("libre", "libre-testing", "nonprism", "pcr", "pcr-testing", "kernels"):
        return "Parabola"
    try:
        osr = open("/etc/os-release").read().lower()
    except OSError:
        osr = ""
    if "id=steamos" in osr and r.endswith("-main"):      # SteamOS: Valve's own builds of core-main, extra-main...
        return "SteamOS"
    if "manjaro" in osr and r in ("core", "extra", "multilib"):
        return "Manjaro"
    return "Arch" if not r or _ARCH_REPO.fullmatch(r) else repo


_REPOS: Dict[str, object] = {"key": None, "list": []}
_REPOS_LOCK = threading.Lock()


def _conf_key():
    """pacman.conf and its included files as they are now (a source added / removed changes it)."""
    import os
    key = []
    for path in ("/etc/pacman.conf", "/etc/pacman.d"):
        try:
            st = os.stat(path)
            key.append((st.st_mtime_ns, st.st_size))
        except OSError:
            key.append(None)
    return tuple(key)


def repo_list() -> List[str]:
    """The switched-on repositories - asked once per pacman.conf (pacman-conf took 1.1 s in a cold VM, on the
    window's thread when Fix it > Services opened - test 12-09)."""
    with _REPOS_LOCK:                    # the start's warm-up may be asking right now: its answer, not a 2nd run
        key = _conf_key()
        if _REPOS["key"] == key:
            return list(_REPOS["list"])
        try:
            out = subprocess.run(["pacman-conf", "--repo-list"], capture_output=True, text=True,
                                 timeout=10).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return []
        _REPOS.update(key=key, list=out)
        return list(out)


def _sync_dbs() -> List[Path]:
    """The switched-on repositories' databases in pacman.conf's order (the first one with a package is the
    one pacman installs from - CachyOS' znver4/v3 repos before Arch's). A left-over .db of a repository that
    was switched off is skipped: pacman would say "target not found" for its packages."""
    repos = repo_list()
    if not repos:
        return sorted(PACMAN_SYNC.glob("*.db"))
    return [PACMAN_SYNC / f"{r}.db" for r in repos if (PACMAN_SYNC / f"{r}.db").exists()]


def load_pacman_sync() -> Dict[str, SourceRef]:
    """name -> SourceRef for every package in the enabled sync databases."""
    pkgs: Dict[str, SourceRef] = {}
    descs: Dict[str, str] = {}
    urls: Dict[str, str] = {}
    for db in _sync_dbs():
        repo = db.stem
        try:
            with tarfile.open(db) as tar:
                for m in tar:
                    if not m.name.endswith("/desc"):
                        continue
                    f = tar.extractfile(m)
                    if f is None:
                        continue
                    d = _read_desc(f.read().decode("utf-8", "replace"))
                    name = (d.get("NAME") or [""])[0]
                    if not name or name in pkgs:
                        continue
                    pkgs[name] = SourceRef("pacman", name, (d.get("VERSION") or [""])[0], repo,
                                           int((d.get("ISIZE") or ["0"])[0] or 0))
                    descs[name] = (d.get("DESC") or [""])[0]
                    urls[name] = (d.get("URL") or [""])[0]
        except (OSError, tarfile.TarError, EOFError, zlib.error):       # cut short: the other repositories still show
            continue
    load_pacman_sync.descs = descs  # type: ignore[attr-defined]
    load_pacman_sync.urls = urls    # type: ignore[attr-defined]
    return pkgs


def load_pacman_installed() -> Dict[str, str]:
    """name -> version of installed packages."""
    out: Dict[str, str] = {}
    try:
        for d in PACMAN_LOCAL.iterdir():
            m = re.match(r"(.+)-([^-]+-[^-]+)$", d.name)
            if m:
                out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- AppStream

def _text(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def _untranslated(comp, tag):
    for el in comp.findall(tag):
        if el.get(XML_LANG) is None:
            return el
    return None


def _description(comp) -> str:
    el = _untranslated(comp, "description")
    if el is None:
        return ""
    parts = []
    for child in el:
        if child.tag == "p":
            parts.append(_text(child))
        elif child.tag in ("ul", "ol"):
            parts.extend("• " + _text(li) for li in child if li.tag == "li")
    return "\n".join(p for p in parts if p)


def _screenshots(comp, limit: int = 5) -> List[str]:
    """Up to `limit` picture URLs, the size nearest 752 px wide (Flathub makes thumbnails;
    Arch's data often has only the source picture)."""
    out = []
    for shot in comp.findall("screenshots/screenshot"):
        imgs = [(int(i.get("width") or 0), (i.text or "").strip(), i.get("type")) for i in shot.findall("image")]
        imgs = [x for x in imgs if x[1].startswith("https://")]
        if not imgs:
            continue
        thumbs = [x for x in imgs if x[2] == "thumbnail" and x[0]]
        best = min(thumbs, key=lambda x: abs(x[0] - 752)) if thumbs else imgs[0]
        out.append(best[1])
        if len(out) >= limit:
            break
    return out


def _components(xml_gz: Path):
    """The file's <component>s one at a time, each thrown away after its use. The whole Flathub file as one tree took
    300 MB that Python never gave back to the system (12-29: 471 MB idle in the tray, 180 MB with this)."""
    with gzip.open(xml_gz) as fh:
        depth, root = 0, None
        for ev, el in ET.iterparse(fh, events=("start", "end")):
            if ev == "start":
                depth += 1
                root = el if root is None else root
                continue
            depth -= 1
            if depth == 1:                       # a child of the root is complete
                if el.tag == "component":
                    yield el
                root.clear()


def _parse_appstream(xml_gz: Path, icon_dir: Path) -> Iterable[dict]:
    try:
        return _parse_components(_components(xml_gz), icon_dir)
    except (OSError, ET.ParseError, EOFError, zlib.error):
        return []


def _parse_components(comps, icon_dir: Path) -> List[dict]:
    out = []
    # a tool without a window (MangoHud) is a "generic" component - taken only for our picks, for its
    # real icon and texts (the rest of the generic ones are libraries, drivers, codecs)
    pick_pkgs = {n for p in catalog.PICKS for k, n in p.sources if k == "pacman"}
    for comp in comps:
        ctype = comp.get("type")
        if ctype not in ("desktop-application", "desktop", "console-application") and not (
                ctype in (None, "generic") and (comp.findtext("pkgname") or "").strip() in pick_pkgs):
            continue
        cid = (comp.findtext("id") or "").strip()
        name_el = _untranslated(comp, "name")
        if not cid or name_el is None:
            continue
        icon, stock = "", ""
        for ic in comp.findall("icon"):
            t = ic.get("type")
            if t == "cached" and not icon:
                for size in ("128x128", "64x64", "48x48"):
                    p = icon_dir / size / (ic.text or "").strip()
                    if p.is_file():
                        icon = str(p)
                        break
            elif t == "stock" and not stock:
                stock = (ic.text or "").strip()
        dev = comp.find("developer")
        out.append({
            "id": cid,
            "name": _text(name_el),
            "summary": _text(_untranslated(comp, "summary")),
            "description": _description(comp),
            "pkgname": (comp.findtext("pkgname") or "").strip(),
            "bundle": (comp.findtext("bundle") or "").strip(),
            "desktop": (comp.findtext("launchable") or "").strip(),
            "icon": icon, "stock": stock,
            "categories": [c.text for c in comp.findall("categories/category") if c.text],
            # only the untranslated keywords (a translated block can hold e.g. Turkish "yay")
            "keywords": " ".join(k.text for kw in comp.findall("keywords") if kw.get(XML_LANG) is None
                                 for k in kw.findall("keyword") if k.text and k.get(XML_LANG) is None),
            "developer": (_text(_untranslated(dev, "name")) if dev is not None
                          else _text(_untranslated(comp, "developer_name"))),
            "homepage": next((u.text for u in comp.findall("url") if u.get("type") == "homepage"), "") or "",
            "shots": _screenshots(comp),
        })
    return out


def _tokens(text: str) -> List[str]:
    """Words for matching: a search word must be the START of one (no 'yay' in 'display')."""
    return [w for w in re.split(r"[^\w+#]+|_", text) if w]


def plain(text: str) -> str:
    """Lower case without accents: "bongeszo" finds "Böngésző"."""
    text = text.lower()
    return text if text.isascii() else "".join(c for c in unicodedata.normalize("nfkd".upper(), text)
                                               if not unicodedata.combining(c))


def own_words(e: "Entry") -> str:
    """A pick's sentence and categories in the language PlunderGear speaks: "böngésző" finds the browsers."""
    if e.pick is None:
        return ""
    from plundergear import i18n
    titles = dict(catalog.CATEGORIES)
    return plain(" ".join([str(i18n.whole(e.pick.summary))] +
                          [str(i18n.tr(titles.get(c, ""))) for c in [e.pick.category] + e.pick.also]))


def _site(url: str) -> str:
    """Comparable part of a homepage: host without www, plus the project path on code hosts."""
    m = re.match(r"https?://(?:www\.)?([^/]+)(/[^/?#]*)?(/[^/?#]*)?", (url or "").strip().lower())
    if not m:
        return ""
    host = m.group(1)
    if host in ("github.com", "gitlab.com", "codeberg.org", "sourceforge.net", "invent.kde.org", "gitlab.gnome.org"):
        return host + (m.group(2) or "") + (m.group(3) or "")
    return host


def _same_dev(a: str, b: str) -> bool:
    a, b = re.sub(r"[^a-z0-9]", "", a.lower()), re.sub(r"[^a-z0-9]", "", b.lower())
    return not a or not b or a.startswith(b) or b.startswith(a)


def _same_app(a: "Entry", f: "Entry") -> bool:
    if not _same_dev(a.developer, f.developer):
        return False
    sa, sf = _site(a.homepage), _site(f.homepage)
    if sa and sf and sa != sf:
        return False
    # the Arch package name must show up in the Flathub id (librewolf / io.gitlab.librewolf-community)
    fid = f.sources[0].name.lower()
    words = [w for w in re.split(r"[-_.]", a.sources[0].name.lower()) if len(w) >= 3]
    return any(w in fid for w in words)


def _norm_id(s: str) -> str:
    s = (s or "").strip().lower()
    return s[:-8] if s.endswith(".desktop") else s


def load_flatpak_installed() -> Dict[str, str]:
    try:
        r = subprocess.run(["flatpak", "list", "--app", "--columns=application,version"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if parts and parts[0]:
            out[parts[0]] = parts[1] if len(parts) > 1 else ""
    return out


# ---------------------------------------------------------------- the index

class Index:
    def __init__(self):
        self.entries: List[Entry] = []
        self.by_pkg: Dict[str, Entry] = {}        # pacman pkgname -> app entry
        self.by_flatpak: Dict[str, Entry] = {}    # flathub id -> entry
        self.pacman: Dict[str, SourceRef] = {}
        self.pacman_desc: Dict[str, str] = {}
        self.has_arch_appstream = False
        self.has_flathub = False
        self.load_seconds = 0.0

    # -- build
    def build(self):
        t0 = time.monotonic()
        self.pacman = load_pacman_sync()
        self.pacman_desc = getattr(load_pacman_sync, "descs", {})
        self.pacman_url = getattr(load_pacman_sync, "urls", {})
        installed = load_pacman_installed()
        for name, ref in self.pacman.items():
            ref.installed = name in installed
        fp_installed = load_flatpak_installed()

        by_norm: Dict[str, Entry] = {}

        def entry_for(comp) -> Entry:
            keys = {_norm_id(comp["id"]), _norm_id(comp["desktop"])} - {""}
            for k in keys:
                if k in by_norm:
                    return by_norm[k]
            e = Entry(key=comp["id"], name=comp["name"], summary=comp["summary"],
                      description=comp["description"], icon=comp["icon"], icon_name=comp["stock"],
                      categories=comp["categories"], developer=comp["developer"],
                      homepage=comp["homepage"], keywords=comp["keywords"].lower(),
                      screenshots=comp["shots"])
            self.entries.append(e)
            for k in keys:
                by_norm[k] = e
            return e

        def note_desktop(e: Entry, comp):
            d = comp["desktop"] or (comp["id"] if comp["id"].endswith(".desktop") else comp["id"] + ".desktop")
            if d not in e.desktop_ids:
                e.desktop_ids.append(d)
            if not e.screenshots:
                e.screenshots = comp["shots"]

        # Arch AppStream first (its texts and icons win), then Flathub
        xml_dir = ARCH_SWCATALOG / "xml"
        for xml_gz in sorted(xml_dir.glob("*.xml.gz")) if xml_dir.is_dir() else []:
            self.has_arch_appstream = True
            icon_dir = ARCH_SWCATALOG / "icons" / f"archlinux-arch-{xml_gz.name.split('.')[0]}"
            for comp in _parse_appstream(xml_gz, icon_dir):
                ref = self.pacman.get(comp["pkgname"])
                if ref is None:
                    continue  # repo not enabled here / package gone
                e = entry_for(comp)
                note_desktop(e, comp)
                e.add_source(ref)
                e.keywords += " " + comp["pkgname"]
                self.by_pkg.setdefault(comp["pkgname"], e)

        fh_xml = FLATHUB_APPSTREAM / "appstream.xml.gz"
        if fh_xml.is_file():
            self.has_flathub = True
            for comp in _parse_appstream(fh_xml, FLATHUB_APPSTREAM / "icons"):
                if comp["bundle"].count("/") >= 2:          # app/<id>/x86_64/stable
                    fid = comp["bundle"].split("/")[1]
                else:
                    fid = comp["id"][:-8] if comp["id"].endswith(".desktop") else comp["id"]
                e = entry_for(comp)
                note_desktop(e, comp)
                if any(urlparse(u).hostname == "dl.flathub.org" for u in comp["shots"]):
                    e.screenshots = comp["shots"]      # Flathub's are resized: quicker to show
                if not e.icon:
                    e.icon = comp["icon"]
                e.add_source(SourceRef("flatpak", fid, repo="flathub", installed=fid in fp_installed,
                                       version=fp_installed.get(fid, "")))
                self.by_flatpak[fid] = e

        self._merge_same_apps()

        # our picks: attach, add the sources AppStream doesn't know about
        for pick in catalog.PICKS:
            found: List[Entry] = []
            for kind, name in pick.sources:
                x = self.by_pkg.get(name) if kind == "pacman" else self.by_flatpak.get(name) if kind == "flatpak" else None
                if x is not None and x not in found:
                    found.append(x)
            e = found[0] if found else None
            for other in found[1:]:      # Arch and Flathub call it differently: one card
                self._merge(e, other)
            if e is None:
                e = Entry(key="pick:" + pick.id, name=pick.name)
                self.entries.append(e)
            e.pick = pick
            e.name = pick.name
            e.description = e.description or pick.description
            e.screenshots = e.screenshots or list(pick.screenshots)
            e.developer = e.developer or pick.developer
            e.homepage = e.homepage or pick.homepage
            for c in [pick.category] + pick.also:
                e.keywords += " " + catalog.CATEGORY_WORDS.get(c, "")
            e.summary = pick.summary          # our own plain sentence
            for kind, name in pick.sources:
                if kind == "pacman" and name in self.pacman:
                    e.add_source(self.pacman[name])
                    self.by_pkg.setdefault(name, e)
                elif kind == "flatpak" and not any(s.kind == "flatpak" and s.name == name for s in e.sources):
                    e.add_source(SourceRef("flatpak", name, repo="flathub", installed=name in fp_installed))
                elif kind in ("aur", "github"):
                    if kind == "aur":
                        name = aur_installed_name(name, installed)
                    e.add_source(SourceRef(kind, name, repo=kind, installed=name in installed))
                    rb = self.repo_build(name) if kind == "aur" else ""
                    if rb:
                        # a repository builds it already (CachyOS, Chaotic-AUR - or Arch took it in):
                        # ready-made, updated with the system - it goes before the AUR
                        e.add_source(self.pacman[rb])
                        if rb not in e.repo_builds:
                            e.repo_builds.append(rb)
                        self.by_pkg.setdefault(rb, e)
            if not e.icon and not e.icon_name:
                e.icon_name = pick.icon or pick.id
        self.load_seconds = time.monotonic() - t0
        return self

    def repo_build(self, aur_name: str) -> str:
        """The switched-on repositories' package of an AUR program: the same name, or without -bin / -git
        ("" = none). Official repos can't reuse an AUR name, so a match is the same program."""
        cands = [n for n in dict.fromkeys((aur_name, re.sub(r"-(bin|git)$", "", aur_name))) if n in self.pacman]
        inst = [n for n in cands if self.pacman[n].installed]
        if inst:
            return inst[0]                     # the one on the computer (so the card says Installed)
        if len(cands) > 1:
            # both built (CachyOS: heroic-games-launcher 2.22.4 and a stale -bin 2.22.1): the newer one
            try:
                r = subprocess.run(["vercmp", self.pacman[cands[0]].version, self.pacman[cands[1]].version],
                                   capture_output=True, text=True, timeout=5).stdout.strip()
                if r.lstrip("-").isdigit() and int(r) < 0:
                    cands.reverse()
            except (OSError, subprocess.SubprocessError):
                pass
        return cands[0] if cands else ""

    def _merge_same_apps(self):
        """Arch and Flathub often name one program differently (Arch: librewolf.desktop,
        Flathub: io.gitlab.librewolf-community) - join an Arch-only and a Flathub-only entry
        of the same name, unless the developer or the website says they are different programs
        ("Notes", "Calculator" and "Agenda" are several apps each)."""
        self.merged_pairs = []
        by_name: Dict[str, List[Entry]] = {}
        for e in self.entries:
            by_name.setdefault(e.name.strip().lower(), []).append(e)
        for es in by_name.values():
            arch = [e for e in es if {s.kind for s in e.sources} == {"pacman"}]
            flat = [e for e in es if {s.kind for s in e.sources} == {"flatpak"}]
            if len(arch) != 1 or len(flat) != 1:
                continue            # several of one kind: no way to tell which is which
            a, f = arch[0], flat[0]
            if _same_app(a, f):
                self.merged_pairs.append((a.name, a.sources[0].name, f.sources[0].name))
                keep_icon = a.icon or f.icon
                self._merge(f, a)          # Flathub entry keeps its richer texts, gains the Arch source
                f.icon = keep_icon or f.icon

        # a Flathub app whose program is in Arch's repos but missing from Arch's AppStream data:
        # same name as the package AND the same website (names alone lie: Flathub's "Bolt" is a
        # game launcher, Arch's bolt a Thunderbolt manager)
        for e in self.entries:
            if {s.kind for s in e.sources} != {"flatpak"} or not e.homepage:
                continue
            n = e.name.strip().lower()
            for g in {n.replace(" ", "-"), n.replace(" ", ""), e.sources[0].name.split(".")[-1].lower()}:
                if (len(g) >= 3 and g in self.pacman and g not in self.by_pkg
                        and _site(self.pacman_url.get(g, "")) == _site(e.homepage)):
                    e.add_source(self.pacman[g])
                    self.by_pkg[g] = e
                    self.merged_pairs.append((e.name, g, e.sources[-1].name))
                    break

    def _merge(self, keep: Entry, other: Entry):
        for s in other.sources:
            keep.add_source(s)
        if not keep.icon:
            keep.icon = other.icon
        if not keep.screenshots:
            keep.screenshots = other.screenshots
        keep.desktop_ids += [d for d in other.desktop_ids if d not in keep.desktop_ids]
        keep.keywords += " " + other.keywords
        for d in (self.by_pkg, self.by_flatpak):
            for k, v in list(d.items()):
                if v is other:
                    d[k] = keep
        self.entries.remove(other)

    # -- Programs > Sources
    def hide(self, names) -> None:
        """Only what comes from the sources the user wants to see. What is installed always shows (it can be opened
        and removed), and a program left without a source keeps all of them - it just isn't listed."""
        from plundergear import sources
        self.hidden_groups = set(names)
        for e in self.entries:
            every = e.every if e.every is not None else e.sources
            show = [s for s in every if s.installed or sources.group(s.kind, s.repo) not in self.hidden_groups] \
                if self.hidden_groups else list(every)
            e.every = every if self.hidden_groups else None
            e.hidden = not show
            e.sources = show or every

    def shown_package(self, name: str) -> bool:
        from plundergear import sources
        ref = self.pacman[name]
        return not getattr(self, "hidden_groups", None) or ref.installed or \
            sources.group("pacman", ref.repo) not in self.hidden_groups

    # -- search
    def search(self, query: str, all_packages: bool = False, limit: int = 200) -> List[Entry]:
        words = [w for w in re.split(r"\s+", plain(query).strip()) if w]
        if not words:
            return []
        scored = []
        for e in self.entries:
            if e.hidden:
                continue
            s = self._score(e, words)
            if s:
                scored.append((s, e))
        if all_packages:
            for name, ref in self.pacman.items():
                if name in self.by_pkg or not self.shown_package(name):
                    continue
                desc = self.pacman_desc.get(name, "")
                hay_name, hay = name.lower(), plain(desc)
                toks = _tokens(hay_name + " " + hay)
                if all(any(tok.startswith(w) for tok in toks) for w in words):
                    s = 50 if hay_name == " ".join(words) else 30 if all(w in hay_name for w in words) else 10
                    scored.append((s, self.package_entry(name)))
        scored.sort(key=lambda x: (-x[0], x[1].name.lower()))
        return [e for _s, e in scored[:limit]]

    def suggest(self, query: str) -> str:
        """A program's name close to a mistyped one ("fierfox" -> Firefox), "" = none."""
        names = {plain(e.name): e.name for e in sorted(self.entries, key=lambda e: e.popularity) if not e.hidden}
        hit = difflib.get_close_matches(plain(query.strip()), names, n=1, cutoff=0.75)
        return names[hit[0]] if hit else ""

    @staticmethod
    def _score(e: Entry, words: List[str]) -> int:
        name = plain(e.name)
        hay = " ".join((name, plain(e.summary), e.keywords, " ".join(s.name.lower() for s in e.sources),
                        own_words(e)))
        tokens = _tokens(hay)
        if not all(w in name or any(tok.startswith(w) for tok in tokens) for w in words):
            return 0
        q = " ".join(words)
        name_toks = _tokens(name)
        score = (100 if name == q else 80 if name.startswith(q) else
                 60 if all(any(tok.startswith(w) for tok in name_toks) for w in words) else
                 40 if all(w in name for w in words) else 20)
        if e.pick:
            score += 50          # our picks win over a name match of an unknown app
        if any(s.kind == "pacman" for s in e.sources):
            score += 3
        score += round(e.popularity * 25)   # well-used programs first among similar matches
        return score

    def package_entry(self, name: str) -> Entry:
        e = self.by_pkg.get(name)
        if e:
            return e
        ref = self.pacman[name]
        e = Entry(key="pkg:" + name, name=name, summary=self.pacman_desc.get(name, ""),
                  sources=[ref], is_app=False)
        e.borrowed_icon = self.icon_for_package(name)
        return e

    def icon_for_package(self, name: str) -> str:
        """A picture for a bare package: the app it belongs to ("spotify" / "brave-bin" /
        "discord-canary" -> Spotify / Brave / Discord), if Arch or Flathub show that app."""
        if not hasattr(self, "_by_word"):
            self._by_word: Dict[str, str] = {}
            for e in self.entries:
                if not e.icon:
                    continue
                for w in [e.name.lower().replace(" ", "-"), e.name.lower().replace(" ", "")] + \
                         [s.name.lower() for s in e.sources if s.kind == "pacman"] + \
                         [s.name.lower().split(".")[-1] for s in e.sources if s.kind == "flatpak"]:
                    self._by_word.setdefault(w, e.icon)
            own = Path(__file__).resolve().parent / "assets" / "icons"
            for p in catalog.PICKS:          # our own drawings (yay-bin -> yay's)
                f = own / f"{p.icon or p.id}.svg"
                if f.is_file():
                    for s in p.sources:
                        if s[0] in ("pacman", "aur"):
                            self._by_word.setdefault(s[1].lower(), str(f))
        base = name.lower()
        for _ in range(3):
            if base in self._by_word:
                return self._by_word[base]
            stripped = re.sub(r"-(bin|git|appimage|nightly|beta|stable|desktop|launcher|canary|ptb|wayland)$", "", base)
            if stripped == base:
                break
            base = stripped
        return self._by_word.get(base, "")

    def picks_by_category(self) -> Dict[str, List[Entry]]:
        out: Dict[str, List[Entry]] = {k: [] for k, _ in catalog.CATEGORIES}
        for e in self.entries:
            if e.pick:
                for c in [e.pick.category] + e.pick.also:
                    out.setdefault(c, []).append(e)
        order = {p.id: i for i, p in enumerate(catalog.PICKS)}
        for key, lst in out.items():
            # the category's own picks first, the ones that also belong here after them
            lst.sort(key=lambda e: (e.pick.category != key, order.get(e.pick.id, 0)))
        return out

    def apply_popularity(self, scores) -> None:
        """popularity.Scores.combined over the entry's sources."""
        for e in self.entries:
            e.popularity = scores.combined([s.name for s in e.sources if s.kind == "pacman"],
                                           [s.name for s in e.sources if s.kind == "flatpak"])

    def _in_category(self, e: Entry, cats: set, words: List[str]) -> bool:
        if cats.intersection(e.categories):
            return True
        if words:
            hay = f" {e.name.lower()} {e.summary.lower()} {e.keywords} "
            return any(f" {w}" in hay for w in words)
        return False

    def in_category(self, key: str, limit: int = 100000) -> List[Entry]:
        """Apps (not our picks) of this category - by AppStream category or by its words:
        not installed first, then most popular; one card per Arch package / name."""
        _line, cats, words = catalog.CATEGORY_INFO.get(key, ("", [], []))
        cats = set(cats)
        if not cats and not words:
            return []
        hits = [e for e in self.entries if not e.pick and not e.hidden and self._in_category(e, cats, words)]
        hits.sort(key=lambda e: (e.installed is not None, -round(e.popularity, 3),
                                 -len({s.kind for s in e.sources}), e.name.lower()))
        # nothing that comes with one of our picks (LibreOffice Calc is in the LibreOffice package)
        seen = {s.name for e in self.entries if e.pick for s in e.sources if s.kind == "pacman"}
        names, out = set(), []
        for e in hits:
            pkgs = {s.name for s in e.sources if s.kind == "pacman"}
            name = e.name.strip().lower()
            if (pkgs and pkgs <= seen) or name in names:   # same package / same name from Arch and Flathub
                continue
            seen |= pkgs
            names.add(name)
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def count_in_category(self, key: str) -> int:
        return len(self.in_category(key))          # the ones its page shows (one card per program)

    def refresh_installed(self, installed=None, fp=None) -> None:
        """After an install or removal: re-read what is installed (pacman local db + flatpak list) - or take
        what a thread already read (system_watch)."""
        installed = load_pacman_installed() if installed is None else installed
        fp = load_flatpak_installed() if fp is None else fp
        for ref in self.pacman.values():
            ref.installed = ref.name in installed
        for e in self.entries:
            for s in e.every if e.every is not None else e.sources:
                if s.kind == "pacman":
                    s.installed = s.name in installed
                elif s.kind in ("aur", "github"):
                    if s.kind == "aur":
                        s.name = aur_installed_name(s.name, installed)
                    s.installed = s.name in installed
                elif s.kind == "flatpak":
                    s.installed = s.name in fp
                    s.version = fp.get(s.name, s.version)
        if getattr(self, "hidden_groups", None):
            self.hide(self.hidden_groups)

    def installed_entries(self) -> List[Entry]:
        return sorted((e for e in self.entries if e.installed), key=lambda e: e.name.lower())


# ---------------------------------------------------------------- cache

CACHE_FILE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plundergear" / "cargo-index.pickle"


def _sources_key() -> list:
    """Everything the index is built from: when one of these changes, it is built again."""
    files = sorted(PACMAN_SYNC.glob("*.db"))
    files += sorted((ARCH_SWCATALOG / "xml").glob("*.xml.gz")) if (ARCH_SWCATALOG / "xml").is_dir() else []
    files += [FLATHUB_APPSTREAM / "appstream.xml.gz", Path(catalog.__file__), Path(__file__), Path("/etc/pacman.conf")]
    key = []
    for f in files:
        try:
            st = f.stat()
            key.append((str(f), st.st_mtime_ns, st.st_size))
        except OSError:
            key.append((str(f), 0, 0))
    return key


def load_index() -> Index:
    """The index from the cache when nothing it was built from changed (~0.3 s instead of
    ~2.5 s), else built fresh and cached. Installed state is always read anew."""
    key = _sources_key()
    try:
        with open(CACHE_FILE, "rb") as f:
            cached_key, ix = pickle.load(f)
        if cached_key == key and isinstance(ix, Index):
            t0 = time.monotonic()
            ix.refresh_installed()
            ix.load_seconds = time.monotonic() - t0
            ix.from_cache = True
            return ix
    except Exception:          # no cache, old format, half-written...
        pass
    ix = Index().build()
    ix.from_cache = False
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump((key, ix), f, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(CACHE_FILE)
    except Exception:
        pass
    return ix


# ---------------------------------------------------------------- AUR (online)

def aur_twin(name: str) -> str:
    """foo <-> foo-bin: the same program, ready-made or built here."""
    return name[:-4] if name.endswith("-bin") else name + "-bin"


# the AUR's ways to package one program: foo, foo-bin, foo-git, foo-appimage ...
AUR_VARIANT_SUFFIXES = ("bin", "git", "appimage", "nightly", "beta", "stable")
_VARIANT_RE = re.compile(r"-(%s)$" % "|".join(AUR_VARIANT_SUFFIXES))


def aur_base(name: str) -> str:
    return _VARIANT_RE.sub("", name)


def aur_installed_name(name: str, installed) -> str:
    """The name the computer has it under: an AUR program installed as another of its variants (foo-bin or
    foo-git for foo, or the other way) is the same program - Remove / Installed go to that one."""
    if name in installed:
        return name
    base = aur_base(name)
    return next((n for n in [base] + [f"{base}-{s}" for s in AUR_VARIANT_SUFFIXES] if n in installed), name)


# (short name, icon) of each kind of AUR package
VARIANT_KIND = {"bin": ("Ready-made", "package-x-generic-symbolic"),
                "": ("Built on your computer", "applications-engineering-symbolic"),
                "git": ("Newest code", "vcs-branch"),
                "appimage": ("AppImage", "application-x-executable-symbolic"),
                "nightly": ("Daily test build", "weather-clear-night-symbolic"),
                "beta": ("Test version", "dialog-warning-symbolic"),
                "stable": ("Stable", "emblem-ok-symbolic")}
VARIANT_TEXT = {"bin": "Installs fast - nothing to build",
                "": "From the released source code - takes longer to install",
                "git": "Unreleased code, built on your computer - can break",
                "appimage": "One AppImage file, run as it comes",
                "nightly": "A daily test build - can break", "beta": "A test version before the release",
                "stable": "The stable release"}


def aur_variants(name: str, timeout: float = 10.0) -> List[SourceRef]:
    """Every AUR package of the same program (foo, foo-bin, foo-git, foo-appimage ...), the recommended one
    first: a fresh -bin (user rule 11-30), else the plain one, else the most voted. [] = no answer."""
    base = aur_base(name)
    url = f"{AUR_RPC}/search/{urllib.parse.quote(base)}?by=name"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "PlunderGear"}),
                                    timeout=timeout) as r:
            data = json.load(r).get("results") or []
    except (OSError, ValueError):
        return []
    installed = load_pacman_installed()
    out = []
    for p in data:
        n = p.get("Name") or ""
        if n != base and aur_base(n) != base:
            continue
        s = SourceRef("aur", n, p.get("Version", ""), "aur", installed=n in installed,
                      votes=int(p.get("NumVotes") or 0), popularity=float(p.get("Popularity") or 0),
                      out_of_date=bool(p.get("OutOfDate")), last_modified=int(p.get("LastModified") or 0))
        s.description = p.get("Description") or ""  # type: ignore[attr-defined]
        out.append(s)

    def rank(s):
        suf = s.name[len(base) + 1:] if s.name != base else ""
        return (s.out_of_date, {"bin": 0, "": 1}.get(suf, 2), -s.votes)
    out.sort(key=rank)
    return out


def variant_kind(base: str, name: str) -> str:
    return name[len(base) + 1:] if name != base else ""


def aur_prefer_bin(name: str, timeout: float = 10.0) -> str:
    """User rule 11-30: from the AUR the ready-made -bin package goes when there is one (no compiling;
    one flagged out of date is skipped). Asked online; on no answer the name stays."""
    if name.endswith(("-bin", "-git")):
        return name
    url = f"{AUR_RPC}/info?arg[]={urllib.parse.quote(name + '-bin')}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "PlunderGear"}),
                                    timeout=timeout) as r:
            res = json.load(r).get("results") or []
    except (OSError, ValueError):
        return name
    return name + "-bin" if res and not res[0].get("OutOfDate") else name


class TooMany(Exception):
    """The AUR has too many packages for so short a word."""


def aur_pkgbase(name: str, timeout: float = 10.0) -> str:
    """The recipe an AUR package is built from: its download has that name (usually the package's own)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{AUR_RPC}/info?arg[]={urllib.parse.quote(name)}",
                                                           headers={"User-Agent": "PlunderGear"}), timeout=timeout) as r:
            res = json.load(r).get("results") or []
    except (OSError, ValueError):
        return name
    base = str(res[0].get("PackageBase") or "") if res else ""
    return base if re.fullmatch(r"[a-z0-9@_+][a-z0-9@._+-]*", base) else name


def aur_search(query: str, timeout: float = 10.0) -> List[SourceRef]:
    """AUR packages matching the query (name + description), most popular first."""
    q = query.strip()
    if len(q) < 2:
        return []

    def ask(what: str, by: str) -> dict:
        req = urllib.request.Request(f"{AUR_RPC}/search/{urllib.parse.quote(what)}?by={by}",
                                     headers={"User-Agent": "PlunderGear"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    # the AUR looks for the text as it is: of several words the longest is asked, the others are looked for here
    words = q.lower().split()
    data = ask(max(words, key=len), "name-desc")
    if data.get("type") == "error":                       # "Too many package results"
        data = ask("-".join(words), "name")
    if data.get("type") == "error":
        raise TooMany(str(data.get("error")))
    data["results"] = [p for p in data.get("results") or []
                       if all(w in f"{p['Name']} {p.get('Description') or ''}".lower() for w in words)]
    installed = load_pacman_installed()
    out = []
    for p in data.get("results") or []:
        out.append(SourceRef("aur", p["Name"], p.get("Version", ""), "aur",
                             installed=p["Name"] in installed, votes=int(p.get("NumVotes") or 0),
                             popularity=float(p.get("Popularity") or 0),
                             out_of_date=bool(p.get("OutOfDate")),
                             last_modified=int(p.get("LastModified") or 0)))
        out[-1].description = p.get("Description") or ""  # type: ignore[attr-defined]
    # foo and foo-bin both found: only the ready-made -bin shows (user rule 11-30) - unless foo is the one
    # installed, or the -bin is flagged out of date
    fresh_bin = {s.name[:-4] for s in out if s.name.endswith("-bin") and not s.out_of_date}
    out = [s for s in out if not (s.name in fresh_bin and not s.installed and s.name + "-bin" not in installed)]
    ql = q.lower()
    out.sort(key=lambda s: (0 if s.name == ql else 1 if s.name.startswith(ql) else 2 if ql in s.name else 3,
                            -s.popularity))
    return out
