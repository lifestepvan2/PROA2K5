"""Publish a verified FreeDVDBoot/ESR copy using the externally installed EDP."""
import binascii
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PATCHER = Path(r"C:\Tools\ESR-Disc-Patcher")
REVISION = "010b4f961dcbe3fe7aa80f6ee5493e0118fbe178"
SECTOR = 2048
PATCH_RANGES = ((14 * SECTOR, 16 * SECTOR), (34 * SECTOR, 35 * SECTOR),
                (50 * SECTOR, 51 * SECTOR), (128 * SECTOR, 159 * SECTOR))
PAYLOADS = (
    (138 * SECTOR, 14336, "e4a41769d71989ca40b4c64a79cf8c5b6b695cb1779af71cd2978f00329f37d6"),
    (145 * SECTOR, 12288, "c26206e1e4f4405855495037eb725a9be0bb964d2d163fd712edd30e626fd3c0"),
    (151 * SECTOR, 14921, "dccbaaee464ced9bbd62f25db7c4e02b549be6f4e7705fddb5ff970ba1403fa4"),
)
DVD_STRUCTURE_SHA256 = "ea8d8ac4dbbfdad7739183e889a0341a04ef6f94d5f827251bf9e47b8b31e055"


def check_patcher(path: Path = PATCHER) -> None:
    if not (path / "src" / "edp" / "__main__.py").is_file():
        raise ValueError(f"Missing EDP patcher at {path}; install the pinned revision or use --no-boot-iso")
    try:
        revision = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], check=True,
                                  capture_output=True, text=True).stdout.strip()
        changes = subprocess.run(["git", "-C", str(path), "status", "--porcelain", "--untracked-files=no"],
                                 check=True, capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"Cannot verify EDP patcher at {path}: {error}") from error
    if revision != REVISION or changes:
        raise ValueError(f"EDP patcher must be clean and at tested revision {REVISION}: {path}")


def verify(source: Path, output: Path, expected_source_hash: str) -> dict:
    size = source.stat().st_size
    if size != output.stat().st_size or size < PATCH_RANGES[-1][1]:
        raise ValueError("Boot ISO size differs from the original build")
    original_hash, patched_hash = hashlib.sha256(), hashlib.sha256()
    changed = 0
    with source.open("rb") as original, output.open("rb") as patched:
        for start, end in (PATCH_RANGES[0], PATCH_RANGES[-1]):
            original.seek(start)
            if any(original.read(end - start)):
                raise ValueError("Boot patch would overwrite nonempty source sectors")
        for offset, length, expected in PAYLOADS:
            patched.seek(offset)
            if hashlib.sha256(patched.read(length)).hexdigest() != expected:
                raise ValueError(f"Boot ISO payload mismatch at {offset:#x}")
        for target, backup in ((34, 14), (50, 15)):
            original.seek(target * SECTOR)
            patched.seek(backup * SECTOR)
            descriptor = bytearray(original.read(SECTOR))
            if bytes(descriptor) != patched.read(SECTOR):
                raise ValueError("Boot ISO descriptor backup mismatch")
            crc_length = int.from_bytes(descriptor[10:12], "little")
            if (descriptor[:2] != b"\x05\x00" or descriptor[25:29] != b"+NSR"
                    or crc_length > SECTOR - 16):
                raise ValueError("Unsupported source UDF descriptor")
            descriptor[188:190] = (128).to_bytes(2, "little")
            descriptor[8:10] = binascii.crc_hqx(descriptor[16:16 + crc_length], 0).to_bytes(2, "little")
            descriptor[4] = (sum(descriptor[:16]) - descriptor[4]) & 255
            patched.seek(target * SECTOR)
            if patched.read(SECTOR) != descriptor:
                raise ValueError("Boot ISO UDF descriptor mismatch")
        patched.seek(128 * SECTOR)
        if hashlib.sha256(patched.read(10 * SECTOR)).hexdigest() != DVD_STRUCTURE_SHA256:
            raise ValueError("Boot ISO DVD-Video structure mismatch")
        original.seek(0)
        patched.seek(0)
        position = 0
        while block := original.read(4 * 1024 * 1024):
            result = patched.read(len(block))
            if len(result) != len(block):
                raise ValueError("Boot ISO is truncated")
            original_hash.update(block)
            patched_hash.update(result)
            if result != block:
                for index, (before, after) in enumerate(zip(block, result)):
                    if before != after:
                        offset = position + index
                        if not any(start <= offset < end for start, end in PATCH_RANGES):
                            raise ValueError(f"Unexpected boot ISO change at {offset:#x}")
                        changed += 1
            position += len(block)
        if patched.read(1) or position != size:
            raise ValueError("Boot ISO size changed during verification")
    if original_hash.hexdigest() != expected_source_hash:
        raise ValueError("Original ISO changed since season build publication")
    if not changed:
        raise ValueError("Boot patch produced no changes")
    return {"source_sha256": original_hash.hexdigest(), "output_sha256": patched_hash.hexdigest(),
            "size": size, "changed_bytes": changed, "patcher_revision": REVISION}


def build(source: Path, expected_source_hash: str, patcher: Path = PATCHER) -> Path:
    source = source.resolve()
    output = source.with_name(source.stem + "_fdvdb.iso")
    manifest = output.with_name(output.name + ".boot.json")
    if output.exists() or manifest.exists():
        raise ValueError(f"Boot ISO or manifest already exists: {output}")
    check_patcher(patcher)
    with tempfile.TemporaryDirectory(prefix=output.name + ".", dir=output.parent) as directory:
        work = Path(directory)
        temporary = work / "boot.iso"
        environment = os.environ.copy()
        environment.pop("EDP_FDVDB_DIR", None)
        command = [sys.executable, "-I", "-c",
                   "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('edp',run_name='__main__')",
                   str((patcher / "src").resolve()), "fdvdb", str(source), "-o", str(temporary)]
        try:
            subprocess.run(command, cwd=work, env=environment, check=True)
        except subprocess.CalledProcessError as error:
            raise ValueError(f"FreeDVDBoot patcher failed (exit {error.returncode}); original ISO retained") from error
        report = verify(source, temporary, expected_source_hash)
        report.update({"source": str(source), "output": str(output), "boot": "FreeDVDBoot + ESR"})
        manifest_created = published = False
        try:
            with manifest.open("x", encoding="utf-8") as file:
                manifest_created = True
                json.dump(report, file, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.link(temporary, output)
            published = True
        finally:
            if manifest_created and not published:
                manifest.unlink()
    return output
