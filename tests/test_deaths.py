"""죽어서 끝난 판(runs.died): 옛 DB 옮기기, --replay, 통계, 사망 화면의 계산(deaths_report), 손으로 고치기. 옵션 문구는 지어낸 것이다."""
import json
import os
import sqlite3
import tempfile
import unittest

from tracker import deaths_report, options_report, report, webdata
from tracker.edits import EditError, Editor
from tracker.store import Store

from test_editserver import ServerBase

NOW = "2026-12-25 21:00:00"
GRID = '{"x": 0, "y": 0, "pitch": 53, "cols": 12, "rows": 5}'


def stone(*mods):
    return json.dumps({"kind": "waystone", "tier": 3, "rarity_text": "가짜", "mods": [
        {"text": t.replace("#", str(v)), "template": t, "values": [v]} for t, v in mods]}, ensure_ascii=False)


class Data(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:", "Standard")
        self.db = self.store.db
        self.addCleanup(self.db.close)
        self.db.execute("INSERT INTO batches (id, started_at, closed_at, league) VALUES (1, '2026-12-25 10:00:00', '2026-12-25 20:00:00', 'Standard')")
        self.n = 0

    def run_row(self, died, info=None, status="completed", capture=True, bid=1, seconds=100, deaths=0, rated=True, analyzed=True):
        self.n += 1
        t = f"2026-12-25 {10 + self.n // 60:02d}:{self.n % 60:02d}:00"
        rid = self.db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, ended_at, seconds, deaths, status, died, waystone_info, death_rated)"
                              " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (bid, "MapA", self.n, 80, t, t, seconds, deaths, status, died, info, 1 if rated else None)).lastrowid
        if capture:
            self.db.execute("INSERT INTO captures (run_id, run_ended_at, taken_at, image, grid, analyzed_at, unknown) VALUES (?,?,?,'',?,?,0)", (rid, t, t, GRID, t if analyzed else None))
        self.db.commit()
        return rid


