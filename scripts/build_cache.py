"""Content-verified preparation caches; ISO assembly is deliberately never cached."""
import ast
from contextlib import ExitStack
import errno
import hashlib
import importlib.metadata
import json
import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable, NoReturn

import openpyxl

import workspace_images
from patch_preview_lettering_iso import SOURCE_SHA256


def json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value: object) -> str:
    return hashlib.sha256(json_bytes(value)).hexdigest()


def reject_constant(value: str) -> NoReturn:
    raise ValueError(f"Non-finite cache value {value}")


def file_hash(path: Path, *, optional: bool = False) -> str | None:
    if optional and not path.exists():
        return None
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(data)
    return hasher.hexdigest()


def workbook_hash(path: Path) -> str:
    def value(cell):
        raw = cell.value
        if isinstance(raw, (datetime, date, time)):
            return [type(raw).__name__, raw.isoformat()]
        if isinstance(raw, timedelta):
            return ["timedelta", raw.total_seconds()]
        if raw is None or isinstance(raw, (str, int, float, bool)):
            return raw
        raise ValueError(f"{path}: unsupported cached workbook value {type(raw).__name__}")

    cells = []
    with ExitStack() as resources:
        formulas = openpyxl.load_workbook(path, read_only=True, data_only=False)
        resources.callback(formulas.close)
        cached = openpyxl.load_workbook(path, read_only=True, data_only=True)
        resources.callback(cached.close)
        for sheet in formulas:
            rows = []
            cached_rows = cached[sheet.title].iter_rows()
            for row_index, (row, results) in enumerate(zip(sheet.iter_rows(), cached_rows), 1):
                for column, (cell, result) in enumerate(zip(row, results), 1):
                    if cell.value is not None:
                        record = [row_index, column, cell.data_type, value(cell)]
                        if cell.data_type == "f":
                            record.append(value(result))
                        rows.append(record)
            cells.append([sheet.title, rows])
        return digest(cells)


def tree_hashes(path: Path, pattern: str) -> dict:
    return {str(file.relative_to(path)): file_hash(file) for file in sorted(path.glob(pattern))
            if file.is_file()}


def code_hashes(root: Path, names: tuple[str, ...]) -> dict:
    pending = [root / "scripts" / name for name in names]
    # Palette export helpers import court patching, but cached preparation never runs it.
    assembly_only = {root / "scripts" / "court_colours.py"}
    seen = {}
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen[path] = file_hash(path, optional=True)
        if not path.is_file():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                modules.add(node.module)
                modules.update(f"{node.module}.{alias.name}" for alias in node.names)
        for module in modules:
            parts = module.split(".")
            for base in (root / "scripts", root):
                candidate = base.joinpath(*parts).with_suffix(".py")
                package = base.joinpath(*parts) / "__init__.py"
                for dependency in (candidate, package):
                    if dependency.is_file() and dependency not in assembly_only:
                        pending.append(dependency)
    seen[root / "build.py"] = file_hash(root / "build.py", optional=True)
    return {str(path.relative_to(root)): fingerprint for path, fingerprint in seen.items()}


