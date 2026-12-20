#!/usr/bin/env python3
"""Draw a stage folder the way the game would, without the game.

    stage_preview.py STAGE_FOLDER OUT.png [--frames 0,900,1800,...] [--size 320x240] [--cols 4]
                     [--bar 0,0.25,0.5,0.75] [--turn 0,0.5,1]

STAGE_FOLDER holds model_00.nud, model_00.nut, camera.gyc and setting.txt (files/HAIKEI/<NAME> of
a disc, or LIBRARY/_stages/<NAME>). The picture is a sheet of camera frames, by default eight
spread over the camera path.

An animated stage converted from Donkey Konga 3 (a model with a scene description behind it, see
docs/stage_formats.md) is drawn as the mod would place it: --bar is the position in the bar of
music (0..1; the props' animation), --turn how far the turntables are turned (0..1 of the half
turn; default: as the stage starts). With several values of either, one row of pictures is drawn
per combination.

This is a plain software renderer for checking converted stages: textures, vertex colours, depth
buffer, alpha blending and linear fog. It uses the game's own camera maths (checked against the
game code in tools/local/test_diff.py), not its lighting or texture filtering, and it draws only
the first texture layer of a mesh: effects made of several layers (light shafts, smoke, flames)
come out as flat shapes.

Needs numpy, Pillow and a C compiler (cc); the two small C files next to this script are built
into build/preview/ the first time.
"""
import ctypes, math, os, struct, subprocess, sys
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))


def _lib(name):
    out_dir = os.path.join(HERE, "..", "..", "build", "preview")
    os.makedirs(out_dir, exist_ok=True)
    so = os.path.join(out_dir, name + ".so")
    src = os.path.join(HERE, name + ".c")
    if not os.path.exists(so) or os.path.getmtime(so) < os.path.getmtime(src):
        subprocess.run([os.environ.get("CC", "cc"), "-O2", "-shared", "-fPIC", "-o", so, src, "-lm"], check=True)
    return ctypes.CDLL(so)


_rast, _tex = _lib("rast"), _lib("texdec")


# ---- files ----------------------------------------------------------------------------------

def u16(d, o): return struct.unpack(">H", d[o:o + 2])[0]
def u32(d, o): return struct.unpack(">I", d[o:o + 4])[0]


class Mesh:
    pass


def read_scene(d):
    """The scene description behind an animated stage's model, or None.
    -> flags, models (mesh lists), nodes (model, parent, turns, before 3x3, after 4x3),
       props (model, matrices [frame, joint, 4, 3], [(mesh, joints [n, 4], weights [n, 4])])"""
    off = u32(d, 12)
    if not off or d[off:off + 4] != b"DKSC":
        return None
    a = d[off:]
    version, flags, nmodels, nnodes, nprops, frames = struct.unpack(">6H", a[4:16])
    assert version == 1, "unknown scene version"
    mt, nt, pt = struct.unpack(">3I", a[16:28])
    models = [read_model(a[u32(a, mt + 8 * i):]) for i in range(nmodels)]
    nodes = []
    for i in range(nnodes):
        r = a[nt + 0x60 * i:nt + 0x60 * (i + 1)]
        model, parent, fl = struct.unpack(">HhH", r[:6])
        f = np.array(struct.unpack(">21f", r[8:0x5c]))
        nodes.append((model, parent, bool(fl & 1), f[:9].reshape(3, 3), f[9:].reshape(4, 3)))
    props = []
    for i in range(nprops):
        model, joints, nmesh, _, mats, table = struct.unpack(">4H2I", a[pt + 0x10 * i:pt + 0x10 * (i + 1)])
        mats = np.frombuffer(a, ">f4", frames * joints * 12, mats).reshape(frames, joints, 4, 3).astype(np.float64)
        meshes = []
        for k in range(nmesh):
            mesh, verts, inf = struct.unpack(">HHI", a[table + 0x10 * k:table + 0x10 * k + 8])
            raw = np.frombuffer(a, np.dtype([("j", "u1", 4), ("w", ">f4", 4)]), verts, inf)
            meshes.append((mesh, raw["j"].astype(np.int32), raw["w"].astype(np.float64)))
        props.append((model, mats, meshes))
    return flags, models, nodes, props


