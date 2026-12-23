"""등록 키 1회 = 게임에 Ctrl+C 1회 + 클립보드 읽기 1회(사용자 결정 2026-12-22, tracker/copykey.py).

진짜 입력을 보내지 않고 진짜 클립보드도 읽거나 쓰지 않는다: 키보드, 클립보드, 도우미의 보내기를 모두 가짜로 준다."""
import ctypes
import os
import tempfile
import unittest
from unittest import mock

import tracker.__main__ as M
from tracker import clipboard, copykey, hotkey_helper as hh, hotkeys, menu, paths, settings
from tracker.actions import ASK, FAIL, ON, TABLET, WAYSTONE

import test_hotkey_helper as H
from test_hotkey_helper import FakeLink, wait
from test_register import MIRROR_TAB, RARE_WAY, RITUAL_TAB, Base
from test_rewards import area

GAME = "POEWindowClass"
CTRL, C = copykey.VK_CONTROL, copykey.VK_C


def _no_input(self, events):
    raise AssertionError("시험에서 진짜 입력을 보내면 안 된다")


copykey.Keyboard.send = _no_input       # 이 모듈을 불러온 시험 실행 전체에서 진짜 SendInput을 막는다


class FakeKeyboard:
    """down: {가상 키: 떼는 시각}. front: 맨 앞 창 class(시각에 따라 바꾸려면 함수)."""

    def __init__(self, front=GAME, down=None, accepts=4):
        self.front, self.down, self.accepts = front, down or {}, accepts
        self.t, self.sent = 0.0, []

    def front_class(self):
        return self.front(self.t) if callable(self.front) else self.front

    def is_down(self, vk):
        return self.t < self.down.get(vk, 0)

    def send(self, events):
        self.sent.append(tuple(events))
        return min(self.accepts, len(events))

    def sleep(self, seconds):
        self.t += seconds

    def copy(self, game=GAME):
        return copykey.send_copy(game, self, self.sleep, lambda: self.t)


