"""Baseline uniform template renderers shared with generate_textures.

The command entrypoint forwards to per-team, review-only generation.
Existing rendering and fabric-layer helpers remain available to Python callers.
"""
import collections
import csv
import functools
import hashlib
import shutil
import time
from pathlib import Path

import numpy as np
from PIL import Image

from texlib import ROOT
import texture_iso_workspace as native

TEMPLATES = ROOT / "texture_templates"
PROA_LOGO = ROOT / "data/barmer_logo.png"
LOGO_ID0 = 38
SIZE = (512, 256)
CLOTH_SIZE = (256, 256)
CLOTH_TEMPLATES = {"cloth-top": "cloth_top_tmpl.png", "cloth-shorts": "cloth_shorts_tmpl.png"}
# logo placement in 512x256 texture pixels: centre (x, y) and bounding box (w, h)
JERSEY_PROA = ((136, 72), (26, 26))   # player's left breast (viewer's right of the neck V), where the NBA logo sits
JERSEY_TEAM = ((33, 71), (28, 28))    # player's right breast, mirrored around the front centre line x=82
WARMUP_TEAM = ((128, 76), (38, 36))   # player's left chest (viewer's right of the zipper)

WHITE = (240, 240, 240)
HIGHLIGHT = 0.4  # share of the template's above-median brightness that is kept


def sha1(p):
    return hashlib.sha1(p.read_bytes()).hexdigest()


def hex_rgb(s, default):
    s = (s or "").strip().lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4)) if len(s) == 6 else default


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def load_teams():
    from team_palettes import DEFAULT_WS, team_colours
    with open(ROOT / "data/proa_teams.csv", encoding="utf-8") as file:
        teams = list(csv.DictReader(file))
    with open(ROOT / "data/team_slots.csv", encoding="utf-8") as file:
        slots = {r["sheet"]: r for r in csv.DictReader(file)}
    out = []
    for i, t in enumerate(teams):
        if t["sheet"] not in slots:
            continue
        colours = team_colours(DEFAULT_WS, int(slots[t["sheet"]]["nba_slot"]))
        out.append(dict(sheet=t["sheet"], nba=slots[t["sheet"]]["nba_team"], slot=int(slots[t["sheet"]]["nba_slot"]),
                        logo=ROOT / f"nba2k_editor/assets/{LOGO_ID0 + i}.png",
                        c1=hex_rgb(colours["colorjersey1"], None), c2=hex_rgb(colours["colorjersey2"], WHITE)))
    return out


def fit_logo(path, box):
    """Trimmed logo resized to fit inside box (premultiplied resampling -> no dark fringes)."""
    im = Image.open(path).convert("RGBA")
    bbox = im.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if bbox:
        im = im.crop(bbox)
    s = min(box[0] / im.width, box[1] / im.height)
    size = (max(1, round(im.width * s)), max(1, round(im.height * s)))
    return im.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA")


def paste(base, logo_path, centre, box):
    logo = fit_logo(logo_path, box)
    base.alpha_composite(logo, (round(centre[0] - logo.width / 2), round(centre[1] - logo.height / 2)))


def shade_of(lum, weight, cap=None):
    """Cloth structure of one region: relative deviation from the region's median brightness (0 = flat, <0 darker)."""
    sel = weight > 0.9
    med = max(float(np.median(lum[sel])) if sel.any() else float(lum.mean()), 1.0)
    shade = lum / med - 1.0
    return np.where(shade > 0, shade * HIGHLIGHT, shade)  # compress highlights so light colours do not clip to flat white


def tint(lum, weight, rgb, add=26.0):
    """Colour a region with `rgb` keeping the template's cloth structure (lum / regional median)."""
    shade = shade_of(lum, weight)[..., None]
    rgb = np.array(rgb, dtype=np.float32)
    dark = 1.0 - rgb.mean() / 255.0  # dark colours get an additive share so their folds stay visible
    return rgb * (1.0 + shade) + shade * add * dark * 2


def luma(arr):
    return arr @ np.array([0.299, 0.587, 0.114], dtype=np.float32)


def body_weight(tmpl, kind):
    """(luma, body weight 0..1) of a template: jersey/warm-up body vs trim, or shorts body vs stripes."""
    a = np.asarray(tmpl.convert("RGB"), dtype=np.float32)
    lum = luma(a)
    if kind == "shorts":
        return lum, smoothstep(85, 115, lum)  # dark panels = stripes
    sat = (a.max(2) - a.min(2)) / np.maximum(a.max(2), 1.0)
    return lum, smoothstep(0.25, 0.55, sat)  # saturated = body, grey/white = trim


def colourise(tmpl, kind, body_rgb, trim_rgb):
    lum, wb = body_weight(tmpl, kind)
    out = wb[..., None] * tint(lum, wb, body_rgb) + (1 - wb)[..., None] * tint(lum, 1 - wb, trim_rgb)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def colourise_jersey(tmpl, body_rgb, trim_rgb):
    return colourise(tmpl, "Jersey", body_rgb, trim_rgb)


def colourise_shorts(tmpl, body_rgb, stripe_rgb):
    return colourise(tmpl, "shorts", body_rgb, stripe_rgb)


def layers_from_shade(shade):
    """overlay: grey, 128 = neutral (Overlay / Soft Light / Linear Light blend over a coloured layer).
    shadow_light: black (darker) and white (lighter) pixels whose alpha is the strength (normal blend over a colour)."""
    grey = np.clip(128 * (1 + shade), 0, 255).astype(np.uint8)
    alpha = np.clip(np.abs(shade) * 1.5, 0, 1) * 255
    rgba = np.dstack([np.where(shade < 0, 0, 255)] * 3 + [alpha]).astype(np.uint8)
    return Image.fromarray(grey, "L"), Image.fromarray(rgba, "RGBA")


