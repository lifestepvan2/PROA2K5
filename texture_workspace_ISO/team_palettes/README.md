# Team palettes

These are the copied ISO-workspace controls used by the
[native logo/season workflow](../../docs/NativeLogoWorkflow.md). They are
independent of the original `texture_workspace/team_palettes` controls.

Edit `000/colours.json` through `029/colours.json`: one document per **NBA roster
slot**, not arena filename. ProA assignments are in
[team_slots.csv](../../data/team_slots.csv). All 30 slots and all 79 existing
uniform variants are supported. Existing lettering edits were migrated unchanged.

## JSON schema

```json
{
  "schema": 1,
  "team": {
    "colorprimary": "#B51514",
    "colorsecondary": "#EEEEEE",
    "colorjersey1": "#B51514",
    "colorjersey2": "#000000",
    "colorui1": "#B51514",
    "colorui2": "#000000"
  },
  "uniforms": {
    "home": {
      "number_variant": 6,
      "names": {
        "mode": "monochrome",
        "fill": "#FFFFFF",
        "outline1": "#000000",
        "outline2": "#FFFFFF"
      },
      "numbers": {
        "mode": "outlined",
        "fill": "#FFFFFF",
        "outline1": "#B51514",
        "outline2": "#000000"
      }
    }
  },
  "court": {
    "mode": "recolour",
    "primary": "#B51514",
    "secondary": "#000000",
    "lines": "#FFFFFF"
  }
}
```

Every RGB value is six hexadecimal digits, optionally prefixed by `#`. Lettering
`recolour` mode and the court exceptions below also accept the literal `"alpha"`.
Keep all actual variants (`home`, `away`, and `alt` where
present); the abbreviated example shows only `home`.

| Value | Effect |
|---|---|
| `team.colorprimary` | Optional crowd clothing/cap and alternative undershirt colour for the standalone review-copy generator; no automatic build effect |
| `team.colorsecondary` | Optional varsity accents and low-resolution fan clothing/jersey trim for the standalone review-copy generator; no automatic build effect |
| `team.colorjersey1` | Home/alternate preview-number background fallback; also used by review-copy generators |
| `team.colorjersey2` | Away preview-number background fallback; also used by review-copy generators |
| `team.colorui1`, `team.colorui2` | Two roster/UI RGB triplets; independent of cloth and lettering |
| `uniforms.<variant>.names.fill` | Jersey name-letter fill |
| `uniforms.<variant>.numbers.fill` | Jersey-number fill, shared by gameplay and team-select preview |
| `uniforms.home.number_variant`, `uniforms.away.number_variant` | Optional integer 0..8 selecting a shared front-number location/size profile; missing means preserve the native selector |
| `uniforms.<variant>.preview_number_background` | Optional RGB approximation of the jersey beneath preview numbers; overrides the corresponding team jersey colour |
| `outline1`, `outline2` | Source-relative first/second outline blend colours in `outlined` or `recolour` mode |
| `court.primary` | Apron / outer court colour bands; some arenas link these to paint |
| `court.secondary` | Plain zone paint and filled-circle/key masks |
| `court.lines` | Common thin-line colour, plus Hornets' apron stripe |
| `court.midrange` | Optional. **Slot 025**: RGB colour for the floor between the three-point arc and the key; omit to keep hardwood. **Slot 024**: only `"alpha"`, which hides the stock lighter midrange paint so the plain hardwood shows |
| `court.paint` | Optional, **slot 025 only**: RGB colour for the key (free-throw line to baseline); hides the stock key part; omit to keep hardwood |

`court.midrange` and `court.paint` work with any court mode. Slot 025 colours
need the season ISO archive-repacking build, because each adds a new floor mesh
part. Slot 024 `midrange: "alpha"` is a same-length edit and works with every
build path. Their in-game appearance has not yet been reviewed.

