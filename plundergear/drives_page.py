# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Drives (user 12-17, redesign): Overview (what needs you + every drive), Health (one drive at a time: its numbers,
30 days of its counters, self-test, connection), Tools (every drive job in its own window), Settings (automatic
care, power, USB cases) and the Boot stick view behind the header's button. Partitions stay HoldsPage's."""

import os
import shutil
import subprocess
import threading
import time
from typing import Dict, List

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from plundergear import drive_checks, drive_tools, holds, settings, theme  # noqa: E402
from plundergear.i18n import tr  # noqa: E402
from plundergear.reflow import Cols, Wrap  # noqa: E402


def _label(text, css="", wrap=False, xalign=0.0, ellipsize=False):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    elif ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
    return lbl


def _button(text, css="chip", cb=None, sensitive=True):
    b = Gtk.Button(label=text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.set_sensitive(sensitive)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def _card(*css, vertical=True, spacing=10):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for c in ("card",) + css:
        box.get_style_context().add_class(c)
    return box


def _icon(name, px=28, css="card-icon"):
    im = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.DIALOG)
    im.set_pixel_size(px)
    for c in css.split():
        im.get_style_context().add_class(c)
    im.set_valign(Gtk.Align.START)
    return im


def _tag(text, lvl=""):
    return _label(text, "src-tag " + {"ok": "src-tag-on", "warn": "src-tag-warn"}.get(lvl, ""))


def _head(text):
    lb = _label(text, "card-title")
    lb.set_margin_top(6)
    return lb


NO_SMART = "This drive doesn't tell how it is (no SMART)."
LOST = "The disk service lost sight of this drive - its health can't be read right now."


def drive_icon(d) -> str:
    if d.kind in ("usb", "sd"):
        return "drive-removable-media-symbolic"
    return "drive-harddisk-symbolic" if d.kind == "hdd" else "drive-harddisk-solidstate-symbolic"


def about(p, d) -> bool:
    """The problem is this drive's (two drives of one model have the same name: the device tells them apart)."""
    return p.dev == d.path if p.dev else bool(p.drive) and p.drive == d.model


def verdict(d, problems) -> tuple:
    """(level ok/warn/bad, tag text, one line) for a drive."""
    h = d.health or {}
    mine = [p for p in problems if about(p, d)]
    if h.get("ok") is False:
        return "bad", "PROBLEM", h.get("note") or "The drive reports a problem."
    if any(p.level == drive_checks.FIX for p in mine):
        return "warn", "NEEDS YOU", next(p.title for p in mine if p.level == drive_checks.FIX)
    if mine:
        return "warn", "WORTH A LOOK", mine[0].title
    if h.get("ok") is None:
        return "", "NOT KNOWN", NO_SMART
    return "ok", "HEALTHY", "Every counter is fine."


# what the Health chart can show: (key in the history, name, unit)
TRENDS = (("temp", "Temperature", "\u00a0°C"), ("wear", "Worn", "%"), ("realloc", "Moved sectors", ""),
          ("pending", "Waiting sectors", ""), ("bad", "Errors", ""), ("crc", "Transfer errors", ""),
          ("parks", "Head parks", ""))


def chart_scale(lo: float, hi: float) -> List[float]:
    """3-5 round lines around the values: 26..33 -> 26, 28, 30, 32, 34. Counters are whole numbers: never a half."""
    import math
    if hi - lo < 2:                                  # a flat line in the middle of a small range
        lo, hi = max(0, lo - 1), hi + 1
    raw = (hi - lo) / 4
    p = 10 ** math.floor(math.log10(raw))
    step = max(1, next(m * p for m in (1, 2, 5, 10) if m * p >= raw))
    first = math.floor(lo / step)
    return [i * step for i in range(first, math.ceil(hi / step) + 1)]


def _day(iso: str) -> float:
    return time.mktime(time.strptime(iso, "%Y-%m-%d"))


