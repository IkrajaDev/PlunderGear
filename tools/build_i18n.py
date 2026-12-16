#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The texts to translate and the state of each language (plundergear/i18n/<code>.json).

    python3 tools/build_i18n.py keys                 how many texts the code shows (and where)
    python3 tools/build_i18n.py check [code ...]     per language: missing, no longer used, broken holes
    python3 tools/build_i18n.py missing CODE [N]     the first N missing texts as JSON ({"English": ""})
    python3 tools/build_i18n.py merge CODE FILE      a filled JSON into the language (keeps what is there)
    python3 tools/build_i18n.py prune CODE           drops texts the code no longer shows

A text is found in the code by where it is: a string that reads as words (not a command, a path, a key it is
compared with or looked up by). An f-string is a text with holes: f"Updated {days} days ago" ->
"Updated {days} days ago" (a hole that is no plain name or attribute gets a number: {0}, {1}).
`check` exits 1 when a translation lost or invented a hole - the quick test runs it."""

import ast
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "plundergear"
DIR = SRC / "i18n"
LANGS = ("de", "es", "fr", "hu", "pl", "pt_br", "ru", "uk")
SKIP_FILES = {"selftest.py", "dryrun.py", "perf_guard.py", "i18n.py", "cli.py", "constants.py", "sectors_root.py"}
# calls whose strings are no text for a person: commands, keys, patterns, files, settings, styles
NOT_TEXT_CALLS = {
    "get", "pop", "setdefault", "startswith", "endswith", "match", "search", "sub", "subn", "compile", "findall",
    "finditer", "fullmatch", "split", "rsplit", "partition", "rpartition", "replace", "find", "rfind", "index",
    "count", "strip", "lstrip", "rstrip", "removeprefix", "removesuffix", "open", "Path", "require_version",
    "getattr", "setattr", "hasattr", "delattr", "listdir", "isdir", "isfile", "exists", "stat", "lstat", "run",
    "Popen", "check_output", "check_call", "call", "call_sync", "_kread", "_kwrite", "_ini_set", "_shell_set",
    "print", "getenv", "sysconf", "blkid", "read_int", "_read", "_write", "add_class", "remove_class",
    "has_class", "connect", "emit", "set_name", "add_named", "get_child_by_name", "set_visible_child_name",
    "lookup_icon", "new_from_icon_name", "set_from_icon_name", "encode", "decode", "load_from_data",
    "set_property", "get_property", "getboolean", "has_section", "has_option", "set_value", "get_value", "_run",
    "_sh", "sh", "spawn", "_js", "_kwin_call", "_kwin_prop", "_kwin_set", "debug", "warning", "error",
    "critical", "exception", "which", "join", "joinpath", "glob", "rglob", "write", "write_text", "mkdir",
    "unlink", "rename", "copy", "copy2", "move", "rmtree", "chmod", "chown", "symlink_to", "expanduser",
    "environ", "putenv", "unsetenv", "add_argument", "set_icon_name", "icon", "_icon", "icon_image",
    "set_from_file", "new_from_file", "new_from_file_at_scale", "from_string", "loads", "dumps", "load", "dump",
    "fnmatch", "pkg", "_pkg", "has", "installed", "is_installed", "_service", "systemctl", "_systemctl",
    "set_wmclass", "set_role", "set_icon_from_file", "set_application_id", "lookup", "set_accels_for_action",
    "add_action", "lookup_action", "SimpleAction", "new_for_path", "new_for_uri", "show_uri", "open_uri",
    "_open_url", "open_url", "xdg_open", "_xdg", "set_css_name", "_style", "_css", "rgba", "parse",
    "set_default_icon_name", "struct", "unpack", "pack", "iglob", "realpath", "abspath", "basename", "dirname",
    "_kw", "_layout", "read_text", "read_bytes", "format_map", "translate", "maketrans", "center", "ljust",
    "rjust", "zfill", "fromisoformat", "strftime", "strptime", "_cmd", "_root_cmd", "root", "_root", "_pkexec",
    "pkexec", "_pacman", "pacman", "_flatpak", "flatpak", "_yay", "_paru", "_aur", "add_tick_callback",
    "_fa_run", "_at_once", "phase", "_step_cmd", "arcname", "_dbus", "dbus_call",
}
# shown, but in a place the scan reads as code (tuples of pairs, combo ids, one lower-case word)
EXTRA_KEYS = [
    # grub_view.py: the busy / done lines passed along to _root() (System > GRUB)
    "Making the new menu and checking it…", "Saved - GRUB shows this menu from the next start.",
    "Reading the menu…", "Putting GRUB's own menu back…", "GRUB's own menu and countdown are back.", "seconds",
    "This computer doesn't start with GRUB.",
    # grub_root.py Add Windows: its @@INFO / @@FAIL lines and the busy / done lines (user 12-16)
    "Looking for Windows…", "Windows added - you'll see it in the menu from the next start.",
    "No Windows on this computer.", "os-prober couldn't be installed - is another install running?",
    # sectors_root.py (root side, not scanned): what its @@WHERE / @@FIX lines say, shown in the Bad sectors window
    "free space", "the file system's own records", "the file system's own records (it keeps a second copy)",
    "the partition table", "the backup partition table", "space outside the parts", "swap",
    "the Windows file system's boot sector", "the Windows file system's boot sector (its copy is fine)",
    "the Windows file system's own records", "already set aside as bad by Windows (chkdsk)",
    "already set aside as bad by the file system", "the start of a drive without parts",
    "the Windows file system can't be read around it - start Windows and run chkdsk /r on it",
    "the file system's own structure can't be read here - its check (fsck) repairs it",
    "the file system's own structure can't be read here - its check (xfs_repair) repairs it",
    "the file system's own structure can't be read here - btrfs check / a backup",
    "an encrypted part", "an LVM part", "a RAID part", "a FAT part", "an exFAT part",
    "a part without a known file system", "a Btrfs data area (it doesn't mount, so no file names)",
    "the boot sector's copy can't be read", "{0} is in use - close what uses it and try again",
    "The drive changed since it was looked at (another drive in its place?). Look again.",
"of {0}", "{gone} removed", "before updates", "after updates", "before clean-ups", "hours", "minutes", "{0} is in your launchers",
              "{wear}% worn", "{size} written", "{size} free",
              "community-made packages", "{u} waiting", "{0} h", "{0} h ({1} y)", "{0} picks", "{0} more", "{n} from {0}", "{0} from {1}", "{votes} vote{0}", "{0} installed", "{cpu_threads} threads",
              "installed", "through {net_name}", "{0} times", "{name} mirrors", "{new_n} new", "{nsel} selected",
              "{0} selected", "{u} update{0}", "Module {0}", "unallocated", "data lost", "moved", "desktop", "desktops", "stays",
              "yesterday", "never", "yours", "{0} of {n}", "{n} programs",
              "No text found there.", "Copied to the clipboard",          # ocr.sh
              "{name} closed", "every hour", "every minute", "every {n} hours", "every {n} minutes",
              "Unmounting", "Mounting", "Locking", "Unlocking", "Mounted:", "Health problem", "no partition table",
              "This kind can't be checked here.", "Moving the data", "installed by another tool", "  (recommended)",
              " - what most games are better with.", " - yours stay as they are.", " - updates skip it",
              " - try it again from its own page.", " - switch it on to install it", " has those keys",
              "Your own files and settings were kept.", "services on old files", "{0} things", "your programs and settings",
              "showing those pictures", "microphone noise filter", "Keep {0} at its version", "Switch to CachyOS's build: ",
              "Remove CachyOS's package source", "your distro's alias", "snapshot taken",
              "the [cachyos] line in pacman.conf · its keyring, mirror list and signing key",
              "The new version couldn't be fetched.", "The new version couldn't be installed.",
              ("MESA_SHADER_CACHE_MAX_SIZE=12G and the NVIDIA one (/etc/environment.d) - from the next login."),
              # exact.py's notes (they name a path)
              "Every package in /var/cache/pacman/pkg is checked first: the broken ones are deleted.",
              ("Files in the way that no package owns move to /var/lib/plundergear/conflict-backup, then the update "
               "runs again.")]

NOT_TEXT_KWARGS = {"name", "key", "id", "icon", "icon_name", "css", "css_class", "kind", "stdin", "path", "arcname",
                   "cmd", "command", "run", "unit", "service", "pkg", "package", "url", "uri", "role", "group",
                   "action", "file", "fmt", "brand_px", "pill_px"}


def reads_as_words(v: str) -> bool:
    v = re.sub(r"</?[a-z]+(\s[^<>]*)?>", "", v).strip()      # markup: the words between the tags
    v = re.sub(r"\{\w*\}", "", v)                          # holes of a .format() text
    if (re.search(r";(\S|$)|[\[\]$`|]|\w\(|function|\bvar\b|\\n|\{|\}|\w=\S|==|<[A-Za-z/!]|[<>]=", v)
            or v.count("\n") > 3):
        return False                                    # code: a script, a config, a pattern
    if not re.search(r"[A-Za-z]{2}", v) or "{{" in v or "}}" in v:
        return False
    if v.startswith("/") and " " in v and re.search(r"\b(the|in|of|and|a)\b", v):
        return True                                     # "/etc/pacman.d in the file manager"
    if v.startswith(("/", "-", "org.", "hu.", "com.", "io.", "#", "~", "$", "%", "http", "file:", "@", "*",
                     "[", "^", "(?", "\\")):
        return False
    if re.fullmatch(r"[a-z0-9_.:+@=-]+", v):            # one lower-case token: a key, a package, a command
        return False
    if re.fullmatch(r"[A-Z0-9]*_[A-Z0-9_]*", v):        # a CONSTANT_NAME (a HEADING is a text)
        return False
    if re.fullmatch(r"[\w.-]+\.(py|sh|svg|png|json|conf|desktop|service|timer|qml|css|txt|ini|rules|policy)", v):
        return False
    if " " not in v:                                    # one word: a Capitalised word is a text (Close, Apply)
        return bool(re.fullmatch(r"[A-Z][a-z\u00c0-\u024f']+[.…!?:]?|[A-Z]{2,}(-[A-Z]+)?s?|[A-Z][a-z]+-[a-z]+", v))
    if re.fullmatch(r"[a-z0-9_.:/=-]+( [a-z0-9_.:/=+\-]+)+", v) and not re.search(r"\b(the|a|an|is|to|of|"
                                                                                  r"and|or|in|on|it|no|at|with|for|by|from|not|yet|all|up|out|off|more|less|new|old|your|this|that|its|be|are|"
                                                                                  r"was|will|can|per|as|if|so|than|then|when|what|here|now|still|just|only|also|too|very|"
                                                                                  r"one|some|any|none|every|each|left|right|done|running|working|looking|hours|minutes|days|"
                                                                                  r"selected|installed|games|votes?|picks?|ago|first|last|next|back|again|kept|free|used)\b", v):
        return False                                    # "pacman -Syu --noconfirm": a command line
    return True


def _hole_name(expr: ast.AST, src: str) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return expr.attr
    return ""


def _template(node: ast.JoinedStr, src: str):
    out, n, seen = "", 0, {}
    words = ""
    for v in node.values:
        if isinstance(v, ast.Constant):
            out += v.value.replace("{", "{{").replace("}", "}}") if False else v.value
            words += v.value
        else:
            seg = ast.get_source_segment(src, v.value) or f"#{n}"
            name = _hole_name(v.value, src)
            if not name:
                name = str(n)
                n += 1
            elif name in seen and seen[name] != seg:
                name = f"{name}{len(seen)}"
            seen.setdefault(name, seg)
            out += "{" + name + "}"
    return out, words


def keys():
    found = {}
    for f in sorted(SRC.glob("*.py")):
        if f.name in SKIP_FILES:
            continue
        src = f.read_text(encoding="utf-8")
        tree = ast.parse(src)
        parent = {}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n):
                parent[c] = n
        docs = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and n.body \
                    and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
                docs.add(n.body[0].value)
        inner = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.JoinedStr):
                inner.update(v for v in n.values if isinstance(v, ast.Constant))
                for v in n.values:
                    if isinstance(v, ast.FormattedValue) and v.format_spec is not None:
                        inner.update(ast.walk(v.format_spec))
        for n in ast.walk(tree):
            if n in docs or n in inner:
                continue
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                text, words = n.value, n.value
            elif isinstance(n, ast.JoinedStr):
                text, words = _template(n, src)
                if not re.search(r"[A-Za-z]{2}", words) or not re.search(r"[A-Za-z]{2}.*\s|\s.*[A-Za-z]{2}",
                                                                       words.strip() or "x"):
                    if not re.search(r"[A-Za-z]{4}", words):
                        continue
            else:
                continue
            if not reads_as_words(words if isinstance(n, ast.JoinedStr) else text):
                if not (isinstance(n, ast.JoinedStr) and re.search(r"[A-Za-z]{3,} [a-z]{2,}", words)):
                    continue
            if _not_text_place(n, parent):
                continue
            found.setdefault(text, []).append(f"{f.name}:{n.lineno}")
    for text in EXTRA_KEYS:                             # texts the scan can't see as texts
        found.setdefault(text, []).append("EXTRA_KEYS")
    # the panel buttons (QML): every tr("…") there
    for f in sorted((SRC / "assets" / "plasmoid").glob("*/contents/ui/*.qml")):
        for n, line in enumerate(f.read_text(encoding="utf-8").split("\n"), 1):
            for m in re.finditer(r'\btr\("((?:[^"\\]|\\.)*)"\)', line):
                text = m.group(1).encode().decode("unicode_escape").encode("latin-1").decode("utf-8")
                found.setdefault(text, []).append(f"{f.parent.parent.parent.name}:{n}")
    return found


def _not_text_place(n, parent) -> bool:
    p, child = parent.get(n), n
    while p is not None and isinstance(p, (ast.BinOp, ast.IfExp, ast.BoolOp)):  # "a" + x, "a" if c else "b"
        child, p = p, parent.get(p)
    if isinstance(p, ast.Compare):
        return True
    if isinstance(p, ast.Dict) and child in p.keys:
        return True
    if isinstance(p, ast.Subscript) and child is p.slice:
        return True
    if isinstance(p, (ast.List, ast.Tuple, ast.Set)):
        # a list of words: a command line ["pacman", "-S", ...] when it sits in a call that runs things
        gp = parent.get(p)
        if isinstance(p, ast.Tuple) and isinstance(p.elts[0], ast.Constant) and p.elts[0].value == "run":
            return True                                 # an exact.Step: a command line
        if isinstance(gp, ast.Call) and _call_name(gp) in NOT_TEXT_CALLS:
            return True
        if isinstance(gp, ast.Compare):
            return True
    if isinstance(p, ast.keyword):
        if p.arg in NOT_TEXT_KWARGS:
            return True
        p = parent.get(p)
    if isinstance(p, ast.Call):
        if p.func is child:
            return True
        if _call_name(p) == "stat" and len(p.args) > 1:  # the Deck's card.stat(key, "Caption"), not os.stat
            return child is p.args[0]
        if isinstance(p.func, ast.Attribute) and p.func.value is child:   # "…".format(), ", ".join()
            return _call_name(p) not in ("format",)
        if _call_name(p) == "get" and len(p.args) == 2 and child is p.args[1]:      # names.get(x, "This text")
            first = child.values[0] if isinstance(child, ast.JoinedStr) and child.values else child
            v = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else ""
            return not (" " in v.strip() or v[:1].isupper())
        return _call_name(p) in NOT_TEXT_CALLS
    if isinstance(p, ast.Attribute):                     # "…".something
        return True
    return False


def _call_name(c: ast.Call) -> str:
    f = c.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _load(code: str) -> dict:
    p = DIR / f"{code}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save(code: str, data: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    meta = {k: v for k, v in data.items() if k.startswith("@")}
    rest = {k: data[k] for k in sorted(k for k in data if not k.startswith("@"))}
    (DIR / f"{code}.json").write_text(json.dumps({**meta, **rest}, ensure_ascii=False, indent=1) + "\n",
                                      encoding="utf-8")


HOLE = re.compile(r"\{(\w+)(?::[^{}]*)?\}")


def _holes(s: str) -> set:
    return set(HOLE.findall(s))


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "check"
    if cmd == "keys":
        k = keys()
        print(f"{len(k)} texts, {sum(len(t.split()) for t in k)} words")
        by = {}
        for t, where in k.items():
            by[where[0].split(":")[0]] = by.get(where[0].split(":")[0], 0) + 1
        print(sorted(by.items(), key=lambda x: -x[1]))
        if len(argv) > 2:
            for t, where in k.items():
                if where[0].startswith(argv[2]):
                    print(f"{where[0]}: {t!r}")
        return 0
    if cmd == "check":
        k = keys()
        bad = 0
        for code in argv[2:] or [p.stem for p in sorted(DIR.glob("*.json"))]:
            data = _load(code)
            have = {t for t, v in data.items() if v and not t.startswith("@")}
            miss = [t for t in k if t not in have and not t.startswith("@")]   # "@@…": protocol lines
            gone = [t for t in have if t not in k]
            broken = [t for t in have if t in k and _holes(t) != _holes(data[t])
                      and not (_holes(data[t]) <= _holes(t))]
            print(f"{code}: {len(have) - len(gone)}/{len(k)} translated, {len(miss)} missing, "
                  f"{len(gone)} no longer used, {len(broken)} with wrong holes")
            for t in broken[:20]:
                print(f"   holes: {t!r} -> {data[t]!r}")
            bad += len(broken)
        return 1 if bad else 0
    if cmd == "missing":
        code, n = argv[2], int(argv[3]) if len(argv) > 3 else 200
        data = _load(code)
        k = keys()
        miss = [t for t in k if not data.get(t)]
        print(json.dumps({t: "" for t in miss[:n]}, ensure_ascii=False, indent=1))
        print(f"# {len(miss)} missing", file=sys.stderr)
        return 0
    if cmd == "merge":
        code, path = argv[2], argv[3]
        data = _load(code)
        new = json.loads(Path(path).read_text(encoding="utf-8"))
        added = 0
        for t, v in new.items():
            if v:
                data[t] = t if v == "=" else v             # "=": the same as the English
                added += 1
        _save(code, data)
        print(f"{code}: {added} texts merged")
        return 0
    if cmd == "prune":
        code = argv[2]
        data = _load(code)
        k = keys()
        _save(code, {t: v for t, v in data.items() if t.startswith("@") or t in k})
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
