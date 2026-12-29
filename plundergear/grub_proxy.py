#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""PlunderGear's GRUB menu order and hidden entries (System > GRUB, user 12-16).

Installed as /etc/grub.d/09_plundergear_menu with the choices written into STATE below. grub-mkconfig runs it
before the scripts that make the menu entries (10_linux, 30_os-prober, 41_snapshots-btrfs ...): it runs them
itself, takes their menu entries apart, leaves out the hidden ones and puts the rest in the chosen order. They are
made not executable so grub-mkconfig doesn't run them a second time (it checks each one when it gets to it), and
99_plundergear_end (a link to this file, the last one grub-mkconfig runs) makes them executable again: other
programs start them on their own - grub-btrfsd runs 41_snapshots-btrfs after every new snapshot, and with the bit
left off the snapshot menu stayed as old as the last grub-mkconfig (user 12-29). PlunderGear's "Back to the
original" removes both.

A kernel update or grub-btrfs making the menu again keeps the choices: an entry is known by its GRUB id (the
same for every kernel version), and a new entry shows up next to the one before it. Stdlib only, standalone: it
works with PlunderGear gone too. grub_root.py imports this file for parse() / arrange()."""

import json
import os
import re
import subprocess
import sys

STATE = {}  # PLUNDERGEAR-STATE
END = "99_plundergear_end"
MENU_JSON = "/var/lib/plundergear/grub-menu.json"
ITEM_MARK = "# PlunderGear item from "
NAME_MARK = "# PlunderGear original title "            # + json: the entry was renamed (user 12-16)

_OPEN = re.compile(r"^\s*(menuentry|submenu)\b.*\{\s*$")
_CLOSE = re.compile(r"^\s*\}\s*$")
_IF = re.compile(r"^\s*if\b")
_FI = re.compile(r"^\s*fi\b")
_ONE_LINE_FI = re.compile(r"(;|\s)fi\s*;?\s*$")
_TITLE = re.compile(r"""^\s*(?:menuentry|submenu)\s+(?:'((?:[^']|'\\'')*)'|"((?:[^"\\]|\\.)*)"|(\S+))""")
_ID = re.compile(r"""\$menuentry_id_option\s+(?:'([^']*)'|"([^"]*)"|(\S+))""")


def title_of(line: str) -> str:
    m = _TITLE.match(line)
    if not m:
        return ""
    if m.group(1) is not None:
        return m.group(1).replace("'\\''", "'")
    if m.group(2) is not None:
        return re.sub(r"\\(.)", r"\1", m.group(2))
    return m.group(3) or ""


def clean_name(name) -> str:
    """A name the user gave: one line, no control characters, at most 200 characters ("" = none)."""
    if not isinstance(name, str):
        return ""
    return "".join(ch for ch in name if ch.isprintable()).strip()[:200]


def renamed_line(line: str, name: str) -> str:
    """The menuentry / submenu line with another title (single-quoted the way grub-mkconfig quotes)."""
    m = _TITLE.match(line)
    if not m:
        return line
    g = next(n for n in (1, 2, 3) if m.group(n) is not None)
    a, b = m.span(g)
    if g in (1, 2):
        a, b = a - 1, b + 1                                # the quotes too
    return line[:a] + "'" + name.replace("'", "'\\''") + "'" + line[b:]


def id_of(line: str) -> str:
    m = _ID.search(line)
    return next((g for g in m.groups() if g), "") if m else ""


def _block_end(lines, i):
    depth = 0
    for j in range(i, len(lines)):
        if _OPEN.match(lines[j]):
            depth += 1
        elif _CLOSE.match(lines[j]):
            depth -= 1
            if depth == 0:
                return j
    return None


def _if_end(lines, i):
    depth = 0
    for j in range(i, len(lines)):
        ln = lines[j]
        if _IF.match(ln):
            depth += 0 if _ONE_LINE_FI.search(ln) else 1
        elif _FI.match(ln):
            depth -= 1
        if depth == 0:
            return j
    return None


