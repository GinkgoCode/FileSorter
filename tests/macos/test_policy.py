"""Policy simulations run on every host. Native checks need macOS and PyObjC."""
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tempfile
import traceback
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from platforms import macos_policy as policy
    from platforms.macos import MacOSPlatform
    from core import organizer


def info(mode=stat.S_IFDIR, flags=0, device=1, links=1):
    return SimpleNamespace(st_mode=mode, st_flags=flags, st_dev=device, st_nlink=links,
                           st_ino=7, st_size=3, st_mtime_ns=5)


LOCAL = dict(hidden=False, special=False, cloud=False, readonly=False, local=True)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.home = PurePosixPath("/Users/test")
        self.root = self.home / "Downloads" / "样本"
        self.rules = policy.MacOSPolicy(self.home)
        self.platform = MacOSPlatform(policy=self.rules)
        self.metadata = self.enterContext(patch.object(policy, "metadata", return_value=info()))
        self.flags = self.enterContext(patch.object(policy, "_native_flags", return_value=LOCAL))
        self.access = self.enterContext(patch.object(policy.os, "access", return_value=True))

    def test_rejects_unsafe_locations_before_io(self):
        for path in (self.home, PurePosixPath("/"), PurePosixPath("/System/Library"),
                     PurePosixPath("/Users/other/Documents"), PurePosixPath("/Volumes/USB"),
                     self.root / "../data", self.root / ".filesorter", self.root / ".hidden/x",
                     self.home / "Library/Mobile Documents", self.root / "CloudStorage/data",
                     self.home / "Applications", self.root / "OneDrive - Work/folder",
                     self.root / "Dropbox/Docs", self.root / "Demo.APP/Contents",
                     self.home / "Pictures/Main.photoslibrary/originals"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.platform.check_folder(path)
        self.metadata.assert_not_called()

    def test_check_ancestors_without_following_links(self):
        for bad in (info(stat.S_IFLNK), info(stat.S_IFREG), info(device=2),
                    info(flags=policy._HIDDEN), info(flags=policy._DATALESS), None):
            self.metadata.side_effect = lambda p: bad if p == self.root.parent else info()
            with self.assertRaises(ValueError):
                self.platform.check_folder(self.root)
            self.assertEqual(self.metadata.call_args.args, (self.root.parent,))

    def test_missing_child_only(self):
        child = self.root / "图片"
        self.metadata.side_effect = lambda p: None if p == child else info()
        self.platform.check_directory(child)
        with self.assertRaises(ValueError):
            self.platform.check_folder(child)
        with self.assertRaises(ValueError):
            self.platform.check_directory(child / "文档")

    def test_history_only_as_final_child(self):
        logs = self.root / ".filesorter"
        self.flags.side_effect = lambda p, d: dict(LOCAL, hidden=p == logs)
        self.platform.check_directory(logs)
        for path in (logs / "inner", self.home / ".filesorter", self.root / ".other"):
            with self.assertRaises(ValueError):
                self.platform.check_directory(path)
        self.metadata.side_effect = lambda p: info(stat.S_IFLNK) if p == logs else info()
        with self.assertRaises(ValueError):
            self.platform.check_directory(logs)

    def test_package_hidden_remote_and_cloud_ancestors(self):
        for key in ("special", "hidden", "local", "cloud"):
            self.flags.side_effect = lambda p, d: (
                dict(LOCAL, **{key: not LOCAL[key]}) if p == self.root.parent else LOCAL)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.platform.check_folder(self.root)

    def test_preview_without_write_and_revocation(self):
        self.access.side_effect = lambda path, mode: not (mode & os.W_OK)
        self.platform.check_folder(self.root)
        with self.assertRaises(PermissionError):
            self.rules.check(self.root, root=True, write=True)
        self.access.side_effect = None
        self.flags.return_value = dict(LOCAL, readonly=True)
        self.platform.check_folder(self.root)
        with self.assertRaises(PermissionError):
            self.rules.check(self.root, root=True, write=True)
        self.access.return_value = False
        with self.assertRaises(PermissionError):
            self.platform.check_folder(self.root)

    def test_filter_special_files_before_foundation(self):
        for flags in (policy._HIDDEN, policy._DATALESS, 0x2, 0x40000, 0x80000, 0x100000):
            self.assertTrue(self.platform.protected_file(self.root / "x", info(stat.S_IFREG, flags)))
        for name in (".DS_Store", "._name", "doc.icloud", "Demo.app", "bad\nname"):
            self.assertTrue(self.platform.protected_file(self.root / name, info(stat.S_IFREG)))
        for item in (info(stat.S_IFLNK), info(stat.S_IFREG, links=2), info(stat.S_IFIFO)):
            self.assertTrue(self.platform.protected_file(self.root / "x", item))
        self.flags.assert_not_called()

    def test_hidden_alias_cloud_and_unreadable_files(self):
        path = self.root / "样本.txt"
        file = info(stat.S_IFREG)
        self.assertFalse(self.platform.protected_file(path, file))
        for key in ("special", "cloud", "hidden", "local"):
            self.flags.return_value = dict(LOCAL, **{key: not LOCAL[key]})
            self.assertTrue(self.platform.protected_file(path, file))
        self.flags.return_value = LOCAL
        self.access.return_value = False
        self.assertTrue(self.platform.protected_file(path, file))

    def test_history_cannot_force_read_of_placeholder(self):
        with patch("platforms.macos.metadata", return_value=info(stat.S_IFREG, policy._DATALESS)):
            with self.assertRaises(ValueError):
                self.platform.file_info(self.root / "文档" / "doc.txt")


class FoundationTests(unittest.TestCase):
    def setUp(self):
        ns = Mock()
        for attr in ("IsHidden", "IsUbiquitousItem", "VolumeIsLocal", "VolumeIsReadOnly",
                     "IsPackage", "IsAliasFile"):
            setattr(ns, "NSURL" + attr + "Key", attr)
        self.enterContext(patch.dict(sys.modules, Foundation=ns))
        self.fetch = ns.NSURL.fileURLWithPath_isDirectory_.return_value.resourceValuesForKeys_error_
        self.path = PurePosixPath("/Users/private-user/private-folder")

    def test_directory_and_file_use_distinct_keys(self):
        self.fetch.side_effect = lambda keys, error: (
            {key: key in ("VolumeIsLocal", "IsAliasFile") for key in keys}, None)
        self.assertEqual(policy._native_flags(self.path, True), LOCAL)
        self.assertEqual(policy._native_flags(self.path, False), dict(LOCAL, special=True))

    def check_failure(self, directory, diagnostic):
        try:
            policy._native_flags(self.path, directory)
        except ValueError as exc:
            self.assertIn(f"[macOS {diagnostic}]", str(exc))
            self.assertNotIn("private-", traceback.format_exc())
        else:
            self.fail("Unsafe metadata was accepted")

    def test_missing_resource_values_fail_closed(self):
        for result, reason in ((({}, None), "hidden:missing"),
                               ((None, str(self.path)), "resource-error"),
                               ((None, None), "no-values")):
            with self.subTest(reason=reason):
                self.fetch.return_value = result
                self.check_failure(True, "directory " + reason)

    def test_attribute_diagnostics_do_not_disclose_values(self):
        for directory, special in ((True, "IsPackage"), (False, "IsAliasFile")):
            kind = "directory" if directory else "file"
            fields = dict(hidden="IsHidden", cloud="IsUbiquitousItem", local="VolumeIsLocal",
                          readonly="VolumeIsReadOnly", special=special)
            for name, key in fields.items():
                for reason in ("missing", "null", "invalid"):
                    with self.subTest(kind=kind, name=name, reason=reason):
                        values = dict.fromkeys(fields.values(), False)
                        if reason == "missing":
                            del values[key]
                        else:
                            values[key] = None if reason == "null" else "private-value"
                        self.fetch.return_value = values, None
                        self.check_failure(directory, f"{kind} {name}:{reason}")

    def test_native_exception_text_is_suppressed(self):
        self.fetch.side_effect = RuntimeError(str(self.path))
        self.check_failure(True, "directory resource-call")


@unittest.skipUnless(sys.platform == "darwin", "requires real macOS")
class NativePolicyTests(unittest.TestCase):
    def test_real_local_preview_and_symlink(self):
        platform = MacOSPlatform.for_native_tests()
        with tempfile.TemporaryDirectory(dir=platform.policy.home) as tmp:
            root = Path(tmp)
            source = root / "本地.txt"
            source.write_bytes(b"abc")
            (root / ".hidden").write_bytes(b"skip")
            (root / "alias").symlink_to(source)
            self.assertEqual(list(organizer.preview(platform, root)),
                             [(source, root / "文档" / source.name)])
            with platform.directory_lock(root) as guard:
                guard.prepare(organizer.snapshot(platform, root, [(source, root / "文档" / source.name)]))
            self.assertFalse((root / ".filesorter").exists())
            (root / "文档").symlink_to(root, target_is_directory=True)
            with self.assertRaises(ValueError):
                list(organizer.preview(platform, root))
