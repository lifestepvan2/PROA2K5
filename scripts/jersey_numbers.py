"""Shared native front-number UV variants and paired uniform selectors."""
import json
import math
import struct
import sys
from pathlib import Path
from typing import BinaryIO, TypedDict

import numpy as np

from inspect_created_hair import vif_commands
from patch_lettering_iso import digest
from player_texture_iso import read_archive, read_asset
from texture_catalogue import object_name, relative, text
from vc_lz import decode, recompress, validate_inplace

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "texture_templates" / "numbers" / "numbervariants.json"
MATERIALS = ("chest_number", "chest_number_sm", "breast_number", "rockets_number",
             "breast_number_02", "chest_number_02", "chest_number_03",
             "chest_number_04", "chest_number_05")
SCENES = (
    ("frontend.iff", "hi_body", 0),
    ("frontend.iff", "low_body", 246624),
    ("gamedataextra.iff", "hi_body", 801536),
    ("gamedataextra.iff", "low_body", 1048160),
    ("frontend_sync.iff", "teamselect_jerseys", 1004800),
)
SCENE_HASHES = {
    "hi_body": "d8ee1e0d351f3dbb4b4e3bc2586411b0520c9324248b645f90fedfe898eea8a6",
    "low_body": "525128d7bd14049c02d20082c124357a03eee81a0de131936de4c8cf2f3fdab0",
    "teamselect_jerseys": "94c16a82d131978f3f5e4529eebefc37bd2b53068e1953689335dece8d88b673",
}


class Variant(TypedDict):
    offset_u: float
    offset_v: float
    scale_x: float
    scale_y: float


IDENTITY: Variant = {"offset_u": 0., "offset_v": 0., "scale_x": 1., "scale_y": 1.}


def load_variants(path: Path = CONFIG) -> dict[int, Variant]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: {error}") from error
    if (not isinstance(value, dict) or set(value) != {"schema", "variants"}
            or type(value["schema"]) is not int or value["schema"] != 1
            or not isinstance(value["variants"], dict)
            or set(value["variants"]) != {str(i) for i in range(9)}):
        raise ValueError(f"{path}: expected schema 1 and exactly variants 0..8")
    result = {}
    for key, settings in value["variants"].items():
        if (not isinstance(settings, dict) or set(settings) != set(IDENTITY)
                or any(type(v) not in (int, float) or abs(v) > sys.float_info.max
                       or not math.isfinite(v) for v in settings.values())
                or settings["scale_x"] <= 0 or settings["scale_y"] <= 0):
            raise ValueError(f"{path}: variant {key} requires finite offsets and positive scales")
        result[int(key)] = Variant(offset_u=float(settings["offset_u"]), offset_v=float(settings["offset_v"]),
                                   scale_x=float(settings["scale_x"]), scale_y=float(settings["scale_y"]))
    return result


def transform(uv: np.ndarray, settings: Variant) -> np.ndarray:
    return (0.5 + (uv - 0.5 + [settings["offset_u"], settings["offset_v"]])
            / [settings["scale_x"], settings["scale_y"]])


def change_uv(stream: bytes, settings: Variant) -> bytes:
    target = bytearray(stream)
    commands = list(vif_commands(stream))
    offset, count = 8, 0
    for index, (op, vertices, _, payload) in enumerate(commands):
        if op in (0x64, 0x65):
            if index + 1 == len(commands) or commands[index + 1][0] != (0x6c if op == 0x64 else 0x6d):
                raise ValueError("Number UVs are not followed by vertex positions")
            if commands[index + 1][1] != vertices:
                raise ValueError("Number UV/position counts differ")
            values = np.array(list(struct.iter_unpack("<2f" if op == 0x64 else "<2H", payload)))
            uv = values if op == 0x64 else (values - 32768) / 2048
            updated = transform(uv, settings)
            if not np.isfinite(updated).all():
                raise ValueError("Number UV transform produced non-finite coordinates")
            if op == 0x64:
                if np.any(np.abs(updated) > np.finfo(np.float32).max):
                    raise ValueError("Preview number UV overflow")
                encoded = updated.astype("<f4").tobytes()
            else:
                if np.any(updated < (-32768 - .5) / 2048) or np.any(updated > (32767 + .5) / 2048):
                    raise ValueError("Native number UV overflow; reduce offsets or increase scale")
                packed = np.rint(updated * 2048 + 32768)
                if not np.all((0 <= packed) & (packed <= 65535)):
                    raise ValueError("Native number UV overflow; reduce offsets or increase scale")
                encoded = packed.astype("<u2").tobytes()
            target[offset + 4:offset + 4 + len(payload)] = encoded
            count += vertices
        offset = (offset + 4 + len(payload) + 3) & ~3
    if offset != len(stream) or not count:
        raise ValueError("Incomplete or empty number UV stream")
    return bytes(target)


