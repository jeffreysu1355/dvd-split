#!/usr/bin/env python3
"""
dvd_split.py - fit the contents of a dual-layer (8.5 GB) DVD onto single-layer
(4.7 GB) discs.

Point it at the DVD: an .iso file, a copied VIDEO_TS folder, or the disc drive.

  VIDEO DVD (home video with a menu and chapters)
      python dvd_split.py video "C:\\Videos\\HomeVideo.iso" "C:\\out" --iso

      Reads the chapter list from the disc and shares the chapters out so the
      discs come out about the same size, cutting only between chapters. Every
      disc gets its own menu with "Play All" plus a button for each chapter on
      that disc, on a clean background (--menu-bg original uses a dimmed still
      of the disc's own menu instead).
      Picture, sound and subtitles are copied untouched (no quality loss).

      If no split between chapters fits (e.g. one very long chapter), that
      chapter is cut at a clean video boundary (start of a ~0.5 s video unit,
      never mid-frame) and its menu entry says "(to disc 2)" / "(continued)".

      Options:
        --title "Our Wedding"        heading shown on each menu
        --chapter-names names.txt    one name per line, in original chapter order
        --menu-bg plain|original|picture.jpg
        --menu-min 8 (menu lists chapters 8+ min; the default, 0 = all)  --parts 3                    force the number of discs
        --iso                        also make disc1.iso, disc2.iso ready to burn

  DATA disc (files, photos, backups...)  -- needs a folder; mount an .iso first
      python dvd_split.py data  "C:\\MyDiscCopy"  "C:\\out"

  VIDEO DVD -> re-compress onto ONE 4.7 GB disc (no menu, no disc swapping)
      python dvd_split.py shrink "C:\\Videos\\HomeVideo.iso" "C:\\out"

Add --dry-run to see the plan without writing anything.

Each result folder (out/disc1, out/disc2, ...) is burned as its own disc.
For video discs, burn each folder as a "DVD-Video" disc (ImgBurn: "Create
image file from files/folders" with the VIDEO_TS folder; macOS/Linux:
growisofs -dvd-compat -Z /dev/dvd -dvd-video out/disc1).

Requirements
  data mode : Python 3.8+ only
  video     : ffmpeg, dvdauthor and spumux (comes with dvdauthor) on your PATH,
              plus:  pip install pillow pycdlib   (pycdlib is for reading .iso files)
              --iso also needs genisoimage, mkisofs or xorriso
  shrink    : ffmpeg, ffprobe and dvdauthor on your PATH

Video modes work on unencrypted discs only (home videos, discs you
authored yourself, camcorder discs). They do not remove copy protection.
"""

import argparse
import json
import re
import math
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

# A "4.7 GB" disc holds about 4,700,000,000 bytes. Leave room for the file
# system, the menus and burner overhead.
DEFAULT_CAPACITY = 4_550_000_000
SPLIT_CHUNK_SUFFIX = ".part"
SECTOR = 2048


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.2f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


def parse_size(text):
    t = text.strip().upper().replace(" ", "")
    mult = 1
    for suffix, m in (("GB", 10**9), ("MB", 10**6), ("KB", 10**3), ("G", 10**9), ("M", 10**6)):
        if t.endswith(suffix):
            t, mult = t[: -len(suffix)], m
            break
    return int(float(t) * mult)


def hms(sec):
    sec = int(round(sec))
    return f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}"


def short_time(sec):
    sec = int(round(sec))
    return f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


# --------------------------------------------------------------------------
# DATA MODE
# --------------------------------------------------------------------------

def plan_data(src: Path, capacity: int):
    """First-fit-decreasing packing of files onto discs.
    Files larger than one disc are cut into chunks."""
    items = []  # (size, relpath, (partno, offset, length) or None)
    for root, _dirs, files in os.walk(src):
        for name in files:
            full = Path(root) / name
            rel = full.relative_to(src)
            size = full.stat().st_size
            if size <= capacity:
                items.append((size, rel, None))
            else:
                chunk = capacity // 2  # leaves room to pack chunks with other files
                n = math.ceil(size / chunk)
                for i in range(n):
                    off = i * chunk
                    ln = min(chunk, size - off)
                    items.append((ln, rel, (i + 1, off, ln)))

    items.sort(key=lambda x: x[0], reverse=True)
    discs = []
    for item in items:
        for d in discs:
            if d["used"] + item[0] <= capacity:
                d["items"].append(item)
                d["used"] += item[0]
                break
        else:
            discs.append({"used": item[0], "items": [item]})
    return discs


def run_data(src: Path, out: Path, capacity: int, dry_run: bool):
    discs = plan_data(src, capacity)
    total = sum(d["used"] for d in discs)
    print(f"Source: {src}  ({human(total)})")
    print(f"Needs {len(discs)} disc(s) at {human(capacity)} each\n")
    split_files = {}
    for i, d in enumerate(discs, 1):
        print(f"  disc{i}: {len(d['items'])} file(s), {human(d['used'])}")
        for _size, rel, part in d["items"]:
            if part:
                split_files.setdefault(rel, []).append((part[0], i))
    if split_files:
        print("\nFiles too big for one disc (cut into parts):")
        for rel, parts in split_files.items():
            print(f"  {rel}: {len(parts)} parts")
    if dry_run:
        return

    out.mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(discs, 1):
        root = out / f"disc{i}"
        for _size, rel, part in d["items"]:
            if part is None:
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src / rel, dest)
            else:
                num, off, length = part
                dest = root / rel.parent / f"{rel.name}{SPLIT_CHUNK_SUFFIX}{num:03d}"
                dest.parent.mkdir(parents=True, exist_ok=True)
                copy_range(src / rel, dest, off, length)
        with open(root / "DISC_CONTENTS.txt", "w", encoding="utf-8") as f:
            f.write(f"Disc {i} of {len(discs)}\n\n")
            for _s, rel, part in sorted(d["items"], key=lambda x: str(x[1])):
                f.write(f"{rel}" + (f"  (part {part[0]})" if part else "") + "\n")
        print(f"  wrote {root}")

    if split_files:
        write_join_instructions(out, split_files, len(discs))
    print("\nDone. Burn each discN folder to its own disc.")


def copy_range(src: Path, dest: Path, offset: int, length: int, buf=16 * 1024 * 1024):
    with open(src, "rb") as fi, open(dest, "wb") as fo:
        fi.seek(offset)
        left = length
        while left:
            data = fi.read(min(buf, left))
            if not data:
                break
            fo.write(data)
            left -= len(data)


