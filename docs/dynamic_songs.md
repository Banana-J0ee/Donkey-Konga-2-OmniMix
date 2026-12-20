# Dynamic song list

Goal: a Donkey Konga 2 build whose song list is as long as the song table on the disc,
so the US and EU track lists, Donkey Konga 3 tracks and custom tracks can live on one disc.

Status: implemented for `GY2E01` (USA). The patched executable passes the emulator test suite
described below, and builds of up to 175 songs, Donkey Konga 1 songs included, have been played on
Dolphin. In the 201-song build one of the Donkey Konga 2 (Japan) songs has been played and worked.
Nothing has been tried on real hardware.

## How it works

`Resource/SongInfo.res` is the song table: one block per song, regular songs first, then the
ending song, then the tutorial. At boot the mod counts the `SONGNAME` entries and sets
`gNumSongs` = entries − 2. Everything that used to assume 32 regular songs reads that value:

| Area | Retail | Mod |
|---|---|---|
| Song ids | 0–31 songs, 32 ending, 33 random/tutorial, 34–35 extras as literals | N, N+1, N+2, N+3 computed from `gNumSongs` |
| Song select order | 34-entry table in the executable | `gSongOrder`, built at boot: SongInfo order, then Random, then the command ("return") panel; `gWheelCount` entries |
| Return panels | one command panel | optionally one more after every k songs (`RETURN_EVERY=k` at the end of SongInfo.res) |
| Reopening a wheel | the menus keep every list's cursor in memory, but `fn_8004AF38` moves it off a return panel, to the first panel | with extra return panels, the song wheel and the shop wheel reopen on the return panel they were left by (`fn_8004AF38` wrapped in `songs.c`) |
| Shop order | 33 pointers into that table | `gShopOrder`, built at boot: every wheel entry except Random |
| Freestyle music menu | 36-entry array inside the object | array moved to the end of a larger allocation |
| Challenge course | 32-entry array inside the object, unrolled shuffle | array at the end of a larger allocation, loop shuffle |
| Song wheel | spacing and speed for 34 panels | exact spacing; angles stretched so neighbours keep the retail spacing, far panels park at the back and are not drawn; speed scaled |
| Scrolling | one panel per ~17 frames | same for the first steps, then 2x, 4x and 6x while the player keeps scrolling the same way (wheels longer than retail only) |
| Play-count ranking | 6 × 32 fixed table of every song | the 32 most played of N |
| Stream paths | 54 fixed strings | `stream/score/NN.dsp` built from the id (NN = song index + 1) |
| Stages | 12 folder names, `rand() % 6` themes | 20 names; the themes whose files are on the disc (`docs/stage_formats.md`) |
| Badges | 31 choices at most, lists inside two objects | up to 96 more, appended to both pickers (`docs/badges.md`) |
| Save data | one `0x3998`-byte block with tables for 32 songs | 8 such blocks ("pages") back to back; song s lives in page s / 32, slot s % 32 |

Limit: 254 regular songs (some save counters are single bytes).

### Save file

The memory-card code is generic in the number of data blocks, so the save simply asks for 15
instead of 2. The file is 31 card blocks (data, backup copy, header) and is named
`DONKEY KONGA 2 SONGMOD`, so it never collides with a retail save. Retail saves are not read.
Scores are stored by song index: reordering `songlist.txt` moves scores to other songs.

Non-song data (coins, unlocked items, options) lives in page 0 at its retail offsets.

### Drawing limits

Everything drawn in a frame is recorded in a fixed 1 MB buffer (`nuSysPacket`, half per frame)
with its bookkeeping growing down from the top; there is no overflow check until the frame is
sent. The retail wheel of 34 panels fits; a hundred panels do not, and the game dies in
`fn_8008242C` walking a corrupted packet list ("Invalid read ... PC = 0x800824a8"). The panel
draw functions (`fn_80041FC4`, shop: `fn_80049274`) therefore skip panels flagged as parked
(bit `0x100` of the panel flags, set by `mod_WheelPrepare`), so at most 33 panels are drawn.

## Source layout

- `mod/src/songs.c` — song count, order tables, stream paths, wheel helpers, ranking screen.
- `mod/src/stages.c` — stage list.
- `mod/src/scene_fp.c` — player for animated stages (`docs/stage_formats.md`). Files named
  `*_fp.c` are compiled with hardware floating point; the rest of the mod uses none.
