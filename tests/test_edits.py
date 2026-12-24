"""통계 화면에서 기록 고치기(tracker/edits.py). 사용자의 data/가 아니라 메모리 DB와 가짜 기록으로 시험한다."""
import json
import os
import sqlite3
import tempfile
import unittest

from tracker import itemtext, report
from tracker.edits import EditError, Editor
from tracker.store import Store

from test_register import LABELS, MAGIC_WAY, RITUAL_TAB
from test_rewards import Game, analyze
from test_webdata import CELLS, Base

ITEMS = [{"id": "chaos", "category": "Currency", "ko": "카오스 오브", "en": "Chaos Orb"},
         {"id": "exalted", "category": "Currency", "ko": "엑잘티드 오브", "en": "Exalted Orb"},
         {"id": "divine", "category": "Currency", "ko": "디바인 오브", "en": "Divine Orb"}]


def parse_tablet(text):
    return itemtext.parse(text, LABELS), itemtext.same_key(text, LABELS)


class EditBase(Base):
    def setUp(self):
        super().setUp()
        self.clock = iter(f"2026-12-10 10:{m:02d}:00" for m in range(60))
        self.ed = Editor(self.store.db, lambda: next(self.clock), items=lambda: ITEMS, parse_tablet=parse_tablet)
        self.run1, self.run2 = [r for (r,) in self.store.db.execute(
            "SELECT id FROM runs WHERE batch_id=1 ORDER BY id")]
        self.open_run = self.store.db.execute("SELECT id FROM runs WHERE batch_id=2 ORDER BY id").fetchone()[0]

    def batch(self, bid=1):
        return self.build()["batch"][str(bid)]["batch"]

    def rewards(self, run_id):
        return self.store.db.execute(
            "SELECT w.item_id, w.count, w.source FROM rewards w JOIN captures c ON c.id = w.capture_id"
            " WHERE c.run_id=? ORDER BY w.row, w.col, w.id", (run_id,)).fetchall()

    def reward_id(self, run_id, item_id):
        return self.store.db.execute(
            "SELECT w.id FROM rewards w JOIN captures c ON c.id = w.capture_id WHERE c.run_id=? AND w.item_id IS ?",
            (run_id, item_id)).fetchone()[0]


class Migration(unittest.TestCase):
    def test_old_db_gets_edit_tables_and_source_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runs.sqlite")
            db = sqlite3.connect(path)
            db.executescript(
                "CREATE TABLE batches (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, tablets TEXT);"
                "CREATE TABLE runs (id INTEGER PRIMARY KEY, batch_id INTEGER, area TEXT, seed INTEGER, level INTEGER,"
                " started_at TEXT, ended_at TEXT, seconds REAL, deaths INTEGER, status TEXT);"
                "CREATE TABLE captures (id INTEGER PRIMARY KEY, run_id INTEGER, taken_at TEXT, image TEXT, grid TEXT,"
                " occupied INTEGER, analyzed_at TEXT, unknown INTEGER);"
                "CREATE TABLE rewards (id INTEGER PRIMARY KEY, capture_id INTEGER, row INTEGER, col INTEGER,"
                " dx INTEGER, dy INTEGER, item_id TEXT, category TEXT, name TEXT, count INTEGER, guess TEXT);"
                "INSERT INTO batches (id, started_at) VALUES (1, '2026-12-01 10:00:00');")
            db.commit()
            db.close()
            store = Store(path, "Standard")
            try:
                cols = lambda t: {r[1] for r in store.db.execute(f"PRAGMA table_info({t})")}
                for table in ("batches", "runs", "captures", "rewards"):
                    self.assertIn("source", cols(table), table)
                self.assertTrue({"op", "target", "before", "after", "undone_at"} <= cols("edits"))
                self.assertTrue({"edit_id", "kind", "row_id", "ident", "data"} <= cols("trash"))
                self.assertEqual(store.db.execute("SELECT source, name FROM batches").fetchone(), (None, None))
            finally:
                store.db.close()
            Store(path, "Standard").db.close()      # 두 번 열어도 된다


