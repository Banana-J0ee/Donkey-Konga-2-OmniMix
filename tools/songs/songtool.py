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
        Copy the songs of an extracted disc into the library. Three kinds of
        disc are understood:
          Donkey Konga 2 (USA, Europe) and 3: files/Resource/SongInfo.res,
            files/Score, files/stream/score. The last two entries of the song
            table are the ending song and the tutorial, not regular songs, and
            are left out; with --base they are stored as _ending and
            _tutorial, which every build needs.
          Donkey Konga 2 (Japan): the same files, but the song table is read
            from the executable, sys/main.dol (see dk2jp.py).
          Donkey Konga 1 (any region): its charts are converted to the
            Donkey Konga 2 format and its titles are read from the executable
            (see dk1.py).
        Songs whose title is already in the library are skipped. Afterwards
        songlist.txt is checked for duplicates (see dedupe).
        A Donkey Konga 3 disc also gives eight stages (the 3D backgrounds):
        they are converted into LIBRARY/_stages (see dk3stage.py), animated
        as in Donkey Konga 3; --static-stages makes unmoving ones instead.

    songtool.py stages DK3_DISC LIBRARY [--static] [--only spring,summer,autumn,winter]
        Only convert the stages of a Donkey Konga 3 disc into LIBRARY/_stages.
        Animated stages need the disc's sys/main.dol (its animation code is
        run to read the props' animations) and take a minute or two; --static
        bakes each stage into one unmoving model.

    songtool.py badges DISC LIBRARY --prefix NAME [--base BASE_DISC]
        Copy the badges (player icons) of a disc into LIBRARY/_badges as PNG
        files - only the ones that neither the base disc nor the library has
        yet. Works on any Donkey Konga 2 or 3 disc, the Japanese Donkey
        Konga 2 included. Your own badges: put a PNG of any size into
        LIBRARY/_badges (it is scaled to 48x48); badgelist.txt there keeps
        the order (see badges.py).

    songtool.py badgesheet DISC OUT.png
        Draw every badge of a (built) disc in order, to see what it offers.

    songtool.py dedupe LIBRARY [--prefer us_,dk1us_,...]
        Find songs that are the same recording under different names (the
        audio is compared, not the titles) and keep one of each in
        songlist.txt; the others stay in the library, commented out in the
        list. Which copy is kept follows --prefer (folder name prefixes, best
        first); folders with other prefixes, such as your own songs, win.
        To keep a song the check would drop, write "# keep" after its name.

    songtool.py build BASE_DISC LIBRARY OUT_DISC [--dol main.dol] [--iso out.iso] [--songlist FILE]
                      [--return-every K]
        Make an extracted-disc folder from the base disc with every song in
        songlist.txt (or FILE), and optionally an ISO. An existing OUT_DISC is
        updated in place (--clean starts over). --return-every K puts
        an extra return panel on the song wheel after every K songs (default 5
        on discs with more than 32 songs, 0 = none). The stages in
        LIBRARY/_stages are added to the disc unless --no-stages is given,
        the badges in LIBRARY/_badges unless --no-badges is given.

    songtool.py list LIBRARY

