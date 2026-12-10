#!/usr/bin/env bash
# When to look for updates - set in PlunderGear (Desktop -> Panel -> PlunderGear Update's gear):
# {"start": true|false, "repeat": "hourly" | "custom" | "none", "every": N, "unit": "minutes" | "hours"}; nothing = start + hourly.
cat "${XDG_CONFIG_HOME:-$HOME/.config}/plundergear/update-check.json" 2>/dev/null
exit 0
