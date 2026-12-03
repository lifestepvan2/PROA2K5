"""Experimental landmark-based portrait fitting for the offline head viewer.

    python scripts\\fit_player_face.py --iso-source PRISTINE.iso --portrait PHOTO.png --out NEW_FOLDER

The output is a preview and editable atlas, not an ISO patch or a trained model.
InsightFace's existing buffalo_l model and the existing embedding cache are required.
"""
import argparse
import hashlib
import json
import math
import struct
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import Delaunay, QhullError

import face_embed
import face_parsing
import preview_player_head as preview
import portrait_lighting
import skin_tones
from inventory_lettering_iso import asset_hash

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "face_match" / "embeddings.npz"


def detect(image: Image.Image) -> dict:
    rgb = np.asarray(image.convert("RGB"))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    padding = max(bgr.shape[:2]) // 2
    padded = cv2.copyMakeBorder(bgr, padding, padding, padding, padding,
                                cv2.BORDER_CONSTANT, value=(255, 255, 255))
    face = face_embed.single_face(face_embed.app().get(padded))
    points = np.asarray(face.landmark_2d_106, dtype=np.float64) - padding
    eyes = np.asarray(face.kps[:2], dtype=np.float64) - padding
    if points.shape != (106, 2) or not np.isfinite(points).all() or np.linalg.norm(eyes[1] - eyes[0]) < 8:
        raise ValueError("Invalid or too-small dense face landmarks")
    skin = face_embed.skin_lab(padded, face, lightness_quantile=.75)
    if skin.shape != (3,) or not np.isfinite(skin).all():
        raise ValueError("Invalid portrait complexion estimate")
    return {"points": points, "eyes": eyes, "embedding": np.asarray(face.normed_embedding),
            "pose": np.asarray(face.pose, dtype=float), "score": float(face.det_score),
            "skin_lab": np.array([skin[0] * 100 / 255, skin[1] - 128, skin[2] - 128])}


def aligned(points: np.ndarray, eyes: np.ndarray) -> np.ndarray:
    delta = eyes[1] - eyes[0]
    scale = np.linalg.norm(delta)
    if scale < 1:
        raise ValueError("Eye landmarks are too close")
    rotation = np.array([[delta[0], delta[1]], [-delta[1], delta[0]]]) / scale
    return (points - eyes.mean(axis=0)) @ rotation.T / scale


def fit_score(target: dict, donor: dict) -> float:
    a = aligned(target["points"], target["eyes"])
    b = aligned(donor["points"], donor["eyes"])
    return float(np.sqrt(np.mean(np.sum((a - b) ** 2, axis=1))))


