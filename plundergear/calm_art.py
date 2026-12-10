# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
""""All good" pictures (user 12-06, design idea 3): where a page has nothing for you - no updates, nothing
broken, nothing found - a small drawn sea picture and a friendly line say so instead of an empty space.

Line drawings in the app's accent (the Lucide look of the icons), a warm sun / light in the warning colour.
Vector, static: drawn only when GTK asks (no timer, no animation)."""

import math

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from plundergear.theme import P  # noqa: E402

KINDS = ("boat", "lighthouse", "anchor", "compass")


def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


class Scene(Gtk.DrawingArea):
    """One small picture: boat (calm sea), lighthouse (all checked), anchor (all in place), compass
    (nothing found / nothing new). Drawn in a 100 x 100 box scaled to the size."""

    def __init__(self, kind: str = "boat", size: int = 64):
        super().__init__()
        self.kind = kind if kind in KINDS else "boat"
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.CENTER)
        self.connect("draw", self._draw)

    def _draw(self, _w, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        s = min(w, h) / 100.0
        cr.translate((w - 100 * s) / 2, (h - 100 * s) / 2)
        cr.scale(s, s)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_width(3.2)
        getattr(self, "_" + self.kind)(cr)
        return False

    # ---------------------------------------------------------------- parts
    @staticmethod
    def _acc(cr, a=1.0):
        cr.set_source_rgba(*_rgb(P["accent"]), a)

    @staticmethod
    def _warm(cr, a=1.0):
        cr.set_source_rgba(*_rgb(P["warn"]), a)

    def _fill_stroke(self, cr, fill_a):
        self._acc(cr, fill_a)
        cr.fill_preserve()
        self._acc(cr)
        cr.stroke()

    def _wave(self, cr, y, x0=6, x1=94, amp=2.6, a=1.0):
        cr.move_to(x0, y)
        step = 11.0
        x = x0
        up = True
        while x < x1 - 0.1:
            nx = min(x1, x + step)
            cy = y - amp * 2 if up else y + amp * 2
            cr.curve_to(x + (nx - x) / 3, cy, x + 2 * (nx - x) / 3, cy, nx, y)
            x, up = nx, not up
        self._acc(cr, a)
        cr.stroke()

    def _sun(self, cr, x, y, r):
        cr.arc(x, y, r, 0, 2 * math.pi)
        self._warm(cr, 0.85)
        cr.fill()
        cr.set_line_width(2.4)
        for i in range(8):
            ang = i * math.pi / 4
            cr.move_to(x + math.cos(ang) * (r + 3.5), y + math.sin(ang) * (r + 3.5))
            cr.line_to(x + math.cos(ang) * (r + 7), y + math.sin(ang) * (r + 7))
        self._warm(cr, 0.7)
        cr.stroke()
        cr.set_line_width(3.2)

    # ---------------------------------------------------------------- pictures
    def _boat(self, cr):
        self._sun(cr, 80, 20, 7)
        # sails
        cr.move_to(50, 16)
        cr.line_to(50, 60)
        cr.line_to(76, 60)
        cr.close_path()
        self._fill_stroke(cr, 0.30)
        cr.move_to(46, 26)
        cr.line_to(46, 60)
        cr.line_to(27, 60)
        cr.close_path()
        self._fill_stroke(cr, 0.16)
        # flag
        cr.move_to(50, 16)
        cr.line_to(50, 8)
        cr.line_to(58, 11)
        cr.line_to(50, 14)
        self._acc(cr)
        cr.stroke()
        # hull
        cr.move_to(20, 66)
        cr.line_to(80, 66)
        cr.line_to(71, 77)
        cr.line_to(29, 77)
        cr.close_path()
        self._fill_stroke(cr, 0.22)
        self._wave(cr, 84)
        self._wave(cr, 93, 20, 80, a=0.45)

    def _lighthouse(self, cr):
        # the light
        cr.move_to(50, 29)
        cr.line_to(6, 19)
        cr.line_to(6, 39)
        cr.close_path()
        cr.move_to(50, 29)
        cr.line_to(94, 19)
        cr.line_to(94, 39)
        cr.close_path()
        self._warm(cr, 0.22)
        cr.fill()
        cr.arc(50, 29, 4, 0, 2 * math.pi)
        self._warm(cr, 0.95)
        cr.fill()
        # lamp room + roof
        cr.rectangle(42, 23, 16, 12)
        self._acc(cr)
        cr.stroke()
        cr.move_to(39, 23)
        cr.line_to(50, 12)
        cr.line_to(61, 23)
        cr.close_path()
        self._fill_stroke(cr, 0.35)
        # tower with a stripe
        cr.move_to(43, 35)
        cr.line_to(57, 35)
        cr.line_to(62, 80)
        cr.line_to(38, 80)
        cr.close_path()
        self._fill_stroke(cr, 0.14)
        cr.move_to(44.6, 50)
        cr.line_to(58.8, 52)
        cr.line_to(59.8, 61)
        cr.line_to(41.0, 63)
        cr.close_path()
        self._acc(cr, 0.45)
        cr.fill()
        # rock + sea
        cr.move_to(28, 86)
        cr.curve_to(32, 78, 68, 78, 72, 86)
        self._acc(cr)
        cr.stroke()
        self._wave(cr, 88, 6, 30)
        self._wave(cr, 88, 70, 94)
        self._wave(cr, 95, 18, 82, a=0.45)

    def _anchor(self, cr):
        cr.arc(50, 17, 6.5, 0, 2 * math.pi)
        self._acc(cr)
        cr.stroke()
        cr.move_to(50, 24)
        cr.line_to(50, 82)
        cr.move_to(35, 34)
        cr.line_to(65, 34)
        cr.stroke()
        # the curve and its two tips
        cr.arc(50, 56, 27, math.radians(15), math.radians(165))
        cr.stroke()
        for sx in (-1, 1):
            tx, ty = 50 + sx * 27 * math.cos(math.radians(15)), 56 + 27 * math.sin(math.radians(15))
            cr.move_to(tx - sx * 7, ty + 1)
            cr.line_to(tx + sx * 1, ty - 6)
            cr.line_to(tx + sx * 5, ty + 3)
            self._acc(cr)
            cr.stroke()
        # soft glow behind the crown
        cr.arc(50, 82, 7, 0, 2 * math.pi)
        self._acc(cr, 0.18)
        cr.fill()
        self._wave(cr, 95, 14, 86, amp=2.0, a=0.45)

    def _compass(self, cr):
        cx, cy = 50, 50
        cr.arc(cx, cy, 38, 0, 2 * math.pi)
        self._acc(cr, 0.10)
        cr.fill_preserve()
        self._acc(cr)
        cr.stroke()
        # the four marks
        cr.set_line_width(2.6)
        for ang in range(0, 360, 90):
            a = math.radians(ang)
            cr.move_to(cx + math.cos(a) * 30, cy + math.sin(a) * 30)
            cr.line_to(cx + math.cos(a) * 35, cy + math.sin(a) * 35)
        self._acc(cr, 0.7)
        cr.stroke()
        cr.set_line_width(3.2)
        # the needle, tilted a little: the north half full, the south half quiet
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(math.radians(35))
        cr.move_to(0, -26)
        cr.line_to(8, 0)
        cr.line_to(-8, 0)
        cr.close_path()
        self._fill_stroke(cr, 0.85)
        cr.move_to(0, 26)
        cr.line_to(8, 0)
        cr.line_to(-8, 0)
        cr.close_path()
        self._fill_stroke(cr, 0.15)
        cr.restore()
        cr.arc(cx, cy, 3, 0, 2 * math.pi)
        self._warm(cr, 0.95)
        cr.fill()


def all_good(title: str, line: str = "", kind: str = "boat", size: int = 96) -> Gtk.Widget:
    """A centred empty state: the picture, a title and a friendly line - where a whole list would be."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.get_style_context().add_class("all-good")
    box.set_halign(Gtk.Align.CENTER)
    pic = Scene(kind, size)
    pic.set_halign(Gtk.Align.CENTER)
    box.pack_start(pic, False, False, 4)
    t = Gtk.Label(label=title)
    t.get_style_context().add_class("all-good-title")
    t.set_justify(Gtk.Justification.CENTER)
    box.pack_start(t, False, False, 0)
    if line:
        n = Gtk.Label(label=line)
        n.get_style_context().add_class("all-good-line")
        n.set_line_wrap(True)
        n.set_justify(Gtk.Justification.CENTER)
        n.set_max_width_chars(60)
        box.pack_start(n, False, False, 0)
    return box


def good_row(text: str, kind: str = "anchor") -> Gtk.Widget:
    """A one-line all-good inside a section: a small picture and the words."""
    row = Gtk.Box(spacing=12)
    row.get_style_context().add_class("good-row")
    row.pack_start(Scene(kind, 40), False, False, 0)
    lbl = Gtk.Label(label=text, xalign=0)
    lbl.set_line_wrap(True)
    lbl.get_style_context().add_class("good-row-text")
    row.pack_start(lbl, True, True, 0)
    return row
