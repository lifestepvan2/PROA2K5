"""Generate per-team texture review copies, never editing live texture masters.

    python scripts\\generate_textures.py --19
    python scripts\\generate_textures.py --19 --wh --uh --ua

Requires team.colorprimary and colorsecondary in the selected native team palette. Each invocation
writes a new folder under texture_auto/textures, using the live masters' filenames.
By default, fan merch uses existing home/away jerseys without generating player uniforms.
--uh/--ua optionally generate home/away jerseys and shorts, including preview and
alternate donor copies, before using those new jerseys for fan merch.
--wh adds all warmup copies; --all enables all three options.
The crowd jersey uses the away uniform over white; alt uses home over primary.
Sweatshirts use primary fabric. Generic shirts retain their art, with team-logo
caps alternating between primary and dark grey in alphabetical variant order.
Varsity uses primary/secondary over home; alt uses dark grey/primary over away.
Its pooled-PPG leader's number uses each uniform's numbers.fill, without outlines.
An alpha fill omits that number.
Number placement follows the configured native number variant and UV adjustments.
Signs use primary with a logo, or alt with contrasting text and team nickname.
Low-resolution 3dcrowd variants use fixed pristine slot-020 references in every
matching package. Cheerteam/danceteam retain live skin; bboy retains live shoes.
Trainer shirts use primary fabric and the club badge. Logo-free bands use
colorjersey1 for home and colorjersey2 for away, following the ISO build's
opposite-side donors for every selectable alternate, including hash-named assets.
Outputs mirror the live uniforms tree, with optional choices in a sibling alt tree.
"""
import argparse
import csv
import json
import math
import tempfile
from pathlib import Path

import numpy as np
import openpyxl
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

import generate_number_templates as number_templates
import create_baseline_jersey as baseline
import jersey_numbers
import player_database
import team_palettes
import texture_iso_workspace as native
import uniform_iso_workspace as uniforms
import uniform_slot_copies
from inventory_lettering_iso import asset_hash
from lettering_colours import parse_hex
from propagate_logos import LOGOS, LOGO_ID0, full_logo
from player_texture_iso import read_archive, read_asset
from texlib import proa_slots

TEMPLATE = native.ROOT / "texture_templates" / "fan1_tmpl.png"
JERSEY_TEMPLATE = native.ROOT / "texture_templates" / "fan_jersey_undershirt.png"
SWEATSHIRT_TEMPLATE = native.ROOT / "texture_templates" / "fan_sweatshirt_tmpl.png"
VARSITY_TEMPLATE = native.ROOT / "texture_templates" / "fan_varsity_tmpl.png"
VARSITY_ACCENTS = native.ROOT / "texture_templates" / "fan_varsity_accents.png"
TRAINER_TEMPLATE = native.ROOT / "texture_templates" / "fan_trainer_tmpl.png"
BAND_TEMPLATE = native.ROOT / "texture_templates" / "fan_band_tmpl.png"
LOW_REFERENCE = native.ROOT / "texture_templates" / "reference" / "fans_3dcrowd"
LOW_NAMES = tuple(f"3dcrowd{index:02}" for index in range(13))
OUTPUT = native.ROOT / "texture_auto" / "textures"
SIZE = (256, 128)
DARK_GREY = (48, 48, 48)
SHIRT_REGIONS = ((0, 0, 158, 128), (158, 74, 256, 128))
CAP_REGION = (192, 0, 256, 50)
LOGO_BOXES = ((56, 30, 106, 79), (206, 6, 246, 43))
# Player-atlas panel bounds, source cutout depth, crowd cutout depth.
JERSEY_PANELS = ((0, 166, 76, 26), (166, 256, 128, 60),
                 (256, 422, 31, 9), (422, 512, 128, 60))
VARSITY_OPENING = (67, 22, 89, 99)
VARSITY_LOGO = (96, 33, 125, 54)
TRAINER_LOGO = (38, 67, 48, 78)


