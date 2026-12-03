# NBA donor face and mesh research

Research snapshot, 2026-12-01. This includes experimental portrait-fitting
and reconstructed-face previews, **not an ISO-ready likeness pipeline**.

## Scope and evidence

The source is the pristine Europe ISO, SHA-256
`4cdad2339dbe2828b440ca222f869f234b15c0321c8dcdeac016a30b10678fb7`.
We inventoried both standard home and away packages for the 479 distinct
model PIDs in `data/nba_defaults/players_unknown.csv` with a nonempty
`team_slot < 39`. Every package was found and decoded, without inventory
errors. This is the donor-record cohort, **not** every possible archive
asset or every player record in the game.

The accompanying session inventory contains per-PID chunk locations,
decoded hashes, material names, stream sizes and experimental surface
counts. A separate UV-overlay sheet compares PIDs 5, 22 and 776. The
script and both outputs are session research artifacts; they do not
modify the ISO or artist workspace.

Runtime observations below use an existing gameplay save state read
without changing it. Its loaded assets need not be pristine; the static
inventory and the runtime observations are distinct evidence.
Experimental triangle counts are reconstructed from VIF output/strip
metadata, not a graphics API or a count of unique vertices.

## Identity and packages

- The normal model ID is the player record's `u16` at `+0x04`, and the
  archive names are `p<ID>h.iff` and `p<ID>a.iff`, using at least three
  digits, e.g. `p005h.iff`. Use
  [`player_asset_name`](../scripts/player_texture_iso.py), rather than
  constructing unpadded names.
- In this cohort, all 479 home packages are byte-identical to their
  corresponding away packages in the pristine ISO. They are still
  **separate archive entries**: a replacement needs both, and must not
  assume they remain identical after editing.
- PIDs 35 and 404 also have `h2`/`a2` packages in this cohort. For PID
  35 these contain a different high mesh and a low head absent from the
  standard package. Their selection conditions and relevance to current
  ProA builds remain unverified; do not silently overwrite or ignore them
  in an eventual general-purpose editor.
