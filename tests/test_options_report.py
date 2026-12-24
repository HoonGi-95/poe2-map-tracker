"""옵션 분석(tracker/options_report.py). 사용자의 기록이 아니라 메모리 DB와 가짜 기록으로 시험한다."""
import json
import os
import random
import shutil
import subprocess
import unittest

from tracker import options_report as opt
from tracker import report, webdata
from tracker.pricing import PriceBasis
from tracker.store import Store

import options_fixture as fx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tablet(key, *mods):
    return {"name": key, "base": key, "tablet_type": key, "tablet_key": key,
            "mods": [{"template": t, "text": t.replace("#", str(v)), "values": [v]} for t, v in mods]}


def waystone(*mods):
    return {"tier": 15, "mods": [{"template": t, "text": t.replace("#", str(v)), "values": [v]} for t, v in mods]}


class Small(unittest.TestCase):
    """손으로 계산할 수 있는 작은 기록."""

    def setUp(self):
        self.store = Store(":memory:", "Standard")
        self.db = self.store.db
        self.basis = fx.basis()
        self.batches = {}

    def batch(self, *tablets, league="Standard"):
        bid = self.db.execute("INSERT INTO batches (started_at, league, closed_at) VALUES ('t', ?, 't')",
                              (league,)).lastrowid
        for t in tablets:
            self.db.execute("INSERT INTO tablets (league, batch_id, registered_at, text, same_key, info)"
                            " VALUES (?, ?, 't', 'x', 'k', ?)", (league, bid, json.dumps(t, ensure_ascii=False)))
        return bid

    def add_run(self, bid, seconds, count, way=None, analyzed=True, status="completed", captures=1):
        """mock-currency-a(0.0005 div) 대신 계산하기 쉬운 mock-currency-g(0.17 div)를 count개."""
        rid = self.db.execute(
            "INSERT INTO runs (batch_id, area, seed, level, started_at, seconds, status, waystone_info)"
            " VALUES (?, 'MapX', 1, 80, 't', ?, ?, ?)",
            (bid, seconds, status, json.dumps(way) if way else None)).lastrowid
        for i in range(captures):
            cid = self.db.execute("INSERT INTO captures (run_id, taken_at, image, grid, analyzed_at) VALUES"
                                  " (?, 't', 'x.png', ?, ?)", (rid, fx.GRID, "t" if analyzed or i else None)).lastrowid
            self.db.execute("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count)"
                            " VALUES (?, 0, 0, 'mock-currency-g', 'Currency', 'g', ?)", (cid, count))
            self.db.execute("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count)"
                            " VALUES (?, 0, 1, NULL, NULL, NULL, NULL)", (cid,))       # 모름 칸은 가치 없음
        return rid

    def build(self, basis=None):
        return opt.build(self.db, self.basis if basis is None else basis)

    def option(self, rep, kind, template):
        return next(o for o in rep["options"] if o["kind"] == kind and o["template"] == template)

    def test_attach_and_compare(self):
        a = self.batch(tablet("서판가", ("몬스터 #% 증가", 10)))
        b = self.batch()                                     # 서판 없는 묶음도 '없는 판'
        self.add_run(a, 3600, 10, waystone(("무리 #% 증가", 20)))      # 1.7 div, 1시간
        self.add_run(a, 1800, 10)                                # 경로석 없음
        self.add_run(b, 3600, 5, waystone(("무리 #% 증가", 30), ("생명력 #% 증가", 40)))
        self.add_run(b, 3600, 1, waystone(("생명력 #% 증가", 50)))
        rep = self.build()["Standard"]
        self.assertEqual(rep["all"]["runs"], 4)
        mod = self.option(rep, "tablet", "몬스터 #% 증가")
        self.assertEqual((mod["with"]["runs"], mod["with"]["batches"]), (2, 1))   # 서판 옵션은 묶음의 모든 판에
        self.assertAlmostEqual(mod["with"]["divine_per_hour"], 3.4 / 1.5)
        self.assertEqual(mod["without"]["runs"], 2)
        self.assertAlmostEqual(mod["without"]["divine_per_hour"], 1.02 / 2)
        self.assertAlmostEqual(mod["diff"], 3.4 / 1.5 - 0.51)
        self.assertAlmostEqual(mod["ratio"], (3.4 / 1.5) / 0.51)
        self.assertEqual(mod["ranges"], [[10, 10]])
        kind = self.option(rep, "tablet_type", "서판가")
        self.assertEqual(kind["with"]["runs"], 2)
        self.assertEqual(kind["label"], "서판가")
        # 경로석 옵션: 그 판에만. '없는 판'은 경로석을 등록한 판 중에서만(등록 안 한 판 a의 두 번째는 빠짐)
        crowd = self.option(rep, "waystone", "무리 #% 증가")
        self.assertEqual((crowd["with"]["runs"], crowd["without"]["runs"]), (2, 1))
        self.assertEqual(crowd["ranges"], [[20, 30]])
        self.assertEqual(rep["waystone_registered"]["runs"], 3)
        self.assertTrue(all(o["few"] for o in rep["options"]))          # 10판 미만
        self.assertFalse(any(o["clear"] for o in rep["options"]))

    def test_per_run_by_hand(self):
        """판당 시간·판당 가치(사용자 결정 2026-12-12): test_attach_and_compare와 같은 기록을 손으로 계산한 값."""
        a = self.batch(tablet("서판가", ("몬스터 #% 증가", 10)))
        b = self.batch()
        self.add_run(a, 3600, 10, waystone(("무리 #% 증가", 20)))      # 1.7 div
        self.add_run(a, 1800, 10)                                # 1.7 div
        self.add_run(b, 3600, 5, waystone(("무리 #% 증가", 30), ("생명력 #% 증가", 40)))     # 0.85 div
        self.add_run(b, 3600, 1, waystone(("생명력 #% 증가", 50)))                          # 0.17 div
        rep = self.build()["Standard"]
        self.assertAlmostEqual(rep["all"]["seconds_per_run"], 12600 / 4)
        self.assertAlmostEqual(rep["all"]["divine_per_run"], 4.42 / 4)
        self.assertAlmostEqual(rep["all"]["chaos_per_run"], rep["all"]["chaos"] / 4)
        mod = self.option(rep, "tablet", "몬스터 #% 증가")
        self.assertAlmostEqual(mod["with"]["seconds_per_run"], 2700)        # (3600 + 1800) / 2
        self.assertAlmostEqual(mod["without"]["seconds_per_run"], 3600)
        self.assertAlmostEqual(mod["with"]["divine_per_run"], 1.7)
        self.assertAlmostEqual(mod["without"]["divine_per_run"], 0.51)
        sec, div = mod["per_run_seconds"], mod["per_run_divine"]
        self.assertAlmostEqual(sec["diff"], -900)
        self.assertAlmostEqual(sec["ratio"], 0.75)
        self.assertAlmostEqual(div["diff"], 1.19)
        self.assertAlmostEqual(div["ratio"], 1.7 / 0.51)
        # 묶음이 한쪽에 하나뿐이라 구간은 없다(시간당 가치와 같은 규칙)
        self.assertEqual((sec["interval"], sec["clear"], div["interval"], div["clear"]), (None, False, None, False))
        crowd = self.option(rep, "waystone", "무리 #% 증가")      # 경로석: 등록한 판 중에서
        self.assertAlmostEqual(crowd["per_run_seconds"]["diff"], 3600 - 3600)
        self.assertAlmostEqual(crowd["per_run_divine"]["diff"], (1.7 + 0.85) / 2 - 0.17)
        self.assertAlmostEqual(rep["combos"][0]["seconds_per_run"] + rep["combos"][1]["seconds_per_run"], 2700 + 3600)

    def test_per_run_time_without_prices(self):
        """시세가 없어도 판당 시간은 비교하고, 판당 가치는 비워 둔다."""
        for i in range(3):
            self.add_run(self.batch(tablet("서판가")), 600 + i, 1)
            self.add_run(self.batch(), 300 + i, 1)
        rep = self.build(PriceBasis())["Standard"]
        o = self.option(rep, "tablet_type", "서판가")
        self.assertAlmostEqual(o["per_run_seconds"]["diff"], 300)
        self.assertAlmostEqual(o["per_run_seconds"]["ratio"], 601 / 301)
        self.assertIsNotNone(o["per_run_seconds"]["interval"])
        self.assertEqual(o["per_run_divine"], {"diff": None, "ratio": None, "interval": None, "clear": False})
        self.assertIsNone(o["with"]["divine_per_run"])
        self.assertIsNone(o["interval"])

    def test_same_runs_as_report(self):
        """판 집합과 합계, 서판 조합 비교가 report.collect·report.combos와 같다(분석 전 판, 캡처 없는 판, 뺀 판)."""
        fx.synthetic(self.db, batches=12, runs_per_batch=6, unanalyzed_every=5)
        b = self.batch()
        self.add_run(b, 100, 1, analyzed=False, captures=2)       # 캡처 둘 중 하나만 분석 -> 분석 전
        self.db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, seconds, status)"
                        " VALUES (?, 'MapX', 1, 80, 't', 50, 'skipped')", (b,))
        self.add_run(self.batch(), 100, 2, status="active")       # 완료 판이 아님
        rep = self.build()["Standard"]
        rows = report.collect(self.db, self.basis)["Standard"]
        counted = [r for bt in rows for r in bt.counted]
        self.assertEqual(rep["all"]["runs"], len(counted))
        self.assertAlmostEqual(rep["all"]["seconds"], sum(r.seconds for r in counted))
        self.assertAlmostEqual(rep["all"]["divine"], sum(r.divine for r in counted))
        self.assertAlmostEqual(rep["all"]["chaos"], sum(r.chaos for r in counted))
        self.assertEqual(rep["unanalyzed_runs"], sum(bt.unanalyzed for bt in rows))
        self.assertGreater(rep["unanalyzed_runs"], 1)
        want = report.combos(rows)
        self.assertEqual([c["label"] for c in rep["combos"]], [c.label for c in want])
        for got, c in zip(rep["combos"], want):
            self.assertEqual((got["batches"], got["runs"], got["unanalyzed_runs"]), (len(c.batches), c.runs, c.unanalyzed))
            self.assertAlmostEqual(got["divine_per_hour"], c.per_hour(c.divine))

    def test_reads_needed_columns_in_a_few_queries(self):
        """묶음·판 수와 상관없이 질의 몇 개로, 필요한 열만 읽는다(판마다 질의하지 않고 SELECT *도 없다)."""
        fx.synthetic(self.db, batches=8, runs_per_batch=5)
        queries = []
        self.db.set_trace_callback(queries.append)
        self.addCleanup(self.db.set_trace_callback, None)
        self.build()
        self.assertEqual(len(queries), 4, queries)
        self.assertFalse([q for q in queries if "*" in q.split("FROM")[0].replace("COUNT(", "")])
        self.assertTrue(any("GROUP BY c.run_id, w.category, w.item_id" in q for q in queries))

    def test_without_prices_only_counts(self):
        a = self.batch(tablet("서판가", ("몬스터 #% 증가", 10)))
        self.add_run(a, 100, 1)
        self.add_run(self.batch(), 100, 1)
        rep = self.build(PriceBasis())["Standard"]
        self.assertFalse(rep["priced"])
        o = self.option(rep, "tablet", "몬스터 #% 증가")
        self.assertIsNone(o["with"]["divine"])
        self.assertEqual((o["diff"], o["ratio"], o["interval"], o["top_excluded"]), (None, None, None, None))
        self.assertEqual(o["with"]["runs"], 1)
        self.assertIsNone(rep["combos"][0]["divine_per_hour"])

    def test_min_unit_price_is_applied(self):
        self.add_run(self.batch(), 3600, 10)
        self.assertAlmostEqual(opt.build(self.db, self.basis, 0.2)["Standard"]["all"]["divine"], 0.0)
        self.assertAlmostEqual(opt.build(self.db, self.basis, 0.1)["Standard"]["all"]["divine"], 1.7)

    def test_leagues_are_separate(self):
        self.add_run(self.batch(tablet("서판가", ("몬스터 #% 증가", 10))), 100, 1)
        self.add_run(self.batch(tablet("서판나", ("피해 #% 증가", 10)), league="Hardcore"), 100, 1)
        got = self.build()
        self.assertEqual(sorted(got), ["Hardcore", "Standard"])
        self.assertEqual({o["template"] for o in got["Hardcore"]["options"]}, {"서판나", "피해 #% 증가"})
        self.assertFalse(got["Hardcore"]["priced"])          # 가짜 시세는 Standard만

    def test_unrecorded_leagues_are_one(self):
        """리그가 NULL인 묶음과 ""인 묶음은 report.collect처럼 하나('리그 기록 없음')로 합친다."""
        a = self.db.execute("INSERT INTO batches (started_at, league, closed_at) VALUES ('t', NULL, 't')").lastrowid
        b = self.batch(tablet("서판가"), league="")
        self.add_run(a, 100, 1)
        self.add_run(b, 100, 1)
        got = self.build()
        self.assertEqual(list(got), [""])
        self.assertEqual(got[""]["all"]["runs"], 2)
        self.assertEqual(len(report.collect(self.db, self.basis)["(리그 기록 없음)"]), 2)

    def test_option_seen_only_on_unanalyzed_runs_is_left_out(self):
        self.add_run(self.batch(), 100, 1, waystone(("무리 #% 증가", 20)), analyzed=False)
        self.add_run(self.batch(), 100, 1)
        rep = self.build()["Standard"]
        self.assertEqual(rep["options"], [])
        self.assertEqual(rep["unanalyzed_runs"], 1)

    def test_broken_info_is_ignored(self):
        bid = self.batch()
        self.db.execute("INSERT INTO tablets (league, batch_id, registered_at, text, same_key, info)"
                        " VALUES ('Standard', ?, 't', 'x', 'k', '{bad')", (bid,))
        rid = self.add_run(bid, 100, 1)
        self.db.execute("UPDATE runs SET waystone_info='[1, 2]' WHERE id=?", (rid,))
        rep = self.build()["Standard"]
        self.assertEqual(rep["options"], [])
        self.assertEqual(rep["waystone_registered"]["runs"], 0)

    def test_top_run_reference(self):
        a = self.batch(tablet("서판가"))
        for count in (1, 1, 50):                           # 큰 드롭 하나
            self.add_run(a, 3600, count)
        for count in (1, 2):
            self.add_run(self.batch(), 3600, count)
        o = self.option(self.build()["Standard"], "tablet_type", "서판가")
        t = o["top_excluded"]
        self.assertAlmostEqual(o["with"]["divine_per_hour"], 52 * 0.17 / 3)   # 큰 드롭은 빼지 않는다
        self.assertAlmostEqual(t["with_divine_per_hour"], 0.17)
        self.assertAlmostEqual(t["without_divine_per_hour"], 0.17)
        self.assertAlmostEqual(t["with_run_divine"], 50 * 0.17)
        self.assertAlmostEqual(t["diff"], 0.0)


