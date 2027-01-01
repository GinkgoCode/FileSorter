"""Structural v4 fixtures only. The dummy MAC never authorizes a file operation."""

import json
import sys
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from core import history_v4 as v4
    from core.history import MAX_RECORD_BYTES, plan_bytes


def row(number):
    name = f"照片 {number}.jpg"
    return [[name], ["图片", name], [7, number, 3, 2**60 + 1, "a" * 64]]


def sample(**fields):
    data = dict(version=4, batch="batch-" + "0" * 19 + "1", platform="windows",
                root=[7, 42], files=[row(51)], mac="b" * 64)
    return plan_bytes({**data, **fields})


class FormatTests(unittest.TestCase):
    def test_round_trip_without_path_access(self):
        for platform in ("windows", "macos"):
            raw = sample(platform=platform)
            with patch.object(Path, "open", side_effect=AssertionError), \
                    patch.object(Path, "stat", side_effect=AssertionError):
                plan = v4.decode(raw)
                self.assertIsInstance(plan, v4.UnverifiedPlan)
                self.assertEqual(plan.files[0].identity.mtime_ns, 2**60 + 1)
                self.assertEqual(v4.encode(plan), raw)
            with self.assertRaises(FrozenInstanceError):
                plan.files[0].destination = ()

    def test_invalid_json(self):
        raw = sample()
        for invalid in (b"\xff", b"\xef\xbb\xbf" + raw, b"[" * 3000 + b"]" * 3000,
                        b'{"version":4,' + raw[1:], raw + b"{}", b"[]", b"null",
                        raw.replace(b'"version":4', b'"version":NaN'),
                        raw.replace(b'"version":4', b'"version":Infinity'),
                        raw.replace(b'"version":4', b'"version":4e0'),
                        raw.replace("照片".encode(), b"\\ud800")):
            with self.subTest(prefix=invalid[:24]), self.assertRaises(ValueError):
                v4.decode(invalid)

    def test_fields(self):
        for field, values in {
            "version": [True, 3, 4.0, "4"],
            "batch": [None, "batch-1", "batch-" + "９" * 20, "batch-" + "1" * 21],
            "platform": ["darwin", "Windows", None, []],
            "root": [[7], [7, 0], [True, 1], [7, 2**128], [2**64, 1], [-1, 1]],
            "mac": [None, "a" * 63, "A" * 64, "a" * 65],
            "files": [None, [], [None], [[1, 2]]],
        }.items():
            data = json.loads(sample())
            del data[field]
            with self.assertRaises(ValueError):
                v4.decode(plan_bytes(data))
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    v4.decode(sample(**{field: value}))
        with self.assertRaises(ValueError):
            v4.decode(sample(extra=True))

    def test_segment_shape(self):
        for index, bad in ((0, "a"), (0, []), (0, ["a", "b"]), (0, [""]),
                           (1, ["图片"]), (1, ["图片", 0]), (1, ["a", "b", "c"])):
            entry = row(51)
            entry[index] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                v4.decode(sample(files=[entry]))

    def test_identity_bounds_and_duplicates(self):
        for index, bad in ((0, 8), (1, 0), (1, 42), (1, 2**128), (1, True),
                           (2, -1), (2, 2**63), (3, 2**71), (3, -2**71 - 1), (4, "g" * 64)):
            entry = row(51)
            entry[2][index] = bad
            with self.subTest(index=index, bad=bad), self.assertRaises(ValueError):
                v4.decode(sample(files=[entry]))
        duplicate = row(52)
        duplicate[2][1] = 51
        with self.assertRaises(ValueError):
            v4.decode(sample(files=[row(51), duplicate]))

    def test_integer_precision(self):
        entry = row(51)
        entry[2][:4] = [2**64 - 1, 2**128 - 1, 2**63 - 1, -2**71]
        raw = sample(root=[2**64 - 1, 2**128 - 2], files=[entry])
        self.assertEqual(v4.encode(v4.decode(raw)), raw)

    def test_file_count_boundary(self):
        rows = [row(n) for n in range(100, 10100)]
        plan = v4.decode(sample(files=rows))
        self.assertEqual(len(plan.files), 10_000)
        with self.assertRaises(ValueError):
            v4.decode(sample(files=rows + [row(10100)]))
        with self.assertRaises(ValueError):
            v4.encode(replace(plan, files=plan.files + plan.files[:1]))

    def test_byte_boundary(self):
        raw = sample().ljust(MAX_RECORD_BYTES)
        v4.decode(raw)
        with patch.object(json, "loads", side_effect=AssertionError), self.assertRaises(ValueError):
            v4.decode(raw + b" ")
        plan = v4.decode(sample())
        entries = []
        for n in range(100, 8100):
            name = f"{n:04d}" + "x" * 251
            identity = plan.files[0].identity._replace(file_id=n)
            entries.append(v4.Entry((name,), ("其他", name), identity))
        with self.assertRaisesRegex(ValueError, "MiB"):
            v4.encode(replace(plan, files=tuple(entries)))

    def test_revalidate_before_encoding(self):
        plan = v4.decode(sample())
        for bad in (replace(plan, root=(True, 1)), replace(plan, mac=""),
                    replace(plan, files=(replace(plan.files[0], original="a"),))):
            with self.assertRaises(ValueError):
                v4.encode(bad)
