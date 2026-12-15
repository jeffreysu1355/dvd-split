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

## Mac: `Split DVD.command`

1. Double-click `setup_mac.command` once. It uses [Homebrew](https://brew.sh) to install
   ffmpeg, dvdauthor and xorriso, plus the Python helpers.
2. Optional: put a `chapter names.txt` (one name per line) next to your `.iso`.
3. Double-click `Split DVD.command`, pick your `.iso` (it can stay on a portable drive: the
   discs are saved in a folder next to `Split DVD.command`, never next to the ISO), type a menu heading, and press Enter
   to list chapters of 8+ minutes on the menu (or type another number; 0 lists all).
4. Burn each disc: `hdiutil burn "…/disc1.iso"` with a blank DVD in the drive.

If macOS says it can't open a `.command` file, right-click it and choose **Open** once.

### Command line (Mac / Linux)

```
python3 dvd_split.py video "HomeVideo.iso" out --title "Smith Family 2024" --iso
```

Options: `--menu-min 8` (default; 0 lists every chapter), `--chapter-names names.txt`,
`--menu-bg plain|original|picture.jpg`, `--parts 3`, `--dry-run`.
Other modes: `data` (split a folder of files), `shrink` (re-compress onto one disc).

## Windows: `DVD-Split-Windows.zip`

Unzip, run `setup_windows.bat` once, then drag your `.iso` onto
`Split DVD - drag ISO here.bat`. The discs are saved in a folder next to the `.bat` file,
so the ISO can stay on a small portable drive. Burn each `discN.iso` with right-click > "Burn disc image".
See `READ ME.txt` inside the zip.
