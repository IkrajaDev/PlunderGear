# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The two windows about where programs come from (user 12-07):
manage() - Updates > Mirrors > Manage: pacman's package sources on / off / added / removed, and which servers of a
mirror list are used; nothing changes before Apply and its question.
programs() - Programs > Sources: which sources Programs shows and installs from; only what is shown changes."""

import re
import threading
from typing import Callable, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from plundergear import dialogs  # noqa: E402
from plundergear import cargo_index, icons, plan_dialog, source_logos, sources, sources_root as SR  # noqa: E402
from plundergear.i18n import _, tr  # noqa: E402
from plundergear.holds_page import Form, _entry, _label  # noqa: E402

LOCKS = {"system": "Part of the system, always on.",
         "multilib": "Needed: 32-bit programs from here are installed.",
         "kernel": "Needed: your CachyOS kernel comes from here.",
         "cpu": "Needed: the packages for your processor come from CachyOS."}


def _logo(kind: str, repo: str = "") -> Gtk.Widget:
    from plundergear.cargo_page import _source_logo
    owner = cargo_index.repo_owner(repo) if kind == "pacman" else ""
    known = kind != "pacman" or owner == "Arch" or source_logos.owner_pixbuf(owner, 32) is not None
    w = _source_logo(kind, 32, repo) if known else icons.lucide("package", 28)
    w.set_size_request(40, 32)
    w.set_valign(Gtk.Align.CENTER)
    return w


def _row(pic: Gtk.Widget, title: str, note: str, warn: str = "") -> tuple:
    """(the row, the box at its right end)"""
    row = Gtk.Box(spacing=14)
    row.get_style_context().add_class("off-row")
    row.pack_start(pic, False, False, 0)
    col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
    col.pack_start(_label(title, "card-value-sm"), False, False, 0)
    for text, css in ((note, "card-note"), (warn, "card-note warn")):
        if text:
            lbl = _label(text, css, wrap=True)
            lbl.set_max_width_chars(48)
            col.pack_start(lbl, False, False, 0)
    row.pack_start(col, True, True, 0)
    end = Gtk.Box(spacing=10, valign=Gtk.Align.CENTER)
    row.pack_end(end, False, False, 0)
    return row, end


def _switch(on: bool, cb: Callable[[bool], None]) -> Gtk.Switch:
    sw = Gtk.Switch(active=on, valign=Gtk.Align.CENTER)
    sw.connect("notify::active", lambda s, _p: cb(s.get_active()))
    return sw


def _icon_button(icon: str, tip: str, cb: Callable[[], None]) -> Gtk.Button:
    b = Gtk.Button(valign=Gtk.Align.CENTER)
    b.add(icons.lucide(icon, 16))
    b.get_style_context().add_class("chip")
    b.set_tooltip_text(tip)
    b.connect("clicked", lambda *_: cb())
    return b


def _chip(text: str, cb: Callable[[], None]) -> Gtk.Button:
    b = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
    b.get_style_context().add_class("chip")
    b.connect("clicked", lambda *_: cb())
    return b


def _clear(box: Gtk.Container):
    for c in box.get_children():
        c.destroy()


# ------------------------------------------------------------------ adding a source
def _ask_source(parent, taken: List[str]) -> Optional[dict]:
    """The user's own source: its name and address, tried before it is taken."""
    f = Form(parent, "Add a package source", "Its maker's page tells these. Only add one you trust: its packages "
             "can change anything on your computer.", ok="Check and add")
    name = _entry(placeholder="chaotic-aur")
    url = _entry(placeholder="https://example.org/$repo/$arch")
    key = _entry(placeholder="3056513887B78AEB")
    f.field("NAME", name)
    f.field("ADDRESS", url)
    f.field("KEY", key, "Its packages are checked with it. Leave it empty if the page names none.")
    bare = Gtk.CheckButton(label="Its packages aren't signed")
    f.body.pack_start(bare, False, False, 0)
    warn = _label("Nobody can tell then if a package was changed on the way.", "card-note warn", wrap=True)
    warn.set_no_show_all(True)
    f.body.pack_start(warn, False, False, 0)
    bare.connect("toggled", lambda b: (warn.set_visible(b.get_active()), key.set_sensitive(not b.get_active())))
    got: dict = {}

    def check() -> str:
        n, u = name.get_text().strip().strip("[]"), sources.tidy_url(url.get_text())
        k = re.sub(r"^0X|\s", "", key.get_text().upper()) if not bare.get_active() else ""
        if not re.fullmatch(SR.NAME, n) or n in ("options", "local"):
            return "The name can have letters, numbers and - _ . only."
        if n in taken:
            return f"“{n}” is in the list already."
        if k and not re.fullmatch(SR.KEY, k):
            return "A key is 16 or 40 characters, numbers and A to F."
        err = _wait(f, lambda: sources.try_server(u, n))
        if not err:
            got.update(do="add", repo=n, server=u, key=k, unsigned=bare.get_active())
        return err
    f.check = check
    ok = f.run()
    f.destroy()
    return got if ok and got else None


