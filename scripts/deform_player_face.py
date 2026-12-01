"""Experimental 3DMM-to-donor position transfer for offline review only."""
import argparse
from collections import Counter
import hashlib
import json
import struct
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.interpolate import RBFInterpolator
from scipy.ndimage import maximum_filter

import face_embed
import face_transform_metadata
import fit_player_face as fit
from inspect_created_hair_surfaces import textured_surface_sources
import native_face_geometry as geometry
import native_texture
import player_texture_iso
import preview_player_head as preview
import reconstruct_player_face as reconstruction
from texture_catalogue import relative, texture_images


def reconstruction_landmarks(folder: Path, bfm_path: Path) -> np.ndarray:
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    obj = (folder / "face.obj").read_bytes()
    if hashlib.sha256(obj).hexdigest() != report.get("mesh_sha256"):
        raise ValueError("Reconstructed mesh fingerprint missing or different; regenerate the reconstruction")
    vertices = []
    for line in obj.decode("ascii").splitlines():
        if line.startswith("v "):
            fields = line.split()
            if len(fields) != 4:
                raise ValueError("Invalid reconstructed OBJ vertex")
            vertices.append([float(value) for value in fields[1:]])
    vertices = np.asarray(vertices, dtype=float)
    if vertices.shape != (38365, 3) or not np.isfinite(vertices).all():
        raise ValueError("Expected the complete 3DDFA_V2 face mesh")
    bfm = reconstruction.load_data(bfm_path, "bfm")
    indices = np.asarray(bfm["keypoints"]).reshape(-1, 3)
    if indices.shape != (68, 3) or not np.all(indices % 3 == [0, 1, 2]):
        raise ValueError("Unexpected 3DMM landmark indices")
    indices = indices // 3
    if np.any(indices < 0) or np.any(indices >= len(vertices)):
        raise ValueError("3DMM landmark indices outside reconstructed mesh")
    return vertices[indices, np.arange(3)]


def align_landmarks(model: np.ndarray, donor: np.ndarray) -> tuple[np.ndarray, float]:
    if (model.shape != (68, 3) or donor.shape != (68, 2)
            or not np.isfinite(model).all() or not np.isfinite(donor).all()):
        raise ValueError("Expected finite 68-point 3DMM and donor landmarks")
    source = model[:, :2]
    target = np.column_stack((donor[:, 0], -donor[:, 1]))
    a = source - source.mean(axis=0)
    b = target - target.mean(axis=0)
    denom = np.sum(a * a)
    if denom < 1e-8:
        raise ValueError("Degenerate 3DMM landmarks")
    u, singular, vt = np.linalg.svd(a.T @ b)
    correction = np.diag((1.0, np.linalg.det(u @ vt)))
    rotation = u @ correction @ vt
    scale = float(np.sum(singular * np.diag(correction)) / denom)
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Could not align face landmarks")
    aligned = scale * a @ rotation + target.mean(axis=0)
    return np.column_stack((aligned[:, 0], -aligned[:, 1])), scale


def landmark68(image) -> np.ndarray:
    bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    padding = max(bgr.shape[:2]) // 2
    padded = cv2.copyMakeBorder(bgr, padding, padding, padding, padding,
                                cv2.BORDER_CONSTANT, value=(255, 255, 255))
    faces = face_embed.app().get(padded)
    if len(faces) != 1:
        raise ValueError(f"Expected one detectable donor face; found {len(faces)}")
    points = np.asarray(faces[0].landmark_3d_68, dtype=float)[:, :2] - padding
    if points.shape != (68, 2) or not np.isfinite(points).all():
        raise ValueError("Invalid donor 3D-68 landmarks")
    return points