class Report(Data):
    def test_rates(self):
        a, b = ("가 #%", 5), ("나 #", 1)
        for n in range(11):
            self.run_row(0, stone(a))
        self.run_row(1, stone(("가 #%", 9), b))
        lost = self.run_row(1, stone(a), "skipped", capture=False)      # 캡처하지 않은 사망 판도 센다
        self.run_row(1)                                                 # 경로석을 등록하지 않은 판
        self.run_row(None, stone(a), rated=False)                       # 이 기능 전의 판: 사망률에 넣지 않는다
        self.run_row(0, stone(a), "active", capture=False)              # 맵 안
        self.run_row(0, stone(a), "abandoned", capture=False)           # 끝을 모르는 판
        self.db.execute("INSERT INTO tablets (league, batch_id, registered_at, text, same_key, info) VALUES ('Standard', 1, '', '', '', ?)", (json.dumps({"name": "가짜 서판"}),))
        rep = deaths_report.build(self.db)["Standard"]
        self.assertEqual((rep["all"]["runs"], rep["all"]["died"], rep["old_runs"]), (14, 3, 1))
        self.assertEqual((rep["waystone"]["runs"], rep["no_waystone"]), (13, {"runs": 1, "died": 1, "revived": 0, "rate": 1.0, "few": True}))
        self.assertEqual([(o["label"], o["runs"], o["died"], o["few"], o["ranges"]) for o in rep["options"]],
                         [("가 #%", 13, 2, False, [[5, 9]]), ("나 #", 1, 1, True, [[1, 1]])])       # 판이 적은 것은 뒤로
        self.assertEqual([(d["state"], d["number"], bool(d["waystone_info"])) for d in rep["deaths"]],
                         [("counted", 14, False), ("skipped", 13, True), ("counted", 12, True)])
        self.assertEqual((rep["deaths"][1]["id"], rep["deaths"][1]["tablets"]), (lost, ["가짜 서판"]))
        self.assertEqual(rep["deaths"][1]["waystone_info"]["mods"], ["가 5%"])

    def test_deaths_from_before_are_listed_but_not_rated(self):
        self.run_row(1, stone(("가 #", 1)), rated=False)
        self.run_row(0, stone(("가 #", 2)), rated=False, deaths=1)
        rep = deaths_report.build(self.db)["Standard"]
        self.assertEqual((rep["all"]["runs"], rep["all"]["died"], rep["all"]["revived"], rep["old_runs"], rep["options"]), (0, 0, 0, 2, []))
        self.assertEqual([d["old"] for d in rep["deaths"]], [True])
        self.run_row(1)
        rep = deaths_report.build(self.db)["Standard"]
        self.assertEqual((rep["all"]["runs"], [d["old"] for d in rep["deaths"]]), (1, [False, True]))

    def test_revived_runs_are_counted_apart(self):
        a = ("가 #", 1)
        self.run_row(0, stone(a), deaths=2)
        self.run_row(0, stone(a))
        self.run_row(1, stone(a), deaths=2)
        self.run_row(0, deaths=1)
        rep = deaths_report.build(self.db)["Standard"]
        self.assertEqual([(o["runs"], o["died"], o["revived"]) for o in rep["options"]], [(3, 1, 1)])
        self.assertEqual((rep["all"]["revived"], rep["waystone"]["revived"], rep["no_waystone"]["revived"]), (2, 1, 1))

    def test_state_of_a_death(self):
        self.run_row(1)
        self.run_row(1, analyzed=False)
        self.run_row(1, capture=False)
        self.run_row(1, status="skipped", capture=False)
        self.assertEqual([d["state"] for d in deaths_report.build(self.db)["Standard"]["deaths"]], ["skipped", "pending", "unanalyzed", "counted"])

    def test_leagues_are_apart(self):
        self.db.execute("INSERT INTO batches (id, started_at, league) VALUES (2, '2026-12-25 21:00:00', NULL)")
        self.run_row(1)
        self.run_row(0, bid=2)
        got = deaths_report.build(self.db)
        self.assertEqual({k: (v["all"]["runs"], v["all"]["died"]) for k, v in got.items()}, {"Standard": (1, 1), "": (1, 0)})
        self.assertEqual(list(deaths_report.build(self.db, "")), [""])

    def test_same_option_twice_on_one_waystone_is_one_run(self):
        self.run_row(1, stone(("가 #", 1), ("가 #", 4)))
        self.assertEqual([(o["runs"], o["died"], o["ranges"]) for o in deaths_report.build(self.db)["Standard"]["options"]], [(1, 1, [[1, 4]])])


class Statistics(Data):
    def test_captured_deaths_count_and_are_marked(self):
        self.run_row(0)
        self.run_row(1, seconds=50)
        self.run_row(1, None, "skipped", capture=False)
        b = webdata.Builder(self.db, current_league="Standard")
        summary, detail, _ = b.batch_files(b.batches()[0])
        self.assertEqual((summary["run_count"], summary["died_count"], summary["skipped_count"], summary["seconds"]), (2, 1, 1, 150))
        self.assertEqual([r["died"] for r in detail["runs"]], [False, True, True])
        rows = report.collect(self.db)["Standard"][0]
        self.assertEqual([r.died for r in rows.counted], [False, True])
        self.assertEqual(options_report.build(self.db, report.PriceBasis(), 0.0)["Standard"]["all"]["runs"], 2)


