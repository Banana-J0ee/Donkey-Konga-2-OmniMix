#!/usr/bin/env python3
"""Build a GameCube disc image from an extracted disc folder (sys/ + files/).

Usage: python build_iso.py DISC_DIR OUTPUT.iso [--dol path/to/main.dol]

DISC_DIR must contain sys/boot.bin, sys/bi2.bin, sys/apploader.img,
sys/main.dol and files/. The file table is regenerated from whatever is in
files/, so adding or removing files needs no other bookkeeping. The image is
not padded to full disc size; Dolphin and most loaders accept that.
"""
import os, struct, sys

DISC_SIZE = 1459978240      # a GameCube disc; a larger image cannot be burnt and loaders may refuse it

def align(x, a):
    return (x + a - 1) & ~(a - 1)

def build(disc, out, dol_path=None):
    sysd = os.path.join(disc, "sys")
    boot = bytearray(open(os.path.join(sysd, "boot.bin"), "rb").read())
    bi2 = open(os.path.join(sysd, "bi2.bin"), "rb").read()
    appl = open(os.path.join(sysd, "apploader.img"), "rb").read()
    dol = open(dol_path or os.path.join(sysd, "main.dol"), "rb").read()
    assert len(boot) == 0x440 and len(bi2) == 0x2000

    # Flatten the tree into FST order (directories and files sorted together, case-insensitively).
    entries = []  # (is_dir, name, parent_index/None, path)
    strings = bytearray()
    def add_dir(path, parent):
        for name in sorted(os.listdir(path), key=lambda s: s.upper()):
            p = os.path.join(path, name)
            idx = len(entries) + 1
            noff = len(strings)
            strings.extend(name.encode("shift_jis") + b"\0")
            if os.path.isdir(p):
                entries.append([1, noff, parent, None, p])
                add_dir(p, idx)
                entries[idx - 1][3] = len(entries) + 1  # next entry after this directory
            else:
                entries.append([0, noff, None, os.path.getsize(p), p])
    add_dir(os.path.join(disc, "files"), 0)
    n = len(entries) + 1
    fst_size = n * 12 + len(strings)

    dol_off = align(0x2440 + len(appl), 0x100)
    fst_off = align(dol_off + len(dol), 0x100)
    pos = align(fst_off + fst_size, 0x8000)
    fst = bytearray(struct.pack(">III", 0x01000000, 0, n))
    layout = []
    for is_dir, noff, a, b, p in entries:
        if is_dir:
            fst += struct.pack(">III", 0x01000000 | noff, a, b)
        else:
            pos = align(pos, 4)
            fst += struct.pack(">III", noff, pos, b)
            layout.append((pos, p))
            pos += b
    fst += strings
    struct.pack_into(">IIII", boot, 0x420, dol_off, fst_off, fst_size, fst_size)
    if pos > DISC_SIZE:
        sys.exit(f"{disc}: {pos / 1e6:.0f} MB does not fit a GameCube disc ({DISC_SIZE / 1e6:.0f} MB); "
                 "take some songs out of songlist.txt")

    with open(out, "wb") as f:
        f.write(boot); f.write(bi2); f.write(appl)
        f.seek(dol_off); f.write(dol)
        f.seek(fst_off); f.write(fst)
        for off, p in layout:
            f.seek(off)
            with open(p, "rb") as src:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
        end = align(f.tell(), 0x8000)
        f.truncate(end)
    print(f"wrote {out}: {len(layout)} files, {end / 1e6:.1f} MB ({100 * end / DISC_SIZE:.0f}% of a GameCube disc)")

if __name__ == "__main__":
    a = sys.argv[1:]
    dol = None
    if "--dol" in a:
        i = a.index("--dol"); dol = a[i + 1]; del a[i:i + 2]
    if len(a) != 2:
        sys.exit(__doc__)
    build(a[0], a[1], dol)
