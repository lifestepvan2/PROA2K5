"""Optional local Marigold preprocessing; never rewrites the source portrait."""
import argparse
import gc
import hashlib
import json
import math
import warnings
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.optimize import nnls

import face_parsing

RGB_MAPS = ("shading", "albedo", "residual")
MAPS = (*RGB_MAPS, "roughness", "metallicity", "skin_weight", "correction_weight")


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def portrait_image(path: Path) -> Image.Image:
    with Image.open(path) as file:
        rgba = file.convert("RGBA")
        image = Image.new("RGB", file.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    return image


def linear(rgb: np.ndarray) -> np.ndarray:
    rgb = np.asarray(rgb, dtype=np.float64)
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)


def srgb(rgb: np.ndarray) -> np.ndarray:
    rgb = np.maximum(np.asarray(rgb, dtype=np.float64), 0)
    return np.where(rgb <= .0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - .055)


def image_from_linear(rgb: np.ndarray) -> Image.Image:
    rgb = rgb / np.maximum(1, rgb.max(axis=2, keepdims=True))
    return Image.fromarray(np.uint8(np.rint(np.clip(srgb(rgb), 0, 1) * 255)))


def validate_map(values: np.ndarray, shape: tuple[int, ...], name: str) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    if (values.shape != shape or not np.isfinite(values).all()
            or np.any(values < 0) or np.any(values > 1)):
        raise ValueError(f"Invalid {name}: expected finite 0..1 values with shape {shape}")
    return values


def save_map(path: Path, values: np.ndarray) -> None:
    data = np.uint16(np.rint(np.clip(values, 0, 1) * 65535))
    if data.ndim == 3:
        data = cv2.cvtColor(data, cv2.COLOR_RGB2BGR)
    ok, encoded = cv2.imencode(".png", data)
    if not ok:
        raise ValueError(f"Could not encode {path}")
    path.write_bytes(encoded.tobytes())


def read_map(path: Path, shape: tuple[int, ...]) -> np.ndarray:
    data = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    if data is None or data.dtype not in (np.uint8, np.uint16):
        raise ValueError(f"Invalid editable PNG map: {path}")
    if data.ndim == 3 and data.shape[2] == 3:
        data = cv2.cvtColor(data, cv2.COLOR_BGR2RGB)
    maximum = np.iinfo(data.dtype).max
    return validate_map(data.astype(float) / maximum, shape, path.name)


def material_skin_weight(labels: np.ndarray, roughness: np.ndarray,
                         metallicity: np.ndarray, face: dict) -> np.ndarray:
    shape = labels.shape
    roughness = validate_map(roughness, shape, "roughness")
    metallicity = validate_map(metallicity, shape, "metallicity")
    points = np.asarray(face["points"])
    eyes = np.asarray(face["eyes"])
    if (points.shape != (106, 2) or eyes.shape != (2, 2)
            or not np.isfinite(points).all() or not np.isfinite(eyes).all()):
        raise ValueError("Invalid landmarks for material guidance")
    yy = np.arange(shape[0])[:, None]
    distance = np.linalg.norm(eyes[1] - eyes[0])
    if distance < 8:
        raise ValueError("Face too small for material guidance")
    skin = labels == 1
    # Upper-face skin seeds avoid treating a large beard as the skin material.
    seeds = skin & (yy < points[52:71, 1].min() - .2 * distance)
    if np.count_nonzero(seeds) < 100:
        raise ValueError("Too little upper-face skin for material guidance")
    material = np.stack((roughness, metallicity), axis=2)
    reference = np.median(material[seeds], axis=0)
    deviation = np.linalg.norm(material - reference, axis=2)
    similarity = np.clip(1 - deviation / .2, 0, 1) ** 2
    weight = skin * similarity
    if np.count_nonzero(weight > .5) < 100:
        raise ValueError("Too little material-consistent facial skin")
    return weight


