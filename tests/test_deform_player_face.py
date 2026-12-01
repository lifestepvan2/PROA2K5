import sys
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deform_player_face as deform


def controls():
    angle = np.linspace(0, 2 * np.pi, 68, endpoint=False)
    points = np.column_stack((256 + 100 * np.cos(angle), 256 + 120 * np.sin(angle)))
    points[36:42] = np.column_stack((np.linspace(200, 220, 6), np.full(6, 235)))
    points[42:48] = np.column_stack((np.linspace(290, 310, 6), np.full(6, 235)))
    model = np.column_stack(((points[:, 0] - 256) / 100,
                             -(points[:, 1] - 256) / 100, np.zeros(68)))
    return points, model


class FaceDeformationTests(unittest.TestCase):
    def test_alignment_preserves_local_shape_differences(self):
        donor, model = controls()
        aligned, scale = deform.align_landmarks(model, donor)
        np.testing.assert_allclose(aligned, donor, atol=1e-8)
        self.assertAlmostEqual(scale, 100)
        model[36:42, 0] -= .1
        changed, _ = deform.align_landmarks(model, donor)
        self.assertLess(changed[36:42, 0].mean(), donor[36:42, 0].mean())

    def test_deforms_visible_face_without_moving_hidden_vertices(self):
        donor, model = controls()
        xs, ys = np.meshgrid(np.linspace(20000, 45000, 20), np.linspace(20000, 45000, 20))
        vertices = np.column_stack((xs.ravel(), ys.ravel(), np.full(xs.size, 35000))).astype(int)
        vertices = np.vstack((vertices, [32000, 32000, 30000]))
        part = {"positions": vertices.tolist(), "uvs": [(32768, 32768)] * len(vertices)}
        depth = np.full((512, 512), 35000.0)
        identity, _ = deform.deform(part, depth, donor, model)
        np.testing.assert_array_equal(identity, vertices)
        model[36:42, 0] -= .08
        changed, report = deform.deform(part, depth, donor, model)
        self.assertGreater(report["modified_output_slots"], 0)
        self.assertEqual(changed[-1], tuple(vertices[-1]))

    def test_rejects_bad_landmarks_and_unverified_mesh(self):
        donor, model = controls()
        model[0] = np.nan
        with self.assertRaisesRegex(ValueError, "finite"):
            deform.align_landmarks(model, donor)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "report.json").write_text("{}", encoding="utf-8")
            (path / "face.obj").write_text("v 0 0 0\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                deform.reconstruction_landmarks(path, path / "unused.pkl")

    def test_landmark_coordinates_can_reference_different_vertices(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            lines = ["v 0 0 0\n"] * 38365
            lines[1] = "v 1 2 3\n"
            lines[2] = "v 4 5 6\n"
            obj = "".join(lines).encode("ascii")
            (path / "face.obj").write_bytes(obj)
            (path / "report.json").write_text(json.dumps({
                "mesh_sha256": hashlib.sha256(obj).hexdigest()}), encoding="utf-8")
            indices = np.tile([0, 1, 2], (68, 1))
            indices[44] = [3, 4, 8]
            with patch.object(deform.reconstruction, "load_data", return_value={"keypoints": indices}):
                points = deform.reconstruction_landmarks(path, path / "bfm.pkl")
            np.testing.assert_array_equal(points[44], [1, 2, 6])

    def test_refuses_different_home_and_away_head_scenes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            iso = root / "source.iso"
            iso.touch()
            def read_asset(_stream, _entries, name):
                return 0, name.encode("ascii")
            def resources(asset):
                scene = b"home" if b"h.iff" in asset else b"away"
                return {(b"SCNE", "hihead"): (scene, len(scene), 0)}
            with patch.object(deform, "reconstruction_landmarks", return_value=np.zeros((68, 3))), \
                 patch.object(deform.preview, "read_archive", return_value={}), \
                 patch.object(deform.preview, "read_asset", side_effect=read_asset), \
                 patch.object(deform.preview, "resources", side_effect=resources):
                with self.assertRaisesRegex(ValueError, "Home and away"):
                    deform.run(iso, 754, root, root / "bfm", root / "output", None)
            self.assertFalse((root / "output").exists())


if __name__ == "__main__":
    unittest.main()
