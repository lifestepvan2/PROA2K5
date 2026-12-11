# PCSX2 texture mapping (empirical method)

**Historical research only:** the replacement commands below are no longer
supported. Native ISO inspection and publication are implemented; use
[the native texture workflow](./NativeTextureWorkflow.md) and `python build.py`.
The original dump-key observations are retained as reverse-engineering evidence.

The [native logo investigation](./LogoISOFormat.md) identifies all 90 previously
blocked generated variants, including split floor logos and misleading material
names. Prefer its exact native sources and mesh/material context over the older
large-logo guesses below; the historical dump-family table is not a source map.

Texture keys cannot be derived from roster data, so they are measured: for each team the game is put on a
screen that shows the textures, a screenshot is taken, and the on-screen crops are matched against the
files PCSX2 dumps. The dump file name (`<hash1>-<hash2>-<family>.png`) is the replacement key; a PNG with
the same name in `replacements\` replaces the texture.

Folder: `%USERPROFILE%\Documents\PCSX2\textures\SLES-53022\{dumps,replacements}`.
PCSX2 settings: texture dumping and replacement on. A texture is dumped once per session and not while a
replacement with that key exists, so **scans need an empty `replacements\` and a fresh `dumps\`**
(rename the old one while PCSX2 is closed).

## Dump families
| family | size | content |
|---|---|---|
| `00001dd3` | 128x128 | includes player portraits, studio materials and arena artwork; portrait window (0,3)-(102,125) |
| `00001553` | 32x32 | small team logo (Start Game icons); visible window (4,5)-(28,27), drawn 80x62 px |
| `00002213` | 256x256 | large logos (not mapped yet) |

## Procedure
1. Load the roster, go to Team Select (left = slot 15, right = slot 9 after loading), save state slot 1 (F1).
2. `python scripts/texture_scan_run.py -9 -8 ... 20` (about 1 min per team). For each k: F3, pad to the right
   slot, R1 (k>0) or L1 (k<0) |k| times, Cross, wait for the Start Game screen, screenshot to `docs/_scans/k<k>.png`.
   Right team slot = 9 + k; the left team (slot 15) is on every screen. PCSX2 must stay in the foreground.
   Icons and logos are keyed by **NBA slot**, not by ProA team, so this scan is done once (slots 0-29 are covered)
   and stays valid when the ProA team order changes (`data/team_slots.csv`). The k9-k20 scans were taken with a
   slightly different window position (`ICON_BOX_NEW` in `build_team_icons.py`).
3. `python scripts/build_texture_map.py` (legacy, superseded by `record_faces.csv`, see below) matched the starter
   faces -> `data/texture_map/starter_faces.csv` (stale; keyed by the old slot order).
4. `python scripts/build_team_icons.py` -> `data/texture_map/team_icons.csv` (30 slots, 30 unique keys, scores 0.90-0.99).
5. `python scripts/gen_replacements.py` writes the replacement PNGs (ProA headshots from `assets/PS_out`
   by `proa_id`, logos from `nba2k_editor/assets/<38+ProA index>.png` placed on the icon of the NBA slot the team
   occupies) into `replacements\`. Files that an earlier run wrote but the current one no longer needs are removed
   (state in `pipeline_managed.json`). F10 reloads textures.

Matching scores are 0.88-0.98 for the right dump and clearly lower for others; the matchers print shared keys
and low scores. Matching must run after the scans because PCSX2 writes dump files with a delay.

## All 792 player records (exact, no per-team scrolling)
The original scan predated the native archive decoder and exact-pixel catalogue.
Hashing/compression no longer prevents static matching: the portrait collection
(archive hash `35cb8d72`, 822 TXTRs) has numeric names that cross-check against PID.
Exact aliases and exceptional shared/PID-conflicting images are recorded by the
native audit. The historical live injection scan measured the link directly:
the Start Game screen draws the faces of the team's *starter pointers* (team record +0x90), so writing 10 arbitrary
player-record pointers there shows 10 arbitrary faces.

1. Empty `replacements\` (dumps are only written for keys without a replacement), refresh `docs/ps2_ram_base.txt`
   (`python scripts/full_scan_ps2_base.py`, changes every launch), open Start Game for slot 15 vs 9.
2. `python scripts/face_scan_inject.py 0 792` (80 batches, ~31 s each) -> `docs/_faces/b<first>.png`.
   Writes use `fast_scan.write_ps2_ram` (WriteProcessMemory); PINE writes fail.
3. `python scripts/build_record_faces.py` -> `data/texture_map/record_faces.csv` (record, key, score, runner_up, shared).
   `texture_scan.normalize()` warps screenshots of other window sizes into the 1934x1039 reference frame.

Record classes: 0-394 = players of NBA teams 0-29; 395-574 = legend-team-only players (teams 32-49);
578-791 and a few others = unreferenced create-a-player dummies, all sharing one silhouette texture.
Ten NBA records share the same placeholder portrait (39, 94, 95, 119, 121, 161, 171, 208, 226, 329), five more share a
second generic face (122, 172, 242, 315, 342), and some NBA players share their face with a legend duplicate
(e.g. Iverson 0 / 529 / 554). A replacement PNG replaces the texture for every user of the key.

`build_roster.py` therefore only places ProA players on records with a unique key, a match score >= 0.87 and no
legend-team reference (335 records). A ProA team first uses the qualifying records of its own NBA slot (final
mapping: ProA teams on slots 12-29, `data/team_slots.csv`); missing records are borrowed from the donor teams on
slots 0-11, which shrink. Legend and conference teams stay untouched, so historic
players keep their faces. The current `gen_replacements.py` follows the final PID,
not the record alone, and reports conflicts when players share one PID.

### Corrected legend portrait mappings

Six low-confidence scan results in `record_faces.csv` have been replaced by
exact original-RGBA matches against the native portrait bundle `35cb8d72`.
The numeric native texture name identifies the original PID:

| Record | PID | Correct PCSX2 portrait key |
|---|---|---|
| 410 | 748 | `164bebcc4de8967-d5c2bfb826b84647-00001dd3` |
| 411 / 551 | 741 | `9c86d006c1f1b0a2-157f6bc8ed58d1b3-00001dd3` |
| 412 / 556 | 743 | `f8ef0624c7989496-8683e3d78830770-00001dd3` |
| 413 | 746 | `9835a3333eda9340-593cef344f00fd67-00001dd3` |
| 417 | 751 | `44cadc642762365a-3e89bdb35563e34c-00001dd3` |
| 469 | 1146 | `434b5fd294c6ef9f-e9c0d872188da4b4-00001dd3` |

Corrected rows use score `1.0` and runner-up `0.0` to denote exact native
verification rather than screenshot similarity. Duplicate records retain their
scan scores and have updated shared counts. Re-running the historical screenshot
matcher would overwrite these corrections; preserve them or reverify against the
native bundle before using its output.

The false mappings included `scstudio.iff` material `m_monitor`, consumed by
`pLogo_floor` (the red ESPN floor logo), and `m_shiny_black`, consumed by wall
meshes. Others pointed to Atlanta arena artwork, a generic `nophoto` texture,
or an unverified dump. Running `gen_replacements.py` with the corrected map
retires its old owned keys and writes portraits only to the corrected targets.

Legend PIDs can have rendered rather than photographic native portraits.
They still accept ordinary PCSX2 replacement PNGs; no special replacement
handling is needed for the verified targets. A missing ProA headshot leaves the
native portrait visible: for example, PID 1146 is Chris Mullin's rendered face,
currently assigned to Kazakevicius. His cached source is only a silhouette and
`assets/PS_out/2005245.png` is absent. Supply a real headshot at that path and
rerun the generator to replace it; do not crop the silhouette as a photograph.

## Team logos
The 32x32 icons are zoomed crops of the full logos, so a multi-scale `cv2.matchTemplate` of each icon finds the
full-size logo textures (`logo_refs.csv`: 18 ProA + 12 donor reference frames, picked by eye). `build_logo_map.py`
(about 5 minutes) then matches every dump against those references: mode A = the dump is a window of the reference
frame (cropped/partial logos, different sizes), mode B = the reference sits inside the dump (signs). Raw matches are
noisy (number strips, faces), so `gen_logo_replacements.ACCEPT` filters on score, MAE, content fraction and window
size; 108 ProA variants pass (after a home game per ProA team was dumped) and were reviewed visually. 128x128 variants
live in the face family `00001dd3` (pre-game banner), so that family is matched too. Pistons (the default home team =
Falcons) has two references: the PISTONS ball (Team Select) and the horse logo (banner, `a252ef5c...-00002213`).
Incremental runs: `build_logo_map.py --since "YYYY-MM-DD HH:MM"` or `--families "00002213,00001993"` match only part of
the dumps and merge into the csv (quote the family list). The ProA logo is fitted into the reference's content box and
cut to each variant's window. Alpha is written in PS2 range 0..128. The content threshold scales with the reference's
own content (thin logos such as Rockets/Wizards), and score >= 0.75 adds the right halves of split logos (Lakers).

PCSX2 only dumps textures without a replacement, once per process: to see what is still unreplaced, restart PCSX2 with
an empty `dumps` folder (the in-memory set is not reset by F10 or by moving files), replay, then merge the folder back.

## Texture workspace (PCSX2 preview)
`python scripts/texture_workspace.py sync` now reads the native masters in `texture_workspace_ISO`, not the legacy
`texture_workspace`. It exact-matches each native master and its stored mip digests to the PCSX2 dumps, then writes
only changed, unambiguous images to `replacements\`. This is a visual preview path only; it does not compile or patch
an ISO. Run with `--dry-run` first, then press F10 in PCSX2 to reload. `--fit stretch|contain|cover` controls fitting
when the source and dump aspect ratios differ.

The preview uses `_pcsx2_preview_state.json` in the ISO workspace to track only files it created. It removes an
owned replacement when the native image is restored, and preserves unowned files, externally changed replacements,
and pipeline-managed keys. If multiple native sources map to one dump key but produce different results, that key is
reported as a mapping conflict and is not written. Native masters without an exact dump match are not previewed.

`python scripts/texture_workspace.py export` remains available for the old `texture_workspace` dump mirror and its
legacy labels. `sync` no longer reads that mirror, so editing or exporting there will not affect the native preview.
PCSX2 must be unpaused (Space) for a reload to take effect on screen.

### Uniform LODs and duplicates (`scripts/uniform_lods.py`, `data/uniform_lods/`)
### Uniform LODs and duplicates (`scripts/uniform_labels.py`, file names in `texture_workspace/uniforms/`)
Uniform textures exist at five resolutions: 512x256 (families `2253`/`2254`) and the LODs 256x128 (`1e13`), 128x64 (`19d3`), 64x32 (`1593`),
32x16 (`1153`), 16x8 (`0d13`). The LODs are mip levels of the 512x256 originals (all levels share the middle hash of the dump key);
some originals exist 2-3 times as visually identical duplicates (NCC > 0.995 at 128x64). The 256x256 cloth textures (family `2213`) have only duplicates.

The legacy exporter used `ROLE__LABEL__RES__ID.png` names (`MASTER`, `COPY`, `LOD`) to record inheritance; current
preview sync ignores those roles and maps native originals and their stored mip digests directly to dump keys.
Legacy `uniform_labels.py adopt` uses image matching (`uniform_lods.analyse`) to organize old exports; those file
names do not establish native texture ownership. `data/uniform_lods/labels_snapshot.csv` remains the tracked copy
of the legacy names.
Full step-by-step: [JerseyTextureWorkflow.md](./JerseyTextureWorkflow.md).

## In-game player models: pid -> face / arm / neck

The link was found by reading the live RAM (no ID-stamp scaling needed; `head_probe_obs.csv` holds the 17 user observations
used to verify it: all 10 faces and 7 necks match).

- Every loaded player model has a file object named `p<ID><h|a>.iff` (UTF-16; `h` = home team, `a` = away team) with a pointer to
  the head `SCNE` at `+0xBC`. **ID = u16 at player record +4** (a second copy at +6). It identifies the *person* (629 distinct
  values in 792 records), not the record. ProA records inherit the pid of the NBA slot they replace, so the face asset belongs to
  the original NBA player of that slot.
- From the head `SCNE`, walk the `prev` pointers (offset 0): `TXTR` objects `neck`, `arm`, (a second `SCNE` for the body/hair,
  skip it), `face` and sometimes `hair`. `TXTR`: `+0xC` magic, `+0x10` name ptr (UTF-16), `+0x14` data header; header `+0x18`
  pixel pointer, `+0x2C/+0x2E` width/height. Faces 256x256, arms 128x128, necks 128x64, hair 64x64.
- Pixels are linear PSMT8 followed by a 1 KB CSM1-swizzled palette (index swizzle `i ^ ((((i>>3)&1)^((i>>4)&1))*0x18)`); the RGBA
  words equal the dump PNGs exactly, so a texture is matched to its dump key by an exact pixel compare (`txtr_match.py`).
- Faces are unique per pid. **Necks and arms often have identical image content across models**
  (about 200 neck and 90 arm images for the original 270-pid scan), so a PCSX2
  replacement affects every model using the same texture key. This is not an immutable
  model link: each inspected player ISO asset contains its own arm and neck TXTR
  resources, which can be edited independently (see the model-local experiment below).
- 24 models are loaded per game (12 per team). Rematch does not reload them; a real game start (Team Select -> Start -> Start Game
  -> Cross) re-reads the team structs. The ISO holds the assets hashed/compressed, so the mapping cannot be read statically.

Tools: `scripts/live_players.py` (read RAM now, merge into `data/texture_map/pid_textures.csv`), `scripts/face_load_scan.py`
(automated: loads savestate slot 2 = Team Select of team slot 28 (home) vs 16 (away), writes 12 record pointers + 5 starters into both
team structs (`TEAM_BASE + team*0x124`, roster ptrs at +0, starters at +0x90), starts the game, waits for the models, reads them
back; ~12 batches cover all 269 ProA pids; `--retry` re-loads pids whose face/neck has no dump, as starters). Only textures that PCSX2
has dumped can be matched; some faces never got dumped even when loaded on court (needs a close-up or more play).
`txtr_inventory.py` lists all TXTRs in RAM, `ram_dump.py ADDR LEN` hexdumps RAM, `head_ram_probe.py` finds a PNG's palette window.

## Casting ProA players with existing NBA models (pid swap)

Overwriting the pid (u16 at record +4/+6) makes the game load that NBA player's model (face, neck, arm textures; verified with
`scripts/pid_swap_test.py`). Name, number and ratings still come from the record. Only pids of NBA-team records (team slot < 39 in
`data/nba_defaults/players_unknown.csv`) are safe; higher slots are staff/placeholder models.

1. `face_load_scan.py --faces` saves every NBA pid's face/neck/arm texture from RAM to `data/face_match/faces/` (untracked, ~50 MB).
2. `face_embed.py` embeds ProA headshots (`assets/PS_out`) and those face textures (ArcFace `buffalo_l`, insightface).
3. `face_match.py` assigns each ProA player an NBA face model by ArcFace similarity plus skin lightness. The photo lightness is
   calibrated onto the texture lightness scale with the fixed curve `SKIN_CAL` (a per-photo-set percentile mapping wrongly darkened
   pale players). Every player gets a distinct pid league-wide (single Hungarian solve; `--w-skin` weights the lightness, default
   2.0), because the lineup headshot is keyed by pid. Only ~137 NBA faces are light but ~180 ProA players are, so the shortfall is
   covered by the **light reserve** (item 7): extra pids whose face is recoloured light. Writes **`data/face_match/proa_pid_map.csv`**, the single editable
   file: `pid` = automatic match, `override_pid` = manual pick (never written by the script, wins in `build_roster.py`).
   Players already in the file keep their pid on later runs (season updates only match new players); `--rematch` redoes all
   automatic matches and keeps overrides. Review via the contact sheets in `docs/_face_sheets/` (one per team, git-ignored); don't
   open them in a viewer that steals focus while PCSX2 automation runs.
4. `build_roster.py` writes the pid into both record fields (`player_map.csv` gets a `pid` column); unknown pids abort the build,
   players without a map entry keep the model of their record (reported in `report.md`).
5. **Lineup headshots follow the pid, not the record.** `gen_replacements.py` therefore writes each ProA headshot to the portrait
   key(s) of the NBA record that originally had the player's pid (`pid_keys()`). Consequence: a pid shared by players of different
   teams shows only the best player's headshot in the lineup portrait (`gen_replacements.py` lists these as CONFLICT), which is
   why face_match never reuses a pid. Pids whose portrait texture is shared with other pids (generic placeholders) are excluded
   from the candidates.
6. **Legs follow the record, not the pid.** The in-game textures `legs00`-`legs05` (128x128, one per skin tone; dump keys
   `17f9af64509fc471-<mid>-00001dd3`, mid = `3f1c16ddd47b1c3c, 30e4d3ebd8b48e10, 2d706d2a3649c572, 39f932e44379311f,
   1c94ddc2e789addf, 99b5644de059ce43` for tone 0..5, darkest to lightest) are not part of the `p<ID>h.iff` model. The tone is
   the record byte **+0x69** (6 values over all NBA records; the mean arm colour of the pid's arm texture is a function of it,
   r=0.985). A cast player kept the tone of the record he was written into, giving e.g. a white face with dark legs.
   `build_roster.py` now copies +0x69 from the NBA record that owns the pid (`load_skin_tones()`). Found by scanning RAM for
   TXTR names (the six `legsNN` objects all alias one pixel buffer that the engine fills per draw) and matching the structure of
   the dumped 128x128 textures against it.
7. **Light reserve (recoloured faces).** Arms are baked into the `p<ID>h.iff` model, so a pid's arm class cannot be chosen
   freely by a roster-only edit; arm image content is shared by pids of a skin class, and the class equals the record tone +0x69 exactly
   (tone 5: 95 pids, 3: 63+9, 2: 55, 1: 34, 0: 8). `skin_brighten.py` therefore *reserves* the largest tone-3 arm class
   (82 pids, key `bf7f58d465c440ee-1619018f767b405a-00001dd3`): its arm texture is replaced by the pixels of the tone-5 arm, its
   legs use tone 5 (`load_skin_tones()`), and each reserved pid's face and neck can be recoloured light per player.
   - `skin_brighten.py scan` writes `data/texture_map/pid_skin_keys.csv` (pid -> face/neck/arm dump key by RGB md5 of the RAM
     saves; the reserve is usable only with a unique face key and a neck not shared with another face: 53 of 82 pids, 23
     were never dumped, so `face_load_scan --retry` can grow the pool). `embed` writes `data/face_match/bright.npz`
     (ArcFace + lightness of every usable reserved face recoloured to a reference light tone).
   - Recolour: Lab shift of the skin pixels (median cheek tone -> light target, `skin_ab()` gives matching a/b), weighted by a
     smoothed skin mask, so hair, brows, eyes and stubble stay dark and the structure is unchanged; highlights are compressed.
   - `face_match.py` treats these as extra light candidates (`skin_target` column in `proa_pid_map.csv` holds the lightness the
     recolour aims at); `gen_skin_replacements.py` writes the recoloured face/neck PNGs (dump alpha kept) and the light arm into
     `replacements\` (pipeline-managed keys, pruned when no longer needed).
   - Side effect: classic/historic teams that still use reserved NBA models show dark faces with light arms.
   - The 9 pids of the second tone-3 arm class (`303a37...`) are left unchanged.

New roster/season: run `build_roster.py` (writes `player_map.csv`), `face_embed.py`, `face_match.py`, review, `build_roster.py` again,
then `gen_skin_replacements.py`. After new face dumps: `skin_brighten.py scan` and `embed`, then `face_match.py --rematch`.

### Model-local arm/neck ISO substitution (verified experiment)

The production workflow now uses `Skin Tone` in `data/overrides.xlsx` / the
generated workbook: 0/blank is automatic, 1..6 is lightest..darkest.
`face_match.py --iso-source ...` prepares `data/face_match/skin_tone_plan.json`:
same PID/face geometry, matching arm/neck donors on both sides, and a donor-neck
Lab-targeted face palette (indices and alpha unchanged). `build_roster.py`
applies `+0x69 = 6 - value` only after a roster-bound plan exists.
`update_season.py` passes that recipe into the **same** ISO publication as
lettering, courts and the stats-year anchor, then optionally writes the card.
Active overrides without both ISO options are refused.

The planner excludes donors whose keys collide with legacy light-reserve PNGs;
legacy face/neck generation skips manual-tone players and prunes old managed
output. By default, original fixed resource spans/scratch limits are preserved:
compression failure tries another safe donor in the requested bucket, then aborts
explicitly if none fits. `update_season.py --repack-archive` instead enables
lossless growth during both face matching and final compilation; its arm, neck
and face edits are pooled with other mods inside the existing archive extents.
This keeps donor pixels, target geometry and face indices/alpha intact. The saved
plan requires a matching repacking build; no donor asset is globally recoloured.
The roster's leg selector remains independent of the model-local arm TXTR.
Without repacking, some PIDs cannot fit every bucket; use a different face PID or
0 rather than a mismatched leg-only override. Cached/manual face choices are not
silently changed to make a donor fit. Resetting to automatic needs an explicit
CSV 0 and a fresh combined build from the pristine source.
See [Manual complexion workflow](SeasonUpdateWorkflow.md#manual-complexion-workflow).

`scripts/player_texture_iso.py` copies another model's arm and/or neck **pixel
indices and palette** into a selected PID's own `p<ID>h.iff` and `p<ID>a.iff`
resources. It does not change the PID or select a different face/model.

```powershell
# Read-only plan and fixed-span compression verification:
python scripts\player_texture_iso.py "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --pid 235 --donor 922