class Names(EditBase):
    def test_name_change_clear_and_undo(self):
        self.assertIsNone(self.batch()["name"])
        first = self.ed.batch_name(1, "  환영 셋 ")
        self.assertEqual((first["batches"], self.batch()["name"], self.batch()["source"]), ([1], "환영 셋", None))
        self.assertEqual(self.ed.list_edits()[0]["summary"], "묶음 1 이름 없음 → '환영 셋'")
        second = self.ed.batch_name(1, "둘째")
        with self.assertRaises(EditError):
            self.ed.undo(first["edit"])             # 나중 편집부터
        self.ed.undo(second["edit"])
        self.assertEqual(self.batch()["name"], "환영 셋")
        cleared = self.ed.batch_name(1, "   ")
        self.assertIsNone(self.batch()["name"])
        self.ed.undo(cleared["edit"])
        self.ed.undo(first["edit"])
        self.assertIsNone(self.batch()["name"])

    def test_open_batch_and_same_names_are_fine(self):
        self.ed.batch_name(1, "같은 이름")
        self.ed.batch_name(2, "같은 이름")          # 묶음 2는 기록 중
        self.assertEqual((self.batch(2)["status"], self.batch(2)["name"]), ("open", "같은 이름"))
        self.assertEqual(self.store.batch_name(2), "같은 이름")

    def test_bad_names(self):
        self.ed.batch_name(1, "가" * 40)
        for bad in ("가" * 41, "두\n줄", "두\r줄", "탭\t뒤", "줄\u2028뒤", "\u202e뒤집힘", "\u200b", "\u200e\u200f", "\u061c", "\u2060", "\ufeff", "가\u200b나",
                    "\U0001f468\u200d\U0001f469", "\u3164", "\u115f \u1160", "\u2800", "\ufe0f", "\u0301", "\ud800", 7, ["가"], "가" * 40, " " + "가" * 40):
            with self.assertRaises(EditError, msg=repr(bad)):
                self.ed.batch_name(1, bad)
        with self.assertRaises(EditError):
            self.ed.batch_name(99, "없는 묶음")
        self.assertEqual(self.batch()["name"], "가" * 40)

    def test_ordinary_names_are_kept(self):
        for name in ("환영 셋", "Ritual x3 (T16)", "7", "★ 1/2 · 50% #3", "가\u3000나", "\u1112\u1161\u11ab", "e\u0301", "\U0001f525",
                     "\u2764\ufe0f", "\U0001f44d\U0001f3fd", "\U0001f1f0\U0001f1f7", "1\ufe0f\u20e3"):
            self.ed.batch_name(1, name)
            self.assertEqual(self.batch()["name"], name)

    def test_deleted_batch_keeps_its_name(self):
        named = self.ed.batch_name(1, "돌아올 이름")["edit"]
        res = self.ed.batch_delete(1)
        self.assertIn("묶음 1('돌아올 이름') 삭제", self.ed.list_edits()[0]["summary"])
        with self.assertRaises(EditError):
            self.ed.undo(named)
        self.ed.undo(res["edit"])
        self.assertEqual(self.batch()["name"], "돌아올 이름")

    def test_name_in_the_text_report(self):
        self.assertNotIn("이름:", report.text(report.collect(self.store.db, self.basis), self.basis))
        self.ed.batch_name(1, "글로 본 이름")
        self.assertIn("      이름: 글로 본 이름", report.text(report.collect(self.store.db, self.basis), self.basis))


