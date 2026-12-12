"""Recolour one created-player hair colour slot from persistent pristine textures."""
import argparse
import colorsys
import json
import math
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import remaining_texture_workspace as remaining
import texture_iso_workspace as native
from lettering_colours import parse_hex

SOURCE = Path(r"C:\Tools\isos\ESPN NBA 2K5 (Europe).iso")
ORIGINALS = "_hair_originals"
STATE = "state.json"


def hair_rows(workspace: Path) -> list[dict]:
    manifest = remaining.load_manifest(workspace)
    rows = [row for row in manifest["sources"] if row["asset_hash"] == remaining.HAIR_ASSET]
    names = {f"hair{colour:02d}{style:02d}" for colour in range(4) for style in range(27)}
    names.update(f"hair{colour:02d}04b" for colour in range(4))
    if len(rows) != len(names) or {row["texture"] for row in rows} != names:
        raise ValueError("Created hair inventory is incomplete; re-export the remaining texture workspace")
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Created hair master IDs are not unique")
    return sorted(rows, key=lambda row: row["texture"])


def load_originals(workspace: Path, rows: list[dict], source: Path, *, dry_run: bool) -> dict[str, Image.Image]:
    directory = workspace / ORIGINALS
    result = {}
    if directory.exists():
        if not directory.is_dir():
            raise ValueError(f"{directory}: original texture store is not a directory")
        for row in rows:
            path = directory / f"{row['id']}.png"
            if not path.is_file():
                raise ValueError(f"{path}: missing original texture; restore the original store")
            with Image.open(path) as image:
                result[row["id"]] = image.convert("RGBA")
            if native.image_digest(result[row["id"]]) != row["original_display_digest"]:
                raise ValueError(f"{path}: original texture has been modified")
        return result
    with source.open("rb") as stream:
        if native.hash_stream(stream) != native.SOURCE_SHA256:
            raise ValueError("Hair originals require the verified pristine ISO")
        entries = native.read_archive(stream)
        for row in rows:
            if entries.get(int(row["asset_hash"], 16)) != (row["iso_offset"], row["asset_size"]):
                raise ValueError("Created hair archive identity changed")
            _, data = native.source_bytes(stream, row)
            images, _, _, _ = native.texture_images(
                data, row["system"], row["video"], row["descriptor"], row["descriptor_offsets"])
            image = native.display(images[0])
            if native.image_digest(image) != row["original_display_digest"]:
                raise ValueError(f"{row['texture']}: original texture digest mismatch")
            result[row["id"]] = image
    if not dry_run:
        with tempfile.TemporaryDirectory(prefix="_hair_originals_pending_", dir=workspace) as temp:
            staged = Path(temp) / ORIGINALS
            staged.mkdir()
            for identity, image in result.items():
                image.save(staged / f"{identity}.png")
            staged.rename(directory)
    return result


def colourise(originals: list[Image.Image], target: tuple[int, int, int], strength: float) -> list[Image.Image]:
    if not math.isfinite(strength) or not 0 <= strength <= 1:
        raise ValueError("Strength must be between 0 and 1")
    arrays = [np.asarray(image.convert("RGBA")) for image in originals]
    histogram = np.zeros(256, dtype=np.float64)
    for array in arrays:
        light = np.rint(array[..., :3] @ np.array([0.2126, 0.7152, 0.0722])).astype(np.uint8)
        histogram += np.bincount(light.ravel(), weights=array[..., 3].ravel(), minlength=256)
    if not histogram.sum():
        raise ValueError("Hair colour slot has no visible pixels")
    reference = np.searchsorted(np.cumsum(histogram), histogram.sum() / 2) / 255
    hue, target_light, saturation = colorsys.rgb_to_hls(*(channel / 255 for channel in target))
    output = []
    for array in arrays:
        pixels, inverse = np.unique(array.reshape(-1, 4), axis=0, return_inverse=True)
        light = pixels[:, :3] @ np.array([0.2126, 0.7152, 0.0722]) / 255
        mapped = np.empty_like(light)
        below = light <= reference
        mapped[below] = light[below] * target_light / reference if reference else target_light
        mapped[~below] = (target_light + (light[~below] - reference) * (1 - target_light) /
                          (1 - reference)) if reference < 1 else target_light
        rgb = np.array([colorsys.hls_to_rgb(hue, float(value), saturation) for value in mapped]) * 255
        pixels[:, :3] = np.where(
            pixels[:, 3, None] > 0,
            np.rint(pixels[:, :3] * (1 - strength) + rgb * strength).clip(0, 255),
            pixels[:, :3]).astype(np.uint8)
        output.append(Image.fromarray(pixels[inverse].reshape(array.shape)))
    return output


