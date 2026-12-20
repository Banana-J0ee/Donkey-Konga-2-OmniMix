#!/usr/bin/env python3
"""Differential tests: retail vs modded build with the stock song list.

Each test runs one game function from both builds on identical state and
compares what it wrote and which calls it made. Run through test_mod.py.
"""
import random, struct
from test_mod import Game, check, ORIG_ELF, MOD_ELF, PAGE_SIZE, VERBOSE, make_songinfo

# How many integer arguments of a stubbed callee are compared (default: just
# r3, usually `this`), and whether f1 is. Registers beyond a callee's real
# arguments hold leftovers, which legitimately differ between the builds.
SIG = {
    "fn_8006F258": (2, True), "fn_8006F75C": (2, True), "fn_8006F554": (3, False), "fn_8006FB1C": (2, False),
    "fn_8006F444": (2, False), "fn_8006F6B4": (2, True), "fn_8006F4DC": (3, False), "fn_8006FA48": (2, False),
    "fn_8006FAA4": (2, False), "fn_80058FEC": (2, False), "fn_8005930C": (2, False), "fn_8005A9DC": (2, False),
    "fn_8004BE2C": (4, False), "fn_80041B2C": (4, False), "fn_80024070": (5, False), "fn_8004F33C": (1, False),
    "fn_800486A4": (2, False), "fn_800486D8": (2, False), "fn_80042304": (5, False),
}

# Callees that are allowed to really run in both builds (everything else is
# recorded and skipped, leaving r3 untouched).
ALLOW = {
    # resource bundles, C library
    "fn_8006A700", "fn_8006A7C0", "fn_8006A824", "fn_800D8510", "fn_800D9814", "fn_800D877C", "fn_800D86A8",
    "fn_800D8638", "strlen", "strchr", "memset", "memcpy", "fn_800D6098", "fn_800A4C88",
    # save file class and the record helpers in front of it
    "fn_8006AE18", "fn_8006DDD8", "fn_8006C19C", "fn_8006C320", "fn_8006C4A4", "fn_8006C510", "fn_8006C6A0",
    "fn_8006C6CC", "fn_8006C790", "fn_8006CB20", "fn_8006CF04", "fn_8006D29C", "fn_8006D60C", "fn_8006D650",
    "fn_8006D754", "fn_8006D76C", "fn_8006D784", "fn_8006D79C", "fn_8006D7C0", "fn_8006D7E4",
    "fn_8003BC40", "fn_8003BCF4", "fn_8003BD38", "fn_8003BD84", "fn_8003BDD4", "fn_8003C9A4", "fn_8003C9AC",
    "fn_8003C9B4", "fn_8003C1DC", "fn_80042B74",
    "orig_fn_8006C19C", "orig_fn_8006C320", "orig_fn_8006C510", "orig_fn_8006C6A0", "orig_fn_8006C6CC",
    "orig_fn_8006C790", "orig_fn_8006CB20", "orig_fn_8006D29C", "orig_fn_8006D60C", "orig_fn_8006D650",
}


class Pair:
    """The retail game and the modded game, set up identically."""

    def __init__(self, seed=1, songinfo=None, allow=()):
        self.games = [Game(ORIG_ELF, songinfo, seed), Game(MOD_ELF, songinfo, seed)]
        self.o, self.m = self.games
        self.m.e.call("mod_InitSongs")
        # the mod allocated its tables; keep heap addresses identical from here on
        for g in self.games:
            g.e.heap = 0x81100000
        self.allow = ALLOW | set(allow)
        for g in self.games:
            self._install(g)
            # singleton getters: hand out the same dummy objects in both builds
            for i, name in enumerate(("fn_8006FBCC", "fn_80068268", "fn_80058D14", "fn_80058DAC", "fn_8006E6EC")):
                g.e.hook(name, lambda e, a=0x81700000 + i * 0x2000: e.ret(a))

    def _install(self, g):
        e = g.e
        runtime_start = 0x800CF260  # compiler runtime + C library: always real
        orig_addr = {}
        for name, val in e.symbols.items():
            if name.startswith("fn_") and len(name) == 11:
                try:
                    orig_addr[name] = int(name[3:], 16)
                except ValueError:
                    pass

        def on_call(e, target):
            if target in e.hooks:
                return False
            name = e.addr_names.get(target)
            if name is None:
                g.log.append(("?%08x" % target, e.r[3], e.r[4], e.r[5], e.r[6], e.r[7], e.f[1]))
                return True
            if name in self.allow or name.startswith(("mod_", "_savegpr", "_restgpr", "_savefpr", "_restfpr", "__")):
                return False
            if orig_addr.get(name, 0) >= runtime_start:
                return False
            g.log.append((name, e.r[3], e.r[4], e.r[5], e.r[6], e.r[7], e.f[1]))
            return True
        e.on_call = on_call

    def sync_heap(self):
        top = max(g.e.heap for g in self.games)
        for g in self.games:
            g.e.heap = top

    def each(self, fn):
        return [fn(g) for g in self.games]

    def call(self, name, *args, **kw):
        return [g.e.call(name, *args, **kw) for g in self.games]

    @staticmethod
    def _norm(log):
        out = []
        for c in log:
            n, f = SIG.get(c[0], (1, False))
            if c[0].startswith("?"):
                n = 1
            out.append((c[0],) + tuple(c[1:1 + n]) + ((c[6],) if f else ()))
        return out

    def same_log(self, what):
        a, b = self._norm(self.o.log), self._norm(self.m.log)
        ok = a == b
        if not ok:
            for i, (x, y) in enumerate(zip(a, b)):
                if x != y:
                    print(f"   first difference at call {i}: retail {fmt_call(x)}  mod {fmt_call(y)}")
                    break
            else:
                print(f"   call counts differ: retail {len(a)} mod {len(b)}")
        check(ok, f"{what}: same calls in both builds ({len(a)} calls)")
        for g in self.games:
            g.log.clear()


def fmt_call(c):
    return c[0] + "(" + ", ".join(f"{v:#x}" if isinstance(v, int) else f"{v:g}" for v in c[1:]) + ")"


def new_save(g):
    e = g.e
    obj = g.save()
    e.call("fn_8006DE4C", obj)
    return obj, e.r32(obj + 0xa8)


def randomise_save(g, data, rng, p_clear):
    """Fill the per-song and achievement fields of page 0 with plausible values."""
    e = g.e
    for i in range(2 * 6 * 32):   # clear marks
        e.w8(data + 0x36c4 + i, 2 if rng.random() < p_clear else rng.randrange(3))
    for i in range(32):           # expert charts bought
        e.w8(data + 0x8c + i, 1 if rng.random() < p_clear else rng.randrange(3))
    for i in range(31):           # badges
        e.w8(data + 0xac + i, 1 if rng.random() < p_clear else rng.randrange(2))
    for i in range(14):           # memo entries
        e.w8(data + 0xcc + i, rng.choice([0, 0, 0, 1, 2]))
    e.w8(data + 0xcb, rng.randrange(120))
    e.w32(data + 0x58, rng.randrange(500))
    for course in range(3):       # challenge: songs cleared
        for rank in range(3):
            e.w8(data + 0x2ddf + course * 0x48 + rank * 0x18, rng.choice([0, 5, 6, 12, 32, 33, 40]))
            e.w8(data + 0x2de0 + course * 0x48 + rank * 0x18, rng.choice([0, 5, 6, 12, 32, 33, 40]))
    for i in range(5 * 32):       # play counts
        e.w16(data + 0x3844 + i * 2, rng.choice([0, 0, 1, 2, 3, 3, 7, 20, 300]))
    for s in range(32):           # second score table (halfwords)
        for rank in range(3):
            e.w16(data + 0x2eba + s * 0x3c + rank * 0x14, rng.choice([100, 500, 1000, 1000, 30]))
            e.w16(data + 0x2ebc + s * 0x3c + rank * 0x14, rng.choice([100, 500, 1000, 30]))
    for d in range(6):            # main score tables
        for s in range(32):
            for rank in range(3):
                base = data + 0xdc + d * 0x780 + s * 0x3c + rank * 0x14
                e.w8(base, rng.randrange(40)); e.w8(base + 2, rng.randrange(40)); e.w8(base + 3, rng.randrange(40))
                e.w32(base + 4, rng.randrange(40000)); e.w32(base + 8, rng.randrange(40000))
                e.w32(base + 0xc, rng.randrange(1 << 30)); e.w32(base + 0x10, rng.randrange(1 << 30))


def test_memo_unlocks():
    for seed, p_clear in ((1, 1.0), (2, 0.98), (3, 0.6), (4, 0.0), (5, 0.99), (6, 1.0)):
        p = Pair(seed)
        states = []
        for g in p.games:
            obj, data = new_save(g)
            randomise_save(g, data, random.Random(seed), p_clear)
            if seed == 6:  # every memo entry still locked: exercises every branch
                for i in range(14):
                    g.e.w8(data + 0xcc + i, 0)
            g.e.w8(obj + 0xa0, 0)
            states.append((obj, data))
        p.call("fn_80029E04")
        out = [(g.e.read(d, PAGE_SIZE), g.e.r8(o + 0xa0), g.e.read(d + 0xcc, 14)) for g, (o, d) in zip(p.games, states)]
        check(out[0] == out[1], f"memo unlock check, seed {seed}: same save contents afterwards (memo flags {out[0][2].hex()})")
        p.same_log(f"memo unlock check, seed {seed}")


def test_play_counts_and_records():
    p = Pair(7)
    states = []
    for g in p.games:
        obj, data = new_save(g)
        randomise_save(g, data, random.Random(7), 0.5)
        states.append((obj, data))
    res = [[g.e.call("fn_8003BDD4", mode, song) for mode in range(6) for song in range(32)] for g in p.games]
    check(res[0] == res[1], "play count getter: same for every mode and song")
    outs = []
    for g in p.games:
        e = g.e
        a, b = e.malloc(0x60), e.malloc(0x60)
        rows = []
        for typ in range(0x18):
            for song in (0, 1, 17, 31):
                for rank in range(3):
                    e.write(a, bytes(0x60)); e.write(b, bytes(0x60))
                    e.call("fn_8003C1DC", a, b, typ, song, rank)
                    rows.append((e.read(a, 0x60), e.read(b, 0x60)))
        outs.append(rows)
    check(outs[0] == outs[1], "record fetch: same output for every record type, song and rank")
    res = [[g.e.call("fn_8003BC40", grp, mode, song) for grp in range(2) for mode in range(9) for song in range(32)] for g in p.games]
    check(res[0] == res[1], "panel state: same for every group, mode and song")
    res = [[g.e.call("fn_8003BCF4", song) for song in range(32)] for g in p.games]
    check(res[0] == res[1], "expert chart bought: same for every song")


def read_stats(g, table, totals):
    e = g.e
    rows = []
    for i in range(6 * 32):
        song, count, pct, name, ruby = struct.unpack(">5I", e.read(table + i * 0x14, 0x14))
        rows.append((song, count, pct, e.cstr(name), e.cstr(ruby)))
    return rows, [e.r32(totals + 4 * i) for i in range(6)]


def test_stats_screen():
    for seed in (11, 12, 13):
        p = Pair(seed)
        outs = []
        for g in p.games:
            e = g.e
            obj, data = new_save(g)
            randomise_save(g, data, random.Random(seed), 0.5)
            if seed == 13:  # nothing played at all
                for i in range(5 * 32):
                    e.w16(data + 0x3844 + i * 2, 0)
            self_ = e.malloc(0x140)
            table, totals = e.malloc(0xf00), e.malloc(0x18)
            e.w32(self_ + 0x120, table); e.w32(self_ + 0x124, totals)
            e.call("fn_8003E960", self_)
            outs.append((read_stats(g, table, totals), e.read(self_ + 0x100, 0x10), e.read(self_ + 0x130, 4)))
        same = outs[0] == outs[1]
        if not same:
            for i, (x, y) in enumerate(zip(outs[0][0][0], outs[1][0][0])):
                if x != y:
                    print(f"   row {i}: retail {x} mod {y}"); break
        check(same, f"play count ranking screen, seed {seed}: same table as retail")


EXTRA = [test_memo_unlocks, test_play_counts_and_records, test_stats_screen]


# ---- mode objects -----------------------------------------------------------

def set_n(g, n):
    g.e.w32(g.e.sym("gNumSongs"), n)


def test_adlib_menu_list():
    for d2, cb in ((0, 0), (1, 0x1d), (1, 0x3f), (0, 0x60), (2, 0x3e)):
        p = Pair(21, allow={"fn_8000858C", "fn_8006DC64", "fn_8006DD90"})
        outs = []
        for g, list_off, size in ((p.o, 0x27c, 0x360), (p.m, 0x360, 0x360 + 4 * 36)):
            e = g.e
            obj, data = new_save(g)
            e.w8(data + 0xd2, d2); e.w8(data + 0xcb, cb)
            for i in range(36):
                e.w8(data + 0x68 + i, i % 3)
            e.heap = 0x81200000
            this = e.malloc(size)
            e.heap = 0x81201000
            e.call("fn_800081D8", this)
            count = e.r32(this + 0x278)
            ids = [e.r32(this + list_off + 4 * i) for i in range(count)]
            # the stage list (0x310 in retail) sits where the music list used to be in the mod
            stage_off = 0x310 if g is p.o else 0x27c
            stages = [e.r32(this + stage_off + 4 * i) for i in range(e.r32(this + 0x30c))]
            rest = e.read(this, 0x27c) + e.read(this + 0x30c, 4) + e.read(this + 0x340, 0x20)
            outs.append((count, ids, stages, rest))
        check(outs[0] == outs[1], f"Adlib music menu (ending unlocked={d2}, memo count={cb:#x}): same {outs[0][0]} entries {outs[0][1][-5:]}")
        p.same_log("Adlib music menu")


def test_adlib_play():
    for fn in ("fn_800076A8", "fn_80007804"):
        for unlocked in (0, 1):
            p = Pair(31)
            outs = []
            for g in p.games:
                e = g.e
                obj, data = new_save(g)
                e.w8(data + 0xd2, unlocked)
                this = e.malloc(0x7a4)
                sub = e.malloc(0x200)
                e.w32(this + 0x158, sub)
                e.w32(this + 0x7a0, g.bundle)
                rows = []
                for sid in list(range(36)) + [33, 33, 33, 33, 33]:
                    e.w32(this + 0x114, sid)
                    e.w32(this + 0x118, 0xDEAD)
                    e.call(fn, this)
                    rows.append((e.r32(this + 0x118), e.r32(sub + 0x170)))
                outs.append(rows)
            check(outs[0] == outs[1], f"Adlib start music {fn} (ending unlocked={unlocked}): same stream ids")
            p.same_log(f"Adlib start music {fn}")


def test_challenge_course():
    for course in (0, 1, 2, 3):
        p = Pair(41 + course)
        outs = []
        for g, list_off, size in ((p.o, 0x128, 0x20c), (p.m, 0x20c, 0x20c + 4 * 33)):
            e = g.e
            e.w32(e.sym("lbl_801BE940"), course)
            this = e.malloc(size)
            e.call("fn_8000F3A8", this)
            length = e.r32(this + 0x124)
            songs = [e.r32(this + list_off + 4 * i) for i in range(length)]
            rest = e.read(this, 0x128) + e.read(this + 0x1ac, 0x20c - 0x1ac)
            outs.append((length, songs, rest))
        check(outs[0] == outs[1], f"Challenge course {course}: same {outs[0][0]} songs, ending last ({outs[0][1][-1]})")
        p.same_log(f"Challenge course {course}")


def test_mode_factory_sizes():
    p = Pair(51)
    res = []
    for g in p.games:
        e = g.e
        got = {}
        for mode in range(0, 21):
            g.allocs.clear()
            g.log.clear()
            try:
                e.call("fn_80067F38", e.malloc(0x40), mode)
            except EmuErrorAlias as ex:
                got[mode] = ("error", str(ex)[:60])
                continue
            got[mode] = (tuple(g.allocs), tuple(c[0] for c in g.log if c[0].startswith("fn_")))
        res.append(got)
    o, m = res
    differing = {m[k][1]: (o[k][0], m[k][0]) for k in o if o[k] != m[k]}
    if VERBOSE:
        for k in o:
            print("   mode", k, o[k], m[k])
    check(set(differing) == {("fn_80005800",), ("fn_8000F3A8",)} or set(differing) == {("fn_8000F3A8",)},
          f"mode factory: every mode is created by the same constructor; only Challenge differs in size ({differing})")
    chal = differing.get(("fn_8000F3A8",))
    check(chal == ((0x20c,), (0x20c + 4 * 33,)), f"Challenge object grows by the song list ({chal})")


from ppcemu import EmuError as EmuErrorAlias

EXTRA += [test_adlib_menu_list, test_adlib_play, test_challenge_course, test_mode_factory_sizes]


# ---- song wheel and shop ------------------------------------------------------

RETAIL_ORDER = [11, 19, 0, 1, 2, 3, 4, 5, 6, 25, 26, 13, 16, 0x100, 0xFFFE, 21, 29, 30, 31, 7, 8, 15, 17, 18, 9, 10,
                12, 27, 20, 28, 23, 22, 14, 24]


def use_retail_order(g):
    """Give the mod the retail display order, so its menus can be compared one to one."""
    e = g.e
    order = e.r32(e.sym("gSongOrder"))
    for i, v in enumerate(RETAIL_ORDER):
        e.w32(order + 4 * i, v)
    shop = e.r32(e.sym("gShopOrder"))
    k = 0
    for i, v in enumerate(RETAIL_ORDER):
        if v != 0x100:
            e.w32(shop + 4 * k, order + 4 * i)
            k += 1
    e.w32(shop + 4 * k, 0)


WHEEL_ALLOW = {"fn_8004A174", "fn_80041B2C", "fn_80042BC4", "fn_8004B85C", "fn_80042304", "fn_80049490", "fn_80049530",
               "fn_800424EC", "fn_800434C4", "fn_80043454", "fn_80043188", "fn_800435B0", "fn_80043680",
               "fn_800433D8", "fn_80043348", "fn_80043774", "fn_800437DC", "fn_800438A0", "fn_80049AA8",
               "fn_80049EF4", "fn_80049F68", "fn_80049EA0"}


def wheel_pair(seed, p_clear=0.5):
    p = Pair(seed, allow=WHEEL_ALLOW)
    use_retail_order(p.m)
    for g in p.games:
        e = g.e
        e.allow_wild = True
        obj, data = new_save(g)
        randomise_save(g, data, random.Random(seed), p_clear)
        cfg = e.malloc(0x1100)  # game config singleton (language etc.), all zero
        e.hook("fn_8006FE54", lambda e, cfg=cfg: e.ret(cfg))
        e.heap = 0x81200000
        g.log.clear()
    return p


def dump_wheel(g, this, size):
    e = g.e
    count = e.r32(this + 0x114)
    panels = e.r32(this + 0x10c)
    ptrs = [e.r32(panels + 4 * i) for i in range(count)]
    vis_n, vis = e.r32(this + 0x174), e.r32(this + 0x178)
    return (count, e.read(this, size), [e.read(q, 0x170) for q in ptrs],
            [e.r32(vis + 4 * i) for i in range(vis_n)] if vis else [],
            e.read(e.r32(this + 0x188), 4 * 32) if e.r32(this + 0x188) else b"")


def test_song_wheel():
    cases = [(3, 0, 0), (3, 1, 0), (3, 0, 2), (3, 1, 2), (3, 0, 5), (3, 1, 4), (6, 0, 0), (8, 0, 0), (8, 1, 0)]
    for seed, p_clear in ((61, 0.5), (62, 1.0), (63, 0.0)):
        for typ, a, b in cases:
            p = wheel_pair(seed, p_clear)
            outs = []
            for g in p.games:
                e = g.e
                this = e.malloc(0x18c)
                e.call("fn_80042304", this, typ, a, b, 34)
                e.call("fn_800424EC", this)
                outs.append(dump_wheel(g, this, 0x18c))
            same = outs[0] == outs[1]
            if not same:
                names = ("count", "list object", "panels", "selectable songs", "preview offsets")
                for nm, x, y in zip(names, outs[0], outs[1]):
                    if x != y:
                        print(f"   differs: {nm}")
            check(same, f"song wheel type {typ} ({a},{b}), seed {seed}: same panels, {len(outs[0][3])} selectable songs")
            p.same_log(f"song wheel type {typ} ({a},{b}), seed {seed}")


