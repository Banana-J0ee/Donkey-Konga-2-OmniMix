/*
 * Stage list. The game picks one of six themes at random for the background
 * of a song, and each theme has two stage folders in HAIKEI/ (the second one
 * is used by two of the game modes). The folder names were a 12-entry table
 * and the theme count a constant.
 *
 * The list here is the game's own twelve plus the four seasons of Donkey
 * Konga 3 (converted to this game's stage format by tools/songs/dk3stage.py).
 * A theme is only offered if its files are on the disc, so a disc without
 * the extra stages behaves like the retail game.
 */
#include "mod.h"

#define RETAIL_THEMES 6
#define MAX_THEMES 10
#define MAX_STAGES (MAX_THEMES * 2)

/* 8 bytes per name: the game indexes this table with stage * 8. */
const char gStageNames[MAX_STAGES][8] = {
    "SEA",    "SEA2",    "TOWN",   "TOWN2",   "PARK",   "PARK2",   "JUNGLE", "JUNGLE2", "HONEY",  "HONEY2",
    "SNOW",   "SNOW2",   "SPRING", "SPRING2", "SUMMER", "SUMMER2", "AUTUMN", "AUTUMN2", "WINTER", "WINTER2",
};

static const char *const sStageFiles[4] = {"/model_00.nut", "/model_00.nud", "/camera.gyc", "/setting.txt"};

static u8 sReady;
static u8 sThemeCount = RETAIL_THEMES;
static u8 sThemes[MAX_THEMES] = {0, 1, 2, 3, 4, 5}; /* themes that are on the disc */

extern int fn_8005884C(const char *path); /* path -> disc entry number, -1 if there is no such file */
extern s32 lbl_801BCF80;                  /* theme of the previous random pick, -1 at boot */

static inline __attribute__((always_inline)) char *append(char *d, const char *s)
{
    while ((*d = *s++) != 0)
        d++;
    return d;
}

/* (helpers that stay real functions are named mod_*: the test harness treats those as part of the mod) */
static int mod_StageFilesExist(int stage)
{
    char path[40];
    int i;
    for (i = 0; i < 4; i++) {
        append(append(append(path, "HAIKEI/"), gStageNames[stage]), sStageFiles[i]);
        if (fn_8005884C(path) == -1)
            return 0;
    }
    return 1;
}

static void mod_StageInit(void)
{
    int t;
    if (sReady)
        return;
    sReady = 1;
    for (t = RETAIL_THEMES; t < MAX_THEMES; t++)
        if (mod_StageFilesExist(t * 2) && mod_StageFilesExist(t * 2 + 1))
            sThemes[sThemeCount++] = t;
    OSReport("songmod: %d stage themes\n", sThemeCount);
}

/* Can this stage be used? The game's own stages always can. */
int mod_StageOnDisc(int stage)
{
    int i;
    if (stage < RETAIL_THEMES * 2)
        return stage >= 0;
    mod_StageInit();
    for (i = RETAIL_THEMES; i < sThemeCount; i++)
        if (sThemes[i] == stage / 2)
            return 1;
    return 0;
}

/*
 * Random stage for a song, as fn_80018844 did it: a theme other than the last
 * one picked, and its second folder in modes 1 and 2.
 */
int mod_PickStage(int mode)
{
    int n, pick;
    mod_StageInit();
    n = sThemeCount;
    pick = fn_800D8280() % n;
    if (pick == lbl_801BCF80)
        pick = (pick + 1) % n;
    lbl_801BCF80 = pick;
    return sThemes[pick] * 2 + (mode == 1 || mode == 2);
}
