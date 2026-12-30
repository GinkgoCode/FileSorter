"""Windows integration tests. Pause a real CLI or desktop write before its first rename."""
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
sys.path.insert(0, str(SRC))
import filesorter as core
GUI = runpy.run_path(str(SRC / "FileSorter.pyw"))
CHILD = """
import filesorter as core, sys, runpy
from pathlib import Path
mode, root, signal = sys.argv[1:]
folder = Path(root)
def pause(*args):
    Path(signal).touch()
    sys.stdin.readline()
    return original(*args)
original = core.move_one
core.move_one = pause
if mode == 'desktop':
    ui = runpy.run_path('FileSorter.pyw')
    plan = ui['inspect_folder'](folder, False)
    ui['execute'](folder, False, plan, lambda *args: None)
else:
    sys.argv = ['filesorter.py', root, '--yes']
    if mode == 'undo':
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
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", CHILD, mode, str(self.folder), str(marker)],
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

    def test_exception_releases_lock(self):
        with self.assertRaises(ValueError):
            with core.directory_lock(self.folder):
                raise ValueError("interrupted")
        self.cli("--yes")


if __name__ == "__main__":
    unittest.main(verbosity=2)