def deform(part: dict, depth: np.ndarray, donor: np.ndarray,
           model: np.ndarray) -> tuple[list[tuple[int, int, int]], dict]:
    if depth.ndim != 2 or depth.shape[0] != depth.shape[1]:
        raise ValueError("Expected a square donor depth buffer")
    size = depth.shape[0]
    positions, screen, _ = fit.projection(part, size)
    extent = max(np.ptp(positions[:, 0]), np.ptp(positions[:, 1]))
    units_per_pixel = extent / (size * .82)
    aligned, model_scale = align_landmarks(model, donor)
    residual = aligned - donor
    if np.max(np.linalg.norm(residual, axis=1)) > size * .1:
        raise ValueError("3DMM and donor landmarks differ too much to fit safely")
    eye_distance = np.linalg.norm(donor[36:42].mean(axis=0) - donor[42:48].mean(axis=0))
    if eye_distance < 8:
        raise ValueError("Donor eye landmarks are too close")
    nearest_depth = maximum_filter(depth, size=5, mode="constant", cval=-np.inf)
    xi = np.clip(np.rint(donor[:, 0]).astype(int), 0, size - 1)
    yi = np.clip(np.rint(donor[:, 1]).astype(int), 0, size - 1)
    donor_z = nearest_depth[yi, xi]
    valid = np.isfinite(donor_z)
    if np.count_nonzero(valid) < 60:
        raise ValueError("Too many donor landmarks lack visible depth")
    model_z = model[:, 2] * model_scale * units_per_pixel
    offset = np.median(donor_z[valid] - model_z[valid])
    depth_delta = model_z[valid] + offset - donor_z[valid]
    if np.max(np.abs(depth_delta)) > extent * .15:
        raise ValueError("3DMM and donor depths differ too much to fit safely")
    points = donor / eye_distance
    field_xy = RBFInterpolator(points, residual, kernel="thin_plate_spline", smoothing=.005)
    field_z = RBFInterpolator(points[valid], depth_delta, kernel="thin_plate_spline", smoothing=.005)
    region = np.zeros((size, size), dtype=np.uint8)
    cv2.fillConvexPoly(region, cv2.convexHull(np.rint(donor).astype(np.int32)), 1)
    outside = cv2.distanceTransform(1 - region, cv2.DIST_L2, 5)
    x = np.clip(np.rint(screen[:, 0]).astype(int), 0, size - 1)
    y = np.clip(np.rint(screen[:, 1]).astype(int), 0, size - 1)
    inside_image = ((screen[:, 0] >= 0) & (screen[:, 0] < size)
                    & (screen[:, 1] >= 0) & (screen[:, 1] < size))
    front_z = nearest_depth[y, x]
    visible = np.isfinite(front_z) & (np.abs(front_z - positions[:, 2]) <= extent * .03)
    weight = np.maximum(0, 1 - outside[y, x] / (size * .04)) * visible * inside_image
    xy = field_xy(screen / eye_distance)
    dz = field_z(screen / eye_distance)
    delta = np.column_stack((xy[:, 0] * units_per_pixel, -xy[:, 1] * units_per_pixel, dz))
    delta *= weight[:, None]
    maximum = float(np.max(np.linalg.norm(delta, axis=1)))
    if not np.isfinite(delta).all() or maximum > extent * .15:
        raise ValueError("Face deformation exceeds the experimental displacement limit")
    result = np.rint(positions + delta).astype(np.int64)
    if np.any(result < 0) or np.any(result > 65535):
        raise ValueError("Face deformation exceeds packed coordinate range")
    return [tuple(map(int, row)) for row in result], {
        "landmark_rms_pixels": float(np.sqrt(np.mean(np.sum(residual ** 2, axis=1)))),
        "max_displacement_native": maximum, "face_extent_native": float(extent),
        "modified_output_slots": int(np.count_nonzero(np.any(result != positions, axis=1))),
        "depth_landmarks": int(np.count_nonzero(valid)),
    }


def embed_face(asset: bytes, master: Image.Image) -> tuple[bytes, dict]:
    _, _, original, system, _ = player_texture_iso.texture_resource(asset, "face")
    video = len(original) - system
    descriptor = relative(original, 20, system)
    original_image = native_texture.display(texture_images(original, system, video, descriptor, [descriptor])[0][0])
    if master.mode != "RGBA" or master.size != original_image.size:
        raise ValueError("Face atlas must be RGBA and match the original dimensions")
    if master.getchannel("A").tobytes() != original_image.getchannel("A").tobytes():
        raise ValueError("Face atlas alpha differs from this player package")
    encoded, quality, _ = native_texture.encode(
        original, system, video, descriptor, [descriptor], master,
        preserve_transparent_rgb=True, refine_palette=True)
    patched, storage = player_texture_iso.replace_video(
        asset, "face", encoded[system:], repack_archive=True)
    if player_texture_iso.texture_resource(patched, "face")[2] != encoded:
        raise ValueError("Embedded face texture failed decoded readback")
    return patched, {"quality": quality, "storage": storage}