For **slot 018 (Koblenz)**, `court.primary` and/or `court.secondary` may
instead be `"alpha"` with `mode: "recolour"`. Primary replaces the apron material
with the existing hardwood material; secondary makes the zone material fully
transparent over the hardwood. The two settings are independent, and lines still
require an RGB colour. Both changes were reviewed in game. This is not partial
alpha. **Slot 016 (Kirchheim)** also supports both settings independently, using
its own apron-to-hardwood material binding and separate zone material; its
in-game appearance has not yet been reviewed. **Slots 024 (LIONS) and 029
(Bochum)** also support both settings independently, including their outer
floor surround. Their in-game appearance has not yet been reviewed. Material
offsets and indices are arena-specific. Other arena slots refuse `"alpha"`
until their different layouts are verified; no automatic approximation or
fallback is applied.

Lettering modes: `palette` reads the existing `<variant>/*.palette.png` RGB
swatches; `monochrome` uses `fill`; `outlined` uses all three colours. Names and
numbers are independent. The JSON stores all authoring controls, but palette mode
still intentionally uses the editable PNGs.

Lettering sources follow the team's native asset ID, not its selection slot:
slot 028 uses `uh029`/`ua029`, and slot 029 uses `uh002`/`ua002`. On the
first build or export with this mapping, unchanged swatches and their original
backups are refreshed to match their correct sources. If an affected old swatch
was edited, the migration stops instead of overwriting it: preserve that swatch
and restore its old `_originals` copy before rebuilding, then reauthor it for
the new source palette.

Use `recolour` to make any combination of fill and outlines transparent:

```json
{
  "numbers": {
    "mode": "recolour",
    "fill": "#eeeeee",
    "outline1": "alpha",
    "outline2": "alpha"
  }
}
```

Each field independently accepts RGB or `"alpha"`; a transparent fill with
coloured outlines creates hollow numbers. This also works for `names`. Unlike
`monochrome`, removing outlines removes their coverage rather than painting them
in the fill colour. Mixed/antialiased entries retain only the visible layers'
colour and coverage, including smaller mip levels. For numbers with an RGB fill
and transparent outline(s), the team-select preview instead paints the removed
outlines in the jersey background colour with the original atlas alpha. It defaults
to `team.colorjersey1` for home/alt and `team.colorjersey2` for away; set
`preview_number_background` on a variant if that colour does not match the
artwork under its number. This is an approximation: patterned fabric or shading
can leave a visible rim. Gameplay and names retain the requested transparency.
Transparent fills are unchanged. The PNG generated by `export` shows the gameplay
atlas, not this selection-screen approximation. With RGB in all three fields, `recolour` matches
`outlined`. Existing modes retain their original alpha and reject `"alpha"`.
Colour roles are inferred from the pristine source, so outline assignments remain
approximate for some fonts; refresh and inspect previews with `export`.
When both outlines are `"alpha"`, fill-only output also removes a source matte
when its antialiasing ramp supports a reliable fit, and excludes near-transparent
colours from solid outline anchors. This reduces faint fill-coloured outline
ghosts without a hard alpha cutoff. Other combinations/modes are unchanged;
ambiguous sources keep the existing colour model.
The separate fan-copy generator draws no outlines and omits its number when
`numbers.fill` is `"alpha"`.
Standalone fixed-size builds can still refuse a colour combination that exceeds
a compressed preview's allocation; the native archive-repacking workflow can
resize that resource and updates its header/allocation accordingly.

Court mode: `original` leaves the entire court untouched (default); `recolour`
applies all three slots. Original-mode values are representative source colours,
not a promise to reproduce the original court when switched to recolour.
Overwritten plain paint loses authored vertex RGB/opacity gradients and uses
material alpha 255: with neutral vertex alpha 128 this produces full GS opacity
128, like the solid filled-circle interior. Mask alpha and non-zone material
alpha remain unchanged, as do hardwood, lighting, reflections and geometry.
Raptors' shared floor/paint materials also share this opacity increase.
Logos/lettering textures are not recoloured. Neutral hardwood-overlay materials
are left alone.

