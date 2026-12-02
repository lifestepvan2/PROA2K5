import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import face_parsing


class FaceParsingTests(unittest.TestCase):
    def test_excludes_hair_and_headwear_from_face_mask(self):
        points = np.column_stack((np.linspace(20, 80, 106), np.linspace(20, 80, 106)))
        logits = np.zeros((1, 19, 512, 512), dtype=np.float32)
        logits[:, 1, :, :] = 1
        logits[:, 17, :, :180] = 2
        logits[:, 18, :, 350:] = 2
        session = SimpleNamespace(
            get_inputs=lambda: [SimpleNamespace(name="input", shape=["batch", 3, 512, 512])],
            run=lambda *_: [logits])
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "parser.onnx"
            model.write_bytes(b"test model")
            digest = hashlib.sha256(b"test model").hexdigest()
            with patch.object(face_parsing, "MODEL_SHA256", digest), \
                 patch("onnxruntime.InferenceSession", return_value=session):
                labels, mask = face_parsing.portrait_labels_and_mask(
                    Image.new("RGB", (100, 100), "white"), {"points": points}, model)
                old_mask = face_parsing.portrait_mask(Image.new("RGB", (100, 100), "white"),
                                                       {"points": points}, model)
        self.assertEqual(mask[50, 5], 0)
        self.assertEqual(mask[50, 95], 0)
        self.assertEqual(mask[50, 50], 1)
        self.assertEqual(labels[50, 50], 1)
        np.testing.assert_array_equal(mask, old_mask)

    def test_rejects_unverified_model(self):
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "parser.onnx"
            model.write_bytes(b"unverified")
            with self.assertRaisesRegex(ValueError, "not the verified"):
                face_parsing.portrait_mask(Image.new("RGB", (10, 10)), {}, model)


if __name__ == "__main__":
    unittest.main()
