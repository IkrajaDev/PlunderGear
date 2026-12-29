# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Drives > Tools (user 12-17): every drive job in its own simple window - a big badge and one sentence on top,
then one question at a time (which drive / part / folder), one big button, the progress, and a big result.
Root work goes through drives_root.py (job action "drives"); the file system check through Holds' own plan."""

import json
import os
import shutil
import subprocess
import time
from typing import Callable, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from plundergear import holds  # noqa: E402
from plundergear.cargo_index import Entry, SourceRef  # noqa: E402
from plundergear.i18n import tr  # noqa: E402
from plundergear.installer import Job  # noqa: E402

# key: (icon, title, one line, group, tag shown on the tile ("" = any drive), danger)
TOOLS: Dict[str, tuple] = {
    "sectors": ("drive-harddisk-symbolic", "Bad sectors", "Find the places that can't be read, and fix the safe ones.", "find", "", False),
    "selftest": ("emblem-ok-symbolic", "SMART self-test", "The drive checks itself: short (2 minutes) or long.", "find", "", False),
    "fsck": ("folder-symbolic", "Repair a file system", "Check and repair: ext4, Btrfs, XFS, NTFS, FAT.", "find", "", False),
    "scrub": ("view-refresh-symbolic", "Btrfs check", "Read every piece of data - silent damage shows up too.", "find", "Btrfs", False),
    "btrfs-full": ("edit-clear-all-symbolic", "Btrfs says it's full", "When updates fail with \"no space left\" though there is room.", "find", "Btrfs", False),
    "fstab": ("system-run-symbolic", "Start-up mounts", "Drives the computer waits for at start, but which are gone.", "start", "", False),
    "owner": ("dialog-password-symbolic", "Make a drive mine", "So Steam and your programs can write to it.", "start", "", False),
    "uas": ("drive-removable-media-symbolic", "Unsteady USB drive", "A slower but steady mode for USB cases that keep resetting.", "start", "USB", False),
    "rescue": ("document-save-symbolic", "Rescue copy", "From a dying drive: the readable parts first, the hard ones last.", "save", "", False),
    "undelete": ("edit-undo-symbolic", "Bring back deleted files", "Pictures, documents, videos found in the free space.", "save", "", False),
    "partfind": ("edit-find-symbolic", "Find a lost partition", "When a part is gone or the partition table is damaged.", "save", "", False),
    "clone": ("drive-multidisk-symbolic", "Clone a drive", "An exact copy onto another drive - even of the running system, without reinstalling.", "clone", "", False),
    "image": ("document-save-as-symbolic", "Make an image file", "A drive saved into files - a backup, or before you try something.", "clone", "", False),
    "restore": ("document-revert-symbolic", "Restore an image file", "An image you saved, back onto a drive.", "clone", "", True),
    "uuid": ("edit-copy-symbolic", "Same ID twice", "After cloning: the copy gets its own ID.", "clone", "", False),
    "gpt": ("go-last-symbolic", "Partition table to the end", "Cloned to a bigger drive: the table's backup goes to the end.", "clone", "GPT", False),
    "ntfs": ("changes-allow-symbolic", "Read-only Windows drive", "After Windows' Fast Startup: make it writable again.", "windows", "NTFS", False),
    "bitlocker": ("channel-secure-symbolic", "BitLocker drive", "Open it with its password or recovery key.", "windows", "BitLocker", False),
    "erase": ("user-trash-symbolic", "Erase for good", "Before selling: nothing can be brought back.", "sell", "", True),
    "cable": ("network-wired-symbolic", "Cable or drive?", "Transfer errors usually mean the cable - what to do.", "find", "", False),
}
GROUPS = [("find", "FIND AND FIX"), ("start", "START-UP AND MOUNTING"), ("save", "SAVING DATA"),
          ("clone", "CLONING"), ("windows", "WINDOWS DRIVES (DUAL BOOT)"), ("sell", "BEFORE SELLING")]
OPEN: Dict[str, "ToolWindow"] = {}


def _label(text, css="", wrap=False, xalign=0.0, selectable=False):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in css.split():
        lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    lbl.set_selectable(selectable)
    return lbl


def _button(text, css="chip", cb=None, sensitive=True):
    b = Gtk.Button(label=text)
    for c in css.split():
        b.get_style_context().add_class(c)
    b.set_valign(Gtk.Align.CENTER)
    b.set_sensitive(sensitive)
    if cb:
        b.connect("clicked", lambda *_: cb())
    return b


def _icon(name, px, css=""):
    im = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.DIALOG)
    im.set_pixel_size(px)
    for c in css.split():
        im.get_style_context().add_class(c)
    return im


def kind_name(d) -> str:
    return {"nvme": "NVMe SSD", "ssd": "SSD", "hdd": "Hard disk", "usb": "USB drive", "sd": "Memory card"}.get(d.kind, "Drive")


def part_name(p) -> str:
    bits = [p.path.rsplit("/", 1)[-1]]
    if p.shown_label:
        bits.append(f"“{p.shown_label}”")
    bits.append(p.shown_fs or "empty")
    bits.append(holds.human(p.size))
    if p.mounts:
        bits.append(p.mounts[0])
    return "  ·  ".join(bits)


def open_tool(key: str, parent, page, disk=None, args=None):
    """Open a tool's window (one at a time per tool); `page` is the DrivesPage (disks, cargo, holds)."""
    if key == "sectors" and (disk is not None or len(page.disks) == 1):
        from plundergear import sectors_window
        sectors_window.open_for(parent, disk or page.disks[0], page.cargo)
        return
    if key == "settings":
        page.go("auto")
        return
    w = OPEN.get(key)
    if w is not None:
        w.present()
        return
    cls = {"selftest": SelfTest, "fsck": Fsck, "scrub": Scrub, "btrfs-full": BtrfsFull, "fstab": Fstab, "owner": Owner,
           "uas": Uas, "rescue": Rescue, "undelete": Undelete, "partfind": PartFind, "uuid": Uuid, "gpt": Gpt,
           "ntfs": Ntfs, "bitlocker": BitLocker, "erase": Erase, "cable": Cable, "sectors": SectorsPick,
           "clone": Clone, "image": Image, "restore": Restore}[key]
    w = cls(key, parent, page, disk, args or {})
    OPEN[key] = w
    w.show_all()
    w.present()