def write_join_instructions(out: Path, split_files, n_discs):
    lines = ["Some files were too big for one disc and were cut into parts.",
             "To rebuild one, copy all its parts into one folder, then run:", ""]
    for rel, parts in split_files.items():
        parts = sorted(parts)
        names = [f"{rel.name}{SPLIT_CHUNK_SUFFIX}{p:03d}" for p, _ in parts]
        where = ", ".join(f"part {p} on disc{d}" for p, d in parts)
        lines.append(f"{rel}  ({where})")
        lines.append("  Windows: copy /b " + "+".join(f'"{n}"' for n in names) + f' "{rel.name}"')
        lines.append("  Mac/Linux: cat " + " ".join(f'"{n}"' for n in names) + f' > "{rel.name}"')
        lines.append("")
    text = "\n".join(lines)
    for i in range(1, n_discs + 1):
        (out / f"disc{i}" / "HOW_TO_JOIN_SPLIT_FILES.txt").write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------
# Reading the DVD: a VIDEO_TS folder, a mounted disc, or an .iso file
# --------------------------------------------------------------------------

def need_tools(*names):
    missing = [n for n in names if shutil.which(n) is None]
    if missing:
        sys.exit("Missing tool(s): " + ", ".join(missing) +
                 "\nInstall them and make sure they are on your PATH."
                 "\n  macOS:   brew install ffmpeg dvdauthor"
                 "\n  Linux:   sudo apt install ffmpeg dvdauthor"
                 "\n  Windows: ffmpeg from ffmpeg.org; dvdauthor via WSL or Cygwin")


class DvdSource:
    """The files of a VIDEO_TS folder, read either from a folder or from inside an .iso.
    Each file is remembered as (container file, byte offset, size), so an ISO never
    has to be unpacked."""

    def __init__(self, src: Path):
        self.entries = {}
        if src.is_file():
            self._open_iso(src)
        else:
            vt = None
            for cand in (src / "VIDEO_TS", src / "video_ts", src):
                if cand.is_dir() and any(p.name.upper().endswith(".IFO") for p in cand.iterdir()):
                    vt = cand
                    break
            if vt is None:
                sys.exit(f"No VIDEO_TS folder with .IFO files found in {src}.")
            for p in vt.iterdir():
                if p.is_file():
                    self.entries[p.name.upper()] = (p, 0, p.stat().st_size)

    def _open_iso(self, iso_path: Path):
        try:
            import pycdlib
        except ImportError:
            sys.exit("Reading .iso files needs pycdlib:  pip install pycdlib\n"
                     "(Or double-click the .iso to mount it and point the script at that drive.)")
        iso = pycdlib.PyCdlib()
        try:
            iso.open(str(iso_path))
            children = list(iso.list_children(iso_path="/VIDEO_TS"))
        except Exception as e:  # noqa: BLE001
            sys.exit(f"Couldn't find a VIDEO_TS folder inside {iso_path.name} ({e}).\n"
                     "Try mounting the .iso (double-click it) and pointing the script at that drive.")
        for c in children:
            if c.is_dir():
                continue
            name = c.file_identifier().decode("ascii", "replace").split(";")[0].upper()
            self.entries[name] = (iso_path, c.extent_location() * SECTOR, c.get_data_length())
        iso.close()
        if not any(n.endswith(".IFO") for n in self.entries):
            sys.exit(f"{iso_path.name} has no VIDEO_TS .IFO files. Is it a video DVD image?")

    def has(self, name):
        return name.upper() in self.entries

    def size(self, name):
        return self.entries[name.upper()][2]

    def read(self, name):
        path, off, size = self.entries[name.upper()]
        with open(path, "rb") as f:
            f.seek(off)
            return f.read(size)

    def reader(self, names):
        return ByteReader([self.entries[n.upper()] for n in names])


class ByteReader:
    """Treat several file pieces (VTS_01_1.VOB, VTS_01_2.VOB, ...) as one continuous stream."""

    def __init__(self, segments):
        self.segs = []
        pos = 0
        for path, off, size in segments:
            self.segs.append((pos, pos + size, path, off))
            pos += size
        self.size = pos

    def chunks(self, start, end, buf=16 * 1024 * 1024):
        for s, e, path, off in self.segs:
            a, b = max(start, s), min(end, e)
            if a >= b:
                continue
            with open(path, "rb") as f:
                f.seek(off + a - s)
                left = b - a
                while left:
                    data = f.read(min(buf, left))
                    if not data:
                        break
                    yield data
                    left -= len(data)

    def read(self, start, length):
        return b"".join(self.chunks(start, min(self.size, start + length)))

    def copy(self, start, end, dest: Path):
        with open(dest, "wb") as out:
            for data in self.chunks(start, end):
                out.write(data)


def title_vob_names(dvd: DvdSource, vts: int):
    return [f"VTS_{vts:02d}_{i}.VOB" for i in range(1, 10) if dvd.has(f"VTS_{vts:02d}_{i}.VOB")]


def main_titleset(dvd: DvdSource) -> int:
    best, best_size = None, -1
    for name in dvd.entries:
        if name.startswith("VTS_") and name.endswith("_0.IFO"):
            vts = int(name[4:6])
            size = sum(dvd.size(n) for n in title_vob_names(dvd, vts))
            if size > best_size:
                best, best_size = vts, size
    if best is None:
        sys.exit("No title sets (VTS_xx_0.IFO) found.")
    return best


def bcd(b):
    return (b >> 4) * 10 + (b & 0x0F)


def dvd_time(raw: bytes) -> float:
    h, m, s, f = raw
    fps = 30 if (f >> 6) == 3 else 25
    return bcd(h) * 3600 + bcd(m) * 60 + bcd(s) + bcd(f & 0x3F) / fps


