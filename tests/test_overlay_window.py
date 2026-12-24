"""오버레이 창(tkinter). 창은 화면 밖에 투명도 0으로 만들고, 단추는 invoke()로 누른다. 다른 창에 입력을 보내지 않는다.
시험마다 맨 앞 창이 이 프로세스의 창이 되지 않았는지(포커스를 가져가지 않았는지) 확인한다."""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace

import tk_cleanup

if sys.platform == "win32":
    import tkinter as tk
    from ctypes import wintypes
    from tracker import overlay
    from tracker import overlay_view as view
    from tracker.capture import screen_bounds
    from tracker.hotkeys import own_window

KEYS = {"toggle": "Ctrl+F3", "capture": "F3", "register": "F4"}


def foreground():
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    return user32.GetForegroundWindow()


def active():
    """이 스레드의 활성 창. 포커스 잠금 때문에 맨 앞 창이 안 바뀌어도, 활성화하려 했으면 여기에 나타난다."""
    user32 = ctypes.WinDLL("user32")
    user32.GetActiveWindow.restype = wintypes.HWND
    return user32.GetActiveWindow()


def status(**kw):
    base = {"recording": True, "batch_id": 3, "tablets": 1, "slots": 4, "runs": 0, "in_map": False, "at_home": True,
            "tablet_names": ["환영 서판"], "recorded": 1, "skipped": [], "waystone": None, "keys": dict(KEYS),
            "last_run": {"id": 1, "area": "MapA", "started_at": "2026-12-09 20:00:00", "ended_at": None,
                         "status": "completed", "captures": 0, "occupied": None}}
    base.update(kw)
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self.addCleanup(tk_cleanup.release, self)       # 맨 마지막 정리: Tk 객체를 메인 스레드에서 지운다
        self.calls = []
        self.saved = []
        self.changed = []
        self.trial = True
        # 가짜 단축키 스레드: 맡긴 일을 차례대로 쌓아 두었다가 run_hotkey_thread()에서 한다.
        # held는 Windows에 등록해 둔 우리 키(해제 전에는 시험 등록이 실패한다)
        self.queue = []
        self.held = {"F3", "F4", "Ctrl+F3"}
        vx, vy, vw, vh = screen_bounds()
        commands = {name: self.recorder(name) for name in
                    ("toggle", "capture", "register", "cancel", "yes", "no", "suspend", "stats", "settings", "quit",
                     "master", "app_update", "capture_icon", "ask_capture", "keep_capture", "discard_capture", "glyphs")}
        record_suspend = commands["suspend"]

        def suspend(on):
            record_suspend(on)
            self.queue.append(lambda: self.held.clear() if on else self.held.update(self.ov.keys.values()))
        commands["suspend"] = suspend
        self.root = tk.Tk()
        # 창은 화면 밖의 가짜 모니터 안에 둔다(펼칠 방향과 안쪽 밀기가 실제 모니터로 끌어오지 않게)
        self.fake_monitor = (vx - 5000, vy - 3000, 1920, 1080)
        mx, my = self.fake_monitor[:2]
        settings = {"x": mx + 1852, "y": my + 160, "help_seen": True, "expanded_alpha": 0.75,
                    "collapsed_alpha": 0.9, "popup_alpha": 0.95, "collapse_after_seconds": 20, "popup_seconds": 6}
        self.ov = overlay.Overlay(self.root, settings, KEYS, commands, self.saved.append,
                                  change_key=lambda a, s: self.changed.append((a, s)),
                                  trial_register=lambda spec, done: self.queue.append(
                                      lambda: done(self.trial and spec not in self.held)),
                                  defaults=dict(KEYS), reserved={"Alt+E": "가격 검색 오버레이와 겹칩니다."},
                                  reminder_runs=10, keep_inside=False, front=False,
                                  monitor=lambda x, y: self.fake_monitor)
        self.ov.reminder.area = lambda: (self.fake_monitor, self.cells)     # 띠도 화면 밖의 가짜 모니터에
        self.cells = None
        self.root.update()
        self.assertFalse(active(), "만들 때 창이 활성화되었다")

    def tearDown(self):
        self.root.update()
        self.assertFalse(active(), "창이 활성화되었다")
        self.assertFalse(own_window(foreground()), "오버레이가 포커스를 가져갔다")
        self.root.destroy()

    def recorder(self, name):
        return lambda *args: self.calls.append((name,) + args)

    def finish(self, worker):
        """다른 스레드가 끝나기를 기다린다. 그 스레드의 bridge.post(root.quit)은 메인 스레드가 이벤트를 처리할 때까지
        돌아오지 않으므로 Tk를 돌리며 기다린다. 그 스레드가 bridge(루트)를 쥔 채 시험 뒤까지 남으면 루트가 그 스레드에서
        지워질 수 있다(tk_cleanup)."""
        for _ in range(100):
            if not worker.is_alive():
                break
            self.root.update()
            worker.join(0.05)
        self.assertFalse(worker.is_alive())

    def run_hotkey_thread(self):
        while self.queue:
            self.queue.pop(0)()

    def alpha(self, win):
        return round(float(win.attributes("-alpha")), 2)


DONE = dict(status()["last_run"], captures=1, occupied=7)
EMPTY = dict(DONE, occupied=0)


