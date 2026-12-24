"""관리자 권한 단축키 도우미(tracker/hotkey_helper.py)와 HotkeyLoop의 연결.
진짜 UAC는 띄우지 않는다: 도우미는 일반 권한 프로세스로 띄워 파이프 왕복만 본다(launch를 가짜로). 실제 Windows 단축키는
아무도 쓰지 않는 Ctrl+Alt+Shift+F24로 짧게 등록하고, 게임 창(POEWindowClass)이 있으면 그 시험은 하지 않는다."""
import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes
from unittest import mock

import tracker.__main__ as M
from tracker import hotkey_helper as hh
from tracker import hotkeys, paths, settings

from test_overlay_view import FakeUser32

ROOT = M.ROOT


def _no_runas(*args, **kwargs):
    raise AssertionError("시험에서 진짜 runas(UAC)를 부르면 안 된다")


# 이 모듈을 불러온 시험 실행 전체에서 진짜 runas를 막는다(discover는 모든 모듈을 먼저 불러온다)
hh.run_elevated = _no_runas
KEY = "Ctrl+Alt+Shift+F24"
# 단축키는 이 PC(로그인 세션) 전체에서 하나다. 같은 PC에서 시험을 동시에 돌리면 다른 쪽이 이 키를 잡고 있어 건너뛴다
KEY_BUSY = f"시험용 단축키 {KEY}를 다른 프로세스가 쓰고 있음(같은 PC에서 시험을 동시에 돌리면 생긴다)"
GAME_ON = "게임 창(POEWindowClass)이 있어 진짜 단축키를 등록하는 시험을 하지 않음"
CREATE_NO_WINDOW = 0x08000000


def game_window():
    u = ctypes.windll.user32
    u.FindWindowW.restype = wintypes.HWND
    return bool(u.FindWindowW("POEWindowClass", None))


