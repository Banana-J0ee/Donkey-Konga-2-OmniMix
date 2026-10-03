"""Donkey Konga 1 support for songtool: song table, charts, audio and metadata.

Donkey Konga 1 keeps nothing as text on the disc. Its song table (titles,
stream numbers, chart file names) is in the executable, and its charts are
binary "sheets":

    4 bytes   format date (20 03 07 30)
    records of 52 bytes, one per measure:
        u16   A: when the measure is put on screen, in audio blocks (448 samples)
        u8    1
        u8    F: how long the measure is, in video frames
        48    one byte per slot: the note type at that 48th of the measure
    FF FF FF FE

A note is put on screen one measure length to the right of the target, so it
is HIT at  A + F * (1 + slot / 48)  (F converted to blocks; the game's own
factor is 0.6082478 frames per block). Measures whose neighbour starts before
they have run their full length are short bars (pick-ups, 2/4 bars).

Note types (names from the game's own debug table): 1-3 Pa, 4-6 Po,
13-15 Cha (clap), 16 Both, 18/19/22/23 rolls of Pa/Po/Cha/Both (a roll is a
run of the same value), and in battle sheets 25 Pow, 26-28 Slot L/C/R,
29 the final roll.

Donkey Konga 2 charts are MIDI files: channel 10 notes 63 (Pa), 64 (Po),
39 (clap), 63+64 together (both); a note held for a 16th or longer is a roll;
battle items are 49, 45, 50, 47 and 52.

A Donkey Konga 2 chart starts with a system-exclusive block
    7D 'D' 'K' 05  hi lo  mode  difficulty  speed
where hi*128+lo is the audio position, in milliseconds, of the END OF THE
FIRST BAR of the chart (the game lines the two up; the first bar is a
count-in), and speed is the note speed in percent (0 = 100). Charts written
here keep chart time equal to audio time, so that value is simply the length
of their first bar (plus any silence added in front of the audio). The speed
is chosen so notes travel at a comfortable pace whatever the tempo, as the
original charts do.

The conversion was checked against La Bamba, which is on both Donkey Konga
(Japan) and Donkey Konga 2 (USA) with the same recording: the converted chart
puts the same notes within 20 ms of where the Donkey Konga 2 chart has them.
"""
import os, struct

SLOTS = 48
TPQ = 480
FRAMES_PER_UNIT = 0.6082478761672974   # the game's own constant: video frames per audio block
# One unit is one audio block of 448 samples at 44.1 kHz. Donkey Konga 2 charts
# count time the same way (by the audio's nominal rate): with this value the
# converted La Bamba stays within 20 ms of the Donkey Konga 2 chart from the
# first note to the last.
UNIT_SECONDS = 448 / 44100

PA, PO, CLAP = 63, 64, 39
SINGLE = {1: (PA,), 2: (PA,), 3: (PA,), 4: (PO,), 5: (PO,), 6: (PO,), 13: (CLAP,), 14: (CLAP,), 15: (CLAP,),
          16: (PA, PO), 17: (PA, PO), 25: (49,), 26: (45,), 27: (50,), 28: (47,)}
ROLL = {18: (PA,), 19: (PO,), 22: (CLAP,), 23: (PA, PO), 24: (PA, PO), 29: (52,)}
MIN_ROLL_TICKS = TPQ // 4   # the game treats shorter notes as single hits

TITLE_FIXES = {b"All The Small Thigs": b"All The Small Things", b"Kirby:Right Back At Ya!": b"Kirby: Right Back At Ya!"}


# ---- executable -------------------------------------------------------------------

class Dol:
    def __init__(self, path):
        self.d = d = open(path, "rb").read()
        offs = struct.unpack(">18I", d[0:0x48])
        addrs = struct.unpack(">18I", d[0x48:0x90])
        sizes = struct.unpack(">18I", d[0x90:0xd8])
        self.secs = [(o, a, s) for o, a, s in zip(offs, addrs, sizes) if s]

    def off(self, a):
        for o, ad, s in self.secs:
            if ad <= a < ad + s:
                return o + a - ad
        return None

    def cstr(self, a):
        o = self.off(a)
        if o is None:
            return None
        e = self.d.find(b"\0", o)
        return self.d[o:e] if 0 <= e - o < 200 else None


