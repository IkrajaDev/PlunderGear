# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
# (carried over from PlunderHub's perf_guard.py)
"""Checks for the GTK3 traps that made windows slow, run by the self-test
(selftest.py) so a new button or animation can't bring one back unseen:

- hovering a button, row or tile must not lay its whole window out again
  (a Gtk.Image in it with an icon effect, a fading text colour...);
- a window left alone must not keep repainting (an endless fade or tick).

Both work on the real widgets, with the state GTK itself gives them under
the pointer, and name the widget that failed.
"""

import time
from typing import Iterator, List

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

_HOVERABLE = (Gtk.Button, Gtk.ListBoxRow, Gtk.FlowBoxChild)


def _descendants(root: Gtk.Widget) -> Iterator[Gtk.Widget]:
    """Every widget under root, the internal ones too (scrollbars...)."""
    stack = [root]
    while stack:
        widget = stack.pop()
        yield widget
        if isinstance(widget, Gtk.Container):
            kids: List[Gtk.Widget] = []
            widget.forall(lambda child, *_: kids.append(child), None)
            stack.extend(reversed(kids))


def _describe(widget: Gtk.Widget) -> str:
    classes = ".".join(widget.get_style_context().list_classes())
    text = ""
    for inner in _descendants(widget):
        if isinstance(inner, Gtk.Label) and inner.get_text().strip():
            text = inner.get_text().strip()[:30]
            break
    name = type(widget).__name__ + (f".{classes}" if classes else "")
    return f"{name} '{text}'" if text else name


def settle(window: Gtk.Widget, frames: int = 1, limit_ms: int = 250) -> int:
    """Lets GTK run until `window` has painted `frames` more frames (or the
    limit has passed); returns how many it painted."""
    clock = window.get_frame_clock()
    painted = [0]
    handler = clock.connect("after-paint", lambda *_: painted.__setitem__(0, painted[0] + 1)) if clock else None
    window.queue_draw_area(0, 0, 1, 1)
    end = time.monotonic() + limit_ms / 1000
    while painted[0] < frames and time.monotonic() < end:
        if not Gtk.main_iteration_do(False):
            time.sleep(0.002)
    if handler is not None:
        clock.disconnect(handler)
    return painted[0]


def allow_hover_relayout(widget: Gtk.Widget, reason: str) -> Gtk.Widget:
    """Marks a widget whose hover may lay its window out once, on purpose:
    its text changes colour (GTK3 lays a label out again for any colour
    change) - a filled button that needs dark text on it, say. The
    check passes it over; anything new is still caught."""
    widget.plundergear_hover_relayout = reason
    return widget


def _relayouts_on_hover(window: Gtk.Widget, widget: Gtk.Widget, count: List[int]) -> bool:
    """One try: True when hovering widget laid the window out and a
    moment with nothing done just before didn't (a timer of the app's
    own, say, isn't the widget's fault)."""
    settle(window)
    count[0] = 0
    settle(window, 2)
    if count[0]:
        return False                # busy anyway: no verdict
    widget.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
    settle(window, 2)
    widget.unset_state_flags(Gtk.StateFlags.PRELIGHT)
    settle(window, 2)
    return count[0] > 0


def hover_relayouts(window: Gtk.Widget, root: Gtk.Widget = None) -> List[str]:
    """The buttons, rows and tiles under root (default: all of window)
    whose hover lays the window out again - twice running, to be sure."""
    count = [0]
    handler = window.connect("size-allocate", lambda *_: count.__setitem__(0, count[0] + 1))
    offenders: List[str] = []
    try:
        settle(window, 2)
        for widget in list(_descendants(root or window)):
            if (not isinstance(widget, _HOVERABLE) or not widget.get_mapped() or not widget.is_sensitive()
                    or getattr(widget, "plundergear_hover_relayout", None)):
                continue
            if _relayouts_on_hover(window, widget, count) and _relayouts_on_hover(window, widget, count):
                offenders.append(_describe(widget))
    finally:
        window.disconnect(handler)
    return offenders


def repaints_when_idle(window: Gtk.Widget, seconds: float = 1.0, tries: int = 4) -> int:
    """How many frames window paints in `seconds` with nothing happening
    (after half a second for what was going on to finish - a page's fade).
    The real pointer moving over the window paints a pixel every frame on
    purpose (gi_setup._pointer_moved) - someone watching the self-test did
    that and it failed: that is paused while measuring, and a second the
    pointer moved in (hovers light up) is measured again."""
    window._plundergear_motion_paused = True
    try:
        settle(window, 3, 500)
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            if not Gtk.main_iteration_do(False):
                time.sleep(0.005)
        clock = window.get_frame_clock()
        if clock is None:
            return 0
        for _attempt in range(tries):
            moved_before = getattr(window, "_plundergear_moved_us", 0)
            painted = [0]
            handler = clock.connect("after-paint", lambda *_: painted.__setitem__(0, painted[0] + 1))
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if not Gtk.main_iteration_do(False):
                    time.sleep(0.005)
            clock.disconnect(handler)
            if getattr(window, "_plundergear_moved_us", 0) == moved_before:
                break
        return painted[0]
    finally:
        window._plundergear_motion_paused = False