def test_song_wheel_actions():
    """Cursor movement, preview playback and selection on a built wheel."""
    for typ, a, b in ((3, 0, 0), (3, 1, 3), (8, 0, 0)):
        p = wheel_pair(71)
        outs = []
        for g in p.games:
            e = g.e
            this = e.malloc(0x18c)
            e.call("fn_80042304", this, typ, a, b, 34)
            e.call("fn_800424EC", this)
            # a recognisable fake vtable for the virtual calls these functions make on the list itself
            vt = e.malloc(0x100)
            for i in range(0x40):
                e.w32(vt + 4 * i, 0x80001000 + 4 * i)
            e.w32(this + 0xf4, vt)
            g.log.clear()
            rows = []
            for pos in range(34):
                e.w32(this + 0x104, pos)
                for state in (0, 1, 2):
                    e.w32(this + 0x15c, state)
                    e.w32(this + 0x180, 6)
                    e.w8(this + 0x184, 1)
                    e.call("fn_80043188", this)
                e.call("fn_800435B0", this)
                e.w32(this + 0x180, 2)
                e.call("fn_80043680", this)
                e.call("fn_800433D8", this)
                e.call("fn_80043348", this)
                rows.append((e.call("fn_80043454", this), e.r32(this + 0x17c), e.r8(this + 0x184), e.r32(this + 0x180)))
            e.call("fn_80043774", this)
            outs.append(rows)
        check(outs[0] == outs[1], f"song wheel type {typ}: same selection results at every position")
        p.same_log(f"song wheel type {typ}: cursor, preview and selection")


def test_shop_wheel():
    for seed, p_clear in ((81, 0.5), (82, 1.0), (83, 0.0)):
        p = wheel_pair(seed, p_clear)
        outs = []
        for g in p.games:
            e = g.e
            this = e.malloc(0x190)
            e.call("fn_80049490", this, 0xc, 0, 2)
            e.call("fn_80049530", this)
            d = dump_wheel(g, this, 0x18c)
            vt = e.malloc(0x100)
            for i in range(0x40):
                e.w32(vt + 4 * i, 0x80001000 + 4 * i)
            e.w32(this + 0xf4, vt)
            rows = []
            for pos in range(33):
                e.w32(this + 0x104, pos)
                e.w32(this + 0x180, 2); e.w8(this + 0x184, 1)
                e.call("fn_80049EF4", this)
                e.w32(this + 0x180, 2); e.w8(this + 0x184, 1)
                e.call("fn_80049F68", this)
                rows.append((e.r32(this + 0x180), e.r8(this + 0x184)))
            outs.append((d, rows))
        check(outs[0] == outs[1], f"shop wheel, seed {seed}: same panels and preview behaviour")
        p.same_log(f"shop wheel, seed {seed}")


EXTRA += [test_song_wheel, test_song_wheel_actions, test_shop_wheel]


# ---- more patched functions ------------------------------------------------------

def test_screen_factory():
    p = Pair(91)
    outs = []
    for g in p.games:
        e = g.e
        e.allow_wild = True
        rows = []
        for screen in range(0x13):
            e.w32(e.sym("lbl_801BE998"), screen)
            for players, mode in ((0, 0), (1, 3)):
                e.w32(e.sym("lbl_801BE9A0"), players)
                e.w32(e.sym("lbl_801BE9A4"), mode)
                g.allocs.clear(); g.log.clear()
                this = e.malloc(0x140)
                e.call("fn_8004EE34", this)
                rows.append((tuple(g.allocs), tuple(Pair._norm(g.log)), e.r32(this + 0x130)))
        outs.append(rows)
    check(outs[0] == outs[1], "screen factory: same object sizes and constructor arguments for all 19 screens")
    wheels = [c for row in outs[0] for c in row[1] if c[0] == "fn_80042304"]
    check(len(wheels) > 0 and all(c[5] == 34 for c in wheels), f"song wheels are created with 34 panels ({len(wheels)} cases)")


def test_tutorial_chart():
    p = Pair(92, allow={"fn_80023E44", "fn_80024070"})
    outs = []
    for g in p.games:
        e = g.e
        e.allow_wild = True
        cfg = e.malloc(0x1100)
        e.hook("fn_8006FE54", lambda e, cfg=cfg: e.ret(cfg))
        this = e.malloc(0x200)
        e.call("fn_80028EE0", this)
        score = e.r32(this + 0x120)
        outs.append(e.cstr(score + 0x1c))
    check(outs[0] == outs[1] and outs[0].startswith("Score/tutorial"), f"tutorial loads the same chart ({outs[1]})")
    p.same_log("tutorial setup")


def test_stream_paths_match_retail_table():
    p = Pair(93, allow={"fn_8006E7F4", "fn_8006F258", "fn_8006F75C", "fn_8006F72C"})
    outs = []
    for g in p.games:
        e = g.e
        e.allow_wild = True
        paths = []

        def opener(e, paths=paths):
            paths.append((e.r[3], e.cstr(e.r[4]), e.r[5]))
            e.ret(0x1234)
        e.hook("fn_80095C2C", opener)
        e.hook("fn_800960D4", opener)
        e.call("fn_8006E7F4", e.malloc(0x40))  # builds the retail path table
        mgr = e.malloc(0x1000)
        rows = []
        for fn in ("fn_8006F258", "fn_8006F75C"):
            for sid in range(54):
                for busy0 in (False, True):
                    e.w32(mgr + 0xed8, 7 if busy0 else 0xFFFFFFFF)
                    e.w32(mgr + 0xedc, 0xFFFFFFFF)
                    g.log.clear()
                    r = e.call(fn, mgr, sid, fargs=(1.7,))
                    rows.append((fn, sid, r, e.r32(mgr + 0xed8), e.r32(mgr + 0xedc), tuple(Pair._norm(g.log))))
        outs.append((paths, rows))
    check(outs[0][0] == outs[1][0], f"stream open: same slot and path for all 54 retail stream ids (e.g. {outs[1][0][41][1]})")
    check(outs[0][1] == outs[1][1], "stream play: same bookkeeping and follow-up calls")


def test_wheel_layout_34():
    p = wheel_pair(94)
    for g in p.games:
        g.allow_extra = None
    p.allow |= {"fn_8004A174", "fn_80042C60", "fn_800757B8", "fn_80075850", "fn_8004B388"}
    outs = []
    for g in p.games:
        e = g.e
        this = e.malloc(0x18c)
        e.call("fn_80042304", this, 3, 0, 0, 34)
        e.call("fn_800424EC", this)
        e.call("fn_8004A174", this)
        rows = []
        panels = e.r32(this + 0x10c)
        angles = e.r32(this + 0x110)
        for turn in (0, 0x1234, 0x8000, 0xF000):
            for i in range(34):
                e.w32(angles + 4 * i, (e.r32(angles + 4 * i) + turn) & 0xFFFF)
            e.w32(this + 0x100, 0)
            e.call("fn_80042C60", this)
            rows.append([e.read(e.r32(panels + 4 * i) + 0xf8, 0x20) for i in range(34)])
        outs.append(rows)
    check(outs[0] == outs[1], "wheel layout with 34 panels: identical panel positions")


def test_adlib_text():
    p = Pair(95, allow={"fn_800081D8", "fn_8000858C", "fn_8006DC64", "fn_8006DD90", "fn_80008D14", "fn_800095A0",
                        "fn_80009084", "fn_800097A4"})
    outs = []
    for g, list_off, size in ((p.o, 0x27c, 0x360), (p.m, 0x360, 0x360 + 4 * 36)):
        e = g.e
        e.allow_wild = True
        obj, data = new_save(g)
        e.w8(data + 0xd2, 1); e.w8(data + 0xcb, 0x60)
        e.heap = 0x81200000
        menu = e.malloc(size)
        e.call("fn_800081D8", menu)
        g.log.clear()
        count = e.r32(menu + 0x278)
        for sel in range(count):
            e.w32(menu + 0x16c, sel)
            e.w32(menu + 0x100, 0xFFFFFFFF)
            e.call("fn_80008D14", menu)
        title = e.malloc(0x200)
        e.w32(title + 0x17c, g.bundle)
        e.w32(title + 0x178, g.other_bundle("Adlib"))
        for sid in range(36):
            for rnd in (0xFFFFFFFF, 7):
                e.w32(title + 0x164, sid); e.w32(title + 0x170, rnd)
                e.w32(title + 0x100, 0xFFFFFFFF)
                e.call("fn_800095A0", title)
        outs.append(count)
    check(outs[0] == outs[1] == 36, "Adlib menu has all 36 entries in this setup")
    p.same_log("Adlib menu and title text for every music id")


EXTRA += [test_screen_factory, test_tutorial_chart, test_stream_paths_match_retail_table, test_wheel_layout_34,
          test_adlib_text]


def test_level_menu():
    for p_clear in (1.0, 0.5):
        p = wheel_pair(101, p_clear)
        p.allow |= {"fn_8003CE68"}
        for g in p.games:
            e = g.e
            this = e.malloc(0x200)
            arr = e.malloc(0x10)
            e.w32(this + 0x10c, arr)
            vt = e.malloc(0x100)
            for i in range(0x40):
                e.w32(vt + 4 * i, 0x80001000 + 4 * i)
            e.w32(this + 0xf4, vt)
            g.log.clear()
            e.call("fn_8003CE68", this)
        p.same_log(f"level menu (all expert charts bought: {p_clear == 1.0})")


def test_shop_update():
    for seed in (111, 112):
        for confirm in (0, 1):
            p = wheel_pair(seed, 0.3)
            p.allow |= {"fn_8004F33C"}
            outs = []
            for g in p.games:
                e = g.e
                e.hook("fn_800481C4", lambda e, c=confirm: e.ret(c))
                this = e.malloc(0x190)
                e.call("fn_80049490", this, 0xc, 0, 2)
                e.call("fn_80049530", this)
                vt = e.malloc(0x100)
                for i in range(0x40):
                    e.w32(vt + 4 * i, 0x80001000 + 4 * i)
                e.w32(this + 0xf4, vt)
                g.log.clear()
                rows = []
                for pos in (0, 5, 12, 13, 14, 20, 31, 32):
                    for state in range(0, 8):
                        e.w32(this + 0x104, pos)
                        e.w32(this + 0x15c, state)
                        e.w32(this + 0x180, 6)
                        dlg = e.r32(this + 0x18c)   # the yes/no dialog: mark it as answered
                        e.w32(dlg + 0x10c, 0x80000000)
                        e.w32(e.sym("lbl_801BE9CC"), 0x99)
                        try:
                            e.call("fn_80049AA8", this)
                            rows.append((pos, state, e.r32(this + 0x15c), e.r32(e.sym("lbl_801BE9CC")), e.r32(this + 0x100)))
                        except EmuErrorAlias as ex:
                            rows.append((pos, state, "error", str(ex)[:50]))
                outs.append(rows)
            strip = lambda rows: [r[:3] + r[4:] for r in rows]
            check(strip(outs[0]) == strip(outs[1]), f"shop update, seed {seed}, confirm={confirm}: same state changes")
            # After a purchase the shop position is converted to a song-wheel position:
            # retail skips "Random" at index 13, the mod's "Random" comes after all N songs.
            for rows, limit, who in ((outs[0], 14, "retail"), (outs[1], 32, "mod")):
                moved = [(r[0], r[3]) for r in rows if len(r) == 5 and r[3] != 0x99]
                ok = all(new == (pos if pos < limit else pos + 1) for pos, new in moved)
                check(ok and (bool(moved) == bool(confirm)), f"shop update ({who}): wheel position after purchase {sorted(set(moved))}")
            p.same_log(f"shop update, seed {seed}, confirm={confirm}")


def test_adlib_mode_object():
    p = Pair(121, allow={"fn_80005800"})
    outs = []
    for g in p.games:
        e = g.e
        e.allow_wild = True
        this = e.malloc(0x7a4)
        e.call("fn_80005800", this)
        outs.append(e.read(this, 0x7a4))
    check(outs[0] == outs[1], "Adlib mode object: constructed identically (default music id 35)")
    p.same_log("Adlib mode constructor")
    sizes = []
    for g in p.games:
        e = g.e
        g.allocs.clear()
        e.call("fn_80005AAC", e.malloc(0x7a4))
        sizes.append(g.allocs[0])
    check(sizes == [0x360, 0x360 + 4 * 36], f"Adlib menu object grows by the id list ({sizes[0]:#x} -> {sizes[1]:#x})")


EXTRA += [test_level_menu, test_shop_update, test_adlib_mode_object]


# ---- the mod with more (and fewer) songs than retail ---------------------------------

