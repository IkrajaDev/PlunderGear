#!/usr/bin/env bash
# PlunderGear's tray icon runs this every hour. Installs nothing, only lists.
# One line each:  P|name|old|new (Arch)   A|name|old|new (AUR)   F|name|old|new (Flatpak)
#                 ERROR|P|text when a source could not be asked
export LC_ALL=C
# user 12-06: what is found here goes to PlunderGear's window too (it shows the same at once)
d="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/plundergear"
look() {
# Arch: checkupdates works on its own copy of the package lists - the system's are not touched
if command -v checkupdates >/dev/null; then
    out="$(checkupdates 2>/dev/null)"; rc=$?
    if [ $rc -eq 0 ]; then awk '$3=="->"{print "P|"$1"|"$2"|"$4}' <<<"$out"
    elif [ $rc -ne 2 ]; then echo "ERROR|P|could not be checked (no internet?)"; fi
else
    echo "ERROR|P|checkupdates is missing (pacman-contrib)"
fi
# AUR: paru or yay -Qua
helper="$(command -v paru || command -v yay || true)"
if [ -n "$helper" ]; then
    out="$("$helper" -Qua 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g')"; rc=$?
    if [ -n "$out" ]; then awk '$3=="->"{print "A|"$1"|"$2"|"$4}' <<<"$out"
    elif [ $rc -gt 1 ]; then echo "ERROR|A|could not be checked"; fi
fi
# Flatpak: apps and runtimes, system + user
if command -v flatpak >/dev/null; then
    out="$(flatpak remote-ls --updates --columns=application,branch,version 2>/dev/null)"; rc=$?
    if [ $rc -ne 0 ]; then echo "ERROR|F|could not be checked"
    elif [ -n "$out" ]; then
        old="$(flatpak list --columns=application,branch,version 2>/dev/null)"
        awk -F'\t' 'NR==FNR { r[$1"\t"$2]=$3; next }
                    { n=($3!="" ? $3 : $2); o=r[$1"\t"$2]; if (o=="") o=$2; print "F|"$1"|"o"|"n }' \
            <(printf '%s\n' "$old") <(printf '%s\n' "$out")
    fi
fi
}
out="$(look)"
[ -n "$out" ] && printf '%s\n' "$out"
mkdir -p "$d" && { echo "FROM widget $(date +%s)"; [ -n "$out" ] && printf '%s\n' "$out"; } > "$d/updates-list.tmp" \
    && mv -f "$d/updates-list.tmp" "$d/updates-list.txt"
exit 0
