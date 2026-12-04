import itertools
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lettering_colours import blend_weights, default_settings, parse_hex, recolour, validate_controls
from test_inventory_lettering_iso import resource
from txtr_match import SWZ


def coloured_atlas(width=1024):
    body = bytearray(resource("numbers", width=width)[32:])
    logical = np.zeros((256, 4), dtype=np.uint8)
    logical[:8] = [(235, 235, 235, 0), (20, 33, 78, 128), (247, 219, 0, 128),
                   (255, 255, 255, 128), (77, 80, 59, 128), (251, 237, 127, 64),
                   (252, 245, 192, 32), (1, 1, 1, 128)]
    logical[200] = (134, 126, 39, 128)
    physical = np.zeros_like(logical)
    physical[SWZ] = logical
    body[-1024:] = physical.tobytes()
    pixels = bytes([1]) * 500 + bytes([2]) * 100 + bytes([3]) * 20 + bytes([4]) * 40 + bytes([5]) * 20
    body[0x70:0x70 + len(pixels)] = pixels
    body[0x70 + width * 64] = 200
    return bytes(body)


class ColourTests(unittest.TestCase):
    def test_defaults_and_unchanged_outlined_controls_are_byte_exact(self):
        body = coloured_atlas()
        controls = default_settings(body, 1024, 64)
        self.assertEqual(controls, {"mode": "palette", "fill": "#14214E",
                                   "outline1": "#F7DB00", "outline2": "#FFFFFF"})
        controls["mode"] = "outlined"
        self.assertEqual(recolour(body, 1024, 64, controls)[0], body[-1024:])

    def test_monochrome_recolours_every_visible_entry_including_lower_mips(self):
        for width in (512, 1024):
            body = coloured_atlas(width)
            controls = {**default_settings(body, width, 64), "mode": "monochrome", "fill": "#123456"}
            palette, diagnostics = recolour(body, width, 64, controls)
            original = np.frombuffer(body[-1024:], dtype=np.uint8).reshape(256, 4)[SWZ]
            result = np.frombuffer(palette, dtype=np.uint8).reshape(256, 4)[SWZ]
            self.assertTrue(np.all(result[original[:, 3] != 0, :3] == (18, 52, 86)))
            np.testing.assert_array_equal(result[original[:, 3] == 0], original[original[:, 3] == 0])
            np.testing.assert_array_equal(result[:, 3], original[:, 3])
            self.assertEqual(result[200, :3].tolist(), [18, 52, 86])
            self.assertEqual(diagnostics["clipped_entries"], 0)

    def test_generic_blends_and_source_alpha_are_preserved(self):
        body = coloured_atlas()
        controls = {"mode": "outlined", "fill": "#0C8C50", "outline1": "#FFFFFF", "outline2": "#000000"}
        palette, _ = recolour(body, 1024, 64, controls)
        result = np.frombuffer(palette, dtype=np.uint8).reshape(256, 4)[SWZ]
        np.testing.assert_allclose(result[4, :3], .75 * np.array([12, 140, 80]) + .25 * 255, atol=2)
        self.assertEqual(palette[3::4], body[-1021::4])

    def test_equal_base_colours_collapse_to_exact_monochrome(self):
        body = coloured_atlas()
        controls = dict(mode="outlined", fill="#ABCDEF", outline1="#ABCDEF", outline2="#ABCDEF")
        actual = recolour(body, 1024, 64, controls)[0]
        controls["mode"] = "monochrome"
        self.assertEqual(actual, recolour(body, 1024, 64, controls)[0])

    def test_recolour_accepts_every_combination_of_transparent_layers(self):
        body = coloured_atlas()
        original = np.frombuffer(body[-1024:], dtype=np.uint8).reshape(256, 4)[SWZ]
        fields = ("fill", "outline1", "outline2")
        colours = ("#EEEEEE", "#8C3214", "#0AE61E")
        for enabled in itertools.product((False, True), repeat=3):
            settings = {"mode": "recolour", **{
                field: colour if keep else "alpha" for field, colour, keep in zip(fields, colours, enabled)}}
            with self.subTest(enabled=enabled):
                validate_controls({"schema": 1, "numbers": settings, "names": settings})
                palette, diagnostics = recolour(body, 1024, 64, settings)
                result = np.frombuffer(palette, dtype=np.uint8).reshape(256, 4)[SWZ]
                for index, keep, colour in zip((1, 2, 3), enabled, colours):
                    self.assertEqual(result[index, 3], 128 if keep else 0)
                    if keep:
                        np.testing.assert_array_equal(result[index, :3], parse_hex(colour))
                np.testing.assert_array_equal(result[original[:, 3] == 0], original[original[:, 3] == 0])
                self.assertTrue(np.all(result[:, 3] <= original[:, 3]))
                self.assertEqual(diagnostics["alpha_entries_changed"],
                                 np.count_nonzero(result[:, 3] != original[:, 3]))

    def test_transparent_blends_reduce_alpha_without_darkening_retained_colours(self):
        body = coloured_atlas()
        settings = dict(mode="recolour", fill="#EEEEEE", outline1="alpha", outline2="alpha")
        palette, _ = recolour(body, 1024, 64, settings)
        result = np.frombuffer(palette, dtype=np.uint8).reshape(256, 4)[SWZ]
        self.assertAlmostEqual(int(result[4, 3]), 96, delta=1)
        np.testing.assert_array_equal(result[result[:, 3] != 0, :3],
                                      np.tile([238, 238, 238], (np.count_nonzero(result[:, 3]), 1)))
        self.assertGreater(result[200, 3], 0)  # Used only outside the base-level raster.
        self.assertLess(result[200, 3], 128)
        settings.update(fill="alpha", outline1="#8C3214")
        palette, _ = recolour(body, 1024, 64, settings)
        result = np.frombuffer(palette, dtype=np.uint8).reshape(256, 4)[SWZ]
        self.assertAlmostEqual(int(result[5, 3]), 32, delta=1)
        self.assertAlmostEqual(int(result[6, 3]), 8, delta=1)
        np.testing.assert_array_equal(result[5:7, :3], [[140, 50, 20], [140, 50, 20]])

    def test_recolour_without_alpha_matches_existing_outlined_mode(self):
        body = coloured_atlas()
        settings = dict(mode="outlined", fill="#0C8C50", outline1="#FFFFFF", outline2="#000000")
        self.assertEqual(recolour(body, 1024, 64, settings)[0],
                         recolour(body, 1024, 64, {**settings, "mode": "recolour"})[0])

    def test_fill_only_removes_matted_outline_without_thresholding_real_antialiasing(self):
        body = bytearray(coloured_atlas())
        logical = np.zeros((256, 4), dtype=np.uint8)
        logical[:7] = [(236, 236, 236, 0), (20, 33, 78, 128), (203, 98, 133, 128),
                       (253, 251, 252, 2), (197, 0, 57, 128), (208, 228, 226, 128),
                       (108, 16, 68, 128)]
        pixels = b"\1" * 500 + b"\2" * 300 + b"\3" + b"\4" * 40 + b"\5" * 200 + b"\6" * 30
        for index, alpha in enumerate(range(12, 109, 12), 10):
            logical[index, :3] = np.rint(
                np.array([197, 0, 57]) * alpha / 128 + 255 * (1 - alpha / 128)).astype(np.uint8)
            logical[index, 3] = alpha
            pixels += bytes([index]) * 10
        physical = np.zeros_like(logical)
        physical[SWZ] = logical
        body[-1024:] = physical.tobytes()
        body[0x70:0x70 + 1024 * 64] = pixels.ljust(1024 * 64, b"\0")
        palette, diagnostics = recolour(bytes(body), 1024, 64,
                                       dict(mode="recolour", fill="#EEEEEE", outline1="alpha", outline2="alpha"))
        output = np.frombuffer(palette, dtype=np.uint8).reshape(256, 4)[SWZ]
        self.assertIn("alpha_matte_rgb", diagnostics)
        self.assertEqual(output[1].tolist(), [238, 238, 238, 128])
        self.assertLessEqual(output[4, 3], 1)
        self.assertLessEqual(output[5, 3], 1)
        self.assertAlmostEqual(int(output[6, 3]), 64, delta=1)
        self.assertLessEqual(output[10:19, 3].max(), 1)
        np.testing.assert_array_equal(output[0], logical[0])
        logical[10, :3] = [0, 255, 0]
        physical[SWZ] = logical
        body[-1024:] = physical.tobytes()
        _, ambiguous = recolour(bytes(body), 1024, 64,
                                dict(mode="recolour", fill="#EEEEEE", outline1="alpha", outline2="alpha"))
        self.assertNotIn("alpha_matte_rgb", ambiguous)

    def test_collinear_and_identical_reference_colours_remain_finite(self):
        for bases in (np.array([[0., 0., 0.], [255., 255., 255.], [255., 255., 255.]]),
                      np.ones((3, 3)) * 255):
            weights = blend_weights(np.array([[0., 0., 0.], [128., 128., 128.], [255., 255., 255.]]), bases)
            self.assertTrue(np.isfinite(weights).all())
            self.assertTrue((weights >= -1e-10).all())
            np.testing.assert_allclose(weights.sum(axis=1), 1)

    def test_recolouring_uses_pristine_references_not_previous_output(self):
        body = coloured_atlas()
        controls = {**default_settings(body, 1024, 64), "mode": "outlined", "fill": "#0C8C50"}
        recolour(body, 1024, 64, controls)
        controls["fill"] = "#963214"
        expected = recolour(body, 1024, 64, controls)[0]
        fresh = {**default_settings(body, 1024, 64), "mode": "outlined", "fill": "#963214"}
        self.assertEqual(expected, recolour(body, 1024, 64, fresh)[0])

    def test_range_clipping_is_reported(self):
        body = coloured_atlas()
        controls = dict(mode="outlined", fill="#000000", outline1="#000000", outline2="#FFFFFF")
        _, diagnostics = recolour(body, 1024, 64, controls)
        self.assertGreater(diagnostics["clipped_entries"], 0)

    def test_invalid_colour_modes_fields_and_schema_are_rejected(self):
        for value in ("FFFFFFF", "#12", "red", "12345G", 123, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_hex(value)
        settings = default_settings(coloured_atlas(), 1024, 64)
        for config in ({"schema": True, "numbers": settings, "names": settings},
                       {"schema": 1, "numbers": {**settings, "mode": "mono"}, "names": settings},
                       {"schema": 1, "numbers": {**settings, "outline": "#000000"}, "names": settings}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                validate_controls(config)
        for mode in ("palette", "monochrome", "outlined", "recolour"):
            for field in ("fill", "outline1", "outline2"):
                invalid = {**settings, "mode": mode, field: "Alpha" if mode == "recolour" else "alpha"}
                with self.subTest(mode=mode, field=field), self.assertRaises(ValueError):
                    validate_controls({"schema": 1, "numbers": invalid, "names": settings})


if __name__ == "__main__":
    unittest.main()