def correct_lighting(image: Image.Image, shading: np.ndarray, albedo: np.ndarray,
                     residual: np.ndarray, skin_weight: np.ndarray,
                     correction_weight: np.ndarray, *, max_gain: float = 4) -> tuple[Image.Image, dict]:
    if not math.isfinite(max_gain) or not 1 <= max_gain <= 8:
        raise ValueError("Maximum lighting gain must be in 1..8")
    rgb = np.asarray(image.convert("RGB"), dtype=float) / 255
    shading = validate_map(shading, rgb.shape, "shading")
    albedo = validate_map(albedo, rgb.shape, "albedo")
    residual = validate_map(residual, rgb.shape, "residual")
    skin_weight = validate_map(skin_weight, rgb.shape[:2], "skin_weight")
    correction_weight = validate_map(correction_weight, rgb.shape[:2], "correction_weight")
    reliable = skin_weight > .5
    if np.count_nonzero(reliable) < 100:
        raise ValueError("Too little reliable skin for lighting correction")
    source = linear(rgb)
    effective = np.empty_like(shading)
    calibration = []
    for channel in range(3):
        predictors = np.column_stack(((albedo * shading)[..., channel][reliable],
                                      residual[..., channel][reliable]))
        coefficients, error = nnls(predictors, source[..., channel][reliable])
        rmse = float(error / np.sqrt(predictors.shape[0]))
        calibration.append({"diffuse_scale": float(coefficients[0]), "residual_scale": float(coefficients[1]),
                            "linear_skin_rmse": rmse})
        # Fit each up-to-scale term, then invert illumination without subtracting pixels.
        effective[..., channel] = (coefficients[0] * shading[..., channel]
                                   + coefficients[1] * residual[..., channel] / np.maximum(albedo[..., channel], .005))
    if np.any(np.median(effective[reliable], axis=0) < .005):
        raise ValueError("Too little illuminated skin for lighting correction")
    if any(row["linear_skin_rmse"] > .05 for row in calibration):
        warnings.warn("Marigold intrinsic fit exceeds 0.05 linear-light skin RMSE; inspect corrected.png", RuntimeWarning)
    log_shading = np.log(np.maximum(effective, .005))
    reference = np.median(log_shading[reliable], axis=0)
    sigma = max(1, min(image.size) / 512)
    smooth = cv2.GaussianBlur(log_shading, (0, 0), sigma)
    raw_gain = reference - smooth
    gain = np.clip(raw_gain, -math.log(max_gain), math.log(max_gain))
    limited = float(np.mean(np.any(raw_gain != gain, axis=2)[reliable]))
    if limited > .1:
        warnings.warn("Lighting correction reached its gain limit on over 10% of reliable skin; inspect corrected.png",
                      RuntimeWarning)
    corrected = source * np.exp(gain * correction_weight[..., None])
    result = image_from_linear(corrected)
    return result, {"method": "nonnegative calibrated diffuse-plus-residual illumination",
                    "calibration_rgb": calibration, "max_gain": max_gain,
                    "reference_shading": np.exp(reference).tolist(), "blur_sigma": sigma,
                    "gain_min": float(np.exp(gain).min()), "gain_max": float(np.exp(gain).max()),
                    "reliable_skin_gain_limited_fraction": limited,
                    "gamut_compressed_fraction": float(np.mean(corrected.max(axis=2) > 1))}


def match_skin(image: Image.Image, skin_weight: np.ndarray,
               donor_rgb: np.ndarray) -> tuple[Image.Image, dict]:
    rgb = np.asarray(image.convert("RGB"), dtype=float) / 255
    skin_weight = validate_map(skin_weight, rgb.shape[:2], "skin_weight")
    donor_rgb = np.asarray(donor_rgb, dtype=float)
    if (donor_rgb.shape != (3,) or not np.isfinite(donor_rgb).all()
            or np.any(donor_rgb <= 0) or np.any(donor_rgb > 255)):
        raise ValueError("Invalid donor skin colour")
    selected = skin_weight > .5
    if np.count_nonzero(selected) < 100:
        raise ValueError("Too little reliable skin for donor matching")
    source = np.median(linear(rgb)[selected], axis=0)
    if np.any(source < .002):
        raise ValueError("Reliable portrait skin is too dark for donor matching")
    raw_gain = linear(donor_rgb / 255) / source
    gain = np.clip(raw_gain, .125, 8)
    if not np.allclose(raw_gain, gain):
        warnings.warn("Donor skin match reached its bounded gain limit; inspect the preview", RuntimeWarning)
    corrected = linear(rgb) * gain
    return image_from_linear(corrected), {"linear_rgb_gain": gain.tolist(),
                                         "gain_limited": bool(np.any(raw_gain != gain)),
                                         "gamut_compressed_fraction": float(np.mean(corrected.max(axis=2) > 1))}


