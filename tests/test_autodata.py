"""아이템 데이터 자동 받기(사용자 결정 2026-12-10): 언제 받는지(datastate, menu.auto_update_plan), update-data의 진행 줄,
통계가 데이터 없이 분석을 미루는 것. 요청은 가짜(gamedata._get을 바꿈)이고 데이터 폴더는 임시 폴더다."""
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

from tracker import datastate, gamedata, menu, paths
from tracker import overlay_view as view
from tracker.png import write_png
from tracker.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = {"league": "Standard", "price_categories": ["Currency", "Runes"]}


def touch(path, data=b"{}"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class WhenToFetch(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def complete(self, league="Standard"):
        for name in (datastate.ITEMS, datastate.SIGS_META, datastate.SIGS_BIN):
            touch(os.path.join(self.root, name))
        for category in CFG["price_categories"]:
            touch(datastate.price_path(self.root, league, category))

    def test_no_item_data(self):
        self.assertFalse(datastate.ready(self.root))
        self.assertEqual(datastate.missing(self.root, CFG), "아이템 데이터가 없습니다")

    def test_complete_data_needs_nothing(self):
        self.complete()
        self.assertTrue(datastate.ready(self.root))
        self.assertIsNone(datastate.missing(self.root, CFG))

    def test_changed_league_without_its_price_lists(self):
        self.complete("Standard")
        self.assertEqual(datastate.missing(self.root, dict(CFG, league="Rise of the Abyssal")),
                         "리그 Rise of the Abyssal의 시세 항목이 없습니다")
        os.remove(datastate.price_path(self.root, "Standard", "Runes"))     # 항목 하나만 없어도
        self.assertIsNotNone(datastate.missing(self.root, CFG))

    def test_file_names_are_the_ones_gamedata_writes(self):
        data = gamedata.GameData(self.root)
        self.assertEqual(data._price_name("Hard core", "Currency")[1],
                         datastate.price_path(self.root, "Hard core", "Currency"))
        self.assertEqual((data.items_path, data.sigs_meta, data.sigs_bin),
                         tuple(os.path.join(self.root, n) for n in (datastate.ITEMS, datastate.SIGS_META,
                                                                     datastate.SIGS_BIN)))

    def test_plan(self):
        plan = menu.auto_update_plan
        self.assertIsNone(plan(None, True, False))
        self.assertEqual(plan("x", True, False), "start")            # 맵 밖임을 안다(은신처에 들어간 뒤)
        self.assertEqual(plan("x", False, False), "later")           # 맵 안이거나 아직 모름(켤 때): 기록 상태와 상관없이
        self.assertEqual(plan("x", True, True), "wait")              # 통계가 도는 중이면 끝난 뒤
        self.assertEqual(plan("x", True, False, "멈춤"), "blocked")   # 4xx 뒤
        self.assertEqual(plan("x", False, False, "멈춤"), "blocked")
        self.assertIsNone(plan(None, True, False, "멈춤"))


class UpdateProgress(unittest.TestCase):
    """update-data가 보내는 요청은 그대로이고, 진행만 더 알린다."""
    CFG = {"league": "Standard", "user_agent": "test", "request_delay_seconds": 0, "price_list_delay_seconds": 0,
           "price_list_min_age_minutes": 60, "price_list_url": "http://example.invalid/p/{league}/{type}",
           "name_table_url": "http://example.invalid/names", "price_categories": ["Currency", "Runes"],
           "inventory_grid": {"pitch": 20}}

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        icon = os.path.join(self.root, "icon.png")
        write_png(icon, 8, 8, [bytes([200, 30, 30, 255]) * 8] * 8)
        with open(icon, "rb") as f:
            png = f.read()
        os.remove(icon)
        names = [{"refName": f"Orb {i}", "name": f"오브 {i}", "icon": f"http://example.invalid/i/{i}.png"}
                 for i in range(12)]
        self.replies = {"http://example.invalid/names": "\n".join(json.dumps(n) for n in names).encode()}
        for cat, ids in (("Currency", range(0, 8)), ("Runes", range(8, 12))):
            self.replies[f"http://example.invalid/p/Standard/{cat}"] = json.dumps(
                {"items": [{"id": f"o{i}", "name": f"Orb {i}"} for i in ids]}).encode()
        for i in range(12):
            self.replies[f"http://example.invalid/i/{i}.png"] = png
        self.calls = []
        original = gamedata._get
        self.addCleanup(setattr, gamedata, "_get", original)
        gamedata._get = lambda url, ua, etag=None: (self.calls.append(url), (self.replies[url], None))[1]

    def test_same_requests_and_progress_lines(self):
        lines = []
        gamedata.GameData(self.root).update(self.CFG, log=lambda *_: None, progress=lines.append)
        self.assertEqual(sorted(self.calls), sorted(self.replies))      # 받는 대상은 그대로, 하나씩 한 번
        self.assertEqual(lines[:3], ["이름표", "시세 항목 1/2", "시세 항목 2/2"])
        self.assertEqual(lines[3], "아이콘 1/12")
        self.assertIn("아이콘 12/12", lines)
        self.assertEqual(lines[-1], "아이콘 서명 계산")
        self.assertLessEqual(len(lines), 3 + 11 + 1)                    # 아이콘은 10% 단위
        self.assertTrue(datastate.ready(self.root))
        self.assertIsNone(datastate.missing(self.root, self.CFG))
        self.calls.clear()
        gamedata.GameData(self.root).update(self.CFG, log=lambda *_: None)
        self.assertEqual(self.calls, ["http://example.invalid/names"])  # 아이콘·새 시세 항목은 다시 받지 않는다

    def test_update_data_command_prints_progress_and_one_line_failure(self):
        from tracker import __main__ as M
        with mock.patch.dict(os.environ, {paths.ENV: self.root}):
            out = io.StringIO()
            with redirect_stdout(out):
                M.update_data(self.CFG)
            self.assertIn(f"{M.PROGRESS} 아이콘 1/12", out.getvalue().splitlines())

            def fail(url, ua, etag=None):
                raise urllib.error.URLError("[WinError 10061] 연결 거부")
            gamedata._get = fail
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(SystemExit) as stop:
                M.update_data(self.CFG)
            self.assertEqual(stop.exception.code, 1)
            self.assertTrue(out.getvalue().strip().splitlines()[-1].startswith("아이템 데이터를 받지 못했습니다: "))


class FailureMemory(unittest.TestCase):
    """4xx로 끝난 받기를 기억해 자동 받기가 같은 요청을 되풀이하지 않는다(PR #22 리뷰). 요청은 가짜다."""
    CFG = dict(UpdateProgress.CFG, price_list_url="http://example.invalid/p?league={league}&type={type}")
    NOW = 1_800_000_000.0

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        env = mock.patch.dict(os.environ, {paths.ENV: self.data})
        env.start()
        self.addCleanup(env.stop)
        self.block = paths.path("update_block")
        self.calls = []
        original = gamedata._get
        self.addCleanup(setattr, gamedata, "_get", original)

    def fail_on(self, failing_url, code, headers=None):
        def get(url, ua, etag=None):
            self.calls.append(url)
            if url == failing_url:
                raise urllib.error.HTTPError(url, code, "fail", headers or {}, None)
            if url == self.CFG["name_table_url"]:
                return b"", None
            return b'{"items": []}', None
        gamedata._get = get

    def run_update(self, now):
        from tracker import __main__ as M
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            M.update_data(self.CFG, now=lambda: now)
        self.assertEqual(stop.exception.code, 1)
        return out.getvalue().strip().splitlines()[-1]

    def test_404_is_remembered_and_stops_automatic_retries_for_that_league(self):
        url = "http://example.invalid/p?league=Standard&type=Runes"
        self.fail_on(url, 404)
        last = self.run_update(self.NOW)
        self.assertIn("시세 항목 Runes(리그 Standard)에서 404", last)
        rec = datastate.read_block(self.block)
        self.assertEqual((rec["code"], rec["league"], rec["what"], rec["retry_until"]), (404, "Standard", "시세 항목 Runes", None))
        auto = datastate.blocked(rec, self.CFG, False, self.NOW + 86400)
        self.assertIn("리그를 바꾸거나 [설정]을 열었다 닫으면", auto)                 # 켤 때는 다시 보내지 않는다
        self.assertIsNone(datastate.blocked(rec, dict(self.CFG, league="Hardcore"), False, self.NOW))  # 리그를 바꿈
        self.assertIsNone(datastate.blocked(rec, self.CFG, True, self.NOW))           # 직접 받기([설정])

    def test_429_waits_for_retry_after_even_for_a_manual_fetch(self):
        self.fail_on(self.CFG["name_table_url"], 429, {"Retry-After": "600"})
        self.run_update(self.NOW)
        rec = datastate.read_block(self.block)
        self.assertEqual((rec["code"], rec["what"], rec["retry_until"]), (429, "이름표", self.NOW + 600))
        self.assertIn("전에는 다시 보내지 않습니다", datastate.blocked(rec, self.CFG, True, self.NOW + 599))
        self.assertIn("전에는 다시 보내지 않습니다", datastate.blocked(rec, dict(self.CFG, league="H"), False, self.NOW))
        self.calls.clear()
        last = self.run_update(self.NOW + 599)                  # 명령도 Retry-After 전에는 보내지 않는다
        self.assertEqual(self.calls, [])
        self.assertIn("전에는 다시 보내지 않습니다", last)
        self.assertIsNotNone(datastate.blocked(rec, self.CFG, False, self.NOW + 601))  # 지나도 자동으로는 멈춤
        self.assertIsNone(datastate.blocked(rec, self.CFG, True, self.NOW + 601))

    def test_success_clears_the_record_and_5xx_leaves_none(self):
        datastate.write_block(self.block, datastate.block_record(404, "u", None, self.CFG, self.NOW))
        self.fail_on(self.CFG["name_table_url"], 503, {"Retry-After": "60"})
        self.run_update(self.NOW)
        self.assertIsNone(datastate.read_block(self.block))     # 보낼 때 지우고, 5xx는 남기지 않는다(다음 실행에 한 번)

    def test_broken_deadline_is_no_deadline(self):
        """리뷰 재현(#47, 기존 문제): retry_until이 숫자가 아니면 TypeError로 끝나지 않고 기한 없음으로 본다."""
        for value in ("abc", "123", [1], {"a": 1}, True, None):
            self.assertIsNone(datastate.waiting({"code": 429, "retry_until": value}, self.NOW), value)
        datastate.write_block(self.block, {"code": 429, "what": "이름표", "league": "Standard", "retry_until": "abc"})
        self.fail_on(self.CFG["name_table_url"], 503)
        self.run_update(self.NOW)                               # 보내고(5xx) 끝 코드 1
        self.assertEqual(self.calls, [self.CFG["name_table_url"]])
        self.assertIsNone(datastate.read_block(self.block))     # 내 기록이라 지운다

    def test_retry_after_forms(self):
        self.assertEqual(datastate.retry_until("120", 1000.0), 1120.0)
        self.assertEqual(datastate.retry_until("Wed, 21 Oct 2015 07:28:00 GMT", 0), 1445412480.0)
        self.assertIsNone(datastate.retry_until("soon", 0))
        self.assertIsNone(datastate.retry_until(None, 0))
        self.assertEqual(datastate.what_failed("http://example.invalid/i/3.png", self.CFG), "아이콘")
        self.assertIsNone(datastate.read_block(os.path.join(self.data, "none.json")))


class WaitForOutsideMap(unittest.TestCase):
    """켤 때는 맵 밖인지 모른다. 지금 쓰인 로그에서 경로석 맵이 아닌 지역에 들어가는 것을 본 뒤에야 맵 밖으로 친다
    (사용자 결정 2026-12-10: 은신처, 마을, 캠페인 지역, 모르는 지역 모두 맵 밖. 폴링 없음)."""

    def setUp(self):
        from tracker import __main__ as M
        import json as _json
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            cfg = _json.load(f)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.follower = M.LogFollower(cfg, replay=False)
        self.follower.store = Store(os.path.join(tmp, "runs.sqlite"), "Standard")
        self.addCleanup(self.follower.store.db.close)
        self.calls = []
        self.follower.on_out = lambda: self.calls.append(self.follower.out_of_map())

    @staticmethod
    def area(name, seed=1):
        return f'2026/12/10 20:00:00 1 abc [DEBUG Client 1] Generating level 80 area "{name}" with seed {seed}'

    def test_unknown_until_a_live_area_line_outside_a_waystone_map(self):
        f = self.follower
        self.assertFalse(f.out_of_map())                         # 켤 때: 모름
        f.feed_lines([self.area("MapCrypt", 5)])                 # 경로석 맵: 맵 안
        self.assertFalse(f.out_of_map())
        self.assertTrue(f.in_waystone_map)
        self.assertEqual(self.calls, [])
        f.feed_lines([self.area("G1_1", 1)])                     # 캠페인 지역(몬스터가 있는 곳)도 맵 밖
        self.assertEqual(self.calls, [True])
        self.assertTrue(f.out_of_map())
        f.feed_lines([self.area("MapCrypt", 6)])
        self.assertFalse(f.out_of_map())                         # 다시 맵 안

    def test_every_area_but_a_waystone_map_is_outside(self):
        f = self.follower
        for name in ("G1_town", "HideoutFelled", "SomethingUnknown_42", "G3_10"):   # 마을, 은신처, 모르는 ID, 캠페인
            f.feed_lines([self.area("MapCrypt", 7)])
            self.assertFalse(f.out_of_map(), name)
            if name.startswith("Something"):        # 맵에서 바로 들어간 모르는 지역은 하위 지역이다(아래 시험)
                f.on_out, on_out = None, f.on_out
                f.feed_lines([self.area("HideoutFelled")])
                f.on_out = on_out
            f.feed_lines([self.area(name, 1)])
            self.assertTrue(f.out_of_map(), name)
            self.assertFalse(f.in_waystone_map, name)
        self.assertEqual(self.calls, [True] * 4)

    def test_area_inside_a_run_is_still_the_map(self):
        """판이 이어지는 하위 지역에서는 [통계]도 자동 받기도 하지 않는다(사용자 결정 2026-12-23). 기록이 꺼져 있어도 같다."""
        f = self.follower
        for home in ("MapCrypt", "ExpeditionLogBook_Atoll"):
            f.feed_lines([self.area(home, 7), self.area("ExpeditionSubArea_FakeBoss", 8)])
            self.assertTrue(f.in_waystone_map)
            self.assertFalse(f.out_of_map())
            for name in ("stats", "grid"):      # [보상 칸 정하기]도 같은 판정(게임을 가리는 창이 뜬다)
                self.assertIsNotNone(view.menu_refusal(name, {"in_map": f.in_waystone_map}), name)
            f.feed_lines([self.area(home, 7)])
            self.assertEqual(self.calls, [])
            f.feed_lines([self.area("HideoutFelled")])
            self.assertEqual(self.calls, [True])
            self.assertFalse(f.in_waystone_map)
            self.assertIsNone(view.menu_refusal("grid", {"in_map": f.in_waystone_map}))
            self.calls.clear()
        f.feed_lines([self.area("ExpeditionSubArea_FakeBoss", 8)])      # 판 없이 들어간 곳은 전처럼 맵 밖
        self.assertTrue(f.out_of_map())

    def test_area_inside_a_run_does_not_get_a_map_name(self):
        f = self.follower
        f.feed_lines([self.area("MapCrypt", 7), self.area("SubFake", 8),
                      "2026/12/10 20:00:01 1 abc [INFO Client 1] [SCENE] Set Source [가짜 방]"])
        self.assertIsNone(f.store.area_name("SubFake"))

    def test_first_area_line_decides(self):
        self.follower.feed_lines([self.area("G1_town", 1)])     # 켠 뒤 첫 지역 줄이 맵이 아니면 그때 한 번
        self.assertEqual(self.calls, [True])

    def test_stats_refusal_uses_the_same_judgement(self):
        f = self.follower
        f.feed_lines([self.area("MapCrypt", 8)])
        self.assertEqual(view.menu_refusal("stats", {"in_map": f.in_waystone_map}),
                         "경로석 맵 안입니다. 통계는 캡처 분석과 시세 받기로 무거우니 맵을 나온 뒤 누르세요.")
        f.feed_lines([self.area("G1_1", 1)])
        self.assertIsNone(view.menu_refusal("stats", {"in_map": f.in_waystone_map}))

    def test_same_map_definition_as_run_tracking(self):
        f = self.follower
        self.assertEqual(f.maps, f.tracker.map_prefixes)
        self.assertEqual(f.excluded, f.tracker.excluded_prefixes)

    def test_replayed_history_does_not_count(self):
        for name in ("HideoutFelled", "G1_1"):      # 은신처도 캠페인 지역도 --replay로 다시 읽은 줄은 치지 않는다
            self.follower.feed_lines([self.area(name)], live=False)
            self.assertFalse(self.follower.out_of_map(), name)
        self.assertEqual(self.calls, [])


class LiveLines(unittest.TestCase):
    """'지금 쓰인 줄'의 판정(PR #23 리뷰): 로그 파일이 새로 만들어진 뒤의 줄은 모두 지금 줄이고, --replay로 다시 읽은
    줄은 지금 위치([통계] 거절)에는 반영하되 자동 받기의 '처음으로 맵 밖'에는 치지 않는다. follow는 가짜로 바꿔
    정해 둔 (줄, 읽은 위치)를 내보낸다(스레드 없음)."""

    def setUp(self):
        from tracker import __main__ as M
        self.M = M
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {paths.ENV: self.tmp})
        env.start()
        self.addCleanup(env.stop)
        self.log = os.path.join(self.tmp, "Client.txt")
        with open(self.log, "wb") as f:
            f.write(b"x" * 20000 + b"\n")       # 켤 때 이미 있던 줄(20,001바이트)
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            self.cfg = json.load(f)
        self.cfg["log_path"] = self.log

    def run_script(self, script, replay=False):
        f = self.M.LogFollower(self.cfg, replay)
        outs, states = [], []
        f.on_out = lambda: outs.append(len(states))

        def fake_follow(path, pos):
            for lines, at in script:
                yield [WaitForOutsideMap.area(name, at) for name in lines], at
                states.append((f.in_waystone_map, f.out_of_map()))
        with mock.patch.object(self.M, "follow", fake_follow), redirect_stdout(io.StringIO()):
            f.run()
        f.store.db.close()
        return states, outs

    def test_review_steps_log_file_recreated(self):
        states, outs = self.run_script([
            (["MapCrypt"], 20100), (["HideoutFelled"], 20200), (["MapCrypt"], 20300),   # 1. 켠 뒤 맵 → 은신처 → 맵
            (["HideoutFelled"], 60),                                                     # 2. 파일을 지우고 새로 씀
            (["MapCrypt"], 120),                                                         # 3. 새 파일에 맵 줄
        ])
        self.assertEqual(states, [(True, False), (False, True), (True, False), (False, True), (True, False)])
        self.assertEqual(outs, [1, 3])          # 은신처마다 on_out(새 파일 뒤에도)

    def test_new_file_lines_stay_live_even_below_the_old_size(self):
        states, outs = self.run_script([(["MapCrypt"], 20100), (["G1_1"], 50), (["G1_town"], 90)])
        self.assertEqual([s[1] for s in states], [False, True, True])
        self.assertEqual(outs, [1, 2])

    def test_replay_updates_where_we_are_but_not_the_first_outside_trigger(self):
        states, outs = self.run_script([
            (["HideoutFelled"], 5000), (["MapCrypt"], 15000),       # 다시 읽은 지난 줄: 마지막이 맵
            (["HideoutFelled"], 20100),                              # 켠 뒤 쓰인 줄
        ], replay=True)
        self.assertEqual(states[1], (True, False))      # 맵 안에서 --replay로 켬: [통계]는 거절(지금 위치 반영)
        self.assertEqual(states[0], (False, False))     # 지난 은신처 줄로는 '처음 맵 밖'이 되지 않는다
        self.assertEqual(outs, [2])                      # 지금 쓰인 은신처 줄에서 한 번
        self.assertEqual(states[2], (False, True))


class IconFailures(unittest.TestCase):
    """아이콘 하나의 4xx는 건너뛰고 끝까지 받는다(주 세션 결정 2026-12-10). 자동 받기는 그 아이콘을 다시 요청하지 않고,
    리그를 막지 않는다. 429는 그대로 멈추고 리그를 막는다. 요청은 가짜다."""

    def setUp(self):
        self.up = UpdateProgress()
        self.up.setUp()
        self.addCleanup(self.up.doCleanups)
        self.root = self.up.root
        self.bad = "http://example.invalid/i/3.png"
        real = self.up.replies

        def get(url, ua, etag=None):
            self.up.calls.append(url)
            if url == self.bad:
                raise urllib.error.HTTPError(url, self.code, "x", {"Retry-After": "60"}, None)
            return real[url], None
        self.code = 404
        gamedata._get = get

    def update(self, auto):
        from tracker import __main__ as M
        out = io.StringIO()
        with mock.patch.dict(os.environ, {paths.ENV: self.root}), \
                mock.patch.object(M.paths, "path", lambda name: os.path.join(self.root, paths.NAMES[name])
                                  if name != "gamedata" else self.root), redirect_stdout(out):
            M.update_data(UpdateProgress.CFG, auto=auto)
        return out.getvalue().strip().splitlines()

    def test_404_icon_is_skipped_and_remembered(self):
        lines = self.update(auto=True)
        self.assertIn("아이콘 1개 못 받음", lines[-1])
        self.assertTrue(datastate.ready(self.root))                     # items.json·서명은 받은 아이콘으로 만든다
        self.assertEqual(list(datastate.read_icon_failures(self.root)), [self.bad])
        self.assertIsNone(datastate.read_block(os.path.join(self.root, "update-block.json")))   # 리그는 막지 않는다
        self.assertIn("아이콘 1개는 받지 못해", datastate.icon_failures_text(self.root))
        self.up.calls.clear()
        self.update(auto=True)                                          # 자동: 그 아이콘은 다시 요청하지 않는다
        self.assertNotIn(self.bad, self.up.calls)
        self.update(auto=False)                                         # 직접 받기: 다시 요청한다
        self.assertIn(self.bad, self.up.calls)
        self.code = None
        gamedata._get = lambda url, ua, etag=None: (self.up.calls.append(url), (self.up.replies[url], None))[1]
        self.update(auto=False)                                         # 이번에는 받았다: 기록에서 빠진다
        self.assertEqual(datastate.read_icon_failures(self.root), {})
        self.assertIsNone(datastate.icon_failures_text(self.root))

    def test_429_on_an_icon_still_stops_and_blocks(self):
        from tracker import __main__ as M
        self.code = 429
        with self.assertRaises(SystemExit):
            self.update(auto=True)
        rec = datastate.read_block(os.path.join(self.root, "update-block.json"))
        self.assertEqual((rec["code"], rec["what"]), (429, "아이콘"))


class PipedLauncher(unittest.TestCase):
    def test_lines_are_logged_and_passed_on(self):
        logs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, logs, True)

        class Proc:
            pid = 1
            stdout = io.BytesIO("이름표 받는 중...\r\n[진행] 아이콘 1/12\n완료: 아이템 12종\n".encode())

            def wait(self):
                return 0
        seen, ended = [], threading.Event()

        def popen(cmd, **kw):
            self.assertIs(kw["stdout"], menu.subprocess.PIPE)
            return Proc()
        launcher = menu.Launcher(ROOT, logs, lambda *a: ended.set(), popen=popen,
                                 on_line=lambda name, line: seen.append((name, line)))
        self.assertTrue(launcher.start("update", ("update-data",)))
        self.assertTrue(ended.wait(5))
        self.assertEqual(seen, [("update", "이름표 받는 중..."), ("update", "[진행] 아이콘 1/12"),
                                ("update", "완료: 아이템 12종")])
        self.assertEqual(menu.last_line(launcher.log_path("update")), "완료: 아이템 12종")


