"""Deck's own layout (user 11-30): which cards show, in what order, large or small - set in Deck's edit mode
(Edit button: an eye on each card shows / hides it, cards are dragged to a new place). Kept in settings."""

import os
from typing import Callable, Dict, List, Optional

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from plundergear import settings  # noqa: E402

KEY = "deck_layout"
# the status cards on top, and the live monitor ("gpu" = every graphics card, one after the other)
SECTIONS: Dict[str, List[str]] = {
    # user 11-30: what needs a look first, the helpers after
    # "updates" is no card here any more (user 12-09): its own strip above them, never mixed in by Customise
    # user 12-09 (more cards, a new order): what keeps the system safe first (undo, news before an update, the
    # drives, the heat), then space, then games, then the helpers. A saved order keeps its own; a new card joins
    # behind the one it follows here.
    "cards": ["snapshots", "archnews", "drives", "temps", "sysdrive", "cleanup", "checkup", "proton", "firstaid",
              "boot", "tweaks", "microphone"],
    "live": ["cpu", "gpu", "mem", "net", "disk", "procs", "space"],
    "ship": ["ship"],
    "updates": ["updates"],              # user 12-09: the Updates strip - only shown / hidden, never moved
}
WIDE = {"cpu", "gpu", "mem"}
# user 12-10: the status cards are always small; Right now starts large, its size set by its title ("sized" =
# the user picked one - an older saved "small" was only the old default)
ALWAYS_SMALL = {"cards"}
FIXED = {"ship", "updates"}                         # only shown / hidden, never moved             # large live cards across the whole width; the rest two side by side


def load() -> dict:
    """{section: {"order": [...], "hidden": [...], "small": bool}} - ids it doesn't know go, new ones join
    behind the card they follow by default (an update adding a card keeps the user's order)."""
    raw = settings.get(KEY) or {}
    out = {}
    for sec, ids in SECTIONS.items():
        r = raw.get(sec) if isinstance(raw.get(sec), dict) else {}
        order = [i for i in r.get("order", []) if i in ids]
        for n, i in enumerate(ids):
            if i not in order:
                order.insert(order.index(ids[n - 1]) + 1 if n else 0, i)
        out[sec] = {"order": order, "hidden": [i for i in r.get("hidden", []) if i in ids],
                    "small": sec in ALWAYS_SMALL or (bool(r.get("small")) and bool(r.get("sized")))
                             or bool(os.environ.get("PLUNDERGEAR_DECK_SMALL")),
                    "sized": bool(r.get("sized"))}
        if sec == "live":                # user 12-02: one of several graphics cards hidden (by its name)
            out[sec]["gpu_hidden"] = [n for n in r.get("gpu_hidden", []) if isinstance(n, str)]
    return out


def save(lay: dict):
    settings.set(KEY, lay)


def reset():
    settings.set(KEY, {})


def move(lay: dict, sec: str, what: str, onto: str, after: bool):
    order = lay[sec]["order"]
    if what == onto or what not in order or onto not in order:
        return
    order.remove(what)
    order.insert(order.index(onto) + (1 if after else 0), what)


# ---------------------------------------------------------------- edit mode: one card


class Grip(Gtk.DrawingArea):
    """The 'you can move me' mark on a card in edit mode: six dots in a slim pill on the card's left edge."""
    W, H = 12, 30

    def __init__(self):
        super().__init__()
        # no window of its own: a windowed DrawingArea takes the clicks even as a pass-through overlay
        # (the card under it couldn't be picked up by its grip)
        self.set_has_window(False)
        self.set_size_request(self.W, self.H)
        self.connect("draw", self._draw)

    def _draw(self, _w, cr):
        from plundergear import theme
        r, g, b = (int(theme.P["accent"][i:i + 2], 16) / 255 for i in (1, 3, 5))
        h, w = self.H, self.W
        cr.new_sub_path()
        cr.arc(w / 2, w / 2, w / 2, 3.1416, 0)
        cr.arc(w / 2, h - w / 2, w / 2, 0, 3.1416)
        cr.close_path()
        cr.set_source_rgba(r, g, b, 0.22)
        cr.fill()
        cr.set_source_rgba(r, g, b, 0.95)
        for i in range(2):
            for j in range(3):
                cr.arc(w / 2 - 2.5 + i * 5, h / 2 - 6 + j * 6, 1.4, 0, 6.2832)
                cr.fill()


