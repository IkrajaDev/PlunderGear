# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""System -> Reinstall (user 12-01): before a fresh install, everything into one password-locked file on a
stick; after it, that file back. Big, plain steps. The work: plundergear/reinstall.py, the programs + settings
going back: the installer's "reinstall" job (then tweaks, kernels, drives as their own jobs, same password)."""

import os
import threading
from typing import Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from plundergear.attempt import attempt
from plundergear import reinstall as R  # noqa: E402
from plundergear import icons, reflow  # noqa: E402
from plundergear.i18n import tr  # noqa: E402
from plundergear.rigging_page import _button, _card, _label  # noqa: E402

SAVE_STEPS = [("programs", "Programs"), ("settings", "Settings"), ("desktop", "Desktop"), ("extras", "Extras"),
              ("save", "Save")]
# user 12-01 look: the real programs open, the 200 technical packages folded (still ticked)
PROG_GROUPS = [("apps", "Programs", "From the repositories, the AUR (yay comes too) and Flathub (Flatpak too)"),
               ("other", "Tools and other packages", ("Command-line tools, libraries and plugins you installed "
                                                      "(ticked, folded)")),
               ("system", "System parts", "Kernel, drivers, firmware, boot - the new system brings its own")]



def _fit_chooser(d: Gtk.Window):
    """A file chooser opens at most 900 x 620 and never bigger than the screen (it came 1255 x 1001)."""
    try:
        from gi.repository import Gdk
        display = Gdk.Display.get_default()
        mon = display.get_primary_monitor() or display.get_monitor(0)
        wa = mon.get_workarea()
        d.set_default_size(min(900, wa.width - 80), min(620, wa.height - 80))
    except Exception:                                       # noqa: BLE001
        d.set_default_size(900, 620)

def _check(text: str, active: bool, cb) -> Gtk.CheckButton:
    c = Gtk.CheckButton()
    lbl = _label(text, "card-value-sm")
    lbl.set_ellipsize(Pango.EllipsizeMode.END)
    c.add(lbl)
    c.set_active(active)
    c.connect("toggled", lambda b: cb(b.get_active()))
    return c


def build_restore_jobs(man: dict, progs_on: dict, items_on: dict, extra: dict, tweak_plan: list,
                       kernel_plan: list) -> list:
    """The restore's jobs in order: [(label, Job, weight)] - programs + settings, tweaks, kernels (not drives).
    Also used by the VM test (PlunderGearTests/vm_reinstall_cross.py)."""
    from plundergear.cargo_index import Entry, SourceRef
    from plundergear.installer import Job
    progs = [p for p in man.get("programs", []) if progs_on.get(p["name"], True)]
    job = Job("reinstall", Entry(key="reinstall", name="your programs and settings",
                                 icon_name="document-open"), SourceRef("pacman", "reinstall"))
    job.items = {k: [p["name"] for p in progs if p["kind"] == k] for k in ("pacman", "aur", "flatpak")}
    job.parts = [i for i, on in items_on.items() if on]
    job.target = str(R.WORK)
    out = [("Programs and settings", job, 0.8)]
    todo = [t["id"] for t in tweak_plan if t["do"]]
    if extra.get("tweaks") and todo:
        tj = Job("tweaks", Entry(key="tweaks", name="system settings", icon_name="preferences-system"),
                 SourceRef("pacman", "tweaks"))
        tj.changes = {t: True for t in todo}
        out.append(("PlunderGear's tweaks", tj, 0.08))
    for k in [k["to"] for k in kernel_plan if k["to"] and (extra.get("cachyos") if k["cachyos"]
                                                         else extra.get("kernels"))]:
        kj = Job("firstaid", Entry(key=f"firstaid:kernel:install:{k}", name=f"Installing {k}",
                                   icon_name="tools-symbolic"), SourceRef("pacman", "firstaid"))
        kj.target = f"kernel:install:{k}"
        out.append((f"Kernel {k}", kj, 0.06))
    return out


