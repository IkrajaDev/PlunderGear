#!/usr/bin/env bash
# Runs `plundergear --panel ...` (the tray's Snapshot now) the way PlunderGear was started.
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then mapfile -t cmd < "$f"; else cmd=(plundergear); fi
exec "${cmd[@]}" --panel "$@"
