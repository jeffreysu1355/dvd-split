# DVD Split

Splits a dual-layer (8.5 GB) home-video DVD onto single-layer (4.7 GB) discs.
Each new disc gets its own menu with "Play All" and the chapters on that disc.

- Reads an `.iso` directly (or a `VIDEO_TS` folder)
- Cuts between chapters; if no split fits, cuts inside a chapter at a clean video boundary
- Copies video, audio and subtitles untouched (no quality loss)
- Keeps subtitle colours and audio/subtitle language labels
- Adds Audio and Subtitles menus (when the disc has more than one track); the choice stays in effect while playing, going back to the menu and picking chapters
- Outputs `discN` folders, optional burnable `discN.iso`, and menu preview images

Works only on unencrypted discs (home videos, camcorder discs, discs you authored).

## Mac / Linux: `dvd_split.py`

```
brew install ffmpeg dvdauthor xorriso      # Linux: sudo apt install ffmpeg dvdauthor xorriso
pip3 install pillow pycdlib
python3 dvd_split.py video "HomeVideo.iso" out --title "Smith Family 2024" --iso
hdiutil burn out/disc1.iso                  # macOS
```

Other modes: `data` (split a folder of files), `shrink` (re-compress onto one disc).
Add `--menu-min 8` to list only chapters 8+ minutes long on the menus (all chapters stay on the disc).
Add `--dry-run` to see the plan first. `python3 dvd_split.py --help` for all options.

## Windows: `DVD-Split-Windows.zip`

Unzip, run `setup_windows.bat` once, then drag your `.iso` onto
`Split DVD - drag ISO here.bat`. Burn each `discN.iso` with right-click > "Burn disc image".
See `READ ME.txt` inside the zip.
