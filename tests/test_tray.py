"""트레이 아이콘(사용자 결정 2026-12-23). 알림 영역에는 아무것도 올리지 않는다: Shell_NotifyIcon을 가짜로 바꾸고, 메뉴와 확인
창은 띄우지 않는다(실제 아이콘은 docs/overlay.md "트레이 아이콘"의 확인)."""
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes
from unittest import mock

from tracker import __main__ as main
from tracker import overlay_view as view
from tracker import paths, settings, tray
from tracker.store import Store

IN_MAP = {"recording": True, "in_map": True,
          "last_run": {"id": 1, "area": "MapA", "status": "active", "captures": 0, "started_at": "", "ended_at": None}}
OFF = {"recording": False, "in_map": False, "last_run": None}


class FakeShell:
    def __init__(self):
        self.calls = []
        self.ok = True

    def Shell_NotifyIconW(self, action, data):
        d = data._obj
        self.calls.append((action, d.szTip, d.szInfo))
        return self.ok

    def actions(self):
        return [c[0] for c in self.calls]


class Texts(unittest.TestCase):
    def test_tip(self):
        self.assertEqual([tray.tip_text(on) for on in (True, False)], ["poe2-tracker · 기록 중", "poe2-tracker · 기록 꺼짐"])

    def test_quit_text_is_the_overlay_question(self):
        self.assertIsNone(tray.quit_text(OFF))
        self.assertIsNone(tray.quit_text(None))
        self.assertIn(view.quit_question(IN_MAP), tray.quit_text(IN_MAP))

    def test_icon_resource(self):
        for size in (16, 20, 32):
            data = tray.icon_resource(size)
            self.assertEqual(struct.unpack_from("<Iii", data), (40, size, size * 2))
            self.assertEqual(len(data), 40 + size * size * 4 + (size + 31) // 32 * 4 * size)
            pixels = tray.draw(size)
            self.assertEqual(pixels[3], 0)                                          # 모서리는 투명
            self.assertEqual(pixels[(size * (size // 2) + size // 2) * 4 + 3], 255)


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class Icon(unittest.TestCase):
    def setUp(self):
        self.shell, self.calls = FakeShell(), []
        patch = mock.patch.object(tray, "_shell32", lambda: self.shell)
        patch.start()
        self.addCleanup(patch.stop)
        self.state = OFF
        self.logs = []

    def start(self):
        t = tray.Tray(lambda: self.calls.append("stats"), lambda: self.calls.append("quit"), lambda: self.state,
                      log=self.logs.append)
        self.addCleanup(t.stop)
        return t.start()

    def settle(self, t):
        """앞서 부친 메시지가 처리될 때까지 기다린다."""
        t.u.SendMessageW(wintypes.HWND(t.hwnd), 0, 0, 0)
        for _ in range(100):
            before = len(self.shell.calls)
            time.sleep(0.02)
            if len(self.shell.calls) == before:
                return

    def test_shown_and_removed_once(self):
        t = self.start()
        self.assertEqual(self.shell.calls[0][:2], (tray.NIM_ADD, "poe2-tracker · 기록 꺼짐"))
        t.stop()
        t.stop()
        self.assertEqual(self.shell.actions(), [tray.NIM_ADD, tray.NIM_SETVERSION, tray.NIM_DELETE])
        self.assertFalse(t.thread.is_alive())

    def test_tip_changes_only_with_the_recording_state(self):
        t = self.start()
        for on in (False, True, True, True):
            t.set_status(dict(OFF, recording=on))
        self.settle(t)
        self.assertEqual(self.shell.calls[2:], [(tray.NIM_MODIFY, "poe2-tracker · 기록 중", "")])

    def test_explorer_restart_puts_it_back(self):
        t = self.start()
        t._post(t.created)
        self.settle(t)
        self.assertEqual(self.shell.actions()[2:], [tray.NIM_DELETE, tray.NIM_ADD, tray.NIM_SETVERSION])
        t.stop()
        self.assertEqual(self.shell.actions()[-1], tray.NIM_DELETE)

    def test_added_later_when_there_was_no_taskbar(self):
        self.shell.ok = False
        t = self.start()
        self.assertEqual((t.added, len(self.logs)), (False, 1))
        self.shell.ok = True
        t._post(t.created)
        self.settle(t)
        self.assertTrue(t.added)

    def test_not_put_back_after_removal(self):
        t = self.start()
        t.remove()
        t._post(t.created)
        self.settle(t)
        self.assertEqual(self.shell.actions()[-1], tray.NIM_DELETE)

    def test_closing_the_console_removes_it(self):
        t = self.start()
        self.assertFalse(t._on_console(0))      # Ctrl+C: 원래 처리기에 맡긴다
        self.assertTrue(t.added)
        self.assertFalse(t._on_console(2))
        self.assertEqual(self.shell.actions()[-1], tray.NIM_DELETE)

    def test_clicks_open_the_menu_and_moves_do_not(self):
        t = self.start()
        opened = []
        t._menu = lambda x, y: opened.append((x, y))
        for event in (0x0200, 0x0202, 0x0205, tray.NIN_SELECT, tray.WM_CONTEXTMENU, tray.NIN_KEYSELECT):
            t.u.SendMessageW(wintypes.HWND(t.hwnd), tray.WM_ICON, (0xFFFF & -5) | 700 << 16, event | 1 << 16)
        self.assertEqual(opened, [(-5, 700)] * 3)

    def test_quit_asks_only_when_something_is_lost(self):
        t = self.start()
        asked = []
        t.ask = lambda text: asked.append(text) or answer
        t.choose(0)                             # 고르지 않고 닫음
        t.choose(tray.QUIT)
        self.assertEqual((self.calls, asked), (["quit"], []))
        self.state, answer = IN_MAP, False
        t.choose(tray.QUIT)
        self.assertEqual((self.calls, len(asked)), (["quit"], 1))
        answer = True
        t.choose(tray.QUIT)
        self.assertEqual(self.calls, ["quit", "quit"])

    def test_quit_uses_the_last_state_when_it_cannot_be_read(self):
        t = self.start()
        asked = []
        t.ask = lambda text: bool(asked.append(text))
        t.set_status(IN_MAP)
        self.state = None
        t.choose(tray.QUIT)
        self.assertEqual((self.calls, len(asked)), ([], 1))

    def test_only_stats_from_the_tray_are_told(self):
        t = self.start()
        refusal = {"type": "menu", "name": "stats", "state": "refused", "text": "맵 안"}
        t.event(refusal)
        t.choose(tray.STATS)
        t.event({"type": "menu", "name": "update", "state": "progress", "text": "1/2"})
        t.event({"type": "captured"})
        t.event(refusal)
        t.event(refusal)                        # 이미 답한 뒤 오버레이에서 누른 것
        self.settle(t)
        self.assertEqual([c[2] for c in self.shell.calls if c[2]], ["맵 안"])
        t.choose(tray.STATS)
        for state in ("started", "done", "started"):
            t.event({"type": "menu", "name": "stats", "state": state})
        self.settle(t)
        self.assertEqual([c[2] for c in self.shell.calls if c[2]], ["맵 안", view.MENU_TEXT[("stats", "started")][0]])
        self.assertEqual(self.calls, ["stats", "stats"])


class FakeLoop:
    stopped = False

    def call(self, fn, name=""):
        threading.Thread(target=fn).start()
        return True

    def stop(self):
        self.stopped = True


class WithoutOverlay(unittest.TestCase):
    def test_stats_same_condition_and_command(self):
        told, started, in_map = [], [], [True]

        class Launcher:
            def __init__(self, root, logs, on_end, started=None):
                self.on_end = on_end

            def start(self, name, args):
                started.append(args)
                self.on_end(name, 1, os.path.join(tempfile.gettempdir(), "no-such.log"))
                return True
        with mock.patch("tracker.menu.Launcher", Launcher), mock.patch("builtins.print"):
            open_stats = tray.stats_opener(main.ROOT, "logs", lambda: in_map[0], told.append)
            open_stats()
            self.assertEqual((started, told[0]["state"]), ([], "refused"))
            self.assertEqual(told[0]["text"], view.menu_refusal("stats", {"in_map": True}))
            in_map[0] = False
            open_stats()
        self.assertEqual(started, [main.MENU_COMMANDS["stats"]])
        self.assertEqual({e["state"] for e in told[1:]}, {"started", "failed"})

    def test_status_reader(self):
        actions = mock.Mock(status=lambda: OFF)
        self.assertEqual(tray.status_reader(FakeLoop(), actions)(), OFF)
        self.assertIsNone(tray.status_reader(mock.Mock(call=lambda *a: False), actions)())
        self.assertIsNone(tray.status_reader(mock.Mock(call=lambda *a: True), actions, timeout=0.01)())

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_icon_is_removed_when_watch_ends_by_an_error(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        shell, loop, actions = FakeShell(), FakeLoop(), mock.Mock(listeners=[])
        with mock.patch.dict(os.environ, {"POE2_TRACKER_DATA": folder}), mock.patch.object(tray, "_shell32", lambda: shell), \
                mock.patch.object(main, "start_hotkeys", lambda *a, **k: (loop, actions)), mock.patch("builtins.print"), \
                mock.patch.object(main.LogFollower, "run", side_effect=RuntimeError("시험")), \
                mock.patch.object(main, "start_update_check"):
            os.makedirs(paths.data_dir(), exist_ok=True)
            with self.assertRaises(RuntimeError):
                main._watch(settings.load(main.ROOT), False, None, False, mock.Mock())
        self.assertEqual((shell.actions()[0], shell.actions()[-1], loop.stopped), (tray.NIM_ADD, tray.NIM_DELETE, True))
        self.assertEqual(len(actions.listeners), 1)

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_stats_is_refused_in_an_area_inside_the_run(self):
        """맵 안 판정은 LogFollower의 것이다: 판이 이어지는 하위 지역(대탐험 섬의 우두머리 방)에서도 거절한다."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        icons, seen, launched = [], [], []

        class Icon(tray.Tray):
            def start(self):
                icons.append(self)

            def event(self, ev):
                seen.append(ev["state"])

        def follow(follower, publish=None):
            follower.store = Store(main.db_path(), follower.cfg["league"])
            self.addCleanup(follower.store.db.close)
            for name in ("HideoutX", "ExpeditionLogBook_Atoll", "ExpeditionSubArea_FakeBoss", "HideoutX",
                         "ExpeditionSubArea_FakeBoss"):
                follower.feed_lines([f'2099/01/02 10:00:0{len(seen)} 1 abc [DEBUG Client 1] Generating level 80 area '
                                     f'"{name}" with seed 7'])
                icons[0].choose(tray.STATS)
        launch = lambda launcher, name, args: launched.append(args) or True
        with mock.patch.dict(os.environ, {"POE2_TRACKER_DATA": folder}), mock.patch.object(tray, "Tray", Icon), \
                mock.patch.object(main, "start_hotkeys", lambda *a, **k: (FakeLoop(), mock.Mock(listeners=[]))), \
                mock.patch("tracker.menu.Launcher.start", launch), mock.patch.object(main.LogFollower, "run", follow), \
                mock.patch("builtins.print"), mock.patch.object(main, "start_update_check"):
            os.makedirs(paths.data_dir(), exist_ok=True)
            main._watch(settings.load(main.ROOT), False, None, False, mock.Mock())
        self.assertEqual(seen, ["started", "refused", "refused", "started", "started"])     # 판 없이 들어간 곳은 맵 밖
        self.assertEqual(launched, [main.MENU_COMMANDS["stats"]] * 3)


if __name__ == "__main__":
    unittest.main()
