/*
 * Animated stages ("scenes").
 *
 * The game's stage is one model, drawn once per frame; only its camera moves. A stage converted
 * from Donkey Konga 3 (tools/songs/dk3stage.py) carries a scene description behind that model:
 * more models, a list of nodes saying where each one stands, and for the animated props the
 * skinning matrices of every animation frame. This file is the player for it:
 *
 *   - the scene's models are registered with the engine next to the stage model,
 *   - every frame the nodes are placed (turntables turn round in one second when told to),
 *     the props' vertices are skinned for the current animation frame, and each node's model is
 *     drawn with its matrix,
 *   - the animation runs once per bar of the song that is playing, as in Donkey Konga 3.
 *
 * The file is compiled with hardware floating point (see build_mod.py: *_fp.c); its entry
 * points replace or follow ordinary calls in the game, where no float register is live.
 */
#include "mod.h"

typedef float f32;

/* ---- file format (see dk3stage.py) ---------------------------------------- */

typedef struct {
    char magic[4]; /* "DKSC" */
    u16 version, flags;
    u16 models, nodes, props, frames;
    u32 modelTable, nodeTable, propTable, size;
} SceneHeader;
typedef struct {
    u32 offset, pad;
} SceneModel;
typedef struct {
    u16 model;
    short parent;
    u16 flags, pad;
    f32 before[9];
    f32 after[12];
    u32 pad2;
} SceneNode;
typedef struct {
    u16 model, joints, meshes, pad;
    u32 matrices, table;
} SceneProp;
typedef struct {
    u16 mesh, verts;
    u32 influences, pad[2];
} ScenePropMesh;

#define SCENE_STARTS_TURNED 1
#define NODE_TURNS 1

/* ---- limits and constants --------------------------------------------------- */

#define SCENE_ID 0x444B5300u /* ids of the scene's models in the engine's model list */
#define MAX_NODES 192
#define MAX_PROP_MESHES 64
#define TURN_FRAMES 60       /* a turntable takes a second to turn round */
#define TURN_EVERY_BARS 16   /* ... and does so every 16 bars */
#define FREE_BAR_FRAMES 120  /* length of a bar when no song is playing: two seconds */

/* ---- engine --------------------------------------------------------------- */

extern int fn_80076DB8(void *model, u32 id, int flag); /* register a model; fixes up its pointers */
extern void fn_80076E68(u32 id);                       /* remove a model */
extern void fn_8007804C(u32 id);                       /* draw a model with the current matrix */
extern void fn_800743BC(void);                         /* push the current matrix */
extern void fn_80074420(void);                         /* pop it */
extern void fn_80074868(const f32 *m);                 /* current matrix = m (16 floats, row vectors) */
extern void DCFlushRange(void *p, u32 n);

/* ---- state ------------------------------------------------------------------ */

/* set by patched game code (50_stages.patch) */
u8 *gStageScore;     /* the chart player whose clock advanced this frame */
s32 gStageScoreFresh;
s32 gStageClear;     /* a player's gauge has passed the clear line */

static struct {
    void *owner;
    SceneHeader *scene;
    s32 turn;      /* 0 .. TURN_FRAMES: how far the turntables are turned */
    s32 freeFrame; /* bar position while no song is playing */
    u32 freeBars;
    s32 flip;      /* which of the two vertex buffers was written last */
    s32 propMeshes;
    struct {
        u8 *record; /* the mesh in its model */
        f32 *rest;  /* vertices as stored */
        f32 *out[2];
    } mesh[MAX_PROP_MESHES];
    f32 world[MAX_NODES][12];
} S;

static const f32 sSine[31] = { /* sin(pi k / 60) */
    0.0f, 0.0523359562f, 0.104528463f, 0.156434465f, 0.207911691f, 0.258819045f,
    0.309016994f, 0.35836795f, 0.406736643f, 0.4539905f, 0.5f, 0.544639035f,
    0.587785252f, 0.629320391f, 0.669130606f, 0.707106781f, 0.743144825f, 0.777145961f,
    0.809016994f, 0.838670568f, 0.866025404f, 0.891006524f, 0.913545458f, 0.933580426f,
    0.951056516f, 0.965925826f, 0.978147601f, 0.987688341f, 0.994521895f, 0.998629535f,
    1.0f,
};

