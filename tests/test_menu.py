"""오버레이의 [통계]·[설정](tracker/menu.py, overlay_view의 메뉴 부분). 띄우는 명령은 가짜이거나, 실제로 띄울 때는
데이터를 건드리지 않는 명령(--help, 없는 명령)만 쓴다."""
import os
import shutil
import sys
import tempfile
import threading
import unittest

from tracker import menu
from tracker import overlay_view as view

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Command(unittest.TestCase):
    def test_source_runs_the_package_with_this_python(self):
        self.assertEqual(menu.command("stats", frozen=False, executable="C:/py/python.exe"),
                         ["C:/py/python.exe", "-m", "tracker", "stats"])

    def test_packaged_program_runs_itself_with_the_command_name(self):
        self.assertEqual(menu.command("setup", frozen=True, executable="C:/app/poe2-tracker.exe"),
                         ["C:/app/poe2-tracker.exe", "setup"])


class FakeProcess:
    def __init__(self):
        self.pid = 1234
        self.done = threading.Event()
        self.code = 0

    def wait(self):
        self.done.wait(5)
        return self.code


class Launch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.logs = os.path.join(tmp, "logs")
        self.ended = []
        self.ended_event = threading.Event()
        self.calls = []

    def on_end(self, *args):
        self.ended.append(args)
        self.ended_event.set()

    def fake_popen(self, process):
        def popen(cmd, **kw):
            self.calls.append((cmd, kw))
            kw["stdout"].write("Traceback\nRuntimeError: 시세를 받지 못함\n")
            return process
        return popen

    def test_one_at_a_time_and_end_is_reported(self):
        process = FakeProcess()
        started = []
        launcher = menu.Launcher(ROOT, self.logs, self.on_end, popen=self.fake_popen(process),
                                 started=started.append, clock=lambda: "2026-12-10 12:00:00")
        self.assertTrue(launcher.start("stats", ("stats",)))
        self.assertTrue(launcher.running("stats"))
        self.assertFalse(launcher.start("stats", ("stats",)))     # 도는 동안 다시 누르면 띄우지 않는다
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(started, [process])
        cmd, kw = self.calls[0]
        self.assertEqual(cmd[-1], "stats")
        self.assertEqual(kw["cwd"], ROOT)
        self.assertEqual(kw["creationflags"], menu.CREATE_NO_WINDOW)
        process.code = 1
        process.done.set()
        self.assertTrue(self.ended_event.wait(5))
        log = os.path.join(self.logs, "stats.log")
        self.assertEqual(self.ended, [("stats", 1, log)])
        self.assertFalse(launcher.running("stats"))
        self.assertEqual(menu.last_line(log), "RuntimeError: 시세를 받지 못함")
        with open(log, encoding="utf-8") as f:
            self.assertTrue(f.readline().startswith("[2026-12-10 12:00:00] "))

    def test_failure_to_start_frees_the_slot(self):
        def broken(cmd, **kw):
            raise OSError("없는 실행 파일")
        launcher = menu.Launcher(ROOT, self.logs, self.on_end, popen=broken)
        with self.assertRaises(OSError):
            launcher.start("setup", ("setup",))
        self.assertFalse(launcher.running("setup"))

    def test_real_process_success_and_failure(self):
        # 데이터를 건드리지 않는 명령: --help(인자 해석에서 끝남)와 없는 명령(인자 오류, 끝 코드 2)
        launcher = menu.Launcher(ROOT, self.logs, self.on_end)
        self.assertTrue(launcher.start("help", ("--help",)))
        self.assertTrue(self.ended_event.wait(30))
        self.assertEqual(self.ended[0][:2], ("help", 0))
        self.ended_event.clear()
        self.assertTrue(launcher.start("bad", ("no-such-command",)))
        self.assertTrue(self.ended_event.wait(30))
        name, code, log = self.ended[1]
        self.assertEqual((name, code), ("bad", 2))
        self.assertIn("invalid choice", menu.last_line(log))

    def test_last_line_of_missing_or_empty_file(self):
        self.assertEqual(menu.last_line(os.path.join(self.logs, "none.log")), "")


class SettingsDiff(unittest.TestCase):
    CFG = {"league": "Standard", "log_path": "C:/a.txt",
           "inventory_grid": {"x": 1, "y": 2, "pitch": 52.6, "cols": 10, "rows": 5}}

    def test_nothing_changed(self):
        self.assertEqual(menu.settings_diff(self.CFG, dict(self.CFG)), (None, "바뀐 설정이 없습니다.", ""))

    def test_grid_is_used_at_once_and_league_log_need_a_restart(self):
        grid = dict(self.CFG["inventory_grid"], x=5)
        fresh = dict(self.CFG, inventory_grid=grid, league="Hardcore", log_path="D:/b.txt")
        new_grid, text, later = menu.settings_diff(self.CFG, fresh)
        self.assertEqual(new_grid, grid)
        self.assertEqual(later, "리그·로그 파일 변경은 프로그램을 끄고 다시 켜야 적용됩니다.")
        self.assertIn("보상을 읽을 칸을 바꿨습니다(바로 적용).", text)


    def test_reminder_switches_are_used_at_once(self):
        fresh = dict(self.CFG, overlay={"capture_banner": False, "icon_capture": True})
        self.assertEqual(menu.settings_diff(self.CFG, fresh), (None, "캡처 알림 띠: 끔(바로 적용).", ""))


class MenuView(unittest.TestCase):
    def test_stats_is_refused_only_in_a_map_while_recording(self):
        self.assertIsNotNone(view.menu_refusal("stats", {"recording": True, "in_map": True}))
        self.assertIsNone(view.menu_refusal("stats", {"recording": True, "in_map": False}))
        self.assertIsNotNone(view.menu_refusal("stats", {"recording": False, "in_map": True}))  # 기록이 꺼져 있어도 맵 안이면
        self.assertIsNone(view.menu_refusal("stats", {"recording": False, "in_map": False}))
        self.assertIsNone(view.menu_refusal("stats", None))      # 상태를 아직 모름
        self.assertIsNone(view.menu_refusal("settings", {"recording": True, "in_map": True}))
        self.assertIsNotNone(view.menu_refusal("glyphs", {"in_map": True}))
        self.assertIsNone(view.menu_refusal("glyphs", {"in_map": False}))

    def test_labels(self):
        self.assertEqual(view.menu_label("stats", False), "통계")
        self.assertEqual(view.menu_label("stats", True), "통계 만드는 중…")
        self.assertEqual(view.menu_label("settings", True), "설정 창 열림")

    def test_popups(self):
        p = view.menu_popup({"name": "stats", "state": "started"}, 6)
        self.assertEqual((p.title, p.tone, p.seconds), ("통계", "gold", 6))
        p = view.menu_popup({"name": "stats", "state": "failed", "text": "x", "log": "L"}, 6)
        self.assertEqual((p.title, p.lines, p.tone, p.seconds), ("통계: 실패", ["x", "자세한 내용: L"], "crit", 12))
        p = view.menu_popup({"name": "settings", "state": "done", "text": "보상을 읽을 칸을 바꿨습니다(바로 적용)."}, 6)
        self.assertEqual(p.lines, ["보상을 읽을 칸을 바꿨습니다(바로 적용)."])
        p = view.menu_popup({"name": "stats", "state": "refused", "text": "맵 안입니다."}, 6)
        self.assertEqual((p.title, p.tone), ("통계", "gold"))       # 거절은 오류가 아니라 안내


if __name__ == "__main__":
    unittest.main()
