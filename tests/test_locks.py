"""Windows integration tests. Pause a real CLI or desktop write before its first rename."""
import runpy
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
sys.path.insert(0, str(SRC))
import filesorter as core
from platforms import windows
GUI = runpy.run_path(str(SRC / "FileSorter.pyw"))
CHILD = """
import filesorter as core, sys, runpy
from pathlib import Path
mode, root, signal = sys.argv[1:]
folder = Path(root)
def pause(*args):
    if mode.endswith("-after"):
        result = original(*args)
    Path(signal).touch()
    sys.stdin.readline()
    return result if mode.endswith("-after") else original(*args)
original = core.move_one
core.move_one = pause
if mode.startswith('desktop'):
    ui = runpy.run_path('FileSorter.pyw')
    plan = ui['inspect_folder'](folder, False)
    ui['execute'](folder, False, plan, lambda *args: None)
else:
    sys.argv = ['filesorter.py', root, '--yes']
    if mode.startswith('undo'):
        sys.argv.append('--undo')
    core.main()
"""


class DirectoryLocks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "共享 Folder"
        self.folder.mkdir()
        (self.folder / "doc.txt").write_bytes(b"sample")

    def cli(self, *flags, folder=None, code=0):
        result = subprocess.run(
            [sys.executable, "-B", str(SRC / "filesorter.py"), str(folder or self.folder), *flags],
            capture_output=True, encoding="utf8", timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertIn("其他 FileSorter", result.stderr)
        return result.stdout

    @contextmanager
    def paused(self, mode):
        marker = self.root / "ready"
        # A Windows venv launcher can outlive or detach from the writer on kill().
        # Start the interpreter itself so the crash leaves the batch unfinished.
        interpreter = getattr(sys, "_base_executable", None) or sys.executable
        proc = subprocess.Popen(
            [interpreter, "-B", "-c", CHILD, mode, str(self.folder), str(marker)],
            cwd=SRC, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while not marker.exists() and time.monotonic() < deadline and proc.poll() is None:
                time.sleep(.02)
            self.assertTrue(marker.exists(), "Writer did not reach first rename")
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate(timeout=5)

    def finish(self, proc):
        _, err = proc.communicate(b"go\n", timeout=10)
        self.assertEqual(proc.returncode, 0, err)

    def test_desktop_blocks_cli_but_allows_preview_and_other_folder(self):
        other = self.root / "other"
        other.mkdir()
        (other / "b.txt").write_bytes(b"other")
        with self.paused("desktop") as proc:
            self.cli("--yes", folder=self.folder.with_name("共享 FOLDER"), code=1)
            self.cli("--undo", "--yes", code=1)
            self.assertIn("doc.txt", self.cli("--dry-run"))
            self.cli("--yes", folder=other)
            self.assertEqual((other / "文档/b.txt").read_bytes(), b"other")
            self.finish(proc)
        self.cli("--undo", "--yes")
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")

    def test_cli_blocks_desktop(self):
        plan = GUI["inspect_folder"](self.folder, False)
        with self.paused("sort") as proc:
            with self.assertRaises(core.DirectoryBusy):
                GUI["execute"](self.folder, False, plan, lambda *args: None)
            self.finish(proc)
        self.assertEqual(len(list((self.folder / ".filesorter").glob("*.json"))), 1)

    def test_undo_excludes_writers(self):
        self.cli("--yes")
        with self.paused("undo") as proc:
            self.cli("--yes", code=1)
            self.cli("--undo", "--yes", code=1)
            self.finish(proc)

    def test_terminated_process_releases_lock(self):
        with self.paused("sort") as proc:
            self.cli("--yes", code=1)
            proc.kill()
            proc.wait(timeout=5)
        self.cli("--yes")
        self.assertEqual((self.folder / "文档/doc.txt").read_bytes(), b"sample")

    def test_crash_before_first_move_preserves_previous_undo(self):
        self.cli("--yes")
        extra = self.folder / "extra.jpg"
        extra.write_bytes(b"new")
        with self.paused("sort"):
            pass  # paused() kills and reaps the child
        preview = self.cli("--undo")
        self.assertIn("doc.txt", preview)
        self.assertNotIn("extra.jpg", preview)
        self.cli("--undo", "--yes")
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")
        self.assertEqual(extra.read_bytes(), b"new")
        self.assertFalse(list((self.folder / ".filesorter").glob("*.pending")))

    def test_crash_after_desktop_move_requires_confirmation(self):
        extra = self.folder / "z.jpg"
        extra.write_bytes(b"untouched")
        with self.paused("desktop-after"):
            pass
        pending = next((self.folder / ".filesorter").glob("*.pending"))
        before = pending.read_bytes()
        self.assertIn("待恢复 1", self.cli("--undo"))
        blocked = subprocess.run(
            [sys.executable, "-B", str(SRC / "filesorter.py"), str(self.folder), "--yes"],
            capture_output=True, encoding="utf8", timeout=10)
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("--undo", blocked.stderr)
        self.assertEqual(pending.read_bytes(), before)
        self.assertEqual(extra.read_bytes(), b"untouched")
        self.assertFalse((self.folder / "doc.txt").exists())
        self.cli("--undo", "--yes")
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")
        self.assertEqual(extra.read_bytes(), b"untouched")
        self.assertNotIn("待恢复", self.cli("--undo"))

    def test_crash_during_undo_only_retries_remaining_file(self):
        extra = self.folder / "z.jpg"
        extra.write_bytes(b"second")
        self.cli("--yes")
        with self.paused("undo-after"):
            pass
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")
        plan = GUI["inspect_folder"](self.folder, False)
        self.assertEqual([dst for _, dst in plan[0]], [extra])
        self.assertEqual(plan[3].remaining, 1)
        GUI["execute"](self.folder, True, plan, lambda *args: None)
        self.assertEqual(extra.read_bytes(), b"second")
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")
        self.assertFalse(list((self.folder / ".filesorter").glob("*.restoring")))

    def test_crash_after_last_undo_does_not_repeat_move(self):
        self.cli("--yes")
        with self.paused("undo-after"):
            pass
        self.assertEqual(len(list((self.folder / ".filesorter").glob("*.restoring"))), 1)
        self.assertIn("已全部到位", self.cli("--undo"))
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")
        self.cli("--yes")
        self.assertEqual((self.folder / "文档/doc.txt").read_bytes(), b"sample")

    def test_interrupted_move_conflict_stops_recovery(self):
        with self.paused("sort-after"):
            pass
        self.assertEqual(len(list((self.folder / ".filesorter").glob("*.pending"))), 1)
        original = self.folder / "doc.txt"
        original.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "占用"):
            GUI["inspect_folder"](self.folder, False)
        self.assertEqual(original.read_bytes(), b"other")
        self.assertEqual((self.folder / "文档/doc.txt").read_bytes(), b"sample")

    def test_exception_releases_lock(self):
        with self.assertRaises(ValueError):
            with core.directory_lock(self.folder):
                raise ValueError("interrupted")
        self.cli("--yes")

    def test_replaced_category_after_preview(self):
        category = self.folder / "文档"
        category.mkdir()
        plan = GUI["inspect_folder"](self.folder, False)
        category.rename(self.folder / "old")
        category.mkdir()
        with self.assertRaisesRegex(ValueError, "重新预览"):
            GUI["execute"](self.folder, False, plan, lambda *args: None)
        self.assertFalse((self.folder / ".filesorter").exists())
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")
        self.assertFalse(list(category.iterdir()))

    def test_replaced_root_before_undo(self):
        self.cli("--yes")
        plan = GUI["inspect_folder"](self.folder, True)
        old = self.root / "old"
        self.folder.rename(old)
        self.folder.mkdir()
        with self.assertRaisesRegex(ValueError, "重新预览"):
            GUI["execute"](self.folder, True, plan, lambda *args: None)
        self.assertEqual((old / "文档/doc.txt").read_bytes(), b"sample")
        self.assertFalse(list(self.folder.iterdir()))

    def test_locked_source_and_directories_until_rename(self):
        source = self.folder / "doc.txt"
        category = self.folder / "文档"
        plan = GUI["inspect_folder"](self.folder, False)
        original = windows.rename_handle

        def check(handle, target):
            with self.assertRaises(PermissionError):
                with source.open("r+b"):
                    pass
            for path in (source, category, self.folder):
                with self.assertRaises(PermissionError):
                    path.rename(path.with_name("replaced"))
            original(handle, target)

        with patch.object(windows, "rename_handle", check):
            GUI["execute"](self.folder, False, plan, lambda *args: None)
        self.assertEqual((category / "doc.txt").read_bytes(), b"sample")
        self.cli("--undo", "--yes")

    def test_late_conflict_does_not_overwrite(self):
        plan = GUI["inspect_folder"](self.folder, False)
        original = windows.rename_handle

        def concurrent_create(handle, target):
            target.write_bytes(b"keep")
            original(handle, target)

        with patch.object(windows, "rename_handle", concurrent_create):
            with self.assertRaisesRegex(RuntimeError, "已移动 0"):
                GUI["execute"](self.folder, False, plan, lambda *args: None)
        self.assertEqual((self.folder / "文档/doc.txt").read_bytes(), b"keep")
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")

    def test_unicode_handle_and_large_file(self):
        data = b"x" * (1024 * 1024) + b"last"
        name = "照片📷.jpg"
        (self.folder / name).write_bytes(data)
        self.cli("--yes")
        self.assertEqual((self.folder / "图片" / name).read_bytes(), data)
        self.cli("--undo", "--yes")
        self.assertEqual((self.folder / name).read_bytes(), data)

    def test_change_after_record_before_move(self):
        source = self.folder / "doc.txt"
        plan = GUI["inspect_folder"](self.folder, False)

        def edit(stage, index, name):
            if stage == "整理":
                before = source.stat()
                source.write_bytes(b"edited")
                os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))

        with self.assertRaisesRegex(RuntimeError, "源文件已变化"):
            GUI["execute"](self.folder, False, plan, edit)
        self.assertEqual(source.read_bytes(), b"edited")
        self.assertFalse((self.folder / "文档/doc.txt").exists())

    def test_unexpected_category_during_move(self):
        plan = GUI["inspect_folder"](self.folder, False)
        category = self.folder / "文档"

        def create(stage, index, name):
            if stage == "整理":
                category.mkdir()

        with self.assertRaisesRegex(RuntimeError, "目录已变化"):
            GUI["execute"](self.folder, False, plan, create)
        self.assertFalse(list(category.iterdir()))
        self.assertEqual((self.folder / "doc.txt").read_bytes(), b"sample")


if __name__ == "__main__":
    unittest.main(verbosity=2)
