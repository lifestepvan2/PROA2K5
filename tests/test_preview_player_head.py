import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import preview_player_head as preview


def part(name="face", x=1):
    return {"material": name, "positions": [(0, 0, 0), (x, 0, 0), (0, 2, 0)],
            "uvs": [(32768, 32768), (40960, 32768), (32768, 40960)],
            "triangles": [(0, 1, 2)]}


class HeadPreviewTests(unittest.TestCase):
    def test_workspace_resolves_renamed_masters_and_policy_and_rejects_duplicates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            rows = [{"asset": "p022h.iff", "kind": "TXTR", "texture": name,
                     "scene": name, "id": token}
                    for name, token in (("face", "abcdef12"), ("neck", "abcdef34"))]
            (root / "renamed__abcdef12.png").touch()
            (root / "neck__abcdef34.png").touch()
            (root / "_iso_encoding.json").write_text(json.dumps({
                "schema": 1, "palette_colors": {"abcdef12": 64}}), encoding="utf-8")
            with patch.object(preview, "load_manifest", return_value={"sources": rows}):
                result = preview.workspace_masters(root, "p022h.iff", {"face", "neck"})
                self.assertEqual(result["face"], (root / "renamed__abcdef12.png", 64))
                self.assertEqual(result["neck"][1], 256)
                (root / "duplicate__abcdef12.png").touch()
                with self.assertRaisesRegex(ValueError, "Duplicate"):
                    preview.workspace_masters(root, "p022h.iff", {"face", "neck"})

    def test_uv_normalization_and_obj_preserve_corner_indexes(self):
        parts = preview.normalize([part()])
        self.assertEqual(parts[0]["uvs"], [[0, 0], [1, 0], [0, 1]])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            preview.write_obj(root, "high", parts)
            obj = (root / "high.obj").read_text(encoding="ascii")
            self.assertIn("vt 0.0000000 1.0000000", obj)
            self.assertIn("f 1/1 2/2 3/3", obj)

    def test_modified_package_shared_low_and_output_protection(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, replacement, output = root / "source.iso", root / "edited.iff", root / "preview"
            source.write_bytes(b"iso")
            replacement.write_bytes(b"edited")
            high_resource = (b"high", 4, 0)
            low_resource = (b"low", 3, 0)
            tex_resource = (b"texture", 7, 0)

            def read_asset(_stream, _entries, name):
                return 0, b"common" if name == "gamedataextra.iff" else b"original"

            def resources(value):
                if value == b"common":
                    return {(b"SCNE", "low_head"): low_resource}
                if value == b"edited":
                    return {(b"SCNE", "hihead"): high_resource, (b"TXTR", "face"): tex_resource}
                self.fail("The replacement package was not used")

            def scene(data, _system):
                return [part(x=4 if data == b"high" else 1)]

            with patch.object(preview, "read_archive", return_value={}), \
                 patch.object(preview, "read_asset", side_effect=read_asset), \
                 patch.object(preview, "resources", side_effect=resources), \
                 patch.object(preview, "scene_parts", side_effect=scene), \
                 patch.object(preview, "texture", return_value=Image.new("RGBA", (2, 2), (1, 2, 3, 0))) as texture:
                face_override = root / "fitted.png"
                result = preview.export(source, 22, "h", output, asset=replacement, face_override=face_override)
                self.assertEqual(texture.call_args.args[1], (face_override, 256))
                self.assertEqual(result["low_source"], "gamedataextra.iff")
                html = (output / "index.html").read_text(encoding="utf-8")
                self.assertIn(str(replacement.resolve()).replace("\\", "\\\\"), html)
                self.assertNotIn("__HEAD_DATA__", html)
                self.assertIn("v 1.0000000", (output / "high.obj").read_text(encoding="ascii"))
                with Image.open(output / "face.png") as face:
                    self.assertEqual(face.mode, "RGB")
                with self.assertRaisesRegex(ValueError, "already exists"):
                    preview.export(source, 22, "h", output, asset=replacement)

    def test_missing_texture_is_reported_without_creating_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "source.iso", root / "preview"
            source.touch()
            with patch.object(preview, "read_archive", return_value={}), \
                 patch.object(preview, "read_asset", return_value=(0, b"package")), \
                 patch.object(preview, "resources", return_value={
                     (b"SCNE", "hihead"): (b"high", 4, 0),
                     (b"SCNE", "lohead"): (b"low", 3, 0)}), \
                 patch.object(preview, "scene_parts", return_value=[part()]):
                with self.assertRaisesRegex(ValueError, "missing face TXTR"):
                    preview.export(source, 5, "h", output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