**Arena profiles deliberately differ.** Raptors/Paderborn (022): primary controls
linked apron/paint regions; secondary controls linked dark floor/key regions.
No material splitting is required. Hornets (011): primary merges the original
teal/purple/gold apron bands, lines replaces its white stripe, and mip mixtures
are regenerated. Full/half-circle paint masks use secondary. Some arenas have
no separate plain zone layer; the tool does not invent one.

**Hawks (009):** uses a reduced **material-tint** profile to fit its tight
compression allocation: primary/secondary recolour the existing materials; lines
tints the original masks without replacing their palettes. Originally coloured
segments therefore retain their source hue influence rather than becoming an exact
requested RGB. Authored vertex colour/opacity and material alpha are retained in this profile.
Two distinct three-colour presets passed the fixed-span checks.
Every build still verifies its exact requested profile and refuses overflow
without publishing an ISO; no controls are silently ignored or downgraded.

## Commands (repository root)

### Front-number placement guides

Edit [numbervariants.json](../../texture_templates/numbers/numbervariants.json)
for the nine shared layouts, then regenerate transparent 512x256 overlays:

```powershell
python scripts\generate_number_templates.py
```

The generated `variant_0.png` through `variant_8.png` in
[`texture_templates/numbers`](../../texture_templates/numbers/) are ready to
overlay on a 512x256 player uniform atlas. They show a translucent two-digit
footprint and illustrative **88**, using native high-detail jersey/number UV
geometry, not a flat guessed rectangle. They are area guides, not font-accurate
renders: actual strokes/outline widths vary with the team's number atlas and
one/two-digit metrics. Regeneration replaces only these nine generated files,
never live uniform artwork.
Extreme moves/enlargements can crop against the existing number panel; no mesh
geometry is expanded. An empty guide produces an explicit warning.

Each profile has `offset_u`, `offset_v`, `scale_x`, `scale_y`. Offsets are in
**native number-texture UV units**, not uniform-atlas pixels: positive U moves
the number towards viewer-left; positive V moves it upwards. Scale 1 preserves
native size, 1.5 enlarges that dimension by 50%, and 0.65 shrinks it to 65%.
Offsets precede scaling so the chosen centre does not move when changing size:
`UV' = 0.5 + (UV - 0.5 + offset) / scale`.
Only finite offsets and positive scales are accepted; native UV overflow is an
explicit preflight error.

All 18 assigned ProA teams have explicit home/away selectors initialized from
their original uniforms. To add missing selectors in a newly exported workspace:

```powershell
python scripts\generate_number_templates.py --init-teams
```

Existing selections and all colour controls are preserved. Select the desired
guide's index separately in each side's `number_variant`, then run `python build.py`
as usual. **Changing a profile affects every uniform using that index**, including
unassigned NBA teams; there are nine global slots, not private per-team layouts.
Alternate uniforms inherit their opposite-side default donor's selector along
with its artwork and lettering. Do not add `number_variant` to `alt`.

The build explicitly transforms high- and low-detail gameplay UVs in both body
packages and the dedicated jersey-preview scene; the engine does not derive low
LOD UVs. Geometry, back numbers, names, digit atlases/metrics and colour palettes
are unchanged by placement. Number/colour/manual texture edits compose before
compression and alternate inheritance, so the existing `palette`, `monochrome`
and `outlined` workflows remain independent. Cold boot rebuilt ISOs without an
old savestate.
Resetting lettering colours preserves the home/away variant selections.

### Per-team texture review copies

```powershell
# Existing manual jerseys are inputs; no player uniforms are generated:
python scripts\generate_textures.py --19
# Also generate every warmup copy:
python scripts\generate_textures.py --19 --wh
# Generate home and/or away placeholder jerseys and shorts:
python scripts\generate_textures.py --19 --uh
python scripts\generate_textures.py --19 --ua
python scripts\generate_textures.py --19 --uh --ua
# Jerseys, shorts and all warmups:
python scripts\generate_textures.py --19 --all
```

