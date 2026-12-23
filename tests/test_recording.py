"""기록 켜기·끄기(사용자 결정 2026-12-09). 기록 켜짐 = 묶음이 열려 있음, 기록 키(Ctrl+F3) 하나가 켜고 끈다.
캡처 키와 등록 키는 기록 중에만 동작하고, 꺼져 있는 동안은 Windows에 등록하지도 않는다."""
import ctypes
import json
import os
import shutil
import tempfile
import threading
import time
import unittest

from tracker import itemtext, settings
from tracker.actions import FAIL, OFF, ON, TABLET, WAYSTONE

from test_register import Base, RARE_WAY, RITUAL_TAB
from test_rewards import area

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OFF_MESSAGE = "[안내] 기록이 꺼져 있습니다. Ctrl+F3으로 묶음을 시작하세요."


class Off(Base):
    def setUp(self):
        super().setUp()
        self.in_map = False
        self.actions.in_map = lambda: self.in_map
        self.toggle("2026-12-09 09:30:00")          # Base가 켠 기록을 끈다
        self.states = []
        self.actions.listeners.append(self.states.append)
        self.sounds.clear()
        self.logs.clear()

    def test_capture_is_refused_without_reading_the_screen(self):
        grabs = []
        self.actions.grab = lambda g: grabs.append(g)
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.assertEqual(self.actions.capture(), FAIL)
        self.assertEqual((grabs, self.logs, self.sounds), ([], [OFF_MESSAGE], [FAIL]))

    def test_register_is_refused_without_reading_the_clipboard(self):
        for text in (RITUAL_TAB, RARE_WAY):
            self.assertEqual(self.register(text), FAIL)
        self.assertEqual(self.clip.reads, 0)
        self.assertEqual(self.logs, [OFF_MESSAGE] * 2)
        self.assertEqual((self.tablets(), self.store.pending_waystone()), ([], None))

    def test_runs_while_off_are_not_recorded(self):
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.assertEqual(self.runs(), [])

    def test_on_then_off(self):
        self.assertEqual(self.toggle("2026-12-09 19:59:00"), ON)
        self.assertEqual(self.logs[-1], "기록 시작 · 묶음 2 (서판 0장)")
        self.register(RITUAL_TAB)
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.assertEqual(self.toggle("2026-12-09 20:06:00"), OFF)
        self.assertEqual(self.logs[-1], "기록 끝 · 묶음 2 닫음 (판 1) · 통계는 오버레이의 [통계](또는 python -m tracker stats)")
        self.assertEqual(self.sounds, [ON, TABLET, "empty", OFF])     # 캡처는 빈 화면(가짜)
        flips = [r for n, r in enumerate(s["recording"] for s in self.states)
                 if n == 0 or r != self.states[n - 1]["recording"]]
        self.assertEqual(flips, [True, False])                  # 바뀔 때마다 알린다

    def basic(self):
        keys = ("recording", "batch_id", "tablets", "slots", "runs", "in_map")
        return {k: v for k, v in self.actions.status().items() if k in keys}

    def test_status(self):
        self.assertEqual(self.basic(), {"recording": False, "batch_id": None, "tablets": 0, "slots": 4,
                                        "runs": 0, "in_map": False})
        self.toggle("2026-12-09 19:59:00")
        self.register(RITUAL_TAB)
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.in_map = True
        self.assertEqual(self.basic(), {"recording": True, "batch_id": 2, "tablets": 1, "slots": 4,
                                        "runs": 1, "in_map": True})
        status = self.actions.status()
        self.assertEqual((status["tablet_names"], status["recorded"], status["last_run"]["area"],
                          status["last_run"]["captures"]), (["종이배 서판"], 1, "MapA", 1))

    def test_turning_on_in_a_map_records_from_the_next_run(self):
        self.game.play(area("20:00:00", "MapBefore", 1))
        self.in_map = True
        self.assertEqual(self.toggle("2026-12-09 20:02:00"), ON)
        self.assertIn("다음 판부터 기록", self.logs[-1])
        self.register(RARE_WAY)                     # 맵 안에서 등록한 경로석은 다음 판으로
        self.in_map = False
        self.game.play(area("20:05:00", "HideoutTwisted", 1), area("20:06:00", "MapNext", 2))
        self.assertEqual(self.runs(), [("MapNext", itemtext.normalize(RARE_WAY))])

    def test_turning_off_in_a_map_is_refused(self):
        self.toggle("2026-12-09 19:59:00")
        self.game.play(area("20:00:00", "MapA", 1))
        self.in_map = True
        self.assertEqual(self.toggle("2026-12-09 20:01:00"), FAIL)
        self.assertEqual(self.logs[-1], "[안내] 맵 안입니다. 은신처에서 누르세요.")
        self.assertTrue(self.actions.status()["recording"])

    def test_after_restart_a_run_that_ended_before_is_not_a_capture_target(self):
        # 다시 켠 뒤 F3: 꺼져 있던 동안 돈(기록되지 않은) 판의 보상이 앞 판에 붙거나 앞 판 캡처를 덮어쓰면 안 된다
        self.toggle("2026-12-09 19:59:00")
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.assertNotEqual(self.actions.capture(), FAIL)
        self.actions.since = "2026-12-09 20:30:00"              # 20:30에 watch를 다시 켰다
        self.assertEqual(self.actions.capture(), FAIL)
        self.assertIn("프로그램을 켜기 전에 끝난 판", self.logs[-1])
        self.assertEqual(self.store.capture_count(self.store.db.execute("SELECT id FROM runs").fetchone()[0]), 1)
        self.game.run("20:40:00", "20:45:00", "MapB", 2)        # 켠 뒤에 끝난 판은 된다
        self.assertNotEqual(self.actions.capture(), FAIL)

    def test_waystone_waits_for_the_next_recorded_run(self):
        self.toggle("2026-12-09 19:00:00")
        self.assertEqual(self.register(RARE_WAY), WAYSTONE)
        self.toggle("2026-12-09 19:01:00")          # 판 없이 껐다가
        self.game.run("19:10:00", "19:20:00", "MapOff", 1)      # 꺼진 동안의 판은 가져가지 않는다
        self.toggle("2026-12-09 19:30:00")
        self.game.play(area("19:40:00", "MapOn", 2))
        self.assertEqual(self.runs(), [("MapOn", itemtext.normalize(RARE_WAY))])


