"""watch는 데이터 폴더마다 하나만, 두 번째로 켜면 켜져 있는 것을 끝낼 수 있다(tracker/instance.py).

이름 있는 뮤텍스·이벤트는 진짜 Windows 것을 쓰되, 이름이 데이터 폴더의 해시라 시험마다 새 임시 폴더를 주면
사용자의 watch(실제 데이터 폴더)와 겹치지 않는다. 창은 띄우지 않는다(묻는 창은 가짜)."""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

if sys.platform == "win32":
    from tracker import instance, paths, settings
    from tracker import __main__ as M
    from tracker.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class OneWatchPerDataFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def claim(self, folder=None):
        inst = instance.claim(folder or self.tmp)
        if inst is not None:
            self.addCleanup(inst.close)
        return inst

    def test_second_claim_in_the_same_folder_is_refused(self):
        first = self.claim()
        self.assertIsNotNone(first)
        self.assertIsNone(instance.claim(self.tmp))
        self.assertIsNone(instance.claim(self.tmp.upper() + os.sep))    # 같은 폴더의 다른 표기
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        self.assertIsNotNone(self.claim(other))                         # 다른 데이터 폴더는 따로
        first.close()
        self.assertIsNotNone(self.claim())                              # 끝나면 다시 켤 수 있다

    def test_names_do_not_carry_the_path(self):
        mutex, event = instance.names(r"C:\Users\someone\AppData\Local\poe2-tracker")
        self.assertTrue(mutex.startswith("Local\\poe2-tracker-watch-") and event.startswith("Local\\poe2-tracker-quit-"))
        self.assertNotIn("someone", mutex + event)

    def test_quit_request_reaches_the_running_one_once(self):
        inst = self.claim()
        got = threading.Event()
        calls = []
        inst.listen(lambda: (calls.append(1), got.set()))
        self.assertTrue(instance.request_quit(self.tmp))
        self.assertTrue(got.wait(5))
        inst.thread.join(2)
        self.assertEqual(calls, [1])

    def test_no_running_one_means_no_request(self):
        self.assertFalse(instance.request_quit(self.tmp))

    def test_close_wakes_the_waiter_without_quitting(self):
        inst = self.claim()
        calls = []
        inst.listen(lambda: calls.append(1))
        inst.close()
        self.assertFalse(inst.thread.is_alive())
        self.assertEqual(calls, [])


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class SecondLaunch(unittest.TestCase):
    """두 번째로 켠 watch: 기록을 건드리지 않고 묻기만 한다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {paths.ENV: self.tmp})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = settings.load(ROOT)
        self.cfg["league"] = "Standard"
        store = Store(paths.path("db"), "Standard")
        bid, _ = store.start_recording("2026-12-11 10:00:00")
        store.db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, seconds, deaths, status)"
                         " VALUES (?, 'MapA', 1, 80, '2026-12-11 10:05:00', 0, 0, 'active')", (bid,))
        store.db.commit()
        store.db.close()

    def run_status(self):
        store = Store(paths.path("db"), "Standard")
        try:
            return store.db.execute("SELECT status FROM runs").fetchone()[0]
        finally:
            store.db.close()

    def test_second_watch_leaves_the_running_one_alone(self):
        first = instance.claim(paths.data_dir())
        self.addCleanup(first.close)
        asked = []
        with mock.patch.object(M, "already_running", lambda cfg: asked.append(cfg["league"])), \
                contextlib.redirect_stdout(io.StringIO()):
            M.watch(self.cfg, False, overlay=False)
        self.assertEqual(asked, ["Standard"])
        self.assertEqual(self.run_status(), "active")      # 켜져 있는 watch의 진행 중인 판을 중단으로 바꾸지 않았다

    def test_dialog_shows_what_would_be_lost_and_sends_quit(self):
        seen, sent = [], []
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            M.already_running(self.cfg, ask=lambda lines: seen.append(lines) or "quit",
                              request=lambda folder: sent.append(folder) or True)
        lines = seen[0]
        self.assertEqual(lines[0], "poe2-tracker가 이미 켜져 있습니다.")
        self.assertIn("맵 안입니다(MapA)", lines[2])
        self.assertEqual(sent, [paths.data_dir()])
        self.assertIn("끝내라고 알렸습니다", out.getvalue())

    def test_keep_sends_nothing(self):
        sent = []
        with contextlib.redirect_stdout(io.StringIO()):
            M.already_running(self.cfg, ask=lambda lines: "keep", request=lambda folder: sent.append(folder))
        self.assertEqual(sent, [])

    def test_no_recording_no_loss_line(self):
        lines = instance.dialog_lines({"recording": False, "batch_id": None, "last_run": None, "in_map": False}, None)
        self.assertEqual(len(lines), 3)
        lines = instance.dialog_lines({"recording": True, "batch_id": 4, "last_run": None, "in_map": False}, None)
        self.assertIn("다시 켜면 이어서 기록합니다", lines[2])


if __name__ == "__main__":
    unittest.main()