Each run requires exactly one **roster slot** (`--12` through `--29` for the
assigned ProA teams); three-digit aliases such as `--019` are also accepted.
This is not the crowd package number. `--uh/ua` is an additional shortcut for
`--uh --ua`. Add `team.colorprimary` and
`team.colorsecondary` to that slot's JSON first. These remain optional for
existing build workflows, but the generator requires both explicitly and never
falls back to another colour. The JSON must also contain home and away
`uniforms.<variant>.numbers.fill` controls.

Each invocation creates a new `texture_auto/textures/slot_019_<unique>/` folder
outside the live workspace. PNGs have the current target masters' filenames,
including their native IDs. Its main tree mirrors the contents of the live
`uniforms/` folder, and optional crowd choices sit beside it in `alt/`:

```text
<new review folder>/
  alt/
    slot_013_Kings/
      cscrowd013/       optional jersey, varsity and sign alternatives
  slot_013_Kings/
    uh013/             home-package crowd, cheerteam/bboy and bands
    ua013/             away-package crowd, cheerteam/bboy and bands
    hash_aa961e08/      unnamed selectable alternate package
    ...                every other matching selectable alternate
    cscrowd013/
    cstrainer013/
    csch013/
```

The slot-013 names illustrate the structure; every run uses its selected slot's
actual live paths. After review, merge the main `slot_*` folders into
[`uniforms/`](../uniforms), confirming replacement only if satisfied. All generated
clothing for a team can be accepted in one folder merge. To choose an optional
crowd version, replace its corresponding main file with the file under `alt/`
first, or merge only those accepted alternative files afterwards. Do **not**
copy the `alt` directory itself into the workspace: that would duplicate native
IDs. There is no separate `_low_res/` tree.

Renamed or moved masters are resolved by native ID and retain their current
paths within `uniforms/`; generated destinations outside that tree are refused.
Rerunning never overwrites earlier review copies or live edits. The output
folder is Git-ignored.

#### Optional placeholder uniforms and ordering

Without flags, both player jerseys are read directly from the live workspace,
assumed to contain the desired artwork. There is no pristine/manual-art check,
and no player jersey, shorts or warmup is included in the output.

`--uh` generates home placeholder jerseys/shorts; `--ua` generates away
placeholders. Selected player jerseys are rendered **before** the fan clothing.
The new images are used directly in memory for the crowd jersey and varsity
insets, while an unselected side still uses its existing live artwork. No
intermediate copy into the workspace or second generator run is needed.

The selected side is also duplicated into its gameplay, preview and every
selectable alternate destination following the ISO build's opposite-side donor
rules, including unnamed `hash_*` packages. Each copy retains its target filename,
but uses clean generated RGBA rather than the target's alpha: stock alpha can
contain original NBA lettering and badges even after RGB artwork is replaced.
Fabric folds and weave remain unchanged in RGB. These flags use the existing
baseline templates: home is near-white (`#f0f0f0`) with `team.colorjersey1` trim;
away uses `colorjersey1` with
`colorjersey2` trim. Jerseys receive the league and club chest logos; shorts
retain the template's shaded body/stripe structure.

`--wh` generates the warmup torso, sleeves and trousers in `colorjersey1`, with
the club badge on the torso. It includes **all** matching home, away and
alternate warmup packages, not just folders whose name starts with `wh`.
Each package must contain editable `top` (512x256), `slv` and `pnt` (256x256)
masters. Renamed folders are resolved by native ID as elsewhere.

`--all` combines `--uh --ua --wh`. All modes remain review-only and use the
selected team's colours from this native workspace, never the legacy palette.
Existing baseline rendering helpers are reused from
[`create_baseline_jersey.py`](../../scripts/create_baseline_jersey.py); its command
entrypoint now forwards to this same per-team workflow instead of editing live
masters or running all teams.