class Trend(Gtk.DrawingArea):
    """One counter day by day (user 01-01: with its unit, and it answers the pointer): the scale on the left, the days
    below, a dot for every day written down. Under the pointer: that day, its value, the change since the row before.
    Days without a row keep their room. Only the pointer repaints it - nothing moves by itself."""
    PAD_T, PAD_B, PAD_R = 12, 26, 14

    def __init__(self, rows, unit: str, lvl: str):
        super().__init__()
        self.rows = [(d, _day(d), v) for d, v in rows]
        self.unit, self.lvl, self.hot = unit, lvl, None
        self.scale = chart_scale(min(r[2] for r in self.rows), max(r[2] for r in self.rows))
        self.pts: List[tuple] = []
        self.set_size_request(-1, 190)
        self.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("draw", self._draw)
        self.connect("motion-notify-event", lambda _w, e: self._point(e.x))
        self.connect("leave-notify-event", lambda *_: self._point(None))

    def say(self, v: float) -> str:
        return f"{v:,.0f}{self.unit}"

    def _point(self, x):
        hot = None if x is None or not self.pts else min(range(len(self.pts)), key=lambda i: abs(self.pts[i][0] - x))
        if hot != self.hot:
            self.hot = hot
            self.queue_draw()
        return False

    def _text(self, text, px, bold=False):
        lay = self.create_pango_layout(text)
        fd = self.get_style_context().get_font(self.get_style_context().get_state()).copy()
        fd.set_absolute_size(px * Pango.SCALE)
        fd.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
        lay.set_font_description(fd)
        return lay, *lay.get_pixel_size()

    def _draw(self, _w, cr):
        import math
        w, h = self.get_allocated_width(), self.get_allocated_height()
        col = {"warn": (0.94, 0.71, 0.16), "bad": (0.9, 0.33, 0.29)}.get(self.lvl, (0.13, 0.83, 0.67))
        soft = (0.62, 0.72, 0.69)
        names = [self._text(self.say(v), 12) for v in self.scale]
        left = max(n[1] for n in names) + 12
        top, bottom, right = self.PAD_T, h - self.PAD_B, w - self.PAD_R
        lo, hi = self.scale[0], self.scale[-1]
        t0, t1 = self.rows[0][1], self.rows[-1][1]

        def px(t):
            return left + 6 + (t - t0) / max(1, t1 - t0) * (right - left - 6)

        def py(v):
            return bottom - (v - lo) / (hi - lo) * (bottom - top)
        cr.set_line_width(1)
        for v, (lay, tw, th) in zip(self.scale, names):
            y = round(py(v)) + 0.5
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.move_to(left, y)
            cr.line_to(w, y)
            cr.stroke()
            cr.set_source_rgb(*soft)
            cr.move_to(left - 10 - tw, y - th / 2)
            PangoCairo.show_layout(cr, lay)
        # the days: the first, the last, and as many between as fit
        n = max(1, min(4, int((right - left) / 90), round((t1 - t0) / 86400)))
        for i in range(n + 1):
            t = t0 + (t1 - t0) * i / n
            lay, tw, th = self._text(time.strftime("%m-%d", time.localtime(t + 43200)), 12)     # noon: clock changes
            cr.move_to(min(max(left, px(t) - tw / 2), w - tw), h - th - 1)
            cr.set_source_rgb(*soft)
            PangoCairo.show_layout(cr, lay)
        self.pts = pts = [(px(t), py(v)) for _d, t, v in self.rows]
        cr.move_to(*pts[0])
        for p in pts[1:]:
            cr.line_to(*p)
        line = cr.copy_path()
        cr.line_to(pts[-1][0], bottom)
        cr.line_to(pts[0][0], bottom)
        cr.close_path()
        cr.set_source_rgba(*col, 0.14)
        cr.fill()
        cr.append_path(line)
        cr.set_source_rgb(*col)
        cr.set_line_width(2.2)
        cr.set_line_join(cairo.LineJoin.ROUND)
        cr.stroke()
        for i, p in enumerate(pts):
            cr.arc(*p, 4.5 if i in (self.hot, len(pts) - 1) else 2.6, 0, 2 * math.pi)
            cr.fill()
        if self.hot is None or self.hot >= len(pts):
            return
        x, y = pts[self.hot]
        cr.set_source_rgba(1, 1, 1, 0.25)
        cr.set_line_width(1)
        cr.move_to(round(x) + 0.5, top)
        cr.line_to(round(x) + 0.5, bottom)
        cr.stroke()
        day, _t, v = self.rows[self.hot]
        big = self._text(self.say(v), 15, True)
        diff = v - self.rows[self.hot - 1][2] if self.hot else 0
        small = self._text(day + (f"   {diff:+,.0f}{self.unit}" if diff else ""), 12)
        bw, bh = max(big[1], small[1]) + 24, big[2] + small[2] + 16
        bx = x + 14 if x + 14 + bw <= w else x - 14 - bw
        by = min(max(0, y - bh / 2), bottom - bh)
        r = 9
        cr.new_sub_path()
        for cx, cy, a0 in ((bx + bw - r, by + r, -0.5), (bx + bw - r, by + bh - r, 0), (bx + r, by + bh - r, 0.5),
                           (bx + r, by + r, 1)):
            cr.arc(cx, cy, r, a0 * math.pi, (a0 + 0.5) * math.pi)
        cr.close_path()
        cr.set_source_rgba(0.02, 0.09, 0.09, 0.96)
        cr.fill_preserve()
        cr.set_source_rgba(*col, 0.6)
        cr.stroke()
        cr.set_source_rgb(0.93, 0.98, 0.96)
        cr.move_to(bx + 12, by + 7)
        PangoCairo.show_layout(cr, big[0])
        cr.set_source_rgb(*soft)
        cr.move_to(bx + 12, by + 9 + big[2])
        PangoCairo.show_layout(cr, small[0])


