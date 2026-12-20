#!/usr/bin/env python3
"""Off-console tests for the song-list mod, run in the PowerPC interpreter.

Two kinds of checks:
  * the mod's own code (song count, stream paths, paged save data), and
  * differential tests: the same game function is run from the retail build
    and from the modded build with the stock 32 songs, on identical inputs,
    and everything it wrote or called is compared.

Usage: python tools/local/test_mod.py [-v] [test-name-substring ...]
Needs build/GY2E01/orig/main.elf (build_mod.py --no-patches --mode shift
-o build/GY2E01/orig/main.dol) and build/GY2E01/mod/main.elf.
"""
import os, random, struct, sys
sys.path.insert(0, os.path.dirname(__file__))
from ppcemu import Emu, EmuError

VERBOSE = "-v" in sys.argv
ORIG_ELF = "build/GY2E01/orig/main.elf"
MOD_ELF = "build/GY2E01/mod/main.elf"
SONGINFO = "orig/GY2E01/files/Resource/SongInfo.res"
PAGE_SIZE = 0x3998
PAGES = 8

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL:", msg)
    elif VERBOSE:
        print("ok:  ", msg)


def os_report(e):
    fmt = e.cstr(e.r[3])
    args = [e.r[i] for i in range(4, 11)]
    out, i, k = "", 0, 0
    while i < len(fmt):
        c = fmt[i]
        if c == "%" and i + 1 < len(fmt):
            j = i + 1
            while j < len(fmt) and fmt[j] in "0123456789.l-":
                j += 1
            t = fmt[j] if j < len(fmt) else "d"
            v = args[k] if k < len(args) else 0
            k += 1
            out += e.cstr(v) if t == "s" else (f"{v:x}" if t in "xX" else str(v))
            i = j + 1
        else:
            out += c
            i += 1
    if VERBOSE:
        print("  [OSReport]", out.rstrip())
    e.ret()


class Game:
    """One emulated copy of the game with the usual OS/heap hooks in place."""

    def __init__(self, elf, songinfo_text=None, seed=1):
        self.e = e = Emu(elf)
        self.rand = random.Random(seed)
        self.log = []
        e.hook("OSReport", os_report)
        self.allocs = []

        def alloc(e):
            self.allocs.append(e.r[3])
            e.ret(e.malloc(e.r[3]))
        for name in ("fn_800845BC", "fn_80084514"):  # operator new[] / new
            e.hook(name, alloc)
        for free in ("fn_80084694", "fn_80084664"):
            e.hook(free, lambda e: e.ret())
        e.hook("__register_global_object", lambda e: e.ret())
        e.hook("fn_800D8280", lambda e: e.ret(self.rand.randrange(0x8000)))  # rand

        def get_time(e):
            e.r[3], e.r[4] = 0x12, 0x34567890
            e.pc = e.lr
        e.hook("OSGetTime", get_time)
        if songinfo_text is None:
            songinfo_text = open(SONGINFO, "rb").read()
        self.bundle = self.make_bundle(songinfo_text)
        self.mgr = e.malloc(0x10)
        e.hook("fn_8006AD58", lambda e: e.ret(self.mgr))

        def find_bundle(e):
            name = e.cstr(e.r[4])
            e.ret(self.bundle if name == "SongInfo" else self.other_bundle(name))
        e.hook("fn_8006ABD8", find_bundle)
        self.others = {}
        # files on the "disc": only what a test puts here (path -> entry number lookup, -1 = missing)
        self.disc_files = set()
        e.hook("fn_8005884C", lambda e: e.ret(0x100 if e.cstr(e.r[3]) in self.disc_files else 0xFFFFFFFF))

    def other_bundle(self, name):
        # the other resource files come straight from the disc (US text where there is one)
        if name not in self.others:
            text = b"DUMMY=x\r\n"
            for cand in (f"{name}_us.res", f"{name}.res"):
                path = os.path.join(os.path.dirname(SONGINFO), cand)
                if os.path.exists(path):
                    text = open(path, "rb").read()
                    break
            self.others[name] = self.make_bundle(text)
        return self.others[name]

    def make_bundle(self, text):
        """Run the game's own parser (fn_8006A584) over a .res file."""
        e = self.e
        buf = e.malloc(len(text) + 1)
        e.write(buf, text + b"\0")
        obj = e.malloc(0x1c)
        e.w32(obj, buf)
        e.w32(obj + 4, 0xFFFFFFFF)
        e.call("fn_8006A584", obj)
        return obj

    def save(self):
        return self.e.call("fn_8006AE18")


