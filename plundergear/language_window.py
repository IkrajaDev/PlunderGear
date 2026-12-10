# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The very first start (user 12-06, as PlunderHub's): before the window and the welcome tour, a small window
with the languages as tiles. The system's language is picked to begin with; Continue (or Enter) goes on."""

import os

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from plundergear import settings  # noqa: E402
from plundergear.i18n import AVAILABLE, LANGUAGE_NATIVE_NAMES, LANGUAGE_ORDER, _  # noqa: E402


def wanted() -> bool:
    """Only at the very first start - never in a test or a screenshot copy (PLUNDERGEAR_LANGPICK=1 forces it)."""
    if os.environ.get("PLUNDERGEAR_LANGPICK"):
        return True
    if os.environ.get("PLUNDERGEAR_SELFTEST") or os.environ.get("PLUNDERGEAR_APPID"):
        return False
    return not settings.get("language") and not settings.get("welcome_seen")


def _system_language() -> str:
    loc = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "")
    loc = loc.split(".")[0].lower()
    return next((c for c in (loc, loc.split("_")[0]) if c in LANGUAGE_NATIVE_NAMES), "en")


def _label(text: str, css: str) -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.get_style_context().add_class(css)
    lbl.set_line_wrap(True)
    lbl.set_justify(Gtk.Justification.CENTER)
    lbl.set_max_width_chars(46)
    return lbl


def run() -> str:
    """Shows the window and waits; the picked language is saved and returned."""
    from plundergear import app_icon
    d = Gtk.Dialog(modal=True, title="PlunderGear")
    d.set_decorated(False)
    bar = Gtk.Box()
    bar.set_size_request(-1, 0)
    d.set_titlebar(bar)
    d.set_resizable(False)
    d.set_position(Gtk.WindowPosition.CENTER)
    d.get_style_context().add_class("po-dialog")
    area = d.get_content_area()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    box.get_style_context().add_class("po-dialog-body")
    area.pack_start(box, True, True, 0)

    logo = app_icon.logo_image(72)
    logo.set_halign(Gtk.Align.CENTER)
    box.pack_start(logo, False, False, 4)
    box.pack_start(_label(_("Choose your language"), "po-dialog-title"), False, False, 0)
    box.pack_start(_label(_("You can change it later in Settings."), "po-dialog-text"), False, False, 0)

    picked = {"code": _system_language()}
    grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
    grid.set_margin_top(10)
    tiles = {}
    note = _label("", "po-dialog-text")
    note.set_no_show_all(True)

    def pick(code: str):
        picked["code"] = code
        for c, b in tiles.items():
            ctx = b.get_style_context()
            (ctx.add_class if c == code else ctx.remove_class)("po-choice-on")
        # the window speaks the picked language at once - the system's is picked first, so a Hungarian
        # desktop never meets "Choose your language" (first-start test 12-09)
        from plundergear import i18n
        settings.set("language", code)
        i18n.switch(code)
        # translations come later (user 12-06): the pick is kept, English until it is ready
        note.set_text(_("This language comes in a later version - English until then."))
        note.set_visible(code not in AVAILABLE)

    for i, code in enumerate(LANGUAGE_ORDER):
        b = Gtk.Button(label=LANGUAGE_NATIVE_NAMES[code])
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("po-choice")
        b.get_style_context().add_class("lang-tile")
        b.connect("clicked", lambda _b, c=code: pick(c))
        tiles[code] = b
        grid.attach(b, i % 3, i // 3, 1, 1)
    box.pack_start(grid, False, False, 0)
    box.pack_start(note, False, False, 2)

    go = Gtk.Button(label=_("Continue"))
    go.get_style_context().add_class("accent")
    go.set_margin_top(12)
    go.connect("clicked", lambda *_a: d.response(Gtk.ResponseType.OK))
    box.pack_start(go, False, False, 0)

    def on_key(_w, ev) -> bool:
        if ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_Escape):
            d.response(Gtk.ResponseType.OK)
            return True
        return False
    d.connect("key-press-event", on_key)
    pick(picked["code"])
    d.show_all()
    go.grab_focus()
    d.run()
    d.destroy()
    settings.set("language", picked["code"])
    from plundergear import i18n                         # the window and the welcome come in the pick
    i18n.switch(picked["code"])
    i18n.write_widget_texts()
    return picked["code"]
