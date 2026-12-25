import ctypes
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

from tracker import overlay_view, report
from tracker.actions import EMPTY, FAIL, OFF, OK, ON, Actions
from tracker.capture import CaptureError, local_grid, region_for
from tracker.grid import Grid
from tracker.parser import LogParser
from tracker.pricing import PriceError, current_prices, unit_prices
from tracker.runs import RunTracker
from tracker.store import Busy, Store

P = "2026/12/09 {} 1 abc [{} Client 1] {}"


def area(t, name, seed):
    return P.format(t, "DEBUG", f'Generating level 80 area "{name}" with seed {seed}')


def death(t):
    return P.format(t, "INFO", ": 테스트캐릭님이 사망했습니다.")


class Game:
    """watch의 판 기록 부분과 같다. 로그 줄을 넣으면 store에 판이 기록된다."""

    def __init__(self, store):
        self.store = store
        self.parser = LogParser(["^: .*사망"])
        self.tracker = RunTracker(["Map"], ["Hideout"], 120, store.update, store.insert)

    def play(self, *lines):
        for line in lines:
            ev = self.parser.parse(line)
            if ev:
                self.tracker.feed(ev)
        return self

    def run(self, start, end, name, seed):
        """start에 맵에 들어가 end에 은신처로 돌아오는 판 하나."""
        return self.play(area(start, name, seed), area(end, "HideoutTwisted", 1))


def cell(row, col, item_id=None, count=1, category="Currency"):
    return {"row": row, "col": col, "dx": 0, "dy": 0, "item_id": item_id,
            "category": category if item_id else None, "name": item_id, "count": count,
            "guess": None if item_id else "후보"}


def table(prices, chaos_per_divine=6.0):
    return {"core": {"primary": "divine", "rates": {"chaos": chaos_per_divine}},
            "lines": [{"id": k, "primaryValue": v} for k, v in prices.items()]}


BRIGHT = bytes((90, 80, 70, 255))
DARK = bytes((5, 5, 8, 255))


class FakeWorld:
    """Actions에 넣을 가짜 화면 복사·소리. 몇 번 불렸는지 센다."""

    def __init__(self, store, tmp):
        self.store = store
        self.grabs = 0
        self.sounds = []
        self.logs = []
        self.screen = BRIGHT          # 칸을 채우는 색: 밝으면 아이템이 있어 보인다
        self.fail_grab = False
        self.now = "2026-12-09 21:00:00"
        self.in_map = False
        self.image_dir = os.path.join(tmp, "captures")
        self.actions = Actions(lambda: store, Grid(0, 0, 53, 2, 2), self.grab, self.image_dir, 60.0,
                               self.sounds.append, self.logs.append, lambda: self.now,
                               toggle_key="Ctrl+F3", in_map=lambda: self.in_map)

    def toggle(self, now):
        self.now = now
        return self.actions.toggle_recording()

    def grab(self, grid):
        self.grabs += 1
        if self.fail_grab:
            raise CaptureError("화면 밖")
        return [self.screen * 106] * 106, grid


def analyze(store, cells, only_new=True):
    """분석 대신: 캡처마다 cells를 보상으로 저장한다."""
    for cid, image, g in store.captures(only_new):
        store.save_rewards(cid, list(cells), "2026-12-09 21:30:00")


class Prices:
    """가짜 시세. fetch는 요청 한 번, cached는 받아 둔 파일."""

    def __init__(self, tables, at="2026-12-09 22:00:00"):
        self.tables = dict(tables)
        self.cache = {}
        self.at = at
        self.calls = []
        self.down = False

    def fetch(self, league, category):
        self.calls.append((league, category))
        if self.down:
            raise OSError("network down")
        self.cache[league, category] = (self.tables[category], self.at)
        return self.tables[category], self.at

    def cached(self, league, category):
        return self.cache.get((league, category))

    def basis(self, store):
        return current_prices(store.reward_categories(), self.fetch, self.cached)


def run_rows(store):
    return store.db.execute(
        "SELECT r.area, r.status, COUNT(c.id), r.batch_id FROM runs r LEFT JOIN captures c ON c.run_id = r.id"
        " GROUP BY r.id ORDER BY r.id").fetchall()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(":memory:", "Standard")
        self.game = Game(self.store)
        self.world = FakeWorld(self.store, tmp.name)
        self.store.start_recording("2026-12-09 00:00:00")      # 기록 켜고 시작(묶음 1)


