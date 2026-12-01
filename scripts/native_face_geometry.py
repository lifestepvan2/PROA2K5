"""Experimental position-only NBA head editing; not validated for game use."""
import operator
import struct

from face_transform_metadata import slot_bindings
from inspect_created_hair_surfaces import textured_surface_sources
from preview_player_head import scene_streams
from texture_catalogue import object_name
from vc_lz import decode, recompress, validate_inplace


def replace_positions(stream: bytes, positions: list[tuple[int, int, int]]) -> bytes:
    original, uvs, triangles, sources = textured_surface_sources(stream)
    bindings = slot_bindings(stream)
    if len(positions) != len(original):
        raise ValueError(f"Expected {len(original)} output positions, got {len(positions)}")
    by_source = {}
    for source, position in zip(sources, positions):
        if len(position) != 3 or any(isinstance(value, bool) for value in position):
            raise ValueError("Each packed position must contain three integers")
        try:
            point = tuple(operator.index(value) for value in position)
        except TypeError as error:
            raise ValueError("Each packed position must contain three integers") from error
        if any(value < 0 or value > 65535 for value in point):
            raise ValueError("Packed position is outside 0..65535")
        if source in by_source and by_source[source] != point:
            raise ValueError(f"Conflicting output positions for shared source {source:#x}")
        by_source[source] = point
    result = bytearray(stream)
    for source, point in by_source.items():
        struct.pack_into("<3H", result, source, *point)
    result = bytes(result)
    actual, actual_uvs, actual_triangles, actual_sources = textured_surface_sources(result)
    if (actual != [tuple(p) for p in positions] or actual_uvs != uvs
            or actual_triangles != triangles or actual_sources != sources
            or slot_bindings(result) != bindings):
        raise ValueError("Position-only mesh readback failed")
    return result


def replace_scene_positions(data: bytes, system: int, scene_name: str,
                            positions: list[tuple[int, int, int]]) -> bytes:
    if scene_name not in ("hihead", "lohead") or object_name(data, system) != scene_name:
        raise ValueError("Expected the requested individual high or low head scene")
    face = [(start, size) for name, start, size in scene_streams(data, system) if name == "face"]
    if len(face) != 1:
        raise ValueError("Expected one face stream")
    start, size = face[0]
    stream = replace_positions(data[start:start + size], positions)
    return data[:start] + stream + data[start + size:]


def replace_asset_positions(asset: bytes, scene_name: str,
                            positions: list[tuple[int, int, int]]) -> tuple[bytes, dict]:
    if scene_name not in ("hihead", "lohead"):
        raise ValueError("Only individual hihead and lohead scenes are supported")
    matches = []
    offset = 0
    while offset < len(asset):
        if offset + 32 > len(asset):
            raise ValueError("Truncated player resource header")
        kind, stored, system, video, marker, scratch, _, _ = struct.unpack_from("<4s7I", asset, offset)
        end = offset + 32 + stored
        if not stored or end > len(asset):
            raise ValueError("Invalid player resource extent")
        if kind == b"SCNE":
            if marker != 0xFEEDBEEF:
                raise ValueError("Unsupported uncompressed player scene")
            body = asset[offset + 32:end]
            decoded = decode(body, system + video, collect_tokens=False)[0]
            if object_name(decoded, system) == scene_name:
                matches.append((offset, end, body, decoded, system, scratch))
        offset = end
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one individual {scene_name} scene, found {len(matches)}")
    start, end, body, original, system, scratch = matches[0]
    target = replace_scene_positions(original, system, scene_name, positions)
    if target == original:
        return asset, {"scene": scene_name, "changed": False}
    encoded, required = recompress(body, target)
    new_scratch = max(scratch, required)
    validate_inplace(encoded, target, new_scratch)
    if decode(encoded, len(target), collect_tokens=False)[0] != target:
        raise ValueError("Modified scene failed compressed readback")
    header = bytearray(asset[start:start + 32])
    struct.pack_into("<I", header, 4, len(encoded))
    struct.pack_into("<I", header, 20, new_scratch)
    result = asset[:start] + bytes(header) + encoded + asset[end:]
    return result, {"scene": scene_name, "changed": True,
                    "old_stored_bytes": len(body), "new_stored_bytes": len(encoded),
                    "old_scratch_bytes": scratch, "new_scratch_bytes": new_scratch,
                    "asset_size_delta": len(result) - len(asset)}
