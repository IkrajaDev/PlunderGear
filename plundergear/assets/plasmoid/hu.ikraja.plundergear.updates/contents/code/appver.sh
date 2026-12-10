#!/usr/bin/env bash
# A newer PlunderGear on GitHub (written by the app's own update check): {"version": "...", "current": "..."}
cat "${XDG_CACHE_HOME:-$HOME/.cache}/plundergear/app-update.json" 2>/dev/null
exit 0
