#!/usr/bin/env python3
"""Sanity-check scratch register use at patch sites.

For every patch that uses r12 (directly or through the LOAD/CMPW macros'
default scratch), show any use of r12 in the same function that is not the
compiler's virtual-call idiom (lwz r12,..; lwz r12,..; mtctr r12), so it can
be inspected by hand. Also checks macros that name another scratch register.
"""
import re, glob, sys
ins_re = re.compile(r'^/\* ([0-9A-F]{8}) [0-9A-F]{8}  (?:[0-9A-F]{2} ){4}\*/\t(.*)$')
# function -> [(addr, text)]
funcs = {}; fn = None; addr2fn = {}
for l in open('build/GY2E01/asm/auto_03_80005800_text.s', encoding='utf-8', errors='replace'):
    m = re.match(r'\.fn (\S+),', l)
    if m: fn = m.group(1); funcs[fn] = []; continue
    m = ins_re.match(l.rstrip('\n'))
    if m:
        funcs[fn].append((m.group(1), ' '.join(m.group(2).split())))
        addr2fn[m.group(1)] = fn
patches = []
for p in sorted(glob.glob('mod/patches/*.patch')):
    cur = None
    for l in open(p):
        s = l.strip()
        m = re.match(r'@\s*([0-9A-Fa-f]{8})(?:\+(\d+))?\s*:', s)
        if m: cur = [m.group(1).upper(), int(m.group(2) or 1), []]; patches.append(cur)
        elif s.startswith('@') or s.startswith('#') or not s: continue
        elif cur: cur[2].append(s)
bad = 0
for addr, n, lines in patches:
    f = addr2fn[addr]
    body = funcs[f]
    idx = [i for i, (a, _) in enumerate(body) if a == addr][0]
    replaced = set(a for a, _ in body[idx:idx + n])
    scratch = set()
    for s in lines:
        m = re.match(r'(CMPL?W_SONGS)\s+(\w+)(?:\s*,\s*(-?\w+))?(?:\s*,\s*(\w+))?', s)
        if m: scratch.add(m.group(4) or 'r12')
        m = re.match(r'LOAD_SONGS_R0(?:\s+(-?\w+))?(?:\s*,\s*(\w+))?', s)
        if m: scratch.add(m.group(2) or 'r12')
    for reg in scratch:
        # walk forward from the site: is reg read before it is written?
        verdict = None
        for a, t in body[idx + n:]:
            ops = re.findall(r'\br\d+\b', t)
            mnem = t.split()[0]
            if reg in ops:
                # first operand is the destination for most instructions
                writes = ops[0] == reg and not mnem.startswith(('st', 'cmp', 'b', 'mt'))
                reads = reg in ops[1:] or not writes
                if mnem in ('lwz', 'lbz', 'lhz', 'li', 'lis', 'mr', 'addi', 'lwzx') and ops[0] == reg and reg not in ops[1:]:
                    verdict = 'dead (rewritten at %s)' % a; break
                verdict = 'READ at %s: %s' % (a, t); break
            if mnem in ('blr', 'b'):
                verdict = 'dead (path ends at %s)' % a; break
        uses = [(a, t) for a, t in body if re.search(r'\b%s\b' % reg, t) and a not in replaced]
        nonidiom = [(a, t) for a, t in uses if not re.match(r'(lwz %s, 0x[0-9a-f]+\(r\d+\)|lwz %s, 0x[0-9a-f]+\(%s\)|mtctr %s)$' % (reg, reg, reg, reg), t)]
        flag = (verdict or '').startswith('READ') or nonidiom
        if flag:
            bad += 1
            print(f'{f} @{addr} scratch {reg}: {verdict}; other uses: {nonidiom[:6]}')
print(f'{len(patches)} patches checked, {bad} flagged')
