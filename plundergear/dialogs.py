# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""PlunderGear's own question window: a big picture, a short title, one or two sentences,
optional choice cards, and two buttons. Used instead of the desktop's plain message box."""

import re
from typing import Callable, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402


class Choice:
    def __init__(self, title: str, text: str, picture: Gtk.Widget, tag: str = ""):
        self.title = title
        self.text = text
        self.picture = picture
        self.tag = tag                  # a small badge under the title ("RECOMMENDED", user 12-15)


PANEL_H = 48


def workarea(win=None) -> Tuple[int, int]:
    """The usable screen (without panels) the window is on, in logical px. Dev aid:
    PLUNDERGEAR_FAKE_WORKAREA=800x450 (1600x900 at 200 %)."""
    import os
    fake = os.environ.get("PLUNDERGEAR_FAKE_WORKAREA", "")
    if "x" in fake:
        w, _x, h = fake.partition("x")
        return int(w), int(h)
    disp = Gdk.Display.get_default()
    mon = None
    if disp is not None:
        gw = win.get_window() if isinstance(win, Gtk.Widget) else win
        mon = disp.get_monitor_at_window(gw) if gw is not None else disp.get_primary_monitor() or disp.get_monitor(0)
    if mon is None:
        return 1280, 720
    r, full = mon.get_workarea(), mon.get_geometry()
    h = r.height
    if h == full.height and "Wayland" in type(disp).__name__:
        h -= PANEL_H                # Wayland tells no one about the panels: room for a usual one (VM 12-14)
    return r.width, h


def small_screen(win=None) -> bool:
    """Too narrow for the question windows' usual widths (they open at their least size): their tiles fold,
    their texts get narrower. 1600x900 at 200 % = 800 px; a 1360x768 screen keeps the usual look."""
    return workarea(win)[0] < 1200


def screen_width(want: int, parent=None, room: int = 80) -> int:
    """`want` px wide, but no wider than the screen less `room` (a fixed width that must not run off a small
    screen / big scale, user 12-10)."""
    return min(want, max(320, workarea(parent)[0] - room))


class FitScroller(Gtk.ScrolledWindow):
    """A scroller that asks for its child's real height at the width it gets, at most `most_h` (GTK3's own passes
    on the height at no particular width: on KWin the welcome window opened as tall as the screen because of one
    page's 2246 px, and never shrank back; user 12-14)."""
    __gtype_name__ = "PlunderGearFitScroller"

    def __init__(self, child: Gtk.Widget, most_w: int, most_h: int):
        super().__init__()
        self.most_w, self.most_h = most_w, most_h
        # no scrollbar (nor its room) while it all fits: the window looks as it always did
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.EXTERNAL)
        self.set_overlay_scrolling(False)
        self.get_style_context().add_class("settings-scroll")
        self.inner = child
        self.add(child)
        vp = self.get_child()
        if isinstance(vp, Gtk.Viewport):
            vp.set_shadow_type(Gtk.ShadowType.NONE)
        child.connect("size-allocate", lambda *_a: GLib.idle_add(self._bar))

    def _width(self):
        least, nat = self.inner.get_preferred_width()
        return least, max(least, min(nat, self.most_w))

    def _height(self, width: int) -> int:
        return min(self.most_h, self.inner.get_preferred_height_for_width(max(width, self._width()[0]))[1])

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_get_preferred_width(self):
        return self._width()

    def do_get_preferred_width_for_height(self, _h):
        return self._width()

    def do_get_preferred_height(self):
        h = self._height(self._width()[1])
        return h, h

    def do_get_preferred_height_for_width(self, width):
        h = self._height(width)
        return h, h

    def _bar(self) -> bool:
        """The scrollbar only when the content is taller than the screen lets it be."""
        width = self.inner.get_allocated_width()
        if width > 1:
            need = self.inner.get_preferred_height_for_width(width)[1]
            pol = Gtk.PolicyType.AUTOMATIC if need > self.most_h else Gtk.PolicyType.EXTERNAL
            if self.get_policy()[1] != pol:
                self.set_policy(Gtk.PolicyType.NEVER, pol)
        return False


def fit_screen(child: Gtk.Widget, parent=None, room_w: int = 80, room_h: int = 160) -> Gtk.ScrolledWindow:
    """child in a scroller as big as its natural size, but never bigger than the screen less room_w / room_h
    (a small screen / big scale: it scrolls instead of the window running off the screen; user 12-10)."""
    w, h = workarea(parent)
    return FitScroller(child, max(300, w - room_w), max(120, h - room_h))


def _label(text: str, css: str, center: bool = True) -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.set_line_wrap(True)
    lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    lbl.set_justify(Gtk.Justification.CENTER if center else Gtk.Justification.LEFT)
    lbl.set_xalign(0.5 if center else 0.0)
    lbl.set_max_width_chars(42)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    return lbl