- `mod/src/badges.c` — extra badges in the two badge pickers.
- `mod/src/save.c` — save paging: wrappers around the game's per-song accessors that swap
  the right page in, per-page initialisation and validation.
- `mod/src/mod_macros.inc` — `LOAD_SONGS` / `CMPW_SONGS` used by the patches.
- `mod/patches/*.patch` — instruction-level changes to the game, grouped by area. Format:
  `@ ADDRESS[+N]: original instruction` followed by the replacement lines; the original text
  is checked before patching. `@rename OLD NEW` renames a game function so the mod can
  define the original name.
- `docs/dynamic_songs_sites.tsv` — the candidate sites that were reviewed.

## Building

`tools/local/` is a second, fully open build path next to the usual Metrowerks one. It needs
`powerpc-eabi-as`/`ld` (devkitPPC or any GNU binutils for PowerPC) and clang.

```
python tools/local/build_mod.py --no-patches --mode shift -o build/GY2E01/orig/main.dol
    # relink check: must report MATCHES original (SHA-1 580437dd…5448)
python tools/local/build_mod.py
    # patched DOL -> build/GY2E01/mod/main.dol
```

- `--mode fixed` (default): every patched function is moved to a new `.modtext` section after
  the game's data and nothing else changes address.
- `--mode shift`: patches are applied in place and everything after them moves.

Both layouts boot and play in Dolphin.

## Song library and disc builder

`tools/songs/songtool.py` keeps songs as folders (`info.txt`, nine chart `.mid` files,
`audio.dsp`) and builds a disc from them:

```
python tools/songs/songtool.py import <extracted DK2 USA>    library --prefix us_ --base
python tools/songs/songtool.py import <extracted DK2 Europe> library --prefix eu_
python tools/songs/songtool.py import <extracted DK3>        library --prefix dk3_
python tools/songs/songtool.py build  <extracted DK2 USA> library out_disc \
       --dol build/GY2E01/mod/main.dol --iso out.iso
```

`library/songlist.txt` is the order of the songs in the game; edit it to reorder or drop songs.
To add a custom song, make a folder with the same files and add its name to the list.

- Songs whose title is already in the library are skipped on import (14 titles are shared
  between the US and EU discs).
- Songs that ship with only some charts (21 DK3 songs have only the normal-difficulty ones)
  get the missing charts derived from the ones they have.
- The builder also rewrites the "5 blocks" memory-card messages to "31 blocks".
- Stages in `library/_stages` (converted from Donkey Konga 3 on import) are copied to
  `files/HAIKEI/` and named in `Resource/Adlib*.res`; `--no-stages` leaves them out.
- Badges in `library/_badges` are appended to the badge texture packs, and `BADGE_EXTRA=n` is
  written to SongInfo.res; `--no-badges` leaves them out.
- `--return-every K` writes `RETURN_EVERY=K` into SongInfo.res: the song wheel and the shop get
  an extra return panel after every K songs. Default: 5 on discs with more than 32 songs, none
  otherwise; `--return-every 0` turns it off.

What the discs give once duplicates are removed (201 songs):

| Disc | ID | Regular songs | On the disc |
|---|---|---|---|
| DK2 USA | GY2E01 | 32 | 32 |
| DK2 Europe | GY2P01 | 33 | 19 |
| DK3 Japan | GY3J01 | 56 | 51 |
| DK1 USA | GKGE01 | 33 | 33 |
| DK1 Europe | GKGP01 | 31 | 14 |
| DK1 Japan | GKGJ01 | 32 | 26 |
| DK2 Japan | GY2J01 | 32 | 26 |

Donkey Konga 1 songs are converted on import; `docs/chart_formats.md` describes both formats, the
conversion and how duplicates are recognised.

