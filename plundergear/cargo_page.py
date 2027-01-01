# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Cargo: find and install programs - our picks, and everything in pacman, Flathub and the AUR."""

import hashlib
import math
import os
import subprocess
import queue
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from plundergear import cargo_index, catalog, dialogs, popularity, requirements, settings, source_logos, sources, updates
from plundergear import i18n
from plundergear import reflow  # noqa: E402
from plundergear.installer import Installer, Job, aur_helper
from plundergear import icons, theme  # noqa: E402
from plundergear.cargo_index import Entry, Index, SourceRef, aur_search, load_index
from plundergear.sysinfo import human_size

SOURCE_LABEL = {"pacman": "Arch", "flatpak": "Flathub", "aur": "AUR", "github": "GitHub"}
SOURCE_TEXT = {
    "pacman": "Official Arch package - checked and updated with your system.",
    "flatpak": "Flathub app - runs in its own sandbox, updates on its own.",
    "aur": "Community-made (AUR) - built on your computer, not checked by Arch.",
    "github": "From its own GitHub page - built on your computer, like the AUR.",
}
# the program page's source cards: a coloured headline + what it means
SOURCE_HEAD = {"pacman": ("Official Arch package", "#3aa8ff"), "flatpak": ("Flathub app", "#b49cff"),
               "aur": ("Community-made", "#f0b429"), "github": ("From GitHub", "#cfd8dc")}
SOURCE_WHY = {"pacman": "Checked by Arch, updated with your system.",
              "flatpak": "Runs in its own sandbox, updates on its own.",
              "aur": "Built on your computer, not checked by Arch.",
              "github": "Built on your computer, like the AUR."}

_icon_cache: Dict[tuple, Optional[GdkPixbuf.Pixbuf]] = {}
OWN_ICONS = Path(__file__).resolve().parent / "assets" / "icons"
# the program's own icon with its square background taken off (user 11-30: the only one with a background next
# to GameMode / gamescope) - its own drawing, nothing redrawn
OWN_FIRST = {"mangohud": OWN_ICONS / "mangohud.svg"}
# what never counts as a program's picture (it would look like a broken file)
_GENERIC = {"", "package-x-generic", "application-x-executable", "unknown"}


def _pixbuf(e: Entry, px: int) -> Optional[GdkPixbuf.Pixbuf]:
    """The best real picture: AppStream file, then the icon theme (installed programs bring
    theirs), then our own drawing for picks without one, then a borrowed one (an AUR package
    of a program Arch / Flathub know)."""
    files = [e.icon] + ([str(OWN_ICONS / f"{n}.svg") for n in (e.pick.icon, e.pick.id) if n] if e.pick else [])
    if e.pick and e.pick.id in OWN_FIRST:
        try:
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(OWN_FIRST[e.pick.id]), px, px, True)
        except GLib.Error:
            pass
    theme = Gtk.IconTheme.get_default()
    names = [n for n in (e.icon_name, e.pick.icon if e.pick else "", e.pick.id if e.pick else "")
             if n and n not in _GENERIC]
    for name in names:
        if theme.has_icon(name):
            try:
                return theme.load_icon(name, px, Gtk.IconLookupFlags.FORCE_SIZE)
            except GLib.Error:
                pass
    for f in files + [getattr(e, "borrowed_icon", "")]:
        if f and os.path.isfile(f):
            try:
                return GdkPixbuf.Pixbuf.new_from_file_at_scale(f, px, px, True)
            except GLib.Error:
                continue
    return None


def _picture_paths(e: Entry, px: int) -> List[str]:
    """The files _pixbuf would try, in its order - the icon theme only looked up (main thread), not loaded."""
    out = []
    if e.pick and e.pick.id in OWN_FIRST:
        out.append(str(OWN_FIRST[e.pick.id]))
    theme = Gtk.IconTheme.get_default()
    for name in (e.icon_name, e.pick.icon if e.pick else "", e.pick.id if e.pick else ""):
        if name and name not in _GENERIC and theme.has_icon(name):
            info = theme.lookup_icon(name, px, Gtk.IconLookupFlags.FORCE_SIZE)
            if info is not None and info.get_filename():
                out.append(info.get_filename())
    out += [e.icon] + ([str(OWN_ICONS / f"{n}.svg") for n in (e.pick.icon, e.pick.id) if n] if e.pick else [])
    out.append(getattr(e, "borrowed_icon", ""))
    return [f for f in out if f]


def warm_icons(entries, px: int, then) -> None:
    """The pictures read off the window's thread, then() after (12-09: Programs' home loaded ~60 of them on it
    when the list came in - 2.2 s standing still in a Manjaro VM)."""
    todo = [(e.key, _picture_paths(e, px)) for e in entries if (e.key, px) not in _icon_cache]

    def work():
        for key, paths in todo:
            pb = None
            for f in paths:
                if os.path.isfile(f):
                    try:
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(f, px, px, True)
                        break
                    except GLib.Error:
                        continue
            _icon_cache.setdefault((key, px), pb)
        GLib.idle_add(lambda: then() and False)
    threading.Thread(target=work, daemon=True).start()


_LOADS: Optional[queue.Queue] = None          # (cache key, files, done) - one reader thread for every picture


def _load_later(key, paths, done) -> None:
    global _LOADS
    if _LOADS is None:
        _LOADS = queue.Queue()

        def reader():
            while True:
                k, files, cb = _LOADS.get()
                pb = _icon_cache.get(k)
                if k not in _icon_cache:
                    for f in files:
                        if os.path.isfile(f):
                            try:
                                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(f, k[1], k[1], True)
                                break
                            except GLib.Error:
                                continue
                    _icon_cache.setdefault(k, pb)
                GLib.idle_add(lambda cb=cb, pb=_icon_cache.get(k): cb(pb) and False)
        threading.Thread(target=reader, daemon=True).start()
    _LOADS.put((key, paths, done))


def _show_picture(img: Gtk.Image, e: Entry, px: int, pb) -> None:
    if pb is not None:
        img.set_from_pixbuf(pb)
        return
    # no picture anywhere: a big accent glyph, no plate or frame around it
    glyph = "application-x-executable-symbolic" if e.is_app else "package-x-generic-symbolic"
    from plundergear import icons
    icons._ORIG_SET(img, glyph, Gtk.IconSize.DIALOG)       # Programs keeps the theme's icons (user 12-04)
    img.set_pixel_size(int(px * 0.8))
    img.get_style_context().add_class("fallback-icon")


def entry_icon(e: Entry, px: int) -> Gtk.Image:
    """A program's picture. Not read yet: an empty place of the same size now, the picture from a thread
    (Gaming > Launchers stood still 2.3 s reading them in a cold VM, Programs' home 2.2 s - 12-09)."""
    key = (e.key, px)
    img = Gtk.Image()
    img.set_size_request(px, px)
    if key in _icon_cache:
        _show_picture(img, e, px, _icon_cache[key])
    else:
        _load_later(key, _picture_paths(e, px), lambda pb: _show_picture(img, e, px, pb))
    return img


