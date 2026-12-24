"""외부 보고(2026-12-24)로 고친 것: 깨진 캡처, 분석 중 다시 찍기, 빈 화면으로 다시 찍기, 판이 아닌 지역에 다녀온 뒤의 캡처,
바뀐 로그 파일. 로그 줄과 그림은 모두 지어낸 것이다."""
import os
import sys
import tempfile
import unittest

from test_mapnames import Base as FollowerBase
from test_mapnames import area
from test_overlay_window import Base as WindowBase
from test_overlay_window import captured
from test_rewards import BRIGHT, DARK, FakeWorld, Game, cell
from test_rewards import Base as RewardsBase
from tracker import analysis
from tracker import overlay_view as view
from tracker.__main__ import follow
from tracker.actions import EMPTY, FAIL, OK
from tracker.capture import LocalGrid
from tracker.png import encode_png
from tracker.store import Store


class FakeRecognizer:
    """그림의 첫 바이트를 개수로 '알아본다'. 어느 그림을 분석했는지 결과로 알 수 있다."""
    count_layout = None         # 숫자를 다 익힌 기준 모양
    names, excluded, judged = {}, {}, ()

    def __init__(self, during=lambda: None):
        self.during = during

    def read(self, rows, grid, named):
        self.during()       # 분석이 도는 사이에 일어난 일
        return rows[0][0]


class Analyzing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "runs.sqlite")
        # watch와 stats는 서로 다른 프로세스다: DB 연결을 따로 연다
        self.store, self.watch = Store(path, "Standard"), Store(path, "Standard")
        self.addCleanup(self.store.db.close)
        self.addCleanup(self.watch.db.close)
        self.world = FakeWorld(self.watch, tmp.name)
        self.watch.start_recording("2026-12-09 00:00:00")
        self.game = Game(self.watch)
        self.logs = []
        for name, fake in (("to_records", lambda n, *_: [cell(0, 0, "chaos", n)]), ("excluded_cells", lambda _: [])):
            old = getattr(analysis, name)
            setattr(analysis, name, fake)
            self.addCleanup(setattr, analysis, name, old)

    def shoot(self, color, now):
        self.world.screen, self.world.now = bytes((color, 90, 90, 255)), now
        self.assertEqual(self.world.actions.capture(), OK)

    def analyze(self, during=lambda: None, captures=None):
        return analysis.analyze(self.store, self.store.captures() if captures is None else captures, self.world.image_dir,
                                lambda grid: FakeRecognizer(during), "t", self.logs.append)

    def state(self):
        return self.store.db.execute("SELECT c.id, c.analyzed_at, r.count FROM captures c LEFT JOIN rewards r"
                                     " ON r.capture_id = c.id ORDER BY c.id").fetchall()

    def test_a_broken_image_does_not_stop_the_rest(self):
        good = encode_png(2, 2, [bytes(8)] * 2)
        for n, broken in enumerate((good[:50], good[:12], b"", b"not a png", good[:-20])):
            with self.subTest(size=len(broken)):
                self.setUp()
                self.game.run("20:00:00", "20:05:00", "MapA", 1)
                self.shoot(91, "2026-12-09 20:05:10")
                self.game.run("20:06:00", "20:10:00", "MapB", 2)
                self.shoot(92, "2026-12-09 20:10:10")
                path = os.path.join(self.world.image_dir, self.store.captures()[0][1])
                with open(path, "rb") as f:
                    whole = f.read()
                with open(path, "wb") as f:
                    f.write(broken)
                self.assertEqual(self.analyze()[0], 1)
                self.assertEqual(self.state(), [(1, None, None), (2, "t", 92)])
                self.assertIn("캡처 #1의 이미지를 읽지 못해 건너뜁니다", self.logs[0])
                with open(path, "wb") as f:         # 분석하지 않은 채로 남아, 읽을 수 있게 되면 분석된다
                    f.write(whole)
                self.assertEqual(self.analyze()[0], 1)
                self.assertEqual(self.state()[0], (1, "t", 91))

    def test_a_retake_during_analysis_is_left_for_the_next_time(self):
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.shoot(91, "2026-12-09 20:05:10")
        self.assertEqual(self.analyze(lambda: self.shoot(92, "2026-12-09 20:05:20")), (0, 0))
        self.assertEqual(self.state(), [(1, None, None)])
        self.assertIn("그 사이 다시 찍거나 버려서", self.logs[-1])
        self.analyze()
        self.assertEqual(self.state(), [(1, "t", 92)])

    def test_a_retake_between_listing_and_reading(self):
        """목록을 만든 뒤, 그 캡처의 차례가 오기 전에 다시 찍음: 새 그림을 새 taken_at으로 분석한다."""
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.shoot(91, "2026-12-09 20:05:10")
        listed = self.store.captures()
        self.shoot(92, "2026-12-09 20:05:20")
        self.analyze(captures=listed)
        self.assertEqual(self.state(), [(1, "t", 92)])

    def test_a_retake_with_other_cells_is_not_read_with_the_old_cells(self):
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.shoot(91, "2026-12-09 20:05:10")
        listed = self.store.captures()
        self.world.actions.grid = LocalGrid(5, 5, 53, 2, 2, 0, 0)
        self.shoot(92, "2026-12-09 20:05:20")
        self.assertEqual(self.analyze(captures=listed), (0, 0))
        self.assertEqual(self.state(), [(1, None, None)])

    def test_the_new_file_is_there_before_the_new_row(self):
        """watch가 파일을 바꾸고 DB를 고치기 전에 분석이 끼어듦: 분석 결과는 뒤따르는 save_capture가 지운다."""
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.shoot(91, "2026-12-09 20:05:10")
        save = self.watch.save_capture

        def late(*args):
            self.analyze()
            self.assertEqual(self.state(), [(1, "t", 92)])
            return save(*args)
        self.watch.save_capture = late
        self.shoot(92, "2026-12-09 20:05:20")
        self.assertEqual(self.state(), [(1, None, None)])

    def test_a_capture_discarded_during_analysis_leaves_no_rewards(self):
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.shoot(91, "2026-12-09 20:05:10")
        self.assertEqual(self.analyze(lambda: self.watch.discard_capture(1)), (0, 0))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM rewards").fetchone(), (0,))


