# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""System > GRUB, the user's side (user 12-16): what the menu looks like, the countdown, and the root steps
(grub_root.py through pkexec, one password per change).

The countdown is read straight from /etc/default/grub (readable by everyone). The menu itself is in grub.cfg,
which only root may read: the root side leaves a copy of what it read (/var/lib/plundergear/grub/menu.json) and
PlunderGear's menu script writes one each time GRUB's menu is made (/var/lib/plundergear/grub-menu.json) - so
the password is needed only the first time, or after GRUB's menu was made by something else."""

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Optional, Tuple

GRUB_DEFAULT = "/etc/default/grub"
GRUB_CFG = "/boot/grub/grub.cfg"
PROXY = "/etc/grub.d/09_plundergear_menu"
WIN_SCRIPT = "/etc/grub.d/35_plundergear_windows"
READ_COPY = "/var/lib/plundergear/grub/menu.json"
MADE_COPY = "/var/lib/plundergear/grub-menu.json"

# where an entry comes from -> what it is, in a word
KIND_BY_SCRIPT = {"10_linux": "LINUX", "20_linux_xen": "LINUX", "15_ostree": "LINUX", "30_os-prober": "OTHER SYSTEM",
                  "41_snapshots-btrfs": "SNAPSHOTS", "30_uefi-firmware": "FIRMWARE", "31_efi_bootnext": "FIRMWARE",
                  "35_fwupd": "FIRMWARE", "40_custom": "YOUR OWN", "41_custom": "YOUR OWN",
                  "35_plundergear_windows": "WINDOWS"}


def here() -> bool:
    from plundergear import look
    return look.grub_here()


def _shell_value(text: str, key: str) -> Optional[str]:
    m = None
    for m in re.finditer(rf"^\s*{key}=(['\"]?)(.*?)\1\s*(#.*)?$", text, re.M):
        pass
    return m.group(2) if m else None


def countdown() -> dict:
    """{"timeout": seconds (-1 = waits), "style": menu / hidden / countdown, "default": GRUB_DEFAULT}"""
    try:
        text = Path(GRUB_DEFAULT).read_text(errors="replace")
    except OSError:
        text = ""
    t = _shell_value(text, "GRUB_TIMEOUT")
    try:
        secs = int(t) if t not in (None, "") else 5            # GRUB's own default
    except ValueError:
        secs = 5
    return {"timeout": secs, "style": _shell_value(text, "GRUB_TIMEOUT_STYLE") or "menu",
            "default": _shell_value(text, "GRUB_DEFAULT") or "0",
            "flat": (_shell_value(text, "GRUB_DISABLE_SUBMENU") or "").lower() in ("y", "yes", "true")}


def _mtime(path: str) -> float:
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0.0


def menu_script_old(proxy: str = PROXY) -> bool:
    """The menu script in /etc/grub.d is an older PlunderGear's: up to 0.4.0 it left GRUB's own scripts switched
    off, so grub-btrfs couldn't put new snapshots in the start-up menu."""
    if not os.path.isfile(proxy):
        return False
    try:
        cut = lambda t: re.sub(r"^STATE = .*$", "", t, count=1, flags=re.M)              # noqa: E731
        return cut(Path(proxy).read_text(errors="replace")) != cut(
            (Path(__file__).resolve().parent / "grub_proxy.py").read_text()) \
            or not os.path.lexists(os.path.join(os.path.dirname(proxy), "99_plundergear_end"))
    except OSError:
        return False


def windows_added() -> bool:
    """PlunderGear put Windows in the menu (Back to the original takes it out)."""
    return os.path.isfile(WIN_SCRIPT)


def kind_of(item: dict) -> str:
    if item.get("script") == "30_os-prober" and "windows" in item.get("title", "").lower():
        return "WINDOWS"
    return KIND_BY_SCRIPT.get(item.get("script", ""), "")


def saved_menu() -> Optional[dict]:
    """The menu as it was last read, when GRUB's menu wasn't made again since: {"items": [...], "hidden": [...],
    "ours": bool} - None when it has to be read (as root)."""
    cfg = _mtime(GRUB_CFG)
    made = _mtime(MADE_COPY)
    if os.path.isfile(PROXY) and made and made >= cfg - 5:  # our menu script ran when the menu was last made
        try:
            got = json.loads(Path(MADE_COPY).read_text())
            items = got.get("items") or []
            return {"items": [i for i in items if not i.get("hidden")],
                    "hidden": [i for i in items if i.get("hidden")], "ours": True}
        except (OSError, ValueError):
            pass
    if _mtime(READ_COPY) >= cfg > 0:
        try:
            got = json.loads(Path(READ_COPY).read_text())
            if got.get("read"):
                items = got.get("items") or []
                if not got.get("ours"):                     # GRUB's own order: each one's place is its number
                    for n, it in enumerate(items):
                        it.setdefault("nat", n)
                return {"items": items, "hidden": got.get("hidden") or [], "ours": bool(got.get("ours"))}
        except (OSError, ValueError):
            pass
    return None


def run_root(plan: dict) -> Tuple[str, Optional[dict]]:
    """grub_root.py as root (pkexec asks for the password): ("" or why it failed, the menu it read)."""
    from plundergear import power
    what = power.busy_with()
    if what:
        return f"PlunderGear is still busy with {what} - try again when it is done.", None
    with power.side_job("the GRUB menu"):
        uid = os.getuid()
        path = Path(f"/run/user/{uid}/plundergear-grub-{int(time.time())}-{os.getpid()}.json")
        path.write_text(json.dumps(plan))
        helper = Path(__file__).resolve().parent / "root_helper.py"
        try:
            p = subprocess.run(["pkexec", "/usr/bin/python3", "-I", str(helper), "action", "grub-apply", str(uid),
                                str(path)], capture_output=True, text=True, errors="replace", timeout=900)
        except subprocess.TimeoutExpired:
            return "It took too long - nothing was finished.", None
        finally:
            path.unlink(missing_ok=True)
    menu, fail, info = None, "", ""
    for line in p.stdout.splitlines():
        if line.startswith("@@MENU "):
            try:
                m = json.loads(line[7:])
                menu = {"items": m.get("items") or [], "hidden": m.get("hidden") or [], "ours": bool(m.get("ours"))}
            except ValueError:
                pass
        elif line.startswith("@@FAIL "):
            fail = line[7:]
        elif line.startswith("@@INFO "):
            info = line[7:]
    if menu is not None and info:
        menu["info"] = info                                 # nothing changed, and why (not a failure)
    if p.returncode in (126, 127):
        return "The password wasn't given - nothing changed.", None
    if p.returncode != 0:
        lines = [l for l in (p.stdout + p.stderr).splitlines() if l.strip() and not l.startswith("@@MENU")]
        return fail or (lines[-1] if lines else "It didn't change."), menu
    return "", menu
