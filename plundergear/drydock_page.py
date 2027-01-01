# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Dry dock page: Updates (with the Arch news), Snapshots, Clean-up, Mirrors.

The changes are jobs in Cargo's queue (same bar, same one password); this page reads the state in
threads (drydock.py) and redraws when a job ends or Cargo's update check comes back."""

import os
import re
import shutil
import subprocess
import threading
import time
from typing import Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from plundergear.attempt import attempt
from plundergear.dialogs import no_wheel
from plundergear import reflow
from plundergear.reflow import Cols, Flex
from plundergear import drydock, i18n, sources, theme  # noqa: E402
from plundergear.i18n import tr  # noqa: E402
from plundergear.cargo_index import Entry, SourceRef  # noqa: E402
from plundergear.cargo_page import CargoPage  # noqa: E402
from plundergear.installer import Job, aur_helper  # noqa: E402

TABS = [("updates", "Updates"), ("news", "Arch news"), ("history", "History"), ("firmware", "Firmware"), ("mirrors", "Mirrors"),
        ("snapshots", "Snapshots"), ("clean", "Clean-up"), ("services", "Services"), ("configs", "Settings files"),
        ("drivehealth", "Drive health"), ("commands", "Commands"), ("messages", "System messages")]
SOURCE_NAME = {"pacman": drydock.system_name(), "aur": "AUR", "flatpak": "Flathub"}
KEYRINGS = drydock.KEYRINGS
DRY_ACTIONS = ("update", "clean", "mirrors", "sources", "snapper-setup", "snapper-restore", "snapper-part", "snapper-tidy", "snapper-keep", "service", "config", "firmware",
               "restart-stale", "back", "let-update")


def _show_backups(parent):
    """/etc/pacman.d in the file manager with the mirror list backups picked (FileManager1 - Dolphin,
    Nautilus, Nemo...), else just the folder."""
    d = "/etc/pacman.d"
    try:
        files = sorted(os.path.join(d, f) for f in os.listdir(d) if "mirrorlist-backup" in f)
    except OSError:
        files = []
    if files:
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                          "org.freedesktop.FileManager1", "ShowItems",
                          GLib.Variant("(ass)", ([GLib.filename_to_uri(f, None) for f in files], "")),
                          None, Gio.DBusCallFlags.NONE, 5000, None)
            return
        except Exception:
            pass
    Gtk.show_uri_on_window(parent, GLib.filename_to_uri(d, None), Gdk.CURRENT_TIME)


def _is_timeshift(job) -> bool:
    """Cargo's Timeshift job, whatever entry it came from (AppStream app, package, pick)."""
    return getattr(job.source, "name", "") == "timeshift" or job.entry.key == "pkg:timeshift" or \
        bool(job.entry.pick and job.entry.pick.id == "timeshift")


