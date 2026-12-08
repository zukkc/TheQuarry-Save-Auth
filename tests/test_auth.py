"""Synthetic unit and CLI regression tests; no game installation required."""

import hashlib
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from fix_the_quarry_save_auth import (
    AUTH_SIZE, MAGIC, quarry_auth, repair_save, split_save, verify_save,
)

SCRIPT = Path(__file__).resolve().parents[1] / "fix_the_quarry_save_auth.py"
# Synthetic fixture, NOT a real or playable game save.
BODY = bytes.fromhex("73 26 60 53 01 00 00 00") + b"test\x00\x80\xff"
EXPECTED = hashlib.md5(b"s&`S\x01test??").hexdigest().encode("ascii")
VALID = BODY + EXPECTED
STALE = BODY + b"0" * 32


def original_auth(body):
    """Reference expression from the August 2026 script."""
    transformed = bytes((b if b < 0x80 else 0x3F) for b in body if b != 0)
    return hashlib.md5(transformed).hexdigest()


class AuthTests(unittest.TestCase):
    def test_magic_byte_order(self):
        self.assertEqual(MAGIC, b"\x73\x26\x60\x53")
        self.assertEqual(AUTH_SIZE, 32)

    def test_empty_md5(self):
        self.assertEqual(quarry_auth(b""), "d41d8cd98f00b204e9800998ecf8427e")

    def test_known_md5_vector(self):
        self.assertEqual(quarry_auth(b"abc"), "900150983cd24fb0d6963f7d28e17f72")

    def test_nuls_removed_not_truncated(self):
        self.assertEqual(quarry_auth(b"\x00a\x00b\x00c\x00"),
                         "900150983cd24fb0d6963f7d28e17f72")

    def test_all_nuls(self):
        self.assertEqual(quarry_auth(b"\x00" * 100), quarry_auth(b""))

    def test_high_bytes_replaced(self):
        self.assertEqual(quarry_auth(bytes(range(128, 256))),
                         hashlib.md5(b"?" * 128).hexdigest())

    def test_ascii_including_control_bytes_preserved(self):
        ascii_bytes = bytes(range(1, 128))
        self.assertEqual(quarry_auth(ascii_bytes), hashlib.md5(ascii_bytes).hexdigest())

    def test_every_byte_value(self):
        self.assertEqual(quarry_auth(bytes(range(256))),
                         hashlib.md5(bytes(range(1, 128)) + b"?" * 128).hexdigest())

    def test_legacy_equivalence(self):
        rng = random.Random(20260818)
        for size in (0, 1, 31, 32, 33, 256, 4096, 100000):
            with self.subTest(size=size):
                body = bytes(rng.randrange(256) for _ in range(size))
                self.assertEqual(quarry_auth(body), original_auth(body))

    def test_fixture_digest(self):
        self.assertEqual(quarry_auth(BODY).encode("ascii"), EXPECTED)

    def test_split(self):
        self.assertEqual(split_save(VALID), (BODY, EXPECTED))

    def test_verify_matching(self):
        self.assertTrue(verify_save(VALID))

    def test_verify_mismatch(self):
        self.assertFalse(verify_save(STALE))

    def test_uppercase_is_accepted_but_noncanonical(self):
        data = BODY + EXPECTED.upper()
        self.assertFalse(verify_save(data))
        self.assertEqual(repair_save(data), VALID)

    def test_repair_exact_bytes_and_length(self):
        result = repair_save(STALE)
        self.assertEqual(result, VALID)
        self.assertEqual(result[:-32], STALE[:-32])
        self.assertEqual(len(result), len(STALE))

    def test_idempotent(self):
        self.assertEqual(repair_save(repair_save(STALE)), VALID)

    def test_both_opaque_trailer_shapes_preserved(self):
        for trailer in (b"\x00" * 4, b"\x00" * 4 + b"UNDEFINED\x00" * 2 + b"\x00" * 8):
            with self.subTest(trailer=trailer):
                body = BODY + trailer
                result = repair_save(body + b"0" * 32)
                self.assertEqual(result[:-32], body)
                self.assertTrue(verify_save(result))

    def test_reject_short(self):
        for size in (0, 31, 32, 35):
            with self.subTest(size=size), self.assertRaises(ValueError):
                split_save(b"x" * size)

    def test_reject_wrong_magic(self):
        with self.assertRaisesRegex(ValueError, "magic"):
            split_save(b"\x53\x60\x26\x73" + VALID[4:])

    def test_reject_invalid_digest(self):
        for bad in (b"g" * 32, b"\x00" * 32, b"a" * 31 + b"\n", b"\xff" * 32):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "hexadecimal"):
                repair_save(BODY + bad)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "SaveGame0.sav"
        self.src.write_bytes(STALE)
        self.default = self.root / "SaveGame0_auth_fixed.sav"

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                              cwd=self.root, capture_output=True, text=True, timeout=10)

    def test_default_repair(self):
        result = self.run_cli(self.src)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.default.read_bytes(), VALID)
        self.assertEqual(self.src.read_bytes(), STALE)

    def test_custom_output(self):
        dst = self.root / "new save.sav"
        self.assertEqual(self.run_cli(self.src, dst).returncode, 0)
        self.assertEqual(dst.read_bytes(), VALID)
        self.assertFalse(self.default.exists())

    def test_verify_match_read_only(self):
        self.src.write_bytes(VALID)
        result = self.run_cli("--verify", self.src)
        self.assertEqual(result.returncode, 0)
        self.assertIn("\nMATCH\n", result.stdout)
        self.assertEqual(list(self.root.iterdir()), [self.src])
        self.assertEqual(self.src.read_bytes(), VALID)

    def test_verify_mismatch_read_only(self):
        result = self.run_cli(self.src, "--verify")
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISMATCH", result.stdout)
        self.assertEqual(list(self.root.iterdir()), [self.src])
        self.assertEqual(self.src.read_bytes(), STALE)

    def test_existing_default_not_overwritten(self):
        self.default.write_bytes(b"keep")
        self.assertEqual(self.run_cli(self.src).returncode, 2)
        self.assertEqual(self.default.read_bytes(), b"keep")

    def test_existing_explicit_output_not_overwritten(self):
        dst = self.root / "existing.sav"
        dst.write_bytes(b"keep")
        self.assertEqual(self.run_cli(self.src, dst).returncode, 2)
        self.assertEqual(dst.read_bytes(), b"keep")

    def test_input_not_overwritten(self):
        self.assertEqual(self.run_cli(self.src, self.src).returncode, 2)
        self.assertEqual(self.src.read_bytes(), STALE)

    def test_symlink_output_not_overwritten(self):
        try:
            self.default.symlink_to(self.src)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.assertEqual(self.run_cli(self.src).returncode, 2)
        self.assertTrue(self.default.is_symlink())
        self.assertEqual(self.src.read_bytes(), STALE)

    def test_hardlink_output_not_overwritten(self):
        try:
            self.default.hardlink_to(self.src)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        self.assertEqual(self.run_cli(self.src).returncode, 2)
        self.assertEqual(self.src.read_bytes(), STALE)

    def test_invalid_input_no_output(self):
        self.src.write_bytes(b"not a save" * 10)
        self.assertEqual(self.run_cli(self.src).returncode, 2)
        self.assertFalse(self.default.exists())
        self.assertEqual(self.run_cli("--verify", self.src).returncode, 2)

    def test_invalid_digest_no_output(self):
        self.src.write_bytes(BODY + b"!" * 32)
        self.assertEqual(self.run_cli(self.src).returncode, 2)
        self.assertFalse(self.default.exists())

    def test_missing_input(self):
        self.assertEqual(self.run_cli(self.root / "missing.sav").returncode, 2)
        self.assertFalse(self.default.exists())

    def test_missing_output_parent(self):
        self.assertEqual(self.run_cli(self.src, self.root / "missing" / "file.sav").returncode, 2)
        self.assertEqual(self.src.read_bytes(), STALE)

    def test_verify_rejects_output_argument(self):
        self.assertEqual(self.run_cli("--verify", self.src, self.default).returncode, 2)
        self.assertFalse(self.default.exists())

    def test_import_has_no_cli_side_effects(self):
        result = subprocess.run([sys.executable, "-c", "import fix_the_quarry_save_auth"],
                                cwd=SCRIPT.parent, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_help(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--verify", result.stdout)


if __name__ == "__main__":
    unittest.main()