Missing charts are filled in from the song's other charts (some discs ship
songs with only the normal-difficulty charts).
"""
import argparse, os, re, shutil, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "local"))
sys.path.insert(0, HERE)

CHARTS = ["1e", "1h", "1x", "2e", "2h", "2x", "4", "b", "c"]
INFO_KEYS = ["SONGNAME", "OFFSET", "LENGTH", "PRICE", "1E", "1H", "1X", "2E", "2H", "2X", "4", "B", "C", "RUBY",
             "COMMENT", "GENRE"]
# players (tracks after the tempo track) each chart type needs, and what to derive it from
CHART_PLAYERS = {"1e": 1, "1h": 1, "1x": 1, "c": 1, "2e": 2, "2h": 2, "2x": 2, "b": 2, "4": 4}
CHART_FALLBACK = {"1e": ["1h", "1x"], "1x": ["1h", "1e"], "1h": ["1x", "1e", "c"], "c": ["1h", "1x", "1e"],
                  "2e": ["2h", "2x", "1e", "1h"], "2x": ["2h", "2e", "1x", "1h"], "2h": ["2x", "2e", "1h"],
                  "b": ["2h", "2x", "2e", "1h"], "4": ["2h", "2x", "2e", "1h"]}
# Which copy of a duplicated song to keep, best first: English-titled discs
# before Japanese ones, the base game before the others.
PREFER = ["us_", "dk1us_", "eu_", "dk1eu_", "dk3_", "dk1jp_", "jp_"]
# Loudness-curve correlation above which two songs count as the same recording.
# Across the seven Donkey Konga discs, re-releases of one recording score 0.99
# or more, a re-cut of the same piece 0.91, and unrelated songs at most 0.88.
SAME_RECORDING = 0.90
MAX_SONGS = 254
RETAIL_SONGS = 32
RETURN_EVERY_DEFAULT = 5
SAVE_FILE_BLOCKS = 31  # 2 * 15 data blocks + 1 header block (see mod/src/mod.h)
STAGE_DIR = "_stages"  # LIBRARY/_stages/<NAME>/: extra stages, in the game's own stage format
STAGE_FILES = ["model_00.nud", "model_00.nut", "camera.gyc", "setting.txt"]
RETAIL_STAGES = 12     # the game's own stages are numbers 0..11; the extra ones follow (mod/src/stages.c)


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


def write_songinfo(entries, return_every=0, badge_extra=0):
    out = [b"#SongInfo", b""]
    for i, e in enumerate(entries):
        out.append(b"#%d" % (i + 1))
        for k, v in e:
            out.append(k.encode("ascii") + b"=" + v)
        out.append(b"")
    if return_every:
        # read by the mod (mod/src/songs.c): extra "return" panel after every k songs
        out += [b"#Song wheel", b"RETURN_EVERY=%d" % return_every, b""]
    if badge_extra:
        # read by the mod (mod/src/badges.c): the badge texture pack has this many badges after the game's own
        out += [b"#Badges", b"BADGE_EXTRA=%d" % badge_extra, b""]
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


# ---- audio fingerprints -------------------------------------------------------------
#
# Every ADPCM frame starts with a byte whose low nibble is the frame's scale,
# i.e. its loudness on a log scale. Averaged over quarter seconds that gives a
# loudness curve of the whole song without decoding it, and the curve is the
# same whatever the sample rate the disc used.

FP_HZ = 4


def fingerprint(path, skip_seconds=0.0):
    """skip_seconds: silence the DK1 import put in front of the audio (AUDIOLEAD in info.txt)."""
    d = open(path, "rb").read()
    samples, _, rate = struct.unpack(">III", d[0x20:0x2c])
    block = struct.unpack(">H", d[6:8])[0] or 0x800
    data = d[0xe0:]
    scales = bytearray()
    for off in range(0, len(data), block * 2):
        scales += data[off:off + block:8]
    scales = scales[round(skip_seconds * rate / 14):samples // 14 + 1]
    per_bin = rate / 14 / FP_HZ
    out, i = [], 0.0
    while int(i + per_bin) <= len(scales):
        seg = scales[int(i):int(i + per_bin)]
        out.append(round(10 * sum(b & 15 for b in seg) / len(seg)))
        i += per_bin
    return out


def song_fingerprint(folder):
    """Fingerprint of a library song, cached in fingerprint.txt."""
    cache = os.path.join(folder, "fingerprint.txt")
    audio = os.path.join(folder, "audio.dsp")
    if os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(audio):
        return [int(x) for x in open(cache).read().split()]
    info = dict(read_info(os.path.join(folder, "info.txt"))) if os.path.exists(os.path.join(folder, "info.txt")) else {}
    fp = fingerprint(audio, float(info.get("AUDIOLEAD", b"0") or 0))
    try:
        open(cache, "w").write(" ".join(map(str, fp)) + "\n")
    except OSError:
        pass
    return fp


def _corr(a, b):
    n = min(len(a), len(b))
    if n < 8:
        return 0.0
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if not va or not vb:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (va * vb) ** 0.5


def similarity(a, b, max_lag=3 * FP_HZ):
    """1.0 for the same recording, allowing a few seconds' difference in where it starts."""
    if abs(len(a) - len(b)) > max_lag:
        return 0.0
    return max(max(_corr(a[lag:], b), _corr(a, b[lag:])) for lag in range(max_lag + 1))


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


def existing_titles(library):
    return {title_key(entry_get(read_info(os.path.join(library, d, "info.txt")), "SONGNAME")): d
            for d in song_dirs(library, special=True)}


