#!/usr/bin/env bash
# Runs `plundergear --panel ...` the way PlunderGear was started (written when a panel button is switched on).
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then mapfile -t cmd < "$f"; else cmd=(plundergear); fi
exec "${cmd[@]}" --panel "$@"