The generator reuses the logo-free grayscale
[`fan1_tmpl.png`](../../texture_templates/fan1_tmpl.png) for cloth wrinkles,
recolours the shirt and cap with `colorprimary`, and fits the assigned ProA logo
into the original chest and cap logo boxes. Shoes, swatches and alpha come from
the current T-shirt master unchanged.

The `sweatshirt` atlas uses primary-colour fabric and the ProA chest logo, with
its own knit hem, collar and long-sleeve wrinkles preserved by the reusable
[`fan_sweatshirt_tmpl.png`](../../texture_templates/fan_sweatshirt_tmpl.png).
The template comes from the original slot-020 sweatshirt with the NBA logo
replaced by a feathered patch of neighbouring fabric. It is not regenerated
from live artwork. Unlike the T-shirt atlas, the sweatshirt has **no cap panel**:
its upper-right sleeve fabric is recoloured, not stamped with a second logo.

All six `generictshirt_*` variants are also exported, changing **only** the cap
rectangle (pixels x=192..255, y=0..49) and adding the ProA cap logo. Their shirt
artwork, shoes, swatches and alpha remain pixel-identical to the current masters.
Cap backgrounds alternate deterministically in alphabetical variant order:

- `black`, `purple`, `white`: `colorprimary`.
- `blue`, `red`, `yellow`: dark grey (`#303030`).

Thus exactly half have each cap colour; the names describe the **unchanged shirt**
colours. Variants are discovered from the manifest, not guessed from filenames;
an empty or odd-sized set is rejected rather than silently breaking the equal split.

The same run also generates the crowd `jersey` atlas from the team's current
**gameplay away** `unif` master over a white T-shirt. `alt/` contains the
alternative using the **gameplay home** master over `colorprimary`. Both alternatives
keep the final crowd master's filename, so copying either one needs no rename.
Choose **one**, not both, for the live crowd jersey.

The player jersey is remapped panel-by-panel into the crowd atlas's wrapped torso
layout. Its front/back neck depths are registered to the crowd layout; an immutable
[`fan_jersey_undershirt.png`](../../texture_templates/fan_jersey_undershirt.png)
overlay preserves the original crowd neck/armhole silhouettes and sleeve wrinkles.
This template was extracted from the original slot-020 crowd jersey: only
top-connected neutral fabric and the separate sleeve panel are opaque; jersey
artwork is transparent. Edit the grayscale fabric/alpha only if intentionally
changing this shared template. No template is regenerated from live fan artwork.
Sponsor/logo artwork is copied from the manually edited player jerseys, not
recreated from palette colours or team logos. Atlas registration is checked offline; review
the fit in game before accepting, especially for custom player-jersey layouts.
The template expects the standard 2:1 player atlas; incompatible dimensions,
missing/ambiguous gameplay masters, or missing inputs are errors before publication.

The `varsity` jacket has two versions:

- Main: `colorprimary` jacket, `colorsecondary` ribbing/accents, gameplay **home**
  jersey visible through the opening.
- `alt/`: dark grey (`#303030`) jacket, `colorprimary` accents, gameplay **away**
  jersey underneath.

Both carry the team chest logo and the jersey number of that team's highest
**pooled multi-season `points_avg`** player from
[`proa_stats.json`](../../data/proa_stats.json), restricted to players on the
assigned sheet in `proa_scraped.xlsx`. This intentionally uses the rating
pipeline's pooled PPG, not current-season PPG. Equal PPG selects the lowest
numeric ProA ID. The number comes from the workbook's `Jersey Number`; the
script prints the chosen player, number and PPG. Missing/invalid PPG or an invalid
selected number is an error, not a random-player fallback.

Numbers use a portable, resizable Pillow built-in font, made monochrome with
`uniforms.home.numbers.fill` for main and `uniforms.away.numbers.fill` for `alt`.
No outlines, preview atlases or cached lettering colours are used. This requires
Pillow 10.1+ with FreeType, as supplied by current Pillow wheels.