class Editing(Data):
    def setUp(self):
        super().setUp()
        self.editor = Editor(self.db, lambda: NOW)

    def row(self, rid):
        return self.db.execute("SELECT died, source FROM runs WHERE id=?", (rid,)).fetchone()

    def test_mark_unmark_and_undo(self):
        for old, now in ((0, True), (1, False), (None, True)):
            rid = self.run_row(old)
            got = self.editor.run_died(rid, now)
            self.assertEqual(self.row(rid), (int(now), "edited"))
            self.assertIn("사망 표시", self.editor.list_edits()[0]["summary"])
            self.assertRaises(EditError, self.editor.run_died, rid, now)
            self.editor.undo(got["edit"])
            self.assertEqual(self.row(rid), (old, None))
        for bad in (None, 1, "true"):
            self.assertRaises(EditError, self.editor.run_died, rid, bad)

    def test_unmarked_death_is_not_a_revival(self):
        rid = self.run_row(1, deaths=1)
        got = self.editor.run_died(rid, False)
        self.assertEqual(deaths_report.build(self.db)["Standard"]["all"]["revived"], 0)
        self.editor.run_died(rid, True)
        self.assertEqual(self.db.execute("SELECT deaths FROM runs WHERE id=?", (rid,)).fetchone(), (1,))

    def test_old_runs_stay_out_of_the_rate(self):
        self.db.execute("UPDATE state SET value='2026-12-25 19:05:00' WHERE key='deaths_since'")
        self.editor.run_add(1, "가짜 맵", "2026-12-25 19:00", 60, True)
        self.editor.run_add(1, "가짜 맵", "2026-12-25 19:10", 60, True)
        self.editor.run_died(self.run_row(None, rated=False), True)
        rep = deaths_report.build(self.db)["Standard"]
        self.assertEqual((rep["all"]["runs"], rep["old_runs"], len(rep["deaths"])), (1, 2, 3))

    def test_added_run_and_deleted_run(self):
        died = self.editor.run_add(1, "가짜 맵", "2026-12-25 19:00", 60, True)["run"]
        alive = self.editor.run_add(1, "가짜 맵", "2026-12-25 19:10", 60)["run"]
        self.assertEqual((self.row(died)[0], self.row(alive)[0]), (1, 0))
        rid = self.run_row(1, stone(("가 #", 1)))
        got = self.editor.run_delete(rid)
        self.assertEqual(len(deaths_report.build(self.db)["Standard"]["deaths"]), 1)
        self.editor.undo(got["edit"])
        self.assertEqual(self.row(rid)[0], 1)


class OnTheServer(ServerBase):
    def test_edit_and_read(self):
        ids = [r[0] for r in self.server.site.db.execute("SELECT id FROM runs WHERE batch_id=1 AND status='completed'")]
        got = self.edit({"op": "run.died", "run": ids[0], "died": True})[1]
        self.assertEqual(self.get(f"/api/runs/{ids[0]}")[1]["run"]["died"], True)
        self.assertEqual(self.get("/api/batches/1")[1]["batch"]["died_count"], 1)
        status, rep = self.get("/api/deaths")
        self.assertEqual((status, [d["id"] for d in rep["deaths"]], rep["league"]), (200, [ids[0]], "Standard"))
        self.assertEqual(self.get("/api/deaths?league=none")[1]["deaths"], [])
        self.edit({"op": "undo", "edit": got["edit"]})
        self.assertEqual(self.get("/api/deaths")[1]["deaths"], [])


