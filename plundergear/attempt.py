# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""Work done off the window's thread must always come back: a fault there left the page on "Checking…" or a greyed
button for good."""

import sys
import traceback


def attempt(default, fn, *args):
    """fn(*args), or `default` when it fails (default may be a function of the error); the fault goes to the log."""
    try:
        return fn(*args)
    except Exception as e:                           # noqa: BLE001 - any fault: the page gets its answer
        traceback.print_exc(file=sys.stderr)
        return default(e) if callable(default) else default