# Independent arm and neck resources, both home and away, into a NEW ISO:
python scripts\player_texture_iso.py "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --pid 235 --donor 922 --part arm --part neck --out "<new test ISO path>"
```

Default `--part` is `arm`; `--part neck` alone also works. The source must be the
verified pristine Europe ISO and is opened read-only. Publication uses the existing
full-source/full-output hashing and atomic new-copy helper; existing outputs are
never overwritten. A `.player-textures.json` manifest records per-resource hashes.
Archive entries, chunk headers, resource offsets, descriptors, face textures and
scene geometry remain unchanged. No ELF change means PCSX2's game CRC is unchanged.

Format: player assets contain 32-byte resource headers and independently compressed
`TXTR`/`SCNE` bodies. Arm TXTRs verified here have 96 system bytes and 17,408 video
bytes (128x128 PSMT8 indices plus a 1 KB palette); neck TXTRs have 112 system bytes
and 9,216 video bytes (128x64 plus palette). Tagged pointers inside the decoded
TXTR locate its name and descriptor. Donor video bytes replace only the selected
target's decoded video tail using bounded VC-LZ rebuilding, preserving all target
system bytes and existing in-place decoder scratch limits. Other texture sizes or
unsafe compression growth are rejected, not truncated.

**Live proof, 2026-11-10:** PID 235 (Samaki Walker) and control PID 359 originally
have byte-identical arm images. Substituting donor PID 922's lighter arm into PID
235 loaded correctly while PID 359 retained its original darker arm. A second
fresh asset load substituted both arm and neck and verified **18 exact resource
comparisons**: face/arm/neck for target, control and donor on **both home and away
sides**. Target faces remained original; target arms/necks matched the donor;
all control/donor resources remained original. These are simultaneous loaded-model
checks, not just offline decoding. The loader did not force the original sharing
back together. Test PCSX2 used a separate data directory, disabled memory cards and
disabled all texture replacements; original cards, settings and savestates were
not written. The test emulator was closed afterward.

Limitations and implications:

- The change applies to **every use of the target PID**, not individually to two
  roster players sharing that PID. Unique face-casting PIDs remain necessary.
- Legs still use roster byte `+0x69` independently. This experiment set the target
  legs to the light tone only in isolated RAM. The tool does not update the roster
  or recolour the face automatically.
- New image content changes texture keys. Existing same-key PCSX2 replacements
  may still affect donor-identical content. Production integration must update
  skin-key inventories and reconcile the light-reserve replacement generator.
- This is a standalone pristine-ISO experiment, not yet integrated with combined
  lettering/court/year builds or the `Skin Tone` workbook/override schema.
- Fixed spans are a real constraint: copying a more complex arm into a smaller
  compressed resource can fail. The encoder reports the required/available bytes;
  archive relocation or larger resource budgets have not been implemented.
- Model-local tattoo images are now a plausible extension: modify the selected
  model's arm image while preserving its UV layout and other resources. Custom PNG
  import, palette quantization, tattoo placement and a live tattoo test are **not**
  implemented by this donor-copy experiment.
- Load the assets afresh after booting the new ISO. Loading a state with already
  loaded player models reuses old assets and does not test the ISO edit.

## Labelling textures by home team (arena_props, uniform_parts, loading tiles, courts)

Method: **per-home-team live scan**. `scripts/arena_scan.py scan <slots>` loads a game with each NBA team as HOME (the right-hand team on Team Select; slot at PS2 `0x801908`), with an empty dump folder and a fresh PCSX2 process (a texture is dumped only once per process), and records which dump keys appear. Evidence is in `data/texture_labels/home_scan/slot*.txt` and `home_scan_summary.csv` (`arena_scan.py report`). `restore` repairs the dump folder if a scan is interrupted.
Attribution: 1 team -> that team; 2-4 -> `A+B`; 5 or more -> `various`. 7,632 of 8,975 keys belong to exactly one team.

Pipeline: `arena_scan.py scan/report` -> `texture_workspace.py export` -> `label_textures.py build` (adds rows to `data/texture_labels/labels.csv`, never overwrites; hand labels from `visual_labels.csv`) -> `texture_workspace.py export` (renames/regroups to `<Team>_<group>_<WxH>__<token>.png`; uniform-family textures are named `ROLE__LABEL__RES__ID.png` by `uniform_labels.py adopt`, see `JerseyTextureWorkflow.md`). Edit `labels.csv` to correct a label, then re-run `export`.

Caveats: the away team is fixed to Magic in the savestate, so Magic-away items appear in every run and are labelled `various`; late slots (Warriors) under-captured loading tiles (labelled visually, source `visual`); items never seen in any scan keep their old names.

## Court rendering investigation (2026-11-08)

Initially captured EE RAM and a four-field GS trace from the paused Falcons/Pistons
replay read-only. Subsequent user-approved probes changed one four-byte colour word
at a time and restored/read back its exact original bytes. No controller navigation,
ISO changes or emulator setting changes occurred during those probes. The later
all-arena scan below used controller navigation and temporary fast-forward.

The live court graphics match **`s021.iff`**, archive record 2365, ISO offset
`0x17A90800`, size 1,202,144 bytes in the pristine Europe ISO. Its court `SCNE` chunk
starts at bundle `+0xB6AA0`: compressed body 286,672 bytes, decoded system 116,480
bytes (`0x1C700`) and video 504,320 bytes. Embedded GS texture descriptors are not
ordinary named `TXTR` objects, explaining why the initial live texture-name inventory
missed these sources.

Offsets below are relative to that **decoded court SCNE body**, not the compressed
ISO bytes:

| Source | Descriptor | Pixel/video start | Verified representation |
|---|---|---|---|
| `floor_stuff_vcSwShader2` | `0x490` | `0x48700` | 64x32 PSMT4 horizontal white stripe: 256 opaque base pixels, 1,792 transparent pixels; 16-entry RGBA CLUT at `0x48C70` |
| `lines1` | `0x4C8` | `0x48CB0` | 64x64 PSMT8 diagonal line segment with antialiased alpha |
| `lines5` | `0x500` | `0x4A620` | 256x256 PSMT8 red filled-circle texture with transparent exterior and antialiased edge |
| `test_lines1` | `0x5A8` | `0x8C620` | 64x64 PSMT8 short curved white segment |
| `test_lines3` | `0x5E0` | `0x8DF90` | 64x64 PSMT8 short near-horizontal white segment |

Court geometry stretches/positions these masks; there is no single full-court line
image. Material records are 0x60 bytes for the verified shader records: the
self-relative name pointer is at `+0x08`, packed RGBA at `+0x58`, and the
self-relative GS-descriptor pointer at `+0x5C`. `lines1`, `lines5`, `test_lines1`
and `test_lines3` have white RGBA controls in both the source and captured RAM.

The **true out-of-bounds apron is reddish-brown**, not the blue area seen inside
the court in the initial camera view. A later sideline camera view exposed this
misattribution. Its base colour comes from material **`vcSwShader4`**, record
`0x6E0`, packed RGBA at decoded **`0x738`**: `(126,52,40,255)`, RGB `#7E3428`.
The material's texture pointer at `0x73C` is zero; it does not supply its colour
through an editable texture CLUT. This is separate from the red key/circle source
below.