def captured(occupied=7, ask=True, **kw):
    return dict({"type": "captured", "id": 5, "occupied": occupied, "added": False, "replaced": False, "ask": ask,
                 "key": "F3"}, **kw)


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class CaptureReminderWindow(Base):
    """캡처 알림 띠, 아이콘 반짝임, 아이콘 클릭 캡처와 "저장할까요?"(2026-12-22)."""

    def setUp(self):
        super().setUp()
        self.r = self.ov.reminder

    def click(self, button=1):
        self.ov.icon.event_generate(f"<ButtonPress-{button}>", x=20, y=20)
        self.ov.icon.event_generate(f"<ButtonRelease-{button}>", x=20, y=20)

    def due(self):
        self.ov.set_front(True)
        self.ov.set_status(status())
        self.root.update()

    def pump(self, ms):
        self.root.after(ms, self.root.quit)
        self.root.mainloop()

    def test_nothing_is_made_until_due(self):
        self.ov.set_front(True)
        self.ov.set_status(status(last_run=DONE))
        self.assertEqual((self.r.banner.win, self.r.hint.win, self.r.job), (None, None, None))

    def test_banner_follows_the_overlay_rules(self):
        self.due()
        banner, hint = self.r.banner, self.r.hint
        for note in (banner, hint):
            self.assertEqual(self.alpha(note.win), 0.95)
            style = overlay.exstyle(note.hwnd)
            for bit in (overlay.WS_EX_NOACTIVATE, overlay.WS_EX_TOOLWINDOW, overlay.WS_EX_TRANSPARENT):
                self.assertTrue(style & bit)        # 보이는 동안에도 클릭은 게임으로
            self.assertEqual((note.win.winfo_rootx(), note.win.winfo_rooty()), note.rect[:2])
            self.assertIn(note.rect, self.ov.rects)     # 캡처 때 겹치면 숨길 창
        self.assertEqual(banner.big.cget("text"), "보상 캡처 · 인벤토리를 열고 [F3]")
        mx, my, mw, mh = self.fake_monitor
        x, y, bw, h = banner.rect
        self.assertLessEqual(abs(x + bw / 2 - (mx + mw / 2)), 1)
        self.ov.set_front(False)
        self.assertEqual((self.alpha(banner.win), self.alpha(hint.win), self.r.job, self.r.rects()), (0.0, 0.0, None, []))
        self.ov.set_front(True)
        self.assertEqual((self.alpha(banner.win), self.alpha(hint.win)), (0.95, 0.95))
        for gone in (status(last_run=DONE), status(recording=False), status(in_map=True)):
            self.ov.set_status(status())
            self.assertTrue(banner.shown and hint.shown)
            self.ov.set_status(gone)
            self.assertEqual((self.alpha(banner.win), self.alpha(hint.win), self.r.job), (0.0, 0.0, None))

    def test_banner_only_in_the_hideout(self):
        """사용자 결정 2026-12-23. 마을 등에 있는 동안 숨고, 돌아오면 다시 보인다. 반짝임은 그대로."""
        self.due()
        self.assertTrue(self.r.banner.shown)
        for place in (False, None):
            self.ov.set_status(status(at_home=place))
            self.assertEqual((self.r.banner.shown, self.r.due, bool(self.r.job)), (False, True, True))
        self.ov.set_status(status())
        self.assertTrue(self.r.banner.shown)
        self.r.captured(captured(occupied=0))           # 아이템이 안 보임을 알리는 띠도 같다
        self.ov.set_status(status(last_run=EMPTY, at_home=False))
        self.assertEqual((self.r.banner.shown, self.r.empty), (False, True))
        self.ov.set_status(status(last_run=EMPTY))
        self.assertIn("아이템이 안 보임", self.r.banner.big.cget("text"))

    def test_next_step_guide(self):
        """캡처할 것이 없으면 은신처에서만 띠 자리에 다음 할 일. 캡처 띠와 함께 뜨지 않고, 타이머가 없고, 따로 끈다."""
        self.due()
        self.assertFalse(self.r.guide.shown)
        self.ov.set_status(status(last_run=DONE))
        guide = self.r.guide
        self.assertEqual((guide.shown, self.r.banner.shown, self.r.job), (True, False, None))
        self.assertIn(guide.rect, self.ov.rects)        # 캡처할 때 띠처럼 숨는다
        self.assertTrue(overlay.exstyle(guide.hwnd) & overlay.WS_EX_TRANSPARENT)
        self.ov.set_status(status(last_run=DONE, at_home=False))
        self.assertFalse(guide.shown)
        self.ov.set_status(status(last_run=DONE))
        self.ov.set_front(False)
        self.assertFalse(guide.shown)
        self.ov.set_front(True)
        self.ov.set_reminders({"next_step": False})
        self.assertFalse(guide.shown)
        self.ov.set_status(status())
        self.assertTrue(self.r.banner.shown)            # 캡처 띠는 따로다

    def test_hint_is_next_to_the_icon_only_while_a_right_click_captures(self):
        self.due()
        hint = self.r.hint
        self.assertEqual(hint.big.cget("text"), "오른쪽 클릭으로 캡처")
        self.assertFalse(view.overlaps(hint.rect, self.ov.window_rect))
        ix, iy, iw, ih = self.ov.window_rect
        self.assertLessEqual(ix - (hint.rect[0] + hint.rect[2]), 10)        # 아이콘이 오른쪽에 있으니 왼쪽 옆
        self.ov.notice("다른 알림", "remind")           # 옆 창과 같은 자리라 그동안 접는다
        self.assertFalse(hint.shown)
        self.ov.hide_popup()
        self.assertTrue(hint.shown)
        self.ov.expand()
        self.assertFalse(hint.shown)

    def test_blinks_only_while_the_icon_is_a_capture_button(self):
        self.due()
        color = lambda: self.ov.icon.itemcget(self.ov.icon_dot, "fill")
        seen = {color()}
        self.pump(700)
        seen.add(color())
        self.assertEqual(seen, {view.COLORS["warn"], view.COLORS["good"]})
        self.click()                                # 왼쪽 클릭은 언제나 펼친다
        self.assertTrue(self.ov.expanded)
        self.assertEqual((self.r.job, self.calls), (None, []))
        self.assertTrue(self.r.banner.shown)        # 펼쳐도 띠는 그대로
        self.ov.collapse()
        self.assertIsNotNone(self.r.job)
        self.ov.set_status(status(last_run=DONE))
        self.assertEqual((self.r.job, color()), (None, view.COLORS["good"]))

    def test_one_right_click_asks_for_one_capture(self):
        self.due()
        self.click(3)
        self.click(3)                               # 두 번 눌러도 한 번
        self.assertEqual(self.calls, [("capture_icon",)])
        self.assertFalse(self.ov.expanded)
        self.ov.event({"type": "fail", "text": "화면을 복사하지 못했습니다"})
        self.assertIsNotNone(self.r.job)
        self.click(3)
        self.assertEqual(self.calls, [("capture_icon",)] * 2)

    def test_right_click_does_nothing_when_not_blinking(self):
        self.ov.set_front(True)
        for s in (status(last_run=DONE), status(recording=False), status(in_map=True), status(last_run=None)):
            self.ov.set_status(s)
            self.click(3)
        self.assertEqual((self.calls, self.ov.expanded), ([], False))

    def test_question_buttons(self):
        for n, calls in enumerate(([("keep_capture", 5)], [("discard_capture", 5)],
                                   [("ask_capture", False), ("keep_capture", 5)])):
            self.due()
            self.calls.clear()
            self.ov.event(captured())
            self.ov.set_status(status(last_run=DONE, unconfirmed=5))
            self.assertFalse(self.r.banner.shown)
            self.assertIsNone(self.ov.popup_job)    # 시간이 지나도 닫히지 않는다
            row = [w for w in self.ov.popup_body.winfo_children() if isinstance(w, tk.Frame)][0]
            self.assertEqual([b["text"] for b in row.winfo_children()], ["저장", "버리기", "다시 보지 않기"])
            self.assertIn("설정에서", self.ov.popup_body.winfo_children()[-1]["text"])
            self.assertEqual(self.saved, [])
            row.winfo_children()[n].invoke()
            self.assertEqual(self.calls, calls)
            self.assertIsNone(self.ov.popup_model)
        self.assertEqual(self.saved, [{"overlay": {"capture_confirm": False}}])

    def test_no_question_when_turned_off(self):
        self.due()
        self.ov.event(captured(ask=False))
        self.ov.set_status(status(last_run=DONE))
        self.assertIsNone(self.ov.popup_model)

    def test_question_comes_back_and_closes_with_the_run(self):
        self.due()
        self.ov.event(captured(added=True))
        self.ov.set_status(status(last_run=DONE, unconfirmed=5))
        self.ov.event({"type": "fail", "text": "다른 알림"})
        self.assertEqual(self.ov.popup_model.kind, "message")
        self.ov.hide_popup()
        self.assertEqual(self.ov.popup_model.kind, "capture")
        self.ov.set_status(status(last_run=dict(DONE, status="active"), in_map=True, unconfirmed=None))
        self.assertIsNone(self.ov.popup_model)

    def test_empty_capture_waits_then_goes_on(self):
        """아이템이 안 보인 캡처: 띠를 유지하다가, 정한 시간 동안 다시 캡처하지 않으면 그대로 두고 내린다."""
        self.assertEqual(self.ov.s.get("empty_capture_seconds", 20), 20)
        self.ov.s["empty_capture_seconds"] = 0.3
        for ask in (True, False):
            self.due()
            self.calls.clear()
            self.ov.event(captured(0, ask))
            self.ov.set_status(status(last_run=EMPTY, unconfirmed=5 if ask else None))
            self.assertTrue(self.r.banner.shown and self.r.due)
            self.assertIn("다시 캡처 [F3]", self.r.banner.big.cget("text"))
            self.assertIn("아이템이 보이지 않습니다", self.ov.popup_model.title + " ".join(self.ov.popup_model.lines))
            self.assertEqual(self.ov.icon.itemcget(self.ov.icon_dot, "outline") in view.BLINK, True)
            self.pump(500)
            self.assertFalse(self.r.banner.shown or self.r.due)
            self.assertEqual(self.calls, [("keep_capture", 5)] if ask else [])      # 화면을 읽는 명령은 없다
            self.assertNotIn("capture", getattr(self.ov.popup_model, "kind", ""))
            self.assertIsNone(self.r.empty_job)
            self.ov.hide_popup()

    def test_empty_wait_ends_when_something_happens(self):
        def begin():
            self.due()
            self.ov.event(captured(0))
            self.ov.set_status(status(last_run=EMPTY, unconfirmed=5))
            self.assertIsNotNone(self.r.empty_job)
        begin()
        self.click(3)                               # 기다리는 동안 오른쪽 클릭으로 다시 캡처할 수 있다
        self.assertEqual(self.calls, [("capture_icon",)])
        self.ov.event(captured())
        self.ov.set_status(status(last_run=DONE, unconfirmed=5))
        self.assertEqual((self.r.empty_job, self.r.due), (None, False))
        for s in (status(last_run=dict(EMPTY, status="active"), in_map=True), status(recording=False)):
            begin()
            self.ov.set_status(s)
            self.assertEqual((self.r.empty_job, self.r.due), (None, False))
        begin()
        [w for w in self.ov.popup_body.winfo_children() if isinstance(w, tk.Frame)][0].winfo_children()[0].invoke()
        self.assertEqual((self.r.empty_job, self.r.due, self.r.banner.shown), (None, False, False))    # [저장]

    def test_banner_moves_aside_from_the_popup(self):
        mx, my = self.fake_monitor[:2]
        self.ov.anchor = (mx + 1300, my + 30)       # 옆 창이 위쪽 가운데로 온다
        self.ov.expand()
        self.due()
        self.ov.event(captured(0))
        self.ov.set_status(status(last_run=EMPTY, unconfirmed=5))
        self.assertTrue(self.r.banner.shown)
        self.assertFalse(view.overlaps(self.r.banner.rect, self.ov.popup_rect))
        self.assertFalse(view.overlaps(self.r.banner.rect, self.ov.window_rect))

    def test_switches(self):
        self.due()
        self.ov.set_reminders({"icon_capture": False})
        self.assertIsNone(self.r.job)
        self.assertTrue(self.r.banner.shown)
        self.assertFalse(self.r.hint.shown)
        self.assertEqual(self.r.banner.small.winfo_manager(), "")
        self.click(3)
        self.assertEqual((self.calls, self.ov.expanded), ([], False))
        self.ov.set_reminders({"capture_banner": False, "icon_capture": True})
        self.assertFalse(self.r.banner.shown)
        self.assertTrue(self.r.hint.shown)
        self.assertIsNotNone(self.r.job)

    def test_banner_over_the_cells_is_hidden_while_copying(self):
        self.cells = self.fake_monitor              # 비킬 곳이 없는 영역
        self.due()
        bridge, seen = overlay.Bridge(self.root), {}

        def press_capture():
            with overlay.capture_guard(self.ov, bridge, lambda grid: self.r.banner.rect)(None):
                seen["inside"] = (self.alpha(self.r.banner.win), list(self.ov.rects), self.r.job)
            bridge.post(self.root.quit)
        worker = threading.Thread(target=press_capture)
        worker.start()
        self.root.after(5000, self.root.quit)
        self.root.mainloop()
        self.finish(worker)
        self.assertEqual(seen["inside"], (0.0, [], None))
        self.assertEqual(self.alpha(self.r.banner.win), 0.95)


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class CaptureValue(Base):
    """캡처한 판의 가치(2026-12-24): 옆 창의 "계산 중…"이 값으로 바뀌고, 펼친 창에도 남는다. 버리기·다시 찍기·맵 입장에 지운다."""
    KEY = (5, "t1")
    VALUE = {"state": "value", "as_of": "2026-12-09 19:00:00", "without": False,
             "run": {"id": 1, "seconds": 372.0, "divine": 0.82, "chaos": 164.0, "items": 13, "unknown": 0, "unpriced": 0,
                     "excluded": {}},
             "batch": {"runs": 3, "seconds": 1120.0, "divine": 2.41, "per_hour": 7.7, "unknown": 0, "unpriced": 0,
                       "unanalyzed": 0}}
    HEAD = "이번 판 약 0.82 div · 164 카오스"

    def capture(self, ask=True, taken_at="t1", valuing=True, **kw):
        self.ov.set_front(True)
        self.ov.event(captured(ask=ask, taken_at=taken_at, valuing=valuing, **kw))
        self.ov.set_status(status(last_run=DONE, runs=1, unconfirmed=5 if ask else None))
        self.root.update()

    def texts(self, frame=None):
        out = []
        for w in (frame or self.ov.popup_body).winfo_children():
            out += self.texts(w) if isinstance(w, tk.Frame) else [w["text"]]
        return out

    def button(self, text, frame=None):
        for w in (frame or self.ov.popup_body).winfo_children():
            if isinstance(w, tk.Frame):
                got = self.button(text, w)
                if got:
                    return got
            elif isinstance(w, tk.Button) and w["text"] == text:
                return w
        return None

    def test_value_fills_the_question_in_place(self):
        self.capture()
        self.assertIn("계산 중…", self.texts())
        self.ov.set_value(self.KEY, self.VALUE)
        self.assertIn(self.HEAD, self.texts())
        self.assertNotIn("계산 중…", self.texts())
        self.assertEqual((self.ov.popup_model.kind, self.ov.popup_job), ("capture", None))   # 여전히 답을 기다린다
        self.button("버리기").invoke()
        self.assertEqual(self.calls, [("discard_capture", 5)])

    def test_panel_shows_it_each_time_it_is_opened(self):
        self.capture()
        self.ov.set_value(self.KEY, self.VALUE)
        for _ in range(2):
            self.ov.expand()
            self.root.update()
            self.assertEqual(self.ov.now_title["text"], "캡처됨 · 이번 판 0.82 div")
            self.assertIn("이 묶음 3판  18분 40초 · 2.41 div", self.ov.now_note["text"])
            self.assertIn("시세 ", self.ov.now_small["text"])
            self.assertTrue(self.ov.now_small.winfo_manager())
            self.assertFalse(self.ov.learn_btn.winfo_manager())
            self.ov.collapse()
        self.ov.set_status(status(in_map=True, last_run=dict(DONE, status="active")))
        self.assertIsNone(self.ov.value)
        self.assertIn("맵 안", self.ov.now_title["text"])
        self.assertFalse(self.ov.now_small.winfo_manager())
        self.ov.set_value(self.KEY, self.VALUE)         # 늦게 온 것
        self.assertIsNone(self.ov.value)

    def test_answered_before_the_value(self):
        self.capture()
        self.button("저장").invoke()
        self.ov.set_status(status(last_run=DONE))
        self.assertIsNone(self.ov.popup_model)
        self.ov.set_value(self.KEY, self.VALUE)
        self.assertEqual((self.ov.popup_model.kind, self.ov.popup_model.head), ("saved", self.HEAD))
        self.assertIsNotNone(self.ov.popup_job)
        self.ov.hide_popup()
        self.ov.set_value(self.KEY, self.VALUE)         # 묶음 누적만 새로 온 것: 다시 띄우지 않는다
        self.assertIsNone(self.ov.popup_model)

    def test_not_asking_keeps_the_popup_until_the_value(self):
        self.capture(ask=False)
        self.assertEqual((self.ov.popup_model.title, self.ov.popup_job), ("저장됨", None))
        self.ov.set_value(self.KEY, self.VALUE)
        self.assertIn(self.HEAD, self.texts())
        self.assertIsNotNone(self.ov.popup_job)
        self.capture(ask=False, taken_at="t2")
        self.ov.set_status(status(in_map=True))
        self.assertIsNone(self.ov.popup_model)          # 계산하다 맵에 들어감

    def test_other_popup_is_not_covered(self):
        self.capture(ask=False)
        self.ov.show_popup(view.message_popup("다른 알림", 6))
        self.ov.set_value(self.KEY, self.VALUE)
        self.assertIn("다른 알림", self.texts())
        self.ov.hide_popup()
        self.assertIn(self.HEAD, self.texts())

    def test_retake_and_discard_clear_the_old_value(self):
        self.capture()
        self.ov.set_value(self.KEY, self.VALUE)
        self.capture(taken_at="t2", replaced=True)
        self.assertIn("계산 중…", self.texts())
        self.ov.set_value(self.KEY, self.VALUE)         # 앞 그림의 늦은 결과
        self.assertIn("계산 중…", self.texts())
        self.assertNotIn("0.82", self.ov.now_title["text"])
        self.button("버리기").invoke()
        self.ov.event({"type": "discarded", "id": 5, "taken_at": "t1", "occupied": 7, "valuing": True})
        self.assertIsNone(self.ov.popup_model)
        self.ov.set_value(self.KEY, self.VALUE)         # 되돌아온 앞 캡처의 값은 펼친 창에만
        self.assertIsNone(self.ov.popup_model)
        self.assertIn("0.82", self.ov.now_title["text"])
        self.ov.event({"type": "discarded", "id": 5, "taken_at": None, "occupied": None, "valuing": False})
        self.assertIsNone(self.ov.value)

    def test_learn_glyphs_from_the_question_does_not_answer_it(self):
        self.capture()
        self.ov.set_value(self.KEY, {"state": "marks"})
        self.button("숫자 알려 주기").invoke()
        self.assertEqual(self.calls, [("glyphs",)])
        self.ov.event({"type": "menu", "name": "glyphs", "state": "started", "text": None})
        self.ov.hide_popup()
        self.assertEqual(self.ov.popup_model.kind, "capture")
        self.ov.expand()
        self.root.update()
        self.assertTrue(self.ov.learn_btn.winfo_manager())
        self.ov.learn_btn.invoke()
        self.assertEqual(self.calls, [("glyphs",)] * 2)

    def test_turned_off(self):
        self.capture(valuing=False)
        self.assertNotIn("계산 중…", self.texts())
        self.assertIsNone(self.ov.value)
        self.capture(taken_at="t2")
        self.ov.set_reminders({"capture_value": False})
        self.assertIsNone(self.ov.value)

    def test_watch_wiring(self):
        """진짜 watch_with_overlay로: 캡처 → 띄우기 → 값, 맵에 들어가면 끝내기, 통계 끝의 미룬 캡처 한 줄(watch_value_child.py)."""
        here = os.path.dirname(os.path.abspath(__file__))
        with tempfile.TemporaryDirectory() as tmp:
            got = subprocess.run([sys.executable, os.path.join(here, "watch_value_child.py")], capture_output=True, timeout=90,
                                 env=dict(os.environ, POE2_TRACKER_DATA=tmp, PYTHONIOENCODING="utf-8",
                                          PYTHONPATH=os.pathsep.join((os.path.dirname(here), here))))
        self.assertEqual(got.returncode, 0, got.stderr.decode("utf-8", "replace"))
        out = json.loads(got.stdout.decode("utf-8").splitlines()[-1])
        self.assertNotIn("error", out, out)
        self.assertIn("계산 중…", out["pending"])
        self.assertEqual((out["head"], out["title"]), (self.HEAD, "캡처됨 · 이번 판 0.82 div"))
        self.assertEqual(out["in map"], [None, None])
        line = "캡처 7장은 숫자를 한 번 알려 주면 계산됩니다."
        self.assertIn(line, " ".join(out["stats home=True"]))
        self.assertNotIn(line, " ".join(out["stats home=False"]))
        self.assertEqual(out["glyphs"], ["glyphs", ["open-glyphs"]])
        self.assertIn("통계를 만드는 중입니다. 끝나면 계산합니다.", out["during stats"][0])
        self.assertEqual(out["during stats"][1], 3)
        for name in ("stats", "glyphs"):
            self.assertIn("아이템 데이터를 받는 중입니다. 다 받은 뒤에 누르세요.", " ".join(out[f"{name} during update"]))
        self.assertEqual(out["refused"], [0, 5, False])
        self.assertTrue(out["killed at the end"])

    def test_width_stays(self):
        self.capture()
        self.ov.expand()
        self.root.update()
        width = self.root.winfo_reqwidth()
        long = dict(self.VALUE, run=dict(self.VALUE["run"], unknown=12, unpriced=3, divine=1234.5),
                    batch=dict(self.VALUE["batch"], unknown=88, unpriced=11, unanalyzed=4, divine=12345.6))
        self.ov.set_value(self.KEY, long)
        self.root.update()
        self.assertEqual(self.root.winfo_reqwidth(), width)


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class OverlayWindow(Base):

    def test_does_not_take_focus_and_hides_when_game_is_not_in_front(self):
        for hwnd in (self.ov.hwnd, self.ov.popup_hwnd):
            style = overlay.exstyle(hwnd)
            self.assertTrue(style & overlay.WS_EX_NOACTIVATE and style & overlay.WS_EX_TOOLWINDOW)
            self.assertTrue(style & overlay.WS_EX_TRANSPARENT)       # 숨은 동안 클릭이 아래로 지나간다
        self.assertEqual(self.alpha(self.root), 0.0)
        self.assertEqual(self.ov.rects, [])
        self.ov.set_front(True)
        self.root.update()
        self.assertEqual(self.alpha(self.root), 0.9)
        self.assertFalse(overlay.exstyle(self.ov.hwnd) & overlay.WS_EX_TRANSPARENT)
        self.assertTrue(overlay.exstyle(self.ov.hwnd) & overlay.WS_EX_NOACTIVATE)
        self.assertEqual(len(self.ov.rects), 1)
        self.ov.set_front(False)
        self.assertEqual(self.alpha(self.root), 0.0)

    def buttons(self):
        """보이는 단추의 글(위에서 아래, 왼쪽에서 오른쪽)."""
        self.root.update()
        found = []

        def walk(w):
            for child in w.winfo_children():
                if not child.winfo_ismapped():
                    continue
                if isinstance(child, tk.Button):
                    found.append((child.winfo_rooty(), child.winfo_rootx(), child["text"]))
                walk(child)
        walk(self.ov.panel)
        return [text for _, _, text in sorted(found)]

    def test_panel_buttons(self):
        """지금 쓸 단추만 보인다(사용자 결정 2026-12-22): 은신처, 맵 안, 기록 꺼짐."""
        self.ov.expand()
        self.ov.set_status(status())
        rest = ["통계", "더 보기 ▾"]
        self.assertEqual(self.buttons(), ["접기", "보상 캡처  F3", "서판·경로석 등록  F4", "기록 끝  Ctrl+F3"] + rest)
        self.assertEqual(self.ov.capture_btn["bg"], view.COLORS["primary"])       # 캡처할 판이 있음
        self.ov.set_status(status(last_run=DONE))
        self.assertEqual(self.ov.capture_btn["bg"], view.COLORS["btn"])
        self.ov.set_status(status(in_map=True, last_run=dict(DONE, status="active")))
        self.assertEqual(self.buttons(), ["접기"] + rest)
        self.assertEqual((self.ov.title["text"], self.ov.now_title["text"]), ("기록 중", "맵 안 · MapA"))
        self.ov.set_status(status(recording=False, batch_id=None))
        self.assertEqual(self.buttons(), ["접기", "기록 시작  Ctrl+F3"] + rest)
        self.assertFalse(self.ov.now.winfo_ismapped())
        self.assertEqual(self.ov.toggle_btn["bg"], view.COLORS["primary"])
        self.assertFalse(self.ov.warn_label.winfo_ismapped())       # 경고는 있을 때만

    def test_more_box_holds_the_rest_and_closes_with_the_panel(self):
        self.ov.expand()
        self.ov.set_status(status(recording=False, batch_id=None))
        size = self.ov.window_rect[2:]
        self.ov.more_btn.invoke()
        self.assertEqual(self.buttons()[4:], ["설정", "단축키 ▾", "창 고정", "프로그램 끝내기"])
        self.assertEqual(self.ov.window_rect[2], size[0])           # 폭은 그대로, 높이만
        self.assertGreater(self.ov.window_rect[3], size[1])
        self.ov.collapse()
        self.ov.expand()
        self.assertEqual(self.ov.window_rect[2:], size)

    def with_regexes(self, items):
        """[정규식]이 있는 오버레이로 다시 만든다. 클립보드 쓰기는 가짜다."""
        self.items, self.copied, self.reads = items, [], 0

        def read():
            self.reads += 1
            if isinstance(self.items, Exception):
                raise self.items
            return list(self.items)

        def copy(text):
            if text == "막힘":
                raise OSError("쓰는 중")
            self.copied.append(text)
        self.root.destroy()
        self.root = tk.Tk()
        commands = dict(self.ov.commands, regexes=read, copy_regex=copy)
        self.ov = overlay.Overlay(self.root, dict(self.ov.s), KEYS, commands, self.saved.append, change_key=lambda a, s: None,
                                  trial_register=lambda spec, done: None, defaults=dict(KEYS), reserved={}, reminder_runs=10,
                                  keep_inside=False, front=False, monitor=lambda x, y: self.fake_monitor)
        self.ov.reminder.area = lambda: (self.fake_monitor, None)
        self.ov.expand()
        self.ov.set_status(status())
        self.ov.toggle_more()
        self.root.update()
        return self.ov.regex_box

    def test_regexes_copy_one_per_click(self):
        rows = [{"id": n, "kind": "tablet", "name": f"이름 {n}", "text": f"가{n}"} for n in range(20)]
        rows += [{"id": 90, "kind": "waystone", "name": "긴 이름 " * 8, "text": "나"}, {"id": 91, "kind": "waystone", "name": "막힌 것", "text": "막힘"}]
        box = self.with_regexes(rows)
        self.assertEqual((self.reads, box.frame.winfo_ismapped()), (0, 0))      # 펼치기 전에는 읽지 않는다
        width = self.ov.window_rect[2]
        self.ov.regex_btn.invoke()
        self.root.update()
        self.assertEqual((self.reads, len(box.buttons), self.copied), (1, 8, []))
        box.buttons[3].invoke()
        self.assertEqual((self.copied, box.said["text"]), (["가3"], "복사했습니다 · 검색창에 Ctrl+V"))
        self.ov.set_status(status(runs=2))              # 상태가 바뀌어도 다시 읽거나 그리지 않는다
        self.assertEqual((self.reads, box.said["text"]), (1, "복사했습니다 · 검색창에 Ctrl+V"))
        box.next.invoke()
        box.next.invoke()
        self.assertEqual([b["text"] for b in box.buttons], ["이름 16", "이름 17", "이름 18", "이름 19"])
        self.assertEqual(str(box.next["state"]), "disabled")
        box.pick("waystone")
        self.root.update()
        self.assertTrue(box.buttons[0]["text"].endswith("…"))
        self.assertEqual(self.ov.window_rect[2], width)
        box.buttons[1].invoke()
        self.assertIn("복사하지 못했습니다", box.said["text"])
        self.assertEqual(self.copied, ["가3"])
        self.ov.collapse()
        self.assertEqual(box.buttons, [])
        self.assertFalse(self.ov.show_regexes)
        self.assertEqual(self.reads, 1)

    def test_regexes_fit_a_small_screen(self):
        self.fake_monitor = self.fake_monitor[:2] + (1280, 720)
        box = self.with_regexes([{"id": n, "kind": "tablet", "name": f"이름 {n}", "text": "가"} for n in range(25)])
        for s in (status(), status(recording=False), status(tablet_names=["가짜 서판"] * 4)):
            self.ov.set_status(s)
            self.ov.toggle_regexes()
            self.root.update()
            self.assertLessEqual(self.root.winfo_reqheight(), 720)
            self.assertGreaterEqual(len(box.buttons), 3)
            self.ov.toggle_regexes()

    def test_regexes_empty_or_broken(self):
        box = self.with_regexes([])
        self.ov.toggle_regexes()
        self.assertIn("통계 창의 [정규식]에서 추가", box.said["text"])
        self.ov.toggle_regexes()
        self.items = ValueError("읽지 못함")
        self.ov.toggle_regexes()
        self.assertEqual((box.said["text"], self.reads), ("읽지 못함", 2))
        self.ov.toggle_keys_box()       # 하나를 펼치면 다른 것은 접는다
        self.assertEqual((self.ov.show_regexes, box.frame.winfo_ismapped()), (False, 0))

    def test_width_does_not_change_with_long_texts(self):
        self.ov.expand()
        widths = set()
        for s in (status(), status(in_map=True, last_run=dict(DONE, status="active", area="MapVeryLongName" * 5)),
                  status(recording=False), status(runs=10, last_run=DONE)):
            self.ov.set_status(s)
            widths.add(self.ov.window_rect[2])
        self.ov.notice("긴 경고 문장 " * 20, "warn")
        widths.add(self.ov.window_rect[2])
        self.assertEqual(len(widths), 1, widths)

    def test_expand_pin_and_auto_collapse(self):
        self.ov.set_front(True)
        self.ov.set_status(status(last_run=None))
        self.ov.icon.event_generate("<ButtonPress-1>", x=5, y=5)
        self.ov.icon.event_generate("<ButtonRelease-1>", x=5, y=5)
        self.assertTrue(self.ov.expanded)
        self.assertEqual(self.alpha(self.root), 0.75)
        self.assertIsNotNone(self.ov.collapse_job)               # 한 번짜리 타이머
        self.ov.pin_btn.invoke()
        self.assertEqual(self.saved[-1], {"overlay": {"pinned": True}})
        self.assertIsNone(self.ov.collapse_job)                  # 고정하면 접지 않는다
        self.ov.pin_btn.invoke()
        self.assertIsNotNone(self.ov.collapse_job)
        self.ov.collapse_btn.invoke()
        self.assertFalse(self.ov.expanded)
        self.assertIsNone(self.ov.collapse_job)

    def test_buttons_follow_the_recording_state(self):
        self.ov.expand()
        self.ov.set_status(status(recording=False, batch_id=None))
        self.assertEqual(self.ov.toggle_btn["text"], "기록 시작  Ctrl+F3")
        self.ov.toggle_btn.invoke()
        self.ov.set_status(status())
        self.assertEqual(self.ov.toggle_btn["text"], "기록 끝  Ctrl+F3")
        self.ov.capture_btn.invoke()
        self.ov.register_btn.invoke()
        self.assertEqual(self.calls, [("toggle",), ("capture",), ("register",)])
        self.assertEqual(self.ov.icon.itemcget(self.ov.icon_dot, "fill"), view.COLORS["good"])     # 기록 중
        self.assertEqual(self.ov.icon.itemcget(self.ov.icon_dot, "outline"), view.COLORS["warn"])  # 캡처 안 한 판

    def test_sub_line_is_hidden_while_off(self):
        """꺼져 있으면 머리줄 아래의 작은 글이 비므로 빈 줄을 남기지 않는다. 다시 켜면 보인다."""
        self.ov.expand()
        for on in (True, False, True):
            self.ov.set_status(status() if on else status(recording=False, batch_id=None))
            self.root.update()
            self.assertEqual(bool(self.ov.sub.winfo_ismapped()), on)

    def test_long_batch_name_stays_on_one_line(self):
        self.ov.expand()
        heights, widths = [], []
        for name in (None, "가" * 40, "W" * 40):
            self.ov.set_status(status(batch_name=name))
            self.root.update()
            heights.append(self.ov.sub.winfo_height())
            widths.append(self.root.winfo_width())
        self.assertIn("…", self.ov.sub["text"])
        self.assertEqual((len(set(heights)), len(set(widths))), (1, 1))

    def test_master_row(self):
        """대가 줄(사용자 결정 2026-12-22): 이름들이 늘 한 줄에 있고 지금 것만 강조. 다른 이름을 누르면 바로 그 id로 부른다."""
        masters = [{"id": "doryani", "name": "도리아니"}, {"id": "jado", "name": "자도"}, {"id": "hilda", "name": "힐다"}]
        row = self.ov.master_row
        self.ov.set_status(status(masters=masters, master=None))
        self.root.update()
        self.assertFalse(row.frame.winfo_ismapped())            # 접힌 아이콘에는 없다
        self.ov.expand()
        self.root.update()
        self.assertEqual([b["text"] for b in row.buttons.values()], ["도리아니", "자도", "힐다"])
        self.assertEqual(len({b.winfo_rooty() for b in row.buttons.values()}), 1)       # 한 줄
        self.assertTrue(row.note.winfo_ismapped())              # "대가를 골라 주세요"
        row.buttons["jado"].invoke()
        self.assertEqual(self.calls, [("master", "jado")])
        made = dict(row.buttons)
        self.ov.set_status(status(masters=masters, master="jado"))
        self.root.update()
        self.assertEqual(row.buttons, made)                     # 다시 만들지 않는다
        self.assertFalse(row.note.winfo_ismapped())
        lit = [mid for mid, b in row.buttons.items() if b["bg"] == view.COLORS["bronze"]]
        self.assertEqual(lit, ["jado"])
        row.buttons["jado"].invoke()                            # 강조된 것을 다시 눌러도 아무 일 없음
        self.assertEqual(self.calls, [("master", "jado")])
        row.buttons["hilda"].invoke()
        self.assertEqual(self.calls[-1], ("master", "hilda"))
        self.ov.set_status(status(masters=[], master=None))     # 설정에서 목록을 비움
        self.assertEqual(row.buttons, {})

    def test_master_question(self):
        """묶음을 열 때 대가가 없으면 골라 달라고 한다. 다른 옆 창에 덮이면 그 뒤에 다시 보이고, 고르거나 맵에 들어가면 닫힌다."""
        masters = [{"id": "doryani", "name": "도리아니"}, {"id": "jado", "name": "자도"}]
        ask = {"type": "pick_master", "masters": masters}
        self.ov.set_status(status(masters=masters, master=None))
        self.ov.event(ask)
        self.assertEqual(self.ov.popup_model.title, "대가를 골라 주세요")
        self.assertIsNone(self.ov.popup_job)
        self.ov.event({"type": "fail", "text": "다른 알림"})
        self.ov.hide_popup()
        self.assertEqual(self.ov.popup_model.kind, "master")
        [w for w in self.ov.popup_body.winfo_children() if isinstance(w, tk.Frame)][0].winfo_children()[1].invoke()
        self.assertEqual((self.calls, self.ov.popup_model), ([("master", "jado")], None))
        for closing in (dict(master="jado"), dict(master=None, in_map=True), dict(master=None, recording=False)):
            self.ov.event(ask)
            self.assertIsNotNone(self.ov.popup_model)
            self.ov.set_status(status(masters=masters, **closing))
            self.assertIsNone(self.ov.popup_model)

    def test_closing_by_a_button_does_not_close_the_next_popup_early(self):
        self.ov.s["popup_seconds"] = 0.2
        self.ov.event({"type": "registered", "kind": "tablet", "count": 1, "slots": 4, "undo": {},
                       "item": {"base": "환영 서판", "mods": []}})
        self.ov.popup_body.winfo_children()[-1].winfo_children()[0].invoke()       # [취소]
        self.ov.event({"type": "ask", "kind": "start", "in_map": False, "seconds": 10, "key": "F4", "batch": None})
        self.root.after(400, self.root.quit)
        self.root.mainloop()
        self.assertEqual(self.ov.popup_model.kind, "ask")

    def test_unasked_notices_do_not_cover_a_question(self):
        self.ov.event({"type": "ask", "kind": "start", "in_map": False, "seconds": 10, "key": "F4", "batch": None})
        self.ov.notice("다른 알림", "remind")
        self.assertEqual((self.ov.popup_model.kind, self.ov.last_notice), ("ask", "다른 알림"))
        self.ov.event({"type": "answered"})
        self.assertIsNone(self.ov.popup_model)

    def test_registration_popup_and_cancel(self):
        self.ov.set_front(True)
        self.ov.event({"type": "registered", "kind": "tablet", "count": 1, "slots": 4,
                       "item": {"base": "환영 서판", "rarity_text": "희귀", "uses": 9, "mods": []},
                       "undo": {"kind": "tablet", "id": 7}})
        self.root.update()
        self.assertEqual(self.alpha(self.ov.popup), 0.95)
        self.assertIsNotNone(self.ov.popup_job)
        self.assertEqual(len(self.ov.rects), 2)
        buttons = [w for w in self.ov.popup_body.winfo_children()[-1].winfo_children()]
        buttons[0].invoke()
        self.assertEqual(self.calls, [("cancel", {"kind": "tablet", "id": 7})])
        self.assertIsNone(self.ov.popup_model)
        self.assertEqual(self.alpha(self.ov.popup), 0.0)

    def test_same_tablet_question(self):
        self.ov.event({"type": "ask", "kind": "same", "item": {"base": "환영 서판"}, "seconds": 10, "key": "F4"})
        row = self.ov.popup_body.winfo_children()[-1].winfo_children()
        self.assertEqual([b["text"] for b in row], ["예", "아니오"])
        row[0].invoke()
        self.ov.event({"type": "ask", "kind": "same", "item": {"base": "환영 서판"}, "seconds": 10, "key": "F4"})
        self.ov.popup_body.winfo_children()[-1].winfo_children()[1].invoke()
        self.assertEqual(self.calls, [("yes",), ("no",)])

    def test_help_once(self):
        model = view.help_popup(KEYS)
        self.ov.show_popup(model)
        self.ov.popup_body.winfo_children()[-1].winfo_children()[1].invoke()     # 다시 보지 않기
        self.assertEqual(self.saved, [{"overlay": {"help_seen": True}}])

    def words(self, widget=None):
        """옆 창에 보이는 글."""
        found = []
        for child in (widget or self.ov.popup_body).winfo_children():
            if child.winfo_class() in ("Label", "Button"):
                found.append(child["text"])
            found += self.words(child) if child.winfo_children() else []
        return found

    def test_help_details_are_folded(self):
        self.ov.show_popup(view.help_popup(KEYS))
        self.assertIn("F4", self.words())
        self.assertNotIn("통계", self.words())
        height = self.ov.popup_rect[3]
        self.ov.popup_body.winfo_children()[-1].winfo_children()[-1].invoke()      # 자세히
        self.assertIn("통계", self.words())
        self.assertGreater(self.ov.popup_rect[3], height)
        self.ov.stop_guide()                        # 펼친 채로 남고 그 줄만 바뀐다
        self.assertIn(view.GUIDE_OFF_DONE, self.words())
        self.assertNotIn(view.GUIDE_OFF, self.words())
        self.assertIn("통계", self.words())
        self.assertEqual(self.saved, [{"overlay": {"next_step": False}}])
        self.ov.popup_body.winfo_children()[-1].winfo_children()[-1].invoke()
        self.assertEqual(self.ov.popup_rect[3], height)

    def test_stop_guide_from_the_panel(self):
        """사용자 결정 2026-12-23. 안내가 떠 있을 때만 보이고, 누르면 안내만 꺼지고 한 번 알린다."""
        self.ov.set_front(True)
        self.ov.expand()
        shown = self.ov.guide_btn.winfo_manager
        for state in (dict(), dict(last_run=DONE, at_home=False), dict(last_run=DONE, in_map=True),
                      dict(last_run=DONE, recording=False)):        # 캡처할 판, 은신처 밖, 맵 안, 기록 꺼짐
            self.ov.set_status(status(**state))
            self.assertEqual(shown(), "", state)
        self.ov.set_status(status(last_run=DONE))
        self.assertEqual(shown(), "grid")
        self.ov.guide_btn.invoke()
        self.assertEqual((shown(), self.ov.reminder.guide.shown), ("", False))
        self.assertEqual(self.saved, [{"overlay": {"next_step": False}}])
        self.assertEqual(self.ov.popup_model.lines, [view.GUIDE_OFF_DONE])
        self.ov.set_status(status())
        self.assertTrue(self.ov.reminder.banner.shown)      # 캡처 띠는 그대로
        self.ov.set_reminders({"next_step": True})          # 설정 창에서 다시 켬
        self.ov.set_status(status(last_run=DONE))
        self.assertEqual((shown(), self.ov.reminder.guide.shown), ("grid", True))

    def test_warning_stays_visible(self):
        self.ov.expand()
        self.ov.notice("Ctrl+F3을(를) 다른 프로그램이 쓰고 있어 등록하지 못했습니다.", "warn")
        self.ov.notice("Ctrl+F3을(를) 다른 프로그램이 쓰고 있어 등록하지 못했습니다.", "warn")
        self.assertEqual(len(self.ov.warnings), 1)
        self.assertIn("다른 프로그램", self.ov.warn_label["text"])
        self.ov.notice("[등록] 서판")
        self.assertIn("다른 프로그램", self.ov.warn_label["text"])
        self.assertEqual(self.ov.notice_label["text"], "[등록] 서판")
        long = "기록 시작 · 묶음 3 (서판 2장) · 맵 안에서 켰습니다: 지금 판은 기록하지 않고 다음 판부터 기록합니다"
        self.ov.toggle_more()
        self.ov.notice(long)
        self.root.update()
        self.assertEqual(self.ov.notice_label["text"], long)        # 자르지 않고 줄을 바꾼다
        self.assertLessEqual(self.ov.notice_label.winfo_reqwidth(), self.ov.width + 6)

    def test_guide_and_end_popups(self):
        self.ov.event({"type": "guide", "text": "맵 안입니다."})
        self.assertEqual((self.ov.popup_model.title, self.ov.popup_model.tone), ("안내", "gold"))
        self.ov.event({"type": "fail", "text": "복사 실패"})
        self.assertEqual((self.ov.popup_model.title, self.ov.popup_model.tone), ("실패", "crit"))
        self.ov.event({"type": "ended", "batch": 3, "runs": 5, "skipped": 0, "more": False})
        self.assertEqual((self.ov.popup_model.title, self.ov.popup_model.lines), ("기록 끝", ["묶음 3 끝 · 판 5개"]))

    def test_direction_is_kept_while_open(self):
        mx, my = self.fake_monitor[:2]
        self.ov.anchor = (mx + 1700, my + 400)
        self.cells = (mx + 1271, my + 590, 526, 263)
        self.ov.set_status(status())
        self.ov.expand()
        self.assertEqual(self.ov.direction, (False, True))      # 아래로 펼치면 보상 칸과 겹친다
        self.assertFalse(view.overlaps(self.ov.window_rect, self.cells))
        self.cells = None
        self.ov.toggle_more()
        self.assertEqual(self.ov.direction, (False, True))      # 펼쳐 있는 동안 창이 뛰지 않는다
        self.ov.collapse()
        self.ov.expand()
        self.assertEqual(self.ov.direction, (False, False))

    def test_icon_is_a_circle_without_words(self):
        """접힌 아이콘: 글자 없이 꺼짐 빨강, 기록 중 초록. 할 일은 주황 테두리, 등록 못 한 키는 가운데 '!'."""
        icon, dot, mark = self.ov.icon, self.ov.icon_dot, self.ov.icon_mark

        def texts():
            return [icon.itemcget(i, "text") for i in icon.find_all() if icon.type(i) == "text"]
        self.ov.set_status(status(recording=False, batch_id=None))
        self.assertEqual(icon.itemcget(dot, "fill"), view.COLORS["crit"])
        self.assertEqual(icon.itemcget(dot, "outline"), view.ICON_RING)
        self.assertEqual(texts(), [""])
        done = dict(status()["last_run"], captures=1, occupied=5)
        self.ov.set_status(status(runs=1, last_run=done))
        self.assertEqual(icon.itemcget(dot, "fill"), view.COLORS["good"])
        self.assertEqual(icon.itemcget(dot, "outline"), view.ICON_RING)
        self.ov.set_key_states({"capture": ("F3", False), "toggle": ("Ctrl+F3", True), "register": ("F4", True)})
        self.assertEqual(icon.itemcget(dot, "outline"), view.COLORS["warn"])
        self.assertEqual(icon.itemcget(mark, "text"), "!")
        self.ov.set_key_states({"capture": ("F3", True), "toggle": ("Ctrl+F3", True), "register": ("F4", True)})
        self.assertEqual(texts(), [""])
        self.assertEqual(set(icon.find_all()), {dot, mark})     # 동그라미와 가운데 글자뿐(스톱워치 점은 2026-12-15에 지움)
        # 동그라미를 눌렀다 떼면 펼치고, 끌면 펼치지 않는다(캡처할 판이 있을 때의 클릭은 CaptureReminderWindow)
        self.ov.set_status(status(last_run=None))
        self.ov.icon.event_generate("<ButtonPress-1>", x=20, y=20, rootx=500, rooty=500)
        self.ov.icon.event_generate("<ButtonRelease-1>", x=20, y=20, rootx=500, rooty=500)
        self.assertTrue(self.ov.expanded)

    def test_drag_saves_once(self):
        start = self.ov.anchor
        ev = lambda x, y: SimpleNamespace(x_root=x, y_root=y)
        self.ov._drag_start(ev(100, 100))
        for step in range(1, 11):
            self.ov._drag_move(ev(100 - step * 3, 100 + step * 2))
        self.ov._drag_end(ev(70, 120), click=lambda: self.calls.append(("click",)))
        self.assertEqual(self.ov.anchor, (start[0] - 30, start[1] + 20))
        self.assertEqual(self.saved, [{"overlay": {"x": start[0] - 30, "y": start[1] + 20, "x_right": None}}])
        self.assertEqual(self.calls, [])                        # 끈 것은 클릭이 아니다

    def test_capture_hides_overlapping_overlay(self):
        self.ov.set_front(True)
        self.root.update()
        x, y, w, h = self.ov.rects[0]
        bridge = overlay.Bridge(self.root)
        seen = {}

        def press_capture():                     # 단축키 스레드처럼 다른 스레드에서
            guard = overlay.capture_guard(self.ov, bridge, lambda grid: (x + 5, y + 5, 50, 50))
            with guard(None):
                seen["inside"] = (list(self.ov.rects), self.alpha(self.root))
            far = overlay.capture_guard(self.ov, bridge, lambda grid: (x + w + 500, y, 50, 50))
            with far(None):
                seen["far"] = len(self.ov.rects)
            bridge.post(self.root.quit)

        worker = threading.Thread(target=press_capture)
        worker.start()
        self.root.after(5000, self.root.quit)
        self.root.mainloop()
        self.finish(worker)
        self.assertEqual(seen["inside"], ([], 0.0))
        self.assertEqual(seen["far"], 1)
        self.root.update()
        self.assertEqual(self.alpha(self.root), 0.9)

    def test_bridge_runs_on_the_main_thread(self):
        bridge = overlay.Bridge(self.root)
        where = []
        bridge.post(lambda: where.append(threading.current_thread() is threading.main_thread()))   # 시작 전: 모아 둠

        def other():
            bridge.post(lambda: where.append(threading.current_thread() is threading.main_thread()))
            bridge.post(self.root.quit)

        workers = []

        def start():
            workers.append(threading.Thread(target=other))
            workers[0].start()

        self.root.after(50, start)
        self.root.after(5000, self.root.quit)
        self.root.mainloop()
        self.finish(workers[0])
        self.assertEqual(where, [True, True])
        bridge.close()
        bridge.post(lambda: where.append("late"))
        self.root.update()
        self.assertEqual(where, [True, True])


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class Placement(Base):
    """아이콘 자리에서 화면 안쪽으로 펼친다. 접힌 아이콘은 둘레가 투명하다."""

    def place_icon(self, x, y):
        mx, my = self.fake_monitor[:2]
        self.ov.anchor = (mx + x, my + y)
        self.ov._place()
        self.root.update()

    def rect(self, win):
        mx, my = self.fake_monitor[:2]
        return win.winfo_rootx() - mx, win.winfo_rooty() - my, win.winfo_width(), win.winfo_height()

    def test_bottom_left_above_the_flasks(self):
        self.place_icon(437, 900)
        self.assertEqual(self.rect(self.root)[:2], (437, 900))           # 접힌 아이콘은 그 자리
        self.ov.expand()
        self.root.update()
        x, y, w, h = self.rect(self.root)
        self.assertEqual((x, y + h), (437, 944))                         # 오른쪽 위로 펼침, 아래 끝은 아이콘 아래 끝
        self.ov.show_popup(view.message_popup("알림", 0))
        self.root.update()
        px, py, pw, ph = self.rect(self.ov.popup)
        self.assertEqual((px, py + ph), (x + w + 6, 944))                # 옆 창도 오른쪽(안쪽)에
        self.ov.collapse()
        self.root.update()
        self.assertEqual(self.rect(self.root)[:2], (437, 900))

    def test_top_right(self):
        self.place_icon(1852, 160)
        self.ov.expand()
        self.root.update()
        x, y, w, h = self.rect(self.root)
        self.assertEqual((x + w, y), (1896, 160))
        self.ov.show_popup(view.message_popup("알림", 0))
        self.root.update()
        px, py, pw, ph = self.rect(self.ov.popup)
        self.assertEqual((px + pw, py), (x - 6, 160))

    def drag(self, points):
        """모니터 기준 좌표로 끈다(가짜 모니터라 실제 커서는 움직이지 않는다)."""
        mx, my = self.fake_monitor[:2]
        ev = lambda p: SimpleNamespace(x_root=mx + p[0], y_root=my + p[1])
        self.ov._drag_start(ev(points[0]))
        seen = []
        for p in points[1:]:
            self.ov._drag_move(ev(p))
            self.root.update()
            seen.append(self.rect(self.root)[:2])
        self.ov._drag_end(ev(points[-1]), click=None)
        self.root.update()
        return seen

    def inside(self, xy, size=(44, 44)):
        x, y = xy[0] - self.fake_monitor[0], xy[1] - self.fake_monitor[1]
        return 0 <= x <= 1920 - size[0] and 0 <= y <= 1080 - size[1]

    def test_dragging_into_the_bottom_edge_keeps_the_icon_on_screen(self):
        # 리뷰 #17 재현: 왼쪽 아래 구석의 아이콘, 펼친 창의 제목을 잡아 아래로 120px
        self.place_icon(0, 1036)
        self.ov.expand()
        self.root.update()
        x, y, w, h = self.rect(self.root)
        self.assertEqual((x, y + h), (0, 1080))
        self.saved.clear()
        self.drag([(40, y + 16), (40, y + 76), (40, y + 136)])
        self.assertEqual(self.rect(self.root)[:2], (x, y))            # 창은 끝에서 멈춤
        mx, my = self.fake_monitor[:2]
        self.assertEqual(self.ov.anchor, (mx + 0, my + 1036))          # 아이콘 자리도 그 창에 맞는 자리
        self.assertEqual(self.saved, [{"overlay": {"x": mx, "y": my + 1036, "x_right": None}}])
        self.ov.collapse()
        self.root.update()
        self.assertEqual(self.rect(self.root)[:2], (0, 1036))          # 접으면 아이콘이 화면 안에 보인다

    def test_dragging_past_every_edge_keeps_the_icon_inside(self):
        for icon, path in (((1852, 160), [(1700, 170), (2400, 170), (2400, -300)]),
                           ((258, 905), [(300, 800), (-500, 1500)]),
                           ((900, 500), [(920, 510), (3000, 3000)])):
            self.place_icon(*icon)
            self.ov.expand()
            self.root.update()
            self.drag(path)
            self.assertTrue(self.inside(self.ov.anchor), (icon, path, self.ov.anchor))
            x, y, w, h = self.rect(self.root)
            self.assertTrue(0 <= x and x + w <= 1920 and 0 <= y and y + h <= 1080, (icon, path))
            self.ov.collapse()
            self.root.update()
            self.drag([(icon[0], icon[1]), (-3000, -3000)])             # 접힌 아이콘도 끝에서 멈춘다
            self.assertEqual(self.rect(self.root)[:2], (0, 0))

    def test_direction_does_not_change_while_dragging(self):
        # 오른쪽 위에서 왼쪽 아래로: 끄는 동안 창은 커서와 같이 움직이고(뛰지 않음), 놓은 뒤에 한 번 방향을 다시 정한다
        self.place_icon(1852, 160)
        self.ov.expand()
        self.root.update()
        x0, y0, w, h = self.rect(self.root)
        start = (x0 + 30, y0 + 10)
        path = [start] + [(start[0] - 150 * k, start[1] + 70 * k) for k in range(1, 9)]
        seen = self.drag(path)
        for (px, py), (wx, wy) in zip(path[1:], seen):
            self.assertEqual((wx - px, wy - py), (x0 - start[0], y0 - start[1]))    # 커서 밑에 붙어 있다
        self.assertEqual(self.ov.direction, (True, True))              # 놓은 자리(왼쪽 아래)에서 다시 정함
        anchor = self.ov.anchor
        self.assertTrue(self.inside(anchor))
        x, y, w, h = self.rect(self.root)
        mx, my = self.fake_monitor[:2]
        self.assertEqual((x, y + h), (anchor[0] - mx, anchor[1] - my + 44))  # 아이콘 자리에서 오른쪽 위로
        self.ov.collapse()
        self.root.update()
        self.assertEqual(self.rect(self.root)[:2], (anchor[0] - mx, anchor[1] - my))

    def test_old_x_right_setting_is_moved(self):
        self.root.destroy()
        self.saved.clear()
        self.root = tk.Tk()
        mx, my = self.fake_monitor[:2]
        ov = overlay.Overlay(self.root, {"x_right": mx + 437, "y": my + 642, "help_seen": True}, KEYS,
                             {k: (lambda *a: None) for k in ("toggle", "capture", "register", "cancel", "yes", "no",
                                                             "suspend")},
                             self.saved.append, keep_inside=False, front=False, monitor=lambda x, y: self.fake_monitor)
        self.root.update()
        self.assertEqual(ov.anchor, (mx + 437 - 44, my + 642))
        self.assertEqual(self.saved, [{"overlay": {"x": mx + 393, "y": my + 642, "x_right": None}}])
        self.assertEqual(self.root.winfo_rootx() - mx + self.root.winfo_width(), 437)   # 오른쪽 끝은 그대로

    def test_collapsed_icon_has_no_frame(self):
        self.assertEqual(str(self.root.attributes("-transparentcolor")).lower(), overlay.KEY_COLOR)
        self.assertEqual(self.root["bg"], overlay.KEY_COLOR)
        self.assertEqual(self.ov.icon["bg"], overlay.KEY_COLOR)
        self.ov.expand()
        self.assertNotEqual(self.root["bg"], overlay.KEY_COLOR)           # 펼친 창은 테두리가 있다
        self.ov.collapse()
        self.assertEqual(self.ov.body["bg"], overlay.KEY_COLOR)
        style = overlay.exstyle(self.ov.hwnd)                            # 투명 색을 줘도 포커스 없는 창 그대로
        self.assertTrue(style & overlay.WS_EX_NOACTIVATE)

    def test_key_states_show_in_the_keys_section(self):
        self.ov.expand()
        self.ov.set_status(status())
        self.ov.set_key_states({"toggle": ("Ctrl+F3", True), "capture": ("F3", False), "register": ("F4", None)})
        self.ov.keys_btn.invoke()
        texts = [w["text"] for row in self.ov.keys_box.winfo_children() for w in row.winfo_children()]
        self.assertEqual([t for t in texts if t in ("등록됨", "실패", "쉬는 중")], ["등록됨", "실패", "쉬는 중"])
        self.assertIn("F3을(를) 다른 프로그램이", self.ov.warn_label["text"])
        self.ov.set_key_states({"toggle": ("Ctrl+F3", True), "capture": ("F3", True), "register": ("F4", True)})
        self.assertEqual(self.ov.warn_label["text"], "")


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class KeyChange(Base):
    """단축키 바꾸기 창. 화면에 내지 않고(show=False) 키 이벤트를 넣는다."""

    def window(self, action="capture"):
        return overlay.KeyCapture(self.ov, action, show=False)

    def press(self, win, keysym, state=0):
        return win.on_key(SimpleNamespace(keysym=keysym, state=state))

    def test_change_and_release_keys_while_open(self):
        win = self.window()
        self.assertEqual(self.calls, [("suspend", True)])
        self.press(win, "Control_L")
        self.press(win, "F7", state=0x4)
        self.assertIsNone(win.pending)                          # 시험 등록 결과를 기다리는 중
        self.assertIn("확인하는 중", win.result["text"])
        self.assertEqual(str(win.save_btn["state"]), "disabled")
        self.run_hotkey_thread()
        self.assertEqual(win.pending, "Ctrl+F7")
        self.assertEqual(str(win.save_btn["state"]), "normal")
        win.save_btn.invoke()
        self.assertEqual(self.changed, [("capture", "Ctrl+F7")])
        self.assertEqual(self.calls[-1], ("suspend", False))
        self.assertIsNone(win.win)

    def test_rejections(self):
        win = self.window()
        for keysym, state, expect in (("Escape", 0, "Esc"), ("F4", 0, "등록"), ("e", 0x20000, "가격 검색"),
                                      ("F3", 0, "지금 키와 같습니다"), ("Return", 0, "쓸 수 없습니다"),
                                      ("e", 0, "Ctrl이나 Alt")):
            self.press(win, keysym, state)
            self.assertIsNone(win.pending, keysym)
            self.assertIn(expect, win.result["text"])
            self.assertEqual(str(win.save_btn["state"]), "disabled")
        self.trial = False
        self.press(win, "F8")
        self.run_hotkey_thread()
        self.assertIn("다른 프로그램이 쓰고 있어", win.result["text"])
        win.close()
        self.assertEqual(self.changed, [])
        self.assertEqual(self.calls, [("suspend", True), ("suspend", False)])

    def test_default(self):
        self.ov.keys["capture"] = "F6"
        win = self.window()
        win.use_default()
        self.assertEqual(self.changed, [])
        self.run_hotkey_thread()
        self.assertEqual(self.changed, [("capture", "F3")])

    def test_trial_waits_until_our_keys_are_released(self):
        # 리뷰 #16(불확실): 캡처 키를 F3에서 F6으로 막 바꿔 단축키 스레드에는 아직 F3이 등록돼 있다.
        # 그 직후 창을 열고 F3을 누르면, 우리 키를 해제한 다음에 시험하므로 '다른 프로그램' 안내가 나오지 않는다
        self.ov.keys["capture"] = "F6"
        win = self.window("register")
        self.press(win, "F3")
        self.assertEqual(self.held, {"F3", "F4", "Ctrl+F3"})       # 아직 해제 전
        self.run_hotkey_thread()
        self.assertEqual(win.pending, "F3")
        self.assertNotIn("다른 프로그램", win.result["text"])

    def test_late_trial_result_is_ignored(self):
        win = self.window()
        self.press(win, "F7")
        self.press(win, "F8")                                    # 앞의 결과가 오기 전에 다른 키
        self.run_hotkey_thread()
        self.assertEqual(win.pending, "F8")
        self.press(win, "F9")
        win.close()
        self.run_hotkey_thread()                                 # 닫은 뒤 온 결과는 버린다
        self.assertEqual(self.changed, [])

    def test_labels_follow_new_keys(self):
        self.ov.expand()
        self.ov.set_keys({"toggle": "Ctrl+F7", "capture": "F6", "register": "Alt+F2"})
        self.ov.set_status(status(keys={"toggle": "Ctrl+F7", "capture": "F6", "register": "Alt+F2"}))
        self.assertEqual(self.ov.capture_btn["text"], "보상 캡처  F6")
        self.assertEqual(self.ov.toggle_btn["text"], "기록 끝  Ctrl+F7")
        self.ov.keys_btn.invoke()
        texts = [w["text"] for row in self.ov.keys_box.winfo_children() for w in row.winfo_children()]
        self.assertIn("서판·경로석 등록  Alt+F2", texts)