def wait(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


class Spawned:
    """runas 대신: 같은 명령 줄을 일반 권한 프로세스로 띄우고 핸들을 돌려준다."""

    def __init__(self):
        self.procs = []

    def __call__(self, file, params, directory):
        p = subprocess.Popen(f'"{file}" {params}', cwd=tempfile.gettempdir(), creationflags=CREATE_NO_WINDOW)
        self.procs.append(p)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        return k.OpenProcess(0x00100000 | 0x1000, False, p.pid)     # SYNCHRONIZE | QUERY_LIMITED_INFORMATION

    def cleanup(self):
        for p in self.procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()


class Command(unittest.TestCase):
    def test_command_line(self):
        exe, params = hh.helper_command("base", "tok", 12, "S-1-5-21-1", ROOT, frozen=False, executable=r"C:\Py\python.exe")
        self.assertEqual(exe, r"C:\Py\python.exe")
        self.assertTrue(params.startswith('-B -c "import os,runpy,sys;'))
        self.assertIn("run_module('tracker.hotkey_helper'", params)
        self.assertTrue(params.endswith("hotkey-helper --pipe base --token tok --pid 12 --sid S-1-5-21-1"))
        self.assertEqual(hh.helper_command("b", "t", 1, "S", ROOT, frozen=True, executable="x.exe"),
                         ("x.exe", "hotkey-helper --pipe b --token t --pid 1 --sid S"))

    def test_runas_is_blocked_in_tests(self):
        link, why = hh.Link.start(ROOT, log=lambda t: None)
        self.assertIsNone(link)
        self.assertIn("진짜 runas", why)

    def test_hidden_command_dispatch(self):
        # 실행 파일은 main()의 숨김 명령으로 도우미가 된다(프로세스를 띄우지 않고 가짜로)
        with mock.patch.object(hh, "helper_main", return_value=4) as helper, \
                mock.patch.object(sys, "argv", ["tracker", "hotkey-helper", "--pipe", "p"]):
            with self.assertRaises(SystemExit) as ctx:
                M.main()
        self.assertEqual(ctx.exception.code, 4)
        helper.assert_called_once_with(["--pipe", "p"])

    def test_pipe_security(self):
        self.assertEqual(hh.pipe_sddl("S-1-5-21-9"), "D:P(A;;GA;;;S-1-5-21-9)S:(ML;;NWNR;;;ME)")


@unittest.skipUnless(sys.platform == "win32", "Windows에서만")
class RealHelper(unittest.TestCase):
    """도우미를 일반 권한 프로세스로 띄워 파이프로 등록·키·시험 등록·끝내기를 왕복한다."""

    def setUp(self):
        self.spawn = Spawned()
        self.addCleanup(self.spawn.cleanup)

    def start(self, **kw):
        logs = []
        link, why = hh.Link.start(ROOT, log=logs.append, launch=self.spawn, require_elevated=False, **kw)
        return link, why, logs

    def test_round_trip(self):
        if game_window():
            self.skipTest(GAME_ON)
        link, why, logs = self.start()
        self.assertIsNone(why)
        self.assertIn("관리자 권한 단축키 도우미를 띄웁니다", logs[0])
        keys = []
        link.on_key = keys.append
        mods, vk = hotkeys.parse_key(KEY)
        if not link.trial(mods, vk):
            link.close()
            self.skipTest(KEY_BUSY)
        self.assertEqual(link.register(7, mods, vk), (True, 0))
        self.assertFalse(hotkeys.can_register(KEY))        # 도우미 프로세스가 잡고 있다(1409)
        self.assertEqual(link.register(7, mods, vk), (True, 0))     # 이미 잡은 id는 그대로
        ctypes.windll.user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_HOTKEY, 7, 0)
        self.assertTrue(wait(lambda: keys == [7]))
        ctypes.windll.user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_HOTKEY, 8, 0)    # 잡지 않은 id
        link.unregister(7)
        self.assertTrue(hotkeys.can_register(KEY))
        self.assertEqual(keys, [7])
        self.assertEqual(link.register(7, mods, vk), (True, 0))
        link.close()                                    # 파이프를 닫으면 도우미가 키를 놓고 끝난다
        self.assertEqual(self.spawn.procs[0].wait(10), 0)
        self.assertTrue(hotkeys.can_register(KEY))

    def test_helper_exit_is_reported(self):
        link, why, _ = self.start()
        self.assertIsNone(why)
        lost = threading.Event()
        link.on_lost = lambda text: lost.set()
        self.spawn.procs[0].kill()
        self.assertTrue(lost.wait(10))
        self.assertIsNone(link.register(1, *hotkeys.parse_key(KEY)))
        link.close()

    def test_gone_only_after_the_process_ended(self):
        link, why, logs = self.start()
        self.assertIsNotNone(link, why)
        self.assertFalse(link.gone.is_set())
        link.close()
        self.assertTrue(link.gone.wait(10))
        self.assertIsNotNone(self.spawn.procs[0].poll())

    def test_other_account_is_refused(self):
        # 도우미 토큰의 사용자가 watch가 넘긴 SID와 다르면(가짜 SID) 연결하지 않고 끝 코드 3
        link, why, _ = self.start(sid="S-1-5-21-1-2-3-1001", timeout=20)
        self.assertIsNone(link)
        self.assertIn("다른 Windows 계정", why)
        self.assertEqual(self.spawn.procs[0].wait(10), hh.EXIT_OTHER_USER)

    def test_declined(self):
        def declined(file, params, directory):
            raise OSError(None, "취소", None, hh.ERROR_CANCELLED)
        link, why = hh.Link.start(ROOT, log=lambda t: None, launch=declined)
        self.assertEqual((link, why), (None, "관리자 권한 요청을 거절했습니다"))

    def test_not_elevated(self):
        if hh.is_elevated():
            self.skipTest("관리자 권한으로 돌고 있어 일반 권한 도우미를 띄울 수 없음(GitHub 러너가 그렇다)")
        link, why = hh.Link.start(ROOT, log=lambda t: None, launch=self.spawn)     # 일반 권한 도우미는 쓰지 않는다
        self.assertIsNone(link)
        self.assertIn("관리자 권한으로 뜨지 않았습니다", why)
        self.assertEqual(self.spawn.procs[0].wait(10), 0)