def test_init_and_paths():
    g = Game(MOD_ELF)
    e = g.e
    e.call("mod_InitSongs")
    n = e.r32(e.sym("gNumSongs"))
    check(n == 32, f"stock SongInfo gives 32 regular songs (got {n})")
    order = e.r32(e.sym("gSongOrder"))
    vals = [e.r32(order + 4 * i) for i in range(n + 2)]
    check(vals == list(range(32)) + [0x100, 0xFFFE], "song order table: 0..31, random, command")
    shop = e.r32(e.sym("gShopOrder"))
    svals = [e.r32(e.r32(shop + 4 * i)) for i in range(n + 1)]
    check(svals == list(range(32)) + [0xFFFE] and e.r32(shop + 4 * (n + 1)) == 0, "shop order table")

    # the fixed stream table is built at boot by the game; fake two entries
    tab = e.sym("lbl_8014A190")
    e.write(tab + 3 * 0x20, b"sim:stream/main/x.dsp\0")
    check(e.cstr(e.call("mod_StreamPath", 3)) == "sim:stream/main/x.dsp", "menu stream path comes from the game's table")
    for sid, want in [(20, "01"), (28, "09"), (29, "10"), (52, "33"), (53, "34"), (119, "100"), (275, "256")]:
        got = e.cstr(e.call("mod_StreamPath", sid))
        check(got == f"sim:stream/score/{want}.dsp", f"stream id {sid} -> score/{want}.dsp (got {got})")
    got = e.cstr(e.call("mod_StreamPath", 0xFFFE + 20))
    check(got == "sim:stream/score/-.dsp", f"nonsense stream id gives a path that cannot exist (got {got})")
    for sid in (20, 21, 22):  # ring buffer: the last few results stay valid
        pass
    a = e.call("mod_StreamPath", 20)
    b = e.call("mod_StreamPath", 21)
    check(e.cstr(a).endswith("01.dsp") and e.cstr(b).endswith("02.dsp"), "consecutive stream paths do not overwrite each other")

    # a longer song list
    big = make_songinfo(130)
    g2 = Game(MOD_ELF, big)
    g2.e.call("mod_InitSongs")
    check(g2.e.r32(g2.e.sym("gNumSongs")) == 130, "132 SongInfo entries give 130 regular songs")
    g3 = Game(MOD_ELF, make_songinfo(400))
    g3.e.call("mod_InitSongs")
    check(g3.e.r32(g3.e.sym("gNumSongs")) == 254, "song count is capped at 254")


def make_songinfo(n_regular, return_every=None, badge_extra=None):
    out = ["#SongInfo", ""]
    names = [f"song{i:03d}" for i in range(n_regular)] + ["ending", "tutorial"]
    for i, nm in enumerate(names):
        out += [f"#{i + 1}", f"SONGNAME={nm.title()}", f"FILENAME={i + 1:02d}{nm}", "OFFSET=1.5", "LENGTH=180",
                "PRICE=1000", "1E=1", "1H=2", "1X=3", "2E=1", "2H=2", "2X=3", "4=1", "B=1", "C=1", "RUBY=",
                "COMMENT=", f"GENRE={1 + i % 2}", ""]
    if return_every is not None:
        out += [f"RETURN_EVERY={return_every}", ""]
    if badge_extra is not None:
        out += [f"BADGE_EXTRA={badge_extra}", ""]
    return "\r\n".join(out).encode("shift_jis")


def setup_save(g, n_songs=None, fill_seed=None):
    """Create the save singleton and give it a fresh default block."""
    e = g.e
    if n_songs is not None:
        e.w32(e.sym("gNumSongs"), n_songs)
    obj = g.save()
    e.call("fn_8006DE4C", obj)  # CSaveFile::Reset -> banner, defaults, options
    return obj


