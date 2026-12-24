"""아틀라스 대가(사용자 결정 2026-12-22): 판이 시작될 때 그 판에 적히는 대가, 오버레이의 고르기, --replay, 통계 화면의
고치기와 되돌리기, 대가별 합계. 사용자의 기록이 아니라 메모리 DB와 가짜 기록·로그로 시험한다."""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

from tracker import __main__ as main
from tracker import masters, options_report, overlay_view, webdata
from tracker.actions import Actions
from tracker.edits import EditError, Editor
from tracker.store import Store

import options_fixture as fx
from test_editserver import ServerBase
from test_register import Base as ActionsBase
from test_rewards import Game
from test_webdata import ROOT
from test_webdata import Base as WebBase

MASTERS = fx.MASTERS


def run_masters(store):
    return [m for (m,) in store.db.execute("SELECT master FROM runs ORDER BY id")]


class Choices(unittest.TestCase):
    def test_config(self):
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            self.assertEqual([m["name"] for m in masters.choices(json.load(f))], ["도리아니", "자도", "힐다"])

    def test_bad_items_are_skipped(self):
        got = masters.choices({"atlas_masters": [{"id": "a"}, {"id": "a", "name": "겹침"}, {"name": "없음"}, "x", {"id": ""}]})
        self.assertEqual(got, [{"id": "a", "name": "a"}])
        self.assertEqual(masters.choices({}), [])

    def test_names(self):
        self.assertEqual([masters.name_of(MASTERS, m) for m in ("jado", None, "gone")], ["자도", "모름", "gone"])


class Choosing(ActionsBase):
    """ActionsBase.setUp이 기록을 켜 둔다."""

    def setUp(self):
        super().setUp()
        self.actions.masters = MASTERS

    def note(self):
        return overlay_view.master_note(self.actions.status())

    def add_run(self, status, master, minute=10):
        self.store.db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, status, master)"
                              f" VALUES (1, 'MapA', {minute}, 80, '2026-12-09 09:{minute}:00', ?, ?)", (status, master))

    def test_choose_in_hideout(self):
        self.assertEqual(self.note(), "대가를 골라 주세요")
        self.add_run("completed", None)
        reads = self.clip.reads
        self.actions.set_master("doryani")
        self.assertIsNone(self.note())
        self.assertIn("대가: 도리아니 · 다음에 시작하는 판부터", self.logs[-1])
        self.assertEqual(run_masters(self.store), [None])           # 끝난 판은 그대로
        self.assertEqual((self.clip.reads, self.sounds), (reads, []))
        self.actions.set_master(None)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM state WHERE key LIKE 'master:%'").fetchone()[0], 0)

    def test_note_only_while_recording(self):
        self.toggle("2026-12-09 09:30:00")
        self.assertIsNone(self.note())

    def test_unknown_id_is_refused(self):
        self.actions.set_master("nobody")
        self.assertIsNone(self.store.master())

    def test_removed_from_settings_reads_as_unset(self):
        self.store.set_master("gone")
        self.assertEqual(self.note(), "대가를 골라 주세요")

    def test_change_inside_a_map_changes_that_run(self):
        """까먹고 들어간 뒤 바꾸는 경우: 진행 중인 판만 고치고 앞의 끝난 판은 그대로(사용자 결정 2026-12-22)."""
        self.add_run("completed", "hilda")
        self.add_run("active", None, 20)
        self.actions.in_map = lambda: True
        self.actions.set_master("jado")
        self.assertEqual((run_masters(self.store), self.store.master()), (["hilda", "jado"], "jado"))
        self.assertIn("대가: 자도 · 지금 판부터", self.logs[-1])
        self.assertEqual(self.actions.status()["run_master"], "jado")
        # 지금 대가와 같아도 진행 중인 판이 다르면(통계 화면에서 고친 뒤 등) 그 판을 맞춘다
        self.store.set_run_master(2, None)
        self.actions.set_master("jado")
        self.assertEqual(run_masters(self.store), ["hilda", "jado"])

    def test_ended_or_closed_runs_are_not_running(self):
        for status in ("completed", "abandoned", "skipped"):
            self.add_run(status, None)
            self.assertIsNone(self.store.active_run())
        self.add_run("active", None, 20)
        self.store.db.execute("UPDATE batches SET closed_at='2026-12-09 09:40:00'")
        self.assertIsNone(self.store.active_run())

    def test_per_league(self):
        other = Store.__new__(Store)
        other.db, other.league = self.store.db, "Hardcore"
        self.store.set_master("jado")
        self.assertIsNone(other.master())


