#!/usr/bin/env bash
# PlunderGear: text from the screen. A still of the screen comes up dimmed; drag over the text and let go:
# its text is on the clipboard at once, and a notification shows it.
# Reading: tesseract (the user's languages + English).
here="$(cd "$(dirname "$0")" && pwd)"
# a text in the language picked in PlunderGear (it writes widget-texts.json for the panel buttons; none = English)
tr_() {
    python3 -c 'import json, sys
try: print(json.load(open(sys.argv[1], encoding="utf-8")).get(sys.argv[2]) or sys.argv[2])
except (OSError, ValueError): print(sys.argv[2])' "${XDG_CONFIG_HOME:-$HOME/.config}/plundergear/widget-texts.json" "$1"
}
shot=$(mktemp --suffix=.png)
img=$(mktemp --suffix=.png)
trap 'rm -f "$shot" "$img"' EXIT

spectacle -m -b -n -o "$shot" 2>/dev/null        # the monitor under the pointer, no window, no sound
[ -s "$shot" ] || exit 0
python3 "$here/ocr_pick.py" "$shot" "$img" || exit 0
[ -s "$img" ] || exit 0

# the languages besides English: PlunderGear writes them next to this script (its gear on the tile); a language
# whose data isn't installed is left out. The own ones first: with English first the accents suffer.
own="${PLUNDERGEAR_OCR_LANG:-$(cat "$here/ocr-langs" 2>/dev/null)}"
have=$(tesseract --list-langs 2>/dev/null)
langs=""
for l in ${own//+/ }; do
    printf '%s\n' "$have" | grep -qx -- "$l" && langs="$langs$l+"
done
langs="${langs}eng"

# 3x bigger + grey: small letters read much better
text=$(magick "$img" -resize 300% -colorspace Gray png:- | tesseract stdin stdout -l "$langs" --psm 6 2>/dev/null)
text=$(printf '%s' "$text" | sed -e 's/[[:space:]]*$//')

if [ -z "$(printf '%s' "$text" | tr -d '[:space:]')" ]; then
    notify-send -a PlunderGear -i edit-find -- "$(tr_ "Text from the screen")" "$(tr_ "No text found there.")"
    exit 0
fi

# KDE's clipboard (works on Wayland and X11); wl-copy / xclip when it isn't running
if ! qdbus6 org.kde.klipper /klipper org.kde.klipper.klipper.setClipboardContents "$text" >/dev/null 2>&1; then
    if command -v wl-copy >/dev/null && [ -n "${WAYLAND_DISPLAY:-}" ]; then printf '%s' "$text" | wl-copy
    elif command -v xclip >/dev/null; then printf '%s' "$text" | xclip -selection clipboard
    fi
fi
# the notification shows what was copied (the first 300 characters, markup characters made harmless)
shown=$(printf '%s' "$text" | head -c 300 | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g')
[ ${#text} -gt 300 ] && shown="$shown…"
notify-send -a PlunderGear -i edit-copy -- "$(tr_ "Copied to the clipboard")" "$shown"
