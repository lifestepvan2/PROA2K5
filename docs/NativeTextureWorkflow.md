# Native texture workspace

The native authoring workspace is `texture_workspace_ISO`, not the original
PCSX2 workspace. Logos, uniforms and remaining archive textures share one
encoder and original-coordinate resource composer before archive repacking.

## Export and edit

Export logos and uniforms first, then all remaining textures:

```powershell
python scripts\remaining_texture_workspace.py export --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso"
```

`--scope arenas` limits initial export to arenas; omit it for the complete
inventory. A complete workspace cannot subsequently be narrowed to arenas.
The source ISO and catalogue identity are verified. Export defaults to pristine
native textures and does not require emulator dumps. Historical artwork import
is opt-in through `--legacy-workspace`.

Navigation:

- `arenas/slot_NNN_Team/`: home-team props, sponsors/signage, court and
  stands/crowd. Ownership uses `court_sources.csv`, **not** arena asset numbers.
  Night variants share their home-team folder; special arenas stay separate.
- `players/pid_NNNN/`: model-local home/away/alternate textures.
- `players/portraits/`: native player-card and lineup portrait sources.
- `interface/`, `interface/fonts/`, `broadcast/`, `cinematics/`, `objects/`.
- `jumbotron_movies/unresolved/hash_XXXXXXXX/`: flattened movie-frame textures
  grouped by native archive hash. Frame indices remain in the PNG filenames.
  Empty `jumbotron_movies/slot_NNN/` folders (slots 000-029) are available for
  manual team sorting after ownership is confirmed.
- `unresolved/`: verified physical textures whose archive filenames remain
  unknown. Hash labels describe missing names, not an unsupported codec.

Asset and scene subfolders preserve disc context. Filenames retain
`label__RES__ID.png`; the stable native ID binds artwork to its original
descriptor. Rename or move masters without changing IDs. Re-export preserves
existing native artwork and renamed paths.

Only base masters are exposed. Native mip levels are regenerated at encoding;
physical aliases reuse one master, while separate palettes remain separately
editable. Shared-index crowd variants are quantized jointly.
Font masters edit atlas artwork only: glyph metrics and layout are preserved.

### Created-player hair

