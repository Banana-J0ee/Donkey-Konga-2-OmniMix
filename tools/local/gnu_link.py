#!/usr/bin/env python3
"""Link dtk's split objects with GNU ld instead of mwldeppc and emit a DOL.

This reproduces the Metrowerks linker's layout and its generated tables
(_rom_copy_info, _bss_init_info, _eti_init_info) in a GNU ld script, so the
project can be relinked (and modified) without the proprietary toolchain.

Usage: python tools/local/gnu_link.py [--obj-dir build/GY2E01/obj] [--extra a.o b.o] [-o build/GY2E01/gnu/main.dol]
"""
import argparse, os, re, subprocess, sys, hashlib, json

ap = argparse.ArgumentParser()
ap.add_argument("--version", default="GY2E01")
ap.add_argument("--obj-dir")
ap.add_argument("--extra", nargs="*", default=[], help="additional objects, linked at the end of each section")
ap.add_argument("--replace", nargs="*", default=[], help="objects that replace a split object of the same basename")
ap.add_argument("-o", "--output")
ap.add_argument("--mode", choices=["shift", "fixed"], default="shift",
                help="shift: new code/data is appended to the game's own sections (later addresses move). "
                     "fixed: nothing in the original image moves; new code/data goes in extra sections after .sdata2")
ap.add_argument("--binutils", default="build/binutils")
ap.add_argument("--dtk", default="build/tools/dtk")
args = ap.parse_args()
V = args.version
obj_dir = args.obj_dir or f"build/{V}/obj"
out = args.output or f"build/{V}/gnu/main.dol"
os.makedirs(os.path.dirname(out), exist_ok=True)
BU = args.binutils

# symbol name -> (section, address) from symbols.txt
sym_addr = {}
for l in open(f"config/{V}/symbols.txt"):
    m = re.match(r"(\S+) = (\S+):0x([0-9A-Fa-f]+);", l)
    if m:
        sym_addr[m.group(1)] = (m.group(2), int(m.group(3), 16))

SECTIONS = [  # name, alignment (from the original LCF)
    (".init", 4), ("extab", 4), ("extabindex", 0x20), (".text", 0x10), (".ctors", 0x20),
    (".dtors", 0x20), (".rodata", 0x20), (".data", 4), (".bss", 8), (".sdata", 0x10),
    (".sbss", 0x10), (".sdata2", 8),
]
names = [s for s, _ in SECTIONS]

# Work out where each object's sections originally lived, to recover link order.
replace = {os.path.basename(p): p for p in args.replace}
objs = sorted(f for f in os.listdir(obj_dir) if f.endswith(".o"))
placement = {s: [] for s in names}
for f in objs:
    path = os.path.join(obj_dir, f)
    t = subprocess.run([f"{BU}/powerpc-eabi-objdump", "-t", path], capture_output=True, text=True, check=True).stdout
    starts = {}
    for l in t.splitlines():
        m = re.match(r"([0-9a-f]{8}) (.{7}) (\S+)\s+([0-9a-f]{8}) (?:0x\S+ |\.hidden )?(\S+)$", l)
        if not m:
            continue
        val, flags, sec, _, name = m.groups()
        if name.startswith("__at_"):
            name = "@" + name[5:]
        if sec in names and name in sym_addr and sym_addr[name][0] == sec:
            a = sym_addr[name][1] - int(val, 16)
            starts[sec] = min(starts.get(sec, a), a)
    # Sections with no named symbol (e.g. a lone .dtors entry) go after the rest.
    hdr = subprocess.run([f"{BU}/powerpc-eabi-objdump", "-h", path], capture_output=True, text=True, check=True).stdout
    for m in re.finditer(r"^\s+\d+ (\S+)\s+([0-9a-f]{8}) ", hdr, re.M):
        if m.group(1) in names and int(m.group(2), 16) and m.group(1) not in starts:
            starts[m.group(1)] = 0xFFFFFFFF
    for sec, a in starts.items():
        placement[sec].append((a, replace.get(f, path)))
for sec in names:
    placement[sec].sort()

def inputs(sec, indent="        "):
    lines = []
    for a, p in placement[sec]:
        if sec == ".text" and a == ETI_START:
            lines.append(f"{indent}_eti_code_start = .;")
        if sec == ".text" and a == ETI_END:
            lines.append(f"{indent}_eti_code_end = .;")
        lines.append(f"{indent}\"{p}\"({sec})")
    if args.mode == "shift":
        if sec == ".text":
            lines.append(f"{indent}*(.modtext)")
        for p in args.extra:
            lines.append(f"{indent}\"{p}\"({sec} {sec}.*)")
    return "\n".join(lines)

# The exception-table code range is the run of small per-function runtime objects.
ETI_START = sym_addr["fn_800CF278"][1]
ETI_END = 0x800D16D8
assert any(a == ETI_END for a, _ in placement[".text"]), "eti end marker object missing"

