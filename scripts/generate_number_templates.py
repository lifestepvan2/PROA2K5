"""Regenerate nine transparent 512x256 front-number area guides from native jersey UVs."""
import argparse
import json
from pathlib import Path
from typing import BinaryIO

import numpy as np
from PIL import Image

import jersey_numbers as numbers
import workspace_images
from inspect_created_hair_surfaces import textured_surface
from player_texture_iso import read_archive, read_asset

SOURCE = Path(r"C:\Tools\isos\ESPN NBA 2K5 (Europe).iso")
OUTPUT = numbers.CONFIG.parent
PALETTES = numbers.ROOT / "texture_workspace_ISO" / "team_palettes"
SLOTS = numbers.ROOT / "data" / "team_slots.csv"
SIZE = (512, 256)


def barycentric(points: np.ndarray, triangle: np.ndarray) -> np.ndarray | None:
    a, b, c = triangle
    matrix = np.column_stack((b - a, c - a))
    if abs(np.linalg.det(matrix)) < 1e-8:
        return None
    weights = (points - a) @ np.linalg.inv(matrix).T
    return np.column_stack((1 - weights.sum(axis=1), weights))


def jersey_positions(vertices: np.ndarray, uv: np.ndarray, faces: np.ndarray) -> np.ndarray:
    width, height = SIZE
    y, x = np.mgrid[:height, :width]
    pixels = np.column_stack((x.ravel() + .5, y.ravel() + .5))
    positions = np.full((width * height, 3), np.nan)
    for face in faces:
        coords = uv[face]
        # The back panel is the right half of the native atlas.
        if np.any(coords[:, 0] > .5):
            continue
        weights = barycentric(pixels, coords * SIZE)
        if weights is None:
            continue
        inside = np.all(weights >= -1e-8, axis=1)
        positions[inside] = weights[inside] @ vertices[face]
    return positions


def number_mapping(positions: np.ndarray, vertices: np.ndarray, faces: np.ndarray, max_gap: float):
    indices = np.full(len(positions), -1, dtype=int)
    weights = np.zeros((len(positions), 3))
    distances = np.full(len(positions), np.inf)
    for index, face in enumerate(faces):
        triangle = vertices[face]
        coordinates = barycentric(positions[:, :2], triangle[:, :2])
        if coordinates is None:
            continue
        inside = np.all(coordinates >= -1e-8, axis=1)
        depth = np.abs(coordinates @ triangle[:, 2] - positions[:, 2])
        selected = inside & (depth <= max_gap) & (depth < distances)
        indices[selected], weights[selected], distances[selected] = index, coordinates[selected], depth[selected]
    if not np.any(indices >= 0):
        raise ValueError("Native front-number panel could not be mapped onto the jersey atlas")
    return indices, weights


def render(uv: np.ndarray, settings: numbers.Variant) -> Image.Image:
    uv = numbers.transform(uv, settings)
    u, v = uv.T
    visible = (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1)
    digit_x = np.mod(u, .5) * 2
    # An illustrative 88 inside the full UV footprint, not a substitute font atlas.
    stroke = (digit_x < .15) | (digit_x > .85) | (v < .12) | (v > .88) | (np.abs(v - .5) < .06)
    rgba = np.zeros((len(uv), 4), dtype=np.uint8)
    rgba[visible] = (32, 200, 255, 64)
    rgba[visible & stroke] = (255, 255, 255, 192)
    return Image.fromarray(rgba.reshape(SIZE[1], SIZE[0], 4))


