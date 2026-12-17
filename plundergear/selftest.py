# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The self-test (PLUNDERGEAR_SELFTEST=1, only together with PLUNDERGEAR_DRYRUN=1 - see dryrun.py; started by
PlunderGearTests/run_selftest.sh in a throwaway home): the window opens every sidebar item and every tab, the
search, the back button; each step must end without a Python error (in a callback or a thread too) and within
its time. Results go to stdout as '[self-test] PASS|FAIL <step> (<ms> ms)' and the app's exit code."""

import os
import sys
import threading
import time
import traceback
from typing import Callable, List, Tuple

from gi.repository import GLib, Gtk

ON = bool(os.environ.get("PLUNDERGEAR_SELFTEST"))
PAGE_MS = int(os.environ.get("PLUNDERGEAR_SELFTEST_PAGE_MS", "1500"))   # a page/tab switch may take this long
CLICK = bool(os.environ.get("PLUNDERGEAR_SELFTEST_CLICK"))           # press every button (run_selftest.sh clicks)
CLICK_MAX = int(os.environ.get("PLUNDERGEAR_SELFTEST_CLICK_MAX", "80"))
STALL_MS = int(os.environ.get("PLUNDERGEAR_SELFTEST_STALL_MS", "400"))   # the UI standing still this long is noted
SETTLE_S = float(os.environ.get("PLUNDERGEAR_SELFTEST_SETTLE", "12"))   # background loads finish meanwhile

errors: List[str] = []           # Python errors anywhere (callbacks, threads) since the last step
failed: List[str] = []
exit_code = 0


def _say(text: str) -> None:
    print(f"[self-test] {text}", flush=True)


def catch_errors() -> None:
    """Every Python error the app doesn't catch itself counts - PyGObject sends callback errors here too."""
    if os.environ.get("PLUNDERGEAR_SELFTEST_WHO"):
        watch_ticks()
    if CLICK:
        answer_dialogs()
    old = sys.excepthook

    def hook(t, v, tb):
        errors.append("".join(traceback.format_exception(t, v, tb)).rstrip())
        old(t, v, tb)
    sys.excepthook = hook

    def thook(args):
        errors.append(f"thread {args.thread.name if args.thread else '?'}: " + "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).rstrip())
    threading.excepthook = thook


ticks = {}                       # diagnosis: tick callbacks the app's Python code added, and whether they still run


def watch_ticks() -> None:
    orig = Gtk.Widget.add_tick_callback

    def add(widget, cb, *data):
        where = "".join(traceback.format_stack(limit=3)[:-1]).strip().replace("\n", " | ")[-220:]
        rec = ticks.setdefault(where, {"widget": type(widget).__name__, "calls": 0})

        def wrapped(w, clock, *d):
            rec["calls"] += 1
            return cb(w, clock, *d)
        return orig(widget, wrapped, *data)
    Gtk.Widget.add_tick_callback = add


dialogs_seen: List[str] = []


def answer_dialogs() -> None:
    """Click mode: every modal question / file chooser is shown a moment (drawn: its errors count) and answered
    Cancel, so a click can't hang the test on a window nobody answers."""
    real_run = Gtk.Dialog.run

    def run(d, *_a):
        d.show_all()
        _pump(0.25)
        dialogs_seen.append(d.get_title() or type(d).__name__)
        fit_check(d)
        return Gtk.ResponseType.CANCEL
    Gtk.Dialog.run = run
    Gtk.Dialog._pg_real_run = real_run

    def native_run(d, *_a):
        dialogs_seen.append(d.get_title() or "file chooser")
        return Gtk.ResponseType.CANCEL
    Gtk.FileChooserNative.run = native_run


fit_seen: List[str] = []
FIT_DIR = os.environ.get("PLUNDERGEAR_SELFTEST_SHOTS", "")


def _window_words(top) -> str:
    """The first words a window shows (its title label) - a name for the report."""
    for w in _all_children(top):
        if isinstance(w, Gtk.Label) and w.get_text().strip():
            return w.get_text().strip()[:50]
    return top.get_title() or type(top).__name__


def _all_children(w):
    if isinstance(w, Gtk.Container):
        for c in w.get_children():
            yield c
            yield from _all_children(c)


def fit_check(top, name: str = "") -> None:
    """Small screens (user 12-06): does this window fit the monitor it is on? Its size (and the least it can
    shrink to) against the monitor's work area; with PLUNDERGEAR_SELFTEST_SHOTS a picture of it too."""
    try:
        from gi.repository import Gdk
        gw = top.get_window()
        disp = Gdk.Display.get_default()
        mon = disp.get_monitor_at_window(gw) if gw is not None else disp.get_monitor(0)
        area = mon.get_workarea()
        a = top.get_allocation()
        mn, _nat = top.get_preferred_size()
        name = name or _window_words(top)
        bad = mn.width > area.width or mn.height > area.height or a.width > area.width or a.height > area.height
        line = (f"{'TOO BIG' if bad else 'fits'}: {name!r} {a.width}x{a.height} (least {mn.width}x{mn.height}) "
                f"on {area.width}x{area.height}")
        fit_seen.append(line)
        _say("info: fit " + line)
        if FIT_DIR:
            import cairo
            import re as _re
            os.makedirs(FIT_DIR, exist_ok=True)
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, a.width), max(1, a.height))
            top.draw(cairo.Context(surf))
            fn = _re.sub(r"[^A-Za-z0-9]+", "-", name)[:40].strip("-") or "window"
            surf.write_to_png(os.path.join(FIT_DIR, f"{len(fit_seen):03d}-{fn}.png"))
    except Exception as e:                                          # noqa: BLE001 - a report, never a failure
        _say(f"info: fit check failed: {e}")


