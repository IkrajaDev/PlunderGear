# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""A new PlunderGear: a small card in the sidebar, in PlunderHub's colours, under the brand, so every page shows it (user 12-07: there and
not on Deck). Slides in as soon as the look at the start finds one, and installs it right there - progress, Cancel, a
failure and Restart show in it too. Later puts it away until the next version (Settings > System still has it). The
work itself is SettingsPage's (Settings > System shows the same job)."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402

from plundergear import settings  # noqa: E402
from plundergear.constants import APP_VERSION  # noqa: E402
from plundergear.i18n import _  # noqa: E402


class UpdateBanner:
    def __init__(self, win, holder: Gtk.Revealer):
        self.win, self.holder = win, holder
        self.bar = self.sub = None
        self._shown = None                       # what is drawn now: the same again is left alone
        holder.connect("notify::child-revealed", self._gone)

    def _gone(self, *_a):
        if not self.holder.get_reveal_child() and not self.holder.get_child_revealed():
            self.holder.hide()                   # no empty gap over the menu

    # ------------------------------------------------------------ state
    def refresh(self):
        from plundergear import self_update as su
        job, info = self.win.prefs.upd_job, su.cached()
        if job and job.get("done"):
            key = ("done", job["version"])
        elif job and job.get("error"):
            key = ("error", job["version"], job["error"], bool(info))
        elif job:
            up = job.get("updater")
            key = ("run", job["version"], job.get("step", ""), bool(up and up.cancellable))
        elif info and settings.get("update_dismissed") != info["version"]:
            key = ("new", info["version"])
        else:
            key = None
        if key == self._shown:
            return
        self._shown = key
        self.bar = self.sub = None
        if key is None:
            self.holder.set_reveal_child(False)
            return
        old = self.holder.get_child()
        if old is not None:
            self.holder.remove(old)
        card = self._card(key[0], job, info)
        card.show_all()
        self.holder.add(card)
        self.holder.show()
        self.holder.set_reveal_child(True)

    def redraw(self):
        self._shown = ()
        self.refresh()

    def progress(self, job: dict):
        if self.bar is not None:
            self.bar.set_fraction(job.get("frac", 0.0))
        if self.sub is not None:
            self.sub.set_text(self._status(job))

    @staticmethod
    def _status(job: dict) -> str:
        from plundergear import self_update as su
        return _(su.STEP_TEXT.get(job.get("step", ""), "Starting")) + (
            f" · {job['status']}" if job.get("status") and job.get("step") == su.STEP_DOWNLOAD else "")     # the MB; not makepkg's lines

    def _later(self, version: str):
        settings.set("update_dismissed", version)
        job = self.win.prefs.upd_job
        if job and job.get("error"):
            self.win.prefs.upd_job = None
        self.refresh()

    # ------------------------------------------------------------ look
    @staticmethod
    def _text(text: str, css: str, wrap=True) -> Gtk.Label:
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.get_style_context().add_class(css)
        lbl.set_width_chars(1)                     # takes the sidebar's width, never makes it wider
        lbl.set_max_width_chars(1)
        lbl.set_hexpand(True)
        if wrap:
            lbl.set_line_wrap(True)
            lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        else:
            lbl.set_ellipsize(Pango.EllipsizeMode.END)        # makepkg's lines: never a taller card
        return lbl

    @staticmethod
    def _button(text: str, cb, css="update-more") -> Gtk.Button:
        b = Gtk.Button(label=text)
        b.get_style_context().add_class(css)
        b.connect("clicked", lambda *_a: cb())
        return b

    def _card(self, state: str, job, info) -> Gtk.Widget:
        from plundergear import self_update as su
        prefs = self.win.prefs
        version = job["version"] if job else info["version"]
        by_hand = su.install_method() == su.METHOD_UNSUPPORTED
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("update-card")
        card.set_margin_start(12)
        card.set_margin_end(12)
        card.set_margin_top(4)
        card.set_margin_bottom(10)
        head = Gtk.Box(spacing=8)
        img = Gtk.Image.new_from_icon_name("dialog-warning-symbolic" if state == "error" else
                                           "system-software-update-symbolic", Gtk.IconSize.BUTTON)
        img.set_pixel_size(18)
        img.set_valign(Gtk.Align.START)
        head.pack_start(img, False, False, 0)
        title = (_("Updating to {v}…", v=version) if state == "run" else
                 _("PlunderGear {v} is installed", v=version) if state == "done" else
                 _("PlunderGear {v} is out", v=version))
        head.pack_start(self._text(title, "update-title"), True, True, 0)
        card.pack_start(head, False, False, 0)

        if state == "run":
            self.sub = self._text(self._status(job), "update-note", wrap=False)
            card.pack_start(self.sub, False, False, 0)
            self.bar = Gtk.ProgressBar()
            self.bar.set_fraction(job.get("frac", 0.0))
            card.pack_start(self.bar, False, False, 0)
            if job.get("updater") and job["updater"].cancellable:
                card.pack_start(self._button(_("Cancel"), prefs._update_cancel), False, False, 0)
            return card
        if state == "done":
            card.pack_start(self._button(_("Restart PlunderGear"), prefs._update_restart, "update-go"), False, False, 0)
            return card
        if state == "error":
            card.pack_start(self._text(job["error"], "update-err"), False, False, 0)
        elif by_hand:
            card.pack_start(self._text(_("This copy wasn't installed from the package - update it the way you "
                                         "installed it."), "update-note"), False, False, 0)
        if info and not by_hand:
            go = self._button(_("Try again") if state == "error" else _("Install {v}", v=version),
                              (lambda: prefs._update_start(info)) if state == "error" else
                              (lambda: prefs._update_choose(info)), "update-go")
            go.set_tooltip_text(_("You have {v}. One password, then PlunderGear restarts.", v=APP_VERSION))
            card.pack_start(go, False, False, 0)
        row = Gtk.Box(spacing=6)
        row.pack_start(self._button(_("Later"), lambda: self._later(version)), True, True, 0)
        if state == "error":
            row.pack_start(self._button(_("Details"), lambda: self.win.goto("settings", "system")), True, True, 0)
        elif info:
            log = self._button(_("Captain's Log"), lambda: prefs._notes(info))
            # a long name in some languages: two lines rather than a wider sidebar
            log.get_child().set_line_wrap(True)
            log.get_child().set_justify(Gtk.Justification.CENTER)
            log.get_child().set_max_width_chars(12)
            row.pack_start(log, True, True, 0)
        card.pack_start(row, False, False, 0)
        return card
