# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Rigging: panel, shortcuts, microphone and system tweaks.

Panel tab = a drawn panel (only a few made-up icons - it is a picture, not a copy of the user's panel) with
PlunderGear's three panel buttons on it: Keep awake, Do not disturb, Updates. Switch them on below, drag them on
the picture (left end / next to the tray / right end, in any order). Under it: Windows (focus, virtual
desktops). Everything is drawn first - only Apply changes the real panel."""

import math
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

from plundergear.attempt import attempt
from plundergear import dialogs  # noqa: E402
from plundergear.dialogs import no_wheel
from plundergear import i18n, plasma, reflow, theme  # noqa: E402
from plundergear import tray as tray_mod  # noqa: E402
from plundergear.i18n import tr  # noqa: E402

TABS = [("panel", "Panel"), ("widgets", "Widgets"), ("shortcuts", "Shortcuts"), ("microphone", "Microphone"), ("tweaks", "Tweaks"),
        ("firstaid", "First aid"), ("kernels", "Kernels"), ("grub", "GRUB"), ("look", "PlunderOS")]

KDE_ONLY = ("look", "widgets")

SOON = {
    # the old sidebar's Colours (SOON) lives here now (user 11-30): Desktop > Look
    "look": ["The PlunderGear colour scheme and accent", "Wallpaper, login screen (SDDM) and boot splash",
             "GRUB theme, Plasma theme, icons and cursor", "Terminal colours that follow the theme"],
    "tweaks": ["Browser profile in RAM (faster browser, less SSD writing)",
               "Process priorities (games and the desktop first)", "Out-of-memory guard (no frozen PC)",
               "zram, gaming memory map limit, faster shutdown, journal size... each with a plain sentence"],
}

ZONES = [("left", "Left end"), ("tray", "Next to the tray"), ("right", "Right end")]
TRAY = "org.kde.plasma.systemtray"
OWN = {"keepawake": "hu.ikraja.plundergear.keepawake", "dnd": "hu.ikraja.plundergear.dnd",
       "updates": "hu.ikraja.plundergear.updates", "gamemode": "hu.ikraja.plundergear.gamemode",
       "micmute": "hu.ikraja.plundergear.micmute", "audioswitch": "hu.ikraja.plundergear.audioswitch",
       "controllers": "hu.ikraja.plundergear.controllers", "snapshot": "hu.ikraja.plundergear.snapshot",
       "cleanup": "hu.ikraja.plundergear.cleanup"}
ASSETS = Path(__file__).resolve().parent / "assets"


def _label(text, css="", wrap=False, xalign=0.0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap or "hero-title" in css.split():       # a big title folds too: big letters, a narrow window (user 12-14)
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lbl


def _card(*classes, vertical=True, spacing=12) -> Gtk.Box:
    from plundergear import reflow
    return reflow.card_box(classes, vertical, spacing)


def _button(text, css="chip", cb=None, sensitive=True, icon=None) -> Gtk.Button:
    b = Gtk.Button()
    if icon:
        box = Gtk.Box(spacing=8)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        img.set_pixel_size(18)
        box.pack_start(img, False, False, 0)
        if text:
            box.pack_start(Gtk.Label(label=text), False, False, 0)
        b.add(box)
    else:
        b.set_label(text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.set_sensitive(sensitive)
    if cb:
        # after the click, never inside it: the callback often rebuilds the box this very button sits in
        # (a button freed inside its own "clicked" crashed GTK in a size request)
        b.connect("clicked", lambda *_: GLib.idle_add(lambda: cb() and False))
    return b


def _chips(options: List[Tuple[str, str]], current: str, on_pick) -> Gtk.Box:
    row = Gtk.Box(spacing=6)
    for key, text in options:
        b = _button(text, "chip" + (" chip-on" if key == current else ""), cb=lambda k=key: on_pick(k))
        row.pack_start(b, False, False, 0)
    return row


def _field(title: str, widget: Gtk.Widget, note: str = "") -> Gtk.Box:
    row = Gtk.Box(spacing=14)
    t = _label(title, "rig-field")
    t.set_size_request(130, -1)
    t.set_valign(Gtk.Align.CENTER)
    row.pack_start(t, False, False, 0)
    row.pack_start(widget, False, False, 0)
    if note:
        row.pack_start(_label(note, "card-note", wrap=True), True, True, 0)
    return row


def _the(title: str) -> str:
    """"the CachyOS kernel", but "Arch's kernel" (no "the" before a possessive). Other languages: the name alone."""
    return title if i18n.language() != "en" or "'s " in title or title.startswith("Kernel ") else "the " + title


def _rgb(hexs: str):
    return tuple(int(hexs[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _round(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


_ICON_CACHE = {}


def role_icon(role: str, size: int):
    """The button's own picture as a pixbuf (drawn as a mask on the panel, so it takes any colour)."""
    key = (role, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pb = None
    if role == "keepawake":
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_size(
                str(ASSETS / "plasmoid" / OWN["keepawake"] / "contents/icons/cup.svg"), size, size)
        except GLib.Error:
            pb = None
    names = {"dnd": ["notifications-symbolic", "notifications"],
             "updates": ["download-symbolic", "folder-download-symbolic", "system-software-update"],
             "keepawake": ["caffeine-cup-empty", "system-suspend-uninhibited"],
             "gamemode": ["speedometer"],
             "micmute": ["microphone-sensitive-symbolic", "microphone-sensitive", "audio-input-microphone"],
             "audioswitch": ["audio-headphones-symbolic", "audio-headphones"],
             "controllers": ["input-gamepad-symbolic", "input-gamepad"],
             "snapshot": ["camera-photo-symbolic", "camera-photo"],
             "cleanup": ["edit-clear-all-symbolic", "edit-clear-all"]}[role]
    th = Gtk.IconTheme.get_default()
    for n in names:
        if pb is not None:
            break
        try:
            pb = th.load_icon(n, size, Gtk.IconLookupFlags.FORCE_SIZE)
        except GLib.Error:
            continue
    _ICON_CACHE[key] = pb
    return pb


def _kde_title(text: str, why: str) -> Gtk.Widget:
    """A card title with the KDE ONLY tag next to it (user 12-01: said once per card, not on every tile)."""
    row = Gtk.Box(spacing=10)
    row.pack_start(_label(text, "hero-title"), False, False, 0)
    tag = _label("KDE ONLY", "news-tag")
    tag.set_valign(Gtk.Align.CENTER)
    tag.set_tooltip_text(why)
    row.pack_start(tag, False, False, 0)
    return row


def update_check_dialog(parent) -> bool:
    """When PlunderGear and its panel widget look for updates (user 12-01): the gear on the PlunderGear Update
    tile and on Updates. One setting for both (~/.config/plundergear/update-check.json). True = saved."""
    from plundergear import dialogs
    cur = tray_mod.check_settings()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    box.set_margin_top(6)
    spin = Gtk.SpinButton.new_with_range(1, 99, 1)
    spin.set_value(cur["every"])
    spin.set_valign(Gtk.Align.CENTER)
    unit = Gtk.ComboBoxText()
    unit.append("minutes", "minutes")
    unit.append("hours", "hours")
    unit.set_active_id(cur["unit"])
    unit.set_valign(Gtk.Align.CENTER)
    # user 12-01: "when the computer starts" goes with any schedule; the schedules exclude each other
    start = Gtk.CheckButton()
    scol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
    scol.pack_start(_label("When the computer starts", "card-value-sm"), False, False, 0)
    scol.pack_start(_label("Once, right after you log in", "card-note"), False, False, 0)
    start.add(scol)
    start.set_active(cur["start"])
    box.pack_start(start, False, False, 0)
    sep = _label("AND", "card-title")
    sep.set_margin_top(8)
    box.pack_start(sep, False, False, 0)
    radios = {}
    first = None
    for rep, title in (("hourly", "Every hour"), ("custom", "Every"), ("none", "Not on a schedule")):
        r = Gtk.RadioButton.new_from_widget(first)
        first = first or r
        r.add(_label(title, "card-value-sm"))
        r.set_active(cur["repeat"] == rep)
        radios[rep] = r
        if rep == "custom":
            # NEXT to the radio, not inside it: a button takes every click of its child - the number and
            # the unit could not be used (user 12-02)
            row = Gtk.Box(spacing=10)
            row.pack_start(r, False, False, 0)
            row.pack_start(spin, False, False, 0)
            row.pack_start(unit, False, False, 0)
            box.pack_start(row, False, False, 0)
        else:
            box.pack_start(r, False, False, 0)
    manual = _label("Only when you ask (Check again, or right click the panel button)",
                    "card-note", wrap=True)
    manual.set_margin_top(6)
    manual.set_no_show_all(True)
    box.pack_start(manual, False, False, 0)

    def say(*_a):
        manual.set_visible(not start.get_active() and radios["none"].get_active())
    start.connect("toggled", say)
    for r in radios.values():
        r.connect("toggled", say)
    say()
    # touching the number picks "Every…"
    spin.connect("value-changed", lambda *_: radios["custom"].set_active(True))
    unit.connect("changed", lambda *_: radios["custom"].set_active(True))
    ok, _i = dialogs.ask(parent, None, "Looking for updates",
                         "When PlunderGear and its panel button look for updates.", ok="Save", field=box)
    if not ok:
        return False
    rep = next(m for m, r in radios.items() if r.get_active())
    tray_mod.set_check_settings(start.get_active(), rep, spin.get_value_as_int(), unit.get_active_id() or "hours")
    from plundergear import toast
    toast.show("Update check settings saved")
    return True


# ====================================================================== the panel model



def _draw_gear(w, cr):
    """A plain cogwheel in the text colour: 8 teeth, a hole in the middle."""
    a = w.get_allocation()
    cx, cy, r = a.width / 2, a.height / 2, min(a.width, a.height) / 2
    col = w.get_style_context().get_color(w.get_state_flags())
    cr.set_source_rgba(col.red, col.green, col.blue, col.alpha)
    teeth, outer, inner = 8, r * 0.98, r * 0.72
    for k in range(teeth * 2):
        ang0 = math.pi * 2 * k / (teeth * 2)
        ang1 = math.pi * 2 * (k + 1) / (teeth * 2)
        rad = outer if k % 2 == 0 else inner
        for ang in (ang0, ang1):
            x, y = cx + rad * math.cos(ang), cy + rad * math.sin(ang)
            if k == 0 and ang == ang0:
                cr.move_to(x, y)
            else:
                cr.line_to(x, y)
    cr.close_path()
    cr.new_sub_path()
    cr.arc_negative(cx, cy, r * 0.32, 0, -2 * math.pi)
    cr.set_fill_rule(1)                      # even-odd: the hole stays open
    cr.fill()
    return False

class PanelModel:
    """Where our three buttons sit on the real panel: zone (left end / next to the tray / right end) + order.
    Every other widget keeps its place; the new order is built around them."""

    @staticmethod
    def panel(lay: plasma.Layout) -> Optional[plasma.Panel]:
        return next((p for p in lay.panels if any(w.type == TRAY for w in p.widgets)),
                    lay.panels[0] if lay.panels else None)

    @staticmethod
    def zones(p: plasma.Panel):
        """{zone: [widgets of our roles, in order]}"""
        out = {"left": [], "tray": [], "right": []}
        ws = p.widgets
        first_other = next((i for i, w in enumerate(ws) if plasma.role_of(w.type) is None), len(ws))
        tray_i = next((i for i, w in enumerate(ws) if w.type == TRAY), None)
        for i, w in enumerate(ws):
            if plasma.role_of(w.type) is None:
                continue
            if i < first_other:
                out["left"].append(w)
            elif tray_i is not None and i > tray_i:
                out["right"].append(w)
            else:
                out["tray"].append(w)
        return out

    @staticmethod
    def can_step(p: plasma.Panel, w, d: int) -> bool:
        z = PanelModel.zones(p)
        name = next(k for k, ws in z.items() if w in ws)
        i = z[name].index(w)
        if d < 0:
            return not (name == "left" and i == 0)
        return not (name == "right" and i == len(z[name]) - 1)

    @staticmethod
    def step(p: plasma.Panel, w, d: int):
        """One place left (-1) / right (+1); at a zone's end it hops into the next zone."""
        order = ["left", "tray", "right"]
        z = PanelModel.zones(p)
        name = next(k for k, ws in z.items() if w in ws)
        ws = z[name]
        i = ws.index(w)
        if 0 <= i + d < len(ws):
            ws.insert(i + d, ws.pop(i))
        else:
            k = order.index(name) + d
            if not 0 <= k < 3:
                return
            ws.remove(w)
            nxt = z[order[k]]
            if d > 0:
                nxt.insert(0, w)
            else:
                nxt.append(w)
        PanelModel.rebuild(p, z)

    @staticmethod
    def rebuild(p: plasma.Panel, zones):
        others = [w for w in p.widgets if plasma.role_of(w.type) is None]
        tray_i = next((i for i, w in enumerate(others) if w.type == TRAY), len(others))
        p.widgets = zones["left"] + others[:tray_i] + zones["tray"] + others[tray_i:] + zones["right"]


# ====================================================================== the drawn panel
class PanelStrip(Gtk.DrawingArea):
    """A made-up panel: menu, three app squares, tray dots and a clock are only decoration; our buttons are real
    and can be dragged. Drop places are the gaps in the three zones."""

    H = 100

    def __init__(self, page: "RiggingPage"):
        super().__init__()
        self.page = page
        self.hover = None
        self.drag = None
        self.arrows = []                 # [(direction, rect, enabled)] above the picked button
        self.set_size_request(-1, self.H)
        self.set_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("draw", self._draw)
        self.connect("motion-notify-event", self._motion)
        self.connect("button-press-event", self._press)
        self.connect("button-release-event", self._release)
        self.connect("leave-notify-event", lambda *_: self._set_hover(None))

    # ---- geometry: a list of (what, rect); what = ("btn", widget) / ("deco", name)
    def _layout(self, zones):
        a = self.get_allocation()
        t = 48.0
        px, py, pw = 10.0, a.height - t - 10, a.width - 20.0     # room above it for the arrows
        b = t + 2                      # one button's room
        items = []

        def put(seq, x):
            for what, ln in seq:
                items.append((what, (x, py, ln, t)))
                x += ln
            return x

        left = [(("btn", w), b) for w in zones["left"]]
        mid = [(("deco", "menu"), t), (("deco", "apps"), 3 * (t - 6))]
        tray = [(("btn", w), b) for w in zones["tray"]]
        end = [(("deco", "tray"), 4 * 26.0), (("deco", "clock"), 70.0)]
        right = [(("btn", w), b) for w in zones["right"]]
        x = put(left, px + 10)
        put(mid, x + 4)
        rest = sum(ln for _w, ln in tray + end + right)
        x = put(tray, px + pw - 10 - rest)
        x = put(end, x)
        put(right, x)
        return (px, py, pw, t), items

    def _slots(self, zones, items):
        """Where a dragged button can land: (zone, index, x) for every gap in every zone."""
        rects, deco = {}, {}
        for what, r in items:
            if what[0] == "btn":
                rects[id(what[1])] = r
            else:
                deco[what[1]] = r
        out = []
        for zone in ("left", "tray", "right"):
            ws = zones[zone]
            if ws:
                xs = [rects[id(w)][0] for w in ws] + [rects[id(ws[-1])][0] + rects[id(ws[-1])][2]]
            else:
                xs = [{"left": deco["menu"][0] - 4, "tray": deco["tray"][0] - 4,
                       "right": deco["clock"][0] + deco["clock"][2] + 4}[zone]]
            for i, x in enumerate(xs):
                out.append((zone, i, x))
        return out

    # ---- drawing
    def _draw(self, _w, cr):
        page = self.page
        if page.panel_new is None:
            return False
        zones = PanelModel.zones(page.panel_new)
        (px, py, pw, t), items = self._layout(zones)
        acc = _rgb(theme.P["accent"])
        _round(cr, px, py, pw, t, 14)
        cr.set_source_rgba(0.04, 0.13, 0.14, 1)
        cr.fill_preserve()
        cr.set_source_rgba(*acc, 0.25)
        cr.set_line_width(1.2)
        cr.stroke()
        dragging = self.drag if (self.drag and self.drag.get("moved")) else None
        self.arrows = []
        for what, (x, y, w, h) in items:
            if what[0] == "deco":
                self._deco(cr, what[1], x, y, w, h, acc)
                continue
            wd = what[1]
            if dragging and dragging["w"] is wd:
                continue
            role = plasma.role_of(wd.type)
            on, hov = page.sel is wd, self.hover is wd
            bx, by, bs = x + (w - (h - 8)) / 2, y + 4, h - 8
            if on or hov:                           # a soft glow: it can be picked
                for k in range(3):
                    _round(cr, bx - 2 - k * 2, by - 2 - k * 2, bs + 4 + k * 4, bs + 4 + k * 4, 11 + k * 2)
                    cr.set_source_rgba(*acc, 0.10 if on else 0.05)
                    cr.fill()
            _round(cr, bx, by, bs, bs, 9)
            cr.set_source_rgba(*acc, 0.38 if on else 0.22 if hov else 0.12)
            cr.fill()
            _round(cr, bx + 0.5, by + 0.5, bs - 1, bs - 1, 9)
            cr.set_source_rgba(*acc, 1.0 if on else 0.75 if hov else 0.45)
            cr.set_line_width(1.6 if on else 1.2)
            if wd.id < 0:                           # switched on here, not applied yet
                cr.set_dash([4, 3])
            cr.stroke()
            cr.set_dash([])
            self._icon(cr, role, bx + bs / 2, by + bs / 2, 24)
            if on and not dragging:
                self._draw_arrows(cr, page.panel_new, wd, bx + bs / 2, by - 8, acc)
        if not any(zones.values()):
            cr.select_font_face("Inter", 0, 0)
            cr.set_font_size(12)
            cr.set_source_rgba(1, 1, 1, 0.45)
            txt = "Switch a button on below - it shows up here"
            ext = cr.text_extents(txt)
            cr.move_to(px + (pw - ext.width) / 2, py - 8)
            cr.show_text(txt)
        if dragging:
            near = dragging.get("slot")
            for zone, i, x in self._slots(zones, items):
                hot = near == (zone, i)
                cr.set_source_rgba(*acc, 1.0 if hot else 0.30)
                cr.rectangle(x - (2 if hot else 1), py + 6, 4 if hot else 2, t - 12)
                cr.fill()
            role = plasma.role_of(dragging["w"].type)
            mx, my = dragging["mx"], dragging["my"]
            _round(cr, mx - 20, my - 20, 40, 40, 9)
            cr.set_source_rgba(*acc, 0.35)
            cr.fill()
            self._icon(cr, role, mx, my, 24)
            if near:
                cr.select_font_face("Inter", 0, 1)
                cr.set_font_size(12)
                txt = dict(ZONES)[near[0]]
                ext = cr.text_extents(txt)
                cr.set_source_rgba(0.92, 0.97, 0.95, 1)
                cr.move_to(min(max(8, mx - ext.width / 2), self.get_allocated_width() - ext.width - 8), py - 8)
                cr.show_text(txt)
        return False

    def _draw_arrows(self, cr, p, wd, cx, bottom, acc):
        """◀ ▶ above the picked button: each click moves it one place."""
        r = 14
        for d, ax in ((-1, cx - r - 4), (1, cx + r + 4)):
            ok = PanelModel.can_step(p, wd, d)
            ay = bottom - r
            cr.arc(ax, ay, r, 0, 2 * math.pi)
            cr.set_source_rgba(*acc, 0.95 if ok else 0.18)
            cr.fill()
            cr.set_source_rgba(0.02, 0.08, 0.07, 1) if ok else cr.set_source_rgba(1, 1, 1, 0.35)
            cr.set_line_width(2.4)
            cr.move_to(ax + 3 * d * -1 + (2 if d > 0 else -2) * -1, ay - 5)
            cr.line_to(ax + 4 * d, ay)
            cr.line_to(ax + 3 * d * -1 + (2 if d > 0 else -2) * -1, ay + 5)
            cr.stroke()
            self.arrows.append((d, (ax - r, ay - r, 2 * r, 2 * r), ok))

    def _icon(self, cr, role, cx, cy, size):
        pb = role_icon(role, size)
        if pb is None:
            return
        cr.save()
        Gdk.cairo_set_source_pixbuf(cr, pb, cx - size / 2, cy - size / 2)
        pat = cr.get_source()
        cr.set_source_rgba(0.93, 0.97, 0.96, 1)
        cr.mask(pat)
        cr.restore()

    def _deco(self, cr, name, x, y, w, h, acc):
        cy = y + h / 2
        if name == "menu":
            for i in range(4):
                ang = i * math.pi / 2 + math.pi / 4
                cr.arc(x + w / 2 + math.cos(ang) * 7, cy + math.sin(ang) * 7, 3, 0, 2 * math.pi)
                cr.set_source_rgba(*acc, 0.9)
                cr.fill()
        elif name == "apps":
            cols = [(0.35, 0.55, 0.85), (0.92, 0.55, 0.25), (0.55, 0.62, 0.66)]
            s = h - 18
            for i, c in enumerate(cols):
                _round(cr, x + 6 + i * (w / 3), cy - s / 2, s, s, 6)
                cr.set_source_rgba(*c, 0.55)
                cr.fill()
        elif name == "tray":
            for i in range(4):
                _round(cr, x + 6 + i * 26, cy - 7, 14, 14, 4)
                cr.set_source_rgba(1, 1, 1, 0.22)
                cr.fill()
        elif name == "clock":
            cr.select_font_face("Inter", 0, 1)
            cr.set_font_size(15)
            cr.set_source_rgba(1, 1, 1, 0.55)
            ext = cr.text_extents("12:00")
            cr.move_to(x + (w - ext.width) / 2, cy + ext.height / 2)
            cr.show_text("12:00")

    # ---- input
    def _hit(self, x, y):
        if self.page.panel_new is None:
            return None
        _p, items = self._layout(PanelModel.zones(self.page.panel_new))
        for what, (ix, iy, iw, ih) in items:
            if what[0] == "btn" and ix <= x <= ix + iw and iy <= y <= iy + ih:
                return what[1]
        return None

    def _set_hover(self, w):
        if w is not self.hover:
            self.hover = w
            self.queue_draw()

    def _arrow_at(self, x, y):
        for d, (ax, ay, aw, ah), ok in self.arrows:
            if ax <= x <= ax + aw and ay <= y <= ay + ah:
                return d, ok
        return None

    def _press(self, _w, ev):
        if ev.button != 1 or ev.type != Gdk.EventType.BUTTON_PRESS:
            return False
        arrow = self._arrow_at(ev.x, ev.y)
        if arrow is not None:
            if arrow[1] and self.page.sel is not None:
                PanelModel.step(self.page.panel_new, self.page.sel, arrow[0])
                self.page.changed()
                self.queue_draw()
            return True
        w = self._hit(ev.x, ev.y)
        self.drag = {"w": w, "x0": ev.x, "y0": ev.y, "mx": ev.x, "my": ev.y, "moved": False} if w else None
        if w is None and self.page.sel is not None:
            self.page.pick(None)
        return True

    def _motion(self, _w, ev):
        d = self.drag
        if d is None:
            hit = self._hit(ev.x, ev.y)
            self._set_hover(hit)
            hand = hit is not None or self._arrow_at(ev.x, ev.y) is not None
            if hand != getattr(self, "_hand", False) and self.get_window() is not None:
                self._hand = hand
                self.get_window().set_cursor(
                    Gdk.Cursor.new_from_name(self.get_display(), "pointer") if hand else None)
            return False
        if not d["moved"] and abs(ev.x - d["x0"]) + abs(ev.y - d["y0"]) < 5:
            return True
        d["moved"] = True
        d["mx"], d["my"] = ev.x, ev.y
        zones = PanelModel.zones(self.page.panel_new)
        _p, items = self._layout(zones)
        best = min(self._slots(zones, items), key=lambda s: abs(s[2] - ev.x))
        d["slot"] = (best[0], best[1])
        self.queue_draw()
        return True

    def _release(self, _w, ev):
        d, self.drag = self.drag, None
        if d is None:
            return False
        if not d["moved"]:
            self.page.pick(None if self.page.sel is d["w"] else d["w"])
            return True
        if d.get("slot"):
            p = self.page.panel_new
            zones = PanelModel.zones(p)
            zone, idx = d["slot"]
            w = d["w"]
            for z in zones.values():           # an index past the button's old place shifts by one
                if w in z:
                    if z is zones[zone] and z.index(w) < idx:
                        idx -= 1
                    z.remove(w)
            zones[zone].insert(min(idx, len(zones[zone])), w)
            PanelModel.rebuild(p, zones)
            self.page.changed()
        self.queue_draw()
        return True


# ====================================================================== the page
class RiggingPage:
    def __init__(self, cargo=None):
        self.cargo = cargo                           # its job line installs what OCR needs
        self.fa_versions = {}                        # kernel -> what its version window opens with
        tab = os.environ.get("PLUNDERGEAR_RIG_TAB") or "panel"
        self.tab = tab if tab in dict(TABS) and (tab not in KDE_ONLY or tray_mod.on_kde()) else "panel"
        self.deck = None                             # Desktop > Widgets: the graphics cards' names, drivetemp
        self.old: Optional[plasma.Layout] = None     # as it is
        self.new: Optional[plasma.Layout] = None     # as it will be after Apply (drawn)
        self.sel = None                              # the picked button (a PWidget)
        self.busy: Optional[str] = None
        self._next_id = -1
        self.mic = None                              # (State, [Mic]) once read
        self.mic_busy: Optional[str] = None
        self.mic_tune: Optional[dict] = None         # the filter's tuning as the sliders show it
        self._tune_due = {}                          # debounce timers: live / save
        self._meter_tick = 0

        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.widget.set_overlay_scrolling(False)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for side in ("top", "bottom", "start", "end"):
            getattr(outer, f"set_margin_{side}")(28 if side in ("top", "bottom") else 32)
        self.widget.add(outer)
        self.title_lbl = _label("Rigging", "page-title")
        self.sub_lbl = _label("Panel buttons, windows, shortcuts, microphone and tweaks", "page-sub")
        outer.pack_start(self.title_lbl, False, False, 0)
        outer.pack_start(self.sub_lbl, False, False, 0)
        tabs = Gtk.Box(spacing=8)
        self.tabs_row = tabs
        self.tab_buttons = {}
        for key, title in TABS:
            if key in KDE_ONLY and not tray_mod.on_kde():    # Look (12-03), Widgets (12-09): KDE only
                continue
            b = Gtk.Button(label=title)
            b.get_style_context().add_class("chip")
            b.get_style_context().add_class("tab-chip")
            b.connect("clicked", lambda _b, k=key: self._tab_clicked(k))
            tabs.pack_start(b, False, False, 0)
            self.tab_buttons[key] = b
        outer.pack_start(tabs, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        outer.pack_start(self.body, False, False, 0)
        self.strip = PanelStrip(self)
        self.on_count = None                      # the app's sidebar badge (First aid problems)
        GLib.timeout_add_seconds(4, lambda: self._fa_check() and False)
        GLib.timeout_add_seconds(1800, lambda: (self._fa_check(), True)[1])
        if cargo is not None:
            # a job elsewhere changed the system (Dry dock clean-up removed the left-overs, an update brought new
            # settings files ...): First aid looks again, or it keeps offering what is already gone
            if not hasattr(cargo, "finished_hooks"):
                cargo.finished_hooks = []
            cargo.finished_hooks.append(self._fa_job_elsewhere)
        self.widget.connect("map", self._on_map)
        # another page: the live test stops; back here: the Microphone tab is drawn again (Listen live ready)
        self.widget.connect("unmap", lambda *_: self._listen_off())
        self.widget.connect("map", lambda *_: self.tab == "microphone" and GLib.idle_add(
            lambda: self.tab == "microphone" and self.show_tab("microphone") and False))
        self.show_tab(self.tab)

    def _on_map(self, *_):
        """Read the real panel again each time the page opens (Dry dock's switch may have changed it) -
        unless something drawn here waits for Apply."""
        if self.busy:
            return
        if self.old is None or not plasma.changes(self.old, self.new):
            self.reload()

    @property
    def panel_new(self) -> Optional[plasma.Panel]:
        return PanelModel.panel(self.new) if self.new is not None and self.new.ok else None

    # ---------------------------------------------------------------- data
    def reload(self):
        def work():
            lay = attempt(lambda e: plasma.Layout(ok=False, error=str(e)), plasma.read_layout)
            GLib.idle_add(self._loaded, lay)
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, lay):
        self.old, self.new = lay, plasma.clone(lay)
        self.sel = None
        if self.tab == "panel":
            self.show_tab("panel")
        return False

    def changed(self):
        """The drawn copy changed: rebuild the page once, after the signal that asked for it (a switch or a
        button must not be destroyed inside its own handler)."""
        if not getattr(self, "_change_due", False):
            self._change_due = True
            GLib.idle_add(self._changed_now)

    def _changed_now(self):
        self._change_due = False
        p = self.panel_new
        if self.sel is not None and (p is None or self.sel not in p.widgets):
            self.sel = None
        if self.tab == "panel":
            self.show_tab("panel")
        return False

    def pick(self, w):
        self.sel = w
        self.changed()

    # ---------------------------------------------------------------- tabs
    def _tab_clicked(self, key: str):
        if key == "microphone" and not self.mic_busy:
            self.mic = None                      # read the microphones again (one may be plugged in since)
        self.show_tab(key)

    def show_tab(self, key: str):
        if key != "microphone":
            self._listen_off()
        self.tab = key
        for k, b in self.tab_buttons.items():
            ctx = b.get_style_context()
            (ctx.add_class if k == key else ctx.remove_class)("chip-on")
        # the drawing is kept: out of its old frame first (a dropped container destroys its children)
        if self.strip.get_parent() is not None:
            self.strip.get_parent().remove(self.strip)
        for c in self.body.get_children():
            self.body.remove(c)
        if key == "panel":
            self._build_panel()
        elif key == "shortcuts":
            self._build_shortcuts()
        elif key == "microphone":
            self._build_microphone()
        elif key == "tweaks":
            self._build_tweaks()
        elif key == "firstaid":
            self._build_firstaid()
            self._only_part(before="Kernels")
        elif key == "kernels":                     # System > Kernels (11-30): First aid's kernel part alone
            self._build_firstaid()
            self._only_part(after="Kernels")
        elif key == "grub":                        # System > GRUB (user 12-16)
            self._build_grub()
        elif key == "look":
            self._build_look()
        elif key == "widgets":
            self._build_widgets()
        else:
            c = _card()
            c.pack_start(_label("COMING NEXT", "card-title"), False, False, 0)
            for item in SOON.get(key, []):
                row = Gtk.Box(spacing=10)
                row.pack_start(_label("•", "soon-dot"), False, False, 0)
                row.pack_start(_label(item, "soon-item", wrap=True), True, True, 0)
                c.pack_start(row, False, False, 0)
            self.body.pack_start(c, False, False, 0)
        self.body.show_all()

    # ------------------------------------------------------------------ GRUB (user 12-16)
    def _build_grub(self):
        from plundergear import grub
        if not grub.here():
            c = _card()
            c.pack_start(_label("This computer doesn't start with GRUB", "card-value"), False, False, 0)
            c.pack_start(_label("Its start-up menu is made by another boot loader, so there is nothing to set here.",
                                "card-note", wrap=True), False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        from plundergear.grub_view import GrubView
        if getattr(self, "grub_view", None) is None:
            self.grub_view = GrubView()
        elif not self.grub_view.busy and not self.grub_view.changed():
            self.grub_view.cd = grub.countdown()           # changed elsewhere since (a terminal, an update)
            self.grub_view.menu = grub.saved_menu() or self.grub_view.menu
            self.grub_view._take()
            self.grub_view.build()
        if self.grub_view.get_parent() is not None:
            self.grub_view.get_parent().remove(self.grub_view)
        self.body.pack_start(self.grub_view, False, False, 0)

    # ------------------------------------------------------------------ Widgets (user 12-09: not only from Deck)
    def _build_widgets(self):
        """Deck's Desktop widgets window, as a tab: put Right now's cards on the desktop, look after them."""
        from plundergear.desk_widgets_window import WidgetsView
        deck = self.deck
        info = getattr(deck, "info", None) if deck is not None else None
        if info is not None:
            names = [g["name"] for g in (info.gpus or [])]
        else:
            from plundergear import sysinfo
            names = [g["name"] for g in sysinfo._gpus()]
        self.widgets_view = WidgetsView(names, self.cargo,
                                        deck._switch_on_drivetemp if deck is not None else None)
        self.body.pack_start(self.widgets_view.widget, False, False, 0)

    # ------------------------------------------------------------------ PlunderOS (the old Look tab; user 12-04)
    def _build_look(self):
        from plundergear.plunderos_view import PlunderOSView
        self.os_view = PlunderOSView(self)
        self.os_view.build(self.body)

    def _build_panel(self):
        if self.new is None:
            sp = Gtk.Box(spacing=10)
            spin = Gtk.Spinner()
            spin.start()
            sp.pack_start(spin, False, False, 0)
            sp.pack_start(_label("Looking at your panel…", "page-sub"), False, False, 0)
            self.body.pack_start(sp, False, False, 0)
            return
        if not self.new.ok or self.panel_new is None:
            c = _card()
            c.pack_start(_label("Plasma didn't answer", "hero-title"), False, False, 0)
            c.pack_start(_label("The panel can be set up here while Plasma runs. " + self.new.error,
                                "card-note", wrap=True), False, False, 0)
            again = _button("Try again", "accent", cb=self.reload)
            again.set_halign(Gtk.Align.START)
            c.pack_start(again, False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        lines = plasma.changes(self.old, self.new)
        # --- the panel picture + the three switches; the plan sits in the card's head (nothing jumps)
        c = _card(spacing=14)
        head = Gtk.Box(spacing=10)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_kde_title("Panel buttons", "KDE Plasma panel widgets - other desktops don't have them"),
                     False, False, 0)
        t.pack_start(_label("Switch them on below. Drag one on the panel to move it.",
                            "card-note"), False, False, 0)
        head.pack_start(t, True, True, 0)
        if self.busy:
            sp = Gtk.Spinner()
            sp.start()
            head.pack_end(_label(self.busy, "card-value-sm"), False, False, 0)
            head.pack_end(sp, False, False, 0)
        elif lines:
            head.pack_end(_button("Apply", "accent", cb=self._apply), False, False, 0)
            head.pack_end(_button("Undo all", "chip", cb=self._undo), False, False, 0)
            n = _label(f"{len(lines)} change{'s' if len(lines) > 1 else ''} drawn", "rig-count")
            n.set_valign(Gtk.Align.CENTER)
            head.pack_end(n, False, False, 6)
        c.pack_start(head, False, False, 0)
        c.pack_start(self.strip, False, False, 0)
        # user 12-01: one colour for every button when it lights up - PlunderGear's teal or the desktop theme's
        look = Gtk.Box(spacing=8)
        lt = _label("Button colours", "card-value-sm")
        lt.set_valign(Gtk.Align.CENTER)
        look.pack_start(lt, False, False, 0)
        cur = tray_mod.button_colours()
        for key, text in (("plundergear", "PlunderGear"), ("theme", "Desktop theme")):
            b = _button(text, "chip" + (" chip-on" if cur == key else ""),
                        cb=lambda k=key: (tray_mod.set_button_colours(k), self.show_tab("panel")))
            b.set_tooltip_text("Teal, like PlunderGear" if key == "plundergear" else
                               "The highlight colour of your desktop theme")
            b.set_sensitive(tray_mod.on_kde())
            look.pack_start(b, False, False, 0)
        ln = _label("The buttons change within half a minute", "card-note")
        ln.set_valign(Gtk.Align.CENTER)
        look.pack_start(ln, False, False, 6)
        c.pack_start(look, False, False, 0)
        p = self.panel_new
        zones = PanelModel.zones(p)
        grid = Gtk.Grid()
        grid.set_column_spacing(12)
        grid.set_column_homogeneous(True)
        grid.set_row_spacing(12)
        for i, role in enumerate(plasma.PANEL_ROLES):     # three in a row (user 12-01: 8 buttons now)
            grid.attach(self._role_card(p, zones, role), i % 3, i // 3, 1, 1)
        c.pack_start(grid, False, False, 0)
        self.body.pack_start(c, False, False, 0)
        win = self._windows_card()
        self.body.pack_start(win, False, False, 0)
        if lines and not self.busy:                   # what Apply does, under everything it changes
            plan = _card("plan-card", spacing=6)
            plan.pack_start(_label("WHAT APPLY DOES", "card-title"), False, False, 0)
            for ln in lines:
                plan.pack_start(_label("•  " + ln, "card-note"), False, False, 0)
            self.body.pack_start(plan, False, False, 0)
        self.strip.queue_draw()

    def _role_widgets(self, p, role):
        return [w for w in p.widgets if plasma.role_of(w.type) == role]

    @staticmethod
    def _tile(title_row: Gtk.Widget, note: str, foot: Gtk.Widget, on: bool) -> Gtk.Widget:
        """One look for every setting on this tab: title row, two lines of words, a bottom line."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.get_style_context().add_class("rig-role")
        if on:
            box.get_style_context().add_class("rig-role-on")
        for w in title_row.get_children():      # a long title gets a second line, then "…" (whole text in the tooltip):
            if isinstance(w, Gtk.Label):         # three tiles side by side never widen the window
                w.set_line_wrap(True)
                w.set_lines(2)
                w.set_ellipsize(Pango.EllipsizeMode.END)
                if not w.get_tooltip_text():
                    w.set_tooltip_text(i18n.given(w))
        box.pack_start(title_row, False, False, 0)
        n = _label(note, "card-note", wrap=True)
        n.set_max_width_chars(20)               # a wrapped label asks only this much: tiles never widen the window
        n.set_width_chars(20)
        n.set_lines(4)                          # two in English, more in longer languages
        n.set_ellipsize(Pango.EllipsizeMode.END)
        n.set_yalign(0.0)
        n.set_size_request(-1, 38)
        box.pack_start(n, True, True, 0)
        foot.set_size_request(-1, 30)
        box.pack_end(foot, False, False, 0)
        return box

    def _role_card(self, p, zones, role) -> Gtk.Widget:
        name, note = plasma.ROLE_TEXT[role]
        if role == "updates" and plasma.other_update_tray()[0]:
            note = f"Updates without opening PlunderGear - replaces {plasma.other_update_tray()[0]}'s own update icon"
        have = self._role_widgets(p, role)
        top = Gtk.Box(spacing=10)
        img = Gtk.DrawingArea()                  # the icon drawn light, like on the panel (the cup is black)
        img.set_size_request(28, 28)
        img.connect("draw", lambda _w, cr, r=role: self.strip._icon(cr, r, 14, 14, 26) or False)
        top.pack_start(img, False, False, 0)
        top.pack_start(_label(name, "card-value-sm"), True, True, 0)
        sw = Gtk.Switch()
        sw.set_active(bool(have))
        sw.set_valign(Gtk.Align.CENTER)

        def flip(s, _p):
            if s.get_active() and not self._role_widgets(p, role):
                w = plasma.PWidget(self._next_id, OWN[role])
                self._next_id -= 1
                z = PanelModel.zones(p)
                # next to the tray, keeping the usual order (Updates, Keep awake, Do not disturb) whatever
                # order they are switched on in
                rank = plasma.PANEL_ROLES.index(role)
                at = next((i for i, x in enumerate(z["tray"])
                           if plasma.PANEL_ROLES.index(plasma.role_of(x.type)) > rank), len(z["tray"]))
                z["tray"].insert(at, w)
                PanelModel.rebuild(p, z)
            elif not s.get_active():
                p.widgets = [w for w in p.widgets if plasma.role_of(w.type) != role]
            self.changed()
        sw.connect("notify::active", flip)
        if not tray_mod.on_kde():                # user 12-01: Plasma widgets - nothing to do elsewhere
            sw.set_sensitive(False)
            sw.set_tooltip_text("Only on KDE Plasma")
        top.pack_end(sw, False, False, 0)
        foot = Gtk.Box(spacing=8)
        if role == "updates":                    # user 12-01: the gear - when it looks for updates
            gear = Gtk.Button()
            cog = Gtk.DrawingArea()              # drawn here: icon themes have no plain gear (Breeze: sliders)
            cog.set_size_request(18, 18)
            cog.connect("draw", _draw_gear)
            gear.add(cog)
            gear.get_style_context().add_class("chip")
            gear.get_style_context().add_class("rig-small")
            gear.set_valign(Gtk.Align.CENTER)
            gear.set_tooltip_text("When it looks for updates - " + tray_mod.check_summary().lower())
            gear.connect("clicked", lambda g: self._update_check_settings(g))
            if not tray_mod.on_kde():
                gear.set_sensitive(False)
                gear.set_tooltip_text("Only on KDE Plasma")
            foot.pack_end(gear, False, False, 0)
        if have:
            where = next(z for z, ws in zones.items() if have[0] in ws)
            # KDE ONLY (and the gear) share the bottom line: only where it sits
            st = _label(dict(ZONES)[where], "rig-where")
            st.set_valign(Gtk.Align.CENTER)
            foot.pack_start(st, False, False, 0)
            if have[0].type != OWN[role]:
                def swap(old_w=have[0]):
                    i = p.widgets.index(old_w)
                    p.widgets[i] = plasma.PWidget(self._next_id, OWN[role])
                    self._next_id -= 1
                    self.changed()
                b = _button("Use PlunderGear's", "chip rig-small", cb=swap)
                b.set_tooltip_text("Yours is an older copy - this swaps in PlunderGear's")
                foot.pack_end(b, False, False, 0)
        else:
            st = _label("Not on the panel", "rig-off")
            st.set_valign(Gtk.Align.CENTER)
            foot.pack_start(st, False, False, 0)
        return self._tile(top, note, foot, bool(have))

    def _update_check_settings(self, gear=None):
        """The gear on PlunderGear Update's tile: when updates are looked for (user 12-01)."""
        if update_check_dialog(self.widget.get_toplevel()) and gear is not None:
            gear.set_tooltip_text("When it looks for updates - " + tray_mod.check_summary().lower())

    # ---------------------------------------------------------------- windows: focus + virtual desktops
    def _windows_card(self) -> Gtk.Widget:
        lay = self.new
        c = _card(spacing=14)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_label("Windows", "hero-title"), False, False, 0)
        t.pack_start(_label("Window focus and virtual desktops.", "card-note"), False, False, 0)
        c.pack_start(t, False, False, 0)

        def setl(**kw):
            for k, v in kw.items():
                setattr(lay, k, v)
            self.changed()

        def title(icon, text):
            row = Gtk.Box(spacing=10)
            img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
            img.set_pixel_size(24)
            row.pack_start(img, False, False, 0)
            row.pack_start(_label(text, "card-value-sm"), True, True, 0)
            return row

        focus = _chips([("click", "Click a window"), ("mouse", "Follows the mouse")],
                       "mouse" if lay.focus_mouse else "click", lambda v: setl(focus_mouse=v == "mouse"))
        adj = Gtk.Adjustment(value=lay.vdesks, lower=1, upper=12, step_increment=1)
        spin = Gtk.SpinButton(adjustment=adj)
        no_wheel(spin)
        spin.connect("value-changed", lambda w: setl(vdesks=int(w.get_value())))
        desks = Gtk.Box(spacing=10)
        desks.pack_start(spin, False, False, 0)
        desks.pack_start(_label("desktop" if lay.vdesks == 1 else "desktops", "card-note"), False, False, 0)
        grid = Gtk.Grid()
        grid.set_column_spacing(12)
        grid.set_column_homogeneous(True)
        grid.attach(self._tile(title("input-mouse-symbolic", "Focus"),
                               "The window under the mouse is the active one" if lay.focus_mouse
                               else "Click a window to make it the active one",
                               focus, lay.focus_mouse), 0, 0, 1, 1)
        grid.attach(self._tile(title("virtual-desktops", "Virtual desktops"),
                               "Extra desktops for your windows", desks, lay.vdesks > 1), 1, 0, 1, 1)
        c.pack_start(grid, False, False, 0)
        return c

    # ---------------------------------------------------------------- Shortcuts
    def _build_shortcuts(self):
        from plundergear import shortcuts as sk
        c = _card(spacing=14)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_kde_title("Shortcuts", "Only on KDE Plasma"),
                     False, False, 0)
        t.pack_start(_label("Each works as soon as it is on. Click its keys to change them.", "card-note", wrap=True),
                     False, False, 0)
        hrow = Gtk.Box(spacing=12)
        hrow.pack_start(t, True, True, 0)
        # user 12-04: every shortcut on or off with one click
        busy = getattr(self, "sc_busy", "")
        if busy:
            spin = Gtk.Spinner()
            spin.start()
            spin.set_valign(Gtk.Align.CENTER)
            hrow.pack_start(spin, False, False, 0)
            hrow.pack_start(_label(busy, "card-note"), False, False, 0)
        up = sk.available_known()
        if up is None:                       # asked in the background, the tab is drawn again with the answer
            sk.probe(lambda _ok: self.tab == "shortcuts" and self.show_tab("shortcuts"))
            c.pack_start(hrow, False, False, 0)
            wait = Gtk.Box(spacing=8)
            spin = Gtk.Spinner()
            spin.start()
            wait.pack_start(spin, False, False, 0)
            wait.pack_start(_label("Asking KDE's shortcut service…", "card-note"), False, False, 0)
            c.pack_start(wait, False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        can = up and tray_mod.on_kde() and not busy
        for text, css, want in (("Switch all on", "accent", True), ("Switch all off", "chip", False)):
            b = _button(text, css, sensitive=can, cb=lambda w=want: self._shortcuts_all(w))
            b.set_valign(Gtk.Align.CENTER)
            hrow.pack_start(b, False, False, 0)
        c.pack_start(hrow, False, False, 0)
        if not up:
            c.pack_start(_label("KDE's shortcut service doesn't answer - Plasma must be running.",
                                "card-note", wrap=True), False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        sk.refresh_ocr_files()
        every = sk.offered()
        for gkey, gtitle, gnote in sk.SHORTCUT_GROUPS:     # user 12-01: in groups - there are many now
            scs = [sc for sc in every if sc.group == gkey]
            if not scs:
                continue
            head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head.set_margin_top(8)
            head.pack_start(_label(gtitle, "card-value-sm"), False, False, 0)
            head.pack_start(_label(gnote, "card-note"), False, False, 0)
            c.pack_start(head, False, False, 0)
            # 3 a line, 2 on a narrow window (user 12-06: small screens)
            grid = Gtk.FlowBox()
            grid.set_selection_mode(Gtk.SelectionMode.NONE)
            grid.set_homogeneous(True)
            grid.set_min_children_per_line(2)
            grid.set_max_children_per_line(3)
            grid.set_column_spacing(12)
            grid.set_row_spacing(12)
            for sc in scs:
                ch = Gtk.FlowBoxChild()
                ch.set_can_focus(False)
                ch.add(self._shortcut_tile(sc))
                grid.add(ch)
            c.pack_start(grid, False, False, 0)
        self.body.pack_start(c, False, False, 0)

    @staticmethod
    def _keycaps(code: int, on: bool, presses: int = 1) -> Gtk.Widget:
        from plundergear import shortcuts as sk
        box = Gtk.Box(spacing=3)
        parts = sk.key_parts(code)
        for i, part in enumerate(parts):
            if i:
                box.pack_start(_label("+", "rig-key-plus"), False, False, 0)
            if i == len(parts) - 1 and presses > 1:      # Close the game: the last key twice (user 12-01)
                box.pack_start(_label(f"{presses}×", "rig-key-plus rig-key-times"), False, False, 0)
            k = _label(part, "rig-key" + ("" if on else " rig-key-off"))
            box.pack_start(k, False, False, 0)
        return box

    def _shortcut_tile(self, sc) -> Gtk.Widget:
        from plundergear import shortcuts as sk
        cur = sk.ours(sc)
        on = cur is not None
        top = Gtk.Box(spacing=10)
        img = Gtk.Image.new_from_icon_name(sc.icon, Gtk.IconSize.LARGE_TOOLBAR)
        img.set_pixel_size(22)
        top.pack_start(img, False, False, 0)
        top.pack_start(_label(sc.title, "card-value-sm"), True, True, 0)
        sw = Gtk.Switch()
        sw.set_active(on or sc.key in getattr(self, "sc_installing", {}))   # on while PlunderHub comes
        sw.set_valign(Gtk.Align.CENTER)
        sw.connect("notify::active", lambda s, _p: GLib.idle_add(
            lambda: self._shortcut_switch(sc, s.get_active()) and False))
        top.pack_end(sw, False, False, 0)
        keys = Gtk.Button()
        keys.get_style_context().add_class("rig-keys")
        keys.set_relief(Gtk.ReliefStyle.NONE)
        keys.add(self._keycaps(cur or sc.combo, on, sc.presses))
        keys.set_tooltip_text("Click, then press the keys you want")
        keys.connect("clicked", lambda *_: GLib.idle_add(lambda: self._shortcut_capture(sc) and False))
        foot = Gtk.Box(spacing=8)
        inst = getattr(self, "sc_installing", {})
        if sc.key in inst:                       # user 12-04: PlunderHub is being installed for it - show it
            spin = Gtk.Spinner()
            spin.start()
            foot.pack_start(spin, False, False, 0)
            lbl = _label(self._inst_text(inst[sc.key]), "rig-where")
            foot.pack_start(lbl, False, False, 0)
            self.sc_inst_labels = getattr(self, "sc_inst_labels", {})
            self.sc_inst_labels[sc.key] = lbl
            sw.set_sensitive(False)
        else:
            foot.pack_start(keys, False, False, 0)
        if sc.key in sk.POWER_ACTIONS and tray_mod.on_kde():     # user 12-02: ask first or act at once
            gear = Gtk.Button()
            cog = Gtk.DrawingArea()
            cog.set_size_request(18, 18)
            cog.connect("draw", _draw_gear)
            gear.add(cog)
            gear.get_style_context().add_class("chip")
            gear.get_style_context().add_class("rig-small")
            gear.set_valign(Gtk.Align.CENTER)
            gear.set_tooltip_text("Ask first, or act right away")
            gear.connect("clicked", lambda *_: GLib.idle_add(lambda: self._power_settings(sc) and False))
            foot.pack_end(gear, False, False, 0)
        if sc.key == "ocr" and tray_mod.on_kde():                # user 12-14: accented letters need their language
            gear = Gtk.Button()
            cog = Gtk.DrawingArea()
            cog.set_size_request(18, 18)
            cog.connect("draw", _draw_gear)
            gear.add(cog)
            gear.get_style_context().add_class("chip")
            gear.get_style_context().add_class("rig-small")
            gear.set_valign(Gtk.Align.CENTER)
            gear.set_tooltip_text("Languages it reads")
            gear.connect("clicked", lambda *_: GLib.idle_add(lambda: self._ocr_settings(sc) and False))
            foot.pack_end(gear, False, False, 0)
            lack = sk.ocr_missing_names() if on else ""
            if lack:                             # its own line: several languages would widen the tile
                add = Gtk.Button()
                add.get_style_context().add_class("chip")
                add.get_style_context().add_class("rig-small")
                words = _label(i18n.Raw(i18n.tr("Add {names}").format(names=lack)), wrap=True)
                words.set_max_width_chars(24)
                words.set_xalign(0.5)
                add.add(words)
                add.set_halign(Gtk.Align.START)
                add.set_tooltip_text("Its letters aren't read yet: installs the language data")
                add.connect("clicked", lambda *_: GLib.idle_add(
                    lambda: self._shortcut_set(sc, cur or sc.combo) and False))
                rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                rows.pack_start(foot, False, False, 0)
                rows.pack_start(add, False, False, 0)
                foot = rows
        if not tray_mod.on_kde():                # user 12-01: KDE only - nothing to switch on elsewhere
            sw.set_sensitive(False)
            keys.set_sensitive(False)
            sw.set_tooltip_text("Only on KDE Plasma")
        elif sc.missing_app:                     # user 12-04: switching it on offers to install PlunderHub
            keys.set_sensitive(False)
            sw.set_tooltip_text(sc.missing_app + " - switch it on to install it")
            keys.set_tooltip_text(sc.missing_app)
        elif sc.kde_own:
            keys.set_tooltip_text("KDE's own shortcut. Click to change the keys")
        elif sc.needs and sk.missing(sc.needs):
            keys.set_tooltip_text("Switching it on installs what it needs (one password)")
        elif sk.legacy_active(sc):
            keys.set_tooltip_text("Your older copy does this now - switch off and on for PlunderGear's")
        return self._tile(top, sc.note, foot, on)

    def _shortcuts_all(self, want: bool):
        """Every shortcut on (keys something else holds: the user ticks which to take over) or off."""
        from plundergear import shortcuts as sk
        if getattr(self, "sc_busy", ""):
            return
        every = sk.offered()
        self.sc_busy = "Switching them on…" if want else "Switching them off…"
        self.show_tab("shortcuts")

        def work():
            taken, need, failed, apps = [], [], [], []
            for sc in every:
                if sc.missing_app:              # user 12-04: offered to install afterwards
                    if want:
                        apps.append(sc)
                    continue
                try:
                    on = sk.ours(sc) is not None
                    if not want:
                        if on:
                            sk.switch_off(sc)
                        continue
                    if on:
                        continue
                    if sc.needs and sk.missing(sc.needs):
                        need.append(sc)
                        continue
                    err = sk.switch_on(sc, sc.combo)
                    if err.startswith("taken:"):
                        taken.append((sc, err[6:]))
                    elif err:
                        failed.append(sc.title)
                except Exception:                 # noqa: BLE001 - named to the user
                    failed.append(sc.title)
            GLib.idle_add(done, taken, need, failed, apps)

        def done(taken, need, failed, apps):
            self.sc_busy = ""
            if self.tab == "shortcuts":
                self.show_tab("shortcuts")
            for sc in need:                     # their parts first (one password), then they go on
                self._shortcut_set(sc, sc.combo)
            if apps:
                self._offer_apps(apps)
            if taken:
                self._shortcuts_take_over(taken, failed)
            elif failed:
                self._shortcuts_failed(failed)
            return False
        threading.Thread(target=work, daemon=True).start()

    def _shortcuts_take_over(self, taken, failed):
        """Switch all on, user 12-04: keys another action holds - the user ticks which ones to take over
        (short words: the shortcut, its keys, what they do now)."""
        from plundergear import dialogs
        from plundergear import shortcuts as sk
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        checks = []
        for sc, now in taken:
            now = re.sub(r"\s*\([^)]*\)", "", now.split(";")[0]).strip()      # "Toggle Grid View (KWin)" -> name
            cb = Gtk.CheckButton()
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            box.pack_start(_label(f"{sc.title}  ·  {sk.key_text(sc.combo)}", "card-value-sm"), False, False, 0)
            box.pack_start(_label(f"Now: {now}", "card-note"), False, False, 0)
            cb.add(box)
            rows.pack_start(cb, False, False, 0)
            checks.append((cb, sc))
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, "These keys are taken",
                             "Tick the ones to take over.", ok="Take over", cancel="Leave them",
                             field=rows)
        pick = [sc for cb, sc in checks if cb.get_active()] if ok else []
        if not pick:
            if failed:
                self._shortcuts_failed(failed)
            return
        self.sc_busy = "Switching them on…"
        self.show_tab("shortcuts")

        def work():
            bad = list(failed)
            for sc in pick:
                try:
                    if sk.switch_on(sc, sc.combo, steal=True):
                        bad.append(sc.title)
                except Exception:                 # noqa: BLE001
                    bad.append(sc.title)
            GLib.idle_add(fin, bad)

        def fin(bad):
            self.sc_busy = ""
            if self.tab == "shortcuts":
                self.show_tab("shortcuts")
            if bad:
                self._shortcuts_failed(bad)
            return False
        threading.Thread(target=work, daemon=True).start()

    def _shortcuts_failed(self, names):
        from plundergear import dialogs
        dialogs.ask(self.widget.get_toplevel(), None, "Didn't go on", ", ".join(names), ok="OK", cancel="")

    def _power_settings(self, sc):
        """The gear on Restart / Shut down (user 12-02): a question first (default) or at once."""
        from plundergear import dialogs
        from plundergear import shortcuts as sk
        what = "restart" if sc.key == "reboot" else "shut down"
        cur = sk.power_mode(sc.key)
        choices = []
        for mode, title, text, icon in (
                ("ask", "Ask first", f"KDE asks before it {what}s - you can still cancel", "dialog-question"),
                ("now", "Right away", f"It {what}s at once, without a question", sc.icon.replace("-symbolic", ""))):
            img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.DIALOG)
            img.set_pixel_size(48)
            choices.append(dialogs.Choice(title, text, img))
        ok, i = dialogs.ask(self.widget.get_toplevel(), None, sc.title,
                            "Ask first when you press its keys?", ok="Save", choices=choices,
                            default=0 if cur == "ask" else 1)
        if ok and i in (0, 1):
            sk.set_power_mode(sc.key, ("ask", "now")[i])
            self.show_tab("shortcuts")

    def _ocr_settings(self, sc):
        """The gear on Text from the screen (user 12-14): the languages it reads besides English."""
        from plundergear import dialogs
        from plundergear import shortcuts as sk
        now = sk.ocr_languages()
        grid = reflow.Cols(3, spacing=10)
        checks = []
        for code, name in sk.OCR_NAMES.items():
            cb = Gtk.CheckButton(label=i18n.Raw(name))
            cb.set_active(code in now)
            cb.set_hexpand(True)
            grid.add_cell(cb)
            checks.append((cb, code))
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, "Languages it reads",
                             "English is always read. Tick the ones you copy text in - only those, it reads better "
                             "that way.", ok="Save", field=grid)
        if not ok:
            return
        picked = [code for cb, code in checks if cb.get_active()]
        # the ones it had keep their order (the first counts most)
        sk.set_ocr_languages([c for c in now if c in picked] + [c for c in picked if c not in now])
        sc = next((x for x in sk.offered() if x.key == "ocr"), sc)
        cur = sk.ours(sc)
        if cur is not None and sk.missing(sc.needs):
            self._shortcut_set(sc, cur)                  # asks, then installs the new ones' data
        elif self.tab == "shortcuts":
            self.show_tab("shortcuts")

    def _shortcut_switch(self, sc, want: bool):
        from plundergear import shortcuts as sk
        if want == (sk.ours(sc) is not None):
            return
        if not want:
            sk.switch_off(sc)
            self.show_tab("shortcuts")
            return
        if sc.missing_app:
            self._offer_apps([sc])
            return
        self._shortcut_set(sc, sc.combo)

    def _offer_apps(self, scs):
        """User 12-04: a shortcut of a program that isn't installed (PlunderHub) - offer to install it; once it
        is in, the shortcut goes on by itself (its keys, or the take-over question when they are taken)."""
        from plundergear import dialogs
        top = self.widget.get_toplevel()
        names = ", ".join(sc.title for sc in scs)
        # user 12-14: it came in unnoticed after "Switch all on" - its question followed the one before at the same
        # place, with Install under the pointer and the Enter key: now the no is the default, the yes says its name
        ok, _i = dialogs.ask(top, None, "Install PlunderHub?",
                             f"“{names}” needs it, and it isn't on this computer. Your other shortcuts work "
                             "without it.", ok="Install PlunderHub", cancel="Not now", careful=True)
        e = None
        if ok:
            ix = getattr(self.cargo, "index", None) if self.cargo is not None else None
            e = next((x for x in (ix.entries if ix else []) if x.pick and x.pick.id == "plunderhub"), None)
            if e is None:
                dialogs.ask(top, None, "Not ready yet", "The program list is still loading - try again in a "
                            "moment.", ok="OK", cancel="")
        if e is None:
            if self.tab == "shortcuts":
                self.show_tab("shortcuts")       # the switch back off
            return
        self.cargo._request_install(e, e.best_source())
        inst = getattr(self.cargo, "installer", None)
        job = next((j for j in reversed(inst.jobs if inst else []) if j.entry is e), None)
        self.sc_installing = getattr(self, "sc_installing", {})
        for sc in scs:
            self.sc_installing[sc.key] = job
        self._wait_app([sc.key for sc in scs], 0)
        if self.tab == "shortcuts":
            self.show_tab("shortcuts")

    @staticmethod
    def _inst_text(job) -> str:
        if job is not None and job.state == "waiting":
            return "PlunderHub: waiting its turn…"
        return "Installing PlunderHub…"

    def _wait_app(self, keys, tries):
        """Every 3 s (max 30 min): PlunderHub in -> its shortcuts on."""
        from plundergear import shortcuts as sk

        def tick():
            inst = getattr(self, "sc_installing", {})
            job = next((inst[k] for k in keys if inst.get(k) is not None), None)
            for k in keys:                       # the words on the tile follow the job (waiting -> installing)
                lbl = getattr(self, "sc_inst_labels", {}).get(k)
                if lbl is not None and lbl.get_parent() is not None:
                    lbl.set_text(self._inst_text(job))
            if job is not None and job.state in ("failed", "cancelled"):
                for k in keys:
                    inst.pop(k, None)
                if self.tab == "shortcuts":
                    self.show_tab("shortcuts")
                if job.state == "failed":
                    from plundergear import dialogs
                    dialogs.ask(self.widget.get_toplevel(), None, "PlunderHub didn't install",
                                job.message or "See Programs for what went wrong.", ok="OK", cancel="")
                return False
            fresh = [sc for sc in sk.offered() if sc.key in keys]
            if fresh and not any(sc.missing_app for sc in fresh):
                for k in keys:
                    inst.pop(k, None)
                taken = []
                for sc in fresh:
                    err = sk.switch_on(sc, sc.combo)
                    if err.startswith("taken:"):
                        taken.append((sc, err[6:]))
                if self.tab == "shortcuts":
                    self.show_tab("shortcuts")
                if taken:
                    self._shortcuts_take_over(taken, [])
                return False
            return tries < 600 and (self._wait_app(keys, tries + 1) and False)
        GLib.timeout_add(3000, tick)

    def _shortcut_set(self, sc, combo: int):
        from plundergear import dialogs
        from plundergear import shortcuts as sk
        err = sk.switch_on(sc, combo)
        top = self.widget.get_toplevel()
        if err.startswith("taken:"):
            ok, _i = dialogs.ask(top, None, f"{sk.key_text(combo)} is taken",
                                 f"It does this now: {err[6:]}. Give it to “{sc.title}” instead?",
                                 ok="Take it over")
            err = sk.switch_on(sc, combo, steal=True) if ok else ""
        elif err == "parts":
            need = sk.missing(sc.needs)
            err = ""
            from plundergear import plan_dialog
            if self.cargo is not None and plan_dialog.ask(
                    top, f"Turn on “{sc.title}”?", "Install", text="It needs a few more packages.", icon="keyboard",
                    notes=[("download", tr("Installs:") + " " + ", ".join(need))],
                    exact=lambda: [("", [("run", "pacman -S --needed " + " ".join(need), [])])]):
                from plundergear.cargo_index import Entry, SourceRef
                from plundergear.gaming import Fix
                from plundergear.installer import Job
                job = Job("fix", Entry(key="fix:ocr", name="text recognition", icon_name="scanner"),
                          SourceRef("pacman", "fix"))
                job.fix = Fix(packages=need)
                self.cargo.installer.add(job)
                self._wait_parts(sc, combo, 0)
        if err:
            dialogs.ask(top, None, "It didn't work", err, ok="OK", cancel="")
        self.show_tab("shortcuts") if self.tab == "shortcuts" else None

    def _wait_parts(self, sc, combo, tries):
        """Every 3 s (max 15 min): once the packages are in, the shortcut goes on."""
        from plundergear import shortcuts as sk

        def tick():
            if not sk.missing(sc.needs):
                err = sk.switch_on(sc, combo, steal=False)
                if err:
                    from plundergear import dialogs
                    dialogs.ask(self.widget.get_toplevel(), None, f"{sc.title}: the parts are in",
                                "But the shortcut didn't go on: " + (err[6:] + " has those keys" if
                                                                     err.startswith("taken:") else err) +
                                ". Switch it on once more.", ok="OK", cancel="")
                if self.tab == "shortcuts":
                    self.show_tab("shortcuts")
                return False
            return tries < 300 and (self._wait_parts(sc, combo, tries + 1) and False)
        GLib.timeout_add(3000, tick)

    def _shortcut_capture(self, sc):
        """A small window: press the new keys (Esc = keep the old)."""
        from plundergear import shortcuts as sk
        top = self.widget.get_toplevel()
        d = Gtk.Window(transient_for=top, modal=True)
        d.set_decorated(False)
        d.set_titlebar(Gtk.Box())
        d.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        d.get_style_context().add_class("po-dialog")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(26)
        box.pack_start(_label(sc.title, "hero-title", xalign=0.5), False, False, 0)
        box.pack_start(_label("Press the keys you want now", "card-note", xalign=0.5), False, False, 0)
        show = Gtk.Box()
        show.set_halign(Gtk.Align.CENTER)
        show.set_size_request(-1, 44)
        box.pack_start(show, False, False, 0)
        hint = _label("Use Super, Ctrl or Alt with a key · Esc = cancel", "card-note", xalign=0.5)
        box.pack_start(hint, False, False, 0)
        d.add(box)

        def keys(_w, ev):
            if ev.keyval == Gdk.KEY_Escape:
                d.destroy()
                return True
            code = sk.from_gdk(ev.keyval, ev.state)
            for ch in show.get_children():
                show.remove(ch)
            if code is None:                   # a modifier alone: show what is held so far
                return True
            show.pack_start(self._keycaps(code, True), False, False, 0)
            show.show_all()
            plain = not code & (sk.META | sk.CTRL | sk.ALT)
            if plain and not (0x01000030 <= (code & 0x01FFFFFF) <= 0x0100003b or (code & 0x01FFFFFF) == 0x01000009):
                hint.set_text("Add Super, Ctrl or Alt - a key alone would stop typing it")
                return True
            GLib.timeout_add(350, lambda: (d.destroy(), self._shortcut_set(sc, code), False)[2])
            return True
        d.connect("key-press-event", keys)
        d.show_all()
        d.present()

    # ---------------------------------------------------------------- Microphone
    def _mic_reload(self, then_show=True):
        from plundergear import microphone as mc

        def work():
            if not mc.available():
                GLib.idle_add(self._mic_loaded, None, then_show)
                return
            attempt(None, mc.refresh_files)

            def read():
                st = mc.state()
                return st, mc.mics(st.filter_mic)
            GLib.idle_add(self._mic_loaded, attempt(None, read), then_show)
        threading.Thread(target=work, daemon=True).start()

    def _mic_loaded(self, data, then_show):
        self.mic = data if data is not None else False
        again = getattr(self, "_relisten", None)
        if again and data is not None and self.tab == "microphone" and self.widget.get_mapped():
            self._relisten = None
            st = data[0]
            self._listen_on(st.filter_mic if st.filter else st.default, st, filtered=again[0])
        if data is not None and not self._tune_due:
            self.mic_tune = dict(data[0].tune)
        if then_show and self.tab == "microphone":
            self.show_tab("microphone")
        return False

    def _mic_do(self, text, fn, after=None):
        """Run a microphone change in the background (systemctl / pactl wait), then read everything again."""
        if self.mic_busy:
            return
        import sys
        mcm = sys.modules.get("plundergear.microphone")
        L = mcm.listening() if mcm is not None and hasattr(mcm, "listening") else None   # half-imported: none
        self._relisten = (L.filtered,) if L else None    # the live test goes on right after the change
        self._listen_off()                               # its nodes may change - started again afterwards
        self.mic_busy = text
        self.show_tab("microphone")

        def work():
            try:
                err = fn() or ""
            except Exception as e:                       # noqa: BLE001 - shown to the user
                err = str(e)
            GLib.idle_add(done, err)

        def done(err):
            self.mic_busy = None
            if err == "parts":
                self._mic_parts(after)
                err = ""
            if err:
                from plundergear import dialogs
                dialogs.ask(self.widget.get_toplevel(), None, "It didn't work", err, ok="OK", cancel="")
            self._mic_reload()
            return False
        threading.Thread(target=work, daemon=True).start()

    def _mic_parts(self, then, tune=None, all_parts=False):
        """The filter's package is missing: asked, then to the job line; once it is in, `then` runs by itself."""
        from plundergear import microphone as mc
        check = mc.missing_all if all_parts else (lambda: mc.missing(tune))
        need = check()
        if not need or self.cargo is None:
            return
        from plundergear import plan_dialog
        if not plan_dialog.ask(self.widget.get_toplevel(), "Install the noise filter?", "Install",
                               text="It cleans your microphone's sound. It goes on once it is in.", icon="mic",
                               notes=[("download", tr("Installs:") + " " + ", ".join(need))],
                               exact=lambda: [("", [("run", "pacman -S --needed " + " ".join(need), [])])]):
            self._mic_reload()
            return
        from plundergear.cargo_index import Entry, SourceRef
        from plundergear.gaming import Fix
        from plundergear.installer import Job
        job = Job("fix", Entry(key="fix:rnnoise", name="microphone noise filter", icon_name="audio-input-microphone"),
                  SourceRef("pacman", "fix"))
        job.fix = Fix(packages=need)
        self.cargo.installer.add(job)
        self.mic_wait = True
        tries = [0]

        def tick():
            tries[0] += 1
            if not check():
                self.mic_wait = False
                if then:
                    then()
                return False
            if tries[0] > 300:
                self.mic_wait = False
                if self.tab == "microphone":
                    self.show_tab("microphone")
                return False
            return True
        GLib.timeout_add(3000, tick)

    def _build_microphone(self):
        from plundergear import microphone as mc
        if self.mic is None:
            sp = Gtk.Box(spacing=10)
            spin = Gtk.Spinner()
            spin.start()
            sp.pack_start(spin, False, False, 0)
            sp.pack_start(_label("Listening for your microphones…", "page-sub"), False, False, 0)
            self.body.pack_start(sp, False, False, 0)
            self._mic_reload()
            return
        if self.mic is False:
            c = _card()
            c.pack_start(_label("The sound system doesn't answer", "hero-title"), False, False, 0)
            c.pack_start(_label("It needs PipeWire with pipewire-pulse running.",
                                "card-note", wrap=True), False, False, 0)
            again = _button("Try again", "accent", cb=lambda: (setattr(self, "mic", None),
                                                                     self.show_tab("microphone")))
            again.set_halign(Gtk.Align.START)
            c.pack_start(again, False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        st, mics = self.mic
        busy = bool(self.mic_busy)
        picked = st.filter_mic if st.filter else st.default
        waiting = getattr(self, "mic_wait", False)

        def head(title, note):
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(title, "hero-title"), False, False, 0)
            t.pack_start(_label(note, "card-note"), False, False, 0)
            return t

        def title(icon, text):
            row = Gtk.Box(spacing=10)
            img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
            img.set_pixel_size(24)
            row.pack_start(img, False, False, 0)
            row.pack_start(_label(text, "card-value-sm"), True, True, 0)
            return row

        def status(text, on):
            lbl = _label(text, "rig-where" if on else "rig-off")
            lbl.set_valign(Gtk.Align.CENTER)
            return lbl

        if busy:
            bar = Gtk.Box(spacing=10)
            bar.get_style_context().add_class("snap-selbar")
            spin = Gtk.Spinner()
            spin.start()
            bar.pack_start(spin, False, False, 0)
            bar.pack_start(_label(self.mic_busy, "card-value-sm"), False, False, 0)
            self.body.pack_start(bar, False, False, 0)

        # -- which microphone
        c = _card(spacing=14)
        c.pack_start(head("Your microphone", "Click the one you speak into."), False, False, 0)
        grid = Gtk.Grid()
        grid.set_column_spacing(12)
        grid.set_row_spacing(12)
        grid.set_column_homogeneous(True)
        if not mics:
            c.pack_start(_label("No microphone is plugged in.", "card-note"), False, False, 0)
        for i, m in enumerate(mics):
            on = m.name == picked
            if not m.plugged:
                foot = status("Not plugged in" + (" · the filter waits for it" if on and st.filter else ""), False)
            else:
                foot = status("In use" if on else "Click to use it", on)
            note = ("USB microphone" if m.usb else "Built in or plugged in") + \
                   (" · the filter listens to it" if on and st.filter else "")
            tile = self._tile(title(m.icon, m.title), note, foot, on)
            b = Gtk.Button()
            b.get_style_context().add_class("rig-tilebtn")
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.add(tile)
            b.set_sensitive(not busy and m.plugged)
            b.set_tooltip_text(m.name)
            if not on:
                b.connect("clicked", lambda _b, name=m.name: GLib.idle_add(
                    lambda: self._mic_do("Switching the microphone…", lambda: mc.pick(name, st)) and False))
            grid.attach(b, i % 3, i // 3, 1, 1)
        for i in range(len(mics), 3):             # one microphone: a third of the width, like the tiles below
            grid.attach(Gtk.Box(), i, 0, 1, 1)
        c.pack_start(grid, False, False, 0)
        if picked and st.volume is not None:
            auto = bool(st.filter) and (self.mic_tune or st.tune).get("auto", 0) >= 0.5 and \
                os.path.exists(mc.LSP_PLUGIN)
            c.pack_start(self._volume_row(picked, st.volume, busy, auto), False, False, 0)
        self.body.pack_start(c, False, False, 0)

        # -- clean sound
        c = _card(spacing=14)
        c.pack_start(head("Clean sound", "Each one works at once - no restart."), False, False, 0)
        grid = Gtk.Grid()
        grid.set_column_spacing(12)
        grid.set_column_homogeneous(True)

        def switch(active, cb):
            sw = Gtk.Switch()
            sw.set_active(active)
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_sensitive(not busy and not waiting)
            sw.connect("notify::active", lambda s, _p: GLib.idle_add(lambda: cb(s.get_active()) and False))
            return sw

        def filt(want):
            if want == bool(st.filter):
                return
            if want:
                mic = picked if picked and picked != mc.FILTER_NODE else (mics[0].name if mics else "")
                if not mic:
                    return
                tune = dict(self.mic_tune or st.tune)
                again = lambda: self._mic_do("Switching the noise filter on…", lambda: mc.filter_on(mic, tune))
                if mc.missing_all():         # every part any setting may use comes with it (one password)
                    self._mic_parts(again, all_parts=True)
                    self.show_tab("microphone")
                    return
                again()
            else:
                self._mic_do("Switching the noise filter off…", lambda: mc.filter_off(st.filter_mic))

        top = title("audio-input-microphone", "Noise filter")
        top.pack_end(switch(bool(st.filter), filt), False, False, 0)
        if waiting:
            foot = status("Installing its part…", False)
        elif st.filter:
            name = dict(mc.STRENGTH_TEXT).get(mc.preset_of(self.mic_tune or st.tune), "Own tuning")
            foot = status("On · " + name, True)
            foot.set_tooltip_text("Set it by ear below, in Test it")
            self._filter_foot = foot
        elif mc.missing():
            foot = status("Installs its part first", False)
        else:
            foot = status("Off", False)
        if st.filter and not st.running:
            note = "On - starts when the microphone is plugged in"
        else:
            note = "Keyboard, fan and room noise gone, in every program"
        grid.attach(self._tile(top, note, foot, bool(st.filter)), 0, 0, 1, 1)

        top = title("dialog-password-symbolic", "Nobody turns it down")
        top.pack_end(switch(bool(st.guard), lambda w: w != bool(st.guard) and self._mic_do(
            "Setting the volume guard…", lambda: mc.guard_set(w))), False, False, 0)
        guard_foot = status("On" if st.guard else "Off", bool(st.guard))
        guard_foot.set_tooltip_text("Only KDE's volume control (and pavucontrol) can change it")
        grid.attach(self._tile(top, "Programs can't lower it - only you can",
                               guard_foot, bool(st.guard)), 1, 0, 1, 1)
        grid.attach(Gtk.Box(), 2, 0, 1, 1)
        c.pack_start(grid, False, False, 0)
        self.body.pack_start(c, False, False, 0)

        # -- test it: hear yourself live + fine-tune the filter by ear
        self.body.pack_start(self._test_card(st, mics, picked, busy), False, False, 0)

    def _volume_row(self, mic, vol, busy, auto=False) -> Gtk.Widget:
        """The microphone's own volume, up to 150% (more than 100% = louder in software, hiss too)."""
        from plundergear import microphone as mc
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, mc.VOLUME_MAX, 1)
        no_wheel(sc)
        sc.set_value(min(mc.VOLUME_MAX, vol))
        sc.set_digits(0)
        sc.set_draw_value(False)
        sc.add_mark(100, Gtk.PositionType.BOTTOM, None)
        sc.set_size_request(320, -1)
        sc.set_sensitive(not busy and not auto)
        val = _label(f"{vol}%", "rig-field", xalign=1.0)
        val.set_width_chars(7)
        due = {}

        def fire():
            due.pop("t", None)
            v = int(round(sc.get_value()))
            threading.Thread(target=mc.set_volume, args=(mic, v), daemon=True).start()
            return False

        def changed(s):
            val.set_text(f"{int(round(s.get_value()))}%")
            if due.get("t"):
                GLib.source_remove(due["t"])
            due["t"] = GLib.timeout_add(80, fire)
        sc.connect("value-changed", changed)
        box = Gtk.Box(spacing=10)
        box.pack_start(sc, False, False, 0)
        box.pack_start(val, False, False, 0)
        return _field("Volume", box, "Auto level sets the loudness now - switch it off to set it by hand" if auto else "Over 100% makes a quiet microphone louder (its hiss too)")

    def _test_card(self, st, mics, picked, busy) -> Gtk.Widget:
        from plundergear import microphone as mc
        c = _card(spacing=14)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_label("Test it", "hero-title"), False, False, 0)
        t.pack_start(_label("Hear yourself as others do. Use headphones - speakers would echo.", "card-note", wrap=True), False, False, 0)
        c.pack_start(t, False, False, 0)
        L = mc.listening()
        mic = st.filter_mic if st.filter else st.default
        can = bool(mic and mic != mc.FILTER_NODE and any(m.name == mic and m.plugged for m in mics))
        row = Gtk.Box(spacing=10)
        if L:
            row.pack_start(_button("Stop listening", "accent", icon="media-playback-stop", cb=self._listen_off),
                           False, False, 0)
            if L.node:
                row.pack_start(_chips([("with", "With filter"), ("without", "Without filter")],
                                      "with" if L.filtered else "without", self._listen_route), False, False, 0)
        else:
            row.pack_start(_button("Listen live", "accent", icon="audio-headphones",
                                   cb=lambda: self._listen_on(mic, st), sensitive=can and not busy), False, False, 0)
            if not can:
                row.pack_start(_label("Pick a plugged-in microphone above.", "card-note"), False, False, 0)
        c.pack_start(row, False, False, 0)
        if L:
            c.pack_start(self._meter(L), False, False, 0)
        need = mc.missing_all()
        waiting = getattr(self, "mic_wait", False)
        if need and st.filter and not waiting and not busy and not getattr(self, "_auto_parts", False):
            # the filter is on but parts are missing (an older setup): the switch's job - install them all now
            # (one password), then the filter starts again with them
            self._auto_parts = True
            tune = dict(self.mic_tune or st.tune)
            after = lambda: self._mic_do("Updating the filter…", lambda: mc.filter_on(st.filter_mic, tune))
            GLib.idle_add(lambda: (self._mic_parts(after, all_parts=True), self.show_tab("microphone")) and False)
        if need:
            busy = True                                  # until the parts are in: settings greyed out
            if waiting or st.filter:
                c.pack_start(_label("Installing the filter - the settings work once it is in.",
                                    "card-note"), False, False, 0)

        # fine tuning - heard at once (the running filter or the test's own copy), kept by itself
        tune = self.mic_tune = dict(self.mic_tune or st.tune)
        sep = Gtk.Separator()
        sep.set_margin_top(4)
        c.pack_start(sep, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_label("Fine-tune the filter", "card-value-sm"), False, False, 0)
        t.pack_start(_label("Move a slider while you listen - it changes at once and is kept.", "card-note"),
                     False, False, 0)
        c.pack_start(t, False, False, 0)
        self._scales = {}
        self._preset_chips = {}
        chips = Gtk.Box(spacing=6)
        for key, text in mc.STRENGTH_TEXT:
            b = _button(text, "chip rig-small", cb=lambda k=key: self._tune_preset(k))
            b.set_sensitive(not busy)
            self._preset_chips[key] = b
            chips.pack_start(b, False, False, 0)
        # user 12-06: one grid - names, controls and values in straight columns, the note under its control
        grid = Gtk.Grid(column_spacing=16, row_spacing=2)
        grid.set_margin_top(6)
        gr = [0]

        def add(title, widget, note="", value=None):
            t = _label(title, "rig-field")
            t.set_valign(Gtk.Align.CENTER)
            grid.attach(t, 0, gr[0], 1, 1)
            widget.set_halign(Gtk.Align.FILL if isinstance(widget, Gtk.Scale) else Gtk.Align.START)
            widget.set_valign(Gtk.Align.CENTER)
            widget.set_hexpand(True)
            grid.attach(widget, 1, gr[0], 1 if value is not None else 2, 1)
            if value is not None:
                grid.attach(value, 2, gr[0], 1, 1)
            if note:
                n = _label(note, "card-note", wrap=True)
                n.set_margin_bottom(10)
                grid.attach(n, 1, gr[0] + 1, 2, 1)
            else:
                t.set_margin_bottom(10)
            gr[0] += 2
        add("Start from", chips, "Sets everything below except the engine and echo removal")
        self._choice_chips = {}
        best = tune.get("engine", 0) >= 0.5
        add("Engine", self._choice("engine", [(0, "Light (RNNoise)"), (1, "Best (DeepFilterNet)")], busy),
            "Best removes much more noise, but adds ~20 ms delay and uses more CPU")
        GAT, HUM = mc.GATE_OFF, mc.HUM_OFF
        rows = [
            ("vad", "Noise removal", 0, 99, 1, (lambda v: f"{v:.0f} dB") if best else (lambda v: f"{v:.0f}%"),
             "How much noise goes (Best: up to this many dB)" if best else
             "Higher removes more noise - too high cuts soft words"),
            ("gate", "Cut quiet sounds", GAT, -10, 1, lambda v: "Off" if v <= GAT + 0.5 else f"{v:.0f} dB",
             "Silences anything quieter - set it just above the noise on the meter"),
            ("grace", "Stop after speech", 0, 1000, 10, lambda v: f"{v:.0f} ms",
             "How long it stays open after a word - too short clips word ends"),
            ("hum", "Low hum cut", HUM, 300, 5, lambda v: "Off" if v <= HUM + 0.5 else f"{v:.0f} Hz",
             "Cuts fan and desk rumble - voices start around 100 Hz"),
            ("even", "Even volume", 0, 100, 5, lambda v: "Off" if v < 0.5 else f"{v:.0f}%",
             "Quiet words up, shouts down"),
        ]
        if best:                                       # DeepFilterNet has no 'after speech' setting
            rows = [r for r in rows if r[0] != "grace"]
        for key, title, lo, hi, step, fmt, note in rows:
            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
            no_wheel(sc)
            sc.set_value(min(hi, tune[key]))
            sc.set_digits(0)
            sc.set_draw_value(False)                 # own value label: one width for all, nothing wraps
            sc.set_size_request(260, -1)
            sc.get_style_context().add_class("tune-scale")   # no side padding: the trough starts with the chips
            sc.set_sensitive(not busy)
            val = _label(fmt(sc.get_value()), "rig-field", xalign=1.0)
            val.set_width_chars(7)
            sc.connect("value-changed", lambda s, k=key, v=val, f=fmt: (v.set_text(f(s.get_value())),
                                                                        self._tune_changed(k, s.get_value())))
            self._scales[key] = sc
            add(title, sc, note, val)
        add("Voice colour", self._choice("tone", [(i, n) for i, (n, _d) in enumerate(mc.TONES)], busy),
            " · ".join(f"{n}: {d}" for n, d in mc.TONES[1:]))
        add("Auto level", self._switch_tune("auto", busy), "The same loudness near or far from the microphone")
        if mc._echo_allowed:
            add("Echo removal", self._switch_tune("echo", busy),
                "For speakers only: removes their sound from the microphone (+40 ms delay)")
        else:
            add("Echo removal", self._switch_tune("echo", True),
                "Can't work here: the microphone and speakers are separate devices. It needs both on one sound card.")
        c.pack_start(grid, False, False, 0)
        self._mark_preset()
        return c

    def _choice(self, key, options, busy) -> Gtk.Widget:
        """A row of chips for one tuning value (engine, voice colour)."""
        box = Gtk.Box(spacing=6)
        cur = int(round((self.mic_tune or {}).get(key, 0)))
        for val, text in options:
            b = _button(text, "chip rig-small" + (" chip-on" if val == cur else ""),
                        cb=lambda v=val: self._tune_set(key, v))
            b.set_sensitive(not busy)
            self._choice_chips[(key, val)] = b
            box.pack_start(b, False, False, 0)
        return box

    def _switch_tune(self, key, busy) -> Gtk.Widget:
        sw = Gtk.Switch()
        sw.set_active((self.mic_tune or {}).get(key, 0) >= 0.5)
        sw.set_halign(Gtk.Align.START)
        sw.set_valign(Gtk.Align.CENTER)
        sw.set_sensitive(not busy)
        sw.connect("notify::active", lambda s, _p: GLib.idle_add(
            lambda: self._tune_set(key, 1 if s.get_active() else 0) and False))
        self._choice_chips[(key, "switch")] = sw
        return sw

    def _tune_set(self, key, value):
        """A chip / switch: engine and echo change the chain (the filter starts again, parts install first);
        the rest is live like the sliders."""
        old = dict(self.mic_tune or {})
        if float(old.get(key, 0)) == float(value):
            return
        self.mic_tune[key] = value
        self._apply_tune(old)

    def _apply_tune(self, old):
        """After a chip, switch or preset: the same chain -> live; a changed chain or a missing part ->
        through the busy bar (the filter starts again; the part's password window first)."""
        from plundergear import microphone as mc
        tune = dict(self.mic_tune)
        st = self.mic[0] if self.mic else None
        chain_changed = mc.stages(old) != mc.stages(tune) or bool(mc.missing(tune))
        if st is None or not chain_changed:
            self._tune_changed(None, None)
            if self.tab == "microphone":
                self.show_tab("microphone")
            return
        mc._save(tune=mc.clamp(tune), strength=mc.preset_of(tune))
        if not st.filter:
            if mc.missing(tune):
                self._mic_parts(lambda: self.show_tab("microphone"), tune)
            self.show_tab("microphone")
            return
        again = lambda: self._mic_do("Updating the filter…", lambda: mc.filter_on(st.filter_mic, tune))
        if mc.missing(tune):                 # DeepFilterNet / LSP first (job line, password), then the filter
            self._mic_parts(again, tune)
            self.show_tab("microphone")
            return
        again()

    # ---- live listening
    def _listen_on(self, mic, st, filtered=True):
        from plundergear import microphone as mc

        def work():
            err = mc.listen_start(mic, st, self.mic_tune or st.tune)
            L = mc.listening()
            if not err and L is not None and not filtered and L.filtered:
                L.route(False)
            GLib.idle_add(done, err)

        def done(err):
            if err:
                from plundergear import dialogs
                dialogs.ask(self.widget.get_toplevel(), None, "It didn't work", err, ok="OK", cancel="")
            if self.tab == "microphone":
                self.show_tab("microphone")
            return False
        threading.Thread(target=work, daemon=True).start()

    def _listen_route(self, which):
        from plundergear import microphone as mc
        L = mc.listening()
        if L and (which == "with") != L.filtered:
            L.route(which == "with")
            self.show_tab("microphone")

    def _listen_off(self):
        import sys
        mc = sys.modules.get("plundergear.microphone")
        # a thread may be importing it right now (a slow start, 12-10 VM): half-made = nothing listens yet
        if mc is not None and getattr(mc, "listening", None) is not None and mc.listening():
            mc.listen_stop()
            if self.tab == "microphone" and self.widget.get_mapped():
                self.show_tab("microphone")

    def _meter(self, L) -> Gtk.Widget:
        """Two level bars: the plain microphone (dim) and what others hear (bright), the quiet-cut line on top."""
        area = Gtk.DrawingArea()
        area.set_size_request(-1, 46)
        lo, hi = -66.0, 0.0
        acc, fg = _rgb(theme.P["accent"]), _rgb(theme.P["fg_dim"])

        def x_of(db, w):
            return max(0.0, min(1.0, (db - lo) / (hi - lo))) * w

        def draw(w, cr):
            W, H = w.get_allocated_width(), w.get_allocated_height()
            lw = 132
            bw = W - lw
            for i, (key, text, col) in enumerate((("raw", "Your microphone", fg), ("clean", "What others hear", acc))):
                if key == "clean" and not L.filtered:
                    text = "What others hear (no filter)"
                y = 4 + i * 22
                cr.set_source_rgba(*fg, 1)
                cr.select_font_face(theme.FONT_FAMILY)
                cr.set_font_size(12)
                cr.move_to(0, y + 12)
                cr.show_text(text)
                _round(cr, lw, y + 3, bw, 10, 5)
                cr.set_source_rgba(*acc, 0.12)
                cr.fill()
                lvl = L.level["clean" if (key == "clean" and L.filtered) else "raw"]
                _round(cr, lw, y + 3, x_of(lvl, bw), 10, 5)
                cr.set_source_rgba(*col, 0.55 if key == "raw" else 1)
                cr.fill()
            g = (self.mic_tune or {}).get("gate", -999)
            from plundergear import microphone as mc
            if g > mc.GATE_OFF + 0.5 and L.filtered:
                x = lw + x_of(g, bw)
                cr.set_source_rgba(*_rgb(theme.P["warn"]), 1)
                cr.rectangle(x - 1, 2, 2, H - 4)
                cr.fill()
            return False
        area.connect("draw", draw)
        self._meter_tick += 1
        me = self._meter_tick

        def tick():
            from plundergear import microphone as mc
            if me != self._meter_tick or mc.listening() is not L or not area.get_mapped():
                return False
            area.queue_draw()
            return True
        GLib.timeout_add(50, tick)
        return area

    # ---- fine tuning
    def _mark_preset(self):
        from plundergear import microphone as mc
        cur = mc.preset_of(self.mic_tune or {})
        for k, b in getattr(self, "_preset_chips", {}).items():
            ctx = b.get_style_context()
            (ctx.add_class if k == cur else ctx.remove_class)("chip-on")

    def _tune_preset(self, key):
        from plundergear import microphone as mc
        old = dict(self.mic_tune or {})
        self._tune_batch = True
        for k, v in mc.PRESETS[key].items():
            self.mic_tune[k] = v
            if k in self._scales:
                self._scales[k].set_value(v)
        self._tune_batch = False
        self._apply_tune(old)

    def _tune_changed(self, key, value):
        if key is not None:
            self.mic_tune[key] = value
        if getattr(self, "_tune_batch", False):
            return
        self._mark_preset()
        for what, ms in (("live", 90), ("save", 700)):
            if self._tune_due.get(what):
                GLib.source_remove(self._tune_due[what])
            self._tune_due[what] = GLib.timeout_add(ms, self._tune_fire, what)

    def _tune_fire(self, what):
        from plundergear import microphone as mc
        self._tune_due.pop(what, None)
        tune = dict(self.mic_tune)
        st = self.mic[0] if self.mic else None
        if st is None:
            return False
        if what == "live":
            L = mc.listening()
            if L:
                threading.Thread(target=L.set_tune, args=(tune,), daemon=True).start()
            elif st.filter == "ours" and st.live:
                threading.Thread(target=mc.live_set, args=(tune,), daemon=True).start()
            return False
        if st.filter and not (st.filter == "ours" and st.live):
            # an older filter without the new parts: started again once with them
            self._mic_do("Updating the noise filter…", lambda: mc.save_tune(tune, st))
        else:
            def work():
                mc.save_tune(tune, st)
                st.tune = dict(tune)
                st.strength = mc.preset_of(tune)
            threading.Thread(target=work, daemon=True).start()
            self._tile_foot_refresh()
        return False

    # ---------------------------------------------------------------- Tweaks
    def _tw_reload(self):
        from plundergear import tweaks

        def work():
            try:
                tws = tweaks.all_tweaks()
                moved = tweaks.drifted(tws)
            except Exception as e:                       # noqa: BLE001 - shown on the tab
                tws, moved = str(e), []
            GLib.idle_add(done, tws, moved)

        def done(tws, moved):
            def sig(ts, mv):
                return [(t.id, t.on, t.shown, t.by_distro) for t in ts] + [(t.id, w) for t, w in mv] \
                    if isinstance(ts, list) else ts
            same = sig(tws, moved) == sig(getattr(self, "tw_list", None), getattr(self, "tw_moved", []))
            self.tw_list, self.tw_moved, self.tw_at = tws, moved, time.monotonic()
            self.tw_when = time.strftime("%H:%M")
            if self.tab == "tweaks" and not same:        # nothing new: the page isn't built again under the pointer
                self.show_tab("tweaks")
            return False
        threading.Thread(target=work, daemon=True).start()

    def _tw_job(self):
        inst = self.cargo.installer if self.cargo else None
        return next((j for j in (inst.jobs if inst else []) if j.action == "tweaks"), None)

    def _build_tweaks(self):
        """A switch on every line; what is flipped waits in one bar (Apply: one question, one password); the
        recommended ones carry a star; the groups in one column, every line the same (user's pick, demo 12-17)."""
        from plundergear import tweaks
        if not hasattr(self, "tw_pending"):
            self.tw_pending = {}             # id -> the state wanted (only the ones that differ from now)
        tws = getattr(self, "tw_list", None)
        if tws is None:
            sp = Gtk.Box(spacing=10)
            spin = Gtk.Spinner()
            spin.start()
            sp.pack_start(spin, False, False, 0)
            sp.pack_start(_label("Looking at your system…", "page-sub"), False, False, 0)
            self.body.pack_start(sp, False, False, 0)
            self._tw_reload()
            return
        if isinstance(tws, str):
            self.body.pack_start(_label("Couldn't read the settings: " + tws, "card-note", wrap=True), False, False, 0)
            return
        busy = self._tw_job() is not None
        if not busy and time.monotonic() - getattr(self, "tw_at", 0) > 60:
            self.tw_at = time.monotonic()                # opened again later: looked at again, quietly
            self._tw_reload()
        rec = tweaks.recommended(tws)
        can = {t.id: t for t in tws if t.shown and not t.by_distro}
        self.tw_pending = {k: v for k, v in self.tw_pending.items() if k in can and can[k].on != v}

        def want(t):
            return self.tw_pending.get(t.id, t.on)

        # -- restart to finish: on top, hard to miss, until the computer has started again
        waiting = tweaks.restart_needed()
        if waiting and not busy:
            rc = _card("hero", "warn-hero", vertical=False, spacing=16)
            img = Gtk.Image.new_from_icon_name("system-reboot", Gtk.IconSize.DIALOG)
            img.set_pixel_size(48)
            img.set_valign(Gtk.Align.CENTER)
            rc.pack_start(img, False, False, 0)
            rt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            rt.pack_start(_label("Restart to finish", "hero-title"), False, False, 0)
            rt.pack_start(_label("These work fully only after a restart: " + ", ".join(waiting) + ".", "card-note",
                                 wrap=True), False, False, 0)
            rc.pack_start(rt, True, True, 0)
            rb = _button("Restart now", "accent", icon="system-reboot-symbolic", cb=self._tw_reboot)
            rb.set_valign(Gtk.Align.CENTER)
            rc.pack_end(rb, False, False, 0)
            self.body.pack_start(rc, False, False, 0)

        # -- user 01-01: something (an update, another program) changed what was set here: said, one button puts it back
        moved = [] if busy else getattr(self, "tw_moved", [])
        if moved:
            n = len(moved)
            mc = _card("hero", "warn-hero", spacing=12)
            mc.pack_start(_label(f"{n} tweaks are no longer as you set them" if n > 1 else
                                 "1 tweak is no longer as you set it", "hero-title", wrap=True), False, False, 0)
            for t, why in moved:
                line = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                line.pack_start(_label(t.title, "card-value-sm", wrap=True), False, False, 0)
                line.pack_start(_label(tweaks.DRIFT[why], "card-note", wrap=True), False, False, 0)
                mc.pack_start(line, False, False, 0)
            mb = reflow.wrap(10)
            ids = [t.id for t, _w in moved]
            reflow.wrap_add(mb, _button("Fix all" if n > 1 else "Fix", "accent",
                                        cb=lambda: self._tw_apply({i: True for i in ids})))

            def leave():
                tweaks.leave(ids)
                self.tw_moved = []
                self.show_tab("tweaks")
            lv = _button("Leave it as it is", "chip", cb=leave)
            lv.set_tooltip_text("PlunderGear won't look after it until you switch it here again")
            reflow.wrap_add(mb, lv)
            mc.pack_start(mb, False, False, 0)
            self.body.pack_start(mc, False, False, 0)

        # -- one slim line: game ready or not, one button for the rest of the recommended
        top = _card("check-row", vertical=False, spacing=14)
        ok = all(want(t) for t in rec)
        img = Gtk.Image.new_from_icon_name("emblem-ok-symbolic" if ok else "starred-symbolic", Gtk.IconSize.DIALOG)
        img.set_pixel_size(30)
        img.get_style_context().add_class("card-icon")
        top.pack_start(img, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        on_n, all_n = len([t for t in rec if want(t)]), len(rec)
        tb.pack_start(_label("Your system is game ready" if ok else "Not quite game ready yet", "card-value-sm",
                             wrap=True), False, False, 0)
        tb.pack_start(_label(f"{on_n} of {all_n} recommended settings on. ★ = recommended.", "card-note", wrap=True),
                      False, False, 0)
        if not moved and not busy and getattr(self, "tw_when", ""):
            tb.pack_start(_label(f"Checked at {self.tw_when}: everything is as you set it.", "card-note", wrap=True),
                          False, False, 0)
        top.pack_start(tb, True, True, 0)
        if not ok:
            b = _button("Turn on the recommended", "accent", icon="starred-symbolic", sensitive=not busy,
                        cb=lambda: self._tw_flip({t.id: True for t in rec if not t.on}))
            b.set_valign(Gtk.Align.CENTER)
            top.pack_end(b, False, False, 0)
        self.body.pack_start(top, False, False, 0)

        # -- the changes waiting: one bar, one question, one password
        if busy:
            bar = Gtk.Box(spacing=10)
            bar.get_style_context().add_class("snap-selbar")
            spin = Gtk.Spinner()
            spin.start()
            bar.pack_start(spin, False, False, 0)
            bar.pack_start(_label("Changing the settings - the line below shows each step.", "card-value-sm",
                                  wrap=True), False, False, 0)
            self.body.pack_start(bar, False, False, 0)
        elif self.tw_pending:
            bar = Gtk.Box(spacing=12)
            bar.get_style_context().add_class("snap-selbar")
            n = len(self.tw_pending)
            tbx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tbx.pack_start(_label(f"{n} changes waiting" if n > 1 else "1 change waiting", "card-value-sm"),
                           False, False, 0)
            tbx.pack_start(_label(", ".join(tr(t.title) for t in tws if t.id in self.tw_pending), "card-note",
                                  wrap=True), False, False, 0)
            bar.pack_start(tbx, True, True, 4)
            ap = _button("Apply", "accent", icon="emblem-ok-symbolic",
                         cb=lambda: self._tw_apply(dict(self.tw_pending)))
            ap.set_valign(Gtk.Align.CENTER)
            bar.pack_end(ap, False, False, 0)
            cn = _button("Cancel", "chip", cb=lambda: self._tw_flip(None))
            cn.set_valign(Gtk.Align.CENTER)
            bar.pack_end(cn, False, False, 0)
            self.body.pack_start(bar, False, False, 0)

        # -- the groups: one column, a quiet header each, every line the same
        icons = {"speed": "speedometer", "memory": "media-flash-symbolic", "disk": "drive-harddisk-symbolic",
                 "network": "network-wireless-symbolic", "updates": "system-software-update-symbolic",
                 "everyday": "preferences-system-symbolic"}
        for gid, gtitle, _icon in tweaks.GROUPS:
            items = [t for t in tws if t.group == gid and t.shown]
            if not items:
                continue
            head = Gtk.Box(spacing=10)
            head.set_margin_top(10)
            gim = Gtk.Image.new_from_icon_name(icons.get(gid, "preferences-system-symbolic"), Gtk.IconSize.MENU)
            gim.set_pixel_size(18)
            gim.get_style_context().add_class("card-icon")
            head.pack_start(gim, False, False, 0)
            head.pack_start(_label(tr(gtitle).upper(), "card-title"), False, False, 0)
            self.body.pack_start(head, False, False, 0)
            card = _card(spacing=0)
            for i, t in enumerate(items):
                if i:
                    card.pack_start(Gtk.Separator(), False, False, 0)
                card.pack_start(self._tw_row(t, want, busy), False, False, 0)
            self.body.pack_start(card, False, False, 0)

        # -- what doesn't fit this computer: folded away
        hidden = [t for t in tws if not t.shown and t.why_hidden]
        if hidden:
            ex = Gtk.Expander()
            n = len(hidden)
            ex.set_label(f"{n} settings don't fit this computer" if n > 1 else "1 setting doesn't fit this computer")
            ex.get_style_context().add_class("card-note")

            def fill(e, _p):                 # built when opened: a folded label has no room (the cut-text check)
                if e.get_expanded() and e.get_child() is None:
                    hb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                    hb.set_margin_top(6)
                    for t in hidden:
                        hb.pack_start(_label(tr(t.title) + " – " + tr(t.why_hidden), "card-note", wrap=True),
                                      False, False, 0)
                    e.add(hb)
                    hb.show_all()
            ex.connect("notify::expanded", fill)
            self.body.pack_start(ex, False, False, 0)
        # the game fixes live in Gun deck - one place each
        g = Gtk.Box(spacing=12)
        g.pack_start(_label(("Game fixes (memory map limit, open files, ntsync, 32-bit packages) are in Gaming → "
                             "Check-up."), "card-note", wrap=True), True, True, 0)
        top_w = self.widget.get_toplevel()
        if hasattr(top_w, "_goto"):
            ob = _button("Open", "chip", cb=lambda: top_w._goto("gundeck", "checkup"))
            ob.set_valign(Gtk.Align.CENTER)
            g.pack_end(ob, False, False, 0)
        self.body.pack_start(g, False, False, 0)

    def _tw_reboot(self):
        from plundergear import power
        power.restart(self.widget, text="Save your work first - open programs close.")

    def _tw_flip(self, changes):
        """changes: {id: wanted} added to what waits; None = forget all."""
        if changes is None:
            self.tw_pending = {}
        else:
            self.tw_pending.update(changes)
        self.show_tab("tweaks")

    def _tw_row(self, t, want, busy) -> Gtk.Widget:
        r = Gtk.Box(spacing=12)
        r.set_margin_top(9)
        r.set_margin_bottom(9)
        # a dot on a line that is flipped but not applied yet; its place is kept on every line
        dot = _label("●", "app-state warn", xalign=0.5)
        dot.set_size_request(16, -1)
        dot.set_opacity(1.0 if t.id in self.tw_pending else 0.0)
        r.pack_start(dot, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        tb.pack_start(_label(t.title, "card-value-sm", wrap=True), False, False, 0)
        from plundergear import drydock
        if t.by_kernel:
            note = tr("Your kernel does this already.")
        elif t.by_distro:
            note = tr("{0} does this already.").format(drydock.system_name())
        else:
            note = tr(t.note)
        nl = _label(note, "card-note")
        nl.set_ellipsize(Pango.EllipsizeMode.END)
        tb.pack_start(nl, False, False, 0)
        ev = Gtk.EventBox()
        ev.add(tb)
        tip = tr(t.note) + (" " + tr("Needs a restart.") if t.restart and not t.by_distro else "")
        ev.set_tooltip_text(tip + "\n\n" + tr("Click to read what it does"))
        ev.connect("realize", lambda w: w.get_window().set_cursor(
            Gdk.Cursor.new_from_name(w.get_display(), "pointer")))
        ev.connect("button-release-event", lambda _w, e, t=t: e.button == 1 and self._tw_show(t))
        r.pack_start(ev, True, True, 0)
        # the star's place is kept on every line, so the switches stand in one column (user 12-17)
        st = _label("★", "card-note", xalign=0.5)
        st.set_size_request(18, -1)
        st.set_valign(Gtk.Align.CENTER)
        if t.recommended and not t.by_distro:
            st.set_tooltip_text(tr("Recommended"))
        else:
            st.set_opacity(0.0)
        r.pack_end(st, False, False, 0)
        if t.by_distro or t.by_kernel:
            ok = _label("✓", "card-icon", xalign=0.5)
            ok.set_size_request(48, -1)
            ok.set_valign(Gtk.Align.CENTER)
            r.pack_end(ok, False, False, 0)
        else:
            sw = Gtk.Switch()
            sw.set_active(want(t))
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_sensitive(not busy)
            sw.get_accessible().set_name(tr(t.title))

            def flip(w, _p, t=t):
                v = w.get_active()
                if v == t.on:
                    self.tw_pending.pop(t.id, None)
                else:
                    self.tw_pending[t.id] = v
                GLib.idle_add(lambda: self.show_tab("tweaks") and False)
            sw.connect("notify::active", flip)
            r.pack_end(sw, False, False, 0)
        return r

    def _tw_show(self, t):
        from plundergear import tweaks_dialog
        tws = getattr(self, "tw_list", None)
        if not isinstance(tws, list):
            from plundergear import tweaks
            tws = tweaks.all_tweaks()
        if tweaks_dialog.show(self.widget.get_toplevel(), tws, t):
            self._tw_apply({t.id: not t.on}, asked=True)
        return True

    def _tw_ask(self, changes) -> bool:
        from plundergear import tweaks_dialog
        tws = getattr(self, "tw_list", None)
        if not isinstance(tws, list):
            from plundergear import tweaks
            tws = tweaks.all_tweaks()
        return tweaks_dialog.ask(self.widget.get_toplevel(), tws, changes)

    def _tw_apply(self, changes, back_to="tweaks", asked=False):
        from plundergear import tweaks, dialogs
        from plundergear.cargo_index import Entry, SourceRef
        from plundergear.installer import Job
        if self.cargo is None or not asked and not self._tw_ask(changes):
            return
        if "psd" in changes:                 # off too: what an open browser writes after the last copy is lost
            open_b = tweaks.browser_running()
            if open_b:
                ok, _i = dialogs.ask(self.widget.get_toplevel(), None, "Close your browser first",
                                     f"Browser in RAM needs the browser closed ({', '.join(open_b)}). "
                                     "Close it, then press Go on.", ok="Go on")
                if not ok or tweaks.browser_running():
                    return
        tws = {t.id: t for t in getattr(self, "tw_list", None) or []}
        self.tw_restart_titles = [tws[k].title for k in changes if k in tws and tws[k].restart]
        job = Job("tweaks", Entry(key="tweaks", name="system settings", icon_name="preferences-system"),
                  SourceRef("pacman", "tweaks"))
        job.changes = dict(changes)
        self.cargo.installer.add(job)
        self.tw_pending = {}
        self.show_tab(back_to)

        def tick():
            if self._tw_job() is not None:
                return True
            tweaks.mark_restart(getattr(self, "tw_restart_titles", []))
            self.tw_restart_titles = []
            self.tw_list = None
            if self.tab == "tweaks":
                self.show_tab("tweaks")
            else:
                self._tw_reload()
            if back_to == "firstaid":
                self._fa_check()
            return False
        GLib.timeout_add(1500, tick)

    # ---------------------------------------------------------------- First aid
    def _fa_check(self):
        from plundergear import firstaid
        self.fa_checking = True

        def work():
            try:
                res = (firstaid.check(), firstaid.kernels(), firstaid.cachyos_switchable())
            except Exception as e:                       # noqa: BLE001 - shown on the tab
                res = str(e)
            GLib.idle_add(done, res)

        def versions(names, known):
            """The version windows' lists, ready before they are opened (nothing is asked on the internet)."""
            for n in names:
                vs = firstaid.kernel_versions(n, online=False)
                GLib.idle_add(lambda n=n, vs=vs: known.update({n: vs}))     # update: None = once

        def done(res):
            self.fa_checking = False
            self.fa = res
            self.fa_versions = {}                    # a kernel may have changed: known again in a moment
            if isinstance(res, tuple):
                names = [k.name for k in res[1] if not k.aur]
                threading.Thread(target=versions, args=(names, self.fa_versions), daemon=True).start()
            self.fa_when = time.strftime("%H:%M")
            n = len(res[0]) if isinstance(res, tuple) else 0
            b = self.tab_buttons.get("firstaid")
            if b is not None:
                b.set_label(f"First aid · {n}" if n else "First aid")
                (b.get_style_context().add_class if n else b.get_style_context().remove_class)("chip-update")
            if self.on_count:
                self.on_count(n)
            if self.tab in ("firstaid", "kernels"):
                self.show_tab(self.tab)
            return False
        threading.Thread(target=work, daemon=True).start()

    def tweaks_watch(self):
        """In the background: did an update or another program change a tweak? A notification, once for each."""
        from plundergear import tweaks
        if self._tw_job() is not None or getattr(self, "_tw_watching", False):
            return
        self._tw_watching = True

        def work():
            try:
                found = tweaks.drifted(tweaks.all_tweaks())
                new = tweaks.news(found)
                if new:
                    subprocess.Popen(["notify-send", "-a", "PlunderGear", "-i", "preferences-system", "--",
                                      tr("Tweaks were changed"),
                                      tr("No longer as you set them: {0}. System > Tweaks puts them back.").format(
                                          ", ".join(tr(t.title) for t in new))],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                    GLib.idle_add(lambda: (self._tw_reload(), False)[1])
            except Exception as e:                       # noqa: BLE001 - only a look: the next one tries again
                print("tweaks watch:", e, flush=True)
            finally:
                self._tw_watching = False
        threading.Thread(target=work, daemon=True).start()

    def _fa_job_elsewhere(self, job):
        if job.action != "tweaks" and not os.environ.get("PLUNDERGEAR_DRYRUN"):
            self.tweaks_watch()                          # an update just ran here
        if job.action != "firstaid" and getattr(self, "fa", None) is not None and not getattr(self, "fa_checking", False):
            self._fa_check()

    def _fa_job(self):
        inst = self.cargo.installer if self.cargo else None
        return next((j for j in (inst.jobs if inst else []) if j.action == "firstaid"), None)

    def _only_part(self, before: str = "", after: str = ""):
        """Keep the body's part before / from the section title `before` / `after` (one page's part shown
        under another sidebar item)."""
        kids = self.body.get_children()
        mark = next((i for i, c in enumerate(kids) if isinstance(c, Gtk.Label) and i18n.same(c.get_text(), before or after)), None)
        if before:
            for c in kids[mark:] if mark is not None else []:
                self.body.remove(c)
        else:
            for c in kids[:mark + 1] if mark is not None else kids:     # the tab says "Kernels" already
                self.body.remove(c)
            if mark is None:
                self.body.pack_start(_label("Looking at the kernels…", "card-note"), False, False, 0)

    def _build_firstaid(self):
        from plundergear import firstaid
        fa = getattr(self, "fa", None)
        checking = getattr(self, "fa_checking", False)
        if fa is None and not checking:
            self._fa_check()                              # by itself when the tab opens
            checking = True
        job = self._fa_job()
        busy = job is not None
        problems, kernels, switchable = fa if isinstance(fa, tuple) else ([], [], [])

        # -- the result at a glance
        hero = _card("hero", "" if not problems else "warn-hero", vertical=False, spacing=16)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        if checking and fa is None:
            tb.pack_start(_label("Looking for problems…", "hero-title"), False, False, 0)
            tb.pack_start(_label("Updates, start-up files, services, drives - a few seconds.", "card-note"),
                          False, False, 0)
        elif isinstance(fa, str):
            tb.pack_start(_label("The check stopped", "hero-title"), False, False, 0)
            tb.pack_start(_label(fa, "card-note", wrap=True), False, False, 0)
        elif not problems:
            from plundergear.calm_art import Scene
            hero.pack_start(Scene("anchor", 64), False, False, 0)
            tb.pack_start(_label("Nothing wrong", "hero-title"), False, False, 0)
            tb.pack_start(_label(f"Checked at {getattr(self, 'fa_when', '')}. Still having trouble? The usual "
                                 "fixes are below.", "card-note", wrap=True), False, False, 0)
        else:
            n = len(problems)
            tb.pack_start(_label(f"{n} thing{'s' if n > 1 else ''} to look at", "hero-title"), False, False, 0)
            tb.pack_start(_label("Each one says what it does before anything changes.", "card-note"),
                          False, False, 0)
        hero.pack_start(tb, True, True, 0)
        if checking:
            spin = Gtk.Spinner()
            spin.start()
            hero.pack_end(spin, False, False, 0)
        else:
            b = _button("Check now", "chip", icon="view-refresh-symbolic", sensitive=not busy, cb=self._fa_check)
            b.set_valign(Gtk.Align.CENTER)
            hero.pack_end(b, False, False, 0)
        self.body.pack_start(hero, False, False, 0)
        if busy:
            bar = Gtk.Box(spacing=10)
            bar.get_style_context().add_class("snap-selbar")
            spin = Gtk.Spinner()
            spin.start()
            bar.pack_start(spin, False, False, 0)
            bar.pack_start(_label(f"{job.title} - the job line below shows each step.", "card-value-sm"),
                           False, False, 0)
            self.body.pack_start(bar, False, False, 0)

        # -- what it found
        if problems:
            card = _card(spacing=4)
            for i, p in enumerate(problems):
                if i:
                    card.pack_start(Gtk.Separator(), False, False, 2)
                row = Gtk.Box(spacing=14)
                row.set_margin_top(6)
                row.set_margin_bottom(6)
                icon = "dialog-warning" if p.level == "warn" else "dialog-information"
                img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
                img.set_valign(Gtk.Align.CENTER)
                row.pack_start(img, False, False, 0)
                t2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                t2.pack_start(_label(p.title, "card-value-sm"), False, False, 0)
                t2.pack_start(_label(p.seen, "card-note", wrap=True), False, False, 0)
                row.pack_start(t2, True, True, 0)
                b = _button(p.button, "accent" if p.level == "warn" else "chip", sensitive=not busy,
                            cb=lambda p=p: self._fa_do(p.action, p.title, p.fix))
                b.set_valign(Gtk.Align.CENTER)
                row.pack_end(b, False, False, 0)
                card.pack_start(row, False, False, 0)
            self.body.pack_start(card, False, False, 0)

        # -- the usual fixes, always here
        self.body.pack_start(_label("Common fixes", "section-title"), False, False, 0)
        card = _card(spacing=4)
        for i, f in enumerate(firstaid.COMMON):
            if i:
                card.pack_start(Gtk.Separator(), False, False, 2)
            row = Gtk.Box(spacing=14)
            row.set_margin_top(4)
            row.set_margin_bottom(4)
            t2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t2.pack_start(_label(f.title, "card-value-sm"), False, False, 0)
            t2.pack_start(_label(f"When {f.when}.", "card-note", wrap=True), False, False, 0)
            row.pack_start(t2, True, True, 0)
            b = _button("Fix", "chip", sensitive=not busy, cb=lambda f=f: self._fa_do(f.action, f.title, f.does))
            b.set_valign(Gtk.Align.CENTER)
            row.pack_end(b, False, False, 0)
            card.pack_start(row, False, False, 0)
        self.body.pack_start(card, False, False, 0)

        # -- kernels
        if kernels:
            FR_boot = firstaid.FR.bootloader()
            self.body.pack_start(_label("Kernels", "section-title"), False, False, 0)
            self.body.pack_start(_label("The core of the system. With more than one, pick in the boot menu" +
                                        (" (Limine starts the one you picked last time)." if FR_boot == "limine"
                                         else ", or set which starts by itself."), "card-note", wrap=True),
                                 False, False, 0)
            n_inst = len([k for k in kernels if k.installed])

            def kernel_row(k) -> Gtk.Widget:
                row = reflow.Flex(spacing=14, folded_spacing=8)   # narrow: the buttons under the text
                btns = []
                row.set_margin_top(6)
                row.set_margin_bottom(6)
                t2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                head = reflow.wrap(8)                            # the tags go on a new line when narrow
                reflow.wrap_add(head, _label(k.title, "card-value-sm"))
                if k.newest and not k.installed:
                    tag = _label(firstaid.short_version(k.newest), "src-tag src-tag-on")
                    tag.set_valign(Gtk.Align.CENTER)
                    tag.set_tooltip_text("The newest version")
                    reflow.wrap_add(head, tag)
                for show, text, css in ((k.running, "RUNNING NOW", "news-tag news-tag-new"),
                                        (k.default and k.installed and n_inst > 1, "STARTS BY ITSELF", "src-tag"),
                                        (k.held, "KEPT AT THIS VERSION", "src-tag src-tag-warn"),
                                        (k.eol, "NO LONGER UPDATED", "src-tag src-tag-warn")):
                    if show:
                        tag = _label(text, css)
                        tag.set_valign(Gtk.Align.CENTER)
                        reflow.wrap_add(head, tag)
                t2.pack_start(head, False, False, 0)
                note = k.note
                if k.installed:
                    note = f"Version {firstaid.short_version(k.version)}" + \
                        (" - updates skip it" if k.held else "") + ". " + \
                        (("This series gets no more fixes. Install a newer kernel, start with it, then remove this "
                          "one.") if k.eol else k.note)
                t2.pack_start(_label(note, "card-note", wrap=True), False, False, 0)
                row.pack_start(t2, True, True, 0)
                if not k.installed:
                    b = _button("Install", "accent", sensitive=not busy, cb=lambda k=k: self._fa_kernel("install", k))
                    b.set_valign(Gtk.Align.CENTER)
                    btns.append(b)
                    if not k.aur and k.name != firstaid.FR.MAINLINE:    # no older builds kept there
                        vb = _button("Other version…", "chip", sensitive=not busy,
                                     cb=lambda k=k: self._fa_versions(k))
                        vb.set_valign(Gtk.Align.CENTER)
                        vb.set_tooltip_text("Install an older version straight away")
                        btns.append(vb)
                else:
                    rb = _button("Remove", "chip", sensitive=not busy and n_inst > 1 and not k.running,
                                 cb=lambda k=k: self._fa_kernel("remove", k))
                    rb.set_valign(Gtk.Align.CENTER)
                    if k.running:
                        rb.set_tooltip_text("The computer runs on it now - start the other kernel first")
                    elif n_inst < 2:
                        rb.set_tooltip_text("It is the only kernel - install the other one first")
                    btns.append(rb)
                    if not k.eol and not k.aur:      # nothing else to pick: the repository has none of it
                        vb = _button("Other version…", "chip", sensitive=not busy,
                                     cb=lambda k=k: self._fa_versions(k))
                        vb.set_valign(Gtk.Align.CENTER)
                        btns.append(vb)
                    if k.held:
                        hb = _button("Let it update", "chip", sensitive=not busy,
                                     cb=lambda k=k: self._fa_kernel("unhold", k))
                        hb.set_valign(Gtk.Align.CENTER)
                        btns.append(hb)
                    if n_inst > 1 and not k.default and FR_boot != "limine":   # Limine remembers the last pick
                        b = _button("Start with this", "chip", sensitive=not busy,
                                    cb=lambda k=k: self._fa_kernel("default", k))
                        b.set_valign(Gtk.Align.CENTER)
                        btns.append(b)
                bar = reflow.Flex(spacing=8, folded_spacing=6)   # side by side, under each other if no room
                for x in reversed(btns):
                    bar.pack_start(x, False, False, 0)
                bar.set_halign(Gtk.Align.START)
                bar.set_valign(Gtk.Align.CENTER)
                row.pack_end(bar, False, False, 0)
                return row

            def group_card(ks) -> Gtk.Widget:
                card = _card(spacing=4)
                for i, k in enumerate(ks):
                    if i:
                        card.pack_start(Gtk.Separator(), False, False, 2)
                    card.pack_start(kernel_row(k), False, False, 0)
                return card

            # user 11-30: groups instead of one long list - what is on the computer first, then what can come
            self.body.pack_start(_label("On this computer", "card-value-sm"), False, False, 0)
            self.body.pack_start(group_card([k for k in kernels if k.installed]), False, False, 0)
            if any(k.installed and k.name == firstaid.FR.MAINLINE for k in kernels):
                self.body.pack_start(self._mainline_warning(), False, False, 0)
                self.body.pack_start(self._mainline_problems(), False, False, 0)
            for gkey, gtitle, gnote in firstaid.KERNEL_GROUPS:
                ks = [k for k in kernels if not k.installed and k.group == gkey]
                if not ks:
                    continue
                head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                head.set_margin_top(10)
                head.pack_start(_label(gtitle, "card-value-sm"), False, False, 0)
                head.pack_start(_label(gnote, "card-note", wrap=True), False, False, 0)
                self.body.pack_start(head, False, False, 0)
                if gkey == "mainline":
                    self.body.pack_start(self._mainline_warning(), False, False, 0)
                self.body.pack_start(group_card(ks), False, False, 0)
                if gkey == "mainline":
                    self.body.pack_start(self._mainline_problems(), False, False, 0)
            if self._cachyos_left():
                # no CachyOS kernel, its package source still on (the user kept it, or the removal stopped)
                c = _card("check-row", vertical=False, spacing=14)
                t4 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                t4.pack_start(_label("CachyOS's package source is still on", "card-value-sm", wrap=True),
                              False, False, 0)
                t4.pack_start(_label("It came with the CachyOS kernel, which is gone.", "card-note", wrap=True),
                              False, False, 0)
                c.pack_start(t4, True, True, 0)
                b = _button("Remove…", "chip", sensitive=not busy, cb=lambda: self._cachyos_off_offer())
                b.set_valign(Gtk.Align.CENTER)
                c.pack_end(b, False, False, 0)
                c.set_margin_top(10)
                self.body.pack_start(c, False, False, 0)
            if switchable:
                # CachyOS's source has its own build of some of the user's programs: kept, switch on request
                c = _card("check-row", vertical=False, spacing=14)
                t3 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                n = len(switchable)
                t3.pack_start(_label(f"CachyOS has its own build of {n} of your program{'s' if n > 1 else ''}",
                                     "card-value-sm", wrap=True), False, False, 0)
                t3.pack_start(_label(", ".join(x.title for x in switchable) + " - yours stay as they are.",
                                     "card-note", wrap=True), False, False, 0)
                c.pack_start(t3, True, True, 0)
                b = _button("Choose…", "chip", sensitive=not busy, cb=lambda: self._cachyos_offer())
                b.set_valign(Gtk.Align.CENTER)
                c.pack_end(b, False, False, 0)
                c.set_margin_top(10)
                self.body.pack_start(c, False, False, 0)

    @staticmethod
    def _mainline_warning(chars: int = 0) -> Gtk.Widget:
        """User 01-01: said loudly - on the Kernels tab and in the question before it is installed."""
        box = Gtk.Box(spacing=14)
        box.get_style_context().add_class("warn-box")
        from plundergear import icons
        pic = icons.lucide("triangle-alert", 24)
        pic.get_style_context().add_class("warn-text")
        pic.set_valign(Gtk.Align.CENTER)
        box.pack_start(pic, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_label("Mainline: not for everyday use", "card-value-sm warn-text", wrap=True), False, False, 0)
        note = _label("Updates bring test versions (rc) by themselves. Games, drivers or the start of the computer "
                      "may break - always keep another kernel.", "card-note", wrap=True)
        if chars:                                    # in a question window: it would pull it as wide as the line
            note.set_max_width_chars(chars)
        t.pack_start(note, False, False, 0)
        box.pack_start(t, True, True, 0)
        return box

    def _mainline_problems(self) -> Gtk.Widget:
        """User 01-01: what is known to be broken in the newest kernel - the kernel developers' own regression list,
        closed at first, asked for when it is opened."""
        from plundergear import firstaid, icons
        card = _card(spacing=8)
        head = Gtk.Button()
        head.set_relief(Gtk.ReliefStyle.NONE)
        head.get_style_context().add_class("fold-head")
        line = Gtk.Box(spacing=10)
        chev = Gtk.Stack()
        for name in ("chevron-right", "chevron-down"):
            chev.add_named(icons.lucide(name, 16), name)
        line.pack_start(chev, False, False, 0)
        line.pack_start(_label("Known problems", "card-value-sm"), False, False, 0)
        head.add(line)
        card.pack_start(head, False, False, 0)
        inside = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inside.set_no_show_all(True)
        card.pack_start(inside, False, False, 0)
        st = {"alive": True}
        card.connect("destroy", lambda *_: st.update(alive=False))

        def web(url):
            Gtk.show_uri_on_window(self.widget.get_toplevel(), url, Gdk.CURRENT_TIME)

        def fill(*rows):
            for c in inside.get_children():
                c.destroy()
            for r in rows:
                r.show_all()
                inside.pack_start(r, False, False, 0)

        def show(bugs):
            if not st["alive"]:
                return False
            if bugs is None:
                fill(_label("The list didn't answer - try again in a minute.", "card-note", wrap=True))
                return False
            rows = [_label("Open problems that came with this kernel, from the kernel developers' own list - the latest "
                           "news first. Most concern one device or program.", "card-note", wrap=True)]
            if not bugs:
                rows.append(_label("None known right now.", "card-value-sm", wrap=True))
            for b in bugs[:12]:
                row = Gtk.Box(spacing=12)
                row.set_margin_top(4)
                t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                t.pack_start(_label(i18n.Raw(b.title), "card-value-sm", wrap=True), False, False, 0)
                day = time.strftime("%Y-%m-%d", time.localtime(b.reported))
                t.pack_start(_label(f"Reported: {day} - a fix is in the works" if b.fix else f"Reported: {day}",
                                    "card-note", wrap=True), False, False, 0)
                row.pack_start(t, True, True, 0)
                go = _button("Details", "chip", cb=lambda b=b: web(b.link))
                go.set_valign(Gtk.Align.CENTER)
                row.pack_end(go, False, False, 0)
                rows += [Gtk.Separator(), row]
            full = _button(f"The whole list ({len(bugs)})", "chip", cb=lambda: web(firstaid.REGZBOT))
            full.set_halign(Gtk.Align.START)
            full.set_margin_top(6)
            fill(*rows, full)
            return False

        def opened(on):
            self.ml_open = on                        # the tab is built again after each job: it stays as it was
            chev.set_visible_child_name("chevron-down" if on else "chevron-right")
            inside.set_visible(on)
            if on and not inside.get_children():
                fill(_label("Looking…", "card-note"))
                threading.Thread(target=lambda: GLib.idle_add(show, firstaid.mainline_bugs()), daemon=True).start()
            elif not on:
                fill()                               # opened again: asked again (kept for an hour)
        head.connect("clicked", lambda *_: opened(not inside.get_visible()))
        if getattr(self, "ml_open", False):
            chev.show_all()
            opened(True)
        return card

    def _fa_update_first(self) -> bool:
        """Arch way: a kernel goes only on an up-to-date system (else it is half an update). True = stopped."""
        ups = getattr(self.cargo, "updates", None) or {}
        n = len([k for k in ups if k[0] == "pacman"])      # AUR / Flatpak updates don't touch the kernel
        if not n:
            return False
        from plundergear import dialogs
        top = self.widget.get_toplevel()
        ok, _i = dialogs.ask(top, None, "Update first",
                             f"{n} update{'s' if n > 1 else ''} wait{'s' if n == 1 else ''}. A new kernel needs an "
                             "up-to-date system.", ok="Open Updates")
        if ok and hasattr(top, "_goto"):
            top._goto("drydock", "updates")
        return True

    def _fa_versions(self, k):
        """Pick a version: the newest, one on this computer already, or an older one from the archive."""
        from plundergear import firstaid
        if self._fa_update_first():
            return
        # user 01-01: it opens at once - with what is known already; the archive is asked while it is open
        vs = self.fa_versions.get(k.name)
        self._fa_pick(k, vs if vs is not None else firstaid.kernel_versions(k.name, online=False))

    def _fa_pick(self, k, vs):
        """Every version the archive has: a search box (7.3 / 6.18.4 ...) and pages of PAGE, newest first. vs: what is
        known already; the archive's answer comes into the open window."""
        from plundergear import dialogs, firstaid
        page_size = 12
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        search = Gtk.SearchEntry()
        box.pack_start(search, False, False, 0)
        lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        rows = page_size if k.name in firstaid.FR.ARCHIVE else min(page_size, max(1, len(vs)))   # no jump later
        lst.set_size_request(460, 46 * rows + 8)
        box.pack_start(lst, False, False, 0)
        nav = Gtk.Box(spacing=8)
        prev_b = _button("‹ Newer", "chip")
        next_b = _button("Older ›", "chip")
        where = _label("", "card-note", xalign=0.5)
        nav.pack_start(prev_b, False, False, 0)
        nav.pack_start(where, True, True, 0)
        nav.pack_end(next_b, False, False, 0)
        box.pack_start(nav, False, False, 0)
        keep = Gtk.CheckButton(label="Keep this version - updates skip it")
        box.pack_start(keep, False, False, 0)
        box.pack_start(_label("One version per kernel: it replaces the installed one."
                              if k.installed else "Installed with its headers - it joins the boot menu.",
                              "card-note", wrap=True), False, False, 0)

        def first_pick(vs):
            return next((v for v in vs if v.installed), None) or next((v for v in vs if v.newest), vs[0] if vs else None)
        start = first_pick(vs)
        st = {"v": start, "page": 0, "shown": vs, "auto": False, "mine": False, "vs": vs, "open": True, "asking": True}

        def set_keep(on):
            st["auto"] = True
            keep.set_active(on)
            st["auto"] = False

        def keep_toggled(_b):
            if not st["auto"]:
                st["mine"] = True                  # the user's own choice: another version doesn't change it back
        keep.connect("toggled", keep_toggled)

        def pick(v):
            st["v"] = v
            if not st["mine"]:
                set_keep(k.held if v.installed else not v.newest)   # an older one: kept, else an update replaces it

        def render():
            for c in lst.get_children():
                lst.remove(c)
            shown = st["shown"]
            pages = max(1, (len(shown) + page_size - 1) // page_size)
            st["page"] = max(0, min(st["page"], pages - 1))
            # a hidden leader keeps every radio here off when the chosen one is on another page
            first = Gtk.RadioButton()
            first.set_no_show_all(True)
            lst.pack_start(first, False, False, 0)
            for v in shown[st["page"] * page_size:(st["page"] + 1) * page_size]:
                rb = Gtk.RadioButton.new_from_widget(first)
                line = Gtk.Box(spacing=8)
                line.pack_start(_label(firstaid.short_version(v.version), "card-value-sm"), False, False, 0)
                for show, text, css in ((v.newest, "NEWEST", "news-tag news-tag-new"),
                                        (v.installed, "INSTALLED", "src-tag src-tag-on"),
                                        (v.local and not v.installed, "DOWNLOADED", "src-tag")):
                    if show:
                        tag = _label(text, css)
                        tag.set_valign(Gtk.Align.CENTER)
                        line.pack_start(tag, False, False, 0)
                rb.add(line)
                rb.set_margin_top(4)
                rb.set_margin_bottom(4)
                lst.pack_start(rb, False, False, 0)
                if v is st["v"]:
                    rb.set_active(True)
                rb.connect("toggled", lambda b, v=v: b.get_active() and pick(v))
            if not shown:
                lst.pack_start(_label("No version matches." if st["vs"] else "Looking for versions…" if st["asking"] else
                                      "The archive didn't answer - try again in a minute.", "card-note", xalign=0.5,
                                      wrap=True), False, False, 12)
            where.set_text("" if not shown else "Looking for versions…" if st["asking"] and pages == 1 and
                           not search.get_text() else f"Page {st['page'] + 1} of {pages}")
            prev_b.set_sensitive(st["page"] > 0)
            next_b.set_sensitive(st["page"] < pages - 1)
            lst.show_all()

        def turn(d):
            st["page"] += d
            render()

        def match():
            q = search.get_text().strip().lower()
            # 7.2 finds 7.2, 7.2.1 ... but not 6.17.2 or 7.20
            st["shown"] = [v for v in st["vs"] if not q or re.match(re.escape(q) + r"(?![0-9])", v.version.lower())]
            search.set_placeholder_text(f"Search {len(st['vs'])} versions - e.g. 6.18 or 7.2.4")

        def searched(_e):
            match()
            st["page"] = 0
            render()

        def ask_archive():
            try:
                new = firstaid.kernel_versions(k.name)
            except Exception:                        # noqa: BLE001 - what is known already stays
                new = None
            GLib.idle_add(answered, new)

        def answered(new):
            if new:
                self.fa_versions[k.name] = new
            if not st["open"]:
                return False
            st["asking"] = False
            if new and new != st["vs"]:
                was = st["v"].version if st["v"] else ""
                st["vs"] = new
                st["v"] = next((v for v in new if v.version == was), None) or first_pick(new)
                match()
                if not was or not st["mine"] and st["v"].version != was:
                    set_keep(k.held if st["v"].installed else not st["v"].newest)
            render()
            return False
        prev_b.connect("clicked", lambda _b: turn(-1))
        next_b.connect("clicked", lambda _b: turn(1))
        search.connect("search-changed", searched)
        match()
        if start is not None:
            st["page"] = vs.index(start) // page_size
            set_keep(k.held if start.installed else not start.newest)
        render()
        box.show_all()
        threading.Thread(target=ask_archive, daemon=True).start()
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, f"{k.title}: which version?", "", ok="Install",
                             field=box)
        st["open"] = False
        v = st["v"]
        if not ok or v is None or v.installed and keep.get_active() == k.held:
            return
        if v.installed:                                  # only keep / let go
            self._fa_kernel("unhold" if not keep.get_active() else "hold", k, ask=False)
            return
        action = f"kernel:version:{k.name}:{v.version}:{'keep' if keep.get_active() else 'free'}"
        name = f"{k.title} {firstaid.short_version(v.version)}"
        text = "It takes the place of the version you have." if k.installed else "It comes next to your other kernels."
        if keep.get_active():
            text += " Updates skip it until you let it update again."
        if self._fa_ask(action, f"{name}: install this version?", text, "Install"):
            self._fa_run(action, name)

    def _fa_kernel(self, step, k, ask=True):
        def _fr_cachyos_on():
            from plundergear import firstaid_root
            return firstaid_root.cachyos_repo_on()

        if step == "install" and self._fa_update_first():
            return
        if step == "install":
            # an NVIDIA card with the ready-made driver: it is built only for Arch's / CachyOS's own kernels -
            # this one would start without a picture driver. Said before anything happens.
            from plundergear import dialogs, firstaid_root
            try:
                firstaid_root.nvidia_modules(k.name)
            except RuntimeError as e:
                dialogs.ask(self.widget.get_toplevel(), None, f"{k.title}: your NVIDIA driver doesn't fit",
                            f"{e}. Without it this kernel would start without the graphics driver - nothing was changed.",
                            ok="OK")
                return
        def install_text():
            # user 11-30: short - only what is true here, the restart on its own line
            from plundergear import firstaid_root
            if k.aur:
                first = "XanMod's ready-made build from the AUR, with its headers."
            elif k.name.startswith("linux-cachyos") and not _fr_cachyos_on():
                first = "Adds CachyOS's package source, then the kernel."
            elif k.name == firstaid_root.MAINLINE and not firstaid_root.miffe_repo_on():
                first = ("Adds the package source of miffe, who also maintains this kernel in the AUR - not Arch's "
                         "own. Then the kernel. Removing the kernel takes the source out again.")
            else:
                first = "The kernel with its headers."
            try:
                nv = bool(firstaid_root.nvidia_modules(k.name))
            except RuntimeError:
                nv = False
            lines = [first]
            if nv:
                lines.append("Your NVIDIA driver part comes with it.")
            lines.append("Then restart and pick it in the boot menu.")
            return "\n".join(lines)

        texts = {
            "install": (f"Install {_the(k.title)}?", install_text()),
            "remove": (f"Remove {_the(k.title)}?", "It leaves the boot menu. The other kernels stay."),
            "default": (f"Start with {_the(k.title)}?", "It starts by itself from the next restart.\n"
                        "The others stay in the boot menu."),
            "unhold": (f"Let {_the(k.title)} update again?", ("Updates handle it again - it goes to the newest "
                                                              "version now.")),
            "hold": (f"Keep {_the(k.title)} at {k.version}?", "Updates skip it until you let it update again."),
        }
        if step == "hold":
            if self._fa_ask(f"kernel:version:{k.name}:{k.version}:keep", *texts[step], "Keep it"):
                self._fa_run(f"kernel:version:{k.name}:{k.version}:keep", f"Keep {_the(k.title)} at its version")
            return
        title, text = texts[step]
        self._fa_do(f"kernel:{step}:{k.name}", title, text, asked_title=True)

    def _fa_do(self, action, title, does, asked_title=False):
        """Every fix asks first: what it does, in one or two sentences."""
        if action.startswith("goto:"):
            _g, page, tab = action.split(":")
            top = self.widget.get_toplevel()
            if hasattr(top, "_goto"):
                top._goto(page, tab)
            return
        if action == "tweaks-refresh":
            from plundergear import firstaid, plan_dialog, tweaks, tweaks_dialog
            ids = [i for i, _t in firstaid.outdated_tweaks()]
            tws = [t for t in tweaks.all_tweaks() if t.id in ids]
            if plan_dialog.ask(self.widget.get_toplevel(), f"{title} - update them?", "Update them", text=does,
                               icon="settings", exact=lambda: tweaks_dialog.exact_groups(tws, {i: True for i in ids})):
                if ids:
                    self._tw_apply({i: True for i in ids}, back_to="firstaid", asked=True)
            return
        if action == "reboot":
            from plundergear import power
            power.restart(self.widget, text="Save your work first - open programs close.")
            return
        ok = self._fa_ask(action, title if asked_title else f"{title} - fix it?", does,
                          "Do it" if action.startswith("kernel:") else "Fix")
        if not ok or self.cargo is None:
            return
        self._fa_run(action, title.rstrip("?") if asked_title else f"First aid: {title}")

    FA_ICONS = {"dblock": "lock-open", "keyring": "key-round", "keyring-reset": "key-round", "badpkg": "package",
                "update-conflicts": "folder", "finish-update": "refresh-cw", "initramfs": "power", "bootmenu": "power",
                "clock": "clock", "flatpak": "shapes", "netretry": "wifi", "own-old": "power", "orphans": "trash-2", "user:sound":
                "headphones", "user:wallet": "key-round", "user:aur-python": "package"}

    def _fa_ask(self, action, title, text, ok) -> bool:
        """The question of a First aid / kernel step, with the exact steps of its own root code."""
        from plundergear import exact, plan_dialog
        snap = plan_dialog.snapshots_on() and self._fa_snapshot(action)
        return plan_dialog.ask(self.widget.get_toplevel(), title, ok, text=text,
                               icon=self.FA_ICONS.get(action, "cpu" if action.startswith("kernel:") else "wrench"),
                               notes=[plan_dialog.SNAPSHOT] if snap else [],
                               extra=self._mainline_warning(54) if action == "kernel:install:linux-mainline" else None,
                               exact=lambda: [("", exact.firstaid(action))])

    @staticmethod
    def _fa_snapshot(action: str) -> bool:
        return (action.startswith("kernel:") or action == "cachyos-off") and not action.startswith("kernel:default")

    def _fa_run(self, action, name, then=None):
        """then(job): called once the job is over (done / failed) instead of the usual follow-ups."""
        from plundergear.cargo_index import Entry, SourceRef
        from plundergear.installer import Job
        job = Job("firstaid", Entry(key=f"firstaid:{action}", name=name, icon_name="tools-symbolic"),
                  SourceRef("pacman", "firstaid"))
        job.target = action
        if self._fa_snapshot(action) and os.path.exists("/etc/snapper/configs/root"):
            from plundergear import drydock
            threading.Thread(target=drydock.take_snapshot, args=(f"Before: {name}", False), daemon=True).start()
        self.cargo.installer.add(job)
        self.show_tab(self.tab if self.tab in ("firstaid", "kernels") else "firstaid")

        def tick():
            if self._fa_job() is not None:
                return True
            self._fa_check()
            if then is not None:
                then(job)
                return False
            if action.startswith("kernel:default:") and job.state == "done":
                self._fa_do("reboot", "", "")             # it starts with the picked kernel after a restart
            if re.match(r"kernel:remove:linux-cachyos", action) and job.state == "done" and self._cachyos_left():
                self._cachyos_off_offer()
                return False
            m = re.match(r"kernel:(install|version):([\w.-]+)", action)
            if m and job.state == "done":
                # user 11-30: first which programs CachyOS could switch, then (once that is over) the restart
                name = m.group(2)
                if not (name.startswith("linux-cachyos") and self._cachyos_offer(
                        after_kernel=True, then=lambda _j: self._restart_offer(name))):
                    self._restart_offer(name)
            return False
        GLib.timeout_add(1500, tick)

    def _restart_offer(self, name: str):
        """User 11-30: right after a new kernel, a restart into it - it becomes the one that starts by itself
        (the others stay in the boot menu), then the computer restarts. Limine: picked in its menu."""
        from plundergear import dialogs, firstaid, firstaid_root
        title = (firstaid.KERNEL_TEXT.get(name) or (firstaid_root.kernel_title(name),))[0]
        limine = firstaid_root.bootloader() == "limine"
        is_default = firstaid_root.default_kernel_user() == name
        text = ("Pick it in the boot menu when the computer starts." if limine else
                "It starts by itself from now on.\nYour other kernels stay in the boot menu.")
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, f"Restart with {_the(title)}?", text,
                             ok="Restart now", cancel="Later")
        if not ok:
            return

        def reboot(job=None):
            if job is None or job.state == "done":
                from plundergear import power
                power.restart(self.widget, ask=False)      # other jobs still in line: once they are done
        if limine or is_default:
            reboot()
        else:
            self._fa_run(f"kernel:default:{name}", f"Start with {_the(title)}", then=reboot)

    def _cachyos_offer(self, after_kernel: bool = False, then=None) -> bool:
        """User 11-30: CachyOS's package source has its own build of some of the user's (AUR) programs. Nothing
        was replaced - here one can switch them, one by one or all at once."""
        from plundergear import dialogs, firstaid
        items = firstaid.cachyos_switchable()
        if not items:
            return False
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_halign(Gtk.Align.CENTER)
        ticks = []
        picked_btn = Gtk.Button(label="Switch picked")
        picked_btn.set_sensitive(False)
        for it in items:
            cb = Gtk.CheckButton()
            line = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            line.pack_start(_label(it.title, "card-value-sm"), False, False, 0)
            line.pack_start(_label(f"{it.new}: your AUR build  →  CachyOS's build" if it.old == [it.new] else
                                   f"{', '.join(it.old)}  →  {it.new}", "card-note"), False, False, 0)
            cb.add(line)
            cb.connect("toggled", lambda *_: picked_btn.set_sensitive(any(t.get_active() for t, _i in ticks)))
            ticks.append((cb, it))
            box.pack_start(cb, False, False, 0)
        ok, idx = dialogs.ask(self.widget.get_toplevel(), None,
                              "CachyOS has these too" if after_kernel else "Switch to CachyOS's build?",
                              "Your own versions stay - nothing was replaced.\n"
                              "Switch the ones you want to get from CachyOS.",
                              ok="Switch all", cancel="Keep mine", field=box, extra=picked_btn)
        chosen = [it for t, it in ticks if idx != -1 or t.get_active()] if ok else []
        if not chosen:
            return False
        self._fa_run("cachyos-switch:" + ",".join(it.new for it in chosen),
                     "Switch to CachyOS's build: " + ", ".join(it.title for it in chosen), then=then)
        return then is not None

    @staticmethod
    def _cachyos_left() -> bool:
        """Our own [cachyos] line is still there, but no CachyOS kernel is."""
        from plundergear import firstaid_root as FR
        if not FR.cachyos_repo_ours() or FR.cachyos_cpu_on():
            return False
        have = set(subprocess.run(["pacman", "-Qq"], capture_output=True, text=True).stdout.split())
        return not any(k in have for k in FR.KERNELS if FR.is_cachyos_kernel(k))

    def _cachyos_off_offer(self, asked: bool = False):
        """User 11-30: no CachyOS kernel any more - its package source can go too. What came from it goes back
        to Arch's / the AUR's build first (asked here, worked out in the background: the AUR is asked)."""
        from plundergear import firstaid

        def work():
            try:
                plan = firstaid.cachyos_off_plan()
            except Exception:
                plan = None
            GLib.idle_add(lambda: ask(plan) and False)

        def ask(plan):
            if plan is None:
                return
            from plundergear import exact, plan_dialog
            if plan_dialog.ask(self.widget.get_toplevel(), "Remove CachyOS's package source?" if asked else
                               "Remove CachyOS's package source too?", "Remove it",
                               text="" if asked else "No CachyOS kernel is left, so it isn't needed.", cancel="Keep it",
                               extra=self._cachyos_off_field(plan),
                               exact=lambda: [("", exact.firstaid("cachyos-off"))]):
                self._fa_run("cachyos-off", "Remove CachyOS's package source")
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _cachyos_off_field(plan) -> Gtk.Widget:
        """User 11-30: the programs as rows - their icon and name, CachyOS's mark -> where each goes back to
        (Arch's / the AUR's mark), then what else goes with the source."""
        from plundergear import source_logos

        def mark(pb, fallback):
            if pb is not None:
                img = Gtk.Image.new_from_pixbuf(pb)
                img.get_style_context().add_class("source-logo")
                return img
            return _label(fallback, "off-mark-text")

        def app_icon(pkg):
            name = plan.icons.get(pkg) or ""
            theme_ = Gtk.IconTheme.get_default()
            if name.startswith("/"):
                try:
                    return Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(name, 40, 40, True))
                except GLib.Error:
                    name = ""
            if not name or not theme_.has_icon(name):
                name = "package-x-generic" if theme_.has_icon("package-x-generic") else "application-x-executable"
            from plundergear import icons
            img = icons.theme_image(name, Gtk.IconSize.DIALOG)      # a program's own icon: never Lucide
            img.set_pixel_size(40)
            return img

        rows = [(n, "aur", f"From the AUR · {aur} · built here") for n, aur in plan.aur] + \
               [(n, "arch", "Arch Linux's own build") for n in plan.arch] + \
               [(n, "stays", "Nobody else has it · stays, without updates") for n in plan.stays]
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_size_request(dialogs.screen_width(560, None, 140), -1)
        if rows:
            box.pack_start(_label("These programs came from it and switch back:", "off-head"), False, False, 2)
        cachy = source_logos.owner_pixbuf("CachyOS", 28)
        same_width = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)     # the marks in one column
        for pkg, kind, where in rows:
            row = Gtk.Box(spacing=14)
            row.get_style_context().add_class("off-row")
            ic = app_icon(pkg)
            ic.set_valign(Gtk.Align.CENTER)
            row.pack_start(ic, False, False, 0)
            txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            txt.set_valign(Gtk.Align.CENTER)
            title = plan.titles.get(pkg) or pkg
            txt.pack_start(_label(title, "card-value-sm"), False, False, 0)
            txt.pack_start(_label(where, "card-note"), False, False, 0)
            row.pack_start(txt, True, True, 0)
            flow = Gtk.Box(spacing=8)
            flow.set_valign(Gtk.Align.CENTER)
            same_width.add_widget(flow)
            flow.pack_start(mark(cachy, "CachyOS"), False, False, 0)
            if kind == "stays":
                flow.pack_start(_label("stays", "off-arrow-text"), False, False, 0)
            else:
                flow.pack_start(_label("→", "off-arrow"), False, False, 0)
                pb = source_logos.aur_pixbuf(28) if kind == "aur" else source_logos.arch_pixbuf(28)
                flow.pack_start(mark(pb, "AUR" if kind == "aur" else "Arch"), False, False, 0)
            row.pack_start(flow, False, False, 0)
            box.pack_start(row, False, False, 0)
        gone = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        gone.get_style_context().add_class("off-gone")
        gone.pack_start(_label("Also goes:", "off-head"), False, False, 0)
        gone.pack_start(_label("the [cachyos] line in pacman.conf · its keyring, mirror list and signing key",
                               "card-note", wrap=True), False, False, 0)
        box.pack_start(gone, False, False, 6)
        return box

    def _tile_foot_refresh(self):
        """The Noise filter tile says which preset - only that label changes, the sliders stay."""
        from plundergear import microphone as mc
        name = dict(mc.STRENGTH_TEXT).get(mc.preset_of(self.mic_tune or {}), "Own tuning")
        lbl = getattr(self, "_filter_foot", None)
        if lbl is not None and lbl.get_parent() is not None:
            lbl.set_text("On · " + name)

    # ---------------------------------------------------------------- Apply
    def _undo(self):
        self.new = plasma.clone(self.old)
        self.sel = None
        self.changed()

    def _apply(self):
        old, new = self.old, plasma.clone(self.new)
        self.busy = "Starting…"
        self.changed()

        def say(t):
            GLib.idle_add(self._say, t)

        def work():
            ok, err = plasma.apply(old, new, say)
            GLib.idle_add(self._applied, ok, err)
        threading.Thread(target=work, daemon=True).start()

    def _say(self, t):
        self.busy = t
        self.changed()
        return False

    def _applied(self, ok, err):
        self.busy = None
        if not ok:
            from plundergear import dialogs
            dialogs.ask(self.widget.get_toplevel(), None, "It didn't work", err or "Plasma said no.", ok="OK",
                        cancel="")
        self.sel = None
        self.reload()
        return False
