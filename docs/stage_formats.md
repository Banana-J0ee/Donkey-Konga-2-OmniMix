# Stages

The 3D background behind a song is a "stage". This is what the stage files of Donkey Konga 2 and
Donkey Konga 3 look like, how a Donkey Konga 3 stage is turned into a Donkey Konga 2 one
(`tools/songs/dk3stage.py`, `tools/songs/dk3anim.py`), how the mod makes it move
(`mod/src/scene_fp.c`), and what the game needed changing for a longer stage list
(`mod/src/stages.c`). The patches are in `mod/patches/50_stages.patch`.

## Donkey Konga 2

`files/HAIKEI/<NAME>/` holds four files:

| File | Contents |
|---|---|
| `model_00.nud` | one model: every mesh of the scene |
| `model_00.nut` | its textures |
| `camera.gyc` | the camera path: frames of six big-endian floats, position x y z and rotation x y z in radians (7200 frames in the game's own stages; the number is taken from the file size) |
| `setting.txt` | text: `fog-color r g b`, `fog-distance near far`, `fog-function` (`fog-linear`, `fog-exp`, `fog-exp2`, `fog-rev-exp`, `fog-rev-exp2`; anything else, such as `fog-off`, is no fog), `v-angle` (horizontal view angle in degrees, 30 if missing), `anbient-color r g b`; ends at `#end` |

The game draws the model with one call per frame, leaving out meshes whose bounding sphere is
outside the view. The camera advances half a frame per video frame, interpolates between frames,
and starts again at the end of the file, so 7200 frames last four minutes. The view matrix is
`Rx(-rx) Ry(-ry) Rz(-rz) T(-position)`.

There are twelve stages, two per theme: `SEA SEA2 TOWN TOWN2 PARK PARK2 JUNGLE JUNGLE2 HONEY HONEY2
SNOW SNOW2`. For a song the game picks a theme at random (never the same twice running) and uses the
second stage of the pair in game modes 1 and 2. Freestyle has a stage menu; the second stage of each
pair is unlocked later. The menu text of stage *i* is the *i*-th `BGNAME` line of `Resource/Adlib.res`.

### NUD model (version 4.3)

Header, 0x20 bytes: `NUDC`, file size, u16 `0x0403`, u16 mesh count, 4 zero bytes (the mod: offset
of a scene description, see below), bounding sphere (x y z radius). Then one 0x80-byte record per mesh. All offsets are from the start of the file; the
game turns them into pointers when it loads the file.

| Offset | Field |
|---|---|
| 00 | bounding sphere (x y z radius), used for view culling: the centre goes through the current matrix and the view, the radius is used as it is |
| 10 | flags (top four bits: depth bias) |
| 14 | vertex type: `0x80000083` position + colour + UV; bit 0x40 = skinned; bit 0 clear = no colours |
| 19 | 1 if the mesh has a material display list buffer (not for materials with a texture scroll). With one, the game builds the material's GX commands once, vertex array pointers included; without, it sets them at every draw |
| 1a, 1b | number of UV sets, number of materials |
| 1c | UV table: per set {offset, u16 count, u8 4 (float), u8 2 (components)} |
| 20 | materials, 0x20 bytes each |
| 24 | skin data, 0 if none |
| 28 | material colours |
| 58, 5c | display list, its size |
| 60, 64 | positions (3 floats each), u16 count |
| 68, 6c | normals, u16 count (0 for nearly every stage mesh) |
| 70, 74 | colours (RGBA bytes), u16 count |
| 78, 7c | 0x140-byte buffer the game fills with the material's GX commands, u16 its size |

The display list is GX primitives (`0x98` triangle strip, `0x90` triangles, `0xA0` fan) with u16
indices per vertex: position, normal (if the mesh has normals), colour (if the vertex type has
them), one per UV set.

Material: 00 type (`0x80000083`; `0x80000181` is an environment-map layer and needs normals),
04 texture id, 08 texture flags, 10 extension mask, 14 extension blocks (bit 1: a 0x18-byte texture
scroll block; the loader rewrites its two speeds in place), 18 blend state.

### NUT texture pack

`NUTC`, u16 `0x8002`, u16 count, entries from 0x20. Entry: 00 total size, 04 palette size, 08 image
size, 0c u16 header size, 11 mip levels, 12 palette format, 13 image format (3 RGBA8, 4 CMPR, 5 C4,
6 C8), 14 u16 width, 16 u16 height, then chunks, of which `GIDX` holds the texture id the materials
use. The image follows the header, the palette follows the image. The game's stages number their
textures from 0.

## Donkey Konga 3

A stage is a scene put together at run time:

- `files/haikei/<season>.pac` - an archive: `pac`, header size at 8, then 0x40-byte entries {tag,
  offset, size, 0, name} ending with tag `end`. It holds `stage_base.nut` (all textures),
  `stage_base.nud` (backdrop and ground), the turntable models, the prop models, and `.gym`
  animations for the props.
- `files/Resource/stage_<season>.res` - the scene: `NODE_NUM`, and per node `MODEL`, `MODEL_OPTION`
  (`TURNTABLE`, `GYA_EXIST` = animated), `PNODE_ID` (parent), `POS` = position, rotation (radians),
  scale.

The seasons (spring, summer, autumn, winter) are a row of ten "turntables" 15 units apart at
z = -50, each a small revolving stage with a dividing wall, a different scene on either side and
props attached. The camera sits at the origin looking down -z with a 30 degree view; the row slides
past it, and the turntables turn round to show their other side when the players do well. The walls
stand edge to edge and fill the view. `battle.pac` and `challenge.pac` are stages of specific game
modes with their own logic.

The model and texture formats are the ones above, same version. More than that: of the 365
functions of the graphics library in the Donkey Konga 2 executable, 363 exist instruction for
instruction in Donkey Konga 3's (model loader, mesh drawing, material set-up and texture loader
among them), so a mesh means the same thing to both games.

