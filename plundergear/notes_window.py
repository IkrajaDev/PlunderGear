# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Proton versions and what's new in each: the versions on the left, the chosen one's
release notes on the right (GitHub Markdown made readable), Install on top."""

import html
import re
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk, Pango  # noqa: E402

from plundergear.i18n import Raw  # noqa: E402


def md_to_markup(md: str) -> str:
    """Enough of GitHub Markdown for release notes: headings, bullets, **bold**, `code`, links."""
    out = []
    for raw in md.replace("\r", "").split("\n"):
        line = raw.rstrip()
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            size = {1: "x-large", 2: "large"}.get(len(m.group(1)), "medium")
            out.append(f'\n<span size="{size}" weight="bold">{_inline(m.group(2))}</span>')
            continue
        m = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if m:
            indent = "    " * (len(m.group(1)) // 2)
            out.append(f"{indent}•  {_inline(m.group(2))}")
            continue
        out.append(_inline(line))
    text = "\n".join(out).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def _inline(s: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", s)      # [text](url) -> text
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<tt>\1</tt>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<![\w*])\*([^*]+)\*(?![\w*])", r"<i>\1</i>", s)
    return s


def _label(text, css="", xalign=0.0, markup=False, wrap=False):
    lbl = Gtk.Label(xalign=xalign)
    (lbl.set_markup if markup else lbl.set_text)(text)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lbl


class NotesWindow(Gtk.Window):
    """releases: newest first. state(tag) -> "latest" / "installed" / "" ; install(release)."""

    def __init__(self, parent, title: str, releases: List, have_tag: Optional[str],
                 state: Callable[[str], str], install: Callable, select_tag: Optional[str] = None):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_decorated(False)
        self.set_titlebar(Gtk.Box())          # no KWin title bar either
        self.get_style_context().add_class("notes-window")
        w, h = parent.get_size() if parent else (1200, 800)
        self.set_default_size(min(1000, int(w * 0.85)), min(700, int(h * 0.85)))
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.releases, self.have, self.state, self.install = releases, have_tag, state, install
        self.connect("key-press-event", lambda _w, e: e.keyval == Gdk.KEY_Escape and self.destroy())
        self.connect("button-press-event", lambda _w, e: e.button == 8 and (self.destroy() or True))

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(outer)
        head = Gtk.Box(spacing=12)
        head.get_style_context().add_class("notes-head")
        head.pack_start(_label(title, "page-title"), False, False, 0)
        close = Gtk.Button(label="Close")
        close.get_style_context().add_class("chip")
        close.set_valign(Gtk.Align.CENTER)
        close.connect("clicked", lambda *_: self.destroy())
        head.pack_end(close, False, False, 0)
        outer.pack_start(head, False, False, 0)

        body = Gtk.Box()
        outer.pack_start(body, True, True, 0)
        side = Gtk.ScrolledWindow()
        side.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        side.set_overlay_scrolling(False)
        side.set_size_request(270, -1)
        side.get_style_context().add_class("notes-side")
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        newer = True
        for r in releases:
            if r.tag == have_tag:
                newer = False
            row = Gtk.ListBoxRow()
            row.rel = r
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            top = Gtk.Box(spacing=6)
            top.pack_start(_label(r.tag, "side-title"), False, False, 0)
            st = state(r.tag)
            if r.tag == have_tag:
                top.pack_end(_label("IN USE", "notes-pill"), False, False, 0)
            elif st:
                top.pack_end(_label("HERE", "notes-pill dim"), False, False, 0)
            elif newer and have_tag:
                top.pack_end(_label("NEW", "notes-pill new"), False, False, 0)
            box.pack_start(top, False, False, 0)
            box.pack_start(_label(f"{r.date}  ·  {r.size / 2**20:.0f} MB", "side-sub"), False, False, 0)
            row.add(box)
            self.list.add(row)
        self.list.connect("row-selected", self._show)
        side.add(self.list)
        body.pack_start(side, False, False, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right.get_style_context().add_class("notes-main")
        bar = Gtk.Box(spacing=12)
        self.r_title = _label("", "hero-title")
        bar.pack_start(self.r_title, False, False, 0)
        self.r_btn = Gtk.Button()
        self.r_btn.get_style_context().add_class("accent")
        self.r_btn.connect("clicked", self._install)
        bar.pack_end(self.r_btn, False, False, 0)
        right.pack_start(bar, False, False, 0)
        self.r_hint = _label("", "card-note", wrap=True)
        right.pack_start(self.r_hint, False, False, 0)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_overlay_scrolling(False)
        self.notes = _label("", "notes-text", markup=True, wrap=True)
        self.notes.set_valign(Gtk.Align.START)
        self.notes.set_selectable(True)
        sc.add(self.notes)
        self.notes_scroll = sc
        right.pack_start(sc, True, True, 0)
        body.pack_start(right, True, True, 0)
        self.show_all()
        at = next((i for i, r in enumerate(releases) if r.tag == select_tag), 0)
        self.list.select_row(self.list.get_row_at_index(at))

    def _show(self, _lb, row):
        if row is None:
            return
        r = row.rel
        self.current = r
        self.r_title.set_text(r.tag)
        try:
            self.notes.set_markup(Raw(md_to_markup(r.notes)) or "<i>No notes for this version.</i>")
        except Exception:
            self.notes.set_text(Raw(r.notes or "") or "No notes for this version.")
        self.notes_scroll.get_vadjustment().set_value(0)
        newest = r is self.releases[0]
        st = self.state(r.tag)
        if r.tag == self.have or st:
            self.r_btn.set_label("✓ Installed")
            self.r_btn.set_sensitive(False)
        else:
            self.r_btn.set_label("Install as Latest" if newest else "Install this version")
            self.r_btn.set_sensitive(True)
        self.r_hint.set_text("Games set to “Latest” get it." if newest else
                             f"Shows up as “{r.tag}” in your launchers - pick it for one game in its settings.")

    def _install(self, *_):
        self.install(self.current)
        self.r_btn.set_label("Waiting in line…")
        self.r_btn.set_sensitive(False)