def _eye_image(hidden: bool) -> Gtk.Image:
    """One eye everywhere (user 11-30): the theme's view-visible, always 16 px and drawn in our colours -
    shown cards bright, hidden ones dim."""
    from plundergear import theme
    img = Gtk.Image()
    info = Gtk.IconTheme.get_default().lookup_icon("view-visible-symbolic", 16, Gtk.IconLookupFlags.FORCE_SIZE)
    if info is not None:
        rgba = Gdk.RGBA()
        rgba.parse(theme.P["fg_dim"] if hidden else theme.P["accent"])
        try:
            pb, _sym = info.load_symbolic(rgba, None, None, None)
            img.set_from_pixbuf(pb)
            return img
        except Exception:                                # noqa: BLE001 - fall back to the plain name
            pass
    img.set_from_icon_name("view-visible-symbolic", Gtk.IconSize.MENU)
    img.set_pixel_size(16)
    return img


def editable(widget: Gtk.Widget, sec: str, cid: str, hidden: bool,
             on_toggle: Callable[[str, str], None], grid: "Optional[EditGrid]" = None,
             inner_eyes: bool = False) -> Gtk.Widget:
    """The card in edit mode: clicks don't open it, the eye in its corner shows or hides it, and (movable
    ones) it is picked up and dragged in its EditGrid - the others slide out of its way."""
    movable = cid not in FIXED and grid is not None
    ev = Gtk.EventBox()
    # the card's own buttons don't take the clicks now - unless cards inside have their own eyes (graphics)
    ev.set_above_child(not inner_eyes)
    # its own window: the grab hand belongs to this card only (a windowless box would set it on the page)
    ev.set_visible_window(True)
    ev.get_style_context().add_class("deck-edit-box")
    ev.add(widget)
    widget.get_style_context().add_class("deck-edit-card")
    if hidden:
        widget.get_style_context().add_class("deck-edit-hidden")
    ov = Gtk.Overlay()
    ov.add(ev)
    ev.set_margin_top(10)                 # the eye sits on the card's top-right corner, over nothing of it
    ev.set_margin_end(10)
    if not movable:
        widget.get_style_context().add_class("deck-edit-fixed")
        return _with_eye(ov, sec, cid, hidden, on_toggle)
    ev.set_margin_start(6)                # ... and the grip on its left edge, half outside it
    ev.connect("realize", lambda w: _cursor(w, "grab"))
    grip = Grip()
    grip.set_halign(Gtk.Align.START)
    grip.set_valign(Gtk.Align.CENTER)
    grip.set_tooltip_text("Drag it to move it")
    ov.add_overlay(grip)
    ov.set_overlay_pass_through(grip, True)
    ev.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                  Gdk.EventMask.POINTER_MOTION_MASK)
    ev.connect("button-press-event", lambda w, e: grid.press(cid, ov, w, e))
    ev.connect("motion-notify-event", lambda w, e: grid.motion(cid, w, e))
    ev.connect("button-release-event", lambda w, e: grid.release(cid, w, e))
    return _with_eye(ov, sec, cid, hidden, on_toggle)


def _cursor(w: Gtk.Widget, name: str):
    win = w.get_window()
    if win is not None:
        win.set_cursor(Gdk.Cursor.new_from_name(w.get_display(), name) if name else None)


# ---------------------------------------------------------------- edit mode: the cards of a section
GAP = 14
SLIDE = 0.22                              # each frame a card goes this part of the way to its place (PlunderHub's)
THRESHOLD = 4                             # px the pointer moves before a press becomes a drag