def finish_import(a, added, skipped, what):
    # keep songlist.txt in step: new songs go at the end
    lst = os.path.join(a.library, "songlist.txt")
    listed = []
    if os.path.exists(lst):
        for l in open(lst, encoding="utf-8"):
            name = l[len(DUP_MARK):].split()[:1] if l.startswith(DUP_MARK) else [l.split("#")[0].strip()]
            listed += [n for n in name if n]
        if not open(lst, encoding="utf-8").read().endswith("\n"):
            open(lst, "a", encoding="utf-8").write("\n")
    with open(lst, "a", encoding="utf-8") as f:
        for folder, _ in added:
            if folder not in listed:
                f.write(folder + "\n")
    partial = [f for f, n in added if n < len(CHARTS)]
    print(f"imported {len(added)} songs from {a.disc} ({what}; {len(partial)} with missing charts that will be "
          f"derived), skipped {len(skipped)} already in the library")
    if a.verbose:
        for fname, dup in skipped:
            print(f"  skipped {fname}: same title as {dup}")
    dedupe(a.library, PREFER, quiet=not a.verbose)


def import_stages(disc, library, static=False, only=None):
    """Donkey Konga 3: convert its stages into LIBRARY/_stages."""
    import dk3stage
    if not os.path.isdir(os.path.join(disc, "files", "haikei")):
        return []
    seasons = [s.strip().lower() for s in only.split(",")] if only else None
    for s in seasons or ():
        if s not in dk3stage.SEASONS:
            sys.exit(f"--only: {s} is not one of {', '.join(dk3stage.SEASONS)}")
    print(f"converting the stages of {disc}")
    return dk3stage.convert(disc, os.path.join(library, STAGE_DIR), static=static, seasons=seasons)


def library_stages(library):
    """Extra stages that can go on a disc: [(folder name, menu name)], in the order the game lists
    them. A theme is two stages, and only complete themes are used."""
    import dk3stage
    root = os.path.join(library, STAGE_DIR)
    out = []
    for i in range(0, len(dk3stage.ORDER), 2):
        pair = dk3stage.ORDER[i:i + 2]
        if all(os.path.isfile(os.path.join(root, n, f)) for n in pair for f in STAGE_FILES):
            for n in pair:
                title = n.title()
                info = os.path.join(root, n, "stage.txt")
                if os.path.isfile(info):
                    title = dict(read_info(info)).get("NAME", title.encode()).decode("ascii", "replace").strip()
                out.append((n, title))
    return out


def cmd_stages(a):
    os.makedirs(a.library, exist_ok=True)
    if not import_stages(a.disc, a.library, a.static, a.only):
        sys.exit(f"{a.disc}: no Donkey Konga 3 stages (files/haikei/*.pac) found")


def cmd_badges(a):
    import badges
    os.makedirs(a.library, exist_ok=True)
    print(f"reading the badges of {a.disc}")
    try:
        badges.import_badges(a.disc, a.library, a.prefix, a.base)
        names = badges.read_list(a.library)
    except ValueError as ex:
        sys.exit(str(ex))
    print(f"  {len(names)} extra badges in the library ({os.path.join(a.library, badges.BADGE_DIR)})")


def cmd_badgesheet(a):
    import badges
    packs = badges.disc_packs(a.disc)
    if not packs:
        sys.exit(f"{a.disc} has no files/Select/badge_tex.nut")
    rel, path = packs[-1]           # a language folder's pack is the one the game shows
    n = badges.sheet(path, a.out)
    print(f"{a.out}: the {n} textures of {rel} (0 is the unknown badge, 31 COM, {max(0, n - 32)} extra from 32)")