def _widest(root, title: str) -> None:
    """Diagnosis for a page that can't get narrow: its innermost widgets that ask for the most width."""
    from plundergear import perf_guard
    found = []
    for w in perf_guard._descendants(root):
        if not w.get_visible() or isinstance(w, (Gtk.ScrolledWindow, Gtk.Viewport, Gtk.Stack)):
            continue
        mw = w.get_preferred_width()[0]
        if mw >= 700:
            kids = [c for c in (w.get_children() if isinstance(w, Gtk.Container) else []) if c.get_visible()]
            if not any(c.get_preferred_width()[0] >= mw - 40 for c in kids):
                found.append((mw, perf_guard._describe(w)[:90]))
    for mw, d in sorted(found, reverse=True)[:4]:
        _say(f"info: wide {title}: {mw} px {d}")


def _close_extra_windows(win) -> List[str]:
    """Windows a click opened (news, log, details ...): drawn once, then closed."""
    out = []
    for top in Gtk.Window.list_toplevels():
        if top is win or not top.get_visible() or top.get_window_type() != Gtk.WindowType.TOPLEVEL:
            continue
        fit_check(top)
        if isinstance(top, Gtk.Dialog):
            top.response(Gtk.ResponseType.CANCEL)
        out.append(top.get_title() or type(top).__name__)
        top.destroy()
    return out


def _button_name(b) -> str:
    from plundergear import perf_guard
    return perf_guard._describe(b)[:70]


def _pump(seconds: float) -> None:
    end = time.monotonic() + seconds
    ctx = GLib.MainContext.default()
    while time.monotonic() < end:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.01)