def scene_streams(data: bytes, system: int):
    root = relative(data, 20, system)
    materials = relative(data, root + 32, system)
    material_count = struct.unpack_from("<I", data, root + 28)[0]
    meshes = relative(data, root + 48, system)
    for index in range(struct.unpack_from("<I", data, root + 44)[0]):
        mesh = meshes + index * 112
        parts = relative(data, mesh + 108, system)
        for part in range(struct.unpack_from("<I", data, mesh + 104)[0]):
            record = parts + part * 24
            size, material = struct.unpack_from("<II", data, record + 4)
            if material >= material_count:
                raise ValueError("Number scene material index outside table")
            name = text(data, relative(data, materials + material * 96 + 88, system), system)
            start = relative(data, record, system)
            if not size or start + size > system:
                raise ValueError("Number vertex stream outside system data")
            yield name, start, data[start:start + size]


def read_scene(stream: BinaryIO, entries: dict, asset: str, name: str, chunk: int):
    offset, package = read_asset(stream, entries, asset)
    if chunk + 32 > len(package):
        raise ValueError(f"{asset}: truncated number scene header")
    fields = struct.unpack_from("<4s7I", package, chunk)
    kind, stored, system, video, marker, scratch, *_ = fields
    if kind != b"SCNE" or marker != 0xFEEDBEEF or chunk + 32 + stored > len(package):
        raise ValueError(f"{asset}: unsupported number scene")
    body = package[chunk + 32:chunk + 32 + stored]
    original = decode(body, system + video, collect_tokens=False)[0]
    if object_name(original, system) != name or digest(original) != SCENE_HASHES[name]:
        raise ValueError(f"{asset}: pristine {name} number scene fingerprint differs")
    return offset + chunk + 32, body, original, system, scratch


def scene_edits(stream: BinaryIO, entries: dict, variants: dict[int, Variant]) -> list:
    changed = {i for i, settings in variants.items() if settings != IDENTITY}
    edits = []
    if not changed:
        return edits
    for asset, scene, chunk in SCENES:
        offset, body, original, system, scratch = read_scene(stream, entries, asset, scene, chunk)
        target = bytearray(original)
        expected = ({f"{side}_{name}{'_mat' if i == 0 else ''}"
                     for i, name in enumerate(MATERIALS) for side in ("a", "h")}
                    if scene == "teamselect_jerseys" else set(MATERIALS))
        found = set()
        for name, start, vertex_stream in scene_streams(original, system):
            if name not in expected:
                continue
            if name in found:
                raise ValueError(f"{asset}: duplicate front-number stream {name}")
            found.add(name)
            material = name[2:].removesuffix("_mat") if scene == "teamselect_jerseys" else name
            variant = MATERIALS.index(material)
            if variant in changed:
                updated = change_uv(vertex_stream, variants[variant])
                target[start:start + len(updated)] = updated
        if found != expected:
            raise ValueError(f"{asset}: incomplete front-number material set")
        if target[system:] != original[system:]:
            raise ValueError(f"{asset}: number edit changed embedded texture data")
        if target != original:
            edits.append((offset, body, original, bytes(target), scratch,
                          {"asset": asset, "scene": scene, "compressed": True, "modifier": "jersey_numbers"}))
    return edits


