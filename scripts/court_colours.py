"""Arena-specific, fixed-span court recolouring using verified SCNE source offsets."""
import json
import struct
from pathlib import Path
from typing import BinaryIO

from court_midrange import KEY_MATERIAL, OVERLAYS, SLOT as OVERLAY_SLOT
from lettering_colours import parse_hex
from patch_lettering_iso import digest
from patch_preview_lettering_iso import SOURCE_SHA256
from vc_lz import decode, rebuild_tail

CATALOGUE = Path(__file__).resolve().parents[1] / "data" / "texture_map" / "court_sources.json"
# Slot 024 draws its lighter midrange as textured paint part 0 (material 16) over the hardwood.
MIDRANGE_ALPHA_SLOT, MIDRANGE_ALPHA_MATERIAL = 24, 16
# Material word +0x30 (relative to RGBA at +0x48): fixed opaque blend vs. source-alpha blend.
BLEND_FROM_RGBA, OPAQUE_BLEND, ALPHA_BLEND = -0x18, 0x80A8, 0x44


def source_catalogue() -> dict:
    value = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    if (value["schema"] != 1 or value["source_iso_sha256"] != SOURCE_SHA256
            or [arena["slot"] for arena in value["arenas"]] != list(range(30))):
        raise ValueError("Court catalogue must match the pristine ISO and all thirty slots")
    return value


def profile(arena: dict) -> dict:
    floor = arena["untextured_floor_material_indices"]
    primary = floor[:1]
    # Additional authored colour bands share primary; neutral wood-overlay materials stay untouched.
    primary += [index for index in floor[1:]
                if max(arena["materials"][index]["rgba"][:3]) -
                min(arena["materials"][index]["rgba"][:3]) > 8]
    secondary = [part["material_index"] for part in arena["plain_paint_parts"]
                 if part["material_index"] not in primary]
    if arena["slot"] == 22:
        primary, secondary = [2], [3]
    return {"primary_materials": sorted(set(primary)), "secondary_materials": sorted(set(secondary)),
            "linked_regions": arena["shared_floor_paint_material_indices"],
            "primary_role": "Apron and linked paint" if arena["slot"] == 22 else "Apron / outer colour bands",
            "secondary_role": "Dark floor/key regions" if arena["slot"] == 22 else "Zone and filled circles",
            "line_mode": "material_tint" if arena["slot"] == 9 else "palette_replace",
            "flatten_zone_vertices": arena["slot"] != 9,
            "opaque_zone_materials": sorted({part["material_index"] for part in arena["plain_paint_parts"]})
            if arena["slot"] != 9 else [],
            "compression": "Fixed span; choose another colour combination if refused"}


def default_controls(arena: dict) -> dict:
    roles = profile(arena)
    primary = arena["materials"][roles["primary_materials"][0]]["rgba"][:3] if roles["primary_materials"] else [5, 129, 141]
    secondary = arena["materials"][roles["secondary_materials"][0]]["rgba"][:3] if roles["secondary_materials"] else primary
    return {"mode": "original", "primary": "#" + bytes(primary).hex().upper(),
            "secondary": "#" + bytes(secondary).hex().upper(), "lines": "#FFFFFF"}