def _item(block, script):
    first = next(b for b in block if _OPEN.match(b))
    kind = "submenu" if first.lstrip().startswith("submenu") else "menuentry"
    title = title_of(first)
    children = []
    if kind == "submenu":
        depth = 0
        for b in block:
            if _OPEN.match(b):
                depth += 1
                if depth == 2:
                    children.append(title_of(b))
            elif _CLOSE.match(b):
                depth -= 1
    return {"key": id_of(first) or "title:" + title, "title": title, "kind": kind, "script": script,
            "children": children, "lines": list(block)}


def parse(text: str, script: str = ""):
    """(glue lines, items) - or None when the braces / if-fi don't add up (then the text goes on as it is).
    An item is a menuentry / submenu, or an if ... fi around one (UEFI Firmware Settings is one of those)."""
    lines = text.splitlines()
    glue, items = [], []
    orig = None                                            # the next item was renamed: GRUB's own title
    i = 0

    def add(it):
        nonlocal orig
        if orig is not None:                               # known by its own title, the new one is its "name"
            it["name"] = it["title"]
            if it["key"] == "title:" + it["title"]:
                it["key"] = "title:" + orig
            it["title"] = orig
            orig = None
        items.append(it)
    while i < len(lines):
        ln = lines[i]
        if ln.startswith(ITEM_MARK):                       # a menu this script made already: where each came from
            script = ln[len(ITEM_MARK):].strip()
            i += 1
            continue
        if ln.startswith(NAME_MARK):
            try:
                orig = str(json.loads(ln[len(NAME_MARK):]))
            except ValueError:
                orig = None
            i += 1
            continue
        if _OPEN.match(ln):
            j = _block_end(lines, i)
            if j is None:
                return None
            add(_item(lines[i:j + 1], script))
            i = j + 1
            continue
        if _IF.match(ln) and not _ONE_LINE_FI.search(ln):
            j = _if_end(lines, i)
            if j is None:
                return None
            block = lines[i:j + 1]
            if any(_OPEN.match(b) for b in block):
                add(_item(block, script))
            else:
                glue.extend(block)
            i = j + 1
            continue
        glue.append(ln)
        i += 1
    seen = {}
    for it in items:                                       # the same id twice: each its own key
        n = seen.get(it["key"], 0) + 1
        seen[it["key"]] = n
        if n > 1:
            it["key"] = f"{it['key']}#{n}"
    return glue, items


def arrange(items, order, hidden_keys):
    """The items in the chosen order; ones the order doesn't know go right after the one before them."""
    keys = [it["key"] for it in items]
    out = [k for k in order if k in keys]
    for idx, k in enumerate(keys):
        if k in out:
            continue
        prev = next((keys[p] for p in range(idx - 1, -1, -1) if keys[p] in out), None)
        out.insert(out.index(prev) + 1 if prev else 0, k)
    by_key = {it["key"]: it for it in items}
    shown = [by_key[k] for k in out if k not in hidden_keys]
    if not shown:                                          # never a menu with nothing in it
        shown = [by_key[k] for k in out]
    return [by_key[k] for k in out], shown


def _garbage(name: str) -> bool:
    return (name.endswith("~") or ".dpkg-" in name or name.endswith((".rpmsave", ".rpmnew", ".pacnew", ".pacsave"))
            or name.startswith("README") or (name.startswith("#") and name.endswith("#")))


def _runner(path: str):
    try:
        with open(path, "rb") as f:
            head = f.readline(300).decode("utf-8", "replace")
    except OSError:
        return None
    if head.startswith("#!"):
        return head[2:].strip().split() + [path]
    return ["/bin/sh", path]


