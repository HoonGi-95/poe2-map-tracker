"""캡처한 직후 그 판의 가치(사용자 결정 2026-12-24): 분석하는 숨은 명령 analyze-capture, 그것을 띄우는 capturevalue.Valuer,
오버레이에 보일 글 value_view. 캡처·아이콘·시세는 모두 지어낸 것이고(made_capture.py), 창은 띄우지 않는다."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from unittest import mock

import tracker.__main__ as M
from tracker import gamedata, menu, overlay_view as view, paths, report, settings, value_view
from tracker.capturevalue import PREFIX, STATS, UPDATING, Valuer
from tracker.pricing import current_prices
from tracker.store import Store

from made_capture import World

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RED2, GREEN = {(0, 0): ("red", "2")}, {(0, 0): ("green", "")}


class Child(unittest.TestCase):
    """analyze-capture. 시험 하나는 진짜 프로세스로, 나머지는 같은 함수를 이 안에서."""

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

    def ask(self, cid):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(gamedata, "_get", side_effect=AssertionError("요청하면 안 된다")):
            M.analyze_capture(settings.load(ROOT), cid)
        return [json.loads(line[len(PREFIX):]) for line in out.getvalue().splitlines() if line.startswith(PREFIX)]

    def test_real_process_gives_the_same_numbers_as_the_statistics(self):
        w = self.world()
        ev = w.capture({(0, 0): ("red", "2"), (0, 1): ("green", "34"), (1, 0): ("split", "5")})
        got = subprocess.run(menu.command("analyze-capture", "--capture", str(ev["id"])), cwd=ROOT, capture_output=True,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=120)
        self.assertEqual(got.returncode, 0, got.stderr.decode("utf-8", "replace"))
        lines = [x for x in got.stdout.decode("utf-8").splitlines() if x.startswith(PREFIX)]
        self.assertEqual(len(lines), 1)
        value = json.loads(lines[0][len(PREFIX):])
        self.assertEqual(value["state"], "value")
        self.assertAlmostEqual(value["run"]["divine"], 2 * 0.5 + 34 * 0.001)
        self.assertAlmostEqual(value["run"]["chaos"], 200 * value["run"]["divine"])
        self.assertEqual({k: value["run"][k] for k in ("items", "unknown", "unpriced", "seconds")},
                         {"items": 3, "unknown": 0, "unpriced": 1, "seconds": 300.0})
        self.assertAlmostEqual(value["batch"]["per_hour"], value["run"]["divine"] * 12)
        self.assertEqual(value["as_of"][:4], str(datetime.now().year))
        data = gamedata.GameData(paths.path("gamedata"))
        row = report.collect(w.store.db, current_prices(w.store.reward_categories(), data.cached_price_table,
                                                        data.cached_price_table))["Standard"][0]
        self.assertEqual((row.divine, row.seconds), (value["batch"]["divine"], value["batch"]["seconds"]))

    def test_minimum_unit_price_is_the_same_rule(self):
        w = self.world()
        w.write("settings.json", {"league": "Standard", "min_unit_divine": 0.01})
        value = self.ask(w.capture({(0, 0): ("red", "2"), (0, 1): ("green", "34")})["id"])[0]
        self.assertAlmostEqual(value["run"]["divine"], 1.0)

    def test_the_run_comes_first_and_the_backlog_after(self):
        """밀린 캡처가 있으면 이번 판을 먼저 알리고, 다 분석한 뒤 묶음 누적을 한 번 더 알린다."""
        w = self.world()
        w.capture(RED2)
        w.run("20:10:00", "20:15:00", "MapB", 2)
        ev = w.capture(GREEN, "2026-12-09 21:10:00")
        first, last = self.ask(ev["id"])
        self.assertAlmostEqual(first["run"]["divine"], 0.001)
        self.assertEqual((first["batch"]["runs"], first["batch"]["unanalyzed"]), (1, 1))
        self.assertEqual((last["batch"]["runs"], last["batch"]["unanalyzed"], last["batch"]["seconds"]), (2, 0, 600.0))
        self.assertAlmostEqual(last["batch"]["divine"], 1.001)
        self.assertEqual(len(self.ask(ev["id"])), 1)            # 다시 물으면 분석 없이 값만

    def test_second_capture_of_a_run_is_summed(self):
        w = self.world()
        w.capture(RED2)
        w.run("20:06:00", "20:08:00", "MapA", 1)
        value = self.ask(w.capture(RED2, "2026-12-09 21:10:00")["id"])
        self.assertEqual(len(value), 1)
        self.assertAlmostEqual(value[0]["run"]["divine"], 2.0)

    def test_other_batches_are_left_alone(self):
        w = self.world()
        old = w.capture(RED2)["id"]
        w.now = "2026-12-09 21:05:00"
        w.actions.toggle_recording()
        w.actions.toggle_recording()
        w.run("21:10:00", "21:15:00", "MapB", 2)
        ev = w.capture(RED2, "2026-12-09 21:20:00")
        self.assertEqual(self.ask(ev["id"])[0]["batch"]["runs"], 1)
        self.assertEqual([c[0] for c in w.store.captures()], [old])

    def test_reasons_without_a_value(self):
        for kw, state, left in (({"glyphs": False}, "marks", 1), ({"prices": False}, "prices", 0), ({"data": False}, "data", 1)):
            with self.subTest(state):
                if state == "marks":        # 개발 PC의 저장소에 있는 기준 모양을 쓰지 않게
                    p = mock.patch.object(M, "split_by_marks", lambda cfg, caps: ([], {53: len(caps)}, {}))
                    p.start()
                w = self.world(**kw)
                self.assertEqual(self.ask(w.capture(RED2)["id"]), [{"state": state}])
                self.assertEqual(len(w.store.captures()), left)
                if state == "marks":
                    p.stop()

    def test_unreadable_picture(self):
        w = self.world()
        ev = w.capture(RED2)
        name = w.store.capture_source(ev["id"])[1]
        with open(os.path.join(paths.path("captures"), name), "wb") as f:
            f.write(b"broken")
        self.assertEqual(self.ask(ev["id"]), [{"state": "failed"}])

    def test_discarded_or_retaken_while_reading(self):
        """분석하는 사이 버리거나 같은 초에 다시 찍어도 앞 그림의 결과가 새 캡처에 남지 않는다."""
        from tracker import analysis
        real = analysis.read_png
        for what in ("discard", "retake"):
            with self.subTest(what):
                w = self.world()
                w.actions.ask_capture = True
                ev = w.capture(RED2)

                def read(path):
                    got = real(path)
                    if what == "discard":
                        w.actions.discard_capture(ev["id"])
                    else:
                        w.capture(GREEN)        # 시계는 그대로: 같은 초
                    return got
                with mock.patch.object(analysis, "read_png", read):
                    self.assertEqual(self.ask(ev["id"]), [{"state": "gone"}])
                self.assertEqual(w.store.db.execute("SELECT COUNT(*) FROM rewards").fetchone(), (0,))
                if what == "retake":
                    again = w.events[-1]
                    self.assertEqual(again["id"], ev["id"])
                    self.assertGreater(again["taken_at"], ev["taken_at"])
                    self.assertAlmostEqual(self.ask(ev["id"])[0]["run"]["divine"], 0.001)

    def test_killed_in_the_middle_leaves_nothing_half_written(self):
        """맵에 들어가 끝낸 것: 저장 직전에 죽어도 캡처는 분석 전으로 남고 DB가 잠기지 않는다."""
        w = self.world()
        ev = w.capture(RED2)
        code = ("import sys, tracker.__main__ as M, tracker.store as S\n"
                "from tracker import settings\n"
                "def stuck(*a):\n    print('쓰는 중', flush=True)\n    sys.stdin.read()\n"
                "S.count_unknown = stuck\n"
                "M.analyze_capture(settings.load(M.ROOT), int(sys.argv[1]))\n")
        p = subprocess.Popen([sys.executable, "-c", code, str(ev["id"])], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        while "쓰는 중" not in p.stdout.readline().decode("utf-8"):
            self.assertIsNone(p.poll())
        p.terminate()
        p.wait(20)
        p.stdin.close()
        p.stdout.close()
        self.assertEqual([c[0] for c in w.store.captures()], [ev["id"]])
        self.assertEqual(w.store.db.execute("SELECT COUNT(*) FROM rewards").fetchone(), (0,))
        self.assertEqual(self.ask(ev["id"])[0]["state"], "value")       # 다음 캡처나 통계 때 그대로 된다


class CaptureEvents(unittest.TestCase):
    def test_discard_tells_which_capture_came_back(self):
        from test_rewards import FakeWorld, Game
        store = Store(":memory:", "Standard")
        self.addCleanup(store.db.close)
        with tempfile.TemporaryDirectory() as tmp:
            world, events = FakeWorld(store, tmp), []
            store.start_recording("2026-12-09 00:00:00")
            Game(store).run("20:00:00", "20:05:00", "MapA", 1)
            world.actions.ask_capture = True
            world.actions.on_event = events.append
            world.actions.capture()
            world.actions.capture()                 # 같은 초에 덮어씀
            first, second = events
            self.assertEqual((first["taken_at"], second["taken_at"]), ("2026-12-09 21:00:00", "2026-12-09 21:00:01"))
            world.actions.discard_capture(second["id"])
            self.assertEqual({k: events[-1][k] for k in ("type", "id", "taken_at", "occupied")},
                             {"type": "discarded", "id": first["id"], "taken_at": first["taken_at"], "occupied": 4})
            world.actions.capture()
            world.actions._previous = None
            world.actions.discard_capture(events[-1]["id"])
            self.assertEqual((events[-1]["type"], events[-1]["taken_at"]), ("discarded", None))


class Pipe:
    """가짜 프로세스. feed로 줄을 주고 end로 끝낸다."""

    def __init__(self):
        r, w = os.pipe()
        self.stdout, self.w = os.fdopen(r, "rb"), os.fdopen(w, "wb", 0)
        self.code, self.killed = 0, False

    def feed(self, text):
        self.w.write((text + "\n").encode("utf-8"))

    def end(self, code=0):
        self.code = code
        self.w.close()

    def terminate(self):
        self.killed = True
        self.end(1)

    def wait(self):
        return self.code


class Launching(unittest.TestCase):
    def setUp(self):
        self.made, self.calls, self.results, self.logs = [], [], [], []
        self.cond = threading.Condition()
        self.v = Valuer(ROOT, self.got, popen=self.popen, log=self.logs.append)

    def popen(self, cmd, **kw):
        with self.cond:
            self.calls.append((cmd, kw))
            self.made.append(Pipe())
            self.cond.notify_all()
            return self.made[-1]

    def got(self, key, value):
        with self.cond:
            self.results.append((key, value))
            self.cond.notify_all()

    def wait(self, what):
        with self.cond:
            self.assertTrue(self.cond.wait_for(what, 10))

    def settle(self):
        thread = self.v._thread
        if thread:
            thread.join(10)
            self.assertFalse(thread.is_alive())

    def test_low_priority_no_window_and_one_line_of_json(self):
        self.v.start(5, "t1")
        self.wait(lambda: self.made)
        cmd, kw = self.calls[0]
        self.assertEqual(cmd, menu.command("analyze-capture", "--capture", "5"))
        self.assertEqual(kw["creationflags"], menu.CREATE_NO_WINDOW | 0x4000)
        self.made[0].feed("캡처 1개를 분석합니다.")
        self.made[0].feed(PREFIX + '{"state": "value", "n": 1}')
        self.wait(lambda: self.results)
        self.made[0].feed(PREFIX + '{"state": "value", "n": 2}')
        self.made[0].end()
        self.settle()
        self.assertEqual([(k, r["n"]) for k, r in self.results], [((5, "t1"), 1), ((5, "t1"), 2)])

    def test_one_at_a_time_then_once_more(self):
        self.v.start(5, "t1")
        self.wait(lambda: self.made)
        for t in ("t2", "t3", "t4"):
            self.v.start(5, t)
        self.assertEqual(len(self.made), 1)
        self.made[0].feed(PREFIX + '{"state": "gone"}')
        self.made[0].end()
        self.wait(lambda: len(self.made) == 2)
        self.made[1].feed(PREFIX + '{"state": "value"}')
        self.made[1].end()
        self.settle()
        self.assertEqual([k for k, _ in self.results], [(5, "t1"), (5, "t4")])
        self.assertEqual(len(self.made), 2)

    def test_entering_a_map_ends_it_quietly(self):
        self.v.start(5, "t1")
        self.wait(lambda: self.made)
        self.v.start(6, "t2")
        self.v.stop()
        self.settle()
        self.assertTrue(self.made[0].killed)
        self.assertEqual((len(self.made), self.results, self.logs), (1, [], []))
        self.v.again()              # 통계가 끝났어도 맵 안이면 다시 하지 않는다
        self.settle()
        self.assertEqual(len(self.made), 1)
        self.v.start(7, "t3")       # 다음 캡처는 된다
        self.wait(lambda: len(self.made) == 2)
        self.v.stop()
        self.settle()

    def test_crash_is_told_as_failed(self):
        self.v.start(5, "t1")
        self.wait(lambda: self.made)
        self.made[0].feed("ValueError: 까닭")
        self.made[0].end(1)
        self.settle()
        self.assertEqual(self.results, [((5, "t1"), {"state": "failed"})])
        self.assertIn("까닭", self.logs[0])

    def test_cannot_start(self):
        v = Valuer(ROOT, self.got, popen=mock.Mock(side_effect=OSError("없음")), log=self.logs.append)
        v.start(5, "t1")
        self.wait(lambda: self.results)
        self.assertEqual(self.results[0][1], {"state": "failed"})

    def test_waits_while_item_data_is_being_fetched(self):
        self.v.hold(UPDATING)
        self.assertEqual(self.results, [])
        self.v.start(5, "t1")
        self.assertEqual((self.results, self.made), ([((5, "t1"), {"state": "updating"})], []))
        self.v.release()
        self.wait(lambda: self.made)
        self.v.hold(UPDATING)       # 도는 중에 받기가 시작되면 끝내고 다시 한다
        self.assertTrue(self.made[0].killed)
        self.v.release()
        self.wait(lambda: len(self.made) == 2)
        self.v.stop()
        self.settle()

    def test_rests_while_stats_runs(self):
        self.v.start(5, "t1")
        self.wait(lambda: self.made)
        self.v.hold(STATS)          # 계산하는 중에 [통계]: 끝내고, 까닭은 "통계를 만드는 중"
        self.assertTrue(self.made[0].killed)
        self.settle()
        self.v.start(5, "t2")       # 그 사이 다시 찍은 것도 기다린다
        self.settle()
        self.assertEqual((self.results, len(self.made)), ([((5, "t1"), STATS), ((5, "t2"), STATS)], 1))
        self.v.release()
        self.wait(lambda: len(self.made) == 2)
        self.made[1].feed(PREFIX + '{"state": "value", "n": 1}')
        self.wait(lambda: len(self.results) == 3)
        self.v.hold(STATS)          # 값을 이미 알린 뒤(밀린 캡처를 하는 중): 끝내되 값은 그대로 보인다
        self.assertTrue(self.made[1].killed)
        self.settle()
        self.assertEqual(self.results[2:], [((5, "t2"), {"state": "value", "n": 1})])
        self.v.stop()               # 통계가 도는 사이 맵에 들어갔으면 끝난 뒤에도 하지 않는다
        self.v.release()
        self.settle()
        self.assertEqual(len(self.made), 2)
        self.v.start(6, "t3")       # 쉬는 상태로 남지 않는다
        self.wait(lambda: len(self.made) == 3)
        self.v.stop()
        self.settle()


def value(run=None, batch=None, **kw):
    r = {"id": 1, "seconds": 372.0, "divine": 0.82, "chaos": 164.0, "items": 13, "unknown": 0, "unpriced": 0, "excluded": {}}
    b = {"runs": 3, "seconds": 1120.0, "divine": 2.41, "per_hour": 7.746, "unknown": 0, "unpriced": 0, "unanalyzed": 0}
    return dict({"state": "value", "as_of": "2026-12-09 19:00:00", "without": False, "run": dict(r, **(run or {})),
                 "batch": dict(b, **(batch or {}))}, **kw)


NOW = datetime(2026, 12, 9, 21, 30)


class Words(unittest.TestCase):
    EV = {"type": "captured", "id": 5, "occupied": 14, "added": False, "replaced": False, "ask": True, "key": "F3", "note": None}

    def popup(self, v):
        return value_view.fill(view.capture_popup(self.EV), v, 14, NOW)

    def test_popup_before_and_after(self):
        p = self.popup(value_view.PENDING)
        self.assertEqual((p.title, p.head, p.lines), ("캡처했습니다. 저장할까요?", "",
                         ["아이템이 있어 보이는 칸 약 14개", "계산 중…", "답하지 않으면 저장됩니다."]))
        self.assertEqual((p.payload, p.seconds, len(p.buttons)), (5, None, 3))
        p = self.popup(value({"excluded": {"waystone": 1, "large": 2}}))
        self.assertEqual(p.head, "이번 판 약 0.82 div · 164 카오스")
        self.assertEqual(p.lines, ["아이템 13칸", "뺀 것 3: 경로석 1 · 장비 2", "시세 기준 2시간 전", "답하지 않으면 저장됩니다."])

    def test_left_out_reads_like_the_statistics(self):
        """뺀 것은 통계와 같은 글이고, 종류가 많으면 옆 창 폭을 넘지 않게 나눈다."""
        for kinds in ({"waystone": 2, "large": 1}, {"tablet": 1}, {"unusable": 12, "remembered": 10, "large": 10}):
            self.assertEqual(value_view.cells(value({"excluded": kinds})["run"]), ["아이템 13칸", report.excluded_text(kinds)])
        every = {k: 12 for k, _ in value_view.KINDS}
        rows = value_view.cells(value({"unknown": 12, "excluded": every})["run"])
        self.assertEqual(rows[0], "아이템 13칸 · 모름 12칸")
        self.assertEqual(" · ".join(rows[1:]), report.excluded_text(every))
        self.assertEqual(len(rows), 3)
        self.assertEqual(value_view.cells(value()["run"]), ["아이템 13칸"])

    def test_at_least(self):
        p = self.popup(value({"unknown": 6, "divine": 0.31, "chaos": 62.0}))
        self.assertEqual(p.head, "이번 판 약 0.31 div · 62 카오스 이상")
        self.assertIn("모름 6칸은 값에 들어가지 않았습니다. 통계의 [정리할 것]에서 정하면 반영됩니다.", p.lines)
        self.assertIn(" 이상", self.popup(value({"unpriced": 1})).head)

    def test_nothing_known_is_not_called_zero(self):
        p = self.popup(value({"unknown": 6, "divine": 0.0, "chaos": 0.0, "items": 0}))
        self.assertEqual((p.head, p.lines[0]), ("", value_view.NOTHING))
        self.assertEqual(self.popup(value({"divine": 0.0, "chaos": 0.0, "items": 0})).head, "이번 판 약 0.00 div")
        self.assertEqual(self.popup(value({"divine": 0.004, "chaos": 0.8})).head, "이번 판 약 0.01 div 미만 · 1 카오스")

    def test_reasons(self):
        p = self.popup({"state": "marks"})
        self.assertEqual((p.lines[1], p.extra), (value_view.REASONS["marks"], [("숫자 알려 주기", "glyphs")]))
        for state in ("prices", "data", "updating", "stats", "failed"):
            p = self.popup({"state": state})
            self.assertEqual((p.head, p.lines[1], p.extra), ("", value_view.REASONS[state], []))
        self.assertTrue(self.popup(value({"unknown": 6, "divine": 0.0}, without=True)).extra)

    def test_saved_popup_stays_until_the_value(self):
        ev = dict(self.EV, ask=False)
        p = value_view.saved_popup(value_view.PENDING, ev, 6)
        self.assertEqual((p.title, p.seconds, p.buttons), ("저장됨", None, []))
        p = value_view.saved_popup(value(), ev, 6, NOW)
        self.assertEqual((p.title, p.seconds, p.head), ("저장됨", 6, "이번 판 약 0.82 div · 164 카오스"))
        p = value_view.saved_popup({"state": "prices"}, ev, 6)
        self.assertEqual((p.title, p.lines), ("캡처했습니다 · 아이템 14칸", [value_view.REASONS["prices"]]))

    def test_age(self):
        for at, want in (("2026-12-09 21:29:40", "방금"), ("2026-12-09 20:55:00", "35분 전"), ("2026-12-09 19:20:00", "2시간 전"),
                         ("2026-12-06 19:20:00", "3일 전"), ("2026-12-09 22:00:00", "방금"), (None, "모름")):
            self.assertEqual(value_view.age(at, NOW), want)

    def box(self, v, last=None, **kw):
        status = {"in_map": False, "last_run": dict({"id": 1, "status": "completed", "captures": 1, "occupied": 14}, **(last or {}))}
        return value_view.box(kw.get("now_box", (view.OK, "캡처됨 · 14칸", "다음 경로석")), dict(status, **kw.get("status", {})), v, NOW)

    def test_panel(self):
        kind, title, note, small, learn = self.box(value({"unknown": 1}, {"unknown": 1}))
        self.assertEqual((kind, title), (view.OK, "캡처됨 · 이번 판 0.82 div 이상"))
        self.assertEqual(note.split("\n"), ["이번 판  6분 12초 · 0.82 div 이상", "이 묶음 3판  18분 40초 · 2.41 div 이상",
                                            "시간당  7.7 div 이상", "다음 경로석"])
        self.assertEqual((small, learn), ("모름 1칸은 값에 들어가지 않았습니다 · 시세 2시간 전", False))
        self.assertIn("분석 전 판 2개는 뺐습니다", self.box(value(batch={"unanalyzed": 2}))[3])
        full = self.box(value(), now_box=(view.NOW, "판 10개를 채웠습니다", "묶음을 끝내려면 Ctrl+F3"))
        self.assertEqual((full[0], full[1], full[2].split("\n")[-1]), (view.NOW, "판 10개를 채웠습니다", "묶음을 끝내려면 Ctrl+F3"))
        self.assertIn("이번 판  6분 12초", full[2])

    def test_panel_without_a_value(self):
        plain = (view.OK, "캡처됨 · 14칸", "다음 경로석", "", False)
        self.assertEqual(self.box(None), plain)
        self.assertEqual(self.box(value(), {"id": 2}), plain)               # 다른 판의 값은 보이지 않는다
        self.assertEqual(self.box(value(), status={"in_map": True}), plain)
        self.assertTrue(self.box({"state": "marks"})[4])
        self.assertIn("계산 중", self.box(value_view.PENDING)[2])
        due = (view.NOW, "보상을 캡처하세요", "인벤토리를 열고 F3")
        self.assertEqual(self.box(value(), now_box=due)[:3], due)
        self.assertIsNone(value_view.box(None, {}, value()))


if __name__ == "__main__":
    unittest.main()