The red-circle base predominantly samples logical palette index 10,
RGBA `(110, 0, 0, 128)`. That entry is at decoded `0x5E7A8`. The complete
90,112-byte packed video transfer matches the ISO scene and captured RAM, not just
a repeated-colour prefix. GS alpha 128 is full opacity: the circle interior is
not uniformly translucent. Its draw uses texture modulation and normal alpha
blending, with vertex alpha 128.

Approved live probes confirmed:

| Source edit | Visible result | Restoration |
|---|---|---|
| Red-circle CLUT index 10: `(110,0,0,128)` to `(0,110,110,128)` | Both the rectangular red key and free-throw circles turned cyan; 335,957 pixels passed the red-to-cyan change test | Exact original four bytes verified through host RAM and PINE |
| `floor_stuff_vcSwShader2` material RGBA at decoded `0xA38`: white to green | Selected straight lane/boundary lines and short markings turned green (35,397 pixels); curved lines stayed white | Exact original four bytes verified |
| `lines1` material RGBA at decoded `0x8B8`: white to green | A small diagonal/far-court line segment changed (156 pixels); not every curved marking | Exact original four bytes verified |
| `floor_stuff_vcSwShader5` material RGBA at decoded `0x798`: grey to green | No visible recolouring of the blue in-bounds region previously misidentified as out-of-bounds | Exact original four bytes verified |
| `vcSwShader4` material RGBA at decoded `0x738`: `(126,52,40,255)` to `(0,126,0,255)` | The true reddish-brown sideline/baseline apron turned green; in-bounds hardwood and white markings retained their colours | Exact original four bytes verified through host RAM and PINE |

