# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Translations (user 12-06).

The texts are written in English in the code. Each language is one file, plundergear/i18n/<code>.json:
{"English text": "translation"}. The English text is the key, so the code stays readable and a changed English
text simply shows in English until it is translated again (tools/build_i18n.py lists what is missing).

Two ways a text gets translated:
  - _("Text size") / _("{n} updates", n=3) in the code (values filled in after translating);
  - every text the window shows passes tr() on its way to GTK (Label, Button, tooltip, title, placeholder,
    Pango drawing - hooked once by hook()), so a plain "Check again" in the code is translated too.

A text built from values in the code, f"Updated {days} days ago", is a key with named holes:
"Updated {days} days ago" (an expression that is no plain name: {0}, {1}, ...); tr() recognises "Updated 11 days ago" by it and fills the translation's holes.
What a hole holds is translated as well (one level), so "{0} from {1}" with "the AUR" in it reads right.

Plural words in a translation (Polish, Russian, Ukrainian, ...): {0:plik|pliki|plików} picks the form for the
number in hole 0 ({days:...} for a named one) (one | few | many by the language's rule; two forms = one | other)."""

import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# shown in their own language in the pickers (Settings, first start)
LANGUAGE_NATIVE_NAMES: Dict[str, str] = {
    "de": "Deutsch", "en": "English", "es": "Español", "fr": "Français", "hu": "Magyar", "pl": "Polski",
    "pt_br": "Português (Brasil)", "ru": "Русский", "uk": "Українська",
}
LANGUAGE_ORDER: List[str] = sorted(LANGUAGE_NATIVE_NAMES, key=lambda c: LANGUAGE_NATIVE_NAMES[c])
DIR = Path(__file__).resolve().parent / "i18n"
# the languages that have their texts already (a file in plundergear/i18n)
AVAILABLE = tuple(["en"] + sorted(p.stem for p in DIR.glob("*.json") if p.stem in LANGUAGE_NATIVE_NAMES))

class Raw(str):
    """A text of somebody else's (an Arch news title): shown as it is, never translated."""


_KEPT = set()


class Made(Raw):
    """A text put together from translated pieces: shown as it is, and made again when the language changes."""
    make = None


def made(make) -> Made:
    out = Made(make())
    out.make = make
    return out


def keep(*names: str) -> None:
    """Names somebody else gave (a drive called Games, a command called update): inside a put-together text they
    stay as they are."""
    _KEPT.update(n for n in names if n)


_HOLE = re.compile(r"\{(\w+)\}")
# short texts that start with a count or a size; with any words in the hole they would fit half the sentences
_COUNTED = re.compile(r"\{(?!name\})\w+\} (?:h|h \(\{\w+\} y\)|picks|more|installed|threads|times|new|selected|free|written|waiting|"
                      r"from \{\w+\}|vote\{\w+\}|update\{\w+\}|things)")
_PLURAL = re.compile(r"\{(\w+):([^{}|]*(?:\|[^{}|]*)+)\}")

_state = {"lang": None, "misses": None}
_EXACT: Dict[str, str] = {}
_UPPER: Dict[str, str] = {}                               # "CLOCK" -> the translation of "Clock" in capitals
_TEMPLATES: List[Tuple[str, "re.Pattern", str]] = []     # (longest literal part, regex, translation)
_WHOLE: Dict[str, str] = {}                               # texts with holes as they are, for _()
_CACHE: Dict[str, str] = {}
_STARTS: Dict[str, List[str]] = {}                        # texts another one may follow, by their first letters
_ENDS: List[str] = []                                     # texts that follow another one: " - yours stay…"


def language() -> str:
    lang = os.environ.get("PLUNDERGEAR_LANG")
    if not lang:
        from plundergear import settings
        lang = settings.get("language", "en")
    return lang if lang in AVAILABLE else "en"


def _load() -> None:
    lang = _state["lang"] = language()
    _EXACT.clear()
    _TEMPLATES.clear()
    _WHOLE.clear()
    _UPPER.clear()
    _CACHE.clear()
    _STARTS.clear()
    _ENDS.clear()
    if os.environ.get("PLUNDERGEAR_I18N_MISSES") and _state["misses"] is None:
        _state["misses"] = set()
        import atexit
        atexit.register(_write_misses)
    if lang == "en":
        return
    try:
        data = json.loads((DIR / f"{lang}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for en, tr_ in data.items():
        if not tr_ or en.startswith("@"):            # "@meta": notes, not texts
            continue
        if _HOLE.search(en):
            _TEMPLATES.append(_template(en, tr_))
            _WHOLE[en] = tr_
        else:
            _EXACT[en] = tr_
    _UPPER.update({k.upper(): v.upper() for k, v in _EXACT.items() if not k.isupper()})
    for k in sorted(_EXACT, key=len, reverse=True):
        if len(k) >= 14 and " " in k.strip():
            _STARTS.setdefault(k[:8], []).append(k)
        if len(k) >= 8 and not k[0].isalnum() and k[0] in " ,.(" and re.search(r"[a-z]{3}", k):
            _ENDS.append(k)
    _TEMPLATES.sort(key=lambda t: -t[3])               # the most specific (most fixed words) first


def _template(en: str, tr_: str):
    en, tr_ = en.strip(), tr_.strip()                  # the spaces around it are the text's own (_find)
    parts = _HOLE.split(en)                            # literal, hole, literal, hole, ...
    rx, longest = "", ""
    for i, p in enumerate(parts):
        if i % 2:
            # a hole glued to a word ("update{0}", "inside{n}") is an ending that may be empty
            glued = i > 1 and parts[i - 1][-1:].isalpha() or i == 1 and parts[0][-1:].isalpha()
            body = ".*?" if glued else ".+?"
            if i == 1 and not parts[0] and _COUNTED.fullmatch(en):    # "{0} picks": a number, not any words
                body = r"\d[\d.,\u00a0 ]*(?:[kKMGT]i?B)?"
            rx += f"(?P<h{p}>{body})" if f"(?P<h{p}>" not in rx else f"(?P=h{p})"
        else:
            rx += re.escape(p)
            if len(p.strip()) > len(longest):
                longest = p.strip()
    return longest, re.compile(rx, re.S), tr_, len(re.sub(r"\s+", " ", _HOLE.sub("", en)))


def _plural_form(n: int, forms: List[str]) -> str:
    lang = _state["lang"]
    if len(forms) == 2:
        one = n in (0, 1) if lang in ("fr", "pt_br") else n == 1
        return forms[0] if one else forms[1]
    few = n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14)
    if lang == "pl":
        idx = 0 if n == 1 else 1 if few else 2
    else:                                              # ru, uk
        idx = 0 if n % 10 == 1 and n % 100 != 11 else 1 if few else 2
    return forms[min(idx, len(forms) - 1)]


def _fill(tr_: str, vals: Dict[str, str]) -> str:
    def plural(m):
        v = vals.get(m.group(1), "")
        whole_n = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", v)               # "5,592" counts as 5592, not as 5
        digits = re.sub(r"[^\d]", "", re.split(r"[.,]", whole_n)[0])
        return _plural_form(int(digits) if digits else 0, m.group(2).split("|"))
    out = _PLURAL.sub(plural, tr_)
    return _HOLE.sub(lambda m: vals.get(m.group(1), m.group(0)), out)


def _inner(v: str, depth: int) -> str:
    """A hole's value: translated too when it is a text of ours (a list "a, b" piece by piece)."""
    if depth > 2 or v in _KEPT or not re.search(r"[A-Za-z]{2}", v):
        return v
    t = _find(v, depth + 1) or _pieces(v, 2)
    if t is not None:
        return t
    if ", " in v:
        parts = v.split(", ")
        done = [_find(p, depth + 1) for p in parts]
        if any(d is not None for d in done):
            return ", ".join(d if d is not None else p for d, p in zip(done, parts))
    return v


def _find(text: str, depth: int = 0) -> Optional[str]:
    hit = _EXACT.get(text)
    if hit is not None:
        return hit
    s = text.strip()
    if s != text and s in _EXACT:                       # " Text " -> its translation, the spaces kept
        return text.replace(s, _EXACT[s], 1)
    if s and s == text:                                 # "Text" of a key kept with a space: "Text " + x
        for k in (s + " ", " " + s):
            if k in _EXACT:
                return _EXACT[k].strip()
    for lit, rx, tr_, _n in _TEMPLATES:
        if lit and lit not in s:
            continue
        m = rx.fullmatch(s)
        if m:
            raw = m.groupdict()
            if any(sep in v and sep not in tr_ for v in raw.values() for sep in (" · ", "\n")) \
                    or any(_SENTENCE.search(v) for v in raw.values()):      # more than a value: sentences
                continue
            vals = {k[1:]: _inner(v, depth) for k, v in raw.items()}
            done = _fill(tr_, vals)
            return done if s == text else text.replace(s, done, 1)
    if text.isupper() and _UPPER:                       # a heading put in capitals by the code: "MAX TEMPERATURE"
        hit = _UPPER.get(text)
        if hit is not None:
            return hit
    if depth <= 1 and text[:1].isalpha():               # the key kept its leading space: " Last full update {0}."
        hit = _find(" " + text, depth + 1)
        if hit is not None:
            return hit.lstrip()
    if depth <= 2 and text[:1].islower() and " " in text:   # put in small letters by the code: "looks every hour"
        hit = _find(text[0].upper() + text[1:], depth + 1)
        if hit is not None:
            return hit[0].lower() + hit[1:]
    return None


def _glued(text: str, one, loose: bool) -> Optional[str]:
    """A whole text of ours + a value or another text, put together in the code: "Storm behind … (" + "SDDM" + ").",
    "GameMode, MangoHud" + " - what most games are better with.". loose: also when the other part stays English."""
    def other(part: str) -> Optional[str]:
        hit = one(part)
        return part if hit is None and (loose or not re.search(r"[a-z]{3}", part)) else hit

    for k in _STARTS.get(text[:8], ()):                 # the longest first
        rest = text[len(k):]
        if rest.startswith(" (") and rest.rstrip(".").endswith(")"):
            continue                                    # "Title (why)": _PAREN below
        if rest and text.startswith(k) and not (k[-1].isalnum() and rest[0].isalnum()):
            hit = other(rest)
            if hit is not None:
                return _EXACT[k] + hit
    for k in _ENDS:
        for dot in ("", "."):                           # " - updates skip it" + "."
            if text.endswith(k + dot) and len(text) > len(k + dot):
                hit = other(text[:-len(k + dot)])
                if hit is not None:
                    return hit + _EXACT[k] + dot
    return None


_SEPS = ("\n", "  ·  ", " · ", None, " – ", " - ")         # None: sentence by sentence, before a dash in one splits
_LEAD = re.compile(r"(\s*(?:\d+\.?\s+(?=[A-Z“])|[•▸▾▴✓✔⚠→-]\s+))(.+)", re.S)    # "1  Pick the file", "✓ Done"
_PAREN = re.compile(r"(.+?) \((.+)\)([.]?)", re.S)                 # "Title (why)"
_SENTENCE = re.compile(r"(?<=[.!?…])( +)(?=[A-Z“\"(])")


def _pieces(text: str, depth: int = 0) -> Optional[str]:
    """A text put together in the code ("What it changes: " + x, a · b · c, sentence + sentence): no key fits the
    whole, so its pieces are translated one by one - each piece a text of ours, the rest kept as it is."""
    if depth > 3:
        return None

    def one(piece: str) -> Optional[str]:
        if piece in _KEPT or not re.search(r"[A-Za-z]{2}", piece):
            return None
        hit = _find(piece, 1)
        if hit is None and piece + "." in _EXACT:           # "No Wi-Fi here" where the key is "No Wi-Fi here."
            hit = _EXACT[piece + "."].rstrip(".")
        return hit or _pieces(piece, depth + 1)

    if text.endswith(".") and not re.search(r"[,:.!?] ", text):     # "1 thing to fix." of "{n} thing{0} to fix"
        hit = _find(text[:-1], 1)
        if hit is not None:
            return hit + "."
    head, colon, tail = text.partition(": ")           # "Now: " + a value, "What it changes: " + a note
    if colon and len(head) < 40 and head not in _KEPT:
        h = _EXACT.get(head + ": ") or (_EXACT.get(head + ":") or "")
        h = h + (" " if h.endswith(":") else "") if h else (_EXACT[head] + ": " if head in _EXACT else "")
        if not h and head.upper() in _EXACT and not head.isupper():      # "System drive: " of the card SYSTEM DRIVE
            h = _EXACT[head.upper()].capitalize() + ": "
        if h:
            return h + (one(tail) or tail)
    hit = _glued(text, one, False)
    if hit is not None:
        return hit
    m = _LEAD.fullmatch(text)
    if m:                                                   # "0 of 14 are on. One click…": by sentence first
        t = _find(m.group(2), 1) if len(_SENTENCE.split(text)) > 1 else one(m.group(2))
        if t is not None:
            return m.group(1) + t
    if text.endswith((".", "…")) and text[:-1] in _EXACT:   # "Text." where the key is "Text"
        return _EXACT[text[:-1]] + text[-1]
    for sep in _SEPS:
        if sep is None:
            parts = _SENTENCE.split(text)              # sentence, spaces, sentence, ...
            if len(parts) > 1:
                out, i, found = "", 0, False
                while i < len(parts):
                    # a text of ours can be several sentences long: the longest run that is one comes first
                    run = next((n for n in range(len(parts), i + 1, -2) if "".join(parts[i:n]) in _EXACT), i + 1)
                    piece = "".join(parts[i:run])
                    hit = _EXACT.get(piece) or one(piece)
                    found = found or hit is not None
                    out += (hit if hit is not None else piece) + (parts[run] if run < len(parts) else "")
                    i = run + 1
                if found:
                    return out
        elif sep in text:
            parts = text.split(sep)
            # a piece that is a key with its separator (" · in the boot menu") counts too
            done = [one(p) if i == 0 else
                    ((lambda w: w[len(sep):] if w and w.startswith(sep) else w)(_find(sep + p, 1)) or one(p))
                    for i, p in enumerate(parts)]
            if any(d is not None for d in done):
                return sep.join(d if d is not None else p for d, p in zip(done, parts))
    m = _PAREN.fullmatch(text)
    if m:
        a = one(m.group(1))
        b = _EXACT.get(f" ({m.group(2)})", "").strip()[1:-1] or one(m.group(2))
        if a is not None or b is not None:
            return f"{a or m.group(1)} ({b or m.group(2)}){m.group(3)}"
    if ", " in text:                                    # a list: piece by piece
        parts = text.split(", ")
        done = [one(p) for p in parts]
        if any(d is not None for d in done):
            return ", ".join(d if d is not None else p for d, p in zip(done, parts))
    return _glued(text, one, True)


_ARTICLE = re.compile(r"\b([Aa])\(z\) (?=(\W*)(\w+))")


def _article(text: str) -> str:
    """Hungarian "a(z) X": a or az, by how X starts when it is said."""
    def pick(m):
        w = m.group(3)
        if not m.group(2) and w in ("a", "az", "A", "Az"):       # the value brought its own
            return ""
        if w[0].isdigit():
            n = re.match(r"\W*(\d{1,3}(?:[, \u00a0]\d{3})+|\d+)", text[m.end():])
            digits = re.sub(r"\D", "", n.group(1))
            vowel = digits[0] == "5" or digits[0] == "1" and len(digits) % 3 == 1      # öt…, egy, ezer, egymillió
        elif w.isupper() and len(w) <= 3:                        # said letter by letter: az SSD, a KDE
            vowel = w[0] in "AEFILMNORSUXY"
        else:
            vowel = w[0].lower() in "aáeéiíoóöőuúüű" or w.startswith("NVIDIA")
        return m.group(1) + ("z " if vowel else " ")
    return _ARTICLE.sub(pick, text)


def tr(text):
    """Any text on its way to the screen: its translation, or itself."""
    if not text or not isinstance(text, str) or isinstance(text, Raw):
        return text
    if _state["lang"] is None:
        _load()
    hit = _CACHE.get(text)
    if hit is not None:
        return hit
    out = (_find(text) or _pieces(text)) if (_EXACT or _TEMPLATES) else None
    if out is None:
        out = text
        if _state["misses"] is not None and re.search(r"[A-Za-z]{3}", text):
            _state["misses"].add(text)
    elif "(z) " in out and _state["lang"] == "hu":
        out = _article(out)
    if len(_CACHE) > 6000:
        _CACHE.clear()
    _CACHE[text] = out
    if out != text:
        _came_from(out, text)
    if out not in _EXACT:
        _CACHE.setdefault(out, out)                     # a translated text can pass here again: it is done
    return out


def whole(text: str) -> str:
    """A program's description: ours (the picks) has a translation as a whole, anybody else's stays as it is."""
    if _state["lang"] is None:
        _load()
    return made(lambda: _EXACT.get(text, text)) if text else text


def _(text: str, **values) -> str:
    if not values:
        return tr(text)
    if _state["lang"] is None:
        _load()
    if text not in _WHOLE:
        out = tr(text).format(**values)
    else:
        out = _fill(_WHOLE[text], {k: str(v) for k, v in values.items()})       # the number picks the plural form
        out = _article(out) if "(z) " in out and _state["lang"] == "hu" else out
    vals = {k: source(v) if isinstance(v, str) else v for k, v in values.items()}

    def again():
        return _(text, **{k: (v.make() if isinstance(v, Made) and v.make else v if v == values[k] else tr(v))
                          for k, v in vals.items()})
    _came_from(out, again)
    return out


# ------------------------------------------------------------------ another language while it runs (user 12-07)
# Every widget remembers the English it was given (hook() below); switch() gives it to it again in the new language:
# no window is built anew, so running jobs, the open page and what was typed stay.
_BACK: Dict[str, object] = {}                             # a translated text -> its English, or how to make it again
_WIDGETS: list = []                                       # GObject weak refs: Python's own die with the wrapper, which
_sweep = [4000]                                           # PyGObject drops and makes again while the widget lives


def _watch(w) -> None:
    _WIDGETS.append(w.weak_ref())
    if len(_WIDGETS) > _sweep[0]:                         # the gone ones out, now and then
        _WIDGETS[:] = [r for r in _WIDGETS if r() is not None]
        _sweep[0] = max(4000, 2 * len(_WIDGETS))


def _came_from(out: str, src) -> None:
    if len(_BACK) > 20000:
        _BACK.clear()
    _BACK[out] = src


def source(text: str):
    """What a text on its way to a widget was made from: English, or a Made."""
    if isinstance(text, Raw) or text in _EXACT:
        return text
    src = _BACK.get(text)
    if src is None:
        return text
    if isinstance(src, str):
        return src
    out = Made(text)
    out.make = src
    return out


_LETTERS = re.compile(r"[^\W\d_]")


def _remember(w, slot: str, name: str, text, args=()) -> None:
    kept = getattr(w, "_pg_src", None)
    if not isinstance(text, str) or not _LETTERS.search(text):
        if kept:
            kept.pop(slot, None)                          # numbers only: the same in every language
        return
    if kept is None:
        kept = w._pg_src = {}
        _watch(w)
    kept[slot] = (name, source(text), args)


def given(w) -> str:
    """What a label was given (English), to hand on to another widget."""
    kept = getattr(w, "_pg_src", None) or {}
    return kept["label"][1] if "label" in kept else w.get_text()


def switch(lang: str) -> None:
    """The whole app in another language, at once. Main thread."""
    if os.environ.get("PLUNDERGEAR_LANG"):
        os.environ["PLUNDERGEAR_LANG"] = lang             # a test copy's language
    _load()
    _BACK.clear()
    for w in [r() for r in _WIDGETS]:
        if w is None:
            continue
        for name, src, args in list(getattr(w, "_pg_src", {}).values()):
            getattr(w, name)(made(src.make) if isinstance(src, Made) and src.make else src, *args)
        rows = getattr(w, "_pg_rows", None)
        if rows:
            for row in w.get_model():
                src = rows.pop(row[0], None)
                if src is not None:
                    row[0] = tr(src)
                    rows[row[0]] = src


def same(shown: str, en: str) -> bool:
    """A widget's text (as the screen has it, translated) is this English text."""
    return shown == en or shown == tr(en)


def write_widget_texts(lang: Optional[str] = None) -> None:
    """The panel buttons (QML, inside Plasma) read their texts from ~/.config/plundergear/widget-texts.json:
    the language's texts without holes (the buttons put their pieces together themselves); English: {}.
    lang: another one than the app's own."""
    if lang is None:
        if _state["lang"] is None:
            _load()
        lang, texts = _state["lang"], _EXACT
    else:
        try:
            texts = {k: v for k, v in json.loads((DIR / f"{lang}.json").read_text(encoding="utf-8")).items()
                     if v and not k.startswith("@") and not _HOLE.search(k)}
        except (OSError, ValueError):
            texts = {}
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "plundergear"
    data = json.dumps(texts if lang != "en" else {}, ensure_ascii=False)
    path = cfg / "widget-texts.json"
    try:
        if path.exists() and path.read_text(encoding="utf-8") == data:
            return
        cfg.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _write_misses():
    path = os.environ.get("PLUNDERGEAR_I18N_MISSES")
    if path and _state["misses"]:
        sep = "\n\x1e\n"
        try:
            old = set(Path(path).read_text(encoding="utf-8").split(sep)) if os.path.exists(path) else set()
            Path(path).write_text(sep.join(sorted((old | _state["misses"]) - {""})), encoding="utf-8")
        except OSError:
            pass


def hook() -> None:
    """Once, at the start: every text the widgets get passes tr() - in English too, the language can change."""
    if _state.get("hooked"):
        return
    _state["hooked"] = True
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, Pango

    def wrap_setter(cls, name):
        orig = getattr(cls, name)
        if getattr(orig, "_pg_i18n", False):
            return
        slot = "" if cls is Pango.Layout else "tooltip" if "tooltip" in name else "label" if cls is Gtk.Label else name

        def setter(self, text, *a):
            if slot:
                _remember(self, slot, name, text, a)
            return orig(self, tr(text), *a)
        setter._pg_i18n = True
        setattr(cls, name, setter)

    def wrap_label(name, markup):
        """Label text: translated, and skipped when the label shows it already - code that asks
        `get_text() != "English"` before setting would otherwise re-lay out the label on every tick."""
        orig = getattr(Gtk.Label, name)
        if getattr(orig, "_pg_i18n", False):
            return

        def setter(self, text, *a):
            _remember(self, "label", name, text, a)
            t = tr(text)
            if (isinstance(t, str) and self.get_label() == t and self.get_use_markup() == markup
                    and not self.get_use_underline()):
                return None
            return orig(self, t, *a)
        setter._pg_i18n = True
        setattr(Gtk.Label, name, setter)

    wrap_label("set_text", False)
    wrap_label("set_markup", True)

    for cls, names in ((Gtk.Label, ("set_text", "set_label", "set_markup", "set_markup_with_mnemonic",
                                    "set_text_with_mnemonic")),
                       (Gtk.Button, ("set_label",)),
                       (Gtk.Widget, ("set_tooltip_text", "set_tooltip_markup")),
                       (Gtk.Entry, ("set_placeholder_text",)),
                       (Gtk.Window, ("set_title",)),
                       (Gtk.Expander, ("set_label",)),
                       (Gtk.MenuItem, ("set_label",)),
                       (Gtk.Frame, ("set_label",)),
                       (Pango.Layout, ("set_markup",))):
        for n in names:
            if hasattr(cls, n):
                wrap_setter(cls, n)

    orig_pl = Pango.Layout.set_text                    # (text, length): a translation has its own length

    def pango_set_text(self, text, length=-1):
        return orig_pl(self, tr(text), -1)
    Pango.Layout.set_text = pango_set_text

    for cls in (Gtk.Label, Gtk.Button, Gtk.CheckButton, Gtk.ToggleButton, Gtk.Expander, Gtk.Window,
                Gtk.Dialog, Gtk.MenuItem, Gtk.Frame, Gtk.FileChooserDialog, Gtk.Entry):
        _wrap_init(cls, Gtk.Label)

    combo_append, combo_append_text = Gtk.ComboBoxText.append, Gtk.ComboBoxText.append_text

    def row(self, text):
        t = tr(text)
        if not isinstance(text, Raw):
            if getattr(self, "_pg_rows", None) is None:
                self._pg_rows = {}
                _watch(self)
            self._pg_rows[t] = source(text)
        return t
    Gtk.ComboBoxText.append = lambda self, id_, text: combo_append(self, id_, row(self, text))
    Gtk.ComboBoxText.append_text = lambda self, text: combo_append_text(self, row(self, text))
    fcn = Gtk.FileChooserNative.new
    Gtk.FileChooserNative.new = staticmethod(lambda title, parent, action, accept=None, cancel=None:
                                             fcn(tr(title), parent, action, tr(accept), tr(cancel)))


def _wrap_init(cls, label_cls):
    orig = cls.__init__
    if getattr(orig, "_pg_i18n", False):
        return

    def init(self, *a, **kw):
        given = {k: kw[k] for k in ("label", "title", "tooltip_text", "tooltip_markup", "placeholder_text")
                 if isinstance(kw.get(k), str)}
        if a and isinstance(a[0], str) and isinstance(self, label_cls):
            given["label"] = a[0]
        for k in ("label", "title", "tooltip_text", "tooltip_markup", "placeholder_text"):
            if isinstance(kw.get(k), str):
                kw[k] = tr(kw[k])
        if a and isinstance(a[0], str) and isinstance(self, label_cls):
            a = (tr(a[0]),) + a[1:]
        orig(self, *a, **kw)
        for k, text in given.items():                     # after orig: a parent class's __init__ saw the translation
            if hasattr(self, "set_" + k):
                _remember(self, "tooltip" if "tooltip" in k else "label" if isinstance(self, label_cls) and k == "label"
                          else "set_" + k, "set_" + k, text)
    init._pg_i18n = True
    cls.__init__ = init
