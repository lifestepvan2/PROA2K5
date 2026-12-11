import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import team_palettes as palettes


def config():
    settings = {"mode": "outlined", "fill": "#123456", "outline1": "#010203", "outline2": "#ABCDEF"}
    return {"schema": 1, "team": dict.fromkeys(palettes.TEAM_FIELDS, "#123456"),
            "uniforms": {"home": {"names": settings.copy(), "numbers": settings.copy()}},
            "court": {"mode": "original", "primary": "#111111", "secondary": "#222222", "lines": "#FFFFFF"}}


class TeamPaletteTests(unittest.TestCase):
    def test_all_canonical_slots_and_variant_counts(self):
        values = [palettes.load(palettes.DEFAULT_WS, slot) for slot in range(30)]
        self.assertEqual(sum(len(value["uniforms"]) for value in values), 79)
        self.assertFalse((palettes.DEFAULT_WS.parent / "lettering").exists())
        self.assertEqual(len(list(palettes.DEFAULT_WS.rglob("colours.json"))), 30)

    def test_schema_rejects_unknown_missing_and_invalid_values(self):
        mutations = [
            lambda c: c.update(extra=True),
            lambda c: c["team"].pop("colorui1"),
            lambda c: c["team"].update(colorjersey1="#12345678"),
            lambda c: c["team"].update(colorprimary="#12345678"),
            lambda c: c["team"].update(colorsecondary="#12345678"),
            lambda c: c["team"].update(unknown="#123456"),
            lambda c: c["uniforms"]["home"]["names"].update(fill="#GGGGGG"),
            lambda c: c["uniforms"]["home"].update(preview_number_background="alpha"),
            lambda c: c["court"].update(mode="silent"),
            lambda c: c["court"].update(lines=[255, 255, 255]),
            lambda c: c["court"].update(lines="alpha"),
            lambda c: c["court"].update(primary="Alpha"),
            lambda c: c["court"].update(midrange="Alpha"),
            lambda c: c["court"].update(paint="alpha"),
            lambda c: c["uniforms"].update(fake=c["uniforms"]["home"]),
        ]
        for mutate in mutations:
            value = config()
            mutate(value)
            with self.assertRaises(ValueError):
                palettes.validate(value)

    def test_court_overlays_are_optional_and_limited_to_slot_025(self):
        for field in ("midrange", "paint"):
            value = config()
            value["court"][field] = "#204080"
            with tempfile.TemporaryDirectory() as directory:
                for slot in (25, 22):
                    path = Path(directory) / palettes.relative(slot)
                    path.parent.mkdir(parents=True)
                    path.write_text(json.dumps(value))
                self.assertEqual(palettes.load(Path(directory), 25)["court"][field], "#204080")
                with self.assertRaisesRegex(ValueError, f"court.{field} colours are only supported for slot 025"):
                    palettes.load(Path(directory), 22)

    def test_court_midrange_alpha_is_limited_to_slot_024(self):
        value = config()
        value["court"]["midrange"] = "alpha"
        with tempfile.TemporaryDirectory() as directory:
            for slot in (24, 25):
                path = Path(directory) / palettes.relative(slot)
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(value))
            self.assertEqual(palettes.load(Path(directory), 24)["court"]["midrange"], "alpha")
            with self.assertRaisesRegex(ValueError, "court.midrange=alpha is only supported for slot 024"):
                palettes.load(Path(directory), 25)

    def test_court_primary_and_secondary_accept_full_alpha(self):
        value = config()
        value["court"].update(primary="alpha", secondary="alpha")
        self.assertEqual(palettes.validate(value)["court"], value["court"])

    def test_extra_team_colours_are_optional_and_preserved_when_present(self):
        value = config()
        self.assertNotIn("colorprimary", palettes.validate(value)["team"])
        value["team"]["colorprimary"] = "#0f4281"
        value["team"]["colorsecondary"] = "#EEEEEE"
        self.assertEqual(palettes.validate(value)["team"]["colorprimary"], "#0f4281")
        self.assertEqual(palettes.validate(value)["team"]["colorsecondary"], "#EEEEEE")

    def test_preview_background_accepts_rgb_on_all_uniform_variants(self):
        value = config()
        value["uniforms"]["home"]["preview_number_background"] = "#ABCDEF"
        value["uniforms"]["alt"] = copy.deepcopy(value["uniforms"]["home"])
        self.assertEqual(palettes.validate(value)["uniforms"]["alt"]["preview_number_background"], "#ABCDEF")

    def test_migration_preserves_all_uniform_controls_and_binary_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, dest = root / "lettering", root / "team_palettes"
            for slot in range(30):
                path = source / f"{slot:03}" / "home"
                path.mkdir(parents=True)
                controls = {"schema": 1, **config()["uniforms"]["home"]}
                (path / "colours.json").write_text(json.dumps(controls))
                (path / "numbers.palette.png").write_bytes(bytes((slot, 123, 255)))
            teams, slots = root / "teams.csv", root / "slots.csv"
            teams.write_text("sheet,colorjersey1,colorjersey2,colorui1,colorui2\nTest,#010203,#040506,#070809,#0A0B0C\n")
            slots.write_text("sheet,nba_slot\nTest,22\n")
            with patch.object(palettes, "defaults", side_effect=lambda slot, uniforms:
                              {**copy.deepcopy(config()), "uniforms": uniforms}):
                palettes.migrate(source, dest, teams, slots)
            for slot in range(30):
                self.assertEqual(palettes.load(dest, slot)["uniforms"], config()["uniforms"])
                self.assertEqual((dest / f"{slot:03}" / "home" / "numbers.palette.png").read_bytes(),
                                 bytes((slot, 123, 255)))
            self.assertEqual(palettes.team_colours(dest, 22)["colorui1"], "#070809")
            self.assertFalse(source.exists())

    def test_error_has_document_path(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "colours.json"):
                palettes.load(Path(directory), 22)


if __name__ == "__main__":
    unittest.main()
