/*
 * Song list: count, ordering tables, stream paths and the menu helpers that
 * replace fixed-size loops in the game.
 */
#include "mod.h"

s32 gNumSongs = 32; /* retail value until SongInfo.res has been read */
s32 *gSongOrder;
s32 gWheelCount = 34;
s32 gReturnEvery;
s32 **gShopOrder;

#define ORDER_RANDOM 0x100
#define ORDER_COMMAND 0xFFFE /* the "return" panel */

/* Retail order table, used until mod_InitSongs has run (it never should be:
 * the menus are created long after the resources are loaded). */
extern s32 lbl_800DF314[];

static int str_eq(const char *a, const char *b)
{
    while (*a && *a == *b) {
        a++;
        b++;
    }
    return *a == *b;
}

static int count_key(const ResBundle *b, const char *key)
{
    int i, n = 0;
    for (i = 0; i < b->count; i++)
        if (str_eq(b->keys[i], key))
            n++;
    return n;
}

/* Value of an optional number setting in a bundle, or `fallback`. */
static int setting(const ResBundle *b, const char *key, int fallback)
{
    int i;
    for (i = 0; i < b->count; i++) {
        if (str_eq(b->keys[i], key)) {
            const char *v = b->values[i];
            int n = 0, digits = 0;
            while (*v == ' ')
                v++;
            for (; *v >= '0' && *v <= '9'; v++, digits++)
                n = n * 10 + (*v - '0');
            return digits ? n : fallback;
        }
    }
    return fallback;
}

/*
 * Called once, when the resource manager has finished loading and parsing
 * every file in Resource/ (hooked at the end of fn_8006AAC8).
 *
 * SongInfo.res may end with the line RETURN_EVERY=k: the song wheel then gets
 * an extra command ("return") panel after every k songs, so that leaving a
 * long list does not mean scrolling to its end.
 */
void mod_InitSongs(void)
{
    ResBundle *info = fn_8006ABD8(fn_8006AD58(), "SongInfo");
    int entries, n, i, every, extra, w, s;

    if (gSongOrder != NULL || info == NULL)
        return;

    entries = count_key(info, "SONGNAME");
    n = entries - 2; /* the last two entries are the ending song and the tutorial */
    if (n < 1)
        n = 1;
    if (n > MAX_SONGS)
        n = MAX_SONGS;
    if (n > SAVE_PAGES * SONGS_PER_PAGE)
        n = SAVE_PAGES * SONGS_PER_PAGE;
    gNumSongs = n;

    every = setting(info, "RETURN_EVERY", 0);
    if (every < 1 || every >= n)
        every = 0;
    gReturnEvery = every;

    /* BADGE_EXTRA=n: the badge texture pack has n badges after the game's own (badges.c) */
    gBadgeExtra = setting(info, "BADGE_EXTRA", 0);
    if (gBadgeExtra < 0 || gBadgeExtra > MAX_EXTRA_BADGES)
        gBadgeExtra = 0;
    extra = every ? (n - 1) / every : 0;

    gSongOrder = fn_800845BC((u32)(n + extra + 2) * sizeof(s32));
    w = 0;
    for (i = 0; i < n; i++) {
        if (every && i && i % every == 0)
            gSongOrder[w++] = ORDER_COMMAND;
        gSongOrder[w++] = i;
    }
    gSongOrder[w++] = ORDER_RANDOM;
    gSongOrder[w++] = ORDER_COMMAND;
    gWheelCount = w;

    /* The shop lists everything on the wheel except "Random". */
    gShopOrder = fn_800845BC((u32)w * sizeof(s32 *));
    s = 0;
    for (i = 0; i < w; i++)
        if (gSongOrder[i] != ORDER_RANDOM)
            gShopOrder[s++] = &gSongOrder[i];
    gShopOrder[s] = NULL;

    OSReport("songmod: %d SongInfo entries, %d regular songs, %d wheel panels\n", entries, n, w);
}

/* ---- stream paths --------------------------------------------------------- */

#define NUM_FIXED_STREAMS 20 /* stream/main/..., ids 0-19; song i is id 20 + i */
extern char lbl_8014A190[][0x20]; /* retail path table, built at boot: 54 * 0x20 bytes */

static char sStreamPath[8][0x20];
static u32 sStreamPathNext;