class Popups(unittest.TestCase):
    def test_update_popups(self):
        p = view.menu_popup({"name": "update", "state": "started", "text": "아이템 데이터가 없습니다"}, 6)
        self.assertEqual((p.title, p.tone), ("아이템 데이터", "gold"))
        self.assertTrue(p.lines[0].startswith("아이템 데이터가 없습니다. "))
        p = view.menu_popup({"name": "update", "state": "progress", "text": "아이콘 120/540"}, 6)
        self.assertEqual(p.lines, ["아이콘 120/540"])
        p = view.menu_popup({"name": "update", "state": "failed", "text": "URLError", "log": "L"}, 6)
        self.assertEqual((p.tone, p.seconds), ("crit", 12))
        self.assertIn("다음에 프로그램을 켤 때 다시 받습니다.", p.lines)
        text = view.update_deferred_text("아이템 데이터가 없습니다")
        self.assertIn("경로석 맵이 아닌 곳(은신처, 마을 등)에 들어가면 받습니다", text)
        self.assertNotIn("은신처에서", text)
        p = view.menu_popup({"name": "update", "state": "blocked", "text": "404. 리그를 바꾸거나"}, 6)
        self.assertEqual((p.title, p.tone, p.seconds, p.lines), ("아이템 데이터: 멈춤", "warn", 12, ["404. 리그를 바꾸거나"]))
        p = view.menu_popup({"name": "update", "state": "failed", "text": "404", "next": "멈춥니다"}, 6)
        self.assertIn("멈춥니다", p.lines)