class Following(unittest.TestCase):
    """로그를 따라가는 쪽(LogFollower)이 판에 대가를 적는 것."""

    CFG = {"map_area_prefixes": ["Map"], "home_area_prefixes": ["Hideout"], "death_window_seconds": 120,
           "death_patterns": ["^: .*사망"], "league": "Standard", "atlas_masters": MASTERS}

    def setUp(self):
        self.store = Store(":memory:", "Standard")
        self.addCleanup(self.store.db.close)
        self.t = datetime.now().replace(microsecond=0)

    def follower(self):
        f = main.LogFollower(self.CFG, False)
        f.store = self.store
        return f

    def feed(self, follower, minutes, area, seed=1):
        at = self.t + timedelta(minutes=minutes)
        line = (f'{at:%Y/%m/%d %H:%M:%S} 1 abc [DEBUG Client 1] Generating level 80 area "{area}" with seed {seed}\n')
        with contextlib.redirect_stdout(io.StringIO()) as out:
            follower.feed_lines([line])
        return out.getvalue()

    def test_each_run_gets_the_master_at_its_start(self):
        self.store.start_recording(str(self.t - timedelta(minutes=1)))
        f = self.follower()
        self.feed(f, 1, "MapA", 1)                          # 정하기 전: 모름
        self.feed(f, 2, "HideoutX")
        self.store.set_master("doryani")
        self.assertIn("대가 도리아니", self.feed(f, 3, "MapB", 2))
        self.feed(f, 4, "HideoutX")
        actions = Actions(lambda: self.store, None, None, None, masters=MASTERS, sound=lambda k: None,
                          log=lambda t: None, in_map=lambda: f.tracker.in_map)
        actions.set_master("jado")                          # 은신처에서 바꿈: 끝난 판은 그대로
        self.assertEqual(run_masters(self.store), [None, "doryani"])
        self.feed(f, 5, "MapB", 2)                          # 같은 맵에 다시: 저절로 바뀌지 않는다
        self.assertEqual(run_masters(self.store), [None, "doryani"])
        actions.set_master("hilda")                         # 이어지는 판 안에서 바꿈: 그 판에 적힌다
        self.assertEqual(run_masters(self.store), [None, "hilda"])
        self.feed(f, 6, "HideoutX")
        self.feed(f, 7, "MapC", 3)
        self.assertEqual(run_masters(self.store), [None, "hilda", "hilda"])

    def test_change_while_the_run_is_being_written(self):
        """로그 스레드가 판을 넣는 사이에 다른 스레드가 대가를 바꿔도 옛 값이 남지 않는다."""
        self.store.start_recording(str(self.t - timedelta(minutes=1)))
        self.store.set_master("doryani")
        f, insert = self.follower(), self.store.insert

        def slow(run, master=None):
            out = insert(run, master)
            self.store.set_master("jado")                   # 넣은 직후, 아직 on_new 안
            return out
        with mock.patch.object(self.store, "insert", slow):
            self.assertIn("대가 자도", self.feed(f, 1, "MapA", 1))
        self.assertEqual(run_masters(self.store), ["jado"])

    def test_replay_keeps_values_and_adds_unknown(self):
        self.t -= timedelta(hours=1)
        self.store.start_recording(str(self.t))
        with mock.patch.object(main, "datetime") as clock:      # 한 시간 전에 켠 watch
            clock.now.return_value = self.t
            f = self.follower()
        self.store.set_master("doryani")
        self.feed(f, 1, "MapA", 1)
        self.feed(f, 2, "HideoutX")
        self.store.set_master("jado")
        again = self.follower()                             # 지금 켠 watch --replay: 같은 로그와 꺼져 있던 동안의 판
        for minutes, area, seed in ((1, "MapA", 1), (2, "HideoutX", 1), (10, "MapB", 2), (12, "HideoutX", 2)):
            self.feed(again, minutes, area, seed)
        self.assertEqual(run_masters(self.store), ["doryani", None])


