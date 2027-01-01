# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Gun deck: everything games need - a check-up with fixes, launchers, tools, Proton.

The standalone version of PlunderHub's Shipwright (users may not run PlunderHub). Programs
are Cargo picks, so installing, removing and the progress bar are Cargo's; the fixes are
jobs in the same queue, under the same password."""

import os
import threading
from typing import Callable, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

from pathlib import Path  # noqa: E402

from plundergear.attempt import attempt
from plundergear import catalog, gaming, i18n, source_logos  # noqa: E402
from plundergear.reflow import Flex  # noqa: E402
from plundergear import cargo_index  # noqa: E402
from plundergear.cargo_index import Entry, SourceRef  # noqa: E402
from plundergear.cargo_page import CargoPage, _badge, entry_icon, find_launcher, source_label  # noqa: E402
from plundergear.i18n import tr  # noqa: E402
from plundergear.installer import Job  # noqa: E402

TABS = [("checkup", "Check-up"), ("launchers", "Launchers"), ("tools", "Tools"), ("proton", "Proton")]
STATUS_ICON = {gaming.OK: "emblem-ok-symbolic", gaming.WARN: "dialog-warning-symbolic",
               gaming.INFO: "dialog-information-symbolic"}


def _label(text, css="", wrap=False, xalign=0.0, lines=0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap or "hero-title" in css.split():       # a big title folds too: big letters, a narrow window (user 12-14)
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if lines:
            lbl.set_lines(lines)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
    return lbl


class GunDeckPage:
    def __init__(self, cargo: CargoPage, open_in_cargo: Callable[[Entry], None]):
        self.goto = lambda page, tab=None: None        # the app sets its own (Tools' microphone card)
        self.cargo = cargo
        self.open_in_cargo = open_in_cargo
        self.checks: List[gaming.Check] = []
        self.tab = "checkup"

        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.widget.set_overlay_scrolling(False)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for side in ("top", "bottom", "start", "end"):
            getattr(outer, f"set_margin_{side}")(28 if side in ("top", "bottom") else 32)
        self.widget.add(outer)

        self.title_lbl = _label("Gun deck", "page-title")
        self.sub_lbl = _label("Drivers, launchers, game tools and Proton", "page-sub")
        outer.pack_start(self.title_lbl, False, False, 0)
        outer.pack_start(self.sub_lbl, False, False, 0)
        tabs = Gtk.Box(spacing=8)
        self.tabs_row = tabs
        self.tab_buttons: Dict[str, Gtk.Button] = {}
        for key, title in TABS:
            b = Gtk.Button(label=title)
            b.get_style_context().add_class("chip")
            b.get_style_context().add_class("tab-chip")
            b.connect("clicked", lambda _b, k=key: self.show_tab(k))
            tabs.pack_start(b, False, False, 0)
            self.tab_buttons[key] = b
        outer.pack_start(tabs, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        outer.pack_start(self.body, False, False, 0)

        cargo.listeners.append(self._changed)
        cargo.system_hooks.append(self._system_changed)
        self._stale = False
        self.widget.connect("map", self._on_map)
        self.run_checks()

    # ------------------------------------------------------------ tabs
    def _on_map(self, *_a):
        if self._stale:
            adj = self.widget.get_vadjustment().get_value()
            self.show_tab(self.tab)
            self.widget.get_vadjustment().set_value(adj)

    def show_tab(self, key: str):
        self._stale = False
        self.tab = key
        for k, b in self.tab_buttons.items():
            ctx = b.get_style_context()
            (ctx.add_class if k == key else ctx.remove_class)("chip-on")
        for c in self.body.get_children():
            self.body.remove(c)
        if key == "checkup":
            self._build_checkup()
        elif not self.cargo.index:
            sp = Gtk.Box(spacing=10)
            spin = Gtk.Spinner()
            spin.start()
            sp.pack_start(spin, False, False, 0)
            sp.pack_start(_label("Reading the program lists…", "page-sub"), False, False, 0)
            self.body.pack_start(sp, False, False, 0)
        elif key == "launchers":
            self._build_launchers()
        elif key == "tools":
            self._build_tools()
        else:
            self._build_proton()
        self.body.show_all()
        self.widget.get_vadjustment().set_value(0)
        if os.environ.get("PLUNDERGEAR_GD_SCROLL"):     # dev aid: scroll down to <px> once it's laid out
            px = float(os.environ["PLUNDERGEAR_GD_SCROLL"])
            GLib.timeout_add(400, lambda: self.widget.get_vadjustment().set_value(px) and False)

    def _changed(self):
        """Cargo's index loaded, or a job started / finished: redraw what is shown."""
        inst = self.cargo.installer
        if getattr(self, "proton", None) is not None and inst.current is None and not inst.waiting() \
                and getattr(self, "_proton_seen_busy", False):
            self.proton = None                # a Proton job ended: look again
        self._proton_seen_busy = inst.current is not None and inst.current.action in ("proton", "proton-remove")
        fixing = inst.current is not None and inst.current.action in ("fix", "layers", "layers-remove")
        if getattr(self, "_fix_seen_busy", False) and not fixing:
            self.run_checks()                 # a fix ended: check again
            self.layers = None                # ... and the Flatpak layers
        self._fix_seen_busy = fixing
        if not self.widget.get_mapped():
            self._stale = True                # built when shown (see Dry dock's _redraw)
            return
        adj = self.widget.get_vadjustment().get_value()
        self.show_tab(self.tab)
        self.widget.get_vadjustment().set_value(adj)

    def _system_changed(self, kinds):
        """PlunderHub (or anything else) installed / removed something: the check-up, the Flatpak layers and
        the Proton list are looked at again (cargo then redraws the tab through _changed)."""
        if kinds & {"packages", "flatpak"}:
            self.run_checks()
            self.layers = None
        if kinds & {"proton", "flatpak"}:
            self.proton = None

    # ------------------------------------------------------------ check-up
    def run_checks(self):
        if getattr(self, "_checking", False):
            return
        self._checking = True
        if self.checks and self.tab == "checkup":        # "Check again" says that it is at it
            self._changed()

        def work():
            res = attempt([], gaming.run_checks)
            GLib.idle_add(self._checks_ready, res)
        threading.Thread(target=work, daemon=True).start()

    def _checks_ready(self, res):
        self._checking = False
        self.checks = res
        todo = sum(1 for c in res if c.status == gaming.WARN)
        self.tab_buttons["checkup"].set_label(f"Check-up · {todo}" if todo else "Check-up")
        ctx = self.tab_buttons["checkup"].get_style_context()
        (ctx.add_class if todo else ctx.remove_class)("chip-update")
        if self.tab == "checkup":
            self._changed()
        if os.environ.get("PLUNDERGEAR_FIXALL"):      # dev aid: press Fix all
            todo = [c for c in res if c.status == gaming.WARN and c.fix]
            if todo:
                GLib.timeout_add(1500, lambda: self._fix(todo) and False)
            os.environ.pop("PLUNDERGEAR_FIXALL")
        return False

    def _fix_running(self) -> bool:
        jobs = self.cargo.installer.waiting() + ([self.cargo.installer.current] if self.cargo.installer.current else [])
        return any(j.action == "fix" for j in jobs)

    def _build_checkup(self):
        if not self.checks:
            self.body.pack_start(_label("Checking your system…" if self._checking else "It did not work", "page-sub"),
                                 False, False, 0)
            if not self._checking:
                b = Gtk.Button(label="Check again")
                b.get_style_context().add_class("chip")
                b.set_halign(Gtk.Align.START)
                b.connect("clicked", lambda *_: self.run_checks())
                self.body.pack_start(b, False, False, 0)
            return
        todo = [c for c in self.checks if c.status == gaming.WARN and c.fix]
        from plundergear import reflow
        hero = reflow.card_box(("hero", "warn-hero" if todo else ""), False, 16)   # big text: buttons go under
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        if todo:
            texts.pack_start(_label(f"{len(todo)} thing{'s' if len(todo) > 1 else ''} to fix", "hero-title", wrap=True),
                             False, False, 0)
            texts.pack_start(_label("One click fixes them all, with one password.", "card-note", wrap=True),
                             False, False, 0)
        else:
            texts.pack_start(_label("Ready for battle", "hero-title", wrap=True), False, False, 0)
            texts.pack_start(_label("Everything games need is here.", "card-note",
                                    wrap=True), False, False, 0)
            from plundergear.calm_art import Scene
            boat = Scene("boat", 64)
            boat.set_halign(Gtk.Align.START)           # folded (big text): over the text's left edge
            hero.pack_start(boat, False, False, 0)
        hero.pack_start(texts, True, True, 0)
        if todo:
            b = Gtk.Button(label="Fixing…" if self._fix_running() else "Fix all")
            b.get_style_context().add_class("accent")
            b.set_valign(Gtk.Align.CENTER)
            b.set_sensitive(not self._fix_running())
            b.connect("clicked", lambda *_: self._fix(todo))
            hero.pack_end(b, False, False, 0)
        again = Gtk.Button(label="Checking…" if self._checking else "Check again")
        again.set_sensitive(not self._checking)
        again.get_style_context().add_class("chip")
        again.set_valign(Gtk.Align.CENTER)
        again.connect("clicked", lambda *_: (self.run_checks()))
        hero.pack_end(again, False, False, 0)
        self.body.pack_start(hero, False, False, 0)

        order = {gaming.WARN: 0, gaming.INFO: 1, gaming.OK: 2}
        for c in sorted(self.checks, key=lambda c: order[c.status]):
            row = Gtk.Box(spacing=14)
            row.get_style_context().add_class("card")
            row.get_style_context().add_class("check-row")
            img = Gtk.Image.new_from_icon_name(STATUS_ICON[c.status], Gtk.IconSize.LARGE_TOOLBAR)
            img.set_pixel_size(24)
            img.get_style_context().add_class(f"check-{c.status}")
            img.set_valign(Gtk.Align.CENTER)
            row.pack_start(img, False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(c.title, "card-value-sm", wrap=True), False, False, 0)
            t.pack_start(_label(c.text, "card-note", wrap=True), False, False, 0)
            row.pack_start(t, True, True, 0)
            if c.fix and c.status != gaming.OK:
                fb = Gtk.Button(label=c.fix_label)
                fb.get_style_context().add_class("accent" if c.status == gaming.WARN else "chip")
                fb.set_valign(Gtk.Align.CENTER)
                fb.set_sensitive(not self._fix_running())
                fb.connect("clicked", lambda *_b, c=c: self._fix([c]))
                row.pack_end(fb, False, False, 0)
            self.body.pack_start(row, False, False, 0)

    def _fix_ask(self, checks: List[gaming.Check], f: gaming.Fix) -> bool:
        """What the fix does, before it starts (user 12-07)."""
        from plundergear import plan_dialog
        n = len(checks)
        icon, text, tiles = "", "", []
        if n == 1:
            icon, text = gaming.does(checks[0])
            title = f"{checks[0].title} - fix it?"
        else:
            title = f"Fix {n} things?"
            tiles = [plan_dialog.Tile(gaming.does(c)[0], c.title, gaming.does(c)[1]) for c in checks]
        notes = []
        if f.packages:
            notes.append(("download", tr("Installs:") + " " + ", ".join(f.packages)))
        if f.upgrade and (n > 1 or checks[0].id != "multilib"):
            notes.append(("refresh-cw", "The whole system is updated with it."))
        return plan_dialog.ask(self.widget.get_toplevel(), title, "Fix" if n == 1 else "Fix them", text=text,
                               icon=icon, tiles=tiles, notes=notes, exact=lambda: [("", gaming.exact_steps(f))])

    def _fix(self, checks: List[gaming.Check]):
        f = gaming.Fix()
        for c in checks:
            f.packages += [p for p in c.fix.packages if p not in f.packages]
            f.actions += [a for a in c.fix.actions if a not in f.actions]
            f.flatpak += [r for r in c.fix.flatpak if r not in f.flatpak]
            f.upgrade = f.upgrade or c.fix.upgrade
        # the 32-bit repo first: the lib32 packages of the other fixes come from it
        f.actions.sort(key=lambda a: a != "enable-multilib")
        if not self._fix_ask(checks, f):
            return
        name = checks[0].title if len(checks) == 1 else f"{len(checks)} things"
        e = Entry(key="fix:" + "+".join(c.id for c in checks), name=name, icon_name="applications-games")
        job = Job("fix", e, SourceRef("pacman", "fix"))
        job.fix = f
        self.cargo.installer.add(job)
        self._changed()

    # ------------------------------------------------------------ program cards
    def _entries(self, cat: str) -> List[Entry]:
        return self.cargo.index.picks_by_category().get(cat) or []

    def _actions(self, e: Entry) -> Gtk.Widget:
        box = Gtk.Box(spacing=8)
        job = self.cargo.installer.find(e)
        if job is not None:
            box.pack_start(_label("Waiting in line…" if job.state == "waiting" else
                                  ("Installing…" if job.action == "install" else "Removing…"), "app-state"),
                           False, False, 0)
            return box
        inst = e.installed
        if inst is not None:
            launcher = find_launcher(e)
            if launcher is not None:
                b = Gtk.Button(label="Open")
                b.get_style_context().add_class("accent")
                b.connect("clicked", lambda *_: self.cargo._open(launcher))
                box.pack_start(b, False, False, 0)
            upd = self.cargo._update_of(e)
            box.pack_start(_label("↑ Update ready" if upd else f"✓ Installed ({source_label(inst)})",
                                  "app-state update" if upd else "app-state ok"), False, False, 0)
        else:
            b = Gtk.Button(label="Install")
            b.get_style_context().add_class("accent")
            b.connect("clicked", lambda *_: self.cargo._request_install(e, self._chosen(e)))
            box.pack_start(b, False, False, 0)
        more = Gtk.Button(label="More…")
        more.get_style_context().add_class("chip")
        more.set_tooltip_text("Where it comes from, pictures, remove")
        more.connect("clicked", lambda *_: self.open_in_cargo(e))
        box.pack_end(more, False, False, 0)
        return box

    def _chosen(self, e: Entry) -> Optional[SourceRef]:
        picked = self.cargo._picked_source.get(e.key)
        return picked if picked in e.sources else e.best_source()

    def _sources(self, e: Entry) -> Gtk.Widget:
        """Where it comes from - a small button per source with its logo; the lit one is what
        Install uses (installed: only the one it came from)."""
        row = Gtk.Box(spacing=4)
        inst = e.installed
        if inst is not None or self.cargo.installer.find(e) is not None or len(e.sources) == 1:
            src = inst or self._chosen(e)
            row.pack_start(_badge(src.kind, inst is not None, source_label(src)), False, False, 0)
            return row
        chosen = self._chosen(e)
        seen = []
        for s in e.sources:
            if s.kind in seen:
                continue
            seen.append(s.kind)
            b = Gtk.Button()
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.get_style_context().add_class("src-pick")
            if s is chosen:
                b.get_style_context().add_class("src-pick-on")
            inner = Gtk.Box(spacing=5)
            pb = (source_logos.aur_pixbuf(18) if s.kind == "aur" else
                  (source_logos.owner_pixbuf(cargo_index.repo_owner(s.repo), 18) if s.repo else None) or
                  source_logos.arch_pixbuf(18) if s.kind == "pacman" else None)
            if pb is None and s.kind == "flatpak" and source_logos.path("flatpak"):
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(source_logos.path("flatpak"), 16, 16, True)
                except GLib.Error:
                    pb = None
            if pb is not None:
                inner.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
            shown = source_label(chosen if s.kind == "pacman" and chosen is not None and chosen.kind == "pacman"
                                 else s)
            inner.pack_start(_label(shown, "src-pick-text"), False, False, 0)
            b.add(inner)
            b.set_tooltip_text(f"Install from {shown}" +
                               ("  (recommended)" if s is e.best_source() else ""))
            b.connect("clicked", lambda _b, s=s: (self.cargo._pick_source(e.key, s), self._changed()))
            row.pack_start(b, False, False, 0)
        return row

    def _card(self, e: Entry, wide: bool = False) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("card")
        card.get_style_context().add_class("gd-card")
        if wide:
            card.get_style_context().add_class("hero")
        top = Gtk.Box(spacing=14)
        top.pack_start(entry_icon(e, 72 if wide else 48), False, False, 0)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        names.pack_start(_label(e.name, "hero-title" if wide else "app-name"), False, False, 0)
        names.pack_start(self._sources(e), False, False, 0)
        top.pack_start(names, True, True, 0)
        card.pack_start(top, False, False, 0)
        summary = _label(i18n.whole(e.summary), "card-note" if wide else "app-summary", wrap=True, lines=0 if wide else 2)
        if not wide:
            summary.set_max_width_chars(30)
            summary.set_size_request(-1, 34)
            summary.set_valign(Gtk.Align.START)
        card.pack_start(summary, False, False, 0)
        if e.pick and e.pick.note:
            card.pack_start(_label(e.pick.note, "card-note", wrap=True), False, False, 0)
        card.pack_start(self._actions(e), False, False, 0)
        return card

    def _grid(self, entries: List[Entry]) -> Gtk.Widget:
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_homogeneous(True)
        flow.set_min_children_per_line(1)
        flow.set_max_children_per_line(4)
        flow.set_column_spacing(12)
        flow.set_row_spacing(12)
        for e in entries:
            child = Gtk.FlowBoxChild()
            child.set_can_focus(False)
            child.add(self._card(e))
            flow.add(child)
        return flow

    # ------------------------------------------------------------ launchers
    def _build_launchers(self):
        launchers = self._entries("launchers")
        hub = next((e for e in launchers if e.pick and e.pick.id == "plunderhub"), None)
        if hub is not None:
            self.body.pack_start(self._hub_card(hub), False, False, 0)
        rest = [e for e in launchers if e is not hub]
        self.body.pack_start(_label("Game stores and launchers", "section-title"), False, False, 0)
        self.body.pack_start(self._grid(rest), False, False, 0)

    COVER = Path(__file__).resolve().parent / "assets" / "plunderhub-cover.png"

    def _hub_card(self, e: Entry) -> Gtk.Widget:
        """PlunderHub gets the big card: its cover picture, what it does, the buttons."""
        card = Flex(spacing=24, folded_spacing=0)      # narrow / big letters: the words under the picture
        card.get_style_context().add_class("card")
        card.get_style_context().add_class("hub-card")
        try:
            cover = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(self.COVER), 360, 180, True)
        except GLib.Error:
            cover = None
        if cover is not None:
            area = Gtk.DrawingArea()
            area.set_size_request(cover.get_width(), cover.get_height())
            area.set_valign(Gtk.Align.CENTER)

            def draw(_w, cr, pb=cover):
                from gi.repository import Gdk
                w, h, r = pb.get_width(), pb.get_height(), 14
                cr.new_sub_path()
                cr.arc(w - r, r, r, -1.5708, 0)
                cr.arc(w - r, h - r, r, 0, 1.5708)
                cr.arc(r, h - r, r, 1.5708, 3.1416)
                cr.arc(r, r, r, 3.1416, 4.7124)
                cr.close_path()
                cr.clip()
                Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                cr.paint()
                return False
            area.connect("draw", draw)
            card.pack_start(area, False, False, 0)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        side.set_valign(Gtk.Align.CENTER)
        # a small badge above the name, the name as PlunderHub writes it (Hub in the accent)
        from plundergear import theme
        title = _label("", "hub-title")
        title.set_markup('Plunder<span foreground="{}">Hub</span>'.format(theme.P["accent"]))
        side.pack_start(title, False, False, 0)
        side.pack_start(_label("One ship for all your plunder.", "hub-line"), False, False, 0)
        points = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for line in ("Steam, Heroic, Lutris, Bottles and Faugus games in one library",
                     "Game tools, Proton versions and save backups built in",
                     "Console mode for the couch and a controller"):
            row = Gtk.Box(spacing=10)
            tick = _label("✓", "hub-tick")
            tick.set_valign(Gtk.Align.START)
            row.pack_start(tick, False, False, 0)
            row.pack_start(_label(line, "hub-point", wrap=True), True, True, 0)
            points.pack_start(row, False, False, 0)
        side.pack_start(points, False, False, 4)
        side.pack_start(self._actions(e), False, False, 6)
        side.set_margin_top(30)          # room for the badge in the corner above the name
        card.pack_start(side, True, True, 0)
        # the maker badge sits in the card's top right corner, over the content
        outer = Gtk.Overlay()
        outer.add(card)
        tag = _label("FROM THE MAKERS OF PLUNDERGEAR", "hub-tag")
        tag.set_halign(Gtk.Align.END)
        tag.set_valign(Gtk.Align.START)
        tag.set_margin_top(14)
        tag.set_margin_end(14)
        outer.add_overlay(tag)
        outer.set_overlay_pass_through(tag, True)
        return outer

    # ------------------------------------------------------------ tools
    def _build_tools(self):
        kit = [e for e in self.cargo.index.entries if e.pick and e.pick.id in catalog.RECOMMENDED_KIT]
        kit.sort(key=lambda e: catalog.RECOMMENDED_KIT.index(e.pick.id))
        missing = [e for e in kit if e.installed is None and self.cargo.installer.find(e) is None]
        card = Gtk.Box(spacing=16)
        card.get_style_context().add_class("card")
        card.get_style_context().add_class("hero")
        icons = Gtk.Box(spacing=6)
        for e in kit:
            icons.pack_start(entry_icon(e, 40), False, False, 0)
        card.pack_start(icons, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        texts.pack_start(_label("Recommended kit", "hero-title"), False, False, 0)
        texts.pack_start(_label(", ".join(e.name for e in kit) + " - what most games are better with.",
                                "card-note", wrap=True), False, False, 0)
        card.pack_start(texts, True, True, 0)
        if missing:
            b = Gtk.Button(label=f"Install the kit ({len(missing)})")
            b.get_style_context().add_class("accent")
            b.set_valign(Gtk.Align.CENTER)
            b.connect("clicked", lambda *_: [self.cargo._request_install(e, e.best_source()) for e in missing])
            card.pack_end(b, False, False, 0)
        else:
            card.pack_end(_label("✓ All here", "app-state ok"), False, False, 0)
        self.body.pack_start(card, False, False, 0)
        self.body.pack_start(self._tweaks_card(), False, False, 0)
        self.body.pack_start(self._mic_card(), False, False, 0)
        for key, title, line in catalog.GUNDECK_GROUPS:
            entries = self._entries(key)
            if not entries:
                continue
            head = Gtk.Box(spacing=10)
            head.pack_start(_label(title, "section-title"), False, False, 0)
            head.pack_start(_label(line, "card-note"), False, False, 0)
            self.body.pack_start(head, False, False, 0)
            self.body.pack_start(self._grid(entries), False, False, 0)
        self._build_layers()

    def _tweaks_card(self) -> Gtk.Widget:
        """Under the kit: Rigging's Tweaks (the recommended system settings); '✓ Ready' when all of them are on
        (user 12-04, like the microphone card)."""
        from plundergear import tweaks
        try:
            rec = tweaks.recommended(tweaks.all_tweaks())
            ready = bool(rec) and all(t.on for t in rec)
        except Exception:                                  # noqa: BLE001 - no mark rather than no card
            ready = False
        card = Gtk.Box(spacing=16)
        card.get_style_context().add_class("card")
        img = Gtk.Image.new_from_icon_name("preferences-system", Gtk.IconSize.DIALOG)
        img.set_pixel_size(40)
        card.pack_start(img, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        texts.pack_start(_label("Make your PC game ready and fast", "hero-title"), False, False, 0)
        texts.pack_start(_label("Less stutter, faster updates - 14 settings in one click.", "card-note", wrap=True), False, False, 0)
        card.pack_start(texts, True, True, 0)
        b = Gtk.Button(label="Open")
        b.get_style_context().add_class("chip" if ready else "accent")
        b.set_valign(Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self.goto("rigging", "tweaks"))
        card.pack_end(b, False, False, 0)
        if ready:
            card.pack_end(_label("✓ Ready", "app-state ok"), False, False, 0)
        return card

    def _mic_card(self) -> Gtk.Widget:
        """Under the kit: the microphone made crystal clear in Rigging (noise filter + nobody turns it down)."""
        from plundergear import microphone as mc
        ready = (mc.UNITS / mc.FILTER_UNIT).exists() and mc.FILTER_CONF.exists() and mc.GUARD_CONF.exists()
        card = Gtk.Box(spacing=16)
        card.get_style_context().add_class("card")
        img = Gtk.Image.new_from_icon_name("audio-input-microphone", Gtk.IconSize.DIALOG)
        img.set_pixel_size(40)
        card.pack_start(img, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        texts.pack_start(_label("Make your voice crystal clear", "hero-title"), False, False, 0)
        texts.pack_start(_label("No keyboard or fan noise, and no app turns you down.",
                                "card-note", wrap=True), False, False, 0)
        card.pack_start(texts, True, True, 0)
        b = Gtk.Button(label="Open" if ready else "Set it up")
        b.get_style_context().add_class("chip" if ready else "accent")
        b.set_valign(Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self.goto("rigging", "microphone"))
        card.pack_end(b, False, False, 0)
        if ready:
            card.pack_end(_label("✓ Ready", "app-state ok"), False, False, 0)
        return card

    # ------------------------------------------------------------ Flatpak launchers' layers
    def _layers_info(self):
        if getattr(self, "_layers_loading", False):
            return
        self._layers_loading = True

        def work():
            from plundergear import flatpak_layers
            try:
                st = flatpak_layers.state()
            except Exception:
                st = flatpak_layers.State([], set())
            GLib.idle_add(self._layers_ready, st)
        threading.Thread(target=work, daemon=True).start()

    def _layers_ready(self, st):
        self._layers_loading = False
        self.layers = st
        if self.tab == "tools" and st.launchers:
            self._changed()
        return False

    def _layer_job(self, layer):
        jobs = self.cargo.installer.waiting() + ([self.cargo.installer.current] if self.cargo.installer.current else [])
        return next((j for j in jobs if j.action in ("layers", "layers-remove") and j.entry.key == "layer:" + layer.id),
                    None)

    def _build_layers(self):
        """Only when a launcher is a Flatpak: MangoHud & co. from Flathub, for its runtime."""
        from plundergear import flatpak_layers as fl
        st = getattr(self, "layers", None)
        if st is None:
            self._layers_info()
            return
        if not st.launchers:
            return
        head = Gtk.Box(spacing=10)
        head.pack_start(_label("For Flatpak launchers", "section-title"), False, False, 0)
        head.pack_start(_label(f"Flatpak {st.names} can't see the tools above - these are their own copies",
                               "card-note"), False, False, 0)
        self.body.pack_start(head, False, False, 0)
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_homogeneous(True)
        flow.set_min_children_per_line(1)
        flow.set_max_children_per_line(4)
        flow.set_column_spacing(12)
        flow.set_row_spacing(12)
        by_pick = {e.pick.id: e for e in self.cargo.index.entries if e.pick}
        for layer in fl.LAYERS:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.get_style_context().add_class("card")
            card.get_style_context().add_class("gd-card")
            top = Gtk.Box(spacing=14)
            e = by_pick.get(layer.id) or Entry(key="layer:" + layer.id, name=layer.name,
                                                 icon_name="com.obsproject.Studio" if layer.id == "obs" else "")
            top.pack_start(entry_icon(e, 48), False, False, 0)
            names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
            names.pack_start(_label(layer.name, "app-name"), False, False, 0)
            badge = _badge("flatpak", bool(st.installed(layer)))
            badge.set_halign(Gtk.Align.START)
            names.pack_start(badge, False, False, 0)
            top.pack_start(names, True, True, 0)
            card.pack_start(top, False, False, 0)
            summary = _label(layer.text, "app-summary", wrap=True, lines=2)
            summary.set_max_width_chars(30)
            summary.set_size_request(-1, 34)
            summary.set_valign(Gtk.Align.START)
            card.pack_start(summary, False, False, 0)
            box = Gtk.Box(spacing=8)
            job = self._layer_job(layer)
            missing, have = st.missing(layer), st.installed(layer)
            if job is not None:
                box.pack_start(_label("Waiting in line…" if job.state == "waiting" else
                                      ("Installing…" if job.action == "layers" else "Removing…"), "app-state"),
                               False, False, 0)
            elif missing:
                b = Gtk.Button(label="Install" if not have else "Add the missing version")
                b.get_style_context().add_class("accent")
                b.set_tooltip_text("For " + ", ".join(f"{n} ({br})" for n, _a, br in st.launchers))
                b.connect("clicked", lambda *_b, layer=layer, refs=missing: self._layers_add(layer, refs, True))
                box.pack_start(b, False, False, 0)
            else:
                box.pack_start(_label("✓ Installed (Flathub)", "app-state ok"), False, False, 0)
            if have and job is None:
                rm = Gtk.Button(label="Remove")
                rm.get_style_context().add_class("chip")
                rm.connect("clicked", lambda *_b, layer=layer, refs=have: self._layers_add(layer, refs, False))
                box.pack_end(rm, False, False, 0)
            card.pack_start(box, False, False, 0)
            child = Gtk.FlowBoxChild()
            child.set_can_focus(False)
            child.add(card)
            flow.add(child)
        self.body.pack_start(flow, False, False, 0)

    def _layers_add(self, layer, refs, add: bool):
        e = Entry(key="layer:" + layer.id, name=layer.name, icon_name="applications-games")
        job = Job("layers" if add else "layers-remove", e, SourceRef("flatpak", layer.ext))
        job.refs = list(refs)
        self.cargo.installer.add(job)
        self._changed()

    # ------------------------------------------------------------ proton
    FAMILY_TEXT = {
        "ge": ("Proton-GE", "Valve's Proton with extra game fixes and video codecs. Most games run best on it."),
        "cachyos": ("Proton-CachyOS", "Proton tuned for speed by the CachyOS team."),
    }

    def _proton_info(self):
        """Newest releases (network) + what the launchers hold - fetched once, in a thread."""
        if getattr(self, "_proton_loading", False):
            return
        self._proton_loading = True

        def work():
            from plundergear import proton_store as ps
            info = {}
            for fam in ("ge", "cachyos"):
                if ps._BUSY.acquire(blocking=False):     # not while an install / removal runs
                    try:
                        ps.adopt_newer(fam)     # PlunderHub (or ProtonPlus) updated it: ours too, no download
                    except Exception:
                        pass
                    finally:
                        ps._BUSY.release()
                try:
                    rel = ps.newest_release(fam)
                except Exception:
                    rel = None
                try:
                    rels = ps.releases(fam)
                except Exception:
                    rels = []
                info[fam] = {"release": rel, "have": ps.latest_tag(ps.FAMILIES[fam].latest_name),
                             "releases": rels}
            GLib.idle_add(self._proton_ready, info)
        threading.Thread(target=work, daemon=True).start()

    def _proton_ready(self, info):
        import time as _time
        self._proton_loading = False
        # GitHub didn't answer: asked again in a minute, not in a quarter of an hour
        self._proton_at = _time.time() - (0 if all(i["release"] for i in info.values()) else 14 * 60)
        self.proton = info
        if os.environ.get("PLUNDERGEAR_VERSIONS"):       # dev aid: open the versions window
            GLib.timeout_add(500, lambda: self._open_versions(os.environ.pop("PLUNDERGEAR_VERSIONS")) and False)
        if self.tab == "proton":
            self._changed()
        return False

    def _build_proton(self):
        from plundergear import proton_store as ps
        info = getattr(self, "proton", None)
        import time as _time
        if info is not None:
            # what the launchers hold is read again every time (PlunderHub or ProtonPlus may have
            # updated it meanwhile); GitHub is asked again after 15 minutes
            for fam in info:
                info[fam]["have"] = ps.latest_tag(ps.FAMILIES[fam].latest_name)
            if _time.time() - getattr(self, "_proton_at", 0) > 15 * 60:
                self._proton_info()
        checking = getattr(self, "_proton_loading", False)
        if info is None:
            # at once from what is known here (the last fetched list); GitHub is asked meanwhile and the
            # cards show a spinner until it answers
            self._proton_info()
            checking = True
            info = {}
            for fam in ("ge", "cachyos"):
                rels = ps.cached_releases(fam)
                info[fam] = {"release": rels[0] if rels else None, "releases": rels,
                             "have": ps.latest_tag(ps.FAMILIES[fam].latest_name)}
        intro = _label("Runs Windows games on Linux. A game set to “Latest” always gets the newest version.", "card-note", wrap=True)
        self.body.pack_start(intro, False, False, 0)
        busy = [j for j in self.cargo.installer.waiting() + ([self.cargo.installer.current]
                                                               if self.cargo.installer.current else [])
                if j.action in ("proton", "proton-remove")]
        try:
            here = {x.name: x for x in ps.in_launchers()}
        except OSError:
            here = {}
        for fam in ("ge", "cachyos"):
            title, text = self.FAMILY_TEXT[fam]
            rel, have = info[fam]["release"], info[fam]["have"]
            latest_name = ps.FAMILIES[fam].latest_name
            card = Gtk.Box(spacing=16)
            card.get_style_context().add_class("card")
            if fam == "ge":
                card.get_style_context().add_class("hero")
            img = Gtk.Image.new_from_icon_name("applications-games-symbolic", Gtk.IconSize.DIALOG)
            img.set_pixel_size(44)
            img.get_style_context().add_class("fallback-icon")
            card.pack_start(img, False, False, 0)
            # narrow window: the button / state goes under the text instead of beside it
            side = Flex(spacing=16, folded_spacing=8)
            card.pack_start(side, True, True, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            t.pack_start(_label(title, "hero-title" if fam == "ge" else "app-name"), False, False, 0)
            t.pack_start(_label(text, "card-note", wrap=True), False, False, 0)
            state = (f"In your launchers as “{latest_name}”: {have}" if have else "Not in your launchers yet")
            if rel is not None:
                tag = rel.tag
                state = f"{state}  ·  newest: {tag}"
            newest = bool(have and rel and ps._tag_key(have) >= ps._tag_key(rel.tag))
            t.pack_start(_label(state, "app-state ok" if newest else "app-state", wrap=True),
                         False, False, 2)
            side.pack_start(t, True, True, 0)
            btns = Flex(spacing=8, folded_spacing=6)
            btns.set_halign(Gtk.Align.START)
            vb = Gtk.Button(label="What's new")
            vb.get_style_context().add_class("chip")
            vb.connect("clicked", lambda *_b, fam=fam: self._open_versions(fam))
            btns.pack_start(vb, False, False, 0)
            if len(info[fam].get("releases") or []) > 1:
                is_open = fam in self._older_open
                ob = Gtk.Button(label=("▴ " if is_open else "▾ ") + "Older versions")
                ob.get_style_context().add_class("chip")
                if is_open:
                    ob.get_style_context().add_class("chip-on")
                ob.set_tooltip_text("Add an older version for a game that runs better on it")
                ob.connect("clicked", lambda *_b, fam=fam: self._toggle_older(fam))
                btns.pack_start(ob, False, False, 0)
            t.pack_start(btns, False, False, 4)
            mine = next((j for j in busy if j.release is not None and j.release.family == fam), None)
            if checking and mine is None:
                wait = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
                sp = Gtk.Spinner()
                sp.start()
                wait.pack_start(sp, False, False, 0)
                wait.pack_start(_label("Looking for a new version…", "card-note"), False, False, 0)
                end = wait
            elif mine is not None:
                end = _label("Waiting in line…" if mine.state == "waiting" else "Installing…", "app-state")
            elif rel is None:
                end = _label("Can't reach GitHub", "card-note")
            elif have and ps._tag_key(have) >= ps._tag_key(rel.tag):
                # the same, or newer than GitHub's "latest" flag says (it can lag behind)
                end = _label("✓ Newest", "app-state ok")
            else:
                b = Gtk.Button(label=f"Update to {rel.tag}" if have else "Install")
                b.get_style_context().add_class("accent")
                b.set_valign(Gtk.Align.CENTER)
                b.set_tooltip_text(f"About {rel.size / 2**20:.0f} MB to download")
                b.connect("clicked", lambda *_b, rel=rel, fam=fam: self._install_proton(rel, fam))
                end = b
            end.set_halign(Gtk.Align.START)
            end.set_valign(Gtk.Align.CENTER)
            side.pack_end(end, False, False, 0)
            self.body.pack_start(card, False, False, 0)
            if fam in self._older_open:
                self.body.pack_start(self._older_list(fam, info[fam].get("releases") or [], here, busy),
                                     False, False, 0)
        self.body.pack_start(_label("Proton in your launchers", "section-title"), False, False, 0)
        if not here:
            self.body.pack_start(_label("None yet - only Steam's own Proton versions.", "card-note"), False, False, 0)
        for item in here.values():
            row = Gtk.Box(spacing=12)
            row.get_style_context().add_class("card")
            row.get_style_context().add_class("check-row")
            txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head = item.name + (f"  ·  {item.tag}" if item.tag and item.tag != item.name else "")
            txt.pack_start(_label(head, "card-value-sm", wrap=True), False, False, 0)
            where = ", ".join(item.launchers) if item.launchers else "no launcher installed uses its folder"
            by = {"PlunderGear": "installed here", "PlunderHub": "installed by PlunderHub"}.get(item.owner,
                                                                                         "installed by another tool")
            txt.pack_start(_label(f"In {where}  ·  {by}", "card-note", wrap=True), False, False, 0)
            row.pack_start(txt, True, True, 0)
            job = next((j for j in busy if j.action == "proton-remove" and j.entry.name == item.name), None)
            if job is not None:
                row.pack_end(_label("Waiting in line…" if job.state == "waiting" else "Removing…", "app-state"),
                             False, False, 0)
            else:
                rm = Gtk.Button(label="Remove")
                rm.get_style_context().add_class("chip")
                rm.set_valign(Gtk.Align.CENTER)
                rm.connect("clicked", lambda *_x, item=item: self._ask_remove_proton(item))
                row.pack_end(rm, False, False, 0)
            self.body.pack_start(row, False, False, 0)
        self.body.pack_start(_label("Restart Steam after an install. Pick it in a game's Properties → Compatibility.", "card-note", wrap=True), False, False, 0)

    # dev aid: PLUNDERGEAR_OLDER=ge opens that family's older versions
    _older_open: set = set(filter(None, os.environ.get("PLUNDERGEAR_OLDER", "").split(",")))

    def _toggle_older(self, fam):
        self._older_open = set(self._older_open) ^ {fam}
        self._changed()

    def _older_list(self, fam, rels, here, busy) -> Gtk.Widget:
        """The releases before the newest: install one under its own name, next to the Latest."""
        from plundergear import proton_store as ps
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.get_style_context().add_class("older-list")
        older = rels[1:]
        per = 15
        pages = max(1, (len(older) + per - 1) // per)
        page = min(self._older_page.get(fam, 0), pages - 1)
        box.pack_start(_label(f"Installed under its own name - pick it for one game.  {len(older)} older versions.",
                              "card-note", wrap=True), False, False, 2)
        for rel in older[page * per:(page + 1) * per]:
            row = Gtk.Box(spacing=12)
            row.get_style_context().add_class("card")
            row.get_style_context().add_class("check-row")
            row.pack_start(_label(rel.tag, "card-value-sm"), False, False, 0)
            row.pack_start(_label(f"{rel.date}  ·  {rel.size / 2**20:.0f} MB", "card-note"), True, True, 0)
            notes = Gtk.Button(label="What's new")
            notes.get_style_context().add_class("chip")
            notes.set_valign(Gtk.Align.CENTER)
            notes.connect("clicked", lambda *_b, rel=rel: self._open_versions(fam, rel.tag))
            job = next((j for j in busy if j.action == "proton" and j.release is not None
                        and j.release.tag == rel.tag), None)
            name = ps.build_name(rel)
            if job is not None:
                row.pack_end(_label("Waiting in line…" if job.state == "waiting" else "Installing…", "app-state"),
                             False, False, 0)
            elif name in here or rel.tag in here:
                row.pack_end(_label("✓ Installed", "app-state ok"), False, False, 0)
            else:
                b = Gtk.Button(label="Install")
                b.get_style_context().add_class("accent")
                b.set_valign(Gtk.Align.CENTER)
                b.connect("clicked", lambda *_b, rel=rel: self._install_proton(rel, fam, latest=False))
                row.pack_end(b, False, False, 0)
            row.pack_end(notes, False, False, 0)
            box.pack_start(row, False, False, 0)
        if pages > 1:
            box.pack_start(self._pager(pages, page, lambda n, fam=fam: self._older_goto(fam, n)), False, False, 4)
        return box

    _older_page: dict = {}

    def _older_goto(self, fam, n):
        self._older_page = dict(self._older_page, **{fam: n})
        self._changed()

    @staticmethod
    def _pager(pages: int, page: int, go) -> Gtk.Widget:
        """‹ 1 2 3 … 9 ›  - numbered pages, the current one lit."""
        row = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER)

        def btn(text, n, on=False, sensitive=True):
            b = Gtk.Button(label=text)
            b.get_style_context().add_class("chip")
            if on:
                b.get_style_context().add_class("chip-on")
            b.set_sensitive(sensitive)
            b.connect("clicked", lambda *_: go(n))
            row.pack_start(b, False, False, 0)
        btn("‹", page - 1, sensitive=page > 0)
        shown = sorted({0, pages - 1, page - 2, page - 1, page, page + 1, page + 2} & set(range(pages)))
        last = -1
        for n in shown:
            if n - last > 1:
                row.pack_start(_label("…", "card-note"), False, False, 2)
            btn(str(n + 1), n, on=n == page)
            last = n
        btn("›", page + 1, sensitive=page < pages - 1)
        return row

    def _ask_remove_proton(self, item):
        from plundergear import dialogs
        text = "Games set to it switch to Steam's default Proton."
        if item.owner == "PlunderHub" and "Latest" in item.name:
            text += " PlunderHub keeps its Latest up to date, so it may put it back."
        ok, _i = dialogs.ask(self.widget.get_toplevel(), None, f"Remove {item.name}?", text, ok="Remove",
                             danger=True)
        if ok:
            self._remove_proton(item.name)

    def _open_versions(self, fam, select_tag=None):
        """Every release of the family (GitHub, cached 6 h) with its notes, in a window."""
        from plundergear import proton_store as ps
        from plundergear.notes_window import NotesWindow

        def work():
            try:
                rels = ps.releases(fam)
            except Exception:
                rels = []
            GLib.idle_add(show, rels)

        def show(rels):
            if not rels:
                from plundergear import dialogs
                dialogs.ask(self.widget.get_toplevel(), None, "GitHub did not answer",
                            "Check the internet connection and try again.", ok="OK")
                return False
            have = (self.proton or {}).get(fam, {}).get("have") if getattr(self, "proton", None) else None
            here = {b.tag for b in ps.installed()} | {x.tag for x in ps.in_launchers() if "Latest" not in x.name}
            NotesWindow(self.widget.get_toplevel(), f"{self.FAMILY_TEXT[fam][0]} versions", rels[:40], have,
                        lambda tag: "installed" if tag in here else "",
                        lambda rel: self._install_proton(rel, fam, latest=rel is rels[0]), select_tag=select_tag)
            return False
        threading.Thread(target=work, daemon=True).start()

    def _install_proton(self, rel, fam, latest: bool = True):
        e = Entry(key=f"proton:{fam}:{rel.tag}", name=rel.tag if not latest else self.FAMILY_TEXT[fam][0],
                  icon_name="applications-games")
        job = Job("proton", e, SourceRef("proton", fam))
        job.release = rel
        job.latest = latest
        self.cargo.installer.add(job)
        self._changed()

    def _remove_proton(self, name):
        e = Entry(key="proton-rm:" + name, name=name, icon_name="applications-games")
        self.cargo.installer.add(Job("proton-remove", e, SourceRef("proton", name)))
        self._changed()