class EmptyRetake(RewardsBase):
    def setUp(self):
        super().setUp()
        self.events = []
        self.actions = self.world.actions
        self.actions.on_event = self.events.append
        self.game.run("20:00:00", "20:05:00", "MapA", 1)

    def saved(self):
        row = self.store.db.execute("SELECT * FROM captures").fetchall()
        with open(os.path.join(self.world.image_dir, os.listdir(self.world.image_dir)[0]), "rb") as f:
            return row, f.read()

    def test_an_empty_screen_keeps_the_earlier_capture(self):
        for ask in (False, True):
            with self.subTest(ask=ask):
                self.setUp()
                self.actions.ask_capture = ask
                self.actions.capture()
                before = self.saved()
                self.world.screen, self.world.now = DARK, "2026-12-09 21:00:30"
                self.assertEqual(self.actions.capture(), EMPTY)
                self.assertEqual(self.saved(), before)
                self.assertEqual((self.world.grabs, self.world.sounds[-1]), (2, EMPTY))     # 누름 1회에 한 번
                self.assertEqual(self.events[-1]["type"], "guide")
                self.assertIn("앞 캡처를 그대로 두었습니다", self.events[-1]["text"])
                self.assertIn("앞 캡처를 그대로 두었습니다", self.world.logs[-1])
                self.assertEqual(self.actions.status()["unconfirmed"], 1 if ask else None)  # 앞 캡처에 묻던 것은 그대로
                self.world.screen = BRIGHT
                self.assertEqual(self.actions.capture(), OK)                                # 제대로 찍으면 덮어쓴다
                self.assertNotEqual(self.saved(), before)

    def test_empty_first_or_over_empty_goes_on_as_before(self):
        self.world.screen = DARK
        for now in ("2026-12-09 21:00:00", "2026-12-09 21:00:30"):
            self.world.now = now
            self.assertEqual(self.actions.capture(), EMPTY)
            self.assertEqual((self.events[-1]["type"], self.events[-1]["occupied"]), ("captured", 0))
            self.assertEqual(self.store.db.execute("SELECT taken_at FROM captures").fetchall(), [(now,)])

    def test_empty_after_reentry_is_a_new_capture(self):
        self.actions.capture()
        self.game.run("20:06:00", "20:08:00", "MapA", 1)
        self.world.screen = DARK
        self.assertEqual(self.actions.capture(), EMPTY)
        self.assertEqual(self.store.db.execute("SELECT occupied FROM captures ORDER BY id").fetchall(), [(4,), (0,)])