def read_model(d):
    """NUDC 4.3 (see docs/stage_formats.md): geometry of every mesh as arrays."""
    assert d[:4] == b"NUDC", "not a NUDC model"
    out = []
    for i in range(u16(d, 10)):
        r = d[0x20 + i * 0x80:0xa0 + i * 0x80]
        m = Mesh()
        m.sphere = struct.unpack(">4f", r[0:16])
        m.vtype = u32(r, 0x14)
        nuv, nmat = r[0x1a], r[0x1b]
        npos, nnrm, ncol = u16(r, 0x64), u16(r, 0x6c), u16(r, 0x74)
        m.pos = np.frombuffer(d, ">f4", npos * 3, u32(r, 0x60)).reshape(-1, 3).astype(np.float64)
        m.col = np.frombuffer(d, "u1", ncol * 4, u32(r, 0x70)).reshape(-1, 4)
        m.uvs = []
        for k in range(nuv):
            off, cnt = struct.unpack(">IH", d[u32(r, 0x1c) + k * 8:u32(r, 0x1c) + k * 8 + 6])
            m.uvs.append(np.frombuffer(d, ">f4", cnt * 2, off).reshape(-1, 2).astype(np.float64))
        m.tex = [u32(d, u32(r, 0x20) + k * 0x20 + 4) for k in range(nmat)]
        m.has_nrm, m.has_col = nnrm > 0, bool(m.vtype & 1)
        cols = 1 + m.has_nrm + m.has_col + nuv
        size = u32(r, 0x5c)
        if size > 0xFFFFFF or size & 0xFFFF == 1:
            size >>= 16
        p, end, tris = u32(r, 0x58), u32(r, 0x58) + size, []
        while p < end:
            op = d[p]
            if op == 0:
                p += 1
                continue
            cnt = u16(d, p + 1)
            v = np.frombuffer(d, ">u2", cnt * cols, p + 3).reshape(cnt, cols).astype(np.int32)
            p += 3 + 2 * cnt * cols
            kind = op & 0xF8
            if kind == 0x90:
                tris += [v[[k, k + 1, k + 2]] for k in range(0, cnt - 2, 3)]
            elif kind == 0x98:
                tris += [v[[k, k + 1, k + 2]] if k % 2 == 0 else v[[k + 1, k, k + 2]] for k in range(cnt - 2)]
            elif kind == 0xA0:
                tris += [v[[0, k, k + 1]] for k in range(1, cnt - 1)]
            elif kind == 0x80:
                for k in range(0, cnt - 3, 4):
                    tris += [v[[k, k + 1, k + 2]], v[[k, k + 2, k + 3]]]
            else:
                raise ValueError("display list command %02x" % op)
        m.tris = np.array(tris, dtype=np.int32).reshape(-1, 3, cols)
        out.append(m)
    return out


def read_textures(d):
    """NUTC texture pack -> {texture id: RGBA array}."""
    assert d[:4] == b"NUTC", "not a NUTC texture pack"
    out = {}
    o = 0x10 if any(d[0x10:0x20]) else 0x20
    for _ in range(u16(d, 6)):
        total, palsize, imgsize, hdr = u32(d, o), u32(d, o + 4), u32(d, o + 8), u16(d, o + 12)
        palfmt, fmt, w, h = d[o + 0x12], d[o + 0x13], u16(d, o + 0x14), u16(d, o + 0x16)
        img = d[o + hdr:o + hdr + imgsize]
        pal = d[o + hdr + imgsize:o + hdr + imgsize + palsize]
        px = np.zeros((h, w, 4), np.uint8)
        ptr = px.ctypes.data_as(ctypes.c_void_p)
        entries = {5: 16, 6: 256}.get(fmt, 0)
        # palette entries are 16-bit (RGB5A3; format 11 looks like intensity + alpha) or 32-bit RGBA
        kind = 3 if entries and palsize == entries * 4 else {11: 0, 1: 1}.get(palfmt, 2)
        if fmt == 4: _tex.dec_cmpr(img, w, h, ptr)
        elif fmt == 3: _tex.dec_rgba8(img, w, h, ptr)
        elif fmt == 5: _tex.dec_c4(img, w, h, pal, kind, ptr)
        elif fmt == 6: _tex.dec_c8(img, w, h, pal, kind, ptr)
        elif fmt in (10, 11): _tex.dec_16(img, w, h, 2, ptr)
        else: px[:] = (255, 0, 255, 255)
        g = d.find(b"GIDX", o, o + hdr)
        out[u32(d, g + 8)] = px
        o += total
    return out


