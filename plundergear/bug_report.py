# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Report a bug (user 12-06: like PlunderHub's): the top bar's Report bug and Settings > About open it.

Three questions a good report answers, a note that nothing personal is shared, the system folded into one line
(open it to read or copy it), the e-mail address for those without a GitHub account, the log (copy / save), and
GitHub's bug form (.github/ISSUE_TEMPLATE/bug_report.yml) with the system filled in. GitHub opens in the
browser and the window stays open; the X or Esc closes it."""

import os
import threading
import time
import webbrowser

from gi.repository import Gdk, GLib, Gtk, Pango

from plundergear import dialogs  # noqa: E402
from plundergear.constants import BUG_EMAIL
from plundergear.i18n import _
from plundergear.theme import P

QUESTIONS = (("What did you do?", "Which page, button or program"),
             ("What happened?", "And what you expected instead"),
             ("How often?", "Every time or only sometimes? A screenshot helps"))


def _icon(name: str, px: int, color: str = "") -> Gtk.Image:
    from plundergear import icons
    img = Gtk.Image()
    img.set_size_request(px, px)

    def draw(*_a):
        scale = img.get_scale_factor()
        pb = icons.pixbuf(name, px * scale, color or P["accent"])
        if pb is not None:
            img.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(pb, scale, None))
    img.connect("realize", draw)
    return img


def _label(text, css="", wrap=False, chars=0, xalign=0.0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if chars:
        lbl.set_max_width_chars(chars)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    return lbl


def _pill(text: str, css: str = "po-dialog-cancel bug-pill") -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.set_can_focus(False)
    return b


def _copy(text: str):
    cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    cb.set_text(text, -1)
    cb.store()


def show(parent: Gtk.Window):
    from plundergear import diagnostics
    state = {"lines": [], "alive": True, "open": False}
    d = Gtk.Dialog(transient_for=parent, modal=True)
    d.set_decorated(False)
    bar = Gtk.Box()
    bar.set_size_request(-1, 0)
    d.set_titlebar(bar)
    d.set_resizable(False)
    d.get_style_context().add_class("po-dialog")
    col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    col.get_style_context().add_class("bug-card")
    col.set_size_request(dialogs.screen_width(760, parent, 40), -1)
    # a small screen: the whole card scrolls instead of running off it (user 12-10)
    d.get_content_area().pack_start(dialogs.fit_screen(col, parent, 40, 40), True, True, 0)

    def copied(btn: Gtk.Button, text: str):
        btn.set_label(_("Copied"))
        GLib.timeout_add(1500, lambda: (state["alive"] and btn.set_label(text), False)[1])

    # --- the heading: the bug in its round badge, the words, the X
    top = Gtk.Box(spacing=18)
    badge = Gtk.Box()
    badge.get_style_context().add_class("bug-badge")
    badge.set_valign(Gtk.Align.START)
    badge.pack_start(_icon("bug", 28), True, True, 0)
    top.pack_start(badge, False, False, 0)
    words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    words.set_valign(Gtk.Align.CENTER)
    words.pack_start(_label(_("Report a bug"), "po-dialog-title"), False, False, 0)
    words.pack_start(_label(_("A good report answers three questions:"), "po-dialog-text"), False, False, 0)
    top.pack_start(words, True, True, 0)
    close = Gtk.Button()
    close.get_style_context().add_class("bug-close")
    close.add(_icon("x", 16, P["fg"]))
    close.set_valign(Gtk.Align.START)
    close.set_can_focus(False)
    close.set_tooltip_text(_("Close"))
    close.connect("clicked", lambda *_a: d.response(Gtk.ResponseType.CLOSE))
    top.pack_end(close, False, False, 0)
    col.pack_start(top, False, False, 0)

    # --- the three questions side by side
    steps = Gtk.Grid(column_spacing=8, column_homogeneous=True)
    for i, (t, s) in enumerate(QUESTIONS):
        card = Gtk.Box(spacing=12)
        card.get_style_context().add_class("bug-step")
        num = _label(str(i + 1), "bug-step-num")
        num.set_valign(Gtk.Align.START)
        card.pack_start(num, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.pack_start(_label(_(t), "bug-step-title", wrap=True, chars=16), False, False, 0)
        texts.pack_start(_label(_(s), "bug-step-text", wrap=True, chars=16), False, False, 0)
        card.pack_start(texts, True, True, 0)
        steps.attach(card, i, 0, 1, 1)
    col.pack_start(steps, False, False, 0)

    # --- nothing personal is shared
    privacy = Gtk.Box(spacing=12)
    privacy.get_style_context().add_class("bug-privacy")
    shield = _icon("shield-check", 24)
    shield.set_valign(Gtk.Align.CENTER)
    privacy.pack_start(shield, False, False, 0)
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    texts.pack_start(_label(_("Nothing personal is shared"), "bug-section"), False, False, 0)
    texts.pack_start(_label(_("Your home folder, user name and computer name are removed before anything is copied "
                              "or saved."), "bug-small", wrap=True, chars=70), False, False, 0)
    privacy.pack_start(texts, True, True, 0)
    col.pack_start(privacy, False, False, 0)

    # --- "Your system": one line, folded; a click unfolds the list
    sys_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    sys_card.get_style_context().add_class("bug-info")
    head = Gtk.Box(spacing=8)
    toggle = Gtk.Button()
    toggle.set_relief(Gtk.ReliefStyle.NONE)
    toggle.set_can_focus(False)
    toggle.get_style_context().add_class("bug-toggle")
    t_in = Gtk.Box(spacing=8)
    chev = Gtk.Stack()
    chev.add_named(_icon("chevron-right", 16), "r")
    chev.add_named(_icon("chevron-down", 16), "d")
    t_in.pack_start(chev, False, False, 0)
    t_in.pack_start(_label(_("Your system"), "bug-section"), False, False, 0)
    brief = _label("…", "bug-small")
    brief.set_ellipsize(Pango.EllipsizeMode.END)
    brief.set_max_width_chars(52)
    t_in.pack_start(brief, True, True, 0)
    toggle.add(t_in)
    head.pack_start(toggle, True, True, 0)
    copy_info = _pill(_("Copy"), "po-dialog-cancel bug-small-pill")
    head.pack_start(copy_info, False, False, 0)
    sys_card.pack_start(head, False, False, 0)
    info = Gtk.Grid(column_spacing=14, row_spacing=3)
    info.set_margin_top(6)
    info.set_margin_bottom(6)
    info.set_margin_start(32)
    rev = Gtk.Revealer()
    rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
    rev.set_transition_duration(180)
    rev.add(info)
    sys_card.pack_start(rev, False, False, 0)
    col.pack_start(sys_card, False, False, 0)

    # --- no GitHub account: the same by e-mail
    mail = Gtk.Box(spacing=12)
    mail.get_style_context().add_class("bug-info")
    env = _icon("mail", 22)
    env.set_valign(Gtk.Align.CENTER)
    mail.pack_start(env, False, False, 0)
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
    texts.set_valign(Gtk.Align.CENTER)
    texts.pack_start(_label(_("No GitHub account?"), "bug-section"), False, False, 0)
    texts.pack_start(_label(_("Send the same by e-mail: what happened, your system and the log."), "bug-small",
                            wrap=True, chars=40), False, False, 0)
    mail.pack_start(texts, True, True, 0)
    addr = _label(BUG_EMAIL, "bug-mail-address")
    addr.set_selectable(True)
    addr.set_can_focus(False)
    addr.set_valign(Gtk.Align.CENTER)
    mail.pack_start(addr, False, False, 0)
    copy_mail = _pill(_("Copy"), "po-dialog-cancel bug-small-pill")
    mail.pack_start(copy_mail, False, False, 0)
    col.pack_start(mail, False, False, 0)

    # --- the log on the left, GitHub on the right
    foot = Gtk.Box(spacing=8)
    foot.set_margin_top(6)
    copy_log = _pill(_("Copy log"))
    save_log = _pill(_("Save log…"))
    foot.pack_start(copy_log, False, False, 0)
    foot.pack_start(save_log, False, False, 0)
    github = Gtk.Button()
    github.get_style_context().add_class("accent")
    github.get_style_context().add_class("welcome-next")
    g_in = Gtk.Box(spacing=10)
    g_in.pack_start(Gtk.Label(label=_("Report on GitHub")), False, False, 0)
    key = Gtk.Label(label="Enter")
    key.get_style_context().add_class("wt-key")
    g_in.pack_start(key, False, False, 0)
    github.add(g_in)
    github.set_can_focus(False)
    foot.pack_end(github, False, False, 0)
    col.pack_start(foot, False, False, 0)

    # --- the system, gathered off the GTK thread
    def fill(lines):
        if not state["alive"]:
            return False
        state["lines"] = lines
        brief.set_text(diagnostics.summary(lines))
        for row, (k, v) in enumerate(lines):
            info.attach(_label(k, "bug-small"), 0, row, 1, 1)
            val = _label(v, "", wrap=True, chars=60)
            val.set_selectable(True)
            val.set_can_focus(False)
            info.attach(val, 1, row, 1, 1)
        info.show_all()
        return False

    def gather():
        try:
            lines = diagnostics.system_lines()
        except Exception:                         # noqa: BLE001 - the window still works without it
            lines = [("PlunderGear", "?")]
        GLib.idle_add(fill, lines)
    threading.Thread(target=gather, daemon=True).start()

    def on_toggle(_b):
        state["open"] = not state["open"]
        rev.set_reveal_child(state["open"])
        chev.set_visible_child_name("d" if state["open"] else "r")
    toggle.connect("clicked", on_toggle)

    def system_text():
        return diagnostics.system_text(state["lines"] or diagnostics.system_lines())

    copy_info.connect("clicked", lambda b: (_copy(system_text()), copied(b, _("Copy"))))
    copy_mail.connect("clicked", lambda b: (_copy(BUG_EMAIL), copied(b, _("Copy"))))
    copy_log.connect("clicked", lambda b: (_copy(diagnostics.report()), copied(b, _("Copy log"))))

    def on_save(_b):
        fc = Gtk.FileChooserNative.new(_("Save the log"), d, Gtk.FileChooserAction.SAVE, _("Save"), _("Cancel"))
        fc.set_current_folder(os.path.expanduser("~"))
        fc.set_current_name(time.strftime("plundergear-report-%Y%m%d-%H%M.txt"))
        fc.set_do_overwrite_confirmation(True)
        if fc.run() == Gtk.ResponseType.ACCEPT:
            err = diagnostics.save(fc.get_filename())
            if err:
                from plundergear import dialogs
                dialogs.ask(d, None, _("The file couldn't be saved"), err, _("Close"), cancel="")
            else:
                save_log.set_label(_("Saved"))
                GLib.timeout_add(1500, lambda: (state["alive"] and save_log.set_label(_("Save log…")), False)[1])
    save_log.connect("clicked", on_save)

    def on_github(*_a):
        webbrowser.open(diagnostics.issue_url(system_text()))
    github.connect("clicked", on_github)

    def on_key(_w, ev) -> bool:
        if ev.keyval == Gdk.KEY_Escape:
            d.response(Gtk.ResponseType.CLOSE)
            return True
        if ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            on_github()
            return True
        return False
    d.connect("key-press-event", on_key)

    d.show_all()
    d.run()
    state["alive"] = False
    d.destroy()