def restore_albedo_eyes(albedo: Image.Image, original: Image.Image, labels: np.ndarray,
                        skin_weight: np.ndarray, eyes: np.ndarray, *,
                        eye_contours: np.ndarray | None = None) -> tuple[Image.Image, np.ndarray, dict]:
    if albedo.size != original.size or labels.shape != (original.height, original.width):
        raise ValueError("Albedo, portrait and eye labels must have matching dimensions")
    weight = validate_map(skin_weight, labels.shape, "skin_weight")
    eyes = np.asarray(eyes, dtype=float)
    if eyes.shape != (2, 2) or not np.isfinite(eyes).all():
        raise ValueError("Invalid eye landmarks")
    if eye_contours is not None:
        eye_contours = np.asarray(eye_contours, dtype=float)
        if eye_contours.shape != (2, 10, 2) or not np.isfinite(eye_contours).all():
            raise ValueError("Invalid dense eye contours")
    distance = np.linalg.norm(eyes[1] - eyes[0])
    if distance < 8:
        raise ValueError("Eyes too close for albedo restoration")
    right = (eyes[1] - eyes[0]) / distance
    down = np.array([-right[1], right[0]])
    yy, xx = np.indices(labels.shape)
    source = linear(np.asarray(original.convert("RGB"), dtype=float) / 255)
    base = linear(np.asarray(albedo.convert("RGB"), dtype=float) / 255)
    result = base.copy()
    opacity = np.zeros(labels.shape, dtype=np.float32)
    details = []
    radius = max(1, round(distance * .025))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    for index, center in enumerate(eyes):
        dx, dy = xx - center[0], yy - center[1]
        x = dx * right[0] + dy * right[1]
        y = dx * down[0] + dy * down[1]
        region = (np.abs(x) < distance * .4) & (np.abs(y) < distance * .3)
        core = np.isin(labels, (4, 5)) & region
        parsed_pixels = int(core.sum())
        mask_source = "semantic eye"
        if parsed_pixels < 3 and eye_contours is not None:
            hull = cv2.convexHull(np.float32(eye_contours[index]))
            if cv2.contourArea(hull) < 1:
                raise ValueError(f"No usable visible eyelid contour near landmark {index}")
            eyelid = np.zeros(labels.shape, dtype=np.uint8)
            cv2.fillConvexPoly(eyelid, np.rint(hull[:, 0]).astype(np.int32), 1)
            core = (eyelid > 0) & region & np.isin(labels, (1, 4, 5))
            mask_source = "dense visible eyelid"
        if np.count_nonzero(core) < 3:
            raise ValueError(f"No usable parsed eye near landmark {index}")
        if mask_source == "dense visible eyelid":
            warnings.warn(f"Eye {index} has no semantic eye mask; restoring visible landmark-bounded eyelids",
                          RuntimeWarning)
        inside = cv2.dilate(core.astype(np.uint8), kernel) != 0
        outside = cv2.distanceTransform((~inside).astype(np.uint8), cv2.DIST_L2, 5)
        alpha = np.clip(1 - outside / max(1, distance * .035), 0, 1)
        alpha = alpha * alpha * (3 - 2 * alpha)
        ring = region & (labels == 1) & (weight > .5) & (alpha == 0)
        if np.count_nonzero(ring) < 20:
            raise ValueError(f"Too little reliable skin around eye {index}")
        source_skin = np.median(source[ring], axis=0)
        target_skin = np.median(base[ring], axis=0)
        if np.any(source_skin < .002) or np.any(target_skin < .002):
            raise ValueError(f"Skin around eye {index} is too dark for restoration")
        raw_gain = target_skin / source_skin
        gain = np.clip(raw_gain, .25, 4)
        limited = bool(np.any(raw_gain != gain))
        if limited:
            warnings.warn(f"Eye {index} colour matching reached its gain limit; inspect corrected.png", RuntimeWarning)
        restored = source * gain / (1 + np.maximum(gain - 1, 0) * source)
        result = result * (1 - alpha[..., None]) + restored * alpha[..., None]
        opacity = np.maximum(opacity, alpha)
        details.append({"center": center.tolist(), "linear_rgb_gain": gain.tolist(),
                        "gain_limited": limited, "parsed_pixels": parsed_pixels,
                        "restored_core_pixels": int(core.sum()), "mask_source": mask_source})
    output = np.asarray(albedo.convert("RGB")).copy()
    affected = opacity > 0
    output[affected] = np.asarray(image_from_linear(result))[affected]
    return Image.fromarray(output), opacity, {"source": "original portrait eyes; local positive gains with highlight rolloff",
                                             "eyes": details}


