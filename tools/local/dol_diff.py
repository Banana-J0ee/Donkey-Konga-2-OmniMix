#!/usr/bin/env python3
"""Compare two DOL files section by section. Usage: dol_diff.py a.dol b.dol"""
import struct, sys
def load(p):
    d=open(p,'rb').read()
    h=struct.unpack('>57I',d[:228])
    secs=[(h[18+i],h[i],h[36+i]) for i in range(18) if h[36+i]]
    return d,sorted(secs),h[54:57]
a,sa,ba=load(sys.argv[1]); b,sb,bb=load(sys.argv[2])
print("size",len(a),len(b),"bss/entry",[hex(x) for x in ba],[hex(x) for x in bb])
tot=0
for x,y in zip(sa,sb):
    if x!=y: print("header differs",[hex(v) for v in x],[hex(v) for v in y])
for addr,off,size in sa:
    m=[t for t in sb if t[0]==addr]
    if not m: print('missing',hex(addr)); continue
    _,off2,size2=m[0]
    n=min(size,size2); diffs=[i for i in range(0,n,4) if a[off+i:off+i+4]!=b[off2+i:off2+i+4]]
    tot+=len(diffs)
    if diffs or size!=size2:
        print(hex(addr),hex(size),hex(size2),'diff words',len(diffs))
        for i in diffs[:12]: print('   ',hex(addr+i),a[off+i:off+i+4].hex(),b[off2+i:off2+i+4].hex())
print("total differing words:",tot, "identical" if a==b else "")
