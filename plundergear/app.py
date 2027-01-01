# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Main window: sidebar on the left, one page per area on the right."""

import os
import threading
from typing import Dict
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from plundergear import app_icon, i18n, icons, reflow, theme  # noqa: E402

icons.install()      # Lucide for PlunderGear's own icons, like PlunderHub (user 12-04) - before any page is built
from plundergear.cargo_page import CargoPage  # noqa: E402
from plundergear.gundeck_page import GunDeckPage  # noqa: E402

# dev aid: PLUNDERGEAR_APPID=...Shot runs a second copy next to the user's (screenshots, tests)
APP_ID = os.environ.get("PLUNDERGEAR_APPID") or "hu.ikraja.PlunderGear"
from plundergear.constants import APP_VERSION  # noqa: E402,F401 - other modules read it from here
from plundergear import tray_icon  # noqa: E402

# (key, title, subtitle, icon, ready)
from plundergear import sections  # noqa: E402

PAGES = [
    ("deck", "Deck", "Your system at a glance", "computer-symbolic", True),
    ("cargo", "Cargo", "Install programs", "folder-download-symbolic", True),
    ("gundeck", "Gun deck", "Gaming kit and drivers", "applications-games-symbolic", True),
    ("holds", "Holds", "Drives and mounting", "drive-multidisk-symbolic", True),
    ("rigging", "Rigging", "Settings and tweaks", "configure-symbolic", True),
    ("drydock", "Dry dock", "Maintenance", "tools-symbolic", True),
    ("colours", "Colours", "PlunderGear look for KDE", "color-management-symbolic", False),
]

# what each coming page will hold (from the 11-19 reinstall installer)
COMING = {
    "cargo": [
        "Programs by category - browsers, chat, media, office, development, remote desktop, virtual machines",
        "pacman, AUR and Flatpak, with the source shown on every program",
        "An AUR helper and Flathub set up when you need them",
        "Terminal of your choice (kitty + fish) as KDE's default, colours following your KDE accent",
    ],
    "gundeck": [
        "GPU drivers checked: Mesa / Vulkan, NVIDIA open or proprietary, 32-bit libraries",
        "Steam, Heroic, Faugus, Lutris and PlunderHub",
        "GameMode, MangoHud, gamescope, Proton-GE",
        "Gaming tweaks in plain words (for example: some games stop crashing)",
    ],
    "holds": [
        "Every drive with its size, label and what is on it",
        "Mount a drive at every start (by UUID, the system still boots if it is missing)",
        "Pick the folder it opens in, see it in Dolphin right away",
    ],
    "rigging": [
        "Taskbar layout, virtual desktops, focus follows mouse",
        "Shortcuts: close window, KRunner, terminal, screen text recognition (OCR)",
        "Panel switches: keep awake, do not disturb, update button",
        "Desktop dashboard widget, microphone noise filter",
        "System tweaks: browser profile in RAM, process priorities, out-of-memory guard",
    ],
    "drydock": [
        "Updates for pacman, AUR and Flatpak, with Arch news that need you",
        "Fastest mirrors for where you are",
        "Safe cleanup: package cache, orphans, old Flatpak runtimes, caches",
        "Config file merges (.pacnew) and services that need a restart",
        "A snapshot before every big change, so it can be undone",
    ],
    "colours": [
        "The PlunderGear colour scheme and accent",
        "Wallpaper, login screen (SDDM) and boot splash",
        "GRUB theme, Plasma theme, icons and cursor",
        "Terminal colours that follow the theme",
    ],
}


def _label(text, css=None, xalign=0.0, wrap=False, selectable=False, ellipsize=False):
    lbl = Gtk.Label(label=text, xalign=xalign)
    if css:
        for c in css.split():
            lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    elif ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
    lbl.set_selectable(selectable)
    return lbl


def _card(css="card"):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    for c in css.split():
        box.get_style_context().add_class(c)
    return box


def _page_shell(title, subtitle):
    """A scrolling page with the big title on top; returns (scroller, content box)."""
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    content.set_margin_top(28)
    content.set_margin_bottom(28)
    content.set_margin_start(32)
    content.set_margin_end(32)
    head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    head.pack_start(_label(title, "page-title"), False, False, 0)
    head.pack_start(_label(subtitle, "page-sub"), False, False, 0)
    content.pack_start(head, False, False, 0)
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
    scroller.set_overlay_scrolling(False)
    scroller.add(content)
    return scroller, content, head


def coming_page(key, title, subtitle):
    scroller, content, _head = _page_shell(title, subtitle)
    c = _card()
    c.pack_start(_label("COMING ABOARD SOON", "card-title"), False, False, 0)
    c.pack_start(_label("What you will find here:", "card-note"), False, False, 4)
    for item in COMING.get(key, []):
        row = Gtk.Box(spacing=10)
        dot = _label("•", "soon-dot")
        dot.set_valign(Gtk.Align.START)
        row.pack_start(dot, False, False, 0)
        row.pack_start(_label(item, "soon-item", wrap=True), True, True, 0)
        c.pack_start(row, False, False, 2)
    content.pack_start(c, False, False, 0)
    return scroller


def has_systemd() -> bool:
    """Artix & co. boot without systemd (OpenRC, runit, s6, dinit) - PlunderGear's services, timers, journal,
    snapshots and tweaks all go through it. PLUNDERGEAR_FAKE_NOSYSTEMD=1 shows the Artix look anywhere."""
    if os.environ.get("PLUNDERGEAR_FAKE_NOSYSTEMD"):
        return False
    return os.path.isdir("/run/systemd/system") or os.path.exists("/usr/lib/systemd/systemd")


NEEDS_SYSTEMD = ("gundeck", "holds", "rigging", "drydock", "drivespg")



def _update_widgets():
    try:
        from plundergear import plasma, tray
        if tray.on_kde():
            plasma.update_installed()
    except Exception:
        pass
    try:
        # a switched-on OCR shortcut runs a copy of our script: bring it up to date after an app update,
        # not only when the Shortcuts page is opened (12-10: the old copy failed on text starting with '-')
        from plundergear import shortcuts
        shortcuts.refresh_ocr_files()
    except Exception:
        pass

class _Blocked:
    """Stands in for a page that can't work without systemd: tab jumps to it do nothing."""
    tab = None

    def show_tab(self, *_a):
        pass


def needs_systemd_page(title, subtitle):
    scroller, content, _head = _page_shell(title, subtitle)
    c = _card()
    c.pack_start(_label("NEEDS SYSTEMD", "card-title"), False, False, 0)
    c.pack_start(_label(("This system runs without systemd (like Artix). Everything this page changes needs "
                         "systemd, so it is off here."), "card-note", wrap=True),
                 False, False, 4)
    c.pack_start(_label("Deck and Programs work as usual.", "card-note", wrap=True),
                 False, False, 4)
    content.pack_start(c, False, False, 0)
    return scroller


