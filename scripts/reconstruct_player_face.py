"""Experimental single-photo 3DDFA_V2 face reconstruction; not an ISO patch.

Requires the official pretrained ONNX, BFM, triangle and normalization files.
See docs/NBAPlayerFaceResearch.md for acquisition, licensing and limitations.
"""
import argparse
import base64
import hashlib
import io
import json
import pickle
from pathlib import Path

import cv2
import numpy as np
import onnxruntime
from numpy.core.multiarray import _reconstruct
from PIL import Image

import face_embed
import preview_player_head as preview

# 3DDFA_V2, Guo et al. (ECCV 2020), MIT-licensed implementation:
# https://github.com/cleardusk/3DDFA_V2
DATA_BLOBS = {
    "bfm": "7a44e1e29d658fc5d7303eb07cd820b23daab34a",
    "tri": "31b52dcfb1a823649a6157f784ce39304c96ca6d",
    "params": "110c0f3eda9f7c610dd20a4ac96de848b76de443",
}
ONNX_SHA256 = "1c0a8acd50db28987773324a9b2b816361468e3aa13cb6b212c911b889e08c3e"


class ModelUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) == ("numpy.core.multiarray", "_reconstruct"):
            return _reconstruct
        if (module, name) == ("numpy", "ndarray"):
            return np.ndarray
        if (module, name) == ("numpy", "dtype"):
            return np.dtype
        raise pickle.UnpicklingError(f"Unsupported model object: {module}.{name}")


def load_data(path: Path, kind: str):
    data = path.read_bytes()
    digest = hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()
    if digest != DATA_BLOBS[kind]:
        raise ValueError(f"{path}: not the verified upstream {kind} model data")
    return ModelUnpickler(io.BytesIO(data), encoding="latin1").load()


def crop_face(image: np.ndarray, bbox: np.ndarray) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    left, top, right, bottom = bbox[:4]
    old_size = (right - left + bottom - top) / 2
    size = int(old_size * 1.58)
    if size < 2:
        raise ValueError("Face bounding box is too small")
    cx = (left + right) / 2
    cy = (top + bottom) / 2 + old_size * .14
    roi = (float(cx - size / 2), float(cy - size / 2),
           float(cx + size / 2), float(cy + size / 2))
    sx, sy, ex, ey = (int(round(v)) for v in roi)
    crop = np.zeros((ey - sy, ex - sx, 3), dtype=np.uint8)
    height, width = image.shape[:2]
    x0, y0, x1, y1 = max(sx, 0), max(sy, 0), min(ex, width), min(ey, height)
    if x0 >= x1 or y0 >= y1:
        raise ValueError("Face crop does not intersect the portrait")
    crop[y0 - sy:y1 - sy, x0 - sx:x1 - sx] = image[y0:y1, x0:x1]
    return cv2.resize(crop, (120, 120), interpolation=cv2.INTER_LINEAR), roi


def reconstruct(param: np.ndarray, bfm: dict, triangles: np.ndarray,
                roi: tuple[float, float, float, float], image_shape: tuple[int, int]) -> dict:
    if param.shape != (62,) or not np.isfinite(param).all():
        raise ValueError("Invalid 3DDFA model parameters")
    camera = param[:12].reshape(3, 4)
    shape = bfm["u"] + bfm["w_shp"] @ param[12:52, None] + bfm["w_exp"] @ param[52:62, None]
    points = shape.reshape(3, -1, order="F").T
    if not np.isfinite(points).all() or triangles.ndim != 2 or triangles.shape[0] != 3:
        raise ValueError("Invalid 3DMM mesh")
    if triangles.min() < 0 or triangles.max() >= len(points):
        raise ValueError("3DMM triangle index out of bounds")
    projected = points @ camera[:, :3].T + camera[:, 3]
    sx, sy, ex, ey = roi
    x = (projected[:, 0] - 1) * (ex - sx) / 120 + sx
    y = (120 - projected[:, 1]) * (ey - sy) / 120 + sy
    height, width = image_shape
    uv = np.column_stack((x / width, y / height))
    lo, hi = points.min(axis=0), points.max(axis=0)
    extent = np.max(hi - lo)
    if not np.isfinite(extent) or extent <= 0:
        raise ValueError("Degenerate reconstructed face")
    normalized = (points - (hi + lo) / 2) * (2 / extent)
    return {"material": "face",
            "positions": np.round(normalized, 6).tolist(),
            "uvs": np.round(uv, 6).tolist(),
            "triangles": triangles.T.tolist()}


