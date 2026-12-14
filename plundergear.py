#!/usr/bin/env python3
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
import os
import sys

# installed by the package: /usr/bin/plundergear starts the app kept in /usr/lib/plundergear
for _base in (os.path.dirname(os.path.realpath(__file__)), "/usr/lib/plundergear"):
    if os.path.isfile(os.path.join(_base, "plundergear", "__init__.py")):
        sys.path.insert(0, _base)
        break

# what the app needs besides Python itself (the package will depend on these; Garuda, for one, comes without
# python-cairo - VM round 12-06): a plain message instead of a traceback when one is missing
NEEDS = (("gi", "python-gobject"), ("cairo", "python-cairo"))


def _missing() -> list:
    import importlib.util
    return [pkg for mod, pkg in NEEDS if importlib.util.find_spec(mod) is None]


if __name__ == "__main__":
    miss = _missing()
    if miss:
        text = ("PlunderGear needs " + " and ".join(miss) + " - install with:\n  sudo pacman -S " + " ".join(miss))
        print(text, file=sys.stderr)
        import shutil
        import subprocess
        if shutil.which("kdialog") and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
            subprocess.run(["kdialog", "--title", "PlunderGear", "--sorry", text])
        sys.exit(1)
    # started by a script with "&": SIGINT is ignored, and every program started from here would ignore it too -
    # Stop couldn't stop a download. A handler of our own that does nothing isn't handed down.
    import signal
    if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
        signal.signal(signal.SIGINT, lambda *_a: None)
    if os.environ.get("PLUNDERGEAR_DRYRUN"):    # tests: programs that would change the machine are held back
        from plundergear import dryrun
        dryrun.install()
    if sys.argv[1:2] == ["--cli"]:          # the shell aliases: no window, plain text
        from plundergear.cli import main as cli
        sys.exit(cli(sys.argv[2:]))
    if sys.argv[1:2] == ["--panel"]:        # the panel buttons (Game mode, Snapshot): no window
        from plundergear.panel_tools import main as panel
        sys.exit(panel(sys.argv[2:]))
    if sys.argv[1:2] == ["--tray"]:         # the PlunderGear tray's Update all: no window
        from plundergear.tray_update import main as tray
        sys.exit(tray(sys.argv[2:]))
    from plundergear.app import main
    sys.exit(main())
