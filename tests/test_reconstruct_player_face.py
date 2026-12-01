import pickle
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reconstruct_player_face as reconstruction


class ReconstructionTests(unittest.TestCase):
    def test_face_projection_uses_camera_and_roi_without_changing_shape(self):
        points = np.array([[0, 0, 1], [1, 0, 1], [0, 1, 1]], dtype=np.float32)
        bfm = {"u": points.T.reshape(-1, 1, order="F"),
               "w_shp": np.zeros((9, 40)), "w_exp": np.zeros((9, 10))}
        camera = np.array([[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0]], dtype=float)
        param = np.concatenate((camera.ravel(), np.zeros(50)))
        result = reconstruction.reconstruct(param, bfm, np.array([[0], [1], [2]]),
                                            (10, 20, 130, 140), (200, 200))
        np.testing.assert_allclose(result["uvs"], [[.05, .7], [.055, .7], [.05, .695]])
        self.assertEqual(result["triangles"], [[0, 1, 2]])
        self.assertGreater(result["positions"][1][0], result["positions"][0][0])

    def test_crop_pads_near_portrait_edges(self):
        image = np.full((20, 20, 3), 255, dtype=np.uint8)
        crop, roi = reconstruction.crop_face(image, np.array([0, 0, 10, 10]))
        self.assertEqual(crop.shape, (120, 120, 3))
        self.assertLess(roi[0], 0)
        self.assertTrue(np.any(crop == 0))
        self.assertTrue(np.any(crop == 255))

    def test_predicted_shape_coefficients_change_geometry(self):
        points = np.array([[0, 0, 0], [1, 0, 0], [0, 2, 1]], dtype=float)
        basis = np.zeros((9, 40))
        basis[3, 0] = 0.5
        bfm = {"u": points.T.reshape(-1, 1, order="F"),
               "w_shp": basis, "w_exp": np.zeros((9, 10))}
        param = np.concatenate((np.eye(3, 4).ravel(), np.zeros(50)))
        tri = np.array([[0], [1], [2]])
        original = reconstruction.reconstruct(param, bfm, tri, (0, 0, 120, 120), (120, 120))
        param[12] = 1
        changed = reconstruction.reconstruct(param, bfm, tri, (0, 0, 120, 120), (120, 120))
        self.assertNotEqual(original["positions"], changed["positions"])

    def test_data_rejects_unverified_pickle(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "model.pkl"
            path.write_bytes(pickle.dumps({"not": "the model"}))
            with self.assertRaisesRegex(ValueError, "not the verified upstream"):
                reconstruction.load_data(path, "bfm")

    def test_rejects_unverified_onnx_before_creating_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "model.onnx"
            path.write_bytes(b"not the model")
            output = root / "output"
            with self.assertRaisesRegex(ValueError, "not the verified 3DDFA"):
                reconstruction.run(root / "portrait.png", output, path, path, path, path)
            self.assertFalse(output.exists())

    def test_invalid_triangle_is_rejected(self):
        bfm = {"u": np.zeros((9, 1)), "w_shp": np.zeros((9, 40)), "w_exp": np.zeros((9, 10))}
        with self.assertRaisesRegex(ValueError, "out of bounds"):
            reconstruction.reconstruct(np.zeros(62), bfm, np.array([[0], [1], [3]]),
                                       (0, 0, 120, 120), (120, 120))


if __name__ == "__main__":
    unittest.main()
