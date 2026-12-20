# Badges

Badges are the 48x48 player icons the game shows beside scores. This is how the game handles
them, what the mod changes so that a disc can carry more (`mod/src/badges.c`,
`mod/patches/60_badges.patch`), and how the tools put them there (`tools/songs/badges.py`).

## In the game

One texture pack holds them: `files/Select/badge_tex.nut`, with a copy per language folder
(`files/_us/Select/badge_tex.nut` on the US disc, which is the one the US game loads; the plain
one is a fallback and differs in a few pictures). It has 32 textures of 2912 bytes each: a 0x60
byte header, 48x48 pixels as C8 (one byte each, in blocks of 8x4), and a palette of 256 RGB5A3
colours.

| Number | |
|---|---|
| 0 | the "?" badge: what a new player has |
| 1..10 | owned from the start |
| 11..30 | won in Match That Badge |
| 31 | "COM" |

A badge is that number, in one byte:

- **Collection** - save data `0xac + n`, for n = 0..30: how many times badge n has been won
  (0 = not owned; 0..10 start at 1). The Badge Collection screen (`fn_8003E3CC`) shows the 30
  badges with these counts, and one of the memo unlocks counts them.
- **Current badge** - four bytes at `lbl_801BC960`, one per player, 0 after boot. Not saved.
- **Score records** - every record of the save file has a badge byte per player (`0x1f`, COM,
  in the default records). `fn_8006C510` reads it; the mini-game records have their own getters.
- **Match That Badge** - twelve tiles in the save data (`0x3984`..), each a badge number and a
  "turned over" bit.

A badge is drawn as texture *base + number*. The base depends on where the pack was registered:
the pack is loaded with "number the textures from this id in file order", so the ids stored in
the file do not matter.

| Scene | Base | Loaded by | Next ids in use |
|---|---|---|---|
| menus (song wheel, Hall of Records) | 0x200 | `fn_8004C91C` | 0x280: `hall_tex.nut` |
| a song | 0x5208 | `fn_8000B020` | 23000 |
| mini-games | scene's base + 0x20 | `fn_8002DC88` | the next multiple of 0x100 |

Where a badge is **chosen** - both pickers show one badge and step through a list with left and
right:

| | Object | List | Built from |
|---|---|---|---|
| after a song that made the top three | `CBadgeSelect` (`fn_8000A600`, 0x1e0 bytes) | bytes at 0x194, count at 0x190, room for 31 | a table of 0..30, keeping the owned ones |
| after a mini-game high score | `PbChance` (`fn_8002DA1C`, 0x20c bytes) | bytes at 0x1d4, count at 0x1d0, room for 32 | 0..10, then the owned ones of 11..30 |

So what a picker offers depends on the save file: position *k* of the list is not badge *k*.
The pickers start on the player's current badge by looking it up in the list.

Where a badge is **shown**: the pickers themselves, the in-game score panel
(`fn_80015578`, 0x5208 + number), and the record panel of the menus (`fn_80048B34`, 0x200 +
number, 0x21f for COM), which every record list feeds through `fn_800486A4`.

Nothing else looks at the number: records are stored and moved as bytes, and the save file's
checks leave them alone.

## More badges

Textures appended to the pack are badges 32, 33, ... `BADGE_EXTRA=n` in `SongInfo.res` tells the
mod how many there are (`gBadgeExtra`, read with the song list). They are plain extra choices:

- Both pickers offer them after the badges the player owns, in pack order. Because the lists are
  built from the collection and extended afterwards, it does not matter which badges a save file
  has unlocked.
- They are always available. Match That Badge, the Badge Collection screen and the memo that
  counts badges know nothing about them, and nothing in the save file had to change: a score
  record simply holds a number above 31.
- A record that names a badge the disc does not have (the disc was rebuilt with fewer) is shown
  with the "?" badge in the menus.

Limit: 96 extra badges. In the menus badge *n* is texture 0x200 + *n* and the next pack starts
at 0x280, so numbers up to 127 are free. (The engine holds 1024 textures at once; a song with
four players uses up to about 880 with a Donkey Konga 3 stage, so 96 more still fit.)

### What the patches do

| Game code | Change |
|---|---|
| three places that create `CBadgeSelect` | object 0x260 bytes instead of 0x1e0 |
| `fn_8000A600`, `fn_8000A818`, `fn_8000A930`, `fn_8000A9F8` | list at 0x1e0 (128 bytes) instead of 0x194; after the owned badges, `mod_BadgeListExtend` adds 32.. |
| four places that create `PbChance` | object 0x28c bytes instead of 0x20c |
| `fn_8002DA1C`, `fn_8002DDFC`, `fn_8002EC28`, `fn_8002FD58` | list at 0x20c instead of 0x1d4; extended the same way |
| `fn_8002DDFC`, the search for the current badge | `mod_PbBadgeCursor`: the game's loop stops after 31 places and rejects numbers above 30 |
| `fn_800486A4` | wrapped: unknown numbers become 0 |

With `BADGE_EXTRA` absent, the lists, cursors, records and draw calls are the game's own; the
tests run both pickers side by side with the retail code to check that.

## Tools

Extra badges are PNG files in the library:

```
library/_badges/badgelist.txt     one file name per line; the first is badge 32
library/_badges/jp_01.png ...
```

- `songtool.py badges DISC LIBRARY --prefix jp --base BASE_DISC` reads the pack of any Donkey
  Konga 2 or 3 disc and writes the badges that are new - not in the base disc's packs, not in
  the library - as PNG. From Donkey Konga 2 (Japan) that is eleven: the ten faces and Boo. Two
  pictures count as the same badge when their mean difference is under 10 of 255, which also
  catches the slightly different Donkey Kong.
- Your own: put a PNG into `library/_badges`. Any size and any PNG colour type; it is scaled to
  fit 48x48 (keeping its shape, on a transparent square) and reduced to 256 colours when the disc
  is built. New files are added to the end of `badgelist.txt` by themselves.
- `songtool.py build` writes every badge pack of the base disc with the library's badges after
  its 32 textures, and `BADGE_EXTRA` into `SongInfo.res`. `--no-badges` leaves the game's packs.
- `songtool.py badgesheet DISC out.png` draws a disc's badges in order.

Scores remember badges by number, so the order of `badgelist.txt` matters once a save file
exists: add at the end; removing a line renumbers the badges after it.

Everything in `badges.py` is plain Python (the PNG reader and writer included); no extra
packages are needed.

## Tests

- `badge_select` - `CBadgeSelect` in the retail and the modded build with random collections:
  same list, cursors, chosen badges and draw calls through 120 random steps; then with 1, 11 and
  96 extra badges: the list, the starting cursors, wrapping, the textures drawn, nothing written
  outside the list's 128 bytes.
- `pb_badges` - the mini-game results object through whole runs (fade in, choosing with scripted
  pad input, confirming, the record being written): identical to retail without extra badges,
  save data included; with them, the list, the starting cursor, the texture drawn under the
  cursor, and the chosen badge ending up in the record and as the player's badge.
- `badge_panel` - the record panel wrapper.
- `badge_files` - the tools: PNG reader against files written by the test with every row filter,
  scaling, colour reduction, the texture format against an independent decoder, the import from
  the Japanese disc, and the built packs read by the game's own pack reader.
- `built_discs` - a built disc's packs hold exactly the 32 + `BADGE_EXTRA` textures the mod will
  ask for.

Not covered by anything but reading the code: that the engine has room for the extra textures in
every scene, and how the pickers feel with a long list (they show one badge at a time and wrap
round at both ends).