def uniform_data(package: bytes) -> tuple[int, bytes, int]:
    cursor, result = 0, None
    while cursor < len(package):
        if cursor + 32 > len(package):
            raise ValueError("Truncated uniform-data header")
        kind, stored, system, video, marker, *_ = struct.unpack_from("<4s7I", package, cursor)
        end = cursor + 32 + stored
        if not stored or end > len(package):
            raise ValueError("Invalid uniform-data resource boundary")
        if kind == b"UnAD":
            body = package[cursor + 32:end]
            if (stored != 80 or system or video or marker == 0xFEEDBEEF
                    or object_name(body, len(body)) != "unidata" or result is not None):
                raise ValueError("Unsupported uniform-data resource")
            payload = relative(body, 20, len(body))
            if payload != 0x30:
                raise ValueError("Unsupported uniform-data payload offset")
            variant = struct.unpack_from("<I", body, payload + 8)[0]
            if variant not in range(9):
                raise ValueError("Uniform has an unsupported front-number variant")
            result = cursor + 32, body, variant
        cursor = end
    if result is None:
        raise ValueError("Missing uniform front-number selector")
    return result


def team_ids() -> dict[int, int]:
    from texture_iso_workspace import team_ids as native_ids
    return {slot: team for team, slot in native_ids().items()}


def prepare(stream: BinaryIO, controls: dict, *, texture_edits: list | None = None,
            repack_archive: bool = False) -> tuple[list, dict]:
    variants = load_variants()
    selected = [(int(path.parts[0]), side, settings["number_variant"])
                for path, config in controls.items() for side, settings in config["uniforms"].items()
                if "number_variant" in settings]
    if any(side not in ("home", "away") for _, side, _ in selected):
        raise ValueError("number_variant selects home/away defaults; alternate slots inherit their donor")
    edits, selectors = [], []
    if selected or any(settings != IDENTITY for settings in variants.values()):
        entries = read_archive(stream)
        edits = scene_edits(stream, entries, variants)
        ids = team_ids()
        for slot, side, variant in selected:
            if type(variant) is not int or variant not in range(9):
                raise ValueError(f"Slot {slot} {side}: number_variant must be an integer in 0..8")
            asset_name = f"u{'h' if side == 'home' else 'a'}{ids[slot]:03}.iff"
            paired = []
            for asset in (asset_name, "sel" + asset_name):
                offset, package = read_asset(stream, entries, asset)
                local, body, before = uniform_data(package)
                target = bytearray(body)
                struct.pack_into("<I", target, 0x38, variant)
                paired.append(before)
                if target != body:
                    edits.append((offset + local, body, body, bytes(target), 0,
                                  {"asset": asset, "compressed": False, "modifier": "jersey_numbers"}))
            if paired[0] != paired[1]:
                raise ValueError(f"{asset_name}: game and preview front-number selectors disagree")
            selectors.append({"slot": slot, "side": side, "original": paired[0], "variant": variant})
    patches = []
    if texture_edits is not None:
        texture_edits.extend(edits)
    else:
        for offset, body, _, target, scratch, info in edits:
            if info["compressed"]:
                rebuilt, required = recompress(body, target)
                scratch = max(scratch, required)
                validate_inplace(rebuilt, target, scratch)
                stream.seek(offset - 32)
                header = stream.read(32)
                fields = list(struct.unpack("<4s7I", header))
                if not repack_archive and (len(rebuilt) != len(body) or scratch != fields[5]):
                    raise ValueError("Number variants require archive repacking; use the native build workflow")
                fields[1], fields[5] = len(rebuilt), scratch
                patches.append((offset - 32, header + body, struct.pack("<4s7I", *fields) + rebuilt))
            else:
                patches.append((offset, body, target))
    return patches, {"config": str(CONFIG), "variants": variants, "selectors": selectors,
                     "changed_resources": len(edits), "lods": ["hi_body", "low_body"],
                     "scope": "Nine shared front-number UV profiles; rear numbers and lettering untouched"}
