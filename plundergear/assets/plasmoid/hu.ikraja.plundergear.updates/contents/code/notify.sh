#!/usr/bin/env bash
# The "N updates" notification, once for all of this widget's copies (12-10: an old copy left in the system
# tray + the one on the panel both spoke at login). $1 = the found updates' keys (space separated), $2 = title,
# $3 = body, $4/$5 = the "Show" / "Update all" button texts. The keys already told about are kept in a runtime
# file: when every key is already in it, another copy (or an earlier look) already said it - quiet.
# Prints the pressed action (notify-send -A) for the widget.
d="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear"
mkdir -p "$d" || exit 0
f="$d/updates-notified.txt"
exec 9>"$f.lock"
flock -w 5 9
set -f
uj=0
for k in $1; do
    grep -qxF -- "$k" "$f" 2>/dev/null || { uj=1; break; }
done
[ "$uj" = 1 ] || exit 0
tr ' ' '\n' <<<"$1" | grep -v '^$' > "$f.tmp" && mv -f "$f.tmp" "$f"
flock -u 9
exec notify-send -a PlunderGear -i system-software-update -A default="$4" -A lista="$4" -A frissites="$5" -- "$2" "$3"
