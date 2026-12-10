#!/usr/bin/env bash
# tidy.sh ANCHOR SECONDS [WIDGET-ID HEIGHT]: a widget's height changed, or one was taken off - PlunderGear closes the gaps of that
# place (the window needn't run). Detached, so it outlives a widget being removed.
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then mapfile -t cmd < "$f"; else cmd=(plundergear); fi
setsid -f bash -c 'sleep "$1"; shift; exec "$@"' _ "${2:-0}" "${cmd[@]}" --panel desk-tidy "${1:-all}" ${3:+"$3"} ${4:+"$4"} \
    >/dev/null 2>&1 </dev/null
