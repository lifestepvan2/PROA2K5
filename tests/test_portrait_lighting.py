import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import portrait_lighting as lighting


class PortraitLightingTests(unittest.TestCase):
    def test_albedo_detail_recovers_features_without_transferring_skin_shadows(self):
        labels = np.ones((120, 120), dtype=np.uint8)
        labels[40:44, 34:50] = 2
        labels[40:44, 70:86] = 3
        labels[76:81, 50:70] = 12
        albedo = np.full((120, 120, 3), (170, 135, 110), dtype=np.uint8)
        albedo[labels > 1] = (120, 95, 80)
        albedo[84:102, 45:75] = (60, 45, 35)
        reflectance = lighting.linear(albedo / 255)
        reflectance[labels == 12] *= [1.1, .6, .6]
        reflectance[labels == 2] *= .3
        reflectance[labels == 3] *= .3
        reflectance[86:100:2, 45:75] *= .3
        reflectance[80:100, 8:20] *= .2
        # A broad coloured cast covers skin and features on one side.
        reflectance[:, :60] *= [.55, .65, .75]
        source = lighting.image_from_linear(reflectance)
        weight = np.ones(labels.shape)
        weight[84:102, 45:75] = 0
        weight[80:100, 8:20] = 0
        points = np.full((106, 2), 60.)
        points[52:71, 1] = np.linspace(76, 81, 19)
        face = {"points": points, "eyes": np.array([[40., 50.], [80., 50.]])}
        result, mask, report = lighting.restore_albedo_detail(
            Image.fromarray(albedo), source, labels, weight, face, strength=.8)
        rgb = np.asarray(result)
        np.testing.assert_array_equal(rgb[mask == 0], albedo[mask == 0])
        np.testing.assert_array_equal(rgb[20, 30], albedo[20, 30])
        np.testing.assert_array_equal(rgb[90, 14], albedo[90, 14])
        self.assertLess(rgb[42, 42].mean(), albedo[42, 42].mean() * .8)
        self.assertGreater(rgb[78, 64, 0] / rgb[78, 64, 1], 1.5)
        self.assertGreater(rgb[91, 65].mean() - rgb[90, 65].mean(), 8)
        self.assertLess(abs(float(rgb[42, 42].mean()) - rgb[42, 78].mean()), 10)
        self.assertEqual(report["strength"], .8)
        with self.assertRaisesRegex(ValueError, "strength"):
            lighting.restore_albedo_detail(Image.fromarray(albedo), source, labels, weight, face, strength=np.nan)
        with self.assertRaisesRegex(ValueError, "Too little reliable skin"):
            lighting.restore_albedo_detail(Image.fromarray(albedo), source, labels, weight * 0, face, strength=.8)

    def test_direct_albedo_restores_only_eyes_with_local_colour_matching(self):
        labels = np.ones((96, 96), dtype=np.uint8)
        labels[32:39, 25:36] = 4
        labels[32:39, 60:71] = 5
        original = np.full((96, 96, 3), (200, 160, 130), dtype=np.uint8)
        original[labels > 1] = (190, 185, 180)
        original[34:37, 29:32] = 25
        original[34:37, 64:67] = 25
        original[5:20, 15:80] = 45
        albedo = np.full((96, 96, 3), (160, 120, 100), dtype=np.uint8)
        albedo[labels > 1] = 0
        eyes = np.array([[30., 35.], [65., 35.]])
        output, mask, report = lighting.restore_albedo_eyes(
            Image.fromarray(albedo), Image.fromarray(original), labels, np.ones((96, 96)), eyes)
        output = np.asarray(output)
        np.testing.assert_array_equal(output[mask == 0], albedo[mask == 0])
        np.testing.assert_array_equal(output[10, 40], [160, 120, 100])
        self.assertEqual(mask[35, 30], 1)
        self.assertGreater(output[33, 27].mean(), output[35, 30].mean() * 3)
        self.assertTrue(np.all(output[35, 30] > 0))
        self.assertTrue(all(not eye["gain_limited"] for eye in report["eyes"]))
        with self.assertRaisesRegex(ValueError, "No usable parsed eye"):
            lighting.restore_albedo_eyes(Image.fromarray(albedo), Image.fromarray(original),
                                         np.ones((96, 96)), np.ones((96, 96)), eyes)
        with self.assertRaisesRegex(ValueError, "Too little reliable skin"):
            lighting.restore_albedo_eyes(Image.fromarray(albedo), Image.fromarray(original),
                                         labels, np.zeros((96, 96)), eyes)
        brighter = np.full_like(albedo, 200)
        dim = np.full_like(original, 120)
        dim[labels > 1] = 220
        highlighted, _, _ = lighting.restore_albedo_eyes(
            Image.fromarray(brighter), Image.fromarray(dim), labels, np.ones((96, 96)), eyes)
        self.assertLess(np.asarray(highlighted)[35, 30].max(), 250)
        contours = np.array([[[25, 34], [35, 34], [35, 36], [25, 36], [30, 35]]] * 2, dtype=float)
        contours[1, :, 0] += 35
        contours = np.tile(contours, (1, 2, 1))
        with self.assertWarnsRegex(RuntimeWarning, "visible landmark-bounded eyelids"):
            closed, closed_mask, closed_report = lighting.restore_albedo_eyes(
                Image.fromarray(albedo), Image.fromarray(original), np.ones((96, 96)),
                np.ones((96, 96)), eyes, eye_contours=contours)
        self.assertEqual(closed_mask[35, 30], 1)
        self.assertEqual(closed_report["eyes"][0]["mask_source"], "dense visible eyelid")
        np.testing.assert_array_equal(np.asarray(closed)[closed_mask == 0], albedo[closed_mask == 0])
        with self.assertRaisesRegex(ValueError, "No usable parsed eye"):
            lighting.restore_albedo_eyes(Image.fromarray(albedo), Image.fromarray(original),
                                         np.full((96, 96), 17), np.ones((96, 96)), eyes,
                                         eye_contours=contours)

    def test_prepares_both_albedo_spaces_as_provenance_bound_texture_inputs(self):
        import fit_player_face

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "portrait.png"
            original = Image.new("RGB", (96, 96), (200, 160, 130))
            original.save(photo)
            prepared = root / "prepared"
            prepared.mkdir()
            original.save(prepared / "corrected.png")
            Image.new("RGB", original.size, (160, 120, 100)).save(prepared / "appearance_albedo.png")
            lighting.save_map(prepared / "albedo.png", np.full((96, 96, 3), .25))
            lighting.save_map(prepared / "skin_weight.png", np.ones((96, 96)))
            report = {"schema": 1, "portrait_sha256": lighting.digest(photo), "size": list(original.size),
                      "corrected_sha256": lighting.digest(prepared / "corrected.png")}
            (prepared / "report.json").write_text(json.dumps(report), encoding="utf-8")
            (root / "parser").write_bytes(b"parser")
            labels = np.ones((96, 96), dtype=np.uint8)
            labels[32:39, 25:36] = 4
            labels[32:39, 60:71] = 5
            points = np.full((106, 2), 50.)
            points[52:71, 1] = 65
            face = {"points": points, "eyes": np.array([[30., 35.], [65., 35.]])}
            with patch.object(fit_player_face, "detect", return_value=face) as detect, \
                 patch.object(lighting.face_parsing, "portrait_labels_and_mask",
                              return_value=(labels, np.ones((96, 96)))):
                for model, expected in (("lighting", [137, 137, 137]), ("appearance", [160, 120, 100])):
                    target = root / model
                    result = lighting.prepare_albedo(photo, prepared, target, root / "parser", model=model)
                    image, _, provenance = lighting.load_prepared(target, photo)
                    np.testing.assert_allclose(np.asarray(image)[10, 40], expected, atol=1)
                    self.assertEqual(provenance["texture_source"], model + "-albedo")
                    self.assertFalse(provenance["manually_edited"])
                    self.assertEqual(result["portrait_sha256"], report["portrait_sha256"])
                    self.assertTrue((target / "eye_restore_mask.png").exists())
                labels[25:28, 25:36] = 2
                labels[65:69, 40:56] = 12
                target = root / "detail"
                result = lighting.prepare_albedo(photo, prepared, target, root / "parser",
                                                 detail_strength=.8)
                _, _, provenance = lighting.load_prepared(target, photo)
                self.assertEqual(provenance["texture_source"], "lighting-albedo-detail")
                self.assertEqual(result["correction"]["detail"]["strength"], .8)
                self.assertEqual(result["map_sha256"]["detail_restore_mask"],
                                 lighting.digest(target / "detail_restore_mask.png"))
            np.testing.assert_array_equal(np.asarray(detect.call_args.args[0]), np.asarray(original))
            self.assertEqual(lighting.digest(photo), report["portrait_sha256"])

    def test_flat_lighting_and_excluded_pixels_are_unchanged(self):
        rgb = np.random.default_rng(42).integers(0, 256, (32, 32, 3), dtype=np.uint8)
        image = Image.fromarray(rgb)
        corrected, _ = lighting.correct_lighting(
            image, np.full((32, 32, 3), .5), lighting.linear(rgb / 255),
            np.zeros((32, 32, 3)), np.ones((32, 32)), np.ones((32, 32)))
        np.testing.assert_array_equal(np.asarray(corrected), rgb)
        with self.assertWarnsRegex(RuntimeWarning, "intrinsic fit"):
            corrected, _ = lighting.correct_lighting(
                image, np.random.default_rng(2).uniform(.1, .9, (32, 32, 3)),
                lighting.linear(rgb / 255), np.zeros((32, 32, 3)),
                np.ones((32, 32)), np.zeros((32, 32)))
        np.testing.assert_array_equal(np.asarray(corrected), rgb)

    def test_calibrates_uncalibrated_residual_without_highlight_amplification(self):
        albedo = np.full((64, 64, 3), .25)
        shading = np.full_like(albedo, .8)
        shading[:, :32] = .2
        residual = np.full_like(albedo, .02)
        residual[:32, :32] = .2
        image = lighting.image_from_linear(albedo * shading * 1.3 + residual * 1.6)
        first, report = lighting.correct_lighting(
            image, shading, albedo, residual, np.ones((64, 64)), np.ones((64, 64)))
        scaled, _ = lighting.correct_lighting(
            image, shading * .5, albedo, residual * .25, np.ones((64, 64)), np.ones((64, 64)))
        np.testing.assert_array_equal(np.asarray(first), np.asarray(scaled))
        samples = np.asarray(first)[[16, 16, 48, 48], [16, 48, 16, 48]]
        self.assertLessEqual(np.ptp(samples, axis=0).max(), 2)
        self.assertAlmostEqual(report["calibration_rgb"][0]["diffuse_scale"], 1.3, delta=.03)
        self.assertAlmostEqual(report["calibration_rgb"][0]["residual_scale"], 1.6, delta=.03)

    def test_removes_coloured_shadow_without_replacing_beard_detail(self):
        albedo = np.full((96, 96, 3), (.3, .18, .1))
        albedo[60:75, 35:65] *= .1
        shade = np.full_like(albedo, (.3, .4, .5))
        shade[:, :48] *= np.array([.25, .4, .5])
        image = lighting.image_from_linear(albedo * shade)
        corrected, report = lighting.correct_lighting(
            image, shade, albedo, np.zeros_like(albedo), np.ones((96, 96)), np.ones((96, 96)), max_gain=8)
        rgb = np.asarray(corrected, dtype=float)
        np.testing.assert_allclose(rgb[30, 20], rgb[30, 75], atol=2)
        self.assertLess(rgb[66, 40].mean(), rgb[40, 40].mean() * .5)
        self.assertLessEqual(report["gain_max"], 8)

    def test_material_guidance_excludes_beard_without_using_pixel_darkness(self):
        labels = np.ones((96, 96), dtype=np.uint8)
        roughness = np.full((96, 96), .5)
        roughness[65:, 20:76] = .9
        points = np.full((106, 2), 50., dtype=float)
        points[52:71, 1] = 60
        face = {"points": points, "eyes": np.array([[30., 30.], [65., 30.]])}
        weight = lighting.material_skin_weight(labels, roughness, np.zeros_like(roughness), face)
        self.assertEqual(weight[30, 25], 1)
        self.assertEqual(weight[75, 40], 0)

    def test_matching_dark_skin_preserves_black_detail_and_matches_reference(self):
        rgb = np.full((96, 96, 3), (218, 138, 97), dtype=np.uint8)
        rgb[50:60, 30:65] = (20, 12, 8)
        weight = np.ones((96, 96))
        weight[50:60, 30:65] = 0
        result, report = lighting.match_skin(Image.fromarray(rgb), weight, np.array([120., 83., 63.]))
        np.testing.assert_allclose(np.asarray(result)[20, 20], [120, 83, 63], atol=1)
        self.assertTrue(np.all(np.asarray(result)[55, 40] > 0))
        self.assertFalse(report["gain_limited"])

    def test_rejects_bad_maps_and_insufficient_skin(self):
        image = Image.new("RGB", (20, 20), (100, 80, 60))
        for value in (np.full((20, 20, 3), np.nan), np.full((20, 20, 3), 2), np.ones((10, 10, 3))):
            with self.subTest(shape=value.shape), self.assertRaisesRegex(ValueError, "Invalid shading"):
                lighting.correct_lighting(image, value, np.full((20, 20, 3), .3), np.zeros((20, 20, 3)),
                                          np.ones((20, 20)), np.ones((20, 20)))
        with self.assertRaisesRegex(ValueError, "Too little"):
            lighting.correct_lighting(image, np.ones((20, 20, 3)), np.full((20, 20, 3), .3),
                                      np.zeros((20, 20, 3)), np.zeros((20, 20)), np.ones((20, 20)))

    def test_editable_maps_rebuild_and_prepared_portrait_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "portrait.png"
            Image.new("RGB", (20, 20), (100, 80, 60)).save(photo)
            maps = root / "maps"
            maps.mkdir()
            report = {"schema": 1, "portrait_sha256": lighting.digest(photo), "size": [20, 20]}
            (maps / "report.json").write_text(json.dumps(report), encoding="utf-8")
            for name in lighting.MAPS:
                shape = (20, 20, 3) if name in lighting.RGB_MAPS else (20, 20)
                lighting.save_map(maps / (name + ".png"), np.full(shape, .5 if name == "shading" else 1))
            lighting.run(photo, root / "prepared", maps=maps)
            image, weight, provenance = lighting.load_prepared(root / "prepared", photo)
            self.assertEqual(image.size, (20, 20))
            self.assertEqual(weight.min(), 1)
            self.assertFalse(provenance["manually_edited"])
            Image.new("RGB", (20, 20), (120, 80, 60)).save(root / "prepared" / "corrected.png")
            with self.assertWarnsRegex(RuntimeWarning, "manually edited"):
                _, _, provenance = lighting.load_prepared(root / "prepared", photo)
            self.assertTrue(provenance["manually_edited"])
            Image.new("RGB", (20, 20), "white").save(photo)
            with self.assertRaisesRegex(ValueError, "does not match"):
                lighting.load_prepared(root / "prepared", photo)
            with self.assertRaisesRegex(ValueError, "do not match"):
                lighting.run(photo, root / "wrong", maps=maps)
            self.assertFalse((root / "wrong").exists())

    def test_local_inference_contract_and_modality_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary)
            config = {"_class_name": "MarigoldIntrinsicsPipeline",
                      "target_properties": {"target_names": ["albedo", "shading", "residual"],
                                            **{name: {"prediction_space": "linear", "up_to_scale": name != "albedo"}
                                               for name in ("albedo", "shading", "residual")}}}
            (model / "model_index.json").write_text(json.dumps(config), encoding="utf-8")
            pipeline = MagicMock()
            pipeline.return_value = SimpleNamespace(prediction=np.full((3, 16, 20, 3), .5))
            factory = MagicMock()
            factory.from_pretrained.return_value = pipeline
            torch = MagicMock()
            with patch.dict(sys.modules, {"torch": torch,
                                         "diffusers": SimpleNamespace(MarigoldIntrinsicsPipeline=factory)}):
                result, report = lighting.infer(Image.new("RGB", (20, 16)), model, "lighting",
                                                 device="cpu", steps=4, resolution=64, seed=7)
                with self.assertRaisesRegex(ValueError, "Not a Marigold appearance"):
                    lighting.infer(Image.new("RGB", (20, 16)), model, "appearance",
                                   device="cpu", steps=4, resolution=64, seed=7)
                config["target_properties"]["shading"]["prediction_space"] = "srgb"
                (model / "model_index.json").write_text(json.dumps(config), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "prediction spaces"):
                    lighting.infer(Image.new("RGB", (20, 16)), model, "lighting",
                                   device="cpu", steps=4, resolution=64, seed=7)
                config["target_properties"]["shading"]["prediction_space"] = "linear"
                (model / "model_index.json").write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(result.shape, (3, 16, 20, 3))
            self.assertTrue(factory.from_pretrained.call_args.kwargs["local_files_only"])
            self.assertTrue(factory.from_pretrained.call_args.kwargs["use_safetensors"])
            self.assertEqual(report["files_sha256"]["model_index.json"],
                             hashlib.sha256((model / "model_index.json").read_bytes()).hexdigest())

    def test_refuses_source_portrait_changed_during_inference(self):
        import fit_player_face

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "portrait.png"
            Image.new("RGB", (32, 32), (100, 80, 60)).save(photo)
            (root / "parser").write_bytes(b"parser")
            points = np.full((106, 2), 26.)
            face = {"points": points, "eyes": np.array([[10., 10.], [22., 10.]])}

            def infer(_image, _model, kind, **_options):
                if kind == "appearance":
                    Image.new("RGB", (32, 32), "white").save(photo)
                return np.full((3 if kind == "lighting" else 2, 32, 32, 3), .5), {}

            with patch.object(fit_player_face, "detect", return_value=face), \
                 patch.object(lighting.face_parsing, "portrait_labels_and_mask",
                              return_value=(np.ones((32, 32)), np.ones((32, 32)))), \
                 patch.object(lighting, "infer", side_effect=infer):
                with self.assertRaisesRegex(ValueError, "Portrait changed"):
                    lighting.run(photo, root / "output", lighting_model=root / "lighting",
                                 appearance_model=root / "appearance", parser_model=root / "parser")
            self.assertFalse((root / "output").exists())


if __name__ == "__main__":
    unittest.main()
