"""Badges: the 48x48 player icons shown beside scores.

The game keeps them in one texture pack, files/Select/badge_tex.nut (and a copy per language
folder, files/_us/Select/... on the US disc): texture 0 is the "?" icon, 1..30 the badges,
31 "COM". The mod lets a disc carry more: textures after those 32 become badges 32, 33, ...
that can be picked wherever a badge is chosen (see mod/src/badges.c and docs/badges.md).

Extra badges live in the library as plain PNG files:

    LIBRARY/_badges/badgelist.txt    one file name per line, in the order they get their numbers
    LIBRARY/_badges/<name>.png       any size; scaled to 48x48 when a disc is built

This module reads badges out of a disc's pack into such PNGs (only the ones the base game does
not have), and builds the longer pack for a disc. It needs nothing but Python: the PNG reader
and writer, the scaling and the colour reduction are all here.

Texture format: every badge is a 48x48 C8 image (one byte per pixel, stored in blocks of 8x4
pixels) with its own palette of 256 RGB5A3 colours: 16 bits, either 1rrrrrgggggbbbbb (opaque)
or 0aaarrrrggggbbbb.
"""
import os, struct, zlib

SIZE = 48
FIRST_EXTRA = 32          # badge numbers 0..31 are the game's own
MAX_EXTRA = 96            # mod/src/mod.h: MAX_EXTRA_BADGES
BADGE_DIR = "_badges"
LIST_NAME = "badgelist.txt"
SAME = 10.0               # two pictures closer than this (mean difference per channel, 0..255) are one badge


# ---- texture packs ---------------------------------------------------------------------------

def pack_entries(data):
    """NUTC pack -> list of texture entries (bytes), in file order"""
    if data[:4] != b"NUTC":
        raise ValueError("not a NUTC texture pack")
    count = struct.unpack(">H", data[6:8])[0]
    o = 0x10 if any(data[0x10:0x20]) else 0x20
    out = []
    for _ in range(count):
        total = struct.unpack(">I", data[o:o + 4])[0]
        if total < 0x30 or o + total > len(data):
            raise ValueError("damaged texture pack")
        out.append(data[o:o + total])
        o += total
    return out


def write_pack(entries):
    """entries (bytes) -> pack; each texture's id (GIDX) becomes 0x200 + its position"""
    out = bytearray(struct.pack(">4sHH", b"NUTC", 0x8002, len(entries))) + bytes(0x18)
    for i, e in enumerate(entries):
        e = bytearray(e)
        g = e.find(b"GIDX", 0, struct.unpack(">H", e[12:14])[0])
        if g < 0:
            raise ValueError("texture without an id")
        struct.pack_into(">I", e, g + 8, 0x200 + i)
        out += e
    return bytes(out)


def _from5a3(v):
    if v & 0x8000:
        r, g, b = (v >> 10) & 31, (v >> 5) & 31, v & 31
        return (r << 3 | r >> 2, g << 3 | g >> 2, b << 3 | b >> 2, 255)
    a, r, g, b = (v >> 12) & 7, (v >> 8) & 15, (v >> 4) & 15, v & 15
    return (r * 17, g * 17, b * 17, a << 5 | a << 2 | a >> 1)


