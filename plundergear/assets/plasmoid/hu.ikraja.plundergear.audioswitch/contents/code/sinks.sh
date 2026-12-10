#!/usr/bin/env bash
# The sound outputs, one per line: name<TAB>description<TAB>1 if default<TAB>kind (headset | hdmi | speakers)
pactl -f json list sinks 2>/dev/null | python3 -I -c '
import json, subprocess, sys
try:
    sinks = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
default = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True).stdout.strip()
for s in sinks:
    props = s.get("properties", {})
    text = " ".join([s.get("description", ""), s.get("active_port") or "", props.get("device.form_factor", ""),
                     props.get("device.bus", "")]).lower()
    kind = ("headset" if any(w in text for w in ("headset", "headphone", "earbud", "a2dp", "bluez")) else
            "hdmi" if any(w in text for w in ("hdmi", "displayport", " dp ")) else "speakers")
    desc = s.get("description", s["name"]).replace("\t", " ")
    print("\t".join([s["name"], desc, "1" if s["name"] == default else "0", kind]))
'
exit 0
