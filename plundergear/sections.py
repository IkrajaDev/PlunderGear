# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The sidebar (user 11-30): plain names, two groups, each item one question. An item is a Section: its own
title and tabs; a tab shows a part of one of the working pages (Dry dock, Rigging, Gun deck, Holds, Cargo,
Deck), so one page's parts can sit under different items. Old (page, tab) jumps are sent to the new place."""

from typing import Dict, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402
from plundergear import reflow  # noqa: E402
from plundergear.i18n import tr as i18n_tr  # noqa: E402

# (key, title, subtitle, icon, [(tab key, tab title, page, page tab)])  - or ("group", title)
SIDEBAR = [
    ("deck", "Deck", "Your system at a glance", "computer-symbolic", [("deck", "", "deck", None)]),
    ("group", "MAINTENANCE"),
    ("updates", "Updates", "Updates, news and firmware", "system-software-update-symbolic",
     [("updates", "Updates", "drydock", "updates"), ("news", "Arch news", "drydock", "news"),
      ("history", "History", "drydock", "history"), ("firmware", "Firmware", "drydock", "firmware"), ("mirrors", "Mirrors", "drydock", "mirrors")]),
    ("snapshots", "Snapshots", "Undo a bad change", "document-revert-symbolic",
     [("snapshots", "", "drydock", "snapshots")]),
    ("fixit", "Fix it", "Problems and fixes", "tools-symbolic",
     [("firstaid", "First aid", "rigging", "firstaid"), ("services", "Services", "drydock", "services"),
      ("configs", "Settings files", "drydock", "configs"),
      ("messages", "System messages", "drydock", "messages")]),
    ("clean", "Clean-up", "Free up space", "edit-clear-all-symbolic",
     [("clean", "", "drydock", "clean")]),
    ("group", "SETUP"),
    ("programs", "Programs", "Install programs", "folder-download-symbolic",
     [("programs", "", "cargo", None)]),
    ("gaming", "Gaming", "Drivers, launchers, Proton", "applications-games-symbolic",
     [("checkup", "Check-up", "gundeck", "checkup"), ("launchers", "Launchers", "gundeck", "launchers"),
      ("tools", "Tools", "gundeck", "tools"), ("proton", "Proton", "gundeck", "proton")]),
    ("desktop", "Desktop", "Panel, widgets, shortcuts, mic", "user-desktop-symbolic",
     [("panel", "Panel", "rigging", "panel"), ("widgets", "Widgets", "rigging", "widgets"),
      ("shortcuts", "Shortcuts", "rigging", "shortcuts"),
      ("microphone", "Microphone", "rigging", "microphone"), ("look", "PlunderOS", "rigging", "look")]),
    ("system", "System", "Tweaks, kernels, backup", "configure-symbolic",
     [("tweaks", "Tweaks", "rigging", "tweaks"), ("kernels", "Kernels", "rigging", "kernels"),
      ("grub", "GRUB", "rigging", "grub"),
      ("commands", "Commands", "drydock", "commands"), ("reinstall", "Backup", "reinstall", "reinstall")]),
    ("drives", "Drives", "Health, fixes, partitions", "drive-multidisk-symbolic",
     [("overview", "Overview", "drivespg", "overview"), ("health", "Health", "drivespg", "health"),
      ("drives", "Partitions", "holds", None), ("tools", "Tools", "drivespg", "tools"),
      ("auto", "Settings", "drivespg", "auto")]),
    ("group", "PLUNDERGEAR"),
    ("settings", "Settings", "Language, text size, updates", "emblem-system-symbolic",
     [("general", "General", "prefs", "general"), ("system", "System", "prefs", "system"),
      ("about", "About", "prefs", "about")]),
]

def _kde_only():
    """Look (user 12-03) and Widgets (12-09: Plasma widgets) are KDE only: elsewhere the Desktop item has neither."""
    from plundergear import tray
    if tray.on_kde():
        return
    for i, s in enumerate(SIDEBAR):
        if s[0] == "desktop":
            SIDEBAR[i] = (s[0], s[1], "Panel, shortcuts, mic", s[3],
                          [t for t in s[4] if t[0] not in ("look", "widgets")])


_kde_only()
ITEMS = [s for s in SIDEBAR if s[0] != "group"]
BY_KEY = {s[0]: s for s in ITEMS}

# the old pages' names and tabs (Deck cards, First aid links, the tray button ...) -> (section, tab)
_OLD_PAGE = {"deck": "deck", "cargo": "programs", "holds": "drives", "gundeck": "gaming"}
_OLD_TAB = {("drydock", "health"): ("fixit", "services"), ("drydock", None): ("updates", "updates"),
            ("drydock", "drivehealth"): ("drives", "health")}


def place(page: str, tab: Optional[str] = None) -> Tuple[str, Optional[str]]:
    """Where an old (page, tab) is now: (section key, its tab key)."""
    if page in BY_KEY:
        return page, tab
    if (page, tab) in _OLD_TAB:
        return _OLD_TAB[(page, tab)]
    if tab:
        for key, _t, _s, _i, tabs in ITEMS:
            for tkey, _tt, pg, ptab in tabs:
                if pg == page and ptab == tab:
                    return key, tkey
    if page in _OLD_PAGE:
        key = _OLD_PAGE[page]
        # no tab named: the tab that shows that page (Holds -> Drives, not the Health tab seen last)
        return key, tab or next((tk for tk, _tt, pg, _p in BY_KEY[key][4] if pg == page), None)
    for key, _t, _s, _i, tabs in ITEMS:          # a page's first section
        if any(pg == page for _k, _tt, pg, _p in tabs):
            return key, None
    return "deck", None