Final PINE reads confirmed all five original source words. Comparing the initial four-probe restored
viewport with the first probe's baseline found no pixel differing by more than 20
RGB levels; mean absolute RGB difference was 0.025 levels, consistent with minor
rendering variation rather than a changed pose or retained recolouring.
The later sideline probe changed 406,717 pixels under a brown-to-green test.
A clear apron sample had median RGB `(131,51,28)` before, `(0,130,0)` during the
probe, and `(131,51,28)` after restoration. Alpha was preserved at 255.
That probe captured only the unobstructed game region because Windows refused
foreground focus transfer; no controller input or camera navigation was used.

The red texture is therefore reused for both filled circles and the rectangular
key, rather than being a separate complete key image. Other palette entries still
control antialiasing/mips: changing only the dominant entry is a diagnostic, not a
finished recolouring algorithm. White line colour controls are material RGBA,
distinct from the paint CLUT.

There is also subsequent wood-textured geometry with normal alpha blending:
vertex alpha 34, texture alpha 0..125, giving effective GS alpha 0..33 after
modulation. A separate additive lighting pass uses a shared 32x32 greyscale spot
texture and red/blue vertex tints. That spot's pixel and CLUT transfers match the
first arena `SCNE` chunk exactly. These additional passes must be considered when
explaining visible grain/reflections; the earlier red/blue vertex-tint observation
alone does not identify the base paint controls.

