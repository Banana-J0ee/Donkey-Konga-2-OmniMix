#!/usr/bin/env python3
"""Song library tool for the Donkey Konga 2 dynamic song list mod.

Songs live in a library folder, one sub-folder per song:

    library/
      songlist.txt          order of the songs in the game (one folder name per line)
      us_01predictable/
        info.txt            SONGNAME, OFFSET, LENGTH, PRICE, 1E..C, RUBY, COMMENT, GENRE
        1e.mid 1h.mid 1x.mid 2e.mid 2h.mid 2x.mid 4.mid b.mid c.mid
        audio.dsp

Commands:

    songtool.py import DISC LIBRARY --prefix us_ [--base]
        Copy the songs of an extracted disc (a folder with files/Resource/
        SongInfo.res, files/Score and files/stream/score) into the library.
        The last two entries of a disc's song table are its ending song and
        its tutorial, not regular songs, and are left out; with --base they
        are stored as _ending and _tutorial, which every build needs.
        Songs whose title is already in the library are skipped.

    songtool.py build BASE_DISC LIBRARY OUT_DISC [--dol main.dol] [--iso out.iso] [--songlist FILE]
                      [--return-every K]
        Make a new extracted-disc folder from the base disc with every song
        in songlist.txt (or FILE), and optionally an ISO. --return-every K puts
        an extra return panel on the song wheel after every K songs (default 5
        on discs with more than 32 songs, 0 = none).

    songtool.py list LIBRARY

Missing charts are filled in from the song's other charts (some discs ship
songs with only the normal-difficulty charts).
"""
import argparse, os, re, shutil, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "local"))

CHARTS = ["1e", "1h", "1x", "2e", "2h", "2x", "4", "b", "c"]
INFO_KEYS = ["SONGNAME", "OFFSET", "LENGTH", "PRICE", "1E", "1H", "1X", "2E", "2H", "2X", "4", "B", "C", "RUBY",
             "COMMENT", "GENRE"]
# players (tracks after the tempo track) each chart type needs, and what to derive it from
CHART_PLAYERS = {"1e": 1, "1h": 1, "1x": 1, "c": 1, "2e": 2, "2h": 2, "2x": 2, "b": 2, "4": 4}
CHART_FALLBACK = {"1e": ["1h", "1x"], "1x": ["1h", "1e"], "1h": ["1x", "1e", "c"], "c": ["1h", "1x", "1e"],
                  "2e": ["2h", "2x", "1e", "1h"], "2x": ["2h", "2e", "1x", "1h"], "2h": ["2x", "2e", "1h"],
                  "b": ["2h", "2x", "2e", "1h"], "4": ["2h", "2x", "2e", "1h"]}
MAX_SONGS = 254
RETAIL_SONGS = 32
RETURN_EVERY_DEFAULT = 5
SAVE_FILE_BLOCKS = 31  # 2 * 15 data blocks + 1 header block (see mod/src/mod.h)


# ---- SongInfo.res ------------------------------------------------------------

def parse_songinfo(data):
    """Return a list of entries; each is an ordered list of (key, value) byte pairs."""
    entries = []
    cur = None
    for line in data.replace(b"\r\n", b"\n").split(b"\n"):
        if re.match(rb"#\d+\s*$", line):
            cur = []
            entries.append(cur)
        elif b"=" in line and cur is not None and not line.startswith(b"#"):
            k, v = line.split(b"=", 1)
            cur.append((k.strip().decode("ascii"), v))
    return entries


def entry_get(entry, key, default=b""):
    for k, v in entry:
        if k == key:
            return v
    return default


def write_songinfo(entries, return_every=0):
    out = [b"#SongInfo", b""]
    for i, e in enumerate(entries):
        out.append(b"#%d" % (i + 1))
        for k, v in e:
            out.append(k.encode("ascii") + b"=" + v)
        out.append(b"")
    if return_every:
        # read by the mod (mod/src/songs.c): extra "return" panel after every k songs
        out += [b"#Song wheel", b"RETURN_EVERY=%d" % return_every, b""]
    return b"\r\n".join(out) + b"\r\n"