def team_info(index: int, path: Path = native.ROOT / "data" / "proa_teams.csv") -> tuple[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    if not 0 <= index < len(rows) or not rows[index].get("sheet") or not rows[index].get("nickname"):
        raise ValueError(f"{path}: missing team sheet/nickname for ProA index {index}")
    return rows[index]["sheet"], rows[index]["nickname"]


def scorer(sheet: str, roster: Path = native.ROOT / "proa_scraped.xlsx",
           stats_path: Path = native.ROOT / "data" / "proa_stats.json") -> tuple[str, str, float]:
    stats = json.loads(stats_path.read_text(encoding="utf-8"))
    if stats.get("schema_version") != 2 or not isinstance(stats.get("players"), dict):
        raise ValueError(f"{stats_path}: expected schema 2 player stats")
    book = openpyxl.load_workbook(roster, read_only=True, data_only=True)
    candidates = []
    try:
        if sheet not in book.sheetnames:
            raise ValueError(f"{roster}: missing team sheet {sheet!r}")
        rows = book[sheet].iter_rows(values_only=True)
        header = next(rows, ())
        required = {"First Name", "Last Name", "ProA ID", "Jersey Number"}
        if not required.issubset(header):
            raise ValueError(f"{roster}: {sheet} requires columns {sorted(required)}")
        for values in rows:
            if not any(value is not None for value in values):
                continue
            row = dict(zip(header, values))
            pid = player_database.player_id(row["ProA ID"])
            entry = stats["players"].get(str(pid))
            ppg = entry.get("points_avg") if isinstance(entry, dict) else None
            if (isinstance(ppg, bool) or not isinstance(ppg, (int, float))
                    or not math.isfinite(ppg) or ppg < 0):
                raise ValueError(f"{sheet}: player {pid} has missing/invalid pooled points_avg")
            candidates.append((float(ppg), pid, row))
    finally:
        book.close()
    if not candidates:
        raise ValueError(f"{roster}: no players for {sheet}")
    ppg, _, row = min(candidates, key=lambda item: (-item[0], item[1]))
    number = player_database.field_value("Jersey Number", row["Jersey Number"])
    name = f"{row['First Name']} {row['Last Name']}"
    return name, str(number), ppg


def text_layer(text: str, size: tuple[int, int], colour: tuple[int, int, int]) -> Image.Image:
    if not text.strip() or not text.isprintable():
        raise ValueError("Fan lettering requires nonempty printable text")
    font = ImageFont.load_default(size=96)
    bounds = font.getbbox(text, stroke_width=2)
    mask = Image.new("L", (bounds[2] - bounds[0], bounds[3] - bounds[1]))
    ImageDraw.Draw(mask).text((-bounds[0], -bounds[1]), text, font=font,
                              fill=255, stroke_width=2, stroke_fill=255)
    mask = ImageOps.contain(mask, size, Image.Resampling.LANCZOS)
    result = Image.new("RGBA", size, (*colour, 0))
    result.paste(Image.new("RGBA", mask.size, (*colour, 255)),
                 ((size[0] - mask.width) // 2, (size[1] - mask.height) // 2), mask)
    return result


def contrast_colour(colour: tuple[int, int, int]) -> tuple[int, int, int]:
    rgb = np.array(colour, dtype=float) / 255
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    luminance = float(linear @ np.array([0.2126, 0.7152, 0.0722]))
    return (0, 0, 0) if (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) else (255, 255, 255)


def render_sign(source: Image.Image, logo: Path, primary: tuple[int, int, int],
                nickname: str | None = None) -> Image.Image:
    if source.size != (128, 128):
        raise ValueError("Crowd sign atlas must be (128, 128)")
    result = Image.new("RGBA", source.size, (*primary, 255))
    if nickname is None:
        result.alpha_composite(full_logo(logo, (108, 108)), (10, 10))
    else:
        colour = contrast_colour(primary)
        result.alpha_composite(text_layer("Auf geht's", (116, 40), colour), (6, 16))
        result.alpha_composite(text_layer(nickname, (116, 44), colour), (6, 68))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def numbered_jersey(jersey: Image.Image, number: str, colour: tuple[int, int, int],
                    coords: np.ndarray) -> Image.Image:
    if jersey.width != 2 * jersey.height:
        raise ValueError("Player jersey atlas must have a 2:1 aspect ratio")
    if coords.shape != (512 * 256, 2):
        raise ValueError("Number mapping must cover the 512x256 jersey atlas")
    uv = coords.reshape(256, 512, 2)
    visible = np.isfinite(uv).all(axis=2) & (uv >= 0).all(axis=2) & (uv <= 1).all(axis=2)
    glyph = np.asarray(text_layer(number, (256, 256), colour))
    overlay = np.zeros((256, 512, 4), dtype=np.uint8)
    x = np.clip((uv[:, :, 0][visible] * 255).astype(int), 0, 255)
    y = np.clip((uv[:, :, 1][visible] * 255).astype(int), 0, 255)
    overlay[visible] = glyph[y, x]
    result = jersey.convert("RGBA").resize((512, 256), Image.Resampling.LANCZOS)
    result.alpha_composite(Image.fromarray(overlay))
    return result


def number_layouts(slot: int, palette: dict, source: Path = number_templates.SOURCE,
                   config: Path = jersey_numbers.CONFIG) -> tuple[dict[str, int], dict[int, np.ndarray]]:
    variants = jersey_numbers.load_variants(config)
    selected = {}
    with source.open("rb") as stream:
        entries = read_archive(stream)
        ids = jersey_numbers.team_ids()
        for side, prefix in (("home", "h"), ("away", "a")):
            controls = palette["uniforms"][side]
            if "number_variant" in controls:
                selected[side] = controls["number_variant"]
            else:
                asset = f"u{prefix}{ids[slot]:03}.iff"
                pair = [jersey_numbers.uniform_data(read_asset(stream, entries, name)[1])[2]
                        for name in (asset, "sel" + asset)]
                if pair[0] != pair[1]:
                    raise ValueError(f"{asset}: game and preview front-number selectors disagree")
                selected[side] = pair[0]
        coords = number_templates.number_coordinates(stream, variants, set(selected.values()), entries=entries)
    return selected, coords


def render_varsity(source: Image.Image, jersey: Image.Image, template: Image.Image,
                   accents: Image.Image, logo: Path, base: tuple[int, int, int],
                   trim: tuple[int, int, int]) -> Image.Image:
    if any(image.size != SIZE for image in (source, template, accents)):
        raise ValueError(f"Varsity atlas and templates must all be {SIZE}")
    if jersey.width != 2 * jersey.height:
        raise ValueError("Player jersey atlas must have a 2:1 aspect ratio")
    cloth = shaded_cloth(template, base)
    cloth.paste(shaded_cloth(template, trim), (0, 0), accents.convert("L"))
    result = source.convert("RGBA")
    result.paste(cloth, (0, 0), template.getchannel("A"))
    # Register the player front's centre (86) and neckline (76) to the jacket.
    atlas = jersey.convert("RGBa").resize((512, 256), Image.Resampling.LANCZOS)
    scale_y = (256 - 76) / (128 - 26)
    front = atlas.transform((158, 128), Image.Transform.AFFINE,
                            (166 / 158, 0, 86 - 79 * 166 / 158,
                             0, scale_y, 76 - 26 * scale_y),
                            Image.Resampling.BICUBIC).convert("RGBA")
    body = Image.new("RGBA", SIZE)
    body.paste(front, (0, 0))
    opening = Image.new("L", SIZE)
    opening.paste(ImageChops.invert(template.getchannel("A")).crop(VARSITY_OPENING),
                  VARSITY_OPENING)
    result.paste(body, (0, 0), opening)
    left, top, right, bottom = VARSITY_LOGO
    result.alpha_composite(full_logo(logo, (right - left, bottom - top)), (left, top))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def shaded_cloth(template: Image.Image, colour: tuple[int, int, int],
                 mask: np.ndarray | None = None) -> Image.Image:
    grey = np.asarray(template.convert("L"), dtype=np.float32)
    if mask is not None and not np.any(mask):
        raise ValueError("Fabric template has no selected cloth pixels")
    median = float(np.median(grey[:, :158] if mask is None else grey[mask]))
    if median <= 0:
        raise ValueError("Fabric template has no usable cloth brightness")
    shade = grey / median - 1
    # Black/white normal-blend shading stays visible on dark and light fabrics.
    strength = np.where(shade < 0, -shade, shade * 0.2)
    overlay = np.empty((template.height, template.width, 4), dtype=np.uint8)
    overlay[:, :, :3] = np.where(shade[:, :, None] < 0, 0, 255)
    overlay[:, :, 3] = np.rint(np.clip(strength, 0, 1) * 255).astype(np.uint8)
    cloth = Image.new("RGBA", template.size, (*colour, 255))
    cloth.alpha_composite(Image.fromarray(overlay))
    return cloth


def render_low_crowd(source: Image.Image, index: int, logo: Path,
                     primary: tuple[int, int, int], secondary: tuple[int, int, int]) -> Image.Image:
    if source.size != (128, 128) or index not in range(13):
        raise ValueError("Low-resolution crowd requires a 128x128 reference and index 00..12")
    result = source.convert("RGBA")
    if index in (0, 2, 6, 7, 8, 9, 12):
        return result
    if index == 11:
        # Replace the entire NBA badge with neighbouring white-shirt folds.
        result.paste(result.crop((36, 7, 43, 36)).resize((28, 29)), (8, 7))
        result.alpha_composite(full_logo(logo, (38, 25)), (5, 10))
    else:
        if index == 4:
            result.paste(result.crop((18, 11, 26, 21)), (8, 11))
        rgb = np.asarray(result)[:, :, :3].astype(np.float32)
        red, green, blue = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        region = np.zeros((128, 128), dtype=bool)
        region[:64, :128 if index == 10 else 64] = True
        if index in (1, 3, 10):
            cloth = (blue > red + 5) & (blue > green + 5)
        elif index == 4:
            cloth = (rgb.max(axis=2) - rgb.min(axis=2) < 12) & (red > 20)
        else:
            cloth = (red > blue + 8) & (green > blue + 6) & (red < green * 1.25)
        mask = region & cloth
        colour = secondary if index in (4, 5) else primary
        if index == 1:
            grey = float(np.dot(primary, (0.299, 0.587, 0.114)))
            r, g, b = (int(round(channel * 0.35 + grey * 0.65)) for channel in primary)
            colour = (r, g, b)
        result.paste(shaded_cloth(result, colour, mask), (0, 0),
                     Image.fromarray(mask.astype(np.uint8) * 255))
        if index == 10:
            trim = region & (red > blue + 15) & (green > blue + 15) & (red <= green * 1.18)
            result.paste(shaded_cloth(source, secondary, trim), (0, 0),
                         Image.fromarray(trim.astype(np.uint8) * 255))
        elif index == 4:
            result.alpha_composite(full_logo(logo, (8, 8)), (8, 12))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def render_small_crowd(source: Image.Image, texture: str,
                       primary: tuple[int, int, int]) -> Image.Image:
    if source.size != (64, 64) or texture not in ("cheerteam", "danceteam", "bboy"):
        raise ValueError("Small crowd requires a 64x64 cheerteam, danceteam or bboy atlas")
    mask = np.ones((64, 64), dtype=np.uint8) * 255
    boxes = ((16, 0, 25, 16), (40, 0, 49, 16)) if texture != "bboy" else (
        (0, 30, 12, 64), (48, 30, 64, 64))
    for left, top, right, bottom in boxes:
        mask[top:bottom, left:right] = 0
    result = source.convert("RGBA")
    result.paste(shaded_cloth(source, primary, mask > 0), (0, 0), Image.fromarray(mask))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def render_trainer(source: Image.Image, template: Image.Image, logo: Path,
                   primary: tuple[int, int, int]) -> Image.Image:
    if source.size != (128, 128) or template.size != (128, 128):
        raise ValueError("Trainer shirt and fabric template must both be 128x128")
    result = shaded_cloth(template, primary)
    left, top, right, bottom = TRAINER_LOGO
    result.alpha_composite(full_logo(logo, (right - left, bottom - top)), (left, top))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def render_band(source: Image.Image, template: Image.Image,
                colour: tuple[int, int, int]) -> Image.Image:
    if source.size != (64, 64) or template.size != (64, 64):
        raise ValueError("Band atlas and fabric template must both be 64x64")
    result = shaded_cloth(template, colour)
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def uniform_sides(slot: int, source: Path = number_templates.SOURCE, *,
                  previews: bool = False) -> dict[str, str]:
    team = jersey_numbers.team_ids()[slot]
    defaults = {f"uh{team:03}.iff": "home", f"ua{team:03}.iff": "away"}
    sides = dict(defaults)
    if previews:
        sides.update({f"sel{asset}": side for asset, side in defaults.items()})
    with source.open("rb") as stream:
        for copy in uniform_slot_copies.rules(stream):
            if copy.slot != slot or (copy.destination.startswith("sel") and not previews):
                continue
            donor = copy.donor.removeprefix("sel")
            if donor not in defaults:
                raise ValueError(f"{copy.destination}: unexpected uniform donor {copy.donor}")
            sides[copy.destination] = defaults[donor]
    return {f"{asset_hash(asset):08x}": side for asset, side in sides.items()}


def band_masters(sources: list[dict], slot: int, sides: dict[str, str]) -> list[dict]:
    result = []
    for key in sides:
        rows = [row for row in sources
                if row["asset_hash"] == key and row["texture"] in ("band0", "band1")]
        if sorted(row["texture"] for row in rows) != ["band0", "band1"]:
            raise ValueError(f"Slot {slot:03}: package {key} requires exactly one band0 and band1")
        if any(not row["editable"] or (row["width"], row["height"]) != (64, 64) for row in rows):
            raise ValueError(f"Slot {slot:03}: package {key} requires editable 64x64 bands")
        result.extend(rows)
    return result


def placeholder_masters(sources: list[dict], slot: int, game_sides: dict[str, str],
                        sides: dict[str, str], selected: set[str], warmups: bool) -> list[dict]:
    result = []
    for key, side in sides.items():
        if side not in selected:
            continue
        rows = [row for row in sources
                if row["asset_hash"] == key and row["texture"] in ("unif", "short")]
        expected = ["short", "unif"] if key in game_sides else ["unif"]
        if sorted(row["texture"] for row in rows) != expected:
            raise ValueError(f"Slot {slot:03}: package {key} requires {expected} for placeholders")
        result.extend(rows)
    if warmups:
        packages: dict[str, list[dict]] = {}
        for row in sources:
            if (row["slot"] == slot and row.get("warmup", False)
                    and row["texture"] in ("top", "slv", "pnt")):
                packages.setdefault(row["asset_hash"], []).append(row)
        if not packages:
            raise ValueError(f"Slot {slot:03}: missing warmup masters")
        for key, rows in packages.items():
            if sorted(row["texture"] for row in rows) != ["pnt", "slv", "top"]:
                raise ValueError(f"Slot {slot:03}: warmup package {key} requires top, slv and pnt")
            result.extend(rows)
    for row in result:
        size = (256, 256) if row["texture"] in ("slv", "pnt") else (512, 256)
        if not row["editable"] or (row["width"], row["height"]) != size:
            raise ValueError(f"Slot {slot:03}: unsupported {row['texture']} placeholder dimensions")
    return result


def render_placeholders(rows: list[dict], files: dict[str, Path], sides: dict[str, str],
                        colours: dict, logo: Path) -> dict[str, Image.Image]:
    team = {"c1": parse_hex(colours["colorjersey1"]), "c2": parse_hex(colours["colorjersey2"]),
            "logo": logo}
    kinds = {"unif": "Jersey", "short": "shorts", "top": "warmup",
             "slv": "cloth-top", "pnt": "cloth-shorts"}
    templates = {"Jersey": "jersey_tmpl.png", "shorts": "short_tmpl.png",
                 "warmup": "warmup_tmpl.png"}
    rendered = {}
    result = {}
    for row in rows:
        kind = kinds[row["texture"]]
        side = sides[row["asset_hash"]].title() if row["texture"] in ("unif", "short") else "Home"
        key = (kind, side)
        if key not in rendered:
            if kind.startswith("cloth"):
                image = baseline.render_cloth(team, kind)
            else:
                with Image.open(baseline.TEMPLATES / templates[kind]) as template:
                    image = baseline.render(team, side, kind, template)
            rendered[key] = image.convert("RGBA")
        image = rendered[key].copy()
        with Image.open(files[row["id"]]) as source:
            if source.size != image.size:
                raise ValueError(f"{files[row['id']]}: placeholder source dimensions changed")
        # Stock alpha can carry old wordmarks; retain the generated material alpha.
        result[row["id"]] = image
    return result


def small_crowd_masters(sources: list[dict], slot: int) -> list[dict]:
    rows = [row for row in sources
            if row["slot"] == slot and row["texture"] in ("cheerteam", "bboy")]
    if {row["texture"] for row in rows} != {"cheerteam", "bboy"}:
        raise ValueError(f"Slot {slot:03}: missing cheerteam/bboy masters")
    if any(not row["editable"] or (row["width"], row["height"]) != (64, 64) for row in rows):
        raise ValueError(f"Slot {slot:03}: cheerteam/bboy require editable 64x64 masters")
    return rows


def low_crowd_masters(sources: list[dict], slot: int) -> list[dict]:
    rows = [row for row in sources
            if row["slot"] == slot and row["texture"].startswith("3dcrowd")]
    packages: dict[str, list[dict]] = {}
    for row in rows:
        packages.setdefault(row["asset"], []).append(row)
    if not packages:
        raise ValueError(f"Slot {slot:03}: missing low-resolution 3dcrowd masters")
    for asset, members in packages.items():
        if sorted(row["texture"] for row in members) != list(LOW_NAMES):
            raise ValueError(f"Slot {slot:03}: {asset} requires exactly one of all 13 3dcrowd variants")
        if any(not row["editable"] or (row["width"], row["height"]) != (128, 128)
               for row in members):
            raise ValueError(f"Slot {slot:03}: {asset} requires editable 128x128 3dcrowd masters")
    return rows


def render_cap(source: Image.Image, logo: Path,
               colour: tuple[int, int, int]) -> Image.Image:
    if source.size != SIZE:
        raise ValueError(f"Crowd cap atlas must be {SIZE}")
    result = source.convert("RGBA")
    result.paste((*colour, 255), CAP_REGION)
    left, top, right, bottom = LOGO_BOXES[1]
    result.alpha_composite(full_logo(logo, (right - left, bottom - top)), (left, top))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def render(source: Image.Image, template: Image.Image, logo: Path,
           primary: tuple[int, int, int]) -> Image.Image:
    if source.size != SIZE or template.size != SIZE:
        raise ValueError(f"Crowd T-shirt and fabric template must both be {SIZE}")
    result = source.convert("RGBA")
    cloth = shaded_cloth(template, primary)
    for box in SHIRT_REGIONS:
        result.paste(cloth.crop(box), box)
    left, top, right, bottom = LOGO_BOXES[0]
    result.alpha_composite(full_logo(logo, (right - left, bottom - top)), (left, top))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return render_cap(result, logo, primary)


def render_sweatshirt(source: Image.Image, template: Image.Image, logo: Path,
                      primary: tuple[int, int, int]) -> Image.Image:
    if source.size != SIZE or template.size != SIZE:
        raise ValueError(f"Crowd sweatshirt and fabric template must both be {SIZE}")
    result = shaded_cloth(template, primary)
    left, top, right, bottom = LOGO_BOXES[0]
    result.alpha_composite(full_logo(logo, (right - left, bottom - top)), (left, top))
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def render_jersey(source: Image.Image, jersey: Image.Image, template: Image.Image,
                  undershirt: tuple[int, int, int]) -> Image.Image:
    if source.size != SIZE or template.size != SIZE:
        raise ValueError(f"Crowd jersey and undershirt template must both be {SIZE}")
    if jersey.width != 2 * jersey.height:
        raise ValueError("Player jersey atlas must have a 2:1 aspect ratio")
    mesh = []
    for left, right, source_depth, target_depth in JERSEY_PANELS:
        top = source_depth - target_depth * (256 - source_depth) / (128 - target_depth)
        mesh.append(((left, 0, right, 128),
                     (left, top, left, 256, right, 256, right, top)))
    # Keep each panel affine so sponsor art does not bend around the neckline.
    atlas = jersey.convert("RGBa").resize((512, 256), Image.Resampling.LANCZOS)
    body = atlas.transform((512, 128), Image.Transform.MESH, mesh, Image.Resampling.BICUBIC)
    body = body.resize((192, 128), Image.Resampling.LANCZOS).convert("RGBA")
    result = Image.new("RGBA", SIZE)
    result.paste(ImageChops.offset(body, 64, 0), (0, 0))
    grey = np.asarray(template.convert("L"), dtype=np.float32)
    tinted = np.rint(grey[:, :, None] / 255 * np.array(undershirt)).astype(np.uint8)
    overlay = Image.fromarray(tinted).convert("RGBA")
    overlay.putalpha(template.convert("RGBA").getchannel("A"))
    result.alpha_composite(overlay)
    result.putalpha(source.convert("RGBA").getchannel("A"))
    return result


def master(sources: list[dict], slot: int, texture: str, surface: str,
           variant: str | None = None) -> dict:
    rows = [row for row in sources
            if row["slot"] == slot and row["surface"] == surface and row["texture"] == texture
            and not row.get("warmup", False) and (variant is None or row["variant"] == variant)]
    label = " ".join(part for part in (surface, variant, texture) if part)
    if len(rows) != 1 or not rows[0]["editable"]:
        raise ValueError(f"Slot {slot:03}: expected exactly one editable {label} master")
    expected = {"trainer_shirt": (128, 128), "danceteam": (64, 64),
                "crowdsign": (128, 128)}.get(texture, SIZE if surface == "crowd" else (512, 256))
    if (rows[0]["width"], rows[0]["height"]) != expected:
        raise ValueError(f"Slot {slot:03}: unsupported {label} dimensions")
    return rows[0]


def generate(slot: int, *, workspace: Path = native.DEFAULT_WS, output_root: Path = OUTPUT,
             home_jersey: bool = False, away_jersey: bool = False, warmups: bool = False,
             template_path: Path = TEMPLATE, logo_dir: Path = LOGOS,
             jersey_template_path: Path = JERSEY_TEMPLATE,
             sweatshirt_template_path: Path = SWEATSHIRT_TEMPLATE,
             varsity_template_path: Path = VARSITY_TEMPLATE,
             varsity_accents_path: Path = VARSITY_ACCENTS,
             trainer_template_path: Path = TRAINER_TEMPLATE,
             band_template_path: Path = BAND_TEMPLATE,
             low_reference_path: Path = LOW_REFERENCE) -> Path:
    team_palettes.relative(slot)
    native.validate_workspace(workspace)
    if output_root.resolve().is_relative_to(workspace.resolve()):
        raise ValueError("Review output must be outside the live workspace")
    slots = proa_slots()
    if slot not in slots:
        raise ValueError(f"Slot {slot:03} has no ProA team assignment")
    palette = team_palettes.load(workspace / "team_palettes", slot)
    colours = palette["team"]
    for field in ("colorprimary", "colorsecondary"):
        if field not in colours:
            raise ValueError(f"Add team.{field} to "
                             f"{workspace / 'team_palettes' / team_palettes.relative(slot)}")
    primary = parse_hex(colours["colorprimary"])
    secondary = parse_hex(colours["colorsecondary"])
    fills = {}
    for variant in ("home", "away"):
        if variant not in palette["uniforms"]:
            raise ValueError(f"Slot {slot:03}: varsity needs {variant} numbers.fill controls")
        fill = palette["uniforms"][variant]["numbers"]["fill"]
        fills[variant] = None if fill == "alpha" else parse_hex(fill)
    sources = uniforms.load_manifest(workspace)["sources"]
    sides = uniform_sides(slot)
    selected_sides = {side for side, enabled in (("home", home_jersey), ("away", away_jersey))
                      if enabled}
    all_sides = uniform_sides(slot, previews=True) if selected_sides else sides
    sources = [{**row, "slot": slot} if row["asset_hash"] in all_sides else row for row in sources]
    tshirt = master(sources, slot, "tshirt", "crowd")
    crowd = master(sources, slot, "jersey", "crowd")
    sweatshirt = master(sources, slot, "sweatshirt", "crowd")
    varsity = master(sources, slot, "varsity", "crowd")
    sign = master(sources, slot, "crowdsign", "crowd")
    generic_names = sorted({row["texture"] for row in sources
                            if row["slot"] == slot and row["surface"] == "crowd"
                            and row["texture"].startswith("generictshirt_")})
    if not generic_names or len(generic_names) % 2:
        raise ValueError(f"Slot {slot:03}: an even, nonzero number of generic T-shirt variants "
                         "is required to split cap colours equally")
    generic = [master(sources, slot, name, "crowd") for name in generic_names]
    away = master(sources, slot, "unif", "game", "away")
    home = master(sources, slot, "unif", "game", "home")
    trainer = master(sources, slot, "trainer_shirt", "trainer")
    dancer = master(sources, slot, "danceteam", "cheer")
    bands = band_masters(sources, slot, sides)
    placeholder_rows = placeholder_masters(sources, slot, sides, all_sides, selected_sides, warmups)
    crowd_rows = [tshirt, crowd, sweatshirt, varsity, sign, *generic]
    low_rows = low_crowd_masters(sources, slot)
    small_rows = small_crowd_masters(sources, slot)
    generated_rows = [*crowd_rows, *low_rows, *small_rows, trainer, dancer, *bands, *placeholder_rows]
    input_rows = {row["id"]: row for row in (*generated_rows, away, home)}
    files = native.scan(workspace, list(input_rows.values()))
    tshirt_path, crowd_path = files[tshirt["id"]], files[crowd["id"]]
    sweatshirt_path = files[sweatshirt["id"]]
    for row in generated_rows:
        path = files[row["id"]]
        if path.suffix.lower() != ".png":
            raise ValueError(f"Clothing master must be a PNG: {path}")
        if not path.is_relative_to(workspace / "uniforms"):
            raise ValueError(f"Clothing master must be inside {workspace / 'uniforms'}: {path}")

    def destination(path: Path, *, alternate: bool = False) -> Path:
        relative = path.relative_to(workspace / "uniforms")
        return Path("alt") / relative if alternate else relative

    logo = logo_dir / f"{LOGO_ID0 + slots[slot]}.png"
    placeholders = render_placeholders(placeholder_rows, files, all_sides, colours, logo)
    jerseys = {}
    for side, row in (("home", home), ("away", away)):
        if row["id"] in placeholders:
            jerseys[side] = placeholders[row["id"]]
        else:
            with Image.open(files[row["id"]]) as source:
                jerseys[side] = source.convert("RGBA")
    home_image, away_image = jerseys["home"], jerseys["away"]
    sheet, nickname = team_info(slots[slot])
    player, number, ppg = scorer(sheet)
    selected, coordinates = number_layouts(slot, palette)
    with Image.open(tshirt_path) as source, Image.open(template_path) as template:
        image = render(source, template, logo, primary)
    with Image.open(sweatshirt_path) as source, Image.open(sweatshirt_template_path) as template:
        sweatshirt_result = render_sweatshirt(source, template, logo, primary)
    with Image.open(crowd_path) as source, Image.open(jersey_template_path) as template:
        away_result = render_jersey(source, away_image, template, (255, 255, 255))
        home_result = render_jersey(source, home_image, template, primary)
    varsity_path, sign_path = files[varsity["id"]], files[sign["id"]]
    with Image.open(varsity_path) as source, Image.open(varsity_template_path) as template, \
            Image.open(varsity_accents_path) as accents:
        home_numbered = (numbered_jersey(home_image, number, fills["home"], coordinates[selected["home"]])
                        if fills["home"] is not None else home_image.convert("RGBA"))
        away_numbered = (numbered_jersey(away_image, number, fills["away"], coordinates[selected["away"]])
                        if fills["away"] is not None else away_image.convert("RGBA"))
        varsity_result = render_varsity(source, home_numbered, template, accents, logo,
                                        primary, secondary)
        varsity_alt = render_varsity(source, away_numbered, template, accents, logo,
                                     DARK_GREY, primary)
    with Image.open(sign_path) as source:
        sign_result = render_sign(source, logo, primary)
        sign_alt = render_sign(source, logo, primary, nickname)
    pending = [(destination(tshirt_path), image),
               (destination(sweatshirt_path), sweatshirt_result),
               (destination(crowd_path), away_result),
               (destination(crowd_path, alternate=True), home_result),
               (destination(varsity_path), varsity_result),
               (destination(varsity_path, alternate=True), varsity_alt),
               (destination(sign_path), sign_result),
               (destination(sign_path, alternate=True), sign_alt)]
    pending.extend((destination(files[token]), image) for token, image in placeholders.items())
    for index, row in enumerate(generic):
        path = files[row["id"]]
        with Image.open(path) as source:
            cap = render_cap(source, logo, primary if index % 2 == 0 else DARK_GREY)
        pending.append((destination(path), cap))
    low_images = {}
    for index, name in enumerate(LOW_NAMES):
        with Image.open(low_reference_path / f"{name}.png") as source:
            low_images[name] = render_low_crowd(source, index, logo, primary, secondary)
    for row in low_rows:
        path = files[row["id"]]
        pending.append((destination(path), low_images[row["texture"]]))
    for row in (*small_rows, dancer):
        path = files[row["id"]]
        with Image.open(path) as source:
            small = render_small_crowd(source, row["texture"], primary)
        pending.append((destination(path), small))
    trainer_path = files[trainer["id"]]
    with Image.open(trainer_path) as source, Image.open(trainer_template_path) as template:
        trainer_result = render_trainer(source, template, logo, primary)
    pending.append((destination(trainer_path), trainer_result))
    with Image.open(band_template_path) as template:
        for row in bands:
            path = files[row["id"]]
            colour = parse_hex(colours["colorjersey1" if sides[row["asset_hash"]] == "home"
                                      else "colorjersey2"])
            with Image.open(path) as source:
                band = render_band(source, template, colour)
            pending.append((destination(path), band))
    output_root.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix=f"slot_{slot:03}_", dir=output_root))
    for relative, image in pending:
        output = directory / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as file:
            image.save(file, format="PNG")
        print(f"Review copy: {output}")
    print(f"Live workspace unchanged. After review, merge the team folders from {directory} "
          f"into {workspace / 'uniforms'}.")
    print(f"Bands: {len(bands)} textures across {len(sides)} default/alternate packages; "
          "alternate colours follow their opposite-side ISO uniform donors.")
    print(f"Placeholder uniforms: {len(placeholders)} textures. "
          f"Fan jersey inputs: home {'generated' if home_jersey else 'existing'}, "
          f"away {'generated' if away_jersey else 'existing'}.")
    print(f"Varsity number: {player}, #{number} ({ppg:g} pooled PPG; ties: lowest ProA ID).")
    print(f"Varsity number variants: home {selected['home']}, away {selected['away']}.")
    print("Choose main OR alt separately for jersey, varsity and sign; "
          "alt mirrors the same team folders. Do not copy the alt folder itself.")
    return directory / destination(tshirt_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    for slot in range(30):
        flags = list(dict.fromkeys((f"--{slot}", f"--{slot:03}")))
        group.add_argument(*flags, dest="slot", action="store_const", const=slot,
                           help=f"generate review copies for NBA roster slot {slot:03}")
    parser.add_argument("--wh", action="store_true", help="generate all matching warmup copies")
    parser.add_argument("--uh", action="store_true", help="generate home jerseys and shorts")
    parser.add_argument("--ua", action="store_true", help="generate away jerseys and shorts")
    parser.add_argument("--uh/ua", dest="jerseys", action="store_true",
                        help="generate both home and away jerseys and shorts")
    parser.add_argument("--all", action="store_true", help="generate jerseys, shorts and all warmups")
    args = parser.parse_args()
    try:
        generate(args.slot, home_jersey=args.uh or args.jerseys or args.all,
                 away_jersey=args.ua or args.jerseys or args.all, warmups=args.wh or args.all)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Texture generation refused: {error}\n")


if __name__ == "__main__":
    main()
