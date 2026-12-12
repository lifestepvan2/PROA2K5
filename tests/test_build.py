import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
from build_roster import PLAYER_BASE, PLAYER_COUNT, PLAYER_STORAGE_COUNT, PLAYER_STRIDE, set_non_proa_ratings
from rating_map_2k5 import ATTR_OFFSETS


class BuildTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(build.bootable_iso, "check_patcher")
        self.check_boot_patcher = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(build.bootable_iso, "build", return_value=Path("built_fdvdb.iso"))
        self.build_boot_iso = patcher.start()
        self.addCleanup(patcher.stop)

    def test_stale_cached_arena_mapping_rebuilds_roster_without_face_matching(self):
        cache = MagicMock()
        cache.root = Path("root")
        cache.workspace = Path("workspace")
        cache.season = "2026_2027"
        cache.suppress_non_proa = True
        cache.enabled = True
        cache.roster_inputs.return_value = {"workbook": "unchanged"}
        cache.run_stage.side_effect = [
            {}, {"masters": 0, "players": 0},
            {"generated": 0, "placeholders": 0, "missing_headshots": [], "suppressed_portraits": []}]
        with patch.object(build, "stale_arena_mapping", side_effect=[True, False]), \
                patch.object(build, "build_roster") as roster, patch.object(build, "run") as run, \
                contextlib.redirect_stdout(io.StringIO()):
            build.prepare_assets(cache)
        roster.assert_called_once()
        run.assert_not_called()
        cache.refresh_roster_artifacts.assert_called_once()

    def test_build_uses_current_workspace_and_never_scrapes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "clean.iso"
            source.touch()
            workspace = root / "native"
            workspace.mkdir()
            for name in ("_iso_logos.json", "_iso_uniforms.json", "_iso_textures.json"):
                (workspace / name).touch()
            report = {"output": "built.iso", "output_sha256": "output-hash",
                      "build_id": {"value": "0123456789abcdef"}, "logos": {}}
            portraits = {"generated": 1, "placeholders": 0, "missing_headshots": [], "suppressed_portraits": []}
            with patch.object(sys, "argv", ["build.py", "--season", "2027_2028", "--no-cache"]), \
                    patch.object(build, "ROOT", root), \
                    patch.object(build, "SOURCE", source), \
                    patch.object(build.texture_iso_workspace, "DEFAULT_WS", workspace), \
                    patch.object(build, "run") as run, \
                    patch.object(build.skin_tones, "populate_workspace",
                                 return_value={"masters": 0, "players": 0}), \
                    patch.object(build.portrait_iso, "populate", return_value=portraits) as populate, \
                    patch.object(build.season_iso, "build_named", return_value=report) as publish, \
                    contextlib.redirect_stdout(io.StringIO()):
                build.main()
            scripts = [call.args[0] for call in run.call_args_list]
            self.assertEqual(scripts, ["player_database.py", "crop_headshots.py", "build_roster.py",
                                       "face_embed.py", "face_match.py", "build_roster.py"])
            populate.assert_called_once_with(build.ROSTER, workspace)
            self.assertEqual(publish.call_args.args[0:4], (source, build.OUTPUT_DIR, build.ROSTER,
                                                          workspace / "team_palettes"))
            self.assertEqual(publish.call_args.kwargs["stats_year"], 2027)
            self.assertEqual(run.call_args_list[1].args, ("crop_headshots.py", "--season", "2027_2028"))
            self.assertTrue(all("--suppress-non-proa" in call.args for call in run.call_args_list
                                if call.args[0] == "build_roster.py"))
            self.build_boot_iso.assert_called_once_with(Path("built.iso"), "output-hash")

    def test_keep_non_proa_flag_disables_both_roster_resets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "clean.iso"
            source.touch()
            workspace = root / "native"
            workspace.mkdir()
            for name in ("_iso_logos.json", "_iso_uniforms.json", "_iso_textures.json"):
                (workspace / name).touch()
            with patch.object(sys, "argv", ["build.py", "--keep-non-proa-ratings", "--no-cache"]), \
                    patch.object(build, "ROOT", root), \
                    patch.object(build, "SOURCE", source), \
                    patch.object(build.texture_iso_workspace, "DEFAULT_WS", workspace), \
                    patch.object(build, "run") as run, \
                    patch.object(build.skin_tones, "populate_workspace", return_value={"masters": 0, "players": 0}), \
                    patch.object(build.portrait_iso, "populate", return_value={"generated": 0, "placeholders": 0,
                                                                            "missing_headshots": [], "suppressed_portraits": []}), \
                    patch.object(build.season_iso, "build_named",
                                 return_value={"output": "built.iso", "output_sha256": "hash",
                                               "build_id": {"value": "0"}}), \
                    contextlib.redirect_stdout(io.StringIO()):
                build.main()
            calls = [call for call in run.call_args_list if call.args[0] == "build_roster.py"]
            self.assertEqual(len(calls), 2)
            self.assertTrue(all("--suppress-non-proa" not in call.args for call in calls))

    def test_warm_build_reuses_preparation_but_always_publishes_and_rematch_forces_roster(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "clean.iso"
            source.touch()
            workspace = root / "native"
            workspace.mkdir()
            for name in ("_iso_logos.json", "_iso_uniforms.json", "_iso_textures.json"):
                (workspace / name).touch()
            portraits = {"generated": 1, "placeholders": 0, "missing_headshots": [],
                         "suppressed_portraits": [], "master_ids": ["p1"]}
            inputs = {"workbook": "before normalization"}

            def run_script(script, *_args):
                if script == "player_database.py":
                    inputs["workbook"] = "normalized"

            with patch.object(sys, "argv", ["build.py"]), patch.object(build, "ROOT", root), \
                    patch.object(build, "SOURCE", source), \
                    patch.object(build.texture_iso_workspace, "DEFAULT_WS", workspace), \
                    patch.object(build.BuildCache, "roster_inputs", side_effect=lambda: dict(inputs)), \
                    patch.object(build.BuildCache, "roster_artifacts", return_value={"roster": "verified"}), \
                    patch.object(build.BuildCache, "visual_inputs", return_value={"fixed": {"visuals": "same"}}), \
                    patch.object(build.BuildCache, "visual_artifacts", return_value={"masters": "verified"}), \
                    patch.object(build, "run", side_effect=run_script) as run, \
                    patch.object(build.skin_tones, "populate_workspace",
                                 return_value={"masters": 1, "players": 1, "master_ids": ["s1"]}) as skins, \
                    patch.object(build.portrait_iso, "populate", return_value=portraits) as photos, \
                    patch.object(build.season_iso, "build_named",
                                 return_value={"output": "built.iso", "output_sha256": "hash",
                                               "build_id": {"value": "0"}}) as publish, \
                    contextlib.redirect_stdout(io.StringIO()):
                build.main()
                build.main()
                self.assertEqual(run.call_count, 6)
                self.assertEqual(skins.call_count, 1)
                self.assertEqual(photos.call_count, 1)
                self.assertEqual(publish.call_count, 2)
                with patch.object(sys, "argv", ["build.py", "--rematch-faces"]):
                    build.main()
                self.assertEqual(run.call_count, 12)
                self.assertEqual(publish.call_count, 3)
                self.assertIn("--rematch", run.call_args_list[-2].args)
                self.assertEqual(self.build_boot_iso.call_count, 3)

    def test_skip_boot_iso_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "clean.iso"
            source.touch()
            workspace = root / "native"
            workspace.mkdir()
            for name in ("_iso_logos.json", "_iso_uniforms.json", "_iso_textures.json"):
                (workspace / name).touch()
            report = {"output": "built.iso", "build_id": {"value": "0"}}
            with patch.object(sys, "argv", ["build.py", "--no-boot-iso"]), \
                    patch.object(build, "SOURCE", source), patch.object(build, "ROOT", root), \
                    patch.object(build.texture_iso_workspace, "DEFAULT_WS", workspace), \
                    patch.object(build, "prepare_assets"), \
                    patch.object(build.season_iso, "build_named", return_value=report), \
                    contextlib.redirect_stdout(io.StringIO()):
                build.main()
            self.check_boot_patcher.assert_not_called()
            self.build_boot_iso.assert_not_called()

    def test_failed_boot_patch_never_writes_card(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "clean.iso"
            source.touch()
            workspace = root / "native"
            workspace.mkdir()
            for name in ("_iso_logos.json", "_iso_uniforms.json", "_iso_textures.json"):
                (workspace / name).touch()
            report = {"output": "built.iso", "output_sha256": "hash", "build_id": {"value": "0"}}
            self.build_boot_iso.side_effect = ValueError("boot verification failed")
            with patch.object(sys, "argv", ["build.py", "--card", "copy.ps2"]), \
                    patch.object(build, "SOURCE", source), patch.object(build, "ROOT", root), \
                    patch.object(build.texture_iso_workspace, "DEFAULT_WS", workspace), \
                    patch.object(build, "prepare_assets"), patch.object(build, "run") as run, \
                    patch.object(build.subprocess, "run", return_value=MagicMock(stdout="")), \
                    patch.object(build.season_iso, "build_named", return_value=report), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    build.main()
            run.assert_not_called()

    def test_workbook_change_during_face_preparation_refuses_final_roster(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = {"workbook": "initial"}

            def run_script(script, *_args):
                if script == "face_match.py":
                    inputs["workbook"] = "edited during preparation"

            with build.BuildCache(root, root / "native", root / "clean.iso", "2026_2027") as cache, \
                    patch.object(cache, "roster_inputs", side_effect=lambda: dict(inputs)), \
                    patch.object(build, "run", side_effect=run_script) as run, \
                    patch.object(build.skin_tones, "populate_workspace") as skins, \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(ValueError, "Roster workbook changed during face preparation"):
                    build.prepare_assets(cache)
                self.assertEqual([call.args[0] for call in run.call_args_list],
                                 ["player_database.py", "crop_headshots.py", "build_roster.py",
                                  "face_embed.py", "face_match.py"])
                skins.assert_not_called()

    def test_non_proa_reset_protects_allocated_records_hidden_bytes_and_templates(self):
        data = bytearray([123]) * (PLAYER_BASE + PLAYER_STORAGE_COUNT * PLAYER_STRIDE)
        before = bytes(data)
        protected = {5, 395, PLAYER_COUNT - 1}
        self.assertEqual(set_non_proa_ratings(data, protected), PLAYER_COUNT - len(protected))
        untouched = [offset for offset in range(PLAYER_STRIDE) if offset not in ATTR_OFFSETS.values()]
        for record in range(PLAYER_STORAGE_COUNT):
            base = PLAYER_BASE + record * PLAYER_STRIDE
            if record in protected or record >= PLAYER_COUNT:
                self.assertEqual(data[base:base + PLAYER_STRIDE], before[base:base + PLAYER_STRIDE])
            else:
                self.assertEqual([data[base + offset] for offset in ATTR_OFFSETS.values()], [50] * 19)
                self.assertEqual([data[base + offset] for offset in untouched],
                                 [before[base + offset] for offset in untouched])
        with self.assertRaisesRegex(ValueError, "outside the main player table"):
            set_non_proa_ratings(data, {PLAYER_COUNT})
        with self.assertRaisesRegex(ValueError, "complete player table"):
            set_non_proa_ratings(bytearray(100), {0})

    def test_missing_source_stops_before_writing(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(sys, "argv", ["build.py"]), \
                patch.object(build, "SOURCE", Path(directory) / "missing.iso"), \
                patch.object(build, "run") as run, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                build.main()
            run.assert_not_called()

    def test_invalid_season_stops_before_writing(self):
        with patch.object(sys, "argv", ["build.py", "--season", "2027_2029"]), \
                patch.object(build, "run") as run, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                build.main()
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