def read_chapters(dvd: DvdSource, vts: int):
    """Chapters of every title in the title set, in play order, with their exact
    position inside the title VOBs (taken from the disc's own IFO file)."""
    name = f"VTS_{vts:02d}_0.IFO"
    if not dvd.has(name):
        name = f"VTS_{vts:02d}_0.BUP"
    d = dvd.read(name)
    if d[:12] != b"DVDVIDEO-VTS":
        sys.exit(f"{name} doesn't look like a DVD title set file.")
    u16 = lambda o: struct.unpack_from(">H", d, o)[0]
    u32 = lambda o: struct.unpack_from(">I", d, o)[0]

    ptt = u32(0xC8) * SECTOR
    pgci = u32(0xCC) * SECTOR

    def pgc(pgcn):
        base = pgci + u32(pgci + 8 + (pgcn - 1) * 8 + 4)
        n_prog, n_cells = d[base + 2], d[base + 3]
        prog_map = [d[base + u16(base + 0xE6) + i] for i in range(n_prog)]
        cbase = base + u16(base + 0xE8)
        cells = []
        for c in range(n_cells):
            o = cbase + c * 24
            cells.append({"angle": ((d[o] >> 4) & 3) == 1,   # block type 01 = angle block
                          "time": dvd_time(d[o + 4:o + 8]),
                          "first": u32(o + 8), "last": u32(o + 20)})
        return prog_map, cells

    n_titles = u16(ptt)
    end = ptt + u32(ptt + 4) + 1
    offsets = [ptt + u32(ptt + 8 + i * 4) for i in range(n_titles)] + [end]
    chapters, cache = [], {}
    for t in range(n_titles):
        for o in range(offsets[t], offsets[t + 1], 4):
            pgcn, pgn = u16(o), u16(o + 2)
            if pgcn not in cache:
                cache[pgcn] = pgc(pgcn)
            prog_map, cells = cache[pgcn]
            first_cell = prog_map[pgn - 1]
            last_cell = prog_map[pgn] - 1 if pgn < len(prog_map) else len(cells)
            cs = cells[first_cell - 1:last_cell]
            chapters.append({
                "num": len(chapters) + 1,
                "start": cs[0]["first"] * SECTOR,
                "end": (cs[-1]["last"] + 1) * SECTOR,
                "duration": sum(c["time"] for c in cs),
                "angle": any(c["angle"] for c in cs),
            })
    if not chapters:
        sys.exit("No chapters found on this disc.")
    return merge_overlapping(chapters, n_titles)


def merge_overlapping(raw, n_titles=1):
    """Home-video discs often have several titles that play the SAME video: a
    "Play All" title plus one title per scene, or a duplicate for a different menu.
    Counting each would add the same bytes up twice. So: take the stretch of video
    that any title covers, and cut it at every chapter start any title defines.
    Each piece of video is then counted exactly once, in disc order."""
    spans = sorted((c["start"], c["end"]) for c in raw if c["end"] > c["start"])
    covered = []                      # union of everything any title plays
    for a, b in spans:
        if covered and a <= covered[-1][1]:
            covered[-1][1] = max(covered[-1][1], b)
        else:
            covered.append([a, b])
    starts = sorted({c["start"] for c in raw} | {a for a, _ in covered})
    chapters = []
    for a, b in covered:
        cuts = [s for s in starts if a <= s < b] + [b]
        for s, e in zip(cuts, cuts[1:]):
            src = next(c for c in raw if c["start"] <= s and e <= c["end"])
            frac = (e - s) / max(1, src["end"] - src["start"])
            chapters.append({"num": len(chapters) + 1, "start": s, "end": e,
                             "duration": src["duration"] * frac, "angle": src["angle"]})
    raw_total = sum(c["end"] - c["start"] for c in raw)
    real_total = sum(c["end"] - c["start"] for c in chapters)
    if raw_total > real_total * 1.01:
        print(f"Note: the disc has {n_titles} titles that reuse the same video "
              f"(e.g. a Play All plus one per scene); each part is counted once.")
    return chapters


def read_stream_info(dvd: DvdSource, vts: int):
    """Subtitle colour palette and audio/subtitle language labels of the main title.
    DVD subtitles store only colour *numbers*; the actual colours live in a 16-entry
    palette in the IFO file. Without copying it, subtitles can come out in the wrong
    colours (e.g. black instead of white)."""
    name = f"VTS_{vts:02d}_0.IFO" if dvd.has(f"VTS_{vts:02d}_0.IFO") else f"VTS_{vts:02d}_0.BUP"
    d = dvd.read(name)
    u16 = lambda o: struct.unpack_from(">H", d, o)[0]
    u32 = lambda o: struct.unpack_from(">I", d, o)[0]

    def lang(b):
        code = d[b:b + 2]
        return code.decode("ascii").lower() if code.isalpha() else None

    # track type ("code extension"): e.g. director's commentary, large subtitles
    a_kind = {1: "normal", 2: "impaired", 3: "comments1", 4: "comments2"}
    s_kind = {1: "normal", 2: "large", 3: "children", 5: "normal_cc", 6: "large_cc",
              7: "children_cc", 9: "forced", 13: "director", 14: "large_director",
              15: "children_director"}
    audio = [(lang(0x204 + i * 8 + 2), a_kind.get(d[0x204 + i * 8 + 5]))
             for i in range(min(8, u16(0x202)))]
    subs = [(lang(0x256 + i * 6 + 2), s_kind.get(d[0x256 + i * 6 + 5]))
            for i in range(min(32, u16(0x254)))]
    # palette of the program chain that the first title starts with
    ptt, pgci = u32(0xC8) * SECTOR, u32(0xCC) * SECTOR
    pgcn = u16(ptt + u32(ptt + 8)) if u16(ptt) else 1
    base = pgci + u32(pgci + 8 + (pgcn - 1) * 8 + 4)
    pal = d[base + 0xA4:base + 0xA4 + 64]
    palette = [pal[i * 4 + 1:i * 4 + 4].hex() for i in range(16)] if any(pal) else None
    # audio format details, as recorded on the disc
    codecs = {0: "Dolby Digital", 2: "MPEG", 3: "MPEG", 4: "PCM", 6: "DTS"}
    audio_desc = []
    for i in range(len(audio)):
        b0, b1 = d[0x204 + i * 8], d[0x204 + i * 8 + 1]
        ch = (b1 & 7) + 1
        name = {1: "Mono", 2: "Stereo", 6: "5.1", 7: "6.1", 8: "7.1"}.get(ch)
        layout = f"{name} ({ch} ch)" if name else f"{ch} ch"
        codec = codecs.get(b0 >> 5, "")
        audio_desc.append(" ".join(x for x in (codec, layout) if x))
    return {"palette": palette, "audio": audio, "subs": subs, "audio_desc": audio_desc}


def is_nav_pack(sector: bytes) -> bool:
    """Every DVD video unit (~0.5 s of video) starts with a navigation pack: an MPEG
    pack header immediately followed by a system header. Cutting right before one is
    a clean cut: the next picture is a full keyframe and no audio/subtitle packet is torn."""
    if len(sector) < 24 or sector[:4] != b"\x00\x00\x01\xba":
        return False
    hdr = 14 + (sector[13] & 7)
    return sector[hdr:hdr + 4] == b"\x00\x00\x01\xbb"


def find_clean_cut(reader: ByteReader, lo, hi, target, window=64 * 1024 * 1024):
    """Byte offset of the navigation pack nearest to `target` (between lo and hi)."""
    target -= target % SECTOR
    step = 4 * 1024 * 1024
    for dist in range(0, window, step):
        for base in (target + dist, target - dist - step):
            a, b = max(lo + SECTOR, base), min(hi, base + step)
            if a >= b:
                continue
            a -= a % SECTOR
            data = reader.read(a, b - a)
            hits = [a + i for i in range(0, len(data), SECTOR) if is_nav_pack(data[i:i + SECTOR])]
            if hits:
                return min(hits, key=lambda h: abs(h - target))
    return None