class Away(FollowerBase):
    """판이 끝난 뒤 판으로 세지 않는 지역에 다녀온 다음의 캡처(로그 → LogFollower → Actions)."""

    def setUp(self):
        super().setUp()
        self.world = FakeWorld(self.store, self.tmp)
        self.actions = self.world.actions
        self.actions.away = lambda: self.follower.away
        self.events = []
        self.actions.on_event = self.events.append
        self.store.start_recording("2099-01-02 09:00:00")
        self.feed(area("10:00:00", "MapA"), area("10:05:00", "HideoutX"))

    def captures(self):
        return self.store.db.execute("SELECT run_id, taken_at FROM captures ORDER BY id").fetchall()

    def press(self, now):
        self.world.now = now
        return self.actions.capture()

    def test_the_earlier_capture_is_not_replaced(self):
        for place in ("FakePlace_A", "G3_10"):
            with self.subTest(place):
                self.setUp()
                self.assertEqual(self.press("t1"), OK)
                self.feed(area("10:06:00", place))
                self.assertEqual(self.press("t2"), FAIL)        # 그 지역 안에서도
                self.feed(area("10:09:00", "HideoutX"))
                self.assertEqual(self.press("t3"), FAIL)
                self.assertEqual((self.captures(), self.world.grabs), ([(1, "t1")], 1))     # 화면도 읽지 않는다
                self.assertEqual(self.events[-1]["type"], "guide")
                self.assertIn(f"판으로 세지 않는 지역({place})", self.events[-1]["text"])
                self.feed(area("10:10:00", "MapB", 2), area("10:15:00", "HideoutX"))        # 새 판이 시작되면 풀린다
                self.assertEqual(self.press("t4"), OK)
                self.assertEqual(self.press("t5"), OK)
                self.assertEqual(self.captures(), [(1, "t1"), (2, "t5")])
                self.assertIsNone(self.events[-1]["note"])

    def test_the_first_capture_is_taken_with_a_note(self):
        self.feed(area("10:06:00", "FakePlace_A"), area("10:09:00", "HideoutX"))
        self.assertEqual(self.press("t1"), OK)
        self.assertEqual(self.captures(), [(1, "t1")])
        self.assertIn("판으로 세지 않는 지역(FakePlace_A)에 다녀온 뒤", self.events[-1]["note"])
        self.assertTrue(any("FakePlace_A" in line for line in self.world.logs))

    def test_home_town_and_places_inside_the_run_do_not_count(self):
        self.press("t1")
        self.feed(area("10:06:00", "G3_town"), area("10:07:00", "G_Endgame_Town"), area("10:08:00", "HideoutX"))
        self.assertEqual(self.press("t2"), OK)
        self.feed(area("10:10:00", "MapB", 2), area("10:11:00", "FakePlace_Boss"), area("10:12:00", "G3_10"),
                  area("10:15:00", "HideoutX"))         # 판이 이어지는 동안 들른 곳
        self.assertEqual(self.press("t3"), OK)
        self.assertEqual(self.press("t4"), OK)
        self.assertEqual(self.captures(), [(1, "t2"), (2, "t4")])

    def test_going_back_into_the_same_map_clears_it(self):
        self.press("t1")
        self.feed(area("10:06:00", "FakePlace_A"), area("10:09:00", "HideoutX"), area("10:10:00", "MapA"),
                  area("10:12:00", "HideoutX"))
        self.assertEqual(self.press("t2"), OK)
        self.assertEqual(self.captures(), [(1, "t1"), (1, "t2")])

    def test_old_lines_read_again_do_not_count(self):
        self.follower.feed_lines([area("10:06:00", "FakePlace_A"), area("10:09:00", "HideoutX")], live=False)
        self.assertIsNone(self.follower.away)


class ReplacedLog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "Client.txt")

    def write(self, data, mode="wb"):
        with open(self.path, mode) as f:
            f.write(data)

    def test_a_longer_new_file_is_read_from_the_start(self):
        def deleted():
            os.remove(self.path)

        def renamed():
            os.replace(self.path, self.path + ".old")
        for gone in (deleted, renamed):
            with self.subTest(gone.__name__):
                self.write(b"old one\nold tw")       # 끊긴 줄이 새 파일의 줄에 붙지 않아야 한다
                reader = follow(self.path, 0)
                self.assertEqual(next(reader), (["old one"], 8))
                gone()
                self.write(b"new one\nnew two\nnew three\n")
                self.assertEqual(next(reader), (["new one", "new two", "new three"], 26))
                self.write(b"new four\n", "ab")       # 이어 쓰기는 새 파일로 보지 않는다
                self.assertEqual(next(reader), (["new four"], 35))


class Popups(unittest.TestCase):
    def test_the_note_is_in_the_question(self):
        self.assertIn("가짜 알림", view.capture_popup(captured(note="가짜 알림")).lines)
        self.assertEqual(len(view.capture_popup(captured(note=None)).lines), 2)


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class NoteWindow(WindowBase):
    def test_the_note_shows_when_nothing_is_asked(self):
        self.ov.set_front(True)
        self.ov.event(captured(ask=False, note=None))
        self.assertIsNone(self.ov.popup_model)
        self.ov.event(captured(ask=False, note="가짜 알림"))
        self.assertEqual(self.ov.popup_model.lines, ["가짜 알림"])
        self.ov.event(captured(occupied=0, ask=False, note="가짜 알림"))
        self.assertEqual(self.ov.popup_model.lines, [view.EMPTY_CAPTURE + "\n" + "가짜 알림"])


# 다른 파일의 바탕 클래스는 여기서 다시 돌지 않게 한다
del FollowerBase, WindowBase, RewardsBase


if __name__ == "__main__":
    unittest.main()
