import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import overrides_workbook
import player_database as db
import sync_overrides as sync


class SyncOverridesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.roster = self.root / "players.xlsx"
        self.overrides = self.root / "overrides.xlsx"

    def make_roster(self, teams):
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for title, ids in teams.items():
            ws = wb.create_sheet(title)
            ws.append(["First Name", "Last Name", "Position", "ProA ID"])
            for pid in ids:
                ws.append(["Player", f"Name{pid}", "PG", pid])
        wb.create_sheet("_Overall_Model").append(["Not a roster"])
        wb.save(self.roster)
        wb.close()

    def make_overrides(self, rows):
        wb = overrides_workbook.make_workbook(
            rows, ["Team", "ProA ID", "Overall", "First Name", "Last Name", "Position"])
        ws = wb["Overrides"]
        ws.cell(6, 1)._style = ws.cell(1, 1)._style
        ws.auto_filter.ref = "A1:F6"
        wb.save(self.overrides)
        wb.close()

    def test_append_missing_preserving_rows_features_and_idempotence(self):
        self.make_roster({"Team A": [101, 102], "Team B": [103]})
        self.make_overrides([{"Team": "Old", "ProA ID": 101, "Overall": 85, "First Name": "Custom"},
                             {"Team": "Former", "ProA ID": 999, "First Name": "Former"}])
        self.assertEqual(sync.sync(self.roster, self.overrides), 2)
        wb = openpyxl.load_workbook(self.overrides)
        ws = wb["Overrides"]
        self.assertEqual(list(ws.values)[:5], [
            ("Team", "ProA ID", "Overall", "First Name", "Last Name", "Position"),
            ("Old", 101, 85, "Custom", None, None),
            ("Former", 999, None, "Former", None, None),
            ("Team A", 102, None, "Player", "Name102", "PG"),
            ("Team B", 103, None, "Player", "Name103", "PG"),
        ])
        self.assertEqual(ws.auto_filter.ref, "A1:F6")
        self.assertTrue(any("F4" in validation for validation in ws.data_validations.dataValidation))
        self.assertIn("Enumerations", wb.sheetnames)
        wb.close()
        self.assertEqual(set(db.load_overrides(self.overrides)), {101, 102, 103, 999})
        self.assertEqual(db.load_overrides(self.overrides)[102],
                         {"First Name": "Player", "Last Name": "Name102", "Position": "PG"})
        result = self.overrides.read_bytes()
        self.assertEqual(sync.sync(self.roster, self.overrides), 0)
        self.assertEqual(self.overrides.read_bytes(), result)

    def test_expands_filter_and_dropdowns_beyond_existing_formatted_rows(self):
        self.make_roster({"Team A": [101, 102, 103]})
        self.make_overrides([{"ProA ID": 101}])
        wb = openpyxl.load_workbook(self.overrides)
        ws = wb["Overrides"]
        ws.auto_filter.ref = "A1:F2"
        ws.delete_rows(3, 4)
        validation = ws.data_validations.dataValidation[0]
        validation.sqref = "F2:F2"
        wb.save(self.overrides)
        wb.close()
        self.assertEqual(sync.sync(self.roster, self.overrides), 2)
        wb = openpyxl.load_workbook(self.overrides)
        ws = wb["Overrides"]
        self.assertEqual(ws.auto_filter.ref, "A1:F4")
        self.assertIn("F4", ws.data_validations.dataValidation[0])
        self.assertEqual(ws.cell(4, 2).value, 103)
        wb.close()

    def test_command_line_uses_only_supplied_paths(self):
        self.make_roster({"Team A": [101]})
        self.make_overrides([])
        command = [sys.executable, str(Path(sync.__file__)), "--workbook", str(self.roster),
                   "--overrides", str(self.overrides)]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertIn("Added 1", result.stdout)
        self.assertIn(101, db.load_overrides(self.overrides))

    def test_invalid_input_never_modifies_overrides(self):
        self.make_roster({"Team A": [101], "Team B": [101]})
        self.make_overrides([{"ProA ID": 101}])
        before = self.overrides.read_bytes()
        with self.assertRaisesRegex(ValueError, "duplicate ProA ID"):
            sync.sync(self.roster, self.overrides)
        self.assertEqual(self.overrides.read_bytes(), before)
        self.make_roster({"Team A": [101, 102]})
        self.make_overrides([{"ProA ID": 101}, {"ProA ID": 101}])
        before = self.overrides.read_bytes()
        with self.assertRaisesRegex(ValueError, "duplicate ProA ID"):
            sync.sync(self.roster, self.overrides)
        self.assertEqual(self.overrides.read_bytes(), before)

    def test_missing_fields_or_invalid_new_values_leave_overrides_unchanged(self):
        self.make_roster({"Team A": [101, 102]})
        self.make_overrides([{"ProA ID": 101}])
        before = self.overrides.read_bytes()
        wb = openpyxl.load_workbook(self.roster)
        wb["Team A"].cell(3, 3, "invalid position")
        wb.save(self.roster)
        wb.close()
        with self.assertRaisesRegex(ValueError, "Invalid Position"):
            sync.sync(self.roster, self.overrides)
        self.assertEqual(self.overrides.read_bytes(), before)
        wb = openpyxl.load_workbook(self.roster)
        wb["Team A"].cell(1, 2, "Other")
        wb.save(self.roster)
        wb.close()
        with self.assertRaisesRegex(ValueError, "Last Name column"):
            sync.sync(self.roster, self.overrides)
        self.assertEqual(self.overrides.read_bytes(), before)

    def test_changed_overrides_are_not_overwritten(self):
        self.make_roster({"Team A": [101, 102]})
        self.make_overrides([{"ProA ID": 101}])
        read_overrides = overrides_workbook.read_overrides
        def concurrent_edit(*args):
            rows = read_overrides(*args)
            self.make_overrides([{"ProA ID": 101}, {"ProA ID": 999}])
            return rows
        with patch.object(sync.overrides_workbook, "read_overrides", side_effect=concurrent_edit):
            with self.assertRaisesRegex(ValueError, "changed while syncing"):
                sync.sync(self.roster, self.overrides)
        self.assertEqual(set(db.load_overrides(self.overrides)), {101, 999})


if __name__ == "__main__":
    unittest.main()
