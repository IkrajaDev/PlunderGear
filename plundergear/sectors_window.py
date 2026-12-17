# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Bad sectors: find them on any drive, say what each one holds, fix the ones that are safe (user's friend 12-16:
"don't only find them, fix them - on an NTFS Windows uses too, without spoiling it for Windows").

A bad sector can't be mended, but the drive swaps it for a spare the moment it is written. The root side
(sectors_root.py) reads the drive, finds out what uses each unreadable sector and writes only what the user ticked,
each one checked again right before. Steps in this window: pick quick / whole drive -> reading (the job card and
the bar here) -> the list with ticks -> what happened. The job runs in the shared line (installer), so the window
may be closed meanwhile: the outcome is kept per drive (RESULTS) and shown when it is opened again."""

import json
import os
import shutil
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from plundergear.cargo_index import Entry, SourceRef  # noqa: E402
from plundergear import i18n  # noqa: E402
from plundergear.i18n import tr  # noqa: E402
from plundergear.installer import Job  # noqa: E402

# kind -> (tag, tag style, ticked at first, can be ticked)
KINDS = {
    "free": ("FREE SPACE", "src-tag-on", True, True),
    "file": ("IN A FILE", "src-tag-warn", True, True),
    "meta-copy": ("HAS A COPY", "src-tag-on", True, True),
    "boot-copy": ("BOOT SECTOR · COPY OK", "src-tag-on", True, True),
    "unknown": ("UNKNOWN", "src-tag-warn", False, True),
    "system": ("FILE SYSTEM", "", False, False),
    "unreadable": ("CAN'T BE READ", "", False, False),
    "set-aside": ("SET ASIDE", "", False, False),
    "swap-on": ("SWAP IN USE", "", False, False),
}
REPAIRABLE = ("ext2", "ext3", "ext4", "xfs")
TOOLS = {"ntfs": ("ntfsprogs", "ntfscluster"), "xfs": ("xfsprogs", "xfs_io"), "btrfs": ("btrfs-progs", "btrfs"),
         "ext4": ("e2fsprogs", "debugfs"), "ext3": ("e2fsprogs", "debugfs"), "ext2": ("e2fsprogs", "debugfs")}


@dataclass
class Bad:
    sector: int
    kind: str
    part: str
    text: str
    result: str = ""          # fixed / fine / still / skipped
    why: str = ""


@dataclass
class Outcome:
    how: str = ""                                     # quick / full / list
    bad: List[Bad] = field(default_factory=list)
    fixed: List[Bad] = field(default_factory=list)    # after a fix: every sector with its result
    smart: List[tuple] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    nomount: List[tuple] = field(default_factory=list)
    repaired: List[tuple] = field(default_factory=list)
    mended: List[str] = field(default_factory=list)
    stopped: bool = False
    failed: str = ""


RESULTS: Dict[str, Outcome] = {}          # drive path -> the last outcome
SCANNED: Dict[str, str] = {}              # drive path -> how its last search looked (quick / full / list)
OPEN: Dict[str, "SectorsWindow"] = {}


def parse(job: Job) -> Outcome:
    o = RESULTS.get(job.target_disk) if job.how == "fix" else None
    out = Outcome(how=getattr(job, "scan_how", "")) if o is None else o
    if job.how == "fix":
        out.fixed, out.notes, out.nomount, out.repaired, out.mended = [], [], [], [], []
        by = {b.sector: b for b in out.bad}
    for line in job.log:
        w = line.split(None, 1)
        if not w or not w[0].startswith("@@"):
            continue
        rest = w[1].strip() if len(w) > 1 else ""
        if w[0] == "@@WHERE":
            p = rest.split(None, 3)
            if len(p) >= 3:
                out.bad.append(Bad(int(p[0]), p[1], "" if p[2] == "-" else p[2], p[3] if len(p) > 3 else ""))
        elif w[0] == "@@FIX" and job.how == "fix":
            p = rest.split(None, 2)
            if len(p) >= 2:
                b = by.get(int(p[0])) or Bad(int(p[0]), "", "", "")
                b.result = p[1]
                b.why = p[2] if len(p) > 2 else ""
                out.fixed.append(b)
        elif w[0] == "@@SMART":
            p = rest.split()
            if len(p) == 2:
                out.smart.append((int(p[0]), int(p[1])))
        elif w[0] == "@@NOTE":
            out.notes.append(rest)
            out.stopped = out.stopped or rest == "stopped"
        elif w[0] == "@@NOMOUNT":
            p = rest.split(None, 2)
            out.nomount.append(tuple(p + [""] * (3 - len(p))))
        elif w[0] == "@@REPAIR":
            p = rest.split()
            out.repaired.append((p[0], p[1] if len(p) > 1 else ""))
        elif w[0] == "@@MEND":
            out.mended.append(rest)
        elif w[0] == "@@FAIL":
            out.failed = rest
    if job.state == "cancelled":
        out.stopped = True
    elif job.state != "done" and not out.failed:      # never "no bad sectors" for a run that didn't finish
        out.failed = job.message or "It didn't finish - the Details on its card show where it stopped."
    return out


def job_finished(job: Job):
    """The shared line's hook (any page): a sectors job's outcome is kept and shown."""
    if job.action != "sectors":
        return
    out = parse(job)
    RESULTS[job.target_disk] = out
    if job.how == "scan" and job.state == "done":
        SCANNED[job.target_disk] = getattr(job, "scan_how", "")
    if out.smart:          # the drive's own counters, read just now: the drive cards show them (not UDisks2's old ones)
        from plundergear import holds
        holds.counters_read(job.target_disk, *out.smart[-1])
    win = OPEN.get(job.target_disk)
    if win is not None:
        win.done(job, out)


def _label(text, css="", wrap=False, xalign=0.0, ellipsize=False, selectable=False):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    lbl.set_selectable(selectable)
    return lbl


def _button(text, css="accent", cb=None) -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def _card(*classes, vertical=True, spacing=10) -> Gtk.Box:
    from plundergear import reflow
    return reflow.card_box(classes, vertical, spacing)


def _tag(text, css):
    t = _label(text, "src-tag " + css)
    t.set_valign(Gtk.Align.CENTER)
    t.set_halign(Gtk.Align.START)
    return t


class SectorsWindow(Gtk.Window):
    """One drive's bad sectors. disk: holds.Disk; cargo: the CargoPage (its installer runs the jobs)."""

    def __init__(self, parent: Optional[Gtk.Window], disk, cargo):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.disk, self.cargo = disk, cargo
        if parent:
            self.set_transient_for(parent)
        self.set_modal(True)
        self.set_decorated(False)
        self.set_titlebar(Gtk.Box())
        self.get_style_context().add_class("notes-window")
        from plundergear import dialogs
        w = dialogs.screen_width(820, parent)
        self.set_default_size(w, -1)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.connect("key-press-event", lambda _w, e: e.keyval == Gdk.KEY_Escape and self.destroy())
        self.connect("destroy", lambda *_: OPEN.pop(disk.path, None))
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(outer)
        head = Gtk.Box(spacing=12)
        head.get_style_context().add_class("notes-head")
        tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        tt.pack_start(_label("Bad sectors", "page-title"), False, False, 0)
        tt.pack_start(_label(f"{disk.model or disk.path}  ·  {disk.path}", "card-note", ellipsize=True), False, False, 0)
        head.pack_start(tt, True, True, 0)
        close = _button("Close", "chip", cb=self.destroy)
        head.pack_end(close, False, False, 0)
        outer.pack_start(head, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.body.get_style_context().add_class("notes-main")
        self.scroll = dialogs.fit_screen(self.body, parent, room_h=220)     # a long list scrolls
        outer.pack_start(self.scroll, True, True, 0)
        self.foot = Gtk.Box(spacing=10)
        self.foot.get_style_context().add_class("notes-head")
        outer.pack_start(self.foot, False, False, 0)
        self.ticks: Dict[int, Gtk.CheckButton] = {}
        self.repair: Dict[str, Gtk.CheckButton] = {}
        self.how = "quick"
        self.timer = 0
        OPEN[disk.path] = self
        job = self._my_job()
        if job is not None:
            self.show_running(job)
        elif disk.path in RESULTS:
            self.show_outcome(RESULTS[disk.path])
        else:
            self.show_start()
        self.show_all()

    # ------------------------------------------------------------ helpers
    def _clear(self):
        for box in (self.body, self.foot):
            for c in box.get_children():
                box.remove(c)
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def _my_job(self) -> Optional[Job]:
        inst = self.cargo.installer
        for j in ([inst.current] if inst.current else []) + inst.waiting():
            if j.action == "sectors" and getattr(j, "target_disk", "") == self.disk.path:
                return j
        return None

    def _part_name(self, path: str) -> str:
        if not path:
            return "Outside the parts"
        p = next((x for x in self.disk.parts if x.path == path), None)
        if p is None:
            return path
        name = p.shown_label or os.path.basename(path)        # the user's own name: kept, never translated
        fs = {"ntfs": "NTFS", "ntfs3": "NTFS", "ext4": "ext4", "btrfs": "Btrfs", "xfs": "XFS", "swap": "swap",
              "vfat": "FAT32", "exfat": "exFAT"}.get(p.shown_fs, p.shown_fs or "")
        return i18n.Raw(f"{name} ({fs})" if fs else name)

    def _part_fs(self, path: str) -> str:
        p = next((x for x in self.disk.parts if x.path == path), None)
        return {"ntfs3": "ntfs"}.get(p.shown_fs, p.shown_fs) if p else ""

    def _part_system(self, path: str) -> bool:
        p = next((x for x in self.disk.parts if x.path == path), None)
        return bool(p and p.system)

    def _health_line(self) -> str:
        h = self.disk.health or {}
        bits = []
        if h.get("pending"):
            bits.append(f"{h['pending']} waiting to be swapped")
        if h.get("realloc"):
            bits.append(f"{h['realloc']} already swapped for spares")
        if not bits and h.get("bad"):
            bits.append(f"{h['bad']} bad sectors")
        return ("The drive itself counts: " + ", ".join(bits) + ".") if bits else ""

    # ------------------------------------------------------------ 1. start
    def show_start(self):
        self._clear()
        # short (user 12-16), and Windows only named where the drive has a Windows file system
        ntfs = any(self._part_fs(p.path) == "ntfs" for p in self.disk.parts)
        self.body.pack_start(_label(
            "The drive swaps a bad sector for a spare when it is written. Only the safe ones are written, "
            "Windows sees the drive as before." if ntfs else
            "The drive swaps a bad sector for a spare when it is written. Only the safe ones are written.",
            "card-note", wrap=True), False, False, 0)
        hl = self._health_line()
        if hl:
            self.body.pack_start(_label(hl, "clean-warn", wrap=True), False, False, 0)
        speed = 150e6 if self.disk.kind == "hdd" else 450e6
        mins = max(1, int(self.disk.size / speed / 60))
        long = f"about {mins // 60} h {mins % 60} min" if mins >= 60 else f"about {mins} min"
        group = None
        for how, title, text in (
                ("quick", "Quick look", "Only the places the system and the drive already reported as unreadable. "
                                        "A few seconds."),
                ("full", "The whole drive", f"Reads every sector once ({long} for this drive). It can be stopped; "
                                            "what it found until then stays.")):
            b = Gtk.RadioButton.new_from_widget(group)
            group = group or b
            b.set_mode(False)
            b.get_style_context().add_class("src-option")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.set_margin_start(6)
            box.set_margin_end(6)
            box.set_margin_top(4)
            box.set_margin_bottom(4)
            box.pack_start(_label(title, "src-head"), False, False, 0)
            box.pack_start(_label(text, "card-note", wrap=True), False, False, 0)
            b.add(box)
            b.set_active(how == self.how)
            b.connect("toggled", lambda w, how=how: w.get_active() and setattr(self, "how", how))
            self.body.pack_start(b, False, False, 0)
        if (self.disk.health or {}).get("pending") and self.how == "quick":
            self.body.pack_start(_label("The drive has sectors waiting: if the quick look finds none, look at the "
                                        "whole drive.", "card-note", wrap=True), False, False, 0)
        self.body.pack_start(_label("Reading changes nothing on the drive.", "card-note"), False, False, 0)
        self.foot.pack_end(_button("Start", "accent", cb=lambda: self._scan(self.how)), False, False, 0)
        self.show_all()

    # ------------------------------------------------------------ jobs
    def _plan(self, data: dict) -> str:
        run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        n = getattr(SectorsWindow, "_n", 0) + 1
        SectorsWindow._n = n
        path = os.path.join(run, f"plundergear-sectors-{os.getpid()}-{n}.json")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(dict(data, disk=self.disk.path, size=self.disk.size, serial=self.disk.serial), f)
        return path

    def _tools(self) -> List[str]:
        need = []
        for p in self.disk.parts:
            pkg, prog = TOOLS.get({"ntfs3": "ntfs"}.get(p.shown_fs, p.shown_fs), ("", ""))
            if pkg and not shutil.which(prog) and pkg not in need:
                need.append(pkg)
        return need

    def _start_job(self, how: str, data: dict):
        e = Entry(key=f"sectors:{self.disk.path}", name=self.disk.model or self.disk.path, icon_name="drive-harddisk")
        job = Job("sectors", e, SourceRef("pacman", "sectors"))
        job.how = "fix" if data.get("mode") == "fix" else "scan"
        job.scan_how = how
        job.target_disk = self.disk.path
        job.target = self._plan(data)
        job.parts = self._tools()
        self.cargo.installer.add(job)
        self.show_running(job)

    def _scan(self, how: str, sectors: Optional[List[int]] = None):
        data = {"mode": "scan", "how": how}
        if sectors:
            data["sectors"] = sectors
        self._start_job(how, data)

    def _scan_full(self):
        self.how = "full"
        self._scan("full")

    def _fix(self):
        items = [[s, "free" if b.kind == "swap-on" else b.kind] for s, (b, t) in self._ticked().items()]
        for b in RESULTS[self.disk.path].bad:
            cb = self.repair.get(b.part)
            if cb is not None and cb.get_active() and b.kind in ("system", "unreadable"):
                items.append([b.sector, "repair"])
        if not items:
            return
        self._start_job("fix", {"mode": "fix", "sectors": items})

    def _ticked(self):
        out = RESULTS.get(self.disk.path)
        by = {b.sector: b for b in (out.bad if out else [])}
        return {s: (by[s], t) for s, t in self.ticks.items() if t.get_active() and s in by}

    # ------------------------------------------------------------ 2. running
    def show_running(self, job: Job):
        self._clear()
        fixing = job.how == "fix"
        self.body.pack_start(_label("Fixing the ticked sectors…" if fixing else "Reading the drive…", "card-value"),
                             False, False, 0)
        self.step = _label(job.step_text if getattr(job, "step_text", "") else "Waiting for its turn", "card-note")
        self.body.pack_start(self.step, False, False, 0)
        self.bar = Gtk.ProgressBar()
        self.bar.get_style_context().add_class("queue-progress")
        self.body.pack_start(self.bar, False, False, 0)
        self.found = _label("", "card-note")
        self.body.pack_start(self.found, False, False, 0)
        if fixing:
            self.body.pack_start(_label("Parts outside the running system are unmounted for a moment and mounted "
                                        "again after.", "card-note", wrap=True), False, False, 0)
        else:
            self.body.pack_start(_label("You can close this window - it goes on, and shows what it found when you "
                                        "open it again.", "card-note", wrap=True), False, False, 0)
            self.foot.pack_end(_button("Stop", "chip", cb=lambda: self._stop(job)), False, False, 0)
        self.timer = GLib.timeout_add(400, self._tick, job)
        self.show_all()

    def _stop(self, job: Job):
        inst = self.cargo.installer
        if inst.current is job:
            inst.cancel_current()
        else:
            inst.remove_waiting(job)
            self.show_start()

    def _tick(self, job: Job) -> bool:
        if job.state == "waiting":
            return True
        self.bar.set_fraction(max(0.0, min(1.0, getattr(job, "frac", 0.0) or 0.0)))
        if getattr(job, "step_text", ""):
            self.step.set_text(tr(job.step_text))
        n = sum(1 for line in job.log if line.startswith("@@BAD "))
        if job.how != "fix":
            self.found.set_text(f"Found so far: {n}" if n else "None found so far")
        return job.state in ("waiting", "running")

    def done(self, job: Job, out: Outcome):
        self.timer and GLib.source_remove(self.timer)
        self.timer = 0
        if job.how == "fix" and any(b.result == "fixed" and b.kind == "boot-copy" for b in out.fixed):
            # the Windows file system opens again: what it hid can be told now
            left = [b.sector for b in out.bad if b.kind in ("unreadable", "unknown") and b.part]
            if left:
                self.after_boot = out
                self._scan("list", left)
                return
        self.show_outcome(out)

    # ------------------------------------------------------------ 3. found / 4. fixed
    def show_outcome(self, out: Outcome):
        self._clear()
        if out.failed:
            self.body.pack_start(_label("It didn't finish", "card-value"), False, False, 0)
            self.body.pack_start(_label(out.failed, "bad", wrap=True), False, False, 0)
            if not out.bad and not out.fixed:
                self.foot.pack_start(_button("Look again", "chip", cb=self.show_start), False, False, 0)
                self.show_all()
                return
        if out.fixed:
            self._show_fixed(out)
        else:
            self._show_found(out)
        self.show_all()

    def _show_found(self, out: Outcome):
        self.ticks, self.repair = {}, {}
        bad = out.bad
        if not bad:
            from plundergear.calm_art import all_good
            if out.stopped:
                self.body.pack_start(_label("Stopped before the end - none found until then.", "card-value"),
                                     False, False, 0)
            else:
                self.body.pack_start(all_good("No bad sectors", "Every sector it read could be read."
                                              if out.how == "full" else
                                              "None of the reported places is unreadable now.", "anchor"),
                                     False, False, 0)
            if out.how == "quick" and (self.disk.health or {}).get("pending"):
                self.body.pack_start(_label("The drive still counts sectors waiting to be swapped - look at the whole "
                                            "drive to find them.", "clean-warn", wrap=True), False, False, 0)
            self.foot.pack_start(_button("Look again", "chip", cb=self.show_start), False, False, 0)
            return
        if getattr(self, "after_boot", None) is not None:
            self.after_boot = None
            self.body.pack_start(_label("The boot sector was put back from its copy: the Windows file system opens "
                                        "again, so the rest could be looked at now.", "ok", wrap=True), False, False, 0)
        fixable = sum(1 for b in bad if KINDS.get(b.kind, ("", "", False, False))[3])
        self.body.pack_start(_label(f"{len(bad)} bad sector{'s' if len(bad) != 1 else ''} found" +
                                    (" (stopped before the end)" if out.stopped else ""), "card-value"),
                             False, False, 0)
        if any(n.startswith("dying") for n in out.notes):
            self.body.pack_start(_label("So many that the drive is failing: copy what you need off it first.",
                                        "bad", wrap=True), False, False, 0)
        if fixable:
            self.body.pack_start(_label("The ticked ones are written again; the drive then uses a spare sector "
                                        "instead. Only that one piece of a file is lost - it couldn't be read anyway.",
                                        "card-note", wrap=True), False, False, 0)
        parts: Dict[str, List[Bad]] = {}
        for b in bad:
            parts.setdefault(b.part, []).append(b)
        for part, items in parts.items():
            c = _card("check-row")
            top = Gtk.Box(spacing=8)
            top.pack_start(_label(self._part_name(part), "card-value-sm"), False, False, 0)
            if part and self._part_system(part):
                top.pack_start(_tag("RUNNING SYSTEM", ""), False, False, 0)
            c.pack_start(top, False, False, 0)
            for b in items[:200]:
                tag, css, on, can = KINDS.get(b.kind, (b.kind.upper(), "", False, False))
                if b.kind == "system" and not b.part:
                    tag = "PARTITION TABLE"
                row = Gtk.Box(spacing=10)
                if can:
                    cb = Gtk.CheckButton()
                    cb.set_active(on)
                    cb.set_valign(Gtk.Align.CENTER)
                    cb.connect("toggled", lambda *_: self._count())
                    self.ticks[b.sector] = cb
                    row.pack_start(cb, False, False, 0)
                else:
                    sp = Gtk.Box()
                    sp.set_size_request(22, -1)
                    row.pack_start(sp, False, False, 0)
                row.pack_start(_tag(tag, css), False, False, 0)
                row.pack_start(_label(self._plain(b), "card-note", wrap=True), True, True, 0)
                row.pack_end(_label(f"#{b.sector:,}".replace(",", " "), "card-note"), False, False, 0)
                c.pack_start(row, False, False, 0)
            if len(items) > 200:
                c.pack_start(_label(f"+{len(items) - 200} more", "card-note"), False, False, 0)
            fs = self._part_fs(part)
            stuck = [b for b in items if b.kind in ("system", "unreadable")]
            if stuck and fs in REPAIRABLE and not self._part_system(part):
                cb = Gtk.CheckButton(label=tr("Also write these and let its check rebuild them") +
                                     f" ({'xfs_repair' if fs == 'xfs' else 'e2fsck'})")
                cb.connect("toggled", lambda *_: self._count())
                self.repair[part] = cb
                c.pack_start(cb, False, False, 0)
                c.pack_start(_label("Its check puts back what it can; a file whose record was there may come back "
                                    "in lost+found.", "card-note", wrap=True), False, False, 0)
            elif stuck and fs == "ntfs":
                c.pack_start(_label("Windows' own check repairs these: in Windows open a Command Prompt as "
                                    "administrator and run  chkdsk X: /r  (X = this drive's letter). It sets the "
                                    "bad places aside for good.", "clean-warn", wrap=True), False, False, 0)
            elif stuck and fs in REPAIRABLE:
                c.pack_start(_label("A part of the running system: its check runs at the next start - or from a "
                                    "boot stick.", "card-note", wrap=True), False, False, 0)
            elif stuck and fs == "btrfs":
                c.pack_start(_label("Btrfs can't rebuild these without a copy: keep a backup of what's on it.",
                                    "clean-warn", wrap=True), False, False, 0)
            elif any(b.kind == "system" and not b.part for b in items):
                c.pack_start(_label("The partition table is kept twice (start and end): partition tools rebuild "
                                    "the damaged one from the other copy.", "card-note", wrap=True), False, False, 0)
            self.body.pack_start(c, False, False, 0)
        self.fix_btn = _button("Fix", "accent", cb=self._fix)
        self.foot.pack_start(_button("Look again", "chip", cb=self.show_start), False, False, 0)
        self.foot.pack_end(self.fix_btn, False, False, 0)
        self._count()

    def _plain(self, b: Bad) -> str:
        if b.kind == "file":
            return b.text
        if b.kind == "free":
            return "Nothing uses it" + (" (swap)" if b.text == "swap" else "")
        return b.text

    def _count(self):
        n = sum(1 for t in self.ticks.values() if t.get_active())
        out = RESULTS.get(self.disk.path)
        n += sum(1 for b in (out.bad if out else []) if b.kind in ("system", "unreadable")
                 and self.repair.get(b.part) is not None and self.repair[b.part].get_active())
        if hasattr(self, "fix_btn"):
            self.fix_btn.set_label(tr("Fix {n}").format(n=n) if n else tr("Fix"))
            self.fix_btn.set_sensitive(n > 0)

    def _show_fixed(self, out: Outcome):
        res = out.fixed
        fixed = [b for b in res if b.result == "fixed"]
        fine = [b for b in res if b.result == "fine"]
        still = [b for b in res if b.result == "still"]
        skipped = [b for b in res if b.result == "skipped"]
        title = (f"{len(fixed) + len(fine)} of {len(res)} fixed" if res else "Nothing was written")
        self.body.pack_start(_label(title, "card-value"), False, False, 0)
        if out.smart and len(out.smart) >= 2 and any(out.smart[0] + out.smart[-1]):   # a drive that counts
            (r0, p0), (r1, p1) = out.smart[0], out.smart[-1]
            self.body.pack_start(_label(f"The drive now: {r1} swapped for spares (was {r0}), {p1} waiting "
                                        f"(was {p0}).", "card-note", wrap=True), False, False, 0)
            if p1 > 0 and SCANNED.get(self.disk.path) != "full":
                # the drive counts others than the ones found (a quick search reads only part of it; user 12-17:
                # a friend's drive said 'fixed' for all 5 found and the card still showed 5 waiting)
                self.body.pack_start(_label(f"The drive still counts {p1} sectors waiting - others than the ones "
                                            "found. Search the whole drive to find and fix them.", "clean-warn",
                                            wrap=True), False, False, 0)
                self.foot.pack_end(_button("Search the whole drive", "accent", cb=self._scan_full), False, False, 0)
            elif p1 > 0:
                self.body.pack_start(_label(f"The drive still counts {p1} sectors waiting, though every sector "
                                            "reads. Some drives update that count only later - if it stays, plan a "
                                            "new drive.", "card-note", wrap=True), False, False, 0)
        if fixed or fine:
            self.body.pack_start(_label("Readable again - the drive uses a spare sector in their place. Nothing "
                                        "else on the drive was changed.", "ok", wrap=True), False, False, 0)
        many = len({b.part for b in fixed if b.kind == "file"}) > 1          # the same path on two parts
        files = [(f"{self._part_name(b.part)}:  " if many else "") + b.text for b in fixed if b.kind == "file"]
        if files:
            c = _card("check-row")
            c.pack_start(_label("These files had a piece that couldn't be read", "card-value-sm"), False, False, 0)
            c.pack_start(_label("That piece now reads as zeros, the rest of each file is as it was. A photo or "
                                "video may show a small glitch there - put it back from a backup if you have one.",
                                "card-note", wrap=True), False, False, 0)
            for f in dict.fromkeys(files):
                c.pack_start(_label("•  " + f, "card-note", wrap=True, selectable=True), False, False, 0)
            self.body.pack_start(c, False, False, 0)
        if still:
            self.body.pack_start(_label(f"{len(still)} couldn't be written: the drive has no spare sectors left. "
                                        "It is wearing out - copy what you need off it and plan a new one.",
                                        "bad", wrap=True), False, False, 0)
        for part, ok in out.repaired:
            self.body.pack_start(_label(
                f"{self._part_name(part)}: its check rebuilt it." if ok == "ok" else
                f"{self._part_name(part)}: its check couldn't finish - the Details show why.",
                "ok" if ok == "ok" else "bad", wrap=True), False, False, 0)
        for part, target, why in out.nomount:
            self.body.pack_start(_label(f"{self._part_name(part)} doesn't mount at {target} again ({why}). "
                                        "Drives can check it.", "bad", wrap=True), False, False, 0)
        if skipped:
            c = _card("check-row")
            c.pack_start(_label(f"{len(skipped)} left as they were", "card-value-sm"), False, False, 0)
            c.pack_start(_label("Something changed since the search, or it is the file system's own record - "
                                "nothing is written then.", "card-note", wrap=True), False, False, 0)
            for b in skipped[:20]:
                c.pack_start(_label(f"#{b.sector}: {b.why}", "card-note", wrap=True), False, False, 0)
            self.body.pack_start(c, False, False, 0)
        left = [b for b in out.bad if b.kind in ("system", "unreadable") and b.part and self._part_fs(b.part) == "ntfs"
                and not any(x.sector == b.sector for x in fixed)]
        if left:
            self.body.pack_start(_label("The Windows file system's own records: in Windows run  chkdsk X: /r  as "
                                        "administrator - it repairs them and sets the bad places aside.",
                                        "clean-warn", wrap=True), False, False, 0)
        self.foot.pack_start(_button("Look again", "chip", cb=self.show_start), False, False, 0)


def open_for(parent, disk, cargo):
    """Opens (or brings up) the window for this drive; the outcome hook is set once."""
    hooks = getattr(cargo, "finished_hooks", None)
    if hooks is None:
        cargo.finished_hooks = hooks = []
    if job_finished not in hooks:
        hooks.append(job_finished)
    win = OPEN.get(disk.path)
    if win is not None:
        win.present()
        return win
    return SectorsWindow(parent, disk, cargo)