class OldFiles(unittest.TestCase):
    def test_old_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runs.sqlite")
            store = Store(path, "Standard")
            store.db.execute("ALTER TABLE runs DROP COLUMN died")
            store.db.execute("INSERT INTO batches (id, started_at, league) VALUES (1, '2026-12-01 10:00:00', 'Standard')")
            for rid, status in ((1, "completed"), (2, "died"), (3, "died"), (4, "skipped")):
                store.db.execute("INSERT INTO runs (id, batch_id, area, seed, level, started_at, status) VALUES (?, 1, 'MapA', ?, 80, '2026-12-01 10:00:00', ?)", (rid, rid, status))
            store.db.execute("INSERT INTO captures (run_id, taken_at, image, grid) VALUES (3, '', '', '{}')")
            store.db.commit()
            store.db.close()
            for _ in range(2):      # 두 번 열어도 같다
                db = Store(path, "Standard").db
                self.assertEqual(db.execute("SELECT id, status, died FROM runs ORDER BY id").fetchall(),
                                 [(1, "completed", None), (2, "skipped", 1), (3, "completed", 1), (4, "skipped", None)])
                rep = deaths_report.build(db)["Standard"]
                self.assertEqual((rep["all"]["runs"], rep["old_runs"], [d["old"] for d in rep["deaths"]]), (0, 4, [True, True]))
                db.close()
            db = Store(path, "Standard").db         # 그 뒤에 예전 버전이 또 남긴 줄도 다음에 열 때 옮긴다
            db.execute("INSERT INTO runs (id, batch_id, area, seed, level, started_at, status) VALUES (5, 1, 'MapA', 5, 80, '2099-12-01 10:00:00', 'died')")
            db.commit()
            db.close()
            db = Store(path, "Standard").db
            self.assertEqual(db.execute("SELECT status, died, death_rated FROM runs WHERE id=5").fetchone(), ("skipped", 1, None))
            self.assertIn("runs_left_died", str(db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM runs WHERE status = 'died' LIMIT 1").fetchall()))
            db.close()


class Replay(unittest.TestCase):
    def test_restored_death_is_a_run_without_a_capture(self):
        from test_runs import area, death
        from test_runs import session, recording
        log = [area("20:00:00", "MapX", 1), area("20:03:00", "HideoutTwisted", 1), area("20:04:00", "MapY", 2), death("20:05:00"),
               area("20:05:05", "HideoutTwisted", 1), area("20:06:00", "MapZ", 3), area("20:08:00", "HideoutTwisted", 1)]
        for closed in (False, True):
            store = recording()
            session(store, log)
            store.db.execute("DELETE FROM runs WHERE area='MapY'")          # 예전 버전이 지운 판
            store.db.execute("UPDATE runs SET status='completed', died=NULL, death_rated=NULL")
            store.db.execute("INSERT INTO captures (run_id, run_ended_at, taken_at, image, grid) SELECT id, ended_at, ended_at, '', '{}' FROM runs")
            store.db.execute("UPDATE state SET value='2099-01-01 00:00:00' WHERE key='deaths_since'")
            if closed:
                store.db.execute("UPDATE batches SET closed_at='2026-12-31 00:00:00'")
            store.db.commit()
            for _ in range(2):
                session(store, log)
                self.assertEqual(store.db.execute("SELECT area, status, died, death_rated FROM runs ORDER BY started_at").fetchall(),
                                 [("MapX", "completed", 0, None), ("MapY", "skipped", 1, None), ("MapZ", "completed", 0, None)])

    def test_twice_and_hand_edits(self):
        from test_runs import area, death
        from test_runs import session, recording
        log = [area("20:00:00", "MapY", 2), death("20:01:00"), area("20:01:05", "HideoutTwisted", 1),
               area("20:02:00", "MapZ", 3), area("20:04:00", "HideoutTwisted", 1)]
        store = recording()
        want = [("MapY", 1), ("MapZ", 0)]
        for _ in range(2):
            session(store, log)
            self.assertEqual(store.db.execute("SELECT area, died FROM runs ORDER BY id").fetchall(), want)
        store.db.execute("UPDATE runs SET died=NULL")           # 옛 판도 로그를 다시 읽으면 안다
        session(store, log)
        self.assertEqual(store.db.execute("SELECT area, died FROM runs ORDER BY id").fetchall(), want)
        store.db.execute("UPDATE runs SET died=0, source='edited' WHERE area='MapY'")       # 손으로 지운 표시는 그대로
        session(store, log)
        self.assertEqual(store.db.execute("SELECT died FROM runs ORDER BY id").fetchall(), [(0,), (0,)])


if __name__ == "__main__":
    unittest.main()