Donkey Konga 2 (Japan) has the same chart and stream files as the other Donkey Konga 2 discs but no
`SongInfo.res`: the table is compiled into its executable. `tools/songs/dk2jp.py` finds it there by
its shape (the chart names; the song wheel's records of genre, song number, title, reading and
comment; nine stars per song; a price per song; an offset per song; nine note travel factors per
song) and hands it on as `SongInfo.res` entries, after which the import is the ordinary one, with one
change to the charts. Both games keep, per chart, how much longer than at the song's tempo a note
takes to cross the screen. The American game computes it from the note speed in the chart's header
(`fn_800241B8`: `100 / speed`); the Japanese game, whose charts have no speed, looks it up at the
same point (`0x8005EF50`: `table[song][chart]`, 1.6 / 1.4 / 1.2 for the easy / hard / expert charts
of a typical song). So the import writes `round(100 / factor)` into each chart's header as its note
speed (`docs/chart_formats.md`), which keeps every factor within 1%. Six of its 32 songs are recordings the library
already has (three classical pieces and the theme song from the American disc, two game themes from
Donkey Konga 1); they lose to the copies already in the list, so adding this disc does not move any
song that was there before.

## Tests

There is no way to run the game in the build environment, so the mod is checked with a small
PowerPC interpreter (`tools/local/ppcemu.py`) that executes functions straight from the linked
ELFs with the allocator, resource manager and a few leaf functions hooked.

- `tools/local/test_diff.py` — runs the same game function in the retail and the patched
  build with the stock 32 songs and compares results, memory writes and outgoing calls
  (menus, song wheel, shop, Challenge course, records, ranking screen, mode and screen
  factories). Then runs the patched build alone with 3, 40, 130 and 254 songs.
- `tools/local/test_mod.py` — song table initialisation, stream paths, save paging.
- `built_discs` in `test_diff.py` asks the patched code for every chart and stream of every
  song on a built disc and checks that the file exists.
- `stage_pick`, `stage_list`, `dk3_stages` — the stage list, and the converted Donkey Konga 3
  stages through the game's model, texture, settings and camera code (`docs/stage_formats.md`).
- `scene_player`, `song_position`, `scene_hooks`, `dk3_scenes` — the player for animated stages.
- `wheel_reopen` — where a reopened wheel starts: the retail rule on the stock list, the
  remembered return panel on lists that have them.
- `badge_select`, `pb_badges`, `badge_panel`, `badge_files` — the badge pickers against the retail
  code, the extra badges, and the badge tools (`docs/badges.md`).
- `dk1_charts` runs charts converted from Donkey Konga 1 through the game's own chart parser
  and compares the notes, rolls and audio times it reads with what the converter intended.
- `dk2jp_table` reads the song table out of the Japanese Donkey Konga 2 executable and checks it
  against the disc's files and against what the American disc says about the songs both have;
  `dk2jp_charts` checks that the imported charts are the disc's files with the note speed added,
  and runs some through the game's chart parser to compare the notes with the files and the travel
  factor the game arrives at with the Japanese table.

```
python tools/local/test_mod.py [-v] [name ...]     # runs both files; names filter the tests
```

## Known gaps

- Not covered by the emulator tests: the Freestyle per-frame update (`fn_80006580`) and four
  readers of the Challenge course list — both are one-line offset/constant changes.
- Drawing and timing are untested: more than a hundred panels on the wheel, the cost of
  building the wheel (it grows with the square of the song count), 31-block card writes.
- DK3 titles are Japanese. The US disc's font has the Japanese glyph pages, but DK3's font is
  slightly larger than DK2's, so a few characters may be missing.
- DK3 charts are assumed to use only note types DK2 understands.
- Donkey Konga 1 audio is 44.1 kHz where DK2 USA's own is 32 kHz. DK2 Japan ships 44.1 kHz streams
  for the same engine, so this should play, but it has not been heard yet.
- Donkey Konga 1 has no difficulty stars, prices or genres in a form that carries over; the import
  estimates stars from note density and sets a price from them.
- The animated Donkey Konga 3 stages have not been seen in the game yet (the unmoving ones have, on
  Dolphin). What is assumed about the engine, from reading it: a registered model can be drawn any
  number of times per frame with different current matrices; a mesh without a material buffer reads
  its vertex array pointer at every draw; a vertex array may live outside the model file.
- While a song is paused the props keep moving to a two-second bar.
- Extra badges cannot be won or collected: they are always on offer, and the Badge Collection
  screen lists only the game's thirty.
- The list is shown in `songlist.txt` order; the retail game's hand-made order is not kept.
- Only one DK2 Japan song has been played so far. The order of the nine travel factors in that disc's table
  is the game's chart number (traced in its code: 1E 1H 1X 2E 2H 2X 4 B C). The nine stars are taken
  to be in the same order, which fits the charts' note counts; the code reading them was not traced.