def cmd_import(a):
    disc = a.disc
    os.makedirs(a.library, exist_ok=True)
    info_path = os.path.join(disc, "files", "Resource", "SongInfo.res")
    if os.path.exists(info_path):
        import_dk2(a, parse_songinfo(open(info_path, "rb").read()), "Donkey Konga 2/3 format")
        if not a.no_stages:
            import_stages(disc, a.library, a.static_stages)
        return
    if os.path.isdir(os.path.join(disc, "files", "Game", "Sheet", "Solo")):
        return import_dk1(a)
    if os.path.isdir(os.path.join(disc, "files", "Score")) and os.path.exists(os.path.join(disc, "sys", "main.dol")):
        # Donkey Konga 2 (Japan): the same charts and streams, the song table compiled into the executable
        import dk2jp
        if a.base:
            sys.exit(f"{disc}: the Japanese Donkey Konga 2 cannot be the base disc (the mod is for the USA executable)")
        try:
            entries, travel = dk2jp.song_table(disc)
        except ValueError as err:
            sys.exit(f"{disc}: {err}")
        # this disc keeps the note speed of each chart in the executable too; the others have it in the chart
        return import_dk2(a, entries, "Donkey Konga 2 Japan, song table and note speeds read from main.dol",
                          convert=lambda i, chart, data: dk2jp.with_speed(
                              data, dk2jp.speed_percent(travel[i][CHARTS.index(chart)])))
    sys.exit(f"{disc}: not a Donkey Konga 2/3 disc (files/Resource/SongInfo.res, or files/Score with sys/main.dol) "
             "and not a Donkey Konga 1 disc (files/Game/Sheet).")


# difficulty stars from notes per second, fitted to the songs of Donkey Konga 2 and 3
STAR_FIT = {"1e": (3.60, -1.10), "1h": (2.87, -2.08), "1x": (2.74, -3.30), "2e": (5.86, -2.05), "2h": (3.05, -0.48),
            "2x": (3.96, -3.89), "4": (3.35, 0.22), "b": (4.38, -1.39), "c": (2.54, -1.01)}
GAME_MUSIC = ("mario", "zelda", "kirby", "donkey", "dk rap", "pok", "smash", "rainbow cruise")
CLASSICAL = ("hungarian dance", "turkish march")