static f32 sine(int k) /* sin(pi k / 60), 0 <= k <= 60 */
{
    return sSine[k <= 30 ? k : 60 - k];
}

/* ---- song clock ------------------------------------------------------------- */

static int in_ram(const void *p)
{
    u32 a = (u32)p;
    return a >= 0x80003100u && a < 0x81800000u && (a & 3) == 0;
}

/*
 * Position in the song as (bar, fraction of the bar), from the chart player's clock and tempo
 * map - what Donkey Konga 3 computes with its fn_8005141C. A bar is four quarter notes whatever
 * the time signature says, counted from the end of the chart's lead-in bar. Times are in
 * microseconds. Returns 0 if there is nothing to read.
 */
int mod_SongPosition(const u8 *score, u32 *bar, f32 *phase)
{
    const u8 *map;
    const u32 *e;
    u32 tpq, now, first, lead, audio, count, us, tick, rel, i, quarter, len;

    if (!in_ram(score))
        return 0;
    map = *(const u8 **)(score + 0xb8);
    tpq = *(const u32 *)(score + 0x168);
    if (!in_ram(map) || tpq == 0 || tpq > 0x4000)
        return 0;
    now = *(const u32 *)(score + 0x15c);
    first = *(const u32 *)(score + 0x16c); /* tick where the lead-in bar ends */
    lead = *(const u32 *)(score + 0x170);  /* ... its time in the chart */
    audio = *(const u32 *)(score + 0x174); /* ... and on the clock */
    if (now + lead < audio)
        return 0;
    us = now + lead - audio; /* time in the chart */
    count = *(const u32 *)(map + 0x10);
    e = *(const u32 *const *)(map + 0x14);
    if (count == 0 || count > 0x1000 || !in_ram(e))
        return 0;
    /* tempo map entries: tick, time, length of a quarter note, 3 more words */
    for (i = 0; i + 1 < count && e[(i + 1) * 6 + 1] <= us; i++)
        ;
    e += i * 6;
    quarter = e[2];
    if (quarter == 0 || us < e[1] || quarter > 0xFFFFFFFFu / tpq)
        return 0;
    us -= e[1];
    tick = e[0] + us / quarter * tpq + us % quarter * tpq / quarter;
    len = 4 * tpq;
    if (tick >= first) {
        rel = tick - first;
        *bar = rel / len;
        rel %= len;
    } else { /* still in the lead-in */
        rel = (first - tick) % len;
        rel = rel ? len - rel : 0;
        *bar = 0;
    }
    *phase = (f32)rel / (f32)len;
    return 1;
}

/* ---- loading ---------------------------------------------------------------- */

void mod_SceneUnload(void *owner)
{
    SceneHeader *h = S.scene;
    int i;
    if (h == NULL || S.owner != owner)
        return;
    for (i = 0; i < h->models; i++)
        fn_80076E68(SCENE_ID + i);
    for (i = 0; i < S.propMeshes; i++)
        fn_80084694(S.mesh[i].out[0]); /* both buffers are one allocation */
    S.scene = NULL;
    S.owner = NULL;
    S.propMeshes = 0;
}