def test_save_paging():
    g = Game(MOD_ELF)
    e = g.e
    obj = setup_save(g, 200)
    data = e.r32(obj + 0xa8)
    check(e.r32(obj + 0x8c) == 15, "save file uses 15 data blocks")
    check(e.cstr(e.r32(obj + 0x84)) == "DONKEY KONGA 2 SONGMOD", "save file has its own name")
    # every page got the default records: version word at 0x40, first default score 15000
    ok = all(e.r32(data + p * PAGE_SIZE + 0x40) == 0x04060400 and e.r32(data + p * PAGE_SIZE + 0xe0) == 15000
             for p in range(PAGES))
    check(ok, "all 8 pages are initialised with default records")
    check(e.r32(data + 0x44) == 0, "page 0 global fields untouched by paging (coins = 0)")

    def cursor(mode, sub, diff, song, rank):
        for off, v in ((0xac, mode), (0xb0, sub), (0xb4, diff), (0xbc, song), (0xc0, rank)):
            e.w32(obj + off, v)

    # reads go to the right page/slot
    for song in (0, 31, 32, 63, 100, 199):
        page, slot = divmod(song, 32)
        for diff in (0, 5):
            for rank in (0, 2):
                addr = data + page * PAGE_SIZE + 0xe0 + diff * 0x780 + slot * 0x3c + rank * 0x14
                e.w32(addr, 0x1000000 + song * 256 + diff * 16 + rank)
                cursor(0, 0, diff, song, rank)
                got = e.call("fn_8006C19C", obj)
                check(got == 0x1000000 + song * 256 + diff * 16 + rank, f"score read for song {song} diff {diff} rank {rank}")
                check(e.r32(obj + 0xa8) == data and e.r32(obj + 0xbc) == song, "cursor and data pointer restored after an accessor")
    # ids that are not regular songs read as zero and are not written
    for song in (200, 201, 0x100, 0xFFFE, 0xFFFFFFFF):
        cursor(0, 0, 0, song, 0)
        check(e.call("fn_8006C19C", obj) == 0, f"score read for non-song id {song:#x} is 0")
    before = e.read(data, PAGES * PAGE_SIZE)
    cursor(0, 0, 0, 0x100, 0)
    e.call("fn_8006D650", obj)       # count a play
    e.call("fn_8006D60C", obj, 2)    # set clear mark
    check(e.read(data, PAGES * PAGE_SIZE) == before, "writes for a non-song id leave the save untouched")

    # play counts and clear marks land in the right page
    cursor(0, 1, 0, 150, 0)
    for _ in range(3):
        e.call("fn_8006D650", obj)
    page, slot = divmod(150, 32)
    check(e.r16(data + page * PAGE_SIZE + 0x3844 + (1 << 6) + slot * 2) == 3, "play count for song 150 stored in page 4")
    check(e.call("fn_8006C6CC", obj) == 3, "play count for song 150 read back")
    cursor(0, 1, 4, 97, 0)
    e.call("fn_8006D60C", obj, 2)
    page, slot = divmod(97, 32)
    check(e.r8(data + page * PAGE_SIZE + 0x36c4 + 1 * 0xc0 + 4 * 32 + slot) == 2, "clear mark for song 97 stored in page 3")
    check(e.call("fn_8006C6A0", obj) == 2, "clear mark for song 97 read back")

    # Challenge rankings (cursor mode 1) are global: always page 0, whatever the song cursor says
    e.w32(data + 0x2de4 + 1 * 0x48 + 2 * 0x18, 777777)
    for off, v in ((0xac, 1), (0xb0, 0), (0xb8, 1), (0xbc, 150), (0xc0, 2)):
        e.w32(obj + off, v)
    check(e.call("fn_8006C19C", obj) == 777777, "challenge ranking read from page 0 regardless of song cursor")

    # score insertion through the retail code path, song in a high page
    cursor(0, 0, 2, 190, 0)
    rank = e.call("fn_8006C790", obj, 99999, 0)
    check(rank == 0, "a huge score ranks first for song 190")
    e.call("fn_8006CB20", obj, rank, 99999, 0, 0)
    cursor(0, 0, 2, 190, 0)
    check(e.call("fn_8006C19C", obj) == 99999, "inserted score for song 190 read back")
    cursor(0, 0, 2, 190, 1)
    check(e.call("fn_8006C19C", obj) == 30000, "previous best moved down one rank")
    cursor(0, 0, 2, 190 - 32, 0)
    check(e.call("fn_8006C19C", obj) == 30000, "song 158 (same slot, other page) unaffected")

    # expert-chart purchase flags
    check(e.call("fn_8003BCF4", 77) == 0, "song 77 not bought yet")
    e.w8(obj + 0xa0, 0)
    e.call("fn_8003BD38", 77)
    check(e.call("fn_8003BCF4", 77) == 1 and e.r8(obj + 0xa0) == 1, "song 77 bought, save marked dirty")
    page, slot = divmod(77, 32)
    check(e.r8(data + page * PAGE_SIZE + 0x8c + slot) == 1, "purchase flag stored in page 2")
    check(e.call("fn_8003BC40", 0, 2, 77) == 3, "panel state: newly bought expert chart")
    e.call("fn_8003BD84", 77)
    check(e.r8(data + page * PAGE_SIZE + 0x8c + slot) == 2, "purchase flag 'seen'")
    check(e.call("fn_8003BCF4", 0x100) == 0, "purchase query for 'random' is false")

    # validation after load runs on every page and keeps page 0's verdict
    e.w8(data + 5 * PAGE_SIZE + 0x8c + 3, 9)  # corrupt a flag in page 5
    r = e.call("fn_8006BF90", obj)
    check(e.r8(data + 5 * PAGE_SIZE + 0x8c + 3) == 0, "validation sanitises pages beyond the first")
    check(r == 0, "validation result for a good block is 0")
    e.w32(data + 0x40, 0x12345678)
    check(e.call("fn_8006BF90", obj) == 0xFFFFFFFF, "wrong version in page 0 is still rejected")


def main():
    tests = [test_init_and_paths, test_save_paging]
    import test_diff
    extra = test_diff.EXTRA
    wanted = [a for a in sys.argv[1:] if not a.startswith("-")]
    for t in tests + extra:
        if wanted and not any(w in t.__name__ for w in wanted):
            continue
        print(f"== {t.__name__}")
        try:
            t()
        except EmuError as ex:
            failures.append(f"{t.__name__}: {ex}")
            print("ERROR:", ex)
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    # run through the importable module so tests in other files share its state
    import test_mod
    test_mod.main()
