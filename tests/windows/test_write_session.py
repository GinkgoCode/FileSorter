"""Windows adapter checks using only temporary files."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from platforms.windows import WindowsPlatform


@unittest.skipUnless(sys.platform == "win32", "Windows adapter")
class WriteSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.history = self.root / ".filesorter"
        self.platform = WindowsPlatform()
        self.snapshot = {self.root: self.platform.directory_id(self.root), self.history: None}

    def test_closed_session_cannot_create_directory(self):
        with self.platform.directory_lock(self.root) as session:
            session.prepare(self.snapshot)
        with self.assertRaises(ValueError):
            session.ensure(self.history)
        self.assertFalse(self.history.exists())

    def test_record_conflict_preserves_both_files(self):
        with self.platform.directory_lock(self.root) as session:
            session.prepare(self.snapshot)
            session.ensure(self.history)
            pending = self.history / "batch-1.pending"
            final = pending.with_suffix(".json")
            pending.write_bytes(b"pending")
            final.write_bytes(b"occupied")
            with self.assertRaises(FileExistsError):
                session.publish_record(pending, final)
            self.assertEqual(final.read_bytes(), b"occupied")
            self.assertEqual(pending.read_bytes(), b"pending")

    def test_record_cannot_leave_history(self):
        with self.platform.directory_lock(self.root) as session:
            session.prepare(self.snapshot)
            session.ensure(self.history)
            pending = self.history / "batch-1.pending"
            pending.write_bytes(b"pending")
            with self.assertRaises(ValueError):
                session.publish_record(pending, self.root / "batch-1.json")
            self.assertEqual(pending.read_bytes(), b"pending")