Their approximate location and size follow each side's `number_variant` and the
current shared `numbervariants.json` settings, projected from the pristine ISO's
high-detail jersey UVs (not from the PNG guides, which can be stale). If a
selector is absent, its paired native game/preview selector is used, as in the
build. The generator requires the pristine Europe ISO at the normal build path.
Numbers are applied before the jacket opening is cropped, so a side-positioned
number may be partly or completely hidden. Font and detailed placement are an
approximation; review the resulting texture in game.

The reusable [`fan_varsity_tmpl.png`](../../texture_templates/fan_varsity_tmpl.png)
and [`fan_varsity_accents.png`](../../texture_templates/fan_varsity_accents.png)
retain jacket folds and define accent coverage. The fabric comes from the
handmade slot-021 example, with its chest badge patched out; the
slot-020 white inset defines the jersey opening. Template alpha excludes the
opening, neck void and lower central swatch. Those latter two regions and the
entire atlas alpha are preserved from the current target master. Only the
opening receives the registered player-jersey front and added number; sponsor
art is naturally cropped by the jacket. The templates are fixed assets, never
regenerated from live artwork.

The `crowdsign` atlas is primary-colour with the centred team logo. Its `alt/`
version instead has two large, fitted lines:

```text
Auf geht's
<nickname>
```

`nickname` comes from [`proa_teams.csv`](../../data/proa_teams.csv), e.g. `Merlins`,
not the full sheet/club name. Text is black or white, whichever has the higher
sRGB relative-luminance contrast against `colorprimary`. Each line is fitted
independently inside the 128x128 sign, including multiword nicknames. Original
sign alpha is preserved.

#### Low-resolution crowd

Every matching `3dcrowd00` through `3dcrowd12` master is included, across all
packages assigned to the requested slot (including unnamed packages). Since
other teams can associate different artwork with these numbers, every output
starts from the same thirteen fixed pristine slot-020 `uh020.iff` references in
[`texture_templates/reference/fans_3dcrowd`](../../texture_templates/reference/fans_3dcrowd).
They were decoded from the European source ISO and verified against the native
resource and original-image fingerprints. The generator never re-extracts them
or reads live fan pixels as a reference.

| Variant | Output |
|---|---|
| `00`, `02`, `06`..`09`, `12` | Unchanged reference, including grey `00` |
| `01` | Upper-left blue fabric becomes desaturated primary (35% saturation) |
| `03` | Upper-left fabric becomes primary |
| `04` | Upper-left fabric becomes secondary, with a tiny team logo replacing the yellow badge |
| `05` | Upper-left fabric becomes secondary |
| `10` | Jersey front/back become primary; gold trim becomes secondary |
| `11` | White fabric retained; large team logo replaces the NBA badge |

Recolouring retains fabric folds and excludes skin, neck openings and white
undershirts. Faces, shoes and other untouched regions come from the fixed
reference, not from the target team's possibly different variant.

All matching 64x64 `cheerteam` and `bboy` masters are also recoloured to primary,
using their current artwork for folds and alpha. Cheerteam skin panels at the
top (x=16..24 and 40..48, y=0..15) stay pixel-identical. Bboy shoe panels in
the bottom corners (x=0..11 and 48..63, y=30..63) stay pixel-identical.

These outputs live directly in their matching package folders in the main
review tree. Each crowd package must have exactly one editable 128x128 master
of all thirteen variants; incomplete sets are errors.

#### Trainer and cutscene cheerleader clothing

The 128x128 `trainer_shirt` uses `colorprimary` fabric and the assigned club logo
on its chest. The fixed, logo-free
[`fan_trainer_tmpl.png`](../../texture_templates/fan_trainer_tmpl.png) retains
the polo's collar, buttons, folds and sleeve stripes. It was derived from the
pristine `cstrainer021.iff` shirt (native ID `50943b46`), patching the tiny NBA
badge with neighbouring fabric before grayscale conversion. No live shirt is
used as the fabric reference; the target's alpha is preserved.

