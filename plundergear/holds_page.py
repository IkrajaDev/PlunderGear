# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Holds page: every drive, its parts on a coloured bar and in a list, and what can be done with them.

Like KDE Partition Manager: changes (new table, new part, format, resize / move, rename, delete,
mount at every start, check) wait in a list and the bar shows the drive as it will be; Apply runs
them in one go (one password). Mount / unmount / unlock / lock / open / safely remove happen at once.
The running system's own parts are shown with a lock and are never changed.
"""

import math
import os
import re
import threading
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from plundergear.attempt import attempt
from plundergear import dialogs  # noqa: E402
from plundergear.dialogs import no_wheel
from plundergear import holds  # noqa: E402
from plundergear import reflow  # noqa: E402
from plundergear.holds import MiB, GiB, Disk, Free, Op, Part, Plan  # noqa: E402
from plundergear.cargo_index import Entry, SourceRef  # noqa: E402
from plundergear.installer import Job  # noqa: E402
from plundergear.i18n import tr  # noqa: E402

KIND_NAME = {"nvme": "NVMe SSD", "ssd": "SSD", "hdd": "Hard disk", "usb": "USB drive", "sd": "Memory card",
             "disk": "Drive"}
KIND_ICON = {"nvme": "drive-harddisk-solidstate-symbolic", "ssd": "drive-harddisk-solidstate-symbolic",
             "hdd": "drive-harddisk-symbolic", "usb": "drive-removable-media-symbolic",
             "sd": "media-flash-symbolic", "disk": "drive-harddisk-symbolic"}



class _WrapRow(Gtk.FlowBox):
    """A row of buttons that wraps onto a second line when the window is narrow (pack_start like a Box)."""

    def __init__(self):
        super().__init__()
        self.set_selection_mode(Gtk.SelectionMode.NONE)
        self.set_homogeneous(False)
        self.set_max_children_per_line(12)
        self.set_column_spacing(8)
        self.set_row_spacing(8)
        self.set_halign(Gtk.Align.START)

    def pack_start(self, w, *_a):
        ch = Gtk.FlowBoxChild()
        ch.set_can_focus(False)
        ch.add(w)
        self.add(ch)

def _label(text, css="", wrap=False, xalign=0.0, ellipsize=False, width=0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
    if width:
        lbl.set_size_request(width, -1)
        lbl.set_width_chars(1)
    return lbl


def _button(text, css="accent", cb=None, sensitive=True, tip="") -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.set_sensitive(sensitive)
    if tip:
        b.set_tooltip_text(tip)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def _card(*classes, vertical=True, spacing=10) -> Gtk.Box:
    from plundergear import reflow
    return reflow.card_box(classes, vertical, spacing)


def _rgb(hexcol: str):
    h = hexcol.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _round_rect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _seg_key(s) -> str:
    return s.key if isinstance(s, Part) else f"free:{s.start}"


# --- the coloured bar ----------------------------------------------------------------------------

class DiskBar(Gtk.DrawingArea):
    """The drive as one bar: each part in its file system's colour (how full it is darker), free space
    dim; click picks one. Tiny parts get a minimum width so they can still be clicked."""

    MIN_W = 14

    def __init__(self, on_pick: Callable[[str], None]):
        super().__init__()
        self.set_size_request(-1, 64)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._press)
        self.on_pick = on_pick
        self.segs: List = []
        self.picked = ""
        self.boxes = []

    def show(self, segs: List, picked: str):
        self.segs, self.picked = segs, picked
        self.queue_draw()

    def _layout(self, width: float):
        if not self.segs:
            return []
        total = sum(s.size for s in self.segs) or 1
        gap = 4
        avail = width - gap * (len(self.segs) - 1)
        widths = [max(self.MIN_W, avail * s.size / total) for s in self.segs]
        over = sum(widths) - avail
        if over > 0:                    # take the minimum widths back from the big ones
            big = [i for i, w in enumerate(widths) if w > self.MIN_W * 3]
            share = sum(widths[i] for i in big) or 1
            for i in big:
                widths[i] -= over * widths[i] / share
        out, x = [], 0.0
        for s, w in zip(self.segs, widths):
            out.append((s, x, w))
            x += w + gap
        return out

    def _draw(self, w, cr):
        width, height = w.get_allocated_width(), w.get_allocated_height()
        self.boxes = self._layout(width)
        for s, x, bw in self.boxes:
            sel = _seg_key(s) == self.picked
            y, h = 4, height - 8
            if isinstance(s, Free):
                cr.set_source_rgba(1, 1, 1, 0.05)
                _round_rect(cr, x, y, bw, h, 10)
                cr.fill_preserve()
                cr.set_source_rgba(0.5, 0.64, 0.61, 0.35)
                cr.set_line_width(1.2)
                cr.set_dash([4, 4])
                cr.stroke()
                cr.set_dash([])
            else:
                col = _rgb(holds.FS_COLOUR.get(s.shown_fs, holds.FS_COLOUR[""]))
                cr.set_source_rgba(*col, 0.30)
                _round_rect(cr, x, y, bw, h, 10)
                cr.fill()
                if s.used and s.size:                       # how full
                    fw = bw * min(1.0, s.used / s.size)
                    cr.save()
                    _round_rect(cr, x, y, bw, h, 10)
                    cr.clip()
                    cr.set_source_rgba(*col, 0.75)
                    cr.rectangle(x, y, fw, h)
                    cr.fill()
                    cr.restore()
                if s.new or s.changed:
                    cr.set_source_rgba(0.94, 0.71, 0.16, 0.9)
                    cr.set_line_width(2)
                    cr.set_dash([6, 3])
                    _round_rect(cr, x + 1, y + 1, bw - 2, h - 2, 9)
                    cr.stroke()
                    cr.set_dash([])
            if sel:
                cr.set_source_rgba(0.13, 0.83, 0.67, 1)
                cr.set_line_width(2.5)
                _round_rect(cr, x + 1.25, y - 2.75, bw - 2.5, h + 5.5, 11)
                cr.stroke()
            # name + size when it fits
            if bw > 70:
                name = tr("Free space") if isinstance(s, Free) else (s.shown_label or os.path.basename(s.path))
                cr.set_source_rgba(0.92, 0.96, 0.95, 0.95 if not isinstance(s, Free) else 0.6)
                lay = self.create_pango_layout(f"<b>{GLib.markup_escape_text(name)}</b>\n{holds.gib(s.size)}")
                lay.set_markup(f"<b>{GLib.markup_escape_text(name)}</b>\n{holds.gib(s.size)}", -1)
                lay.set_alignment(Pango.Alignment.CENTER)
                lay.set_width(int((bw - 12) * Pango.SCALE))
                lay.set_ellipsize(Pango.EllipsizeMode.END)
                _tw, th = lay.get_pixel_size()
                cr.move_to(x + 6, y + (h - th) / 2)
                from gi.repository import PangoCairo
                PangoCairo.show_layout(cr, lay)
        return False

    def _press(self, _w, ev):
        for s, x, bw in self.boxes:
            if x <= ev.x <= x + bw:
                self.on_pick(_seg_key(s))
                return True
        return False


# --- the resize / move editor ------------------------------------------------------------------

class RoomBar(Gtk.DrawingArea):
    """The room a part may use (free space before + itself + free space after). Drag the middle to move
    it, the edges to resize it. Works in MiB."""

    def __init__(self, lo: int, hi: int, start: int, size: int, min_size: int, max_size: int, can_move: bool,
                 on_change: Callable[[int, int], None], colour: str):
        super().__init__()
        self.set_size_request(560, 70)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                        Gdk.EventMask.POINTER_MOTION_MASK)
        self.lo, self.hi = lo, hi
        self.start, self.size = start, size
        self.min_size, self.max_size = min_size, max_size
        self.can_move = can_move
        self.on_change = on_change
        self.colour = colour
        self.used = 0
        self.drag = None
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._press)
        self.connect("button-release-event", lambda *_: setattr(self, "drag", None))
        self.connect("motion-notify-event", self._motion)

    def set(self, start, size):
        self.start, self.size = start, size
        self.queue_draw()

    def _x(self, mib, width):
        return 8 + (width - 16) * (mib - self.lo) / max(1, self.hi - self.lo)

    def _mib(self, x, width):
        return self.lo + (x - 8) * (self.hi - self.lo) / max(1, width - 16)

    def _draw(self, w, cr):
        width, height = w.get_allocated_width(), w.get_allocated_height()
        cr.set_source_rgba(1, 1, 1, 0.05)
        _round_rect(cr, 8, 10, width - 16, height - 20, 10)
        cr.fill()
        x0, x1 = self._x(self.start, width), self._x(self.start + self.size, width)
        col = _rgb(self.colour)
        cr.set_source_rgba(*col, 0.45)
        _round_rect(cr, x0, 10, max(6, x1 - x0), height - 20, 10)
        cr.fill()
        if self.used:                                        # what's in use, darker, from the part's start
            xu = min(x1, self._x(self.start + self.used, width))
            cr.save()
            _round_rect(cr, x0, 10, max(6, x1 - x0), height - 20, 10)
            cr.clip()
            cr.set_source_rgba(*col, 0.9)
            cr.rectangle(x0, 10, xu - x0, height - 20)
            cr.fill()
            cr.restore()
        cr.set_source_rgba(0.13, 0.83, 0.67, 1)
        for x in (x0, x1):                                   # the handles
            _round_rect(cr, x - 4, 4, 8, height - 8, 4)
            cr.fill()
        return False

    def _press(self, w, ev):
        width = w.get_allocated_width()
        x0, x1 = self._x(self.start, width), self._x(self.start + self.size, width)
        if abs(ev.x - x0) < 10 and self.can_move:
            self.drag = ("left", ev.x, self.start, self.size)
        elif abs(ev.x - x1) < 10:
            self.drag = ("right", ev.x, self.start, self.size)
        elif x0 < ev.x < x1 and self.can_move:
            self.drag = ("move", ev.x, self.start, self.size)
        return True

    def _motion(self, w, ev):
        if not self.drag:
            return False
        width = w.get_allocated_width()
        what, x, s0, z0 = self.drag
        d = int(self._mib(ev.x, width) - self._mib(x, width))
        if what == "move":
            s = max(self.lo, min(self.hi - z0, s0 + d))
            self.on_change(s, z0)
        elif what == "right":
            z = max(self.min_size, min(self.max_size, self.hi - s0, z0 + d))
            self.on_change(s0, z)
        else:
            end = s0 + z0
            s = max(self.lo, min(end - self.min_size, s0 + d))
            z = min(self.max_size, end - s)
            s = end - z
            self.on_change(s, z)
        return True


# --- the dialog shell ---------------------------------------------------------------------------

CHECK_INFO = {
    "ext4": "Finds and repairs file system errors (e2fsck). Unmounted while it runs. Your files stay.",
    "btrfs": ("Checks every block against its checksum (btrfs scrub) and the structure. Repairs only from a second "
              "copy, if there is one. Your files stay."),
    "xfs": "Finds and repairs file system errors (xfs_repair). Unmounted while it runs.",
    "ntfs": "Fixes common Windows file system errors (ntfsfix); Windows does a full check at its next start.",
    "exfat": "Finds and repairs file system errors (fsck.exfat). Unmounted while it runs.",
    "vfat": "Finds and repairs file system errors (fsck.fat). Unmounted while it runs.",
}
CHECK_INFO["ext3"] = CHECK_INFO["ext2"] = CHECK_INFO["ext4"]


_NOISE = ("mostly harmless", "not automatically fixing", "automatically removing", "leaving filesystem unchanged",
          "differences: (offset", "no action", "would ", "fsck.fat ", "e2fsck ")
_PLAIN = [   # (words in the tool's line, plain sentence, harmless?)
    ("differences between boot sector and its backup",
     "The backup boot sector differs from the original (mostly harmless).", True),
    ("dirty bit is set", "It was not safely removed last time - files written then may be damaged.", False),
    ("free blocks count wrong", "The count of free space is wrong (harmless, quick to fix).", True),
    ("free inodes count wrong", "The count of free file entries is wrong (harmless, quick to fix).", True),
    ("was not cleanly unmounted", "It was not safely removed last time.", False),
    ("orphan", "Files deleted while in use were left half-removed.", False),
    ("bad block", "Damaged areas were found on the drive.", False),
    ("csum", "Some blocks don't match their checksum - their data is damaged.", False),
    ("checksum", "Some blocks don't match their checksum - their data is damaged.", False),
    ("is dirty", "Windows marked it as needing a check (not shut down cleanly).", False),
    ("unattached inode", "Some files lost their folder entry.", False),
    ("deleted/unused inode", "A folder points to a deleted file.", False),
]


def _plain_problems(lines: List[str]) -> List[tuple]:
    """The tool's lines as plain sentences (known ones translated, chatter left out), each once."""
    out = []
    for line in lines:
        low = line.lower()
        if any(n in low for n in _NOISE) or low.strip().startswith(("6", "7", "8", "9")) and ":" in low and "/" in low:
            continue
        hit = next(((t, h) for w, t, h in _PLAIN if w in low), None)
        item = hit or (line.strip().rstrip("."), False)
        if item not in out:
            out.append(item)
    return out or [("The tool reported a problem (see what it said).", False)]


