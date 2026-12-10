#!/usr/bin/env bash
# Opens PlunderGear on Dry dock -> Updates (a running copy just comes forward). PlunderGear writes how it is
# started into ~/.local/share/plundergear/launch when the tray icon is switched on.
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then
    mapfile -t cmd < "$f"
    exec "${cmd[@]}" --updates
fi
exec plundergear --updates
