# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""System > GRUB as root (root_helper action grub-apply, user 12-16): read the menu GRUB shows, hide / order its
entries (grub_proxy.py installed as /etc/grub.d/09_plundergear_menu), set the countdown (GRUB_TIMEOUT, -1 = wait
for a choice), and put all of it back.

Every change makes the menu into a new file first (grub-mkconfig), checks it (grub-script-check, at least one
entry) and only then puts it in place of /boot/grub/grub.cfg; a failed one puts every file back as it was.

Plan file /run/user/<uid>/plundergear-grub-<stamp>.json:
  {"mode": "read"}
  {"mode": "apply", "order": [key, ...], "hidden": [{"key", "title", "script"}, ...], "timeout": n | null,
   "names": {key: the user's name, ...}}
  {"mode": "restore"}
  {"mode": "windows"}   find Windows and put it in the menu (user 12-16)
Output lines: @@MENU <json>, @@FAIL text, @@INFO text (nothing changed, and why), @@DONE."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

GRUB_DEFAULT = "/etc/default/grub"
GRUB_CFG = "/boot/grub/grub.cfg"
GRUB_D = "/etc/grub.d"
PROXY = os.path.join(GRUB_D, "09_plundergear_menu")
PROXY_END = os.path.join(GRUB_D, "99_plundergear_end")      # link to PROXY: see grub_proxy.py
KEEP_DIR = "/var/lib/plundergear/grub"
ORIGINAL = os.path.join(KEEP_DIR, "timeout-original.json")
ENV = dict(os.environ, LC_ALL="C", PATH="/usr/local/sbin:/usr/local/bin:/usr/bin:/usr/sbin:/bin:/sbin")
NOT_MENU = ("00_header", "05_debian_theme", "06_plundergear")
WIN_SCRIPT = os.path.join(GRUB_D, "35_plundergear_windows")
ESP_TYPES = ("c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "0xef")   # GPT / MBR EFI system partition


def say(line: str):
    print(line, flush=True)


def _proxy_mod():
    spec = importlib.util.spec_from_file_location(
        "plundergear_grub_proxy", os.path.join(os.path.dirname(os.path.abspath(__file__)), "grub_proxy.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _write(path: str, text: str, mode: int):
    tmp = path + ".plundergear-tmp~"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())                                # a power cut must not leave GRUB's file empty
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def shell_value(text: str, key: str):
    m = None
    for m in re.finditer(rf"^\s*{key}=(['\"]?)(.*?)\1\s*(#.*)?$", text, re.M):
        pass                                               # the last one counts, as in the shell
    return m.group(2) if m else None


def shell_set(text: str, key: str, value):
    """KEY=value on its active line (the file's own quotes kept), a new line if there was none; None = take the
    line out."""
    found = list(re.finditer(rf"^\s*{key}=(['\"]?).*$", text, re.M))
    if value is None:
        for m in reversed(found):
            text = text[:m.start()] + "#" + text[m.start():].lstrip()
        return text
    if found:
        m = found[-1]
        q = m.group(1) or ""
        return text[:m.start()] + f"{key}={q}{value}{q}" + text[m.end():]
    return text.rstrip("\n") + f"\n{key}={value}\n"


def proxy_state() -> dict:
    m = re.search(r"^STATE = (.*)  # PLUNDERGEAR-STATE$", _read(PROXY), re.M)
    try:
        return json.loads(m.group(1)) if m else {}
    except ValueError:
        return {}


def menu() -> dict:
    """What GRUB shows now (grub.cfg, its menu scripts' parts), the hidden ones, the countdown."""
    pm = _proxy_mod()
    text = _read(GRUB_CFG)
    items = []
    for m in re.finditer(r"^### BEGIN (\S+) ###\n(.*?)^### END \1 ###", text, re.M | re.S):
        name = os.path.basename(m.group(1))
        if name in NOT_MENU:
            continue
        got = pm.parse(m.group(2), name)
        if got:
            items.extend(got[1])
    st = proxy_state()
    d = _read(GRUB_DEFAULT)
    hidden = st.get("hidden") or []
    ours = os.path.isfile(PROXY)
    made = os.path.join(os.path.dirname(KEEP_DIR), "grub-menu.json")
    if not ours:
        for n, it in enumerate(items):                      # GRUB's own order: each one's place in it
            it["nat"] = n
    elif os.path.isfile(made):                              # our menu script knows each one's own place
        try:
            got = {i["key"]: i for i in json.loads(_read(made)).get("items") or []}
        except (ValueError, AttributeError):
            got = {}
        for it in items:
            if it["key"] in got and "nat" in got[it["key"]]:
                it["nat"] = got[it["key"]]["nat"]
        hidden = [dict(h, nat=got[h["key"]]["nat"]) if h["key"] in got and "nat" in got[h["key"]] else h
                  for h in hidden]
    names = st.get("names") or {}
    for h in hidden:                                        # a hidden one keeps its name for when it is shown again
        if names.get(h["key"]):
            h["name"] = names[h["key"]]
    return {"items": [{k: it[k] for k in ("key", "title", "kind", "script", "children", "nat", "name") if k in it}
                      for it in items],
            "hidden": hidden, "ours": ours, "read": bool(text),
            "timeout": shell_value(d, "GRUB_TIMEOUT"), "style": shell_value(d, "GRUB_TIMEOUT_STYLE"),
            "flat": (shell_value(d, "GRUB_DISABLE_SUBMENU") or "").lower() in ("y", "yes", "true"),
            "default": shell_value(d, "GRUB_DEFAULT")}


def _say_menu():
    m = menu()
    try:                                                    # Settings can show it later without a password
        os.makedirs(KEEP_DIR, exist_ok=True)
        _write(os.path.join(KEEP_DIR, "menu.json"), json.dumps(m), 0o644)
        os.chmod(KEEP_DIR, 0o755)
    except OSError:
        pass
    say("@@MENU " + json.dumps(m))


def _exec_bits() -> dict:
    out = {}
    for n in os.listdir(GRUB_D):
        p = os.path.join(GRUB_D, n)
        if os.path.isfile(p):
            out[n] = os.stat(p).st_mode
    return out


def _make_menu() -> str:
    """grub-mkconfig into a new file, checked, then in place of grub.cfg. "" = done, else why not."""
    new = GRUB_CFG + ".plundergear-new"
    p = subprocess.run(["grub-mkconfig", "-o", new], env=ENV, capture_output=True, text=True, errors="replace")
    if p.returncode != 0 or not os.path.isfile(new):
        tail = [l for l in (p.stderr or p.stdout).splitlines() if l.strip()][-3:]
        _gone(new)
        return "grub-mkconfig stopped: " + (" / ".join(tail) or f"code {p.returncode}")
    if shutil.which("grub-script-check", path=ENV["PATH"]):
        c = subprocess.run(["grub-script-check", new], env=ENV, capture_output=True, text=True, errors="replace")
        if c.returncode != 0:
            _gone(new)
            return "The new menu didn't pass GRUB's own check - the old one stays."
    if not re.search(r"^\s*menuentry\b", _read(new), re.M):
        _gone(new)
        return "The new menu had nothing to start - the old one stays."
    try:
        mode = os.stat(GRUB_CFG).st_mode & 0o777
    except OSError:
        mode = 0o600
    os.chmod(new, mode)
    os.replace(new, GRUB_CFG)
    return ""


def _gone(path: str):
    try:
        os.unlink(path)
    except OSError:
        pass


def _put_bits(bits: dict):
    for n, mode in bits.items():
        p = os.path.join(GRUB_D, n)
        try:
            if os.path.isfile(p) and os.stat(p).st_mode != mode:
                os.chmod(p, mode & 0o7777)
        except OSError:
            pass


KEPT_KEYS = ("GRUB_TIMEOUT", "GRUB_TIMEOUT_STYLE", "GRUB_DISABLE_SUBMENU", "GRUB_DISABLE_OS_PROBER")


def _keep_original(default_text: str):
    """The settings PlunderGear may change, as they were before it ever did (one that came later: added)."""
    try:
        orig = json.loads(_read(ORIGINAL) or "{}")
    except ValueError:
        orig = {}
    new = {k: orig[k] if k in orig else shell_value(default_text, k) for k in KEPT_KEYS}
    if new != orig:
        os.makedirs(KEEP_DIR, exist_ok=True)
        _write(ORIGINAL, json.dumps(new), 0o644)


def _proxy_off():
    """Our script out, the scripts it ran executable again."""
    _proxy_mod().executable_again(GRUB_D, proxy_state().get("proxied") or [])
    _gone(PROXY_END)
    _gone(PROXY)


def _end_link():
    """99_plundergear_end -> our menu script (missing in menus made before 0.4.1)."""
    if os.path.islink(PROXY_END) and os.readlink(PROXY_END) == os.path.basename(PROXY):
        return
    _gone(PROXY_END)
    os.symlink(os.path.basename(PROXY), PROXY_END)


def _proxy_on(order, hidden, names):
    src = _read(os.path.join(os.path.dirname(os.path.abspath(__file__)), "grub_proxy.py"))
    st = {"order": order, "hidden": hidden, "names": names, "proxied": proxy_state().get("proxied") or []}
    line = "STATE = " + json.dumps(st) + "  # PLUNDERGEAR-STATE"
    text = re.sub(r"^STATE = .*  # PLUNDERGEAR-STATE$", lambda _m: line, src, count=1, flags=re.M)  # \u as it is
    _write(PROXY, text, 0o755)
    _end_link()


def refresh() -> str:
    """The menu script of an older PlunderGear written again as this version has it, the choices kept, and the menu
    made with it. "" = done, else why not (then everything is as it was)."""
    before, bits, had_end = _read(PROXY), _exec_bits(), os.path.lexists(PROXY_END)
    st = proxy_state()
    if not before:
        return ""
    if not st:
        return "PlunderGear's menu script can't be read - set the menu again on the GRUB tab."
    _proxy_on(st.get("order") or [], st.get("hidden") or [], st.get("names") or {})
    why = _make_menu()
    if why:
        _write(PROXY, before, 0o755)
        if not had_end:
            _gone(PROXY_END)
        _put_bits(bits)
    return why


def _change(order, hidden, timeout, restore=False, flat=None, names=None) -> int:
    default_before = _read(GRUB_DEFAULT)
    proxy_before = _read(PROXY) if os.path.isfile(PROXY) else None
    had_end = os.path.lexists(PROXY_END)
    bits = _exec_bits()
    _keep_original(default_before)
    d = default_before
    if restore:
        orig = json.loads(_read(ORIGINAL) or "{}")
        for k in KEPT_KEYS:
            if k in orig and shell_value(d, k) != orig[k]:
                d = shell_set(d, k, orig[k])
        _proxy_off()
        _gone(WIN_SCRIPT)                                   # Windows added by PlunderGear goes too
    else:
        if timeout is not None:
            d = shell_set(d, "GRUB_TIMEOUT", str(int(timeout)))
            if (shell_value(d, "GRUB_TIMEOUT_STYLE") or "menu") != "menu":
                d = shell_set(d, "GRUB_TIMEOUT_STYLE", "menu")    # a hidden menu with a countdown shows nothing
        if flat is not None:                                # every kernel in the main menu, or GRUB's submenu
            d = shell_set(d, "GRUB_DISABLE_SUBMENU", "y" if flat else None)
        if order or hidden or names:
            _proxy_on(order, hidden, names or {})
        elif proxy_before is not None:
            _proxy_off()
    if d != default_before:
        _write(GRUB_DEFAULT, d, os.stat(GRUB_DEFAULT).st_mode & 0o777)
    why = _make_menu()
    if why:                                                 # all of it back as it was
        if d != default_before:
            _write(GRUB_DEFAULT, default_before, os.stat(GRUB_DEFAULT).st_mode & 0o777)
        if proxy_before is None:
            _gone(PROXY)
        else:
            _write(PROXY, proxy_before, 0o755)
            if had_end:
                _end_link()
        if not had_end:
            _gone(PROXY_END)
        _put_bits(bits)
        say("@@FAIL " + why)
        return 1
    _say_menu()
    say("@@DONE")
    return 0


# ------------------------------------------------------------ Windows in the menu (user 12-16)
def _find_ci(root: str, parts) -> str:
    """The path under root with these names in any letter case (FAT): its real spelling, or ""."""
    here, real = root, []
    for part in parts:
        try:
            name = next((n for n in os.listdir(here) if n.lower() == part.lower()), None)
        except OSError:
            return ""
        if name is None:
            return ""
        here = os.path.join(here, name)
        real.append(name)
    return "/" + "/".join(real) if os.path.isfile(here) else ""


def _blocks(nodes):
    for n in nodes or []:
        yield n
        yield from _blocks(n.get("children"))


def windows_esps() -> list:
    """Every EFI partition with Windows Boot Manager on it: [{"dev", "uuid", "path"}]. One not mounted is
    mounted read-only for the look and let go again."""
    p = subprocess.run(["lsblk", "-J", "-p", "-o", "NAME,PARTTYPE,FSTYPE,UUID,MOUNTPOINTS"], env=ENV,
                       capture_output=True, text=True, errors="replace")
    try:
        devs = list(_blocks(json.loads(p.stdout).get("blockdevices")))
    except ValueError:
        return []
    out = []
    for d in devs:
        if (d.get("parttype") or "").lower() not in ESP_TYPES or d.get("fstype") != "vfat" or not d.get("uuid"):
            continue
        mp = next((m for m in d.get("mountpoints") or [] if m), None)
        tmp = None
        if not mp:
            tmp = tempfile.mkdtemp(prefix="plundergear-win-", dir="/run")
            r = subprocess.run(["mount", "-t", "vfat", "-o", "ro,nosuid,nodev,noexec", d["name"], tmp], env=ENV,
                               capture_output=True)
            if r.returncode != 0:
                os.rmdir(tmp)
                continue
            mp = tmp
        try:
            path = _find_ci(mp, ["EFI", "Microsoft", "Boot", "bootmgfw.efi"])
        finally:
            if tmp:
                subprocess.run(["umount", tmp], env=ENV, capture_output=True)
                try:
                    os.rmdir(tmp)
                except OSError:
                    pass
        if path:
            out.append({"dev": d["name"], "uuid": d["uuid"], "path": path})
    return out


def _windows_script(found) -> str:
    out = ["#!/bin/sh", "# PlunderGear (System > GRUB): Windows in the start-up menu. Delete this file to take it out,",
           "# or use 'Back to the original menu' in PlunderGear.", "set -e"]
    for n, w in enumerate(found):
        title = "Windows" if len(found) == 1 else f"Windows ({n + 1})"
        uuid = re.sub(r"[^0-9A-Za-z-]", "", w["uuid"])
        path = w["path"].replace("'", "")
        out += [f"if [ -e /dev/disk/by-uuid/{uuid} ]; then         # the drive is still there",
                "cat <<'PLUNDERGEAR_EOF'",
                f"menuentry '{title}' --class windows --class os $menuentry_id_option 'plundergear-windows-{uuid}' {{",
                "	insmod part_gpt", "	insmod part_msdos", "	insmod fat", "	insmod chain",
                f"	search --no-floppy --fs-uuid --set=root {uuid}",
                f"	chainloader {path}",
                "}", "PLUNDERGEAR_EOF", "fi"]
    return "\n".join(out) + "\n"


_WIN_IN_MENU = re.compile(r"bootmgfw\.efi|^\s*menuentry\s+['\"][^'\"\n]*windows", re.I | re.M)


def _windows() -> int:
    if _WIN_IN_MENU.search(_read(GRUB_CFG)):
        _say_menu()
        say("@@INFO Windows is already in the menu.")
        return 0
    found = windows_esps()
    default_before = _read(GRUB_DEFAULT)
    d = default_before
    if not found:
        if os.path.isdir("/sys/firmware/efi"):              # started with UEFI: only a UEFI Windows can start from here
            _say_menu()
            say("@@INFO No Windows on this computer.")
            return 0
        # an old-style (BIOS) start: os-prober finds a Windows there and GRUB starts it its own way
        if not shutil.which("os-prober", path=ENV["PATH"]):
            r = subprocess.run(["pacman", "-S", "--needed", "--noconfirm", "os-prober"], env=ENV,
                               capture_output=True, text=True, errors="replace")
            if r.returncode != 0:
                say("@@FAIL os-prober couldn't be installed - is another install running?")
                return 1
        r = subprocess.run(["os-prober"], env=ENV, capture_output=True, text=True, errors="replace")
        if "windows" not in r.stdout.lower():
            _say_menu()
            say("@@INFO No Windows on this computer.")
            return 0
        d = shell_set(d, "GRUB_DISABLE_OS_PROBER", "false")
    _keep_original(default_before)
    t = shell_value(d, "GRUB_TIMEOUT")
    if t in ("0", "0.0"):                                   # no time to pick it
        d = shell_set(d, "GRUB_TIMEOUT", "5")
    if (shell_value(d, "GRUB_TIMEOUT_STYLE") or "menu") != "menu":
        d = shell_set(d, "GRUB_TIMEOUT_STYLE", "menu")      # a hidden menu would hide it
    bits = _exec_bits()
    script_before = _read(WIN_SCRIPT) if os.path.isfile(WIN_SCRIPT) else None
    if found:
        _write(WIN_SCRIPT, _windows_script(found), 0o755)
    if d != default_before:
        _write(GRUB_DEFAULT, d, os.stat(GRUB_DEFAULT).st_mode & 0o777)
    why = _make_menu()
    if not why and not _WIN_IN_MENU.search(_read(GRUB_CFG)):
        why = "Windows was found, but GRUB didn't take it."
    if why:
        if d != default_before:
            _write(GRUB_DEFAULT, default_before, os.stat(GRUB_DEFAULT).st_mode & 0o777)
        if script_before is None:
            _gone(WIN_SCRIPT)
        else:
            _write(WIN_SCRIPT, script_before, 0o755)
        _put_bits(bits)
        if why.startswith("Windows was found"):              # the menu without it again
            _make_menu()
        say("@@FAIL " + why)
        return 1
    _say_menu()
    say("@@DONE")
    return 0


def _plan_ok(plan: dict) -> str:
    if plan.get("mode") not in ("read", "apply", "restore", "windows"):
        return "Unknown step."
    if plan.get("mode") == "apply":
        t = plan.get("timeout")
        if t is not None and not (isinstance(t, int) and -1 <= t <= 600):
            return "The countdown must be 0-600 seconds, or -1."
        if plan.get("flat") not in (None, True, False):
            return "Unknown step."
        if not all(isinstance(k, str) and len(k) < 300 for k in plan.get("order") or []):
            return "The order couldn't be read."
        names = plan.get("names") or {}
        if not (isinstance(names, dict) and len(names) < 500
                and all(isinstance(k, str) and len(k) < 300 and isinstance(v, str) and len(v) <= 200
                        for k, v in names.items())):
            return "The new names couldn't be read."
        for h in plan.get("hidden") or []:
            if not (isinstance(h, dict) and isinstance(h.get("key"), str) and len(h["key"]) < 300
                    and isinstance(h.get("title", ""), str) and len(h.get("title", "")) < 500):
                return "The hidden list couldn't be read."
    return ""


def main(plan_path: str, uid: str) -> int:
    try:
        plan = json.loads(_read(plan_path))
    except ValueError:
        plan = None
    if not isinstance(plan, dict):
        say("@@FAIL The plan couldn't be read.")
        return 1
    why = _plan_ok(plan)
    if why:
        say("@@FAIL " + why)
        return 1
    if not (os.path.isfile(GRUB_DEFAULT) and os.path.isfile(GRUB_CFG) and shutil.which("grub-mkconfig", path=ENV["PATH"])):
        say("@@FAIL This computer doesn't start with GRUB.")
        return 1
    if plan["mode"] == "read":
        _say_menu()
        return 0
    if plan["mode"] == "restore":
        return _change([], [], None, restore=True)
    if plan["mode"] == "windows":
        return _windows()
    hidden = [{"key": h["key"], "title": h.get("title", ""), "script": str(h.get("script", ""))[:100]}
              for h in plan.get("hidden") or []]
    pm = _proxy_mod()
    names = {k: pm.clean_name(v) for k, v in (plan.get("names") or {}).items() if pm.clean_name(v)}
    return _change([str(k) for k in plan.get("order") or []], hidden, plan.get("timeout"), flat=plan.get("flat"),
                   names=names)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "0"))
