#!/usr/bin/env python3
# PlunderGear - text from the screen: the region picker (GPL-3.0-or-later)
"""ocr_pick.py SHOT.png OUT.png  - shows the screenshot full screen, dimmed; drag over the text and let go:
the marked part is written to OUT.png at once (exit 0). Esc / right click = cancel (exit 1)."""
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk  # noqa: E402

ACCENT = (0x22 / 255, 0xD3 / 255, 0xAC / 255)
shot, out = sys.argv[1], sys.argv[2]
pb = GdkPixbuf.Pixbuf.new_from_file(shot)
result = {"code": 1}
sel = {"a": None, "b": None}

win = Gtk.Window(title="Text from the screen")
win.set_decorated(False)
win.set_keep_above(True)
display = Gdk.Display.get_default()
_s, px, py = display.get_default_seat().get_pointer().get_position()
mon = display.get_monitor_at_point(px, py)
index = next((i for i in range(display.get_n_monitors()) if display.get_monitor(i) == mon), 0)
geo = mon.get_geometry()
win.set_default_size(geo.width, geo.height)
win.move(geo.x, geo.y)
da = Gtk.DrawingArea()
da.set_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
win.add(da)


def rect():
    (x1, y1), (x2, y2) = sel["a"], sel["b"]
    return min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)


def draw(w, cr):
    W, H = w.get_allocated_width(), w.get_allocated_height()
    cr.save()
    cr.scale(W / pb.get_width(), H / pb.get_height())
    Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
    cr.paint()
    cr.restore()
    cr.set_source_rgba(0, 0, 0, 0.5)
    cr.rectangle(0, 0, W, H)
    if sel["a"] and sel["b"]:
        x, y, rw, rh = rect()
        cr.rectangle(x + rw, y, -rw, rh)          # the marked part stays bright
        cr.fill()
        cr.set_source_rgb(*ACCENT)
        cr.set_line_width(2)
        cr.rectangle(x + 0.5, y + 0.5, rw, rh)
        cr.stroke()
    else:
        cr.fill()
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(18)
        txt = "Drag over the text - it is copied when you let go   ·   Esc = cancel"
        ext = cr.text_extents(txt)
        bx, by, bw, bh = (W - ext.width) / 2 - 22, 40, ext.width + 44, 46     # a dark pill at the top
        r = bh / 2
        cr.new_sub_path()
        cr.arc(bx + bw - r, by + r, r, -1.5708, 1.5708)
        cr.arc(bx + r, by + r, r, 1.5708, 4.7124)
        cr.close_path()
        cr.set_source_rgba(0.03, 0.10, 0.10, 0.92)
        cr.fill_preserve()
        cr.set_source_rgb(*ACCENT)
        cr.set_line_width(1.5)
        cr.stroke()
        cr.set_source_rgba(1, 1, 1, 0.95)
        cr.move_to((W - ext.width) / 2, by + bh / 2 + ext.height / 2 - 2)
        cr.show_text(txt)
    return False


def press(_w, ev):
    if ev.button == 3:
        Gtk.main_quit()
    elif ev.button == 1:
        sel["a"] = sel["b"] = (ev.x, ev.y)
        da.queue_draw()
    return True


def motion(_w, ev):
    if sel["a"]:
        sel["b"] = (ev.x, ev.y)
        da.queue_draw()
    return True


def release(_w, ev):
    if ev.button != 1 or not sel["a"]:
        return True
    sel["b"] = (ev.x, ev.y)
    x, y, rw, rh = rect()
    if rw < 4 or rh < 4:                           # a click, not a drag: start again
        sel["a"] = sel["b"] = None
        da.queue_draw()
        return True
    kx, ky = pb.get_width() / da.get_allocated_width(), pb.get_height() / da.get_allocated_height()
    X, Y = int(x * kx), int(y * ky)
    w_, h_ = max(1, min(int(rw * kx), pb.get_width() - X)), max(1, min(int(rh * ky), pb.get_height() - Y))
    pb.new_subpixbuf(X, Y, w_, h_).savev(out, "png", [], [])
    result["code"] = 0
    Gtk.main_quit()
    return True


def key(_w, ev):
    if ev.keyval == Gdk.KEY_Escape:
        Gtk.main_quit()
    return True


def realized(w):
    w.get_window().set_cursor(Gdk.Cursor.new_from_name(display, "crosshair"))


da.connect("draw", draw)
da.connect("button-press-event", press)
da.connect("motion-notify-event", motion)
da.connect("button-release-event", release)
win.connect("key-press-event", key)
win.connect("realize", realized)
win.connect("destroy", Gtk.main_quit)
win.fullscreen_on_monitor(win.get_screen(), index)
win.show_all()
win.present()
Gtk.main()
sys.exit(result["code"])
