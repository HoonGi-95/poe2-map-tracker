"""단축키 진단 줄을 파일(데이터 폴더의 logs/watch.log)에도 남기는 것과, 게임 대신 맨 앞에 온 창을 줄에 적는 것."""
import os
import tempfile
import unittest
from unittest import mock

from tracker import filelog, hotkeys, paths
from test_overlay_view import FakeUser32


class FileLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "logs", "watch.log")

    def tearDown(self):
        self.dir.cleanup()

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()

    def test_writes_lines_with_time(self):
        log = filelog.FileLog(self.path, clock=lambda: 0)
        log.write("[단축키] F3 받음")
        log.write("둘째 줄")
        lines = self.read(self.path)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].endswith(" [단축키] F3 받음"))
        self.assertRegex(lines[0], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ")

    def test_rotates_at_limit_and_keeps_one_old_file(self):
        log = filelog.FileLog(self.path, limit=100)
        for n in range(30):
            log.write(f"줄 {n:02d} " + "x" * 20)
        self.assertLessEqual(os.path.getsize(self.path), 100 + 60)      # 한계를 넘은 뒤 한 줄까지
        self.assertTrue(os.path.isfile(self.path + ".1"))
        self.assertFalse(os.path.exists(self.path + ".2"))
        self.assertTrue(self.read(self.path)[-1].endswith("줄 29 " + "x" * 20))
        both = self.read(self.path + ".1") + self.read(self.path)
        self.assertEqual([int(l.split("줄 ")[1][:2]) for l in both], list(range(30 - len(both), 30)))

    def test_failure_is_reported_once_and_does_not_raise(self):
        warned = []
        blocker = os.path.join(self.dir.name, "file")
        open(blocker, "w").close()
        log = filelog.FileLog(os.path.join(blocker, "watch.log"), warn=warned.append)  # 폴더 자리에 파일
        log.write("a")
        log.write("b")
        self.assertEqual(len(warned), 1)


class FrontNote(unittest.TestCase):
    """게임이 뒤로 가면 무엇이 맨 앞에 왔는지(class 이름) 등록 상태 줄에 적는다. 맨 앞 창이 없으면(NULL) 그렇다고."""

    def test_line_names_the_window_in_front(self):
        logs = []
        loop = hotkeys.HotkeyLoop([("기록", "Ctrl+F3", lambda: None), ("캡처", "F3", lambda: None, "recording")],
                                  log=logs.append, game_class="POEWindowClass", groups_on={"recording"})
        loop._user32 = FakeUser32()
        loop.thread = type("T", (), {"ident": __import__("threading").get_ident()})()
        classes = {1: ("POEWindowClass", False), 2: ("Chrome_WidgetWin_1", False), 3: ("TkTopLevel", True),
                   None: ("", False)}
        with mock.patch.object(hotkeys, "window_class", lambda h: classes[h][0]), \
                mock.patch.object(hotkeys, "own_window", lambda h: classes[h][1]):
            loop.foreground_changed(1)
            self.assertIn("등록된 키: Ctrl+F3, F3 (게임 앞 · 기록 중)", logs[-1])
            loop.foreground_changed(2)
            self.assertIn("게임이 앞에 없어 단축키를 쉬고 있습니다 · 맨 앞 창: Chrome_WidgetWin_1", logs[-1])
            loop.foreground_changed(1)
            loop.foreground_changed(3)          # 우리 창: 상태도, 적어 둔 class도 그대로
            self.assertEqual(loop.front_class, "POEWindowClass")
            loop.foreground_changed(None)       # 맨 앞 창이 없어짐
            self.assertIn("(게임이 앞에 없어 단축키를 쉬고 있습니다 · 맨 앞 창 없음)", logs[-1])


class WatchLogWiring(unittest.TestCase):
    """start_hotkeys가 단축키 스레드의 줄과 키로 한 일의 결과를 화면(log)과 파일 둘 다에 보낸다."""

    def test_hotkey_lines_go_to_watch_log(self):
        import tracker.__main__ as M
        from tracker import settings
        shown = []

        class FakeLoop:
            def __init__(self, bindings, log=print, **kw):
                self.bindings = [tuple(b) + (None,) * (4 - len(b)) for b in bindings]
                self.failed = set()
                self.log = log

            def start(self):
                self.log("[단축키] 등록된 키: Ctrl+F3 (게임 앞 · 기록 꺼짐)")
                return self

            def set_group(self, group, on):
                pass

        # 이 시험만 따로 돌려도 실제 데이터 폴더를 쓰지 않게 자기 임시 폴더를 준다
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ, {paths.ENV: tmp.name}):
            path = os.path.join(paths.path("logs"), M.WATCH_LOG)
            self.assertTrue(path.startswith(tmp.name))
            cfg = settings.load(M.ROOT)
            with mock.patch.object(hotkeys, "HotkeyLoop", FakeLoop):
                loop, actions = M.start_hotkeys(cfg, image="unused.png", log=shown.append)
        loop.log("[단축키] F3 받음")
        actions.log("[실패] 보상을 붙일 판이 없습니다")
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertIn("--- watch 시작 · 게임 창 class POEWindowClass · 키: Ctrl+F3, F3, F4 · 기록 꺼짐", lines[0])
        self.assertTrue(lines[1].endswith("[단축키] 등록된 키: Ctrl+F3 (게임 앞 · 기록 꺼짐)"))
        self.assertTrue(lines[2].endswith("[단축키] F3 받음"))
        self.assertTrue(lines[3].endswith("[실패] 보상을 붙일 판이 없습니다"))
        self.assertEqual(shown, ["[단축키] 등록된 키: Ctrl+F3 (게임 앞 · 기록 꺼짐)", "[단축키] F3 받음",
                                 "[실패] 보상을 붙일 판이 없습니다"])


if __name__ == "__main__":
    unittest.main()