## Conversion

`songtool.py import` (or `songtool.py stages`) on a Donkey Konga 3 disc writes eight stage folders
to `LIBRARY/_stages/`: each season as it starts, and with every turntable turned round.

| Folder | Freestyle menu name | Scene |
|---|---|---|
| `SPRING` / `SPRING2` | Picnic - Spring Meadow / Cherry Blossoms | topiary, strawberries and tulips / blossom trees, eggs and roses |
| `SUMMER` / `SUMMER2` | Vacation - Sunny Beach / Campfire Night | beach huts and marlins / tents, campfires and frogs |
| `AUTUMN` / `AUTUMN2` | Pumpkin Patch - Harvest / Halloween | pumpkin piles and windmills / jack-o'-lanterns |
| `WINTER` / `WINTER2` | Snowman - Snowy Day / Christmas Eve | snowmen / Christmas trees and presents |

There are two forms.

### Animated (the default)

`model_00.nud` is the backdrop (`stage_base`), which the game draws as it draws any stage, with a
**scene description** behind it; the model header's unused word at 0x0c holds its offset. The mod
plays it (next section). Offsets are from the start of the description.

```
00 'DKSC'   04 u16 version (1)   06 u16 flags (1: the turntables start turned round)
08 u16 models   0a u16 nodes   0c u16 props   0e u16 animation frames (120: one bar of music)
10 u32 model table   14 u32 node table   18 u32 prop table   1c u32 total size
model table: u32 offset of a complete NUDC model, u32 0
node, 0x60 bytes:  00 u16 model   02 s16 parent node (-1: none; parents come first)
                   04 u16 flags (1: turns)   08 nine floats "before"   2c twelve floats "after"
prop, 0x10 bytes:  00 u16 model   02 u16 joints   04 u16 moving meshes
                   08 u32 matrices (frames x joints x 12 floats)   0c u32 mesh table
prop mesh, 0x10:   00 u16 mesh number   02 u16 vertices
                   04 u32 influences: per vertex four joint numbers (u8), four weights (float)
```

