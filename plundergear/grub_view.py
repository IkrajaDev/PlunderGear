# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""System > GRUB (user 12-16): the start-up menu as GRUB shows it - hide what isn't needed (and bring it back),
change the order, and how long it waits before it starts the first one on its own (or never).

Changes are collected here first; Save makes the new menu with one password (grub.py -> grub_root.py), and
"Back to the original menu" puts GRUB's own menu and countdown back."""

import threading
from typing import List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from plundergear import grub  # noqa: E402
from plundergear import i18n  # noqa: E402
from plundergear.i18n import tr  # noqa: E402


def _label(text, css="", wrap=False, xalign=0.0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap or "hero-title" in css.split():
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lbl


def _card(*classes, vertical=True, spacing=12) -> Gtk.Box:
    from plundergear import reflow
    return reflow.card_box(classes, vertical, spacing)


def _button(text, css="chip", cb=None, sensitive=True, icon=None, tip="") -> Gtk.Button:
    b = Gtk.Button()
    if icon and not text:
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        img.set_pixel_size(16)
        b.add(img)
    elif icon:
        box = Gtk.Box(spacing=8)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        img.set_pixel_size(18)
        box.pack_start(img, False, False, 0)
        box.pack_start(Gtk.Label(label=text), False, False, 0)
        b.add(box)
    else:
        b.set_label(text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_sensitive(sensitive)
    b.set_valign(Gtk.Align.CENTER)
    if tip:
        b.set_tooltip_text(tip)
    if cb:
        b.connect("clicked", lambda _b: cb())
    return b


def _tag(text, css=""):
    t = _label(text, "src-tag " + css)
    t.set_valign(Gtk.Align.CENTER)
    t.set_halign(Gtk.Align.START)
    return t


class GrubView(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.busy = ""                      # what is being done now ("" = nothing)
        self.note = ("", "")                # (text, css) under the buttons after a step
        self.win_note = ("", "")            # what Add Windows found, right under its button
        self._windows_step = False
        self.menu: Optional[dict] = grub.saved_menu()
        self.cd = grub.countdown()
        self._take()
        self.build()

    # ------------------------------------------------------------ the state
    def _take(self):
        """The shown menu and countdown as they are on the computer: the starting point of the changes."""
        m = self.menu or {"items": [], "hidden": []}
        self.items: List[dict] = [dict(i) for i in m.get("items") or []]
        self.hidden: List[dict] = [dict(h) for h in m.get("hidden") or []]
        self.names = {i["key"]: i["name"] for i in self.items + self.hidden if i.get("name")}
        self.timeout = self.cd["timeout"]
        self.flat = self.cd.get("flat", False)
        self.last_secs = self.timeout if self.timeout > 0 else 5
        self.start = self._now()

    def _now(self):
        return ([i["key"] for i in self.items], sorted(h["key"] for h in self.hidden), self.timeout, self.flat,
                sorted(self.names.items()))

    def changed(self) -> bool:
        return self._now() != self.start

    # ------------------------------------------------------------ building
    def _clear(self):
        for c in self.get_children():
            self.remove(c)

    def build(self):
        self._clear()
        self.pack_start(self._hero(), False, False, 0)
        self.pack_start(self._countdown_card(), False, False, 0)
        self.pack_start(self._menu_card(), False, False, 0)
        self.pack_start(self._footer(), False, False, 0)
        self.show_all()

    def _hero(self):
        c = _card("hero", vertical=False, spacing=16)
        img = Gtk.Image.new_from_icon_name("system-reboot-symbolic", Gtk.IconSize.DIALOG)
        img.set_pixel_size(40)
        img.set_valign(Gtk.Align.CENTER)
        c.pack_start(img, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tb.pack_start(_label("GRUB start-up menu", "hero-title"), False, False, 0)
        tb.pack_start(_label("The list you pick a system from when the computer starts. Hide what you don't need, "
                             "put it in your order, give it your own name - all of it can be put back.",
                             "card-note", wrap=True),
                      False, False, 0)
        c.pack_start(tb, True, True, 0)
        return c

    def _countdown_line(self) -> str:
        if self.timeout < 0:
            return "Waits until you pick one - never starts on its own."
        if self.timeout == 0:
            return "Starts the first one at once - the menu isn't shown."
        if self.cd["style"] != "menu" and self.timeout == self.cd["timeout"]:
            return f"The menu is hidden: it starts the first one after {self.timeout} s (press Esc to see it)."
        return f"Starts the first one on its own after {self.timeout} seconds."

    def _countdown_card(self):
        c = _card()
        c.pack_start(_label("COUNTDOWN", "card-title"), False, False, 0)
        c.pack_start(_label(self._countdown_line(), "card-value", wrap=True), False, False, 0)
        row = Gtk.Box(spacing=12)
        sw = Gtk.Switch()
        sw.set_active(self.timeout >= 0)
        sw.set_valign(Gtk.Align.CENTER)
        sw.set_sensitive(not self.busy)
        sw.connect("notify::active", lambda s, _p: self._count_on(s.get_active()))
        row.pack_start(sw, False, False, 0)
        row.pack_start(_label("Start on its own", "rig-field"), False, False, 0)
        if self.timeout >= 0:
            adj = Gtk.Adjustment(value=self.timeout, lower=0, upper=600, step_increment=1, page_increment=5)
            spin = Gtk.SpinButton(adjustment=adj, climb_rate=1, digits=0)
            spin.set_numeric(True)
            spin.set_valign(Gtk.Align.CENTER)
            spin.set_sensitive(not self.busy)
            spin.connect("value-changed", lambda s: self._secs(int(s.get_value())))
            row.pack_start(spin, False, False, 6)
            row.pack_start(_label("seconds", "card-note"), False, False, 0)
        c.pack_start(row, False, False, 0)
        c.pack_start(_label("Off: the menu stays until you pick a system - nothing starts while you are away.",
                            "card-note", wrap=True), False, False, 0)
        return c

    def _menu_card(self):
        c = _card()
        top = Gtk.Box(spacing=10)
        top.pack_start(_label("THE MENU", "card-title"), False, False, 0)
        c.pack_start(top, False, False, 0)
        if self.menu is None:
            c.pack_start(_label("GRUB keeps its menu where only the administrator may read it. One password, and "
                                "PlunderGear shows it here.", "card-note", wrap=True), False, False, 0)
            b = _button("Show my menu", "accent", icon="view-list-symbolic", cb=self._read, sensitive=not self.busy)
            bb = Gtk.Box(spacing=10)
            bb.pack_start(b, False, False, 0)
            bb.pack_start(self._windows_button(), False, False, 0)
            c.pack_start(bb, False, False, 0)
            if self.win_note[0]:
                c.pack_start(_label(self.win_note[0], self.win_note[1], wrap=True), False, False, 0)
            return c
        top.pack_end(_button("Read again", "chip", cb=self._read, sensitive=not self.busy,
                             tip=tr("Reads the menu GRUB has now (after an update made it again)")), False, False, 0)
        top.pack_end(self._windows_button(), False, False, 0)
        if self.win_note[0]:
            c.pack_start(_label(self.win_note[0], self.win_note[1], wrap=True), False, False, 0)
        c.pack_start(_label("Top to bottom, as GRUB shows it. Drag a row to move it.", "card-note"), False, False, 0)
        if any(it.get("children") for it in self.items) or self.flat or self.cd.get("flat"):
            fr = Gtk.Box(spacing=12)
            fsw = Gtk.Switch()
            fsw.set_active(self.flat)
            fsw.set_valign(Gtk.Align.CENTER)
            fsw.set_sensitive(not self.busy)
            fsw.connect("notify::active", lambda w, _p: self._set_flat(w.get_active()))
            fr.pack_start(fsw, False, False, 0)
            ft = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            ft.pack_start(_label("Every kernel straight in the menu", "rig-field"), False, False, 0)
            ft.pack_start(_label("Otherwise GRUB puts the other kernels (LTS, fallback) under \"Advanced options\". "
                                 "Shown after Save.", "card-note", wrap=True), False, False, 0)
            fr.pack_start(ft, True, True, 0)
            c.pack_start(fr, False, False, 0)
        n = len(self.items)
        auto = self.cd["default"] == "0" and self.timeout != -1
        from plundergear.reorder_rows import ReorderRows
        rows = ReorderRows(self._reordered)
        can_move = not self.busy and n > 1
        for i, it in enumerate(self.items):
            rows.add_row(it["key"], self._row(i, it, n, auto), movable=can_move)
        c.pack_start(rows, False, False, 0)
        if self.hidden:
            c.pack_start(_label("HIDDEN", "card-title"), False, False, 4)
            for h in self.hidden:
                row = Gtk.Box(spacing=10)
                t = _label(i18n.Raw(self.names.get(h["key"]) or h.get("title") or h["key"]), "card-note")
                t.set_ellipsize(Pango.EllipsizeMode.END)
                row.pack_start(t, True, True, 0)
                row.pack_end(_button("Show again", "chip", cb=lambda k=h["key"]: self._unhide(k),
                                     sensitive=not self.busy), False, False, 0)
                c.pack_start(row, False, False, 0)
        if self.cd["default"] not in ("0", "") and self.cd["default"] is not None:
            c.pack_start(_label("GRUB is set to start the one you picked last (or a set one), not the first one.",
                                "card-note", wrap=True), False, False, 0)
        return c

    def _windows_button(self) -> Gtk.Button:
        return _button("Add Windows", "chip", cb=self._add_windows, sensitive=not self.busy,
                       tip=tr("Looks for Windows on this computer and puts it in the menu"))

    def _row(self, i: int, it: dict, n: int, auto: bool) -> Gtk.Widget:
        """One menu entry: dragged by anywhere on it (user 12-16: drag and drop, not arrows)."""
        ev = Gtk.EventBox()
        ev.set_visible_window(False)
        row = Gtk.Box(spacing=10)
        row.get_style_context().add_class("grub-row")
        ev.add(row)
        handle = _label("⠿", "grub-handle")
        handle.set_valign(Gtk.Align.CENTER)
        row.pack_start(handle, False, False, 0)
        num = _label(f"{i + 1}.", "card-note")
        num.set_valign(Gtk.Align.START)
        num.set_margin_top(3)
        num.set_size_request(22, -1)
        row.pack_start(num, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        line = Gtk.Box(spacing=8)
        name = self.names.get(it["key"])
        t = _label(i18n.Raw(name or it.get("title") or it["key"]), "card-value-sm")
        t.set_ellipsize(Pango.EllipsizeMode.END)
        line.pack_start(t, False, True, 0)
        kind = grub.kind_of(it)
        if kind:
            line.pack_start(_tag(kind), False, False, 0)
        if i == 0 and auto:
            line.pack_start(_tag("STARTS ON ITS OWN", "src-tag-on"), False, False, 0)
        tb.pack_start(line, False, False, 0)
        if name:                                             # renamed (user 12-16): GRUB's own name stays in sight
            own = _label(tr("GRUB's own name: {0}").format(it.get("title") or it["key"]), "card-note")
            own.set_ellipsize(Pango.EllipsizeMode.END)
            tb.pack_start(own, False, False, 0)
        for child in it.get("children") or []:               # what is inside, each one seen (user 12-16: the LTS)
            sub = _label(i18n.Raw("›  " + child), "card-note")
            sub.set_ellipsize(Pango.EllipsizeMode.END)          # never wider than the page
            tb.pack_start(sub, False, False, 0)
        row.pack_start(tb, True, True, 0)
        row.pack_end(_button("Hide", "chip", cb=lambda k=it["key"]: self._hide(k),
                             sensitive=not self.busy and n > 1,
                             tip="" if n > 1 else tr("The last one stays - GRUB needs something to start")),
                     False, False, 0)
        ren = _button("Rename", "chip", sensitive=not self.busy)
        ren.connect("clicked", lambda b, k=it["key"]: self._rename_pop(b, k))
        row.pack_end(ren, False, False, 0)
        return ev

    def _rename_pop(self, anchor: Gtk.Widget, key: str):
        """Your own name for an entry (user 12-16), and GRUB's own name back."""
        it = next((i for i in self.items if i["key"] == key), None)
        if it is None:
            return
        own = it.get("title") or key
        pop = Gtk.Popover.new(anchor)
        pop.set_position(Gtk.PositionType.BOTTOM)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(14)
        box.pack_start(_label("Name in the menu", "card-value-sm"), False, False, 0)
        entry = Gtk.Entry()
        entry.set_text(self.names.get(key) or own)
        entry.set_max_length(200)
        entry.set_width_chars(34)
        box.pack_start(entry, False, False, 0)
        note = _label(tr("GRUB's own name: {0}").format(own), "card-note")
        note.set_ellipsize(Pango.EllipsizeMode.END)
        note.set_max_width_chars(44)
        box.pack_start(note, False, False, 0)
        bar = Gtk.Box(spacing=8)

        def done(name: Optional[str]):
            pop.popdown()
            self._set_name(key, name)
        ok = _button("Rename", "accent", cb=lambda: done(entry.get_text()))
        entry.connect("activate", lambda _e: done(entry.get_text()))
        entry.connect("changed", lambda e: ok.set_sensitive(bool(e.get_text().strip())))
        bar.pack_end(ok, False, False, 0)
        if self.names.get(key):
            bar.pack_start(_button("Back to GRUB's own name", "chip", cb=lambda: done(None)), False, False, 0)
        box.pack_start(bar, False, False, 0)
        pop.add(box)
        box.show_all()
        pop.popup()
        entry.grab_focus()

    def _set_name(self, key: str, name: Optional[str]):
        it = next((i for i in self.items + self.hidden if i["key"] == key), None)
        if it is None:
            return
        name = "".join(ch for ch in (name or "") if ch.isprintable()).strip()[:200]
        if not name or name == it.get("title"):
            self.names.pop(key, None)
        else:
            self.names[key] = name
        self._later()

    def _reordered(self, order: List[str]):
        """A row was dragged to another place (reorder_rows.py): the menu follows."""
        by_key = {i["key"]: i for i in self.items}
        new = [by_key[k] for k in order if k in by_key]
        if [i["key"] for i in new] != [i["key"] for i in self.items] and len(new) == len(self.items):
            self.items = new
            self._later()

    def _footer(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        bar = Gtk.Box(spacing=10)
        bar.get_style_context().add_class("snap-selbar")
        if self.busy:
            spin = Gtk.Spinner()
            spin.start()
            bar.pack_start(spin, False, False, 0)
            bar.pack_start(_label(self.busy, "card-value-sm", wrap=True), False, False, 0)
        else:
            ch = self.changed()
            bar.pack_start(_label("Not saved yet - GRUB shows it from the next start." if ch else
                                  "This is how the computer starts now.", "card-value-sm", wrap=True), True, True, 4)
            if ((self.menu or {}).get("ours") or grub.windows_added() or self.cd["timeout"] != self._original_secs()
                    or self.cd.get("flat", False) != self._original_flat()):
                bar.pack_start(_button("Back to the original menu", "chip", cb=self._restore,
                                       tip=tr("GRUB's own menu and countdown, as they were before PlunderGear")),
                               False, False, 0)
            bar.pack_end(_button("Save", "accent" if ch else "chip", cb=self._save, sensitive=ch), False, False, 0)
            bar.pack_end(_button("Undo", "chip", cb=self._undo, sensitive=ch), False, False, 0)
        box.pack_start(bar, False, False, 0)
        text, css = self.note
        if text:
            box.pack_start(_label(text, css or "card-note", wrap=True), False, False, 0)
        return box

    def _original_secs(self) -> int:
        """The countdown before PlunderGear changed it (kept by the root side); the current one when unknown."""
        import json
        try:
            with open("/var/lib/plundergear/grub/timeout-original.json") as f:
                v = json.load(f).get("GRUB_TIMEOUT")
            return int(v) if v not in (None, "") else self.cd["timeout"]
        except (OSError, ValueError, TypeError):
            return self.cd["timeout"]

    def _original_flat(self) -> bool:
        """Every kernel in the main menu before PlunderGear changed it; the current setting when unknown."""
        import json
        try:
            with open("/var/lib/plundergear/grub/timeout-original.json") as f:
                orig = json.load(f)
        except (OSError, ValueError):
            return self.cd.get("flat", False)
        if "GRUB_DISABLE_SUBMENU" not in orig:
            return self.cd.get("flat", False)
        return (orig["GRUB_DISABLE_SUBMENU"] or "").lower() in ("y", "yes", "true")

    # ------------------------------------------------------------ changes (kept here until Save)
    def _later(self):
        self.note = ("", "")
        self.win_note = ("", "")
        GLib.idle_add(lambda: (self.build(), False)[1])     # never inside the clicked button's own signal

    def _count_on(self, on: bool):
        if on == (self.timeout >= 0):
            return
        if on:
            self.timeout = self.last_secs
        else:
            self.last_secs = self.timeout if self.timeout > 0 else self.last_secs
            self.timeout = -1
        self._later()

    def _secs(self, n: int):
        self.timeout = n
        if n > 0:
            self.last_secs = n
        GLib.timeout_add(400, self._secs_settled, n)

    def _secs_settled(self, n):
        if self.timeout == n:                                # the spin button stopped: the lines follow
            self._later()
        return False

    def _set_flat(self, on: bool):
        if on != self.flat:
            self.flat = on
            self._later()

    def _hide(self, key: str):
        if len(self.items) <= 1:
            return
        it = next(i for i in self.items if i["key"] == key)
        self.items.remove(it)
        self.hidden.append(it)
        self._later()

    def _unhide(self, key: str):
        it = next(h for h in self.hidden if h["key"] == key)
        self.hidden.remove(it)
        # back where GRUB itself had it (user 12-16): right after the one that came before it there
        nat = it.get("nat")
        if nat is None:
            self.items.append(it)
        else:
            before = [x for x, i in enumerate(self.items) if i.get("nat") is not None and i["nat"] < nat]
            self.items.insert(max(before, key=lambda x: self.items[x]["nat"]) + 1 if before else 0, it)
        self._later()

    def _undo(self):
        self._take()
        self._later()

    # ------------------------------------------------------------ root steps
    def _root(self, busy: str, plan: dict, done_text: str):
        self.busy = busy
        self.note = ("", "")
        self.build()

        def work():
            why, menu = grub.run_root(plan)
            GLib.idle_add(self._root_done, why, menu, done_text)
        threading.Thread(target=work, daemon=True).start()

    def _root_done(self, why: str, menu: Optional[dict], done_text: str):
        self.busy = ""
        info = (menu or {}).pop("info", "")
        if menu is not None:
            self.menu = menu
        self.cd = grub.countdown()
        if not why or menu is not None:
            self._take()
        self.build()
        self.note = (tr(why), "bad") if why else (tr(info), "card-value-sm") if info else (tr(done_text), "ok-text")
        if self._windows_step:                               # Add Windows: its answer next to its button
            self._windows_step = False
            self.win_note, self.note = self.note, ("", "")
        self.build()
        return False

    def _add_windows(self):
        """Windows in the menu with one button (user 12-16): found on the EFI partitions, or told it isn't there."""
        if any(grub.kind_of(i) == "WINDOWS" for i in self.items):
            self.win_note = (tr("Windows is already in the menu."), "card-value-sm")
            GLib.idle_add(lambda: (self.build(), False)[1])
            return
        gone = next((h for h in self.hidden if grub.kind_of(h) == "WINDOWS"), None)
        if gone is not None:
            self._unhide(gone["key"])
            GLib.idle_add(lambda: (setattr(self, "win_note", (tr("Windows is back in the list - press Save."),
                                                              "card-value-sm")), self.build(), False)[2])
            return
        if self.changed():                                   # the root step reads the menu again: nothing lost
            self.win_note = (tr("Save or undo your changes first."), "card-value-sm")
            GLib.idle_add(lambda: (self.build(), False)[1])
            return
        self._windows_step = True
        self.win_note = (tr("Looking for Windows…"), "card-note")
        self._root("Looking for Windows…", {"mode": "windows"},
                   "Windows added - you'll see it in the menu from the next start.")

    def _read(self):
        self._root("Reading the menu…", {"mode": "read"}, "")

    def _save(self):
        order = [i["key"] for i in self.items]
        hidden = [{"key": h["key"], "title": h.get("title", ""), "script": h.get("script", "")} for h in self.hidden]
        now = self._now()
        menu_changed = now[:2] != self.start[:2] or now[4] != self.start[4]
        if not menu_changed and not (self.menu or {}).get("ours"):
            order = []                                       # GRUB's own menu stays GRUB's own: no menu script
        plan = {"mode": "apply", "order": order, "hidden": hidden,
                "names": dict(self.names),
                "timeout": self.timeout if self.timeout != self.cd["timeout"] else None,
                "flat": self.flat if self.flat != self.cd.get("flat", False) else None}
        self._root("Making the new menu and checking it…", plan,
                   "Saved - GRUB shows this menu from the next start.")

    def _restore(self):
        self._root("Putting GRUB's own menu back…", {"mode": "restore"},
                   "GRUB's own menu and countdown are back.")