def read_camera(path):
    return np.frombuffer(open(path, "rb").read(), ">f4").reshape(-1, 6).astype(np.float64)


def read_settings(path):
    out = {}
    for line in open(path, "rb").read().decode("shift_jis", "replace").splitlines():
        k = line.split()
        if k and k[0] == "#end":
            break
        if k and not k[0].startswith("#"):
            out[k[0]] = k[1:]
    return out


# ---- camera ---------------------------------------------------------------------------------

def view_matrix(pos, r):
    """As fn_800193B8 builds it: v_view = Rx(-rx) Ry(-ry) Rz(-rz) (v - pos)."""
    cx, sx, cy, sy, cz, sz = (f(-a) for a in r for f in (math.cos, math.sin))
    X = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Y = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Z = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    M = np.eye(4)
    M[:3, :3] = X @ Y @ Z
    M[:3, 3] = -M[:3, :3] @ np.asarray(pos, float)
    return M


def projection(angle, aspect=4 / 3, near=0.1, far=10000.0):
    """v-angle is the horizontal view angle (fn_80089D38)."""
    t = math.tan(math.radians(angle) / 2)
    P = np.zeros((4, 4))
    P[0, 0], P[1, 1] = 1 / t, aspect / t
    P[2, 2], P[2, 3], P[3, 2] = -far / (far - near), -far * near / (far - near), -1
    return P


# ---- drawing --------------------------------------------------------------------------------

