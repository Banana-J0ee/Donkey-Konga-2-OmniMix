#!/usr/bin/env python3
"""Build a modified main.dol: patch the split asm, assemble, add new sources, link.

Usage: python tools/local/build_mod.py [--mode fixed|shift] [--no-patches] [-o build/GY2E01/mod/main.dol]

Inputs:  build/GY2E01/asm (from `dtk dol split`), mod/patches/*.patch, mod/src/*.s
Outputs: build/GY2E01/mod/main.dol
"""
import argparse, glob, os, re, subprocess, sys
ap = argparse.ArgumentParser()
ap.add_argument("--version", default="GY2E01")
ap.add_argument("--mode", choices=["fixed", "shift"], default="fixed")
ap.add_argument("--no-patches", action="store_true")
ap.add_argument("--patch-dir", default="mod/patches")
ap.add_argument("-o", "--output")
a = ap.parse_args()
V = a.version
root = f"build/{V}/mod"
out = a.output or f"{root}/main.dol"
asm_dir, obj_dir, src_obj = f"{root}/asm", f"{root}/obj", f"{root}/src_obj"
for d in (asm_dir, obj_dir, src_obj):
    os.makedirs(d, exist_ok=True)
patches = [] if a.no_patches else sorted(glob.glob(f"{a.patch_dir}/*.patch"))
cmd = [sys.executable, "tools/local/apply_patches.py", f"build/{V}/asm", asm_dir] + (["--relocate"] if a.mode == "fixed" else []) + patches
subprocess.run(cmd, check=True)
AS = ["build/binutils/powerpc-eabi-as", "-mgekko", "--strip-local-absolute", "-I", "include", "-I", f"build/{V}/include", "-I", "mod/src"]
AT_RE = re.compile(r'"@([A-Za-z0-9_]+)"')

def assemble(src, obj):
    """Assemble one dtk asm file. GNU ld treats '@' in a symbol name as a version
    separator, so Metrowerks-style "@123" symbols are renamed on the way in."""
    out = []
    for line in open(src, encoding="utf-8", errors="surrogateescape"):
        if ".string" not in line and ".ascii" not in line and ".asciz" not in line:
            line = AT_RE.sub(r"__at_\1", line)
        out.append(line)
    subprocess.run(AS + ["-o", obj, "-"], input="".join(out).encode("utf-8", errors="surrogateescape"), check=True)

for s in sorted(glob.glob(f"{asm_dir}/*.s")):
    o = f"{obj_dir}/{os.path.basename(s)[:-2]}.o"
    if os.path.exists(o) and os.path.getmtime(o) >= os.path.getmtime(s):
        continue
    assemble(s, o)
extra = []
CC = [os.environ.get("CLANG", "clang"), "-target", "powerpc-unknown-eabi", "-mcpu=750", "-msoft-float", "-O2",
      "-ffreestanding", "-fno-pic", "-fno-builtin", "-fno-asynchronous-unwind-tables", "-fno-common",
      "-Wall", "-Wextra", "-Werror=implicit-function-declaration", "-I", "mod/src"]
if not a.no_patches and a.patch_dir == "mod/patches":
    for s in sorted(glob.glob("mod/src/*.s")):
        o = f"{src_obj}/{os.path.basename(s)[:-2]}.o"
        subprocess.run(AS + ["-o", o, s], check=True)
        extra.append(o)
    for s in sorted(glob.glob("mod/src/*.c")):
        o = f"{src_obj}/{os.path.basename(s)[:-2]}.o"
        # *_fp.c does real floating-point work and is compiled for the FPU; its functions are only
        # entered at ordinary call sites, never from the float-preserving wrappers
        cc = [a for a in CC if a != "-msoft-float"] if s.endswith("_fp.c") else CC
        subprocess.run(cc + ["-c", s, "-o", o], check=True)
        extra.append(o)
cmd = [sys.executable, "tools/local/gnu_link.py", "--version", V, "--obj-dir", obj_dir, "--mode", a.mode, "-o", out]
if extra:
    cmd += ["--extra"] + extra
subprocess.run(cmd, check=True)
