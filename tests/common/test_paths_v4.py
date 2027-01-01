"""Cross-platform name validation must not depend on the host filesystem."""

import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from core import history_v4, organizer
    from core.history import plan_bytes


def batch(platform, *rows):
    entries = [[[name], [folder, dest], [1, n, 0, 0, "a" * 64]]
               for n, (name, folder, dest) in enumerate(rows, 2)]
    return plan_bytes(dict(version=4, batch="batch-" + "1" * 20, platform=platform,
                           root=[1, 1], files=entries, mac="0" * 64))


class PathTests(unittest.TestCase):
    def reject(self, platform, *rows):
        with self.subTest(platform=platform, rows=rows), self.assertRaises(ValueError):
            history_v4.decode(batch(platform, *rows))

    def test_common_invalid_names(self):
        for platform in ("windows", "macos"):
            for name in (".", "..", ".filesorter", ".hidden", "/tmp/a", "a/b", "../a",
                         "a\0b", "a\nb", "a\x7fb", "a\x85b", "a" * 256):
                self.reject(platform, (name, "其他", name))
            for group in ("../图片", "图片/..", "视频", ".filesorter", "图片 "):
                self.reject(platform, ("x.jpg", group, "x.jpg"))

    def test_windows_reserved_and_redirected_names(self):
        for name in ("NUL.txt", "cOn.txt", "prn.txt", "aux.txt", "CONIN$.txt", "CONOUT$.txt",
                     "COM1.txt", "LPT9.txt", "COM¹.txt", "LPT².txt", "nul .txt",
                     "a:b.txt", "C:foo.txt", r"C:\a.txt", r"\\host\share\a.txt",
                     r"..\a.txt", "a?.txt", "a*.txt", "a|b.txt", "a<.txt", 'a".txt'):
            self.reject("windows", (name, "文档", name))
        for name in ("a.", "a ", "😀" * 128):
            self.reject("windows", (name, "其他", name))

    def test_macos_literals_preserved_on_windows(self):
        for name in (r"家\旅行.jpg", "旅行:晚霞.jpg", "CON.jpg", "✈️?.jpg", "cafe\u0301.jpg"):
            raw = batch("macos", (name, "图片", name))
            self.assertEqual(history_v4.encode(history_v4.decode(raw)), raw)

    def test_classification_matches_current_preview(self):
        for ext, category in organizer.CATEGORIES.items():
            name = "假期.副本" + ext.upper()
            for platform in ("windows", "macos"):
                history_v4.decode(batch(platform, (name, category, name)))

    def test_numbering(self):
        for platform in ("windows", "macos"):
            for row in (("x.tar.gz", "压缩包", "x.tar (10).gz"),
                        ("README", "其他", "README (1)"),
                        ("a (1).JPG", "图片", "a (1) (2).JPG")):
                history_v4.decode(batch(platform, row))
            for dest in ("x (0).jpg", "x (01).jpg", "x (１).jpg", "x (-1).jpg",
                         "X.jpg", "x (1).JPG", "x(1).jpg", "x (1).jpg.exe", "../x.jpg"):
                self.reject(platform, ("x.jpg", "图片", dest))

    def test_equivalent_originals_and_destinations(self):
        for platform in ("windows", "macos"):
            for a, b in (("A", "A"), ("A", "a"), ("É", "e\u0301"), ("Straße", "STRASSE")):
                self.reject(platform, (a, "其他", a), (b, "其他", b + " (2)"))
                self.reject(platform, (a, "其他", a + " (1)"),
                            (b + " (1)", "其他", b + " (1)"))

    def test_root_name_collides_with_directory_in_either_order(self):
        for platform in ("windows", "macos"):
            rows = [("文档", "其他", "文档"), ("x.txt", "文档", "x.txt")]
            self.reject(platform, *rows)
            self.reject(platform, *reversed(rows))

    def test_last_invalid_row_rejected_without_access(self):
        with patch.object(Path, "open", side_effect=AssertionError), \
                patch.object(Path, "stat", side_effect=AssertionError):
            self.reject("macos", ("a", "其他", "a"), ("../b", "其他", "../b"))

    def test_encoder_rechecks_destination_length(self):
        original = "a" * 255
        plan = history_v4.decode(batch("windows", (original, "其他", original)))
        bad = replace(plan.files[0], destination=("其他", original + " (1)"))
        with self.assertRaises(ValueError):
            history_v4.encode(replace(plan, files=(bad,)))
