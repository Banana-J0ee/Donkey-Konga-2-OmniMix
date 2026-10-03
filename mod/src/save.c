/*
 * Save data for more than 32 songs.
 *
 * The retail save block (SAVE_PAGE_SIZE bytes) has every per-song table
 * sized for 32 songs at fixed offsets, and code all over the game reaches
 * into it. Rather than re-lay it out, the mod stores SAVE_PAGES copies of
 * the block back to back. Song s lives in page s / 32, slot s % 32. Global
 * (non-song) fields are only ever used from page 0.
 *
 * The save class reads and writes per-song data through a "cursor" kept in
 * the save object (mode, difficulty, song, rank ...). Each of those
 * accessors is wrapped here: the wrapper points the object at the right page
 * and rewrites the cursor's song to the slot, calls the retail code, and
 * puts both back.
 */
#include "mod.h"

static u8 sNullPage[SAVE_PAGE_SIZE]; /* all zero: what reads for a non-song (random, tutorial ...) see */
static int sPageDepth;
static u8 *sPageBase;
static s32 sPageSong;

static int song_valid(s32 song)
{
    return (u32)song < (u32)gNumSongs;
}

/* Base of page 0 even while a page is switched in. */
static u8 *save_base(SaveFile *o)
{
    return sPageDepth ? sPageBase : SAVE_DATA(o);
}

static void page_in(SaveFile *o)
{
    if (sPageDepth++ == 0) {
        s32 song = SAVE_CUR_SONG(o);
        sPageBase = SAVE_DATA(o);
        sPageSong = song;
        if (song_valid(song)) {
            SAVE_DATA(o) = sPageBase + (song / SONGS_PER_PAGE) * SAVE_PAGE_SIZE;
            SAVE_CUR_SONG(o) = song % SONGS_PER_PAGE;
        } else {
            SAVE_DATA(o) = sNullPage;
            SAVE_CUR_SONG(o) = 0;
        }
    }
}

static void page_out(SaveFile *o)
{
    if (--sPageDepth == 0) {
        SAVE_DATA(o) = sPageBase;
        SAVE_CUR_SONG(o) = sPageSong;
    }
}

/* Which cursor modes address per-song tables. Mode 1 is the Challenge
 * course rankings, which are global. */
static int mode_0_3(SaveFile *o)
{
    s32 m = SAVE_CUR_MODE(o);
    return m == 0 || m == 3;
}
static int mode_0_2_3(SaveFile *o)
{
    s32 m = SAVE_CUR_MODE(o);
    return m == 0 || m == 2 || m == 3;
}
static int always(SaveFile *o)
{
    (void)o;
    return 1;
}

/* The retail accessors take up to seven register arguments; passing eight
 * through covers all of them. */
typedef int (*Accessor)(SaveFile *, int, int, int, int, int, int, int);

#define WRAP_READ(name, per_song)                                               \
    extern int orig_##name(SaveFile *, int, int, int, int, int, int, int);      \
    int name(SaveFile *o, int a, int b, int c, int d, int e, int f, int g)      \
    {                                                                           \
        int r;                                                                  \
        if (!per_song(o))                                                       \
            return orig_##name(o, a, b, c, d, e, f, g);                         \
        page_in(o);                                                             \
        r = orig_##name(o, a, b, c, d, e, f, g);                                \
        page_out(o);                                                            \
        return r;                                                               \
    }

/* Writers additionally do nothing for ids that are not regular songs. */
#define WRAP_WRITE(name, per_song)                                              \
    extern int orig_##name(SaveFile *, int, int, int, int, int, int, int);      \
    int name(SaveFile *o, int a, int b, int c, int d, int e, int f, int g)      \
    {                                                                           \
        int r;                                                                  \
        if (!per_song(o))                                                       \
            return orig_##name(o, a, b, c, d, e, f, g);                         \
        if (sPageDepth == 0 && !song_valid(SAVE_CUR_SONG(o)))                   \
            return 0;                                                           \
        page_in(o);                                                             \
        r = orig_##name(o, a, b, c, d, e, f, g);                                \
        page_out(o);                                                            \
        return r;                                                               \
    }

