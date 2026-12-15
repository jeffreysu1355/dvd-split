#!/bin/bash
# DVD Split for macOS. Double-click this file, pick your .iso, answer two questions.
cd "$(dirname "$0")"
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
PY="$(command -v brew >/dev/null && echo "$(brew --prefix)/bin/python3")"; [ -x "$PY" ] || PY=python3
finish() { echo; read -n 1 -s -r -p "Press any key to close."; exit "${1:-0}"; }

ISO="$1"
if [ -z "$ISO" ]; then
  ISO="$(osascript -e 'POSIX path of (choose file with prompt "Choose the DVD .iso to split:" of type {"iso", "public.iso-image", "com.apple.disk-image", "public.disk-image"})' 2>/dev/null)"
fi
[ -z "$ISO" ] && { echo "No file chosen."; finish 1; }

# Output goes next to this launcher (not next to the ISO), so a small portable
# drive holding the ISO is only read from, never written to.
HERE="$(pwd)"
ISO_NAME="$(basename "$ISO")"
OUT="$HERE/${ISO_NAME%.*} - split"
EXTRA=()
for NAMES in "$HERE/chapter names.txt" "$(dirname "$ISO")/chapter names.txt"; do
  if [ -f "$NAMES" ]; then echo "Using chapter names from: $NAMES"; EXTRA=(--chapter-names "$NAMES"); break; fi
done

echo "Splitting: $ISO_NAME"
echo "Output folder: $OUT"
echo
read -r -p "Heading for the menus (e.g. Smith Family 2024), or just press Enter: " TITLE
read -r -p "Only list chapters at least this many minutes long on the menu [press Enter for 8, or type 0 to list all]: " MINLEN
MINLEN="${MINLEN:-8}"
echo

"$PY" dvd_split.py video "$ISO" "$OUT" --title "$TITLE" --menu-min "$MINLEN" "${EXTRA[@]}" --iso --dry-run || {
  echo; echo "Something went wrong (see above). Run setup_mac.command if a tool is reported missing."; finish 1; }
echo
read -n 1 -s -r -p "Press any key to build the discs (this can take a while), or close this window to cancel."
echo; echo

"$PY" dvd_split.py video "$ISO" "$OUT" --title "$TITLE" --menu-min "$MINLEN" "${EXTRA[@]}" --iso || {
  echo; echo "Something went wrong (see above). Run setup_mac.command if a tool is reported missing."; finish 1; }
echo
echo "All done. Opening the output folder."
echo "To burn a disc: put in a blank DVD, then in Terminal run:  hdiutil burn \"$OUT/disc1.iso\""
echo "(Check discN_menu_preview.png first to see each disc's menu.)"
open "$OUT"
finish 0
