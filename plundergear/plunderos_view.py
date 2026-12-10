"""Desktop > PlunderOS (user 12-04: the old Look tab, redone): one big Storm banner with the PlunderOS name,
"Turn everything on / off" (a turning ship's wheel and a step bar while it works), then every part of the look
as a tile with its own switch. The system parts (login screen, boot menu, boot splash) go in one go, so turning
everything on asks for the password once.

The work itself is look.py / look_root.py; this file is only the view and the order things are done in."""

import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

import cairo  # noqa: E402

from plundergear import theme  # noqa: E402

ASSETS = Path(__file__).resolve().parent / "assets"
HERO_PIC = ASSETS / "wallpaper" / "PlunderGearStorm" / "contents" / "images" / "3440x1440.jpg"   # no words on it
WHEEL_PIC = ASSETS / "boot" / "plymouth" / "wheel.png"
MENU_WHEEL = ASSETS / "look" / "menu-wheel.png"


@dataclass
class Part:
    key: str
    group: str                         # desktop / startup
    icon: str
    title: str
    note: str
    on: Callable[[], bool]
    set: Callable[[bool], str]
    root: str = ""                     # a system part (look_root): done together, one password
    restart: bool = False              # open programs keep the old colours: offer a restart afterwards
    needs: str = ""                    # key of a part that must be on first (glow needs the colours)
    extra: str = ""                    # what the tile shows under the note: swatches / terminals
    pkg_root: Optional[Callable[[bool], str]] = None   # a system part it needs too (a package), '' = none
    avail: Optional[Callable[[], str]] = None   # '' = can be used; else why not (tile inactive, user 12-04)

    def why_not(self) -> str:
        return self.avail() if self.avail else ""


def _str(res) -> str:
    return res if isinstance(res, str) else ""


def parts() -> List[Part]:
    from plundergear import look
    out = [
        Part("colors", "desktop", "preferences-desktop-color", "Colours",
             "Dark teal with a mint accent, like PlunderHub: windows, panel, menus and the GTK apps.",
             look.colors_on, lambda on: _str(look.colors_apply() if on else look.colors_restore()),
             restart=True, extra="swatches"),
        Part("glow", "desktop", "preferences-desktop-effects", "Glowing windows",
             "A soft mint glow round the active window instead of the dark shadow.",
             look.glow_on, look.glow_set, needs="colors"),
        Part("icons", "desktop", "preferences-desktop-icons", "Glowing mint icons",
             "Every one-colour icon in glowing mint. Off: plain white again.",
             look.icons_on, look.icons_set),
        Part("wheel", "desktop", "start-here-kde-symbolic", "Ship's wheel menu",
             "The application menu's button on the panel becomes the glowing ship's wheel.",
             look.menu_wheel_on, look.menu_wheel_set),
        Part("wallpaper", "desktop", "preferences-desktop-wallpaper", "Storm wallpaper",
             "The pirate ship in the mint-lit storm on the desktop and lock screen.",
             look.wallpaper_on, lambda on: _str(look.wallpaper_apply() if on else look.wallpaper_restore())),
    ]
    if look.installed_terminals():
        out.append(Part("terminals", "desktop", "utilities-terminal", "Terminal colours",
                        "The same colours in every terminal, also ones you install later.",
                        look.terminals_on,
                        lambda on: _str(look.terminals_apply() if on else look.terminals_restore()),
                        extra="terminals"))
    out.append(Part("fastfetch", "desktop", "utilities-terminal-symbolic", "Terminal welcome",
                    "A terminal opens with fastfetch and the glowing ship's wheel as its logo (installed if "
                    "missing).", look.fastfetch_on, look.fastfetch_set, pkg_root=look.fastfetch_root))
    out.append(Part("prompt", "desktop", "utilities-terminal-symbolic", "Mint prompt",
                    ("A clear mint prompt in bash, zsh and fish: folder, git branch, red arrow after an error "
                     "(Starship)."), look.prompt_on, look.prompt_set,
                    pkg_root=look.prompt_root))
    out.append(Part("titlebar", "desktop", "preferences-system-windows", "Mint title bar",
                    "The window you work in gets a mint title bar, the others stay dark.",
                    look.titlebar_on, look.titlebar_set, needs="colors"))
    out.append(Part("flatpak", "desktop", "package-x-generic", "Flatpak apps too",
                    "GTK and KDE apps from Flathub follow the colours (after they are opened again).",
                    look.flatpak_on, look.flatpak_set, avail=look.flatpak_here))
    out.append(Part("mangohud", "desktop", "input-gaming", "MangoHud in mint",
                    "The in-game FPS overlay in mint - only its colours change.",
                    look.mangohud_on, look.mangohud_set, avail=look.mangohud_here))
    out.append(Part("ksplash", "startup", "preferences-desktop-plasma-theme", "Plasma splash",
                    "The turning wheel while the desktop loads after you log in.",
                    look.ksplash_on, look.ksplash_set))
    kind = look.login_screen_kind()
    if kind:
        out.append(Part("login", "startup", "system-users", "Login screen",
                        "Storm behind the user list when the PC starts "
                        f"({'Plasma Login' if kind == 'plasmalogin' else 'SDDM'}).",
                        look.login_on, lambda on: look.root_parts([("login", on)]), root="login"))
    if look.grub_here():
        out.append(Part("bootmenu", "startup", "system-reboot", "Boot menu",
                        "GRUB on Storm, the chosen line a glowing mint bar.",
                        look.grub_on, look.grub_set, root="grub"))
    elif look.limine_here():
        out.append(Part("bootmenu", "startup", "system-reboot", "Boot menu",
                        "Limine on Storm with PlunderOS above it, in the glowing mint.",
                        look.limine_on, look.limine_set, root="limine"))
    out.append(Part("splash", "startup", "system-run", "Boot splash",
                    "A turning ship's wheel while Linux starts (Plymouth). Takes a minute to set up.",
                    look.splash_on, look.splash_set, root="splash"))
    return out


