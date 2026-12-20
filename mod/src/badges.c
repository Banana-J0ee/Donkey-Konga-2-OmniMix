/*
 * Badges (the player icons shown beside scores).
 *
 * The game has a texture pack of 32 icons, Select/badge_tex.nut: number 0 is the "?" icon,
 * 1..30 are the badges - ten owned from the start, twenty won in Match That Badge - and 31 is
 * "COM". A badge is a byte: in the score records of the save file, and in the four "current
 * badge" bytes of the players. Its texture is the pack's base id plus that number wherever it
 * is drawn.
 *
 * The mod allows more badges: textures appended to the pack become badges 32, 33, ...
 * (BADGE_EXTRA=n in SongInfo.res says how many). They are not part of the game's collection:
 * nothing unlocks them, Match That Badge does not hand them out and the Badge Collection
 * screen does not list them. They are simply offered, after the badges the player owns,
 * wherever a badge is chosen:
 *
 *   - the badge picker after a song that made the top three (CBadgeSelect, fn_8000A600), and
 *   - the one after a mini-game high score (in PbChance, fn_8002DDFC).
 *
 * Both keep their list of choices in the object, with room for the game's 31. The patches
 * (60_badges.patch) make the objects bigger and move the lists to the new space at the end.
 */
#include "mod.h"

#define BADGE_COM 31
#define BADGE_FIRST_EXTRA 32

s32 gBadgeExtra; /* set by mod_InitSongs */

extern u8 lbl_801BC960[4]; /* the players' current badges */

/* A picker's list of choices is complete: add the extra badges. Returns the new length. */
int mod_BadgeListExtend(u8 *list, int count)
{
    int k;
    for (k = 0; k < gBadgeExtra; k++)
        list[count++] = (u8)(BADGE_FIRST_EXTRA + k);
    return count;
}

/* Is this a badge number the disc has a picture for? */
static int badge_known(u32 badge)
{
    return badge <= BADGE_COM || badge - BADGE_FIRST_EXTRA < (u32)gBadgeExtra;
}

/*
 * PbChance: where the picker's cursor starts - on the player's current badge.
 * (Replaces the game's search, which only looked at the first 31 places of the list. When no
 * list was built, because the score did not rank, the game searches whatever the list holds;
 * that is kept.)
 */
#define PB_LIST 0x20c /* moved from 0x1d4 */
void mod_PbBadgeCursor(u8 *pb)
{
    const u8 *list = pb + PB_LIST;
    u32 player = *(u32 *)(pb + 0x128);
    u8 current = lbl_801BC960[player & 3];
    int built = pb[0x1f4] != 0;
    s32 n = built ? *(s32 *)(pb + 0x1d0) : 31;
    s32 i;

    for (i = 0; i < n; i++)
        if (list[i] == current)
            break;
    if (i >= n || (!built && list[i] > 30))
        i = 0;
    *(s32 *)(pb + 0x1cc) = i;
}

/*
 * fn_800486A4: the record panel of the menus is told the badges of a rank. A save file may
 * name a badge this disc no longer has (it was built with fewer extra badges since): show the
 * "?" badge then instead of a texture that is not there.
 */
extern void orig_fn_800486A4(void *panel, int rank, s32 b0, s32 b1, s32 b2, s32 b3);

static s32 shown(s32 badge)
{
    return badge < 0 || badge_known((u32)badge) ? badge : 0;
}

void fn_800486A4(void *panel, int rank, s32 b0, s32 b1, s32 b2, s32 b3)
{
    orig_fn_800486A4(panel, rank, shown(b0), shown(b1), shown(b2), shown(b3));
}
