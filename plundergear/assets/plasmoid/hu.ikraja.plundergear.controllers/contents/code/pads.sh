#!/usr/bin/env bash
# Connected game controllers with a battery, one per line: name<TAB>percent<TAB>status
# (the kernel's power_supply entries of devices - scope=Device - that are joysticks or have a controller's name)
for d in /sys/class/power_supply/*; do
    [ "$(cat "$d/scope" 2>/dev/null)" = "Device" ] || continue
    [ "$(cat "$d/type" 2>/dev/null)" = "Battery" ] || continue
    name="$(cat "$d/model_name" 2>/dev/null)"; [ -n "$name" ] || name="$(basename "$d")"
    pad=0
    compgen -G "$d/device/input/input*/js*" >/dev/null && pad=1
    compgen -G "$d/device/*/input/input*/js*" >/dev/null && pad=1
    echo "$name $(basename "$d")" | grep -qiE "controller|gamepad|joy-?con|xbox|dualsense|dualshock|8bitdo|ps-controller|sony|nintendo|xpadneo|steam" && pad=1
    [ $pad = 1 ] || continue
    cap="$(cat "$d/capacity" 2>/dev/null)"
    if [ -z "$cap" ]; then
        case "$(cat "$d/capacity_level" 2>/dev/null)" in
            Full) cap=100;; High) cap=80;; Normal) cap=55;; Low) cap=20;; Critical) cap=5;; *) cap=-1;;
        esac
    fi
    printf '%s\t%s\t%s\n' "$name" "$cap" "$(cat "$d/status" 2>/dev/null)"
done
exit 0