class Migration(unittest.TestCase):
    def test_old_db_opens_with_unknown_masters(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runs.sqlite")
            db = sqlite3.connect(path)
            db.executescript(
                "CREATE TABLE batches (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, tablets TEXT);"
                "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id INTEGER NOT NULL, area TEXT NOT NULL,"
                " seed INTEGER NOT NULL, level INTEGER NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,"
                " seconds REAL NOT NULL DEFAULT 0, deaths INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL);"
                "INSERT INTO batches (id, started_at) VALUES (1, '2026-12-01 10:00:00');"
                "INSERT INTO runs (batch_id, area, seed, level, started_at, status)"
                " VALUES (1, 'MapA', 1, 80, '2026-12-01 10:00:00', 'completed');")
            db.commit()
            db.close()
            for _ in range(2):      # 두 번 열어도 같다
                store = Store(path, "Standard")
                try:
                    self.assertEqual(run_masters(store), [None])
                    self.assertIsNone(store.master())
                finally:
                    store.db.close()


class Edits(WebBase):
    """WebBase: 묶음 1(닫힘), 묶음 2(기록 중)."""

    def setUp(self):
        super().setUp()
        self.ed = Editor(self.store.db, lambda: "2026-12-22 10:00:00", items=lambda: [],
                         parse_tablet=lambda t: (None, None), masters=MASTERS)
        self.ids = [r for (r,) in self.store.db.execute(
            "SELECT id FROM runs WHERE batch_id=1 AND status IN ('completed', 'skipped') ORDER BY id")]

    def of(self, rid):
        return self.store.db.execute("SELECT master, source FROM runs WHERE id=?", (rid,)).fetchone()

    def test_run(self):
        rid = self.ids[0]
        first = self.ed.run_master(rid, "jado")
        self.assertEqual(self.of(rid), ("jado", None))          # '수정됨'으로 보이지 않는다
        second = self.ed.run_master(rid, None)
        with self.assertRaises(EditError):
            self.ed.undo(first["edit"])                         # 나중 편집부터
        self.ed.undo(second["edit"])
        self.assertEqual(self.of(rid)[0], "jado")
        self.ed.undo(first["edit"])
        self.assertIsNone(self.of(rid)[0])
        self.assertIn("모름 → 자도", self.ed.list_edits()[-1]["summary"])

    def test_rules(self):
        open_run = self.store.db.execute("SELECT id FROM runs WHERE batch_id=2").fetchone()[0]
        for call in (lambda: self.ed.run_master(open_run, "jado"), lambda: self.ed.runs_master(2, "jado"),
                     lambda: self.ed.run_master(self.ids[0], "nobody"), lambda: self.ed.runs_master(1, ["jado"]),
                     lambda: self.ed.run_master(self.ids[0], None), lambda: self.ed.runs_master(1, None)):
            with self.assertRaises(EditError):
                call()

    def test_whole_batch(self):
        self.assertGreater(len(self.ids), 1)
        self.ed.run_master(self.ids[0], "hilda")
        res = self.ed.runs_master(1, "doryani")
        self.assertEqual({self.of(r)[0] for r in self.ids}, {"doryani"})
        later = self.ed.run_master(self.ids[1], "jado")
        with self.assertRaises(EditError):
            self.ed.undo(res["edit"])
        self.ed.undo(later["edit"])
        self.ed.undo(res["edit"])
        self.assertEqual([self.of(r)[0] for r in self.ids], ["hilda"] + [None] * (len(self.ids) - 1))

    def test_delete_and_restore_keeps_the_master(self):
        self.ed.run_master(self.ids[0], "hilda")
        self.ed.undo(self.ed.run_delete(self.ids[0])["edit"])
        self.assertEqual(self.of(self.ids[0])[0], "hilda")

    def test_replay_keeps_edited_master(self):
        before = self.store.db.execute("SELECT COUNT(*) FROM runs").fetchone()
        rid = self.store.db.execute("SELECT id FROM runs WHERE area='MapCrypt' AND seed=1").fetchone()[0]
        self.ed.run_master(rid, "jado")
        Game(self.store).run("20:00:00", "20:30:00", "MapCrypt", 1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM runs").fetchone(), before)
        self.assertEqual(self.of(rid)[0], "jado")

    def test_summaries(self):
        data = self.build()
        counted = data["batch"]["1"]["batch"]["run_count"]
        self.assertEqual(data["batch"]["1"]["batch"]["masters"], [{"id": None, "runs": counted}])
        self.ed.runs_master(1, "jado")
        data = self.build()
        self.assertEqual(data["batch"]["1"]["batch"]["masters"], [{"id": "jado", "runs": counted}])
        self.assertEqual({r["master"] for r in data["batch"]["1"]["runs"] if r["id"] in self.ids}, {"jado"})


class ByMaster(unittest.TestCase):
    def report(self):
        store = Store(":memory:", "Standard")
        fx.synthetic(store.db, batches=6, runs_per_batch=10, seed=3, masters=("doryani", "jado", None))
        return options_report._read(store.db, fx.basis(), 0.0)["Standard"], options_report

    def test_totals_are_per_run(self):
        st, opt = self.report()
        rep = opt.league_report(st)
        rows = rep["by_master"]
        self.assertIsNone(rows[-1]["id"])                       # 모름은 맨 뒤
        self.assertEqual({g["id"] for g in rows}, {"doryani", "jado", None})
        for key in ("runs", "seconds", "divine"):
            self.assertAlmostEqual(sum(g[key] for g in rows), rep["all"][key])
        self.assertEqual(rep["unanalyzed_runs"], 1)             # 분석 전 판은 들지 않는다
        self.assertEqual(sum(g["runs"] for g in rows), 59)
        g = rows[0]
        self.assertAlmostEqual(g["divine_per_hour"], g["divine"] / g["seconds"] * 3600)
        self.assertFalse(g["few"])

    def test_no_price(self):
        st, opt = self.report()
        st["priced"] = False
        self.assertIsNone(opt.league_report(st)["by_master"][0]["divine_per_hour"])


class Server(ServerBase):
    def setUp(self):
        super().setUp()
        self.server.site.builder.masters = MASTERS
        self.server.editor.masters = MASTERS

    def test_edit_and_responses(self):
        rid = self.get("/api/batches/1")[1]["runs"][0]["id"]
        status, res = self.edit({"op": "run.master", "run": rid, "master": "hilda"})
        self.assertEqual(status, 200, res)
        self.assertEqual(self.get(f"/api/runs/{rid}")[1]["run"]["master"], "hilda")
        self.assertEqual(self.edit({"op": "run.master", "run": rid})[0], 400)      # 빠진 값을 '모름으로'로 읽지 않는다
        self.assertEqual(self.get(f"/api/runs/{rid}")[1]["run"]["master"], "hilda")
        status, res = self.edit({"op": "runs.master", "batch": 1, "master": "jado"})
        self.assertEqual(status, 200, res)
        options = self.get("/api/options?league=Standard")[1]
        self.assertEqual([g["id"] for g in options["by_master"]], ["jado"])
        self.assertEqual(self.edit({"op": "undo", "edit": res["edit"]})[0], 200)
        self.assertEqual(self.get(f"/api/runs/{rid}")[1]["run"]["master"], "hilda")
        self.assertEqual(self.edit({"op": "runs.master", "batch": 2, "master": "jado"})[0], 409)       # 기록 중
        for path in ("/api/batches", "/api/batches?league=Nope", "/api/batches/1", f"/api/runs/{rid}",
                     "/api/options", "/api/options?league=Nope"):
            self.assertEqual(self.get(path)[1]["masters"], MASTERS, path)


@unittest.skipUnless(shutil.which("node"), "node가 없음")
class MockApi(unittest.TestCase):
    def test_mock_matches_the_shape(self):
        script = r"""
const fs = require("fs"), vm = require("vm"), dir = process.argv[1];
const ctx = { window: { location: { href: "file:///x", search: "" } }, document: { querySelector: () => null }, URL, URLSearchParams, setTimeout, console };
ctx.window.window = ctx.window;
vm.createContext(ctx);
for (const f of ["mock-data.js", "api.js"]) vm.runInContext(fs.readFileSync(dir + "/" + f, "utf8"), ctx);
(async () => {
  const api = ctx.window.TrackerAPI, list = await api.batches();
  const b = await api.batch(3), r = await api.run(b.runs[0].id);
  console.log(JSON.stringify([list.masters, list.batches.map((x) => x.masters), r.run.master, r.masters.length]));
})();
"""
        got = subprocess.run(["node", "-e", script, os.path.join(ROOT, "web")], capture_output=True, text=True,
                             encoding="utf-8", timeout=30)
        self.assertEqual(got.returncode, 0, got.stderr)
        names, per_batch, first, n = json.loads(got.stdout)
        self.assertEqual((names, first, n), (MASTERS, "doryani", 3))
        self.assertEqual(per_batch[0], [{"id": None, "runs": 10}])
        self.assertEqual(per_batch[2], [{"id": "doryani", "runs": 6}, {"id": "jado", "runs": 4}])


if __name__ == "__main__":
    unittest.main()