class Section:
    """One sidebar item: shows its tab's page part, with the item's title and its own tab chips."""

    def __init__(self, win, key: str):
        _k, self.title, self.sub, self.icon, self.tabs = BY_KEY[key]
        self.win, self.key = win, key
        self.tab = self.tabs[0][0]
        self.slot = ""                           # the window's place its shown page sits in (one per page)
        self.chips = reflow.Wrap(8)                 # a narrow window: the tabs go on two lines
        self.chip: Dict[str, Gtk.Button] = {}
        self.counts: Dict[str, int] = {}
        if len(self.tabs) > 1:
            for tkey, ttitle, _pg, _pt in self.tabs:
                b = Gtk.Button(label=ttitle)
                b.get_style_context().add_class("chip")
                b.get_style_context().add_class("tab-chip")
                b.connect("clicked", lambda _b, k=tkey: self.win.goto(self.key, k))
                self.chips.add_item(b)
                self.chip[tkey] = b
        self.chips.show_all()

    def spec(self, tab: Optional[str]):
        return next((t for t in self.tabs if t[0] == tab), None) or next(t for t in self.tabs if t[0] == self.tab)

    @property
    def widget(self) -> Gtk.Widget:
        """The place in the window the section's shown page sits in."""
        return self.win.page_slot_widget(self.slot)

    def page_of(self, tab: Optional[str] = None):
        return getattr(self.win, self.spec(tab)[2], None)

    def show(self, tab: Optional[str] = None):
        tkey, _tt, pname, ptab = self.spec(tab)
        self.tab = tkey
        page = getattr(self.win, pname, None)
        w = getattr(page, "widget", None)
        # each page has ONE place in the window, whichever section shows it: the five sections on Dry dock's
        # page (Updates, Snapshots, Fix it, Clean-up, Drives > Health) moved it from one to the other, and
        # taking it out un-realised all of it (Drives > Health stood still 1.4 s in a cold VM, 12-09)
        self.slot = self.win.page_slot("page:" + pname, w) if w is not None else \
            self.win.page_slot("blocked:" + self.key, self.win.blocked_page(self.key))
        if hasattr(page, "title_lbl"):
            page.title_lbl.set_text(self.title)
            page.sub_lbl.set_text(self.sub)
        row = getattr(page, "tabs_row", None)
        if row is not None:
            for c in row.get_children():
                if c is not self.chips:
                    row.remove(c)               # the page's own chips: the section's take their place
            if self.chips.get_parent() is not row:
                if self.chips.get_parent() is not None:
                    self.chips.get_parent().remove(self.chips)
                row.pack_start(self.chips, False, False, 0)
            row.set_no_show_all(False)
            row.set_visible(len(self.tabs) > 1)
            row.show_all() if len(self.tabs) > 1 else None
        if ptab and hasattr(page, "_section_show_tab"):
            page._section_show_tab(ptab)
        self.mark()

    def mark(self):
        if "grub" in self.chip:                  # System > GRUB: only with GRUB (user 12-16)
            from plundergear import look
            on = look.grub_here()
            self.chip["grub"].set_sensitive(on)
            self.chip["grub"].set_tooltip_text(None if on else i18n_tr("This computer doesn't start with GRUB"))
        for k, b in self.chip.items():
            ctx = b.get_style_context()
            (ctx.add_class if k == self.tab else ctx.remove_class)("chip-on")
            n = self.counts.get(k, 0)
            title = next(t[1] for t in self.tabs if t[0] == k)
            b.set_label(f"{title} · {n}" if n else title)
            (ctx.add_class if n else ctx.remove_class)("chip-update")

    def total(self) -> int:
        return sum(self.counts.values())


def make_sidebar_rows(listbox: Gtk.ListBox, label) -> Dict[str, Tuple[Gtk.ListBoxRow, Gtk.Label]]:
    """The sidebar's rows: group titles (not clickable) and the items, each with a count badge."""
    rows = {}
    for s in SIDEBAR:
        row = Gtk.ListBoxRow()
        if s[0] == "group":
            row.set_selectable(False)
            row.set_activatable(False)
            row.get_style_context().add_class("side-group-row")     # no hover tint: it isn't clickable (user 12-04)
            row.add(label(s[1], "side-group"))
            row.page_key = None
            listbox.add(row)
            continue
        key, title, sub, icon, _tabs = s
        row.page_key = key
        box = Gtk.Box(spacing=12)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
        img.set_pixel_size(22)
        box.pack_start(img, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        # both wrap (user 12-10: big text / scale - readable, and the menu never wider than its 270 px)
        for text, css in ((title, "side-title"), (sub, "side-sub")):
            lb = label(text, css)
            lb.set_line_wrap(True)
            lb.set_max_width_chars(22)
            texts.pack_start(lb, False, False, 0)
        box.pack_start(texts, True, True, 0)
        count = label("", "side-count")
        count.set_valign(Gtk.Align.CENTER)
        count.set_no_show_all(True)
        box.pack_end(count, False, False, 0)
        row.add(box)
        listbox.add(row)
        rows[key] = (row, count)
    return rows