class Runs(EditBase):
    def test_delete_and_undo_run(self):
        before = self.batch()
        res = self.ed.run_delete(self.run1)
        self.assertEqual(res["batches"], [1])
        after = self.batch()
        self.assertEqual((after["run_count"], after["seconds"], after["divine"]), (0, 0, 0))
        self.assertEqual(self.rewards(self.run1), [])
        self.assertEqual(report.collect(self.store.db, self.basis)["Standard"][0].counted, [])
        edit, = self.ed.list_edits()
        self.assertEqual((edit["op"], edit["target"], edit["undone_at"]), ("run.delete", f"run:{self.run1}", None))
        self.ed.undo(res["edit"])
        restored = self.batch()
        self.assertEqual((restored["run_count"], restored["seconds"]), (before["run_count"], before["seconds"]))
        self.assertAlmostEqual(restored["divine"], before["divine"])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM trash").fetchone()[0], 0)
        self.assertIsNotNone(self.ed.list_edits()[0]["undone_at"])
        with self.assertRaises(EditError):
            self.ed.undo(res["edit"])           # 두 번 되돌리지 않는다

    def test_log_names_runs_the_way_the_screen_does(self):
        """편집 기록은 판의 DB 번호가 아니라 묶음 안의 순번과 맵 이름으로 보인다. 순번은 볼 때의 것이다."""
        first = lambda: self.ed.list_edits()[0]["summary"]
        numbers = {r["id"]: r["number"] for r in self.build()["batch"]["1"]["runs"]}
        res = self.ed.run_seconds(self.run2, 600)
        stored, = self.store.db.execute("SELECT summary FROM edits").fetchone()
        self.assertTrue(stored.startswith(f"판 {self.run2}("), stored)
        self.assertTrue(first().startswith(f"묶음 1의 {numbers[self.run2]}번째 판("), first())
        self.assertIn(" 맵 안 시간 ", first())
        self.assertIn("되돌렸습니다: 묶음 1의 ", self.ed.undo(res["edit"])["message"])
        self.ed.reward_add(self.run1, ITEMS[0]["category"], ITEMS[0]["id"], 2)
        self.assertRegex(first(), rf"^묶음 1의 {numbers[self.run1]}번째 판\(.+\)에 ")
        self.ed.run_delete(self.run1)       # 앞 판을 지우면 순번이 당겨진다
        self.assertIn(f"묶음 1의 {numbers[self.run2] - 1}번째 판(", self.ed.list_edits()[2]["summary"])
        self.assertRegex(self.ed.list_edits()[1]["summary"], r"^지운 판\(.+, \d\d-\d\d \d\d:\d\d 시작\)에 ")
        self.assertEqual(self.ed.readable("묶음 1 단계 초반 → 후반"), "묶음 1 단계 초반 → 후반")
        self.assertEqual(self.ed.readable("판 999(가 (나) 맵) 대가 모름 → 힐다"), "지운 판(가 (나) 맵) 대가 모름 → 힐다")

    def test_deleted_run_is_not_revived_by_replay(self):
        self.ed.run_delete(self.run1)
        Game(self.store).run("20:00:00", "20:30:00", "MapCrypt", 1)      # --replay처럼 같은 로그를 다시 읽는다
        self.assertIsNone(self.store.db.execute("SELECT id FROM runs WHERE id=?", (self.run1,)).fetchone())
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM runs WHERE batch_id=1").fetchone()[0], 1)

    def test_seconds_edit_is_kept_on_replay(self):
        res = self.ed.run_seconds(self.run1, 600)
        self.assertEqual(self.batch()["seconds"], 600)
        Game(self.store).run("20:00:00", "20:30:00", "MapCrypt", 1)
        self.assertEqual(self.store.db.execute("SELECT seconds, source FROM runs WHERE id=?", (self.run1,)).fetchone(),
                         (600.0, "edited"))
        run = self.build()["run"][str(self.run1)]["run"]
        self.assertEqual(run["source"], "edited")
        self.ed.undo(res["edit"])
        self.assertEqual(self.store.db.execute("SELECT seconds, source FROM runs WHERE id=?", (self.run1,)).fetchone(),
                         (1800.0, None))

    def test_open_batch_and_active_runs_are_refused(self):
        for call in (lambda: self.ed.run_delete(self.open_run), lambda: self.ed.run_seconds(self.open_run, 10),
                     lambda: self.ed.batch_delete(2), lambda: self.ed.run_add(2, "MapX", "2026-12-09 21:30", 60),
                     lambda: self.ed.run_move(self.run1, 2)):
            with self.assertRaises(EditError) as err:
                call()
            self.assertIn("진행 중", str(err.exception))
        self.assertEqual(self.ed.list_edits(), [])

    def test_add_run_counts_with_its_rewards(self):
        res = self.ed.run_add(1, "MapHand", "2026-12-09 20:35", 300)
        rid = res["run"]
        b = self.batch()
        self.assertEqual((b["run_count"], b["seconds"]), (2, 2100))       # 이미지 없는 보상 자리: 분석한 것으로 센다
        run = self.build()["run"][str(rid)]
        self.assertEqual((run["run"]["source"], run["run"]["captures"], run["captures"]), ("manual", 0, []))
        analyzable = {cid for cid, _, _ in self.store.captures(only_new=False)}
        manual = {cid for (cid,) in self.store.db.execute("SELECT id FROM captures WHERE run_id=?", (rid,))}
        self.assertFalse(analyzable & manual)       # 손으로 추가한 판의 보상 자리는 분석하지 않는다
        self.ed.reward_add(rid, "Currency", "divine", 2)
        self.assertAlmostEqual(self.batch()["divine"], 3 * 0.2 + 100 * 0.01)      # divine 시세는 없다
        self.assertEqual(self.rewards(rid), [("divine", 2, "manual")])
        for bad in (("", "2026-12-09 20:35", 300), ("MapX", "어제", 300), ("MapX", "2026-12-09 20:35", 0),
                    ("MapX", "2026-02-30 10:00", 60)):
            with self.assertRaises(EditError):
                self.ed.run_add(1, *bad)

    def test_move_run_between_closed_batches_of_one_league(self):
        res = self.ed.batch_add("Standard", "2026-12-09 18:00", "2026-12-09 19:00")
        new = res["batch"]
        self.assertEqual(self.batch(new)["source"], "manual")
        self.ed.run_move(self.run1, new)
        self.assertEqual((self.batch(1)["run_count"], self.batch(new)["run_count"]), (0, 1))
        with self.assertRaises(EditError):
            self.ed.batch_add("Standard", "2026-12-09 20:00", "2026-12-09 20:10")     # 묶음 1과 겹친다
        with self.assertRaises(EditError):
            self.ed.batch_add("Standard", "2026-12-09 22:00", "2026-12-09 23:00")     # 기록 중인 묶음 2와 겹친다
        other = self.ed.batch_add("Hardcore", "2026-12-09 20:00", "2026-12-09 20:10")["batch"]
        with self.assertRaises(EditError):
            self.ed.run_move(self.run1, other)        # 리그가 다르다
        with self.assertRaises(EditError):
            self.ed.undo(res["edit"])                 # 판이 든 묶음은 추가를 되돌리지 않는다