@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class MenuButtons(Base):
    """[통계]·[설정]: 누르면 부르는 쪽의 명령을 한 번 부르고, 도는 동안은 누를 수 없다. 진행·실패는 옆 창에."""

    def test_buttons_call_their_command_once(self):
        self.ov.set_status(status())
        self.ov.menu_btns["stats"].invoke()
        self.ov.menu_btns["settings"].invoke()
        self.assertEqual(self.calls, [("stats",), ("settings",)])

    def test_running_command_disables_its_button_until_it_ends(self):
        btn = self.ov.menu_btns["stats"]
        self.ov.set_menu("stats", True)
        self.assertEqual((btn["state"], btn["text"]), ("disabled", "통계 만드는 중…"))
        btn.invoke()                                    # 누를 수 없다
        self.assertEqual(self.calls, [])
        self.assertEqual(self.ov.menu_btns["settings"]["state"], "normal")
        self.ov.set_menu("stats", False)
        self.assertEqual((btn["state"], btn["text"]), ("normal", "통계"))

    def test_progress_and_failure_are_shown_beside(self):
        self.ov.set_front(True)
        self.ov.event({"type": "menu", "name": "stats", "state": "started"})
        self.root.update()
        self.assertEqual(self.ov.popup_model.title, "통계")
        self.assertGreater(self.alpha(self.ov.popup), 0)
        self.ov.event({"type": "menu", "name": "stats", "state": "failed", "text": "ConnectionError: x",
                       "log": "C:/d/logs/stats.log"})
        self.assertEqual(self.ov.popup_model.lines, ["ConnectionError: x", "자세한 내용: C:/d/logs/stats.log"])
        self.assertEqual(self.ov.popup_model.tone, "crit")


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class UpdateOffer(Base):
    """새 버전 알림: 은신처에서만 보이고, 누르기 전에는 아무 일도 하지 않는다."""
    OFFER = {"version": "0.2.0", "current": "0.1.1", "can": True, "size": 16000000}

    def buttons(self):
        return {w["text"]: w for w in self.ov.popup_body.winfo_children()[-1].winfo_children()}

    def shown(self):
        self.root.update()
        return self.ov.popup_model is not None and self.ov.popup_model.kind == "offer", bool(self.ov.update_btn.winfo_manager())

    def test_only_in_the_hideout_and_offered_once(self):
        self.ov.set_front(True)
        in_map = status(in_map=True, at_home=False)
        self.ov.set_status(in_map)
        self.ov.set_update(self.OFFER)
        self.ov.expand()
        self.assertEqual(self.shown(), (False, False))
        self.ov.set_status(status())
        self.assertEqual(self.shown(), (True, True))
        self.ov.set_status(in_map)
        self.assertEqual(self.shown(), (False, False))
        self.ov.set_status(status())
        self.assertEqual(self.shown(), (False, True))       # 옆 창은 한 번, 단추는 남는다
        self.assertEqual(self.calls, [])
        self.assertEqual(self.ov.update_btn["text"], "새 버전 0.2.0으로 업데이트")
        self.ov.update_btn.invoke()
        self.assertEqual(self.calls, [("app_update", None)])

    def test_buttons_and_question(self):
        self.ov.set_front(True)
        self.ov.set_status(status())
        self.ov.set_update(self.OFFER)
        self.buttons()["나중에"].invoke()
        self.assertEqual(self.calls, [])
        ev = {"type": "menu", "name": "app_update", "state": "ask", "version": "0.2.0", "text": "까닭"}
        self.ov.event(ev)
        self.buttons()["업데이트"].invoke()
        self.assertEqual(self.calls, [("app_update", "까닭")])

    def test_progress_is_not_shown_in_a_map(self):
        self.ov.set_front(True)
        self.ov.set_status(status(in_map=True, at_home=False))
        for state in ("progress", "waiting"):
            self.ov.event({"type": "menu", "name": "app_update", "state": state, "version": "0.2.0", "text": "1"})
            self.assertIsNone(self.ov.popup_model)

    def test_failure_in_a_map_is_told_once_back_in_the_hideout(self):
        in_map = status(in_map=True, at_home=False)
        self.ov.set_front(True)
        self.ov.set_status(in_map)
        ev = {"type": "menu", "name": "app_update", "state": "failed", "version": "0.2.0", "text": "까닭"}
        self.ov.event(ev)
        self.assertIsNone(self.ov.popup_model)
        self.ov.set_front(False)
        self.ov.set_status(status())
        self.assertIsNone(self.ov.popup_model)              # 게임이 앞이 아니면 기다린다
        self.ov.set_front(True)
        self.assertIn("까닭", " ".join(self.ov.popup_model.lines))
        self.ov.hide_popup()
        self.ov.set_status(in_map)
        self.ov.set_status(status())
        self.assertIsNone(self.ov.popup_model)              # 한 번만
        self.ov.set_status(in_map)
        self.ov.event(dict(ev, state="refused"))            # 맵 안에서 직접 누른 답은 그 자리에서 보인다
        self.assertIsNotNone(self.ov.popup_model)


