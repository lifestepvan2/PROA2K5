"""Export an offline, interactive approximation of an NBA player's head.

    python scripts\\preview_player_head.py --iso-source PRISTINE.iso --pid 22 --out NEW_FOLDER

Use --workspace texture_workspace_ISO to preview its current native masters.
Use --asset PLAYER.iff to inspect an externally modified player package.
"""
import argparse
import base64
import hashlib
import io
import json
import struct
from pathlib import Path

from PIL import Image

from inspect_created_hair_surfaces import textured_surface
from native_texture import display, encode
from player_texture_iso import player_asset_name, read_archive, read_asset
from remaining_texture_workspace import load_manifest
from texture_catalogue import MAX_DECODED, object_name, relative, text, texture_images
from texture_iso_workspace import scan, validate_workspace
from vc_lz import decode

TEMPLATE = Path(__file__).with_name("preview_player_head.html")


def resources(package: bytes) -> dict[tuple[bytes, str], tuple[bytes, int, int]]:
    result = {}
    offset = 0
    while offset < len(package):
        if offset + 32 > len(package):
            raise ValueError("Truncated player package header")
        kind, stored, system, video, sentinel, *_ = struct.unpack_from("<4s7I", package, offset)
        end = offset + 32 + stored
        if not stored or end > len(package):
            raise ValueError("Invalid player package resource extent")
        if kind in (b"SCNE", b"TXTR"):
            if sentinel != 0xFEEDBEEF:
                raise ValueError("Unsupported uncompressed player resource")
            if not system or system + video > MAX_DECODED:
                raise ValueError("Player resource decoded size exceeds limits")
            data = decode(package[offset + 32:end], system + video, collect_tokens=False)[0]
            key = kind, object_name(data, system)
            if key in result:
                raise ValueError(f"Duplicate player resource {key!r}")
            result[key] = data, system, video
        offset = end
    return result


def scene_streams(data: bytes, system: int) -> list[tuple[str, int, int]]:
    root = relative(data, 20, system)
    if root + 52 > system:
        raise ValueError("Truncated player scene")
    material_count = struct.unpack_from("<I", data, root + 28)[0]
    material_base = relative(data, root + 32, system)
    if not material_count or material_base + material_count * 96 > system:
        raise ValueError("Invalid player material table")
    mesh_count = struct.unpack_from("<I", data, root + 44)[0]
    if mesh_count != 1:
        raise ValueError(f"Expected one player mesh, found {mesh_count}")
    mesh = relative(data, root + 48, system)
    if mesh + 112 > system:
        raise ValueError("Truncated player mesh")
    count = struct.unpack_from("<I", data, mesh + 104)[0]
    table = relative(data, mesh + 108, system)
    if not count or table + count * 24 > system:
        raise ValueError("Invalid player mesh parts")
    streams = []
    for index in range(count):
        record = table + 24 * index
        size, material = struct.unpack_from("<II", data, record + 4)
        if material >= material_count:
            raise ValueError("Player part references an invalid material")
        name = text(data, relative(data, material_base + material * 96 + 88, system), system)
        if name == "headband_mat":
            continue
        if name not in ("face", "neck_mat", "hair"):
            raise ValueError(f"Unsupported head material {name!r}")
        start = relative(data, record, system)
        if not size or start + size > system:
            raise ValueError(f"Invalid {name} vertex stream")
        streams.append(({"face": "face", "neck_mat": "neck", "hair": "hair"}[name], start, size))
    if sum(name == "face" for name, _, _ in streams) != 1:
        raise ValueError("Expected exactly one face part")
    return streams


def scene_parts(data: bytes, system: int) -> list[dict]:
    parts = []
    for name, start, size in scene_streams(data, system):
        positions, uvs, triangles = textured_surface(data[start:start + size])
        parts.append({"material": name, "positions": positions, "uvs": uvs, "triangles": triangles})
    return parts


