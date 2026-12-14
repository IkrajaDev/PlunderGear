# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The welcome window, PlunderHub's family look (user 12-06): shown once at the first start over the main
window, again from Settings > About.

  1 Ahoy            the skull rising out of the sea, who PlunderGear is, GitHub / Ko-fi
  2 Ship inspection what PlunderGear found on this computer - the system, the desktop, systemd - each in
                    plain words with a "Supported" / "Partly" / "Missing" mark, and one verdict line
  3-6               what it does: a picture, a title, one sentence, the four parts as chips
  7 More on board   the other parts, icon + one line each, 3 across
  8 Ready to sail   the tray icon, starting with the computer (the language: language_window, first start); Set sail! sinks the skull

The first time there is no Close, only a quiet Skip; Set sail! or Skip marks it seen ("welcome_seen")."""

import os
import re
import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import List, Tuple

from gi.repository import Gdk, GLib, Gtk, Pango

from plundergear import dialogs  # noqa: E402
from plundergear import settings
from plundergear.constants import APP_VERSION, GITHUB_URL, KOFI_URL, LICENSE_URL
from plundergear.i18n import _
from plundergear.theme import P
from plundergear.welcome_art import Dots, Picture, RisingLogo

WIDTH = 860                      # the pages' column
PICTURES = Path(__file__).resolve().parent / "assets" / "tour"

# (title, sentence, picture in assets/tour, the parts: (Lucide icon, name))
PAGES: List[Tuple[str, str, str, List[Tuple[str, str]]]] = [
    # user 12-10: four pages, each with a fresh picture (PlunderGearTests/tour_shots.sh); safety went into "A way back"
    ("Keep the ship afloat",
     "Arch, AUR and Flatpak updates with one button, the news that needs you before them, and the leftovers "
     "swept out.", "afloat",
     [("refresh-cw", "Updates"), ("scroll-text", "Arch news"), ("download", "Mirrors"),
      ("brush-cleaning", "Clean-up")]),
    ("Always a way back",
     "A snapshot before every update, one package put back in a click, the usual breakages fixed with one "
     "button. It asks first, and everything it turns on turns off again.", "safe",
     [("rotate-ccw-clock", "Snapshots"), ("folder-clock", "History"), ("wrench", "Fix it"),
      ("message-square", "System messages")]),
    ("Fit out your ship",
     "Thousands of programs from the repositories, the AUR and Flathub in one search, and everything games "
     "need - without the wiki.", "fitout",
     [("package", "Programs"), ("gamepad-2", "Gaming"), ("sparkles", "Proton"), ("hard-drive", "Drives")]),
    ("Hoist the colours",
     "A full look for KDE Plasma, handy buttons on the panel, live meters on the desktop and keys for what you "
     "do most.", "look",
     [("palette", "PlunderOS"), ("pin", "Panel buttons"), ("layout-grid", "Desktop widgets"),
      ("keyboard", "Shortcuts")]),
]


# the "more on board" page: what the feature pages' chips don't name, one line each (Lucide icon, name, line)
MORE: List[Tuple[str, str, str]] = [
    ("layout-dashboard", "Deck", "Your system at a glance, with live meters."),
    ("cpu", "Firmware", "BIOS and device updates, the safe way."),
    ("server", "Package sources", "Repositories on or off, CachyOS in one click."),
    ("shapes", "Kernels", "Install another kernel, or go back to an older one."),
    ("gauge", "Tweaks", "Speed, memory, network - best ones marked."),
    ("mic", "Clean microphone", "A noise filter for calls and streams."),
    ("save", "Reinstall backup", "Your setup in a file, back after a fresh install."),
    ("usb", "Boot stick", "Write a Linux installer to a USB stick."),
    ("square-terminal", "Shell commands", "update, mirror, cleanup - short words in the terminal."),
    ("search", "Search everything", "Ctrl+F finds any setting, page or program."),
    ("shield-check", "Nothing collected", "PlunderGear collects no data about you."),
    ("bug", "Report a bug", "Your system filled in, never your name."),
]


# ------------------------------------------------------------------ the ship inspection
def _plasma_version() -> str:
    try:
        out = subprocess.run(["plasmashell", "--version"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"(\d+\.\d+)", out)
    return m.group(1) if m else ""


def inspection() -> List[Tuple[str, str, str, str, str]]:
    """What this computer is, for page 2: (icon, what, its name here, what it means, "ok" | "part" | "no")."""
    from plundergear import sysinfo, tray
    from plundergear.app import has_systemd
    osr = sysinfo._os_release()
    name = osr.get("PRETTY_NAME") or osr.get("NAME") or _("Linux")
    ids = (osr.get("ID", "") + " " + osr.get("ID_LIKE", "")).lower().split()
    arch = "arch" in ids or os.path.exists("/etc/arch-release") or bool(shutil.which("pacman"))
    rows = [("package", _("System"), name,
             _("Arch Linux family - this is what PlunderGear is made for.") if arch else
             _("Not Arch-based - most of PlunderGear won't work here."), "ok" if arch else "no")]
    if tray.on_kde():
        v = _plasma_version()
        rows.append(("monitor", _("Desktop"), f"KDE Plasma {v}".strip(),
                     _("Everything works, the PlunderOS look and the panel buttons too."), "ok"))
    else:
        desk = (os.environ.get("XDG_CURRENT_DESKTOP", "") or _("Unknown")).split(":")[-1]
        rows.append(("monitor", _("Desktop"), desk,
                     _("The PlunderOS look and the panel buttons need KDE Plasma - everything else works."), "part"))
    sd = has_systemd()
    rows.append(("server-cog", _("Services"), "systemd" if sd else _("No systemd"),
                 _("Updates, Fix it, Drives and the tweaks can do their work.") if sd else
                 _("Updates, Fix it, Drives and the tweaks need systemd and stay off."), "ok" if sd else "no"))
    return rows


MARK = {"ok": ("Supported", "wt-pill-ok"), "part": ("Partly", "wt-pill-warn"), "no": ("Missing", "wt-pill-bad")}


# ------------------------------------------------------------------ small pieces
def _label(text, css="", wrap=True, center=True, chars=0, markup=False):
    lbl = Gtk.Label()
    (lbl.set_markup if markup else lbl.set_text)(text)
    lbl.set_justify(Gtk.Justification.CENTER if center else Gtk.Justification.LEFT)
    lbl.set_xalign(0.5 if center else 0.0)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if chars:
        lbl.set_max_width_chars(chars)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    return lbl


def _icon(name: str, px: int, color: str) -> Gtk.Widget:
    """A Lucide icon, sharp on HiDPI."""
    from plundergear import icons
    img = Gtk.Image()

    def draw(*_a):
        scale = img.get_scale_factor()
        pb = icons.pixbuf(name, px * scale, color)
        if pb is not None:
            img.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pb, scale, None))
    img.set_size_request(px, px)
    img.connect("realize", draw)
    return img


def _pill_button(text: str, icon: str, url: str) -> Gtk.Button:
    b = Gtk.Button()
    b.get_style_context().add_class("welcome-link")
    b.set_can_focus(False)
    b.set_tooltip_text(url)
    row = Gtk.Box(spacing=7)
    row.pack_start(_icon(icon, 15, P["accent"]), False, False, 0)
    row.pack_start(Gtk.Label(label=text), False, False, 0)
    b.add(row)
    b.connect("clicked", lambda *_a: webbrowser.open(url))
    return b


class Welcome:
    def __init__(self, win, forced: bool):
        self.win, self.forced = win, forced
        self.finished = False
        self.seen = set()
        d = self.d = Gtk.Dialog(transient_for=win, modal=True)
        d.set_decorated(False)
        bar = Gtk.Box()
        bar.set_size_request(-1, 0)
        d.set_titlebar(bar)
        d.set_resizable(False)
        d.get_style_context().add_class("po-dialog")
        d.connect("key-press-event", self._key)
        d.connect("delete-event", lambda *_a: self.forced and not self.finished)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        body.get_style_context().add_class("welcome-card")
        self.width = dialogs.screen_width(WIDTH, win, 40)     # narrower on a small screen (user 12-10)
        body.set_size_request(self.width, -1)
        d.get_content_area().pack_start(body, True, True, 0)
        self.pic_w, self.pic_h = self._picture_size()

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(320)
        self.stack.set_vhomogeneous(True)
        pages = [self._ahoy(), self._inspection()] + [self._features(*p) for p in PAGES] + [self._more(),
                                                                                            self._ready()]
        for i, p in enumerate(pages):
            self.stack.add_named(p, str(i))
        self.n = len(pages)
        # only the pages scroll on a low screen: the buttons stay in view, and the one with the keyboard doesn't
        # pull the page down (the logo was cut at the top, VM 12-14)
        footer = self._footer()
        rest = footer.get_preferred_height()[1] + 100        # the card's own edges + a little air around the window
        body.pack_start(dialogs.fit_screen(self.stack, win, 104, rest), True, True, 0)
        body.pack_start(footer, False, False, 0)
        self.i = 0

    def _picture_size(self):
        """16:9 as wide as the column, lower on a short screen (the words and buttons take ~420 px)."""
        w = self.width - 2 * Picture.SHADOW
        h = round(w * 9 / 16)
        try:
            room = dialogs.workarea(self.win)[1] - 420
            if room < h:
                h = max(220, room)
                w = round(h * 16 / 9)
        except Exception:                          # noqa: BLE001 - no monitor: the full size
            pass
        return w, h

    # ------------------------------------------------------------ pages
    def _page(self, spacing=10) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
        box.set_valign(Gtk.Align.CENTER)
        return box

    def _ahoy(self) -> Gtk.Widget:
        page = self._page()
        words = []
        heading = _("Ahoy! Welcome to PlunderGear!")
        if "PlunderGear" in heading:
            before, _sep, after = heading.partition("PlunderGear")
            markup = (GLib.markup_escape_text(before) + "Plunder" + f"<span foreground='{P['accent']}'>Gear</span>"
                      + GLib.markup_escape_text(after))
        else:
            markup = GLib.markup_escape_text(heading)
        words.append(_label(markup, "wt-ahoy", markup=True))
        words.append(_label(_("All the gear your ship needs."), "wt-slogan"))
        words.append(_label(_("Set up, update, fix and theme your Arch Linux KDE desktop, all in one app."), "wt-text", chars=62))
        pills = Gtk.Box(spacing=10)
        pills.set_halign(Gtk.Align.CENTER)
        pills.set_margin_top(10)
        pills.pack_start(_pill_button(_("View on GitHub"), "github", GITHUB_URL), False, False, 0)
        pills.pack_start(_pill_button(_("Support the crew on Ko-fi"), "coffee", KOFI_URL), False, False, 0)
        words.append(pills)
        quiet = Gtk.Box(spacing=6)
        quiet.set_halign(Gtk.Align.CENTER)
        quiet.pack_start(_label(_("Version {v}", v=APP_VERSION), "welcome-quiet", wrap=False), False, False, 0)
        beta = _label("BETA", "beta-pill", wrap=False)
        beta.set_valign(Gtk.Align.CENTER)
        quiet.pack_start(beta, False, False, 0)
        quiet.pack_start(_label("·", "welcome-quiet", wrap=False), False, False, 0)
        lic = Gtk.Button(label=_("License: GNU GPL v3.0 or later"))
        lic.set_relief(Gtk.ReliefStyle.NONE)
        lic.set_can_focus(False)
        lic.get_style_context().add_class("welcome-quiet-btn")
        lic.connect("clicked", lambda *_a: webbrowser.open(LICENSE_URL))
        quiet.pack_start(lic, False, False, 0)
        words.append(quiet)
        page.pack_start(RisingLogo(max(140, min(230, self.pic_h - 200)), then=words), False, False, 0)
        for w in words:
            page.pack_start(w, False, False, 0)
        return page

    def _inspection(self) -> Gtk.Widget:
        page = self._page(spacing=8)
        rows = inspection()
        top = _icon("ship-wheel", 54, P["accent"])
        top.set_halign(Gtk.Align.CENTER)
        page.pack_start(top, False, False, 4)
        page.pack_start(_label(_("Ship inspection"), "wt-title"), False, False, 0)
        page.pack_start(_label(_("PlunderGear looked your computer over. Here is what it found."), "wt-text"),
                        False, False, 0)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.set_halign(Gtk.Align.CENTER)
        card.set_size_request(640, -1)
        card.set_margin_top(16)
        for icon, what, name, note, state in rows:
            r = Gtk.Box(spacing=16)
            r.get_style_context().add_class("wt-check")
            color = P["accent"] if state == "ok" else P["warn"] if state == "part" else P["danger"]
            disc = Gtk.Box()
            disc.get_style_context().add_class("wt-check-icon")
            disc.set_valign(Gtk.Align.CENTER)
            disc.pack_start(_icon(icon, 22, color), True, True, 0)
            r.pack_start(disc, False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.set_valign(Gtk.Align.CENTER)
            t.pack_start(_label(what.upper(), "wt-check-what", wrap=False, center=False), False, False, 0)
            t.pack_start(_label(name, "wt-check-name", center=False), False, False, 0)
            t.pack_start(_label(note, "wt-check-note", center=False, chars=46), False, False, 0)
            r.pack_start(t, True, True, 0)
            text, css = MARK[state]
            pill = _label(_(text), css, wrap=False)
            pill.set_valign(Gtk.Align.CENTER)
            r.pack_end(pill, False, False, 0)
            card.pack_start(r, False, False, 0)
        page.pack_start(card, False, False, 0)
        worst = "no" if any(r[4] == "no" for r in rows) else "part" if any(r[4] == "part" for r in rows) else "ok"
        verdict = {"ok": _("All hands on deck: your ship is fit for PlunderGear."),
                   "part": _("Seaworthy: PlunderGear works here, a few parts stay off."),
                   "no": _("Rough waters: parts of PlunderGear can't work on this computer.")}[worst]
        v = Gtk.Box(spacing=8)
        v.set_halign(Gtk.Align.CENTER)
        v.set_margin_top(10)
        color = P["accent"] if worst == "ok" else P["warn"] if worst == "part" else P["danger"]
        v.pack_start(_icon("circle-check" if worst == "ok" else "triangle-alert", 20, color), False, False, 0)
        v.pack_start(_label(verdict, "wt-verdict wt-verdict-" + worst, wrap=False), False, False, 0)
        page.pack_start(v, False, False, 0)
        return page

    def _features(self, title: str, text: str, picture: str, parts) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_valign(Gtk.Align.START)
        path = PICTURES / f"{picture}.jpg"
        if path.is_file():
            pic = Picture(path, self.pic_w, self.pic_h)
            pic.set_halign(Gtk.Align.CENTER)
            page.pack_start(pic, False, False, 0)
        page.pack_start(_label(_(title), "wt-title"), False, False, 4)
        page.pack_start(_label(_(text), "wt-text", chars=70), False, False, 0)
        chips = Gtk.Box(spacing=10)
        chips.set_halign(Gtk.Align.CENTER)
        chips.set_margin_top(8)
        for icon, name in parts:
            c = Gtk.Box(spacing=8)
            c.get_style_context().add_class("wt-chip")
            c.pack_start(_icon(icon, 16, P["accent"]), False, False, 0)
            c.pack_start(Gtk.Label(label=_(name)), False, False, 0)
            chips.pack_start(c, False, False, 0)
        page.pack_start(chips, False, False, 0)
        return page

    def _more(self) -> Gtk.Widget:
        page = self._page(spacing=6)
        page.pack_start(_label(_("And there's more on board"), "wt-title"), False, False, 0)
        page.pack_start(_label(_("Each one is a click away in the sidebar."),
                               "wt-text"), False, False, 0)
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        grid.set_margin_top(14)
        for n, (icon, name, line) in enumerate(MORE):
            tile = Gtk.Box(spacing=12)
            tile.get_style_context().add_class("wt-more")
            disc = Gtk.Box()
            disc.get_style_context().add_class("wt-more-icon")
            disc.set_valign(Gtk.Align.CENTER)
            disc.pack_start(_icon(icon, 18, P["accent"]), True, True, 0)
            tile.pack_start(disc, False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            t.set_valign(Gtk.Align.CENTER)
            t.pack_start(_label(_(name), "wt-more-name", center=False, chars=24), False, False, 0)
            t.pack_start(_label(_(line), "wt-more-line", center=False, chars=24), False, False, 0)
            tile.pack_start(t, True, True, 0)
            grid.attach(tile, n % 3, n // 3, 1, 1)
        page.pack_start(grid, False, False, 0)
        return page

    def _ready(self) -> Gtk.Widget:
        from plundergear import settings_page as sp, tray_icon
        page = self._page()
        self.ready_logo = RisingLogo(max(90, min(150, self.pic_h - 320)), risen=True, splash=False)
        page.pack_start(self.ready_logo, False, False, 0)
        page.pack_start(_label(_("Ready to sail"), "wt-title"), False, False, 0)
        page.pack_start(_label(_("A few choices - all can be changed later in Settings."), "wt-text"), False, False, 0)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        card.get_style_context().add_class("wt-check")
        card.set_margin_top(12)
        card.set_halign(Gtk.Align.CENTER)
        card.set_size_request(600, -1)

        def row(icon, title, note, widget):
            r = Gtk.Box(spacing=14)
            r.pack_start(_icon(icon, 20, P["accent"]), False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(title, "wt-check-name", center=False), False, False, 0)
            if note:
                t.pack_start(_label(note, "wt-check-note", center=False, chars=46), False, False, 0)
            r.pack_start(t, True, True, 0)
            widget.set_valign(Gtk.Align.CENTER)
            r.pack_end(widget, False, False, 0)
            card.pack_start(r, False, False, 0)

        tray_sw = Gtk.Switch(active=tray_icon.wanted())
        auto_sw = Gtk.Switch(active=sp.autostart_on())
        auto_sw.set_sensitive(tray_sw.get_active())

        def tray_set(s, _p):
            on = s.get_active()
            settings.set("use_tray", on)
            self.win.get_application().set_tray(on)
            auto_sw.set_sensitive(on)
            if not on:
                auto_sw.set_active(False)

        tray_sw.connect("notify::active", tray_set)
        auto_sw.connect("notify::active", lambda s, _p: sp.set_autostart(s.get_active()))
        row("pin", _("Tray icon"), _("The skull next to the clock: the update count and shortcuts. Closing the "
                                     "window keeps PlunderGear there."), tray_sw)
        row("power", _("Start with the computer"), _("Quietly in the tray, without its window."), auto_sw)
        page.pack_start(card, False, False, 0)

        note = Gtk.Box(spacing=10)
        note.set_halign(Gtk.Align.CENTER)
        note.set_margin_top(12)
        beta = _label("BETA", "beta-pill", wrap=False)
        beta.set_valign(Gtk.Align.CENTER)
        note.pack_start(beta, False, False, 0)
        note.pack_start(_label(_("The ship is still being fitted out. If something leaks: Settings › About › "
                                 "Report a bug."), "wt-check-note", center=False, chars=60), False, False, 0)
        page.pack_start(note, False, False, 0)
        return page

    # ------------------------------------------------------------ footer
    def _footer(self) -> Gtk.Widget:
        f = Gtk.Box(spacing=10)
        f.set_margin_top(4)
        self.skip = Gtk.Button(label=_("Skip tour") if self.forced else _("Close"))
        self.skip.set_relief(Gtk.ReliefStyle.NONE)
        self.skip.get_style_context().add_class("welcome-skip")
        self.skip.connect("clicked", lambda *_a: self._close())
        f.pack_start(self.skip, False, False, 0)
        self.back = Gtk.Button(label="←  " + _("Back"))
        self.back.set_relief(Gtk.ReliefStyle.NONE)
        self.back.get_style_context().add_class("welcome-skip")
        self.back.connect("clicked", lambda *_a: self.go(self.i - 1))
        f.pack_start(self.back, False, False, 0)
        self.dots = Dots(self.n, self._dot)
        f.set_center_widget(self.dots)
        self.next = Gtk.Button()
        self.next.get_style_context().add_class("accent")
        self.next.get_style_context().add_class("welcome-next")
        inner = Gtk.Box(spacing=10)
        self.next_lbl = Gtk.Label()
        inner.pack_start(self.next_lbl, False, False, 0)
        key = Gtk.Label(label="Enter")
        key.get_style_context().add_class("wt-key")
        inner.pack_start(key, False, False, 0)
        self.next.add(inner)
        self.next.connect("clicked", lambda *_a: self.forward())
        f.pack_end(self.next, False, False, 0)
        return f

    def _update(self):
        last = self.i == self.n - 1
        self.stack.set_visible_child_name(str(self.i))
        self.back.set_visible(self.i > 0)
        self.skip.set_visible(not (self.forced and last))
        self.next_lbl.set_text(_("Set sail!") if last else
                               (_("Show me around") if self.i == 0 else _("Next")) + "  →")
        self.dots.set_page(self.i)
        self.seen.add(self.i)

    def go(self, i: int):
        if not 0 <= i < self.n or i == self.i:
            return
        self.i = i
        self._update()

    def forward(self):
        if self.i < self.n - 1:
            self.go(self.i + 1)
            return
        if self.finished:
            return                                   # already sinking
        self.finished = True
        settings.set("welcome_seen", APP_VERSION)
        self.ready_logo.sink(lambda: self.d.response(Gtk.ResponseType.OK))

    def _dot(self, i: int):
        # the first time: back to a page already seen, or on to the next one
        if not self.forced or i in self.seen:
            self.go(i)
        elif i == self.i + 1:
            self.forward()

    def _close(self):
        self.finished = True
        settings.set("welcome_seen", APP_VERSION)
        self.d.response(Gtk.ResponseType.CANCEL)

    def _key(self, _w, ev) -> bool:
        k = ev.keyval
        if k in (Gdk.KEY_Right, Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space, Gdk.KEY_Page_Down):
            self.forward()
        elif k in (Gdk.KEY_Left, Gdk.KEY_BackSpace, Gdk.KEY_Page_Up):
            self.go(self.i - 1)
        elif k == Gdk.KEY_Escape:
            if not self.forced:
                self._close()
        else:
            return False
        return True

    def run(self):
        start, self.i = self.i, 0
        self._update()
        self.d.show_all()
        self._update()
        if start:
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self.go(start)
            self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.next.grab_focus()
        self.d.run()
        self.d.destroy()


def show(win, forced: bool = False):
    Welcome(win, forced).run()


def first_start(win) -> bool:
    """At the first start (idle, after the window is up): once."""
    if os.environ.get("PLUNDERGEAR_WELCOME"):     # dev aid: PLUNDERGEAR_WELCOME=<page from 1> (screenshot copy)
        w = Welcome(win, True)
        w.i = max(0, int(os.environ["PLUNDERGEAR_WELCOME"]) - 1)
        w.run()
        return False
    if settings.get("welcome_seen") or os.environ.get("PLUNDERGEAR_SELFTEST") or os.environ.get("PLUNDERGEAR_APPID"):
        return False
    if not win.get_visible():               # started into the tray: when the window is first opened
        return True
    show(win, forced=True)
    return False