The out-of-bounds colour control is now confirmed. Its grain and reflections
remain visible after the material-colour change, consistent with the separate
wood/light passes rather than a baked reddish hardwood texture.

The blue **in-bounds lane/zone** is also confirmed, but uses a third representation:
**packed vertex RGBA in the court scene's `paint` mesh, modulated by material RGB**,
rather than a CLUT. Its plain-paint material is index 14, **`trophy`**, record
`0xBC0`, RGBA at **`0xC18`**: `(26,100,206,191)`. For example, multiplying source
vertex `(52,78,128,128)` by that material and truncating after division by 255
gives `(5,30,103,95)`, exactly present in the captured GS trace.
The mesh name pointer at decoded `0xDC0` resolves to `paint`; its
two-part table pointer at `0xDEC` resolves to `0x1BC70`, and its VIF data starts
at `0x1BCC0`. The complete source stream matches captured EE RAM at `0x18A1300`.
The two VIF `UNPACK V4-8` commands are `0x6E04412B` at `0x1BD04` and
`0x6E0441E1` at `0x1BDA8`; each supplies four RGBA vertices:

| Lane end | Decoded RGBA offsets | Original RGBA values, in stream order |
|---|---|---|
| Positive court Z | `0x1BD08`, `0x1BD0C`, `0x1BD10`, `0x1BD14` | `(52,78,128,128)`, `(17,31,81,128)`, `(0,0,95,128)`, `(0,0,0,95)` |
| Negative court Z | `0x1BDAC`, `0x1BDB0`, `0x1BDB4`, `0x1BDB8` | `(43,80,128,128)`, `(27,30,44,128)`, `(0,44,128,128)`, `(9,36,74,95)` |

