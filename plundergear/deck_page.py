# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Deck: the ship at a glance - what needs you (clickable, opens the right page), a small live system
monitor (processor, memory, graphics, network, disks), the busiest programs, drive space and the
system's details. The live part only runs while Deck is on screen."""

import math
import os
import threading
import time
from collections import deque
from typing import Callable, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import GLib, Gtk, Pango, PangoCairo  # noqa: E402

from plundergear.attempt import attempt
from plundergear.reflow import Cols, Flex, wrap, wrap_add
from plundergear import deck_layout, icons, monitor, sysinfo, theme  # noqa: E402
from plundergear.i18n import Raw, made, tr  # noqa: E402
from plundergear.sysinfo import human_size  # noqa: E402

HISTORY = 60          # seconds kept on the little graphs


def _label(text, css="", xalign=0.0, wrap=False, chars=0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    elif {"card-title", "gauge-title", "src-tag"} & set(css.split()):   # titles and badges are short: they keep
        # their room, never "UPDAT…" or "EGÉSZSÉG…" (Hungarian first start, test 12-09)
        lbl.set_single_line_mode(True)       # and ask one line's height (two words asked for two)
    else:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
    if chars:
        lbl.set_width_chars(chars)      # a fixed width: a changing number doesn't move things around
    return lbl


def _rate(b: float) -> str:
    for unit, size in (("GB/s", 1e9), ("MB/s", 1e6), ("KB/s", 1e3)):
        if b >= size:
            v = b / size
            return f"{v:.1f} {unit}" if v < 100 else f"{v:.0f} {unit}"
    return f"{b:.0f} B/s"


def _gb(b: Optional[int]) -> str:
    return "—" if b is None else f"{b / 1e9:.1f} GB"


def _rgb(hexc: str):
    h = hexc.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))



class _CardButton(Gtk.Button):
    """A status card that asks for no more width than CAP (user 12-09: a long value or a button made every card
    in the grid as wide, two on a line); it still takes the width the grid gives it."""
    CAP = 250

    def do_get_preferred_width(self):
        m, n = Gtk.Button.do_get_preferred_width(self)
        return m, max(m, min(n, self.CAP))