def restore_albedo_detail(albedo: Image.Image, photograph: Image.Image, labels: np.ndarray,
                          skin_weight: np.ndarray, face: dict, *,
                          strength: float) -> tuple[Image.Image, np.ndarray, dict]:
    """Recover material detail, using reliable skin to estimate remaining illumination."""
    if not math.isfinite(strength) or not 0 <= strength <= 1:
        raise ValueError("Albedo detail strength must be in 0..1")
    if albedo.size != photograph.size or labels.shape != (albedo.height, albedo.width):
        raise ValueError("Albedo, photograph and detail labels must have matching dimensions")
    weight = validate_map(skin_weight, labels.shape, "skin_weight")
    points = np.asarray(face["points"], dtype=float)
    eyes = np.asarray(face["eyes"], dtype=float)
    if (points.shape != (106, 2) or eyes.shape != (2, 2)
            or not np.isfinite(points).all() or not np.isfinite(eyes).all()):
        raise ValueError("Invalid landmarks for albedo detail")
    distance = np.linalg.norm(eyes[1] - eyes[0])
    if distance < 8:
        raise ValueError("Eyes too close for albedo detail")
    valid = np.where((weight > .5) & (labels == 1), weight, 0)
    if np.count_nonzero(valid) < 100:
        raise ValueError("Too little reliable skin for albedo detail")
    base = linear(np.asarray(albedo.convert("RGB"), dtype=float) / 255)
    source = linear(np.asarray(photograph.convert("RGB"), dtype=float) / 255)
    sigma = distance * .35
    support = cv2.GaussianBlur(valid, (0, 0), sigma)
    log_ratio = np.log(np.maximum(base, .005)) - np.log(np.maximum(source, .005))
    prior = np.median(log_ratio[valid > 0], axis=0)
    # A weak global skin prior regularizes areas enclosed by a dense beard.
    field = (cv2.GaussianBlur(log_ratio * valid[..., None], (0, 0), sigma) + prior * .02)
    field /= support[..., None] + .02
    gain = np.clip(field, -math.log(4), math.log(4))
    matched = source * np.exp(gain)
    luminance = base @ np.array([.2126, .7152, .0722])
    skin_light = (cv2.GaussianBlur(luminance * valid, (0, 0), sigma)
                  + np.median(luminance[valid > 0]) * .02) / (support + .02)
    yy, xx = np.indices(labels.shape)
    down = np.array([-(eyes[1] - eyes[0])[1], (eyes[1] - eyes[0])[0]]) / distance
    vertical = xx * down[0] + yy * down[1]
    mouth_top = (points[52:71] @ down).min()
    lower_face = vertical > mouth_top - .2 * distance
    beard = (np.clip((.85 - luminance / np.maximum(skin_light, .005)) / .35, 0, 1)
             * np.clip((.8 - weight) / .6, 0, 1) * lower_face * (labels == 1))
    features = np.maximum(beard, np.isin(labels, (2, 3, 11, 12, 13)))
    mask = cv2.GaussianBlur(features.astype(float), (0, 0), max(.7, distance * .015))
    if not np.any(mask > .1):
        raise ValueError("No usable lips, eyebrows or material-supported beard for albedo detail")
    limited = float(np.mean(np.any(field != gain, axis=2)[mask > .1]))
    if limited > .1:
        warnings.warn("Albedo detail matching reached its gain limit on over 10% of features; inspect corrected.png",
                      RuntimeWarning)
    opacity = mask * strength
    blended = base * (1 - opacity[..., None]) + matched * opacity[..., None]
    result = np.asarray(albedo.convert("RGB")).copy()
    result[opacity > 0] = np.asarray(image_from_linear(blended))[opacity > 0]
    return Image.fromarray(result), mask, {
        "method": "albedo-guided local skin illumination; semantic lips/brows and material-supported beard",
        "strength": strength, "skin_sigma": float(sigma), "global_skin_prior_weight": .02,
        "feature_fraction": float(np.mean(mask > .1)), "gain_limited_fraction": limited,
        "gain_min": float(np.exp(gain).min()), "gain_max": float(np.exp(gain).max())}


