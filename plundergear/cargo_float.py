# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Programs, picked together and installed together (user 12-15).

  Mark       the round button in a program card's corner: + (pick it), a tick (picked), a ring (installing),
             a dim clock (waiting in line). The card itself still opens the program's page.
  PickTray   a floating, rounded bar while something is picked: the picks' icons, "3 programs picked", Clear and
             one big "Install 3" - its icons open the list, each pick can be taken out there.
  JobCard    what is being done now, under every page (it replaced the full-width bar): the program's icon inside a
             ring that fills, the step, "2 of 5", a progress bar (the whole run's, user's friend 12-16: the ring
             alone was too little), the line's icons (done ticked, waiting dim), Details and Stop.

Drawing is cairo on small areas only (no per-frame work: a ring is redrawn when its job reports a step)."""

import math
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from plundergear import theme  # noqa: E402

PICK, PICKED, WAIT, RUN, DONE, FAIL = "pick", "picked", "wait", "run", "done", "fail"
GO_CSS, CLEAR_CSS = ("accent", "pick-go"), ("chip", "pick-clear")


def _rgb(name: str):
    c = theme.P[name]
    return tuple(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _ring(cr, cx, cy, r, frac: Optional[float], width: float, pulse: float = 0.0):
    """A track and its filled part (frac None: a short arc that moves with pulse)."""
    ar, ag, ab = _rgb("accent")
    cr.set_line_width(width)
    cr.set_line_cap(1)
    cr.set_source_rgba(ar, ag, ab, 0.18)
    cr.arc(cx, cy, r, 0, 2 * math.pi)
    cr.stroke()
    cr.set_source_rgb(ar, ag, ab)
    if frac is None:
        start = -math.pi / 2 + pulse * 2 * math.pi
        cr.arc(cx, cy, r, start, start + math.pi * 0.6)
    elif frac > 0:
        cr.arc(cx, cy, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * min(1.0, frac))
    cr.stroke()


def _tick(cr, cx, cy, s, rgb):
    cr.set_source_rgb(*rgb)
    cr.set_line_width(max(2.0, s * 0.16))
    cr.set_line_cap(1)
    cr.set_line_join(1)
    cr.move_to(cx - s * 0.30, cy + s * 0.02)
    cr.line_to(cx - s * 0.08, cy + s * 0.24)
    cr.line_to(cx + s * 0.32, cy - s * 0.22)
    cr.stroke()


def _cross(cr, cx, cy, s, rgb):
    cr.set_source_rgb(*rgb)
    cr.set_line_width(max(2.0, s * 0.15))
    cr.set_line_cap(1)
    for dx in (1, -1):
        cr.move_to(cx - s * 0.22 * dx, cy - s * 0.22)
        cr.line_to(cx + s * 0.22 * dx, cy + s * 0.22)
    cr.stroke()


class Mark(Gtk.DrawingArea):
    """The card corner's round mark (28 px)."""
    SIZE = 28

    def __init__(self, state: str = PICK, frac: Optional[float] = 0.0, size: int = 28):
        super().__init__()
        self.state, self.frac, self.pulse = state, frac, 0.0
        self.SIZE = size
        self.set_size_request(size, size)
        self.connect("draw", self._draw)

    def set_state(self, state: str, frac: Optional[float] = 0.0):
        if (state, frac) == (self.state, self.frac):
            return
        if frac is None:
            self.pulse = (self.pulse + 0.08) % 1.0
        self.state, self.frac = state, frac
        self.queue_draw()

    def _draw(self, _w, cr):
        s = self.SIZE
        c = s / 2
        ar, ag, ab = _rgb("accent")
        if self.state == PICKED:
            cr.set_source_rgb(ar, ag, ab)
            cr.arc(c, c, c - 1, 0, 2 * math.pi)
            cr.fill()
            _tick(cr, c, c, s * 0.62, _rgb("on_accent"))
        elif self.state == RUN:
            _ring(cr, c, c, c - 2, self.frac, 2.5, self.pulse)
        elif self.state == WAIT:
            fr, fg, fb = _rgb("fg_dim")
            cr.set_source_rgba(fr, fg, fb, 0.9)
            cr.set_line_width(2)
            cr.set_dash([2.5, 3.0])
            cr.arc(c, c, c - 2, 0, 2 * math.pi)
            cr.stroke()
            cr.set_dash([])
            cr.move_to(c, c - s * 0.18)          # a small clock's hands
            cr.line_to(c, c)
            cr.line_to(c + s * 0.14, c + s * 0.07)
            cr.stroke()
        else:                                    # PICK: an empty circle with a +
            cr.set_source_rgba(ar, ag, ab, 0.12)
            cr.arc(c, c, c - 1.5, 0, 2 * math.pi)
            cr.fill_preserve()
            cr.set_source_rgba(ar, ag, ab, 0.70)
            cr.set_line_width(1.6)
            cr.stroke()
            cr.set_line_width(2.2)
            cr.set_line_cap(1)
            cr.move_to(c - 5.5, c)
            cr.line_to(c + 5.5, c)
            cr.move_to(c, c - 5.5)
            cr.line_to(c, c + 5.5)
            cr.stroke()
        return False