# compositors / window managers that tile windows themselves: no minimise / maximise / close in our top bar
# (PlunderHub's rule, core/desktop.py)
_TILING_SOCKETS = ("HYPRLAND_INSTANCE_SIGNATURE", "SWAYSOCK", "I3SOCK", "NIRI_SOCKET")
_TILING_NAMES = ("hyprland", "sway", "i3", "niri", "river", "bspwm", "dwm", "dwl", "awesome", "qtile", "xmonad",
                 "herbstluftwm", "leftwm", "spectrwm", "ratpoison", "stumpwm", "cosmic-comp-tiling")


def is_tiling_window_manager() -> bool:
    if any(os.environ.get(n) for n in _TILING_SOCKETS):
        return True
    names = " ".join(os.environ.get(v, "") for v in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP",
                                                     "DESKTOP_SESSION")).lower()
    return any(n in set(names.replace(":", " ").replace("/", " ").split()) for n in _TILING_NAMES)


class MainWindow(Gtk.ApplicationWindow):
    def _on_close(self, *_a):
        """Closed while a job runs: the window goes, the work doesn't - quitting then cut its root step off
        halfway (its output pipe gone: a partition move, a boot file, pacman putting packages in). The app
        stays until the line is empty, then quits; opening PlunderGear again brings the window back."""
        from plundergear import power
        app = self.get_application()
        if not power.jobs_busy():
            # the tray icon on (user 12-06, like PlunderHub): the window goes to the tray, Quit ends it
            if not app.quitting and app.tray is not None and tray_icon.wanted() and app.tray.shown():
                self.hide()
                return True
            return False
        self.hide()
        app.hold()
        try:
            n = Gio.Notification.new(i18n.tr("PlunderGear is finishing its work"))
            n.set_body(i18n.tr(f"{power.jobs_busy()} - it closes by itself when done."))
            app.send_notification("finishing", n)
        except Exception:                          # noqa: BLE001 - a desktop without notifications
            pass

        def look():
            if self.get_visible():                 # opened again: stays open
                app.release()
                return False
            if not power.jobs_busy():
                app.release()
                self.destroy()
                return False
            return True
        GLib.timeout_add_seconds(1, look)
        return True

    def _fit_screen(self):
        """A screen too small for the usual 1280 x 820 (a 1366 x 768 laptop, 1280 x 720): the window opens
        filling it (maximised) instead of hanging over its edge."""
        try:
            display = Gdk.Display.get_default()
            mon = display.get_primary_monitor() or display.get_monitor(0)
            wa = mon.get_workarea()
        except Exception:                                   # noqa: BLE001 - no monitor known: the usual size
            return
        if wa.width < 1280 + 60 or wa.height < 820 + 60:
            self.set_default_size(min(1280, wa.width - 40), min(820, wa.height - 40))
            self.maximize()

    def __init__(self, app):
        super().__init__(application=app, title="PlunderGear")
        self.set_default_size(1280, 820)
        if not os.environ.get("PLUNDERGEAR_SHOT_SIZE"):     # a picture's own size: not maximised on the
            self._fit_screen()                              # invisible 1024x768 screen (user 12-15: squashed tour)
        if os.environ.get("PLUNDERGEAR_SHOT_SIZE"):          # dev aid: PLUNDERGEAR_SHOT_SIZE=1000x700
            sw, _x, sh = os.environ["PLUNDERGEAR_SHOT_SIZE"].partition("x")
            self.set_default_size(int(sw), int(sh))
        app_icon.install()              # the skull with the bandana (window, task bar, Meta+G launcher)
        # a narrow window (small screen / big scale, user 12-10): CSS .pg-narrow - the cards' sides closer
        self._narrow_idle = 0
        self.connect("size-allocate", self._narrow_check)

        # no title bar (user 12-04, like PlunderHub): an empty one of our own tells every desktop the window
        # draws its own top - the top bar over the pages, with the search and the window buttons
        stub = Gtk.Box()
        stub.get_style_context().add_class("titlebar-stub")
        self.set_titlebar(stub)
        self.connect("delete-event", self._on_close)

        outer = Gtk.Box()
        self.add(outer)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side.get_style_context().add_class("sidebar")
        side.set_size_request(270, -1)
        # never wider than it asks for: a child that expands (the update card's words) would otherwise make GTK
        # share the window's spare width with the sidebar - an empty strip beside it (user 12-10)
        side.set_hexpand(False)
        # logo + two-tone name + BETA exactly as PlunderHub's sidebar shows its own (user 12-03): the same
        # 16 px in from the edge (8 margin + 8 padding there), 10 px apart, the logo as PlunderHub sizes it
        brand = Gtk.Box(spacing=10)
        # PlunderHub's size (57 px) made the skull look bigger: the bandana hides less of it than the tricorn,
        # so 0.88x leaves as much skull showing as PlunderHub's (user 12-03)
        logo = app_icon.logo_image(round(theme.brand_px() * 96 / 72 * 1.85 * 0.88))   # 50 px
        logo.set_valign(Gtk.Align.CENTER)
        brand.pack_start(logo, False, False, 0)
        name = Gtk.Label(xalign=0)
        name.set_markup('<span>Plunder</span><span foreground="{}">Gear</span>'.format(theme.P["accent"]))
        name.get_style_context().add_class("brand")
        name.set_valign(Gtk.Align.CENTER)
        brand.pack_start(name, False, False, 0)
        beta = Gtk.Label(label="BETA")
        beta.get_style_context().add_class("beta-pill")
        beta.set_valign(Gtk.Align.CENTER)
        beta.set_tooltip_text(f"PlunderGear {APP_VERSION} - setup for Arch + KDE")
        brand.pack_start(beta, False, False, 0)
        # a newer PlunderGear: a card under the brand, on every page (update_banner.py fills it, user 12-07)
        self.update_holder = Gtk.Revealer()
        self.update_holder.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.update_holder.set_transition_duration(300)
        self.update_holder.set_no_show_all(True)
        # a click on the brand opens the welcome window again, as PlunderHub's (user 12-06); 8 margin + 8 padding
        brand_btn = Gtk.Button()
        brand_btn.set_relief(Gtk.ReliefStyle.NONE)
        brand_btn.set_can_focus(False)
        brand_btn.get_style_context().add_class("brand-btn")
        brand_btn.set_tooltip_text("Welcome tour")
        brand.set_halign(Gtk.Align.START)
        brand_btn.add(brand)
        brand_btn.set_margin_top(8)
        brand_btn.set_margin_bottom(4)
        brand_btn.set_margin_start(8)
        brand_btn.set_margin_end(8)
        brand_btn.connect("clicked", lambda *_a: self._welcome_again())
        side.pack_start(brand_btn, False, False, 0)
        side.pack_start(self.update_holder, False, False, 0)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(150)

        # the working pages (each section shows parts of them); without systemd most stay off
        systemd = has_systemd()
        from plundergear.deck_page import DeckPage
        self.deck = DeckPage(self._goto)
        self.cargo = CargoPage()
        self.deck.cargo = self.cargo                # Deck's windows queue jobs (drivetemp) in Cargo's line
        self.cargo.system_hooks.append(self.deck.quiet_reload)     # PlunderHub installed something (user 12-10)
        if not hasattr(self.cargo, "finished_hooks"):
            self.cargo.finished_hooks = []
        self.cargo.finished_hooks.append(self.deck.job_done)       # ... or we did (user 12-15)
        from plundergear.reinstall_page import ReinstallPage
        self.reinstall = ReinstallPage(self.cargo)      # System -> Reinstall (user 12-01)
        from plundergear.settings_page import SettingsPage
        self.prefs = SettingsPage(self)                  # Settings (user 12-06)
        if systemd:
            from plundergear.drydock_page import DryDockPage
            from plundergear.rigging_page import RiggingPage
            from plundergear.holds_page import HoldsPage
            self.drydock = DryDockPage(self.cargo, self._set_dd_count)
            self.drydock.on_counts = self._dd_counts
            self.drydock.on_clean = self.deck.set_clean
            self.drydock.on_snaps = self.deck.set_snaps
            self.deck.history_for = self.drydock.history_for
            self.deck.snap_now = self.drydock.snap_now           # Deck's card buttons (user 12-09)
            self.deck.clean_now = self.drydock.clean_these
            self.cargo.manage_sources = self.drydock.manage_sources
            self.rigging = RiggingPage(self.cargo)
            self.rigging.on_count = self._fa_count
            self.rigging.deck = self.deck                        # Desktop > Widgets (user 12-09)
            self.deck.tweaks_apply = lambda ch: self.rigging._tw_apply(ch, back_to=self.rigging.tab or "tweaks")
            self.holds = HoldsPage(self.cargo)
            from plundergear.drives_page import DrivesPage
            self.drivespg = DrivesPage(self.cargo, self.holds)     # Drives (user 12-17 redesign)
            self.gundeck = GunDeckPage(self.cargo, self._open_in_cargo)
            self.gundeck.goto = self._goto            # Tools' microphone card -> Desktop > Microphone
        else:
            for k in NEEDS_SYSTEMD:
                setattr(self, k, _Blocked())
        self._blocked: Dict[str, Gtk.Widget] = {}
        for name in ("drydock", "rigging", "gundeck"):
            pg = getattr(self, name)
            if isinstance(pg, _Blocked):
                continue
            # the page's own tab jumps: a redraw of its tab stays put, another tab goes to its section
            pg._section_show_tab = pg.show_tab
            pg.show_tab = lambda key, n=name, pg=pg: (pg._section_show_tab(key) if key == pg.tab
                                                      else self._goto(n, key))

        # the search (user 11-30, like PlunderHub's Ship's Controls; Ctrl+F): typing swaps the menu for hits
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search  (Ctrl+F)")
        self.search.set_placeholder_text("Search the plunder…  (Ctrl+F)")
        self.search.get_style_context().add_class("top-search")
        # 280 wide where there's room, down to 120 on a small screen / big scale (user 12-10: never wider
        # than the screen) - an entry asks its width_chars as its least, max_width_chars as it would like
        self.search.set_width_chars(6)
        self.search.set_max_width_chars(26)
        self.search.set_valign(Gtk.Align.CENTER)
        self.search.connect("search-changed", self._on_search)
        self.search.connect("activate", self._search_first)
        self.search.connect("stop-search", lambda *_: self._search_clear())
        self.hits = Gtk.ListBox()
        self.hits.get_style_context().add_class("side-hits")
        self.hits.connect("row-activated", lambda _l, row: self._search_go(row))
        hits_sw = Gtk.ScrolledWindow()
        hits_sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        hits_sw.add(self.hits)
        hits_sw.set_no_show_all(True)
        self.hits_sw = hits_sw
        side.pack_start(hits_sw, True, True, 0)
        from plundergear import search as _search
        self._search_mod = _search
        threading.Thread(target=_search.build, daemon=True).start()
        from plundergear import cargo_index as _ci
        threading.Thread(target=_ci.repo_list, daemon=True).start()     # pacman-conf off the window's thread
        from plundergear import look as _lk
        threading.Thread(target=_lk.warm_boot, daemon=True).start()   # /boot may mount on first look (slow)
        threading.Thread(target=_update_widgets, daemon=True).start()   # newer panel buttons (from next login)
        from plundergear import look as _look
        threading.Thread(target=_look.on_start, daemon=True).start()    # a terminal installed since: its colours

        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.side_rows = sections.make_sidebar_rows(listbox, _label)
        self.sections: Dict[str, sections.Section] = {}
        for key, *_rest in sections.ITEMS:
            self.sections[key] = sections.Section(self, key)
        dp = getattr(self, "drivespg", None)
        if dp is not None and not isinstance(dp, _Blocked):
            dp.goto = self.goto
            dp.section = self.sections["drives"]
            dp.on_count = self._drives_count
        self._slots: Dict[str, Gtk.Box] = {}
        self._hist = []                 # (section, tab) visited before - the mouse's back button walks it
        self._nav_quiet = False
        self._cur = None
        listbox.connect("row-selected", self._on_row)
        self.connect("key-press-event", self._on_key)
        self.connect("button-press-event", self._on_button)
        # scrolls when it doesn't fit (user 12-06: a bigger text size made the whole window taller with it)
        side_sw = Gtk.ScrolledWindow()
        side_sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        side_sw.set_propagate_natural_height(False)
        side_sw.set_overlay_scrolling(False)
        side_sw.get_style_context().add_class("side-scroll")      # quiet, like PlunderHub's (user 12-06)
        side_sw.set_overlay_scrolling(False)
        side_sw.get_style_context().add_class("side-scroll")      # quiet, like PlunderHub's (user 12-06)
        side_sw.add(listbox)
        self.side_sw = side_sw
        side.pack_start(side_sw, True, True, 0)
        outer.pack_start(side, False, False, 0)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        right.pack_start(self._top_bar(), False, False, 0)
        # one "Back to top" button (round, only an arrow - user 01-01) for every page that scrolls (shown once a page is scrolled down)
        over = Gtk.Overlay()
        over.add(self.stack)
        self.top_btn = Gtk.Button()
        up = Gtk.Image.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON)
        up.show()                       # the button itself is no_show_all: its inside must be shown here
        self.top_btn.add(up)
        self.top_btn.set_tooltip_text("Back to top")
        self.top_btn.get_style_context().add_class("back-to-top")
        self.top_btn.set_focus_on_click(False)
        self.top_btn.set_halign(Gtk.Align.END)
        self.top_btn.set_valign(Gtk.Align.END)
        self.top_btn.set_margin_end(34)
        self.top_btn.set_margin_bottom(22)
        self.top_btn.set_no_show_all(True)
        self.top_btn.connect("clicked", self._to_top)
        over.add_overlay(self.top_btn)
        from plundergear import toast
        toast.attach(over)                        # user 12-06: short 'done' lines slide up here
        self._top_sw = None
        self._top_anim = 0
        GObject.add_emission_hook(Gtk.ScrolledWindow, "map", self._watch_scroller)
        self.stack.connect("notify::visible-child", lambda *_: self._top_check(None))
        right.pack_start(over, True, True, 0)
        right.pack_start(self.cargo.queue_bar, False, False, 0)   # installs show on every page
        outer.pack_start(right, True, True, 0)
        self.listbox = listbox
        # dev aid: PLUNDERGEAR_PAGE=cargo / updates ... opens that first (old names work too)
        start, tab = sections.place(os.environ.get("PLUNDERGEAR_PAGE", "deck"),
                                    os.environ.get("PLUNDERGEAR_TAB") or os.environ.get("PLUNDERGEAR_DD_TAB")
                                    or os.environ.get("PLUNDERGEAR_RIG_TAB") or None)
        self.goto(start, tab)
        # PlunderGear's own updates: what the last look found at once, a new look right away (user 12-07), then
        # every 6 h (it often stays in the tray for days). Counted on the wall clock, looked at every 10 minutes:
        # a timer's 6 hours stop while a laptop sleeps (user 12-15: the laptop never offered 0.1.2 by itself)
        from plundergear import self_update as _su
        from plundergear.update_banner import UpdateBanner
        self.update_banner = UpdateBanner(self, self.update_holder)
        self.app_update_shown(_su.cached())
        self._looked = {"app": 0.0, "proton": 0.0}       # time.time() of the last answered look
        self._app_tried = 0.0                            # ... and of the last one started
        self._looking = set()
        if not os.environ.get("PLUNDERGEAR_SELFTEST") and not os.environ.get("PLUNDERGEAR_SHOT"):
            GLib.timeout_add_seconds(1, lambda: (self.app_update_check(), False)[1])
            def later():
                self.proton_check()                                        # after the start's rush
                self._tweaks_look()
                # a fresh look whenever the window comes to the front - opened from the tray, or raised by a second
                # start while it was open behind others (user 12-29: "map" alone missed that, and a new version
                # that came out in the half hour after the last look)
                self.connect("notify::is-active", lambda *_: self.is_active() and self.looks_due(_su.CHECK_OPENED, 30 * 60))
                self.connect("map", lambda *_: self.looks_due(_su.CHECK_OPENED, 30 * 60))
                return False
            GLib.timeout_add_seconds(20, later)
            GLib.timeout_add_seconds(600, lambda: (self.looks_due(_su.CHECK_EVERY), self._tweaks_look())[1])
        # nothing focused at start: the search box keeps its "Search (Ctrl+F)" hint until it is wanted
        self.connect("map", lambda *_: GLib.idle_add(lambda: (self.set_focus(None), False)[1]))
        if os.environ.get("PLUNDERGEAR_LATER"):         # dev aid: PLUNDERGEAR_LATER=<section>:<secs> opens it later
            lp, _s, lsec = os.environ["PLUNDERGEAR_LATER"].partition(":")
            GLib.timeout_add(int(float(lsec or 5) * 1000), lambda: (self.goto(*sections.place(lp, None)), False)[1])
        if os.environ.get("PLUNDERGEAR_RESTART_OFFER") and os.environ.get("PLUNDERGEAR_SHOT"):
            # dev aid, screenshots only (the shot copy answers "Later"): the restart question after a new kernel
            GLib.timeout_add(4000, lambda: (self.rigging._restart_offer(os.environ["PLUNDERGEAR_RESTART_OFFER"]),
                                            False)[1])
        if os.environ.get("PLUNDERGEAR_CACHYOS_OFFER"):  # dev aid: the "CachyOS has these too" window
            GLib.timeout_add(4000, lambda: (self.rigging._cachyos_offer(after_kernel=True), False)[1])
        if os.environ.get("PLUNDERGEAR_CACHYOS_OFF"):    # dev aid: "Remove CachyOS's package source too?"
            GLib.timeout_add(4000, lambda: (self.rigging._cachyos_off_offer(), False)[1])
        if os.environ.get("PLUNDERGEAR_TW_ASK"):         # dev aid: the question before Apply ("zram,-bluetooth"), only shown
            GLib.timeout_add(8000, lambda: (self.rigging._tw_ask(
                {i.lstrip("-"): not i.startswith("-") for i in os.environ["PLUNDERGEAR_TW_ASK"].split(",")}), False)[1])
        if os.environ.get("PLUNDERGEAR_BUGREPORT"):     # dev aid: the Report a bug window (screenshots)
            GLib.timeout_add(1500, lambda: (self.report_bug(), False)[1])
        if os.environ.get("PLUNDERGEAR_FIND"):          # dev aid: the sidebar search with that text (screenshots)
            GLib.timeout_add(1500, lambda: (self.search.set_text(os.environ["PLUNDERGEAR_FIND"]), False)[1])

    def change_language(self, code: str):
        """Settings > Language: everything on screen at once (user 12-07), the tray menu and the panel buttons too."""
        i18n.switch(code)
        i18n.write_widget_texts()
        self._search_mod.language_changed()
        if self.search.get_text().strip():
            self._on_search(self.search)
        self.prefs._redraw()                             # puts its texts together itself
        self.update_banner.redraw()
        tray = self.get_application().tray
        if tray is not None:
            tray.language_changed()
        self.queue_draw()                                # what is drawn by hand

    def looks_due(self, older_than: float, proton: float = 0):
        """The looks on GitHub (a new PlunderGear, a new Proton) whose last answer is older than this (seconds)."""
        import time as _time
        from plundergear import self_update as su
        now = _time.time()
        if su.look_due(now, self._looked["app"], self._app_tried, older_than):
            self.app_update_check(tries=1)
        if now - self._looked["proton"] > (proton or older_than):
            self.proton_check()

    def app_update_check(self, tries: int = 5):
        """Looks on GitHub for a newer PlunderGear in the background (when Settings lets it). No answer (started
        with the computer, the network isn't up yet): again every 2 minutes, a few times."""
        from plundergear import self_update as su
        if not su.checking_on() or "app" in self._looking:
            return
        self._looking.add("app")
        import time as _time
        self._app_tried = _time.time()

        def work():
            try:
                info = su.check()
            finally:
                self._looking.discard("app")
            if su.reached:
                self._looked["app"] = _time.time()
            again = not su.reached and tries > 1 and not su.limited      # used up: the 10 minutes' timer asks after it
            GLib.idle_add(lambda: (self.app_update_shown(info), False)[1])
            if again:
                GLib.timeout_add_seconds(120, lambda: (self.app_update_check(tries - 1), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _tweaks_look(self) -> bool:
        """Every 6 hours (wall clock: a laptop sleeps): are the tweaks still as the user set them?"""
        import time as _time
        if _time.time() - getattr(self, "_tw_looked", 0) > 6 * 3600:
            self._tw_looked = _time.time()
            rig = getattr(self, "rigging", None)
            if rig is not None and hasattr(rig, "tweaks_watch"):
                rig.tweaks_watch()
        return True

    def proton_check(self):
        """A newer Proton-GE / Proton-CachyOS on GitHub, looked at in the background - only for the families we
        keep in the launchers (user 12-15: it was looked at only when Gaming > Proton was opened). Deck's Proton
        card and Gaming > Proton then show it."""
        if "proton" in self._looking:
            return
        self._looking.add("proton")

        def work():
            import time as _time
            from plundergear import proton_store as ps
            changed, answered = False, True
            try:
                for fam in ps.FAMILIES:
                    if ps.latest_build(fam) is None:
                        continue
                    try:
                        rel = ps.newest_release(fam)
                    except Exception:            # noqa: BLE001 - no network: the next tick tries again
                        answered = False
                        continue
                    known = ps.cached_releases(fam)
                    if rel is not None and (not known or known[0].tag != rel.tag):
                        try:
                            ps.releases(fam, refresh=True)
                            changed = True
                        except Exception:        # noqa: BLE001
                            answered = False
            finally:
                self._looking.discard("proton")
            if answered:
                self._looked["proton"] = _time.time()
            if changed:
                GLib.idle_add(lambda: (self._proton_news(), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _proton_news(self):
        self.deck.job_done()                     # Deck's Proton card: "newer one out"
        gd = getattr(self, "gundeck", None)
        if gd is not None and getattr(gd, "proton", None) is not None:
            gd._proton_at = 0                    # Gaming > Proton asks GitHub again when opened
            if gd.tab == "proton" and gd.widget.get_mapped():
                gd._proton_info()

    def app_update_shown(self, info):
        """The sidebar's card (and Settings > System, when it is open) say what the last look found."""
        self.update_banner.refresh()
        prefs = getattr(self, "prefs", None)
        if prefs is not None and prefs.tab == "system" and prefs.widget.get_mapped() and not prefs.upd_job:
            prefs._redraw()

    def blocked_page(self, key: str) -> Gtk.Widget:
        """Artix & co.: the section's page needs systemd."""
        if key not in self._blocked:
            _k, title, sub, _i, _t = sections.BY_KEY[key]
            self._blocked[key] = needs_systemd_page(title, sub)
        return self._blocked[key]

    def page_slot(self, name: str, w: Gtk.Widget) -> str:
        """The window's place for a page (made the first time it is shown; it never moves after)."""
        if name not in self._slots:
            box = Gtk.Box()
            box.show()                           # a Gtk.Stack ignores switching to a hidden child
            if w.get_parent() is not None:
                w.get_parent().remove(w)
            box.pack_start(w, True, True, 0)
            # its first time in the window: everything in it shown, as the window's show_all did before
            # (Programs' list stayed on "Reading the program lists…": its pages were hidden)
            w._pg_shown = True
            w.show_all()
            self.stack.add_named(box, name)
            self._slots[name] = box
        return name

    def page_slot_widget(self, name: str) -> Gtk.Widget:
        return self._slots.get(name) or Gtk.Box()

    def section_shown(self) -> str:
        """The key of the section on screen ("deck", "programs"...)."""
        return self._cur[0] if self._cur else "deck"

    # ------------------------------------------------------------ going places
    def goto(self, key: str, tab=None):
        """Show a section (and one of its tabs); every move is a step the mouse's back button walks back."""
        sec = self.sections.get(key) or self.sections["deck"]
        if not self._nav_quiet and self._cur and self._cur != (sec.key, tab or sec.tab):
            self._hist.append(self._cur)
            del self._hist[:-50]
        self._going = True
        try:
            row = self.side_rows[sec.key][0]
            if self.listbox.get_selected_row() is not row:
                self.listbox.select_row(row)
            sec.show(tab)
            self.stack.set_visible_child_name(sec.slot)
        finally:
            self._going = False
        self._cur = (sec.key, sec.tab)

    def _goto(self, page: str, tab=None):
        """Old names too: Deck's cards, First aid's links, other pages' buttons."""
        self.goto(*sections.place(page, tab))

    def show_updates(self):
        self.goto("updates", "updates")
        self.present()

    def _badge(self, key: str, n: int):
        lbl = self.side_rows[key][1]
        lbl.set_text(str(n))
        lbl.set_visible(n > 0)

    def _set_dd_count(self, n: int):
        """Waiting updates on the Updates row of the sidebar (and on Deck)."""
        self._badge("updates", n)
        app = self.get_application()
        if app is not None and getattr(app, "tray", None) is not None:
            app.tray.set_updates(n)
        if getattr(self, "deck", None) is not None:
            from plundergear import updates
            kinds: Dict[str, int] = {}             # "Arch" / "CachyOS" / "EndeavourOS"... / "aur" / "flatpak"
            for kind, name in (self.drydock._updates() if getattr(self, "drydock", None) is not None else {}):
                k = (updates.owner(name) or "pacman") if kind == "pacman" else kind
                kinds[k] = kinds.get(k, 0) + 1
            self.deck.set_updates(n, kinds)

    def _dd_counts(self, counts: Dict[str, int]):
        """What needs a look on each of Dry dock's parts: the sections' tab chips + their sidebar badges."""
        for sec in self.sections.values():
            for tkey, _tt, pg, ptab in sec.tabs:
                if pg == "drydock" and ptab in counts and ptab != "updates":
                    sec.counts[tkey] = counts[ptab]
            sec.mark()
        self.sections["updates"].counts["updates"] = 0       # the sidebar badge says it already
        if getattr(self, "deck", None) is not None:
            self.deck.set_firmware(counts.get("firmware", 0))   # Deck's Updates strip (user 12-09)
        self._fix_count()
        self._badge("drives", self.sections["drives"].total())

    def _drives_count(self, n: int):
        """Drives' problems: the Overview chip and the sidebar badge."""
        sec = self.sections["drives"]
        sec.counts["overview"] = n
        sec.mark()
        self._badge("drives", sec.total())

    def _fa_count(self, n: int):
        fix = self.sections["fixit"]
        fix.counts["firstaid"] = n
        fix.mark()
        self._fix_count()

    def _fix_count(self):
        """Fix it's number: the same one on the sidebar and on Deck's First aid card (it opens the first tab with one)."""
        fix = self.sections["fixit"]
        self._badge("fixit", fix.total())
        if getattr(self, "deck", None) is not None:
            self.deck.set_fixes(fix.total(), next((t[0] for t in fix.tabs if fix.counts.get(t[0])), "firstaid"))

    def _open_in_cargo(self, e):
        """A program's full page (sources, pictures, remove) - it lives in Programs."""
        self.goto("programs")
        self.cargo.show_detail(e)

    def _on_key(self, _w, ev):
        ctrl = bool(ev.state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and ev.keyval in (Gdk.KEY_f, Gdk.KEY_F):        # the search, from every page
            self.search.grab_focus()
            self.search.select_region(0, -1)
            return True
        if self.search.has_focus():
            if ev.keyval == Gdk.KEY_Escape:
                self._search_clear()
                return True
            if ev.keyval == Gdk.KEY_Down and self.hits_sw.get_visible():
                row = self.hits.get_row_at_index(0)
                if row is not None:
                    row.grab_focus()
                return True
            return False
        if self.section_shown() == "programs":
            return self.cargo.handle_key(ev)
        return False

    # ------------------------------------------------------------ top bar (user 12-04: like PlunderHub's)
    def _top_bar(self) -> Gtk.Widget:
        drag = Gtk.EventBox()
        drag.get_style_context().add_class("top-bar")
        drag.connect("button-press-event", self._on_top_press)
        # a narrow window: the Ko-fi pill steps aside (Settings > About has it too) - small screens, user 12-10
        bar = reflow.Droppable(spacing=8)
        bar.set_margin_top(12)
        bar.set_margin_bottom(8)
        bar.set_margin_start(16)
        bar.set_margin_end(12)
        drag.add(bar)
        bar.pack_start(self.search, False, False, 0)
        if not is_tiling_window_manager():
            win_ctl = True
        else:
            win_ctl = False
        # Ko-fi and Report bug, words only, each on a pill of its own - as PlunderHub's top bar (user 12-06)
        import webbrowser
        from plundergear.constants import KOFI_URL
        pills = []
        for text, tip, cb in (("Ko-fi", "Support the crew on Ko-fi", lambda *_: webbrowser.open(KOFI_URL)),
                              ("Report bug", "Report a bug", lambda *_: self.report_bug())):
            b = Gtk.Button(label=text)
            b.set_can_focus(False)
            b.set_tooltip_text(tip)
            b.connect("clicked", cb)
            pill = Gtk.Box()
            pill.get_style_context().add_class("top-pill")
            pill.set_valign(Gtk.Align.CENTER)
            pill.pack_start(b, False, False, 0)
            pills.append(pill)
        if win_ctl:       # a tiling compositor places and closes windows itself
            ctl = Gtk.Box(spacing=2)
            ctl.get_style_context().add_class("top-winctl")
            ctl.set_valign(Gtk.Align.CENTER)
            for icon, tip, cb, extra in (("window-minimize-symbolic", "Minimise", lambda *_: self.iconify(), ""),
                                         ("window-maximize-symbolic", "Maximise", lambda *_: self._toggle_max(), ""),
                                         ("window-close-symbolic", "Close", lambda *_: self.close(),
                                          "window-close-btn")):
                b = Gtk.Button()
                b.set_can_focus(False)
                b.set_tooltip_text(tip)
                img = Gtk.Image()
                img.lucide_plain = True            # the window buttons in the text colour, as PlunderHub's
                img.set_from_icon_name(icon, Gtk.IconSize.BUTTON)
                img.set_pixel_size(18)
                b.add(img)
                if extra:
                    b.get_style_context().add_class(extra)
                b.connect("clicked", cb)
                ctl.pack_start(b, False, False, 0)
            ctl.set_margin_start(10)
            bar.pack_end(ctl, False, False, 0)
        for pill in reversed(pills):
            bar.pack_end(pill, False, False, 0)
        bar.droppable(pills[:1], 8)
        return drag

    def report_bug(self):
        from plundergear import bug_report
        bug_report.show(self)

    def _toggle_max(self):
        if self.is_maximized():
            self.unmaximize()
        else:
            self.maximize()

    def _welcome_again(self):
        from plundergear import welcome
        welcome.show(self)

    def _on_top_press(self, _w, ev) -> bool:
        if ev.button != 1:
            return False
        if ev.type == Gdk.EventType._2BUTTON_PRESS:
            self._toggle_max()
            return True
        if ev.type == Gdk.EventType.BUTTON_PRESS:
            self.begin_move_drag(ev.button, int(ev.x_root), int(ev.y_root), ev.time)
            return True
        return False

    # ------------------------------------------------------------ search
    def _on_search(self, entry):
        q = entry.get_text().strip()
        for c in self.hits.get_children():
            self.hits.remove(c)
        if not q:
            self.hits_sw.hide()
            self.side_sw.show()
            return
        found = self._search_mod.find(q)
        for h in found:
            self.hits.add(self._hit_row(h.title, h.where, h))
        # anything else: maybe a program - Programs' own search
        self.hits.add(self._hit_row(f"“{q}” in Programs", "Programs › search Arch, Flathub and the AUR", q))
        self.side_sw.hide()
        self.hits_sw.get_child().show_all()          # (show_all stops at a no_show_all widget: its insides here)
        self.hits_sw.show()

    def _hit_row(self, title, where, target):
        row = Gtk.ListBoxRow()
        row.target = target
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        box.get_style_context().add_class("side-hit")
        t = _label(title, "side-title")
        t.set_line_wrap(True)                        # a long one wraps (readable), the menu stays its width
        t.set_max_width_chars(26)
        box.pack_start(t, False, False, 0)
        w = _label(where, "side-sub")
        w.set_ellipsize(Pango.EllipsizeMode.END)
        box.pack_start(w, False, False, 0)
        row.add(box)
        return row

    def _search_first(self, _e):
        row = self.hits.get_row_at_index(0)
        if row is not None and self.hits_sw.get_visible():
            self._search_go(row)

    def _search_clear(self):
        self.search.set_text("")
        self.set_focus(None)

    def _search_go(self, row):
        target = getattr(row, "target", None)
        if target is None:
            return
        self._search_clear()
        if isinstance(target, str):                     # a program: Programs' search does the rest
            self.goto("programs")
            self.cargo.search.set_text(target)
            self.cargo.search.grab_focus()
            self.cargo.search.set_position(-1)
            return
        self.goto(target.section, target.tab)
        if target.find:
            GLib.timeout_add(350, self._flash, target.find, 0)

    def _flash(self, text: str, tries: int):
        """Scroll to the line with that title in the shown page and light its card up for a moment."""
        page = self.stack.get_visible_child()
        lbl = self._find_label(page, text)
        if lbl is None:
            if tries < 8:                                # the tab may still be reading (First aid, Tweaks)
                GLib.timeout_add(400, self._flash, text, tries + 1)
            return False
        # the line itself lights up: in a card of several lines that line, else the whole card
        card, child = lbl, None
        while card is not None and not any(card.get_style_context().has_class(c)
                                           for c in ("card", "check-row", "app-card")):
            child, card = card, card.get_parent()
        if card is None:
            card = lbl
        elif child is not None and len([c for c in card.get_children() if not isinstance(c, Gtk.Separator)]) > 2:
            card = child
        sw = card.get_parent()
        while sw is not None and not isinstance(sw, Gtk.ScrolledWindow):
            sw = sw.get_parent()
        if sw is not None:
            c = card.translate_coordinates(sw.get_child(), 0, 0)
            if c is not None:
                adj = sw.get_vadjustment()
                adj.set_value(max(0, min(adj.get_upper() - adj.get_page_size(), c[1] - 120)))
        ctx = card.get_style_context()
        ctx.add_class("search-flash")
        GLib.timeout_add(1600, lambda: (ctx.remove_class("search-flash"), False)[1])
        return False

    def _find_label(self, w, text):
        if isinstance(w, Gtk.Label) and i18n.same(w.get_text(), text) and w.get_mapped():
            return w
        if isinstance(w, Gtk.Container):
            for c in w.get_children():
                r = self._find_label(c, text)
                if r is not None:
                    return r
        return None

    def _narrow_check(self, _w, alloc):
        ctx = self.get_style_context()
        narrow = ctx.has_class("pg-narrow")
        want = alloc.width < (1000 if narrow else 960)          # a little slack: no flip-flop
        if want != narrow and alloc.width > 1 and not self._narrow_idle:
            def flip():
                self._narrow_idle = 0
                (ctx.add_class if want else ctx.remove_class)("pg-narrow")
                return False
            self._narrow_idle = GLib.idle_add(flip)

    # ------------------------------------------------------------ back to top (every page)
    def _watch_scroller(self, hint, *_a) -> bool:
        sw = hint[0] if isinstance(hint, (list, tuple)) else hint
        if (not isinstance(sw, Gtk.ScrolledWindow) or getattr(sw, "_pg_top_watch", False)
                or sw.get_toplevel() is not self):
            return True
        sw._pg_top_watch = True
        sw.get_vadjustment().connect("value-changed", lambda *_: self._top_check(sw))
        inner = sw.get_child()
        if isinstance(inner, Gtk.Viewport):          # add() wraps a box in a viewport: a margin on THAT is a fixed
            inner = inner.get_child()                # band cutting the page off - it belongs to the content
        if self._in_page(sw) and isinstance(inner, Gtk.Box):
            # a whole-page scroller: room under the last line (scrolls with it), the pill never covers its buttons;
            # judged once it has its real height (at map it can still be 1 px)
            def room(_w, alloc):
                if alloc.height <= 1:
                    return
                sw.disconnect(sw._pg_room)
                if alloc.height >= self.stack.get_allocated_height() - 220:
                    inner.set_margin_bottom(max(inner.get_margin_bottom(), 70))
            sw._pg_room = sw.connect("size-allocate", room)
            # a narrow window (small screen / big scale, user 12-10): the page's side margins shrink, so the
            # cards keep their room; judged from the scroller's width (the margins don't change it)
            wide = (inner.get_margin_start(), inner.get_margin_end())
            if min(wide) > 14:
                def edges(_w, alloc, inner=inner, wide=wide):
                    narrow = inner.get_margin_start() < wide[0]
                    want = alloc.width < (600 if narrow else 576)       # a little slack: no flip-flop
                    if want != narrow and alloc.width > 1:
                        GLib.idle_add(lambda: (inner.set_margin_start(14 if want else wide[0]),
                                               inner.set_margin_end(14 if want else wide[1]), False)[-1])
                sw.connect("size-allocate", edges)
        return True

    def _in_page(self, sw) -> bool:
        w = sw
        while w is not None:
            if w is self.stack:
                return True
            w = w.get_parent()
        return False

    def _top_check(self, sw):
        """Show the pill while the page's own scroller is down a bit (only on a change: no work per frame)."""
        show = False
        if sw is not None and sw.get_mapped() and self._in_page(sw):
            adj = sw.get_vadjustment()
            if adj.get_page_size() > 250:
                show = adj.get_value() > 400
                if show:
                    self._top_sw = sw
                elif self._top_sw is not sw:
                    return
        if sw is None:
            self._top_sw = None
        if show:
            from plundergear.settings_page import back_to_top_on
            show = back_to_top_on()                      # Settings > General (user 12-06)
        if show != self.top_btn.get_visible():
            self.top_btn.set_visible(show)

    def _to_top(self, *_):
        """Glides back up like PlunderHub: longer for a longer way, easing in and out, a step per frame."""
        sw = self._top_sw
        if sw is None:
            return
        sw.set_kinetic_scrolling(False)             # stop a wheel's leftover momentum fighting the glide
        sw.set_kinetic_scrolling(True)
        adj = sw.get_vadjustment()
        start_v = adj.get_value()
        delta = adj.get_lower() - start_v
        dur = int(1_000_000 * min(1.1, 0.45 + abs(delta) / 6000))
        self._top_anim += 1
        me = self._top_anim
        t0 = {"us": None}

        def step(_w, clock):
            if me != self._top_anim:
                return False
            now = clock.get_frame_time()
            if t0["us"] is None:
                t0["us"] = now
            t = min(1.0, (now - t0["us"]) / dur)
            eased = 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2
            adj.set_value(start_v + delta * eased)
            return t < 1.0
        sw.add_tick_callback(step)

    # ------------------------------------------------------------ going back (mouse side button)
    def _on_button(self, _w, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS:
            return False
        if ev.button == 8:                          # the mouse's side "back" button
            self.go_back()
            return True
        if ev.button == 1 and isinstance(self.get_focus(), Gtk.Entry):
            self.set_focus(None)                    # a click beside a text box leaves it (its hint shows again)
        return False

    def go_back(self):
        if self.section_shown() == "programs" and self.cargo.go_back():
            return
        while self._hist:
            key, tab = self._hist.pop()
            if (key, tab) == self._cur:
                continue
            self._nav_quiet = True
            try:
                self.goto(key, tab)
            finally:
                self._nav_quiet = False
            return

    def _on_row(self, _lb, row):
        if row is None or getattr(row, "page_key", None) is None or getattr(self, "_going", False):
            return
        self.goto(row.page_key)


class App(Gtk.Application):
    def __init__(self):
        # --updates (the tray icon's button): open on Dry dock -> Updates; a running copy gets it too
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win = None
        self.tray = None
        self.quitting = False
        self._hidden_start = False

    def do_startup(self):
        Gtk.Application.do_startup(self)
        from plundergear import icons as _icons
        _icons.warm_start()                                 # last run's pictures drawn in a thread meanwhile
        from plundergear import i18n
        i18n.hook()                                         # every text on its way to the screen: translated
        if not os.environ.get("PLUNDERGEAR_SELFTEST") and not os.environ.get("PLUNDERGEAR_APPID"):
            i18n.write_widget_texts()                       # the panel buttons: the same language
        theme.register_fonts()
        theme.load_css()

    def do_command_line(self, cmd):
        args = cmd.get_arguments()[1:]
        # --hidden (started with the computer): only the tray icon, the window waits for a click
        self._hidden_start = "--hidden" in args and self.win is None and tray_icon.wanted()
        self.activate()
        if "--updates" in args:
            self.win.show_updates()
        elif "--open" in args and args.index("--open") + 1 < len(args):     # a panel button: --open snapshots
            from plundergear import sections
            page, _c, ptab = args[args.index("--open") + 1].partition(":")     # settings:system (the tray)
            key, tab = sections.place(page, ptab or None)
            self.win.goto(key, tab) if tab else self.win.goto(key)
            self.win.present()
        return 0

    def do_activate(self):
        if self.win is None:
            from plundergear import selftest
            if selftest.ON:
                selftest.catch_errors()
            from plundergear import fit_guard
            fit_guard.install()                         # every other window stays on the screen (user 12-17)
            from plundergear import language_window
            if language_window.wanted():                # the very first start: the language first (user 12-06)
                language_window.run()
            t0 = GLib.get_monotonic_time()
            self.win = MainWindow(self)
            self.tray = tray_icon.TrayIcon(self)
            _drop_old_tray_widget()
            if tray_icon.wanted():
                self.tray.start()
            from plundergear import welcome
            GLib.timeout_add(700, lambda: welcome.first_start(self.win))
            hidden = self._hidden_start and self.tray.icon is not None
            self._hidden_start = False
            if hidden:
                self.win.get_child().show_all()     # built, not shown: the tray's Show brings it
                return
            self.win.show_all()
            if selftest.ON:
                print(f"[self-test] info: window built in {(GLib.get_monotonic_time() - t0) // 1000} ms", flush=True)
                selftest.start(self, self.win)
        self.win.present()
        if os.environ.get("PLUNDERGEAR_SHOT"):
            # dev aid: PLUNDERGEAR_SHOT=<file.png>[:seconds] - the window draws itself into a picture
            # (no screen capture: works while another window has the focus)
            path, _sep, secs = os.environ["PLUNDERGEAR_SHOT"].partition(":")
            GLib.timeout_add(int(float(secs or 10) * 1000), self._self_shot, path)
            if os.environ.get("PLUNDERGEAR_SHOT_END"):     # ... with the page scrolled to its bottom
                GLib.timeout_add(int(float(secs or 10) * 1000) - 1500, self._shot_scroll_end)

    # ------------------------------------------------------------ the tray icon's menu
    def show_window(self, key=None, tab=None):
        if key:
            self.win.goto(key, tab) if tab else self.win.goto(key)
        self.win.show()
        self.win.present()

    def toggle_window(self):
        if self.win.get_visible():
            self.win.hide()
        else:
            self.show_window()

    def quit_from_tray(self):
        """Quit: as closing the window without the tray - running work is finished first (_on_close)."""
        self.quitting = True
        self.win.close()

    def set_tray(self, on: bool):
        """Settings' "Use tray icon"."""
        if on:
            self.tray.start()
        else:
            self.tray.stop()

    def _shot_scroll_end(self):
        def walk(w):
            if isinstance(w, Gtk.ScrolledWindow) and w.get_mapped():
                a = w.get_vadjustment()
                a.set_value(a.get_upper() - a.get_page_size())
            if isinstance(w, Gtk.Container):
                for c in w.get_children():
                    walk(c)
        walk(self.win)
        return False

    def _self_shot(self, path):
        import cairo
        w = self.win
        alloc = w.get_allocation()
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, alloc.width, alloc.height)
        cr = cairo.Context(surf)
        w.draw(cr)
        for top in Gtk.Window.list_toplevels():        # a window opened over it (news, log)
            if top is not w and top.get_visible() and top.get_transient_for() is w:
                a = top.get_allocation()
                cr.save()
                cr.translate((alloc.width - a.width) / 2, (alloc.height - a.height) / 2)
                top.draw(cr)
                cr.restore()
        surf.write_to_png(path)
        if os.environ.get("PLUNDERGEAR_APPID"):        # the screenshot copy closes itself
            for top in Gtk.Window.list_toplevels():    # a modal dialog's own loop would keep it alive
                if isinstance(top, Gtk.Dialog) and top.get_visible():
                    top.response(Gtk.ResponseType.CANCEL)
            self.quit()
        return False


def _drop_old_tray_widget():
    """Until 12-06 "Use tray icon" put the Plasma widget "PlunderGear Update" by the tray; now the app has its
    own icon (user 12-06): the widget it put there is taken away once (the panel restarts once)."""
    from plundergear import settings
    if settings.get("tray_icon") is not True or os.environ.get("PLUNDERGEAR_APPID") or os.environ.get("PLUNDERGEAR_SELFTEST"):
        return
    settings.set("tray_icon", None)

    def work():
        from plundergear import tray
        if tray.on_kde():
            tray.disable()
    threading.Thread(target=work, daemon=True).start()


def main():
    if not os.environ.get("PLUNDERGEAR_SELFTEST"):
        from plundergear import diagnostics
        diagnostics.catch_errors()        # errors.log: the last ones go into a bug report file
    GLib.set_prgname("plundergear")
    GLib.set_application_name("PlunderGear")
    rc = App().run(sys.argv)
    from plundergear import selftest
    return selftest.exit_code if selftest.ON else rc