def _wait(f: Form, work: Callable[[], str]) -> str:
    """work() in a thread while the window says so."""
    old = f.ok.get_label()
    f.ok.set_label("Checking…")
    f.box.set_sensitive(False)
    res: List[str] = []
    loop = GLib.MainLoop()

    def go():
        try:
            res.append(work())
        except Exception as e:                   # noqa: BLE001 - said in the window
            res.append(str(e))
        GLib.idle_add(loop.quit)
    threading.Thread(target=go, daemon=True).start()
    gone = f.d.connect("destroy", lambda *_: loop.quit())
    loop.run()
    if not res:
        return "Stopped."
    f.d.disconnect(gone)
    f.ok.set_label(old)
    f.box.set_sensitive(True)
    return res[0]


# ------------------------------------------------------------------ Updates > Mirrors > Manage
class _Manage:
    def __init__(self, parent, have: List[sources.Source], lists: List[sources.Servers], tab: str):
        self.parent = parent
        self.have, self.lists = have, lists
        self.want: Dict[str, object] = {s.name: s.on for s in have}        # True / False / "gone"
        self.added: List[dict] = []
        self.cachyos = False
        self.cpu = sources.cpu_builds()
        self.cpu_want = bool(self.cpu and self.cpu.on)
        self.cpu_size: Optional[tuple] = None
        self.state = {l.path: {"rows": [list(x) for x in l.servers], "own": list(l.own)} for l in lists}
        self.lists.sort(key=lambda l: l.name != "Arch")
        self.list = next((l for l in self.lists if not l.fixed), self.lists[0] if self.lists else None)
        self.f = Form(parent, "Package sources and servers",
                      "A source decides which packages you get. A server is only the place they are downloaded from.",
                      ok="Apply")
        self.f.fit = lambda *_: False
        self.f.box.set_size_request(dialogs.screen_width(720, parent), -1)
        self.f.scroll.set_size_request(-1, min(470, self.f._max_h - 60))
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.f.box.pack_start(head, False, False, 0)
        self.f.box.reorder_child(head, 2)
        tabs = Gtk.Box(spacing=8)
        self.tabs = {}
        for key, text in (("sources", "Sources"), ("servers", "Servers")):
            self.tabs[key] = _chip(text, lambda k=key: self.show(k))
            tabs.pack_start(self.tabs[key], False, False, 0)
        self.which = Gtk.Box(spacing=8)                  # Servers: whose list
        tabs.pack_end(self.which, False, False, 0)
        head.pack_start(tabs, False, False, 0)
        self.tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        head.pack_start(self.tools, False, False, 0)
        self.show(tab)

    def show(self, tab: str):
        self.tab = tab
        for k, b in self.tabs.items():
            (b.get_style_context().add_class if k == tab else b.get_style_context().remove_class)("chip-on")
        for box in (self.which, self.tools, self.f.body):
            _clear(box)
        self.f.error.hide()
        (self._sources if tab == "sources" else self._servers)()
        self.which.show_all()
        self.tools.show_all()
        self.f.body.show_all()
        self.f.scroll.get_vadjustment().set_value(0)
        self._changed()

    def _changed(self):
        self.f.ok.set_sensitive(bool(self.steps()) or self.cachyos_off())

    # -- sources
    def _set(self, name: str, what, redraw: bool = False):
        self.want[name] = what
        if name == "cachyos" and not redraw:
            self._cpu_fits()
        elif name == "cachyos" and what != True:         # noqa: E712 - "gone" too
            self.cpu_want = False
        if redraw:
            at = self.f.scroll.get_vadjustment().get_value()
            self.show("sources")
            GLib.idle_add(lambda: self.f.scroll.get_vadjustment().set_value(at) and False)
        self._changed()

    def _sources(self):
        """The ones you can change first, then Add a source; the locked ones (part of the system) at the bottom
        (user 12-09)."""
        def one(s):
            owner = cargo_index.repo_owner(s.name)
            title = owner if owner.lower() == s.name.lower() else f"{owner}: {s.name}"
            note = sources.WHAT.get(s.name, sources.host(s.server) if s.server else "")
            if s.lock:
                note = " ".join(x for x in (tr(note), tr(LOCKS[s.lock])) if x)
            elif s.packages:
                n = len(s.packages)
                note = " ".join(x for x in (tr(note), _("{n} installed from here.", n=n)) if x)
            row, end = _row(_logo("pacman", s.name), title, note, "Its packages aren't signed." if s.unsigned else "")
            if s.packages:
                row.set_tooltip_text(", ".join(s.packages[:40]) + ("…" if len(s.packages) > 40 else ""))
            if self.want[s.name] == "gone":
                end.pack_start(_label("Will be removed", "card-note"), False, False, 0)
                end.pack_start(_icon_button("undo-2", "Keep it", lambda s=s: self._set(s.name, s.on, True)),
                               False, False, 0)
            elif s.lock:
                end.pack_start(icons.lucide("lock", 18), False, False, 0)
            else:
                if s.name != "multilib" and not s.ours:
                    end.pack_start(_icon_button("trash-2", "Remove it from the list",
                                                lambda s=s: self._set(s.name, "gone", True)), False, False, 0)
                end.pack_start(_switch(bool(self.want[s.name]), lambda v, s=s: self._set(s.name, v)), False, False, 0)
            self.f.body.pack_start(row, False, False, 0)
            if s.name == "cachyos":
                self._cpu_row()
        for s in self.have:
            if not s.lock:
                one(s)
        if not any(s.name == "cachyos" or s.name.startswith("cachyos-") for s in self.have) and sources.cachyos_fits():
            row, end = _row(_logo("pacman", "cachyos"), "CachyOS", sources.WHAT["cachyos"] +
                            " Works with Arch's kernel too.")

            def turn(v):
                self.cachyos = v
                self._cpu_fits()
                self._changed()
            end.pack_start(_switch(self.cachyos, turn), False, False, 0)
            self.f.body.pack_start(row, False, False, 0)
            self._cpu_row()
        for a in self.added:
            row, end = _row(_logo("pacman", a["repo"]), a["repo"], sources.host(a["server"]),
                            "Its packages aren't signed." if a["unsigned"] else "")
            end.pack_start(_label("New", "src-tag"), False, False, 0)
            end.pack_start(_icon_button("trash-2", "Don't add it", lambda a=a: (self.added.remove(a),
                                                                               self.show("sources"))), False, False, 0)
            self.f.body.pack_start(row, False, False, 0)
        add = _chip("Add a source…", self._add_source)
        add.set_halign(Gtk.Align.START)
        self.f.body.pack_start(add, False, False, 4)
        for s in self.have:
            if s.lock:
                one(s)

    def _cpu_row(self):
        """CachyOS's builds for this processor: a switch of their own (user 12-07) - they replace most of the system."""
        if self.cpu is None:
            return
        row, end = _row(icons.lucide("cpu", 28), "Packages for your processor",
                        _("CachyOS's builds for {cpu}. They replace most of the system's packages.", cpu=self.cpu.name))

        def turn(v):
            self.cpu_want = v
            self._changed()
        self.cpu_switch = _switch(self.cpu_want, turn)
        end.pack_start(self.cpu_switch, False, False, 0)
        row.set_margin_start(28)
        self.f.body.pack_start(row, False, False, 0)
        self._cpu_fits()

    def _cpu_fits(self):
        """Only with CachyOS's own source on."""
        if self.cpu is None:
            return
        ok = self.cachyos or self.want.get("cachyos") is True
        self.cpu_switch.set_sensitive(ok)
        self.cpu_switch.set_tooltip_text("" if ok else "Turn on CachyOS first")
        if not ok:
            self.cpu_switch.set_active(False)

    def _add_source(self):
        a = _ask_source(self.f.d, [s.name for s in self.have] + [x["repo"] for x in self.added] + ["cachyos"])
        if a:
            self.added.append(a)
            self.show("sources")
            GLib.idle_add(lambda: self.f.scroll.get_vadjustment().set_value(1e6) and False)

    # -- servers
    def _servers(self):
        if len(self.lists) > 1:
            for l in self.lists:
                b = _chip(l.name, lambda l=l: (setattr(self, "list", l), self.show("servers")))
                if l is self.list:
                    b.get_style_context().add_class("chip-on")
                self.which.pack_start(b, False, False, 0)
        if self.list is None:
            self.f.body.pack_start(_label("No server list found.", "card-note"), False, False, 0)
            return
        if self.list.fixed:
            self.f.body.pack_start(_label("Manjaro's own tool (pacman-mirrors) looks after these servers. “Find the "
                                          "fastest” runs it.", "card-note", wrap=True), False, False, 0)
            for url, on in self.list.servers:
                if on:
                    self.f.body.pack_start(_label("•  " + sources.host(url), "card-note"), False, False, 0)
            return
        st = self.state[self.list.path]
        line = Gtk.Box(spacing=8)
        self.count = _label("", "card-note")
        line.pack_start(self.count, True, True, 0)
        line.pack_end(_chip("All", lambda: self._tick(None)), False, False, 0)
        line.pack_end(_chip("Only the first 10", lambda: self._tick(10)), False, False, 0)
        self.tools.pack_start(line, False, False, 0)
        new = Gtk.Box(spacing=8)
        self.url = _entry(placeholder=_("Add a server:") + " https://example.org/$repo/os/$arch")
        self.url.connect("activate", lambda *_: self._add_server())
        new.pack_start(self.url, True, True, 0)
        new.pack_end(_chip("Check and add", self._add_server), False, False, 0)
        self.tools.pack_start(new, False, False, 0)
        self.ticks = []
        for r in st["rows"]:
            row = Gtk.Box(spacing=10)
            cb = Gtk.CheckButton(active=r[1])
            name = _label(sources.host(r[0]), "card-value-sm")
            name.set_ellipsize(Pango.EllipsizeMode.END)
            cb.add(name)
            cb.set_tooltip_text(r[0])

            def ticked(b, r=r):
                r[1] = b.get_active()
                self._counted()
            cb.connect("toggled", ticked)
            self.ticks.append(cb)
            row.pack_start(cb, True, True, 0)
            if r[0] in st["own"]:
                row.pack_end(_icon_button("trash-2", "Remove it from the list", lambda r=r: self._drop(r)),
                             False, False, 0)
                row.pack_end(_label("Yours", "src-tag"), False, False, 0)
            self.f.body.pack_start(row, False, False, 0)
        self._counted()

    def _tick(self, n: Optional[int]):
        for i, cb in enumerate(self.ticks):
            cb.set_active(n is None or i < n)

    def _counted(self):
        rows = self.state[self.list.path]["rows"]
        self.count.set_text(f"{sum(1 for r in rows if r[1])} of {len(rows)} in use, tried from the top down")
        self._changed()

    def _drop(self, r):
        st = self.state[self.list.path]
        st["rows"].remove(r)
        st["own"].remove(r[0])
        self.show("servers")

    def _add_server(self):
        url = sources.tidy_url(self.url.get_text())
        st, l = self.state[self.list.path], self.list
        err = "It is in the list already." if any(r[0] == url for r in st["rows"]) else \
            "The address needs $repo in it, as in the example." if "$repo" not in url else \
            _wait(self.f, lambda: sources.try_server(url, l.repo))
        if err:
            self.f.error.set_text(err)
            self.f.error.show()
            self._changed()
            return
        st["rows"].insert(0, [url, True])
        st["own"].insert(0, url)
        self.show("servers")

    # -- what Apply does
    def cachyos_off(self) -> bool:
        return any(s.ours and self.want[s.name] is False for s in self.have)

    def steps(self) -> List[dict]:
        out: List[dict] = []
        for l in self.lists:
            st = self.state[l.path]
            if l.fixed or ([tuple(r) for r in st["rows"]] == l.servers and st["own"] == l.own):
                continue
            out.append({"do": "mirrors", "file": l.path, "name": l.name, "on": [u for u, on in st["rows"] if on],
                        "off": [u for u, on in st["rows"] if not on], "own": st["own"]})
        for s in self.have:
            w = self.want[s.name]
            if w == "gone":
                out.append({"do": "remove", "repo": s.name})
            elif w != s.on and not (s.ours and w is False):
                out.append({"do": "on" if w else "off", "repo": s.name})
        out += list(self.added) + ([{"do": "cachyos"}] if self.cachyos else [])
        if self.cpu and self.cpu_want != self.cpu.on:
            out.append({"do": "cpu-on" if self.cpu_want else "cpu-off"})
        return out

    def check(self) -> str:
        empty = next((s["name"] for s in self.steps() if s["do"] == "mirrors" and not s["on"]), "")
        if empty:
            return f"Keep at least one {empty} server."
        if self.cpu and self.cpu_want != self.cpu.on:
            def count():
                self.cpu_size = sources.cpu_preview(self.cpu_want)
                return "" if self.cpu_size else "It can't be told how many packages would change. Try again later."
            return _wait(self.f, count)
        return ""

    def confirm(self, steps: List[dict]) -> bool:
        from plundergear import exact
        by = {s.name: s for s in self.have}
        tiles = []
        cpu = any(s["do"] == "cpu-on" for s in steps)
        for s in sorted(steps, key=lambda s: not s["do"].startswith("cpu-")):      # the biggest change first
            do, name = s["do"], s.get("repo", "")
            if do == "mirrors":
                tiles.append(plan_dialog.Tile("server", _("{name} servers", name=s["name"]), f"{len(s['on'])} in use."))
            elif do == "add":
                tiles.append(plan_dialog.Tile("package-plus", _("Add {name}", name=name), "Its packages aren't signed."
                                              if s["unsigned"] else "The system's own packages stay first."))
            elif do == "cachyos":
                tiles.append(plan_dialog.Tile("package-plus", "Add CachyOS",
                                              "Its programs show up in Programs." if cpu else
                                              "Arch's packages stay first. The system is updated too."))
            elif do.startswith("cpu-"):
                n, size = self.cpu_size
                tiles.append(plan_dialog.Tile(
                    "cpu", "Packages for your processor" if do == "cpu-on" else "Back to the usual packages",
                    _("{n} packages are replaced, {size} GB to download.", n=n, size=f"{size / 1e9:.1f}") + " " +
                    tr("Restart the computer after it.")))
            elif do == "on":
                tiles.append(plan_dialog.Tile("package", f"Turn on {name}", "Its programs show up in Programs."))
            else:
                n = len(by[name].packages)
                tiles.append(plan_dialog.Tile("circle-minus" if do == "off" else "trash-2",
                                              f"Turn off {name}" if do == "off" else f"Remove {name}",
                                              f"{n} installed from here stay, but may get no more updates." if n else
                                              "Nothing is installed from it."))
        return plan_dialog.ask(self.parent, "Change where packages come from?", "Apply", tiles=tiles,
                               exact=lambda: [("", exact.sources(steps))])


