"""로그에서 맵 이름을 읽어 판에 보이는지(가짜 로그 줄)."""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest

from tracker import __main__ as M
from tracker import overlay_view as view
from tracker import report
from tracker.edits import Editor
from tracker.pricing import PriceBasis
from tracker.store import Store
from tracker.webdata import Builder

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = "2099/01/02"      # 켠 시각보다 뒤(지금 시작한 판)


def area(t, name, seed=1):
    return f'{DAY} {t} 1 abc [DEBUG Client 1] Generating level 80 area "{name}" with seed {seed}'


def scene(t, name):
    return f"{DAY} {t} 1 abc [INFO Client 1] [SCENE] Set Source [{name}]"


class Base(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            self.cfg = json.load(f)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(os.path.join(self.tmp, "runs.sqlite"), "Standard")
        self.addCleanup(self.store.db.close)
        self.follower = self.new_follower()

    def new_follower(self):
        f = M.LogFollower(self.cfg, replay=False)
        f.store = self.store
        return f

    def feed(self, *lines, follower=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            (follower or self.follower).feed_lines(lines)
        return out.getvalue()

    def names(self):
        return dict(self.store.db.execute("SELECT area, name FROM area_names"))


class Read(Base):
    def test_name_after_null(self):
        self.feed(area("10:00:00", "MapA"), scene("10:00:00", "(null)"), scene("10:00:00", "가 맵"))
        self.assertEqual(self.names(), {"MapA": "가 맵"})

    def test_null_may_come_before_the_area_line(self):
        self.feed(scene("10:00:00", "(null)"), area("10:00:00", "MapA"), scene("10:00:00", "가 맵"))
        self.assertEqual(self.names(), {"MapA": "가 맵"})

    def test_only_the_first_name_counts(self):
        """맵 안에서 아틀라스를 열었다 닫거나 다른 구역에 들어가도 바뀌지 않는다."""
        self.feed(area("10:00:00", "MapA"), scene("10:00:00", "(null)"), scene("10:00:00", "가 맵"),
                  scene("10:01:00", "아틀라스"), scene("10:01:05", "(null)"), scene("10:01:05", "(unknown)"),
                  scene("10:02:00", "(null)"), scene("10:02:00", "다른 구역"))
        self.assertEqual(self.names(), {"MapA": "가 맵"})

    def test_unsure_is_left_unknown(self):
        for lines in ([scene("10:00:01", "아틀라스"), scene("10:00:02", "(null)"), scene("10:00:02", "가 맵")],   # (null) 없이
                      [scene("10:00:01", "(null)"), scene("10:00:01", "(unknown)"), scene("10:00:02", "가 맵")],
                      [scene("10:00:01", "(null)"), scene("10:00:01", "")],
                      [scene("10:00:01", "(null)"), area("10:00:05", "HideoutX"), scene("10:00:05", "은신처")],     # 이름 전에 나감
                      []):
            with self.subTest(lines=lines):
                self.feed(area("10:00:00", "MapA"), *lines, follower=self.new_follower())
                self.assertEqual(self.names(), {})

    def test_only_waystone_maps(self):
        excluded = self.cfg["excluded_area_prefixes"][0] if self.cfg.get("excluded_area_prefixes") else "G1_town"
        for name in ("HideoutX", "G1_town", excluded):
            self.feed(area("10:00:00", name), scene("10:00:00", "(null)"), scene("10:00:00", "이름"))
        self.assertEqual(self.names(), {})

    def test_chat_cannot_make_a_name(self):
        self.feed(area("10:00:00", "MapA"), scene("10:00:00", "(null)"),
                  f"{DAY} 10:00:00 1 abc [INFO Client 1] #아무개: [SCENE] Set Source [가짜]", scene("10:00:01", "가 맵"))
        self.assertEqual(self.names(), {"MapA": "가 맵"})

    def test_written_once_and_later_name_wins(self):
        enter = [area("10:00:00", "MapA"), scene("10:00:00", "(null)"), scene("10:00:00", "가 맵")]
        self.feed(*enter)
        before = self.store.db.total_changes
        self.follower.changed = False
        self.follower.learn(("MapA", "가 맵"))
        self.assertEqual((self.store.db.total_changes, self.follower.changed), (before, False))
        self.feed(area("11:00:00", "MapA", 2), scene("11:00:00", "(null)"), scene("11:00:00", "새 이름"))
        self.assertEqual(self.names(), {"MapA": "새 이름"})

    def test_name_lines_do_not_change_the_run(self):
        self.store.start_recording("2099-01-02 09:00:00")
        self.feed(area("10:00:00", "MapA"))
        run = self.follower.tracker.run
        at = run.changed_at
        self.feed(scene("10:05:00", "(null)"), scene("10:05:00", "가 맵"))
        self.assertEqual((run.changed_at, self.follower.tracker.last_ts), (at, at))


class Show(Base):
    def setUp(self):
        super().setUp()
        self.bid, _ = self.store.start_recording("2099-01-02 09:00:00")
        # MapA를 이름을 모르는 채 돌고(옛 판), 다음 판에서 이름을 알게 된다. MapB는 끝까지 모른다
        self.feed(area("10:00:00", "MapA", 1), area("10:05:00", "HideoutX"),
                  area("10:06:00", "MapB", 2), area("10:10:00", "HideoutX"))
        self.assertEqual(self.store.batch_runs(self.bid)[0]["area_name"], None)
        self.out = self.feed(area("10:11:00", "MapA", 3), scene("10:11:00", "(null)"), scene("10:11:00", "가 맵"),
                             area("10:15:00", "HideoutX"))

    def test_older_runs_of_the_same_map_get_the_name(self):
        self.assertEqual([(r["area"], r["area_name"]) for r in self.store.batch_runs(self.bid)],
                         [("MapA", "가 맵"), ("MapB", None), ("MapA", "가 맵")])
        self.assertIn("[맵 이름] MapA = 가 맵", self.out)
        self.assertIn("[완료] 가 맵", self.out)

    def test_overlay_text(self):
        self.assertEqual(view.map_name({"area": "MapA", "area_name": "가 맵"}), "가 맵")
        self.assertEqual(view.map_name({"area": "MapB", "area_name": None}), "MapB")
        last = self.store.batch_runs(self.bid)[-1]
        status = {"recording": True, "in_map": False, "last_run": last}
        self.assertIn("마지막 판(가 맵)", view.quit_question(status))
        status = {"recording": True, "in_map": True, "last_run": dict(last, status="active"), "keys": {"capture": "F3"}}
        self.assertEqual(view.now_box(status, 10)[1], "맵 안 · 가 맵")

    def test_skipped_run_is_not_told_again_when_its_name_is_learned(self):
        r = view.Reminders(10)
        base = {"recording": True, "batch_id": 1, "tablets": 1, "slots": 4, "runs": 0, "recorded": 2, "keys": {},
                "in_map": False, "waystone": None, "last_run": None, "masters": [], "master": None}
        r.update(dict(base, skipped=[(1, "MapA")]))
        told = r.update(dict(base, skipped=[(1, "가 맵"), (2, "MapB")]))
        self.assertEqual(told, ["판 2(MapB)은 캡처가 없어 통계에서 뺐습니다."])

    def test_stats_data_and_edits(self):
        self.store.db.execute("UPDATE batches SET closed_at='2099-01-02 12:00:00'")
        self.store.db.execute("UPDATE runs SET status='completed'")
        self.store.db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, ended_at, seconds, status, source)"
                              " VALUES (?, 'MapA', 0, 0, '2099-01-02 11:00:00', '2099-01-02 11:05:00', 300,"
                              " 'completed', 'manual')", (self.bid,))
        self.store.db.commit()
        builder = Builder(self.store.db, PriceBasis(), "Standard")
        resp = builder.batch_files({"id": self.bid, "league": "Standard", "started_at": "2099-01-02 09:00:00",
                                    "closed_at": "2099-01-02 12:00:00"})[1]
        got = [(r["area"], r["area_name"], r["source"]) for r in resp["runs"]]
        self.assertEqual(got, [("MapA", "가 맵", None), ("MapB", None, None), ("MapA", "가 맵", None),
                               ("MapA", None, "manual")])       # 손으로 추가한 판은 적은 그대로
        edits = Editor(self.store.db, lambda: "2099-01-02 13:00:00")
        edits.run_seconds(1, 200)
        edits.run_seconds(2, 200)
        texts = [t for (t,) in self.store.db.execute("SELECT summary FROM edits ORDER BY id")]
        self.assertIn("판 1(가 맵)", texts[0])
        self.assertIn("판 2(MapB)", texts[1])

    def test_report(self):
        self.store.db.execute("UPDATE runs SET status='completed'")
        self.store.db.execute("INSERT INTO captures (run_id, taken_at, image, grid, analyzed_at)"
                              " SELECT id, ended_at, '', '{}', ended_at FROM runs")
        rows = report.collect(self.store.db)["Standard"][0].runs
        self.assertEqual([r.area for r in rows], ["가 맵", "MapB", "가 맵"])


class OldDatabase(unittest.TestCase):
    def test_table_is_added(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "runs.sqlite")
        store = Store(path, "Standard")
        bid, _ = store.start_recording("2026-12-01 10:00:00")
        store.db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, status)"
                         " VALUES (?, 'MapA', 1, 80, '2026-12-01 10:01:00', 'completed')", (bid,))
        store.db.commit()
        store.db.execute("DROP TABLE area_names")
        store.db.close()
        db = sqlite3.connect(path)
        self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='area_names'").fetchone())
        db.close()
        store = Store(path, "Standard")
        self.addCleanup(store.db.close)
        self.assertEqual([(r["area"], r["area_name"]) for r in store.batch_runs(bid)], [("MapA", None)])
        self.assertTrue(store.learn_area_name("MapA", "가 맵"))
        self.assertEqual(store.batch_runs(bid)[0]["area_name"], "가 맵")


if __name__ == "__main__":
    unittest.main()
