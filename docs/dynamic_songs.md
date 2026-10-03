# Dynamic song list — findings and plan

Goal: a Donkey Konga 2 build whose song list is as long as the song files on the disc,
so the US, EU and JP track lists, Donkey Konga 3 tracks and custom tracks can live on one disc.

Status: toolchain proven by static checks, game changes not started. Nothing here has been
run in an emulator yet.

## What the four discs contain

| Disc | ID | SongInfo entries | Charts | Song streams | Notes |
|---|---|---|---|---|---|
| DK2 USA | GY2E01 | 34 (33 songs + tutorial) | 291 `.mid` | 34 | Base for this project |
| DK2 Europe | GY2P01 | 35 (34 + tutorial) | 300 | 35 | Per-language `SongInfo_xx.res`; 14 titles shared with USA, 20 not |
| DK2 Japan | GY2J01 | compiled into the DOL | 295 | 35 | No `Resource/` folder: metadata has to be pulled from its DOL or re-authored |
| DK3 Japan | GY3J01 | 58 (57 + tutorial) | 360 | 58 | Same `SongInfo.res` keys as DK2 |

Roughly 130 distinct songs once overlaps are removed. Song audio is about 5 MB per track,
so space on the disc is not a constraint.

## What is already data-driven (USA)

- `Resource/SongInfo.res` is plain text, one block per song:
  `SONGNAME, FILENAME, OFFSET, LENGTH, PRICE, 1E, 1H, 1X, 2E, 2H, 2X, 4, B, C, RUBY, COMMENT, GENRE`.
- `CResourceBundle` (`Resource.cc`) stores it as parallel key/value arrays.
  `fn_8006A700(bundle, key, n)` returns the value of the n-th occurrence of `key`, so
  "song n's FILENAME" is a lookup, not a table in the executable.
- The chart loader `fn_80024070` builds `Score/` + `FILENAME` + suffix + `.mid` from that lookup.
- Nothing about titles, genres, prices or difficulty stars is in the executable.

So the number of songs can be learned at boot by counting `SONGNAME` keys. What is hard-coded
is every place that assumes that number is 33.

## What is hard-coded

1. **Song id constants.** Ids 0–32 are songs (32 is the unlockable one, gated by a save flag),
   33 means "random", 34 and 35 are two extra menu entries, and SongInfo entry 33 is the tutorial.
   These appear as literal compares (`cmpwi rX, 0x20/0x21/0x22/0x23/0x24`) and as `% 33`
   in the random pick. `dynamic_songs_sites.tsv` lists 114 candidate sites in 44 functions;
   6 functions have been read and confirmed so far, the rest are "to review" and some will
   turn out to be unrelated uses of the same numbers.
2. **Fixed arrays inside objects.** Example: the Adlib (freestyle) song menu stores its list in a
   36-entry array inside the mode object (`fn_800081D8`). The other modes' select screens
   have not been read yet and very likely do the same.
3. **Stream paths.** `fn_8006E7F4` builds 54 fixed path strings (`stream/main/*` ×20, then
   `stream/score/01`–`34`) from a name table at `0x800EEE7C`. Song n plays stream id n + 20.
4. **Save data.** The memory-card block is `0x3998` bytes with fixed offsets. It holds
   per-song score tables for exactly 32 songs (`fn_8006B0E4`): six tables of 32 × 3 ranks,
   plus further 32-entry tables and per-song flag bytes. More songs cannot fit in this layout.

Item 4 is the real constraint. A longer list needs a new save layout, so a save from the
modded game and a save from the retail game will not be interchangeable.

## Build pipeline (done)

`tools/local/` adds a second, fully open build path next to the usual Metrowerks one:

- `build_mod.py` — applies `mod/patches/*.patch` to dtk's split asm, assembles with GNU `as`,
  adds `mod/src/*.s`, links with GNU `ld`, writes a DOL.
  With no patches the output is byte-identical to the retail `main.dol`
  (SHA-1 `580437dd…5448`), so the relink itself is verified.
- `--mode fixed` (default): every patched function is moved to a new `.modtext` section after
  the game's data and nothing else changes address. Lowest risk.
- `--mode shift`: patches are applied in place and everything after them moves. Cleaner, but
  relies on dtk having found every pointer in the data sections.
- `apply_patches.py` — the patch format: `@ ADDRESS: original instruction` followed by the
  replacement lines. The original text is checked before patching.
- `build_iso.py` — rebuilds a disc image from an extracted `sys/` + `files/` folder and
  regenerates the file table, so added song files need no other bookkeeping. Round-trips
  the retail disc (all files identical after re-extraction).
- `dis.py`, `string_xrefs.py`, `dol_diff.py` — reading aids.

`mod/tests/shift_test.patch` is a layout-only test (16 no-ops in the chart loader).

## Plan

1. **Boot test** the two layout test builds in Dolphin: title → pick a song → notes appear.
   This decides whether `shift` mode can be trusted or everything stays in `fixed` mode.
2. **Song count at boot**: count `SONGNAME` entries, store `gNumSongs`; replace the id
   constants (random = N, extras = N+1, N+2, tutorial = entry N).
3. **Stream paths on demand**: build `stream/score/NN.dsp` from the song id instead of the
   54-entry table.
4. **Select screens**: replace the embedded fixed arrays with allocations sized from N.
5. **Save data**: new layout with per-song tables sized from N and a larger card file.
6. **Disc builder**: a PC-side script that takes per-song folders (chart `.mid` files,
   `.dsp`, a small metadata file), writes `SongInfo.res`, numbers the streams and builds the ISO.
   Importers for the EU, JP and DK3 discs feed the same folders.

Steps 2–3 can be tested with the stock 33 songs (the game should behave exactly as before).
Step 4 is the first point where a 34th song can appear.