/*
 * Path of a stream by id. Retail indexes a 54-entry table; ids past the
 * fixed menu streams are song audio, "stream/score/NN.dsp" with NN = song
 * index + 1, so the path is built on demand instead.
 */
const char *mod_StreamPath(int id)
{
    static const char prefix[] = "sim:stream/score/";
    char *buf, *p;
    const char *s;
    int num, div, started;

    if (id >= 0 && id < NUM_FIXED_STREAMS)
        return lbl_8014A190[id];

    buf = sStreamPath[sStreamPathNext++ & 7];
    p = buf;
    for (s = prefix; *s; s++)
        *p++ = *s;

    num = id - NUM_FIXED_STREAMS + 1;
    if (id < 0 || num > 9999) {
        /* not a song (the menus ask for nonsense ids such as "random" + 20);
         * retail read a garbage path here and the open simply failed */
        *p++ = '-';
    } else {
        if (num < 10)
            *p++ = '0';
        started = 0;
        for (div = 1000; div > 0; div /= 10) {
            int d = (num / div) % 10;
            if (d || started || div == 1) {
                *p++ = (char)('0' + d);
                started = 1;
            }
        }
    }
    *p++ = '.';
    *p++ = 'd';
    *p++ = 's';
    *p++ = 'p';
    *p = 0;
    return buf;
}

/* ---- small helpers used from patched code --------------------------------- */

/* rand() % n */
int mod_Rand(int n)
{
    if (n <= 0)
        return 0;
    return fn_800D8280() % n;
}

/*
 * Challenge mode course list (replaces an unrolled 32-entry fill and
 * shuffle): all regular songs in random order. Courses are 6, 12 or "all"
 * (N + 1) songs long and the caller overwrites the last entry of the course
 * with the ending song, so the list always has room for at least 12 entries;
 * with fewer than 12 songs it simply repeats them.
 */
#define CHALLENGE_MIN_ENTRIES 12

static int challenge_capacity(void)
{
    int cap = gNumSongs + 1;
    return cap < CHALLENGE_MIN_ENTRIES ? CHALLENGE_MIN_ENTRIES : cap;
}

/* Size of the Challenge mode object (retail 0x20c) plus its song list. */
u32 mod_ChallengeObjectSize(void)
{
    return 0x20c + (u32)challenge_capacity() * sizeof(s32);
}

void mod_ChallengeShuffle(s32 *list)
{
    int n = gNumSongs, cap = challenge_capacity(), i;
    for (i = 0; i < cap; i++)
        list[i] = i % n;
    for (i = 0; i < n; i++) {
        int j = fn_800D8280() % n;
        s32 t = list[i];
        list[i] = list[j];
        list[j] = t;
    }
    if (n < cap) /* repeat the shuffled order rather than the natural one */
        for (i = n; i < cap; i++)
            list[i] = list[i % n];
}

/*
 * Song select: collect the songs whose panels are enabled, for the "Random"
 * panel to pick from (replaces a loop unrolled for 34 panels).
 */
void mod_BuildVisibleSongs(u8 *list)
{
    int count = *(s32 *)(list + 0x114);
    u8 **panels = *(u8 ***)(list + 0x10c);
    s32 *out = *(s32 **)(list + 0x178);
    s32 *num = (s32 *)(list + 0x174);
    const s32 *order = gSongOrder ? gSongOrder : lbl_800DF314;
    int i;

    for (i = 0; i < count; i++) {
        s32 song = order[i];
        if (song < 0x100 && (*(u32 *)(panels[i] + 0x10c) >> 31) == 1)
            out[(*num)++] = song;
    }
}

/* ---- song wheel ----------------------------------------------------------- */

/*
 * The song list is drawn as a wheel with the panels spread evenly over a full
 * turn. Retail has 34 panels; with many more they would overlap, so the
 * layout code is given stretched angles: neighbours keep the retail spacing
 * and panels more than half a (retail) turn away are parked at the back.
 */
#define WHEEL_RETAIL_PANELS 34
/*
 * Panels parked at the back are not drawn. Every panel drawn adds to the
 * frame's display list, and that buffer is sized for the retail wheel: with a
 * hundred panels it overflows into its own bookkeeping and the game crashes
 * when the frame is sent to the GPU. The panel draw functions test this bit
 * (unused by the game) next to the panel's own "visible" bit.
 */
