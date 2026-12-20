"""Donkey Konga 3 stages -> Donkey Konga 2 stage folders.

A Donkey Konga 2 stage is four files in files/HAIKEI/<NAME>/:

    model_00.nud   one model
    model_00.nut   its textures
    camera.gyc     7200 camera frames (position xyz, rotation xyz in radians; big-endian floats)
    setting.txt    fog and view angle

A Donkey Konga 3 stage is a scene: files/haikei/<season>.pac holds a backdrop, a row of ten revolving
stages ("turntables") and the props that stand on them, as separate models that share one texture
pack, and files/Resource/stage_<season>.res says where each one goes. Each turntable has two faces;
the game turns it round when the players do well.

The models are the same format in both games, so the scene's models can be used as they are. Each
season gives two stages: the turntables as they start, and turned round.

Two forms of output:

  animated (the default)  model_00.nud is the backdrop with a scene description behind it: the
      other models, where each one stands, and the animated props' skinning matrices for every
      frame of their animation. The mod (mod/src/scene_fp.c) places, turns and animates them
      while the stage is shown. The animations are evaluated by Donkey Konga 3's own code
      (dk3anim.py), so the disc's sys/main.dol is needed.
  static                  every placed model baked into one unmoving model, props in their rest
      pose, and everything the camera can then never see left out. Needs nothing from the mod
      but the longer stage list.

The camera follows Donkey Konga 3's own path along the row and back.

See docs/stage_formats.md.
"""
import math, os, re, struct

# ----------------------------------------------------------------------------------------------
# containers


def pac_files(data):
    """DK3 .pac: 'pac', header size at 8, then 0x40-byte entries {tag, offset, size, 0, name}."""
    if data[:3] != b"pac":
        raise ValueError("not a pac file")
    out = {}
    pos, end = 0x40, struct.unpack(">I", data[8:12])[0]
    while pos < end:
        tag = data[pos:pos + 4].rstrip(b"\0")
        off, size = struct.unpack(">II", data[pos + 4:pos + 12])
        name = data[pos + 16:pos + 64].split(b"\0")[0].decode("ascii")
        if tag == b"end" or not name:
            break
        out[name] = data[off:off + size]
        pos += 0x40
    return out


def read_res(data):
    out = {}
    for line in data.decode("shift_jis", "replace").splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v
    return out


# ----------------------------------------------------------------------------------------------
# scene description


class Node:
    pass