def ask(parent: Optional[Gtk.Window], picture: Optional[Gtk.Widget], title: str, text: str,
        ok: str, cancel: str = "Cancel", choices: Optional[List[Choice]] = None, default: int = 0,
        ok_for: Optional[Callable[[int], str]] = None, danger: bool = False,
        field: Optional[Gtk.Widget] = None, extra: Optional[Gtk.Button] = None,
        careful: bool = False) -> Tuple[bool, int]:
    """Shows the window and waits. Returns (pressed ok, index of the chosen card); extra: a third button
    (the caller's, between the two) - pressing it returns (True, -1). careful: a yes nobody gives by accident - the
    keyboard is on the no, and the yes wakes up a moment later (a double click / Enter meant for the question before)."""
    if not isinstance(parent, Gtk.Window):              # a late answer for a page no longer in a window
        app = Gtk.Application.get_default()
        parent = app.get_active_window() if app else None
    d = Gtk.Dialog(transient_for=parent, modal=True)
    d.set_decorated(False)
    # an empty title bar of our own: KWin then draws no frame or title of its own either
    bar = Gtk.Box()
    bar.set_size_request(-1, 0)
    d.set_titlebar(bar)
    d.set_resizable(False)
    d.get_style_context().add_class("po-dialog")
    area = d.get_content_area()
    area.set_spacing(0)
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    outer.get_style_context().add_class("po-dialog-body")
    area.pack_start(outer, True, True, 0)
    # everything but the buttons: scrolls on a screen too small for it, the buttons stay in view
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    outer.pack_start(fit_screen(box, parent), True, True, 0)

    if picture is not None:
        picture.set_halign(Gtk.Align.CENTER)
        box.pack_start(picture, False, False, 4)
    box.pack_start(_label(title, "po-dialog-title"), False, False, 0)
    if text:
        # no line break inside /dev/sda or /mnt/games (Pango may break after a slash)
        box.pack_start(_label(re.sub(r"(?<=/)(?=[\w.-])", "\u2060", text), "po-dialog-text"), False, False, 0)
    if field is not None:                     # one text field (a name...): it gets the keyboard
        box.pack_start(field, False, False, 6)

    chosen = [default]
    ok_btn = Gtk.Button(label=ok_for(default) if ok_for else ok)
    if choices:
        row = Gtk.Box(spacing=12, homogeneous=True)
        row.set_margin_top(8)
        buttons = []

        def pick(i):
            chosen[0] = i
            for j, b in enumerate(buttons):
                ctx = b.get_style_context()
                (ctx.add_class if j == i else ctx.remove_class)("po-choice-on")
            if ok_for:
                ok_btn.set_label(ok_for(i))

        for i, c in enumerate(choices):
            b = Gtk.Button()
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.get_style_context().add_class("po-choice")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            c.picture.set_halign(Gtk.Align.CENTER)
            inner.pack_start(c.picture, False, False, 2)
            inner.pack_start(_label(c.title, "po-choice-title"), False, False, 0)
            if any(x.tag for x in choices):    # the same height in every card: the texts stay level
                tag = _label(c.tag or "·", "src-tag")
                tag.set_halign(Gtk.Align.CENTER)
                tag.set_line_wrap(False)              # a badge is one word: never broken in two
                if not c.tag:
                    tag.set_opacity(0)
                inner.pack_start(tag, False, False, 0)
            sub = _label(c.text, "po-choice-text")
            sub.set_max_width_chars(18)
            inner.pack_start(sub, False, False, 0)
            b.add(inner)
            b.connect("clicked", lambda _b, i=i: pick(i))
            buttons.append(b)
            row.pack_start(b, True, True, 0)
        box.pack_start(row, False, False, 0)
        pick(default)

    btns = Gtk.Box(spacing=10, homogeneous=True)
    btns.set_margin_top(14)
    cancel_btn = Gtk.Button(label=cancel)
    cancel_btn.get_style_context().add_class("po-dialog-cancel")
    cancel_btn.connect("clicked", lambda *_: d.response(Gtk.ResponseType.CANCEL))
    ok_btn.get_style_context().add_class("danger" if danger else "accent")
    ok_btn.connect("clicked", lambda *_: d.response(Gtk.ResponseType.OK))
    if cancel:                       # cancel="" = a plain message with OK only
        btns.pack_start(cancel_btn, True, True, 0)
    if extra is not None:
        extra.get_style_context().add_class("po-dialog-cancel")
        extra.connect("clicked", lambda *_: d.response(2))
        btns.pack_start(extra, True, True, 0)
    btns.pack_start(ok_btn, True, True, 0)
    outer.pack_start(btns, False, False, 0)

    d.show_all()
    if isinstance(field, Gtk.Entry):
        field.connect("activate", lambda *_: ok_btn.clicked())
    (field if field is not None else cancel_btn if careful and cancel else ok_btn).grab_focus()
    if careful:
        ok_btn.set_sensitive(False)
        GLib.timeout_add(900, lambda: ok_btn.set_sensitive(True) and False)
    resp = d.run()
    if field is not None and field.get_parent() is not None:
        field.get_parent().remove(field)    # keep it alive: destroy() would empty it before the caller reads it
    d.destroy()
    if resp == 2:
        return True, -1
    return resp == Gtk.ResponseType.OK, chosen[0]


def no_wheel(widget: Gtk.Widget) -> Gtk.Widget:
    """A slider / number field doesn't change under the mouse wheel: the wheel scrolls the page
    (the user scrolled past and changed values without meaning to)."""
    def on_scroll(w, _ev):
        w.stop_emission_by_name("scroll-event")       # the widget's own handler doesn't run...
        return False                                   # ...the event goes on to the page's scroller
    widget.connect("scroll-event", on_scroll)
    return widget
