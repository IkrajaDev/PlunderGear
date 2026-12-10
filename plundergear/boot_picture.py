# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The picture behind GRUB's text (look_root.grub_on runs it: python3 -I boot_picture.py W H TITLE X Y BACKGROUND OUT).

After a line is chosen GRUB opens its text window over the menu, black by itself. It gets the theme's own picture,
with the PlunderOS title where the menu has it: only the menu goes away. Its own process, as it needs cairo."""

import sys

import cairo


def make(w: int, h: int, title: str, x: int, y: int, background: str, out: str):
    bg, ti = cairo.ImageSurface.create_from_png(background), cairo.ImageSurface.create_from_png(title)
    pic = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)       # no alpha: GRUB would blend it with black
    cr = cairo.Context(pic)
    # like the theme's desktop-image-scale-method "crop": fills the screen, centred
    k = max(w / bg.get_width(), h / bg.get_height())
    cr.save()
    cr.translate((w - bg.get_width() * k) / 2, (h - bg.get_height() * k) / 2)
    cr.scale(k, k)
    cr.set_source_surface(bg, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_BILINEAR)         # GRUB's own way: the picture doesn't change
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.restore()
    cr.set_source_surface(ti, x, y)
    cr.paint()
    pic.write_to_png(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    make(int(a[0]), int(a[1]), a[2], int(a[3]), int(a[4]), a[5], a[6])
