"""Combined byte and count boundaries using signed records on disk."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from core import auth_v4, history
    from core.history_v4 import Entry
    from platforms.base import FileIdentity
    from platforms.windows import WindowsPlatform


class SignedLimits(unittest.TestCase):
    def test_exact_count_and_byte_limits_on_disk(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        platform = WindowsPlatform()
        if sys.platform != "win32":
            platform.history_platform = "macos"
        batch = "batch-00000000000000000001"
        path = root / ".filesorter" / (batch + ".v4.json")
        path.parent.mkdir()
        store = Mock()
        store.read.return_value = bytes(range(32))
        device, directory = platform.directory_id(root)
        context = dict(batch=batch, platform=platform.history_platform,
                       root=(device, directory), store=store)

        def entry(i, padding=0, number=""):
            name = f"{i:05}" + "a" * padding
            identity = FileIdentity(device, i + 1 + int(i + 1 >= directory), 1, 1, "a" * 64)
            return Entry((name + ".txt",), ("文档", name + number + ".txt"), identity)

        short = tuple(entry(i) for i in range(10_000))
        initial = auth_v4.sign_new(files=short, **context)
        limit = 4 * 1024 * 1024
        # An optional numbered destination provides odd-byte adjustment.
        gap = limit - len(initial)
        number = " (10)" if gap % 2 else ""
        width, extra = divmod((gap - len(number)) // 2, len(short))
        full = tuple(entry(i, width + (i < extra), number if not i else "")
                     for i in range(len(short)))
        raw = auth_v4.sign_new(files=full, **context)
        self.assertEqual(len(raw), limit)
        path.write_bytes(raw)
        rows, _ = history.load_plan(platform, root, path, store=store)
        self.assertEqual(len(rows), 10_000)
        self.assertEqual(rows[-1][2], list(full[-1].identity))
        store.reset_mock()
        with self.assertRaisesRegex(ValueError, "分批"):
            auth_v4.sign_new(files=short + (entry(10_000),), **context)
        with self.assertRaisesRegex(ValueError, "MiB"):
            auth_v4.sign_new(files=full[:-1] + (entry(9999, width + 1),), **context)
        path.write_bytes(raw + b" ")
        with self.assertRaisesRegex(ValueError, "MiB"):
            history.load_plan(platform, root, path, store=store)
        store.read.assert_not_called()
        self.assertEqual(path.read_bytes(), raw + b" ")
