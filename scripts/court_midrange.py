"""Optional slot-025 midrange and key paint appended to the arena SCNE system area.

No stock material isolates the floor between the three-point line and the
key, and the stock key material is an alpha hack drawn over hardwood. Each
overlay therefore adds an untextured floor-pass part to the floor mesh. Its
boundaries run along painted line centres, which hide the seams. The new
material, part table and VIF stream are appended after the existing system
data. Video data shifts by a multiple of 128 bytes; descriptors address video
relative to its start.
"""
import math
import struct

from patch_lettering_iso import digest

SLOT = 25
ASSET = "s025.iff"
DECODED_SHA256 = "60acf6fabfb08b95eaa2a9b8970c90a46d62c8eee602d683e6df7f2a3a037ae4"
SYSTEM = 0x1F2F0
ROOT = 0x40
MATERIALS, MATERIAL_COUNT, MATERIAL_SIZE = 0x630, 17, 0x60
APRON_MATERIAL = 9
MESH = 0xD00
PARTS, PART_COUNT, PART_SIZE = 0xAAB0, 3, 24
PART_FIELD = -145
NEUTRAL = 0xC210
MAX_BATCH = 56
MAX_ROW = 130.0
MAX_SAGITTA = 0.75
OVERLAYS = ("midrange", "paint")
KEY_MATERIAL = 15
PREFIX = bytes.fromhex("27010003b60000022540016c0000803f000000000000000000e00000")

# Painted line centres fitted from the pristine lines1/lines2 strips (U=0.5).
ARC_Z, ARC_R, CORNER_X, FREE_THROW_Z = 1274.54, 721.83, 666.5, 851.215
HALVES = ({"sign": 1, "baseline": 1437.83, "lane": (-246.6, 241.9)},
          {"sign": -1, "baseline": 1437.53, "lane": (-241.9, 246.6)})


def relative(data: bytes, field: int) -> int:
    value = struct.unpack_from("<i", data, field)[0]
    if not value & 1:
        raise ValueError("Expected a tagged relative SCNE pointer")
    return field + value - 1


def pointer(field: int, target: int) -> bytes:
    return struct.pack("<i", target - field + 1)


def arc_z(x: float) -> float:
    return ARC_Z - math.sqrt(ARC_R * ARC_R - x * x)


def columns(lane: tuple[float, float]) -> list[float]:
    limit = math.asin(CORNER_X / ARC_R)
    step = 2 * math.acos(1 - MAX_SAGITTA / ARC_R)
    count = math.ceil(2 * limit / step)
    edges = {round(ARC_R * math.sin(-limit + 2 * limit * index / count), 4) for index in range(count + 1)}
    edges.update(lane)
    return sorted(edges)


def edge(x: float, bottom: float, top: float, levels: list[float]) -> list[tuple[float, float]]:
    return [(x, bottom)] + [(x, level) for level in levels if bottom + 1 < level < top - 1] + [(x, top)]


def winding(a: tuple, b: tuple, c: tuple, odd: bool) -> float:
    if odd:
        a, b = b, a
    return (b[1] - a[1]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[1] - a[1])


def strip(left: list[tuple], right: list[tuple]) -> list[tuple[float, float]]:
    """Zip two edges sharing vertices with neighbouring columns (no T-junction cracks)."""
    sequence, i, j, last = [left[0], right[0]], 0, 0, "right"
    while i < len(left) - 1 or j < len(right) - 1:
        if j == len(right) - 1 or (i < len(left) - 1 and left[i + 1][1] <= right[j + 1][1]):
            i, side, vertex, other = i + 1, "left", left[i + 1], right[j]
        else:
            j, side, vertex, other = j + 1, "right", right[j + 1], left[i]
        if side == last:
            # Re-emit the opposite edge vertex; strips can only fan through a repeat.
            sequence.append(other)
        if winding(sequence[-2], sequence[-1], vertex, len(sequence) % 2 == 1) >= 0:
            raise ValueError("Court overlay strip does not match native floor winding")
        sequence.append(vertex)
        last = side
    return sequence


def regions(kind: str = "midrange") -> list[list[tuple[float, float, float]]]:
    """Return one 3D strip per column for both halves (Y=0, native coplanar floor).

    Midrange spans arc to baseline outside the lane and arc to free-throw line
    inside it; paint spans free-throw line to baseline inside the lane. Both
    share the same vertex grid, so their common edges have no T-junctions.
    """
    if kind not in OVERLAYS:
        raise ValueError(f"Unknown court overlay {kind}")
    strips = []
    for half in HALVES:
        lane = half["lane"] if half["sign"] > 0 else tuple(-x for x in reversed(half["lane"]))
        xs = columns(lane)
        top_levels = []
        for low, high in ((arc_z(0), FREE_THROW_Z), (FREE_THROW_Z, half["baseline"])):
            count = math.ceil((high - low) / MAX_ROW)
            top_levels += [low + (high - low) * index / count for index in range(1, count)]
        levels = sorted(top_levels + [FREE_THROW_Z])
        for left, right in zip(xs, xs[1:]):
            key = lane[0] <= (left + right) / 2 <= lane[1]
            if kind == "paint":
                if not key:
                    continue
                bottom, top = (lambda x: FREE_THROW_Z), half["baseline"]
            else:
                bottom, top = arc_z, FREE_THROW_Z if key else half["baseline"]
            sequence = strip(edge(left, bottom(left), top, levels), edge(right, bottom(right), top, levels))
            if half["sign"] < 0:
                # Mirroring Z reverses winding; a leading repeat shifts strip parity back.
                sequence = [sequence[0]] + sequence
            strips.append([(x, 0.0, z * half["sign"]) for x, z in sequence])
    return strips