class SelDot(Gtk.DrawingArea):
    """A source card's choice mark: an empty ring, or filled with a tick when it is the one used."""

    def __init__(self, size: int = 22):
        super().__init__()
        self.size, self.on = size, False
        self.set_size_request(size, size)
        self.connect("draw", self._draw)

    def set_on(self, on: bool):
        if on != self.on:
            self.on = on
            self.queue_draw()

    def _draw(self, _w, cr):
        c = self.size / 2
        ar, ag, ab = _rgb("accent")
        if self.on:
            cr.set_source_rgb(ar, ag, ab)
            cr.arc(c, c, c - 1, 0, 2 * math.pi)
            cr.fill()
            _tick(cr, c, c, self.size * 0.6, _rgb("on_accent"))
        else:
            fr, fg, fb = _rgb("fg_dim")
            cr.set_source_rgba(fr, fg, fb, 0.55)
            cr.set_line_width(1.6)
            cr.arc(c, c, c - 1.5, 0, 2 * math.pi)
            cr.stroke()
        return False


class RingIcon(Gtk.Overlay):
    """A program's icon inside a ring: filling while it runs, a tick / cross badge when it is over."""

    def __init__(self, icon: Gtk.Widget, size: int):
        super().__init__()
        self.size, self.state, self.frac, self.pulse = size, RUN, 0.0, 0.0
        self.area = Gtk.DrawingArea()
        self.area.set_size_request(size, size)
        self.area.connect("draw", self._draw)
        self.add(self.area)
        icon.set_halign(Gtk.Align.CENTER)
        icon.set_valign(Gtk.Align.CENTER)
        self.add_overlay(icon)
        self.set_overlay_pass_through(icon, True)
        self.badge = Gtk.DrawingArea()
        self.badge.set_size_request(size, size)
        self.badge.connect("draw", self._draw_badge)
        self.add_overlay(self.badge)
        self.set_overlay_pass_through(self.badge, True)

    def set(self, state: str, frac: Optional[float] = None):
        if frac is None and state == RUN:
            self.pulse = (self.pulse + 0.06) % 1.0
        self.state, self.frac = state, frac
        self.area.queue_draw()
        self.badge.queue_draw()

    def _draw(self, _w, cr):
        c = self.size / 2
        if self.state == RUN:
            _ring(cr, c, c, c - 2.5, self.frac, 3.5, self.pulse)
        elif self.state in (DONE, FAIL):
            col = _rgb("accent" if self.state == DONE else "danger")
            cr.set_source_rgba(*col, 0.85)
            cr.set_line_width(3.5)
            cr.arc(c, c, c - 2.5, 0, 2 * math.pi)
            cr.stroke()
        elif self.state == WAIT:
            fr, fg, fb = _rgb("fg_dim")
            cr.set_source_rgba(fr, fg, fb, 0.35)
            cr.set_line_width(2)
            cr.arc(c, c, c - 2, 0, 2 * math.pi)
            cr.stroke()
        return False

    def _draw_badge(self, _w, cr):
        if self.state not in (DONE, FAIL):
            return False
        r = max(7.0, self.size * 0.2)
        cx = cy = self.size - r
        col = _rgb("accent" if self.state == DONE else "danger")
        cr.set_source_rgb(*_rgb("bg_raised"))
        cr.arc(cx, cy, r + 2, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgb(*col)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.fill()
        (_tick if self.state == DONE else _cross)(cr, cx, cy, r * 2 * 0.72, _rgb("on_accent"))
        return False


def _label(text: str, css: str = "", ellipsize: bool = False) -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=0)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_width_chars(1)
        lbl.set_hexpand(True)
    return lbl


