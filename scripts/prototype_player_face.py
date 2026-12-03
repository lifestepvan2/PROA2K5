"""Experimental one-portrait face-to-native-package pipeline; not game validated."""
import argparse
import hashlib
import json
import struct
from pathlib import Path

import deform_player_face
import fit_player_face
import portrait_lighting
import reconstruct_player_face


def run(iso: Path, portrait: Path, output: Path, onnx: Path, bfm: Path,
        tri: Path, params: Path, *, candidates: int = 12,
        selected_pid: int | None = None, parser_model: Path | None = None,
        reference_pid: int | None = None, atlas_mode: str | None = None,
        prepared_portrait: Path | None = None, full_forehead: bool = False,
        prioritize_face: bool = False) -> dict:
    if atlas_mode is None:
        atlas_mode = "hybrid" if prepared_portrait is not None else ("features" if parser_model is not None else "photo")
    if atlas_mode not in ("photo", "features", "hybrid"):
        raise ValueError("Atlas mode must be photo, features or hybrid")
    if atlas_mode == "features" and parser_model is None:
        raise ValueError("Feature-only atlas requires --parser-model")
    if atlas_mode == "hybrid" and (prepared_portrait is None or parser_model is None):
        raise ValueError("Hybrid atlas requires --prepared-portrait and --parser-model")
    if full_forehead and parser_model is None:
        raise ValueError("--full-forehead requires --parser-model")
    if prepared_portrait is not None:
        if atlas_mode != "hybrid":
            raise ValueError("--prepared-portrait requires hybrid atlas mode")
        portrait_lighting.load_prepared(prepared_portrait, portrait)
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    portrait_bytes = portrait.read_bytes()
    portrait_hash = hashlib.sha256(portrait_bytes).hexdigest()
    output.mkdir(parents=True)
    snapshot = output / ("portrait" + portrait.suffix)
    snapshot.write_bytes(portrait_bytes)
    model = reconstruct_player_face.run(snapshot, output / "reconstruction", onnx, bfm, tri, params)
    fitted = fit_player_face.run(iso, snapshot, output / "texture", limit=candidates,
                                 selected_pid=selected_pid, parser_model=parser_model,
                                 reference_pid=reference_pid, atlas_mode=atlas_mode,
                                 prepared_portrait=prepared_portrait, full_forehead=full_forehead)
    if model["portrait_sha256"] != portrait_hash or fitted["portrait_sha256"] != portrait_hash:
        raise ValueError("Portrait changed between reconstruction and texture fitting")
    selection = fitted["selection"]
    ranked = [row["pid"] for row in fitted.get("candidates", [])]
    if selected_pid is not None or not ranked:
        ranked = [fitted["selected_pid"]]
    rejected = []
    for index, pid in enumerate(ranked):
        texture_dir = output / ("texture" if index == 0 else f"texture-attempt-{index + 1}")
        if index:
            fitted = fit_player_face.run(iso, snapshot, texture_dir, limit=1, selected_pid=pid,
                                         parser_model=parser_model, reference_pid=reference_pid,
                                         atlas_mode=atlas_mode, prepared_portrait=prepared_portrait,
                                         full_forehead=full_forehead)
            if fitted["portrait_sha256"] != portrait_hash:
                raise ValueError("Portrait changed between reconstruction and texture fitting")
        try:
            native = deform_player_face.run(iso, pid, output / "reconstruction",
                                            bfm, output / "native", texture_dir / "fitted_face.png",
                                            embed_texture=True,
                                            face_priority=texture_dir / "atlas_coverage.png" if prioritize_face else None)
            break
        except deform_player_face.UnsafeDeformationError as error:
            if selected_pid is not None:
                raise
            rejected.append({"pid": pid, "error": str(error)})
            (output / "rejected_donors.json").write_text(json.dumps(rejected, indent=2), encoding="utf-8")
    else:
        raise deform_player_face.UnsafeDeformationError(
            f"No ranked donor passed deformation safety checks; see {output / 'rejected_donors.json'}")
    report = {"portrait_sha256": model["portrait_sha256"], "selected_pid": fitted["selected_pid"],
              "candidate_selection": selection, "rejected_donors": rejected,
              "complexion_reference": fitted.get("complexion_reference"),
              "atlas_mode": atlas_mode,
              "forehead_projection": fitted.get("forehead_projection"),
              "face_palette_priority": native.get("face_palette_priority"),
              "lighting_preparation": fitted.get("lighting_preparation"),
              "hybrid_colour_match": fitted.get("hybrid_colour_match"),
              "portrait_parser_sha256": fitted.get("portrait_parser_sha256"),
              "texture_folder": str(texture_dir.resolve()), "assets": native["assets"],
              "deformation": native["deformation"],
              "status": "experimental offline preview; not in-game validated",
              "limitations": native["limitations"]}
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("iso-source", "portrait", "out", "onnx", "bfm", "tri", "params"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--candidates", type=int, default=12)
    parser.add_argument("--select-pid", type=int, help="Override automatic donor selection")
    parser.add_argument("--reference-pid", type=int,
                        help="Rank complexion against this PID's pristine home neck texture")
    parser.add_argument("--parser-model", type=Path, help="Verified local face parsing ONNX model")
    parser.add_argument("--atlas-mode", choices=("photo", "features", "hybrid"),
                        help="Default: hybrid with a prepared portrait, features with a parser, otherwise photo")
    parser.add_argument("--prepared-portrait", type=Path, help="Verified portrait_lighting output folder")
    parser.add_argument("--full-forehead", action="store_true",
                        help="Extend projection to parsed skin/hair boundaries; requires --parser-model")
    parser.add_argument("--prioritize-face", action="store_true",
                        help="Give projected face pixels up to 8x palette priority, without changing alpha or palette size")
    args = parser.parse_args()
    try:
        report = run(args.iso_source, args.portrait, args.out, args.onnx, args.bfm,
                     args.tri, args.params, candidates=args.candidates, selected_pid=args.select_pid,
                     parser_model=args.parser_model, reference_pid=args.reference_pid,
                     atlas_mode=args.atlas_mode, prepared_portrait=args.prepared_portrait,
                     full_forehead=args.full_forehead, prioritize_face=args.prioritize_face)
        print(json.dumps(report, indent=2))
        print(f"Open {args.out / 'native' / 'preview' / 'index.html'}")
    except (OSError, ValueError, KeyError, struct.error) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
