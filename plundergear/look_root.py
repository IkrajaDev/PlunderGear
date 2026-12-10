# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Desktop > Look, the system part (run as root by root_helper "look-apply PLANFILE"): the login screen.

The plan only says on or off; every file and value is fixed here. Before the first change each file is kept
(a missing one is noted as missing) in /var/lib/plundergear/look; "off" puts them back exactly and removes the
wallpaper copy. Login screens:
- Plasma Login Manager (Plasma 6.6+, EndeavourOS and others): /etc/plasmalogin.conf, [Greeter] wallpaper
- SDDM with the Breeze theme (the KDE default elsewhere): the theme's theme.conf.user background

Also the GRUB theme (/boot/grub/themes/plundergear + GRUB_THEME) and the boot splash (Plymouth: installed when
missing, its theme, the initramfs hook or dracut module, 'quiet splash' on the kernel command line).

Plan file: /run/user/<uid>/plundergear-look-<stamp>.json = {"uid": n, "part": "login"|"grub"|"splash", "on": bool}"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys

STATE_DIR = "/var/lib/plundergear/look"
STATE = STATE_DIR + "/state.json"
WALL_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "wallpaper", "PlunderGearStorm")
# not in /usr/share/wallpapers: System Settings would list Storm twice (with the user's own copy)
WALL_DST = "/usr/share/plundergear/login/PlunderGearStorm"
OLD_WALL_DST = "/usr/share/wallpapers/PlunderGearStorm"      # where the first version put it
PLASMALOGIN_CONF = "/etc/plasmalogin.conf"
SDDM_BREEZE = "/usr/share/sddm/themes/breeze"
SDDM_USER = SDDM_BREEZE + "/theme.conf.user"
SDDM_PICTURE = WALL_DST + "/contents/images/3840x2160.jpg"


def say(text: str):
    print(text, flush=True)


def has_plasmalogin() -> bool:
    return any(os.path.exists(p) for p in ("/usr/bin/plasma-login-wallpaper", "/usr/lib/plasmalogin-helper",
                                           "/usr/lib/systemd/system/plasmalogin.service"))


def sddm_theme() -> str:
    """The SDDM theme in use ('' = SDDM's default, which on Plasma is Breeze)."""
    cur = ""
    files = ["/etc/sddm.conf"]
    for d in ("/usr/lib/sddm/sddm.conf.d", "/etc/sddm.conf.d"):
        try:
            files += sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".conf"))
        except OSError:
            pass
    for f in files:
        sec = ""
        for line in _read(f).splitlines():
            s = line.strip()
            if s.startswith("["):
                sec = s
            elif sec == "[Theme]" and re.match(r"Current\s*=", s):
                cur = s.split("=", 1)[1].strip()
    return cur


def has_sddm_breeze() -> bool:
    return os.path.exists("/usr/bin/sddm") and os.path.isdir(SDDM_BREEZE) and sddm_theme() in ("", "breeze")