def scene_nodes(res):
    out = []
    for i in range(int(res["NODE_NUM"])):
        p = "NODE_%04d_" % i
        n = Node()
        n.index = i
        n.model = res[p + "MODEL"].strip()
        n.option = res.get(p + "MODEL_OPTION", "").strip()
        n.parent = -1 if res[p + "PNODE"].strip() == "NON" else int(res[p + "PNODE_ID"])
        v = [float(x) for x in res[p + "POS"].split(",") if x.strip()]
        n.pos, n.rot, n.scale = v[0:3], v[3:6], v[6:9]          # rotation in radians
        out.append(n)
    return out


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def node_matrix(n):
    """translate * rotZ * rotY * rotX * scale"""
    rx, ry, rz = n.rot
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    r = [[cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
         [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
         [-sy, cy * sx, cy * cx]]
    m = [[r[i][j] * n.scale[j] for j in range(3)] + [n.pos[i]] for i in range(3)]
    return m + [[0.0, 0.0, 0.0, 1.0]]


def is_turntable(n):
    """One of the revolving stages in the row, as opposed to a prop that also turns with them."""
    return "TURNTABLE" in n.option and re.search(r"turntable_\d+$", n.model) is not None


HALF_TURN = [[-1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, -1.0, 0], [0, 0, 0, 1.0]]


def world_matrices(nodes, turned):
    out = {}

    def get(i):
        if i not in out:
            n = nodes[i]
            m = node_matrix(n)
            if turned and "TURNTABLE" in n.option:      # the turntables, and the props in front that turn with them
                m = mat_mul(m, HALF_TURN)
            out[i] = m if n.parent < 0 or n.parent == i else mat_mul(get(n.parent), m)
        return out[i]

    for n in nodes:
        get(n.index)
    return out


# ----------------------------------------------------------------------------------------------
# NUD models (version 4.3, as in both games' stage files)
#
# header 0x20: 'NUDC', file size, u16 0x0403, u16 mesh count, 4 zero bytes, bounding sphere (x y z r)
# then one 0x80-byte record per mesh; every offset is from the start of the file:
#   00 bounding sphere        10 flags          14 vertex type (0x40 = skinned, 1 = has colours)
#   19 has a material display list buffer       1a number of UV sets   1b number of materials
#   1c UV table {offset, u16 count, u8 4, u8 2} per set                20 materials, 0x20 bytes each
#   24 skin data (0 = none)   28 material colours
#   58 display list, 5c its size        60 positions, 64 u16 count      68 normals, 6c u16 count
#   70 colours (RGBA), 74 u16 count     78 0x140-byte buffer the game fills in, 7c u16 its size
# display list vertex: u16 indices - position, normal (if the mesh has normals), colour (if the
# vertex type has colours), one per UV set.
# material: 00 type, 04 texture id (the texture's GIDX), 10 extension mask, 14 extension blocks
#   (bit 0/1: 0x18 bytes, bit 2/3: 8 bytes each, in a row; bit 1 is a texture scroll), 18 blend state.

SKINNED = 0x40


class Mesh:
    pass


def _u16(d, o):
    return struct.unpack(">H", d[o:o + 2])[0]


def _u32(d, o):
    return struct.unpack(">I", d[o:o + 4])[0]


def read_nud(d):
    if d[:4] != b"NUDC" or _u16(d, 8) != 0x0403:
        raise ValueError("unsupported model (expected NUDC 4.3)")
    out = []
    for i in range(_u16(d, 10)):
        o = 0x20 + i * 0x80
        m = Mesh()
        r = m.rec = bytearray(d[o:o + 0x80])
        m.vtype = _u32(r, 0x14)
        nuv, nmat = r[0x1a], r[0x1b]
        size = _u32(r, 0x5c)
        if size > 0xFFFFFF or size & 0xFFFF == 1:
            size >>= 16
        m.dl = bytes(d[_u32(r, 0x58):_u32(r, 0x58) + size])
        npos, nnrm, ncol = _u16(r, 0x64), _u16(r, 0x6c), _u16(r, 0x74)
        m.pos = list(struct.iter_unpack(">3f", d[_u32(r, 0x60):_u32(r, 0x60) + 12 * npos]))
        m.nrm = list(struct.iter_unpack(">3f", d[_u32(r, 0x68):_u32(r, 0x68) + 12 * nnrm]))
        m.col = bytes(d[_u32(r, 0x70):_u32(r, 0x70) + 4 * ncol])
        m.uvs = []
        for k in range(nuv):
            off, cnt, typ, comp = struct.unpack(">IHBB", d[_u32(r, 0x1c) + 8 * k:_u32(r, 0x1c) + 8 * k + 8])
            if (typ, comp) != (4, 2):
                raise ValueError("unsupported UV format %d/%d" % (typ, comp))
            m.uvs.append((cnt, bytes(d[off:off + 8 * cnt])))
        m.mats = []
        for k in range(nmat):
            mo = _u32(r, 0x20) + 0x20 * k
            mat = bytearray(d[mo:mo + 0x20])
            ext = b""
            p = _u32(mat, 0x14)
            if p:
                for bit in range(4):
                    if _u32(mat, 0x10) >> bit & 1:
                        n = 0x18 if bit < 2 else 8
                        if _u32(d, p + len(ext)) != bit:
                            raise ValueError("unexpected material extension")
                        ext += bytes(d[p + len(ext):p + len(ext) + n])
            m.mats.append((mat, ext))
        m.buffer = _u16(r, 0x7c) if r[0x19] else 0
        # skin: 8 joint numbers the mesh uses (0xff = none), then per vertex four weights (floats)
        # and four indices into those eight (u16)
        m.skin = None
        x = _u32(r, 0x24)
        if x:
            wp, wn, wt, wc = struct.unpack(">IHBB", d[x + 0x210:x + 0x218])
            ip, inn, it, ic = struct.unpack(">IHBB", d[x + 0x218:x + 0x220])
            if (wt, wc, it, ic) != (4, 4, 2, 4) or wn != npos or inn != npos:
                raise ValueError("unsupported skin data")
            m.skin = (list(d[x:x + 8]), list(struct.iter_unpack(">4f", d[wp:wp + 16 * npos])),
                      list(struct.iter_unpack(">4H", d[ip:ip + 8 * npos])))
        m.sphere = None
        out.append(m)
    return out


def _dl_columns(m):
    return 1 + (1 if m.nrm else 0) + (m.vtype & 1) + len(m.uvs)


def make_static(m):
    """Turn a skinned or lit mesh into the kind Donkey Konga 2's stages use: unskinned, with vertex
    colours. The vertices of a skinned mesh are stored in its rest pose, so nothing moves."""
    m.vtype &= ~SKINNED
    for mat, _ in m.mats:
        t = _u32(mat, 0)
        if t & 0xFF in (0x82, 0x83, 0xC2, 0xC3):
            struct.pack_into(">I", mat, 0, (t & ~0xFF) | 0x83)
    if not m.vtype & 1:
        # position, normal, uv -> position, colour 0, uv with one white colour: the mesh was lit by
        # the scene's lights, which a Donkey Konga 2 stage does not have.
        if not m.nrm:
            raise ValueError("mesh without colours or normals")
        cols = _dl_columns(m)
        dl = bytearray(m.dl)
        p = 0
        while p < len(dl):
            if dl[p] == 0:
                p += 1
                continue
            if dl[p] & 0xF8 not in (0x80, 0x90, 0x98, 0xA0):
                raise ValueError("unexpected display list command %02x" % dl[p])
            n = _u16(dl, p + 1)
            p += 3
            for _ in range(n):
                dl[p + 2:p + 4] = b"\0\0"
                p += 2 * cols
        m.dl = bytes(dl)
        m.nrm = []
        m.col = b"\xff\xff\xff\xff"
        m.vtype |= 1


def transform(m, w):
    m.pos = [(w[0][0] * x + w[0][1] * y + w[0][2] * z + w[0][3],
              w[1][0] * x + w[1][1] * y + w[1][2] * z + w[1][3],
              w[2][0] * x + w[2][1] * y + w[2][2] * z + w[2][3]) for x, y, z in m.pos]
    if m.nrm:
        # normals go through the inverse transpose; the cofactor matrix is that, up to scale
        a = [r[:3] for r in w[:3]]
        c = [[a[(i + 1) % 3][(j + 1) % 3] * a[(i + 2) % 3][(j + 2) % 3]
              - a[(i + 1) % 3][(j + 2) % 3] * a[(i + 2) % 3][(j + 1) % 3] for j in range(3)] for i in range(3)]
        det = sum(a[0][j] * c[0][j] for j in range(3))
        s = -1.0 if det < 0 else 1.0
        out = []
        for x, y, z in m.nrm:
            n = [s * (c[i][0] * x + c[i][1] * y + c[i][2] * z) for i in range(3)]
            ln = math.sqrt(sum(v * v for v in n)) or 1.0
            out.append((n[0] / ln, n[1] / ln, n[2] / ln))
        m.nrm = out


def bounding_sphere(points):
    lo = [min(p[i] for p in points) for i in range(3)]
    hi = [max(p[i] for p in points) for i in range(3)]
    c = [(lo[i] + hi[i]) / 2 for i in range(3)]
    r = math.sqrt(max(sum((p[i] - c[i]) ** 2 for i in range(3)) for p in points))
    return c[0], c[1], c[2], r * 1.001 + 0.001


def write_nud(meshes, appendix=b""):
    """Meshes that came from the same source mesh share its display list, colours and UVs; everything
    the game writes to after loading (records, UV tables, materials, buffers) is per mesh.
    appendix: data to carry behind the model; its offset goes into the header's unused word at 0x0c."""
    out = bytearray(0x20 + 0x80 * len(meshes))
    shared = {}

    def put(blob, share=False, align=0x20):
        if share and blob in shared:
            return shared[blob]
        while len(out) % align:
            out.append(0)
        off = len(out)
        out.extend(blob)
        if share:
            shared[blob] = off
        return off

    every = []
    for i, m in enumerate(meshes):
        r = bytearray(m.rec)
        sphere = m.sphere or bounding_sphere(m.pos)
        every.append(sphere)
        struct.pack_into(">4f", r, 0, *sphere)
        struct.pack_into(">I", r, 0x14, m.vtype)
        r[0x18] = 0
        r[0x1a], r[0x1b] = len(m.uvs), len(m.mats)
        struct.pack_into(">I", r, 0x24, 0)
        struct.pack_into(">II", r, 0x58, put(m.dl, True), len(m.dl))
        struct.pack_into(">IH", r, 0x60, put(b"".join(struct.pack(">3f", *p) for p in m.pos)), len(m.pos))
        col = put(m.col, True) if m.col else len(out)
        nrm = put(b"".join(struct.pack(">3f", *p) for p in m.nrm)) if m.nrm else col
        struct.pack_into(">IH", r, 0x68, nrm, len(m.nrm))
        struct.pack_into(">IH", r, 0x70, col, len(m.col) // 4)
        table = b"".join(struct.pack(">IHBB", put(data, True), cnt, 4, 2) for cnt, data in m.uvs)
        if m.buffer:
            r[0x19] = 1
            struct.pack_into(">IH", r, 0x78, put(bytes(m.buffer)), m.buffer)
        else:
            r[0x19] = 0
            struct.pack_into(">II", r, 0x78, 0, 0)
        struct.pack_into(">I", r, 0x1c, put(table))
        mats = bytearray()
        for mat, ext in m.mats:
            mat = bytearray(mat)
            struct.pack_into(">I", mat, 0x14, put(ext, align=4) if ext else 0)
            mats += mat
        struct.pack_into(">I", r, 0x20, put(mats, align=4))
        out[0x20 + 0x80 * i:0xA0 + 0x80 * i] = r
    while len(out) % 0x20:
        out.append(0)
    lo = [min(s[i] - s[3] for s in every) for i in range(3)]
    hi = [max(s[i] + s[3] for s in every) for i in range(3)]
    c = [(lo[i] + hi[i]) / 2 for i in range(3)]
    struct.pack_into(">4sIHHI4f", out, 0, b"NUDC", len(out), 0x0403, len(meshes), len(out) if appendix else 0,
                     c[0], c[1], c[2], math.sqrt(sum((hi[i] - lo[i]) ** 2 for i in range(3))) / 2)
    return bytes(out) + appendix


# ----------------------------------------------------------------------------------------------
# NUT texture packs: 'NUTC', u16 0x8002, u16 count, entries from 0x20 (0x10 in older files).
# entry: 00 total size, 04 palette size, 08 image size, 0c u16 header size, 11 mip levels,
# 12 palette format, 13 image format, 14 u16 width, 16 u16 height, then chunks; 'GIDX' + 8 holds
# the texture id that materials refer to. Image data follows the header, then the palette.


def nut_entries(d):
    if d[:4] != b"NUTC":
        raise ValueError("not a NUTC texture pack")
    o = 0x10 if any(d[0x10:0x20]) else 0x20
    out = []
    for _ in range(_u16(d, 6)):
        total = _u32(d, o)
        g = d.find(b"GIDX", o, o + _u16(d, o + 12))
        if g < 0:
            raise ValueError("texture without an id")
        out.append((_u32(d, g + 8), g - o, d[o:o + total]))
        o += total
    return out


def write_nut(textures):
    """textures: list of (new id, GIDX offset in entry, entry bytes)"""
    out = bytearray(struct.pack(">4sHH", b"NUTC", 0x8002, len(textures))) + bytes(0x18)
    for gid, goff, entry in textures:
        e = bytearray(entry)
        struct.pack_into(">I", e, goff + 8, gid)
        out += e
    return bytes(out)


# ----------------------------------------------------------------------------------------------
# putting a stage together

SEASONS = ["spring", "summer", "autumn", "winter"]
WALL_THICKNESS = 0.6     # half the depth of a turntable's dividing wall, and a little
VIEW_ANGLE = 30.0        # Donkey Konga 3's own camera: at the origin, looking down -z, 30 degrees wide
CAMERA_SECONDS = 360     # one trip along the row and back
STATIC_REACH = 56.0      # the static form stops short of the ends, where one would see behind the walls

NAMES = {   # folder name in files/HAIKEI (at most 7 characters) and the name in the Freestyle menu
    ("spring", False): ("SPRING", "Picnic - Spring Meadow"),
    ("spring", True): ("SPRING2", "Picnic - Cherry Blossoms"),
    ("summer", False): ("SUMMER", "Vacation - Sunny Beach"),
    ("summer", True): ("SUMMER2", "Vacation - Campfire Night"),
    ("autumn", False): ("AUTUMN", "Pumpkin Patch - Harvest"),
    ("autumn", True): ("AUTUMN2", "Pumpkin Patch - Halloween"),
    ("winter", False): ("WINTER", "Snowman - Snowy Day"),
    ("winter", True): ("WINTER2", "Snowman - Christmas Eve"),
}
# order of the stages in the game's list after its own twelve (see mod/src/stages.c)
ORDER = [NAMES[(s, t)][0] for s in SEASONS for t in (False, True)]


def build_model(pac, res, turned, hidden=False):
    """hidden: keep what the camera can never see (see below)."""
    files = pac_files(pac)
    nodes = scene_nodes(read_res(res))
    world = world_matrices(nodes, turned)
    # The turntables' dividing walls stand side by side in one plane and fill the picture from
    # the camera's side to side and up to its top edge, so everything wholly behind that plane -
    # the other face of every turntable and the props on it - is never seen once nothing turns.
    # It is left out: that is about half of the scene's triangles.
    wall = min(n.pos[2] for n in nodes if is_turntable(n)) - WALL_THICKNESS
    meshes = []
    for n in nodes:
        for m in read_nud(files[n.model + ".nud"]):
            if not m.dl or not m.pos:
                continue
            make_static(m)
            transform(m, world[n.index])
            if not hidden and max(p[2] for p in m.pos) < wall:
                continue
            meshes.append(m)
    # textures: keep the ones in use, renumbered from 0 like the game's own stages
    textures = {}
    for name, data in files.items():
        if name.endswith(".nut"):
            for gid, goff, entry in nut_entries(data):
                textures.setdefault(gid, (goff, entry))
    ids = {}
    for m in meshes:
        for mat, _ in m.mats:
            old = _u32(mat, 4)
            if old not in textures:
                raise ValueError("texture %d is not in the pack" % old)
            struct.pack_into(">I", mat, 4, ids.setdefault(old, len(ids)))
    nut = write_nut([(new, textures[old][0], textures[old][1]) for old, new in sorted(ids.items(), key=lambda kv: kv[1])])
    return write_nud(meshes), nut, len(meshes)


def camera_x(t):
    """Donkey Konga 3's camera (fn_800536CC of its executable): along the row of turntables from
    x = -59 to +59 in three minutes and back, slowing down at the ends."""
    t %= 360.0
    if t < 3: return -59 + t * t / 9
    if t < 177: return -60 + t * 2 / 3
    if t < 180: return 58 + (9 - (180 - t) ** 2) / 9
    if t < 183: return 58 + (9 - (t - 180) ** 2) / 9
    if t < 357: return -60 + (360 - t) * 2 / 3
    return -59 + (360 - t) ** 2 / 9


def camera_path(reach=59.0):
    """camera.gyc: the game plays half a frame of it per video frame, so 30 frames are a second.
    reach: how far from the middle of the row the camera goes (Donkey Konga 3: 59)"""
    return b"".join(struct.pack(">6f", camera_x(f / 30.0) * reach / 59.0, 0.0, 0.0, 0.0, 0.0, 0.0)
                    for f in range(CAMERA_SECONDS * 30))


# ----------------------------------------------------------------------------------------------
# The animated form of a stage: a "scene".
#
# model_00.nud starts with an ordinary model (the backdrop, which the game draws as always) and
# carries a scene description behind it, found through the model header's word at 0x0c. The mod
# (mod/src/scene_fp.c) registers the scene's other models, places them every frame, turns the
# turntables and skins the animated props. All offsets are from the start of the description.
#
#   00 'DKSC'   04 u16 version (1)   06 u16 flags (1: the turntables start turned round)
#   08 u16 models   0a u16 nodes   0c u16 props   0e u16 animation frames (one bar of music)
#   10 u32 model table   14 u32 node table   18 u32 prop table   1c u32 total size
# model table: u32 offset of a complete NUDC model, u32 0
# node, 0x60 bytes: 00 u16 model   02 s16 parent node (-1: none)   04 u16 flags (1: turns)
#   08 nine floats "before" and 2c twelve floats "after": the node's place relative to its parent,
#   as 3x3 rows and a translation row for row vectors (v' = v . M). A turning node's matrix is
#   before . rotY(angle) . after; any other node's is just "after".
# prop, 0x10 bytes: 00 u16 model   02 u16 joints   04 u16 skinned meshes   08 u32 matrices
#   (frames x joints x 12 floats)   0c u32 mesh table
# prop mesh, 0x10 bytes: 00 u16 mesh number in the model   02 u16 vertices   04 u32 influences:
#   per vertex four joint numbers (u8) and four weights (float), 20 bytes

SCENE_MAGIC = b"DKSC"
NODE_TURNS = 1
SCENE_STARTS_TURNED = 1


def _row3x4(m):
    """4x4 for column vectors -> 3x3 rows + translation row for row vectors"""
    return [m[j][i] for i in range(3) for j in range(3)] + [m[0][3], m[1][3], m[2][3]]


def _skinned(m, frame):
    palette, weights, indices = m.skin
    out = []
    for (x, y, z), w, idx in zip(m.pos, weights, indices):
        px = py = pz = 0.0
        for k in range(4):
            if w[k] > 0.0:
                a = frame[palette[idx[k]]]
                px += w[k] * (x * a[0] + y * a[3] + z * a[6] + a[9])
                py += w[k] * (x * a[1] + y * a[4] + z * a[7] + a[10])
                pz += w[k] * (x * a[2] + y * a[5] + z * a[8] + a[11])
        out.append((px, py, pz))
    return out


def build_scene(pac, res, turned, animator, log=lambda s: None):
    """-> (model_00.nud, model_00.nut, summary)"""
    files = pac_files(pac)
    nodes = scene_nodes(read_res(res))
    root = nodes[0]
    if root.parent >= 0 or root.pos != [0.0] * 3 or root.rot != [0.0] * 3 or root.scale != [1.0] * 3:
        raise ValueError("the scene's first node is expected to be the backdrop at the origin")
    world = world_matrices(nodes, False)
    names = []
    for n in nodes:
        if n.model not in names:
            names.append(n.model)
    # how much each model is scaled up at most: its bounding spheres must cover that
    grow = {}
    for n in nodes:
        w = world[n.index]
        k = max(math.sqrt(sum(w[i][j] ** 2 for i in range(3))) for j in range(3))
        grow[n.model] = max(grow.get(n.model, 1.0), k)
    models, props = [], []
    for name in names:
        meshes = [m for m in read_nud(files[name + ".nud"]) if m.dl and m.pos]
        motion = None
        if any(m.skin for m in meshes) and name + ".gym" in files and name + "_initial.gym" in files:
            joints, frames = animator.motion(files[name + "_initial.gym"], files[name + ".gym"])
            motion = (joints, frames)
            log("    %-30s %d joints, %d frames" % (name, joints, len(frames)))
        skinned = []
        for i, m in enumerate(meshes):
            make_static(m)
            points = m.pos
            if m.skin and motion:
                palette = m.skin[0]
                if any(w[k] > 0 and palette[idx[k]] >= motion[0] for w, idx in zip(m.skin[1], m.skin[2]) for k in range(4)):
                    raise ValueError("%s: a vertex is bound to a joint the animation does not have" % name)
                m.buffer = 0          # drawn without the cached material list: its vertices move
                points = [p for f in motion[1] for p in _skinned(m, f)]
                skinned.append(i)
            x, y, z, r = bounding_sphere(points)
            m.sphere = (x, y, z, r * grow[name] * 1.02)
        models.append(meshes)
        if skinned:
            props.append((len(models) - 1, motion, skinned))
    # textures: the ones in use, renumbered from 0 like the game's own stages
    textures = {}
    for fname, data in files.items():
        if fname.endswith(".nut"):
            for gid, goff, entry in nut_entries(data):
                textures.setdefault(gid, (goff, entry))
    ids = {}
    for meshes in models:
        for m in meshes:
            for mat, _ in m.mats:
                old = _u32(mat, 4)
                if old not in textures:
                    raise ValueError("texture %d is not in the pack" % old)
                struct.pack_into(">I", mat, 4, ids.setdefault(old, len(ids)))
    nut = write_nut([(new, textures[old][0], textures[old][1]) for old, new in sorted(ids.items(), key=lambda kv: kv[1])])

    # the description
    frames = len(props[0][1][1]) if props else 1
    if any(len(motion[1]) != frames for _, motion, _ in props):
        raise ValueError("the props' animations differ in length")
    body = bytearray()

    def put(blob, align=0x20):
        while (0x20 + len(body)) % align:
            body.append(0)
        body.extend(blob)
        return 0x20 + len(body) - len(blob)

    model_table = put(bytes(8 * (len(names) - 1)), 4)
    node_table = put(bytes(0x60 * (len(nodes) - 1)), 4)
    prop_table = put(bytes(0x10 * len(props)), 4)
    for i, meshes in enumerate(models[1:]):
        struct.pack_into(">I", body, model_table - 0x20 + 8 * i, put(write_nud(meshes)))
    for n in nodes[1:]:
        if n.parent < 0 or n.parent >= n.index:
            raise ValueError("node %d: parents are expected to come first" % n.index)
        rec = bytearray(0x60)
        turns = "TURNTABLE" in n.option
        struct.pack_into(">HhH", rec, 0, names.index(n.model) - 1, n.parent - 1, NODE_TURNS if turns else 0)
        before = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0]
        after = _row3x4(node_matrix(n))
        if turns:
            # the game replaces the node's y rotation by the turn angle
            a, b = Node(), Node()
            a.pos, a.rot, a.scale = [0.0] * 3, [n.rot[0], 0.0, 0.0], n.scale
            b.pos, b.rot, b.scale = n.pos, [0.0, 0.0, n.rot[2]], [1.0] * 3
            before, after = _row3x4(node_matrix(a))[:9], _row3x4(node_matrix(b))
        struct.pack_into(">9f12f", rec, 8, *(before + after))
        o = node_table - 0x20 + 0x60 * (n.index - 1)
        body[o:o + 0x60] = rec
    for k, (model, (joints, anim), skinned) in enumerate(props):
        matrices = put(b"".join(struct.pack(">12f", *anim[f][j]) for f in range(frames) for j in range(joints)), 4)
        table = put(bytes(0x10 * len(skinned)), 4)
        for q, i in enumerate(skinned):
            m = models[model][i]
            palette, weights, indices = m.skin
            inf = b"".join(struct.pack(">4B4f", *([palette[idx[c]] if w[c] > 0 else 0 for c in range(4)] + list(w)))
                           for w, idx in zip(weights, indices))
            struct.pack_into(">HHI", body, table - 0x20 + 0x10 * q, i, len(m.pos), put(inf, 4))
        struct.pack_into(">HHHHII", body, prop_table - 0x20 + 0x10 * k, model - 1, joints, len(skinned), 0, matrices, table)
    while len(body) % 0x20:
        body.append(0)
    header = struct.pack(">4sHHHHHHIIII", SCENE_MAGIC, 1, SCENE_STARTS_TURNED if turned else 0, len(names) - 1,
                         len(nodes) - 1, len(props), frames, model_table, node_table, prop_table, 0x20 + len(body))
    nud = write_nud(models[0], header + bytes(body))
    summary = "%d models, %d placed, %d animated" % (len(names), len(nodes) - 1, len(props))
    return nud, nut, summary


def scene_turned(nud):
    """An animated stage's model with the "turntables start turned round" flag set."""
    off = _u32(nud, 12)
    if not off or nud[off:off + 4] != SCENE_MAGIC:
        raise ValueError("not an animated stage")
    out = bytearray(nud)
    struct.pack_into(">H", out, off + 6, _u16(nud, off + 6) | SCENE_STARTS_TURNED)
    return bytes(out)


SETTING = """# stage settings (converted from Donkey Konga 3: %s)\r
\r
fog-color   0.0   0.0   0.0\r
fog-distance  0.0  1000.0\r
fog-function  fog-off\r
\r
v-angle  %.1f\r
\r
#end\r
"""


def convert(disc, out_dir, log=print, static=False, seasons=None):
    """Convert the seasons of an extracted Donkey Konga 3 disc; returns the folder names made.
    static: bake each stage into one unmoving model instead of an animated scene.
    seasons: only these (names from SEASONS)."""
    made = []
    animator = None
    for season in SEASONS:
        if seasons and season not in seasons:
            continue
        pac = os.path.join(disc, "files", "haikei", season + ".pac")
        res = os.path.join(disc, "files", "Resource", "stage_%s.res" % season)
        if not (os.path.isfile(pac) and os.path.isfile(res)):
            log("  stage %s: not on this disc" % season)
            continue
        pac, res = open(pac, "rb").read(), open(res, "rb").read()
        if not static and animator is None:
            import dk3anim
            try:
                animator = dk3anim.Animator(os.path.join(disc, "sys", "main.dol"))
                log("  reading the props' animations with the game's own code (this takes a minute or two)")
            except (OSError, ValueError) as ex:
                log("  the props' animations cannot be read (%s): making unmoving stages" % ex)
                static = True
        for turned in (False, True):
            name, title = NAMES[(season, turned)]
            if static:
                nud, nut, n = build_model(pac, res, turned)
                what = "%d meshes" % n
            elif not turned:
                nud, nut, what = build_scene(pac, res, False, animator, log)
            else:
                nud = scene_turned(nud)       # the same scene, starting the other way round
            folder = os.path.join(out_dir, name)
            os.makedirs(folder, exist_ok=True)
            for fn, data in (("model_00.nud", nud), ("model_00.nut", nut),
                             ("camera.gyc", camera_path(STATIC_REACH) if static else camera_path()),
                             ("setting.txt", (SETTING % (season + (", turned" if turned else ""), VIEW_ANGLE)).encode("ascii")),
                             ("stage.txt", ("NAME=%s\r\n" % title).encode("ascii"))):
                with open(os.path.join(folder, fn), "wb") as f:
                    f.write(data)
            log("  stage %-8s %-28s %s, model %.2f MB, textures %.2f MB" % (name, title, what, len(nud) / 1e6, len(nut) / 1e6))
            made.append(name)
    return made