def _chip(text: str, cb: Callable, css=("chip",)) -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in css:
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.connect("clicked", lambda *_a: cb())
    return b


def icon_stack(icons: list, overlap: int) -> Gtk.Widget:
    """Icons in round holders, each a little over the one before (a Gtk.Fixed: a negative margin makes GTK warn)."""
    fixed = Gtk.Fixed()
    x = 0
    for img in icons:
        holder = Gtk.Box()
        holder.get_style_context().add_class("pick-icon")
        holder.add(img)
        holder.show_all()
        fixed.put(holder, x, 0)
        x += holder.get_preferred_width()[1] - overlap
    fixed.set_valign(Gtk.Align.CENTER)
    return fixed


class PickTray:
    """The floating bar of the picked programs. page: the CargoPage (picks, icon maker, install / clear)."""
    MAX_ICONS = 5

    def __init__(self, page, remove: bool = False):
        """remove: the Installed list's bar - programs selected to remove together (user 12-15)."""
        self.page = page
        self.remove = remove
        self.widget = Gtk.Revealer()
        self.widget.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.widget.set_transition_duration(180)
        self.widget.set_halign(Gtk.Align.CENTER)
        self.widget.set_margin_start(24)
        self.widget.set_margin_end(24)
        from plundergear import reflow
        # a small window: the buttons go under the picks (user 12-15: every window size)
        card = reflow.Flex(spacing=14, folded_spacing=8, whole=True)     # folds before "3 programs picked" is cut
        # the look (padding, border) on a box around it: Flex measures its children only, a padding of its own
        # would be left out of its width and it folded in a window with room to spare
        frame = Gtk.Box()
        frame.get_style_context().add_class("pick-tray")
        if remove:
            frame.get_style_context().add_class("rm-tray")
        frame.pack_start(card, True, True, 0)
        self.card, self.frame = card, frame
        left = Gtk.Box(spacing=12)
        right = reflow.Flex(spacing=8, folded_spacing=6)      # very narrow: the two buttons under each other
        self.icons_btn = Gtk.Button()
        self.icons_btn.get_style_context().add_class("pick-icons")
        self.icons_btn.set_tooltip_text("See what is picked")
        self.icons_btn.connect("clicked", lambda *_a: self._list())
        self.icons_box = Gtk.Box(spacing=0)
        self.icons_btn.add(self.icons_box)
        left.pack_start(self.icons_btn, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        self.count = _label("", "pick-count")
        self.count.set_ellipsize(Pango.EllipsizeMode.END)
        self.note = _label("", "pick-note")
        self.note.set_ellipsize(Pango.EllipsizeMode.END)
        self.note.set_max_width_chars(24)
        texts.pack_start(self.count, False, False, 0)
        texts.pack_start(self.note, False, False, 0)
        left.pack_start(texts, True, True, 0)
        card.pack_start(left, True, True, 0)
        right.pack_start(_chip("Clear selection", page.clear_rm if remove else page.clear_picks, CLEAR_CSS),
                         True, True, 0)
        self.go = (_chip("Remove", page.remove_selected, ("danger", "pick-go")) if remove else
                   _chip("Install", page.install_picks, GO_CSS))
        right.pack_start(self.go, True, True, 0)
        card.pack_end(right, False, False, 0)
        self.widget.add(frame)
        self._width, self._fit_idle = 0, 0
        self._key = None

    def fit(self, width: int):
        """The Programs area is this wide: centred when the bar fits, else the whole width (and folded)."""
        self._width = width
        if self._fit_idle:
            return
        self._fit_idle = GLib.idle_add(self._fit_now)        # never inside the size allocation itself

    def _fit_now(self):
        self._fit_idle = 0
        width = self._width
        if width <= 1:
            return False
        ctx = self.frame.get_style_context()
        was = ctx.has_class("wide")
        ctx.remove_class("wide")
        _m, nat = self.frame.get_preferred_width()
        if was:
            ctx.add_class("wide")
        want = Gtk.Align.FILL if nat + 48 > width else Gtk.Align.CENTER
        if self.widget.get_halign() != want:
            self.widget.set_halign(want)
            (ctx.add_class if want == Gtk.Align.FILL else ctx.remove_class)("wide")
        return False

    def _items(self):
        return self.page.rm_list() if self.remove else self.page.picks_list()

    def refresh(self):
        picks = self._items()
        key = tuple(e.key for e in picks)
        if key == self._key:
            return
        self._key = key
        if not picks:
            self.widget.set_reveal_child(False)
            return
        for c in self.icons_box.get_children():
            self.icons_box.remove(c)
        self.icons_box.pack_start(icon_stack([self.page.icon_for(e, 30) for e in picks[:self.MAX_ICONS]], 6),
                                  False, False, 0)
        if len(picks) > self.MAX_ICONS:
            more = _label(f"+{len(picks) - self.MAX_ICONS}", "pick-more")
            more.set_margin_start(6)
            self.icons_box.pack_start(more, False, False, 0)
        n = len(picks)
        if self.remove:
            self.count.set_text(f"{n} program selected" if n == 1 else f"{n} programs selected")
            self.go.set_label("Remove it" if n == 1 else f"Remove all {n}")
        else:
            self.count.set_text(f"{n} program picked" if n == 1 else f"{n} programs picked")
            self.go.set_label("Install it" if n == 1 else f"Install all {n}")
        names = ", ".join(e.name for e in picks[:3]) + ("…" if n > 3 else "")
        self.note.set_text(names)
        self.widget.show_all()
        self.fit(self._width)                     # other words, another width
        self.widget.set_reveal_child(True)

    def _list(self):
        """The picks one by one, each with its source and an x."""
        pop = Gtk.Popover.new(self.icons_btn)
        pop.set_position(Gtk.PositionType.TOP)
        pop.get_style_context().add_class("pick-pop")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)
        box.pack_start(_label("Selected to remove" if self.remove else "Picked to install", "pick-pop-title"),
                       False, False, 0)
        for e in self._items():
            row = Gtk.Box(spacing=10)
            row.get_style_context().add_class("pick-row")
            row.pack_start(self.page.icon_for(e, 28), False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
            col.pack_start(_label(e.name, "pick-row-name"), False, False, 0)
            col.pack_start(_label(self.page.rm_source_text(e) if self.remove else self.page.pick_source_text(e),
                                  "card-note"), False, False, 0)
            row.pack_start(col, True, True, 0)
            x = Gtk.Button()
            x.add(Gtk.Image.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON))
            x.get_style_context().add_class("pick-x")
            x.set_tooltip_text("Take it out")
            x.set_valign(Gtk.Align.CENTER)

            def out(_b, e=e, row=row):
                (self.page.toggle_rm if self.remove else self.page.toggle_pick)(e)
                row.destroy()
                if not self._items():
                    pop.popdown()
            x.connect("clicked", out)
            row.pack_end(x, False, False, 0)
            box.pack_start(row, False, False, 0)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_propagate_natural_height(True)
        sc.set_max_content_height(420)
        sc.set_min_content_width(320)
        sc.get_style_context().add_class("settings-scroll")
        sc.add(box)
        pop.add(sc)
        sc.show_all()
        pop.popup()


