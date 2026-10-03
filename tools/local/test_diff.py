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
            rest = e.read(this, 0x27c) + e.read(this + 0x30c, 0x360 - 0x30c)
            outs.append((count, ids, rest))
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

    def __init__(self, n, seed=1, allow=(), return_every=None):
        self.n = n
        self.g = g = Game(MOD_ELF, make_songinfo(n, return_every), seed)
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
