# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Settings (user 12-06, before the GitHub release): PlunderGear's own choices, like PlunderHub's Settings.

General: language, text size, the Back to top button, the tray icon.
System:  PlunderGear's updates, a backup of PlunderGear's own settings (a file to keep / bring back), the
         settings folder.
About:   version, GitHub, Ko-fi, licence, report a bug.
Appearance (themes) comes later - no empty tab until then."""

import os
import re
import subprocess
from pathlib import Path
import threading
import webbrowser
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from plundergear.attempt import attempt
from plundergear import reflow
from plundergear import settings, theme  # noqa: E402
from plundergear.constants import APP_AUTHOR, APP_VERSION, GITHUB_URL, KOFI_URL, LICENSE_URL  # noqa: E402
from plundergear.i18n import AVAILABLE, LANGUAGE_NATIVE_NAMES, LANGUAGE_ORDER, _  # noqa: E402


def _label(text, css="", wrap=False, xalign=0.0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lbl


def _button(text, cb, icon=None, css="chip") -> Gtk.Button:
    b = Gtk.Button()
    box = Gtk.Box(spacing=8)
    if icon:
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        img.set_pixel_size(16)
        box.pack_start(img, False, False, 0)
    box.pack_start(Gtk.Label(label=text), False, False, 0)
    b.add(box)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.connect("clicked", lambda *_: cb())
    return b


def back_to_top_on() -> bool:
    return bool(settings.get("back_to_top", True))


class SettingsPage:
    def __init__(self, win):
        self.win = win
        self.tab = "general"
        self.note: Optional[str] = None           # a line under the backup buttons (what happened)
        self.busy = ""                            # what runs in the background now (tray / backup)
        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.widget.set_overlay_scrolling(False)
        self.widget.get_style_context().add_class("settings-scroll")
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        outer.set_margin_top(28)
        outer.set_margin_bottom(28)
        outer.set_margin_start(32)
        outer.set_margin_end(32)
        self.widget.add(outer)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.title_lbl = _label(_("Settings"), "page-title")
        self.sub_lbl = _label("", "page-sub")
        titles.pack_start(self.title_lbl, False, False, 0)
        titles.pack_start(self.sub_lbl, False, False, 0)
        outer.pack_start(titles, False, False, 0)
        self.tabs_row = Gtk.Box(spacing=8)
        self.tabs_row.set_no_show_all(True)
        outer.pack_start(self.tabs_row, False, False, 0)
        # every tab the same width (700) - narrower only on a narrow window
        self.body = reflow.AtLeast(700, orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.body.set_halign(Gtk.Align.START)
        outer.pack_start(self.body, False, False, 0)
        self._redraw()

    # ------------------------------------------------------------ plumbing
    def show_tab(self, key: str):
        self.tab = key
        self._redraw()

    _section_show_tab = show_tab

    def _redraw(self):
        for c in self.body.get_children():
            self.body.remove(c)
        {"general": self._general, "system": self._system, "about": self._about}.get(self.tab, self._general)()
        self.body.show_all()
        banner = getattr(self.win, "update_banner", None)
        if banner is not None:                    # Deck's card shows the same update
            banner.refresh()

    def _group(self, title: str) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        card.get_style_context().add_class("card")
        card.pack_start(_label(title, "card-title"), False, False, 0)
        self.body.pack_start(card, False, False, 0)
        return card

    def _language_picked(self, combo):
        code = combo.get_active_id()
        if not code or code == settings.get("language", "en"):
            return
        settings.set("language", code)
        GLib.idle_add(lambda: (self.win.change_language(code), False)[1])      # the list closes first

    def _row(self, card: Gtk.Box, title: str, note: str, control: Optional[Gtk.Widget]) -> Gtk.Box:
        row = Gtk.Box(spacing=16)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        texts.pack_start(_label(title, "card-value-sm"), False, False, 0)
        if note:
            n = _label(note, "card-note", wrap=True)
            n.set_max_width_chars(60)
            texts.pack_start(n, False, False, 0)
        row.pack_start(texts, True, True, 0)
        if control is not None:
            control.set_valign(Gtk.Align.CENTER)
            row.pack_end(control, False, False, 0)
        card.pack_start(row, False, False, 0)
        return row

    def _switch(self, on: bool, cb: Callable[[bool], None], sensitive: bool = True) -> Gtk.Switch:
        sw = Gtk.Switch()
        sw.set_active(on)
        sw.set_sensitive(sensitive)
        sw.connect("notify::active", lambda s, _p: cb(s.get_active()))
        return sw

    # ------------------------------------------------------------ General
    def _general(self):
        card = self._group(_("LOOK AND FEEL"))
        lang = Gtk.ComboBoxText()
        for code in LANGUAGE_ORDER:
            if code in AVAILABLE:
                lang.append(code, LANGUAGE_NATIVE_NAMES[code])
        lang.set_active_id(settings.get("language", "en") if settings.get("language", "en") in AVAILABLE else "en")
        lang.connect("changed", self._language_picked)
        lang.set_sensitive(len(AVAILABLE) > 1)
        self._row(card, _("Language"), "", lang)

        scales = [p for p, _n in theme.TEXT_SCALES]
        cur = theme.text_scale()
        box = Gtk.Box(spacing=12)
        adj = Gtk.Adjustment(value=scales.index(cur), lower=0, upper=len(scales) - 1, step_increment=1,
                             page_increment=1)
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_draw_value(False)
        scale.set_size_request(200, -1)
        for i in range(len(scales)):
            scale.add_mark(i, Gtk.PositionType.BOTTOM, None)
        name = _label("", "card-note")
        name.set_width_chars(12)

        def shown(i):
            pct, word = theme.TEXT_SCALES[i]
            name.set_text(f"{_(word)} · {pct}%")

        def changed(s):
            i = int(round(s.get_value()))
            if abs(s.get_value() - i) > 0.01:
                s.set_value(i)                       # snaps to a step; the next "value-changed" does the work
                return
            shown(i)
            pct = scales[i]
            if pct != theme.text_scale():
                # the desktop's own size picked: follow it from now on, also when it changes there
                settings.set("text_scale", None if pct == theme.system_scale() else pct)
                theme.set_text_scale(pct)
        shown(scales.index(cur))
        scale.connect("value-changed", changed)
        box.pack_start(scale, False, False, 0)
        box.pack_start(name, False, False, 0)
        self._row(card, _("Text size"), _("Every text in PlunderGear, at once."), box)

        def top(on):
            settings.set("back_to_top", on)
            self.win._top_check(None)
        self._row(card, _("Back to top button"),
                  _("A button on long pages that takes you back to the top."),
                  self._switch(back_to_top_on(), top))

        def look(on):
            settings.set("update_check", on)
            if on:
                self.win.app_update_check()
        from plundergear import self_update as su
        self._row(card, _("Look for new PlunderGear versions"),
                  _("At start and every 6 hours (GitHub). Nothing installs without you."), self._switch(su.checking_on(), look))

        card = self._group(_("TRAY ICON"))
        from plundergear import tray_icon
        on = tray_icon.wanted()
        self._row(card, _("Use tray icon"),
                  _(("The skull next to the clock, with shortcuts. Closing the window keeps PlunderGear there; Quit "
                     "in its menu ends it.")),
                  self._switch(on, self._tray_set))
        self._row(card, _("Start with the computer"),
                  _("In the tray, without its window."),
                  self._switch(autostart_on(), self._autostart_set, sensitive=on))

    def _tray_set(self, on: bool):
        settings.set("use_tray", on)
        self.win.get_application().set_tray(on)
        if not on and autostart_on():
            self._autostart_set(False)
        self._redraw()

    def _autostart_set(self, on: bool):
        set_autostart(on)

    # ------------------------------------------------------------ System
    def _system(self):
        self._update_card(self._group(_("PLUNDERGEAR")))

        card = self._group(_("BACKUP OF PLUNDERGEAR'S SETTINGS"))
        self._row(card, _("Save PlunderGear's settings"),
                  _(("Your choices here, the panel buttons and the look PlunderGear changed - in one small file. "
                     "For the whole computer: System > Backup.")),
                  _button(_("Save to a file…"), self._backup_save, "document-save-as-symbolic"))
        self._row(card, _("Bring them back"),
                  _("From a file saved here, also on a new install."),
                  _button(_("Restore from a file…"), self._backup_load, "document-open-symbolic"))
        if self.busy == "backup":
            self._row(card, _("Working on it…"), "", Gtk.Spinner(active=True))
        elif self.note:
            n = _label(self.note, "card-note", wrap=True)
            card.pack_start(n, False, False, 0)
            if self.note_restart:
                card.pack_start(_button(_("Restart PlunderGear"), self._restart, "view-refresh-symbolic"),
                                False, False, 0)

        card = self._group(_("SETTINGS FOLDER"))
        from plundergear import settings_backup as sb
        self._row(card, str(sb.CONFIG).replace(os.path.expanduser("~"), "~"),
                  _("Where PlunderGear keeps its settings."),
                  _button(_("Open"), lambda: self._open(str(sb.CONFIG)), "folder-symbolic"))

        card = self._group(_("UNINSTALL"))
        if self.uninst:
            self._row(card, _("Uninstalling PlunderGear…"), self.uninst, Gtk.Spinner(active=True))
        else:
            self._row(card, _("Uninstall PlunderGear"),
                      _(("Turns off its panel buttons, shortcuts and shell commands, then removes it. Programs, "
                         "tweaks and snapshots stay.")),
                      _button(_("Uninstall…"), self._uninstall, "user-trash-symbolic", "chip danger"))
            if self.uninst_err:
                card.pack_start(_label(self.uninst_err, "clean-warn", wrap=True), False, False, 0)

    note_restart = False
    uninst = ""                              # what the uninstall does now ("" = not running)
    uninst_err = ""

    def _uninstall(self):
        from plundergear import dialogs, uninstall
        look_on = uninstall.look_parts_on()
        pkg = uninstall.package_installed()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        look_cb = Gtk.CheckButton(label=_("Turn the PlunderOS look off ({parts})", parts=", ".join(look_on[:4]) +
                                          ("…" if len(look_on) > 4 else "")))
        look_cb.set_active(True)
        if look_on:
            box.pack_start(look_cb, False, False, 0)
        wipe_cb = Gtk.CheckButton(label=_("Delete PlunderGear's settings too"))
        box.pack_start(wipe_cb, False, False, 0)
        text = _("Its panel buttons, shortcuts, shell commands and autostart go. Programs, tweaks and snapshots stay.")
        if not pkg:
            text += "\n\n" + _("This copy runs from its source folder: it is turned off, the folder stays.")
        ok, _i = dialogs.ask(self.win, None, _("Uninstall PlunderGear?"), text,
                             _("Uninstall") if pkg else _("Turn it all off"), danger=True, field=box)
        if not ok:
            return
        look_off, wipe = bool(look_on) and look_cb.get_active(), wipe_cb.get_active()
        self.uninst, self.uninst_err = _("Starting…"), ""
        self._redraw()

        def say(t):
            GLib.idle_add(lambda: (setattr(self, "uninst", t), self._redraw(), False)[2])

        def work():
            err = uninstall.run(look_off, wipe, say)
            if not err and pkg:
                err = uninstall.remove_package(say)
            GLib.idle_add(done, err)

        def done(err):
            self.uninst = ""
            if err:
                self.uninst_err = err
                self._redraw()
                return False
            dialogs.ask(self.win, None, _("PlunderGear is gone"),
                        _("Thanks for sailing with it. Your programs and the computer's settings stay as they are.")
                        if pkg else _("Everything it put on the desktop is off. Delete its folder when you like."),
                        _("Close"), cancel="")
            app = self.win.get_application()
            app.quitting = True
            if app.tray is not None:
                app.tray.stop()
            app.quit()
            return False
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ PlunderGear's own update
    upd_checking = False
    upd_checked = ""                         # "" / "none" (up to date) / "fail"
    upd_job: Optional[dict] = None           # {step, frac, status, log, error, done, updater}

    def _update_card(self, card: Gtk.Box):
        from plundergear import self_update as su
        info = su.cached()
        job = self.upd_job
        if job and not job.get("done") and not job.get("error"):
            row = self._row(card, _("Updating to {v}…", v=job["version"]),
                      _(su.STEP_TEXT.get(job.get("step", ""), "Starting")) + (f" · {job['status']}" if job.get("status") else ""),
                      _button(_("Cancel"), self._update_cancel, "process-stop-symbolic") if job.get("updater") and
                      job["updater"].cancellable else None)
            job["sub"] = row.get_children()[0].get_children()[1]
            bar = Gtk.ProgressBar()
            bar.set_fraction(job.get("frac", 0.0))
            card.pack_start(bar, False, False, 0)
            job["bar"] = bar
            return
        if job and job.get("done"):
            self._row(card, _("PlunderGear {v} is installed", v=job["version"]),
                      _("It starts with the new version when you restart it."),
                      _button(_("Restart PlunderGear"), self._update_restart, "view-refresh-symbolic", "chip chip-on"))
            return
        if info:
            row = Gtk.Box(spacing=8)
            row.pack_start(_button(_("Captain's Log"), lambda: self._notes(info), "document-properties-symbolic"),
                           False, False, 0)
            row.pack_start(_button(_("Install {v}", v=info["version"]), lambda: self._update_choose(info),
                                   "system-software-update-symbolic", "chip chip-on"), False, False, 0)
            self._row(card, _("PlunderGear {v} is out", v=info["version"]),
                      _("You have {v}. One password, then PlunderGear restarts.", v=APP_VERSION), row)
        else:
            note = {"none": _("You have the newest version."),
                    "fail": self._github_silent()}.get(self.upd_checked, "")
            row = Gtk.Box(spacing=8)
            # what came with each version, any time (user 12-15: only an update showed it)
            row.pack_start(_button(_("Captain's Log"), self._history, "document-properties-symbolic"), False, False, 0)
            row.pack_start(Gtk.Spinner(active=True) if self.upd_checking else
                           _button(_("Check now"), self._update_check, "view-refresh-symbolic"), False, False, 0)
            self._row(card, _("Version {v}", v=APP_VERSION), note, row)
        method = su.install_method()
        if info and method == su.METHOD_UNSUPPORTED:
            card.pack_start(_label(_(("This copy wasn't installed from the package - update it the way you "
                                      "installed it.")), "card-note", wrap=True), False, False, 0)
        if job and job.get("error"):
            n = _label(job["error"], "clean-warn", wrap=True)
            card.pack_start(n, False, False, 0)
            if job.get("detail"):
                d = _label(job["detail"][-600:], "card-note", wrap=True)
                d.set_selectable(True)
                card.pack_start(d, False, False, 0)

    def _github_silent(self) -> str:
        """Why GitHub gave nothing: this network's requests are used up (it says till when), or no connection."""
        from plundergear import self_update as su
        if su.limited:
            return _("GitHub has had too many requests from your network - try again after {t}.", t=su.limited)
        return _("GitHub couldn't be reached - try again later.")

    def _update_check(self):
        from plundergear import self_update as su
        self.upd_checking = True
        self._redraw()

        def work():
            info = attempt(None, su.check)
            GLib.idle_add(done, info, su.reached)

        def done(info, ok):
            self.upd_checking = False
            self.upd_checked = "" if info else ("none" if ok else "fail")     # an older find still counts: Install stays
            self.win.app_update_shown(info)
            self._redraw()
            return False
        threading.Thread(target=work, daemon=True).start()

    def _history(self):
        """The Captain's Log of every version, yours first (GitHub, or what it said last time)."""
        from plundergear import self_update as su

        def work():
            got = attempt([], su.all_notes)
            GLib.idle_add(done, got)

        def done(got):
            if not got:
                from plundergear import dialogs
                dialogs.ask(self.win, None, _("Captain's Log"),
                            self._github_silent(), ok=_("OK"), cancel="")
                return False
            mine = next((r for r in got if r["version"] == APP_VERSION), got[0])
            self._notes(mine, history=got)
            return False
        threading.Thread(target=work, daemon=True).start()

    def _notes(self, info: dict, history: Optional[list] = None):
        """The Captain's Log of a version - its name and look as in PlunderHub (user 12-10) - PlunderGear's logo and
        the words on top, the release text in its own rounded panel (the Plunder wheel and the title under it
        centred, accent headings and dots), GitHub on the left, Install / Close on the right."""
        from plundergear import dialogs, self_update as su
        d = Gtk.Dialog(transient_for=self.win, modal=True)
        d.set_decorated(False)
        bar = Gtk.Box()
        bar.set_size_request(-1, 0)
        d.set_titlebar(bar)
        d.set_resizable(False)
        d.get_style_context().add_class("po-dialog")
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        col.get_style_context().add_class("bug-card")
        col.set_size_request(dialogs.screen_width(720, self.win, 40), -1)
        d.get_content_area().pack_start(col, True, True, 0)

        top = Gtk.Box(spacing=18)
        try:
            from gi.repository import Gdk, GdkPixbuf
            logo = Gtk.Image()
            logo.set_size_request(72, 72)

            def paint(widget, *_a):
                sc = max(1, widget.get_scale_factor())
                pb = GdkPixbuf.Pixbuf.new_from_file_at_size(
                    str(Path(__file__).resolve().parent / "assets" / "plundergear.svg"), 72 * sc, 72 * sc)
                widget.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pb, sc, None))
            logo.connect("realize", paint)
            logo.set_valign(Gtk.Align.START)
            top.pack_start(logo, False, False, 0)
        except Exception:
            pass
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        words.set_valign(Gtk.Align.CENTER)
        words.pack_start(_label(_("Captain's Log"), "po-dialog-title"), False, False, 0)
        if history is None:
            words.pack_start(_label(_("PlunderGear {v} is out - here's what's new.", v=info["version"]),
                                    "po-dialog-text", wrap=True), False, False, 0)
        else:
            words.pack_start(_label(_("What came with each version. You have {v}.", v=APP_VERSION),
                                    "po-dialog-text", wrap=True), False, False, 0)
        date = _label(info.get("date") or "", "bug-small")
        if info.get("date") or history:
            words.pack_start(date, False, False, 0)
        top.pack_start(words, True, True, 0)
        col.pack_start(top, False, False, 0)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        panel.get_style_context().add_class("bug-info")
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_overlay_scrolling(False)       # a fading bar left its glow behind (user 12-10)
        sw.get_style_context().add_class("settings-scroll")
        sw.set_size_request(-1, min(440, max(220, self.win.get_allocated_height() - 330)))
        body = _release_widgets(info.get("notes") or _("No notes came with this version."))
        for side in ("top", "bottom", "start", "end"):
            getattr(body, f"set_margin_{side}")(16)
        sw.add(body)
        if history:
            # one chip per version, newest first (yours marked): the panel shows the picked one
            chips = Gtk.FlowBox()
            chips.set_selection_mode(Gtk.SelectionMode.NONE)
            chips.set_max_children_per_line(8)
            chips.set_column_spacing(6)
            chips.set_row_spacing(6)
            group = None
            for r in history:
                b = Gtk.RadioButton.new_with_label_from_widget(
                    group, r["version"] + ("  · " + _("yours") if r["version"] == APP_VERSION else ""))
                group = group or b
                b.set_mode(False)
                b.get_style_context().add_class("chip")
                b.set_active(r is info)

                def show(btn, r=r):
                    if not btn.get_active():
                        return
                    old = sw.get_child()
                    if old is not None:
                        sw.remove(old)
                    nb = _release_widgets(r.get("notes") or _("No notes came with this version."))
                    for side in ("top", "bottom", "start", "end"):
                        getattr(nb, f"set_margin_{side}")(16)
                    sw.add(nb)
                    nb.show_all()
                    sw.get_vadjustment().set_value(0)
                    date.set_text(r.get("date") or "")
                b.connect("toggled", show)
                chips.add(b)
            col.pack_start(chips, False, False, 0)
        panel.pack_start(sw, True, True, 0)
        col.pack_start(panel, True, True, 0)

        foot = Gtk.Box(spacing=10)
        if info.get("url"):
            gh = Gtk.Button(label=_("Every release on GitHub"))
            gh.set_relief(Gtk.ReliefStyle.NONE)
            gh.get_style_context().add_class("notes-gh")
            gh.set_can_focus(False)
            gh.connect("clicked", lambda *_a: webbrowser.open(info["url"]))
            foot.pack_start(gh, False, False, 0)
        install = None
        if info.get("version") != APP_VERSION and su.install_method() != su.METHOD_UNSUPPORTED:
            install = Gtk.Button(label=_("Install {v}", v=info["version"]))
            install.get_style_context().add_class("accent")
            install.get_style_context().add_class("notes-go")
            install.connect("clicked", lambda *_a: d.response(1))
        close = Gtk.Button(label=_("Close"))
        close.get_style_context().add_class("po-dialog-cancel")
        close.get_style_context().add_class("bug-pill")
        close.connect("clicked", lambda *_a: d.response(Gtk.ResponseType.CLOSE))
        if install is not None:
            foot.pack_end(install, False, False, 0)
            foot.pack_end(close, False, False, 0)
        else:
            close.get_style_context().add_class("accent")
            close.get_style_context().add_class("notes-go")
            foot.pack_end(close, False, False, 0)
        col.pack_start(foot, False, False, 0)
        d.show_all()
        answer = d.run()
        d.destroy()
        if answer == 1:
            self._update_choose(info)

    def _update_choose(self, info: dict):
        """How to install a new version (user 12-10, like PlunderHub): Automatic (recommended - download, check,
        build, install, restart) or Manual (the release page in the browser; the user installs it). A copy not
        installed from the package gets Manual only."""
        from plundergear import dialogs, self_update as su
        from plundergear.welcome import _icon
        v = info["version"]
        url = info.get("url") or f"{GITHUB_URL}/releases/tag/{info.get('tag') or 'v' + v}"
        parent = self.win
        if su.install_method() == su.METHOD_UNSUPPORTED:
            ok, _i = dialogs.ask(parent, _icon("globe", 56, theme.P["accent"]), _("PlunderGear {v} is out", v=v),
                                 _("This copy wasn't installed from the package - update it the way you "
                                   "installed it."), ok=_("Open the release page"), cancel=_("Cancel"))
            if ok:
                webbrowser.open(url)
            return
        choices = [dialogs.Choice(_("Automatic"), _("Recommended. Downloads, checks and installs it - one "
                                                    "password."), _icon("download", 48, theme.P["accent"])),
                   dialogs.Choice(_("Manual"), _("Opens the release page. You install it yourself."),
                                  _icon("globe", 48, theme.P["accent"]))]
        ok, i = dialogs.ask(parent, None, _("Install PlunderGear {v}", v=v), f"v{APP_VERSION}  →  v{v}",
                            ok=_("Install {v}", v=v), cancel=_("Cancel"), choices=choices, default=0,
                            ok_for=lambda i: _("Install {v}", v=v) if i == 0 else _("Open the release page"))
        if not ok:
            return
        if i == 1:
            webbrowser.open(url)
        else:
            self._update_start(info)

    def _update_start(self, info: dict):
        from plundergear import power, self_update as su
        what = power.busy_with()
        if what:
            self.upd_job = {"version": info["version"], "error": _("PlunderGear is still busy with {w} - update it "
                                                                   "when that is done.", w=what)}
            self._redraw()
            return
        job = {"version": info["version"], "step": "", "frac": 0.0, "status": "", "log": []}
        steps = su.steps_for(su.install_method())

        def on_step(step):
            kv = {"step": step, "frac": su.overall(steps, step, 0.0), "status": ""}
            GLib.idle_add(lambda: set_(**kv))

        def on_progress(step, frac, status):
            kv = {"frac": su.overall(steps, step, frac) if frac is not None else job.get("frac", 0.0),
                  "status": status[:90]}
            GLib.idle_add(lambda: set_(**kv))

        def on_log(line):
            job["log"] = (job["log"] + [line])[-40:]

        def set_(**kv):
            redraw = "step" in kv and kv["step"] != job.get("step")
            job.update(kv)
            if redraw:
                self._redraw()
                return False
            self.win.update_banner.progress(job)
            if job.get("bar") is not None:
                job["bar"].set_fraction(job["frac"])
                if job.get("sub") is not None:
                    job["sub"].set_text(_(su.STEP_TEXT.get(job.get("step", ""), "Starting")) +
                                        (f" · {job['status']}" if job.get("status") else ""))
            return False

        def work():
            try:
                with power.side_job(_("updating PlunderGear")):       # no computer restart / closing meanwhile
                    job["updater"].run()
                GLib.idle_add(finish, None, "")
            except su.Cancelled:
                GLib.idle_add(finish, _("Stopped - nothing was installed."), "")
            except su.UpdateError as e:
                GLib.idle_add(finish, _(e.text), e.detail or "\n".join(job["log"][-12:]))
            except Exception as e:                  # noqa: BLE001 - never left at "Updating…" for good
                GLib.idle_add(finish, _("The update stopped on an error - nothing was installed."), repr(e))

        def finish(err, detail):
            job["updater"] = None
            if err:
                job["error"], job["detail"] = err, detail
            else:
                job["done"] = True
                su.CACHE.unlink(missing_ok=True)
                self.win.app_update_shown(None)
                # by itself, unless that would interrupt something: then the card's Restart button stays
                if not self._restart_would_interrupt() and self._update_restart():
                    return False
            self._redraw()
            return False

        job["updater"] = su.Updater(info.get("tag") or "v" + info["version"], on_step, on_progress, on_log)
        self.upd_job = job
        threading.Thread(target=work, daemon=True).start()
        self._redraw()

    def _update_cancel(self):
        if self.upd_job and self.upd_job.get("updater"):
            self.upd_job["updater"].cancel()

    def _restart_would_interrupt(self) -> bool:
        """The window was closed, a job runs, another window is open, or Drives has changes not applied yet."""
        from plundergear import power
        if not self.win.get_visible() or power.jobs_busy():
            return True
        if any(isinstance(w, Gtk.Window) and w is not self.win and w.get_visible() and
               w.get_window_type() == Gtk.WindowType.TOPLEVEL for w in Gtk.Window.list_toplevels()):
            return True
        drives = getattr(self.win, "holds", None)
        return bool(drives is not None and drives.plan.ops)

    def _update_restart(self) -> bool:
        from plundergear import power, self_update as su
        if power.jobs_busy() or not su.spawn_restart():
            return False
        self.win.get_application().quit()
        return True

    def _pick(self, save: bool) -> Optional[str]:
        from plundergear import settings_backup as sb
        dlg = Gtk.FileChooserNative.new(_("Save PlunderGear's settings") if save else _("Restore PlunderGear's settings"),
                                        self.win, Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN,
                                        None, None)
        flt = Gtk.FileFilter()
        flt.set_name(_("PlunderGear settings (*.pgsettings)"))
        flt.add_pattern("*.pgsettings")
        dlg.add_filter(flt)
        if save:
            dlg.set_do_overwrite_confirmation(True)
            dlg.set_current_name(sb.default_name())
        dlg.set_current_folder(os.path.expanduser("~"))
        ok = dlg.run() == Gtk.ResponseType.ACCEPT
        path = dlg.get_filename() if ok else None
        dlg.destroy()
        if path and save and not path.endswith(".pgsettings"):
            path += ".pgsettings"
        return path

    def _run(self, work: Callable[[], tuple]):
        self.busy, self.note, self.note_restart = "backup", None, False
        self._redraw()

        def run():
            res = attempt(lambda e: (str(e), False), work)
            GLib.idle_add(done, res)

        def done(res):
            self.busy = ""
            self.note, self.note_restart = res
            self._redraw()
            return False
        threading.Thread(target=run, daemon=True).start()

    def _backup_save(self):
        path = self._pick(True)
        if not path:
            return
        from plundergear import settings_backup as sb

        def work():
            err = sb.save(path)
            return (err or _("Saved: {p}", p=path.replace(os.path.expanduser("~"), "~"))), False
        self._run(work)

    def _backup_load(self):
        path = self._pick(False)
        if not path:
            return
        from plundergear import settings_backup as sb

        def work():
            err = sb.restore(path)
            if err:
                return err, False
            return _("Brought back. PlunderGear starts again to use them."), True
        self._run(work)

    def _restart(self):
        from plundergear import power
        what = power.busy_with()
        if what:
            self.note = _("PlunderGear is still busy with {w} - restart it when that is done.", w=what)
            self._redraw()
            return
        # started after this copy is gone: PlunderGear is single-instance, a new one would only wake this one
        subprocess.Popen(["sh", "-c", 'sleep 1.5; exec "$@"', "sh"] + _restart_command(), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.win.get_application().quit()

    def _open(self, path: str):
        os.makedirs(path, exist_ok=True)
        subprocess.Popen(["xdg-open", path], start_new_session=True, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)

    # ------------------------------------------------------------ About
    def _about(self):
        """The About tab (user 12-06: redone, the PlunderOS storm behind it): a banner with the logo, the name and
        the links, then three cards - who made it, what it talks to, the credits."""
        from pathlib import Path
        from plundergear import app_icon
        from plundergear.welcome_art import StormBackdrop
        assets = Path(__file__).resolve().parent / "assets"

        # --- the banner
        backdrop = StormBackdrop(assets / "about-banner.jpg", "left", focus_y=0.45)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        inner.set_app_paintable(True)
        inner.connect("draw", lambda w, cr: backdrop.paint(w, cr))
        inner.get_style_context().add_class("about-banner")
        head = reflow.Flex(spacing=18, folded_spacing=10)   # narrow window: the logo above the name
        logo = app_icon.logo_image(92)
        logo.set_halign(Gtk.Align.START)
        logo.set_valign(Gtk.Align.CENTER)
        head.pack_start(logo, False, False, 0)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        words.set_valign(Gtk.Align.CENTER)
        name_row = Gtk.Box(spacing=12)
        name = Gtk.Label(xalign=0)
        name.set_markup('Plunder<span foreground="{}">Gear</span>'.format(theme.P["accent"]))
        name.get_style_context().add_class("about-name")
        name_row.pack_start(name, False, False, 0)
        beta = _label("BETA", "beta-pill")
        beta.set_valign(Gtk.Align.CENTER)
        name_row.pack_start(beta, False, False, 0)
        words.pack_start(name_row, False, False, 0)
        for text, css in ((_("All the gear your ship needs."), "about-slogan"),
                          (_("Version {v} · made by {a}", v=APP_VERSION, a=APP_AUTHOR), "about-sub")):
            line = _label(text, css)
            line.set_line_wrap(True)                    # narrow window: on two lines rather than cut off
            words.pack_start(line, False, False, 0)
        head.pack_start(words, True, True, 0)
        inner.pack_start(head, False, False, 0)
        links = reflow.wrap(8)                          # the pills break onto a new line when narrow
        for text, icon, cb in ((_("GitHub"), "github", lambda: webbrowser.open(GITHUB_URL)),
                               (_("Support on Ko-fi"), "coffee", lambda: webbrowser.open(KOFI_URL)),
                               (_("Report a bug"), "bug", self._report),
                               (_("Welcome tour"), "ship-wheel", self._welcome)):
            reflow.wrap_add(links, self._about_pill(text, icon, cb))
        inner.pack_start(links, False, False, 0)
        self._backdrop = backdrop                       # kept alive with the tab
        self.body.pack_start(inner, False, False, 0)

        # --- three cards
        grid = reflow.Cols(2, spacing=16)               # under each other on a narrow window
        grid.add_cell(self._about_card("eye", _("Your privacy"), [
            _("No account, no tracking, no data collected."),
            _(("It mostly talks to GitHub (updates, Proton), archlinux.org (news), pkgstats (popularity) and the "
               "repositories, AUR and Flathub. The full list is in the README.")),
        ]))
        credits = self._about_card("scroll-text", _("Credits and license"), [
            _("License: GNU GPL v3.0 or later."),
            _("Made by {a}, with help from AI (Claude) - every change is reviewed and tested before release.",
              a=APP_AUTHOR),
            _("Icons: Lucide (ISC). Font: Inter (SIL OFL 1.1)."),
            _("The Storm wallpaper is AI-generated (ChatGPT)."),
        ])
        lic = self._about_pill(_("Read the license"), "file-text", lambda: webbrowser.open(LICENSE_URL), small=True)
        lic.set_halign(Gtk.Align.START)
        credits.pack_start(lic, False, False, 0)
        grid.add_cell(credits)
        self.body.pack_start(grid, False, False, 0)

    def _about_pill(self, text, icon, cb, small=False) -> Gtk.Button:
        from plundergear.welcome import _icon
        b = Gtk.Button()
        b.get_style_context().add_class("about-pill")
        if small:
            b.get_style_context().add_class("about-pill-small")
        b.set_can_focus(False)
        row = Gtk.Box(spacing=8)
        row.pack_start(_icon(icon, 16, theme.P["accent"]), False, False, 0)
        row.pack_start(Gtk.Label(label=text), False, False, 0)
        b.add(row)
        b.connect("clicked", lambda *_a: cb())
        return b

    def _about_card(self, icon, title, lines) -> Gtk.Box:
        from plundergear.welcome import _icon
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("card")
        card.get_style_context().add_class("about-card")
        head = Gtk.Box(spacing=10)
        disc = Gtk.Box()
        disc.get_style_context().add_class("about-card-icon")
        disc.pack_start(_icon(icon, 18, theme.P["accent"]), True, True, 0)
        head.pack_start(disc, False, False, 0)
        t = _label(title, "card-value-sm")
        t.set_valign(Gtk.Align.CENTER)
        head.pack_start(t, False, False, 0)
        card.pack_start(head, False, False, 2)
        for line in lines:
            lbl = _label(line, "card-note", wrap=True)
            lbl.set_max_width_chars(40)
            card.pack_start(lbl, False, False, 0)
        return card

    def _welcome(self):
        from plundergear import welcome
        welcome.show(self.win)

    def _report(self):
        from plundergear import bug_report
        bug_report.show(self.win)


def _restart_command():
    from plundergear import tray
    return tray._launch_command()


_WHEEL_IMG = re.compile(r"<img\b[^>]*\bsrc=\"[^\"]*/plunder-wheel\.png\"", re.IGNORECASE)


def _wheel_image(px: int) -> Gtk.Widget:
    """The bundled Plunder wheel, centred, sharp on a scaled screen (empty space when it can't be read)."""
    from gi.repository import Gdk, GdkPixbuf
    image = Gtk.Image()
    image.set_halign(Gtk.Align.CENTER)
    image.set_size_request(px, px)

    def paint(widget, *_a):
        scale = max(1, widget.get_scale_factor())
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_size(str(Path(__file__).resolve().parent / "assets" /
                                                            "plunder-wheel.png"), px * scale, px * scale)
        except GLib.Error:
            return
        widget.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pb, scale, None))
    image.connect("realize", paint)
    return image


