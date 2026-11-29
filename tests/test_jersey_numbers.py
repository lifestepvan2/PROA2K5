import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import jersey_numbers as numbers
import generate_number_templates as previews
from created_hair_strips import encode
from inspect_created_hair_surfaces import textured_surface
from test_team_palettes import config
from team_palettes import validate


def variant(**changes):
    return {**numbers.IDENTITY, **changes}


def stream(floating=False):
    uv = struct.pack("<4f", .25, .5, .75, .5) if floating else struct.pack("<4H", 33280, 33792, 34304, 33792)
    vertices = bytes(32 if floating else 16)
    commands = (struct.pack("<I", (0x64 if floating else 0x65) << 24 | 2 << 16) + uv
                + struct.pack("<I", (0x6c if floating else 0x6d) << 24 | 2 << 16) + vertices)
    return struct.pack("<2I", 0x60000000, 0) + commands


def unidata(selector=2):
    body = bytearray(80)
    struct.pack_into("<i", body, 16, 0x20 - 16 + 1)
    struct.pack_into("<i", body, 20, 0x30 - 20 + 1)
    body[0x20:0x30] = "unidata\0".encode("utf-16le")
    struct.pack_into("<I", body, 0x38, selector)
    return struct.pack("<4s7I", b"UnAD", 80, 0, 0, 0, 0, 0, 0) + body


