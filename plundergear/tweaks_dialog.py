# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The question before tweaks are changed (user 12-06: you see what a change does before it starts).
One change: its picture, its name, what happens. Several: one window, a tile for each with one short line.
Below: what gets installed, that a snapshot comes first, and - opened by a click - every command and file
(tweaks_exact) for those who want to know."""

from typing import Dict, List

from plundergear import plan_dialog, tweaks, tweaks_exact, tweaks_root
from plundergear.i18n import tr


def exact_groups(tws: List[tweaks.Tweak], changes: Dict[str, bool]) -> list:
    out = []
    for t in tws:
        try:
            steps = tweaks_exact.steps(t.id, changes[t.id])
        except Exception as e:                      # noqa: BLE001 - this one's details only
            steps = [("note", f"{tr(t.changes)} ({e})", [])]
        out.append((t.title if len(tws) > 1 else "", steps))
    cmd = tweaks_root.boot_image_cmd(changes)
    if cmd:
        step = ("run", " ".join(cmd), [])
        if len(tws) > 1:
            out.append(("At the end", [step]))
        else:
            out[0][1].append(step)
    return out


def _does(tid: str, on: bool) -> str:
    return " ".join(tr(x) for x in tweaks.DOES[tid][0 if on else 1])


def ask(parent, all_tweaks: List[tweaks.Tweak], changes: Dict[str, bool]) -> bool:
    tws = [t for t in all_tweaks if t.id in changes]
    if not tws:
        return False
    on_ids = [t.id for t in tws if changes[t.id]]
    n, mixed = len(tws), 0 < len(on_ids) < len(tws)
    icon, text, tiles = "", "", []
    if n == 1:
        t = tws[0]
        icon = tweaks.ICONS[t.id]
        title = f"Turn on “{t.title}”?" if on_ids else f"Turn off “{t.title}”?"
        text = _does(t.id, bool(on_ids))
        if t.restart:
            text += " " + tr("Needs a restart.")
    else:
        title = f"Change {n} settings?" if mixed else f"Turn on {n} settings?" if on_ids else f"Turn off {n} settings?"
        for t in tws:
            on, tags = changes[t.id], []
            if mixed:
                tags.append(("TURNS ON" if on else "TURNS OFF", "src-tag " + ("src-tag-on" if on else "src-tag-warn")))
            if t.restart:
                tags.append(("NEEDS RESTART", "src-tag"))
            tiles.append(plan_dialog.Tile(tweaks.ICONS[t.id], t.title, _does(t.id, on), tags))
    notes = []
    need = tweaks.missing_packages(on_ids, tws)
    aur = tweaks.missing_aur(on_ids, tws)
    if need or aur:
        notes.append(("download", tr("Also installs:") + " " + ", ".join(need + [f"{a} (AUR)" for a in aur])))
    if tweaks_root.boot_image_cmd(changes):
        notes.append(("refresh-cw", "The boot image is rebuilt at the end. Takes a minute or two."))
    if plan_dialog.snapshots_on():
        notes.append(plan_dialog.SNAPSHOT)
    return plan_dialog.ask(parent, title, "Change them" if mixed else "Turn on" if on_ids else "Turn off", text=text,
                           icon=icon, tiles=tiles, notes=notes, exact=lambda: exact_groups(tws, changes))


def show(parent, all_tweaks: List[tweaks.Tweak], t: tweaks.Tweak) -> bool:
    """A click on a tweak (user 12-09): the same window as the question, to read any time what it does - with
    its switch in it. True = the user turned it on / off here."""
    on = t.on
    text = _does(t.id, True)
    if t.restart:
        text += " " + tr("Needs a restart.")
    notes = [("circle-check" if on else "circle-minus", "It is on now." if on else "It is off now.")]
    if on:
        notes.append(("power", tr("If you turn it off:") + " " + _does(t.id, False)))
    keeps = bool(t.by_kernel or t.by_distro)
    if not keeps:
        need = tweaks.missing_packages([t.id], all_tweaks) if not on else []
        aur = tweaks.missing_aur([t.id], all_tweaks) if not on else []
        if need or aur:
            notes.append(("download", tr("Also installs:") + " " + ", ".join(need + [f"{a} (AUR)" for a in aur])))
    if keeps:
        return plan_dialog.ask(parent, t.title, "OK", text=text, icon=tweaks.ICONS[t.id], notes=notes,
                               cancel="Close") and False
    return plan_dialog.ask(parent, t.title, "Turn off" if on else "Turn on", text=text, icon=tweaks.ICONS[t.id],
                           notes=notes, exact=lambda: exact_groups([t], {t.id: not on}), cancel="Close")
