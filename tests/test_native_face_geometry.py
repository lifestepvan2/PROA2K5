import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import created_hair_strips
import native_face_geometry as geometry
from inspect_created_hair_surfaces import textured_surface_sources
from test_vc_lz import literal_stream
from vc_lz import decode


def mesh():
    vertices = [((100 + i, 200 + i, 300 + i), (1000 + i, 2000), (12, 34, 56))
                for i in range(65)]
    faces = [(i, i + 1, i + 2) if i % 2 == 0 else (i + 1, i, i + 2)
             for i in range(63)]
    return created_hair_strips.encode(vertices, faces)[0]


class NativeFaceGeometryTests(unittest.TestCase):
    def test_edit_preserves_everything_but_positions_and_copy_references(self):
        stream = mesh()
        vertices, uvs, triangles, sources = textured_surface_sources(stream)
        self.assertLess(len(set(sources)), len(sources))
        target = [(x + 3, y, z - 2) for x, y, z in vertices]
        edited = geometry.replace_positions(stream, target)
        actual, actual_uvs, actual_triangles, actual_sources = textured_surface_sources(edited)
        self.assertEqual((actual, actual_uvs, actual_triangles, actual_sources),
                         (target, uvs, triangles, sources))
        changed = {i for i, (a, b) in enumerate(zip(stream, edited)) if a != b}
        allowed = {i for source in sources for i in range(source, source + 6)}
        self.assertTrue(changed)
        self.assertLessEqual(changed, allowed)
        self.assertEqual(geometry.replace_positions(stream, vertices), stream)

    def test_rejects_conflicting_copies_and_invalid_positions(self):
        stream = mesh()
        vertices, _, _, sources = textured_surface_sources(stream)
        first = next(i for i, source in enumerate(sources) if sources.count(source) > 1)
        target = list(vertices)
        x, y, z = target[first]
        target[first] = (x + 1, y, z)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            geometry.replace_positions(stream, target)
        target = list(vertices)
        target[0] = (-1, 0, 0)
        with self.assertRaisesRegex(ValueError, "outside"):
            geometry.replace_positions(stream, target)
        with self.assertRaisesRegex(ValueError, "Expected"):
            geometry.replace_positions(stream, target[:-1])

    def test_asset_scene_replacement_roundtrips_and_preserves_other_chunks(self):
        stream = mesh()
        original_scene = b"prefix" + stream + b"suffix"
        body = literal_stream(original_scene)
        header = struct.pack("<4s7I", b"SCNE", len(body), len(original_scene),
                             0, 0xFEEDBEEF, len(body), 0x1234, 0x5678)
        other = struct.pack("<4s7I", b"OTHER", 1, 0, 0, 0, 0, 0, 0) + b"x"
        asset = header + body + other
        vertices = textured_surface_sources(stream)[0]
        target = [(x + 1, y, z) for x, y, z in vertices]
        with patch.object(geometry, "object_name", return_value="hihead"), \
             patch.object(geometry, "scene_streams", return_value=[("face", 6, len(stream))]):
            modified, report = geometry.replace_asset_positions(asset, "hihead", target)
            self.assertTrue(report["changed"])
            self.assertEqual(modified[-len(other):], other)
            _, size, system, _, _, scratch, x1, x2 = struct.unpack_from("<4s7I", modified)
            self.assertEqual((system, x1, x2), (len(original_scene), 0x1234, 0x5678))
            self.assertGreaterEqual(scratch, len(body))
            decoded = decode(modified[32:32 + size], system)[0]
            self.assertEqual(decoded[:6], b"prefix")
            self.assertEqual(decoded[-6:], b"suffix")
            self.assertEqual(textured_surface_sources(decoded[6:-6])[0], target)
            self.assertEqual(geometry.replace_asset_positions(asset, "hihead", vertices)[0], asset)
            with self.assertRaisesRegex(ValueError, "exactly one"):
                geometry.replace_asset_positions(asset, "lohead", vertices)


if __name__ == "__main__":
    unittest.main()
