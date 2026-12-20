"""Donkey Konga 2 (Japan) support for songtool: the song table.

The Japanese Donkey Konga 2 is the same engine as the American and European
ones (same chart files in files/Score, same numbered streams in
files/stream/score), but it has no Resource/SongInfo.res: what that file holds
on the other discs is compiled into the executable, in these tables:

    chart names   pointers to "01ainota", "02sakura", ... "33hotaru",
                  "tutorial"; a song's number is its place here, and its
                  audio is stream/score/<number + 1>.dsp
    song wheel    records of six words, in the order of the wheel:
                      genre, song number, title, ruby, comment, (unused text)
                  the texts are Shift-JIS; ruby is the reading shown above
                  the title, spaced out to sit over the right characters.
                  Two records in the middle are not songs (one is the
                  "surprise me" panel); their number is 0x100 or more.
    stars         nine words per song, by song number: the difficulty of
                  1E 1H 1X 2E 2H 2X 4 B C, as in SongInfo.res
                  followed by a row of zeros (the ending song), then
    prices        one word per song, by song number
    offsets       one float per song, by song number, directly in front of
                  the song wheel records: SongInfo.res's OFFSET
    note travel   nine floats per song, by song number (the ending song and
                  the tutorial included), for the same nine charts: how much
                  longer than at the song's own tempo the notes of that chart
                  take to cross the screen. 1.6 for an easy chart means its
                  notes travel at 100 / 1.6 = 62% speed.

That last table is the one thing that is in the chart files on the other
discs: their charts' header block is version 5 and ends with the note speed
in percent, where the Japanese charts' is version 4 and stops one byte
earlier (docs/chart_formats.md). Both games end up with the same number: the
American one computes 100 / percent after reading a chart, the Japanese one
looks it up in this table at the same point. with_speed() writes the speed
into the chart instead, which is all the conversion these charts need. A
whole percent is as fine as the header gets, so the travel time comes out
within 1% of the table's (1.6 becomes 62%, which is 1.613).

The ending song (Hotaru no Hikari, which only has two charts) and the
tutorial follow the regular songs in the chart name table, as they follow
them in the other discs' SongInfo.res; they have no song wheel record.

Nothing here depends on addresses: the tables are found by their shape, and
every one is checked against the others and against the files on the disc.
"""
import os, re, struct

CHARTS = ["1E", "1H", "1X", "2E", "2H", "2X", "4", "B", "C"]
MAX_STARS = 10
RECORD_WORDS = 6
NOT_A_SONG = 0x100       # song wheel records with a number from here on are other panels


class Dol:
    def __init__(self, path):
        self.d = d = open(path, "rb").read()
        offs = struct.unpack(">18I", d[0:0x48])
        addrs = struct.unpack(">18I", d[0x48:0x90])
        sizes = struct.unpack(">18I", d[0x90:0xd8])
        self.secs = [(o, a, s) for o, a, s in zip(offs, addrs, sizes) if s]
        self.data = self.secs[1 if len(self.secs) > 1 else 0:]

    def off(self, a):
        for o, ad, s in self.secs:
            if ad <= a < ad + s:
                return o + a - ad
        return None

    def word(self, a):
        o = self.off(a)
        return None if o is None else struct.unpack(">I", self.d[o:o + 4])[0]

    def words(self, a, n):
        o = self.off(a)
        if o is None or self.off(a + 4 * n - 1) is None:
            return None
        return struct.unpack(">%dI" % n, self.d[o:o + 4 * n])

    def cstr(self, a):
        o = self.off(a)
        if o is None:
            return None
        e = self.d.find(b"\0", o)
        return self.d[o:e] if 0 <= e - o < 200 else None

    def text(self, a):
        """A Shift-JIS string at a (b"" for a null pointer), or None if a does not point at text."""
        if a == 0:
            return b""
        s = self.cstr(a)
        if s is None or any(c < 0x20 for c in s):
            return None
        try:
            s.decode("shift_jis")
        except UnicodeDecodeError:
            return None
        return s


