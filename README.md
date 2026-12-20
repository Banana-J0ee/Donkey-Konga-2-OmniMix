# Donkey Konga 2 OmniMix

A mod of **Donkey Konga 2 (USA, GameCube, `GY2E01`)** whose song list is no longer fixed at 32 songs.
The game reads its song table from the disc at boot, so songs from the other Donkey Konga discs —
or your own — can be put on one disc. The stages (the 3D backgrounds) of Donkey Konga 3 come along too,
and so can more badges (the player icons): the Japanese ones, or your own pictures.

With all seven discs as sources the result is **201 different songs, 20 stages and 41 badges** on one ISO:

| Disc | Game ID | What it adds |
|---|---|---|
| Donkey Konga 2 (USA) — the base | GY2E01 | 32 songs, 12 stages, 30 badges |
| Donkey Konga 2 (Europe) | GY2P01 | 19 songs |
| Donkey Konga 3 (Japan) | GY3J01 | 51 songs, 8 stages |
| Donkey Konga (USA) | GKGE01 | 33 songs |
| Donkey Konga (Europe) | GKGP01 | 14 songs |
| Donkey Konga (Japan) | GKGJ01 | 26 songs |
| Donkey Konga 2 (Japan) | GY2J01 | 26 songs, 11 badges |

Songs that are the same recording on several discs are included once.

![A Donkey Konga 1 song being played on a Donkey Konga 3 stage](docs/images/gameplay_dk3_stage.jpg)

*Mute City Theme, a Donkey Konga 1 song, on the pumpkin patch stage from Donkey Konga 3 (Dolphin).*

![The song wheel with return panels and a Japanese badge in the records](docs/images/song_wheel.jpg)

*The song wheel of a 175-song build: return panels between the songs, and one of the Japanese
badges beside a score.*

**This repository contains no game data**: no ISO, no executable, no charts, no audio. You need your own
discs. What is here is the mod's source, a small patch file for the game's executable, and the tools that
build a disc from files you extract yourself.

## What the mod changes

- The number of songs comes from `Resource/SongInfo.res` (up to 254).
- The song wheel, shop, Freestyle music menu, Challenge course, records and play-count ranking all
  work with any number of songs.
- Long song wheels scroll faster the longer you keep scrolling, and can have a "return" panel after
  every few songs so you never have to scroll to the end to leave.
- With return panels along the wheel, leaving the song wheel (or the shop) by one of them and
  coming back puts you on that same panel, not at the start of the list. This is kept in memory,
  like the game's own menu cursors, not in the save file.
- The stage list is longer: the four seasons of Donkey Konga 3, each from both sides of its
  revolving stages, join the random pick and the Freestyle stage menu when they are on the disc.
- Those stages move as they do in Donkey Konga 3: the props dance once per bar of the song, and the
  revolving stages turn round when a player's gauge passes the clear line and every 16 bars.
- The badge list is longer: badges added to the disc can be picked, after the ones you own, when a
  score makes the top three of a song or a mini-game. The game's own thirty are still collected in
  Match That Badge; the added ones are simply there.
- The save file is separate from the retail game's (`DONKEY KONGA 2 SONGMOD`, 31 blocks). Retail
  saves are not read or touched.
- A disc with the stock 32 songs and no return panels behaves like the retail game.

## Status

The game logic is tested by running the patched and the retail executable side by side in a PowerPC
interpreter (`tools/local/test_mod.py`). On Dolphin, the 175-song build has been played, Donkey
Konga 1 songs included (the screenshots above). Not yet confirmed on real hardware.

Of the songs of Donkey Konga 2 (Japan), which bring the list to 201, the first has been played in
the 201-song build and worked; the other 25 have not been tried one by one. Their
streams are that disc's own files and so are their charts, but for one byte: that disc keeps its song
table and each chart's note speed in its executable, and the import reads both from there and writes
the speed into the chart, where the American game looks for it. The interpreter tests run those
charts through the game's chart reader.

