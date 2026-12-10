#!/usr/bin/env bash
cat "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear/clean.json" 2>/dev/null
exit 0