def _sections(dol):
    """(address, words) of every section that is not code."""
    for o, ad, s in dol.secs:
        if dol.d[o:o + 4] in (b"\x94\x21\xff\xf0", b"\x7c\x08\x02\xa6") or ad < 0x80005800 and s > 0x1000:
            continue
        yield ad, struct.unpack(">%dI" % (s // 4), dol.d[o:o + s // 4 * 4])


def chart_names(dol, score_dir):
    """The chart name table: [name] by song number, the tutorial last."""
    have = {f[:-len("_1h.mid")].lower() for f in os.listdir(score_dir) if f.lower().endswith("_1h.mid")}
    best = []
    for ad, words in _sections(dol):
        i = 0
        while i < len(words):
            run, j = [], i
            while j < len(words):
                s = dol.cstr(words[j])
                if not s or not re.fullmatch(rb"[A-Za-z0-9]+", s) or s.decode().lower() not in have:
                    break
                run.append(s.decode())
                j += 1
            if len(run) > len(best):
                best = run
            i = max(j, i + 1)
    if len(best) < 3:
        raise ValueError("no chart name table found in main.dol")
    return best


def wheel_records(dol, n_names):
    """The song wheel records: (address, [(genre, number, title, ruby, comment)]), songs only."""
    best, where = [], 0
    for ad, words in _sections(dol):
        i = 0
        while i + RECORD_WORDS <= len(words):
            rows, j, seen, last = [], i, set(), i
            while j + RECORD_WORDS <= len(words):
                genre, number, title, ruby, comment, extra = words[j:j + RECORD_WORDS]
                texts = [dol.text(p) for p in (title, ruby, comment, extra)]
                if genre > 64 or None in texts or number in seen:
                    break
                j += RECORD_WORDS
                if NOT_A_SONG <= number <= 0xffff:
                    continue                      # a panel that is not a song
                if number >= n_names or not texts[0]:
                    j -= RECORD_WORDS
                    break
                seen.add(number)
                rows.append((genre, number, texts[0], texts[1], texts[2] + texts[3]))
                last = j
            if len(rows) > len(best):
                best, where = rows, ad + 4 * i
            i = last if len(rows) > 3 else i + 1
    if len(best) < 3:
        raise ValueError("no song wheel table found in main.dol")
    return where, best


def stars_and_prices(dol, n):
    """([nine stars] by song number, [price] by song number)."""
    need = 9 * n + 9 + n
    for ad, words in _sections(dol):
        for i in range(0, len(words) - need + 1):
            if words[i + 9 * n] or not 1 <= words[i] <= MAX_STARS:
                continue
            block = words[i:i + need]
            if any(block[9 * n:9 * n + 9]):
                continue
            if not all(1 <= w <= MAX_STARS for w in block[:9 * n]):
                continue
            if not all(1 <= w <= 99999 for w in block[9 * n + 9:]):
                continue
            # the row in front must not be one more row of stars (then this is not the start)
            if i >= 9 and all(1 <= w <= MAX_STARS for w in words[i - 9:i]):
                continue
            return [list(block[9 * k:9 * k + 9]) for k in range(n)], list(block[9 * n + 9:])
    raise ValueError("no star and price tables found in main.dol")


def offsets(dol, records_at, n):
    """SongInfo's OFFSET by song number: the n floats in front of the song wheel records."""
    o = dol.off(records_at - 4 * n)
    if o is None:
        raise ValueError("no offset table in front of the song wheel table")
    vals = struct.unpack(">%df" % n, dol.d[o:o + 4 * n])
    if not all(0.0 <= v < 30.0 for v in vals) or not any(vals):
        raise ValueError("the table in front of the song wheel table is not the offsets")
    return list(vals)


def note_travel(dol, rows):
    """[nine travel factors] by song number: the only run of exactly 9 * rows floats that are
    all multiples of 0.05 between 0.3 and 3."""
    def speed(w):
        v = struct.unpack(">f", struct.pack(">I", w))[0]
        return v if 0.3 <= v <= 3.0 and abs(v * 20 - round(v * 20)) < 1e-3 else None
    found = []
    for ad, words in _sections(dol):
        i = 0
        while i < len(words):
            j = i
            while j < len(words) and speed(words[j]) is not None:
                j += 1
            if j - i == 9 * rows:
                found.append([[round(speed(w), 2) for w in words[i + 9 * k:i + 9 * k + 9]] for k in range(rows)])
            i = max(j, i + 1)
    if len(found) != 1:
        raise ValueError("no note travel table found in main.dol" if not found else "more than one table looks like the note travel table")
    return found[0]


HEADER_V4 = b"\xf0\x09\x7dDK\x04"


def speed_percent(travel):
    """The note speed, in percent, that gives a chart the table's travel factor."""
    return round(100 / travel)


def with_speed(chart, percent):
    """A chart of this disc with the note speed (percent) written into its header block,
    as the other discs' charts have it (version 5)."""
    if not 1 <= percent <= 255:
        raise ValueError("note speed %r cannot be written into a chart" % percent)
    if chart[:4] != b"MThd" or chart[14:18] != b"MTrk":
        raise ValueError("not a chart file")
    size = struct.unpack(">I", chart[18:22])[0]
    at = chart.find(HEADER_V4, 22, 22 + size)
    if at < 0 or chart[at + 10] != 0xf7 or chart.find(HEADER_V4, at + 1) >= 0:
        raise ValueError("chart without the one version 4 header block this disc's charts have")
    block = b"\xf0\x0a\x7dDK\x05" + chart[at + 6:at + 10] + bytes([percent, 0xf7])
    return chart[:18] + struct.pack(">I", size + 1) + chart[22:at] + block + chart[at + 11:]


def _number(v):
    s = "%.2f" % v
    return s.rstrip("0").rstrip(".") if "." in s else s


def song_table(disc):
    """(entries, travel). entries: the disc's songs as SongInfo.res entries (lists of
    (key, bytes)), by song number: the regular songs, then the ending song and the
    tutorial - the order of the other discs' SongInfo.res, so entry i has its audio in
    stream/score/<i + 1>.dsp. travel[i]: the note travel factors of entry i's nine charts,
    in the order of CHARTS (see speed_percent)."""
    dol = Dol(os.path.join(disc, "sys", "main.dol"))
    names = chart_names(dol, os.path.join(disc, "files", "Score"))
    where, records = wheel_records(dol, len(names))
    n = len(records)
    if sorted(r[1] for r in records) != list(range(n)):
        raise ValueError("the song wheel table does not name the first %d songs once each" % n)
    if len(names) != n + 2:
        raise ValueError("expected an ending song and a tutorial after the %d songs, found %d names" % (n, len(names)))
    stars, prices = stars_and_prices(dol, n)
    offs = offsets(dol, where, n)
    travel = note_travel(dol, len(names))
    by_number = {r[1]: r for r in records}
    entries = []
    for k in range(n):
        genre, _, title, ruby, comment = by_number[k]
        e = [("SONGNAME", title), ("FILENAME", names[k].encode()), ("OFFSET", _number(offs[k]).encode()),
             ("LENGTH", b"180"), ("PRICE", b"%d" % prices[k])]
        e += [(c, b"%d" % s) for c, s in zip(CHARTS, stars[k])]
        e += [("RUBY", ruby), ("COMMENT", comment), ("GENRE", b"%d" % genre)]
        entries.append(e)
    for k in (n, n + 1):
        e = [("SONGNAME", names[k].encode()), ("FILENAME", names[k].encode()), ("OFFSET", b"0"), ("LENGTH", b"0"),
             ("PRICE", b"0")] + [(c, b"0") for c in CHARTS] + [("RUBY", b""), ("COMMENT", b""), ("GENRE", b"0")]
        entries.append(e)
    return entries, travel