class HelperUser32:
    """도우미 안에서 쓸 user32: 메시지 함수는 진짜, 단축키 등록만 가짜(Windows에 키를 등록하지 않는다)."""

    def __init__(self, busy=()):
        real = ctypes.WinDLL("user32", use_last_error=True)
        self.GetMessageW, self.PeekMessageW = real.GetMessageW, real.PeekMessageW
        self.PostThreadMessageW = real.PostThreadMessageW
        self.RegisterHotKey, self.UnregisterHotKey = self._register, self._unregister
        self.busy, self.held = set(busy), {}

    def _register(self, hwnd, n, mods, vk):
        if (mods & ~hh.MOD_NOREPEAT, vk) in self.busy:
            ctypes.set_last_error(1409)
            return 0
        self.held[n] = (mods & ~hh.MOD_NOREPEAT, vk)
        return 1

    def _unregister(self, hwnd, n):
        return 1 if self.held.pop(n, None) else 0


class InProcessHelper(unittest.TestCase):
    """도우미를 이 프로세스의 스레드로 돌려 파이프 왕복을 본다. 키 등록은 가짜라 게임이 켜져 있어도 된다."""

    def start(self, busy=()):
        u = HelperUser32(busy)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateEventW.restype = wintypes.HANDLE
        event = k.CreateEventW(None, True, False, None)      # 프로세스 핸들 대신(끝나지 않음)
        self.addCleanup(k.CloseHandle, event)
        box = {}

        def launch(file, params, directory):
            args = __import__("shlex").split(params, posix=False)
            args = [a.strip('"') for a in args[args.index(hh.COMMAND) + 1:]]
            box["thread"] = threading.Thread(target=lambda: box.update(code=hh.helper_main(args, user32=u, elevated=True)),
                                             daemon=True)
            box["thread"].start()
            return event
        link, why = hh.Link.start(ROOT, log=lambda t: None, launch=launch, timeout=10)
        self.assertIsNone(why)
        return link, u, box

    def test_round_trip(self):
        f3, f4 = hotkeys.parse_key("F3"), hotkeys.parse_key("F4")
        link, u, box = self.start(busy={f4})
        keys = []
        link.on_key = keys.append
        self.assertEqual(link.register(2, *f3), (True, 0))
        self.assertEqual(link.register(3, *f4), (False, 1409))          # 다른 프로그램이 쓰는 키
        self.assertEqual(u.held, {2: f3})
        self.assertTrue(link.trial(*hotkeys.parse_key("F7")))
        self.assertFalse(link.trial(*f4))
        self.assertEqual(u.held, {2: f3})                                # 시험 등록은 바로 놓는다
        user32 = ctypes.windll.user32
        user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_HOTKEY, 3, 0)     # 잡지 않은 id는 보내지 않는다
        user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_HOTKEY, 2, 0)
        self.assertTrue(wait(lambda: keys == [2]))
        link.unregister(2)
        self.assertEqual(u.held, {})
        self.assertEqual(link.register(2, *f3), (True, 0))
        link.close()                                    # 파이프를 닫으면 도우미가 키를 놓고 끝난다
        box["thread"].join(10)
        self.assertEqual((box.get("code"), u.held), (0, {}))
        self.assertTrue(wait(lambda: not link.thread.is_alive()))

    def test_loop_through_helper(self):
        """HotkeyLoop가 도우미로 등록하고, 도우미가 받은 키를 처리하고, 도우미가 끝나면 이 프로세스로 돌아온다."""
        link, u, box = self.start()
        calls, warned = [], []
        loop = hotkeys.HotkeyLoop([("기록", KEY, lambda: calls.append("toggle"))], log=lambda t: None)
        loop.attach(link, on_lost=warned.append)
        loop.start()
        self.addCleanup(loop.stop)
        self.assertEqual(list(u.held.values()), [hotkeys.parse_key(KEY)])      # 도우미가 잡았다
        self.assertEqual(loop.registered, [("기록", KEY)])
        ctypes.windll.user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_HOTKEY, 1, 0)
        self.assertTrue(wait(lambda: calls == ["toggle"]))
        if game_window():                               # 돌아오면 이 프로세스에서 진짜로 등록하므로 여기까지만
            loop.stop()
            box["thread"].join(10)
            self.assertEqual((box.get("code"), u.held), (0, {}))     # watch 쪽이 끝나면 도우미도 키를 놓고 끝난다
            return
        if not hotkeys.can_register(KEY):
            self.skipTest(KEY_BUSY)
        ctypes.windll.user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_QUIT, 0, 0)    # 도우미가 끝난다
        box["thread"].join(10)
        self.assertTrue(wait(lambda: loop.remote is None and loop.registered == [("기록", KEY)]))
        self.assertFalse(hotkeys.can_register(KEY))     # 이 프로세스에서 등록했다
        self.assertEqual(len(warned), 1)
        self.assertIn("게임 안에서 F3·F4가 안 될 수 있습니다", warned[0])
        loop.stop()
        self.assertTrue(hotkeys.can_register(KEY))


