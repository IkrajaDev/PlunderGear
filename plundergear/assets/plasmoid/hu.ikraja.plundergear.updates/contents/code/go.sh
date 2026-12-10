#!/usr/bin/env bash
# Opens PlunderGear on a place (`go.sh snapshots`, `go.sh settings:system`; nothing = where it was) - a running
# copy just comes forward. How PlunderGear is started: ~/.local/share/plundergear/launch (written by the app).
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then mapfile -t cmd < "$f"; else cmd=(plundergear); fi
[ -n "$1" ] && exec "${cmd[@]}" --open "$1"
exec "${cmd[@]}"
