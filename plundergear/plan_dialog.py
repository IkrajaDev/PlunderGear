# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The question before something important happens (user 12-07): what it does in plain words, several things as
tiles with one short line each, and - opened by a click - every command and file for those who want to know.

One thing: its picture, its name, a sentence. Several: a tile for each. Below: small notes with a picture (what gets
installed, that a snapshot comes first...). The exact steps are worked out when they are opened, off the GTK thread."""

import os
import threading
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from plundergear import dialogs, icons, reflow, theme  # noqa: E402
from plundergear.i18n import tr  # noqa: E402

SNAPSHOT = ("camera", "A snapshot is taken first, so you can go back.")


@dataclass
class Tile:
    icon: str                                        # a Lucide name
    title: str
    line: str
    tags: List[Tuple[str, str]] = field(default_factory=list)      # (text, css)


def snapshots_on() -> bool:
    return os.path.exists("/etc/snapper/configs/root")


def _words(text: str, css: str, chars: int = 0) -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(0.0)
    lbl.set_line_wrap(True)
    lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if chars:
        # `chars` wide; on a small screen (or a big scale) down to 18 - user 12-10: nothing off-screen
        lbl.set_width_chars(min(chars, 18) if dialogs.small_screen() else chars)
        lbl.set_max_width_chars(chars)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    return lbl


def _tag(text: str, css: str) -> Gtk.Label:
    lbl = _words(text, css)
    lbl.set_line_wrap(False)
    lbl.set_valign(Gtk.Align.CENTER)
    return lbl


def _tile(t: Tile, chars: int, side_tags: bool) -> Gtk.Widget:
    tile = Gtk.Box(spacing=14)
    tile.get_style_context().add_class("off-row")
    pic = icons.lucide(t.icon, 26)
    pic.set_valign(Gtk.Align.CENTER)
    tile.pack_start(pic, False, False, 0)
    col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    col.set_valign(Gtk.Align.CENTER)
    col.pack_start(_words(t.title, "card-value-sm", chars), False, False, 0)
    if t.line:
        col.pack_start(_words(t.line, "card-note", chars), False, False, 0)
    if t.tags:
        tags = Gtk.Box(spacing=6)
        for text, css in t.tags:
            tags.pack_start(_tag(text, css), False, False, 0)
        if side_tags:                               # one column: at the right, all in one line
            tags.set_valign(Gtk.Align.CENTER)
            tile.pack_end(tags, False, False, 0)
        else:
            tags.set_margin_top(3)
            col.pack_start(tags, False, False, 0)
    tile.pack_start(col, True, True, 0)
    return tile


def _foot(icon: str, text: str, chars: int) -> Gtk.Widget:
    """chars 0: in the middle, under the one change's sentence."""
    row = Gtk.Box(spacing=10)
    if not chars:
        row.set_halign(Gtk.Align.CENTER)
    pic = icons.lucide(icon, 18)
    pic.set_valign(Gtk.Align.START)
    row.pack_start(pic, False, False, 0)
    lbl = _words(text, "card-note", chars)
    if not chars:
        lbl.set_max_width_chars(52)
    row.pack_start(lbl, True, True, 0)
    return row


_NAMES = {"write": "Writes {path}", "edit": "Changes in {path}", "remove": "Deletes {path}",
          "copy": "Keeps a copy: {path}", "back": "Puts back {path}"}


def _exact_view(work: Callable[[], list]) -> Gtk.Widget:
    """work() -> [(heading or "", [exact.Step])], called in a thread."""
    view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    view.get_style_context().add_class("exact-view")
    view.set_left_margin(14)
    view.set_right_margin(14)
    view.set_top_margin(10)
    view.set_bottom_margin(10)
    buf = view.get_buffer()
    head = buf.create_tag("head", weight=Pango.Weight.BOLD, foreground=theme.P["accent"], pixels_above_lines=10)
    what = buf.create_tag("what", foreground=theme.P["fg"], pixels_above_lines=4)
    inner = buf.create_tag("inner", left_margin=34)
    buf.insert_with_tags(buf.get_end_iter(), tr("Working it out…"), what)

    def fill(groups):
        buf.set_text("")

        def put(text, tag):
            buf.insert_with_tags(buf.get_end_iter(), text + "\n", tag)
        for title, steps in groups:
            if title:
                put(tr(title), head)
            if not steps:
                put(tr("Nothing to change - it is set this way already."), what)
            for kind, path, lines in steps:
                if kind == "run":
                    put("$ " + path, what)
                elif kind == "note":
                    put(tr(path), what)
                elif kind == "removes":
                    put(tr("Deletes {n} files in {path}").format(n=lines[0], path=path), what)
                    continue
                else:
                    put(tr(_NAMES[kind]).format(path=path), what)
                for x in lines:
                    put(x, inner)
        end = buf.get_end_iter()
        if end.backward_char():
            buf.delete(end, buf.get_end_iter())
        return False

    def run():
        try:
            groups = work()
        except Exception as e:                      # noqa: BLE001 - the details only, the question still works
            groups = [("", [("note", str(e), [])])]
        GLib.idle_add(fill, groups)
    threading.Thread(target=run, daemon=True).start()
    return view


