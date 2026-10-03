#!/usr/bin/env python3
"""A small PowerPC (Gekko subset) interpreter for testing game and mod code
off-console.

It runs code straight out of a linked ELF: enough integer, branch and basic
floating-point instructions for compiler-generated code. There is no hardware
emulation; functions that need the OS, the heap or the disc are replaced with
Python hooks by the test that uses this module.

    emu = Emu("build/GY2E01/mod/main.elf")
    emu.hook("fn_800845BC", lambda e: e.ret(e.malloc(e.r[3])))
    value = emu.call("mod_Rand", 10)
"""
import struct


class EmuError(Exception):
    pass


def s32(x):
    x &= 0xFFFFFFFF
    return x - 0x100000000 if x & 0x80000000 else x


def sext(x, bits):
    x &= (1 << bits) - 1
    return x - (1 << bits) if x >> (bits - 1) else x


def mask(mb, me):
    m = 0
    i = mb
    while True:
        m |= 1 << (31 - i)
        if i == me:
            break
        i = (i + 1) & 31
    return m


def rotl(x, n):
    n &= 31
    x &= 0xFFFFFFFF
    return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF if n else x


RETURN_MAGIC = 0xDEAD0000
PAGE = 0x1000


class Emu:
    def __init__(self, elf_path, sda_from_elf=True):
        self.pages = {}
        self.r = [0] * 32
        self.f = [0.0] * 32
        self.pc = 0
        self.lr = 0
        self.ctr = 0
        self.cr = 0
        self.ca = 0
        self.hooks = {}
        self.symbols = {}
        self.addr_names = {}
        self.heap = 0x81000000
        self.steps = 0
        self.trace = False
        # Optional callback(emu, target_address) -> True to skip a call (the
        # callback is then responsible for r3); used to stub and record callees.
        self.on_call = None
        # When set, addresses outside main RAM read as zero instead of raising
        # (tests poke at half-constructed objects whose pointers are null).
        self.allow_wild = False
        self.load_elf(elf_path)
        self.r[1] = 0x817F0000
        if sda_from_elf:
            self.r[13] = self.symbols.get("_SDA_BASE_", 0)
            self.r[2] = self.symbols.get("_SDA2_BASE_", 0)

    # ---- memory -----------------------------------------------------------
    def _page(self, addr):
        k = addr >> 12
        p = self.pages.get(k)
        if p is None:
            if not (0x80000000 <= addr < 0x81800000) and not self.allow_wild:
                raise EmuError(f"access to unmapped address {addr:#010x} at pc {self.pc:#010x}")
            p = self.pages[k] = bytearray(PAGE)
        return p

    def read(self, addr, n):
        addr &= 0xFFFFFFFF
        out = bytearray()
        while n:
            p = self._page(addr)
            o = addr & 0xFFF
            c = min(n, PAGE - o)
            out += p[o:o + c]
            addr += c
            n -= c
        return bytes(out)

    def write(self, addr, data):
        addr &= 0xFFFFFFFF
        i = 0
        n = len(data)
        while i < n:
            p = self._page(addr)
            o = addr & 0xFFF
            c = min(n - i, PAGE - o)
            p[o:o + c] = data[i:i + c]
            addr += c
            i += c

    def r8(self, a): return self.read(a, 1)[0]
    def r16(self, a): return struct.unpack(">H", self.read(a, 2))[0]
    def r32(self, a): return struct.unpack(">I", self.read(a, 4))[0]
    def w8(self, a, v): self.write(a, bytes([v & 0xFF]))
    def w16(self, a, v): self.write(a, struct.pack(">H", v & 0xFFFF))
    def w32(self, a, v): self.write(a, struct.pack(">I", v & 0xFFFFFFFF))

    def cstr(self, a):
        out = bytearray()
        while True:
            b = self.r8(a)
            if not b:
                return out.decode("latin-1")
            out.append(b)
            a += 1

    def malloc(self, n):
        a = self.heap
        self.heap = (self.heap + n + 0x1F) & ~0x1F
        return a

    def put_cstr(self, s):
        b = s.encode("latin-1") + b"\0" if isinstance(s, str) else bytes(s) + b"\0"
        a = self.malloc(len(b))
        self.write(a, b)
        return a

    # ---- ELF --------------------------------------------------------------
    def load_elf(self, path):
        d = open(path, "rb").read()
        assert d[:4] == b"\x7fELF" and d[4] == 1 and d[5] == 2, "expected 32-bit big-endian ELF"
        shoff, = struct.unpack(">I", d[0x20:0x24])
        shentsize, shnum, shstrndx = struct.unpack(">HHH", d[0x2E:0x34])
        secs = []
        for i in range(shnum):
            name, typ, flags, addr, off, size, link, info, align, entsize = struct.unpack(
                ">10I", d[shoff + i * shentsize: shoff + i * shentsize + 40])
            secs.append((name, typ, flags, addr, off, size, link, entsize))
        for name, typ, flags, addr, off, size, link, entsize in secs:
            if flags & 2 and typ == 1 and size:  # SHF_ALLOC, PROGBITS
                self.write(addr, d[off:off + size])
        for name, typ, flags, addr, off, size, link, entsize in secs:
            if typ == 2:  # SYMTAB
                stroff = secs[link][4]
                for j in range(size // 16):
                    nm, val, sz, info, other, shndx = struct.unpack(">IIIBBH", d[off + j * 16: off + j * 16 + 16])
                    if nm and shndx:
                        end = d.index(b"\0", stroff + nm)
                        s = d[stroff + nm:end].decode("latin-1")
                        self.symbols[s] = val
                        if (info & 0xF) in (0, 2):  # functions and untyped labels (e.g. _savegpr_25)
                            if val not in self.addr_names or (info & 0xF) == 2:
                                self.addr_names[val] = s

    def sym(self, name):
        if isinstance(name, int):
            return name
        if name not in self.symbols:
            raise EmuError(f"no symbol {name}")
        return self.symbols[name]

    # ---- hooks and calls -----------------------------------------------------
    def hook(self, name, fn):
        self.hooks[self.sym(name)] = fn

    def ret(self, value=None):
        if value is not None:
            self.r[3] = value & 0xFFFFFFFF
        self.pc = self.lr

    def call(self, name, *args, fargs=(), max_steps=20_000_000):
        saved = (list(self.r), self.lr, self.pc, self.ctr, self.cr)
        for i, a in enumerate(args):
            self.r[3 + i] = a & 0xFFFFFFFF
        for i, a in enumerate(fargs):
            self.f[1 + i] = float(a)
        self.lr = RETURN_MAGIC
        self.pc = self.sym(name)
        n = 0
        while self.pc != RETURN_MAGIC:
            self.step()
            n += 1
            if n > max_steps:
                raise EmuError(f"step limit exceeded in {name}, pc {self.pc:#010x}")
        result = self.r[3]
        # restore callee-independent state the way a caller would see it
        r, self.lr, self.pc, self.ctr, _ = saved
        for i in list(range(1, 3)) + list(range(13, 32)):
            if self.r[i] != r[i]:
                raise EmuError(f"{name} did not preserve r{i}: {r[i]:#x} -> {self.r[i]:#x}")
        return result

    # ---- condition register ------------------------------------------------------
    def set_cr(self, field, lt, gt, eq, so=0):
        v = (lt << 3) | (gt << 2) | (eq << 1) | so
        sh = (7 - field) * 4
        self.cr = (self.cr & ~(0xF << sh)) | (v << sh)

    def cr0(self, value):
        v = s32(value)
        self.set_cr(0, int(v < 0), int(v > 0), int(v == 0))

    def crbit(self, i):
        return (self.cr >> (31 - i)) & 1

    # ---- execution ----------------------------------------------------------------
    def step(self):
        pc = self.pc
        h = self.hooks.get(pc)
        if h is not None:
            h(self)
            return
        w = self.r32(pc)
        self.steps += 1
        op = w >> 26
        rd = (w >> 21) & 31
        ra = (w >> 16) & 31
        rb = (w >> 11) & 31
        simm = sext(w, 16)
        uimm = w & 0xFFFF
        r = self.r
        npc = pc + 4
        M = 0xFFFFFFFF

        if op == 14:  # addi
            r[rd] = ((r[ra] if ra else 0) + simm) & M
        elif op == 15:  # addis
            r[rd] = ((r[ra] if ra else 0) + (simm << 16)) & M
        elif op == 32 or op == 33:  # lwz/lwzu
            ea = ((r[ra] if (ra or op == 33) else 0) + simm) & M
            r[rd] = self.r32(ea)
            if op == 33: r[ra] = ea
        elif op == 36 or op == 37:  # stw/stwu
            ea = ((r[ra] if (ra or op == 37) else 0) + simm) & M
            self.w32(ea, r[rd])
            if op == 37: r[ra] = ea
        elif op == 34 or op == 35:  # lbz/lbzu
            ea = ((r[ra] if (ra or op == 35) else 0) + simm) & M
            r[rd] = self.r8(ea)
            if op == 35: r[ra] = ea
        elif op == 38 or op == 39:  # stb/stbu
            ea = ((r[ra] if (ra or op == 39) else 0) + simm) & M
            self.w8(ea, r[rd])
            if op == 39: r[ra] = ea
        elif op == 40 or op == 41:  # lhz/lhzu
            ea = ((r[ra] if (ra or op == 41) else 0) + simm) & M
            r[rd] = self.r16(ea)
            if op == 41: r[ra] = ea
        elif op == 42:  # lha
            ea = ((r[ra] if ra else 0) + simm) & M
            r[rd] = sext(self.r16(ea), 16) & M
        elif op == 44 or op == 45:  # sth/sthu
            ea = ((r[ra] if (ra or op == 45) else 0) + simm) & M
            self.w16(ea, r[rd])
            if op == 45: r[ra] = ea
        elif op == 46:  # lmw
            ea = ((r[ra] if ra else 0) + simm) & M
            for i in range(rd, 32):
                r[i] = self.r32(ea); ea += 4
        elif op == 47:  # stmw
            ea = ((r[ra] if ra else 0) + simm) & M
            for i in range(rd, 32):
                self.w32(ea, r[i]); ea += 4
        elif op == 18:  # b / bl
            li = sext(w & 0x03FFFFFC, 26)
            tgt = (li if w & 2 else pc + li) & M
            if w & 1:
                if self.on_call and self.on_call(self, tgt):
                    tgt = npc
                else:
                    self.lr = npc
            npc = tgt
        elif op == 16:  # bc
            bo, bi = rd, ra
            ok = self._cond(bo, bi)
            if w & 1: self.lr = npc
            if ok:
                bd = sext(w & 0xFFFC, 16)
                npc = (bd if w & 2 else pc + bd) & M
        elif op == 19:
            xo = (w >> 1) & 0x3FF
            if xo == 16:  # bclr
                ok = self._cond(rd, ra)
                tgt = self.lr
                if w & 1: self.lr = npc
                if ok: npc = tgt & ~3
            elif xo == 528:  # bcctr
                ok = self._cond(rd | 4, ra)
                if ok:
                    tgt = self.ctr & ~3
                    if w & 1:
                        if self.on_call and self.on_call(self, tgt):
                            tgt = npc
                        else:
                            self.lr = npc
                    npc = tgt
                elif w & 1:
                    self.lr = npc
            elif xo in (193, 289, 449, 257, 33, 129, 225, 417):  # cr logic
                a, b = self.crbit(ra), self.crbit(rb)
                v = {193: a ^ b, 289: 1 - (a ^ b), 449: a | b, 257: a & b, 33: 1 - (a | b),
                     129: a & (1 - b), 225: 1 - (a & b), 417: a | (1 - b)}[xo]
                self.cr = (self.cr & ~(1 << (31 - rd))) | (v << (31 - rd))
            else:
                raise EmuError(f"op19 xo {xo} at {pc:#x}")
        elif op == 11:  # cmpi
            a, b = s32(r[ra]), simm
            self.set_cr(rd >> 2, int(a < b), int(a > b), int(a == b))
        elif op == 10:  # cmpli
            a, b = r[ra], uimm
            self.set_cr(rd >> 2, int(a < b), int(a > b), int(a == b))
        elif op == 7:  # mulli
            r[rd] = (s32(r[ra]) * simm) & M
        elif op == 8:  # subfic
            v = ((~r[ra]) & M) + (simm & M) + 1
            r[rd] = v & M
            self.ca = v >> 32
        elif op == 12 or op == 13:  # addic / addic.
            v = r[ra] + (simm & M)
            self.ca = v >> 32
            r[rd] = v & M
            if op == 13: self.cr0(r[rd])
        elif op == 24: r[ra] = r[rd] | uimm
        elif op == 25: r[ra] = r[rd] | (uimm << 16)
        elif op == 26: r[ra] = r[rd] ^ uimm
        elif op == 27: r[ra] = r[rd] ^ (uimm << 16)
        elif op == 28:
            r[ra] = r[rd] & uimm; self.cr0(r[ra])
        elif op == 29:
            r[ra] = r[rd] & (uimm << 16); self.cr0(r[ra])
        elif op == 21:  # rlwinm
            sh, mb, me = rb, (w >> 6) & 31, (w >> 1) & 31
            r[ra] = rotl(r[rd], sh) & mask(mb, me)
            if w & 1: self.cr0(r[ra])
        elif op == 20:  # rlwimi
            sh, mb, me = rb, (w >> 6) & 31, (w >> 1) & 31
            m = mask(mb, me)
            r[ra] = (rotl(r[rd], sh) & m) | (r[ra] & ~m & M)
            if w & 1: self.cr0(r[ra])
        elif op == 23:  # rlwnm
            mb, me = (w >> 6) & 31, (w >> 1) & 31
            r[ra] = rotl(r[rd], r[rb] & 31) & mask(mb, me)
            if w & 1: self.cr0(r[ra])
        elif op == 31:
            self._op31(w, rd, ra, rb)
        elif op in (48, 49, 50, 51, 52, 53, 54, 55):  # lfs lfsu lfd lfdu stfs stfsu stfd stfdu
            upd = op & 1
            ea = ((r[ra] if (ra or upd) else 0) + simm) & M
            if op in (48, 49): self.f[rd] = struct.unpack(">f", self.read(ea, 4))[0]
            elif op in (50, 51): self.f[rd] = struct.unpack(">d", self.read(ea, 8))[0]
            elif op in (52, 53): self.write(ea, struct.pack(">f", self._single(self.f[rd])))
            else: self.write(ea, struct.pack(">d", self.f[rd]))
            if upd: r[ra] = ea
        elif op == 60 or op == 56:  # psq_st / psq_l: only the prologue/epilogue form (save an FPR)
            ea = ((r[ra] if ra else 0) + sext(w, 12)) & M
            if op == 60: self.write(ea, struct.pack(">d", self.f[rd]))
            else: self.f[rd] = struct.unpack(">d", self.read(ea, 8))[0]
        elif op == 59 or op == 63:
            self._fp(w, op, rd, ra, rb)
        else:
            raise EmuError(f"unimplemented opcode {op} ({w:08x}) at {pc:#010x}")
        self.pc = npc

    @staticmethod
    def _single(x):
        try:
            return struct.unpack(">f", struct.pack(">f", x))[0]
        except OverflowError:
            return float("inf") if x > 0 else float("-inf")

    def _cond(self, bo, bi):
        ok = True
        if not (bo & 4):
            self.ctr = (self.ctr - 1) & 0xFFFFFFFF
            ok = (self.ctr != 0) != bool(bo & 2)
        if ok and not (bo & 16):
            ok = self.crbit(bi) == ((bo >> 3) & 1)
        return ok

    def _op31(self, w, rd, ra, rb):
        r = self.r
        M = 0xFFFFFFFF
        xo = (w >> 1) & 0x3FF
        rc = w & 1
        a, b = r[ra], r[rb]
        res = None
        target = rd
        if xo == 0:
            x, y = s32(a), s32(b); self.set_cr(rd >> 2, int(x < y), int(x > y), int(x == y)); return
        if xo == 32:
            self.set_cr(rd >> 2, int(a < b), int(a > b), int(a == b)); return
        if xo == 266: res = a + b
        elif xo == 40: res = b - a
        elif xo == 8:
            res = b - a; self.ca = int(b >= a)
        elif xo == 10:
            res = a + b; self.ca = res >> 32
        elif xo == 138:
            res = a + b + self.ca; self.ca = res >> 32
        elif xo == 136:
            res = (~a & M) + b + self.ca; self.ca = res >> 32
        elif xo == 202:
            res = a + self.ca; self.ca = res >> 32
        elif xo == 200:
            res = (~a & M) + self.ca; self.ca = res >> 32
        elif xo == 234:
            res = a + self.ca + M; self.ca = res >> 32
        elif xo == 104: res = -s32(a)
        elif xo == 235: res = s32(a) * s32(b)
        elif xo == 75: res = (s32(a) * s32(b)) >> 32
        elif xo == 11: res = (a * b) >> 32
        elif xo == 491:
            x, y = s32(a), s32(b)
            if y == 0:
                res = 0
            else:
                res = abs(x) // abs(y)
                if (x < 0) != (y < 0):
                    res = -res
        elif xo == 459: res = 0 if b == 0 else a // b
        elif xo in (28, 60, 444, 412, 316, 124, 476, 284, 24, 536, 792, 824, 26, 922, 954):
            s, target = r[rd], ra
            if xo == 28: res = s & b
            elif xo == 60: res = s & ~b
            elif xo == 444: res = s | b
            elif xo == 412: res = s | (~b & M)
            elif xo == 316: res = s ^ b
            elif xo == 124: res = ~(s | b)
            elif xo == 476: res = ~(s & b)
            elif xo == 284: res = ~(s ^ b)
            elif xo == 24: res = 0 if b & 0x20 else s << (b & 31)
            elif xo == 536: res = 0 if b & 0x20 else s >> (b & 31)
            elif xo == 792:
                n = b & 0x3F
                v = s32(s)
                res = v >> min(n, 31)
                self.ca = int(v < 0 and (n > 31 or (s & ((1 << n) - 1)) != 0))
            elif xo == 824:
                n = rb
                v = s32(s)
                res = v >> n
                self.ca = int(v < 0 and (s & ((1 << n) - 1)) != 0)
            elif xo == 26: res = 32 if s == 0 else 32 - s.bit_length()
            elif xo == 922: res = sext(s, 16)
            elif xo == 954: res = sext(s, 8)
        elif xo in (23, 55, 87, 119, 279, 311, 343, 151, 183, 215, 247, 407, 439, 535, 567, 663, 695, 599, 727):
            upd = xo in (55, 119, 311, 183, 247, 439, 567, 695)
            ea = ((a if (ra or upd) else 0) + b) & M
            if xo in (23, 55): r[rd] = self.r32(ea)
            elif xo in (87, 119): r[rd] = self.r8(ea)
            elif xo in (279, 311): r[rd] = self.r16(ea)
            elif xo == 343: r[rd] = sext(self.r16(ea), 16) & M
            elif xo in (151, 183): self.w32(ea, r[rd])
            elif xo in (215, 247): self.w8(ea, r[rd])
            elif xo in (407, 439): self.w16(ea, r[rd])
            elif xo in (535, 567): self.f[rd] = struct.unpack(">f", self.read(ea, 4))[0]
            elif xo == 599: self.f[rd] = struct.unpack(">d", self.read(ea, 8))[0]
            elif xo in (663, 695): self.write(ea, struct.pack(">f", self._single(self.f[rd])))
            elif xo == 727: self.write(ea, struct.pack(">d", self.f[rd]))
            if upd: r[ra] = ea
            return
        elif xo == 339:  # mfspr
            spr = ((w >> 16) & 31) | (((w >> 11) & 31) << 5)
            r[rd] = {8: self.lr, 9: self.ctr, 1: self.ca << 29}.get(spr, 0); return
        elif xo == 467:  # mtspr
            spr = ((w >> 16) & 31) | (((w >> 11) & 31) << 5)
            if spr == 8: self.lr = r[rd]
            elif spr == 9: self.ctr = r[rd]
            return
        elif xo == 19:
            r[rd] = self.cr; return
        elif xo == 144:
            crm = (w >> 12) & 0xFF
            m = 0
            for i in range(8):
                if crm & (0x80 >> i): m |= 0xF << ((7 - i) * 4)
            self.cr = (self.cr & ~m) | (r[rd] & m); return
        else:
            raise EmuError(f"op31 xo {xo} at {self.pc:#010x}")
        r[target] = res & M
        if rc: self.cr0(r[target])

    def _fp(self, w, op, rd, ra, rb):
        f = self.f
        xo5 = (w >> 1) & 31
        xo10 = (w >> 1) & 0x3FF
        rc_ = (w >> 6) & 31
        sgl = self._single if op == 59 else (lambda x: x)
        if xo5 == 21: f[rd] = sgl(f[ra] + f[rb])
        elif xo5 == 20: f[rd] = sgl(f[ra] - f[rb])
        elif xo5 == 25: f[rd] = sgl(f[ra] * f[rc_])
        elif xo5 == 18: f[rd] = sgl(f[ra] / f[rb]) if f[rb] != 0 else float("inf")
        elif xo5 == 29: f[rd] = sgl(f[ra] * f[rc_] + f[rb])
        elif xo5 == 28: f[rd] = sgl(f[ra] * f[rc_] - f[rb])
        elif xo5 == 31: f[rd] = sgl(-(f[ra] * f[rc_] + f[rb]))
        elif xo5 == 30: f[rd] = sgl(-(f[ra] * f[rc_] - f[rb]))
        elif xo5 == 26: f[rd] = sgl(1.0 / (f[rb] ** 0.5)) if f[rb] > 0 else float("inf")
        elif xo5 == 24: f[rd] = sgl(1.0 / f[rb]) if f[rb] != 0 else float("inf")
        elif op == 63 and xo10 == 72: f[rd] = f[rb]
        elif op == 63 and xo10 == 40: f[rd] = -f[rb]
        elif op == 63 and xo10 == 264: f[rd] = abs(f[rb])
        elif op == 63 and xo10 == 136: f[rd] = -abs(f[rb])
        elif op == 63 and xo10 == 12: f[rd] = self._single(f[rb])
        elif op == 63 and xo10 in (14, 15):  # fctiw(z): result in the low word of the double
            v = int(f[rb])
            v = max(-0x80000000, min(0x7FFFFFFF, v))
            f[rd] = struct.unpack(">d", struct.pack(">II", 0, v & 0xFFFFFFFF))[0]
        elif op == 63 and xo10 in (0, 32):
            a, b = f[ra], f[rb]
            self.set_cr(rd >> 2, int(a < b), int(a > b), int(a == b), int(a != a or b != b))
        elif op == 63 and xo10 in (583, 711, 70, 38, 134):  # mffs / mtfsf / mtfsb*: ignore
            pass
        else:
            raise EmuError(f"fp op {op} xo {xo10} at {self.pc:#010x}")