def _label(text, css="", wrap=False, xalign=0.0, lines=0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap or "hero-title" in css.split():       # a big title folds too: big letters, a narrow window (user 12-14)
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if lines:
            lbl.set_lines(lines)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
    elif lines:     # one line cut with "…" - else a long text (a snapshot's package list) widens the window
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
    return lbl


def _card(*classes, vertical=False, spacing=14) -> Gtk.Box:
    from plundergear import reflow
    return reflow.card_box(classes, vertical, spacing)


def _button(text, css="accent", cb=None, sensitive=True) -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.set_sensitive(sensitive)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


PAGE_NEWS = 10
PAGE_SNAPS = 8
OLD_RED, NEW_GREEN = "#ff7b7b", "#3df58a"      # as the update button on the panel shows them


def version_markup(old: str, new: str) -> str:
    """old -> new with the part that changed coloured: what goes red, what comes bold green (the same
    look as the panel's update button: the split is after the last separator both still share)."""
    from html import escape
    if not old:
        return f'<span foreground="{NEW_GREEN}"><b>{escape(new)}</b></span>'
    i = 0
    while i < min(len(old), len(new)) and old[i] == new[i]:
        i += 1
    cut = max((old.rfind(c, 0, i) for c in ".-:+_~"), default=-1) + 1 if i < min(len(old), len(new)) else i
    # date versions (20261022 -> 20261122): split inside the date at year / month, not the whole number
    import re as _re
    if _re.match(r"\d{8}", old[cut:]) and _re.match(r"\d{8}", new[cut:]):
        off = i - cut
        cut += 6 if off >= 6 else 4 if off >= 4 else 0
    same = escape(old[:cut])
    return (f'{same}<span foreground="{OLD_RED}">{escape(old[cut:])}</span>  →  '
            f'{same}<span foreground="{NEW_GREEN}"><b>{escape(new[cut:])}</b></span>')


def pager(pages: int, current: int, on_page) -> Gtk.Widget:
    """‹ 1 2 3 › under a long list."""
    box = Gtk.Box(spacing=6)
    box.set_halign(Gtk.Align.CENTER)
    box.get_style_context().add_class("pager")

    def btn(text, page, on=False, sensitive=True):
        b = Gtk.Button(label=text)
        b.get_style_context().add_class("chip")
        if on:
            b.get_style_context().add_class("chip-on")
        b.set_sensitive(sensitive)
        b.connect("clicked", lambda *_: on_page(page))
        box.pack_start(b, False, False, 0)
    btn("‹", current - 1, sensitive=current > 0)
    for p in range(pages):
        btn(str(p + 1), p, on=p == current)
    btn("›", current + 1, sensitive=current < pages - 1)
    return box


class ReadWindow(Gtk.Window):
    """One Arch news item in full: title, date, the text, Read it on archlinux.org, Close."""

    def __init__(self, parent, n):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_decorated(False)
        self.set_titlebar(Gtk.Box())
        self.get_style_context().add_class("notes-window")
        w, h = parent.get_size() if parent else (1200, 800)
        self.set_default_size(min(860, int(w * 0.8)), min(640, int(h * 0.8)))
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.connect("key-press-event", lambda _w, e: e.keyval == 65307 and self.destroy())
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(outer)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        head.get_style_context().add_class("notes-head")
        if n.manual:
            tag = _label("MANUAL STEP", "news-tag")
            tag.set_halign(Gtk.Align.START)
            head.pack_start(tag, False, False, 0)
        head.pack_start(_label(i18n.Raw(n.title), "hero-title", wrap=True), False, False, 0)
        head.pack_start(_label(time.strftime("%Y-%m-%d", time.localtime(n.when)) if n.when else "", "card-note"),
                        False, False, 0)
        outer.pack_start(head, False, False, 0)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_overlay_scrolling(False)
        self.text = _label("Reading…", "news-body", wrap=True)
        self.text.set_selectable(True)
        self.text.set_valign(Gtk.Align.START)
        for side in ("top", "bottom", "start", "end"):
            getattr(self.text, f"set_margin_{side}")(24)
        sc.add(self.text)
        outer.pack_start(sc, True, True, 0)
        foot = Gtk.Box(spacing=10)
        foot.get_style_context().add_class("notes-head")
        web = _button("Read it on archlinux.org", "accent",
                      cb=lambda: Gtk.show_uri_on_window(self, n.link, Gdk.CURRENT_TIME))
        foot.pack_end(_button("Close", "chip", cb=self.destroy), False, False, 0)
        foot.pack_end(web, False, False, 0)
        outer.pack_start(foot, False, False, 0)
        self.show_all()

        def work():
            text = attempt("", drydock.news_text, n)
            GLib.idle_add(self._show, text)
        threading.Thread(target=work, daemon=True).start()

    def _show(self, markup):
        try:
            self.text.set_markup(i18n.Raw(markup))
        except Exception:
            self.text.set_text(i18n.Raw(re.sub(r"<[^>]+>", "", markup)))
        return False


def _ago(t: float) -> str:
    if not t:
        return "never"
    d = time.time() - t
    if d < 3600:
        return "just now"
    if d < 7200:
        return "an hour ago"
    if d < 86400:
        return f"{int(d // 3600)} hours ago"
    days = int(d // 86400)
    return "yesterday" if days == 1 else f"{days} days ago"


def fill_bit_by_bit(flow, rows, make, first: int = 60, more: int = 30):
    """A long list, complete: the first screens at once, the rest a few at a time while the window is idle - it never
    stands still for hundreds of cards. Stops when the page is built again."""
    rows = list(rows)
    st = {"at": first, "alive": True}
    flow.connect("destroy", lambda *_: st.update(alive=False))
    for r in rows[:first]:
        make(r)

    def go():
        if not st["alive"] or st["at"] >= len(rows):
            return False
        for r in rows[st["at"]:st["at"] + more]:
            make(r)
        st["at"] += more
        flow.show_all()
        return st["at"] < len(rows)
    if len(rows) > first:
        GLib.idle_add(go)


class DryDockPage:
    def __init__(self, cargo: CargoPage, on_count=None):
        self.cargo = cargo
        self.on_count = on_count            # the sidebar's update count
        self.tab = os.environ.get("PLUNDERGEAR_DD_TAB") or "updates"
        # dev aid: PLUNDERGEAR_FAKE_STALE=a.service,b.service - the "still use the old files" card (screenshots)
        self.stale = [s for s in os.environ.get("PLUNDERGEAR_FAKE_STALE", "").split(",") if s]
        self.news: Optional[List[drydock.News]] = None
        self.news_open = False              # the Arch news list starts folded
        self.snaps: Optional[drydock.SnapState] = None
        self.clean: Optional[List[drydock.CleanItem]] = None
        self.picked: Dict[str, bool] = {}
        self.after: Optional[dict] = None   # restart / config files, read after an update
        self._busy_seen = False
        self._loading = set()
        self._again: Dict = {}             # what was asked again while being read

        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.widget.set_overlay_scrolling(False)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for side in ("top", "bottom", "start", "end"):
            getattr(outer, f"set_margin_{side}")(28 if side in ("top", "bottom") else 32)
        self.widget.add(outer)
        self.title_lbl = _label("Dry dock", "page-title")
        self.sub_lbl = _label("Updates, snapshots, clean-up and mirrors", "page-sub")
        outer.pack_start(self.title_lbl, False, False, 0)
        outer.pack_start(self.sub_lbl, False, False, 0)
        self.on_counts = None
        self.on_clean = None                      # Deck's Clean-up card: the list as measured, None = measure again
        tabs = Gtk.Box(spacing=8)
        self.tabs_row = tabs
        self.tab_buttons: Dict[str, Gtk.Button] = {}
        for key, title in TABS:
            b = Gtk.Button(label=title)
            b.get_style_context().add_class("chip")
            b.get_style_context().add_class("tab-chip")
            b.connect("clicked", lambda _b, k=key: self.show_tab(k))
            tabs.pack_start(b, False, False, 0)
            self.tab_buttons[key] = b
        outer.pack_start(tabs, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.pack_start(self.body, False, False, 0)

        cargo.listeners.append(self._changed)
        self._stale = False
        self.widget.connect("map", lambda *_a: self._stale and self._redraw())
        if not hasattr(cargo, "finished_hooks"):
            cargo.finished_hooks = []
        cargo.finished_hooks.append(self._job_done)
        if not hasattr(cargo, "stamp_hooks"):
            cargo.stamp_hooks = []
        cargo.stamp_hooks.append(self._panel_changed)
        if not hasattr(cargo, "updated_hooks"):
            cargo.updated_hooks = []
        cargo.updated_hooks.append(self._pkg_updated)
        self._upd_rows: Dict[str, tuple] = {}     # name -> (FlowBoxChild, its section's count label, kind)
        self._gone: set = set()                   # put in by the running / last update (until the next look)
        self._gone_for = None
        self.restart_for = ""               # after Restore: a restart finishes it
        self._load("news", self._read_news)
        self._load("snaps", self._read_snaps)
        self._load("after", self._read_after)
        self.health = None
        self._load("health", self._read_health)
        from plundergear import holds as _holds
        _holds.HEALTH_HOOKS.append(lambda: self._load("health", self._read_health) and False)
        # updates are looked for as the gear says (user 12-01; one setting with the panel widget): at start
        # (Cargo, once its lists are read) and/or every hour / N minutes or hours; the news every hour
        GLib.timeout_add_seconds(3600, self._hourly)
        self._started = time.time()
        GLib.timeout_add_seconds(60, self._schedule)

    def _panel_changed(self, name: str):
        """A panel button changed something this page shows: a snapshot taken, a clean-up run."""
        if name == "snapshots":
            self._load("snaps", self._read_snaps)
        elif name == "updated":                          # the panel's / a notification's update ended
            self._read_again()
            self._redraw()
        elif name == "clean.json":
            import json
            from plundergear import tray_update
            try:
                state = json.loads((tray_update.RUN / "clean.json").read_text()).get("state")
            except (OSError, ValueError):
                state = ""
            if state in ("done", "failed"):              # measured again when Clean-up shows
                self._remeasure()

    def _hourly(self) -> bool:
        self._load("news", self._read_news)
        return True

    def _schedule(self) -> bool:
        from plundergear import tray as tray_mod
        cfg = tray_mod.check_settings()
        every = {"hourly": 3600, "none": 0}.get(cfg["repeat"],
                                                cfg["every"] * (60 if cfg["unit"] == "minutes" else 3600))
        if every and getattr(self.cargo, "update_error", ""):
            every = min(every, 300)                      # nothing answered: not a whole hour until the next try
        last = getattr(self.cargo, "last_look", 0) or self._started
        if every and time.time() - last >= every and self.cargo.index and self.cargo.installer.current is None:
            self.cargo._check_updates()
        return True

    # ------------------------------------------------------------ reading (threads)
    def _load(self, what, fn):
        if what in self._loading:
            # asked again while reading (a snapshot taken meanwhile): read once more after this one
            self._again[what] = fn
            return
        self._loading.add(what)

        def work():
            try:
                res = fn()
            except Exception:
                res = None
            GLib.idle_add(self._loaded_then_again, what, res)
        threading.Thread(target=work, daemon=True).start()

    def _read_news(self):
        return drydock.news()

    def _read_snaps(self):
        return drydock.snap_state()

    def _read_after(self):
        return {"restart": drydock.restart_needed(), "configs": drydock.config_leftovers()}

    def _read_health(self):
        from plundergear import holds
        try:
            drives = [d for d in holds.read_disks() if d.kind not in ("usb", "sd")]
            holds.read_health(drives)
        except Exception:
            drives = []
        configs = drydock.config_leftovers()
        # each one's risk read here too: it opens both copies (7 s on the window's thread in a cold VM, 12-09)
        return {"units": drydock.failed_units(), "disks": drydock.disks(), "configs": configs,
                "advice": {p: drydock.config_advice(p) for p in configs},
                "risk": {p: drydock.config_risk(p) for p in configs}, "firmware": drydock.firmware(), "drives": drives}

    def _drive_health_card(self, d) -> Gtk.Widget:
        from plundergear.sysinfo import human_size
        hl = d.health or {}
        ok = hl.get("ok")
        c = _card("check-row", vertical=True, spacing=10)
        top = Gtk.Box(spacing=10)
        names = reflow.wrap(10)                          # the details go on a new line when narrow
        reflow.wrap_add(names, _label(d.model or d.name, "card-value-sm", wrap=True))
        kind = {"nvme": "NVMe SSD", "ssd": "SSD", "hdd": "Hard disk"}.get(d.kind, "Drive")
        reflow.wrap_add(names, _label(f"{kind} · {human_size(d.size)} · {d.path}", "card-note"))
        top.pack_start(names, True, True, 0)
        tag = _label("HEALTHY" if ok else ("PROBLEM" if ok is False else "NOT KNOWN"),
                            "src-tag " + ("src-tag-on" if ok else "src-tag-warn" if ok is False else ""))
        tag.set_valign(Gtk.Align.START)
        top.pack_end(tag, False, False, 0)
        c.pack_start(top, False, False, 0)
        cells = []
        t = hl.get("temp")
        if t is not None:
            warn, hot = (50, 60) if d.kind == "hdd" else (65, 75)
            cells.append(("Temperature", f"{t} °C", "stat-hot" if t >= hot else "stat-warn" if t >= warn else "stat-ok"))
        if hl.get("hours") is not None:
            hrs = int(hl["hours"])
            cells.append(("Powered on", f"{hrs:,} h ({hrs / 8766:.1f} y)" if hrs >= 8766 else f"{hrs:,} h", "stat-plain"))
        if hl.get("wear") is not None:
            w = int(hl["wear"])
            cells.append(("Worn", f"{w}%", "stat-hot" if w >= 90 else "stat-warn" if w >= 70 else "stat-ok"))
        if hl.get("spare") is not None:
            sp = int(hl["spare"])
            cells.append(("Spare left", f"{sp}%", "stat-hot" if sp < 10 else "stat-warn" if sp < 30 else "stat-ok"))
        if hl.get("written"):
            cells.append(("Written in all", drydock.human(int(hl["written"])), "stat-plain"))
        if hl.get("read"):
            cells.append(("Read in all", drydock.human(int(hl["read"])), "stat-plain"))
        if hl.get("cycles") is not None:
            cells.append(("Switched on", f"{int(hl['cycles']):,} times", "stat-plain"))
        if hl.get("unsafe") is not None:
            cells.append(("Power cuts", f"{int(hl['unsafe']):,}", "stat-plain"))
        for key, cap in (("bad", "Errors"), ("realloc", "Moved sectors"), ("pending", "Waiting sectors")):
            v = hl.get(key)
            if v is not None:
                cells.append((cap, f"{int(v):,}", "stat-hot" if v else "stat-ok"))
        grid = Cols(4, spacing=10)                       # fewer columns on a narrow window
        for cap, val, lvl in cells:
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            cell.get_style_context().add_class("stat-cell")
            cell.get_style_context().add_class(lvl)
            cell.pack_start(theme.stat_caption(_label(cap.upper(), "card-title stat-cap")), True, True, 0)
            cell.pack_start(_label(val, "stat-val"), False, False, 0)
            grid.add_cell(cell)
        if cells:
            c.pack_start(grid, False, False, 0)
        else:
            c.pack_start(_label("This drive doesn't tell how it is (no SMART).", "card-note"), False, False, 0)
        if hl.get("note"):
            c.pack_start(_label("⚠ " + hl["note"], "clean-warn", wrap=True), False, False, 0)
        # bad sectors: find them and fix the safe ones (user's friend 12-16)
        trouble = bool(hl.get("pending") or hl.get("bad"))
        row = Gtk.Box(spacing=10)
        row.pack_start(_label("Unreadable sectors can be found and fixed." if trouble else
                              "Look for sectors that can't be read.", "card-note", wrap=True), True, True, 0)
        row.pack_end(_button("Find and fix…" if trouble else "Bad sectors…", "accent" if trouble else "chip",
                             cb=lambda d=d: self._sectors(d)), False, False, 0)
        c.pack_start(row, False, False, 0)
        return c

    def _sectors(self, d):
        from plundergear import sectors_window
        sectors_window.open_for(self.widget.get_toplevel(), d, self.cargo)

    def _read_clean(self):
        return drydock.measure()

    def _loaded_then_again(self, what, res):
        self._loaded(what, res)
        fn = self._again.pop(what, None)
        if fn is not None:
            self._load(what, fn)
        return False

    def _loaded(self, what, res):
        self._loading.discard(what)
        if what == "news":
            self.news = res or []
            if os.environ.get("PLUNDERGEAR_NEWS") and self.news:     # dev aid: open that news item
                n = self.news[int(os.environ.pop("PLUNDERGEAR_NEWS"))]
                GLib.timeout_add(600, lambda: ReadWindow(self.widget.get_toplevel(), n) and False)
        elif what == "messages":
            self.msgs = res if res is not None else (getattr(self, "msg_boot", "0"), [])
        elif what == "history":
            self.hist = res if res is not None else ([], {}, [])
        elif what == "lastup":
            pass                                      # drydock keeps it; the redraw below shows it
        elif what == "snaps":
            self.snaps = res
            if getattr(self, "on_snaps", None):           # Deck's Snapshots card: when the last one was taken
                self.on_snaps(res)
        elif what == "after":
            self.after = res
        elif what == "dropped":
            self._dropped = res or []
        elif what == "health":
            self.health = res
        elif what == "clean":
            self.clean = res or []
            self.picked = {i.id: i.default for i in self.clean}
            if self.on_clean:
                self.on_clean(self.clean)
        self._redraw()
        return False

    # ------------------------------------------------------------ tabs
    def history_for(self, what: str, kind: str):
        """Deck's chip (user 12-09): History with only these packages (kind: plasma / mesa / nvidia)."""
        self.hist_only = (what, kind)
        self.hist_page = 0
        if self.tab == "history":
            self._redraw(top=True)

    def _hist_all(self):
        self.hist_only = None
        self._redraw(top=True)

    def show_tab(self, key: str):
        if key != "history":
            self.hist_only = None
        self.tab = key
        self._redraw(top=True)

    def _redraw(self, top=False):
        adj = self.widget.get_vadjustment().get_value()
        for k, b in self.tab_buttons.items():
            ctx = b.get_style_context()
            (ctx.add_class if k == self.tab else ctx.remove_class)("chip-on")
        n = len(self._updates())
        if self.on_count:
            self.on_count(n)
        if self.on_counts:
            self.on_counts(self.counts())
        if not self.widget.get_mapped():
            # not on screen: the counts above are enough now, the page is built when it is shown (VM round
            # 12-06: queue changes rebuilt hidden pages - seconds of frozen UI on Manjaro)
            self._stale = True
            return
        self._stale = False
        for c in self.body.get_children():
            self.body.remove(c)
        getattr(self, f"_build_{self.tab}")()
        self.body.show_all()
        self.widget.get_vadjustment().set_value(0 if top else adj)
        if os.environ.get("PLUNDERGEAR_DD_SCROLL"):        # dev aid: scroll down to <px>
            px = float(os.environ["PLUNDERGEAR_DD_SCROLL"])
            GLib.timeout_add(300, lambda: self.widget.get_vadjustment().set_value(px) and False)

    def _jobs(self) -> List[Job]:
        inst = self.cargo.installer
        return inst.waiting() + ([inst.current] if inst.current else [])

    def _job(self, action) -> Optional[Job]:
        return next((j for j in self._jobs() if j.action == action), None)

    def _changed(self):
        """A job started / ended or Cargo's update check came back."""
        busy = any(j.action in DRY_ACTIONS for j in self._jobs())
        if self._busy_seen and not busy:
            self._read_again()
        self._busy_seen = busy
        self._redraw()

    def _read_again(self):
        """After a job here or an update run from the panel: what it may have changed is read again."""
        self._load("snaps", self._read_snaps)
        self._load("after", self._read_after)
        self._load("health", self._read_health)
        if self.clean is not None:
            self.clean = None             # measure again when the tab shows
        self.mirrors_seen = None
        self.hist = None                  # History reads the log again

    def _job_done(self, job: Job):
        if job.action == "snapper-restore" and job.state == "done":
            self.restart_for = f"Back to snapshot {self._snap_no(job.snapshot)}" if job.snapshot else "Snapshot restored"
        if job.action in ("install", "remove") and _is_timeshift(job):
            self._load("snaps", self._read_snaps)        # Install Timeshift -> its card (not a Dry dock job)
        if job.action == "update":
            # a refused update (an old package must make room for a new one): offer it on the Updates tab
            self.conflicts = list(job.conflicts) if job.state == "failed" else []
            self.stale = list(getattr(job, "stale", []))
            if "aur" in job.parts and job.state == "done":
                aur = [os.path.expanduser(p) for p in ("~/.cache/yay", "~/.cache/paru") if os.path.isdir(os.path.expanduser(p))]
                self.aur_cache = drydock.du(*aur) if aur else 0
        if job.action == "restart-stale" and job.state == "done":
            self.stale = []

    def _restart_card(self, title: str, text: str) -> Gtk.Widget:
        c = _card("hero", "warn-hero")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label(title, "app-name"), False, False, 0)
        t.pack_start(_label(text, "card-note", wrap=True), False, False, 0)
        c.pack_start(t, True, True, 0)
        c.pack_end(_button("Restart now", cb=self._restart), False, False, 0)
        return c

    def _add(self, job: Job):
        self.cargo.installer.add(job)
        self._redraw()

    # ------------------------------------------------------------ updates
    def _updates(self) -> Dict[tuple, tuple]:
        return dict(self.cargo.updates)

    def _build_updates(self):
        ups = self._updates()
        checking = getattr(self.cargo, "_checking", False)
        job = self._job("update")
        by_kind: Dict[str, List] = {"pacman": [], "aur": [], "flatpak": []}
        for (kind, name), (old, new) in sorted(ups.items(), key=lambda kv: kv[0][1].lower()):
            by_kind.setdefault(kind, []).append((name, old, new))
        news_new = [n for n in (self.news or []) if n.new]
        manual = [n for n in news_new if n.manual]

        if not shutil.which("checkupdates"):
            c = _card("hero", "warn-hero")
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            t.pack_start(_label(f"{drydock.system_name()} updates can't be seen", "app-name"), False, False, 0)
            t.pack_start(_label(("Updates are found with checkupdates (package pacman-contrib), which is missing "
                                 "here. It also brings paccache for Clean-up."), "card-note", wrap=True),
                         False, False, 0)
            c.pack_start(t, True, True, 0)
            c.pack_end(_button("Install it", cb=lambda: self._install_pkg("pacman-contrib")), False, False, 0)
            self.body.pack_start(c, False, False, 0)
        hero = _card("hero")
        if ups:
            hero.get_style_context().add_class("warn-hero")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        # worked out off the window's thread (pacman -Q: 0.66 s on a fresh Garuda VM at start, 12-06)
        last = drydock.last_upgrade_known()
        if last is None:
            self._load("lastup", drydock.last_upgrade)
        if checking and not ups:
            title, line = "Looking for updates…", "Asking Arch, the AUR and Flathub."
        elif ups:
            # user 12-06: "EndeavourOS 1" read oddly - "1 from EndeavourOS, 2 from the AUR."
            parts = [f"{len(v)} from {'the AUR' if k == 'aur' else SOURCE_NAME[k]}" for k, v in by_kind.items() if v]
            title = f"{len(ups)} update{'s' if len(ups) > 1 else ''} waiting"
            line = ", ".join(parts) + "." + (f" Last full update {_ago(last)}." if last is not None else "")
        elif getattr(self.cargo, "update_error", ""):        # offline: not "up to date" (test 12-09)
            title, line = "Couldn't look for updates", self.cargo.update_error
        else:
            title = "Up to date"
            line = "Calm waters - nothing to install." + (f" Last full update {_ago(last)}." if last is not None
                                                          else "")
        texts.pack_start(_label(title, "hero-title"), False, False, 0)
        texts.pack_start(_label(line, "card-note", wrap=True), False, False, 0)
        if self.snaps is not None and ups:
            safe = ("A snapshot is taken first." if self.snaps.on and self.snaps.snap_pac
                    else "Timeshift takes a snapshot first." if not self.snaps.on and self.snaps.timeshift_auto
                    else "Tip: switch on Snapshots to undo a bad update.")
            texts.pack_start(_label(safe, "card-note", wrap=True), False, False, 2)
        if not ups and not checking and not getattr(self.cargo, "update_error", ""):   # user 12-06: all-good picture
            from plundergear.calm_art import Scene
            hero.pack_start(Scene("boat", 64), False, False, 0)
        hero.pack_start(texts, True, True, 0)
        if job is not None:
            hero.pack_end(_label("Waiting in line…" if job.state == "waiting" else "Updating…", "app-state"),
                          False, False, 0)
        elif getattr(self.cargo, "tray_state", "") == "running":      # the panel's Update all (user 12-01)
            hero.pack_end(_label("Updating from the panel…", "app-state"), False, False, 0)
        elif ups:
            hero.pack_end(_button("Update everything", cb=lambda: self._update(by_kind, manual)), False, False, 0)
        hero.pack_end(_button("Check again", "chip", cb=self.cargo._check_updates, sensitive=not checking),
                      False, False, 0)
        # user 12-01: the same gear as on the PlunderGear Update tile - when updates are looked for
        from plundergear import rigging_page, tray as tray_mod
        gear = Gtk.Button()
        cog = Gtk.DrawingArea()
        cog.set_size_request(18, 18)
        cog.connect("draw", rigging_page._draw_gear)
        gear.add(cog)
        gear.get_style_context().add_class("chip")
        gear.set_valign(Gtk.Align.CENTER)
        gear.set_tooltip_text("When it looks for updates - " + tray_mod.check_summary().lower())
        gear.connect("clicked", lambda g: rigging_page.update_check_dialog(self.widget.get_toplevel()) and
                     g.set_tooltip_text("When it looks for updates - " + tray_mod.check_summary().lower()))
        hero.pack_end(gear, False, False, 0)
        self.body.pack_start(hero, False, False, 0)

        aur_names = {n for n, _o, _n in by_kind.get("aur", [])}
        if aur_names and job is None:
            key = tuple(sorted(aur_names))
            if getattr(self, "_dropped_key", None) != key:        # pacman -Qi once per update list, in a thread
                self._dropped_key = key                           # (it ran on the window's thread - 12-09)
                self._dropped = []
                self._load("dropped", lambda names=set(aur_names): [n for n, _sz in drydock.dropped_packages()
                                                                    if n in names])
            if self._dropped:
                c = _card("check-row")
                t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                t.pack_start(_label(f"{', '.join(self._dropped)}: Arch stopped shipping "
                                    f"{'it' if len(self._dropped) == 1 else 'them'}", "card-value-sm"), False, False, 0)
                one = len(self._dropped) == 1
                t.pack_start(_label(f"Updating would build {'it' if one else 'them'} from the AUR (slow, every time). "
                                    f"Not needed? Remove {'it' if one else 'them'} in Clean-up first.",
                                    "card-note", wrap=True), False, False, 0)
                c.pack_start(t, True, True, 0)
                c.pack_end(_button("Clean-up", "chip", cb=lambda: self.show_tab("clean")), False, False, 0)
                self.body.pack_start(c, False, False, 0)

        conflicts = getattr(self, "conflicts", [])
        if conflicts and ups and job is None:
            c = _card("hero", "warn-hero")
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            n = len(conflicts)
            t.pack_start(_label(f"{'One old package has' if n == 1 else f'{n} old packages have'} to make room",
                                "app-name"), False, False, 0)
            for old, new in conflicts:
                t.pack_start(_label(f"{old}  →  replaced by {new}", "card-value-sm"), False, False, 0)
            t.pack_start(_label(("The new version replaces it, so the update removes the old one. Nothing has "
                                 "changed yet."), "card-note", wrap=True), False, False, 2)
            c.pack_start(t, True, True, 0)
            olds = [o for o, _n in conflicts]
            c.pack_end(_button("Remove and update", cb=lambda: self._update(by_kind, [], replace_ok=olds)),
                       False, False, 0)
            self.body.pack_start(c, False, False, 0)

        after = self.after or {}
        if after.get("restart"):
            self.body.pack_start(self._restart_card("Restart to finish the update", "A new kernel is in."),
                                 False, False, 0)
        if after.get("configs"):
            row = _card("check-row")
            c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            c.pack_start(_label(f"{len(after['configs'])} settings file{'s' if len(after['configs']) > 1 else ''} "
                                "came with a new version", "card-value-sm"), False, False, 0)
            c.pack_start(_label(i18n.Raw(", ".join(os.path.basename(p).rsplit(".", 1)[0] for p in after["configs"])),
                                "card-note", wrap=True), False, False, 0)
            row.pack_start(c, True, True, 0)
            row.pack_end(_button("Open Settings files", "chip", cb=lambda: self.show_tab("configs")), False, False, 0)
            self.body.pack_start(row, False, False, 0)

        if job is None:
            self._stale_card()
        if getattr(self, "aur_cache", 0) > 512 * 1024 ** 2 and job is None:
            r = _card("check-row")
            r.pack_start(_label(f"AUR build files take {drydock.human(self.aur_cache)}. Clean-up empties them.", "card-note", wrap=True),
                         True, True, 0)
            r.pack_end(_button("Clean-up", "chip", cb=lambda: (setattr(self, "aur_cache", 0), self.show_tab("clean"))),
                       False, False, 0)
            self.body.pack_start(r, False, False, 0)
        if not manual:
            self._build_update_list(by_kind)
        fw = [f for f in (self.health or {}).get("firmware") or [] if f.needed]
        if fw:
            r = _card("check-row")
            r.pack_start(_label(f"{len(fw)} firmware update{'s' if len(fw) > 1 else ''} too - installed one by one "
                                "on the Firmware tab (BIOS and device updates are kept apart).", "card-note", wrap=True),
                         True, True, 0)
            r.pack_end(_button("Open Firmware", "chip", cb=lambda: self.show_tab("firmware")), False, False, 0)
            self.body.pack_start(r, False, False, 0)

        if news_new:
            # the news live on their own tab (11-30): here one line says there is something new
            r = _card("check-row", "news-manual" if manual else "")
            r.pack_start(_label(("A news item asks for a step by hand - read it before updating." if manual else
                                 f"{len(news_new)} new Arch news item{'s' if len(news_new) > 1 else ''} since "
                                 "your last update."), "card-value-sm" if manual else "card-note", wrap=True),
                         True, True, 0)
            r.pack_end(_button("Read", "chip", cb=lambda: self.show_tab("news")), False, False, 0)
            self.body.pack_start(r, False, False, 0)
        if ups and "manjaro" in drydock.os_id().split():
            # Manjaro holds Arch's packages back and sends them in tested batches: each batch has its own forum
            # post that names the steps by hand (the Arch news can be weeks ahead of what you get)
            c = _card("check-row")
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label("Manjaro's update notes", "card-value-sm"), False, False, 0)
            t.pack_start(_label(("Manjaro ships Arch's updates in tested batches - its forum post says if anything "
                                 "needs a manual step."), "card-note", wrap=True), False, False, 0)
            c.pack_start(t, True, True, 0)
            c.pack_end(_button("Read them", "chip", cb=lambda: Gtk.show_uri_on_window(
                self.widget.get_toplevel(), drydock.MANJARO_NEWS_URL, Gdk.CURRENT_TIME)), False, False, 0)
            self.body.pack_start(c, False, False, 0)
        if manual:
            self._build_update_list(by_kind)

    def _stale_card(self, at: int = -1):
        stale = getattr(self, "stale", [])
        if stale:
            c = _card("hero", "warn-hero")
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            n = len(stale)
            t.pack_start(_label(f"{n} service{'s' if n > 1 else ''} still use{'s' if n == 1 else ''} the old files",
                                "app-name"), False, False, 0)
            t.pack_start(_label(", ".join(s[:-8] if s.endswith(".service") else s for s in stale), "card-value-sm",
                                wrap=True), False, False, 0)
            note = (("The update replaced files they run on. Restart them (or the computer) to use the new ones. "
                     "The login screen and desktop services are never restarted here."))
            if any(s.startswith("NetworkManager") for s in stale):
                note += " NetworkManager: the internet drops for a moment."
            t.pack_start(_label(note, "card-note", wrap=True), False, False, 2)
            c.pack_start(t, True, True, 0)
            c.pack_end(_button("Restart them", cb=self._restart_stale), False, False, 0)
            self.body.pack_start(c, False, False, 0)
            if at >= 0:
                self.body.reorder_child(c, at)

    def _build_news(self):
        """Updates > Arch news: every item, NEW / MANUAL STEP marked, a click reads it (10 a page)."""
        self.news_open = True
        # Arch news: titles; a click opens the whole text; NEW / MANUAL STEP marked; 10 a page
        if self.news is None:
            self.body.pack_start(_label("Reading the Arch news…", "card-note"), False, False, 0)
        elif self.news:
            news_new = [n for n in self.news if n.new]
            manual = [n for n in news_new if n.manual]
            # folded by default: one clickable line with an arrow; what's new / a step by hand still shows
            new_n = len(news_new)
            if manual:
                note = "One asks for a step by hand - read it before updating"
            elif new_n:
                note = f"{new_n} new"
            else:
                note = "Click to show" if not self.news_open else "Click one to read it"
            head = reflow.Wrap(10)                      # a narrow window: the note goes on a new line
            head.add_item(_label("From archlinux.org", "section-title"))
            if manual:
                head.add_item(_label("MANUAL STEP", "news-tag"))
            elif new_n:
                head.add_item(_label("NEW", "news-tag news-tag-new"))
            head.add_item(_label(note, "card-note"))
            self.body.pack_start(head, False, False, 0)
            if self.news_open:
                pages = (len(self.news) + PAGE_NEWS - 1) // PAGE_NEWS
                self.news_page = min(getattr(self, "news_page", 0), pages - 1)
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                for n in self.news[self.news_page * PAGE_NEWS:(self.news_page + 1) * PAGE_NEWS]:
                    box.pack_start(self._news_row(n), False, False, 0)
                self.body.pack_start(box, False, False, 0)
                if pages > 1:
                    self.body.pack_start(pager(pages, self.news_page, self._news_to), False, False, 0)

    def _build_update_list(self, by_kind):
        if self._gone_for is not self.cargo.updates:          # a new look: nothing is gone from it
            self._gone_for = self.cargo.updates
            self._gone = set()
        self._upd_rows = {}
        for kind in ("pacman", "aur", "flatpak"):
            rows = [r for r in by_kind.get(kind) or [] if r[0] not in self._gone]
            if not rows:
                continue
            head = Gtk.Box(spacing=10)
            count = _label(f"{SOURCE_NAME[kind]}  ·  {len(rows)}", "section-title")
            count.left = len(rows)
            count.section = [head]                # hidden with its cards once all of them are in
            head.pack_start(count, False, False, 0)
            if kind == "aur" and not aur_helper():
                head.pack_start(_label("needs yay or paru to update", "card-note"), False, False, 0)
            self.body.pack_start(head, False, False, 0)
            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_homogeneous(True)
            flow.set_min_children_per_line(1)
            flow.set_max_children_per_line(3)
            flow.set_column_spacing(10)
            flow.set_row_spacing(8)

            def card(row, flow=flow, count=count, kind=kind):
                name, old, new = row
                if name in self._gone:                # went in while the list was still being built
                    count.left = max(0, count.left - 1)
                    count.set_text(f"{SOURCE_NAME[kind]}  ·  {count.left}")
                    return
                r = _card("upd-row", vertical=True, spacing=2)
                r.pack_start(_label(name, "card-value-sm", lines=1), False, False, 0)
                v = _label("", "card-note upd-version", lines=1)
                v.set_markup(version_markup(old, new))
                r.pack_start(v, False, False, 0)
                ch = Gtk.FlowBoxChild()
                ch.set_can_focus(False)
                ch.add(r)
                flow.add(ch)
                self._upd_rows[name] = (ch, count, kind)
            self.body.pack_start(flow, False, False, 0)
            count.section.append(flow)
            fill_bit_by_bit(flow, rows, card)         # every one of them (user 01-01: never "…and 40 more")

    def _pkg_updated(self, job: Job, name: str):
        """A package of the running update went in: its card fades out and the others close up (user 12-09)."""
        self._gone_for = self.cargo.updates
        self._gone.add(name)
        ch, count, kind = self._upd_rows.pop(name, (None, None, None))
        if ch is None:
            return
        count.left = max(0, count.left - 1)
        count.set_text(f"{SOURCE_NAME[kind]}  ·  {count.left}")
        if not ch.get_mapped():
            ch.hide()
            if count.left == 0:
                for x in count.section:
                    x.hide()
            return
        start = [0]

        def step(w, clock):
            t = clock.get_frame_time()
            if not start[0]:
                start[0] = t
            k = min(1.0, (t - start[0]) / 350000)            # 0.35 s
            w.set_opacity(1.0 - k)
            if k >= 1.0:
                w.hide()
                if count.left == 0:
                    for x in count.section:
                        x.hide()
                return False
            return True
        ch.add_tick_callback(step)

    def _news_row(self, n: drydock.News) -> Gtk.Widget:
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("news-row")
        if n.manual and n.new:
            b.get_style_context().add_class("news-manual")
        row = Gtk.Box(spacing=10)
        if n.manual:
            row.pack_start(_label("MANUAL STEP", "news-tag"), False, False, 0)
        elif n.new:
            row.pack_start(_label("NEW", "news-tag news-tag-new"), False, False, 0)
        row.pack_start(_label(i18n.Raw(n.title), "card-value-sm", lines=1), True, True, 0)
        row.pack_end(_label(time.strftime("%Y-%m-%d", time.localtime(n.when)) if n.when else "", "card-note"),
                     False, False, 0)
        b.add(row)
        b.connect("clicked", lambda *_: ReadWindow(self.widget.get_toplevel(), n))
        return b

    def _news_fold(self):
        self.news_open = not self.news_open
        self._redraw()

    # ------------------------------------------------------------ history (user 12-09)
    def _build_history(self):
        """What changed, day by day (pacman's log); a package the last update broke goes back to the version before."""
        from plundergear import history as H
        if getattr(self, "hist", None) is None:
            self.body.pack_start(_label("Reading what changed…", "card-note"), False, False, 0)
            self._load("history", self._read_history)
            return
        days, held = self.hist[0], self.hist[1]
        latest = {c.name: c for d in reversed(days) for c in d.changes}
        if not hasattr(self, "hist_only") and os.environ.get("PLUNDERGEAR_HIST_ONLY"):   # dev aid: "KDE Plasma:plasma"
            self.hist_only = tuple(os.environ["PLUNDERGEAR_HIST_ONLY"].split(":", 1))
        only = getattr(self, "hist_only", None)       # (what, kind): Deck's version chip (user 12-09)
        if only:
            days = H.only(days, only[1])
            c = _card("check-row")
            c.pack_start(_label(f"Only {i18n.Raw(only[0])}: the days it changed", "card-value-sm", wrap=True),
                         True, True, 0)
            c.pack_end(_button("Show everything", "chip", cb=self._hist_all), False, False, 0)
            self.body.pack_start(c, False, False, 0)
            if not days:
                self.body.pack_start(_label("It did not change in the last two months.", "card-note"), False, False, 0)
                return
        busy = any(j.action in ("update", "back", "let-update") for j in self._jobs())
        for first, names in sorted(held.items()):
            c = _card("hero", "warn-hero")
            tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            tb.pack_start(_label(f"{first} is kept at an older version", "app-name"), False, False, 0)
            others = ", ".join(names)
            tb.pack_start(_label((f"Updates skip {others}. Let them update once the new version is fixed - Arch is "
                                  "made to be updated together.") if len(names) > 1 else
                                 ("Updates skip it. Let it update once the new version is fixed - Arch is made to be "
                                  "updated together."), "card-note", wrap=True), False, False, 0)
            c.pack_start(tb, True, True, 0)
            c.pack_end(_button("Let it update", cb=lambda f=first: self._let_update(f), sensitive=not busy),
                       False, False, 0)
            self.body.pack_start(c, False, False, 0)
        if not days:
            self.body.pack_start(_label("No changes in the last two months.", "card-note"), False, False, 0)
            return
        # user 12-09: a search by package name - only the results below are drawn again while typing
        if not hasattr(self, "hist_query"):            # dev aid: PLUNDERGEAR_HIST_QUERY=mesa
            self.hist_query = os.environ.get("PLUNDERGEAR_HIST_QUERY", "")
        q = self.hist_query
        if not only:
            e = Gtk.SearchEntry()
            e.set_placeholder_text(tr("Find a package…"))
            e.set_text(q)
            e.get_style_context().add_class("holds-entry")
            e.connect("search-changed", self._hist_search)
            self.body.pack_start(e, False, False, 0)
            if q:
                GLib.idle_add(lambda: (e.grab_focus_without_selecting(), e.set_position(-1), False)[2])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.hist_box = box
        self.body.pack_start(box, False, False, 0)
        self._hist_fill(days, latest, busy, only)

    def _read_history(self):
        from plundergear import history as H
        from plundergear import deck_extra
        try:
            news = deck_extra.news_for_me(only_new=False)       # the ones about this computer (user 12-09)
        except Exception:                                      # noqa: BLE001
            news = []
        days = H.history()
        if os.environ.get("PLUNDERGEAR_FAKE_DECK_EXTRA") and days:   # dev aid: a news item on the newest day
            d0 = time.mktime(time.strptime(days[0].date + " 12:00", "%Y-%m-%d %H:%M"))
            news = [drydock.News("linux-firmware >= 20250613 upgrade requires manual intervention",
                                 "https://archlinux.org/news/", d0, "", True, False)]
        return days, H.held_packages(), news

    def _hist_search(self, entry):
        self.hist_query = entry.get_text().strip().lower()
        self.hist_page = 0
        days = self.hist[0]
        latest = {c.name: c for d in reversed(days) for c in d.changes}
        busy = any(j.action in ("update", "back", "let-update") for j in self._jobs())
        for c in self.hist_box.get_children():
            self.hist_box.remove(c)
        self._hist_fill(days, latest, busy, None)
        self.hist_box.show_all()

    def _hist_fill(self, days, latest, busy, only):
        from plundergear import history as H
        box = self.hist_box
        q = getattr(self, "hist_query", "") if not only else ""
        if q:
            days = [H.Day(d.date, [c for c in d.changes if q in c.name.lower()]) for d in days]
            days = [d for d in days if d.changes]
            if not days:
                box.pack_start(_label("No package with that name changed in the last two months.", "card-note"),
                               False, False, 0)
                return
        news_by_day = {}
        for n in (self.hist[2] if len(self.hist) > 2 else []):
            if n.when:
                news_by_day.setdefault(time.strftime("%Y-%m-%d", time.localtime(n.when)), []).append(n)
        intro = _card("check-row")
        intro.pack_start(_label(("Something broke after an update? Go back puts the version before back in, from the "
                                 f"packages kept on this computer ({drydock.keep_versions()} versions of each - "
                                 "set in Clean-up)."), "card-note", wrap=True), True, True, 0)
        intro.pack_end(_button("Clean-up", "chip", cb=lambda: self.show_tab("clean")), False, False, 0)
        box.pack_start(intro, False, False, 0)
        per = 7
        pages = (len(days) + per - 1) // per
        self.hist_page = min(getattr(self, "hist_page", 0), pages - 1)
        if not hasattr(self, "hist_open"):            # dev aid: PLUNDERGEAR_HIST_OPEN=1 - the newest day opened
            self.hist_open = {days[0].date} if os.environ.get("PLUNDERGEAR_HIST_OPEN") else set()
        opened = {d.date for d in days} if only or q else self.hist_open   # one thing / a search: every day open
        for day in days[self.hist_page * per:(self.hist_page + 1) * per]:
            card = _card(vertical=True, spacing=8)
            head = reflow.Flex(spacing=10, folded_spacing=6)   # narrow: the button under the day, the counts too
            words = reflow.Wrap(10)
            words.add_item(_label(H.day_title(day.date), "section-title"))
            head.pack_start(words, True, True, 0)
            up, new, gone, down = (day.count(a) for a in ("upgraded", "installed", "removed", "downgraded"))
            parts = ([tr(f"{up} updated")] if up else []) + ([tr(f"{new} new")] if new else []) + \
                ([tr(f"{gone} removed")] if gone else []) + ([tr(f"{down} went back")] if down else [])
            words.add_item(_label(i18n.Raw(" · ".join(parts)), "card-note"))
            backs = sum(1 for c in day.changes if c.back)
            more = _button("Hide" if day.date in opened else f"Show all {len(day.changes)}", "chip",
                           cb=lambda d=day.date: self._hist_fold(d))
            more.set_halign(Gtk.Align.START)
            head.pack_end(more, False, False, 0)
            card.pack_start(head, False, False, 0)
            for n in news_by_day.get(day.date, []):      # Arch news about this computer, that day (user 12-09)
                nr = Gtk.Box(spacing=10)
                nr.pack_start(_label("ARCH NEWS", "news-tag news-tag-new"), False, False, 0)
                nl = _label(i18n.Raw(n.title), "card-value-sm", wrap=True)
                nr.pack_start(nl, True, True, 0)
                nr.pack_end(_button("Read", "chip", cb=lambda: self.show_tab("news")), False, False, 0)
                card.pack_start(nr, False, False, 0)
            hl = day.headline()
            if hl:
                row = reflow.Wrap(8)                    # the chips go on a new line when narrow
                for what, ver in hl[:6]:
                    row.add_item(_label(i18n.Raw(f"{tr(what)} {ver}"), "hist-chip"))
                card.pack_start(row, False, False, 0)
            if backs and day.date not in opened:
                card.pack_start(_label(f"{backs} of them can go back to the version before.", "card-note"),
                                False, False, 0)
            if day.date in opened:
                flow = Gtk.FlowBox()
                flow.set_selection_mode(Gtk.SelectionMode.NONE)
                flow.set_homogeneous(True)
                flow.set_min_children_per_line(1)
                flow.set_max_children_per_line(2)
                flow.set_column_spacing(10)
                flow.set_row_spacing(8)

                def change(c, flow=flow):
                    r = _card("upd-row", spacing=8)
                    tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                    tb.pack_start(_label(i18n.Raw(c.name), "card-value-sm", lines=1), False, False, 0)
                    v = _label("", "card-note upd-version", lines=1)
                    if c.new:
                        v.set_markup(version_markup(c.old, c.new))
                    else:
                        v.set_text(f"New: {c.old}" if c.action == "installed" else f"Removed: {c.old}"
                                   if c.action == "removed" else f"Reinstalled: {c.old}")
                    tb.pack_start(v, False, False, 0)
                    r.pack_start(tb, True, True, 0)
                    if c.back:
                        b = _button("Go back", "chip", cb=lambda c=c: self._go_back(c, latest), sensitive=not busy)
                        b.set_valign(Gtk.Align.CENTER)
                        b.set_tooltip_text(f"Back to {c.old}")
                        r.pack_end(b, False, False, 0)
                    ch = Gtk.FlowBoxChild()
                    ch.set_can_focus(False)
                    ch.add(r)
                    flow.add(ch)
                fill_bit_by_bit(flow, day.changes, change)
                card.pack_start(flow, False, False, 0)
            box.pack_start(card, False, False, 0)
        if pages > 1:
            box.pack_start(pager(pages, self.hist_page, self._hist_to), False, False, 0)

    # ------------------------------------------------------------ system messages (user 12-09)
    def _build_messages(self):
        """The errors the system wrote, grouped and said in plain words, with a verdict and what helps."""
        from plundergear import messages as M
        boot = getattr(self, "msg_boot", "0")
        got = getattr(self, "msgs", None)
        if got is None or got[0] != boot:
            self.body.pack_start(_label("Reading the system's messages…", "card-note"), False, False, 0)
            self._load("messages", lambda b=boot: (b, M.groups(boot=b)))
            return
        gs = got[1]
        fix = [g for g in gs if g.verdict == M.FIX]
        look = [g for g in gs if g.verdict == M.LOOK]
        hero = _card("hero", "warn-hero" if fix else "")
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        if not gs:
            title = "No error messages"
            line = ("The system wrote no errors since it started." if boot == "0" else
                    "The system wrote no errors the time before.")
        elif fix:
            title = "One needs fixing" if len(fix) == 1 else f"{len(fix)} need fixing"
            line = "Read the red ones first - the rest is below."
        elif look:
            title = f"{len(look)} worth a look"
            line = "Nothing urgent. The rest is harmless."
        else:
            title = "Nothing to worry about"
            line = f"{sum(g.count for g in gs)} messages, all of them harmless."
        tb.pack_start(_label(title, "hero-title"), False, False, 0)
        tb.pack_start(_label(line, "card-note", wrap=True), False, False, 0)
        hero.pack_start(tb, True, True, 0)
        # user 12-10: "This start" / "The start before" weren't clear
        for key, text in (("-1", "The time before"), ("0", "Since you turned it on")):
            b = _button(text, "chip", cb=lambda k=key: self._msg_boot(k))
            if key == boot:
                b.get_style_context().add_class("chip-on")
            b.set_valign(Gtk.Align.CENTER)
            hero.pack_end(b, False, False, 0)
        self.body.pack_start(hero, False, False, 0)
        if boot == "-1":
            self.body.pack_start(_label("The computer froze or restarted by itself? Its reason is usually here.",
                                        "card-note", wrap=True), False, False, 0)
        tags = {M.FIX: ("NEEDS FIXING", "news-tag danger-tag"), M.LOOK: ("WORTH A LOOK", "src-tag src-tag-warn"),
                M.OK: ("HARMLESS", "src-tag src-tag-on"), M.UNKNOWN: ("NOT KNOWN", "src-tag")}
        opened = getattr(self, "msg_open", set())
        for g in gs:
            c = _card("check-row", vertical=True, spacing=6)
            head = Gtk.Box(spacing=10)
            tag, css = tags[g.verdict]
            head.pack_start(_label(tag, css), False, False, 0)
            title = g.rule.title if g.rule else "A message PlunderGear doesn't know"
            if g.rule and g.rule.id == "service":
                m = re.search(g.rule.pattern, g.sample)
                if m:
                    title = f"A service did not start: {i18n.Raw(m.group(1))}"
            elif g.rule and g.rule.id == "service-retried":
                m = re.search(g.rule.pattern, g.sample)
                if m:
                    title = f"A service started on its second try: {i18n.Raw(m.group(1))}"
            head.pack_start(_label(title, "card-value-sm", wrap=True), True, True, 0)
            if g.count > 1:
                head.pack_end(_label(f"{g.count}×", "card-note"), False, False, 0)
            c.pack_start(head, False, False, 0)
            if g.rule:
                c.pack_start(_label(g.rule.text, "card-note", wrap=True), False, False, 0)
            else:
                c.pack_start(_label("Not in PlunderGear's list. Show the message to read it - a web search "
                                    "usually tells what it is.", "card-note", wrap=True), False, False, 0)
            row = Gtk.Box(spacing=8)
            key = f"{g.program}:{g.sample}"
            row.pack_start(_button("Hide the message" if key in opened else "Show the message", "chip",
                                   cb=lambda k=key: self._msg_fold(k)), False, False, 0)
            if g.rule and g.rule.goto:
                sec, tab = g.rule.goto
                top = self.widget.get_toplevel()
                if hasattr(top, "goto"):
                    row.pack_start(_button(g.rule.goto_label, "chip", cb=lambda s=sec, t=tab, w=top: w.goto(s, t)),
                                   False, False, 0)
            # the general groups too (12-10): what the line means depends on the program
            if not g.rule or g.rule.id in ("app", "system-noise", "games", "network", "gpu-noise"):
                row.pack_start(_button("Search the web", "chip", cb=lambda g=g: Gtk.show_uri_on_window(
                    self.widget.get_toplevel(), M.search_url(g), Gdk.CURRENT_TIME)), False, False, 0)
            c.pack_start(row, False, False, 0)
            if key in opened:
                raw = _label(i18n.Raw(f"{g.program}: {g.sample}"), "card-note mono", wrap=True)
                raw.set_selectable(True)
                c.pack_start(raw, False, False, 0)
            self.body.pack_start(c, False, False, 0)

    def _msg_boot(self, boot: str):
        self.msg_boot = boot
        self._redraw()

    def _msg_fold(self, key: str):
        opened = getattr(self, "msg_open", set())
        opened.symmetric_difference_update({key})
        self.msg_open = opened
        self._redraw()

    def _hist_fold(self, date: str):
        opened = getattr(self, "hist_open", set())
        opened.symmetric_difference_update({date})
        self.hist_open = opened
        self._redraw()

    def _hist_to(self, page):
        self.hist_page = page
        self._redraw(top=True)

    def _go_back(self, c, latest):
        from plundergear import history as H, plan_dialog
        pairs = H.plan_pairs(c, latest)
        keep = Gtk.CheckButton(label=tr("Keep it at this version - updates skip it until you let it"))
        keep.set_active(True)
        notes = []
        if c.with_it:
            notes.append(("package", tr("Goes back with it (the same build):") + " " + ", ".join(c.with_it)))
        if plan_dialog.snapshots_on():
            notes.append(plan_dialog.SNAPSHOT)
        if not plan_dialog.ask(self.widget.get_toplevel(), f"Go back to {c.name} {H.short_version(c.old)}?",
                               "Go back", icon="undo-2", extra=keep, notes=notes,
                               text=(f"{c.name} {H.short_version(c.new)} goes out, the version you had before "
                                     f"({c.old}) comes back in from this computer - no download.")):
            return
        job = Job("back", Entry(key="dry:back", name=f"{c.name} {H.short_version(c.old)}", icon_name="edit-undo"),
                  SourceRef("pacman", "back"))
        job.items = pairs
        job.how = "keep" if keep.get_active() else ""
        self._add(job)

    def _let_update(self, first: str):
        job = Job("let-update", Entry(key="dry:let-update", name=first, icon_name="system-software-update"),
                  SourceRef("pacman", "let-update"))
        job.target = first
        self._add(job)

    def _news_to(self, page):
        self.news_page = page
        self._redraw()

    def _update(self, by_kind, manual, replace_ok=None):
        if manual:
            from plundergear import dialogs
            ok, _i = dialogs.ask(self.widget.get_toplevel(), None, "Read the Arch news first",
                                 f"“{manual[0].title}” asks for a step by hand. Update anyway?", ok="Update")
            if not ok:
                return
        parts = [k for k in ("pacman", "aur", "flatpak") if by_kind.get(k)]
        if "aur" in parts and not aur_helper():
            parts.remove("aur")
        e = Entry(key="dry:update", name="the system", icon_name="system-software-update")
        job = Job("update", e, SourceRef("pacman", "update"))
        job.parts = parts
        job.keyrings = [n for n, _o, _n in by_kind.get("pacman", []) if n in KEYRINGS]
        job.names = {k: [n for n, _o, _n in by_kind.get(k, [])] for k in parts}
        job.replace_ok = list(replace_ok or [])
        self.conflicts = []
        self._add(job)

    def _restart(self):
        from plundergear import power
        power.restart(self.widget)

    # ------------------------------------------------------------ snapshots
    def _build_snapshots(self):
        st = self.snaps
        if st is None:
            self.body.pack_start(_label("Looking at your disk…", "card-note"), False, False, 0)
            return
        if self.restart_for:
            self.body.pack_start(self._restart_card(f"{self.restart_for} - restart to finish",
                                                    "It takes effect after the restart."),
                                 False, False, 0)
        if not st.on and st.timeshift:
            self._timeshift_card(st)          # Manjaro (& others) ship Timeshift: shown as it is, no Snapper on top
            return
        if not st.on:
            self._snap_choice(st)
            return
        restoring = self._job("snapper-restore")
        if st.booted:
            c = _card("hero", "warn-hero")
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            t.pack_start(_label(f"Started from snapshot {self._snap_no(st.booted)}", "hero-title"), False, False, 0)
            t.pack_start(_label("Changes are lost at restart. Keep it to make it your system again.",
                                "card-note", wrap=True), False, False, 0)
            c.pack_start(t, True, True, 0)
            if restoring is None:
                c.pack_end(_button("Keep this one", cb=lambda: self._restore(st.booted)), False, False, 0)
            self.body.pack_start(c, False, False, 0)

        c = _card("hero")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label("Snapshots are on", "hero-title"), False, False, 0)
        cfg = drydock.snap_settings()
        when = [w for w, on in (("before updates", cfg["before_update"]), ("after updates", cfg["after_update"]),
                                ("before clean-ups", cfg["before_clean"])) if on]
        taken = self._taken_text(when)
        n, keep = len(st.snapshots), cfg["keep"]
        line = " · ".join([taken] + (["in the boot menu"] if st.grub_btrfs else []) + [f"{n} of at most {keep} kept"])
        t.pack_start(_label(line, "card-note", wrap=True), False, False, 0)
        c.pack_start(t, True, True, 0)
        if getattr(self, "_snap_busy", False):
            c.pack_end(_label("Working…", "app-state"), False, False, 0)
        elif st.allowed:
            c.pack_end(_button("Take one now", cb=self._take_snapshot), False, False, 0)
        self.body.pack_start(c, False, False, 0)
        if not st.allowed:
            # CachyOS (and a hand-made config) lets only root use Snapper - PlunderGear works as the user
            r = _card("check-row", "warn-hero")
            t2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            t2.pack_start(_label("PlunderGear may not use your snapshots yet", "card-value-sm", wrap=True),
                          False, False, 0)
            t2.pack_start(_label(("Snapper shows them only to the administrator. Allow it once (your password) - "
                                  "your snapshot settings stay."), "card-note",
                                 wrap=True), False, False, 0)
            r.pack_start(t2, True, True, 0)
            r.pack_end(_button("Allow it", cb=self._setup_snapper), False, False, 0)
            self.body.pack_start(r, False, False, 0)
        elif not st.snap_pac or (not st.grub_btrfs and drydock.boot_menu_package(st.bootloader)):
            r = _card("check-row")
            r.pack_start(_label("Not taken at updates yet" if not st.snap_pac else "Not in the boot menu yet",
                                "card-note", wrap=True), True, True, 0)
            r.pack_end(_button("Fix", cb=self._setup_snapper), False, False, 0)
            self.body.pack_start(r, False, False, 0)

        self.body.pack_start(self._snap_settings_card(), False, False, 0)
        how = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        how.pack_start(_label("Something broke after an update?", "card-value-sm"), False, False, 0)
        how.pack_start(_label("Press Restore on a snapshot from before it, then restart. " +
                              ("You pick what goes back: the system, your home folder, or both."
                               if st.parts else "Your files, games and saves stay."), "card-note", wrap=True),
                       False, False, 0)
        if st.grub_btrfs:
            how.pack_start(_label(("Won't start at all? Pick a snapshot in the boot menu, then press Keep this one "
                                   "here."), "card-note", wrap=True), False, False, 0)
        self.body.pack_start(how, False, False, 0)

        self.body.pack_start(_label("Your snapshots", "section-title"), False, False, 0)
        if not st.readable and st.allowed:
            self.body.pack_start(_label("The list can't be read right now.", "card-note"), False, False, 0)
        rows_all = drydock.snap_rows(st.snapshots)
        named = [r for r in rows_all if not r.packages]
        pkg = [r for r in rows_all if r.packages]
        flt = getattr(self, "snap_filter", "all")
        if len(named) and len(pkg):
            chips = Gtk.Box(spacing=8)
            for key, text in (("all", f"All · {len(rows_all)}"), ("named", f"Named · {len(named)}"),
                              ("packages", f"Package changes · {len(pkg)}")):
                b = _button(text, "chip" + (" chip-on" if flt == key else ""),
                            cb=lambda k=key: (setattr(self, "snap_filter", k), setattr(self, "snap_page", 0),
                                              self._redraw()))
                chips.pack_start(b, False, False, 0)
            self.body.pack_start(chips, False, False, 0)
        rows = {"named": named, "packages": pkg}.get(flt, rows_all)
        # picking several: a tick on each line, the bar says how many and deletes them in one go
        if not hasattr(self, "snap_sel"):
            self.snap_sel = set()
        alive = {n for r in rows_all for n in r.numbers}
        self.snap_sel &= alive
        can = [r for r in rows if st.booted not in r.numbers]
        if rows and restoring is None and not getattr(self, "_snap_busy", False):
            bar = Gtk.Box(spacing=8)
            nsel = len(self.snap_sel)
            if nsel:
                bar.get_style_context().add_class("snap-selbar")
            bar.pack_start(_label(f"{nsel} selected" if nsel else "Tick the ones to delete, or:", "card-note"),
                           False, False, 4)
            bar.pack_start(_button(f"Select all{' ' + str(len(can)) if flt != 'all' else ''}", "chip",
                                   cb=lambda: (self.snap_sel.update(n for r in can for n in r.numbers),
                                               self._redraw())), False, False, 0)
            if nsel:
                bar.pack_start(_button("Clear selection", "chip", cb=lambda: (self.snap_sel.clear(), self._redraw())),
                               False, False, 0)
                bar.pack_end(_button(f"Delete {nsel} snapshot{'s' if nsel > 1 else ''}", "danger",
                                     cb=self._delete_selected), False, False, 0)
            self.body.pack_start(bar, False, False, 0)
        pages = max(1, (len(rows) + PAGE_SNAPS - 1) // PAGE_SNAPS)
        self.snap_page = min(getattr(self, "snap_page", 0), pages - 1)
        for row in rows[self.snap_page * PAGE_SNAPS:(self.snap_page + 1) * PAGE_SNAPS]:
            s = row.first
            r = _card("check-row")
            # what it is | its date and buttons: under each other with big letters / a narrow window (user 12-14)
            line = Flex(spacing=r.get_spacing(), folded_spacing=6)
            left, right = Gtk.Box(spacing=r.get_spacing()), Gtk.Box(spacing=r.get_spacing())
            line.pack_start(left, True, True, 0)
            line.pack_start(right, False, False, 0)
            r.pack_start(line, True, True, 0)
            tick = Gtk.CheckButton()
            tick.set_valign(Gtk.Align.CENTER)
            tick.set_active(all(n in self.snap_sel for n in row.numbers))
            tick.set_sensitive(restoring is None and st.booted not in row.numbers)
            tick.connect("toggled", lambda b, row=row: (
                (self.snap_sel.update if b.get_active() else self.snap_sel.difference_update)(row.numbers),
                self._redraw()))
            left.pack_start(tick, False, False, 0)
            num = _label(self._snap_no(s.number), "card-value-sm")
            num.set_tooltip_text(f"In the boot menu: snapshot {s.number} (after the change: {row.after.number})"
                                 if row.after else f"In the boot menu: snapshot {s.number}")
            left.pack_start(num, False, False, 0)
            if row.packages:
                tag = _label("PACKAGES", "src-tag")
                tag.set_valign(Gtk.Align.CENTER)
                left.pack_start(tag, False, False, 0)
                # snap-pac writes the packages of the run as the 'after' one's description
                what = (row.after.description if row.after else (s.description if s.kind == "post" else ""))
                text = (what or "a package change") + ("" if row.after or s.kind == "post" else "  (not finished)")
            else:
                text = s.description or "Snapshot"
            lbl = _label(text, "card-value-sm", lines=1)
            lbl.set_tooltip_text(text)
            left.pack_start(lbl, True, True, 0)
            for conf in s.parts:
                sub = dict(st.parts).get(conf, "")
                if sub:
                    tag = _label("+ HOME" if sub == "/home" else "+ " + sub.rsplit("/", 1)[-1].upper(), "src-tag")
                    tag.set_valign(Gtk.Align.CENTER)
                    tag.set_tooltip_text(f"{drydock.part_label(sub)} was saved too")
                    left.pack_start(tag, False, False, 0)
            right.pack_end(_button("Delete", "chip", cb=lambda row=row: self._delete_snapshot(row.first, row.numbers)),
                           False, False, 0)
            if s.parts:
                fb = _button("Files", "chip", cb=lambda s=s: self._browse_snapshot(s))
                fb.set_tooltip_text("Look into it and copy back only the files you want")
                right.pack_end(fb, False, False, 0)
            if restoring is not None and restoring.snapshot == s.number:
                right.pack_end(_label("Restoring…", "app-state"), False, False, 0)
            elif restoring is None and not st.booted:
                tip = "Back to how it was before this package change" if s.kind == "pre" else None
                rb = _button("Restore", "chip", cb=lambda s=s: self._restore(s.number, s))
                if tip:
                    rb.set_tooltip_text(tip)
                right.pack_end(rb, False, False, 0)
            right.pack_end(_label(s.date, "card-note"), False, False, 0)
            self.body.pack_start(r, False, False, 0)
        if pages > 1:
            self.body.pack_start(pager(pages, self.snap_page, self._snap_to), False, False, 0)

    @staticmethod
    def _taken_text(when) -> str:
        # whole sentences (each one translatable): "Taken {a}", "Taken {a} and {b}", "Taken {a}, {b} and {c}"
        if len(when) == 3:
            a, b, c = when
            return f"Taken {a}, {b} and {c}"
        if len(when) == 2:
            a, b = when
            return f"Taken {a} and {b}"
        if when:
            a = when[0]
            return f"Taken {a}"
        return "Taken when you ask"

    def _snap_settings_card(self) -> Gtk.Widget:
        """How many stay, and when Dry dock takes one by itself."""
        from plundergear import settings
        cfg = drydock.snap_settings()
        c = _card("check-row", vertical=True, spacing=10)
        st = self.snaps
        if st is not None and (st.parts or st.can_add):
            c.pack_start(_label("What a snapshot saves", "card-value-sm"), False, False, 0)
            busy = self._job("snapper-part") is not None
            rows = [("/", True)] + [(sub, True) for _n, sub in st.parts] + [(p, False) for p in st.can_add]
            for path, on in rows:
                row = Gtk.Box(spacing=12)
                tick = Gtk.CheckButton()
                tick.set_active(on)
                tick.set_valign(Gtk.Align.CENTER)
                tick.set_sensitive(path != "/" and not busy)
                if path != "/":
                    tick.connect("toggled", lambda b, p=path: self._snap_part(p, b.get_active(), b))
                row.pack_start(tick, False, False, 0)
                if path == "/":
                    name, note = "System", "programs and system settings - always in"
                elif path == "/home":
                    name, note = "Home folder", "your files, settings, saves - a file you delete can come back"
                else:
                    name, note = path, "a drive of its own - deleted files stay on it until the snapshot goes"
                row.pack_start(_label(name, "card-value-sm"), False, False, 0)
                row.pack_start(_label(note, "card-note", wrap=True), True, True, 0)
                c.pack_start(row, False, False, 0)
            sep = Gtk.Separator()
            sep.set_margin_top(4)
            c.pack_start(sep, False, False, 0)
        c.pack_start(_label("Automatic snapshots", "card-value-sm"), False, False, 0)
        for key, text in (("snap_before_update", "Take one before updates (all of them: Arch, AUR, Flatpak)"),
                          ("snap_after_update", "Take one after an update got through (the new state to come back to)"),
                          ("snap_before_clean", "Take one before a clean-up")):
            row = Gtk.Box(spacing=12)
            sw = Gtk.Switch()
            sw.set_active(cfg[key[len("snap_"):]])
            sw.set_valign(Gtk.Align.CENTER)
            sw.connect("notify::active", lambda w, _p, k=key: (settings.set(k, w.get_active()), self._redraw()))
            row.pack_start(sw, False, False, 0)
            row.pack_start(_label(text, "card-note", wrap=True), True, True, 0)
            c.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        adj = Gtk.Adjustment(value=cfg["keep"], lower=5, upper=200, step_increment=5, page_increment=10)
        spin = Gtk.SpinButton(adjustment=adj, digits=0)
        no_wheel(spin)
        spin.set_valign(Gtk.Align.CENTER)
        row.pack_start(_label("Keep at most", "card-note"), False, False, 0)
        row.pack_start(spin, False, False, 0)
        row.pack_start(_label("snapshots - the oldest go first.", "card-note", wrap=True), True, True, 0)
        save = _button("Save", "chip", cb=lambda: self._save_keep(int(spin.get_value())))
        save.set_sensitive(False)
        setting = self._job("snapper-keep") is not None
        spin.set_sensitive(not setting)
        spin.connect("value-changed", lambda *_: save.set_sensitive(int(spin.get_value()) != cfg["keep"] and not setting))
        row.pack_end(save, False, False, 0)
        c.pack_start(row, False, False, 0)
        return c

    def _save_keep(self, n: int):
        e = Entry(key="dry:snapkeep", name="snapshots", icon_name="drive-harddisk")
        job = Job("snapper-keep", e, SourceRef("pacman", "snapper"))
        job.target = str(max(5, min(200, n)))
        self._add(job)

    def _snap_to(self, page):
        self.snap_page = page
        self._redraw()

    def _timeshift_card(self, st):
        """Timeshift is the snapshot program here (Manjaro installs it with timeshift-autosnap): PlunderGear
        doesn't add Snapper on top (two programs would both snapshot every update) - it shows Timeshift's state
        and opens its window."""
        autosnap = st.timeshift_auto
        # Manjaro ships an untouched timeshift.json (do_first_run, no disk): that is not 'set up' - but on Btrfs
        # autosnap snapshots anyway (Timeshift finds the Btrfs disk by itself)
        set_up = autosnap or drydock.timeshift_configured()
        c = _card("hero" if set_up else "warn-hero")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label("Snapshots with Timeshift" if set_up else "Timeshift isn't set up yet", "hero-title"),
                     False, False, 0)
        if set_up:
            line = ("Taken before every update (timeshift-autosnap)" if autosnap else "Taken on Timeshift's schedule") + \
                   (" · in the boot menu" if st.grub_btrfs else "")
        else:
            line = ("It is installed, but takes no snapshots until it is set up once. Open it, pick " +
                    ("Btrfs" if st.fs == "btrfs" else "RSYNC") + " and the disk - " + ("then every update gets one by itself." if autosnap else
                                                     "then set when it takes them."))
        t.pack_start(_label(line, "card-note", wrap=True), False, False, 0)
        c.pack_start(t, True, True, 0)
        c.pack_end(_button("Open Timeshift" if set_up else "Set it up",
                           cb=lambda: subprocess.Popen(["timeshift-launcher"], start_new_session=True)),
                   False, False, 0)
        self.body.pack_start(c, False, False, 0)
        how = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        how.pack_start(_label("Something broke after an update?", "card-value-sm"), False, False, 0)
        how.pack_start(_label("Open Timeshift, pick a snapshot from before it and press Restore, then restart." +
                              (" Won't start at all? Pick a snapshot in the boot menu." if st.grub_btrfs else ""),
                              "card-note", wrap=True), False, False, 0)
        self.body.pack_start(how, False, False, 0)

    def _snap_choice(self, st):
        """No snapshot program yet: Snapper (Btrfs, the full thing here) or Timeshift (its own window)."""
        job = self._job("snapper-setup")
        tjob = next((j for j in self._jobs() if _is_timeshift(j)), None)
        self.body.pack_start(_label("A safety net for updates", "hero-title"), False, False, 0)
        self.body.pack_start(_label("It saves the system before updates. If one breaks something, you go back.", "card-note", wrap=True), False, False, 0)
        row = Gtk.Box(spacing=14, homogeneous=True)
        btrfs = st.fs == "btrfs"
        # Snapper
        c = _card("hero" if btrfs else "card-off", vertical=True, spacing=8)
        c.pack_start(_label("Snapper", "app-name"), False, False, 0)
        if btrfs:
            c.pack_start(_label("RECOMMENDED", "news-tag news-tag-new"), False, False, 0)
            c.get_children()[-1].set_halign(Gtk.Align.START)
        for p in (["Automatic before and after every update", "Restore right here, in PlunderGear"] +
                  (["Snapshots in the boot menu"] if st.bootloader == "GRUB" else [])):
            r = Gtk.Box(spacing=8)
            r.pack_start(_label("✓", "hub-tick"), False, False, 0)
            r.pack_start(_label(p, "hub-point", wrap=True), True, True, 0)
            c.pack_start(r, False, False, 0)
        if not btrfs:
            c.pack_start(_label(f"Needs Btrfs - this system is on {st.fs or 'another file system'}.", "clean-warn",
                                wrap=True), False, False, 0)
        elif job is not None:
            c.pack_start(_label("Waiting in line…" if job.state == "waiting" else "Setting up…", "app-state"),
                         False, False, 0)
        else:
            b = _button("Install Snapper", cb=self._setup_snapper)
            b.set_halign(Gtk.Align.START)
            c.pack_start(b, False, False, 0)
        row.pack_start(c, True, True, 0)
        # Timeshift
        c = _card("" if btrfs else "hero", vertical=True, spacing=8)
        c.pack_start(_label("Timeshift", "app-name"), False, False, 0)
        for p in ["Works on any disk (Btrfs or ext4)", "Its own window for setup and restore"]:
            r = Gtk.Box(spacing=8)
            r.pack_start(_label("✓", "hub-tick"), False, False, 0)
            r.pack_start(_label(p, "hub-point", wrap=True), True, True, 0)
            c.pack_start(r, False, False, 0)
        if st.timeshift:
            b = _button("Open Timeshift", cb=lambda: subprocess.Popen(["timeshift-launcher"], start_new_session=True))
        elif tjob is not None:
            b = _label("Waiting in line…" if tjob.state == "waiting" else "Installing…", "app-state")
        else:
            b = _button("Install Timeshift", "accent" if not btrfs else "chip", cb=self._install_timeshift)
        b.set_halign(Gtk.Align.START)
        c.pack_start(b, False, False, 0)
        row.pack_start(c, True, True, 0)
        self.body.pack_start(row, False, False, 0)

    def _install_timeshift(self):
        ix = self.cargo.index
        if not ix or "timeshift" not in ix.pacman:
            return
        e = ix.package_entry("timeshift")
        self.cargo._request_install(e, next((s for s in e.sources if s.kind == "pacman"), e.best_source()))
        self._redraw()

    def _snap_no(self, number) -> str:
        """User 11-30: our own running number, #1 = the oldest line still there - deleting the newest makes its
        number free again, none left starts at #1. (Snapper never reuses its own numbers; the boot menu shows
        those - the tooltip on each line says it.)"""
        snaps = self.snaps.snapshots if self.snaps is not None else []
        if getattr(self, "_snap_no_for", None) is not snaps:
            rows = drydock.snap_rows(snaps)
            self._snap_no_map = {n: len(rows) - i for i, r in enumerate(rows) for n in r.numbers}
            self._snap_no_for = snaps
        n = self._snap_no_map.get(int(number or 0))
        return f"#{n}" if n else f"#{number}"

    def _restore(self, number: int, snap: Optional[drydock.Snapshot] = None):
        from plundergear import exact, plan_dialog
        when = f" ({snap.date})" if snap else ""
        st = self.snaps
        parts = [(conf, num, dict(st.parts).get(conf, "")) for conf, num in (snap.parts if snap else {}).items()
                 if st is not None and dict(st.parts).get(conf)]
        ticks = {}
        field = None
        if parts and not (st and st.booted):
            field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            for key, text in [("root", "System - programs and system settings")] + [
                    (conf, f"{drydock.part_label(sub)} - every file in it goes back, newer ones go")
                    for conf, _num, sub in parts]:
                b = Gtk.CheckButton(label=text)
                b.set_active(True)
                ticks[key] = b
                field.pack_start(b, False, False, 0)
            text = "Tick what goes back. The current state is saved first, so you can return. A restart finishes it."
        else:
            text = (("Programs and system settings go back to how they were. Your files, games and saves stay. The "
                     "current state is saved too. A restart finishes it."))
        def picked():
            return (not ticks or ticks["root"].get_active(),
                    [f"{conf}:{num}" for conf, num, _sub in parts if conf in ticks and ticks[conf].get_active()])
        target = [""]

        def note_target(*_a):              # read by the exact steps' thread: the ticks as they are now
            system, extra = picked()
            target[0] = ",".join([str(number) if system else "0"] + extra)
        note_target()
        for b in ticks.values():
            b.connect("toggled", note_target)
        if not plan_dialog.ask(self.widget.get_toplevel(), f"Restore snapshot {self._snap_no(number)}{when}?", "Restore",
                               text=text, icon="undo-2", extra=field,
                               exact=lambda: [("", exact.action("snapper-restore", target[0]))]):
            return
        system, extra = picked()
        if not system and not extra:
            return
        e = Entry(key=f"dry:restore:{number}", name=f"snapshot {self._snap_no(number)}", icon_name="edit-undo")
        job = Job("snapper-restore", e, SourceRef("pacman", "snapper"))
        job.snapshot = number if system else 0
        job.target = ",".join([str(number) if system else "0"] + extra)
        self._add(job)

    def _snap_part(self, path: str, on: bool, tick=None):
        """A tick in 'What a snapshot saves': that place gets its own Snapper config (or loses it)."""
        from plundergear import dialogs
        label = drydock.part_label(path)
        if not on:
            st = self.snaps
            conf = next((n for n, sub in (st.parts if st else []) if sub == path), "")
            n = sum(1 for s in (st.snapshots if st else []) if conf in s.parts)
            ok, _i = dialogs.ask(self.widget.get_toplevel(), None, f"Take {label} out of the snapshots?",
                                 f"Its saved states{f' ({n})' if n else ''} are deleted - the files in it now stay.",
                                 ok="Take it out", danger=True)
            if not ok:
                if tick is not None:
                    GLib.idle_add(self._redraw)
                return
        else:
            from plundergear import exact, plan_dialog
            if not plan_dialog.ask(self.widget.get_toplevel(), f"Add {label} to the snapshots?", "Add it",
                                   text=("Snapshots save it too from now on. They take more space as its files "
                                         "change."), icon="camera",
                                   exact=lambda: [("", exact.action("snapper-include", path))]):
                if tick is not None:
                    GLib.idle_add(self._redraw)
                return
        e = Entry(key=f"dry:part:{path}", name=label.lower() if path == "/home" else path, icon_name="drive-harddisk")
        job = Job("snapper-part", e, SourceRef("pacman", "snapper"))
        job.target, job.how = path, "include" if on else "exclude"
        self._add(job)

    def _browse_snapshot(self, s: drydock.Snapshot):
        """The saved home folder (or other place) in the file manager: copy back only what you want."""
        st = self.snaps
        if st is None:
            return
        conf = next((c for c, _n in s.parts.items() if dict(st.parts).get(c) == "/home"), next(iter(s.parts), ""))
        path = drydock.part_folder(st, conf, s.parts.get(conf, 0))
        if path:
            subprocess.Popen(["xdg-open", path], start_new_session=True)

    def _setup_snapper(self):
        from plundergear import exact, plan_dialog
        st = self.snaps
        need = [p for p in drydock.snap_packages(st) if not drydock.installed(p)] if st else []
        if st is not None and st.on and not st.allowed:
            title, ok = "Let PlunderGear use your snapshots?", "Allow it"
            text = "Your user may then list, take and delete them. Your snapshot settings stay."
        elif st is not None and st.on:
            title, ok = "Finish setting up the snapshots?", "Fix"
            text = "Adds what is missing. Your snapshots and their settings stay."
        else:
            title, ok = "Turn on snapshots?", "Turn on"
            text = ("Snapper saves the system before and after every update. The first snapshot is taken now, at most "
                    "50 are kept.")
        if not plan_dialog.ask(
                self.widget.get_toplevel(), title, ok, text=text, icon="camera",
                notes=[("download", tr("Installs:") + " " + ", ".join(need))] if need else [],
                exact=lambda: [("", ([("run", "pacman -S --needed " + " ".join(need), [])] if need else []) +
                                exact.action("snapper-setup"))]):
            return
        e = Entry(key="dry:snapper", name="snapshots", icon_name="drive-harddisk")
        self._add(Job("snapper-setup", e, SourceRef("pacman", "snapper")))

    def _snapper_cmd(self, args, done_text):
        def work():
            try:
                p = subprocess.run(["snapper", "-c", "root"] + args, capture_output=True, text=True, timeout=600)
                ok, err = p.returncode == 0, (p.stderr or p.stdout).strip()
            except (OSError, subprocess.SubprocessError) as e:
                ok, err = False, str(e)
            GLib.idle_add(finish, ok, err)

        def finish(ok, err):
            if not ok:
                from plundergear import dialogs
                dialogs.ask(self.widget.get_toplevel(), None, "It did not work", err[:300], ok="OK", cancel="")
            self._load("snaps", self._read_snaps)
            return False
        if os.environ.get("PLUNDERGEAR_DRYRUN"):
            return
        threading.Thread(target=work, daemon=True).start()

    def snap_now(self):
        """Deck's "Take one now" (user 12-09): one click, no name asked."""
        self._snap_work(lambda: drydock.take_snapshot("Taken from Deck"))

    def clean_these(self, items):
        """Deck's "Clean now" (user 12-09): what Clean-up ticks at first, asked once, then cleaned."""
        self.clean, self._clean_at = list(items), time.monotonic()
        self.picked = {i.id: i.default for i in self.clean}
        self._parts = {}
        self.part_off = {}
        self._clean()

    def _take_snapshot(self):
        """Asks a name first (shown in the list and in the boot menu)."""
        from plundergear import dialogs
        e = Gtk.Entry()
        e.set_text("")
        e.set_placeholder_text("for example: Before the new driver")
        e.set_activates_default(True)
        e.get_style_context().add_class("holds-entry")
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, "Take a snapshot now",
                             "Give it a name, so you know later what it was for.", ok="Take it", field=e)
        if not ok:
            return
        name = e.get_text().strip() or "Taken by hand"
        self._snap_work(lambda: drydock.take_snapshot(name))

    def _delete_selected(self):
        from plundergear import dialogs
        nums = sorted(self.snap_sel)
        if not nums:
            return
        st = self.snaps
        if st is not None and st.booted in nums:
            nums.remove(st.booted)
        total = len(st.snapshots) if st is not None else 0
        every = total and len(nums) >= total
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None,
                             f"Delete all {len(nums)} snapshots?" if every and len(nums) > 1 else
                             f"Delete {len(nums)} snapshot{'s' if len(nums) > 1 else ''}?",
                             "You can't go back to those states any more." +
                             (" New ones are still taken as set below." if every else ""),
                             ok="Delete", danger=True)
        if ok:
            self.snap_sel.clear()
            self._snap_work(lambda: drydock.delete_snapshots(self._with_parts(nums)), tidy=True)

    def _delete_snapshot(self, s: drydock.Snapshot, numbers=None):
        from plundergear import dialogs
        numbers = numbers or [s.number]
        title = f"Delete snapshot {self._snap_no(s.number)}?"       # a before + after pair is one line
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, title,
                             "You can't go back to that state any more.", ok="Delete", danger=True)
        if ok:
            self._snap_work(lambda: drydock.delete_snapshots(self._with_parts(numbers)), tidy=True)

    def _with_parts(self, nums):
        by = {s.number: s.parts for s in (self.snaps.snapshots if self.snaps else [])}
        return [(n, by.get(n, {})) for n in nums]

    def _snap_work(self, fn, tidy=False):
        """A snapshot change as the user (Snapper lets them), then the list again. After deleting the newest
        ones: their numbers are given again (one short step with the password - Snapper keeps them otherwise)."""
        def work():
            try:
                ok, err = fn()
            except Exception as e:                       # noqa: BLE001 - shown to the user
                ok, err = False, str(e)
            marks = tidy and ok and attempt(False, drydock.number_markers)
            GLib.idle_add(finish, ok, err, marks)

        def finish(ok, err, marks=False):
            self._snap_busy = False
            if marks and self._job("snapper-tidy") is None:
                e = Entry(key="dry:tidy", name="snapshot numbers", icon_name="drive-harddisk")
                self._add(Job("snapper-tidy", e, SourceRef("pacman", "snapper")))
            if not ok:
                from plundergear import dialogs
                dialogs.ask(self.widget.get_toplevel(), None, "It did not work", err[:300], ok="OK", cancel="")
            self._load("snaps", self._read_snaps)
            return False
        if os.environ.get("PLUNDERGEAR_DRYRUN"):
            return
        if getattr(self, "_snap_busy", False):           # a second click: one at a time
            return
        self._snap_busy = True
        self._redraw()
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ clean-up
    def _build_clean(self):
        job = self._job("clean")
        if self.clean is not None and job is None and time.monotonic() - getattr(self, "_clean_at", 0) > 1800 and \
                not getattr(self, "_open", None):
            self.clean = None                            # half an hour old: measured again
        if self.clean is None:
            self._clean_at = time.monotonic()
            self._load("clean", self._read_clean)
            self.body.pack_start(_label("Measuring what could go…", "card-note"), False, False, 0)
            return
        if not hasattr(self, "_parts"):
            self._parts, self._open, self.part_off = {}, set(), {}
        picked = [i for i in self.clean if self.picked.get(i.id)]
        total = sum(max(self._item_size(i), 0) for i in picked)
        hero = _card("hero")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label(f"{drydock.human(total)} to free" if total else "Pick what to clean", "hero-title"),
                     False, False, 0)
        t.pack_start(_label("Shader caches, game covers and browser logins always stay. Open a card to see what goes.", "card-note", wrap=True), False, False, 0)
        hero.pack_start(t, True, True, 0)
        if job is not None:
            hero.pack_end(_label("Waiting in line…" if job.state == "waiting" else "Cleaning…", "app-state"),
                          False, False, 0)
        else:
            hero.pack_end(_button("Clean up", cb=self._clean, sensitive=bool(picked)), False, False, 0)
            hero.pack_end(_button("Measure again", "chip", cb=self._remeasure), False, False, 0)
        self.body.pack_start(hero, False, False, 0)
        if not self.clean:
            from plundergear.calm_art import all_good
            self.body.pack_start(all_good("All clean", "There is nothing to clean up.", "boat"), False, False, 0)
        for item in self.clean:
            outer = _card("check-row", vertical=True, spacing=8)
            r = Gtk.Box(spacing=14)
            cb = Gtk.CheckButton()
            cb.set_active(bool(self.picked.get(item.id)))
            cb.set_valign(Gtk.Align.CENTER)
            cb.set_sensitive(job is None)
            cb.connect("toggled", lambda b, i=item: self._pick(i, b.get_active()))
            r.pack_start(cb, False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(item.title, "card-value-sm"), False, False, 0)
            t.pack_start(_label(item.text, "card-note", wrap=True), False, False, 0)
            if item.warn:
                t.pack_start(_label("⚠ " + item.warn, "clean-warn", wrap=True), False, False, 0)
            if item.id == "pkgcache":
                t.pack_start(self._keep_picker(job is None), False, False, 4)
            r.pack_start(t, True, True, 0)
            size = self._item_size(item)
            r.pack_end(_label(drydock.human(size) if size >= 0 else "", "clean-size" if size >= 0
                              else "card-note"), False, False, 0)
            outer.pack_start(r, False, False, 0)
            if item.id != "journal" and not (item.id == "flatpak-unused" and not item.names):
                outer.pack_start(self._clean_inside(item, job), False, False, 0)
            self.body.pack_start(outer, False, False, 0)

    def _keep_picker(self, sensitive: bool) -> Gtk.Widget:
        """Versions kept of each package (user 12-09): 1 2 3 5 10, 3 by default - History goes back to them."""
        row = Gtk.Box(spacing=6)
        row.pack_start(_label("Versions to keep:", "card-note"), False, False, 0)
        cur = drydock.keep_versions()
        for n in drydock.KEEP_CHOICES:
            b = Gtk.Button(label=str(n))
            b.get_style_context().add_class("chip")
            if n == cur:
                b.get_style_context().add_class("chip-on")
            b.set_sensitive(sensitive)
            b.set_tooltip_text("Older versions than these show here to delete - the ones kept can be gone back to "
                               "in Updates → History")
            b.connect("clicked", lambda _b, n=n: self._set_keep(n))
            row.pack_start(b, False, False, 0)
        return row

    def _set_keep(self, n: int):
        if n == drydock.keep_versions():
            return
        drydock.set_keep_versions(n)
        self._remeasure()

    def _item_size(self, item) -> int:
        """The card's size: only the ticked parts once they are known."""
        got = self._parts.get(item.id) if hasattr(self, "_parts") else None
        if got and got[1]:
            off = self.part_off.get(item.id, set())
            return sum(p["size"] for p in got[0] if p["key"] not in off)
        return item.size

    def _clean_inside(self, item, job) -> Gtk.Widget:
        """▸ What's inside: the card opened - every package / folder / file it would delete, ticked one by one
        where they can go one by one (on by default when the card is ticked)."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        is_open = item.id in self._open
        got = self._parts.get(item.id)
        n = f" ({len(got[0])})" if got else ""
        tog = Gtk.Button(label=("▾  Hide the list" if is_open else f"▸  What's inside{n}"))
        tog.set_relief(Gtk.ReliefStyle.NONE)
        tog.get_style_context().add_class("text-link")
        tog.set_halign(Gtk.Align.START)
        tog.connect("clicked", lambda *_: self._toggle_inside(item))
        box.pack_start(tog, False, False, 0)
        if not is_open:
            return box
        if got is None:
            row = Gtk.Box(spacing=10)
            sp = Gtk.Spinner()
            sp.start()
            row.pack_start(sp, False, False, 0)
            row.pack_start(_label("Looking inside…", "card-note"), False, False, 0)
            box.pack_start(row, False, False, 0)
            return box
        parts, pickable = got
        if not parts:
            box.pack_start(_label("Nothing to list here.", "card-note"), False, False, 0)
            return box
        if not pickable:
            box.pack_start(_label("These go together in one step.", "card-note"), False, False, 0)
        off = self.part_off.setdefault(item.id, set())
        lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        lst.get_style_context().add_class("clean-list")

        def line(p):
            row = Gtk.Box(spacing=10)
            if pickable:
                pc = Gtk.CheckButton()
                pc.set_active(bool(self.picked.get(item.id)) and p["key"] not in off)
                pc.set_sensitive(job is None)
                pc.connect("toggled", lambda b, i=item, k=p["key"]: self._pick_part(i, k, b.get_active()))
                row.pack_start(pc, False, False, 0)
            else:
                row.pack_start(_label("•", "card-note"), False, False, 4)
            row.pack_start(_label(p["label"], "card-note clean-part"), True, True, 0)
            if p["size"]:
                row.pack_end(_label(drydock.human(p["size"]), "card-note"), False, False, 0)
            lst.pack_start(row, False, False, 0)
        fill_bit_by_bit(lst, parts, line)                # all of them
        if pickable and len(parts) > 1:
            allrow = Gtk.Box(spacing=8)
            allrow.pack_start(_button("Tick all", "chip", cb=lambda: self._all_parts(item, True)), False, False, 0)
            allrow.pack_start(_button("Untick all", "chip", cb=lambda: self._all_parts(item, False)), False, False, 0)
            box.pack_start(allrow, False, False, 0)
        box.pack_start(lst, False, False, 0)
        return box

    def _toggle_inside(self, item):
        if item.id in self._open:
            self._open.discard(item.id)
        else:
            self._open.add(item.id)
            if item.id not in self._parts:
                def work():
                    res = drydock.clean_parts(item)
                    GLib.idle_add(lambda: (self._parts.__setitem__(item.id, res), self._redraw(), False)[2])
                threading.Thread(target=work, daemon=True).start()
        self._redraw()

    def _pick_part(self, item, key, on):
        off = self.part_off.setdefault(item.id, set())
        (off.discard if on else off.add)(key)
        parts = self._parts.get(item.id, ([], False))[0]
        if on and not self.picked.get(item.id):
            # the card was off: ticking one part means "just this one"
            self.part_off[item.id] = {p["key"] for p in parts if p["key"] != key}
            self.picked[item.id] = True
        elif not any(p["key"] not in off for p in parts):
            self.picked[item.id] = False
        self._redraw()

    def _all_parts(self, item, on):
        self.part_off[item.id] = set() if on else {p["key"] for p in self._parts.get(item.id, ([], False))[0]}
        self.picked[item.id] = on
        self._redraw()

    def _pick(self, item, on):
        self.picked[item.id] = on
        if on:
            self.part_off[item.id] = set()          # the card ticked = everything in it
        self._redraw()

    def _remeasure(self):
        self.clean = None
        self._parts, self._open, self.part_off = {}, set(), {}
        if self.on_clean:
            self.on_clean(None)
        self._redraw()

    CLEAN_ICONS = {"pkgcache": "package", "orphans": "package", "dropped": "package", "aurcache": "folder-down",
                   "devcache": "folder-down", "owncache": "folder-down", "browser": "globe", "thumbs": "image", "journal": "scroll-text",
                   "coredump": "bug", "flatpak-unused": "shapes", "flatpak-leftover": "shapes", "backups": "archive",
                   "old-systems": "hard-drive"}

    def _clean(self):
        items = []
        for i in self.clean:
            if not self.picked.get(i.id):
                continue
            got = getattr(self, "_parts", {}).get(i.id)
            if got and got[1]:                  # only the parts left ticked
                i = drydock.narrowed(i, got[0], self.part_off.get(i.id, set()))
            if i is not None:
                items.append(i)
        if not items:
            return
        from plundergear import plan_dialog
        tiles = [plan_dialog.Tile(self.CLEAN_ICONS.get(i.id, "trash-2"), i.title, i.warn or i.text,
                                  ([(drydock.human(i.size), "src-tag")] if i.size > 0 else []) +
                                  ([("CAN'T BE UNDONE", "src-tag src-tag-warn")] if i.warn else [])) for i in items]
        snap = drydock.clean_needs_snapshot(items) and plan_dialog.snapshots_on() and drydock.snap_settings().get("before_clean", True)
        if not plan_dialog.ask(self.widget.get_toplevel(), "Delete these?", "Clean up", tiles=tiles,
                               notes=[("camera", "A snapshot of the system is taken first.")] if snap else [],
                               exact=lambda: [(i.title, drydock.clean_steps(i)) for i in items],
                               danger=any(i.warn for i in items)):
            return
        e = Entry(key="dry:clean", name="clean-up", icon_name="edit-clear-all")
        job = Job("clean", e, SourceRef("pacman", "clean"))
        job.items = items
        self._add(job)

    # ------------------------------------------------------------ mirrors
    def _build_mirrors(self):
        shown = drydock.mirror_lists(all_lists=True)
        lists = [m for m in shown if m.repo]
        job = self._job("mirrors")
        hero = _card("hero")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label("Fast downloads", "hero-title"), False, False, 0)
        only_manjaro = bool(lists) and all(m.repo == "manjaro" for m in lists)
        t.pack_start(_label(("Finds the quickest up-to-date servers of your Manjaro branch (pacman-mirrors). "
                             if only_manjaro else
                             f"Finds the quickest servers for updates, measured from {drydock.home_country()}. ") +
                            "Do it every few months, or when updates are slow.", "card-note", wrap=True),
                     False, False, 0)
        hero.set_orientation(Gtk.Orientation.HORIZONTAL)
        side = reflow.Flex(spacing=12, folded_spacing=10)   # a narrow window: the buttons under the text
        hero.pack_start(side, True, True, 0)
        side.pack_start(t, True, True, 0)
        btns = Gtk.Box(spacing=8)
        btns.set_halign(Gtk.Align.START)
        btns.set_valign(Gtk.Align.CENTER)
        btns.pack_start(_button("Manage…", "chip", cb=self.manage_sources, sensitive=self._job("sources") is None),
                        False, False, 0)
        if job is not None:
            btns.pack_start(_label("Waiting in line…" if job.state == "waiting" else "Measuring…", "app-state"),
                            False, False, 0)
        else:
            btns.pack_start(_button("Find the fastest", cb=self._rank, sensitive=bool(lists)), False, False, 0)
        side.pack_end(btns, False, False, 0)
        self.body.pack_start(hero, False, False, 0)
        for ml in shown:
            r = _card("check-row", vertical=True, spacing=4)
            top = reflow.Wrap(10)                       # the note goes on a new line when narrow
            top.add_item(_label(f"{ml.name} mirrors", "card-value-sm"))
            if not ml.repo:
                r.pack_start(top, False, False, 0)
                r.pack_start(_label(f"{ml.path} stays as it is - PlunderGear can't measure these servers.",
                                    "card-note", wrap=True), False, False, 0)
                self.body.pack_start(r, False, False, 0)
                continue
            if ml.repo == "cachyos":
                top.add_item(_label("+ its CPU-level copies (v3 / v4)", "card-note"))
            elif ml.repo == "manjaro":
                top.add_item(_label("ranked by Manjaro's pacman-mirrors", "card-note"))
            top.add_item(_label(f"{len(ml.servers)} in use, picked by you" if sources.picked(str(ml.path)) else
                                f"ranked {_ago(ml.ranked)}  ·  {len(ml.servers)} in the list", "card-note"))
            r.pack_start(top, False, False, 0)
            for srv in ml.servers[:3]:
                host = srv.split("//", 1)[-1].split("/", 1)[0]
                r.pack_start(_label("•  " + host, "card-note"), False, False, 0)
            self.body.pack_start(r, False, False, 0)
        try:
            have = any("mirrorlist-backup" in f for f in os.listdir("/etc/pacman.d"))
        except OSError:
            have = False
        if have:
            link = Gtk.Button(label="Show the last 3 lists (backups)")
            link.set_relief(Gtk.ReliefStyle.NONE)
            link.get_style_context().add_class("text-link")
            link.set_halign(Gtk.Align.START)
            link.set_tooltip_text("/etc/pacman.d in the file manager, the backup copies picked")
            link.connect("clicked", lambda *_: _show_backups(self.widget.get_toplevel()))
            self.body.pack_start(link, False, False, 0)
        elif not only_manjaro:
            self.body.pack_start(_label("The old list is kept as a backup (the last 3).", "card-note"),
                                 False, False, 0)

    # ------------------------------------------------------------ health
    def counts(self) -> Dict[str, int]:
        """What needs a look, per tab - the sidebar sections' tab chips show it."""
        h = self.health or {}
        return {"updates": len(self._updates()),
                "news": sum(1 for x in (self.news or []) if x.new and x.manual),
                "services": len(h.get("units") or []) + len(getattr(self, "stale", [])),
                "configs": len(h.get("configs") or []),
                "firmware": sum(1 for f in h.get("firmware") or [] if f.needed),
                "drivehealth": sum(1 for d in h.get("disks") or [] if d.tight)}

    def _health_count(self) -> int:
        h = self.health or {}
        return (len(h.get("units") or []) + sum(1 for d in h.get("disks") or [] if d.tight)
                + len(h.get("configs") or []) + sum(1 for f in h.get("firmware") or [] if f.needed))

    # Health's parts live under other sidebar items now (11-30): each tab is its part alone
    HEALTH_PARTS = {"Services": "services", "Drive health": "drivehealth", "Space on the drives": "drivehealth",
                    "Settings files": "configs", "Firmware": "firmware"}
    HEALTH_HEAD = {"services": ("Services", "Services that failed to start, or still run on files an update replaced."),
                   "drivehealth": ("Drive health", "Drive health, and how full they are."),
                   "configs": ("Settings files", "New default settings files from updates."),
                   "firmware": ("Firmware", "BIOS, SSD and other device updates (fwupd).")}

    def _health_part(self, part: str):
        self._build_health()
        kids = self.body.get_children()
        if self.health is None:
            return
        cur = None
        parts = {**{tr(k): v for k, v in self.HEALTH_PARTS.items()}, **self.HEALTH_PARTS}
        for c in kids:
            if isinstance(c, Gtk.Label) and c.get_text() in parts:
                cur = parts[c.get_text()]
                if cur == part:
                    self.body.remove(c)              # the tab says it already
                    continue
            if cur != part:
                self.body.remove(c)
        title, line = self.HEALTH_HEAD[part]
        hero = _card("hero")
        side = reflow.Flex(spacing=14, folded_spacing=10)   # a narrow window: the button under the text
        hero.pack_start(side, True, True, 0)
        tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tt.pack_start(_label(title, "hero-title", wrap=True), False, False, 0)
        tt.pack_start(_label(line, "card-note", wrap=True), False, False, 0)
        side.pack_start(tt, True, True, 0)
        again = _button("Check again", "chip", cb=lambda: self._load("health", self._read_health))
        again.set_halign(Gtk.Align.START)
        side.pack_end(again, False, False, 0)
        self.body.pack_start(hero, False, False, 0)
        self.body.reorder_child(hero, 0)
        if part == "services":
            self._stale_card(1)

    def _build_services(self):
        self._health_part("services")

    def _build_drivehealth(self):
        self._health_part("drivehealth")

    def _build_configs(self):
        self._health_part("configs")

    def _build_firmware(self):
        self._health_part("firmware")

    def _build_health(self):
        h = self.health
        if h is None:
            self.body.pack_start(_label("Checking…", "card-note"), False, False, 0)
            return
        n = self._health_count()
        hero = _card("hero", "warn-hero" if n else "")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label(f"{n} thing{'s' if n > 1 else ''} to look at" if n else "All well", "hero-title"),
                     False, False, 0)
        t.pack_start(_label("Services, disk space, settings files and firmware." if n else
                            "Services, disk space, settings files and firmware.",
                            "card-note", wrap=True), False, False, 0)
        if not n:
            from plundergear.calm_art import Scene
            hero.pack_start(Scene("lighthouse", 64), False, False, 0)
        side = reflow.Flex(spacing=14, folded_spacing=10)   # a narrow window: the button under the text
        hero.pack_start(side, True, True, 0)
        side.pack_start(t, True, True, 0)
        again = _button("Check again", "chip", cb=lambda: self._load("health", self._read_health))
        again.set_halign(Gtk.Align.START)
        side.pack_end(again, False, False, 0)
        self.body.pack_start(hero, False, False, 0)
        busy = {(j.action, j.target) for j in self._jobs()}

        # services that failed to start
        self.body.pack_start(_label("Services", "section-title"), False, False, 0)
        if not h["units"]:
            from plundergear.calm_art import all_good
            self.body.pack_start(all_good("All hands on deck", "Every background service started fine.",
                                          "anchor"), False, False, 0)
        for u in h["units"]:
            r = _card("check-row")
            tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tt.pack_start(_label(u.description or u.name, "card-value-sm"), False, False, 0)
            tt.pack_start(_label(f"{u.name} didn't start" + (" (your session)" if u.user else ""), "card-note"),
                          False, False, 0)
            r.pack_start(tt, True, True, 0)
            if ("service", u.name) in busy:
                r.pack_end(_label("Restarting…", "app-state"), False, False, 0)
            else:
                r.pack_end(_button("Start again", cb=lambda u=u: self._service(u)), False, False, 0)
                r.pack_end(_button("Log", "chip", cb=lambda u=u: self._show_text(f"{u.name} - last lines",
                                                                                 drydock.unit_log(u), mono=True)),
                           False, False, 0)
            self.body.pack_start(r, False, False, 0)

        # drive health (SMART through UDisks2 - no password)
        drives = h.get("drives") or []
        if drives:
            self.body.pack_start(_label("Drive health", "section-title"), False, False, 0)
            for d in drives:
                self.body.pack_start(self._drive_health_card(d), False, False, 0)

        # disks
        self.body.pack_start(_label("Space on the drives", "section-title"), False, False, 0)
        for d in h["disks"]:
            r = _card("check-row", vertical=True, spacing=6)
            top = Gtk.Box(spacing=10)
            top.pack_start(_label(d.target, "card-value-sm"), False, False, 0)
            top.pack_end(_label(f"{drydock.human(d.avail)} free of {drydock.human(d.size)}",
                                "clean-warn" if d.tight else "card-note"), False, False, 0)
            r.pack_start(top, False, False, 0)
            bar = Gtk.ProgressBar()
            bar.set_fraction(d.percent / 100)
            if d.tight:
                bar.get_style_context().add_class("bar-warn")
            r.pack_start(bar, False, False, 0)
            if d.tight:
                r.pack_start(_label("Nearly full - Clean-up can make room.", "clean-warn"), False, False, 0)
            self.body.pack_start(r, False, False, 0)

        # settings files with a new version
        self.body.pack_start(_label("Settings files", "section-title"), False, False, 0)
        if not h["configs"]:
            from plundergear.calm_art import all_good
            self.body.pack_start(all_good("No new settings files", "Every settings file is as you left it - "
                                          "nothing to merge.", "lighthouse"), False, False, 0)
        free = [p for p in h["configs"] if ("config", p) not in busy]
        known = h.get("risk") or {}
        risk = {p: known[p] if p in known else drydock.config_risk(p) for p in h["configs"]}
        known_a = h.get("advice") or {}
        advice = {p: known_a[p] if p in known_a else drydock.config_advice(p) for p in h["configs"]}
        if len(free) > 1:
            # several at once: one choice for all of them (each row can still be decided alone)
            r = _card("check-row", vertical=True, spacing=8)
            r.pack_start(_label(f"{len(free)} files wait for a decision. The green button is the better choice for each.",
                                "card-note", wrap=True), False, False, 0)
            btns = reflow.Wrap(10)
            better = [p for p in free if advice[p][0] in ("keep", "new")]       # a merge is done one by one
            if better:
                btns.add_item(_button(f"Do the recommended · {len(better)}", "accent",
                                      cb=lambda ps=better: self._config_better(ps, advice)))
            btns.add_item(_button("Keep all mine", "chip", cb=lambda ps=free: self._config_all(ps, "keep")))
            r.pack_start(btns, False, False, 0)
            self.body.pack_start(r, False, False, 0)
        for path in h["configs"]:
            r = _card("check-row", vertical=True, spacing=8)
            tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tt.pack_start(_label(path.rsplit(".", 1)[0], "card-value-sm"), False, False, 0)
            tt.pack_start(_label("A new default came with an update" if path.endswith(".pacnew") else
                                 "Your old copy, kept when its program was removed", "card-note"), False, False, 0)
            pick, why = advice[path]
            if risk[path]:
                tt.pack_start(_label(risk[path], "clean-warn", wrap=True), False, False, 0)
            elif why:
                tt.pack_start(_label(why, "card-value-sm", wrap=True), False, False, 0)
            r.pack_start(tt, False, False, 0)
            if ("config", path) in busy:
                r.pack_start(_label("Working…", "app-state"), False, False, 0)
            else:
                # the better one first and green; under the text, so a narrow window cuts nothing
                new, orig = path.endswith(".pacnew"), path.rsplit(".", 1)[0]
                btns = [("keep", _button("Keep mine" if new else "Delete the old copy", "accent" if pick == "keep" else
                                         "chip", cb=lambda p=path: self._config(p, "keep")))]
                if not (new and orig in drydock.NEVER_NEW):
                    btns.append(("new", _button("Use the new one" if new else "Use the old one", "accent" if pick == "new"
                                                else "chip", cb=lambda p=path: self._config(p, "new"))))
                if new:
                    btns.append(("merge", _button("Merge…", "accent" if pick == "merge" else "chip",
                                                  cb=lambda p=path: self._merge(p))))
                btns.append(("", _button("Compare", "chip", cb=lambda p=path: self._show_text(
                    f"{p.rsplit('/', 1)[-1]} - what differs", drydock.config_diff(p), mono=True, diff=True))))
                line = reflow.Wrap(10)
                for _k, b in sorted(btns, key=lambda x: x[0] != pick or not pick):
                    line.add_item(b)
                r.pack_start(line, False, False, 0)
            self.body.pack_start(r, False, False, 0)

        # firmware
        self.body.pack_start(_label("Firmware", "section-title"), False, False, 0)
        fw = h["firmware"]
        if fw is None:
            r = _card("check-row")
            r.pack_start(_label("BIOS, SSD and other device updates need fwupd.", "card-note", wrap=True),
                         True, True, 0)
            r.pack_end(_button("Install fwupd", cb=self._install_fwupd), False, False, 0)
            self.body.pack_start(r, False, False, 0)
        elif not fw:
            from plundergear.calm_art import all_good
            self.body.pack_start(all_good("Firmware is up to date", "No device has a newer firmware waiting.", "compass"), False, False, 0)
        else:
            for f in fw:
                r = _card("check-row")
                tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                tt.pack_start(_label(f.device, "card-value-sm"), False, False, 0)
                if f.summary:
                    tt.pack_start(_label(f.summary, "card-note", wrap=True), False, False, 0)
                v = _label("", "card-note")
                v.set_markup(version_markup(f.have, f.new))
                tt.pack_start(v, False, False, 0)
                r.pack_start(tt, True, True, 0)
                if ("firmware", f.id) in busy:
                    r.pack_end(_label("Updating…", "app-state"), False, False, 0)
                elif not f.needed:
                    # Secure Boot's key lists while Secure Boot is off: they protect nothing now - still allowed
                    tt.pack_start(_label("Not needed - Secure Boot is off on this computer.", "app-state ok"),
                                  False, False, 0)
                    r.pack_end(_button("Update anyway", "chip", cb=lambda f=f: self._firmware(f)), False, False, 0)
                elif False:
                    r.pack_end(_label("Updating…", "app-state"), False, False, 0)
                else:
                    r.pack_end(_button("Update", cb=lambda f=f: self._firmware(f)), False, False, 0)
                self.body.pack_start(r, False, False, 0)

    def _service(self, u):
        e = Entry(key=f"dry:svc:{u.name}", name=u.description or u.name, icon_name="system-run")
        job = Job("service", e, SourceRef("pacman", "service"))
        job.target, job.user_unit = u.name, u.user
        self._add(job)

    def _config_ask(self, title, ok, text, paths, how) -> bool:
        from plundergear import exact, plan_dialog
        act = "config-use-new" if how == "new" else "config-keep"
        gone = [p for p in paths if how == "keep" and p.endswith(".pacsave")]     # the only copy of those settings
        return plan_dialog.ask(self.widget.get_toplevel(), title, ok, text=text, icon="file-text", danger=bool(gone),
                               exact=lambda: [(p if len(paths) > 1 else "", exact.action(act, p)) for p in paths])

    KEEP_TEXT = "Your settings stay as they are. The new default's copy is deleted."
    KEEP_OLD_TEXT = "Your old copy from a removed program is deleted for good."

    def _config_all(self, paths, how):
        if how == "new":
            if not self._config_ask(f"Use all {len(paths)} new ones?", "Use all new ones",
                                    "Your settings in them are replaced; each old file is kept as .plundergear-bak.",
                                    paths, how):
                return
        else:
            old = any(p.endswith(".pacsave") for p in paths)
            if not self._config_ask(f"Keep all {len(paths)} of yours?", "Keep all mine",
                                    tr(self.KEEP_TEXT) + (" " + tr("Old copies from removed programs are deleted for "
                                                                   "good.") if old else ""), paths, how):
                return
        for path in paths:
            self._config(path, how, ask=False)

    def _config_better(self, paths, advice):
        """Each file the way its green button says - one question that names them."""
        from plundergear import exact, plan_dialog
        keep, new = ([p for p in paths if advice[p][0] == w] for w in ("keep", "new"))

        def names(ps):
            return ", ".join(os.path.basename(p.rsplit(".", 1)[0]) for p in ps)
        text = "\n".join(([tr("Yours stays: {0}.").format(names(keep))] if keep else []) +
                         ([tr("The new one comes in: {0}. Yours is kept as .plundergear-bak.").format(names(new))]
                          if new else []))
        if plan_dialog.ask(self.widget.get_toplevel(), f"Do the recommended for {len(paths)} files?", "Do it",
                           text=i18n.Raw(text), icon="file-text",
                           exact=lambda: [(p, exact.action("config-use-new" if p in new else "config-keep", p))
                                          for p in paths]):
            for p in paths:
                self._config(p, advice[p][0], ask=False)

    MERGE_TOOLS = (("meld", "Meld"), ("kompare", "Kompare"), ("kdiff3", "KDiff3"))

    def _merge(self, path):
        """Line by line, as pacdiff does: a compare program shows the new default next to yours; what you take
        over goes into yours. The program runs as you on copies (in /run/user/<uid>/plundergear-merge); when
        it closes and yours changed, the root helper puts it in place (yours before: .plundergear-bak)."""
        from plundergear import dialogs
        tool = next((t for t, _n in self.MERGE_TOOLS if shutil.which(t)), "")
        if not tool:
            ok, _i = dialogs.ask(self.widget.get_toplevel(), None, "Merging needs Meld",
                                 ("Meld shows both side by side - move over the lines you want with one click. "
                                  "Install it?"), ok="Install Meld")
            if ok:
                self._install_pkg("meld")
            return
        orig = path.rsplit(".", 1)[0]
        try:
            mine, new = open(orig, "rb").read(), open(path, "rb").read()
        except OSError:
            dialogs.ask(self.widget.get_toplevel(), None, "Only root can read it",
                        f"{os.path.basename(orig)} is closed to users - Compare / Merge can't open it. Keep yours, "
                        "or use the new one.", ok="OK", cancel="")
            return
        d = f"/run/user/{os.getuid()}/plundergear-merge"
        os.makedirs(d, mode=0o700, exist_ok=True)
        work = os.path.join(d, os.path.basename(orig))
        newf = work + ".new-default"
        for f, data, mode in ((work, mine, 0o600), (newf, new, 0o400)):
            try:
                os.chmod(f, 0o600)
                os.unlink(f)
            except OSError:
                pass
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode | 0o200)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.chmod(f, mode)
        argv = {"meld": ["meld", newf, work], "kompare": ["kompare", newf, work],
                "kdiff3": ["kdiff3", newf, work, "-o", work]}[tool]

        def wait():
            try:
                subprocess.run(argv)
                merged = open(work, "rb").read()
            except OSError:
                merged = mine
            GLib.idle_add(done, merged)

        def done(merged):
            if merged == mine:
                from plundergear import toast
                toast.show(f"Nothing changed - your {os.path.basename(orig)} stays as it was", kind="info")
                return False
            ok, _i = dialogs.ask(self.widget.get_toplevel(), None, f"Use the merged {os.path.basename(orig)}?",
                                 ("It replaces yours (yours is kept as .plundergear-bak), and the new default's "
                                  "copy is removed."), ok="Use it")
            if ok:
                e = Entry(key=f"dry:cfg:{path}", name=os.path.basename(orig), icon_name="text-x-generic")
                job = Job("config", e, SourceRef("pacman", "config"))
                job.target, job.how = path, "merge"
                self._add(job)
            return False
        threading.Thread(target=wait, daemon=True).start()

    def _config(self, path, how, ask=True):
        if how == "new" and ask:
            risk = drydock.config_risk(path)
            if not self._config_ask("Use the new one?", "Use it anyway" if risk else "Use the new one",
                                    (risk + " " if risk else "") +
                                    "Your settings in it are replaced; yours is kept as .plundergear-bak.", [path], how):
                return
        elif ask:
            old = path.endswith(".pacsave")
            if not self._config_ask("Keep yours?", "Delete the old copy" if old else "Keep mine",
                                    self.KEEP_OLD_TEXT if old else self.KEEP_TEXT, [path], how):
                return
        e = Entry(key=f"dry:cfg:{path}", name=path.rsplit("/", 1)[-1], icon_name="text-x-generic")
        job = Job("config", e, SourceRef("pacman", "config"))
        job.target, job.how = path, how
        self._add(job)

    def _firmware(self, f):
        from plundergear import dialogs
        # two short sentences: why (only when it isn't needed) and what to mind
        why = "Only needed if you turn Secure Boot on later. " if not f.needed else (f.summary + ". " if f.summary else "")
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, f"Update {f.device}?",
                             why + "Keep the computer on until it's done - a restart finishes it.", ok="Update")
        if ok:
            job = Job("firmware", Entry(key=f"dry:fw:{f.id}", name=f.device, icon_name="computer"),
                      SourceRef("pacman", "fwupd"))
            job.target = f.id
            self._add(job)

    def _install_pkg(self, name: str):
        ix = self.cargo.index
        if ix and name in ix.pacman:
            e = ix.package_entry(name)
            self.cargo._request_install(e, next((s for s in e.sources if s.kind == "pacman"), None))
            self._redraw()

    def _restart_stale(self):
        from plundergear import dialogs
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, "Restart them?",
                             "Each starts again on the new files - a few seconds each.", ok="Restart them")
        if ok:
            e = Entry(key="dry:stale", name="services on old files", icon_name="system-run")
            self._add(Job("restart-stale", e, SourceRef("pacman", "service")))

    def _install_fwupd(self):
        ix = self.cargo.index
        if ix and "fwupd" in ix.pacman:
            e = ix.package_entry("fwupd")
            self.cargo._request_install(e, next((s for s in e.sources if s.kind == "pacman"), None))
            self._redraw()

    def _show_text(self, title, text, mono=False, diff=False):
        """A plain text in a window: a service's log, a settings file's differences."""
        from html import escape
        w = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        w.set_transient_for(self.widget.get_toplevel())
        w.set_modal(True)
        w.set_decorated(False)
        w.set_titlebar(Gtk.Box())
        w.get_style_context().add_class("notes-window")
        w.set_default_size(860, 560)
        w.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        w.connect("key-press-event", lambda _w, e: e.keyval == 65307 and w.destroy())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = Gtk.Box(spacing=10)
        head.get_style_context().add_class("notes-head")
        head.pack_start(_label(title, "app-name", wrap=True), True, True, 0)
        head.pack_end(_button("Close", "chip", cb=w.destroy), False, False, 0)
        box.pack_start(head, False, False, 0)
        sc = Gtk.ScrolledWindow()
        sc.set_overlay_scrolling(False)
        lines = []
        for line in (text or "(empty)").splitlines():
            e = escape(line)
            if diff and line.startswith("+") and not line.startswith("+++"):
                e = f'<span foreground="{NEW_GREEN}">{e}</span>'
            elif diff and line.startswith("-") and not line.startswith("---"):
                e = f'<span foreground="{OLD_RED}">{e}</span>'
            lines.append(e)
        lbl = _label("", "news-body", wrap=True)
        lbl.set_markup(("<tt>" + "\n".join(lines) + "</tt>") if mono else "\n".join(lines))
        lbl.set_selectable(True)
        lbl.set_valign(Gtk.Align.START)
        for side in ("top", "bottom", "start", "end"):
            getattr(lbl, f"set_margin_{side}")(20)
        sc.add(lbl)
        box.pack_start(sc, True, True, 0)
        w.add(box)
        w.show_all()

    # ------------------------------------------------------------ commands (shell aliases)
    def _build_commands(self):
        from plundergear import aliases
        if not hasattr(self, "alias_state"):
            self.alias_state = aliases.load()
        sh = aliases.shells()
        hero = _card("hero")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label("Terminal commands", "hero-title"), False, False, 0)
        t.pack_start(_label("Type them in a terminal to update, rank mirrors or clean up - no window needed. "
                            + (f"For {sh[0]} (and {', '.join(sh[1:])})." if len(sh) > 1 else f"For {sh[0]}."),
                            "card-note", wrap=True), False, False, 0)
        hero.pack_start(t, True, True, 0)
        self.body.pack_start(hero, False, False, 0)
        if getattr(self, "_alias_changed", False):
            terms = aliases.open_terminals(self._alias_changed_at)
            if terms:
                self.body.pack_start(self._terminals_card(terms), False, False, 0)
        for c in aliases.COMMANDS:
            st = self.alias_state[c.id]
            r = _card("check-row")
            tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            tt.pack_start(_label(c.title, "card-value-sm"), False, False, 0)
            tt.pack_start(_label(c.text, "card-note", wrap=True), False, False, 0)
            name = Gtk.Entry()
            name.set_text(st["name"])
            name.set_width_chars(14)
            name.set_max_length(24)
            name.get_style_context().add_class("alias-entry")
            row = Gtk.Box(spacing=8)
            row.pack_start(_label("Command:", "card-note"), False, False, 0)
            row.pack_start(name, False, False, 0)
            i18n.keep(st["name"])
            taken = aliases.taken_by(st["name"], c.id)
            bad = not aliases.valid_name(st["name"])
            distro = aliases.distro_alias(taken)
            if distro:
                # CachyOS' own update / mirror / cleanup: ours may take their place (switch on = replace)
                who = drydock.system_name()
                note = (f"Replaces {who}'s own {st['name']} - type it in a new terminal" if st["on"] else
                        f"{who} has its own {st['name']} - switch on to use PlunderGear's instead")
                taken = ""
            else:
                note = ("Letters, numbers, - and _ only" if bad else f"Already used by {taken} - pick another name"
                        if taken else (f"Type {st['name']} in a new terminal" if st["on"] else ""))
            lb = _label(note, "clean-warn" if (bad or taken) else "card-note", wrap=True)
            lb.set_max_width_chars(70)
            row.pack_start(lb, False, False, 0)
            tt.pack_start(row, False, False, 0)
            r.pack_start(tt, True, True, 0)
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_active(st["on"])
            sw.set_sensitive(st["on"] or not (bad or taken))
            sw.connect("state-set", lambda _w, on, c=c: self._alias_set(c.id, on=on))
            name.connect("activate", lambda e, c=c: self._alias_set(c.id, name=e.get_text().strip()))
            name.connect("focus-out-event", lambda e, _ev, c=c: self._alias_set(c.id, name=e.get_text().strip()) and False)
            r.pack_end(sw, False, False, 0)
            self.body.pack_start(r, False, False, 0)
        self.body.pack_start(_label("A new terminal knows them; one already open doesn't.", "card-note"), False, False, 0)

    def _terminals_card(self, terms) -> Gtk.Widget:
        """After a change: open terminals still know the old commands - say so, and restart the idle ones."""
        from plundergear import aliases
        idle = [t for t in terms if not t["busy"]]
        busy = [t for t in terms if t["busy"]]
        c = _card("hero", "warn-hero")
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        n = len(terms)
        t.pack_start(_label(f"{n} open terminal{'s' if n > 1 else ''} still know{'' if n > 1 else 's'} the old "
                            "commands", "app-name"), False, False, 0)
        t.pack_start(_label("A terminal reads them when it starts. Restart it to use the new ones.", "card-note",
                            wrap=True), False, False, 0)
        for b in busy:
            progs = ", ".join(sorted(set(b["busy"])))[:80]
            t.pack_start(_label(f"{b['name']} - busy ({progs}): restart it yourself when you're done there",
                                "card-note", wrap=True), False, False, 0)
        c.pack_start(t, True, True, 0)
        if idle:
            def go():
                from plundergear import dialogs
                ok, _i = dialogs.ask(self.widget.get_toplevel(), None,
                                     f"Restart {len(idle)} terminal{'s' if len(idle) > 1 else ''}?",
                                     ("Nothing runs in it - it reopens with the new commands."
                                      if len(idle) == 1 else
                                      "Nothing runs in them - they reopen with the new commands."),
                                     ok="Restart")
                if ok:
                    aliases.restart_terminals(idle)
                    GLib.timeout_add(1500, lambda: (self._redraw(), False)[1])
            c.pack_end(_button(("Restart them" if len(idle) > 1 else "Restart it") if not busy else
                               f"Restart the idle one{'s' if len(idle) > 1 else ''} ({len(idle)})", cb=go),
                       False, False, 0)
        return c

    def _alias_set(self, cid, on=None, name=None):
        from plundergear import aliases
        st = self.alias_state[cid]
        if name is not None:
            if name == st["name"]:
                return False
            st["name"] = name
            taken = aliases.taken_by(name, cid)
            if not aliases.valid_name(name) or (taken and not aliases.distro_alias(taken)):
                st["on"] = False
        if on is not None:
            st["on"] = on
        aliases.apply(self.alias_state, aliases.launch_command())
        self._alias_changed = True
        self._alias_changed_at = aliases.since_boot()
        GLib.idle_add(self._redraw)
        return False

    def manage_sources(self, tab: str = "sources"):
        """Package sources on / off / added, and which servers are used (user 12-07)."""
        from plundergear import sources_window

        def done(steps):
            e = Entry(key="dry:sources", name="package sources", icon_name="network-server")
            job = Job("sources", e, SourceRef("pacman", "sources"))
            job.items = steps
            self._add(job)
        win = self.widget.get_toplevel()
        sources_window.manage(win, done, lambda: win.rigging._cachyos_off_offer(asked=True), tab)

    def _rank(self):
        from plundergear import plan_dialog
        lists = drydock.mirror_lists()
        need = any(m.repo != "manjaro" for m in lists) and not shutil.which("rate-mirrors")
        if not plan_dialog.ask(self.widget.get_toplevel(), "Find the fastest servers?", "Find them",
                               text=("Measures the download servers and puts the quickest first. Takes a few minutes. "
                                     "The old list is kept."), icon="gauge",
                               notes=[("download", tr("Installs:") + " rate-mirrors")] if need else [],
                               exact=lambda: [("", drydock.mirror_steps(lists, need))]):
            return
        e = Entry(key="dry:mirrors", name="mirrors", icon_name="network-server")
        self._add(Job("mirrors", e, SourceRef("pacman", "mirrors")))