def hair_mask(image: Image.Image, face: dict) -> np.ndarray:
    """Approximate dark-hair silhouette in eye-aligned portrait coordinates."""
    eyes = face["eyes"]
    delta = eyes[1] - eyes[0]
    scale = np.linalg.norm(delta)
    if scale < 1:
        raise ValueError("Eye landmarks are too close for hair analysis")
    right = delta / scale
    down = np.array([-right[1], right[0]])
    center = eyes.mean(axis=0)
    xx, yy = np.meshgrid(np.linspace(-1.3, 1.3, 80), np.linspace(-2.2, -.3, 64))
    coords = center + scale * (xx[..., None] * right + yy[..., None] * down)
    rgb = np.asarray(image.convert("RGB"))
    sample = cv2.remap(rgb, coords[..., 0].astype(np.float32), coords[..., 1].astype(np.float32),
                       cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    skin_coords = center + scale * np.array([-.35 * right + .6 * down, .35 * right + .6 * down])
    sx = np.clip(np.rint(skin_coords[:, 0]).astype(int), 0, rgb.shape[1] - 1)
    sy = np.clip(np.rint(skin_coords[:, 1]).astype(int), 0, rgb.shape[0] - 1)
    skin = cv2.cvtColor(rgb[sy, sx].reshape(1, 2, 3), cv2.COLOR_RGB2GRAY).mean()
    gray = cv2.cvtColor(sample, cv2.COLOR_RGB2GRAY)
    return gray < min(170, max(25, skin - 30))


def hair_distance(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        raise ValueError("Hair mask dimensions differ")
    union = np.count_nonzero(a | b)
    return 0.0 if not union else 1 - np.count_nonzero(a & b) / union


def donor_score(candidate: dict, hair_weight: float) -> float:
    return (candidate["landmark_error"] + hair_weight * candidate["hair_error"]
            + .003 * max(candidate["skin_error"] - 8, 0))


def projection(part: dict, size: int, angles: tuple[float, float] = (0, 0)) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    positions = np.asarray(part["positions"], dtype=float)
    if angles != (0, 0):
        pitch, yaw = np.radians(angles)
        positions = positions - 32768
        x, y, z = positions.T
        rx = np.cos(yaw) * x + np.sin(yaw) * z
        rz = -np.sin(yaw) * x + np.cos(yaw) * z
        positions = np.column_stack((rx, np.cos(pitch) * y - np.sin(pitch) * rz,
                                     np.sin(pitch) * y + np.cos(pitch) * rz))
    lo, hi = positions.min(axis=0), positions.max(axis=0)
    span = max(hi[0] - lo[0], hi[1] - lo[1])
    if span <= 0:
        raise ValueError("Degenerate face surface")
    scale = size * .82 / span
    center = (lo + hi) / 2
    return (positions,
            np.column_stack((size / 2 + (positions[:, 0] - center[0]) * scale,
                             size / 2 - (positions[:, 1] - center[1]) * scale)),
            (np.asarray(part["uvs"], dtype=float) - 32768) / 8192)


def render_face(part: dict, atlas: Image.Image, size: int = 512, *,
                angles: tuple[float, float] = (0, 0)) -> tuple[Image.Image, np.ndarray]:
    """Render the front-most face surfaces and record their unwrapped native UVs."""
    positions, projected, uvs = projection(part, size, angles)
    triangles = np.asarray(part["triangles"], dtype=np.int32)
    if len(triangles) == 0:
        raise ValueError("Empty or degenerate face surface")
    depth = np.full((size, size), -np.inf)
    uvmap = np.full((size, size, 2), np.nan, dtype=np.float32)
    for tri in triangles:
        coords = projected[tri]
        x0, y0 = np.maximum(np.floor(coords.min(axis=0)).astype(int), 0)
        x1, y1 = np.minimum(np.ceil(coords.max(axis=0)).astype(int), size - 1)
        if x1 < x0 or y1 < y0:
            continue
        x, y = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
        a, b, c = coords
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-8:
            continue
        wa = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / den
        wb = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / den
        wc = 1 - wa - wb
        z = wa * positions[tri[0], 2] + wb * positions[tri[1], 2] + wc * positions[tri[2], 2]
        region = depth[y0:y1 + 1, x0:x1 + 1]
        visible = (wa >= 0) & (wb >= 0) & (wc >= 0) & (z > region)
        region[visible] = z[visible]
        uvregion = uvmap[y0:y1 + 1, x0:x1 + 1]
        for axis in (0, 1):
            values = wa * uvs[tri[0], axis] + wb * uvs[tri[1], axis] + wc * uvs[tri[2], axis]
            uvregion[..., axis][visible] = values[visible]
    present = np.isfinite(uvmap[..., 0])
    xy = np.where(present[..., None], uvmap, 0)
    texture = np.asarray(atlas.convert("RGB"))
    sampled = cv2.remap(texture, (xy[..., 0] * texture.shape[1]).astype(np.float32),
                        (xy[..., 1] * texture.shape[0]).astype(np.float32),
                        cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    sampled[~present] = (240, 240, 240)
    return Image.fromarray(sampled), depth


def forehead(points: np.ndarray, eyes: np.ndarray) -> np.ndarray:
    """Extrapolate a short forehead strip above the detected eyebrows."""
    brow = points[np.r_[43:52, 97:106]]
    left, right = brow[:, 0].min(), brow[:, 0].max()
    top = np.percentile(brow[:, 1], 15) - .45 * np.linalg.norm(eyes[1] - eyes[0])
    return np.column_stack((np.linspace(left, right, 7), np.full(7, top)))


def skin_forehead(face: dict, labels: np.ndarray) -> tuple[np.ndarray, dict]:
    """Follow visible skin above the brows, stopping at hair or headwear."""
    points = np.asarray(face["points"], dtype=float)
    eyes = np.asarray(face["eyes"], dtype=float)
    if (points.shape != (106, 2) or eyes.shape != (2, 2) or labels.ndim != 2
            or not np.isfinite(points).all() or not np.isfinite(eyes).all()):
        raise ValueError("Invalid landmarks or labels for forehead projection")
    distance = np.linalg.norm(eyes[1] - eyes[0])
    if distance < 8:
        raise ValueError("Eyes too close for forehead projection")
    brow = aligned(points[np.r_[43:52, 97:106]], eyes)
    xs = np.linspace(brow[:, 0].min(), brow[:, 0].max(), 9)
    top = float(np.percentile(brow[:, 1], 15)) - .04
    ys = np.arange(top, top - 2, -1 / distance)
    right = (eyes[1] - eyes[0]) / distance
    down = np.array([-right[1], right[0]])
    center = eyes.mean(axis=0)
    anchors = []
    occluded = []
    for index, x in enumerate(xs):
        coords = center + distance * (
            (x + np.linspace(-.025, .025, 5))[None, :, None] * right
            + ys[:, None, None] * down)
        sampled = cv2.remap(labels.astype(np.float32), coords[..., 0].astype(np.float32),
                             coords[..., 1].astype(np.float32), cv2.INTER_NEAREST,
                             borderMode=cv2.BORDER_CONSTANT)
        skin = (np.mean(sampled == 1, axis=1) >= .6).astype(np.uint8)[:, None]
        skin = cv2.morphologyEx(skin, cv2.MORPH_CLOSE, np.ones((3, 1), np.uint8),
                                borderType=cv2.BORDER_REPLICATE)[:, 0]
        starts = np.flatnonzero(skin[:max(1, round(distance * .25))])
        y = top
        if not len(starts):
            occluded.append(index)
        else:
            end = int(starts[0])
            while end + 1 < len(skin) and skin[end + 1]:
                end += 1
            y = min(top, ys[end] + max(1, .02 * distance) / distance)
        anchors.append(center + distance * (x * right + y * down))
    if len(occluded) > 6:
        raise ValueError("Too little visible forehead skin for extended projection")
    anchors = np.asarray(anchors)
    return anchors, {"anchors": anchors.tolist(), "occluded_columns": occluded}


def image_warp(image: Image.Image, target: dict, donor: dict, shape: tuple[int, int], *,
               portrait_mask: np.ndarray | None = None,
               forehead_points: tuple[np.ndarray, np.ndarray] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Map the portrait to the donor's projected landmark triangles."""
    if forehead_points is None:
        forehead_points = (forehead(target["points"], target["eyes"]),
                           forehead(donor["points"], donor["eyes"]))
    source_forehead, dest_forehead = (np.asarray(points) for points in forehead_points)
    if (source_forehead.ndim != 2 or source_forehead.shape[1] != 2
            or source_forehead.shape != dest_forehead.shape or len(source_forehead) < 3):
        raise ValueError("Invalid paired forehead anchors")
    source = np.vstack((target["points"], source_forehead))
    dest = np.vstack((donor["points"], dest_forehead))
    if not np.isfinite(source).all() or not np.isfinite(dest).all():
        raise ValueError("Non-finite landmarks")
    try:
        triangulation = Delaunay(dest)
    except QhullError as error:
        raise ValueError("Cannot triangulate donor face landmarks") from error
    height, width = shape
    mapx = np.full((height, width), -1, dtype=np.float32)
    mapy = np.full((height, width), -1, dtype=np.float32)
    for indices in triangulation.simplices:
        triangle = dest[indices]
        x0, y0 = np.maximum(np.floor(triangle.min(axis=0)).astype(int), 0)
        x1, y1 = np.minimum(np.ceil(triangle.max(axis=0)).astype(int), (width - 1, height - 1))
        if x1 < x0 or y1 < y0:
            continue
        x, y = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
        a, b, c = triangle
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-8:
            continue
        wa = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / den
        wb = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / den
        wc = 1 - wa - wb
        inside = (wa >= 0) & (wb >= 0) & (wc >= 0)
        for out, axis in ((mapx, 0), (mapy, 1)):
            values = wa * source[indices[0], axis] + wb * source[indices[1], axis] + wc * source[indices[2], axis]
            region = out[y0:y1 + 1, x0:x1 + 1]
            region[inside] = values[inside]
    rgb = np.asarray(image.convert("RGB"))
    valid = (mapx >= 0) & (mapy >= 0) & (mapx < rgb.shape[1] - 1) & (mapy < rgb.shape[0] - 1)
    mapped = cv2.remap(rgb, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    alpha = np.minimum(cv2.distanceTransform(valid.astype(np.uint8), cv2.DIST_L2, 5) / 10, 1)
    if portrait_mask is not None:
        if (portrait_mask.shape != rgb.shape[:2] or not np.isfinite(portrait_mask).all()
                or np.any(portrait_mask < 0) or np.any(portrait_mask > 1)):
            raise ValueError("Invalid portrait face mask")
        alpha *= cv2.remap(portrait_mask.astype(np.float32), mapx, mapy, cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_CONSTANT)
    eye_distance = np.linalg.norm(target["eyes"][1] - target["eyes"][0])
    brow = target["points"][np.r_[43:52, 97:106]]
    brow_top = np.percentile(brow[:, 1], 20)
    forehead_weight = np.clip((brow_top + .04 * eye_distance - mapy) / (.15 * eye_distance), 0, 1)
    lightness = cv2.cvtColor(mapped, cv2.COLOR_RGB2LAB)[..., 0].astype(float) * 100 / 255
    skin_weight = np.clip((lightness - (target["skin_lab"][0] - 25)) / 10, 0, 1)
    alpha *= 1 - forehead_weight * (1 - skin_weight)
    return mapped, alpha


def blend_face_atlas(original: np.ndarray, portrait: np.ndarray,
                     coverage: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Match low-frequency skin colour and soften the boundary without touching alpha."""
    weight = coverage.astype(np.float32)
    if not np.any(weight > 0):
        raise ValueError("Portrait projection did not cover the atlas")
    source = portrait.astype(np.float32)
    donor = original[..., :3].astype(np.float32)
    support = cv2.GaussianBlur(weight, (0, 0), 12)
    source_mean = cv2.GaussianBlur(source * weight[..., None], (0, 0), 12)
    donor_mean = cv2.GaussianBlur(donor * weight[..., None], (0, 0), 12)
    correction = np.divide(donor_mean - source_mean, support[..., None],
                           out=np.zeros_like(source_mean), where=support[..., None] > 1e-5)
    correction = np.clip(correction, -48, 48)
    distance = cv2.distanceTransform((weight > 0).astype(np.uint8), cv2.DIST_L2, 5)
    strength = .5 + .5 * np.exp(-distance / 12)
    matched = np.clip(source + correction * strength[..., None], 0, 255)
    feather = np.clip(distance / 8, 0, 1)
    feather = feather * feather * (3 - 2 * feather)
    opacity = weight * feather
    result = original.copy()
    result[..., :3] = np.clip(np.rint(matched * opacity[..., None]
                                      + donor * (1 - opacity[..., None])), 0, 255).astype(np.uint8)
    return result, opacity


def feature_only_portrait(image: Image.Image, face: dict, labels: np.ndarray,
                          donor_skin: np.ndarray) -> tuple[Image.Image, np.ndarray]:
    """Flatten parsed skin and retain facial features within conservative masks."""
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32)
    points = np.asarray(face["points"], dtype=float)
    eyes = np.asarray(face["eyes"], dtype=float)
    donor_skin = np.asarray(donor_skin, dtype=float)
    if (labels.shape != rgb.shape[:2] or points.shape != (106, 2) or eyes.shape != (2, 2)
            or donor_skin.shape != (3,) or not np.isfinite(points).all()
            or not np.isfinite(eyes).all() or not np.isfinite(donor_skin).all()
            or np.any(donor_skin < 0) or np.any(donor_skin > 255)):
        raise ValueError("Invalid feature-only portrait inputs")
    distance = np.linalg.norm(eyes[1] - eyes[0])
    if distance < 8:
        raise ValueError("Eyes too close for feature-only portrait")
    skin = labels == 1
    sample = rgb[skin]
    if len(sample) < 100:
        raise ValueError("Face parser detected too little skin for feature-only portrait")
    light = cv2.cvtColor((sample / 255).reshape(1, -1, 3), cv2.COLOR_RGB2LAB)[0, :, 0]
    low, high = np.percentile(light, [60, 80])
    color = np.median(sample[(light >= low) & (light <= high)], axis=0)

    features = np.isin(labels, (2, 3, 4, 5, 11, 12, 13))
    yy = np.arange(image.height)[:, None]
    xx = np.arange(image.width)[None, :]
    mouth_left, mouth_top = points[52:71].min(axis=0)
    mouth_right, mouth_bottom = points[52:71].max(axis=0)
    central = (xx > mouth_left - distance * .25) & (xx < mouth_right + distance * .25)
    beard_zone = (yy > mouth_top - .2 * distance) & ((yy > mouth_bottom) | central)
    luminance = cv2.cvtColor(rgb / 255, cv2.COLOR_RGB2GRAY)
    reference = float(cv2.cvtColor(np.uint8([[color]]), cv2.COLOR_RGB2GRAY)[0, 0]) / 255
    beard = skin & beard_zone & (luminance < reference * .52)
    connected = cv2.morphologyEx(beard.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, components = cv2.connectedComponents(connected)
    seeds = central & (yy > mouth_top - .2 * distance) & (yy < mouth_bottom + .3 * distance)
    accepted = np.unique(components[seeds & beard])
    beard &= np.isin(components, accepted[accepted != 0])
    features |= beard
    if not features.any():
        raise ValueError("Face parser detected no usable facial features")
    mask = cv2.GaussianBlur(features.astype(np.float32), (0, 0), 1.2)
    result = color * (1 - mask[..., None]) + rgb * mask[..., None]
    nose = labels == 10
    if nose.any():
        smooth = cv2.GaussianBlur(rgb, (0, 0), max(1, distance * .12))
        detail = np.clip(rgb - smooth, -30, 30)
        nose_mask = cv2.GaussianBlur(nose.astype(np.float32), (0, 0), 1)
        result += detail * nose_mask[..., None] * .6
    result += donor_skin - color
    return Image.fromarray(np.uint8(np.clip(result, 0, 255))), features


def blend_flat_atlas(original: np.ndarray, portrait: np.ndarray,
                     coverage: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    weight = coverage.astype(np.float32)
    if not np.any(weight > 0):
        raise ValueError("Portrait projection did not cover the atlas")
    distance = cv2.distanceTransform((weight > 0).astype(np.uint8), cv2.DIST_L2, 5)
    feather = np.clip(distance / 8, 0, 1)
    opacity = weight * feather * feather * (3 - 2 * feather)
    result = original.copy()
    result[..., :3] = np.clip(np.rint(portrait * opacity[..., None]
                                      + original[..., :3] * (1 - opacity[..., None])), 0, 255).astype(np.uint8)
    return result, opacity


def project_atlas(atlas: Image.Image, mapped: np.ndarray, alpha: np.ndarray,
                  part: dict, depth: np.ndarray, *,
                  angles: tuple[float, float] = (0, 0),
                  flat_skin: bool = False) -> tuple[Image.Image, np.ndarray]:
    """Rasterize native UV triangles and sample the visible front projection."""
    original = np.asarray(atlas.convert("RGBA")).copy()
    height, width = original.shape[:2]
    if (width, height) != (256, 256):
        raise ValueError("Only 256x256 NBA face atlases are supported")
    if depth.shape[0] != depth.shape[1] or alpha.shape != depth.shape or mapped.shape[:2] != depth.shape:
        raise ValueError("Projection dimensions differ")
    positions, screen, uv = projection(part, depth.shape[0], angles)
    colors = np.zeros((height, width, 3), dtype=float)
    alpha_sum = np.zeros((height, width), dtype=float)
    weight_sum = np.zeros((height, width), dtype=float)
    tolerance = max(1.0, np.ptp(positions[:, 2]) * .015)
    for tri in part["triangles"]:
        p = positions[list(tri)]
        normal = np.cross(p[1] - p[0], p[2] - p[0])
        length = np.linalg.norm(normal)
        facing = abs(normal[2]) / length if length else 0
        if facing < .08:
            continue
        tex = uv[list(tri)]
        for tile_y in range(math.floor(tex[:, 1].min()), math.floor(tex[:, 1].max()) + 1):
            for tile_x in range(math.floor(tex[:, 0].min()), math.floor(tex[:, 0].max()) + 1):
                triangle = (tex - (tile_x, tile_y)) * (width, height)
                x0, y0 = np.maximum(np.floor(triangle.min(axis=0)).astype(int), 0)
                x1, y1 = np.minimum(np.ceil(triangle.max(axis=0)).astype(int), (width - 1, height - 1))
                if x1 < x0 or y1 < y0:
                    continue
                x, y = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
                a, b, c = triangle
                den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
                if abs(den) < 1e-8:
                    continue
                wa = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / den
                wb = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / den
                wc = 1 - wa - wb
                sx = wa * screen[tri[0], 0] + wb * screen[tri[1], 0] + wc * screen[tri[2], 0]
                sy = wa * screen[tri[0], 1] + wb * screen[tri[1], 1] + wc * screen[tri[2], 1]
                ix, iy = np.floor(sx).astype(int), np.floor(sy).astype(int)
                valid = ((wa >= 0) & (wb >= 0) & (wc >= 0)
                         & (ix >= 0) & (iy >= 0) & (ix < depth.shape[1]) & (iy < depth.shape[0]))
                safe_x = np.clip(ix, 0, depth.shape[1] - 1)
                safe_y = np.clip(iy, 0, depth.shape[0] - 1)
                z = wa * p[0, 2] + wb * p[1, 2] + wc * p[2, 2]
                valid &= np.abs(depth[safe_y, safe_x] - z) <= tolerance
                if not valid.any():
                    continue
                mx, my = (sx - .5).astype(np.float32), (sy - .5).astype(np.float32)
                opacity = cv2.remap(alpha, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
                sample = cv2.remap(mapped, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
                weight = valid * facing
                weighted_alpha = weight * opacity
                alpha_sum[y0:y1 + 1, x0:x1 + 1] += weighted_alpha
                weight_sum[y0:y1 + 1, x0:x1 + 1] += weight
                colors[y0:y1 + 1, x0:x1 + 1] += sample * weighted_alpha[..., None]
    coverage = np.zeros_like(alpha_sum)
    np.divide(alpha_sum, weight_sum, out=coverage, where=weight_sum > 0)
    # Keep the separate eye/teeth/mouth tiles until their mapping is validated.
    coverage[:100, 128:] = 0
    if not np.any(coverage > .1):
        raise ValueError("Portrait projection did not cover the atlas")
    rgb = np.zeros_like(colors)
    np.divide(colors, alpha_sum[..., None], out=rgb, where=alpha_sum[..., None] > 0)
    blend = blend_flat_atlas if flat_skin else blend_face_atlas
    blended, coverage = blend(original, rgb, coverage)
    return Image.fromarray(blended), coverage


def shortlist(embedding: np.ndarray, entries: dict, limit: int, include: list[int]) -> list[tuple[int, float]]:
    if not 1 <= limit <= 479:
        raise ValueError("Candidate count must be in 1..479")
    with np.load(CACHE) as cache:
        values = [(int(key[4:]), float(embedding @ cache[key])) for key in cache.files
                  if key.startswith("tex:") and asset_hash(preview.player_asset_name(int(key[4:]), "h")) in entries]
    scores = dict(values)
    missing = [pid for pid in include if pid not in scores]
    if missing:
        raise ValueError(f"Included PIDs missing from embedding cache or ISO: {missing}")
    best = sorted(values, key=lambda row: (-row[1], row[0]))[:limit]
    selected = {pid for pid, _ in best}
    return best + [(pid, scores[pid]) for pid in include if pid not in selected]


def run(source: Path, portrait_path: Path, output: Path, *, limit: int = 12,
        include: list[int] | None = None, selected_pid: int | None = None,
        hair_weight: float = .05, parser_model: Path | None = None,
        reference_pid: int | None = None, atlas_mode: str | None = None,
        prepared_portrait: Path | None = None, full_forehead: bool = False) -> dict:
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    if not math.isfinite(hair_weight) or not 0 <= hair_weight <= 1:
        raise ValueError("Hair weight must be in 0..1")
    if atlas_mode is None:
        atlas_mode = "hybrid" if prepared_portrait is not None else ("features" if parser_model is not None else "photo")
    if atlas_mode not in ("photo", "features", "hybrid"):
        raise ValueError("Atlas mode must be photo, features or hybrid")
    if atlas_mode == "features" and parser_model is None:
        raise ValueError("Feature-only atlas requires --parser-model")
    if atlas_mode == "hybrid" and (prepared_portrait is None or parser_model is None):
        raise ValueError("Hybrid atlas requires --prepared-portrait and --parser-model")
    if prepared_portrait is not None and atlas_mode != "hybrid":
        raise ValueError("--prepared-portrait requires hybrid atlas mode")
    if full_forehead and parser_model is None:
        raise ValueError("--full-forehead requires --parser-model")
    with Image.open(portrait_path) as file:
        portrait = Image.new("RGB", file.size, "white")
        rgba = file.convert("RGBA")
        portrait.paste(rgba, mask=rgba.getchannel("A"))
    target = detect(portrait)
    texture_portrait = portrait
    preparation = None
    skin_weight = None
    if prepared_portrait is not None:
        texture_portrait, skin_weight, preparation = portrait_lighting.load_prepared(prepared_portrait, portrait_path)
        if np.count_nonzero(skin_weight > .5) < 100:
            raise ValueError("Prepared portrait has too little reliable skin")
        lab = skin_tones.color.rgb2lab(np.asarray(texture_portrait, dtype=float) / 255)
        target = {**target, "skin_lab": np.median(lab[skin_weight > .5], axis=0)}
    labels = None
    portrait_mask = None
    if parser_model is not None:
        labels, portrait_mask = face_parsing.portrait_labels_and_mask(portrait, target, parser_model)
    target_hair = hair_mask(portrait, target)
    candidates = []
    failures = []
    with source.open("rb") as stream:
        entries = preview.read_archive(stream, verify_hash=False)
        reference = None
        target_skin = target["skin_lab"]
        if reference_pid is not None:
            asset = preview.player_asset_name(reference_pid, "h")
            _, reference_package = preview.read_asset(stream, entries, asset)
            reference_resources = preview.resources(reference_package)
            try:
                neck_resource = reference_resources[b"TXTR", "neck"]
            except KeyError as error:
                raise ValueError(f"Reference PID {reference_pid} has no neck texture") from error
            reference_neck = preview.texture(neck_resource, None, "neck").convert("RGB")
            target_skin = skin_tones.skin_lab(reference_neck)
            reference = {"pid": reference_pid, "asset": asset,
                         "neck_rgb_sha256": hashlib.sha256(reference_neck.tobytes()).hexdigest(),
                         "neck_lab": target_skin.tolist()}
        required = list(dict.fromkeys((include or []) + ([selected_pid] if selected_pid is not None else [])))
        chosen = shortlist(target["embedding"], entries, limit, required)
        for pid, similarity in chosen:
            try:
                _, package = preview.read_asset(stream, entries, preview.player_asset_name(pid, "h"))
                found = preview.resources(package)
                parts = preview.scene_parts(*found[b"SCNE", "hihead"][:2])
                face = next(part for part in parts if part["material"] == "face")
                atlas = preview.texture(found[b"TXTR", "face"], None, "face")
                neck = preview.texture(found[b"TXTR", "neck"], None, "neck").convert("RGB")
                neck_lab = skin_tones.skin_lab(neck)
                rendered, depth = render_face(face, atlas)
                landmarks = detect(rendered)
                angles = (0.0, 0.0)
                if max(abs(target["pose"][0]), abs(target["pose"][1])) > 12:
                    angles = (float(np.clip(-(target["pose"][0] - landmarks["pose"][0]), -50, 50)),
                              float(np.clip((target["pose"][1] - landmarks["pose"][1]) / 1.2, -50, 50)))
                    rendered, depth = render_face(face, atlas, angles=angles)
                    landmarks = detect(rendered)
                candidates.append({"pid": pid, "embedding_similarity": similarity,
                                   "landmark_error": fit_score(target, landmarks), "render": rendered,
                                   "atlas": atlas, "depth": depth, "face": face, "landmarks": landmarks,
                                   "angles": angles,
                                   "skin_error": float(np.linalg.norm(target_skin - neck_lab)),
                                   "neck_lab": neck_lab.tolist(),
                                   "hair_error": hair_distance(target_hair, hair_mask(rendered, landmarks))})
            except (ValueError, KeyError, struct.error) as error:
                failures.append({"pid": pid, "error": str(error)})
    if not candidates:
        raise ValueError(f"No candidate faces could be fitted: {failures}")
    candidates.sort(key=lambda row: (donor_score(row, hair_weight), row["pid"]))
    if selected_pid is not None:
        matches = [row for row in candidates if row["pid"] == selected_pid]
        if not matches:
            raise ValueError(f"Selected PID {selected_pid} was not fitted; include it in the shortlist")
        best = matches[0]
    else:
        best = candidates[0]
    feature_mask = None
    warp_target = target
    colour_match = None
    if atlas_mode == "features":
        if labels is None:
            raise ValueError("Feature-only atlas requires parsed portrait labels")
        neck_lab = np.asarray(best["neck_lab"])
        donor_skin = skin_tones.color.lab2rgb(neck_lab.reshape(1, 1, 3))[0, 0] * 255
        portrait, feature_mask = feature_only_portrait(portrait, target, labels, donor_skin)
        warp_target = {**target, "skin_lab": neck_lab}
    elif atlas_mode == "hybrid":
        if skin_weight is None:
            raise ValueError("Hybrid atlas requires prepared skin weights")
        neck_lab = np.asarray(best["neck_lab"])
        donor_skin = skin_tones.color.lab2rgb(neck_lab.reshape(1, 1, 3))[0, 0] * 255
        portrait, colour_match = portrait_lighting.match_skin(texture_portrait, skin_weight, donor_skin)
        warp_target = {**target, "skin_lab": neck_lab}
    forehead_points = None
    forehead_report = None
    if full_forehead:
        if labels is None or parser_model is None:
            raise ValueError("Extended forehead projection requires parsed skin")
        donor_labels, _ = face_parsing.portrait_labels_and_mask(best["render"], best["landmarks"], parser_model)
        source_anchors, source_info = skin_forehead(target, labels)
        donor_anchors, donor_info = skin_forehead(best["landmarks"], donor_labels)
        forehead_points = (source_anchors, donor_anchors)
        forehead_report = {"method": "paired visible-skin boundaries", "source": source_info, "donor": donor_info}
    mapped, alpha = image_warp(portrait, warp_target, best["landmarks"], best["depth"].shape,
                               portrait_mask=portrait_mask, forehead_points=forehead_points)
    atlas, coverage = project_atlas(best["atlas"], mapped, alpha, best["face"], best["depth"],
                                    angles=best["angles"], flat_skin=atlas_mode in ("features", "hybrid"))
    output.mkdir(parents=True)
    atlas_path = output / "fitted_face.png"
    atlas.save(atlas_path)
    Image.fromarray(np.uint8(np.clip(coverage * 255, 0, 255))).save(output / "atlas_coverage.png")
    Image.fromarray(target_hair.astype(np.uint8) * 255).save(output / "portrait_hair_mask.png")
    if portrait_mask is not None:
        Image.fromarray(np.uint8(np.rint(portrait_mask * 255))).save(output / "portrait_face_mask.png")
    if feature_mask is not None:
        portrait.save(output / "portrait_flat_features.png")
        Image.fromarray(feature_mask.astype(np.uint8) * 255).save(output / "portrait_features_mask.png")
    if preparation is not None:
        portrait.save(output / "portrait_hybrid.png")
    sheet = Image.new("RGB", (4 * 256, math.ceil(len(candidates) / 4) * 280), "white")
    draw = ImageDraw.Draw(sheet)
    for i, row in enumerate(candidates):
        x, y = (i % 4) * 256, (i // 4) * 280
        sheet.paste(row["render"].resize((256, 256)), (x, y + 24))
        draw.text((x + 4, y + 4), f"PID {row['pid']}  shape {row['landmark_error']:.3f}  hair {row['hair_error']:.2f}", fill="black")
    sheet.save(output / "candidates.png")
    report = {"portrait": str(portrait_path.resolve()), "portrait_sha256": hashlib.sha256(portrait_path.read_bytes()).hexdigest(),
              "selected_pid": best["pid"], "selection": "explicit" if selected_pid is not None else
              ("landmark, hair and reference-neck complexion error" if reference else
               "landmark, hair and neck complexion error"),
              "portrait_skin_lab": target["skin_lab"].tolist(),
              "complexion_reference": reference,
              "atlas_mode": atlas_mode,
              "forehead_projection": forehead_report,
              "lighting_preparation": preparation, "hybrid_colour_match": colour_match,
              "portrait_parser_sha256": face_parsing.MODEL_SHA256 if parser_model is not None else None,
              "hair_weight": hair_weight, "portrait_hair_mask_fraction": float(target_hair.mean()),
              "projection_pitch_yaw_degrees": best["angles"],
              "portrait_pose_estimate": target["pose"].tolist(), "portrait_detection_score": target["score"],
              "candidates": [{k: row[k] for k in ("pid", "embedding_similarity", "landmark_error", "hair_error", "skin_error", "neck_lab")}
                             for row in candidates], "failures": failures,
              "limitations": ["Unverified front projection, UV wrapping, visibility, expression and hair.",
                              "Separate eye/teeth/mouth tiles retain the donor's appearance.",
                              "Hair similarity is a tentative dark-pixel silhouette heuristic, not hairstyle recognition.",
                              "Not an ISO patch; untouched atlas regions retain donor appearance.",
                              "Embedding shortlist is not an exhaustive mesh search."]}
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    preview.export(source, best["pid"], "h", output / "preview", face_override=atlas_path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--iso-source", type=Path, required=True)
    parser.add_argument("--portrait", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--candidates", type=int, default=12, help="Number shortlisted by existing face embeddings")
    parser.add_argument("--include-pid", type=int, action="append", default=[], help="Also test this donor PID")
    parser.add_argument("--select-pid", type=int, help="Choose an included/tested PID instead of the best landmark score")
    parser.add_argument("--hair-weight", type=float, default=.05, help="Weight for experimental dark-hair silhouette distance (0 disables)")
    parser.add_argument("--parser-model", type=Path, help="Verified local face parsing ONNX model")
    parser.add_argument("--atlas-mode", choices=("photo", "features", "hybrid"),
                        help="Default: hybrid with a prepared portrait, features with a parser, otherwise photo")
    parser.add_argument("--prepared-portrait", type=Path, help="Verified portrait_lighting output folder")
    parser.add_argument("--full-forehead", action="store_true",
                        help="Extend projection to parsed skin/hair boundaries; requires --parser-model")
    parser.add_argument("--reference-pid", type=int,
                        help="Rank complexion against this PID's pristine home neck texture")
    args = parser.parse_args()
    try:
        report = run(args.iso_source, args.portrait, args.out, limit=args.candidates,
                     include=args.include_pid, selected_pid=args.select_pid, hair_weight=args.hair_weight,
                     parser_model=args.parser_model, reference_pid=args.reference_pid, atlas_mode=args.atlas_mode,
                     prepared_portrait=args.prepared_portrait, full_forehead=args.full_forehead)
        print(json.dumps(report, indent=2))
        print(f"Open {args.out / 'preview' / 'index.html'}")
    except (OSError, ValueError, struct.error) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