class BuildCache:
    def __init__(self, root: Path, workspace: Path, source: Path, season: str,
                 suppress_non_proa: bool = True, *, enabled: bool = True):
        self.root, self.workspace, self.source = root, workspace, source
        self.season, self.suppress_non_proa, self.enabled = season, suppress_non_proa, enabled
        self.path = root / "cache" / "build" / "preparation.json"
        self.state = {"schema": 1, "stages": {}}
        self._lock = None
        self._source_hash = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = (self.path.parent / "preparation.lock").open("a+b")
        if not self._lock.tell():
            self._lock.write(b"\0")
            self._lock.flush()
        self._lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self._lock.close()
            self._lock = None
            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise ValueError("Another build is using the shared preparation artifacts; wait for it to finish") from error
            raise
        try:
            self.load()
        except OSError:
            self.__exit__()
            raise
        return self

    def load(self):
        if self.enabled and self.path.exists():
            try:
                state = json.loads(self.path.read_text(encoding="utf-8"), parse_constant=reject_constant)
            except (ValueError, UnicodeDecodeError) as error:
                print(f"Warning: invalid preparation cache {self.path}: {error}; rebuilding.", flush=True)
            else:
                if (isinstance(state, dict) and set(state) == {"schema", "stages"}
                        and type(state["schema"]) is int and state["schema"] == 1
                        and isinstance(state["stages"], dict)):
                    self.state = state
                else:
                    print(f"Warning: incompatible preparation cache {self.path}; rebuilding.", flush=True)

    def __exit__(self, *_exc):
        if self._lock is not None:
            try:
                self._lock.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self._lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._lock.fileno(), fcntl.LOCK_UN)
            finally:
                self._lock.close()
                self._lock = None

    def save(self):
        workspace_images.replace(self.path, json_bytes(self.state) + b"\n")

    def run_stage(self, name: str, inputs: Callable[[], dict], action: Callable[[], dict],
                  artifacts: Callable[[dict], dict], *, force: bool = False) -> dict:
        if not self.enabled:
            print(f"Rebuilding {name} preparation (cache disabled).", flush=True)
            return action()
        before = inputs()
        before_key, fixed_key = digest(before), digest(before.get("fixed"))
        entry = self.state["stages"].get(name)
        reason = "no verified cache"
        if force:
            reason = "forced refresh"
        elif entry is not None:
            valid = (isinstance(entry, dict)
                     and set(entry) == {"inputs", "artifacts", "report", "sha256"}
                     and isinstance(entry["artifacts"], dict) and isinstance(entry["report"], dict)
                     and entry["sha256"] == digest({k: v for k, v in entry.items() if k != "sha256"}))
            if not valid:
                reason = "invalid cache entry"
            elif entry["inputs"] != before_key:
                reason = "inputs changed"
            else:
                try:
                    current = artifacts(entry["report"])
                except FileNotFoundError:
                    reason = "required artifact missing"
                else:
                    if current == entry["artifacts"]:
                        print(f"Reusing {name} preparation (inputs and artifacts verified).", flush=True)
                        return entry["report"]
                    reason = "artifacts changed"
        print(f"Rebuilding {name} preparation ({reason}).", flush=True)
        if name in self.state["stages"]:
            del self.state["stages"][name]
            self.save()
        report = action()
        after = inputs()
        if fixed_key != digest(after.get("fixed")):
            raise ValueError(f"{name}: source inputs changed during preparation; rerun the build")
        entry = {"inputs": digest(after), "artifacts": artifacts(report), "report": report}
        entry["sha256"] = digest(entry)
        self.state["stages"][name] = entry
        self.save()
        return report

    def source_hash(self) -> str:
        if self._source_hash is None:
            actual = file_hash(self.source)
            if actual != SOURCE_SHA256:
                raise ValueError("Preparation caching requires the verified pristine Europe ISO")
            self._source_hash = actual
        return self._source_hash

    def environment(self) -> dict:
        packages = {}
        for name in ("openpyxl", "numpy", "Pillow", "scipy", "scikit-image", "insightface",
                     "onnxruntime", "onnxruntime-gpu", "opencv-python", "opencv-python-headless"):
            try:
                packages[name] = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                packages[name] = None
        return {"python": sys.version, "executable": sys.executable, "packages": packages}

    def roster_inputs(self) -> dict:
        from lettering_workspace import assignments
        import team_palettes

        data = self.root / "data"
        ui = {}
        for slot, team in assignments(data / "team_slots.csv").items():
            if team is not None:
                colours = team_palettes.load(self.workspace / "team_palettes", int(slot))["team"]
                ui[slot] = {field: colours[field].lstrip("#").upper() for field in ("colorui1", "colorui2")}
        return {
            "fixed": {
                "season": self.season, "suppress_non_proa": self.suppress_non_proa,
                "workspace": str(self.workspace.resolve()), "source": self.source_hash(),
                "environment": self.environment(),
                "code": code_hashes(self.root, ("player_database.py", "crop_headshots.py",
                                               "build_roster.py", "face_embed.py", "face_match.py", "build_cache.py")),
                "overrides": workbook_hash(data / "overrides.xlsx"),
                "files": {name: file_hash(data / name, optional=True) for name in (
                    "blacklist.csv", "proa_teams.csv", "team_slots.csv", "proa_stats.json",
                    "overall_model.json", "texture_map/record_faces.csv")},
                "defaults": tree_hashes(data / "nba_defaults", "*.csv"),
                "face_textures": tree_hashes(data / "face_match" / "faces", "*_face.png"),
                "raw_portraits": tree_hashes(self.root / "cache" / f"proa_{self.season}" / "portraits", "*"),
                "portrait_inventory": file_hash(self.workspace / "_iso_textures.json"),
                "ui": ui,
            },
            "generated": {
                "workbook": workbook_hash(self.root / "proa_scraped.xlsx"),
                "pids": file_hash(data / "face_match" / "proa_pid_map.csv", optional=True),
                "skin_plan": file_hash(data / "face_match" / "skin_tone_plan.json", optional=True),
                "headshots": tree_hashes(self.root / "assets" / "PS_out", "*.png"),
                "models": tree_hashes(Path.home() / ".insightface" / "models" / "buffalo_l", "*.onnx"),
            },
        }

    def roster_artifacts(self, _report: dict) -> dict:
        data = self.root / "data"
        result = {"workbook": workbook_hash(self.root / "proa_scraped.xlsx")}
        for name in ("payload_proa.bin", "extra_proa.bin", "player_map.csv", "team_map.csv",
                     "arena_map.csv", "stats_report.json", "report.md"):
            result[f"roster/{name}"] = file_hash(data / "roster_build" / name)
        for name in ("proa_pid_map.csv", "skin_tone_plan.json", "embeddings.npz", "skin_lab.npz", "bright_native.npz"):
            result[f"faces/{name}"] = file_hash(data / "face_match" / name)
        return result

    def visual_inputs(self, stage: str) -> dict:
        from remaining_texture_workspace import load_manifest
        from texture_iso_workspace import scan

        data = self.root / "data"
        fixed = {
            "workspace": str(self.workspace.resolve()), "source": self.source_hash(),
            "environment": self.environment(),
            "code": code_hashes(self.root, (f"{'portrait_iso' if stage == 'portraits' else 'skin_tones'}.py",
                                           "build_cache.py")),
            "roster": file_hash(data / "roster_build" / "payload_proa.bin"),
            "players": file_hash(data / "roster_build" / "player_map.csv"),
            "inventory": file_hash(self.workspace / "_iso_textures.json"),
        }
        if stage == "portraits":
            fixed["headshots"] = tree_hashes(self.root / "assets" / "PS_out", "*.png")
            rows = [row for row in load_manifest(self.workspace)["sources"]
                    if row.get("asset") == "global.iff" and row.get("scene") == "nophoto"
                    and row["texture"] == "nophoto"]
            paths = scan(self.workspace, rows, require_all=False)
            fixed["placeholder"] = {row["id"]: file_hash(paths[row["id"]]) if row["id"] in paths else None
                                    for row in rows}
        else:
            fixed["skin_plan"] = file_hash(data / "face_match" / "skin_tone_plan.json")
            fixed["defaults"] = tree_hashes(data / "nba_defaults", "*.csv")
        return {"fixed": fixed}

    def visual_artifacts(self, stage: str, report: dict) -> dict:
        from remaining_texture_workspace import load_manifest
        from texture_iso_workspace import scan

        required = set(report["master_ids"])
        tracked = set(required)
        result = {}
        if stage == "skins":
            path = self.workspace / "_generated_skin.json"
            result["skin_state"] = file_hash(path)
            tracked.update(json.loads(path.read_text(encoding="utf-8"))["masters"])
        rows = [row for row in load_manifest(self.workspace)["sources"] if row["id"] in tracked]
        paths = scan(self.workspace, rows, require_all=False)
        for token in sorted(tracked):
            if token not in paths:
                if token in required:
                    raise FileNotFoundError(f"Generated native master {token} is missing")
                result[f"master/{token}"] = None
            else:
                result[f"master/{token}"] = file_hash(paths[token])
        return result