The shared created-player hair sources are exported under `unresolved\hair\`
(including its subfolders), and can be moved anywhere in the workspace, such
as `hair\`. Re-export the remaining workspace to add all 112 sources; the
exporter reads the fingerprinted package separately because the ordinary
catalogue stops at its padding. Existing masters and their IDs are retained.
Keep each filename's `__ID` when moving or renaming it. Changes are shared by
every created player selecting that source and are compiled by the normal build.

The game selects `hairCCSS` with hair-colour byte `CC` and hairstyle selector
minus one `SS`, then uses it in runtime texture composition. For example,
colour 3 and hairstyle 5 select `hair0304`. Four additional `hairCC04b` sources
also exist; their selection is not yet established. Hair materials bind the
generated `hair` texture, so appearance and UVs must still be checked in game.
The UI labels are known for slots 0 Black, 1 Brown and 2 Blond; slot 3's label
and usage have not been established.

Recolour all 28 masters for colour 1, 2 or 3 in one go:

```powershell
python scripts\haircolour.py --idx 3 --target "#76503A" --dry-run
python scripts\haircolour.py --idx 3 --target "#76503A"
```

The target RGB sets the colour of the slot's median visible brightness.
GIMP-style colourisation retains source brightness variations and transparency;
`--strength 0.5` blends halfway with the original and `--strength 0` restores
the originals. It is an approximation, not an exact implementation of GIMP.
Black slot 0 is not modified. The command
also recolours the matching `b` source, although its runtime role is unknown.
Each source stays at its original native dimensions and within its original
256-colour budget. With the default 256-colour encoding, alpha and RGB are
preserved through native encoding; an explicit smaller palette may reduce
colour fidelity or be rejected if it cannot represent all alpha levels.

On first use the command creates `texture_workspace_ISO\_hair_originals` from
the verified pristine ISO. Override its location with `--iso-source` if needed.
Later runs always use those originals, so recolouring does not compound. The
originals are validated on every run; do not edit or remove individual files.
If the store is damaged, move it aside and rerun with the pristine ISO.
The originals and recolour state are excluded from texture compilation.
`--dry-run` validates without writing. Recolouring overwrites the selected
masters; separately edited masters block the command unless `--force` is given.
Back up manual artwork before forcing. After reviewing the PNGs, run the
normal ISO build.

For in-game verification, review a single batch:

1. Make separate, reversible diagnostic builds: one marking `hairCC04`, one
   marking `hairCC04b`, plus an unchanged control. Keep the same created
   player, hairstyle 5 and camera settings; test colour bytes 0, 1, 2 and 3.
   Include styles 1, 10 and 22 with matching non-`b` source names to check
   whether the behaviour generalises. Compare close and distant views.
2. Review the batch together: which source and colour byte produces each
   visible change? Does the `b` edit ever appear? Are colours altered again
   during composition? Do alpha, shading and near/far views match? Is slot 3
   selectable or identifiable in the editor? Record unexpected results.

### Propagated team logos

```powershell
python scripts\propagate_logos.py --dry-run
python scripts\propagate_logos.py
```

The script **overwrites** every native `frontend.iff` `NNN_flipchip_00`
master, including NBA and special-team entries, the 256x256 studio logo
collage (`217648db`), the 512x512 title logo sheet (`ea06148d`), and the `pNNN.iff/2dNNN_0` and
`franchise.iff/NNN_mlogo` masters for ProA teams. Back up any manual edits first.
The title sheet places up to 18 distinct ProA logos with soft shadows in the
middle three rows of a six-column grid, leaving the top and bottom rows empty.
It pre-compresses logos horizontally for the observed 16:9 screen stretch, so
their rendered proportions match the source logos.
The latter two families receive the full logo, centered with transparency and
its aspect ratio preserved. Their numbered names use native team IDs, not
necessarily roster slots; unassigned NBA and special teams are left unchanged.
For flipchips and the collage, it center-crops the ProA logo assets from
`nba2k_editor\assets` and composites them over an opaque dark background.
The collage is a six-column, five-row
grid, ordered by flipchip indices 000 through 029.
Existing ProA team slots use their corresponding native team IDs; the other
indices cycle through ProA teams without adjacent repeats, including the
wraparound. Traversal by numeric index is an assumption, not an in-game
verification. Native IDs identify masters even after they are moved or renamed.
Run the normal ISO build afterward; the script does not patch the ISO itself.

### Stitching arena strips for editing

```powershell
python scripts\stitch_textures.py
# Edit the generated sts.png files, then:
python scripts\split_texture.py
```

Defaults collect each `arenas\slot_*\props\sNNN\sts_*\*.png` set and arrange
tiles left-to-right by numeric `sts_` index. Width is the number of existing
tiles times 128: six tiles produce **768x128**, while smaller sets produce
shorter strips. Arena asset numbers need not equal team slot numbers.

Editable strips and their mapping sidecars are saved under
`texture_workspace_ISO\_stitched\arenas\slot_*\props\sNNN\sts.png` and `sts.json`.
This derived folder is ignored by native texture compilation. Stitching
**overwrites** these strips from the current masters; split your edits before
stitching again. Keep the JSON beside the PNG and do not resize the strip.
Splitting overwrites only the original tiles, preserving their native filenames
and IDs. RGBA edits preserve edited alpha; RGB exports retain each source tile's
existing alpha. All selected groups are validated before any tile is overwritten.
Run the normal combined ISO build after splitting.

The same tools support other horizontal tiled textures and workspace roots:

```powershell
python scripts\stitch_textures.py --workspace "<workspace>" --groups "objects/banner_*" --tiles "*.png" --index-regex "tile_(\d+)" --tile-size 64 32 --name banner
python scripts\split_texture.py --workspace "<workspace>" --groups "objects/banner_*" --name banner
```

`--groups` selects workspace-relative directories; `--tiles` selects files
relative to each group. The first regex capture is the numeric tile index.
Indices must be unique but need not be contiguous. `--name` separates multiple
strip use cases within a group. Split reads tile dimensions and original paths
from the generated sidecar; it does not need the stitch-only options.

### Jumbotron video editing

Create one animated GIF for each team slot's jumbotron frame sequence:

```powershell
python scripts\stitch_video.py
```

GIFs and mapping sidecars are written under
`texture_workspace_ISO\_videos\jumbotron_movies\slot_NNN\hash_XXXXXXXX\`.
Import the `jumbotron_movie.gif` files into DaVinci Resolve Studio. Keep the
timeline at **64x64, 50 fps, 180 frames (3.6 seconds)** and export an animated
GIF. Replace the corresponding GIF with the edited export, leaving its JSON
sidecar in place. GIF timing has 10 ms granularity; a constant 20 ms delay
represents exactly 50 fps. This is a small cadence mismatch from the game's
60 fps playback, which is acceptable for this workflow. Then write the decoded
frames back to their original native PNGs:

```powershell
python scripts\split_video.py
```

Both tools accept `--groups "jumbotron_movies/slot_021/hash_*"` to work on a
subset. Stitch validates indices 000-179 and preserves existing GIFs by
default; pass `--overwrite` to regenerate them from the current PNGs. Split
rejects changed frame sets or GIFs that are not 64x64. If a GIF has fewer than
180 frames, its last frame is repeated to fill the sequence; frames after 180
are ignored. It stages every selected group before replacing any source PNG.
Existing per-frame alpha is preserved. GIF supports at most 256 colors per
frame, so frames with more colors may be quantized. The `_videos` folder is
derived and excluded from native master discovery.

## Manual artwork migration and review

Manual edits are detected against pristine and tracked automatically generated
files, then mapped using exact original base/mip pixels, not old labels.
The original workspace is not modified.

Conflicting edits or unmapped sources block publication and produce
`_iso_texture_review.json`. PNGs remain under `_native_export_pending` until
the complete export succeeds. Do not edit that staging directory.

Persist reviewed choices in `_iso_migration.json`:

```json
{
  "schema": 1,
  "source_sha256": "4cdad2339dbe2828b440ca222f869f234b15c0321c8dcdeac016a30b10678fb7",
  "choices": {
    "e5079817": "a9c978dc34574a43-e648e8dcb77fd448-00001993"
  }
}
```

Keys are native IDs; values are approved legacy keys, or `null` to retain
stock artwork. Choices must match pristine source evidence. All candidate
provenance and approved choices are retained in `_iso_textures.json`, including
superseded independent mip edits. No resolution is inferred from filenames.

The pregame ESPN/NBA animated letter atlas lives inside `loading.iff`'s
**MRKH markscene**, not its top-level HiSn scene. MRKH/MRKS and CNSR resources
contain a tagged pointer to a nested scene with the same descriptor/material
tables as SCNE. These containers are included, including the manually edited
SportEurope.TV/PROA loading atlas.

## Compile and validate

The season pipeline automatically discovers `_iso_textures.json`. `python build.py`
combines these masters with the roster in one ISO. For a separate texture check:

```powershell
python scripts\texture_iso_workspace.py check --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --repack-archive
```

Use the combined season check/build for roster, skin, lettering, court controls
and artwork together. `--repack-archive` pools compressed-resource savings
within the unchanged archive extents; it does not enlarge PS2 RAM or VRAM.
Precedence is specific to the texture:

- Roster-linked portrait masters are regenerated from headshots or the native
  no-photo image, overwriting any previous art in those masters.
- Explicit Skin Tone overrides and automatic light-reserve recipes regenerate
  the matching model-local face, arm and neck masters; explicit overrides win.
  The build saves pre-automation art and restores it when no skin recipe applies,
  unless the master was manually edited afterward. Reserve legs use tone 5.
- For other textures, an edited master takes precedence over overlapping
  generated colour controls. Unedited masters allow the controls to apply.
- Alternate uniform copying preserves any manually edited destination resource.

Supported images include linear indexed 4/8-bit, true-color PSMCT32,
GS-upload indexed 4/8-bit, font atlases and shared-index palette variants.
Unchanged masters produce no patches. Encoded resources are decoded again and
compressed resources undergo in-place safety validation.

Player face, arm and neck atlases can contain meaningful RGB even where alpha
is zero. Their encoder preserves that RGB when resizing and quantizes with
exact PS2 alpha values; a palette too small to represent the alpha values is
rejected. Player-atlas reports include `rgb_rmse_all` to measure colour error
across all pixels, including zero-alpha pixels.

Issue #34: Sanders uses PID 155, whose pristine face atlas has an eye. The old
encoder blackened RGB at alpha zero, including most of that eye; automatic
light-reserve recolouring caused the atlas to be encoded. In a subsequent
experimental ISO, 102 of 130 edited home/away face atlases (51 PIDs, including
Sanders) had eye-region RGB RMSE above 20 versus pristine. The 479 available
face-match dumps checked against their native home atlases matched exactly:
this was not evidence of a wrong donor category. Rebuild the ISO to replace
damaged encoded atlases; already-built ISOs are not repaired automatically.

Offline checks do not certify rendered output. In particular, non-flat packed
PSMT4 spatial addressing still needs a consolidated in-game visual review.
Movies/audio and non-texture geometry are preserved, not converted to PNGs.
The combined season build overwrites roster-linked native portrait masters from available
headshots before compiling the workspace.
Missing headshots are reported and use the native `nophoto` master. Frontend team icons are authored in the
workspace by `propagate_logos.py`.
