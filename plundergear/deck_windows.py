# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Deck's two detail windows: the network addresses (the public address stays hidden until asked
for - only then is the internet asked) and every drive's live numbers side by side."""

import os
import threading
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from plundergear import monitor  # noqa: E402
from plundergear.sysinfo import human_size  # noqa: E402

HIDDEN = "•••.•••.•••.•••"


def _label(text, css="", xalign=0.0, selectable=False, wrap=False):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    lbl.set_selectable(selectable)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lbl


def _rate(b: float) -> str:
    for unit, size in (("GB/s", 1e9), ("MB/s", 1e6), ("KB/s", 1e3)):
        if b >= size:
            v = b / size
            return f"{v:.1f} {unit}" if v < 100 else f"{v:.0f} {unit}"
    return f"{b:.0f} B/s"


class DeckWindow(Gtk.Window):
    """A frameless window over the main one: title + Close on top, the body under it. Esc closes."""

    def __init__(self, parent: Optional[Gtk.Window], title: str, width: int):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        if parent:
            self.set_transient_for(parent)
        self.set_modal(True)
        self.set_decorated(False)
        self.set_titlebar(Gtk.Box())
        self.get_style_context().add_class("notes-window")
        self.set_default_size(width, -1)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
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
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.body.get_style_context().add_class("notes-main")
        outer.pack_start(self.body, True, True, 0)


def _section(title: str) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    box.get_style_context().add_class("card")
    box.pack_start(_label(title, "card-title"), False, False, 0)
    return box


def _rows(box: Gtk.Box, rows) -> None:
    grid = Gtk.Grid(column_spacing=24, row_spacing=8)
    for i, (k, v) in enumerate(rows):
        grid.attach(_label(k, "card-note"), 0, i, 1, 1)
        grid.attach(_label(v or "—", "card-value-sm", selectable=True), 1, i, 1, 1)
    box.pack_start(grid, False, False, 0)


class NetworkWindow(DeckWindow):
    def __init__(self, parent):
        super().__init__(parent, "Network", 620)
        self.body.pack_start(_label("Looking at the connection…", "page-sub"), False, False, 0)
        self.show_all()
        threading.Thread(target=lambda: GLib.idle_add(self._fill, monitor.network_details()),
                         daemon=True).start()

    def _fill(self, n):
        for c in self.body.get_children():
            self.body.remove(c)
        # the internet address: hidden until asked for
        pub = _section("ON THE INTERNET")
        line = Gtk.Box(spacing=14)
        self.pub_lbl = _label(HIDDEN, "stat-val", selectable=True)
        line.pack_start(self.pub_lbl, False, False, 0)
        self.pub_btn = Gtk.Button(label="Show")
        self.pub_btn.get_style_context().add_class("chip")
        self.pub_btn.connect("clicked", self._toggle_public)
        line.pack_end(self.pub_btn, False, False, 0)
        pub.pack_start(line, False, False, 0)
        pub.pack_start(_label(("Your public address, hidden so it doesn't show on a stream. Show asks api.ipify.org "
                               "once."),
                              "card-note", wrap=True), False, False, 0)
        self.body.pack_start(pub, False, False, 0)
        self.public: Optional[str] = None

        lan = _section("AT HOME (LOCAL NETWORK)")
        rows = []
        for ip, prefix, mask, net, bcast, dyn in n.get("v4", []):
            rows += [("Address", ip), ("Subnet mask", f"{mask}  (/{prefix})"), ("Network", net),
                     ("Broadcast", bcast), ("Got it from", "the router (DHCP)" if dyn else "set by hand")]
        if not rows:
            rows.append(("Address", "not connected"))
        rows += [("Gateway (router)", n.get("gateway", "")), ("DNS servers", "  ".join(n.get("dns", [])))]
        for a in n.get("v6", []):
            rows.append(("IPv6", a))
        _rows(lan, rows)
        self.body.pack_start(lan, False, False, 0)

        conn = _section("THE CONNECTION")
        rows = [("Type", n.get("type", "")), ("Network card", n.get("iface", "")),
                ("Link speed", n.get("speed", ""))]
        if n.get("ssid"):
            rows += [("Wi-Fi network", n["ssid"]), ("Signal", n.get("signal", ""))]
        rows += [("MAC address", n.get("mac", "")), ("MTU", str(n.get("mtu") or "")),
                 ("Computer name", n.get("hostname", ""))]
        _rows(conn, rows)
        self.body.pack_start(conn, False, False, 0)
        self.body.show_all()
        return False

    def _toggle_public(self, _b):
        if self.pub_lbl.get_text() != HIDDEN:
            self.pub_lbl.set_text(HIDDEN)
            self.pub_btn.set_label("Show")
            return
        if self.public:
            self.pub_lbl.set_text(self.public)
            self.pub_btn.set_label("Hide")
            return
        self.pub_btn.set_sensitive(False)
        self.pub_btn.set_label("Asking…")

        def work():
            ip = monitor.public_ip()
            GLib.idle_add(self._got_public, ip)
        threading.Thread(target=work, daemon=True).start()

    def _got_public(self, ip):
        self.pub_btn.set_sensitive(True)
        if not ip:
            self.pub_btn.set_label("Try again")
            self.pub_lbl.set_text(HIDDEN)
            return False
        self.public = ip
        self.pub_lbl.set_text(ip)
        self.pub_btn.set_label("Hide")
        return False


