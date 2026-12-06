import hashlib
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

from pcbdata.archive import decrypt_volume, safe_relative
from pcbdata.source import source_volumes


class SourceTests(unittest.TestCase):
    def test_pinned_source_coverage(self):
        rows = source_volumes(Path(__file__).resolve().parents[1] / "sources")
        self.assertEqual(len(rows), 702)
        self.assertEqual(sum(x["bytes"] for x in rows), 1357180467070)
        self.assertEqual(len({(x["dataset"], x["version"]) for x in rows}), 84)

    def test_unsafe_paths(self):
        for value in ("../escape", "/absolute", "a/../escape", "a//b", "a\\b", "./a"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                safe_relative(value)


@unittest.skipUnless(os.environ.get("PCB_TEST_AGE"), "Set PCB_TEST_AGE to the verified age executable")
class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.age = os.environ["PCB_TEST_AGE"]
        self.identity = self.root / "identity.txt"
        keygen = str(Path(self.age).with_name("age-keygen"))
        subprocess.run([keygen, "-o", str(self.identity)], check=True, capture_output=True)
        self.recipient = subprocess.check_output([keygen, "-y", str(self.identity)], text=True).strip()

    def tearDown(self):
        self.temporary.cleanup()

    def cipher(self, entries):
        archive = self.root / "source.tar"
        with tarfile.open(archive, "w") as output:
            for name, data in entries:
                member = tarfile.TarInfo(name)
                member.size = len(data)
                member.mtime = 123
                output.addfile(member, io.BytesIO(data))
        cipher = self.root / "source.tar.age"
        subprocess.run([self.age, "-r", self.recipient, "-o", str(cipher), str(archive)], check=True)
        return cipher

    def row(self, cipher):
        raw = cipher.read_bytes()
        return {"path": cipher.name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    def test_distinct_occurrences_preserve_equal_file_bytes(self):
        cipher = self.cipher([("r1/design.epro2", b"same bytes"), ("r2/design.epro2", b"same bytes")])
        dest = self.root / "result"
        inventory = decrypt_volume(cipher, self.row(cipher), self.identity, dest, self.age)
        self.assertEqual(len(inventory), 2)
        self.assertEqual(inventory[0]["sha256"], inventory[1]["sha256"])
        self.assertNotEqual(inventory[0]["source_path"], inventory[1]["source_path"])
        self.assertEqual((dest / "r1/design.epro2").read_bytes(), b"same bytes")
        self.assertEqual(inventory[0]["tar_metadata"]["mtime"], 123)

    def test_late_authentication_failure_exposes_no_completed_directory(self):
        cipher = self.cipher([("design.epro2", b"valid prefix" * 9000)])
        raw = bytearray(cipher.read_bytes())
        raw[-1] ^= 1
        cipher.write_bytes(raw)
        dest = self.root / "result"
        # A recomputed transport checksum cannot substitute for age authentication.
        with self.assertRaises(Exception):
            decrypt_volume(cipher, self.row(cipher), self.identity, dest, self.age)
        self.assertFalse(dest.exists())

    def test_path_traversal_is_quarantined(self):
        cipher = self.cipher([("../escape", b"bad")])
        dest = self.root / "result"
        with self.assertRaises(ValueError):
            decrypt_volume(cipher, self.row(cipher), self.identity, dest, self.age)
        self.assertFalse(dest.exists())
        self.assertFalse((self.root / "escape").exists())


if __name__ == "__main__":
    unittest.main()
