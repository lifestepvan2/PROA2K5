import sys
import struct
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import native_texture as native
from gs_texture import decode_upload
from test_gs_texture import fixture
from test_texture_catalogue import texture
from texture_catalogue import texture_images
import texture_iso_workspace as workspace
import numpy as np
import gs_texture as gs


def shared_fixture():
    system, width, height = 160, 8, 4
    size = width * height
    video = size + 2048
    data = bytearray(system + video)
    for index, descriptor in enumerate((48, 104)):
        struct.pack_into("<3Q", data, descriptor, 19 << 20 | 3 << 26 | 2 << 30, 1 << 63, 0)
        struct.pack_into("<I", data, descriptor + 40, size + index * 1024 if index else 0)
        struct.pack_into("<HH", data, descriptor + 44, width, height)
        palette = np.zeros((256, 4), dtype=np.uint8)
        palette[:, index] = np.arange(256)
        palette[:, 3] = 128
        data[system + size + index * 1024:system + size + (index + 1) * 1024] = palette.tobytes()
    data[system:system + size] = bytes(range(size))
    return bytes(data), system, video, [48, 104]


class NativeTextureTests(unittest.TestCase):
    def test_priority_improves_region_encoding_without_changing_alpha_or_budget(self):
        data, system, video = texture(19, 32, 32, 2)
        y, x = np.indices((32, 32))
        pixels = np.stack((x * 8, y * 8, (x + y) * 4, np.where(x < 16, 0, 200)), axis=2).astype(np.uint8)
        mask = np.zeros((32, 32), dtype=np.uint8)
        mask[8:24, 8:24] = 255
        options = {"palette_colors": 16, "preserve_transparent_rgb": True, "refine_palette": True}
        _, _, baseline = native.encode(data, system, video, 48, [48], Image.fromarray(pixels), **options)
        encoded, report, priority = native.encode(
            data, system, video, 48, [48], Image.fromarray(pixels), priority_mask=Image.fromarray(mask), **options)
        selected = mask > 0
        before = np.asarray(baseline)[..., :3].astype(float) - pixels[..., :3]
        after = np.asarray(priority)[..., :3].astype(float) - pixels[..., :3]
        self.assertLess(np.mean(after[selected] ** 2), np.mean(before[selected] ** 2) * .8)
        np.testing.assert_array_equal(np.asarray(priority)[..., 3], np.asarray(baseline)[..., 3])
        self.assertEqual(report["palette_colors"], 16)
        self.assertEqual(report["alpha_max_error_ps2"], 0)
        self.assertEqual(encoded[:system], data[:system])
        self.assertEqual(report["priority_maximum_weight"], 8)
        for invalid in (Image.new("L", (16, 16), 255), Image.new("RGB", (32, 32), "white"),
                        Image.new("L", (32, 32), 0)):
            with self.assertRaisesRegex(ValueError, "priority mask"):
                native.encode(data, system, video, 48, [48], Image.fromarray(pixels),
                              priority_mask=invalid, **options)
        vectors = pixels.reshape(-1, 4)
        original = native.quantize_vectors(vectors, 16, exact_alpha=True, refine=True)
        uniform = native.quantize_vectors(vectors, 16, exact_alpha=True, refine=True,
                                          weights=np.ones(len(vectors)))
        for a, b in zip(original, uniform):
            np.testing.assert_array_equal(a, b)
        for invalid in (np.ones(3), np.zeros(len(vectors)), np.full(len(vectors), np.nan)):
            with self.assertRaisesRegex(ValueError, "Palette weights"):
                native.quantize_vectors(vectors, 16, exact_alpha=True, weights=invalid)

    def test_true_color_mips_preserve_system_and_regenerate_native_alpha(self):
        data, system, video = texture(0, 8, 8, 3)
        target, report, preview = native.encode(
            data, system, video, 48, [48], Image.new("RGBA", (16, 16), (21, 33, 99, 128)))
        images = texture_images(target, system, video, 48, [48])[0]
        self.assertEqual(target[:system], data[:system])
        self.assertEqual(report["mips"], 3)
        self.assertTrue(all(im["rgba"] == bytes((21, 33, 99, 64)) * im["width"] * im["height"]
                            for im in images))
        self.assertEqual(preview.getpixel((0, 0)), (21, 33, 99, 127))

    def test_packed_four_bit_encoding_preserves_the_unused_sibling_nibble(self):
        system, video = 112, 8192
        data = bytearray(bytes(system) + b"\xaa" * video)
        struct.pack_into("<3Q", data, 48, (2 << 14) | (20 << 20) | (1 << 37), 0, 0)
        struct.pack_into("<HH", data, 92, 1, 1)
        before = bytes(data)
        target, report, preview = native.encode(
            before, system, video, 48, [48], Image.new("RGBA", (1, 1), (12, 34, 56, 255)))
        pixel = system + int(gs.host_offsets(np.array([0]), video)[0])
        self.assertEqual(target[pixel] & 0xF0, before[pixel] & 0xF0)
        self.assertEqual(target[:system], before[:system])
        self.assertEqual(preview.getpixel((0, 0)), (12, 34, 56, 255))
        self.assertEqual(report["palette_colors"], 16)

    def test_shared_fan_indices_encode_jointly_without_changing_other_variant(self):
        data, system, video, offsets = shared_fixture()
        original = texture_images(data, system, video, 104, offsets)[0][0]
        master = Image.new("RGBA", (8, 4), (30, 70, 120, 255))
        target, reports, previews = native.encode_shared(data, system, video, offsets, {48: master})
        first, layout, _, _ = texture_images(target, system, video, 48, offsets)
        second = texture_images(target, system, video, 104, offsets)[0][0]
        self.assertEqual(layout, "linear-shared-indices")
        self.assertEqual(second["rgba"], original["rgba"])
        self.assertEqual(first[0]["rgba"], bytes((30, 70, 120, 128)) * 32)
        self.assertEqual(target[:system], data[:system])
        self.assertEqual(previews[48].getpixel((0, 0)), (30, 70, 120, 255))
        self.assertTrue(all(row["shared_index_cohort"] == 2 for row in reports))
        with self.assertRaisesRegex(ValueError, "encoded together"):
            native.encode(data, system, video, 48, offsets, master)

    def test_shared_fan_quantization_respects_joint_palette_budget_and_rejects_bad_offsets(self):
        data, system, video, offsets = shared_fixture()
        master = native.display(texture_images(data, system, video, 48, offsets)[0][0])
        _, reports, _ = native.encode_shared(data, system, video, offsets, {48: master}, palette_colors=16)
        self.assertTrue(all(row["palette_colors"] <= 16 for row in reports))
        bad = bytearray(data)
        struct.pack_into("<I", bad, 104 + 40, 100)
        with self.assertRaisesRegex(ValueError, "invalid palette offsets"):
            texture_images(bytes(bad), system, video, 48, offsets)

    def test_gs_master_updates_all_mips_with_one_palette_and_preserves_system(self):
        data, _ = fixture()
        master = Image.new("RGBA", (1024, 512), (24, 90, 180, 255))
        target, report, preview = native.encode(data, 112, 180224, 48, [48], master)
        images = decode_upload(target, 112, 180224, 48)
        self.assertEqual(len(images), 6)
        self.assertTrue(report["changed"])
        self.assertEqual(target[:112], data[:112])
        self.assertTrue(all(set(image["rgba"][::4]) == {24} for image in images))
        self.assertTrue(all(set(image["rgba"][3::4]) == {128} for image in images))
        self.assertEqual(preview.getpixel((0, 0)), (24, 90, 180, 255))
        self.assertEqual(report["rgb_rmse_visible"], 0)

    def test_exported_original_is_a_byte_identical_noop(self):
        data, _ = fixture()
        original = native.display(decode_upload(data, 112, 180224, 48)[0])
        target, report, _ = native.encode(data, 112, 180224, 48, [48], original)
        self.assertEqual(target, data)
        self.assertFalse(report["changed"])

    def test_player_atlas_preserves_zero_alpha_rgb_and_resized_mips(self):
        data, system, video = texture(19, 8, 8, 2)
        master = Image.new("RGBA", (16, 16), (90, 150, 210, 0))
        target, report, preview = native.encode(
            data, system, video, 48, [48], master, preserve_transparent_rgb=True)
        images = texture_images(target, system, video, 48, [48])[0]
        self.assertTrue(all(image["rgba"] == bytes((90, 150, 210, 0)) * image["width"] * image["height"]
                            for image in images))
        self.assertEqual(preview.getpixel((0, 0)), (90, 150, 210, 0))
        self.assertEqual(report["rgb_rmse_all"], 0)

    def test_player_quantization_keeps_distinct_alpha_values(self):
        data, system, video = texture(19, 32, 32, 1)
        pixels = np.zeros((32, 32, 4), dtype=np.uint8)
        y, x = np.indices((32, 32))
        pixels[..., 0] = x * 8
        pixels[..., 1] = y * 8
        pixels[..., 2] = (x + y) * 4
        pixels[..., 3] = np.where(x < 16, 0, 200)
        target, report, _ = native.encode(
            data, system, video, 48, [48], Image.fromarray(pixels), palette_colors=16,
            preserve_transparent_rgb=True)
        decoded = np.frombuffer(texture_images(target, system, video, 48, [48])[0][0]["rgba"],
                                dtype=np.uint8).reshape(32, 32, 4)
        self.assertTrue(np.array_equal(decoded[..., 3], np.where(x < 16, 0, 100)))
        self.assertGreater(decoded[:, :16, :3].mean(), 20)
        self.assertEqual(report["alpha_max_error_ps2"], 0)

    def test_player_palette_budget_rejects_too_many_alpha_values(self):
        data, system, video = texture(19, 8, 8, 1)
        pixels = np.zeros((8, 8, 4), dtype=np.uint8)
        pixels[..., 3] = np.arange(64, dtype=np.uint8).reshape(8, 8) * 4
        with self.assertRaisesRegex(ValueError, "alpha values.*palette entries"):
            native.encode(data, system, video, 48, [48], Image.fromarray(pixels),
                          palette_colors=16, preserve_transparent_rgb=True)

    def test_refined_player_palette_reduces_error_without_changing_alpha(self):
        data, system, video = texture(19, 32, 32, 1)
        y, x = np.indices((32, 32))
        pixels = np.empty((32, 32, 4), dtype=np.uint8)
        pixels[..., 0] = x * 8
        pixels[..., 1] = y * 8
        pixels[..., 2] = (x + y) * 4
        pixels[..., 3] = np.where(x < 16, 0, 200)
        master = Image.fromarray(pixels)
        _, baseline, _ = native.encode(data, system, video, 48, [48], master,
                                        palette_colors=16, preserve_transparent_rgb=True)
        _, refined, _ = native.encode(data, system, video, 48, [48], master,
                                       palette_colors=16, preserve_transparent_rgb=True,
                                       refine_palette=True)
        self.assertLess(refined["rgb_rmse_all"], baseline["rgb_rmse_all"])
        self.assertEqual(refined["alpha_max_error_ps2"], 0)
        with self.assertRaisesRegex(ValueError, "requires preserving"):
            native.encode(data, system, video, 48, [48], master, refine_palette=True)

    def test_linear_seven_mips_encode_and_read_back(self):
        data, system, video = texture(19, 64, 64, 7)
        target, report, _ = native.encode(
            data, system, video, 48, [48], Image.new("RGBA", (64, 64), (60, 140, 50, 128)))
        images, _, _, _ = texture_images(target, system, video, 48, [48])
        self.assertEqual(report["mips"], 7)
        self.assertEqual(target[:system], data[:system])
        self.assertTrue(all(set(image["rgba"][3::4]) == {64} for image in images))

    def test_native_team_ids_are_not_roster_slots(self):
        from inventory_lettering_iso import asset_hash
        self.assertEqual(workspace.current_slot("uh002.iff", f"{asset_hash('uh002.iff'):08x}", "logo", "team_logos"), 29)
        self.assertEqual(workspace.current_slot("uh028.iff", f"{asset_hash('uh028.iff'):08x}", "logo", "team_logos"), 1)
        self.assertEqual(workspace.current_slot("hash:a90f4964", "a90f4964", "logo002", "team_logos"), 29)
        self.assertIsNone(workspace.current_slot("hash:a90f4964", "a90f4964", "logo507", "team_logos"))

    def test_observed_six_mip_linear_layouts_include_four_bit_textures(self):
        for psm in (19, 20):
            data, system, video = texture(psm, 64, 32, 6)
            target, report, _ = native.encode(
                data, system, video, 48, [48], Image.new("RGBA", (64, 32), (80, 120, 40, 255)))
            images, layout, _, _ = texture_images(target, system, video, 48, [48])
            self.assertEqual((len(images), layout), (6, "linear-6-mip"))
            self.assertEqual(images[0]["rgba"][:4], bytes((80, 120, 40, 128)))
            self.assertEqual(report["palette_colors"], 256 if psm == 19 else 16)

    def test_legacy_workspace_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "must not use"):
            workspace.validate_workspace(workspace.ROOT / "texture_workspace" / "test")


if __name__ == "__main__":
    unittest.main()
