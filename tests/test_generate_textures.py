import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import openpyxl
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_textures as fans


def test_mapping(left=78, top=134, width=16, height=28):
    y, x = np.mgrid[:256, :512]
    return np.column_stack(((x.ravel() - left) / width, (y.ravel() - top) / height))


class GenerateFansTests(unittest.TestCase):
    @staticmethod
    def review_directory(first):
        return first.parents[2]

    def alt_directory(self, first):
        root = self.review_directory(first)
        return root / "alt" / first.parent.relative_to(root)

    def fixture(self, root):
        self.enterContext(patch.object(fans, "scorer", return_value=("Test Player", "6", 17.5)))
        self.enterContext(patch.object(fans, "team_info", return_value=("Test Team", "Testers")))
        self.enterContext(patch.object(fans, "number_layouts",
                                      return_value=({"home": 0, "away": 1},
                                                    {0: test_mapping(), 1: test_mapping()})))
        workspace, output = root / "workspace", root / "review"
        team_folder = workspace / "uniforms" / "slot_029_Wizards"
        source = team_folder / "cscrowd002" / "cscrowd002_tshirt_tshirt__256x128__01234567.png"
        source.parent.mkdir(parents=True)
        Image.new("RGBA", fans.SIZE, (197, 8, 201, 123)).save(source)
        other = source.with_name("sweatshirt__76543210.png")
        Image.new("RGBA", fans.SIZE, "yellow").save(other)
        Image.new("RGBA", fans.SIZE, (197, 8, 201, 111)).save(
            source.with_name("varsity__55555555.png"))
        Image.new("RGBA", (128, 128), (197, 8, 201, 129)).save(
            source.with_name("crowdsign__66666666.png"))
        row = {"id": "01234567", "asset": "cscrowd002.iff", "slot": 29,
               "texture": "tshirt", "surface": "crowd", "editable": True,
               "width": 256, "height": 128, "path": "stale/location.png"}
        jersey = source.with_name("cscrowd002_jersey_jersey__256x128__89abcdef.png")
        Image.new("RGBA", fans.SIZE, (197, 8, 201, 91)).save(jersey)
        uniforms = []
        for token, variant, colour, surface in (
            ("11111111", "away", "red", "game"), ("22222222", "home", "green", "game"),
            ("33333333", "away", "yellow", "preview"), ("33333334", "home", "cyan", "preview"),
        ):
            path = source.with_name(f"edited_{variant}_{surface}__{token}.png")
            Image.new("RGBA", (512, 256), colour).save(path)
            asset = ("sel" if surface == "preview" else "") + f"u{variant[0]}002.iff"
            uniforms.append({**row, "id": token, "asset": asset,
                             "texture": "unif", "variant": variant,
                             "surface": surface, "width": 512, "height": 256})
        generics = []
        for index, name in enumerate(("black", "blue", "purple", "red", "white", "yellow")):
            token = f"{0x44444440 + index:08x}"
            path = source.with_name(f"generic_{name}__{token}.png")
            Image.new("RGBA", fans.SIZE, (10 + index, 20 + index, 30 + index, 100 + index)).save(path)
            generics.append({**row, "id": token, "texture": f"generictshirt_{name}"})
        low_crowd = []
        alternate_home = f"hash:{fans.asset_hash('r1h002.iff'):08x}"
        alternate_away = f"hash:{fans.asset_hash('r1a002.iff'):08x}"
        game_sides = {f"{fans.asset_hash('uh002.iff'):08x}": "home",
                      f"{fans.asset_hash('ua002.iff'):08x}": "away",
                      alternate_home[5:]: "away", alternate_away[5:]: "home"}
        all_sides = {**game_sides,
                     f"{fans.asset_hash('seluh002.iff'):08x}": "home",
                     f"{fans.asset_hash('selua002.iff'):08x}": "away",
                     f"{fans.asset_hash('selr1h002.iff'):08x}": "away",
                     f"{fans.asset_hash('selr1a002.iff'):08x}": "home"}
        for index, asset in enumerate(("uh002.iff", "ua002.iff", alternate_home, alternate_away)):
            for texture in ("unif", "short"):
                if any(entry["asset"] == asset and entry["texture"] == texture for entry in uniforms):
                    continue
                token = f"{0x82000000 + index * 16 + (texture == 'short'):08x}"
                Image.new("RGBA", (512, 256), (220, 0, 220, 149)).save(
                    source.with_name(f"edited_{texture}_{index}__{token}.png"))
                uniforms.append({**row, "id": token, "asset": asset, "texture": texture,
                                 "surface": "unresolved", "variant": "unresolved",
                                 "slot": None, "width": 512, "height": 256})
        for index, name in enumerate(("selr1h002.iff", "selr1a002.iff")):
            token = f"{0x83000000 + index:08x}"
            Image.new("RGBA", (512, 256), (220, 0, 220, 151)).save(
                source.with_name(f"preview_alternate_{index}__{token}.png"))
            uniforms.append({**row, "id": token, "asset": f"hash:{fans.asset_hash(name):08x}",
                             "texture": "unif", "surface": "unresolved", "variant": "unresolved",
                             "slot": None, "width": 512, "height": 256})
        for group, variant in enumerate(("home", "away", "alternate")):
            for index, texture in enumerate(("top", "slv", "pnt")):
                token = f"{0x84000000 + group * 16 + index:08x}"
                size = (512, 256) if texture == "top" else (256, 256)
                Image.new("RGBA", size, (220, 0, 220, 153 + group)).save(
                    source.with_name(f"warmup_{texture}_{group}__{token}.png"))
                uniforms.append({**row, "id": token, "asset": f"w{'hax'[group]}002.iff",
                                 "texture": texture, "surface": "game", "variant": variant,
                                 "warmup": True, "width": size[0], "height": size[1]})
        for group in range(2):
            asset = "uh002.iff" if group == 0 else alternate_home
            for index, name in enumerate(fans.LOW_NAMES):
                token = f"{0x70000000 + group * 256 + index:08x}"
                Image.new("RGBA", (128, 128), "magenta").save(
                    source.with_name(f"renamed_low_{group}_{index}__{token}.png"))
                low_crowd.append({**row, "id": token, "texture": name,
                                  "asset": asset, "slot": 29 if group == 0 else None,
                                  "surface": "game" if group == 0 else "unresolved",
                                  "width": 128, "height": 128})
            for index, texture in enumerate(("cheerteam", "bboy")):
                token = f"{0x78000000 + group * 256 + index:08x}"
                Image.new("RGBA", (64, 64), (25, 60, 120, 129)).save(
                    source.with_name(f"small_{texture}_{group}__{token}.png"))
                low_crowd.append({**row, "id": token, "texture": texture,
                                  "asset": asset, "slot": 29 if group == 0 else None,
                                  "width": 64, "height": 64})
        clothing = []
        for token, asset, texture, surface, size in (
            ("80000000", "cstrainer002.iff", "trainer_shirt", "trainer", 128),
            ("80000001", "csch002.iff", "danceteam", "cheer", 64),
        ):
            Image.new("RGBA", (size, size), (25, 60, 120, 139)).save(
                source.with_name(f"{texture}__{token}.png"))
            clothing.append({**row, "id": token, "asset": asset, "texture": texture,
                             "surface": surface, "width": size, "height": size})
        for group, asset in enumerate(("uh002.iff", "ua002.iff", alternate_home, alternate_away)):
            for index in range(2):
                token = f"{0x81000000 + group * 256 + index:08x}"
                Image.new("RGBA", (64, 64), (210, 0, 0, 101 + group)).save(
                    source.with_name(f"band{index}__{token}.png"))
                clothing.append({**row, "id": token, "asset": asset, "texture": f"band{index}",
                                 "width": 64, "height": 64, "slot": 29 if group < 2 else None})
        sources = [row, {**row, "id": "76543210", "texture": "sweatshirt"},
                   {**row, "id": "89abcdef", "texture": "jersey"},
                   {**row, "id": "55555555", "texture": "varsity"},
                   {**row, "id": "66666666", "texture": "crowdsign",
                    "width": 128, "height": 128}, *uniforms, *generics, *low_crowd, *clothing]
        for entry in sources:
            asset = entry["asset"]
            entry["asset_hash"] = asset[5:] if asset.startswith("hash:") else f"{fans.asset_hash(asset):08x}"
            path = next(source.parent.glob(f"*__{entry['id']}.png"))
            folder = team_folder / fans.native.safe(asset.removesuffix(".iff"))
            folder.mkdir(parents=True, exist_ok=True)
            if path.parent != folder:
                path.rename(folder / path.name)
        self.enterContext(patch.object(fans, "uniform_sides",
                                      side_effect=lambda slot, **kw: all_sides if kw.get("previews")
                                      else game_sides))
        (workspace / fans.uniforms.MANIFEST).write_text(json.dumps({
            "schema": 1, "source_sha256": fans.native.SOURCE_SHA256,
            "sources": sources,
        }), encoding="utf-8")
        controls = {"mode": "monochrome", "fill": "#FFFFFF",
                    "outline1": "#000000", "outline2": "#000000"}
        palette = workspace / "team_palettes" / "029" / "colours.json"
        palette.parent.mkdir(parents=True)
        palette.write_text(json.dumps({
            "schema": 1, "team": {**dict.fromkeys(fans.team_palettes.TEAM_FIELDS, "#123456"),
                                "colorprimary": "#0f4281", "colorsecondary": "#EEEEEE",
                                "colorjersey1": "#c02814", "colorjersey2": "#1450c0"},
            "uniforms": {v: {"names": controls, "numbers": {**controls, "fill": fill}}
                         for v, fill in (("home", "#F000F0"), ("away", "#00F0F0"))},
            "court": {"mode": "original", "primary": "#123456",
                      "secondary": "#123456", "lines": "#123456"},
        }), encoding="utf-8")
        template = root / "template.png"
        Image.new("RGBA", fans.SIZE, (86, 86, 86, 255)).save(template)
        logos = root / "logos"
        logos.mkdir()
        Image.new("RGBA", (20, 40), "red").save(logos / "46.png")
        return workspace, output, source, palette, template, logos

    def test_render_preserves_shoes_swatches_alpha_and_logo_placement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, _, source, _, template, logos = self.fixture(root)
            with Image.open(source) as image, Image.open(template) as fabric:
                before = np.asarray(image).copy()
                rendered = fans.render(image, fabric, logos / "46.png", (15, 66, 129))
                np.testing.assert_array_equal(np.asarray(image), before)
            pixels = np.asarray(rendered)
            untouched = np.ones((128, 256), dtype=bool)
            for left, top, right, bottom in (*fans.SHIRT_REGIONS, fans.CAP_REGION):
                untouched[top:bottom, left:right] = False
            np.testing.assert_array_equal(pixels[untouched], before[untouched])
            np.testing.assert_array_equal(pixels[:, :, 3], before[:, :, 3])
            self.assertEqual(rendered.getpixel((20, 30))[:3], (15, 66, 129))
            self.assertEqual(rendered.getpixel((200, 20))[:3], (15, 66, 129))
            self.assertEqual(rendered.getpixel((81, 54))[:3], (255, 0, 0))
            self.assertEqual(rendered.getpixel((226, 24))[:3], (255, 0, 0))
            self.assertEqual(rendered.getpixel((57, 54))[:3], (15, 66, 129))

    def test_transparent_fill_omits_home_varsity_number_without_changing_away(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, palette, template, logos = self.fixture(Path(directory))
            value = json.loads(palette.read_text())
            value["uniforms"]["home"]["numbers"].update(mode="recolour", fill="alpha")
            palette.write_text(json.dumps(value))
            with patch.object(fans, "proa_slots", return_value={29: 8}), \
                    contextlib.redirect_stdout(io.StringIO()):
                result = fans.generate(29, workspace=workspace, output_root=output,
                                       template_path=template, logo_dir=logos)
            with Image.open(result.parent / "varsity__55555555.png") as home, \
                    Image.open(self.alt_directory(result) / "varsity__55555555.png") as away:
                self.assertFalse(np.any(np.all(np.asarray(home)[:, :, :3] == (240, 0, 240), axis=2)))
                self.assertTrue(np.any(np.all(np.asarray(away)[:, :, :3] == (0, 240, 240), axis=2)))

    def test_fabric_wrinkles_shade_dark_and_light_colours(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, _, source, _, template, logos = self.fixture(root)
            with Image.open(source) as image, Image.open(template) as original:
                fabric = original.copy()
                fabric.putpixel((20, 20), (43, 43, 43, 255))
                fabric.putpixel((21, 20), (129, 129, 129, 255))
                for primary in ((0, 0, 0), (15, 66, 129), (255, 255, 255)):
                    result = fans.render(image, fabric, logos / "46.png", primary)
                    dark = sum(result.getpixel((20, 20))[:3])
                    light = sum(result.getpixel((21, 20))[:3])
                    self.assertLess(dark, light)

    def test_generation_resolves_native_id_and_never_overwrites_live_or_review_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace, output, source, _, template, logos = self.fixture(root)
            originals = {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
            with patch.object(fans, "proa_slots", return_value={29: 8}), \
                    contextlib.redirect_stdout(io.StringIO()):
                first = fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos)
                self.assertEqual(first.name, source.name)
                root = self.review_directory(first)
                self.assertEqual(len(list(root.rglob("*.png"))), 54)
                self.assertEqual({p.name for p in root.iterdir()}, {"alt", "slot_029_Wizards"})
                low_outputs = sorted(root.rglob("renamed_low_*.png"))
                self.assertEqual(len(low_outputs), 26)
                for index in range(13):
                    with Image.open(low_outputs[index]) as a, Image.open(low_outputs[index + 13]) as b:
                        np.testing.assert_array_equal(np.asarray(a), np.asarray(b))
                        self.assertEqual(a.size, (128, 128))
                        self.assertNotEqual(a.getpixel((50, 100))[:3], (255, 0, 255))
                with Image.open(first) as image:
                    self.assertEqual(image.size, fans.SIZE)
                    self.assertEqual(image.getpixel((81, 54))[:3], (255, 0, 0))
                jersey_name = "cscrowd002_jersey_jersey__256x128__89abcdef.png"
                normal, alternate = first.parent / jersey_name, self.alt_directory(first) / jersey_name
                with Image.open(normal) as away, Image.open(alternate) as home:
                    self.assertEqual(away.getpixel((96, 80)), (255, 0, 0, 91))
                    self.assertEqual(home.getpixel((96, 80)), (0, 128, 0, 91))
                    self.assertEqual(away.getpixel((220, 80))[:3],
                                     (away.getpixel((220, 80))[0],) * 3)
                    self.assertGreater(home.getpixel((220, 80))[2],
                                       home.getpixel((220, 80))[0])
                with Image.open(first.parent / "varsity__55555555.png") as main, \
                        Image.open(self.alt_directory(first) / "varsity__55555555.png") as alt:
                    self.assertEqual(main.getpixel((79, 45)), (0, 128, 0, 111))
                    self.assertEqual(alt.getpixel((79, 45)), (255, 0, 0, 111))
                    self.assertTrue(np.any(np.all(np.asarray(main)[59:75, 72:86, :3]
                                                  == (240, 0, 240), axis=2)))
                    self.assertTrue(np.any(np.all(np.asarray(alt)[59:75, 72:86, :3]
                                                  == (0, 240, 240), axis=2)))
                first.write_bytes(b"manual review edits")
                alternate.write_bytes(b"manual alternative edits")
                second = fans.generate(29, workspace=workspace, output_root=output,
                                       template_path=template, logo_dir=logos)
            self.assertNotEqual(first.parent, second.parent)
            self.assertEqual(first.read_bytes(), b"manual review edits")
            self.assertEqual(alternate.read_bytes(), b"manual alternative edits")
            self.assertEqual(originals, {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()})

    def test_generation_uses_independent_home_and_away_number_layouts(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            layouts = ({"home": 0, "away": 1},
                       {0: test_mapping(), 1: test_mapping(left=20)})
            with patch.object(fans, "proa_slots", return_value={29: 8}), \
                    patch.object(fans, "number_layouts", return_value=layouts), \
                    contextlib.redirect_stdout(io.StringIO()):
                result = fans.generate(29, workspace=workspace, output_root=output,
                                       template_path=template, logo_dir=logos)
            with Image.open(result.parent / "varsity__55555555.png") as home, \
                    Image.open(self.alt_directory(result) / "varsity__55555555.png") as away:
                self.assertTrue(np.any(np.all(np.asarray(home)[:, :, :3] == (240, 0, 240), axis=2)))
                self.assertFalse(np.any(np.all(np.asarray(away)[:, :, :3] == (0, 240, 240), axis=2)))

    def test_low_crowd_uses_fixed_copies_preserves_faces_and_shades_selected_clothing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, _, _, _, _, logos = self.fixture(root)
            for index in range(13):
                with Image.open(fans.LOW_REFERENCE / f"3dcrowd{index:02}.png") as source:
                    before = np.asarray(source).copy()
                    result = fans.render_low_crowd(source, index, logos / "46.png",
                                                   (200, 30, 20), (20, 180, 40))
                    after = np.asarray(result)
                    np.testing.assert_array_equal(np.asarray(source), before)
                    np.testing.assert_array_equal(after[64:], before[64:])
                    np.testing.assert_array_equal(after[:, :, 3], before[:, :, 3])
                    if index in (0, 2, 6, 7, 8, 9, 12):
                        np.testing.assert_array_equal(after, before)
                    else:
                        self.assertFalse(np.array_equal(after, before))
                    if index in (1, 3, 4, 5):
                        np.testing.assert_array_equal(after[:64, 64:], before[:64, 64:])
                        self.assertGreater(np.std(after[20:30, 16:48, 0]), 0)
                    if index == 1:
                        red, green, blue = result.getpixel((20, 20))[:3]
                        self.assertGreater(red, green)
                        self.assertLess(red - blue, 100)  # Desaturated, not full primary.
                    elif index == 3:
                        red, green, blue = result.getpixel((20, 20))[:3]
                        self.assertGreater(red, green * 3)
                    elif index in (4, 5):
                        red, green, blue = result.getpixel((20, 20))[:3]
                        self.assertGreater(green, red * 3)
                        if index == 4:
                            self.assertEqual(result.getpixel((12, 16))[:3], (255, 0, 0))
                    elif index == 10:
                        red, green, blue = result.getpixel((20, 25))[:3]
                        self.assertGreater(red, green * 3)
                        red, green, blue = result.getpixel((5, 8))[:3]
                        self.assertGreater(green, red * 3)
                        self.assertGreater(result.getpixel((75, 20))[0],
                                           result.getpixel((75, 20))[1])
                        self.assertEqual(result.getpixel((8, 8)), source.getpixel((8, 8)))
                        self.assertEqual(result.getpixel((21, 2)), source.getpixel((21, 2)))
                    elif index == 11:
                        np.testing.assert_array_equal(after[:64, 64:], before[:64, 64:])
                        np.testing.assert_array_equal(after[40:64, :64], before[40:64, :64])
                        self.assertEqual(result.getpixel((24, 20))[:3], (255, 0, 0))
                        rgb = after[:40, :48, :3].astype(int)
                        self.assertFalse(np.any((rgb[:, :, 2] > rgb[:, :, 0] + 10)
                                                & (rgb[:, :, 2] > rgb[:, :, 1] + 5)))

    def test_small_crowd_preserves_skin_shoes_alpha_and_shades_clothing(self):
        for texture in ("cheerteam", "danceteam", "bboy"):
            source = Image.new("RGBA", (64, 64), (25, 60, 120, 129))
            draw = ImageDraw.Draw(source)
            draw.rectangle((16, 0, 24, 15), fill=(177, 123, 87, 111))
            draw.rectangle((40, 0, 48, 15), fill=(138, 97, 65, 123))
            draw.rectangle((0, 30, 11, 63), fill=(180, 180, 180, 75))
            draw.rectangle((48, 30, 63, 63), fill=(40, 40, 40, 67))
            source.putpixel((20, 20), (12, 22, 48, 129))
            before = np.asarray(source).copy()
            result = fans.render_small_crowd(source, texture, (200, 30, 20))
            after = np.asarray(result)
            np.testing.assert_array_equal(np.asarray(source), before)
            np.testing.assert_array_equal(after[:, :, 3], before[:, :, 3])
            if texture != "bboy":
                np.testing.assert_array_equal(after[:16, 16:25], before[:16, 16:25])
                np.testing.assert_array_equal(after[:16, 40:49], before[:16, 40:49])
            else:
                np.testing.assert_array_equal(after[30:, :12], before[30:, :12])
                np.testing.assert_array_equal(after[30:, 48:], before[30:, 48:])
            red, green, blue = result.getpixel((28, 28))[:3]
            self.assertGreater(red, green * 3)
            self.assertLess(sum(result.getpixel((20, 20))[:3]),
                            sum(result.getpixel((28, 28))[:3]))

    def test_trainer_uses_clean_fabric_and_club_logo_preserving_live_alpha(self):
        with tempfile.TemporaryDirectory() as directory:
            _, _, _, _, _, logos = self.fixture(Path(directory))
            source = Image.new("RGBA", (128, 128), (200, 0, 200, 117))
            template = Image.new("RGBA", (128, 128), (100, 100, 100, 255))
            template.putpixel((10, 10), (50, 50, 50, 255))
            before = np.asarray(source).copy()
            result = fans.render_trainer(source, template, logos / "46.png", (15, 66, 129))
            self.assertEqual(result.getpixel((43, 72)), (255, 0, 0, 117))
            self.assertEqual(result.getpixel((110, 30)), (15, 66, 129, 117))
            self.assertLess(sum(result.getpixel((10, 10))[:3]),
                            sum(result.getpixel((11, 10))[:3]))
            np.testing.assert_array_equal(np.asarray(result)[:, :, 3], before[:, :, 3])
            np.testing.assert_array_equal(np.asarray(source), before)

    def test_new_clothing_mirrors_live_folders_and_bands_follow_opposite_side_donors(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, palette, template, logos = self.fixture(Path(directory))
            originals = {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
            with patch.object(fans, "proa_slots", return_value={29: 8}), \
                    contextlib.redirect_stdout(io.StringIO()):
                first = fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos)
            root = self.review_directory(first)
            rows = json.loads((workspace / fans.uniforms.MANIFEST).read_text())["sources"]
            colours = json.loads(palette.read_text())["team"]
            for row in rows:
                if row["texture"] not in ("band0", "band1", "trainer_shirt", "danceteam"):
                    continue
                live = next(workspace.rglob(f"*__{row['id']}.png"))
                with Image.open(root / live.relative_to(workspace / "uniforms")) as image, \
                        Image.open(live) as source:
                    old, new = np.asarray(source), np.asarray(image)
                    np.testing.assert_array_equal(new[:, :, 3], old[:, :, 3])
                    if row["texture"].startswith("band"):
                        side = ("home" if row["asset"] in (
                            "uh002.iff", f"hash:{fans.asset_hash('r1a002.iff'):08x}") else "away")
                        expected = fans.parse_hex(colours["colorjersey1" if side == "home"
                                                         else "colorjersey2"])
                        np.testing.assert_allclose(np.median(new[:, :, :3], axis=(0, 1)),
                                                   expected, atol=1)
                        self.assertGreater(np.std(new[:, :, 0]), 0.1)
                        np.testing.assert_array_equal(new[:, :32, :3], new[:, 32:, :3][:, ::-1])
                    elif row["texture"] == "danceteam":
                        np.testing.assert_array_equal(new[:16, 16:25], old[:16, 16:25])
                        np.testing.assert_array_equal(new[:16, 40:49], old[:16, 40:49])
                        self.assertGreater(image.getpixel((28, 28))[2],
                                           image.getpixel((28, 28))[0])
            self.assertEqual(originals, {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()})

    def test_optional_placeholders_precede_merch_and_never_change_live_art(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, source, _, template, logos = self.fixture(Path(directory))
            warmup_folder = source.parent.parent / "wx002"
            warmup_folder.rename(warmup_folder.with_name("hash_warmup"))
            before = {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
            home_colour, away_colour = (1, 120, 240), (240, 120, 1)

            def generated_alpha(size):
                alpha = Image.new("L", size, 255)
                ImageDraw.Draw(alpha).rectangle((0, 0, size[0] - 1, 4), fill=96)
                return alpha

            def uniform(team, side, kind, template):
                self.assertEqual(team["c1"], (192, 40, 20))
                self.assertEqual(team["c2"], (20, 80, 192))
                image = Image.new("RGBA", (512, 256), home_colour if side == "Home" else away_colour)
                image.putalpha(generated_alpha(image.size))
                return image

            cloth_image = Image.new("RGBA", (256, 256), home_colour)
            cloth_image.putalpha(generated_alpha(cloth_image.size))

            with patch.object(fans, "proa_slots", return_value={29: 8}), \
                    patch.object(fans.baseline, "render", side_effect=uniform) as render, \
                    patch.object(fans.baseline, "render_cloth",
                                 return_value=cloth_image) as cloth, \
                    contextlib.redirect_stdout(io.StringIO()):
                for home, away, warmups in ((False, False, False), (False, False, True),
                                            (True, False, False), (False, True, False),
                                            (True, True, True)):
                    render.reset_mock()
                    cloth.reset_mock()
                    first = fans.generate(29, workspace=workspace, output_root=output,
                                          template_path=template, logo_dir=logos,
                                          home_jersey=home, away_jersey=away, warmups=warmups)
                    root = self.review_directory(first)
                    self.assertEqual(len(list(root.rglob("*.png"))),
                                     54 + 6 * (home + away) + 9 * warmups)
                    expected_home = home_colour if home else (0, 128, 0)
                    expected_away = away_colour if away else (255, 0, 0)
                    jersey = "cscrowd002_jersey_jersey__256x128__89abcdef.png"
                    for folder, name, point, expected in (
                        (first.parent, jersey, (96, 80), expected_away),
                        (self.alt_directory(first), jersey, (96, 80), expected_home),
                        (first.parent, "varsity__55555555.png", (79, 45), expected_home),
                        (self.alt_directory(first), "varsity__55555555.png", (79, 45), expected_away),
                    ):
                        with Image.open(folder / name) as image:
                            self.assertEqual(image.getpixel(point)[:3], expected)
                    if not (home or away or warmups):
                        render.assert_not_called()
                        cloth.assert_not_called()
                    if warmups:
                        for asset in ("wh002", "wa002", "hash_warmup"):
                            self.assertEqual(len(list((root / "slot_029_Wizards" / asset).glob("*.png"))), 3)
                    rows = json.loads((workspace / fans.uniforms.MANIFEST).read_text())["sources"]
                    for row in rows:
                        if row["texture"] not in ("unif", "short", "top", "slv", "pnt"):
                            continue
                        live = next(workspace.rglob(f"*__{row['id']}.png"))
                        generated = root / live.relative_to(workspace / "uniforms")
                        if generated.exists():
                            with Image.open(generated) as new:
                                np.testing.assert_array_equal(np.asarray(new)[:, :, 3],
                                                              np.asarray(generated_alpha(new.size)))
                    self.assertEqual(before, {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()})

    def test_baseline_rgba_prevents_stock_wordmarks_returning_through_alpha(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logo = root / "logo.png"
            Image.new("RGBA", (20, 20), "red").save(logo)
            colours = {"colorjersey1": "#ec7404", "colorjersey2": "#222222"}
            team = {"c1": (236, 116, 4), "c2": (34, 34, 34), "logo": logo}
            for texture, kind, template_name in (
                ("unif", "Jersey", "jersey_tmpl.png"),
                ("short", "shorts", "short_tmpl.png"),
                ("top", "warmup", "warmup_tmpl.png"),
                ("slv", "cloth-top", None), ("pnt", "cloth-shorts", None),
            ):
                for side in ("home", "away") if texture in ("unif", "short") else ("home",):
                    with self.subTest(texture=texture, side=side):
                        if template_name:
                            with Image.open(fans.baseline.TEMPLATES / template_name) as template:
                                clean = fans.baseline.render(team, side.title(), kind, template)
                        else:
                            clean = fans.baseline.render_cloth(team, kind)
                        self.assertEqual(clean.mode, "RGBA")
                        stock = clean.copy()
                        alpha = Image.new("L", stock.size, 189)
                        ImageDraw.Draw(alpha).text((40, 110), "KINGS", fill=255)
                        stock.putalpha(alpha)
                        target = root / "stock.png"
                        stock.save(target)
                        before = target.read_bytes()
                        row = {"id": "test", "texture": texture, "asset_hash": "package"}
                        result = fans.render_placeholders(
                            [row], {"test": target}, {"package": side}, colours, logo)["test"]
                        np.testing.assert_array_equal(np.asarray(result), np.asarray(clean))
                        self.assertFalse(np.array_equal(np.asarray(result.getchannel("A")),
                                                        np.asarray(alpha)))
                        self.assertEqual(before, target.read_bytes())

    def test_incomplete_requested_uniform_or_warmup_refuses_before_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            path = workspace / fans.uniforms.MANIFEST
            manifest = json.loads(path.read_text())
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                for token, options, message in (
                    ("84000021", {"warmups": True}, "requires top, slv and pnt"),
                    ("33333334", {"home_jersey": True}, "requires .*unif"),
                    ("82000021", {"away_jersey": True}, "requires .*short"),
                ):
                    path.write_text(json.dumps({**manifest, "sources": [
                        row for row in manifest["sources"] if row["id"] != token]}))
                    with self.assertRaisesRegex(ValueError, message):
                        fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos, **options)
                    self.assertFalse(output.exists())

    def test_missing_duplicate_or_invalid_band_and_clothing_inputs_refuse_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            path = workspace / fans.uniforms.MANIFEST
            manifest = json.loads(path.read_text())
            rows = manifest["sources"]
            band = next(row for row in rows if row["texture"] == "band0" and row["slot"] is None)
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                for changed, message in (
                    ([row for row in rows if row is not band], "band0 and band1"),
                    ([*rows, band], "band0 and band1"),
                    ([{**row, "width": 128} if row is band else row for row in rows], "64x64 bands"),
                    ([row for row in rows if row["texture"] != "trainer_shirt"], "trainer_shirt master"),
                    ([row for row in rows if row["texture"] != "danceteam"], "danceteam master"),
                ):
                    path.write_text(json.dumps({**manifest, "sources": changed}))
                    with self.assertRaisesRegex(ValueError, message):
                        fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos)
                    self.assertFalse(output.exists())
                path.write_text(json.dumps(manifest))
                with self.assertRaises(FileNotFoundError):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos,
                                  band_template_path=workspace / "missing-band-template.png")
                self.assertFalse(output.exists())

    def test_low_output_mirrors_distinct_live_destinations_with_the_same_folder_name(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            targets = []
            for group in range(2):
                original = next(workspace.rglob(f"renamed_low_{group}_0__*.png"))
                destination = workspace / "uniforms" / f"group_{group}" / "same"
                destination.mkdir(parents=True)
                targets.append(original.rename(destination / original.name))
            with patch.object(fans, "proa_slots", return_value={29: 8}), \
                    contextlib.redirect_stdout(io.StringIO()):
                result = fans.generate(29, workspace=workspace, output_root=output,
                                       template_path=template, logo_dir=logos)
            for target in targets:
                root = self.review_directory(result)
                self.assertTrue((root / target.relative_to(workspace / "uniforms")).is_file())
                self.assertFalse((root / "same" / target.name).exists())

    def test_low_crowd_missing_incomplete_invalid_or_missing_reference_refuses_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            path = workspace / fans.uniforms.MANIFEST
            manifest = json.loads(path.read_text())
            rows = manifest["sources"]
            low = [row for row in rows if row["texture"].startswith("3dcrowd")]
            invalid = [{**row, "width": 256} if row is low[0] else row for row in rows]
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                for sources in ([row for row in rows if row not in low],
                                [row for row in rows if row is not low[0]],
                                [*rows, low[0]], invalid):
                    path.write_text(json.dumps({**manifest, "sources": sources}))
                    with self.assertRaisesRegex(ValueError, "3dcrowd"):
                        fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos)
                    self.assertFalse(output.exists())
                path.write_text(json.dumps(manifest))
                with self.assertRaises(FileNotFoundError):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos,
                                  low_reference_path=workspace / "missing-reference")
                self.assertFalse(output.exists())

    def test_refuses_missing_primary_and_output_inside_workspace_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, palette, template, logos = self.fixture(Path(directory))
            value = json.loads(palette.read_text())
            del value["team"]["colorprimary"]
            palette.write_text(json.dumps(value))
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                with self.assertRaisesRegex(ValueError, "Add team.colorprimary"):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos)
                with self.assertRaisesRegex(ValueError, "outside the live workspace"):
                    fans.generate(29, workspace=workspace, output_root=workspace / "review")
            self.assertFalse(output.exists())
            self.assertFalse((workspace / "review").exists())

    def test_refuses_missing_or_ambiguous_masters_and_unassigned_slots(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            manifest_path = workspace / fans.uniforms.MANIFEST
            manifest = json.loads(manifest_path.read_text())
            row = manifest["sources"][0]
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                for sources in ([], [row, row]):
                    manifest_path.write_text(json.dumps({**manifest, "sources": sources}))
                    with self.assertRaisesRegex(ValueError, "exactly one editable"):
                        fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos)
                with self.assertRaisesRegex(ValueError, "no ProA team assignment"):
                    fans.generate(0, workspace=workspace, output_root=output)
            self.assertFalse(output.exists())

    def test_sweatshirt_replaces_old_art_preserves_fabric_and_alpha_without_a_cap_logo(self):
        with tempfile.TemporaryDirectory() as directory:
            _, _, source, _, template, logos = self.fixture(Path(directory))
            with Image.open(source) as image, Image.open(template) as fabric:
                fabric.putpixel((20, 20), (43, 43, 43, 255))
                ImageDraw.Draw(fabric).rectangle((0, 124, 255, 127), fill=(43, 43, 43, 255))
                result = fans.render_sweatshirt(image, fabric, logos / "46.png", (15, 66, 129))
                np.testing.assert_array_equal(np.asarray(result)[:, :, 3],
                                              np.asarray(image)[:, :, 3])
            self.assertEqual(result.getpixel((81, 54))[:3], (255, 0, 0))
            self.assertEqual(result.getpixel((57, 54))[:3], (15, 66, 129))
            self.assertEqual(result.getpixel((226, 24))[:3], (15, 66, 129))
            self.assertLess(sum(result.getpixel((20, 20))[:3]),
                            sum(result.getpixel((21, 20))[:3]))
            self.assertLess(sum(result.getpixel((20, 125))[:3]),
                            sum(result.getpixel((20, 120))[:3]))

    def test_all_generic_shirts_change_only_caps_with_exactly_half_each_colour(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            with patch.object(fans, "proa_slots", return_value={29: 8}), \
                    contextlib.redirect_stdout(io.StringIO()):
                result = fans.generate(29, workspace=workspace, output_root=output,
                                       template_path=template, logo_dir=logos)
            outside_cap = np.ones((128, 256), dtype=bool)
            outside_cap[:50, 192:] = False
            cap_colours = []
            for path in sorted(workspace.rglob("generic_*.png")):
                with Image.open(path) as source, Image.open(result.parent / path.name) as generated:
                    old, new = np.asarray(source), np.asarray(generated)
                    np.testing.assert_array_equal(new[outside_cap], old[outside_cap])
                    np.testing.assert_array_equal(new[:, :, 3], old[:, :, 3])
                    self.assertEqual(generated.getpixel((226, 24))[:3], (255, 0, 0))
                    cap_colours.append(generated.getpixel((200, 0))[:3])
            self.assertEqual(cap_colours.count((15, 66, 129)), 3)
            self.assertEqual(cap_colours.count((48, 48, 48)), 3)
            sweatshirt = result.parent / "sweatshirt__76543210.png"
            with Image.open(sweatshirt) as image:
                self.assertEqual(image.getpixel((81, 54))[:3], (255, 0, 0))
                self.assertGreater(image.getpixel((226, 24))[2], image.getpixel((226, 24))[0])

    def test_incomplete_or_bad_generic_shirts_fail_before_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            path = workspace / fans.uniforms.MANIFEST
            manifest = json.loads(path.read_text())
            filtered = [row for row in manifest["sources"] if row["texture"] != "generictshirt_black"]
            path.write_text(json.dumps({**manifest, "sources": filtered}))
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                with self.assertRaisesRegex(ValueError, "split cap colours equally"):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos)
                self.assertFalse(output.exists())
                path.write_text(json.dumps(manifest))
                Image.new("RGBA", (128, 128), "red").save(
                    next(workspace.rglob("generic_black__44444440.png")))
                with self.assertRaisesRegex(ValueError, "Crowd cap atlas must be"):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos)
            self.assertFalse(output.exists())

    def test_jersey_wrap_registration_keeps_neck_and_armholes_and_art_landmarks(self):
        source = Image.new("RGBA", fans.SIZE, (197, 8, 201, 91))
        jersey = Image.new("RGBA", (512, 256), "red")
        draw = ImageDraw.Draw(jersey)
        draw.rectangle((166, 0, 255, 255), fill="green")
        draw.rectangle((256, 0, 421, 255), fill="blue")
        draw.rectangle((422, 0, 511, 255), fill="yellow")
        draw.rectangle((70, 114, 101, 126), fill="magenta")
        with Image.open(fans.JERSEY_TEMPLATE) as template:
            normal = fans.render_jersey(source, jersey, template, (255, 255, 255))
            alternate = fans.render_jersey(source, jersey, template, (15, 66, 129))
            mask = np.asarray(template.getchannel("A")) == 255
            grey = np.asarray(template.convert("L"))
        np.testing.assert_array_equal(np.asarray(normal)[mask, :3],
                                      np.repeat(grey[mask, None], 3, axis=1))
        np.testing.assert_array_equal(np.asarray(normal)[:, :, 3], 91)
        for point in ((96, 25), (48, 50), (144, 50), (0, 7), (220, 80)):
            self.assertLess(alternate.getpixel(point)[0], alternate.getpixel(point)[2])
        self.assertEqual(normal.getpixel((96, 27))[:3], (255, 0, 0))
        self.assertEqual(normal.getpixel((96, 51))[:3], (255, 0, 255))
        for point, colour in (((16, 100), (0, 0, 255)), ((176, 100), (0, 0, 255)),
                              ((48, 100), (255, 255, 0)), ((144, 100), (0, 128, 0))):
            self.assertEqual(normal.getpixel(point)[:3], colour)

    def test_missing_home_master_or_bad_jersey_is_an_error_before_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, _, template, logos = self.fixture(Path(directory))
            path = workspace / fans.uniforms.MANIFEST
            manifest = json.loads(path.read_text())
            filtered = [row for row in manifest["sources"] if row["id"] != "22222222"]
            path.write_text(json.dumps({**manifest, "sources": filtered}))
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                with self.assertRaisesRegex(ValueError, "exactly one editable game home unif"):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos)
                self.assertFalse(output.exists())
                path.write_text(json.dumps(manifest))
                away = next(workspace.rglob("edited_away_game__11111111.png"))
                Image.new("RGBA", (128, 128), "red").save(away)
                with self.assertRaisesRegex(ValueError, "2:1 aspect ratio"):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos)
            self.assertFalse(output.exists())

    def test_new_colour_stats_and_sign_errors_fail_before_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace, output, _, palette, template, logos = self.fixture(Path(directory))
            original = json.loads(palette.read_text())
            with patch.object(fans, "proa_slots", return_value={29: 8}):
                for missing, message in (("colorsecondary", "Add team.colorsecondary"),
                                         ("away", "away numbers.fill controls")):
                    value = json.loads(json.dumps(original))
                    del value["team" if missing == "colorsecondary" else "uniforms"][missing]
                    palette.write_text(json.dumps(value))
                    with self.assertRaisesRegex(ValueError, message):
                        fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos)
                    self.assertFalse(output.exists())
                palette.write_text(json.dumps(original))
                with patch.object(fans, "scorer", side_effect=ValueError("No valid PPG")):
                    with self.assertRaisesRegex(ValueError, "No valid PPG"):
                        fans.generate(29, workspace=workspace, output_root=output,
                                      template_path=template, logo_dir=logos)
                self.assertFalse(output.exists())
                Image.new("RGBA", (256, 128), "red").save(
                    next(workspace.rglob("crowdsign__66666666.png")))
                with self.assertRaisesRegex(ValueError, "Crowd sign atlas must be"):
                    fans.generate(29, workspace=workspace, output_root=output,
                                  template_path=template, logo_dir=logos)
                self.assertFalse(output.exists())