class Rewards(EditBase):
    def test_add_count_item_delete_and_undo(self):
        self.ed.reward_add(self.run1, "Currency", "chaos", 2)
        self.ed.reward_count(self.reward_id(self.run1, "exalted"), 50)
        unknown = self.reward_id(self.run1, None)
        self.ed.reward_item(unknown, "Currency", "chaos", 4)
        b = self.batch()
        self.assertEqual(b["unknown_cells"], 0)
        self.assertAlmostEqual(b["divine"], (3 + 4 + 2) * 0.2 + 50 * 0.01)
        res = self.ed.reward_delete(self.reward_id(self.run1, "exalted"))
        self.assertAlmostEqual(self.batch()["divine"], 9 * 0.2)
        self.ed.undo(res["edit"])
        self.assertAlmostEqual(self.batch()["divine"], 9 * 0.2 + 50 * 0.01)
        self.assertEqual(sorted(self.rewards(self.run1), key=str),
                         sorted([("chaos", 3, None), ("exalted", 50, "edited"), ("chaos", 4, "edited"),
                                 ("chaos", 2, "manual")], key=str))
        totals = report.collect(self.store.db, self.basis)["Standard"][0]
        self.assertAlmostEqual(totals.divine, self.batch()["divine"])

    def test_reanalysis_keeps_hand_edits(self):
        self.ed.reward_add(self.run1, "Currency", "divine", 1)
        self.ed.reward_count(self.reward_id(self.run1, "exalted"), 50)
        self.ed.reward_delete(self.reward_id(self.run1, "chaos"))
        self.ed.reward_item(self.reward_id(self.run1, None), "Currency", "chaos", 7)
        analyze(self.store, CELLS, only_new=False)         # stats --reanalyze
        self.assertEqual(sorted(self.rewards(self.run1), key=str),
                         sorted([("exalted", 50, "edited"), ("chaos", 7, "edited"), ("divine", 1, "manual")], key=str))
        cap = self.store.db.execute("SELECT unknown FROM captures WHERE run_id=?", (self.run1,)).fetchone()[0]
        self.assertEqual(cap, 0)

    def test_only_price_items(self):
        for args in (("Currency", "gold"), ("Fragments", "chaos"), ("", "")):
            with self.assertRaises(EditError):
                self.ed.reward_add(self.run1, *args, 1)
        for bad in (0, -1, "x", 10 ** 9, True):
            with self.assertRaises(EditError):
                self.ed.reward_add(self.run1, "Currency", "chaos", bad)
        with self.assertRaises(EditError):
            self.ed.reward_add(self.run2, "Currency", "chaos", 1)      # 캡처가 없어 뺀 판
        self.assertEqual([i["id"] for i in self.ed.search_items("오브")], ["chaos", "exalted", "divine"])
        self.assertEqual([i["id"] for i in self.ed.search_items("chaos")], ["chaos"])
        self.assertEqual(self.ed.search_items(" "), [])
        no_data = Editor(self.store.db, lambda: "t", items=None)
        with self.assertRaises(EditError):
            no_data.search_items("x")

    def test_undo_order_for_two_changes(self):
        wid = self.reward_id(self.run1, "exalted")
        first = self.ed.reward_count(wid, 50)["edit"]
        second = self.ed.reward_count(wid, 60)["edit"]
        with self.assertRaises(EditError):
            self.ed.undo(first)
        self.ed.undo(second)
        self.ed.undo(first)
        self.assertEqual(self.store.db.execute("SELECT count, source FROM rewards WHERE id=?", (wid,)).fetchone(),
                         (100, None))
        with self.assertRaises(EditError):
            self.ed.reward_count(wid, 100)           # 바뀐 것이 없다