# ---------------------------------------------------------------- cached pictures (drawn once per size)
_SURF: Dict[tuple, cairo.ImageSurface] = {}
_PB: Dict[str, GdkPixbuf.Pixbuf] = {}


def _surface(path: Path, w: int, h: int, cover: bool) -> Optional[cairo.ImageSurface]:
    """The picture as a cairo surface of exactly w x h (cover: filled and cropped, else fitted)."""
    key = (str(path), w, h, cover)
    if key in _SURF:
        return _SURF[key]
    try:
        pb = _PB.get(str(path)) or GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 2000, 2000, True)
        _PB[str(path)] = pb               # decoded once (a 3440 px JPEG), scaled per size
    except Exception:
        _SURF[key] = None
        return None
    pw, ph = pb.get_width(), pb.get_height()
    k = max(w / pw, h / ph) if cover else min(w / pw, h / ph)
    sw, sh = max(1, round(pw * k)), max(1, round(ph * k))
    pb = pb.scale_simple(sw, sh, GdkPixbuf.InterpType.HYPER)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    Gdk.cairo_set_source_pixbuf(cr, pb, (w - sw) / 2, (h - sh) * (0.35 if cover else 0.5))
    cr.paint()
    if len(_SURF) > 12:
        _SURF.clear()
    _SURF[key] = surf
    return surf