def _scroller(child: Gtk.Widget, height: int) -> Gtk.ScrolledWindow:
    sc = Gtk.ScrolledWindow()
    sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sc.set_overlay_scrolling(False)
    sc.get_style_context().add_class("settings-scroll")
    sc.set_propagate_natural_width(True)
    sc.set_propagate_natural_height(True)
    sc.set_max_content_height(height)
    sc.add(child)
    return sc


def _room(parent) -> int:
    """How tall the tiles may be: title, notes and buttons stay in view on a small screen."""
    win = parent.get_window() if isinstance(parent, Gtk.Window) else None
    room = dialogs.workarea(win)[1] - 360
    # a low screen: no scroller of their own - the whole window scrolls (dialogs.fit_screen), one scrollbar
    return min(660, room) if room >= 300 else 10000


def ask(parent, title: str, ok: str, text: str = "", icon: str = "", tiles: Optional[List[Tile]] = None,
        notes: Optional[List[Tuple[str, str]]] = None, exact: Optional[Callable[[], list]] = None,
        extra: Optional[Gtk.Widget] = None, danger: bool = False, cancel: str = "Cancel") -> bool:
    """icon: the one thing's picture (no tiles). notes: [(Lucide name, sentence)]. exact: see _exact_view.
    extra: the caller's own widget (ticks) above the notes."""
    tiles = tiles or []
    two = len(tiles) > 4
    wide = 84 if two else 52 if tiles else 0
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    tile_box = None
    if tiles:
        small = dialogs.small_screen(parent)
        grid = reflow.Cols(2 if two else 1, spacing=10, least_cols=1 if small else 2)  # one column on a small screen
        for t in tiles:
            w = _tile(t, 36 if two else 46, not two)
            w.set_hexpand(True)
            grid.add_cell(w)
        room = _room(parent)
        tile_box = _scroller(grid, room)

        def fit(*_a):
            """As tall as the tiles at their real width (a window that can't be resized opened at its least height:
            one tile of four to be seen)."""
            h = min(room, grid.get_preferred_height_for_width(max(1, grid.get_allocated_width()))[1])
            if tile_box.get_min_content_height() != h:
                tile_box.set_min_content_height(h)
            return False
        grid.connect("size-allocate", lambda *_: GLib.idle_add(fit))
        body.pack_start(tile_box, True, True, 4)
    if extra is not None:
        body.pack_start(extra, False, False, 4)
    for pic, line in notes or []:
        body.pack_start(_foot(pic, line, wide), False, False, 0)
    if exact is not None:
        # the exact steps: closed at first; open, they take the tiles' place (one change: they open below it)
        more = Gtk.Button()
        more.get_style_context().add_class("po-dialog-cancel")
        more.get_style_context().add_class("exact-btn")
        more.set_halign(Gtk.Align.START if tiles else Gtk.Align.CENTER)
        inside = Gtk.Box(spacing=8)
        chev = Gtk.Stack()
        for name in ("chevron-right", "chevron-down"):
            chev.add_named(icons.lucide(name, 14), name)
        inside.pack_start(chev, False, False, 0)
        inside.pack_start(_tag("Exactly what it does", ""), False, False, 0)
        more.add(inside)
        made: List[Gtk.Widget] = []

        def toggle(*_a):
            if not made:
                sc = _scroller(_exact_view(exact), 300)
                # the tiles' place, or 560 wide - narrower when the screen is (reflow.AtLeast: no fixed width)
                sc.set_size_request(-1, tile_box.get_allocated_height() if tile_box else -1)
                holder = Gtk.Box()
                want = tile_box.get_allocated_width() if tile_box else 560
                holder.set_size_request(min(want, dialogs.workarea(parent)[0] - 140), -1)
                holder.pack_start(sc, True, True, 0)
                if tile_box:
                    sc.set_max_content_height(max(300, tile_box.get_allocated_height()))
                holder.show_all()
                holder.hide()
                body.pack_start(holder, True, True, 4)
                body.reorder_child(holder, 0 if tile_box else -1)
                made.append(holder)
            opened = not made[0].get_visible()
            made[0].set_visible(opened)
            if tile_box:
                tile_box.set_visible(not opened)
            chev.set_visible_child_name("chevron-down" if opened else "chevron-right")

        more.connect("clicked", toggle)
        more.set_margin_top(4)
        body.pack_start(more, False, False, 0)
        if os.environ.get("PLUNDERGEAR_TW_EXACT"):  # dev aid: screenshots with it open
            GLib.timeout_add(1000, lambda: (more.clicked(), False)[1])
    picture = icons.lucide(icon, 60) if icon and not tiles else None
    yes, _i = dialogs.ask(parent, picture, title, text, field=body if body.get_children() else None, ok=ok,
                          danger=danger, cancel=cancel)
    return yes
