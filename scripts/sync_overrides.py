"""Add missing ProA IDs to the overrides workbook without changing existing entries."""
import argparse
from copy import copy
from io import BytesIO
from pathlib import Path

import openpyxl
from openpyxl.utils.cell import get_column_letter, range_boundaries
from openpyxl.worksheet.cell_range import CellRange

import player_database as db
import overrides_workbook
from workspace_images import replace


def workbook_players(path: Path) -> list[dict]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        found, players = set(), []
        for sheet in workbook:
            if sheet.title.startswith("_"):
                continue
            rows = sheet.iter_rows(values_only=True)
            headers = next(rows, ())
            fields = ("ProA ID", "First Name", "Last Name", "Position")
            for name in fields:
                if headers.count(name) != 1:
                    raise ValueError(f"{sheet.title}: expected exactly one {name} column")
            columns = {name: headers.index(name) for name in fields}
            for row_number, row in enumerate(rows, 2):
                if all(value is None or value == "" for value in row):
                    continue
                if row[columns["ProA ID"]] is None or row[columns["ProA ID"]] == "":
                    raise ValueError(f"{sheet.title} row {row_number}: missing ProA ID")
                pid = db.player_id(row[columns["ProA ID"]])
                if pid in found:
                    raise ValueError(f"Workbook contains duplicate ProA ID {pid}")
                found.add(pid)
                players.append({"Team": sheet.title, "ProA ID": pid,
                                **{name: row[columns[name]] for name in fields if name != "ProA ID"}})
        if not players:
            raise ValueError(f"{path}: no player IDs found")
        return players
    finally:
        workbook.close()


def sync(workbook_path: Path, overrides_path: Path) -> int:
    if overrides_path.suffix.lower() != ".xlsx":
        raise ValueError(f"{overrides_path}: expected an XLSX workbook")
    if workbook_path.resolve() == overrides_path.resolve():
        raise ValueError("Roster and overrides workbook paths must be different")
    players = workbook_players(workbook_path)
    original = overrides_path.read_bytes()
    rows = overrides_workbook.read_overrides(BytesIO(original))
    existing = {db.player_id(row["ProA ID"]) for row in rows}
    missing = [player for player in players if player["ProA ID"] not in existing]
    if not missing:
        return 0
    workbook = openpyxl.load_workbook(BytesIO(original))
    try:
        sheet = workbook[overrides_workbook.OVERRIDE_SHEET]
        headers = [cell.value for cell in sheet[1]]
        fields = ("Team", "ProA ID", "First Name", "Last Name", "Position")
        for name in fields:
            if headers.count(name) != 1:
                raise ValueError(f"{overrides_path}: expected exactly one {name} column")
        columns = {name: headers.index(name) + 1 for name in fields}
        last_used = max((row[0].row for row in sheet.iter_rows(min_row=2)
                         if any(cell.value is not None and cell.value != "" for cell in row)),
                        default=1)
        template_row = sheet.max_row
        last_new = last_used + len(missing)
        for row_number, player in enumerate(missing, last_used + 1):
            if row_number > template_row and template_row > 1:
                for column in range(1, sheet.max_column + 1):
                    sheet.cell(row_number, column)._style = copy(sheet.cell(template_row, column)._style)
            for name in fields:
                value = player[name]
                if name in ("First Name", "Last Name", "Position"):
                    value = db.field_value(name, value)
                sheet.cell(row_number, columns[name], value)

        if sheet.auto_filter.ref:
            min_col, min_row, max_col, max_row = range_boundaries(sheet.auto_filter.ref)
            if min_row == 1 and max_row >= last_used and max_row < last_new:
                sheet.auto_filter.ref = (f"{get_column_letter(min_col)}{min_row}:"
                                         f"{get_column_letter(max_col)}{last_new}")
        for validation in sheet.data_validations.dataValidation:
            for region in list(validation.ranges):
                if region.min_row <= last_used + 1 and last_used <= region.max_row < last_new:
                    expanded = CellRange(str(region))
                    expanded.max_row = last_new
                    validation.ranges.remove(region)
                    validation.ranges.add(expanded)

        output = BytesIO()
        workbook.save(output)
    finally:
        workbook.close()
    if overrides_path.read_bytes() != original:
        raise ValueError(f"{overrides_path}: changed while syncing; refusing to overwrite")
    replace(overrides_path, output.getvalue())
    return len(missing)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", type=Path, default=db.ROOT / "proa_scraped.xlsx")
    parser.add_argument("--overrides", type=Path, default=db.OVERRIDES)
    args = parser.parse_args()
    count = sync(args.workbook, args.overrides)
    print(f"Added {count} override row(s) to {args.overrides}; existing rows retained.")


if __name__ == "__main__":
    main()
