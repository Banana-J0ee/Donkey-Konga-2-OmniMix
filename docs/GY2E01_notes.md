# Donkey Konga 2 (USA, GY2E01) — initial analysis notes

Generated from the first `dtk dol split` pass. Addresses are provisional landmarks, not confirmed
translation-unit boundaries. Full string cross-references can be written to `GY2E01_string_xrefs.tsv`
with `python tools/local/string_xrefs.py > docs/GY2E01_string_xrefs.tsv` (not kept in the repository).

## Executable

- `sys/main.dol` — SHA-1 `580437dd830b672cc6fd71646af80e766afd5448`, entry `0x80003154`
- No REL modules, no `.map` on disc. All code is in the DOL.
- 3,281 functions found; 307 auto-named from dtk's SDK/runtime signatures.
- `extab`/`extabindex` are present and source names are `.cpp`/`.cc`, so the game code is C++.
- Dolphin SDK libs are dated Apr 2004 (AI, AR, ARQ, AX, CARD, DSP, DVD, EXI, PAD, SI, VI)
  and Nov 2004 (OS, GX), version tag `0x2301`.
- Game code uses the `stwu` → `mflr` prologue order, i.e. CodeWarrior for GameCube 2.x.
  `configure.py` is set to `GC/2.6` as a starting guess; 2.7 is the other candidate.

## Code layout (.text)

| Range | Functions | Contents |
|---|---|---|
| `0x80005800`–`0x8005ADC8` | ~1,450 | Game modes and mini-games (see below) |
| `0x8005ADC8`–`0x80076000` | ~270 | `main`, memory card (`CMemCard`), `ModeManager` (`ModeMan.cc`), `ResetManager`, `CResourceBundle` (`Resource.cc`), save data, `SceneManager`, title screen |
| `0x80076000`–`0x80093000` | ~350 | Namco "NU" graphics library (model/texture/packet code: `nuSysPacketCreateBuffer`, "Model Version" checks) |
| `0x80093000`–`0x8009DB60` | ~110 | Namco "NU Sound" library (bank/stream/bus code, reads `nus_config_gc.txt`) |
| `0x8009DB60`–`0x800C9BBC` | ~800 | Dolphin SDK (OS, EXI, SI, DVD, VI, PAD, AI, AR, AX, DSP, CARD, GX) |
| `0x800C9BBC`–`0x800CF260` | ~140 | MetroTRK debugger stub |
| `0x800CF260`–`0x800DC9E8` | ~130 | CodeWarrior runtime and MSL C library |

### Game-mode landmarks

The game modes appear to be linked in alphabetical order. Each has an init function that
references its own source filename (assert string) followed by loaders for its texture file.

| Address | String | Likely unit |
|---|---|---|
| `0x800059F4` | `Adlib.cpp` | Ad-lib mode (probably Freestyle Zone) |
| `0x8000B298` | `Battle.cpp` | Battle mode |
| `0x8000F688` | `Challenge.cpp` | Challenge mode |
| `0x80012854` | `Concert.cpp` | Concert mode |
| `0x800186F8` | `Game/Effect.nut` | Hit effects |
| `0x80019BB0` | `Game/Game.nut` | Core gameplay HUD |
| `0x8001CDE0` | `Live.cpp` | "Live" mode (probably Street Performance) |
| `0x80021A8C` | `Game/Phono.nut` | |
| `0x800227E8` | `Game/Register.nut` | |
| `0x80024070` | `Score/` + `.mid` | **Chart loader** — builds the note-chart path |
| `0x80028E34` | `Tutorial.cpp` | Tutorial |
| `0x8002989C` | `Game/Wallet.nut` | Coin wallet |
| `0x8002A87C` | `Memo.cpp` | |
| `0x8002B574`–`0x8003A094` | `MiniGame/*.nut` | Mini-games (`Nr*`, `Rk*`, `PcFrame`) |
| `0x800563E8` | `StoryDemo/StoryDemo.nut` | Story demo |
| `0x80058E74` | `sjis2424.nut` | Font |

## Disc assets

| Type | Count | Signature | Notes |
|---|---|---|---|
| `Score/*.mid` | 291 | `MThd` | Standard MIDI, format 1, 480 PPQ. Suffixes (inferred from names): `_1e/_1h/_1x` (1P easy/hard/expert), `_2e/_2h/_2x` (2P), `_4` (4P), `_b` (battle), `_c` (challenge) |
| `stream/score/NN.dsp` | 34 | `Cstr` | Song audio, numbered to match `Score/NN…` |
| `stream/main/*.dsp` | 20 | `Cstr` | Menu/BGM streams |
| `*.nut` | 73 | `NUTC` | NU texture containers (the format the community texture editor reads/writes). `_us/` holds localized copies |
| `*.nud` | 12 | `NUDC` | NU models (backgrounds in `HAIKEI/`) |
| `*.gyc` | 12 | — | Camera data per background |
| `se/*.chd` + `*.cbd` | 39 each | `CHD` / raw | Sound bank header + sample data pairs |
| `Resource/*.res` | 39 | text | `CResourceBundle` key/value text, with `_us` variants |

## Suggested first targets

1. Match one small game-code function to settle the compiler version (2.6 vs 2.7) and base flags.
2. Split out the SDK: the signature-named functions give clean boundaries, and existing matching
   SDK sources from other dtk projects with the same build dates can usually be dropped in.
3. Split `Resource.cc` / `ModeMan.cc` — small, self-contained, with assert strings to anchor them.
4. The chart loader at `0x80024070` is the entry point for understanding how songs are indexed
   and loaded.