class FanVarsityAndSignTests(unittest.TestCase):
    def test_cli_flags_are_per_team_and_require_explicit_placeholder_requests(self):
        cases = [
            (["--19"], (False, False, False)),
            (["--019", "--wh"], (False, False, True)),
            (["--19", "--uh"], (True, False, False)),
            (["--19", "--ua"], (False, True, False)),
            (["--19", "--uh", "--ua"], (True, True, False)),
            (["--19", "--uh/ua"], (True, True, False)),
            (["--19", "--all"], (True, True, True)),
        ]
        for flags, (home, away, warmups) in cases:
            with self.subTest(flags=flags), patch.object(sys, "argv", ["generate_textures", *flags]), \
                    patch.object(fans, "generate") as generate:
                fans.main()
                generate.assert_called_once_with(19, home_jersey=home, away_jersey=away, warmups=warmups)
        for flags in ([], ["--all"], ["--19", "--20"]):
            with patch.object(sys, "argv", ["generate_textures", *flags]), \
                    contextlib.redirect_stderr(io.StringIO()), patch.object(fans, "generate") as generate:
                with self.assertRaises(SystemExit) as error:
                    fans.main()
                self.assertEqual(error.exception.code, 2)
                generate.assert_not_called()

    def test_uniform_sides_resolve_hash_names_from_build_rules_not_manifest_variant(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "pristine.iso"
            source.touch()
            copy = fans.uniform_slot_copies.UniformCopy
            rules = [copy(13, "Test", "ua029.iff", "r1h029.iff"),
                     copy(13, "Test", "uh029.iff", "r2a029.iff"),
                     copy(13, "Test", "uh029.iff", "ux029.iff"),
                     copy(13, "Test", "selua029.iff", "selr1h029.iff"),
                     copy(14, "Other", "ua014.iff", "r1h014.iff")]
            with patch.object(fans.jersey_numbers, "team_ids", return_value={13: 29}), \
                    patch.object(fans.uniform_slot_copies, "rules", return_value=rules):
                sides = fans.uniform_sides(13, source)
                self.assertEqual(sides, {f"{fans.asset_hash(asset):08x}": side for asset, side in (
                    ("uh029.iff", "home"), ("ua029.iff", "away"), ("r1h029.iff", "away"),
                    ("r2a029.iff", "home"), ("ux029.iff", "home"))})
                previews = fans.uniform_sides(13, source, previews=True)
                self.assertEqual(previews[f"{fans.asset_hash('selr1h029.iff'):08x}"], "away")
                self.assertEqual(previews[f"{fans.asset_hash('seluh029.iff'):08x}"], "home")
                with patch.object(fans.uniform_slot_copies, "rules",
                                  return_value=[copy(13, "Test", "ux029.iff", "r1h029.iff")]):
                    with self.assertRaisesRegex(ValueError, "unexpected uniform donor"):
                        fans.uniform_sides(13, source)

    def test_layout_selection_uses_home_away_and_native_fallback(self):
        palette = {"uniforms": {"home": {"number_variant": 3}, "away": {}}}
        variants = {index: {**fans.jersey_numbers.IDENTITY} for index in range(9)}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "original.iso"
            source.touch()
            with patch.object(fans.jersey_numbers, "load_variants", return_value=variants), \
                    patch.object(fans, "read_archive", return_value={"verified": True}), \
                    patch.object(fans.jersey_numbers, "team_ids", return_value={19: 5}), \
                    patch.object(fans, "read_asset", return_value=(0, b"unidata")) as read, \
                    patch.object(fans.jersey_numbers, "uniform_data", return_value=(0, b"", 7)), \
                    patch.object(fans.number_templates, "number_coordinates", return_value={3: "h", 7: "a"}) as project:
                selected, coords = fans.number_layouts(19, palette, source)
                self.assertEqual(selected, {"home": 3, "away": 7})
                self.assertEqual(coords, {3: "h", 7: "a"})
                self.assertEqual([call.args[2] for call in read.call_args_list],
                                 ["ua005.iff", "selua005.iff"])
                self.assertEqual(project.call_args.args[2], {3, 7})
                with patch.object(fans.jersey_numbers, "uniform_data",
                                  side_effect=[(0, b"", 7), (0, b"", 2)]):
                    with self.assertRaisesRegex(ValueError, "selectors disagree"):
                        fans.number_layouts(19, palette, source)

    def test_scorer_uses_pooled_ppg_only_team_members_and_deterministic_ties(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            roster, stats_path = root / "roster.xlsx", root / "stats.json"
            book = openpyxl.Workbook()
            team = book.active
            team.title = "Example"
            header = ["First Name", "Last Name", "ProA ID", "Jersey Number"]
            team.append(header)
            team.append(["Pooled", "Leader", 201, 0])
            team.append(["Season", "Leader", 202, 12])
            team.append(["Equal", "Scorer", 204, 99])
            other = book.create_sheet("Other")
            other.append(header)
            other.append(["Other", "Team", 203, 33])
            book.save(roster)
            book.close()
            stats = {"schema_version": 2, "season": "2026_2027", "players": {
                "201": {"points_avg": 20,
                        "history": {"seasons": {"2026_2027": {"averages": {"PPG": 1}}}}},
                "202": {"points_avg": 19,
                        "history": {"seasons": {"2026_2027": {"averages": {"PPG": 50}}}}},
                "203": {"points_avg": 90}, "204": {"points_avg": 20},
            }}
            stats_path.write_text(json.dumps(stats))
            self.assertEqual(fans.scorer("Example", roster, stats_path), ("Pooled Leader", "0", 20))
            for value in (None, float("nan"), -1, True):
                stats["players"]["202"]["points_avg"] = value
                stats_path.write_text(json.dumps(stats))
                with self.assertRaisesRegex(ValueError, "missing/invalid pooled"):
                    fans.scorer("Example", roster, stats_path)
            stats["players"]["202"]["points_avg"] = 19
            stats_path.write_text(json.dumps(stats))
            team.cell(2, 4, 1.5)
            book.save(roster)
            with self.assertRaisesRegex(ValueError, "Jersey Number: expected an integer"):
                fans.scorer("Example", roster, stats_path)
            with self.assertRaisesRegex(ValueError, "missing team sheet"):
                fans.scorer("Absent", roster, stats_path)

    def test_varsity_preserves_neck_swatches_alpha_and_separates_materials_and_number(self):
        with tempfile.TemporaryDirectory() as directory:
            logo = Path(directory) / "logo.png"
            Image.new("RGBA", (20, 20), "red").save(logo)
            source = Image.new("RGBA", fans.SIZE, (197, 8, 201, 91))
            template = Image.new("RGBA", fans.SIZE, (128, 128, 128, 255))
            template.putpixel((20, 100), (64, 64, 64, 255))
            alpha = template.getchannel("A")
            draw = ImageDraw.Draw(alpha)
            draw.rectangle((67, 22, 88, 98), fill=0)
            draw.rectangle((69, 0, 86, 20), fill=0)
            draw.rectangle((68, 99, 86, 127), fill=0)
            template.putalpha(alpha)
            accents = Image.new("L", fans.SIZE)
            ImageDraw.Draw(accents).rectangle((180, 0, 255, 10), fill=255)
            jersey = Image.new("RGBA", (512, 256), "green")
            numbered = fans.numbered_jersey(jersey, "33", (240, 0, 240), test_mapping())
            result = fans.render_varsity(source, numbered, template, accents, logo,
                                          (15, 66, 129), (238, 238, 238))
            self.assertEqual(result.getpixel((20, 50)), (15, 66, 129, 91))
            self.assertEqual(result.getpixel((200, 5)), (238, 238, 238, 91))
            self.assertEqual(result.getpixel((79, 45)), (0, 128, 0, 91))
            for point in ((78, 5), (78, 110)):
                self.assertEqual(result.getpixel(point), source.getpixel(point))
            self.assertLess(sum(result.getpixel((20, 100))[:3]),
                            sum(result.getpixel((21, 100))[:3]))
            pixels = np.asarray(result)
            np.testing.assert_array_equal(pixels[:, :, 3], 91)
            number = np.all(pixels[:, :, :3] == (240, 0, 240), axis=2)
            self.assertTrue(number.any())
            ys, xs = np.nonzero(number)
            self.assertTrue(np.all((xs >= 72) & (xs < 86) & (ys >= 59) & (ys < 75)))

    def test_number_mapping_respects_variant_movement_size_and_jacket_occlusion(self):
        source = Image.new("RGBA", fans.SIZE, "magenta")
        jersey = Image.new("RGBA", (512, 256), "green")
        template = Image.new("RGBA", fans.SIZE, (128, 128, 128, 255))
        alpha = template.getchannel("A")
        ImageDraw.Draw(alpha).rectangle((67, 22, 88, 98), fill=0)
        template.putalpha(alpha)
        accents = Image.new("L", fans.SIZE)
        uv = test_mapping(left=70, top=125, width=32, height=40)
        with tempfile.TemporaryDirectory() as directory:
            logo = Path(directory) / "logo.png"
            Image.new("RGBA", (20, 20), "red").save(logo)
            def result(settings):
                mapped = fans.jersey_numbers.transform(uv, settings)
                numbered = fans.numbered_jersey(jersey, "88", (240, 0, 240), mapped)
                fan = fans.render_varsity(source, numbered, template, accents, logo,
                                          (15, 66, 129), (238, 238, 238))
                return (np.asarray(numbered), np.asarray(fan))
            base, visible = result(fans.jersey_numbers.IDENTITY)
            moved, hidden = result({**fans.jersey_numbers.IDENTITY, "offset_u": 1.5})
            smaller, _ = result({**fans.jersey_numbers.IDENTITY, "scale_x": .5, "scale_y": .5})
            def ink(image):
                return np.any(image[:, :, :3] != (0, 128, 0), axis=2)
            self.assertTrue(np.any(np.all(visible[:, :, :3] == (240, 0, 240), axis=2)))
            self.assertFalse(np.any(np.all(hidden[:, :, :3] == (240, 0, 240), axis=2)))
            self.assertLess(np.nonzero(ink(moved))[1].mean(), np.nonzero(ink(base))[1].mean())
            self.assertLess(ink(smaller).sum(), ink(base).sum())

    def test_sign_uses_logo_or_two_fitted_lines_with_maximum_contrast_and_original_alpha(self):
        with tempfile.TemporaryDirectory() as directory:
            logo = Path(directory) / "logo.png"
            Image.new("RGBA", (20, 40), "red").save(logo)
            source = Image.new("RGBA", (128, 128), (12, 34, 56, 129))
            main = fans.render_sign(source, logo, (15, 66, 129))
            self.assertEqual(main.getpixel((64, 64)), (255, 0, 0, 129))
            self.assertEqual(main.getpixel((0, 0)), (15, 66, 129, 129))
            for primary, foreground in (((15, 66, 129), (255, 255, 255)),
                                        ((240, 240, 240), (0, 0, 0))):
                self.assertEqual(fans.contrast_colour(primary), foreground)
                result = fans.render_sign(source, logo, primary, "Long nickname with spaces")
                pixels = np.asarray(result)
                np.testing.assert_array_equal(pixels[:, :, 3], 129)
                ink = np.any(pixels[:, :, :3] != primary, axis=2)
                ys, xs = np.nonzero(ink)
                self.assertTrue(np.all((xs >= 6) & (xs < 122) & (ys >= 16) & (ys < 112)))
                self.assertTrue(ink[16:56].any())
                self.assertTrue(ink[68:112].any())
                self.assertFalse(ink[56:68].any())
                self.assertTrue(np.any(np.all(pixels[:, :, :3] == foreground, axis=2)))
            metadata = Path(directory) / "teams.csv"
            metadata.write_text("sheet,nickname\nLong team sheet,ShortNick\n")
            self.assertEqual(fans.team_info(0, metadata), ("Long team sheet", "ShortNick"))


if __name__ == "__main__":
    unittest.main()