# ---- charts ----------------------------------------------------------------------

def midi_tracks(data):
    assert data[:4] == b"MThd", "not a MIDI file"
    hlen, = struct.unpack(">I", data[4:8])
    fmt, ntrks, div = struct.unpack(">HHH", data[8:14])
    pos = 8 + hlen
    tracks = []
    while pos + 8 <= len(data) and data[pos:pos + 4] == b"MTrk":
        ln, = struct.unpack(">I", data[pos + 4:pos + 8])
        tracks.append(data[pos:pos + 8 + ln])
        pos += 8 + ln
    return fmt, div, tracks


def derive_chart(src, players):
    """Make a chart for `players` players from another chart of the same song
    by repeating its player tracks (track 0 is the tempo track)."""
    fmt, div, tracks = midi_tracks(src)
    tempo, parts = tracks[0], tracks[1:]
    if not parts:
        raise ValueError("chart has no player track")
    chosen = [parts[i % len(parts)] for i in range(players)]
    return b"MThd" + struct.pack(">IHHH", 6, 1, 1 + players, div) + tempo + b"".join(chosen)


# ---- library ----------------------------------------------------------------------

def read_info(path):
    info = []
    for line in open(path, "rb").read().replace(b"\r\n", b"\n").split(b"\n"):
        if b"=" in line and not line.startswith(b"#"):
            k, v = line.split(b"=", 1)
            info.append((k.strip().decode("ascii"), v))
    return info


SPECIAL = ("_ending", "_tutorial")


def song_dirs(library, special=False):
    return sorted(d for d in os.listdir(library)
                  if os.path.isfile(os.path.join(library, d, "info.txt")) and (special or d not in SPECIAL))