class JobCard:
    """What runs now, as a floating card (replaces the full-width install bar). The CargoPage calls start / step /
    log / finish / idle; jobs: the run's jobs so far + the ones waiting."""

    def __init__(self, page):
        self.page = page
        self.widget = Gtk.Revealer()
        self.widget.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.widget.set_transition_duration(180)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.get_style_context().add_class("job-card")
        outer.set_margin_start(28)
        outer.set_margin_end(28)
        outer.set_margin_top(6)
        outer.set_margin_bottom(16)
        from plundergear import reflow
        row = reflow.Flex(spacing=14, folded_spacing=8)     # a small window: Details / Stop under the text
        left = Gtk.Box(spacing=14)
        self.ring_holder = Gtk.Box()
        self.ring_holder.set_valign(Gtk.Align.CENTER)
        left.pack_start(self.ring_holder, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        head = Gtk.Box(spacing=10)
        self.title = _label("", "job-title", ellipsize=True)    # a long name never widens the window
        self.title.set_width_chars(12)                        # ... and gets room before the buttons do
        head.pack_start(self.title, True, True, 0)
        self.count = _label("", "job-count")
        self.count.set_valign(Gtk.Align.CENTER)
        head.pack_start(self.count, False, False, 0)
        texts.pack_start(head, False, False, 0)
        self.step = _label("", "job-step")
        self.step.set_line_wrap(True)
        self.step.set_width_chars(12)
        texts.pack_start(self.step, False, False, 0)
        self.line = Gtk.Box(spacing=6)                  # the run's programs, one small icon each
        self.line.set_margin_top(4)
        texts.pack_start(self.line, False, False, 0)
        left.pack_start(texts, True, True, 0)
        row.pack_start(left, True, True, 0)
        btns = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER, halign=Gtk.Align.END)
        self.details = Gtk.ToggleButton(label="Details")
        self.details.get_style_context().add_class("chip")
        self.details.connect("toggled", lambda b: self.log_rev.set_reveal_child(b.get_active()))
        btns.pack_start(self.details, False, False, 0)
        self.stop = _chip("Stop", lambda: page.installer.cancel_current())
        btns.pack_start(self.stop, False, False, 0)
        self.close = _chip("Close", lambda: self.widget.set_reveal_child(False))
        btns.pack_start(self.close, False, False, 0)
        row.pack_end(btns, False, False, 0)
        outer.pack_start(row, False, False, 0)
        self.bar = Gtk.ProgressBar()                    # the card's whole width; one job: its own progress,
        self.bar.get_style_context().add_class("queue-progress")    # several: the whole run's
        outer.pack_start(self.bar, False, False, 0)

        self.log_rev = Gtk.Revealer()
        self.log = Gtk.TextView()
        self.log.set_editable(False)
        self.log.set_cursor_visible(False)
        self.log.set_monospace(True)
        for side in ("left", "right", "top", "bottom"):
            getattr(self.log, f"set_{side}_margin")(10)
        self.log.get_style_context().add_class("queue-log")
        sc = Gtk.ScrolledWindow()
        sc.set_size_request(-1, 200)
        sc.set_overlay_scrolling(False)
        sc.get_style_context().add_class("settings-scroll")
        sc.add(self.log)
        self.log_scroll = sc
        self.log_rev.add(sc)
        outer.pack_start(self.log_rev, False, False, 0)
        # centred, never wider than a comfortable card; a narrow window gets the whole width
        clamp = Gtk.Box()
        clamp.set_halign(Gtk.Align.FILL)
        clamp.pack_start(outer, True, True, 0)
        self.widget.add(clamp)
        self.ring: Optional[RingIcon] = None
        self.run: List = []                          # this run's jobs, in order (done ones stay)
        self.fresh = True
        self.bad = False

    # ------------------------------------------------------------ state
    def _line(self):
        for c in self.line.get_children():
            self.line.remove(c)
        jobs = self.run + [j for j in self.page.installer.waiting() if j not in self.run]
        self.count.set_text(f"{self._pos(jobs)} of {len(jobs)}" if len(jobs) > 1 else "")
        self.count.set_visible(len(jobs) > 1)
        if len(jobs) < 2:
            self.line.hide()
            return
        for j in jobs[:14]:
            ri = RingIcon(self.page.icon_for(j.entry, 18), 26)
            ri.set(DONE if j.state == "done" else FAIL if j.state in ("failed", "cancelled") else
                   RUN if j.state == "running" else WAIT, j.frac if j.state == "running" else None)
            ri.set_tooltip_text(j.title)
            self.line.pack_start(ri, False, False, 0)
        if len(jobs) > 14:
            self.line.pack_start(_label(f"+{len(jobs) - 14}", "pick-more"), False, False, 0)
        self.line.show_all()

    def _bar(self, job=None, pulse: bool = False):
        """The bar: one job = its fraction; a run of several = (finished ones + this one's part) / all of them."""
        jobs = self.run + [j for j in self.page.installer.waiting() if j not in self.run]
        if pulse and len(jobs) < 2:
            self.bar.pulse()
            return
        cur = job.frac if job is not None and job.state == "running" else 0.0
        done = sum(1 for j in jobs if j.state in ("done", "failed", "cancelled") and j is not job)
        if job is not None and job.state != "running" and job in jobs:
            done = sum(1 for j in jobs if j.state in ("done", "failed", "cancelled"))
        self.bar.set_fraction(max(0.0, min(1.0, (done + (cur or 0.0)) / max(1, len(jobs)))))

    @staticmethod
    def _pos(jobs) -> int:
        for i, j in enumerate(jobs):
            if j.state in ("running", "waiting"):
                return i + 1
        return len(jobs)

    def queue_changed(self):
        if self.widget.get_reveal_child():
            self._line()
            self._bar(self.run[-1] if self.run else None)

    def start(self, job):
        if self.fresh:                           # the first job after a quiet time: a new run
            self.run = []
            self.fresh = False
        self.run.append(job)
        job.frac = 0.0
        for c in self.ring_holder.get_children():
            self.ring_holder.remove(c)
        self.ring = RingIcon(self.page.icon_for(job.entry, 36), 54)
        self.ring.set(RUN, 0.0)
        self.ring_holder.add(self.ring)
        self.title.set_text(job.title)
        self.step.set_text("Getting ready")
        self.step.get_style_context().remove_class("bad")
        self.bad = False
        self.log.get_buffer().set_text("")
        self.stop.show()
        self.close.hide()
        self.widget.show_all()
        self.close.hide()
        self._line()
        self._bar(job)
        self.widget.set_reveal_child(True)

    def step_to(self, job, text: Optional[str], frac: Optional[float]):
        if text:
            self.step.set_text(text)
        if frac is not None:            # never backwards within one job (an AUR build installs its own way)
            job.frac = max(job.frac or 0.0, min(1.0, frac))
        if self.ring is not None:
            self.ring.set(RUN, job.frac if frac is not None or text != "Downloading" else None)
        self._bar(job, pulse=frac is None and text == "Downloading")
        for ri in self.line.get_children():
            if isinstance(ri, RingIcon) and ri.get_tooltip_text() == job.title and ri.state == RUN:
                ri.set(RUN, job.frac)

    def add_log(self, line: str):
        buf = self.log.get_buffer()
        buf.insert(buf.get_end_iter(), line + "\n")
        if buf.get_line_count() > 2000:
            buf.delete(buf.get_start_iter(), buf.get_iter_at_line(buf.get_line_count() - 2000))
        if self.log_rev.get_reveal_child():
            adj = self.log_scroll.get_vadjustment()
            GLib.idle_add(lambda: adj.set_value(adj.get_upper()) and False)

    def finish(self, job, ok: bool, title: str, text: str):
        job.frac = 1.0 if ok else job.frac
        if self.ring is not None:
            self.ring.set(DONE if ok else FAIL, 1.0)
        self.title.set_text(title)
        self.step.set_text(text)
        ctx = self.step.get_style_context()
        (ctx.remove_class if ok else ctx.add_class)("bad")
        self.bad = self.bad or not ok
        self._line()
        self._bar(job)

    def idle(self) -> bool:
        """The line is empty: Stop goes, Close comes; returns whether it may hide itself (no problem)."""
        self.stop.hide()
        self.close.show()
        n = len(self.run)
        if n > 1:
            bad = [j for j in self.run if j.state != "done"]
            if bad:
                self.title.set_text(f"{n - len(bad)} of {n} done")
                self.step.set_text(f"Not done: {', '.join(j.entry.name for j in bad)}")
                self.step.get_style_context().add_class("bad")
            else:
                self.title.set_text(f"All {n} done")
                self.step.set_text("Every one of them is ready.")
            if self.ring is not None:
                self.ring.set(FAIL if bad else DONE, 1.0)
        self.bar.set_fraction(1.0)
        self.fresh = True
        self._line()
        return not self.bad

    def hide(self):
        if not self.details.get_active():
            self.widget.set_reveal_child(False)