The 64x64 `danceteam` in the team's `csch` package receives the same primary-colour
garment treatment as `cheerteam`, including its lower-left clothing panel.
Both upper skin panels and the complete original alpha channel are preserved.
This additional cutscene texture is separate from the `cheerteam` copies in the
uniform packages.

#### Logo-free socks/wristbands and alternate ownership

Every `band0` and `band1` in the default home/away packages and **all selectable
alternate game packages** is generated:

- Default home uses `team.colorjersey1`; default away uses `team.colorjersey2`.
- Alternates use the colour of their ISO build donor: a home-side alternate
  inherits the away colour, and an away-side alternate inherits the home colour.
  The native selection table also determines the donor for `ux` packages.

Ownership and side come from the same
[`uniform_slot_copies.py`](../../scripts/uniform_slot_copies.py) rules as the
build, matched to manifest asset hashes. Thus unnamed `hash_*` packages are
included without relying on filename guesses or the manifest's `unresolved`
variant. The same verified ownership includes their crowd/cheerteam/bboy copies,
even when the manifest's inferred slot is absent.

The fixed [`fan_band_tmpl.png`](../../texture_templates/fan_band_tmpl.png) comes
from the pristine white `uh021.iff/band0` (native ID `cea7dc3c`). Its logo-free
left half is mirrored into the right half, retaining the fine wavy weave without
the NBA badge, old team colours or tricolour stripes. Normal-blend shading keeps
folds visible on dark and light colours. Each output preserves its own target
alpha and native filename. Both bands are required at editable 64x64 in each
selected package; missing, duplicate or unsupported masters are errors.

Band inheritance in the ISO build is unchanged: accepted generated bands patch
each package directly, with colours already following the build's donor rules.

Each run produces eleven main crowd PNGs, three optional alternatives in `alt/`,
one trainer shirt, one cutscene cheerleader atlas, and all matching low-resolution
crowd, cheerteam/bboy and band textures, plus any explicitly requested player
uniforms/warmups. Counts depend on the team's alternate
packages. Choose main **or** `alt` independently for the crowd jersey, varsity
and sign; each alternative keeps its final target filename.
All required inputs are validated/rendered before a review folder is created,
so input errors cannot publish a partial set.
There is **no integration into builds, exports or texture propagation**.

### Existing palette/ISO commands

```powershell
# Export missing assets and refresh lettering previews, preserving edits:
python scripts\lettering_workspace.py export --workspace texture_workspace_ISO\team_palettes --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso"
# Validate combined lettering + court edits without changing the workspace:
python scripts\lettering_workspace.py check --workspace texture_workspace_ISO\team_palettes --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso"
# Publish a verified new ISO (never overwrite source or an existing output):
python scripts\lettering_workspace.py build --workspace texture_workspace_ISO\team_palettes --iso-source "C:\Tools\isos\ESPN NBA 2K5 (Europe).iso" --iso-out "C:\Tools\isos\team-colours.iso"
```

`build_roster.py --team-palettes texture_workspace_ISO\team_palettes` reads the UI
colours here; season automation passes that workspace automatically.
`generate_textures.py` also reads its optional baseline cloth colours here.
`proa_teams.csv` now contains only names/arena metadata.
Season updates accept `--team-palettes PATH` (the old `--lettering-workspace`
spelling is an alias) and use the same directory for roster and ISO generation.
`reset --slot N` resets only lettering controls/swatches, **not** team/court colours.
`check`/`build` do not refresh previews. There is no generated full-court preview.
Boot a published ISO fresh; texture reload and old save states do not establish
that its court resources were freshly loaded.

Only the JSONs and this README are versioned. Original swatches, editable PNGs,
previews and the source manifest remain local; export them from the pristine ISO
when setting up a fresh checkout.
