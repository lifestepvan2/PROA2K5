# Jersey (uniform) texture workflow

Edit native masters in `texture_workspace_ISO\uniforms`, retaining their eight-digit IDs.
Game, preview and warmup textures are independent; edit each desired master. Run
`python build.py` and boot the resulting ISO afresh. See
[NativeUniformWorkflow.md](./NativeUniformWorkflow.md) for native IDs and mip handling.

## Optional baseline generation

Use `python scripts\generate_textures.py --19` for one roster slot. By default,
fan merch uses existing home/away jersey artwork; no player uniform is generated.
Add `--uh` for home jerseys/shorts, `--ua` for away jerseys/shorts, `--wh` for
**all** warmup copies, or `--all` for all three. Newly generated jerseys become
the fan-merch inputs in the same run; unselected sides still use live artwork.
`--uh/ua` is a shortcut for both jersey sides, and `--019` aliases `--19`.

All modes create new, copy-ready review folders under `texture_auto/textures`.
They never write live masters, backups or previous review runs. Selected jerseys
include gameplay/preview and opposite-side alternate copies, including hash-named
packages. Warmups include home, away and alternate packages.
Generated placeholders include clean alpha instead of inheriting stock alpha,
which can contain old NBA lettering/badges. RGB fabric shading is unchanged.
Existing jerseys read without generation flags retain their original artwork.
Colours come from the selected native workspace's team palette.
See [the native palette guide](../texture_workspace_ISO/team_palettes/README.md#per-team-texture-review-copies)
for flags, output layout and acceptance. The old baseline command forwards to
this same per-team entrypoint; rendering/fabric-layer helpers remain available
in `create_baseline_jersey.py`.

The sections below preserve historical lettering-format investigations; old
standalone command examples are not the current build workflow.

## 5. Shared lettering and team-select preview plan

**Status:** Pacers home shared numbers/names and the separate team-select number
source are verified after a fresh boot. The read-only inventory now covers all 30
NBA slots: 60 home/away uniforms plus 19 alternates, 237 lettering sources.
Cosmetic palette choices are not part of these diagnostic tests. The editable
workspace and opt-in season ISO stage are now **implemented**. All 237 sources
were verified in a real all-slot diagnostic build: intended RGB changes, unchanged
alpha, descriptors and indices/mips, and a verified full output hash. Broader
in-emulator visual acceptance beyond the Pacers control case remains to be done.
The native-workspace preview only considers sources recorded in its native manifests;
these CPU-read source atlases are not previewed or modified by it.
Experimental commands and measured offsets are in [the payload/ISO findings](roster_payload_format.md).

### A. Identify the preview's actual input before choosing a solution

**Resolved for the control case:** the visible preview number is a separate generated
128 x 64 buffer, not baked jersey artwork. A GS frame dump matches its palette uploads
to `jerseynum00` / `jerseynum01`; a reversible RAM probe turns the visible left/right
numbers magenta/green. Pacers home preview reads the compressed `numbers` resource in
`seluh020.iff` (archive entry 178), whereas court lettering reads `uh020.iff` (entry
2103). Patching both produces green home preview/court numbers after a fresh boot.
Details and diagnostic commands: [payload/ISO findings](roster_payload_format.md#team-select-preview-source-and-all-30-slot-inventory-2026-11-07).

The following checks remain the rollout procedure for other presentation surfaces:

1. Capture a fresh team-select frame and RAM snapshot. Resolve the visible number's
   draw texture/CLUT with a PCSX2 GS frame dump, then match it to the preview buffers
   or the full jersey texture. Do not infer this from filename labels alone.
2. Compare snapshots while changing team, home/away/alternate uniform and preview
   player/number where possible. Trace the actual read source and generation timing.
   A controlled patch to the **rendered preview buffer** can help, but account for
   already-uploaded GS texture caching before treating a negative RAM test as proof.
3. If separately generated, patch its shared source palette(s), including duplicated
   bundle copies, then verify both preview and court output after a fresh boot.
4. If genuinely baked, map the static preview texture per uniform and recolour only
   its number region, preserving the jersey artwork. A fixed per-uniform asset can
   be maintained; never introduce a per-player replacement list.
5. Test both sides, multiple preview numbers and uniform variants. Acceptance:
   preview and in-game fills/outlines agree, and a new roster player/number needs no
   new manual texture edit. The preview is not assumed to be the game's only static
   lettering surface.

### B. Dedicated editable palette workspace

Implemented layout, separate from native texture-master previews:

```text
texture_workspace/team_palettes/
  manifest.json
  _originals/
    020/home/numbers.palette.png
    ...
  020/
    colours.json
    home/
      numbers.palette.png
      names.palette.png
      numbers.preview.png
      names.preview.png
    away/
      ...
    alt/
      ...
```

All 30 slot folders exist; `alt/` exists for the 19 mapped alternate uniforms.
There are 30 combined team colour-control files, 158 legacy editable palettes, 158 original
backups and 158 generated previews.

```powershell
# Export from the untouched original, not the earlier patched "- Kopie.iso".
python scripts\lettering_workspace.py export --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso"
# Edit colours.json, then rerun export to refresh previews.
python scripts\lettering_workspace.py export --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso"
# Read-only preflight, including destination and compressed-palette fit.
python scripts\lettering_workspace.py check --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --iso-out "C:\Tools\isos\ESPN NBA 2K5 (Europe) - ProA.iso"
# Publish a new ISO; an existing output is refused.
python scripts\lettering_workspace.py build --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --iso-out "C:\Tools\isos\ESPN NBA 2K5 (Europe) - ProA.iso"
# Explicitly discard palette edits for selected slots, including all their variants.
python scripts\lettering_workspace.py reset --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --slot 20
```

These standalone tools retain `texture_workspace/team_palettes` as their default;
`--workspace texture_workspace_ISO\team_palettes` selects the copied controls used by
the [native logo/season workflow](./NativeLogoWorkflow.md). That workflow defaults to
the selected native workspace's `team_palettes` subfolder. Keep alternate workspaces
outside ordinary replacement folders.
`--slots PATH` selects another assignment CSV. A changed assignment/source manifest
is rejected: export a new workspace and migrate the desired RGB swatches explicitly.

#### Simple colour controls (recommended)

Edit `uniforms.<variant>` in the team's `colours.json`, not individual swatch pixels.
The complete team/court/lettering schema is in the dedicated
[team palettes README](../texture_workspace/team_palettes/README.md).
For monochrome white numbers and names, use this **uniform-variant section**:

```json
{
  "numbers": {
    "mode": "monochrome",
    "fill": "#FFFFFF",
    "outline1": "#000000",
    "outline2": "#000000"
  },
  "names": {
    "mode": "monochrome",
    "fill": "#FFFFFF",
    "outline1": "#000000",
    "outline2": "#000000"
  }
}
```

* `monochrome`: only `fill` affects output. Every palette entry with nonzero source
  alpha gets that RGB, including entries used only by smaller mip levels. The
  original alpha supplies antialiasing. All existing foreground regions merge into
  one colour; this does not remove outline pixels or change the glyph silhouette.
* `outlined`: set `fill`, `outline1` and `outline2`. One generic algorithm infers
  reference colours from the original atlas/palette and fits convex blend weights
  for its entries. New colours replace those references while retaining original
  RGB shading/quantisation residuals. There are no hand-tuned uniform profiles.
  Weights always come from the pristine source, never from previously recoloured
  palettes, so changing colours again does not invalidate or accumulate the fit.
  The two outline controls are approximate colour roles, not a guaranteed
  inner/outer-border assignment for every font. Inspect the generated previews.
* `palette`: use the legacy `*.palette.png` inputs instead. This is the default
  on export, preserving original appearance and existing artist edits. Missing team
  documents require export; migrate older per-uniform JSONs explicitly.
* `recolour`: behaves like `outlined` when all three fields are RGB. Set any
  combination of `fill`, `outline1` and `outline2` to the literal `"alpha"` to
  remove those source-relative layers instead. For example, `"fill": "#eeeeee"`
  with both outlines `"alpha"` keeps only the white fill; `"fill": "alpha"`
  with coloured outlines creates hollow lettering. Mixed palette entries multiply
  their original alpha by the retained layers' blend weight, including lower mips.
  Their RGB is rebuilt from only those retained colours, without donor residuals,
  to avoid dark/coloured fringes. Originally transparent entries stay untouched.
  The same inferred-role limitations apply; no new outline geometry is invented.
  All three fields `"alpha"` hide the entire atlas. Other modes still reject
  `"alpha"` and preserve source alpha.

For preview numbers with an RGB fill and transparent outline(s), the selection
scene uses the original alpha and substitutes the jersey colour for removed
outlines. Home/alt default to `team.colorjersey1`, away to `team.colorjersey2`;
the per-uniform `preview_number_background` RGB overrides this approximation.
This keeps gameplay and names unchanged. The colour can still produce a rim over
patterned or shaded artwork; transparent fills retain their existing behaviour.
The exported number PNG depicts the gameplay atlas, not the selection preview.

For **fill-only** lettering (both outlines `"alpha"`), a conservative cleanup
detects a baked neutral matte in the source's partial-alpha ramp. It requires at
least six distinct alpha levels and a fitted RGB RMS no greater than 3. When
supported, it removes that matte for colour-role inference and chooses solid
outline anchors only from high-opacity, used entries, keeping the original fill
anchor. This prevents faint outlines in the fill colour without thresholding real
antialiasing. Ambiguous palettes retain the previous model. The correction never
affects single-outline removal, hollow lettering or all-RGB modes.
Accepted fits report `alpha_matte_rgb`, `alpha_matte_rms_rgb` and
`alpha_source_bases`; source palette defaults and stored indices are unchanged.

Source number rasters are not identical: the inventory includes two widths and
59 distinct full-size silhouettes across 79 uniforms. A universal palette-index
gradient would therefore misassign colours. The generic algorithm is shared, but
looks up each original source's relationships automatically.

All three fields must contain six hex digits, optionally prefixed by `#`, or
`"alpha"` in `recolour` mode only.
Numbers and names have independent modes and colours. In colour-control modes,
legacy palette PNGs are preserved but are not the colour input. `export` refreshes
previews from the chosen mode; `check` and `build` derive the same palettes in memory
without overwriting workspace files. Mode/field typos and malformed colours fail.
Outlined approximation diagnostics and RGB range-clipping counts are reported by
preflight/build; clipping is a bounded approximation, not an archive-size workaround.
Unchanged outlined reference colours reproduce the original palette exactly.
Setting all three outlined colours equal produces the same result as monochrome.
Layer-alpha changes are reported separately with original/output alpha hashes;
indices, descriptors, mip rasters and decoded resource sizes remain unchanged.

Validation covered black, white and green monochrome for all 237 sources (711
source/preset combinations), with all 79 compressed preview spans fitting. A real
colour-controls ISO build verified every source, and the generic white-fill/black-
outlines preset also fitted all 79 preview spans. These are data/preview checks;
broader in-emulator acceptance still remains.

Layer transparency was checked for all eight keep/remove combinations across
158 gameplay/preview number sources (1,264 cases). Of 632 compressed preview
cases, 626 fitted the original fixed spans. The six remaining cases passed
native composition, resized-resource readback and archive-relocation planning
with 16 extra stored bytes each; standalone fixed-span builds still refuse
those combinations rather than weakening verification. All slot-018 combinations
fitted their original spans. This validates stored alpha, not in-game appearance.

The fill-only matte cleanup was subsequently verified across the same 1,264
source/mask cases: 94 of 158 fill-only sources accepted the conservative
refinement; all 1,106 other cases remained byte-identical. All 79 fill-only
compressed preview resources fitted their original spans and passed exact
readback. A focused regression also preserves a genuine half-coverage fill edge
and declines a deliberately inconsistent matte ramp.

* Each legacy editable `*.palette.png` is a **16 x 16 RGB swatch image**, one pixel per
  logical CLUT entry (row-major). Edit at high zoom in an image editor. This avoids
  accidental atlas re-indexing or palette quantisation. Enlarged atlas previews are
  generated feedback, not import sources. The tool handles physical PS2 CLUT swizzling.
* Folders are keyed by stable NBA slot (000-029), not by the current ProA sheet.
  Assigned ProA sheets are separate manifest metadata; unassigned slots remain editable.
* The manifest keeps original PS2 alpha bytes, indices/mips hashes, source ISO hash,
  chunk/bundle identities, slot, ProA sheet and uniform variant. Import changes RGB
  only; alpha, geometry, glyph metrics and index buffers remain immutable.
* One number palette, generated from controls or imported in palette mode, updates
  both court and team-select sources; names have an
  independent palette. Artists can adjust fill, outlines and
  antialiasing ramps together. The diagnostic blue-to-green threshold is **not** the
  production recolouring algorithm.
* Export creates missing editable palettes/backups, validates existing ones and
  adds missing colour-control files without overwriting settings or palettes.
  It refreshes generated previews using current edits. `check` and `build` do not refresh
  previews or change the workspace. Backups and metadata are validated; RGB PNG mode
  and 16 x 16 dimensions are required (RGBA, indexed PNGs and other formats are rejected).
  `reset` restores selected editable palettes, uniform controls and previews from
  the verified source, returning those controls to palette mode; team/court colours stay intact.
  Keep extracted copyrighted atlas previews/workspace files out of Git; compact
  the 30 combined JSON controls and dedicated README are tracked separately.
* This folder is separate from the native image masters and targets the ISO.

### C. Inventory and pipeline integration

1. Inventory `HITX names/numbers` chunks and compressed preview `TXTR numbers`
   across the archive. Map every required
   slot/variant through known RAM owners and decoded previews; do not assume matching
   palette hashes imply identical ownership. Include all confirmed preview/game copies.
   Cover **all 30 NBA slots (0-29)**, including donor teams, not just the current
   18 ProA teams. NBA slot/variant is the stable asset identity; current ProA
   assignments from `data/team_slots.csv` are a separate layer, not CSV row indices.
   **Implemented inventory:** `python scripts/inventory_lettering_iso.py PRISTINE.iso --out data/texture_map/lettering_sources.csv`.
   Home/away and `ux`/`selux` alternate pairs are mapped by the verified filename hash;
   all 79 pairs have identical game/preview number palettes. Number atlases may be
   1024 x 64 or 512 x 64 (17 uniforms use the latter); names are 1024 x 32.
2. Export editable colour controls and legacy palettes for all 30 slots, keyed by NBA slot/variant with
   the current ProA sheet recorded separately where assigned. Unassigned slots
   remain editable and must not require a ProA sheet or guessed club colours.
   The exporter starts in palette mode with original appearance, not guessed club
   colours. Reference colours are automatically inferred for the generic outlined
   mode; nothing is seeded from `colorjersey1/2`.
   `colorui1/2` remain exclusively roster controls.
3. `python build.py` embeds the default roster alongside all native visual/year/skin
   patches in one ISO. Scraping is a separate `python scrape.py` step.
   See [season commands](SeasonUpdateWorkflow.md#iso-first-roster-deployment).
4. Build a new output from a verified pristine source, never cumulatively edit an
   unknown image. Validate every original chunk/palette, apply equal-size patches,
   verify the whole expected output hash and unchanged bytes elsewhere, then publish
   the output atomically. Save a patch/restore manifest. Refuse a mounted output ISO.
   Compressed preview palettes are rebuilt inside the original stored span with
   decoder scratch limits enforced. If an edit does not fit, preflight names its
   slot/variant/asset and fails before ISO publication; no sources are silently
   skipped and no archive members are resized. Not every possible RGB palette fits:
   a full channel-rotation test fitted 75 of 79 original preview chunks; four needed
   1-3 extra bytes. Adjust the palette or leave that edit unapplied.
   Output must be outside the lettering workspace. The adjacent
   `<ISO filename>.lettering.json` records patch fingerprints, original byte spans,
   assignments and source/output hashes. Restore by booting the untouched source or
   resetting selected workspace palettes and rebuilding to another new output.
5. Gate rollout with fresh-boot preview + gameplay checks for home/away/alternate,
   long/short/new player names, one/two-digit numbers, outlines, warm-ups and loading.
   F10 only reloads PCSX2 replacement textures: ISO changes require a fresh boot.

Once a slot/variant is configured, adding or changing players uses the same shared
alphabet/digit sources automatically. Palette editing is per team/uniform, not per
player or season.

## 6. Front-number placement: shared UV profiles

### Established mechanism

The pristine Clippers home variants provide a controlled comparison:
`uh006` / `seluh006` (Current) and `r2h006` / `selr2h006` (Retro 2)
select profile **2**, matching the small viewer-right number in the reference
screenshots. `r1h006` / `selr1h006` (Retro 1) selects **6**, matching the large
centred number. Each game/preview pair has identical 80-byte `UnAD` / `unidata`
bodies. The front-number selector is the little-endian u32 at **body +0x38**,
or **payload +0x08** after resolving the resource's data pointer.
The preceding words differ for other uniform features; they are not coordinates.

The Europe executable's gameplay selector at EE `0x18BC0C` uses the nine-entry
jump table at `0x414750`, then unhides one named material. The material-name
enumeration is at `0x413CB8`, with 24-byte records. The corresponding preview
material update at `0x344298..0x344730` reads the same payload word.
Authoring must restrict selectors to **0..8**:
out-of-range values do not have consistent preview/gameplay behavior.

| Selector | Gameplay material |
|---|---|
| 0 | `chest_number` |
| 1 | `chest_number_sm` |
| 2 | `breast_number` |
| 3 | `rockets_number` |
| 4 | `breast_number_02` |
| 5 | `chest_number_02` |
| 6 | `chest_number_03` |
| 7 | `chest_number_04` |
| 8 | `chest_number_05` |

The **dedicated jersey-selection preview** is the compressed
`teamselect_jerseys` SCNE in **`frontend_sync.iff`**, not `frontend.iff`'s
player body. It contains both `a_` and `h_` number-material sets, with
`chest_number_mat` naming the profile-0 material. Its number streams use float32
UVs (VIF V2-32, opcode `0x64`) and float32 positions.
Gameplay uses `hi_body` and `low_body`, present identically in both
`frontend.iff` and `gamedataextra.iff`. Their number UVs are V2-16 (`0x65`);
the normalised representation is `(stored - 32768) / 2048`.

All nine **high-detail gameplay** front-number streams have identical vertex
positions, normals and command structure; only their UV payloads differ.
The preview and low-detail profiles have differing tessellation, so they must
be inspected independently rather than treated as byte-identical copies.
The visible number is mapped onto a torso panel: changing UV translation and
scale changes which part of that panel samples the generated number texture.
It is not a baked number in the jersey artwork, nor a per-uniform X/Y/size tuple.

### Disposable ISO experiment and review

`ESPN NBA 2K5 (Europe) - Jersey Number Placement Experiment.iso` is a separate
**pristine-based** experiment, not a ProA conversion build:

| Clippers home variant | Change | Expected fresh-boot observation |
|---|---|---|
| Current | Profile 2 UVs: U +0.35 only | Number moves towards viewer-left; size and vertical placement stay unchanged |
| Retro 1 | Profile 6 UVs: `0.5 + (UV - 0.5) / 0.65` | Number becomes 65% of its original size, without deliberate translation |
| Retro 2 | Selector 2 -> 0 in both uniform packages; no profile-0 UV edit | Same artwork/lettering uses the different built-in centre-oriented layout |

The UV edits cover the dedicated preview scene and both gameplay LODs in both
body packages. Only UV payload bytes are changed in decoded scenes; positions,
normals, rear-number UVs, all embedded texture pixels/palettes, lettering atlases,
metrics, roster and ELF remain intact. Five scene resources were recompressed
with unchanged system/video sizes and verified native in-place decode. Archive
entry sizes were updated through the common allocator; no asset sectors moved.
All **3,723 unmodified archive assets** were compared byte-for-byte by SHA256
after publication, alongside exact patched-scene and selector readbacks.

Source SHA256:
`4cdad2339dbe2828b440ca222f869f234b15c0321c8dcdeac016a30b10678fb7`.
Experiment SHA256:
`6e7c8c4f7508c807f6e530fca2199c238cd2bf1b5100a2fa324b31e61760d234`.
The adjacent JSON manifest contains the changes, archive metadata and review
catalogue. A preceding RAM-only batch restored every changed byte, but the user
could not observe its effects; cached rendering was suggested, not established.
The user subsequently confirmed the fresh-boot ISO experiment behaved exactly
as expected. Continue cold-boot review when changing layouts, including preview,
real gameplay, distant views and front/back numbers on more than one jersey number.

### Consequences for per-team controls

The production implementation is [jersey_numbers.py](../scripts/jersey_numbers.py).
Each uniform's optional **`number_variant`** integer selects 0..8 by patching both
game and preview `unidata`; missing means retain its native selector.
All 18 ProA teams have explicit native-default home/away choices in their ISO
workspace `colours.json`. Selectors are authored on default home/away uniforms:
automatic alternates inherit their opposite-side donor's selector, artwork and
lettering. An explicit selector on `alt` is rejected.

The single [numbervariants.json](../texture_templates/numbers/numbervariants.json)
defines the nine **global** profiles, each with `offset_u`, `offset_v`, `scale_x`
and `scale_y`. Offsets use native number-texture UV units; positive U moves left,
positive V moves up. Scales are visible-number multipliers about texture centre.
The implemented transform is `UV' = 0.5 + (UV - 0.5 + offset) / scale`, preserving
the chosen centre when adjusting size. Identity defaults leave every native UV
byte unchanged. Invalid/non-finite values, nonpositive scales and packed UV
overflow are errors, not clamped or silently substituted.

[generate_number_templates.py](../scripts/generate_number_templates.py) reads the
verified pristine ISO and produces nine transparent **512x256** `variant_<id>.png`
area guides in [texture_templates/numbers](../texture_templates/numbers/).
Native VU strip references carry both positions and UVs, including copied
vertices; the high-detail number panel is projected onto the native uniform atlas.
Depth separation rejects the far side of the torso despite overlapping X/Y.
The translucent footprint plus illustrative **88** shows maximum two-digit area,
not exact team-font strokes. The back atlas remains transparent. Neither the
source ISO nor live artwork is modified. `--init-teams` adds only missing ProA
home/away choices while retaining existing selections and all other controls.

**LOD and palette integration:** the engine has separate low-detail profiles,
so the build explicitly transforms both `hi_body` and `low_body` in both packages,
and both `a_`/`h_` sets in `teamselect_jerseys`. Original tessellation and each
profile's native mapping remain intact. The normal lettering preparation routes
UVs and paired `UnAD` changes through the shared decoded-resource compositor
alongside palettes/manual pixels, before compression and alternate inheritance.
Placement does not alter digit/name atlases, metrics, palettes, rear-number UVs,
vertices or normals. Existing number-colour modes need no change.

Changing a shared profile also changes untouched NBA uniforms selecting it.
This is now an explicit user-managed nine-variant library, not arbitrary private
per-team coordinates. No runtime hook or new `unidata` storage is necessary.
The trailing zero words remain untouched because runtime code reads them.

## File reference

| File | Meaning |
|---|---|
| `scripts/uniform_labels.py` | name grammar, group analysis, `adopt` / `link` / `promote` / `relabel` / `check` / `restore` |
| `scripts/uniform_lods.py` | library: image matching used by `adopt`, `workspace_state` |
| `data/uniform_lods/labels_snapshot.csv` | tracked copy of all role names (token, key, role, label, res) - rewritten by `check` / `export` / `adopt`; `restore` uses it |
