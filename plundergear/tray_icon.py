# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""PlunderGear's own icon in the system tray (user 12-06: like PlunderHub's, not a Plasma widget).

The skull; a click opens its menu: Show, shortcuts (Updates with the waiting count, Snapshots, Fix it,
Clean-up), Quit. With it on, closing the window keeps PlunderGear in the tray (Quit ends it).
A StatusNotifierItem through Ayatana AppIndicator (KDE, GNOME with the AppIndicator extension, XFCE,
Cinnamon...), else the old Gtk.StatusIcon (X11 trays)."""

import os

import gi
from gi.repository import Gio, GLib, Gtk

from plundergear import settings
from plundergear.i18n import _

AppIndicator = None
for _name in ("AyatanaAppIndicator3", "AppIndicator3"):
    try:
        gi.require_version(_name, "0.1")
        AppIndicator = __import__("gi.repository", fromlist=[_name]).__dict__[_name]
        break
    except (ValueError, ImportError, KeyError):
        continue

ICON = "plundergear"
# Updates, Snapshots, Fix it, Clean-up (the sections' keys and their tabs)
SHORTCUTS = (("updates", "updates", "Updates"), ("snapshots", None, "Snapshots"), ("fixit", None, "Fix it"),
             ("clean", None, "Clean-up"))


def wanted() -> bool:
    return bool(settings.get("use_tray", True))


def _icon_spec() -> str:
    """The themed name when the theme has it, else the SVG's path (a source run before the icon is copied)."""
    if Gtk.IconTheme.get_default().has_icon(ICON):
        return ICON
    from plundergear import app_icon
    return str(app_icon.ICON_FILE)


def host_present() -> bool:
    """Whether a tray shows StatusNotifierItems now - without one a hidden window could never come back."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                              "NameHasOwner", GLib.Variant("(s)", ("org.kde.StatusNotifierWatcher",)),
                              GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 1000, None)
        return bool(reply.unpack()[0])
    except GLib.Error:
        return False


class TrayIcon:
    def __init__(self, app):
        self.app = app
        self.icon = None
        self.backend = ""
        self.updates_item = None
        self.count = 0

    # ------------------------------------------------------------ menu
    def _menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()
        show = Gtk.MenuItem()
        lbl = Gtk.Label(xalign=0)
        lbl.set_markup(f"<b>{GLib.markup_escape_text(_('Show'))}</b>")
        show.add(lbl)
        show.connect("activate", lambda *_: self.app.show_window())
        menu.append(show)
        menu.append(Gtk.SeparatorMenuItem())
        for key, tab, title in SHORTCUTS:
            item = Gtk.MenuItem(label=_(title))
            item.connect("activate", lambda _i, k=key, t=tab: self.app.show_window(k, t))
            menu.append(item)
            if key == "updates":
                self.updates_item = item
        menu.append(Gtk.SeparatorMenuItem())
        quit_ = Gtk.MenuItem(label=_("Quit"))
        quit_.connect("activate", lambda *_: self.app.quit_from_tray())
        menu.append(quit_)
        menu.show_all()
        self._label_updates()
        return menu

    def _label_updates(self):
        if self.updates_item is not None:
            self.updates_item.set_label(_("Updates ({n})", n=self.count) if self.count else _("Updates"))

    def language_changed(self):
        if self.backend == "appindicator":
            self.icon.set_menu(self._menu())
        if self.icon is not None:
            self.set_updates(self.count)

    def set_updates(self, n: int):
        """The waiting count, on the menu's Updates line and in the tooltip."""
        self.count = n
        self._label_updates()
        tip = _("PlunderGear - {n} updates waiting", n=n) if n else "PlunderGear"
        if self.backend == "statusicon":
            self.icon.set_tooltip_text(tip)
        elif self.backend == "appindicator":
            try:
                self.icon.set_title(tip)
            except (AttributeError, TypeError):
                pass

    # ------------------------------------------------------------ on / off
    def start(self) -> bool:
        if self.icon is not None:
            return True
        if os.environ.get("PLUNDERGEAR_APPID") or os.environ.get("PLUNDERGEAR_SELFTEST"):
            return False                              # a screenshot / test copy puts no second skull there
        if AppIndicator is not None:
            try:
                ind = AppIndicator.Indicator.new("plundergear", _icon_spec(),
                                                 AppIndicator.IndicatorCategory.APPLICATION_STATUS)
                ind.set_title("PlunderGear")
                ind.set_status(AppIndicator.IndicatorStatus.ACTIVE)
                ind.set_menu(self._menu())
                self.icon, self.backend = ind, "appindicator"
                self.set_updates(self.count)
                return True
            except Exception:                         # noqa: BLE001 - then the old tray icon
                pass
        try:
            spec = _icon_spec()
            icon = Gtk.StatusIcon.new_from_file(spec) if spec.startswith("/") else Gtk.StatusIcon.new_from_icon_name(spec)
            icon.set_tooltip_text("PlunderGear")
            icon.connect("activate", lambda *_: self.app.toggle_window())
            icon.connect("popup-menu", self._popup)
            icon.set_visible(True)
            self.icon, self.backend = icon, "statusicon"
            self.set_updates(self.count)
            return True
        except Exception:                             # noqa: BLE001
            self.icon, self.backend = None, ""
            return False

    def _popup(self, icon, button, time_):
        menu = self._menu()
        self._held = menu
        menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, button, time_)

    def stop(self):
        if self.icon is None:
            return
        try:
            if self.backend == "appindicator":
                self.icon.set_status(AppIndicator.IndicatorStatus.PASSIVE)
            else:
                self.icon.set_visible(False)
        except Exception:                             # noqa: BLE001
            pass
        self.icon, self.backend, self.updates_item = None, "", None

    def shown(self) -> bool:
        """Really on screen (a closed window can come back from it)."""
        if self.icon is None:
            return False
        if self.backend == "statusicon":
            return bool(self.icon.is_embedded())
        return host_present()