The corresponding position streams at `0x1BD3C` and `0x1BDE0` describe mirrored
lane rectangles: X approximately -242..242, Z approximately 852..1436 or
-1436..-852, Y zero. Source colours already vary by corner; the rendered zone
also receives lighting, wood and reflection passes. There is no single original
blue hex colour that describes all of it.

An approved single-word probe at decoded **`0x1BDB4`**, captured EE
`0x18A13F4`, changed `(0,44,128,128)` to `(0,128,0,128)`. The visible blue zone
shifted toward green with interpolation toward the unchanged corners; 462,783
pixels gained more than 10 green levels and lost more than 10 blue levels.
Red paint, white lines, wood grain and reflections remained. Exact original bytes
were restored and independently verified through host RAM and PINE. The opposite
lane's first-vertex probe produced no visible change in this close-up; its source
assignment follows the matching mirrored geometry, not a separate visual proof.
A main-arena blue vertex probe also produced no visible change and is not the
zone control. Do not label the separate blue lighting tint as base paint.

### Court-colour tool design readiness

The verified court needs three bounded edit types: material RGB, CLUT RGB and
vertex RGBA. Use **one line colour per court**; separate line-component controls
are not required. For overwritten plain zone paint, normalize all relevant vertex
RGBA to **`(128,128,128,128)`**, then apply the requested colour through material
RGB while preserving material alpha. Packed VIF `V4-5` uses **`0xC210`** for the
same neutral RGBA; Pistons' `V4-8` uses four bytes per vertex.

Normalizing vertex alpha is intentional: retaining the Pistons' original
95-versus-128 alpha corners would retain an authored blending gradient even after
RGB normalization. This removes authored corner colour/opacity variation, not
lighting, wood grain or reflections. Preserve all other alpha, positions,
topology, descriptors, texture indices and mip pixels. One-word probes establish
ownership, not a finished whole-zone recolouring.

Read-only rebuilding experiments changed all eight lane RGB values to green,
then combined those edits with the apron RGB change. Both round-tripped exactly
inside the original court SCNE's 286,672-byte stored span and 16-byte scratch
limit using the existing bounded VC-LZ rebuilder; each used 286,660 bytes.
Only the requested RGB bytes differed after decoding. These are feasibility
checks, not an ISO patch or proof that every colour combination fits.

### All thirty home-arena sources

The completed inventory is [court_sources.csv](../data/texture_map/court_sources.csv)
(thirty-row overview) and [court_sources.json](../data/texture_map/court_sources.json)
(source hashes, decoded edit offsets, material uses, logical-to-physical CLUT entry
offsets, vertex streams, live provenance and compression diagnostics).
It is tied to pristine Europe ISO SHA256
`4cdad2339dbe2828b440ca222f869f234b15c0321c8dcdeac016a30b10678fb7`.
NBA roster slots are **not** a contiguous arena-file sequence:

| Slot | NBA team | Arena | Slot | NBA team | Arena |
|---|---|---|---|---|---|
| 0 | 76ers | s000 | 15 | Lakers | s015 |
| 1 | Blazers | s028 | 16 | Magic | s016 |
| 2 | Bobcats | s031 | 17 | Mavericks | s017 |
| 3 | Bucks | s001 | 18 | Nets | s018 |
| 4 | Bulls | s003 | 19 | Nuggets | s019 |
| 5 | Cavaliers | s004 | 20 | Pacers | s020 |
| 6 | Celtics | s005 | 21 | Pistons | s021 |
| 7 | Clippers | s006 | 22 | Raptors | s022 |
| 8 | Grizzlies | s008 | 23 | Rockets | s023 |
| 9 | Hawks | s009 | 24 | Sonics | s024 |
| 10 | Heat | s010 | 25 | Spurs | s025 |
| 11 | Hornets | s011 | 26 | Suns | s026 |
| 12 | Jazz | s012 | 27 | T'Wolves | s027 |
| 13 | Kings | s013 | 28 | Warriors | s029 |
| 14 | Knicks | s014 | 29 | Wizards | s002 |

