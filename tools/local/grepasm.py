#!/usr/bin/env python3
"""grep instructions by regex within an address range, printing function names.
Usage: grepasm.py REGEX [START END]"""
import re, sys
rx = re.compile(sys.argv[1])
lo = sys.argv[2].upper() if len(sys.argv) > 2 else "00000000"
hi = sys.argv[3].upper() if len(sys.argv) > 3 else "FFFFFFFF"
ins_re = re.compile(r'^/\* ([0-9A-F]{8}) [0-9A-F]{8}  (?:[0-9A-F]{2} ){4}\*/\t(.*)$')
import glob, os
fn = None
# ASM_DIR lets the same tool read another game's dtk output
for path in sorted(glob.glob(os.environ.get('ASM_DIR', 'build/GY2E01/asm') + '/*_text.s')):
    for l in open(path, encoding='utf-8', errors='replace'):
        m = re.match(r'\.fn (\S+),', l)
        if m: fn = m.group(1); continue
        m = ins_re.match(l.rstrip('\n'))
        if m and lo <= m.group(1) < hi:
            ins = ' '.join(m.group(2).split())
            if rx.search(ins): print(fn, m.group(1), ins)
