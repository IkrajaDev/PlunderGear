"""Layouts that fold on a narrow window (small screen / big scale, user 12-10: readable everywhere, nothing
off-screen, no sideways scrolling).

Flex  - a Box that stands its children side by side while they fit and under each other when they don't.
Cols  - a grid of same-width cells in up to `cols` columns; fewer columns when the room is narrower.
wrap  - a FlowBox for a line of buttons / pills that breaks onto a new line.

Both Flex and Cols ask only for the width of their folded form (so a page can be narrow) and for the natural
width of the wide form. They pick the form from the width they get, after that allocation (GTK drops a resize
queued from inside size-allocate) and with a little slack on the way back, so a scrollbar that comes and goes
with the height can't make them flip back and forth.
"""
from typing import List, Optional

from gi.repository import GLib, Gtk

SLACK = 24


def _shown(widget) -> List[Gtk.Widget]:
    return [c for c in widget.get_children() if c.get_visible()]


class Flex(Gtk.Box):
    def __init__(self, spacing: int = 0, folded_spacing: Optional[int] = None, whole: bool = False, soft: int = 0):
        """whole: folds as soon as a text would be cut (…), not only when the least widths don't fit.
        soft: folds when a child would get less than this many px of the width it would like (a wrapping text
        squeezed to a word per line - user 12-15: "6 u-p-d-at-es" on a hero card at text size 150)."""
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
        self._whole = int(whole)
        self._soft = soft
        self._wide_spacing = spacing
        self._folded_spacing = spacing if folded_spacing is None else folded_spacing
        self._idle = 0
        self.connect("size-allocate", self._allocated)
        self.connect("destroy", self._stop)

    def folded(self) -> bool:
        return self.get_orientation() == Gtk.Orientation.VERTICAL

    def _frame(self) -> int:
        """Its own CSS padding + border (a card's look on the Flex itself): left out, it folded too late."""
        ctx = self.get_style_context()
        st = ctx.get_state()
        p, b = ctx.get_padding(st), ctx.get_border(st)
        return p.left + p.right + b.left + b.right

    def _wide_min(self) -> int:
        kids = _shown(self)
        if self._soft:
            ws = [c.get_preferred_width() for c in kids]
            need = sum(max(m, min(n, self._soft)) for m, n in ws)
        else:
            need = sum(c.get_preferred_width()[self._whole] for c in kids)
        return need + self._wide_spacing * max(0, len(kids) - 1) + self._frame()

    def do_get_preferred_width(self):
        kids = _shown(self)
        if not kids:
            return 0, 0
        f = self._frame()
        least = max(c.get_preferred_width()[0] for c in kids) + f
        nat = sum(c.get_preferred_width()[1] for c in kids) + self._wide_spacing * (len(kids) - 1) + f
        return least, max(least, nat)


    def do_get_preferred_width_for_height(self, _height):
        # a scroller asks this one (GtkViewport): the same answer, or the box's own wide sum comes back
        return self.do_get_preferred_width()
    def _allocated(self, _w, alloc):
        need = self._wide_min()
        fold = alloc.width < need if not self.folded() else alloc.width < need + SLACK
        if fold != self.folded() and not self._idle:
            self._idle = GLib.idle_add(self._set, fold)

    def _set(self, fold: bool):
        self._idle = 0
        w = self.get_allocated_width()
        if w > 1:                                # decided again on the width it has NOW: a wider allocation that came
            need = self._wide_min()              # while this waited was dropped, and it stayed folded (user 12-15)
            fold = w < need if not self.folded() else w < need + SLACK
        if fold != self.folded():
            self.set_orientation(Gtk.Orientation.VERTICAL if fold else Gtk.Orientation.HORIZONTAL)
            self.set_spacing(self._folded_spacing if fold else self._wide_spacing)
            if self._soft:                       # a hero's buttons under its text: their own width, at the left
                for c in self.get_children():
                    if self.query_child_packing(c)[3] == Gtk.PackType.END:
                        if not hasattr(c, "_flex_halign"):
                            c._flex_halign = c.get_halign()
                        c.set_halign(Gtk.Align.START if fold else c._flex_halign)
            self.queue_resize()
        return False

    def _stop(self, *_a):
        if getattr(self, "_idle", 0):
            GLib.source_remove(self._idle)
            self._idle = 0