class Lightbox:
    """A screenshot large over the Programs page (user 12-15): the page dimmed behind it, round arrows and
    Left / Right step between the pictures, "2 / 5" below; Esc, the x or a click beside the picture closes it."""

    def __init__(self, page):
        from plundergear import icons
        self.page = page
        self.shots: List[str] = []
        self.i = 0
        self._key_id = 0
        self._size = (0, 0)
        self.widget = Gtk.Revealer()
        self.widget.set_transition_type(Gtk.RevealerTransitionType.CROSSFADE)
        self.widget.set_transition_duration(160)
        self.widget.set_no_show_all(True)
        self.widget.connect("notify::child-revealed",
                            lambda r, _p: r.get_child_revealed() or r.get_reveal_child() or r.hide())
        back = Gtk.EventBox()
        back.get_style_context().add_class("lightbox")
        back.connect("button-press-event", lambda *_a: self.close() or True)
        back.connect("size-allocate", self._resized)
        ov = Gtk.Overlay()
        back.add(ov)
        pic_ev = Gtk.EventBox(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        pic_ev.set_visible_window(False)
        pic_ev.connect("button-press-event", lambda *_a: True)      # a click on the picture keeps it open
        self.pic = Gtk.Image()
        pic_ev.add(self.pic)
        ov.add(pic_ev)

        def round_btn(icon, tip, cb, halign, valign):
            b = Gtk.Button(halign=halign, valign=valign)
            b.add(icons.lucide(icon, 22))
            b.set_tooltip_text(tip)
            b.get_style_context().add_class("lb-btn")
            b.set_margin_start(18)
            b.set_margin_end(18)
            b.set_margin_top(16)
            b.connect("clicked", lambda *_a: cb())
            ov.add_overlay(b)
            return b
        self.prev = round_btn("chevron-left", "Previous", lambda: self.step(-1), Gtk.Align.START, Gtk.Align.CENTER)
        self.next = round_btn("chevron-right", "Next", lambda: self.step(1), Gtk.Align.END, Gtk.Align.CENTER)
        round_btn("x", "Close", self.close, Gtk.Align.END, Gtk.Align.START)
        self.count = _label("", "lb-count")
        self.count.set_halign(Gtk.Align.CENTER)
        self.count.set_valign(Gtk.Align.END)
        self.count.set_margin_bottom(16)
        ov.add_overlay(self.count)
        back.show_all()
        self.widget.add(back)

    def open(self, shots: List[str], i: int):
        self.shots, self.i = shots, i
        many = len(shots) > 1
        for w in (self.prev, self.next, self.count):
            w.set_visible(many)
        self.widget.show()
        self._load()
        self.widget.set_reveal_child(True)
        win = self.widget.get_toplevel()
        if not self._key_id and isinstance(win, Gtk.Window):
            self._key_id = win.connect("key-press-event", self._key)

    def close(self):
        if self._key_id:
            win = self.widget.get_toplevel()
            if isinstance(win, Gtk.Window):
                win.disconnect(self._key_id)
            self._key_id = 0
        self.widget.set_reveal_child(False)

    def is_open(self) -> bool:
        return self.widget.get_reveal_child()

    def step(self, d: int):
        if len(self.shots) > 1:
            self.i = (self.i + d) % len(self.shots)
            self._load()

    def _key(self, _w, ev):
        k = ev.keyval
        if k == Gdk.KEY_Escape:
            self.close()
        elif k in (Gdk.KEY_Left, Gdk.KEY_KP_Left):
            self.step(-1)
        elif k in (Gdk.KEY_Right, Gdk.KEY_KP_Right, Gdk.KEY_space):
            self.step(1)
        else:
            return False
        return True

    def _resized(self, _w, a):
        if (a.width, a.height) != self._size:
            self._size = (a.width, a.height)
            if self.is_open():
                GLib.idle_add(lambda: self._load() and False)

    def _load(self):
        from plundergear.cargo_page import _rounded, shot_pixbuf
        w, h = self._size if self._size[0] > 50 else self.widget.get_toplevel().get_size()
        try:
            pb = shot_pixbuf(self.shots[self.i], max(100, w - 180), max(100, h - 110))
        except GLib.Error:
            return False
        self.pic.set_from_surface(_rounded(pb, 14))
        self.count.set_text(f"{self.i + 1} / {len(self.shots)}")
        return False