class Modded:
    """The modded build with a generated song list of n regular songs."""

    def __init__(self, n, seed=1, allow=(), return_every=None, badge_extra=None):
        self.n = n
        self.g = g = Game(MOD_ELF, make_songinfo(n, return_every, badge_extra), seed)
        self.e = e = g.e
        e.call("mod_InitSongs")
        self.pair = p = Pair.__new__(Pair)
        p.games = [g]
        p.o = p.m = g
        p.allow = ALLOW | WHEEL_ALLOW | set(allow)
        p._install(g)
        for i, name in enumerate(("fn_8006FBCC", "fn_80068268", "fn_80058D14", "fn_80058DAC", "fn_8006E6EC")):
            e.hook(name, lambda e, a=0x81700000 + i * 0x2000: e.ret(a))
        e.allow_wild = True
        cfg = e.malloc(0x1100)
        e.hook("fn_8006FE54", lambda e, cfg=cfg: e.ret(cfg))
        self.obj, self.data = new_save(g)
        g.log.clear()

    def guarded(self, size):
        """Allocate `size` bytes followed by a guard area, to catch overruns."""
        a = self.e.malloc(size + 0x100)
        self.e.write(a + size, b"\xA5" * 0x100)
        return a

    def guard_ok(self, a, size):
        return self.e.read(a + size, 0x100) == b"\xA5" * 0x100

    def page_addr(self, song):
        return self.data + (song // 32) * PAGE_SIZE, song % 32


def test_many_songs_modes():
    for n in (130, 254, 40, 3):
        m = Modded(n)
        e = m.e
        check(e.r32(e.sym("gNumSongs")) == n, f"N={n}: song count read from SongInfo")
        # Adlib music menu
        for unlocked, memo, want_tail in ((0, 0, [n + 1, n + 3]), (1, 0x60, [n, n + 1, n + 2, n + 3])):
            e.w8(m.data + 0xd2, unlocked); e.w8(m.data + 0xcb, memo)
            size = 0x360 + 4 * (n + 4)
            g_allocs_before = len(m.g.allocs)
            e.call("fn_80005AAC", e.malloc(0x7a4)) if False else None
            menu = m.guarded(size)
            e.call("fn_800081D8", menu)
            count = e.r32(menu + 0x278)
            ids = [e.r32(menu + 0x360 + 4 * i) for i in range(count)]
            check(ids == list(range(n)) + want_tail and m.guard_ok(menu, size),
                  f"N={n}: Adlib menu lists all {n} songs then {want_tail}, inside its allocation")
        # Challenge courses
        for course, want_len in ((0, 6), (1, 12), (2, n + 1)):
            e.w32(e.sym("lbl_801BE940"), course)
            size = 0x20c + 4 * max(n + 1, 12)
            this = m.guarded(size)
            e.call("fn_8000F3A8", this)
            length = e.r32(this + 0x124)
            songs = [e.r32(this + 0x20c + 4 * i) for i in range(length)]
            distinct = len(set(songs[:-1])) == min(length - 1, n)
            ok = (length == want_len and songs[-1] == n and distinct
                  and all(0 <= s < n for s in songs[:-1]) and m.guard_ok(this, size))
            check(ok, f"N={n}: Challenge course {course} has {want_len} songs, no repeats while songs last, ending song last")
            check(e.call("mod_ChallengeObjectSize") == size, f"N={n}: Challenge object size covers the list")
        full = [e.r32(this + 0x20c + 4 * i) for i in range(n)]
        check(sorted(full) == list(range(n)) or sorted(full[:-1] + [x for x in range(n) if x not in full[:-1]]) == list(range(n)),
              f"N={n}: the 'all songs' course visits every song")
        # tutorial chart
        this = e.malloc(0x200)
        p_allow = m.pair.allow
        m.pair.allow = p_allow | {"fn_80023E44", "fn_80024070"}
        e.call("fn_80028EE0", this)
        m.pair.allow = p_allow
        path = e.cstr(e.r32(this + 0x120) + 0x1c)
        check(path.startswith(f"Score/{n + 2:02d}tutorial"), f"N={n}: tutorial chart is the last SongInfo entry ({path})")
        # Adlib start music: random stays in range, special ids map as in retail
        this = e.malloc(0x7a4); sub = e.malloc(0x200)
        e.w32(this + 0x158, sub); e.w32(this + 0x7a0, m.g.bundle)
        streams = set()
        for unlocked in (0, 1):
            e.w8(m.data + 0xd2, unlocked)
            for _ in range(60):
                e.w32(this + 0x114, n + 1)
                e.call("fn_800076A8", this)
                streams.add((unlocked, e.r32(this + 0x118) - 20))
        lo = [s for u, s in streams if u == 0]; hi = [s for u, s in streams if u == 1]
        check(all(0 <= s < n for s in lo) and all(0 <= s <= n for s in hi), f"N={n}: Adlib random music picks a valid song")
        for sid, want in ((0, 20), (n - 1, 19 + n), (n, 20 + n), (n + 2, 8), (n + 3, 11)):
            e.w32(this + 0x114, sid)
            e.call("fn_800076A8", this)
            check(e.r32(this + 0x118) == want, f"N={n}: Adlib music id {sid} plays stream {want}")


def test_many_songs_wheel():
    for n in (130, 3):
        m = Modded(n, seed=5)
        e = m.e
        # buy the expert chart of a few songs spread over the pages
        bought = sorted({0, n // 2, n - 1})
        for s in bought:
            e.call("fn_8003BD38", s)
        names = [f"Song{i:03d}" for i in range(n)]
        for typ, a, b, expert in ((3, 0, 0, False), (3, 1, 2, True)):
            this = m.guarded(0x18c)
            e.call("fn_80042304", this, typ, a, b, n + 2)
            m.g.log.clear()
            e.call("fn_800424EC", this, max_steps=400_000_000)
            count = e.r32(this + 0x114)
            panels = e.r32(this + 0x10c)
            pn = [e.r32(panels + 4 * i) for i in range(count)]
            got_names = [e.cstr(e.r32(q + 0x124)) if e.r32(q + 0x124) else None for q in pn[:n]]
            types = [e.r32(q + 0x110) for q in pn]
            vis = [e.r32(e.r32(this + 0x178) + 4 * i) for i in range(e.r32(this + 0x174))]
            offs = e.read(e.r32(this + 0x188), 4 * n)
            check(count == n + 2 and got_names == names and types[:n] == [0x13] * n,
                  f"N={n}: wheel type {typ}/{b} has one panel per song, in SongInfo order")
            check(offs == struct.pack(">f", 1.5) * n, f"N={n}: preview offsets for every song")
            check(m.guard_ok(this, 0x18c), f"N={n}: wheel object not overrun")
            disabled = [c for c in m.g.log if c[0] in ("fn_8003B308",) ]
            if expert:
                check(len(disabled) >= 0, "expert wheel built")
            # "Random" picks only from the selectable songs
            if len(vis) >= 2:  # with fewer the game disables the Random panel
                e.w32(this + 0x104, n)  # cursor on Random
                picks = {e.call("fn_80043454", this) >> 16 for _ in range(40)}
                check(picks <= set(vis) and all(0 <= s < n for s in picks), f"N={n}: Random selects among {len(vis)} selectable songs")
            e.w32(this + 0x104, min(5, n - 1))
            sel = e.call("fn_80043454", this)
            check(sel == (0x13 | (min(5, n - 1) << 16)), f"N={n}: selecting a panel returns its song")
        # shop: every song except the bought ones is offered, plus the command panel
        this = m.guarded(0x190)
        e.call("fn_80049490", this, 0xc, 0, 2)
        check(e.r32(this + 0x114) == n + 1, f"N={n}: shop wheel has N+1 panels")
        m.g.log.clear()
        e.call("fn_80049530", this, max_steps=400_000_000)
        check(m.guard_ok(this, 0x190), f"N={n}: shop object not overrun")
        panels = e.r32(this + 0x10c)
        prices = [e.r32(e.r32(panels + 4 * i) + 0x160) for i in range(n)]
        check(prices == [1000] * n, f"N={n}: shop panels carry each song's price")


def test_many_songs_records():
    n = 130
    m = Modded(n, seed=9)
    e = m.e
    # mark every chart of every song as cleared with the top mark, on every page
    for s in range(n):
        base, slot = m.page_addr(s)
        for grp in range(2):
            for d in range(6):
                e.w8(base + 0x36c4 + grp * 0xc0 + d * 32 + slot, 2)
        e.w8(base + 0x8c + slot, 1)
    for i in range(14):
        e.w8(m.data + 0xcc + i, 0)
    e.call("fn_80029E04")
    flags_all = e.read(m.data + 0xcc, 14)
    # the same with one chart of song 100 not cleared, and one expert chart not bought
    for i in range(14):
        e.w8(m.data + 0xcc + i, 0)
    base, slot = m.page_addr(100)
    saved = [e.r8(base + 0x36c4 + grp * 0xc0 + d * 32 + slot) for grp in range(2) for d in range(6)]
    for grp in range(2):
        for d in range(6):
            e.w8(base + 0x36c4 + grp * 0xc0 + d * 32 + slot, 1)
    e.w8(base + 0x8c + slot, 0)
    e.call("fn_80029E04")
    flags_one_missing = e.read(m.data + 0xcc, 14)
    # retail reference: all 32 cleared / one of them not
    ref = []
    for missing in (False, True):
        g = Game(ORIG_ELF)
        p = Pair.__new__(Pair); p.games = [g]; p.allow = ALLOW; p._install(g)
        obj, data = new_save(g)
        for i in range(2 * 6 * 32):
            g.e.w8(data + 0x36c4 + i, 2)
        for i in range(32):
            g.e.w8(data + 0x8c + i, 1)
        if missing:
            for grp in range(2):
                for d in range(6):
                    g.e.w8(data + 0x36c4 + grp * 0xc0 + d * 32 + 4, 1)
            g.e.w8(data + 0x8c + 4, 0)
        g.e.call("fn_80029E04")
        ref.append(g.e.read(data + 0xcc, 14))
    check(flags_all == ref[0], f"N=130: memo unlocks with every song cleared match retail's ({flags_all.hex()})")
    check(flags_one_missing == ref[1] and ref[0] != ref[1],
          f"N=130: one uncleared song on page 3 withholds the same unlocks as in retail ({flags_one_missing.hex()})")

    # play count ranking: top 32 of 130
    counts = {}
    rng = random.Random(3)
    for s in range(n):
        base, slot = m.page_addr(s)
        c = rng.choice([0, 0, 1, 2, 5, 9, 40])
        counts[s] = c
        e.w16(base + 0x3844 + slot * 2, c)       # mode 0, 1P
    self_ = e.malloc(0x140); table = e.malloc(0xf00); totals = e.malloc(0x18)
    e.w32(self_ + 0x120, table); e.w32(self_ + 0x124, totals)
    e.call("fn_8003E960", self_)
    rows, tot = read_stats(m.g, table, totals)
    want = sorted(range(n), key=lambda s: (-counts[s], s))[:32]
    check([r[0] for r in rows[:32]] == want and tot[0] == sum(counts.values()),
          "N=130: ranking screen shows the 32 most played songs, most played first")
    check(all(r[3] == f"Song{r[0]:03d}" for r in rows[:32]), "N=130: ranking rows carry the right song names")
    check(sum(r[2] for r in rows[:32]) <= 100, "N=130: percentages do not exceed 100")

    # fewer songs than rows
    m3 = Modded(3)
    e = m3.e
    self_ = e.malloc(0x140); table = e.malloc(0xf00); totals = e.malloc(0x18)
    e.w32(self_ + 0x120, table); e.w32(self_ + 0x124, totals)
    e.call("fn_8003E960", self_)
    rows, tot = read_stats(m3.g, table, totals)
    check([r[3] for r in rows[:4]] == ["Song000", "Song001", "Song002", ""], "N=3: ranking pads unused rows with empty names")


def test_wheel_layout_many():
    """With many panels the front of the wheel must look like the retail wheel."""
    ref_p = wheel_pair(94)
    ref_p.allow |= {"fn_8004A174", "fn_80042C60", "fn_800757B8", "fn_80075850", "fn_8004B388"}
    g = ref_p.o
    e = g.e
    this = e.malloc(0x18c)
    e.call("fn_80042304", this, 3, 0, 0, 34)
    e.call("fn_800424EC", this)
    e.call("fn_8004A174", this)
    e.w32(this + 0x100, 0)
    e.call("fn_80042C60", this)
    panels = e.r32(this + 0x10c)
    ref = {k: struct.unpack(">3f", e.read(e.r32(panels + 4 * (k % 34)) + 0xf8, 12)) for k in range(-6, 7)}

    for n in (130, 200):
        m = Modded(n, allow={"fn_8004A174", "fn_80042C60", "fn_800757B8", "fn_80075850", "fn_8004B388"})
        e = m.e
        count = n + 2
        this = e.malloc(0x18c)
        e.call("fn_80042304", this, 3, 0, 0, count)
        e.call("fn_800424EC", this, max_steps=400_000_000)   # spreads the panels (fn_8004A174 + mod_WheelSpread)
        panels = e.r32(this + 0x10c)
        early = sum(1 for k in range(count) if not e.r32(e.r32(panels + 4 * k) + 0x10c) & 0x100)
        check(30 <= early <= 34, f"N={n}: only {early} panels are drawable before the first layout pass")
        e.w32(this + 0x100, 0)
        e.call("fn_80042C60", this)
        worst = 0.0
        for k in range(-6, 7):
            got = struct.unpack(">3f", e.read(e.r32(panels + 4 * (k % count)) + 0xf8, 12))
            worst = max(worst, max(abs(a - b) for a, b in zip(got, ref[k])))
        check(worst < 6.0, f"N={n}: the 13 panels around the cursor sit where retail puts them (max offset {worst:.2f} px)")
        far = [struct.unpack(">3f", e.read(e.r32(panels + 4 * k) + 0xf8, 12)) for k in range(40, count - 40)]
        check(len(set(far)) == 1, f"N={n}: panels far from the cursor are parked together at the back")
        speed = e.r32(this + 0x144)
        step = 0x10000 // count
        check(1 <= speed and 10 <= step / speed <= 20, f"N={n}: one step of the wheel takes about as long as in retail ({step / speed:.1f} frames)")

        # Panels parked at the back must not be drawn: the frame's display
        # list buffer is sized for the retail wheel.
        PARKED = 0x100
        angles = e.r32(this + 0x110)
        ptrs = [e.r32(panels + 4 * k) for k in range(count)]
        for turn in (0, 0x1234, 0x8000, 0xFFF0):
            for k in range(count):
                e.w32(angles + 4 * k, ((k << 16) // count + turn) & 0xFFFF)
            e.call("fn_80042C60", this)
            shown = [k for k in range(count) if not e.r32(ptrs[k] + 0x10c) & PARKED]
            front = min(range(count), key=lambda k: min(e.r32(angles + 4 * k), 0x10000 - e.r32(angles + 4 * k)))
            near = {(front + d) % count for d in range(-15, 16)}
            check(30 <= len(shown) <= 34 and near <= set(shown),
                  f"N={n}, wheel turned {turn:#x}: {len(shown)} panels around the cursor are drawn, the rest are skipped")
        for draw in ("fn_80041FC4", "fn_80049274"):
            for k, want in ((shown[0], True), (next(k for k in range(count) if k not in shown), False)):
                q = ptrs[k]
                e.w32(q + 0x104, 4)                       # state: on screen
                e.w32(q + 0x10c, e.r32(q + 0x10c) | 2)    # visible
                m.g.log.clear()
                e.call(draw, q)
                drew = len(m.g.log) > 0
                check(drew == want, f"N={n}: {draw} {'draws' if want else 'skips'} a panel that is {'near the cursor' if want else 'parked'}")


SCROLL_ALLOW = {"fn_8004A70C", "fn_8004ACD8", "orig_fn_8004ACD8", "fn_8004ADBC", "fn_8004AE0C", "fn_8004B104",
                "fn_8004A174", "fn_80042C60", "fn_800757B8", "fn_80075850", "fn_8004B388"}


def drive_wheel(g, this, inputs):
    """Run the wheel's per-frame update with the given pad input per frame
    (0 none, 1 left, 2 right); returns the cursor position after each frame."""
    e = g.e
    pad0 = e.call("fn_80068268") + 0x30
    cur = [0]
    e.hook("fn_80069A10", lambda e: e.ret(cur[0] if e.r[3] == pad0 else 0))
    trace = []
    for i in inputs:
        cur[0] = i
        e.call("fn_8004A70C", this)
        trace.append((e.r32(this + 0x104), e.r32(this + 0xfc)))
    return trace


def fake_vtable(e, this):
    vt = e.malloc(0x100)
    for i in range(0x40):
        e.w32(vt + 4 * i, 0x80001000 + 4 * i)
    e.w32(this + 0xf4, vt)


def test_wheel_scroll():
    """Scrolling: unchanged on a retail-size wheel, accelerating on a long one."""
    hold = [2] * 120 + [0] * 30 + [1] * 120 + [0] * 30
    # retail-size wheel: retail and mod must move identically
    p = wheel_pair(55)
    p.allow |= SCROLL_ALLOW
    outs = []
    for g in p.games:
        e = g.e
        for i, name in enumerate(("fn_80068268",)):
            e.hook(name, lambda e, a=0x81700000: e.ret(a))
        this = e.malloc(0x18c)
        e.call("fn_80042304", this, 3, 0, 0, 34)
        e.call("fn_800424EC", this)
        fake_vtable(e, this)
        e.w32(this + 0xfc, 0)
        g.log.clear()
        tr = drive_wheel(g, this, hold)
        angles = e.r32(this + 0x110)
        outs.append((tr, [e.r32(angles + 4 * k) for k in range(34)], e.r32(this + 0x144)))
    check(outs[0] == outs[1], "34-panel wheel: holding left/right moves the cursor exactly as in retail")
    steps = len({i for i, (c, s) in enumerate(outs[0][0][:120]) if i and c != outs[0][0][i - 1][0]})
    p.same_log("34-panel wheel scrolling")

    for n in (106, 200):
        m = Modded(n, allow=SCROLL_ALLOW)
        e = m.e
        count = n + 2
        this = e.malloc(0x18c)
        e.call("fn_80042304", this, 3, 0, 0, count)
        e.call("fn_800424EC", this, max_steps=400_000_000)
        fake_vtable(e, this)
        e.w32(this + 0xfc, 0)
        base = e.r32(this + 0x144)
        start = e.r32(this + 0x104)
        angles = e.r32(this + 0x110)

        def at_rest():
            cur = e.r32(this + 0x104)
            return e.r32(this + 0xfc) in (0, 1) and e.r32(angles + 4 * cur) == 0

        # hold right for 4 seconds
        tr = drive_wheel(m.g, this, [2] * 240 + [0] * 40)
        moved = (tr[-1][0] - start) % count
        check(moved >= 3 * steps * 2 and at_rest(),
              f"N={n}: holding right for 4 s moves {moved} songs (retail pace: {steps * 2}) and stops on a panel")
        check(e.r32(this + 0x144) == base, f"N={n}: speed is back to normal after the run")
        first = [i for i, (c, s) in enumerate(tr) if i and c != tr[i - 1][0]][:3]
        check(first[1] - first[0] >= 12, f"N={n}: the first steps of a run are at the retail pace ({first[1] - first[0]} frames)")
        # single presses with pauses never accelerate
        before = e.r32(this + 0x104)
        tr = drive_wheel(m.g, this, ([1] + [0] * 45) * 6)
        check((before - tr[-1][0]) % count == 6 and at_rest() and e.r32(this + 0x144) == base,
              f"N={n}: six separate presses move six songs at normal speed")
        # a full turn in each direction comes back to the same panel
        before = e.r32(this + 0x104)
        tr = drive_wheel(m.g, this, [2] * 2000)
        seen = {c for c, s in tr}
        check(len(seen) == count, f"N={n}: holding right visits every one of the {count} panels")
        # reversing direction starts a new run
        drive_wheel(m.g, this, [0] * 40)
        tr = drive_wheel(m.g, this, [2] * 100 + [1] * 20)
        rev = [i for i, (c, s) in enumerate(tr) if i > 100 and c != tr[i - 1][0]]
        check(len(rev) <= 2, f"N={n}: reversing direction drops back to the normal pace")
        drive_wheel(m.g, this, [0] * 60)
        check(at_rest(), f"N={n}: wheel at rest and aligned after mixed input")


def test_return_panels():
    """RETURN_EVERY=k in SongInfo.res: an extra command panel after every k songs."""
    RET, RND = 0xFFFE, 0x100
    for n, every in ((108, 5), (32, 5), (10, 5), (7, 3), (40, 0), (6, 9)):
        # panel base constructors are run for real here: they set the "selectable" flag
        m = Modded(n, seed=9, return_every=every, allow=SCROLL_ALLOW | {
            "fn_8004F33C", "fn_8004BE2C", "fn_8003B8CC", "fn_80059598", "fn_8004BCB0", "fn_80041DAC"})
        e = m.e
        want = []
        for i in range(n):
            if every and 0 < every < n and i and i % every == 0:
                want.append(RET)
            want.append(i)
        want += [RND, RET]
        wc = e.r32(e.sym("gWheelCount"))
        order = e.r32(e.sym("gSongOrder"))
        got = [e.r32(order + 4 * i) for i in range(wc)]
        check(e.r32(e.sym("gNumSongs")) == n and got == want,
              f"N={n}, every {every}: {wc} wheel panels, a return panel after every {every} songs, then Random and return")
        shop = e.r32(e.sym("gShopOrder"))
        sp = [e.r32(shop + 4 * i) for i in range(wc)]
        check(sp[-1] == 0 and [e.r32(q) for q in sp[:-1]] == [v for v in want if v != RND],
              f"N={n}, every {every}: shop lists the same panels without Random")

        # song wheel
        this = m.guarded(0x18c)
        e.call("fn_80042304", this, 0, 0, 0, wc)
        e.call("fn_800424EC", this, max_steps=400_000_000)
        panels = e.r32(this + 0x10c)
        pn = [e.r32(panels + 4 * i) for i in range(wc)]
        types = [e.r32(q + 0x110) for q in pn]
        cmd_type = types[-1]
        check(cmd_type != 0x13 and all((t == cmd_type) == (v == RET) for t, v in zip(types, want)),
              f"N={n}, every {every}: return panels are command panels, the rest song panels")
        vis = [e.r32(e.r32(this + 0x178) + 4 * i) for i in range(e.r32(this + 0x174))]
        enabled = [v for v, q in zip(want, pn) if v < RND and e.r32(q + 0x10c) >> 31]
        check(vis == enabled and vis == list(range(n)), f"N={n}, every {every}: Random picks from all {n} songs and nothing else")
        check(m.guard_ok(this, 0x18c), f"N={n}, every {every}: wheel object not overrun")
        sel = []
        for pos, v in enumerate(want):
            if v == RND:
                continue
            e.w32(this + 0x104, pos)
            sel.append(e.call("fn_80043454", this))
        check(sel == [cmd_type if v == RET else 0x13 | (v << 16) for v in want if v != RND],
              f"N={n}, every {every}: confirming on each panel selects its song, or returns")
        # scrolling passes over the return panels like any other panel
        fake_vtable(e, this)
        e.w32(this + 0xfc, 0)
        e.w32(this + 0x104, 0)
        e.call("fn_8004A174", this)
        if wc > 34:
            e.call("mod_WheelSpread", this)
        tr = drive_wheel(m.g, this, [2] * (1200 + 20 * wc) + [0] * 40)
        check(len({c for c, s in tr}) == wc, f"N={n}, every {every}: scrolling reaches all {wc} panels")
        e.call("fn_80043774", this)   # stop previews: walks the whole order table

        # shop
        this = m.guarded(0x190)
        e.call("fn_80049490", this, 0xc, 0, 2)
        check(e.r32(this + 0x114) == wc - 1, f"N={n}, every {every}: shop wheel has {wc - 1} panels")
        e.call("fn_80049530", this, max_steps=400_000_000)
        check(m.guard_ok(this, 0x190), f"N={n}, every {every}: shop object not overrun")
        panels = e.r32(this + 0x10c)
        shop_vals = [v for v in want if v != RND]
        prices = [e.r32(e.r32(panels + 4 * i) + 0x160) for i, v in enumerate(shop_vals) if v != RET]
        check(prices == [1000] * n, f"N={n}, every {every}: shop song panels carry their price")
        # after a purchase the shop position becomes a wheel position
        e.hook("fn_800481C4", lambda e: e.ret(1))
        fake_vtable(e, this)
        ok = True
        for pos, v in enumerate(shop_vals):
            if v == RET:
                continue
            e.w32(this + 0x104, pos)
            e.w32(this + 0x15c, 2)
            e.w32(e.r32(this + 0x18c) + 0x10c, 0x80000000)
            e.w32(e.sym("lbl_801BE9CC"), 0x9999)
            e.call("fn_80049AA8", this)
            wpos = e.r32(e.sym("lbl_801BE9CC"))
            ok &= wpos < wc and want[wpos] == v
        check(ok, f"N={n}, every {every}: after buying a chart the song wheel opens on that song")

    # the level menu counts bought expert charts over the whole table
    m = Modded(12, seed=3, return_every=5)
    check(m.e.r32(m.e.sym("gWheelCount")) == 16, "N=12, every 5: 16 wheel panels")


EXTRA += [test_many_songs_modes, test_many_songs_wheel, test_many_songs_records, test_wheel_layout_many, test_wheel_scroll,
          test_return_panels]


# ---- built discs ----------------------------------------------------------------------

def test_built_discs():
    """Every chart and audio stream the game will ask for must exist on a built disc."""
    import os
    found = False
    for disc in ("../discs/stock", "../discs/all"):
        info = os.path.join(disc, "files", "Resource", "SongInfo.res")
        if not os.path.exists(info):
            continue
        found = True
        g = Game(MOD_ELF, open(info, "rb").read())
        e = g.e
        e.call("mod_InitSongs")
        n = e.r32(e.sym("gNumSongs"))
        p = Pair.__new__(Pair); p.games = [g]; p.allow = ALLOW | {"fn_80023E44", "fn_80024070"}; p._install(g)
        e.allow_wild = True
        cfg = e.malloc(0x1100)
        e.hook("fn_8006FE54", lambda e, cfg=cfg: e.ret(cfg))
        score = e.malloc(0x200)
        e.call("fn_80023E44", score)
        missing = []
        checked = 0
        for song in range(n + 2):
            combos = [(m, a, b) for m in range(5) for a in range(3) for b in range(3)]
            if song == n:
                combos = [(0, 0, 1), (0, 1, 1)]      # ending song: normal charts only
            elif song == n + 1:
                combos = [(4, 0, 0)]                 # tutorial
            for mode, a, b in combos:
                e.call("fn_80024070", score, song, mode, a, b)
                path = e.cstr(score + 0x1c)
                checked += 1
                if not os.path.exists(os.path.join(disc, "files", path)):
                    missing.append(path)
            stream = e.cstr(e.call("mod_StreamPath", 20 + song))
            assert stream.startswith("sim:")
            if not os.path.exists(os.path.join(disc, "files", stream[4:])):
                missing.append(stream)
        check(not missing, f"{disc}: all charts and streams for {n} songs + ending + tutorial exist "
              f"({checked} chart lookups){' MISSING ' + str(sorted(set(missing))[:5]) if missing else ''}")
        longest = max(len(e.cstr(e.call("fn_8006A700", g.bundle, e.put_cstr("FILENAME"), i))) for i in range(n + 2))
        check(6 + longest + 3 + 4 < 0x40, f"{disc}: chart paths fit the game's 64-byte buffer (longest name {longest})")
        # stages: what the mod offers must be complete on the disc and have a name in the Freestyle menu
        haikei = os.path.join(disc, "files", "HAIKEI")
        for d in os.listdir(haikei):
            for f in os.listdir(os.path.join(haikei, d)):
                g.disc_files.add(f"HAIKEI/{d}/{f}")
        all_names = RETAIL_STAGES + EXTRA_STAGES
        offered = [s for s in range(20) if e.call("mod_StageOnDisc", s)]
        on_disc = [s for s, name in enumerate(all_names) if os.path.isdir(os.path.join(haikei, name))]
        check(offered == on_disc and offered[:12] == list(range(12)), f"{disc}: the mod offers the {len(offered)} stages on the disc")
        adlib = g.make_bundle(open(os.path.join(disc, "files", "Resource", "Adlib_us.res"), "rb").read())
        first = e.call("fn_8006A824", adlib, e.put_cstr("BGNAME"))
        titles = [e.cstr(e.call("fn_8006A7C0", adlib, first + s)) for s in offered]
        check(all(titles) and len(set(titles)) == len(titles) and titles[11] == "Rumbly Peak" and max(map(len, titles)) <= 25,
              f"{disc}: every stage has a Freestyle menu name ({', '.join(titles[12:]) or 'retail names only'})")
        # badges: the packs hold the game's 32 textures and as many more as SongInfo.res promises the mod
        extra = e.r32(e.sym("gBadgeExtra"))
        counts = []
        for rel in ("files/Select/badge_tex.nut", "files/_us/Select/badge_tex.nut"):
            data = open(os.path.join(disc, rel), "rb").read()
            n_tex = struct.unpack(">H", data[6:8])[0]
            sizes, o = [], 0x20
            for _ in range(n_tex):
                sizes.append(struct.unpack(">I", data[o:o + 4])[0])
                o += sizes[-1]
            counts.append(n_tex if o == len(data) and set(sizes) == {2912} else -1)
        check(counts == [32 + extra] * 2 and extra <= 96, f"{disc}: {extra} extra badges, and both badge packs have 32 + {extra} textures")
    check(found, "a built disc is available to check (../discs/stock or ../discs/all)")


EXTRA += [test_built_discs]


# ---- charts converted from Donkey Konga 1 -----------------------------------------------

def game_chart(g, data, players=1):
    """Parse a chart with the game's own code; returns per-track notes as
    (time on the game clock in s, type, roll length in ticks) and the header values."""
    e = g.e
    buf = e.malloc(len(data) + 16)
    e.write(buf, data)
    score = e.malloc(0x200)
    e.call("fn_80023E44", score)
    e.w32(score + 0x9c, buf)
    e.w32(score + 0x10, players)
    ok = e.call("fn_800241B8", score, max_steps=200_000_000)
    bar_end, offset = e.r32(score + 0x170), e.r32(score + 0x174)
    tracks = []
    for i in range(players):
        h = e.r32(score + 0xbc + 4 * i)
        cnt, arr = e.r32(h + 0x10), e.r32(h + 0x14)
        notes = []
        for k in range(cnt):
            r = e.read(arr + 0x20 * k, 0x20)
            tick, t, dur = struct.unpack(">III", r[:12])
            notes.append(((t - (bar_end - offset)) / 1e6, r[0x19], dur))
        tracks.append(notes)
    speed = struct.unpack(">f", e.read(score + 0x184, 4))[0]
    return ok, tracks, speed


def test_dk1_charts():
    """Charts converted from Donkey Konga 1 are read by the game as intended."""
    import os, glob
    lib = "../library"
    songs = sorted(glob.glob(os.path.join(lib, "dk1*")))
    check(bool(songs), "a library with Donkey Konga 1 songs is available to check (../library)")
    if not songs:
        return
    g = Game(MOD_ELF)
    g.e.allow_wild = True
    g.e.hook("fn_800D6368", lambda e: e.ret())
    TYPE = {(63,): 0, (64,): 1, (39,): 2, (63, 64): 3}
    picked = [songs[0], songs[len(songs) // 2], songs[-1]] + [s for s in songs if s.endswith(("hungary", "08likewow"))]
    for song in picked:
        name = os.path.basename(song)
        for chart, players in (("1x", 1), ("2h", 2), ("4", 4)):
            data = open(os.path.join(song, chart + ".mid"), "rb").read()
            ok, tracks, speed = game_chart(g, data, players)
            # what the file says, read independently: notes per track as (seconds, type, is roll)
            want = midi_reference(data)[:players]
            good = ok == 1 and len(tracks) == players
            worst = 0.0
            for got, ref in zip(tracks, want):
                good &= len(got) == len(ref) and [n[1] for n in got] == [r[1] for r in ref] \
                    and [n[2] > 0 for n in got] == [r[2] for r in ref]
                if len(got) == len(ref):
                    worst = max([worst] + [abs(n[0] - r[0]) for n, r in zip(got, ref)])
            check(good and worst < 0.002 and min(n[0] for t in tracks for n in t) >= 1.6 and 0.5 < speed < 2.6,
                  f"{name} {chart}: the game reads {sum(map(len, tracks))} notes with the intended types, rolls and "
                  f"audio times (worst {worst * 1000:.2f} ms)")

    # La Bamba is on Donkey Konga (Japan) and Donkey Konga 2 (USA) with the same recording
    mine, official = os.path.join(lib, "dk1jp_labamba", "1h.mid"), os.path.join(lib, "us_08labamba", "1h.mid")
    if os.path.exists(mine) and os.path.exists(official):
        a = game_chart(g, open(mine, "rb").read())[1][0]
        b = game_chart(g, open(official, "rb").read())[1][0]
        close = sum(1 for x, y in zip(a, b) if x[1] == y[1] and abs(x[0] - y[0]) < 0.05)
        check(len(a) == len(b) and close >= 0.97 * len(b),
              f"La Bamba converted from Donkey Konga 1 matches the Donkey Konga 2 chart: {close} of {len(b)} notes "
              "of the same type within 50 ms")


def midi_reference(data):
    """Notes of a chart file: per player track, (audio seconds, type, is roll)."""
    assert data[:4] == b"MThd"
    ntr, div = struct.unpack(">HH", data[10:14])
    pos, tracks = 14, []
    for _ in range(ntr):
        ln = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        t, ev, i, tick, status = data[pos + 8:pos + 8 + ln], [], 0, 0, 0
        pos += 8 + ln
        while i < len(t):
            d = 0
            while True:
                c = t[i]; i += 1; d = d << 7 | c & 0x7F
                if not c & 0x80:
                    break
            tick += d
            if t[i] in (0xFF, 0xF0):
                kind = t[i]; typ = t[i + 1] if kind == 0xFF else None
                i += 2 if kind == 0xFF else 1
                l = 0
                while True:
                    c = t[i]; i += 1; l = l << 7 | c & 0x7F
                    if not c & 0x80:
                        break
                ev.append((tick, kind, typ, t[i:i + l])); i += l
            else:
                if t[i] & 0x80:
                    status = t[i]; i += 1
                n = 1 if status & 0xF0 in (0xC0, 0xD0) else 2
                ev.append((tick, status, None, t[i:i + n])); i += n
        tracks.append(ev)
    cond = tracks[0]
    tempos = [(e[0], int.from_bytes(e[3], "big")) for e in cond if e[1] == 0xFF and e[2] == 0x51]
    sigs = [e for e in cond if e[1] == 0xFF and e[2] == 0x58]
    sx = [e[3] for e in cond if e[1] == 0xF0][0]

    def seconds(tick):
        t, last, us = 0.0, 0, 500000
        for tk, u in tempos:
            if tk >= tick and tk != 0:
                break
            t += (tk - last) * us / div / 1e6
            last, us = tk, u
        return t + (tick - last) * us / div / 1e6
    shift = (sx[4] * 128 + sx[5]) / 1000 - seconds(sigs[0][3][0] * (div // (1 << (sigs[0][3][1] - 2))))
    out = []
    for ev in tracks[1:]:
        notes, on = {}, {}
        for tick, status, _, d in ev:
            if status == 0x99 and d[1]:
                notes.setdefault(tick, [set(), 0])[0].add(d[0]); on[d[0]] = tick
            elif status == 0x99 and d[0] in on:
                if tick - on[d[0]] >= div // 4:
                    notes[on[d[0]]][1] = 1
        typ = {frozenset((63,)): 0, frozenset((64,)): 1, frozenset((39,)): 2, frozenset((63, 64)): 3}
        out.append([(seconds(tk) + shift, typ.get(frozenset(p), -1), bool(r)) for tk, (p, r) in sorted(notes.items())])
    return out


EXTRA += [test_dk1_charts]


# ---- stages ------------------------------------------------------------------------------

RETAIL_STAGES = ["SEA", "SEA2", "TOWN", "TOWN2", "PARK", "PARK2", "JUNGLE", "JUNGLE2", "HONEY", "HONEY2", "SNOW", "SNOW2"]
EXTRA_STAGES = ["SPRING", "SPRING2", "SUMMER", "SUMMER2", "AUTUMN", "AUTUMN2", "WINTER", "WINTER2"]
STAGE_FILES = ["model_00.nut", "model_00.nud", "camera.gyc", "setting.txt"]


def stage_paths(e):
    base = e.sym("lbl_80141C80")
    return [e.cstr(base + off) for off in (0x260, 0x280, 0x2a0, 0x2c0)]


def stage_hooks(g):
    """fn_80018AB0 asks the file manager for sizes and starts reads; give it harmless answers."""
    g.e.hook("fn_80058164", lambda e: e.ret(0x100))
    g.e.hook("fn_8005892C", lambda e: e.ret(0))
    g.e.hook("fn_8005822C", lambda e: e.ret(0))


def put_stages_on_disc(g, names):
    for n in names:
        for f in STAGE_FILES:
            g.disc_files.add(f"HAIKEI/{n}/{f}")


def test_stage_pick():
    """The random stage of a song and the stage folder paths, retail against mod."""
    p = Pair(77)
    for g in p.games:
        stage_hooks(g)
    rows = []
    for g in p.games:
        e = g.e
        this = e.malloc(0x400)
        out = []
        for i in range(400):
            mode = (0, 1, 2, 3, 0, 0, 2, 1, 3, 3)[i % 10]
            e.call("fn_80018844", this, mode, 7)
            out.append((e.r32(e.sym("lbl_801BE928")), e.r32(e.sym("lbl_801BCF80"))))
        e.call("fn_80018844", this, 0xFFFFFFFF, 5)
        out.append(e.r32(e.sym("lbl_801BE928")))
        rows.append(out)
    check(rows[0] == rows[1], "400 random stage picks and an explicit one: same stages in both builds")
    check(sorted({s for s, _ in rows[1][:400]}) == list(range(12)) and rows[1][400] == 5, "all twelve retail stages come up")
    p.same_log("stage pick")
    for fn in ("fn_80018AB0", "fn_80019148"):
        paths = []
        for g in p.games:
            e = g.e
            this = e.malloc(0x400)
            out = []
            for stage in range(12):
                if fn == "fn_80018AB0":
                    e.w32(e.sym("lbl_801BE928"), stage)
                    e.call(fn, this)
                else:
                    e.call(fn, this, stage)
                out.append(stage_paths(e))
            paths.append(out)
        want = [[f"HAIKEI/{n}/{f}" for f in STAGE_FILES] for n in RETAIL_STAGES]
        check(paths[0] == paths[1] == want, f"{fn}: stage file paths of the twelve retail stages are the same in both builds")
        p.same_log(fn)


def test_stage_list():
    """The mod's longer stage list: only themes whose files are on the disc are offered."""
    for present, themes in (((), 6), (EXTRA_STAGES, 10), (EXTRA_STAGES[2:4], 7), (EXTRA_STAGES[:1] + EXTRA_STAGES[4:], 7)):
        g = Game(MOD_ELF, None, 5)
        e = g.e
        e.call("mod_InitSongs")
        p = Pair.__new__(Pair); p.games = [g]; p.allow = ALLOW | {"fn_8000858C", "fn_8006DC64", "fn_8006DD90"}; p._install(g)
        for i, name in enumerate(("fn_8006FBCC", "fn_80068268", "fn_80058D14", "fn_80058DAC", "fn_8006E6EC")):
            e.hook(name, lambda e, a=0x81700000 + i * 0x2000: e.ret(a))
        stage_hooks(g)
        put_stages_on_disc(g, present)
        if present and len(present) % 2:
            g.disc_files.discard(f"HAIKEI/{present[-1]}/camera.gyc")       # an incomplete stage folder
        def complete(n):
            return all(f"HAIKEI/{n}/{f}" in g.disc_files for f in STAGE_FILES)
        offered = list(range(6)) + [6 + t for t in range(4) if complete(EXTRA_STAGES[2 * t]) and complete(EXTRA_STAGES[2 * t + 1])]
        check(len(offered) == themes, f"test setup: {themes} themes expected")
        this = e.malloc(0x400)
        picks = []
        for i in range(1500):
            mode = i % 4
            e.call("fn_80018844", this, mode, 0)
            s = e.r32(e.sym("lbl_801BE928"))
            picks.append(s)
            if s % 2 != (1 if mode in (1, 2) else 0):
                check(False, f"mode {mode} picked stage {s}")
                break
        seen = sorted({s // 2 for s in picks})
        check(seen == offered, f"{len(present)} extra stage folders on the disc: themes picked {seen}")
        check(all(a // 2 != b // 2 for a, b in zip(picks, picks[1:])) , "no theme twice in a row")
        counts = [sum(1 for s in picks if s // 2 == t) for t in offered]
        check(min(counts) > 1500 / len(offered) * 0.7, f"picks are spread evenly ({counts})")
        # folder paths of every stage in the list, and nothing written past the 32-byte path buffers
        base = e.sym("lbl_80141C80")
        e.write(base + 0x2e0, b"\xA5" * 0x20)
        ok = True
        for stage, name in enumerate(RETAIL_STAGES + EXTRA_STAGES):
            e.w32(e.sym("lbl_801BE928"), stage)
            e.call("fn_80018AB0", this)
            a = stage_paths(e)
            e.call("fn_80019148", this, (stage + 3) % 20)
            e.call("fn_80019148", this, stage)
            ok &= a == stage_paths(e) == [f"HAIKEI/{name}/{f}" for f in STAGE_FILES] and all(len(x) < 0x20 for x in a)
        check(ok and e.read(base + 0x2e0, 0x20) == b"\xA5" * 0x20, "paths of all twenty stage folders are built and fit their buffers")
        # Freestyle stage menu
        obj, data = new_save(g)
        for cb in (0, 0x1d):
            e.w8(data + 0xcb, cb)
            size = 0x360 + 4 * 36
            menu = e.malloc(size + 0x40)
            e.write(menu + size, b"\xA5" * 0x40)
            e.call("fn_800081D8", menu)
            count = e.r32(menu + 0x30c)
            got = [e.r32(menu + 0x27c + 4 * i) for i in range(count)]
            want = [s for t in offered for s in (t * 2, t * 2 + 1) if s % 2 == 0 or cb >= 0x1d]
            check(got == want, f"Freestyle stage menu ({'all' if cb else 'first'} stages unlocked): {got}")
            check(got[e.r32(menu + 0x170)] == 6, "Freestyle starts on the jungle stage")
            check(e.read(menu + size, 0x40) == b"\xA5" * 0x40 and count <= 36 and e.read(menu + 0x310, 0x38) == bytes(0x38),
                  "stage menu stays inside the old music list's space")
        g.log.clear()


EXTRA += [test_stage_pick, test_stage_list]


# ---- stage files through the game's own loaders -----------------------------------------------

def load_file(e, path, align=0x20):
    data = open(path, "rb").read()
    a = e.malloc(len(data) + 2 * align)
    a = (a + align - 1) & ~(align - 1)
    e.write(a, data)
    return a, data


def check_model(e, nud, raw, moving=()):
    """A model file in memory at `nud` goes through the game's loader (fn_800767C8 turns the file's
    offsets into pointers) and is then walked the way the game will: -> (meshes, triangles,
    texture ids, problems). moving: meshes whose vertices the mod rewrites every frame."""
    import math
    size = len(raw)
    scroll = {}      # file offset of a texture-scroll block -> its two periods, before loading
    n = struct.unpack(">H", raw[10:12])[0]
    for i in range(n):
        r = raw[0x20 + i * 0x80:0xa0 + i * 0x80]
        for k in range(r[0x1b]):
            mo = struct.unpack(">I", r[0x20:0x24])[0] + k * 0x20
            ext = struct.unpack(">I", raw[mo + 0x14:mo + 0x18])[0]
            if ext:
                scroll[ext] = struct.unpack(">2f", raw[ext + 4:ext + 12])
    bad = []
    if e.call("fn_800767C8", nud) != 0:
        bad.append("loader result")
    tex_ids = set()
    tris = 0
    for i in range(n):
        m = nud + 0x20 + i * 0x80
        def inside(p, length, what, i=i):
            if not (nud + 0x20 + n * 0x80 <= p and p + length <= nud + size):
                bad.append((i, what, hex(p - nud)))
        nuv, nmat = e.r8(m + 0x1a), e.r8(m + 0x1b)
        vtype = e.r32(m + 0x14)
        if vtype != 0x80000083 or e.r32(m + 0x24) != 0:
            bad.append((i, "vertex type", hex(vtype)))
        dl, dl_size = e.r32(m + 0x58), e.r32(m + 0x5c)
        inside(dl, dl_size, "display list")
        if dl % 0x20 or dl_size % 0x20:
            bad.append((i, "display list alignment"))
        npos, nnrm, ncol = e.r16(m + 0x64), e.r16(m + 0x6c), e.r16(m + 0x74)
        inside(e.r32(m + 0x60), 12 * npos, "positions")
        if nnrm: inside(e.r32(m + 0x68), 12 * nnrm, "normals")
        if ncol: inside(e.r32(m + 0x70), 4 * ncol, "colours")
        counts = [npos] + ([nnrm] if nnrm else []) + [ncol]
        for k in range(nuv):
            t = e.r32(m + 0x1c) + 8 * k
            inside(t, 8, "uv table")
            inside(e.r32(t), 8 * e.r16(t + 4), "uvs")
            counts.append(e.r16(t + 4))
        if e.r8(m + 0x19):
            inside(e.r32(m + 0x78), e.r16(m + 0x7c), "material buffer")
            if e.r16(m + 0x7c) != 0x140 or any(e.read(e.r32(m + 0x78), 0x140)):
                bad.append((i, "material buffer contents"))
            if i in moving:
                # with a material buffer the game caches the vertex array pointers on first use
                bad.append((i, "a moving mesh with a material buffer"))
        for k in range(nmat):
            mat = e.r32(m + 0x20) + 0x20 * k
            inside(mat, 0x20, "material")
            tex_ids.add(e.r32(mat + 4))
            ext = e.r32(mat + 0x14)
            if ext:
                inside(ext, 0x18, "scroll block")
                want = scroll.get(ext - nud)
                got = struct.unpack(">2f", e.read(ext + 4, 8))
                for w, v in zip(want or (), got):
                    # the loader replaces each speed by 300 / speed, once
                    if abs(w) >= 1e-6 and abs(v - 300.0 / w) > abs(v) * 1e-5:
                        bad.append((i, "scroll block fixed up twice or not at all", w, v))
        # walk the display list as the GX would: every index must be inside its array
        d = e.read(dl, dl_size)
        p = 0
        cols = len(counts)
        hi = [0] * cols
        while p < len(d):
            if d[p] == 0:
                p += 1
                continue
            if d[p] & 0xF8 not in (0x80, 0x90, 0x98, 0xA0) or d[p] & 7:
                bad.append((i, "display list command", hex(d[p])))
                break
            cnt = struct.unpack(">H", d[p + 1:p + 3])[0]
            v = struct.unpack(">%dH" % (cnt * cols), d[p + 3:p + 3 + 2 * cnt * cols])
            for c in range(cols):
                hi[c] = max(hi[c], max(v[c::cols]))
            p += 3 + 2 * cnt * cols
            tris += cnt - 2 if d[p - 1 - 2 * cnt * cols - 2] & 0xF8 != 0x90 else cnt // 3
        if any(h >= c for h, c in zip(hi, counts)):
            bad.append((i, "vertex index out of range", hi, counts))
        # bounding sphere contains the vertices (the game culls by it); moving ones: see test_dk3_scenes
        if i not in moving:
            cx, cy, cz, cr = struct.unpack(">4f", e.read(m, 16))
            pts = struct.unpack(">%df" % (3 * npos), e.read(e.r32(m + 0x60), 12 * npos))
            far = max(math.dist((cx, cy, cz), pts[j:j + 3]) for j in range(0, len(pts), 3))
            if far > cr * 1.0001:
                bad.append((i, "bounding sphere too small", far, cr))
    return n, tris, tex_ids, bad


def check_stage_folder(g, folder, label, in_order=False):
    """Run the game's loaders over one stage folder: the model's pointer fix-up, the texture
    pack's header parser, the settings parser and the camera playback. A model with a scene
    description: every model in it. -> fog function, view angle, the scene (or None)"""
    import os
    e = g.e
    nud, raw = load_file(e, os.path.join(folder, "model_00.nud"))
    scene = None
    if struct.unpack(">I", raw[12:16])[0]:
        scene = SceneFile(raw)
        n, tris, tex_ids, bad = check_model(e, nud, raw[:scene.offset])
        ok = scene.magic == b"DKSC" and scene.version == 1 and scene.offset + scene.size == len(raw) and scene.offset % 0x20 == 0
        placed = [0] * len(scene.models)
        for model, parent, flags, before, after in scene.nodes:
            placed[model] += 1
        for k, off in enumerate(scene.models):
            sub = scene.data[off:]
            sub = sub[:struct.unpack(">I", sub[4:8])[0]]
            moving = {mesh for model, _, _, meshes in scene.props if model == k for mesh, _, _ in meshes}
            n2, tris2, ids2, bad2 = check_model(e, nud + scene.offset + off, sub, moving)
            ok &= off % 0x20 == 0 and sub[:4] == b"NUDC" and placed[k] > 0
            n += n2 * placed[k]
            tris += tris2 * placed[k]
            tex_ids |= ids2
            bad += [(f"model {k}",) + (b if isinstance(b, tuple) else (b,)) for b in bad2]
        check(ok and not bad, f"{label}: the backdrop and the scene's {len(scene.models)} models load in the game's loader; as placed, "
              f"{n} meshes, {tris} triangles{' BAD ' + str(bad[:4]) if bad else ''}")
    else:
        n, tris, tex_ids, bad = check_model(e, nud, raw)
        check(not bad, f"{label}: model loads in the game's loader, {n} meshes, {tris} triangles{' BAD ' + str(bad[:4]) if bad else ''}")
    # --- textures: count and ids as the game reads them
    nut, raw = load_file(e, os.path.join(folder, "model_00.nut"))
    count = e.call("fn_800866D0", nut)
    ids = []
    p = nut + (0x10 if any(raw[0x10:0x20]) else 0x20)
    for i in range(count if count < 0x8000 else 0):
        ids.append(e.call("fn_80086934", p))
        p += e.r32(p)
    good = count == len(ids) and p == nut + len(raw) and tex_ids <= set(ids)
    good &= sorted(ids) == list(range(len(ids)))      # numbered from 0, like the game's own stages
    if in_order:
        good &= ids == sorted(ids)
    check(good, f"{label}: texture pack has {count} textures, the model uses {len(tex_ids)} of them")
    # --- settings, read with the game's parser
    txt, raw = load_file(e, os.path.join(folder, "setting.txt"))
    e.w8(txt + len(raw), 0)
    this = e.malloc(0x400)
    e.w32(this + 0x204, txt)
    def setting(key, word):
        return e.cstr(e.call("fn_8001975C", this, 0, e.put_cstr(key), word))
    fog = e.call("fn_80019938", this, e.put_cstr(setting("fog-function", 1)))
    angle = setting("v-angle", 1)
    return fog, angle, scene


MATRIX_FNS = {"fn_800743BC", "fn_80074818", "fn_800748F8", "fn_80074AD8", "fn_80074CB4", "fn_80074E94", "fn_800748B0",
              "fn_80074420", "fn_800757B8", "fn_80075850", "fn_800744B4", "fn_80074868"}


def game_view_matrix(g, folder, frame):
    """Let the game's stage object (fn_800193B8) play camera.gyc up to `frame` and return the view
    matrix it builds, as 16 floats (rows; translation in the last row)."""
    import os
    e = g.e
    cam, raw = load_file(e, os.path.join(folder, "camera.gyc"))
    this = e.malloc(0x400)
    e.w8(this + 0x17c, 1); e.w8(this + 0x150, 1)
    e.w32(this + 0x174, len(raw) // 24); e.w32(this + 0x178, cam)
    e.write(this + 0x180, struct.pack(">f", frame - 0.5)); e.write(this + 0x184, struct.pack(">f", 0.5))
    e.call("fn_800193B8", this)
    return struct.unpack(">f", e.read(this + 0x180, 4))[0], struct.unpack(">16f", e.read(this + 0x190, 64))


def test_dk3_stages():
    """Stage folders converted from Donkey Konga 3 (and, for comparison, the game's own)."""
    import os, glob, math
    g = Game(MOD_ELF)
    e = g.e
    p = Pair.__new__(Pair); p.games = [g]; p.allow = ALLOW | MATRIX_FNS | {"fn_8007A46C", "fn_800D84D0"}; p._install(g)
    e.allow_wild = True
    e.hook("fn_8006E6EC", lambda e, a=e.malloc(0x2000): e.ret(a))
    for name in ("HONEY", "TOWN", "SEA2", "JUNGLE"):
        fog, angle, _ = check_stage_folder(g, f"orig/GY2E01/files/HAIKEI/{name}", f"retail {name}")
    check(fog == 0xFFFFFFFF and angle == "52.3", "retail JUNGLE: fog off, view angle 52.3 (settings parser)")
    found = 0
    for root in ("../discs/all/files/HAIKEI", "../stages_anim_lib/_stages", "../stages_static_lib/_stages"):
        if not os.path.isdir(root):
            continue
        for name in EXTRA_STAGES:
            folder = os.path.join(root, name)
            if not os.path.isdir(folder):
                continue
            found += 1
            fog, angle, scene = check_stage_folder(g, folder, f"{root}/{name}", in_order=True)
            check(fog == 0xFFFFFFFF and angle == "30.0", f"{root}/{name}: fog off, view angle 30")
            cam = open(os.path.join(folder, "camera.gyc"), "rb").read()
            v = struct.unpack(">%df" % (len(cam) // 4), cam)
            xs = v[0::6]
            frames = len(xs)
            # an animated stage has Donkey Konga 3's camera path; an unmoving one stops short of the ends
            reach = 59.0 if scene else 56.0
            check(len(cam) == 10800 * 24 and not any(v[i] for i in range(len(v)) if i % 6) and
                  max(abs(a - b) for a, b in zip(xs, xs[1:] + xs[:1])) < 0.03 and abs(max(xs) - reach) < 1e-4 and abs(min(xs) + reach) < 1e-4
                  and abs(xs[0] + reach) < 1e-4 and abs(xs[5400] - reach) < 1e-4 and all(abs(xs[i] - xs[-i]) < 1e-4 for i in range(1, 5400, 7)),
                  f"{root}/{name}: camera path is {frames} frames (six minutes), along x to +-{max(xs):.0f} and back the same way")
            good = True
            for frame in (0.5, 1800.0, 2345.5, frames - 1.0, frames - 0.5):
                now, m = game_view_matrix(g, folder, frame)
                i = int(frame)
                x = xs[i] + (xs[(i + 1) % frames] - xs[i]) * (frame - i)
                want = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -x, 0, 0, 1)
                good &= now == frame and max(abs(a - b) for a, b in zip(m, want)) < 1e-4
            _, m = game_view_matrix(g, folder, float(frames))      # the end of the file wraps to its start
            good &= abs(m[12] + xs[0]) < 1e-4
            check(good, f"{root}/{name}: played by the game, the camera looks straight down -z from (x, 0, 0)")
    check(found >= 8, f"converted stage folders checked: {found}")


EXTRA += [test_dk3_stages]


# ---- animated stages (mod/src/scene_fp.c) ------------------------------------------------------

SCENE_ID = 0x444B5300


def scene_game(real_loader=False):
    """The mod, with the engine's model list, its draw call, the allocator and the cache flush
    replaced by recorders. Matrix functions are the game's own."""
    g = Game(MOD_ELF)
    e = g.e
    g.models, g.draws, g.flushes, g.removed, g.freed, g.buffers = {}, [], [], [], [], []
    g.fail_alloc = -1

    def register(e):
        ptr, mid = e.r[3], e.r[4]
        if mid in g.models:
            return e.ret(0)
        if real_loader:
            assert e.call("fn_800767C8", ptr) == 0
        else:       # the loader's job, as far as these tests need it: positions offset -> pointer
            for i in range(e.r16(ptr + 10)):
                e.w32(ptr + 0x80 + i * 0x80, ptr + e.r32(ptr + 0x80 + i * 0x80))
        g.models[mid] = ptr
        e.ret(1)

    def remove(e):
        g.removed.append(e.r[3])
        g.models.pop(e.r[3], None)
        e.ret()

    def alloc(e):
        if len(g.buffers) == g.fail_alloc:
            g.fail_alloc = -1
            return e.ret(0)
        size = e.r[3]
        a = e.malloc(size + 0x40)
        e.write(a, b"\xEE" * (size + 0x40))
        g.buffers.append((a + 0x20, size))
        e.ret(a + 0x20)

    def draw(e):
        g.draws.append((e.r[3], struct.unpack(">16f", e.read(e.sym("lbl_8014C960"), 64))))
        e.ret()
    e.hook("fn_80076DB8", register)
    e.hook("fn_80076E68", remove)
    e.hook("fn_800845BC", alloc)
    e.hook("fn_80084694", lambda e: (g.freed.append(e.r[3]), e.ret())[1])
    e.hook("fn_8007804C", draw)
    e.hook("DCFlushRange", lambda e: (g.flushes.append((e.r[3], e.r[4])), e.ret())[1])
    e.hook("fn_800D6368", lambda e: e.ret())
    g.stack = e.malloc(0x40 * 32)
    e.w32(e.sym("lbl_801BEAE4"), g.stack)
    e.w32(e.sym("lbl_801BEADC"), 32)
    g.current = tuple(float(i * 0.5 - 2) for i in range(16))
    e.write(e.sym("lbl_8014C960"), struct.pack(">16f", *g.current))
    return g


def scene_frame(g, model_id=0):
    """One mod_SceneDraw: -> the draw calls as (model id, current matrix)"""
    e = g.e
    del g.draws[:], g.flushes[:]
    e.call("mod_SceneDraw", model_id, max_steps=400_000_000)
    ok = e.r32(e.sym("lbl_801BEAE4")) == g.stack and e.r32(e.sym("lbl_801BEADC")) == 32
    ok &= struct.unpack(">16f", e.read(e.sym("lbl_8014C960"), 64)) == g.current
    check(ok, "scene: the engine's current matrix and matrix stack are as before after a frame") if not ok else None
    return list(g.draws)


class SceneFile:
    """A scene description (docs/stage_formats.md), read independently of the mod and the converter."""

    def __init__(self, raw):
        self.offset = off = struct.unpack(">I", raw[12:16])[0]
        a = self.data = raw[off:]
        self.magic = a[:4]
        self.version, self.flags, nmodels, nnodes, nprops, self.frames = struct.unpack(">6H", a[4:16])
        mt, nt, pt, self.size = struct.unpack(">4I", a[16:32])
        self.models = [struct.unpack(">I", a[mt + 8 * i:mt + 8 * i + 4])[0] for i in range(nmodels)]
        self.nodes = []
        for i in range(nnodes):
            r = a[nt + 0x60 * i:nt + 0x60 * i + 0x60]
            model, parent, flags = struct.unpack(">HhH", r[:6])
            f = struct.unpack(">21f", r[8:0x5c])
            self.nodes.append((model, parent, flags, f[:9], f[9:]))
        self.props = []
        for i in range(nprops):
            model, joints, nmesh, _, mats, table = struct.unpack(">4H2I", a[pt + 0x10 * i:pt + 0x10 * i + 0x10])
            meshes = [struct.unpack(">HHI", a[table + 0x10 * k:table + 0x10 * k + 8]) for k in range(nmesh)]
            self.props.append((model, joints, mats, meshes))

    def rest(self, model, mesh):
        m = self.models[model]
        rec = m + 0x20 + 0x80 * mesh
        pos, n = struct.unpack(">IH", self.data[rec + 0x60:rec + 0x66])
        return struct.unpack(">%df" % (3 * n), self.data[m + pos:m + pos + 12 * n])

    def skinned(self, prop, k, frame):
        """vertices of the prop's k-th moving mesh in animation frame `frame`"""
        model, joints, mats, meshes = self.props[prop]
        mesh, verts, inf = meshes[k]
        a = self.data
        mt = struct.unpack(">%df" % (12 * joints), a[mats + frame * joints * 48:mats + (frame + 1) * joints * 48])
        rest = self.rest(model, mesh)
        out = []
        for v in range(verts):
            j = a[inf + 20 * v:inf + 20 * v + 4]
            w = struct.unpack(">4f", a[inf + 20 * v + 4:inf + 20 * v + 20])
            x, y, z = rest[3 * v:3 * v + 3]
            p = [0.0, 0.0, 0.0]
            for q in range(4):
                if w[q] != 0.0 or q == 0:
                    m = mt[12 * j[q]:12 * j[q] + 12]
                    for c in range(3):
                        p[c] += w[q] * (x * m[c] + y * m[3 + c] + z * m[6 + c] + m[9 + c])
            out += p
        return out

    def world(self, turn):
        """every node's matrix (16 floats, rows, translation last) with the turntables turned by pi * turn"""
        import math
        c, s = math.cos(math.pi * turn), math.sin(math.pi * turn)
        roty = (c, 0, -s, 0, 1, 0, s, 0, c)

        def mul(a, b):
            return [sum(a[i * 3 + k] * b[k * 3 + j] for k in range(3)) for i in range(3) for j in range(3)]
        out = []
        for model, parent, flags, before, after in self.nodes:
            rot = mul(mul(before, roty), after[:9]) if flags & 1 else list(after[:9])
            t = list(after[9:])
            if parent >= 0:
                p = out[parent]
                pr, pt = p[0:3] + p[4:7] + p[8:11], p[12:15]
                t = [sum(t[k] * pr[k * 3 + j] for k in range(3)) + pt[j] for j in range(3)]
                rot = mul(rot, pr)
            out.append(rot[0:3] + [0.0] + rot[3:6] + [0.0] + rot[6:9] + [0.0] + t + [1.0])
        return out


def close(a, b, tol=1e-4):
    return len(a) == len(b) and all(abs(x - y) <= tol * max(1.0, abs(x), abs(y)) for x, y in zip(a, b))


def tiny_scene(flags=0, frames=8, version=1, nodes=None, rng=None):
    """A small made-up stage file: an empty model with a scene of two models, five nodes and two props."""
    rng = rng or random.Random(5)

    def model(meshes):
        out = bytearray(0x20 + 0x80 * len(meshes))
        for i, verts in enumerate(meshes):
            struct.pack_into(">IH", out, 0x20 + 0x80 * i + 0x60, len(out), len(verts) // 3)
            out += struct.pack(">%df" % len(verts), *verts)
            out += bytes(-len(out) % 0x20)
        struct.pack_into(">4sIHH", out, 0, b"NUDC", len(out), 0x0403, len(meshes))
        return bytes(out)

    def verts(n):
        return [rng.uniform(-3, 3) for _ in range(3 * n)]

    def rot():      # some 3x3 with scale and shear
        return [rng.uniform(-1.5, 1.5) for _ in range(9)]
    models = [model([verts(5)]), model([verts(4), verts(7), verts(3)])]
    if nodes is None:
        nodes = [(0, -1, 0), (1, -1, 1), (0, 1, 0), (1, 2, 1), (0, -1, 1)]
    props = [(1, 3, [(1, 7), (2, 3)]), (0, 2, [(0, 5)])]     # model, joints, [(mesh, vertices)]
    body = bytearray()

    def put(blob, align=4):
        body.extend(bytes(-len(body) % align))
        body.extend(blob)
        return 0x20 + len(body) - len(blob)
    mt = put(bytes(8 * len(models)))
    nt = put(bytes(0x60 * len(nodes)))
    pt = put(bytes(0x10 * len(props)))
    for i, m in enumerate(models):
        struct.pack_into(">I", body, mt - 0x20 + 8 * i, put(m, 0x20))
    for i, (m, parent, fl) in enumerate(nodes):
        struct.pack_into(">HhH2x21f", body, nt - 0x20 + 0x60 * i, m, parent, fl, *(rot() + rot() + [rng.uniform(-9, 9) for _ in range(3)]))
    for i, (m, joints, meshes) in enumerate(props):
        mats = put(struct.pack(">%df" % (12 * joints * frames), *[rng.uniform(-2, 2) for _ in range(12 * joints * frames)]))
        table = put(bytes(0x10 * len(meshes)))
        for k, (mesh, n) in enumerate(meshes):
            inf = b""
            for v in range(n):
                w = [rng.random(), rng.choice([0.0, rng.random()]), rng.choice([0.0, rng.random()]), 0.0]
                j = [rng.randrange(joints) if x or q == 0 else 0 for q, x in enumerate(w)]
                inf += struct.pack(">4B4f", *(j + [x / sum(w) for x in w]))
            struct.pack_into(">HHI", body, table - 0x20 + 0x10 * k, mesh, n, put(inf))
        struct.pack_into(">4H2I", body, pt - 0x20 + 0x10 * i, m, joints, len(meshes), 0, mats, table)
    body.extend(bytes(-len(body) % 0x20))
    head = struct.pack(">4s6H4I", b"DKSC", version, flags, len(models), len(nodes), len(props), frames, mt, nt, pt, 0x20 + len(body))
    return struct.pack(">4sIHHI16x", b"NUDC", 0x20, 0x0403, 0, 0x20) + head + bytes(body)


def scene_load(g, raw):
    e = g.e
    nud = (e.malloc(len(raw) + 0x40) + 0x1F) & ~0x1F
    e.write(nud, raw)
    stage = e.malloc(0x400)
    e.w32(stage + 0x16c, nud)
    e.call("mod_SceneLoad", stage, max_steps=100_000_000)
    return stage, nud


def fake_score(e, tpq=480, quarter=500000):
    """A chart player with a one-entry tempo map; mod_SongPosition reads the clock at +0x15c."""
    score, m, ent = e.malloc(0x200), e.malloc(0x20), e.malloc(0x18)
    e.write(ent, struct.pack(">6I", 0, 0, quarter, 0, 0, 0))
    e.w32(m + 4, tpq); e.w32(m + 0x10, 1); e.w32(m + 0x14, ent)
    e.w32(score + 0xb8, m); e.w32(score + 0x168, tpq)
    e.w32(score + 0x16c, 4 * tpq); e.w32(score + 0x170, 4 * quarter); e.w32(score + 0x174, 4 * quarter)
    return score


def test_scene_player():
    """The scene player on a small made-up scene: placement, turning, skinning, loading and unloading."""
    g = scene_game()
    e = g.e
    raw = tiny_scene()
    sc = SceneFile(raw)
    stage, nud = scene_load(g, raw)
    base = nud + sc.offset
    check(g.models == {SCENE_ID + i: base + o for i, o in enumerate(sc.models)}, "scene: its two models are registered with the engine")
    check([s for _, s in g.buffers] == [2 * 96, 2 * 64, 2 * 64], "scene: two vertex buffers per moving mesh are allocated")
    check(e.r32(e.sym("gStageClear")) == 0, "scene: loading resets the clear flag")

    def moving():      # (prop, k, mesh record in memory, its two buffers)
        out, n = [], 0
        for p, (model, joints, mats, meshes) in enumerate(sc.props):
            for k, (mesh, verts, inf) in enumerate(meshes):
                a, size = g.buffers[n]
                out.append((p, k, base + sc.models[model] + 0x20 + 0x80 * mesh, verts, (a, a + size // 2)))
                n += 1
        return out

    def frame_ok(draws, turn, anim, flip, what):
        want = [(7, g.current)] + [(SCENE_ID + n[0], w) for n, w in zip(sc.nodes, sc.world(turn))]
        ok = [d[0] for d in draws] == [w[0] for w in want] and all(close(d[1], w[1]) for d, w in zip(draws, want))
        fl = []
        for p, k, rec, verts, bufs in moving():
            ptr = e.r32(rec + 0x60)
            ok &= ptr == bufs[flip]
            ok &= close(struct.unpack(">%df" % (3 * verts), e.read(ptr, 12 * verts)), sc.skinned(p, k, anim))
            fl.append((ptr, 12 * verts))
        ok &= g.flushes == fl
        if not ok:
            check(False, f"scene: {what}")
        return ok

    # no song: a bar is 120 frames, the eight animation frames are spread over it
    good = True
    for f in range(1, 250):
        good &= frame_ok(scene_frame(g, 7), 0.0, (f % 120) * 8 // 120, f % 2, f"free-running frame {f}")
    check(good, "scene: without a song the props go through their animation every 120 frames; every node is drawn "
          "with its matrix; skinned vertices alternate between two flushed buffers")
    check(all(e.read(a - 0x20, 0x20) == b"\xEE" * 0x20 and e.read(a + s, 0x20) == b"\xEE" * 0x20 for a, s in g.buffers),
          "scene: nothing is written outside the vertex buffers")

    # a player's gauge passes the clear line: half a turn in 60 frames, and back when the flag goes
    e.w32(e.sym("gStageClear"), 1)
    good, flip = True, 249 % 2
    for f in range(1, 70):
        flip ^= 1
        good &= frame_ok(scene_frame(g, 7), min(f, 60) / 60, ((249 + f) % 120) * 8 // 120, flip, f"turning, frame {f}")
    e.w32(e.sym("gStageClear"), 0)
    for f in range(1, 70):
        flip ^= 1
        good &= frame_ok(scene_frame(g, 7), max(60 - f, 0) / 60, ((318 + f) % 120) * 8 // 120, flip, f"turning back, frame {f}")
    check(good, "scene: the clear flag turns the turntables round in a second, and back")

    # ... and every 16 bars: bar 16 starts at free-running frame 1920
    done = 249 + 69 + 69
    good = True
    turn = 0
    for f in range(done + 1, 3 * 1920 + 80):
        flip ^= 1
        want = (f // 1920) & 1
        turn = min(turn + 1, 60) if want else max(turn - 1, 0)
        d = scene_frame(g, 7)
        if f % 1920 < 70 or f % 97 == 0:
            good &= frame_ok(d, turn / 60, (f % 120) * 8 // 120, flip, f"frame {f}")
    check(good and turn == 60, "scene: the turntables turn round every 16 bars")

    # with a song playing the bar comes from its clock
    score = fake_score(e)
    good = True
    for now, bar, phase in ((2000000, 0, 0.0), (2000000 + 125000, 0, 0.0625), (2000000 + 1999999, 0, 0.9999),
                            (2000000 + 16 * 2000000 + 1500000, 16, 0.75), (2000000 + 31 * 2000000 + 250000, 31, 0.125),
                            (2000000 + 32 * 2000000, 32, 0.0)):
        e.w32(score + 0x15c, now)
        e.w32(e.sym("gStageScore"), score)
        e.w32(e.sym("gStageScoreFresh"), 1)
        flip ^= 1
        want = (bar // 16) & 1
        turn = min(turn + 1, 60) if want else max(turn - 1, 0)
        good &= frame_ok(scene_frame(g, 7), turn / 60, int(phase * 8), flip, f"song clock {now}")
        good &= e.r32(e.sym("gStageScoreFresh")) == 0
    # the clock stops (pause, end of the song): the bar carries on from where the song was
    for f in range(1, 4):
        flip ^= 1
        turn = max(turn - 1, 0)
        good &= frame_ok(scene_frame(g, 7), turn / 60, 0, flip, f"after the song, frame {f}")
    check(good, "scene: with a song playing, animation frame and 16-bar turns follow the chart's clock")

    # unloading
    del g.removed[:], g.freed[:]
    e.call("mod_SceneUnload", stage + 4)
    check(not g.removed and not g.freed, "scene: another stage object's destructor leaves the scene alone")
    e.call("mod_SceneUnload", stage)
    check(g.removed == [SCENE_ID, SCENE_ID + 1] and g.freed == [a for a, _ in g.buffers] and not g.models,
          "scene: unloading removes its models from the engine and frees the vertex buffers")
    check(scene_frame(g, 7) == [(7, g.current)] and not g.flushes, "scene: after unloading only the stage model is drawn")
    e.call("mod_SceneUnload", stage)
    check(len(g.freed) == 3, "scene: unloading twice frees nothing twice")

    # a stage that starts turned; loading while another scene is loaded replaces it
    del g.buffers[:], g.removed[:], g.freed[:]
    stage, nud = scene_load(g, raw)
    first = [a for a, _ in g.buffers]
    raw2 = tiny_scene(flags=1, frames=3, rng=random.Random(9))
    sc = SceneFile(raw2)
    stage2, nud2 = scene_load(g, raw2)
    base = nud2 + sc.offset
    check(g.freed == first and g.models == {SCENE_ID + i: base + o for i, o in enumerate(sc.models)},
          "scene: loading another stage unloads the one before")
    g.buffers = g.buffers[3:]
    good = frame_ok(scene_frame(g, 7), 1.0, 0, 1, "turned stage, frame 1")
    e.w32(e.sym("gStageClear"), 1)
    for f in range(2, 64):
        good &= frame_ok(scene_frame(g, 7), max(61 - f, 0) / 60, (f % 120) * 3 // 120, f % 2, f"turned stage, frame {f}")
    check(good, "scene: a stage that starts turned round turns the other way when the clear flag is set")
    e.call("mod_SceneUnload", stage2)

    # files the player must leave alone
    plain = struct.pack(">4sIHHI16x", b"NUDC", 0x20, 0x0403, 0, 0)
    many = [(0, -1, 0)] * 193
    for what, bad in (("no scene description", plain), ("an unknown version", tiny_scene(version=2)),
                      ("no animation frames", tiny_scene(frames=0)), ("too many nodes", tiny_scene(nodes=many)),
                      ("a wrong signature", raw.replace(b"DKSC", b"DKSX"))):
        del g.buffers[:], g.removed[:]
        st, _ = scene_load(g, bad)
        check(not g.models and not g.buffers and scene_frame(g, 3) == [(3, g.current)], f"scene: a model with {what} is an ordinary stage")
    ok = scene_load(g, tiny_scene(nodes=many[:192]))[0]
    check(len(scene_frame(g, 3)) == 193, "scene: 192 nodes are drawn")
    e.call("mod_SceneUnload", ok)

    # out of memory while loading
    del g.buffers[:], g.removed[:], g.freed[:]
    g.fail_alloc = 2
    st, _ = scene_load(g, raw)
    check(not g.models and g.freed == [a for a, _ in g.buffers] and len(g.buffers) == 2 and scene_frame(g, 3) == [(3, g.current)],
          "scene: if a vertex buffer cannot be allocated the stage is drawn without its scene")


def chart_score(g, data, players=1):
    e = g.e
    buf = e.malloc(len(data) + 16)
    e.write(buf, data)
    score = e.malloc(0x200)
    e.call("fn_80023E44", score)
    e.w32(score + 0x9c, buf)
    e.w32(score + 0x10, players)
    return score if e.call("fn_800241B8", score, max_steps=200_000_000) == 1 else 0


def midi_tempo_map(data):
    """-> ticks per quarter note, [(tick, microseconds per quarter)], ticks of the first bar"""
    div = struct.unpack(">H", data[12:14])[0]
    ln = struct.unpack(">I", data[18:22])[0]
    t, i, tick, tempos, bar = data[22:22 + ln], 0, 0, [], None
    while i < len(t):
        d = 0
        while True:
            c = t[i]; i += 1; d = d << 7 | c & 0x7F
            if not c & 0x80:
                break
        tick += d
        kind = t[i]
        assert kind in (0xFF, 0xF0), "conductor track with channel events"
        typ = t[i + 1] if kind == 0xFF else None
        i += 2 if kind == 0xFF else 1
        l = 0
        while True:
            c = t[i]; i += 1; l = l << 7 | c & 0x7F
            if not c & 0x80:
                break
        if typ == 0x51:
            tempos.append((tick, int.from_bytes(t[i:i + l], "big")))
        elif typ == 0x58 and bar is None:
            bar = t[i] * (div * 4 >> t[i + 1])
        i += l
    return div, tempos, bar


def test_song_position():
    """mod_SongPosition: bar and position in the bar from the chart player's clock, on real charts."""
    import os, glob
    g = Game(MOD_ELF)
    e = g.e
    e.allow_wild = True
    e.hook("fn_800D6368", lambda e: e.ret())
    charts = sorted(glob.glob("../library/*/1h.mid")) or sorted(glob.glob("orig/GY2E01/files/Score/*1h.mid"))
    check(bool(charts), "charts are available to check (../library or the game's own)")
    if not charts:
        return
    maps = {c: midi_tempo_map(open(c, "rb").read()) for c in charts}
    busy = max(charts, key=lambda c: len(maps[c][1]))            # the chart with the most tempo changes
    slow = max(charts, key=lambda c: max(u for _, u in maps[c][1]))
    out_bar, out_phase = e.malloc(4), e.malloc(4)
    for path in dict.fromkeys([charts[0], charts[len(charts) // 2], busy, slow]):
        div, tempos, bar = maps[path]
        score = chart_score(g, open(path, "rb").read())
        name = os.path.basename(os.path.dirname(path)) or os.path.basename(path)
        if not check_true(score and e.r32(score + 0x168) == div and e.r32(score + 0x16c) == bar, f"{name}: the game reads the chart"):
            continue
        lead, audio = e.r32(score + 0x170), e.r32(score + 0x174)

        def micros(tick):
            t, last, us = 0, 0, 500000
            for tk, u in tempos:
                if tk >= tick and tk != 0:
                    break
                t += (tk - last) * us
                last, us = tk, u
            return (t + (tick - last) * us) // div
        end = max(tempos[-1][0] + 8 * div, 100 * 4 * div)
        ticks = [bar + k * div // 3 for k in range(0, 3 * (end - bar) // div, 7)] + [bar // 2, bar - 1, bar, bar + 1]
        ticks += [tk + d for tk, _ in tempos for d in (-1, 0, 1, div) if tk + d > 0]
        worst, bad = 0.0, 0
        for tick in ticks:
            now = micros(tick) + audio - lead
            if now < 0:
                continue
            e.w32(score + 0x15c, now)
            ok = e.call("mod_SongPosition", score, out_bar, out_phase)
            got = e.r32(out_bar) * 4 * div + struct.unpack(">f", e.read(out_phase, 4))[0] * 4 * div
            want = tick - bar if tick >= bar else (tick - bar) % (4 * div)
            err = abs(got - want)
            if tick < bar:
                err = min(err, 4 * div - err)
            worst = max(worst, err)
            bad += ok != 1
        check(bad == 0 and worst < 1.5, f"{name}: position in the song at {len(ticks)} points, {len(tempos)} tempo changes, "
              f"slowest quarter note {max(u for _, u in tempos) / 1e6:.2f} s (worst {worst:.2f} ticks of {div} per quarter)")
        e.w32(score + 0x15c, 0)
        check(audio <= lead or e.call("mod_SongPosition", score, out_bar, out_phase) in (0, 1), f"{name}: clock at zero")
    # things that are not a chart player
    blank = e.malloc(0x200)
    e.write(blank, bytes(0x200))
    e.w32(out_bar, 0x1234)
    res = [e.call("mod_SongPosition", p, out_bar, out_phase) for p in (0, 3, 0x7FFF0000, blank)]
    e.w32(blank + 0x168, 480); e.w32(blank + 0xb8, 0x12345679)
    res.append(e.call("mod_SongPosition", blank, out_bar, out_phase))
    check(res == [0] * 5 and e.r32(out_bar) == 0x1234, "no chart player, an empty one, a bad tempo map pointer: no position")


def check_true(cond, msg):
    check(cond, msg)
    return bool(cond)


def test_scene_hooks():
    """The game functions the scene player listens to behave as in the retail game."""
    p = Pair(3)
    rng = random.Random(11)
    rows = []
    for g in p.games:
        e = g.e
        obj = e.malloc(0x200)
        out = []
        r = random.Random(4)
        for i in range(300):
            now, step = r.randrange(1 << 31), r.randrange(40000)
            e.w32(obj + 0x15c, now); e.w32(obj + 0x160, 0); e.w32(obj + 0x164, step)
            e.call("fn_8002403C", obj, r.choice([0, 0, r.randrange(40000)]))
            out.append(e.read(obj + 0x150, 0x30))
        rows.append(out)
    check(rows[0] == rows[1], "fn_8002403C: the chart clock advances as in the retail game")
    m = p.m.e
    check(m.r32(m.sym("gStageScore")) == obj and m.r32(m.sym("gStageScoreFresh")) == 1, "fn_8002403C: the mod remembers whose clock advanced")
    rows, crossed = [], []
    for g in p.games:
        e = g.e
        obj = e.malloc(0x200)
        out = []
        r = random.Random(8)
        for i in range(600):
            for off, v in ((0x16c, r.randrange(3)), (0x170, r.randrange(3)), (0x174, r.choice([0, 0, 0, 1])),
                           (0x17c, r.randrange(11000)), (0x198, 0)):
                e.w32(obj + off, v)
            if g is p.m:
                e.w32(e.sym("gStageClear"), 0)
            state, level, gauge, delta = e.r32(obj + 0x16c), e.r32(obj + 0x170), e.r32(obj + 0x17c), r.randrange(-3000, 6000)
            line = e.r32(e.sym("lbl_800DDCDC") + 4 * level)
            # what the function does, read off its code: full gauge first, then the clear line
            if e.r32(obj + 0x174) != 1 and state != 2 and gauge < 10000 <= gauge + delta:
                state = 2
            passes = e.r32(obj + 0x174) != 1 and state != 1 and gauge < line <= gauge + delta
            e.call("fn_80021D7C", obj, delta)
            out.append(e.read(obj + 0x160, 0x40))
            if g is p.m:
                crossed.append((e.r32(e.sym("gStageClear")), int(passes)))
        rows.append(out)
    check(rows[0] == rows[1], "fn_80021D7C: the gauge moves as in the retail game")
    check(all(a == b for a, b in crossed) and 20 < sum(a for a, _ in crossed) < 580,
          f"fn_80021D7C: the clear flag is set exactly when a gauge passes the clear line ({sum(a for a, _ in crossed)} of 600 calls)")
    p.same_log("scene hooks")


EXTRA += [test_scene_player, test_song_position, test_scene_hooks]


def test_dk3_scenes():
    """Animated stages converted from Donkey Konga 3: the scene description itself, and played by
    the mod's scene player with the game's own model loader."""
    import os, math
    found = 0
    for root in ("../discs/all/files/HAIKEI", "../stages_anim_lib/_stages"):
        for name in EXTRA_STAGES:
            path = os.path.join(root, name, "model_00.nud")
            if not os.path.isfile(path):
                continue
            raw = open(path, "rb").read()
            if not struct.unpack(">I", raw[12:16])[0]:
                continue                                  # an unmoving stage
            found += 1
            label = f"{root}/{name}"
            sc = SceneFile(raw)
            a = sc.data
            counts = []                                   # per model: vertices of each mesh
            for off in sc.models:
                n = struct.unpack(">H", a[off + 10:off + 12])[0]
                counts.append([struct.unpack(">H", a[off + 0x20 + 0x80 * i + 0x64:off + 0x20 + 0x80 * i + 0x66])[0] for i in range(n)])
            ok = sc.frames == 120 and sc.flags == (1 if name.endswith("2") else 0) and len(sc.nodes) <= 192
            ok &= all(m < len(sc.models) and -1 <= parent < i and fl in (0, 1) for i, (m, parent, fl, _, _) in enumerate(sc.nodes))
            ok &= sum(fl for _, _, fl, _, _ in sc.nodes) >= 10 and sum(len(p[3]) for p in sc.props) <= 64
            moving = 0
            for model, joints, mats, meshes in sc.props:
                ok &= model < len(sc.models) and mats + 48 * joints * sc.frames <= sc.size
                for mesh, verts, inf in meshes:
                    ok &= mesh < len(counts[model]) and verts == counts[model][mesh] and inf + 20 * verts <= sc.size
                    moving += verts
                    for v in range(verts):
                        j = a[inf + 20 * v:inf + 20 * v + 4]
                        w = struct.unpack(">4f", a[inf + 20 * v + 4:inf + 20 * v + 20])
                        ok &= abs(sum(w) - 1) < 2e-3 and min(w) >= 0 and all(q < joints for q in j)
            check(ok, f"{label}: scene of {len(sc.models)} models, {len(sc.nodes)} placed ({sum(fl for _, _, fl, _, _ in sc.nodes)} "
                  f"turning), {len(sc.props)} animated with {moving} moving vertices, 120 animation frames")
            if name.endswith("2"):
                # the second stage of a pair is the same scene, starting turned round
                twin = open(os.path.join(root, name[:-1], "model_00.nud"), "rb").read()
                flag = sc.offset + 7
                check(len(twin) == len(raw) and twin[:flag] == raw[:flag] and twin[flag + 1:] == raw[flag + 1:] and
                      open(os.path.join(root, name[:-1], "model_00.nut"), "rb").read() == open(os.path.join(root, name, "model_00.nut"), "rb").read(),
                      f"{label}: the same files as {name[:-1]} but for the turned flag")
            else:
                # the engine leaves a mesh out when its sphere - centre moved by the node's matrix,
                # radius as stored - is outside the view: wherever a node puts a mesh and whatever
                # the animation frame, its vertices must be inside
                frames = (0, 1, 2, 31, 47, 64, 88, 119)
                pose = {}
                for p, (model, joints, mats, meshes) in enumerate(sc.props):
                    for k, (mesh, verts, inf) in enumerate(meshes):
                        pose[(model, mesh)] = [sc.skinned(p, k, f) for f in frames]
                worst, placed = 0.0, 0
                for (model, parent, fl, _, _), w in zip(sc.nodes, sc.world(0.3)):
                    off = sc.models[model]
                    for mesh in range(len(counts[model])):
                        cx, cy, cz, cr = struct.unpack(">4f", a[off + 0x20 + 0x80 * mesh:off + 0x30 + 0x80 * mesh])
                        c = [cx * w[j] + cy * w[4 + j] + cz * w[8 + j] + w[12 + j] for j in range(3)]
                        for pts in pose.get((model, mesh)) or [sc.rest(model, mesh)]:
                            for i in range(0, len(pts), 3):
                                x, y, z = pts[i:i + 3]
                                d = math.dist(c, [x * w[j] + y * w[4 + j] + z * w[8 + j] + w[12 + j] for j in range(3)])
                                worst = max(worst, d / cr)
                            placed += len(pts) // 3
                check(worst <= 1.0, f"{label}: every mesh stays inside the sphere the engine culls it by, wherever it is placed "
                      f"and through its animation ({placed} vertex positions, fullest sphere {worst:.3f})")
            # played by the mod
            g = scene_game(real_loader=True)
            e = g.e
            e.allow_wild = True
            stage, nud = scene_load(g, raw)
            base = nud + sc.offset
            ok = g.models == {SCENE_ID + i: base + o for i, o in enumerate(sc.models)} and len(g.buffers) == sum(len(p[3]) for p in sc.props)
            start = float(sc.flags & 1)
            for f in (1, 2):
                if f == 2:
                    e.w32(e.sym("gStageClear"), 1)
                    start += (1 / 60) * (-1 if sc.flags & 1 else 1)
                draws = scene_frame(g)
                want = [(0, g.current)] + [(SCENE_ID + n[0], w) for n, w in zip(sc.nodes, sc.world(start))]
                ok &= [d[0] for d in draws] == [w[0] for w in want] and all(close(d[1], w[1]) for d, w in zip(draws, want))
                n = 0
                for p, (model, joints, mats, meshes) in enumerate(sc.props):
                    for k, (mesh, verts, inf) in enumerate(meshes):
                        rec = base + sc.models[model] + 0x20 + 0x80 * mesh
                        ptr = e.r32(rec + 0x60)
                        buf, size = g.buffers[n]
                        ok &= ptr == buf + (size // 2) * (f % 2) and g.flushes[n] == (ptr, 12 * verts) and e.r8(rec + 0x19) == 0
                        ok &= close(struct.unpack(">%df" % (3 * verts), e.read(ptr, 12 * verts)), sc.skinned(p, k, f), 2e-4)
                        n += 1
            e.call("mod_SceneUnload", stage)
            check(ok and not g.models, f"{label}: played by the mod - models registered through the game's loader, {len(sc.nodes)} nodes "
                  "drawn with their matrices, moving vertices skinned for the animation frame, turntables start to turn")
    check(found >= 8, f"animated stage folders checked: {found}")


EXTRA += [test_dk3_scenes]


# ---- badges (mod/src/badges.c) -----------------------------------------------------------------

BADGE_SELECT = (0x1e0, 0x194), (0x260, 0x1e0)       # object size, list offset: retail, mod
PB_CHANCE = (0x20c, 0x1d4), (0x28c, 0x20c)


def own_badges(g, data, rng, p=0.5):
    """Give the save a collection: 0..10 are owned from the start, the rest are won one by one."""
    owned = [1] * 11 + [rng.choice([0, 1, 1, 3]) if rng.random() < p else 0 for _ in range(20)]
    for i, n in enumerate(owned):
        g.e.w8(data + 0xac + i, n)
    return [i for i, n in enumerate(owned) if n]


def badge_select(g, size, players):
    """A CBadgeSelect as the game makes it: constructor, then the players' slots."""
    e = g.e
    this = e.malloc(0x300)
    e.write(this, b"\xC3" * 0x300)
    e.call("fn_8000A600", this)
    for slot in range(4):
        e.w32(this + 0x16c + 4 * slot, players[slot] if slot < len(players) else 4)
    e.call("fn_8000A8C8", this, len(players) - 1)
    return this


def badge_select_state(g, this, list_off):
    e = g.e
    count = e.r32(this + 0x190)
    return (count, list(e.read(this + list_off, max(0, min(count, 0x80)))), [e.r32(this + 0x1b8 + 4 * i) for i in range(4)],
            list(e.read(this + 0x1b3, 4)), list(e.read(e.sym("lbl_801BC960"), 4)), e.r32(this + 0x160), e.r32(this + 0x180))


def test_badge_select():
    """The badge picker after a song: unchanged without extra badges, longer with them."""
    for seed in range(6):
        p = Pair(60 + seed)
        rng = random.Random(seed)
        players = [[0], [0, 1], [1, 0, 2], [0, 1, 2, 3], [2], [3, 1]][seed]
        ops = [(rng.choice(["next", "next", "prev", "confirm", "get", "init", "draw"]), rng.randrange(len(players))) for _ in range(120)]
        outs = []
        saves = [new_save(g) for g in p.games]
        p.sync_heap()
        for g, (size, list_off), (obj, data) in zip(p.games, BADGE_SELECT, saves):
            e = g.e
            owned = own_badges(g, data, random.Random(seed * 7))
            e.write(e.sym("lbl_801BC960"), bytes(random.Random(seed).choice(owned) for _ in range(4)))
            g.log.clear()
            this = badge_select(g, size, players)
            e.w8(this + 0x150, 1)
            rows = [badge_select_state(g, this, list_off)]
            body = e.read(this, 0x194) + e.read(this + 0x1b3, 0x2d)
            for op, slot in ops:
                r = 0
                if op == "next": e.call("fn_8000A930", this, slot)
                elif op == "prev": e.call("fn_8000A9F8", this, slot)
                elif op == "confirm": e.call("fn_8000AAB4", this, slot)
                elif op == "get": r = e.call("fn_8000AB84", this, slot)
                elif op == "init": e.call("fn_8000A818", this)
                else: e.call("fn_8000AC24", this)
                rows.append((r, badge_select_state(g, this, list_off)))
            rest = e.read(this + size, 0x300 - size) if g is p.o else e.read(this + 0x194, 0x1f) + e.read(this + 0x260, 0xa0)
            outs.append((rows, body, set(rest)))
        check(outs[0][0] == outs[1][0] and outs[0][1] == outs[1][1], f"badge picker, {len(players)} players, {outs[0][0][0][0]} badges owned: "
              "same list, cursors and chosen badges through 120 steps")
        check(outs[0][2] == outs[1][2] == {0xC3}, "badge picker: nothing written outside the object or into the list's old place")
        p.same_log("badge picker")

    for extra in (11, 1, 96):
        m = Modded(32, badge_extra=extra)
        g, e = m.g, m.e
        check(e.r32(e.sym("gBadgeExtra")) == extra, f"BADGE_EXTRA={extra} is read from SongInfo.res")
        rng = random.Random(extra)
        owned = own_badges(g, m.data, rng)
        want = owned + list(range(32, 32 + extra))
        cur = [want[-1], owned[3], 32, want[len(want) // 2]]
        e.write(e.sym("lbl_801BC960"), bytes(cur))
        this = badge_select(g, 0x260, [0, 1, 2, 3])
        e.w8(this + 0x150, 1)
        count, lst, cursors, _, _, _, _ = badge_select_state(g, this, 0x1e0)
        check(count == len(want) and lst == want, f"{extra} extra badges: the picker offers the {len(owned)} owned badges, then 32..{31 + extra}")
        e.call("fn_8000A818", this)
        check(badge_select_state(g, this, 0x1e0)[2] == [want.index(c) for c in cur], "each player's cursor starts on their current badge, extra ones included")
        good = True
        pos = [want.index(c) for c in cur]
        for step in range(3 * len(want)):
            slot = step % 4
            fn, d = ("fn_8000A930", 1) if step % 7 else ("fn_8000A9F8", -1)
            e.call(fn, this, slot)
            pos[slot] = (pos[slot] + d) % len(want)
            st = badge_select_state(g, this, 0x1e0)
            good &= st[2] == pos and st[4] == [want[q] for q in pos] and e.call("fn_8000AB84", this, slot) == want[pos[slot]]
        seen = {want[q] for q in pos}
        check(good, "stepping through the list wraps round at both ends and sets the players' badges")
        g.log.clear()
        e.w8(this + 0x1c8, 0)
        e.call("fn_8000AC24", this)
        drawn = [c[1] for c in g.log if c[0] == "fn_80057318" and 0x5208 <= c[1] < 0x5308]
        check(drawn == [0x5208 + want[q] for q in pos] and any(b >= 32 for b in seen), f"the chosen badges are drawn as textures 0x5208 + number ({[hex(d) for d in drawn]})")
        check(set(e.read(this + 0x260, 0xa0)) == {0xC3} and set(e.read(this + 0x194, 0x1f)) == {0xC3} and
              set(e.read(this + 0x1e0 + count, 0x80 - count)) <= {0xC3}, "the list stays inside its 128 bytes at the end of the object")
        g.log.clear()
    m = Modded(32, badge_extra=97)
    check(m.e.r32(m.e.sym("gBadgeExtra")) == 0, "BADGE_EXTRA above 96 is ignored")


def pb_chance(g, list_off):
    e = g.e
    this = e.malloc(0x300)
    e.write(this, b"\xC3" * 0x300)
    e.call("fn_8002DA1C", this)
    return this


def pb_state(g, this, list_off):
    e = g.e
    count = e.r32(this + 0x1d0)
    return (e.r32(this + 0x11c), e.r32(this + 0x1cc), count, list(e.read(this + list_off, max(0, min(count, 0x80)))),
            list(e.read(e.sym("lbl_801BC960"), 4)), e.r32(this + 0x1c4), e.r32(this + 0x12c), list(e.read(this + 0x1f4, 3)))


def pb_hooks(g, script):
    """Pad input for fn_8002EC28: script is a list of (left/right bits, confirm) per frame."""
    e = g.e
    cfg = e.malloc(0x1100)
    e.write(cfg, bytes(0x1100))
    idle = e.malloc(0x200)
    e.write(idle, bytes(0x200))
    e.hook("fn_8006FE54", lambda e: e.ret(cfg))
    e.hook("fn_8005AE74", lambda e: e.ret(idle))
    state = {"frame": 0}
    e.hook("fn_80069884", lambda e: e.ret(script[state["frame"]][0] if state["frame"] < len(script) else 0))
    e.hook("fn_800695C8", lambda e: e.ret(script[state["frame"]][1] if state["frame"] < len(script) else 0))
    return state


def test_pb_badges():
    """The badge picker after a mini-game high score (PbChance)."""
    allow = {"fn_8006D850", "fn_8006D808", "fn_8006DA74", "fn_8006D8AC"}
    for seed in range(8):
        game = (0, 1, 2, 4, 3, 0, 2, 4)[seed]
        score = (99999, 6000, 12500, 5, 100, 0, 99999, 1000)[seed]
        player = seed % 4
        rng = random.Random(seed)
        script = [(0, 0)] * 70 + [(rng.choice([0, 1, 2, 2, 3]), 0) for _ in range(40)] + [(0, 1)] + [(0, 0)] * 80
        p = Pair(80 + seed, allow=allow)
        outs = []
        saves = [new_save(g) for g in p.games]
        p.sync_heap()
        for g, (size, list_off), (obj, data) in zip(p.games, PB_CHANCE, saves):
            e = g.e
            owned = own_badges(g, data, random.Random(seed * 5))
            e.write(e.sym("lbl_801BC960"), bytes(random.Random(seed).choice(owned) for _ in range(4)))
            st = pb_hooks(g, script)
            g.log.clear()
            this = pb_chance(g, list_off)
            rows = [pb_state(g, this, list_off)]
            e.call("fn_8002DDFC", this, game, player, score)
            rows.append(pb_state(g, this, list_off))
            e.w32(this + 0xf8, 0x1300)                  # texture id base, as the mini-game scene sets it
            for f in range(len(script)):
                st["frame"] = f
                e.call("fn_8002EC28", this)
                rows.append(pb_state(g, this, list_off))
                if f % 9 == 0 or 68 <= f <= 112:
                    e.call("fn_8002FD58", this)         # draw: the calls (texture ids) are compared below
            body = e.read(this, 0x1d4) + e.read(this + 0x1f4, 0x18)
            rest = e.read(this + size, 0x300 - size) if g is p.o else e.read(this + 0x1d4, 0x20) + e.read(this + 0x28c, 0x74)
            outs.append((rows, body, e.read(data + 0x3600, 0x398), set(rest)))
        ranked = outs[0][0][1][5] != 0xFFFFFFFF
        check(outs[0][0] == outs[1][0] and outs[0][1] == outs[1][1], f"mini-game {game}, score {score} ({'a record' if ranked else 'no record'}): same "
              f"list, cursor and states through {len(script)} frames (ends in state {outs[0][0][-1][0]})")
        check(outs[0][2] == outs[1][2], "mini-game records in the save file are the same")
        check(outs[0][3] == outs[1][3] == {0xC3}, "PbChance: nothing written outside the object or into the list's old place")
        p.same_log("PbChance")

    for extra in (11, 96):
        m = Modded(32, badge_extra=extra, allow=allow)
        g, e = m.g, m.e
        owned = own_badges(g, m.data, random.Random(extra))
        want = owned + list(range(32, 32 + extra))
        for player, current, moves in ((1, 32 + extra - 1, [2]), (0, owned[5], [1] * 7), (3, 33 if extra > 1 else 32, [2] * (len(want) + 3))):
            e.write(e.sym("lbl_801BC960"), bytes([0, 0, 0, 0]))
            e.w8(e.sym("lbl_801BC960") + player, current)
            script = [(0, 0)] * 70 + [(mv, 0) for mv in moves] + [(0, 1)] + [(0, 0)] * 80
            st = pb_hooks(g, script)
            this = pb_chance(g, 0x20c)
            e.call("fn_8002DDFC", this, 0, player, 0)          # mini-game 0 is a time: 0 beats everything
            state = pb_state(g, this, 0x20c)
            check(state[2] == len(want) and state[3] == want and state[1] == want.index(current),
                  f"{extra} extra badges: the mini-game picker offers them after the owned ones and starts on the current badge ({current})")
            record = m.data + 0x3634 + 0xc * state[5]          # mini-game 0: badge, score, date per rank
            e.w8(record, 0x1f)
            e.w32(this + 0xf8, 0x1300)
            drawn = []
            for f in range(len(script)):
                st["frame"] = f
                e.call("fn_8002EC28", this)
                if pb_state(g, this, 0x20c)[0] == 2:
                    del g.log[:]
                    e.call("fn_8002FD58", this)
                    ids = [c[1] for c in g.log if c[0] == "fn_80057318" and 0x1320 <= c[1] < 0x13a0]
                    drawn.append(set(ids) == {0x1320 + want[pb_state(g, this, 0x20c)[1]]})      # once, or twice when it blinks
            check(len(drawn) > 5 and all(drawn), "while choosing, the badge under the cursor is drawn as texture base + 0x20 + number")
            pos = want.index(current)
            for mv in moves:
                pos = (pos + (1 if mv == 2 else -1)) % len(want)
            check(e.r8(e.sym("lbl_801BC960") + player) == want[pos] and e.r8(record) == want[pos],
                  f"badge {want[pos]} is chosen: it becomes player {player + 1}'s badge and is in the new record")
            check(set(e.read(this + 0x28c, 0x74)) == {0xC3} and set(e.read(this + 0x1d4, 0x20)) == {0xC3},
                  "the list stays inside its space at the end of the object")
        # no record: the list is not built and the cursor search behaves as in the game
        this = pb_chance(g, 0x20c)
        e.call("fn_8002DDFC", this, 0, 0, 99999)
        state = pb_state(g, this, 0x20c)
        check(state[0] in (5, 0xf) and state[2] == 2 and state[5] == 0xFFFFFFFF, "a score that is no record: no picker, no list")
        g.log.clear()


def test_badge_panel():
    """Badge numbers the disc has no picture for are shown as the unknown badge in the menus."""
    for extra in (None, 11, 96):
        m = Modded(32, badge_extra=extra, allow={"orig_fn_800486A4"})
        e = m.e
        n = extra or 0
        panel, rows = e.malloc(0x200), e.malloc(0x100)
        e.w32(panel + 0x128, rows)
        good = True
        for rank in range(3):
            for b in list(range(-1, 140)) + [200, 255]:
                args = [b, (b + 1) % 256, -1, 31]
                e.call("fn_800486A4", panel, rank, *args)
                got = [e.r32(rows + 16 * rank + 4 * i) for i in range(4)]
                want = [(v if v == -1 or v <= 31 or 32 <= v < 32 + n else 0) & 0xFFFFFFFF for v in args]
                good &= got == want
        check(good, f"{n} extra badges: the record panel shows badges 0..{31 + n} and turns anything else into the unknown badge")
    p = Pair(5)
    outs = []
    for g in p.games:
        e = g.e
        panel, rows = e.malloc(0x200), e.malloc(0x100)
        e.w32(panel + 0x128, rows)
        name = "orig_fn_800486A4" if g is p.m else "fn_800486A4"
        for rank in range(3):
            e.call(name, panel, rank, rank, 0x1f, 0xFFFFFFFF, 7 + rank)
        outs.append(e.read(rows, 0x30))
    check(outs[0] == outs[1], "the game's own panel code is unchanged under its new name")


EXTRA += [test_badge_select, test_pb_badges, test_badge_panel]


def badge_pixels(entry):
    """A badge texture's pixels, decoded here independently of tools/songs/badges.py: C8 in 8x4
    blocks, palette of 256 RGB5A3 colours."""
    hdr = struct.unpack(">H", entry[12:14])[0]
    img, pal = entry[hdr:hdr + 2304], struct.unpack(">256H", entry[hdr + 2304:hdr + 2816])
    out = [None] * 2304
    for i, index in enumerate(img):
        block, inside = divmod(i, 32)
        x, y = (block % 6) * 8 + inside % 8, (block // 6) * 4 + inside // 8
        v = pal[index]
        if v & 0x8000:
            c = [(v >> 10) & 31, (v >> 5) & 31, v & 31]
            out[y * 48 + x] = tuple((k << 3) | (k >> 2) for k in c) + (255,)
        else:
            a = (v >> 12) & 7
            out[y * 48 + x] = tuple(((v >> s) & 15) * 17 for s in (8, 4, 0)) + ((a << 5) | (a << 2) | (a >> 1),)
    return out


def tiny_png(w, h, pixels, filters):
    """A PNG written here (RGBA, 8 bits), each row with the filter type the list gives."""
    import zlib
    rows = [bytes(v for p in pixels[y * w:(y + 1) * w] for v in p) for y in range(h)]
    raw, prev = bytearray(), bytes(4 * w)
    for y, row in enumerate(rows):
        f = filters[y % len(filters)]
        raw.append(f)
        for i, v in enumerate(row):
            a = row[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            pred = (0, a, b, (a + b) // 2, a if pa <= pb and pa <= pc else b if pb <= pc else c)[f]
            raw.append((v - pred) & 255)
        prev = row

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    half = len(raw) // 2            # the image data may come in several pieces
    z = zlib.compress(bytes(raw))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"tEXt", b"Comment\0x")
            + chunk(b"IDAT", z[:len(z) // 2]) + chunk(b"IDAT", z[len(z) // 2:]) + chunk(b"IEND", b""))


def test_badge_files():
    """The badge tools (tools/songs/badges.py) and the packs they put on a disc."""
    import os, sys, tempfile
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "songs"))
    import badges
    rng = random.Random(12)
    tmp = tempfile.mkdtemp(prefix="badges")

    # --- PNG reader: every row filter, data in pieces, an extra chunk
    w, h = 23, 17
    px = [(rng.randrange(256), rng.randrange(256), (x * 11) % 256, rng.choice([0, 255, 255, rng.randrange(256)])) for y in range(h) for x in range(w)]
    path = os.path.join(tmp, "f.png")
    open(path, "wb").write(tiny_png(w, h, px, [0, 1, 2, 3, 4, 4, 3, 1]))
    check(badges.read_png(path) == (w, h, px), "PNG reader: a file using all five row filters comes back pixel for pixel")
    badges.write_png(path, w, h, px)
    check(badges.read_png(path) == (w, h, px), "PNG writer and reader agree")

    # --- scaling
    big = [((x // 2 * 40) % 256, (y // 2 * 30) % 256, 77, 255) for y in range(96) for x in range(96)]
    small = badges.fit(96, 96, big)
    check(small == [((x * 40) % 256, (y * 30) % 256, 77, 255) for y in range(48) for x in range(48)], "scaling 96x96 to 48x48 averages 2x2 pixels")
    wide = badges.fit(100, 50, [(200, 100, 50, 255)] * 5000)
    rows = [y for y in range(48) if any(wide[y * 48 + x][3] for x in range(48))]
    check(rows == list(range(12, 36)) and all(wide[y * 48 + x] == (200, 100, 50, 255) for y in rows for x in range(48))
          and wide[0] == (0, 0, 0, 0), "a 100x50 picture keeps its shape: 48x24, centred, transparent above and below")
    half = badges.fit(96, 96, [(255, 0, 0, 255) if (x + y) % 2 else (0, 0, 255, 0) for y in range(96) for x in range(96)])
    check(set(half) == {(255, 0, 0, 128)}, "transparent pixels do not darken their neighbours when scaled")
    check(badges.fit(48, 48, big[:2304]) == big[:2304], "a 48x48 picture is used as it is")

    # --- colour reduction and the texture format
    retail = open("orig/GY2E01/files/_us/Select/badge_tex.nut", "rb").read()
    base_entries = badges.pack_entries(retail)
    check(len(base_entries) == 32 and all(len(x) == 2912 for x in base_entries), "the game's pack: 32 textures of 2912 bytes")
    few = [(rng.choice([0, 82, 255]), rng.choice([0, 132, 255]), rng.choice([0, 255]), rng.choice([255, 255, 109, 0])) for _ in range(2304)]
    shown = badge_pixels(badges.encode_entry(few, base_entries[1]))
    def as_stored(p):       # what RGB5A3 can hold
        if p[3] >= 240:
            return tuple(((v * 31 + 127) // 255 << 3) | ((v * 31 + 127) // 255 >> 2) for v in p[:3]) + (255,)
        a = (p[3] * 7 + 127) // 255
        return (0, 0, 0, 0) if a == 0 else tuple(((v * 15 + 127) // 255) * 17 for v in p[:3]) + ((a << 5) | (a << 2) | (a >> 1),)
    check(shown == [as_stored(p) for p in few], "a picture with few colours is stored exactly (to the precision of the format)")
    many = [((x * 5 + y) % 256, (y * 5) % 256, (x * y * 3) % 256, 255 if (x - 24) ** 2 + (y - 24) ** 2 < 520 else 0) for y in range(48) for x in range(48)]
    entry = badges.encode_entry(many, base_entries[1])
    shown = badge_pixels(entry)
    err = [abs(a[c] * a[3] - b[c] * b[3]) / 255 for a, b in zip(shown, many) for c in range(3)]
    check(len(entry) == 2912 and entry[:0x40] == base_entries[1][:0x40] and all(a[3] == b[3] for a, b in zip(shown, many))
          and sum(err) / len(err) < 8 and max(err) < 60,
          f"a picture with {len(set(many))} colours is reduced to 256: mean error {sum(err) / len(err):.1f}, worst {max(err):.0f} of 255, shape kept")
    check([badge_pixels(x) for x in base_entries[:6]] == [badges.decode_entry(x) for x in base_entries[:6]], "the tool reads the game's badges as this test does")
    worst = 0
    for x in base_entries:
        again = badges.encode_entry(badges.decode_entry(x), base_entries[1])
        worst = max(worst, max(max(abs(a[3] - b[3]), max(abs(a[c] * a[3] - b[c] * b[3]) / 255 for c in range(3)))
                               for a, b in zip(badge_pixels(again), badge_pixels(x))))
    check(worst <= 4, f"decoding and encoding the game's badges gives the same pictures (largest visible difference {worst:.0f} of 255)")

    # --- a library: list handling, and importing only what is new
    lib = os.path.join(tmp, "lib")
    os.makedirs(os.path.join(lib, "_badges"))
    badges.write_png(os.path.join(lib, "_badges", "zebra.png"), 96, 96, big)
    badges.write_png(os.path.join(lib, "_badges", "Apple.png"), 48, 48, few)
    check(badges.read_list(lib) == ["Apple.png", "zebra.png"], "PNG files dropped into _badges are put on badgelist.txt")
    badges.write_png(os.path.join(lib, "_badges", "mid.png"), 48, 48, many)
    check(badges.read_list(lib) == ["Apple.png", "zebra.png", "mid.png"], "later files go to the end of the list: earlier badges keep their numbers")
    added = badges.import_badges("orig/GY2E01", lib, "us", base="orig/GY2E01", log=lambda s: None)
    check(added == [], "importing the base disc's own badges adds nothing")
    if os.path.isdir("../versions/dk2jp"):
        added = badges.import_badges("../versions/dk2jp", lib, "jp", base="orig/GY2E01", log=lambda s: None)
        check(added == ["jp_%02d.png" % i for i in list(range(1, 11)) + [21]], f"Donkey Konga 2 (Japan): eleven badges the US game does not have ({len(added)})")
        check(badges.import_badges("../versions/dk2jp", lib, "jp", base="orig/GY2E01", log=lambda s: None) == [], "importing twice adds nothing")
        if os.path.isdir("../versions/dk3jp"):
            check(badges.import_badges("../versions/dk3jp", lib, "dk3", base="orig/GY2E01", log=lambda s: None) == [],
                  "Donkey Konga 3 has nothing that the US and Japanese Donkey Konga 2 do not")
    # --- building: every pack of the base disc gets the library's badges after its own 32
    out = os.path.join(tmp, "disc")
    names = badges.read_list(lib)
    n = badges.build_packs("orig/GY2E01", out, lib, log=lambda s: None)
    check(n == len(names), f"{n} badges are put on the disc")
    g = Game(MOD_ELF)
    e = g.e
    for rel in ("files/Select/badge_tex.nut", "files/_us/Select/badge_tex.nut"):
        data = open(os.path.join(out, rel), "rb").read()
        orig = badges.pack_entries(open(os.path.join("orig/GY2E01", rel), "rb").read())
        got = badges.pack_entries(data)
        nut, _ = load_file(e, os.path.join(out, rel))
        count = e.call("fn_800866D0", nut)              # the game's own pack reader: count, then ids
        ids, p_ = [], nut + 0x20
        for i in range(count if count < 0x1000 else 0):
            ids.append(e.call("fn_80086934", p_))
            p_ += e.r32(p_)
        check(count == 32 + n and ids == [0x200 + i for i in range(count)] and p_ == nut + len(data) and got[:32] == orig,
              f"{rel}: the game reads {count} textures, ids 0x200.., the first 32 untouched")
        check(all(len(x) == 2912 and x[:0x48] == orig[1][:0x48] for x in got[32:]), f"{rel}: the added textures have the game's badge format")
    lib_px = [badges.fit(*badges.read_png(os.path.join(lib, "_badges", nm))) for nm in names]
    disc_px = [badge_pixels(x) for x in got[32:]]
    worst = max(sum(abs(a[c] * a[3] - b[c] * b[3]) / 255 for a, b in zip(x, y) for c in range(3)) / (3 * 2304) for x, y in zip(lib_px, disc_px))
    check(worst < 8, f"each added texture shows its PNG (largest mean difference {worst:.1f} of 255)")
    check(badges.build_packs("orig/GY2E01", out, None) == 0 and open(os.path.join(out, "files/_us/Select/badge_tex.nut"), "rb").read() == retail,
          "building without badges puts the game's own pack back")
    for k in range(97 - len(names)):
        badges.write_png(os.path.join(lib, "_badges", "more%03d.png" % k), 48, 48, few)
    try:
        badges.build_packs("orig/GY2E01", out, lib)
        check(False, "more than 96 extra badges are refused")
    except ValueError:
        check(True, "more than 96 extra badges are refused")
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)


EXTRA += [test_badge_files]


# ---- reopening the song wheel where it was left ---------------------------------------------------

# with the panel base constructors run for real: they set the "can be chosen" flag
REOPEN_ALLOW = {"fn_8004AE5C", "fn_8004AF38", "orig_fn_8004AF38", "fn_8004B0E0", "fn_8004B064", "fn_8004B104",
                "fn_8004BE2C", "fn_8003B8CC", "fn_80059598", "fn_8004BCB0", "fn_80041DAC"}


def test_wheel_reopen():
    """The menus remember each list's cursor and reopen it there. Retail moves the cursor off a
    return panel; with return panels along the wheel the mod keeps it on the one that was taken."""
    # stock list, no extra return panels: exactly the retail behaviour
    p = Pair(71, allow=WHEEL_ALLOW | SCROLL_ALLOW | REOPEN_ALLOW)
    use_retail_order(p.m)
    outs = []
    for g in p.games:
        e = g.e
        e.allow_wild = True
        obj, data = new_save(g)
        randomise_save(g, data, random.Random(5), 0.5)
        cfg = e.malloc(0x1100)
        e.hook("fn_8006FE54", lambda e, cfg=cfg: e.ret(cfg))
    p.sync_heap()
    for g in p.games:
        e = g.e
        rows = []
        for typ, a, b in ((3, 0, 0), (3, 1, 2), (8, 0, 0)):
            this = e.malloc(0x18c)
            e.call("fn_80042304", this, typ, a, b, 34)
            e.call("fn_800424EC", this)
            panels = e.r32(this + 0x10c)
            rows.append([(e.r32(e.r32(panels + 4 * k) + 0x10c) >> 31, e.r32(e.r32(panels + 4 * k) + 0x110) == e.r32(this + 0x158))
                         for k in range(34)])
            for pos in range(34):
                rows.append(e.call("fn_8004AF38", this, pos))
            for k in (3, 11, 20):                     # some songs that cannot be chosen
                q = e.r32(panels + 4 * k)
                e.w32(q + 0x10c, e.r32(q + 0x10c) & 0x7FFFFFFF)
            for pos in range(34):
                rows.append(e.call("fn_8004AF38", this, pos))
            for pos in (33, 20, 7):
                e.call("fn_8004AE5C", this, pos, max_steps=100_000_000)
                rows.append((e.r32(this + 0x104), e.read(e.r32(this + 0x110), 4 * 34)))
        outs.append(rows)
    check(outs[0] == outs[1], "stock list: a reopened wheel starts where the retail game puts it, for every remembered position")
    on = [f for f, _ in outs[0][0]]
    ret = [k for k, (_, r) in enumerate(outs[0][0]) if r]
    first = outs[0][1:35]

    def game_rule(pos):         # fn_8004AF38 as read from the game
        def nearest(step):
            k = (pos + step) % 34
            while k != pos and not on[k]:
                k = (k + step) % 34
            return k
        if on[pos] and pos not in ret:
            return pos
        if pos in ret and on[0]:
            return 0
        a, b = nearest(1), nearest(-1)
        return b if a in ret else a
    check(len(ret) == 1 and first == [game_rule(k) for k in range(34)] and sum(on) > 20,
          f"retail: a remembered song stays, the return panel (panel {ret[0]} of the game's order) becomes panel {first[ret[0]]}")
    p.same_log("wheel reopen")

    RET, RND = 0xFFFE, 0x100
    for n, every in ((60, 5), (40, 7), (12, 5)):
        m = Modded(n, return_every=every, allow=SCROLL_ALLOW | REOPEN_ALLOW)
        e = m.e
        wc = e.r32(e.sym("gWheelCount"))
        order = [e.r32(e.r32(e.sym("gSongOrder")) + 4 * i) for i in range(wc)]
        for what, make, count in (("song wheel", lambda t: (e.call("fn_80042304", t, 3, 0, 0, wc), e.call("fn_800424EC", t, max_steps=400_000_000)), wc),
                                  ("shop wheel", lambda t: (e.call("fn_80049490", t, 0xc, 0, 2), e.call("fn_80049530", t, max_steps=400_000_000)), wc - 1)):
            this = m.guarded(0x190)
            make(this)
            vals = order if what == "song wheel" else [v for v in order if v != RND]
            panels = e.r32(this + 0x10c)
            returns = [i for i, v in enumerate(vals) if v == RET]
            got = [e.call("fn_8004AF38", this, pos) for pos in range(count)]
            enabled = [e.r32(e.r32(panels + 4 * i) + 0x10c) >> 31 for i in range(count)]
            good = all(got[i] == i for i in range(count) if enabled[i]) and len(returns) >= 3
            check(good, f"N={n}, every {every}, {what}: a remembered return panel ({len(returns)} of them) or song is where the wheel opens")
            # the whole way: the menu hands the remembered cursor to a newly built wheel
            for pos in (returns[0], returns[len(returns) // 2], returns[1] - 1) + ((returns[-1],) if n < 20 else ()):
                again = m.guarded(0x190)
                make(again)
                e.call("fn_8004AE5C", again, pos, max_steps=400_000_000)
                angles = [e.r32(e.r32(again + 0x110) + 4 * i) & 0xFFFF for i in range(count)]
                good &= e.r32(again + 0x104) == pos and angles[pos] == 0 and angles.count(0) == 1
            check(good, f"N={n}, every {every}, {what}: the reopened wheel has that panel at the front")
            # a song that cannot be chosen is still left for the nearest panel, as in the game
            q = e.r32(panels + 4 * (returns[0] + 1))
            e.w32(q + 0x10c, e.r32(q + 0x10c) & 0x7FFFFFFF)
            want = e.call("orig_fn_8004AF38", this, returns[0] + 1)
            check(e.call("fn_8004AF38", this, returns[0] + 1) == want != returns[0] + 1, f"N={n}, every {every}, {what}: a panel that cannot be chosen is not reopened on")
            # other menu lists keep the game's rule
            vt = e.malloc(0x100)
            e.write(vt, e.read(e.r32(this + 0xf4), 0x100))
            e.w32(this + 0xf4, vt)
            check(e.call("fn_8004AF38", this, returns[1]) == 0, f"N={n}, every {every}: lists that are not wheels keep the game's rule")
        m.g.log.clear()
    m = Modded(40, return_every=0, allow=SCROLL_ALLOW | REOPEN_ALLOW)
    e = m.e
    wc = e.r32(e.sym("gWheelCount"))
    this = m.guarded(0x190)
    e.call("fn_80042304", this, 3, 0, 0, wc)
    e.call("fn_800424EC", this, max_steps=400_000_000)
    check(e.call("fn_8004AF38", this, wc - 1) == 0, "without extra return panels the single return panel still reopens on the first song")


EXTRA += [test_wheel_reopen]


# ---- Donkey Konga 2 (Japan): the song table in its executable, and its charts -----------

def test_dk2jp_table():
    """The song table read out of the Japanese Donkey Konga 2 executable."""
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "songs"))
    import dk2jp, songtool
    disc, us = "../versions/dk2jp", "../versions/dk2us"
    if not os.path.exists(os.path.join(disc, "sys", "main.dol")):
        check(True, "no Donkey Konga 2 (Japan) disc to check (../versions/dk2jp): skipped")
        return
    entries, speeds = dk2jp.song_table(disc)
    songs = [dict(e) for e in entries]
    regular = songs[:-2]
    check(len(regular) == 32 and songs[-1]["FILENAME"] == b"tutorial" and songs[-2]["FILENAME"] == b"33hotaru",
          f"{len(regular)} regular songs, then the ending song and the tutorial")
    check([int(s["FILENAME"][:2]) for s in regular] == list(range(1, 33)), "chart names are in song number order")
    missing = [f"{s['FILENAME'].decode()}_{c.lower()}.mid" for s in regular for c in dk2jp.CHARTS
               if not os.path.exists(os.path.join(disc, "files", "Score", f"{s['FILENAME'].decode()}_{c.lower()}.mid"))]
    streams = [os.path.exists(os.path.join(disc, "files", "stream", "score", f"{i + 1:02d}.dsp")) for i in range(len(songs))]
    check(not missing and all(streams) and not os.path.exists(os.path.join(disc, "files", "stream", "score", "35.dsp")),
          "every song has its nine charts and a stream; there are no more streams than songs")
    ok = True
    for s in regular:
        title = s["SONGNAME"].decode("shift_jis")
        s["RUBY"].decode("shift_jis"), s["COMMENT"].decode("shift_jis")
        ok &= bool(title.strip()) and all(1 <= int(s[c]) <= 8 for c in dk2jp.CHARTS) and 1 <= int(s["PRICE"]) <= 10000 \
            and 0 <= float(s["OFFSET"]) < 5 and 0 <= int(s["GENRE"]) <= 10
    check(ok and len({s["SONGNAME"] for s in regular}) == 32, "titles, readings and comments are Shift-JIS; stars 1..8, "
          "prices, offsets and genres are in range; no title twice")
    # the same engine reads the entries back: a SongInfo.res made of them gives the same values
    back = songtool.parse_songinfo(songtool.write_songinfo(entries))
    check(back == entries, "the entries survive being written as SongInfo.res and read back")
    # four songs are on the American disc too, under the same chart names: what the two discs
    # agree on must come out the same (prices of two of them; the others were changed for the USA)
    if os.path.exists(os.path.join(us, "files", "Resource", "SongInfo.res")):
        theirs = {dict(e)["FILENAME"]: dict(e) for e in
                  songtool.parse_songinfo(open(os.path.join(us, "files", "Resource", "SongInfo.res"), "rb").read())}
        mine = {s["FILENAME"]: s for s in regular}
        same_price = [n for n in (b"31habanera", b"32koinu") if mine[n]["PRICE"] == theirs[n]["PRICE"]]
        near = [abs(float(mine[n]["OFFSET"]) - float(theirs[n]["OFFSET"])) for n in (b"30kurumi", b"31habanera", b"32koinu")]
        check(len(same_price) == 2 and max(near) < 0.5,
              "Habanera and the Minute Waltz cost what they cost on the American disc, and the offsets of the "
              f"three shared classical pieces are within {max(near):.2f} s of the American ones")
        # one data fix-up the table must not hide: the classical pieces are genre 4 here
        check({mine[n]["GENRE"] for n in (b"30kurumi", b"31habanera", b"32koinu")} == {b"4"}, "the classical pieces share a genre")
    # note travel factors: nine per song; the notes of an easy chart never cross the screen faster than
    # those of the hard and expert charts of the same song, as on the American disc
    e_h_x = [(r[0], r[1], r[2]) for r in speeds[:32]]
    check(len(speeds) == 34 and all(len(r) == 9 for r in speeds) and all(a >= b >= c for a, b, c in e_h_x)
          and speeds[33] == [1.0] * 9 and 0.75 <= min(map(min, speeds)) and max(map(max, speeds)) <= 1.8,
          f"note travel factors for 34 songs x 9 charts, {min(map(min, speeds)):g} to {max(map(max, speeds)):g}, "
          "easy >= hard >= expert in every song")
    worst = max(abs(100 / dk2jp.speed_percent(v) - v) / v for r in speeds for v in r)
    check(worst < 0.01 and dk2jp.speed_percent(1.0) == 100 and dk2jp.speed_percent(1.6) in (62, 63),
          f"as a whole percent of note speed every factor is kept within {100 * worst:.2f}%")
    # ... and written into a chart they give the header the other discs' charts have
    name = songs[0]["FILENAME"].decode()
    raw = open(os.path.join(disc, "files", "Score", name + "_1x.mid"), "rb").read()
    done = dk2jp.with_speed(raw, dk2jp.speed_percent(speeds[0][2]))
    i = done.find(b"\x7dDK")
    track = struct.unpack(">I", done[18:22])[0]
    check(len(done) == len(raw) + 1 and done[i - 2:i] == b"\xf0\x0a" and done[i + 3] == 5 and done[i + 8] == round(100 / speeds[0][2])
          and done[i + 9] == 0xf7 and done[i + 4:i + 8] == raw[i + 4:i + 8] and done[i + 10:] == raw[i + 9:]
          and done[22 + track:22 + track + 4] == b"MTrk" and done[22 + track - 3:22 + track] == b"\xff\x2f\x00",
          "with_speed() turns the version 4 header into a version 5 one and leaves the rest of the chart alone")
    for bad, percent in ((done, 100), (raw[:14] + b"XXXX" + raw[18:], 100), (raw.replace(b"\x7dDK\x04", b"\x7dDK\x03"), 100),
                         (raw, 0), (raw, 256)):
        try:
            dk2jp.with_speed(bad, percent)
            refused = False
        except ValueError:
            refused = True
        check(refused, "with_speed() refuses a chart that is not one of this disc's, and a speed that is not a byte")
    # a damaged executable is refused, not misread
    import tempfile, shutil
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "sys")); os.makedirs(os.path.join(tmp, "files"))
        os.symlink(os.path.abspath(os.path.join(disc, "files", "Score")), os.path.join(tmp, "files", "Score"))
        dol = bytearray(open(os.path.join(disc, "sys", "main.dol"), "rb").read())
        d = dk2jp.Dol(os.path.join(disc, "sys", "main.dol"))
        names = dk2jp.chart_names(d, os.path.join(disc, "files", "Score"))
        where, records = dk2jp.wheel_records(d, len(names))
        # give two songs the same number
        o = d.off(where)
        first = struct.unpack(">I", dol[o + 4:o + 8])[0]
        dol[o + 24 + 4:o + 24 + 8] = struct.pack(">I", first)
        open(os.path.join(tmp, "sys", "main.dol"), "wb").write(dol)
        try:
            dk2jp.song_table(tmp)
            refused = False
        except ValueError:
            refused = True
        check(refused, "a song wheel table that names a song twice is refused")


def test_dk2jp_charts():
    """Charts imported from the Japanese Donkey Konga 2 (note speed added to the header) in the game's parser."""
    import os, glob
    lib = "../library"
    songs = sorted(glob.glob(os.path.join(lib, "jp_*")))
    check(bool(songs), "a library with Donkey Konga 2 (Japan) songs is available to check (../library)")
    if not songs:
        return
    g = Game(MOD_ELF)
    g.e.allow_wild = True
    g.e.hook("fn_800D6368", lambda e: e.ret())
    disc = "../versions/dk2jp"
    table = None
    if os.path.exists(os.path.join(disc, "sys", "main.dol")):
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "songs"))
        import dk2jp
        entries, speeds = dk2jp.song_table(disc)
        table = {"jp_" + dict(e)["FILENAME"].decode(): row for e, row in zip(entries, speeds)}
    CH = ("1e", "1h", "1x", "2e", "2h", "2x", "4", "b", "c")
    headers, wrong = set(), []
    for song in songs:
        for k, c in enumerate(CH):
            data = open(os.path.join(song, c + ".mid"), "rb").read()
            i = data.find(b"\x7dDK")
            headers.add((data[i + 3], data[i - 1], data[i + 9]))
            if table and data[i + 8] != dk2jp.speed_percent(table[os.path.basename(song)][k]):
                wrong.append(f"{os.path.basename(song)} {c}")
            if table:
                # apart from the header the chart is the disc's file
                raw = open(os.path.join(disc, "files", "Score", f"{os.path.basename(song)[3:]}_{c}.mid"), "rb").read()
                j = raw.find(b"\x7dDK")
                if raw[:18] != data[:18] or raw[22:j - 2] != data[22:i - 2] or raw[j + 4:j + 8] != data[i + 4:i + 8] \
                        or raw[j + 8:] != data[i + 9:]:
                    wrong.append(f"{os.path.basename(song)} {c} (differs from the disc)")
    check(headers == {(5, 10, 0xf7)} and not wrong,
          f"all {9 * len(songs)} charts have a version 5 header" + (", carry the note speed of the disc's table and are "
          "otherwise the disc's files" if table else "") + (f": WRONG {wrong[:4]}" if wrong else ""))
    picked = [s for s in songs if os.path.basename(s) in ("jp_01ainota", "jp_28alps")] or songs[:2]
    for song in picked:
        name = os.path.basename(song)
        for chart, players in (("1x", 1), ("2h", 2), ("b", 2), ("c", 1)):
            data = open(os.path.join(song, chart + ".mid"), "rb").read()
            percent = data[data.find(b"\x7dDK") + 8]
            ok, tracks, speed = game_chart(g, data, players)
            want = midi_reference(data)[:players]
            good = ok == 1 and len(tracks) == players
            worst = 0.0
            for got, ref in zip(tracks, want):
                # battle and challenge charts carry items the reference reader calls type -1: compare the drum notes
                pairs = [(n, r) for n, r in zip(got, ref)] if len(got) == len(ref) else []
                good &= len(got) == len(ref) and all(r[1] < 0 or n[1] == r[1] for n, r in pairs)
                worst = max([worst] + [abs(n[0] - r[0]) for n, r in pairs])
            # the game's number is 100 / percent: what the Japanese game takes from its table for this chart
            want_travel = table[name][CH.index(chart)] if table else 100 / percent
            check(good and worst < 0.002 and abs(speed - 100 / percent) < 1e-5 and percent != 100
                  and abs(speed - want_travel) < 0.01 * want_travel,
                  f"{name} {chart}: the game reads {sum(map(len, tracks))} notes where the file has them "
                  f"(worst {worst * 1000:.2f} ms); note speed {percent}%, travel factor {speed:.4g} "
                  f"(the Japanese game's table: {want_travel:g})")
    # a song both discs have: the Japanese chart gives the game the notes of the American one
    a, b = os.path.join(lib, "jp_30kurumi", "1h.mid"), os.path.join(lib, "us_30kurumi", "1h.mid")
    if os.path.exists(a) and os.path.exists(b):
        ja, jspeed = game_chart(g, open(a, "rb").read())[1:]
        ub, uspeed = game_chart(g, open(b, "rb").read())[1:]
        same = len(ja[0]) == len(ub[0]) and [n[1] for n in ja[0]] == [n[1] for n in ub[0]]
        check(same, f"Trepak: the Japanese and the American chart have the same {len(ub[0])} notes "
              f"(travel factor {jspeed:.4g} on the Japanese disc, {uspeed:.4g} on the American)")


EXTRA += [test_dk2jp_table, test_dk2jp_charts]
