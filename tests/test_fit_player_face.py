import sys
import tempfile
import unittest
import hashlib
import json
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
    def test_skin_forehead_extends_to_hairline_but_stops_at_headwear(self):
        points = np.full((106, 2), 60.)
        points[np.r_[43:52, 97:106]] = np.column_stack((
            np.linspace(35, 85, 18), np.full(18, 50.)))
        face = {"points": points, "eyes": np.array([[40., 60.], [80., 60.]])}
        labels = np.ones((120, 120), dtype=np.uint8)
        labels[:20] = 17
        anchors, report = fit.skin_forehead(face, labels)
        self.assertLess(anchors[:, 1].max(), 23)
        self.assertGreaterEqual(anchors[:, 1].min(), 20)
        self.assertEqual(report["occluded_columns"], [])
        labels[32:42] = 18
        band, _ = fit.skin_forehead(face, labels)
        self.assertGreaterEqual(band[:, 1].min(), 42)
        with self.assertRaisesRegex(ValueError, "Too little visible forehead"):
            fit.skin_forehead(face, labels * 0)
        with self.assertRaisesRegex(ValueError, "--full-forehead requires --parser-model"):
            fit.run(Path("iso"), Path("portrait"), Path("output"), full_forehead=True)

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

    def test_reference_neck_changes_ranking_and_records_provenance(self):
        light = Image.new("RGB", (128, 64), (210, 170, 140))
        dark = Image.new("RGB", (128, 64), (90, 60, 45))
        atlas = Image.new("RGBA", (256, 256), (120, 100, 80, 255))
        face = {"points": np.zeros((106, 2)), "eyes": np.array([[0., 0.], [10., 0.]]),
                "skin_lab": fit.skin_tones.skin_lab(light), "pose": np.zeros(3),
                "embedding": np.ones(2), "score": .9}
        necks = {"p001h.iff": light, "p002h.iff": dark, "p099h.iff": dark}

        def resources(package):
            return {(b"TXTR", "face"): atlas, (b"TXTR", "neck"): necks[package],
                    (b"SCNE", "hihead"): (None, None)}

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "iso").write_bytes(b"iso")
            Image.new("RGB", (64, 64), "white").save(root / "portrait.png")
            with patch.object(fit, "detect", return_value=face), \
                 patch.object(fit, "hair_mask", return_value=np.zeros((4, 4), dtype=bool)), \
                 patch.object(fit, "fit_score", return_value=0.), \
                 patch.object(fit, "shortlist", return_value=[(1, .9), (2, .8)]), \
                 patch.object(fit.preview, "read_archive", return_value={}), \
                 patch.object(fit.preview, "read_asset", side_effect=lambda _s, _e, name: (None, name)), \
                 patch.object(fit.preview, "resources", side_effect=resources), \
                 patch.object(fit.preview, "scene_parts", return_value=[{"material": "face"}]), \
                 patch.object(fit.preview, "texture", side_effect=lambda image, _w, _p: image), \
                 patch.object(fit.preview, "export"), \
                 patch.object(fit, "render_face", return_value=(atlas, np.zeros((4, 4)))), \
                 patch.object(fit, "image_warp", return_value=(np.zeros((4, 4, 3)), np.ones((4, 4)))), \
                 patch.object(fit, "project_atlas", return_value=(atlas, np.ones((256, 256)))):
                baseline = fit.run(root / "iso", root / "portrait.png", root / "baseline")
                referenced = fit.run(root / "iso", root / "portrait.png", root / "referenced",
                                     reference_pid=99)
                with patch.object(fit.preview, "resources", return_value={}):
                    with self.assertRaisesRegex(ValueError, "Reference PID 99 has no neck texture"):
                        fit.run(root / "iso", root / "portrait.png", root / "missing", reference_pid=99)
                    self.assertFalse((root / "missing").exists())
            self.assertEqual(baseline["selected_pid"], 1)
            self.assertIsNone(baseline["complexion_reference"])
            self.assertEqual(referenced["selected_pid"], 2)
            self.assertEqual(referenced["complexion_reference"]["asset"], "p099h.iff")
            self.assertEqual(referenced["complexion_reference"]["neck_rgb_sha256"],
                             hashlib.sha256(dark.tobytes()).hexdigest())
            self.assertEqual(json.loads((root / "referenced" / "report.json").read_text())["complexion_reference"],
                             referenced["complexion_reference"])

    def test_complexion_sample_limits_shadow_influence(self):
        image = np.full((100, 100, 3), (150, 180, 200), dtype=np.uint8)
        image[42:55, 38:62] = (40, 50, 60)
        face = SimpleNamespace(bbox=np.array([20, 10, 80, 90]),
                               kps=np.array([[38, 30], [62, 30], [50, 45], [42, 65], [58, 65]]))
        median = fit.face_embed.skin_lab(image, face)
        brighter = fit.face_embed.skin_lab(image, face, lightness_quantile=.75)
        self.assertGreater(brighter[0], median[0])

    def test_hybrid_detects_original_but_warps_corrected_pixels(self):
        atlas = Image.new("RGBA", (256, 256), (120, 100, 80, 255))
        neck = Image.new("RGB", (128, 64), (120, 85, 65))
        original = Image.new("RGB", (64, 64), (190, 130, 90))
        corrected = Image.new("RGB", (64, 64), (140, 110, 85))
        face = {"points": np.zeros((106, 2)), "eyes": np.array([[0., 0.], [10., 0.]]),
                "skin_lab": np.array([80., 0., 0.]), "pose": np.zeros(3),
                "embedding": np.ones(2), "score": .9}
        resources = {(b"TXTR", "face"): atlas, (b"TXTR", "neck"): neck,
                     (b"SCNE", "hihead"): (None, None)}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "iso").write_bytes(b"iso")
            original.save(root / "portrait.png")
            with patch.object(fit, "detect", return_value=face) as detect, \
                 patch.object(fit.portrait_lighting, "load_prepared",
                              return_value=(corrected, np.ones((64, 64)), {"corrected_sha256": "prepared"})), \
                 patch.object(fit.face_parsing, "portrait_labels_and_mask",
                              return_value=(np.ones((64, 64)), np.ones((64, 64)))) as parsing, \
                 patch.object(fit, "hair_mask", return_value=np.zeros((4, 4), dtype=bool)), \
                 patch.object(fit, "fit_score", return_value=0.), \
                 patch.object(fit, "shortlist", return_value=[(1, .9)]), \
                 patch.object(fit.preview, "read_archive", return_value={}), \
                 patch.object(fit.preview, "read_asset", return_value=(None, b"package")), \
                 patch.object(fit.preview, "resources", return_value=resources), \
                 patch.object(fit.preview, "scene_parts", return_value=[{"material": "face"}]), \
                 patch.object(fit.preview, "texture", side_effect=lambda image, _w, _p: image), \
                 patch.object(fit.preview, "export"), \
                 patch.object(fit, "render_face", return_value=(atlas, np.zeros((4, 4)))), \
                 patch.object(fit, "image_warp", return_value=(np.zeros((4, 4, 3)), np.ones((4, 4)))) as warp, \
                 patch.object(fit, "project_atlas", return_value=(atlas, np.ones((256, 256)))) as project:
                report = fit.run(root / "iso", root / "portrait.png", root / "result",
                                 parser_model=root / "parser", prepared_portrait=root / "prepared")
            np.testing.assert_array_equal(np.asarray(detect.call_args_list[0].args[0]), np.asarray(original))
            np.testing.assert_array_equal(np.asarray(parsing.call_args.args[0]), np.asarray(original))
            np.testing.assert_array_equal(warp.call_args.args[1]["points"], face["points"])
            expected = fit.skin_tones.color.lab2rgb(
                fit.skin_tones.skin_lab(neck).reshape(1, 1, 3))[0, 0] * 255
            np.testing.assert_allclose(np.asarray(warp.call_args.args[0])[20, 20], expected, atol=1)
            self.assertTrue(project.call_args.kwargs["flat_skin"])
            self.assertEqual(report["atlas_mode"], "hybrid")
            self.assertEqual(report["lighting_preparation"]["corrected_sha256"], "prepared")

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
        flat, _ = fit.project_atlas(atlas, mapped, alpha, quad(), depth, flat_skin=True)
        self.assertEqual(flat.getpixel((150, 40)), (10, 20, 30, 42))
        np.testing.assert_array_equal(np.asarray(flat)[..., 3], np.asarray(atlas)[..., 3])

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

    def test_feature_only_portrait_flattens_skin_and_limits_beard_to_mouth(self):
        image = np.full((120, 120, 3), (200, 150, 120), dtype=np.uint8)
        image[8:22, 30:70] = (85, 65, 50)
        image[38:50, 5:18] = (90, 70, 55)
        image[60:86, 54:61] = (20, 15, 10)
        image[75:82, 8:15] = (20, 15, 10)
        labels = np.ones((120, 120), dtype=np.uint8)
        labels[32:36, 34:39] = 4
        image[32:36, 34:39] = (25, 20, 15)
        labels[55:60, 45:66] = 12
        image[55:60, 45:66] = (145, 60, 55)
        points = np.full((106, 2), 50., dtype=float)
        points[52:71] = np.column_stack((np.linspace(45, 65, 19), np.linspace(55, 60, 19)))
        face = {"points": points, "eyes": np.array([[35., 35.], [65., 35.]])}
        result, features = fit.feature_only_portrait(Image.fromarray(image), face, labels,
                                                      np.array([180., 140., 110.]))
        result = np.asarray(result)
        np.testing.assert_array_equal(result[15, 50], [180, 140, 110])
        np.testing.assert_array_equal(result[43, 10], [180, 140, 110])
        np.testing.assert_array_equal(result[78, 11], [180, 140, 110])
        self.assertTrue(features[70, 57])
        self.assertFalse(features[78, 11])
        self.assertLess(result[34, 36, 0], 80)
        self.assertLess(result[57, 55, 1], 100)

    def test_flat_atlas_blend_preserves_alpha_and_uncovered_pixels(self):
        original = np.full((96, 96, 4), (150, 115, 90, 42), dtype=np.uint8)
        original[30:70, 30:70, 0] = 30
        portrait = np.full((96, 96, 3), (180, 140, 110), dtype=float)
        coverage = np.zeros((96, 96), dtype=float)
        coverage[16:80, 16:80] = 1
        result, _ = fit.blend_flat_atlas(original, portrait, coverage)
        np.testing.assert_array_equal(result[48, 48, :3], [180, 140, 110])
        np.testing.assert_array_equal(result[0, 0], original[0, 0])
        np.testing.assert_array_equal(result[..., 3], original[..., 3])

    def test_feature_mode_requires_parser_before_creating_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            with self.assertRaisesRegex(ValueError, "requires --parser-model"):
                fit.run(Path("iso"), Path("portrait"), output, atlas_mode="features")
            self.assertFalse(output.exists())

    def test_hybrid_requires_preparation_and_parser_before_creating_output(self):
        for options in ({"atlas_mode": "hybrid"},
                        {"prepared_portrait": Path("prepared")},
                        {"prepared_portrait": Path("prepared"), "atlas_mode": "photo"}):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "output"
                with self.assertRaisesRegex(ValueError, "requires"):
                    fit.run(Path("iso"), Path("portrait"), output, **options)
                self.assertFalse(output.exists())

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
