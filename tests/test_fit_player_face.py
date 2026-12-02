import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fit_player_face as fit


def quad():
    return {"positions": [(0, 0, 100), (100, 0, 100), (100, 100, 100), (0, 100, 100)],
            "uvs": [(32768, 40960), (40960, 40960), (40960, 32768), (32768, 32768)],
            "triangles": [(0, 1, 2), (0, 2, 3)]}


class FaceFitTests(unittest.TestCase):
    def test_face_selection_ignores_only_weak_nested_detections(self):
        face = SimpleNamespace(bbox=[186, 104, 324, 296], det_score=.86)
        artifact = SimpleNamespace(bbox=[257, 129, 288, 173], det_score=.21)
        with self.assertWarnsRegex(RuntimeWarning, "weak nested"):
            self.assertIs(fit.face_embed.single_face([artifact, face]), face)
        for ambiguous in (
            SimpleNamespace(bbox=[340, 104, 380, 160], det_score=.21),
            SimpleNamespace(bbox=[257, 129, 288, 173], det_score=.8),
            SimpleNamespace(bbox=[210, 120, 310, 260], det_score=.21),
        ):
            with self.subTest(ambiguous=ambiguous), self.assertRaisesRegex(ValueError, "found 2"):
                fit.face_embed.single_face([face, ambiguous])
        with self.assertRaisesRegex(ValueError, "found 0"):
            fit.face_embed.single_face([])

    def test_landmark_score_ignores_translation_rotation_and_scale(self):
        rng = np.random.default_rng(42)
        points = rng.uniform(-5, 5, (106, 2))
        eyes = np.array([[-2., 0.], [2., 0.]])
        rotation = np.array([[0., -1.], [1., 0.]])
        a = {"points": points, "eyes": eyes}
        b = {"points": points @ rotation.T * 3 + 15, "eyes": eyes @ rotation.T * 3 + 15}
        self.assertAlmostEqual(fit.fit_score(a, b), 0)
        b["points"][70] += [2, 4]
        self.assertGreater(fit.fit_score(a, b), .01)

    def test_donor_selection_penalizes_mismatched_neck_complexion(self):
        darker = {"landmark_error": .055, "hair_error": .68, "skin_error": 23}
        matching = {"landmark_error": .081, "hair_error": .42, "skin_error": 8}
        self.assertLess(fit.donor_score(matching, .05), fit.donor_score(darker, .05))

    def test_complexion_sample_limits_shadow_influence(self):
        image = np.full((100, 100, 3), (150, 180, 200), dtype=np.uint8)
        image[42:55, 38:62] = (40, 50, 60)
        face = SimpleNamespace(bbox=np.array([20, 10, 80, 90]),
                               kps=np.array([[38, 30], [62, 30], [50, 45], [42, 65], [58, 65]]))
        median = fit.face_embed.skin_lab(image, face)
        brighter = fit.face_embed.skin_lab(image, face, lightness_quantile=.75)
        self.assertGreater(brighter[0], median[0])

    def test_identity_warp_samples_portrait_and_feathers_boundary(self):
        rng = np.random.default_rng(11)
        points = rng.uniform(18, 82, (106, 2))
        face = {"points": points, "eyes": np.array([[35., 40.], [65., 40.]]),
                "skin_lab": np.array([10., 0., 0.])}
        gradient = np.zeros((100, 100, 3), dtype=np.uint8)
        gradient[..., 0] = np.arange(100)[None, :]
        gradient[..., 1] = np.arange(100)[:, None]
        mapped, alpha = fit.image_warp(Image.fromarray(gradient), face, face, (100, 100))
        self.assertAlmostEqual(float(mapped[50, 50, 0]), 50, delta=1)
        self.assertAlmostEqual(float(mapped[50, 50, 1]), 50, delta=1)
        self.assertEqual(alpha[0, 0], 0)
        self.assertEqual(alpha[50, 50], 1)

    def test_forehead_hair_is_not_projected_as_skin(self):
        rng = np.random.default_rng(11)
        points = rng.uniform(30, 70, (106, 2))
        points[np.r_[43:52, 97:106], 1] = 30
        face = {"points": points, "eyes": np.array([[35., 40.], [65., 40.]]),
                "skin_lab": np.array([70., 0., 0.])}
        image = np.full((100, 100, 3), 180, dtype=np.uint8)
        image[18:27, 46:56] = 20
        _, alpha = fit.image_warp(Image.fromarray(image), face, face, (100, 100))
        self.assertLess(alpha[22, 50], .05)
        self.assertGreater(alpha[22, 40], .1)
        self.assertEqual(alpha[50, 50], 1)

    def test_portrait_mask_excludes_occluded_pixels_without_touching_other_features(self):
        rng = np.random.default_rng(11)
        points = rng.uniform(18, 82, (106, 2))
        face = {"points": points, "eyes": np.array([[35., 40.], [65., 40.]]),
                "skin_lab": np.array([10., 0., 0.])}
        image = Image.new("RGB", (100, 100), (180, 160, 140))
        mask = np.ones((100, 100), dtype=np.float32)
        mask[35:45, 35:45] = 0
        _, alpha = fit.image_warp(image, face, face, (100, 100), portrait_mask=mask)
        self.assertEqual(alpha[40, 40], 0)
        self.assertEqual(alpha[50, 50], 1)
        with self.assertRaisesRegex(ValueError, "Invalid portrait face mask"):
            fit.image_warp(image, face, face, (100, 100), portrait_mask=mask[:50])

    def test_inverse_projection_preserves_alpha_and_eye_tiles(self):
        atlas = Image.new("RGBA", (256, 256), (10, 20, 30, 42))
        _, depth = fit.render_face(quad(), atlas, 128)
        mapped = np.full((128, 128, 3), (200, 30, 40), dtype=np.uint8)
        alpha = np.ones((128, 128), dtype=np.float32)
        result, coverage = fit.project_atlas(atlas, mapped, alpha, quad(), depth)
        self.assertGreater(result.getpixel((128, 128))[0], 100)
        self.assertEqual(result.getpixel((128, 128))[3], 42)
        self.assertEqual(result.getpixel((150, 40)), (10, 20, 30, 42))
        self.assertEqual(coverage[40, 150], 0)

    def test_blending_matches_edge_colours_preserves_detail_and_uncovered_pixels(self):
        original = np.full((96, 96, 4), (150, 115, 90, 42), dtype=np.uint8)
        portrait = np.full((96, 96, 3), (190, 145, 105), dtype=float)
        portrait[44:52, 44:52, 0] += 15
        coverage = np.zeros((96, 96), dtype=float)
        coverage[16:80, 16:80] = 1
        blended, applied = fit.blend_face_atlas(original, portrait, coverage)
        baseline = portrait[20, 48, :3] - original[20, 48, :3]
        matched = blended[20, 48, :3].astype(float) - original[20, 48, :3]
        self.assertLess(np.linalg.norm(matched), np.linalg.norm(baseline) / 2)
        self.assertGreater(int(blended[48, 48, 0]) - int(blended[40, 48, 0]), 10)
        np.testing.assert_array_equal(blended[0, 0], original[0, 0])
        np.testing.assert_array_equal(blended[..., 3], original[..., 3])
        self.assertLess(applied[16, 48], applied[48, 48])
        self.assertEqual(applied[0, 0], 0)

    def test_shortlist_includes_requested_donor_outside_embedding_top_k(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "embeddings.npz"
            np.savez(path, **{"tex:5": np.array([1., 0.]), "tex:22": np.array([0., 1.])})
            entries = {fit.asset_hash(fit.preview.player_asset_name(pid, "h")): (0, 1)
                       for pid in (5, 22)}
            with patch.object(fit, "CACHE", path):
                result = fit.shortlist(np.array([1., 0.]), entries, 1, [22])
                self.assertEqual([pid for pid, _ in result], [5, 22])
                with self.assertRaisesRegex(ValueError, "missing"):
                    fit.shortlist(np.array([1., 0.]), entries, 1, [999])

    def test_hair_distance_handles_identical_and_empty_masks(self):
        empty = np.zeros((4, 4), dtype=bool)
        one = empty.copy()
        one[0, 0] = True
        self.assertEqual(fit.hair_distance(empty, empty), 0)
        self.assertEqual(fit.hair_distance(one, one), 0)
        self.assertEqual(fit.hair_distance(empty, one), 1)


if __name__ == "__main__":
    unittest.main()