class _Fixed(Gtk.Fixed):
    """Places the cards where EditGrid says; asks for no width of its own (it takes what Deck gives) and for
    the height of the laid-out cards."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def do_get_preferred_width(self):
        return 0, 0

    def do_get_preferred_height(self):
        return self.owner.height, self.owner.height


class EditGrid(Gtk.Overlay):
    """A section's cards in edit mode, laid out by hand (as Deck shows them: a grid of `per_line`, or
    Right now's large rows - wide cards across, the others two side by side). Pick one up and drag it: it
    follows the pointer, its place shows faintly, and the other cards slide out of its way to where they
    will be (PlunderHub's Edit order). on_order(order) after a drop that changed something."""

    def __init__(self, per_line: int, rows: bool, on_order: Callable[[List[str]], None]):
        super().__init__()
        self.per_line, self.rows, self.on_order = per_line, rows, on_order
        self.items: Dict[str, tuple] = {}
        self.order: List[str] = []
        self.height = 10
        self.width = 0
        self.slots: Dict[str, tuple] = {}
        self.pos: Dict[str, List[float]] = {}
        self.drag: Optional[dict] = None
        self._tick_id = 0
        self._idle = 0
        self.fixed = _Fixed(self)
        self.add(self.fixed)
        # the picked-up card is drawn over the cards by the grid itself (after them): a widget on top would
        # take the pointer from the cards
        self.connect_after("draw", self._draw_floater)
        self.fixed.connect("size-allocate", self._allocated)
        self.connect("destroy", lambda *_: self._stop())

    def set_items(self, items):
        """[(id, widget, wide)] - the cards, made with editable(..., grid=self)."""
        self.items = {cid: (w, wide) for cid, w, wide in items}
        self.order = [cid for cid, _w, _wide in items]
        for cid in self.order:
            self.fixed.put(self.items[cid][0], 0, 0)

    def dragging(self) -> bool:
        return self.drag is not None

    # --- layout
    def _allocated(self, _w, alloc):
        if alloc.width != self.width and not self._idle:
            # not from inside size-allocate - GTK drops a resize queued there
            self._idle = GLib.idle_add(self._first_layout, alloc.width)

    def _first_layout(self, width):
        self._idle = 0
        self.width = width
        self._layout(animate=False)
        return False

    def _layout(self, animate: bool):
        W = self.width
        if W <= 0:
            return
        slots = {}
        if self.rows:                             # Right now, large
            half = (W - GAP) / 2
            y, pending = 0.0, None
            for cid in self.order:
                w, wide = self.items[cid]
                if wide:
                    if pending is not None:
                        y += pending
                        pending = None
                    h = w.get_preferred_height_for_width(W)[1]
                    slots[cid] = (0, y, W, h)
                    y += h + GAP
                elif pending is None:
                    h = w.get_preferred_height_for_width(int(half))[1]
                    slots[cid] = (0, y, half, h)
                    pending = h + GAP
                    first = cid
                else:
                    h = w.get_preferred_height_for_width(int(half))[1]
                    h = max(h, slots[first][3])
                    slots[first] = slots[first][:3] + (h,)
                    slots[cid] = (half + GAP, y, half, h)
                    y += h + GAP
                    pending = None
            if pending is not None:
                y += pending
            height = y - GAP
        else:                                     # a grid of equal cards, like Deck's FlowBox
            if not self.order:
                return
            minw = max(self.items[c][0].get_preferred_width()[0] for c in self.order)
            cols = max(1, min(self.per_line, int((W + GAP) // (minw + GAP))))
            cw = (W - GAP * (cols - 1)) / cols
            ch = max(self.items[c][0].get_preferred_height_for_width(int(cw))[1] for c in self.order)
            for i, cid in enumerate(self.order):
                slots[cid] = ((i % cols) * (cw + GAP), (i // cols) * (ch + GAP), cw, ch)
            rows_n = (len(self.order) + cols - 1) // cols
            height = rows_n * (ch + GAP) - GAP
        self.slots = slots
        for cid, (x, y, w, h) in slots.items():
            widget = self.items[cid][0]
            if widget.get_size_request() != (int(w), int(h)):
                widget.set_size_request(int(w), int(h))
            if not animate or cid not in self.pos:
                self.pos[cid] = [x, y]
                self.fixed.move(widget, int(x), int(y))
        if int(height) != self.height:
            self.height = int(height)
            self.fixed.queue_resize()
        if animate:
            self._start()

    # --- animation
    def _start(self):
        if not self._tick_id:
            self._tick_id = GLib.timeout_add(16, self._tick)

    def _stop(self):
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = 0

    def _tick(self):
        busy = False
        self._autoscroll()
        for cid, (tx, ty, _w, _h) in self.slots.items():
            p = self.pos.setdefault(cid, [tx, ty])
            if abs(p[0] - tx) > 0.5 or abs(p[1] - ty) > 0.5:
                p[0] += (tx - p[0]) * SLIDE
                p[1] += (ty - p[1]) * SLIDE
                busy = True
            else:
                p[0], p[1] = tx, ty
            self.fixed.move(self.items[cid][0], int(p[0]), int(p[1]))
        if busy or self.drag:
            return True
        self._tick_id = 0
        return False

    # --- the drag
    def _grid_xy(self, e):
        return self._grid_xy_root(e.x_root, e.y_root)

    def _grid_xy_root(self, xr, yr):
        """The pointer in the grid's own coordinates (from the screen: the cards move under it)."""
        win = self.fixed.get_window()
        if win is None:
            return 0, 0
        _ok, ox, oy = win.get_origin()
        a = self.fixed.get_allocation()
        return xr - ox - a.x, yr - oy - a.y

    def press(self, cid, card, ev, e):
        if e.button != 1 or e.type != Gdk.EventType.BUTTON_PRESS:
            return False
        gx, gy = self._grid_xy(e)
        x, y = self.pos.get(cid, (0, 0))
        self.drag = {"cid": cid, "card": card, "ev": ev, "x0": e.x_root, "y0": e.y_root, "dx": gx - x,
                     "dy": gy - y, "moved": False, "start": list(self.order), "fx": x, "fy": y, "surf": None}
        _cursor(ev, "grabbing")
        return True

    def motion(self, cid, ev, e):
        d = self.drag
        if d is None or d["cid"] != cid:
            return False
        if not d["moved"]:
            if abs(e.x_root - d["x0"]) + abs(e.y_root - d["y0"]) < THRESHOLD:
                return True
            d["moved"] = True
            card = d["card"]
            a = card.get_allocation()
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, a.width), max(1, a.height))
            card.draw(cairo.Context(surf))
            d["surf"] = surf
            card.set_opacity(0.22)                # its place, faint - the cards make room around it
            self._start()
        d["xr"], d["yr"] = e.x_root, e.y_root
        self._drag_to()
        return True

    def _drag_to(self):
        d = self.drag
        gx, gy = self._grid_xy_root(d["xr"], d["yr"])
        # kept inside the grid and the part of it on screen, shadow and all (PlunderHub's lifted cover): it
        # never sticks out of its frame or under the page's edge
        sw, sh = d["surf"].get_width(), d["surf"].get_height()
        top, bottom = self._visible()
        m = 12                                    # the shadow's reach
        d["fx"] = max(0, min(self.width - sw, gx - d["dx"]))
        d["fy"] = max(top, min(max(top, bottom - sh - m), gy - d["dy"]))
        self.queue_draw()
        cid = d["cid"]
        # the place under the dragged card's centre (inside a card's place - between places nothing changes,
        # so it doesn't flicker back and forth): it moves there, the others make room
        w, h = d["surf"].get_width(), d["surf"].get_height()
        cx, cy = d["fx"] + w / 2, d["fy"] + h / 2
        target = next((c for c in self.order if self.slots.get(c) and
                       self.slots[c][0] <= cx <= self.slots[c][0] + self.slots[c][2] and
                       self.slots[c][1] <= cy <= self.slots[c][1] + self.slots[c][3]), cid)
        if target != cid:
            ti = self.order.index(target)
            self.order.remove(cid)
            self.order.insert(ti, cid)
            self._layout(animate=True)

    def _scroller(self):
        sw = self.get_parent()
        while sw is not None and not isinstance(sw, Gtk.ScrolledWindow):
            sw = sw.get_parent()
        return sw

    def _visible(self):
        """The grid's part the page shows: (top, bottom) in the grid's own coordinates."""
        sw = self._scroller()
        if sw is None:
            return 0, self.height
        c = self.fixed.translate_coordinates(sw, 0, 0)
        if c is None:
            return 0, self.height
        top = max(0, -c[1])
        return top, min(self.height, top + sw.get_allocated_height() - max(0, c[1]))

    def _autoscroll(self):
        """Near the page's visible top / bottom while dragging: the page scrolls (PlunderHub's way)."""
        d = self.drag
        if not d or not d["moved"] or "yr" not in d:
            return
        sw = self.get_parent()
        while sw is not None and not isinstance(sw, Gtk.ScrolledWindow):
            sw = sw.get_parent()
        if sw is None or sw.get_window() is None:
            return
        _ok, _ox, oy = sw.get_window().get_origin()
        a = sw.get_allocation()
        y = d["yr"] - oy - a.y
        edge, top, bottom = 56, 0, a.height
        speed = (-(edge - y) if y < top + edge else (y - bottom + edge) if y > bottom - edge else 0) / edge
        if not speed:
            return
        adj = sw.get_vadjustment()
        old = adj.get_value()
        adj.set_value(max(adj.get_lower(), min(adj.get_upper() - adj.get_page_size(),
                                               old + max(-1.0, min(1.0, speed)) * 18)))
        if adj.get_value() != old:
            self._drag_to()                       # the pointer stays on screen: over the cards it moved

    def release(self, cid, ev, e):
        d = self.drag
        if d is None or d["cid"] != cid:
            return False
        self.drag = None
        _cursor(ev, "grab")
        d["card"].set_opacity(1.0)
        self.queue_draw()
        self._start()
        if d["moved"] and self.order != d["start"]:
            self.on_order(list(self.order))
        return True

    def _draw_floater(self, _w, cr):
        d = self.drag
        if d is None or not d["moved"] or d["surf"] is None:
            return False
        surf = d["surf"]
        # a soft shadow under it, then the card itself, a little lifted
        # the card (its eye / grip room off): 6 px in from the left, 10 down, 10 in from the right
        x, y, w, h = d["fx"] + 6, d["fy"] + 10, surf.get_width() - 16, surf.get_height() - 10
        for grow, alpha in ((10, 0.05), (6, 0.08), (3, 0.12)):          # a soft shadow, a little lower
            r = 16 + grow
            cx, cy, cw, chh = x - grow, y - grow + 8, w + 2 * grow, h + 2 * grow
            cr.new_sub_path()
            cr.arc(cx + cw - r, cy + r, r, -1.5708, 0)
            cr.arc(cx + cw - r, cy + chh - r, r, 0, 1.5708)
            cr.arc(cx + r, cy + chh - r, r, 1.5708, 3.1416)
            cr.arc(cx + r, cy + r, r, 3.1416, 4.7124)
            cr.close_path()
            cr.set_source_rgba(0, 0, 0, alpha)
            cr.fill()
        cr.set_source_surface(surf, d["fx"], d["fy"])
        cr.paint_with_alpha(0.96)
        return False


def _with_eye(ov: Gtk.Overlay, sec: str, cid: str, hidden: bool, on_toggle) -> Gtk.Widget:
    eye = Gtk.Button()
    eye.set_relief(Gtk.ReliefStyle.NONE)
    eye.get_style_context().add_class("deck-eye")
    if hidden:
        eye.get_style_context().add_class("deck-eye-off")
    eye.add(_eye_image(hidden))
    eye.set_size_request(28, 28)
    eye.set_tooltip_text("Show it on Deck" if hidden else "Hide it from Deck")
    eye.set_halign(Gtk.Align.END)
    eye.set_valign(Gtk.Align.START)
    eye.set_margin_top(0)
    eye.set_margin_end(0)
    eye.connect("clicked", lambda *_: on_toggle(sec, cid))
    ov.add_overlay(eye)
    return ov
