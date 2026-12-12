import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import haircolour
import texture_iso_workspace as native
import test_texture_catalogue as fixtures


class HairColourTests(unittest.TestCase):
    def test_colourise_preserves_alpha_palette_and_shading(self):
        source = Image.fromarray(np.array([[
            [20, 10, 5, 0], [30, 20, 10, 128], [80, 60, 40, 255],
            [160, 120, 80, 255], [30, 20, 10, 128],
        ]], dtype=np.uint8))
        target = (120, 80, 50)
        output = np.asarray(haircolour.colourise([source], target, 1)[0])
        before = np.asarray(source)
        np.testing.assert_array_equal(output[..., 3], before[..., 3])
        np.testing.assert_array_equal(output[0, 0], before[0, 0])
        np.testing.assert_array_equal(output[0, 1], output[0, 4])
        self.assertLessEqual(len(np.unique(output.reshape(-1, 4), axis=0)),
                             len(np.unique(before.reshape(-1, 4), axis=0)))
        self.assertLess(output[0, 1, :3].mean(), output[0, 2, :3].mean())
        self.assertLess(output[0, 2, :3].mean(), output[0, 3, :3].mean())
        np.testing.assert_array_equal(np.asarray(haircolour.colourise([source], target, 0)[0]), before)
        with self.assertRaisesRegex(ValueError, "Strength"):
            haircolour.colourise([source], target, float("nan"))

    def test_native_composer_preserves_generated_hair_alpha_and_rgb(self):
        body, system, video = fixtures.texture()
        header = struct.pack("<4s7I", b"TXTR", len(body), system, video, 0, 0, 0, 0)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.iso"
            source.write_bytes(header + body)
            identity = native.digest(
                f"{native.SOURCE_SHA256}:{haircolour.remaining.HAIR_ASSET}:0:48".encode())[:8]
            row = {"id": identity, "asset_hash": haircolour.remaining.HAIR_ASSET, "ordinal": 0,
                   "descriptor": 48, "descriptor_offsets": [48], "iso_offset": 0, "chunk_offset": 0,
                   "asset_size": len(header + body), "kind": "TXTR", "stored": len(body), "system": system,
                   "video": video, "scratch": 0, "compressed": False, "stored_sha256": native.digest(body),
                   "group": "unresolved", "texture": "hair0304", "slot": None, "asset": "hash:cc75b6d5",
                   "layout": "linear",
                   "original_display_digest": "different"}
            master = Image.fromarray(np.array([[[9, 20, 30, 0], [100, 50, 20, 31]],
                                                [[120, 60, 30, 127], [150, 70, 40, 255]]], dtype=np.uint8))
            master.save(root / f"hair__{identity}.png")
            (root / native.MANIFEST).write_text(json.dumps({
                "schema": 1, "source_sha256": native.SOURCE_SHA256, "sources": [row],
                "unseeded_centerlogo": [], "exceptions": []}), encoding="utf-8")
            with patch.object(native, "read_archive", return_value={
                    int(haircolour.remaining.HAIR_ASSET, 16): (0, len(header + body))}):
                with source.open("rb") as stream:
                    patches, report = native.prepare(stream, root)
            self.assertEqual(len(patches), 1)
            self.assertEqual(report["textures"][0]["alpha_max_error_ps2"], 0)
            self.assertEqual(report["textures"][0]["rgb_rmse_all"], 0)
            decoded, _, _, _ = native.texture_images(patches[0][2], system, video, 48, [48])
            np.testing.assert_array_equal(np.asarray(native.display(decoded[0])), np.asarray(master))

    def test_slot_workflow_uses_persistent_originals_and_protects_manual_edits(self):
        body, system, video = fixtures.texture()
        images, _, _, _ = native.texture_images(body, system, video, 48, [48])
        original = native.display(images[0])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "workspace"
            workspace.mkdir()
            source = root / "source.iso"
            source.write_bytes(b"fixture")
            rows = []
            for idx in range(4):
                for style in [f"{i:02d}" for i in range(27)] + ["04b"]:
                    name = f"hair{idx:02d}{style}"
                    identity = f"{len(rows):08x}"
                    path = workspace / "hair" / f"{name}__{identity}.png"
                    path.parent.mkdir(exist_ok=True)
                    original.save(path)
                    rows.append({"id": identity, "asset_hash": haircolour.remaining.HAIR_ASSET,
                                 "texture": name, "original_display_digest": native.image_digest(original),
                                 "iso_offset": 0, "asset_size": len(body), "system": system, "video": video,
                                 "descriptor": 48, "descriptor_offsets": [48]})
            (workspace / haircolour.remaining.MANIFEST).write_text(json.dumps({
                "schema": 1, "source_sha256": native.SOURCE_SHA256, "sources": rows}), encoding="utf-8")
            entries = {int(haircolour.remaining.HAIR_ASSET, 16): (0, len(body))}
            with patch.object(native, "hash_stream", return_value=native.SOURCE_SHA256), \
                 patch.object(native, "read_archive", return_value=entries), \
                 patch.object(native, "source_bytes", return_value=(body, body)):
                report = haircolour.run(workspace, source, 3, "#76503A", dry_run=True)
                self.assertEqual(report["masters"], 28)
                self.assertFalse((workspace / haircolour.ORIGINALS).exists())
                haircolour.run(workspace, source, 3, "#76503A")
            row = next(r for r in rows if r["texture"] == "hair0304")
            first = workspace / "hair" / f"hair0304__{row['id']}.png"
            before = first.read_bytes()
            source.unlink()
            haircolour.run(workspace, source, 3, "#76503A")
            self.assertEqual(first.read_bytes(), before)
            haircolour.run(workspace, source, 3, "#947353")
            haircolour.run(workspace, source, 3, "#76503A")
            self.assertEqual(first.read_bytes(), before)
            Image.new("RGBA", (2, 2), (5, 6, 7, 255)).save(first)
            with self.assertRaisesRegex(ValueError, "manual edits"):
                haircolour.run(workspace, source, 3, "#76503A")
            haircolour.run(workspace, source, 3, "#76503A", force=True)
            self.assertEqual(first.read_bytes(), before)
            with self.assertRaisesRegex(ValueError, "index"):
                haircolour.run(workspace, source, 0, "#76503A")
            slot1 = next(r for r in rows if r["texture"] == "hair0100")
            with Image.open(workspace / "hair" / f"hair0100__{slot1['id']}.png") as image:
                self.assertEqual(native.image_digest(image), slot1["original_display_digest"])
            (workspace / haircolour.ORIGINALS / f"{row['id']}.png").unlink()
            with self.assertRaisesRegex(ValueError, "missing original"):
                haircolour.run(workspace, source, 3, "#76503A")


if __name__ == "__main__":
    unittest.main()