class FakeLink:
    def __init__(self, busy=()):
        self.held, self.busy, self.calls = {}, set(busy), []
        self.alive = True
        self.on_key = self.on_lost = None
        self.closed = False

    def register(self, n, mods, vk):
        self.calls.append(("reg", n))
        if not self.alive:
            return None
        if (mods, vk) in self.busy:
            return False, 1409
        self.held[n] = vk
        return True, 0

    def unregister(self, n):
        self.calls.append(("unreg", n))
        self.held.pop(n, None)

    def trial(self, mods, vk):
        return None if not self.alive else (mods, vk) not in self.busy

    def close(self):
        self.closed = True


class LoopWithHelper(unittest.TestCase):
    def loop(self, link, logs, warned):
        loop = hotkeys.HotkeyLoop([("기록", "Ctrl+F3", lambda: None), ("캡처", "F3", lambda: None, "recording")],
                                  log=logs.append, game_class="POEWindowClass")
        loop._user32 = FakeUser32()
        loop.attach(link, on_lost=warned.append)
        loop.game_front = True
        return loop

    def test_registration_goes_to_the_helper(self):
        logs, warned = [], []
        link = FakeLink(busy={hotkeys.parse_key("F3")})
        loop = self.loop(link, logs, warned)
        loop._sync()
        self.assertEqual(link.held, {1: hotkeys.parse_key("Ctrl+F3")[1]})
        self.assertEqual(loop._user32.held, {})          # 이 프로세스에서는 등록하지 않는다
        loop._apply_group("recording", True)
        self.assertEqual(loop.failed, {"캡처"})           # 도우미의 1409를 그대로 알린다
        self.assertIn("Windows 오류 1409", "\n".join(logs))
        self.assertFalse(loop.can_register("F3"))
        self.assertTrue(loop.can_register("F7"))
        loop.foreground_changed(None)                    # 게임 뒤: 도우미에서 해제
        self.assertEqual(link.held, {})

    def test_falls_back_when_the_helper_is_gone(self):
        logs, warned = [], []
        link = FakeLink()
        loop = self.loop(link, logs, warned)
        loop._sync()
        link.alive = False
        loop._drop_remote("관리자 권한 단축키 도우미가 끝났습니다")
        loop._sync()
        self.assertTrue(link.closed)
        self.assertIsNone(loop.remote)
        self.assertEqual(list(loop._user32.held.values()), [hotkeys.parse_key("Ctrl+F3")[1]])
        self.assertEqual(len(warned), 1)
        self.assertIn("게임 안에서 F3·F4가 안 될 수 있습니다", warned[0])
        self.assertTrue(any("직접 단축키를 받습니다" in line for line in logs))

    def test_register_failure_mid_way_falls_back(self):
        logs, warned = [], []
        link = FakeLink()
        link.alive = False                               # 답이 오지 않음(Link.register가 None)
        loop = self.loop(link, logs, warned)
        loop._sync()
        self.assertIsNone(loop.remote)
        self.assertEqual(list(loop._user32.held.values()), [hotkeys.parse_key("Ctrl+F3")[1]])
        self.assertEqual(len(warned), 1)

    def test_helper_gone_between_two_keys(self):
        logs, warned = [], []
        link = FakeLink()
        loop = self.loop(link, logs, warned)
        loop.groups_on = {"recording"}
        register = link.register

        def second_fails(n, mods, vk):                   # Ctrl+F3은 도우미가 잡고, F3을 맡기려는데 도우미가 없어짐
            link.alive = n == 1
            return register(n, mods, vk)
        link.register = second_fails
        loop._sync()
        self.assertIsNone(loop.remote)
        self.assertEqual(sorted(loop._user32.held), [1, 2])     # 둘 다 이 프로세스에서 다시 등록
        self.assertEqual(sorted(name for name, _ in loop.registered), ["기록", "캡처"])
        self.assertEqual(loop.results["기록"], ("Ctrl+F3", True, 0))

    def test_remote_key_is_handled_like_a_hotkey(self):
        if game_window():
            self.skipTest(GAME_ON)
        calls = []
        link = FakeLink()
        loop = hotkeys.HotkeyLoop([("기록", KEY, lambda: calls.append("toggle"))], log=lambda t: None)
        loop.attach(link)
        loop.start()
        self.addCleanup(loop.stop)
        self.assertEqual(list(link.held), [1])
        link.on_key(1)
        self.assertTrue(wait(lambda: calls == ["toggle"]))
        link.on_lost("끝")                                # 도우미가 끝나면 이 프로세스에서 등록한다
        self.assertTrue(wait(lambda: loop.remote is None))
        loop.stop()
        self.assertTrue(link.closed)


