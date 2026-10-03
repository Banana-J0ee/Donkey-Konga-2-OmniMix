#!/usr/bin/env python3
"""Make or apply a patch that turns the retail main.dol into the modded one.

    dolpatch.py make  ORIGINAL.dol MODDED.dol OUT.dkpatch
    dolpatch.py apply ORIGINAL.dol IN.dkpatch OUT.dol

The patch describes the modded file as pieces copied from the original plus
new bytes, so it carries the mod but not the game: functions the mod moved
are stored as "copy from the original" with only their changed instructions
spelled out. Both files are checked by SHA-1.
"""
import hashlib, struct, sys, zlib

MAGIC = b"DKPATCH1"
WORD = 4
SEED = 8        # bytes that must match before a copy is considered


def make(orig, new):
    index = {}
    for p in range(0, len(orig) - SEED + 1, WORD):
        index.setdefault(orig[p:p + SEED], []).append(p)
    ops = []        # ("copy", src, length) or ("data", bytes)

    def emit_data(b):
        if ops and ops[-1][0] == "data":
            ops[-1] = ("data", ops[-1][1] + b)
        else:
            ops.append(("data", b))

    def run(src, dst):
        n = 0
        while dst + n < len(new) and src + n < len(orig) and new[dst + n] == orig[src + n]:
            n += 1
        return n - n % WORD if dst + n < len(new) else n

    p = 0
    while p < len(new):
        best_len, best_src = 0, 0
        if p < len(orig):                       # same place: almost all of the file
            best_len, best_src = run(p, p), p
        if best_len < 64:
            for src in index.get(new[p:p + SEED], [])[:64]:
                n = run(src, p)
                if n > best_len:
                    best_len, best_src = n, src
        if best_len >= SEED:
            if ops and ops[-1][0] == "copy" and ops[-1][1] + ops[-1][2] == best_src:
                ops[-1] = ("copy", ops[-1][1], ops[-1][2] + best_len)
            else:
                ops.append(("copy", best_src, best_len))
            p += best_len
        else:
            emit_data(new[p:p + WORD])
            p += WORD
    body = b""
    for op in ops:
        if op[0] == "copy":
            body += struct.pack(">BII", 1, op[2], op[1])
        else:
            body += struct.pack(">BI", 0, len(op[1])) + op[1]
    literal = sum(len(op[1]) for op in ops if op[0] == "data")
    out = MAGIC + hashlib.sha1(orig).digest() + hashlib.sha1(new).digest() + struct.pack(">I", len(new)) + zlib.compress(body, 9)
    return out, literal, len(ops)


def apply(orig, patch):
    if patch[:8] != MAGIC:
        sys.exit("not a DKPATCH1 file")
    want_in, want_out = patch[8:28], patch[28:48]
    size, = struct.unpack(">I", patch[48:52])
    if hashlib.sha1(orig).digest() != want_in:
        sys.exit("the original main.dol is not the one this patch was made for\n"
                 f"  expected SHA-1 {want_in.hex()}\n  got            {hashlib.sha1(orig).hexdigest()}")
    body = zlib.decompress(patch[52:])
    out = bytearray()
    p = 0
    while p < len(body):
        if body[p] == 1:
            n, src = struct.unpack(">II", body[p + 1:p + 9])
            out += orig[src:src + n]
            p += 9
        else:
            n, = struct.unpack(">I", body[p + 1:p + 5])
            out += body[p + 5:p + 5 + n]
            p += 5 + n
    if len(out) != size or hashlib.sha1(out).digest() != want_out:
        sys.exit("patching produced the wrong file (damaged patch?)")
    return bytes(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 4 and a[0] == "make":
        orig, new = open(a[1], "rb").read(), open(a[2], "rb").read()
        patch, literal, nops = make(orig, new)
        assert apply(orig, patch) == new
        open(a[3], "wb").write(patch)
        print(f"{a[3]}: {len(patch)} bytes, {nops} pieces, {literal} new bytes; "
              f"original {hashlib.sha1(orig).hexdigest()} -> modded {hashlib.sha1(new).hexdigest()}")
    elif len(a) == 4 and a[0] == "apply":
        out = apply(open(a[1], "rb").read(), open(a[2], "rb").read())
        open(a[3], "wb").write(out)
        print(f"{a[3]}: {len(out)} bytes, SHA-1 {hashlib.sha1(out).hexdigest()}")
    else:
        sys.exit(__doc__)
