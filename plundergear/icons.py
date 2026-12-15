# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Lucide icons everywhere, like PlunderHub (user 12-04).

PlunderGear's own pictures - the sidebar, tabs, cards, tiles, buttons, status marks - are Lucide's line icons
(assets/lucide, ISC licence), not the desktop's icon theme. install() makes every
Gtk.Image.new_from_icon_name / set_from_icon_name with a name in ICON_MAP draw the Lucide one instead, in the
colour its place has in the CSS (plain text colour -> the mint accent, as PlunderHub's icons; a warning stays
yellow, an icon on a mint button dark). Program icons are not touched (Programs, Launchers, Tools: they come
as pixbufs or through theme_image())."""

from pathlib import Path
from typing import Dict, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk  # noqa: E402

LUCIDE_DIR = Path(__file__).resolve().parent / "assets" / "lucide"

# freedesktop icon name -> Lucide file (without .svg)
ICON_MAP: Dict[str, str] = {}
for _lucide, _names in {
    "layout-grid": "applications-all view-list-icons",
    "wrench": "applications-engineering-symbolic tools tools-symbolic",
    "gamepad-2": "applications-games applications-games-symbolic input-gamepad input-gamepad-symbolic input-gaming "
                 "input-gaming-symbolic",
    "app-window": "application-x-executable application-x-executable-symbolic preferences-system-windows",
    "arrow-down": "arrow-down go-down-symbolic",
    "arrow-up": "arrow-up go-up-symbolic",
    "headphones": "audio-headphones audio-headphones-symbolic headphone",
    "headset": "audio-headset headset",
    "mic": "audio-input-microphone audio-input-microphone-symbolic microphone microphone-sensitive "
           "microphone-sensitive-symbolic",
    "mic-off": "microphone-sensitivity-muted-symbolic",
    "archive": "backup",
    "battery": "battery",
    "camera": "camera-photo camera-photo-symbolic",
    "clock": "clock",
    "palette": "color-management-symbolic preferences-desktop-color",
    "monitor": "computer computer-symbolic desktop monitor user-desktop user-desktop-symbolic",
    "settings": "configure configure-symbolic preferences-system preferences-system-symbolic systemsettings",
    "cpu": "cpu",
    "trash-2": "delete user-trash uninstall",
    "usb": "device-notifier drive-removable-media drive-removable-media-symbolic",
    "circle-x": "dialog-error error dialog-error-symbolic",
    "info": "dialog-information dialog-information-symbolic help-about help-about-symbolic info",
    "key-round": "dialog-password dialog-password-symbolic",
    "circle-question-mark": "dialog-question",
    "triangle-alert": "dialog-warning dialog-warning-symbolic",
    "folder-open": "document-open",
    "rotate-ccw-clock": "document-open-recent view-history",
    "undo-2": "document-revert-symbolic edit-undo",
    "save": "document-save",
    "download": "download download-symbolic install",
    "hard-drive": "drive-harddisk drive-harddisk-symbolic drive-multidisk-symbolic drive "
                  "drive-harddisk-solidstate-symbolic media-mount",
    "brush-cleaning": "edit-clear-all edit-clear-all-symbolic",
    "clipboard-paste": "edit-paste edit-paste-symbolic",
    "circle-check": "emblem-ok-symbolic installed",
    "folder": "folder system-file-manager",
    "folder-down": "folder-download-symbolic",
    "folder-clock": "folder-open-recent",
    "keyboard": "input-keyboard-virtual preferences-desktop-keyboard",
    "mouse": "input-mouse-symbolic",
    "globe": "internet-web-browser",
    "memory-stick": "media-flash media-flash-symbolic memory",
    "disc-3": "media-optical-symbolic media-eject",
    "square-stop": "media-playback-stop",
    "server": "network-server",
    "wifi": "network-wireless",
    "wifi-off": "offline",
    "bell": "notifications notifications-symbolic preferences-desktop-notification",
    "bell-off": "notifications-disabled",
    "lock": "object-locked-symbolic lock system-lock-screen",
    "lock-open": "unlock",
    "package": "package-x-generic package-x-generic-symbolic application-vnd.flatpak.ref",
    "sparkles": "preferences-desktop-effects newer",
    "shapes": "preferences-desktop-icons",
    "paintbrush": "preferences-desktop-plasma-theme preferences-desktop-theme",
    "image": "preferences-desktop-wallpaper graphics",
    "smartphone": "preferences-kde-connect",
    "circle-stop": "process-stop process-stop-symbolic",
    "search": "search search-symbolic",
    "gauge": "speedometer",
    "ship-wheel": "start-here-kde start-here-kde-symbolic",
    "moon": "system-hibernate system-suspend system-suspend-hibernate",
    "coffee": "system-suspend-uninhibited",
    "log-out": "system-log-out",
    "rotate-cw": "system-reboot system-reboot-symbolic",
    "play": "system-run",
    "power": "system-shutdown system-shutdown-symbolic",
    "users": "system-switch-user system-users group",
    "package-plus": "system-software-install",
    "circle-arrow-up": "system-software-update system-software-update-symbolic outdated "
                       "software-update-available-symbolic",
    "file-text": "text-x-generic",
    "user": "user",
    "activity": "utilities-system-monitor",
    "square-terminal": "utilities-terminal utilities-terminal-symbolic",
    "maximize": "view-fullscreen-symbolic",
    "refresh-cw": "view-refresh-symbolic",
    "eye": "view-visible-symbolic",
    "layout-dashboard": "virtual-desktops",
    "moon-star": "weather-clear-night-symbolic",
    "cloud-sun": "weather-few-clouds",
    "x": "window-close-symbolic",
    "pin": "window-keep-above-symbolic window-pin pin",
    "square": "window-maximize-symbolic",       # PlunderHub's window buttons: minus, square, x
    "minus": "window-minimize-symbolic",
    "face-slightly-smiling-plus": "face-smile-symbolic",
    "sun": "high-brightness",
    "sun-dim": "low-brightness",
    "link": "link",
    "tag": "tag label",
    "sticky-note": "note",
    "message-square": "message",
    "bookmark": "bookmarks",
    "type": "font",
    "house": "home",
    "scan-text": "scanner scanner-symbolic",
    "server-cog": "services",
    "git-branch": "vcs-branch",
    "circle-minus": "remove",
    "pencil": "document-edit document-edit-symbolic",
    "check": "object-select-symbolic",
}.items():
    for _n in _names.split():
        ICON_MAP[_n] = _lucide

_SIZES = {Gtk.IconSize.MENU: 16, Gtk.IconSize.SMALL_TOOLBAR: 16, Gtk.IconSize.BUTTON: 16,
          Gtk.IconSize.LARGE_TOOLBAR: 24, Gtk.IconSize.DND: 32, Gtk.IconSize.DIALOG: 48}

_ORIG_NEW = Gtk.Image.new_from_icon_name
_ORIG_SET = Gtk.Image.set_from_icon_name
_ORIG_PX = Gtk.Image.set_pixel_size
_SVG: Dict[str, Optional[str]] = {}
_PB: Dict[Tuple[str, int, str], Optional[GdkPixbuf.Pixbuf]] = {}
_TEXT = "#eaf6f3"          # theme.P["fg"]: plain text colour - an icon there is drawn in the accent
_ACCENT = "#22d3ac"


def has(name: str) -> bool:
    return name in ICON_MAP and (LUCIDE_DIR / f"{ICON_MAP[name]}.svg").is_file()


def pixbuf(name: str, px: int, color: str) -> Optional[GdkPixbuf.Pixbuf]:
    """The Lucide picture for an icon name, px pixels (already multiplied by the screen scale), in color."""
    key = (name, px, color)
    if key in _PB:
        return _PB[key]
    fn = ICON_MAP.get(name, name)
    if fn not in _SVG:
        try:
            _SVG[fn] = (LUCIDE_DIR / f"{fn}.svg").read_text()
        except OSError:
            _SVG[fn] = None
    svg = _SVG[fn]
    pb = None
    if svg:
        try:
            loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
            loader.connect("size-prepared", lambda ldr, _w, _h: ldr.set_size(px, px))
            loader.write(svg.replace('stroke="currentColor"', f'stroke="{color}"')
                         .replace('fill="currentColor"', f'fill="{color}"').encode())
            loader.close()
            pb = loader.get_pixbuf()
        except Exception:                         # noqa: BLE001 - an icon less, never a crash
            pb = None
    _PB[key] = pb
    return pb


def _keys_file() -> Path:
    import os
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plundergear" / "icon-keys.json"


def warm_start() -> None:
    """The pictures the last run drew, drawn again in a thread before the window is built (each SVG ~1 ms; the
    window's first appearance drew 100-200 of them on its thread - 12-09); the list is written at exit."""
    import atexit
    import json
    import threading
    try:
        keys = [tuple(k) for k in json.loads(_keys_file().read_text())][:600]
    except (OSError, ValueError, TypeError):
        keys = []

    def work():
        for name, px, color in keys:
            if (name, px, color) not in _PB:
                pixbuf(name, int(px), color)
    if keys:
        threading.Thread(target=work, daemon=True).start()

    def save():
        try:
            f = _keys_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps([list(k) for k, v in list(_PB.items()) if v is not None][:600]))
        except OSError:
            pass
    atexit.register(save)