def manage(parent, done: Callable[[List[dict]], None], cachyos_off: Callable[[], None], tab: str = "sources"):
    """done(steps): they go into the job line. cachyos_off(): its own question and job (what came from it goes back
    to Arch's or the AUR's build first). The lists are read in the background, then the window opens."""
    def work():
        have, lists = sources.all_sources(), sources.server_lists()
        GLib.idle_add(lambda: go(have, lists) and False)

    def go(have, lists):
        m = _Manage(parent, have, lists, tab)
        m.f.check = m.check
        while m.f.run():
            steps = m.steps()
            if steps and not m.confirm(steps):
                continue
            off = m.cachyos_off()
            m.f.destroy()
            if steps:
                done(steps)
            if off:
                cachyos_off()
            return
    threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------------ Programs > Sources
NOTES = {"aur": "Made by the community, built on your computer.", "flatpak": "Programs in their own sandbox.",
         "repo:Arch": "Arch's official packages.", "repo:Manjaro": "Manjaro's official packages.",
         "repo:CachyOS": "Ready-made programs and kernels from CachyOS.",
         "repo:EndeavourOS": "EndeavourOS's own tools.", "repo:Chaotic-AUR": "AUR programs, ready-made.",
         "repo:Garuda": "Garuda's own tools."}