def read_songlist(library, path=None):
    path = path or os.path.join(library, "songlist.txt")
    have = song_dirs(library)
    if not os.path.exists(path):
        return have
    names = []
    for line in open(path, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if line:
            if line not in have:
                sys.exit(f"songlist.txt: no song folder named {line!r}")
            if line in names:
                sys.exit(f"songlist.txt: {line!r} is listed twice")
            names.append(line)
    return names


def title_key(v):
    return re.sub(rb"\s+", b" ", v.strip()).lower()


def cmd_import(a):
    disc = a.disc
    info_path = os.path.join(disc, "files", "Resource", "SongInfo.res")
    if not os.path.exists(info_path):
        sys.exit(f"{info_path} not found (Donkey Konga 2 Japan keeps its song table inside the executable; "
                 "it cannot be imported this way)")
    entries = parse_songinfo(open(info_path, "rb").read())
    os.makedirs(a.library, exist_ok=True)
    existing = {title_key(entry_get(read_info(os.path.join(a.library, d, "info.txt")), "SONGNAME")): d
                for d in song_dirs(a.library, special=True)}
    added, skipped = [], []
    n_regular = len(entries) - 2
    for idx, e in enumerate(entries):
        fname = entry_get(e, "FILENAME").decode("ascii")
        title = entry_get(e, "SONGNAME")
        folder = a.prefix + re.sub(r"[^A-Za-z0-9]", "", fname)
        if idx >= n_regular:
            if not a.base:
                continue
            folder = SPECIAL[idx - n_regular]
        if title_key(title) in existing and existing[title_key(title)] != folder:
            skipped.append((fname, existing[title_key(title)]))
            continue
        dst = os.path.join(a.library, folder)
        os.makedirs(dst, exist_ok=True)
        with open(os.path.join(dst, "info.txt"), "wb") as f:
            for k in INFO_KEYS:
                f.write(k.encode() + b"=" + entry_get(e, k) + b"\r\n")
            if folder in SPECIAL:
                f.write(b"FILENAME=" + fname.encode() + b"\r\n")
        n_charts = 0
        for c in CHARTS:
            src = os.path.join(disc, "files", "Score", f"{fname}_{c}.mid")
            if os.path.exists(src):
                shutil.copyfile(src, os.path.join(dst, f"{c}.mid"))
                n_charts += 1
        audio = os.path.join(disc, "files", "stream", "score", f"{idx + 1:02d}.dsp")
        if not os.path.exists(audio):
            sys.exit(f"missing audio for {fname}: {audio}")
        shutil.copyfile(audio, os.path.join(dst, "audio.dsp"))
        existing[title_key(title)] = folder
        if folder not in SPECIAL:
            added.append((folder, n_charts))
    # keep songlist.txt in step: new songs go at the end
    lst = os.path.join(a.library, "songlist.txt")
    listed = []
    if os.path.exists(lst):
        listed = [l.split("#")[0].strip() for l in open(lst, encoding="utf-8")]
    with open(lst, "a", encoding="utf-8") as f:
        for folder, _ in added:
            if folder not in listed:
                f.write(folder + "\n")
    partial = [f for f, n in added if n < len(CHARTS)]
    print(f"imported {len(added)} songs from {disc} ({len(partial)} with missing charts that will be derived), "
          f"skipped {len(skipped)} already in the library")
    if a.verbose:
        for fname, dup in skipped:
            print(f"  skipped {fname}: same title as {dup}")


def cmd_list(a):
    names = read_songlist(a.library)
    for i, d in enumerate(names):
        info = dict(read_info(os.path.join(a.library, d, "info.txt")))
        charts = [c for c in CHARTS if os.path.exists(os.path.join(a.library, d, c + ".mid"))]
        title = info.get("SONGNAME", b"").decode("shift_jis", errors="replace").strip()
        print(f"{i + 1:3d}  {d:28s} {title:40s} charts: {' '.join(charts)}")
    unlisted = [d for d in song_dirs(a.library) if d not in names]
    if unlisted:
        print(f"not in songlist.txt (will not be built): {', '.join(unlisted)}")


def cmd_build(a):
    base, out = a.base_disc, a.out_disc
    names = read_songlist(a.library, a.songlist)
    if not names:
        sys.exit("no songs in the library")
    if len(names) > MAX_SONGS:
        sys.exit(f"{len(names)} songs: the mod supports at most {MAX_SONGS}")
    for sp in SPECIAL:
        if not os.path.isfile(os.path.join(a.library, sp, "info.txt")):
            sys.exit(f"the library has no {sp} folder: import the base disc with --base first")

    if os.path.abspath(out) == os.path.abspath(base):
        sys.exit("output folder must differ from the base disc folder")
    if os.path.exists(out):
        shutil.rmtree(out)
    # copy the base disc without its charts and song audio
    def ignore(d, items):
        rel = os.path.relpath(d, base).replace("\\", "/")
        if rel == "files/Score":
            return items
        if rel == "files/stream/score":
            return items
        return []
    shutil.copytree(base, out, ignore=ignore)
    score_dir = os.path.join(out, "files", "Score")
    stream_dir = os.path.join(out, "files", "stream", "score")
    os.makedirs(score_dir, exist_ok=True)
    os.makedirs(stream_dir, exist_ok=True)

    entries = []
    derived = 0
    used_names = set()
    for i, d in enumerate(names):
        src = os.path.join(a.library, d)
        info = read_info(os.path.join(src, "info.txt"))
        fname = re.sub(r"[^A-Za-z0-9_]", "", d)[:32]
        if not fname or fname.lower() in used_names:
            sys.exit(f"song folder name {d!r} does not give a unique file name")
        used_names.add(fname.lower())
        have = {c: open(os.path.join(src, c + ".mid"), "rb").read() for c in CHARTS
                if os.path.exists(os.path.join(src, c + ".mid"))}
        if not have:
            sys.exit(f"{d}: no charts")
        for c in CHARTS:
            if c in have:
                data = have[c]
            else:
                source = next((s for s in CHART_FALLBACK[c] if s in have), None)
                if source is None:
                    sys.exit(f"{d}: cannot derive chart {c}")
                data = derive_chart(have[source], CHART_PLAYERS[c])
                derived += 1
            open(os.path.join(score_dir, f"{fname}_{c}.mid"), "wb").write(data)
        audio = os.path.join(src, "audio.dsp")
        if not os.path.exists(audio):
            sys.exit(f"{d}: audio.dsp missing")
        shutil.copyfile(audio, os.path.join(stream_dir, f"{i + 1:02d}.dsp"))
        e = [("SONGNAME", dict(info).get("SONGNAME", fname.encode())), ("FILENAME", fname.encode())]
        for k in INFO_KEYS[1:]:
            e.append((k, dict(info).get(k, b"0" if k not in ("RUBY", "COMMENT") else b"")))
        entries.append(e)

    # ending song and tutorial come after the regular songs, with whatever charts they have
    n = len(names)
    for slot, sp in enumerate(SPECIAL):
        src = os.path.join(a.library, sp)
        info = dict(read_info(os.path.join(src, "info.txt")))
        fname = info.get("FILENAME", sp.strip("_").encode()).decode("ascii")
        for c in CHARTS:
            p = os.path.join(src, c + ".mid")
            if os.path.exists(p):
                shutil.copyfile(p, os.path.join(score_dir, f"{fname}_{c}.mid"))
        shutil.copyfile(os.path.join(src, "audio.dsp"), os.path.join(stream_dir, f"{n + slot + 1:02d}.dsp"))
        e = [("SONGNAME", info.get("SONGNAME", b"")), ("FILENAME", fname.encode())]
        for k in INFO_KEYS[1:]:
            e.append((k, info.get(k, b"")))
        entries.append(e)
    every = a.return_every
    if every is None:
        every = RETURN_EVERY_DEFAULT if n > RETAIL_SONGS else 0
    open(os.path.join(out, "files", "Resource", "SongInfo.res"), "wb").write(write_songinfo(entries, every))

    # memory card messages quote the size of the save file
    res_dir = os.path.join(out, "files", "Resource")
    for f in os.listdir(res_dir):
        if f.startswith("MemCard"):
            p = os.path.join(res_dir, f)
            data = open(p, "rb").read()
            new = re.sub(rb"\b5(\s+)(blocks|Bl\xf6cke|blocs|bloques|blocchi)", b"%d\\1\\2" % SAVE_FILE_BLOCKS, data)
            if new != data:
                open(p, "wb").write(new)

    if a.dol:
        shutil.copyfile(a.dol, os.path.join(out, "sys", "main.dol"))
    print(f"built {out}: {n} songs + ending + tutorial, {derived} charts derived, "
          + (f"return panel every {every} songs" if every else "no extra return panels"))
    if a.iso:
        import build_iso
        build_iso.build(out, a.iso)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("import")
    p.add_argument("disc"); p.add_argument("library")
    p.add_argument("--prefix", required=True)
    p.add_argument("--base", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(fn=cmd_import)
    p = sub.add_parser("build")
    p.add_argument("base_disc"); p.add_argument("library"); p.add_argument("out_disc")
    p.add_argument("--dol"); p.add_argument("--iso")
    p.add_argument("--songlist", help="use this list instead of LIBRARY/songlist.txt")
    p.add_argument("--return-every", type=int, metavar="K",
                   help="put a return panel on the song wheel after every K songs (0 = none; "
                        f"default {RETURN_EVERY_DEFAULT} when the disc has more than {RETAIL_SONGS} songs)")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("list")
    p.add_argument("library")
    p.set_defaults(fn=cmd_list)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