class Stage:
    def __init__(self, folder):
        nud = open(os.path.join(folder, "model_00.nud"), "rb").read()
        self.meshes = read_model(nud)
        self.scene = read_scene(nud)
        self.tex = read_textures(open(os.path.join(folder, "model_00.nut"), "rb").read())
        self.camera = read_camera(os.path.join(folder, "camera.gyc"))
        st = read_settings(os.path.join(folder, "setting.txt"))
        self.angle = float(st.get("v-angle", ["0"])[0]) or 30.0
        self.fog = None
        self.bg = (0, 0, 0)
        if st.get("fog-function", [""])[0] in ("fog-linear", "fog-exp", "fog-exp2", "fog-rev-exp", "fog-rev-exp2"):
            c = [float(x) for x in st.get("fog-color", ["0", "0", "0"])]
            d = [float(x) for x in st.get("fog-distance", ["0", "0"])]
            if d[1] > d[0]:
                self.fog = c + d
                self.bg = tuple(int(x * 255) for x in c)

    def placed(self, bar=0.0, turn=None):
        """What is drawn: [(mesh, positions in the world)]. bar: position in the bar of music (0..1),
        turn: how far the turntables are turned (0..1), None for the way the stage starts."""
        out = [(m, m.pos) for m in self.meshes]
        if not self.scene:
            return out
        flags, models, nodes, props = self.scene
        angle = math.pi * (float(flags & 1) if turn is None else turn)
        c, s = math.cos(angle), math.sin(angle)
        roty = np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])           # row vectors: v' = v . M
        moved = {}
        for model, mats, meshes in props:
            frame = mats[min(int(bar % 1.0 * len(mats)), len(mats) - 1)]
            for mesh, joints, weights in meshes:
                p = np.concatenate([models[model][mesh].pos, np.ones((len(joints), 1))], axis=1)
                moved[(model, mesh)] = sum(weights[:, k:k + 1] * np.einsum("ni,nij->nj", p, frame[joints[:, k]]) for k in range(4))
        world = []
        for model, parent, turns, before, after in nodes:
            m = np.eye(4)
            m[:3, :3], m[3, :3] = (before @ roty @ after[:3] if turns else after[:3]), after[3]
            world.append(m @ world[parent] if parent >= 0 else m)
            for i, mesh in enumerate(models[model]):
                p = moved.get((model, i), mesh.pos)
                out.append((mesh, p @ world[-1][:3, :3] + world[-1][3, :3]))
        return out

    def render(self, frame, W=320, H=240, bar=0.0, turn=None):
        cam = self.camera[int(frame) % len(self.camera)]
        MVP = projection(self.angle) @ view_matrix(cam[:3], cam[3:])
        img = np.zeros((H, W, 4), np.uint8)
        img[:, :, :3], img[:, :, 3] = self.bg, 255
        zb = np.full((H, W), 1e30, np.float32)
        fog = (ctypes.c_float * 5)(*self.fog) if self.fog else None
        passes = ([], [])
        for m, pos in self.placed(bar, turn):
            if not len(m.tris):
                continue
            tex = self.tex.get(m.tex[0]) if m.tex else None
            blend = (tex is not None and bool((tex[:, :, 3] < 250).any())) or (m.has_col and len(m.col) and bool((m.col[:, 3] < 250).any()))
            passes[1 if blend else 0].append((m, pos, tex))
        for mode, todo in enumerate(passes):          # opaque meshes first, then the see-through ones
            for m, pos, tex in todo:
                t = m.tris
                p = pos[t[:, :, 0]]
                c = 1 + m.has_nrm
                if m.has_col and len(m.col):
                    col = m.col[np.minimum(t[:, :, c], len(m.col) - 1)].astype(np.float32) / 255.0
                else:
                    col = np.ones(p.shape[:2] + (4,), np.float32)
                c += m.has_col
                uv = m.uvs[0][t[:, :, c]] if m.uvs else np.zeros(p.shape[:2] + (2,))
                clip = np.concatenate([p, np.ones(p.shape[:2] + (1,))], axis=2) @ MVP.T
                v = np.ascontiguousarray(np.concatenate([clip, uv, col], axis=2).astype(np.float32).reshape(-1, 10))
                if tex is not None:
                    tex = np.ascontiguousarray(tex)
                    tp, tw, th = tex.ctypes.data_as(ctypes.c_void_p), tex.shape[1], tex.shape[0]
                else:
                    tp, tw, th = None, 0, 0
                _rast.raster(len(t), v.ctypes.data_as(ctypes.c_void_p), tp, tw, th, mode,
                             zb.ctypes.data_as(ctypes.c_void_p), img.ctypes.data_as(ctypes.c_void_p), W, H, 0, fog)
        return Image.fromarray(img, "RGBA").convert("RGB")


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage"); ap.add_argument("out")
    ap.add_argument("--frames", help="camera frames, comma separated (default: eight over the path)")
    ap.add_argument("--size", default="320x240")
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--bar", help="animated stages: positions in the bar of music, 0..1, comma separated")
    ap.add_argument("--turn", help="animated stages: how far the turntables are turned, 0..1, comma separated")
    a = ap.parse_args()
    st = Stage(a.stage)
    W, H = (int(x) for x in a.size.split("x"))
    frames = [int(x) for x in a.frames.split(",")] if a.frames else [len(st.camera) * k // 8 for k in range(8)]
    bars = [float(x) for x in a.bar.split(",")] if a.bar else [0.0]
    turns = [float(x) for x in a.turn.split(",")] if a.turn else [None]
    shots = [(f, b, t) for t in turns for b in bars for f in frames]
    cols = len(frames) if len(shots) > len(frames) else min(a.cols, len(frames))
    sheet = Image.new("RGB", (cols * W, -(-len(shots) // cols) * H))
    for i, (f, b, t) in enumerate(shots):
        sheet.paste(st.render(f, W, H, b, t), ((i % cols) * W, (i // cols) * H))
    sheet.save(a.out)
    drawn = st.placed()
    print(f"{a.out}: {len(drawn)} meshes, {sum(len(m.tris) for m, _ in drawn)} triangles, "
          f"{len(st.tex)} textures, view angle {st.angle:g}, {'fog' if st.fog else 'no fog'}"
          + (f", animated: {len(st.scene[1])} models, {len(st.scene[2])} placed, {len(st.scene[3])} with moving parts" if st.scene else ""))


if __name__ == "__main__":
    main()