class PerHourUnchanged(unittest.TestCase):
    """판당 지표(2026-12-12)를 더하기 전과 시간당 가치의 값이 같다: 더하기 전 코드로 계산한 결과의 지문(sha256).
    가짜 기록 둘: 모의 화면의 기록(묶음 24, 부트스트랩)과 묶음 150(BOOT_CAP을 넘어 정규 근사)."""
    FIELDS = ("id", "kind", "template", "diff", "ratio", "interval", "clear", "few", "top_excluded")
    BEFORE = {"mock": ("bad3c8de9f8037691bca519390487ef1ae72fdc82955d362b2da4f35a8e5dcf8",
                       dict(batches=24, runs_per_batch=10, seed=20261209)),
              "b150": ("8075e5fd79f86c9db8f1488b91f7ee8c0683574a896dc8ed5510e657d669422c",
                       dict(batches=150, runs_per_batch=6, seed=5))}

    def test_same_as_before(self):
        import hashlib
        for name, (want, kw) in self.BEFORE.items():
            store = Store(":memory:", "Standard")
            fx.synthetic(store.db, **kw)
            rep = opt.build(store.db, fx.basis())["Standard"]
            rows = [dict({k: o[k] for k in self.FIELDS}, w=o["with"]["divine_per_hour"], wo=o["without"]["divine_per_hour"])
                    for o in rep["options"]]
            got = hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            self.assertEqual(got, want, name)
            self.assertEqual(len(rows), 14)


