#!/usr/bin/env bash
# The found-updates list PlunderGear's window wrote (user 12-06), without its first line - same lines as check.sh.
tail -n +2 "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear/updates-list.txt" 2>/dev/null
exit 0
