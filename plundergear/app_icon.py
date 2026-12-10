# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""PlunderGear's own icon (the skull with the bandana): window icon, the sidebar logo, and the icon theme
copy the desktop finds it by (KWin names a Wayland window's icon after its app id, 'plundergear')."""

import os
import shutil
from pathlib import Path

from gi.repository import Gdk, GdkPixbuf, Gtk

ICON_FILE = Path(__file__).resolve().parent / "assets" / "plundergear.svg"
ICON_NAME = "plundergear"
_DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
_THEMED = _DATA / "icons/hicolor/scalable/apps" / f"{ICON_NAME}.svg"
_OPEN_LAUNCHER = _DATA / "applications" / "plundergear-open.desktop"
# on Wayland KWin takes a window's icon from the .desktop file named after its app id (the GtkApplication id);
# without one the task bar showed the generic Wayland "W" (user 12-03)
_APP_DESKTOP = _DATA / "applications" / "hu.ikraja.PlunderGear.desktop"


def install():
    """Put the icon where the icon theme looks (only when it changed) and set it as every window's icon."""
    try:
        if not _THEMED.is_file() or _THEMED.read_bytes() != ICON_FILE.read_bytes():
            _THEMED.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ICON_FILE, _THEMED)
            Gtk.IconTheme.get_default().rescan_if_needed()
        # the Meta+G launcher written before the icon existed still names a stock one
        if _OPEN_LAUNCHER.is_file():
            text = _OPEN_LAUNCHER.read_text(errors="replace")
            if "\nIcon=preferences-system\n" in text:
                _OPEN_LAUNCHER.write_text(text.replace("\nIcon=preferences-system\n", f"\nIcon={ICON_NAME}\n"))
    except OSError:
        pass
    try:
        _write_app_desktop()
    except OSError:
        pass
    try:
        Gtk.Window.set_default_icon_from_file(str(ICON_FILE))
    except Exception:
        Gtk.Window.set_default_icon_name(ICON_NAME)


def logo_image(px: int) -> Gtk.Image:
    """The logo at px (sharp on a scaled screen: drawn at the screen's scale)."""
    img = Gtk.Image()

    def draw(*_):
        scale = max(1, img.get_scale_factor())
        if getattr(img, "_pg_scale", None) == scale:
            return
        img._pg_scale = scale
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_size(str(ICON_FILE), px * scale, px * scale)
        except Exception:
            img.set_from_icon_name(ICON_NAME, Gtk.IconSize.DIALOG)
            return
        img.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pb, scale, None))

    draw()
    img.connect("notify::scale-factor", draw)
    return img


def _write_app_desktop():
    """The app's own entry (hidden from the menu: the task bar only needs it to find the icon and the name)."""
    import subprocess
    if os.environ.get("PLUNDERGEAR_APPID"):        # a screenshot / test copy has its own id: leave it alone
        return
    if str(Path(__file__).resolve()).startswith("/usr/lib/plundergear/"):
        # the package brings its own (in the menu): a hidden per-user copy would hide it - one an earlier
        # run from source left is taken away
        if _APP_DESKTOP.is_file() and "NoDisplay=true" in _APP_DESKTOP.read_text(errors="replace"):
            _APP_DESKTOP.unlink()
            subprocess.Popen(["kbuildsycoca6"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    import shlex
    from plundergear import tray
    text = ("[Desktop Entry]\nType=Application\nName=PlunderGear\nComment=Set up your ship\n"
            f"Exec={' '.join(shlex.quote(c) for c in tray._launch_command())}\nIcon={ICON_NAME}\n"
            "StartupWMClass=plundergear\nNoDisplay=true\n")
    if _APP_DESKTOP.is_file() and _APP_DESKTOP.read_text(errors="replace") == text:
        return
    _APP_DESKTOP.parent.mkdir(parents=True, exist_ok=True)
    _APP_DESKTOP.write_text(text)
    subprocess.Popen(["kbuildsycoca6"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
