# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Every window but the main one stays on the screen (user 12-17, the Bad sectors window on a friend's 1080p
monitor; the welcome window the same before, 12-14): installed once, for all windows, present and future.

GTK3 makes a window bigger when what is in it grows, but never smaller again - a window whose content changes
(a long list, then a short "working..." page) stayed as tall as the longest page and ran off the screen. So:
  - a window that is taller than what it shows now shrinks back to it (never below the height it asks for
    itself with set_default_size: a window made big on purpose stays so);
  - no window is made taller / wider than the screen it is on (less a little room);
  - on X11 a window that a change of size pushed past the screen's edge is moved back on it (Wayland: the
    desktop places windows itself, the size limit keeps it on the screen there).
A window whose least size is bigger than the screen can't be helped here - its content must scroll
(dialogs.fit_screen); the self-test's fit check finds those."""

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, GObject, Gdk, Gtk  # noqa: E402

MARGIN = 16           # room kept between a window and the screen's edge
_installed = False


def install(main_window: Gtk.Window = None) -> None:
    global _installed
    if _installed:
        return
    _installed = True
    GObject.add_emission_hook(Gtk.Window, "map", _on_map, main_window)
    GObject.add_emission_hook(Gtk.Window, "realize", _on_show, main_window)


def _on_show(win, main_window=None) -> bool:
    """When a window is realized (before its first size goes to the desktop): its height is the one its content needs AT ITS WIDTH. GTK3 takes the height at
    the least width instead - every wrapping text on many short lines - so a window opened far too tall (user 12-17:
    720x1318 for 540 of content on a 768 px screen), and KWin then keeps that size (resize() is ignored)."""
    try:
        if (not isinstance(win, Gtk.Window) or win is main_window or isinstance(win, Gtk.ApplicationWindow)
                or win.get_window_type() != Gtk.WindowType.TOPLEVEL
                or isinstance(win, (Gtk.Dialog, Gtk.FileChooserDialog)) or getattr(win, "_pg_sized", False)):
            return True
        dw, dh = win.get_default_size()
        child = win.get_child()
        if dh > 0 or dw <= 0 or child is None:
            return True
        win._pg_sized = True
        need = child.get_preferred_height_for_width(dw)[1]
        # GTK3 tells the desktop the least size = the height at the LEAST width, where every wrapping text stands
        # on many short lines - KWin holds the window to that (it was 1318 px for 588 of content, resize() did
        # nothing). A least width near the real one keeps that least height near the real one too.
        least_w = win.get_preferred_width()[0]
        if least_w < dw * 0.85 and child.get_preferred_height_for_width(max(1, least_w))[0] > need + 40:
            win.set_size_request(int(dw * 0.85), -1)
        from plundergear import dialogs
        _w, wh = dialogs.workarea(win.get_transient_for() or win)
        win.set_default_size(dw, max(1, min(need, wh - 2 * MARGIN)))
        GLib.idle_add(lambda: (win.set_default_size(dw, -1), False)[1])     # shrinking back works from the content again
    except Exception:            # noqa: BLE001 - sizing never stops a window opening
        pass
    return True


def _on_map(win, main_window=None) -> bool:
    if (isinstance(win, Gtk.Window) and win is not main_window and win.get_window_type() == Gtk.WindowType.TOPLEVEL
            and not getattr(win, "_pg_fit", False) and not isinstance(win, Gtk.ApplicationWindow)):
        win._pg_fit = {"pending": 0}
        win.connect("size-allocate", _on_alloc)
        win.connect("unmap", _forget)
        GLib.idle_add(_settle, win)
    return True          # keep the hook


def _forget(win):
    st = getattr(win, "_pg_fit", None)
    if st and st["pending"]:
        GLib.source_remove(st["pending"])
        st["pending"] = 0
    if st:
        win._pg_fit = False          # shown again later: looked after again then


def _on_alloc(win, _alloc):
    st = getattr(win, "_pg_fit", None)
    if st and not st["pending"]:
        st["pending"] = GLib.timeout_add(60, _settle, win)


def _workarea(win):
    from plundergear import dialogs
    w, h = dialogs.workarea(win)
    disp = Gdk.Display.get_default()
    gw = win.get_window()
    mon = disp.get_monitor_at_window(gw) if (disp is not None and gw is not None) else None
    x = y = 0
    if mon is not None:
        r = mon.get_workarea()
        x, y = r.x, r.y
    return x, y, w, h


def _settle(win) -> bool:
    st = getattr(win, "_pg_fit", None)
    if not st:
        return False
    st["pending"] = 0
    if not win.get_mapped() or win.get_window() is None:
        return False
    if win.get_window().get_state() & (Gdk.WindowState.MAXIMIZED | Gdk.WindowState.FULLSCREEN):
        return False
    w, h = win.get_size()
    floor = max(0, win.get_default_size()[1])
    child = win.get_child()
    wx, wy, ww, wh = _workarea(win)
    most_w, most_h = max(200, ww - 2 * MARGIN), max(150, wh - 2 * MARGIN)
    want_w, want_h = w, h
    if child is not None and child.get_visible():
        cw, ch = child.get_allocated_width(), child.get_allocated_height()
        need = child.get_preferred_height_for_width(cw)[1] if cw > 1 else ch
        spare = ch - need
        if spare > 8 and h > floor:                  # it shows less than before: shrink back
            want_h = max(floor, h - spare)
    want_w, want_h = min(want_w, most_w), min(want_h, most_h)
    if (want_w, want_h) != (w, h) and st.get("asked") != (want_w, want_h, w, h):
        # once per size: GTK keeps a window at its least size, and asking again each time it is laid out
        # would lay it out again for ever (it did, 10 times a second)
        st["asked"] = (want_w, want_h, w, h)
        win.resize(want_w, want_h)
    # X11: back on the screen when it reaches past an edge (Wayland gives no position - it places windows itself)
    disp = Gdk.Display.get_default()
    if disp is None or "X11" not in disp.__gtype__.name:
        return False
    x, y = win.get_position()
    nx = min(max(x, wx), wx + ww - want_w) if want_w <= ww else wx
    ny = min(max(y, wy), wy + wh - want_h) if want_h <= wh else wy
    if (nx, ny) != (x, y):
        win.move(nx, ny)
    return False