The Donkey Konga 3 stages have been played on Dolphin, first in their unmoving form and then as
scenes that the mod places piece by piece. How closely their movement (props, turning stages)
follows Donkey Konga 3 has only been checked off-console, where what the mod hands to the game's
drawing code is compared with the scene files and drawn with the preview renderer
(`tools/preview/`). `songtool.py stages ... --static` makes the unmoving stages again.

The extra badges have been picked and shown on Dolphin; beyond that they are tested in the
interpreter, where both badge pickers are compared step by step with the retail code. Reopening
the song wheel on the return panel it was left by has only run in the interpreter so far.

Known gaps are listed at the end of `docs/dynamic_songs.md`.

## How to make the ISO

You need:

- **Python 3.8+**
- **[decomp-toolkit](https://github.com/encounter/decomp-toolkit/releases)** (`dtk`), to unpack disc images
  (ISO, RVZ, GCM, WIA, NKit are all fine)
- your own disc images

All commands are run from the repository folder. On Windows use `python` and `dtk.exe`; on Linux/macOS
`python3` and `./dtk`.

### 1. Unpack the discs

```
dtk disc extract "Donkey Konga 2 (USA).rvz"   discs/dk2us
dtk disc extract "Donkey Konga 2 (Europe).rvz" discs/dk2eu
dtk disc extract "Donkey Konga 3 (Japan).rvz"  discs/dk3jp
dtk disc extract "Donkey Konga (USA).rvz"      discs/dk1us
dtk disc extract "Donkey Konga (Europe).rvz"   discs/dk1eu
dtk disc extract "Donkey Konga (Japan).rvz"    discs/dk1jp
dtk disc extract "Donkey Konga 2 (Japan).rvz"  discs/dk2jp
```

Only Donkey Konga 2 (USA) is required. Leave out any disc you do not have.

### 2. Patch the executable

```
python tools/local/dolpatch.py apply discs/dk2us/sys/main.dol patches/GY2E01_songmod.dkpatch songmod_main.dol
```

The patch checks that your `main.dol` is the retail USA one (SHA-1 `580437dd830b672cc6fd71646af80e766afd5448`)
and that the result is right.

### 3. Collect the songs into a library

```
python tools/songs/songtool.py import discs/dk2us library --prefix us_ --base
python tools/songs/songtool.py import discs/dk2eu library --prefix eu_
python tools/songs/songtool.py import discs/dk3jp library --prefix dk3_
python tools/songs/songtool.py import discs/dk1us library --prefix dk1us_
python tools/songs/songtool.py import discs/dk1eu library --prefix dk1eu_
python tools/songs/songtool.py import discs/dk1jp library --prefix dk1jp_
python tools/songs/songtool.py import discs/dk2jp library --prefix jp_
```

The first line (with `--base`) is required; it also stores the ending song and the tutorial, which
every build needs. Keep the prefixes as shown: they decide which copy of a duplicated song is kept.

Each song becomes a folder in `library/`, and `library/songlist.txt` lists what goes on the disc, in
game order. After every import the list is checked for duplicates.

The Japanese Donkey Konga 2 has no song table file: its titles, difficulty stars, prices and note
speeds are compiled into its executable, and the import reads them from `discs/dk2jp/sys/main.dol`.

Importing Donkey Konga 3 also converts its stages into `library/_stages/`. This runs the animation
code of Donkey Konga 3's own executable (`discs/dk3jp/sys/main.dol`) in an interpreter to read the
props' animations, which takes a minute or two. To convert only the stages, for a library made before
stages were supported or before they were animated:

```
python tools/songs/songtool.py stages discs/dk3jp library            # animated
python tools/songs/songtool.py stages discs/dk3jp library --static   # unmoving, one model per stage
```

Badges are collected the same way, as PNG files in `library/_badges/`:

```
python tools/songs/songtool.py badges discs/dk2jp library --prefix jp --base discs/dk2us
```

Only badges the base game does not have are copied (from Donkey Konga 2 Japan: ten faces and Boo).
Your own go into the same folder: any PNG, it is scaled to 48x48 when the disc is built.

### 4. Build the disc

```
python tools/songs/songtool.py build discs/dk2us library build/omnimix --dol songmod_main.dol --iso OmniMix.iso
```

`OmniMix.iso` is the result. It has the same game ID as the retail game, so in Dolphin it shares the
game's settings but uses its own save file.

## Choosing what goes on the disc

- **Order / leaving songs out:** edit `library/songlist.txt` (one folder name per line; `#` starts a
  comment), or pass another list with `--songlist FILE`. Scores are saved by position in the list, so
  reordering an existing list moves scores to other songs.
- **Return panels:** `--return-every 5` puts a return panel after every 5 songs on the song wheel and
  in the shop. `--return-every 0` turns them off. Without the option, discs with more than 32 songs
  get one every 5 songs.
- **Stages:** the stages in `library/_stages` go on the disc; `--no-stages` leaves them out, and
  the game then uses its own twelve. `python tools/preview/stage_preview.py library/_stages/SPRING
  spring.png` draws a stage without the game (needs numpy, Pillow and a C compiler); `--bar` and
  `--turn` show an animated stage at other moments.
- **Badges:** the PNG files in `library/_badges` become badges 32, 33, ... in the order of
  `library/_badges/badgelist.txt` (new files are added to its end by themselves; at most 96).
  Scores remember badges by number, so add at the end rather than reorder. `--no-badges` leaves
  them out. `python tools/songs/songtool.py badgesheet build/omnimix badges.png` draws what a
  built disc offers.
- **Duplicates:** `python tools/songs/songtool.py dedupe library` compares the audio of every song and
  keeps one of each recording. Dropped songs stay in the library and appear in `songlist.txt` as
  `#duplicate name ...` lines. To keep a song the check would drop, write `# keep` after its name.
- **Your own songs:** make a folder like the others — `info.txt`, nine charts
  (`1e 1h 1x 2e 2h 2x 4 b c` `.mid`), `audio.dsp` — and add its name to `songlist.txt`. Charts that are
  missing are derived from the ones present. `python tools/songs/songtool.py list library` shows what
  the library holds.

## Building the patch from source

Only needed if you change the mod itself. Requires `dtk`, GNU binutils for PowerPC and clang:

```
python tools/download_tool.py binutils build/binutils --tag 2.42-2      # or any powerpc-eabi binutils in build/binutils
mkdir -p build/tools && cp /path/to/dtk build/tools/dtk                    # the link step calls dtk for the final DOL
dtk dol split config/GY2E01/config.yml build/GY2E01                      # needs your main.dol in orig/GY2E01/sys/

python tools/local/build_mod.py --no-patches --mode shift -o build/GY2E01/orig/main.dol
                                                     # relink check: must report MATCHES original
python tools/local/build_mod.py                      # patched DOL -> build/GY2E01/mod/main.dol
python tools/local/dolpatch.py make orig/GY2E01/sys/main.dol build/GY2E01/mod/main.dol patches/GY2E01_songmod.dkpatch
```

The mod is C (`mod/src/`) plus instruction-level patches to the game (`mod/patches/`), linked with GNU
`ld` into a copy of the game's executable; no Metrowerks compiler is needed. The patch file stores the
result as pieces copied from the original plus the mod's own bytes.

Tests (need the build above, and a library/disc in the places the tests name):

```
python tools/local/test_mod.py [-v] [name ...]
```

## Documentation

- `docs/dynamic_songs.md` — how the mod works, the save layout, the limits found along the way.
- `docs/chart_formats.md` — the chart and audio formats of Donkey Konga 1 and 2, and how one is
  converted to the other.
- `docs/stage_formats.md` — the stage, model and texture formats, how a Donkey Konga 3 stage becomes
  a Donkey Konga 2 one, the scene player that animates it, and the stage list.
- `docs/badges.md` — how the game handles badges, the longer badge list, and the badge tools.
- `docs/GY2E01_notes.md` — notes on the game's executable.

## Credits

Built on [dtk-template](https://github.com/encounter/dtk-template) and
[decomp-toolkit](https://github.com/encounter/decomp-toolkit) by encounter. The Donkey Konga custom-song
community (Konga Beat and related tools) documented the texture and song basics this started from.

Donkey Konga is © Nintendo / Namco. This project is not affiliated with either.