def _hex(rgba) -> str:
    return "#%02x%02x%02x" % (round(rgba.red * 255), round(rgba.green * 255), round(rgba.blue * 255))


def _render(img: Gtk.Image, *_a):
    info = getattr(img, "_lucide", None)
    if not info:
        return
    name, px = info
    ctx = img.get_style_context()
    color = _hex(ctx.get_color(ctx.get_state()))
    if color == _TEXT and not getattr(img, "lucide_plain", False):
        color = _ACCENT
    scale = max(1, img.get_scale_factor())
    key = (name, px, color, scale)
    if getattr(img, "_lucide_key", None) == key:      # nothing changed (hover etc.): no new picture
        return
    pb = pixbuf(name, px * scale, color)
    if pb is None:
        return
    img._lucide_key = key
    surf = Gdk.cairo_surface_create_from_pixbuf(pb, scale, None)
    img.set_from_surface(surf)


def _attach(img: Gtk.Image, name: str, px: int):
    first = getattr(img, "_lucide", None) is None and not getattr(img, "_lucide_hooked", False)
    img._lucide = [name, px]
    img._lucide_key = None
    if first:
        img._lucide_hooked = True
        img.connect("style-updated", _render)
        img.connect("notify::scale-factor", _render)
    img.set_size_request(px, px)
    _render(img)


