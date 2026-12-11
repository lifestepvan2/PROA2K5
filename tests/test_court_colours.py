import copy
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import court_colours as courts
from vc_lz import decode


def arena():
    return {"slot": 22, "nba_team": "Raptors", "asset": "s022.iff",
            "materials": [{"index": i, "rgba_offset": 16 + i * 4, "rgba": [79, 63, 122, 128]}
                          for i in range(4)],
            "untextured_floor_material_indices": [2, 3],
            "shared_floor_paint_material_indices": [2, 3],
            "line_masks": [{"descriptor_offset": 0, "palette_logical_entry_offsets": [64, 68],
                            "material_indices": [0]}],
            "filled_circle_masks": [{"descriptor_offset": 1, "palette_logical_entry_offsets": [72],
                                     "material_indices": [1]}],
            "plain_paint_parts": [
                {"material_index": 2, "colour_streams": [{"format": "V4-8", "data_offset": 80, "count": 2}]},
                {"material_index": 3, "colour_streams": [{"format": "V4-5", "data_offset": 88, "count": 2}]}],
            "indexed_apron": []}


CONTROL = {"mode": "recolour", "primary": "#123456", "secondary": "#987654", "lines": "#ABCDEF"}
ISO = Path(r"C:\Tools\isos\ESPN NBA 2K5 (Europe).iso")


def source():
    value = bytearray([33] * 128)
    value[71] = 0
    return bytes(value)


