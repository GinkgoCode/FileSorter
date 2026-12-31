import sys
import unittest
from pathlib import Path
from unittest.mock import patch


with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from platforms.base import FileIdentity, FilePlatform, WriteSession


class PlatformContractTests(unittest.TestCase):
    def test_incomplete_adapters_cannot_be_used_for_writes(self):
        for contract in (FilePlatform, WriteSession):
            with self.subTest(contract=contract.__name__), self.assertRaises(TypeError):
                contract()

    def test_identity_preserves_integer_precision_and_digest(self):
        identity = FileIdentity(2**63 + 1, 2**100 + 3, 42, 2**60 + 5, "a" * 64)
        self.assertEqual(identity.file_id, 2**100 + 3)
        self.assertEqual(identity.mtime_ns, 2**60 + 5)
        self.assertNotEqual(identity, identity._replace(sha256="b" * 64))
        with self.assertRaises(AttributeError):
            identity.size = 0
