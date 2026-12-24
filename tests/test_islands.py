"""대탐험 섬(ExpeditionLogBook_*)을 판으로 세는지, 판으로 세지 않는 지역을 알리는지(가짜 로그 줄, 저장소의 기본 설정)."""
import os
import tempfile
import unittest

from test_mapnames import DAY, Base, area
from tracker import __main__ as M
from tracker import overlay_view as view
from tracker import settings
from tracker.actions import Actions

ISLAND, OTHER = "ExpeditionLogBook_Atoll", "ExpeditionLogBook_Gully"
BOSS = "ExpeditionSubArea_FakeBoss"
WAY = {"tier": 15, "rarity_text": "희귀"}


def death(t):
    return f"{DAY} {t} 1 abc [INFO Client 1] : 테스트캐릭님이 사망했습니다."


class Island(Base):
    def setUp(self):
        super().setUp()
        self.bid, _ = self.store.start_recording("2099-01-02 09:00:00")
        self.notes = []
        self.follower.on_uncounted = lambda text, ids: self.notes.append((text, ids))

    def wait_waystone(self):
        self.store.register_waystone("가짜", WAY, "2099-01-02 09:30:00")

    def died(self):
        return [d for (d,) in self.store.db.execute("SELECT died FROM runs ORDER BY id")]

    def runs(self):
        return self.store.db.execute(
            "SELECT area, status, CAST(seconds AS INTEGER) FROM runs ORDER BY id").fetchall()

    def test_an_island_is_a_run_and_takes_the_waystone(self):
        self.wait_waystone()
        self.feed(area("10:00:00", ISLAND))
        self.assertTrue(self.follower.tracker.in_map and self.follower.in_waystone_map)
        self.assertIsNone(self.store.pending_waystone())
        self.feed(area("10:05:00", "HideoutX"))
        self.assertEqual(self.runs(), [(ISLAND, "completed", 300)])
        self.assertEqual(self.notes, [])

    def test_the_boss_area_inside_stays_in_the_run(self):
        self.wait_waystone()
        self.feed(area("10:00:00", ISLAND), area("10:03:00", BOSS), area("10:04:00", ISLAND))
        self.wait_waystone()        # 섬 안에서 다음 경로석을 미리 등록해 두어도 하위 지역은 알리지 않는다
        self.feed(area("10:05:00", BOSS), area("10:06:00", "HideoutX"))
        self.assertEqual(self.runs(), [(ISLAND, "completed", 360)])
        self.assertEqual(self.notes, [])

    def test_coming_back_to_the_same_island_continues(self):
        self.feed(area("10:00:00", ISLAND, 7), area("10:05:00", "HideoutX"), area("10:10:00", ISLAND, 7),
                  area("10:12:00", "HideoutX"), area("10:20:00", ISLAND, 8), area("10:21:00", "HideoutX"))
        self.assertEqual(self.runs()[-1], (ISLAND, "completed", 60))       # 시드가 다르면 다른 섬
        self.assertEqual(self.runs()[0][2], 420)
        self.assertEqual(len(self.runs()), 2)

    def test_dying_on_an_island(self):
        self.feed(area("10:00:00", ISLAND, 7), death("10:02:00"), area("10:02:10", "HideoutX"))
        self.assertEqual((self.runs(), self.died()), ([(ISLAND, "completed", 130)], [1]))
        self.feed(area("10:03:00", ISLAND, 7), area("10:04:00", "HideoutX"))
        self.assertEqual((self.runs(), self.died()), ([(ISLAND, "completed", 190)], [0]))
        self.feed(area("10:05:00", OTHER, 9), death("10:06:00"), area("10:06:10", "HideoutX"), area("10:07:00", "MapA"))
        self.assertEqual(([r[0] for r in self.runs()], self.died()), ([ISLAND, OTHER, "MapA"], [0, 1, 0]))     # 죽어서 끝난 섬도 남는다

    def test_uncounted_area_is_told_once_while_a_waystone_waits(self):
        self.feed(area("10:00:00", "FakePlace_A"))
        self.assertEqual(self.notes, [])            # 기다리는 경로석이 없다
        self.wait_waystone()
        self.feed(area("10:01:00", "HideoutX"), area("10:01:10", "G3_town"), area("10:02:00", "FakePlace_A"),
                  area("10:03:00", "HideoutX"), area("10:04:00", "FakePlace_A"))
        self.assertEqual(len(self.notes), 1)
        text, ids = self.notes[0]
        self.assertIn("이 지역(FakePlace_A)은 판으로 세지 않습니다. 등록한 경로석은 그대로 남아 있습니다.", text)
        self.assertEqual(ids, "지역 ID FakePlace_A · Lv80")
        self.assertIsNotNone(self.store.pending_waystone())
        self.feed(area("10:05:00", "FakePlace_B"))
        self.assertEqual(len(self.notes), 2)

    def test_the_endgame_town_is_a_town(self):
        """엔드게임 마을의 ID는 대문자다(G_Endgame_Town). 알리지 않고, 판이 이어지는 하위 지역으로도 보지 않는다."""
        self.wait_waystone()
        self.feed(area("10:00:00", "HideoutX"), area("10:01:00", "G3_town"), area("10:02:00", "G_Endgame_Town"))
        self.assertEqual((self.notes, self.follower.away), ([], None))
        for town in ("G3_town", "G_Endgame_Town"):
            self.feed(area("10:03:00", "MapA"), area("10:04:00", town))
            self.assertTrue(self.follower.tracker.in_map, town)     # 판 판정은 그대로다
            self.assertFalse(self.follower.in_waystone_map, town)
        self.feed(area("10:05:00", "MapA"), area("10:06:00", "HideoutX"))
        self.assertEqual(self.runs(), [("MapA", "completed", 180)])

    def test_uncounted_area_is_quiet_when_not_recording_or_replaying(self):
        self.wait_waystone()
        self.follower.feed_lines([area("10:01:00", "FakePlace_A")], live=False)
        self.store.close_batch("2099-01-02 10:02:00")
        self.feed(area("10:03:00", "FakePlace_A"))
        self.assertEqual(self.notes, [])

    def test_the_id_goes_to_the_log_only(self):
        logs, events = [], []
        actions = Actions(lambda: self.store, None, None, None, log=logs.append, on_event=events.append)
        actions.area_notice("이 지역(X)은 판으로 세지 않습니다. 등록한 경로석은 그대로 남아 있습니다.", "지역 ID X · Lv80")
        self.assertIn("지역 ID X · Lv80", logs[0])
        self.assertNotIn("지역 ID", view.user_notice(logs[0]))
        self.assertEqual(events[0]["type"], "area")


