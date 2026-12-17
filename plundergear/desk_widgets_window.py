# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Deck -> Right now -> Widgets (user 12-09): put Right now's cards on the desktop and look after the ones out there.

Top: what (a card), how (Compact / Detailed, with a picture of each), where (a corner or the middle of an edge -
top left unless picked), what gets installed first. Under it: every widget on the desktop, its size and place
changeable, and Remove. A place is one column: PlunderGear keeps it tidy whenever something in it changes."""

import threading
from typing import Callable, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

from plundergear import desk_widgets as dw  # noqa: E402
from plundergear import settings  # noqa: E402
from plundergear.deck_windows import DeckWindow, _label  # noqa: E402
from plundergear.i18n import Raw, tr  # noqa: E402
from plundergear.reflow import Cols  # noqa: E402

# the place picker: a small screen, 3 x 3 (the middle is the screen itself)
_GRID = [["top-left", "top", "top-right"], ["left", None, "right"], ["bottom-left", "bottom", "bottom-right"]]


def place_picker(on_pick: Callable[[str], None], current: str = "") -> Tuple[Gtk.Widget, dict]:
    """A little screen: a button in each corner and in the middle of each edge. -> (the picker, anchor: button)."""
    frame = Gtk.Grid(row_spacing=6, column_spacing=6, row_homogeneous=True, column_homogeneous=True)
    frame.get_style_context().add_class("place-screen")
    btns = {}
    for r, row in enumerate(_GRID):
        for c, anchor in enumerate(row):
            if anchor is None:
                frame.attach(Gtk.Box(), c, r, 1, 1)
                continue
            b = Gtk.Button()
            b.set_can_focus(False)
            b.get_style_context().add_class("place-spot")
            if anchor == current:
                b.get_style_context().add_class("place-spot-on")
            b.set_tooltip_text(tr(dw.ANCHOR_TEXT[anchor]))
            b.set_size_request(56, 30)
            b.connect("clicked", lambda _b, a=anchor: on_pick(a))
            btns[anchor] = b
            frame.attach(b, c, r, 1, 1)
    return frame, btns


class PlaceWindow(DeckWindow):
    """Move one or several widgets (user 12-09: the little screen instead of a dropdown): a click moves them."""

    def __init__(self, parent, names: List[str], current: str, on_pick: Callable[[str], None]):
        super().__init__(parent, "Move to", 420)
        self.body.pack_start(_label(Raw(", ".join(names)), "card-value", wrap=True), False, False, 0)

        def pick(a):
            self.destroy()
            if a != current or len(names) > 1:
                on_pick(a)
        frame, btns = place_picker(pick, current)
        frame.set_halign(Gtk.Align.CENTER)
        hover = _label("", "ok-text")
        hover.set_halign(Gtk.Align.CENTER)
        for a, b in btns.items():
            b.set_size_request(84, 46)
            b.connect("enter-notify-event", lambda _b, _e, a=a: hover.set_text(tr(dw.ANCHOR_TEXT[a])) and False)
            b.connect("leave-notify-event", lambda _b, _e: hover.set_text(
                tr(dw.ANCHOR_TEXT[current]) if current else "") and False)
        hover.set_text(tr(dw.ANCHOR_TEXT[current]) if current else "")
        self.body.pack_start(frame, False, False, 0)
        self.body.pack_start(hover, False, False, 0)
        self.body.pack_start(_label("It goes under the ones already in that place." if len(names) == 1 else
                                    "They go under the ones already in that place.", "card-note", wrap=True),
                             False, False, 0)
        self.show_all()


class WidgetsView:
    """What the window and Desktop > Widgets show (user 12-09: not only from Deck): `widget` is a box of two
    cards - put one out, and the ones on the desktop."""

    def __init__(self, gpus: List[str], cargo=None, switch_on_drivetemp: Optional[Callable[[], bool]] = None):
        self.cargo = cargo
        self.switch_on_drivetemp = switch_on_drivetemp
        self.busy = False
        self.sel = set()                     # widgets ticked in the list, to move / remove together (user 12-09)
        self.got = []
        # what can go out: (card, gpu name, nth graphics card, what the chip says)
        self.choices: List[Tuple[str, str, int, str]] = [("cpu", "", 0, tr("Processor"))]
        if dw.has_liquid_cooler():
            self.choices.append(("cooling", "", 0, tr("Cooling")))
        for i, g in enumerate(gpus or [""]):
            self.choices.append(("gpu", g, i, tr("Graphics") if len(gpus) < 2 else f"{tr('Graphics')} {i + 1}"))
        if dw.fans_readable():                       # every fan that turns (user 12-09: air-cooled too)
            self.choices.append(("fans", "", 0, tr("Fans")))
        for c in ("memory", "network", "drives", "programs", "space"):
            self.choices.append((c, "", 0, tr(dw.TITLE[c])))
        self.choice = self.choices[0]
        self.style = "detailed"
        self.anchor = settings.get("desk_widget_anchor") or dw.DEFAULT_ANCHOR
        if self.anchor not in dw.ANCHORS:
            self.anchor = dw.DEFAULT_ANCHOR

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.widget = inner

        # ---- put one out
        add = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        add.get_style_context().add_class("card")
        add.pack_start(_label("PUT ONE ON THE DESKTOP", "card-title"), False, False, 0)
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(9)
        flow.set_column_spacing(8)
        flow.set_row_spacing(8)
        self.chips = []
        for ch in self.choices:
            b = Gtk.Button(label=ch[3])
            b.set_can_focus(False)
            b.get_style_context().add_class("chip")
            if ch[1]:
                b.set_tooltip_text(ch[1])
            b.connect("clicked", lambda _b, c=ch: self._choose(c))
            self.chips.append((ch, b))
            flow.add(b)
        add.pack_start(flow, False, False, 0)
        self.picks_box = Cols(2, spacing=16)          # under each other when narrow / big letters (user 12-14)
        add.pack_start(self.picks_box, False, False, 0)

        where = Gtk.Box(spacing=18)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        col.pack_start(_label("Where", "card-value"), False, False, 0)
        col.pack_start(_label("A new widget goes under the ones already in that place; PlunderGear keeps every "
                              "place a tidy column.", "card-note", wrap=True), False, False, 0)
        self.where_lbl = _label("", "ok-text")
        col.pack_start(self.where_lbl, False, False, 4)
        where.pack_start(self._place_picker(), False, False, 0)
        where.pack_start(col, True, True, 0)
        add.pack_start(where, False, False, 0)

        self.extras = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        add.pack_start(self.extras, False, False, 0)
        row = Gtk.Box(spacing=12)
        self.go = Gtk.Button()
        self.go.get_style_context().add_class("accent")
        self.go.connect("clicked", lambda *_: self._put())
        row.pack_start(self.go, False, False, 0)
        self.state = _label("", "card-note", wrap=True)
        self.state.set_ellipsize(Pango.EllipsizeMode.NONE)
        row.pack_start(self.state, True, True, 0)
        add.pack_start(row, False, False, 0)
        inner.pack_start(add, False, False, 0)

        # ---- on the desktop
        self.placed_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        inner.pack_start(self.placed_box, False, False, 0)

        self._choose(self.choice)
        self._set_anchor(self.anchor)
        inner.show_all()
        self._refresh()

    def get_scale_factor(self) -> int:
        return self.widget.get_scale_factor()

    def _top(self):
        top = self.widget.get_toplevel()
        return top if isinstance(top, Gtk.Window) else None

    # ------------------------------------------------------------------ what / how / where
    def _choose(self, ch):
        self.choice = ch
        for c, b in self.chips:
            ctx = b.get_style_context()
            (ctx.add_class if c == ch else ctx.remove_class)("chip-on")
        card = ch[0]
        for c in self.picks_box.get_children():
            self.picks_box.remove(c)
        self.picks_box.cells.clear()
        self.pick_btns, self.ticks = {}, {}
        for style in dw.STYLES:
            pick = self._pick_card(card, style)
            pick.set_hexpand(True)
            self.picks_box.add_cell(pick)
        self.picks_box.show_all()
        self._pick(self.style)
        # extras
        for c in self.extras.get_children():
            self.extras.remove(c)
        self.cooling_sw = self.temp_sw = None
        if card == "cpu" and dw.has_liquid_cooler():
            self.cooling_sw = self._switch_row("Also put the Cooling widget under it",
                                               "Your liquid cooler: coolant temperature, pump and radiator fans", False)
        if card in ("drives", "space") and dw.sata_without_temperature() and dw.drivetemp_available():
            self.temp_sw = self._switch_row(
                "Show the hard drives' temperature too",
                tr("For {names}: the kernel's drivetemp module is switched on, now and at every start "
                   "(asks for your password once)").format(names=", ".join(dw.sata_without_temperature())), True)
        self.need = dw.missing(card)
        if self.need:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            box.get_style_context().add_class("hint-card")
            box.get_style_context().add_class("card")
            box.pack_start(_label("These will be installed first", "card-title"), False, False, 0)
            box.pack_start(_label(Raw("\n".join(f"•  {p}  -  {tr(why)}" for p, why in self.need)), "card-note",
                                  wrap=True), False, False, 0)
            self.extras.pack_start(box, False, False, 0)
        self.extras.show_all()
        self.go.set_label(tr("Install and put it on the desktop") if self.need else tr("Put it on the desktop"))
        self._say("")

    def _pick_card(self, card: str, style: str) -> Gtk.Widget:
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_can_focus(False)
        b.get_style_context().add_class("widget-pick")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        head = Gtk.Box(spacing=8)
        head.pack_start(_label("Compact" if style == "compact" else "Detailed", "card-value"), False, False, 0)
        tick = _label("✓", "widget-pick-tick")
        head.pack_end(tick, False, False, 0)
        self.ticks[style] = tick
        box.pack_start(head, False, False, 0)
        note = _label(dw.SHOWS[(card, style)], "card-note", wrap=True)
        note.set_max_width_chars(40)
        box.pack_start(note, False, False, 0)
        pic = dw.picture(card, style)
        if pic:
            w = dw.WIDTH[style]
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file(str(pic))
                scale = max(1, self.get_scale_factor())
                pb = pb.scale_simple(w * scale, int(pb.get_height() * w * scale / pb.get_width()),
                                     GdkPixbuf.InterpType.BILINEAR)
                img = Gtk.Image()
                img.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pb, scale, None))
                img.set_valign(Gtk.Align.START)
                img.set_margin_top(6)
                box.pack_start(img, True, True, 0)
            except GLib.Error:
                pass
        b.add(box)
        b.connect("clicked", lambda _b, s=style: self._pick(s))
        self.pick_btns[style] = b
        return b

    def _pick(self, style: str):
        self.style = style
        for s, b in self.pick_btns.items():
            ctx = b.get_style_context()
            (ctx.add_class if s == style else ctx.remove_class)("widget-pick-on")
            self.ticks[s].set_opacity(1.0 if s == style else 0.0)

    def _place_picker(self) -> Gtk.Widget:
        frame, self.place_btns = place_picker(self._set_anchor)
        return frame

    def _set_anchor(self, anchor: str):
        self.anchor = anchor
        settings.set("desk_widget_anchor", anchor)
        for a, b in self.place_btns.items():
            ctx = b.get_style_context()
            (ctx.add_class if a == anchor else ctx.remove_class)("place-spot-on")
        self.where_lbl.set_text(tr(dw.ANCHOR_TEXT[anchor]))

    def _switch_row(self, title: str, note: str, on: bool) -> Gtk.Switch:
        r = Gtk.Box(spacing=14)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        col.pack_start(_label(title, "card-value"), False, False, 0)
        col.pack_start(_label(note, "card-note", wrap=True), False, False, 0)
        r.pack_start(col, True, True, 0)
        sw = Gtk.Switch()
        sw.set_active(on)
        sw.set_valign(Gtk.Align.CENTER)
        r.pack_end(sw, False, False, 0)
        self.extras.pack_start(r, False, False, 0)
        return sw

    def _say(self, text, kind=""):
        self.state.set_text(text if isinstance(text, Raw) or not text else tr(text))
        ctx = self.state.get_style_context()
        for c in ("warn-text", "ok-text"):
            ctx.remove_class(c)
        if kind:
            ctx.add_class(kind)

    # ------------------------------------------------------------------ busy: one thing at a time
    def _run(self, text: str, work, done_text: str = ""):
        """`work` in a thread (it talks to Plasma); the list read again after it."""
        if self.busy:
            return
        self.busy = True
        self._sensitive(False)
        self._say(text)

        def run():
            try:
                ok, err = work()
            except Exception as e:  # noqa: BLE001 - Plasma's scripting can fail in many ways; say it
                ok, err = False, str(e)
            GLib.idle_add(self._done, ok, err, done_text)
        threading.Thread(target=run, daemon=True).start()

    def _done(self, ok, err, done_text):
        self.busy = False
        self._sensitive(True)
        if ok:
            self._say(done_text, "ok-text" if done_text else "")
        else:
            self._say(Raw(tr("Plasma did not take it: ") + err), "warn-text")
        self._refresh()
        return False

    def _sensitive(self, on: bool):
        self.go.set_sensitive(on)
        self.placed_box.set_sensitive(on)

    # ------------------------------------------------------------------ the desktop
    def _refresh(self):
        threading.Thread(target=lambda: GLib.idle_add(self._fill_placed, dw.placed()), daemon=True).start()

    def _name(self, p) -> str:
        if p.card == "gpu" and p.gpu_name:
            return p.gpu_name
        return tr(dw.TITLE.get(p.card, p.card))

    def _fill_placed(self, got):
        self.got = got
        self.sel &= {p.wid for p in got}
        for c in self.placed_box.get_children():
            self.placed_box.remove(c)
        head = Gtk.Box(spacing=12)
        head.pack_start(_label("ON YOUR DESKTOP", "card-title"), False, False, 4)
        # ticked ones: one Move / Remove for all of them
        self.sel_bar = Gtk.Box(spacing=8)
        self.sel_lbl = _label("", "card-note")
        self.sel_bar.pack_start(self.sel_lbl, False, False, 0)
        mv = Gtk.Button(label=tr("Move…"))
        mv.get_style_context().add_class("chip")
        mv.connect("clicked", lambda *_: self._move_dialog(sorted(self.sel)))
        rm = Gtk.Button(label=tr("Remove"))
        rm.get_style_context().add_class("chip")
        rm.connect("clicked", lambda *_: self._remove_many(sorted(self.sel)))
        clr = Gtk.Button(label=tr("Clear selection"))
        clr.get_style_context().add_class("chip")
        clr.connect("clicked", lambda *_: self._select_all(False))
        for b in (mv, rm, clr):
            b.set_can_focus(False)
            self.sel_bar.pack_start(b, False, False, 0)
        head.pack_end(self.sel_bar, False, False, 0)
        self.placed_box.pack_start(head, False, False, 0)
        if not got:
            self.placed_box.pack_start(_label("No PlunderGear widget is out yet.", "card-note"), False, False, 0)
        if len(got) > 1:
            self.placed_box.pack_start(_label("Tick several to move or remove them together.", "card-note"),
                                       False, False, 0)
        self.checks = {}
        order = {a: i for i, a in enumerate(dw.ANCHORS)}
        for p in sorted(got, key=lambda p: (order.get(p.anchor, 0), p.y)):
            r = Gtk.Box(spacing=12)
            r.get_style_context().add_class("card")
            if len(got) > 1:
                ck = Gtk.CheckButton()
                ck.set_can_focus(False)
                ck.set_valign(Gtk.Align.CENTER)
                ck.set_active(p.wid in self.sel)
                ck.connect("toggled", lambda c, wid=p.wid: self._tick(wid, c.get_active()))
                self.checks[p.wid] = ck
                r.pack_start(ck, False, False, 0)
            r.pack_start(_label(Raw(self._name(p)), "card-value"), True, True, 0)
            # size: two chips
            sizes = Gtk.Box(spacing=4)
            for s in dw.STYLES:
                b = Gtk.Button(label=tr("Compact" if s == "compact" else "Detailed"))
                b.set_can_focus(False)
                b.get_style_context().add_class("chip")
                if s == p.style:
                    b.get_style_context().add_class("chip-on")
                else:
                    b.connect("clicked", lambda _b, wid=p.wid, s=s: self._run(
                        "Changing its size…", lambda: dw.set_style(wid, s), "Done."))
                sizes.pack_start(b, False, False, 0)
            # place: where it is now; a click opens the little screen
            place = Gtk.Button()
            place.set_can_focus(False)
            place.get_style_context().add_class("chip")
            pl = Gtk.Box(spacing=6)
            pl.pack_start(Gtk.Image.new_from_icon_name("view-grid-symbolic", Gtk.IconSize.MENU), False, False, 0)
            pl.pack_start(Gtk.Label(label=tr(dw.ANCHOR_TEXT.get(p.anchor, p.anchor))), False, False, 0)
            place.add(pl)
            place.set_size_request(150, -1)          # every row's place in one column
            place.set_tooltip_text(tr("Move it"))
            place.connect("clicked", lambda _b, wid=p.wid: self._move_dialog([wid]))
            off = Gtk.Button(label=tr("Remove"))
            off.set_can_focus(False)
            off.get_style_context().add_class("chip")
            off.connect("clicked", lambda _b, wid=p.wid: self._run(
                "Taking it off…", lambda: dw.remove(wid), "Taken off the desktop."))
            r.pack_end(off, False, False, 0)
            r.pack_end(place, False, False, 0)
            r.pack_end(sizes, False, False, 0)
            self.placed_box.pack_start(r, False, False, 0)
        self.placed_box.show_all()
        self._sel_changed()
        return False

    def _tick(self, wid: int, on: bool):
        (self.sel.add if on else self.sel.discard)(wid)
        self._sel_changed()

    def _select_all(self, on: bool):
        for ck in self.checks.values():
            ck.set_active(on)

    def _sel_changed(self):
        n = len(self.sel)
        self.sel_bar.set_visible(n > 0)
        self.sel_lbl.set_text(tr("{n} ticked").format(n=n))

    def _move_dialog(self, wids: List[int]):
        if self.busy or not wids:
            return
        mine = [p for p in self.got if p.wid in wids]
        if not mine:
            return
        places = {p.anchor for p in mine}
        current = places.pop() if len(places) == 1 else ""

        def go(anchor):
            self.sel.clear()
            self._run("Moving it…" if len(mine) == 1 else "Moving them…",
                      lambda: dw.move_many([p.wid for p in mine], anchor), "Done.")
        PlaceWindow(self._top(), [self._name(p) for p in mine], current, go)

    def _remove_many(self, wids: List[int]):
        if self.busy or not wids:
            return
        self.sel.clear()
        self._run("Taking them off…", lambda: dw.remove_many(wids), "Taken off the desktop.")

    # ------------------------------------------------------------------ putting one out
    def _put(self):
        if self.busy:
            return
        if self.temp_sw is not None and self.temp_sw.get_active() and self.switch_on_drivetemp:
            self.switch_on_drivetemp()
        need = list(self.need)
        if self.cooling_sw is not None and self.cooling_sw.get_active():
            need += [p for p in dw.missing("cooling") if p not in need]
        if need and self.cargo is not None:
            self.busy = True
            self._sensitive(False)
            self._say("Installing what the widget needs…")
            GLib.timeout_add(700, self._wait_job, self._install_job([p for p, _ in need]))
            return
        self._place()

    def _install_job(self, names):
        from plundergear import catalog
        from plundergear.cargo_index import Entry, SourceRef
        from plundergear.installer import Job
        pick = catalog.Pick("plundergear-widget-parts", "Desktop widget parts", "What the desktop widget needs",
                            "packages", [("pacman", names[0])], extra=names[1:])
        e = Entry(key="plundergear-widget-parts", name="Desktop widget parts", pick=pick,
                  icon_name="utilities-system-monitor")
        job = Job("install", e, SourceRef("pacman", names[0]))
        self.cargo.installer.add(job)
        return job

    def _wait_job(self, job):
        if job.state in ("waiting", "running"):
            return True
        self.busy = False
        self._sensitive(True)
        if job.state != "done":
            self._say("The install did not finish - nothing was put on the desktop.", "warn-text")
            return False
        self.need = []
        self.go.set_label(tr("Put it on the desktop"))
        self._place()
        return False

    def _place(self):
        card, gpu_name, nth, _t = self.choice
        style, anchor = self.style, self.anchor
        cooling = self.cooling_sw is not None and self.cooling_sw.get_active()

        def work():
            gpu = dw.gpu_index(gpu_name, nth) if card == "gpu" else 0
            ok, err = dw.place(card, style, anchor, gpu, gpu_name)
            if ok and cooling:
                ok, err = dw.place("cooling", style, anchor)
            return ok, err
        self._run("Putting it on the desktop…", work, "It is on your desktop.")


class WidgetsWindow(DeckWindow):
    """Deck -> Right now -> Widgets: the same as Desktop > Widgets, over the main window."""

    def __init__(self, parent, gpus: List[str], cargo=None, switch_on_drivetemp: Optional[Callable[[], bool]] = None):
        super().__init__(parent, "Desktop widgets", 940)
        # all of it scrolls (the window is tall with the pictures)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_overlay_scrolling(False)
        scroll.get_style_context().add_class("settings-scroll")
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(820)
        scroll.set_min_content_height(660)
        self.view = WidgetsView(gpus, cargo, switch_on_drivetemp)
        scroll.add(self.view.widget)
        self.body.pack_start(scroll, True, True, 0)
        self.show_all()