def song_table(disc):
    """[(title bytes, stream file, solo, duet, quartet, battle sheet names)] in the game's order."""
    dol = Dol(os.path.join(disc, "sys", "main.dol"))
    sheet = os.path.join(disc, "files", "Game", "Sheet")
    have = {f[:-6].lower() for f in os.listdir(os.path.join(sheet, "Solo")) if f.endswith("_e.bin")}
    best = []
    for o, ad, s in dol.secs:
        a = ad
        while a + 24 <= ad + s:
            rows, b = [], a
            while b + 24 <= ad + s:
                t, sid, p1, p2, p4, pb = struct.unpack(">6I", dol.d[o + b - ad:o + b - ad + 24])
                if not 0 < sid < 400:
                    break
                names = [dol.cstr(x) for x in (p1, p2, p4, pb)]
                title = dol.cstr(t)
                if title is None or None in names or names[0].decode("latin1").lower() not in have:
                    break
                rows.append((title, sid) + tuple(n.decode("latin1") for n in names))
                b += 24
            if len(rows) > len(best):
                best = rows
            a = b if len(rows) >= 10 else a + 4
    if not best:
        raise ValueError("no song table found in main.dol")
    # stream names: a pointer array, "main/..." entries first, then "score/..."; a song's number indexes it
    streams = None
    for o, ad, s in dol.secs:
        a = ad
        while a + 4 <= ad + s and streams is None:
            run, b = [], a
            while b + 4 <= ad + s:
                st = dol.cstr(struct.unpack(">I", dol.d[o + b - ad:o + b - ad + 4])[0])
                if st is None or not (st.startswith(b"score/") or (not run or run[-1].startswith(b"main/")) and st.startswith(b"main/")):
                    break
                run.append(st)
                b += 4
            if sum(1 for r in run if r.startswith(b"score/")) >= len(best):
                streams = run
            a = b if len(run) > 1 else a + 4
        if streams:
            break
    if streams is None:
        raise ValueError("no stream table found in main.dol")
    out = []
    for title, sid, solo, duet, quartet, battle in best:
        title = TITLE_FIXES.get(title.strip(), title.strip())
        out.append((title, "stream/" + streams[sid].decode("latin1") + ".dsp", solo, duet, quartet, battle))
    return out


# ---- sheets ----------------------------------------------------------------------

def find_file(folder, name):
    """Case-insensitive lookup (the disc's file names and the table disagree on case)."""
    low = name.lower()
    for f in os.listdir(folder):
        if f.lower() == low:
            return os.path.join(folder, f)
    return None


def read_sheet(path):
    """[(A, F, 48 slot bytes)] for each measure."""
    d = open(path, "rb").read()
    out = []
    pos = 4
    while pos + 52 <= len(d) and d[pos:pos + 4] != b"\xff\xff\xff\xfe":
        a, _, f = struct.unpack(">HBB", d[pos:pos + 4])
        out.append((a, f, d[pos + 4:pos + 52]))
        pos += 52
    return out


def sheet_events(sheet):
    """Notes of a sheet as (hit time, pitches, end time): times in units from the
    start of the audio; end time is None for a single hit, else when a roll ends."""
    n = len(sheet)
    starts = [a for a, f, _ in sheet]
    flat = []
    for i, (a, f, slots) in enumerate(sheet):
        length = f / FRAMES_PER_UNIT
        if i + 1 < n and abs(starts[i + 1] - a - length) <= 1.5:
            length = starts[i + 1] - a        # regular measure: its spacing is more exact than whole frames
        flat += [(a + length * (1 + s / SLOTS), slots[s]) for s in range(SLOTS)]
    out, skipped = [], 0
    k = 0
    while k < len(flat):
        t, v = flat[k]
        if v in ROLL:
            j = k
            while j + 1 < len(flat) and flat[j + 1][1] == v:
                j += 1
            out.append((t, ROLL[v], flat[j][0]))
            k = j + 1
            continue
        if v in SINGLE:
            out.append((t, SINGLE[v], None))
        elif v:
            skipped += 1
        k += 1
    out.sort(key=lambda e: e[0])
    return out, skipped