def _label(text, css="", wrap=False, lines=0, xalign=0.0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if lines:
            lbl.set_lines(lines)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
    return lbl


def source_label(src) -> str:
    """Arch / CachyOS / EndeavourOS / Chaotic-AUR for a repo package (whose build it is), else Flathub / AUR."""
    if src is not None and src.kind == "pacman" and src.repo:
        return cargo_index.repo_owner(src.repo)
    return SOURCE_LABEL.get(src.kind, src.kind) if src is not None else ""


def _badge(kind: str, installed: bool = False, text: str = "") -> Gtk.Label:
    b = _label(text or SOURCE_LABEL.get(kind, kind), f"src-badge src-{kind}")
    if installed:
        b.get_style_context().add_class("src-installed")
    return b


SHOTS_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plundergear" / "screenshots"


def find_launcher(e: Entry) -> Optional[Gio.DesktopAppInfo]:
    """How to start an installed program: its Flatpak app id, its AppStream launcher, or a
    menu entry its Arch / AUR package put on the system (pacman -Qlq)."""
    inst = e.installed
    if inst is None:
        return None
    ids = ([inst.name + ".desktop"] if inst.kind == "flatpak" else []) + list(e.desktop_ids)
    for d in ids:
        try:
            info = Gio.DesktopAppInfo.new(d)
        except TypeError:
            info = None
        if info is not None and not info.get_nodisplay():
            return info
    if inst.kind in ("pacman", "aur", "github"):
        for f in _package_files(inst.name):
            if f.startswith("/usr/share/applications/") and f.endswith(".desktop"):
                info = Gio.DesktopAppInfo.new_from_filename(f)
                if info is not None and not info.get_nodisplay():
                    return info
    return None


def _package_files(name: str) -> List[str]:
    """What a package installed (pacman -Qlq), read from pacman's own record: no pacman started on the
    window's thread (Gaming's cards ran it for every launcher - 12-09)."""
    import glob
    for d in glob.glob(f"/var/lib/pacman/local/{glob.escape(name)}-*"):
        if os.path.basename(d).rsplit("-", 2)[0] != name:
            continue
        try:
            lines = Path(d, "files").read_text(errors="replace").splitlines()
        except OSError:
            break
        out, section = [], ""
        for ln in lines:
            if ln.startswith("%") and ln.endswith("%"):
                section = ln
            elif ln and section == "%FILES%":
                out.append("/" + ln)
        return out
    try:
        return subprocess.run(["pacman", "-Qlq", name], capture_output=True, text=True,
                              timeout=10).stdout.splitlines()      # lines: a path may have spaces
    except (OSError, subprocess.SubprocessError):
        return []


def _shot_file(url: str) -> Path:
    ext = os.path.splitext(url.split("?")[0])[1][:5] or ".png"
    return SHOTS_DIR / (hashlib.sha1(url.encode()).hexdigest() + ext)


def fetch_shot(url: str) -> Optional[str]:
    """Download a screenshot once (max 8 MB), keep it in ~/.cache/plundergear/screenshots."""
    f = _shot_file(url)
    if f.is_file():
        return str(f)
    try:
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "PlunderGear"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            return None
        tmp = f.with_suffix(f.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(f)
        return str(f)
    except Exception:
        return None


SOURCE_NAME = {"pacman": "Arch Linux - official package", "flatpak": "Flathub", "aur": "AUR - Arch User Repository",
               "github": "GitHub"}


def _brought_along(src: SourceRef) -> list:
    """[name, bytes] of what an Arch / AUR package brought along that nothing else uses (pacman -Rs takes those)."""
    if src.kind not in ("pacman", "aur"):
        return []
    try:
        out = subprocess.run(["pacman", "-Rsp", "--print-format", "%n %s", src.name], capture_output=True,
                             text=True, timeout=20, env={**os.environ, "LC_ALL": "C"}).stdout
        found = [l.split() for l in out.splitlines() if len(l.split()) == 2 and l.split()[0] != src.name]
        from plundergear import drydock
        # the kernel's firmware, the network... may have come in with it: then only the program itself goes
        return [] if any(drydock.vital(n) for n, _b in found) else found
    except (OSError, subprocess.SubprocessError):
        return []


def _remove_warning(srcs) -> str:
    """Said instead of "your files stay" when the computer may not start, show the desktop or get online without it."""
    from plundergear import drydock
    names = [s.name for s in srcs if s.kind in ("pacman", "aur") and drydock.vital(s.name)]
    return i18n.tr("Careful: the computer may not start or get online without {0}.").format(", ".join(names)) if names else ""


def _brought_text(src: SourceRef, extra: list, short: bool = False) -> str:
    """The "also remove" box's words, or "" when there is nothing to offer. short: a line in the list of several."""
    if extra:
        size = sum(int(b) for _n, b in extra if b.isdigit())
        if short:
            hs = human_size(size).replace(" ", "\u00a0")       # "712 KB" never broken in two
            return f"Also what it brought along ({len(extra)} package{'s' if len(extra) > 1 else ''}, {hs})"
        return (f"Also remove what it brought along ({len(extra)} package{'s' if len(extra) > 1 else ''}, "
                f"{human_size(size)} - nothing else uses {'them' if len(extra) > 1 else 'it'})")
    if src.kind == "flatpak":
        return "Also the Flatpak parts no app uses any more" if short else \
            "Also remove the Flatpak parts no app uses any more"
    return ""


def _soft_note(text: str) -> Gtk.Label:
    """A grey note beside a title: wraps in a small window instead of widening the page."""
    lbl = _label(text, "card-note", wrap=True)
    lbl.set_width_chars(10)
    lbl.set_valign(Gtk.Align.CENTER)
    return lbl


def shot_pixbuf(f: str, w: int, h: int):
    """A screenshot fitted into w x h, without the see-through border many Flathub pictures carry (user 12-15:
    the card showed a small picture in a big empty frame)."""
    full = GdkPixbuf.Pixbuf.new_from_file(f)
    if full.get_has_alpha():
        sw = min(240, full.get_width())
        sh = max(1, int(full.get_height() * sw / full.get_width()))
        small = full.scale_simple(sw, sh, GdkPixbuf.InterpType.BILINEAR)
        px, stride, n = small.get_pixels(), small.get_rowstride(), small.get_n_channels()
        rows = [y for y in range(sh) if any(px[y * stride + x * n + 3] > 24 for x in range(sw))]
        cols = [x for x in range(sw) if any(px[y * stride + x * n + 3] > 24 for y in range(sh))] if rows else []
        if rows and cols:
            fx, fy = full.get_width() / sw, full.get_height() / sh
            x0, y0 = int(cols[0] * fx), int(rows[0] * fy)
            x1 = min(full.get_width(), int((cols[-1] + 1) * fx))
            y1 = min(full.get_height(), int((rows[-1] + 1) * fy))
            if (x1 - x0) * (y1 - y0) < full.get_width() * full.get_height() * 0.97:
                full = full.new_subpixbuf(x0, y0, x1 - x0, y1 - y0)
    k = min(w / full.get_width(), h / full.get_height())
    return full.scale_simple(max(1, int(full.get_width() * k)), max(1, int(full.get_height() * k)),
                             GdkPixbuf.InterpType.BILINEAR)


def _rounded(pb, r: float):
    """A picture with rounded corners, as a cairo surface."""
    import cairo
    w, h = pb.get_width(), pb.get_height()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    cr.new_sub_path()
    for cx, cy, a0 in ((w - r, r, -math.pi / 2), (w - r, h - r, 0), (r, h - r, math.pi / 2), (r, r, math.pi)):
        cr.arc(cx, cy, r, a0, a0 + math.pi / 2)
    cr.close_path()
    cr.clip()
    Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
    cr.paint()
    return surf


def _source_logo(kind: str, px: int = 36, repo: str = "") -> Gtk.Widget:
    """The source's logo (Arch / CachyOS / Flathub / our AUR mark); the text badge until one is there."""
    if kind in ("aur", "pacman"):
        owner = cargo_index.repo_owner(repo) if kind == "pacman" and repo else ""
        pb = source_logos.owner_pixbuf(owner, px) if owner else None
        if pb is not None:
            img = Gtk.Image.new_from_pixbuf(pb)
            img.set_size_request(int(px * 1.15), px)
            img.set_tooltip_text(f"{owner} - its own package")
            img.get_style_context().add_class("source-logo")
            return img
        pb = source_logos.aur_pixbuf(px) if kind == "aur" else source_logos.arch_pixbuf(px)
        if pb is not None:
            img = Gtk.Image.new_from_pixbuf(pb)
            img.set_size_request(int(px * 1.15), px)
            img.set_tooltip_text(SOURCE_NAME[kind])
            img.get_style_context().add_class("source-logo")
            return img
    f = source_logos.path(kind)
    if f:
        try:
            img = Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(f, px, px, True))
            img.set_size_request(px + 4, px)
            img.set_tooltip_text(SOURCE_NAME.get(kind, kind))
            img.get_style_context().add_class("source-logo")
            return img
        except GLib.Error:
            pass
    return _badge(kind)


class CargoPage:
    """The whole Cargo area; `widget` goes into the main window's stack."""

    def __init__(self):
        self.index: Optional[Index] = None
        self.aur_results: List[SourceRef] = []
        self._search_id = 0
        self._aur_timer = 0
        self._back_to = "home"
        self._category = None

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.widget = root

        # --- top: title + search
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        top.get_style_context().add_class("cargo-top")
        head = reflow.Flex(spacing=12, folded_spacing=10)   # a narrow window: the chips under the title
        chips = Gtk.Box(spacing=8)
        chips.set_halign(Gtk.Align.START)
        chips.set_valign(Gtk.Align.CENTER)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.title_lbl = _label("Programs", "page-title")
        self.sub_lbl = _label("Our picks, or anything from Arch, Flathub and the AUR", "page-sub")
        titles.pack_start(self.title_lbl, False, False, 0)
        titles.pack_start(self.sub_lbl, False, False, 0)
        head.pack_start(titles, True, True, 0)
        self.installed_btn = Gtk.ToggleButton(label="Installed")
        self.installed_btn.get_style_context().add_class("chip")
        self.installed_btn.set_valign(Gtk.Align.CENTER)
        self.installed_btn.connect("toggled", self._on_installed_toggled)
        chips.pack_end(self.installed_btn, False, False, 0)
        self.sources_btn = Gtk.Button(label="Sources")
        self.sources_btn.get_style_context().add_class("chip")
        self.sources_btn.set_valign(Gtk.Align.CENTER)
        self.sources_btn.set_tooltip_text("Pick where programs come from")
        self.sources_btn.set_sensitive(False)
        self.sources_btn.connect("clicked", lambda *_: self.pick_sources())
        chips.pack_end(self.sources_btn, False, False, 0)
        self.manage_sources = lambda: None       # the window sets it: Updates > Mirrors > Manage
        self.updates_btn = Gtk.ToggleButton(label="Updates")
        self.updates_btn.get_style_context().add_class("chip")
        self.updates_btn.set_valign(Gtk.Align.CENTER)
        self.updates_btn.set_no_show_all(True)
        self.updates_btn.connect("toggled", self._on_updates_toggled)
        chips.pack_end(self.updates_btn, False, False, 0)
        head.pack_end(chips, False, False, 0)
        self.updates: Dict[tuple, tuple] = {}
        self._checking = False
        self._watch_tray()
        top.pack_start(head, False, False, 0)

        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search programs…  (e.g. browser, Discord, video editor)")
        self.search.get_style_context().add_class("cargo-search")
        self.search.connect("search-changed", self._on_search)
        self.search.connect("activate", self._open_first)
        self.search.set_sensitive(False)
        # a spinner at the right end of the box while a search is on its way (typing pause, the AUR asked)
        sov = Gtk.Overlay()
        sov.add(self.search)
        self.search_spin = Gtk.Spinner()
        self.search_spin.set_halign(Gtk.Align.END)
        self.search_spin.set_valign(Gtk.Align.CENTER)
        self.search_spin.set_margin_end(50)       # left of the clear (x) icon
        self.search_spin.set_size_request(20, 20)
        self.search_spin.set_no_show_all(True)
        sov.add_overlay(self.search_spin)
        sov.set_overlay_pass_through(self.search_spin, True)
        self._search_timer = 0
        top.pack_start(sov, False, False, 0)

        root.pack_start(top, False, False, 0)

        # --- body: home / results / detail
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(120)
        overlay = Gtk.Overlay()
        overlay.add(self.stack)
        self.top_btn = Gtk.Button()
        up = Gtk.Image.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON)
        up.set_pixel_size(20)
        up.show()
        self.top_btn.add(up)
        self.top_btn.set_tooltip_text("Back to top")
        self.top_btn.get_style_context().add_class("back-to-top")
        self.top_btn.set_halign(Gtk.Align.END)
        self.top_btn.set_valign(Gtk.Align.END)
        self.top_btn.set_margin_end(36)
        self.top_btn.set_margin_bottom(24)
        self.top_btn.set_no_show_all(True)
        self.top_btn.connect("clicked", self._to_top)
        overlay.add_overlay(self.top_btn)
        root.pack_start(overlay, True, True, 0)
        # programs picked together (user 12-15): a floating bar over the pages while something is picked
        from plundergear.cargo_float import JobCard, PickTray
        self.picks: Dict[str, Entry] = {}
        self.pick_tray = PickTray(self)
        # the Installed list: several selected to remove together (user 12-15)
        self.rm_picks: Dict[str, Entry] = {}
        self.rm_tray = PickTray(self, remove=True)
        for tray in (self.pick_tray, self.rm_tray):
            tray.widget.set_valign(Gtk.Align.END)
            tray.widget.set_margin_bottom(18)
            overlay.add_overlay(tray.widget)
        from plundergear.cargo_float import Lightbox
        self.lightbox = Lightbox(self)
        overlay.add_overlay(self.lightbox.widget)
        self.stack.connect("notify::visible-child", lambda *_a: self.lightbox.is_open() and self.lightbox.close())
        overlay.connect("size-allocate", lambda _w, a: (self.pick_tray.fit(a.width), self.rm_tray.fit(a.width)))
        self._marks: Dict[str, list] = {}         # entry key -> the Mark widgets of its cards on screen
        # what runs now: a floating card under every page (MainWindow packs it), so a Gun deck install shows too
        self.job_card = JobCard(self)
        self.queue_bar = self.job_card.widget
        self._hide_timer = 0
        self.listeners = []        # callables run after the index loads and after every job
        self.system_hooks = []     # callables(kinds) when something else installed / removed (system_watch)
        self._job_ended_at = 0.0
        self.installer = Installer(self)
        # PlunderHub, a terminal, Discover installing or removing: shown here at once (user 12-10)
        try:
            from plundergear.system_watch import SystemWatch
            self.system_watch = SystemWatch(self.system_changed)
            self.system_watch.start()
        except Exception as e:                  # noqa: BLE001
            print("system watch off:", e)
        source_logos.ensure_flathub(lambda: GLib.idle_add(lambda: self._refresh_view() and False))
        source_logos.ensure_cachyos(lambda: GLib.idle_add(lambda: self._refresh_view() and False))
        self._detail_entry: Optional[Entry] = None
        self._picked_source: Dict[str, SourceRef] = {}
        self._last_query = ""
        self.stack.connect("notify::visible-child", lambda *_: self._update_top_btn())

        loading = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        sp = Gtk.Spinner()
        sp.start()
        loading.pack_start(sp, False, False, 0)
        loading.pack_start(_label("Reading the program lists…", "page-sub"), False, False, 0)
        self.stack.add_named(loading, "loading")

        self.home_scroll, self.home_box = self._scroll_box()
        self.stack.add_named(self.home_scroll, "home")
        self.cat_scroll, self.cat_box = self._scroll_box()
        self.stack.add_named(self.cat_scroll, "category")
        self.results_scroll, self.results_box = self._scroll_box()
        self.stack.add_named(self.results_scroll, "results")
        self.detail_scroll, self.detail_box = self._scroll_box()
        self.stack.add_named(self.detail_scroll, "detail")
        # a full-screen or ultrawide window: the program page stays a readable width, centred (user 12-15)
        self.detail_scroll.connect("size-allocate", self._detail_width)
        # pages visible from the start: the lists usually load before Programs is first opened, and a
        # Gtk.Stack ignores a switch to a hidden page (it stayed on "Reading the program lists…")
        for child in self.stack.get_children():
            child.show_all()
        self.stack.set_visible_child_name("loading")

        threading.Thread(target=self._load, daemon=True).start()

    # ------------------------------------------------------------ helpers
    def _visible_adj(self):
        child = self.stack.get_visible_child()
        return child.get_vadjustment() if isinstance(child, Gtk.ScrolledWindow) else None

    def _update_top_btn(self, *_):
        show = False        # the window's own "Back to top" pill does it now, on every page
        if show != self.top_btn.get_visible():     # only on change: no work while scrolling
            self.top_btn.set_visible(show)

    def _to_top(self, *_):
        adj = self._visible_adj()
        if adj:
            adj.set_value(0)

    def _scroll_box(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(8)
        box.set_margin_bottom(110)               # the last cards scroll clear of the floating picks bar
        box.set_margin_start(32)
        box.set_margin_end(32)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        sc.set_overlay_scrolling(False)
        sc.add(box)
        sc.get_vadjustment().connect("value-changed", self._update_top_btn)
        return sc, box

    DETAIL_MAX = 1180

    def _detail_width(self, _w, a):
        most = self.DETAIL_MAX * theme.text_scale_now() / 100
        side = int(max(32, (a.width - most) / 2))
        if side != self.detail_box.get_margin_start():
            def go():
                self.detail_box.set_margin_start(side)
                self.detail_box.set_margin_end(side)
                return False
            GLib.idle_add(go)

    @staticmethod
    def _clear(box):
        for c in box.get_children():
            box.remove(c)

    ROW_W = 420          # program rows: one more column per this many pixels (at text size 100)

    def _flow(self, cols_by_width: bool = False):
        """cols_by_width: program rows - as many columns as fit (user 12-15: one stretched column on a wide window
        left most of each row empty)."""
        f = Gtk.FlowBox()
        if cols_by_width:
            def allocated(w, a):
                col = self.ROW_W * theme.text_scale_now() / 100 + 12
                n = max(1, min(5, int((a.width + 12) // col)))
                if n != w.get_max_children_per_line():
                    GLib.idle_add(lambda: (w.set_min_children_per_line(n), w.set_max_children_per_line(n)) and False)
            f.connect("size-allocate", allocated)
        f.set_selection_mode(Gtk.SelectionMode.NONE)
        f.set_homogeneous(True)
        f.set_min_children_per_line(1)
        f.set_max_children_per_line(6)
        f.set_column_spacing(12)
        f.set_row_spacing(12)
        f.set_valign(Gtk.Align.START)
        return f

    # ------------------------------------------------------------ loading
    def _load(self):
        try:
            ix = load_index()
        except Exception as e:                    # noqa: BLE001 - else "Reading the program lists…" for ever
            print("program lists:", e, flush=True)
            GLib.idle_add(self._load_failed, str(e))
            return
        ix.hide(sources.hidden())
        cached = popularity.load_cached()
        ix.apply_popularity(popularity.Scores(cached))
        GLib.idle_add(self._loaded, ix)
        if not popularity.is_fresh(cached):      # at most once a day, in the background
            try:
                data = popularity.fetch()
            except Exception:                     # offline: keep the old order
                return
            GLib.idle_add(self._popularity_ready, data)

    def _load_failed(self, why: str):
        old = self.stack.get_child_by_name("loading")
        for c in old.get_children():
            old.remove(c)
        old.set_orientation(Gtk.Orientation.VERTICAL)
        old.pack_start(_label("The program lists could not be read", "card-value"), False, False, 0)
        old.pack_start(_label(i18n.Raw(why[:300]), "card-note", wrap=True), False, False, 0)
        b = Gtk.Button(label="Try again")
        b.get_style_context().add_class("accent")
        b.set_halign(Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: (b.set_sensitive(False),
                                         threading.Thread(target=self._load, daemon=True).start()))
        old.pack_start(b, False, False, 6)
        old.show_all()
        return False

    def _reload(self):
        """The program lists again, the page on screen stays."""
        ix = load_index()
        ix.hide(sources.hidden())
        ix.apply_popularity(popularity.Scores(popularity.load_cached()))

        def swap():
            self.index = ix
            self._show_counts()
            self._build_home()
            self.home_box.show_all()
            if self.stack.get_visible_child_name() == "detail":
                self._go_home()                  # its program is of the old lists
            else:
                self._refresh_view()
            self._tell()
            return False
        GLib.idle_add(swap)

    def _popularity_ready(self, data):
        self.index.apply_popularity(popularity.Scores(data))
        if self.stack.get_visible_child_name() == "category" and self._category:
            self.show_category(self._category, scroll=self.cat_scroll.get_vadjustment().get_value())
        return False

    def _loaded(self, ix: Index):
        self.index = ix
        self.search.set_sensitive(True)
        self.sources_btn.set_sensitive(True)
        self._show_counts()

        def home():
            self._build_home()
            self.home_scroll.show_all()           # also when Programs wasn't opened yet (hidden page = no switch)
            self.stack.set_visible_child_name("home")
        warm_icons(self._home_pictures(), 36, home)
        from plundergear import tray as tray_mod
        if tray_mod.check_settings()["start"]:          # the gear's "When the computer starts" (user 12-01)
            self._check_updates()
        self._tell()
        if os.environ.get("PLUNDERGEAR_PICK"):          # dev aid: PLUNDERGEAR_PICK=vlc,gimp (+ _PICK_GO=1 installs them)
            for n in os.environ["PLUNDERGEAR_PICK"].split(","):
                hit = next((x for x in self.index.search(n) if x.installed is None), None)
                if hit is not None and hit.key not in self.picks:
                    self.toggle_pick(hit)
            if os.environ.get("PLUNDERGEAR_PICK_GO"):
                GLib.timeout_add(2500, lambda: (self.install_picks(), False)[1])
        if os.environ.get("PLUNDERGEAR_CATEGORY"):      # dev aid for screenshots
            self.show_category(os.environ["PLUNDERGEAR_CATEGORY"])
        if os.environ.get("PLUNDERGEAR_SCROLL"):        # dev aid: scroll the shown page down
            GLib.timeout_add(800, lambda: self._visible_adj().set_value(float(os.environ["PLUNDERGEAR_SCROLL"])) and False)
        q = os.environ.get("PLUNDERGEAR_SEARCH")
        if q:
            self.search.set_text(q)
            if os.environ.get("PLUNDERGEAR_DETAIL"):
                hits = self.index.search(q)
                if hits:   # after search-changed's own delay
                    GLib.timeout_add(1500, lambda: self.show_detail(hits[0]) and False)
                    if os.environ.get("PLUNDERGEAR_INSTALL"):   # dev aid: press Install / Remove too
                        def press():
                            e = hits[0]
                            if e.installed:
                                self.installer.add(Job("remove", e, e.installed))
                            else:
                                for n in os.environ["PLUNDERGEAR_INSTALL"].split(","):
                                    n, _, kind = n.partition("@")           # "librewolf@flatpak"
                                    x = self.index.search(n)[0]
                                    src = next((s for s in x.sources if s.kind == kind), None) or x.best_source()
                                    self._pick_source(x.key, src)
                                    self._request_install(x, src)   # with its dialogs
                            self._refresh_view()
                            return False
                        GLib.timeout_add(2500, press)
                        if os.environ.get("PLUNDERGEAR_SHOWLOG"):
                            GLib.timeout_add(2700, lambda: self.job_card.details.set_active(True) and False)
        return False

    def _show_counts(self):
        ix = self.index
        hid = sources.hidden() & set(sources.groups(ix.has_flathub))
        if hid:
            self.search.set_placeholder_text(
                f"Search {sum(1 for e in ix.entries if not e.hidden):,} programs and "
                f"{sum(1 for n in ix.pacman if ix.shown_package(n)):,} packages in the sources you picked")
        else:
            self.search.set_placeholder_text(
                f"Search all {len(ix.entries):,} programs and {len(ix.pacman):,} packages - Arch, Flathub and the AUR")
        ctx = self.sources_btn.get_style_context()
        (ctx.add_class if hid else ctx.remove_class)("chip-on")      # lit: some are hidden

    def pick_sources(self):
        """Programs > Sources (user 12-07): what is listed here and installed from."""
        from plundergear import sources_window
        if not self.index or not sources_window.programs(self._parent(), self.index.has_flathub,
                                                         lambda: self.manage_sources()):
            return
        self.index.hide(sources.hidden())
        self.aur_results = []
        self._aur_answered = False
        self._show_counts()
        self._build_home()
        self.home_box.show_all()
        q = self.search.get_text().strip()
        if q and self.stack.get_visible_child_name() == "results" and \
                getattr(self, "_search_scope", "all") == "all":
            self._on_search(self.search)         # searched again: the AUR may be in or out now
        else:
            self._refresh_view()
        self._tell()

    # ------------------------------------------------------------ cards
    def _card(self, e: Entry) -> Gtk.Widget:
        """One program, as a flat row (user 12-15: no empty space): its icon, name and sources, one or two lines
        about it - and on the right a clear "+ Pick" button (a bare + wasn't clear enough) or how it stands. The
        button is part of the row (not laid over it): a narrow window puts it under the text, nothing is cut."""
        ev = Gtk.EventBox()
        ev.set_above_child(False)
        ev.set_can_focus(True)
        card = reflow.Flex(spacing=14, folded_spacing=10)
        frame = Gtk.Box()                         # the look on a box around the Flex (it measures children only)
        frame.get_style_context().add_class("app-row-box")
        frame.pack_start(card, True, True, 0)
        ev.add(frame)
        box = Gtk.Box(spacing=14)
        icon = entry_icon(e, 48)
        icon.set_valign(Gtk.Align.CENTER)
        box.pack_start(icon, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        name = _label(e.name, "app-name")
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_width_chars(6)
        name.set_max_width_chars(22)
        col.pack_start(name, False, False, 0)
        badges = Gtk.Box(spacing=4)
        inst = e.installed
        seen_kinds = []
        best = e.best_source()
        for s in e.sources:                       # one badge per source kind (some apps are two Arch packages)
            if s.kind in seen_kinds:
                continue
            seen_kinds.append(s.kind)
            text = ""
            if s.kind == "pacman":                # whose package: CachyOS / EndeavourOS / Chaotic-AUR build or Arch's
                ref = inst if inst is not None and inst.kind == "pacman" else \
                    best if best is not None and best.kind == "pacman" else s
                text = cargo_index.repo_owner(ref.repo)
            badges.pack_start(_badge(s.kind, inst is not None and inst.kind == s.kind, text), False, False, 0)
        col.pack_start(badges, False, False, 0)
        upd = self._update_of(e)
        if upd or inst:
            st = _label("↑ Update ready" if upd else "✓ Installed", "app-state update" if upd else "app-state ok")
            col.pack_start(st, False, False, 0)
        summary = _label(i18n.whole(e.summary) or "", "app-summary", wrap=True, lines=2)
        summary.set_width_chars(8)
        summary.set_max_width_chars(40)       # else the natural width makes cards too wide
        if summary.get_text():
            col.pack_start(summary, False, False, 0)
        box.pack_start(col, True, True, 0)
        card.pack_start(box, True, True, 0)
        state = self._mark_state(e)
        pill = None
        if state is not None:                     # installed (and not busy): nothing to pick
            from plundergear.cargo_float import Mark
            pill = Gtk.Button()
            pill.get_style_context().add_class("pick-pill")
            inner = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            pill.mark = Mark(state, self._job_frac(e), size=18)
            pill.mark.set_no_show_all(True)
            pill.lbl = Gtk.Label()
            inner.pack_start(pill.mark, False, False, 0)
            inner.pack_start(pill.lbl, False, False, 0)
            pill.add(inner)
            pill.set_valign(Gtk.Align.CENTER)
            pill.card, pill.entry = frame, e
            pill.connect("clicked", lambda *_: self.toggle_rm(e) if e.installed is not None else self.toggle_pick(e))
            card.pack_end(pill, False, False, 0)
            self._marks.setdefault(e.key, []).append(pill)
            self._pill_look(pill, state)

        # the whole row opens the program's page; hover lights it (a Box has no :hover of its own)
        def enter(*_a):
            frame.set_state_flags(Gtk.StateFlags.PRELIGHT, False)

        def leave(_w, ev_):
            if ev_.detail != Gdk.NotifyType.INFERIOR:
                frame.unset_state_flags(Gtk.StateFlags.PRELIGHT)

        def release(_w, ev_):
            if ev_.button != 1:
                return False
            if pill is not None and pill.get_mapped():      # a click on Pick / Select is the button's alone
                rx, ry = ev_.x_root, ev_.y_root              # (it went on to the row: the page opened; user 12-15)
                ox, oy = pill.get_window().get_origin()[-2:]
                a = pill.get_allocation()                   # in its window's coordinates
                if a.x <= rx - ox < a.x + a.width and a.y <= ry - oy < a.y + a.height:
                    return False
            self.show_detail(e)
            return False

        def key(_w, ev_):
            if ev_.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
                self.show_detail(e)
                return True
            return False
        ev.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK |
                      Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        ev.connect("enter-notify-event", enter)
        ev.connect("leave-notify-event", leave)
        ev.connect("button-release-event", release)
        ev.connect("key-press-event", key)
        child = Gtk.FlowBoxChild()
        child.set_can_focus(False)
        child.add(ev)
        return child

    def _pill_look(self, pill, state: str):
        """+ Pick / ✓ Picked / a ring and Installing / a clock and Waiting in line."""
        removing = pill.entry.installed is not None
        words = {"pick": "Select" if removing else "+ Pick", "picked": "✓ Selected" if removing else "✓ Picked",
                 "run": "Removing" if removing else "Installing", "wait": "Waiting in line"}
        pill.lbl.set_text(words.get(state, ""))
        pill.mark.set_state(state, self._job_frac(pill.entry))
        pill.mark.set_visible(state in ("run", "wait"))
        pill.set_sensitive(state in ("pick", "picked"))
        pill.set_tooltip_text("Select it - remove several at once" if removing and state == "pick" else
                              "Selected - click to take it out" if removing and state == "picked" else
                              self._mark_tip(state))
        (pill.get_style_context().add_class if removing else pill.get_style_context().remove_class)("rm")
        for w, cls in ((pill, "on"), (pill.card, "rm-picked" if removing else "picked")):
            ctx = w.get_style_context()
            (ctx.add_class if state == "picked" else ctx.remove_class)(cls)

    # ------------------------------------------------------------ picking several (user 12-15)
    def _job_of(self, e: Entry, action: str = "install"):
        for j in ([self.installer.current] if self.installer.current else []) + self.installer.waiting():
            if j.entry.key == e.key and j.action == action:
                return j
        return None

    def _job_frac(self, e: Entry):
        j = self._job_of(e)
        return getattr(j, "frac", 0.0) if j is not None else 0.0

    def _mark_state(self, e: Entry):
        from plundergear.cargo_float import PICK, PICKED, RUN, WAIT
        j = self._job_of(e)
        if j is not None:
            return RUN if j.state == "running" else WAIT
        if e.installed is not None:
            if not self._installed_view():
                return None
            j = self._job_of(e, "remove")
            if j is not None:
                return RUN if j.state == "running" else WAIT
            return PICKED if e.key in self.rm_picks else PICK
        return PICKED if e.key in self.picks else PICK

    def _installed_view(self) -> bool:
        return bool(getattr(self, "installed_btn", None) and self.installed_btn.get_active())

    # ------------------------------------------------------------ removing several (user 12-15)
    def rm_list(self) -> List[Entry]:
        return list(self.rm_picks.values())

    def rm_source_text(self, e: Entry) -> str:
        return source_label(e.installed) if e.installed is not None else ""

    def toggle_rm(self, e: Entry):
        if e.installed is None or self._job_of(e, "remove") is not None:
            return
        if e.key in self.rm_picks:
            del self.rm_picks[e.key]
        else:
            self.rm_picks[e.key] = e
        self._marks_changed(e.key)
        self.rm_tray.refresh()

    def clear_rm(self):
        keys = list(self.rm_picks)
        self.rm_picks.clear()
        for k in keys:
            self._marks_changed(k)
        self.rm_tray.refresh()

    def remove_selected(self):
        """Remove all: one window lists them, each with its own "also what it brought along", and one box for all."""
        items = [e for e in self.rm_list() if e.installed is not None]
        if not items:
            return
        win = self._parent()
        if win is not None and win.get_window() is not None:
            win.get_window().set_cursor(Gdk.Cursor.new_from_name(win.get_display(), "progress"))

        def work():
            found = [(e, e.installed, _brought_along(e.installed)) for e in items]
            GLib.idle_add(self._ask_remove_many, found)
        threading.Thread(target=work, daemon=True).start()

    def _ask_remove_many(self, found):
        win = self._parent()
        if win is not None and win.get_window() is not None:
            win.get_window().set_cursor(None)
        n = len(found)
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        boxes, ticks = [], []
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for e, src, extra in found:
            row = Gtk.Box(spacing=12)
            row.get_style_context().add_class("rm-row")
            ic = entry_icon(e, 36)
            ic.set_valign(Gtk.Align.START)
            row.pack_start(ic, False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
            col.pack_start(_label(e.name, "pick-row-name"), False, False, 0)
            text = _brought_text(src, extra, short=True)
            cb = None
            if text:
                cb = Gtk.CheckButton(label=text)
                cb.get_child().set_line_wrap(True)
                cb.get_child().set_max_width_chars(56)
                if extra:
                    cb.set_tooltip_text(", ".join(x for x, _b in extra[:40]) + (" …" if len(extra) > 40 else ""))
                col.pack_start(cb, False, False, 0)
                boxes.append(cb)
            else:
                col.pack_start(_label(source_label(src), "card-note"), False, False, 0)
            ticks.append(cb)
            row.pack_start(col, True, True, 0)
            rows.pack_start(row, False, False, 0)
        if len(boxes) > 1:                       # one box for all of them (user 12-15)
            every = Gtk.CheckButton(label="Also remove what they brought along - for all of them")
            every.get_style_context().add_class("rm-all")
            every.set_halign(Gtk.Align.START)
            every.get_child().set_line_wrap(True)
            every.get_child().set_max_width_chars(56)
            busy = {"on": False}

            def all_toggled(b):
                if busy["on"]:
                    return
                busy["on"] = True
                b.set_inconsistent(False)
                for x in boxes:
                    x.set_active(b.get_active())
                busy["on"] = False

            def one_toggled(_b):
                if busy["on"]:
                    return
                busy["on"] = True
                on = sum(x.get_active() for x in boxes)
                every.set_inconsistent(0 < on < len(boxes))
                every.set_active(on == len(boxes))
                busy["on"] = False
            every.connect("toggled", all_toggled)
            for x in boxes:
                x.connect("toggled", one_toggled)
            field.pack_start(every, False, False, 0)
        # many programs: the list scrolls in a box of its own - the question, the box for all and the buttons
        # stay in view, and the window never outgrows a small screen (user 12-15; the welcome window lesson)
        _sw, sh = dialogs.workarea(self._parent())
        k = theme.text_scale_now() / 100
        small = sh < 650 * k                     # a small screen / big text: no row of icons, the list gets the rest
        if small:                                # the window's own scroller takes it all: one scrollbar, not two
            field.pack_start(rows, False, False, 0)
        else:
            lst = dialogs.FitScroller(rows, 600, int(max(150, min(460, sh - 380 * k))))
            lst.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            lst.set_overlay_scrolling(False)
            lst.get_style_context().add_class("settings-scroll")
            field.pack_start(lst, True, True, 0)
        from plundergear.cargo_float import icon_stack
        pics = Gtk.Box(spacing=0, halign=Gtk.Align.CENTER)
        pics.pack_start(icon_stack([entry_icon(e, 40) for e, _s, _x in found[:5]], 8), False, False, 0)
        if n > 5:
            more = _label(f"+{n - 5}", "pick-more")
            more.set_margin_start(6)
            pics.pack_start(more, False, False, 0)
        ok, _ = dialogs.ask(self._parent(), None if small else pics,
                            f"Remove {n} programs?" if n > 1 else f"Remove {found[0][0].name}?",
                            _remove_warning([src for _e, src, _x in found]) or "Your own files and settings stay.",
                            ok=f"Remove all {n}" if n > 1 else "Remove",
                            danger=True, field=field)
        if not ok:
            return
        self.rm_picks.clear()
        for (e, src, _x), cb in zip(found, ticks):
            job = Job("remove", e, src)
            job.with_deps = bool(cb is not None and cb.get_active())
            self.installer.add(job)
        self.rm_tray.refresh()
        self._refresh_view()

    @staticmethod
    def _mark_tip(state: str) -> str:
        return {"pick": "Pick it - install several at once", "picked": "Picked - click to take it out",
                "run": "Installing", "wait": "Waiting in line"}.get(state, "")

    def picks_list(self) -> List[Entry]:
        return list(self.picks.values())

    def icon_for(self, e: Entry, px: int) -> Gtk.Widget:
        return entry_icon(e, px)

    def pick_source_text(self, e: Entry) -> str:
        src = self._picked_source.get(e.key) or e.best_source()
        return source_label(src) if src is not None else ""

    def toggle_pick(self, e: Entry, ask: bool = True):
        if self._job_of(e) is not None or e.installed is not None:
            return
        if e.key in self.picks:
            del self.picks[e.key]
        else:
            if ask and e.key not in self._picked_source:
                src = self._ask_pick_source(e)
                if src is False:
                    return                       # the window was closed: not picked
                if src is not None:
                    self._picked_source[e.key] = src
            self.picks[e.key] = e
        self._marks_changed(e.key)
        if self.stack.get_visible_child_name() == "detail":
            self._refresh_view()                 # its page's Pick button
        self.pick_tray.refresh()
        self._update_top_btn()

    def _ask_pick_source(self, e: Entry):
        """No official Arch package but several other ways (AUR, Flathub, GitHub): which one to pick (user 12-15).
        Returns the source, None (nothing to ask) or False (closed)."""
        if any(s.kind == "pacman" for s in e.sources):
            return None
        best = e.best_source()
        kinds = []
        for s in sorted(e.sources, key=cargo_index.source_rank):
            if s.kind not in [k.kind for k in kinds]:
                kinds.append(best if best is not None and best.kind == s.kind else s)
        if len(kinds) < 2:
            return None
        if best in kinds:                        # the recommended one first, ticked
            kinds.remove(best)
            kinds.insert(0, best)
        choices = [dialogs.Choice(SOURCE_HEAD.get(s.kind, (SOURCE_LABEL.get(s.kind, s.kind), ""))[0],
                                  SOURCE_WHY.get(s.kind, ""), _source_logo(s.kind, 56, s.repo),
                                  tag="RECOMMENDED" if i == 0 else "")
                   for i, s in enumerate(kinds)]
        ok, which = dialogs.ask(self._parent(), entry_icon(e, 64), f"Where should {e.name} come from?",
                                "It has no official Arch package. The recommended way is picked - choose another "
                                "if you like.", ok="Pick it", choices=choices, default=0)
        return kinds[which] if ok else False

    def clear_picks(self):
        keys = list(self.picks)
        self.picks.clear()
        for k in keys:
            self._marks_changed(k)
        self.pick_tray.refresh()
        if self.stack.get_visible_child_name() == "detail":
            self._refresh_view()
        self._update_top_btn()

    def _marks_changed(self, key: str):
        """The cards of this program redraw their Pick button (no page rebuild)."""
        alive = []
        for pill in self._marks.get(key, []):
            if not isinstance(pill.get_toplevel(), Gtk.Window):
                continue                         # a card of a page built over since
            alive.append(pill)
            st = self._mark_state(pill.entry)
            if st is not None:
                self._pill_look(pill, st)
        self._marks[key] = alive

    def install_picks(self):
        """Install all: every pick in the line, in the order picked - the AUR ones ask their questions one by one."""
        picks = self.picks_list()
        self.picks.clear()
        aur = []
        for e in picks:
            src = self._picked_source.get(e.key) or e.best_source()
            if src is None:
                continue
            if src.kind == "aur":
                aur.append((e, src))
            else:
                self._request_install(e, src)
        for e in picks:
            self._marks_changed(e.key)
        self.pick_tray.refresh()
        if aur:
            def work():
                got = [(e, src, cargo_index.aur_variants(src.name)) for e, src in aur]
                GLib.idle_add(lambda: ([self._aur_variant_pick(*x) for x in got], False)[1])
            threading.Thread(target=work, daemon=True).start()
        self._update_top_btn()

    def _fill(self, flow, entries: List[Entry], first: int):
        """The first cards, and all the others when the page is scrolled near its end: the list is never cut, and
        hundreds of cards aren't made for nothing."""
        rest = list(entries)
        st = {"alive": True, "idle": 0}

        def some(n):
            for e in rest[:n]:
                c = self._card(e)
                c.show_all()
                flow.add(c)
            del rest[:n]
        some(first)
        if not rest:
            return
        box = flow.get_parent()
        more = Gtk.Button(label=f"Show {len(rest)} more")
        more.get_style_context().add_class("chip")
        more.set_halign(Gtk.Align.CENTER)
        box.pack_start(more, False, False, 4)
        more.show()

        def batch():
            st["idle"] = 0
            if not st["alive"]:
                return False
            some(12)
            if rest:
                more.set_label(f"Show {len(rest)} more")
                look()
            else:
                more.destroy()
            return False

        def go():
            if st["alive"] and rest and not st["idle"]:
                st["idle"] = GLib.idle_add(batch, priority=GLib.PRIORITY_DEFAULT_IDLE)

        def look(*_a):
            at = more.translate_coordinates(scroller, 0, 0) if st["alive"] and more.get_mapped() else None
            if at is not None and at[1] < scroller.get_allocated_height() * 1.6:       # soon on screen
                go()
        scroller = box.get_ancestor(Gtk.ScrolledWindow)
        adj = scroller.get_vadjustment()
        ids = [adj.connect("value-changed", look), adj.connect("changed", look)]

        def gone(*_a):
            st["alive"] = False
            for i in ids:
                adj.disconnect(i)
            ids.clear()
        more.connect("clicked", lambda *_: go())
        more.connect("destroy", gone)

    def _section(self, title: str, entries: List[Entry], note: str = "", first: int = 24):
        head = reflow.Flex(spacing=10, folded_spacing=2)      # a small window: the note under the title
        head.pack_start(_label(title, "section-title"), False, False, 0)
        if note:
            head.pack_start(_soft_note(note), True, True, 0)
        self._target.pack_start(head, False, False, 0)
        flow = self._flow(True)
        self._target.pack_start(flow, False, False, 0)
        self._fill(flow, entries, first)

    # ------------------------------------------------------------ home
    @staticmethod
    def _card_picks(picks):
        # the card shows real pictures: picks without one (not installed AUR ones) go last
        theme = Gtk.IconTheme.get_default()
        return sorted(picks, key=lambda e: not (e.icon or theme.has_icon(e.icon_name)))[:4]

    def _home_pictures(self):
        groups = self.index.picks_by_category()
        return [e for key, _t in catalog.CATEGORIES
                for e in self._card_picks([e for e in groups.get(key) or [] if not e.hidden])]

    def _build_home(self):
        self._clear(self.home_box)
        self._parts_card()
        self.home_box.pack_start(_label("Browse by category", "section-title", wrap=True), False, False, 0)
        groups = self.index.picks_by_category()
        flow = self._flow()
        flow.set_max_children_per_line(5)
        flow.set_column_spacing(18)                 # more air between the cards (user 12-15)
        flow.set_row_spacing(18)
        for key, title in catalog.CATEGORIES:
            picks = [e for e in groups.get(key) or [] if not e.hidden]
            if not picks:
                continue
            line = catalog.CATEGORY_INFO.get(key, ("", [], []))[0]
            btn = Gtk.Button()
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("app-card")
            btn.get_style_context().add_class("cat-card")
            # user 12-15: the category's own picture first (pictures find the way faster), more air, the
            # programs' icons small at the bottom next to the count
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            head = Gtk.Box(spacing=14)
            pic = icons.lucide(catalog.CATEGORY_ICONS.get(key, "package"), 30)
            pic.get_style_context().add_class("cat-icon")
            pic.set_valign(Gtk.Align.CENTER)
            head.pack_start(pic, False, False, 0)
            cname = _label(title, "cat-name", wrap=True)    # a long name in a small window: two lines
            cname.set_width_chars(8)
            head.pack_start(cname, True, True, 0)
            box.pack_start(head, False, False, 0)
            sub = _label(line, "app-summary", wrap=True, lines=2)
            sub.set_max_width_chars(26)
            box.pack_start(sub, False, False, 0)
            foot = Gtk.Box(spacing=6)
            foot.set_margin_top(6)
            for e in self._card_picks(picks):
                foot.pack_start(entry_icon(e, 22), False, False, 0)
            more = self.index.count_in_category(key)
            n = len(picks) + more
            count = _label(f"{n} programs", "cat-count")
            count.set_tooltip_text(f"{len(picks)} picks" + (f"  ·  {more} more" if more else ""))
            foot.pack_end(count, False, False, 0)
            box.pack_end(foot, False, False, 0)
            btn.add(box)
            btn.connect("clicked", lambda _b, k=key: self.show_category(k))
            child = Gtk.FlowBoxChild()
            child.set_can_focus(False)
            child.add(btn)
            flow.add(child)
        hub = self._hub_category_card()
        if hub is not None:
            flow.add(hub)
        self.home_box.pack_start(flow, False, False, 0)
        self.home_box.show_all()

    def _hub_category_card(self):
        """The last card: PlunderHub (our sister app) - opens its program page, like Gun deck's More…"""
        e = next((x for x in self.index.entries if x.pick and x.pick.id == "plunderhub"), None)
        if e is None:
            return None
        btn = Gtk.Button()
        btn.set_relief(Gtk.ReliefStyle.NONE)
        for c in ("app-card", "cat-card", "hub-cat-card"):
            btn.get_style_context().add_class(c)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        ic = entry_icon(e, 44)
        ic.set_halign(Gtk.Align.START)
        box.pack_start(ic, False, False, 0)
        name = Gtk.Label(xalign=0)
        name.get_style_context().add_class("cat-name")
        name.set_markup('Plunder<span foreground="{}">Hub</span>'.format(theme.P["accent"]))
        box.pack_start(name, False, False, 0)
        sub = _label(i18n.whole(e.summary) or "All your games in one library", "app-summary", wrap=True, lines=2)
        sub.set_max_width_chars(26)
        box.pack_start(sub, False, False, 0)
        box.pack_start(_label("✓ Installed" if e.installed else "Our game launcher  ·  see it",
                              "cat-count"), False, False, 2)
        btn.add(box)
        btn.connect("clicked", lambda *_: self.show_detail(e))
        child = Gtk.FlowBoxChild()
        child.set_can_focus(False)
        child.add(btn)
        return child

    def _parts_card(self):
        """Running from source: the parts PlunderGear needs that aren't here yet, one button for all."""
        missing = requirements.missing_parts()
        no_flathub = "flatpak" not in [p for p, _ in missing] and requirements.flathub_missing()
        if not missing and not no_flathub:
            return
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.get_style_context().add_class("card")
        card.get_style_context().add_class("hint-card")
        card.pack_start(_label("A few parts are missing", "card-value"), False, False, 0)
        lines = [f"•  {p}  -  {why}" for p, why in missing]
        if no_flathub:
            lines.append("•  Flathub  -  the place Flatpak programs come from")
        card.pack_start(_label("\n".join(lines), "card-note", wrap=True), False, False, 2)
        busy = any(j.entry.key == "plundergear-parts" or j.action == "setup-flathub"
                   for j in self.installer.waiting() + ([self.installer.current] if self.installer.current else []))
        btn = Gtk.Button(label="Installing…" if busy else "Install them")
        btn.get_style_context().add_class("accent")
        btn.set_halign(Gtk.Align.START)
        btn.set_sensitive(not busy)
        btn.connect("clicked", lambda *_: self._install_parts(missing, no_flathub))
        card.pack_start(btn, False, False, 6)
        self.home_box.pack_start(card, False, False, 0)

    def _install_parts(self, missing, no_flathub):
        if missing:
            names = [p for p, _ in missing]
            pick = catalog.Pick("plundergear-parts", "PlunderGear parts", "What PlunderGear needs", "packages",
                                [("pacman", names[0])], extra=names[1:])
            e = Entry(key="plundergear-parts", name="PlunderGear parts", pick=pick, icon_name="system-software-install")
            self.installer.add(Job("install", e, SourceRef("pacman", names[0])))
        if no_flathub or (missing and "flatpak" in [p for p, _ in missing]):
            e = Entry(key="setup-flathub", name="Flathub", icon_name="system-software-install")
            self.installer.add(Job("setup-flathub", e, SourceRef("flatpak", "flathub")))
        self._build_home()

    def _back_button_home(self) -> Gtk.Button:
        """Back from the Installed / Updates lists to all programs (not everyone guesses that
        pressing the lit button again does it)."""
        return icons.back_button("Back", self._go_home)

    def _go_home(self):
        self.installed_btn.set_active(False)
        self.updates_btn.set_active(False)
        self.search.set_text("")
        self.stack.set_visible_child_name("home")
        self.home_scroll.get_vadjustment().set_value(0)

    def _back_button(self, target: str) -> Gtk.Button:
        return icons.back_button("Back", lambda: self.stack.set_visible_child_name(target))

    def show_category(self, key: str, scroll: float = 0.0):
        """The page comes at once (title + our picks); the longer 'More in...' list is added in small
        batches while a spinner shows - the window never sits empty, and a click elsewhere stops it."""
        self._category = key
        self._cat_gen = getattr(self, "_cat_gen", 0) + 1
        gen = self._cat_gen
        title = dict(catalog.CATEGORIES).get(key, key)
        line = catalog.CATEGORY_INFO.get(key, ("", [], []))[0]
        self.installed_btn.set_active(False)
        self._clear(self.cat_box)
        self._target = self.cat_box
        self.cat_box.pack_start(self._back_button("home"), False, False, 0)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        head.pack_start(_label(title, "page-title"), False, False, 0)
        head.pack_start(_label(line, "page-sub"), False, False, 0)
        self.cat_box.pack_start(head, False, False, 0)
        picks = [e for e in self.index.picks_by_category().get(key) or [] if not e.hidden]
        if picks:
            self._section("Our picks", picks, "what we would choose")
        more = self.index.in_category(key)
        flow = None
        if more:
            hd = reflow.Flex(spacing=10, folded_spacing=2)
            hd.pack_start(_label(f"More in {title}", "section-title", wrap=True), False, False, 0)
            hd.pack_start(_soft_note(i18n.Raw(str(len(more)))), True, True, 0)
            self.cat_box.pack_start(hd, False, False, 0)
            flow = self._flow(True)
            self.cat_box.pack_start(flow, False, False, 0)
        self.cat_box.show_all()
        self.stack.set_visible_child_name("category")
        self.cat_scroll.get_vadjustment().set_value(0)
        if not more:
            self.cat_scroll.get_vadjustment().set_value(scroll)
            return

        def fill():
            if gen == self._cat_gen:              # no other page was opened meanwhile
                # drawn again further down (something was installed): as many cards as it had
                rows = int(scroll / 60) * max(1, flow.get_max_children_per_line()) if scroll else 0
                self._fill(flow, more, 24 + rows)
                if scroll:
                    GLib.idle_add(lambda: self.cat_scroll.get_vadjustment().set_value(scroll) and False)
            return False
        GLib.idle_add(fill, priority=GLib.PRIORITY_DEFAULT_IDLE)

    # ------------------------------------------------------------ updates (shown here, installed in Dry dock)
    def _update_of(self, e: Entry):
        inst = e.installed
        return self.updates.get((inst.kind, inst.name)) if inst is not None else None

    def _watch_tray(self):
        """The PlunderGear Update widget's Update all (user 12-01): while it runs Dry dock says so (no second
        update on top); when it ends the list here is looked at again - it may have installed them all."""
        from plundergear import tray_update
        self.tray_state = tray_update.tray_state()
        tray_update.app_progress(done=True)      # a window that died mid-update left its line behind
        try:
            tray_update.RUN.mkdir(parents=True, exist_ok=True)
            self._tray_mon = Gio.File.new_for_path(str(tray_update.RUN)).monitor_directory(
                Gio.FileMonitorFlags.NONE, None)
        except GLib.Error:
            return
        self._tray_mon.connect("changed", self._tray_changed)

    def _tray_changed(self, _mon, f, _other, ev):
        from plundergear import tray_update
        name = f.get_basename()
        if name in ("snapshots", "clean.json") and ev in (Gio.FileMonitorEvent.CHANGES_DONE_HINT,
                                                          Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.RENAMED,
                                                          Gio.FileMonitorEvent.MOVED_IN):
            # a panel button took a snapshot / cleaned up: the pages that show it read again (user 12-01)
            for cb in list(getattr(self, "stamp_hooks", [])):
                cb(name)
            return
        if name == "updates-list.txt" and ev in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                                                 Gio.FileMonitorEvent.RENAMED, Gio.FileMonitorEvent.MOVED_IN):
            # the PlunderGear Update widget looked (user 12-06): its list here at once - unless we look ourselves
            got = tray_update.shared_updates()
            if got and not self._checking and got[0] > getattr(self, "last_look", 0):
                self._updates_ready(got[1], shared=True)
            return
        if name not in ("tray-update.json", "updated") or ev not in (
                Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.DELETED,
                Gio.FileMonitorEvent.MOVED_IN, Gio.FileMonitorEvent.RENAMED):
            return
        old, self.tray_state = self.tray_state, tray_update.tray_state()
        if old != self.tray_state:
            self._tell()
        if old == "running" and self.tray_state != "running":
            self._check_updates()
            for cb in list(getattr(self, "stamp_hooks", [])):     # Dry dock: snapshots, history... read again
                cb("updated")

    def _check_updates(self):
        if self._checking:
            return
        self._checking = True
        before = dict(self.updates)
        self.updates_btn.set_label("Checking for updates…")
        self.updates_btn.set_sensitive(False)        # never shown: updates live in Dry dock (user 11-24)
        self._tell()

        def work():
            try:
                res = updates.kept(updates.check(), before)
            except Exception as e:                       # noqa: BLE001 - "Looking…" must not stay for ever
                print("updates:", e, flush=True)
                updates.ERRORS["pacman"] = -1
                res = before
            GLib.idle_add(self._updates_ready, res)

        threading.Thread(target=work, daemon=True).start()

    def _updates_ready(self, res, shared: bool = False):
        self._checking = False
        self.last_look = time.time()
        self.updates = res
        from plundergear import dryrun
        if not shared and not dryrun.ON and not os.environ.get("PLUNDERGEAR_FAKE_UPDATES"):
            from plundergear import tray_update
            tray_update.share_updates(res)      # the panel's PlunderGear Update shows the same at once (user 12-06)
        n = len(res)
        self.update_error = "" if shared else updates.failed()      # nothing found because nothing answered
        self.updates_btn.set_label(f"Updates · {n}" if n else "Couldn't check" if self.update_error else "Up to date")
        self.updates_btn.set_sensitive(bool(n))
        ctx = self.updates_btn.get_style_context()
        (ctx.add_class if n else ctx.remove_class)("chip-update")
        self._refresh_view()
        self._tell()                    # Dry dock shows them too
        return False

    def _on_updates_toggled(self, btn):
        if not self.index:
            return
        if not btn.get_active():
            self._search_for("all")
            if self.stack.get_visible_child_name() == "results":
                self.stack.set_visible_child_name("home")
            return
        self.installed_btn.set_active(False)
        self._search_for("none")          # nothing to search among updates
        self._show_updates()

    def _search_for(self, what: str):
        """The search box: 'all' programs, only the 'installed' ones, or 'none' (hidden on Updates)."""
        self._search_scope = what
        self.search.set_visible(what != "none")
        if what == "installed":
            self.search.set_placeholder_text("Search your installed programs…")
        elif self.index:
            self.search.set_placeholder_text(
                f"Search all {len(self.index.entries):,} programs and {len(self.index.pacman):,} packages - "
                "Arch, Flathub and the AUR")
        self._quiet = True
        self.search.set_text("")
        self._quiet = False

    def _show_updates(self):
        self._clear(self.results_box)
        self._target = self.results_box
        self.results_box.pack_start(self._back_button_home(), False, False, 0)
        progs = [e for e in self.index.installed_entries() if self._update_of(e)]
        shown = {(e.installed.kind, e.installed.name) for e in progs}
        rest = [k for k in self.updates if k not in shown]
        if progs:
            self._section("Programs with an update", progs, f"{len(progs)}")
        elif not rest:                                  # user 12-06: the all-good picture
            from plundergear.calm_art import all_good
            self.results_box.pack_start(all_good("Everything is up to date",
                                                 "Calm waters - no program waits for an update.", "boat"),
                                        False, False, 0)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.get_style_context().add_class("card")
        if rest:
            kinds = {"pacman": 0, "aur": 0, "flatpak": 0}
            for k, _n in rest:
                kinds[k] = kinds.get(k, 0) + 1
            names = dict(SOURCE_LABEL, pacman="the repositories" if cargo_index.repo_owner("") != "Arch" or
                         any(cargo_index.repo_owner(r) != "Arch" for r in cargo_index.repo_list()) else "Arch")
            parts = [f"{n} from {names[k]}" for k, n in kinds.items() if n]
            n = len(rest)
            what = f"{n} part{'s' if n != 1 else ''} of the system"
            card.pack_start(_label((f"…and {n} more part{'s' if n != 1 else ''} of the system" if progs else what),
                                   "card-value"), False, False, 0)
            card.pack_start(_label("Libraries, drivers and other pieces programs are built on (" +
                                   ", ".join(parts) + ").", "card-note", wrap=True), False, False, 0)
        card.pack_start(_label("Install them on the Updates page - all together, so nothing is left half-updated.",
                               "card-note", wrap=True), False, False, 4)
        self.results_box.pack_start(card, False, False, 0)
        self.results_box.show_all()
        self.stack.set_visible_child_name("results")

    def _on_installed_toggled(self, btn):
        if not self.index:
            return
        if btn.get_active():
            self.updates_btn.set_active(False)
            self._search_for("installed")
            self._show_installed("")
        else:
            self.clear_rm()                      # the selection belongs to the Installed list
            if getattr(self, "_search_scope", "all") == "installed":
                self._search_for("all")
            self.stack.set_visible_child_name("home")

    def _show_installed(self, q: str):
        self._clear(self.results_box)
        self._target = self.results_box
        items = self.index.installed_entries()
        if q:
            ql = q.lower()
            items = [e for e in items if ql in e.name.lower() or ql in (e.summary or "").lower()
                     or any(ql in s.name.lower() for s in e.sources)]
        self.results_box.pack_start(self._back_button_home(), False, False, 0)
        if items:
            self._section("Installed programs" if not q else f"Installed programs with “{q}”", items, f"{len(items)}")
        else:
            self.results_box.pack_start(_label(f"No installed program matches “{q}”.", "page-sub"), False, False, 0)
        if q:                                    # bare packages too: they can only be found by their name
            pk = [e for e in self.index.search(q, all_packages=True, limit=20000) if not e.is_app and e.installed]
            if pk:
                self._section("Other packages", pk, "libraries, tools and parts of programs", first=12)
        self.results_box.show_all()
        self.stack.set_visible_child_name("results")

    # ------------------------------------------------------------ search
    def _on_search(self, entry):
        if not self.index or getattr(self, "_quiet", False):
            return
        q = entry.get_text().strip()
        if getattr(self, "_search_scope", "all") == "installed":
            self._show_installed(q)
            return
        if self._aur_timer:
            GLib.source_remove(self._aur_timer)
            self._aur_timer = 0
        if not q:
            self._search_id += 1
            self._busy(False)
            self.stack.set_visible_child_name("home")
            return
        self.installed_btn.set_active(False)
        self._search_id += 1
        self.aur_results = []
        self._aur_answered = False
        self._last_query = q
        self._busy(True)
        # wait for a pause in typing: one search for "firefox", not seven
        if self._search_timer:
            GLib.source_remove(self._search_timer)
        self._search_timer = GLib.timeout_add(200, self._run_search, q, self._search_id)

    def _run_search(self, q, sid):
        self._search_timer = 0
        if sid != self._search_id:
            return False
        self._show_results(q)
        if len(q) >= 3 and "aur" not in sources.hidden():
            self._aur_timer = GLib.timeout_add(250, self._start_aur, q, sid)
        else:
            self._busy(False)
        return False

    def _busy(self, on: bool):
        if on:
            self.search_spin.show()
            self.search_spin.start()
        else:
            self.search_spin.stop()
            self.search_spin.hide()

    def _show_results(self, q: str):
        self._clear(self.results_box)
        self._target = self.results_box
        apps = self.index.search(q, limit=5000)
        if apps:
            self._section("Programs", apps, f"{len(apps)}")
        else:
            from plundergear.calm_art import good_row
            self.results_box.pack_start(good_row(f"Nothing called “{q}” in the sources you picked." if
                                                 sources.hidden() else f"Nothing called “{q}” in Arch or Flathub.",
                                                 "compass"), False, False, 0)
            near = self.index.suggest(q)
            if near:
                b = Gtk.Button(label=f"Did you mean {near}?")
                b.get_style_context().add_class("chip")
                b.set_halign(Gtk.Align.START)
                b.connect("clicked", lambda *_: self.search.set_text(near))
                self.results_box.pack_start(b, False, False, 0)
        # AUR part
        known = {s.name for e in apps for s in e.sources if s.kind == "aur"}
        aur = [s for s in self.aur_results if s.name not in known]
        aur_entries = []
        for s in aur:
            e = self._aur_entry(s)
            if e not in apps and e not in aur_entries:   # an AUR name of a program already shown above
                aur_entries.append(e)
        if aur_entries:
            self._section("From the AUR", aur_entries, "community-made packages", first=12)
        elif getattr(self, "_aur_trouble", "") and "aur" not in sources.hidden():
            self.results_box.pack_start(_label(self._aur_trouble, "card-note", wrap=True), False, False, 0)
        elif not self.aur_results and len(q) >= 3 and "aur" not in sources.hidden() and not getattr(self, "_aur_answered", False):
            self._aur_wait = Gtk.Box(spacing=10)
            sp = Gtk.Spinner()
            sp.start()
            self._aur_wait.pack_start(sp, False, False, 0)
            self._aur_wait.pack_start(_soft_note("Searching the AUR (community-made packages)…"), True, True, 0)
            self.results_box.pack_start(self._aur_wait, False, False, 0)
        # all packages
        pk = [e for e in self.index.search(q, all_packages=True, limit=20000) if not e.is_app]
        if pk:
            self._section("Other packages", pk, "libraries, tools and parts of programs", first=12)
        self.results_box.show_all()
        self.stack.set_visible_child_name("results")

    def _open_first(self, *_):
        """Enter in the search box: the first program found."""
        if not self.index:
            return
        q = self.search.get_text().strip()
        if getattr(self, "_search_scope", "all") == "installed":
            ql = q.lower()
            hits = [e for e in self.index.installed_entries() if ql and (ql in e.name.lower()
                    or any(ql in x.name.lower() for x in e.sources))][:1]
        else:
            hits = (self.index.search(q, limit=1) or self.index.search(q, all_packages=True, limit=1)) if q else []
            if q and not hits and self._last_query == q:
                hits = [self._aur_entry(x) for x in self.aur_results[:1]]
        if hits:
            self.show_detail(hits[0])

    def handle_key(self, ev) -> bool:
        """Keys while Cargo is shown: Ctrl+F search, Esc back / clear."""
        ctrl = bool(ev.state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and ev.keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self.search.grab_focus()
            self.search.select_region(0, -1)
            return True
        if ev.keyval == Gdk.KEY_Escape and self.search.has_focus():
            # out of the box (the text stays): the hint shows again when it is empty
            self.widget.get_toplevel().set_focus(None)
            return True
        if ev.keyval == Gdk.KEY_Escape:
            name = self.stack.get_visible_child_name()
            if name == "detail":
                self.stack.set_visible_child_name(self._back_to)
                return True
            if name == "category":
                self.stack.set_visible_child_name("home")
                return True
            if self.search.get_text():
                self.search.set_text("")
                return True
            if self.installed_btn.get_active() or self.updates_btn.get_active():
                self._go_home()
                return True
        return False

    def go_back(self) -> bool:
        """The mouse's back button inside Cargo: program page -> where it came from -> all programs.
        False when there is nothing to go back to here (the window then goes to the previous page)."""
        name = self.stack.get_visible_child_name()
        if name == "detail":
            self.stack.set_visible_child_name(self._back_to)
            return True
        if name in ("category", "results") or self.installed_btn.get_active() or self.updates_btn.get_active():
            self._go_home()
            return True
        return False

    def _start_aur(self, q, sid):
        self._aur_timer = 0

        def work():
            trouble = ""
            try:
                res = aur_search(q)
            except cargo_index.TooMany:
                res, trouble = [], "The AUR has too many packages for this - type a longer word to search it too."
            except Exception:                            # offline / AUR down
                res, trouble = [], "The AUR didn't answer, so its programs aren't listed here."
            GLib.idle_add(self._aur_done, q, sid, res, trouble)

        threading.Thread(target=work, daemon=True).start()
        return False

    def _aur_done(self, q, sid, res, trouble=""):
        if sid != self._search_id or self.search.get_text().strip() != q:
            return False
        self._busy(False)
        self._aur_answered, self._aur_trouble = True, trouble
        self.aur_results = res
        if self.stack.get_visible_child_name() == "results":
            self._show_results(q)
        return False

    def _aur_entry(self, s: SourceRef) -> Entry:
        e = self.index.by_pkg.get(s.name)
        if e:
            return e
        e = Entry(key="aur:" + s.name, name=s.name, summary=getattr(s, "description", ""),
                  sources=[s], is_app=False)
        e.borrowed_icon = self.index.icon_for_package(s.name)
        return e

    # ------------------------------------------------------------ detail
    def show_detail(self, e: Entry, keep_back: bool = False):
        if self.lightbox.is_open():
            self.lightbox.close()
        if not keep_back:
            self._back_to = self.stack.get_visible_child_name()
        self._detail_entry = e
        box = self.detail_box
        self._clear(box)
        box.pack_start(self._back_button(self._back_to), False, False, 0)

        # user 12-15: a hero on top - the icon, the name, what it is, and the buttons right there (no scrolling)
        best = e.best_source()
        job = self.installer.find(e)
        remembered = self._picked_source.get(e.key)
        self._chosen = ((job.source if job else None) or e.installed
                        or (remembered if remembered in e.sources else None) or best)
        hero = reflow.Flex(spacing=24, folded_spacing=18)
        hero_frame = Gtk.Box()                    # the look on a box around the Flex (it measures children only)
        hero_frame.get_style_context().add_class("detail-hero")
        hero_frame.pack_start(hero, True, True, 0)
        who = Gtk.Box(spacing=22)
        win = self._parent()
        narrow = win is not None and win.get_style_context().has_class("pg-narrow")
        icon = entry_icon(e, 64 if narrow else 104)          # a small window: a smaller icon, still beside the name
        if narrow:
            who.set_spacing(14)
        icon.get_style_context().add_class("detail-icon")
        icon.set_valign(Gtk.Align.CENTER)
        icon.set_halign(Gtk.Align.START)
        who.pack_start(icon, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        name = _label(e.name, "detail-name", wrap=True)
        name.set_width_chars(8)
        t.pack_start(name, False, False, 0)
        if e.summary:
            sub = _label(i18n.whole(e.summary), "detail-sub", wrap=True)
            sub.set_width_chars(8)
            t.pack_start(sub, False, False, 0)
        meta = Gtk.Box(spacing=6)               # the sources' badges: short, one row fits any window
        meta.set_margin_top(6)
        kinds = []
        for src in e.sources:
            if src.kind not in kinds:
                kinds.append(src.kind)
                meta.pack_start(_badge(src.kind, e.installed is not None and e.installed.kind == src.kind,
                                       source_label(src) if src.kind == "pacman" else ""), False, False, 0)
        t.pack_start(meta, False, False, 0)
        if e.developer:
            dev = _label(i18n.made(lambda: i18n._("by {name}", name=e.developer)), "detail-dev")
            dev.set_ellipsize(Pango.EllipsizeMode.END)
            dev.set_width_chars(6)
            t.pack_start(dev, False, False, 0)
        who.pack_start(t, True, True, 0)
        hero.pack_start(who, True, True, 0)
        actions = self._detail_actions(e)
        actions.set_valign(Gtk.Align.CENTER)
        hero.pack_end(actions, False, False, 0)
        box.pack_start(hero_frame, False, False, 0)

        # sources: no box around them, each way a card with a round choice mark
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.pack_start(_label("WHERE IT COMES FROM", "card-title"), False, False, 0)
        group = None
        # what is ticked (set above): the source being installed / installed from, else the user's own
        # last pick for this program (a redraw during an install must not jump back to "recommended")
        # one card per source, side by side (a lit border = the one Install uses)
        # side by side when there is room, under each other in a small window (user 12-15)
        opts = Gtk.FlowBox()
        opts.set_selection_mode(Gtk.SelectionMode.NONE)
        opts.set_homogeneous(True)
        opts.set_min_children_per_line(1)
        opts.set_max_children_per_line(min(3, len(e.sources)))
        opts.set_column_spacing(12)
        opts.set_row_spacing(12)
        for s in e.sources:
            rb = Gtk.RadioButton.new_from_widget(group)
            group = group or rb
            rb.set_mode(False)                        # a whole card, not a little round dot
            rb.get_style_context().add_class("src-option")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            top = Gtk.Box(spacing=12)
            logo = _source_logo(s.kind, 44, s.repo if s.kind == "pacman" else "")
            logo.set_valign(Gtk.Align.CENTER)
            top.pack_start(logo, False, False, 0)
            head, colour = SOURCE_HEAD.get(s.kind, (SOURCE_LABEL.get(s.kind, s.kind), "#ffffff"))
            owner = cargo_index.repo_owner(s.repo) if s.kind == "pacman" else ""
            if owner and owner != "Arch":                # CachyOS' / EndeavourOS' own build, not Arch's
                head = (f"Prebuilt from the AUR ({owner})" if owner == "Chaotic-AUR" else
                        f"Official {owner} package" if owner in ("CachyOS", "EndeavourOS", "Garuda", "Manjaro", "Artix")
                        else f"Package from {owner}")
            hl = Gtk.Label(xalign=0)
            hl.set_markup(f'<span foreground="{colour}">{GLib.markup_escape_text(head)}</span>')
            hl.get_style_context().add_class("src-head")
            hl.set_line_wrap(True)
            hl.set_width_chars(10)
            hl.set_max_width_chars(18)
            top.pack_start(hl, True, True, 0)
            from plundergear.cargo_float import SelDot
            dot = SelDot()
            dot.set_valign(Gtk.Align.START)
            top.pack_end(dot, False, False, 0)
            rb.connect("toggled", lambda b, d=dot: d.set_on(b.get_active()))
            inner.pack_start(top, False, False, 0)
            tags = Gtk.Box(spacing=6)
            if s is best:
                tags.pack_start(_label("RECOMMENDED", "src-tag"), False, False, 0)
            if s.installed:
                tags.pack_start(_label("INSTALLED", "src-tag src-tag-on"), False, False, 0)
            if s.kind == "aur" and s.out_of_date:
                tags.pack_start(_label("OUT OF DATE", "src-tag src-tag-warn"), False, False, 0)
            if tags.get_children():
                inner.pack_start(tags, False, False, 0)
            ver = s.version.split(":", 1)[-1]          # no pacman epoch ("1:") on screen
            line = s.name + (f"  ·  {ver}" if ver else "") + (f"  ·  {human_size(s.size)}" if s.size else "")
            nl = _label(line, "src-pkg", wrap=True)
            nl.set_width_chars(12)
            nl.set_max_width_chars(26)
            inner.pack_start(nl, False, False, 0)
            note = SOURCE_WHY.get(s.kind, SOURCE_TEXT.get(s.kind, ""))
            if owner and owner != "Arch":
                note = ("Built by Chaotic-AUR from an AUR recipe, updated with your system." if owner == "Chaotic-AUR"
                        else f"Built by {owner} ({s.repo}), updated with your system.")
            if s.kind == "aur" and s.votes:
                note += f"  {s.votes} votes."
            nt = _label(note, "card-note", wrap=True)
            nt.set_width_chars(12)
            nt.set_max_width_chars(26)
            inner.pack_start(nt, False, False, 0)
            rb.add(inner)
            rb.set_active(s is self._chosen)
            dot.set_on(s is self._chosen)
            rb.set_sensitive(job is None)          # while it installs, the choice can't change anything
            rb.connect("toggled", lambda b, src=s, key=e.key: b.get_active() and self._pick_source(key, src))
            fc = Gtk.FlowBoxChild()
            fc.set_can_focus(False)
            fc.add(rb)
            opts.add(fc)
        card.pack_start(opts, False, False, 0)
        if e.pick and e.pick.note:
            card.pack_start(_label(e.pick.note, "card-note", wrap=True), False, False, 0)
        box.pack_start(card, False, False, 0)

        if e.screenshots:
            shots = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            shots.pack_start(_label("SCREENSHOTS", "card-title"), False, False, 0)
            shots.pack_start(self._screenshot_strip(e), False, False, 0)
            box.pack_start(shots, False, False, 0)

        if e.description:
            d = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            d.pack_start(_label("ABOUT THIS PROGRAM", "card-title"), False, False, 0)
            desc = _label(i18n.whole(e.description), "app-desc", wrap=True)
            desc.set_max_width_chars(90)              # a comfortable line length on a wide window
            d.pack_start(desc, False, False, 0)
            if e.homepage:
                link = Gtk.Button()
                inner = Gtk.Box(spacing=8)
                inner.pack_start(icons.lucide("globe", 16), False, False, 0)
                inner.pack_start(Gtk.Label(label="Website"), False, False, 0)
                link.add(inner)
                link.get_style_context().add_class("chip")
                link.get_style_context().add_class("web-chip")
                link.set_tooltip_text(e.homepage)
                link.set_halign(Gtk.Align.START)
                link.connect("clicked", lambda *_a, u=e.homepage: Gtk.show_uri_on_window(self._parent(), u, 0))
                d.pack_start(link, False, False, 4)
            box.pack_start(d, False, False, 0)
        box.show_all()
        self.stack.set_visible_child_name("detail")
        self.detail_scroll.get_vadjustment().set_value(0)

    # ------------------------------------------------------------ install / remove
    def _pick_source(self, key: str, src: SourceRef):
        """Its page's source cards: also what a pick installs (user 12-15: Pick, then Flathub -> Flathub)."""
        self._chosen = src
        self._picked_source[key] = src
        if key in self.picks:
            self.pick_tray.refresh()

    def _detail_actions(self, e: Entry) -> Gtk.Widget:
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)   # the hero's right side
        job = self.installer.find(e)
        inst = e.installed
        if job is not None:
            text = ("Waiting in line…" if job.state == "waiting" else
                    ("Installing…" if job.action == "install" else "Removing…"))
            actions.pack_start(_label(text, "app-state"), False, False, 0)
            if job.state == "waiting":
                b = Gtk.Button(label="Take out of the line")
                b.get_style_context().add_class("chip")
                b.connect("clicked", lambda *_: (self.installer.remove_waiting(job), self._refresh_view()))
                actions.pack_start(b, False, False, 0)
        elif inst:
            launcher = find_launcher(e)
            if launcher is not None:
                op = Gtk.Button(label="Open")
                op.get_style_context().add_class("accent")
                op.get_style_context().add_class("hero-action")
                op.connect("clicked", lambda *_: self._open(launcher))
                actions.pack_start(op, False, False, 0)
            upd = self._update_of(e)
            if upd:
                from plundergear.drydock_page import version_markup
                lbl = _label("", "app-state update")
                lbl.set_markup("↑ Update ready:  " + version_markup(*upd))
                actions.pack_start(lbl, False, False, 0)
                actions.set_tooltip_text("Updates are installed together, on the Updates page.")
            # (installed + where from: the source card above says it with its INSTALLED tag)
            rm = Gtk.Button(label="Remove")
            rm.get_style_context().add_class("danger")
            rm.get_style_context().add_class("hero-action")
            rm.connect("clicked", lambda *_: self._ask_remove(e, inst))
            actions.pack_start(rm, False, False, 0)
        else:
            install = Gtk.Button(label="Install")
            install.get_style_context().add_class("accent")
            install.get_style_context().add_class("hero-action")
            install.connect("clicked", lambda *_: self._request_install(e, self._chosen))
            actions.pack_start(install, False, False, 0)
            # or with others, all at once (user 12-15)
            on = e.key in self.picks
            pk = Gtk.Button(label="✓ Picked" if on else "+ Pick")
            pk.get_style_context().add_class("chip")
            pk.get_style_context().add_class("hero-action")
            if on:
                pk.get_style_context().add_class("picked-chip")
            pk.set_tooltip_text("Picked - click to take it out" if on else
                                "Pick it with others and install them all at once")
            # its page already shows where it comes from: that one is picked, no question
            pk.connect("clicked", lambda *_: (self._chosen and self._picked_source.__setitem__(e.key, self._chosen),
                                              self.toggle_pick(e, ask=False)))
            actions.pack_start(pk, False, False, 0)
        return actions

    def _open(self, launcher: Gio.DesktopAppInfo):
        try:
            launcher.launch([], Gdk.Display.get_default().get_app_launch_context())
        except GLib.Error as err:
            dialogs.ask(self._parent(), None, "It did not start", str(err), ok="OK")

    def _parent(self):
        win = self.widget.get_toplevel()
        return win if isinstance(win, Gtk.Window) else None

    @staticmethod
    def _picture(pb) -> Gtk.Image:
        return Gtk.Image.new_from_pixbuf(pb) if pb is not None else Gtk.Image()

    def _helper_pick(self, pick_id: str):
        e = next((x for x in self.index.entries if x.pick and x.pick.id == pick_id), None)
        return (e, e.best_source()) if e else (None, None)

    def _wait_cursor(self, on: bool):
        win = self._parent()
        if win is not None and win.get_window() is not None:
            win.get_window().set_cursor(Gdk.Cursor.new_from_name(win.get_display(), "progress") if on else None)

    def _request_install(self, e: Entry, src: Optional[SourceRef], picked: bool = False, asked: bool = False):
        if src is None:
            return
        if src.kind == "aur" and not picked and not asked:
            # 0. user 11-30: the AUR often has the program several ways (foo, foo-bin, foo-git ...) - pick one
            asking = self.__dict__.setdefault("_asking", set())
            if e.key in asking:                  # the button was pressed again while the AUR is being asked
                return
            asking.add(e.key)
            self._wait_cursor(True)

            def work():
                vs = cargo_index.aur_variants(src.name)

                def then():
                    asking.discard(e.key)
                    self._wait_cursor(False)
                    return self._aur_variant_pick(e, src, vs)
                GLib.idle_add(then)
            threading.Thread(target=work, daemon=True).start()
            return
        if src.kind == "aur":
            # 1. once: what the AUR is
            if not settings.get("aur_warned"):
                ok, _ = dialogs.ask(
                    self._parent(), self._picture(source_logos.aur_pixbuf(88)),
                    "Made by the community",
                    "AUR programs are made by Arch users, not by Arch. Popular ones are the safest.",
                    ok="Got it")
                if not ok:
                    return
                settings.set("aur_warned", True)
            # 2. a helper to install AUR programs with - pick one, yay ticked
            helper_names = {"yay", "yay-bin", "paru", "paru-bin"}
            if not aur_helper() and src.name not in helper_names and not self._helper_queued():
                ye, _ = self._helper_pick("yay")
                pe, _ = self._helper_pick("paru")
                choices = [dialogs.Choice("yay", "Simple and the most used", entry_icon(ye, 64)),
                           dialogs.Choice("paru", "Fast, shows what it builds", entry_icon(pe, 64))]
                ok, which = dialogs.ask(
                    self._parent(), None,
                    "First, a helper",
                    f"AUR programs need a small helper. Pick one - it comes first, then {e.name}.",
                    ok="Install", choices=choices, default=0,
                    ok_for=lambda i: f"Install {('yay', 'paru')[i]} and {e.name}")
                if not ok:
                    return
                he, hs = self._helper_pick(("yay", "paru")[which])
                if he and hs:
                    self.installer.add(Job("install", he, hs))
        job = Job("install", e, src)
        job.aur_picked = picked and src.kind == "aur"
        self.installer.add(job)
        self._refresh_view()

    def _aur_variant_pick(self, e: Entry, src: SourceRef, vs: List[SourceRef]):
        """The AUR's packages of this program as a list, the recommended one ticked; only one -> no window."""
        if len(vs) < 2:
            # no answer: asked=True, or it would ask again and again without an end (99 times a second, 01-01)
            self._request_install(e, vs[0] if vs else src, picked=bool(vs), asked=True)
            return False
        base = cargo_index.aur_base(src.name)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_size_request(dialogs.screen_width(600, None, 140), -1)
        chosen = {"s": vs[0]}
        first = None
        for i, s in enumerate(vs):
            kind = cargo_index.variant_kind(base, s.name)
            kname, icon = cargo_index.VARIANT_KIND.get(kind, (kind.capitalize() or "Package", "package-x-generic-symbolic"))
            rb = Gtk.RadioButton.new_from_widget(first)
            rb.set_mode(False)                       # the whole card is the button, no dot
            rb.get_style_context().add_class("variant-card")
            first = first or rb
            row = Gtk.Box(spacing=14)
            img = icons.theme_image(icon, Gtk.IconSize.LARGE_TOOLBAR)
            img.set_pixel_size(22)
            img.get_style_context().add_class("variant-badge")
            img.set_valign(Gtk.Align.CENTER)
            row.pack_start(img, False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            head = Gtk.Box(spacing=8)
            head.pack_start(_label(kname, "variant-kind"), False, False, 0)
            for show, text, css in ((i == 0, "RECOMMENDED", "news-tag news-tag-new"),
                                    (s.installed, "INSTALLED", "src-tag src-tag-on"),
                                    (s.out_of_date, "OUT OF DATE", "src-tag src-tag-warn")):
                if show:
                    tag = _label(text, css)
                    tag.set_valign(Gtk.Align.CENTER)
                    head.pack_start(tag, False, False, 0)
            col.pack_start(head, False, False, 0)
            what = cargo_index.VARIANT_TEXT.get(kind) or getattr(s, "description", "") or ""
            col.pack_start(_label(what, "card-note", wrap=True), False, False, 0)
            col.pack_start(_label(s.name, "variant-pkg"), False, False, 0)
            row.pack_start(col, True, True, 0)
            nums = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            nums.set_valign(Gtk.Align.CENTER)
            ver = s.version if len(s.version) <= 16 else s.version[:15] + "…"
            v = _label(ver, "variant-num", xalign=1.0)
            v.set_tooltip_text(s.version)
            nums.pack_start(v, False, False, 0)
            nums.pack_start(_label(f"{s.votes} vote{'s' if s.votes != 1 else ''}", "card-note", xalign=1.0),
                            False, False, 0)
            row.pack_end(nums, False, False, 0)
            rb.add(row)
            rb.connect("toggled", lambda b, s=s: b.get_active() and chosen.update(s=s))
            box.pack_start(rb, False, False, 0)
        box.show_all()
        ok, _i = dialogs.ask(self._parent(), self._picture(source_logos.aur_pixbuf(64)),
                             f"{e.name}: which one?",
                             f"The AUR has it {len(vs)} ways. The recommended one is picked - choose another if you "
                             "like.",
                             ok="Install", field=box)
        if ok:
            self._request_install(e, chosen["s"], picked=True)
        return False

    def _helper_queued(self) -> bool:
        cur = [self.installer.current] if self.installer.current else []
        return any(j.source is not None and j.source.name in ("yay", "yay-bin", "paru", "paru-bin")
                   for j in self.installer.waiting() + cur)

    def _ask_remove(self, e: Entry, src: SourceRef):
        # what it brought along and nothing else needs (pacman -Rs would take those too) - offered, not ticked
        if getattr(self, "_rm_asking", False):
            return
        self._rm_asking = True
        self._wait_cursor(True)

        def work():                              # pacman can take seconds on a busy computer
            try:
                extra = _brought_along(src)
            finally:
                self._rm_asking = False
            GLib.idle_add(lambda: (self._wait_cursor(False), self._ask_remove_one(e, src, extra), False)[2])
        threading.Thread(target=work, daemon=True).start()

    def _ask_remove_one(self, e: Entry, src: SourceRef, extra: list):
        box = None
        text = _brought_text(src, extra)
        if text:
            box = Gtk.CheckButton(label=text)
            box.set_active(False)
            box.set_halign(Gtk.Align.CENTER)
            if extra:
                box.set_tooltip_text(", ".join(n for n, _b in extra[:40]) + (" …" if len(extra) > 40 else ""))
        ok, _ = dialogs.ask(self._parent(), entry_icon(e, 72), f"Remove {e.name}?",
                            _remove_warning([src]) or "Your own files and settings stay.", ok="Remove", danger=True,
                            field=box)
        if not ok:
            return
        job = Job("remove", e, src)
        job.with_deps = bool(box and box.get_active())
        self.installer.add(job)
        self._refresh_view()

    def _refresh_view(self):
        """Redraw what is on screen so buttons and badges show the new state."""
        if not self.index:
            return
        name = self.stack.get_visible_child_name()
        if name == "detail" and self._detail_entry is not None:
            adj = self.detail_scroll.get_vadjustment().get_value()
            self.show_detail(self._detail_entry, keep_back=True)
            self.detail_scroll.get_vadjustment().set_value(adj)
        elif name == "category" and self._category:
            self.show_category(self._category, scroll=self.cat_scroll.get_vadjustment().get_value())
        elif name == "results":
            adj = self.results_scroll.get_vadjustment().get_value()
            if self.updates_btn.get_active():
                self._show_updates()
            elif self.installed_btn.get_active():
                self._show_installed(self.search.get_text().strip())
            elif self._last_query:
                self._show_results(self._last_query)
            self.results_scroll.get_vadjustment().set_value(adj)

    # listener (main thread)
    def _tell(self):
        for cb in list(self.listeners):
            try:
                cb()
            except Exception as e:      # one page's bug must not stop the queue's UI
                print("listener:", e)

    def queue_changed(self):
        self.job_card.queue_changed()
        self._tell()

    def job_started(self, job: Job):
        if self._hide_timer:
            GLib.source_remove(self._hide_timer)
            self._hide_timer = 0
        if job.action == "update":
            from plundergear import tray_update
            tray_update._app_done.clear()           # a new run: nothing of it is in yet
            tray_update.app_progress("Getting ready", 0.0)
        self.job_card.start(job)
        self._marks_changed(job.entry.key)
        self._refresh_view()
        self._tell()

    def job_step(self, job: Job, text, frac):
        if text:                            # the Reinstall page reads what a job is doing now
            job.step_text = text
        if job.action == "update":         # the panel widget shows it too (user 12-01)
            from plundergear import tray_update
            tray_update.app_progress(text, frac)
        self.job_card.step_to(job, text, frac)
        if job.action == "install":
            self._marks_changed(job.entry.key)     # the card's ring fills too

    def job_log(self, job: Job, line: str):
        if job.action == "update":         # a package went in: the lists fade it out (user 12-09)
            from plundergear.installer import updated_name
            name = updated_name(line)
            if name and name not in job.updated:
                job.updated.append(name)
                from plundergear import tray_update
                tray_update.app_progress(done=name)
                for cb in list(getattr(self, "updated_hooks", [])):
                    cb(job, name)
        self.job_card.add_log(line)

    def system_changed(self, kinds):
        """Something else installed or removed programs (or Proton): what is installed is read again, every page
        that shows it redraws. Our own job's end is already handled (job_finished) - not twice."""
        if self.index is None or self.installer.current is not None:
            return
        if time.monotonic() - self._job_ended_at < 5:
            return
        if kinds & {"packages", "flatpak"}:
            def work():
                from plundergear.cargo_index import load_flatpak_installed, load_pacman_installed
                got = (load_pacman_installed(), load_flatpak_installed())
                GLib.idle_add(lambda: (self._system_apply(kinds, *got), False)[1])
            threading.Thread(target=work, daemon=True).start()
        else:
            self._system_apply(kinds, None, None)

    def _system_apply(self, kinds, installed, fp):
        if installed is not None and self.index is not None:
            self.index.refresh_installed(installed, fp)
            if self.aur_results:
                for r in self.aur_results:
                    r.installed = r.name in installed
            if self.updates and not self._checking:
                self._check_updates()            # an update elsewhere may have installed them
            self._refresh_view()
        for cb in list(self.system_hooks):
            try:
                cb(kinds)
            except Exception as e:      # noqa: BLE001
                print("system hook:", e)
        self._tell()

    def job_finished(self, job: Job):
        self._job_ended_at = time.monotonic()
        if job.action == "update":
            from plundergear import tray_update
            tray_update.app_progress(done=True)
        for cb in list(getattr(self, "finished_hooks", [])):     # pages that want the outcome (Dry dock)
            cb(job)
        if job.entry.key in ("plundergear-parts", "setup-flathub") and job.state == "done":
            # new program lists / pictures: read everything again (the cache sees the new files)
            self.stack.set_visible_child_name("loading")
            threading.Thread(target=self._load, daemon=True).start()
            self.job_card.finish(job, True, "PlunderGear parts installed" if job.entry.key == "plundergear-parts"
                                 else "Flathub is ready", "Reading the program lists again…")
            return
        self.index.refresh_installed()
        if job.action == "sources" or (job.action == "firstaid" and ("cachyos" in job.target)):
            threading.Thread(target=self._reload, daemon=True).start()     # other package lists now
        if self.aur_results:                        # AUR search hits live outside the index: their state too
            from plundergear.cargo_index import load_pacman_installed
            have = load_pacman_installed()
            for r in self.aur_results:
                r.installed = r.name in have
        prog = job.entry.name                             # whole texts: a lone word can't be translated
        did = {"install": f"Installed: {prog}", "layers": f"Added: {prog}"}.get(job.action, f"Removed: {prog}")
        didnt = {"install": f"Not installed: {prog}", "proton": f"Not installed: {prog}", "fix": f"Not fixed: {prog}",
                 "layers": f"Not added: {prog}"}.get(job.action, f"Not removed: {prog}")
        done_title = {"fix": f"Fixed: {prog}",
                      "proton": f"✓ {job.release.tag if job.release else job.entry.name} is in your launchers"}
        done_text = {"install": "Ready to use - find it in your app launcher.",
                     "fix": "Some fixes take effect at the next login.",
                     "proton": job.message or "Restart Steam so it lists it.",
                     "proton-remove": "Taken out of every launcher.",
                     "layers": job.message or "Switch it on in the game's launch options, as usual.",
                     "layers-remove": "Your Flatpak launchers no longer have it."}
        done_title.update({"update": "✓ System updated", "clean": "✓ Cleaned up",
                           "mirrors": "✓ The fastest mirrors are in place",
                           "sources": "✓ Package sources and servers changed", "snapper-setup": "✓ Snapshots are on",
                           "snapper-restore": f"✓ Back to {job.entry.name}",
                           "service": f"✓ {job.entry.name} restarted", "config": "✓ Settings file sorted",
                           "firmware": f"✓ {job.entry.name} updated",
                           "holds": f"✓ Drive changes done ({len(job.items)})" if job.items else "✓ Drive changes done",
                           "sectors": ("✓ Bad sectors handled" if job.how == "fix" else "✓ The drive was read"),
                           "tweaks": f"✓ {len(job.changes)} setting{'s' if len(job.changes) != 1 else ''} changed",
                           "firstaid": "✓ Done: " + job.entry.name.replace("First aid: ", "").rstrip("?")})
        done_text.update({"update": "The Updates page tells you if a restart is needed.",
                          "clean": job.message or "Clean-up shows what is left.",
                          "mirrors": "Updates come from the quickest servers now.",
                          "sources": "Programs and Updates use them from now on.",
                          "snapper-setup": "A snapshot is taken before and after every update.",
                          "snapper-restore": "Restart now to finish.",
                          "service": "Fix it checks it again.", "config": "Yours is kept as .plundergear-bak if replaced.",
                          "firmware": "Some devices finish it at the next restart.",
                          "holds": job.message or "Drives shows them as they are now.",
                          "sectors": job.message or "The window shows what was found.",
                          "tweaks": "Some need a restart - System says which.",
                          "firstaid": ("Restart and pick it in the boot menu." if job.target.startswith("kernel:install")
                                       else "First aid checks again.")})
        if job.action == "fix" and job.message:
            done_text["fix"] = job.message
        elif job.action == "fix" and job.fix and job.fix.flatpak and not (job.fix.packages or job.fix.actions):
            done_text["fix"] = "Switch them on in the game's launch options, as usual."
        if job.state == "done":
            self.job_card.finish(job, True, done_title.get(job.action, did).replace("✓ ", "", 1),
                                 done_text.get(job.action, "Your own files and settings were kept."))
        else:
            failed = {"update": "The update did not finish", "clean": "The clean-up did not finish",
                      "mirrors": "The mirrors were not changed", "sources": "Not every change was made", "snapper-setup": "Snapshots were not switched on",
                      "snapper-restore": "Nothing was put back", "service": "It did not start",
                      "config": "The settings file was not changed", "firmware": "The firmware was not updated",
                      "holds": "The drive changes did not finish", "tweaks": "Not every setting changed",
                      "sectors": "It did not finish",
                      "firstaid": "It did not finish"}
            self.job_card.finish(job, False, failed.get(job.action, didnt), job.message)
        self._marks_changed(job.entry.key)
        self._refresh_view()
        self._tell()

    def queue_idle(self):
        from plundergear import tray_update
        tray_update.touch_stamp()          # the PlunderGear Update widget looks again too (user 12-01)
        self._check_updates()
        # a success hides itself; a problem stays until closed
        if self.job_card.idle():
            self._hide_timer = GLib.timeout_add_seconds(8, self._auto_hide)

    def _auto_hide(self):
        self._hide_timer = 0
        self.job_card.hide()
        return False

    # ------------------------------------------------------------ screenshots
    SHOT_H = 260

    def _screenshot_strip(self, e: Entry) -> Gtk.Widget:
        """The pictures in a row, each card exactly its picture's shape (user 12-15); a click opens the viewer."""
        row = Gtk.Box(spacing=12, valign=Gtk.Align.START)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        sc.set_overlay_scrolling(False)
        sc.add(row)
        # a small window: smaller pictures, never wider than the page (user 12-15: every window size)
        sw = self.stack.get_allocated_width()          # the stack is always laid out (a hidden page is not)
        sw = sw if sw > 300 else 1100
        side = max(32, (sw - self.DETAIL_MAX * theme.text_scale_now() / 100) / 2)
        room = int(max(200, sw - 2 * side - 24))
        h = min(self.SHOT_H, int(room * 9 / 16))
        sc.set_size_request(-1, h + 18)
        self._shot_files = [None] * len(e.screenshots)
        for i, url in enumerate(e.screenshots):
            holder = Gtk.Button(valign=Gtk.Align.START)
            holder.set_relief(Gtk.ReliefStyle.NONE)
            holder.get_style_context().add_class("shot")
            holder.set_size_request(int(h * 16 / 9), h)
            sp = Gtk.Spinner()
            sp.start()
            holder.add(sp)
            row.pack_start(holder, False, False, 0)

            def work(url=url, holder=holder, i=i, files=self._shot_files):
                f = fetch_shot(url)
                pb = None
                if f:
                    try:
                        pb = shot_pixbuf(f, room, h)
                    except GLib.Error:
                        pb = None
                GLib.idle_add(self._shot_ready, holder, pb, f, i, files)

            threading.Thread(target=work, daemon=True).start()
        return sc

    def _shot_ready(self, holder, pb, f, i, files):
        for c in holder.get_children():
            holder.remove(c)
        if pb is None:
            holder.hide()
            return False
        files[i] = f
        holder.set_size_request(pb.get_width(), pb.get_height())     # the card is the picture's own shape
        img = Gtk.Image.new_from_surface(_rounded(pb, 12))      # soft corners (user 12-15)
        img.show()
        holder.add(img)
        holder.connect("clicked", lambda *_: self._show_big(files, i))
        return False

    def _show_big(self, files, i: int):
        """The picture large over the page, the page dimmed behind it; arrows / Left Right step between the
        pictures, a click beside it or Esc closes it (user 12-15)."""
        shots = [f for f in files if f]
        if not shots or files[i] is None:
            return
        self.lightbox.open(shots, shots.index(files[i]))
