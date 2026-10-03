#!/usr/bin/env python3
"""Print one function's disassembly from dtk's split asm, annotating string refs.
Usage: python tools/local/dis.py fn_80024070 [more names or addresses...]"""
import re, sys, glob, os
# ASM_DIR lets the same tool read another game's dtk output
asm = sorted(glob.glob(os.environ.get("ASM_DIR", "build/GY2E01/asm") + "/*.s"))
strings = {}
funcs = {}
cur=None
for p in asm:
    lines = open(p, encoding="utf-8", errors="replace").read().split("\n")
    i=0
    while i < len(lines):
        l=lines[i]
        m=re.match(r"\.obj (\S+),", l)
        if m:
            name=m.group(1); j=i+1; body=[]
            while j < len(lines) and not lines[j].startswith(".endobj"):
                body.append(lines[j]); j+=1
            for b in body:
                s=re.match(r'\s+\.(?:string|asciz|ascii) "(.*)"', b)
                if s: strings[name]=s.group(1); break
            i=j
        m=re.match(r"\.fn (\S+),", l)
        if m:
            name=m.group(1); j=i+1; body=[]
            while j < len(lines) and not lines[j].startswith(".endfn"):
                body.append(lines[j]); j+=1
            funcs[name]=body
            i=j
        i+=1
byaddr={}
for n,b in funcs.items():
    for l in b:
        m=re.match(r"/\* ([0-9A-F]{8}) ", l)
        if m: byaddr[m.group(1)]=n; break
for a in sys.argv[1:]:
    n = a if a in funcs else byaddr.get(a.upper().replace("0X",""))
    if n is None: print("not found", a); continue
    print(f"==== {n}")
    for l in funcs[n]:
        l=re.sub(r"/\* ([0-9A-F]{8}) [0-9A-F]{8}  (?:[0-9A-F]{2} ?){4}\*/", r"\1", l)
        refs=[strings[x] for x in re.findall(r"(lbl_[0-9A-F]{8})", l) if x in strings]
        if refs: l += '    # "' + refs[0][:60] + '"'
        print(l)