class SendCopy(unittest.TestCase):
    def test_input_structure_size(self):
        self.assertEqual(ctypes.sizeof(copykey.INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    def test_sends_ctrl_c_once_and_releases(self):
        kb = FakeKeyboard()
        self.assertEqual(kb.copy(), copykey.SENT)
        self.assertEqual(kb.sent, [((CTRL, False), (C, False), (C, True), (CTRL, True))])
        self.assertEqual(kb.t, 0)                       # 눌린 키가 없으면 기다리지 않는다

    def test_only_to_the_game_window(self):
        for front, game in (("Chrome_WidgetWin_1", GAME), ("", GAME), ("POE2_Launcher", GAME), ("", ""), (GAME, "")):
            kb = FakeKeyboard(front)
            self.assertEqual(kb.copy(game), copykey.NOT_FRONT)
            self.assertEqual(kb.sent, [])

    def test_waits_for_each_modifier_to_be_released(self):
        for vk in copykey.WAIT_KEYS:
            kb = FakeKeyboard(down={vk: 0.2})
            self.assertEqual(kb.copy(), copykey.SENT, vk)
            self.assertAlmostEqual(kb.t, 0.2, delta=0.02)
            self.assertEqual(len(kb.sent), 1)

    def test_two_modifiers_released_at_different_times(self):
        kb = FakeKeyboard(down={CTRL: 0.1, copykey.VK_SHIFT: 0.35})
        self.assertEqual(kb.copy(), copykey.SENT)
        self.assertGreaterEqual(kb.t, 0.35)

    def test_never_sends_while_a_modifier_stays_down(self):
        kb = FakeKeyboard(down={copykey.VK_MENU: 99})
        self.assertEqual(kb.copy(), copykey.KEYS_DOWN)
        self.assertEqual(kb.sent, [])
        self.assertAlmostEqual(kb.t, copykey.MODIFIER_SECONDS, delta=0.02)

    def test_leaving_the_game_while_waiting(self):
        kb = FakeKeyboard(front=lambda t: GAME if t < 0.1 else "Chrome_WidgetWin_1", down={CTRL: 0.3})
        self.assertEqual(kb.copy(), copykey.NOT_FRONT)
        self.assertEqual(kb.sent, [])

    def test_blocked_is_not_retried(self):
        kb = FakeKeyboard(accepts=0)
        self.assertEqual(kb.copy(), copykey.BLOCKED)
        self.assertEqual(len(kb.sent), 1)
        kb = FakeKeyboard(accepts=2)                    # 일부만 들어감: 떼기만 보낸다
        self.assertEqual(kb.copy(), copykey.BLOCKED)
        self.assertEqual(kb.sent[1:], [((C, True), (CTRL, True))])


class WaitCopied(unittest.TestCase):
    def wait(self, values):
        """values: 볼 때마다의 순번(마지막 값이 이어진다)."""
        self.t, self.looks = 0.0, 0

        def sequence():
            self.looks += 1
            return values[min(self.looks, len(values)) - 1]

        def sleep(seconds):
            self.t += seconds
        return clipboard.wait_copied(5, sequence, sleep, lambda: self.t)

    def test_settles_after_the_change(self):
        self.assertAlmostEqual(self.wait([5, 5, 6, 7, 7]), 0.04)    # 비우기(6)와 쓰기(7)가 따로 온다

    def test_nothing_copied(self):
        self.assertIsNone(self.wait([5]))
        self.assertLessEqual(self.t, clipboard.COPY_SECONDS + 0.02)


class RegisterKey(Base):
    def setUp(self):
        super().setUp()
        self.sent, self.copies, self.how = 0, True, "sent"
        self.game_text = RARE_WAY           # 마우스 아래 아이템
        self.clip.text = "옛 내용"
        self.seq = 10

        def send():
            if self.how is None:
                return None
            self.sent += 1
            if self.how == "sent" and self.copies:
                self.clip.text = self.game_text
                self.seq += 2
            return self.how
        self.actions.send_copy = send
        self.actions.sequence = lambda: self.seq
        self.actions.wait_copied = lambda before: None if self.seq == before else 0.02

    def press(self):
        return self.actions.register(send=True)

    def test_one_press_one_copy_one_read(self):
        self.assertEqual(self.press(), WAYSTONE)
        self.assertEqual((self.sent, self.clip.reads), (1, 1))
        self.assertIn("Ctrl+C를 한 번 보냈습니다(복사까지 20ms)", "\n".join(self.logs))
        self.game_text = RITUAL_TAB
        self.assertEqual(self.press(), TABLET)
        self.assertEqual((self.sent, self.clip.reads), (2, 2))

    def test_nothing_copied_does_not_read_the_old_clipboard(self):
        self.copies, self.clip.text = False, MIRROR_TAB     # 전에 복사해 둔 서판
        self.assertEqual(self.press(), FAIL)
        self.assertEqual((self.sent, self.clip.reads), (1, 0))
        self.assertIn("복사된 아이템이 없습니다", self.logs[-1])
        self.assertEqual(self.tablets(), [])

    def test_not_sent(self):
        for how, text in (("front", "맨 앞이 아니라"), ("keys", "키를 떼고"), ("blocked", "막아"), ("lost", "도우미"),
                          ("refused", "다시 누르세요"), ("odd", "odd")):
            self.how = how
            self.assertEqual(self.press(), FAIL)
            self.assertIn(text, self.logs[-1])
        self.assertEqual(self.clip.reads, 0)

    def test_other_items_are_reported(self):
        self.game_text = "아이템 종류: 화폐\n아이템 희귀도: 화폐\n카오스 오브"
        self.assertEqual(self.press(), FAIL)
        self.assertIn("경로석이나 서판이 아닙니다", self.logs[-1])
        self.assertNotIn("카오스", "\n".join(self.logs))

    def test_same_tablet_is_confirmed_by_a_second_press(self):
        self.game_text = RITUAL_TAB
        self.assertEqual([self.press(), self.press(), self.press()], [TABLET, ASK, TABLET])
        self.assertEqual((self.sent, self.clip.reads), (3, 3))

    def test_failed_copy_drops_the_question(self):
        self.game_text = RITUAL_TAB
        self.press(), self.press()
        self.copies = False
        self.assertEqual(self.press(), FAIL)
        self.copies = True
        self.assertEqual(self.press(), ASK)

    def test_button_never_sends(self):
        self.clip.text = RITUAL_TAB
        self.assertEqual(self.actions.register(), TABLET)
        self.assertEqual((self.sent, self.clip.reads), (0, 1))

    def test_sending_off_reads_what_is_there(self):
        self.how, self.clip.text = None, RITUAL_TAB
        self.assertEqual(self.press(), TABLET)
        self.assertEqual((self.sent, self.clip.reads), (0, 1))

    # 묶음의 시작과 끝을 등록 키로(사용자 결정 2026-12-22). 누름마다 (보낸 횟수, 읽은 횟수)를 센다

    def counts(self):
        return self.sent, self.clip.reads

    def off(self):
        self.toggle("2026-12-09 09:30:00")
        self.events, self.sounds[:], self.logs[:] = [], [], []
        self.actions.on_event = self.events.append

    def batches(self):
        return self.store.db.execute("SELECT id, closed_at IS NULL FROM batches ORDER BY id").fetchall()

    def test_start_asks_without_sending_or_reading_then_registers(self):
        for text, result in ((RITUAL_TAB, TABLET), (RARE_WAY, WAYSTONE)):
            self.off()
            self.game_text, (sent, reads), n = text, self.counts(), len(self.batches())
            self.assertEqual(self.press(), ASK)
            self.assertEqual((self.counts(), len(self.batches())), ((sent, reads), n))      # 첫 누름: 0회, 0회
            self.assertEqual((self.events[-1]["type"], self.events[-1]["kind"]), ("ask", "start"))
            self.assertIn("새 묶음을 시작할까요?", self.logs[-1])
            self.assertEqual(self.press(), result)
            self.assertEqual(self.counts(), (sent + 1, reads + 1))                          # 두 번째: 1회, 1회
            self.assertEqual((len(self.batches()), self.store.open_batch()), (n + 1, n + 1))
            self.assertEqual(self.sounds, [ASK, result, ON])
            self.assertEqual(self.events[-1]["note"], f"묶음 {n + 1} 시작")
        self.assertEqual(self.tablets(), [(2, "Standard")])

    def test_start_too_late_asks_again(self):
        self.off()
        self.press()
        self.t = 10.5
        self.assertEqual(self.press(), ASK)
        self.assertEqual((self.counts(), self.store.open_batch()), ((0, 0), None))

    def test_start_when_the_item_cannot_be_copied(self):
        self.off()
        self.copies = False
        self.assertEqual([self.press(), self.press()], [ASK, FAIL])
        self.assertEqual((self.counts(), self.store.open_batch()), ((1, 0), 2))     # 묶음은 열린다. 다시 보내지 않는다

    def test_start_button_opens_only_the_batch(self):
        self.off()
        self.press()
        self.assertEqual(self.actions.accept(), ON)
        self.assertEqual((self.counts(), self.store.open_batch(), self.tablets()), ((0, 0), 2, []))
        self.assertEqual(self.actions.accept(), FAIL)       # 두 번 눌러도 한 번

    def test_start_declined_or_answered_by_the_toggle_key(self):
        self.off()
        self.press()
        self.actions.decline()
        self.assertEqual(self.press(), ASK)                 # 묻던 것을 버렸으므로 다시 묻는다
        self.toggle("2026-12-09 09:31:00")                  # 묻는 사이 Ctrl+F3
        self.assertIn({"type": "answered"}, self.events)
        self.game_text = RITUAL_TAB
        self.assertEqual(self.press(), TABLET)
        self.assertEqual((self.counts(), len(self.batches())), ((1, 1), 2))

    def test_register_button_is_refused_while_off(self):
        self.off()
        self.press()
        self.assertEqual(self.actions.register(), FAIL)
        self.assertEqual((self.counts(), self.store.open_batch()), ((0, 0), None))

    def played(self, capture=True):
        self.events = []
        self.actions.on_event = self.events.append
        self.game_text = MIRROR_TAB
        self.press()
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        if capture:
            self.actions.capture()
        self.now = "2026-12-09 20:06:00"
        self.game_text = RITUAL_TAB
        self.sounds.clear()

    def test_switch_uses_the_tablet_read_by_the_first_press(self):
        self.played()
        self.assertEqual(self.press(), ASK)
        self.assertEqual(self.counts(), (2, 2))             # 첫 누름: 서판인 것을 알려고 1회, 1회
        self.assertEqual((self.events[-1]["kind"], self.events[-1]["batch"], self.events[-1]["uncaptured"]),
                         ("switch", 1, False))
        self.assertEqual((self.batches(), len(self.tablets())), ([(1, 1)], 1))
        self.game_text = RARE_WAY                           # 마우스가 옮겨 가도 읽어 둔 서판을 쓴다
        self.assertEqual(self.press(), TABLET)
        self.assertEqual(self.counts(), (2, 2))             # 두 번째 누름: 0회, 0회
        self.assertEqual(self.batches(), [(1, 0), (2, 1)])
        self.assertEqual(self.tablets(), [(1, "Standard"), (2, "Standard")])
        self.assertEqual(self.store.current_tablets()[1][0]["base"], "종이배 서판")
        registered = [e for e in self.events if e["type"] == "registered"][-1]
        self.assertEqual((registered["note"], registered["count"]), ("묶음 1 끝 · 묶음 2 시작", 1))
        self.assertEqual(self.sounds, [ASK, TABLET, ON])
        self.assertEqual(self.store.db.execute("SELECT status FROM runs").fetchall(), [("completed",)])

    def test_switch_button_and_time_out(self):
        self.played()
        self.press()
        self.t = 10.5
        self.assertEqual(self.actions.accept(), FAIL)       # 늦으면 아무것도 바꾸지 않는다
        self.assertIsNone(self.actions._asked)              # 읽어 둔 텍스트도 버린다
        self.assertEqual(self.batches(), [(1, 1)])
        self.assertEqual(self.press(), ASK)                 # 시간이 지난 뒤의 누름은 새로 묻는다
        self.t = 21
        self.assertEqual((self.press(), self.counts()), (ASK, (4, 4)))
        self.assertEqual((self.actions.accept(), self.counts()), (TABLET, (4, 4)))
        self.assertEqual(self.batches(), [(1, 0), (2, 1)])

    def test_switch_warns_about_the_uncaptured_run(self):
        self.played(capture=False)
        self.press()
        self.assertTrue(self.events[-1]["uncaptured"])
        self.assertIn("통계에서 빠집니다", self.logs[-1])
        self.press()
        self.assertEqual(self.store.db.execute("SELECT status FROM runs").fetchall(), [("skipped",)])

    def test_capture_or_map_entry_drops_the_switch_question(self):
        self.played(capture=False)
        self.press()
        self.actions.capture()                              # 그 사이 캡처하면 옆 창이 덮이므로 다시 묻는다
        self.assertEqual((self.press(), len(self.batches())), (ASK, 1))
        self.actions.in_map = lambda: True                  # 묻는 사이 맵에 들어감
        self.actions.publish()
        self.assertEqual(self.events[-1], {"type": "answered"})
        self.assertEqual((self.press(), len(self.batches())), (FAIL, 1))

    def test_tablet_inside_a_map_changes_nothing(self):
        self.actions.in_map = lambda: True
        self.game.play(area("20:00:00", "MapA", 1))
        self.game_text = RITUAL_TAB
        self.assertEqual(self.press(), FAIL)
        self.assertIn("맵 안에서는 묶음을 바꾸지 않습니다", self.logs[-1])
        self.assertEqual((self.batches(), self.tablets(), self.counts()), ([(1, 1)], [], (1, 1)))
        self.game_text = RARE_WAY                           # 경로석은 평소대로
        self.assertEqual(self.press(), WAYSTONE)

    def test_waystone_in_a_played_batch_does_not_ask(self):
        self.played()
        self.game_text = RARE_WAY
        self.assertEqual((self.press(), self.batches()), (WAYSTONE, [(1, 1)]))

    def test_choose_a_master_only_when_there_is_none(self):
        self.actions.masters = [{"id": "jado", "name": "자도"}]
        self.off()
        self.press(), self.press()
        self.assertEqual([e["type"] for e in self.events], ["ask", "pick_master", "registered"])
        self.actions.set_master("jado")
        self.off()
        self.press(), self.press()
        self.assertNotIn("pick_master", [e["type"] for e in self.events])


class LoopSend(unittest.TestCase):
    def loop(self, handler=None, link=None, game=GAME, on=True, local=False):
        loop = hotkeys.HotkeyLoop([("등록", "F4", handler or (lambda: None), "recording")], log=lambda t: None,
                                  game_class=game)
        loop.copy_on, loop.local_copy, loop.copy_name = on, local, "등록"
        if link:
            loop.attach(link)
        loop._handlers = {1: ("등록", loop.bindings[0][2])}
        return loop

    def link(self, how="sent"):
        link = FakeLink()
        link.copies = []
        link.copy = lambda n, cls: link.copies.append((n, cls)) or how
        return link

    def test_once_per_press_and_only_while_handling(self):
        link, results = self.link(), []
        loop = self.loop(lambda: results.extend([loop.send_copy(), loop.send_copy()]), link)
        self.assertIsNone(loop.send_copy())             # 단추·이벤트: 처리 중인 단축키가 없다
        loop._handle(1)
        self.assertEqual(results, ["sent", None])
        self.assertEqual(link.copies, [(1, GAME)])
        self.assertIsNone(loop.send_copy())             # 처리가 끝난 뒤

    def test_a_failing_handler_leaves_no_permission(self):
        link = self.link()
        loop = self.loop(lambda: 1 / 0, link)
        loop._handle(1)
        self.assertIsNone(loop.send_copy())
        self.assertEqual(link.copies, [])

    def test_when_it_does_not_send(self):
        self.assertTrue(self.loop(link=self.link()).can_send_copy())
        self.assertTrue(self.loop(local=True).can_send_copy())
        self.assertFalse(self.loop().can_send_copy())                           # 일반 권한, 도우미 없음
        self.assertFalse(self.loop(link=self.link(), on=False).can_send_copy())     # 설정으로 끔
        self.assertFalse(self.loop(link=self.link(), game=None).can_send_copy())    # 게임 창을 가릴 수 없음

    def test_other_hotkeys_cannot_send(self):
        link, results = self.link(), []
        loop = self.loop(lambda: results.append(loop.send_copy()), link)
        loop.copy_name = "캡처"
        loop._handle(1)
        self.assertEqual((results, link.copies), ([None], []))

    def test_only_the_register_key_is_marked_for_the_helper(self):
        marked = []
        link = self.link()
        link.register = lambda n, mods, vk, copy=False: marked.append((n, copy)) or (True, 0)
        loop = hotkeys.HotkeyLoop([("기록", "Ctrl+F3", None), ("등록", "F4", None)], log=lambda t: None)
        loop.attach(link)
        loop.copy_name = "등록"
        loop._sync()
        self.assertEqual(marked, [(1, False), (2, True)])

    def test_lost_helper(self):
        results = []
        loop = self.loop(lambda: results.append(loop.send_copy()), self.link(None))
        loop._handle(1)
        self.assertEqual(results, ["lost"])

    def test_local_send(self):
        results = []
        loop = self.loop(lambda: results.append(loop.send_copy()), local=True)
        with mock.patch.object(copykey, "send_copy", return_value="sent") as send:
            loop._handle(1)
        self.assertEqual(results, ["sent"])
        send.assert_called_once_with(GAME)


class CopyPress(unittest.TestCase):
    def setUp(self):
        self.t = 0.0
        self.press = hh.CopyPress(lambda: self.t)
        self.press.keys.add(3)              # 3: 등록 키

    def test_once_per_press(self):
        self.assertFalse(self.press.take(3))
        self.press.received(3)
        self.press.received(3)              # 부탁 없이 두 번 눌러도 한 번분
        self.assertEqual([self.press.take(3), self.press.take(3)], [True, False])

    def test_other_hotkeys_leave_nothing_and_cancel(self):
        self.press.received(2)
        self.assertFalse(self.press.take(2))
        self.press.received(3)
        self.press.received(2)              # 다른 단축키를 받으면 앞의 누름은 무효
        self.assertFalse(self.press.take(3))

    def test_old_press(self):
        for age, ok in ((hh.PRESS_SECONDS, True), (hh.PRESS_SECONDS + 0.01, False)):
            self.t = 0.0
            self.press.received(3)
            self.t = age
            self.assertIs(self.press.take(3), ok)

    def test_unregistered(self):
        self.press.received(3)
        self.press.forget(3)
        self.assertFalse(self.press.take(3))


class HelperSend(H.InProcessHelper):
    test_round_trip = test_loop_through_helper = None       # 물려받은 시험은 test_hotkey_helper에서 돈다

    def test_helper_sends_only_for_a_key_it_received(self):
        sent = []
        with mock.patch.object(copykey, "send_copy", side_effect=lambda cls: sent.append(cls) or "sent"):
            link, u, box = self.start()
            keys = []
            link.on_key = keys.append
            f4 = hotkeys.parse_key("F4")
            link.register(3, *f4, copy=True)
            link.register(2, *hotkeys.parse_key("F3"))
            self.assertEqual(link.copy(3, GAME), "refused")         # 아직 누르지 않았다
            ctypes.windll.user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_HOTKEY, 3, 0)
            self.assertTrue(wait(lambda: keys == [3]))
            self.assertEqual(link.copy(3, GAME), "sent")
            self.assertEqual(link.copy(3, GAME), "refused")         # 같은 누름에 두 번째
            ctypes.windll.user32.PostThreadMessageW(link.helper_thread, hotkeys.WM_HOTKEY, 2, 0)
            self.assertTrue(wait(lambda: keys == [3, 2]))
            self.assertEqual(link.copy(2, GAME), "refused")         # 받았지만 등록 키가 아니다
            self.assertEqual(sent, [GAME])
            link.close()
            box["thread"].join(10)


class Settings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {paths.ENV: tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = settings.load(M.ROOT)

    def test_default_on(self):
        self.assertIs(settings.defaults(M.ROOT)["register_sends_copy"], True)

    def test_settings_diff(self):
        off = dict(self.cfg, register_sends_copy=False)
        self.assertIn("보내지 않게", menu.settings_diff(self.cfg, off)[1])
        self.assertIn("대신 보내게", menu.settings_diff(off, self.cfg)[1])

    def start(self, link, elevated=False, image=None, **changes):
        logs = []
        with mock.patch.object(hotkeys.HotkeyLoop, "start", lambda self: self), \
                mock.patch.object(hh, "is_elevated", lambda: elevated):
            loop, actions = M.start_hotkeys(dict(self.cfg, **changes), image=image, log=logs.append,
                                            helper=lambda cfg, log, image: (link, "시험", None))
        return loop, actions, "\n".join(logs)

    def test_wiring(self):
        link = FakeLink()
        loop, actions, logs = self.start(link)
        self.assertTrue(loop.can_send_copy())
        self.assertEqual(loop.copy_name, loop.bindings[2][0])
        self.assertNotIn("대신 보내지 못합니다", logs)
        with mock.patch.object(actions, "register") as register:
            loop.bindings[2][2]()                                   # 등록 키의 처리 함수
        register.assert_called_once_with(send=True)
        self.assertEqual([b[3] for b in loop.bindings], [None, "recording", None])     # 등록 키는 꺼져 있어도(묶음 시작)
        self.assertTrue(self.start(None, elevated=True)[0].can_send_copy())     # 관리자 터미널의 watch
        loop, _, logs = self.start(None)                            # UAC 거절: 예전 방식이라고 알린다
        self.assertFalse(loop.can_send_copy())
        self.assertIn("Ctrl+C를 누른 뒤 F4", logs)
        loop, _, logs = self.start(link, register_sends_copy=False)
        self.assertFalse(loop.can_send_copy())
        self.assertNotIn("대신 보내지 못합니다", logs)
        self.assertFalse(self.start(link, image="x.png")[0].can_send_copy())


if __name__ == "__main__":
    unittest.main()