class CheckWindow:
    """What a check did: per part a verdict, what was looked at, the problems in plain words, Repair."""

    def __init__(self, parent, results: List[dict], repair):
        from plundergear.deck_windows import DeckWindow
        rep = any(r.get("repair") for r in results)
        w = DeckWindow(parent, "Repair finished" if rep else "Check finished", 720)
        for r in results:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.get_style_context().add_class("card")
            name = (r.get("label") or os.path.basename(r.get("part", ""))) + f"  ·  {r.get('fs', '')}  ·  {r.get('part', '')}"
            card.pack_start(_label(name, "card-note"), False, False, 0)
            ok = r.get("ok")
            head = Gtk.Box(spacing=12)
            mark = _label("✓" if ok else "!", "check-verdict " + ("check-good" if ok else "check-bad"), xalign=0.5)
            mark.set_justify(Gtk.Justification.CENTER)
            head.pack_start(mark, False, False, 0)
            if r.get("repair"):
                title = "Repaired - all fine now" if ok and r.get("fixed") else ("All fine" if ok else
                                                                               "Not everything could be repaired")
            else:
                title = "No problems found" if ok else f"{len(r.get('problems') or [1])} problem" \
                    f"{'s' if len(r.get('problems') or []) > 1 else ''} found"
            if not r.get("repair") and r.get("problems"):
                n = len(_plain_problems(r["problems"]))
                title = f"{n} problem{'s' if n > 1 else ''} found"
            head.pack_start(_label(title, "hero-title"), False, False, 0)
            card.pack_start(head, False, False, 0)
            if r.get("looked"):
                card.pack_start(_label("WHAT WAS LOOKED AT", "card-title"), False, False, 0)
                for x in r["looked"]:
                    card.pack_start(_label("•  " + x, "card-note", wrap=True), False, False, 0)
            for x in r.get("fixed") or []:
                card.pack_start(_label("✓  " + x, "app-state ok", wrap=True), False, False, 0)
            if r.get("problems"):
                plain = _plain_problems(r["problems"])
                card.pack_start(_label("WHAT IS WRONG" if not r.get("repair") else "WHAT IS STILL WRONG",
                                       "card-title"), False, False, 0)
                for text, harm in plain:
                    row = Gtk.Box(spacing=10)
                    row.pack_start(_label("•", "stick-mark " + ("stick-wait" if harm else "stick-bad")), False, False, 0)
                    row.pack_start(_label(text, "card-note", wrap=True), True, True, 0)
                    card.pack_start(row, False, False, 0)
                exp = Gtk.Expander(label="What the tool said")
                exp.get_style_context().add_class("card-note")
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                box.get_style_context().add_class("stick-info")
                for x in r["problems"]:
                    lb = _label(x, "card-note check-line", wrap=True)
                    lb.set_selectable(True)
                    box.pack_start(lb, False, False, 0)
                exp.add(box)
                card.pack_start(exp, False, False, 0)
            if r.get("advice"):
                card.pack_start(_label("⚠ " + r["advice"], "clean-warn", wrap=True), False, False, 0)
            if r.get("fixable") and not r.get("repair"):
                row = Gtk.Box(spacing=12)
                row.pack_start(_label(("PlunderGear can repair this. It is unmounted while it works; your files "
                                       "stay where possible."), "card-note", wrap=True), True, True, 0)
                b = _button("Repair it", "accent big-action", cb=lambda r=r: (w.destroy(), repair(r)))
                b.set_valign(Gtk.Align.CENTER)
                row.pack_end(b, False, False, 0)
                card.pack_start(row, False, False, 0)
            w.body.pack_start(card, False, False, 0)
        w.show_all()
        w.resize(720, 1)            # as tall as its content


