#!/usr/bin/env python3
"""Apply instruction-level patches to dtk's split asm.

Patch files (mod/patches/*.patch) look like:

    # comment
    @ 80007708: cmpwi r3, 0x21
        lis r12, gNumSongs@ha
        lwz r12, gNumSongs@l(r12)
        cmpw r3, r12

Each `@ ADDRESS: <original instruction>` block replaces that one instruction
with the lines that follow (none = delete it). `@ ADDRESS+N: ...` replaces N
consecutive instructions (the text after the colon must match the first one).
The original text is checked, so a patch can never land on the wrong build.

Usage: apply_patches.py SRC_ASM_DIR OUT_ASM_DIR [--relocate] PATCH...

With --relocate, every patched function is moved into a new `.modtext`
section and its old location is padded to its original size, so no existing
address in the game changes (see gnu_link.py --mode fixed).
"""
import os, re, sys, glob

renames = {}  # function name -> new name for its definition (references keep the old name)

def parse_patches(paths):
    patches = {}  # addr -> (count, expected, lines, source)
    for p in paths:
        cur = None
        for n, raw in enumerate(open(p, encoding="utf-8"), 1):
            line = raw.rstrip("\n")
            s = line.strip()
            if s.startswith("@rename"):
                parts = s.split()
                if len(parts) != 3:
                    sys.exit(f"{p}:{n}: usage: @rename OLD_FUNCTION NEW_NAME")
                renames[parts[1]] = parts[2]
                cur = None
                continue
            if s.startswith("@"):
                m = re.match(r"@\s*([0-9A-Fa-f]{8})(?:\+(\d+))?\s*:\s*(.*)$", s)
                if not m:
                    sys.exit(f"{p}:{n}: bad patch header: {s}")
                addr = m.group(1).upper()
                if addr in patches:
                    sys.exit(f"{p}:{n}: {addr} patched twice")
                cur = [int(m.group(2) or 1), " ".join(m.group(3).split()), [], f"{p}:{n}"]
                patches[addr] = cur
            elif not s or s.startswith("#"):
                continue
            elif cur is None:
                sys.exit(f"{p}:{n}: text before first @ header")
            else:
                cur[2].append("\t" + s)
    return patches

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    relocate = "--relocate" in sys.argv
    src, out, patch_files = args[0], args[1], args[2:]
    patches = parse_patches(patch_files)
    sym_size = {}
    for l in open(os.environ.get("SYMBOLS", "config/GY2E01/symbols.txt")):
        m = re.match(r"(\S+) = \S+:0x[0-9A-Fa-f]+; // type:function size:0x([0-9A-Fa-f]+)", l)
        if m:
            sym_size[m.group(1)] = int(m.group(2), 16)
    os.makedirs(out, exist_ok=True)
    ins_re = re.compile(r"^/\* ([0-9A-F]{8}) [0-9A-F]{8}  (?:[0-9A-F]{2} ){4}\*/\t(.*)$")

    # dtk writes jump-table entries (and any other pointer into the middle of a
    # function) as `function+0xOFFSET`. That offset goes stale as soon as a
    # patch changes the size of the code before it, so for every patched
    # function such references are turned into real labels.
    files = sorted(glob.glob(os.path.join(src, "*.s")))
    fn_of_addr = {}
    fn_start = {}
    for path in files:
        cur = None
        for l in open(path, encoding="utf-8", errors="surrogateescape"):
            m = re.match(r"\.fn (\S+), ", l)
            if m:
                cur = m.group(1)
                continue
            if l.startswith(".endfn"):
                cur = None
                continue
            if cur:
                m = ins_re.match(l.rstrip("\n"))
                if m:
                    fn_of_addr[m.group(1)] = cur
                    fn_start.setdefault(cur, int(m.group(1), 16))
    patched_fns = set()
    for addr in patches:
        if addr not in fn_of_addr:
            sys.exit(f"{patches[addr][3]}: address {addr} is not an instruction in any function")
        patched_fns.add(fn_of_addr[addr])
    ref_re = re.compile(r"\b([A-Za-z_][A-Za-z_0-9]*)\+0x([0-9A-Fa-f]+)\b")
    mid_labels = {}  # absolute address (hex string) -> label name
    for path in files:
        for l in open(path, encoding="utf-8", errors="surrogateescape"):
            for name, off in ref_re.findall(l):
                if name in patched_fns:
                    a = "%08X" % (fn_start[name] + int(off, 16))
                    mid_labels[a] = "mid_" + a

    def fix_refs(line):
        def sub(m):
            name, off = m.group(1), m.group(2)
            if name in patched_fns:
                return mid_labels["%08X" % (fn_start[name] + int(off, 16))]
            return m.group(0)
        return ref_re.sub(sub, line)
    placed = set()
    used = set()
    moved = []
    renamed = set()
    for path in files:
        dst = os.path.join(out, os.path.basename(path))
        lines = open(path, encoding="utf-8", errors="surrogateescape").read().split("\n")
        if mid_labels:
            lines = [fix_refs(l) if "+0x" in l else l for l in lines]
        # Which functions in this file are touched?
        touched = False
        res = []
        i = 0
        while i < len(lines):
            l = lines[i]
            m = re.match(r"\.fn (\S+), (\w+)", l)
            if not m:
                res.append(l); i += 1; continue
            name, vis = m.group(1), m.group(2)
            if name in renames:
                # Rename only the definition: every existing reference now binds to
                # whatever the mod defines under the original name.
                j = i + 1
                while not lines[j].startswith(".endfn"):
                    j += 1
                new = renames[name]
                res.append(f".fn {new}, global")
                res.extend(lines[i + 1:j])
                res.append(f".endfn {new}")
                renamed.add(name)
                touched = True
                i = j + 1
                continue
            j = i + 1
            while not lines[j].startswith(".endfn"):
                j += 1
            body = lines[i + 1:j]
            new_body, hit, skip, n_ins = [], False, 0, 0
            for b in body:
                mi = ins_re.match(b)
                if mi:
                    n_ins += 1
                if skip:
                    if mi:
                        if mi.group(1) in mid_labels:
                            sys.exit(f"{mid_labels[mi.group(1)]}: a jump-table target lies inside a replaced range")
                        skip -= 1
                        continue
                if mi and mi.group(1) in mid_labels:
                    lab = mid_labels[mi.group(1)]
                    new_body.append(f".global {lab}")
                    new_body.append(f"{lab}:")
                    placed.add(mi.group(1))
                if mi and mi.group(1) in patches:
                    cnt, expected, repl, where = patches[mi.group(1)]
                    actual = " ".join(mi.group(2).split())
                    if actual != expected:
                        sys.exit(f"{where}: expected `{expected}` at {mi.group(1)}, found `{actual}`")
                    used.add(mi.group(1))
                    hit = True
                    new_body.append(f"# patched {mi.group(1)}: {actual}")
                    new_body.extend(repl)
                    skip = cnt - 1
                    continue
                new_body.append(b)
            if not hit:
                res.extend(lines[i:j + 1]); i = j + 1; continue
            touched = True
            if relocate:
                size = sym_size.get(name)
                if size is None:
                    sys.exit(f"no size for {name} in symbols.txt")
                moved.append(name)
                res.append(f"# {name} relocated to .modtext by apply_patches.py; original size {size:#x}")
                res.append(f"\tb {name}")
                res.append(f"\t.space {size - 4:#x}")
                res.append('.pushsection .modtext, "ax"')
                res.append(".balign 4")
                res.append(l)
                res.extend(new_body)
                res.append(lines[j])
                res.append(".popsection")
            else:
                res.append(l); res.extend(new_body); res.append(lines[j])
            i = j + 1
        if touched:
            # make the mod's macros available to patched code
            for k, l in enumerate(res):
                if l.startswith('.include "macros.inc"'):
                    res.insert(k + 1, '.include "mod_macros.inc"')
                    break
        text = "\n".join(res) if touched else "\n".join(lines)
        # Only rewrite files whose content changed, so unchanged objects are not reassembled
        # and changed ones always get a fresh timestamp.
        if not os.path.exists(dst) or open(dst, encoding="utf-8", errors="surrogateescape").read() != text:
            open(dst, "w", encoding="utf-8", errors="surrogateescape").write(text)
    missing = sorted(set(patches) - used)
    if missing:
        sys.exit("patch addresses not found in any function: " + ", ".join(missing))
    missing = sorted(set(mid_labels) - placed)
    if missing:
        sys.exit("mid-function labels not placed: " + ", ".join(missing))
    missing = sorted(set(renames) - renamed)
    if missing:
        sys.exit("@rename functions not found: " + ", ".join(missing))
    print(f"applied {len(used)} patches, {len(renamed)} renames, {len(mid_labels)} jump-table labels" + (f", relocated {len(moved)} functions" if relocate else ""))

main()
