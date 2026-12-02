"""Optional local face parsing for experimental portrait projection."""
import hashlib
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

MODEL_SHA256 = "0d9bd318e46987c3bdbfacae9e2c0f461cae1c6ac6ea6d43bbe541a91727e33f"
FACE_LABELS = (1, 2, 3, 4, 5, 10, 11, 12, 13)


def portrait_labels_and_mask(image: Image.Image, face: dict,
                             model_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Parse facial labels and mask predicted hair, headwear and background."""
    digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
    if digest != MODEL_SHA256:
        raise ValueError(f"{model_path}: not the verified face parsing ONNX model")
    import onnxruntime as ort

    points = np.asarray(face["points"], dtype=float)
    if points.shape != (106, 2) or not np.isfinite(points).all():
        raise ValueError("Invalid landmarks for portrait parsing")
    lo, hi = points.min(axis=0), points.max(axis=0)
    extent = float(max(hi - lo) * 1.8)
    if extent < 8:
        raise ValueError("Face too small for portrait parsing")
    center = (lo + hi) / 2
    center[1] -= extent * .08
    left, top = np.rint(center - extent / 2).astype(int)
    right, bottom = np.rint(center + extent / 2).astype(int)
    crop = Image.new("RGB", (right - left, bottom - top), "white")
    crop.paste(image.convert("RGB"), (-left, -top))
    data = cv2.resize(np.asarray(crop), (512, 512)).astype(np.float32) / 255
    mean = np.array([.485, .456, .406], dtype=np.float32)
    std = np.array([.229, .224, .225], dtype=np.float32)
    tensor = ((data - mean) / std).transpose(2, 0, 1)[None].astype(np.float32)
    session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    if len(inputs) != 1 or inputs[0].shape[1:] != [3, 512, 512]:
        raise ValueError("Unexpected face parser input")
    logits = np.asarray(session.run(None, {inputs[0].name: tensor})[0])
    if logits.ndim != 4 or logits.shape[0] != 1 or logits.shape[1] != 19 or not np.isfinite(logits).all():
        raise ValueError("Unexpected face parser output")
    labels = logits[0].argmax(axis=0).astype(np.uint8)
    labels = cv2.resize(labels, crop.size, interpolation=cv2.INTER_NEAREST)
    binary = np.isin(labels, FACE_LABELS).astype(np.uint8)
    if np.count_nonzero(labels == 1) < binary.size * .01:
        raise ValueError("Face parser detected too little facial skin")
    distance = cv2.distanceTransform(binary, cv2.DIST_L2, 5)
    weight = np.uint8(np.clip(distance / 3, 0, 1) * 255)
    output = Image.new("L", image.size, 0)
    output.paste(Image.fromarray(weight), (left, top))
    label_image = Image.new("L", image.size, 0)
    label_image.paste(Image.fromarray(labels), (left, top))
    return np.asarray(label_image), np.asarray(output, dtype=np.float32) / 255


def portrait_mask(image: Image.Image, face: dict, model_path: Path) -> np.ndarray:
    """Keep facial features and exclude predicted hair, headwear and background."""
    return portrait_labels_and_mask(image, face, model_path)[1]