class Batches(EditBase):
    def test_delete_batch_and_undo(self):
        self.ed.tablet_attach(1, text=RITUAL_TAB)
        res = self.ed.batch_delete(1)
        self.assertEqual([b["id"] for b in self.build()["batches"]["Standard"]["batches"]], [2])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM tablets").fetchone()[0], 0)
        self.ed.undo(res["edit"])
        b = self.batch(1)
        self.assertEqual((b["run_count"], b["skipped_count"], len(b["tablet_list"])), (1, 1, 1))
        self.assertEqual(len(self.rewards(self.run1)), 3)

    def test_tablets_attach_detach(self):
        self.ed.tablet_attach(1, text=RITUAL_TAB)
        t, = self.batch()["tablet_list"]
        self.assertIsNotNone(t["id"])
        self.ed.tablet_attach(1, tablet_id=t["id"])                 # 등록한 서판을 다시 고르기
        self.assertEqual(len(self.batch()["tablet_list"]), 2)
        with self.assertRaises(EditError):
            self.ed.tablet_attach(1, text=MAGIC_WAY)                # 경로석은 서판이 아니다
        with self.assertRaises(EditError):
            self.ed.tablet_attach(1, text="")
        self.ed.tablet_attach(1, tablet_id=t["id"])
        with self.assertRaises(EditError):
            self.ed.tablet_attach(1, tablet_id=t["id"])             # 칸(3장)이 찼다
        det = self.ed.tablet_detach(t["id"])
        self.assertEqual(len(self.batch()["tablet_list"]), 2)
        self.ed.undo(det["edit"])
        self.assertEqual(len(self.batch()["tablet_list"]), 3)
        info = json.loads(self.store.db.execute("SELECT info FROM tablets WHERE id=?", (t["id"],)).fetchone()[0])
        self.assertEqual(info["kind"], "tablet")


if __name__ == "__main__":
    unittest.main()
