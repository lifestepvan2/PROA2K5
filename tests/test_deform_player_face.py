import sys
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deform_player_face as deform
from test_texture_catalogue import texture
from test_face_transform_metadata import blended_batch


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

    def test_surface_depth_interpolates_frontmost_triangle_and_rejects_outside(self):
        vertices = np.array([[0, 0, 0], [2, 0, 2], [0, 2, 4],
                             [0, 0, 10], [2, 0, 10], [0, 2, 10]], dtype=float)
        triangles = np.array([[0, 1, 2], [3, 4, 5]])
        z, covered = deform.surface_depth(vertices, triangles, np.array([[.5, .5], [3, 3]]))
        self.assertEqual(z[0], 10)
        self.assertTrue(covered[0])
        self.assertFalse(covered[1])

    def test_surface_depth_finds_large_foreground_triangle_beyond_nearest_centroids(self):
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                             [-10, -10, 100], [100, -10, 100], [-10, 100, 100]], dtype=float)
        triangles = np.array([[0, 1, 2]] * 40 + [[3, 4, 5]])
        z, covered = deform.surface_depth(vertices, triangles, np.array([[.2, .2]]))
        self.assertTrue(covered[0])
        self.assertAlmostEqual(z[0], 100)

    def test_dense_surface_moves_profile_between_landmarks(self):
        donor, model = controls()
        xs, ys = np.meshgrid(np.linspace(20000, 45000, 20), np.linspace(20000, 45000, 20))
        vertices = np.column_stack((xs.ravel(), ys.ravel(), np.full(xs.size, 35000))).astype(int)
        part = {"positions": vertices.tolist(), "uvs": [(32768, 32768)] * len(vertices)}
        depth = np.full((512, 512), 35000.0)
        surface = (np.array([[-3, -3, 0], [3, -3, 0], [3, 3, 0], [-3, 3, 0], [0, 0, .2]]),
                   np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]]))
        baseline, _ = deform.deform(part, depth, donor, model)
        updated, report = deform.deform(part, depth, donor, model, surface=surface)
        center = np.argmin(np.sum((vertices[:, :2] - 32768) ** 2, axis=1))
        self.assertGreater(updated[center][2], baseline[center][2] + 500)
        self.assertGreater(report["dense_surface"]["covered_active_slots"], 0)
        _, screen, _ = deform.fit.projection(part, 512)
        eye_distance = np.linalg.norm(donor[36:42].mean(axis=0) - donor[42:48].mean(axis=0))
        protected = deform.eye_surface_weight(screen, donor, eye_distance) == 0
        self.assertTrue(protected.any())
        np.testing.assert_array_equal(np.asarray(updated)[protected], np.asarray(baseline)[protected])

    def test_dense_surface_fades_away_from_eye_centres(self):
        donor, _ = controls()
        eye_distance = np.linalg.norm(donor[36:42].mean(axis=0) - donor[42:48].mean(axis=0))
        points = np.vstack((donor[36:42].mean(axis=0), donor[42:48].mean(axis=0), [256, 330]))
        weight = deform.eye_surface_weight(points, donor, eye_distance)
        np.testing.assert_array_equal(weight[:2], [0, 0])
        self.assertEqual(weight[2], 1)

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
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                deform.reconstruction_surface(path)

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

    def test_face_embedding_preserves_alpha_and_reads_back(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "priority requires embedding"):
                deform.run(root / "source.iso", 497, root, root / "bfm",
                           root / "output", None, face_priority=root / "mask.png")
            self.assertFalse((root / "output").exists())
        data, system, video = texture(19, 256, 256)
        original = deform.native_texture.display(
            deform.texture_images(data, system, video, 48, [48])[0][0])
        master = original.copy()
        master.putpixel((0, 0), (100, 120, 140, original.getpixel((0, 0))[3]))
        encoded = {}

        def resource(asset, _name):
            return 0, b"", data if asset == b"before" else encoded["decoded"], system, 0

        def replace(asset, name, pixels, *, repack_archive):
            self.assertEqual((asset, name, repack_archive), (b"before", "face", True))
            encoded["decoded"] = data[:system] + pixels
            return b"after", {"changed": True}

        with patch.object(deform.player_texture_iso, "texture_resource", side_effect=resource), \
             patch.object(deform.player_texture_iso, "replace_video", side_effect=replace):
            patched, report = deform.embed_face(b"before", master,
                                                priority_mask=Image.new("L", master.size, 255))
            self.assertEqual(patched, b"after")
            self.assertEqual(report["quality"]["alpha_max_error_ps2"], 0)
            self.assertEqual(report["quality"]["priority_maximum_weight"], 8)
            master.putalpha(Image.new("L", master.size, 0))
            with self.assertRaisesRegex(ValueError, "alpha differs"):
                deform.embed_face(b"before", master)
            with self.assertRaisesRegex(ValueError, "RGBA"):
                deform.embed_face(b"before", master.convert("RGB"))

    def test_changed_binding_summary_counts_unique_sources(self):
        stream = blended_batch()
        positions, _, _, _ = deform.textured_surface_sources(stream)
        positions[0] = (positions[0][0] + 1, *positions[0][1:])
        summary = deform.changed_bindings(stream, positions)
        self.assertEqual(summary["changed_position_sources"], 1)
        self.assertEqual(summary["sources_by_blend_count"], {"1": 1})
        self.assertEqual(summary["primary_matrix_addresses"], [0x55])
        with self.assertRaisesRegex(ValueError, "slot counts"):
            deform.changed_bindings(stream, positions[:-1])


if __name__ == "__main__":
    unittest.main()
