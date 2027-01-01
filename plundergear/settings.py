# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Small remembered choices (~/.config/plundergear/settings.json)."""

import json
import os
import threading
from pathlib import Path

PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "plundergear" / "settings.json"


_LOCK = threading.Lock()


def load() -> dict:
    try:
        data = json.loads(PATH.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key, default=None):
    return load().get(key, default)


def set(key, value):  # noqa: A001 - a tiny module, the name reads well
    with _LOCK:                                      # two threads at once: the second lost the first one's choice
        data = load()
        data[key] = value
        try:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(PATH)
        except OSError:
            pass
