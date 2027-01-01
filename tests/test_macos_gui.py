"""Mac desktop branch on a real Tk window. Run separately from headless tests."""
from pathlib import Path
import os
import runpy
import sys
import tempfile
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
sys.path.insert(0, str(SRC))
ui = runpy.run_path(str(SRC / "FileSorter.pyw"))
Desktop = ui["Desktop"]
core = ui["core"]


class BundleEntry(unittest.TestCase):
    def test_source_and_full_bundle_start_without_key_access(self):
        from platforms.macos import MacOSPlatform
        from platforms.macos_local_keys import MacOSLocalKeyStore
        from platforms.macos_policy import MacOSPolicy
        create = ui["create_desktop"]
        for frozen in (False, True):
            constructor = Mock()
            with self.subTest(frozen=frozen), \
                    patch.dict(create.__globals__, IS_MAC=True, Desktop=constructor), \
                    patch.object(sys, "frozen", frozen, create=True), \
                    patch.object(sys, "_filesorter_mac_full", False, create=True), \
                    patch.object(MacOSPolicy, "native", return_value=object()) as policy, \
                    patch.object(MacOSLocalKeyStore, "for_new_batch") as access:
                if frozen:
                    runpy.run_path(str(SRC.parent / "packaging" / "macos_full.py"))
                create()
                policy.assert_called_once_with()
                access.assert_not_called()
                flow = constructor.call_args.kwargs["mac_flow"]
                self.assertIs(type(flow.platform), MacOSPlatform)
                self.assertIs(flow.platform.policy, policy.return_value)
                self.assertIsInstance(flow.store, MacOSLocalKeyStore)
                self.assertEqual(flow.exclude, frozenset(ui["EXCLUDED"]))

    def test_frozen_mac_only_injects_read_only_adapter(self):
        from platforms.macos import MacOSPreviewPlatform
        from platforms.macos_policy import MacOSPolicy
        create = ui["create_desktop"]
        constructor = Mock()
        policy = object()
        original = core.platform
        with patch.dict(create.__globals__, IS_MAC=True, Desktop=constructor), \
                patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "argv", ["FileSorter", "--full"]), \
                patch.object(MacOSPolicy, "native", return_value=policy):
            create()
        adapter = constructor.call_args.kwargs["preview_platform"]
        constructor.assert_called_once_with(preview_platform=adapter)
        self.assertIsInstance(adapter, MacOSPreviewPlatform)
        self.assertIs(adapter.policy, policy)
        self.assertIs(core.platform, original)
        with self.assertRaises(PermissionError):
            adapter.directory_lock(HERE)

    def test_invalid_home_stops_bundle_startup(self):
        from platforms.macos_policy import MacOSPolicy
        create = ui["create_desktop"]
        constructor = Mock()
        with patch.dict(create.__globals__, IS_MAC=True, Desktop=constructor), \
                patch.object(sys, "frozen", True, create=True), \
                patch.object(MacOSPolicy, "native", side_effect=ValueError("home")), \
                patch.object(ui["messagebox"], "showerror") as error:
            with self.assertRaises(SystemExit):
                create()
        error.assert_called_once()
        constructor.assert_not_called()

    def test_windows_startup_does_not_enable_mac_workflow(self):
        create = ui["create_desktop"]
        constructor = Mock()
        with patch.dict(create.__globals__, IS_MAC=False, Desktop=constructor), \
                patch.object(sys, "_filesorter_mac_full", True, create=True):
            create()
        constructor.assert_called_once_with()