#define PANEL_PARKED 0x100
static s32 *sWheelAngles;
static s32 sWheelCapacity;
s32 *gWheelCur; /* angle table the layout code reads during the current update */

static s32 *wheel_angles(u8 *list)
{
    int count = *(s32 *)(list + 0x114);
    s32 *angles = *(s32 **)(list + 0x110);
    u8 **panels = *(u8 ***)(list + 0x10c);
    int i;

    if (count <= WHEEL_RETAIL_PANELS)
        return angles;

    if (count > sWheelCapacity) {
        sWheelAngles = fn_800845BC((u32)count * sizeof(s32));
        sWheelCapacity = count;
    }
    for (i = 0; i < count; i++) {
        u32 *flags = (u32 *)(panels[i] + 0x10c);
        s32 a = angles[i] & 0xFFFF;
        if (a >= 0x8000)
            a -= 0x10000; /* signed distance from the front of the wheel */
        a = a * count / WHEEL_RETAIL_PANELS;
        if (a > 0x7FFF || a < -0x7FFF) {
            a = 0x8000;
            *flags |= PANEL_PARKED;
        } else {
            *flags &= ~PANEL_PARKED;
        }
        sWheelAngles[i] = a & 0xFFFF;
    }
    return sWheelAngles;
}

/*
 * Called after the game has spread the panels over the wheel. Its integer
 * spacing leaves a slightly wider gap between the last and the first panel;
 * that is invisible at retail size but would be magnified by the stretch
 * above, so larger wheels are spaced exactly.
 */
void mod_WheelSpread(u8 *list)
{
    int count = *(s32 *)(list + 0x114);
    s32 *angles = *(s32 **)(list + 0x110);
    int i;
    if (count <= WHEEL_RETAIL_PANELS)
        return;
    for (i = 0; i < count; i++)
        angles[i] = (s32)(((u32)i << 16) / (u32)count);
    /* mark the parked panels now, in case a frame is drawn before the first
     * layout pass */
    wheel_angles(list);
}

/* Called at the top of the wheel layout function (fn_80042C60). */
void mod_WheelPrepare(u8 *list)
{
    gWheelCur = wheel_angles(list);
}

/* Rotation speed in angle units per frame; retail uses 0x80 for 34 panels. */
int mod_WheelSpeed(int count)
{
    int speed = 0x80;
    if (count > WHEEL_RETAIL_PANELS) {
        speed = 0x80 * WHEEL_RETAIL_PANELS / count;
        if (speed < 1)
            speed = 1;
    }
    return speed;
}

/*
 * Scrolling a long list one panel at a time at the retail pace takes far too
 * long, so the wheel speeds up while the player keeps scrolling in the same
 * direction (holding the stick, or drumming without a pause).
 *
 * Replaces fn_8004ACD8, which the wheel calls on every frame it is at rest:
 * it reads the pads and returns 2 or 3 (having set up one step of rotation)
 * or the current state when nothing is pressed.
 */
extern int orig_fn_8004ACD8(u8 *list);

#define SCROLL_KEEP_FRAMES 15 /* rest frames after which the run is over */

static u8 *sScrollList;
static s32 sScrollDir, sScrollRun, sScrollRest;

int fn_8004ACD8(u8 *list)
{
    int state = orig_fn_8004ACD8(list);
    int count = *(s32 *)(list + 0x114);

    if (count <= WHEEL_RETAIL_PANELS)
        return state;

    if (state == 2 || state == 3) { /* a step starts */
        int base = mod_WheelSpeed(count);
        int step = 0x10000 / count;
        int mult, speed;

        if (list == sScrollList && state == sScrollDir && sScrollRest <= SCROLL_KEEP_FRAMES)
            sScrollRun++;
        else
            sScrollRun = 0;
        sScrollList = list;
        sScrollDir = state;
        sScrollRest = 0;

        mult = sScrollRun < 2 ? 1 : sScrollRun < 5 ? 2 : sScrollRun < 10 ? 4 : 6;
        speed = base * mult;
        if (speed > step)
            speed = step;
        *(s32 *)(list + 0x144) = speed;
    } else if (list == sScrollList && sScrollRest <= SCROLL_KEEP_FRAMES) {
        /* the run is over: back to the normal speed for anything else that
         * turns the wheel */
        if (++sScrollRest > SCROLL_KEEP_FRAMES)
            *(s32 *)(list + 0x144) = mod_WheelSpeed(count);
    }
    return state;
}