/* Called when the stage's files have arrived and its model has been registered. */
void mod_SceneLoad(void *stage)
{
    u8 *model = *(u8 **)((u8 *)stage + 0x16c);
    SceneHeader *h;
    SceneModel *models;
    SceneProp *props;
    u32 off;
    int i, k, n;

    if (S.scene != NULL)
        mod_SceneUnload(S.owner);
    off = *(u32 *)(model + 0xc);
    if (off == 0)
        return;
    h = (SceneHeader *)(model + off);
    if (h->magic[0] != 'D' || h->magic[1] != 'K' || h->magic[2] != 'S' || h->magic[3] != 'C' || h->version != 1 ||
        h->nodes > MAX_NODES || h->frames == 0)
        return;
    props = (SceneProp *)((u8 *)h + h->propTable);
    for (i = 0, n = 0; i < h->props; i++)
        n += props[i].meshes;
    if (n > MAX_PROP_MESHES)
        return;

    models = (SceneModel *)((u8 *)h + h->modelTable);
    for (i = 0; i < h->models; i++) {
        fn_80076E68(SCENE_ID + i);
        fn_80076DB8((u8 *)h + models[i].offset, SCENE_ID + i, 1);
    }
    n = 0;
    for (i = 0; i < h->props; i++) {
        ScenePropMesh *pm = (ScenePropMesh *)((u8 *)h + props[i].table);
        u8 *m = (u8 *)h + models[props[i].model].offset;
        for (k = 0; k < props[i].meshes; k++, n++) {
            u32 size = (pm[k].verts * 12u + 31) & ~31u;
            S.mesh[n].record = m + 0x20 + pm[k].mesh * 0x80;
            S.mesh[n].rest = *(f32 **)(S.mesh[n].record + 0x60);
            S.mesh[n].out[0] = fn_800845BC(size * 2);
            S.mesh[n].out[1] = (f32 *)((u8 *)S.mesh[n].out[0] + size);
            if (S.mesh[n].out[0] == NULL) { /* out of memory: the stage is just its backdrop */
                S.propMeshes = n;
                S.scene = h;
                S.owner = stage;
                mod_SceneUnload(stage);
                return;
            }
        }
    }
    S.propMeshes = n;
    S.scene = h;
    S.owner = stage;
    S.turn = (h->flags & SCENE_STARTS_TURNED) ? TURN_FRAMES : 0;
    S.freeFrame = 0;
    S.freeBars = 0;
    S.flip = 0;
    gStageClear = 0;
    OSReport("songmod: stage scene, %d models, %d nodes, %d animated\n", h->models, h->nodes, h->props);
}

/* ---- every frame ------------------------------------------------------------ */

static void skin(const SceneHeader *h, int frame)
{
    const SceneProp *props = (const SceneProp *)((const u8 *)h + h->propTable);
    int i, k, n = 0;
    S.flip ^= 1;
    for (i = 0; i < h->props; i++) {
        const ScenePropMesh *pm = (const ScenePropMesh *)((const u8 *)h + props[i].table);
        const f32 *matrices = (const f32 *)((const u8 *)h + props[i].matrices) + frame * props[i].joints * 12;
        for (k = 0; k < props[i].meshes; k++, n++) {
            const u8 *inf = (const u8 *)h + pm[k].influences;
            const f32 *src = S.mesh[n].rest;
            f32 *dst = S.mesh[n].out[S.flip];
            f32 *end = dst + pm[k].verts * 3;
            for (; dst < end; dst += 3, src += 3, inf += 20) {
                const f32 *w = (const f32 *)(inf + 4);
                f32 x = src[0], y = src[1], z = src[2];
                const f32 *m = matrices + inf[0] * 12;
                f32 a = w[0];
                f32 ox = a * (x * m[0] + y * m[3] + z * m[6] + m[9]);
                f32 oy = a * (x * m[1] + y * m[4] + z * m[7] + m[10]);
                f32 oz = a * (x * m[2] + y * m[5] + z * m[8] + m[11]);
                int j;
                for (j = 1; j < 4; j++) {
                    a = w[j];
                    if (a == 0.0f)
                        continue;
                    m = matrices + inf[j] * 12;
                    ox += a * (x * m[0] + y * m[3] + z * m[6] + m[9]);
                    oy += a * (x * m[1] + y * m[4] + z * m[7] + m[10]);
                    oz += a * (x * m[2] + y * m[5] + z * m[8] + m[11]);
                }
                dst[0] = ox;
                dst[1] = oy;
                dst[2] = oz;
            }
            /* the graphics processor reads vertices from memory, not through the CPU's cache, and
               may still be drawing last frame's: hence the flush and the two buffers */
            DCFlushRange(S.mesh[n].out[S.flip], pm[k].verts * 12u);
            *(f32 **)(S.mesh[n].record + 0x60) = S.mesh[n].out[S.flip];
        }
    }
}