def _write_self(state: dict):
    me = os.path.abspath(__file__)
    try:
        text = open(me).read()
        line = "STATE = " + json.dumps(state) + "  # PLUNDERGEAR-STATE"
        new = re.sub(r"^STATE = .*  # PLUNDERGEAR-STATE$", lambda _m: line, text, count=1, flags=re.M)
        tmp = me + ".tmp~"
        with open(tmp, "w") as f:
            f.write(new)
        os.chmod(tmp, 0o755)
        os.replace(tmp, me)
    except OSError:
        pass


def _write_menu(every, hidden_keys):
    try:
        os.makedirs(os.path.dirname(MENU_JSON), exist_ok=True)
        tmp = MENU_JSON + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"items": [{k: it[k] for k in ("key", "title", "kind", "script", "children", "nat", "name")
                                  if k in it}
                                 | {"hidden": it["key"] in hidden_keys} for it in every]}, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, MENU_JSON)
    except OSError:
        pass


def executable_again(here: str, names):
    """The scripts run from here can be started by others again (executable wherever they are readable)."""
    for name in names:
        path = os.path.join(here, os.path.basename(name))
        try:
            if os.path.isfile(path) and not os.path.islink(path):
                mode = os.stat(path).st_mode & 0o7777
                os.chmod(path, mode | ((mode & 0o444) >> 2))
        except OSError:
            pass


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    me = os.path.basename(__file__)
    if me == END:                                          # the last script: grub-mkconfig is past the others
        executable_again(here, [n for n in STATE.get("proxied") or [] if n < END])
        return 0
    ends = os.path.exists(os.path.join(here, END))
    proxied = list(STATE.get("proxied") or [])
    hidden_keys = {h["key"] for h in STATE.get("hidden") or []}
    out, items = [], []
    for name in sorted(os.listdir(here)):
        path = os.path.join(here, name)
        if name <= me or name == END or _garbage(name) or not os.path.isfile(path):
            continue
        if name not in proxied and not os.access(path, os.X_OK):
            continue                                       # turned off by the user (or never on)
        argv = _runner(path)
        if argv is None:
            continue
        p = subprocess.run(argv, stdout=subprocess.PIPE, text=True, errors="replace")
        if os.access(path, os.X_OK):
            os.chmod(path, os.stat(path).st_mode & ~0o111)  # grub-mkconfig would run it again otherwise
        if name not in proxied:
            proxied.append(name)
        if p.returncode != 0:
            sys.stdout.write(p.stdout)
            if ends:                                       # grub-mkconfig stops here: the last script never runs
                executable_again(here, proxied)
            if proxied != list(STATE.get("proxied") or []):
                _write_self(dict(STATE, proxied=proxied))
            return p.returncode
        got = parse(p.stdout, name)
        out.append(f"### from {path} (PlunderGear) ###")
        if got is None:
            out.append(p.stdout.rstrip("\n"))
            continue
        glue, its = got
        out.extend(g for g in glue if g.strip())
        items.extend(its)
    if proxied != list(STATE.get("proxied") or []):
        _write_self(dict(STATE, proxied=proxied))
    for n, it in enumerate(items):                         # where GRUB itself puts it: a shown-again one goes back there
        it["nat"] = n
    names = STATE.get("names") or {}
    for it in items:
        name = clean_name(names.get(it["key"]))
        if name and name != it["title"]:
            it["name"] = name
    every, shown = arrange(items, STATE.get("order") or [], hidden_keys)
    out.append("### the menu, in PlunderGear's order ###")
    for it in shown:
        out.append(ITEM_MARK + it["script"])
        if it.get("name"):                                 # the user's name on the menu line, GRUB's id kept
            out.append(NAME_MARK + json.dumps(it["title"]))
            first = next(x for x, ln in enumerate(it["lines"]) if _OPEN.match(ln))
            out.extend(it["lines"][:first] + [renamed_line(it["lines"][first], it["name"])] + it["lines"][first + 1:])
            continue
        out.extend(it["lines"])
    print("\n".join(out))
    _write_menu(every, {it["key"] for it in every} - {it["key"] for it in shown})
    return 0


if __name__ == "__main__":
    sys.exit(main())
