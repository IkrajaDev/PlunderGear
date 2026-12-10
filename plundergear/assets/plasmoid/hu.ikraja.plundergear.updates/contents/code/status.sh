#!/usr/bin/env bash
# How far the tray's Update all got (written by plundergear --tray update); nothing when none ran.
cat "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear/tray-update.json" 2>/dev/null
exit 0