/* r = a (3x3) x b (3x3), row vectors */
static void mul33(const f32 *a, const f32 *b, f32 *r)
{
    int i;
    for (i = 0; i < 3; i++, a += 3, r += 3) {
        r[0] = a[0] * b[0] + a[1] * b[3] + a[2] * b[6];
        r[1] = a[0] * b[1] + a[1] * b[4] + a[2] * b[7];
        r[2] = a[0] * b[2] + a[1] * b[5] + a[2] * b[8];
    }
}

static void place(const SceneHeader *h)
{
    const SceneNode *node = (const SceneNode *)((const u8 *)h + h->nodeTable);
    /* turn angle pi * turn / TURN_FRAMES */
    f32 s = sine(S.turn);
    f32 c = S.turn <= 30 ? sine(30 - S.turn) : -sine(S.turn - 30);
    int i;
    for (i = 0; i < h->nodes; i++, node++) {
        f32 local[12];
        f32 *w = S.world[i];
        const f32 *l = node->after;
        if (node->flags & NODE_TURNS) {
            /* before x rotY(angle) x after */
            const f32 *b = node->before;
            f32 t[9];
            int r;
            for (r = 0; r < 3; r++, b += 3) {
                t[r * 3 + 0] = b[0] * c + b[2] * s;
                t[r * 3 + 1] = b[1];
                t[r * 3 + 2] = b[2] * c - b[0] * s;
            }
            mul33(t, node->after, local);
            local[9] = node->after[9];
            local[10] = node->after[10];
            local[11] = node->after[11];
            l = local;
        }
        if (node->parent >= 0 && node->parent < i) {
            const f32 *p = S.world[node->parent];
            mul33(l, p, w);
            w[9] = l[9] * p[0] + l[10] * p[3] + l[11] * p[6] + p[9];
            w[10] = l[9] * p[1] + l[10] * p[4] + l[11] * p[7] + p[10];
            w[11] = l[9] * p[2] + l[10] * p[5] + l[11] * p[8] + p[11];
        } else {
            int k;
            for (k = 0; k < 12; k++)
                w[k] = l[k];
        }
    }
}

/* Replaces the game's "draw the stage model" call. */
void mod_SceneDraw(u32 id)
{
    const SceneHeader *h;
    const SceneNode *node;
    u32 bar;
    f32 phase;
    int i, frame, turned;

    fn_8007804C(id);
    h = S.scene;
    if (h == NULL)
        return;

    /* where in the bar are we? */
    if (gStageScoreFresh > 0 && mod_SongPosition(gStageScore, &bar, &phase)) {
        S.freeFrame = (s32)(phase * (f32)FREE_BAR_FRAMES);
        S.freeBars = bar;
    } else {
        if (++S.freeFrame >= FREE_BAR_FRAMES) {
            S.freeFrame = 0;
            S.freeBars++;
        }
        bar = S.freeBars;
        phase = (f32)S.freeFrame / (f32)FREE_BAR_FRAMES;
    }
    gStageScoreFresh = 0;
    frame = (s32)(phase * (f32)h->frames);
    if (frame < 0)
        frame = 0;
    if (frame >= h->frames)
        frame = h->frames - 1;

    /* which way round should the turntables be? */
    turned = (h->flags & SCENE_STARTS_TURNED) != 0;
    if (gStageClear)
        turned ^= 1;
    if ((bar / TURN_EVERY_BARS) & 1)
        turned ^= 1;
    if (turned && S.turn < TURN_FRAMES)
        S.turn++;
    else if (!turned && S.turn > 0)
        S.turn--;

    skin(h, frame);
    place(h);
    node = (const SceneNode *)((const u8 *)h + h->nodeTable);
    for (i = 0; i < h->nodes; i++, node++) {
        const f32 *w = S.world[i];
        f32 m[16];
        m[0] = w[0]; m[1] = w[1]; m[2] = w[2]; m[3] = 0.0f;
        m[4] = w[3]; m[5] = w[4]; m[6] = w[5]; m[7] = 0.0f;
        m[8] = w[6]; m[9] = w[7]; m[10] = w[8]; m[11] = 0.0f;
        m[12] = w[9]; m[13] = w[10]; m[14] = w[11]; m[15] = 1.0f;
        fn_800743BC();
        fn_80074868(m);
        fn_8007804C(SCENE_ID + node->model);
        fn_80074420();
    }
}
