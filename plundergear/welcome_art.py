# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The welcome window's moving parts, PlunderHub's (user 12-06: the same family): the skull rising out of the
sea with its crosshair eye lighting up, the pages' pictures, the page dots.
Nothing repaints once a page has settled: the animations run on tick callbacks that stop."""

import math
import random
import re
from pathlib import Path
from typing import Callable, Optional

import cairo
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from plundergear.theme import P

LOGO = Path(__file__).resolve().parent / "assets" / "plundergear.svg"
_EYE_GROUP = re.compile(r'<g filter="url\(#filter-3\)">(.*?)</g>', re.S)
_logo_cache = {}


def _hex_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _accent_rgb(_widget=None):
    return _hex_rgb(P["accent"])


def _rounded(cr, x: float, y: float, w: float, h: float, r: float):
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def logo_pixbuf(px: int, eye: bool = True):
    """The logo at px real pixels; eye=False: the crosshair eye unlit (dim, no glow)."""
    key = (px, eye)
    if key not in _logo_cache:
        pb = None
        try:
            svg = LOGO.read_text()
            if not eye:
                svg = _EYE_GROUP.sub(lambda m: "<g>" + m.group(1).replace("#3fe0c5", "#1f4f55") + "</g>", svg)
            loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
            loader.connect("size-prepared", lambda ld, _w, _h: ld.set_size(px, px))
            loader.write(svg.encode("utf-8"))
            loader.close()
            pb = loader.get_pixbuf()
        except (OSError, GLib.Error):
            pb = None
        _logo_cache[key] = pb
    return _logo_cache[key]


class Picture(Gtk.DrawingArea):
    """A page's picture: rounded, on a soft shadow, read once at the
    screen's own pixels (sharp on HiDPI) and kept as a surface - a draw is
    one paint."""
    R, SHADOW = 14, 10

    def __init__(self, path: Path, w: int, h: int):
        super().__init__()
        self.path, self.w, self.h = path, w, h
        self._surf = None
        self.set_size_request(w + 2 * self.SHADOW, h + 2 * self.SHADOW)
        self.connect("draw", self._draw)

    def _surface(self, scale: int):
        if self._surf is None or self._surf[0] != scale:
            surf = None
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(self.path), self.w * scale, self.h * scale, False)
                surf = Gdk.cairo_surface_create_from_pixbuf(pb, scale, None)
            except GLib.Error:
                pass
            self._surf = (scale, surf)
        return self._surf[1]

    def _draw(self, widget, cr):
        m, r = self.SHADOW, self.R
        x, y, w, h = m, m * 0.6, self.w, self.h
        for i, a in ((8, 0.05), (5, 0.08), (2, 0.12)):       # the shadow, a little lower than the picture
            _rounded(cr, x - i * 0.5, y + i * 0.7, w + i, h + i * 0.5, r + i * 0.5)
            cr.set_source_rgba(0, 0, 0, a)
            cr.fill()
        surf = self._surface(widget.get_scale_factor())
        cr.save()
        _rounded(cr, x, y, w, h, r)
        cr.clip()
        if surf is not None:
            cr.set_source_surface(surf, x, y)
            cr.paint()
        cr.restore()
        ctx = widget.get_style_context()
        fg = ctx.get_color(ctx.get_state())
        _rounded(cr, x + 0.5, y + 0.5, w - 1, h - 1, r)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.12)
        cr.set_line_width(1)
        cr.stroke()
        return False


class Dots(Gtk.DrawingArea):
    """Where we are: a dot per page, the current one a longer accent pill."""
    R, GAP = 4, 10

    def __init__(self, n: int, clicked: Callable[[int], None]):
        super().__init__()
        self.n, self.page, self.clicked = n, 0, clicked
        self.set_size_request(n * (2 * self.R + self.GAP) + 20, 24)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._press)

    def set_page(self, i: int):
        self.page = i
        self.queue_draw()

    def _xs(self):
        w = self.get_allocated_width()
        total = (self.n - 1) * (2 * self.R + self.GAP) + 4 * self.R
        x = (w - total) / 2
        out = []
        for i in range(self.n):
            dw = 6 * self.R if i == self.page else 2 * self.R
            out.append((x, dw))
            x += dw + self.GAP
        return out

    def _draw(self, widget, cr):
        h = widget.get_allocated_height()
        ctx = widget.get_style_context()
        fg = ctx.get_color(ctx.get_state())
        accent = _accent_rgb(widget)
        for i, (x, dw) in enumerate(self._xs()):
            _rounded(cr, x, h / 2 - self.R, dw, 2 * self.R, self.R)
            if i == self.page:
                cr.set_source_rgb(*accent)
            else:
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.25)
            cr.fill()
        return False

    def _press(self, _w, ev):
        for i, (x, dw) in enumerate(self._xs()):
            if x - self.GAP / 2 <= ev.x <= x + dw + self.GAP / 2:
                self.clicked(i)
                return True
        return False


def _on_beat(widget: Gtk.Widget, clock) -> bool:
    """True on the frames an animation here steps: the whole number of the
    monitor's frames nearest 60 fps, as the app's other animations
    (App._bubble_beat_frames) - 165 Hz paints a third of its frames."""
    now = clock.get_frame_time()
    cached = getattr(widget, "_wt_beat", None)
    if cached is None or now - cached[1] > 3_000_000:
        rate = 0.0
        win = widget.get_window()
        if win is not None:
            monitor = win.get_display().get_monitor_at_window(win)
            if monitor is not None:
                rate = monitor.get_refresh_rate() / 1000
        cached = widget._wt_beat = (max(1, round(rate / 60)) if rate > 0 else 1, now)
    return clock.get_frame_counter() % cached[0] == 0


class RisingLogo(Gtk.DrawingArea):
    """The logo rising out of the sea: the surface heaves up as it comes,
    breaks with a crown of water and a spray of drops on both sides, waves
    run off to the edges, water drips off it - then the sea calms and
    nothing is redrawn any more. The glow behind it stays above the water.
    The widgets in then fade in one by one once it's up. Still where
    animations are off."""
    DELAY, RISE, FADE, STAGGER = 0.4, 1.15, 0.3, 0.09
    CALM = 2.4                       # after breaking through, the waves are gone by then
    EYE_AT, EYE_LEN, GLOW_LEN = 1.2, 0.8, 0.5   # the eye lights up once it's up, the glow coming in with it
    # the neon eye starting: (time into it, brightness) - flickers, then stays on
    FLICKER = ((0.0, 0.0), (0.08, 0.85), (0.13, 0.1), (0.24, 0.6), (0.29, 0.05), (0.42, 1.0),
               (0.5, 0.45), (0.56, 1.0))
    EYE_BOX = (585.0, 585.0, 760.0, 750.0)        # the crosshair eye and its glow in the 1024px logo
    TOP, BELOW = 30, 62              # room over the logo (its overshoot, the spray), and for the sea

    SINK = 1.0                       # going back under, Set sail! on the last page

    def __init__(self, px: int, then=(), splash: bool = True, risen: bool = False):
        super().__init__()
        self.px, self.splash_on = px, splash
        self.set_size_request(-1, px + self.TOP + self.BELOW)
        self.set_hexpand(True)
        self.animate = Gtk.Settings.get_default().props.gtk_enable_animations
        self.t = 0.0 if self.animate and not risen else 99.0
        self.sink_s: Optional[float] = None       # 0..1 while it sinks
        if self.t >= 99:
            self._out_t = -99.0                   # long out of the water: a calm sea
        self._sink_done = None
        self.then = list(then) if self.animate else []
        for w in self.then:
            w.set_opacity(0)
        self._logo = None
        rnd = random.Random(7)
        k = px / 250
        # the spray: (side, start offset from the logo's edge, vx, vy, radius, delay)
        self.drops = [(side, rnd.uniform(-0.08, 0.12) * px, side * rnd.uniform(40, 300) * k,
                       rnd.uniform(240, 560) * k, rnd.uniform(1.6, 4.6) * max(0.7, k), rnd.uniform(0, 0.12))
                      for side in (-1, 1) for _ in range(20)]
        # water running off it once it's up: (x offset, delay, radius)
        self.drips = [(rnd.uniform(-0.28, 0.28) * px, rnd.uniform(0.0, 0.7), rnd.uniform(1.4, 2.8) * max(0.7, k))
                      for _ in range(9)]
        self.break_t = self._break_time()
        self.connect("draw", self._draw)
        if self.animate and not risen:
            self._start = None
            self.connect("map", lambda w: w.add_tick_callback(self._step))

    def sink(self, done: Callable[[], None]):
        """Back under the water (its eye going out, the light fading), then done()."""
        if not self.animate or not self.get_mapped():
            done()
            return
        self._sink_done = done
        self._sink_start = None
        self.sink_s = 0.0
        self.add_tick_callback(self._sink_step)

    def _sink_step(self, _w, clock) -> bool:
        now = clock.get_frame_time() / 1e6
        if self._sink_start is None:
            self._sink_start = now
        self.sink_s = min(1.0, (now - self._sink_start) / self.SINK)
        if self.sink_s >= 1.0 or _on_beat(self, clock):
            self.queue_draw()
        if self.sink_s >= 1.0:
            done, self._sink_done = self._sink_done, None
            if done is not None:
                GLib.idle_add(lambda: (done(), False)[1])
            return False
        return True

    # timing
    def _lift(self, t: float) -> float:
        """How far up the logo is (0 under, 1 in place; a little overshoot)."""
        r = max(0.0, min(1.0, t / self.RISE))
        c = 0.9
        return 1 + (c + 1) * (r - 1) ** 3 + c * (r - 1) ** 2

    def _crossing(self) -> float:
        """0..1..0 while the logo goes through the surface."""
        if self.sink_s is not None:
            s = self.sink_s
            return min(1.0, s / 0.2) * min(1.0, (1 - s) / 0.35)
        if self.t < self.break_t - 0.1:
            return 0.0
        # full while any of it is still under the surface, then dying out
        out = getattr(self, "_out_t", None)
        if out is None:
            return min(1.0, (self.t - self.break_t + 0.1) / 0.1)
        return max(0.0, 1 - (self.t - out) / 0.55) ** 1.5

    def _break_time(self) -> float:
        """When the logo's top breaks the surface."""
        depth = self.px * 1.15                     # how deep it starts
        for i in range(200):
            t = i * self.RISE / 200
            if depth * (1 - self._lift(t)) < self.px + 6:
                return t
        return self.RISE * 0.3

    def _eye(self) -> float:
        """How bright the neon eye is (0 dark, 1 lit)."""
        if self.sink_s is not None:             # going out as it sinks: a last flicker
            s = self.sink_s
            return 1.0 if s < 0.05 else 0.3 if s < 0.09 else 0.8 if s < 0.12 else 0.0
        e = self.t - self.EYE_AT
        if e <= 0:
            return 0.0
        level = 0.0
        for at, v in self.FLICKER:
            if e >= at:
                level = v
        return level

    def _glow(self) -> float:
        """The light behind it: in once the eye is lit."""
        g = max(0.0, min(1.0, (self.t - self.EYE_AT) / self.GLOW_LEN))
        g = g * g * (3 - 2 * g)
        if self.sink_s is None and self.t - self.EYE_AT < self.EYE_LEN:
            g *= 0.2 + 0.8 * self._eye()            # flickering with the eye
        if self.sink_s is not None:
            g *= max(0.0, 1 - self.sink_s / 0.5) ** 2
        return g

    def _pixbuf(self, scale: int):
        """(the logo with its eye dark, the logo as it is)."""
        if self._logo is None or self._logo[0] != scale:
            n = self.px * scale
            lit = logo_pixbuf(n)
            dark = logo_pixbuf(n, eye=False)
            def surf(pb):
                return Gdk.cairo_surface_create_from_pixbuf(pb, 1, None) if pb is not None else None
            self._logo = (scale, (surf(dark or lit), surf(lit), lit))
        return self._logo[1]

    def _step(self, _w, clock) -> bool:
        now = clock.get_frame_time() / 1e6
        if self._start is None:
            self._start = now
        self.t = now - self._start - self.DELAY
        busy = self.t < max(self.break_t + self.CALM, self.EYE_AT + max(self.EYE_LEN, self.GLOW_LEN))
        up = self.RISE * 0.7
        for i, w in enumerate(self.then):
            k = max(0.0, min(1.0, (self.t - up - i * self.STAGGER) / self.FADE))
            eased = 1 - (1 - k) ** 2
            if w.get_opacity() != eased:
                w.set_opacity(eased)
            busy = busy or k < 1.0
        if not busy or _on_beat(self, clock):
            self.queue_draw()
        return busy

    # the sea's surface at x (y grows downwards)
    def _surface(self, x: float, cx: float, water: float) -> float:
        px, t = self.px, self.t
        y = water + 1.6 * math.sin(x / 26 + 1.3)          # the calm sea
        tb = t - self.break_t
        d = abs(x - cx)
        # heaving up over the logo as it comes, falling back once through
        heave = math.sin(math.pi * max(0.0, min(1.0, (t + 0.25) / (self.break_t + 0.55))))
        y -= 0.16 * px * heave * math.exp(-(d / (px * 0.45)) ** 2)
        # while it comes through: the water round it is restless - ripples over
        # it, and the water clinging up its sides (no straight line across it)
        c = self._crossing()
        if c > 0:
            win = math.exp(-(d / (px * 0.36)) ** 6)
            y += c * win * px * (0.035 * math.sin(x / (px * 0.07) + t * 12)
                                 + 0.015 * math.sin(x / (px * 0.04) - t * 17))
            y -= c * px * 0.07 * math.exp(-((d - px * 0.31) / (px * 0.05)) ** 2)
        if tb > 0:
            # waves running off to both sides, smaller as they go
            v, wl = 0.85 * px, 0.36 * px
            front = v * tb
            dd = d - px * 0.32
            if 0 < dd < front:
                edge = min(1.0, (front - dd) / wl)
                amp = 0.10 * px * math.exp(-1.2 * tb) * max(0.0, 1 - tb / self.CALM) ** 2 * math.exp(-dd / (px * 2.2)) * edge
                y += amp * math.sin(2 * math.pi * (dd - front) / wl)
        return y

    def _surface_path(self, cr, W, cx, water, below: bool):
        step = 4
        cr.move_to(0, self._surface(0, cx, water))
        for x in range(step, int(W) + step, step):
            cr.line_to(x, self._surface(x, cx, water))
        if below:
            cr.line_to(W, water + 400)
            cr.line_to(0, water + 400)
        else:
            cr.line_to(W, -10)
            cr.line_to(0, -10)
        cr.close_path()

    def _draw(self, widget, cr):
        W, H = widget.get_allocated_width(), widget.get_allocated_height()
        accent = _accent_rgb(widget)
        spray = tuple(0.55 * a + 0.45 for a in accent)        # foam: the accent, lighter
        px, t = self.px, self.t
        cx = W / 2
        water = H - self.BELOW + 12
        rest_cy = water - px / 2 - 4
        cy = rest_cy + px * 1.15 * (1 - self._lift(t))
        if self.sink_s is not None:
            # a little lift first, then down - faster as it goes
            s = self.sink_s
            cy = rest_cy - px * 0.05 * math.sin(math.pi * min(1.0, s / 0.25)) + px * 1.2 * max(0.0, (s - 0.12) / 0.88) ** 2
        # when its chin left the water (the restless water dies out from then)
        if cy + px * 0.42 < water and t > self.break_t:
            if getattr(self, "_out_t", None) is None:
                self._out_t = t
        elif t <= self.break_t:
            self._out_t = None
        appear = max(0.0, min(1.0, (t + self.DELAY) / 0.4))     # the sea fades in first

        # the sea: a soft body under the surface
        cr.save()
        self._surface_path(cr, W, cx, water, below=True)
        body = cairo.LinearGradient(0, water - 6, 0, H)
        body.add_color_stop_rgba(0, *accent, 0.13 * appear)
        body.add_color_stop_rgba(1, *accent, 0)
        side = cairo.LinearGradient(0, 0, W, 0)
        side.add_color_stop_rgba(0, 0, 0, 0, 0)
        side.add_color_stop_rgba(0.2, 0, 0, 0, 1)
        side.add_color_stop_rgba(0.8, 0, 0, 0, 1)
        side.add_color_stop_rgba(1, 0, 0, 0, 0)
        cr.clip()
        cr.push_group()
        cr.set_source(body)
        cr.paint()
        cr.pop_group_to_source()
        cr.mask(side)
        cr.restore()

        scale = widget.get_scale_factor()
        dark, lit, pb = self._pixbuf(scale)
        eye = self._eye()

        def logo(alpha):
            cr.save()
            cr.translate(cx, cy)
            cr.scale(1 / scale, 1 / scale)
            lw, lh = pb.get_width(), pb.get_height()
            cr.set_source_surface(dark if eye < 1 else lit, -lw / 2, -lh / 2)
            cr.paint_with_alpha(alpha)
            if 0 < eye < 1:
                # the lit eye over the dark one, as bright as it is now
                x0, y0, x1, y1 = (v / 1024 * lw for v in self.EYE_BOX)
                cr.rectangle(x0 - lw / 2, y0 - lh / 2, x1 - x0, y1 - y0)
                cr.clip()
                cr.set_source_surface(lit, -lw / 2, -lh / 2)
                cr.paint_with_alpha(alpha * eye)
            cr.restore()

        # above the water: the glow, then the logo
        cr.save()
        self._surface_path(cr, W, cx, water, below=False)
        cr.clip()
        rise = self._glow()
        if rise > 0:
            reach = min(px * 0.95, rest_cy - 2, W / 2 - 2)
            halo = cairo.RadialGradient(cx, rest_cy, px * 0.15, cx, rest_cy, reach)
            halo.add_color_stop_rgba(0, *accent, 0.36 * rise)
            halo.add_color_stop_rgba(0.55, *accent, 0.10 * rise)
            halo.add_color_stop_rgba(1, *accent, 0)
            cr.set_source(halo)
            cr.paint()
        cr.restore()
        if pb is not None and t > 0:
            # the logo: whole above the water, fading out into the deep below it
            # (no hard straight cut where it goes through the surface)
            wl = self._surface(cx, cx, water)
            # only the logo's square takes part (the groups stay small)
            cr.save()
            cr.rectangle(cx - px * 0.6, cy - px * 0.6, px * 1.2, px * 1.2)
            cr.clip()
            low = min(self._surface(x, cx, water) for x in range(int(cx - px * 0.5), int(cx + px * 0.5) + 8, 8))
            if cy + px * 0.5 < low - 2:
                # all of it above the water: just the logo
                logo(1.0)
                cr.restore()
            else:
                self._logo_in_water(cr, W, cx, water, wl, logo)
                cr.restore()
            # its reflection on the sea once it's through, fading downwards
            out = max(0.0, min(1.0, (t - self.break_t) / 0.6))
            if self.sink_s is not None:
                out *= max(0.0, 1 - self.sink_s / 0.4)
            if out > 0:
                cr.save()
                cr.rectangle(cx - px * 0.6, water - 4, px * 1.2, px * 0.46)
                cr.clip()
                self._surface_path(cr, W, cx, water, below=True)
                cr.clip()
                cr.push_group()
                cr.translate(0, 2 * water + 2)
                cr.scale(1, -1)
                logo(1.0)
                refl = cr.pop_group()
                fall = cairo.LinearGradient(0, water, 0, water + px * 0.42)
                fall.add_color_stop_rgba(0, 0, 0, 0, 0.17 * out)
                fall.add_color_stop_rgba(1, 0, 0, 0, 0)
                cr.set_source(refl)
                cr.mask(fall)
                cr.restore()
        self._draw_rest(widget, cr, W, H, cx, cy, water, accent, spray, appear)
        return False

    def _logo_in_water(self, cr, W, cx, water, wl, logo):
        """The logo going through the surface: whole above it, fading out into the deep below."""
        px = self.px
        if True:
            cr.push_group()
            logo(1.0)
            src = cr.pop_group()
            cr.push_group()
            cr.save()
            self._surface_path(cr, W, cx, water, below=False)
            cr.set_source_rgba(0, 0, 0, 1)
            cr.fill()
            cr.restore()
            cr.save()
            self._surface_path(cr, W, cx, water, below=True)
            cr.clip()
            deep = cairo.LinearGradient(0, wl - 3, 0, wl + px * 0.14)
            deep.add_color_stop_rgba(0, 0, 0, 0, 0.9)
            deep.add_color_stop_rgba(0.45, 0, 0, 0, 0.4)
            deep.add_color_stop_rgba(1, 0, 0, 0, 0.1)
            cr.set_source(deep)
            cr.paint()
            cr.restore()
            mask = cr.pop_group()
            cr.set_source(src)
            cr.mask(mask)

    def _draw_rest(self, widget, cr, W, H, cx, cy, water, accent, spray, appear):
        """The surface, the water on the logo, the crown, the spray and the drips."""
        px, t = self.px, self.t
        # the surface line, brightest in the middle
        c = self._crossing()

        def line_at(k):
            line = cairo.LinearGradient(0, 0, W, 0)
            line.add_color_stop_rgba(0, *accent, 0)
            if c > 0:
                # dim where it crosses the logo: the sheet over it is the edge there
                line.add_color_stop_rgba(0.5 - px * 0.42 / W, *accent, k * appear)
                line.add_color_stop_rgba(0.5 - px * 0.30 / W, *accent, k * appear * (1 - 0.8 * c))
            line.add_color_stop_rgba(0.5, *accent, k * appear * (1 - 0.8 * c))
            if c > 0:
                line.add_color_stop_rgba(0.5 + px * 0.30 / W, *accent, k * appear * (1 - 0.8 * c))
                line.add_color_stop_rgba(0.5 + px * 0.42 / W, *accent, k * appear)
            line.add_color_stop_rgba(1, *accent, 0)
            return line
        if c > 0:
            # water running down its face: a thin sheet with a torn top edge
            x0, x1 = int(cx - px * 0.36), int(cx + px * 0.36)
            cr.move_to(x0, self._surface(x0, cx, water))
            for x in range(x0, x1 + 3, 3):
                d = abs(x - cx)
                win = math.exp(-(d / (px * 0.33)) ** 6)
                hgt = c * win * px * (0.06 + 0.035 * math.sin(x / (px * 0.045) + t * 9)
                                      + 0.015 * math.sin(x / (px * 0.025) - t * 15))
                cr.line_to(x, self._surface(x, cx, water) - max(0.0, hgt))
            for x in range(x1, x0 - 3, -3):
                cr.line_to(x, self._surface(x, cx, water) + 2)
            cr.close_path()
            ws = self._surface(cx, cx, water)
            sheet = cairo.LinearGradient(0, ws - px * 0.1, 0, ws + 2)
            sheet.add_color_stop_rgba(0, *spray, 0.7 * c)
            sheet.add_color_stop_rgba(1, *accent, 0.25 * c)
            cr.set_source(sheet)
            cr.fill()
        # the surface: a soft band with a thin bright line on it (not a hard edge)
        cr.move_to(0, self._surface(0, cx, water))
        for x in range(4, int(W) + 4, 4):
            cr.line_to(x, self._surface(x, cx, water))
        cr.set_source(line_at(0.6 * 0.22))
        cr.set_line_width(7)
        cr.stroke_preserve()
        cr.set_source(line_at(0.6 * 0.75))
        cr.set_line_width(1.5)
        cr.stroke()

        tb = t - self.break_t
        if not self.splash_on or tb <= 0:
            return False
        g = 1500 * px / 250
        # the crown: a sheet of water thrown up and outwards on each side as it
        # breaks through, its top torn into fingers with a bead on each tip,
        # rising, leaning out and falling back
        s = tb / 0.75
        if s < 1:
            grow = math.sin(math.pi * min(1.0, s * 1.2)) * (1 - 0.25 * s)
            fade = (1 - s) ** 0.8
            for side in (-1, 1):
                x0 = cx + side * px * 0.36                  # its foot at the logo's side
                spread = px * (0.18 + 0.20 * s)             # how far out its foot reaches
                lean = px * (0.06 + 0.30 * s)               # its top, further out still
                hgt = px * 0.40 * grow
                fingers = ((0.0, 0.70), (0.3, 1.0), (0.62, 0.78), (1.0, 0.48))

                def at(f, h):
                    """A point of the sheet: f across it (0 inner, 1 outer), h up it (0..1)."""
                    return (x0 + side * (spread * f + lean * h * (0.6 + 0.4 * f)), water - hgt * h)
                cr.move_to(*at(0, -0.02))
                x, y = at(0, 0.55)
                cr.curve_to(x0 - side * px * 0.02, water - hgt * 0.25, x, y + hgt * 0.1, x, y)
                prev = None
                tips = []
                for f, h in fingers:
                    tip = at(f, h)
                    tips.append(tip)
                    if prev is not None:
                        # the notch between two fingers
                        nf = (prev + f) / 2
                        nx, ny = at(nf, 0.45 + 0.15 * min(h, 1))
                        cr.line_to(nx, ny)
                    cr.line_to(*tip)
                    prev = f
                x, y = at(1, 0.15)
                cr.curve_to(x + side * px * 0.02, y, x, water - 2, x - side * px * 0.03, water + 2)
                cr.close_path()
                sheet = cairo.LinearGradient(0, water, 0, water - hgt)
                sheet.add_color_stop_rgba(0, *spray, 0.25 * fade)
                sheet.add_color_stop_rgba(0.6, *spray, 0.55 * fade)
                sheet.add_color_stop_rgba(1, *spray, 0.75 * fade)
                cr.set_source(sheet)
                cr.fill()
                # a bead of water on each finger, coming loose as it falls
                for i, (tx, ty) in enumerate(tips):
                    r = px * (0.016 + 0.006 * (i % 2)) * (1 - 0.3 * s)
                    cr.arc(tx + side * lean * 0.15 * s, ty - hgt * 0.12 * s, r, 0, 2 * math.pi)
                    cr.set_source_rgba(*spray, 0.85 * fade)
                    cr.fill()
        # the spray: drops flying out and falling back
        for side, off, vx, vy, r, delay in self.drops:
            tt = tb - delay
            if tt <= 0:
                continue
            x = cx + side * (px * 0.40 + off) + vx * tt
            y = water - (vy * tt - 0.5 * g * tt * tt)
            if y > water + 2 or tt > 1.2:
                continue
            cr.arc(x, y, r, 0, 2 * math.pi)
            cr.set_source_rgba(*spray, 0.85 * max(0.0, 1 - tt / 1.2))
            cr.fill()
        # water running off it, back into the sea
        out = t - self.RISE * 0.75
        if out > 0:
            for dx, delay, r in self.drips:
                tt = out - delay
                if tt <= 0:
                    continue
                x = cx + dx
                y = cy + px * 0.38 + 0.5 * g * 0.6 * tt * tt
                if y > water:
                    continue
                cr.arc(x, y, r, 0, 2 * math.pi)
                cr.set_source_rgba(*spray, 0.8)
                cr.fill()
        return False