def recolour(source: bytes, arena: dict, controls: dict) -> tuple[bytes, dict]:
    roles = profile(arena)
    transparent = {field for field in ("primary", "secondary") if controls[field] == "alpha"}
    alpha_profiles = {
        16: {"asset": "s016.iff", "primary": [12], "secondary": [11],
             "supported": {"primary", "secondary"},
             "aprons": [(0x1A6D0, 12, 14), (0x1A6E8, 13, 14)]},
        18: {"asset": "s018.iff", "primary": [0], "secondary": [17],
             "supported": {"primary", "secondary"}, "aprons": [(0x1050, 0, 2)]},
        24: {"asset": "s024.iff", "primary": [0, 2], "secondary": [17, 18],
             "supported": {"primary", "secondary"},
             "aprons": [(0x1110, 0, 3), (0x1128, 1, 3), (0x1140, 2, 3)]},
        29: {"asset": "s002.iff", "primary": [0], "secondary": [16],
             "supported": {"primary", "secondary"},
             "aprons": [(0xFD0, 0, 2), (0xFE8, 1, 2)]},
    }
    alpha_profile = alpha_profiles.get(arena["slot"])
    paint = "paint" in controls
    if paint:
        if (arena["slot"] != OVERLAY_SLOT or digest(source) != arena["decoded_sha256"]
                or [part["material_index"] for part in arena["plain_paint_parts"]] != [KEY_MATERIAL]):
            raise ValueError(f"Slot {arena['slot']:03}: court.paint requires the verified original slot "
                             f"{OVERLAY_SLOT:03} key layout")
        # The floor overlay supplies the key colour; hide the stock key part above it.
        roles["secondary_materials"] = [index for index in roles["secondary_materials"] if index != KEY_MATERIAL]
        roles["opaque_zone_materials"] = []
        roles["hidden_key_materials"] = [KEY_MATERIAL]
    if controls.get("midrange") == "alpha":
        rgba = arena["materials"][MIDRANGE_ALPHA_MATERIAL]["rgba_offset"] if len(
            arena["materials"]) > MIDRANGE_ALPHA_MATERIAL else 0
        if (arena["slot"] != MIDRANGE_ALPHA_SLOT or digest(source) != arena["decoded_sha256"]
                or source[rgba:rgba + 4] != b"\xff" * 4
                or struct.unpack_from("<I", source, rgba + BLEND_FROM_RGBA)[0] != OPAQUE_BLEND):
            raise ValueError(f"Slot {arena['slot']:03}: court.midrange=alpha requires the verified original "
                             f"slot {MIDRANGE_ALPHA_SLOT:03} midrange material")
        roles["hidden_midrange_materials"] = [MIDRANGE_ALPHA_MATERIAL]
    hidden = roles.get("hidden_key_materials", []) + roles.get("hidden_midrange_materials", [])
    if transparent and (alpha_profile is None or arena["asset"] != alpha_profile["asset"]
                        or not transparent <= alpha_profile["supported"]):
        raise ValueError(f"Slot {arena['slot']:03}: court alpha is not supported for {', '.join(sorted(transparent))}")

    def hide(target: bytearray) -> None:
        for index in hidden:
            target[arena["materials"][index]["rgba_offset"] + 3] = 0
        for index in roles.get("hidden_midrange_materials", []):
            # Opaque materials ignore alpha; switch to the overlays' source-alpha blend.
            struct.pack_into("<I", target, arena["materials"][index]["rgba_offset"] + BLEND_FROM_RGBA, ALPHA_BLEND)

    if controls["mode"] == "original":
        if not hidden:
            return source, roles
        target = bytearray(source)
        hide(target)
        return bytes(target), roles
    if controls["mode"] != "recolour":
        raise ValueError("Unsupported court mode")
    if transparent and (digest(source) != arena["decoded_sha256"]
                        or roles["primary_materials"] != alpha_profile["primary"]
                        or roles["secondary_materials"] != alpha_profile["secondary"]
                        or arena["shared_floor_paint_material_indices"]
                        or arena["filled_circle_masks"] or arena["indexed_apron"]):
        raise ValueError(f"Slot {arena['slot']:03}: court alpha requires the verified original floor layout")
    colours = {field: bytes(parse_hex(controls[field])) for field in ("primary", "secondary", "lines")
               if field not in transparent}
    target = bytearray(source)
    allowed = set()

    def change(offset: int, value: bytes) -> None:
        if offset < 0 or offset + len(value) > len(source):
            raise ValueError("Court edit offset is outside the decoded scene")
        allowed.update(range(offset, offset + len(value)))
        target[offset:offset + len(value)] = value

    material_colours = {}

    def material(index: int, colour: bytes) -> None:
        if index in material_colours and material_colours[index] != colour:
            raise ValueError(f"Conflicting court roles for material {index}")
        material_colours[index] = colour

    for role in ("primary", "secondary"):
        if role not in transparent:
            for index in roles[f"{role}_materials"]:
                material(index, colours[role])
    if "primary" in transparent:
        # The apron is a base, not an overlay; use this arena's hardwood material.
        for offset, expected, hardwood in alpha_profile["aprons"]:
            if struct.unpack_from("<I", source, offset)[0] != expected:
                raise ValueError(f"Slot {arena['slot']:03}: unexpected apron material")
            change(offset, struct.pack("<I", hardwood))
    if "secondary" in transparent:
        for index in alpha_profile["secondary"]:
            change(arena["materials"][index]["rgba_offset"] + 3, b"\0")
    masks = arena["line_masks"] + arena["filled_circle_masks"]
    if {mask["descriptor_offset"] for mask in arena["line_masks"]} & {
            mask["descriptor_offset"] for mask in arena["filled_circle_masks"]}:
        raise ValueError("Court texture assigned to both lines and filled paint")
    for role, textures in (("lines", arena["line_masks"]), ("secondary", arena["filled_circle_masks"])):
        for texture in textures:
            tint = role == "lines" and roles["line_mode"] == "material_tint"
            if not tint:
                for offset in texture["palette_logical_entry_offsets"]:
                    if source[offset + 3]:
                        change(offset, colours[role])
            for index in texture["material_indices"]:
                material(index, colours[role] if tint else b"\xff\xff\xff")
    vertex_profile = {
        13: ("s013.iff", [
            ("line_masks", 0x16DC8, 16, 0x9C, 0xC210),
            # The filled halves share texture/UVs; match the adjacent half's tint.
            ("filled_circle_masks", 0x1C7E4, 2, 0x138, 0xC1AE)]),
        16: ("s016.iff", [
            ("line_masks", 0x162C8, 64, 0x9C, 0xC210),
            ("line_masks", 0x1A000, 2, 0x9C, 0xC210)]),
    }.get(arena["slot"])
    if vertex_profile is not None:
        asset, entries = vertex_profile
        spans = [span[1:] for span in entries if arena[span[0]]]
        if spans and (arena["asset"] != asset or digest(source) != arena["decoded_sha256"]):
            raise ValueError(f"Slot {arena['slot']:03}: court recolouring requires the verified original floor layout")
        # Black V4-5 modulation defeats palette recolouring; keep GS alpha 128.
        for start, count, stride, modulation in spans:
            for index in range(count):
                offset = start + index * stride
                if source[offset:offset + 8] != struct.pack("<H", 0x8000) * 4:
                    raise ValueError(f"Slot {arena['slot']:03}: unexpected court vertex colours")
                change(offset, struct.pack("<H", modulation) * 4)
    for part in arena["plain_paint_parts"]:
        if not roles["flatten_zone_vertices"] or "secondary" in transparent or hidden:
            continue
        for stream in part["colour_streams"]:
            if stream["format"] == "V4-8":
                neutral = bytes((128, 128, 128, 128))
            elif stream["format"] == "V4-5":
                neutral = struct.pack("<H", 0xC210)
            else:
                raise ValueError(f"Unsupported vertex colour format {stream['format']}")
            change(stream["data_offset"], neutral * stream["count"])
    for apron in arena["indexed_apron"]:
        for index, weight in enumerate(apron["white_border_weights"]):
            if not -0.01 <= weight <= 1.01:
                raise ValueError("Hornets palette interpolation exceeds quantization tolerance")
            weight = min(1.0, max(0.0, weight))
            colour = bytes(round((1 - weight) * a + weight * b)
                           for a, b in zip(colours["primary"], colours["lines"]))
            change(apron["palette_offset"] + index * 4, colour)
        material(apron["material_index"], b"\xff\xff\xff")
    for index, colour in material_colours.items():
        change(arena["materials"][index]["rgba_offset"], colour)
    for index in roles["opaque_zone_materials"]:
        if "secondary" not in transparent:
            change(arena["materials"][index]["rgba_offset"] + 3, b"\xff")
    for index in hidden:
        change(arena["materials"][index]["rgba_offset"] + 3, b"\0")
    for index in roles.get("hidden_midrange_materials", []):
        change(arena["materials"][index]["rgba_offset"] + BLEND_FROM_RGBA, struct.pack("<I", ALPHA_BLEND))
    for entry in arena["materials"]:
        offset = entry["rgba_offset"] + 3
        expected_alpha = (0 if entry["index"] in hidden else
                          0 if "secondary" in transparent and entry["index"] in alpha_profile["secondary"] else
                          255 if "secondary" not in transparent and entry["index"] in roles["opaque_zone_materials"]
                          else source[offset])
        if target[offset] != expected_alpha:
            raise ValueError("Court material alpha changed")
    for texture in masks:
        if any(source[offset + 3] != target[offset + 3] for offset in texture["palette_logical_entry_offsets"]):
            raise ValueError("Court mask alpha changed")
    if any(a != b and offset not in allowed for offset, (a, b) in enumerate(zip(source, target))):
        raise ValueError("Unrequested court bytes changed")
    return bytes(target), roles


