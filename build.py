"""Build a portable ProA ISO from the current workbook and native texture workspace."""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

import portrait_iso
import season_iso
import skin_tones
import texture_iso_workspace
from build_cache import BuildCache

SOURCE = Path(r"C:\Tools\isos\ESPN NBA 2K5 (Europe).iso")
OUTPUT_DIR = Path(r"C:\Tools\isos")
SEASON = "2026_2027"
ROSTER = ROOT / "data" / "roster_build" / "payload_proa.bin"


def run(script: str, *args: str) -> None:
    print("\n>>", script, *args, flush=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / script), *args], cwd=ROOT, check=True)


def build_roster(*args: str, suppress_non_proa: bool = True) -> None:
    """Reset non-ProA ratings inside the roster builder, before checksums/exports."""
    run("build_roster.py", *args, *(["--suppress-non-proa"] if suppress_non_proa else []))


def prepare_assets(cache: BuildCache, *, rematch_faces: bool = False) -> None:
    workspace = cache.workspace
    palettes = workspace / "team_palettes"

    def roster() -> dict:
        run("player_database.py")
        run("crop_headshots.py", "--season", cache.season)
        checkpoint = cache.roster_inputs() if cache.enabled else None
        args = ("--season", cache.season, "--iso-source", str(SOURCE), "--team-palettes", str(palettes))
        build_roster(*args, "--prepare-faces", suppress_non_proa=cache.suppress_non_proa)
        run("face_embed.py")
        run("face_match.py", *(["--rematch"] if rematch_faces else []),
            "--iso-source", str(SOURCE), "--repack-archive")
        final = cache.roster_inputs() if cache.enabled else None
        if checkpoint is not None and final is not None:
            for field in ("workbook", "headshots"):
                if checkpoint["generated"][field] != final["generated"][field]:
                    raise ValueError(f"Roster {field} changed during face preparation; rerun the build")
            if checkpoint["generated"]["models"] and checkpoint["generated"]["models"] != final["generated"]["models"]:
                raise ValueError("Face models changed during preparation; rerun the build")
        build_roster(*args, suppress_non_proa=cache.suppress_non_proa)
        if final is not None and final != cache.roster_inputs():
            raise ValueError("Roster inputs changed during final preparation; rerun the build")
        return {}

    cache.run_stage("roster", cache.roster_inputs, roster, cache.roster_artifacts, force=rematch_faces)

    def skin_masters() -> dict:
        with SOURCE.open("rb") as stream:
            return skin_tones.populate_workspace(stream, workspace)

    skins = cache.run_stage("skins", lambda: cache.visual_inputs("skins"), skin_masters,
                            lambda report: cache.visual_artifacts("skins", report))
    print(f"Skin textures: {skins['masters']} masters for {skins['players']} players.", flush=True)
    portraits = cache.run_stage("portraits", lambda: cache.visual_inputs("portraits"),
                                lambda: portrait_iso.populate(ROSTER, workspace),
                                lambda report: cache.visual_artifacts("portraits", report))
    for key in ("missing_headshots", "suppressed_portraits"):
        if portraits[key]:
            print(f"Warning: {key}: {', '.join(map(str, portraits[key]))}", flush=True)
    print(f"Portraits: {portraits['generated']} generated and {portraits['placeholders']} placeholders.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=SEASON, help="season in consecutive YYYY_YYYY form")
    parser.add_argument("--card", type=Path, help="optionally export the finished roster to a memory card")
    parser.add_argument("--rematch-faces", action="store_true", help="redo automatic face matches")
    parser.add_argument("--basic-meshes", action="store_true",
                        help="use the three stock low-detail hair meshes instead of the approved per-style set")
    parser.add_argument("--keep-non-proa-ratings", action="store_true",
                        help="keep inherited NBA/legend ratings instead of resetting their visible attributes to 50")
    parser.add_argument("--no-cache", action="store_true",
                        help="rerun all preparation stages; native texture encoding caches remain enabled")
    args = parser.parse_args()
    years = args.season.split("_")
    if (len(years) != 2 or not all(len(year) == 4 and year.isdecimal() for year in years)
            or int(years[1]) != int(years[0]) + 1):
        parser.error("--season must be consecutive YYYY_YYYY years")
    workspace = texture_iso_workspace.DEFAULT_WS
    palettes = workspace / "team_palettes"
    if not SOURCE.is_file():
        parser.error(f"Pristine ISO not found: {SOURCE}")
    if args.card:
        running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq pcsx2-qt.exe"],
                                 capture_output=True, text=True, check=True)
        if "pcsx2" in running.stdout.lower():
            parser.error("Close PCSX2 before writing its memory card")
    for filename in ("_iso_logos.json", "_iso_uniforms.json", "_iso_textures.json"):
        if not (workspace / filename).is_file():
            parser.error(f"Missing native workspace manifest: {workspace / filename}")
    try:
        with BuildCache(ROOT, workspace, SOURCE, args.season, not args.keep_non_proa_ratings,
                        enabled=not args.no_cache) as cache:
            prepare_assets(cache, rematch_faces=args.rematch_faces)
            report = season_iso.build_named(SOURCE, OUTPUT_DIR, ROSTER, palettes, stats_year=int(years[0]),
                                            skin_plan=skin_tones.PLAN, texture_workspace=workspace,
                                            basic_meshes=args.basic_meshes)
            if args.card:
                run("card_patch.py", "--bin", str(ROSTER), "--card", str(args.card))
    except (ValueError, OSError) as error:
        parser.exit(1, f"Build refused: {error}\n")
    print(f"\nBuilt {report['output']} (build 0x{report['build_id']['value']})")


if __name__ == "__main__":
    main()