class DrivesWindow(DeckWindow):
    """Every drive at once, live: a graph of the last minute (reading / writing), speed, how busy,
    temperature (the kernel's sensor, else the drive's SMART through UDisks2), totals since start."""
    COLS = ("Reading", "Writing", "Busy", "Temperature", "Read since start", "Written since start")

    def __init__(self, parent, switch_on_temps: Optional[Callable[[], bool]] = None):
        super().__init__(parent, "All drives", 1120)
        from plundergear.deck_page import Spark
        from plundergear import theme
        self.sampler = monitor.DiskSampler()
        self.sampler.sample()
        self.rows: List[List[Gtk.Label]] = []
        self.sparks = []
        self.badges = []
        self.smart: dict = {}           # /dev/sdX -> health dict (UDisks2)
        acc, warn = theme.P["accent"], theme.P["warn"]
        for d in self.sampler.disks:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            card.get_style_context().add_class("card")
            top = Gtk.Box(spacing=10)
            top.pack_start(_label(d.model, "card-value"), False, False, 0)
            top.pack_start(_label(f"{d.kind} · {human_size(d.size)} · /dev/{d.name}", "card-note"), False, False, 0)
            badge = _label("", "src-tag")
            badge.set_no_show_all(True)
            top.pack_end(badge, False, False, 0)
            self.badges.append(badge)
            card.pack_start(top, False, False, 0)
            body = Gtk.Box(spacing=18)
            graph = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            graph.set_size_request(300, -1)
            sp = Spark(("accent", "warn"), None, height=92)
            graph.pack_start(sp, True, True, 0)
            legend = Gtk.Label(xalign=0)
            legend.set_markup(f'<span foreground="{acc}">●</span>  reading      '
                              f'<span foreground="{warn}">●</span>  writing      the last minute')
            legend.get_style_context().add_class("card-note")
            graph.pack_start(legend, False, False, 0)
            body.pack_start(graph, False, False, 0)
            self.sparks.append(sp)
            grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
            vals = []
            for i, cap in enumerate(self.COLS):
                cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                cell.get_style_context().add_class("stat-cell")
                cell.pack_start(theme.stat_caption(_label(cap.upper(), "card-title stat-cap")), True, True, 0)
                v = _label("—", "stat-val")
                v.set_width_chars(9)
                cell.pack_start(v, False, False, 0)
                grid.attach(cell, i % 3, i // 3, 1, 1)
                vals.append((cell, v))
            body.pack_start(grid, True, True, 0)
            card.pack_start(body, False, False, 0)
            self.body.pack_start(card, False, False, 0)
            self.rows.append(vals)
        if not self.sampler.disks:
            self.body.pack_start(_label("No drives found.", "page-sub"), False, False, 0)
        self.switch_on_temps = switch_on_temps
        self.temp_row = Gtk.Box(spacing=14)
        self.temp_note = _label("Temperature shows when the drive tells it.", "card-note", wrap=True)
        self.temp_row.pack_start(self.temp_note, True, True, 0)
        self.temp_btn = Gtk.Button(label="Show SATA temperatures")
        self.temp_btn.get_style_context().add_class("chip")
        self.temp_btn.set_valign(Gtk.Align.CENTER)
        self.temp_btn.set_no_show_all(True)
        self.temp_btn.connect("clicked", self._switch_on)
        self.temp_row.pack_end(self.temp_btn, False, False, 0)
        self.body.pack_start(self.temp_row, False, False, 0)
        self._switching = False
        self._timer = GLib.timeout_add(1000, self._tick)
        self._smart_timer = GLib.timeout_add_seconds(30, self._read_smart)
        self.connect("destroy", lambda *_: (GLib.source_remove(self._timer), GLib.source_remove(self._smart_timer)))
        self._read_smart()
        self._tick()
        self.show_all()

    def _read_smart(self):
        def work():
            from plundergear import holds
            try:
                ds = holds.read_disks()
                holds.read_health(ds)
                res = {d.path: d.health for d in ds}
            except Exception:
                res = {}
            GLib.idle_add(self._got_smart, res)
        threading.Thread(target=work, daemon=True).start()
        return True

    def _got_smart(self, res):
        self.smart = res
        for d, badge in zip(self.sampler.disks, self.badges):
            ok = (res.get(f"/dev/{d.name}") or {}).get("ok")
            if ok is None:
                badge.hide()
                continue
            badge.set_text("HEALTHY" if ok else "PROBLEM")
            ctx = badge.get_style_context()
            ctx.remove_class("src-tag-on")
            ctx.remove_class("src-tag-warn")
            ctx.add_class("src-tag-on" if ok else "src-tag-warn")
            badge.show()
        self._temp_hint()
        return False

    def _temp_of(self, d):
        if d.temp is not None:
            return d.temp
        return (self.smart.get(f"/dev/{d.name}") or {}).get("temp")

    def _temp_hint(self):
        """The drivetemp button only when a SATA drive tells its temperature nowhere (kernel nor SMART)."""
        blind = [d for d in self.sampler.disks if d.kind in ("Hard disk", "SSD") and self._temp_of(d) is None]
        loaded = os.path.isdir("/sys/module/drivetemp")
        if blind and not loaded and self.switch_on_temps and not self._switching:
            self.temp_note.set_text(("A SATA drive shows its temperature only with the kernel's drivetemp on. It "
                                     "stays on after a restart."))
            self.temp_btn.show()
        elif blind and loaded:
            self.temp_btn.hide()
            self.temp_note.set_text(", ".join(d.model for d in blind) + " doesn't tell its temperature.")
        else:
            self.temp_btn.hide()
            self.temp_note.set_text("Temperature shows when the drive tells it.")

    def _switch_on(self, b):
        if self.switch_on_temps and self.switch_on_temps():
            self._switching = True
            b.set_sensitive(False)
            b.set_label("Switching on…")

    @staticmethod
    def _set(cell_val, text, level="stat-plain"):
        cell, lbl = cell_val
        if lbl.get_text() != text:
            lbl.set_text(text)
        ctx = cell.get_style_context()
        for c in ("stat-ok", "stat-warn", "stat-hot", "stat-plain"):
            if c != level and ctx.has_class(c):
                ctx.remove_class(c)
        if not ctx.has_class(level):
            ctx.add_class(level)

    def _tick(self):
        for d, vals in zip(self.sampler.sample(), self.rows):
            self._set(vals[0], _rate(d.read))
            self._set(vals[1], _rate(d.write))
            self._set(vals[2], f"{d.busy:.0f}%", "stat-warn" if d.busy >= 80 else "stat-plain")
            t = self._temp_of(d)
            warn, hot = (50, 60) if d.kind == "Hard disk" else (65, 75)
            self._set(vals[3], "—" if t is None else f"{t:.0f} °C",
                      "stat-plain" if t is None else "stat-hot" if t >= hot else "stat-warn" if t >= warn else "stat-ok")
            self._set(vals[4], human_size(d.read_total))
            self._set(vals[5], human_size(d.write_total))
        for d, sp in zip(self.sampler.disks, self.sparks):
            sp.push(d.read, d.write)
        if self._switching and os.path.isdir("/sys/module/drivetemp"):
            self._switching = False                     # the job loaded it: say what came of it
            GLib.timeout_add(1500, lambda: (self._temp_hint(), False)[1])
        return True