Matrices are for row vectors (`v' = v . M`): three rows of three, then a translation row. A node's
matrix relative to its parent is `after`, or for a turning node `before . rotY(angle) . after` -
Donkey Konga 3 replaces the y rotation of every node with the `TURNTABLE` option by the turn angle,
so `before` is the node's scale and x rotation, `after` its z rotation and position. Besides the
ten turntables these are the props that stand in front of the row and turn with it (the pumpkins,
the boots).

A prop's vertices are skinned as `sum of weight * (vertex . matrix[joint])`. The matrices are not
converted from the `.gym` files; they are what Donkey Konga 3 computes. `dk3anim.py` loads the
disc's `sys/main.dol` (GY3J01) into the PowerPC interpreter of `tools/local`, calls the game's own
"set animation" and "update" functions for every frame of every prop, and reads the skin matrices
out of the object. That is why the conversion needs the executable and takes a minute or two.
Nothing of the executable is stored in the output, only the numbers it produced. (The output is not
bit for bit the same under every Python version - `sum()` rounds differently from 3.12 on - but
only in the last bits of a few floats.)

What the conversion does to the models: the skin bit of the vertex type is cleared (the stored
vertices are the rest pose; the mod supplies moved ones), the one lit mesh (the frogs' bodies) gets
a white colour instead of normals, moving meshes lose their material buffer (see the table above:
without it the game picks up a new vertex array every draw), and every bounding sphere is made to
hold the mesh in all 120 animation frames and at the largest scale any node gives the model. The
textures in use are renumbered from 0. Both stages of a pair are the same files but for the flag.

`camera.gyc` is Donkey Konga 3's own camera move (its `fn_800536CC`): at the row's height and
distance, from x = -59 to +59 in three minutes and back, easing at the ends; 10800 frames.
`setting.txt`: no fog, 30 degree view.

Sizes: models 0.6-1.1 MB, textures 0.6-2.1 MB (the game's own: 0.4-1.8 and 0.7-2.4); at most 32,000
triangles and 120 meshes in view (the game's own: up to 50,000 and 210); 600 to 9,500 vertices
skinned per frame.

### Static (`--static`)

Every placed model is baked into one model, as the game's own stages are, and nothing moves:

1. Every node's model is placed with its world matrix (parent chain; `translate * rotZ * rotY *
   rotX * scale`), with a half turn added to the turning nodes for the second stage of a pair.
   Meshes that come from the same source mesh share its display list, colours and UVs.
2. Skinned meshes stay in their rest pose.
3. Everything wholly behind the plane of the turntable walls is left out. The camera never sees it
   (checked by rendering the path with and without: no pixel differs), and it is about half the scene.
4. The camera stops at x = +-56, short of where it would see past the last wall.

This form needs only the longer stage list from the mod, and is the fallback if the animated form
gives trouble.

Not carried over in either form: the row of turntables sliding (the camera moves instead, which
looks the same), and Donkey Konga 3's battle and challenge stages, which have their own logic.

`tools/preview/stage_preview.py` draws any stage folder along its camera path, for looking at a
conversion without the game; `--bar` and `--turn` choose the moment of an animated one.

## The scene player

`mod/src/scene_fp.c`, hooked into the game's stage object (`CGameBg`):

| Game code | Hook |
|---|---|
| `fn_80018C9C`, after the stage model is registered | `mod_SceneLoad`: if the model carries a scene, register its models with the engine (ids `0x444B5300`+) and allocate two vertex buffers per moving mesh |
| `fn_8001972C`, the call that draws the stage model | `mod_SceneDraw`: draw it, then the scene |
| `fn_800189D8` (destructor), `fn_80019148` (Freestyle: another stage) | `mod_SceneUnload` |
| `fn_8002403C`, the chart player's clock | remember which chart player ticked this frame |
| `fn_80021D7C`, a player's gauge passes the clear line | set the "clear" flag |

Every frame `mod_SceneDraw`

1. finds the position in the bar. With a song playing it comes from the chart player: clock ->
   chart time -> tick through the tempo map -> bars of four quarter notes counted from the end of
   the lead-in (`mod_SongPosition`). Otherwise a bar is two seconds.
2. decides which way round the turntables should be: as the stage starts, flipped once the clear
   flag is set, and flipped again every 16 bars. They move towards that by 1/60 of a half turn per
   frame, so a turn takes a second, as in Donkey Konga 3.
3. skins the moving meshes for animation frame `position * 120` into one of two buffers (the
   graphics processor may still be reading the other), flushes it from the CPU cache and points
   the mesh at it.
4. computes every node's matrix and draws its model with it: push, load, the engine's
   draw-model-by-id call, pop. The engine multiplies by the view and culls each mesh by its sphere.

What differs from Donkey Konga 3: there the turntables answer to the clear line only (and to
mode-specific events); the 16-bar turn is added so that both sides are seen in every mode. All
props of a stage share one animation clock, as there.

A stage without a scene description, or with one the player does not accept (other version, more
than 192 nodes or 64 moving meshes, no memory for the buffers), is drawn as an ordinary stage.

## The longer stage list

`mod/src/stages.c` holds the list of stage folder names: the game's twelve, then `SPRING SPRING2
SUMMER SUMMER2 AUTUMN AUTUMN2 WINTER WINTER2`. The list is fixed; which of the extra themes are
used is decided when a stage is first needed, by checking that the four files of both stages of a
theme are on the disc. A disc without them behaves like the retail game.

| Game code | Retail | Mod |
|---|---|---|
| `fn_80018844` random stage | `rand() % 6` themes | `mod_PickStage`: the themes on the disc |
| `fn_80018AB0`, `fn_80019148` paths | 12-entry name table | `gStageNames` (20 entries) |
| `fn_800081D8` Freestyle stage menu | stages 0..11, list at 0x310 of the settings object (room for 14) | every stage on the disc, list at 0x27c (the space the music list used before it was moved) |

`songtool.py build` copies the complete themes from `LIBRARY/_stages` to `files/HAIKEI/` and adds
`BGNAME12`..`BGNAME19` to `Resource/Adlib*.res`.

## Tests

- `stage_pick` - retail against mod on a disc without extra stages: same random stages, same paths.
- `stage_list` - with all, some or incomplete extra stages on the disc: which themes are picked,
  the paths, the Freestyle menu.
- `dk3_stages` - each converted stage is put through the game's own code: the model loader's pointer
  fix-up for the backdrop and every model of the scene (every pointer inside the file, every
  display list index inside its array, bounding spheres contain their vertices, no moving mesh
  with a material buffer), the texture pack parser, the settings parser, and the camera playback
  (the view matrix the game builds from `camera.gyc`).
- `scene_player` - the player on a small made-up scene, thousands of frames: every node drawn with
  the matrix an independent reading of the file gives, skinned vertices, the two buffers and their
  flushes, the one-second turn on the clear flag and every 16 bars, the bar taken from a chart
  clock, unloading, files it must leave alone, running out of memory.
- `song_position` - bar and position in the bar against the tempo maps of real charts, including
  one with 146 tempo changes, to within a tick.
- `scene_hooks` - the clock and gauge functions behave as in the retail game, and the clear flag
  is set exactly when a gauge passes the line.
- `dk3_scenes` - each animated stage: its scene description is consistent, every mesh stays inside
  its culling sphere wherever it is placed and through its animation, and the mod's player run on
  it (with the game's model loader) draws what the file says.
- `built_discs` - the stages the mod offers on a built disc are complete and have menu names.

None of this draws anything: the pictures have only been checked with the preview renderer, and the
animated stages have not yet been watched in the game.