class Interval(unittest.TestCase):
    def make(self, values, first_batch=1, per_batch=5, seconds=600.0):
        """판들. per_batch개씩 같은 묶음(first_batch부터)."""
        out = []
        for i, v in enumerate(values):
            r = opt._Run(i, first_batch + i // per_batch, seconds)
            r.divine = v
            out.append(r)
        return out

    def test_fixed_seed_and_order_free(self):
        rng = random.Random(3)
        a = self.make([rng.uniform(0, 2) for _ in range(40)])
        b = self.make([rng.uniform(0, 1) for _ in range(60)], first_batch=100)
        first = opt.interval(a, b, "tablet\n몬스터 #%")
        opt.interval(a, b, "다른 옵션")                       # 다른 옵션을 먼저 계산해도
        self.assertEqual(opt.interval(a, b, "tablet\n몬스터 #%"), first)
        self.assertLess(first[0], first[1])
        diff = opt.group(a, True)["divine_per_hour"] - opt.group(b, True)["divine_per_hour"]
        self.assertTrue(first[0] < diff < first[1])
        self.assertGreater(first[0], 0)                       # 평균 6 대 3 div/시간이면 구간이 0을 넘는다

    def test_batch_is_the_unit(self):
        """같은 묶음의 판이 함께 움직이면(묶음 수준 차이) 판이 많아도 구간이 좁아지지 않는다."""
        rng = random.Random(7)
        def side(first):
            values = []
            for _ in range(4):                                 # 묶음 4개, 묶음마다 판 25개
                level = rng.uniform(0.5, 1.5)
                values += [level * (1 + rng.gauss(0, 0.05)) for _ in range(25)]
            return self.make(values, first, per_batch=25)
        a, b = side(1), side(100)
        clustered = opt.interval(a, b, "x")
        for i, r in enumerate(a + b):                          # 같은 값을 판마다 다른 묶음으로 두면 좁다
            r.batch = 1000 + i
        per_run = opt.interval(a, b, "x")
        self.assertGreater(clustered[1] - clustered[0], 3 * (per_run[1] - per_run[0]))

    def test_mixed_batches_move_together(self):
        """경로석 옵션처럼 한 묶음에 두 쪽 판이 섞여 있으면 묶음 수준이 같이 움직여 차이가 흔들리지 않는다."""
        rng = random.Random(8)
        w, wo = [], []
        for b in range(12):
            level = rng.uniform(0.3, 3.0)                      # 묶음 차이가 아주 크다
            for k in range(10):
                r = opt._Run(len(w) + len(wo), b, 600.0)
                r.divine = level * (1.5 if k % 2 else 1.0)     # 옵션이 있는 판은 1.5배
                (w if k % 2 else wo).append(r)
        iv = opt.interval(w, wo, "x")
        self.assertGreater(iv[0], 0)

    def test_large_pool_uses_normal_approximation(self):
        rng = random.Random(4)
        a = self.make([rng.uniform(0, 1) for _ in range(800)], per_batch=2)          # 묶음 400
        b = self.make([rng.uniform(0, 1) for _ in range(600)], 5000, per_batch=2)    # 묶음 300
        normal = opt.interval(a, b, "x")
        self.assertLess(normal[0], 0)
        self.assertGreater(normal[1], 0)
        # 같은 판들로 실제로 다시 뽑으면 비슷하다(반복 400번의 흔들림을 줄이려고 둘 다 2,000번)
        cap, reps = opt.BOOT_CAP, opt.BOOT_REPS
        try:
            opt.BOOT_REPS = 2000
            normal = opt.interval(a, b, "x")
            opt.BOOT_CAP = 10 ** 6
            boot = opt.interval(a, b, "x")
        finally:
            opt.BOOT_CAP, opt.BOOT_REPS = cap, reps
        width = boot[1] - boot[0]
        for x, y in zip(normal, boot):
            self.assertAlmostEqual(x, y, delta=0.05 * width)

    def test_per_run_intervals(self):
        """판당 시간·판당 가치의 구간: 시간당 가치와 같은 표본(같은 씨앗, 한 번 뽑기)이고 시간당 구간은 interval()과 같다.
        정규 근사(묶음이 BOOT_CAP보다 많을 때)에서도 세 지표가 나온다."""
        rng = random.Random(11)
        def side(first, n, slow, rich):
            out = []
            for i in range(n * 5):
                r = opt._Run(first * 1000 + i, first + i // 5, rng.uniform(200, 300) * slow)
                r.divine = rng.uniform(0.5, 1.5) * rich
                out.append(r)
            return out
        a, b = side(1, 12, 1.3, 1.0), side(100, 12, 1.0, 1.0)      # 있는 쪽이 30% 오래 걸리고 보상은 같다
        ivs = opt.intervals(a, b, "x")
        self.assertEqual(ivs[opt.HOUR], opt.interval(a, b, "x"))
        sec = ivs[opt.RUN_SECONDS]
        want = opt.group(a, True)["seconds_per_run"] - opt.group(b, True)["seconds_per_run"]
        self.assertTrue(0 < sec[0] < want < sec[1])                 # 시간은 뚜렷하게 늘고
        div = ivs[opt.RUN_DIVINE]
        self.assertTrue(div[0] < 0 < div[1])                        # 판당 가치는 차이가 없다
        self.assertLess(ivs[opt.HOUR][1], 0)                        # 그래서 시간당 가치는 준다
        many_a, many_b = side(1, 80, 1.3, 1.0), side(500, 80, 1.0, 1.0)     # 묶음 160 > BOOT_CAP
        big = opt.intervals(many_a, many_b, "x")
        self.assertTrue(all(big[m] for m in opt.METRICS))
        self.assertGreater(big[opt.RUN_SECONDS][0], 0)
        self.assertEqual(big[opt.HOUR], opt.interval(many_a, many_b, "x"))

    def test_too_few_batches(self):
        # 어느 쪽이든 판이 든 묶음이 2개 미만이면 구간이 없다
        self.assertIsNone(opt.interval(self.make([1.0, 2.0]), self.make([1.0] * 30, 9), "x"))
        self.assertIsNotNone(opt.interval(self.make([1.0, 2.0], per_batch=1), self.make([1.0, 3.0], 9, per_batch=1), "x"))

    def test_t_quantile(self):
        self.assertAlmostEqual(opt.t975(1), 12.706)
        self.assertAlmostEqual(opt.t975(11), (2.228 + 2.179) / 2)
        self.assertLess(opt.t975(1000), 1.963)

    def test_no_effect_is_rarely_clear(self):
        """리뷰 #34의 재현(묶음 수준 sd 0.4, 판 잡음 0.15, 효과 0)에서 '뚜렷함'이 95% 구간에 맞게 드물다.
        판 단위로 다시 뽑던 예전에는 한쪽 묶음 5개에서 58%였다. 전체 표는 tests/options_sim.py."""
        import options_sim
        rate, _ = options_sim.clear_rate(5, sims=120)
        self.assertLess(rate, 0.12)
        # 한쪽 묶음이 적고 다른 쪽이 많을 때(리뷰 #34 다시: 3/20 14%, 4/40 13%, 10/60 8%였다)
        for m, other in ((4, 40), (10, 60), (5, 5)):
            rate, _ = options_sim.clear_rate(m, sims=150, other=other, seed=11)
            self.assertLess(rate, 0.12, (m, other))
        # 3/20·3/3은 표본 적음(clear 없음). 구간만 보면 3/20에서 0을 포함하지 않음이 7~10%라 묶음 4개부터 본다
        self.assertEqual(options_sim.clear_rate(3, sims=30, other=3)[0], 0)
        self.assertEqual(options_sim.clear_rate(3, sims=30, other=20)[0], 0)   # 서판 옵션은 한쪽 묶음 4개 미만이면 표본 적음


class Few(unittest.TestCase):
    def g(self, runs, batches):
        return {"runs": runs, "batches": batches}

    def test_rules(self):
        self.assertTrue(opt.few(self.g(30, 3), self.g(30, 20), opt.TABLET))         # 서판: 한쪽 묶음 4개 미만
        self.assertFalse(opt.few(self.g(30, 4), self.g(30, 4), opt.TABLET_TYPE))
        self.assertTrue(opt.few(self.g(9, 5), self.g(30, 5), opt.TABLET))           # 판 10 미만
        self.assertFalse(opt.few(self.g(10, 2), self.g(10, 2), opt.WAYSTONE))      # 경로석: 묶음 2개면 된다
        self.assertTrue(opt.few(self.g(10, 1), self.g(30, 5), opt.WAYSTONE))
        self.assertTrue(opt.few(self.g(30, 5), self.g(9, 5), opt.WAYSTONE))


class Site(unittest.TestCase):
    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = os.path.join(tmp.name, "stats")
        self.store = Store(":memory:", "Standard")
        fx.synthetic(self.store.db, batches=6, runs_per_batch=5)
        self.builder = webdata.Builder(self.store.db, fx.basis(), "Standard", 0.0, tmp.name, "../captures/")

    def read(self):
        with open(os.path.join(self.out, "options.js"), encoding="utf-8") as f:
            text = f.read()
        return json.loads(text[text.index("= ") + 2:].strip().rstrip(";"))

    def test_options_file(self):
        index = webdata.write_site(self.out, os.path.join(ROOT, "web"), self.builder, "2026-12-10 12:00:00")
        names = os.listdir(self.out)
        for name in ("options.js", "options-view.js", "options.css"):
            self.assertIn(name, names)
        self.assertNotIn("mock-options.js", names)          # 모의 데이터는 넣지 않는다
        with open(index, encoding="utf-8") as f:
            page = f.read()
        self.assertIn('<script src="options-view.js"></script>', page)
        data = self.read()
        self.assertEqual(data["generated_at"], "2026-12-10 12:00:00")
        rep = data["leagues"]["Standard"]
        self.assertEqual(rep["league"], "Standard")
        self.assertEqual(rep["prices"]["state"], "fresh")
        self.assertEqual(rep["all"]["runs"], opt.build(self.store.db, fx.basis())["Standard"]["all"]["runs"])
        self.assertEqual(data["settings"]["bootstrap_reps"], opt.BOOT_REPS)
        with open(os.path.join(self.out, "options.js"), encoding="utf-8") as f:
            text = f.read()
        for external in ("http://", "https://"):
            self.assertNotIn(external, text)

    def test_mock_file_is_current(self):
        """web/mock-options.js가 지금 계산 방식으로 만든 것과 같다(다르면 python tests/options_fixture.py)."""
        with open(os.path.join(ROOT, "web", "mock-options.js"), encoding="utf-8") as f:
            text = f.read().replace("\r\n", "\n")
        self.assertEqual(text, fx.mock_file_text())

    @unittest.skipUnless(shutil.which("node"), "node가 없음")
    def test_api_options_in_node(self):
        """api.js의 static·모의 구현이 옵션 분석 파일을 필요할 때 한 번만 읽어 리그의 응답을 돌려준다."""
        webdata.write_site(self.out, os.path.join(ROOT, "web"), self.builder, "2026-12-10 12:00:00")
        script = r"""
const fs = require("fs"), vm = require("vm");
function load(dir, files, search) {
  const ctx = { window: { addEventListener() {} }, URL, URLSearchParams, setTimeout, console };
  ctx.window.location = { href: "file:///x", search };
  const loaded = [];
  ctx.document = { createElement: () => ({}), head: { append(s) {
    loaded.push(s.src);
    setTimeout(() => { try { vm.runInContext(fs.readFileSync(dir + "/" + s.src, "utf8"), ctx); } catch (e) { s.onerror(); return; } s.onload(); }, 0);
  } } };
  vm.createContext(ctx);
  ctx.window.document = ctx.document;
  vm.runInContext("var window = this.window; var document = this.document;", ctx);
  for (const f of files) vm.runInContext(fs.readFileSync(dir + "/" + f, "utf8"), ctx);
  return { api: ctx.window.TrackerAPI, loaded, ctx };
}
(async () => {
  const out = {};
  const s = load(process.argv[1], ["data.js", "api.js"], "");
  const a = await s.api.options();
  out.static = [a.league, a.all.runs, a.options.length > 0, a.settings.min_runs, a.prices.state];
  const other = await s.api.options("Nope");
  out.other = [other.options.length, other.all, other.prices.state];
  out.staticLoaded = s.loaded;
  const m = load(process.argv[2], ["mock-data.js", "api.js"], "");
  const mo = await m.api.options();
  out.mock = [mo.league, mo.priced, mo.options.length > 0, mo.prices.state];
  const n = load(process.argv[2], ["mock-data.js", "api.js"], "?mock=none");
  const no = await n.api.options();
  out.none = [no.priced, no.prices.state, no.options[0].diff];
  const e = load(process.argv[2], ["mock-data.js", "api.js"], "?mock=empty");
  const eo = await e.api.options();
  out.empty = [eo.league, eo.options.length];
  console.log(JSON.stringify(out));
})();
"""
        got = subprocess.run(["node", "-e", script, self.out, os.path.join(ROOT, "web")], capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
        self.assertEqual(got.returncode, 0, got.stderr)
        out = json.loads(got.stdout)
        self.assertEqual(out["static"][0], "Standard")
        self.assertTrue(out["static"][2])
        self.assertEqual(out["static"][3:], [opt.MIN_RUNS, "fresh"])
        self.assertEqual(out["other"], [0, None, "none"])
        self.assertEqual(out["staticLoaded"], ["options.js"])     # 두 번 불러도 한 번만 읽는다
        self.assertEqual(out["mock"], ["Standard", True, True, "fresh"])
        self.assertEqual(out["none"], [False, "none", None])
        self.assertEqual(out["empty"], ["Hardcore", 0])


if __name__ == "__main__":
    unittest.main()