class ClosedBatchesStayClosed(Base):
    """리뷰 #15(store.py:252): 기록을 끈 뒤(또는 다음 묶음을 켠 뒤)의 로그 이벤트는 닫힌 묶음의 판을 바꾸지 않는다."""

    def row(self):
        return self.store.db.execute("SELECT status, seconds, ended_at FROM runs WHERE area='MapA'").fetchone()

    def finished_and_captured(self):
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.toggle("2026-12-09 20:06:00")          # 기록 끔
        return self.row()

    def test_reentering_after_turning_off_does_not_reopen(self):
        before = self.finished_and_captured()
        self.assertEqual(before, ("completed", 300.0, "2026-12-09 20:05:00"))
        self.game.play(area("20:07:00", "MapA", 1))                 # 같은 맵에 다시
        self.assertEqual(self.row(), before)
        self.game.play(area("20:27:00", "HideoutTwisted", 1))
        self.assertEqual(self.row(), before)                        # 시간이 늘지 않는다(1500초가 되면 안 됨)
        self.game.play(area("20:28:00", "MapA", 1), area("20:29:00", "HideoutTwisted", 1))
        self.assertEqual(self.row(), before)

    def test_restart_inside_the_reentered_map_keeps_the_captured_run(self):
        before = self.finished_and_captured()
        self.game.play(area("20:07:00", "MapA", 1))                 # 다시 들어간 채로 watch를 끄고
        self.assertEqual(self.store.abandon_unfinished(), 0)        # 다시 켬
        self.assertEqual(self.row(), before)

    def test_next_batch_does_not_touch_the_old_run(self):
        before = self.finished_and_captured()
        self.toggle("2026-12-09 20:06:30")                          # 다음 묶음 시작
        self.game.play(area("20:07:00", "MapA", 1), area("20:20:00", "HideoutTwisted", 1))
        self.assertEqual(self.row(), before)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM runs WHERE batch_id=2").fetchone(), (0,))

    def runs(self):
        return self.store.db.execute("SELECT id, batch_id, area, status FROM runs ORDER BY id").fetchall()

    def test_died_run_is_dropped_when_recording_is_turned_off(self):
        # 리뷰 #15(store.py:281) 재현: 기록 중에 죽어서 돌아온 판은 기록을 끄면 지운다(요구사항 2)
        from test_rewards import death
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.game.play(area("20:06:00", "MapY", 2), death("20:10:00"), area("20:10:05", "HideoutTwisted", 1))
        self.assertEqual(self.runs()[-1], (2, 1, "MapY", "died"))
        self.toggle("2026-12-09 20:11:00")
        self.assertEqual(self.runs(), [(1, 1, "MapA", "completed")])
        self.game.play(area("20:12:00", "MapZ", 3))                 # 기록 꺼짐: 아무것도 남지 않는다
        self.game.play(area("20:13:00", "MapY", 2), area("20:20:00", "HideoutTwisted", 1))   # 이어 가지도 않는다
        self.assertEqual(self.runs(), [(1, 1, "MapA", "completed")])

    def test_died_run_is_dropped_before_the_next_batch(self):
        from test_rewards import death
        self.game.play(area("20:00:00", "MapY", 2), death("20:01:00"), area("20:01:05", "HideoutTwisted", 1))
        self.toggle("2026-12-09 20:02:00")
        self.toggle("2026-12-09 20:02:30")                          # 다음 묶음
        self.game.play(area("20:03:00", "MapZ", 3))
        self.assertEqual([r[2:] for r in self.runs()], [("MapZ", "active")])
        self.assertEqual(self.runs()[0][1], 2)

    def test_died_run_while_recording_is_still_dropped_by_the_next_map(self):
        from test_rewards import death
        self.game.play(area("20:00:00", "MapY", 2), death("20:01:00"), area("20:01:05", "HideoutTwisted", 1))
        self.game.play(area("20:02:00", "MapZ", 3))
        self.assertEqual([r[2:] for r in self.runs()], [("MapZ", "active")])

    def test_restart_drops_died_runs_outside_the_open_batch(self):
        # 옛 기록: 닫힌 묶음에 남은 died 판은 켤 때 지운다. 열린 묶음의 died 판은 기록을 끌 때 지운다
        from test_rewards import death
        self.game.play(area("20:00:00", "MapY", 2), death("20:01:00"), area("20:01:05", "HideoutTwisted", 1))
        self.store.db.execute("UPDATE batches SET closed_at='2026-12-09 20:02:00'")     # 옛 방식으로 닫힘
        self.toggle("2026-12-09 20:03:00")
        self.assertEqual(self.store.drop_lost_died(), 1)
        self.assertEqual(self.runs(), [])
        self.game.play(area("20:04:00", "MapX", 4), death("20:05:00"), area("20:05:05", "HideoutTwisted", 1))
        self.assertEqual(self.store.drop_lost_died(), 0)                # 열린 묶음의 died 판은 이어질 수 있다
        self.assertEqual([r[2:] for r in self.runs()], [("MapX", "died")])

    def test_reentering_while_recording_still_continues_the_run(self):
        # 경계는 '묶음이 열려 있는 동안'이다. 기록 중의 재입장은 같은 판을 이어 간다
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.game.run("20:06:00", "20:08:00", "MapA", 1)
        self.assertEqual(self.row(), ("completed", 420.0, "2026-12-09 20:08:00"))

    def test_ending_in_the_same_second_as_turning_off_is_inside(self):
        self.game.play(area("20:00:00", "MapA", 1))
        self.store.db.execute("UPDATE batches SET closed_at='2026-12-09 20:05:00'")      # 끝과 같은 초에 끔
        self.game.play(area("20:05:00", "HideoutTwisted", 1))
        self.assertEqual(self.row()[0], "completed")

    def test_restart_restores_a_captured_run_reentered_while_recording(self):
        # 기록 중에 끝내고 캡처한 뒤 같은 맵에 다시 들어간 채 꺼졌다: 버리지 않고 캡처 때의 끝으로 되돌린다
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.game.play(area("20:06:00", "MapA", 1))
        self.assertEqual(self.row()[0], "active")
        self.assertEqual(self.store.abandon_unfinished(), 0)
        self.assertEqual(self.row(), ("completed", 300.0, "2026-12-09 20:05:00"))


