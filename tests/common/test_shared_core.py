"""Shared modules must also work without loading the Windows adapter."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


SRC = Path(__file__).resolve().parents[2] / "src"
with patch.object(sys, "path", [str(SRC), *sys.path]):
    from core import history, integrity, organizer, recovery
    from platforms.base import FilePlatform


class SharedCoreTests(unittest.TestCase):
    def test_isolated_import(self):
        subprocess.run([sys.executable, "-I", "-B", "-c", """
import sys
sys.path.insert(0, sys.argv[1])
from core import history, integrity, organizer, recovery
assert not {"platforms.windows", "platforms.macos", "filesorter", "tkinter"} & sys.modules.keys()
""", str(SRC)], check=True, timeout=10)

    def test_read_only_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "照片.JPG"
            source.write_bytes(b"new")
            dest = folder / "图片"
            dest.mkdir()
            (dest / source.name).write_bytes(b"existing")
            platform = Mock(spec=FilePlatform)
            platform.linked.return_value = platform.protected_file.return_value = False
            self.assertEqual(list(organizer.preview(platform, folder)),
                             [(source, dest / "照片 (1).JPG")])
            self.assertFalse((folder / ".filesorter").exists())
            self.assertEqual(list(dest.iterdir()), [dest / source.name])
            platform.directory_lock.assert_not_called()

    def test_legacy_batch_validation_precedes_file_access(self):
        folder = Path("sample")
        path = folder / ".filesorter" / "batch-00000000000000000001.json"
        identity = [1, 2, 3, 4, "a" * 64]
        entries = [["a.txt", r"文档\a.txt", identity]]
        payload = json.dumps([3, path.stem, entries], ensure_ascii=False, separators=(",", ":"))
        checksum = hashlib.sha256(payload.encode()).hexdigest()
        platform = Mock(spec=FilePlatform)
        platform.history_platform = "windows"
        for version in (2, 3):
            data = {"version": version, "files": entries}
            if version == 3:
                data["checksum"] = checksum
            with patch.object(history, "read_record", return_value=json.dumps(data).encode()):
                rows, _ = history.load_plan(platform, folder, path)
                self.assertEqual(rows, [(folder / "文档/a.txt", folder / "a.txt", identity)])
        data["checksum"] = "0" * 64
        with patch.object(history, "read_record", return_value=json.dumps(data).encode()), \
                patch.object(integrity, "fingerprint", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "完整性"):
                recovery.read_batch(platform, folder, path)