class Form:
    """PlunderGear's dialog look with a free body: title, sentence, any widgets, Cancel + OK."""

    def __init__(self, parent, title: str, text: str = "", ok: str = "Add to the list", danger=False):
        self.d = Gtk.Dialog(transient_for=parent, modal=True)
        self.d.set_decorated(False)
        bar = Gtk.Box()
        bar.set_size_request(-1, 0)
        self.d.set_titlebar(bar)
        self.d.set_resizable(False)
        self.d.get_style_context().add_class("po-dialog")
        area = self.d.get_content_area()
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.box.get_style_context().add_class("po-dialog-body")
        self.box.set_size_request(dialogs.screen_width(600, parent), -1)
        area.pack_start(self.box, True, True, 0)
        t = _label(title, "po-dialog-title", wrap=True)
        self.box.pack_start(t, False, False, 0)
        if text:
            tl = _label(_nobreak_paths(text), "po-dialog-text", wrap=True)
            tl.set_max_width_chars(72)          # a long sentence wraps instead of widening the dialog
            self.box.pack_start(tl, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        # the body scrolls once it would be taller than the screen (laptops; the encrypt + mount fields)
        # - title, sentence and the buttons always stay in view
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.scroll.set_overlay_scrolling(False)
        self.scroll.get_style_context().add_class("settings-scroll")
        self.scroll.set_propagate_natural_width(True)
        self._max_h = self._max_body_height(parent)
        self.scroll.add(self.body)
        self.box.pack_start(self.scroll, True, True, 4)
        self.error = _label("", "bad", wrap=True)
        self.error.set_no_show_all(True)
        self.box.pack_start(self.error, False, False, 0)
        btns = Gtk.Box(spacing=10, homogeneous=True)
        btns.set_margin_top(10)
        cancel = Gtk.Button(label="Cancel")
        cancel.get_style_context().add_class("po-dialog-cancel")
        cancel.connect("clicked", lambda *_: self.d.response(Gtk.ResponseType.CANCEL))
        self.ok = Gtk.Button(label=ok)
        self.ok.get_style_context().add_class("danger" if danger else "accent")
        self.ok.connect("clicked", lambda *_: self.d.response(Gtk.ResponseType.OK))
        btns.pack_start(cancel, True, True, 0)
        btns.pack_start(self.ok, True, True, 0)
        self.box.pack_start(btns, False, False, 0)
        self.check: Optional[Callable[[], str]] = None

    @staticmethod
    def _max_body_height(parent) -> int:
        """Screen work area height minus the dialog's title, text and buttons."""
        try:
            h = dialogs.workarea(parent)[1]
        except Exception:
            h = 720
        return max(150, h - 300)

    def field(self, title: str, widget: Gtk.Widget, note: str = "") -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(_label(title, "card-title"), False, False, 0)
        box.pack_start(widget, False, False, 0)
        if note:
            box.pack_start(_label(note, "card-note", wrap=True), False, False, 0)
        self.body.pack_start(box, False, False, 0)
        return box

    def _first_focus(self):
        """The first empty text field gets the keyboard (a password can be typed at once), else OK."""
        def find(w):
            if isinstance(w, Gtk.Entry) and not isinstance(w, Gtk.SpinButton) and w.get_visible() \
                    and not w.get_text():
                return w
            if isinstance(w, Gtk.Container):
                for c in w.get_children():
                    r = find(c)
                    if r is not None:
                        return r
            return None
        (find(self.body) or self.ok).grab_focus()
        return False

    def fit(self, *_):
        """Body as tall as its content at the dialog's real width (wrapped text measured at that width,
        not at its narrowest - that left a big gap), at most the screen; it scrolls beyond that."""
        w = self.body.get_allocated_width()
        if w <= 1:
            w = self.box.get_allocated_width() or 600
        _, nat = self.body.get_preferred_height_for_width(w)
        h = max(40, min(nat, self._max_h))
        if self.scroll.get_min_content_height() != h:
            self.scroll.set_min_content_height(-1)
            self.scroll.set_max_content_height(h)
            self.scroll.set_min_content_height(h)
        return False

    def run(self) -> bool:
        self.body.connect("size-allocate", lambda *_: GLib.idle_add(self.fit))
        self.scroll.set_min_content_height(min(400, self._max_h))
        self.scroll.set_max_content_height(self._max_h)
        self.d.show_all()
        GLib.idle_add(self._first_focus)
        while True:
            resp = self.d.run()
            if resp != Gtk.ResponseType.OK:
                self.d.destroy()
                return False
            err = self.check() if self.check else ""
            if not err:
                self.d.hide()
                return True
            self.error.set_text(err)
            self.error.show()

    def destroy(self):
        self.d.destroy()


def _entry(text="", placeholder="", password=False, width=0) -> Gtk.Entry:
    e = Gtk.Entry()
    e.set_text(text)
    e.set_placeholder_text(placeholder)
    if password:
        e.set_visibility(False)
        e.set_input_purpose(Gtk.InputPurpose.PASSWORD)
    e.get_style_context().add_class("holds-entry")
    if width:
        e.set_width_chars(width)
    return e


MIB_GB = MiB / 1000 ** 3      # the size boxes show decimal GB (like every size in the app); plans work in MiB


def _gb(mib: int) -> float:
    return mib * MIB_GB


def _mib(spin: Gtk.SpinButton) -> int:
    return int(round(spin.get_value() / MIB_GB))


def _when_text(pr: dict) -> str:
    """', mounted at X at every start' - or for a password-encrypted part: opened there when clicked."""
    if pr.get("encrypt") and pr.get("unlock") != "key":
        return f", opens at {pr['mountpoint']} when clicked (asks the password)"
    return f", mounted at {pr['mountpoint']} at every start"


def _spin_output(spin):
    spin.set_text(f"{spin.get_value():.2f}")
    return True


def _spin_input(spin, _value):
    """Only a typed comma becomes a dot; GTK reads the number itself (PyGObject can't hand one back from here)."""
    if "," in spin.get_text():
        spin.set_text(spin.get_text().replace(",", "."))
    return 0


def _pname(p) -> str:
    """'Windows (nvme1n1p2)' - the label people know, and the part's name."""
    base = os.path.basename(p.path) if not getattr(p, "new", False) else "new part"
    lab = p.shown_label
    return f"{lab} ({base})" if lab and base != "new part" else (lab or base)


def _nobreak_paths(text: str) -> str:
    """No line break inside /dev/sda or /mnt/games (Pango may break after a slash)."""
    return re.sub(r"(?<=/)(?=[\w.-])", "\u2060", text)


def _gib_spin(value_mib: int, lo_mib: int, hi_mib: int) -> Gtk.SpinButton:
    adj = Gtk.Adjustment(value=_gb(value_mib), lower=_gb(lo_mib), upper=_gb(max(lo_mib, hi_mib)),
                         step_increment=1, page_increment=10)
    s = Gtk.SpinButton(adjustment=adj, digits=2)
    no_wheel(s)
    # a dot like every size text in the app (the locale would show "17,18" next to "17.2 GB");
    # typing a comma still works
    s.connect("output", _spin_output)
    s.connect("input", _spin_input)
    s.get_style_context().add_class("holds-entry")
    return s


def _fs_picker(current: str, allow_swap=True) -> (Gtk.Widget, Callable[[], str]):
    """File system cards: name + one plain line each."""
    flow = Gtk.FlowBox()
    flow.set_selection_mode(Gtk.SelectionMode.NONE)
    flow.set_max_children_per_line(4)
    flow.set_min_children_per_line(2)
    flow.set_homogeneous(True)
    flow.set_row_spacing(8)
    flow.set_column_spacing(8)
    chosen = [current]
    buttons = {}

    def pick(k):
        chosen[0] = k
        for kk, b in buttons.items():
            ctx = b.get_style_context()
            (ctx.add_class if kk == k else ctx.remove_class)("po-choice-on")

    for k, name, text in holds.FILESYSTEMS:
        if k == "swap" and not allow_swap:
            continue
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("po-choice")
        b.get_style_context().add_class("fs-choice")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top = Gtk.Box(spacing=6)
        dot = _label("●", "")
        dot.override_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(*_rgb(holds.FS_COLOUR.get(k, "#888888")), 1))
        top.pack_start(dot, False, False, 0)
        top.pack_start(_label(name, "po-choice-title"), False, False, 0)
        inner.pack_start(top, False, False, 0)
        sub = _label(text, "po-choice-text", wrap=True)
        sub.set_max_width_chars(16)
        inner.pack_start(sub, False, False, 0)
        b.add(inner)
        b.connect("clicked", lambda _b, k=k: pick(k))
        buttons[k] = b
        flow.add(b)
    pick(current if current in buttons else "btrfs")
    return flow, lambda: chosen[0]


# --- the page ------------------------------------------------------------------------------------