class HotkeyGroups(unittest.TestCase):
    """기록 중에만 쓰는 키는 기록이 꺼져 있으면 Windows에 등록하지 않는다(그동안 게임이 그 키를 받는다)."""

    KEY = "Ctrl+Alt+Shift+F23"

    def can_take(self, spec):
        """이 스레드에서 그 키를 등록할 수 있는지(다른 곳에 등록돼 있지 않은지)."""
        from tracker.hotkeys import MOD_NOREPEAT, parse_key
        user32 = ctypes.windll.user32
        mods, vk = parse_key(spec)
        ok = user32.RegisterHotKey(None, 0xBEEF, mods | MOD_NOREPEAT, vk)
        if ok:
            user32.UnregisterHotKey(None, 0xBEEF)
        return bool(ok)

    @staticmethod
    def busy(*keys):
        """단축키는 이 PC(로그인 세션) 전체에서 하나다. 같은 PC에서 시험을 동시에 돌리면 다른 쪽이 잡고 있다."""
        return f"시험용 단축키 {'·'.join(keys)}를 다른 프로세스가 쓰고 있음(같은 PC에서 시험을 동시에 돌리면 생긴다)"

    def wait(self, cond):
        end = time.monotonic() + 2
        while not cond() and time.monotonic() < end:
            time.sleep(0.02)
        return cond()

    def test_group_keys_are_registered_only_while_on(self):
        from tracker.hotkeys import WM_HOTKEY, HotkeyLoop
        if not self.can_take(self.KEY) or not self.can_take("Ctrl+Alt+Shift+F24"):
            self.skipTest(self.busy(self.KEY, "Ctrl+Alt+Shift+F24"))
        calls = []
        loop = HotkeyLoop([("켜기", "Ctrl+Alt+Shift+F24", lambda: calls.append("toggle")),
                           ("캡처", self.KEY, lambda: calls.append("capture"), "recording")],
                          log=lambda *_: None).start()
        self.addCleanup(loop.stop)
        self.assertEqual([n for n, _ in loop.registered], ["켜기"])
        self.assertTrue(self.can_take(self.KEY))                # 꺼져 있으면 Windows에 등록돼 있지 않다
        post = ctypes.windll.user32.PostThreadMessageW
        post(loop.thread_id, WM_HOTKEY, 2, 0)                   # 꺼져 있는 키 id가 와도 부르지 않는다
        loop.set_group("recording", True)                       # 다른 스레드에서: 단축키 스레드가 등록한다
        self.assertTrue(self.wait(lambda: len(loop.registered) == 2))
        self.assertFalse(self.can_take(self.KEY))
        post(loop.thread_id, WM_HOTKEY, 2, 0)
        self.assertTrue(self.wait(lambda: calls == ["capture"]))
        loop.set_group("recording", False)
        self.assertTrue(self.wait(lambda: len(loop.registered) == 1))
        self.assertTrue(self.can_take(self.KEY))
        loop.stop()
        self.assertTrue(self.can_take("Ctrl+Alt+Shift+F24"))   # 끝나면 모두 해제

    def test_key_taken_by_another_program_is_reported(self):
        from tracker.hotkeys import MOD_NOREPEAT, HotkeyLoop, parse_key
        user32 = ctypes.windll.user32
        mods, vk = parse_key(self.KEY)
        if not user32.RegisterHotKey(None, 0xBEEF, mods | MOD_NOREPEAT, vk):     # 다른 프로그램인 척 먼저 차지
            self.skipTest(self.busy(self.KEY))
        self.addCleanup(user32.UnregisterHotKey, None, 0xBEEF)
        logs = []
        loop = HotkeyLoop([("기록 켜기·끄기", self.KEY, lambda: None)], log=logs.append).start()
        self.addCleanup(loop.stop)
        self.assertEqual((loop.registered, loop.failed), ([], {"기록 켜기·끄기"}))
        self.assertEqual(logs[0], f"[단축키] 등록된 키: 없음 / 등록 못 함: {self.KEY} (게임 무관 · 기록 꺼짐)")
        self.assertIn(f"{self.KEY}을(를) 다른 프로그램이 쓰고 있어 등록하지 못했습니다", logs[1])
        self.assertIn("Windows 오류 1409", logs[1])                # 실제 오류 코드를 남긴다

    def test_starts_on_when_recording(self):
        from tracker.hotkeys import HotkeyLoop
        if not self.can_take(self.KEY):
            self.skipTest(self.busy(self.KEY))
        loop = HotkeyLoop([("캡처", self.KEY, lambda: None, "recording")], log=lambda *_: None,
                          groups_on={"recording"}).start()
        self.addCleanup(loop.stop)
        self.assertEqual([n for n, _ in loop.registered], ["캡처"])