def prepare_albedo(portrait: Path, prepared: Path, output: Path, parser_model: Path, *,
                   model: str = "lighting", detail_strength: float = 0) -> dict:
    """Make an experimental prepared portrait from cached albedo and original eyes."""
    if model not in ("lighting", "appearance"):
        raise ValueError("Albedo model must be lighting or appearance")
    if not math.isfinite(detail_strength) or not 0 <= detail_strength <= 1:
        raise ValueError("Albedo detail strength must be in 0..1")
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    portrait_hash = digest(portrait)
    photograph, weight, preparation = load_prepared(prepared, portrait)
    original = portrait_image(portrait)
    albedo_path = prepared / ("albedo.png" if model == "lighting" else "appearance_albedo.png")
    albedo_hash = digest(albedo_path)
    if model == "lighting":
        albedo = image_from_linear(read_map(albedo_path, (original.height, original.width, 3)))
    else:
        albedo = portrait_image(albedo_path)
    import fit_player_face

    face = fit_player_face.detect(original)
    labels, _ = face_parsing.portrait_labels_and_mask(original, face, parser_model)
    detail_report = None
    detail_mask = None
    texture = albedo
    if detail_strength:
        texture, detail_mask, detail_report = restore_albedo_detail(
            albedo, photograph, labels, weight, face, strength=detail_strength)
    corrected, eye_mask, eye_report = restore_albedo_eyes(
        texture, original, labels, weight, face["eyes"],
        eye_contours=np.stack((face["points"][33:43], face["points"][87:97])))
    if digest(portrait) != portrait_hash or digest(albedo_path) != albedo_hash:
        raise ValueError("Portrait or albedo changed during eye restoration")
    output.mkdir(parents=True)
    original.save(output / "original.png")
    albedo.save(output / "source_albedo.png")
    corrected.save(output / "corrected.png")
    Image.fromarray(np.uint8(np.rint(eye_mask * 255))).save(output / "eye_restore_mask.png")
    if detail_mask is not None:
        save_map(output / "detail_restore_mask.png", detail_mask)
    save_map(output / "skin_weight.png", weight)
    report = {"schema": 1, "portrait_sha256": portrait_hash, "size": list(original.size),
              "texture_source": model + ("-albedo-detail" if detail_strength else "-albedo"),
              "corrected_sha256": digest(output / "corrected.png"),
              "provenance": {"preparation": preparation, "albedo_input_sha256": albedo_hash,
                             "albedo_input_space": "linear" if model == "lighting" else "srgb",
                             "parser_sha256": digest(parser_model)},
              "map_sha256": {"skin_weight": digest(output / "skin_weight.png"),
                             "eye_restore_mask": digest(output / "eye_restore_mask.png")},
              "correction": {"method": "albedo with restored original eyes", **eye_report,
                             "detail": detail_report},
              "limitations": ["Generated albedo can change identity, features and expression.",
                              "Eye patches retain source gaze and some source lighting; hidden anatomy is not reconstructed.",
                              "Recovered features may retain residual lighting or encoding grain.",
                              "Original portraits must still drive mesh reconstruction.",
                              "Native palette grain and donor seams are not guaranteed to improve."]}
    if detail_mask is not None:
        report["map_sha256"]["detail_restore_mask"] = digest(output / "detail_restore_mask.png")
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def infer(image: Image.Image, model: Path, kind: str, *, device: str,
          steps: int, resolution: int, seed: int) -> tuple[np.ndarray, dict]:
    import torch
    from diffusers import MarigoldIntrinsicsPipeline

    if kind not in ("lighting", "appearance"):
        raise ValueError("Marigold kind must be lighting or appearance")
    if not model.is_dir():
        raise ValueError(f"Local Marigold model directory does not exist: {model}")
    config = json.loads((model / "model_index.json").read_text(encoding="utf-8"))
    expected = ["albedo", "shading", "residual"] if kind == "lighting" else ["albedo", "material"]
    properties = config.get("target_properties", {}) if isinstance(config, dict) else {}
    if (not isinstance(config, dict) or config.get("_class_name") != "MarigoldIntrinsicsPipeline"
            or not isinstance(properties, dict) or properties.get("target_names") != expected):
        raise ValueError(f"Not a Marigold {kind} model: {model}")
    contract = ({name: {"prediction_space": "linear", "up_to_scale": name != "albedo"} for name in expected}
                if kind == "lighting" else
                {"albedo": {"prediction_space": "srgb"},
                 "material": {"prediction_space": "stack", "sub_target_names": ["roughness", "metallicity", None]},
                 "roughness": {"prediction_space": "linear", "up_to_scale": False},
                 "metallicity": {"prediction_space": "linear", "up_to_scale": False}})
    if any(not isinstance(properties.get(name), dict)
           or any(properties[name].get(key) != value for key, value in required.items())
           for name, required in contract.items()):
        raise ValueError(f"Unsupported Marigold {kind} prediction spaces or material channels")
    if steps < 1 or resolution < 64 or resolution % 8:
        raise ValueError("Use positive inference steps and a resolution >=64 divisible by 8")
    files = sorted(model.rglob("*.safetensors")) + sorted(model.rglob("*.json")) + sorted(model.rglob("*.txt"))
    provenance = {str(path.relative_to(model)): digest(path) for path in files}
    pipeline = MarigoldIntrinsicsPipeline.from_pretrained(
        str(model), local_files_only=True, use_safetensors=True,
        variant="fp16", torch_dtype=torch.float32 if device == "cpu" else torch.float16)
    pipeline.to(device)
    generator = torch.Generator(device=device).manual_seed(seed)
    with torch.inference_mode():
        result = pipeline(image, num_inference_steps=steps, processing_resolution=resolution,
                          generator=generator, output_type="np", match_input_resolution=True)
    prediction = validate_map(result.prediction, (len(expected), image.height, image.width, 3), kind)
    del pipeline
    gc.collect()
    return prediction, {"model": str(model.resolve()), "files_sha256": provenance,
                         "device": device, "steps": steps, "resolution": resolution, "seed": seed,
                         "target_properties": config["target_properties"]}


