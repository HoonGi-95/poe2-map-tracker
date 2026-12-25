"""이번 리그 컨텐츠 지역(Conquerors…)이 맵과 똑같은 판인지(가짜 로그 줄, 저장소의 기본 설정)."""
import unittest

from test_islands import WAY, death
from test_mapnames import Base, area, scene
from tracker import deaths_report, options_report
from tracker.edits import Editor
from tracker.pricing import PriceBasis
from tracker.webdata import Builder

VILLAGE = "Conquerors_Picts_Village_Endgame"
STONE = dict(WAY, kind="waystone", mods=[{"text": "가짜 5%", "template": "가짜 #%", "values": [5]}])


class LeagueContent(Base):
    def setUp(self):
        super().setUp()
        self.bid, _ = self.store.start_recording("2099-01-02 09:00:00")
        self.store.set_master("doryani")
        self.store.register_waystone("가짜", STONE, "2099-01-02 09:30:00")

    def runs(self):
        return self.store.db.execute("SELECT area, status, CAST(seconds AS INTEGER), died, master FROM runs ORDER BY id").fetchall()

    def capture(self):
        rid, ended, _ = self.store.capture_target()
        cid = self.store.save_capture(rid, ended, None, ended, "x.png", {"x": 0, "y": 0, "pitch": 53, "cols": 12, "rows": 5}, 1)
        self.store.db.execute("UPDATE captures SET analyzed_at=taken_at, unknown=0 WHERE id=?", (cid,))
        self.store.db.commit()

    def test_same_as_a_map(self):
        self.feed(area("10:00:00", VILLAGE), scene("10:00:00", "(null)"), scene("10:00:01", "예시 마을"))
        self.assertTrue(self.follower.tracker.in_map and self.follower.in_waystone_map)
        self.assertIsNone(self.store.pending_waystone())                        # 등록한 경로석이 붙는다
        self.feed(area("10:03:30", "HideoutX"))
        self.assertEqual(self.runs(), [(VILLAGE, "completed", 210, 0, "doryani")])
        self.capture()
        self.feed(area("10:05:00", VILLAGE), death("10:06:00"), area("10:06:05", "HideoutX"))      # 재입장, 사망
        self.assertEqual(self.runs(), [(VILLAGE, "completed", 275, 1, "doryani")])
        # 통계: 이름은 로그에 적힌 것, 옵션 비교와 사망률에도 든다
        b = Builder(self.store.db, PriceBasis(), "Standard")
        summary, detail, _ = b.batch_files(b.batches()[0])
        self.assertEqual((summary["run_count"], summary["waystones"]["registered"], summary["died_count"]), (1, 1, 1))
        self.assertEqual(detail["runs"][0]["area_name"], "예시 마을")
        options = options_report.build(self.store.db, PriceBasis())["Standard"]
        self.assertEqual((options["all"]["runs"], [o["label"] for o in options["options"]]), (1, ["가짜 #%"]))
        deaths = deaths_report.build(self.store.db)["Standard"]
        self.assertEqual([(o["label"], o["runs"], o["died"]) for o in deaths["options"]], [("가짜 #%", 1, 1)])
        self.assertEqual(deaths["deaths"][0]["area_name"], "예시 마을")

    def test_without_a_capture_and_reading_again(self):
        lines = [area("10:00:00", VILLAGE), area("10:03:30", "HideoutX"), area("10:05:00", "MapA", 2), area("10:09:00", "HideoutX")]
        for _ in range(2):          # 다시 읽어도 늘지 않고, 캡처하지 않은 채 지나간 판은 빠진다
            self.feed(*lines, follower=self.new_follower())
            self.assertEqual([r[:3] for r in self.runs()], [(VILLAGE, "skipped", 210), ("MapA", "completed", 240)])

    def test_boss_areas_and_the_hub_are_not_runs(self):
        for n, name in enumerate(("ChayulaLeague_TowerBoss", "RitualLeagueBoss", "Abyss_Hub")):
            self.feed(area(f"10:0{n}:00", name), area(f"10:0{n}:30", "HideoutX"))
        self.assertEqual(self.runs(), [])
        self.assertIsNotNone(self.store.pending_waystone())

    def test_added_by_hand(self):
        self.store.close_batch("2099-01-02 12:00:00")
        rid = Editor(self.store.db, lambda: "2099-01-02 13:00:00").run_add(self.bid, "예시 마을", "2099-01-02 11:00", 210)["run"]
        self.assertEqual(self.store.db.execute("SELECT area, status FROM runs WHERE id=?", (rid,)).fetchone(), ("예시 마을", "completed"))


if __name__ == "__main__":
    unittest.main()