def _steps(win) -> List[Tuple[str, Callable[[], None], int]]:
    from plundergear import sections
    steps: List[Tuple[str, Callable[[], None], int]] = []

    def appears():
        assert win.get_visible() and win.get_realized(), "the window never appeared"
    steps.append(("window appears", appears, 0))

    for key, title, _sub, _icon, tabs in sections.ITEMS:
        for tkey, ttitle, _pg, _ptab in tabs:
            def go(key=key, tkey=tkey):
                win.goto(key, tkey)
                assert win.section_shown() == key and win.stack.get_visible_child() is win.sections[key].widget, \
                    f"shows {win.section_shown()} / {win.stack.get_visible_child_name()}, not {key}"
                sec = win.sections[key]
                assert sec.tab == tkey, f"tab {sec.tab}, not {tkey}"
                assert sec.widget.get_children(), "the section is empty"
            steps.append((f"open {title}" + (f" > {ttitle}" if ttitle else ""), go, PAGE_MS))

    def back():
        before = win._cur
        win.go_back()
        assert win._cur != before, "the back button did not move"
    steps.append(("back button", back, PAGE_MS))

    def search():
        win.search.set_text("mirror")
        _pump(1.0)
        rows = [r for r in win.hits.get_children() if r.get_visible()]
        assert win.hits_sw.get_visible(), "the hit list did not show"
        assert rows, "no hit for 'mirror'"
        win._search_first(None)
        win.search.set_text("")
    steps.append(("search 'mirror' + first hit", search, 3000))

    def settle():
        _pump(SETTLE_S)                       # the pages' background loads (lists, sensors, updates) finish
    steps.append((f"background loads ({SETTLE_S:.0f} s)", settle, 0))

    for key, title, _sub, _icon, tabs in sections.ITEMS:   # once more, now with everything loaded
        def again(key=key):
            win.goto(key)
            assert win.section_shown() == key and win.stack.get_visible_child() is win.sections[key].widget
        steps.append((f"reopen {title} (loaded)", again, PAGE_MS))

    # performance (perf_guard.py, as PlunderHub's): hovering a button / row must not lay the window out again,
    # a page left alone must not keep repainting - on every tab, with its lists loaded
    if CLICK:
        # every button on every tab pressed once - the dry run holds back what would change the machine,
        # questions are answered Cancel, windows it opens are closed; any Python error fails the tab
        for key, title, _sub, _icon, tabs in sections.ITEMS:
            for tkey, ttitle, _pg, _ptab in tabs:
                def press_all(key=key, tkey=tkey):
                    from plundergear import perf_guard
                    win.goto(key, tkey)
                    _pump(0.4)
                    root = win.sections[key].widget
                    pressed, problems, done = set(), [], 0

                    def candidates():
                        seen = {}
                        for w in perf_guard._descendants(root):
                            if not isinstance(w, (Gtk.Button, Gtk.Switch)) or not w.get_mapped() \
                                    or not w.is_sensitive() or "tab-chip" in w.get_style_context().list_classes() \
                                    or w.get_ancestor(Gtk.ComboBox):      # its list needs a real click (GTK warns)
                                continue
                            name = _button_name(w)
                            seen[name] = seen.get(name, 0) + 1
                            yield (name, seen[name]), w
                    while done < CLICK_MAX:
                        nxt = next(((k, w) for k, w in candidates() if k not in pressed), None)
                        if nxt is None:
                            break
                        (name, nth), w = nxt
                        pressed.add((name, nth))
                        del errors[:]
                        if isinstance(w, Gtk.Switch):
                            w.set_active(not w.get_active())
                        else:
                            w.clicked()
                        _pump(0.35)
                        _close_extra_windows(win)
                        done += 1
                        if errors:
                            problems.append(f"'{name}': " + errors[-1].splitlines()[-1])
                        if win._cur != (key, tkey):
                            win.goto(key, tkey)
                            _pump(0.2)
                        if key == "programs" and win.cargo.stack.get_visible_child_name() != "home":
                            win.cargo.go_back()
                            _pump(0.2)
                    del errors[:]
                    _say(f"info: {done} pressed: " + ", ".join(sorted(n for n, _i in pressed))[:900])
                    assert not problems, "Python error after pressing:\n" + "\n".join(problems)
                steps.append(("press every button: " + title + (f" > {ttitle}" if ttitle else ""), press_all, 0))

        # small screens (user 12-06): the windows no tab button opens - welcome tour (every page), bug report,
        # the first start's language window; and the main window on every tab
        def other_windows():
            from plundergear import bug_report, language_window, welcome
            w = welcome.Welcome(win, False)
            w.d.show_all()
            w._update()
            for i in range(w.n):
                w.stack.set_transition_type(Gtk.StackTransitionType.NONE)
                w.go(i)
                _pump(0.3)
                fit_check(w.d, f"welcome page {i + 1}")
            w.d.destroy()
            bug_report.show(win)
            _pump(0.3)
            _close_extra_windows(win)
            language_window.run()
            for key, title, _sub, _icon, tabs in sections.ITEMS:
                for tkey, ttitle, _pg, _ptab in tabs:
                    win.goto(key, tkey)
                    _pump(0.3)
                    fit_check(win, f"main window: {title}" + (f" > {ttitle}" if ttitle else ""))
                    _widest(win.sections[key].widget, title)
        steps.append(("windows on a small screen", other_windows, 0))

    # Drives (12-17 redesign): the Boot stick view and every tool's own window - opens, fits the screen,
    # stays calm (hover / idle), closes
    def drive_tools_step():
        from plundergear import drive_tools, perf_guard as pg
        win.goto("drives", "overview")
        _pump(3.0)
        dp = win.drivespg
        dp.show_stick()
        _pump(0.5)
        problems = []
        for k in drive_tools.TOOLS:
            if k == "sectors":                     # its own window, checked by its own steps
                continue
            del errors[:]
            drive_tools.open_tool(k, win, dp)
            _pump(0.8)
            t = drive_tools.OPEN.get(k)
            if t is None:
                problems.append(f"{k}: no window")
                continue
            try:
                fit_check(t, f"drive tool: {k}")
                pg.settle(t, 3, 600)
                pg.assert_calm(t, f"drive tool: {k}")
            except AssertionError as e:
                problems.append(f"{k}: {e}")
            if errors:
                problems.append(f"{k}: " + errors[-1].splitlines()[-1])
            t.destroy()
            _pump(0.2)
        # the copy windows change most: a drive picked (the targets appear), the progress, the result - each stage
        # must fit too, and the window must shrink back after a long stage (GTK3 alone never shrinks; user 12-17)
        import types
        for k in ("clone", "restore"):
            drive_tools.open_tool(k, win, dp)
            _pump(0.8)
            t = drive_tools.OPEN.get(k)
            src = next((d for d in dp.disks if not drive_tools.copy_block(d)), None)
            if k == "clone" and src is not None:
                t.src = src.path
                t.dst = next((d.path for d in dp.disks if d.path != src.path and not d.system), None)
                t.redraw()
                _pump(0.8)
                try:
                    fit_check(t, "drive tool: clone, drives picked")
                except AssertionError as e:
                    problems.append(f"clone picked: {e}")
            tall = t.get_allocated_height()
            job = types.SimpleNamespace(state="running", frac=0.4, step_text="Copying {0}", message="", result="")
            t.follow(job)
            _pump(0.8)
            try:
                fit_check(t, f"drive tool: {k}, running")
            except AssertionError as e:
                problems.append(f"{k} running: {e}")
            t.job = None
            t.result(True, "/dev/sdx is a copy of /dev/sdy that starts by itself (GRUB on it). Turn the computer off, "
                           "then swap the drives or put the new one first in the firmware's boot order.")
            _pump(1.0)
            try:
                fit_check(t, f"drive tool: {k}, done")
            except AssertionError as e:
                problems.append(f"{k} done: {e}")
            h, want = t.get_allocated_height(), t.get_preferred_height()[1]
            _say(f"info: {k}: {tall} px with the drives, {h} px with the result (it asks for {want})")
            if h > want + 60:
                problems.append(f"{k}: the result stands in a {h} px window - it asks for {want} (no shrink back)")
            t.destroy()
            _pump(0.2)
        dp.go("overview")
        assert not problems, "\n".join(problems)
    steps.append(("drive tool windows", drive_tools_step, 0))

    from plundergear import perf_guard
    if os.environ.get("PLUNDERGEAR_SELFTEST_WHO"):       # diagnosis: who keeps drawing on each item
        for key, title, *_r in sections.ITEMS:
            def who(key=key, title=title):
                win.goto(key)
                perf_guard.settle(win, 3, 600)
                _pump(0.5)
                _say(f"who paints on {title}:\n" + "\n".join("      " + x for x in perf_guard.who_paints(win)))
                if key == "deck":
                    before = {k: v["calls"] for k, v in ticks.items()}
                    _pump(1.0)
                    _say("tick callbacks (calls in 1 s):\n" + "\n".join(
                        f"      {v['calls'] - before.get(k, 0):4d} {v['widget']}  {k}" for k, v in ticks.items()))
                    _say("who ticks:\n" + "\n".join("      " + x for x in perf_guard.who_ticks(win)))
            steps.append((f"who paints: {title}", who, 0))
    if os.environ.get("PLUNDERGEAR_SELFTEST_PERF", "1") != "0":
        for key, title, _sub, _icon, tabs in sections.ITEMS:
            for tkey, ttitle, _pg, _ptab in tabs:
                def calm(key=key, tkey=tkey, what=title + (f" > {ttitle}" if ttitle else "")):
                    win.goto(key, tkey)
                    perf_guard.settle(win, 3, 600)
                    # Deck's live values (1 s) relayout on their own: paused, so a slow machine's update landing
                    # in a hover's two frames isn't taken for the hover's (EOS / Arch VMs, 12-05)
                    live = key == "deck" and getattr(win.deck, "_timer", 0)
                    if live:
                        win.deck._stop()
                    try:
                        perf_guard.assert_calm(win, what, root=win.sections[key].widget)
                    finally:
                        if live:
                            win.deck._start()
                steps.append(("performance: " + title + (f" > {ttitle}" if ttitle else ""), calm, 0))
    return steps