def changed_bindings(stream: bytes, positions: list[tuple[int, int, int]]) -> dict:
    original, _, _, sources = textured_surface_sources(stream)
    if len(positions) != len(original):
        raise ValueError("Position and binding slot counts differ")
    bindings = face_transform_metadata.source_bindings(stream)
    changed = {source: bindings[source] for source, before, after in zip(sources, original, positions)
               if before != after}
    blends = Counter(len(binding.blends) for binding in changed.values())
    return {"changed_position_sources": len(changed),
            "sources_by_blend_count": {str(count): blends[count] for count in sorted(blends)},
            "distinct_bindings": len(set(changed.values())),
            "primary_matrix_addresses": sorted({binding.matrix for binding in changed.values()})}


def run(iso: Path, pid: int, folder: Path, bfm: Path, output: Path, face: Path | None,
        *, embed_texture: bool = False) -> dict:
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    if not 0 <= pid <= 65535:
        raise ValueError("PID must be in 0..65535")
    if embed_texture and face is None:
        raise ValueError("Embedding a texture requires a face atlas")
    model = reconstruction_landmarks(folder, bfm)
    with iso.open("rb") as stream:
        entries = preview.read_archive(stream, verify_hash=False)
        assets = {side: preview.read_asset(stream, entries, preview.player_asset_name(pid, side))[1]
                  for side in ("h", "a")}
        resources = preview.resources(assets["h"])
        scene, system, _ = resources[b"SCNE", "hihead"]
        away_scene, away_system, _ = preview.resources(assets["a"])[b"SCNE", "hihead"]
        if scene != away_scene or system != away_system:
            raise ValueError("Home and away high-head scenes differ; cannot share this deformation")
        part = next(p for p in preview.scene_parts(scene, system) if p["material"] == "face")
        atlas = preview.texture(resources[b"TXTR", "face"], None, "face")
    image, depth = fit.render_face(part, atlas)
    donor = landmark68(image)
    positions, detail = deform(part, depth, donor, model)
    face_streams = [(start, size) for name, start, size in preview.scene_streams(scene, system)
                    if name == "face"]
    if len(face_streams) != 1:
        raise ValueError("Expected one high-head face stream")
    start, size = face_streams[0]
    detail["transform_bindings"] = changed_bindings(scene[start:start + size], positions)
    patches = {side: geometry.replace_asset_positions(asset, "hihead", positions)
               for side, asset in assets.items()}
    if not all(report["changed"] for _, report in patches.values()):
        raise ValueError("The estimated deformation did not change the donor mesh")
    texture_reports = {}
    if embed_texture:
        with Image.open(face) as file:
            master = file.copy()
        for side, (asset, patch) in patches.items():
            patched, texture_reports[side] = embed_face(asset, master)
            patches[side] = (patched, patch)
    output.mkdir(parents=True)
    asset_reports = {}
    for side, asset in assets.items():
        name = preview.player_asset_name(pid, side)
        modified, patch = patches[side]
        (output / name).write_bytes(modified)
        asset_reports[name] = {"input_sha256": hashlib.sha256(asset).hexdigest(),
                               "output_sha256": hashlib.sha256(modified).hexdigest(),
                               "native_patch": patch}
        if embed_texture:
            asset_reports[name]["face_texture"] = texture_reports[side]
    home_path = output / preview.player_asset_name(pid, "h")
    preview.export(iso, pid, "h", output / "preview", asset=home_path,
                   face_override=None if embed_texture else face)
    report = {"pid": pid, "assets": asset_reports, "reconstruction": str(folder.resolve()),
              "deformation": detail,
              "limitations": ["Offline preview only; not validated or installed in game.",
                              "High head only; low LOD, normals and animation are not updated.",
                              "The donor eye tiles, hair and hidden surfaces remain unchanged."]}
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso-source", required=True, type=Path)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--reconstruction", required=True, type=Path)
    parser.add_argument("--bfm", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--face", type=Path, help="Fitted face atlas for preview")
    parser.add_argument("--embed-face", action="store_true", help="Also encode the atlas into both experimental packages")
    args = parser.parse_args()
    try:
        report = run(args.iso_source, args.pid, args.reconstruction, args.bfm, args.out, args.face,
                     embed_texture=args.embed_face)
        print(json.dumps(report, indent=2))
        print(f"Open {args.out / 'preview' / 'index.html'}")
    except (OSError, ValueError, KeyError, struct.error) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
