#!/usr/bin/env bash
# The tray's Update all: PlunderGear's Update everything without a window (plundergear --tray update).
# Its own systemd --user unit, so a panel restart doesn't stop it; a second start while one runs does nothing.
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then mapfile -t cmd < "$f"; else cmd=(plundergear); fi
exec systemd-run --user --collect --quiet --unit=plundergear-tray-update "${cmd[@]}" --tray "$@"