def _to5a3(p):
    r, g, b, a = p
    if a >= 240:
        return 0x8000 | ((r * 31 + 127) // 255) << 10 | ((g * 31 + 127) // 255) << 5 | (b * 31 + 127) // 255
    a3 = (a * 7 + 127) // 255
    if a3 == 0:
        return 0
    return a3 << 12 | ((r * 15 + 127) // 255) << 8 | ((g * 15 + 127) // 255) << 4 | (b * 15 + 127) // 255


def _check_badge_entry(e):
    palsize, imgsize, hdr = struct.unpack(">IIH", e[4:14])
    if (e[0x12], e[0x13]) != (2, 6) or struct.unpack(">HH", e[0x14:0x18]) != (SIZE, SIZE) or \
            palsize != 0x200 or imgsize != SIZE * SIZE or e[0x11] != 1:
        raise ValueError("not a badge texture (48x48, 256 colours)")
    return hdr


def decode_entry(e):
    """badge texture -> SIZE*SIZE pixels (r, g, b, a), row by row"""
    hdr = _check_badge_entry(e)
    img = e[hdr:hdr + SIZE * SIZE]
    pal = [_from5a3(v) for v in struct.unpack(">256H", e[hdr + SIZE * SIZE:hdr + SIZE * SIZE + 0x200])]
    out = [None] * (SIZE * SIZE)
    i = 0
    for by in range(0, SIZE, 4):
        for bx in range(0, SIZE, 8):
            for y in range(by, by + 4):
                for x in range(bx, bx + 8):
                    out[y * SIZE + x] = pal[img[i]]
                    i += 1
    return out


def encode_entry(pixels, template):
    """SIZE*SIZE pixels -> badge texture; `template` is any badge texture of the game (its header is used)"""
    hdr = _check_badge_entry(template)
    indices, palette = reduce_colours(pixels)
    img = bytearray(SIZE * SIZE)
    i = 0
    for by in range(0, SIZE, 4):
        for bx in range(0, SIZE, 8):
            for y in range(by, by + 4):
                for x in range(bx, bx + 8):
                    img[i] = indices[y * SIZE + x]
                    i += 1
    pal = struct.pack(">256H", *(palette + [0] * (256 - len(palette))))
    return bytes(template[:hdr]) + bytes(img) + pal


def reduce_colours(pixels):
    """-> (palette index per pixel, palette of at most 256 RGB5A3 values)"""
    exact = [_to5a3(p) for p in pixels]
    values = sorted(set(exact))
    if len(values) <= 256:
        where = {v: i for i, v in enumerate(values)}
        return [where[v] for v in exact], values
    # Median cut over the colours as the game will show them, each weighted by how often it
    # occurs. Colours are compared as they look on a background (multiplied by their opacity),
    # so the colour of a nearly transparent pixel costs nothing.
    count = {}
    for v in exact:
        count[v] = count.get(v, 0) + 1

    def seen(v):
        r, g, b, a = _from5a3(v)
        return (r * a / 255.0, g * a / 255.0, b * a / 255.0, float(a))
    points = [(seen(v), n) for v, n in count.items()]
    boxes = [points]
    while len(boxes) < 256:
        best, best_score, best_axis = None, 0, 0
        for bi, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for axis in range(4):
                lo = min(p[0][axis] for p in box)
                hi = max(p[0][axis] for p in box)
                if (hi - lo) > best_score:
                    best, best_score, best_axis = bi, hi - lo, axis
        if best is None:
            break
        box = sorted(boxes[best], key=lambda p: p[0][best_axis])
        half, run, cut = sum(n for _, n in box) / 2, 0, 1
        for k, (_, n) in enumerate(box[:-1]):
            run += n
            cut = k + 1
            if run >= half:
                break
        boxes[best:best + 1] = [box[:cut], box[cut:]]
    palette = []
    for box in boxes:
        total = sum(n for _, n in box)
        r, g, b, a = (sum(p[c] * n for p, n in box) / total for c in range(4))
        k = 255.0 / a if a > 0 else 0.0
        v = _to5a3((min(255, int(r * k + 0.5)), min(255, int(g * k + 0.5)), min(255, int(b * k + 0.5)), int(a + 0.5)))
        if v not in palette:
            palette.append(v)
    shown = [seen(v) for v in palette]
    nearest = {}
    for v in count:
        p = seen(v)
        nearest[v] = min(range(len(shown)), key=lambda i: sum((p[c] - shown[i][c]) ** 2 for c in range(4)))
    return [nearest[v] for v in exact], palette


def difference(a, b):
    """mean difference per channel between two pictures, colours weighted by how visible they are"""
    total = 0
    for p, q in zip(a, b):
        total += abs(p[3] - q[3]) + sum(abs(p[c] * p[3] - q[c] * q[3]) for c in range(3)) / 255.0
    return total / (4.0 * len(a))


# ---- PNG ---------------------------------------------------------------------------------------

def write_png(path, w, h, pixels):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for p in pixels[y * w:(y + 1) * w]:
            raw += bytes(p)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def read_png(path):
    """-> (width, height, pixels as (r, g, b, a) with 8 bits each). Any colour type and bit depth;
    not interlaced files."""
    d = open(path, "rb").read()
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("%s is not a PNG file" % path)
    o, idat, plte, trns, head = 8, b"", None, None, None
    while o + 8 <= len(d):
        n, kind = struct.unpack(">I4s", d[o:o + 8])
        body = d[o + 8:o + 8 + n]
        o += 12 + n
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            plte = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if head is None:
        raise ValueError("%s: no PNG header" % path)
    w, h, depth, ctype, _, _, interlace = head
    if interlace:
        raise ValueError("%s is an interlaced PNG: save it without interlacing" % path)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if channels is None or depth not in (1, 2, 4, 8, 16) or (ctype == 3 and plte is None):
        raise ValueError("%s: unsupported PNG" % path)
    bpp = max(1, channels * depth // 8)
    stride = (w * channels * depth + 7) // 8
    raw = zlib.decompress(idat)
    if len(raw) < (stride + 1) * h:
        raise ValueError("%s: PNG data is cut short" % path)
    rows, prev = [], bytearray(stride)
    for y in range(h):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                line[i] = (line[i] + ((line[i - bpp] if i >= bpp else 0) + prev[i]) // 2) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif f != 0:
            raise ValueError("%s: damaged PNG" % path)
        rows.append(line)
        prev = line
    top = (1 << depth) - 1
    pixels = []
    for line in rows:
        if depth == 8:
            vals = line
        elif depth == 16:
            vals = line[0::2]                            # the high bytes
        else:
            vals = [(line[(i * depth) >> 3] >> (8 - depth - ((i * depth) & 7))) & top for i in range(w * channels)]
        scale = 255 // top if depth < 8 else 1
        for x in range(w):
            v = vals[x * channels:(x + 1) * channels]
            if ctype == 3:
                i = v[0]
                if 3 * i + 2 >= len(plte):
                    raise ValueError("%s: damaged PNG" % path)
                pixels.append((plte[3 * i], plte[3 * i + 1], plte[3 * i + 2], trns[i] if trns and i < len(trns) else 255))
            elif ctype == 0:
                g = v[0] * scale
                clear = trns is not None and len(trns) >= 2 and (struct.unpack(">H", trns[:2])[0] & top) == v[0] and depth <= 8
                pixels.append((g, g, g, 0 if clear else 255))
            elif ctype == 4:
                pixels.append((v[0], v[0], v[0], v[1]))
            elif ctype == 2:
                clear = trns is not None and len(trns) >= 6 and depth == 8 and tuple(trns[1:6:2]) == tuple(v)
                pixels.append((v[0], v[1], v[2], 0 if clear else 255))
            else:
                pixels.append((v[0], v[1], v[2], v[3]))
    return w, h, pixels


def fit(w, h, pixels):
    """Scale a picture to fit SIZE x SIZE, keeping its shape, centred on a transparent square."""
    if (w, h) == (SIZE, SIZE):
        return list(pixels)
    k = min(SIZE / w, SIZE / h)
    tw, th = max(1, min(SIZE, int(w * k + 0.5))), max(1, min(SIZE, int(h * k + 0.5)))
    ox, oy = (SIZE - tw) // 2, (SIZE - th) // 2

    def spans(n_src, n_dst):
        # for each target pixel: the source pixels it covers and how much of each
        out = []
        for t in range(n_dst):
            lo, hi = t * n_src / n_dst, (t + 1) * n_src / n_dst
            s, part = int(lo), []
            while s < hi and s < n_src:
                cover = min(hi, s + 1) - max(lo, s)
                if cover > 1e-9:
                    part.append((s, cover))
                s += 1
            out.append(part)
        return out
    xs, ys = spans(w, tw), spans(h, th)
    out = [(0, 0, 0, 0)] * (SIZE * SIZE)
    for ty in range(th):
        for tx in range(tw):
            r = g = b = a = area = 0.0
            for sy, cy in ys[ty]:
                row = sy * w
                for sx, cx in xs[tx]:
                    p = pixels[row + sx]
                    c = cx * cy
                    r += p[0] * p[3] * c
                    g += p[1] * p[3] * c
                    b += p[2] * p[3] * c
                    a += p[3] * c
                    area += c
            if a > 0:
                out[(oy + ty) * SIZE + ox + tx] = (min(255, int(r / a + 0.5)), min(255, int(g / a + 0.5)),
                                                   min(255, int(b / a + 0.5)), min(255, int(a / area + 0.5)))
    return out


# ---- discs and the library -------------------------------------------------------------------

def disc_packs(disc):
    """The badge packs of an extracted disc: [(path relative to the disc, full path)], the plain
    one first, then the language folders'."""
    files = os.path.join(disc, "files")
    out = []
    plain = os.path.join(files, "Select", "badge_tex.nut")
    if os.path.isfile(plain):
        out.append((os.path.join("files", "Select", "badge_tex.nut"), plain))
    if os.path.isdir(files):
        for d in sorted(os.listdir(files)):
            p = os.path.join(files, d, "Select", "badge_tex.nut")
            if d.startswith("_") and os.path.isfile(p):
                out.append((os.path.join("files", d, "Select", "badge_tex.nut"), p))
    return out


def read_list(library):
    """-> file names in LIBRARY/_badges, in badge order; PNG files that are not on the list yet
    are added at its end (and written to it)."""
    folder = os.path.join(library, BADGE_DIR)
    if not os.path.isdir(folder):
        return []
    path = os.path.join(folder, LIST_NAME)
    names, lines = [], []
    if os.path.isfile(path):
        lines = open(path, encoding="utf-8").read().splitlines()
        for l in lines:
            l = l.split("#", 1)[0].strip()
            if l and l not in names:
                names.append(l)
    have = {f.lower(): f for f in os.listdir(folder) if f.lower().endswith(".png")}
    new = [have[k] for k in sorted(have) if have[k] not in names and k not in (n.lower() for n in names)]
    if new:
        if not lines:
            lines = ["# Extra badges, one PNG file name per line. The first is badge %d, the next %d, ..." % (FIRST_EXTRA, FIRST_EXTRA + 1),
                     "# Scores remember badges by number: add new ones at the end, and removing a line",
                     "# renumbers the ones after it."]
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines + new) + "\n")
        names += new
    return names


def library_badges(library):
    """-> [(file name, 48x48 pixels)] of the badges that will go on a disc"""
    out = []
    for name in read_list(library):
        path = os.path.join(library, BADGE_DIR, name)
        if not os.path.isfile(path):
            raise ValueError("%s is on %s but not in the folder" % (name, LIST_NAME))
        out.append((name, fit(*read_png(path))))
    if len(out) > MAX_EXTRA:
        raise ValueError("%d extra badges: the mod supports at most %d" % (len(out), MAX_EXTRA))
    return out


def import_badges(disc, library, prefix, base=None, log=print):
    """Copy the badges of `disc` that neither `base` (an extracted base disc) nor the library has
    into LIBRARY/_badges as PNG files. Returns the file names added."""
    packs = disc_packs(disc)
    if not packs:
        raise ValueError("%s has no files/Select/badge_tex.nut" % disc)
    known = []
    for _, path in (disc_packs(base) if base else []):
        known += [decode_entry(e) for e in pack_entries(open(path, "rb").read())[1:FIRST_EXTRA - 1]]
    folder = os.path.join(library, BADGE_DIR)
    os.makedirs(folder, exist_ok=True)
    known += [px for _, px in library_badges(library)]
    added = []
    for rel, path in packs:
        entries = pack_entries(open(path, "rb").read())
        lang = os.path.basename(os.path.dirname(os.path.dirname(rel))).strip("_")      # "" for the plain pack
        lang = "" if lang == "files" else lang
        for pos in range(1, min(len(entries), FIRST_EXTRA - 1)):      # 0 is "?", 31 is "COM"
            px = decode_entry(entries[pos])
            if any(difference(px, k) < SAME for k in known):
                continue
            name = "%s_%s%02d.png" % (prefix, lang + "_" if lang else "", pos)
            write_png(os.path.join(folder, name), SIZE, SIZE, px)
            known.append(px)
            added.append(name)
    read_list(library)          # puts the new files on the list
    log("  %d badges of %s are new: %s" % (len(added), disc, ", ".join(added) or "-"))
    return added


def build_packs(base, out, library, log=print):
    """Write the badge packs of the output disc: each pack of the base disc with the library's
    badges after its 32 textures. Returns the number of extra badges."""
    extra = library_badges(library) if library else []
    for rel, path in disc_packs(base):
        entries = pack_entries(open(path, "rb").read())[:FIRST_EXTRA]
        if len(entries) != FIRST_EXTRA:
            raise ValueError("%s: expected %d textures" % (path, FIRST_EXTRA))
        data = write_pack(entries + [encode_entry(px, entries[1]) for _, px in extra]) if extra else open(path, "rb").read()
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if not (os.path.isfile(dst) and open(dst, "rb").read() == data):
            with open(dst, "wb") as f:
                f.write(data)
    return len(extra)


def sheet(pack_path, out_png, columns=8, zoom=2):
    """A picture of every texture of a pack in order, for looking at what a disc offers."""
    entries = pack_entries(open(pack_path, "rb").read())
    cell = SIZE * zoom + 4
    rows = -(-len(entries) // columns)
    w, h = columns * cell, rows * cell
    canvas = [(40, 40, 60, 255)] * (w * h)
    for i, e in enumerate(entries):
        px = decode_entry(e)
        x0, y0 = (i % columns) * cell + 2, (i // columns) * cell + 2
        for y in range(SIZE):
            for x in range(SIZE):
                r, g, b, a = px[y * SIZE + x]
                if a:
                    c = tuple((v * a + bg * (255 - a)) // 255 for v, bg in zip((r, g, b), (40, 40, 60))) + (255,)
                    for dy in range(zoom):
                        base = (y0 + y * zoom + dy) * w + x0 + x * zoom
                        canvas[base:base + zoom] = [c] * zoom
    write_png(out_png, w, h, canvas)
    return len(entries)
