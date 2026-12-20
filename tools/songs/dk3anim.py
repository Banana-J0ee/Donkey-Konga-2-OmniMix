"""Prop animations of Donkey Konga 3, read by running the game's own animation code.

A prop is a skinned model (.nud) with a rest pose (<name>_initial.gym) and a looping animation
(<name>.gym, 120 frames = one bar of music). The .gym format is evaluated here by the code that was
written for it: the animation routines of Donkey Konga 3's executable (sys/main.dol on the disc,
GY3J01) are run in the PowerPC interpreter of tools/local, which gives, for every frame and joint,
the matrix the game would skin with. Nothing of the executable ends up in the output.

Matrices are in the engine's row-vector convention; a vertex is skinned as
    sum over its influences of  weight * (vertex . skin[joint])
and only the 3x4 part is kept: rows x, y, z and the translation row.
"""
import hashlib, os, struct, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "local"))
from ppcemu import Emu

DOL_SHA1 = "505c173eb8c1e0f77f45005dcd2824b0e6c40620"          # Donkey Konga 3 (Japan) main.dol
SDA, SDA2 = 0x80209F80, 0x8020D880
CURRENT_MATRIX = 0x801B1B00
# functions of the executable that are called or replaced
MOTION_SET = 0x800958B8        # (object, model id, rest pose .gym, animation .gym)
MOTION_UPDATE = 0x8009540C     # (object): object+0x74 = time -> skin matrices at object+0x98
ALLOC = 0x800FD160
MODEL_LOOKUP, SKIN_BUFFER_SIZE = 0x800F13B8, 0x800EE8EC
MATRIX_PUSH, MATRIX_POP, MATRIX_MULTIPLY = 0x800E94E0, 0x800E9544, 0x800EA0EC


class DolEmu(Emu):
    def load_elf(self, path):
        d = open(path, "rb").read()
        for i in range(18):
            off, addr, size = (struct.unpack(">I", d[b + i * 4:b + i * 4 + 4])[0] for b in (0, 0x48, 0x90))
            if size:
                self.write(addr, d[off:off + size])
        self.symbols["_SDA_BASE_"], self.symbols["_SDA2_BASE_"] = SDA, SDA2

    def step(self):
        w = self.r32(self.pc) if self.pc not in self.hooks else 0
        if w >> 26 == 4 and (w >> 1) & 0x3F in (6, 7):
            # psq_lx / psq_stx as the compiler uses them: saving and restoring a float register
            rd, ra, rb = (w >> 21) & 31, (w >> 16) & 31, (w >> 11) & 31
            ea = ((self.r[ra] if ra else 0) + self.r[rb]) & 0xFFFFFFFF
            if (w >> 1) & 0x3F == 7:
                self.write(ea, struct.pack(">d", self.f[rd]))
            else:
                self.f[rd] = struct.unpack(">d", self.read(ea, 8))[0]
            self.pc += 4
            return
        Emu.step(self)


class Animator:
    def __init__(self, dol_path):
        sha = hashlib.sha1(open(dol_path, "rb").read()).hexdigest()
        if sha != DOL_SHA1:
            raise ValueError(f"{dol_path} is not the Donkey Konga 3 (Japan) executable this tool knows (SHA-1 {sha})")
        self.e = e = DolEmu(dol_path)
        e.heap = 0x81000000

        def alloc(e):
            a = e.malloc(e.r[3])
            e.write(a, bytes(e.r[3]))
            e.ret(a)
        e.hook(ALLOC, alloc)
        e.hook(MATRIX_PUSH, lambda e: e.ret())
        e.hook(MATRIX_POP, lambda e: e.ret())
        e.hook(SKIN_BUFFER_SIZE, lambda e: e.ret(0x40))
        e.hook(MODEL_LOOKUP, lambda e: e.ret(0))

        def multiply(e):        # current = argument x current (the original uses paired-single instructions)
            a = struct.unpack(">16f", e.read(e.r[3], 64))
            c = struct.unpack(">16f", e.read(CURRENT_MATRIX, 64))
            out = [sum(a[i * 4 + k] * c[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]
            e.write(CURRENT_MATRIX, struct.pack(">16f", *out))
            e.ret()
        e.hook(MATRIX_MULTIPLY, multiply)

    def _put(self, data):
        a = self.e.malloc(len(data) + 0x40)
        self.e.write(a, data)
        return a

    def motion(self, rest_gym, gym):
        """-> (joints, frames) where frames[f][j] is 12 floats: the 3x3 rows, then the translation"""
        e = self.e
        e.heap = 0x81000000                      # nothing is kept between props
        obj = e.malloc(0x1b0)
        e.write(obj, bytes(0x1b0))
        e.call(MOTION_SET, obj, 0, self._put(rest_gym), self._put(gym), max_steps=500_000_000)
        header = e.r32(obj + 0x50)
        nodes, count = e.r16(header + 2), e.r16(header + 4)
        joints = nodes // 3                      # three transform nodes per joint; the last one carries the skin
        length = struct.unpack(">f", e.read(obj + 0x78, 4))[0]
        e.w32(obj + 0x88, 0xFFFFFFFF)
        frames = []
        for f in range(count):
            e.write(obj + 0x74, struct.pack(">f", (f + 0.001) * length / count))
            e.call(MOTION_UPDATE, obj, max_steps=500_000_000)
            got = struct.unpack(">f", e.read(obj + 0x6c, 4))[0]
            if abs(got - f) > 0.01:
                raise ValueError("animation frame %d came out as %g" % (f, got))
            m = struct.unpack(">%df" % (16 * joints), e.read(e.r32(obj + 0x98), 64 * joints))
            row = []
            for j in range(joints):
                a = m[16 * j:16 * j + 16]
                if max(abs(a[3]), abs(a[7]), abs(a[11]), abs(a[15] - 1)) > 1e-4:
                    raise ValueError("skin matrix is not affine")
                row.append(a[0:3] + a[4:7] + a[8:11] + a[12:15])
            frames.append(row)
        return joints, frames