class DrivesPage:
    def __init__(self, cargo, holds_page=None):
        self.cargo, self.holds_page = cargo, holds_page
        self.goto = None                         # set by the window: goto(section, tab)
        self.tab = "overview"
        self.pick = ""                           # the drive shown on Health
        self.trend, self.trend_days = "", 30     # the chart's picked counter ("" = what matters most), its days
        self.disks: List[holds.Disk] = []
        self.problems: List[drive_checks.Problem] = []
        self.hist: Dict = {}
        self.links: Dict[str, Dict] = {}
        self.state: Dict = {}
        self.loaded = False
        self.loading = self._again = False
        self.on_count = None                     # the sidebar badge
        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.widget.set_overlay_scrolling(False)
        self.widget.get_style_context().add_class("settings-scroll")
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for side in ("top", "bottom", "start", "end"):
            getattr(outer, f"set_margin_{side}")(28 if side in ("top", "bottom") else 32)
        self.widget.add(outer)
        head = Gtk.Box(spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.title_lbl = _label("Drives", "page-title")
        self.sub_lbl = _label("", "page-sub")
        titles.pack_start(self.title_lbl, False, False, 0)
        titles.pack_start(self.sub_lbl, False, False, 0)
        head.pack_start(titles, True, True, 0)
        btns = Gtk.Box(spacing=10)
        btns.set_valign(Gtk.Align.START)
        stick = Gtk.Button()                     # the boot stick's own button: icon + words (user 12-17)
        sb = Gtk.Box(spacing=8)
        sb.pack_start(_icon("drive-removable-media-symbolic", 20, ""), False, False, 0)
        sb.pack_start(_label("Boot stick"), False, False, 0)
        stick.add(sb)
        stick.get_style_context().add_class("stick-button")
        stick.set_tooltip_text(tr("Make a boot stick from an ISO picture"))
        stick.connect("clicked", lambda *_: self.show_stick())
        btns.pack_start(stick, False, False, 0)
        btns.pack_start(_button("Check again", cb=lambda: self.reload(force=True)), False, False, 0)
        head.pack_end(btns, False, False, 0)
        outer.pack_start(head, False, False, 0)
        self.tabs_row = Gtk.Box(spacing=8)
        self.tabs_row.set_no_show_all(True)
        outer.pack_start(self.tabs_row, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.pack_start(self.body, False, False, 0)
        self.widget.connect("map", lambda *_: self.loaded or self.reload())
        self.stick_pick = ""
        holds.HEALTH_HOOKS.append(lambda: self.loaded and self.reload() and False)
        GLib.timeout_add_seconds(3, self._watch)
        self._sig = ""
        GLib.timeout_add_seconds(20, lambda: (self.reload(), False)[1])     # the sidebar count without opening it
        # the daily watch: it often sits in the tray for days - counted on the wall clock (a timer's day stops
        # while a laptop sleeps), looked at every 10 minutes
        self._read_at = 0.0
        GLib.timeout_add_seconds(600, self._daily)
        self._test_ui = None
        drive_tools.TEST_HOOKS.append(self._test_hook)

    # ------------------------------------------------------------ the section's hooks
    def _section_show_tab(self, tab):
        self.tab = tab
        self.draw()

    def go(self, tab: str, drive: str = ""):
        if drive:
            self.pick = drive
        if self.goto:
            self.goto("drives", tab)
        else:
            self._section_show_tab(tab)

    def show_stick(self):
        self.tab = "stick"
        sec = getattr(self, "section", None)
        if sec is not None:
            for b in sec.chip.values():
                b.get_style_context().remove_class("chip-on")
        self.draw()

    # ------------------------------------------------------------ reading
    def _signature(self) -> str:
        try:
            with open("/proc/partitions") as f:
                return f.read()
        except OSError:
            return ""

    def _watch(self) -> bool:
        """A stick plugged in / pulled: read again (every 3 s, only while shown)."""
        if self.widget.get_mapped() and not self.loading:
            sig = self._signature()
            if self._sig and sig != self._sig:
                self.reload()
            self._sig = sig
        return True

    def _test_hook(self, path: str, done: bool):
        """A self-test moved on (its % on the Health card, no new layout) or ended (read again: the result)."""
        if done:
            self._test_ui = None
            self.reload()
            return
        ui = self._test_ui
        if ui is None or ui[0] != path or not ui[1].get_mapped():
            if self.widget.get_mapped() and self.tab == "health" and self.pick == path and ui is None:
                self.draw()                       # just started: the card shows the running test
            return
        pct = (drive_tools.TESTS.get(path) or {}).get("pct")
        if isinstance(pct, int):
            ui[1].set_text(tr("The drive is testing itself… {0}% done").format(pct))
            ui[2].set_fraction(pct / 100)

    def _daily(self) -> bool:
        if time.time() - self._read_at > 24 * 3600 and settings.get("drive_watch", True) is not False:
            self.reload()
        return True

    def reload(self, force: bool = False):
        if self.loading:
            self._again = True                   # something changed meanwhile: once more after this one
            return False
        self.loading, self._again = True, False

        def work():
            try:
                read()
            except Exception as e:     # noqa: BLE001 - else "Looking at the drives…" would stay for good
                import traceback
                traceback.print_exc()
                GLib.idle_add(self._read_failed, str(e))

        def read():
            disks = holds.read_disks()
            holds.read_health(disks)
            hist = drive_checks.record(disks)
            probs = drive_checks.find(disks, hist)
            links = {d.path: holds.link_speed(d) for d in disks}
            state = read_settings(disks)
            state["tests"] = {d.path: drive_tools.test_status(d.path) for d in disks
                              if d.kind not in ("usb", "sd") and (d.health or {}).get("ok") is not None}
            self._read_at = time.time()
            if state.get("watch") and not os.environ.get("PLUNDERGEAR_SHOT") \
                    and not os.environ.get("PLUNDERGEAR_SELFTEST"):
                for text, args in drive_checks.watch_news(disks):
                    _tell(tr(text).format(*args))
            GLib.idle_add(self._loaded, disks, hist, probs, links, state)
        threading.Thread(target=work, daemon=True).start()
        return False

    def _read_failed(self, _why) -> bool:
        self.loading = False
        if not self.loaded:
            for c in self.body.get_children():
                self.body.remove(c)
            self.body.pack_start(_label("The drives couldn't be read - press Check again.", "card-value-sm", wrap=True),
                                 False, False, 0)
            self.body.show_all()
        return False

    def _loaded(self, disks, hist, probs, links, state):
        self.loading = False
        if self._again:
            GLib.idle_add(self.reload)
        self.loaded = True
        self.disks, self.hist, self.problems, self.links, self.state = disks, hist, probs, links, state
        self._sig = self._signature()
        if not self.pick or self.pick not in {d.path for d in disks}:
            self.pick = next((d.path for d in disks if d.kind not in ("usb", "sd")), disks[0].path if disks else "")
        for path, (st, _pct) in (state.get("tests") or {}).items():
            if st == "inprogress" and path not in drive_tools.TESTS:   # started earlier (before a restart, elsewhere)
                d = next((x for x in disks if x.path == path), None)
                drive_tools.follow_test(path, (d.model if d else "") or path)
        if self.on_count:
            self.on_count(len(probs))
        if self.widget.get_mapped():
            adj = self.widget.get_vadjustment().get_value()
            self.draw()
            GLib.idle_add(lambda: (self.widget.get_vadjustment().set_value(adj), False)[1])
        return False

    def draw(self):
        self._test_ui = None
        for c in self.body.get_children():
            self.body.remove(c)
        if not self.loaded:
            sp = Gtk.Spinner()
            sp.start()
            self.body.pack_start(sp, False, False, 20)
            self.body.pack_start(_label("Looking at the drives…", "card-note", xalign=0.5), False, False, 0)
        else:
            getattr(self, "_" + self.tab, self._overview)()
        self.body.show_all()

    def _parent(self):
        return self.widget.get_toplevel()

    def tool(self, key: str, disk=None, args=None):
        if key == "diskservice":                 # nothing to ask: one step, the page reads again after it
            self._set({"do": "diskservice"}, "Disk service")
            return
        drive_tools.open_tool(key, self._parent(), self, disk, args)

    # ------------------------------------------------------------ Overview
    def _overview(self):
        b = self.body
        fix = [p for p in self.problems if p.level == drive_checks.FIX]
        look = [p for p in self.problems if p.level != drive_checks.FIX]
        hero = _card("hero", *(("warn-hero",) if self.problems else ()), vertical=False, spacing=18)
        hero.pack_start(_icon("dialog-warning-symbolic" if self.problems else "emblem-ok-symbolic", 44,
                              "warn" if self.problems else "card-icon"), False, False, 0)
        tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        n = len(self.problems)
        tt.pack_start(_label(tr("{0} things need you").format(n) if n > 1 else "One thing needs you" if n else
                             "Every drive is fine", "hero-title", wrap=True), False, False, 0)
        bits = []
        if fix:
            bits.append(tr("{0} to fix").format(len(fix)))
        if look:
            bits.append(tr("{0} worth a look").format(len(look)))
        bits.append(tr("{0} drives").format(len(self.disks)))
        tt.pack_start(_label("  ·  ".join(bits), "card-note", wrap=True), False, False, 0)
        hero.pack_start(tt, True, True, 0)
        b.pack_start(hero, False, False, 0)
        for grp, rows in (("TO FIX", fix), ("WORTH A LOOK", look)):
            if not rows:
                continue
            b.pack_start(_head(grp), False, False, 0)
            for p in rows:
                b.pack_start(self._problem_row(p), False, False, 0)
        b.pack_start(_head("DRIVES"), False, False, 0)
        grid = Cols(2, spacing=12)
        for d in self.disks:
            grid.add_cell(self._tile(d))
        b.pack_start(grid, False, False, 0)
        st = self.state
        guard = _card("check-row", vertical=False, spacing=14)
        guard.pack_start(_icon("security-high-symbolic", 26), False, False, 0)
        gt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        gt.pack_start(_label("Automatic care", "card-value-sm"), False, False, 0)
        marks = [("✓ " if st.get("trim") else "✗ ") + tr("Weekly SSD care"),
                 ("✓ " if st.get("watch") else "✗ ") + tr("Tells you when a drive starts to wear")]
        if st.get("has_btrfs"):
            marks.insert(1, ("✓ " if st.get("scrub") else "✗ ") + tr("Monthly Btrfs check"))
        gt.pack_start(_label("     ".join(marks), "card-note", wrap=True), False, False, 0)
        guard.pack_start(gt, True, True, 0)
        guard.pack_end(_button("Settings", cb=lambda: self.go("auto")), False, False, 0)
        b.pack_start(guard, False, False, 0)

    def _problem_row(self, p):
        row = _card("check-row", vertical=False, spacing=14)
        hot = p.level == drive_checks.FIX
        row.pack_start(_icon("dialog-error-symbolic" if hot else "dialog-information-symbolic", 26,
                             "dd-hot" if hot else "warn"), False, False, 0)
        txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        line = Wrap(10)
        line.add_item(_label(p.title, "card-value-sm", wrap=True))
        if p.drive:
            line.add_item(_tag(p.drive.upper()))
        txt.pack_start(line, False, False, 0)
        txt.pack_start(_label(p.why, "card-note", wrap=True), False, False, 0)
        row.pack_start(txt, True, True, 0)
        disk = next((d for d in self.disks if about(p, d)), None)
        row.pack_end(_button(p.action, "accent" if hot else "chip", cb=lambda: self.tool(p.tool, disk, p.args)), False, False, 0)
        return row

    def _tile(self, d):
        lvl, say, line = verdict(d, self.problems)
        c = _card("check-row", spacing=10)
        top = Gtk.Box(spacing=12)
        top.pack_start(_icon(drive_icon(d), 30), False, False, 0)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        names.pack_start(_label(d.model or d.path, "card-value-sm", wrap=True), False, False, 0)
        names.pack_start(_label(f"{holds.human(d.size)} · {tr(drive_tools.kind_name(d))}" +
                                (" · " + tr("system") if d.system else ""), "card-note", wrap=True), False, False, 0)
        top.pack_start(names, True, True, 0)
        t = _tag(say, lvl if lvl != "bad" else "warn")
        t.set_valign(Gtk.Align.START)
        top.pack_end(t, False, False, 0)
        c.pack_start(top, False, False, 0)
        c.pack_start(_label(line, "warn-text" if lvl in ("warn", "bad") else "card-note", wrap=True), False, False, 0)
        used = sum(p.used or 0 for p in d.parts + ([d.whole_fs] if d.whole_fs else []))
        cap = sum(p.size for p in d.parts + ([d.whole_fs] if d.whole_fs else []) if p.used is not None)
        if cap:
            bar = Gtk.LevelBar()
            bar.set_value(min(1.0, used / cap))
            bar.get_style_context().add_class("used-bar")
            if used / cap > 0.9:
                bar.get_style_context().add_class("used-bar-full")
            c.pack_start(bar, False, False, 0)
        h = d.health or {}
        facts = []
        if cap:
            facts.append(tr("{0} free").format(holds.human(cap - used)))
        if h.get("temp") is not None:
            facts.append(f"{h['temp']} °C")
        if h.get("hours") is not None:
            facts.append(tr("{0} hours on").format(f"{int(h['hours']):,}"))
        if facts:
            c.pack_start(_label("  ·  ".join(facts), "card-note"), False, False, 0)
        row = Gtk.Box(spacing=8)
        for text, tab in (("Health", "health"), ("Partitions", "drives"), ("Tools", "tools")):
            row.pack_start(_button(text, cb=lambda t=tab, k=d.path: self.go(t, k)), False, False, 0)
        c.pack_start(row, False, False, 0)
        return c

    # ------------------------------------------------------------ Health
    def _health(self):
        b = self.body
        if not self.disks:
            b.pack_start(_label("No drives found.", "card-value-sm"), False, False, 0)
            return
        pick = Gtk.FlowBox()                    # many drives: the tiles wrap onto more lines (user 12-17)
        pick.set_selection_mode(Gtk.SelectionMode.NONE)
        pick.set_homogeneous(True)
        pick.set_min_children_per_line(1)
        pick.set_max_children_per_line(4)
        pick.set_row_spacing(8)
        pick.set_column_spacing(8)
        for d in self.disks:
            lvl, _say, _line = verdict(d, self.problems)
            btn = Gtk.Button()
            btn.get_style_context().add_class("tool-pick")
            if d.path == self.pick:
                btn.get_style_context().add_class("tool-pick-on")
            r = Gtk.Box(spacing=10)
            dot = _label("●", {"ok": "stat-ok-dot", "warn": "warn-text", "bad": "dd-hot"}.get(lvl, "card-note"))
            if lvl == "ok":
                dot.get_style_context().add_class("card-icon")
            r.pack_start(dot, False, False, 0)
            tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            tt.pack_start(_label(d.model or d.path, "card-value-sm", ellipsize=True), False, False, 0)
            tt.pack_start(_label(f"{holds.human(d.size)} · {tr(drive_tools.kind_name(d))}", "card-note", ellipsize=True), False, False, 0)
            r.pack_start(tt, True, True, 0)
            btn.add(r)
            btn.connect("clicked", lambda _b, k=d.path: self.go("health", k))
            pick.add(btn)
        b.pack_start(pick, False, False, 0)
        d = next((x for x in self.disks if x.path == self.pick), self.disks[0])
        lvl, say, line = verdict(d, self.problems)
        hero = _card("hero", *(("warn-hero",) if lvl in ("warn", "bad") else ()), vertical=False, spacing=16)
        hero.pack_start(_icon("emblem-ok-symbolic" if lvl == "ok" else "dialog-warning-symbolic", 40,
                              "card-icon" if lvl == "ok" else "warn"), False, False, 0)
        tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tt.pack_start(_label(d.model or d.path, "hero-title", wrap=True), False, False, 0)
        tt.pack_start(_label(f"{line}  ·  {holds.human(d.size)} {tr(drive_tools.kind_name(d))}  ·  {d.path}", "card-note", wrap=True),
                      False, False, 0)
        hero.pack_start(tt, True, True, 0)
        tg = _tag(say, lvl if lvl != "bad" else "warn")
        tg.set_valign(Gtk.Align.CENTER)
        hero.pack_end(tg, False, False, 0)
        b.pack_start(hero, False, False, 0)
        cells = self._cells(d)
        if cells:
            grid = Cols(4, spacing=10)
            for cap, val, lv, *why in cells:
                cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                cell.get_style_context().add_class("stat-cell")
                cell.get_style_context().add_class("stat-" + lv)
                cell.pack_start(theme.stat_caption(_label(tr(cap).upper(), "card-title stat-cap")), True, True, 0)
                cell.pack_start(_label(val, "stat-val" + (" stat-val-long" if len(val) > 12 else "")), False, False, 0)
                grid.add_cell(cell)
            b.pack_start(grid, False, False, 0)
            # what a tile's number means: one slim line under the tiles (user 12-17: inside, it made the row tall)
            for cap, val, lv, *why in cells:
                if why and why[0]:
                    row = Gtk.Box(spacing=10)
                    row.get_style_context().add_class("stat-hint")
                    row.pack_start(_icon("dialog-information-symbolic", 16, "warn" if lv == "warn" else "card-icon"),
                                   False, False, 0)
                    row.pack_start(_label(f"{tr(cap)}: {val} – {tr(why[0])}", "card-note", wrap=True), True, True, 0)
                    b.pack_start(row, False, False, 0)
        else:
            b.pack_start(_label(NO_SMART if not (d.health or {}).get("lost") else LOST, "card-note", wrap=True),
                         False, False, 0)
        for p in self.problems:
            if about(p, d):
                b.pack_start(self._problem_row(p), False, False, 0)
        two = Cols(2, spacing=12)
        tr_card = self._trend_card(d)
        two.add_cell(tr_card)
        st = _card(spacing=8)
        st.pack_start(_label("SMART SELF-TEST", "card-title"), False, False, 0)
        if (d.health or {}).get("lost"):
            st.pack_start(_label("It can be started once the disk service sees the drive again.", "card-note", wrap=True),
                          False, False, 0)
        elif d.kind in ("usb", "sd") or (d.health or {}).get("ok") is None:
            st.pack_start(_label("This drive can't test itself.", "card-note", wrap=True), False, False, 0)
        else:
            st.pack_start(_label("The drive checks itself. You can keep using the computer.", "card-note", wrap=True), False, False, 0)
            run = drive_tools.TESTS.get(d.path)
            if run is not None:                  # going on in the drive (its window may be closed): how far
                pct = run.get("pct")
                lbl = _label(tr("The drive is testing itself… {0}% done").format(pct) if isinstance(pct, int)
                             else "The drive is testing itself…", "card-value", wrap=True)
                bar = Gtk.ProgressBar()
                bar.get_style_context().add_class("queue-progress")
                bar.set_fraction((pct or 0) / 100)
                st.pack_start(lbl, False, False, 0)
                st.pack_start(bar, False, False, 0)
                self._test_ui = (d.path, lbl, bar)
            else:
                said = (self.state.get("tests") or {}).get(d.path, ("", None))[0]
                last = drive_tools.test_text(said)
                if last:
                    st.pack_start(_label(last, "card-value" + (" warn" if drive_tools.test_kind(said) == "failed" else ""),
                                         wrap=True),
                                  False, False, 0)
                tb = _button("Start a test…", "accent", cb=lambda: self.tool("selftest", d))
                tb.set_halign(Gtk.Align.START)
                st.pack_start(tb, False, False, 0)
        two.add_cell(st)
        b.pack_start(two, False, False, 0)
        ln = self.links.get(d.path) or {}
        if ln:
            cn = _card("check-row", vertical=False, spacing=14)
            cn.pack_start(_icon("network-wired-symbolic", 24, "warn" if ln.get("slow") else "card-icon"), False, False, 0)
            ct = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            ct.pack_start(_label("CONNECTION", "card-title"), False, False, 0)
            if ln.get("slow"):
                text = tr("{0} - it could do {1}. The slot or port is slower: another one may be up to twice as fast.").format(
                    ln["now"], ln["best"])
            else:
                text = tr("{0} - full speed.").format(ln["now"])
            ct.pack_start(_label(text, "card-note", wrap=True), False, False, 0)
            cn.pack_start(ct, True, True, 0)
            b.pack_start(cn, False, False, 0)
        more = Wrap(8)
        more.add_item(_label("For this drive:", "card-note"))
        for key2 in ("sectors", "rescue", "clone", "image", "erase"):
            more.add_item(_button(tr(drive_tools.TOOLS[key2][1]) + "…", cb=lambda k=key2: self.tool(k, d)))
        more.add_item(_button("Every tool →", cb=lambda: self.go("tools")))
        b.pack_start(more, False, False, 0)

    def _trend_card(self, d):
        """The last 30 (or all 120 kept) days of one counter; chips pick which one."""
        card = _card(spacing=8)
        have = [x for x in TRENDS if len(drive_checks.series(self.hist, d, x[0], 120)) >= 2]
        if not have:
            card.pack_start(_label("LAST 30 DAYS", "card-title"), False, False, 0)
            card.pack_start(_label("PlunderGear writes the counters down once a day - the line shows up from "
                                   "tomorrow.", "card-note", wrap=True), False, False, 0)
            return card
        st = {"key": self.trend if self.trend in [x[0] for x in have] else self._trend_key(d)[0], "days": self.trend_days}
        if st["key"] not in [x[0] for x in have]:
            st["key"] = have[0][0]
        longer = any(r[0] < time.strftime("%Y-%m-%d", time.localtime(time.time() - 30 * 86400))
                     for r in self.hist.get(drive_checks.drive_id(d), []))

        def show():
            for c in card.get_children():
                c.destroy()
            key, name, unit = next(x for x in have if x[0] == st["key"])
            days = st["days"] if longer else 30
            s = drive_checks.series(self.hist, d, key, days)
            head = tr("LAST 30 DAYS · {0}") if days == 30 else tr("LAST 120 DAYS · {0}")
            card.pack_start(_label(head.format(tr(name).upper()), "card-title", wrap=True), False, False, 0)
            chips = Wrap(6)
            if len(have) > 1:
                for k, n, _u in have:
                    chips.add_item(_button(n, "chip chip-on" if k == key else "chip", cb=lambda k=k: pick("key", k)))
            if longer:
                for n_days, text in ((30, "30 days"), (120, "120 days")):
                    chips.add_item(_button(text, "chip chip-on" if n_days == days else "chip",
                                           cb=lambda n_days=n_days: pick("days", n_days)))
            if chips.items:
                card.pack_start(chips, False, False, 0)
            if len(s) < 2:
                card.pack_start(_label("Nothing written down in these days yet.", "card-note", wrap=True), False, False, 0)
            else:
                v = [x[1] for x in s]
                grown, span = v[-1] - v[0], drive_checks.span_days(s)
                if key == "temp":                    # goes up and down: what it was between, never "grew"
                    warn, hot = (50, 60) if d.kind == "hdd" else (65, 75)
                    lvl = "bad" if max(v) >= hot else "warn" if max(v) >= warn else "ok"
                    line = tr("Lowest {0} °C, highest {1} °C, on average {2} °C.").format(
                        f"{min(v):.0f}", f"{max(v):.0f}", f"{sum(v) / len(v):.0f}")
                else:                                # head parks and wear grow on a healthy drive too
                    lvl = "warn" if grown > 0 and key not in ("wear", "parks") else "ok"
                    line = (tr("Grew by {0} in {1} days.").format(f"{grown:,.0f}{unit}", span) if grown > 0 else
                            tr("No change in {0} days.").format(span))
                card.pack_start(Trend(s, unit, lvl), False, False, 0)
                card.pack_start(_label(line, "card-note", wrap=True), False, False, 0)
            card.show_all()

        def pick(what, value):
            st[what] = value
            self.trend, self.trend_days = st["key"], st["days"]       # the same on the next drive
            GLib.idle_add(lambda: show())                             # the pressed chip goes: not inside its own click
        show()
        return card

    def _trend_key(self, d):
        h = d.health or {}
        if (h.get("crc") or 0) and drive_checks.grew(self.hist, d, "crc"):
            return "crc", "Transfer errors"
        for k, n in (("pending", "Waiting sectors"), ("realloc", "Moved sectors"), ("bad", "Errors")):
            if drive_checks.grew(self.hist, d, k):
                return k, n
        if h.get("wear") is not None:
            return "wear", "Worn"
        if h.get("temp") is not None:
            return "temp", "Temperature"
        return "", ""

    def _cells(self, d) -> List[tuple]:
        hl = d.health or {}
        cells = []
        t = hl.get("temp")
        if t is not None:
            warn, hot = (50, 60) if d.kind == "hdd" else (65, 75)
            cells.append(("Temperature", f"{t} °C", "hot" if t >= hot else "warn" if t >= warn else "ok"))
        if hl.get("hours") is not None:
            hrs = int(hl["hours"])
            cells.append(("Powered on", f"{hrs:,} h ({hrs / 8766:.1f} y)" if hrs >= 8766 else f"{hrs:,} h", "plain"))
        if hl.get("wear") is not None:
            w = int(hl["wear"])
            cells.append(("Worn", f"{w}%", "hot" if w >= 90 else "warn" if w >= 70 else "ok"))
        if hl.get("spare") is not None:
            sp = int(hl["spare"])
            cells.append(("Spare left", f"{sp}%", "hot" if sp < 10 else "warn" if sp < 30 else "ok"))
        for key, cap in (("realloc", "Moved sectors"), ("pending", "Waiting sectors"), ("bad", "Errors")):
            v = hl.get(key)
            if v is not None and not (key == "bad" and "realloc" in hl):
                cells.append((cap, f"{int(v):,}", "hot" if v else "ok"))
        if hl.get("crc") is not None:
            g = drive_checks.grew(self.hist, d, "crc")
            crc = int(hl["crc"])
            # what the number means for this drive (user 12-17: "why do I get Transfer errors 1?")
            if g:
                why = tr("Grew by {0} lately - probably the cable.").format(g)
            elif crc >= 100:
                why = "Many - change the cable."
            elif crc and len(drive_checks.series(self.hist, d, "crc")) >= 2:
                why = "A one-off, not growing - nothing to do."
            elif crc:
                why = "Harmless unless it grows - only growth is a sign."
            else:
                why = ""
            cells.append(("Transfer errors (cable)", f"{crc:,}", "warn" if g or crc >= 100 else "ok" if not crc else "plain",
                          why))
        if d.kind == "hdd" and hl.get("parks") is not None:
            cells.append(("Head parks", f"{int(hl['parks']):,}", "warn" if hl["parks"] >= 300000 else "plain"))
        if hl.get("written"):
            from plundergear import drydock
            cells.append(("Written in all", drydock.human(int(hl["written"])), "plain"))
        if hl.get("cycles") is not None:
            cells.append(("Switched on", tr("{0} times").format(f"{int(hl['cycles']):,}"), "plain"))
        if hl.get("unsafe") is not None:
            cells.append(("Power cuts", f"{int(hl['unsafe']):,}", "plain"))
        ln = self.links.get(d.path) or {}
        if ln.get("now"):
            cells.append(("Connection", ln["now"], "warn" if ln.get("slow") else "ok"))
        return cells

    # ------------------------------------------------------------ Tools
    def _tools(self):
        b = self.body
        b.pack_start(_label("Pick what you want to do - each opens its own window and asks one thing at a time.",
                            "card-note", wrap=True), False, False, 0)
        for gkey, gname in drive_tools.GROUPS:
            items = [(k, v) for k, v in drive_tools.TOOLS.items() if v[3] == gkey]
            if not items:
                continue
            b.pack_start(_head(gname), False, False, 0)
            grid = Cols(3, spacing=12)
            for k, (icon, title, line, _g, tag, danger) in items:
                btn = Gtk.Button()
                btn.get_style_context().add_class("tool-tile")
                if danger:
                    btn.get_style_context().add_class("tool-tile-danger")
                c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                top = Gtk.Box(spacing=12)
                top.pack_start(_icon(icon, 30, ""), False, False, 0)
                top.pack_start(_label(title, "card-value-sm", wrap=True), True, True, 0)
                c.pack_start(top, False, False, 0)
                c.pack_start(_label(line, "card-note", wrap=True), True, True, 0)
                if tag:
                    tg = _tag(tag.upper())
                    tg.set_halign(Gtk.Align.START)
                    c.pack_end(tg, False, False, 0)
                btn.add(c)
                btn.connect("clicked", lambda _b, k=k: self.tool(k))
                grid.add_cell(btn)
            b.pack_start(grid, False, False, 0)

    # ------------------------------------------------------------ Settings
    def _auto(self):
        b = self.body
        st = self.state

        def row(title, desc, ctl):
            r = _card("check-row", vertical=False, spacing=14)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            t.pack_start(_label(title, "card-value-sm", wrap=True), False, False, 0)
            t.pack_start(_label(desc, "card-note", wrap=True), False, False, 0)
            r.pack_start(t, True, True, 0)
            ctl.set_valign(Gtk.Align.CENTER)
            r.pack_end(ctl, False, False, 0)
            b.pack_start(r, False, False, 0)

        def switch(on, plan, title):
            s = Gtk.Switch()
            s.set_active(bool(on))
            s.connect("notify::active", lambda w, _p: self._set(dict(plan, on=w.get_active()), title))
            return s

        def combo(items, cur, cb):
            c = Gtk.ComboBoxText()
            for k, text in items:
                c.append(str(k), tr(text))
            c.set_active_id(str(cur))
            c.connect("changed", lambda w: cb(w.get_active_id()))
            return c

        b.pack_start(_head("AUTOMATIC CARE"), False, False, 0)
        if any(d.kind in ("ssd", "nvme") for d in self.disks):
            row("Weekly SSD care (TRIM)", "Tells the SSDs once a week which space is free, so they stay fast.",
                switch(st.get("trim"), {"do": "power", "what": "trim"}, "Weekly SSD care"))
        if st.get("has_btrfs"):
            row("Monthly Btrfs check", "Reads the system's Btrfs drive once a month - silent damage shows up too. "
                "It runs gently in the background.", switch(st.get("scrub"), {"do": "power", "what": "scrub"}, "Monthly Btrfs check"))
        w = Gtk.Switch()
        w.set_active(bool(st.get("watch")))
        w.connect("notify::active", lambda s, _p: (settings.set("drive_watch", s.get_active()), self.reload()))
        row("Tell me when a drive starts to wear", "Writes the counters down once a day and sends a notification "
            "when one of them grows - before there is trouble.", w)
        b.pack_start(_head("POWER AND STEADINESS"), False, False, 0)
        for d in self.disks:
            if d.kind == "nvme":
                ctrl = holds.nvme_ctrl(d.name)           # nvme0n1 -> nvme0 (the controller)
                if not os.path.exists(f"/sys/class/nvme/{ctrl}/power/pm_qos_latency_tolerance_us") \
                        and not st.get("apst_off", {}).get(d.serial.strip()):
                    continue                             # no power saving to switch (VMs, some drives)
                row(tr("{0} - power saving").format(d.model),
                    "If the computer sometimes freezes and the log says \"controller is down\", switch it off for this drive.",
                    combo([("on", "On (default)"), ("off", "Off - if it freezes")], "off" if st.get("apst_off", {}).get(d.serial.strip()) else "on",
                          lambda v, d=d, ctrl=ctrl: self._set({"do": "power", "what": "apst", "serial": d.serial.strip(),
                                                               "ctrl": ctrl, "on": v == "off"}, "NVMe power saving")))
        for d in self.disks:
            if d.kind == "hdd" and d.serial:
                h = d.health or {}
                cur = st.get("apm", {}).get(d.serial.strip(), 0)
                row(tr("{0} - head parking").format(d.model),
                    (tr("{0} parks so far. Parking less often helps it last longer.").format(f"{h['parks']:,}")
                     if h.get("parks") is not None else "Parking less often helps it last longer."),
                    combo([(0, "Factory setting"), (192, "Less often (recommended)"), (254, "Never")], cur,
                          lambda v, d=d: self._set({"do": "power", "what": "apm", "serial": d.serial.strip(), "disk": d.path,
                                                    "value": int(v), "on": v != "0"}, "Head parking", ["hdparm"])))
                cur = st.get("spindown", {}).get(d.serial.strip(), 0)
                row(tr("{0} - spin down when idle").format(d.model),
                    "Quieter and uses less power. The first use after a rest waits a few seconds.",
                    combo([(0, "Never"), (120, "After 10 minutes"), (241, "After 30 minutes"), (242, "After 1 hour")], cur,
                          lambda v, d=d: self._set({"do": "power", "what": "spindown", "serial": d.serial.strip(),
                                                    "disk": d.path, "value": int(v), "on": v != "0"}, "Spin down", ["hdparm"])))
        if any(d.kind in ("hdd", "ssd") for d in self.disks):
            row("SATA link power saving off", "If the log shows \"failed command\" or \"Emask\" errors, switch this on: "
                "the link stays awake (a little more power).",
                switch(st.get("alpm"), {"do": "power", "what": "alpm"}, "SATA link power saving"))
        b.pack_start(_head("USB DRIVES"), False, False, 0)
        r = _card("check-row", vertical=False, spacing=14)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        t.pack_start(_label("Steady mode for unsteady USB cases", "card-value-sm"), False, False, 0)
        t.pack_start(_label("On for some cases." if st.get("uas") else
                            "Some USB drive cases keep resetting in their fast mode - this puts them in a slower, steady one.",
                            "card-note", wrap=True), False, False, 0)
        r.pack_start(t, True, True, 0)
        r.pack_end(_button("Open…", cb=lambda: self.tool("uas")), False, False, 0)
        b.pack_start(r, False, False, 0)

    def _set(self, plan: dict, title: str, parts=()):
        need = [p for p in parts if not shutil.which(p)]
        job = run_root(self, plan, title, need)

        def over() -> bool:                      # read again when it is done - or not (a switch goes back then)
            if job.state in ("waiting", "running"):
                return True
            self.reload()
            return False
        GLib.timeout_add(500, over)

    # ------------------------------------------------------------ Boot stick
    def _stick(self):
        b = self.body
        top = Gtk.Box(spacing=10)
        top.pack_start(_button("← Back", cb=lambda: self.go("overview")), False, False, 0)
        b.pack_start(top, False, False, 0)
        hero = _card("hero", vertical=False, spacing=16)
        hero.pack_start(_icon("drive-removable-media-symbolic", 44), False, False, 0)
        tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tt.pack_start(_label("Boot stick", "hero-title"), False, False, 0)
        tt.pack_start(_label("A USB stick that starts a computer from an ISO picture - to install a system or to "
                             "rescue one.", "card-note", wrap=True), False, False, 0)
        hero.pack_start(tt, True, True, 0)
        hero.pack_end(_button("Refresh", cb=lambda: self.reload(force=True)), False, False, 0)
        b.pack_start(hero, False, False, 0)
        sticks = [d for d in self.disks if d.stick and not d.system]
        if not sticks:
            e = _card("check-row", spacing=10)
            im = _icon("drive-removable-media-symbolic", 56, "card-note")
            im.set_halign(Gtk.Align.CENTER)
            e.pack_start(im, False, False, 6)
            e.pack_start(_label("No USB stick plugged in", "hero-title", xalign=0.5), False, False, 0)
            e.pack_start(_label("Plug one in - it shows up here by itself in a few seconds, or press Refresh.",
                                "card-note", wrap=True, xalign=0.5), False, False, 0)
            r = _button("Refresh", "accent", cb=lambda: self.reload(force=True))
            r.set_halign(Gtk.Align.CENTER)
            e.pack_start(r, False, False, 6)
            b.pack_start(e, False, False, 0)
            return
        if self.stick_pick not in {d.path for d in sticks}:
            self.stick_pick = sticks[0].path if len(sticks) == 1 else ""
        b.pack_start(_label("1.  " + tr("PICK THE STICK"), "tool-step"), False, False, 0)
        for d in sticks:
            on = d.path == self.stick_pick
            btn = Gtk.Button()
            btn.get_style_context().add_class("tool-pick")
            if on:
                btn.get_style_context().add_class("tool-pick-on")
            r = Gtk.Box(spacing=14)
            r.pack_start(_icon("drive-removable-media-symbolic", 30), False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(f"{d.model or d.path} · {holds.human(d.size)}", "card-value-sm", wrap=True), False, False, 0)
            parts = d.parts + ([d.whole_fs] if d.whole_fs else [])
            what = tr("empty") if not parts else "  ·  ".join(
                (p.shown_label or p.shown_fs or "?") for p in parts[:3])
            t.pack_start(_label(f"{d.path} · {what}", "card-note", wrap=True), False, False, 0)
            r.pack_start(t, True, True, 0)
            if on:
                r.pack_end(_icon("object-select-symbolic", 22), False, False, 0)
            btn.add(r)
            btn.connect("clicked", lambda _b, k=d.path: (setattr(self, "stick_pick", k), self.draw()))
            b.pack_start(btn, False, False, 0)
        go = Gtk.Box(spacing=12)
        mk = _button("Pick the ISO and make it…", "accent hero-action", cb=self._make_stick, sensitive=bool(self.stick_pick))
        go.pack_start(mk, False, False, 0)
        go.pack_start(_label("Everything on the stick is erased." if self.stick_pick else "Pick a stick first.", "warn-text",
                             wrap=True), True, True, 0)
        b.pack_start(go, False, False, 0)

    def _make_stick(self):
        hp = self.holds_page
        if hp is None:
            return
        d = next((x for x in hp.disks if x.path == self.stick_pick), None)
        if d is None:
            hp.reload()
            d = next((x for x in self.disks if x.path == self.stick_pick), None)
        if d is None:
            return
        before = len(hp.plan.ops)
        hp._boot_stick(d)
        if len(hp.plan.ops) > before:
            hp._apply(ask=True)


def _tell(body: str):
    """A drive's counter grew: a desktop notification (translated already)."""
    try:
        subprocess.Popen(["notify-send", "-a", "PlunderGear", "-i", "drive-harddisk", "-u", "critical", "--",
                          tr("A drive needs a look"), body],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def run_root(page, plan: dict, title: str, parts=()):
    """A drives_root.py job in the queue (Settings' switches); the tool windows follow theirs themselves."""
    import json
    from plundergear.cargo_index import Entry, SourceRef
    from plundergear.installer import Job
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    n = getattr(run_root, "_n", 0) + 1
    run_root._n = n
    path = os.path.join(run, f"plundergear-drives-{os.getpid()}-9{n}.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(dict(plan, gid=os.getgid()), f)
    job = Job("drives", Entry(key=f"drives:{plan.get('do')}", name=tr(title), icon_name="drive-harddisk"),
              SourceRef("pacman", "drives"))
    job.target = path
    job.parts = list(parts)
    job.result = ""
    page.cargo.installer.add(job)
    return job


def _enabled(unit: str) -> bool:
    try:
        return subprocess.run(["systemctl", "is-enabled", unit], capture_output=True, text=True,
                              timeout=5).stdout.strip() in ("enabled", "enabled-runtime", "static")
    except (OSError, subprocess.SubprocessError):
        return False


def read_settings(disks) -> Dict:
    import glob
    import re
    st = {"trim": _enabled("fstrim.timer"), "scrub": _enabled("btrfs-scrub@-.timer"),
          "watch": settings.get("drive_watch", True) is not False,
          "alpm": os.path.exists("/etc/udev/rules.d/60-plundergear-sata-power.rules"),
          "uas": os.path.exists("/etc/modprobe.d/plundergear-uas.conf"),
          "has_btrfs": any(p.fstype == "btrfs" and p.system for d in disks for p in d.parts),
          "apm": {}, "spindown": {}, "apst_off": {}}
    for f in glob.glob("/etc/udev/rules.d/61-plundergear-hdd-*.rules"):
        m = re.search(r"61-plundergear-hdd-(apm|spindown)-(.+)\.rules$", f)
        try:
            v = re.search(r"hdparm -[BS] (\d+)", open(f).read())
        except OSError:
            v = None
        if m and v:
            st[m.group(1)][m.group(2)] = int(v.group(1))
    for f in glob.glob("/etc/udev/rules.d/61-plundergear-nvme-power-*.rules"):
        st["apst_off"][f.rsplit("-power-", 1)[1][:-6]] = True
    return st