class AtHome(Base):
    def test_place_follows_the_area_lines(self):
        self.assertIsNone(self.follower.at_home)
        for name, home in (("HideoutX", True), ("MapA", False), ("HideoutX", True), (ISLAND, False), ("G3_town", False),
                           (BOSS, False), ("HideoutX", True)):
            self.feed(area("10:00:00", name))
            self.assertIs(self.follower.at_home, home, name)

    def test_the_last_area_is_read_once_from_the_end_of_the_log(self):
        path = os.path.join(self.tmp, "Client.txt")
        filler = "2099/01/02 10:00:00 1 abc [INFO Client 1] 가짜 줄\n"
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(area("10:00:00", "MapA") + "\n" + area("10:05:00", "HideoutX") + "\r\n" + filler * 50)
        size = os.path.getsize(path)
        parser = self.follower.parser
        self.assertEqual(M.last_area(path, size, parser), "HideoutX")
        self.assertIsNone(M.last_area(path, size, parser, limit=1000))      # 너무 오래전이면 모름
        self.assertIsNone(M.last_area(path + "x", 0, parser))

    def test_status_carries_the_place(self):
        actions = Actions(lambda: self.store, None, None, None)
        self.assertIsNone(actions.status()["at_home"])
        actions.at_home = lambda: self.follower.at_home
        self.feed(area("10:00:00", "HideoutX"))
        self.assertIs(actions.status()["at_home"], True)


class Override(unittest.TestCase):
    def test_own_prefixes_replace_the_default_list(self):
        """이 PC의 설정에 목록이 있으면 통째로 덮으므로 새 기본값(섬)이 들어가지 않는다."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("ExpeditionLogBook", settings.load(root, d)["map_area_prefixes"])
            settings.save(d, {"map_area_prefixes": ["Map"]})
            self.assertEqual(settings.load(root, d)["map_area_prefixes"], ["Map"])


if __name__ == "__main__":
    unittest.main()
