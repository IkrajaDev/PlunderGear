#!/usr/bin/env bash
# The finished run's card closed: its status goes.
rm -f "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear/tray-update.json"
