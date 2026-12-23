"""묶음의 단계(초반·후반)는 2026-12-23에 뺐다(사용자 결정, docs/decisions.md). 단계를 적던 때의 기록이 그대로 열리고,
그 값과 단계 편집 기록이 남아 있어도 통계·편집·되돌리기가 깨지지 않으며, 남은 값은 지우지도 바꾸지도 않는다.
사용자의 기록이 아니라 메모리 DB와 가짜 기록으로 시험한다."""
import json
import os
import sqlite3
import tempfile
import unittest

from tracker import options_report
from tracker.edits import EditError, Editor
from tracker.store import Store

import options_fixture as fx
from test_editserver import ServerBase
from test_register import Base as ActionsBase
from test_webdata import Base as WebBase

LOG = ("INSERT INTO edits (at, op, league, target, summary, before, after) VALUES"
       " ('2026-12-12 10:00:00', 'batch.phase', 'Standard', 'batch:1', '묶음 1 단계 초반 → 후반', ?, ?)")


def leave_old_phase(db):
    """단계가 있던 판의 프로그램이 남긴 것: 묶음 1을 통계 화면에서 후반으로 고친 기록과 지금 단계. 편집 번호를 돌려준다."""
    db.execute("UPDATE batches SET phase='late' WHERE id=1")
    db.execute("INSERT INTO state (key, value) VALUES ('phase:Standard', 'late')")
    eid = db.execute(LOG, (json.dumps({"phase": None}), json.dumps({"phase": "late"}))).lastrowid
    db.commit()
    return eid


def phases(db):
    return dict(db.execute("SELECT id, phase FROM batches"))


class Recording(ActionsBase):
    def test_new_batch_has_no_phase(self):
        """지금 단계가 '후반'으로 남아 있던 기록에서 새 묶음을 열어도 단계를 적지 않는다."""
        leave_old_phase(self.store.db)
        self.toggle("2026-12-09 10:00:00")                  # 끔
        self.toggle("2026-12-09 10:01:00")                  # 묶음 2
        self.assertEqual(phases(self.store.db), {1: "late", 2: None})
        self.assertEqual(self.logs[-1], "기록 시작 · 묶음 2 (서판 0장)")
        self.assertFalse({"phase", "batch_phase"} & set(self.actions.status()))
        self.assertEqual(self.store.db.execute("SELECT value FROM state WHERE key='phase:Standard'").fetchone(), ("late",))


class OldDatabase(unittest.TestCase):
    def test_opens_and_keeps_the_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runs.sqlite")
            for columns, value in (("", None), (", phase TEXT", "late")):    # 단계가 생기기 전, 단계를 적던 때
                with self.subTest(columns=columns):
                    db = sqlite3.connect(path)
                    db.executescript("DROP TABLE IF EXISTS batches; CREATE TABLE batches"
                                     f" (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, tablets TEXT{columns});"
                                     "INSERT INTO batches (id, started_at) VALUES (1, '2026-12-01 10:00:00');")
                    if value:
                        db.execute("UPDATE batches SET phase=?", (value,))
                    db.commit()
                    db.close()
                    store = Store(path, "Standard")
                    try:
                        self.assertEqual(phases(store.db), {1: value})
                    finally:
                        store.db.close()


class OldEdits(WebBase):
    """WebBase: 묶음 1(닫힘), 묶음 2(기록 중)."""

    def setUp(self):
        super().setUp()
        self.clock = iter(f"2026-12-23 10:{m:02d}:00" for m in range(60))
        self.old = leave_old_phase(self.store.db)
        self.ed = Editor(self.store.db, lambda: next(self.clock), items=lambda: [], parse_tablet=lambda t: (None, None))

    def test_statistics_do_not_show_it(self):
        self.assertNotIn("phase", json.dumps(self.build()))

    def test_undo_of_a_phase_edit_changes_nothing(self):
        with self.assertRaisesRegex(EditError, "이제 쓰지 않아"):
            self.ed.undo(self.old)
        self.assertEqual(phases(self.store.db)[1], "late")
        edit, = self.ed.list_edits()
        self.assertEqual((edit["op"], edit["summary"], edit["undone_at"]), ("batch.phase", "묶음 1 단계 초반 → 후반", None))

    def test_other_edits_around_it_still_undo(self):
        """단계 편집이 되돌려지지 않아도 그 앞뒤의 다른 편집은 되돌아간다. 지운 묶음은 단계 값까지 그대로 돌아온다."""
        rid = self.store.db.execute("SELECT id FROM runs WHERE batch_id=1 AND status='completed'").fetchone()[0]
        seconds = self.store.db.execute("SELECT seconds FROM runs WHERE id=?", (rid,)).fetchone()[0]
        changed = self.ed.run_seconds(rid, 600)["edit"]
        deleted = self.ed.batch_delete(1)["edit"]
        self.ed.undo(deleted)
        self.assertEqual(phases(self.store.db)[1], "late")
        self.ed.undo(changed)
        self.assertEqual(self.store.db.execute("SELECT seconds FROM runs WHERE id=?", (rid,)).fetchone()[0], seconds)


class Options(unittest.TestCase):
    def test_all_batches_count_whatever_the_old_phase(self):
        """옵션 분석(판당 시간·판당 가치 포함)은 남은 단계 값과 상관없이 모든 묶음으로 낸다."""
        store = Store(":memory:", "Standard")
        fx.synthetic(store.db, batches=8, runs_per_batch=10)
        before = options_report.build(store.db, fx.basis())
        store.db.execute("UPDATE batches SET phase=CASE WHEN id > 4 THEN 'late' ELSE 'early' END")
        self.assertEqual(options_report.build(store.db, fx.basis()), before)
        rep = before["Standard"]
        self.assertEqual(rep["all"]["batches"], 8)
        self.assertFalse({"phase", "phase_batches"} & set(rep))
        for o in rep["options"]:
            self.assertIn("diff", o["per_run_seconds"])
            self.assertIn("diff", o["per_run_divine"])


class EditServer(ServerBase):
    def setUp(self):
        super().setUp()
        self.old = leave_old_phase(self.db)

    def test_requests(self):
        whole = self.get("/api/options?league=Standard")
        self.assertEqual(whole[0], 200)
        self.assertEqual(self.get("/api/options?league=Standard&phase=late"), whole)       # 옛 주소의 단계는 보지 않는다
        self.assertEqual(self.edit({"op": "batch.phase", "batch": 1, "phase": "early"})[0], 400)
        self.assertEqual(self.get("/api/edits")[1]["edits"][0]["op"], "batch.phase")
        status, res = self.edit({"op": "undo", "edit": self.old})
        self.assertEqual(status, 409, res)
        self.assertEqual(phases(self.db)[1], "late")
        self.assertEqual(self.get("/api/batches/1")[0], 200)

    def test_options_are_kept_until_an_edit(self):
        site = self.server.site
        self.get("/api/options?league=Standard")
        kept = site._options
        self.get("/api/options?league=Standard")
        self.assertIs(site._options, kept)
        rid = self.get("/api/batches/1")[1]["runs"][0]["id"]
        self.assertEqual(self.edit({"op": "run.seconds", "run": rid, "seconds": 600})[0], 200)
        self.assertIsNot(site._options, kept)
        self.assertEqual(self.get("/api/options?league=Standard")[1]["all"]["seconds"], 600)


if __name__ == "__main__":
    unittest.main()
