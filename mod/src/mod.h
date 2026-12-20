/*
 * Dynamic song list mod for Donkey Konga 2 (GY2E01).
 *
 * Shared declarations. Game functions are referenced by the names dtk gave
 * them (fn_ADDRESS); the comment beside each says what it does.
 *
 * Compiled with clang for PowerPC with -msoft-float, so this code never
 * touches floating-point registers (wrappers can sit in front of game
 * functions that take float arguments without disturbing them).
 */
#ifndef MOD_H
#define MOD_H

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed int s32;

#define NULL ((void *)0)

/* ---- limits ------------------------------------------------------------ */

/* The retail save block holds per-song tables for exactly 32 songs. The mod
 * keeps that layout and stores several such blocks ("pages") back to back,
 * 32 songs per page. */
#define SONGS_PER_PAGE 32
#define SAVE_PAGE_SIZE 0x3998 /* size of the retail save block */
#define SAVE_PAGES 8          /* 8 * 32 = 256 song slots */
/* Memory card blocks for the data area: ceil((pages * size + 4) / 0x2000).
 * The file on the card is 2 * SAVE_DATA_BLOCKS + 1 blocks (data, backup, header). */
#define SAVE_DATA_BLOCKS 15
/* Some counters in the save are single bytes ("songs cleared in a course"),
 * so the regular song count is capped below 255. */
#define MAX_SONGS 254
/* Badges are drawn as texture 0x200 + number in the menus, and the next pack starts at 0x280:
 * numbers 32..127 are free for extra badges. */
#define MAX_EXTRA_BADGES 96

/* ---- game types (only the fields the mod touches) ----------------------- */

typedef struct ResBundle { /* CResourceBundle: parsed "KEY=value" text file */
    char *text;
    s32 count;
    char **keys;
    char **values;
} ResBundle;

/* CSaveFile and its game-specific subclass. Offsets from the disassembly. */
#define SAVE_TITLE(o) (*(const char **)((u8 *)(o) + 0x84))
#define SAVE_BLOCKS(o) (*(s32 *)((u8 *)(o) + 0x8c))
#define SAVE_DIRTY(o) (*(u8 *)((u8 *)(o) + 0xa0))
#define SAVE_DATA(o) (*(u8 **)((u8 *)(o) + 0xa8))
#define SAVE_CUR_MODE(o) (*(s32 *)((u8 *)(o) + 0xac))
#define SAVE_CUR_SUB(o) (*(s32 *)((u8 *)(o) + 0xb0))
#define SAVE_CUR_DIFF(o) (*(s32 *)((u8 *)(o) + 0xb4))
#define SAVE_CUR_SONG(o) (*(s32 *)((u8 *)(o) + 0xbc))
typedef struct SaveFile SaveFile;

/* ---- game functions ------------------------------------------------------ */

extern void *fn_8006AD58(void);                           /* resource manager singleton */
extern ResBundle *fn_8006ABD8(void *mgr, const char *nm); /* find bundle by name */
extern char *fn_8006A700(ResBundle *b, const char *key, int n); /* n-th value of key */
extern SaveFile *fn_8006AE18(void);                       /* save file singleton */
extern void *fn_800845BC(u32 size);                       /* operator new[] */
extern void fn_80084694(void *p);                         /* operator delete[] */
extern int fn_800D8510(const char *a, const char *b);     /* strcmp */
extern int fn_800D8280(void);                             /* rand */
extern void *memset(void *dst, int c, u32 n);
extern void *memcpy(void *dst, const void *src, u32 n);
extern void OSReport(const char *fmt, ...);

/* ---- mod state ----------------------------------------------------------- */

/* Number of regular (selectable, score-keeping) songs. SongInfo.res lists
 * them first, followed by the ending song and the tutorial, so:
 *   ids 0 .. N-1  regular songs
 *   id  N         ending song
 *   id  N+1       tutorial chart (SongInfo entry) / "random" (menu id)
 */
extern s32 gNumSongs;
/* Song select order: the songs (with an extra command panel after every
 * gReturnEvery songs, if set), then 0x100 (random), then 0xFFFE (command
 * panel). gWheelCount entries. */
extern s32 *gSongOrder;
extern s32 gWheelCount;
extern s32 gReturnEvery;
extern s32 gBadgeExtra; /* badges after the game's own 0..31 (badges.c) */
extern s32 **gShopOrder;  /* shop order: pointers to every gSongOrder entry but random, NULL-terminated */

#endif