All thirty selections were loaded and matched to original decoded scene streams
at consistent, independently validated live RAM bases. Slots 0..4 matched 13..15
complete geometry streams; slots 5..29 additionally matched the **entire video
buffer**. This stronger guard was added after shared line geometry initially
produced false-positive candidates for Cavaliers. Team-to-file attribution is
live-verified; individual colour roles outside Pistons are structurally inferred
from mesh ownership and decoded mask shapes, not thirty sets of live colour probes.
The original slot-1 state **and its backup** were restored byte-for-byte, slot 1
was reloaded to BG away / 76ers home, and fast-forward was switched off.

Each arena has one court `floor` SCNE and meshes named `floor`, `centerlogo`,
`lines` and `paint`, but their order, materials and paint layers differ.
Resolve arrays rather than searching shader names:

| Array | Count field | Tagged pointer field | Record stride |
|---|---|---|---|
| GS descriptors | `0x54` | `0x58` | `0x38` |
| Materials | `0x5C` | `0x60` | `0x60` |
| Meshes | `0x6C` | `0x70` | `0x70` |

A tagged pointer resolves as `field_offset + signed_i32(value) - 1`; the low bit
must be set. The material pointer addresses **record +0x10**, not record start.
Mesh `+0x40` points to its name, `+0x68` gives part count and `+0x6C` points to
the part array. Parts have **`0x18` stride**: stream pointer at `+0`, byte length
at `+4`, material index at `+8`. Material index 0 can have unused/garbage name
fields despite valid colour/texture fields; do not require its name to resolve.

Thin masks include coloured palettes: changing only material tint cannot replace
their baked RGB. Recolour their CLUT RGB and neutralize material RGB, preserving
alpha and excluding logos/filled masks. Filled paint masks can be full circles
or half-circle textures mirrored by geometry; both 76ers and Kings need the latter.
Plain paint predominantly uses packed `V4-5` vertex colours, with Pistons using
`V4-8`. The JSON separates these from textured paint/lettering overlays.

Two arena-specific implementation cases remain:

- **Hornets (`s011`)**: the apron is a separate 64x64 PSMT4 colour-band texture,
  not baked hardwood or a plain material RGB field. Its 16-entry CLUT starts at
  decoded `0x32340`, all original alpha 128. Base logical indices 0/15/7 supply
  teal/purple/gold bands; index 5 supplies a white stripe. Merge the coloured bands
  into the apron colour and map the white stripe to the common line colour.
  Recorded white-border weights reconstruct the mip palette; clamp only within
  the validated +/-0.01 quantization tolerance and preserve alpha.
- **Raptors (`s022`)**: material indices 2 (`apron64a`) and 3 (`key2_alphahack`)
  are shared by floor and paint parts. Independent apron/zone controls need
  explicit material alias handling; do not blindly edit a shared RGB field.

Combined representative palette/material/flat-vertex edits round-tripped inside
the original stored span and scratch limit for **29 of 30 courts**. Targeted
rechecks including the 76ers/Kings half-circles and Hornets apron interpolation
also passed. **Hawks (`s009`) refused safely**: 278,318 bytes required versus
278,304 available, a **14-byte overflow**. Scratch is arena-specific: 76ers and
Grizzlies use 144 bytes, Magic 2,448, and the other courts 16.
These are feasibility diagnostics, not certification of arbitrary RGB combinations.

At inventory completion, no production court workspace/ISO patcher had been
implemented and no ISO was modified. The implementation below now supplies safe role-aware
editing, linked Raptors controls, bounded compression/refusals, with remaining
fresh-boot published-ISO validation at both ends and multiple viewing distances.
General opacity authoring and geometry/line-shape edits remain out of scope.

### Implemented approximate team-colour profiles

The [team palettes workspace](../texture_workspace/team_palettes/README.md) now
combines team jersey/UI colours, all uniform lettering controls, and three court
colours in one `colours.json` per NBA slot. `lettering_workspace.py check/build`
prepares both lettering and court patches for a single verified ISO publication.
Court `mode=original` preserves the original scene; `mode=recolour` applies the
arena-specific primary/secondary/lines profile.

Raptors uses linked primary (material 2) and secondary (material 3) slots rather
than splitting materials. Neutral hardwood-overlay materials in other arenas are
preserved, while additional coloured outer bands share primary. Filled masks share
secondary, and separate logos/lettering are excluded.

The standard palette-replacement profile passed a representative three-colour
fixed-span edit on 29 arenas. Hawks instead uses a **reduced material-tint profile**:
original mask palettes and authored vertex colours/opacity remain unchanged;
primary/secondary edit material RGB and lines tints the existing line masks.
Originally coloured line segments retain their source hue influence.
Two three-colour presets fitted its original 278,304-byte allocation, each using
278,300 bytes. This is an explicit arena profile, not a silent fallback after a
failed build. Arbitrary colour combinations can still refuse safely.

Recoloured plain zones now additionally use **material alpha 255**, rather than
retaining the original material opacity. In Pistons, neutral vertex alpha 128
modulated by the original material alpha 191 produced GS alpha 95 (about 74% of
full opacity), explaining the lighter zone versus the filled circle with identical
RGB. Material alpha 255 gives GS alpha 128, matching the solid-circle interior's
opacity. Non-zone material alpha and all mask antialiasing alpha remain unchanged.
Raptors' shared floor/paint materials share this intentional opacity change.
Hawks' reduced profile continues preserving its original vertex/material alpha.
Wood/reflection/light passes can still prevent exact screen-colour equality.

Slot 016 additionally neutralizes the black RGB modulation in 66 verified VIF
`V4-5` colour spans (264 vertices): the free-throw arc in material 8 (`lines4`)
and two line batches in the paint mesh using material 5 (`lines2`). Palette
replacement alone cannot recolour black vertices. GS vertex alpha stays 128;
positions, UVs and mask antialiasing are unchanged. The source fingerprint and
original packed colours are checked before these fixed-span edits.