def decoded_edits(stream: BinaryIO, workspace: Path) -> list[tuple]:
    from team_palettes import load
    edits = []
    for arena in source_catalogue()["arenas"]:
        config = load(workspace, arena["slot"])["court"]
        overlays = {field: config[field] for field in OVERLAYS if config.get(field, "alpha") != "alpha"}
        if config["mode"] == "original" and not overlays and "midrange" not in config:
            continue
        offset = arena["asset_offset"] + arena["chunk_offset"]
        stream.seek(offset)
        header = stream.read(32)
        if len(header) != 32:
            raise ValueError("Truncated court header")
        kind, stored, system, video, sentinel, scratch, _, _ = struct.unpack("<4s7I", header)
        if (kind != b"SCNE" or sentinel != 0xFEEDBEEF or
                (stored, system, video, scratch) != tuple(arena[field] for field in ("stored", "system", "video", "scratch"))):
            raise ValueError(f"{arena['asset']}: court header differs from inventory")
        body = stream.read(stored)
        if digest(body) != arena["stored_sha256"]:
            raise ValueError(f"{arena['asset']}: compressed court fingerprint differs")
        decoded = decode(body, system + video)[0]
        if digest(decoded) != arena["decoded_sha256"]:
            raise ValueError(f"{arena['asset']}: decoded court fingerprint differs")
        target, roles = recolour(decoded, arena, config)
        changed = [i for i, (a, b) in enumerate(zip(decoded, target)) if a != b]
        if not changed and not overlays:
            continue
        report = {"nba_slot": arena["slot"], "asset": arena["asset"], "settings": config,
                  "profile": roles, "changed_bytes": len(changed), "stored": stored, "scratch": scratch,
                  "original_sha256": digest(body), "offset": offset + 32, "size": stored}
        if overlays:
            # Applied by texture_iso_workspace.prepare after all same-length edits.
            report["scene_growth"] = {"overlays": overlays, "system": system}
        edits.append((offset + 32, body, decoded, target, scratch, report))
    return edits


def prepare(stream: BinaryIO, workspace: Path) -> tuple[list[tuple[int, bytes, bytes]], list[dict]]:
    patches, reports = [], []
    for offset, body, decoded, target, scratch, report in decoded_edits(stream, workspace):
        if "scene_growth" in report:
            fields = "/".join(f"court.{field}" for field in report["scene_growth"]["overlays"])
            raise ValueError(f"Slot {report['nba_slot']:03} {fields} adds scene data and requires "
                             "the season ISO archive-repacking path; no ISO was published.")
        first = next(index for index, (a, b) in enumerate(zip(decoded, target)) if a != b)
        try:
            rebuilt = rebuild_tail(body, len(decoded), target[first:], scratch)
        except ValueError as error:
            raise ValueError(f"Slot {report['nba_slot']:03} {report['asset']} court: {error}. "
                             "Try different colours or court.mode=original; no ISO was published.") from error
        verified, _, used = decode(rebuilt, len(decoded))
        if verified != target or len(rebuilt) != len(body):
            raise ValueError("Court rebuild failed exact fixed-span verification")
        patches.append((offset, body, rebuilt))
        reports.append({**report, "used": used, "patched_sha256": digest(rebuilt)})
    return patches, reports
