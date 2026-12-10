# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Toasts (user 12-06, design idea 6): a short line that slides up at the bottom of the page and goes by
itself - for a small "done" that doesn't need a window with an OK button. Errors and questions stay windows.

    toast.show("Deck layout saved")
    toast.show("Nothing changed", kind="info", action=("Undo", callback))

The main window gives its page overlay once (attach); a newer toast takes the place of the one showing."""

from typing import Callable, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

ICONS = {"ok": "object-select-symbolic", "info": "dialog-information-symbolic", "warn": "dialog-warning-symbolic"}
SLIDE_MS = 220

_state = {"rev": None, "timer": 0}


def attach(overlay: Gtk.Overlay):
    """Once, by the main window: toasts show over this overlay's bottom centre."""
    rev = Gtk.Revealer()
    rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
    rev.set_transition_duration(SLIDE_MS)
    rev.set_halign(Gtk.Align.CENTER)
    rev.set_valign(Gtk.Align.END)
    rev.set_margin_bottom(22)
    rev.set_no_show_all(True)
    # a hidden revealer would still take the overlay's clicks under it: it is only shown while a toast is on
    rev.connect("notify::child-revealed", lambda r, _p: None if r.get_reveal_child() else r.hide())
    overlay.add_overlay(rev)
    overlay.set_overlay_pass_through(rev, False)
    _state["rev"] = rev


def _box(text: str, kind: str, action: Optional[Tuple[str, Callable[[], None]]]) -> Gtk.Widget:
    box = Gtk.Box(spacing=10)
    box.get_style_context().add_class("toast")
    box.get_style_context().add_class("toast-" + kind)
    img = Gtk.Image.new_from_icon_name(ICONS.get(kind, ICONS["ok"]), Gtk.IconSize.MENU)
    img.set_pixel_size(16)
    img.get_style_context().add_class("toast-icon")
    box.pack_start(img, False, False, 0)
    lbl = Gtk.Label(label=text, xalign=0)
    lbl.set_ellipsize(Pango.EllipsizeMode.END)
    lbl.set_max_width_chars(70)
    box.pack_start(lbl, True, True, 0)
    if action:
        b = Gtk.Button(label=action[0])
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("toast-action")
        b.connect("clicked", lambda *_: (hide(), action[1]()))
        box.pack_start(b, False, False, 0)
    close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
    close.set_relief(Gtk.ReliefStyle.NONE)
    close.get_style_context().add_class("toast-close")
    close.set_tooltip_text("Close")
    close.connect("clicked", lambda *_: hide())
    box.pack_start(close, False, False, 0)
    return box


def show(text: str, kind: str = "ok", action: Optional[Tuple[str, Callable[[], None]]] = None,
         seconds: float = 3.5) -> bool:
    """Show a toast; False when there is no main window to show it in (then nothing happens)."""
    rev = _state["rev"]
    if rev is None:
        return False
    if _state["timer"]:
        GLib.source_remove(_state["timer"])
        _state["timer"] = 0
    old = rev.get_child()
    if old is not None:
        rev.remove(old)
    box = _box(text, kind, action)
    rev.add(box)
    box.show_all()
    rev.show()
    rev.set_reveal_child(True)
    # a little longer with a button on it - time to reach it
    _state["timer"] = GLib.timeout_add(int((seconds + (2.5 if action else 0)) * 1000), _timeout)
    return True


def _timeout():
    _state["timer"] = 0
    hide()
    return False


def hide():
    rev = _state["rev"]
    if _state["timer"]:
        GLib.source_remove(_state["timer"])
        _state["timer"] = 0
    if rev is not None and rev.get_reveal_child():
        rev.set_reveal_child(False)