def workspace_masters(workspace: Path, asset_name: str, names: set[str]) -> dict[str, tuple[Path, int]]:
    validate_workspace(workspace)
    manifest = load_manifest(workspace)
    rows = [row for row in manifest["sources"]
            if row["asset"] == asset_name and row["kind"] == "TXTR"
            and row["texture"] in names and row["scene"] == row["texture"]]
    by_name = {}
    for row in rows:
        if row["texture"] in by_name:
            raise ValueError(f"Multiple workspace masters for {asset_name} {row['texture']}")
        by_name[row["texture"]] = row
    if set(by_name) != names:
        raise ValueError(f"Missing workspace masters for {asset_name}: {sorted(names - set(by_name))}")
    paths = scan(workspace, rows)
    policy_path = workspace / "_iso_encoding.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8")) if policy_path.exists() else {
        "schema": 1, "palette_colors": {}}
    if (not isinstance(policy, dict) or type(policy.get("schema")) is not int
            or policy["schema"] != 1 or set(policy) != {"schema", "palette_colors"}
            or not isinstance(policy["palette_colors"], dict)
            or any(type(value) is not int or value not in (16, 32, 64, 128, 256)
                   for value in policy["palette_colors"].values())):
        raise ValueError("Invalid explicit native palette policy")
    return {name: (paths[row["id"]], policy["palette_colors"].get(row["id"], 256))
            for name, row in by_name.items()}


def texture(resource: tuple[bytes, int, int], master: tuple[Path, int] | None, name: str) -> Image.Image:
    data, system, video = resource
    descriptor = relative(data, 20, system)
    images, _, _, _ = texture_images(data, system, video, descriptor, [descriptor])
    if not images:
        raise ValueError(f"No supported native {name} texture")
    if master is not None:
        path, palette_colors = master
        with Image.open(path) as file:
            data, _, _ = encode(data, system, video, descriptor, [descriptor], file,
                                palette_colors=palette_colors,
                                preserve_transparent_rgb=name in ("face", "neck"))
        images, _, _, _ = texture_images(data, system, video, descriptor, [descriptor])
    return display(images[0]).convert("RGBA")


def normalize(parts: list[dict]) -> list[dict]:
    points = [point for part in parts for point in part["positions"]]
    low = [min(point[i] for point in points) for i in range(3)]
    high = [max(point[i] for point in points) for i in range(3)]
    extent = max(high[i] - low[i] for i in range(3))
    if not extent:
        raise ValueError("Degenerate head bounds")
    center = [(low[i] + high[i]) / 2 for i in range(3)]
    result = []
    for part in parts:
        result.append({
            "material": part["material"],
            "positions": [[round((point[i] - center[i]) * 2 / extent, 7) for i in range(3)]
                          for point in part["positions"]],
            "uvs": [[round((u - 32768) / 8192, 7),
                     round((v - 32768) / 8192, 7)] for u, v in part["uvs"]],
            "triangles": part["triangles"],
        })
    return result


def write_obj(output: Path, lod: str, parts: list[dict]) -> None:
    with (output / f"{lod}.obj").open("x", encoding="ascii", newline="\n") as file:
        file.write("# Static approximate preview; not suitable for native re-import.\nmtllib materials.mtl\n")
        base = 1
        for part in parts:
            file.write(f"g {part['material']}\nusemtl {part['material']}\ns 1\n")
            for x, y, z in part["positions"]:
                file.write(f"v {x:.7f} {y:.7f} {z:.7f}\n")
            for u, v in part["uvs"]:
                file.write(f"vt {u:.7f} {1 - v:.7f}\n")
            for triangle in part["triangles"]:
                indexes = [index + base for index in triangle]
                file.write("f " + " ".join(f"{index}/{index}" for index in indexes) + "\n")
            base += len(part["positions"])