def _read(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _state() -> dict:
    try:
        return json.loads(_read(STATE) or "{}")
    except ValueError:
        return {}


def _save(st: dict):
    os.makedirs(STATE_DIR, mode=0o755, exist_ok=True)
    with open(STATE + ".tmp", "w") as f:
        json.dump(st, f, indent=1)
    os.replace(STATE + ".tmp", STATE)


def _keep(st: dict, part: str, path: str):
    """Keep path as it was before PlunderGear's first change for this part (missing = noted as missing)."""
    files = st.setdefault(part, {}).setdefault("files", {})
    if path in files:
        return
    if os.path.isfile(path):
        os.makedirs(STATE_DIR, mode=0o755, exist_ok=True)
        dst = os.path.join(STATE_DIR, f"{part}-{len(files)}-" + os.path.basename(path))
        shutil.copy2(path, dst)
        files[path] = dst
    else:
        files[path] = ""
    _save(st)


def _put_back(st: dict, part: str):
    for path, kept in st.get(part, {}).get("files", {}).items():
        try:
            if kept and os.path.isfile(kept):
                shutil.copy2(kept, path)
                os.remove(kept)
            elif not kept and os.path.exists(path):
                os.remove(path)
        except OSError as e:
            say(f"{path}: {e}")


def _write(path: str, text: str):
    tmp = path + ".plundergear-tmp"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


LOGIN_KEYS = {
    PLASMALOGIN_CONF: [("Greeter", "WallpaperPluginId", "org.kde.image"),
                       ("Greeter][Wallpaper][org.kde.image][General", "Image", "file://" + WALL_DST + "/")],
    SDDM_USER: [("General", "background", SDDM_PICTURE), ("General", "type", "image")],
}


def ini_get(text: str, section: str, key: str):
    """The value of key in [section], None when it isn't there."""
    in_sec = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            in_sec = s[1:-1] == section
        elif in_sec:
            m = re.match(rf"^{re.escape(key)}\s*=(.*)$", s)
            if m:
                return m.group(1).strip()
    return None


def ini_del(text: str, section: str, key: str) -> str:
    out, in_sec = [], False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            in_sec = s[1:-1] == section
        elif in_sec and re.match(rf"^{re.escape(key)}\s*=", s):
            continue
        out.append(line)
    # the section left with nothing in it goes too (with the blank line before it)
    for i, line in enumerate(out):
        if line.strip() == f"[{section}]":
            j = i + 1
            while j < len(out) and not out[j].strip():
                j += 1
            if j == len(out) or (out[j].strip().startswith("[") and out[j].strip().endswith("]")):
                start = i - 1 if i > 0 and not out[i - 1].strip() else i
                out = out[:start] + out[j:]
            break
    return "\n".join(out) + ("\n" if out else "")


def _login_key_keep(st: dict, path: str, sec: str, key: str, text: str):
    """The value before Look's first change (None = the key wasn't there) - kept once."""
    keys = st.setdefault("login", {}).setdefault("keys", {}).setdefault(path, {})
    sk = f"{sec}\n{key}"
    if sk not in keys:
        keys[sk] = ini_get(text, sec, key)
        _save(st)


def ini_set(text: str, section: str, key: str, value: str) -> str:
    """key=value in [section] (KConfig nested groups are one header: [A][B][C])."""
    out, in_sec, done, seen = [], False, False, False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_sec and not done:
                out.append(f"{key}={value}")
                done = True
            in_sec = s[1:-1] == section
            seen = seen or in_sec
        elif in_sec and not done and re.match(rf"^{re.escape(key)}\s*=", s):
            out.append(f"{key}={value}")
            done = True
            continue
        out.append(line)
    if in_sec and not done:
        out.append(f"{key}={value}")
    elif not seen:
        if out and out[-1].strip():
            out.append("")
        out += [f"[{section}]", f"{key}={value}"]
    return "\n".join(out) + "\n"


def login_on(st: dict) -> int:
    if not os.path.isdir(WALL_SRC):
        say("The wallpaper pictures are missing from PlunderGear's files.")
        return 1
    shutil.rmtree(OLD_WALL_DST, ignore_errors=True)
    shutil.rmtree(WALL_DST, ignore_errors=True)
    os.makedirs(os.path.dirname(WALL_DST), mode=0o755, exist_ok=True)
    shutil.copytree(WALL_SRC, WALL_DST)
    for root, dirs, files in os.walk(WALL_DST):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(os.path.join(root, f), 0o644)
    done = False
    if has_plasmalogin():
        t = _read(PLASMALOGIN_CONF)
        for sec, key, val in LOGIN_KEYS[PLASMALOGIN_CONF]:
            _login_key_keep(st, PLASMALOGIN_CONF, sec, key, t)
            t = ini_set(t, sec, key, val)
        _write(PLASMALOGIN_CONF, t)
        say("Login screen (Plasma Login): Storm")
        done = True
    if has_sddm_breeze():
        t = _read(SDDM_USER)
        for sec, key, val in LOGIN_KEYS[SDDM_USER]:
            _login_key_keep(st, SDDM_USER, sec, key, t)
            t = ini_set(t, sec, key, val)
        _write(SDDM_USER, t)
        say("Login screen (SDDM Breeze): Storm")
        done = True
    if not done:
        say("No login screen PlunderGear knows (Plasma Login or SDDM with Breeze) was found.")
        return 1
    st.setdefault("login", {})["on"] = True
    _save(st)
    return 0


def login_off(st: dict) -> int:
    # only the keys Look set go back (each to what it was, or out): the whole old file put back would also
    # undo what was changed in it since (auto-login, another setting the desktop's settings wrote)
    # turned on by an older version: it kept the whole file (or noted it as missing) - its keys are worked out
    # from that copy now, so only they go back and the file itself stays (a missing one was deleted whole)
    ls = st.setdefault("login", {})
    files = ls.get("files") or {}
    for path in [p for p in list(files) if p in LOGIN_KEYS and p not in (ls.get("keys") or {})]:
        kept = files.pop(path)
        old = _read(kept) if kept and os.path.isfile(kept) else ""
        ls.setdefault("keys", {})[path] = {f"{sec}\n{key}": ini_get(old, sec, key) for sec, key, _v in LOGIN_KEYS[path]}
        if kept:
            try:
                os.remove(kept)
            except OSError:
                pass
    for path, keys in (st.get("login", {}).get("keys") or {}).items():
        if not os.path.isfile(path):
            continue
        t = _read(path)
        for sk, old in keys.items():
            sec, key = sk.split("\n", 1)
            t = ini_del(t, sec, key) if old is None else ini_set(t, sec, key, old)
        _write(path, t)
    _put_back(st, "login")                   # whole copies kept by an older version
    shutil.rmtree(WALL_DST, ignore_errors=True)
    shutil.rmtree(OLD_WALL_DST, ignore_errors=True)
    try:
        os.rmdir(os.path.dirname(WALL_DST))
        os.rmdir(os.path.dirname(os.path.dirname(WALL_DST)))
    except OSError:
        pass
    st.pop("login", None)
    _save(st)
    say("Login screen: back as it was")
    return 0


# ---------------------------------------------------------------- boot loader + initramfs (shared)
ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin", "LC_ALL": "C", "HOME": "/root"}
GRUB_DEFAULT = "/etc/default/grub"
GRUB_THEME_DIR = "/boot/grub/themes/plundergear"
GRUB_TEXT_PIC = GRUB_THEME_DIR + "/terminal.png"
GRUB_SCRIPT = "/etc/grub.d/06_plundergear"       # right after 00_header: $root is still the theme's drive
GRUB_SCRIPT_TEXT = f"""#!/bin/sh
# PlunderGear (Desktop > Look): the theme's picture behind GRUB's text too, in place of a black box
[ -f {GRUB_TEXT_PIC} ] || exit 0
cat <<EOF
insmod png
if background_image (\\$root)$(grub-mkrelpath {GRUB_TEXT_PIC}); then
  set color_normal=white/black
fi
EOF
"""
BOOT_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "boot")
BOOT_PICTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "boot_picture.py")
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts")


