import sys
import tempfile
import unittest
import hashlib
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
                                       selected_pid=7)
            self.assertEqual(report["selected_pid"], 7)
            self.assertTrue((output / "report.json").is_file())
            self.assertEqual(deform.call_args.kwargs, {"embed_texture": True})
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


if __name__ == "__main__":
    unittest.main()
