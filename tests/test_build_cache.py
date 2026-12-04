import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl
from openpyxl.styles import Font

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_cache import BuildCache, code_hashes, file_hash, workbook_hash
from test_team_palettes import config


class BuildCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / "native"
        self.workspace.mkdir()
        self.output = self.root / "payload.bin"
        self.inputs = {"fixed": {"ratings": 50}, "generated": {"pid": 1}}
        self.calls = 0

    def cache(self, **kwargs):
        return BuildCache(self.root, self.workspace, self.root / "clean.iso", "2026_2027", **kwargs)

    def action(self):
        self.calls += 1
        self.output.write_bytes(b"built")
        return {"players": 1}

    def artifacts(self, report):
        return {"payload": file_hash(self.output)}

    def stage(self, cache, **kwargs):
        return cache.run_stage("roster", lambda: self.inputs, self.action, self.artifacts, **kwargs)

    def test_reuse_checks_content_not_timestamps_and_rebuilds_missing_outputs(self):
        with self.cache() as cache:
            self.stage(cache)
        with self.cache() as cache:
            self.stage(cache)
            self.assertEqual(self.calls, 1)
            stat = self.output.stat()
            self.output.write_bytes(b"other")
            os.utime(self.output, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.stage(cache)
            self.assertEqual(self.calls, 2)
            self.output.unlink()
            self.stage(cache)
            self.assertEqual(self.calls, 3)
            self.inputs["fixed"]["ratings"] = 51
            self.stage(cache)
            self.assertEqual(self.calls, 4)

    def test_expected_generated_input_changes_use_post_build_fingerprint(self):
        def action():
            self.inputs["generated"]["pid"] = 2
            return self.action()
        with self.cache() as cache:
            cache.run_stage("roster", lambda: self.inputs, action, self.artifacts)
            self.stage(cache)
        self.assertEqual(self.calls, 1)

    def test_preparation_ignores_iso_only_court_imports_but_tracks_shared_dependencies(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        for name, source in {
            "build_roster.py": "from team_palettes import team_colours\n",
            "team_palettes.py": (
                "from lettering_colours import parse_hex\n"
                "def defaults():\n    from court_colours import default_controls\n"),
            "court_colours.py": "from court_geometry import recolour\n",
            "court_geometry.py": "def recolour():\n    return 'old court'\n",
            "lettering_colours.py": "def parse_hex():\n    return 'old parser'\n",
        }.items():
            (scripts / name).write_text(source)

        def stage(cache):
            return cache.run_stage(
                "roster", lambda: {"fixed": {"code": code_hashes(self.root, ("build_roster.py",))}},
                self.action, self.artifacts)

        with self.cache() as cache:
            stage(cache)
            for name in ("court_colours.py", "court_geometry.py"):
                with (scripts / name).open("a") as file:
                    file.write("\nUPDATED = True\n")
                stage(cache)
                self.assertEqual(self.calls, 1)
            (scripts / "lettering_colours.py").write_text("def parse_hex():\n    return 'new parser'\n")
            stage(cache)
            self.assertEqual(self.calls, 2)
            with (scripts / "build_roster.py").open("a") as file:
                file.write("from face_helpers import match\n")
            (scripts / "face_helpers.py").write_text("def match():\n    return 'old match'\n")
            stage(cache)
            self.assertEqual(self.calls, 3)
            (scripts / "face_helpers.py").write_text("def match():\n    return 'new match'\n")
            stage(cache)
            self.assertEqual(self.calls, 4)

    def test_failed_refresh_invalidates_previous_cache_entry(self):
        with self.cache() as cache:
            self.stage(cache)
            with self.assertRaisesRegex(RuntimeError, "failed"):
                cache.run_stage("roster", lambda: self.inputs,
                                lambda: (_ for _ in ()).throw(RuntimeError("failed")),
                                self.artifacts, force=True)
        with self.cache() as cache:
            self.assertNotIn("roster", cache.state["stages"])
            self.stage(cache)
        self.assertEqual(self.calls, 2)

    def test_changing_source_mid_build_is_not_recorded_as_success(self):
        def action():
            self.inputs["fixed"]["ratings"] = 99
            return self.action()
        with self.cache() as cache:
            with self.assertRaisesRegex(ValueError, "source inputs changed"):
                cache.run_stage("roster", lambda: self.inputs, action, self.artifacts)
            self.assertNotIn("roster", cache.state["stages"])

    def test_corrupt_cache_is_reported_and_rebuilt(self):
        with self.cache() as cache:
            self.stage(cache)
            state = json.loads(cache.path.read_text())
            state["stages"]["roster"]["report"]["players"] = 999
            cache.path.write_text(json.dumps(state))
        with self.cache() as cache, contextlib.redirect_stdout(io.StringIO()) as log:
            self.stage(cache)
            self.assertIn("invalid cache entry", log.getvalue())
        self.assertEqual(self.calls, 2)
        for text in ("not-json", '{"schema":1,"stages":{"roster":NaN}}'):
            with self.subTest(text=text):
                cache.path.write_text(text)
                with contextlib.redirect_stdout(io.StringIO()) as log, self.cache() as cache:
                    self.stage(cache)
                    self.assertIn("Warning: invalid preparation cache", log.getvalue())
        self.assertEqual(self.calls, 4)

    def test_disabled_cache_and_exclusive_build_lock(self):
        with self.cache(enabled=False) as cache:
            self.stage(cache)
            self.stage(cache)
            self.assertFalse(cache.path.exists())
            with self.assertRaisesRegex(ValueError, "Another build"):
                with self.cache():
                    pass
        with self.cache() as cache:
            self.stage(cache)
        self.assertEqual(self.calls, 3)

    def test_workbook_fingerprint_ignores_formatting_but_detects_value_changes(self):
        path = self.root / "players.xlsx"
        wb = openpyxl.Workbook()
        wb.active["A1"] = "Player"
        wb.active["B1"] = 75
        wb.save(path)
        before, binary = workbook_hash(path), file_hash(path)
        wb.active["A1"].font = Font(bold=True, color="FF0000")
        wb.save(path)
        self.assertNotEqual(file_hash(path), binary)
        self.assertEqual(workbook_hash(path), before)
        wb.active["B1"] = 76
        wb.save(path)
        self.assertNotEqual(workbook_hash(path), before)
        wb.close()

    def test_roster_key_ignores_visual_colours_and_number_variants_but_not_ui(self):
        data = self.root / "data"
        data.mkdir()
        (data / "team_slots.csv").write_text("sheet,nba_slot\nTest,19\n")
        for path in (data / "overrides.xlsx", self.root / "proa_scraped.xlsx"):
            wb = openpyxl.Workbook()
            wb.active["A1"] = "Player"
            wb.save(path)
            wb.close()
        (self.workspace / "_iso_textures.json").write_text("{}")
        colours = self.workspace / "team_palettes" / "019" / "colours.json"
        colours.parent.mkdir(parents=True)
        value = config()
        colours.write_text(json.dumps(value))
        cache = self.cache()
        cache._source_hash = "verified"
        before = cache.roster_inputs()
        value["uniforms"]["home"]["number_variant"] = 6
        value["uniforms"]["home"]["numbers"]["fill"] = "#EEEEEE"
        value["court"]["primary"] = "#999999"
        colours.write_text(json.dumps(value))
        self.assertEqual(cache.roster_inputs(), before)
        value["team"]["colorui1"] = "#010203"
        colours.write_text(json.dumps(value))
        self.assertNotEqual(cache.roster_inputs(), before)

    def test_generated_master_edits_refresh_but_renames_and_jerseys_do_not(self):
        row = {"id": "00000001"}
        original = self.workspace / "portrait__128x128__00000001.png"
        original.write_bytes(b"portrait")
        report = {"master_ids": [row["id"]]}
        with patch("remaining_texture_workspace.load_manifest", return_value={"sources": [row]}), \
                self.cache() as cache:
            def action():
                self.calls += 1
                paths = list(self.workspace.rglob("*__00000001.png"))
                paths[0].write_bytes(b"portrait")
                return report
            def stage():
                return cache.run_stage("portraits", lambda: {"fixed": {"headshot": "same"}}, action,
                                       lambda r: cache.visual_artifacts("portraits", r))
            stage()
            renamed = self.workspace / "manual" / "renamed__128x128__00000001.png"
            renamed.parent.mkdir()
            original.rename(renamed)
            (self.workspace / "jersey__512x256__00000002.png").write_bytes(b"manual jersey")
            stage()
            self.assertEqual(self.calls, 1)
            renamed.write_bytes(b"manual portrait")
            stage()
            self.assertEqual(self.calls, 2)
            self.assertEqual(renamed.read_bytes(), b"portrait")

    def test_skin_cache_checks_backup_state_and_historical_masters(self):
        tokens = ["00000001", "00000002"]
        rows = [{"id": token} for token in tokens]
        selected = self.workspace / "skin__128x128__00000001.png"
        historical = self.workspace / "skin__128x128__00000002.png"
        state = self.workspace / "_generated_skin.json"
        state.write_text(json.dumps({"masters": {token: {} for token in tokens}}))
        report = {"master_ids": [tokens[0]]}
        with patch("remaining_texture_workspace.load_manifest", return_value={"sources": rows}), \
                self.cache() as cache:
            def action():
                self.calls += 1
                selected.write_bytes(b"generated")
                return report
            def stage():
                return cache.run_stage("skins", lambda: {"fixed": {"plan": "same"}}, action,
                                       lambda r: cache.visual_artifacts("skins", r))
            stage()
            stage()
            self.assertEqual(self.calls, 1)
            historical.write_bytes(b"restored manual master")
            stage()
            self.assertEqual(self.calls, 2)
            self.assertEqual(historical.read_bytes(), b"restored manual master")
            state.write_text(json.dumps({"masters": {token: {"backup": "changed"} for token in tokens}}))
            stage()
            self.assertEqual(self.calls, 3)
            selected.unlink()
            stage()
            self.assertEqual(self.calls, 4)


if __name__ == "__main__":
    unittest.main()
