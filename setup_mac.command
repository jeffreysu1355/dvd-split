#!/bin/bash
# DVD Split - one-time setup for macOS. Double-click this file.
cd "$(dirname "$0")"
echo "============================================"
echo "  DVD Split - one-time setup (macOS)"
echo "============================================"
echo

if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew (the Mac package installer) is needed. Opening https://brew.sh ..."
  echo "Install it by pasting the command shown there into Terminal, then run this setup again."
  open "https://brew.sh"
  read -n 1 -s -r -p "Press any key to close."; exit 1
fi

echo "[1/3] Installing ffmpeg, dvdauthor and xorriso with Homebrew..."
brew install ffmpeg dvdauthor xorriso python
echo

echo "[2/3] Installing Python helpers (pillow, pycdlib)..."
PY="$(brew --prefix)/bin/python3"; [ -x "$PY" ] || PY=python3
"$PY" -m pip install --quiet --upgrade pillow pycdlib 2>/dev/null \
  || "$PY" -m pip install --quiet --upgrade --break-system-packages pillow pycdlib
echo

echo "[3/3] Checking..."
ok=1
for t in ffmpeg dvdauthor spumux xorriso; do
  if command -v $t >/dev/null 2>&1; then printf "  %-10s ok\n" $t; else printf "  %-10s NOT FOUND\n" $t; ok=0; fi
done
for m in PIL pycdlib; do
  if "$PY" -c "import $m" 2>/dev/null; then printf "  %-10s ok\n" $m; else printf "  %-10s NOT INSTALLED\n" $m; ok=0; fi
done
chmod +x "Split DVD.command" 2>/dev/null
echo
if [ $ok = 1 ]; then echo "All set. Double-click \"Split DVD.command\" to split a disc."
else echo "Something is missing (see above). Try running this setup again."; fi
read -n 1 -s -r -p "Press any key to close."