def start(app, win) -> None:
    """Runs the steps one by one from the main loop, then quits the app."""
    from plundergear import dryrun
    assert dryrun.ON, "self-test without PLUNDERGEAR_DRYRUN refused"
    steps = _steps(win)
    only = os.environ.get("PLUNDERGEAR_SELFTEST_ONLY")     # dev aid: only the steps whose name holds this
    if only:
        steps = [st for st in steps if st[0] == "window appears" or only in st[0]]
    only = os.environ.get("PLUNDERGEAR_SELFTEST_ONLY", "")       # diagnosis: only the steps whose name has this
    if only:
        steps = [st for st in steps if only in st[0] or st[0].startswith("background")]
    _say(f"{len(steps)} steps")

    stalls = []                       # (step, ms, commands the UI thread started meanwhile, where it was)
    cur = {"step": "start", "t": time.monotonic()}
    import collections
    recent = collections.deque(maxlen=400)       # (when, where the UI thread was) - every 50 ms

    def watchdog():
        now = time.monotonic()
        gap = (now - cur["t"]) * 1000
        if gap > STALL_MS:
            cmds = [c for t, c in dryrun.main_spawns if cur["t"] <= t <= now]
            where = collections.Counter(w for t, w in list(recent) if cur["t"] <= t <= now)
            stalls.append((cur["step"], int(gap), cmds, where.most_common(3)))
        cur["t"] = now
        return True
    GLib.timeout_add(50, watchdog)

    # where the UI thread is, 5 times a second: a too slow step names the place (12-09: Gaming > Proton took 2.9 s
    # once in a cold Manjaro VM and the log could not say why)
    import sys as _sys
    import threading as _th
    main_id = _th.get_ident()
    samples = collections.Counter()

    def sampler():
        n = 0
        while True:
            time.sleep(0.05)
            n += 1
            frames = _sys._current_frames()
            f = frames.get(main_id)
            where = []
            while f is not None and len(where) < 3:
                if "plundergear" in f.f_code.co_filename and "selftest" not in f.f_code.co_filename:
                    where.append(f"{os.path.basename(f.f_code.co_filename)}:{f.f_lineno} {f.f_code.co_name}")
                f = f.f_back
            if where and where[0].startswith("app.py:") and " main" in where[0]:
                # the UI thread waits in its loop: another thread may hold Python's lock - name the busiest one
                for tid, tf in frames.items():
                    if tid == main_id or tf.f_code.co_filename.endswith(("threading.py", "queue.py", "selectors.py")):
                        continue                    # waiting, not working
                    other = []
                    while tf is not None and len(other) < 2:
                        if "plundergear" in tf.f_code.co_filename and "selftest" not in tf.f_code.co_filename:
                            other.append(f"{os.path.basename(tf.f_code.co_filename)}:{tf.f_lineno} {tf.f_code.co_name}")
                        tf = tf.f_back
                    if other:
                        where = ["(UI waits; thread at " + " < ".join(other) + ")"]
                        break
            if where:
                w = " < ".join(where)
                recent.append((time.monotonic(), w))
                if n % 4 == 0:
                    samples[w] += 1
    _th.Thread(target=sampler, daemon=True).start()

    def run_all():
        global exit_code
        for name, fn, limit_ms in steps:
            samples.clear()
            cur["step"], cur["t"] = name, time.monotonic()
            del errors[:]
            t0 = time.monotonic()
            problem = ""
            try:
                fn()
                _pump(0.3)                    # what the step queued (idle callbacks, draws) runs too
            except AssertionError as e:
                problem = str(e) or "assertion failed"
            except Exception:
                problem = traceback.format_exc().rstrip()
            ms = int((time.monotonic() - t0) * 1000) - 300
            if not problem and errors:
                problem = "Python error:\n" + "\n".join(errors)
            if not problem and limit_ms and ms > limit_ms:
                problem = f"too slow: {ms} ms (limit {limit_ms} ms)" + "".join(
                    f"\n  {n * 200} ms at {w}" for w, n in samples.most_common(4))
            if problem:
                failed.append(name)
                _say(f"FAIL {name} ({ms} ms)\n" + "\n".join("    " + ln for ln in problem.splitlines()))
            else:
                _say(f"PASS {name} ({ms} ms)")
        # the UI stood still (no step's own synchronous work counts: the watchdog runs between)
        for step, ms, cmds, where in stalls:
            _say(f"info: UI stood still {ms} ms during '{step}'" + (": " + " | ".join(cmds[:4]) if cmds else "")
                 + "".join(f"\n      {n * 50} ms at {w}" for w, n in where))
        mains = sorted({c for _t, c in dryrun.main_spawns})
        if mains:
            _say(f"info: {len(mains)} different program(s) started from the UI thread:\n" +
                 "\n".join("      " + c for c in mains))
        if dialogs_seen:
            _say(f"info: {len(dialogs_seen)} questions answered Cancel: " + ", ".join(sorted(set(dialogs_seen)))[:600])
        if dryrun.blocked:
            _say(f"info: {len(dryrun.blocked)} program start(s) held back by the dry run (see the record)")
        exit_code = 1 if failed else 0
        _say(("FAILED: " + ", ".join(failed)) if failed else f"ALL {len(steps)} PASSED")
        app.quit()
        return False

    GLib.timeout_add(1500, run_all)          # the first frames drawn
    GLib.timeout_add_seconds(int(os.environ.get("PLUNDERGEAR_SELFTEST_TIMEOUT", "300")), _timeout, app)


def _timeout(app):
    global exit_code
    _say("FAIL timeout - the self-test did not finish")
    exit_code = 2
    app.quit()
    return False


def dialogs_closed() -> None:
    """A modal dialog's own loop would keep the app alive after quit."""
    for top in Gtk.Window.list_toplevels():
        if isinstance(top, Gtk.Dialog) and top.get_visible():
            top.response(Gtk.ResponseType.CANCEL)