def fabric_layers(tmpl, kind):
    """The colour-independent cloth structure of a template as editing layers."""
    lum, wb = body_weight(tmpl, kind)
    return layers_from_shade(wb * shade_of(lum, wb) + (1 - wb) * shade_of(lum, 1 - wb))


@functools.lru_cache(maxsize=None)
def cloth_template(kind):
    return Image.open(TEMPLATES / CLOTH_TEMPLATES[kind]).convert("RGB")


def export_fabric(overwrite=False):
    out = TEMPLATES / "fabric"
    out.mkdir(parents=True, exist_ok=True)

    def write(name, layers):
        for suffix, img in zip(("overlay", "shadow_light"), layers):
            p = out / f"{name}_fabric_{suffix}.png"
            if p.exists() and not overwrite:
                print(f"  kept existing {p.name} (use --overwrite to regenerate)")
            else:
                save_retry(img, p)

    for kind, name in (("Jersey", "jersey"), ("shorts", "short"), ("warmup", "warmup")):
        write(name, fabric_layers(Image.open(TEMPLATES / f"{name}_tmpl.png"), "shorts" if kind == "shorts" else "Jersey"))
    for kind, name in (("cloth-top", "warmup_sleeves"), ("cloth-shorts", "warmup_legs")):
        write(name, fabric_layers(cloth_template(kind), "Jersey"))
    print(f"fabric layers in {out}")


def render_cloth(team, kind):
    """Warm-up top / trouser cloth from the logo-less template: one plain primary colour, folds kept."""
    return colourise(cloth_template(kind), "Jersey", team["c1"], team["c1"])


def render(team, side, kind, tmpl):
    """Jersey: logos on both breasts. Shorts: plain. Warm-up: plain primary colour + club logo on the chest."""
    c1, c2 = team["c1"], team["c2"]
    if kind == "warmup":
        img = colourise_jersey(tmpl, c1, c1).convert("RGBA")
        paste(img, team["logo"], *WARMUP_TEAM)
        return img.convert("RGB")
    body, trim = (WHITE, c1) if side == "Home" else (c1, c2)
    img = (colourise_jersey if kind == "Jersey" else colourise_shorts)(tmpl, body, trim).convert("RGBA")
    if kind == "Jersey":
        paste(img, PROA_LOGO, *JERSEY_PROA)
        paste(img, team["logo"], *JERSEY_TEAM)
    return img.convert("RGB")


def save_retry(img, path, tries=6):
    """Windows scanners occasionally lock a file right after it was read/copied -> retry the write briefly."""
    for i in range(tries):
        try:
            img.save(path)
            return
        except OSError:
            if i == tries - 1:
                raise
            time.sleep(0.5 * (i + 1))


JOBS = [("Home", "Jersey", "Jersey", 0), ("Home", "Shorts", "shorts", 1), ("Away", "Jersey", "Jersey", 2),
        ("Away", "Shorts", "shorts", 3), ("", "WUtorso", "warmup", 4), ("", "WUsleeves", "cloth-top", 5),
        ("", "WUlegs", "cloth-shorts", 5)]  # (side, label item, template kind, contact sheet column)


def team_masters(rows):
    """Group identified native home/away uniform resources by roster slot."""
    out = collections.defaultdict(list)
    items = {(False, "unif"): "Jersey", (False, "short"): "Shorts",
             (True, "top"): "WUtorso", (True, "slv"): "WUsleeves", (True, "pnt"): "WUlegs"}
    for row in rows:
        item = items.get((row["warmup"], row["texture"]))
        if row["slot"] is not None and row["variant"] in ("home", "away") and item:
            out[(row["slot"], item)].append((row["variant"].title(), row["id"], row["asset"]))
    return out


def process(teams, masters, full, real, gen, tm, args, stats, backup_path, tiles):
    for team in teams:
        print(f"{team['sheet']} -> {team['nba']}")
        row = [None] * 6
        tiles.append(row)
        for side, item, kind, col in JOBS:
            label = f"{item} {side}".strip()
            size = CLOTH_SIZE if kind.startswith("cloth") else SIZE
            toks = [(lab, t) for s, t, lab in sorted(masters.get((team["slot"], item), []), key=lambda m: m[2])
                    if (not side or s == side) and t in real and (int(full[t]["w"]), int(full[t]["h"])) == size]
            if not toks:
                print(f"  {label}: no MASTER found - skipped")
                stats["missing"] += 1
                continue
            img = render_cloth(team, kind) if kind.startswith("cloth") else render(team, side or "Home", kind, tm[kind])
            row[col] = row[col] or img
            for lab, t in toks:
                p = real[t]
                label = lab
                cur = sha1(p)
                with Image.open(p) as original:
                    is_default = native.image_digest(original) == full[t]["original_display_digest"]
                is_ours = gen.get(t) == cur
                if not (is_default or is_ours):
                    print(f"  {label}: {p.name} was edited by hand - kept")
                    stats["protected"] += 1
                    continue
                print(f"  {label}: {'would write' if args.dry_run else 'writing'} {p.name}")
                if args.dry_run:
                    continue
                b = backup_path(p, t)
                if not b.exists():
                    shutil.copy2(p, b)
                save_retry(img, p)
                gen[t] = sha1(p)
                stats["written"] += 1


def main():
    from generate_textures import main as generate
    generate()


if __name__ == "__main__":
    main()