For slot 016, `court.primary="alpha"` now binds **both** outer floor parts to
hardwood material 14: decoded material references `0x1A6D0` (12 to 14) and
`0x1A6E8` (13 to 14). The second part includes the remaining baseline apron.
Both parts already contain authored UVs, which are retained along with their
vertex shading. Opaque primary settings and independent zone alpha are unchanged.
Fresh-boot visual confirmation of these additional slot 016 changes is pending.

Slot 024 (`s024.iff`) also supports independent apron and zone alpha. With
`court.mode="recolour"` and `court.primary="alpha"`, all three outer-floor parts
use native hardwood material 3: decoded bindings `0x1110` (0 to 3),
`0x1128` (1 to 3) and `0x1140` (2 to 3). This includes the neutral-coloured
outer surround, not just the green/yellow apron bands. All three parts already
have authored UVs; positions, UVs and vertex shading remain unchanged.
`court.secondary="alpha"` clears **both** plain zone materials, 17 and 18
(alpha bytes `0xD5B` and `0xDBB`), exposing the existing in-bounds hardwood.
Either setting can remain an opaque colour independently. Source/layout and
original material bindings are verified before editing. No manual texture
masters need changing. The current court colours passed all four colour/alpha
combinations within the original 364,064-byte body and 16-byte scratch allocation.
An isolated edited-wood test also passed native archive-repack composition with
identical texture pixels across all four combinations. All other 29 arenas
remained byte-identical to the previous implementation.
Fresh-boot visual confirmation remains pending.

Slot 024 draws its lighter midrange (inside the three-point arc, outside the
key) as paint-mesh part 0 with textured material 16 over the full-floor
hardwood (floor part 0, x ±778). `court.midrange="alpha"` hides it in either
court mode. Zeroing alpha alone is not enough: material word `+0x30` is
`0x80A8` (fixed opaque blend) on base floor materials and `0x44`
(source-alpha blend) on the zone overlays, so the edit sets material 16's word
to `0x44` (decoded `0xCE0`) and its alpha byte to 0 (`0xCFB`). Source digest,
white RGBA and the opaque blend word are verified first. With the current
primary/secondary alpha settings this passed the fixed span (364,049 of
364,064 bytes). Fresh-boot visual confirmation is pending.

Slot 029 (Bochum, `s002.iff`) supports independent apron and zone alpha in
`court.mode="recolour"`. `court.primary="alpha"` binds both outer-floor parts
to hardwood material 2: decoded bindings `0xFD0` (0 to 2) and `0xFE8`
(1 to 2). `court.secondary="alpha"` sets the separate zone material 16 alpha
byte at `0xC7B` to zero, exposing the existing hardwood underneath. The source
fingerprint and apron bindings are checked before editing. Both settings can
also be combined with ordinary RGB colours; lines and textured logos remain
separate. All four combinations passed fixed-span rebuilding with the stock
colours and white lines. In-game visual confirmation is pending.

Slot 025 (`s025.iff`) supports an optional `court.midrange` hex colour for the
floor between the three-point line and the key, independent of `court.mode`.
No stock material isolates that area. It cannot be authored as a recolour because
all floor geometry is one coplanar hardwood surface. `scripts/court_midrange.py`
therefore grows the decoded SCNE system area. It appends 0x40-aligned copies of
the material array (adding material 17, an untextured clone of apron material 9
with the requested RGB and alpha 255) and the mesh-1 part table (adding a fourth
part). It also appends a new native-format VIF strip stream covering both halves:
arc-to-baseline, outside the lane, excluding the paint.
Root `+28/+32` and mesh `+0x5C/+0x68/+0x6C` are rebased. Growth is padded to 128
bytes (25,088 bytes total; system 127,728 to 152,816, still below the largest
stock arena system). Video data is unchanged. The overlay is drawn after the
existing floor parts at equal depth, so the lines and logos from later decal
passes stay on top. The arc is tessellated as chords with at most 0.75 units of
sagitta, so a sliver under the painted arc line is left uncovered.
Growth changes the stored size, so midrange requires the season ISO
archive-repacking path. The fixed-span court path refuses it, and
`team_palettes` rejects it for any other slot. A full season `prepare` with a test
midrange passed archive capacity. Fresh-boot visual confirmation is pending,
including whether the wood shader overlay tints it like the apron.

Slot 025 also supports an optional `court.paint` hex colour for the key. The
stock key is a separate paint-mesh part using `key2alpha_hack` (material 15):
black with alpha 198, which still renders as hardwood in game. When `paint` is
set, the same builder adds another apron-clone material, part and strip stream
to the floor mesh. It covers the lane from the free-throw line to the baseline,
and its lane-edge and free-throw-line vertices are shared with the midrange grid.
Material 15's alpha is set to 0 and its RGB is kept. It is
removed from the `secondary` role and the vertex flattening, so it cannot cover
the overlay. `secondary` still recolours the filled free-throw circle texture.
Midrange and paint each add a material (17, then 18 when both are set) and a
floor part, in that order.

Slot 013 applies the same guarded correction to 16 black hash-mark colour spans
in material 12 (`lines4`), so they follow `court.lines`. Its filled free-throw
half-circles already share descriptor `0x678` and identical UVs. The two black
halves now use packed tint `0xC1AE`, matching their adjacent textured halves,
rather than black `0x8000`. Existing manually edited half-circle artwork therefore
appears on both halves without rewriting masters or changing UVs. With the stock
mask, both halves follow the secondary paint palette with the same authored tint.
Vertex alpha and mask antialiasing are retained; `court.mode="original"` is
unchanged. Fresh-boot visual confirmation of these slot 013 changes is pending.

The earlier 14-byte Hawks overflow is retained as evidence about full palette
replacement, not a blocker for this approximate profile. Fresh-boot visual
acceptance of the newly implemented production profiles remains outstanding.
Do not infer source ownership from workspace team labels or identical white masks.

Court video contains pre-swizzled GS data and CLUTs inside compressed `SCNE`
resources. Do not apply the lettering assumption that the final 1,024 bytes are
the palette. IMAGE tags can split one transfer (e.g. 65,536 + 24,576 bytes);
VRAM addresses are reused, so attribution requires transfer versions and offsets.

## Open
Jerseys and name plates: see `PLAN.md`.