copy_secs = [".init", "extab", "extabindex", ".text", ".ctors", ".dtors", ".rodata", ".data", ".sdata", ".sdata2"]
def cname(s): return s.strip(".")
rom_copy = "\n".join(
    f"        LONG(_f_{cname(s)}); LONG(_f_{cname(s)}); LONG(_sz_{cname(s)});" for s in copy_secs)

script = ["OUTPUT_FORMAT(\"elf32-powerpc\")", "OUTPUT_ARCH(powerpc:common)", "ENTRY(__start)", "SECTIONS", "{", "    . = 0x80003100;"]
for sec, align in SECTIONS:
    c = cname(sec)
    typ = " (NOLOAD)" if sec in (".bss", ".sbss") else ""
    script.append(f"    . = ALIGN({hex(align)});")
    script.append(f"    _f_{c} = .;")
    script.append(f"    {sec}{typ} : SUBALIGN(1)")
    script.append("    {")
    script.append(inputs(sec))
    if sec == ".init":
        script.append("        _rom_copy_info = .;")
        script.append(rom_copy)
        script.append("        LONG(0); LONG(0); LONG(0);")
        script.append("        _bss_init_info = .;")
        script.append("        LONG(_f_bss); LONG(_sz_bss); LONG(_f_sbss); LONG(_sz_sbss); LONG(0); LONG(0);")
        script.append("        _sz_init = . - _f_init;")
    elif sec == "extabindex":
        script.append("        _eti_init_info = .;")
        script.append("        LONG(_f_extabindex); LONG(_eti_init_info); LONG(_eti_code_start); LONG(_eti_code_end - _eti_code_start);")
        script.append("        LONG(0); LONG(0); LONG(0); LONG(0);")
        script.append("        _sz_extabindex = . - _f_extabindex;")
    else:
        # mwldeppc null-terminates the constructor/destructor lists.
        if sec == ".ctors":
            script.append("        LONG(0);")
        elif sec == ".dtors":
            script.append("        LONG(0);")
        script.append(f"        _sz_{c} = . - _f_{c};")
    script.append("    }")
if args.mode == "fixed":
    extra = " ".join(f'"{p}"' for p in args.extra)
    script += [
        "    . = ALIGN(0x20);",
        "    .modtext :",
        "    {",
        "        *(.modtext)",
    ] + [f'        "{p}"(.init .text .text.*)' for p in args.extra] + [
        "    }",
        "    . = ALIGN(0x20);",
        "    .moddata :",
        "    {",
    ] + [f'        "{p}"(.bss .bss.* .sbss .sbss.* COMMON)' for p in args.extra] + [
        f'        "{p}"(.rodata .rodata.* .data .data.* .sdata .sdata.* .sdata2 .sdata2.*)' for p in args.extra] + [
        "        LONG(0);",
        "    }",
        "    . = ALIGN(0x20);",
        "    _mod_end = .;",
    ]
else:
    script += ["    _mod_end = _f_sdata2 + _sz_sdata2;"]
script += [
    "    _ctors = _f_ctors;",
    "    _dtors = _f_dtors;",
    "    _SDA_BASE_ = _f_sdata + 0x8000;",
    "    _SDA2_BASE_ = _f_sdata2 + 0x8000;",
    "    _stack_end = _mod_end;",
    "    _stack_addr = (_stack_end + 0x10000 + 0x7) & ~0x7;",
    "    _db_stack_addr = (_stack_addr + 0x2000);",
    "    _db_stack_end = _stack_addr;",
    "    __ArenaLo = (_db_stack_addr + 0x1f) & ~0x1f;",
    "    __ArenaHi = 0x81700000;",
    "    /DISCARD/ : { *(.comment) *(.note.split) *(.note.*) *(.gnu.attributes) *(.PPC.EMB.apuinfo) *(.llvm_addrsig) *(.eh_frame) }",
    "}",
]
ld_path = os.path.splitext(out)[0] + ".ld"
open(ld_path, "w").write("\n".join(script) + "\n")
elf = os.path.splitext(out)[0] + ".elf"
r = subprocess.run([f"{BU}/powerpc-eabi-ld", "-T", ld_path, "-o", elf, "-Map", os.path.splitext(out)[0] + ".map", "--no-warn-rwx-segments"], capture_output=True, text=True)
sys.stderr.write(r.stdout + r.stderr)
if r.returncode:
    sys.exit(r.returncode)
subprocess.run([args.dtk, "elf2dol", elf, out], check=True)
h = hashlib.sha1(open(out, "rb").read()).hexdigest()
want = open(f"config/{V}/build.sha1").read().split()[0]
print(f"{out}: {h}  {'MATCHES original' if h == want else 'differs from original (' + want + ')'}")
