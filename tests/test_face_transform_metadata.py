import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import face_transform_metadata as metadata
from inspect_created_hair_surfaces import textured_surface_sources
from test_inspect_created_hair import command
from test_native_face_geometry import mesh


def blended_batch(*, address=0x12b, reserved=0):
    base = 0x127
    header = [1, 0, 0, 0, 0x8003, 0x293, base + 4, 0,
              0x55, address, 3, 1, 0x5c, 0x4000, 0x4000, reserved]
    return (struct.pack("<II", 0x60000000, 0)
            + command(0x6d, 4, 0x4127, struct.pack("<16H", *header))
            + command(0x6a, 3, 0x412c, bytes(9))
            + command(0x65, 3, 0x412b, bytes(12))
            + command(0x6d, 3, 0x412d, b"".join(
                struct.pack("<4H", i, i + 1, i + 2, 0x294 + 3 * i) for i in range(3)))
            + command(0x14))


class FaceTransformMetadataTests(unittest.TestCase):
    def test_blend_group_maps_to_all_fresh_positions(self):
        stream = blended_batch()
        bindings = metadata.slot_bindings(stream)
        expected = metadata.Binding(0x55, (metadata.Blend(0x5c, 0x4000, 0x4000),))
        self.assertEqual(bindings, [expected] * 3)

    def test_reused_output_slots_retain_original_binding(self):
        stream = mesh()
        _, _, _, sources = textured_surface_sources(stream)
        bindings = metadata.slot_bindings(stream)
        self.assertLess(len(set(sources)), len(sources))
        by_source = metadata.source_bindings(stream)
        self.assertEqual(bindings, [by_source[source] for source in sources])

    def test_rejects_bad_blend_and_incomplete_group(self):
        with self.assertRaisesRegex(ValueError, "blend"):
            metadata.source_bindings(blended_batch(reserved=1))
        with self.assertRaisesRegex(ValueError, "cover"):
            metadata.source_bindings(blended_batch(address=0x12e))


if __name__ == "__main__":
    unittest.main()
