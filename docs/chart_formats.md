# Chart and audio formats

What was worked out about the song data of Donkey Konga 1 and 2, and how `tools/songs/dk1.py`
converts one to the other. Function names are the `fn_ADDRESS` labels of the respective executables.

## Donkey Konga 2 / 3: MIDI charts

`Score/<FILENAME>_<chart>.mid`, chart = `1e 1h 1x` (one player: easy, hard, expert), `2e 2h 2x`
(two players), `4` (four players), `b` (battle), `c` (challenge). Standard MIDI, format 1, 480
ticks per quarter note. Track 0 is the conductor track; tracks 1–4 are players.

**Notes** (read by `fn_8001FA84`): channel 10 (`0x99`), note-off written as note-on with velocity 0.

| Pitch | Meaning |
|---|---|
| 63 | left drum ("Pa", yellow) |
| 64 | right drum ("Po", red) |
| 63 + 64 at the same tick | both drums (pink) |
| 39 | clap |
| 49, 45, 50, 47, 52 | battle items: POW, slot left / centre / right, final roll |

A note held for a 16th (120 ticks) or longer is a roll.

**Tracks:** two-player charts carry the one-player chart of the same difficulty in track 4; battle
charts carry the hard one-player chart there; challenge charts carry it in track 3.

**Header block** (conductor track, a system-exclusive event; read by `fn_80026460`, used in
`fn_800241B8`):

```
F0 0A 7D 'D' 'K' 05  hi lo  mode  difficulty  speed  F7
```

- `hi * 128 + lo`: the audio position, in milliseconds, that the **end of the first bar** of the chart
  lines up with. The first bar is a count-in; its length comes from the first time signature.
  So `audio time = chart time − length of first bar + this value`. Chart time 0 is *not* the start
  of the audio in the original charts.
- `mode`: 0 one player, 1 two players, 2 four players, 3 battle. `difficulty`: 0, 1, 2.
- The byte after `'K'` is the header's version, and says how many of the fields follow: 3 or more
  has `mode`, 4 or more `difficulty`, 5 `speed`. The American, European and Donkey Konga 3 charts are
  version 5; the Japanese Donkey Konga 2 charts are version 4 (`F0 09 7D 'D' 'K' 04 hi lo mode
  difficulty F7`) and so have no speed. The Japanese game has a table in its executable instead (of
  `100 / speed`, the number the game works with); the American one would play such a chart at 100,
  faster than it was made for. On import they are made version 5, with the speed that table gives
  (`tools/songs/dk2jp.py`).
- `speed`: note speed in percent, 0 meaning 100. Notes scroll at tempo × speed; the original charts
  pick the speed so that product stays around 105–170 "beats per minute" whatever the tempo.

The game starts the audio and its chart clock together. No original chart has a note in the first
1.6 seconds of audio.

Time signatures (`FF 58`) set the bar lines and are used freely in the original charts for pick-up
bars (`1/4`, `5/16`, `7/32`, …). The denominator must be a quarter note or shorter.

## Donkey Konga 1: binary sheets

`Game/Sheet/Solo/<name>_{e,n,h}.bin`, `Duet/<name>2_{e,n,h}{1,2}.bin`, `Quartet/<name>4_e{1..4}.bin`,
`Battle/<name>2_b{1,2}.bin` — one file per player.

```
4 bytes    20 03 07 30
records of 52 bytes, one per measure:
    u16    A   when the measure is put on screen, in audio blocks (448 samples at 44.1 kHz)
    u8     1
    u8     F   length of the measure in video frames
    48     one byte per slot (48th of the measure): note type
FF FF FF FE
```

Notes appear one measure length to the right of the target and reach it `F` frames later
(`fn_8001F068`: frames to go = `(288 + (576 + 12·slot)·F) / 576`), so a note is **hit** at
`A + F·(1 + slot/48)`, with `F` converted to blocks by the game's factor of 0.6082478 frames per
block. A measure whose successor starts before it has run its full length is a short bar.

Note types, with the names from the game's own debug table (`fn_80020758`):

| Value | Name | Meaning |
|---|---|---|
| 1, 2, 3 | Pa, Pax, Pan | left drum |
| 4, 5, 6 | Po, Pox, Pon | right drum |
| 13, 14, 15 | Cha, Chax, Chan | clap |
| 16 | Both | both drums |
| 18, 19, 22, 23 | BeatPa, BeatPo, BeatCha, BeatBoth | rolls: a run of the same value |
| 25, 26, 27, 28 | Pow, SlotL, SlotC, SlotR | battle items |
| 29 | BeatLast | battle: final roll |
| 7–12, 20, 21 | Ta…, BeatTa, BeatTo | "old type", ignored by the game |

Which drum is which was read from the game's auto-play table (`fn_800212DC`) and confirmed against
Donkey Konga 2 with a song both games share.

The **song table** is in the executable: 24-byte entries of title, stream number, and the solo, duet,
quartet and battle sheet names; the stream number indexes a table of `main/...` and `score/...` names.

## Converting 1 to 2

- One measure becomes one 4/4 bar (two bars if that would be slower than 80 beats per minute), with
  the tempo taken from the measure's length. Runs of measures whose times fit one tempo to within a
  block share one tempo event. Short and long measures become bars with other time signatures.
- The time before the first measure becomes count-in bars, and the header value is set to the end of
  the first bar, so chart time equals audio time.
- The speed value is set from the tempo as the original charts do.

Check: La Bamba is on Donkey Konga (Japan) and Donkey Konga 2 (USA) with the same recording. The
converted chart has the same 285 notes as the Donkey Konga 2 chart, each within about 10 ms
(mean −5 ms, standard deviation 10 ms). `test_dk1_charts` runs converted charts through the game's
own parser and compares what it reads with what was intended.

## Audio streams

Both games use the same container: `Cstr`, a 0x20-byte header, one standard 0x60-byte DSP-ADPCM
header per channel, then the channels interleaved in 0x800-byte blocks.

| | Sample rate | Notes |
|---|---|---|
| Donkey Konga 1, Donkey Konga 2 (Japan) | 44100 Hz | DK1 files carry 16 unused blocks at the end and count them in the nibble total |
| Donkey Konga 2 (USA, Europe), Donkey Konga 3 | 32000 Hz | |

Donkey Konga 1 streams are copied with their headers rewritten in the Donkey Konga 2 form (standard
nibble count, no trailing blocks); the audio data is untouched.

## Telling duplicates apart

The first byte of every ADPCM frame holds the frame's scale, a logarithmic loudness. Averaged over
quarter seconds this gives a loudness curve of the song without decoding it, independent of the
sample rate. Two songs are treated as the same recording when their curves correlate above 0.90
(allowing a few seconds' shift). Across all seven discs, re-releases of a recording score 0.99 or
more, one re-cut of the same piece scores 0.91, and unrelated songs never exceed 0.88.