class Spark(Gtk.DrawingArea):
    """A small filled line graph of the last minute (one or two lines)."""

    def __init__(self, colours=("accent",), fixed_max: Optional[float] = 100.0, height=46):
        super().__init__()
        self.set_size_request(-1, height)
        self.lines = [deque([0.0] * HISTORY, maxlen=HISTORY) for _ in colours]
        self.colours = [_rgb(theme.P.get(c, c)) if not c.startswith("#") else _rgb(c) for c in colours]
        self.fixed_max = fixed_max
        self.connect("draw", self._draw)

    def push(self, *values):
        for line, v in zip(self.lines, values):
            line.append(float(v or 0.0))
        self.queue_draw()

    def _draw(self, _w, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        top = self.fixed_max or max(1.0, max(max(l) for l in self.lines) * 1.15)
        step = w / (HISTORY - 1)
        for line, (r, g, b) in zip(self.lines, self.colours):
            cr.move_to(0, h)
            for i, v in enumerate(line):
                cr.line_to(i * step, h - min(v, top) / top * (h - 2) - 1)
            cr.line_to(w, h)
            cr.close_path()
            cr.set_source_rgba(r, g, b, 0.16)
            cr.fill_preserve()
            cr.new_path()
            for i, v in enumerate(line):
                y = h - min(v, top) / top * (h - 2) - 1
                (cr.line_to if i else cr.move_to)(i * step, y)
            cr.set_source_rgba(r, g, b, 0.95)
            cr.set_line_width(1.6)
            cr.stroke()
        return False


class ShipIcon(Gtk.DrawingArea):
    """A small line icon drawn by hand (theme icons differ between distros and draw some big
    sizes as tiny 16 px pictures): one look everywhere."""
    SIZE = 30

    def __init__(self, kind: str, size: int = SIZE, alpha: float = 1.0):
        super().__init__()
        self.kind = kind
        self.size = size
        self.alpha = alpha
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.connect("draw", self._draw)

    def _draw(self, _w, cr):
        r, g, b = _rgb(theme.P["accent"])
        cr.scale(self.size / 30.0, self.size / 30.0)       # drawn on a 30 x 30 grid
        cr.set_source_rgba(r, g, b, self.alpha)
        cr.set_line_width(2.0)
        cr.set_line_cap(1)      # round
        cr.set_line_join(1)
        k = self.kind
        rect = self._rrect
        if k == "system":           # a tower + a screen
            rect(cr, 3, 5, 17, 13, 2); cr.stroke()
            cr.move_to(8, 23); cr.line_to(15, 23); cr.move_to(11.5, 18); cr.line_to(11.5, 23); cr.stroke()
            rect(cr, 22, 5, 6, 20, 1.5); cr.stroke()
            cr.arc(25, 21, 1, 0, 6.3); cr.fill()
        elif k == "desktop":        # a window with a title bar and a panel
            rect(cr, 3, 4, 24, 18, 2); cr.stroke()
            cr.move_to(3, 9); cr.line_to(27, 9); cr.stroke()
            for x in (7, 10.5):
                cr.arc(x, 6.5, 0.9, 0, 6.3); cr.fill()
            rect(cr, 3, 24, 24, 3, 1.5); cr.fill()
        elif k == "cpu":            # a chip with pins
            rect(cr, 8, 8, 14, 14, 2); cr.stroke()
            rect(cr, 12, 12, 6, 6, 1); cr.fill()
            for t in (11, 15, 19):
                for (x1, y1, x2, y2) in ((t, 3, t, 8), (t, 22, t, 27), (3, t, 8, t), (22, t, 27, t)):
                    cr.move_to(x1, y1); cr.line_to(x2, y2)
            cr.stroke()
        elif k == "gpu":            # a graphics card with a fan
            rect(cr, 2, 7, 26, 15, 2); cr.stroke()
            cr.arc(10, 14.5, 4.5, 0, 6.3); cr.stroke()
            cr.arc(10, 14.5, 1.2, 0, 6.3); cr.fill()
            for x in (18, 21, 24):
                cr.move_to(x, 11); cr.line_to(x, 18)
            cr.move_to(5, 22); cr.line_to(5, 26); cr.line_to(16, 26); cr.line_to(16, 22)
            cr.stroke()
        elif k == "memory":         # a memory stick
            rect(cr, 2, 8, 26, 12, 1.5); cr.stroke()
            for x in (6, 11.5, 17, 22.5):
                rect(cr, x - 1.5, 11, 4, 5, 0.5); cr.fill()
            for x in range(5, 27, 3):
                cr.move_to(x, 20); cr.line_to(x, 24)
            cr.stroke()
        elif k == "kernel":         # layers (the kernel under everything)
            for i, y in enumerate((8, 14, 20)):
                cr.move_to(15, y - 5); cr.line_to(27, y); cr.line_to(15, y + 5); cr.line_to(3, y); cr.close_path()
                if i == 0:
                    cr.fill()
                else:
                    cr.stroke()
        elif k == "packages":       # a box
            cr.move_to(15, 3); cr.line_to(27, 9); cr.line_to(27, 21); cr.line_to(15, 27); cr.line_to(3, 21)
            cr.line_to(3, 9); cr.close_path(); cr.stroke()
            cr.move_to(3, 9); cr.line_to(15, 15); cr.line_to(27, 9); cr.move_to(15, 15); cr.line_to(15, 27)
            cr.move_to(9, 6); cr.line_to(21, 12); cr.stroke()
        elif k == "network":        # down and up arrows
            cr.move_to(10, 4); cr.line_to(10, 25); cr.move_to(4, 19); cr.line_to(10, 25); cr.line_to(16, 19)
            cr.move_to(20, 26); cr.line_to(20, 5); cr.move_to(14, 11); cr.line_to(20, 5); cr.line_to(26, 11)
            cr.stroke()
        elif k == "drive":          # a drive with its light
            rect(cr, 3, 7, 24, 16, 2.5); cr.stroke()
            cr.move_to(3, 17); cr.line_to(27, 17); cr.stroke()
            cr.arc(22, 20, 1.3, 0, 6.3); cr.fill()
            cr.move_to(7, 20); cr.line_to(14, 20); cr.stroke()
        elif k == "uptime":         # a clock
            cr.arc(15, 15, 11.5, 0, 6.3); cr.stroke()
            cr.move_to(15, 8); cr.line_to(15, 15); cr.line_to(20, 18); cr.stroke()
        return False

    @staticmethod
    def _rrect(cr, x, y, w, h, rad):
        cr.new_sub_path()
        cr.arc(x + w - rad, y + rad, rad, -1.5708, 0)
        cr.arc(x + w - rad, y + h - rad, rad, 0, 1.5708)
        cr.arc(x + rad, y + h - rad, rad, 1.5708, 3.1416)
        cr.arc(x + rad, y + rad, rad, 3.1416, 4.7124)
        cr.close_path()


class Ring(Gtk.DrawingArea):
    """A 270° arc gauge: faint track, glowing value arc, the number in the middle and its caption in the
    arc's opening. Everything is drawn here (no labels): a new number repaints only this square."""
    SIZE = 160

    def __init__(self, caption: str):
        super().__init__()
        self.caption = caption
        self.value = 0.0
        self.colour = "accent"
        self.set_size_request(self.SIZE, self.SIZE)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.connect("draw", self._draw)

    def set(self, value: float, colour: str = "accent"):
        value = max(0.0, min(100.0, value or 0.0))
        if round(value) != round(self.value) or colour != self.colour:
            self.value, self.colour = value, colour
            self.queue_draw()

    @staticmethod
    def _layout(cr, text, font):
        lay = PangoCairo.create_layout(cr)
        lay.set_font_description(Pango.FontDescription(f"{theme.FONT_FAMILY} {font}"))
        lay.set_text(text, -1)
        return lay, lay.get_pixel_size()

    def _draw(self, _w, cr):
        size = self.SIZE
        cx = cy = size / 2
        thick = 12
        rad = (size - thick * 2.6) / 2
        start, sweep = math.radians(135), math.radians(270)
        cr.set_line_cap(1)
        cr.set_line_width(thick)
        cr.set_source_rgba(1, 1, 1, 0.07)
        cr.arc(cx, cy, rad, start, start + sweep)
        cr.stroke()
        r, g, b = _rgb(theme.P.get(self.colour, self.colour))
        end = start + sweep * max(self.value, 0.4) / 100
        for width, alpha in ((thick * 2.6, 0.08), (thick * 1.7, 0.16)):      # soft glow under the arc
            cr.set_line_width(width)
            cr.set_source_rgba(r, g, b, alpha)
            cr.arc(cx, cy, rad, start, end)
            cr.stroke()
        grad = __import__("cairo").LinearGradient(0, size, size, 0)
        grad.add_color_stop_rgba(0, r * 0.55, g * 0.55, b * 0.55, 1)
        grad.add_color_stop_rgba(1, r, g, b, 1)
        cr.set_line_width(thick)
        cr.set_source(grad)
        cr.arc(cx, cy, rad, start, end)
        cr.stroke()
        # the number + a smaller %, the caption in the opening at the bottom
        num, (nw, nh) = self._layout(cr, f"{self.value:.0f}", "Semi-Bold 30")
        pct, (pw, ph) = self._layout(cr, "%", "Medium 15")
        x = cx - (nw + pw + 3) / 2
        y = cy - nh / 2 - 4
        cr.set_source_rgb(*_rgb(theme.P["fg"]))
        cr.move_to(x, y)
        PangoCairo.show_layout(cr, num)
        dim = _rgb(theme.P["fg_dim"])
        cr.set_source_rgb(*dim)
        cr.move_to(x + nw + 3, y + nh - ph - 5)
        PangoCairo.show_layout(cr, pct)
        cap, (cw, ch) = self._layout(cr, self.caption, f"Bold {8 * theme.text_scale_now() / 100:.1f}")
        cr.move_to(cx - cw / 2, size - 30 - max(0, ch - 14) / 2)
        PangoCairo.show_layout(cr, cap)
        return False


class CoreBars(Gtk.DrawingArea):
    """One slim column per processor thread: how busy each one is."""

    def __init__(self, height: int):
        super().__init__()
        self.values: List[float] = []
        self.set_size_request(-1, height)
        self.set_hexpand(True)
        self.connect("draw", self._draw)

    def set(self, values: List[float]):
        if [round(v) for v in values] != [round(v) for v in self.values]:
            self.values = list(values)
            self.queue_draw()

    def _draw(self, _w, cr):
        n = len(self.values)
        if not n:
            return False
        w, h = self.get_allocated_width(), self.get_allocated_height()
        gap = 6 if n <= 24 else 3
        bw = (w - gap * (n - 1)) / n
        ar, ag, ab = _rgb(theme.P["accent"])
        wr, wg, wb = _rgb(theme.P["warn"])
        for i, v in enumerate(self.values):
            x = i * (bw + gap)
            ShipIcon._rrect(cr, x, 0, bw, h, min(5, bw / 2))
            cr.set_source_rgba(1, 1, 1, 0.05)
            cr.fill()
            fh = max(3.0, h * v / 100)
            ShipIcon._rrect(cr, x, h - fh, bw, fh, min(5, bw / 2, fh / 2))
            hot = v >= 85
            r, g, b = (wr, wg, wb) if hot else (ar, ag, ab)
            cr.set_source_rgba(r, g, b, 0.85)
            cr.fill()
        return False


class Stat:
    """One cell of a gauge card's grid: small caption, big value, a coloured edge (green / amber / red
    for temperatures, quiet for the rest)."""
    LEVELS = ("stat-ok", "stat-warn", "stat-hot", "stat-plain")

    def __init__(self, caption: str):
        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.widget.get_style_context().add_class("stat-cell")
        self.widget.pack_start(theme.stat_caption(_label(made(lambda: tr(caption).upper()), "card-title stat-cap")), True, True, 0)
        self.val = _label("—", "stat-val")
        self.val.set_width_chars(8)                   # room for "3123 MHz" in the narrowest window
        self.widget.pack_start(self.val, False, False, 0)
        self.level = ""

    def set(self, text: str, level: str = "stat-plain"):
        if self.val.get_text() != text:
            self.val.set_text(text)
            ctx = self.val.get_style_context()            # "12.4 / 64 GB" fits a narrow tile in smaller letters
            (ctx.add_class if len(text) > 9 else ctx.remove_class)("stat-val-long")
        if level != self.level:
            ctx = self.widget.get_style_context()
            if self.level:
                ctx.remove_class(self.level)
            ctx.add_class(level)
            self.level = level


def _heat(t: Optional[float], warn: float, hot: float) -> str:
    if t is None:
        return "stat-plain"
    return "stat-hot" if t >= hot else ("stat-warn" if t >= warn else "stat-ok")


class GaugeCard:
    """A big monitor card, the same shape for processor, graphics and memory: the ring in a fixed left
    column (so the rings of all cards stand in one line), then on the right the title, a 4-column grid
    of values and a band along the bottom (thread columns or the last minute's graph)."""
    COLS = 4
    BAND = 64

    def __init__(self, icon: str, title: str, subtitle: str, caption: str, band: Optional[Gtk.Widget] = None):
        self.box = Flex(spacing=26, folded_spacing=14)    # narrow window: the ring above the numbers
        self.box.get_style_context().add_class("card")
        self.box.get_style_context().add_class("gauge-card")
        self.ring = Ring(caption)
        # left column (same width on every card, so the rings stand in one line): the ring, then
        # what this card is - a big icon + the name in large accent letters + the model under it
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.set_size_request(Ring.SIZE + 40, -1)
        left.set_valign(Gtk.Align.CENTER)
        left.pack_start(self.ring, False, False, 0)
        name = Gtk.Box(spacing=10)
        name.set_halign(Gtk.Align.CENTER)
        name.pack_start(ShipIcon(icon, 26, 1.0), False, False, 0)
        name.pack_start(_label(title, "gauge-title"), False, False, 0)
        left.pack_start(name, False, False, 2)
        if subtitle:
            sub = _label(subtitle, "card-note", xalign=0.5, wrap=True)
            sub.set_justify(Gtk.Justification.CENTER)
            sub.set_max_width_chars(22)
            left.pack_start(sub, False, False, 0)
        self.box.pack_start(left, False, False, 0)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right.set_valign(Gtk.Align.CENTER)
        self.grid = Cols(self.COLS, spacing=10, least_cols=2)   # fewer columns when narrow (2 at least: the ring goes up first)
        right.pack_start(self.grid, False, False, 0)
        if band is None:
            self.spark = Spark(("accent",), 100.0, height=self.BAND)
            band = self.spark
        else:
            self.spark = None
        right.pack_start(band, False, False, 0)
        self.box.pack_start(right, True, True, 0)
        self.widget = self.box
        self.stats: Dict[str, Stat] = {}

    def stat(self, key: str, caption: str, new_line: bool = False) -> Stat:
        """The cell `key` (made on first use, at the next free place; new_line starts a new grid line)."""
        c = self.stats.get(key)
        if c is None:
            c = self.stats[key] = Stat(caption)
            self.grid.add_cell(c.widget, new_line)
            c.widget.show_all()
        return c


class Meter:
    """One monitor card, centred: title, big number, a line under it, a graph. With `pair` the card shows
    two named numbers side by side (e.g. Download / Upload), each with its line colour as a dot."""

    def __init__(self, icon: str, title: str, colours=("accent",), fixed_max=100.0, on_click=None,
                 pair=None, button=None):
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.box.get_style_context().add_class("card")
        self.box.get_style_context().add_class("meter-card")
        # the icon sits in the top-left corner (not beside the title): the title and numbers stay truly centred
        self.box.pack_start(_label(title, "card-title", xalign=0.5), False, False, 0)
        self.pair_vals: List[Gtk.Label] = []
        if pair:
            cols = Gtk.Box(spacing=12, homogeneous=True)
            for name, colour in zip(pair, colours):
                col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                cap = Gtk.Label(xalign=0.5)
                cap.set_markup(f'<span foreground="{theme.P.get(colour, colour)}">●</span>  {name}')
                cap.get_style_context().add_class("card-note")
                val = _label("—", "meter-value-pair", xalign=0.5, chars=9)
                col.pack_start(val, False, False, 0)
                col.pack_start(cap, False, False, 0)
                cols.pack_start(col, True, True, 0)
                self.pair_vals.append(val)
            self.box.pack_start(cols, False, False, 2)
            self.big = None
        else:
            self.big = _label("—", "meter-value", xalign=0.5, chars=9)
            self.box.pack_start(self.big, False, False, 0)
        self.sub = _label(" ", "card-note", xalign=0.5, chars=24)
        self.box.pack_start(self.sub, False, False, 0)
        if button:
            b = Gtk.Button(label=button[0])
            b.get_style_context().add_class("chip")
            b.set_halign(Gtk.Align.CENTER)
            b.connect("clicked", lambda *_: button[1]())
            self.box.pack_start(b, False, False, 4)
        self.spark = Spark(colours, fixed_max)
        self.spark.set_valign(Gtk.Align.END)
        self.box.pack_start(self.spark, True, True, 4)     # extra row height goes above the graph: cards line up
        ov = Gtk.Overlay()
        ov.add(self.box)
        corner = ShipIcon(icon, 26, 0.85)
        corner.set_halign(Gtk.Align.START)
        corner.set_valign(Gtk.Align.START)
        corner.set_margin_start(20)
        corner.set_margin_top(18)
        ov.add_overlay(corner)
        ov.set_overlay_pass_through(corner, True)
        self.widget = ov
        if on_click:
            ev = Gtk.EventBox()
            ev.add(ov)
            ev.connect("button-release-event", lambda *_: on_click())
            self.widget = ev

    def set(self, big, sub: str, *values):
        """big: one text, or a tuple of texts for a pair card."""
        if self.big is not None:
            if self.big.get_text() != big:
                self.big.set_text(big)
        else:
            for lbl, txt in zip(self.pair_vals, big):
                if lbl.get_text() != txt:
                    lbl.set_text(txt)
        if self.sub.get_text() != sub:
            self.sub.set_text(sub)
        self.spark.push(*values)


class MiniTile:
    """Right now as a small card (Deck's Small size): icon, name, the main number on the right, one line
    under it and a low graph. set() takes what Meter.set takes."""

    def __init__(self, icon: str, title: str, colours=("accent",), fixed_max=100.0, pair: bool = False):
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.box.get_style_context().add_class("card")
        self.box.get_style_context().add_class("mini-card")
        top = Gtk.Box(spacing=8)
        top.pack_start(ShipIcon(icon, 18, 0.9), False, False, 0)
        top.pack_start(_label(title, "card-title"), False, False, 0)
        # every number in a box of fixed width: a changing value (2.4 KB/s -> 462 B/s) must not change the
        # tile's width, or the tiles jump between 3 and 2 on a line (user 11-30)
        self.bigs = []
        for _ in range(2 if pair else 1):
            b = _label("—", "mini-value", xalign=1.0, chars=12 if pair else 5)
            b.set_max_width_chars(12 if pair else 5)      # "↓ 999.9 MB/s" fits, nothing asks for more
            self.bigs.append(b)
        self.box.pack_start(top, False, False, 0)
        if pair:                                  # two numbers: their own line under the name (narrower tile)
            row = Gtk.Box(spacing=14)
            for b in self.bigs:
                b.set_xalign(0.0)
                row.pack_start(b, False, False, 0)
            self.box.pack_start(row, False, False, 0)
        else:
            top.pack_end(self.bigs[0], False, False, 0)
        self.sub = _label(" ", "card-note", xalign=0.0)
        self.sub.set_ellipsize(Pango.EllipsizeMode.END)
        self.sub.set_width_chars(10)
        self.sub.set_max_width_chars(10)          # fills the width it gets, never asks for more
        self.box.pack_start(self.sub, False, False, 0)
        self.spark = Spark(colours, fixed_max, height=30)
        self.box.pack_start(self.spark, True, True, 2)
        self.widget = self.box

    def set(self, big, sub: str, *values):
        texts = [big] if isinstance(big, str) else [f"{a} {b}" for a, b in zip(("↓", "↑"), big)]
        for lbl, txt in zip(self.bigs, texts):
            if lbl.get_text() != txt:
                lbl.set_text(txt)
        if self.sub.get_text() != sub:
            self.sub.set_text(sub)
        self.spark.push(*values)


class DeckPage:
    def __init__(self, goto: Optional[Callable[[str, Optional[str]], None]] = None):
        self.goto = goto or (lambda page, tab=None: None)
        self.info: Optional[sysinfo.SystemInfo] = None
        self.updates: Optional[int] = None
        self.checkup: Optional[int] = None
        self.fixes = (0, "firstaid")             # Fix it: how many, the tab that has them
        self.snap_on: Optional[bool] = None
        self.to_free: Optional[int] = None       # bytes Clean-up's ticked items give back (user 12-07)
        self._freeing = False
        self._timer = 0
        self._tick_n = 0

        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for m in ("top", "bottom"):
            getattr(self.content, f"set_margin_{m}")(28)
        self.content.set_margin_start(32)
        self.content.set_margin_end(32)
        head = Gtk.Box(spacing=12)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        texts.pack_start(_label("Deck", "page-title"), False, False, 0)
        self.subtitle = _label("Your system at a glance", "page-sub")
        texts.pack_start(self.subtitle, False, False, 0)
        head.pack_start(texts, True, True, 0)
        # user 12-04: one pill like PlunderHub's toolbar - Customise | Refresh, Lucide icons with words
        pill = Gtk.Box(spacing=2)
        pill.get_style_context().add_class("tool-pill")
        pill.set_valign(Gtk.Align.CENTER)
        # user 11-30: Deck is the user's own - Customise: show / hide cards, drag them around, large or small
        self.editing = False
        self.edit_btn, self._edit_img, self._edit_lbl = self._pill_button("document-edit-symbolic", "Customise")
        self.edit_btn.connect("clicked", lambda *_: self._set_editing(not self.editing))
        pill.pack_start(self.edit_btn, False, False, 0)
        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep.get_style_context().add_class("tool-pill-sep")
        pill.pack_start(sep, False, False, 0)
        self.refresh_btn, _i, _l = self._pill_button("view-refresh-symbolic", "Refresh")
        self.refresh_btn.connect("clicked", lambda *_: self.load())
        pill.pack_start(self.refresh_btn, False, False, 0)
        head.pack_end(pill, False, False, 0)
        if os.environ.get("PLUNDERGEAR_DECK_EDIT"):        # dev aid: open Deck in edit mode (screenshots)
            self.editing = True
            self._edit_look(True)
        self.content.pack_start(head, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.content.pack_start(self.body, False, False, 0)
        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.widget.set_overlay_scrolling(False)
        self.widget.add(self.content)
        self.widget.connect("map", lambda *_: (self._start(), self._measure_clean(), self._remark(),
                                               self._reload_if_stale()))
        self.widget.connect("unmap", lambda *_: self._stop())
        self.sampler: Optional[monitor.Sampler] = None
        self.procs = monitor.TopProcs()
        self.load()

    # ------------------------------------------------------------ data
    def load(self):
        for c in self.body.get_children():
            self.body.remove(c)
        spin = Gtk.Box(spacing=10)
        sp = Gtk.Spinner()
        sp.start()
        spin.pack_start(sp, False, False, 0)
        spin.pack_start(_label("Looking around the ship…", "page-sub"), False, False, 0)
        self.body.pack_start(spin, False, False, 0)
        self.body.show_all()
        self.refresh_btn.set_sensitive(False)
        self._read()

    def quiet_reload(self, _kinds=None):
        """PlunderHub (or anything else) installed / removed something (user 12-10): the cards read again,
        what is shown stays until the new state is in - no spinner."""
        if self.info is None or not self.refresh_btn.get_sensitive():
            return                               # the first look (or a Refresh) is still running
        self.refresh_btn.set_sensitive(False)
        self._read()

    STALE_AFTER = 10 * 60          # back on Deck after this long: the cards read again (drives, news, Proton...)

    def job_done(self, _job=None):
        """One of our own jobs ended (an install, a fix, Tweaks, an update...): the cards read again - at once when
        Deck is on screen, else the next time it is (user 12-15: they kept saying "missing" until Refresh)."""
        self._stale = True
        if self.widget.get_mapped():
            self._reload_if_stale()

    def _reload_if_stale(self):
        old = time.monotonic() - getattr(self, "_read_at", time.monotonic()) > self.STALE_AFTER
        if (getattr(self, "_stale", False) or old) and self.info is not None and self.refresh_btn.get_sensitive():
            self._stale = False
            self.quiet_reload()

    def _read(self):
        self._stale = False                      # what this read sees is new enough

        def work():
            info = attempt(sysinfo.SystemInfo(), sysinfo.detect)
            try:
                from plundergear import gaming
                cs = gaming.run_checks()
                todo = sum(1 for c in cs if c.status == gaming.WARN)
                # user 12-09: "6/7 OK", the first problem and how many more
                self.check_res = (len(cs), [c.title for c in cs if c.status == gaming.WARN])
            except Exception:
                todo = None
            snap = os.path.exists("/etc/snapper/configs/root") or (info.snapshots == "timeshift" and
                                                                   os.path.exists("/etc/timeshift/timeshift.json"))
            self.marks = self._read_marks()
            try:
                from plundergear import deck_extra
                self.extra = deck_extra.read_all()      # user 12-09: drives, news, start time, Proton
            except Exception:                           # noqa: BLE001 - those cards then wait
                self.extra = {}
            GLib.idle_add(self._show, info, todo, snap)
        threading.Thread(target=work, daemon=True).start()

    def _remark(self):
        """Back on Deck: the noise filter / tweaks may have changed on their pages - their marks looked at again."""
        if self.info is None or getattr(self, "_remarking", False):
            return
        self._remarking = True

        def work():
            marks = attempt(getattr(self, "marks", None), self._read_marks)
            GLib.idle_add(done, marks)

        def done(marks):
            self._remarking = False
            if marks != getattr(self, "marks", None):
                self.marks = marks
                self._fill_status()
            return False
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _read_marks() -> dict:
        """The Microphone card's ON / OFF (the noise filter) and the Tweaks card's tick / cross (all the
        recommended settings on) - user 12-09. Off the window's thread."""
        marks = {}
        try:
            from plundergear import microphone
            st = microphone.state()
            # user 12-09: two marks - the noise filter (microphone) and the volume guard (key)
            marks["microphone"] = ("mic2", st.filter is not None, st.guard is not None)
        except Exception:                            # noqa: BLE001 - the card then shows no mark
            pass
        try:
            from plundergear import tweaks
            rec = tweaks.recommended(tweaks.all_tweaks())
            if rec:
                marks["tweaks"] = ("tick", all(x.on for x in rec))
                # the Tweaks card's menu (user 12-09): which recommended ones can be switched, and how they stand
                marks["tweaks_rec"] = [(x.id, bool(x.on)) for x in rec if not x.by_distro]
        except Exception:                            # noqa: BLE001
            pass
        return marks

    def _update_counts(self) -> List[tuple]:
        """[(who, kind, repo, how many)] most first: the system's repositories by who makes them, then AUR, Flathub."""
        k = dict(getattr(self, "update_kinds", {}) or {})
        fake = os.environ.get("PLUNDERGEAR_FAKE_DECK_UPDATES", "")     # dev aid: Arch=512,CachyOS=340,aur=230
        if fake:
            k = {a: int(b) for a, b in (x.split("=") for x in fake.split(",") if "=" in x and int(x.split("=")[1]))}
        from plundergear import drydock
        out = []
        for who in sorted((x for x in k if x not in ("aur", "flatpak")), key=lambda x: -k[x]):
            name = drydock.system_name() if who == "pacman" else who
            out.append((name, "pacman", {"Arch": "core", "Manjaro": "core"}.get(who, who.lower()), k[who]))
        if k.get("aur"):
            out.append(("AUR", "aur", "", k["aur"]))
        if k.get("flatpak"):
            out.append(("Flathub", "flatpak", "", k["flatpak"]))
        return out

    def _updates_strip(self, u) -> Gtk.Widget:
        """The Updates strip (user 12-09), everything centred: the title, the number, a line, and below them a
        tile per source (logo, count, name) - firmware too. Up to date: the same, without tiles. A click opens
        Updates (only firmware waiting: Firmware)."""
        from plundergear import drydock
        fw = self._firmware_count()
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_can_focus(False)
        offline = bool(getattr(getattr(self, "cargo", None), "update_error", "")) and not u
        for c in ("app-card", "status-card", "upd-strip") + (("status-warn",) if u or fw or offline else
                                                             ("status-ok",) if u == 0 else ()):
            b.get_style_context().add_class(c)
        last = drydock.last_upgrade_known()
        if u is None:
            big, note, css = "Checking…", "Asking every source", ""
        elif u:
            big, note, css = f"{u} waiting", ("Click to install it" if u == 1 else "Click to install them"), "warn"
        elif fw:
            big, note, css = ("One firmware update" if fw == 1 else f"{fw} firmware updates"), \
                ("Click to see it" if fw == 1 else "Click to see them"), "warn"
        elif offline:                                    # nothing answered: not "up to date" (test 12-09)
            big, note, css = "Couldn't check", "No internet? Updates weren't checked", "warn"
        else:
            big, css = "Up to date", "ok"
            note = "Nothing to install"
        if last is None and not getattr(self, "_last_busy", False):
            # pacman's log changed since it was worked out: worked out away from the window, then shown
            self._last_busy = True

            def work():
                drydock.last_upgrade()

                def done():
                    self._last_busy = False
                    if drydock.last_upgrade_known() is not None:
                        self._fill_status()
                    return False
                GLib.idle_add(done)
            threading.Thread(target=work, daemon=True).start()
        when = ""                                     # user 12-09: said with updates waiting too
        if last:
            days = int((time.time() - last) // 86400)
            when = ("Last full update today" if days < 1 else "Last full update yesterday" if days == 1
                    else f"Last full update {days} days ago")
        if u == 0 and not fw and when:
            note = when

        def head():
            top = Gtk.Box(spacing=8)
            img = Gtk.Image.new_from_icon_name("software-update-available-symbolic", Gtk.IconSize.MENU)
            img.set_pixel_size(16)
            img.get_style_context().add_class("card-icon")
            top.pack_start(img, False, False, 0)
            top.pack_start(_label("UPDATES", "card-title"), False, False, 0)
            return top
        counts = self._update_counts() if u else []
        if not (counts and sum(c[3] for c in counts) == u):
            counts = []
        if fw:
            counts.append(("Firmware", "firmware", "", fw))          # user 12-09: BIOS, SSD... (fwupd)
        if not counts:
            # nothing (or only a count) waiting: one low line, centred - the title, the word, when
            line = Gtk.Box(spacing=14)
            line.set_halign(Gtk.Align.CENTER)
            line.pack_start(head(), False, False, 0)
            bl = _label(big, "upd-strip-mid " + css)
            line.pack_start(bl, False, False, 0)
            nl = _label(note, "card-note")
            nl.set_valign(Gtk.Align.CENTER)
            line.pack_start(nl, False, False, 0)
            for w in line.get_children():
                w.set_valign(Gtk.Align.CENTER)
            b.get_style_context().add_class("upd-strip-flat")
            b.add(line)
        else:
            # user 12-09 (too much empty room): the whole width in equal parts - the summary first, then a tile
            # per source; more than four sources: the tiles in two rows next to the summary
            from plundergear.sources_window import _logo
            per = len(counts) if len(counts) <= 4 else -(-len(counts) // 2)
            grid = Gtk.Grid()
            grid.set_column_homogeneous(True)
            grid.set_column_spacing(8)
            grid.set_row_spacing(8)
            rows = -(-len(counts) // per)
            summ = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            summ.set_valign(Gtk.Align.CENTER)
            summ.set_halign(Gtk.Align.CENTER)
            hb = head()
            hb.set_halign(Gtk.Align.CENTER)
            summ.pack_start(hb, False, False, 0)
            for text, cls in ((big, "upd-strip-big " + css), (note, "card-note")) + \
                    (((when, "card-note upd-when"),) if when else ()):
                lb = _label(text, cls, xalign=0.5)
                lb.set_halign(Gtk.Align.CENTER)
                lb.set_justify(Gtk.Justification.CENTER)
                lb.set_line_wrap(True)
                summ.pack_start(lb, False, False, 0)
            grid.attach(summ, 0, 0, 1, rows)
            for i, (name, kind, repo, n) in enumerate(counts):
                tile = Gtk.Box(spacing=10)
                tile.get_style_context().add_class("upd-tile")
                inner = Gtk.Box(spacing=10)
                inner.set_halign(Gtk.Align.CENTER)
                if kind == "firmware":
                    pic = icons.lucide("cpu", 28)
                    pic.set_size_request(40, 32)
                    inner.pack_start(pic, False, False, 0)
                else:
                    inner.pack_start(_logo(kind, repo), False, False, 0)
                tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                tb.set_valign(Gtk.Align.CENTER)
                tb.pack_start(_label(Raw(str(n)), "upd-tile-num"), False, False, 0)
                nm = _label(name, "card-note")
                nm.set_ellipsize(Pango.EllipsizeMode.END)
                tb.pack_start(nm, False, False, 0)
                inner.pack_start(tb, False, False, 0)
                tile.pack_start(inner, True, True, 0)
                tile.set_hexpand(True)
                cell = tile
                if kind == "firmware" and u:          # its own place: the Firmware tab (the strip opens Updates)
                    cell = Gtk.EventBox()
                    cell.set_tooltip_text(tr("Open Firmware"))
                    cell.connect("button-release-event", lambda *_: self.goto("drydock", "firmware") or True)
                    cell.connect("button-press-event", lambda *_: True)
                    cell.add(tile)
                cell.set_hexpand(True)
                grid.attach(cell, 1 + i % per, i // per, 1, 1)
            b.add(grid)
        b.connect("clicked", lambda *_: self.goto("drydock", "updates" if u or not fw else "firmware"))
        return b

    def _snap_line(self, short: bool = False) -> str:
        """On -> "Last one: today 14:04" once Dry dock has read them (user 12-09); short: "Today 14:04"."""
        when = getattr(self, "last_snap", 0.0)
        if not when:
            return "On"
        # the clock time, not "just now" (user 12-09: 12:58 read as just now at 13:36)
        hm = time.strftime("%H:%M", time.localtime(when))
        day = time.strftime("%Y-%m-%d", time.localtime(when))
        if day == time.strftime("%Y-%m-%d"):
            return f"Today {hm}" if short else f"Last one: today {hm}"
        if day == time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400)):
            return f"Yesterday {hm}" if short else f"Last one: yesterday {hm}"
        return Raw(day) if short else f"Last one: {day}"

    # ---------------------------------------------------------------- the new cards (user 12-09)
    def _new_cards(self, cards: dict):
        ex = getattr(self, "extra", None) or {}
        # temperatures: filled live by _tick (the monitor's samples)
        tv, hot = self._temps_text()
        cards["temps"] = ("temperature-normal", "TEMPERATURES", Raw(tv) if tv else "Reading…",
                          hot or "All cool", "warn" if hot else ("ok" if tv else None), "deck-live", None)
        ds = ex.get("drives")
        if ds:
            bad = [d for d in ds if d.ok is False]
            cards["drives"] = ("drive-harddisk-symbolic", "DRIVE HEALTH",
                               (f"All {len(ds)} healthy" if len(ds) > 1 else "Healthy") if not bad else
                               ("One has a problem" if len(bad) == 1 else f"{len(bad)} have a problem"),
                               "Read from the drives themselves (SMART)" if not bad else
                               Raw(tr("Look at it now: {name}").format(name=bad[0].name)),
                               "warn" if bad else "ok", "drydock", "drivehealth")
            self._extras["drives"] = (lambda small, ds=ds: None if small else self._drive_lines(ds), None)
        news = ex.get("news") or []
        if news:
            cards["archnews"] = ("news-subscribe", "ARCH NEWS",
                                 "Read before updating", Raw(news[0].title) if len(news) == 1 else
                                 Raw(tr("{title} - and {n} more").format(title=news[0].title, n=len(news) - 1)),
                                 "warn", "updates", "news")
        b = ex.get("boot")
        if b:
            cards["boot"] = ("system-reboot-symbolic", "STARTING UP", Raw(tr("Started in {s} s").format(s=round(b.total))),
                             Raw(tr("Slowest: {name} ({s} s)").format(name=b.slowest, s=f"{b.slowest_s:.1f}"))
                             if b.slowest else "", None, "fixit", "services")
            self._extras["boot"] = (lambda small, b=b: None if small else self._boot_line(b), None)
        pr = ex.get("proton")
        if pr is not None:
            if not pr.have:          # user 12-09: not everyone plays - no Proton is no problem
                cards["proton"] = ("media-playback-start-symbolic", "PROTON", "Not installed",
                                   "Only needed for Windows games", None, "gaming", "proton")
            else:
                from plundergear.proton_store import _tag_key
                # only a really newer one (one taken over from PlunderHub can be ahead of our list)
                old = [(n, a, z) for n, a, z in pr.have if _tag_key(z) > _tag_key(a)]
                shown = old[0] if old else pr.have[0]      # the one that has an update, if any (user 12-15)
                # an update says so in the big line (status cards are small: their note isn't shown)
                cards["proton"] = ("media-playback-start-symbolic", "PROTON",
                                   Raw(tr("Newer: {tag}").format(tag=old[0][2].replace("-", "\u2011")))     # the tag never
                                   if old else Raw(shown[1]),                                          # split in two
                                   Raw(shown[1]) if old else "The newest",
                                   "warn" if old else "ok", "gaming", "proton")

    HOT = {"CPU": 90, "GPU": 90, "Disk": 65}

    def _temps_text(self):
        """("CPU 50°  GPU 45°  SSD 38°", "" or what is hot) from the last sample."""
        s = getattr(self, "_last_sample", None)
        if s is None:
            return "", ""
        parts, hot = [], ""
        from plundergear import settings
        cpus = self._cpu_temps()
        pick_c = settings.get("deck_temp_cpu")           # user 12-09: several processors / cards - one is picked
        cv = dict(cpus).get(pick_c) if pick_c else None
        if cv is None:
            cv = max(v for _n, v in cpus) if cpus else s.cpu_temp
        if cv:
            parts.append(("CPU", cv))
        gs = [(g.name, g.temp) for g in (s.gpus or []) if g.temp]
        pick_g = settings.get("deck_temp_gpu")
        gv = dict(gs).get(pick_g) if pick_g else None
        if gv is None and gs:
            gv = max(v for _n, v in gs)
        if gv:
            parts.append(("GPU", gv))
        dt = [v for _n, v in self._drive_temps()]
        if dt:
            parts.append(("Disk", max(dt)))              # the hottest drive (user 12-09)
        for name, v in parts:
            if v >= self.HOT[name] and not hot:
                hot = tr("{part} is hot").format(part=tr(name))
        return "   ".join(f"{tr(n)}\u00a0{v:.0f}°" for n, v in parts), (Raw(hot) if hot else "")

    def _drive_temps(self) -> List[tuple]:
        """[(drive name, °C)] of every SSD / HDD: its own sensor (read each time), else SMART (read with Deck)."""
        from plundergear import monitor as mon
        paths = getattr(self, "_dtemp_paths", None)
        if paths is None:
            paths = {}
            for n in sorted(os.listdir("/sys/block")):
                if n.startswith(("nvme", "sd")):
                    p = mon._disk_temp_path(n)
                    if p:
                        paths[n] = p
            self._dtemp_paths = paths
        out = []
        drives = {d.dev: d for d in (getattr(self, "extra", None) or {}).get("drives") or [] if d.dev}
        for dev in sorted(set(paths) | set(drives)):
            v = None
            if dev in paths:
                try:
                    v = int(open(paths[dev]).read().strip()) / 1000
                except (OSError, ValueError):
                    v = None
            d = drives.get(dev)
            if v is None and d is not None and d.temp:
                v = float(d.temp)
            if v is not None:
                name = d.name if d is not None else dev
                out.append((name, v))
        return out

    def _cpu_temps(self) -> List[tuple]:
        """[(name, °C)] of every processor's sensor - a computer with two has two (k10temp / coretemp each)."""
        paths = getattr(self, "_cpu_paths", None)
        if paths is None:
            import glob
            paths = []
            for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
                try:
                    name = open(os.path.join(hw, "name")).read().strip()
                except OSError:
                    continue
                if name not in ("k10temp", "zenpower", "coretemp"):
                    continue
                for i in range(1, 12):
                    try:
                        label = open(os.path.join(hw, f"temp{i}_label")).read().strip()
                    except OSError:
                        label = ""
                    p = os.path.join(hw, f"temp{i}_input")
                    if label in ("Tctl", "Tdie", "Package id 0", "") and os.path.exists(p):
                        paths.append(p)
                        break
            self._cpu_paths = paths
        out = []
        for i, p in enumerate(paths):
            try:
                out.append((tr("Processor {n}").format(n=i + 1) if len(paths) > 1 else tr("Processor"),
                            int(open(p).read().strip()) / 1000))
            except (OSError, ValueError):
                pass
        return out

    def _temps_pick(self, key: str, name: str):
        from plundergear import settings
        settings.set(key, name)
        if getattr(self, "_pop", None) is not None:
            self._pop.popdown()
        lbl = getattr(self, "_temps_lbl", None)
        tv, _hot = self._temps_text()
        if lbl is not None and tv:
            lbl.set_text(tv)

    def _temps_menu(self, anchor):
        """Every temperature PlunderGear reads (user 12-09): the processor, each graphics card, each drive."""
        s = getattr(self, "_last_sample", None)
        rows = []
        group = {"box": None}

        def head(icon, title):
            """A group: its picture and name, a line between groups (user 12-09: easier to read)."""
            if rows:
                sep = Gtk.Separator()
                sep.get_style_context().add_class("temp-sep")
                rows.append(sep)
            h = Gtk.Box(spacing=8)
            h.pack_start(icons.lucide(icon, 16), False, False, 0)
            h.pack_start(_label(title, "card-title"), False, False, 0)
            rows.append(h)
            g = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            g.set_margin_start(24)
            rows.append(g)
            group["box"] = g

        def add(name, v, hot):
            r = Gtk.Box(spacing=24)
            n = _label(name, "card-note")
            n.set_ellipsize(Pango.EllipsizeMode.END)
            r.pack_start(n, True, True, 0)
            lvl = "temp-hot" if v >= hot else "temp-warm" if v >= hot - 15 else "temp-cool"
            r.pack_end(_label(Raw(f"{v:.0f} °C"), "temp-val " + lvl), False, False, 0)
            group["box"].pack_start(r, False, False, 0)
        cpus = self._cpu_temps()
        if cpus or (s is not None and s.cpu_temp):
            head("cpu", "Processor")
            if len(cpus) > 1:
                for name, v in cpus:
                    add(Raw(name), v, self.HOT["CPU"])
            else:                                         # one processor: no name twice
                add("Chip", cpus[0][1] if cpus else s.cpu_temp, self.HOT["CPU"])
        gpus = [g for g in ((s.gpus if s is not None else []) or []) if g.temp or g.temp_hot or g.temp_mem]
        for g in gpus:
            head("monitor", Raw(g.name))
            if g.temp:
                add("Chip", g.temp, self.HOT["GPU"])
            if g.temp_hot:
                add("Hottest spot", g.temp_hot, 105)
            if g.temp_mem:
                add("Video memory", g.temp_mem, 100)
        mods = (s.modules if s is not None else []) or []
        if mods:
            head("memory-stick", "Memory")
            for i, v in enumerate(mods):
                add(Raw(tr("Module {n}").format(n=i + 1)), v, 80)
        drv = self._drive_temps()
        if drv:
            head("hard-drive", "Drives")
            for name, v in drv:
                add(Raw(name), v, self.HOT["Disk"])
        if not rows:
            rows.append(_label("No sensor answered.", "card-note"))
        # more than one processor / graphics card: which one the card shows (user 12-09)
        from plundergear import settings
        gnames = [g.name for g in (s.gpus if s is not None else []) or [] if g.temp]
        for key, names, what in (("deck_temp_cpu", [n for n, _v in cpus], "Processor on the card"),
                                  ("deck_temp_gpu", gnames, "Graphics card on the card")):
            if len(names) < 2:
                continue
            cur = settings.get(key) if settings.get(key) in names else None
            rows.append(_label(what, "card-title"))
            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_max_children_per_line(3)
            flow.set_column_spacing(6)
            flow.set_row_spacing(6)
            for n in [None] + names:
                b = Gtk.Button(label=tr("The hottest") if n is None else n)
                b.set_can_focus(False)
                b.get_style_context().add_class("chip")
                if n == cur:
                    b.get_style_context().add_class("chip-on")
                b.connect("clicked", lambda _b, k=key, n=n: self._temps_pick(k, n))
                flow.add(b)
            rows.append(flow)
        self._popover(anchor, [], "Open Right now", self._to_live, lines=rows)

    def _live_temps(self, s):
        """Every few seconds: the Temperatures card's numbers (only its label; the card turns warn if hot)."""
        self._last_sample = s
        lbl = getattr(self, "_temps_lbl", None)
        if lbl is None or lbl.get_parent() is None:
            return
        tv, hot = self._temps_text()
        if tv:
            lbl.set_text(tv)
        card = getattr(self, "_temps_card", None)
        if card is not None and bool(hot) != getattr(self, "_temps_hot", False):
            self._temps_hot = bool(hot)
            self._fill_status()

    def _drive_lines(self, ds) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for d in ds[:4]:
            r = Gtk.Box(spacing=8)
            n = _label(Raw(d.name), "card-note")
            n.set_ellipsize(Pango.EllipsizeMode.END)
            r.pack_start(n, True, True, 0)
            r.pack_end(_label("HEALTHY" if d.ok else "PROBLEM" if d.ok is False else "NOT KNOWN",
                              "src-tag " + ("src-tag-on" if d.ok else "src-tag-warn" if d.ok is False else "")),
                       False, False, 0)
            box.pack_start(r, False, False, 0)
        return box

    def _boot_line(self, b) -> Gtk.Widget:
        names = {"firmware": "BIOS", "loader": "Boot menu", "kernel": "Kernel", "initrd": "Start-up files",
                 "userspace": "System"}
        txt = " · ".join(f"{tr(names.get(w, w))} {s:.0f} s" for w, s in b.parts if s >= 0.5)
        lb = _label(Raw(txt), "card-note upd-when", wrap=True)
        return lb

    # ---------------------------------------------------------------- the cards' own parts (user 12-09)
    def _snap_stale(self) -> bool:
        """Old = the newest one is more than a week old - nothing else (user 12-09: updates take their own)."""
        when = getattr(self, "last_snap", 0.0)
        return bool(when) and time.time() - when > 7 * 86400

    def _snap_note(self) -> str:
        when = getattr(self, "last_snap", 0.0)
        if when and self._snap_stale():
            return "The last one is over a week old"
        return "A bad update can be undone"

    def _check_texts(self):
        """(value, note) of the Gaming check-up card: how many passed, the first problem and how many more."""
        if self.checkup is None:
            return "—", "Drivers and settings"
        total, bad = getattr(self, "check_res", (0, []))
        if not total:
            return (f"{self.checkup} to fix" if self.checkup else "All good"), \
                ("One click fixes them in Gaming" if self.checkup else "Drivers and settings are fine")
        value = Raw(f"{total - len(bad)}/{total} " + tr("OK"))
        if not bad:
            return value, "Drivers and settings are fine"
        first = tr(bad[0])
        if len(bad) == 1:
            return value, Raw(first)
        return value, Raw(tr("{first} - and {n} more").format(first=first, n=len(bad) - 1))

    @staticmethod
    def _find_value(card: Gtk.Widget):
        """The value label of a status card (card-value / card-value-sm)."""
        stack = [card]
        while stack:
            w = stack.pop(0)
            if isinstance(w, Gtk.Label):
                ctx = w.get_style_context()
                if ctx.has_class("card-value") or ctx.has_class("card-value-sm"):
                    return w
            if isinstance(w, Gtk.Container):
                stack.extend(w.get_children())
        return None

    def _to_live(self):
        """The Temperatures card: scrolls Deck to Right now (the live monitor)."""
        sw = self.widget if isinstance(self.widget, Gtk.ScrolledWindow) else None
        target = getattr(self, "live_title", None)
        if sw is not None and target is not None:
            ok, _x, y = target.translate_coordinates(sw.get_child(), 0, 0)
            if ok:
                sw.get_vadjustment().set_value(max(0, y - 10))

    def _card_button(self, text: str, icon: str, cb, small: bool = False, words: bool = False) -> Gtk.Widget:
        """A button on a card; on a small card only its icon, at the right of the title (words: its text too -
        user 12-09: Clean now)."""
        b = Gtk.Button()
        b.set_can_focus(False)
        b.get_style_context().add_class("chip")
        b.get_style_context().add_class("card-action")
        row = Gtk.Box(spacing=6)
        row.pack_start(icons.lucide(icon, 14), False, False, 0)
        if small and not words:
            b.get_style_context().add_class("card-action-icon")
            b.set_tooltip_text(tr(text))
        else:
            bl = _label(text, "")
            bl.set_ellipsize(Pango.EllipsizeMode.NONE)          # never cut (user 12-09)
            row.pack_start(bl, False, False, 0)
        b.add(row)
        b.set_halign(Gtk.Align.START)
        b.connect("clicked", lambda w: cb(w))
        return b

    def _snap_click(self, btn):
        btn.set_sensitive(False)
        for c in btn.get_child().get_children():
            if isinstance(c, Gtk.Label):
                c.set_text(tr("Taking it…"))
        self.snap_now()

    def _clean_click(self, _btn):
        self.clean_now(self.clean_items)

    def _space_bar(self, used: int, total: int, cleanable: int) -> Gtk.Widget:
        """A thin bar: the whole drive, the used part, and at its end what Clean-up can free (user 12-09)."""
        da = Gtk.DrawingArea()
        da.set_size_request(-1, 8)
        da.get_style_context().add_class("space-bar")
        frac_u = max(0.0, min(1.0, used / total)) if total else 0
        frac_c = max(0.0, min(frac_u, cleanable / total)) if total else 0

        def rgb(hexs, a=1.0):
            h = hexs.lstrip("#")
            return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)

        def draw(w, cr):
            W, H = w.get_allocated_width(), w.get_allocated_height()
            r = H / 2
            cr.new_sub_path()                              # the rounded bar: everything is drawn inside it
            cr.arc(r, r, r, 1.5708, 4.7124)
            cr.arc(W - r, r, r, -1.5708, 1.5708)
            cr.close_path()
            cr.clip()
            cr.set_source_rgba(1, 1, 1, 0.08)              # free
            cr.paint()
            cr.rectangle(0, 0, W * frac_u, H)              # used
            cr.set_source_rgba(*rgb(theme.P["accent"], 0.85))
            cr.fill()
            if frac_c > 0.002 or cleanable >= 100e6:       # its end: what Clean-up frees (seen from 100 MB)
                cw = max(W * frac_c, 4)
                cr.rectangle(W * frac_u - cw, 0, cw, H)
                cr.set_source_rgba(*rgb(theme.P.get("warn", "#f0b429"), 0.95))
                cr.fill()
            return False
        da.connect("draw", draw)
        return da

    def _popover(self, anchor: Gtk.Widget, rows, open_text, open_cb, lines=()):
        """A card's small menu: rows of (title, note, on, switched(want)) with a switch each, then a button to
        the page; or (lines) plain lines - the Temperatures card."""
        pop = Gtk.Popover.new(anchor)
        pop.set_position(Gtk.PositionType.BOTTOM)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)
        for title, note, on, cb in rows:
            head = Gtk.Box(spacing=16)
            tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tb.pack_start(_label(title, "card-value-sm"), False, False, 0)
            if note:
                tb.pack_start(_label(note, "card-note", wrap=True, chars=34), False, False, 0)
            head.pack_start(tb, True, True, 0)
            sw = Gtk.Switch()
            sw.set_active(on)
            sw.set_valign(Gtk.Align.CENTER)

            def flip(s, _p, on=on, cb=cb):
                if s.get_active() != on:
                    pop.popdown()
                    GLib.idle_add(lambda: cb(s.get_active()) and False)
            sw.connect("notify::active", flip)
            head.pack_end(sw, False, False, 0)
            box.pack_start(head, False, False, 0)
        for ln in lines:
            box.pack_start(ln, False, False, 0)
        link = Gtk.Button(label=tr(open_text))
        link.get_style_context().add_class("chip")
        link.set_halign(Gtk.Align.START)
        link.connect("clicked", lambda *_: (pop.popdown(), open_cb()))
        box.pack_start(link, False, False, 0)
        pop.add(box)
        box.show_all()
        self._pop = pop

        def closed(*_):
            if getattr(self, "_refill_later", False):
                self._refill_later = False
                GLib.idle_add(lambda: self._fill_status() and False)
        pop.connect("closed", closed)
        pop.popup()
        shot = os.environ.get("PLUNDERGEAR_DECK_MENU_SHOT")      # dev aid: the menu drawn to a picture
        if shot:
            def save():
                import cairo
                a = pop.get_allocation()
                s = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(a.width, 1), max(a.height, 1))
                c = cairo.Context(s)
                c.set_source_rgb(.06, .16, .16)
                c.paint()
                pop.draw(c)
                s.write_to_png(shot)
                return False
            GLib.timeout_add(1200, save)
        return pop

    def _tweaks_menu(self, anchor):
        rec = (getattr(self, "marks", None) or {}).get("tweaks_rec") or []
        on = sum(1 for _i, o in rec if o)

        def switch(want):
            changes = {i: True for i, o in rec if not o} if want else {i: False for i, o in rec if o}
            if changes:
                self.tweaks_apply(changes)
        self._popover(anchor, [("Recommended settings",
                                (f"{on} of {len(rec)} are on." if on < len(rec) else f"All {len(rec)} are on.") + " " +
                                tr("Switching asks once and shows exactly what changes."),
                                on == len(rec), switch)],
                      "Open Tweaks", lambda: self.goto("rigging", "tweaks"))

    def _mic_menu(self, anchor):
        """Both microphone settings, each with its switch (user 12-09)."""
        mark = (getattr(self, "marks", None) or {}).get("microphone") or ("mic2", False, False)
        filt_on, guard_on = bool(mark[1]), bool(mark[2])

        def run(fn):
            def done(err):
                if err:                        # parts to install / no microphone known: its page does it
                    self.goto("rigging", "microphone")
                self._remark()
                return False
            threading.Thread(target=lambda: GLib.idle_add(done, fn()), daemon=True).start()

        def filt(want):
            from plundergear import microphone as mc

            def work():
                st = mc.state()
                if want:
                    if mc.missing_all():
                        return "parts"
                    mic = st.filter_mic if st.filter_mic and st.filter_mic != mc.FILTER_NODE else ""
                    return mc.filter_on(mic, mc.saved_tune()) if mic else "nomic"
                return mc.filter_off(st.filter_mic) or ""
            run(work)

        def guard(want):
            from plundergear import microphone as mc
            run(lambda: mc.guard_set(want) or "")
        self._popover(anchor, [("Noise filter", "Keyboard, fan and room noise gone, in every program", filt_on, filt),
                               ("Nobody turns it down", "Programs can't lower it - only you can", guard_on, guard)],
                      "Open Settings", lambda: self.goto("rigging", "microphone"))

    def set_snaps(self, st):
        """Dry dock read the snapshots: the card says when the last one was taken (user 12-09)."""
        when = 0.0
        for s in (getattr(st, "snapshots", None) or []):
            try:
                when = max(when, time.mktime(time.strptime(s.date[:16], "%Y-%m-%d %H:%M")))
            except (ValueError, TypeError):
                continue
        if when != getattr(self, "last_snap", 0.0):
            self.last_snap = when
            if self.info is not None:
                self._fill_status()

    def set_firmware(self, n: int):
        """Firmware updates fwupd offers (user 12-09: on the Updates strip too)."""
        if n != getattr(self, "firmware", 0):
            self.firmware = n
            if self.info is not None:
                self._fill_status()

    def _firmware_count(self) -> int:
        fake = os.environ.get("PLUNDERGEAR_FAKE_DECK_FIRMWARE")      # dev aid: how many
        return int(fake) if fake else getattr(self, "firmware", 0)

    def _hist(self, what: str, kind: str):
        if getattr(self, "history_for", None):
            self.history_for(what, kind)
        self.goto("drydock", "history")

    def set_updates(self, n: int, kinds: Optional[Dict[str, int]] = None):
        """From Dry dock's update check (it runs anyway). kinds: {pacman / aur / flatpak: how many} (user 12-09)."""
        self.update_kinds = dict(kinds or {})
        self.updates = 27 if os.environ.get("PLUNDERGEAR_FAKE_DECK") == "need" else n
        fake = os.environ.get("PLUNDERGEAR_FAKE_DECK_UPDATES", "")
        if fake:
            self.updates = sum(int(x.split("=")[1]) for x in fake.split(",") if "=" in x)
        if self.info is not None:
            self._fill_status()

    def set_clean(self, items):
        """From the Clean-up page: its list as just measured; None: something was cleaned - measured again."""
        if items is None:
            self.to_free = None
            self._measure_clean()
            return
        self.clean_items = list(items)                                   # Deck's "Clean now" (user 12-09)
        n = sum(i.size for i in items if i.default and i.size > 0)      # what Clean-up has ticked at first
        if n != self.to_free:
            self.to_free = n
            if self.info is not None:
                self._fill_status()

    def _measure_clean(self):
        """In the background, and only while Deck is on screen (a hidden one does it when it shows)."""
        if self._freeing or self.to_free is not None or self.info is None or not self.info.systemd \
                or not self.widget.get_mapped():
            return
        self._freeing = True

        def work():
            from plundergear import drydock
            try:
                items = drydock.measure()
            except Exception:                        # noqa: BLE001 - the card then only leads to the page
                items = []
            GLib.idle_add(done, items)

        def done(items):
            self._freeing = False
            self.set_clean(items)
            return False
        threading.Thread(target=work, daemon=True).start()

    def set_fixes(self, n: int, tab: str):
        """Fix it's number on the sidebar (First aid, services, settings files)."""
        if (n, tab) != self.fixes:
            self.fixes = (n, tab)
            if self.info is not None:
                self._fill_status()

    # ------------------------------------------------------------ page
    def _show(self, info: sysinfo.SystemInfo, todo, snap):
        fake = os.environ.get("PLUNDERGEAR_FAKE_DECK", "")    # dev aid: need / nosystemd / foreign
        if fake == "need":
            todo, snap, self.updates = 3, False, 27
        elif fake in ("nosystemd", "foreign"):
            info.systemd = fake != "nosystemd"
            info.arch_family = fake != "foreign"
            info.is_kde = fake != "foreign"
        self.info, self.checkup, self.snap_on = info, todo, snap
        self._read_at = time.monotonic()
        self.refresh_btn.set_sensitive(True)
        if getattr(self, "_stale", False) and self.widget.get_mapped():
            GLib.idle_add(lambda: (self._reload_if_stale(), False)[1])     # a job ended while this read ran
        for c in self.body.get_children():
            self.body.remove(c)
        ok = info.arch_family and info.is_kde and info.systemd
        plasma = f"KDE Plasma {info.plasma_version}" if info.is_kde and info.plasma_version else (info.desktop or "")
        # Plasma's version is a chip on the hero now (user 12-09): here the graphics card instead
        gpu = info.gpus[0]["name"] if info.gpus and info.is_kde and info.plasma_version else ""
        self.subtitle.set_text(" · ".join(x for x in (info.os_name, plasma if not gpu else "",
                                                      (info.session or "").capitalize(), gpu) if x))

        # what needs you - user 12-06 (idea 2): on the PlunderOS storm, like the About banner
        self.body.pack_start(self._storm_hero(info, ok), False, False, 0)
        self.lay = deck_layout.load()
        if self.editing:
            self.body.pack_start(self._edit_bar(), False, False, 0)
        # the status cards: the three helpers people come for + what needs a look
        self.status_holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.status = None
        self.body.pack_start(self.status_holder, False, False, 0)
        if not info.systemd:                 # Artix: those pages are off - no cards that lead to them
            self.status_holder.set_no_show_all(True)
        self._fill_status()

        # live monitor
        live = self.lay["live"]
        shown = [i for i in live["order"] if self.editing or i not in live["hidden"]]
        if shown:
            self.live_title = _label("Right now", "section-title")
            head = Gtk.Box(spacing=14)
            head.pack_start(self.live_title, False, False, 0)
            head.pack_start(self._size_chips(), False, False, 0)
            from plundergear import desk_widgets
            if desk_widgets.on_kde() and not self.editing:          # user 12-09: one button, with its name
                wb = Gtk.Button()
                wb.set_can_focus(False)
                wb.get_style_context().add_class("chip")
                wb.get_style_context().add_class("card-action")
                wr = Gtk.Box(spacing=6)
                wr.pack_start(icons.lucide("layout-dashboard", 14), False, False, 0)
                wr.pack_start(_label("Widgets", ""), False, False, 0)
                wb.add(wr)
                wb.set_valign(Gtk.Align.CENTER)
                wb.set_tooltip_text(tr("Put Right now's cards on the desktop as widgets"))
                wb.connect("clicked", lambda *_: self._open_widgets())
                head.pack_start(wb, False, False, 0)
            self.body.pack_start(head, False, False, 0)
        names = [g["name"] for g in info.gpus]
        self.sampler = monitor.Sampler(names)
        self.sampler.sample()
        self._max: Dict[str, float] = {}
        self.gauges: Dict[str, GaugeCard] = {}
        self.meters: Dict[str, Meter] = {}
        self.minis: Dict[str, MiniTile] = {}
        self.proc_rows = []
        gpu_keys = [f"gpu{i}" for i in range(max(1, len(names)))]
        items = []                           # (layout id, widget, wide)
        for cid in shown:
            w, wide = self._live_widgets(cid, info, names, gpu_keys)
            if w is not None:                # every graphics card hidden one by one: no empty place
                items.append((cid, w, wide))
        if self.editing:
            grid = deck_layout.EditGrid(4, not live["small"], lambda order: self._new_order("live", order))
            grid.set_items([(cid, self._maybe_edit(w, "live", cid, grid), wide) for cid, w, wide in items])
            self.body.pack_start(grid, False, False, 0)
        elif live["small"]:
            flow = Gtk.FlowBox()
            self._flow_setup(flow, 4)
            for cid, w, _wide in items:
                self._flow_add(flow, self._maybe_edit(w, "live", cid))
            self.body.pack_start(flow, False, False, 0)
        else:
            # large: processor, graphics and memory across the whole width, the others two side by side
            # (one under the other on a narrow window)
            rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            pair = None
            for cid, w, wide in items:
                w = self._maybe_edit(w, "live", cid)
                if wide:
                    if pair is not None and len(pair.cells) == 1:
                        pair.keep_place()
                    pair = None
                    rows.pack_start(w, False, False, 0)
                elif pair is None or len(pair.cells) == 2:
                    pair = Cols(2, spacing=14)
                    pair.add_cell(w)
                    rows.pack_start(pair, False, False, 0)
                else:
                    pair.add_cell(w)
            if pair is not None and len(pair.cells) == 1:
                pair.keep_place()
            self.body.pack_start(rows, False, False, 0)

        # the details
        ship_hidden = "ship" in self.lay["ship"]["hidden"]
        self.uptime_lbl = None
        if self.editing or not ship_hidden:
            title = Gtk.Box(spacing=10)
            title.pack_start(_label("The ship", "section-title"), False, False, 0)
            self.body.pack_start(title, False, False, 0)
            self.body.pack_start(self._maybe_edit(self._details(info), "ship", "ship"), False, False, 0)
        self.body.show_all()
        self._start()
        self._tick()
        self.to_free = None                          # Refresh measures it again
        self._measure_clean()
        return False

    def _storm_hero(self, info: sysinfo.SystemInfo, ok: bool) -> Gtk.Widget:
        """The top card: the storm picture, the verdict, a line on what waits, a few chips about the ship and
        a button straight to the first thing that needs you."""
        from pathlib import Path
        from plundergear.welcome_art import StormBackdrop
        backdrop = StormBackdrop(Path(__file__).resolve().parent / "assets" / "about-banner.jpg", "left",
                                 focus_y=0.45)
        self._storm = backdrop                          # kept alive with the card
        hero = Gtk.Box(spacing=18)
        hero.set_app_paintable(True)
        hero.connect("draw", lambda w, cr: self._paint_storm(w, cr, ok))
        hero.get_style_context().add_class("deck-storm")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        texts.set_valign(Gtk.Align.CENTER)
        self.hero_title = _label("Ready to sail" if ok else "Not the waters we know", "hero-title", wrap=True)
        texts.pack_start(self.hero_title, False, False, 0)
        self._hero_warn = False
        self.hero_line = _label("", "deck-storm-line", wrap=True)
        self.hero_line.set_max_width_chars(58)          # stays on the dark left side, off the bright ship
        texts.pack_start(self.hero_line, False, False, 0)
        self.hero_chips = wrap(8)                       # the chips go on a new line when narrow
        self.hero_chips.set_halign(Gtk.Align.START)
        self.hero_chips.set_margin_top(6)
        texts.pack_start(self.hero_chips, False, False, 0)
        hero.pack_start(texts, False, False, 0)         # its natural width: the line's 58 characters
        self.hero_btn = Gtk.Button(label="Take the helm")
        self.hero_btn.get_style_context().add_class("accent")
        self.hero_btn.set_valign(Gtk.Align.CENTER)
        self.hero_btn.set_no_show_all(True)
        self.hero_btn.connect("clicked", lambda *_: self.goto(*self._hero_goal) if self._hero_goal else None)
        self._hero_goal = None
        hero.pack_end(self.hero_btn, False, False, 0)
        return hero

    def _paint_storm(self, w, cr, ok: bool):
        self._storm.paint(w, cr)
        # not our waters: the storm turns red; something waits for you: a light amber
        tint = (0.9, 0.33, 0.29, 0.30) if not ok else (0.94, 0.71, 0.16, 0.20) if self._hero_warn else None
        if tint:
            import cairo
            from plundergear.welcome_art import _rounded
            ww, hh = w.get_allocated_width(), w.get_allocated_height()
            _rounded(cr, 0, 0, ww, hh, 18)
            g = cairo.LinearGradient(0, 0, ww, 0)
            g.add_color_stop_rgba(0, *tint)
            g.add_color_stop_rgba(1, *tint[:3], tint[3] / 6)
            cr.set_source(g)
            cr.fill()
        return False

    def _hero_chip(self, text: str, warn: bool = False, go=None, tip: str = ""):
        """A version chip; go(): where a click takes (user 12-09)."""
        if go is None:
            wrap_add(self.hero_chips, _label(text, "storm-chip" + (" storm-chip-warn" if warn else "")))
            return
        b = Gtk.Button(label=tr(text))
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_can_focus(False)
        for c in ("storm-chip", "storm-chip-btn") + (("storm-chip-warn",) if warn else ()):
            b.get_style_context().add_class(c)
        if tip:
            b.set_tooltip_text(tr(tip))
        b.connect("clicked", lambda *_: go())
        wrap_add(self.hero_chips, b)

    def _fill_hero(self, need, goal):
        """need: the waiting cards' names; goal: (page, tab) of the first one."""
        info = self.info
        if info is None or getattr(self, "hero_chips", None) is None:
            return
        self.hero_chips.clear()
        works = info.arch_family and info.is_kde and info.systemd
        if works:
            self._hero_chip(f"Kernel {info.kernel.split('-')[0]}" if info.kernel else "Kernel unknown",
                            go=lambda: self.goto("rigging", "kernels"), tip="Open Kernels")
            # user 12-09: the versions that matter (snapshots on / off is the card's) - Plasma, the graphics driver;
            # a click shows what changed in them (History with only those packages)
            if info.plasma_version:
                self._hero_chip(f"KDE Plasma {info.plasma_version}", go=lambda: self._hist("KDE Plasma", "plasma"),
                                tip="When it changed")
            if info.gpu_driver:
                kind = "nvidia" if info.gpu_driver.startswith("NVIDIA") else "mesa"
                name = info.gpu_driver.split()[0]
                self._hero_chip(Raw(info.gpu_driver), go=lambda: self._hist(name, kind), tip="When it changed")
            # user 12-09: no "Updated ..." chip any more - the Updates strip right under says it all
        self.hero_chips.show_all()
        self._hero_goal = goal if (works and need) else None
        if works:
            warn = bool(need)
            self.hero_title.set_text(("One thing needs you" if len(need) == 1 else "A few things need you") if warn
                                     else "Ready to sail")
            if warn != self._hero_warn:
                self._hero_warn = warn
                self.hero_title.get_parent().get_parent().queue_draw()
        self.hero_btn.set_visible(self._hero_goal is not None)

    # ------------------------------------------------------------ layout (Edit)
    def _open_widgets(self):
        """Right now -> Widgets: put cards on the desktop and look after them (user 12-09)."""
        from plundergear.desk_widgets_window import WidgetsWindow
        names = [g["name"] for g in (self.info.gpus if self.info else [])]
        WidgetsWindow(self.widget.get_toplevel(), names, getattr(self, "cargo", None), self._switch_on_drivetemp)

    def _live_widgets(self, cid, info, names, gpu_keys):
        """(widget, wide) of one Right now item - large or small as the layout says."""
        small = self.lay["live"]["small"]
        if cid == "cpu":
            if small:
                self.minis["cpu"] = MiniTile("cpu", "PROCESSOR")
                return self.minis["cpu"].widget, False
            cpu_name = " ".join(w for w in (info.cpu or "").replace("Processor", "").split()
                                if not w.endswith("-Core")) or "Processor"
            self.cores = CoreBars(GaugeCard.BAND)
            self.gauges["cpu"] = GaugeCard("cpu", "PROCESSOR", cpu_name, "LOAD", band=self.cores)
            return self.gauges["cpu"].widget, True
        if cid == "gpu":
            # every graphics card together: one place in the order (two cards = one under the other)
            cards = []
            off = self.lay["live"].get("gpu_hidden", [])
            for i, k in enumerate(gpu_keys):
                title = "GRAPHICS" if len(names) < 2 else f"GRAPHICS {i + 1}"
                name = (names or ["Graphics"])[i]
                gone = len(names) > 1 and name in off       # user 12-02: one card of several can be hidden
                if gone and not self.editing:
                    continue
                if small:
                    self.minis[k] = MiniTile("gpu", title)
                    w = self.minis[k].widget
                else:
                    self.gauges[k] = GaugeCard("gpu", title, name, "LOAD")
                    w = self.gauges[k].widget
                if self.editing and len(names) > 1:          # its own eye, inside the graphics group
                    w = deck_layout.editable(w, "live", name, gone, lambda _s, n: self._toggle_gpu(n))
                cards.append(w)
            if not cards:
                return None, False
            if len(cards) == 1:
                return cards[0], not small
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            for c in cards:
                box.pack_start(c, True, True, 0)
            return box, not small
        if cid == "mem":
            if small:
                self.minis["mem"] = MiniTile("memory", "MEMORY")
                return self.minis["mem"].widget, False
            self.gauges["mem"] = GaugeCard("memory", "MEMORY", f"{human_size(info.ram_bytes)} installed", "USED")
            return self.gauges["mem"].widget, True
        if cid in ("net", "disk"):
            title = "NETWORK" if cid == "net" else "DRIVES"
            icon = "network" if cid == "net" else "drive"
            if small:
                self.minis[cid] = MiniTile(icon, title, colours=("accent", "warn"), fixed_max=None, pair=True)
                return self.minis[cid].widget, False
            self.meters[cid] = Meter(icon, title, colours=("accent", "warn"), fixed_max=None,
                                     pair=("Download", "Upload") if cid == "net" else ("Reading", "Writing"),
                                     button=("Addresses", self._open_network) if cid == "net"
                                     else ("Every drive", self._open_drives))
            return self.meters[cid].widget, False
        if cid == "procs":
            return self._procs_card(3 if small else 6, small), False
        if cid == "space":
            return self._space_card(3 if small else 6), False
        return Gtk.Box(), False

    def _procs_card(self, n: int, small: bool) -> Gtk.Widget:
        pc = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pc.get_style_context().add_class("card")
        if small:
            pc.get_style_context().add_class("mini-card")
        pc.pack_start(_label("BUSIEST PROGRAMS", "card-title"), False, False, 0)
        for _ in range(n):
            r = Gtk.Box(spacing=10)
            name = _label("", "card-value-sm")
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_width_chars(8)
            name.set_max_width_chars(8)            # a long program name must not widen the card
            cpu = _label("", "card-note", xalign=1.0, chars=7)
            mem = _label("", "card-note", xalign=1.0, chars=9)
            bar = Gtk.LevelBar()
            bar.get_style_context().add_class("used-bar")
            bar.set_size_request(70, -1)
            bar.set_valign(Gtk.Align.CENTER)
            for off in (Gtk.LEVEL_BAR_OFFSET_LOW, Gtk.LEVEL_BAR_OFFSET_HIGH, Gtk.LEVEL_BAR_OFFSET_FULL):
                bar.remove_offset_value(off)
            r.pack_start(name, True, True, 0)
            if not small:                      # small: name + processor use only
                r.pack_start(bar, False, False, 0)
            r.pack_start(cpu, False, False, 0)
            if not small:
                r.pack_start(mem, False, False, 0)
            pc.pack_start(r, False, False, 0)
            self.proc_rows.append((name, bar, cpu, mem))
        if not small:
            pc.pack_start(_label("CPU and memory per program, all its windows together.", "card-note", wrap=True), False, False, 4)
        return pc

    def _maybe_edit(self, w: Gtk.Widget, sec: str, cid: str, grid=None) -> Gtk.Widget:
        if not self.editing:
            return w
        return deck_layout.editable(w, sec, cid, cid in self.lay[sec]["hidden"], self._toggle_card, grid,
                                    inner_eyes=(cid == "gpu" and len(getattr(self.info, "gpus", []) or []) > 1))

    @staticmethod
    def _pill_button(icon: str, text: str):
        b = Gtk.Button()
        b.set_can_focus(False)
        box = Gtk.Box(spacing=7)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        img.set_pixel_size(16)
        lbl = Gtk.Label(label=text)
        box.pack_start(img, False, False, 0)
        box.pack_start(lbl, False, False, 0)
        b.add(box)
        return b, img, lbl

    def _edit_look(self, on: bool):
        self._edit_lbl.set_text("Done" if on else "Customise")
        self._edit_img.set_from_icon_name("object-select-symbolic" if on else "document-edit-symbolic",
                                          Gtk.IconSize.BUTTON)
        self._edit_img.set_pixel_size(16)
        ctx = self.edit_btn.get_style_context()
        (ctx.add_class if on else ctx.remove_class)("pill-on")

    def _set_editing(self, on: bool):
        self.editing = on
        self._edit_look(on)
        self._rebuild()
        if not on:
            from plundergear import toast
            toast.show("Your Deck layout is saved")

    def _rebuild(self):
        """Draw Deck again from what is known (no new look-around), keeping the scroll place."""
        if self.info is None:
            return
        adj = self.widget.get_vadjustment()
        pos = adj.get_value()
        self._stop()
        self._show(self.info, self.checkup, self.snap_on)
        GLib.idle_add(lambda: (adj.set_value(min(pos, adj.get_upper() - adj.get_page_size())), False)[1])

    def _toggle_card(self, sec: str, cid: str):
        hidden = self.lay[sec]["hidden"]
        hidden.remove(cid) if cid in hidden else hidden.append(cid)
        deck_layout.save(self.lay)
        self._rebuild()

    def _toggle_gpu(self, name: str):
        off = self.lay["live"].setdefault("gpu_hidden", [])
        off.remove(name) if name in off else off.append(name)
        deck_layout.save(self.lay)
        self._rebuild()

    def _new_order(self, sec: str, order):
        """A card was dragged to a new place in edit mode: remembered (the grid shows it already)."""
        rest = [c for c in self.lay[sec]["order"] if c not in order]
        self.lay[sec]["order"] = list(order) + rest
        deck_layout.save(self.lay)

    def _set_small(self, sec: str, small: bool):
        self.lay[sec]["sized"] = True
        if self.lay[sec]["small"] != small:
            self.lay[sec]["small"] = small
            deck_layout.save(self.lay)
            self._rebuild()

    def _size_chips(self) -> Gtk.Widget:
        """Right now's Large | Small, next to its title (user 12-10: no longer in Customise's bar)."""
        grp = Gtk.Box(spacing=6)
        grp.set_valign(Gtk.Align.CENTER)
        for small, text in ((False, "Large"), (True, "Small")):
            b = Gtk.Button(label=text)
            b.set_can_focus(False)
            b.get_style_context().add_class("chip")
            b.get_style_context().add_class("card-action")      # the same letters as Widgets next to them (user 12-14)
            if self.lay["live"]["small"] == small:
                b.get_style_context().add_class("chip-on")
            b.connect("clicked", lambda _b, sm=small: self._set_small("live", sm))
            grp.pack_start(b, False, False, 0)
        return grp

    def _reset_layout(self):
        deck_layout.reset()
        self._rebuild()
        from plundergear import toast
        toast.show("Deck is back to the standard layout")

    def _edit_bar(self) -> Gtk.Widget:
        bar = Gtk.Box(spacing=18)
        bar.get_style_context().add_class("card")
        bar.get_style_context().add_class("deck-edit-bar")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.pack_start(_label("Make Deck your own", "card-value-sm"), False, False, 0)
        texts.pack_start(_label("Drag a card to move it. The eye shows or hides it.",
                                "card-note", wrap=True), False, False, 0)
        bar.pack_start(texts, True, True, 0)
        rs = Gtk.Button(label="Reset")
        rs.get_style_context().add_class("chip")
        rs.set_valign(Gtk.Align.CENTER)
        rs.set_tooltip_text("All cards back, in the original order")
        rs.connect("clicked", lambda *_: self._reset_layout())
        bar.pack_end(rs, False, False, 0)
        return bar

    @staticmethod
    def _flow_setup(f: Gtk.FlowBox, per_line: int):
        f.set_selection_mode(Gtk.SelectionMode.NONE)
        f.set_homogeneous(True)
        f.set_min_children_per_line(1)
        f.set_max_children_per_line(per_line)
        f.set_column_spacing(14)
        f.set_row_spacing(14)

    @staticmethod
    def _flow_add(f: Gtk.FlowBox, w: Gtk.Widget):
        c = Gtk.FlowBoxChild()
        c.set_can_focus(False)
        c.add(w)
        f.add(c)

    @staticmethod
    def _with_mark(value_lbl: Gtk.Widget, mark) -> Gtk.Widget:
        """The value with a tick / cross after it; the microphone: two pictures, each with its tick / cross."""
        if not mark:
            return value_lbl
        if mark[0] == "mic2":
            # user 12-09: two labelled pills that fill the card - picture, short name, tick / cross
            row = Flex(spacing=8, folded_spacing=4, whole=True)      # under each other with big letters (12-14)
            row.set_homogeneous(True)
            for pic, on, name, tip_on, tip_off in (
                    ("mic", mark[1], "Filter", "The noise filter is on", "The noise filter is off"),
                    ("key-round", mark[2], "Guard", "Nobody can turn it down", "Programs may turn it down")):
                pair = Gtk.Box(spacing=6)
                pair.get_style_context().add_class("mic-pill")
                pair.get_style_context().add_class("mic-pill-on" if on else "mic-pill-off")
                p = icons.lucide(pic, 15)
                pair.pack_start(p, False, False, 0)
                nl = _label(name, "mic-pill-name")
                nl.set_ellipsize(Pango.EllipsizeMode.END)
                pair.pack_start(nl, True, True, 0)
                m = icons.lucide("check" if on else "x", 14)
                m.get_style_context().add_class("mark-ok" if on else "mark-no")
                pair.pack_end(m, False, False, 0)
                row.pack_start(pair, True, True, 0)
            return row
        kind, on = mark
        row = Gtk.Box(spacing=8)
        row.pack_start(value_lbl, False, True, 0)
        m = icons.lucide("check" if on else "x", 16)
        m.get_style_context().add_class("mark-ok" if on else "mark-no")
        m.set_valign(Gtk.Align.CENTER)
        row.pack_start(m, False, False, 0)
        return row

    def _status_card(self, icon, title, value, note, css, page, tab, mark=None, extra=None, click=None):
        """extra: a widget under the note (a button, a bar - user 12-09); click(button): instead of going to
        page / tab (a small menu)."""
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("app-card")
        b.get_style_context().add_class("status-card")
        if css:
            b.get_style_context().add_class("status-" + css)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top = Gtk.Box(spacing=8)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
        img.set_pixel_size(16)          # some icon themes draw a few icons bigger: one size for every card
        img.get_style_context().add_class("card-icon")
        top.pack_start(img, False, False, 0)
        top.pack_start(_label(title, "card-title"), False, False, 0)
        top.pack_end(_label("›", "status-arrow"), False, False, 0)
        box.pack_start(top, False, False, 0)
        val = _label(value, "card-value")
        val.set_max_width_chars(20)
        if " · " in value:                   # Updates by source: onto more lines
            val.set_ellipsize(Pango.EllipsizeMode.NONE)
            val.set_line_wrap(True)
            val.set_line_wrap_mode(Pango.WrapMode.WORD)
        box.pack_start(self._with_mark(val, mark), False, False, 0)
        note_lbl = _label(note, "card-note " + (css or ""), wrap=True)
        note_lbl.set_max_width_chars(20)    # a long note wraps: four cards fit on a line
        box.pack_start(note_lbl, False, False, 0)
        box.set_valign(Gtk.Align.START)     # a taller neighbour must not push this card's text down
        if extra is not None:
            extra.set_margin_top(6)
            box.pack_start(extra, False, False, 0)
        b.add(box)
        b.connect("clicked", lambda w: click(w) if click else self.goto(page, tab))
        return b

    def _fill_status(self):
        holder = getattr(self, "status_holder", None)
        if holder is None:
            return
        pop = getattr(self, "_pop", None)
        if pop is not None and pop.get_visible():      # a card's menu is open: filled again once it closes
            self._refill_later = True
            return
        grid = self.status if isinstance(self.status, deck_layout.EditGrid) else None
        if grid is not None and grid.dragging():
            return                                   # not in the middle of a drag - the next refresh does it
        for c in holder.get_children():
            holder.remove(c)
        info = self.info
        need = []
        goal = None
        u = self.updates
        nfix, fix_tab = self.fixes
        cards = {
            "tweaks": ("preferences-system", "TWEAKS", "Game ready and fast", "Make your PC game ready and fast",
                       None, "rigging", "tweaks"),
            "microphone": ("audio-input-microphone-symbolic", "MICROPHONE", "Clean voice",
                           "Make your voice crystal clear", None, "rigging", "microphone"),
            "firstaid": ("tools-symbolic", "FIRST AID", f"{nfix} to fix" if nfix else "Fix problems",
                         "See them in Fix it" if nfix else "Update errors, sound, keys, kernels",
                         "warn" if nfix else None, "fixit", fix_tab),
            "snapshots": ("document-revert-symbolic", "SNAPSHOTS",
                          (self._snap_line() if self.snap_on else "Off"),
                          self._snap_note() if self.snap_on else "Switch on to undo a bad update",
                          ("warn" if self._snap_stale() else "ok") if self.snap_on else "warn",
                          "drydock", "snapshots"),
            "checkup": ("applications-games-symbolic", "GAMING CHECK-UP", *self._check_texts(),
                        "warn" if self.checkup else "ok", "gundeck", "checkup"),
        }
        from plundergear import drydock
        tf = self.to_free
        self._extras = {}            # cid -> (widget maker, click) - user 12-09: buttons, bars, menus on the cards
        if self.snap_on and getattr(self, "snap_now", None):
            self._extras["snapshots"] = (lambda small: self._card_button("Take one now", "camera", self._snap_click,
                                                                         small, words=True), None)
        if tf is not None and tf >= 1e6 and getattr(self, "clean_now", None) and getattr(self, "clean_items", None):
            self._extras["cleanup"] = (lambda small: self._card_button("Clean now", "trash-2", self._clean_click,
                                                                       small, words=True), None)
        if getattr(self, "tweaks_apply", None) and (getattr(self, "marks", None) or {}).get("tweaks_rec"):
            self._extras["tweaks"] = (None, self._tweaks_menu)
        if (getattr(self, "marks", None) or {}).get("microphone"):
            self._extras["microphone"] = (None, self._mic_menu)
        self._new_cards(cards)
        cards["cleanup"] = ("edit-clear-all-symbolic", "CLEAN-UP",
                            "Checking…" if tf is None else f"{drydock.human(tf)} to free" if tf >= 1e6 else "Nothing to clean",
                            "Old downloads, caches and crash reports", "ok" if tf is not None and tf < 1e6 else None,
                            "drydock", "clean")
        root = next((s for s in monitor.mounted_space() if s[0] == "/"), None)
        if root:
            free = root[3] - root[2]
            low = free < root[3] * 0.1 or os.environ.get("PLUNDERGEAR_FAKE_DECK") == "need"
            size = human_size(free)
            cards["sysdrive"] = ("drive-harddisk-symbolic", "SYSTEM DRIVE", f"{size} free",
                                 "Getting full - Clean-up frees space" if low else
                                 (f"of {human_size(root[3])} · {drydock.human(tf)} can be freed"
                                  if tf and tf >= 1e6 else f"of {human_size(root[3])}"),
                                 "warn" if low else "ok", "drydock" if low else "holds", "clean" if low else None)
            self._extras["sysdrive"] = (lambda small, r=root, tf=tf: self._space_bar(r[2], r[3], tf or 0), None)
        # Updates: its own strip above the cards (user 12-09) - every source on its own tile, calm when none
        # hidden in Customise (user 12-09): gone from Deck, its eye brings it back; the hero still says it
        lay_u = (getattr(self, "lay", None) or deck_layout.load())["updates"]
        if self.editing or "updates" not in lay_u["hidden"]:
            strip = self._maybe_edit(self._updates_strip(u), "updates", "updates")
            strip.set_margin_bottom(14)             # the same gap as between the cards (FlowBox row spacing)
            holder.pack_start(strip, False, False, 0)
        if u:
            need.append(f"{u} update{'s' if u != 1 else ''}")
            goal = ("drydock", "updates")
        fw = self._firmware_count()
        if fw:
            need.append("a firmware update" if fw == 1 else f"{fw} firmware updates")
            goal = goal or ("drydock", "firmware")
        lay = getattr(self, "lay", None) or deck_layout.load()
        sec = lay["cards"]
        if self.editing:
            self.status = deck_layout.EditGrid(7 if sec["small"] else 4, False,
                                               lambda order: self._new_order("cards", order))
            items = []
        else:
            self.status = Gtk.FlowBox()
            self._flow_setup(self.status, 7 if sec["small"] else 4)
        holder.pack_start(self.status, False, False, 0)
        for cid in sec["order"]:
            c = cards.get(cid)
            if c is None:
                continue
            if c[4] == "warn":
                need.append(f"{nfix} thing{'s' if nfix != 1 else ''} to fix" if cid == "firstaid" else
                            c[1].lower())          # a hidden card that needs you still says so up top
                if goal is None:
                    goal = (c[5], c[6])
            if cid in sec["hidden"] and not self.editing:
                continue
            mark = (getattr(self, "marks", None) or {}).get(cid)
            if sec["small"] and cid == "snapshots" and self.snap_on and getattr(self, "last_snap", 0):
                c = c[:2] + (self._snap_line(short=True),) + c[3:]       # room for its button
            if sec["small"] and cid == "cleanup" and tf is not None and tf >= 1e6:
                c = c[:2] + (Raw(drydock.human(tf)),) + c[3:]
            if cid == "checkup" and sec["small"] and getattr(self, "check_res", (0, []))[1]:
                c = c[:2] + (Raw(tr(self.check_res[1][0]) + (f" +{len(self.check_res[1]) - 1}"
                                                             if len(self.check_res[1]) > 1 else "")),) + c[3:]
            make, click = self._extras.get(cid, (None, None))
            extra = make(sec["small"]) if make else None
            if c[5] == "deck-live":                    # the Temperatures card: a click shows the live monitor
                c = c[:5] + ("deck", None)
                click = click or self._temps_menu
            if self.editing:
                click = None
            w = self._small_status_card(*c, mark=mark, extra=extra, click=click) if sec["small"] else \
                self._status_card(*c, mark=mark, extra=extra, click=click)
            menu = os.environ.get("PLUNDERGEAR_DECK_MENU")     # dev aid: open a card's menu (screenshots)
            if menu == cid and click:
                self._menu_card = (w, click)                  # the card shown now (Deck fills itself again)
                if not getattr(self, "_menu_shown", False):
                    self._menu_shown = True
                    GLib.timeout_add(4000, lambda: (self._menu_card[1](self._menu_card[0]), False)[1])
            if cid == "temps":
                self._temps_card = w
                self._temps_lbl = self._find_value(w)
            if self.editing:
                items.append((cid, self._maybe_edit(w, "cards", cid, self.status), False))
            else:
                self._flow_add(self.status, w)
        if self.editing:
            self.status.set_items(items)
        holder.show_all()
        if info is not None:
            self.hero_line.set_text(
                ("Waiting for you: " + ", ".join(need) + "."
                 if need else "The ship is ready - nothing needs you.")
                if info.arch_family and info.is_kde and info.systemd else
                ("This system runs without systemd (like Artix). Programs still install; the pages that change the "
                 "system are off.")
                if info.arch_family and not info.systemd else
                "PlunderGear is for Arch-based systems with KDE Plasma. Here it can only look around.")
            self._fill_hero(need, goal)

    def _small_status_card(self, icon, title, value, _note, css, page, tab, mark=None, extra=None, click=None):
        """Small size: icon + name, the value under it - no explaining line."""
        b = _CardButton()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("app-card")
        b.get_style_context().add_class("status-card")
        b.get_style_context().add_class("status-small")
        if css:
            b.get_style_context().add_class("status-" + css)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        top = Gtk.Box(spacing=6)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
        img.set_pixel_size(14)
        img.get_style_context().add_class("card-icon")
        top.pack_start(img, False, False, 0)
        lbl = _label(title, "card-title")
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        top.pack_start(lbl, True, True, 0)
        box.pack_start(top, False, False, 0)
        val = _label(value, "card-value-sm " + (css or ""))
        val.set_max_width_chars(24)          # a long value never widens the card (the grid keeps its columns)
        if " · " in value or title == "TEMPERATURES":    # by source / by part (user 12-09): onto more lines, never cut
            val.set_ellipsize(Pango.EllipsizeMode.NONE)
            val.set_line_wrap(True)
            val.set_line_wrap_mode(Pango.WrapMode.WORD)
        else:
            val.set_line_wrap(True)                          # a second line before anything is cut (12-14)
            val.set_line_wrap_mode(Pango.WrapMode.WORD)
            val.set_lines(2)
            val.set_ellipsize(Pango.EllipsizeMode.END)
        if extra is not None and not isinstance(extra, Gtk.DrawingArea):
            # user 12-09: a button on the value's line, at its right end (the title keeps its room)
            # under the value when both don't fit: big letters, a narrow card (user 12-14: "Yest…")
            vrow = Flex(spacing=8, folded_spacing=4, whole=True)
            vrow.pack_start(self._with_mark(val, mark), True, True, 0)
            extra.set_valign(Gtk.Align.CENTER)
            vrow.pack_end(extra, False, False, 0)
            box.pack_start(vrow, False, False, 0)
        else:
            box.pack_start(self._with_mark(val, mark), False, False, 0)
        b.add(box)
        if isinstance(extra, Gtk.DrawingArea):          # the small card: the bar under the value ...
            extra.set_margin_top(4)
            box.pack_start(extra, False, False, 0)
        # no tooltip on the cards (user 12-10: the card already says it)
        b.connect("clicked", lambda w: click(w) if click else self.goto(page, tab))
        return b

    def _space_card(self, n: int = 6) -> Gtk.Widget:
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("app-card")
        b.get_style_context().add_class("status-card")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        top = Gtk.Box(spacing=8)
        top.pack_start(_label("DRIVE SPACE", "card-title"), False, False, 0)
        top.pack_end(_label("›", "status-arrow"), False, False, 0)
        box.pack_start(top, False, False, 0)
        for mp, name, used, total in monitor.mounted_space()[:n]:
            r = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            line = Gtk.Box(spacing=8)
            line.pack_start(_label("System (/)" if mp == "/" else mp, "card-value-sm"), True, True, 0)
            line.pack_end(_label(f"{human_size(total - used)} free of {human_size(total)}", "card-note"),
                          False, False, 0)
            r.pack_start(line, False, False, 0)
            bar = Gtk.LevelBar()
            for off in (Gtk.LEVEL_BAR_OFFSET_LOW, Gtk.LEVEL_BAR_OFFSET_HIGH, Gtk.LEVEL_BAR_OFFSET_FULL):
                bar.remove_offset_value(off)
            bar.set_value(used / total)
            bar.get_style_context().add_class("used-bar")
            if used / total > 0.9:
                bar.get_style_context().add_class("used-bar-full")
            r.pack_start(bar, False, False, 0)
            box.pack_start(r, False, False, 0)
        b.add(box)
        b.connect("clicked", lambda *_: self.goto("holds", None))
        return b

    def _details(self, s: sysinfo.SystemInfo) -> Gtk.Widget:
        gpu = "\n".join(g["name"] for g in s.gpus) or "not found"
        sources = ["pacman"] + ([f"AUR ({s.aur_helper})"] if s.aur_helper else []) + (["Flatpak"] if s.flatpak else [])
        tiles = [
            ("system", "SYSTEM", s.os_name, "Arch family" if s.arch_family else "not Arch-based"),
            ("desktop", "DESKTOP",
             f"KDE Plasma {s.plasma_version}" if s.is_kde else (s.desktop or "unknown"), (s.session or "").capitalize()),
            ("cpu", "PROCESSOR", s.cpu or "unknown", f"{s.cpu_threads} threads"),
            ("gpu", "GRAPHICS", gpu, ""),
            ("memory", "MEMORY", human_size(s.ram_bytes), "installed"),
            ("kernel", "KERNEL", s.kernel,
             f"Bootloader: {s.bootloader or 'unknown'} · {s.root_fs}"),
            ("packages", "PACKAGE SOURCES", " · ".join(sources),
             "" if s.aur_helper else "no AUR helper yet - Cargo sets one up"),
        ]
        self.uptime_lbl = _label("", "card-value", xalign=0.5)
        flow = Gtk.FlowBox()
        self._flow_setup(flow, 4)
        for icon, title, value, note in tiles:
            self._flow_add(flow, self._ship_tile(icon, title, _label(value, "card-value", xalign=0.5, wrap=True), note))
        self._flow_add(flow, self._ship_tile("uptime", "UP FOR", self.uptime_lbl,
                                             "since the last start"))
        return flow

    @staticmethod
    def _ship_tile(icon: str, title: str, value: Gtk.Label, note: str) -> Gtk.Widget:
        """One centred detail tile: a big icon, the title, the value, a quiet note."""
        c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        c.get_style_context().add_class("card")
        c.get_style_context().add_class("ship-tile")
        c.pack_start(ShipIcon(icon), False, False, 2)
        t = _label(title, "card-title", xalign=0.5)
        c.pack_start(t, False, False, 0)
        value.set_justify(Gtk.Justification.CENTER)
        value.set_max_width_chars(22)       # a long processor/graphics name wraps: 3-4 tiles fit on a line
        c.pack_start(value, False, False, 2)
        if note:
            n = _label(note, "card-note", xalign=0.5, wrap=True)
            n.set_justify(Gtk.Justification.CENTER)
            c.pack_start(n, False, False, 0)
        c.set_valign(Gtk.Align.FILL)
        return c

    # ------------------------------------------------------------ live part
    def _start(self):
        if not self._timer and self.sampler is not None and self.widget.get_mapped():
            self._timer = GLib.timeout_add(1000, self._tick)

    def _stop(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _open_network(self):
        from plundergear.deck_windows import NetworkWindow
        NetworkWindow(self.widget.get_toplevel())

    def _open_drives(self):
        from plundergear.deck_windows import DrivesWindow
        DrivesWindow(self.widget.get_toplevel(), self._switch_on_drivetemp)

    def _switch_on_drivetemp(self) -> bool:
        """Loads the kernel's drivetemp module (and at every start) through the job line - one password."""
        cargo = getattr(self, "cargo", None)
        if cargo is None:
            return False
        from plundergear.cargo_index import Entry, SourceRef
        from plundergear.gaming import Fix
        from plundergear.installer import Job
        job = Job("fix", Entry(key="fix:drivetemp", name="drive temperatures", icon_name="drive-harddisk"),
                  SourceRef("pacman", "fix"))
        job.fix = Fix(actions=["load-drivetemp"])
        cargo.installer.add(job)
        return True

    def _peak(self, key: str, v: Optional[float]) -> Optional[float]:
        """The highest value since Deck was opened (the 'max' pills)."""
        if v is None:
            return self._max.get(key)
        self._max[key] = max(v, self._max.get(key, v))
        return self._max[key]

    @staticmethod
    def _deg(t: Optional[float]) -> str:
        return "—" if t is None else f"{t:.0f} °C"

    def _show_minis(self, s):
        mi = self.minis
        if "cpu" in mi:
            mi["cpu"].set(f"{s.cpu:.0f}%", " · ".join(x for x in (
                self._deg(s.cpu_temp) if s.cpu_temp is not None else "",
                f"{s.cpu_mhz / 1000:.2f} GHz" if s.cpu_mhz else "") if x) or " ", s.cpu)
        if "mem" in mi:
            mp = 100.0 * s.mem_used / s.mem_total if s.mem_total else 0
            mi["mem"].set(f"{mp:.0f}%", f"{s.mem_used / 1e9:.1f} of {s.mem_total / 1e9:.0f} GB", mp)
        for i, g in enumerate(s.gpus):
            m = mi.get(f"gpu{i}")
            if m is not None:
                m.set(f"{g.busy or 0:.0f}%", " · ".join(x for x in (
                    self._deg(g.temp) if g.temp is not None else "",
                    f"{g.vram_used / 1e9:.1f} / {g.vram_total / 1e9:.0f} GB" if g.vram_used is not None
                    and g.vram_total else "") if x) or " ", g.busy or 0)

    def _show_gauges(self, s):
        self._show_minis(s)
        c = self.gauges.get("cpu")
        if c is not None:
            self._show_cpu(c, s)
        if "mem" in self.gauges:
            self._show_mem(self.gauges["mem"], s)
        self._show_gpus(s)

    def _show_cpu(self, c, s):
        c.ring.set(s.cpu, "warn" if s.cpu >= 85 else "accent")
        c.stat("t", "Temperature").set(self._deg(s.cpu_temp), _heat(s.cpu_temp, 70, 85))
        mx = self._peak("cpu", s.cpu_temp)
        c.stat("max", "Max temperature").set(self._deg(mx), _heat(mx, 70, 85))
        c.stat("ghz", "Clock speed").set(f"{s.cpu_mhz / 1000:.2f} GHz" if s.cpu_mhz else "—")
        c.stat("thr", "Threads").set(str(len(s.cores)))
        self.cores.set(s.cores)

    def _show_mem(self, m, s):
        mp = 100.0 * s.mem_used / s.mem_total if s.mem_total else 0
        m.ring.set(mp, "warn" if mp >= 90 else "accent")
        m.stat("used", "Used").set(f"{s.mem_used / 1e9:.1f} GB")
        m.stat("free", "Free").set(f"{max(0, s.mem_total - s.mem_used) / 1e9:.1f} GB")
        m.stat("cache", "Cache").set(f"{s.mem_cache / 1e9:.1f} GB")
        m.stat("swap", "Swap").set(f"{s.swap_used / 1e9:.1f} / {s.swap_total / 1e9:.0f} GB" if s.swap_total else "off")
        for i, t in enumerate(s.modules):           # 4 modules on a line (8 slots: two lines)
            m.stat(f"mod{i}", f"Module {i + 1}", new_line=(i == 0)).set(self._deg(t), _heat(t, 55, 70))
        m.spark.push(mp)

    def _show_gpus(self, s):
        for i, g in enumerate(s.gpus):
            card = self.gauges.get(f"gpu{i}")
            if card is None:
                continue
            card.ring.set(g.busy or 0, "warn" if (g.busy or 0) >= 95 else "accent")
            hot_known = g.temp_hot is not None
            card.stat("edge", "Temperature").set(self._deg(g.temp), _heat(g.temp, 75, 90))
            if hot_known or "hot" in card.stats:
                card.stat("hot", "Hotspot").set(self._deg(g.temp_hot), _heat(g.temp_hot, 90, 105))
            if g.temp_mem is not None or "mem" in card.stats:
                card.stat("mem", "Memory temp").set(self._deg(g.temp_mem), _heat(g.temp_mem, 85, 100))
            mx = self._peak(f"gpu{i}max", g.temp_hot if hot_known else g.temp)
            card.stat("max", "Max hotspot" if hot_known else "Max temperature").set(
                self._deg(mx), _heat(mx, 90 if hot_known else 75, 105 if hot_known else 90))
            card.stat("clk", "Core clock", new_line=True).set("—" if g.clock is None else f"{g.clock:.0f} MHz")
            card.stat("mclk", "Memory clock").set("—" if g.clock_mem is None else f"{g.clock_mem:.0f} MHz")
            card.stat("vram", "VRAM").set(f"{g.vram_used / 1e9:.1f} / {g.vram_total / 1e9:.0f} GB"
                                          if g.vram_used is not None and g.vram_total else "—")
            card.stat("w", "Power").set("—" if g.power is None else f"{g.power:.0f} W")
            card.spark.push(g.busy or 0)

    def _tick(self):
        if self.sampler is None or not self.widget.get_mapped():
            self._timer = 0
            return False
        s = self.sampler.sample()
        self._show_gauges(s)
        if self._tick_n % 3 == 0 or getattr(self, "_last_sample", None) is None:
            self._live_temps(s)
        for k, big, sub, vals in (
                ("net", (_rate(s.net_down), _rate(s.net_up)), f"through {s.net_name}" if s.net_name else "no network",
                 (s.net_down, s.net_up)),
                ("disk", (_rate(s.disk_read), _rate(s.disk_write)), "all drives together",
                 (s.disk_read, s.disk_write))):
            m = self.meters.get(k) or self.minis.get(k)
            if m is not None:
                m.set(big, sub, *vals)
        if self._tick_n % 3 == 0:
            for (name, bar, cpu, mem), row in zip(self.proc_rows, self.procs.top(6) + [None] * 6):
                if row is None:
                    name.set_text("")
                    cpu.set_text("")
                    mem.set_text("")
                    bar.set_value(0)
                    continue
                if name.get_text() != row[0]:
                    name.set_text(row[0])
                cpu.set_text(f"{row[1]:.1f}%")
                mem.set_text(f"{row[2] / 1e9:.2f} GB" if row[2] >= 1e9 else f"{row[2] / 1e6:.0f} MB")
                bar.set_value(min(row[1], 100) / 100)
            up = int(s.uptime)
            d, h, m = up // 86400, up % 86400 // 3600, up % 3600 // 60
            if self.uptime_lbl is not None:
                self.uptime_lbl.set_text((f"{d} d " if d else "") + f"{h} h {m} min")
        self._tick_n += 1
        return True