class CourtColourTests(unittest.TestCase):
    def test_raptors_linked_slots_and_exact_neutral_rgba(self):
        before = source()
        after, profile = courts.recolour(before, arena(), CONTROL)
        self.assertEqual(after[24:27], bytes.fromhex("123456"))
        self.assertEqual(after[28:31], bytes.fromhex("987654"))
        self.assertEqual(after[64:67], bytes.fromhex("abcdef"))
        self.assertEqual(after[68:72], before[68:72])  # Transparent palette entry stays untouched.
        self.assertEqual(after[72:75], bytes.fromhex("987654"))
        self.assertEqual(after[80:88], bytes((128, 128, 128, 128)) * 2)
        self.assertEqual(after[88:92], struct.pack("<H", 0xC210) * 2)
        self.assertEqual(profile["linked_regions"], [2, 3])
        self.assertEqual(after[27], 255)
        self.assertEqual(after[31], 255)
        self.assertEqual(after[19], before[19])
        self.assertEqual(after[23], before[23])
        self.assertEqual(after[67:76:4], before[67:76:4])
        allowed = set(range(16, 19)) | set(range(20, 23)) | set(range(24, 32))
        allowed |= set(range(64, 67)) | set(range(72, 75)) | set(range(80, 92))
        self.assertTrue(all(a == b or i in allowed for i, (a, b) in enumerate(zip(before, after))))

    def test_original_mode_is_byte_identical(self):
        self.assertEqual(courts.recolour(source(), arena(), {**CONTROL, "mode": "original"})[0], source())

    def test_hawks_reduced_profile_preserves_masks_and_authored_vertices(self):
        value = arena()
        value["slot"] = 9
        value["untextured_floor_material_indices"] = [2]
        after, profile = courts.recolour(source(), value, CONTROL)
        self.assertEqual(profile["line_mode"], "material_tint")
        self.assertFalse(profile["flatten_zone_vertices"])
        self.assertEqual(after[64:72], source()[64:72])
        self.assertEqual(after[80:92], source()[80:92])
        self.assertEqual(after[16:19], bytes.fromhex("abcdef"))
        self.assertEqual(after[24:27], bytes.fromhex("123456"))
        self.assertEqual(after[28:31], bytes.fromhex("987654"))
        self.assertEqual(after[27], source()[27])
        self.assertEqual(after[31], source()[31])

    def test_pistons_zone_modulation_reaches_full_gs_alpha(self):
        value = arena()
        value["slot"] = 21
        before = bytearray(source())
        before[27] = 191
        after, profile = courts.recolour(bytes(before), value, CONTROL)
        self.assertEqual(128 * before[27] // 255, 95)
        self.assertEqual(after[83] * after[27] // 255, 128)
        self.assertEqual(profile["opaque_zone_materials"], [2, 3])

    def test_hornets_apron_interpolation_keeps_alpha(self):
        value = arena()
        value["indexed_apron"] = [{"palette_offset": 96, "material_index": 0,
                                   "white_border_weights": [0, 0.5, 1, -0.008]}]
        result, _ = courts.recolour(source(), value, CONTROL)
        self.assertEqual(result[96:99], bytes.fromhex("123456"))
        self.assertEqual(result[104:107], bytes.fromhex("abcdef"))
        self.assertEqual(result[99:112:4], source()[99:112:4])
        value["indexed_apron"][0]["white_border_weights"] = [1.1]
        with self.assertRaisesRegex(ValueError, "tolerance"):
            courts.recolour(source(), value, CONTROL)

    def test_conflicting_materials_and_unknown_formats_refused(self):
        value = arena()
        value["line_masks"][0]["material_indices"] = [2]
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            courts.recolour(source(), value, CONTROL)
        value = arena()
        value["plain_paint_parts"][0]["colour_streams"][0]["format"] = "guess"
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            courts.recolour(source(), value, CONTROL)

    def test_slot_018_wood_apron_and_clear_zone_are_independent(self):
        value = arena()
        value.update(slot=18, asset="s018.iff", untextured_floor_material_indices=[0, 1],
                     shared_floor_paint_material_indices=[], filled_circle_masks=[])
        value["materials"] = [{"index": i, "rgba_offset": 0x200 + i * 4, "rgba": [128, 128, 128, 255]}
                              for i in range(18)]
        value["materials"][0]["rgba"] = [20, 40, 100, 255]
        value["plain_paint_parts"] = [{"material_index": 17,
                                       "colour_streams": [{"format": "V4-8", "data_offset": 0x300, "count": 2}]}]
        value["line_masks"] = []
        before = bytearray(0x1100)
        before[0x200:0x248] = bytes([50, 60, 70, 226]) * 18
        before[0x300:0x308] = bytes([7] * 8)
        before = bytes(before)
        value["decoded_sha256"] = courts.digest(before)
        primary, _ = courts.recolour(before, value, {**CONTROL, "primary": "alpha"})
        self.assertEqual(struct.unpack_from("<I", primary, 0x1050)[0], 2)
        self.assertEqual(primary[0x200:0x204], before[0x200:0x204])
        self.assertEqual(primary[0x244:0x248], bytes.fromhex("987654ff"))
        secondary, _ = courts.recolour(before, value, {**CONTROL, "secondary": "alpha"})
        self.assertEqual(struct.unpack_from("<I", secondary, 0x1050)[0], 0)
        self.assertEqual(secondary[0x200:0x204], bytes.fromhex("123456e2"))
        self.assertEqual(secondary[0x244:0x248], before[0x244:0x247] + b"\0")
        self.assertEqual(secondary[0x300:0x308], before[0x300:0x308])
        both, _ = courts.recolour(before, value, {**CONTROL, "primary": "alpha", "secondary": "alpha"})
        changed = {i for i, (a, b) in enumerate(zip(before, both)) if a != b}
        self.assertEqual(changed, {0x1050, 0x247})
        with self.assertRaisesRegex(ValueError, "verified original floor layout"):
            courts.recolour(before + b"x", value, {**CONTROL, "primary": "alpha"})
        unexpected = bytearray(before)
        struct.pack_into("<I", unexpected, 0x1050, 1)
        value["decoded_sha256"] = courts.digest(unexpected)
        with self.assertRaisesRegex(ValueError, "Slot 018: unexpected apron material"):
            courts.recolour(bytes(unexpected), value, {**CONTROL, "primary": "alpha"})

    def test_slot_016_wood_apron_and_clear_zone_are_independent(self):
        value = arena()
        value.update(slot=16, asset="s016.iff", untextured_floor_material_indices=[12, 13],
                     shared_floor_paint_material_indices=[], filled_circle_masks=[], line_masks=[])
        value["materials"] = [{"index": i, "rgba_offset": 0x200 + i * 4, "rgba": [128, 128, 128, 255]}
                              for i in range(15)]
        value["materials"][12]["rgba"] = [20, 40, 100, 255]
        value["plain_paint_parts"] = [{"material_index": 11,
                                       "colour_streams": [{"format": "V4-5", "data_offset": 0x300, "count": 4}]}]
        before = bytearray(0x1A700)
        before[0x200:0x23c] = bytes([50, 60, 70, 226]) * 15
        before[0x300:0x308] = bytes([7] * 8)
        struct.pack_into("<I", before, 0x1050, 0x6C014025)
        struct.pack_into("<I", before, 0x1A6D0, 12)
        struct.pack_into("<I", before, 0x1A6E8, 13)
        before = bytes(before)
        value["decoded_sha256"] = courts.digest(before)
        primary, _ = courts.recolour(before, value, {**CONTROL, "primary": "alpha"})
        self.assertEqual(struct.unpack_from("<I", primary, 0x1A6D0)[0], 14)
        self.assertEqual(struct.unpack_from("<I", primary, 0x1A6E8)[0], 14)
        self.assertEqual(primary[0x230:0x234], before[0x230:0x234])
        self.assertEqual(primary[0x22c:0x230], bytes.fromhex("987654ff"))
        both, _ = courts.recolour(before, value, {**CONTROL, "primary": "alpha", "secondary": "alpha"})
        changed = {i for i, (a, b) in enumerate(zip(before, both)) if a != b}
        self.assertEqual(changed, {0x1A6D0, 0x1A6E8, 0x22f})
        self.assertEqual(both[0x1050:0x1054], before[0x1050:0x1054])
        result, _ = courts.recolour(before, value, {**CONTROL, "secondary": "alpha"})
        self.assertEqual(result[0x22c:0x230], before[0x22c:0x22f] + b"\0")
        self.assertEqual(result[0x230:0x234], bytes.fromhex("123456e2"))
        self.assertEqual(result[0x300:0x308], before[0x300:0x308])
        changed = {i for i, (a, b) in enumerate(zip(before, result)) if a != b}
        self.assertEqual(changed, {0x22f, 0x230, 0x231, 0x232})
        with self.assertRaisesRegex(ValueError, "verified original floor layout"):
            courts.recolour(before + b"x", value, {**CONTROL, "secondary": "alpha"})
        unexpected = bytearray(before)
        struct.pack_into("<I", unexpected, 0x1A6D0, 13)
        value["decoded_sha256"] = courts.digest(unexpected)
        with self.assertRaisesRegex(ValueError, "Slot 016: unexpected apron material"):
            courts.recolour(bytes(unexpected), value, {**CONTROL, "primary": "alpha"})
        unexpected = bytearray(before)
        struct.pack_into("<I", unexpected, 0x1A6E8, 12)
        value["decoded_sha256"] = courts.digest(unexpected)
        with self.assertRaisesRegex(ValueError, "Slot 016: unexpected apron material"):
            courts.recolour(bytes(unexpected), value, {**CONTROL, "primary": "alpha"})
        value["decoded_sha256"] = courts.digest(before)
        value["shared_floor_paint_material_indices"] = [11]
        with self.assertRaisesRegex(ValueError, "verified original floor layout"):
            courts.recolour(before, value, {**CONTROL, "secondary": "alpha"})

    def test_slot_024_all_outer_parts_use_wood_and_both_zone_materials_clear(self):
        value = arena()
        value.update(slot=24, asset="s024.iff", untextured_floor_material_indices=[0, 1, 2],
                     shared_floor_paint_material_indices=[], filled_circle_masks=[], line_masks=[])
        value["materials"] = [{"index": i, "rgba_offset": 0x200 + i * 4, "rgba": [128, 128, 128, 255]}
                              for i in range(19)]
        value["materials"][0]["rgba"] = [0, 90, 65, 255]
        value["materials"][2]["rgba"] = [255, 242, 31, 255]
        value["plain_paint_parts"] = [
            {"material_index": index,
             "colour_streams": [{"format": "V4-5", "data_offset": offset, "count": 4}]}
            for index, offset in ((17, 0x300), (18, 0x310))]
        before = bytearray(0x1200)
        before[0x200:0x24c] = bytes([50, 60, 70, 191]) * 19
        before[0x300:0x308] = before[0x310:0x318] = bytes([7] * 8)
        bindings = ((0x1110, 0), (0x1128, 1), (0x1140, 2))
        for offset, index in bindings:
            struct.pack_into("<I", before, offset, index)
        before = bytes(before)
        value["decoded_sha256"] = courts.digest(before)
        primary, _ = courts.recolour(before, value, {**CONTROL, "primary": "alpha"})
        for offset, _ in bindings:
            self.assertEqual(struct.unpack_from("<I", primary, offset)[0], 3)
        for offset in (0x244, 0x248):
            self.assertEqual(primary[offset:offset + 4], bytes.fromhex("987654ff"))
        for offset in (0x300, 0x310):
            self.assertEqual(primary[offset:offset + 8], struct.pack("<H", 0xC210) * 4)
        secondary, _ = courts.recolour(before, value, {**CONTROL, "secondary": "alpha"})
        for offset, index in bindings:
            self.assertEqual(struct.unpack_from("<I", secondary, offset)[0], index)
        for offset in (0x244, 0x248):
            self.assertEqual(secondary[offset:offset + 4], before[offset:offset + 3] + b"\0")
        for offset in (0x300, 0x310):
            self.assertEqual(secondary[offset:offset + 8], before[offset:offset + 8])
        self.assertEqual(secondary[0x204:0x208], before[0x204:0x208])
        both, _ = courts.recolour(before, value, {**CONTROL, "primary": "alpha", "secondary": "alpha"})
        self.assertEqual({i for i, (a, b) in enumerate(zip(before, both)) if a != b},
                         {0x1110, 0x1128, 0x1140, 0x247, 0x24b})
        with self.assertRaisesRegex(ValueError, "verified original floor layout"):
            courts.recolour(before + b"x", value, {**CONTROL, "secondary": "alpha"})
        for offset, _ in bindings:
            unexpected = bytearray(before)
            struct.pack_into("<I", unexpected, offset, 4)
            value["decoded_sha256"] = courts.digest(unexpected)
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "Slot 024: unexpected apron material"):
                courts.recolour(bytes(unexpected), value, {**CONTROL, "primary": "alpha"})

    def test_slot_029_full_hardwood_and_independent_colour_controls(self):
        value = arena()
        value.update(slot=29, asset="s002.iff", untextured_floor_material_indices=[0, 1],
                     shared_floor_paint_material_indices=[], filled_circle_masks=[], line_masks=[])
        value["materials"] = [{"index": i, "rgba_offset": 0x200 + i * 4, "rgba": [128, 128, 128, 255]}
                              for i in range(17)]
        value["materials"][0]["rgba"] = [69, 81, 122, 255]
        value["plain_paint_parts"] = [{"material_index": 16,
                                       "colour_streams": [{"format": "V4-5", "data_offset": 0x300, "count": 4}]}]
        before = bytearray(0x1000)
        before[0x200:0x244] = bytes([50, 60, 70, 221]) * 17
        before[0x300:0x308] = bytes([7] * 8)
        bindings = ((0xFD0, 0), (0xFE8, 1))
        for offset, index in bindings:
            struct.pack_into("<I", before, offset, index)
        before = bytes(before)
        value["decoded_sha256"] = courts.digest(before)
        for primary_alpha in (False, True):
            for secondary_alpha in (False, True):
                controls = {**CONTROL, "primary": "alpha" if primary_alpha else CONTROL["primary"],
                            "secondary": "alpha" if secondary_alpha else CONTROL["secondary"]}
                result, _ = courts.recolour(before, value, controls)
                for offset, index in bindings:
                    self.assertEqual(struct.unpack_from("<I", result, offset)[0], 2 if primary_alpha else index)
                expected_key = (before[0x240:0x243] + b"\0" if secondary_alpha
                                else bytes.fromhex("987654ff"))
                self.assertEqual(result[0x240:0x244], expected_key)
                self.assertEqual(result[0x300:0x308], before[0x300:0x308] if secondary_alpha
                                 else struct.pack("<H", 0xC210) * 4)
        with self.assertRaisesRegex(ValueError, "verified original floor layout"):
            courts.recolour(before + b"x", value, {**CONTROL, "secondary": "alpha"})
        for offset, _ in bindings:
            unexpected = bytearray(before)
            struct.pack_into("<I", unexpected, offset, 3)
            value["decoded_sha256"] = courts.digest(unexpected)
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "Slot 029: unexpected apron material"):
                courts.recolour(bytes(unexpected), value, {**CONTROL, "primary": "alpha"})

    @unittest.skipUnless(ISO.is_file(), "pristine ISO not available")
    def test_slot_029_full_hardwood_preserves_other_original_scene_data(self):
        value = courts.source_catalogue()["arenas"][29]
        with ISO.open("rb") as stream:
            stream.seek(value["asset_offset"] + value["chunk_offset"] + 32)
            before = decode(stream.read(value["stored"]), value["system"] + value["video"])[0]
        controls = {"mode": "recolour", "primary": "alpha", "secondary": "alpha", "lines": "#FFFFFF"}
        after, _ = courts.recolour(before, value, controls)
        without_alpha, _ = courts.recolour(before, value, {**controls, "primary": "#45517A",
                                                           "secondary": "#071A32"})
        for offset in (0xFD0, 0xFE8):
            self.assertEqual(struct.unpack_from("<I", after, offset)[0], 2)
        key = value["materials"][16]["rgba_offset"]
        self.assertEqual(after[key:key + 4], before[key:key + 3] + b"\0")
        allowed = {0xFD0, 0xFE8} | set(range(key, key + 4))
        for part in value["plain_paint_parts"]:
            for stream in part["colour_streams"]:
                allowed.update(range(stream["data_offset"], stream["data_offset"] + 2 * stream["count"]))
        self.assertTrue(all(a == b or i in allowed for i, (a, b) in enumerate(zip(after, without_alpha))))

    def test_slot_016_black_line_vertices_use_selected_colour_without_changing_alpha(self):
        value = arena()
        value.update(slot=16, asset="s016.iff")
        before = bytearray(0x1A100)
        before[:128] = source()
        spans = [0x162C8 + 0x9C * i for i in range(64)] + [0x1A000, 0x1A09C]
        for offset in spans:
            before[offset:offset + 8] = struct.pack("<H", 0x8000) * 4
        before = bytes(before)
        value["decoded_sha256"] = courts.digest(before)
        after, _ = courts.recolour(before, value, CONTROL)
        for offset in spans:
            for word, in struct.iter_unpack("<H", after[offset:offset + 8]):
                rgb = tuple(((word >> shift) & 31) * 8 for shift in (0, 5, 10))
                self.assertEqual(tuple(a * b // 128 for a, b in zip(after[64:67], rgb)),
                                 tuple(bytes.fromhex("abcdef")))
                self.assertEqual(word & 0x8000, 0x8000)
        without_lines = copy.deepcopy(value)
        without_lines["line_masks"] = []
        otherwise, _ = courts.recolour(before, without_lines, CONTROL)
        allowed = {i for offset in spans for i in range(offset, offset + 8)}
        allowed |= set(range(16, 19)) | set(range(64, 67))
        self.assertTrue(all(a == b or i in allowed for i, (a, b) in enumerate(zip(after, otherwise))))
        self.assertEqual(courts.recolour(before, value, {**CONTROL, "mode": "original"})[0], before)
        with self.assertRaisesRegex(ValueError, "verified original floor layout"):
            courts.recolour(before + b"x", value, CONTROL)
        unexpected = bytearray(before)
        unexpected[spans[-1]] = 1
        value["decoded_sha256"] = courts.digest(unexpected)
        with self.assertRaisesRegex(ValueError, "unexpected court vertex colours"):
            courts.recolour(bytes(unexpected), value, CONTROL)

    def test_slot_013_hashes_follow_lines_and_half_circles_match_adjacent_texture_tint(self):
        value = arena()
        value.update(slot=13, asset="s013.iff")
        before = bytearray(0x1C940)
        before[:128] = source()
        hashes = [0x16DC8 + i * 0x9C for i in range(16)]
        halves = [0x1C7E4, 0x1C91C]
        for offset in hashes + halves:
            before[offset:offset + 8] = struct.pack("<H", 0x8000) * 4
        for offset in halves:
            before[offset - 0x9C:offset - 0x9C + 8] = struct.pack("<H", 0xC1AE) * 4
        before = bytes(before)
        value["decoded_sha256"] = courts.digest(before)
        after, _ = courts.recolour(before, value, CONTROL)
        for offset in hashes:
            for word, in struct.iter_unpack("<H", after[offset:offset + 8]):
                rgb = tuple(((word >> shift) & 31) * 8 for shift in (0, 5, 10))
                self.assertEqual(tuple(a * b // 128 for a, b in zip(after[64:67], rgb)),
                                 tuple(bytes.fromhex("abcdef")))
                self.assertEqual(word & 0x8000, 0x8000)
        for offset in halves:
            self.assertEqual(after[offset:offset + 8], before[offset - 0x9C:offset - 0x9C + 8])
            self.assertEqual(after[offset - 0x9C:offset - 0x9C + 8],
                             before[offset - 0x9C:offset - 0x9C + 8])
        allowed = {i for offset in hashes + halves for i in range(offset, offset + 8)}
        allowed |= set(range(16, 32)) | set(range(64, 67)) | set(range(72, 75)) | set(range(80, 92))
        self.assertTrue(all(a == b or i in allowed for i, (a, b) in enumerate(zip(before, after))))
        self.assertEqual(courts.recolour(before, value, {**CONTROL, "mode": "original"})[0], before)

    def test_alpha_is_refused_for_unverified_arenas_and_mismatched_assets(self):
        for field in ("primary", "secondary"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "court alpha is not supported"):
                courts.recolour(source(), arena(), {**CONTROL, field: "alpha"})
        value = arena()
        value.update(slot=16, asset="s018.iff")
        with self.assertRaisesRegex(ValueError, "court alpha is not supported"):
            courts.recolour(source(), value, {**CONTROL, "primary": "alpha"})

    def test_source_fingerprints_and_fixed_span_refusal(self):
        value = arena()
        original = source()
        compressed = struct.pack("<II", len(original), 0) + b"\x0c" + b"".join(
            b"\0" + original[i:i + 8] for i in range(0, len(original), 8))
        value.update(asset_offset=0, chunk_offset=0, stored=len(compressed), system=64, video=64,
                     scratch=256, stored_sha256=courts.digest(compressed), decoded_sha256=courts.digest(original))
        header = struct.pack("<4s7I", b"SCNE", len(compressed), 64, 64, 0xFEEDBEEF, 256, 0, 0)
        with patch.object(courts, "source_catalogue", return_value={"arenas": [value]}), \
                patch("team_palettes.load", return_value={"court": CONTROL}):
            patches, reports = courts.prepare(io.BytesIO(header + compressed), Path("unused"))
            self.assertEqual(len(patches), 1)
            self.assertEqual(patches[0][0], 32)
            self.assertEqual(len(patches[0][1]), len(patches[0][2]))
            self.assertEqual(decode(patches[0][2], 128)[0], courts.recolour(original, value, CONTROL)[0])
            self.assertEqual(reports[0]["nba_slot"], 22)
            with patch.object(courts, "rebuild_tail", side_effect=ValueError("fixed span")):
                with self.assertRaisesRegex(ValueError, "Slot 022.*no ISO was published"):
                    courts.prepare(io.BytesIO(header + compressed), Path("unused"))
            damaged = bytearray(compressed)
            damaged[-1] ^= 1
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                courts.prepare(io.BytesIO(header + damaged), Path("unused"))
        midrange = {**CONTROL, "mode": "original", "midrange": "#204080"}
        with patch.object(courts, "source_catalogue", return_value={"arenas": [value]}), \
                patch("team_palettes.load", return_value={"court": midrange}):
            [edit] = courts.decoded_edits(io.BytesIO(header + compressed), Path("unused"))
            self.assertEqual(edit[3], original)
            self.assertEqual(edit[5]["scene_growth"], {"overlays": {"midrange": "#204080"}, "system": 64})
            with self.assertRaisesRegex(ValueError, "court.midrange.*repacking"):
                courts.prepare(io.BytesIO(header + compressed), Path("unused"))
        hidden = {**CONTROL, "mode": "original", "midrange": "alpha"}
        with patch.object(courts, "source_catalogue", return_value={"arenas": [value]}), \
                patch("team_palettes.load", return_value={"court": hidden}), \
                patch.object(courts, "recolour", return_value=(original[:-1] + b"\1", {})) as recolour:
            [edit] = courts.decoded_edits(io.BytesIO(header + compressed), Path("unused"))
            recolour.assert_called_once()
            self.assertNotIn("scene_growth", edit[5])

    @unittest.skipUnless(ISO.is_file(), "pristine ISO not available")
    def test_slot_025_paint_hides_only_the_stock_key_material(self):
        arena = courts.source_catalogue()["arenas"][25]
        with ISO.open("rb") as stream:
            stream.seek(arena["asset_offset"] + arena["chunk_offset"] + 32)
            source = decode(stream.read(arena["stored"]), arena["system"] + arena["video"])[0]
        key = arena["materials"][15]["rgba_offset"]
        for mode in ("original", "recolour"):
            controls = {"mode": mode, "primary": "#626065", "secondary": "#102030",
                        "lines": "#FFFFFF", "paint": "#204080"}
            target, roles = courts.recolour(source, arena, controls)
            self.assertEqual(target[key:key + 4], source[key:key + 3] + b"\0")
            self.assertNotIn(15, roles["secondary_materials"])
            plain = courts.recolour(source, arena, {k: v for k, v in controls.items() if k != "paint"})[0]
            changed = {i for i, (a, b) in enumerate(zip(plain, target)) if a != b}
            # Only the key material RGBA and the skipped key vertex flattening differ from the non-paint result.
            stream_start = arena["plain_paint_parts"][0]["stream_offset"]
            self.assertTrue(all(key <= i < key + 4 or stream_start <= i < stream_start + 660 for i in changed))
        with self.assertRaisesRegex(ValueError, "court.paint requires"):
            courts.recolour(source, courts.source_catalogue()["arenas"][24],
                            {"mode": "original", "primary": "#000000", "secondary": "#000000",
                             "lines": "#FFFFFF", "paint": "#204080"})

    @unittest.skipUnless(ISO.is_file(), "pristine ISO not available")
    def test_slot_024_midrange_alpha_blends_and_clears_only_the_midrange_material(self):
        catalogue = courts.source_catalogue()["arenas"]
        arena = catalogue[24]
        with ISO.open("rb") as stream:
            stream.seek(arena["asset_offset"] + arena["chunk_offset"] + 32)
            source = decode(stream.read(arena["stored"]), arena["system"] + arena["video"])[0]
        rgba = arena["materials"][16]["rgba_offset"]
        blend = rgba + courts.BLEND_FROM_RGBA
        for controls in ({"mode": "original", "primary": "#000000", "secondary": "#000000", "lines": "#FFFFFF"},
                         {"mode": "recolour", "primary": "alpha", "secondary": "alpha", "lines": "#FFFFFF"}):
            plain = courts.recolour(source, arena, controls)[0]
            target, roles = courts.recolour(source, arena, {**controls, "midrange": "alpha"})
            self.assertEqual(roles["hidden_midrange_materials"], [16])
            self.assertEqual(struct.unpack_from("<I", target, blend)[0], 0x44)
            self.assertEqual(target[rgba:rgba + 4], b"\xff\xff\xff\0")
            changed = {i for i, (a, b) in enumerate(zip(plain, target)) if a != b}
            self.assertEqual(changed, {blend, blend + 1, rgba + 3})
        with self.assertRaisesRegex(ValueError, "court.midrange=alpha requires"):
            courts.recolour(source, catalogue[25], {**controls, "midrange": "alpha"})
        with self.assertRaisesRegex(ValueError, "court.midrange=alpha requires"):
            courts.recolour(source[:-1] + b"x", arena, {**controls, "midrange": "alpha"})


if __name__ == "__main__":
    unittest.main()