def _rgb(h: str):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _round(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _label(text, css="", wrap=False, xalign=0.0):
    lbl = Gtk.Label(label=text, xalign=xalign)
    if css:
        for c in css.split():
            lbl.get_style_context().add_class(c)
    if wrap:
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lbl


def _button(text, css, cb, sensitive=True):
    b = Gtk.Button(label=text)
    b.get_style_context().add_class(css)
    b.set_sensitive(sensitive)
    # after the click, never inside it: the callback rebuilds the box this button sits in
    b.connect("clicked", lambda *_: GLib.idle_add(lambda: cb() and False))
    return b


class PlunderOSView:
    """Built into the Desktop page's body each time the tab is shown; the running job lives on the page."""

    def __init__(self, page):
        self.page = page
        self.w: Dict[str, Gtk.Widget] = {}
        self.spins: Dict[str, Gtk.Spinner] = {}
        self.tiles: Dict[str, tuple] = {}        # key -> (box, switch, its handler, status label)
        self.tick_id = 0
        self.t0 = time.monotonic()

    # ------------------------------------------------------------ state kept on the page across rebuilds
    @property
    def job(self) -> Optional[dict]:
        return getattr(self.page, "os_job", None)

    def build(self, body: Gtk.Box):
        self.parts = parts()
        self.on = {p.key: bool(p.on()) for p in self.parts}
        self.usable = [p.key for p in self.parts if not p.why_not() or self.on[p.key]]
        body.pack_start(self._hero(), False, False, 0)
        notice = getattr(self.page, "os_notice", None)
        if notice:
            body.pack_start(self._notice(*notice), False, False, 0)
        for group, title, sub in (("desktop", "DESKTOP", "What you see every day"),
                                  ("startup", "START-UP", ("Boot menu, boot splash and login screen ask for your "
                                                           "password (once when you turn everything on)"))):
            ps = [p for p in self.parts if p.group == group]
            if not ps:
                continue
            head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head.set_margin_top(10)
            head.pack_start(_label(title, "os-section"), False, False, 0)
            head.pack_start(_label(sub, "card-note", wrap=True), False, False, 0)
            body.pack_start(head, False, False, 0)
            grid = Gtk.Grid()
            grid.set_column_spacing(14)
            grid.set_row_spacing(14)
            grid.set_column_homogeneous(True)
            for i, p in enumerate(ps):
                grid.attach(self._tile(p), i % 2, i // 2, 1, 1)
            if len(ps) == 1:
                grid.attach(Gtk.Box(), 1, 0, 1, 1)
            body.pack_start(grid, False, False, 0)
        if self.job:
            self._start_ticks()
        self._refresh()

    # ------------------------------------------------------------ the banner
    def _hero(self) -> Gtk.Widget:
        ov = Gtk.Overlay()
        ov.set_size_request(-1, 300)
        ov.get_style_context().add_class("os-hero")
        bg = Gtk.DrawingArea()
        bg.connect("draw", self._draw_hero)
        ov.add(bg)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(30)
        box.pack_start(_label("DESKTOP THEME  ·  KDE PLASMA", "os-kicker"), False, False, 0)

        brand = Gtk.Box(spacing=18)
        brand.set_margin_top(14)
        wheel = Gtk.DrawingArea()
        wheel.set_size_request(84, 84)
        wheel.set_valign(Gtk.Align.CENTER)
        wheel.connect("draw", self._draw_wheel)
        self.w["wheel"] = wheel
        brand.pack_start(wheel, False, False, 0)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        words.set_valign(Gtk.Align.CENTER)
        name = Gtk.Label(xalign=0)
        name.set_markup('<span>Plunder</span><span foreground="{}">OS</span>'.format(theme.P["accent"]))
        name.get_style_context().add_class("os-word")
        words.pack_start(name, False, False, 0)
        words.pack_start(_label("Hoist the colours!", "os-sub"),
                         False, False, 0)
        brand.pack_start(words, False, False, 0)
        box.pack_start(brand, False, False, 0)

        foot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        foot.set_valign(Gtk.Align.END)
        status = _label("", "os-status")
        status.set_ellipsize(Pango.EllipsizeMode.END)
        self.w["status"] = status
        foot.pack_start(status, False, False, 0)
        bar = Gtk.DrawingArea()
        bar.set_size_request(420, 8)
        bar.set_halign(Gtk.Align.START)
        bar.connect("draw", self._draw_bar)
        self.w["bar"] = bar
        foot.pack_start(bar, False, False, 0)
        row = Gtk.Box(spacing=10)
        row.set_margin_top(6)
        all_on = _button("Turn everything on", "accent", lambda: self.run_all(True))
        all_off = _button("Turn everything off", "chip", lambda: self.run_all(False))
        self.w["all_on"], self.w["all_off"] = all_on, all_off
        row.pack_start(all_on, False, False, 0)
        row.pack_start(all_off, False, False, 0)
        foot.pack_start(row, False, False, 0)
        box.pack_end(foot, True, True, 0)
        ov.add_overlay(box)
        return ov

    def _draw_hero(self, w, cr):
        width, height = w.get_allocated_width(), w.get_allocated_height()
        r = 18
        _round(cr, 0, 0, width, height, r)
        cr.save()
        cr.clip()
        surf = _surface(HERO_PIC, width, height, True)
        if surf is not None:
            cr.set_source_surface(surf, 0, 0)
            cr.paint()
        else:
            cr.set_source_rgb(*_rgb(theme.P["bg_raised"]))
            cr.paint()
        # dark on the left (words), the picture shows through on the right
        g = cairo.LinearGradient(0, 0, width, 0)
        br, bgc, bb = _rgb(theme.P["bg"])
        g.add_color_stop_rgba(0.0, br, bgc, bb, 0.94)
        g.add_color_stop_rgba(0.45, br, bgc, bb, 0.72)
        g.add_color_stop_rgba(1.0, br, bgc, bb, 0.05)
        cr.set_source(g)
        cr.paint()
        v = cairo.LinearGradient(0, height * 0.55, 0, height)
        v.add_color_stop_rgba(0, br, bgc, bb, 0)
        v.add_color_stop_rgba(1, br, bgc, bb, 0.6)
        cr.set_source(v)
        cr.paint()
        cr.restore()
        ar, ag, ab = _rgb(theme.P["accent"])
        _round(cr, 0.5, 0.5, width - 1, height - 1, r)
        cr.set_source_rgba(ar, ag, ab, 0.35)
        cr.set_line_width(1)
        cr.stroke()
        return False

    def _draw_wheel(self, w, cr):
        size = min(w.get_allocated_width(), w.get_allocated_height())
        surf = _surface(WHEEL_PIC, size, size, False)
        if surf is None:
            return False
        cr.translate(size / 2, size / 2)
        if self.job:      # turning while it works, a slow sway when it's done
            cr.rotate((time.monotonic() - self.t0) * 2.4)
        cr.translate(-size / 2, -size / 2)
        cr.set_source_surface(surf, 0, 0)
        cr.paint_with_alpha(1.0 if (self.job or any(self.on.values())) else 0.55)
        return False

    def _draw_bar(self, w, cr):
        width, height = w.get_allocated_width(), w.get_allocated_height()
        job = self.job
        if job:
            n = len(job["steps"])
            done = job["done"]
            cur = set(job["current"])
        else:
            n = len(self.parts)
            done = sum(self.on.values())
            cur = set()
        n = max(n, 1)
        gap = 5
        seg = (width - gap * (n - 1)) / n
        ar, ag, ab = _rgb(theme.P["accent"])
        pulse = 0.45 + 0.4 * (0.5 + 0.5 * math.sin((time.monotonic() - self.t0) * 6))
        for i in range(n):
            x = i * (seg + gap)
            _round(cr, x, 0, seg, height, height / 2)
            if i < done:
                cr.set_source_rgb(ar, ag, ab)
            elif job and i in cur:
                cr.set_source_rgba(ar, ag, ab, pulse)
            else:
                cr.set_source_rgba(1, 1, 1, 0.12)
            cr.fill()
        return False

    # ------------------------------------------------------------ tiles
    def _tile(self, p: Part) -> Gtk.Widget:
        on = self.on[p.key]
        busy = bool(self.job)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.get_style_context().add_class("os-tile")
        if on:
            box.get_style_context().add_class("os-tile-on")
        top = Gtk.Box(spacing=12)
        img = None
        if p.key == "wheel":
            try:
                img = Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(MENU_WHEEL), 30, 30, True))
            except Exception:
                img = None
        if img is None:
            img = Gtk.Image.new_from_icon_name(p.icon, Gtk.IconSize.DND)
            img.set_pixel_size(30)
        top.pack_start(img, False, False, 0)
        t = _label(p.title, "card-value")
        t.set_ellipsize(Pango.EllipsizeMode.END)
        top.pack_start(t, True, True, 0)
        spin = Gtk.Spinner()
        spin.set_size_request(20, 20)
        spin.set_valign(Gtk.Align.CENTER)            # a 20x20 square, not the row's height (a squeezed wheel)
        spin.set_no_show_all(True)
        self.spins[p.key] = spin
        top.pack_start(spin, False, False, 0)
        sw = Gtk.Switch()
        sw.set_active(on)
        sw.set_valign(Gtk.Align.CENTER)
        blocked = p.needs and not self.on.get(p.needs)
        why = p.why_not()
        sw.set_sensitive(not busy and not blocked and not why)
        hid = sw.connect("notify::active", lambda s, _p: GLib.idle_add(
            lambda: self._flip(p, s.get_active()) and False))
        top.pack_end(sw, False, False, 0)
        box.pack_start(top, False, False, 0)
        note = _label(p.note + (" Needs Colours on." if blocked else ""), "card-note", wrap=True)
        if why:
            box.get_style_context().add_class("os-tile-off")
        note.set_max_width_chars(30)
        note.set_lines(2)
        note.set_ellipsize(Pango.EllipsizeMode.END)
        note.set_yalign(0.0)
        note.set_size_request(-1, 38)
        box.pack_start(note, True, True, 0)
        foot = Gtk.Box(spacing=10)
        status = _label(why if why else "● On" if on else "○ Off", "rig-where" if on else "rig-off")
        foot.pack_start(status, False, False, 0)
        self.tiles[p.key] = (box, sw, hid, status)
        if p.extra == "swatches":
            sw_ = Gtk.DrawingArea()
            sw_.set_size_request(6 * 22, 16)
            sw_.connect("draw", self._draw_swatches)
            foot.pack_end(sw_, False, False, 0)
        elif p.extra == "terminals":
            from plundergear import look
            names = ", ".join(t.name for t in look.installed_terminals())
            lbl = _label(names, "card-note")
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_tooltip_text(names)
            foot.pack_end(lbl, True, True, 0)
            lbl.set_xalign(1.0)
        box.pack_end(foot, False, False, 0)
        return box

    @staticmethod
    def _draw_swatches(w, cr):
        from plundergear import look
        h = w.get_allocated_height()
        for i, key in enumerate(("bg", "bg_alt", "bg_raised", "accent", "fg", "fg_dim")):
            cr.arc(i * 22 + h / 2, h / 2, h / 2 - 1, 0, 2 * math.pi)
            cr.set_source_rgb(*_rgb(look.PAL[key]))
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.18)
            cr.set_line_width(1)
            cr.stroke()
        return False

    def _notice(self, kind: str, text: str) -> Gtk.Widget:
        c = Gtk.Box(spacing=12)
        c.get_style_context().add_class("card")
        if kind == "warn":
            c.get_style_context().add_class("os-warn")
        c.pack_start(_label(text, "card-note", wrap=True), True, True, 0)
        if kind == "reopen":
            c.pack_start(_button("Reopen it" if len(getattr(self.page, "os_reopen", [])) == 1 else "Reopen them",
                                 "accent", self._reopen), False, False, 0)
        c.pack_start(_button("Later" if kind == "reopen" else "OK", "chip", self._notice_off), False, False, 0)
        return c

    def _notice_off(self):
        self.page.os_notice = None
        self.page.show_tab("look")

    def _reopen(self):
        from plundergear import look
        apps = getattr(self.page, "os_reopen", [])
        self.page.os_notice = ("info", "Reopening " + ", ".join(a["name"] for a in apps) + "…")
        self.page.show_tab("look")

        def work():
            err = look.reopen_apps(apps)
            GLib.idle_add(done, err)

        def done(err):
            self.page.os_reopen = []
            self.page.os_notice = ("warn", err) if err else None
            if self.page.tab == "look":
                self.page.show_tab("look")
            return False
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ live bits (no rebuild while it works)
    def _refresh(self):
        job = self.job
        st = self.w.get("status")
        if st is not None:
            if job:
                names = ", ".join(p.title for p in self.parts if p.key in job["current_keys"]) or "…"
                verb = "Turning on" if job["want"] else "Turning off"
                if job.get("root_now"):
                    verb += " (your password once)"
                done, total = job["done"], len(job["steps"])
                st.set_text(f"{verb}: {names}  ·  {done} of {total}")
            else:
                n_on, n = sum(self.on.values()), len(self.usable)
                st.set_text("Everything is on" if n_on == n else "Not in use yet" if not n_on
                            else f"{n_on} of {n} parts on")
        for k, spin in self.spins.items():
            if job and k in job["current_keys"]:
                spin.show()
                spin.start()
            else:
                spin.stop()
                spin.hide()
        n_on = sum(self.on.values())
        if "all_on" in self.w:
            self.w["all_on"].set_sensitive(not job and n_on < len(self.usable))
            self.w["all_off"].set_sensitive(not job and n_on > 0)
        for k in ("bar", "wheel"):
            if k in self.w:
                self.w[k].queue_draw()

    def mark(self, keys):
        """Parts just done: their tiles show the new state at once (not only when everything is through)."""
        keys = set(keys) | ({p.key for p in self.parts if p.needs in keys})   # the glow goes with the colours
        for p in self.parts:
            if p.key not in keys or p.key not in self.tiles:
                continue
            on = bool(p.on())
            self.on[p.key] = on
            box, sw, hid, status = self.tiles[p.key]
            sw.handler_block(hid)
            sw.set_active(on)
            sw.handler_unblock(hid)
            ctx = box.get_style_context()
            (ctx.add_class if on else ctx.remove_class)("os-tile-on")
            status.set_text("● On" if on else "○ Off")
            sctx = status.get_style_context()
            sctx.remove_class("rig-where" if not on else "rig-off")
            sctx.add_class("rig-where" if on else "rig-off")

    def _start_ticks(self):
        wheel = self.w.get("wheel")
        if wheel is None or self.tick_id:
            return

        def tick(widget, _clock):
            if not self.job or widget.get_parent() is None:
                self.tick_id = 0
                widget.queue_draw()
                return GLib.SOURCE_REMOVE
            widget.queue_draw()          # only the wheel and the bar repaint (small areas)
            bar = self.w.get("bar")
            if bar is not None:
                bar.queue_draw()
            return GLib.SOURCE_CONTINUE
        self.tick_id = wheel.add_tick_callback(tick)

    # ------------------------------------------------------------ doing it
    def _flip(self, p: Part, want: bool):
        if self.job or want == bool(p.on()):
            return
        # a colour or picture of the desktop is one click back; what the computer starts with is asked first
        if p.root and not self._ask([(p, want)], want):
            self.page.show_tab("look")          # the switch back
            return
        self._run([(p, want)], want)

    def _ask(self, steps, want: bool) -> bool:
        """What goes on / off, before it starts (user 12-07)."""
        from plundergear import exact, icons, plan_dialog
        ps = [p for p, _w in steps]

        def pic(p):
            return icons.ICON_MAP.get(p.icon, "palette")
        pkgs = [n for n in (p.pkg_root(want) for p in ps if p.pkg_root) if n]

        def work():
            groups = []
            mine = [p for p in ps if not p.root]
            if mine:
                groups.append(("Desktop", [("note", "Changes your own KDE and program settings. The old ones are kept "
                                            "and come back when you turn it off.", [])]))
            for name in pkgs:
                steps_ = exact.look(name, want)
                if steps_:
                    groups.append((name, steps_))
            for p in ps:
                if p.root:
                    groups.append((p.title if len(ps) > 1 else "", exact.look(p.root, want)))
            return groups
        top = self.page.widget.get_toplevel()
        ok = "Turn on" if want else "Turn off"
        notes = [("key-round", "Asks for your password once.")] if pkgs or any(p.root for p in ps) else []
        if len(ps) == 1:
            p = ps[0]
            return plan_dialog.ask(top, f"Turn on “{p.title}”?" if want else f"Turn off “{p.title}”?", ok,
                                   text=p.note if want else "It goes back to how it was.", icon=pic(p), notes=notes, exact=work)
        tiles = [plan_dialog.Tile(pic(p), p.title, p.note if want else "") for p in ps]
        return plan_dialog.ask(top, "Turn on the PlunderOS look?" if want else "Turn off the PlunderOS look?", ok,
                               text="" if want else "All of these go back to how they were.", tiles=tiles, notes=notes, exact=work)

    def run_all(self, want: bool):
        if self.job:
            return
        ps = parts()
        if want:
            steps = [(p, True) for p in ps if not p.on() and not p.why_not()]
        else:
            colors_going = any(p.key == "colors" and p.on() for p in ps)
            # the colours' restore puts the old shadow back too
            steps = [(p, False) for p in ps if p.on() and not (p.key == "glow" and colors_going)]
        if steps and self._ask(steps, want):
            self._run(steps, want)

    def _run(self, steps, want: bool):
        page = self.page
        page.os_notice = None
        page.os_job = {"steps": steps, "want": want, "done": 0, "current": [], "current_keys": set(),
                       "root_now": False}
        page.show_tab("look")             # rebuilt: switches off, the wheel turns
        errors: List[str] = []
        restart = [False]

        def show(idx: List[int], keys, root_now):
            job = page.os_job
            if job is None:
                return False
            job["current"], job["current_keys"], job["root_now"] = idx, set(keys), root_now
            view = getattr(page, "os_view", None)
            if view is not None and page.tab == "look":
                view._refresh()
            return False

        def step_done(n):
            if page.os_job is not None:
                keys = page.os_job["current_keys"]
                page.os_job["done"] = n
                page.os_job["current_keys"] = set()
                view = getattr(page, "os_view", None)
                if view is not None and page.tab == "look":
                    view.mark(keys)
                    view._refresh()
            return False

        # packages some parts need (fastfetch): with the system parts, under the same password
        pkgs = []
        for p, w in steps:
            name = p.pkg_root(w) if p.pkg_root else ""
            if name:
                pkgs.append((p, name, w))

        def run_pkgs(extra_title=""):
            if not pkgs:
                return
            from plundergear import look
            try:
                err = look.root_parts([(n, w) for _p, n, w in pkgs])
            except Exception as e:      # noqa: BLE001
                err = str(e)
            if err:
                errors.append(f"{', '.join(p.title for p, _n, _w in pkgs)}: {err}")
            pkgs.clear()

        def work():
            i = 0
            while i < len(steps):
                p, w = steps[i]
                if p.root:               # every system part left: one password
                    group = [(j, q, x) for j, (q, x) in enumerate(steps) if j >= i and q.root]
                    GLib.idle_add(show, [j for j, _q, _x in group], [q.key for _j, q, _x in group], True)
                    try:
                        from plundergear import look
                        err = look.root_parts([(q.root, x) for _j, q, x in group] +
                                              [(n, x) for _p, n, x in pkgs])
                        pkgs.clear()
                    except Exception as e:      # noqa: BLE001 - shown to the user
                        err = str(e)
                    if err:
                        errors.append(f"{', '.join(q.title for _j, q, _x in group)}: {err}")
                    rest = [s for j, s in enumerate(steps) if j >= i and not s[0].root]
                    steps[i:] = [(q, x) for _j, q, x in group] + rest
                    i += len(group)
                    GLib.idle_add(step_done, i)
                    continue
                GLib.idle_add(show, [i], [p.key], False)
                if p.needs and w and not any(q.on() for q in parts() if q.key == p.needs):
                    errors.append(f"{p.title}: needs Colours on first")
                elif w != bool(p.on()):
                    try:
                        err = _str(p.set(w))
                    except Exception as e:      # noqa: BLE001
                        err = str(e)
                    if err:
                        errors.append(f"{p.title}: {err}")
                    elif p.restart:
                        restart[0] = True
                i += 1
                GLib.idle_add(step_done, i)
            if pkgs:                     # no system part in this run (one switch): the package on its own
                GLib.idle_add(show, [len(steps) - 1], [p.key for p, _n, _w in pkgs], True)
                run_pkgs()
            GLib.idle_add(finish)

        def finish():
            page.os_job = None
            if errors:
                page.os_notice = ("warn", "Not everything went: " + " · ".join(errors))
            elif restart[0]:
                # everything else takes the colours at once; only GTK4 programs need opening again
                from plundergear import look
                apps = look.stale_colour_apps()
                if apps:
                    page.os_reopen = apps
                    names = ", ".join(a["name"] for a in apps)
                    page.os_notice = ("reopen", f"{names} still {'has' if len(apps) == 1 else 'have'} the old "
                                      "colours - such programs read them only when they start.")
            if page.tab == "look":
                page.show_tab("look")
            return False
        threading.Thread(target=work, daemon=True).start()