class NumberTests(unittest.TestCase):
    def test_identity_and_native_transform_preserve_non_uv_bytes(self):
        for floating in (False, True):
            before = stream(floating)
            self.assertEqual(numbers.change_uv(before, variant()), before)
            after = numbers.change_uv(before, variant(offset_u=.35))
            uv_start, uv_end = 12, 12 + (16 if floating else 8)
            self.assertEqual(before[:uv_start], after[:uv_start])
            self.assertEqual(before[uv_end:], after[uv_end:])
            if not floating:
                old = list(struct.iter_unpack("<2H", before[uv_start:uv_end]))
                new = list(struct.iter_unpack("<2H", after[uv_start:uv_end]))
                self.assertTrue(all(b[0] - a[0] == 717 and a[1] == b[1] for a, b in zip(old, new)))
        np.testing.assert_allclose(numbers.transform(np.array([[.25, .75]]),
                                                     variant(offset_u=.2, offset_v=-.1, scale_x=2, scale_y=.5)),
                                   [[.475, .8]])

    def test_overflow_and_invalid_config_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "overflow"):
            numbers.change_uv(stream(), variant(offset_u=100))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "numbervariants.json"
            for settings in (variant(scale_x=0), variant(scale_y=-1), variant(offset_u=True),
                             variant(offset_v=float("nan")), {**variant(), "unknown": 1}):
                path.write_text(json.dumps({"schema": 1, "variants": {str(i): settings for i in range(9)}}))
                with self.assertRaises(ValueError):
                    numbers.load_variants(path)
            path.write_text(json.dumps({"schema": 1, "variants": {"0": variant()}}))
            with self.assertRaises(ValueError):
                numbers.load_variants(path)

    def test_team_control_is_optional_and_does_not_change_lettering(self):
        before = config()
        self.assertEqual(validate(before), before)
        before["uniforms"]["home"]["number_variant"] = 6
        self.assertEqual(validate(before)["uniforms"]["home"]["numbers"], config()["uniforms"]["home"]["numbers"])
        for value in (-1, 9, True, "6", 6.0, None):
            before["uniforms"]["home"]["number_variant"] = value
            with self.assertRaises(ValueError):
                validate(before)

    def test_paired_selector_edits_use_decoded_composer_and_preserve_other_fields(self):
        controls = {Path("020") / "colours.json": config()}
        controls[next(iter(controls))]["uniforms"]["home"]["number_variant"] = 6
        collector = []
        with patch.object(numbers, "load_variants", return_value={i: variant() for i in range(9)}), \
                patch.object(numbers, "read_archive", return_value={}), \
                patch.object(numbers, "team_ids", return_value={20: 20}), \
                patch.object(numbers, "read_asset", side_effect=[(100, unidata()), (300, unidata())]):
            patches, report = numbers.prepare(io.BytesIO(), controls, texture_edits=collector)
        self.assertEqual(patches, [])
        self.assertEqual(report["selectors"][0]["variant"], 6)
        self.assertEqual([row[0] for row in collector], [132, 332])
        for _, body, original, target, scratch, info in collector:
            expected = bytearray(original)
            struct.pack_into("<I", expected, 0x38, 6)
            self.assertEqual(target, expected)
            self.assertFalse(info["compressed"])

    def test_native_defaults_are_noop_and_paired_mismatch_is_not_silent(self):
        controls = {Path("020") / "colours.json": config()}
        controls[next(iter(controls))]["uniforms"]["home"]["number_variant"] = 2
        with patch.object(numbers, "load_variants", return_value={i: variant() for i in range(9)}), \
                patch.object(numbers, "read_archive", return_value={}), \
                patch.object(numbers, "team_ids", return_value={20: 20}), \
                patch.object(numbers, "read_asset", return_value=(100, unidata())):
            self.assertEqual(numbers.prepare(io.BytesIO(), controls)[0], [])
        with patch.object(numbers, "load_variants", return_value={i: variant() for i in range(9)}), \
                patch.object(numbers, "read_archive", return_value={}), \
                patch.object(numbers, "team_ids", return_value={20: 20}), \
                patch.object(numbers, "read_asset", side_effect=[(100, unidata()), (300, unidata(6))]):
            with self.assertRaisesRegex(ValueError, "disagree"):
                numbers.prepare(io.BytesIO(), controls)

    def test_textured_surface_preserves_uvs_across_native_vertex_copies(self):
        vertices = [((30000 + x * 100, 40000 + y * 100, 33000),
                     (33000 + x * 100, 34000 - y * 100), (128, 128, 255))
                    for y in range(6) for x in range(10)]
        triangles = [(a, a + 1, a + 11) for y in range(5) for x in range(9) for a in [y * 10 + x]]
        triangles += [(a, a + 11, a + 10) for y in range(5) for x in range(9) for a in [y * 10 + x]]
        data, report = encode(vertices, triangles)
        self.assertGreater(report["copied_vertices"], 0)
        positions, uv, faces = textured_surface(data)
        expected = {v[0]: v[1] for v in vertices}
        self.assertTrue(faces)
        self.assertTrue(all(expected[position] == texture for position, texture in zip(positions, uv)))

    def test_initialization_preserves_existing_selection_and_all_other_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "020" / "colours.json"
            path.parent.mkdir()
            before = config()
            before["uniforms"]["home"]["number_variant"] = 6
            before["uniforms"]["away"] = config()["uniforms"]["home"]
            path.write_text(json.dumps(before))
            slots = root / "slots.csv"
            slots.write_text("sheet,nba_slot\nTest,20\n")
            with patch.object(previews, "read_archive", return_value={}), \
                    patch.object(numbers, "team_ids", return_value={20: 20}), \
                    patch.object(previews, "read_asset", return_value=(0, unidata())):
                self.assertEqual(previews.initialise_teams(io.BytesIO(), root, slots), 1)
                expected = json.loads(json.dumps(before))
                expected["uniforms"]["away"]["number_variant"] = 2
                self.assertEqual(json.loads(path.read_text()), expected)
                self.assertEqual(previews.initialise_teams(io.BytesIO(), root, slots), 0)

    def test_overlay_has_requested_shape_transparency_and_measurable_transforms(self):
        y, x = np.mgrid[:256, :512]
        uv = np.column_stack(((x.ravel() - 30) / 100, (y.ravel() - 50) / 100))
        base = previews.render(uv, variant())
        moved = previews.render(uv, variant(offset_u=.2, offset_v=.1))
        scaled = previews.render(uv, variant(scale_x=1.5, scale_y=.5))
        self.assertEqual((base.mode, base.size), ("RGBA", (512, 256)))
        self.assertEqual(base.getpixel((511, 255))[3], 0)
        self.assertEqual(base.getbbox(), (30, 50, 131, 151))
        self.assertEqual(moved.getbbox(), (10, 40, 111, 141))
        self.assertEqual(scaled.getbbox(), (5, 75, 156, 126))

    def test_overlay_does_not_project_front_numbers_onto_far_side_of_torso(self):
        vertices = np.array([[0, 0, 10], [1, 0, 10], [0, 1, 10]])
        points = np.array([[.25, .25, 10], [.25, .25, -10]])
        indices, weights = previews.number_mapping(points, vertices, np.array([[0, 1, 2]]), max_gap=1)
        self.assertEqual(indices.tolist(), [0, -1])
        np.testing.assert_allclose(weights[0], [.5, .25, .25])

    def test_projected_number_coordinates_apply_each_selected_variant_once(self):
        vertices = np.array([[0, 0, 10], [1, 0, 10], [0, 1, 10]])
        faces = [(0, 1, 2)]
        uniform_uv = [(32768, 32768), (36864, 32768), (32768, 36864)]
        number_uv = [(32768, 32768), (34816, 32768), (32768, 34816)]
        streams = [("uniform", 0, b"uniform"), ("chest_number", 0, b"number")]
        surfaces = {"uniform": (vertices, uniform_uv, faces), "number": (vertices, number_uv, faces)}
        variants = {0: variant(offset_u=.2, offset_v=-.1, scale_x=2, scale_y=.5)}
        with patch.object(previews.numbers, "read_scene", return_value=(0, b"", b"", 0, 0)), \
                patch.object(previews.numbers, "scene_streams", return_value=streams), \
                patch.object(previews.numbers, "change_uv"), \
                patch.object(previews, "textured_surface",
                             side_effect=lambda data: surfaces[data.decode()]), \
                patch.object(previews, "jersey_positions", return_value=np.array([[.25, .25, 10.]])):
            coords = previews.number_coordinates(io.BytesIO(), variants, {0}, entries={})
        np.testing.assert_allclose(coords[0], numbers.transform(np.array([[.25, .25]]), variants[0]))

    def test_failed_regeneration_does_not_truncate_existing_overlay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.iso"
            source.touch()
            path = root / "variant_0.png"
            Image.new("RGBA", (512, 256), (255, 0, 0, 128)).save(path)
            before = path.read_bytes()
            images = [Image.new("RGBA", (512, 256), (0, 0, 255, 128)) for _ in range(9)]
            with patch.object(previews, "templates", return_value=images), \
                    patch.object(previews.workspace_images.os, "replace", side_effect=OSError("locked")):
                with self.assertRaisesRegex(OSError, "locked"):
                    previews.generate(source=source, output=root)
            self.assertEqual(path.read_bytes(), before)
            self.assertFalse(list(root.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
