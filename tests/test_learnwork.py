"""숫자를 익힌 직후의 계산(사용자 결정 2026-12-24): 숨은 명령 analyze-waiting, 그것을 띄우는 learnwork.Work, 모름 칸 다시 읽기.
캡처·아이콘·숫자는 모두 지어낸 것이다(made_capture.py). 밖으로 요청하지 않는다."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

import tracker.__main__ as M
from tracker import gamedata, marks_files, paths, settings
from tracker.analysislock import held
from tracker.edits import Editor
from tracker.learnwork import PREFIX, Work

from made_capture import CELL, World
from made_glyphs import MADE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 밖으로 요청하지 못하게 막고 명령을 돌린다
CHILD = """import sys
import tracker.__main__ as m
from tracker import gamedata

def refuse(*a, **k):
    raise OSError('시험에서는 요청하지 않는다')
gamedata._get = refuse
m.main()
"""
CELLS = {(0, 0): ("red", "28"), (0, 1): ("green", "34"), (1, 0): ("split", "5")}


class Base(unittest.TestCase):
    def world(self, **kw):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        patch = mock.patch.dict(os.environ, {paths.ENV: tmp})
        patch.start()
        self.addCleanup(patch.stop)
        w = World(tmp, **kw)
        self.addCleanup(w.store.db.close)
        w.run("20:00:00", "20:05:00", "MapA", 1)
        return w

    def teach(self, w, without="", at="2026-12-09 22:00:00"):
        profile = json.loads(json.dumps(MADE.profile))
        for ch in without:
            del profile["count"]["glyphs"][ch]
        profile["made"] = {"at": at}
        w.write(os.path.relpath(marks_files.data_file(CELL), w.root), profile)

    def ask(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(gamedata, "_get", side_effect=AssertionError("요청하면 안 된다")):
            M.analyze_waiting(settings.load(ROOT), CELL)
        line, = [x for x in out.getvalue().splitlines() if x.startswith(PREFIX)]
        return json.loads(line[len(PREFIX):])

    def counts(self, w):
        return dict(((r, c), n) for r, c, n in w.store.db.execute("SELECT row, col, count FROM rewards"))


class Waiting(Base):
    def test_real_process(self):
        w = self.world()
        w.capture(CELLS)
        lines = []
        work = Work(ROOT, log=lines.append)
        self.assertEqual(work.view()["state"], "idle")
        work.start(CELL)
        end = time.monotonic() + 90
        while work.view()["state"] == "running" and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual((work.view()["state"], work.view()["captures"], work.fresh, lines), ("done", 1, True, []))
        self.assertEqual(self.counts(w), {(0, 0): 28, (0, 1): 34, (1, 0): 5})

    def test_unlearned_digit_stays_unknown_then_is_read_again(self):
        """8을 모른 채 분석한 28은 모름. 8을 더 익히면 그 칸만 다시 읽고, 손으로 정한 칸은 그대로 둔다."""
        w = self.world()
        self.teach(w, "8")
        w.capture(CELLS)
        w.run("20:10:00", "20:15:00", "MapB", 2)
        w.capture({(0, 0): ("red", "8"), (0, 1): ("green", "2")}, "2026-12-09 21:10:00")
        with mock.patch("tracker.actions.now_text", lambda: "2026-12-09 22:10:00"):
            self.assertEqual(self.ask(), {"state": "done", "captures": 2, "again": 0})
        rows = w.store.db.execute("SELECT id, capture_id, row, col, count FROM rewards ORDER BY capture_id, row, col").fetchall()
        self.assertEqual([r[4] for r in rows], [None, 34, 5, None, 2])
        more = marks_files.status(w.store.db, settings.load(ROOT), ROOT)["more"]
        self.assertEqual(more, {"cell": CELL, "digits": ["8"]})
        w.store.db.execute("UPDATE rewards SET source='user' WHERE id=?", (rows[3][0],))
        w.store.db.commit()
        self.teach(w, at="2026-12-09 23:00:00")
        with mock.patch("tracker.actions.now_text", lambda: "2026-12-09 23:00:05"):
            self.assertEqual(self.ask(), {"state": "done", "captures": 0, "again": 1})
            self.assertEqual(self.ask()["again"], 0)            # 두 번 보지 않는다
        got = [r[0] for r in w.store.db.execute("SELECT count FROM rewards ORDER BY capture_id, row, col")]
        self.assertEqual(got, [28, 34, 5, None, 2])
        self.assertEqual(w.store.db.execute("SELECT unknown FROM captures ORDER BY id LIMIT 1").fetchone()[0], 0)

    def test_cells_read_by_an_older_version_are_read_again_once(self):
        """읽는 방법이 나아지기 전에 분석한 캡처: 숫자를 더 익히지 않아도 모름 칸을 한 번 다시 읽는다."""
        w = self.world()
        self.teach(w)
        w.capture(CELLS)
        with mock.patch("tracker.actions.now_text", lambda: "2026-12-09 22:10:00"):
            self.assertEqual(self.ask()["captures"], 1)
            self.assertIn("exact", w.store.db.execute("SELECT judged FROM captures").fetchone()[0].split(","))
            w.store.db.execute("UPDATE rewards SET count=NULL WHERE col=0")
            w.store.db.execute("UPDATE rewards SET source='user' WHERE row=1")
            w.store.db.commit()
            self.assertEqual(self.ask()["again"], 0)
            w.store.db.execute("UPDATE captures SET judged='waystone'")
            w.store.db.commit()
            self.assertEqual(self.ask()["again"], 1)
            self.assertEqual(self.ask()["again"], 0)
        self.assertEqual(self.counts(w), {(0, 0): 28, (0, 1): 34, (1, 0): None})
        self.assertEqual(w.store.db.execute("SELECT judged FROM captures").fetchone()[0], "doubt,exact,waystone")

    def test_nothing_is_done_inside_a_map(self):
        w = self.world()
        w.capture(CELLS)
        with mock.patch("tracker.store.Store.active_run", return_value=7):
            self.assertEqual(self.ask(), {"state": "map", "captures": 0})
        self.assertEqual(len(w.store.captures()), 1)
        with mock.patch("tracker.store.Store.active_run", side_effect=[None, 7, 7, 7, 7]):      # 시작한 뒤에 들어갔다
            self.assertEqual(self.ask()["state"], "map")
        self.assertEqual(len(w.store.captures()), 1)

    def test_no_item_data_yet(self):
        w = self.world(data=False)
        w.capture(CELLS)
        self.assertEqual(self.ask()["state"], "data")


    def test_undone_edits_are_read_again(self):
        """고쳤다가 되돌린 모름 칸은 다시 읽는다. 편집이 살아 있는 칸은 그대로 둔다."""
        w = self.world()
        self.teach(w, "8")
        w.capture({(0, 0): ("red", "8"), (0, 1): ("green", "18"), (1, 0): ("split", "28")})
        with mock.patch("tracker.actions.now_text", lambda: "2026-12-09 22:10:00"):
            self.ask()
        self.assertEqual(set(self.counts(w).values()), {None})
        w.store.close_batch("2026-12-09 22:20:00")
        one, many, live = [r[0] for r in w.store.db.execute("SELECT id FROM rewards ORDER BY row, col")]
        editor = Editor(w.store.db, lambda: "2026-12-09 22:30:00")
        editor.undo(editor.reward_count(one, 77)["edit"])
        editor.undo(editor.rewards_count([[many, 55]])["edit"])
        editor.reward_count(live, 5)
        self.teach(w, at="2026-12-09 23:00:00")
        with mock.patch("tracker.actions.now_text", lambda: "2026-12-09 23:00:05"):
            self.assertEqual(self.ask()["again"], 1)
        self.assertEqual(self.counts(w), {(0, 0): 8, (0, 1): 18, (1, 0): 5})
        self.assertEqual(w.store._edited_rewards(), {one, many, live})      # 경로석·서판을 다시 빼지 않는 쪽은 그대로


HOLD = "from tracker.analysislock import held\nimport sys\nwith held() as mine:\n    print(mine, flush=True)\n    sys.stdin.read()\n"


class OneAtATime(Base):
    """분석은 한 번에 하나(analysislock). 잡고 있는 다른 프로세스는 진짜 프로세스다."""

    def holder(self):
        p = subprocess.Popen([sys.executable, "-c", HOLD], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close()))
        self.assertEqual(p.stdout.readline().strip(), b"True")
        return p

    def later(self, func):
        """func을 다른 스레드에서. (스레드, 결과 목록)"""
        got = []
        t = threading.Thread(target=lambda: got.append(func()), daemon=True)
        t.start()
        return t, got

    def test_waits_and_goes_on_when_the_other_dies(self):
        self.world()
        p = self.holder()
        waited = []

        def take():
            with held(on_wait=lambda: waited.append(1)) as mine:
                return mine
        t, got = self.later(take)
        t.join(0.5)
        self.assertEqual((got, waited), ([], [1]))
        p.kill()                        # 놓지 않고 죽어도 막히지 않는다
        t.join(10)
        self.assertEqual(got, [True])
        with held() as mine:            # 놓았으므로 다른 스레드도 잡는다
            self.assertTrue(mine)

    def test_another_data_folder_is_not_held_up(self):
        self.world()
        self.holder()
        self.world()
        with held(stop=lambda: True) as mine:
            self.assertTrue(mine)

    def test_entering_a_map_while_waiting(self):
        w = self.world()
        w.capture(CELLS)
        self.holder()
        with mock.patch("tracker.store.Store.active_run", return_value=7):
            self.assertEqual(self.ask(), {"state": "map", "captures": 0})
        self.assertEqual(len(w.store.captures()), 1)

    def test_every_analysis_waits_and_does_not_repeat_the_others_work(self):
        """앞의 분석이 도는 동안 기다리고, 그 사이 분석된 캡처는 또 하지 않는다. 화면이 받는 값은 그대로다."""
        for argv in (["analyze-capture", "--capture", "1"], ["analyze-waiting", "--cell", str(CELL)], ["stats", "--no-open"]):
            with self.subTest(argv[0]):
                w = self.world()
                w.capture(CELLS)
                p = self.holder()
                child = subprocess.Popen([sys.executable, "-X", "utf8", "-c", CHILD, *argv], cwd=ROOT, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                t, got = self.later(lambda: child.communicate()[0].decode("utf-8"))
                t.join(3)
                self.assertEqual((got, len(w.store.captures())), ([], 1))       # 기다리는 중. 아직 분석하지 않았다
                M.analyze_captures(settings.load(ROOT), w.store, w.store.captures())    # 앞의 분석이 한 일
                p.stdin.close()
                p.wait()
                t.join(60)
                self.assertEqual(child.returncode, 0, got)
                self.assertNotIn("개를 분석합니다", got[0])
                self.assertEqual(self.counts(w), {(0, 0): 28, (0, 1): 34, (1, 0): 5})
                if argv[0] == "analyze-capture":
                    self.assertIn('"state": "value"', got[0])
                elif argv[0] == "analyze-waiting":
                    self.assertIn('"state": "done"', got[0])
                else:
                    self.assertIn("다른 캡처 계산이 끝나기를 기다립니다.", got[0])


class Process(unittest.TestCase):
    def finish(self, work):
        end = time.monotonic() + 10
        while work.view()["state"] == "running" and time.monotonic() < end:
            time.sleep(0.01)
        return work.view()

    def test_failure_and_asking_twice(self):
        made = []

        def popen(args, **kw):
            made.append((args, kw["creationflags"]))
            code = "print('broken')" if len(made) == 1 else "print('" + PREFIX + "{\"state\": \"done\", \"captures\": 4}')"
            return subprocess.Popen([sys.executable, "-X", "utf8", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=kw["creationflags"])
        log = []
        work = Work(ROOT, popen, log.append)
        work.start(53)
        work.start(53)                  # 도는 중이면 끝난 뒤 한 번 더
        self.assertEqual(self.finish(work)["captures"], 4)
        self.assertEqual(len(made), 2)
        self.assertEqual(made[0][0][-3:], ["analyze-waiting", "--cell", "53"])
        self.assertEqual(made[0][1], 0x08000000 | 0x4000)       # 창 없이, 낮은 우선순위
        self.assertIn("broken", log[0])

    def test_cannot_start(self):
        work = Work(ROOT, mock.Mock(side_effect=OSError("없음")), lambda _: None)
        work.start(53)
        self.assertEqual(self.finish(work)["state"], "failed")


if __name__ == "__main__":
    unittest.main()