class WindowFixture(unittest.TestCase):
    full = False

    @classmethod
    def setUpClass(cls):
        # Run the Tk widgets even on Windows, without substituting Aqua key bindings.
        cls.enterClassContext(patch.dict(Desktop.__init__.__globals__, IS_MAC=True))
        cls.app = Desktop(mac_flow=Mock() if cls.full else None)
        cls.addClassCleanup(cls.app.destroy)
        cls.errors = []
        cls.app.report_callback_exception = lambda *exc: cls.errors.append(exc)
        cls.app.attributes("-alpha", 0)
        cls.app.deiconify()
        cls.app.update()

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory(dir=HERE))
        self.root = Path(self.tmp)
        self.pick = self.enterContext(patch.object(ui["filedialog"], "askdirectory",
                                                   return_value=str(self.root)))
        self.error = self.enterContext(patch.object(ui["messagebox"], "showerror"))
        self.ask = self.enterContext(patch.object(ui["messagebox"], "askokcancel"))
        self.adapter = Mock(policy=object())
        self.adapter.linked.return_value = self.adapter.protected_file.return_value = False
        self.adapter.directory_id.return_value = (1, 42)
        self.enterContext(patch.object(core, "platform", self.adapter))
        self.app.folder = None
        self.app.reset()
        self.app.update()

    def wait(self, timeout=5):
        until = time.monotonic() + timeout
        while self.app.busy and time.monotonic() < until:
            self.app.update()
            time.sleep(.01)
        self.app.update()
        self.assertFalse(self.errors)
        self.assertFalse(self.app.busy)

class PreviewWindow(WindowFixture):
    def test_preview_edition_has_no_undo_menu(self):
        self.assertIn("只读预览", self.app.title())
        self.assertEqual(self.app.file_menu.index("end"), 1)
        if self.app.aqua:
            self.assertFalse(self.app.bind("<Command-z>"))

    def test_closed_gate(self):
        self.adapter.policy = None
        self.app.reset()
        self.assertIn("尚未完成", self.app.status.cget("text"))
        self.assertIn("尚未开放", self.app.path.get())
        self.app.file_menu.invoke(0)
        self.app.select()
        self.pick.assert_not_called()
        for b in (self.app.choose, self.app.undo, self.app.refresh, self.app.start):
            self.assertTrue(b.instate(["disabled"]))

    def test_choose_cancel_refresh_and_no_write(self):
        src = self.root / ("旅行相册" * 5 + ".jpg")
        src.write_bytes(b"abc")
        self.app.file_menu.invoke(0)
        self.wait()
        self.error.assert_not_called()
        self.assertTrue(self.pick.call_args.kwargs["mustexist"])
        self.assertEqual(self.app.folder, self.root)
        self.assertEqual(self.app.rows[0][:2], (src.name, str(Path("图片") / src.name)))
        self.assertEqual(self.app.rows[0][2], "仅预览")
        self.assertIn("未移动", self.app.status.cget("text"))
        self.pick.return_value = ""
        self.app.choose.invoke()
        self.assertEqual(self.app.folder, self.root)
        self.assertEqual(len(self.app.rows), 1)
        self.app.file_menu.invoke(1)
        self.wait()
        self.app.confirm()
        self.app.preview_undo()
        self.assertTrue(self.app.start.instate(["disabled"]))
        self.assertTrue(self.app.undo.instate(["disabled"]))
        self.ask.assert_not_called()
        self.adapter.directory_lock.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [src])
        self.assertEqual(src.read_bytes(), b"abc")

    def test_permission_revoked(self):
        (self.root / "1.txt").write_bytes(b"x")
        self.app.choose.invoke()
        self.wait()
        self.assertTrue(self.app.rows)
        self.adapter.check_folder.side_effect = PermissionError("denied")
        self.app.refresh.invoke()
        self.wait()
        self.assertIn("访问权限", self.error.call_args.args[1])
        self.assertFalse(self.app.rows)
        self.assertIsNone(self.app.plan)

    def test_shortcuts_respect_dialog_and_busy(self):
        dialog = self.app.show_about()
        try:
            dialog.attributes("-alpha", 0)
            self.assertFalse(self.app.native_icons)
            self.assertEqual(self.app.shortcut(self.app.choose), "break")
            self.pick.assert_not_called()
        finally:
            dialog.destroy()
        self.app.busy = True
        try:
            self.app.shortcut(self.app.choose)
            self.pick.assert_not_called()
            with patch.object(ui["messagebox"], "showinfo") as info:
                self.app.close_window()
                info.assert_called_once()
        finally:
            self.app.busy = False

    def test_minimum_window_and_scroll(self):
        self.app.geometry("%dx%d" % self.app.minsize())
        for n in range(30):
            (self.root / f"文件{n}.txt").write_bytes(b"x")
        self.app.choose.invoke()
        self.wait()
        self.assertGreater(self.app.table.winfo_width(), self.app.px(500))
        self.assertGreater(self.app.visible, 1)
        self.assertTrue(self.app.choose.winfo_ismapped())
        self.app.wheel(SimpleNamespace(delta=-2))
        self.assertEqual(self.app.offset, 2)
        self.app.wheel(SimpleNamespace(delta=0))
        self.assertEqual(self.app.offset, 2)
        self.app.wheel(SimpleNamespace(delta=5))
        self.assertEqual(self.app.offset, 0)

    def test_directory_replaced(self):
        self.adapter.directory_id.side_effect = [(1, 42), (1, 43)]
        self.app.choose.invoke()
        self.wait()
        self.assertIn("目录发生变化", self.error.call_args.args[1])
        self.assertIsNone(self.app.plan)