def _release_widgets(text: str) -> Gtk.Widget:
    """A release's GitHub markdown as widgets, like PlunderHub's Captain's Log: the Plunder wheel (the bundled
    copy) with the title under it centred, accent headings, accent dots before the points, an indented code
    block for the install lines; inline **bold**, `code`, [text](link) as in _release_markup."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    # room between the lines, like PlunderHub's Captain's Log (user 12-10: too crowded)
    tall = Pango.version_check(1, 50, 0) is None
    after_wheel = False
    centre_next = False                       # the line under the centred title (its subtitle) centred too
    first = True
    code: List[str] = []

    def lbl(markup: str, css: str = "notes-line") -> Gtk.Label:
        w = Gtk.Label(xalign=0)
        w.set_line_wrap(True)
        w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(80)
        w.set_selectable(True)
        w.set_can_focus(False)
        w.set_markup(f'<span line_height="1.3">{markup}</span>' if tall else markup)
        w.get_style_context().add_class(css)
        return w

    def flush_code():
        if code:
            w = lbl("<tt>" + "\n".join(code) + "</tt>", "notes-code")
            w.set_line_wrap(False)
            box.pack_start(w, False, False, 2)
            code.clear()

    for raw in text.replace("\r", "").split("\n"):
        if _WHEEL_IMG.search(raw):
            flush_code()
            wheel = _wheel_image(96)
            box.pack_start(wheel, False, False, 0)
            after_wheel, first = True, False
            continue
        if re.match(r"^\s*</?[a-zA-Z][^>]*>\s*(<[^>]*>\s*)*$", raw):
            continue
        if raw.startswith("    ") and raw.strip():
            code.append(GLib.markup_escape_text(raw[4:]))
            continue
        flush_code()
        if not raw.strip():
            continue
        t = GLib.markup_escape_text(raw.rstrip())
        t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"`([^`]+)`", r"<tt>\1</tt>", t)
        m = re.match(r"^(#{1,6})\s+(.*)$", t)
        if m:
            size = {1: "x-large", 2: "x-large"}.get(len(m.group(1)), "large")
            w = lbl(f"<span size='{size}' weight='bold' foreground='{theme.P['accent']}'>{m.group(2)}</span>")
            w.set_margin_top(4 if first or after_wheel else 20)
            w.set_margin_bottom(2)
            if after_wheel:                   # the title under the wheel, centred like it (user 12-10)
                w.set_xalign(0.5)
                w.set_justify(Gtk.Justification.CENTER)
            box.pack_start(w, False, False, 0)
            centre_next = after_wheel
            after_wheel = first = False
            continue
        after_wheel = first = False
        m = re.match(r"^(\s*)[-*]\s+(.*)$", t)
        if m:
            centre_next = False
            row = Gtk.Box(spacing=12)
            row.set_margin_start(4 + 20 * (len(m.group(1)) // 2))
            row.set_margin_bottom(2)
            dot = lbl(f"<span foreground='{theme.P['accent']}'>•</span>", "notes-line")
            dot.set_valign(Gtk.Align.START)
            dot.set_selectable(False)
            row.pack_start(dot, False, False, 0)
            row.pack_start(lbl(m.group(2)), True, True, 0)
            box.pack_start(row, False, False, 0)
            continue
        w = lbl(t)
        if centre_next and not re.match(r"^(\s*)[-*]\s+", t):
            w.set_xalign(0.5)
            w.set_justify(Gtk.Justification.CENTER)
            w.set_margin_bottom(10)
        else:
            w.set_margin_bottom(4)
        centre_next = False
        box.pack_start(w, False, False, 0)
    flush_code()
    return box


def _release_markup(text: str) -> str:
    """A release's GitHub markdown as Pango markup: headings bold and bigger, '- ' bullets, **bold**, `code`,
    [text](link) as its text; HTML-only lines (a picture) are left out."""
    import re
    out = []
    for line in text.replace("\r", "").split("\n"):
        if re.match(r"^\s*</?[a-zA-Z][^>]*>\s*(<[^>]*>\s*)*$", line):
            continue  # an HTML-only line (the logo picture on GitHub) - nothing to show here
        t = GLib.markup_escape_text(line.rstrip())
        t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"`([^`]+)`", r"<tt>\1</tt>", t)
        m = re.match(r"^(#{1,6})\s+(.*)$", t)
        if m:
            size = {1: "x-large", 2: "large"}.get(len(m.group(1)), "medium")
            out.append(f"<span size='{size}' weight='bold'>{m.group(2)}</span>")
            continue
        m = re.match(r"^(\s*)[-*]\s+(.*)$", t)
        if m:
            out.append("   " * (len(m.group(1)) // 2) + "  •  " + m.group(2))
            continue
        out.append(t)
    return "\n".join(out).strip("\n")


AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "hu.ikraja.PlunderGear.desktop"


def autostart_on() -> bool:
    return AUTOSTART.is_file()


def set_autostart(on: bool):
    if not on:
        AUTOSTART.unlink(missing_ok=True)
        return
    import shlex
    from plundergear import tray
    cmd = " ".join(shlex.quote(c) for c in tray._launch_command()) + " --hidden"
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART.write_text("[Desktop Entry]\nType=Application\nName=PlunderGear\nComment=PlunderGear in the tray\n"
                         f"Exec={cmd}\nIcon=plundergear\nTerminal=false\nX-GNOME-Autostart-enabled=true\n")