class HoldsPage:
    def __init__(self, cargo):
        self.cargo = cargo                  # its installer runs Apply (one queue, one password)
        if not hasattr(cargo, "finished_hooks"):
            cargo.finished_hooks = []
        cargo.finished_hooks.append(self._job_done)
        self.disks: List[Disk] = []
        self.plan = Plan()
        self.picked_disk = ""
        self.picked = ""                    # a segment key on the picked drive
        self.busy = ""                      # an at-once action running ("Mounting…")
        self.message = ("", "")             # (text, css) under the action buttons
        self._sig = ""
        self.loaded = False

        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.widget.set_overlay_scrolling(False)
        self.widget.get_style_context().add_class("settings-scroll")
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for side in ("top", "bottom", "start", "end"):
            getattr(outer, f"set_margin_{side}")(28 if side in ("top", "bottom") else 32)
        self.widget.add(outer)
        head = Gtk.Box(spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.title_lbl = _label("Holds", "page-title")
        self.sub_lbl = _label("Partitions, mounting, repairs and boot sticks", "page-sub")
        titles.pack_start(self.title_lbl, False, False, 0)
        titles.pack_start(self.sub_lbl, False, False, 0)
        head.pack_start(titles, True, True, 0)
        head.pack_end(_button("Refresh", "chip", cb=self.reload), False, False, 0)
        outer.pack_start(head, False, False, 0)
        self.tabs_row = Gtk.Box(spacing=8)          # the sidebar section's tabs go here (Drives / Health)
        self.tabs_row.set_no_show_all(True)
        outer.pack_start(self.tabs_row, False, False, 0)
        self.drives = Gtk.FlowBox()
        self.drives.set_selection_mode(Gtk.SelectionMode.NONE)
        self.drives.set_max_children_per_line(4)
        self.drives.set_min_children_per_line(1)
        self.drives.set_homogeneous(True)
        self.drives.set_row_spacing(10)
        self.drives.set_column_spacing(10)
        outer.pack_start(self.drives, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.pack_start(self.body, False, False, 0)
        self._outer = outer
        self.bar = DiskBar(self._pick)
        cargo.listeners.append(self._jobs_changed)
        self._stale = False
        self.widget.connect("map", self._on_map)
        self._was_running = False
        self.applying: Optional[Plan] = None     # the plan Apply is working on
        self.reload()
        # a USB stick plugged in / a drive mounted elsewhere: look again (cheap check, every 3 s while shown)
        GLib.timeout_add_seconds(3, self._watch)
        holds.HEALTH_HOOKS.append(lambda: self.loaded and self.reload() and False)

    # -- reading
    def _signature(self) -> str:
        try:
            with open("/proc/partitions") as f:
                a = f.read()
            with open("/proc/self/mounts") as f:
                b = f.read()
            return str(hash(a + b))
        except OSError:
            return ""

    def _watch(self) -> bool:
        if self.widget.get_mapped() and not self._apply_running():
            sig = self._signature()
            if sig != self._sig:
                self.reload()
        return True

    def reload(self):
        self._sig = self._signature()

        def work():
            ds = attempt([], holds.read_disks)
            attempt(None, holds.read_health, ds)
            GLib.idle_add(self._loaded, ds)
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, ds):
        self.disks = ds
        self.loaded = True
        if not any(d.path == self.picked_disk for d in ds):
            self.picked_disk = ds[0].path if ds else ""
            # first look: a drive that isn't the system's, if there is one
            for d in ds:
                if not d.system:
                    self.picked_disk = d.path
                    break
            self.picked = ""
        # ops for drives that are gone are dropped (a USB stick pulled)
        paths = {d.path for d in ds}
        self.plan.ops = [o for o in self.plan.ops if o.disk in paths]
        self._redraw()
        demo = os.environ.pop("PLUNDERGEAR_HOLDS_DEMO", "")
        if demo:
            GLib.timeout_add(400, self._demo, demo)
        return False

    def _demo(self, what: str):
        """dev aid (screenshots): PLUNDERGEAR_HOLDS_DEMO=plan|create|format|resize|atstart|unlock|apply on the first
        drive that isn't the system's. Only fills the waiting list / opens a dialog - nothing is applied."""
        d = next((x for x in self.disks if not x.system), None)
        if d is None or not d.parts:
            return False
        p = d.parts[0]
        self.picked_disk, self.picked = d.path, p.key
        if what in ("plan", "create", "apply"):
            half = p.size // 2 // MiB * MiB
            self.plan.add(Op("resize", d.path, p.key, {"start": p.start, "size": half, "fstype": p.shown_fs},
                             text=f"{_pname(p)}: {holds.gib(p.size)} → {holds.gib(half)}"))
            key = self.plan.new_key()
            pr = {"fs": "ext4", "label": "Backup", "start": p.start + half, "size": 200 * GiB,
                  "mountpoint": "/mnt/backup"}
            self.plan.add(Op("create", d.path, key, pr, text=self._create_text(d, pr)))
            self.plan.add(Op("format", d.path, key, {"fs": "ntfs", "label": "Shared"},
                             text="new part: format as NTFS “Shared”", loses="everything on the new part"))
            self.picked = key
            self._redraw()
            if what == "create":
                prev = next(x for x in self._preview() if x.path == d.path)
                free = [s for s in prev.layout() if isinstance(s, Free)]
                if free:
                    self._create(prev, free[-1])
            elif what == "apply":
                from plundergear import dialogs
                dialogs.ask(self._parent(), None, "Apply 3 changes?", ("Everything on the new part is lost. "
                                                                       "/mnt/hdd is unmounted first. Keep the "
                                                                       "computer on while it works."),
                            ok="Apply", danger=True)
        elif what == "format":
            self._redraw()
            self._format(d, p)
        elif what == "resize":
            self._redraw()
            self._resize(d, p)
        elif what == "atstart":
            self._redraw()
            self._at_start(d, p)
        return False

    def _apply_running(self) -> bool:
        inst = self.cargo.installer
        return any(j.action == "holds" for j in inst.waiting() + ([inst.current] if inst.current else []))

    def _jobs_changed(self):
        running = self._apply_running()
        if self._was_running and not running:
            self.applying = None
            holds.forget_password_check()
            self.reload()
        self._was_running = running
        if not self.loaded:
            return
        if self.widget.get_mapped():
            self._redraw()
        else:
            # not on screen: built when it is shown (VM round 12-06: every queue change - e.g. the program list
            # loading in the background - rebuilt the hidden Drives page, 1.5-4 s of frozen UI on Manjaro)
            self._stale = True

    def _on_map(self, *_a):
        if self._stale and self.loaded:
            self._stale = False
            self._redraw()

    # -- drawing
    def _preview(self) -> List[Disk]:
        # while Apply works the page shows what it is making (not the old layout)
        if self.applying is not None and self._apply_running():
            return self.applying.preview(self.disks)
        return self.plan.preview(self.disks)

    def _new_drives(self) -> Gtk.FlowBox:
        f = Gtk.FlowBox()
        f.set_selection_mode(Gtk.SelectionMode.NONE)
        f.set_max_children_per_line(4)
        f.set_min_children_per_line(1)
        f.set_homogeneous(True)
        f.set_row_spacing(10)
        f.set_column_spacing(10)
        return f

    def _redraw(self):
        """The new look is built off screen and swapped in at once: the page is never empty in between
        (a user saw a blank page for seconds after clicking a drive). A failure keeps the old look and is logged."""
        import time as _t
        t0 = _t.monotonic()
        self._stale = False
        old_drives, old_body = self.drives, self.body
        self.drives, self.body = self._new_drives(), Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        try:
            self._fill()
        except Exception:
            import traceback
            traceback.print_exc()
            self.drives, self.body = old_drives, old_body
            return
        self.drives.show_all()
        self.body.show_all()
        o = self._outer
        i = o.get_children().index(old_drives)
        o.remove(old_drives)
        o.pack_start(self.drives, False, False, 0)
        o.reorder_child(self.drives, i)
        j = o.get_children().index(old_body)
        o.remove(old_body)
        o.pack_start(self.body, False, False, 0)
        o.reorder_child(self.body, j)
        self.widget.queue_draw()
        took = _t.monotonic() - t0
        if took > 0.3:
            print(f"[holds] redraw took {took:.2f} s", flush=True)

    def _fill(self):
        if not self.loaded:
            self.body.pack_start(_label("Looking at the drives…", "card-note"), False, False, 0)
            return
        prev = self._preview()
        for d in prev:
            self.drives.add(self._drive_card(d))
        d = next((x for x in prev if x.path == self.picked_disk), None)
        if d is not None:
            self._build_disk(d)
        if self.plan.ops:
            self.body.pack_start(self._pending(), False, False, 0)

    def _drive_card(self, d: Disk) -> Gtk.Widget:
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("drive-card")
        if d.path == self.picked_disk:
            b.get_style_context().add_class("drive-card-on")
        row = Gtk.Box(spacing=12)
        img = Gtk.Image.new_from_icon_name(KIND_ICON.get(d.kind, KIND_ICON["disk"]), Gtk.IconSize.DIALOG)
        img.set_pixel_size(40)
        img.get_style_context().add_class("card-icon")
        row.pack_start(img, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_label(d.model, "card-value-sm", ellipsize=True, width=150), False, False, 0)
        sub = f"{holds.human(d.size)} · {KIND_NAME.get(d.kind, 'Drive')}"
        t.pack_start(_label(sub, "card-note", ellipsize=True, width=150), False, False, 0)
        row.pack_start(t, True, True, 0)
        h = d.health or {}
        if d.changed:
            row.pack_end(_label("CHANGES", "news-tag"), False, False, 0)
        elif d.system:
            row.pack_end(_label("SYSTEM", "news-tag news-tag-new"), False, False, 0)
        if h.get("ok") is False:
            dot = _label("●", "bad")
            dot.set_tooltip_text(h.get("note", "Health problem"))
            row.pack_end(dot, False, False, 0)
        b.add(row)
        b.connect("clicked", lambda *_: self._pick_disk(d.path))
        return b

    def _pick_disk(self, path):
        self.picked_disk, self.picked = path, ""
        self.message = ("", "")
        self._redraw()

    def _pick(self, key):
        self.picked = key
        self.message = ("", "")
        self._redraw()

    def _build_disk(self, d: Disk):
        real = next((x for x in self.disks if x.path == d.path), d)
        # header: the drive, its health, the drive-wide buttons
        head = _card("hero", vertical=False, spacing=14)
        img = Gtk.Image.new_from_icon_name(KIND_ICON.get(d.kind, KIND_ICON["disk"]), Gtk.IconSize.DIALOG)
        img.set_pixel_size(48)
        img.get_style_context().add_class("card-icon")
        head.pack_start(img, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t.pack_start(_label(f"{d.model}", "hero-title", wrap=True), False, False, 0)
        table = {"gpt": "GPT", "dos": "MBR (old style)"}.get(d.pttype, "no partition table")
        t.pack_start(_label(f"{d.path}  ·  {holds.gib(d.size)}  ·  {KIND_NAME.get(d.kind, 'Drive')}  ·  {table}",
                            "card-note", wrap=True), False, False, 0)
        h = d.health or {}
        bits = []
        if h.get("temp") is not None:
            bits.append(f"{h['temp']} °C")
        if h.get("hours"):
            hours = f"{h['hours']:,}".replace(",", " ")
            bits.append(f"{hours} hours on")
        if h.get("wear") is not None:
            wear = h["wear"]
            bits.append(f"{wear}% worn")
        if h.get("written"):
            size = holds.human(h["written"])
            bits.append(f"{size} written")
        if h:
            state = ("Healthy" if h.get("ok") else ("Problem" if h.get("ok") is False else "Health unknown"))
            line = Gtk.Box(spacing=8)
            line.pack_start(_label(state, "ok" if h.get("ok") else ("bad" if h.get("ok") is False else "card-note")),
                            False, False, 0)
            line.pack_start(_label("  ·  ".join(bits), "card-note", wrap=True), False, False, 0)
            t.pack_start(line, False, False, 0)
            if h.get("note"):
                t.pack_start(_label(h["note"], "bad", wrap=True), False, False, 0)
        if any(x.shown_fs == "iso9660" for x in real.parts + ([real.whole_fs] if real.whole_fs else [])):
            t.pack_start(_label("A boot stick. To use it as a plain stick again: Prepare as a new drive.", "card-note", wrap=True), False, False, 0)
        if d.system:
            t.pack_start(_label(("The running system is on this drive, so its parts are locked. Its free space can "
                                 "still be used."), "card-note", wrap=True), False, False, 0)
        side = reflow.Flex(spacing=14, folded_spacing=10)   # narrow window: the buttons under the text
        head.pack_start(side, True, True, 0)
        side.pack_start(t, True, True, 0)
        btns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        btns.set_valign(Gtk.Align.CENTER)
        btns.set_halign(Gtk.Align.START)
        if not d.system:
            btns.pack_start(_button("Prepare as a new drive", "accent", cb=lambda: self._prepare(d),
                                    tip="Wipe it and make one part over the whole drive"), False, False, 0)
            btns.pack_start(_button("New partition table", "chip", cb=lambda: self._new_table(d)), False, False, 0)
            if real.removable or real.kind in ("usb", "sd"):
                btns.pack_start(_button("Make a boot stick…", "chip", cb=lambda: self._boot_stick(real),
                                        tip="Write an ISO (like EndeavourOS) to it, to start a computer from"),
                                False, False, 0)
        if real.removable and any(p.mounted or p.unlocked for p in real.parts + ([real.whole_fs] if real.whole_fs else [])) \
                or (real.removable and real.kind in ("usb", "sd")):
            btns.pack_start(_button("Safely remove", "chip", cb=lambda: self._at_once("Removing", holds.power_off, real),
                                    sensitive=not self._touched(real.path)), False, False, 0)
        bad = bool((d.health or {}).get("pending") or (d.health or {}).get("bad"))
        btns.pack_start(_button("Find and fix bad sectors…" if bad else "Bad sectors…", "accent" if bad else "chip", cb=lambda: self._sectors(real),
                                tip="Find the sectors that can't be read, see what each holds, fix the safe ones"),
                        False, False, 0)
        side.pack_end(btns, False, False, 0)
        self.body.pack_start(head, False, False, 0)

        segs = d.layout()
        if not segs:
            c = _card(vertical=True)
            c.pack_start(_label("This drive has no partition table yet", "card-value"), False, False, 0)
            c.pack_start(_label("Make one first (GPT is the modern kind), or Prepare as a new drive.",
                                "card-note", wrap=True), False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        keys = [_seg_key(s) for s in segs]
        if self.picked not in keys:
            self.picked = next((k for k, s in zip(keys, segs) if isinstance(s, Part) and not s.system),
                               keys[0])
        self.bar.show(segs, self.picked)
        if self.bar.get_parent():
            self.bar.get_parent().remove(self.bar)
        self.body.pack_start(self.bar, False, False, 0)

        # the list: one row per part / free gap
        # a narrow window: the Label column hides (small screen / big scale, user 12-10)
        lst = reflow.Droppable(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        lst.get_style_context().add_class("card")
        lst.get_style_context().add_class("part-list")
        self._label_cells = []
        # one size group per column: rows line up, yet the list can shrink (fixed widths made the window grow)
        self._colgroups = [Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _ in self.COLS]
        hdr = self._row_box(("Partition", "File system", "Mount point", "Label", "Size", "Used"), header=True)
        lst.pack_start(hdr, False, False, 0)
        for s in segs:
            lst.pack_start(self._part_row(s), False, False, 0)
        lst.droppable(self._label_cells, 6)
        self.body.pack_start(lst, False, False, 0)

        sel = next((s for s in segs if _seg_key(s) == self.picked), None)
        if sel is not None:
            if self.applying is not None and self._apply_running():
                c = _card("", vertical=True, spacing=6)
                c.pack_start(_label(("The drives are being changed - this is how they will look. Wait until it "
                                     "finishes."), "card-note", wrap=True), False, False, 0)
                self.body.pack_start(c, False, False, 0)
            else:
                self.body.pack_start(self._actions(d, real, sel), False, False, 0)

    COLS = (56, 56, 72, 48, 52, 56)       # MINIMUM widths (they grow with the window; small screens, user 12-10)

    def _row_box(self, cells, header=False) -> Gtk.Box:
        row = Gtk.Box(spacing=6)
        row.get_style_context().add_class("part-head" if header else "part-row")
        groups = getattr(self, "_colgroups", None)
        for i, c in enumerate(cells):
            if isinstance(c, Gtk.Widget):
                w = c
            elif header:                                 # a heading wraps rather than lose its end
                w = _label(c, "card-title", wrap=True)
                w.set_line_wrap_mode(Pango.WrapMode.WORD)
                w.set_width_chars(1)                     # as narrow as its longest word
                w.set_valign(Gtk.Align.END)
            else:
                w = _label(c, "", ellipsize=True)
            w.set_size_request(self.COLS[i], -1)
            if i == 3 and hasattr(self, "_label_cells"):
                self._label_cells.append(w)
            if groups:
                groups[i].add_widget(w)
            row.pack_start(w, True, True, 0)
        return row

    def _part_row(self, s) -> Gtk.Widget:
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("part-row-btn")
        if _seg_key(s) == self.picked:
            b.get_style_context().add_class("part-row-on")
        b.connect("clicked", lambda *_: self._pick(_seg_key(s)))
        if isinstance(s, Free):
            cells = [_label("unallocated", "card-note"), _label("", ""), _label("", ""), _label("", ""),
                     _label(holds.gib(s.size), ""), _label("", "")]
            b.add(self._row_box(cells))
            return b
        name = Gtk.Box(spacing=6)
        if s.system or s.busy:
            lock = Gtk.Image.new_from_icon_name("object-locked-symbolic", Gtk.IconSize.MENU)
            lock.set_tooltip_text("Part of the running system - only shown" if s.system else s.busy)
            name.pack_start(lock, False, False, 0)
        name.pack_start(_label("new" if s.new else os.path.basename(s.path), "", ellipsize=True), False, False, 0)
        if s.changed and not s.new:
            name.pack_start(_label("●", "warn"), False, False, 0)
        fs = Gtk.Box(spacing=6)
        dot = _label("■", "")
        dot.override_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(*_rgb(holds.FS_COLOUR.get(s.shown_fs, "#6b7f7c")), 1))
        fs.pack_start(dot, False, False, 0)
        fsname = holds.FS_NAME.get(s.shown_fs, s.shown_fs or "unknown")
        if s.encrypted:
            fsname = ("🔓 " if s.unlocked and not s.new else "🔒 ") + (fsname if s.inner_fstype else "Encrypted")
        fs.pack_start(_label(fsname, "", ellipsize=True), False, False, 0)
        mnt = s.mounts[-1] if len(s.mounts) == 1 else ("/" if "/" in s.mounts else (s.mounts[0] if s.mounts else ""))
        when = "on click" if getattr(s, "on_click", False) else "at start"
        if not mnt and s.at_start:
            mnt = f"{s.at_start}  ({when})"
        elif mnt and s.at_start and not s.system:
            mnt += f"  · {when}"
        used = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        if s.used is not None and s.size:
            used.pack_start(_label(holds.gib(s.used), "card-note"), False, False, 0)
            lvl = Gtk.LevelBar()
            for off in (Gtk.LEVEL_BAR_OFFSET_LOW, Gtk.LEVEL_BAR_OFFSET_HIGH, Gtk.LEVEL_BAR_OFFSET_FULL):
                lvl.remove_offset_value(off)
            lvl.set_value(min(1.0, s.used / s.size))
            lvl.get_style_context().add_class("used-bar")
            used.pack_start(lvl, False, False, 0)
        else:
            used.pack_start(_label("—", "card-note"), False, False, 0)
        cells = [name, fs, _label(mnt, "", ellipsize=True), _label(s.shown_label, "", ellipsize=True),
                 _label(holds.gib(s.size), ""), used]
        b.add(self._row_box(cells))
        return b

    def _touched(self, disk: str, key: str = "") -> bool:
        """Has the plan a step for this drive (or this part)?"""
        return any(o.disk == disk and (not key or o.target == key or o.kind == "table") for o in self.plan.ops)

    def _actions(self, d: Disk, real: Disk, s) -> Gtk.Widget:
        c = _card(vertical=True, spacing=10)
        title = Gtk.Box(spacing=10)
        if isinstance(s, Free):
            title.pack_start(_label(f"Free space · {holds.gib(s.size)}", "card-value"), False, False, 0)
            c.pack_start(title, False, False, 0)
            row = Gtk.Box(spacing=8)
            row.pack_start(_button("New partition", cb=lambda: self._create(d, s)), False, False, 0)
            c.pack_start(row, False, False, 0)
            return c
        p: Part = s
        rp = real.part(p.key)                            # as it is now (None for a new one)
        name = p.shown_label or (os.path.basename(p.path) if not p.new else "New part")
        title.pack_start(_label(name, "card-value"), False, False, 0)
        title.pack_start(_label(f"{holds.FS_NAME.get(p.shown_fs, p.shown_fs or 'empty')} · {holds.gib(p.size)}",
                                "card-note"), False, False, 0)
        c.pack_start(title, False, False, 0)
        if p.system:
            c.pack_start(_label("Part of the running system (" + ", ".join(p.mounts[:4]) + "). It is only shown - "
                                "changing it here could stop the computer from starting.", "card-note", wrap=True),
                         False, False, 0)
        elif p.busy:
            c.pack_start(_label(p.busy, "card-note", wrap=True), False, False, 0)
        now = Gtk.Box(spacing=8)            # at once
        later = _WrapRow()                  # into the list - wraps on a narrow window (user 12-06)
        pending = self._touched(d.path, p.key)
        if rp is not None and not pending:
            if rp.encrypted and not rp.unlocked:
                now.pack_start(_button("Unlock", cb=lambda: self._unlock(rp)), False, False, 0)
            if rp.mounted:
                now.pack_start(_button("Open", "chip", cb=lambda: self._open(rp)), False, False, 0)
                if not rp.system:
                    now.pack_start(_button("Unmount", "chip", cb=lambda: self._at_once("Unmounting", holds.unmount_now, rp)),
                                   False, False, 0)
            elif not rp.system and not rp.busy and rp.shown_fs not in ("", "swap", "crypto_LUKS") and \
                    (not rp.encrypted or rp.unlocked):
                now.pack_start(_button("Mount", cb=lambda: self._at_once("Mounting", holds.mount_now, rp)), False, False, 0)
            if rp.encrypted and rp.unlocked and not rp.system:
                now.pack_start(_button("Lock", "chip", cb=lambda: self._at_once("Locking", holds.lock_now, rp)),
                               False, False, 0)
        if not p.system and not p.busy:
            if p.new:
                later.pack_start(_button("Remove from the list", "chip", cb=lambda: self._drop_new(p)), False, False, 0)
            else:
                later.pack_start(_button(("Own folder…" if p.encrypted else "Mount at every start…") if not p.at_start
                                         else ("Change its folder…" if p.encrypted else "Change mounting at start…"),
                                         "chip", cb=lambda: self._at_start(d, p),
                                         sensitive=p.shown_fs not in ("",) or p.encrypted), False, False, 0)
                later.pack_start(_button("Resize / move…", "chip", cb=lambda: self._resize(d, p),
                                         sensitive=d.whole_fs is not p), False, False, 0)
                later.pack_start(_button("Rename…", "chip", cb=lambda: self._rename(d, p),
                                         sensitive=bool(p.shown_fs) and p.shown_fs not in ("crypto_LUKS",) or p.encrypted),
                                 False, False, 0)
                chk = _button("Check", "chip", cb=lambda: self._check(d, p),
                              sensitive=p.shown_fs in ("ext4", "ext3", "ext2", "btrfs", "xfs", "ntfs", "exfat", "vfat")
                              and not p.encrypted)
                chk.set_tooltip_text(CHECK_INFO.get(p.shown_fs, "This kind can't be checked here."))
                later.pack_start(chk, False, False, 0)
                later.pack_start(_button("Format…", "chip", cb=lambda: self._format(d, p)), False, False, 0)
                later.pack_start(_button("Delete", "danger", cb=lambda: self._delete(d, p),
                                         sensitive=d.whole_fs is not p), False, False, 0)
        if now.get_children():
            c.pack_start(now, False, False, 0)
            # only where it matters: a part you open by a click (not mounted, nothing mounts it at start)
            by_click = rp is not None and not rp.mounted and not rp.at_start and not rp.system
            if by_click and not real.removable and not any(o.kind == "drives-polkit" for o in self.plan.ops) \
                    and holds.asks_own_password():
                hint = Gtk.Box(spacing=10)
                hint.pack_start(_label("Mounting it (here or in Dolphin) asks your password each time" + (", after the drive's own password." if rp.encrypted else "."),
                                       "card-note", wrap=True), False, False, 0)
                b = _button("Don't ask me", "chip", cb=self._one_password)
                b.set_tooltip_text(("Administrators at this computer can mount its internal drives without a "
                                    "password. An encrypted drive still asks its own."))
                hint.pack_start(b, False, False, 0)
                c.pack_start(hint, False, False, 0)
        if later.get_children():
            lab = _label("Into the list (nothing changes until Apply):", "card-note")
            c.pack_start(lab, False, False, 0)
            c.pack_start(later, False, False, 0)
        if pending and rp is not None:
            c.pack_start(_label("It has changes waiting - mount or unlock it after Apply.", "card-note"),
                         False, False, 0)
        if self.busy:
            c.pack_start(_label(self.busy, "card-note"), False, False, 0)
        if self.message[0]:
            c.pack_start(_label(self.message[0], self.message[1], wrap=True), False, False, 0)
        return c

    # -- the waiting list
    def _pending(self) -> Gtk.Widget:
        c = _card("pending-card", vertical=True, spacing=8)
        top = Gtk.Box(spacing=10)
        n = len(self.plan.ops)
        top.pack_start(_label(f"Waiting changes · {n}", "card-value"), False, False, 0)
        top.pack_start(_label("Nothing is changed until Apply.", "card-note"), False, False, 0)
        running = self._apply_running()
        top.pack_end(_button(f"Apply {n} change{'s' if n > 1 else ''}", "danger", cb=self._apply,
                             sensitive=not running), False, False, 0)
        top.pack_end(_button("Clear all", "chip", cb=self._clear, sensitive=not running), False, False, 0)
        top.pack_end(_button("Undo last", "chip", cb=self._undo, sensitive=not running), False, False, 0)
        c.pack_start(top, False, False, 0)
        for i, op in enumerate(self.plan.ops, 1):
            r = Gtk.Box(spacing=10)
            r.pack_start(_label(f"{i}.", "card-note"), False, False, 0)
            r.pack_start(_label(op.text, "", wrap=True), False, False, 0)
            if op.loses:
                r.pack_start(_label("data lost", "news-tag danger-tag"), False, False, 0)
            c.pack_start(r, False, False, 0)
        return c

    def _undo(self):
        self.plan.undo()
        self._redraw()

    def _clear(self):
        self.plan.clear()
        self._redraw()

    def _add(self, op: Op):
        self.plan.add(op)
        if op.kind == "create" and op.target:
            self.picked = op.target            # the new part stays picked, not part 1
        self.message = ("", "")
        self._redraw()

    def _sectors(self, d: Disk):
        from plundergear import sectors_window
        sectors_window.open_for(self._parent(), d, self.cargo)

    def _parent(self):
        return self.widget.get_toplevel()

    # -- at once
    def _at_once(self, what: str, fn, target):
        self.busy = what + "…"
        self.message = ("", "")
        self._redraw()

        def work():
            ok, msg = attempt(lambda e: (False, str(e)), fn, target)
            GLib.idle_add(self._at_once_done, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _at_once_done(self, ok, msg):
        self.busy = ""
        self.message = ("" if ok else msg, "bad")
        if ok and msg.startswith("Mounted "):
            self.message = (msg.replace("Mounted", "Mounted:", 1), "ok")
        self.reload()
        return False

    def _open(self, p: Part):
        mnt = next((m for m in p.mounts if m != "[SWAP]"), "")
        if mnt:
            Gtk.show_uri_on_window(self._parent(), GLib.filename_to_uri(mnt, None), Gdk.CURRENT_TIME)

    def _unlock(self, p: Part):
        f = Form(self._parent(), f"Unlock {p.label or os.path.basename(p.path)}",
                 "Type the password of this encrypted part.", ok="Unlock")
        e = _entry(password=True)
        e.connect("activate", lambda *_: f.d.response(Gtk.ResponseType.OK))
        f.field("Password", e)
        f.check = lambda: "" if e.get_text() else "Type the password."
        if f.run():
            pw = e.get_text()
            f.destroy()
            self._at_once("Unlocking", lambda t: holds.unlock_and_mount(t, pw), p)

    def _boot_stick(self, d: Disk):
        """Pick an ISO picture, check it, put 'write it to this stick' into the list."""
        f = Form(self._parent(), f"Make a boot stick on {d.model}", "", danger=True)
        warn = Gtk.Box(spacing=12)
        warn.get_style_context().add_class("danger-box")
        wi = Gtk.Image.new_from_icon_name("dialog-warning-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        wi.set_pixel_size(24)
        warn.pack_start(wi, False, False, 0)
        warn.pack_start(_label(f"The picture is copied onto the whole stick. Everything on {d.path} "
                               f"({holds.human(d.size)}) will be lost.", "danger-text", wrap=True), True, True, 0)
        f.body.pack_start(warn, False, False, 0)
        state = {"img": None, "sum": None, "checking": False, "alive": True}
        lst = Gtk.ListBox()
        lst.set_selection_mode(Gtk.SelectionMode.SINGLE)
        lst.get_style_context().add_class("iso-list")
        paths = holds.find_images()

        def row_for(path):
            r = Gtk.ListBoxRow()
            r.path = path
            b = Gtk.Box(spacing=10)
            b.set_border_width(6)
            img = Gtk.Image.new_from_icon_name("media-optical-symbolic", Gtk.IconSize.DND)
            img.set_pixel_size(30)
            img.get_style_context().add_class("iso-icon")
            b.pack_start(img, False, False, 4)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(os.path.basename(path), "card-value-sm", ellipsize=True), False, False, 0)
            try:
                import time as _t
                when = _t.strftime("%Y-%m-%d", _t.localtime(os.path.getmtime(path)))
                sub = f"{holds.human(os.path.getsize(path))} · {when} · {os.path.dirname(path)}"
            except OSError:
                sub = os.path.dirname(path)
            t.pack_start(_label(sub, "card-note", ellipsize=True), False, False, 0)
            b.pack_start(t, True, True, 0)
            r.add(b)
            return r
        for pth in paths[:8]:
            lst.add(row_for(pth))
        if paths:
            f.field("Picture (ISO)", lst, "Found in your Downloads. Somewhere else? Other file…")
        else:
            f.body.pack_start(_label(("No ISO in your Downloads yet - download one (e.g. from endeavouros.com), or "
                                      "pick it with Other file…."), "card-note", wrap=True),
                              False, False, 0)
        other = _button("Other file…", "chip")
        other.set_halign(Gtk.Align.START)
        f.body.pack_start(other, False, False, 0)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        info.get_style_context().add_class("stick-info")
        f.body.pack_start(info, False, False, 0)

        def info_lines(lines):
            """[(mark, text)]: mark ok / bad / wait / '' - one row each, coloured."""
            for ch in info.get_children():
                info.remove(ch)
            for mark, text in lines:
                row = Gtk.Box(spacing=10)
                sym = {"ok": "✓", "bad": "✗", "wait": "…"}.get(mark, "•")
                row.pack_start(_label(sym, "stick-mark stick-" + (mark or "plain")), False, False, 0)
                lb = _label(text, "card-note" + (" bad" if mark == "bad" else ""), wrap=True)
                lb.set_max_width_chars(70)
                row.pack_start(lb, True, True, 0)
                info.pack_start(row, False, False, 0)
            info.show_all()
        bar = Gtk.ProgressBar()
        bar.set_no_show_all(True)
        f.body.pack_start(bar, False, False, 0)

        def show():
            f.error.hide()                  # an old "can't" belongs to the picture picked before
            img = state["img"]
            if img is None:
                info_lines([("", "Pick a picture.")])
                GLib.idle_add(f.fit)
                return
            lines = [("", f"{img.name}: {holds.human(img.size)}" + (f" · {img.label}" if img.label else ""))]
            if not img.usb_ready:
                lines.append(("bad", ("This ISO can't start a computer from a USB stick (Windows installers need "
                                      "their own tool).")))
            else:
                lines.append(("ok", "It can start a computer from a USB stick."))
            if img.size > d.size:
                lines.append(("bad", f"It is bigger than the stick ({holds.human(d.size)})."))
            else:
                lines.append(("ok", f"It fits on the stick ({holds.human(d.size)})."))
            if state["checking"]:
                lines.append(("wait", "Checking the download against its checksum file…"))
            elif state["sum"] is not None:
                ok_sum, text = state["sum"]
                lines.append(("ok" if ok_sum else "bad" if ok_sum is False else "", text))
            info_lines(lines)
            GLib.idle_add(f.fit)            # the dialog grows with the text

        def pick(path):
            img = holds.read_image(path)
            state["img"], state["sum"] = img, None
            if img is not None and img.sum_file:
                state["checking"] = True
                bar.show()
                bar.set_fraction(0)

                # the reader only notes how far it is; the bar glides there on a steady beat (a GLib call
                # per 8 MiB block came in bursts - page cache vs disk - and the bar jumped)
                state["sum_target"], state["sum_shown"] = 0.0, 0.0

                def glide(im=img):
                    if not state["alive"] or state["img"] is not im or not state["checking"]:
                        return False
                    gap = state["sum_target"] - state["sum_shown"]
                    if gap > 0.0005:
                        state["sum_shown"] += max(gap * 0.18, min(gap, 0.002))
                        bar.set_fraction(state["sum_shown"])
                    return True
                GLib.timeout_add(16, glide)

                def work(im=img):
                    def note(x):
                        state["sum_target"] = x
                    res = holds.check_image_sum(im, note)
                    GLib.idle_add(done, im, res)
                threading.Thread(target=work, daemon=True).start()
            else:
                state["checking"] = False
                bar.hide()
                if img is not None:
                    state["sum"] = (None, "No checksum file found - the stick is still checked after writing.")
            show()

        def done(im, res):
            if not state["alive"] or state["img"] is not im:
                return False
            state["checking"], state["sum"] = False, res
            bar.hide()
            show()
            return False
        lst.connect("row-selected", lambda _l, r: r is not None and pick(r.path))

        def choose(*_):
            dlg = Gtk.FileChooserNative.new("Pick an ISO picture", f.d, Gtk.FileChooserAction.OPEN, None, None)
            flt = Gtk.FileFilter()
            flt.set_name("Disk pictures (ISO, IMG)")
            for pat in ("*.iso", "*.ISO", "*.img", "*.IMG"):
                flt.add_pattern(pat)
            dlg.add_filter(flt)
            dl = holds.downloads_dir()
            if os.path.isdir(dl):
                dlg.set_current_folder(dl)
            if dlg.run() == Gtk.ResponseType.ACCEPT and dlg.get_filename():
                pth = dlg.get_filename()
                lst.unselect_all()
                pick(pth)
            dlg.destroy()
        other.connect("clicked", choose)
        if paths:
            lst.select_row(lst.get_row_at_index(0))
        else:
            show()

        def check():
            img = state["img"]
            if img is None:
                return "Pick a picture."
            if not img.usb_ready:
                return "This ISO can't start a computer from a USB stick."
            if img.size > d.size:
                return "The ISO is bigger than the stick."
            if state["checking"]:
                return "Wait a moment - the download is still being checked."
            if state["sum"] and state["sum"][0] is False:
                return "The download is broken - download it again."
            return ""
        f.check = check
        ok = f.run()
        state["alive"] = False
        if not ok:
            return
        img = state["img"]
        f.destroy()
        self.picked = "new:image"
        self._add(Op("image", d.path, "", {"image": img.path, "size": img.size, "label": img.label or img.name},
                     text=f"{d.model}: boot stick from {img.name}",
                     loses=f"everything on {d.model} ({d.path})"))

    def _one_password(self):
        self._add(Op("drives-polkit", "", "", {},
                     text="Open internal drives without a password (encrypted ones still ask)"))

    # -- into the list
    def _new_table(self, d: Disk):
        f = Form(self._parent(), f"New partition table on {d.model}",
                 f"Everything on {d.path} ({holds.human(d.size)}) will be lost.", danger=True)
        gpt = Gtk.RadioButton.new_with_label(None, "GPT - the modern kind (recommended)")
        dos = Gtk.RadioButton.new_with_label_from_widget(gpt, "MBR - only for very old computers (max 2 TB, 4 parts)")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(gpt, False, False, 0)
        box.pack_start(dos, False, False, 0)
        f.field("Kind", box)
        if f.run():
            pt = "gpt" if gpt.get_active() else "dos"
            f.destroy()
            self._add(Op("table", d.path, params={"pttype": pt},
                         text=f"{d.model}: new {pt.upper().replace('DOS', 'MBR')} partition table",
                         loses=f"everything on {d.model} ({d.path})"))

    def _prepare(self, d: Disk):
        """New table + one part over the whole drive, in one dialog."""
        first = MiB
        last = (d.size - 33 * d.logsec) // MiB * MiB
        res = self._fs_dialog(f"Prepare {d.model}",
                              f"A new GPT table and one part over the whole drive. Everything on {d.path} "
                              f"({holds.human(d.size)}) will be lost.", d, None, last - first, fixed_size=True,
                              danger=True)
        if not res:
            return
        self.plan.add(Op("table", d.path, params={"pttype": "gpt"}, text=f"{d.model}: new GPT partition table",
                         loses=f"everything on {d.model} ({d.path})"))
        key = self.plan.new_key()
        res.update({"start": first, "size": last - first})
        self._add(Op("create", d.path, key, res, text=self._create_text(d, res)))

    def _create_text(self, d: Disk, pr) -> str:
        fsn = holds.FS_NAME.get(pr.get("fs", ""), "empty")
        t = f"{d.model}: new {holds.gib(pr['size'])} part, {fsn}"
        if pr.get("label"):
            t += f" “{pr['label']}”"
        if pr.get("encrypt"):
            t += ", encrypted"
        if pr.get("mountpoint"):
            t += _when_text(pr)
        return t

    def _create(self, d: Disk, free: Free):
        if d.pttype == "dos" and len(d.parts) >= 4:
            self.message = (("An MBR drive holds 4 parts at most - a new GPT table removes the limit (it wipes the "
                             "drive)."), "bad")
            self._redraw()
            return
        res = self._fs_dialog("New partition", f"In the free space ({holds.gib(free.size)}).", d, None, free.size)
        if not res:
            return
        size = res.pop("size_mib") * MiB
        key = self.plan.new_key()
        res.update({"start": free.start, "size": min(size, free.size)})
        self._add(Op("create", d.path, key, res, text=self._create_text(d, res)))
        self.picked = key

    def _format(self, d: Disk, p: Part):
        res = self._fs_dialog(f"Format {p.shown_label or os.path.basename(p.path)}",
                              f"Everything on it ({holds.gib(p.size)}) will be lost.", d, p, p.size, fixed_size=True,
                              danger=True)
        if not res:
            return
        fsn = holds.FS_NAME.get(res.get("fs", ""), "empty")
        t = f"{_pname(p)}: format as {fsn}" + (f" “{res['label']}”" if res.get("label") else "") + \
            (", encrypted" if res.get("encrypt") else "") + \
            (_when_text(res) if res.get("mountpoint") else "")
        self._add(Op("format", d.path, p.key, res, text=t,
                     loses=f"everything on {_pname(p)}"))

    def _fs_dialog(self, title, text, d: Disk, p: Optional[Part], size: int, fixed_size=False, danger=False):
        """File system + name + (size) + encryption + mount at start. Returns the op's params or None."""
        f = Form(self._parent(), title, text, ok="Add to the list", danger=danger)
        spin = None
        if not fixed_size:
            spin = _gib_spin(size // MiB, 1, size // MiB)
            f.field("Size (GB)", spin, f"Up to {holds.gib(size)}. What's left stays free.")
        # a stick / card goes between computers: exFAT; a fixed drive: btrfs
        flow, chosen = _fs_picker(p.shown_fs if p else ("exfat" if d.kind == "usb" or d.removable else "btrfs"))
        f.field("File system", flow)
        name = _entry(p.shown_label if p else "", "for example Games")
        f.field("Name (label)", name, "Shown in the file manager.")
        enc = Gtk.CheckButton(label="Encrypt it (a password opens it)")
        pw1, pw2 = _entry(password=True, placeholder="Password"), _entry(password=True, placeholder="Again")
        pwbox = Gtk.Box(spacing=8)
        pwbox.pack_start(pw1, True, True, 0)
        pwbox.pack_start(pw2, True, True, 0)
        pwbox.set_no_show_all(True)
        f.body.pack_start(enc, False, False, 0)
        f.body.pack_start(pwbox, False, False, 0)
        note = _label("Without the password nobody can read the data - write it down somewhere safe.",
                      "card-note", wrap=True)
        note.set_no_show_all(True)
        f.body.pack_start(note, False, False, 0)
        atstart = Gtk.CheckButton(label="Mount it at every start")
        taken = [x.at_start for dd in self.disks for x in dd.parts if x.at_start]
        mp = _entry(holds.suggest_mountpoint(Part(key="", path="", number=None, start=0, size=0,
                                                  label=p.shown_label if p else ""), taken))
        mp.set_no_show_all(True)
        f.body.pack_start(atstart, False, False, 0)
        f.body.pack_start(mp, False, False, 0)
        unlock_key = Gtk.CheckButton(label=("Unlock it at start (key file on the system drive) - else it asks the "
                                            "password when opened"))
        unlock_key.set_no_show_all(True)
        f.body.pack_start(unlock_key, False, False, 0)

        def name_changed(*_):
            if not mp.get_text() or mp.get_text().startswith("/mnt/"):
                mp.set_text(holds.suggest_mountpoint(Part(key="", path="", number=None, start=0, size=0,
                                                          label=name.get_text()), taken))
        name.connect("changed", name_changed)

        def toggles(*_):
            pwbox.set_visible(enc.get_active())
            pw1.set_visible(enc.get_active())
            pw2.set_visible(enc.get_active())
            note.set_visible(enc.get_active())
            mp.set_visible(atstart.get_active())
            unlock_key.set_visible(enc.get_active() and atstart.get_active())
        enc.connect("toggled", toggles)
        atstart.connect("toggled", toggles)

        def check():
            fs = chosen()
            lab = name.get_text().strip()
            if lab and len(lab) > holds.LABEL_MAX.get(fs, 64):
                return f"{holds.FS_NAME.get(fs, fs)} names can be {holds.LABEL_MAX.get(fs)} characters at most."
            if enc.get_active():
                if not pw1.get_text():
                    return "Type a password for the encryption."
                if pw1.get_text() != pw2.get_text():
                    return "The two passwords are not the same."
                if fs in ("", "swap"):
                    return "Pick a file system to put inside the encryption."
            if atstart.get_active():
                if fs == "":
                    return "An empty part can't be mounted - pick a file system."
                m = mp.get_text().strip()
                if not m.startswith(("/mnt/", "/media/", "/data", "/games", "/srv/", "/home/")) or m in holds.SYSTEM_MOUNTS:
                    return "Pick a folder under /mnt (for example /mnt/games)."
                if m in taken:
                    return f"{m} is already used by another drive."
            if spin is not None and _mib(spin) < 1:
                return "Too small."
            return ""
        f.check = check
        ok = f.run()
        if not ok:
            return None
        res = {"fs": chosen(), "label": name.get_text().strip()}
        if spin is not None:
            res["size_mib"] = min(_mib(spin), size // MiB)
        if enc.get_active():
            res["encrypt"] = True
            res["passphrase"] = pw1.get_text()
        if atstart.get_active():
            res["mountpoint"] = mp.get_text().strip()
            if enc.get_active() and unlock_key.get_active():
                res["unlock"] = "key"
        f.destroy()
        return res

    def _rename(self, d: Disk, p: Part):
        fs = p.shown_fs
        f = Form(self._parent(), "Rename", f"{os.path.basename(p.path)} · {holds.FS_NAME.get(fs, fs)}")
        e = _entry(p.shown_label)
        e.connect("activate", lambda *_: f.d.response(Gtk.ResponseType.OK))
        f.field("Name (label)", e)
        f.check = lambda: (f"At most {holds.LABEL_MAX.get(fs, 64)} characters." if len(e.get_text()) >
                           holds.LABEL_MAX.get(fs, 64) else "")
        if p.encrypted and not p.unlocked:
            f.body.pack_start(_label("Locked: only the encryption's name changes. Unlock it to rename what's inside.", "card-note", wrap=True), False, False, 0)
        if f.run():
            lab = e.get_text().strip()
            f.destroy()
            self._add(Op("label", d.path, p.key, {"label": lab, "fstype": fs}, text=f"{_pname(p)}: rename to “{lab}”"))

    def _check(self, d: Disk, p: Part):
        what = ("read through and compare every block with its checksum - nothing is changed" if p.shown_fs == "btrfs"
                else "look for file system errors - nothing is changed; you get the results")
        back = " (unmounted while it runs, then mounted again)" if p.mounted else ""
        self._add(Op("check", d.path, p.key, {"fstype": p.shown_fs}, text=f"{_pname(p)}: {what}{back}"))

    def _delete(self, d: Disk, p: Part):
        self._add(Op("delete", d.path, p.key, {}, text=f"{_pname(p)}: delete ({holds.gib(p.size)}"
                                                         f"{', ' + p.shown_label if p.shown_label else ''})",
                     loses=f"everything on {_pname(p)}"))

    def _drop_new(self, p: Part):
        """A part the plan would make: its steps leave the list."""
        self.plan.ops = [o for o in self.plan.ops if o.target != p.key
                         and not (p.key == "new:image" and o.kind == "image")]
        self.picked = ""
        self._redraw()

    def _at_start(self, d: Disk, p: Part):
        f = Form(self._parent(), "Its own folder" if p.encrypted else "Mount at every start",
                 ("It gets a fixed folder. With a password it opens there when clicked; with a key file it opens at "
                  "every start.") if p.encrypted else
                 "Mounted by its UUID - if it is missing, the computer still starts.")
        taken = [x.at_start for dd in self.disks for x in dd.parts if x.at_start and x.key != p.key]
        on = Gtk.CheckButton(label="Give it its own folder" if p.encrypted else "Mount it at every start")
        on.set_active(True)
        mp = _entry(p.at_start or holds.suggest_mountpoint(p, taken))
        f.body.pack_start(on, False, False, 0)
        f.field("Folder", mp, "It opens here, in a new folder under /mnt.")
        pw = unlock_key = None
        if p.encrypted:
            unlock_key = Gtk.CheckButton(label="Unlock it at start (key file on the system drive)")
            f.body.pack_start(unlock_key, False, False, 0)
            pw = _entry(password=True, placeholder="The encryption password")
            f.field("Password", pw, "Needed to add the key file, or to open it now.")
        if p.at_start:
            on.set_label("Give it its own folder (untick: take it away)" if p.encrypted
                         else "Mount it at every start (untick: stop mounting it at start)")

        def check():
            if not on.get_active():
                return ""
            m = mp.get_text().strip()
            if not m.startswith(("/mnt/", "/media/", "/data", "/games", "/srv/", "/home/")) or m in holds.SYSTEM_MOUNTS:
                return "Pick a folder under /mnt (for example /mnt/games)."
            if m in taken:
                return f"{m} is already used by another drive."
            if p.encrypted and not pw.get_text() and (unlock_key.get_active() or not p.unlocked):
                return "Type the encryption password."
            return ""
        f.check = check
        if f.run():
            params = {"mountpoint": mp.get_text().strip() if on.get_active() else ""}
            if p.encrypted:
                params["passphrase"] = pw.get_text()
                if unlock_key.get_active():
                    params["unlock"] = "key"
            f.destroy()
            name = _pname(p)
            self._add(Op("mount", d.path, p.key, params,
                         text=f"{name}: " + _when_text(dict(params, encrypt=p.encrypted))[2:] if params["mountpoint"]
                         else f"{name}: no longer mounted at start"))

    def _resize(self, d: Disk, p: Part):
        fs = p.shown_fs if not p.encrypted else (p.inner_fstype or "crypto_LUKS")
        lo, hi = d.room(p)
        lo_m, hi_m = lo // MiB, hi // MiB
        start_m, size_m = p.start // MiB, p.size // MiB
        grows = fs in holds.GROWS or p.encrypted
        shrinks = fs in holds.SHRINKS or (p.encrypted and fs != "xfs")
        used_m = (p.used or 0) // MiB
        min_m = size_m if not shrinks else max(64, int(used_m * 1.1) + 64 if p.used else 64)
        max_m = (hi_m - lo_m) if grows else size_m
        can_move = True
        f = Form(self._parent(), f"Resize / move {p.shown_label or os.path.basename(p.path)}",
                 "Drag the bar's edges to resize, the middle to move it.")
        colour = holds.FS_COLOUR.get(p.shown_fs, "#6b7f7c")
        before = _gib_spin(start_m - lo_m, 0, hi_m - lo_m)
        size = _gib_spin(size_m, min_m, max_m)
        after = _gib_spin(hi_m - start_m - size_m, 0, hi_m - lo_m)
        guard = [False]

        def from_bar(s, z):
            if guard[0]:
                return
            guard[0] = True
            room.set(s, z)
            before.set_value(_gb(s - lo_m))
            size.set_value(_gb(z))
            after.set_value(_gb(hi_m - s - z))
            guard[0] = False
        room = RoomBar(lo_m, hi_m, start_m, size_m, min_m, max_m, can_move, from_bar, colour)
        room.used = used_m
        f.body.pack_start(room, False, False, 0)
        grid = Gtk.Box(spacing=10, homogeneous=True)
        for title, w in (("Free before (GB)", before), ("Size (GB)", size), ("Free after (GB)", after)):
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            b.pack_start(_label(title, "card-title"), False, False, 0)
            b.pack_start(w, False, False, 0)
            grid.pack_start(b, True, True, 0)
        f.body.pack_start(grid, False, False, 0)

        def spun(which):
            if guard[0]:
                return
            guard[0] = True
            b = _mib(before)
            z = _mib(size)
            if which == "after":
                a = _mib(after)
                b = max(0, (hi_m - lo_m) - z - a)
            z = max(min_m, min(max_m, z, hi_m - lo_m - b))
            b = max(0, min(b, hi_m - lo_m - z))
            room.set(lo_m + b, z)
            before.set_value(_gb(b))
            size.set_value(_gb(z))
            after.set_value(_gb(hi_m - lo_m - b - z))
            guard[0] = False
        before.connect("value-changed", lambda *_: spun("before"))
        size.connect("value-changed", lambda *_: spun("size"))
        after.connect("value-changed", lambda *_: spun("after"))
        notes = []
        if not shrinks:
            notes.append(f"{holds.FS_NAME.get(fs, fs)} can't be made smaller.")
        if not grows:
            notes.append(f"{holds.FS_NAME.get(fs, fs)} can't be made bigger.")
        if shrinks and p.used is None:
            notes.append(("Its fill level is unknown while unmounted - if the new size is too small, nothing is "
                          "changed."))
        elif p.used is not None:
            notes.append(f"{holds.gib(p.used)} is in use, so it can't go below {holds.gib(min_m * MiB)}.")
        notes.append("Moving copies all its data and can take long. Back up what matters.")
        f.body.pack_start(_label(" ".join(notes), "card-note", wrap=True), False, False, 0)
        pw = None
        if p.encrypted:
            pw = _entry(password=True, placeholder="The encryption password")
            f.field("Password", pw, "Needed to resize what's inside.")

        def check():
            if pw is not None and not pw.get_text() and _mib(size) != size_m:
                return "Type the encryption password."
            if lo_m + _mib(before) == start_m and _mib(size) == size_m:
                return "Nothing changed yet - drag the bar or change a number."
            return ""
        f.check = check
        if f.run():
            ns = (lo_m + _mib(before)) * MiB
            nz = _mib(size) * MiB
            nz = max(min_m * MiB, min(nz, max_m * MiB, hi_m * MiB - ns))   # GB rounding must not spill over
            f.destroy()
            params = {"start": ns, "size": nz, "fstype": fs}
            if pw is not None:
                params["passphrase"] = pw.get_text()
            what = []
            if nz != p.size:
                what.append(f"{holds.gib(p.size)} → {holds.gib(nz)}")
            if ns != p.start:
                what.append("moved")
            self._add(Op("resize", d.path, p.key, params,
                         text=f"{_pname(p)}: " + ", ".join(what)))

    # -- Apply
    def _job_done(self, job):
        """After Apply: a check's outcome in its own window (what was looked at, what is wrong, Repair)."""
        if job.action != "holds":
            return
        import json
        results = []
        for line in job.log:
            if line.startswith("@@CHECK "):
                try:
                    results.append(json.loads(line[8:]))
                except ValueError:
                    pass
        if results:
            GLib.timeout_add(600, lambda: (CheckWindow(self._parent(), results, self._repair_from), False)[1])

    def _repair_from(self, res: dict):
        """'Repair it' in the check window: the same part, repairing this time, applied at once."""
        by = {d.path: d for d in self.disks}
        for d in self.disks:
            p = next((x for x in (d.parts + ([d.whole_fs] if d.whole_fs else [])) if x.path == res["part"]), None)
            if p is not None:
                back = " (unmounted while it runs, then mounted again)" if p.mounted else ""
                self._add(Op("check", d.path, p.key, {"fstype": p.shown_fs, "repair": True},
                             text=f"{_pname(p)}: repair the file system{back}"))
                self._apply(ask=False)          # 'Repair it' was the decision - no second question
                return
        del by

    OP_ICONS = {"delete": "trash-2", "format": "brush-cleaning", "table": "brush-cleaning", "label": "tag",
                "check": "shield-check", "image": "disc-3", "resize": "maximize-2", "mount": "folder"}

    def _apply(self, ask: bool = True):
        losses = [o.loses for o in self.plan.ops if o.loses]
        mounted = []
        by = {d.path: d for d in self.disks}
        for o in self.plan.ops:
            d = by.get(o.disk)
            p = d.part(o.target) if d and o.target else None
            if p is not None and p.mounted and o.kind != "mount":
                mounted.append(p.mounts[0])
        text = ""
        if losses:
            text += "Lost for good: " + "; ".join(dict.fromkeys(losses)) + ". "
        if mounted:
            text += "Unmounted first: " + ", ".join(dict.fromkeys(mounted)) + ". "
        if any(o.kind == "resize" for o in self.plan.ops):
            text += "Don't switch the computer off while it works. "
        if ask:
            from plundergear import plan_dialog
            n = len(self.plan.ops)
            tiles = [plan_dialog.Tile(self.OP_ICONS.get(o.kind, "hard-drive"), o.text, o.disk,
                                      [("DATA IS LOST", "src-tag src-tag-warn")] if o.loses else [])
                     for o in self.plan.ops]
            need = self.plan.needs()
            if not plan_dialog.ask(self._parent(), f"Apply {n} change{'s' if n > 1 else ''}?", "Apply",
                                   text=text.strip(), tiles=tiles, danger=bool(losses),
                                   notes=[("download", tr("Installs:") + " " + ", ".join(need))] if need else []):
                return
        path = holds.plan_file(self.plan, self.disks, os.getuid(), os.getgid())
        e = Entry(key="holds:apply", name="drives", icon_name="drive-harddisk")
        job = Job("holds", e, SourceRef("pacman", "holds"))
        job.target = path
        job.items = list(self.plan.ops)
        job.parts = self.plan.needs()
        self.applying = Plan()
        for o in self.plan.ops:
            self.applying.add(o)
        self.plan.clear()
        self.cargo.installer.add(job)
        self._redraw()