- A model edit affects every roster use of that PID. The model-local
  `face` atlas is **not** the separate lineup portrait. Portrait lookup
  uses record `+0x06` and flags, and `+0x06` also participates in model
  loading; see [portrait selection](./player_record_layout.md#portrait-selection).
- The created-player path is different: its gate is `+0x08` bit 0
  **and** nonzero `+0x68`. Created appearances use `hihead%02d%02d.iff`
  and the created-head pool. Do not assume editing an NBA donor's
  `hihead` will change an enabled created player's face. A future design
  must explicitly handle the trade-off with created hair, tattoos and
  other appearance controls; test texture behavior rather than infer it
  from the retained PID. See
  [created-player findings](./player_record_layout.md#created-player-hairstyle-level-of-detail).

## Resources, textures and material parts

Each package is a sequence of independently compressed resources with
32-byte headers, including stored, decoded system, video and scratch
sizes. Scene pointers are tagged relative offsets inside the decoded
system bytes; they are not absolute ISO pointers. See
[`player_texture_iso.py`](../scripts/player_texture_iso.py) and
[`texture_catalogue.py`](../scripts/texture_catalogue.py).

| Resource | Census result and implications |
|---|---|
| `face` TXTR | One per standard package: 256 x 256, linear PSMT8, 65,536 indices plus a 1,024-byte CSM1-swizzled palette, one stored level. The 479 decoded resources have 476 distinct byte hashes: identical source faces can occur across PIDs. They are nonetheless model-local resources. |
| `hihead` SCNE | One per package; all 479 decoded scenes and all 479 `face` streams have distinct hashes. Each is a player mesh with a `face` and `neck_mat` part; 478 also have `headband_mat`, and 12 have an additional `hair` part. Parts are not a guarantee of separate visible objects in every rendering mode. |
| `lohead` SCNE | Present in 27 packages, all with distinct decoded scene and face-stream hashes. The other 452 packages have no `lohead`; they use the shared `low_head` path described below. |
| `hair` TXTR | Present in 42 packages; 12 of these have an explicit high-head `hair` mesh part, and one has a low-head `hair` part. The other 30 have a hair texture but no `hair` part in either inspected scene; its actual use is not established by this inventory. |
| `neck`, `arm` TXTR | One model-local 128 x 64 neck and 128 x 128 arm in every package. Their image content can be shared across PIDs; the legs instead follow the roster skin selector. |

Hair cannot be assumed to have one format or size. Representative sources
include 64 x 64 linear PSMT8 (PID 7), 128 x 64 PSMT8 with four
GS-upload mip levels (PID 35), 128 x 64 PSMT4 with four GS-upload levels
(PID 776), and 32 x 32 linear PSMT4 (PID 1100). PID 579 has a 128 x 128
PSMT8 five-level GS-upload hair texture. Regenerate the actual source's
stored levels and palette; do not blindly use the face encoder settings.
Also, some apparent hair is represented on the face atlas and/or face
surface. An asset with no separate `hair` part should not be classified as
bald based on that absence alone.

Material names above use the game's actual field at
`scene.materials + index * 0x60 + 0x58`. The older shared
`texture_catalogue.scene_materials` labels are shifted by one record;
its material/descriptor association should not be trusted for this
investigation without independent verification. The existing
[`scene_points`](../scripts/inspect_created_hair.py) uses the correct
name field.

## High and low detail

The stock NBA and created-player low-head systems are different:

1. `hihead` is the PID-specific detailed head in the model package.
2. The executable's NBA lookup at EE `0x18A894..0x18A8AC` looks for
   that package's `lohead`; a successful lookup records a player-specific
   low scene. The low-head allocation path at `0x18C7C8..0x18C844`
   otherwise draws from the NBA `low_head` pool. Created players use a
   separate `locreatehead` pool.
3. The pristine shared `low_head` SCNE is byte-identical in
   `gamedataextra.iff` at chunk `0x113F80` and `frontend.iff` at
   `0x50480`: 24,672 decoded system bytes, no video tail, a `face`,
   `neck_mat` and `headband_mat` part. Its face stream reconstructs
   402 triangles. Locate resources by parsing and name rather than
   assuming these original offsets after repacking.
4. In the read-only gameplay snapshot, PID 5's loaded low scene is
   `lohead`, while PIDs 22, 553 and 826 have distinct instances named
   `low_head` referencing the same shared template. This corroborates
   the executable trace, but is not a survey of all game modes.

Both kinds of low head use a player's own face image. In that snapshot,
the `face` material of both high and low scenes points to the same
model-local `face` texture descriptor for PID 5 and PID 22. This also
means a face-atlas edit can carry through both LODs, although a texture
aligned to one mesh may look different on the other.

| Example | High face triangles | Low face triangles | Low source |
|---|---:|---:|---|
| PID 5, Allen Iverson | 1,892 | 432 | own `lohead` |
| PID 22, Glenn Robinson | 1,644 | 402 | shared `low_head` |
| PID 776, James Worthy | 1,770 | 424 | own `lohead`, also a separate 28-triangle low hair part |

Across the 479 high faces the experimental count is 1,644..2,202
triangles, median 1,644. The 27 own low faces are 410..524, median
432. Counts describe reconstructed submitted triangles, not hardware
cost, visible triangles, or animation fidelity.

**Consequence:** changing the shared `low_head` template directly changes
the generic low geometry for many players. One plausible future approach
is to add a PID-specific `lohead` to a package that lacks one, allowing
the existing lookup to find it. That is a hypothesis, not a tested
writer: resource registration/order, instance lifetime, textures,
allocation and behavior in all modes must first be verified. For the 27
existing unique low heads, a local scene edit is a more direct candidate.
Keeping the generic low head is also an option for an initial texture-only
or high-mesh experiment, with an expected identity/silhouette change at
the transition.

Raw face-stream coordinates reinforce why directly copying a high-head
displacement into the shared low head is unsafe. For PID 754, high-face
X/Y bounds are 23901..41678 / 25485..49150, while the shared low face
uses 29375..36183 / 39994..48629. PID 5's individual low head has
different bounds again (23100..42491 / 24356..49150). These are packed
local coordinates, not proven world-space positions: transforms may
account for much of the difference. A low-head deformation needs a
validated mapping through the actual transforms, not just identical XYZ
deltas or independently normalized preview meshes.

## UVs and vertex streams

The `face` atlas is not a portrait: it contains a frontal face, a side
region, hair/scalp, an eye, teeth/mouth and an ear in separate regions.
The existing face matcher crops the front region from `(0, 100, 136,
256)`; that crop is not a complete texture-editing template.

The existing experimental VIF surface decoder recovers positions,
UV pairs, triangle-strip restarts and reused output vertices for all
479 high and 27 individual low face streams. In the three overlay
examples, plotting `(packed_uv - 32768) / 32` in 256 x 256 pixel
coordinates places facial, ear and other triangle islands over plausible
corresponding atlas regions for both high and low faces. This is strong
offline evidence for that mapping, not a complete proof of the runtime
UV conversion, wrap/clamp behavior or animation. Some packed U values
exceed the nominal one-atlas range; the review image uses modulo for
display and skips seam-crossing edges. A production exporter must resolve
the runtime texture transform and seam behavior rather than silently
clamping or assuming this display convention.

The mesh stream uses VIF batches with packed V3-8/V4-8 normal-like data,
V2-16 UVs and V4-16 positions/output addresses. Metadata describes
strip starts and vertex copies, including previous-batch reuse. The
positions are quantized **local** values; scene scale, bias and runtime
transforms matter. A useful interchange must preserve per-corner UV and
normal seams, orientation, duplicate positions and original vertex
identity; raw OBJ positions alone are not game-space coordinates.

The current hair encoder is **not a general face encoder**. For example,
PID 5's high face has 48 VIF batches and 771 extra metadata qwords before
the copy lists; PID 22's high face has 40 batches and 791 extra qwords.
In the sampled VU program those records participate in processing and
blending transform matrices. Their precise per-vertex meaning, rig,
weights and facial animation are not fully decoded. The current surface
exporter can reconstruct a static triangle/UV approximation, but drops
this metadata; the hair writer emits a simpler stream. Round-tripping
only triangles and UVs would therefore **not** demonstrate a safe
animated face replacement.

An in-memory position-only probe on PID 22's original high face changed
one packed X value from 32767 to 32799 without rewriting the surrounding
VIF data. The decoder reported two affected output slots due to reuse;
all 1,644 reconstructed triangles, UVs and normals remained unchanged.
Only two decoded scene bytes changed, so the existing metadata was
preserved. The scene recompressed into its original 35,136-byte span with
its original 16-byte scratch and decoded exactly. This establishes that a
small position edit is structurally possible, **not** that it looks right
or animates correctly in game. Duplicate seam vertices, normals, animation
transforms and larger or topology-changing edits remain unresolved.

The surface decoder can also trace each output vertex to its original
VIF position payload offset, following previous-batch copies. A read-only
census checked all 479 inventoried high faces and 27 individual low faces:
all 1,101,859 decoded slots matched their source bytes; 516,539 slots reused
an earlier source position. This identifies where a position edit must be
made without rebuilding copy lists.

The VU1 program at `0x22..0x49` and `0x104..0x171` also identifies
per-batch transform groups preceding the copy lists. Each group gives a
matrix address, the first fresh-vertex input address, a vertex count and
zero or more sequential blend records. Each blend names another matrix and
two fixed-point values; the VU converts them with `ITOF15` and blends matrix
components. `face_transform_metadata.py` maps these records to each original
position and then to copied output slots. It validates packet coverage and
refuses unsupported records; the position writer checks the resulting
bindings before and after each edit.

All 506 inventoried high and own-low face scenes passed that check: 585,320
fresh positions, of which 250,864 have one or two blend records; all
1,101,859 output slots had a binding. The observed matrix addresses were
71 through 239 in increments of seven. This is a structural mapping, not a
decoded skeleton: actual bone identities, transforms, facial expressions,
and in-game animation correctness remain unverified. In particular, changing
rest positions may cause skinning artifacts even if every binding is intact.
The experimental deformation report counts changed position sources by
blend-record count and lists their primary matrix addresses; these are
diagnostics, not decoded bone names or an animation test. In the Bretzel
probe, 432 of 700 changed sources have at least one blend record, spread
over 170 distinct binding signatures.

The experimental `native_face_geometry.py` API edits those position bytes
only, rejects conflicting values for copied output slots, and verifies that
the UVs, output topology and copy provenance survive. It recompresses the
individual scene with checked in-place decoding; other package chunks are
preserved. Offline +1-X probes round-tripped both home and away for PID 22
and 754 high heads and PID 5's individual low head. This is a structural
test only: it does not recalculate normals or validate skinning, scratch
allocation behavior, seams, animation, or game rendering. A changed package
may change size and **must not** be written at an old ISO offset without
archive repacking. No shared fallback scene is edited.

## Offline head preview

The experimental viewer requires Python and the project's existing Pillow and
NumPy dependencies, plus a WebGL-capable browser. For example:

```powershell
python scripts\preview_player_head.py --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --pid 22 --side h --out "C:\Temp\head-22"
```

Open `C:\Temp\head-22\index.html`. Drag to rotate, use the wheel to zoom,
and select high or low detail. The output directory must not already exist.
The exporter reads the ISO but never edits it. `--side a` selects away.
The viewer embeds its assets and works offline; the directory also contains
`high.obj`, `low.obj`, `materials.mtl` and texture PNGs for visualization
and mesh editing in Blender. OBJ geometry is **not** a native round trip.
High and low scenes are normalized independently for viewing; toggling
between them does not validate their relative scale, position or transition.

To see manual artwork, add `--workspace texture_workspace_ISO`. It resolves
the current face, neck and, where used, hair masters by their stable IDs,
including renamed files. It applies the workspace palette settings and native
texture quantization in memory, without changing the masters. It overlays all
selected masters on the supplied package even when that package came from a
modified ISO. It does not run roster or skin automation; a future build may
therefore differ. Use a new output directory to refresh after editing.

To inspect an independently modified native player package, add
`--asset "C:\path\to\modified-player.iff"`. This replaces the selected ISO
player package for the preview; the caller must select the matching PID and
side. The ISO still supplies the shared low-head fallback if the package has
no `lohead`. The page records the ISO path, package source and package
SHA-256. A compatible modified ISO can also be supplied directly, without
`--asset`; its archive must retain the supported Europe ISO structure and
size. The exporter is read-only and does not create edited game assets.

The preview draws face, neck and separate hair parts, but is deliberately not
an in-game renderer. It uses unskinned local vertices, approximate static
framing, normalized UVs with repeat wrapping, and unlit colors; normal,
lighting, runtime pose, animation and scene transforms are not reproduced.
Face and neck RGB are made opaque to retain meaningful color under zero
alpha; hair alpha is only approximated. Goggles and other details may
therefore look wrong. Headbands and roster-driven created-player appearance
are not rendered. Non-face UV interpretation can be toggled for research;
neither interpretation has been proven in game. Each LOD is independently
framed, so its relative game-space size and position are not measured.
Blender import and visual comparison against the game remain unverified.

## Experimental portrait fitting and donor ranking

`fit_player_face.py` accepts one portrait, including a non-frontal portrait
when the landmark detector can process it. It runs locally with the existing
InsightFace `buffalo_l` models, OpenCV, SciPy, NumPy and Pillow. It also
requires the existing `data/face_match/embeddings.npz` donor cache and the
compatible Europe ISO. The InsightFace code and model weights have different
licenses: review the [model license](https://github.com/deepinsight/insightface#license)
before use or distribution. No image is sent to a service by this workflow.
The detector rejects multiple plausible faces. It warns and ignores only weak,
small detections wholly inside a much larger, confident face, which can occur
as false detections of facial features.

```powershell
python scripts\fit_player_face.py --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --portrait "assets\PS_out\2002089.png" --out "C:\Temp\bretzel-face" --include-pid 754 --include-pid 232
```

Open `C:\Temp\bretzel-face\preview\index.html`. The output directory must be
new. It also contains `fitted_face.png`, `atlas_coverage.png`, a candidate
sheet, a portrait hair-mask diagnostic and `report.json`. The face atlas
retains the donor's alpha channel, including RGB under zero alpha. The preview
quantizes it with the native encoder; the source image, ISO, workspace and
roster are never changed. `preview_player_head.py --face PATH` can preview a
manually edited atlas. `--face` takes precedence over a workspace face master.

The existing ArcFace cache shortlists 12 candidates by default, then the
tool renders their actual high-face geometry and compares 106 normalized
landmarks. `--candidates N` changes the shortlist, `--include-pid N` adds a
specific donor, and `--select-pid N` selects and includes a specific donor.
This is not an exhaustive search, a guaranteed best likeness, or a league-wide
PID assignment. Reusing an already allocated PID affects every player using it.
Ranking also penalizes differences between an upper-quantile portrait skin
sample and the donor neck texture's Lab colour. This is a lighting-sensitive
heuristic, not a guarantee of matching skin colour, and uses the pristine
donor rather than the roster's final body textures.

When a known body is a better complexion reference than the photograph, pass
`--reference-pid N` to the fitter or prototype. Donor ranking then compares
pristine home-neck colours against that PID's pristine home neck; the report
records the PID, asset, neck colour and decoded RGB fingerprint. It does not
change the body's textures, guarantee a match, or account for later
skin-tone or workspace edits. The existing roster PID is not necessarily a
valid reference for a player's actual complexion; verify the reference instead
of applying it automatically. Omit the option to keep portrait-based ranking.

Hair gets a small default ranking weight from a **dark-pixel silhouette
heuristic**, not hairstyle recognition. Inspect `portrait_hair_mask.png`
and the candidate sheet: lighting, backgrounds, hats, light hair and unusual
poses can invalidate it. `--hair-weight 0` disables its influence.

For each visible high-face UV triangle, the fitter projects landmark-warped
portrait pixels back onto the native atlas, checks the approximate front depth,
matches low-frequency portrait colour towards the donor atlas, and feathers
the boundary. The donor atlas, not the portrait, is the colour reference:
arm and leg textures are not changed. This experiment reads the pristine
donor, not the generated skin-tone plan or workspace, so a later build with
different body colours must first establish the correct face-atlas reference
and precedence. The coverage PNG shows the final blend opacity.
Separate eye/teeth/mouth tiles are deliberately
preserved from the donor because the first projection experiment damaged the
eyes. The sides, hair and other uncovered pixels also remain donor artwork.
For tilted faces the renderer uses an approximate detector-derived pose;
occluded features and parts outside the reference remain unknown. A single
three-quarter image of a *rendered donor* was used as an offline pose probe;
real angled photos have not been independently validated.
Dark pixels above the eyebrows are attenuated to reduce projected hair on
the donor forehead, but this can also suppress genuine shadows.
Exact-alpha native palette quantization can introduce substantial face
speckling even when the unquantized atlas looks smooth.

An unseen 12-player offline review did not produce any confidently satisfactory
result under a strict likeness, colour-transition, lighting, hair and artifact
rubric. This small, subjective sample is not a population-wide quality
estimate. A wider projected-face edge fade preserved blue rim lighting on
Omog and did not resolve Ceesay's facial artifacts, so it was not adopted.
Relighting and palette experiments likewise remain unresolved; successful
generation alone must not be treated as evidence of in-game readiness.

For a review-only cleanup experiment, pass `--parser-model PATH` to either
`fit_player_face.py` or `prototype_player_face.py`. The supplied ONNX model
is checked against the SHA-256 recorded in `face_parsing.py`. Its predicted
face, eyebrow, eye, nose and lip regions restrict the portrait projection;
predicted hair, headwear and background are left as donor pixels. The
`portrait_face_mask.png` output shows the mask. Predictions can be wrong,
especially with unusual lighting or occlusions, and this does not remove
hair or headbands from donor geometry. Without a parser, the previous
photo-based behaviour remains the default.

Without prepared lighting, supplying the parser defaults to the feature-only atlas experiment; use
`--atlas-mode photo` to retain the earlier parser-masked photo transfer.
Feature-only mode replaces parsed portrait skin with a flat colour sampled
from the selected donor's pristine home neck and transfers parsed eyebrows,
eyes and lips. Nose shading is reduced to bounded fine detail; dark pixels
near the mouth are heuristically retained as facial hair. The landmark warp,
occlusion mask, atlas boundary feathering and native alpha preservation still
apply. `portrait_flat_features.png` and `portrait_features_mask.png` make the
input and selected features inspectable. Explicit `--atlas-mode features`
also requires `--parser-model`.

The parser has no beard class, so the mouth-constrained darkness heuristic can
miss hair or mistake shadows for hair. Feature colours and nose detail may
still contain lighting, and uncovered atlas regions retain the donor, including
hair and facial hair. Flat skin can look stylized and exact-alpha palette
quantization can still introduce artifacts. The neck reference is pristine, not
the final workspace/body colour. Inspect the decoded native preview and edit
`fitted_face.png` manually if necessary; to regenerate both experimental
packages and their preview after editing, run:

```powershell
python scripts\deform_player_face.py --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --pid PID --reconstruction "C:\Temp\face\reconstruction" --bfm "C:\Temp\3ddfa-bfm.pkl" --face "C:\Temp\face\texture\fitted_face.png" --embed-face --out "C:\Temp\face-edited"
```

The output directory must be new. This is still an offline experiment, not an
ISO installation or a guarantee of artifact-free or in-game results.

The verified model is the separately obtained
[face-parsing ResNet18 ONNX](https://huggingface.co/jbrownkramer/face-parsing/tree/4be031c61a22e801ab389ab9ccf954781772fd42)
from [yakhyo/face-parsing](https://github.com/yakhyo/face-parsing). Its code
and model card state MIT licensing, but the upstream training data
[CelebAMask-HQ](https://github.com/switchablenorms/CelebAMask-HQ#dataset-agreement)
restricts use to non-commercial research. Review applicable permissions
before using or distributing generated outputs. The model is not bundled or
downloaded by the pipeline.

**Review only:** skin seams, hairstyle, eyebrows, gaze and facial expression
may differ from the player; a low LOD can map the same atlas differently.
Quantization can add visible grain because this face format has only 256
palette entries and the encoder preserves native alpha exactly. It is not
validated against the game, and no generated atlas is automatically installed
into the workspace or ISO. A production path needs explicit human approval,
both player package sides, PID ownership, skin-automation precedence and
fresh-load/LOD checks.

## Optional Marigold lighting preparation

[`portrait_lighting.py`](../scripts/portrait_lighting.py) adds a separate,
local-only preprocessing step. It combines Marigold IID lighting with IID
appearance/material estimates, but **does not paste generated albedo over the
face**. Bounded positive gains remove local shading from the original pixels
in linear light. This keeps original eyes, lips, pores and facial hair rather
than trusting a generative model to redraw them.

The semantic parser limits correction to the face, with weaker correction
on eyes, brows and lips to protect highlights and expression. Upper-face
landmarks and material similarity select reliable skin for calibration and
later colour matching; the material prediction is **not a semantic beard mask**.

Simple shading division over-brightened Drescher's eyes and temple in the
first real test. Instead, the preprocessor fits nonnegative per-channel scales
to `original_linear ~= diffuse_scale * albedo * shading + residual_scale * residual`
on material-consistent skin. It then forms effective illumination
`diffuse_scale * shading + residual_scale * residual / albedo`, smooths its log,
and applies bounded multiplicative correction to the original pixels.
The up-to-scale residual is therefore **calibrated from the portrait**, never
blindly subtracted; no generated face pixels replace the original.
Fit error and gain saturation are reported, with warnings for poor fits.
This empirical image-formation fit is not a guarantee of correct decomposition
or of recovering clipped shadows/highlights. It cannot establish absolute
complexion.

The optional inference dependencies are separate from the normal face workflow.
For example, from a Python environment that already runs the existing face
tools, create an isolated environment:

```powershell
python -m venv --system-site-packages C:\Temp\marigold-env
C:\Temp\marigold-env\Scripts\python.exe -m pip install "diffusers==0.35.2" "transformers==4.57.3" "accelerate>=1,<2" "huggingface_hub>=0.34,<1" "safetensors>=0.4" "numpy<2.3"
C:\Temp\marigold-env\Scripts\hf.exe download prs-eth/marigold-iid-lighting-v1-1 --revision 08c3930bb641abf786ba44ce92547507ebefbc16 --include "*.json" "*.txt" "*.fp16.safetensors" --local-dir C:\Temp\marigold-lighting
C:\Temp\marigold-env\Scripts\hf.exe download prs-eth/marigold-iid-appearance-v1-1 --revision e7280a0a0fc5a0df0b36050882b3d8b77da22fd9 --include "*.json" "*.txt" "*.fp16.safetensors" --local-dir C:\Temp\marigold-appearance
```

These are explicit public weight downloads, not portrait uploads. Inference
uses only local safetensors and checks target ordering, prediction spaces and
material channels. Reports record the model files' hashes, seed, steps and
resolution. CPU uses float32, loading the fp16 checkpoint weights; CUDA is an
explicit alternative, not a requirement. AMD acceleration is not implemented.
The models use **CreativeML Open RAIL++-M**, not the diffusers code license;
review the [lighting model](https://huggingface.co/prs-eth/marigold-iid-lighting-v1-1),
[appearance model](https://huggingface.co/prs-eth/marigold-iid-appearance-v1-1)
and the parser's separate restrictions before use/distribution.

```powershell
C:\Temp\marigold-env\Scripts\python.exe scripts\portrait_lighting.py --portrait assets\PS_out\2003169.png --lighting-model C:\Temp\marigold-lighting --appearance-model C:\Temp\marigold-appearance --parser-model C:\Temp\face-parsing-resnet18.onnx --device cpu --out C:\Temp\drescher-lighting
```

The default is four steps, resolution 768 and seed zero. Original portraits
are never overwritten. Preparation exports:

- `original.png`, `corrected.png`: composited original and corrected pixels.
- `shading.png`: editable RGB **linear-data** shading, not display-gamma RGB.
- `albedo.png`, `residual.png`: editable linear-data RGB maps from the lighting
  model, used with shading in the nonnegative calibration. These are not
  replacement face textures.
- `skin_weight.png`: editable final material-guided skin confidence; values
  above 0.5 define reliable skin, excluding facial hair/features where possible.
- `correction_weight.png`: editable soft correction strength; zero keeps
  original pixels, one applies full bounded correction.
- `roughness.png`, `metallicity.png`: raw material diagnostics used to generate
  the initial skin confidence. Editing these alone does not regenerate
  `skin_weight.png`; edit that final mask directly.
- `lighting_albedo.png`, `appearance_albedo.png`, `lighting_residual.png`:
  display-gamma diagnostic previews, plus a fingerprinted report. Edit the
  linear-data maps above to change correction, not these previews.

All map PNGs store direct 0..1 samples at 16 bits; edited 8-bit maps are also
accepted. Use an editor that preserves linear-data values when editing shading.
To recompute correction from edited shading/confidence/strength maps without
loading models, write to a **new** folder:

```powershell
python scripts\portrait_lighting.py --portrait assets\PS_out\2003169.png --maps C:\Temp\drescher-lighting --out C:\Temp\drescher-lighting-edited
```

Alternatively, manually clean `corrected.png` in place. Fitting warns about
that edit and records its actual current hash. The preparation must still
match the original portrait's hash and dimensions.

Pass `--prepared-portrait C:\Temp\drescher-lighting` and the existing
`--parser-model` to either the fitter or the full prototype. This selects
`--atlas-mode hybrid`: corrected pixels are matched to the selected pristine
donor neck using positive linear-light gains, then landmark-warped and
feathered into the atlas. Unlike additive gamma-RGB offsets, this does not
crush dark facial detail to negative values before clipping. It never tints
the donor's arm/neck textures. Gain limits still require visual review.

Detection, identity embeddings, hair comparison and 3D reconstruction always
use the **original** portrait. Preparation affects atlas pixels and the
complexion estimate for donor ranking only. It is forwarded through safe-donor
retries and fingerprinted in fit/prototype reports. Without preparation, the
existing feature/photo defaults remain unchanged; hybrid requires preparation
and a parser. No complexion labels, nationality-based assumptions, production
ISO installation or animation modifications are introduced.

This remains an offline experiment: model errors, uncovered donor artwork,
expressions and exact-alpha palette quantization can still produce artifacts.
Inspect the decoded native preview, not just the corrected photograph.

### Verified preparation and preview probe

The pinned models were run locally on CPU for Drescher, Binapfl, Ceesay and
Hildebrandt (flatter-lit control), at resolution 768/four steps/seed zero.
Preparation took approximately 181..194 seconds per portrait with four CPU
threads on the development machine; this is not a general performance promise.
Donors were fixed to PIDs 497, 401, 655 and 981 respectively for comparison,
not selected automatically in this probe.

Drescher completed the full preparation-to-prototype workflow. The other
three reused original, hash-verified reconstructions, then fitted and encoded
new atlases. All eight decoded home/away packages retained exact native face
alpha, unchanged arm/neck resources and byte-identical high-head scene data
to the previous reconstruction-based previews. Protected eye/teeth/mouth
atlas tiles were unchanged before quantization. No ISO was modified.

The calibrated correction reduced Drescher's broad lighting and avoided the
first attempt's temple/eye over-brightening. Fine beard detail survived, but
nose/eye shadows, donor boundaries and native palette grain remain. Binapfl
also retains some feature contrast. Ceesay's intrinsic fit triggered the
explicit poor-fit warning (maximum channel RMSE 0.0644 in linear light);
colour matching avoided subtractive clipping, but the smile and native
artifacts remain unacceptable. Hildebrandt retains the original features,
with relatively little lighting correction needed.

Strongly covered atlas RGB RMSE after native encoding was approximately
9.58, 7.25, 8.65 and 7.13 out of 255 respectively. These are encoding errors,
not likeness scores or evidence that the final heads are satisfactory.
The model-free rerender of Drescher's actual 16-bit maps differed by at most
one 8-bit channel value from inference-time correction. A no-preparation
Ceesay feature-mode regression reproduced the prior atlas, coverage, face
mask and flat-feature portrait pixel-for-pixel. The 53 focused preprocessing,
parsing, fitting, prototype, reconstruction and deformation tests passed;
Pylance syntax/signature requests timed out, so editor verification is not
claimed.

This validates an optional editable preprocessing foundation, **not** the
90%-satisfactory quality target, production integration or facial animation.

### Direct albedo with restored eyes (optional experiment)

Cached Marigold albedo can replace corrected photograph pixels for atlas
projection. This intentionally trades fine photographic detail for smoother
native palette encoding; the default remains the corrected-photo preparation.
No new inference is needed:

```powershell
python scripts\portrait_lighting.py --portrait assets\PS_out\2003169.png --maps C:\Temp\drescher-lighting --parser-model C:\Temp\face-parsing-resnet18.onnx --albedo lighting --out C:\Temp\drescher-albedo
```

Use `--albedo appearance` to compare the other model. `--maps` must point to a
full lighting preparation containing cached maps, not another reduced albedo
experiment folder. The lighting variant reads the 16-bit **linear** `albedo.png`;
appearance reads the cached **sRGB** `appearance_albedo.png`, without applying
another gamma encoding. Each run requires a new output folder.

The original portrait supplies eye landmarks and semantic eye masks. Small,
feathered eye patches are restored from that photograph, locally colour-matched
to albedo skin with positive linear-light gains and highlight rolloff. This
restores visible eye detail, **not** hidden anatomy or new gaze; source lighting
can remain inside the patches. If a nearly closed eye lacks a semantic eye
mask, original-photo dense landmarks may bound its visible eyelid instead.
This route requires a usable contour intersecting parsed skin/eye pixels,
excludes hair/headwear/background and emits a warning plus provenance.
Unusable contours or missing reliable surrounding skin still fail explicitly
rather than silently accepting empty eyes. This allowed the Chase Johnson
holdout to complete without synthesizing an open eye.

Outputs include `source_albedo.png`, editable `corrected.png`,
`eye_restore_mask.png`, `skin_weight.png` and hashed provenance in `report.json`.
Pass this new folder to the existing fitter/prototype `--prepared-portrait`
option. Original photographs still drive landmarks, identity embeddings, hair
comparison and mesh reconstruction. Donor colour matching and protected
eye/teeth/mouth atlas tiles remain unchanged; arm/neck textures are not tinted.

Both variants were fitted to the same four fixed donors and original
reconstructions as the corrected-photo probe. Native encoding RGB RMSE
(out of 255) on the intersection of strongly covered pixels for all three
variants was:

| Portrait | Corrected photo | Lighting albedo | Appearance albedo |
|---|---:|---:|---:|
| Drescher | 9.58 | 6.51 | 6.46 |
| Binapfl | 7.26 | 4.60 | 3.95 |
| Ceesay | 8.65 | 5.53 | 5.81 |
| Hildebrandt | 7.13 | 6.00 | 4.74 |

High-frequency encoding residual RMSE was 15..46% lower across the eight
albedo heads. This measures the decoded-minus-master RGB error after removing
its Gaussian-blurred component (sigma 1), on the same common masks; it is
not a likeness score or a universal perceptual grain metric. All sixteen
new home/away packages retained exact face alpha, original arm/neck resources
and byte-identical reconstructed high-head scene data. The CLI reproduced the
verified lighting-albedo image exactly, and all 55 focused tests passed.

Decoded previews are smoother and have less baked-in shadow, but nose, lips
and facial hair can become washed out. Neither model is universally best.
Donor forehead seams, hairstyle mismatch, smiles and animation remain
unresolved; these results do not establish in-game readiness or the broader
90%-satisfactory target. Existing unprepared face-pipeline defaults and ISO
build behaviour are unchanged.

### Albedo-guided material-detail recovery and forehead coverage

Add `--detail-strength 0.8` to the albedo preparation command to recover lips,
eyebrows and material-supported facial hair from the **prepared photograph**.
The default is zero, preserving the direct-albedo experiment. Strength must
be in 0..1 and requires `--albedo`. This is not a whole-face photo blend:

- Reliable parsed skin estimates a smooth, per-channel log illumination ratio
  between albedo and photograph. A weak global skin prior regularizes sparse
  support inside a dense beard; positive gains are bounded to 1/4..4.
- Parsed lips, mouth and eyebrows receive locally relit photograph detail.
  Beard recovery additionally requires lower-face skin, material disagreement
  with plain skin and a dark feature in the generated albedo. A dark portrait
  shadow alone does not qualify as beard.
- Feature masks are feathered. Pixels outside them remain exactly albedo
  pixels before the separate original-eye restoration.
- `detail_restore_mask.png` and the illumination/mask parameters are recorded
  in the hashed preparation report. Fine grain or residual lighting can return
  inside recovered features; generated material classification can be wrong.

The old projection only extrapolates a short strip above the brows. This left
upper donor forehead artwork exposed, explaining the conspicuous horizontal
boundary even with clean albedo. Optional `--full-forehead` on the fitter or
prototype instead pairs nine parsed skin-boundary anchors in eye-aligned
coordinates. Skin rays stop at hair/headwear rather than sampling through it.
Occluded columns are reported and stay conservative; fewer than three visible
columns fail explicitly. This option requires the parser and is forwarded
through donor retries. The original photograph still supplies all landmarks
and reconstruction inputs.

A controlled four-player ablation separately encoded detail-only,
forehead-only and combined heads, holding donor, reconstructed geometry,
native alpha and body resources fixed. At strength 0.8, the combined variant
restored visible lip/brow/beard detail. Mean low-frequency Lab gradient on
the *old* forehead transition band fell approximately 44..66% relative to
direct albedo. This diagnostic uses sigma-2 smoothed decoded front renders,
a fixed donor-skin forehead ROI and the previous 4..96% coverage band.
It measures that former boundary, not all possible new seams: whole-forehead
95th-percentile gradients still increased for Drescher and Hildebrandt near
the hairline. Side-face donor transitions also remain visible.

Across the same four heads, high-frequency native encoding error remained
approximately 14..25% below corrected-photo transfer, but generally increased
over direct albedo as real feature detail was recovered. These diagnostics
do not establish likeness or artifact-free output. Both options remain
experimental and disabled by default.

### Face-priority native palettes and twelve-player hybrid review

Smooth master atlases can still become blotchy after native encoding: donor
hair and other atlas regions compete with the projected face for the same
palette. Optional `--prioritize-face` on the prototype passes its current
`atlas_coverage.png` to the native encoder, including after donor retries.
Combine it with `--prepared-portrait` and `--full-forehead` for the reviewed
hybrid. A standalone existing reconstruction can use:

```powershell
python scripts\deform_player_face.py --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --pid 497 --reconstruction C:\Temp\drescher\reconstruction --bfm C:\Temp\3ddfa-bfm.pkl --face C:\Temp\drescher\texture\fitted_face.png --embed-face --face-priority C:\Temp\drescher\texture\atlas_coverage.png --out C:\Temp\drescher-priority
```

The priority mask must be nonempty greyscale at native atlas dimensions.
Palette fitting weights range from 1 outside the mask to 8 at full coverage;
BOX-resized masks also weight every regenerated mip. Exact-alpha groups,
transparent RGB and the existing palette budget are preserved. Missing masks,
wrong dimensions and use without face embedding fail explicitly. All options
remain off by default; unweighted encoding is unchanged.

This redistributes error rather than providing extra colours. RGB fidelity
outside the projected face decreases, including donor hair and the separate
native eye/mouth tiles. Protected tiles remain exact in the **unquantized
master**, not necessarily in decoded RGB. The report records the mask hash,
maximum weight and priority-weighted encoding error. Arm/neck resources are
not recoloured.

After four-player tuning, eight additional fixed-donor cases compared
calibrated photo transfer, direct lighting albedo and the strength-0.8
detail/full-forehead hybrid. The twelve final heads then used the production
all-mip priority encoder. Common strongly covered pixel masks gave:

| Portrait | Photo RGB RMSE | Direct albedo | Hybrid, uniform palette | Hybrid, face priority |
|---|---:|---:|---:|---:|
| Drescher | 9.60 | 6.52 | 7.69 | 6.47 |
| Binapfl | 7.26 | 4.60 | 5.25 | 4.24 |
| Ceesay | 8.65 | 5.53 | 6.07 | 5.03 |
| Hildebrandt | 7.13 | 6.00 | 5.88 | 4.30 |
| Omog | 9.46 | 6.34 | 6.88 | 5.20 |
| Prospere II | 6.91 | 5.10 | 5.92 | 5.04 |
| Buehner | 3.57 | 2.42 | 2.36 | 1.69 |
| Chase Johnson | 5.68 | 3.71 | 3.73 | 2.89 |
| McClain | 4.81 | 3.65 | 3.64 | 2.90 |
| Kiehlneker | 5.47 | 3.42 | 3.62 | 2.70 |
| Anthony | 8.40 | 7.00 | 7.59 | 6.09 |
| Zipser | 8.48 | 6.31 | 6.92 | 5.72 |

Face priority reduced RGB error approximately 15..28% relative to the same
hybrid with uniform allocation. Outside-projection RGB RMSE instead rose
from approximately 0.85..2.44 to 1.68..3.41. Final high-frequency encoding
residual error was 20..46% lower than photo transfer across all twelve and
lower than direct albedo in ten of twelve, despite recovered feature detail.
The former forehead-band gradient fell approximately 54..64% on the four
development cases relative to direct albedo. These remain encoding and
boundary diagnostics, not likeness scores or proof that all seams are gone.

Visual review confirms cleaner forehead coverage and better lip/brow/beard
definition than direct albedo in useful cases. Omog still fails donor
hairstyle/complexion matching; Kiehlneker retains patchy donor-side regions,
McClain has small dark mouth/chin marks, and Prospere II's lip colour needs
review. Strong smiles and unsuitable donor hair remain separate limitations.
Screened harmonic boundary colour matching reintroduced donor highlights;
donor-skin flattening/regularization added patches or little benefit. Neither
alternative was adopted.

All 24 final home/away packages retained exact base face alpha, unchanged
non-face resources and byte-identical prior reconstructed high-head scenes.
A fresh command-line preparation and complete original-photo prototype
reproduced both reviewed Drescher packages byte for byte. All 72 focused
tests passed. No ISO was modified or installed; low LOD, normals and facial
animation remain unvalidated. This is an optional preview-quality improvement,
not achievement of the broader 90%-satisfactory or game-ready target.

## Created hairstyle graft investigation

An offline geometry-only probe aligned head-5 created hairstyles 5 and 22 to
PID 754 by isotropic X-width scaling and trimmed nearest-vertex translation.
The created face samples' median nearest-vertex distances to the NBA face
were approximately 1.99% of NBA head width, with 90th percentiles around
5.4%. The aligned hair silhouettes appeared roughly head-shaped from the
front and side. These are **raw local-space vertex distances**, not accurate
surface clearance, game-space coordinates, a proof of matching hairlines or
a rendered/game test. Hair can intersect the scalp, and PID 754 already has
hair on its face surface/atlas.

The tested created `hair04_mat` and `hair21_mat` streams each use eight
batches with no extra pre-copy metadata qwords; the sampled NBA PID 776
separate `hair` stream has six such qwords across eight batches. Created
styles bind named `hairXX_mat` materials to a generated `hair` texture;
the NBA path's material/texture binding, scene scale and transforms cannot
be assumed equivalent. A graft therefore needs explicit part/material and
texture binding, alignment and scalp clearance, removal or replacement of
existing hair, a suitable low LOD, and separate runtime testing. The existing
created-hair encoder cannot be treated as a general NBA mesh writer.

The donor census found separate hair mesh parts on only 12 of 479 high NBA
heads; many other hairstyles are integrated into the face surface or atlas.
Curating interchangeable *whole donor heads* is feasible for previews, but
swapping just their hair is not generally a texture-only operation. No NBA
hair graft or hairstyle swap has been installed or tested in game.

## Single-photo 3D reconstruction experiment

`scripts/reconstruct_player_face.py` is a separate experiment using the
official [3DDFA_V2](https://github.com/cleardusk/3DDFA_V2) 120x120 ONNX
regressor and its Basel-derived 3D morphable model, rather than DECA. It
estimates face shape and expression from one photo on CPU, producing a new
38,365-vertex, 76,073-triangle face surface. Unlike the landmark fitter, it
does not reuse a donor's facial geometry. The regressor's input resolution
limits fine detail; depth and occluded areas are estimates, not measurements.

The browser preview and `face.obj` use the reconstructed shape in frontal
model coordinates, with the original portrait projected onto it through the
estimated camera. The resulting appearance is most informative near the
photo's viewing angle; profile textures stretch and can contain background.
It is **not a complete head**: the output has no scalp/back, usable hair,
separate eyes, neck, animation data, native topology or game material setup.
The mouth may have a visible gap. Expression is whatever the model estimates
from the portrait, not an animation-ready neutral expression. A 3DMM mesh
cannot simply replace an animated NBA scene or shared low-LOD scene.

The Bretzel portrait was tested locally and displayed in the interactive
viewer from the front and an oblique angle. This confirms a viewable mesh,
not likeness accuracy or game compatibility. A synthetic angled donor rendering
is also used as an integration probe; it showed obvious texture streaks on
the occluded side and does not establish accuracy on real three-quarter
images. Further work needs robust neutral-shape and donor-space
registration, preserving native facial animation/eye placement, hair/scalp and
neck attachment, UV baking and hidden-surface completion, polycount/LOD
conversion, native serialization, and in-game evaluation.

For reproducibility, obtain the four **official** assets separately (not
included in this repository):

* [MobileNet 3DDFA_V2 ONNX](https://drive.google.com/file/d/1YpO1KfXvJHRmCBkErNa62dHm-CUjsoIk/view)
* [bfm_noneck_v3.pkl](https://github.com/cleardusk/3DDFA_V2/blob/master/configs/bfm_noneck_v3.pkl)
* [tri.pkl](https://github.com/cleardusk/3DDFA_V2/blob/master/configs/tri.pkl)
* [param_mean_std_62d_120x120.pkl](https://github.com/cleardusk/3DDFA_V2/blob/master/configs/param_mean_std_62d_120x120.pkl)

The script checks the exact upstream Git blob hashes of the pickle files and
restricts their deserialization to NumPy array constructors. The tested ONNX
SHA-256 was `1c0a8acd50db28987773324a9b2b816361468e3aa13cb6b212c911b889e08c3e`;
the script checks and records that hash too. As with all model
files, obtain them from a trusted source. The upstream code is MIT-licensed;
that alone does **not** establish permission to redistribute or commercially
use its pretrained weights or Basel-derived model. Check their separate
terms before use or distribution. InsightFace's own model restrictions
also apply to the face detector.

Example, after placing the four files in `C:\Models\3ddfa`:

```powershell
python scripts\reconstruct_player_face.py --portrait assets\PS_out\2002089.png --out C:\Temp\bretzel-3ddfa --onnx C:\Models\3ddfa\mb1_120x120.onnx --bfm C:\Models\3ddfa\bfm_noneck_v3.pkl --tri C:\Models\3ddfa\tri.pkl --params C:\Models\3ddfa\param_mean_std_62d_120x120.pkl
```

The output directory must be new. Open `index.html` or import `face.obj` into
Blender with its adjacent material and image. `report.json` records input and
model hashes, bounding box, and mesh counts. This experiment does not modify
the ISO, any roster, player assets or texture workspace.

### Transferring reconstructed shape to donor topology

`deform_player_face.py` takes a freshly generated, fingerprinted 3DDFA
reconstruction and aligns its 68 landmark coordinates to an automatically
detected donor-head rendering. A regularized smooth displacement moves
visible native high-face vertices toward the model's landmark positions;
depth is sampled from the aligned reconstructed triangles, with landmark
interpolation where the surface has no coverage. Dense fitting fades around
the eyes to avoid disrupting their separate geometry and outside the
reconstruction boundary, and hidden vertices remain untouched. The report
records coverage and depth errors on the fully fitted sample, not the
quality of the entire profile. Output slots that reuse a VIF source must agree; the original
topology, UVs and other VIF bytes remain intact. The upstream 3DMM keypoint
table contains one landmark whose Z references a different vertex than X/Y;
the importer preserves its actual component indices rather than assuming
each triplet belongs to one vertex.

```powershell
python scripts\deform_player_face.py --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --pid 754 --reconstruction C:\Temp\bretzel-3ddfa --bfm C:\Models\3ddfa\bfm_noneck_v3.pkl --face C:\Temp\bretzel-face\fitted_face.png --out C:\Temp\bretzel-donor-mesh
```

The output is **standalone experimental home and away packages** and a home
browser preview. The tool refuses mismatched original high-head scenes.
`--face` normally supplies a previously fitted atlas only to the preview.
Add `--embed-face` to encode it into both experimental packages and preview
the resulting encoded home texture. The atlas must match each package's
dimensions and alpha exactly. Encoding preserves zero-alpha RGB where
possible, refines the palette within each exact-alpha group, reports
quantization error, and checks decoded readback. For the Bretzel probe,
visible RGB RMSE fell from 7.80 to 6.62 on the 0–255 scale with exact PS2
alpha; that is an encoding metric, not a visual quality guarantee. This does
not modify the ISO or workspace; skin-tone automation and workspace edits
are not combined with this experiment and need an explicit precedence before
any build integration. For a Bretzel/PID-754 probe, 1,259 output slots changed and maximum
displacement was 1,248 native units (5.3% of the 23,665-unit face extent).
The result was visually inspected in the offline viewer, not in the game.
The low view remains the original fallback; separate eyes, normals,
hair/scalp, neck and animation were not adapted. Eye, mouth and landmark
correspondence and the assumed local-space depth scale remain approximations.
The denser deformation may increase animation artifacts; preserving binding
metadata does not establish that it is safe in motion.
No quality threshold, production installation or animation compatibility is
established by successful serialization.

### One-command offline experiment

The review-only pipeline runs reconstruction, donor ranking and atlas
fitting, shape transfer and both-side texture embedding from a single
portrait snapshot:

```powershell
python scripts\prototype_player_face.py --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --portrait assets\PS_out\2002089.png --out C:\Temp\bretzel-prototype --onnx C:\Models\3ddfa\mb1_120x120.onnx --bfm C:\Models\3ddfa\bfm_noneck_v3.pkl --tri C:\Models\3ddfa\tri.pkl --params C:\Models\3ddfa\param_mean_std_62d_120x120.pkl --select-pid 754
```

Omit `--select-pid` for automatic donor selection. This is a per-player
experiment, not a league-wide unique PID assignment. Open
`native\preview\index.html`; `report.json` identifies the packages and
limitations. The output directory must be new. A failed stage leaves its
partial output for inspection and does not produce a completion report.
For automatic selection, donors rejected by explicit deformation-safety
checks are tried in ranking order; `rejected_donors.json` records those
rejections, and later texture attempts have their own directories. An
explicitly selected PID is never replaced, and unrelated failures are not
retried. Exhaustion remains an error; the safety limits are not relaxed.
The result is not installed into an ISO or validated in game.

## Candidate pipeline and gates

1. **Texture-only baseline.** Edit the existing model-local face masters
   in `texture_workspace_ISO`, on both sides. Retain the native atlas
   layout and meaningful RGB even at zero alpha. The native encoder
   already quantizes with exact PS2 alpha and reports RGB error; skin
   automation may regenerate the same masters, so define precedence and
   preserve user artwork. Test eyes, teeth, facial hair, scalp, neck
   matching, both LODs and fresh model loads. This does not produce a new
   mesh or solve portrait-to-atlas authoring.
2. **Read-only mesh interchange.** Build a bounded exporter for donor
   high/low face and hair, with exact source/package fingerprints,
   part/material identities, coordinate transforms, UV seams, normals
   and native vertex provenance. Compare round-tripped topology and
   texture projections against native data. Do not claim skeletal or
   game-space fidelity until the transform and animation data are proven.
3. **Minimal geometry experiment.** Prefer changing positions in an
   existing donor's native stream while preserving topology, UVs,
   metadata, material, rig and untouched resources byte-for-byte. This
   still requires solving quantization, duplicate/copy references,
   deforming vertex semantics and safe recompression. Test one small,
   measurable deformation in an isolated ISO before arbitrary replacement.
4. **Per-player low geometry.** First test modifying a PID with an
   existing `lohead`; then independently test whether inserting one for a
   generic-low PID actually selects it without affecting other PIDs.
   Verify head/neck junction, both home/away sides, LOD transitions and
   memory budget. Do not modify the global fallback for a single person.
5. **General mesh replacement, later.** A topology-changing encoder
   requires a verified representation and writer for transform/weight
   metadata and any facial-animation relationships, plus normal/UV seams,
   all face/hair parts and compatible resource allocation. A safe export
   and import roundtrip, animated runtime comparison, and hardware budget
   come before any production integration.

Any writer must compose texture, skin and geometry edits against the
same decoded source before recompression, validate exact readback and
in-place scratch requirements, then combine **all original-coordinate
edits before archive relocation**. Larger disc allocation does not prove
PS2 RAM/VRAM safety. Existing repacking and merge constraints are in
[ArchiveRepacking.md](./ArchiveRepacking.md) and
[NativeTextureWorkflow.md](./NativeTextureWorkflow.md).

## Future consolidated review catalogue

When a controlled experimental ISO exists, review as one batch rather
than repeated handoffs:

1. Does a texture-only edit appear on both home and away, at close and
   distant LOD, without damaging eyes, mouth, hair or neck?
2. For a known `lohead` PID and a generic-low PID, are silhouette, UV
   alignment and identity acceptable across transitions and replays?
3. Does an untouched control PID remain unchanged, including one that
   originally shared image content? What happens for repeated uses of
   the edited PID?
4. For a geometry experiment, do blinking, mouth movement, head turns,
   accessories and hair stay attached without clipping or exploding?
5. Do created-model and standard-model players behave as intended, and
   do isolated fresh boots and actual PS2 hardware agree?

No experiment ISO was built for this research, and no new NBA face,
mesh, animation or hardware behavior has yet been visually certified.