def video_props(sample: Path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_streams", "-of", "json", str(sample)], capture_output=True, text=True)
    if r.returncode or not json.loads(r.stdout or "{}").get("streams"):
        sys.exit("ffprobe couldn't read the video:\n" + r.stderr +
                 "\n(A commercial, copy-protected DVD can't be read this way.)")
    v = json.loads(r.stdout)["streams"][0]
    height = int(v.get("height", 480))
    dar = v.get("display_aspect_ratio", "4:3")
    return {"format": "pal" if height == 576 else "ntsc",
            "height": 576 if height == 576 else 480,
            "aspect": "16:9" if dar.startswith("16") else "4:3"}


def split_contiguous(sizes, n):
    """Split a list of sizes into at most n consecutive groups, keeping the biggest
    group as small as possible. Returns ([(start, end), ...], biggest_group_size)."""
    lo, hi = max(sizes), sum(sizes)
    while lo < hi:
        mid = (lo + hi) // 2
        groups, acc = 1, 0
        for s in sizes:
            if acc + s > mid:
                groups, acc = groups + 1, s
            else:
                acc += s
        if groups <= n:
            hi = mid
        else:
            lo = mid + 1
    out, start, acc = [], 0, 0
    for i, s in enumerate(sizes):
        if acc + s > lo:
            out.append((start, i))
            start, acc = i, 0
        acc += s
    out.append((start, len(sizes)))
    return out, lo


def plan_discs(chapters, reader, capacity, forced_parts):
    """Decide which chapters go on which disc.

    1. Work out how many discs are needed (total size / usable space per disc).
    2. Try to share the chapters out so the discs come out about equal in size,
       cutting only BETWEEN chapters. Normally this is all that's needed.
    3. If that can't fit (e.g. one huge chapter), cut a chapter at the ideal
       split point instead, at the nearest clean video boundary, and label it
       "continued" on the next disc's menu."""
    budget = capacity - MENU_RESERVE
    pieces = [dict(c, part=1, size=c["end"] - c["start"]) for c in chapters]
    total = sum(p["size"] for p in pieces)
    n = forced_parts or max(2, math.ceil(total / budget))

    groups, biggest = split_contiguous([p["size"] for p in pieces], n)
    if biggest <= budget and len(groups) == n:
        return pieces, groups, n, []

    # cut inside chapters at the ideal boundaries
    cut_chapters = []
    for i in range(1, n):
        boundary, acc = total * i // n, 0
        for k, p in enumerate(pieces):
            if acc < boundary < acc + p["size"]:
                cut = find_clean_cut(reader, p["start"], p["end"], p["start"] + boundary - acc)
                if cut is None:
                    sys.exit(f"Couldn't find a clean place to cut chapter {p['num']}.")
                frac = (cut - p["start"]) / p["size"]
                a = dict(p, end=cut, size=cut - p["start"], duration=p["duration"] * frac)
                b = dict(p, start=cut, size=p["end"] - cut, duration=p["duration"] * (1 - frac),
                         part=p["part"] + 1)
                pieces[k:k + 1] = [a, b]
                break
            acc += p["size"]
    groups, biggest = split_contiguous([p["size"] for p in pieces], n)

    # glue back together any cut whose two halves ended up on the same disc
    merged, new_groups = [], []
    for a, b in groups:
        start = len(merged)
        for p in pieces[a:b]:
            if len(merged) > start and merged[-1]["num"] == p["num"]:
                q = merged[-1]
                merged[-1] = dict(q, end=p["end"], size=q["size"] + p["size"],
                                  duration=q["duration"] + p["duration"])
            else:
                merged.append(dict(p))
        new_groups.append((start, len(merged)))
    for gi in range(1, len(new_groups)):
        first = merged[new_groups[gi][0]]
        if first["part"] > 1:
            cut_chapters.append(first["num"])
    # renumber parts so they read 1, 2, ... after merging
    last_num, part = None, 0
    for p in merged:
        part = part + 1 if p["num"] == last_num else 1
        p["part"], last_num = part, p["num"]
    return merged, new_groups, n, cut_chapters


# --------------------------------------------------------------------------
# Menu building
# --------------------------------------------------------------------------

MENU_RESERVE = 40_000_000   # room left on each disc for menus and DVD structure files

FONT_CANDIDATES = [
    "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def load_font(size):
    from PIL import ImageFont
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def grab_menu_background(dvd: DvdSource, vts: int, work: Path):
    """A still from the original disc's menu (title-set menu, else main menu)."""
    for name in (f"VTS_{vts:02d}_0.VOB", "VIDEO_TS.VOB"):
        if dvd.has(name) and dvd.size(name) > 100_000:
            tmp = work / "orig_menu.vob"
            dvd.reader([name]).copy(0, 60_000_000, tmp)
            out = work / "orig_menu.png"
            for ss in ("1", "0"):
                r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", ss, "-i", str(tmp),
                                    "-frames:v", "1", str(out)], capture_output=True)
                if r.returncode == 0 and out.exists():
                    return out
    return None


LANG_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "sv": "Swedish", "no": "Norwegian", "da": "Danish",
    "fi": "Finnish", "pl": "Polish", "ru": "Russian", "uk": "Ukrainian", "cs": "Czech",
    "hu": "Hungarian", "el": "Greek", "tr": "Turkish", "he": "Hebrew", "ar": "Arabic",
    "hi": "Hindi", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "th": "Thai",
    "vi": "Vietnamese", "id": "Indonesian", "tl": "Tagalog", "ro": "Romanian",
    "bg": "Bulgarian", "hr": "Croatian", "sr": "Serbian", "sk": "Slovak", "sl": "Slovenian",
    "et": "Estonian", "lv": "Latvian", "lt": "Lithuanian", "is": "Icelandic", "ga": "Irish",
    "ca": "Catalan", "eu": "Basque", "gl": "Galician", "ms": "Malay", "fa": "Persian",
    "ur": "Urdu", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "pa": "Punjabi",
    "gu": "Gujarati", "mr": "Marathi", "kn": "Kannada", "ml": "Malayalam", "si": "Sinhala",
    "km": "Khmer", "lo": "Lao", "my": "Burmese", "mn": "Mongolian", "ka": "Georgian",
    "hy": "Armenian", "az": "Azerbaijani", "kk": "Kazakh", "uz": "Uzbek", "sw": "Swahili",
    "am": "Amharic", "yo": "Yoruba", "zu": "Zulu", "af": "Afrikaans", "sq": "Albanian",
    "mk": "Macedonian", "bs": "Bosnian", "be": "Belarusian", "la": "Latin", "cy": "Welsh",
    "yi": "Yiddish", "haw": "Hawaiian", "mi": "Maori", "sm": "Samoan", "to": "Tongan",
}
TYPE_NAMES = {"impaired": "Described", "comments1": "Commentary", "comments2": "Commentary 2",
              "large": "Large", "children": "Children", "normal_cc": "CC", "large_cc": "Large CC",
              "children_cc": "Children CC", "forced": "Forced", "director": "Commentary",
              "large_director": "Commentary, Large", "children_director": "Commentary, Children"}