class Cols(Gtk.Grid):
    """add(cell, new_line=False): cells in order; new_line starts a new line (in the widest form only - folded,
    the cells just follow each other)."""

    def __init__(self, cols: int, spacing: int = 10, least_cols: int = 1, only=None):
        """only: the column counts allowed, e.g. (3, 1) - three steps side by side or under each other,
        never 2 + 1."""
        super().__init__(column_spacing=spacing, row_spacing=spacing, column_homogeneous=True)
        self.most, self.least = cols, max(1, min(least_cols, cols))
        self.only = tuple(only) if only else None
        self.cols = cols
        self.cells: List[tuple] = []
        self._idle = 0
        self.connect("size-allocate", self._allocated)
        self.connect("destroy", self._stop)

    def add_cell(self, cell: Gtk.Widget, new_line: bool = False):
        self.cells.append((cell, new_line))
        self._place_one(len(self.cells) - 1)

    def keep_place(self):
        """An empty cell that holds a column (a lone card stays half wide); left out once folded."""
        spacer = Gtk.Box()
        spacer._reflow_spacer = True
        self.add_cell(spacer)

    def _cells(self, cols: int):
        return [(c, n) for c, n in self.cells if cols == self.most or not getattr(c, "_reflow_spacer", False)]

    def _spots(self, cols: int):
        spots, n = [], 0
        for _c, new_line in self._cells(cols):
            if new_line and cols == self.most and n % cols:
                n += cols - n % cols
            spots.append((n % cols, n // cols))
            n += 1
        return spots

    def _place_one(self, i: int):
        self._relayout()

    def _relayout(self):
        for c, _n in self.cells:
            if c.get_parent() is self:
                self.remove(c)
        for (c, _n), (x, y) in zip(self._cells(self.cols), self._spots(self.cols)):
            self.attach(c, x, y, 1, 1)
            if getattr(c, "_reflow_spacer", False):
                c.show()

    def _cell(self):
        kids = [c for c, _n in self.cells if c.get_visible()]
        if not kids:
            return 0, 0
        return (max(c.get_preferred_width()[0] for c in kids), max(c.get_preferred_width()[1] for c in kids))

    def _width(self, cols: int, each: int) -> int:
        return cols * each + (cols - 1) * self.get_column_spacing()

    def do_get_preferred_width(self):
        least, nat = self._cell()
        if not least and not nat:
            return 0, 0
        n = min(self.most, max(1, len([c for c, _n in self.cells if c.get_visible()])))
        lo = self._width(min(self.least, n), least)
        return lo, max(lo, self._width(n, nat))


    def do_get_preferred_width_for_height(self, _height):
        # a scroller asks this one (GtkViewport): the same answer, or the box's own wide sum comes back
        return self.do_get_preferred_width()
    def _fits(self, width: int) -> int:
        least, _nat = self._cell()
        cols = self.most
        while cols > self.least and (self._width(cols, least) > width
                                     or (self.only and cols not in self.only)):
            cols -= 1
        return cols

    def _allocated(self, _w, alloc):
        want = self._fits(alloc.width)
        if want > self.cols and self._fits(alloc.width - SLACK) <= self.cols:
            want = self.cols                              # growing back: only with some slack
        if want != self.cols and not self._idle:
            self._idle = GLib.idle_add(self._set, want)

    def _set(self, cols: int):
        self._idle = 0
        if cols != self.cols:
            self.cols = cols
            self._relayout()
            self.queue_resize()
        return False

    def _stop(self, *_a):
        if getattr(self, "_idle", 0):
            GLib.source_remove(self._idle)
            self._idle = 0


class Wrap(Gtk.Box):
    """A line of chips / buttons / words that breaks onto the next line when it doesn't fit - as many on a
    line as really fit (GTK3's FlowBox gives every place the widest one's width). add_item(w), clear()."""

    def __init__(self, spacing: int = 8, line_spacing: Optional[int] = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,
                         spacing=spacing if line_spacing is None else line_spacing)
        self._gap = spacing
        self.items: List[Gtk.Widget] = []
        self._lines: List[int] = []                     # how many items on each line now
        self._idle = 0
        self.connect("size-allocate", self._allocated)
        self.connect("destroy", self._stop)

    def add_item(self, widget: Gtk.Widget):
        self.items.append(widget)
        self._lay(self._lines[:-1] + [self._lines[-1] + 1] if self._lines else [1])

    def clear(self):
        for line in self.get_children():
            for w in line.get_children():
                line.remove(w)
            self.remove(line)
        self.items, self._lines = [], []

    def _lay(self, lines: List[int]):
        for line in self.get_children():
            for w in line.get_children():
                line.remove(w)
            self.remove(line)
        i = 0
        for n in lines:
            row = Gtk.Box(spacing=self._gap)
            for w in self.items[i:i + n]:
                row.pack_start(w, False, False, 0)
            i += n
            row.show()
            self.pack_start(row, False, False, 0)
        self._lines = list(lines)

    def _shown(self) -> List[Gtk.Widget]:
        return [w for w in self.items if w.get_visible()]

    def do_get_preferred_width(self):
        kids = self._shown()
        if not kids:
            return 0, 0
        least = max(w.get_preferred_width()[0] for w in kids)
        nat = sum(w.get_preferred_width()[1] for w in kids) + self._gap * (len(kids) - 1)
        return least, max(least, nat)

    def do_get_preferred_width_for_height(self, _height):
        return self.do_get_preferred_width()

    def _fit(self, width: int) -> List[int]:
        lines, used = [], None
        for w in self.items:
            ww = w.get_preferred_width()[1] if w.get_visible() else 0
            if used is None or (used + self._gap + ww > width and ww):
                lines.append(1)
                used = ww
            else:
                lines[-1] += 1
                used += (self._gap + ww) if ww else 0
        return lines

    def _allocated(self, _w, alloc):
        if alloc.width <= 1 or not self.items:
            return
        want = self._fit(alloc.width)
        if want == self._lines:
            return
        if len(want) < len(self._lines) and len(self._fit(alloc.width - SLACK)) >= len(self._lines):
            return                                      # growing back: only with some slack
        if not self._idle:
            self._idle = GLib.idle_add(self._set, alloc.width)

    def _set(self, width: int):
        self._idle = 0
        want = self._fit(width)
        if want != self._lines:
            self._lay(want)
            self.queue_resize()
        return False

    def _stop(self, *_a):
        if getattr(self, "_idle", 0):
            GLib.source_remove(self._idle)
            self._idle = 0


def wrap(spacing: int = 8) -> Wrap:
    return Wrap(spacing)


def wrap_add(f: Wrap, widget: Gtk.Widget):
    f.add_item(widget)


class AtLeast(Gtk.Box):
    """A Box that wants `width` px when there is room (its natural width), yet can get as narrow as its
    content allows - set_size_request would make the window wider than a small screen."""

    def __init__(self, width: int, **kw):
        super().__init__(**kw)
        self._want = width

    def do_get_preferred_width(self):
        least, nat = Gtk.Box.do_get_preferred_width(self)
        return least, max(nat, self._want)

    def do_get_preferred_width_for_height(self, _height):
        # a scroller asks this one (GtkViewport): the same answer, or the box's own wide sum comes back
        return self.do_get_preferred_width()


class Droppable(Gtk.Box):
    """A Box (e.g. a table) with a column it can do without: on a narrow window the widgets given to
    droppable() hide, and show again once there is room. Asks only for the width without them."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self._drop: List[Gtk.Widget] = []
        self._gap = 0
        self._dropped = False
        self._idle = 0
        self.connect("size-allocate", self._allocated)
        self.connect("destroy", self._stop)

    def droppable(self, widgets: List[Gtk.Widget], gap: int):
        """widgets: the cells of the column (one per row); gap: the row's spacing that goes with each."""
        self._drop = list(widgets)
        self._gap = gap
        if self._dropped:
            for w in self._drop:
                w.hide()

    def _saves(self) -> int:
        widths = [w.get_preferred_width()[0] for w in self._drop]
        return (max(widths) + self._gap) if widths else 0

    def do_get_preferred_width(self):
        least, nat = Gtk.Box.do_get_preferred_width(self)
        if not self._dropped:
            least = max(0, least - self._saves())
        return least, nat


    def do_get_preferred_width_for_height(self, _height):
        # a scroller asks this one (GtkViewport): the same answer, or the box's own wide sum comes back
        return self.do_get_preferred_width()
    def _allocated(self, _w, alloc):
        if not self._drop:
            return
        least = Gtk.Box.do_get_preferred_width(self)[0]
        if self._dropped:
            want = alloc.width < least + self._saves() + SLACK
        else:
            want = alloc.width < least
        if want != self._dropped and not self._idle:
            self._idle = GLib.idle_add(self._set, want)

    def _set(self, drop: bool):
        self._idle = 0
        if drop != self._dropped:
            self._dropped = drop
            for w in self._drop:
                w.set_visible(not drop)
            self.queue_resize()
        return False

    def _stop(self, *_a):
        if getattr(self, "_idle", 0):
            GLib.source_remove(self._idle)
            self._idle = 0


def card_box(classes, vertical: bool, spacing: int) -> Gtk.Box:
    """The pages' card: a plain Box; a side-by-side hero card (text + its buttons) is a Flex that puts the buttons
    under the text before the text would be squeezed to a word per line (user 12-15, text size 150)."""
    hero = not vertical and any(c in ("hero", "warn-hero") for c in classes)
    if hero:
        from plundergear import theme
        box = Flex(spacing=spacing, folded_spacing=10, soft=int(200 * theme.text_scale_now() / 100))
    else:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                      spacing=spacing)
    for c in ("card",) + tuple(classes):
        if c:
            box.get_style_context().add_class(c)
    return box
