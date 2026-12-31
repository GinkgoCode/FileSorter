"""Adapter boundaries that can be checked without a Mac."""

import stat
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SRC = Path(__file__).resolve().parents[2] / "src"
with patch.object(sys, "path", [str(SRC), *sys.path]):
    from platforms import current_platform
    from platforms.base import FilePlatform
    from platforms.macos import MacOSPlatform


class MacOSAdapterTests(unittest.TestCase):
    def test_darwin_entry_does_not_load_windows(self):
        subprocess.run([sys.executable, "-I", "-B", "-c", """
import sys
sys.path.insert(0, sys.argv[1])
sys.platform = "darwin"
import filesorter
from platforms.macos import MacOSPlatform
assert isinstance(filesorter.platform, MacOSPlatform)
assert "platforms.windows" not in sys.modules
""", str(SRC)], check=True, timeout=10)

    def test_unknown_platform_has_no_fallback(self):
        with patch.object(sys, "platform", "unknown"), self.assertRaises(RuntimeError):
            current_platform()

    def test_scaffold_rejects_access(self):
        adapter = MacOSPlatform()
        self.assertIsInstance(adapter, FilePlatform)
        for method in (adapter.check_folder, adapter.check_directory, adapter.directory_lock):
            with self.subTest(method=method.__name__), self.assertRaisesRegex(
                    NotImplementedError, "macOS"):
                method(Path("sample"))

    def test_default_exclusion(self):
        adapter = MacOSPlatform()
        regular = SimpleNamespace(st_mode=stat.S_IFREG)
        self.assertTrue(adapter.linked(SimpleNamespace(st_mode=stat.S_IFLNK)))
        self.assertFalse(adapter.linked(regular))
        self.assertTrue(adapter.protected_file(Path("sample.txt"), regular))