def run(workspace: Path, source: Path, idx: int, target: str, *, strength: float = 1,
        force: bool = False, dry_run: bool = False) -> dict:
    native.validate_workspace(workspace)
    if idx not in (1, 2, 3):
        raise ValueError("Hair colour index must be 1, 2 or 3; black slot 0 is not supported")
    colour = parse_hex(target)
    if not math.isfinite(strength) or not 0 <= strength <= 1:
        raise ValueError("Strength must be between 0 and 1")
    rows = hair_rows(workspace)
    selected = [row for row in rows if row["texture"].startswith(f"hair{idx:02d}")]
    paths = native.scan(workspace, rows)
    if any(paths[row["id"]].suffix.lower() != ".png" for row in selected):
        raise ValueError("Hair masters must be PNG files")
    originals = load_originals(workspace, rows, source, dry_run=dry_run)
    state_path = workspace / ORIGINALS / STATE
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    if not isinstance(state, dict) or any(not isinstance(key, str) or not isinstance(value, str)
                                          for key, value in state.items()):
        raise ValueError(f"{state_path}: invalid hair recolouring state")
    conflicts = []
    for row in selected:
        with Image.open(paths[row["id"]]) as image:
            current = native.image_digest(image)
        if current not in (row["original_display_digest"], state.get(row["id"])):
            conflicts.append(str(paths[row["id"]]))
    if conflicts and not force:
        raise ValueError("Hair masters contain manual edits; back them up or pass --force: " + ", ".join(conflicts))
    generated = colourise([originals[row["id"]] for row in selected], colour, strength)
    if not dry_run:
        with tempfile.TemporaryDirectory(prefix="_haircolour_pending_", dir=workspace) as temp:
            for row, image in zip(selected, generated):
                image.save(Path(temp) / f"{row['id']}.png")
            for row in selected:
                (Path(temp) / f"{row['id']}.png").replace(paths[row["id"]])
            state.update({row["id"]: native.image_digest(image) for row, image in zip(selected, generated)})
            staged_state = Path(temp) / STATE
            staged_state.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            staged_state.replace(state_path)
    return {"slot": idx, "target": target, "strength": strength, "masters": len(selected),
            "dry_run": dry_run, "manual_edits_overwritten": conflicts}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idx", type=int, required=True, choices=(1, 2, 3))
    parser.add_argument("--target", required=True, help="target RGB colour, e.g. #76503A")
    parser.add_argument("--strength", type=float, default=1, help="recolour amount from 0 to 1 (default 1)")
    parser.add_argument("--workspace", type=Path, default=native.DEFAULT_WS)
    parser.add_argument("--iso-source", type=Path, default=SOURCE)
    parser.add_argument("--force", action="store_true", help="overwrite manually edited hair masters")
    parser.add_argument("--dry-run", action="store_true", help="validate without writing originals or masters")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.workspace, args.iso_source, args.idx, args.target, strength=args.strength,
                             force=args.force, dry_run=args.dry_run), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Hair recolouring failed: {error}\n")


if __name__ == "__main__":
    main()