def track_names(streams, word, details=None):
    """Menu labels from what the disc records about each track:
    [('en', 'comments1')] + ['Dolby Digital 2.0'] -> ['English (Commentary) · Dolby Digital Stereo']"""
    names = []
    for i, (code, kind) in enumerate(streams):
        name = LANG_NAMES.get(code, code.upper() if code else f"{word} {i + 1}")
        if kind in TYPE_NAMES:
            name += f" ({TYPE_NAMES[kind]})"
        if details and details[i]:
            name += f" · {details[i]}"
        names.append(name)
    for i, n in enumerate(names):               # still identical? number them
        if names.count(n) > 1:
            names[i] = f"{n} · #{i + 1}"
    return names


def track_menus(info, first_extra_menu):
    """Audio / Subtitles pickers. The buttons set the player's own audio and subtitle
    settings, which the player keeps while playing, when you go back to the menu and
    when you pick another chapter (until you change them here or with the remote)."""
    top, extra = [], []
    if not info:
        return top, extra
    menu_no = first_extra_menu
    if len(info["audio"]) > 1:
        names = track_names(info["audio"], "Audio", info.get("audio_desc"))
        items = [(n, f"audio = {i}; jump menu 1;") for i, n in enumerate(names)]
        pre = "button = 1024; " + " ".join(
            f"if (audio eq {i}) button = {(i + 1) * 1024};" for i in range(len(names)))
        extra.append({"title": "Audio", "items": items, "pre": pre})
        top.append(("Audio", f"jump menu {menu_no};"))
        menu_no += 1
    if info["subs"]:
        names = track_names(info["subs"], "Subtitles")
        items = [("Off", "subtitle = 0; jump menu 1;")]
        items += [(n, f"subtitle = {64 + i}; jump menu 1;") for i, n in enumerate(names)]
        pre = "button = 1024; " + " ".join(
            f"if (subtitle eq {64 + i}) button = {(i + 2) * 1024};" for i in range(len(names)))
        extra.append({"title": "Subtitles", "items": items, "pre": pre})
        top.append(("Subtitles", f"jump menu {menu_no};"))
    return top, extra


def chapter_page_count(n_items):
    return max(1, math.ceil(n_items / 14))


