#!/usr/bin/env python3
"""List which functions reference which string literals, using dtk's split asm.

Usage: python tools/local/string_xrefs.py [build/GY2E01/asm] > xrefs.tsv
Output columns: function address, function name, string label, string text
"""
import re, sys, glob, os

asm_dir = sys.argv[1] if len(sys.argv) > 1 else "build/GY2E01/asm"
strings = {}  # label -> text
obj_re = re.compile(r"^\.obj (\S+),")
str_re = re.compile(r'^\s+\.(?:string|asciz|ascii) "(.*)"')
for path in sorted(glob.glob(os.path.join(asm_dir, "*.s"))):
    cur = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = obj_re.match(line)
            if m:
                cur = m.group(1)
                continue
            if line.startswith(".endobj"):
                cur = None
                continue
            if cur:
                m = str_re.match(line)
                if m and cur not in strings:
                    strings[cur] = m.group(1)

fn_re = re.compile(r"^\.fn (\S+),")
addr_re = re.compile(r"^/\* ([0-9A-F]{8}) ")
ref_re = re.compile(r"\b(lbl_[0-9A-F]{8}|[A-Za-z_@][\w@$]*)@(?:ha|l|sda21|h)\b")
rows = []
for path in sorted(glob.glob(os.path.join(asm_dir, "*.s"))):
    cur = None; cur_addr = None; seen = set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = fn_re.match(line)
            if m:
                cur = m.group(1); cur_addr = None; seen = set()
                continue
            if line.startswith(".endfn"):
                cur = None
                continue
            if not cur:
                continue
            if cur_addr is None:
                m = addr_re.match(line)
                if m:
                    cur_addr = m.group(1)
            for lbl in ref_re.findall(line):
                if lbl in strings and lbl not in seen:
                    seen.add(lbl)
                    rows.append((cur_addr, cur, lbl, strings[lbl]))
rows.sort()
for r in rows:
    print("\t".join(r))
