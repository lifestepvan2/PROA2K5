import sys
import tempfile
import unittest
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import prototype_player_face as prototype


class PrototypeFaceTests(unittest.TestCase):
    def test_runs_paired_package_pipeline_with_embedded_atlas(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "result"
            (root / "portrait").write_bytes(b"portrait")
            digest = hashlib.sha256(b"portrait").hexdigest()

            def reconstruct(_portrait, target, *_models):
                target.mkdir(parents=True)
                return {"portrait_sha256": digest}

            fitted = {"portrait_sha256": digest, "selected_pid": 7, "selection": "explicit"}
            native = {"assets": {}, "deformation": {}, "limitations": ["not game validated"]}
            with patch.object(prototype.reconstruct_player_face, "run", side_effect=reconstruct), \
                 patch.object(prototype.fit_player_face, "run", return_value=fitted), \
                 patch.object(prototype.deform_player_face, "run", return_value=native) as deform:
                report = prototype.run(root / "iso", root / "portrait", output,
                                       root / "onnx", root / "bfm", root / "tri", root / "params",
                                       selected_pid=7, prioritize_face=True)
            self.assertEqual(report["selected_pid"], 7)
            self.assertTrue((output / "report.json").is_file())
            self.assertEqual(deform.call_args.kwargs, {
                "embed_texture": True, "face_priority": output / "texture" / "atlas_coverage.png"})
            self.assertEqual(deform.call_args.args[5], output / "texture" / "fitted_face.png")

    def test_refuses_portrait_changed_between_stages(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(prototype.reconstruct_player_face, "run",
                          return_value={"portrait_sha256": "before"}), \
             patch.object(prototype.fit_player_face, "run",
                          return_value={"portrait_sha256": "after"}), \
             patch.object(prototype.deform_player_face, "run") as deform:
            root = Path(folder)
            (root / "portrait").write_bytes(b"portrait")
            with self.assertRaisesRegex(ValueError, "Portrait changed"):
                prototype.run(root / "iso", root / "portrait", root / "output",
                              root / "onnx", root / "bfm", root / "tri", root / "params")
            deform.assert_not_called()

    def test_retries_only_safety_rejections_and_records_them(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "portrait").write_bytes(b"portrait")
            digest = hashlib.sha256(b"portrait").hexdigest()
            first = {"portrait_sha256": digest, "selected_pid": 7, "selection": "ranked",
                     "candidates": [{"pid": 7}, {"pid": 8}]}
            second = {"portrait_sha256": digest, "selected_pid": 8, "selection": "explicit"}
            native = {"assets": {}, "deformation": {}, "limitations": []}
            with patch.object(prototype.reconstruct_player_face, "run",
                              return_value={"portrait_sha256": digest}), \
                 patch.object(prototype.fit_player_face, "run", side_effect=[first, second]) as fit, \
                 patch.object(prototype.deform_player_face, "run",
                              side_effect=[prototype.deform_player_face.UnsafeDeformationError("unsafe"), native]):
                report = prototype.run(root / "iso", root / "portrait", root / "output",
                                       root / "onnx", root / "bfm", root / "tri", root / "params",
                                       parser_model=root / "parser", reference_pid=99, atlas_mode="features")
            self.assertEqual(report["selected_pid"], 8)
            self.assertEqual(report["candidate_selection"], "ranked")
            self.assertEqual(report["rejected_donors"], [{"pid": 7, "error": "unsafe"}])
            self.assertEqual(json.loads((root / "output" / "rejected_donors.json").read_text()),
                             report["rejected_donors"])
            self.assertEqual(fit.call_args.kwargs["selected_pid"], 8)
            self.assertEqual(fit.call_args.kwargs["parser_model"], root / "parser")
            self.assertEqual([call.kwargs["reference_pid"] for call in fit.call_args_list], [99, 99])
            self.assertEqual([call.kwargs["atlas_mode"] for call in fit.call_args_list], ["features", "features"])
            self.assertEqual(report["atlas_mode"], "features")

    def test_feature_mode_requires_parser_before_creating_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ValueError, "requires --parser-model"):
                prototype.run(root / "iso", root / "portrait", root / "output",
                              root / "onnx", root / "bfm", root / "tri", root / "params",
                              atlas_mode="features")
            self.assertFalse((root / "output").exists())

    def test_prepared_portrait_selects_hybrid_and_survives_donor_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            portrait = root / "portrait"
            portrait.write_bytes(b"original")
            digest = hashlib.sha256(b"original").hexdigest()
            first = {"portrait_sha256": digest, "selected_pid": 7, "selection": "ranked",
                     "candidates": [{"pid": 7}, {"pid": 8}]}
            second = {"portrait_sha256": digest, "selected_pid": 8, "selection": "explicit",
                      "lighting_preparation": {"corrected_sha256": "prepared"}}
            with patch.object(prototype.portrait_lighting, "load_prepared"), \
                 patch.object(prototype.reconstruct_player_face, "run",
                              return_value={"portrait_sha256": digest}) as reconstruct, \
                 patch.object(prototype.fit_player_face, "run", side_effect=[first, second]) as fit, \
                 patch.object(prototype.deform_player_face, "run", side_effect=[
                     prototype.deform_player_face.UnsafeDeformationError("unsafe"),
                     {"assets": {}, "deformation": {}, "limitations": []}]) as deform:
                report = prototype.run(root / "iso", portrait, root / "output", root / "onnx",
                                       root / "bfm", root / "tri", root / "params",
                                       parser_model=root / "parser", prepared_portrait=root / "prepared",
                                       full_forehead=True, prioritize_face=True)
            self.assertEqual(reconstruct.call_args.args[0].read_bytes(), b"original")
            self.assertEqual([call.kwargs["prepared_portrait"] for call in fit.call_args_list],
                             [root / "prepared", root / "prepared"])
            self.assertEqual([call.kwargs["atlas_mode"] for call in fit.call_args_list], ["hybrid", "hybrid"])
            self.assertTrue(all(call.kwargs["full_forehead"] for call in fit.call_args_list))
            self.assertEqual([call.kwargs["face_priority"] for call in deform.call_args_list],
                             [root / "output" / "texture" / "atlas_coverage.png",
                              root / "output" / "texture-attempt-2" / "atlas_coverage.png"])
            self.assertEqual(report["lighting_preparation"], second["lighting_preparation"])

    def test_parser_defaults_to_features_and_photo_can_be_requested(self):
        for requested, expected in ((None, "features"), ("photo", "photo")):
            with self.subTest(requested=requested), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "portrait").write_bytes(b"portrait")
                digest = hashlib.sha256(b"portrait").hexdigest()
                fitted = {"portrait_sha256": digest, "selected_pid": 7, "selection": "explicit"}
                native = {"assets": {}, "deformation": {}, "limitations": []}
                with patch.object(prototype.reconstruct_player_face, "run",
                                  return_value={"portrait_sha256": digest}), \
                     patch.object(prototype.fit_player_face, "run", return_value=fitted) as fit, \
                     patch.object(prototype.deform_player_face, "run", return_value=native):
                    report = prototype.run(root / "iso", root / "portrait", root / "output",
                                           root / "onnx", root / "bfm", root / "tri", root / "params",
                                           selected_pid=7, parser_model=root / "parser", atlas_mode=requested)
                self.assertEqual(fit.call_args.kwargs["atlas_mode"], expected)
                self.assertEqual(report["atlas_mode"], expected)

    def test_explicit_donor_and_unrelated_errors_are_not_retried(self):
        for selected_pid, error in ((7, prototype.deform_player_face.UnsafeDeformationError("unsafe")),
                                    (None, ValueError("unrelated"))):
            with self.subTest(selected_pid=selected_pid), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "portrait").write_bytes(b"portrait")
                digest = hashlib.sha256(b"portrait").hexdigest()
                fitted = {"portrait_sha256": digest, "selected_pid": 7, "selection": "ranked",
                          "candidates": [{"pid": 7}, {"pid": 8}]}
                with patch.object(prototype.reconstruct_player_face, "run",
                                  return_value={"portrait_sha256": digest}), \
                     patch.object(prototype.fit_player_face, "run", return_value=fitted) as fit, \
                     patch.object(prototype.deform_player_face, "run", side_effect=error):
                    with self.assertRaisesRegex(type(error), str(error)):
                        prototype.run(root / "iso", root / "portrait", root / "output",
                                      root / "onnx", root / "bfm", root / "tri", root / "params",
                                      selected_pid=selected_pid)
                    self.assertEqual(fit.call_count, 1)

    def test_reports_when_every_ranked_donor_is_unsafe(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "portrait").write_bytes(b"portrait")
            digest = hashlib.sha256(b"portrait").hexdigest()
            fitted = {"portrait_sha256": digest, "selected_pid": 7, "selection": "ranked",
                      "candidates": [{"pid": 7}]}
            with patch.object(prototype.reconstruct_player_face, "run",
                              return_value={"portrait_sha256": digest}), \
                 patch.object(prototype.fit_player_face, "run", return_value=fitted), \
                 patch.object(prototype.deform_player_face, "run",
                              side_effect=prototype.deform_player_face.UnsafeDeformationError("unsafe")):
                with self.assertRaisesRegex(prototype.deform_player_face.UnsafeDeformationError,
                                            "No ranked donor"):
                    prototype.run(root / "iso", root / "portrait", root / "output",
                                  root / "onnx", root / "bfm", root / "tri", root / "params")
            self.assertEqual(json.loads((root / "output" / "rejected_donors.json").read_text()),
                             [{"pid": 7, "error": "unsafe"}])
            self.assertFalse((root / "output" / "report.json").exists())


if __name__ == "__main__":
    unittest.main()