class MacWindow(WindowFixture):
    full = True

    def enable_transactions(self):
        from platforms.macos_policy import MacOSPolicy
        if sys.platform == "darwin":
            from platforms.macos import MacOSPlatform, MacOSWriteSession as Session
            platform = MacOSPlatform.for_native_tests()
            self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=platform.policy.home)))
            self.pick.return_value = str(self.root)
        else:
            from platforms.windows import WindowsPlatform, WindowsWriteSession as Session
            platform = WindowsPlatform()
        self.session = Session
        self.store = Mock()
        self.store.read.return_value = bytes(range(32))
        create = ui["create_desktop"]
        constructor = Mock()
        with patch.dict(create.__globals__, Desktop=constructor), \
                patch.object(MacOSPolicy, "native", return_value=object()), \
                patch("platforms.macos.MacOSPlatform", return_value=platform), \
                patch("platforms.macos_local_keys.MacOSLocalKeyStore", return_value=self.store):
            create()
        flow = constructor.call_args.kwargs["mac_flow"]
        self.enterContext(patch.object(self.app, "mac_flow", flow))
        self.ask.return_value = True
        self.app.reset()
        self.src = self.root / "1.txt"
        self.src.write_bytes(b"one")
        self.logs = self.root / ".filesorter"
        self.dest = self.root / "文档" / self.src.name

    def click(self, button, *, error=False, timeout=5):
        self.error.reset_mock()
        self.assertFalse(button.instate(["disabled"]))
        button.invoke()
        self.wait(timeout)
        if error:
            self.error.assert_called_once()
        else:
            self.assertIsNone(self.error.call_args, self.error.call_args)

    def test_undo_menu_previews_only_and_refresh_returns_to_sort(self):
        self.enable_transactions()
        menu = self.app.file_menu
        self.assertIn(core.VERSION, self.app.title())
        self.assertNotIn("只读", self.app.title())
        self.assertEqual(str(menu.entrycget(2, "state")), "disabled")
        self.assertEqual(menu.entrycget(2, "accelerator"), "Command+Z")
        self.click(self.app.choose)
        self.click(self.app.start)
        self.ask.reset_mock()
        menu.invoke(2)
        self.wait()
        self.ask.assert_not_called()
        self.assertTrue(self.dest.exists())
        self.assertEqual(self.app.start.cget("text"), "确认恢复")
        self.assertIn("撤销预览", self.app.status.cget("text"))
        menu.invoke(1)
        self.wait()
        self.assertEqual(self.app.start.cget("text"), "开始整理")
        self.assertTrue(self.app.start.instate(["disabled"]))
        self.assertTrue(self.dest.exists())

    def test_v4_confirm_cancel_and_undo(self):
        from core.history_v4 import decode
        self.enable_transactions()
        self.click(self.app.choose)
        self.ask.return_value = False
        self.click(self.app.start)
        self.assertFalse(self.logs.exists())
        self.assertTrue(self.src.exists())
        self.store.read.assert_not_called()
        self.store.for_new_batch.assert_not_called()
        self.ask.return_value = True
        self.click(self.app.start)
        self.store.for_new_batch.assert_called_once_with(allow_create=True)
        self.assertEqual(self.dest.read_bytes(), b"one")
        record, = self.logs.glob("*.v4.json")
        raw = record.read_bytes()
        self.assertEqual(len(decode(raw).files), 1)
        self.click(self.app.undo)
        self.assertEqual(self.app.rows[0][1], self.src.name)
        self.assertTrue(self.dest.exists())
        self.click(self.app.start)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(record.with_suffix(".undone").read_bytes(), raw)
        self.click(self.app.undo)
        self.assertIn("没有可撤销", self.app.status.cget("text"))
        self.assertTrue(self.app.start.instate(["disabled"]))
        self.store.for_new_batch.assert_called_once()

    def test_v4_stale_preview_and_key_denial(self):
        from platforms.macos_keys import KeyStoreError
        self.enable_transactions()
        self.click(self.app.choose)
        self.src.write_bytes(b"changed")
        self.click(self.app.start, error=True)
        self.store.for_new_batch.assert_not_called()
        self.click(self.app.refresh)
        self.store.for_new_batch.side_effect = KeyStoreError("本机密钥访问被拒绝")
        self.click(self.app.start, error=True)
        self.assertIn("请勿删除或替换历史记录", self.error.call_args.args[1])
        self.assertIsNone(self.app.plan)
        self.assertTrue(self.app.start.instate(["disabled"]))
        self.assertFalse(self.logs.exists())
        self.assertEqual(self.src.read_bytes(), b"changed")

    def test_v4_wrong_key_cannot_trigger_new_key(self):
        self.enable_transactions()
        self.click(self.app.choose)
        self.click(self.app.start)
        self.store.for_new_batch.reset_mock()
        self.store.read.return_value = b"Z" * 32
        self.click(self.app.undo, error=True)
        self.assertTrue(self.app.start.instate(["disabled"]))
        self.assertEqual(self.dest.read_bytes(), b"one")
        self.store.for_new_batch.assert_not_called()

    def test_v4_file_added_after_preview(self):
        self.enable_transactions()
        self.click(self.app.choose)
        extra = self.root / "new.txt"
        extra.write_bytes(b"new")
        self.click(self.app.start, error=True)
        self.store.for_new_batch.assert_not_called()
        self.assertFalse(self.logs.exists())
        self.assertTrue(extra.exists() and self.src.exists())

    def test_v4_previous_edit_blocks_undo_but_allows_new_sort(self):
        self.enable_transactions()
        self.click(self.app.choose)
        self.click(self.app.start)
        self.dest.write_bytes(b"edited")
        self.click(self.app.undo, error=True)
        self.src.write_bytes(b"new")
        self.click(self.app.refresh)
        self.click(self.app.start)
        self.store.for_new_batch.assert_called_with(allow_create=False)
        self.assertEqual(self.dest.read_bytes(), b"edited")
        self.assertEqual((self.dest.parent / "1 (1).txt").read_bytes(), b"new")

    def test_v4_changed_history_after_preview(self):
        self.enable_transactions()
        self.click(self.app.choose)
        self.click(self.app.start)
        self.src.with_name("2.txt").write_bytes(b"two")
        self.click(self.app.refresh)
        log, = self.logs.glob("*.json")
        log.write_bytes(log.read_bytes() + b" ")
        self.click(self.app.start, error=True)
        self.assertEqual(self.src.with_name("2.txt").read_bytes(), b"two")
        self.click(self.app.refresh)
        log.write_bytes(b"{")
        self.click(self.app.refresh, error=True)
        self.assertTrue(self.app.start.instate(["disabled"]))

    def test_v4_partial_reopens_as_recovery(self):
        self.enable_transactions()
        second = self.root / "2.txt"
        second.write_bytes(b"two")
        self.click(self.app.choose)
        move = self.session.move_one
        def interrupt(guard, source, target, identity):
            if source.name == second.name:
                raise PermissionError("interrupted")
            move(guard, source, target, identity)
        with patch.object(self.session, "move_one", interrupt):
            self.click(self.app.start, error=True)
        self.assertNotIn("未移动文件", self.app.status.cget("text"))
        second.write_bytes(b"edited")
        self.click(self.app.refresh)
        self.assertEqual(self.app.start.cget("text"), "确认恢复")
        self.assertEqual(len(self.app.rows), 1)
        self.click(self.app.start)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(second.read_bytes(), b"edited")

    def test_v4_record_only_confirmation(self):
        self.enable_transactions()
        self.click(self.app.choose)
        self.click(self.app.start)
        self.click(self.app.undo)
        publish = self.session.publish_record
        def interrupt(guard, source, target):
            if target.suffix == ".undone":
                raise OSError("interrupted")
            publish(guard, source, target)
        with patch.object(self.session, "publish_record", interrupt):
            self.click(self.app.start, error=True)
        self.click(self.app.refresh)
        self.assertFalse(self.app.rows)
        self.assertEqual(self.app.start.cget("text"), "完成记录")
        self.ask.return_value = False
        self.click(self.app.start)
        self.assertTrue(list(self.logs.glob("*.restoring")))
        self.ask.return_value = True
        with patch.object(self.session, "move_one", side_effect=AssertionError):
            self.click(self.app.start)
        self.assertTrue(list(self.logs.glob("*.undone")))
        self.assertEqual(self.src.read_bytes(), b"one")

    def test_bulk_round_trip_and_busy_controls(self):
        self.enable_transactions()
        files = {self.src: b"one"}
        for n in range(119):
            ext = ("jpg", "txt", "mp3", "zip")[n % 4]
            path = self.root / f"测试 文件 {n}.{ext}"
            files[path] = bytes([n])
            path.write_bytes(files[path])
        self.click(self.app.choose, timeout=30)
        self.assertEqual(len(self.app.rows), len(files))
        self.assertEqual({self.root / row[0] for row in self.app.rows}, set(files))
        reached, resume = Event(), Event()
        move = self.session.move_one
        def pause(guard, source, target, identity):
            if not reached.is_set():
                reached.set()
                if not resume.wait(10):
                    raise TimeoutError("Tk did not resume the worker")
            move(guard, source, target, identity)
        ticks = []
        labels = []
        def tick():
            if self.app.busy:
                if reached.is_set():
                    labels.append(self.app.status.cget("text"))
                    ticks.append(self.app.progress.winfo_ismapped())
                    if len(ticks) >= 3 and "整理中" in labels[-1]:
                        resume.set()
                        return
                self.app.after(15, tick)
        with patch.object(self.session, "move_one", pause):
            self.app.start.invoke()
            try:
                self.assertTrue(self.app.busy)
                for button in (self.app.choose, self.app.refresh, self.app.start, self.app.undo):
                    self.assertTrue(button.instate(["disabled"]))
                self.app.file_menu.invoke(0)
                self.assertEqual(str(self.app.file_menu.entrycget(2, "state")), "disabled")
                self.pick.assert_called_once()
                self.app.confirm()
                self.ask.assert_called_once()
                self.app.after(15, tick)
                self.wait(60)
            finally:
                resume.set()
        self.error.assert_not_called()
        self.assertGreaterEqual(len(ticks), 3)
        self.assertTrue(all(ticks))
        self.assertIn("1/120", labels[-1])
        self.assertIn(self.app.rows[0][0], labels[-1])
        self.assertIn("已整理 120", self.app.status.cget("text"))
        self.assertTrue(self.app.start.instate(["disabled"]))
        self.assertFalse(self.app.progress.winfo_ismapped())
        for src, dst, state, *_ in self.app.rows:
            self.assertEqual(state, "已整理")
            self.assertFalse((self.root / src).exists())
            self.assertEqual((self.root / dst).read_bytes(), files[self.root / src])
        self.click(self.app.undo, timeout=30)
        self.click(self.app.start, timeout=60)
        self.assertIn("已恢复 120", self.app.status.cget("text"))
        self.assertEqual({p: p.read_bytes() for p in files}, files)
        self.assertEqual(len(self.app.rows), 120)
        for src, _, state, *_ in self.app.rows:
            self.assertEqual(state, "已恢复")
            self.assertFalse((self.root / src).exists())

    def test_interrupted_undo_cancel_and_resume(self):
        self.enable_transactions()
        second = self.root / "2.txt"
        second.write_bytes(b"two")
        self.click(self.app.choose)
        self.click(self.app.start)
        self.click(self.app.undo)
        move = self.session.move_one
        restored = []
        def interrupt(guard, source, target, identity):
            if restored:
                raise PermissionError("interrupted")
            move(guard, source, target, identity)
            restored.append(target.name)
        with patch.object(self.session, "move_one", interrupt):
            self.click(self.app.start, error=True)
        self.assertIn("操作中断", self.app.status.cget("text"))
        self.assertTrue(self.app.start.instate(["disabled"]))
        self.assertTrue(list(self.logs.glob("*.restoring")))
        self.click(self.app.choose)
        self.assertIn("待恢复 1 个", self.app.status.cget("text"))
        row, = self.app.rows
        self.assertNotIn(row[1], restored)
        self.ask.return_value = False
        self.click(self.app.start)
        self.assertEqual(self.ask.call_args.kwargs["default"], "cancel")
        self.assertFalse((self.root / row[1]).exists())
        self.ask.return_value = True
        self.click(self.app.start)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(second.read_bytes(), b"two")
        self.assertTrue(list(self.logs.glob("*.undone")))

    def test_late_sort_collision_requires_new_preview_and_preserves_both(self):
        self.enable_transactions()
        self.dest.parent.mkdir()
        self.click(self.app.choose)
        self.dest.write_bytes(b"existing")
        self.click(self.app.start, error=True)
        self.store.for_new_batch.assert_not_called()
        self.assertFalse(self.logs.exists())
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(self.dest.read_bytes(), b"existing")
        self.click(self.app.refresh)
        alternate = self.dest.with_name("1 (1).txt")
        self.assertEqual(self.app.rows[0][1], str(alternate.relative_to(self.root)))
        self.click(self.app.start)
        self.assertEqual(alternate.read_bytes(), b"one")
        self.click(self.app.undo)
        self.click(self.app.start)
        self.assertFalse(alternate.exists())
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(self.dest.read_bytes(), b"existing")

    def test_sort_collision_at_move_preserves_pending_plan(self):
        self.enable_transactions()
        self.dest.parent.mkdir()
        self.click(self.app.choose)
        move = self.session.move_one

        def collide(guard, source, target, identity):
            with target.open("xb") as stream:
                stream.write(b"other")
            move(guard, source, target, identity)

        with patch.object(self.session, "move_one", collide):
            self.click(self.app.start, error=True)
        pending, = self.logs.glob("*.pending")
        raw = pending.read_bytes()
        self.click(self.app.refresh, error=True)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(self.dest.read_bytes(), b"other")
        self.assertEqual(pending.read_bytes(), raw)
        saved = self.dest.with_name("saved.txt")
        self.dest.rename(saved)
        self.click(self.app.refresh)
        self.assertEqual(self.app.start.cget("text"), "完成记录")
        with patch.object(self.session, "move_one", side_effect=AssertionError):
            self.click(self.app.start)
        self.assertEqual(pending.with_suffix(".failed").read_bytes(), raw)
        self.assertEqual(saved.read_bytes(), b"other")
        self.assertEqual(self.src.read_bytes(), b"one")

    def test_same_size_same_mtime_edit_after_sort_preview(self):
        self.enable_transactions()
        self.click(self.app.choose)
        before = self.src.stat()
        self.src.write_bytes(b"two")
        os.utime(self.src, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(self.src.stat().st_mtime_ns, before.st_mtime_ns)
        self.click(self.app.start, error=True)
        self.store.for_new_batch.assert_not_called()
        self.assertFalse(self.logs.exists())
        self.assertEqual(self.src.read_bytes(), b"two")
        self.assertFalse(self.dest.exists())

    def test_original_reoccupied_after_undo_preview_blocks_entire_batch(self):
        self.enable_transactions()
        second = self.root / "2.txt"
        second.write_bytes(b"two")
        self.click(self.app.choose)
        self.click(self.app.start)
        record, = self.logs.glob("*.v4.json")
        raw = record.read_bytes()
        self.click(self.app.undo)
        second.write_bytes(b"new")
        self.click(self.app.start, error=True)
        self.click(self.app.undo, error=True)
        self.assertFalse(self.src.exists())
        self.assertEqual(second.read_bytes(), b"new")
        self.assertEqual(self.dest.read_bytes(), b"one")
        self.assertEqual(self.dest.with_name(second.name).read_bytes(), b"two")
        self.assertEqual(record.read_bytes(), raw)
        saved = self.root / "saved.txt"
        second.rename(saved)
        self.click(self.app.undo)
        self.click(self.app.start)
        self.assertEqual(saved.read_bytes(), b"new")
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(second.read_bytes(), b"two")

    def test_conflict_during_undo_resumes_only_remaining_file(self):
        self.enable_transactions()
        second = self.root / "2.txt"
        second.write_bytes(b"two")
        self.click(self.app.choose)
        self.click(self.app.start)
        self.click(self.app.undo)
        move = self.session.move_one

        def collide(guard, source, target, identity):
            if target == second:
                with target.open("xb") as stream:
                    stream.write(b"other")
            move(guard, source, target, identity)

        with patch.object(self.session, "move_one", collide):
            self.click(self.app.start, error=True)
        restoring, = self.logs.glob("*.restoring")
        raw = restoring.read_bytes()
        self.click(self.app.refresh, error=True)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(second.read_bytes(), b"other")
        self.assertEqual(self.dest.with_name(second.name).read_bytes(), b"two")
        self.assertEqual(restoring.read_bytes(), raw)
        saved = self.root / "saved.txt"
        second.rename(saved)
        self.click(self.app.choose)
        self.assertEqual([row[1] for row in self.app.rows], [second.name])
        self.click(self.app.start)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(second.read_bytes(), b"two")
        self.assertEqual(saved.read_bytes(), b"other")
        self.assertEqual(restoring.with_suffix(".undone").read_bytes(), raw)

    def test_sort_interrupted_after_move_before_completion_record(self):
        self.enable_transactions()
        self.click(self.app.choose)
        publish = self.session.publish_record

        def interrupt(guard, source, target):
            if target.suffix == ".json":
                raise OSError("interrupted")
            publish(guard, source, target)

        with patch.object(self.session, "publish_record", interrupt):
            self.click(self.app.start, error=True)
        pending, = self.logs.glob("*.pending")
        raw = pending.read_bytes()
        self.assertEqual(self.dest.read_bytes(), b"one")
        self.assertFalse(self.src.exists())
        self.click(self.app.choose)
        self.assertEqual(self.app.start.cget("text"), "确认恢复")
        self.click(self.app.start)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertFalse(self.dest.exists())
        self.assertEqual(pending.with_suffix(".undone").read_bytes(), raw)

    def test_same_size_same_mtime_edit_after_undo_preview(self):
        self.enable_transactions()
        self.click(self.app.choose)
        self.click(self.app.start)
        self.click(self.app.undo)
        before = self.dest.stat()
        self.dest.write_bytes(b"two")
        os.utime(self.dest, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(before.st_mtime_ns, self.dest.stat().st_mtime_ns)
        self.click(self.app.start, error=True)
        self.assertFalse(self.src.exists())
        self.assertEqual(self.dest.read_bytes(), b"two")
        self.assertIsNone(self.app.plan)
        self.click(self.app.undo, error=True)
        self.assertIn("未移动文件", self.app.status.cget("text"))

    def test_zero_move_failure_keeps_previous_undo(self):
        self.enable_transactions()
        self.click(self.app.choose)
        self.click(self.app.start)
        extra = self.root / "2.txt"
        extra.write_bytes(b"two")
        self.click(self.app.refresh)
        with patch.object(self.session, "move_one", side_effect=PermissionError("denied")):
            self.click(self.app.start, error=True)
        self.assertTrue(list(self.logs.glob("*.failed")))
        self.click(self.app.undo)
        self.assertEqual([row[1] for row in self.app.rows], [self.src.name])
        self.click(self.app.start)
        self.assertEqual(self.src.read_bytes(), b"one")
        self.assertEqual(extra.read_bytes(), b"two")

    @unittest.skipUnless(sys.platform == "darwin", "requires real macOS Aqua")
    def test_native_bindings(self):
        self.assertTrue(self.app.aqua)
        for key in ("o", "r", "w", "z"):
            self.assertTrue(self.app.bind("<Command-" + key + ">"))
        self.assertTrue(self.app.tk.call("info", "commands", "::tk::mac::Quit"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