class StatsWithoutItemData(unittest.TestCase):
    """아이템 데이터가 없으면 통계는 캡처 분석만 미루고 나머지는 만든다(캡처는 남는다)."""

    def test_analysis_is_put_off(self):
        from tracker import __main__ as M
        from tracker import settings
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        store = Store(paths.path("db", data), "Standard")
        store.db.executescript(
            "INSERT INTO batches (id, league, started_at, closed_at) VALUES (1, 'Standard', '2026-12-10 10:00:00',"
            " '2026-12-10 11:00:00');"
            "INSERT INTO runs (id, area, seed, level, started_at, ended_at, seconds, status, batch_id)"
            " VALUES (1, 'MapA', 1, 70, '2026-12-10 10:01:00', '2026-12-10 10:05:00', 240, 'completed', 1);"
            "INSERT INTO captures (run_id, taken_at, image, grid) VALUES (1, '2026-12-10 10:06:00', 'run1_1.png',"
            " '{\"x\": 0, \"y\": 0, \"pitch\": 52, \"cols\": 2, \"rows\": 1}');")
        store.db.commit()
        store.db.close()
        with mock.patch.dict(os.environ, {paths.ENV: data}):
            cfg = settings.load(ROOT)
            out = io.StringIO()
            with redirect_stdout(out):
                M.stats(cfg, open_browser=False)
        self.assertIn("분석을 미룹니다", out.getvalue())
        self.assertTrue(os.path.exists(os.path.join(data, "stats", "index.html")))
        store = Store(paths.path("db", data), "Standard")
        self.assertEqual(store.db.execute("SELECT analyzed_at FROM captures").fetchall(), [(None,)])
        store.db.close()


if __name__ == "__main__":
    unittest.main()