def load_prepared(folder: Path, portrait: Path) -> tuple[Image.Image, np.ndarray, dict]:
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    original = portrait_image(portrait)
    if not isinstance(report, dict) or report.get("schema") != 1 or report.get("portrait_sha256") != digest(portrait):
        raise ValueError("Prepared lighting does not match the source portrait")
    path = folder / "corrected.png"
    image = portrait_image(path)
    if image.size != original.size or list(image.size) != report.get("size"):
        raise ValueError("Prepared portrait dimensions differ from the original")
    weight = read_map(folder / "skin_weight.png", (image.height, image.width))
    fingerprint = digest(path)
    edited = fingerprint != report.get("corrected_sha256")
    if edited:
        warnings.warn("Using manually edited corrected.png from the lighting preparation", RuntimeWarning)
    return image, weight, {"folder": str(folder.resolve()), "report_sha256": digest(folder / "report.json"),
                            "corrected_sha256": fingerprint, "manually_edited": edited,
                            "texture_source": report.get("texture_source", "corrected-photo"),
                            "skin_weight_sha256": digest(folder / "skin_weight.png")}


def run(portrait: Path, output: Path, *, lighting_model: Path | None = None,
        appearance_model: Path | None = None, parser_model: Path | None = None,
        maps: Path | None = None, device: str = "cpu", steps: int = 4,
        resolution: int = 768, seed: int = 0, max_gain: float = 4) -> dict:
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    portrait_hash = digest(portrait)
    image = portrait_image(portrait)
    provenance = {}
    diagnostics = {}
    if maps is not None:
        report = json.loads((maps / "report.json").read_text(encoding="utf-8"))
        if (not isinstance(report, dict) or report.get("schema") != 1 or report.get("portrait_sha256") != portrait_hash
                or report.get("size") != list(image.size)):
            raise ValueError("Editable maps do not match the source portrait")
        values = {name: read_map(maps / (name + ".png"),
                                (image.height, image.width, 3) if name in RGB_MAPS else (image.height, image.width))
                  for name in MAPS}
        provenance = {"edited_maps_from": str(maps.resolve()), "source_report_sha256": digest(maps / "report.json"),
                      "models": report.get("provenance")}
    else:
        if lighting_model is None or appearance_model is None or parser_model is None:
            raise ValueError("Inference requires local --lighting-model, --appearance-model and --parser-model")
        import fit_player_face

        face = fit_player_face.detect(image)
        labels, mask = face_parsing.portrait_labels_and_mask(image, face, parser_model)
        lighting, lighting_info = infer(image, lighting_model, "lighting", device=device,
                                        steps=steps, resolution=resolution, seed=seed)
        appearance, appearance_info = infer(image, appearance_model, "appearance", device=device,
                                            steps=steps, resolution=resolution, seed=seed)
        roughness, metallicity = appearance[1, ..., 0], appearance[1, ..., 1]
        skin = material_skin_weight(labels, roughness, metallicity, face)
        strength = np.ones(labels.shape, dtype=np.float32)
        strength[np.isin(labels, (4, 5))] = .35
        strength[np.isin(labels, (2, 3, 11, 12, 13))] = .65
        strength = cv2.GaussianBlur(strength, (0, 0), 1)
        values = {"shading": lighting[1], "albedo": lighting[0], "residual": lighting[2],
                  "roughness": roughness, "metallicity": metallicity,
                  "skin_weight": skin, "correction_weight": mask * strength}
        diagnostics = {"lighting_albedo": srgb(lighting[0]), "lighting_residual": srgb(lighting[2]),
                       "appearance_albedo": appearance[0]}
        provenance = {"lighting": lighting_info, "appearance": appearance_info,
                      "parser_sha256": digest(parser_model)}
    if digest(portrait) != portrait_hash:
        raise ValueError("Portrait changed during lighting preparation")
    corrected, correction = correct_lighting(image, values["shading"], values["albedo"], values["residual"], values["skin_weight"],
                                             values["correction_weight"], max_gain=max_gain)
    output.mkdir(parents=True)
    for name, value in values.items():
        save_map(output / (name + ".png"), value)
    for name, value in diagnostics.items():
        Image.fromarray(np.uint8(np.rint(np.clip(value, 0, 1) * 255))).save(output / (name + ".png"))
    corrected.save(output / "corrected.png")
    image.save(output / "original.png")
    report = {"schema": 1, "portrait_sha256": portrait_hash, "size": list(image.size),
              "corrected_sha256": digest(output / "corrected.png"), "provenance": provenance,
              "map_sha256": {name: digest(output / (name + ".png")) for name in MAPS},
              "correction": correction,
              "limitations": ["Material estimates are not semantic beard labels.",
                              "Up-to-scale shading corrects local variation, not absolute skin tone.",
                              "Diffuse and residual scales are fitted on skin; model errors can still affect features.",
                              "Single-image shadow recovery and identity preservation are not guaranteed."]}
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("portrait", "out", "lighting-model", "appearance-model", "parser-model", "maps"):
        parser.add_argument("--" + name, type=Path, required=name in ("portrait", "out"))
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--resolution", type=int, default=768)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-gain", type=float, default=4)
    parser.add_argument("--albedo", choices=("lighting", "appearance"),
                        help="Experiment: use cached --maps albedo plus original eyes; requires --parser-model")
    parser.add_argument("--detail-strength", type=float, default=0,
                        help="With --albedo, recover lips/brows/beard from the prepared photo (0..1; default off)")
    args = parser.parse_args()
    try:
        if args.albedo:
            if args.maps is None or args.parser_model is None:
                raise ValueError("--albedo requires --maps and --parser-model")
            if args.lighting_model is not None or args.appearance_model is not None:
                raise ValueError("--albedo uses cached maps, not inference model arguments")
            report = prepare_albedo(args.portrait, args.maps, args.out, args.parser_model, model=args.albedo,
                                    detail_strength=args.detail_strength)
        else:
            if args.detail_strength != 0:
                raise ValueError("--detail-strength requires --albedo")
            report = run(args.portrait, args.out, lighting_model=args.lighting_model,
                         appearance_model=args.appearance_model, parser_model=args.parser_model,
                         maps=args.maps, device=args.device, steps=args.steps,
                         resolution=args.resolution, seed=args.seed, max_gain=args.max_gain)
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, ImportError, RuntimeError) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
