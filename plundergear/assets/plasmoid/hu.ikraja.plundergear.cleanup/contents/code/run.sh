#!/usr/bin/env bash
# Clean up the picked ones (ids, comma-separated) as its own systemd --user unit - closing the panel doesn't stop it.
f="${XDG_DATA_HOME:-$HOME/.local/share}/plundergear/launch"
if [ -s "$f" ]; then mapfile -t cmd < "$f"; else cmd=(plundergear); fi
exec systemd-run --user --collect --quiet --unit=plundergear-panel-clean "${cmd[@]}" --panel clean "$1"
