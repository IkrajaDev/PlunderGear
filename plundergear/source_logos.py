# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Logos for where a program comes from: Arch, Flathub, AUR, CachyOS.

- Arch: the logo every Arch system has (/usr/share/pixmaps, from the "filesystem" package).
- Flathub: the official logo from the address the system's own Flathub setup names
  (flathub.flatpakrepo Icon=), downloaded once, the black mark made light for the dark
  theme, the "Flathub" word left out, kept in ~/.cache/plundergear.
- AUR: it has no logo - Arch's logo with a bold "AUR" under it, drawn at the size it is shown
  (the user's idea; readable even small). Without Arch's logo file: our own assets/icons/aur.svg.
- Every Arch-based system with its own repository (CachyOS, EndeavourOS, Manjaro, Garuda, Artix, Chaotic-AUR...):
  the mark that system has, else the icon its website names, downloaded once into ~/.cache/plundergear.
Nothing is shipped that belongs to someone else.
"""

import os
import re
import threading
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
import cairo  # noqa: E402
from gi.repository import Gdk, GdkPixbuf, Pango, PangoCairo  # noqa: E402

ARCH = Path("/usr/share/pixmaps/archlinux-logo.svg")
AUR = Path(__file__).resolve().parent / "assets" / "icons" / "aur.svg"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plundergear"
FLATHUB = CACHE / "flathub-mark.png"
FLATHUB_REPO_FILES = ("/usr/share/flatpak/remotes.d/flathub.flatpakrepo", "/var/lib/flatpak/repo/config")
FLATHUB_DEFAULT = "https://dl.flathub.org/repo/logo.svg"
LIGHT = "#eaf6f3"
_fetching = False
# user 12-09: the mark of every Arch-based system that has a repository of its own. Taken from the system's own
# files first (that system always has them), else once from the system's own website - the icon its pages
# name (the biggest, an SVG first), as a browser does - kept in ~/.cache/plundergear. Nothing is shipped.
OWNER_SITES = {"CachyOS": "https://cachyos.org", "EndeavourOS": "https://endeavouros.com",
               "Manjaro": "https://manjaro.org", "Garuda": "https://garudalinux.org",
               "Artix": "https://artixlinux.org", "Chaotic-AUR": "https://aur.chaotic.cx",
               "BlackArch": "https://blackarch.org", "RebornOS": "https://rebornos.org",
               "XeroLinux": "https://xerolinux.xyz", "Archcraft": "https://archcraft.io",
               "Mabox": "https://maboxlinux.org", "BigLinux": "https://www.biglinux.com.br",
               "Athena OS": "https://athenaos.org", "Parabola": "https://www.parabola.nu",
               "ArcoLinux": "https://arcolinux.com", "SteamOS": "https://store.steampowered.com"}
# the names their own packages give the mark (the plain one first: EndeavourOS's plain file has the name under it)
OWNER_LOCAL = {"CachyOS": ("cachyos",), "EndeavourOS": ("endeavouros-icon",), "Manjaro": ("manjaro",),
               "Garuda": ("garuda", "garudalinux"), "Artix": ("artixlinux-logo", "artix-logo", "artix"),
               "BlackArch": ("blackarch",), "RebornOS": ("rebornos",), "XeroLinux": ("xerolinux",),
               "Archcraft": ("archcraft",), "Mabox": ("mabox",), "BigLinux": ("biglinux",),
               "Athena OS": ("athena", "athenaos"), "Parabola": ("parabola",), "ArcoLinux": ("arcolinux",),
               "SteamOS": ("steamos", "steam")}
# where the page's own icon is too small or dark on dark: the system's own bigger mark
OWNER_ICON = {"BlackArch": "https://blackarch.org/images/logo/ba-logo.png",
              "XeroLinux": "https://xerolinux.xyz/apple-touch-icon.png"}
_owner_fetching = set()


def _slug(owner: str) -> str:
    return re.sub(r"[^a-z0-9]", "", owner.lower())


def _owner_cached(owner: str) -> Path:
    return CACHE / f"{_slug(owner)}-mark.png"


def path(kind: str) -> Optional[str]:
    p = {"pacman": ARCH, "aur": AUR, "flatpak": FLATHUB}.get(kind)
    return str(p) if p is not None and p.is_file() else None


def _flathub_url() -> str:
    for f in FLATHUB_REPO_FILES:
        try:
            m = re.search(r"^(?:Icon|xa\.icon)\s*=\s*(https://\S+)", Path(f).read_text(), re.M)
        except OSError:
            continue
        if m:
            return m.group(1)
    return FLATHUB_DEFAULT


def _make_flathub(svg: bytes) -> None:
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    root = ET.fromstring(svg)
    # leave out the word: <text> and the group of letter paths ("text..." ids)
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag.endswith("text") or (child.get("id") or "").startswith("text"):
                parent.remove(child)
    data = ET.tostring(root).decode().replace("#000000", LIGHT)
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data.encode())
    loader.close()
    pb = loader.get_pixbuf().scale_simple(400, 400, GdkPixbuf.InterpType.BILINEAR)
    # crop to the mark itself
    w, h, rs, n = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_n_channels()
    px = pb.get_pixels()
    xs, ys = [], []
    for y in range(h):
        row = y * rs
        for x in range(0, w, 2):
            if px[row + x * n + 3] > 16:
                xs.append(x)
                ys.append(y)
    if not xs:
        return
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    side = max(x1 - x0, y1 - y0) + 8
    square = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, side, side)
    square.fill(0)
    pb.copy_area(x0, y0, x1 - x0 + 1, y1 - y0 + 1, square, (side - (x1 - x0)) // 2, (side - (y1 - y0)) // 2)
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = FLATHUB.with_suffix(".tmp")
    square.scale_simple(128, 128, GdkPixbuf.InterpType.HYPER).savev(str(tmp), "png", [], [])
    tmp.replace(FLATHUB)


def ensure_flathub(done=None) -> None:
    """Fetch + prepare the Flathub mark once, in the background; done() after (any thread)."""
    global _fetching
    if FLATHUB.is_file() or _fetching:
        return
    _fetching = True

    def work():
        global _fetching
        try:
            req = urllib.request.Request(_flathub_url(), headers={"User-Agent": "PlunderGear"})
            with urllib.request.urlopen(req, timeout=20) as r:
                _make_flathub(r.read())
            if done:
                done()
        except Exception:
            pass        # offline: the text badge stays
        finally:
            _fetching = False

    threading.Thread(target=work, daemon=True).start()


_aur_cache = {}


def _arch_mark(height: int) -> Optional[GdkPixbuf.Pixbuf]:
    """Arch's triangle alone, `height` px high: the file has empty edges and a small (TM) to
    the right - only the widest run of inked columns is kept."""
    try:
        big = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ARCH), 256, 256, True)
    except Exception:
        return None
    w, h, rs, n = big.get_width(), big.get_height(), big.get_rowstride(), big.get_n_channels()
    px = big.get_pixels()
    cols = [any(px[y * rs + x * n + 3] > 40 for y in range(0, h, 2)) for x in range(w)]
    runs, start = [], None
    for x, on in enumerate(cols + [False]):
        if on and start is None:
            start = x
        elif not on and start is not None:
            runs.append((start, x - 1))
            start = None
    if not runs:
        return None
    x0, x1 = max(runs, key=lambda r: r[1] - r[0])
    rows = [y for y in range(h) if any(px[y * rs + x * n + 3] > 40 for x in range(x0, x1 + 1, 2))]
    y0, y1 = rows[0], rows[-1]
    mark = big.new_subpixbuf(x0, y0, x1 - x0 + 1, y1 - y0 + 1)
    mw = max(1, round(mark.get_width() * height / mark.get_height()))
    return mark.scale_simple(mw, height, GdkPixbuf.InterpType.HYPER)


def aur_pixbuf(px: int) -> Optional[GdkPixbuf.Pixbuf]:
    """Arch's logo over a bold "AUR", px high. The word takes ~40 % of the height so it
    still reads at 36 px; the picture is a little wider than high for it."""
    if px in _aur_cache:
        return _aur_cache[px]
    if not ARCH.is_file():
        return None
    w, h = int(px * 1.15), px
    text_h = round(px * 0.38)
    logo_h = h - text_h
    logo = _arch_mark(logo_h)
    if logo is None:
        return None
    scale = 2                                  # draw twice as big, then shrink: sharper edges
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * scale, h * scale)
    cr = cairo.Context(surf)
    cr.scale(scale, scale)
    lw = logo.get_width()
    Gdk.cairo_set_source_pixbuf(cr, logo, (w - lw) / 2, 0)
    cr.paint()
    layout = PangoCairo.create_layout(cr)
    desc = Pango.FontDescription.from_string("Inter ExtraBold")
    desc.set_absolute_size(text_h * 1.05 * Pango.SCALE)
    layout.set_font_description(desc)
    layout.set_text("AUR", -1)
    ink, logical = layout.get_pixel_extents()
    x = (w - ink.width) / 2 - ink.x
    y = h - ink.height - ink.y - 0.5
    cr.move_to(x, y)
    PangoCairo.layout_path(cr, layout)
    cr.set_source_rgba(0, 0, 0, 0.35)          # thin dark edge: stays readable on light cards too
    cr.set_line_width(1.6)
    cr.stroke_preserve()
    cr.set_source_rgb(1, 1, 1)
    cr.fill()
    surf.flush()
    pb = Gdk.pixbuf_get_from_surface(surf, 0, 0, w * scale, h * scale)
    pb = pb.scale_simple(w, h, GdkPixbuf.InterpType.HYPER) if pb else None
    _aur_cache[px] = pb
    return pb


def arch_pixbuf(px: int) -> Optional[GdkPixbuf.Pixbuf]:
    """Arch's triangle alone, nearly the full height - as big as the Flathub mark next to it."""
    key = ("arch", px)
    if key not in _aur_cache:
        _aur_cache[key] = _arch_mark(round(px * 0.92))
    return _aur_cache[key]


def _owner_file(owner: str) -> Optional[str]:
    """The mark on this computer: the system's own packages put it in pixmaps or the icon theme."""
    names = OWNER_LOCAL.get(owner, (_slug(owner),))
    for n in names:
        for f in (f"/usr/share/pixmaps/{n}.svg", f"/usr/share/pixmaps/{n}.png",
                  f"/usr/share/icons/hicolor/scalable/apps/{n}.svg", f"/usr/share/icons/hicolor/256x256/apps/{n}.png",
                  f"/usr/share/icons/hicolor/128x128/apps/{n}.png"):
            if os.path.isfile(f):
                return f
    try:
        osr = dict(line.split("=", 1) for line in open("/etc/os-release").read().splitlines() if "=" in line)
        logo = osr.get("LOGO", "").strip('"')            # the running system names its own mark
        if logo and (_slug(owner) in _slug(logo) or _slug(osr.get("ID", "")) == _slug(owner)):
            from gi.repository import Gtk
            info = Gtk.IconTheme.get_default().lookup_icon(logo, 128, 0)
            if info is not None and info.get_filename():
                return info.get_filename()
    except Exception:
        pass
    f = _owner_cached(owner)
    return str(f) if f.is_file() else None


def _site_icon_url(site: str) -> str:
    """The best icon a website names for itself: an SVG, else the biggest; else its /favicon.ico."""
    from html.parser import HTMLParser
    from urllib.parse import urljoin
    req = urllib.request.Request(site, headers={"User-Agent": "Mozilla/5.0 PlunderGear"})
    with urllib.request.urlopen(req, timeout=20) as r:
        page = r.read(400_000).decode("utf-8", "replace")
        base = r.geturl()
    found = []

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            rel = (a.get("rel") or "").lower()
            if tag != "link" or "icon" not in rel or not a.get("href") or "mask-icon" in rel:
                return
            href = a["href"]
            m = re.search(r"(\d+)x\d+", a.get("sizes") or "")
            size = int(m.group(1)) if m else (180 if "apple" in rel else 32)
            score = 1000 if href.split("?")[0].endswith(".svg") else size
            found.append((score, urljoin(base, href)))
    P().feed(page)
    return max(found)[1] if found else urljoin(base, "/favicon.ico")


def ensure_owner(owner: str, done=None) -> None:
    """The owner's mark: the system's own, else fetched once from its website in the background; done() after."""
    site = OWNER_SITES.get(owner)
    if not site or owner in _owner_fetching or _owner_file(owner):
        return
    _owner_fetching.add(owner)

    def work():
        try:
            first = OWNER_ICON.get(owner) or _site_icon_url(site)
            for url in (first, site.rstrip("/") + "/favicon.ico"):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 PlunderGear"})
                    with urllib.request.urlopen(req, timeout=20) as r:
                        data = r.read(2_000_000)
                    loader = GdkPixbuf.PixbufLoader()
                    if url.split("?")[0].endswith(".svg"):
                        loader.set_size(128, 128)
                    loader.write(data)
                    loader.close()
                    pb = loader.get_pixbuf()
                    if pb is None:
                        continue
                    CACHE.mkdir(parents=True, exist_ok=True)
                    dest = _owner_cached(owner)
                    tmp = dest.with_suffix(".tmp")
                    pb.savev(str(tmp), "png", [], [])
                    tmp.replace(dest)
                    for k in [k for k in _aur_cache if k[0] == ("owner", owner)]:
                        del _aur_cache[k]
                    if done:
                        done()
                    return
                except Exception:
                    continue
        except Exception:
            pass        # offline: Arch's mark stays
        finally:
            _owner_fetching.discard(owner)

    threading.Thread(target=work, daemon=True).start()


def ensure_owners(done=None) -> None:
    """The marks of every repository owner this system has (CachyOS, Chaotic-AUR, ...)."""
    from plundergear import cargo_index

    def work():                 # pacman-conf: off the window's thread (it ran while the window was built, 12-09)
        for who in {cargo_index.repo_owner(r) for r in cargo_index.repo_list()}:
            ensure_owner(who, done)
    threading.Thread(target=work, daemon=True).start()


def ensure_cachyos(done=None) -> None:
    ensure_owners(done)


def owner_pixbuf(owner: str, px: int) -> Optional[GdkPixbuf.Pixbuf]:
    """The mark of whoever built a repository package (user 12-09: every Arch-based system's own repository);
    None = not there (yet) - the caller shows Arch's or a plain package icon."""
    if owner == "Arch Linux ARM":
        return arch_pixbuf(px)
    if owner in ("", "Arch") or owner not in OWNER_SITES and owner not in OWNER_LOCAL:
        return None
    key = (("owner", owner), px)
    if key not in _aur_cache:
        f = _owner_file(owner)
        if f is None:
            return None
        try:
            _aur_cache[key] = GdkPixbuf.Pixbuf.new_from_file_at_scale(f, px, px, True)
        except Exception:
            _aur_cache[key] = None
    return _aur_cache[key]
