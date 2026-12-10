#!/usr/bin/env bash
# Opens PlunderGear the way it was started last (the file PlunderGear writes when it puts a widget out).
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then mapfile -t cmd < "$f"; else cmd=(plundergear); fi
exec "${cmd[@]}"