class ReinstallPage:
    def __init__(self, cargo):
        self.cargo = cargo
        self.tab = "reinstall"
        self.mode = ""                         # "" home / "save" / "restore"
        self.step = 0
        self.progs: Optional[List[R.Program]] = None
        self.items: List[R.Item] = []          # settings + desktop + extras
        self.loading = False
        self.saving = None                     # (text, frac) while the file is written
        self.saved = None                      # (path, size) when done
        self.error = ""
        self.place = ""                        # folder the file goes to
        self.lock = True                       # password-lock it (user 12-01: their choice, on at first)
        self.show_system = False
        self.show_other = False
        self.add_query = ""
        # restore
        self.file = ""
        self.opening = None                    # (text, frac) while it is unpacked
        self.found = None                      # backups found (None = not looked yet / looking)
        self._looking = False
        self.manifest: Optional[dict] = None
        self.r_progs: Dict[str, bool] = {}     # name -> picked
        self.r_items: Dict[str, bool] = {}
        self.r_extra: Dict[str, bool] = {}
        self.restoring = False
        self.restored: Optional[dict] = None
        if not hasattr(cargo, "finished_hooks"):
            cargo.finished_hooks = []
        cargo.finished_hooks.append(self._job_done)

        self.widget = Gtk.ScrolledWindow()
        self.widget.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)   # never wider than the screen (user 12-10: big scale)
        self.widget.set_overlay_scrolling(False)
        self.widget.get_style_context().add_class("settings-scroll")
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for side in ("top", "bottom", "start", "end"):
            getattr(outer, f"set_margin_{side}")(28 if side in ("top", "bottom") else 32)
        self.widget.add(outer)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.title_lbl = _label("System", "page-title")
        self.sub_lbl = _label("", "page-sub")
        titles.pack_start(self.title_lbl, False, False, 0)
        titles.pack_start(self.sub_lbl, False, False, 0)
        outer.pack_start(titles, False, False, 0)
        self.tabs_row = Gtk.Box(spacing=8)
        self.tabs_row.set_no_show_all(True)
        outer.pack_start(self.tabs_row, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        outer.pack_start(self.body, False, False, 0)
        self._redraw()
        if os.environ.get("PLUNDERGEAR_REINSTALL"):     # dev aid (screenshots): save:<step> / restore
            want = os.environ["PLUNDERGEAR_REINSTALL"]
            if want.startswith("save"):
                self._start_save()
                self._want_step = int(want.split(":")[1]) if ":" in want else 0
            elif want == "progress":                     # the restore's progress, half-way (fake jobs)
                from types import SimpleNamespace as NS
                main = NS(action="reinstall", state="running", overall=0.52, step_text="Building heroic-games-launcher-bin "
                          "from the AUR (7/20)", phases={"repo": "done", "repo:note": "212 programs", "aur": "run",
                                                       "aur:note": "7 of 20: heroic-games-launcher-bin",
                                                       "flatpak": "wait", "files": "wait"})
                self.restore_job = main
                self.restore_jobs = [("Programs and settings", main, 0.8),
                                     ("PlunderGear's tweaks", NS(action="tweaks", state="waiting"), 0.08),
                                     ("Kernel linux-zen", NS(action="firstaid", state="waiting"), 0.06)]
                self.manifest = {"made": "2026-12-01 20:11", "computer": "ikraja", "system": "EndeavourOS"}
                self.mode, self.step, self.restoring = "restore", 2, True
                self._redraw()
            else:
                self._go("restore")

    # ------------------------------------------------------------ plumbing
    def show_tab(self, key: str):
        self.tab = key
        self._redraw()

    _section_show_tab = show_tab

    def _redraw(self):
        for c in self.body.get_children():
            self.body.remove(c)
        if self.mode == "save":
            self._build_save()
        elif self.mode == "restore":
            self._build_restore()
        else:
            self._build_home()
        self.body.show_all()

    def _go(self, mode: str, step: int = 0):
        self.mode, self.step, self.error = mode, step, ""
        if step == 0 and not self._looking:     # a stick plugged in since: looked for again
            self.found = None
        self.widget.get_vadjustment().set_value(0)
        self._redraw()

    # ------------------------------------------------------------ the first screen
    def _build_home(self):
        hero = _card("hero", spacing=10)
        hero.pack_start(_label("Moving to a fresh system?", "hero-title"), False, False, 0)
        hero.pack_start(_label(("Your programs, their settings and your desktop go into one file (with a password "
                                "if you like). After the reinstall, everything comes back."),
                               "card-note", wrap=True), False, False, 0)
        how = reflow.Cols(3, spacing=12, only=(3, 1))              # under each other on a narrow window
        how.set_margin_top(8)
        for n, title, text in (("1", "Save it here", "Pick what goes, put it on a stick"),
                               ("2", "Reinstall", "Reinstall the system - unplug the stick first, so it isn't wiped"),
                               ("3", "Bring it back", "Install PlunderGear, plug the stick in, restore")):
            b = Gtk.Box(spacing=12)
            num = _label(n, "rs-num", xalign=0.5)
            num.set_valign(Gtk.Align.START)
            num.set_size_request(30, 30)
            b.pack_start(num, False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(title, "card-value-sm"), False, False, 0)
            t.pack_start(_label(text, "card-note", wrap=True), False, False, 0)
            b.pack_start(t, True, True, 0)
            how.add_cell(b)
        hero.pack_start(how, False, False, 0)
        self.body.pack_start(hero, False, False, 0)

        found = self._found()
        on_stick = [f for f in found if str(f).startswith("/run/media/")]
        if on_stick:
            f = on_stick[0]
            c = _card("hero", vertical=False, spacing=14)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            t.pack_start(_label("Found a backup on your stick", "card-value-sm"), False, False, 0)
            t.pack_start(_label(f"{f.name}  ·  {R.human(f.stat().st_size)}", "card-note", wrap=True), False, False, 0)
            c.pack_start(t, True, True, 0)
            c.pack_end(_button("Restore it", "accent", cb=lambda f=f: self._pick_file(str(f))), False, False, 0)
            self.body.pack_start(c, False, False, 0)

        row = reflow.Cols(2, spacing=16)
        for icon, title, text, cb in (
                ("document-save", "Save before reinstalling", "Programs, settings, desktop - into one file",
                 lambda: self._start_save()),
                ("document-open", "Restore after reinstalling", "The file from your stick - everything back",
                 lambda: self._go("restore"))):
            b = Gtk.Button()
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.get_style_context().add_class("po-choice")
            b.get_style_context().add_class("rs-choice")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.DIALOG)
            img.set_pixel_size(64)
            inner.pack_start(img, False, False, 6)
            inner.pack_start(_label(title, "po-choice-title", xalign=0.5, wrap=True), False, False, 0)
            inner.pack_start(_label(text, "po-choice-text", xalign=0.5, wrap=True), False, False, 0)
            for w in inner.get_children()[1:]:
                w.set_justify(Gtk.Justification.CENTER)
            b.add(inner)
            b.connect("clicked", lambda _b, cb=cb: cb())
            row.add_cell(b)
        self.body.pack_start(row, False, False, 0)

    # ------------------------------------------------------------ backups found
    def _found(self) -> list:
        """The backups found so far ([] while still looking). Looking goes in the background: a slow stick or a
        network folder in the home folder held the whole window at start (pre-release review 12-06)."""
        if self.found is None and not self._looking:
            self._looking = True

            def work():
                try:
                    found = R.find_backups()
                except Exception:                  # noqa: BLE001 - nothing found, never a crash
                    found = []
                GLib.idle_add(self._found_done, found)
            threading.Thread(target=work, daemon=True).start()
        return self.found or []

    def _found_done(self, found):
        self._looking = False
        self.found = found
        if self.mode == "" or (self.mode == "restore" and self.step == 0):
            self._redraw()
        return False

    def _look_again(self):
        if not self._looking:
            self.found = None
        self._redraw()

    # ------------------------------------------------------------ saving
    def _start_save(self):
        self.saved, self.saving = None, None
        self._go("save", 0)
        if self.progs is None and not self.loading:
            self.loading = True

            def work():
                progs = attempt([], R.programs)
                items = attempt([], R.setting_items) + attempt([], R.desktop_items) + attempt([], R.extra_items)
                GLib.idle_add(self._loaded, progs, items)
            threading.Thread(target=work, daemon=True).start()

    def _loaded(self, progs, items):
        self.loading = False
        ix = getattr(self.cargo, "index", None)
        for p in progs:
            e = None
            if ix is not None:
                e = ix.by_flatpak.get(p.name) if p.kind == "flatpak" else ix.by_pkg.get(p.name)
            if e is not None:
                p.title = e.name
            p.entry = e
        self.progs, self.items = progs, items
        if getattr(self, "_want_step", 0):
            self.step, self._want_step = self._want_step, 0
        if self.mode == "save":
            self._redraw()
        if os.environ.get("PLUNDERGEAR_RS_BOTTOM"):      # dev aid (screenshots): scrolled to the end
            GLib.timeout_add(800, lambda: (self.widget.get_vadjustment().set_value(
                self.widget.get_vadjustment().get_upper()), False)[1])
        return False

    def _steps_bar(self) -> Gtk.Widget:
        bar = Gtk.Box(spacing=8)
        for i, (_k, title) in enumerate(SAVE_STEPS):
            css = "chip rs-step" + (" chip-on" if i == self.step else " rs-step-done" if i < self.step else "")
            b = _button(f"{i + 1}  {title}", css, cb=(lambda i=i: self._to_step(i)) if i < self.step and
                        not self.saving else None)
            bar.pack_start(b, False, False, 0)
            if i < len(SAVE_STEPS) - 1:
                bar.pack_start(_label("›", "rig-key-plus"), False, False, 0)
        return bar

    def _to_step(self, i: int):
        self.step = i
        self.error = ""
        self.widget.get_vadjustment().set_value(0)
        self._redraw()

    def _summary(self) -> str:
        if self.progs is None:
            return ""
        n = sum(1 for p in self.progs if p.picked)
        sets = [i for i in self.items if i.picked and i.group not in ("desktop", "extras")]
        size = sum(i.size for i in self.items if i.picked)
        return f"{n} programs  ·  {len(sets)} settings  ·  about {R.human(size)} before packing"

    def _build_save(self):
        head = Gtk.Box(spacing=12)
        head.pack_start(icons.back_button("Back to the start", lambda: self._go("")), False, False, 0)
        self.body.pack_start(head, False, False, 0)
        self.body.pack_start(self._steps_bar(), False, False, 0)
        if self.progs is None:
            c = _card(spacing=10)
            sp = Gtk.Spinner()
            sp.start()
            row = Gtk.Box(spacing=12)
            row.pack_start(sp, False, False, 0)
            row.pack_start(_label("Looking at your programs and settings…", "card-value-sm"), False, False, 0)
            c.pack_start(row, False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        key = SAVE_STEPS[self.step][0]
        getattr(self, "_save_" + key)()
        if self.saving or self.saved:
            return
        foot = Gtk.Box(spacing=12)
        foot.pack_start(_label(self._summary(), "card-note"), True, True, 0)
        if self.step > 0:
            foot.pack_start(icons.back_button("Back", lambda: self._to_step(self.step - 1)), False, False, 0)
        if self.step < len(SAVE_STEPS) - 1:
            foot.pack_start(_button("Next  ›", "accent", cb=lambda: self._to_step(self.step + 1)), False, False, 0)
        self.body.pack_start(foot, False, False, 0)

    # -- step 1
    def _save_programs(self):
        c = _card(spacing=12)
        c.pack_start(_label("Which programs come along?", "hero-title"), False, False, 0)
        c.pack_start(_label("Everything you installed is ticked. Untick what you don't want, or add something.", "card-note", wrap=True), False, False, 0)
        add = Gtk.Box(spacing=10)
        entry = Gtk.SearchEntry()
        entry.set_placeholder_text("Add a program: type its name (e.g. obs, steam, discord)")
        entry.set_text(self.add_query)
        entry.get_style_context().add_class("cargo-search")
        add.pack_start(entry, True, True, 0)
        c.pack_start(add, False, False, 0)
        hits = Gtk.FlowBox()
        hits.set_selection_mode(Gtk.SelectionMode.NONE)
        hits.set_max_children_per_line(4)
        c.pack_start(hits, False, False, 0)

        def search(*_a):
            self.add_query = entry.get_text()
            for ch in hits.get_children():
                hits.remove(ch)
            ix = getattr(self.cargo, "index", None)
            if ix is None or len(self.add_query.strip()) < 2:
                return
            have = {p.name for p in self.progs}
            for e in ix.search(self.add_query, limit=8)[:8]:
                src = next((s for s in e.sources if s.kind in ("pacman", "aur", "flatpak")), None)
                if src is None or src.name in have:
                    continue
                b = _button(f"+  {e.name}", "chip", cb=lambda e=e, s=src: self._add_prog(e, s))
                b.set_tooltip_text(f"{e.summary}\n{src.kind}: {src.name}" if e.summary else f"{src.kind}: {src.name}")
                hits.add(b)
            hits.show_all()
        entry.connect("search-changed", search)
        if self.add_query:
            GLib.idle_add(lambda: (search(), False)[1])
        self.body.pack_start(c, False, False, 0)

        self._match_entries()
        for gkey, gtitle, gnote in PROG_GROUPS:
            ps = [p for p in self.progs if self._group_of(p) == gkey]
            if not ps:
                continue
            folded = (gkey == "system" and not self.show_system) or (gkey == "other" and not self.show_other)
            g = _card(spacing=10)
            top = Gtk.Box(spacing=10)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            n_on = sum(1 for p in ps if p.picked)
            drawer = gkey in ("other", "system")
            arrow_txt = ("▸  " if folded else "▾  ") if drawer else ""
            trow = Gtk.Box(spacing=10)
            trow.pack_start(_label(f"{arrow_txt}{gtitle}  ·  {n_on} of {len(ps)}", "card-value-sm"), False, False, 0)
            if gkey == "system":                        # user 12-01: better left to the new system
                tag = _label("NOT RECOMMENDED", "news-tag")
                tag.set_valign(Gtk.Align.CENTER)
                tag.set_tooltip_text(("The new system installs its own kernel, drivers and firmware - old ones "
                                      "could clash"))
                trow.pack_start(tag, False, False, 0)
            t.pack_start(trow, False, False, 0)
            t.pack_start(_label(gnote, "card-note", wrap=True), False, False, 0)
            if drawer:                                  # the whole head opens / closes it
                hb = Gtk.Button()
                hb.set_relief(Gtk.ReliefStyle.NONE)
                hb.get_style_context().add_class("rs-drawer")
                hb.add(t)
                hb.connect("clicked", lambda _b, k=gkey: self._unfold(k))
                top.pack_start(hb, True, True, 0)
            else:
                top.pack_start(t, True, True, 0)
            if gkey in ("other", "system"):           # user 12-01: these two open and close like a drawer
                arrow = _button(("Show them" if folded else "Hide them"), "chip",
                                cb=lambda k=gkey: self._unfold(k))
                top.pack_end(arrow, False, False, 0)
            if not folded:
                top.pack_end(_button("None", "chip", cb=lambda ps=ps: self._pick_all(ps, False)), False, False, 0)
                top.pack_end(_button("All", "chip", cb=lambda ps=ps: self._pick_all(ps, True)), False, False, 0)
            g.pack_start(top, False, False, 0)
            if folded:
                self.body.pack_start(g, False, False, 0)
                continue
            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_homogeneous(True)
            flow.set_max_children_per_line(4)
            flow.set_min_children_per_line(3)
            flow.set_column_spacing(8)
            flow.set_row_spacing(8)
            for p in sorted(ps, key=lambda x: (x.title or x.name).lower()):
                flow.add(self._prog_tile(p))
            g.pack_start(flow, False, False, 0)
            self.body.pack_start(g, False, False, 0)

    def _prog_tile(self, p: R.Program) -> Gtk.Widget:
        b = Gtk.ToggleButton()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("rs-prog")
        b.set_active(p.picked)
        row = Gtk.Box(spacing=10)
        e = getattr(p, "entry", None)
        if e is not None:
            from plundergear.cargo_page import entry_icon
            img = entry_icon(e, 28)
        else:
            img = Gtk.Image.new_from_icon_name("package-x-generic-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
            img.set_pixel_size(22)
            img.set_size_request(28, 28)
        row.pack_start(img, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        name = _label(p.title or p.name, "card-value-sm")
        name.set_ellipsize(Pango.EllipsizeMode.END)
        t.pack_start(name, False, False, 0)
        if p.title and p.title != p.name:
            sub = _label(p.name, "card-note")
            sub.set_ellipsize(Pango.EllipsizeMode.END)
            t.pack_start(sub, False, False, 0)
        row.pack_start(t, True, True, 0)
        tick = _label("✓" if p.picked else "", "rs-tick")
        row.pack_end(tick, False, False, 0)
        b.add(row)
        b.set_tooltip_text(f"{p.kind}: {p.name}")

        def flip(btn):
            p.picked = btn.get_active()
            tick.set_text("✓" if p.picked else "")
        b.connect("toggled", flip)
        return b

    def _unfold(self, key):
        if key == "system":
            self.show_system = not self.show_system
        else:
            self.show_other = not self.show_other
        self._redraw()

    def _match_entries(self):
        """Cargo's names and pictures - also when its lists were read after the scan."""
        ix = getattr(self.cargo, "index", None)
        if ix is None:
            return
        for p in self.progs:
            if getattr(p, "entry", None) is None:
                p.entry = ix.by_flatpak.get(p.name) if p.kind == "flatpak" else ix.by_pkg.get(p.name)
                if p.entry is not None and not p.title:
                    p.title = p.entry.name

    @staticmethod
    def _group_of(p) -> str:
        if p.system:
            return "system"
        e = getattr(p, "entry", None)
        return "apps" if p.kind == "flatpak" or (e is not None and getattr(e, "is_app", False)) else "other"

    def _pick_all(self, ps, on):
        for p in ps:
            p.picked = on
        self._redraw()

    def _add_prog(self, e, src):
        p = R.Program(src.name, src.kind if src.kind in ("aur", "flatpak") else "pacman", False, e.name, True)
        p.entry = e
        self.progs.append(p)
        self.add_query = ""
        self._redraw()

    # -- step 2 / 3 / 4: ticks
    def _item_row(self, it: R.Item) -> Gtk.Widget:
        row = Gtk.Box(spacing=12)
        row.get_style_context().add_class("rs-row")
        c = Gtk.CheckButton()
        c.set_active(it.picked)
        c.set_valign(Gtk.Align.CENTER)
        row.pack_start(c, False, False, 0)
        if it.icon:
            img = Gtk.Image.new_from_icon_name(it.icon, Gtk.IconSize.LARGE_TOOLBAR)
            img.set_pixel_size(26)
            row.pack_start(img, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(_label(it.title, "card-value-sm"), False, False, 0)
        note = it.note
        if it.warn:
            note = (note + "  ·  " if note else "") + it.warn
        if note:
            n = _label(note, "card-note" + (" rs-warn" if it.warn else ""), wrap=True)
            t.pack_start(n, False, False, 0)
        row.pack_start(t, True, True, 0)
        if it.size:
            row.pack_end(_label(R.human(it.size), "rs-size"), False, False, 0)
        c.connect("toggled", lambda b: setattr(it, "picked", b.get_active()))
        return row

    def _save_settings(self):
        c = _card(spacing=6)
        c.pack_start(_label("Which settings come along?", "hero-title"), False, False, 0)
        c.pack_start(_label("Each program starts as you left it. Caches and downloads are left out.", "card-note", wrap=True), False, False, 0)
        self.body.pack_start(c, False, False, 0)
        for gkey, gtitle, gnote in R.SETTING_GROUPS:
            its = [i for i in self.items if i.group == gkey]
            if not its:
                continue
            g = _card("rs-ours" if gkey == "ours" else "", spacing=8)
            g.pack_start(_label(gtitle, "card-value-sm"), False, False, 0)
            g.pack_start(_label(gnote, "card-note", wrap=True), False, False, 2)
            for it in sorted(its, key=lambda x: (x.group != "ours", x.title.lower())):
                g.pack_start(self._item_row(it), False, False, 0)
            self.body.pack_start(g, False, False, 0)

    def _save_desktop(self):
        from plundergear import tray as tray_mod
        c = _card(spacing=8)
        top = Gtk.Box(spacing=10)
        top.pack_start(_label("Your desktop's look", "hero-title"), False, False, 0)
        tag = _label("KDE ONLY", "news-tag")
        tag.set_valign(Gtk.Align.CENTER)
        top.pack_start(tag, False, False, 0)
        c.pack_start(top, False, False, 0)
        c.pack_start(_label(("Panel, theme, wallpaper and shortcuts as they are now. Not the monitor layout - the "
                             "new computer may have other screens."), "card-note", wrap=True),
                     False, False, 0)
        kde = tray_mod.on_kde()
        for it in [i for i in self.items if i.group == "desktop"]:
            if not kde:
                it.picked = False
            r = self._item_row(it)
            r.set_sensitive(kde)
            c.pack_start(r, False, False, 0)
        self.body.pack_start(c, False, False, 0)

    def _save_extras(self):
        c = _card(spacing=8)
        c.pack_start(_label("A few more things", "hero-title"), False, False, 0)
        c.pack_start(_label("Not files - PlunderGear does these again on the new system.", "card-note", wrap=True),
                     False, False, 0)
        ext = [i for i in self.items if i.group == "extras"]
        texts = {"drives": "Mounted at the same place again, if the new computer has that drive",
                 "tweaks": "Switched on again", "kernels": "Installed again"}
        for it in ext:
            it.note = (it.note + "  ·  " if it.note else "") + texts.get(it.id, "")
            c.pack_start(self._item_row(it), False, False, 0)
            it.note = it.note.rsplit("  ·  ", 1)[0] if "  ·  " in it.note else ""
        if not ext:
            c.pack_start(_label("Nothing extra here.", "card-note"), False, False, 0)
        self.body.pack_start(c, False, False, 0)

    # -- step 5
    def _save_save(self):
        if self.saved:
            path, size = self.saved
            c = _card("hero", spacing=10)
            c.pack_start(_label("Your backup is ready", "hero-title"), False, False, 0)
            c.pack_start(_label(f"{path}\n{R.human(size)} - written, read back and checked.", "card-note", wrap=True),
                         False, False, 0)
            for n, t in (("1", "Keep the stick safe - and out of the computer while you reinstall."),
                         ("2", "On the new system: install PlunderGear."),
                         ("3", ("Plug the stick in: System → Backup → Restore after reinstalling. It asks this "
                                "password."))):
                r = Gtk.Box(spacing=12)
                num = _label(n, "rs-num", xalign=0.5)
                num.set_size_request(30, 30)
                num.set_valign(Gtk.Align.START)
                r.pack_start(num, False, False, 0)
                r.pack_start(_label(t, "card-value-sm", wrap=True), True, True, 0)
                c.pack_start(r, False, False, 2)
            row = Gtk.Box(spacing=10)
            row.pack_start(_button("Show the file", "chip", cb=lambda: self._show_file(path)), False, False, 0)
            row.pack_start(_button("Done", "accent", cb=lambda: self._go("")), False, False, 0)
            c.pack_start(row, False, False, 6)
            self.body.pack_start(c, False, False, 0)
            return
        if self.saving:
            text, frac = self.saving
            c = _card(spacing=10)
            c.pack_start(_label("Packing and locking…", "hero-title"), False, False, 0)
            c.pack_start(_label(text, "card-note"), False, False, 0)
            bar = Gtk.ProgressBar()
            bar.set_fraction(frac)
            c.pack_start(bar, False, False, 4)
            c.pack_start(_label("Don't pull the stick out until it says it is ready.", "card-note"), False, False, 0)
            self.body.pack_start(c, False, False, 0)
            return
        c = _card(spacing=10)
        lock = Gtk.CheckButton()
        lock.add(_label("Lock it with a password", "hero-title"))
        lock.set_active(self.lock)
        lock.connect("toggled", lambda b: (setattr(self, "lock", b.get_active()), self._redraw()))
        c.pack_start(lock, False, False, 0)
        pw1, pw2 = Gtk.Entry(), Gtk.Entry()
        if self.lock:
            c.pack_start(_label(("Any password - you need it to restore. Without it nobody can open the file, not "
                                 "even PlunderGear."), "card-note", wrap=True), False, False, 0)
            for e, ph in ((pw1, "Password"), (pw2, "The same again")):
                e.set_visibility(False)
                e.set_placeholder_text(ph)
                e.get_style_context().add_class("holds-entry")
                e.set_width_chars(32)
                c.pack_start(e, False, False, 0)
            show = Gtk.CheckButton(label="Show the password")
            show.connect("toggled", lambda b: (pw1.set_visibility(b.get_active()),
                                               pw2.set_visibility(b.get_active())))
            c.pack_start(show, False, False, 0)
        else:
            c.pack_start(_label("Without a password, anyone with the stick can open the file.", "card-note",
                                wrap=True), False, False, 0)
            secret = [i.title for i in self.items if i.picked and i.group in ("keys", "browsers")]
            if secret:
                c.pack_start(_label(f"It holds secrets: {', '.join(secret)} (saved passwords, keys). A password is "
                                    "a good idea.", "card-value-sm rs-warn", wrap=True), False, False, 0)
        self.body.pack_start(c, False, False, 0)

        w = _card(spacing=8)
        w.pack_start(_label("Where does it go?", "hero-title"), False, False, 0)
        sticks = R.removable_places()
        if not self.place:
            self.place = sticks[0][0] if sticks else str(R.HOME)
        first = None
        choices = [(p, f"{n}  ·  stick / drive", True) for p, n in sticks]
        if self.place not in [p for p, *_ in choices]:
            choices.append((self.place, self.place, self.place.startswith("/run/media/")))
        for path, text, removable in choices:
            r = Gtk.RadioButton.new_from_widget(first)
            first = first or r
            r.add(_label(text, "card-value-sm"))
            r.set_active(path == self.place)
            r.connect("toggled", lambda b, p=path: b.get_active() and setattr(self, "place", p))
            w.pack_start(r, False, False, 0)
        if not sticks:
            w.pack_start(_label(("No stick found - plug one in and press Look again, or pick a folder. Not the disk "
                                 "you will wipe!"), "card-note rs-warn", wrap=True), False, False, 0)
        row = Gtk.Box(spacing=10)
        row.pack_start(_button("Look again", "chip", cb=lambda: (setattr(self, "place", ""), self._redraw())),
                       False, False, 0)
        row.pack_start(_button("Another folder…", "chip", cb=self._pick_folder), False, False, 0)
        w.pack_start(row, False, False, 4)
        self.body.pack_start(w, False, False, 0)
        if self.error:
            self.body.pack_start(_label(self.error, "card-value-sm rs-warn", wrap=True), False, False, 0)
        go = _button("Save the backup", "accent", cb=lambda: self._do_save(pw1.get_text(), pw2.get_text()))
        go.set_halign(Gtk.Align.START)
        self.body.pack_start(go, False, False, 0)

    def _pick_folder(self):
        d = Gtk.FileChooserDialog(title="Where should the backup go?", transient_for=self.widget.get_toplevel(),
                                  action=Gtk.FileChooserAction.SELECT_FOLDER)
        _fit_chooser(d)                       # user 12-06: no taller than the screen
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Pick this folder", Gtk.ResponseType.OK)
        if d.run() == Gtk.ResponseType.OK:
            self.place = d.get_filename()
        d.destroy()
        self._redraw()

    def _do_save(self, pw1: str, pw2: str):
        if self.saving:                    # a second click (Enter + button): one backup at a time
            return
        if not self.lock:
            pw1 = pw2 = ""
        if self.lock and not pw1:
            self.error = "Type a password - or untick Lock it with a password."
        elif pw1 != pw2:
            self.error = "The two passwords are not the same."
        elif not os.access(self.place, os.W_OK):
            self.error = "That place can't be written to - pick another one."
        else:
            self.error = ""
        if self.error:
            self._redraw()
            return
        path = os.path.join(self.place, R.default_name())
        self.saving = ("Getting ready", 0.0)
        self._redraw()
        progs = [p for p in self.progs if p.picked]
        items = list(self.items)

        def say(text, frac):
            GLib.idle_add(self._save_progress, text, frac)

        def work():
            try:
                R.pack(path, pw1, progs, items, say)
                GLib.idle_add(self._save_done, path, "")
            except Exception as e:                     # shown, never a crash
                GLib.idle_add(self._save_done, path, str(e) or "The backup could not be written.")
        threading.Thread(target=work, daemon=True).start()

    def _save_progress(self, text, frac):
        self.saving = (text, frac)
        if self.mode == "save" and self.step == len(SAVE_STEPS) - 1:
            self._redraw()
        return False

    def _save_done(self, path, err):
        self.saving = None
        if err:
            self.error = err
        else:
            self.saved = (path, os.path.getsize(path))
        self._redraw()
        return False

    def _show_file(self, path):
        import subprocess
        subprocess.Popen(["dbus-send", "--session", "--dest=org.freedesktop.FileManager1", "--type=method_call",
                          "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
                          f"array:string:file://{path}", "string:"], start_new_session=True)

    # ------------------------------------------------------------ restoring
    def _pick_file(self, path: str):
        self.file, self.manifest, self.restored, self.error = path, None, None, ""
        self._go("restore", 1)
        if not R.is_locked(path):                  # saved without a password: straight in
            self._open("", plain=True)

    def _build_restore(self):
        head = Gtk.Box(spacing=12)
        if not self.restoring:
            head.pack_start(icons.back_button("Back to the start", lambda: self._go("")), False, False, 0)
        self.body.pack_start(head, False, False, 0)
        bar = Gtk.Box(spacing=8)
        for i, title in enumerate(("Pick the file", "Password", "What comes back")):
            css = "chip rs-step" + (" chip-on" if i == self.step else " rs-step-done" if i < self.step else "")
            bar.pack_start(_button(f"{i + 1}  {title}", css), False, False, 0)
            if i < 2:
                bar.pack_start(_label("›", "rig-key-plus"), False, False, 0)
        self.body.pack_start(bar, False, False, 0)
        [self._restore_file, self._restore_password, self._restore_what][self.step]()

    def _restore_file(self):
        c = _card(spacing=10)
        c.pack_start(_label("Which backup?", "hero-title"), False, False, 0)
        found = self._found()
        if self.found is None:
            c.pack_start(_label("Looking on your sticks, in Downloads and your home folder…", "card-note"),
                         False, False, 0)
        elif found:
            c.pack_start(_label("Found these (plugged-in sticks, Downloads, your home folder):", "card-note"),
                         False, False, 0)
            for f in found[:8]:
                r = Gtk.Box(spacing=12)
                r.get_style_context().add_class("rs-row")
                img = Gtk.Image.new_from_icon_name("drive-removable-media" if str(f).startswith("/run/media/")
                                                   else "document-save", Gtk.IconSize.LARGE_TOOLBAR)
                img.set_pixel_size(28)
                r.pack_start(img, False, False, 0)
                t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                t.pack_start(_label(f.name, "card-value-sm"), False, False, 0)
                t.pack_start(_label(f"{f.parent}  ·  {R.human(f.stat().st_size)}", "card-note"), False, False, 0)
                r.pack_start(t, True, True, 0)
                r.pack_end(_button("This one", "accent", cb=lambda f=f: self._pick_file(str(f))), False, False, 0)
                c.pack_start(r, False, False, 0)
        else:
            c.pack_start(_label("No backup found yet - plug in the stick and press Look again, or pick the file.",
                                "card-note", wrap=True), False, False, 0)
        row = Gtk.Box(spacing=10)
        row.pack_start(_button("Look again", "chip", cb=self._look_again), False, False, 0)
        row.pack_start(_button("Pick the file…", "chip", cb=self._choose_file), False, False, 0)
        c.pack_start(row, False, False, 4)
        self.body.pack_start(c, False, False, 0)

    def _choose_file(self):
        d = Gtk.FileChooserDialog(title="Pick your PlunderGear backup", transient_for=self.widget.get_toplevel(),
                                  action=Gtk.FileChooserAction.OPEN)
        _fit_chooser(d)                       # user 12-06: no taller than the screen
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name("PlunderGear backup")
        flt.add_pattern("*" + R.EXT)
        d.add_filter(flt)
        ok = d.run() == Gtk.ResponseType.OK
        path = d.get_filename()
        d.destroy()
        if ok and path:
            self._pick_file(path)

    def _restore_password(self):
        c = _card(spacing=10)
        c.pack_start(_label("Opening the backup" if not R.is_locked(self.file) else "Type the backup's password",
                            "hero-title"), False, False, 0)
        c.pack_start(_label(os.path.basename(self.file), "card-note"), False, False, 0)
        if self.opening:
            text, frac = self.opening
            c.pack_start(_label(text, "card-value-sm"), False, False, 0)
            bar = Gtk.ProgressBar()
            bar.set_fraction(frac)
            c.pack_start(bar, False, False, 4)
            self.body.pack_start(c, False, False, 0)
            return
        pw = Gtk.Entry()
        pw.set_visibility(False)
        pw.set_placeholder_text("Password")
        pw.get_style_context().add_class("holds-entry")
        pw.set_width_chars(32)
        c.pack_start(pw, False, False, 0)
        show = Gtk.CheckButton(label="Show the password")
        show.connect("toggled", lambda b: pw.set_visibility(b.get_active()))
        c.pack_start(show, False, False, 0)
        if self.error:
            c.pack_start(_label(self.error, "card-value-sm rs-warn", wrap=True), False, False, 0)
        go = _button("Open it", "accent", cb=lambda: self._open(pw.get_text()))
        go.set_halign(Gtk.Align.START)
        pw.connect("activate", lambda *_: self._open(pw.get_text()))
        c.pack_start(go, False, False, 4)
        self.body.pack_start(c, False, False, 0)
        GLib.idle_add(lambda: (pw.grab_focus(), False)[1])

    def _open(self, password: str, plain: bool = False):
        if not password and not plain:
            return
        if self.opening:                   # already opening: a second unpack would empty its work folder
            return
        self.opening, self.error = ("Opening the backup", 0.02), ""
        self._redraw()

        def say(t, f):
            GLib.idle_add(self._open_progress, t, f)

        def work():
            try:
                R.unpack(self.file, password, say)
                man = R.manifest_of()
                GLib.idle_add(self._opened, man, "")
            except R.WrongPassword:
                GLib.idle_add(self._opened, None, "That is not the password of this backup - try again.")
            except Exception as e:
                GLib.idle_add(self._opened, None, str(e) or "The backup could not be opened.")
        threading.Thread(target=work, daemon=True).start()

    def _open_progress(self, t, f):
        self.opening = (t, f)
        if self.mode == "restore" and self.step == 1:
            self._redraw()
        return False

    def _opened(self, man, err):
        self.opening = None
        if err:
            self.error = err
            self._redraw()
            return False
        self.manifest = man
        self.r_progs = {p["name"]: True for p in man.get("programs", [])}
        from plundergear import tray as tray_mod
        kde = tray_mod.on_kde()
        self.r_items = {i["id"]: (kde or i["group"] != "desktop") for i in man.get("items", [])}
        found = R.drives_found(man.get("drives", []))
        self.r_drives = found
        # what the saved tweaks / kernels become on THIS system (user 12-02: from any Arch distro to any)
        self.r_tweaks = R.tweak_plan(man.get("tweaks", []))
        self.r_kernels = R.kernel_plan(man.get("kernels", []))
        self.r_extra = {"tweaks": any(t["do"] for t in self.r_tweaks),
                        "kernels": any(k["to"] and not k["cachyos"] for k in self.r_kernels),
                        "cachyos": False, "drives": bool(found)}
        self.step = 2
        self._redraw()
        return False

    def _restore_what(self):
        man = self.manifest or {}
        if self.restored is not None:
            self._restore_result()
            return
        top = _card("hero", spacing=6)
        top.pack_start(_label("What comes back", "hero-title"), False, False, 0)
        top.pack_start(_label(f"Saved {man.get('made', '')} on {man.get('computer', '')}"
                              f"{'  ·  ' + man['system'] if man.get('system') else ''}", "card-note", wrap=True),
                       False, False, 0)
        if not self.restoring:              # user 12-01: no scrolling to the end for it - here too
            go_top = _button("Bring it all back", "accent", cb=self._do_restore)
            go_top.get_style_context().add_class("rs-big")
            go_top.set_halign(Gtk.Align.START)
            top.pack_start(go_top, False, False, 8)
            top.pack_start(_label("Untick below what you don't want back.", "card-note"), False, False, 0)
        self.body.pack_start(top, False, False, 0)
        if self.restoring:
            self._prog_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.body.pack_start(self._prog_box, False, False, 0)
            self._fill_progress()
            return
        progs = man.get("programs", [])
        if progs:
            c = _card(spacing=8)
            n = sum(1 for v in self.r_progs.values() if v)
            c.pack_start(_label(f"Programs  ·  {n} of {len(progs)}", "card-value-sm"), False, False, 0)
            kinds = {k: sum(1 for p in progs if p["kind"] == k) for k in ("pacman", "aur", "flatpak")}
            c.pack_start(_label(f"{kinds['pacman']} from the repositories  ·  {kinds['aur']} from the AUR  ·  "
                                f"{kinds['flatpak']} Flatpak apps", "card-note"), False, False, 0)
            src = man.get("system", "")
            if src and R.DISTRO_NAME.get(R.distro(), "") not in src:
                c.pack_start(_label(f"Saved on {src}: programs come from {R.DISTRO_NAME.get(R.distro())}'s "
                                    "repositories first, then the AUR. The old system's own tools stay behind.", "card-note", wrap=True), False, False, 0)
            if R.distro() == "manjaro" and kinds["aur"]:
                c.pack_start(_label(("Manjaro is a few weeks behind Arch, so some AUR programs may not build yet - "
                                     "they are listed at the end."), "card-note",
                                    wrap=True), False, False, 0)
            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_homogeneous(True)
            flow.set_max_children_per_line(4)
            flow.set_min_children_per_line(2)
            for p in sorted(progs, key=lambda x: (x.get("title") or x["name"]).lower()):
                ch = _check(p.get("title") or p["name"], self.r_progs.get(p["name"], True),
                            lambda on, n=p["name"]: self.r_progs.__setitem__(n, on))
                ch.set_tooltip_text(f"{p['kind']}: {p['name']}")
                flow.add(ch)
            c.pack_start(flow, False, False, 0)
            self.body.pack_start(c, False, False, 0)
        groups = [(k, t) for k, t, _n in R.SETTING_GROUPS] + [("desktop", "Desktop look (KDE)")]
        from plundergear import tray as tray_mod
        kde = tray_mod.on_kde()
        for gkey, gtitle in groups:
            its = [i for i in man.get("items", []) if i["group"] == gkey]
            if not its:
                continue
            c = _card(spacing=6)
            c.pack_start(_label(gtitle, "card-value-sm"), False, False, 0)
            for it in its:
                ch = _check(f"{it['title']}   ({R.human(it.get('size', 0))})", self.r_items.get(it["id"], True),
                            lambda on, i=it["id"]: self.r_items.__setitem__(i, on))
                if gkey == "desktop" and not kde:
                    ch.set_sensitive(False)
                    ch.set_tooltip_text("Only on KDE Plasma")
                c.pack_start(ch, False, False, 0)
            self.body.pack_start(c, False, False, 0)
        ex = _card(spacing=6)
        ex.pack_start(_label("Extras", "card-value-sm"), False, False, 0)
        any_extra = False
        here = R.DISTRO_NAME.get(R.distro(), "this system")
        if man.get("tweaks"):
            any_extra = True
            todo = [t for t in self.r_tweaks if t["do"]]
            if todo:
                ex.pack_start(_check(f"PlunderGear's tweaks again ({len(todo)}): " +
                                     ", ".join(t["title"] for t in todo), self.r_extra["tweaks"],
                                     lambda on: self.r_extra.__setitem__("tweaks", on)), False, False, 0)
            skip = [t for t in self.r_tweaks if not t["do"]]
            if skip:
                ex.pack_start(_label("Left as they are here: " + "; ".join(f"{t['title']} ({t['why']})" for t in skip),
                                     "card-note", wrap=True), False, False, 0)
        if man.get("kernels"):
            any_extra = True
            plain = [k for k in self.r_kernels if k["to"] and not k["cachyos"]]
            if plain:
                ex.pack_start(_check("Kernels: " + ", ".join(k["to"] for k in plain), self.r_extra["kernels"],
                                     lambda on: self.r_extra.__setitem__("kernels", on)), False, False, 0)
            cy = [k for k in self.r_kernels if k["cachyos"]]
            if cy:       # unticked: it puts another distro's package source in (user decides)
                ex.pack_start(_check(", ".join(k["to"] for k in cy) + f" - not {here}'s own: needs CachyOS's package "
                                     "source (added; its programs may then replace some of yours)",
                                     self.r_extra["cachyos"], lambda on: self.r_extra.__setitem__("cachyos", on)),
                              False, False, 0)
            notes = [k["note"] for k in self.r_kernels if k["note"] and not k["cachyos"]]
            if notes:
                ex.pack_start(_label(f"On {here}: {'; '.join(notes)}", "card-note", wrap=True), False, False, 0)
        if man.get("drives"):
            any_extra = True
            found = {d["uuid"] for d, _p in getattr(self, "r_drives", [])}
            for d in man["drives"]:
                if d["uuid"] in found:
                    continue
                ex.pack_start(_label(f"{d['mountpoint']}: that drive isn't in this computer - left out",
                                     "card-note"), False, False, 0)
            if found:
                ex.pack_start(_check("Drives at start again: " + ", ".join(d["mountpoint"] for d, _p in self.r_drives),
                                     self.r_extra["drives"], lambda on: self.r_extra.__setitem__("drives", on)),
                              False, False, 0)
        if any_extra:
            self.body.pack_start(ex, False, False, 0)
        go = _button("Bring it all back", "accent", cb=self._do_restore)
        go.set_halign(Gtk.Align.START)
        self.body.pack_start(go, False, False, 0)

    def _restore_ask(self, jobs) -> bool:
        """What comes back, before it starts (user 12-07)."""
        from plundergear import exact, plan_dialog, tweaks, tweaks_dialog
        T = plan_dialog.Tile
        main = jobs[0][1]
        n = sum(len(v) for v in main.items.values())
        titles = {i["id"]: i["title"] for i in (self.manifest or {}).get("items", [])}
        back = [tr(titles.get(i, i)) for i in main.parts]
        tiles = []
        if n:
            tiles.append(T("package", f"Programs · {n}", "The ones missing here are installed."))
        if back:
            tiles.append(T("settings", f"Settings · {len(back)}", tr("Replace the ones here:") + " " + ", ".join(back[:6]) +
                           (" …" if len(back) > 6 else "")))
        changes = {}
        for title, job, _w in jobs[1:]:
            if job.action == "tweaks":
                changes = dict(job.changes)
                tiles.append(T("gauge", f"Tweaks · {len(changes)}", "PlunderGear's system settings go on again."))
            else:
                tiles.append(T("cpu", title, "Installed next to the kernel you have."))
        drives = [d["mountpoint"] for d, _p in getattr(self, "r_drives", [])] if self.r_extra.get("drives") else []
        if drives:
            tiles.append(T("hard-drive", "Drives at start", ", ".join(drives)))

        def work():
            groups = []
            cmds = {"pacman": "pacman -S --needed ", "aur": "yay -S --needed ", "flatpak": "flatpak install flathub "}
            steps = [("run", c + " ".join(main.items[k]), []) for k, c in cmds.items() if main.items.get(k)]
            if steps:
                groups.append(("Programs", steps))
            if back:
                groups.append(("Settings", [("note", x, []) for x in back]))
            if changes:
                groups += tweaks_dialog.exact_groups([t for t in tweaks.all_tweaks() if t.id in changes], changes)
            for title, job, _w in jobs[1:]:
                if job.action == "firstaid":
                    groups.append((title, exact.firstaid(job.target)))
            return groups
        return bool(tiles) and plan_dialog.ask(self.widget.get_toplevel(), "Bring these back?", "Bring them back",
                                               tiles=tiles, exact=work, notes=[
                                                   ("archive", "Settings that get replaced are kept first.")]
                                               if back else [])

    def _do_restore(self):
        man = self.manifest or {}
        jobs = build_restore_jobs(man, self.r_progs, self.r_items, self.r_extra,
                                  getattr(self, "r_tweaks", []), getattr(self, "r_kernels", []))
        if not self._restore_ask(jobs):
            return
        self.restore_jobs = jobs
        self.restore_job = self.restore_jobs[0][1]
        for _label_, j, _w in self.restore_jobs:
            self.cargo.installer.add(j)
        if self.r_extra.get("drives") and getattr(self, "r_drives", None):
            self._queue_drives()
        self.restoring = True
        self._redraw()
        self.widget.get_vadjustment().set_value(0)
        GLib.timeout_add(500, self._tick)

    # -- following the restore (user 12-01: what happens when, one bar for all of it)
    def _jobs_overall(self):
        """(0..1 for all of it, [(title, state, note)] rows, the step running now)."""
        rows, total, done, now = [], 0.0, 0.0, ""
        for title, job, weight in self.restore_jobs:
            st = job.state
            fin = st in ("done", "failed", "cancelled")
            if job.action == "reinstall":
                ph = getattr(job, "phases", {})
                for key, ptitle in (("repo", "Programs from the repositories"), ("aur", "Programs from the AUR"),
                                    ("flatpak", "Flatpak apps"), ("files", "Your settings and desktop")):
                    pst = ph.get(key, "wait" if not fin else "skip")
                    if pst == "skip":
                        continue
                    if fin and pst in ("run", "wait"):
                        pst = "fail" if st != "done" else "done"
                    rows.append((ptitle, pst, ph.get(key + ":note", "")))
                frac = 1.0 if fin else float(getattr(job, "overall", 0.0))
            else:
                pst = "done" if st == "done" else "fail" if fin else "run" if st == "running" else "wait"
                rows.append((title, pst, ""))
                frac = 1.0 if fin else 0.4 if st == "running" else 0.0
            if st == "running":
                now = getattr(job, "step_text", "") or now
            total += weight
            done += weight * frac
        return (done / total if total else 0.0), rows, now

    def _fill_progress(self):
        box = getattr(self, "_prog_box", None)
        if box is None:
            return
        for ch in box.get_children():
            box.remove(ch)
        overall, rows, now = self._jobs_overall()
        c = _card(spacing=12)
        head = Gtk.Box(spacing=12)
        head.pack_start(_label("Bringing everything back", "hero-title"), True, True, 0)
        head.pack_end(_label(f"{int(overall * 100)}%", "rs-pct"), False, False, 0)
        c.pack_start(head, False, False, 0)
        bar = Gtk.ProgressBar()
        bar.set_fraction(overall)
        bar.get_style_context().add_class("rs-bar")
        c.pack_start(bar, False, False, 0)
        if now:
            c.pack_start(_label("Now: " + now, "card-value-sm", wrap=True), False, False, 0)
        for title, st, note in rows:
            r = Gtk.Box(spacing=12)
            if st == "run":
                mark = Gtk.Spinner()
                mark.start()
            else:
                mark = _label({"done": "✓", "fail": "!", "wait": "○"}.get(st, "○"),
                              "rs-tick" if st == "done" else "rs-warn" if st == "fail" else "card-note", xalign=0.5)
            mark.set_size_request(18, 18)
            r.pack_start(mark, False, False, 0)
            r.pack_start(_label(title, "card-value-sm" if st in ("run", "done") else "card-note"), False, False, 0)
            if note:
                r.pack_start(_label("·  " + note, "card-note"), False, False, 0)
            c.pack_start(r, False, False, 0)
        c.pack_start(_label(("One password for all of it. The desktop look comes after you log out and in. Details "
                             "in the bar at the bottom."), "card-note", wrap=True),
                     False, False, 4)
        box.pack_start(c, False, False, 0)
        box.show_all()

    def _tick(self):
        if not self.restoring:
            return False
        if self.mode == "restore":
            self._fill_progress()
        return True

    def _queue_drives(self):
        from plundergear import holds
        from plundergear.cargo_index import Entry, SourceRef
        from plundergear.installer import Job
        try:
            disks = holds.read_disks()
        except Exception:
            return
        plan = holds.Plan()
        for d, path in self.r_drives:
            disk = next((dk for dk in disks for p in dk.parts if p.path == path), None)
            if disk is None:
                continue
            plan.add(holds.Op("mount", disk.path, path, {"mountpoint": d["mountpoint"]},
                              text=f"{d['mountpoint']}: mounted at every start"))
        if not plan.ops:
            return
        pf = holds.plan_file(plan, disks, os.getuid(), os.getgid())
        job = Job("holds", Entry(key="holds:apply", name="drives", icon_name="drive-harddisk"),
                  SourceRef("pacman", "holds"))
        job.target = pf
        job.items = list(plan.ops)
        job.parts = plan.needs()
        self.restore_jobs.append(("Drives at start", job, 0.06))
        self.cargo.installer.add(job)

    def _job_done(self, job):
        jobs = [j for _t, j, _w in getattr(self, "restore_jobs", [])]
        if job not in jobs:
            return
        if not all(j.state in ("done", "failed", "cancelled") for j in jobs):
            return                                   # the bar goes on: the next part runs
        main = self.restore_job
        self.restoring = False
        failed = [t for t, j, _w in self.restore_jobs if j.state != "done" and j is not main]
        self.restored = {"state": main.state, "message": main.message, "missing": list(getattr(main, "missing", [])),
                         "why": dict(getattr(main, "missing_why", {})),
                         "result": getattr(main, "result", None) or {}, "failed": failed}
        if self.mode == "restore":
            self._redraw()

    def _restore_result(self):
        r = self.restored
        ok = r["state"] == "done"
        c = _card("hero" if ok else "warn-hero", spacing=10)
        c.pack_start(_label("Everything is back" if ok and not r["missing"] else
                            "Almost everything is back" if ok else "It stopped half-way", "hero-title"), False, False, 0)
        if not ok:
            c.pack_start(_label(r["message"] or "", "card-note", wrap=True), False, False, 0)
        if r["missing"]:
            c.pack_start(_label("These could not be found or installed - look for them in Programs:", "card-note",
                                wrap=True), False, False, 0)
            why = r.get("why", {})
            groups: Dict[str, list] = {}
            for n in dict.fromkeys(r["missing"]):
                groups.setdefault(why.get(n, ""), []).append(n)
            for reason, names in groups.items():
                c.pack_start(_label(", ".join(names), "card-value-sm", wrap=True), False, False, 0)
                if reason:
                    c.pack_start(_label(reason[0].upper() + reason[1:], "card-note"), False, False, 0)
        res = r.get("result") or {}
        if res.get("files"):
            c.pack_start(_label(f"{res['files']} settings files put back.", "card-note"), False, False, 0)
        if r.get("failed"):
            c.pack_start(_label("Did not finish: " + ", ".join(r["failed"]) + " - try it again from its own page.",
                                "card-note rs-warn", wrap=True), False, False, 0)
        if res.get("look_gone"):
            c.pack_start(_label("Not on this system, so KDE's own (Breeze) is used instead: " +
                                ", ".join(res["look_gone"]), "card-note", wrap=True), False, False, 0)
        if res.get("kept"):
            c.pack_start(_label(f"What they replaced is kept in {res['kept']}", "card-note", wrap=True), False, False, 0)
        if res.get("desktop"):
            c.pack_start(_label("Restart once: your desktop look (panel, theme, wallpaper, shortcuts) comes in then.", "card-value-sm",
                                wrap=True), False, False, 4)
            row = Gtk.Box(spacing=10)
            row.pack_start(_button("Restart now", "accent", icon="system-reboot-symbolic", cb=self._restart),
                           False, False, 0)
            row.pack_start(_button("Later", "chip", cb=lambda: (R.clean_work(), self._go(""))), False, False, 0)
            c.pack_start(row, False, False, 4)
        else:
            c.pack_start(_button("Done", "accent", cb=lambda: (R.clean_work(), self._go(""))), False, False, 4)
        self.body.pack_start(c, False, False, 0)

    def _restart(self):
        """KDE's own way first (the session is closed properly, programs can save), plain reboot if it isn't there."""
        from plundergear import power
        R.clean_work()
        power.restart(self.widget, ask=False)