class Settings(unittest.TestCase):
    def root(self, local):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(os.path.join(ROOT, "config.json"), tmp)
        os.makedirs(os.path.join(tmp, "data"))
        with open(os.path.join(tmp, "data", "settings.json"), "w", encoding="utf-8") as f:
            json.dump(local, f)
        return tmp

    def load(self, local):
        tmp = self.root(local)
        return settings.load(tmp, os.path.join(tmp, "data"))

    def test_default_is_ctrl_f3(self):
        cfg = self.load({})
        self.assertEqual(cfg["hotkeys"]["toggle_batch"], "Ctrl+F3")
        self.assertNotIn("end_batch", cfg["hotkeys"])
        self.assertNotIn("_notices", cfg)

    def test_old_end_batch_is_ignored_and_noticed(self):
        # 주 세션 판단(2026-12-09): 옛 값은 쓰지 않는다. 기록 키는 사용자가 정한 Ctrl+F3
        cfg = self.load({"hotkeys": {"end_batch": "Ctrl+F9", "capture": "F5"}})
        self.assertEqual((cfg["hotkeys"]["toggle_batch"], cfg["hotkeys"]["capture"]), ("Ctrl+F3", "F5"))
        self.assertNotIn("end_batch", cfg["hotkeys"])
        self.assertEqual(cfg["_notices"], ["옛 설정 hotkeys.end_batch는 더 쓰지 않습니다. "
                                           "기록 키는 hotkeys.toggle_batch(기본 Ctrl+F3)입니다."])

    def test_toggle_batch_from_this_pc_is_used(self):
        cfg = self.load({"hotkeys": {"end_batch": "Ctrl+F10", "toggle_batch": "Ctrl+F7"}})
        self.assertEqual(cfg["hotkeys"]["toggle_batch"], "Ctrl+F7")
        self.assertEqual(len(cfg["_notices"]), 1)


if __name__ == "__main__":
    unittest.main()