WRAP_READ(fn_8006C19C, mode_0_3)   /* score at cursor */
WRAP_READ(fn_8006C320, mode_0_3)   /* date at cursor */
WRAP_READ(fn_8006C510, mode_0_3)   /* name character at cursor */
WRAP_READ(fn_8006C790, mode_0_3)   /* rank a score would take */
WRAP_READ(fn_8006C6A0, always)     /* clear mark of a song */
WRAP_READ(fn_8006C6CC, mode_0_2_3) /* play count of a song */
WRAP_WRITE(fn_8006CB20, always)    /* insert score */
WRAP_WRITE(fn_8006D29C, always)    /* insert score (second table) */
WRAP_WRITE(fn_8006D60C, always)    /* raise clear mark */
WRAP_WRITE(fn_8006D650, mode_0_2_3) /* count a play */

/* ---- expert-chart purchase flags (0x8c + song in the retail block) -------- */

static u8 sScratch;

static u8 *purchase_ptr(SaveFile *o, s32 song)
{
    if (!song_valid(song)) {
        sScratch = 0;
        return &sScratch;
    }
    return save_base(o) + (song / SONGS_PER_PAGE) * SAVE_PAGE_SIZE + 0x8c + song % SONGS_PER_PAGE;
}

/* fn_8003BCF4: has the expert chart of this song been bought? */
int fn_8003BCF4(s32 song)
{
    return *purchase_ptr(fn_8006AE18(), song) != 0;
}

/* fn_8003BD38: mark as bought */
void fn_8003BD38(s32 song)
{
    SaveFile *o = fn_8006AE18();
    u8 *p = purchase_ptr(o, song);
    if (*p != 1) {
        *p = 1;
        SAVE_DIRTY(o) = 1;
    }
}

/* fn_8003BD84: mark as bought and seen */
void fn_8003BD84(s32 song)
{
    SaveFile *o = fn_8006AE18();
    u8 *p = purchase_ptr(o, song);
    if (*p != 2) {
        *p = 2;
        SAVE_DIRTY(o) = 1;
    }
}

/* fn_8003BC40: state shown on a song panel (3 = expert chart newly bought,
 * otherwise the song's clear mark). */
int fn_8003BC40(int group, int mode, s32 song)
{
    SaveFile *o;
    if (mode == 2 || mode == 5) {
        if (*purchase_ptr(fn_8006AE18(), song) == 1)
            return 3;
    }
    o = fn_8006AE18();
    SAVE_CUR_SUB(o) = group;
    SAVE_CUR_DIFF(o) = mode % 9;
    SAVE_CUR_SONG(o) = song;
    return fn_8006C6A0(o, 0, 0, 0, 0, 0, 0, 0) & 0xFF;
}

/* ---- whole-block operations, run once per page ---------------------------- */

extern void orig_fn_8006B0E4(SaveFile *o); /* fill a block with default records */
extern int orig_fn_8006BF90(SaveFile *o);  /* sanitise a loaded block; < 0 if its version is wrong */

void fn_8006B0E4(SaveFile *o)
{
    u8 *base = SAVE_DATA(o);
    int p;
    memset(base, 0, SAVE_PAGES * SAVE_PAGE_SIZE);
    for (p = SAVE_PAGES - 1; p >= 0; p--) {
        SAVE_DATA(o) = base + p * SAVE_PAGE_SIZE;
        orig_fn_8006B0E4(o);
    }
    SAVE_DATA(o) = base;
}

int fn_8006BF90(SaveFile *o)
{
    u8 *base = SAVE_DATA(o);
    int p, r;
    for (p = SAVE_PAGES - 1; p >= 1; p--) {
        SAVE_DATA(o) = base + p * SAVE_PAGE_SIZE;
        orig_fn_8006BF90(o);
    }
    SAVE_DATA(o) = base;
    r = orig_fn_8006BF90(o);
    return r;
}

/* The save gets its own file name so it never collides with a retail save
 * (the layouts are not compatible). */
const char gSaveTitle[] = "DONKEY KONGA 2 SONGMOD";
