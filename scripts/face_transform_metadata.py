"""Decode native face transform-group bindings without interpreting bone names."""
import struct
from dataclasses import dataclass

from inspect_created_hair import vif_commands_at
from inspect_created_hair_surfaces import textured_surface_sources


@dataclass(frozen=True)
class Blend:
    matrix: int
    accumulated: int
    incoming: int


@dataclass(frozen=True)
class Binding:
    matrix: int
    blends: tuple[Blend, ...]


def source_bindings(stream: bytes) -> dict[int, Binding]:
    result = {}
    group = None
    for op, count, immediate, payload, offset in vif_commands_at(stream):
        if op == 0x6d and immediate in (0x4127, 0x41dd):
            if group is not None:
                raise ValueError("Unfinished transform batch")
            words = struct.unpack("<" + "H" * (len(payload) // 2), payload)
            if len(words) < 12:
                raise ValueError("Short transform batch header")
            end = (words[6] - (immediate & 0x3ff)) * 4
            if end < 12 or end > len(words):
                raise ValueError("Invalid transform record extent")
            cursor = 8
            bindings = {}
            while cursor < end:
                matrix, address, vertices, mixes = words[cursor:cursor + 4]
                cursor += 4
                if not vertices or cursor + mixes * 4 > end:
                    raise ValueError("Invalid transform record")
                blends = []
                for _ in range(mixes):
                    source, accumulated, incoming, reserved = words[cursor:cursor + 4]
                    cursor += 4
                    if accumulated > 32768 or incoming > 32768 or reserved:
                        raise ValueError("Unsupported transform blend record")
                    blends.append(Blend(source, accumulated, incoming))
                binding = Binding(matrix, tuple(blends))
                for address in range(address, address + vertices * 3, 3):
                    if address in bindings:
                        raise ValueError("Overlapping transform groups")
                    bindings[address] = binding
            if cursor != end:
                raise ValueError("Transform records exceed metadata")
            group = {"bindings": bindings}
        elif group is not None and op == 0x65:
            if "uv_base" in group:
                raise ValueError("Duplicate transform UV packet")
            group["uv_base"], group["uv_count"] = immediate & 0x3ff, count
        elif group is not None and op == 0x6d:
            if ("uv_base" not in group or count != group["uv_count"]
                    or (immediate & 0x3ff) != group["uv_base"] + 2):
                raise ValueError("Unexpected transform vertex packet")
            addresses = [group["uv_base"] + i * 3 for i in range(count)]
            if set(addresses) != set(group["bindings"]):
                raise ValueError("Transform groups do not cover the fresh vertex packet")
            for index, address in enumerate(addresses):
                result[offset + index * 8] = group["bindings"][address]
            group = None
    if group is not None or not result:
        raise ValueError("Unfinished or empty transform stream")
    return result


def slot_bindings(stream: bytes) -> list[Binding]:
    _, _, _, sources = textured_surface_sources(stream)
    bindings = source_bindings(stream)
    try:
        return [bindings[source] for source in sources]
    except KeyError as error:
        raise ValueError(f"No transform binding for position source {error.args[0]:#x}") from error