class StartHelper(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {paths.ENV: tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = settings.load(ROOT)

    def test_choices(self):
        never = lambda *a, **kw: self.fail("도우미를 띄우면 안 된다")
        self.assertEqual(M.start_helper(self.cfg, print, image="x.png", start=never), (None, "이 프로세스", None))
        self.assertEqual(M.start_helper(self.cfg, print, elevated=lambda: True, start=never),
                         (None, "이 프로세스(관리자 권한)", None))
        link, how, note = M.start_helper(dict(self.cfg, hotkey_helper=False), print, elevated=lambda: False, start=never)
        self.assertEqual(note, "단축키 도우미가 꺼져 있어 게임 안에서 F3·F4가 안 될 수 있습니다")     # 설정 키 이름은 콘솔에만
        link, how, note = M.start_helper(self.cfg, print, elevated=lambda: False,
                                         start=lambda root, log: (None, "관리자 권한 요청을 거절했습니다"))
        self.assertEqual(note, "관리자 권한 요청을 거절했습니다. 이 프로그램이 직접 단축키를 받습니다. "
                               "게임 안에서 F3·F4가 안 될 수 있습니다")
        fake = FakeLink()
        self.assertEqual(M.start_helper(self.cfg, print, elevated=lambda: False, start=lambda root, log: (fake, None)),
                         (fake, "관리자 권한 도우미", None))

    def test_default_on(self):
        self.assertIs(settings.defaults(ROOT)["hotkey_helper"], True)

    def test_watch_log_and_warning(self):
        class FakeLoop:
            def __init__(self, bindings, log=print, **kw):
                self.bindings = [tuple(b) + (None,) * (4 - len(b)) for b in bindings]
                self.failed = set()

            def attach(self, link, on_lost=None):
                self.link = link

            def start(self):
                return self

            def set_group(self, group, on):
                pass
        warned = []
        note = "관리자 권한 요청을 거절했습니다. 이 프로그램이 직접 단축키를 받습니다. 게임 안에서 F3·F4가 안 될 수 있습니다"
        with mock.patch.object(hotkeys, "HotkeyLoop", FakeLoop):
            M.start_hotkeys(self.cfg, log=lambda t: None, on_warn=warned.append,
                            helper=lambda cfg, log, image: (None, "이 프로세스(일반 권한)", note))
        with open(os.path.join(paths.path("logs"), M.WATCH_LOG), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertTrue(lines[0].endswith("· 기록 꺼짐 · 등록: 이 프로세스(일반 권한)"))
        self.assertTrue(lines[1].endswith(f"[단축키] {note}"))
        self.assertEqual(warned, [note])


if __name__ == "__main__":
    unittest.main()