def ascii_title(title):
    """Western titles as plain ASCII (the game's font reads bytes above 0x7F as Japanese)."""
    try:
        text = title.decode("ascii")
    except UnicodeDecodeError:
        import unicodedata
        text = unicodedata.normalize("NFKD", title.decode("latin1")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip().encode()


def import_dk1(a):
    import dk1
    disc = a.disc
    rows = dk1.song_table(disc)
    japanese = any(any(b >= 0x80 for b in r[0]) and _is_sjis(r[0]) for r in rows) and \
        sum(1 for r in rows if any(b >= 0x80 for b in r[0])) > len(rows) // 2
    existing = existing_titles(a.library)
    added, skipped = [], []
    for row in rows:
        title = row[0]
        if japanese:
            title = title.replace("\u25bd".encode("shift_jis"), b"").strip()   # a stand-in for a heart symbol
        else:
            title = ascii_title(title)
        folder = a.prefix + re.sub(r"[^A-Za-z0-9]", "", row[2])
        if title_key(title) in existing and existing[title_key(title)] != folder:
            skipped.append((row[2], existing[title_key(title)]))
            continue
        audio = dk1.find_file(os.path.join(disc, "files", os.path.dirname(row[1])), os.path.basename(row[1]))
        if audio is None:
            sys.exit(f"missing audio for {row[2]}: {row[1]}")
        samples, rate = dk1.stream_info(audio)
        charts, counts, facts = dk1.convert_song(disc, row[:1] + row[1:], rate)
        if facts["skipped"] and a.verbose:
            print(f"  {row[2]}: {facts['skipped']} notes of unsupported types left out")
        dst = os.path.join(a.library, folder)
        os.makedirs(dst, exist_ok=True)
        for c, data in charts.items():
            open(os.path.join(dst, c + ".mid"), "wb").write(data)
        lead = dk1.pad_stream(audio, os.path.join(dst, "audio.dsp"), facts["lead"])
        assert abs(lead - facts["lead"]) < 1e-6, (lead, facts["lead"])
        low = title.lower()
        genre = 0 if any(k.encode() in low for k in GAME_MUSIC) else 4 if any(k.encode() in low for k in CLASSICAL) else 1
        stars = {}
        for c in CHARTS:
            k, m = STAR_FIT[c]
            nps = counts.get(c, counts.get("1h", 0)) / max(facts["seconds"], 1.0)
            stars[c] = min(max(round(k * nps + m), 1), 8)
        info = [("SONGNAME", title), ("OFFSET", b"%.2f" % (lead + min(facts["start"], 3.0))), ("LENGTH", b"180"),
                ("PRICE", b"%d" % (500 + 150 * stars["1x"]))]
        info += [(c.upper(), b"%d" % stars[c]) for c in CHARTS]
        info += [("RUBY", b""), ("COMMENT", b""), ("GENRE", b"%d" % genre)]
        if lead:
            info.append(("AUDIOLEAD", b"%.6f" % lead))      # silence added in front of the audio, in seconds
        with open(os.path.join(dst, "info.txt"), "wb") as f:
            for k, v in info:
                f.write(k.encode() + b"=" + v + b"\r\n")
        if os.path.exists(os.path.join(dst, "fingerprint.txt")):
            os.remove(os.path.join(dst, "fingerprint.txt"))
        song_fingerprint(dst)
        existing[title_key(title)] = folder
        added.append((folder, len(charts)))
    finish_import(a, added, skipped, "Donkey Konga 1 charts converted")


def _is_sjis(b):
    try:
        b.decode("shift_jis")
        return True
    except UnicodeDecodeError:
        return False


def import_dk2(a, entries, what, convert=None):
    """entries: the disc's song table as SongInfo.res entries. Entry i has its charts in
    files/Score/<FILENAME>_<chart>.mid and its audio in files/stream/score/<i + 1>.dsp; the last
    two are the ending song and the tutorial. convert(i, chart, data), if given, is what goes
    into the library in place of entry i's chart file."""
    disc = a.disc
    existing = existing_titles(a.library)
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
                data = open(src, "rb").read()
                open(os.path.join(dst, f"{c}.mid"), "wb").write(convert(idx, c, data) if convert else data)
                n_charts += 1
        audio = os.path.join(disc, "files", "stream", "score", f"{idx + 1:02d}.dsp")
        if not os.path.exists(audio):
            sys.exit(f"missing audio for {fname}: {audio}")
        shutil.copyfile(audio, os.path.join(dst, "audio.dsp"))
        song_fingerprint(dst)
        existing[title_key(title)] = folder
        if folder not in SPECIAL:
            added.append((folder, n_charts))
    finish_import(a, added, skipped, what)


# ---- duplicates -----------------------------------------------------------------------

DUP_MARK = "#duplicate "


def dedupe(library, prefer, quiet=False):
    """Keep one song of each recording in songlist.txt; comment the others out."""
    lst = os.path.join(library, "songlist.txt")
    if not os.path.exists(lst):
        return 0
    have = set(song_dirs(library))
    lines = open(lst, encoding="utf-8").read().split("\n")
    entries = []        # (line index, folder), duplicates marked earlier included so the choice can change
    pinned = set()      # "name  # keep": never dropped, whatever it resembles
    for i, line in enumerate(lines):
        name = line[len(DUP_MARK):].split()[0] if line.startswith(DUP_MARK) else line.split("#")[0].strip()
        if name in have:
            entries.append((i, name))
            if not line.startswith(DUP_MARK) and re.search(r"#\s*keep\b", line):
                pinned.add(name)

    def rank(name):
        for k, pre in enumerate(prefer):
            if name.startswith(pre):
                return k
        return -1       # anything else (your own songs) beats the game discs

    fps = {name: song_fingerprint(os.path.join(library, name)) for _, name in entries}
    order = sorted(range(len(entries)), key=lambda k: (rank(entries[k][1]), k))
    kept, dropped = [], {}
    for k in order:
        name = entries[k][1]
        match = None if name in pinned else next(
            ((other, sim) for other in kept if other not in pinned
             for sim in [similarity(fps[name], fps[other])] if sim >= SAME_RECORDING), None)
        if match:
            dropped[name] = match
        else:
            kept.append(name)
    changed = 0
    for i, name in entries:
        if name in dropped:
            other, sim = dropped[name]
            new = f"{DUP_MARK}{name}   same recording as {other} (match {sim:.3f})"
        else:
            new = lines[i] if name in pinned else name
        if lines[i] != new:
            changed += 1
            lines[i] = new
    if changed:
        open(lst, "w", encoding="utf-8").write("\n".join(lines).rstrip("\n") + "\n")
    if not quiet or changed:
        print(f"songlist.txt: {len(kept)} songs, {len(dropped)} duplicates left out"
              + (f" ({changed} lines changed)" if changed else ""))
    if not quiet:
        for name, (other, sim) in sorted(dropped.items()):
            print(f"  {name}: same recording as {other} ({sim:.3f})")
    return len(dropped)


def cmd_dedupe(a):
    dedupe(a.library, [p for p in a.prefer.split(",") if p], quiet=False)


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
    for n, title in library_stages(a.library):
        print(f"stage {n:8s} {title}")
    import badges
    for i, n in enumerate(badges.read_list(a.library)):
        print(f"badge {badges.FIRST_EXTRA + i:3d}  {n}")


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
    if a.clean and os.path.exists(out):
        shutil.rmtree(out)

    # An existing output folder is brought up to date rather than rebuilt:
    # files that are already right are left alone, so an interrupted build can
    # simply be run again.
    def put_file(src, dst):
        if not (os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src)
                and os.path.getmtime(dst) >= os.path.getmtime(src)):
            shutil.copyfile(src, dst)

    def put_bytes(data, dst):
        if not (os.path.exists(dst) and os.path.getsize(dst) == len(data) and open(dst, "rb").read() == data):
            open(dst, "wb").write(data)

    # the base disc without its charts and song audio
    for d, dirs, files in os.walk(base):
        rel = os.path.relpath(d, base)
        if rel.replace("\\", "/") in ("files/Score", "files/stream/score"):
            continue
        os.makedirs(os.path.join(out, rel), exist_ok=True)
        for f in files:
            if rel.replace("\\", "/") == "sys" and f == "main.dol" and a.dol:
                continue
            put_file(os.path.join(d, f), os.path.join(out, rel, f))
    score_dir = os.path.join(out, "files", "Score")
    stream_dir = os.path.join(out, "files", "stream", "score")
    os.makedirs(score_dir, exist_ok=True)
    os.makedirs(stream_dir, exist_ok=True)
    wanted_scores, wanted_streams = set(), set()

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
            put_bytes(data, os.path.join(score_dir, f"{fname}_{c}.mid"))
            wanted_scores.add(f"{fname}_{c}.mid".lower())
        audio = os.path.join(src, "audio.dsp")
        if not os.path.exists(audio):
            sys.exit(f"{d}: audio.dsp missing")
        put_file(audio, os.path.join(stream_dir, f"{i + 1:02d}.dsp"))
        wanted_streams.add(f"{i + 1:02d}.dsp")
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
                put_file(p, os.path.join(score_dir, f"{fname}_{c}.mid"))
                wanted_scores.add(f"{fname}_{c}.mid".lower())
        put_file(os.path.join(src, "audio.dsp"), os.path.join(stream_dir, f"{n + slot + 1:02d}.dsp"))
        wanted_streams.add(f"{n + slot + 1:02d}.dsp")
        e = [("SONGNAME", info.get("SONGNAME", b"")), ("FILENAME", fname.encode())]
        for k in INFO_KEYS[1:]:
            e.append((k, info.get(k, b"")))
        entries.append(e)
    # files of songs that are no longer on the list
    stale = [os.path.join(score_dir, f) for f in os.listdir(score_dir) if f.lower() not in wanted_scores]
    stale += [os.path.join(stream_dir, f) for f in os.listdir(stream_dir) if f not in wanted_streams]
    left = 0
    for p in stale:
        try:
            os.remove(p)
        except OSError:
            left += 1
    if left:
        sys.exit(f"{left} files from an earlier build could not be removed from {out}; build into a new folder")
    every = a.return_every
    if every is None:
        every = RETURN_EVERY_DEFAULT if n > RETAIL_SONGS else 0
    # badges: the base disc's packs, with the library's badges after the game's own
    import badges
    try:
        extra_badges = badges.build_packs(base, out, None if a.no_badges else a.library)
    except ValueError as ex:
        sys.exit(f"badges: {ex}")
    put_bytes(write_songinfo(entries, every, extra_badges), os.path.join(out, "files", "Resource", "SongInfo.res"))

    # memory card messages quote the size of the save file
    res_dir = os.path.join(out, "files", "Resource")
    for f in os.listdir(res_dir):
        if f.startswith("MemCard"):
            p = os.path.join(res_dir, f)
            data = open(p, "rb").read()
            new = re.sub(rb"\b5(\s+)(blocks|Bl\xf6cke|blocs|bloques|blocchi)", b"%d\\1\\2" % SAVE_FILE_BLOCKS, data)
            if new != data:
                open(p, "wb").write(new)

    # extra stages. The executable knows their folder names and uses the ones it finds on the disc;
    # the Freestyle menu takes the name of stage i from the i-th BGNAME line of Adlib.res.
    import dk3stage
    stages = [] if a.no_stages else library_stages(a.library)
    haikei = os.path.join(out, "files", "HAIKEI")
    for name, _ in stages:
        os.makedirs(os.path.join(haikei, name), exist_ok=True)
        for f in STAGE_FILES:
            put_file(os.path.join(a.library, STAGE_DIR, name, f), os.path.join(haikei, name, f))
    for name in dk3stage.ORDER:      # left over from an earlier build
        if name not in dict(stages) and os.path.isdir(os.path.join(haikei, name)):
            shutil.rmtree(os.path.join(haikei, name), ignore_errors=True)
            if os.path.isdir(os.path.join(haikei, name)):
                sys.exit(f"{os.path.join(haikei, name)} could not be removed; build into a new folder")
    titles = dict(stages)
    for f in os.listdir(res_dir):
        if re.fullmatch(r"Adlib(_\w+)?\.res", f):
            # from the base disc again: an updated output folder may already carry added lines
            lines = open(os.path.join(base, "files", "Resource", f), "rb").read().split(b"\r\n")
            last = max((i for i, l in enumerate(lines) if l.startswith(b"BGNAME%d=" % (RETAIL_STAGES - 1))), default=None)
            if stages and last is not None:
                lines[last + 1:last + 1] = [b"BGNAME%d=%s" % (RETAIL_STAGES + i, titles.get(name, name).encode("ascii"))
                                            for i, name in enumerate(dk3stage.ORDER)]
            put_bytes(b"\r\n".join(lines), os.path.join(res_dir, f))

    if a.dol:
        put_bytes(open(a.dol, "rb").read(), os.path.join(out, "sys", "main.dol"))
    print(f"built {out}: {n} songs + ending + tutorial, {derived} charts derived, "
          + (f"return panel every {every} songs" if every else "no extra return panels")
          + (f", {len(stages)} extra stages" if stages else "")
          + (f", {extra_badges} extra badges" if extra_badges else ""))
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
    p.add_argument("--no-stages", action="store_true", help="Donkey Konga 3: do not convert the stages")
    p.add_argument("--static-stages", action="store_true", help="Donkey Konga 3: convert the stages without their animation")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(fn=cmd_import)
    p = sub.add_parser("stages")
    p.add_argument("disc"); p.add_argument("library")
    p.add_argument("--static", action="store_true", help="unmoving stages: every model baked into one")
    p.add_argument("--only", help="seasons to convert, comma separated (default: all four)")
    p.set_defaults(fn=cmd_stages)
    p = sub.add_parser("build")
    p.add_argument("base_disc"); p.add_argument("library"); p.add_argument("out_disc")
    p.add_argument("--dol"); p.add_argument("--iso")
    p.add_argument("--songlist", help="use this list instead of LIBRARY/songlist.txt")
    p.add_argument("--clean", action="store_true", help="delete OUT_DISC first instead of updating it")
    p.add_argument("--return-every", type=int, metavar="K",
                   help="put a return panel on the song wheel after every K songs (0 = none; "
                        f"default {RETURN_EVERY_DEFAULT} when the disc has more than {RETAIL_SONGS} songs)")
    p.add_argument("--no-stages", action="store_true", help="leave out the stages in LIBRARY/_stages")
    p.add_argument("--no-badges", action="store_true", help="leave out the badges in LIBRARY/_badges")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("badges")
    p.add_argument("disc"); p.add_argument("library")
    p.add_argument("--prefix", required=True, help="start of the PNG file names, e.g. jp")
    p.add_argument("--base", help="extracted base disc: its badges are not copied again")
    p.set_defaults(fn=cmd_badges)
    p = sub.add_parser("badgesheet")
    p.add_argument("disc"); p.add_argument("out")
    p.set_defaults(fn=cmd_badgesheet)
    p = sub.add_parser("list")
    p.add_argument("library")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("dedupe")
    p.add_argument("library")
    p.add_argument("--prefer", default=",".join(PREFER),
                   help="folder name prefixes, best first (default: %(default)s)")
    p.set_defaults(fn=cmd_dedupe)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