class TempoMap:
    """Bars and tempos for one song, from the measure records of a sheet.

    All times are in units (audio blocks) from the start of the audio."""

    def __init__(self, sheet):
        n = len(sheet)
        starts = [a for a, f, _ in sheet]
        # full length of each measure: F says it in whole frames; where the
        # measures follow each other regularly their spacing says it better
        length = []
        for i, (a, f, _) in enumerate(sheet):
            nominal = f / FRAMES_PER_UNIT
            near = [starts[k + 1] - starts[k] for k in range(max(0, i - 2), min(n - 1, i + 3))
                    if abs(starts[k + 1] - starts[k] - nominal) <= 1.5 and sheet[k][1] == f]
            length.append(sum(near) / len(near) if len(near) >= 2 else nominal)
        sound = [starts[i] + length[i] for i in range(n)]       # when slot 0 of each measure is hit
        played = [sound[i + 1] - sound[i] for i in range(n - 1)] + [length[-1]]

        typical = sorted(length)[n // 2]
        # A measure is one bar of 4 beats, unless that makes the song very slow:
        # then it is two bars (notes scroll at a speed that follows the tempo).
        beats = 4 if 240.0 / (typical * UNIT_SECONDS) >= 80 else 8
        full = beats * TPQ
        slot_ticks = full // SLOTS

        self.measures = []      # (hit time of slot 0, start tick, ticks)
        self.tempos = []        # (tick, microseconds per quarter)
        self.timesigs = []      # (tick, numerator, log2 denominator)
        tick = 0
        cur_sig = None

        def sig_for(ticks):
            if ticks % (4 * TPQ) == 0:
                return (4, 2)
            for dd, unit in ((2, TPQ), (3, TPQ // 2), (4, TPQ // 4), (5, TPQ // 8)):
                if ticks % unit == 0 and ticks // unit <= 255:
                    return (ticks // unit, dd)
            return (4, 2)

        def add_sig(at, ticks):
            nonlocal cur_sig
            sig = sig_for(ticks)
            if sig != cur_sig:
                self.timesigs.append((at,) + sig)
                cur_sig = sig

        # count-in: from the start of the audio to the first measure
        lead_units = sound[0]
        bars = lead_units / length[0]
        whole = int(bars)
        part = round((bars - whole) * 32)
        if part == 32:
            whole, part = whole + 1, 0
        if whole == 0 and part == 0:
            part = 1
        lead = part * (full // 32) + whole * full
        self.tempos.append((0, lead_units * UNIT_SECONDS / (lead / TPQ) * 1e6))
        if part:
            add_sig(0, part * (full // 32))
        if whole:
            add_sig(part * (full // 32), full)
        tick = lead

        # a measure that is cut short or held longer than its full length is a
        # bar of a different size at the same tempo
        slots = []
        for i in range(n):
            k = SLOTS
            if abs(played[i] - length[i]) > max(1.5, 0.012 * length[i]):
                k = max(1, round(SLOTS * played[i] / length[i]))
            slots.append(k)
        ends = sound[1:] + [sound[-1] + played[-1]]

        # Measure times are rounded to whole units, so a steady tempo arrives as
        # lengths that wobble by a unit. Runs of full measures that fit one
        # tempo to within a unit share one tempo event.
        def fits(s, e):
            step = (ends[e - 1] - sound[s]) / (e - s)
            return all(abs(sound[k] - (sound[s] + (k - s) * step)) <= 1.0 for k in range(s, e))

        i = 0
        while i < n:
            e = i + 1
            if slots[i] == SLOTS:
                while e < n and slots[e] == SLOTS and fits(i, e + 1):
                    e += 1
            step = (ends[e - 1] - sound[i]) / (e - i)
            ticks = slots[i] * slot_ticks
            add_sig(tick, ticks)
            self.tempos.append((tick, step * UNIT_SECONDS / (ticks / TPQ) * 1e6))
            for k in range(i, e):
                self.measures.append((sound[i] + (k - i) * step, tick, ticks, step))
                tick += ticks
            i = e
        self.end_tick = tick
        self.beats = beats
        self.slot_ticks = slot_ticks
        self.lead_ticks = lead

    def tick_at(self, t):
        """Tick of a hit time (units), on the slot grid of the measure it falls in."""
        ms = self.measures
        lo, hi = 0, len(ms) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if ms[mid][0] <= t + 1e-6:
                lo = mid
            else:
                hi = mid - 1
        start, tk, ticks, step = ms[lo]
        slot = round((t - start) / (step / (ticks // self.slot_ticks)))
        return tk + max(slot, 0) * self.slot_ticks

    def tick(self, measure, slot):
        return self.measures[measure][1] + slot * self.slot_ticks

    def first_bar_ticks(self):
        """Length of the first bar as the game computes it from the first time signature."""
        _, nn, dd = self.timesigs[0]
        return nn * (TPQ // (1 << (dd - 2)))

    def bpm(self):
        """Tempo of the body of the song (the most common one, by ticks)."""
        ends = [t for t, _ in self.tempos[1:]] + [self.end_tick]
        span = {}
        for (tick, us), end in zip(self.tempos, ends):
            if tick >= self.lead_ticks:
                key = round(60e6 / us)
                span[key] = span.get(key, 0) + end - tick
        return max(span, key=span.get) if span else 120

    def seconds(self, tick):
        """Time of a tick, from the tempo events as the game will read them."""
        t, last, us = 0.0, 0, 500000
        for tk, u in self.tempos:
            if tk >= tick and tk != 0:
                break
            t += (tk - last) * us / TPQ / 1e6
            last, us = tk, round(u)
        return t + (tick - last) * us / TPQ / 1e6


# ---- MIDI ------------------------------------------------------------------------

def _var(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _track(events):
    """events: (tick, order, bytes). Returns an MTrk chunk."""
    body, last = b"", 0
    for tick, _, data in sorted(events, key=lambda e: (e[0], e[1])):
        body += _var(tick - last) + data
        last = tick
    return b"MTrk" + struct.pack(">I", len(body)) + body


# Notes scroll at tempo x speed. The original charts keep that product near
# these values (beats per minute) for easy / hard / expert charts.
SCROLL_TARGET = (110, 125, 140)


def write_midi(tmap, parts, title, mode, difficulty, audio_lead=0.0):
    """parts: four lists (or None) of sheet_events notes, one per player track.
    audio_lead: seconds of silence in front of the audio (see pad_stream)."""
    end = tmap.end_tick
    offset_ms = min(round((tmap.seconds(tmap.first_bar_ticks()) + audio_lead) * 1000), 0x3FFF)
    speed = min(max(5 * round(SCROLL_TARGET[difficulty] / tmap.bpm() * 20), 40), 127)
    cond = [(0, 0, b"\xff\x03" + _var(len(title)) + title),
            (0, 1, b"\xff\x02\x08songtool"),
            (0, 2, b"\xf0\x0a\x7d\x44\x4b\x05" + bytes([offset_ms >> 7, offset_ms & 0x7F, mode, difficulty, speed])
             + b"\xf7")]
    for tick, nn, dd in tmap.timesigs:
        cond.append((tick, 3, b"\xff\x58\x04" + bytes([nn, dd, 24, 8])))
    for tick, us in tmap.tempos:
        cond.append((tick, 4, b"\xff\x51\x03" + struct.pack(">I", min(round(us), 0xFFFFFF))[1:]))
    cond.append((end, 9, b"\xff\x2f\x00"))
    chunks = [_track(cond)]
    for ch, notes in enumerate(parts):
        ev = [(0, 0, bytes([0xC0 + ch, 0]))]
        last = 0
        for t, pitches, roll_end in notes or []:
            on = tmap.tick_at(t)
            off = on
            if roll_end is not None:
                off = max(tmap.tick_at(roll_end), on + MIN_ROLL_TICKS)
            for p in pitches:
                ev.append((on, 2, bytes([0x99, p, 127])))
            for p in pitches:
                ev.append((off, 3 if off == on else 1, bytes([0x99, p, 0])))
            last = max(last, off)
        ev.append((max(end, last) if notes else 0, 9, b"\xff\x2f\x00"))
        chunks.append(_track(ev))
    return b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), TPQ) + b"".join(chunks)


# ---- audio -----------------------------------------------------------------------
#
# Streams are "Cstr" files: a 0x20-byte header, one standard 0x60-byte DSP ADPCM
# header per channel, then the two channels interleaved in 0x800-byte blocks
# (256 ADPCM frames = 3584 samples each).

BLOCK = 0x800
BLOCK_SAMPLES = BLOCK // 8 * 14
# The game starts the audio and the chart together and notes need time to
# scroll in; no original chart has a note in the first 1.6 seconds.
MIN_FIRST_NOTE = 1.6


def lead_seconds(blocks):
    """Real duration of `blocks` blocks of silence in front of a stream."""
    return blocks * BLOCK_SAMPLES / 448 * UNIT_SECONDS


def stream_info(path):
    with open(path, "rb") as f:
        d = f.read(0x40)
    if d[:4] != b"Cstr":
        raise ValueError(f"{path}: not a Cstr stream")
    samples, _, rate = struct.unpack(">III", d[0x20:0x2c])
    return samples, rate


def pad_stream(src, dst, lead):
    """Copy a stream with whole blocks of silence in front (`lead` seconds, as
    given by lead_seconds), and its headers in the form Donkey Konga 2's own
    streams use. Returns the silence added, in seconds.

    Donkey Konga 1 starts its charts before the music (some songs have notes in
    the first hundredth of a second); Donkey Konga 2 starts both together, so
    those songs get a short lead-in. A block of zero bytes decodes to silence
    and leaves the decoder state untouched, so the music itself is unchanged.
    """
    d = bytearray(open(src, "rb").read())
    samples, rate = struct.unpack(">I", d[0x20:0x24])[0], struct.unpack(">I", d[0x28:0x2c])[0]
    blocks = round(lead / lead_seconds(1)) if lead > 0 else 0
    new_samples = samples + blocks * BLOCK_SAMPLES
    nibbles = new_samples // 14 * 16 + (new_samples % 14 + 2 if new_samples % 14 else 0)
    per_channel = -(-((nibbles + 1) // 2) // BLOCK) * BLOCK
    data = bytes(blocks * 2 * BLOCK) + bytes(d[0xe0:])
    data = data[:per_channel * 2].ljust(per_channel * 2, b"\0")     # DK1 streams carry 16 unused blocks at the end
    d[0x14:0x18] = struct.pack("<I", new_samples)
    for base in (0x20, 0x80):
        d[base:base + 8] = struct.pack(">II", new_samples, nibbles)
        d[base + 0x14:base + 0x18] = struct.pack(">I", nibbles - 1)        # end address
        d[base + 0x3e:base + 0x40] = b"\0" + data[(0 if base == 0x20 else BLOCK):][:1]   # header of the first frame
    with open(dst, "wb") as f:
        f.write(bytes(d[:0xe0]) + data)
    return lead_seconds(blocks)


# ---- one song --------------------------------------------------------------------

SOLO = {"e": "_e", "h": "_n", "x": "_h"}      # DK2 easy / hard / expert <- DK1 easy / normal / hard


def convert_song(disc, row, rate):
    """Charts of one Donkey Konga 1 song as {chart name: MIDI bytes}, plus facts for its info file."""
    title, stream, solo, duet, quartet, battle = row
    sheet = os.path.join(disc, "files", "Game", "Sheet")

    def load(folder, name):
        p = find_file(os.path.join(sheet, folder), name + ".bin")
        return read_sheet(p) if p else None

    master = load("Solo", solo + "_n")
    if master is None:
        raise ValueError(f"{solo}: no normal solo sheet")
    tmap = TempoMap(master)
    skipped = 0

    def notes(folder, name):
        nonlocal skipped
        sh = load(folder, name)
        if sh is None:
            return None
        ev, sk = sheet_events(sh)
        skipped += sk
        return ev

    solo_notes = {k: notes("Solo", solo + suf) for k, suf in SOLO.items()}
    plan = []       # (chart name, player tracks, mode, difficulty)
    for diff, (k, suf) in enumerate(SOLO.items()):
        if solo_notes[k] is not None:
            plan.append(("1" + k, [solo_notes[k], None, None, None], 0, diff))
        p1, p2 = notes("Duet", f"{duet}{suf}1"), notes("Duet", f"{duet}{suf}2")
        if p1 is not None and p2 is not None:
            plan.append(("2" + k, [p1, p2, None, solo_notes[k]], 1, diff))
    q = [notes("Quartet", f"{quartet}_e{i}") for i in range(1, 5)]
    if None not in q:
        plan.append(("4", q, 2, 1))
    b = [notes("Battle", f"{battle}_b{i}") for i in (1, 2)]
    if None in b:   # two European sheets are named without the "2"
        b = [notes("Battle", f"{duet}_b{i}") for i in (1, 2)]
    if None not in b:
        plan.append(("b", [b[0], b[1], None, solo_notes["h"]], 3, 1))
    if solo_notes["h"] is not None:
        plan.append(("c", [solo_notes["h"], None, solo_notes["h"], None], 0, 1))

    first = min(tmap.seconds(tmap.tick_at(ev[0][0])) for _, parts, _, _ in plan for ev in parts if ev)
    lead = max(0.0, MIN_FIRST_NOTE - first)
    if lead:        # whole blocks, as pad_stream will add
        lead = lead_seconds(-(-int(lead / UNIT_SECONDS * 448) // BLOCK_SAMPLES))
    charts = {name: write_midi(tmap, parts, title, mode, diff, lead) for name, parts, mode, diff in plan}
    counts = {name: len(parts[0] or []) for name, parts, mode, diff in plan}
    return charts, counts, {"first_note": first, "start": tmap.seconds(tmap.lead_ticks), "skipped": skipped,
                            "lead": lead, "beats": tmap.beats, "bpm": tmap.bpm(),
                            "seconds": tmap.seconds(tmap.end_tick), "tmap": tmap}