class Capturing(Base):
    def test_capture_saves_an_image_and_does_not_analyze(self):
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        self.assertEqual(self.world.actions.capture(), OK)
        self.assertEqual(self.world.grabs, 1)
        self.assertEqual(run_rows(self.store), [("MapCrypt", "completed", 1, 1)])
        image, grid, occupied, analyzed = self.store.db.execute(
            "SELECT image, grid, occupied, analyzed_at FROM captures").fetchone()
        self.assertTrue(os.path.exists(os.path.join(self.world.image_dir, image)))
        self.assertEqual((occupied, analyzed), (4, None))
        self.assertEqual(json.loads(grid)["pitch"], 53)

    def test_cells_not_set_yet_are_explained_before_reading_the_screen(self):
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        events = []
        self.world.actions.on_event = events.append
        self.world.actions.grid_problem = lambda: "칸을 정하세요"
        self.assertEqual(self.world.actions.capture(), FAIL)
        self.assertEqual((self.world.grabs, events), (0, [{"type": "guide", "text": "칸을 정하세요"}]))
        self.assertEqual(run_rows(self.store), [("MapCrypt", "completed", 0, 1)])
        self.world.actions.grid_problem = lambda: None
        self.assertEqual(self.world.actions.capture(), OK)

    def test_empty_inventory_gets_a_different_sound(self):
        self.world.screen = DARK
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        self.assertEqual(self.world.actions.capture(), EMPTY)
        self.assertEqual(self.world.grabs, 1)

    def test_pressing_again_on_the_same_return_overwrites(self):
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        self.world.actions.capture()
        analyze(self.store, [cell(0, 0, "chaos", 3)])
        self.assertEqual(self.world.actions.capture(), OK)
        self.assertEqual(self.world.grabs, 2)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*), MAX(analyzed_at) FROM captures").fetchone(),
                         (1, None))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM rewards").fetchone(), (0,))
        self.assertIn("덮어씀", self.world.logs[-1])

    def test_reentering_after_capture_adds_a_capture(self):
        # 캡처한 뒤 같은 맵에 다시 들어갔다 오면 앞 캡처를 두고 하나 더 붙인다. 보상은 합
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.world.actions.capture()
        analyze(self.store, [cell(0, 0, "divine", 3)])
        self.game.run("20:06:00", "20:08:00", "MapA", 1)        # 같은 맵(같은 시드)에 다시
        self.assertEqual(self.world.actions.capture(), OK)
        self.assertIn("하나 더", self.world.logs[-1])
        self.assertEqual(run_rows(self.store), [("MapA", "completed", 2, 1)])
        analyze(self.store, [cell(0, 0, "divine", 2)])
        self.assertEqual(self.store.db.execute("SELECT SUM(count) FROM rewards").fetchone(), (5,))
        prices = Prices({"Currency": table({"divine": 1.0})})
        run = report.collect(self.store.db, prices.basis(self.store))["Standard"][0].runs[0]
        self.assertEqual((run.captures, run.items, run.divine, run.seconds), (2, {"divine": 5}, 5.0, 420))
        # 그 귀환에서 다시 누르면 두 번째 캡처만 덮어쓴다
        self.world.actions.capture()
        self.assertEqual(self.store.capture_count(run.run_id), 2)
        self.assertEqual(self.store.db.execute("SELECT SUM(count) FROM rewards").fetchone(), (3,))

    def test_missed_capture_drops_the_run(self):
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        self.game.run("20:06:00", "20:10:00", "MapAugury", 2)
        self.world.actions.capture()
        self.assertEqual(run_rows(self.store), [("MapCrypt", "skipped", 0, 1), ("MapAugury", "completed", 1, 1)])

    def test_skipped_run_stays_skipped_on_replay(self):
        lines = [area("20:00:00", "MapCrypt", 1), area("20:05:00", "HideoutTwisted", 1),
                 area("20:06:00", "MapAugury", 2), area("20:10:00", "HideoutTwisted", 1)]
        self.game.play(*lines)
        Game(self.store).play(*lines)       # --replay
        self.assertEqual([r[1] for r in run_rows(self.store)], ["skipped", "completed"])

    def test_next_run_gets_its_own_capture(self):
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        self.world.actions.capture()
        self.game.run("20:06:00", "20:10:00", "MapAugury", 2)
        self.world.actions.capture()
        self.assertEqual([r[2] for r in run_rows(self.store)], [1, 1])

    def test_in_map_is_refused_without_reading_the_screen(self):
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        self.world.actions.capture()
        self.game.play(area("20:06:00", "MapAugury", 2))
        self.assertEqual(self.world.actions.capture(), FAIL)
        self.assertEqual(self.world.grabs, 1)       # 첫 캡처의 한 번뿐
        self.assertRaises(Busy, self.store.capture_target)

    def test_no_run_is_refused_without_reading_the_screen(self):
        self.assertEqual(self.world.actions.capture(), FAIL)
        self.assertEqual((self.world.grabs, self.world.sounds), (0, [FAIL]))

    def test_death_return_is_a_target(self):
        self.game.play(area("20:00:00", "MapCrypt", 1), death("20:01:00"), area("20:01:05", "HideoutTwisted", 1))
        self.assertEqual(self.world.actions.capture(), OK)
        self.assertEqual(self.world.grabs, 1)

    def test_failed_grab_is_not_retried(self):
        self.game.run("20:00:00", "20:05:00", "MapCrypt", 1)
        self.world.fail_grab = True
        self.assertEqual(self.world.actions.capture(), FAIL)
        self.assertEqual(self.world.grabs, 1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM captures").fetchone(), (0,))


class AskAfterCapture(Base):
    """캡처 키, [캡처] 단추, 반짝이는 아이콘 오른쪽 클릭: 한 번 복사해 저장해 두고 묻는다. [저장]·[버리기]·무응답은 화면을
    읽지 않는다(2026-12-22)."""

    def setUp(self):
        super().setUp()
        self.events, self.states = [], []
        self.actions = self.world.actions
        self.actions.ask_capture = True
        self.actions.on_event = self.events.append
        self.actions.listeners.append(self.states.append)
        self.game.run("20:00:00", "20:05:00", "MapA", 1)

    def ask(self):
        self.assertEqual(self.actions.capture_from_icon(), OK)
        return self.events[-1]["id"]

    def captures(self):
        return self.store.db.execute("SELECT COUNT(*) FROM captures").fetchone()[0]

    def due(self):
        return overlay_view.capture_due(self.actions.status())

    def test_keep_records_the_same_as_the_key(self):
        self.assertTrue(self.due())
        cid = self.ask()
        self.assertEqual((self.events[-1]["type"], self.events[-1]["occupied"]), ("captured", 4))
        self.assertEqual(self.states[-1]["unconfirmed"], cid)
        self.assertFalse(self.due())
        self.actions.keep_capture(cid)
        self.assertIsNone(self.states[-1]["unconfirmed"])
        self.assertEqual((self.captures(), self.world.grabs), (1, 1))

    def test_discard_goes_back_to_not_captured(self):
        cid = self.ask()
        analyze(self.store, [cell(0, 0, "chaos", 3)])       # 묻는 동안 stats가 분석했어도 남지 않는다
        self.assertEqual(self.actions.discard_capture(cid), OK)
        self.assertEqual((self.captures(), self.world.grabs, os.listdir(self.world.image_dir)), (0, 1, []))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM rewards").fetchone(), (0,))
        self.assertTrue(self.due())
        self.assertNotEqual(self.ask(), cid)                # 다시 누르면 다시 한 번 복사
        self.assertEqual((self.captures(), self.world.grabs), (1, 2))

    def test_no_answer_is_saved_when_the_next_run_starts_or_recording_ends(self):
        for name, leave in (("다음 판", lambda: self.game.play(area("20:06:00", "MapB", 2))),
                            ("같은 맵 재입장", lambda: self.game.play(area("20:06:00", "MapA", 1))),
                            ("기록 끝", lambda: self.world.toggle("2026-12-09 21:10:00"))):
            with self.subTest(name):
                self.setUp()
                cid = self.ask()
                self.actions.publish()
                self.assertEqual(self.states[-1]["unconfirmed"], cid)       # 은신처에 있는 동안은 계속 묻는다
                leave()
                self.actions.publish()
                self.assertIsNone(self.states[-1]["unconfirmed"])
                self.assertEqual((self.captures(), self.world.grabs), (1, 1))
                self.assertEqual(self.actions.discard_capture(cid), FAIL)   # 늦은 [버리기]
                self.assertEqual(self.captures(), 1)

    def test_late_discard_before_the_status_arrives_is_refused(self):
        cid = self.ask()
        self.game.play(area("20:06:00", "MapB", 2))
        self.assertEqual(self.actions.discard_capture(cid), FAIL)
        self.assertEqual(self.captures(), 1)

    def test_changing_the_master_keeps_the_reminder_and_the_question(self):
        self.actions.masters = [{"id": "jado", "name": "자도"}]
        self.actions.set_master("jado")
        self.assertTrue(self.due())
        cid = self.ask()
        self.actions.set_master(None)
        self.assertEqual((self.states[-1]["unconfirmed"], self.due(), self.world.grabs), (cid, False, 1))
        self.assertEqual(self.actions.discard_capture(cid), OK)

    def test_second_click_does_not_read_the_screen(self):
        self.ask()
        self.assertEqual(self.actions.capture_from_icon(), FAIL)
        self.assertEqual((self.captures(), self.world.grabs), (1, 1))

    def test_the_key_asks_too(self):
        self.assertEqual(self.actions.capture(), OK)
        event = self.events[-1]
        self.assertEqual((event["type"], event["ask"], event["occupied"]), ("captured", True, 4))
        self.assertEqual(self.states[-1]["unconfirmed"], event["id"])
        self.assertEqual(self.actions.discard_capture(event["id"]), OK)
        self.assertEqual((self.captures(), self.world.grabs), (0, 1))

    def test_turned_off_saves_without_asking(self):
        self.actions.ask_capture = False
        for press in (self.actions.capture, self.actions.capture):
            self.assertEqual(press(), OK)
            self.assertFalse(self.events[-1]["ask"])
            self.assertIsNone(self.states[-1]["unconfirmed"])
        self.assertEqual((self.captures(), self.world.grabs), (1, 2))

    def test_discarding_an_overwrite_brings_the_earlier_capture_back(self):
        cid = self.ask()
        self.actions.keep_capture(cid)
        analyze(self.store, [cell(0, 0, "chaos", 3)])
        path = os.path.join(self.world.image_dir, os.listdir(self.world.image_dir)[0])
        rows = lambda: [self.store.db.execute(f"SELECT * FROM {t}").fetchall() for t in ("captures", "rewards")]
        with open(path, "rb") as f:
            before = f.read(), rows()
        with open(path, "wb") as f:                 # 다른 그림인 척
            f.write(b"first")
        before = b"first", before[1]
        self.assertEqual(self.actions.capture(), OK)
        self.assertTrue(self.events[-1]["replaced"])
        self.assertNotEqual(rows(), before[1])
        self.assertEqual(self.actions.discard_capture(cid), OK)
        with open(path, "rb") as f:
            self.assertEqual((f.read(), rows()), before)
        self.assertEqual((len(os.listdir(self.world.image_dir)), self.world.grabs), (1, 2))
        self.assertFalse(self.due())                # 앞 캡처가 있으므로 다시 재촉하지 않는다

    def test_overwrite_kept_or_unanswered_keeps_the_new_one(self):
        self.actions.keep_capture(self.ask())
        self.actions.capture()
        self.assertIsNotNone(self.actions._previous)
        self.game.play(area("20:06:00", "MapB", 2))
        self.actions.publish()
        self.assertIsNone(self.actions._previous)   # 떠 둔 앞 캡처를 붙들고 있지 않는다
        self.assertEqual(self.captures(), 1)

    def test_icon_can_retake_an_empty_capture(self):
        screen, self.world.screen = self.world.screen, DARK
        self.assertEqual(self.actions.capture_from_icon(), EMPTY)
        self.assertEqual(self.events[-1]["occupied"], 0)
        self.assertTrue(overlay_view.capture_empty(self.actions.status()))
        self.world.screen = screen
        self.assertEqual(self.actions.capture_from_icon(), OK)      # 덮어쓴다
        self.assertFalse(self.events[-1]["replaced"])               # 빈 캡처로 되돌릴 까닭은 없다
        self.assertEqual((self.captures(), self.world.grabs), (1, 2))
        self.actions.discard_capture(self.events[-1]["id"])
        self.assertTrue(self.due())

    def test_reentry_is_due_again_and_discard_keeps_the_first(self):
        self.actions.capture()
        self.assertFalse(self.due())
        self.game.play(area("20:06:00", "MapA", 1))
        self.assertFalse(self.due())                        # 맵 안
        self.game.play(area("20:08:00", "HideoutTwisted", 1))
        self.assertTrue(self.due())
        cid = self.ask()
        self.assertTrue(self.events[-1]["added"])
        self.actions.discard_capture(cid)
        self.assertEqual((self.captures(), len(os.listdir(self.world.image_dir))), (1, 1))
        self.assertTrue(self.due())

    def test_end_is_told_with_what_was_left_out(self):
        self.actions.capture()
        self.world.toggle("2026-12-09 20:06:30")
        self.assertEqual(self.events[-1], {"type": "ended", "batch": 1, "runs": 1, "skipped": 0, "more": False})

    def test_end_after_reentry_keeps_the_run_and_says_so(self):
        self.actions.capture()
        self.game.play(area("20:06:00", "MapA", 1))
        self.game.play(area("20:08:00", "HideoutTwisted", 1))
        self.world.toggle("2026-12-09 20:09:00")
        self.assertEqual(self.events[-1], {"type": "ended", "batch": 1, "runs": 1, "skipped": 0, "more": True})

    def test_end_without_a_capture_says_the_run_is_left_out(self):
        self.world.toggle("2026-12-09 20:09:00")
        self.assertEqual(self.events[-1], {"type": "ended", "batch": 1, "runs": 0, "skipped": 1, "more": False})

    def test_empty_inventory_still_asks(self):
        self.world.screen = DARK
        self.assertEqual(self.actions.capture_from_icon(), EMPTY)
        self.assertEqual((self.events[-1]["type"], self.events[-1]["occupied"]), ("captured", 0))

    def test_failures_are_told_and_nothing_is_asked(self):
        self.world.fail_grab = True
        self.assertEqual(self.actions.capture_from_icon(), FAIL)
        self.assertEqual([e["type"] for e in self.events], ["fail"])
        self.assertEqual((self.captures(), self.world.grabs), (0, 1))
        self.actions._store = None
        self.actions.open_store = lambda: 1 / 0             # 뜻밖의 오류도 알린다(아이콘이 결과를 기다린다)
        self.assertRaises(ZeroDivisionError, self.actions.capture)
        self.assertEqual(self.actions.capture_from_icon(), FAIL)
        self.assertEqual(self.events[-1]["type"], "fail")


class ReplayWithLostRuns(Base):
    """죽어서 지운 판이 있는 로그를 --replay로 다시 읽어도 기존 기록이 그대로여야 한다(리뷰 #12, store.py:179)."""

    LOG = [area("09:00:00", "MapB", 2), death("09:05:00"), area("09:05:05", "HideoutTwisted", 1),
           area("10:00:00", "MapC", 3), area("10:10:00", "HideoutTwisted", 1)]

    def batches(self):
        return self.store.db.execute("SELECT id, started_at FROM batches ORDER BY id").fetchall()

    def test_replay_keeps_an_uncaptured_run_in_the_open_batch(self):
        self.game.play(*self.LOG)
        self.world.actions.capture()                            # MapC
        self.world.toggle("2026-12-09 10:30:00")                # 기록 끝
        self.world.toggle("2026-12-09 10:50:00")                # 다시 켬(묶음 2)
        more = [area("11:00:00", "MapD", 4), area("11:10:00", "HideoutTwisted", 1)]
        self.game.play(*more)                                   # MapD 끝, 아직 캡처 전
        before = (run_rows(self.store), self.batches())
        Game(self.store).play(*self.LOG, *more)                 # --replay
        self.assertEqual((run_rows(self.store), self.batches()), before)
        self.assertEqual(self.world.actions.capture(), OK)      # MapD를 캡처할 수 있다
        self.assertEqual(run_rows(self.store)[-1], ("MapD", "completed", 1, 2))

    def test_replay_after_closing_does_not_open_an_old_batch(self):
        self.game.play(*self.LOG)
        self.world.actions.capture()
        self.world.toggle("2026-12-09 10:30:00")
        before = (run_rows(self.store), self.batches())
        Game(self.store).play(*self.LOG)                        # 열린 묶음이 없을 때 --replay
        self.assertEqual((run_rows(self.store), self.batches()), before)
        self.game.play(area("11:00:00", "MapD", 4))             # 기록이 꺼져 있으니 기록하지 않고 묶음도 열지 않는다
        self.assertEqual((run_rows(self.store), self.batches()), before)
        self.world.toggle("2026-12-09 11:20:00")                # 묶음은 기록 키로만 열린다
        self.assertEqual(self.batches()[-1], (2, "2026-12-09 11:20:00"))


class Batches(Base):
    CELLS = [cell(0, 0, "chaos", 3), cell(0, 1, "exalted", 100), cell(1, 0)]

    def test_end_only_closes(self):
        self.game.run("20:00:00", "20:30:00", "MapCrypt", 1)
        self.world.actions.capture()
        self.assertEqual(self.world.toggle("2026-12-09 20:31:00"), OFF)
        self.assertEqual(self.world.logs[-1],
                         "기록 끝 · 묶음 1 닫음 (판 1) · 통계는 오버레이의 [통계](또는 python -m tracker stats)")
        self.assertIsNone(self.store.open_batch())
        self.assertEqual(len(self.store.captures()), 1)     # 분석은 하지 않았다
        self.assertEqual(self.world.toggle("2026-12-09 20:59:00"), ON)
        self.assertEqual(self.world.logs[-1], "기록 시작 · 묶음 2 (서판 0장)")
        self.game.run("21:00:00", "21:05:00", "MapAugury", 2)
        self.assertEqual(run_rows(self.store)[-1][3], 2)    # 다음 판은 새 묶음
        self.assertEqual(self.world.sounds, [OK, OFF, ON])  # 켜기와 끄기는 소리가 다르다

    def test_end_skips_the_last_run_without_capture(self):
        self.game.run("20:00:00", "20:30:00", "MapCrypt", 1)
        self.world.actions.capture()
        self.game.run("20:31:00", "20:40:00", "MapAugury", 2)
        self.world.toggle("2026-12-09 20:41:00")
        analyze(self.store, self.CELLS)
        b = report.collect(self.store.db)["Standard"][0]
        self.assertEqual((len(b.runs), b.seconds, b.skipped), (1, 1800, 1))

    def test_end_in_map_is_refused(self):
        self.game.play(area("20:00:00", "MapCrypt", 1))
        self.world.in_map = True
        self.assertEqual(self.world.toggle("2026-12-09 20:01:00"), FAIL)
        self.assertIn("은신처에서 누르세요", self.world.logs[-1])
        self.assertIsNotNone(self.store.open_batch())

    def test_end_in_map_is_refused_even_if_that_run_is_not_recorded(self):
        # 기록을 켜기 전에 들어간 맵(기록하지 않는 판) 안에서도 끄지 않는다
        self.world.toggle("2026-12-09 19:00:00")
        self.game.play(area("20:00:00", "MapCrypt", 1))
        self.world.toggle("2026-12-09 20:01:00")
        self.world.in_map = True
        self.assertEqual(self.world.toggle("2026-12-09 20:02:00"), FAIL)
        self.assertIsNotNone(self.store.open_batch())

    def test_leagues_are_separate(self):
        self.game.run("20:00:00", "20:30:00", "MapCrypt", 1)
        self.store.league = "Rise"
        self.game.run("20:40:00", "20:50:00", "MapIgnored", 3)     # Rise에서는 아직 기록을 켜지 않았다
        self.store.start_recording("2026-12-09 20:55:00")
        self.game.run("21:00:00", "21:30:00", "MapAugury", 2)
        self.assertEqual([r[3] for r in run_rows(self.store)], [1, 2])
        self.assertEqual(set(report.collect(self.store.db)), {"Standard", "Rise"})


class ValueAtViewTime(Base):
    """가격은 저장하지 않고 통계를 볼 때 지금 시세로 계산한다(사용자 결정 2026-12-09)."""

    def setUp(self):
        super().setUp()
        self.game.run("20:00:00", "20:30:00", "MapCrypt", 1)
        self.world.actions.capture()
        self.world.toggle("2026-12-09 20:31:00")
        analyze(self.store, Batches.CELLS)
        self.prices = Prices({"Currency": table({"chaos": 0.2, "exalted": 0.01})})

    def batch(self, basis, minimum=0.0):
        return report.collect(self.store.db, basis, minimum)["Standard"][0]

    def test_value_uses_current_prices(self):
        b = self.batch(self.prices.basis(self.store))
        self.assertAlmostEqual(b.divine, 3 * 0.2 + 100 * 0.01)
        self.assertAlmostEqual(b.chaos, b.divine * 6)
        self.assertAlmostEqual(b.per_hour(b.divine), b.divine * 2)     # 30분
        self.assertEqual((len(b.runs), b.unknown), (1, 1))
        self.assertEqual(self.prices.calls, [("Standard", "Currency")])

    def test_value_changes_when_prices_change(self):
        first = self.batch(self.prices.basis(self.store)).divine
        self.prices.tables["Currency"] = table({"chaos": 1.0, "exalted": 0.02})
        self.assertAlmostEqual(first, 1.6)
        self.assertAlmostEqual(self.batch(self.prices.basis(self.store)).divine, 5.0)

    def test_nothing_is_stored(self):
        self.prices.basis(self.store)
        tables = {r[0] for r in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertFalse({"price_sheets", "prices"} & tables)

    def test_failed_request_uses_cached_prices_and_says_so(self):
        self.prices.basis(self.store)                       # 한 번 받아 둠
        self.prices.down = True
        self.prices.tables["Currency"] = table({"chaos": 9.0})
        basis = self.prices.basis(self.store)
        self.assertAlmostEqual(self.batch(basis).divine, 1.6)
        lines = "\n".join(report.basis_lines(["Standard"], basis))
        self.assertIn("2026-12-09 22:00:00", lines)
        self.assertIn("받아 둔 시세", lines)
        self.assertIn("다시 시도하지 않았습니다", lines)

    def test_no_prices_at_all_shows_counts_only(self):
        self.prices.down = True
        basis = self.prices.basis(self.store)
        self.assertEqual(len(self.prices.calls), 1)         # 다시 시도하지 않는다
        b = self.batch(basis)
        self.assertIsNone(b.divine)
        self.assertEqual(b.runs[0].items, {"chaos": 3, "exalted": 100})
        self.assertIn("시세 없음", report.text(report.collect(self.store.db, basis), basis))

    def test_failure_stops_further_requests(self):
        self.store.db.execute("UPDATE rewards SET category='Runes' WHERE item_id='exalted'")
        self.prices.down = True
        self.prices.basis(self.store)
        self.assertEqual(len(self.prices.calls), 1)         # Currency에서 실패, Runes는 요청하지 않음

    def test_min_unit_price_filter(self):
        basis = self.prices.basis(self.store)
        self.assertAlmostEqual(self.batch(basis, 0.05).divine, 0.6)

    def test_text(self):
        basis = self.prices.basis(self.store)
        out = report.text(report.collect(self.store.db, basis), basis)
        self.assertIn("시세 기준 시각: 2026-12-09 22:00:00", out)
        self.assertIn("3.20", out)      # 30분에 1.6 디바인 -> 시간당 3.2


class Pricing(unittest.TestCase):
    def test_unit_prices(self):
        self.assertEqual(unit_prices("Runes", table({"x": 0.5}, 6.0)), {"x": (0.5, 3.0)})

    def test_table_not_in_divines_is_refused(self):
        t = table({"x": 1})
        t["core"]["primary"] = "chaos"
        self.assertRaises(PriceError, unit_prices, "Currency", t)


class Migration(unittest.TestCase):
    def old_db(self, tmp, extra=""):
        path = os.path.join(tmp, "runs.sqlite")
        old = sqlite3.connect(path)
        old.executescript("""
            CREATE TABLE batches (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, tablets TEXT);
            CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id INTEGER NOT NULL,
                area TEXT NOT NULL, seed INTEGER NOT NULL, level INTEGER NOT NULL, started_at TEXT NOT NULL,
                ended_at TEXT, seconds REAL NOT NULL DEFAULT 0, deaths INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL);
            CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO batches (started_at) VALUES ('2026-12-08 20:00:00');
            INSERT INTO runs (batch_id, area, seed, level, started_at, seconds, status)
                VALUES (1, 'MapCrypt', 1, 80, '2026-12-08 20:00:00', 300, 'completed');
        """ + extra)
        old.commit()
        old.close()
        return path

    def test_old_database_opens(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.old_db(tmp)
            s = Store(path, "Standard")
            self.assertIn("waystone", {r[1] for r in s.db.execute("PRAGMA table_info(runs)")})
            self.assertTrue({"league", "closed_at"} <= {r[1] for r in s.db.execute("PRAGMA table_info(batches)")})
            self.assertEqual(s.db.execute("SELECT area FROM runs").fetchall(), [("MapCrypt",)])
            self.assertEqual(report.collect(s.db)["(리그 기록 없음)"][0].runs, [])
            s.db.close()
            Store(path, "Standard").db.close()      # 두 번 열어도 된다

    def test_one_capture_per_run_table_is_rebuilt(self):
        # 이 PR의 첫 판으로 만든 DB(captures.run_id UNIQUE)도 열리고, 캡처를 하나 더 붙일 수 있다
        with tempfile.TemporaryDirectory() as tmp:
            path = self.old_db(tmp, """
                CREATE TABLE captures (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL UNIQUE REFERENCES runs(id), taken_at TEXT NOT NULL,
                    image TEXT NOT NULL, grid TEXT NOT NULL, occupied INTEGER, analyzed_at TEXT, unknown INTEGER);
                INSERT INTO captures (run_id, taken_at, image, grid, occupied) VALUES (1, 't', 'run1.png', '{}', 3);
            """)
            s = Store(path, "Standard")
            self.assertNotIn("UNIQUE", s.db.execute("SELECT sql FROM sqlite_master WHERE name='captures'").fetchone()[0])
            self.assertEqual(s.db.execute("SELECT run_id, image, occupied FROM captures").fetchall(),
                             [(1, "run1.png", 3)])
            s.save_capture(1, None, None, "t2", "run1_2.png", {}, 2)
            self.assertEqual(s.capture_count(1), 2)
            s.db.close()


class WatchStaysLight(unittest.TestCase):
    def test_hotkey_side_does_not_import_recognition(self):
        import subprocess
        code = ("import sys, tracker.__main__ as m, tracker.actions, tracker.capture, tracker.hotkeys, tracker.grid,"
                " tracker.clipboard, tracker.gridshot, tracker.overlay, tracker.capturevalue, tracker.value_view;"
                "print(sorted(n for n in sys.modules if n.startswith('tracker')))")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True).stdout
        for heavy in ("tracker.vision", "tracker.marks", "tracker.inventory", "tracker.gamedata",
                      "tracker.analysis", "tracker.report", "tracker.pricing", "tracker.itemtext", "tracker.large",
                      "tracker.multicell", "tracker.vet", "tracker.remember",
                      "tracker.gridfind", "tracker.gridpicker"):
            self.assertNotIn(heavy, out)
        self.assertIn("tracker.clipboard", out)     # 확인: 불러오기는 되었다


class CaptureRegion(unittest.TestCase):
    def test_region_covers_grid_with_margin(self):
        grid = Grid(1271, 590, 52.64, 10, 5)
        left, top, w, h = region_for(grid, (0, 0, 1920, 1080))
        self.assertEqual((left, top), (1263, 582))
        self.assertGreaterEqual(left + w, grid.origin(9, 4)[0] + 53)
        self.assertLessEqual(left + w, 1920)

    def test_region_outside_screen_fails(self):
        self.assertRaises(CaptureError, region_for, Grid(1271, 590, 52.64, 10, 5), (0, 0, 1280, 720))

    def test_local_grid_sees_the_same_pixels(self):
        for x in (1271, 1270.5, 3.4):
            grid = Grid(x, 590.5, 52.64, 10, 5)
            local = local_grid(grid, 1263, 582)
            for col in range(10):
                for row in range(5):
                    gx, gy = grid.origin(col, row)
                    self.assertEqual(local.origin(col, row), (gx - 1263, gy - 582))


@unittest.skipUnless(sys.platform == "win32", "Windows 단축키")
class Hotkeys(unittest.TestCase):
    def test_parse(self):
        from tracker.hotkeys import MOD_CONTROL, MOD_SHIFT, parse_key
        self.assertEqual(parse_key("F9"), (0, 0x78))
        self.assertEqual((parse_key("F3"), parse_key("F4")), ((0, 0x72), (0, 0x73)))
        self.assertEqual(parse_key("Ctrl+Shift+F9"), (MOD_CONTROL | MOD_SHIFT, 0x78))
        self.assertRaises(ValueError, parse_key, "Hyper+F9")
        self.assertRaises(ValueError, parse_key, "F99")

    def test_presses_during_handling_are_dropped(self):
        from tracker.hotkeys import WM_HOTKEY, HotkeyLoop
        calls = []
        started = threading.Event()

        def handler():
            calls.append(time.monotonic())
            started.set()
            time.sleep(0.3)

        loop = HotkeyLoop([("시험", "Ctrl+Alt+Shift+F24", handler)], log=lambda *_: None).start()
        self.addCleanup(loop.stop)
        if not loop.registered:
            self.skipTest("시험용 단축키 Ctrl+Alt+Shift+F24를 등록하지 못함(다른 프로세스가 쓰고 있음. "
                          "같은 PC에서 시험을 동시에 돌리면 생긴다)")
        post = ctypes.windll.user32.PostThreadMessageW
        post(loop.thread_id, WM_HOTKEY, 1, 0)
        started.wait(2)
        for _ in range(5):                      # 처리 중에 연타
            post(loop.thread_id, WM_HOTKEY, 1, 0)
        time.sleep(0.6)
        self.assertEqual(len(calls), 1)
        self.assertEqual(loop.dropped, 5)
        post(loop.thread_id, WM_HOTKEY, 1, 0)   # 처리가 끝난 뒤 누르면 다시 한 번
        time.sleep(0.5)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