class StormBackdrop(Gtk.DrawingArea):
    """The PlunderOS storm (user 12-06) behind a card: the picture covering the area at the screen's own pixels,
    darkened toward the side the words are on (shade: 'left' for a banner, 'all' for a card's whole background),
    rounded corners. Drawn from a cached surface - one paint per draw."""

    def __init__(self, path: Path, shade: str = "left", radius: float = 18, focus_y: float = 0.5,
                 strength: float = 1.0):
        super().__init__()
        self.path, self.shade, self.radius, self.focus_y, self.strength = path, shade, radius, focus_y, strength
        self._surf = None
        self.connect("draw", self._draw)

    def _surface(self, w: int, h: int, scale: int):
        key = (w, h, scale)
        if self._surf is None or self._surf[0] != key:
            surf = None
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file(str(self.path))
                iw, ih = pb.get_width(), pb.get_height()
                k = max(w * scale / iw, h * scale / ih)          # cover
                sw, sh = max(1, round(iw * k)), max(1, round(ih * k))
                pb = pb.scale_simple(sw, sh, GdkPixbuf.InterpType.BILINEAR)
                x0 = max(0, (sw - w * scale) // 2)
                y0 = max(0, min(sh - h * scale, round((sh - h * scale) * self.focus_y)))
                pb = pb.new_subpixbuf(x0, y0, min(w * scale, sw - x0), min(h * scale, sh - y0))
                surf = Gdk.cairo_surface_create_from_pixbuf(pb, scale, None)
            except (GLib.Error, ValueError):
                surf = None
            self._surf = (key, surf)
        return self._surf[1]

    def paint(self, widget, cr):
        """Draw onto another widget's background (connect its "draw": children are drawn after)."""
        self._draw(widget, cr)
        return False

    def _draw(self, widget, cr):
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        if w < 2 or h < 2:
            return False
        surf = self._surface(w, h, widget.get_scale_factor())
        bg = _hex_rgb(P["bg_alt"])
        cr.save()
        _rounded(cr, 0, 0, w, h, self.radius)
        cr.clip()
        if surf is not None:
            cr.set_source_surface(surf, 0, 0)
            cr.paint()
        s = self.strength
        if self.shade == "left":
            g = cairo.LinearGradient(0, 0, w, 0)
            g.add_color_stop_rgba(0, *bg, 0.94 * s)
            g.add_color_stop_rgba(0.42, *bg, 0.80 * s)
            g.add_color_stop_rgba(1, *bg, 0.12 * s)
            cr.set_source(g)
            cr.paint()
            v = cairo.LinearGradient(0, 0, 0, h)
            v.add_color_stop_rgba(0.55, *bg, 0)
            v.add_color_stop_rgba(1, *bg, 0.55 * s)
            cr.set_source(v)
            cr.paint()
        else:
            raised = _hex_rgb(P["bg_raised"])
            cr.set_source_rgba(*raised, 0.86 * s)
            cr.paint()
            v = cairo.LinearGradient(0, 0, 0, h)
            v.add_color_stop_rgba(0, *raised, 0.0)
            v.add_color_stop_rgba(0.5, *raised, 0.35 * s)
            v.add_color_stop_rgba(1, *raised, 0.6 * s)
            cr.set_source(v)
            cr.paint()
        cr.restore()
        _rounded(cr, 0.5, 0.5, w - 1, h - 1, self.radius)
        cr.set_source_rgba(*_accent_rgb(), 0.22)
        cr.set_line_width(1)
        cr.stroke()
        return False