def number_coordinates(stream: BinaryIO, variants: dict[int, numbers.Variant],
                       selected: set[int], *, entries: dict | None = None) -> dict[int, np.ndarray]:
    if entries is None:
        entries = read_archive(stream)
    _, _, original, system, _ = numbers.read_scene(stream, entries, "frontend.iff", "hi_body", 0)
    streams = {name: data for name, _, data in numbers.scene_streams(original, system)}
    vertices, uv, faces = textured_surface(streams["uniform"])
    uniform_uv = (np.array(uv) - 32768) / 8192
    front_vertices = np.array(vertices)[uniform_uv[:, 0] <= .5]
    positions = jersey_positions(np.array(vertices), uniform_uv, np.array(faces))
    vertices, _, faces = textured_surface(streams[numbers.MATERIALS[0]])
    native_vertices, native_faces = np.array(vertices), np.array(faces)
    # Reject the far side of the torso when its X/Y projection overlaps the number panel.
    max_gap = float(np.linalg.norm(native_vertices[:, None] - front_vertices[None], axis=2).min(axis=1).max())
    indices, weights = number_mapping(positions, native_vertices, native_faces, max_gap)
    valid = indices >= 0
    result = {}
    for index in sorted(selected):
        name = numbers.MATERIALS[index]
        numbers.change_uv(streams[name], variants[index])
        vertices, uv, faces = textured_surface(streams[name])
        if not np.array_equal(vertices, native_vertices) or not np.array_equal(faces, native_faces):
            raise ValueError(f"{name}: high-detail number geometry differs")
        coords = np.full((len(positions), 2), np.nan)
        triangles = (np.array(uv) - 32768) / 2048
        coords[valid] = np.einsum("ni,nij->nj", weights[valid], triangles[native_faces[indices[valid]]])
        result[index] = numbers.transform(coords, variants[index])
    return result


def templates(stream: BinaryIO, variants: dict[int, numbers.Variant]) -> list[Image.Image]:
    entries = read_archive(stream)
    numbers.scene_edits(stream, entries, variants)
    coords = number_coordinates(stream, variants, set(range(len(numbers.MATERIALS))), entries=entries)
    return [render(coords[index], numbers.IDENTITY) for index in range(len(numbers.MATERIALS))]


def initialise_teams(stream: BinaryIO, workspace: Path = PALETTES, slots: Path = SLOTS) -> int:
    from lettering_workspace import assignments, save_controls
    from team_palettes import load, relative

    entries, ids = read_archive(stream), numbers.team_ids()
    changes = []
    for key, team in assignments(slots).items():
        if team is None:
            continue
        slot = int(key)
        path = workspace / relative(slot)
        before = path.read_bytes()
        config = load(workspace, slot)
        for side in ("home", "away"):
            if side not in config["uniforms"]:
                raise ValueError(f"{path}: missing {side} uniform")
            if "number_variant" in config["uniforms"][side]:
                continue
            name = f"u{'h' if side == 'home' else 'a'}{ids[slot]:03}.iff"
            paired = [numbers.uniform_data(read_asset(stream, entries, asset)[1])[2]
                      for asset in (name, "sel" + name)]
            if paired[0] != paired[1]:
                raise ValueError(f"{name}: game/preview front-number selectors disagree")
            config["uniforms"][side]["number_variant"] = paired[0]
        if json.loads(before) != config:
            changes.append((path, before, config))
    for path, before, config in changes:
        if path.read_bytes() != before:
            raise ValueError(f"{path}: document changed during number-selector initialization")
        save_controls(path, config)
    return len(changes)


def generate(source: Path = SOURCE, config: Path = numbers.CONFIG, output: Path = OUTPUT) -> list[Path]:
    variants = numbers.load_variants(config)
    with source.open("rb") as stream:
        images = templates(stream, variants)
    output.mkdir(parents=True, exist_ok=True)
    paths = []
    for index, image in enumerate(images):
        path = output / f"variant_{index}.png"
        workspace_images.replace(path, workspace_images.image_bytes(path, image))
        paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso-source", type=Path, default=SOURCE)
    parser.add_argument("--config", type=Path, default=numbers.CONFIG)
    parser.add_argument("--init-teams", action="store_true",
                        help="add missing ProA home/away selectors using native defaults; preserve existing edits")
    args = parser.parse_args()
    try:
        paths = generate(args.iso_source, args.config)
        if args.init_teams:
            with args.iso_source.open("rb") as stream:
                count = initialise_teams(stream)
            print(f"Initialized missing number selectors in {count} ProA team documents.")
    except (ValueError, OSError) as error:
        parser.exit(1, f"Number template generation refused: {error}\n")
    print(f"Generated {len(paths)} transparent {SIZE[0]}x{SIZE[1]} guides in {OUTPUT}")
    for path in paths:
        with Image.open(path) as image:
            if image.getbbox() is None:
                print(f"Warning: {path.name} has no visible front-number footprint; check offsets/scales.")


if __name__ == "__main__":
    main()