def make_menu_pages(disc_no, n_discs, items_in, props, bg_img, heading, work: Path,
                    top_extra=(), extra_pages=()):
    """Draw the menu page(s) for one disc.
    items_in:    [(label, local_chapter_number)] chapter buttons
    top_extra:   [(label, command)] extra buttons on the "Play All" row (Audio, Subtitles)
    extra_pages: [{"title", "items": [(label, command)], "pre"}] picker pages
    Returns [{"bg", "hl", "sel", "buttons": [(name, (x0,y0,x1,y1), command)], "pre"?}]."""
    from PIL import Image, ImageDraw

    H = props["height"]
    W = 720                                              # stored width of DVD video
    DW = 854 if props["aspect"] == "16:9" else 640       # width as seen on the TV
    sx = W / DW
    plain = bg_img is None
    if plain:   # clean background: a soft dark-blue gradient
        bg = Image.linear_gradient("L").resize((DW, H))
        bg = Image.merge("RGB", [bg.point(lambda v: 14 + v * 10 // 255),
                                 bg.point(lambda v: 20 + v * 16 // 255),
                                 bg.point(lambda v: 38 + v * 30 // 255)])
    else:
        bg = bg_img.resize((DW, H))

    title_font = load_font(int(H * 0.075))
    item_font = load_font(int(H * 0.046))
    small_font = load_font(int(H * 0.036))

    rows_per_col = 7
    per_page = rows_per_col * 2
    chunks = [items_in[i:i + per_page] for i in range(0, len(items_in), per_page)] or [[]]
    n_pages = len(chunks)
    margin_x, top = int(DW * 0.10), int(H * 0.09)
    line_h = int(H * 0.068)
    marker = int(H * 0.03)
    th = int(H * 0.046)

    def start_page(n_rows, title, subtitle):
        img = bg.copy().convert("RGBA")
        # over a picture: dark see-through panel so the picture reads as a backdrop
        panel_bottom = min(H - int(H * 0.06), top + int(H * 0.17) + int(line_h * (n_rows + 0.6)))
        if not plain:
            shade = Image.new("RGBA", img.size, (0, 0, 0, 0))
            ImageDraw.Draw(shade).rounded_rectangle(
                (margin_x - 24, top - 18, DW - margin_x + 24, panel_bottom), radius=16,
                fill=(8, 10, 20, 185))
            img = Image.alpha_composite(img, shade)
        img = img.convert("RGB")
        dr = ImageDraw.Draw(img)
        dr.text((margin_x, top), title, font=title_font, fill=(255, 255, 255))
        dr.text((margin_x, top + int(H * 0.095)), subtitle, font=small_font, fill=(200, 205, 215))
        return img, dr

    def finish_page(img, dr, items, name, pre=None):
        """items: [(label, (x, y), command, max_width)] -> draw text, highlight layers."""
        hl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dh, ds = ImageDraw.Draw(hl), ImageDraw.Draw(sel)
        buttons = []
        for bi, (label, (x, y), cmd, maxw) in enumerate(items):
            while dr.textlength(label, font=item_font) > maxw and len(label) > 4:
                label = label[:-2].rstrip() + "…" if not label.endswith("…") else label[:-2] + "…"
            tx = x + marker + 8
            dr.text((tx, y), label, font=item_font, fill=(240, 240, 240))
            tw = dr.textlength(label, font=item_font)
            # button area in stored (720-wide) coordinates, on even lines
            x0 = int(x * sx) // 2 * 2
            text_end = min(W - 2, int((tx + tw + 6) * sx) // 2 * 2)
            # clickable across the whole row/column, not just the words
            x1 = max(text_end, min(W - 2, int((tx + maxw) * sx) // 2 * 2))
            y0b = (y - 2) // 2 * 2
            y1b = min(H - 2, (y + th + 6) // 2 * 2)       # stays clear of the next row
            # highlight = arrow + underline, solid shapes only (DVD buttons allow few colours)
            mx, my = int(x * sx), y + th // 2 + 2
            tri = [(mx, my - marker // 2), (mx, my + marker // 2), (mx + int(marker * sx * 0.8), my)]
            ul = [(int(tx * sx), y1b - 4), (text_end, y1b - 2)]
            dh.polygon(tri, fill=(255, 210, 0, 255))
            dh.rectangle(ul, fill=(255, 210, 0, 255))
            ds.polygon(tri, fill=(255, 255, 255, 255))
            ds.rectangle(ul, fill=(255, 255, 255, 255))
            buttons.append((f"b{bi + 1}", (x0, y0b, x1, y1b), cmd))
        stem = work / f"menu_d{disc_no}_{name}"
        img.resize((W, H), Image.LANCZOS).save(f"{stem}_bg.png")
        hl.save(f"{stem}_hl.png")
        sel.save(f"{stem}_sel.png")
        page = {"bg": Path(f"{stem}_bg.png"), "hl": Path(f"{stem}_hl.png"),
                "sel": Path(f"{stem}_sel.png"), "buttons": buttons, "preview": img}
        if pre:
            page["pre"] = pre
        return page

    pages = []
    full_w = DW - 2 * margin_x
    for pi, chunk in enumerate(chunks):
        cols = 1 if len(chunk) <= rows_per_col else 2
        col_w = full_w // cols
        rows = min(rows_per_col, len(chunk)) + (2 if n_pages > 1 else 1)
        sub = f"Disc {disc_no} of {n_discs}" + (f"   ·   page {pi + 1} of {n_pages}" if n_pages > 1 else "")
        img, dr = start_page(rows, heading or "Chapters", sub)

        items = []
        y0 = top + int(H * 0.17)
        slot = marker + 8 + 6                             # arrow + gap before the text
        items.append(("Play All", (margin_x, y0), "jump title 1 chapter 1;", full_w * 0.40 - slot))
        for k, (label, cmd) in enumerate(top_extra):     # Audio / Subtitles on the same row
            items.append((label, (margin_x + int(full_w * (0.40 + 0.30 * k)), y0), cmd,
                          full_w * 0.30 - slot))
        y_grid = y0 + int(line_h * 1.25)
        for i, (label, local) in enumerate(chunk):
            col, row = divmod(i, rows_per_col)
            items.append((label, (margin_x + col * col_w, y_grid + row * line_h),
                          f"jump title 1 chapter {local};", col_w - marker * 2 - 10))
        y_nav = y_grid + rows_per_col * line_h + int(line_h * 0.2)
        if pi > 0:
            items.append(("< Previous", (margin_x, y_nav), f"jump menu {pi};", col_w))
        if pi < n_pages - 1:
            items.append(("Next >", (margin_x + col_w, y_nav), f"jump menu {pi + 2};", col_w))
        pages.append(finish_page(img, dr, items, f"p{pi + 1}"))

    for ep in extra_pages:
        opts = ep["items"][:12]                      # DVD menus fit about a dozen rows
        img, dr = start_page(len(opts) + 1, ep["title"], f"Disc {disc_no} of {n_discs}")
        y0 = top + int(H * 0.17)
        items = [(label, (margin_x, y0 + i * line_h), cmd, full_w - marker * 2 - 10)
                 for i, (label, cmd) in enumerate(opts)]
        items.append(("< Back", (margin_x, y0 + len(opts) * line_h + int(line_h * 0.3)),
                      "jump menu 1;", full_w))
        pages.append(finish_page(img, dr, items, ep["title"].lower(), ep.get("pre")))
    return pages


def encode_menu(page, props, work: Path, idx: str):
    """Still image -> 1 s MPEG-2 menu clip -> add the buttons with spumux."""
    fps = "30000/1001" if props["format"] == "ntsc" else "25"
    raw = work / f"menu_{idx}_raw.mpg"
    final = work / f"menu_{idx}.mpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", fps,
                    "-i", str(page["bg"]), "-f", "lavfi",
                    "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-t", "1", "-target", f"{props['format']}-dvd", "-aspect", props["aspect"],
                    "-c:a", "ac3", "-b:a", "128k", str(raw)], check=True)
    btns = "\n".join(f'      <button name="{n}" x0="{r[0]}" y0="{r[1]}" x1="{r[2]}" y1="{r[3]}" />'
                     for n, r, _ in page["buttons"])
    xml = work / f"menu_{idx}.xml"
    xml.write_text(
        "<subpictures>\n  <stream>\n"
        f'    <spu force="yes" start="00:00:00.00" highlight="{page["hl"]}" select="{page["sel"]}">\n'
        f"{btns}\n    </spu>\n  </stream>\n</subpictures>\n", encoding="utf-8")
    env = dict(os.environ, VIDEO_FORMAT=props["format"].upper())
    with open(raw, "rb") as fi, open(final, "wb") as fo:
        r = subprocess.run(["spumux", "-s", "0", str(xml)], stdin=fi, stdout=fo,
                           stderr=subprocess.PIPE, env=env)
    if r.returncode:
        sys.exit("spumux failed:\n" + r.stderr.decode(errors="replace"))
    return final


def author_disc(dest: Path, vob_entries, menus, pages, props, work: Path, info=None):
    """vob_entries: [(file, starts_chapter)]"""
    if dest.exists():
        shutil.rmtree(dest)
    wide = ' widescreen="nopanscan"' if props["aspect"] == "16:9" else ""
    menu_pgcs = []
    for i, (mpg, page) in enumerate(zip(menus, pages)):
        btn_xml = "\n".join(f'        <button name="{n}">{cmd}</button>' for n, _, cmd in page["buttons"])
        entry = ' entry="root"' if i == 0 else ""
        pre = f"        <pre>{page['pre']}</pre>\n" if page.get("pre") else ""
        menu_pgcs.append(f"      <pgc{entry}>\n{pre}{btn_xml}\n"
                         f'        <vob file="{mpg}" pause="inf" />\n      </pgc>')
    vobs = "\n".join(f'        <vob file="{f}"' + (' chapters="0"' if chap else "") + " />"
                     for f, chap in vob_entries)
    # keep the original subtitle colours and language labels
    streams_xml, pal_attr = "", ""
    if info:
        for tag, streams in (("audio", info["audio"]), ("subpicture", info["subs"])):
            for code, kind in streams:
                streams_xml += (f"      <{tag}" + (f' lang="{code}"' if code else "")
                                + (f' content="{kind}"' if kind else "") + " />\n")
        if info["palette"]:
            pal_file = work / "palette.yuv"
            pal_file.write_text("\n".join(info["palette"]) + "\n", encoding="ascii")
            pal_attr = f' palette="{pal_file}"'
    xml = work / f"{dest.name}.xml"
    xml.write_text(
        f'<dvdauthor dest="{dest}">\n'
        f"  <vmgm>\n    <fpc>jump titleset 1 menu;</fpc>\n  </vmgm>\n"
        f"  <titleset>\n    <menus>\n"
        f'      <video format="{props["format"]}" aspect="{props["aspect"]}"{wide} />\n'
        + "\n".join(menu_pgcs) +
        f"\n    </menus>\n    <titles>\n"
        f'      <video format="{props["format"]}" aspect="{props["aspect"]}"{wide} />\n'
        + streams_xml +
        f"      <pgc{pal_attr}>\n{vobs}\n        <post>call menu;</post>\n      </pgc>\n"
        f"    </titles>\n  </titleset>\n</dvdauthor>\n", encoding="utf-8")
    env = dict(os.environ, VIDEO_FORMAT=props["format"].upper())
    r = subprocess.run(["dvdauthor", "-x", str(xml)], env=env, capture_output=True, text=True)
    if r.returncode:
        sys.exit("dvdauthor failed:\n" + r.stderr[-3000:])


def disc_label(name, disc_no, n_discs):
    """Volume name burned onto the disc, e.g. SMITH_FAMILY_2024_D1OF2. Players with a
    resume memory tell discs apart by their contents and name, so each disc gets its own."""
    base = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:22] or "DVD"
    return f"{base}_D{disc_no}OF{n_discs}"


def make_iso(folder: Path, iso: Path, label: str):
    """Optional: build a burnable DVD-Video .iso (needs mkisofs/genisoimage/xorriso)."""
    for tool, args in (("genisoimage", []), ("mkisofs", []), ("xorriso", ["-as", "mkisofs"])):
        if shutil.which(tool):
            subprocess.run([tool, *args, "-dvd-video", "-V", label[:32], "-quiet",
                            "-o", str(iso), str(folder)], check=True)
            return True
    return False


def load_names(path):
    names = {}
    if path:
        for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                names[i] = line.strip()
    return names


def run_video(src: Path, out: Path, capacity: int, parts: int, dry_run: bool,
              heading: str, names_file, bg_choice: str, want_iso: bool, menu_min: float = 0):
    need_tools("ffmpeg", "ffprobe", "dvdauthor", "spumux")
    try:
        from PIL import Image, ImageFilter
    except ImportError:
        sys.exit("This mode needs Pillow for drawing the menus:  pip install pillow")

    dvd = DvdSource(src)
    vts = main_titleset(dvd)
    reader = dvd.reader(title_vob_names(dvd, vts))
    chapters = read_chapters(dvd, vts)
    for c in chapters:
        c["end"] = min(c["end"], reader.size)
    if any(c["angle"] for c in chapters):
        print("WARNING: this disc uses multiple camera angles; only simple discs are supported.")
    names = load_names(names_file)
    stream_info_ = read_stream_info(dvd, vts)

    pieces, groups, n, cut = plan_discs(chapters, reader, capacity, parts)
    total = sum(p["size"] for p in pieces)
    print(f"Source: {src.name}  {human(total)}, {hms(sum(c['duration'] for c in chapters))}, "
          f"{len(chapters)} chapters")
    print(f"Plan: {n} discs, {human(capacity - MENU_RESERVE)} usable on each")
    for i, (a, b) in enumerate(groups, 1):
        g = pieces[a:b]
        sz = sum(p["size"] for p in g)
        first = f"{g[0]['num']}" + (" (2nd half)" if g[0]["part"] > 1 else "")
        last = f"{g[-1]['num']}" + (" (1st half)" if b < len(pieces) and pieces[b]["num"] == g[-1]["num"] else "")
        flag = "   <-- too big!" if sz > capacity - MENU_RESERVE else ""
        print(f"  disc{i}: chapters {first} to {last}  {human(sz)}  "
              f"{hms(sum(p['duration'] for p in g))}{flag}")
    if cut:
        print("No split between chapters fit, so chapter " + ", ".join(map(str, cut)) +
              " is cut at a clean video boundary and continues on the next disc.\n"
              "(The pause between discs falls inside that chapter.)")
    # make sure the drive we're writing to has room: the disc folders, the ISOs if
    # asked for, plus one disc's worth of temporary chapter files while it works
    biggest_disc = max(sum(p["size"] for p in pieces[a:b]) for a, b in groups)
    need = total * (2 if (want_iso or locals().get("want_burn")) else 1) + biggest_disc + 200_000_000
    probe_dir = out.resolve()
    while not probe_dir.exists():
        probe_dir = probe_dir.parent
    free = shutil.disk_usage(probe_dir).free
    print(f"Space: needs about {human(need)} where the discs are saved ({out.resolve()}), "
          f"{human(free)} free")
    if free < need:
        sys.exit(f"\nNot enough free space: about {human(need - free)} more is needed on that drive.\n"
                 "Free up space there, or save the output somewhere else.")
    if menu_min:
        shown = [c for c in chapters if c["duration"] >= menu_min * 60]
        print(f"Menu: showing {len(shown)} of {len(chapters)} chapters (those {menu_min:g} min or longer). "
              "The others still play and can be reached with the remote's skip button.")
        if not shown:
            print("  (No chapter is that long, so the menus will only have Play All.)")
    if dry_run:
        return

    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    sample = work / "sample.vob"
    reader.copy(0, 20_000_000, sample)
    props = video_props(sample)

    bg_img = None
    if bg_choice == "original":
        p = grab_menu_background(dvd, vts, work)
        if p:
            bg_img = Image.open(p).convert("RGB").filter(ImageFilter.GaussianBlur(4))
            bg_img = Image.blend(bg_img, Image.new("RGB", bg_img.size, (0, 0, 0)), 0.35)
        else:
            print("(The disc has no menu picture to reuse; using a plain background.)")
    elif bg_choice != "plain":
        bg_img = Image.open(bg_choice).convert("RGB")
        bg_img = Image.blend(bg_img, Image.new("RGB", bg_img.size, (0, 0, 0)), 0.45)

    for di, (a, b) in enumerate(groups, 1):
        print(f"\nBuilding disc{di} ...")
        g = pieces[a:b]
        vob_entries, menu_items, local = [], [], 0
        for k, p in enumerate(g):
            f = work / f"ch{p['num']:03d}_{p['part']}.vob"
            reader.copy(p["start"], p["end"], f)
            starts = p["part"] == 1 or k == 0
            vob_entries.append((f, starts))
            if starts:
                local += 1
                label = names.get(p["num"]) or f"Chapter {p['num']}"
                dur = sum(q["duration"] for q in g if q["num"] == p["num"])
                if p["part"] > 1:
                    label += " (continued)"
                if b < len(pieces) and pieces[b]["part"] > 1 and g[-1]["num"] == p["num"]:
                    label += f" (to disc {di + 1})"
                whole = sum(q["duration"] for q in pieces if q["num"] == p["num"])
                if menu_min and whole < menu_min * 60:
                    continue      # still on the disc (remote's skip button reaches it), just not on the menu
                menu_items.append((f"{label}  {short_time(dur)}", local))
        top_extra, extra_pages = track_menus(stream_info_, chapter_page_count(len(menu_items)) + 1)
        pages = make_menu_pages(di, n, menu_items, props, bg_img, heading, work,
                                top_extra, extra_pages)
        menus = [encode_menu(pg, props, work, f"d{di}p{pi + 1}") for pi, pg in enumerate(pages)]
        dest = out / f"disc{di}"
        author_disc(dest, vob_entries, menus, pages, props, work, stream_info_)
        for f, _ in vob_entries:
            f.unlink()
        size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
        flag = "  <-- TOO BIG for one disc; rerun with --parts " + str(n + 1) if size > capacity else ""
        print(f"  disc{di}: {human(size)}{flag}")
        pages[0]["preview"].save(out / f"disc{di}_menu_preview.png")
        if want_iso:
            iso = out / f"disc{di}.iso"
            if make_iso(dest, iso, disc_label(heading or src.stem, di, n)):
                print(f"  made {iso.name}")
            else:
                print("  (no mkisofs/genisoimage/xorriso found; burn the folder instead)")
    shutil.rmtree(work)
    print("\nDone. Burn each discN folder (or discN.iso) as a DVD-Video disc.")


# --------------------------------------------------------------------------
# SHRINK MODE (re-encode onto one disc)
# --------------------------------------------------------------------------

def run_shrink(src: Path, out: Path, capacity: int, dry_run: bool):
    need_tools("ffmpeg", "ffprobe", "dvdauthor")
    dvd = DvdSource(src)
    vts = main_titleset(dvd)
    reader = dvd.reader(title_vob_names(dvd, vts))
    duration = sum(c["duration"] for c in read_chapters(dvd, vts))

    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    sample = work / "sample.vob"
    reader.copy(0, 50_000_000, sample)
    props = video_props(sample)
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(sample)],
                       capture_output=True, text=True)
    n_audio = sum(1 for s in json.loads(r.stdout)["streams"] if s["codec_type"] == "audio")

    audio_kbps = 192 * max(1, n_audio)
    total_kbps = (capacity - MENU_RESERVE) * 8 / 1000 / duration * 0.97
    video_kbps = int(min(8000, total_kbps - audio_kbps))
    print(f"Movie: {human(reader.size)}, {hms(duration)}")
    print(f"Re-encoding video at ~{video_kbps} kbps to fit one disc "
          f"(original averaged ~{int(reader.size * 8 / 1000 / duration)} kbps)")
    if video_kbps < 2500:
        print("WARNING: that's a low bitrate; picture quality will drop noticeably. "
              "Splitting across two discs ('video' mode) keeps full quality.")
    if dry_run:
        shutil.rmtree(work)
        return

    mpg = work / "movie.mpg"
    base = ["ffmpeg", "-hide_banner", "-y", "-f", "mpeg", "-analyzeduration", "100M",
            "-probesize", "100M", "-i", "pipe:0", "-map", "0:v:0", "-map", "0:a?",
            "-target", f"{props['format']}-dvd", "-aspect", props["aspect"],
            "-b:v", f"{video_kbps}k", "-maxrate", "9000k", "-bufsize", "1835k"]
    passlog = str(work / "pass")

    def run_fed(cmd):
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        try:
            for data in reader.chunks(0, reader.size):
                proc.stdin.write(data)
        except BrokenPipeError:
            pass
        proc.stdin.close()
        if proc.wait():
            sys.exit("ffmpeg failed")

    run_fed(base + ["-pass", "1", "-passlogfile", passlog, "-an", "-f", "dvd", os.devnull])
    run_fed(base + ["-pass", "2", "-passlogfile", passlog, "-c:a", "ac3", "-b:a", "192k", str(mpg)])
    dest = out / "disc1"
    if dest.exists():
        shutil.rmtree(dest)
    env = dict(os.environ, VIDEO_FORMAT=props["format"].upper())
    subprocess.run(["dvdauthor", "-o", str(dest), "-t", str(mpg)], check=True, env=env)
    subprocess.run(["dvdauthor", "-o", str(dest), "-T"], check=True, env=env)
    shutil.rmtree(work)
    size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    print(f"\nDone: {dest} is {human(size)}. Burn it as a DVD-Video disc.")


# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Fit an 8.5 GB DVD onto 4.7 GB discs.")
    ap.add_argument("mode", choices=["data", "video", "shrink"],
                    help="video = split a home-video DVD (with menus); data = split files; "
                         "shrink = re-compress a movie onto one disc")
    ap.add_argument("source", type=Path, help="the DVD: an .iso file, a VIDEO_TS folder, or the disc drive")
    ap.add_argument("output", type=Path, help="folder to write disc1, disc2, ... into")
    ap.add_argument("--capacity", default=str(DEFAULT_CAPACITY),
                    help="usable bytes per disc, e.g. 4.55GB (default)")
    ap.add_argument("--parts", type=int, default=0, help="video mode: force number of discs")
    ap.add_argument("--title", default="", help="video mode: heading shown on the menus")
    ap.add_argument("--chapter-names", default=None,
                    help="video mode: text file with one chapter name per line")
    ap.add_argument("--menu-bg", default="plain",
                    help="video mode: 'plain' (clean, default), 'original' (dimmed still of the "
                         "disc's own menu), or an image file")
    ap.add_argument("--iso", action="store_true",
                    help="video mode: also make a burnable discN.iso (needs mkisofs/genisoimage/xorriso)")
    ap.add_argument("--menu-min", type=float, default=8, metavar="MINUTES",
                    help="video mode: only put chapters at least this many minutes long on the "
                         "menu (default 8; 0 lists every chapter)")
    ap.add_argument("--dry-run", action="store_true", help="show the plan only")
    a = ap.parse_args()

    if not a.source.exists():
        sys.exit(f"Source not found: {a.source}")
    if a.mode == "data" and not a.source.is_dir():
        sys.exit("Data mode needs a folder. To split an .iso of files, mount it first.")
    if a.source.is_dir() and a.output.resolve().is_relative_to(a.source.resolve()):
        sys.exit("Output folder must not be inside the source folder.")
    cap = parse_size(a.capacity)

    if a.mode == "data":
        run_data(a.source, a.output, cap, a.dry_run)
    elif a.mode == "video":
        run_video(a.source, a.output, cap, a.parts, a.dry_run, a.title, a.chapter_names, a.menu_bg, a.iso, a.menu_min)
    else:
        run_shrink(a.source, a.output, cap, a.dry_run)


if __name__ == "__main__":
    main()