class QuitButton(Base):
    """[끝내기]: 잃는 것이 없으면 바로 quit을 부르고, 있으면 옆 창으로 한 번 묻는다."""

    def popup_buttons(self):
        return {w["text"]: w for w in self.ov.popup_body.winfo_children()[-1].winfo_children()}

    def test_quits_at_once_when_nothing_is_lost(self):
        self.ov.set_status(status(recording=False, last_run=None))
        self.ov.expand()
        self.assertEqual(self.ov.quit_btn["text"], "프로그램 끝내기")
        self.ov.quit_btn.invoke()
        self.assertEqual(self.calls, [("quit",)])
        self.assertIsNone(self.ov.popup_model)
        self.calls.clear()
        self.ov.set_status(status(last_run={"id": 1, "area": "MapA", "started_at": "2026-12-09 20:00:00",
                                            "ended_at": "2026-12-09 20:05:00", "status": "completed",
                                            "captures": 1, "occupied": 5}))
        self.ov.quit_btn.invoke()                           # 기록 중이어도 캡처까지 끝났으면 묻지 않는다
        self.assertEqual(self.calls, [("quit",)])

    def test_asks_once_when_in_a_map(self):
        self.ov.set_front(True)
        self.ov.set_status(status(in_map=True, last_run={"id": 1, "area": "MapA", "started_at": "2026-12-09 20:00:00",
                                                         "ended_at": None, "status": "active", "captures": 0,
                                                         "occupied": None}))
        self.ov.expand()
        self.ov.quit_btn.invoke()
        self.root.update()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.ov.popup_model.kind, "quit")
        self.assertGreater(self.alpha(self.ov.popup), 0)
        self.popup_buttons()["그대로 두기"].invoke()
        self.assertEqual(self.calls, [])
        self.assertIsNone(self.ov.popup_model)
        self.ov.quit_btn.invoke()
        self.popup_buttons()["끝내기"].invoke()
        self.assertEqual(self.calls, [("quit",)])

    def test_uncaptured_run_asks(self):
        self.ov.set_status(status())        # 마지막 판: 끝났고 캡처 없음
        self.ov.quit_btn.invoke()
        self.assertEqual(self.ov.popup_model.kind, "quit")
        self.assertIn("아직 캡처하지 않았습니다", self.ov.popup_model.lines[0])
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