class ToolWindow(Gtk.Window):
    """The common window: badge + title + one sentence on top, the questions in the middle, the big button below."""

    def __init__(self, key, parent, page, disk, args):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.key, self.page, self.disk, self.args = key, page, disk, args
        icon, title, line, _g, _t, danger = TOOLS[key]
        self.danger = danger
        if parent:
            self.set_transient_for(parent)
        self.set_modal(True)
        self.set_decorated(False)
        self.set_titlebar(Gtk.Box())
        self.get_style_context().add_class("notes-window")
        from plundergear import dialogs
        self.set_default_size(dialogs.screen_width(720, parent), -1)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.connect("key-press-event", lambda _w, e: e.keyval == Gdk.KEY_Escape and self.close())
        self.connect("destroy", lambda *_: (OPEN.pop(key, None), self._gone()))
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(outer)
        hero = Gtk.Box(spacing=20)
        hero.get_style_context().add_class("tool-hero")
        if danger:
            hero.get_style_context().add_class("tool-hero-danger")
        badge = Gtk.Box()
        badge.get_style_context().add_class("tool-badge")
        if danger:
            badge.get_style_context().add_class("tool-badge-danger")
        badge.add(_icon(icon, 40))
        badge.set_valign(Gtk.Align.CENTER)
        hero.pack_start(badge, False, False, 0)
        tt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tt.set_valign(Gtk.Align.CENTER)
        tt.pack_start(_label(title, "page-title", wrap=True), False, False, 0)
        tt.pack_start(_label(line, "page-sub", wrap=True), False, False, 0)
        hero.pack_start(tt, True, True, 0)
        outer.pack_start(hero, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.body.get_style_context().add_class("notes-main")
        self.scroll = dialogs.fit_screen(self.body, parent, room_h=300)
        outer.pack_start(self.scroll, True, True, 0)
        self.foot = Gtk.Box(spacing=10)
        self.foot.get_style_context().add_class("notes-head")
        outer.pack_start(self.foot, False, False, 0)
        self._foot_idle = 0
        self.foot.connect("remove", lambda *_: self._foot_soon())
        self.timer = 0
        self.job: Optional[Job] = None
        self.start()
        self._foot_check()

    def _foot_soon(self):
        if not self._foot_idle:
            self._foot_idle = GLib.idle_add(self._foot_check)

    def _foot_check(self) -> bool:
        """The bottom row always has a way out (the top has no Close button any more)."""
        self._foot_idle = 0
        if not self.foot.get_children():
            self.foot.pack_end(_button("Close", "chip", cb=self.close), False, False, 0)
            self.foot.show_all()
        return False

    # ---- building blocks
    def clear(self):
        for box in (self.body, self.foot):
            for c in box.get_children():
                box.remove(c)

    def step(self, n: int, text: str):
        self.body.pack_start(_label(f"{n}.  {text.upper()}", "tool-step"), False, False, 0)

    def note(self, text: str, css="card-note"):
        self.body.pack_start(_label(text, css, wrap=True), False, False, 0)

    def warn(self, text: str):
        box = Gtk.Box(spacing=12)
        box.get_style_context().add_class("danger-box")
        box.pack_start(_icon("dialog-warning-symbolic", 22), False, False, 0)
        box.pack_start(_label(text, "danger-text", wrap=True), True, True, 0)
        self.body.pack_start(box, False, False, 0)

    def go_button(self, text: str, cb: Callable, sensitive=True):
        b = _button(text, "accent hero-action", cb=cb, sensitive=sensitive)
        self.foot.pack_end(b, False, False, 0)
        self.foot.pack_start(_button("Cancel", "chip", cb=self.close), False, False, 0)
        return b

    def tiles(self, items: List[tuple], picked, on_pick: Callable):
        """items: (key, icon, title, note, enabled[, why off]) - big clickable tiles, one picked."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for it in items:
            key, icon, title, note, ok = it[:5]
            b = Gtk.Button()
            b.get_style_context().add_class("tool-pick")
            if key == picked:
                b.get_style_context().add_class("tool-pick-on")
            row = Gtk.Box(spacing=14)
            row.pack_start(_icon(icon, 30, "card-icon"), False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(_label(title, "card-value-sm", wrap=True), False, False, 0)
            t.pack_start(_label(note if ok else (it[5] if len(it) > 5 else note), "card-note", wrap=True), False, False, 0)
            row.pack_start(t, True, True, 0)
            if key == picked:
                row.pack_end(_icon("object-select-symbolic", 22, "card-icon"), False, False, 0)
            b.add(row)
            b.set_sensitive(ok)
            b.connect("clicked", lambda _b, k=key: on_pick(k))
            box.pack_start(b, False, False, 0)
        self.body.pack_start(box, False, False, 0)

    def drive_tiles(self, picked, on_pick, allow: Callable = lambda d: (True, "")):
        items = []
        for d in self.page.disks:
            ok, why = allow(d)
            icon = "drive-removable-media-symbolic" if d.kind in ("usb", "sd") else (
                "drive-harddisk-symbolic" if d.kind == "hdd" else "drive-harddisk-solidstate-symbolic")
            items.append((d.path, icon, d.model or d.path,
                          f"{holds.human(d.size)} · {tr(kind_name(d))} · {d.path}" + (" · " + tr("system") if d.system else ""),
                          ok, why or ""))
        self.tiles(items, picked, on_pick)

    def part_tiles(self, picked, on_pick, allow: Callable):
        items = []
        for d in self.page.disks:
            for p in d.parts + ([d.whole_fs] if d.whole_fs else []):
                ok, why = allow(d, p)
                if ok is None:
                    continue
                items.append((p.path, "drive-harddisk-symbolic", f"{d.model}: {p.path.rsplit('/', 1)[-1]}",
                              part_name(p), ok, why))
        if not items:
            self.note("Nothing here fits this tool.", "card-value-sm")
        self.tiles(items, picked, on_pick)

    def redraw(self):
        self.clear()
        self.start()
        self.show_all()

    # ---- running a root fix
    def run_root(self, plan: dict, title: str, parts: List[str] = ()):
        from plundergear import drives_page
        self.follow(drives_page.run_root(self.page, plan, title, [p for p in parts if p]))

    def run_job(self, job: Job):
        self.page.cargo.installer.add(job)
        self.follow(job)

    def follow(self, job: Job):
        self.job = job
        self.clear()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        sp = Gtk.Spinner()
        sp.set_size_request(48, 48)
        sp.start()
        box.pack_start(sp, False, False, 0)
        self.run_text = _label("Waiting for its turn", "tool-big", wrap=True, xalign=0.5)
        box.pack_start(self.run_text, False, False, 0)
        self.bar = Gtk.ProgressBar()
        self.bar.get_style_context().add_class("queue-progress")
        box.pack_start(self.bar, False, False, 0)
        box.pack_start(_label("You can close this window - the job goes on in the queue (bottom of the window).",
                              "card-note", wrap=True, xalign=0.5), False, False, 0)
        self.body.pack_start(box, False, False, 0)
        self.foot.pack_end(_button("Close", "chip", cb=self.close), False, False, 0)
        self.show_all()
        self.timer = GLib.timeout_add(400, self._tick)

    def _tick(self) -> bool:
        job = self.job
        if job is None:
            return False
        if job.state == "waiting":
            return True
        self.bar.set_fraction(max(0.0, min(1.0, getattr(job, "frac", 0.0) or 0.0)))
        if getattr(job, "step_text", ""):
            self.run_text.set_text(tr(job.step_text))
        if job.state in ("waiting", "running"):
            return True
        self.timer = 0
        ok = job.state == "done"
        self.finished(job, ok)
        return False

    def finished(self, job: Job, ok: bool):
        text = getattr(job, "result", "") or (job.message if not ok else "Done.")
        if not ok and job.state == "cancelled":
            text = job.message or "Stopped."
        self.result(ok, text)
        self.page.reload()

    def result(self, ok: bool, text: str, more: Optional[Callable] = None):
        self.clear()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        im = _icon("emblem-ok-symbolic" if ok else "dialog-warning-symbolic", 64,
                   "tool-result-icon" + ("" if ok else " tool-result-bad"))
        box.pack_start(im, False, False, 0)
        box.pack_start(_label("Done" if ok else "It didn't work", "hero-title", xalign=0.5), False, False, 0)
        box.pack_start(_label(tr(text), "card-value-sm", wrap=True, xalign=0.5, selectable=True), False, False, 0)
        if more:
            more(box)
        self.body.pack_start(box, False, False, 0)
        self.foot.pack_end(_button("Close", "accent", cb=self.close), False, False, 0)
        self.show_all()

    def _gone(self, *_a):
        if self._foot_idle:
            GLib.source_remove(self._foot_idle)
            self._foot_idle = 0
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def start(self):
        raise NotImplementedError


# ------------------------------------------------------------------ the tools
class SectorsPick(ToolWindow):
    def start(self):
        self.step(1, "Which drive?")
        self.drive_tiles(None, self._go)

    def _go(self, path):
        d = next(x for x in self.page.disks if x.path == path)
        parent = self.get_transient_for()
        self.close()
        from plundergear import sectors_window
        sectors_window.open_for(parent, d, self.page.cargo)


def _bus():
    from gi.repository import Gio
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


# ------------------------------------------------------------------ self-tests followed in the background
# (user 12-17: "I closed the window - how do I know when it ended, and where is the result?") A test goes on in the
# drive after its window closes: followed here, its % on the Health tab, a notification with the result at the end.
TESTS: Dict[str, Dict] = {}               # drive path -> {"model", "pct"}
TEST_HOOKS: List[Callable] = []           # hook(path, done) on the main loop
_test_timer = [0]
_test_busy = [False]

_SMART_IFACES = ("org.freedesktop.UDisks2.Drive.Ata", "org.freedesktop.UDisks2.NVMe.Controller")


def test_status(path: str):
    """(status, percent done) of a drive's self-test from UDisks2: ("", None) when it can't tell."""
    try:
        _o, ifs = holds._drive_object(_bus(), path)
    except Exception:     # noqa: BLE001
        return "", None
    a = next((ifs[i] for i in _SMART_IFACES if i in ifs), {})
    st = str(a.get("SmartSelftestStatus") or "")
    left = a.get("SmartSelftestPercentRemaining")
    return st, (100 - left if isinstance(left, int) and 0 <= left <= 100 else None)


def test_kind(st: str) -> str:
    """UDisks2's word for a self-test -> passed / running / stopped / failed / "" (none, unknown). SATA: aborted,
    interrupted, fatal, error_*; NVMe: aborted*, ctrl_reset (a restart meanwhile), ns_removed, fatal_error,
    known_seg_fail, unknown_seg_fail."""
    if st == "success":
        return "passed"
    if st == "inprogress":
        return "running"
    if st.startswith(("aborted", "interrupted")) or st in ("ctrl_reset", "ns_removed"):
        return "stopped"
    if st.startswith(("fatal", "error")) or st.endswith("seg_fail"):
        return "failed"
    return ""


def test_text(st: str) -> str:
    """The last test's outcome in words ("" = none / unknown)."""
    return {"passed": "Last test: passed.", "running": "A test is running now.",
            "stopped": "Last test: stopped before the end.",
            "failed": "Last test: FAILED - copy what matters off this drive."}.get(test_kind(st), "")


def follow_test(path: str, model: str):
    TESTS.setdefault(path, {"model": model, "pct": None, "since": time.time(), "silent": 0, "asked": 0.0})
    if not _test_timer[0]:
        _test_timer[0] = GLib.timeout_add_seconds(5, _test_tick)


def _test_tick() -> bool:
    if not TESTS:
        _test_timer[0] = 0
        return False
    if _test_busy[0]:
        return True
    _test_busy[0] = True

    def work():                                   # SmartUpdate can take seconds: never on the main loop
        found = {}
        try:
            for path, t in list(TESTS.items()):
                # the first minutes (the short test) every 5 s, a long one - hours - every 30 s
                if time.time() - t["since"] > 300 and time.time() - t["asked"] < 30:
                    continue
                t["asked"] = time.time()
                holds.smart_update(path)
                found[path] = test_status(path)
        finally:
            GLib.idle_add(_test_seen, found)
    import threading
    threading.Thread(target=work, daemon=True).start()
    return True


def _test_seen(found) -> bool:
    _test_busy[0] = False
    for path, (st, pct) in found.items():
        t = TESTS.get(path)
        if t is None:
            continue
        t["silent"] = 0 if st else t["silent"] + 1
        if not st and t["silent"] >= 12:                   # a minute without a word: the drive was pulled out
            TESTS.pop(path, None)
            for h in list(TEST_HOOKS):
                h(path, True)
            continue
        if st == "inprogress" or not st:
            t["pct"] = pct
            win = OPEN.get("selftest")
            if win is not None and getattr(win, "pick", None) == path and hasattr(win, "on_progress"):
                win.on_progress(pct)
            for h in list(TEST_HOOKS):
                h(path, False)
            continue
        TESTS.pop(path, None)
        win = OPEN.get("selftest")
        shown = win is not None and getattr(win, "pick", None) == path and hasattr(win, "on_done") \
            and win.get_visible()
        if shown:
            win.on_done(st)
        else:
            _test_notify(t["model"], st)
        for h in list(TEST_HOOKS):
            h(path, True)
    return False


def _test_notify(model: str, st: str):
    kind = test_kind(st)
    if kind == "passed":
        body, urgency = tr("{0}: the test passed - the drive found nothing wrong with itself.").format(model), "normal"
    elif kind != "failed":
        body, urgency = tr("{0}: the test was stopped before the end. Start it again on the Health tab.").format(model), \
            "normal"
    else:
        body, urgency = tr("{0}: the test FAILED. Copy what matters off this drive now.").format(model), "critical"
    try:
        subprocess.Popen(["notify-send", "-a", "PlunderGear", "-i", "drive-harddisk", "-u", urgency, "--",
                          tr("Drive self-test finished"), body],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


class SelfTest(ToolWindow):
    """The drive's own test, through UDisks2 (it asks the password itself when the system wants one)."""

    def start(self):
        self.pick = getattr(self, "pick", None) or (self.disk.path if self.disk else None)
        self.how = getattr(self, "how", "short")
        self.step(1, "Which drive?")
        self.drive_tiles(self.pick, self._pick, lambda d: (d.kind not in ("usb", "sd"), "USB drives can't test themselves"))
        self.step(2, "How long?")
        self.tiles([("short", "alarm-symbolic", "Short test - about 2 minutes", "Checks the drive's main parts.", True),
                    ("extended", "media-playlist-repeat-symbolic", "Long test - reads everything",
                     "From half an hour to several hours on big hard disks. You can keep using the computer.", True)],
                   self.how, self._how)
        last = self._last()
        if last:
            self.note(last)
        self.go_button("Start the test", self._start, sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()

    def _how(self, k):
        self.how = k
        self.redraw()

    def _last(self) -> str:
        return test_text(test_status(self.pick)[0]) if self.pick else ""

    def _start(self):
        # on a thread: the system asks for the password meanwhile, the window must not freeze behind it
        from gi.repository import Gio, GLib as G
        pick, how = self.pick, self.how
        for b in self.foot.get_children() + self.body.get_children():
            b.set_sensitive(False)

        def work():
            err = ""
            try:
                obj, ifs = holds._drive_object(_bus(), pick)
                iface = next((i for i in _SMART_IFACES if i in ifs), "")
                if obj == "/":
                    err = tr("The disk service lost sight of this drive - its health can't be read right now.")
                elif not iface:
                    err = tr("This drive can't test itself.")
                else:
                    _bus().call_sync("org.freedesktop.UDisks2", obj, iface, "SmartSelftestStart",
                                     G.Variant("(sa{sv})", (how, {})), None,
                                     Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 180000, None)
            except Exception as e:     # noqa: BLE001
                err = tr("The test couldn't start: {0}").format(str(e).split(":")[-1].strip())
            GLib.idle_add(self._started, pick, err)
        import threading
        threading.Thread(target=work, daemon=True).start()

    def _started(self, pick: str, err: str) -> bool:
        """The drive took the test (or not); the window may have been closed meanwhile."""
        open_still = OPEN.get(self.key) is self
        if err:
            if open_still:
                self.result(False, err)
            return False
        d = next((x for x in self.page.disks if x.path == pick), None) if self.page is not None else None
        follow_test(pick, (d.model if d else "") or pick)
        if open_still:
            self._running()
        for h in list(TEST_HOOKS):
            h(pick, False)
        return False

    def _running(self):
        self.clear()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(20)
        self.run_text = _label("The drive is testing itself…", "tool-big", wrap=True, xalign=0.5)
        box.pack_start(self.run_text, False, False, 0)
        self.bar = Gtk.ProgressBar()
        self.bar.get_style_context().add_class("queue-progress")
        box.pack_start(self.bar, False, False, 0)
        box.pack_start(_label("You can close this window - the drive goes on by itself. The Health tab shows how far it "
                              "is, and a notification tells the result.",
                              "card-note", wrap=True, xalign=0.5), False, False, 0)
        self.body.pack_start(box, False, False, 0)
        self.foot.pack_end(_button("Close", "chip", cb=self.close), False, False, 0)
        self.show_all()

    def on_progress(self, pct):
        if not hasattr(self, "bar"):
            return
        if isinstance(pct, int):
            self.bar.set_fraction(pct / 100)
            self.run_text.set_text(tr("The drive is testing itself… {0}% done").format(pct))

    def on_done(self, st: str):
        if test_kind(st) == "passed":
            self.result(True, "The test passed - the drive found nothing wrong with itself.")
        elif test_kind(st) != "failed":
            self.result(False, "The test was stopped before the end (the drive was busy or went to sleep). Try again.")
        else:
            self.result(False, "The test FAILED. Copy what matters off this drive now, and plan a new one.",
                        more=lambda box: box.pack_start(_button("Rescue copy…", "accent", cb=lambda: (
                            self.close(), open_tool("rescue", self.get_transient_for(), self.page))), False, False, 0))


class Fsck(ToolWindow):
    def start(self):
        self.pick = getattr(self, "pick", None)
        self.step(1, "Which part?")
        fs_ok = ("ext2", "ext3", "ext4", "btrfs", "xfs", "ntfs", "vfat", "exfat", "f2fs")

        def allow(d, p):
            if (p.shown_fs or "") not in fs_ok:
                return None, ""
            if p.system:
                return False, "Part of the running system - it is checked at the next start (First aid)."
            return True, ""
        self.part_tiles(self.pick, self._pick, allow)
        self.note("Looking changes nothing. If it finds errors you decide whether to repair them. A mounted part is "
                  "unmounted while it runs and mounted again after.")
        self.go_button("Check it", self._go, sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()

    def _go(self):
        for d in self.page.disks:
            for p in d.parts + ([d.whole_fs] if d.whole_fs else []):
                if p.path == self.pick:
                    plan = holds.Plan()
                    plan.add(holds.Op("check", d.path, p.key, {"fstype": p.shown_fs},
                                      text=f"{p.path}: look for file system errors"))
                    path = holds.plan_file(plan, self.page.disks, os.getuid(), os.getgid())
                    job = Job("holds", Entry(key="holds:apply", name="drives", icon_name="drive-harddisk"),
                              SourceRef("pacman", "holds"))
                    job.target = path
                    job.items = list(plan.ops)
                    job.parts = plan.needs()
                    self.run_job(job)
                    return

    def finished(self, job, ok):
        found = [l for l in job.log if l.startswith("@@CHECK") or "errors" in l.lower()]
        if ok:
            text = "No errors found." if not any("found" in l.lower() and "no " not in l.lower() for l in found) else \
                "Errors were found - the Partitions tab offers the repair."
        else:
            text = job.message or "It stopped - the Log shows where."
        self.result(ok, text)
        self.page.reload()


def _btrfs_mounts() -> List[str]:
    out, seen = [], set()
    try:
        res = subprocess.run(["findmnt", "-n", "-r", "-t", "btrfs", "-o", "TARGET,UUID"], capture_output=True, text=True,
                             timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return out
    for line in res.splitlines():
        t, _s, u = line.partition(" ")
        if u not in seen:
            seen.add(u)
            out.append(t.replace("\\x20", " "))
    return out


class _BtrfsPick(ToolWindow):
    DO, BUTTON, NOTE = "", "", ""

    def start(self):
        mounts = _btrfs_mounts()
        self.pick = getattr(self, "pick", None) or self.args.get("mnt") or (mounts[0] if len(mounts) == 1 else None)
        if not mounts:
            self.note("No Btrfs drive is mounted.", "card-value-sm")
            self.foot.pack_end(_button("Close", "chip", cb=self.close), False, False, 0)
            return
        self.step(1, "Which Btrfs drive?")
        self.tiles([(m, "drive-harddisk-symbolic", m, "Btrfs", True) for m in mounts], self.pick, self._pick)
        self.note(self.NOTE)
        self.go_button(self.BUTTON, lambda: self.run_root({"do": self.DO, "mnt": self.pick}, TOOLS[self.key][1]),
                       sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()


class Scrub(_BtrfsPick):
    DO, BUTTON = "scrub", "Start the check"
    NOTE = "It reads everything on the drive and mends damage from the second copy where there is one. Takes a while on big drives - you can keep using the computer."


class BtrfsFull(_BtrfsPick):
    DO, BUTTON = "btrfs-full", "Tidy it"
    NOTE = "Btrfs keeps files and its own bookkeeping in separate blocks. When the blocks are all handed out, it says \"full\" though files would fit. Tidying packs half-empty blocks together - no file is touched."


class Fstab(ToolWindow):
    def start(self):
        from plundergear import drive_checks
        devs = drive_checks.all_devices()
        self.rows = [p for p in drive_checks._fstab(devs)]
        self.pick = getattr(self, "pick", None) or (self.rows[0].args["line"] if len(self.rows) == 1 else None)
        self.how = getattr(self, "how", "remove")
        if not self.rows:
            self.result(True, "Every drive the computer waits for at start is here - nothing to fix.")
            return
        self.step(1, "Which entry?")
        self.tiles([(r.args["line"], "dialog-error-symbolic", r.args["mnt"], r.args["spec"], True) for r in self.rows],
                   self.pick, self._pick)
        self.step(2, "What should happen?")
        self.tiles([("remove", "list-remove-symbolic", "Take it out (recommended)",
                     "The drive is gone for good. The line stays in the file as a note.", True),
                    ("nofail", "media-playback-pause-symbolic", "Keep it, but don't wait for it",
                     "The drive is only unplugged now: it is mounted when it is there, and never stops the start.", True)],
                   self.how, self._how)
        self.note("A copy of /etc/fstab is kept next to it first.")
        self.go_button("Fix it", self._go, sensitive=self.pick is not None)

    def _pick(self, k):
        self.pick = k
        self.redraw()

    def _how(self, k):
        self.how = k
        self.redraw()

    def _go(self):
        r = next(x for x in self.rows if x.args["line"] == self.pick)
        self.run_root({"do": "fstab", "line": r.args["line"], "spec": r.args["spec"], "how": self.how},
                      TOOLS[self.key][1])


class Owner(ToolWindow):
    def start(self):
        from plundergear import drive_checks
        rows = [p for p in drive_checks._writable(self.page.disks)]
        self.rows = rows
        self.pick = getattr(self, "pick", None) or self.args.get("mnt") or (rows[0].args["mnt"] if len(rows) == 1 else None)
        self.all = getattr(self, "all", True)
        if not rows:
            self.result(True, "You can write to every drive you mounted - nothing to fix.")
            return
        self.step(1, "Which drive?")
        self.tiles([(r.args["mnt"], "folder-symbolic", r.args["mnt"], f"{r.drive}  ·  {r.args['fs']}", True) for r in rows],
                   self.pick, self._pick)
        self.step(2, "How much?")
        self.tiles([(True, "folder-open-symbolic", "The drive and everything on it (recommended)",
                     "Games and folders already there become yours too.", True),
                    (False, "folder-symbolic", "Only the drive's top folder", "What is already in it stays as it is.", True)],
                   self.all, self._all)
        self.go_button("Make it mine", self._go, sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()

    def _all(self, k):
        self.all = k
        self.redraw()

    def _go(self):
        self.run_root({"do": "owner", "mnt": self.pick, "all": self.all}, TOOLS[self.key][1])


def _uas_devices() -> List[tuple]:
    """(vid:pid, name) of USB drive cases using the fast UAS mode now."""
    out = []
    base = "/sys/bus/usb/drivers/uas"
    try:
        for e in os.listdir(base):
            if ":" not in e:
                continue
            dev = os.path.realpath(os.path.join(base, e, ".."))
            rd = lambda f: open(os.path.join(dev, f)).read().strip() if os.path.exists(os.path.join(dev, f)) else ""   # noqa: E731
            vid, pid = rd("idVendor"), rd("idProduct")
            if vid and pid:
                out.append((f"{vid}:{pid}", f"{rd('manufacturer')} {rd('product')}".strip() or f"{vid}:{pid}"))
    except OSError:
        pass
    return out


class Uas(ToolWindow):
    def start(self):
        devs = _uas_devices()
        on = os.path.exists("/etc/modprobe.d/plundergear-uas.conf")
        self.pick = getattr(self, "pick", None) or (devs[0][0] if len(devs) == 1 else None)
        if on:
            self.note("The steady mode is on for some USB drive cases already.", "card-value-sm")
        if not devs:
            self.note("No USB drive in fast (UAS) mode is plugged in. Plug in the one that keeps resetting, then "
                      "look again.")
            self.foot.pack_start(_button("Look again", "chip", cb=self.redraw), False, False, 0)
            if on:
                self.foot.pack_end(_button("Switch the steady mode off", "chip", cb=lambda: self.run_root(
                    {"do": "uas", "off": True}, TOOLS[self.key][1])), False, False, 0)
            self.foot.pack_end(_button("Close", "chip", cb=self.close), False, False, 0)
            return
        self.step(1, "Which USB drive?")
        self.tiles([(i, "drive-removable-media-symbolic", n, i, True) for i, n in devs], self.pick, self._pick)
        self.note("Its fast mode (UAS) is switched off for this case only: a bit slower, but no more resets. Unplug "
                  "it and plug it in again after.")
        self.go_button("Use the steady mode", lambda: self.run_root({"do": "uas", "ids": [self.pick]}, TOOLS[self.key][1]),
                       sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()


class Rescue(ToolWindow):
    def start(self):
        self.pick = getattr(self, "pick", None) or (self.disk.path if self.disk else None)
        self.folder = getattr(self, "folder", "")
        self.step(1, "Which drive or part is dying?")
        items = []
        for d in self.page.disks:
            items.append((d.path, "drive-harddisk-symbolic", f"{d.model} (the whole drive)",
                          f"{holds.human(d.size)} · {d.path}", True))
            for p in d.parts:
                items.append((p.path, "folder-symbolic", f"{d.model}: {p.path.rsplit('/', 1)[-1]}", part_name(p), True))
        self.tiles(items, self.pick, self._pick)
        self.step(2, "Where should the copy go?")
        fc = Gtk.FileChooserButton(title=tr("Where should the copy go?"), action=Gtk.FileChooserAction.SELECT_FOLDER)
        if self.folder:
            fc.set_filename(self.folder)
        fc.connect("file-set", lambda b: (setattr(self, "folder", b.get_filename() or ""), self.redraw()))
        self.body.pack_start(fc, False, False, 0)
        size = next((x.size for d in self.page.disks for x in [d] + d.parts if x.path == self.pick), 0)
        if self.pick:
            self.note(tr("The copy is one file as big as what you picked: {0}. Put it on ANOTHER drive.").format(holds.human(size)))
        bad = bool(self.folder and self.pick and self._same_drive())
        if bad:
            self.warn("That folder is on the dying drive - pick a folder on another drive.")
        self.note("The readable parts are copied first; the places that don't read are tried again at the end. The "
                  "dying drive is only read, never written.")
        self.go_button("Start the copy", lambda: self.run_root({"do": "rescue", "src": self.pick, "folder": self.folder},
                                                               TOOLS[self.key][1], ["ddrescue"] if not shutil.which("ddrescue") else []),
                       sensitive=bool(self.pick and self.folder and not bad))

    def _same_drive(self) -> bool:
        d = next((d for d in self.page.disks if self.pick in [d.path] + [p.path for p in d.parts]), None)
        return d is not None and _folder_disk(self.folder) == d.path

    def _pick(self, k):
        self.pick = k
        self.redraw()


def _terminal_root(cmd: str, pkg: str):
    """PhotoRec / TestDisk are full-screen tools of their own: a terminal runs them as root."""
    from plundergear import tray
    term = next((t for t in ("konsole", "gnome-terminal", "kgx", "xfce4-terminal", "alacritty", "kitty", "foot", "xterm")
                 if shutil.which(t)), "")
    if not term:
        return "No terminal program found."
    inner = (f"pacman -Q {pkg} >/dev/null 2>&1 || pacman -S --needed --noconfirm {pkg}; {cmd}; "
             "echo; read -rp 'Enter = close '")
    argv = {"gnome-terminal": [term, "--", "sudo", "sh", "-c", inner], "kgx": [term, "--", "sudo", "sh", "-c", inner]}.get(
        term, [term, "-e", "sudo", "sh", "-c", inner])
    try:
        subprocess.Popen(argv, start_new_session=True)
    except OSError as e:
        return str(e)
    del tray
    return ""


class _Terminal(ToolWindow):
    CMD, PKG, STEPS = "", "testdisk", []

    def start(self):
        self.step(1, "How it goes")
        for n, s in enumerate(self.STEPS, 1):
            row = Gtk.Box(spacing=12)
            row.pack_start(_label(str(n), "bug-step-num"), False, False, 0)
            row.pack_start(_label(s, "card-value-sm", wrap=True), True, True, 0)
            self.body.pack_start(row, False, False, 0)
        self.note("It opens in a terminal (asks your password). Arrow keys move, Enter picks.")
        self.go_button(tr("Start {0}").format(self.CMD), self._go)

    def _go(self):
        err = _terminal_root(self.CMD.lower(), self.PKG)
        if err:
            self.result(False, err)
        else:
            self.close()


class Undelete(_Terminal):
    CMD = "PhotoRec"
    STEPS = ["Pick the drive the files were on.", "Pick a folder on ANOTHER drive for what it finds.",
             "It looks through the free space and copies every file it recognises there - names are lost, the content comes back."]


class PartFind(_Terminal):
    CMD = "TestDisk"
    STEPS = ["Pick the drive, then Analyse.", "Quick Search finds parts that are gone from the table.",
             "Check the list (P shows the files), then Write puts them back."]


class Uuid(ToolWindow):
    def start(self):
        from plundergear import drive_checks
        devs = drive_checks.all_devices()
        dups = drive_checks._dup_uuid(devs)
        parts = [p for x in dups for p in x.args["parts"]]
        self.pick = getattr(self, "pick", None)
        if not parts:
            self.result(True, "Every drive has its own ID - nothing to fix.")
            return
        self.step(1, "Which one is the copy?")

        def allow(d, p):
            if p.path not in parts:
                return None, ""
            if p.mounted:
                return False, "In use - this is probably the original."
            return True, ""
        self.part_tiles(self.pick, self._pick, allow)
        self.note("The copy gets a new ID; the original keeps its own, so the system finds the right one.")
        self.go_button("Give it a new ID", lambda: self.run_root({"do": "uuid", "part": self.pick}, TOOLS[self.key][1]),
                       sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()


class Gpt(ToolWindow):
    def start(self):
        self.pick = getattr(self, "pick", None) or (self.disk.path if self.disk else None)
        self.step(1, "Which drive?")
        self.drive_tiles(self.pick, self._pick, lambda d: (d.pttype == "gpt", "No GPT table on it"))
        self.note("First it only looks. If the table's backup isn't at the end, you can fix it - your files are not touched.")
        self.go_button("Look at it", lambda: self.run_root({"do": "gpt", "disk": self.pick}, TOOLS[self.key][1],
                                                           ["gptfdisk"] if not shutil.which("sgdisk") else []),
                       sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()

    def finished(self, job, ok):
        need = any(l.strip() == "@@NEEDFIX 1" for l in job.log)
        text = getattr(job, "result", "") or job.message
        self.result(ok, text, more=(lambda box: box.pack_start(_button("Fix it", "accent", cb=lambda: self.run_root(
            {"do": "gpt", "disk": self.pick, "fix": True}, TOOLS[self.key][1])), False, False, 0)) if need and ok else None)


class Ntfs(ToolWindow):
    def start(self):
        self.pick = getattr(self, "pick", None) or self.args.get("dev")
        self.step(1, "Which Windows drive?")
        self.part_tiles(self.pick, self._pick, lambda d, p: ((True, "") if p.shown_fs == "ntfs" else (None, "")))
        self.warn("Only when Windows is shut down, not sleeping. If Windows is hibernated, start it and choose Restart "
                  "(or Shut down while holding Shift) first.")
        self.note("Then switch Fast Startup off in Windows (Control Panel > Power Options > Choose what the power "
                  "buttons do), so it doesn't happen again.")
        self.go_button("Make it writable", lambda: self.run_root({"do": "ntfs", "dev": self.pick}, TOOLS[self.key][1],
                                                                 ["ntfs-3g"] if not shutil.which("ntfsfix") else []),
                       sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()


class BitLocker(ToolWindow):
    def start(self):
        from plundergear import drive_checks
        devs = [d for d in drive_checks.all_devices() if (d.get("fstype") or "").lower() == "bitlocker"]
        self.pick = getattr(self, "pick", None) or (devs[0]["path"] if len(devs) == 1 else self.args.get("dev"))
        if not devs:
            self.result(True, "No BitLocker drive is here.")
            return
        self.step(1, "Which drive?")
        self.tiles([(d["path"], "channel-secure-symbolic", d["path"], "BitLocker", True) for d in devs], self.pick, self._pick)
        self.step(2, "Its password or recovery key")
        self.entry = Gtk.Entry()
        self.entry.set_visibility(False)
        self.entry.set_placeholder_text(tr("Password, or the 48-digit recovery key"))
        self.body.pack_start(self.entry, False, False, 0)
        self.note("The recovery key is in your Microsoft account (account.microsoft.com/devices/recoverykey) if you "
                  "don't know it.")
        self.go_button("Open it", self._go, sensitive=bool(self.pick))

    def _pick(self, k):
        self.pick = k
        self.redraw()

    def _go(self):
        pw = self.entry.get_text()
        if not pw:
            return
        for d in self.page.disks:
            for p in d.parts:
                if p.path == self.pick:
                    ok, msg = holds.unlock_and_mount(p, pw)
                    self.result(ok, tr("Opened at {0}.").format(msg) if ok and msg else (
                        "Opened - your file manager shows it." if ok else (msg or "Wrong password or key.")))
                    self.page.reload()
                    return


class Erase(ToolWindow):
    def start(self):
        self.pick = getattr(self, "pick", None)
        self.step(1, "Which drive?")
        self.drive_tiles(self.pick, self._pick, lambda d: (not d.system, "The running system is on it"))
        d = next((x for x in self.page.disks if x.path == self.pick), None)
        if d is not None:
            how = "nvme" if d.kind == "nvme" else ("discard" if d.kind == "ssd" else "zero")
            self.how = how
            self.note({"nvme": "The SSD erases itself - a few seconds.",
                       "discard": "The SSD forgets every block at once - a few seconds.",
                       "zero": tr("Zeros are written over the whole drive - about {0} minutes.").format(
                           max(1, int(d.size / 150e6 / 60)))}[how], "card-value-sm")
            self.warn(tr("Everything on {0} ({1}) is gone for good - no program can bring it back.").format(
                d.model, holds.human(d.size)))
            self.sure = Gtk.CheckButton(label=tr("I understand: everything on {0} is lost.").format(d.model))
            self.sure.connect("toggled", lambda b: self.gob.set_sensitive(b.get_active()))
            self.body.pack_start(self.sure, False, False, 0)
        self.gob = self.go_button("Erase it", self._go, sensitive=False)
        self.gob.get_style_context().remove_class("accent")
        self.gob.get_style_context().add_class("destructive-action")

    def _pick(self, k):
        self.pick = k
        self.redraw()

    def _go(self):
        d = next(x for x in self.page.disks if x.path == self.pick)
        self.run_root({"do": "erase", "disk": d.path, "size": d.size, "serial": d.serial, "how": self.how},
                      TOOLS[self.key][1], ["nvme-cli"] if self.how == "nvme" and not shutil.which("nvme") else [])


class Cable(ToolWindow):
    def start(self):
        rows = [("1", "Switch the computer off and unplug it."),
                ("2", "Swap the drive's SATA data cable for another one (a cheap one is fine) - or plug it into another SATA port on the board."),
                ("3", "Push both ends in firmly. A cable that clicks in (with a latch) holds best."),
                ("4", "Start the computer. If the transfer errors stop growing on the Health tab, it was the cable.")]
        for n, s in rows:
            row = Gtk.Box(spacing=12)
            row.pack_start(_label(n, "bug-step-num"), False, False, 0)
            row.pack_start(_label(s, "card-value-sm", wrap=True), True, True, 0)
            self.body.pack_start(row, False, False, 0)
        self.note("Transfer errors (UDMA CRC) are counted when data is damaged on the way between the drive and the "
                  "computer. The drive itself is fine - its data is not hurt, the computer asks again.")
        self.foot.pack_end(_button("Got it", "accent", cb=self.close), False, False, 0)


# ------------------------------------------------------------------ Clone / Image file / Restore (user 12-17)
# the root side: clone_root.py (each check is made again there, on the drives as they are then)
PARTCLONE_FS = ("ext2", "ext3", "ext4", "xfs", "ntfs", "exfat", "f2fs", "hfsplus", "nilfs2")


def _in_use(p) -> List[str]:
    return [m for m in p.mounts if m and m != "[SWAP]"]


def copy_block(d) -> str:
    """Why this drive can't be copied right now ('' = it can)."""
    if d.whole_fs is not None or d.pttype not in ("gpt", "dos"):
        return "No partition table - this tool copies GPT and MBR drives."
    if not d.parts:
        return "Empty - nothing to copy."
    for p in d.parts:
        name = p.path.rsplit("/", 1)[-1]
        if p.mapper or p.busy:
            return tr("{0} is unlocked or in use (LVM / RAID) - lock it first.").format(name)
        if _in_use(p) and (p.fstype or "").lower() not in ("btrfs", "vfat", "swap"):
            return tr("{0} is in use and isn't Btrfs - unmount it first.").format(name)
    return ""


def copy_used(d) -> int:
    """About how much is carried (the used part of each file system, every byte of the others)."""
    n = 0
    for p in d.parts:
        fs = (p.fstype or "").lower()
        n += 0 if fs == "swap" else (p.used if p.used is not None and fs else p.size)
    return n


def copy_need(parts: List[dict]) -> int:
    """Least size of a target drive (clone_root._need): where the last part ends; a last Btrfs only its data."""
    if not parts:
        return 2 << 20
    last = max(parts, key=lambda e: e["start"])
    if last["fs"] == "btrfs":
        return last["start"] + min(last["size"], max(int(last["used"] * 1.15) + (2 << 30), 1 << 30)) + 16896
    return max(e["start"] + e["size"] for e in parts) + 16896


def _parts_of(d) -> List[dict]:
    return [{"fs": (p.fstype or "").lower(), "size": p.size, "start": p.start,
             "used": p.used if p.used is not None else p.size} for p in d.parts]


def _copy_tools(d) -> List[str]:
    pk = []
    if any((p.fstype or "").lower() in PARTCLONE_FS and not _in_use(p) for p in d.parts) \
            and not shutil.which("partclone.extfs"):
        pk.append("partclone")
    if any((p.fstype or "").lower() == "vfat" for p in d.parts) and not shutil.which("mkfs.fat"):
        pk.append("dosfstools")
    return pk


def _disk_icon(d) -> str:
    return "drive-removable-media-symbolic" if d.kind in ("usb", "sd") else (
        "drive-harddisk-symbolic" if d.kind == "hdd" else "drive-harddisk-solidstate-symbolic")


def _folder_disk(folder: str) -> str:
    """The drive a folder is on ('' when unknown)."""
    try:
        src = subprocess.run(["findmnt", "-n", "-o", "SOURCE", "-T", folder], capture_output=True, text=True,
                             timeout=5).stdout.strip().split("[")[0]
        if not src.startswith("/dev/"):
            return ""
        # everything below it down to the drive (an unlocked encrypted part, LVM): the last "disk" line
        up = subprocess.run(["lsblk", "-nrso", "PATH,TYPE", src], capture_output=True, text=True, timeout=5).stdout
        return next((ln.split()[0] for ln in reversed(up.splitlines()) if ln.endswith(" disk")), src)
    except (OSError, subprocess.SubprocessError):
        return ""


class _CopyWindow(ToolWindow):
    def info(self, icon: str, title: str, text: str):
        card = Gtk.Box(spacing=14)
        card.get_style_context().add_class("card")
        card.get_style_context().add_class("check-row")
        card.pack_start(_icon(icon, 28, "card-icon"), False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        t.pack_start(_label(title, "card-value-sm", wrap=True), False, False, 0)
        t.pack_start(_label(text, "card-note", wrap=True), False, False, 0)
        card.pack_start(t, True, True, 0)
        self.body.pack_start(card, False, False, 0)

    def target_tiles(self, picked, need: int, avoid: str = ""):
        def allow(d):
            if d.path == avoid:
                return False, "This is the one being copied"
            if d.system:
                return False, "The running system is on it - it is never written over"
            if d.size < need:
                return False, tr("Too small: at least {0}").format(holds.human(need))
            return True, ""
        self.drive_tiles(picked, self._dst, allow)
        d = next((x for x in self.page.disks if x.path == picked), None)
        return d if d is not None and allow(d)[0] else None

    def sure_box(self, d, go):
        self.warn(tr("Everything on {0} ({1}) is replaced by the copy.").format(d.model or d.path, holds.human(d.size)))
        cb = Gtk.CheckButton(label=tr("I understand: what is on {0} now is lost.").format(d.model or d.path))
        cb.connect("toggled", lambda b: go.set_sensitive(b.get_active()))
        self.body.pack_start(cb, False, False, 0)
        go.set_sensitive(False)

    def _dst(self, k):
        self.dst = k
        self.redraw()


class Clone(_CopyWindow):
    def start(self):
        self.src = getattr(self, "src", None) or (self.disk.path if self.disk else None)
        self.dst = getattr(self, "dst", None)
        self.step(1, "Which drive do you copy?")
        self.drive_tiles(self.src, self._src, lambda d: (not copy_block(d), tr(copy_block(d)) if copy_block(d) else ""))
        s = next((x for x in self.page.disks if x.path == self.src and not copy_block(x)), None)
        if s is None:
            self.go_button("Start the copy", lambda: None, sensitive=False)
            return
        self.step(2, "Where to?")
        d = self.target_tiles(self.dst, copy_need(_parts_of(s)), s.path)
        self.step(3, "How it goes")
        live = [p for p in s.parts if _in_use(p)]
        if s.system:
            self.info("emblem-ok-symbolic", tr("A live copy - you can keep working meanwhile"),
                      tr("A snapshot of the system is made first (Btrfs takes it in a moment) and that is copied. On the "
                         "new drive the EFI part, the start-up mounts and the boot loader are set up too: the computer "
                         "starts from it, without reinstalling."))
        elif live:
            self.info("emblem-ok-symbolic", tr("A live copy from a snapshot"),
                      tr("The drive doesn't have to be unmounted: a snapshot holds it still and that is copied. What "
                         "changes meanwhile stays on the old drive."))
        else:
            self.info("dialog-information-symbolic", tr("Only what is used is copied"),
                      tr("Each file system's used blocks; the free space isn't copied."))
        last = max(s.parts, key=lambda p: p.start) if s.parts else None
        if d is not None and last is not None and (last.fstype or "").lower() in ("btrfs", "ext2", "ext3", "ext4"):
            if d.size > s.size:
                self.note(tr("The last part fills the new drive: {0} more room.").format(holds.human(d.size - s.size)))
            elif d.size < s.size:
                self.note(tr("The new drive is smaller: the last part gets {0} less room - the data fits.").format(
                    holds.human(s.size - d.size)))
        self.note(tr("It copies about {0}. Every part gets its own ID on the copy, so both drives can stay in the "
                     "computer.").format(holds.human(copy_used(s))))
        go = self.go_button("Start the copy", self._go, sensitive=d is not None)
        if d is not None:
            self.sure_box(d, go)

    def _src(self, k):
        self.src = k
        if self.dst == k:
            self.dst = None
        self.redraw()

    def _go(self):
        s = next(x for x in self.page.disks if x.path == self.src)
        d = next(x for x in self.page.disks if x.path == self.dst)
        self.run_root({"do": "clone", "src": s.path, "dst": d.path, "dst_size": d.size, "dst_serial": d.serial},
                      TOOLS[self.key][1], _copy_tools(s))


class Image(_CopyWindow):
    def start(self):
        self.src = getattr(self, "src", None) or (self.disk.path if self.disk else None)
        self.folder = getattr(self, "folder", "")
        self.step(1, "Which drive do you save?")
        self.drive_tiles(self.src, self._src, lambda d: (not copy_block(d), tr(copy_block(d)) if copy_block(d) else ""))
        s = next((x for x in self.page.disks if x.path == self.src and not copy_block(x)), None)
        self.step(2, "Where should it go?")
        fc = Gtk.FileChooserButton(title=tr("Where should it go?"), action=Gtk.FileChooserAction.SELECT_FOLDER)
        if self.folder:
            fc.set_filename(self.folder)
        fc.connect("file-set", lambda b: (setattr(self, "folder", b.get_filename() or ""), self.redraw()))
        self.body.pack_start(fc, False, False, 0)
        ok = False
        if s is not None:
            est = copy_used(s)
            if self.folder:
                free = shutil.disk_usage(self.folder).free if os.path.isdir(self.folder) else 0
                if _folder_disk(self.folder) == s.path:
                    self.warn("That folder is on the drive being saved - pick a folder on another drive.")
                elif free < est * 0.8 + (1 << 30):
                    self.warn(tr("About {0} is needed there (less if it packs well), but only {1} is free.").format(
                        holds.human(int(est * 0.8)), holds.human(free)))
                else:
                    ok = True
                    self.info("emblem-ok-symbolic", tr("It goes into a new folder in {0}").format(self.folder),
                              tr("At most about {0} (packed, usually much less). Free there: {1}.").format(
                                  holds.human(est), holds.human(free)))
            if s.system or any(_in_use(p) for p in s.parts):
                self.note("The drive can stay in use: a snapshot holds it still while it is saved.")
        self.note("Only the used parts are saved, packed. Restore it with Restore an image file - onto this drive or "
                  "another one, even a smaller one if the data fits.")
        self.go_button("Make the image file", self._go, sensitive=ok)

    def _src(self, k):
        self.src = k
        self.redraw()

    def _go(self):
        s = next(x for x in self.page.disks if x.path == self.src)
        self.run_root({"do": "image", "src": s.path, "folder": self.folder}, TOOLS[self.key][1], _copy_tools(s))


class Restore(_CopyWindow):
    def start(self):
        self.folder = getattr(self, "folder", "")
        self.dst = getattr(self, "dst", None)
        self.step(1, "Which image file?")
        fc = Gtk.FileChooserButton(title=tr("The image's folder"), action=Gtk.FileChooserAction.SELECT_FOLDER)
        if self.folder:
            fc.set_filename(self.folder)
        fc.connect("file-set", lambda b: (setattr(self, "folder", b.get_filename() or ""), self.redraw()))
        self.body.pack_start(fc, False, False, 0)
        self.note("Pick the folder the image went into (its name is the drive's and the date).")
        lay = self._layout()
        if self.folder and lay is None:
            self.warn("That folder holds no PlunderGear image (layout.json is missing).")
        d = None
        if lay is not None:
            parts = [{"fs": e.get("fs", ""), "size": int(e.get("size", 0)), "start": int(e.get("start", 0)),
                      "used": int(e.get("used", e.get("size", 0)))} for e in lay["parts"]]
            size = sum(os.path.getsize(os.path.join(self.folder, f)) for f in os.listdir(self.folder))
            kinds = ", ".join(sorted({(e.get("fs") or "-") for e in lay["parts"]}))
            self.info("emblem-ok-symbolic", f"{lay.get('model') or '?'} · {lay.get('made', '')} · {holds.human(size)}",
                      tr("{0} parts ({1}) - from a drive of {2}.").format(len(parts), kinds, holds.human(int(lay.get("size", 0)))))
            self.step(2, "Onto which drive?")
            here = _folder_disk(self.folder)
            d = self.target_tiles(self.dst, copy_need(parts), here)
            self.note("Not onto the running system's drive: to put an image back there, start the computer from the "
                      "boot stick and restore it from there.")
        go = self.go_button("Restore", self._go, sensitive=d is not None)
        go.get_style_context().remove_class("accent")
        go.get_style_context().add_class("destructive-action")
        if d is not None:
            self.sure_box(d, go)

    def _layout(self) -> Optional[dict]:
        if not self.folder:
            return None
        try:
            with open(os.path.join(self.folder, "layout.json")) as f:
                lay = json.load(f)
            return lay if lay.get("version") == 1 and isinstance(lay.get("parts"), list) else None
        except (OSError, ValueError):
            return None

    def _go(self):
        d = next(x for x in self.page.disks if x.path == self.dst)
        lay = self._layout() or {"parts": []}
        pk = []
        if any(e.get("how") == "partclone" for e in lay["parts"]) and not shutil.which("partclone.extfs"):
            pk.append("partclone")
        if any(e.get("how") == "files" for e in lay["parts"]) and not shutil.which("mkfs.fat"):
            pk.append("dosfstools")
        self.run_root({"do": "restore", "image": self.folder, "dst": d.path, "dst_size": d.size, "dst_serial": d.serial},
                      TOOLS[self.key][1], pk)
