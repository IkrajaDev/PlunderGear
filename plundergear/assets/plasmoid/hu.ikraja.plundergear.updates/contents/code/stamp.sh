#!/usr/bin/env bash
# Line 1: when the last update finished - in PlunderGear's window or here (both touch it): a change = look again.
# Line 2: PlunderGear's window updating right now: "<seconds since its last word> <json {step, frac}>"; empty if not.
# Last line: "LIST <who> <epoch>" - who wrote the last found-updates list (app = the window: read it, user 12-06).
d="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear"
# + pacman's and Flatpak's own folders: an update in a terminal or Discover counts too. "busy" = pacman is at it now.
if [ -e /var/lib/pacman/db.lck ]; then echo busy
else echo $(stat -c %Y "$d/updated" /var/lib/pacman/local /var/lib/flatpak/.changed 2>/dev/null); fi
if [ -s "$d/app-update.json" ]; then
    echo "$(( $(date +%s) - $(stat -c %Y "$d/app-update.json") )) $(cat "$d/app-update.json")"
fi
[ -s "$d/updates-list.txt" ] && head -n1 "$d/updates-list.txt" | sed 's/^FROM /LIST /'
exit 0
