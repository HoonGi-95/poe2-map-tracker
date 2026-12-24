import json
import os
import sys
import tempfile
import unittest

import tk_cleanup
from tracker import settings


class LocalSettings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.data = os.path.join(self.root, "data")     # 데이터 폴더(settings.json이 가는 곳). 시험마다 임시 폴더
        self.base = {
            "log_path": "C:/default/log.txt",
            "league": "Standard",
            "inventory_grid": {"x": 1271, "y": 590, "pitch": 52.64, "cols": 10, "rows": 5},
            "price_categories": ["Currency", "Runes"],
        }
        with open(os.path.join(self.root, "config.json"), "w", encoding="utf-8") as f:
            json.dump(self.base, f)

    def test_defaults_are_used_when_nothing_is_saved(self):
        self.assertEqual(settings.load(self.root, self.data), self.base)
        self.assertFalse(settings.has_local(self.data))

    def test_saved_values_override_defaults_and_keep_the_rest(self):
        settings.save(self.data, {"inventory_grid": {"x": 1695, "y": 787, "pitch": 70.2}})
        grid = settings.load(self.root, self.data)["inventory_grid"]
        self.assertEqual((grid["x"], grid["y"], grid["pitch"]), (1695, 787, 70.2))
        self.assertEqual((grid["cols"], grid["rows"]), (10, 5))
        self.assertEqual(settings.load(self.root, self.data)["league"], "Standard")

    def test_plain_values_and_lists_are_replaced_whole(self):
        settings.save(self.data, {
            "log_path": "D:/game/logs/Client.txt", "league": "Hardcore", "price_categories": [],
        })
        cfg = settings.load(self.root, self.data)
        self.assertEqual((cfg["log_path"], cfg["league"]), ("D:/game/logs/Client.txt", "Hardcore"))
        self.assertEqual(cfg["price_categories"], [])       # 목록은 합치지 않고 통째로 바꾼다
        self.assertEqual(cfg["inventory_grid"]["x"], 1271)

    def test_saving_does_not_touch_the_shared_config_or_earlier_values(self):
        settings.save(self.data, {"inventory_grid": {"x": 1}})
        settings.save(self.data, {"inventory_grid": {"y": 2}, "league": "Hardcore"})
        with open(os.path.join(self.root, "config.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), self.base)
        with open(os.path.join(self.root, "data", "settings.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"inventory_grid": {"x": 1, "y": 2}, "league": "Hardcore"})
        self.assertEqual(os.listdir(os.path.join(self.root, "data")), ["settings.json"])
        self.assertTrue(settings.has_local(self.data))

    def test_leftover_settings_of_a_removed_feature_load_quietly(self):
        # 지운 기능(액트 스톱워치 2026-12-15, 가이드·빌드·빌드 분석·MCP 2026-12-22)의 값이 이 PC의 설정에 남아 있어도
        # 오류·알림 없이 읽고, 지우지 않는다
        leftover = {"act_stopwatch": {"window": {"x": 10, "y": 20}, "enabled": False},
                    "guide": {"links": [{"name": "가이드 1", "url": "https://example.com/"}], "alpha": 0.8, "x": 40},
                    "guides": {"last_tab": "links", "build_dash": {"x": 1}}, "pob_ai": {"path": "D:/pob"},
                    "mcp": {"kb_dir": "D:/kb"}}
        settings.save(self.data, leftover)
        cfg = settings.load(self.root, self.data)
        self.assertNotIn("_notices", cfg)
        self.assertEqual(cfg["league"], "Standard")
        settings.save(self.data, {"league": "Hardcore"})
        with open(os.path.join(self.data, "settings.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), dict(leftover, league="Hardcore"))

    def test_log_file_is_looked_for_in_the_usual_places(self):
        real = os.path.join(self.root, "Client.txt")
        open(real, "w").close()
        missing = os.path.join(self.root, "none.txt")
        self.assertEqual(settings.find_log([missing, real]), real)
        self.assertIsNone(settings.find_log([missing, self.root]))      # 폴더는 로그 파일이 아니다


class SetupWindowLogFile(unittest.TestCase):
    """설정 창이 없는 로그 경로를 조용히 저장하지 않는지. 창을 띄울 수 없는 환경에서는 건너뛴다."""

    def setUp(self):
        self.addCleanup(tk_cleanup.release, self)       # 맨 마지막 정리: Tk 객체를 메인 스레드에서 지운다
        import tkinter as tk
        from tracker.setupwindow import SetupWindow

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.missing = os.path.join(self.dir, "none", "Client.txt")
        self.real = os.path.join(self.dir, "Client.txt")
        open(self.real, "w").close()
        self.cfg = {
            "league": "Standard",
            "log_path": self.missing, "log_path_candidates": [self.missing],
            "inventory_grid": {"x": 1271, "y": 590, "pitch": 52.64, "cols": 10, "rows": 5},
        }

        if sys.platform == "win32":
            # Tk는 숨긴 창도 처음 그릴 때 활성화해 다른 프로그램(게임)의 포커스를 가져간다. 시험 동안 이 스레드의 창이
            # 활성화되지 않게 막는다(오버레이와 같은 방법, 이 스레드에만 거는 훅). 끝날 때 활성 창이 없는지 본다.
            from tracker.overlay import no_activation
            guard = no_activation()
            guard.__enter__()
            self.addCleanup(guard.__exit__, None, None, None)

        def window(cfg, recording=None, glyphs=None, new_version=None):
            try:
                root = tk.Tk()
            except tk.TclError as err:
                self.skipTest(f"창을 띄울 수 없음: {err}")
            root.withdraw()
            def close():
                try:
                    root.destroy()
                except tk.TclError:
                    pass        # 저장하면서 이미 닫힌 창

            self.addCleanup(close)
            if sys.platform == "win32":
                self.addCleanup(self.assert_not_active)     # 창을 닫기 전에 본다
            return SetupWindow(root, self.dir, cfg, lambda: ["Standard"], recording, glyphs, new_version)

        self.window = window

    def assert_not_active(self):
        import ctypes
        self.assertFalse(ctypes.windll.user32.GetActiveWindow(), "설정 창 시험이 창을 활성화했다")

    def pump_until(self, w, cond, seconds=5):
        import time
        end = time.time() + seconds
        while not cond() and time.time() < end:
            w.root.update()
            time.sleep(0.02)

    def configured(self, **kw):
        """설정한 적이 있는 PC."""
        settings.save(self.dir, {"league": "Standard"})
        return {**self.cfg, "log_path": self.real, "log_path_candidates": [self.real], **kw}

    def test_first_time_shows_steps_and_lights_the_start_button(self):
        from tracker.theme import C
        w = self.window(self.cfg)
        self.assertEqual((w.save_button["text"], w.save_button["bg"]), ("시작하기", C["btn"]))
        self.assertIn("찾지 못했습니다", w.log_card.state["text"])
        self.assertFalse(w.more)                            # 나머지는 접혀 있고, 눌러서 연다
        self.assertEqual(w.side.winfo_manager(), "")
        w.toggle_more()
        self.assertEqual(w.side.winfo_manager(), "pack")
        w.log_path.set(self.real)
        self.assertIn("찾았습니다", w.log_card.state["text"])
        self.assertEqual(w.save_button["bg"], C["primary"])
        self.assertIn("맞나요", w.league_card.state["text"])     # 기본 리그는 고른 것이 아니다
        w.league.set("Hardcore")
        self.assertEqual(w.league_card.state["text"], "✓ Hardcore")
        self.assertIn("게임에서 정합니다", w.grid_card.state["text"])
        w.save()                                            # 칸을 정하지 않아도 시작할 수 있다
        self.assertEqual(w.saved, {"log_path": self.real, "league": "Hardcore"})

    def test_settings_shows_everything_without_steps(self):
        w = self.window(self.configured(), glyphs=("상태", lambda: True))
        self.assertEqual((w.save_button["text"], w.more, w.more_button), ("저장", True, None))
        self.assertEqual(w.side.winfo_manager(), "pack")
        self.assertIn("기본값", w.grid_card.state["text"])
        self.assertEqual(w.league_card.state["text"], "✓ Standard")

    def test_league_list_is_asked_for_only_by_the_button(self):
        calls = []
        w = self.window(self.cfg)
        w.fetch_leagues = lambda: calls.append(1) or ["가 리그", "나 리그"]
        w.league.set("다른 리그")
        w.toggle_more()
        self.assertEqual(calls, [])
        w.league_button.invoke()
        self.assertEqual((calls, w.league_box["values"]), ([1], ("가 리그", "나 리그")))
        w.fetch_leagues = lambda: 1 / 0
        w.league_button.invoke()
        self.assertIn("받지 못했습니다", w.message["text"])

    def test_long_path_is_shortened_but_saved_whole(self):
        w = self.window(self.configured())
        long = "D:/" + "폴더/" * 30 + "Client.txt"
        w.log_path.set(long)
        self.assertLess(len(w.log_card.note["text"]), 60)
        self.assertTrue(w.log_card.note["text"].endswith("Client.txt"))
        self.assertEqual(w.changes()["log_path"], long)
        w.toggle_path()
        self.assertEqual(w.path_entry.get(), long)          # [직접 입력]에는 줄이지 않은 경로

    def test_required_notice_is_on_one_line_and_does_not_widen_the_window(self):
        for make in (lambda: self.cfg, self.configured):       # 처음 실행을 먼저 본다(configured()가 설정을 저장한다)
            w = self.window(make())
            w.root.update_idletasks()
            self.assertEqual(w.notice.cget("text"),
                             "This product isn't affiliated with or endorsed by Grinding Gear Games in any way.")
            self.assertTrue(w.notice.winfo_manager())
            self.assertLessEqual(w.notice.winfo_reqwidth(), w.log_card.frame.winfo_reqwidth())

    def test_fits_a_small_screen(self):
        """1366x768의 작업 영역(작업 표시줄과 제목 줄을 뺀 약 690)에 가장 긴 알림까지 들어간다."""
        from tracker import setupwindow
        from tracker.theme import px
        for make, first in ((lambda: self.cfg, True), (self.configured, False)):
            w = self.window(make(), recording=lambda: 7, glyphs=("칸 53px: 글자 모양이 없습니다. " * 4, lambda: True),
                            new_version="10.10.10")
            other = self.window(make())
            other.root.update_idletasks()
            plain = other.side.winfo_reqwidth()
            self.assertEqual(w.first_time, first)
            w.root.update_idletasks()
            self.assertEqual(w.glyphs_card.frame.winfo_manager(), "" if first else "pack")
            if first:
                w.toggle_more()
                self.assertEqual(w.glyphs_card.frame.winfo_manager(), "pack")
            w.toggle_path()
            w.say(setupwindow.LOCKED.format(bid=7), "warn")
            w.root.update_idletasks()
            self.assertLessEqual(w.root.winfo_reqheight(), px(w.root, 690))
            self.assertLessEqual(w.root.winfo_reqwidth(), px(w.root, 1340))
            self.assertEqual(w.side.winfo_reqwidth(), plain)        # 새 버전 글이 카드를 넓히지 않는다(제목과 겹치지 않는다)

    def test_reminder_switches_save_only_what_changed(self):
        w = self.window(self.cfg)
        self.assertNotIn("overlay", w.changes())
        w.reminders["icon_capture"].set(False)
        self.assertEqual(w.changes()["overlay"], {"icon_capture": False})

    def test_guide_turned_off_in_the_overlay_is_not_a_change_here(self):
        """오버레이의 [안내 다시 보지 않기]로 끈 것: 꺼진 채로 보이고, 그대로 저장하면 바꾼 것이 아니다. 여기서 다시 켤 수 있다."""
        from tracker.overlay import REMINDER_KEYS
        cfg = self.configured(overlay={"next_step": False})
        w = self.window(cfg)
        self.assertEqual(set(w.reminders), set(REMINDER_KEYS))      # 오버레이가 쓰는 설정이 모두 칸에 있다
        self.assertFalse(w.reminders["next_step"].get())
        self.assertNotIn("overlay", w.changes())
        w.reminders["next_step"].set(True)
        self.assertEqual(w.changes()["overlay"], {"next_step": True})

    def test_glyph_row_opens_the_page_in_a_thread(self):
        calls = []
        w = self.window(self.cfg, glyphs=("칸 53px의 글자 모양이 없습니다.", lambda: calls.append(1) or True))
        self.assertEqual(w.glyphs_label.cget("text"), "칸 53px의 글자 모양이 없습니다.")
        w.open_glyphs()
        self.assertEqual(str(w.glyphs_button.cget("state")), "disabled")     # 띄우는 동안 다시 누르지 않게
        self.pump_until(w, lambda: str(w.glyphs_button.cget("state")) == "normal")
        self.assertEqual(calls, [1])
        self.assertIn("열었습니다", w.message.cget("text"))

    def test_glyph_row_reports_failure(self):
        def fail():
            raise OSError("no browser")
        w = self.window(self.cfg, glyphs=("상태", fail))
        w.open_glyphs()
        self.pump_until(w, lambda: str(w.glyphs_button.cget("state")) == "normal")
        self.assertIn("열지 못했습니다", w.message.cget("text"))

    def test_no_glyph_row_without_callback(self):
        w = self.window(self.cfg)
        self.assertFalse(hasattr(w, "glyphs_button"))

    def test_path_is_left_empty_when_the_log_is_not_found(self):
        w = self.window(self.cfg)
        self.assertEqual(w.log_path.get(), "")
        w.save()
        self.assertIsNone(w.saved)      # 빈 경로로는 저장되지 않는다

    def test_found_log_is_filled_in_and_saved(self):
        w = self.window({**self.cfg, "log_path_candidates": [self.missing, self.real]})
        self.assertEqual(w.log_path.get(), self.real)
        w.save()
        self.assertEqual(w.saved["log_path"], self.real)

    def test_missing_log_file_is_warned_about_before_saving(self):
        w = self.window(self.cfg)
        w.log_path.set(self.missing)
        w.save()
        self.assertIsNone(w.saved)                  # 처음에는 알리기만 한다
        self.assertIn("로그 파일이 없습니다", w.message["text"])
        w.save()
        self.assertEqual(w.saved["log_path"], self.missing)     # 같은 경로로 다시 누르면 저장

    def test_sending_ctrl_c_can_be_turned_off(self):
        cfg = {**self.cfg, "log_path": self.real, "log_path_candidates": [self.real]}
        w = self.window(cfg)
        self.assertTrue(w.send_copy.get())              # 기본은 켬
        self.assertNotIn("register_sends_copy", w.changes())
        w.send_copy.set(False)
        w.save()
        self.assertIs(w.saved["register_sends_copy"], False)
        w = self.window({**cfg, "register_sends_copy": False})
        w.send_copy.set(True)
        self.assertIs(w.changes()["register_sends_copy"], True)

    def test_update_check_can_be_turned_off(self):
        cfg = {**self.cfg, "log_path": self.real, "log_path_candidates": [self.real]}
        w = self.window(cfg)
        self.assertNotIn("update_check", w.changes())       # 기본은 켬
        w.update_check.set(False)
        w.save()
        self.assertIs(w.saved["update_check"], False)

    def test_stats_can_open_in_the_browser(self):
        cfg = {**self.cfg, "log_path": self.real, "log_path_candidates": [self.real]}
        w = self.window(cfg)
        self.assertNotIn("stats_window", w.changes())       # 기본은 프로그램 창
        w.stats_app.set(False)
        w.save()
        self.assertEqual(w.saved["stats_window"], "browser")
        w = self.window({**cfg, "stats_window": "browser"})
        w.stats_app.set(True)
        self.assertEqual(w.changes()["stats_window"], "app")

    def test_league_and_log_file_cannot_change_while_recording(self):
        open_batch = [7]
        w = self.window({**self.cfg, "log_path": self.real, "log_path_candidates": [self.real]}, recording=lambda: open_batch[0])
        self.assertIn("기록 중(묶음 #7)", w.message["text"])
        w.league.set("Hardcore")
        w.save()
        self.assertIsNone(w.saved)
        self.assertIn("리그와 로그 파일을 바꾸지 않았습니다", w.message["text"])
        w.league.set("Standard")            # 칸만 바꾸는 것은 된다
        w.set_grid(type("G", (), {"x": 1, "y": 2, "pitch": 50.0, "cols": 10, "rows": 4})())
        w.save()
        self.assertEqual(w.saved["inventory_grid"]["x"], 1)

    def test_recording_is_checked_when_saving(self):
        open_batch = [None]                 # 창을 열 때는 기록이 꺼져 있었고, 저장 전에 켰다
        w = self.window({**self.cfg, "log_path": self.real, "log_path_candidates": [self.real]}, recording=lambda: open_batch[0])
        w.league.set("Hardcore")
        open_batch[0] = 8
        w.save()
        self.assertIsNone(w.saved)
        open_batch[0] = None                # 기록을 끄면 저장된다
        w.save()
        self.assertEqual(w.saved["league"], "Hardcore")

    def test_changing_to_another_missing_path_warns_again(self):
        w = self.window(self.cfg)
        w.log_path.set(self.missing)
        w.save()
        w.log_path.set(self.missing + "2")
        w.save()
        self.assertIsNone(w.saved)


if __name__ == "__main__":
    unittest.main()