def export(source: Path, pid: int, side: str, output: Path, *,
           workspace: Path | None = None, asset: Path | None = None,
           face_override: Path | None = None) -> dict:
    if not 0 <= pid <= 65535 or side not in ("h", "a"):
        raise ValueError("Choose a PID in 0..65535 and home or away")
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    name = player_asset_name(pid, side)
    with source.open("rb") as stream:
        entries = read_archive(stream, verify_hash=False)
        _, package = read_asset(stream, entries, name)
        if asset is not None:
            package = asset.read_bytes()
        found = resources(package)
        if (b"SCNE", "hihead") not in found:
            raise ValueError(f"{name}: no high-detail head scene")
        high = scene_parts(*found[b"SCNE", "hihead"][:2])
        low_resource = found.get((b"SCNE", "lohead"))
        low_source = name
        if low_resource is None:
            _, common = read_asset(stream, entries, "gamedataextra.iff")
            low_resource = resources(common).get((b"SCNE", "low_head"))
            if low_resource is None:
                raise ValueError("Shared low_head scene is missing")
            low_source = "gamedataextra.iff"
        low = scene_parts(*low_resource[:2])
    names = {part["material"] for part in high + low}
    for texture_name in names:
        if (b"TXTR", texture_name) not in found:
            raise ValueError(f"{name}: missing {texture_name} TXTR")
    masters = workspace_masters(workspace, name, names) if workspace is not None else {}
    if face_override is not None:
        masters["face"] = (face_override, masters["face"][1] if "face" in masters else 256)
    images = {key: texture(found[b"TXTR", key], masters.get(key), key) for key in sorted(names)}
    images = {key: image if key == "hair" else image.convert("RGB")
              for key, image in images.items()}
    scenes = {"high": normalize(high), "low": normalize(low)}
    encoded_images = {}
    for key, image in images.items():
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        encoded_images[key] = base64.b64encode(buffer.getvalue()).decode("ascii")
    payload = {"pid": pid, "asset": name, "iso_source": str(source.resolve()),
               "package_source": str(asset.resolve()) if asset is not None else "ISO archive",
               "package_sha256": hashlib.sha256(package).hexdigest(),
               "low_source": low_source, "scenes": scenes, "images": encoded_images,
               "masters": {key: str(path) for key, (path, _) in masters.items()}}
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count("__HEAD_DATA__") != 1:
        raise ValueError("Invalid preview template")
    html = template.replace("__HEAD_DATA__", json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c"))
    output.mkdir(parents=True)
    for key, image in images.items():
        image.save(output / f"{key}.png")
    (output / "materials.mtl").write_text(
        "".join(f"newmtl {key}\nKd 1 1 1\nmap_Kd {key}.png\n\n" for key in images), encoding="ascii")
    for lod, parts in scenes.items():
        write_obj(output, lod, parts)
    (output / "index.html").write_text(html, encoding="utf-8")
    return {"output": str(output), "asset": name, "package_source": payload["package_source"],
            "package_sha256": payload["package_sha256"], "low_source": low_source,
            "triangles": {lod: sum(len(part["triangles"]) for part in parts)
                          for lod, parts in scenes.items()}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--iso-source", required=True, type=Path)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--side", choices=("h", "a"), default="h")
    parser.add_argument("--out", required=True, type=Path, help="New output directory")
    parser.add_argument("--workspace", type=Path, help="Use and quantize current native texture masters")
    parser.add_argument("--asset", type=Path, help="Use this modified player package instead of the ISO package")
    parser.add_argument("--face", type=Path, help="Use this face atlas instead of the package/workspace face")
    args = parser.parse_args()
    try:
        report = export(args.iso_source, args.pid, args.side, args.out,
                        workspace=args.workspace, asset=args.asset, face_override=args.face)
        print(json.dumps(report, indent=2))
        print(f"Open {args.out / 'index.html'} in a browser, or import high.obj / low.obj in Blender.")
    except (OSError, ValueError, struct.error) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