def _new(name, size):
    if name and has(name):
        img = Gtk.Image()
        _attach(img, name, _SIZES.get(size, 16))
        return img
    return _ORIG_NEW(name, size)


def _set(self, name, size):
    if name and has(name):
        _attach(self, name, _SIZES.get(size, 16))
        return
    self._lucide = None
    _ORIG_SET(self, name, size)


def _px(self, px):
    info = getattr(self, "_lucide", None)
    if info and px > 0 and info[1] != px:
        info[1] = px
        self._lucide_key = None
        self.set_size_request(px, px)
        _render(self)
    _ORIG_PX(self, px)


def lucide(name: str, px: int) -> Gtk.Image:
    """A Lucide picture by its own file name ("cpu"), coloured like the others."""
    img = Gtk.Image()
    _attach(img, name, px)
    return img


def back_button(text: str = "Back", cb=None) -> Gtk.Button:
    """The app's Back button (user 12-15: the bare "‹ Back" chip didn't look modern): a soft pill with the
    arrow in a small round badge. Hover lights only the background and the border (no relayout)."""
    b = Gtk.Button()
    b.get_style_context().add_class("back-btn")
    row = Gtk.Box(spacing=9)
    from plundergear import theme
    k = theme.text_scale_now() / 100              # the badge and the arrow grow with the text size
    badge = Gtk.Box()
    badge.get_style_context().add_class("back-ico")
    badge.set_size_request(round(28 * k), round(28 * k))
    arrow = lucide("arrow-left", round(16 * k))
    arrow.set_halign(Gtk.Align.CENTER)
    arrow.set_valign(Gtk.Align.CENTER)
    badge.pack_start(arrow, True, True, 0)
    row.pack_start(badge, False, False, 0)
    lbl = Gtk.Label(label=text)
    lbl.get_style_context().add_class("back-text")
    row.pack_start(lbl, False, False, 0)
    b.add(row)
    b.set_halign(Gtk.Align.START)
    b.set_valign(Gtk.Align.CENTER)
    if cb is not None:
        b.connect("clicked", lambda *_a: cb())
    return b


def theme_image(name: str, size) -> Gtk.Image:
    """The desktop theme's icon, never Lucide (program icons: Programs, Launchers, Tools)."""
    return _ORIG_NEW(name, size)


def install():
    Gtk.Image.new_from_icon_name = staticmethod(_new)
    Gtk.Image.set_from_icon_name = _set
    Gtk.Image.set_pixel_size = _px
