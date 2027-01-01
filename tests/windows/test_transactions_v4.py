"""Real Windows sessions, temporary data, deterministic in-memory key and fault injection."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from core import auth_v4, integrity, organizer, transactions_v4 as tx
    from core.history_v4 import Entry, decode
    from platforms.base import FileIdentity, MoveUncertain
    from platforms.windows import WindowsPlatform, WindowsWriteSession as Session


@unittest.skipUnless(os.name == "nt", "Windows session")
class Transactions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / ".filesorter"
        self.platform = WindowsPlatform()
        self.store = Mock()
        self.store.read.return_value = bytes(range(32))
        self.names = ("1.txt", "2.txt", "3.txt")
        for name in self.names:
            (self.root / name).write_bytes(name.encode())

    def run_batch(self):
        rows = list(organizer.preview(self.platform, self.root))
        entries = tuple(Entry((src.name,), (dst.parent.name, dst.name),
                              FileIdentity(*integrity.fingerprint(self.platform, src)))
                        for src, dst in rows)
        return tx.organize(self.platform, self.root, entries,
                           organizer.snapshot(self.platform, self.root, rows), store=self.store)

    def review(self):
        return tx.review(self.platform, self.root, store=self.store)

    def restore(self, preview=None):
        return tx.restore(self.platform, preview or self.review(), store=self.store)

    def fail_move(self, name, *, after=False, error=OSError):
        move = Session.move_one

        def injected(guard, source, target, identity):
            if source.name != name or after:
                move(guard, source, target, identity)
            if source.name == name:
                raise error("interrupted")
        return patch.object(Session, "move_one", injected)

    def fail_publish(self, suffix):
        publish = Session.publish_record

        def injected(guard, source, target):
            if target.suffix == suffix:
                raise OSError("publish")
            publish(guard, source, target)
        return patch.object(Session, "publish_record", injected)

    def original(self):
        for name in self.names:
            self.assertEqual((self.root / name).read_bytes(), name.encode())
            self.assertFalse((self.root / "文档" / name).exists())

    def partial(self):
        with self.fail_move("2.txt"), self.assertRaises(OSError):
            self.run_batch()
        pending, = self.logs.glob("*.pending")
        self.assertEqual(len(decode(pending.read_bytes()).files), 3)
        return pending

    def test_damaged_latest_blocks_new_batch(self):
        sample = next((Path(__file__).resolve().parents[1] / "common/fixtures/v2").glob("*.json"))
        self.logs.mkdir()
        path = self.logs / sample.name
        before = sample.read_bytes().rstrip()[:-1]
        path.write_bytes(before)
        with self.assertRaises(ValueError):
            self.run_batch()
        self.assertEqual(list(self.logs.iterdir()), [path])
        self.assertEqual(path.read_bytes(), before)
        self.original()

    def test_completed_batch_and_undo_barrier(self):
        with patch.object(tx.time, "time_ns", return_value=5):
            first = self.run_batch()
            (self.root / "new.txt").write_bytes(b"new")
            second = self.run_batch()
        self.assertEqual(second.name, "batch-00000000000000000006.v4.json")
        self.assertEqual(self.restore().suffix, ".undone")
        self.assertIsNone(self.review())
        self.assertTrue(first.exists())
        self.assertEqual((self.root / "new.txt").read_bytes(), b"new")

    def test_zero_moves_keeps_previous_undo(self):
        first = self.run_batch()
        (self.root / "new.txt").write_bytes(b"new")
        with self.fail_move("new.txt"), self.assertRaises(OSError):
            self.run_batch()
        self.assertEqual(self.review().plan.filename, first.name)
        self.restore()
        self.original()

    def test_write_and_publish_failure_never_move(self):
        with patch.object(tx.os, "fsync", side_effect=OSError), self.assertRaises(OSError):
            self.run_batch()
        with self.fail_publish(".pending"), self.assertRaises(OSError):
            self.run_batch()
        self.assertEqual(len(list(self.logs.glob("*.stage"))), 2)
        self.assertIsNone(self.review())
        self.original()

    def test_prefix_limits_recovery_without_rewriting_plan(self):
        pending = self.partial()
        raw = pending.read_bytes()
        (self.root / "2.txt").write_bytes(b"edited later")
        plan = self.review()
        self.assertEqual((plan.prefix, len(plan.moves)), (1, 1))
        self.assertEqual(self.restore(plan).read_bytes(), raw)
        self.assertEqual((self.root / "2.txt").read_bytes(), b"edited later")
        self.assertIsNone(self.review())

    def test_invalid_and_missing_receipts(self):
        receipt = self.partial().with_suffix(".prefix")
        preview = self.review()
        original = receipt.read_bytes()
        for raw in (b"", original[:-1], b"\x00\x02" + original[2:], bytes(34)):
            receipt.write_bytes(raw)
            with self.assertRaises(auth_v4.AuthenticationError):
                self.review()
        receipt.unlink()
        with self.assertRaises(ValueError):
            self.restore(preview)
        self.assertIsNone(self.review().prefix)
        self.restore()
        self.original()

    def test_receipt_publish_failure_uses_full_plan(self):
        with self.fail_move("2.txt"), self.fail_publish(".prefix"), self.assertRaises(OSError):
            self.run_batch()
        self.assertIsNone(self.review().prefix)
        self.restore()
        self.original()

    def test_uncertain_move_preserves_full_batch(self):
        with self.fail_move("2.txt", after=True, error=MoveUncertain), self.assertRaises(MoveUncertain):
            self.run_batch()
        self.assertFalse(list(self.logs.glob("*.prefix")))
        self.assertEqual(len(self.review().moves), 2)
        self.restore()
        self.original()

    def test_unexpected_os_error_after_move(self):
        with self.fail_move("2.txt", after=True), self.assertRaises(MoveUncertain):
            self.run_batch()
        self.assertIsNone(self.review().prefix)
        self.restore()
        self.original()

    def test_failed_postcheck(self):
        with patch.object(tx, "_check_moved", side_effect=MoveUncertain), self.assertRaises(MoveUncertain):
            self.run_batch()
        self.assertIsNone(self.review().prefix)
        self.restore()
        self.original()

    def test_complete_publish_interrupted(self):
        with self.fail_publish(".json"), self.assertRaises(OSError):
            self.run_batch()
        self.assertEqual(len(self.review().moves), 3)
        self.restore()
        self.original()

    def test_resume_undo_after_first_rename(self):
        self.run_batch()
        with self.fail_move("1.txt", after=True, error=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.restore()
        preview = self.review()
        self.assertTrue(preview.plan.filename.endswith(".restoring"))
        self.assertEqual([row[0].name for row in preview.moves], ["2.txt", "3.txt"])
        self.restore(preview)
        self.original()

    def test_undo_publish_boundaries(self):
        path = self.run_batch()
        with self.fail_publish(".restoring"), self.assertRaises(OSError):
            self.restore()
        self.assertTrue(path.exists())
        with self.fail_publish(".undone"), self.assertRaises(OSError):
            self.restore()
        self.assertEqual(self.review().moves, ())
        with patch.object(Session, "move_one", side_effect=AssertionError):
            self.assertEqual(self.restore().suffix, ".undone")
        self.original()

    def test_crash_before_first_move(self):
        with self.fail_move("1.txt", error=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_batch()
        self.assertEqual(self.restore().suffix, ".failed")
        self.original()

    def test_ambiguous_or_stale_history(self):
        path = self.run_batch()
        preview = self.review()
        path.with_suffix(".pending").write_bytes(path.read_bytes())
        with self.assertRaises(ValueError):
            self.restore(preview)
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "1.txt").exists())

    def test_receipt_cannot_be_reused_for_another_batch(self):
        first = self.partial()
        proof = first.with_suffix(".prefix").read_bytes()
        self.restore()
        second = self.partial()
        second.with_suffix(".prefix").write_bytes(proof)
        with self.assertRaises(auth_v4.AuthenticationError):
            self.review()
        self.assertTrue(second.exists())

    def test_prefix_stage_collision_never_overwrites(self):
        def conflict(guard, source, target, identity):
            if source.name == "2.txt":
                pending, = self.logs.glob("*.pending")
                pending.with_suffix(".prefix.stage").write_bytes(b"reserved")
                raise OSError("interrupted")
            move(guard, source, target, identity)
        move = Session.move_one
        with patch.object(Session, "move_one", conflict), self.assertRaises(FileExistsError):
            self.run_batch()
        stage, = self.logs.glob("*.stage")
        self.assertEqual(stage.read_bytes(), b"reserved")
        self.assertIsNone(self.review().prefix)
        self.restore()
        self.original()

    def test_multiple_active_unknown_state_and_orphan_receipt(self):
        self.partial()
        for suffix in ("pending", "unknown", "prefix"):
            other = self.logs / ("batch-00000000000000000000.v4." + suffix)
            other.write_bytes(b"other")
            with self.assertRaises(ValueError):
                self.review()
            other.unlink()

    def test_partial_undo_interrupted_keeps_receipt(self):
        with self.fail_move("3.txt"), self.assertRaises(OSError):
            self.run_batch()
        with self.fail_move("2.txt"), self.assertRaises(OSError):
            self.restore()
        (self.root / "3.txt").write_bytes(b"edited")
        preview = self.review()
        self.assertEqual((preview.prefix, len(preview.moves)), (2, 1))
        self.restore(preview)
        self.assertEqual((self.root / "3.txt").read_bytes(), b"edited")
