# Donkey Konga 2 decompilation

A work-in-progress decompilation of Donkey Konga 2 (GameCube), built on
[dtk-template](https://github.com/encounter/dtk-template).

Supported version: `GY2E01` (USA, Rev 0).

This repository contains no game assets or code from the original disc. You need your own copy.

## Building

1. Install Python 3 and [ninja](https://github.com/ninja-build/ninja/releases)
   (see `docs/dependencies.md`).
2. Put your disc image (ISO, RVZ, GCM, …) in `orig/GY2E01/`.
3. Run:

   ```
   python configure.py
   ninja
   ```

The first run downloads the toolchain, splits the DOL, relinks it and checks the result against
`config/GY2E01/build.sha1`.

## Song-list mod

`docs/dynamic_songs.md` describes the work towards a song list that is not fixed at 33.
After the first `ninja` run (which fetches the tools and splits the DOL):

```
python tools/local/build_mod.py                      # patched DOL -> build/GY2E01/mod/main.dol
python tools/local/build_mod.py --no-patches --mode shift   # must report MATCHES original
python tools/local/build_iso.py <extracted disc> out.iso --dol build/GY2E01/mod/main.dol
```

This path uses GNU binutils only; the Metrowerks toolchain is not needed for it.

## Where to start

See `docs/GY2E01_notes.md` for the initial analysis (code layout, landmarks, asset formats) and
`docs/getting_started.md` for the general dtk workflow.