def run(argv) -> int:
    say("$ " + " ".join(argv))
    try:
        p = subprocess.run(argv, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError as e:
        say(str(e))
        return 127
    out = p.stdout.strip()
    if out:
        say(out[-3000:])
    return p.returncode


def _firstaid():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "plundergear_firstaid_root", os.path.join(os.path.dirname(os.path.abspath(__file__)), "firstaid_root.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def bootloader() -> str:
    return _firstaid().bootloader()


def regen_boot():
    _firstaid().regen_boot()


def _copy_tree(src: str, dst: str):
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst)
    for root, dirs, files in os.walk(dst):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(os.path.join(root, f), 0o644)


def _shell_value(text: str, key: str) -> str:
    m = re.search(rf"^{key}=(['\"]?)(.*?)\1\s*$", text, re.M)
    return m.group(2) if m else ""


def _shell_set(text: str, key: str, value: str) -> str:
    """KEY="value": the active line changed, else a new line at the end (commented examples stay as they are)."""
    m = re.search(rf"^{key}=(['\"]?)", text, re.M)
    q = (m.group(1) or '"') if m else '"'          # the file's own quotes stay (EndeavourOS uses '...')
    line = f"{key}={q}{value}{q}"
    if m:
        return re.sub(rf"^{key}=.*$", lambda _m: line, text, count=1, flags=re.M)
    return text.rstrip("\n") + "\n" + line + "\n"


# /etc/default/grub is shared (the GRUB theme and the splash's kernel words): each part keeps and puts back
# only its own lines, never the whole file
def _grub_key_keep(st: dict, part: str, key: str, text: str):
    keys = st.setdefault(part, {}).setdefault("keys", {})
    if key not in keys:
        m = re.search(rf"^{key}=.*$", text, re.M)
        keys[key] = m.group(0) if m else None
        _save(st)


def _grub_keys_back(st: dict, part: str):
    keys = st.get(part, {}).get("keys", {})
    if not keys or not os.path.isfile(GRUB_DEFAULT):
        return
    t = _read(GRUB_DEFAULT)
    for key, old in keys.items():
        if old is None:
            t = re.sub(rf"^{key}=.*\n?", "", t, count=1, flags=re.M)
        elif re.search(rf"^{key}=", t, re.M):
            t = re.sub(rf"^{key}=.*$", lambda _m: old, t, count=1, flags=re.M)
        else:
            t = t.rstrip("\n") + "\n" + old + "\n"
    for line in st.get(part, {}).get("commented", []):     # lines this part had commented out
        t = t.replace("#" + line, line, 1)
    _write(GRUB_DEFAULT, t)


# ---------------------------------------------------------------- GRUB theme
def screen_mode() -> tuple:
    """The tallest connected screen's own mode (w, h) - GRUB is set to it, so its picture is sharp;
    (0, 1080) when unknown."""
    best = (0, 0)
    for st in glob.glob("/sys/class/drm/card*-*/status"):
        if _read(st).strip() != "connected":
            continue
        first = _read(os.path.join(os.path.dirname(st), "modes")).splitlines()[:1]
        m = re.match(r"(\d+)x(\d+)", first[0]) if first else None
        if m and int(m.group(2)) > best[1]:
            best = (int(m.group(1)), int(m.group(2)))
    return best if best[1] else (0, 1080)


def screen_height() -> int:
    return screen_mode()[1]


def _grub_title_place(w: int, h: int) -> tuple:
    """Where the theme puts title.png: (its set of pictures, x, y)."""
    s = h / 1080
    sub = "s1" if h < 1300 else ("s133" if h < 1800 else "s2")
    th = {"s1": 99, "s133": 132, "s2": 197}[sub]
    return sub, w * 7 // 100 + round(6 * s), h * 48 // 100 - (th + round(24 * s) + round(14 * s))


def grub_theme_text(h: int, text_pic: bool = True) -> str:
    """text_pic: GRUB's text window fills the screen, see-through on terminal.png (GRUB_SCRIPT)."""
    s = h / 1080
    sub = "s1" if h < 1300 else ("s133" if h < 1800 else "s2")
    item = round(22 * s)
    pad = round(8 * s)                       # the select pixmap's corner (round 6 + glow 2): drawn round the line
    ih, sp = round(40 * s), 2 * pad + round(4 * s)
    mpad = round(24 * s)                     # the menu box pixmap's corner
    mw = round(600 * s)
    mh = 6 * (ih + sp)
    bh = round(10 * s)
    top = 48                                 # % of the screen: the menu's top; PlunderOS sits above it
    th = {"s1": 99, "s133": 132, "s2": 197}[sub]     # title.png's height in that set (make_boot_theme.py)
    # Unifont: GRUB's own fixed-width font (00_header loads it) - Inter's letters fall apart in the text window
    term = ['terminal-font: "Unifont Regular 16"']
    if text_pic:
        term += ['terminal-left: "0"', 'terminal-top: "0"', 'terminal-width: "100%"', 'terminal-height: "100%"',
                 'terminal-border: "0"']
    else:
        term.append(f'terminal-box: "{sub}/menu_*.png"')
    term = "\n".join(term)
    return f"""# PlunderGear GRUB theme (Desktop > Look) - made for a {h} px high screen
title-text: ""
desktop-image: "background.png"
desktop-image-scale-method: "crop"
desktop-color: "#071a1b"
{term}

+ image {{
    left = 7%+{round(6 * s)}
    top = {top}%-{th + mpad + round(14 * s)}
    file = "{sub}/title.png"
}}

+ boot_menu {{
    left = 7%
    top = {top}%
    width = {mw}
    height = {mh}
    item_font = "Inter Regular {item}"
    selected_item_font = "Inter Bold {item}"
    item_color = "#cfe3de"
    selected_item_color = "#04140f"
    item_height = {ih}
    item_padding = {round(14 * s)}
    item_spacing = {sp}
    icon_width = 0
    icon_height = 0
    item_icon_space = 0
    menu_pixmap_style = "{sub}/menu_*.png"
    selected_item_pixmap_style = "{sub}/select_*.png"
    scrollbar = true
    scrollbar_width = {round(12 * s)}
    scrollbar_thumb = "{sub}/thumb_*.png"
    scrollbar_frame = "{sub}/trough_*.png"
    scrollbar_left_pad = {round(10 * s)}
    scrollbar_right_pad = {round(4 * s)}
}}

+ progress_bar {{
    id = "__timeout__"
    left = 7%
    top = {top}%+{mh + mpad + round(16 * s)}
    width = {mw}
    height = {bh}
    show_text = false
    bar_style = "{sub}/bartrack_*.png"
    highlight_style = "{sub}/bar_*.png"
}}
"""


def grub_on(st: dict) -> int:
    if bootloader() != "grub" or not os.path.isfile(GRUB_DEFAULT):
        say("This PC doesn't start with GRUB.")
        return 1
    src = os.path.join(BOOT_SRC, "grub")
    if not os.path.isdir(src):
        say("The GRUB theme pictures are missing from PlunderGear's files.")
        return 1
    _copy_tree(src, GRUB_THEME_DIR)
    w, h = screen_mode()
    s = h / 1080
    for style, ttf in (("Regular", "Inter-Regular.ttf"), ("Bold", "Inter-Bold.ttf")):
        for size in sorted({round(22 * s), round(16 * s), round(11 * s)}):
            # the same ascent/descent for Regular and Bold (Inter's 0.969 / 0.242 em): GRUB places the text by
            # them, a bold chosen line would sit a few pixels higher than the others and the menu would jump
            if run(["grub-mkfont", "-s", str(size), "--asce", str(round(size * 0.969)), "--desc",
                    str(round(size * 0.242)), "-o", os.path.join(GRUB_THEME_DIR, f"inter-{style}-{size}.pf2"),
                    os.path.join(FONTS, ttf)]) != 0:
                say("grub-mkfont couldn't make the fonts.")
                return 1
    pw = w or round(h * 16 / 9)
    sub, x, y = _grub_title_place(pw, h)
    text_pic = run(["/usr/bin/python3", "-I", BOOT_PICTURE, str(pw), str(h),
                    os.path.join(src, sub, "title.png"), str(x), str(y), os.path.join(src, "background.png"), GRUB_TEXT_PIC]) == 0
    with open(os.path.join(GRUB_THEME_DIR, "theme.txt"), "w") as f:
        f.write(grub_theme_text(h, text_pic))
    _keep(st, "grub", GRUB_SCRIPT)
    if text_pic:
        _write(GRUB_SCRIPT, GRUB_SCRIPT_TEXT)
        os.chmod(GRUB_SCRIPT, 0o755)
    t = _read(GRUB_DEFAULT)
    _grub_key_keep(st, "grub", "GRUB_THEME", t)
    t = _shell_set(t, "GRUB_THEME", GRUB_THEME_DIR + "/theme.txt")
    # the screen's own mode first (the firmware's default is often smaller: a blurry, blocky menu), auto after
    _grub_key_keep(st, "grub", "GRUB_GFXMODE", t)
    t = _shell_set(t, "GRUB_GFXMODE", (f"{w}x{h}," if w else "") + "auto")
    # a text-only GRUB shows no theme
    for m in re.finditer(r"^(GRUB_TERMINAL_OUTPUT=.*console.*)$", t, re.M):
        st["grub"].setdefault("commented", []).append(m.group(1))
    t = re.sub(r"^(GRUB_TERMINAL_OUTPUT=.*console.*)$", r"#\1", t, flags=re.M)
    _write(GRUB_DEFAULT, t)
    st.setdefault("grub", {})["on"] = True
    _save(st)
    if run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"]) != 0:
        return 1
    say(f"GRUB: PlunderGear theme ({h} px high screen)")
    return 0


def grub_off(st: dict) -> int:
    _grub_keys_back(st, "grub")
    _put_back(st, "grub")
    shutil.rmtree(GRUB_THEME_DIR, ignore_errors=True)
    st.pop("grub", None)
    _save(st)
    rc = run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"]) if bootloader() == "grub" else 0
    say("GRUB: back as it was")
    return rc


# ---------------------------------------------------------------- boot splash (Plymouth)
PLY_DIR = "/usr/share/plymouth/themes/plundergear"
MKINITCPIO = "/etc/mkinitcpio.conf"
DRACUT_CONF = "/etc/dracut.conf.d/90-plundergear-plymouth.conf"
KERNEL_CMDLINE = "/etc/kernel/cmdline"
LIMINE_DEFAULT = "/etc/default/limine"


def _initramfs_tool() -> str:
    if os.path.exists("/usr/bin/mkinitcpio"):
        return "mkinitcpio"
    if os.path.exists("/usr/bin/dracut"):
        return "dracut"
    return ""


def _rebuild_initramfs() -> int:
    tool = _initramfs_tool()
    if tool == "mkinitcpio":
        return run(["mkinitcpio", "-P"])
    if tool == "dracut":
        if os.path.exists("/usr/bin/dracut-rebuild"):          # EndeavourOS
            return run(["dracut-rebuild"])
        return run(["dracut", "--regenerate-all", "--force"])
    return 0


def _rebuild_boot() -> int:
    """The initramfs (with the splash in it) + the boot menu - once: CachyOS' limine-update and EndeavourOS'
    reinstall-kernels build every initramfs themselves (before, they ran after mkinitcpio -P: twice as long)."""
    bl = bootloader()
    if (bl == "limine" and os.path.exists("/usr/bin/limine-update")) or \
            (bl == "systemd-boot" and os.path.exists("/usr/bin/reinstall-kernels")):
        cmd = ["limine-update"] if bl == "limine" else ["reinstall-kernels"]
        return run(cmd)
    if _rebuild_initramfs() != 0:
        return 1
    regen_boot()
    return 0


def _add_words(line: str, words) -> str:
    have = line.split()
    return " ".join(have + [w for w in words if w not in have])


def _note_words(st: dict, key: str, have, words):
    added = st.setdefault("splash", {}).setdefault(key, [])
    for w in words:
        if w not in have and w not in added:
            added.append(w)
    _save(st)


def _cmdline_add(st: dict, words) -> str:
    """'splash' (+ 'quiet') on the kernel command line, in the place this boot loader keeps it."""
    bl = bootloader()
    if bl == "grub":
        t = _read(GRUB_DEFAULT)
        have = _shell_value(t, "GRUB_CMDLINE_LINUX_DEFAULT").split()
        added = st.setdefault("splash", {}).setdefault("grub_words", [])
        for w in words:
            if w not in have and w not in added:
                added.append(w)
        _save(st)
        t = _shell_set(t, "GRUB_CMDLINE_LINUX_DEFAULT", _add_words(" ".join(have), words))
        _write(GRUB_DEFAULT, t)
        return bl
    if bl == "limine" and os.path.isfile(LIMINE_DEFAULT):
        t = _read(LIMINE_DEFAULT)
        m = re.search(r'^(KERNEL_CMDLINE\[default\]\+?=)(["\']?)(.*?)\2\s*$', t, re.M)
        _note_words(st, "limine_words", m.group(3).split() if m else [], words)
        if m:
            t = t[:m.start()] + f'{m.group(1)}"{_add_words(m.group(3), words)}"' + t[m.end():]
        else:
            t = t.rstrip("\n") + f'\nKERNEL_CMDLINE[default]+=" {" ".join(words)}"\n'
        _write(LIMINE_DEFAULT, t)
        return bl
    if bl == "systemd-boot" and os.path.isfile(KERNEL_CMDLINE):
        _note_words(st, "cmdline_words", _read(KERNEL_CMDLINE).split(), words)
        _write(KERNEL_CMDLINE, _add_words(_read(KERNEL_CMDLINE).strip(), words) + "\n")
        return bl
    return ""


def splash_on(st: dict) -> int:
    src = os.path.join(BOOT_SRC, "plymouth")
    if not os.path.isdir(src):
        say("The boot splash pictures are missing from PlunderGear's files.")
        return 1
    if not _initramfs_tool():
        say("Neither mkinitcpio nor dracut is here - the boot splash can't be put in.")
        return 1
    ps = st.setdefault("splash", {})
    if not os.path.exists("/usr/bin/plymouth"):
        if run(["pacman", "-S", "--needed", "--noconfirm", "plymouth"]) != 0:
            say("Plymouth couldn't be installed.")
            return 1
        ps["installed"] = True
        _save(st)
    if "old_theme" not in ps:
        p = subprocess.run(["plymouth-set-default-theme"], env=ENV, capture_output=True, text=True)
        ps["old_theme"] = p.stdout.strip()
        _save(st)
    _copy_tree(src, PLY_DIR)
    run(["plymouth-set-default-theme", "plundergear"])
    if _initramfs_tool() == "mkinitcpio":
        t = _read(MKINITCPIO)
        m = re.search(r"^HOOKS=\((.*?)\)", t, re.M | re.S)
        if m and "plymouth" not in m.group(1).split():
            ps["hook_added"] = True
            _save(st)
            hooks = m.group(1).split()
            at = next((i + 1 for i, h in enumerate(hooks) if h in ("systemd", "udev")), len(hooks))
            hooks.insert(at, "plymouth")
            t = t[:m.start()] + "HOOKS=(" + " ".join(hooks) + ")" + t[m.end():]
            _write(MKINITCPIO, t)
    else:
        _keep(st, "splash", DRACUT_CONF)
        os.makedirs(os.path.dirname(DRACUT_CONF), exist_ok=True)
        _write(DRACUT_CONF, '# PlunderGear boot splash (Desktop > Look)\nadd_dracutmodules+=" plymouth "\n')
    bl = _cmdline_add(st, ["quiet", "splash"])
    ps["on"] = True
    _save(st)
    if _rebuild_boot() != 0:
        say("The initramfs didn't rebuild.")
        return 1
    if not bl:
        say("Add 'splash' to your kernel command line by hand: PlunderGear doesn't know this boot loader.")
    say("Boot splash: PlunderGear")
    return 0


def splash_off(st: dict) -> int:
    ps = st.get("splash", {})
    if ps.get("grub_words") and os.path.isfile(GRUB_DEFAULT):      # only the words the splash added
        t = _read(GRUB_DEFAULT)
        left = [w for w in _shell_value(t, "GRUB_CMDLINE_LINUX_DEFAULT").split() if w not in ps["grub_words"]]
        _write(GRUB_DEFAULT, _shell_set(t, "GRUB_CMDLINE_LINUX_DEFAULT", " ".join(left)))
    # the other boot files: only what the splash put in comes out - the whole file put back as it was would
    # also undo what the user (or an update) changed there since (a new HOOK, root=..., a driver option)
    if ps.get("hook_added") and os.path.isfile(MKINITCPIO):
        t = _read(MKINITCPIO)
        m = re.search(r"^HOOKS=\((.*?)\)", t, re.M | re.S)
        if m and "plymouth" in m.group(1).split():
            hooks = [h for h in m.group(1).split() if h != "plymouth"]
            _write(MKINITCPIO, t[:m.start()] + "HOOKS=(" + " ".join(hooks) + ")" + t[m.end():])
    if ps.get("limine_words") and os.path.isfile(LIMINE_DEFAULT):
        t = _read(LIMINE_DEFAULT)
        m = re.search(r'^(KERNEL_CMDLINE\[default\]\+?=)(["\']?)(.*?)\2\s*$', t, re.M)
        if m:
            left = [w for w in m.group(3).split() if w not in ps["limine_words"]]
            line = f'{m.group(1)}"{" ".join(left)}"' if left else ""
            t = t[:m.start()] + line + t[m.end():]
            _write(LIMINE_DEFAULT, t)
    if ps.get("cmdline_words") and os.path.isfile(KERNEL_CMDLINE):
        left = [w for w in _read(KERNEL_CMDLINE).split() if w not in ps["cmdline_words"]]
        _write(KERNEL_CMDLINE, " ".join(left) + "\n")
    _put_back(st, "splash")                  # DRACUT_CONF (ours) + whole copies kept by an older version
    shutil.rmtree(PLY_DIR, ignore_errors=True)
    if ps.get("installed"):
        run(["pacman", "-Rns", "--noconfirm", "plymouth"])
    elif ps.get("old_theme"):
        run(["plymouth-set-default-theme", ps["old_theme"]])
    st.pop("splash", None)
    _save(st)
    rc = _rebuild_boot()
    say("Boot splash: back as it was")
    return rc


# ---------------------------------------------------------------- Limine theme (CachyOS)
# Limine has no theme files: a few global options at the top of limine.conf + a wallpaper on the partition of
# limine.conf (boot():/). PlunderGear's lines go between two markers; the original top part is kept whole and
# put back as it was (limine-entry-tool rewrites only the entries below it).
LIMINE_MARK_A = "# >>> PlunderGear Look (Desktop > Look) - switched off there, the lines before come back"
LIMINE_MARK_B = "# <<< PlunderGear Look"
LIMINE_PIC_DIR = "plundergear"                     # on the boot partition, next to limine.conf
LIMINE_KEYS = ("wallpaper", "wallpaper_style", "backdrop", "interface_branding", "interface_branding_colour",
               "interface_branding_color", "interface_help_colour", "interface_help_color",
               "interface_help_colour_bright", "interface_help_color_bright", "interface_resolution",
               "term_palette", "term_palette_bright", "term_background", "term_foreground",
               "term_background_bright", "term_foreground_bright", "term_margin", "term_margin_gradient",
               "term_font_scale")
LIMINE_SHAPES = {"16x9": 16 / 9, "16x10": 16 / 10, "21x9": 21 / 9, "32x9": 32 / 9}


def _write_boot(path: str, text: str):
    """On the boot partition (FAT: no chmod - the mount gives the modes)."""
    tmp = path + ".pgtmp"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def limine_conf() -> str:
    """Where this PC's limine.conf is ('' = none)."""
    esp = _shell_value(_read(LIMINE_DEFAULT), "ESP_PATH") if os.path.isfile(LIMINE_DEFAULT) else ""
    for d in ([esp] if esp else []) + ["/boot", "/efi", "/boot/efi"]:
        for sub in ("", "limine", "EFI/limine", "EFI/BOOT"):
            f = os.path.join(d, sub, "limine.conf")
            if os.path.isfile(f):
                return f
    return ""


def _mount_of(path: str) -> str:
    try:
        out = subprocess.run(["findmnt", "-n", "-o", "TARGET", "-T", path], capture_output=True, text=True,
                             timeout=10).stdout.strip()
        return out.splitlines()[0] if out else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _limine_split(text: str):
    """(top, rest): the global options before the first menu entry, and the entries."""
    lines = text.splitlines(keepends=True)
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("/"):
            return "".join(lines[:i]), "".join(lines[i:])
    return text, ""


def _limine_key(line: str) -> str:
    m = re.match(r"\s*([A-Za-z_]+)\s*:", line)
    return m.group(1).lower() if m else ""


def limine_theme_lines(w: int, h: int, pic: str) -> str:
    pal = ["0b2426", "e5534b", "3fd68b", "f0b429", "4aa8ff", "c678dd", "22d3ac", "b7cfca"]
    bright = ["4f7a74", "ff7b72", "6ee7a8", "ffd166", "7cc4ff", "e0a3f0", "5ff0cf", "eaf6f3"]
    out = [LIMINE_MARK_A,
           f"wallpaper: boot():/{pic}",
           "wallpaper_style: stretched",
           "interface_branding:",                    # the PlunderOS wordmark is in the picture
           "interface_help_colour: 7fd8c4",
           "interface_help_colour_bright: 5ff0cf",
           "term_palette: " + ";".join(pal),
           "term_palette_bright: " + ";".join(bright),
           # the menu on a see-through dark panel in the middle (the margin around it shows the Storm, the
           # PlunderOS wordmark sits in the top one): the text stays readable over the ship
           "term_background: 58061618",
           "term_foreground: eaf6f3",
           "term_background_bright: 58061618",
           "term_foreground_bright: ffffff",
           f"term_margin: {round((h or 1080) * 0.2)}",
           f"term_margin_gradient: {round((h or 1080) * 0.03)}"]
    if w and h:
        out.append(f"interface_resolution: {w}x{h}")    # the screen's own mode: sharp, not blown up
        if 900 <= h < 1440:
            out.append("term_font_scale: 2x2")       # Limine's own choice is 1x1 there: tiny letters
    out.append(LIMINE_MARK_B)
    return "\n".join(out) + "\n"


def limine_on(st: dict) -> int:
    conf = limine_conf()
    if bootloader() != "limine" or not conf:
        say("This PC doesn't start with Limine.")
        return 1
    w, h = screen_mode()
    shape = min(LIMINE_SHAPES, key=lambda k: abs(LIMINE_SHAPES[k] - (w / h if w and h else 16 / 9)))
    src = os.path.join(BOOT_SRC, "limine", f"storm-{shape}.jpg")
    if not os.path.isfile(src):
        say("The Limine pictures are missing from PlunderGear's files.")
        return 1
    root = _mount_of(conf) or os.path.dirname(conf)
    pic_dir = os.path.join(root, LIMINE_PIC_DIR)
    os.makedirs(pic_dir, exist_ok=True)
    for f in os.listdir(pic_dir):
        if f.startswith("storm-"):
            os.remove(os.path.join(pic_dir, f))
    shutil.copyfile(src, os.path.join(pic_dir, f"storm-{shape}.jpg"))
    text = _read(conf)
    top, rest = _limine_split(text)
    ps = st.setdefault("limine", {})
    if LIMINE_MARK_A not in top:                   # the first time: keep the top part as it was
        ps["top"] = top
        ps["conf"] = conf
    old = ps.get("top", top)
    lines = old.splitlines(keepends=True)
    keep, at = [], None
    for ln in lines:
        if _limine_key(ln) in LIMINE_KEYS:
            at = len(keep) if at is None else at
            continue
        keep.append(ln)
    if at is None:                                 # after the last option line (timeout, default_entry ...)
        at = max([i + 1 for i, ln in enumerate(keep) if _limine_key(ln)] or [0])
    block = limine_theme_lines(w, h, f"{LIMINE_PIC_DIR}/storm-{shape}.jpg")
    new_top = "".join(keep[:at]) + block + "".join(keep[at:])
    if new_top and not new_top.endswith("\n"):
        new_top += "\n"
    ps["ours"] = new_top
    ps["pic_dir"] = pic_dir
    ps["on"] = True
    _save(st)
    _write_boot(conf, new_top + rest)
    rc = _limine_after()
    say(f"Limine: PlunderOS theme ({w}x{h}, {shape} picture)")
    return rc


def _limine_after() -> int:
    """limine-update (CachyOS) keeps the entries right; a config hash enrolled in Limine must follow the file."""
    rc = 0
    if os.path.exists("/usr/bin/limine-update"):
        rc = run(["limine-update"])
    conf_tool = _read("/etc/limine-entry-tool.conf") + _read(LIMINE_DEFAULT)
    if re.search(r"^\s*ENABLE_ENROLL_LIMINE_CONFIG\s*=\s*\"?yes", conf_tool, re.M) and \
            os.path.exists("/usr/bin/limine-enroll-config"):
        rc = run(["limine-enroll-config"]) or rc
    return rc


def limine_off(st: dict) -> int:
    ps = st.get("limine", {})
    conf = ps.get("conf") or limine_conf()
    if conf and os.path.isfile(conf):
        top, rest = _limine_split(_read(conf))
        if top == ps.get("ours"):
            top = ps.get("top", top)                # untouched since: exactly as it was
        elif LIMINE_MARK_A in top:                 # changed by hand since: only our lines go, the old ones return
            a, b = top.index(LIMINE_MARK_A), top.find(LIMINE_MARK_B)
            b = len(top) if b < 0 else b + len(LIMINE_MARK_B) + 1
            olds = "".join(ln for ln in ps.get("top", "").splitlines(keepends=True)
                           if _limine_key(ln) in LIMINE_KEYS)
            top = top[:a] + olds + top[b:]
        _write_boot(conf, top + rest)
    if ps.get("pic_dir"):
        shutil.rmtree(ps["pic_dir"], ignore_errors=True)
    st.pop("limine", None)
    _save(st)
    rc = _limine_after() if conf else 0
    say("Limine: back as it was")
    return rc


# ---- fastfetch (user 12-04: the terminal greets with the ship's wheel): only the package; the logo and the
# shell start-up are the user's own files (look.fastfetch_set)
def fastfetch_on(st: dict) -> int:
    if os.path.exists("/usr/bin/fastfetch"):
        return 0
    if run(["pacman", "-S", "--needed", "--noconfirm", "fastfetch"]) != 0:
        say("fastfetch couldn't be installed.")
        return 1
    return 0


def fastfetch_off(st: dict) -> int:
    """Nothing: fastfetch stays installed (user 12-04)."""
    return 0


def starship_on(st: dict) -> int:
    """The Mint prompt's package (user 12-04); stays installed when the prompt goes off."""
    if os.path.exists("/usr/bin/starship"):
        return 0
    if run(["pacman", "-S", "--needed", "--noconfirm", "starship"]) != 0:
        say("Starship couldn't be installed.")
        return 1
    return 0


def starship_off(st: dict) -> int:
    return 0


PARTS = {"fastfetch": (fastfetch_on, fastfetch_off), "starship": (starship_on, starship_off), "login": (login_on, login_off), "grub": (grub_on, grub_off), "limine": (limine_on, limine_off),
         "splash": (splash_on, splash_off)}


def main(plan_path: str, uid: str) -> int:
    try:
        plan = json.loads(_read(plan_path))
    except ValueError:
        return 2
    # one part {"part", "on"}, or several in one go {"parts": [[part, on], ...]} (PlunderOS: everything on/off
    # with one password, user 12-04)
    todo = plan.get("parts") if isinstance(plan.get("parts"), list) else [[plan.get("part"), plan.get("on")]]
    if str(plan.get("uid")) != str(uid) or not todo or any(
            not isinstance(t, list) or len(t) != 2 or t[0] not in PARTS for t in todo):
        return 2
    st = _state()
    if "files" in st:                       # the first version kept the login screen's files at the top
        st = {"login": {"files": st.pop("files"), "on": True}}
    rc = 0
    for part, want in todo:
        on, off = PARTS[part]
        r = on(st) if want else off(st)
        rc = rc or r
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]) if len(sys.argv) == 3 else 2)
