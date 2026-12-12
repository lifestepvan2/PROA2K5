import binascii
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bootable_iso as boot


class BootIsoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "season.iso"
        data = bytearray(160 * boot.SECTOR)
        data[34 * boot.SECTOR] = 5
        data[50 * boot.SECTOR] = 5
        data[34 * boot.SECTOR + 25:34 * boot.SECTOR + 29] = b"+NSR"
        data[50 * boot.SECTOR + 25:50 * boot.SECTOR + 29] = b"+NSR"
        data[159 * boot.SECTOR] = 1
        self.source.write_bytes(data)
        self.source_hash = hashlib.sha256(data).hexdigest()

    def patch_iso(self, command, **_kwargs):
        output = Path(command[-1])
        data = bytearray(self.source.read_bytes())
        for target, backup in ((34, 14), (50, 15)):
            data[backup * boot.SECTOR:(backup + 1) * boot.SECTOR] = data[target * boot.SECTOR:(target + 1) * boot.SECTOR]
            descriptor = bytearray(data[target * boot.SECTOR:(target + 1) * boot.SECTOR])
            descriptor[188:190] = (128).to_bytes(2, "little")
            descriptor[8:10] = binascii.crc_hqx(b"", 0).to_bytes(2, "little")
            descriptor[4] = (sum(descriptor[:16]) - descriptor[4]) & 255
            data[target * boot.SECTOR:(target + 1) * boot.SECTOR] = descriptor
        for offset, size, _ in boot.PAYLOADS:
            data[offset:offset + size] = bytes([offset // boot.SECTOR]) * size
        output.write_bytes(data)

    def set_payloads(self):
        payloads = [(offset, size, hashlib.sha256(bytes([offset // boot.SECTOR]) * size).hexdigest())
                    for offset, size, _ in boot.PAYLOADS]
        return patch.object(boot, "PAYLOADS", payloads)

    def set_structure(self):
        return patch.object(boot, "DVD_STRUCTURE_SHA256", hashlib.sha256(bytes(10 * boot.SECTOR)).hexdigest())

    def test_verified_publication_keeps_original_and_records_hashes(self):
        with self.set_payloads(), self.set_structure(), patch.object(boot, "check_patcher"), \
                patch.object(boot.subprocess, "run", side_effect=self.patch_iso):
            output = boot.build(self.source, self.source_hash, self.root / "patcher")
        self.assertTrue(output.exists())
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), self.source_hash)
        report = json.loads(output.with_name(output.name + ".boot.json").read_text())
        self.assertEqual(report["source_sha256"], self.source_hash)
        self.assertEqual(report["output_sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
        self.assertGreater(report["changed_bytes"], 0)

    def test_unexpected_changes_and_payload_corruption_prevent_publication(self):
        for location in (159 * boot.SECTOR, 138 * boot.SECTOR):
            def corrupt(command, **kwargs):
                self.patch_iso(command, **kwargs)
                path = Path(command[-1])
                data = bytearray(path.read_bytes())
                data[location] ^= 1
                path.write_bytes(data)
            with self.subTest(location=location), self.set_payloads(), self.set_structure(), \
                    patch.object(boot, "check_patcher"), patch.object(boot.subprocess, "run", side_effect=corrupt):
                with self.assertRaises(ValueError):
                    boot.build(self.source, self.source_hash, self.root / "patcher")
            self.assertFalse((self.root / "season_fdvdb.iso").exists())
            self.assertFalse((self.root / "season_fdvdb.iso.boot.json").exists())

    def test_rejects_changed_source_and_nonempty_reserved_sectors(self):
        with self.set_payloads(), self.set_structure(), patch.object(boot, "check_patcher"), \
                patch.object(boot.subprocess, "run", side_effect=self.patch_iso):
            with self.assertRaisesRegex(ValueError, "changed since"):
                boot.build(self.source, "bad hash", self.root / "patcher")
            data = bytearray(self.source.read_bytes())
            data[128 * boot.SECTOR] = 1
            self.source.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "nonempty source"):
                boot.build(self.source, hashlib.sha256(data).hexdigest(), self.root / "patcher")

    def test_existing_output_is_not_overwritten(self):
        output = self.root / "season_fdvdb.iso"
        output.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError, "already exists"):
            boot.build(self.source, self.source_hash)
        self.assertEqual(output.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