/*
 * Where a menu list opens. The menus remember the cursor of every list in memory and hand it
 * to fn_8004AF38 when the list is shown again; that function moves the cursor off a return
 * panel - to the first panel if it can - because in the game a return panel is the last thing
 * on a list. With return panels all along the song wheel that throws the player back to the
 * start of a long list every time they leave it, so here the wheel (and the shop's) reopens on
 * the return panel it was left by.
 */
extern int orig_fn_8004AF38(u8 *list, int pos);
extern u8 lbl_800EAE3C[]; /* vtable of the song wheel */
extern u8 lbl_800EBD6C[]; /* ... and of the shop's wheel */

int fn_8004AF38(u8 *list, int pos)
{
    const u8 *vtable = *(const u8 **)(list + 0xf4);
    if (gReturnEvery > 0 && (vtable == lbl_800EAE3C || vtable == lbl_800EBD6C)) {
        const u8 *panel = (*(u8 ***)(list + 0x10c))[pos];
        int enabled = (*(const u32 *)(panel + 0x10c) >> 31) == 1;
        int is_return = *(const s32 *)(panel + 0x110) == *(const s32 *)(list + 0x158);
        if (enabled && is_return)
            return pos;
    }
    return orig_fn_8004AF38(list, pos);
}

/* ---- play count ranking screen -------------------------------------------- */

extern int fn_8003BDD4(int mode, int song); /* play count of a song in a mode */

typedef struct StatEntry {
    s32 song;
    s32 count;
    s32 percent;
    const char *name;
    const char *ruby;
} StatEntry;

#define STAT_MODES 6
#define STAT_ROWS 32 /* rows the screen draws per mode */

/*
 * Replaces fn_8003E960, which filled a fixed 6 x 32 table with the play
 * count of every song and sorted it. The screen still shows 32 rows per
 * mode, so with more songs it now shows the 32 most played ones.
 */
void fn_8003E960(u8 *self)
{
    StatEntry *table = *(StatEntry **)(self + 0x120);
    s32 *totals = *(s32 **)(self + 0x124);
    ResBundle *info = fn_8006ABD8(fn_8006AD58(), "SongInfo");
    int n = gNumSongs;
    int mode, i, j;
    /* scratch: count per song, and the order after sorting */
    s32 *counts = fn_800845BC((u32)n * 2 * sizeof(s32));
    s32 *order = counts + n;

    for (mode = 0; mode < STAT_MODES; mode++) {
        StatEntry *rows = table + mode * STAT_ROWS;
        s32 total = 0, sum = 0, rem;

        for (i = 0; i < n; i++) {
            counts[i] = fn_8003BDD4(mode, i);
            total += counts[i];
            order[i] = i;
        }
        totals[mode] = total;

        /* most played first; ties keep the lower song number first */
        for (i = 1; i < n; i++) {
            s32 s = order[i];
            for (j = i; j > 0 && counts[order[j - 1]] < counts[s]; j--)
                order[j] = order[j - 1];
            order[j] = s;
        }

        for (i = 0; i < STAT_ROWS; i++) {
            StatEntry *e = &rows[i];
            if (i < n) {
                s32 s = order[i];
                e->song = s;
                e->count = counts[s];
                e->percent = total < 1 ? 0 : counts[s] * 100 / total;
                e->name = fn_8006A700(info, "SONGNAME", s);
                e->ruby = fn_8006A700(info, "RUBY", s);
            } else {
                e->song = i;
                e->count = 0;
                e->percent = 0;
                e->name = "";
                e->ruby = "";
            }
        }

        /* Rounding: hand the missing points to the top rows so the column adds
         * up to 100, as retail does. */
        if (total >= 1) {
            for (i = 0; i < n; i++)
                sum += counts[i] * 100 / total;
            rem = 100 - sum;
            for (i = 0; i < rem && i < STAT_ROWS && i < n; i++)
                rows[i].percent++;
        }
    }

    fn_80084694(counts);

    /* tail of the retail function: scroll position and state */
    *(u32 *)(self + 0x130) = 0x44998000; /* 1228.0f */
    *(s32 *)(self + 0x108) = 0;
    *(u32 *)(self + 0x10c) |= 1;
    *(s32 *)(self + 0x104) = 3;
}