def assert_calm(window: Gtk.Widget, what: str, root: Gtk.Widget = None, idle: bool = True):
    """Fails with the offenders' names when hovering relayouts the window
    or, with idle, when it keeps repainting on its own. Measured on the
    real desktop, where the player's pointer or a window closing can land
    in one pass: only what shows twice in a row counts."""
    problems = []
    for _attempt in range(2):
        problems = []
        offenders = hover_relayouts(window, root)
        if offenders:
            problems.append(f"hover lays the whole {what} out again: " + ", ".join(sorted(set(offenders))[:8]))
        if idle:
            frames = repaints_when_idle(window)
            # a one-off update is fine; something animating paints every frame
            if frames > 10:
                problems.append(f"the {what} keeps repainting when left alone ({frames} frames a second)")
        if not problems:
            return
    assert not problems, "; ".join(problems)



def who_paints(window: Gtk.Widget, seconds: float = 1.0, top: int = 12) -> List[str]:
    """Diagnosis: which widgets drew in `seconds` with nothing happening (most first)."""
    counts = {}
    handlers = []
    for w in _descendants(window):
        handlers.append((w, w.connect("draw", lambda wid, _cr: counts.__setitem__(wid, counts.get(wid, 0) + 1))))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not Gtk.main_iteration_do(False):
            time.sleep(0.005)
    for w, h in handlers:
        w.disconnect(h)
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    out = []
    for w in _descendants(window):          # spinning while drawn nowhere keeps the frame clock going
        if isinstance(w, Gtk.Spinner) and w.get_property("active") and w.get_realized():
            a = w.get_allocation()
            chain, q = [], w.get_parent()
            while q is not None and len(chain) < 6:
                chain.append(type(q).__name__ + "".join("." + c for c in q.get_style_context().list_classes()))
                q = q.get_parent()
            out.append(f"SPINNER mapped={w.get_mapped()} {a.width}x{a.height} drawn {counts.get(w, 0)}  <- "
                       + " < ".join(chain))
    for w, n in ranked[:top]:
        chain, p = [], w
        while p is not None and len(chain) < 4:
            chain.append(type(p).__name__ + "".join("." + c for c in p.get_style_context().list_classes()))
            p = p.get_parent()
        out.append(f"{n:4d}  {_describe(w)}   <- " + " < ".join(chain[1:]))
    return out


def _frames(window, seconds=0.6) -> int:
    clock = window.get_frame_clock()
    n = [0]
    h = clock.connect("after-paint", lambda *_: n.__setitem__(0, n[0] + 1))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not Gtk.main_iteration_do(False):
            time.sleep(0.005)
    clock.disconnect(h)
    return n[0]


def who_ticks(window: Gtk.Widget, depth: int = 14) -> List[str]:
    """Diagnosis: the frame clock runs with nothing drawn - hides one child at a time (unmapped: its CSS
    animations and tick callbacks stop) and goes down the one whose hiding calms the window."""
    out = [f"idle frames: {_frames(window)}"]
    clock = window.get_frame_clock()
    phases = {}
    hs = [clock.connect(sig, lambda *_a, k=sig: phases.__setitem__(k, phases.get(k, 0) + 1))
          for sig in ("update", "layout", "paint", "flush-events", "before-paint")]
    allocs = {}
    ah = [(w, w.connect("size-allocate", lambda wid, _a: allocs.__setitem__(wid, allocs.get(wid, 0) + 1)))
          for w in _descendants(window)]
    _frames(window, 1.0)
    for h in hs:
        clock.disconnect(h)
    for w, h in ah:
        w.disconnect(h)
    out.append(f"phases in 1 s: {phases}")
    for w, n in sorted(allocs.items(), key=lambda kv: -kv[1])[:6]:
        out.append(f"  size-allocate {n}x  {_describe(w)[:70]}")
    from gi.repository import Gdk
    from plundergear import theme
    st = Gtk.Settings.get_default()
    st.set_property("gtk-enable-animations", False)
    out.append(f"animations off: {_frames(window)}")
    st.set_property("gtk-enable-animations", True)
    _frames(window, 0.3)
    Gtk.StyleContext.remove_provider_for_screen(Gdk.Screen.get_default(), theme._provider)
    out.append(f"own CSS off: {_frames(window)}")
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), theme._provider,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _frames(window, 0.3)
    out.append(f"back: {_frames(window)}")
    ev = {}
    hs2 = [window.connect(sig, lambda *_a, k=sig: ev.__setitem__(k, ev.get(k, 0) + 1))
           for sig in ("window-state-event", "state-flags-changed", "configure-event", "style-updated",
                       "focus-in-event", "focus-out-event", "draw")]
    _frames(window, 1.0)
    for h in hs2:
        window.disconnect(h)
    out.append(f"window events in 1 s: {ev}; state {window.get_state_flags()}; classes "
               f"{window.get_style_context().list_classes()}; opacity {window.get_opacity()}")
    probe = Gtk.Window(title="probe")
    probe.add(Gtk.Label(label="probe"))
    probe.set_default_size(300, 200)
    probe.show_all()
    _frames(probe, 1.0)
    out.append(f"a plain window in the same app: {_frames(probe)}")
    probe.destroy()
    node = window
    for _ in range(depth):
        kids = []
        if isinstance(node, Gtk.Container):
            node.forall(lambda c, *_: kids.append(c), None)
        culprit = None
        for c in kids:
            if not c.get_visible():
                continue
            c.hide()                            # its CSS node invisible: its animations stop, mapped or not
            n = _frames(window)
            c.show()
            _frames(window, 0.2)
            out.append(f"  hide {_describe(c)[:70]} -> {n}")
            if n < 10:
                culprit = c
                break
        if culprit is None:
            out.append(f"=> {_describe(node)} itself (classes {node.get_style_context().list_classes()})")
            break
        node = culprit
    return out