def programs(parent, flathub: bool, more: Callable[[], None]) -> bool:
    """True = the choice changed. more(): opens Updates > Mirrors > Manage."""
    gs, hid = sources.groups(flathub), sources.hidden()
    f = Form(parent, "Show programs from", "Programs lists and installs only from these. What you have installed "
             "stays, and is updated as before.", ok="Save")
    on = {g: g not in hid for g in gs}

    def turn(g, v):
        on[g] = v
        f.ok.set_sensitive(any(on.values()))
    for g in gs:
        kind = "pacman" if g.startswith("repo:") else g
        owner = g[5:] if kind == "pacman" else ""
        title = {"aur": "AUR", "flatpak": "Flathub"}.get(g) or \
            ("CachyOS and Arch" if owner == "CachyOS" and sources._cachyos_system() else owner)
        repo = {"Arch": "core", "Manjaro": "core"}.get(owner, owner.lower())
        row, end = _row(_logo(kind, repo), title, NOTES.get(g, "Added by you."))
        end.pack_start(_switch(on[g], lambda v, g=g: turn(g, v)), False, False, 0)
        f.body.pack_start(row, False, False, 0)
    go_on: List[bool] = []
    link = Gtk.Button(label="Add or remove package sources…", halign=Gtk.Align.START)
    link.set_relief(Gtk.ReliefStyle.NONE)
    link.get_style_context().add_class("text-link")
    link.connect("clicked", lambda *_: (go_on.append(True), f.d.response(Gtk.ResponseType.CANCEL)))
    f.body.pack_start(link, False, False, 0)
    ok = f.run()
    f.destroy()
    if go_on:
        more()
    new = {g for g in gs if not on[g]}
    if not ok or new == hid & set(gs):
        return False
    sources.set_hidden(new | (hid - set(gs)))     # a source switched off for now: its choice is kept
    return True