def run(portrait_path: Path, output: Path, onnx_path: Path, bfm_path: Path,
        tri_path: Path, params_path: Path) -> dict:
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    model_hash = hashlib.sha256(onnx_path.read_bytes()).hexdigest()
    if model_hash != ONNX_SHA256:
        raise ValueError(f"{onnx_path}: not the verified 3DDFA_V2 MobileNet ONNX model")
    bfm = load_data(bfm_path, "bfm")
    triangles = load_data(tri_path, "tri")
    stats = load_data(params_path, "params")
    with Image.open(portrait_path) as file:
        photo = Image.new("RGB", file.size, "white")
        rgba = file.convert("RGBA")
        photo.paste(rgba, mask=rgba.getchannel("A"))
    bgr = cv2.cvtColor(np.asarray(photo), cv2.COLOR_RGB2BGR)
    faces = face_embed.app().get(bgr)
    if len(faces) != 1:
        raise ValueError(f"Expected one detectable face; found {len(faces)}")
    crop, roi = crop_face(bgr, np.asarray(faces[0].bbox))
    tensor = ((crop.astype(np.float32) - 127.5) / 128).transpose(2, 0, 1)[None]
    session = onnxruntime.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    if len(inputs) != 1 or inputs[0].shape != [1, 3, 120, 120]:
        raise ValueError("Expected the 3DDFA_V2 120x120 ONNX model")
    raw = np.asarray(session.run(None, {inputs[0].name: tensor})[0]).reshape(-1)
    if raw.shape != (62,):
        raise ValueError("3DDFA ONNX model did not return 62 parameters")
    param = raw * stats["std"] + stats["mean"]
    mesh = reconstruct(param, bfm, triangles, roi, bgr.shape[:2])
    encoded = io.BytesIO()
    photo.save(encoded, format="PNG")
    payload = {"kind": "reconstruction", "portrait": str(portrait_path.resolve()),
               "scenes": {"high": [mesh]}, "images": {"face": base64.b64encode(encoded.getvalue()).decode("ascii")}}
    template = preview.TEMPLATE.read_text(encoding="utf-8")
    if template.count("__HEAD_DATA__") != 1:
        raise ValueError("Invalid preview template")
    html = template.replace("__HEAD_DATA__", json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c"))
    report = {"portrait": str(portrait_path.resolve()),
              "portrait_sha256": hashlib.sha256(portrait_path.read_bytes()).hexdigest(),
              "onnx_sha256": model_hash,
              "vertices": len(mesh["positions"]), "triangles": len(mesh["triangles"]),
              "face_bbox": np.asarray(faces[0].bbox).tolist(), "roi": roi,
              "limitations": ["3DDFA predicts a face surface, not a complete head, hair, or eyes.",
                              "Texture is projected from the photo; occluded sides are unreliable.",
                              "Static preview only; no native scene or animation data is generated."]}
    output.mkdir(parents=True)
    photo.save(output / "face.png")
    (output / "materials.mtl").write_text("newmtl face\nKd 1 1 1\nmap_Kd face.png\n", encoding="ascii")
    preview.write_obj(output, "face", [mesh])
    report["mesh_sha256"] = hashlib.sha256((output / "face.obj").read_bytes()).hexdigest()
    (output / "index.html").write_text(html, encoding="utf-8")
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("portrait", "out", "onnx", "bfm", "tri", "params"):
        parser.add_argument("--" + arg, required=True, type=Path)
    args = parser.parse_args()
    try:
        report = run(args.portrait, args.out, args.onnx, args.bfm, args.tri, args.params)
        print(json.dumps(report, indent=2))
        print(f"Open {args.out / 'index.html'}")
    except (OSError, ValueError, pickle.UnpicklingError) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
