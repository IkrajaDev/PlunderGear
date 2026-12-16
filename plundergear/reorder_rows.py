# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Rows put in order by dragging, the others sliding out of the way as it goes (user 12-16: "like in PlunderHub").

PlunderHub draws its covers itself (reorder_view.py); these rows hold real widgets (labels, a Hide button), so this
is a container that places them itself: each row has a place it slides to (on the ~60 fps frame clock), the
picked-up one follows the pointer on top of the others, lifted. Near the top or bottom of the page it scrolls.
on_change gets the new key order once a row is dropped (and has slid into its place)."""

from typing import Callable, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

GAP = 10
THRESHOLD = 4                 # px the pointer moves before a press becomes a drag
EASE = 0.28                   # each frame closes this much of the way to the place
EDGE = 56                     # px from the page's visible top / bottom where it scrolls
EDGE_SPEED = 16               # px per frame at the very edge


def _cursor(widget: Gtk.Widget, name: Optional[str]):
    win = widget.get_window()
    if win is not None:
        win.set_cursor(Gdk.Cursor.new_from_name(widget.get_display(), name) if name else None)


class ReorderRows(Gtk.Fixed):
    def __init__(self, on_change: Callable[[List[str]], None]):
        super().__init__()
        self.rows: List[tuple] = []           # (key, widget) in the shown order
        self.y: Dict[str, float] = {}         # where each row is drawn now (slides to target)
        self.target: Dict[str, float] = {}
        self.heights: Dict[str, int] = {}
        self.total = 0
        self.drag: Optional[dict] = None
        self.on_change = on_change
        self._tick: Optional[int] = None
        self._hand = None                     # the row whose hand cursor is on the window now
        self.connect("unrealize", lambda *_: (self._stop(), self._hand_off()))

    # ------------------------------------------------------------ rows
    def add_row(self, key: str, widget: Gtk.Widget, movable: bool = True):
        self.rows.append((key, widget))
        self.put(widget, 0, 0)
        if movable:
            widget.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                              | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK
                              | Gdk.EventMask.LEAVE_NOTIFY_MASK)
            widget.connect("button-press-event", self._press, key)
            widget.connect("motion-notify-event", self._motion, key)
            widget.connect("button-release-event", self._release, key)
            # the row has no window of its own: the hand goes on the page's window only while the pointer is
            # over the row (user 12-16: it was the cursor everywhere)
            widget.connect("enter-notify-event", self._enter)
            widget.connect("leave-notify-event", self._leave)
            widget.connect("unrealize", lambda w: self._hand_off() if self._hand is w else None)

    def _enter(self, w, _e):
        if not self.drag:
            self._hand = w
            _cursor(w, "grab")
        return False

    def _leave(self, w, e):
        if e.detail == Gdk.NotifyType.INFERIOR or (self.drag and self.drag["on"]):
            return False                       # onto a button inside it, or carried along
        self._hand_off()
        return False

    def _hand_off(self):
        if self._hand is not None:
            _cursor(self._hand, None)
            self._hand = None

    def order(self) -> List[str]:
        return [k for k, _ in self.rows]

    def _lifted(self, key: str) -> bool:
        return bool(self.drag and self.drag["on"] and self.drag["key"] == key)

    # ------------------------------------------------------------ size and places
    def _layout(self, width: int):
        hs, places, y = {}, {}, 0
        for k, w in self.rows:
            hs[k] = max(1, w.get_preferred_height_for_width(max(1, width))[1])
            places[k] = y
            y += hs[k] + GAP
        return places, hs, max(0, y - GAP)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_get_preferred_width(self):
        m = max([w.get_preferred_width()[0] for _k, w in self.rows] or [0])
        return m, m

    def do_get_preferred_height_for_width(self, width):
        h = self._layout(width)[2]
        return h, h

    def do_get_preferred_height(self):
        return self.do_get_preferred_height_for_width(self.do_get_preferred_width()[1])

    def do_size_allocate(self, alloc):
        self.set_allocation(alloc)
        self.target, self.heights, self.total = self._layout(alloc.width)
        moving = False
        for k, w in self.rows:
            if k not in self.y:
                self.y[k] = self.target[k]
            y = self.drag["y"] if self._lifted(k) else self.y[k]
            if not self._lifted(k) and abs(self.y[k] - self.target[k]) > 0.5:
                moving = True
            r = Gdk.Rectangle()
            r.x, r.y, r.width, r.height = alloc.x, alloc.y + int(round(y)), alloc.width, self.heights[k]
            w.size_allocate(r)
        # the lifted row's shadow reaches past the rows' own space: drawn, not cut off (user 12-16)
        clip = Gdk.Rectangle()
        clip.x, clip.y, clip.width, clip.height = alloc.x - 24, alloc.y - 24, alloc.width + 48, alloc.height + 56
        for _k, w in self.rows:
            inner = w.get_child() if isinstance(w, Gtk.Bin) and w.get_child() is not None else w
            if inner is not w:                    # an event box keeps its own space: its row's shadow too
                w.set_clip(Gdk.rectangle_union(w.get_allocation(), inner.get_clip()))
            clip = Gdk.rectangle_union(clip, w.get_clip())
        self.set_clip(clip)
        if moving:
            self._start()

    def do_draw(self, cr):
        top = None
        for k, w in self.rows:                 # the lifted one last: over the others
            if self._lifted(k):
                top = w
                continue
            self.propagate_draw(w, cr)
        if top is not None:
            self.propagate_draw(top, cr)
        return False

    # ------------------------------------------------------------ the frame clock
    def _start(self):
        if self._tick is None and self.get_realized():
            self._tick = self.add_tick_callback(self._step)

    def _stop(self):
        if self._tick is not None:
            self.remove_tick_callback(self._tick)
            self._tick = None

    def _step(self, _w, _clock):
        moving = False
        for k, _ in self.rows:
            if self._lifted(k):
                continue
            t = self.target.get(k, self.y.get(k, 0))
            d = t - self.y.get(k, t)
            if abs(d) > 0.5:
                self.y[k] += d * EASE
                moving = True
            else:
                self.y[k] = t
        if self.drag and self.drag["on"]:
            self._autoscroll()
        self.queue_allocate()
        if not moving and not (self.drag and self.drag["on"]):
            self._tick = None
            return False
        return True

    def _scroller(self) -> Optional[Gtk.ScrolledWindow]:
        p = self.get_parent()
        while p is not None and not isinstance(p, Gtk.ScrolledWindow):
            p = p.get_parent()
        return p

    def _autoscroll(self):
        sw = self._scroller()
        d = self.drag
        if sw is None or d is None or "py" not in d:
            return
        got = self.translate_coordinates(sw, 0, int(d["py"]))
        if not got:
            return
        y_in, h = got[1], sw.get_allocated_height()
        step = 0.0
        if y_in < EDGE:
            step = -EDGE_SPEED * (EDGE - y_in) / EDGE
        elif y_in > h - EDGE:
            step = EDGE_SPEED * (y_in - (h - EDGE)) / EDGE
        if not step:
            return
        adj = sw.get_vadjustment()
        old = adj.get_value()
        adj.set_value(max(adj.get_lower(), min(old + step, adj.get_upper() - adj.get_page_size())))
        moved = adj.get_value() - old
        if moved:                              # the pointer stays where it is: the row goes with the page
            d["py"] += moved
            self._follow()

    # ------------------------------------------------------------ the pointer
    def _press(self, w, e, key):
        if e.button != 1 or e.type != Gdk.EventType.BUTTON_PRESS:
            return False
        got = w.translate_coordinates(self, int(e.x), int(e.y))
        if not got:
            return False
        self.drag = {"key": key, "x0": got[0], "y0": got[1], "dy": got[1] - self.y.get(key, 0),
                     "on": False, "y": self.y.get(key, 0), "py": got[1], "w": w}
        return False

    def _motion(self, w, e, key):
        d = self.drag
        if not d or d["key"] != key:
            return False
        got = w.translate_coordinates(self, int(e.x), int(e.y))
        if not got:
            return False
        if not d["on"]:
            if abs(got[1] - d["y0"]) < THRESHOLD and abs(got[0] - d["x0"]) < THRESHOLD:
                return False
            d["on"] = True
            w.get_style_context().add_class("grub-lifted")
            _cursor(w, "grabbing")
            self._start()
        d["py"] = got[1]
        self._follow()
        return True

    def _follow(self):
        """The lifted row under the pointer, and its place among the others where its middle is."""
        d = self.drag
        key = d["key"]
        h = self.heights.get(key, 0)
        d["y"] = min(max(d["py"] - d["dy"], -h / 2), self.total - h / 2)
        middle = d["y"] + h / 2
        others = [k for k, _ in self.rows if k != key]
        at, acc = len(others), 0
        for i, k in enumerate(others):
            if middle < acc + self.heights.get(k, 0) / 2:
                at = i
                break
            acc += self.heights.get(k, 0) + GAP
        now = self.order().index(key)
        if at != now:
            item = self.rows.pop(now)
            self.rows.insert(at, item)
        self.queue_allocate()

    def _release(self, w, e, key):
        d = self.drag
        self.drag = None
        if not d or e.button != 1:
            return False
        if not d["on"]:
            return False
        self.y[key] = d["y"]                   # from where it was let go, it slides into its place
        w.get_style_context().remove_class("grub-lifted")
        a = w.get_allocation()                 # still over the row: the open hand, else the usual pointer
        if 0 <= e.x < a.width and 0 <= e.y < a.height:
            self._hand = w
            _cursor(w, "grab")
        else:
            self._hand = w
            self._hand_off()
        self._start()
        self.queue_allocate()
        order = self.order()
        GLib.timeout_add(240, lambda: (self.on_change(order), False)[1])
        return True