def batch_stream(strips: list[list[tuple[float, float, float]]]) -> bytes:
    """Encode strips with the native floor microprogram framing (verified on s025 mesh 1)."""
    body = bytearray(PREFIX)
    for index, positions in enumerate(strips):
        count = len(positions)
        if not 3 <= count <= MAX_BATCH:
            raise ValueError("Court overlay strip exceeds the native VU batch size")
        buffer = index % 2
        base, header, cycle = (0x4127, 0x293, 0x12A) if not buffer else (0x41DD, 0x349, 0x1E0)
        body += struct.pack("<I12H", 0x6D030000 | base, 1, 0, 0, 0, 0x8000 | count,
                            header, cycle, 0, 0x47, cycle, count, 0)
        body += struct.pack("<II", 0x01000103, 0x6F000000 | count << 16 | base + 4)
        colours = struct.pack(f"<{count}H", *[NEUTRAL] * count)
        body += colours + bytes(-len(colours) % 4)
        body += struct.pack("<I", 0x64000000 | count << 16 | base + 3) + bytes(8 * count)
        body += struct.pack("<I", 0x6C000000 | count << 16 | base + 5)
        for vertex, position in enumerate(positions):
            body += struct.pack("<3fI", *position, header + 1 + 3 * vertex)
        body += struct.pack("<II", 0x14000000 if index == 0 else 0x17000000, 0x01000101)
    size = len(body) + 8
    return struct.pack("<II", 0x60000000 | -(-(size - 16) // 16), 0) + bytes(body)


def grow(source: bytes, target: bytes, system: int, overlays: dict[str, bytes]) -> bytes:
    """Append the requested overlays after all same-length colour/texture edits."""
    if digest(source) != DECODED_SHA256 or system != SYSTEM or len(target) != len(source):
        raise ValueError("Slot 025 court overlays require the verified original s025 floor scene")
    kinds = [kind for kind in OVERLAYS if kind in overlays]
    if not kinds or set(overlays) - set(kinds) or any(len(overlays[kind]) != 3 for kind in kinds):
        raise ValueError("Court overlays must be midrange and/or paint RGB colours")
    for start, end in ((ROOT, ROOT + 64), (MESH, MESH + 112), (PARTS, PARTS + PART_COUNT * PART_SIZE)):
        if target[start:end] != source[start:end]:
            raise ValueError("Slot 025 court overlays: scene structure was edited before growth")
    if (relative(target, ROOT + 32) != MATERIALS
            or struct.unpack_from("<I", target, ROOT + 28)[0] != MATERIAL_COUNT
            or relative(target, MESH + 0x6C) != PARTS
            or relative(target, MESH + 0x5C) != PARTS + PART_COUNT * PART_SIZE
            or struct.unpack_from("<I", target, MESH + 0x68)[0] != PART_COUNT
            or [struct.unpack_from("<I", target, PARTS + PART_SIZE * index + 8)[0]
                for index in range(PART_COUNT)] != [8, APRON_MATERIAL, 10]
            or struct.unpack_from("<i", target, PARTS + PART_SIZE + 16)[0] != PART_FIELD
            or struct.unpack_from("<I", target, MATERIALS + APRON_MATERIAL * MATERIAL_SIZE + 0x4C)[0]):
        raise ValueError("Slot 025 court overlays: unexpected floor mesh layout")
    data = bytearray(target[:system])
    data += bytes(-len(data) % 0x40)
    materials = len(data)
    for index in range(MATERIAL_COUNT + len(kinds)):
        old = MATERIALS + MATERIAL_SIZE * (APRON_MATERIAL if index >= MATERIAL_COUNT else index)
        new = materials + MATERIAL_SIZE * index
        record = bytearray(target[old:old + MATERIAL_SIZE])
        for field in (0x4C, 0x58):
            if struct.unpack_from("<I", record, field)[0]:
                record[field:field + 4] = pointer(new + field, relative(target, old + field))
        if index >= MATERIAL_COUNT:
            record[0x48:0x4C] = overlays[kinds[index - MATERIAL_COUNT]] + b"\xff"
        data += record
    table = len(data)
    data += bytes(PART_SIZE * (PART_COUNT + len(kinds)))
    data += bytes(-len(data) % 0x40)
    streams = []
    for kind in kinds:
        stream = batch_stream(regions(kind))
        streams.append((len(data), stream))
        data += stream + bytes(-len(stream) % 0x40)
    for index in range(PART_COUNT):
        old, new = PARTS + PART_SIZE * index, table + PART_SIZE * index
        data[new:new + PART_SIZE] = target[old:old + PART_SIZE]
        data[new:new + 4] = pointer(new, relative(target, old))
    for index, (stream_offset, stream) in enumerate(streams):
        new = table + PART_SIZE * (PART_COUNT + index)
        data[new:new + PART_SIZE] = pointer(new, stream_offset) + struct.pack(
            "<IIIiI", len(stream), MATERIAL_COUNT + index, 0, PART_FIELD, 0)
    data[ROOT + 28:ROOT + 32] = struct.pack("<I", MATERIAL_COUNT + len(kinds))
    data[ROOT + 32:ROOT + 36] = pointer(ROOT + 32, materials)
    data[MESH + 0x5C:MESH + 0x60] = pointer(MESH + 0x5C, table + PART_SIZE * (PART_COUNT + len(kinds)))
    data[MESH + 0x68:MESH + 0x6C] = struct.pack("<I", PART_COUNT + len(kinds))
    data[MESH + 0x6C:MESH + 0x70] = pointer(MESH + 0x6C, table)
    data += bytes(-(len(data) - system) % 128)
    return bytes(data) + target[system:]
