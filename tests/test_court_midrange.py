import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import court_midrange as midrange
from inspect_created_hair import vif_commands_at

ISO = Path(r"C:\Tools\isos\ESPN NBA 2K5 (Europe).iso")


def triangles(strip):
    for index in range(len(strip) - 2):
        a, b, c = ((x, z) for x, _, z in strip[index:index + 3])
        yield midrange.winding(a, b, c, index % 2 == 1)


def analytic_area():
    total, steps = 0.0, 200000
    for half in midrange.HALVES:
        lane = half["lane"] if half["sign"] > 0 else tuple(-x for x in reversed(half["lane"]))
        width = 2 * midrange.CORNER_X / steps
        for index in range(steps):
            x = -midrange.CORNER_X + (index + 0.5) * width
            top = midrange.FREE_THROW_Z if lane[0] < x < lane[1] else half["baseline"]
            total += (top - midrange.arc_z(x)) * width
    return total


class CourtMidrangeTests(unittest.TestCase):
    def test_strips_match_native_winding_batches_and_region(self):
        strips = midrange.regions()
        area = 0.0
        for strip in strips:
            self.assertLessEqual(len(strip), midrange.MAX_BATCH)
            for cross in triangles(strip):
                self.assertLessEqual(cross, 1e-6)
                area -= cross / 2
            self.assertTrue(all(abs(y) == 0 for _, y, _ in strip))
        # Chords sit inside the arc by at most MAX_SAGITTA, hidden under the painted line.
        expected = analytic_area()
        self.assertLess(expected - area, 2 * math.pi * midrange.ARC_R * midrange.MAX_SAGITTA)
        self.assertGreaterEqual(expected - area, 0)
        for half in midrange.HALVES:
            points = [(x, z * half["sign"]) for strip in strips for x, _, z in strip if z * half["sign"] > 0]
            self.assertAlmostEqual(max(z for _, z in points), half["baseline"], places=3)
            self.assertAlmostEqual(max(abs(x) for x, _ in points), midrange.CORNER_X, places=3)

    def test_paint_fills_key_and_shares_the_midrange_grid(self):
        paint = midrange.regions("paint")
        area = 0.0
        for strip in paint:
            self.assertLessEqual(len(strip), midrange.MAX_BATCH)
            for cross in triangles(strip):
                self.assertLessEqual(cross, 1e-6)
                area -= cross / 2
        expected = sum((half["baseline"] - midrange.FREE_THROW_Z) * (half["lane"][1] - half["lane"][0])
                       for half in midrange.HALVES)
        self.assertAlmostEqual(area, expected, places=2)
        # Every paint vertex on a lane edge or free-throw line also exists in the midrange mesh.
        shared = {(round(x, 3), round(z, 3)) for strip in midrange.regions() for x, _, z in strip}
        boundary = [(round(x, 3), round(z, 3)) for strip in paint for x, _, z in strip
                    if abs(abs(z) - midrange.FREE_THROW_Z) < 1e-3
                    or any(abs(x - edge * sign) < 1e-3 for half in midrange.HALVES
                           for sign in (half["sign"],) for edge in half["lane"])]
        self.assertTrue(boundary)
        self.assertLessEqual(set(boundary), shared)
        with self.assertRaisesRegex(ValueError, "Unknown court overlay"):
            midrange.regions("apron")

    def test_stream_uses_native_floor_framing(self):
        strips = [[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)]] * 3
        stream = midrange.batch_stream(strips)
        self.assertEqual(stream[8:8 + len(midrange.PREFIX)], midrange.PREFIX)
        self.assertEqual(struct.unpack_from("<I", stream)[0], 0x60000000 | -(-(len(stream) - 16) // 16))
        commands = [(op, count, imm) for op, count, imm, _, _ in vif_commands_at(stream)]
        kicks = [op for op, _, _ in commands if op in (0x14, 0x17)]
        self.assertEqual(kicks, [0x14, 0x17, 0x17])
        self.assertEqual([imm for op, _, imm in commands if op == 0x6C][1:], [0x412C, 0x41E2, 0x412C])
        with self.assertRaisesRegex(ValueError, "batch size"):
            midrange.batch_stream([[(0.0, 0.0, 0.0)] * (midrange.MAX_BATCH + 1)])

    @unittest.skipUnless(ISO.is_file(), "pristine ISO not available")
    def test_grow_appends_material_part_and_preserves_existing_scene(self):
        from court_colours import source_catalogue
        from vc_lz import decode
        arena = source_catalogue()["arenas"][midrange.SLOT]
        with ISO.open("rb") as stream:
            stream.seek(arena["asset_offset"] + arena["chunk_offset"] + 32)
            source = decode(stream.read(arena["stored"]), arena["system"] + arena["video"])[0]
        grown = midrange.grow(source, source, arena["system"], {"midrange": b"\x20\x90\x40"})
        growth = len(grown) - len(source)
        self.assertEqual(growth % 128, 0)
        self.assertEqual(grown[arena["system"] + growth:], source[arena["system"]:])
        root = midrange.ROOT
        materials = midrange.relative(grown, root + 32)
        self.assertEqual(struct.unpack_from("<I", grown, root + 28)[0], midrange.MATERIAL_COUNT + 1)
        for index in range(midrange.MATERIAL_COUNT):
            old, new = midrange.MATERIALS + 0x60 * index, materials + 0x60 * index
            self.assertEqual(grown[new:new + 0x4C], source[old:old + 0x4C])
            self.assertEqual(midrange.relative(grown, new + 0x58), midrange.relative(source, old + 0x58))
        added = materials + 0x60 * midrange.MATERIAL_COUNT
        self.assertEqual(grown[added + 0x48:added + 0x4C], b"\x20\x90\x40\xff")
        table = midrange.relative(grown, midrange.MESH + 0x6C)
        self.assertEqual(struct.unpack_from("<I", grown, midrange.MESH + 0x68)[0], 4)
        for index in range(midrange.PART_COUNT):
            old, new = midrange.PARTS + 24 * index, table + 24 * index
            self.assertEqual(grown[new + 4:new + 24], source[old + 4:old + 24])
            self.assertEqual(midrange.relative(grown, new), midrange.relative(source, old))
        stream_offset = midrange.relative(grown, table + 72)
        size, material = struct.unpack_from("<II", grown, table + 76)
        self.assertEqual(material, midrange.MATERIAL_COUNT)
        self.assertEqual(grown[stream_offset:stream_offset + size], midrange.batch_stream(midrange.regions()))
        with self.assertRaisesRegex(ValueError, "verified original"):
            midrange.grow(source[:-1] + b"\0", source, arena["system"], {"midrange": b"\0\0\0"})
        edited = bytearray(source)
        edited[midrange.MESH + 0x68] += 1
        with self.assertRaisesRegex(ValueError, "structure was edited"):
            midrange.grow(source, bytes(edited), arena["system"], {"midrange": b"\0\0\0"})
        with self.assertRaisesRegex(ValueError, "midrange and/or paint"):
            midrange.grow(source, source, arena["system"], {"apron": b"\0\0\0"})

    @unittest.skipUnless(ISO.is_file(), "pristine ISO not available")
    def test_grow_adds_independent_midrange_and_paint_parts(self):
        from court_colours import source_catalogue
        from vc_lz import decode
        arena = source_catalogue()["arenas"][midrange.SLOT]
        with ISO.open("rb") as stream:
            stream.seek(arena["asset_offset"] + arena["chunk_offset"] + 32)
            source = decode(stream.read(arena["stored"]), arena["system"] + arena["video"])[0]
        grown = midrange.grow(source, source, arena["system"], {"paint": b"\x01\x02\x03", "midrange": b"\x04\x05\x06"})
        self.assertEqual((len(grown) - len(source)) % 128, 0)
        materials = midrange.relative(grown, midrange.ROOT + 32)
        table = midrange.relative(grown, midrange.MESH + 0x6C)
        self.assertEqual(struct.unpack_from("<I", grown, midrange.MESH + 0x68)[0], 5)
        self.assertEqual(midrange.relative(grown, midrange.MESH + 0x5C), table + 5 * 24)
        for slot, (kind, colour) in enumerate((("midrange", b"\x04\x05\x06"), ("paint", b"\x01\x02\x03"))):
            index = midrange.MATERIAL_COUNT + slot
            record = materials + 0x60 * index
            self.assertEqual(grown[record + 0x48:record + 0x4C], colour + b"\xff")
            part = table + 24 * (midrange.PART_COUNT + slot)
            size, material = struct.unpack_from("<II", grown, part + 4)
            self.assertEqual(material, index)
            offset = midrange.relative(grown, part)
            self.assertEqual(grown[offset:offset + size], midrange.batch_stream(midrange.regions(kind)))


if __name__ == "__main__":
    unittest.main()
