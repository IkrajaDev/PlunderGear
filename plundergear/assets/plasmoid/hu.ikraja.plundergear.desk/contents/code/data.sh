#!/bin/sh
# PlunderGear Monitor (desktop widget): what the KDE sensors don't give, every 3 s. Arguments = the parts
# the widget needs. One line each:
#   CPU|model|threads                     NET|connectivity|device|type|connection name      PING|ms
#   TOP|name|cpu%|memory KB               (the busiest programs, same names added up)
#   DISK|mount|size B|used B|spinning|model|°C        (mounted drives, once per device)
#   DRV|device|model|spinning|size B|°C              (every physical drive)
#   PWM|hwmon name|number|%               SENS|{lm-sensors JSON on one line}
export LC_ALL=C
has() { case " $ARGS " in *" $1 "*) return 0;; esac; return 1; }
ARGS="$*"
N="${TOPN:-4}"
dtemp() {        # a drive's temperature in °C (NVMe always; SATA when the drivetemp module is on)
    for f in /sys/block/"$1"/device/hwmon*/temp1_input /sys/block/"$1"/device/hwmon/hwmon*/temp1_input; do
        [ -r "$f" ] && { awk '{printf "%.0f", $1 / 1000}' "$f"; return; }
    done
}
if has cpu; then
    printf 'CPU|%s|%s\n' "$(sed -n 's/^model name[[:space:]]*:[[:space:]]*//p' /proc/cpuinfo | head -1)" \
        "$(nproc 2>/dev/null || grep -c ^processor /proc/cpuinfo)"
fi
if has net; then
    if command -v nmcli >/dev/null 2>&1; then
        printf 'NET|%s|%s\n' "$(nmcli -t -f CONNECTIVITY general 2>/dev/null)" \
            "$(nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device 2>/dev/null | awk -F: '$3=="connected" && $2!="loopback" {print $1"|"$2"|"$4; exit}')"
    else              # no NetworkManager (systemd-networkd, iwd...): the device the internet goes through
        dev="$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -1)"
        typ=ethernet; [ -d "/sys/class/net/$dev/wireless" ] && typ=wifi
        printf 'NET|%s|%s|%s|%s\n' "$([ -n "$dev" ] && echo full || echo none)" "$dev" "$typ" "$dev"
    fi
fi
has ping && printf 'PING|%s\n' "$(ping -c1 -W1 1.1.1.1 2>/dev/null | sed -n 's/.*time=\([0-9.]*\).*/\1/p')"
if has top; then
    # top may write big memory as 1.2g / 950.3m even with -e k; kernel threads are no programs
    top -b -n2 -d0.6 -w 512 -e k -o %CPU 2>/dev/null | awk '/^ *PID/{n++; next}
        n==2 && $12!="top" && NF>=12 && $12 !~ /^(kworker|ksoftirqd|rcu_|migration|irq\/|kswapd|jbd2|btrfs|kcompactd|watchdog|cpuhp|idle_inject|kthreadd|khugepaged)/ {
            r=$6; if (r ~ /g$/) r=r*1048576; else if (r ~ /m$/) r=r*1024; else if (r ~ /t$/) r=r*1073741824; else r=r+0
            c[$12]+=$9; m[$12]+=r}
        END {for (k in c) if (c[k] > 0 || m[k] > 0) printf "TOP|%s|%.1f|%d\n", k, c[k], m[k]}' | sort -t'|' -k3 -nr | head -"$N"
fi
if has disk; then
    df -B1 --output=source,fstype,target,size,used 2>/dev/null | awk 'NR>1 && $1 ~ /^\/dev\// && $2 != "vfat" && $3 !~ /^\/(boot|efi)/ && !l[$1]++' |
    while read -r src _ where size used; do
        disk="$(lsblk -no PKNAME "$src" 2>/dev/null | head -1)"; [ -n "$disk" ] || disk="${src#/dev/}"
        rot="$(cat "/sys/block/$disk/queue/rotational" 2>/dev/null || echo 0)"
        model="$(cat "/sys/block/$disk/device/model" 2>/dev/null | sed 's/ *$//')"
        printf 'DISK|%s|%s|%s|%s|%s|%s\n' "$where" "$size" "$used" "$rot" "$model" "$(dtemp "$disk")"
    done
fi
if has drv; then
    for b in /sys/block/*; do
        d="${b##*/}"
        case "$d" in nvme*n*|sd*|vd*|hd*|mmcblk[0-9]) ;; *) continue;; esac
        case "$d" in *boot*|*rpmb*) continue;; esac
        [ "$(cat "$b/removable" 2>/dev/null)" = 1 ] && continue
        size=$(( $(cat "$b/size" 2>/dev/null || echo 0) * 512 ))
        [ "$size" -gt 0 ] || continue
        model="$(cat "$b/device/model" 2>/dev/null | sed 's/ *$//')"
        printf 'DRV|%s|%s|%s|%s|%s\n' "$d" "${model:-$d}" "$(cat "$b/queue/rotational" 2>/dev/null || echo 0)" "$size" "$(dtemp "$d")"
    done
fi
if has pwm; then
    for p in /sys/class/hwmon/hwmon*/pwm[0-9]; do
        [ -r "$p" ] || continue
        n="${p##*pwm}"; v="$(cat "$p" 2>/dev/null)"; [ -n "$v" ] || continue
        max="$(cat "${p}_max" 2>/dev/null)"; [ "${max:-0}" -gt 0 ] 2>/dev/null || max=255
        printf 'PWM|%s|%s|%s\n' "$(cat "${p%/*}/name" 2>/dev/null)" "$n" "$(( (v * 200 + max) / (2 * max) ))"
    done
fi
has sens && printf 'SENS|%s\n' "$(sensors -j 2>/dev/null | tr -d '\n')"
exit 0
