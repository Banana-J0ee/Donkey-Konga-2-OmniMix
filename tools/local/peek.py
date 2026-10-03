#!/usr/bin/env python3
"""Dump words from a DOL by address. Usage: peek.py ADDR COUNT [dol] [--fmt w|b|h|f]"""
import struct, sys
a = [x for x in sys.argv[1:] if not x.startswith("--")]
fmt = "w"
for x in sys.argv[1:]:
    if x.startswith("--fmt="): fmt = x[6:]
addr, n = int(a[0], 16), int(a[1], 0)
d = open(a[2] if len(a) > 2 else "orig/GY2E01/sys/main.dol", "rb").read()
h = struct.unpack(">57I", d[:228])
def rd(ad, sz):
    for i in range(18):
        if h[36+i] and h[18+i] <= ad < h[18+i] + h[36+i]:
            o = h[i] + ad - h[18+i]
            return d[o:o+sz]
    return b"\0" * sz
size = {"w": 4, "h": 2, "b": 1, "f": 4}[fmt]
code = {"w": ">I", "h": ">H", "b": ">B", "f": ">f"}[fmt]
vals = [struct.unpack(code, rd(addr + i*size, size))[0] for i in range(n)]
per = 8 if fmt != "b" else 16
for i in range(0, n, per):
    row = vals[i:i+per]
    if fmt == "f": s = " ".join(f"{v:g}" for v in row)
    elif fmt == "w": s = " ".join(f"{v:08X}" if v > 0xFFFF else f"{v}" for v in row)
    else: s = " ".join(f"{v}" for v in row)
    print(f"{addr + i*size:08X}: {s}")
